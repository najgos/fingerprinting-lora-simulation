"""The virtual receiver, for trials without hardware: recordings of a scan and of a walk as the real one writes them,
and its live position on walks, all in the simulated world.

:func:`simulate_scan`: the person stands at every node of the plan and faces +x, +y, -x and -y in turn. A frame arrives
with the power of a scan frame in ``lorasim.simulation``: path loss, shadowing, body loss, multipath and frame noise.
The receiver is held in front of the body, so a quarter turn moves it by about a wavelength: every direction has a
multipath of its own.

The shadowing fields are those ``lorasim.simulation`` and ``lorasim.walks`` draw for the same seed and propagation
settings, so later walks take place in the world of the scan. The settings that describe what happens after the scan
(the change over time, the receiver offset) do not act here. The multipath and the frame noise come from
``numpy.random.default_rng([seed, 8])``, station by station, first the multipath, then the noise. The 8 is used nowhere
else: 5 and 6 make the simulated world, 7 belongs to the tracker (numpy takes [seed, 7] and [seed, 7, 0] as the same).

:func:`simulate_live`: the walks are those of ``lorasim.walks`` without a refresh walk. The receiver itself is
``lorasim.live_position``: it gets the map file and the RSSI of the walks. Its random numbers come from
``numpy.random.default_rng([seed, 9, walk])``, the walks counted from 0.

:func:`simulate_walk`: a person walks along a route in the world of ``lorasim.walks`` with the same seed
(:func:`~lorasim.walks.simulate_checkpoint_walk`), and the receiver records it. Everything about walk number N comes
from ``numpy.random.default_rng([seed, 10, N])`` and its live position from ``[seed, 11, N]``, so the world, and what
the receiver hears, are the same with and without a map.
"""
import dataclasses
import math
from dataclasses import dataclass

import numpy as np

from lorasim.export import _write_lines
from lorasim.live_position import LivePosition
from lorasim.radio import SNR_LIMIT_DB, channel_frequency_mhz, noise_floor_dbm, reported_rssi
from lorasim.recordings import RSSI_RANGE_DBM, SCAN_HEADER
from lorasim.routes import MAX_WALK_MS
from lorasim.shadowing import station_shadows, station_values
from lorasim.simulation import N_STATIONS, _base_power_dbm, _body_loss_db, _check_settings, _frame_power_dbm
from lorasim.sites import DIRECTIONS, SITE_FIELDS, _metres
from lorasim.sweeps import stop_point, stoppable
from lorasim.tracking import position_errors
from lorasim.walk_recordings import WALK_HEADER, update_rssi
from lorasim.walks import simulate_checkpoint_walk, simulate_walks

MAX_SCAN_FRAMES = 1_000_000  # per station: 46 days of measuring at 1 % duty cycle; keeps the memory below ~1 GB
SNR_STEP_DB, CHIP_SNR_RANGE_DB = 0.25, (-32.0, 31.75)  # the radio chip reports the SNR in one signed byte
_NODES_PER_PART = 2000  # computed between two calls of ``stop``


def simulate_scan(site, settings, stop=None, progress=None):
    """The rows of a scan of ``site`` in the form of ``scan.csv``, without the header.

    ``settings`` gives the seed, the propagation and the body loss; its area, stations and radio are replaced by those
    of the site. ``stop`` as in :func:`~lorasim.sweeps.stop_point`, asked several times a second; ``progress``
    (optional) is called as often with a text that says how far it is. ValueError for settings that are not allowed or a
    scan above ``MAX_SCAN_FRAMES``.
    """
    s = _at_site(site, settings)
    _check_settings(s)
    sent = site.frames_per_direction
    total = len(site.nodes) * DIRECTIONS * sent
    if total > MAX_SCAN_FRAMES:
        raise ValueError(f"the scan of the site {site.name!r} would have {total} frames per station, more than "
                         f"{MAX_SCAN_FRAMES}; use a site with fewer nodes or fewer frames per direction")
    # Extreme but valid settings may overflow inside numpy; the RSSI is checked instead.
    with np.errstate(over="ignore", divide="ignore", invalid="ignore", under="ignore"):
        received, rssi, snr = _receive(site, s, stop, progress)
    rows = []
    n = len(received)
    for i in stoppable(range(n), stop, _counted(progress, "virtual scan", n, "measurements"), every=50):
        place = f"{i // DIRECTIONS + 1},{i % DIRECTIONS + 1}"
        rows.append(f"{place},0,0,,")
        # In one cycle every station sends once.
        rows += [f"{place},{j + 1},{f + 1},{rssi[i, f, j]},{snr[i, f, j]}" for f, j in np.argwhere(received[i])]
        rows.append(f"{place},0,{sent},,")
    stop_point(stop)
    return rows


def _counted(progress, what, total, unit):
    """What calls ``progress``, if there is one, with a text about how many of the ``total`` are done."""
    return None if progress is None else lambda done: progress(f"{what}: {done} of {total} {unit}")


def _at_site(site, settings):
    """``settings`` with the area, the stations and the radio of the ``site``."""
    return dataclasses.replace(settings, **{name: getattr(site.settings, name) for name in SITE_FIELDS})


def _receive(site, s, stop, progress):
    """``(received, RSSI, SNR)`` of every frame, each (nodes x directions, frames, stations)."""
    x, y = site.nodes.T
    noise_dbm = float(noise_floor_dbm(s.bw_khz, s.noise_figure_db))
    shadows = station_shadows(N_STATIONS, s.sigma_db, s.correlation_distance_m, s.rho,
                              np.random.default_rng(int(s.seed)))
    said = _counted(progress, "virtual scan", x.size, "nodes")
    shadow = np.empty((x.size, N_STATIONS))
    for start in range(0, x.size, _NODES_PER_PART):
        stop_point(stop)
        part = slice(start, start + _NODES_PER_PART)
        shadow[part] = station_values(shadows, x[part], y[part])
        if said is not None:
            said(min(part.stop, x.size))
    mean = _base_power_dbm(s, x, y, site.stations, channel_frequency_mhz(s.sub_band, s.bw_khz)) - shadow
    facings = [math.pi / 2 * i for i in range(DIRECTIONS)]
    mean = np.stack([mean - _body_loss_db(float(s.body_loss_db), x, y, site.stations, facing) for facing in facings],
                    axis=1).reshape(-1, N_STATIONS)
    rng = np.random.default_rng([int(s.seed), 8])
    power = np.stack([_frame_power_dbm(s, mean[:, j], site.frames_per_direction, 1, rng)
                      for j in stoppable(range(N_STATIONS), stop, every=1)], axis=2)
    received = power - noise_dbm >= SNR_LIMIT_DB[int(s.sf)]
    rssi = np.asarray(reported_rssi(power, noise_dbm))
    if not np.all(np.isfinite(rssi[received])):
        raise ValueError("the received power is too large to compute; check tx_dbm, gain_dbi, sigma_db, "
                         "frame_noise_db and the path loss at short distances")
    return received, np.clip(rssi, *RSSI_RANGE_DBM) + 0.0, _reported_snr(power - noise_dbm)


def _reported_snr(snr):
    # + 0.0 turns -0.0 into 0.0, here and above.
    return np.clip(np.round(snr / SNR_STEP_DB) * SNR_STEP_DB, *CHIP_SNR_RANGE_DB) + 0.0


def save_scan(site, rows, path):
    """Write the ``rows`` of :func:`simulate_scan` with the header of a scan; an existing file is overwritten."""
    _write_lines(path, ["#lorasim-scan,1", f"#site,{site.id}", SCAN_HEADER, *rows])


@dataclass
class LiveWalks:
    """Result of :func:`simulate_live`: the truth about the walks, the live positions and their errors."""

    interval_s: float  # duration of an update
    time_s: np.ndarray  # (updates,) middle of every update
    true_x: np.ndarray  # (walks, updates) m, as all positions below
    true_y: np.ndarray
    live_x: np.ndarray
    live_y: np.ndarray
    mean_live_m: float  # errors as in lorasim.tracking.track, without the first minute
    p90_live_m: float


def live_positions(device_map, updates, rng, stop=None, progress=None):
    """The positions (n, 2) in m that a receiver with the ``device_map`` shows after each of the ``updates``, the RSSI
    (n, 4) with nan for no frame. They are not finite when the numbers in the map are too large to compute with.
    ``stop`` as in :func:`~lorasim.sweeps.stop_point`, asked before every update; ``progress`` (optional) is called with
    the number of updates done, after every update."""
    receiver = LivePosition(device_map, rng)
    positions = np.empty((len(updates), 2))
    with np.errstate(over="ignore", divide="ignore", invalid="ignore", under="ignore"):
        for i, rssi in enumerate(updates):
            stop_point(stop)
            positions[i] = receiver.update(rssi)
            if progress is not None:
                progress(i + 1)
    return positions


def simulate_live(site, device_map, settings, progress=None):
    """Simulated walks at the ``site`` and the live position of a receiver that knows only the ``device_map``.

    ``settings`` gives the seed, the propagation, the real-world effects and the walks; its area, stations and radio are
    replaced by those of the site, and there is no refresh walk. ``progress`` as for :func:`simulate_scan`. ValueError
    for settings that are not allowed. The positions are not finite when the numbers in the map are too large to compute
    with.
    """
    s = dataclasses.replace(_at_site(site, settings), refresh_gap_m=0.0)
    world = simulate_walks(s, progress=_counted(progress, "simulated walks", s.track_walks, "done"))
    live = np.empty((*world.true_x.shape, 2))
    said = _counted(progress, "live position", world.true_x.size, "updates")
    for walk, updates in enumerate(world.rssi):
        before = walk * len(updates)
        live[walk] = live_positions(device_map, updates, np.random.default_rng([int(s.seed), 9, walk]), None,
                                    None if said is None else lambda done, before=before: said(before + done))
    mean, p90 = position_errors(world.time_s, world.true_x, world.true_y, live[..., 0], live[..., 1])
    return LiveWalks(interval_s=world.interval_s, time_s=world.time_s, true_x=world.true_x, true_y=world.true_y,
                     live_x=live[..., 0], live_y=live[..., 1], mean_live_m=mean, p90_live_m=p90)


@dataclass
class RecordedWalk:
    """Result of :func:`simulate_walk`."""

    map_id: str | None
    end_ms: int
    live: np.ndarray  # (n, 2) m, one row per live row of the recording
    rows: list  # of the recording, without its header


def simulate_walk(site, route, settings, number=1, device_map=None, stop=None, progress=None):
    """The :class:`RecordedWalk` of walk ``number`` along the ``route`` at the ``site``.

    ``settings`` as for :func:`simulate_scan`, and what changed since the scan acts too: the change over time, the
    receiver offset, the change since the refresh walk and the turn of the body. With a ``device_map``, whose timing
    must be that of the site, the receiver also shows its position. ``stop`` and ``progress`` as for
    :func:`simulate_scan`. ValueError for settings that are not allowed, a walk that is too long for a recording or
    shorter than one update, or one where no station is heard. The live positions are not finite when the numbers in the
    map are too large to compute with.
    """
    s = _at_site(site, settings)
    walk = simulate_checkpoint_walk(s, *route.points.T, site.period_ms, np.random.default_rng(
        [int(s.seed), 10, number]), MAX_WALK_MS, stop, None if progress is None else lambda done, total: progress(
            f"virtual walk: {done} of {total} frames"))
    update_ms = site.frames_per_update * site.period_ms
    n = walk.end_ms // update_ms
    if n == 0:
        raise ValueError(f"the walk is too short: it lasts {walk.end_ms / 1000:g} s, one update "
                         f"{update_ms / 1000:g} s; take a longer route")
    if not walk.time_ms.size:
        raise ValueError("no station is heard on the walk, so the receiver would not start it")
    if walk.time_ms[0] >= n * update_ms:
        raise ValueError("no station is heard in a whole update of the walk; take a longer route")
    # The RSSI of a real chip has steps of 0.5 dB; the receiver offset may be any number, which 0.01 dB is enough for.
    rssi = np.round(np.clip(walk.rssi, *RSSI_RANGE_DBM), 2) + 0.0
    live_rows, live = [], np.empty((0, 2))
    if device_map is not None:
        updates = update_rssi(zip(walk.time_ms // update_ms, walk.station, rssi, strict=True), n, stop)
        live_rows, live = _live_rows(device_map, updates, update_ms, np.random.default_rng([int(s.seed), 11, number]),
                                     stop, _counted(progress, "live position", n, "updates"))
    rows = [*live_rows,
            *((int(ms), f"{ms},frame,{j + 1},,,{level},{ratio}") for ms, j, level, ratio in
              stoppable(zip(walk.time_ms, walk.station, rssi, _reported_snr(walk.snr), strict=True), stop,
                        _counted(progress, "recording", len(walk.time_ms), "frames"))),
            *((ms, f"{ms},point,{i + 1},{_metres(route.points[i, 0])},{_metres(route.points[i, 1])},,")
              for ms, i in walk.presses)]
    rows.sort(key=lambda row: row[0])
    stop_point(stop)
    return RecordedWalk(map_id=None if device_map is None else device_map.id, end_ms=walk.end_ms, live=live,
                        rows=[*(text for _, text in rows), f"{walk.end_ms},end,,,,,"])


def _live_rows(device_map, updates, update_ms, rng, stop, progress):
    """``(rows, positions)`` the receiver shows, from the first update on in which a station of the map was heard. A
    row is ``(time in ms, text)``."""
    rows, live = [], []
    positions = live_positions(device_map, updates, rng, stop, progress)
    for update, (rssi, (x, y)) in enumerate(stoppable(zip(updates, positions, strict=True), stop), start=1):
        heard = np.count_nonzero(np.isfinite(rssi) & device_map.usable)
        if heard or live:
            live.append((x, y))
            rows.append((update * update_ms, f"{update * update_ms},live,{heard},{_metres(x)},{_metres(y)},,"))
    return rows, np.reshape(live, (-1, 2))


def save_walk(site, walk, path):
    """Write the :class:`RecordedWalk` with the header of a walk; an existing file is overwritten."""
    _write_lines(path, ["#lorasim-walk,1", f"#site,{site.id}", f"#map,{walk.map_id or 'none'}",
                        f"#period,{site.period_ms}", f"#update,{site.frames_per_update}", WALK_HEADER,
                        *walk.rows])
