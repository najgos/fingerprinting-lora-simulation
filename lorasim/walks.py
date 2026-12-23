"""The simulated world of the tracking: people who walk over the site, the refresh walk, and the RSSI of both.

Timing: every station sends one frame every p = max(T_air / duty cycle, 4·(T_air + gap)); frame k at (k + 0.5)·p.
An update averages b = max(1, round(2 / p)) consecutive frames per station, so it takes b·p.

One frame from station s is received with

    P_rx = tx + 2·gain − PL − S_s(x) − T_s(x) − D_s(x) − B_s(x) + g + n

at the position x of the person when the frame is sent. PL, S, T, B, the reception, the reported value and the
receiver offset are those of a localization frame in ``lorasim.simulation``, with the same fields S and T for a given
seed. D is the change after the refresh walk (station fields with ``drift_sigma_db``), seen by the walks only. B uses
the direction the person faces. The multipath gain g is new for every frame while the person moves and unchanged while
they stand still; n is new for every frame.

Walk: from a random point straight to another random point of the area, at a constant speed drawn for every leg; at
some of the points reached the person stands still for a while. They face the walking direction plus an angle that is
constant within a walk, and keep that direction while standing.

Refresh walk: lines parallel to the x axis, walked in alternate directions at 1 m/s and joined along the edge. The
person strays from this planned route by a smooth random error and faces along it. Only the planned route is given to
the tracker, so only that is in the result.

Random numbers come from ``numpy.random.default_rng([seed, 6])`` in this order: the fields D (also at
``drift_sigma_db`` = 0), the angle and the path of every walk, the multipath and frame noise walk by walk, then the
straying, multipath and frame noise of the refresh walk. The walks therefore do not depend on the refresh walk, nor
their paths on the propagation settings.
"""
import bisect
import math
from dataclasses import dataclass

import numpy as np

from lorasim.multipath import multipath_gain_db
from lorasim.radio import (
    SNR_LIMIT_DB,
    channel_frequency_mhz,
    noise_floor_dbm,
    reported_rssi,
    sub_band,
    time_on_air_ms,
)
from lorasim.shadowing import station_shadows, station_values
from lorasim.simulation import (
    N_STATIONS,
    _base_power_dbm,
    _body_loss_db,
    _check_settings,
    _station_positions,
)
from lorasim.sweeps import check_stop, stop_point

UPDATE_S = 2.0  # frames are averaged over about this time when a station sends more often
MAX_INTERVAL_S = 3600.0  # the longest walk; a longer update could not follow anybody

WALK_SPEED_MPS = (0.6, 1.4)
STAND_SHARE = 0.3  # share of the points reached where the person stands still
STAND_S = (5.0, 30.0)

REFRESH_SPEED_MPS = 1.0
MAX_REFRESH_S = 3 * 3600.0
MAX_REFRESH_LINES = 10_800  # lines of 1 m take that long; only an area narrower than 1 m could have more
STRAY_M = 1.0  # rms distance from the planned route
STRAY_TIME_S = 15.0  # the straying correlates as exp(−(Δt / STRAY_TIME_S)² / 2), so it is smooth
_STRAY_COSINES = 100

_FRAMES_PER_PART = 2048  # frames computed between two calls of ``stop``


@dataclass
class SimulatedWalks:
    """Result of :func:`simulate_walks`: what the receiver measured, and the truth about the walks."""

    interval_s: float  # duration of an update
    time_s: np.ndarray  # (updates,) middle of every update
    true_x: np.ndarray  # (walks, updates) position in the middle of the update, m
    true_y: np.ndarray
    facing: np.ndarray  # (walks, updates) direction the body faces, radians
    rssi: np.ndarray  # (walks, updates, 4) dBm, nan for a station with no received frame
    refresh_time_s: float  # 0 without a refresh walk
    refresh_x: np.ndarray  # (r,) planned position in the middle of the update, m; r = 0 without a refresh walk
    refresh_y: np.ndarray
    refresh_facing: np.ndarray  # (r,) planned direction, radians
    refresh_rssi: np.ndarray  # (r, 4) dBm, nan for a station with no received frame


def update_timing(s):
    """``(frame_s, n_frames)``: seconds between two frames of a station, and frames averaged in one update."""
    t_air = time_on_air_ms(s.sf, s.bw_khz, s.payload_bytes) / 1000.0
    frame_s = max(t_air / sub_band(s.sub_band).duty_cycle, N_STATIONS * (t_air + float(s.gap_ms) / 1000.0))
    return frame_s, max(1, round(UPDATE_S / frame_s))


def _refresh_time_s(n, width, height):
    """Seconds for ``n`` lines and the steps between them."""
    return (n * width + (n - 1) * height / n) / REFRESH_SPEED_MPS


def _shorter_refresh(width, height):
    """What to do about a refresh walk that takes too long, with a gap that is enough."""
    lines = range(1, MAX_REFRESH_LINES + 1)
    n = bisect.bisect_right(lines, MAX_REFRESH_S, key=lambda n: _refresh_time_s(n, width, height))
    if n == 0:
        return "set refresh_gap_m to 0 (no refresh walk) or use a smaller area"
    # 0.6 % more than needed, so that rounding to three digits (0.5 % at most) cannot make it too small.
    return f"use a refresh_gap_m of {1.006 * height / n:.3g} m or more, 0 (no refresh walk) or a smaller area"


def refresh_route(s):
    """Corner points ``(x, y)`` of the planned refresh walk in walking order, or None without one.

    ValueError when it takes longer than ``MAX_REFRESH_S``.
    """
    gap, width, height = float(s.refresh_gap_m), float(s.width_m), float(s.height_m)
    if gap == 0.0:
        return None
    ratio = height / gap
    n = max(1, math.ceil(round(ratio, 9))) if ratio <= MAX_REFRESH_LINES else math.inf  # rounded as in make_grid
    if n > MAX_REFRESH_LINES or _refresh_time_s(n, width, height) > MAX_REFRESH_S:
        raise ValueError(f"the refresh walk would take longer than {MAX_REFRESH_S / 3600:g} hours; "
                         + _shorter_refresh(width, height))
    line_y = (np.arange(n) + 0.5) * height / n
    ends = np.tile([0.0, width], (n, 1))
    ends[1::2] = ends[1::2, ::-1]  # every other line is walked back
    return ends.ravel(), np.repeat(line_y, 2)


def check_walks(s):
    """Refuse with ValueError every setting :func:`simulate_walks` cannot use, before any work."""
    _check_settings(s)
    channel_frequency_mhz(s.sub_band, s.bw_khz)
    frame_s, n_frames = update_timing(s)
    if not frame_s * n_frames <= MAX_INTERVAL_S:
        raise ValueError(f"one frame per station would take {frame_s:.4g} s, more than the longest walk "
                         f"({MAX_INTERVAL_S:g} s); gap_ms {float(s.gap_ms):g} is too long")
    refresh_route(s)


class _Path:
    """A person on straight segments between corner points: where they are and which way they walk at any time."""

    def __init__(self, times, x, y, direction, standing):
        # times, x and y of the corner points; direction and standing of the segments between them
        self._times, self._x, self._y = np.asarray(times), np.asarray(x), np.asarray(y)
        self._direction, self._standing = np.asarray(direction), np.asarray(standing)

    @property
    def duration_s(self):
        return float(self._times[-1])

    def _segment(self, t):
        return np.clip(np.searchsorted(self._times, t, side="right") - 1, 0, self._direction.size - 1)

    def position(self, t):
        # np.interp can pass the end of a segment by rounding, and nobody may leave the area.
        return tuple(np.clip(np.interp(t, self._times, c), c.min(), c.max()) for c in (self._x, self._y))

    def direction(self, t):
        return self._direction[self._segment(t)]

    def stays(self, t):
        """For increasing times ``t``: whether the person has stood still since the time before."""
        segment = self._segment(t)
        return self._standing[segment] & (np.diff(segment, prepend=-1) == 0)


def _walk_path(s, duration_s, rng):
    """One random walk that lasts at least ``duration_s``."""
    size = (float(s.width_m), float(s.height_m))
    turn = math.radians(float(s.facing_spread_deg)) * rng.standard_normal()
    here = rng.uniform(0.0, size)
    times, points, direction, standing = [0.0], [here], [], []
    while times[-1] < duration_s:
        goal = rng.uniform(0.0, size)
        speed = rng.uniform(*WALK_SPEED_MPS)
        stands = rng.random() < STAND_SHARE
        stand_s = rng.uniform(*STAND_S)
        dx, dy = goal - here
        times.append(times[-1] + math.hypot(dx, dy) / speed)
        points.append(goal)
        direction.append(math.atan2(dy, dx) + turn)
        standing.append(False)
        if stands:
            times.append(times[-1] + stand_s)
            points.append(goal)
            direction.append(direction[-1])
            standing.append(True)
        here = goal
    x, y = np.transpose(points)
    return _Path(times, x, y, direction, standing)


def _refresh_path(corners):
    x, y = corners
    dx, dy = np.diff(x), np.diff(y)
    times = np.concatenate(([0.0], np.cumsum(np.hypot(dx, dy)))) / REFRESH_SPEED_MPS
    return _Path(times, x, y, np.arctan2(dy, dx), np.zeros(dx.size, dtype=bool))


def _stray(t, rng):
    """Smooth random distance (dx, dy) from the planned route at the times ``t``, ``STRAY_M`` rms in all."""
    rate = rng.normal(0.0, 1.0 / STRAY_TIME_S, (2, _STRAY_COSINES))
    phase = rng.uniform(0.0, 2.0 * math.pi, (2, _STRAY_COSINES))
    amplitude = STRAY_M / math.sqrt(2.0) * math.sqrt(2.0 / _STRAY_COSINES)
    return tuple(amplitude * np.cos(t[:, None] * rate[i] + phase[i]).sum(axis=1) for i in range(2))


class _Receiver:
    """Turns the places where a person receives frames into the RSSI of the updates."""

    def __init__(self, s, n_frames, rng, stop):
        self._s, self._n_frames, self._rng, self._stop = s, n_frames, rng, stop
        self._stations = _station_positions(s)
        self._frequency = channel_frequency_mhz(s.sub_band, s.bw_khz)
        self._noise_dbm = float(noise_floor_dbm(s.bw_khz, s.noise_figure_db))

    def updates(self, x, y, facing, stays, fields):
        """Mean RSSI per update and station, ``(updates, 4)``, nan for a station with no received frame.

        ``x``, ``y``, ``facing`` and ``stays`` (standing still since the frame before) hold one value per frame;
        ``fields`` are the station fields subtracted from the received power.
        """
        s = self._s
        gain = multipath_gain_db(s.k_factor, (x.size, N_STATIONS), self._rng)
        gain = gain[np.maximum.accumulate(np.where(stays, 0, np.arange(x.size)))]
        fading = gain + self._rng.normal(0.0, float(s.frame_noise_db), (x.size, N_STATIONS))
        power = np.empty((x.size, N_STATIONS))
        for start in range(0, x.size, _FRAMES_PER_PART):
            stop_point(self._stop)
            part = slice(start, start + _FRAMES_PER_PART)
            px, py = x[part], y[part]
            power[part] = (_base_power_dbm(s, px, py, self._stations, self._frequency)
                           - sum(station_values(f, px, py) for f in fields)
                           - _body_loss_db(float(s.body_loss_db), px, py, self._stations, facing[part])
                           + fading[part])
        received = power - self._noise_dbm >= SNR_LIMIT_DB[int(s.sf)]
        reported = np.asarray(reported_rssi(power, self._noise_dbm)) + float(s.rssi_offset_db)
        shape = (-1, self._n_frames, N_STATIONS)
        count = received.reshape(shape).sum(axis=1)
        total = np.where(received, reported, 0.0).reshape(shape).sum(axis=1)
        # A path loss too large to compute is a frame that does not arrive, as in the scan; only a received power can
        # be too large.
        if not np.all(np.isfinite(total)):
            raise ValueError("the received power on the walks is too large to compute; check tx_dbm, gain_dbi, "
                             "sigma_db, time_sigma_db, drift_sigma_db and frame_noise_db")
        return np.where(count > 0, total / np.maximum(count, 1), np.nan)


def simulate_walks(settings, stop=None):
    """Simulate the walks and the refresh walk of ``settings``; returns :class:`SimulatedWalks`.

    ``stop`` (optional) is called before every part of the work (at most about a second each); when it returns True,
    :class:`~lorasim.sweeps.Cancelled` is raised. ValueError for settings :func:`check_walks` refuses.
    """
    check_walks(settings)
    check_stop(stop)
    # Extreme but valid settings may overflow inside numpy; the RSSI is checked instead.
    with np.errstate(over="ignore", divide="ignore", invalid="ignore", under="ignore"):
        return _simulate_walks(settings, stop)


def _simulate_walks(s, stop):
    frame_s, n_frames = update_timing(s)
    interval_s = n_frames * frame_s

    def middles(n):
        return (np.arange(n) + 0.5) * interval_s

    def frame_times(n):
        return (np.arange(n * n_frames) + 0.5) * frame_s

    def fields(sigma_db, rng):
        return station_shadows(N_STATIONS, sigma_db, s.correlation_distance_m, s.rho, rng)

    rng = np.random.default_rng([int(s.seed), 6])
    drift = fields(s.drift_sigma_db, rng)
    # The fields of simulate: each is the first draw of its generator.
    since_scan = [fields(s.sigma_db, np.random.default_rng(int(s.seed))),
                  fields(s.time_sigma_db, np.random.default_rng([int(s.seed), 5]))]
    receiver = _Receiver(s, n_frames, rng, stop)

    n = max(1, math.floor(60.0 * float(s.track_minutes) / interval_s))
    paths = [_walk_path(s, n * interval_s, rng) for _ in range(int(s.track_walks))]
    time_s, t = middles(n), frame_times(n)
    rssi = [receiver.updates(*path.position(t), path.direction(t), path.stays(t), [*since_scan, drift])
            for path in paths]
    true_x, true_y = np.stack([path.position(time_s) for path in paths], axis=1)

    refresh_time_s, planned_x, planned_y, planned_facing = 0.0, np.empty(0), np.empty(0), np.empty(0)
    refresh_rssi = np.empty((0, N_STATIONS))
    corners = refresh_route(s)
    if corners is not None:
        path = _refresh_path(corners)
        refresh_time_s = path.duration_s
        r = math.floor(refresh_time_s / interval_s)
        planned_x, planned_y = path.position(middles(r))
        planned_facing = path.direction(middles(r))
        t = frame_times(r)
        (x, y), (dx, dy) = path.position(t), _stray(t, rng)
        refresh_rssi = receiver.updates(x + dx, y + dy, path.direction(t), path.stays(t), since_scan)

    return SimulatedWalks(
        interval_s=interval_s, time_s=time_s, true_x=true_x, true_y=true_y,
        facing=np.stack([path.direction(time_s) for path in paths]), rssi=np.stack(rssi),
        refresh_time_s=refresh_time_s, refresh_x=planned_x, refresh_y=planned_y, refresh_facing=planned_facing,
        refresh_rssi=refresh_rssi,
    )
