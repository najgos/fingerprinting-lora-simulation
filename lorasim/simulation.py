"""Scan, localization and timing: the fingerprinting simulation of four stations and one receiver.

One frame from station s at position x is received with

    P_rx = tx + 2·gain − PL − S_s(x) − T_s(x) − B_s(x) + g + n

PL the path loss of the model (two-ray on the horizontal distance with both heights, free space and
log-distance on the 3-D distance), S_s the station's shadowing field (the same fields for the scan and the
localization, evaluated at the receiver's own position), T_s the change over time between the scan and the
localization (a second set of station fields with ``time_sigma_db``, at the test points only), B_s the body loss
``body_loss_db · (1 − cos(θ_s − φ)) / 2`` with θ_s the direction from the receiver to the station and φ one
facing direction per grid node and per test point (``body_loss_db / 2`` for a station at horizontal distance 0),
g the multipath gain in dB of :func:`multipath_frames_db` and n the frame noise; g and n are independent for
every station, point and position; over the frames of one station at one point the frame noise and the per-frame
multipath part follow x_f = r·x_(f−1) + √(1 − r²)·e_f with r = ``frame_correlation`` (independent at r = 0).
A frame is received when P_rx − noise floor reaches the SNR limit of the spreading factor; its reported value is
``reported_rssi(P_rx, noise floor)``, plus ``rssi_offset_db`` for the localization receiver. A fingerprint is the
mean of the reported values of the received frames; a station with none is stored as ``NO_SIGNAL_DBM`` with 0
frames.

Timing (scan of N frames per station, localization of N_loc frames, T_air time on air, duty cycle of the
sub-band): transmission time n_nodes · 4·N·(T_air + gap); scan time n_nodes · max(4·N·(T_air + gap),
N·T_air / duty cycle); one localization 4·N_loc·(T_air + gap); localizations per hour
floor(min(3600 · duty cycle / (N_loc·T_air), 3600 / one localization)). The scan time also holds the walking
time, the serpentine route over the grid rows (``ny · width + height``) / ``walk_speed_mps`` (0 at speed 0), and
the set-up time n_nodes · ``setup_s``; transmission and localization times do not include them.

Random numbers come from ``numpy.random.default_rng(seed)`` in this order: the shadowing fields, the test
points (x, then y), then per station the multipath and the frame noise of the scan, then the same for
the localization. The real-world effects draw from a separate generator, ``numpy.random.default_rng([seed, 5])``:
first the change-over-time fields, then the facing directions φ of the grid nodes in map order, then those of the
test points (all always drawn, so later draws do not depend on whether an effect is on). The frame correlation
transforms the draws and adds none, so with every effect off the results are exactly those of the ideal model.

The tracking settings (``drift_sigma_db`` to ``track_delay_s``) are checked here but change nothing in ``simulate``;
``lorasim.walks`` uses them.
"""
import dataclasses
import math
from dataclasses import dataclass, field

import numpy as np

from lorasim._checks import check_count, check_finite, check_fraction, check_positive
from lorasim.localization import METHODS, locate
from lorasim.multipath import _k_linear, correlate_frames, multipath_frames_db
from lorasim.propagation import GROUND_WATER, MODELS, path_loss_db
from lorasim.radio import (
    BANDWIDTHS_KHZ,
    ERP_BELOW_EIRP_DB,
    SNR_LIMIT_DB,
    SPREADING_FACTORS,
    channel_frequency_mhz,
    noise_floor_dbm,
    reported_rssi,
    sub_band,
    time_on_air_ms,
)
from lorasim.shadowing import station_shadows, station_values

N_STATIONS = 4
MAX_NODES = 40_000
NO_SIGNAL_DBM = -140.0  # stored for a station with no received frame
MAX_PAYLOAD_BYTES = 255  # LoRa payload length field is one byte
MAX_FRAME_SAMPLES = 10_000_000  # points x frames (or positions) per station, keeps the memory below ~1 GB
_SHADOW_POINTS_PER_PART = 8192  # computed between two calls of ``stop``; a field's values do not depend on it
MAX_TRACK_WALKS = 50
MAX_TRACK_MINUTES = 60.0
MAX_TRACK_DELAY_S = 600.0
MAX_ABS_POWER_DB = 1000.0  # beyond any real power; keeps 10**(dBm / 10) and the RSSI sums finite
MAX_SPREAD_DB = 100.0  # beyond any real scatter; at 1000 dB a frame 3 standard deviations up overflows 10**(dBm / 10)


@dataclass
class Settings:
    """All settings of one simulation; the defaults are the preset "Open area, line of sight (two-ray)"."""

    # area and requested grid spacing, m
    width_m: float = 100.0
    height_m: float = 100.0
    spacing_m: float = 5.0
    # None = corners s1 (0, 0), s2 (width, 0), s3 (0, height), s4 (width, height); or 4 (x, y) in m
    stations: tuple | None = None
    h_station_m: float = 2.0
    h_receiver_m: float = 1.2
    # radio
    sub_band: str = "868.0-868.6"
    sf: int = 7
    bw_khz: int = 125
    payload_bytes: int = 10
    gap_ms: float = 10.0
    tx_dbm: float = 13.0
    gain_dbi: float = 3.0  # the same antenna gain at the station and the receiver
    noise_figure_db: float = 6.0
    # propagation
    model: str = "two-ray"
    ground: str = "moist"
    d0_m: float = 1.0  # log-distance only
    pl0_db: float | None = None  # log-distance only; None = free-space loss at d0
    n: float = 2.0  # log-distance only
    sigma_db: float = 4.0
    correlation_distance_m: float = 10.0
    rho: float = 0.5
    k_factor: float | str = 9.0  # dB, or "rayleigh" / "none"
    frame_share: float = 0.0  # share of the multipath power new in every frame
    frame_noise_db: float = 2.0
    # frames per station and receiver positions per node / test point
    scan_frames: int = 20
    loc_frames: int = 20
    scan_positions: int = 1
    loc_positions: int = 1
    # evaluation
    test_points: int = 500
    method: str = "wknn"
    k: int = 4
    seed: int = 1
    # real-world effects, all off by default
    time_sigma_db: float = 0.0  # change over time between the scan and the localization, dB
    body_loss_db: float = 0.0  # loss for a station straight behind the person, dB
    rssi_offset_db: float = 0.0  # added to every RSSI the localization receiver reports, dB
    walk_speed_mps: float = 0.0  # walking speed between grid nodes; 0 = walking not counted
    setup_s: float = 0.0  # set-up time per grid node, s
    frame_correlation: float = 0.0  # correlation of the per-frame random parts of consecutive frames, 0-1
    # tracking a walking person; the first two are real-world effects that act only on the tracking
    drift_sigma_db: float = 0.0  # change over time after the refresh walk, dB
    facing_spread_deg: float = 0.0  # std. dev. of a walk's constant angle between walking direction and body
    refresh_gap_m: float = 10.0  # largest distance between the lines of the refresh walk; 0 = no refresh walk
    track_walks: int = 8  # simulated walks
    track_minutes: float = 10.0  # length of a walk
    track_delay_s: float = 40.0  # delay of the second, more accurate position


# The values of the real-world effects in the preset "realistic" (assumptions, see DEFAULT_SOURCES).
REALISTIC_EFFECTS = {"time_sigma_db": 3.0, "body_loss_db": 10.0, "rssi_offset_db": 3.0, "walk_speed_mps": 1.0,
                     "setup_s": 10.0, "frame_correlation": 0.9, "drift_sigma_db": 1.0, "facing_spread_deg": 10.0}

PRESETS = {
    "open-two-ray": Settings(),
    "free-space": Settings(model="log-distance", n=2.0, pl0_db=None, sigma_db=0.0, k_factor="none",
                           frame_noise_db=0.0),
    "realistic": Settings(**REALISTIC_EFFECTS),
}


# Source of every default of Settings: a reference named in the project's goal, or "assumption" with the
# reason the value was chosen.
DEFAULT_SOURCES = {
    "width_m": "assumption: a 100 m x 100 m site",
    "height_m": "assumption: a 100 m x 100 m site",
    "spacing_m": "assumption: 5 m; 441 nodes keep the scan time near 10 h",
    "stations": "assumption: the four corners give the widest geometry and cover the whole area",
    "h_station_m": "assumption: a light mast that one person can set up",
    "h_receiver_m": "assumption: a receiver held in the hand at about chest height",
    "sub_band": "ERC/REC 70-03 Annex 1 (868.0-868.6 MHz, 1 % duty cycle, 25 mW e.r.p.); channel 868.1 MHz "
                "of LoRaWAN EU868",
    "sf": "assumption: the shortest time on air, so the most frames per duty cycle",
    "bw_khz": "assumption: 125 kHz, the narrowest LoRa bandwidth and the lowest noise floor",
    "payload_bytes": "assumption: a short frame with a station id and a counter",
    "gap_ms": "assumption: time for the next station to switch to transmit",
    "tx_dbm": "assumption: with 3 dBi it gives 24.3 mW e.r.p., just below the 25 mW limit of ERC/REC 70-03",
    "gain_dbi": "assumption: a small whip or dipole antenna",
    "noise_figure_db": "assumption: a typical noise figure of a LoRa receiver module",
    "model": "assumption: open flat ground with line of sight, where the ground reflection dominates",
    "ground": "ITU-R P.527-6 soil model, silty loam at 23 C; assumption: moist soil (30 % water)",
    "d0_m": "assumption: the usual 1 m reference distance (log-distance only)",
    "pl0_db": "ITU-R P.525: free-space loss at d0 (log-distance only)",
    "n": "ITU-R P.525: exponent 2 of free space (log-distance only)",
    "sigma_db": "3GPP TR 38.901, UMi street canyon LOS: shadow fading standard deviation 4 dB",
    "correlation_distance_m": "3GPP TR 38.901, UMi street canyon LOS: shadow fading correlation distance 10 m",
    "rho": "3GPP TR 36.942: shadowing correlation 0.5 between base stations",
    "k_factor": "3GPP TR 38.901, UMi street canyon LOS: Ricean K-factor 9 dB",
    "frame_share": "assumption: a receiver held still, so the multipath changes only between positions",
    "frame_noise_db": "assumption: frame-to-frame RSSI scatter of a few dB beyond multipath",
    "scan_frames": "assumption: 20 frames per station average the noise down by a factor of about 4.5",
    "loc_frames": "assumption: the same number of frames as the scan",
    "scan_positions": "assumption: one receiver position per node",
    "loc_positions": "assumption: one receiver position per test point",
    "test_points": "assumption: enough test points for stable statistics in a few seconds",
    "method": "assumption: WkNN is more accurate than NN between the grid nodes",
    "k": "assumption: 4 neighbours, the corners of a grid cell",
    "seed": "assumption: a fixed seed, so a run can be repeated",
    "time_sigma_db": "assumption: off (the ideal model); the preset realistic uses 3 dB for changes of soil "
                     "moisture, vegetation, people and vehicles between the scan and the localization",
    "body_loss_db": "assumption: off (the ideal model); the preset realistic uses 10 dB for the body of the "
                    "person holding the receiver",
    "rssi_offset_db": "assumption: off (the ideal model); the preset realistic uses 3 dB for a different "
                      "receiver at the localization",
    "walk_speed_mps": "assumption: off (walking not counted); the preset realistic uses 1 m/s, a slow walk",
    "setup_s": "assumption: off (no set-up time); the preset realistic uses 10 s per grid node",
    "frame_correlation": "assumption: off (independent frames); the preset realistic uses 0.9 for a receiver "
                         "held still between consecutive frames",
    "drift_sigma_db": "assumption: off (the ideal model); the preset realistic uses 1 dB for what still changes "
                      "at the site after the refresh walk",
    "facing_spread_deg": "assumption: off (the body faces the walking direction); the preset realistic uses 10 "
                         "degrees for a receiver held a little to the side",
    "refresh_gap_m": "assumption: lines as far apart as the shadowing correlation distance; about 18 minutes of "
                     "walking on the default site",
    "track_walks": "assumption: 8 walks, enough for a stable mean error of one site",
    "track_minutes": "assumption: 10 minutes, several crossings of the default site",
    "track_delay_s": "assumption: 40 s, about ten later measurements that correct a position",
}


def preset_settings(name):
    """Settings of the preset ``name``: ``"open-two-ray"`` (the default), ``"free-space"`` or ``"realistic"``."""
    if name not in PRESETS:
        raise ValueError(f"preset must be one of {', '.join(PRESETS)}, got {name!r}")
    return dataclasses.replace(PRESETS[name])


def make_grid(width_m, height_m, spacing_m):
    """Grid nodes ``(x, y)`` as flat arrays, row by row (x fastest).

    ``ceil(width / spacing) + 1`` nodes per row, likewise per column, so the grid reaches all edges with a
    spacing not above the requested one. ValueError above ``MAX_NODES`` nodes.
    """
    nx, ny = _grid_shape(width_m, height_m, spacing_m)
    x = np.linspace(0.0, float(width_m), nx)
    y = np.linspace(0.0, float(height_m), ny)
    gx, gy = np.meshgrid(x, y)
    return gx.ravel(), gy.ravel()


def _grid_shape(width_m, height_m, spacing_m):
    width = float(check_positive(width_m, "width"))
    height = float(check_positive(height_m, "height"))
    spacing = float(check_positive(spacing_m, "grid spacing"))
    ratio_x, ratio_y = width / spacing, height / spacing
    # Each side has at least 2 nodes, so a ratio above MAX_NODES (or an overflow to inf) is too many nodes.
    if not (ratio_x <= MAX_NODES and ratio_y <= MAX_NODES):
        raise ValueError(f"the grid would have more than {MAX_NODES} nodes; use a larger spacing or a smaller area")
    # Rounding first keeps 1.1 / 0.1 = 11.000000000000002 from adding a node; a side much shorter than the
    # spacing still gets a node at each edge.
    nx = max(1, math.ceil(round(ratio_x, 9))) + 1
    ny = max(1, math.ceil(round(ratio_y, 9))) + 1
    if nx * ny > MAX_NODES:
        raise ValueError(f"the grid would have {nx} x {ny} = {nx * ny} nodes, more than {MAX_NODES}; "
                         "use a larger spacing or a smaller area")
    return nx, ny


@dataclass
class SimulationResult:
    """Result of :func:`simulate`: the map, the test points, the estimates, statistics and timing."""

    map_x: np.ndarray
    map_y: np.ndarray
    map_rssi: np.ndarray  # (n, 4) dBm
    map_frames: np.ndarray  # (n, 4) received frames
    test_x: np.ndarray
    test_y: np.ndarray
    test_rssi: np.ndarray  # (m, 4) dBm
    test_frames: np.ndarray  # (m, 4)
    est_x: np.ndarray
    est_y: np.ndarray
    errors_m: np.ndarray
    stations: tuple  # the four (x, y) station positions used, m
    n_nodes: int
    spacing_x_m: float
    spacing_y_m: float
    mean_error_m: float
    median_error_m: float
    p90_error_m: float
    max_error_m: float
    frame_loss_percent: float
    scan_time_s: float
    scan_transmit_s: float
    localization_time_s: float
    scan_walk_s: float  # walking between grid nodes, part of scan_time_s
    scan_setup_s: float  # set-up at the grid nodes, part of scan_time_s
    localizations_per_hour: int
    erp_mw: float
    erp_limit_mw: float
    warnings: list = field(default_factory=list)


def _number(value, name):
    if isinstance(value, bool) or not isinstance(value, (int, float, np.integer, np.floating)):
        raise ValueError(f"{name} must be a number, got {value!r}")
    return float(check_finite(value, name))


def _not_negative(value, name):
    value = _number(value, name)
    if value < 0:
        raise ValueError(f"{name} must not be negative, got {value:g}")
    return value


def _positive(value, name):
    value = _number(value, name)
    if value <= 0:
        raise ValueError(f"{name} must be greater than 0, got {value:g}")
    return value


def _choice(value, choices, name):
    if not isinstance(value, str) or value not in choices:
        raise ValueError(f"{name} must be one of {', '.join(str(c) for c in choices)}, got {value!r}")
    return value


def _station_positions(s):
    if s.stations is None:
        width, height = float(s.width_m), float(s.height_m)
        return [(0.0, 0.0), (width, 0.0), (0.0, height), (width, height)]
    try:
        stations = [tuple(p) for p in s.stations]
    except TypeError:
        raise ValueError(f"stations must be None or {N_STATIONS} (x, y) pairs, got {s.stations!r}") from None
    if len(stations) != N_STATIONS or any(len(p) != 2 for p in stations):
        raise ValueError(f"stations must be None or {N_STATIONS} (x, y) pairs, got {s.stations!r}")
    return [(_number(x, "station x"), _number(y, "station y")) for x, y in stations]


def _check_settings(s):
    """Validate ``s``; ValueError with a readable message for the first invalid setting."""
    if not isinstance(s, Settings):
        raise ValueError(f"settings must be a Settings object, got {type(s).__name__}")
    for name in ("width_m", "height_m", "spacing_m", "h_station_m", "h_receiver_m", "d0_m",
                 "correlation_distance_m"):
        _positive(getattr(s, name), name)
    for name in ("gap_ms", "noise_figure_db", "sigma_db", "frame_noise_db", "time_sigma_db", "body_loss_db",
                 "walk_speed_mps", "setup_s", "drift_sigma_db", "facing_spread_deg", "refresh_gap_m"):
        _not_negative(getattr(s, name), name)
    for name in ("sigma_db", "frame_noise_db", "time_sigma_db", "drift_sigma_db"):
        if float(getattr(s, name)) > MAX_SPREAD_DB:
            raise ValueError(f"{name} must not exceed {MAX_SPREAD_DB:g} dB, got {float(getattr(s, name)):g}")
    if abs(_number(s.rssi_offset_db, "rssi_offset_db")) > MAX_ABS_POWER_DB:
        raise ValueError(f"rssi_offset_db must be from {-MAX_ABS_POWER_DB:g} to {MAX_ABS_POWER_DB:g} dB, got "
                         f"{float(s.rssi_offset_db):g}")
    check_fraction(s.frame_correlation, "frame_correlation")
    for name in ("tx_dbm", "gain_dbi", "n"):
        _number(getattr(s, name), name)
    if abs(float(s.tx_dbm)) + abs(float(s.gain_dbi)) > MAX_ABS_POWER_DB:
        raise ValueError(f"|tx_dbm| + |gain_dbi| must not exceed {MAX_ABS_POWER_DB:g} dB, got "
                         f"{float(s.tx_dbm):g} dBm and {float(s.gain_dbi):g} dBi")
    if s.pl0_db is not None:
        _number(s.pl0_db, "pl0_db")
    sub_band(s.sub_band)
    if isinstance(s.sf, bool) or s.sf not in SPREADING_FACTORS:
        raise ValueError(f"sf must be one of {SPREADING_FACTORS}, got {s.sf!r}")
    if isinstance(s.bw_khz, bool) or s.bw_khz not in BANDWIDTHS_KHZ:
        raise ValueError(f"bw_khz must be one of {BANDWIDTHS_KHZ}, got {s.bw_khz!r}")
    check_count(s.payload_bytes, "payload_bytes", 0, MAX_PAYLOAD_BYTES)
    _choice(s.model, MODELS, "model")
    _choice(s.ground, tuple(GROUND_WATER), "ground")
    check_fraction(s.rho, "rho")
    check_fraction(s.frame_share, "frame_share")
    _k_linear(s.k_factor)
    for name in ("scan_frames", "loc_frames", "scan_positions", "loc_positions", "test_points", "k"):
        check_count(getattr(s, name), name, 1)
    check_count(s.track_walks, "track_walks", 1, MAX_TRACK_WALKS)
    if _positive(s.track_minutes, "track_minutes") > MAX_TRACK_MINUTES:
        raise ValueError(f"track_minutes must not exceed {MAX_TRACK_MINUTES:g}, got {s.track_minutes:g}")
    if _not_negative(s.track_delay_s, "track_delay_s") > MAX_TRACK_DELAY_S:
        raise ValueError(f"track_delay_s must not exceed {MAX_TRACK_DELAY_S:g}, got {s.track_delay_s:g}")
    _choice(s.method, METHODS, "method")
    check_count(s.seed, "seed", 0)
    _station_positions(s)


def _frame_power_dbm(s, mean_dbm, n_frames, n_positions, rng):
    """Received power of the frames of one station, shape (points, n_frames): ``mean_dbm`` of every point plus the
    multipath and the frame noise. Those of consecutive frames correlate with ``s.frame_correlation``."""
    correlation = float(s.frame_correlation)
    gain = multipath_frames_db(s.k_factor, s.frame_share, int(mean_dbm.size), int(n_positions), int(n_frames), rng,
                               frame_correlation=correlation)
    noise = correlate_frames(rng.normal(0.0, float(s.frame_noise_db), (mean_dbm.size, int(n_frames))), correlation)
    return mean_dbm[:, None] + gain + noise


def _fingerprints(s, px, py, shadows, base_dbm, n_frames, n_positions, noise_dbm, rng, change=None, body=None,
                  offset=0.0, stop=lambda: None):
    """Mean reported RSSI of the received frames and their count per point and station, each (points, 4).

    ``change`` and ``body`` (points, 4) are subtracted from the received power (the change over time T and the
    body loss B), or None; ``offset`` is added to every reported value (the receiver offset), without further
    rounding. ``stop`` is called before every part of the work.
    """
    shadow = np.empty((px.size, N_STATIONS))
    for start in range(0, px.size, _SHADOW_POINTS_PER_PART):
        stop()
        part = slice(start, start + _SHADOW_POINTS_PER_PART)
        shadow[part] = station_values(shadows, px[part], py[part])
    if change is not None:
        shadow = shadow + change
    if body is not None:
        shadow = shadow + body
    limit = SNR_LIMIT_DB[int(s.sf)]
    rssi = np.empty((px.size, N_STATIONS))
    frames = np.empty((px.size, N_STATIONS), dtype=int)
    for j in range(N_STATIONS):
        stop()
        prx = _frame_power_dbm(s, base_dbm[:, j] - shadow[:, j], n_frames, n_positions, rng)
        received = prx - noise_dbm >= limit
        reported = np.asarray(reported_rssi(prx, noise_dbm))
        if offset != 0.0:
            reported = reported + offset
        count = received.sum(axis=1)
        total = np.where(received, reported, 0.0).sum(axis=1)
        rssi[:, j] = np.where(count > 0, total / np.maximum(count, 1), NO_SIGNAL_DBM)
        frames[:, j] = count
        if not np.all(np.isfinite(rssi[:, j])):
            raise ValueError("the received power is too large to compute; check tx_dbm, gain_dbi, sigma_db, "
                             "frame_noise_db and the path loss at short distances")
    return rssi, frames


def _base_power_dbm(s, px, py, stations, frequency_mhz):
    """tx + 2·gain − path loss per point and station, shape (points, stations)."""
    horizontal = np.column_stack([np.hypot(px - sx, py - sy) for sx, sy in stations])
    loss = path_loss_db(s.model, horizontal, s.h_station_m, s.h_receiver_m, frequency_mhz, s.ground,
                        d0_m=s.d0_m, pl0_db=s.pl0_db, n=s.n)
    return float(s.tx_dbm) + 2 * float(s.gain_dbi) - np.asarray(loss)


def _body_loss_db(loss_db, px, py, stations, facing):
    """Body loss B per point and station, shape (points, stations): ``loss_db · (1 − cos(θ − φ)) / 2``.

    θ = atan2(y_s − y, x_s − x) is the direction from the receiver to the station and φ = ``facing`` the
    direction the person faces at that point; a station at horizontal distance 0 gives ``loss_db / 2``.
    """
    loss = np.empty((px.size, len(stations)))
    for j, (sx, sy) in enumerate(stations):
        dx, dy = sx - px, sy - py
        behind = loss_db * (1.0 - np.cos(np.arctan2(dy, dx) - facing)) / 2.0
        loss[:, j] = np.where((dx == 0.0) & (dy == 0.0), loss_db / 2.0, behind)
    return loss


def _walk_and_setup_s(s, ny, n_nodes):
    """Walking time along the scan route (0 at speed 0) and the set-up time at the grid nodes, in seconds.

    The route walks the ``ny`` grid rows of :func:`make_grid` (equal y, x fastest, as in map order) in a
    serpentine, end to end and turning at alternate ends, and steps up between the rows: ``ny · width + height``.
    """
    speed = float(s.walk_speed_mps)
    walk = (ny * float(s.width_m) + float(s.height_m)) / speed if speed > 0 else 0.0
    setup = n_nodes * float(s.setup_s)
    if not (math.isfinite(walk) and math.isfinite(setup)):
        raise ValueError("the walking or set-up time is too large to compute; use a higher walk_speed_mps or a "
                         "shorter setup_s")
    return walk, setup


def erp_check(s):
    """``(e.r.p., its limit in the sub-band, warnings)``, both in mW; one warning above the limit, else none."""
    limit_mw = sub_band(s.sub_band).erp_limit_mw
    erp_mw = 10.0 ** ((float(s.tx_dbm) + float(s.gain_dbi) - ERP_BELOW_EIRP_DB) / 10.0)
    warnings = []
    if erp_mw > limit_mw:
        warnings.append(f"e.r.p. {erp_mw:.1f} mW (Tx {float(s.tx_dbm):g} dBm + {float(s.gain_dbi):g} dBi "
                        f"- {ERP_BELOW_EIRP_DB} dB) exceeds the {limit_mw:g} mW limit of the "
                        f"{s.sub_band} MHz sub-band (ERC/REC 70-03)")
    return erp_mw, limit_mw, warnings


def simulate(settings):
    """Run the scan, the localizations at random test points and the timing; returns a ``SimulationResult``.

    Invalid settings raise ValueError. Above the e.r.p. limit of the sub-band the result holds a warning.
    """
    # Extreme but valid settings may overflow to inf inside numpy; the results are checked instead.
    with np.errstate(over="ignore", divide="ignore", invalid="ignore", under="ignore"):
        return _simulate(settings)


def _check_samples(n_points, n_frames, n_positions, what):
    samples = n_points * max(n_frames, n_positions)
    if samples > MAX_FRAME_SAMPLES:
        raise ValueError(f"the {what} would draw {samples} frame samples per station, more than "
                         f"{MAX_FRAME_SAMPLES}; use fewer frames, positions or points")


@dataclass
class _Scan:
    """The scan of a simulation and what the localization after it still needs."""

    stations: list
    map_x: np.ndarray
    map_y: np.ndarray
    map_rssi: np.ndarray
    map_frames: np.ndarray
    test_x: np.ndarray
    test_y: np.ndarray
    test_facing: np.ndarray
    shadows: list
    time_fields: list
    frequency_mhz: float
    noise_dbm: float
    rng: np.random.Generator  # its next draws are those of the localization


def scan_map(settings, stop=None):
    """``(stations, map_x, map_y, map_rssi, map_frames)`` of :func:`simulate`, without its localization.

    ``stop`` (optional) is called without arguments before every part of the work.
    """
    with np.errstate(over="ignore", divide="ignore", invalid="ignore", under="ignore"):
        scan = _scan(settings, stop or (lambda: None))
    return tuple(scan.stations), scan.map_x, scan.map_y, scan.map_rssi, scan.map_frames


def _scan(s, stop=lambda: None):
    _check_settings(s)
    frequency = channel_frequency_mhz(s.sub_band, s.bw_khz)
    map_x, map_y = make_grid(s.width_m, s.height_m, s.spacing_m)
    n_nodes = map_x.size
    if s.k > n_nodes:
        raise ValueError(f"k must not exceed the number of grid nodes ({n_nodes}), got {s.k}")
    _check_samples(n_nodes, s.scan_frames, s.scan_positions, "scan")
    _check_samples(s.test_points, s.loc_frames, s.loc_positions, "localization")
    stations = _station_positions(s)
    noise_dbm = float(noise_floor_dbm(s.bw_khz, s.noise_figure_db))

    rng = np.random.default_rng(int(s.seed))
    shadows = station_shadows(N_STATIONS, s.sigma_db, s.correlation_distance_m, s.rho, rng)
    test_x = rng.uniform(0.0, float(s.width_m), int(s.test_points))
    test_y = rng.uniform(0.0, float(s.height_m), int(s.test_points))

    # The real-world effects draw from their own generator, so the stage 4 draws never change: the change-over-
    # time fields, then the facing directions of the grid nodes (map order) and of the test points. All are
    # drawn even when their effect is off, so every draw keeps its place.
    effects_rng = np.random.default_rng([int(s.seed), 5])
    time_fields = station_shadows(N_STATIONS, s.time_sigma_db, s.correlation_distance_m, s.rho, effects_rng)
    map_facing = effects_rng.uniform(0.0, 2.0 * math.pi, n_nodes)
    test_facing = effects_rng.uniform(0.0, 2.0 * math.pi, int(s.test_points))
    body_loss = float(s.body_loss_db)
    map_body = _body_loss_db(body_loss, map_x, map_y, stations, map_facing) if body_loss > 0 else None
    map_rssi, map_frames = _fingerprints(s, map_x, map_y, shadows,
                                         _base_power_dbm(s, map_x, map_y, stations, frequency),
                                         s.scan_frames, s.scan_positions, noise_dbm, rng, body=map_body, stop=stop)
    return _Scan(stations=stations, map_x=map_x, map_y=map_y, map_rssi=map_rssi, map_frames=map_frames,
                 test_x=test_x, test_y=test_y, test_facing=test_facing, shadows=shadows, time_fields=time_fields,
                 frequency_mhz=frequency, noise_dbm=noise_dbm, rng=rng)


def _simulate(s):
    scan = _scan(s)
    band = sub_band(s.sub_band)
    nx, ny = _grid_shape(s.width_m, s.height_m, s.spacing_m)
    stations, map_x, map_y, map_rssi, map_frames = (scan.stations, scan.map_x, scan.map_y, scan.map_rssi,
                                                    scan.map_frames)
    n_nodes = map_x.size
    test_x, test_y = scan.test_x, scan.test_y
    body_loss = float(s.body_loss_db)
    test_body = _body_loss_db(body_loss, test_x, test_y, stations, scan.test_facing) if body_loss > 0 else None
    change = station_values(scan.time_fields, test_x, test_y) if float(s.time_sigma_db) > 0 else None
    test_rssi, test_frames = _fingerprints(s, test_x, test_y, scan.shadows,
                                           _base_power_dbm(s, test_x, test_y, stations, scan.frequency_mhz),
                                           s.loc_frames, s.loc_positions, scan.noise_dbm, scan.rng,
                                           change=change, body=test_body, offset=float(s.rssi_offset_db))

    est_x, est_y = locate(map_rssi, map_x, map_y, test_rssi, method=s.method, k=int(s.k))
    errors = np.hypot(est_x - test_x, est_y - test_y)

    sent = map_frames.size * s.scan_frames + test_frames.size * s.loc_frames
    lost = (s.scan_frames - map_frames).sum() + (s.loc_frames - test_frames).sum()

    t_air = time_on_air_ms(s.sf, s.bw_khz, s.payload_bytes) / 1000.0
    gap = float(s.gap_ms) / 1000.0
    scan_burst = N_STATIONS * s.scan_frames * (t_air + gap)
    scan_transmit = n_nodes * scan_burst
    scan_time = n_nodes * max(scan_burst, s.scan_frames * t_air / band.duty_cycle)
    localization_time = N_STATIONS * s.loc_frames * (t_air + gap)
    if not math.isfinite(scan_time):
        raise ValueError(f"the scan time is too large to compute; gap_ms {float(s.gap_ms):g} is too long")
    walk_time, setup_time = _walk_and_setup_s(s, ny, n_nodes)
    scan_time = scan_time + walk_time + setup_time
    if not math.isfinite(scan_time):
        raise ValueError("the scan time with walking and set-up is too large to compute; use a higher "
                         "walk_speed_mps or a shorter setup_s")
    per_hour = math.floor(min(3600.0 * band.duty_cycle / (s.loc_frames * t_air), 3600.0 / localization_time))

    erp_mw, erp_limit_mw, warnings = erp_check(s)
    warnings = [f"{text}; the result is computed anyway" for text in warnings]

    return SimulationResult(
        map_x=map_x, map_y=map_y, map_rssi=map_rssi, map_frames=map_frames,
        test_x=test_x, test_y=test_y, test_rssi=test_rssi, test_frames=test_frames,
        est_x=est_x, est_y=est_y, errors_m=errors,
        stations=tuple(stations),
        n_nodes=int(n_nodes),
        spacing_x_m=float(s.width_m) / (nx - 1),
        spacing_y_m=float(s.height_m) / (ny - 1),
        mean_error_m=float(np.mean(errors)),
        median_error_m=float(np.median(errors)),
        p90_error_m=float(np.percentile(errors, 90)),
        max_error_m=float(np.max(errors)),
        frame_loss_percent=float(100.0 * lost / sent),
        scan_time_s=float(scan_time),
        scan_transmit_s=float(scan_transmit),
        localization_time_s=float(localization_time),
        scan_walk_s=float(walk_time),
        scan_setup_s=float(setup_time),
        localizations_per_hour=int(per_hour),
        erp_mw=float(erp_mw),
        erp_limit_mw=float(erp_limit_mw),
        warnings=warnings,
    )
