"""Tracking a walking person from the RSSI of consecutive updates: the position now, and a better one after a delay.

:class:`Tracker` sees only what a real receiver has: the station positions, the fingerprint map, the RSSI and the
planned route of the refresh walk. It never gets the settings or anything true about the walks. :func:`track` makes
the simulated world (``lorasim.simulation.scan_map``, ``lorasim.walks``), runs the tracker on its observations and
compares the positions with the truth.

Method: a particle filter on the map of ``lorasim.radiomap``. Every particle is one guess of the position, walking
direction, speed, whether the person stands, the angle between body and walking direction, the receiver offset and
the body loss. Errors of the map are alike at neighbouring places, so every particle also follows the map error
of each station with a one-dimensional Kalman filter whose correlation falls with the distance walked. A particle's
weight is the likelihood of the RSSI. The position now is the weighted mean of the particles; the position after the
delay is the mean, with the weights of the later update, of where the particles were at the time.

How people walk is assumed, not learnt: straight to some point of the area at 0.5-1.5 m/s, sometimes a stop there,
and on to the next one.
"""
import itertools
import math
from collections import deque
from dataclasses import dataclass

import numpy as np

from lorasim._checks import check_count, check_finite, check_positive
from lorasim.localization import locate
from lorasim.radiomap import RadioMap, raster_cell
from lorasim.simulation import N_STATIONS, NO_SIGNAL_DBM, scan_map
from lorasim.sweeps import check_stop, stop_point
from lorasim.walks import check_walks, simulate_walks

# Particles of a walk: PARTICLES up to PARTICLES_AREA_M2 (100 m x 100 m), above it equally dense, up to MAX_PARTICLES
# (from 245 m x 245 m). On 400 m x 400 m more than that gained nothing clear and took more time and memory.
PARTICLES, PARTICLES_AREA_M2, MAX_PARTICLES = 5000, 10_000.0, 30_000
TRACK_PATHS = ("true", "now", "later")  # the paths of a walk, as in the field names of TrackResult
SKIPPED_S = 60.0  # left out of the errors: the tracker is still finding the person

# How people walk.
SPEED_MPS = (0.5, 1.5)
MAX_LEG_S = 120.0  # a straight leg takes about half the side of the area at 1 m/s, but not longer than this
STAND_SHARE, STAND_S = 0.3, 17.0  # share of the legs that end with a stop, and its mean length
STEP_S = 5.0  # longer updates are walked in steps
MAX_STEPS = 60  # after five minutes anybody can be anywhere
WANDER_M, WANDER_RAD, WANDER_MPS = 0.15, 0.03, 0.03  # per square root of a second
TURN_SD_RAD = math.radians(20.0)  # the body against the walking direction

# Without a refresh walk: what a receiver and a body can do.
OFFSET_SD_DB = 5.0
MAX_BODY_LOSS_DB = 15.0
BODY_LOSS_SD_DB = 1.0  # around the estimate of the refresh walk, for the next walk of the same person
OFFSET_LATER_SD_DB = 0.3  # of the offset too, beside the uncertainty of the estimate
# Even the best particle is about this far from the person, so the terrain and its change differ a little between the
# two; without this a precise receiver would leave a few wrong particles with all the weight.
PARTICLE_GAP_M = 1.0
MIN_NOISE_DB2 = 1.0
# Variance of the change of the site that the map cannot know: as a share of the change the refresh walk found, or
# without one as a share of the variance of the terrain.
LATER_CHANGE_SHARE, UNKNOWN_CHANGE_SHARE = 0.1, 0.25

MAX_ABS_RSSI_DBM = 10_000.0  # more than any setting can give; keeps the squares and likelihoods finite
_LOCATE_ELEMENTS = 2**24  # map nodes x fingerprints located between two calls of ``stop``


class Tracker:
    """Locates walks from observations only: the stations (4, 2) in m, the area, and the fingerprint map.

    ``map_rssi`` and ``map_frames`` are (n, 4); a station with 0 frames was not received at that node, whatever its
    RSSI says. ``offset_db`` and ``body_loss_db`` are the estimates of :meth:`refresh`, None before it. ``stop``
    (optional) is asked about once a second at least; when it returns True, ``Cancelled`` is raised.
    """

    def __init__(self, stations, width_m, height_m, map_x, map_y, map_rssi, map_frames, stop=None):
        check_stop(stop)
        stations = check_finite(stations, "stations")
        if stations.shape != (N_STATIONS, 2):
            raise ValueError(f"stations must have shape ({N_STATIONS}, 2), got {stations.shape}")
        self._size = float(check_positive(width_m, "width")), float(check_positive(height_m, "height"))
        x, y = check_finite(map_x, "map x"), check_finite(map_y, "map y")
        rssi, frames = check_finite(map_rssi, "map RSSI"), check_finite(map_frames, "map frames")
        if x.ndim != 1 or x.size == 0 or y.shape != x.shape:
            raise ValueError(f"map x and y must be equally long lists of nodes, got shapes {x.shape} and {y.shape}")
        if rssi.shape != (x.size, N_STATIONS) or frames.shape != rssi.shape:
            raise ValueError(f"map RSSI and frames must have shape ({x.size}, {N_STATIONS}), got {rssi.shape} and "
                             f"{frames.shape}")
        _check_rssi(np.where(frames > 0, rssi, 0.0), "map RSSI")
        self._map = RadioMap(stations, *self._size, x, y, rssi, frames, lambda: stop_point(stop))

    @property
    def offset_db(self):
        return self._map.offset_db

    @property
    def body_loss_db(self):
        return self._map.body_loss_db

    def refresh(self, x, y, facing, rssi, interval_s, stop=None):
        """Learn from one refresh walk: planned positions and directions (radians), each (r,), and the RSSI (r, 4)
        of updates of ``interval_s`` seconds, nan for no frame.

        It gives the receiver offset, the body loss and the noise, and corrects the map. With fewer than 3 received
        values it changes nothing. The noise is that of one update, so the walks must have updates of the same
        length.
        """
        check_stop(stop)
        check_positive(interval_s, "interval_s")
        x, y, facing = (check_finite(v, f"refresh {name}") for v, name in ((x, "x"), (y, "y"), (facing, "facing")))
        rssi = _check_rssi(rssi, "refresh RSSI")
        if x.ndim != 1 or y.shape != x.shape or facing.shape != x.shape or rssi.shape != (x.size, N_STATIONS):
            raise ValueError(f"a refresh walk needs x, y and facing of shape (r,) and RSSI of shape (r, {N_STATIONS}), "
                             f"got {x.shape}, {y.shape}, {facing.shape} and {rssi.shape}")
        self._map.refresh(x, y, facing, rssi, lambda: stop_point(stop))

    def locate(self, rssi, interval_s, delay_s, seed, stop=None):
        """``(now, later)``, each (walks, updates, 2) in m, from the RSSI (walks, updates, 4), nan for no frame.

        ``now[:, t]`` uses the updates 0..t, ``later[:, t]`` the updates 0..t+d with d = ceil(delay_s / interval_s),
        or up to the end of the recording. Every walk is tracked on its own, with its own random numbers.
        """
        check_stop(stop)
        interval_s = float(check_positive(interval_s, "interval_s"))
        delay_s = float(check_finite(delay_s, "delay_s"))
        if delay_s < 0:
            raise ValueError(f"delay_s must not be negative, got {delay_s:g}")
        check_count(seed, "seed", 0)
        rssi = _check_rssi(rssi, "RSSI")
        if rssi.ndim != 3 or rssi.shape[2] != N_STATIONS:
            raise ValueError(f"RSSI must have shape (walks, updates, {N_STATIONS}), got {rssi.shape}")
        delay = math.ceil(min(delay_s / interval_s, rssi.shape[1]))
        model = _walk_model(self._map, self._size)
        now, later = np.empty((2, *rssi.shape[:2], 2))
        for i, walk in enumerate(rssi):
            rng = np.random.default_rng([int(seed), 7, i])  # 5 and 6 make the simulated world
            now[i], later[i] = ParticleWalk(model, interval_s, rng).follow(walk, delay, stop)
        return now, later


def particle_count(width_m, height_m):
    """Particles that follow one walk on an area of this size."""
    return round(min(PARTICLES * max(width_m * height_m / PARTICLES_AREA_M2, 1.0), MAX_PARTICLES))


def leg_s(width_m, height_m):
    """Mean seconds of a straight leg of a walk on an area of this size."""
    return min(MAX_LEG_S, 0.25 * (width_m + height_m))


def particle_noise_db2(noise_db2, field_db2, correlation_m):
    """The noise variance of one update for a particle: that of the RSSI and what the terrain, of the variance
    ``field_db2``, differs between the particle and the person."""
    return max(noise_db2 + 2.0 * field_db2 * (1.0 - math.exp(-PARTICLE_GAP_M / correlation_m)), MIN_NOISE_DB2)


def _check_rssi(rssi, name):
    rssi = np.asarray(rssi, dtype=float)
    if np.isinf(rssi).any():
        raise ValueError(f"{name} must be finite, or nan where no frame was received")
    if (np.abs(rssi) > MAX_ABS_RSSI_DBM).any():
        raise ValueError(f"{name} must be from {-MAX_ABS_RSSI_DBM:g} to {MAX_ABS_RSSI_DBM:g} dBm")
    return rssi


@dataclass(frozen=True)
class WalkModel:
    """What the particles are told: the map on a raster (see ``lorasim.radiomap``), and what a receiver, a body and a
    walk can be like. Everything is learnt from observations or assumed."""

    particles: int  # that follow one walk
    size: tuple  # width and height of the area, m
    shape: tuple  # columns and rows of the raster
    mean: np.ndarray  # (stations, cells) expected RSSI, dBm
    variance: np.ndarray  # the same, dB², with the part for later changes of the site
    cos: np.ndarray  # (stations, cells) direction to the station
    sin: np.ndarray
    usable: np.ndarray  # (stations,) bool
    correlation_m: float
    noise_db2: float  # of one update, for a particle
    offset_db: tuple  # mean and standard deviation of the receiver offset
    refreshed: bool  # after a refresh walk
    body_loss_db: tuple  # lowest and highest value, or if refreshed the mean and the standard deviation
    leg_s: float  # mean duration of a straight leg


def _walk_model(m, size):
    """The :class:`WalkModel` of the :class:`~lorasim.radiomap.RadioMap` ``m`` of an area of this size."""
    if m.offset_db is None:
        offset, body_loss = (0.0, OFFSET_SD_DB), (0.0, MAX_BODY_LOSS_DB)
        unknown = UNKNOWN_CHANGE_SHARE * m.scan_variance
        field = m.scan_variance + unknown
    else:
        offset = m.offset_db, math.hypot(m.offset_sd_db, OFFSET_LATER_SD_DB)
        body_loss = m.body_loss_db, BODY_LOSS_SD_DB
        unknown = LATER_CHANGE_SHARE * m.change_db2
        field = m.scan_variance + m.change_db2
    return WalkModel(
        particles=particle_count(*size), size=size, shape=m.shape, mean=m.mean, variance=m.variance + unknown,
        cos=m.cos, sin=m.sin, usable=m.usable, correlation_m=m.correlation_m,
        noise_db2=particle_noise_db2(m.noise_db2, field, m.correlation_m),
        offset_db=offset, refreshed=m.offset_db is not None, body_loss_db=body_loss, leg_s=leg_s(*size))


class ParticleWalk:
    """The particles of one walk. All arrays hold one value per particle, or (stations, particles)."""

    def __init__(self, model, interval_s, rng):
        self._model, self._size, self._rng = model, model.size, rng
        self._steps = min(MAX_STEPS, math.ceil(interval_s / STEP_S))
        self._step_s = min(interval_s / self._steps, STEP_S)
        (width, height), n = model.size, model.particles
        self._x, self._y = rng.uniform(0.0, width, n), rng.uniform(0.0, height, n)
        self._direction, self._speed = rng.uniform(-math.pi, math.pi, n), rng.uniform(*SPEED_MPS, n)
        self._walks = rng.random(n) >= 0.1
        self._turn = rng.normal(0.0, TURN_SD_RAD, n)
        offset, offset_sd = model.offset_db
        self._offset = offset + rng.normal(0.0, offset_sd, n)
        if model.refreshed:
            loss, loss_sd = model.body_loss_db
            self._half_loss = np.abs(loss + rng.normal(0.0, loss_sd, n)) / 2.0
        else:
            lowest, highest = model.body_loss_db
            self._half_loss = rng.uniform(0.5 * lowest, 0.5 * highest, n)
        self._error = np.zeros((N_STATIONS, n))  # Kalman filter of the map error: mean and variance
        self._error_var = None
        self._log_weight = np.zeros(n)

    def follow(self, rssi, delay, stop, progress=None):
        """Positions (updates, 2) now and after ``delay`` updates. ``progress`` (optional) is called with the number of
        updates done, after every update."""
        n = len(rssi)
        now, later = np.empty((2, n, 2))
        past = deque(maxlen=delay + 1)  # per update: the particles' positions, and which of them they descend from
        parents = None
        for t in range(n):
            stop_point(stop)
            if t:
                self._move()
            self._weigh(rssi[t])
            weight = self._weights()
            past.append((self._x, self._y, parents))
            now[t] = self._mean(weight, self._x, self._y)
            if t >= delay and t < n - 1:
                later[t - delay] = self._oldest(past, weight)
            elif t == n - 1:
                means = self._look_back(past, weight)
                later[t + 1 - len(means):] = means[::-1]
            parents = self._resample(weight)
            if progress is not None:
                progress(t + 1)
        return now, later

    def _mean(self, weight, x, y):
        width, height = self._size
        # Sums of numpy, not of OpenBLAS (@), whose last digits depend on its number of threads; so in _resample.
        return min(max(float((weight * x).sum()), 0.0), width), min(max(float((weight * y).sum()), 0.0), height)

    def _oldest(self, past, weight):
        """The last one of :meth:`_look_back` alone, which takes less time."""
        index = slice(None)
        for _, _, parents in itertools.islice(reversed(past), len(past) - 1):
            if parents is not None:
                index = parents[index]
        x, y, _ = past[0]
        return self._mean(weight, x[index], y[index])

    def _look_back(self, past, weight):
        """The weighted mean positions of the updates in ``past``, the latest first."""
        means, index = [], slice(None)
        for x, y, parents in reversed(past):
            means.append(self._mean(weight, x[index], y[index]))
            if parents is not None:
                index = parents[index]
        return means

    def _towards_a_point(self, x, y):
        """Directions from (x, y) to random points of the area."""
        rng, (width, height) = self._rng, self._size
        return np.arctan2(rng.uniform(0.0, height, y.size) - y, rng.uniform(0.0, width, x.size) - x)

    def _move(self):
        x0, y0 = self._x, self._y
        for _ in range(self._steps):
            self._step(self._step_s)
        distance = np.hypot(self._x - x0, self._y - y0)
        # Between two places the map error keeps the share a of its value and gains the rest of its variance.
        a = np.exp(-distance / self._model.correlation_m)
        self._error *= a
        cell = self._cell = raster_cell(self._x, self._y, self._size, self._model.shape)
        self._error_var = a * a * self._error_var + (1.0 - a * a) * np.take(self._model.variance, cell, axis=1)

    def _step(self, dt):
        rng, n, (width, height), root = self._rng, self._x.size, self._size, math.sqrt(dt)
        walks = self._walks
        direction = self._direction + walks * rng.normal(0.0, WANDER_RAD * root, n)
        speed = np.clip(self._speed + rng.normal(0.0, WANDER_MPS * root, n), *SPEED_MPS)
        event, share = rng.random(n), rng.random(n)
        far = dt * speed * walks
        x, y = self._x + far * np.cos(direction), self._y + far * np.sin(direction)
        outside = (x < 0) | (x > width) | (y < 0) | (y > height)
        arrives = walks & ((event < 1.0 - math.exp(-dt / self._model.leg_s)) | outside)
        starts = ~walks & (event < 1.0 - math.exp(-dt / STAND_S))
        changed = np.flatnonzero(arrives | starts)
        # These go on in the old way for a part of the step, and then in the new one.
        part = share[changed] * dt
        cx = np.clip(self._x[changed] + part * (speed * walks * np.cos(direction))[changed], 0.0, width)
        cy = np.clip(self._y[changed] + part * (speed * walks * np.sin(direction))[changed], 0.0, height)
        goes = starts[changed] | (rng.random(changed.size) >= STAND_SHARE)
        new_direction = np.where(goes, self._towards_a_point(cx, cy), direction[changed])
        new_speed = rng.uniform(*SPEED_MPS, changed.size)
        rest = (dt - part) * new_speed * goes
        x[changed], y[changed] = cx + rest * np.cos(new_direction), cy + rest * np.sin(new_direction)
        direction[changed], speed[changed] = new_direction, new_speed
        walks = walks.copy()
        walks[changed] = goes
        wander = WANDER_M * root * walks
        self._x = np.clip(x + wander * rng.standard_normal(n), 0.0, width)
        self._y = np.clip(y + wander * rng.standard_normal(n), 0.0, height)
        self._direction, self._speed, self._walks = direction, speed, walks

    def _weigh(self, rssi):
        """Update the map errors and the weights with the RSSI of one update."""
        m = self._model
        if self._error_var is None:
            self._cell = raster_cell(self._x, self._y, self._size, m.shape)
            self._error_var = np.take(m.variance, self._cell, axis=1)
        facing = self._direction + self._turn
        along, across = self._half_loss * np.cos(facing), self._half_loss * np.sin(facing)
        for j in np.flatnonzero(np.isfinite(rssi) & m.usable):
            expected = (m.mean[j].take(self._cell) + self._offset + along * m.cos[j].take(self._cell)
                        + across * m.sin[j].take(self._cell))
            surprise = rssi[j] - expected - self._error[j]
            total = self._error_var[j] + m.noise_db2
            gain = self._error_var[j] / total
            self._error[j] += gain * surprise
            self._error_var[j] *= 1.0 - gain
            self._log_weight -= 0.5 * (surprise * surprise / total + np.log(total))

    def _weights(self):
        self._log_weight -= self._log_weight.max()
        weight = np.exp(self._log_weight)
        return weight / weight.sum()

    def _resample(self, weight):
        """Draw the particles anew by weight once few of them carry it; returns their parents, or None."""
        n, rng = weight.size, self._rng
        if 1.0 / (weight * weight).sum() >= 0.5 * n:
            return None
        parents = np.minimum(np.searchsorted(np.cumsum(weight), (np.arange(n) + rng.random()) / n), n - 1)
        for name in ("_x", "_y", "_direction", "_speed", "_walks", "_turn", "_offset", "_half_loss"):
            setattr(self, name, getattr(self, name)[parents])
        self._error, self._error_var = self._error[:, parents], self._error_var[:, parents]
        # Constants of the walk move a little, or their guesses would run out.
        self._offset += rng.normal(0.0, 0.1, n)
        self._half_loss = np.abs(self._half_loss + rng.normal(0.0, 0.1, n))
        self._turn += rng.normal(0.0, 0.02, n)
        self._log_weight = np.zeros(n)
        return parents


def position_errors(time_s, true_x, true_y, x, y):
    """``(mean, 90th percentile)`` of the errors of the positions (walks, updates) in m from ``SKIPPED_S`` on, or of all
    when the walks are shorter."""
    counted = time_s >= SKIPPED_S
    if not counted.any():
        counted[:] = True
    e = np.hypot(x - true_x, y - true_y)[:, counted]
    return float(np.mean(e)), float(np.percentile(e, 90))


@dataclass
class TrackResult:
    """Result of :func:`track`: the observations the tracker worked on, the truth, the positions and their errors."""

    # the tracker's inputs
    stations: tuple  # the four (x, y) station positions, m
    width_m: float
    height_m: float
    map_x: np.ndarray
    map_y: np.ndarray
    map_rssi: np.ndarray  # (n, 4) dBm
    map_frames: np.ndarray  # (n, 4) received frames
    refresh_x: np.ndarray  # (r,) planned route of the refresh walk; r = 0 without one
    refresh_y: np.ndarray
    refresh_facing: np.ndarray  # radians
    refresh_rssi: np.ndarray  # (r, 4) dBm, nan for no frame
    interval_s: float
    delay_s: float
    seed: int
    rssi: np.ndarray  # (walks, updates, 4) dBm, nan for no frame
    # the truth, for the evaluation only
    time_s: np.ndarray  # (updates,)
    true_x: np.ndarray  # (walks, updates), as all positions below
    true_y: np.ndarray
    facing: np.ndarray  # radians
    # the positions found
    now_x: np.ndarray
    now_y: np.ndarray
    later_x: np.ndarray
    later_y: np.ndarray
    wknn_x: np.ndarray  # every update on its own
    wknn_y: np.ndarray
    # mean and 90th percentile of the errors from SKIPPED_S on
    mean_wknn_m: float
    p90_wknn_m: float
    mean_now_m: float
    p90_now_m: float
    mean_later_m: float
    p90_later_m: float
    refresh_time_s: float  # 0 without a refresh walk
    offset_db: float | None  # estimates of the refresh walk, None without one
    body_loss_db: float | None


def _wknn(rssi, map_rssi, map_x, map_y, k, stop):
    """Every update of ``rssi`` (walks, updates, 4) located on its own; a missing station is stored as in the map."""
    fingerprints = np.where(np.isnan(rssi), NO_SIGNAL_DBM, rssi).reshape(-1, N_STATIONS)
    x, y = np.empty((2, len(fingerprints)))
    rows = max(1, _LOCATE_ELEMENTS // map_x.size)
    for start in range(0, len(fingerprints), rows):
        stop_point(stop)
        part = slice(start, start + rows)
        x[part], y[part] = locate(map_rssi, map_x, map_y, fingerprints[part], "wknn", k)
    return x.reshape(rssi.shape[:2]), y.reshape(rssi.shape[:2])


def track(settings, stop=None):
    """Simulate walks at the site of ``settings`` and track them; returns a :class:`TrackResult`.

    The map is that of ``simulate(settings)``. ``stop`` (optional) is called before the scan, at the end and every
    few seconds in between; when it returns True, :class:`~lorasim.sweeps.Cancelled` is raised. ValueError for
    settings that ``simulate`` or the walks refuse.
    """
    check_walks(settings)
    check_stop(stop)
    stop_point(stop)
    s = settings
    stations, map_x, map_y, map_rssi, map_frames = scan_map(s, lambda: stop_point(stop))
    world = simulate_walks(s, stop=stop)
    delay_s = float(s.track_delay_s)

    tracker = Tracker(stations, s.width_m, s.height_m, map_x, map_y, map_rssi, map_frames, stop=stop)
    if world.refresh_x.size:
        tracker.refresh(world.refresh_x, world.refresh_y, world.refresh_facing, world.refresh_rssi, world.interval_s,
                        stop=stop)
    now, later = tracker.locate(world.rssi, world.interval_s, delay_s, int(s.seed), stop=stop)
    wknn = np.stack(_wknn(world.rssi, map_rssi, map_x, map_y, int(s.k), stop), axis=-1)

    (mean_wknn, p90_wknn), (mean_now, p90_now), (mean_later, p90_later) = (
        position_errors(world.time_s, world.true_x, world.true_y, positions[..., 0], positions[..., 1])
        for positions in (wknn, now, later))
    stop_point(stop)
    return TrackResult(
        stations=stations, width_m=float(s.width_m), height_m=float(s.height_m), map_x=map_x, map_y=map_y,
        map_rssi=map_rssi, map_frames=map_frames,
        refresh_x=world.refresh_x, refresh_y=world.refresh_y, refresh_facing=world.refresh_facing,
        refresh_rssi=world.refresh_rssi,
        interval_s=world.interval_s, delay_s=delay_s, seed=int(s.seed), rssi=world.rssi,
        time_s=world.time_s, true_x=world.true_x, true_y=world.true_y, facing=world.facing,
        now_x=now[..., 0], now_y=now[..., 1], later_x=later[..., 0], later_y=later[..., 1],
        wknn_x=wknn[..., 0], wknn_y=wknn[..., 1],
        mean_wknn_m=mean_wknn, p90_wknn_m=p90_wknn, mean_now_m=mean_now, p90_now_m=p90_now,
        mean_later_m=mean_later, p90_later_m=p90_later,
        refresh_time_s=world.refresh_time_s, offset_db=tracker.offset_db, body_loss_db=tracker.body_loss_db,
    )
