"""The map file of the receiver, map.bin: everything the live position needs, computed from the scan of a real site.

:func:`make_device_map` gives the bytes of the file, :func:`parse_device_map` and :func:`read_device_map` what they say.
The receiver knows only this file, so every number of its calculation is in it. The numbers are those of
``lorasim.tracking``, with or without a refresh walk, with these differences:

- The noise of one update comes from the raw frames (:func:`_noise`): in a scan the receiver stands still and turns by
  quarters, so the scatter within a direction is far too small, and the guess of :class:`~lorasim.radiomap.RadioMap`
  assumes a scan in random directions.
- A node where a station was not heard in all directions counts less (:func:`_weights`).
- A station heard at a few nodes only gets a variance of the terrain that is assumed (``ENOUGH_NODES``): its own
  RSSI cannot show it, and the curve through a few nodes meets all of them.

A refresh walk corrects the map as in the tracking (:meth:`~lorasim.radiomap.RadioMap.refresh`), from the scan with the
weights and the variances above. The noise is then the larger one of two: that of the raw frames, and that of the
walk, which also shows what the straying of the person adds. The latter alone is too small with several frames in an
update (see :func:`_noise`).
"""
import math
import struct
import zlib
from dataclasses import dataclass
from typing import NamedTuple

import numpy as np

from lorasim.radiomap import _MIN_VARIANCE, RadioMap, _lattice, station_directions
from lorasim.reports import os_error_text, updates_text
from lorasim.simulation import N_STATIONS
from lorasim.sites import DIRECTIONS
from lorasim.sweeps import stop_point, stoppable
from lorasim.tracking import (
    BODY_LOSS_SD_DB,
    LATER_CHANGE_SHARE,
    MAX_BODY_LOSS_DB,
    OFFSET_LATER_SD_DB,
    OFFSET_SD_DB,
    UNKNOWN_CHANGE_SHARE,
    leg_s,
    particle_noise_db2,
)

MAGIC, VERSION = b"LMAP", 1
PARTICLES, PARTICLE_RANGE = 2000, (100, 10_000)
CELLS, CELL_RANGE = 5000, (2500, 10_000)  # aimed at, and allowed
ENOUGH_NODES, ASSUMED_TERRAIN_DB2 = 10, 16.0  # with fewer nodes the terrain varies by 4 dB at least, an assumption
MIN_REFRESH_UPDATES = 20
STEPS_PER_DB = 100  # the grids are in 0.01 dBm and 0.01 dB²

_HEADER = struct.Struct("<4sHHIIff8fHHBBHIIBBHI7f20x")
_CHECKSUM = struct.Struct("<I")


@dataclass(frozen=True)
class DeviceMap:
    """What a map file says."""

    id: str  # the checksum, 8 lowercase hex digits
    size: int  # bytes of the file
    site_id: str
    width_m: float
    height_m: float
    stations: np.ndarray  # (4, 2) m
    usable: np.ndarray  # (4,) bool
    refreshed: bool  # corrected by a refresh walk
    particles: int
    frequency_hz: int
    bandwidth_hz: int
    sf: int
    payload_bytes: int
    frames: int  # of a station averaged in one update
    period_ms: int  # between two frames of one station
    correlation_m: float
    noise_db2: float  # of one update, for a particle
    offset_db: float
    offset_sd_db: float
    body_loss_db: tuple  # lowest and highest value; mean and standard deviation if refreshed
    leg_s: float
    rssi: np.ndarray  # (4, rows, columns) dBm, row by row from y = 0; 0 for a station that is not usable
    variance: np.ndarray  # the same, dB²


class RefreshWalk(NamedTuple):
    """The updates of a refresh walk that correct a map, one value each."""

    x: np.ndarray  # known position, m
    y: np.ndarray
    facing: np.ndarray  # radians
    rssi: np.ndarray  # (n, 4) dBm, nan for no frame


def refresh_walk(scan, walk):
    """The :class:`RefreshWalk` in a recording (:class:`~lorasim.walk_recordings.Walk`): its updates on the way from one
    checkpoint to the next, the person facing along the line, in which a station of the ``scan`` was heard. ValueError
    if there are too few."""
    _check_heard(scan)
    heard = np.isfinite(walk.rssi[:, scan.map_frames.any(axis=0)]).any(axis=1)
    used = np.isfinite(walk.facing) & heard
    if used.sum() < MIN_REFRESH_UPDATES:
        # The numbers stand at the end, which the status line of the window shows also of a long text.
        raise ValueError("on the way between two checkpoints pressed one after the other, with a station of the map "
                         f"heard, the refresh walk has {updates_text(used.sum())}; {MIN_REFRESH_UPDATES} are needed")
    return RefreshWalk(*walk.known[used].T, walk.facing[used], walk.rssi[used])


def make_device_map(site, scan, refresh=None, stop=None, progress=None):
    """The bytes of the map file of a :class:`~lorasim.sites.Site` from its :class:`~lorasim.recordings.Scan`,
    corrected by a :class:`RefreshWalk` if one is given.

    ``stop`` as in :func:`~lorasim.sweeps.stop_point`, asked before every step of the work; ``progress`` (optional) is
    called there with the number of steps done, of which nobody knows beforehand how many there will be. ValueError
    without any received frame, or when a number does not fit into the file.
    """
    steps = 0

    def step():
        nonlocal steps
        stop_point(stop)
        if progress is not None and steps:
            progress(steps)
        steps += 1

    _check_heard(scan)
    s = site.settings
    width, height = float(s.width_m), float(s.height_m)
    stations = np.array(site.stations, dtype=float)
    mean, scatter, cosine = _directions(scan, stations, step)
    slope, between, noise = _noise(mean, scatter, cosine)
    # Extreme but valid settings may overflow inside numpy; the numbers are checked below instead.
    nx, ny = _raster(width, height)
    with np.errstate(over="ignore", divide="ignore", invalid="ignore", under="ignore"):
        m = RadioMap(stations, width, height, scan.map_x, scan.map_y, scan.map_rssi, scan.map_frames,
                     step, _weights(mean, cosine, slope, between), (nx, ny))
        m.raise_terrain(np.where(_nodes_heard(scan) < ENOUGH_NODES, ASSUMED_TERRAIN_DB2, 0.0))
        if refresh is None:
            unknown = UNKNOWN_CHANGE_SHARE * m.scan_variance
            field = m.scan_variance + unknown
            receiver = 0.0, OFFSET_SD_DB, 0.0, MAX_BODY_LOSS_DB
            if noise is None:
                noise = m.noise_db2  # a guess, for a fingerprint of weight 1: of one direction
        else:
            m.refresh(*refresh, step)
            # A station not heard on the whole walk may have changed as much as the others.
            unseen = np.isnan(refresh.rssi).all(axis=0)
            unknown = (LATER_CHANGE_SHARE + unseen[:, None]) * m.change_db2
            field = m.scan_variance + m.change_db2
            receiver = (m.offset_db, math.hypot(m.offset_sd_db, OFFSET_LATER_SD_DB),
                        m.body_loss_db, max(m.body_loss_sd_db, BODY_LOSS_SD_DB))
            noise = max(noise or 0.0, m.noise_db2)
        noise = particle_noise_db2(noise, field, m.correlation_m)
        rssi = np.rint(m.mean * m.usable[:, None] * STEPS_PER_DB)
        variance = np.rint((m.variance + unknown) * m.usable[:, None] * STEPS_PER_DB)
        floats = np.array([width, height, *stations.ravel(), m.correlation_m, noise, *receiver, leg_s(width, height)],
                          dtype=np.float32)
    if not (np.isfinite(rssi).all() and np.isfinite(variance).all() and np.isfinite(floats).all()
            and floats[[0, 1, 10]].min() > 0):
        raise ValueError("the size of the area, a station position or the RSSI is too large or too small for the map")
    if site.period_ms >= 2**32:
        raise ValueError(f"the period of {site.period_ms / 1000:.4g} s between two frames of a station is too long for "
                         "the map")
    stop_point(stop)
    body = (np.clip(rssi, -2**15, 2**15 - 1).astype("<i2").tobytes()
            + np.minimum(variance, 2**16 - 1).astype("<u2").tobytes())
    head = _HEADER.pack(
        MAGIC, VERSION, _HEADER.size, _HEADER.size + len(body) + _CHECKSUM.size, int(site.id, 16),
        *floats[:10].tolist(), nx, ny, sum(1 << int(j) for j in np.flatnonzero(m.usable)), int(refresh is not None),
        PARTICLES, site.frequency_hz, int(s.bw_khz) * 1000, int(s.sf), int(s.payload_bytes), site.frames_per_update,
        site.period_ms, *floats[10:].tolist())
    return head + body + _CHECKSUM.pack(zlib.crc32(head + body))


def _check_heard(scan):
    if not scan.map_frames.any():
        raise ValueError("no station was heard in any measurement of the scan")


def map_warnings(scan):
    """What the scan lacks for a map of every station: a list of texts."""
    heard = _nodes_heard(scan)
    return [*(f"the map cannot use station {station}: the scan has no frame of it"
              for station, nodes in enumerate(heard, start=1) if nodes == 0),
            *(f"only {nodes} node{'s' if nodes > 1 else ''} heard station {station}: the uncertainty is assumed"
              for station, nodes in enumerate(heard, start=1) if 0 < nodes < ENOUGH_NODES)]


def outdated_warnings(site, device_map):
    """What tells that a map of this ``site`` was made before its site file was changed: a list of texts. The area
    belongs to the site id, so another one means that the map comes from elsewhere."""
    s, m = site.settings, device_map

    def as_in_map(metres):
        return np.asarray(metres, dtype=np.float32)

    other = [name for name, same in (
        ("area", np.array_equal(as_in_map((s.width_m, s.height_m)), (m.width_m, m.height_m))),
        ("stations", np.array_equal(as_in_map(site.stations), m.stations)),
        ("period", site.period_ms == m.period_ms),
        ("frames per update", site.frames_per_update == m.frames),
    ) if not same]
    return [f"the map is outdated: it has other values than the site file for: {', '.join(other)}; make the "
            "map again"] if other else []


def _nodes_heard(scan):
    """The number of nodes where every station was heard: (4,)."""
    return (scan.map_frames > 0).sum(axis=0)


def _raster(width, height):
    """Columns and rows of the grids: about square cells, but on a very long area still enough of them."""
    if width < height:
        return _raster(height, width)[::-1]
    nx, ny = _lattice(width, height, CELLS)
    ny = max(2, ny)
    return min(max(nx, math.ceil(CELL_RANGE[0] / ny)), CELLS // ny), ny


def _directions(scan, stations, stop):
    """Per measured node, direction and station: the mean RSSI and the mean squared deviation from it, both nan where
    the station was not heard, and the cosine of the angle between the direction and the way to the station (0 at the
    station itself)."""
    mean, scatter = np.full((2, len(scan.map_nodes), DIRECTIONS, N_STATIONS), np.nan)
    row = {int(node): i for i, node in enumerate(scan.map_nodes)}
    for (node, direction), measurement in stoppable(scan.measurements.items(), stop, every=50):
        for j, frames in enumerate(measurement.frames):
            if frames:
                levels = [level for level, _ in frames.values()]
                m = sum(levels) / len(levels)
                mean[row[node], direction - 1, j] = m
                scatter[row[node], direction - 1, j] = sum((level - m) ** 2 for level in levels) / len(levels)
    cos, sin = (part.T for part in station_directions(stations, scan.map_x, scan.map_y))
    return mean, scatter, np.stack([cos, sin, -cos, -sin], axis=1)


def _noise(mean, scatter, cosine):
    """``(slope, between, noise)`` from the nodes and stations heard in all directions; noise None without any.

    A mean RSSI of a direction differs from the mean of its node by slope · cosine (the body; the slope is half the
    body loss, one for all) and by a rest of the variance ``between``, with 3 degrees of freedom per node and station.
    The noise of one frame is that rest plus the scatter of the frames within a direction. ``between`` holds a share
    1/n of the scatter within already, n frames per direction, and the mean squared deviation is short by the same.
    It serves for an update of several frames too: dividing it by their number gave worse positions in trials.
    """
    whole = np.isfinite(mean).all(axis=1)
    if not whole.any():
        return 0.0, 1.0, None
    x = np.moveaxis(cosine, 1, 2)[whole]  # (nodes and stations, directions)
    y = np.moveaxis(mean, 1, 2)[whole]
    y = y - y.mean(axis=1, keepdims=True)
    square = float((x * x).sum())
    slope = float((x * y).sum()) / square if square > 0 else 0.0
    between = float(((y - slope * x) ** 2).sum()) / ((DIRECTIONS - 1) * len(y) - (square > 0))
    return slope, between, between + float(np.moveaxis(scatter, 1, 2)[whole].mean())


def _weights(mean, cosine, slope, between):
    """How many directions the fingerprint of every node and station is worth: 4 when heard in all of them, less than
    heard otherwise. The mean of a few directions scatters more, and it keeps a part of the body loss, which only all
    directions together average out."""
    heard = np.isfinite(mean)
    count = np.maximum(heard.sum(axis=1), 1)  # 1 where never heard: such a node is left out later
    body = slope * np.where(heard, cosine, 0.0).sum(axis=1) / count
    between = max(between, _MIN_VARIANCE)
    return np.where(count == DIRECTIONS, DIRECTIONS, between / (between / count + body ** 2))


def parse_device_map(raw):
    """The :class:`DeviceMap` in the bytes of a map file; ValueError with the reason if they are none."""
    if raw[:4] != MAGIC:
        raise ValueError("is not a map for the receiver")
    version = int.from_bytes(raw[4:6], "little")
    if len(raw) >= 6 and version != VERSION:
        raise ValueError(f"has format version {version}; this program reads version {VERSION}")
    if len(raw) < _HEADER.size + _CHECKSUM.size:
        raise ValueError(f"is damaged: it was cut after {len(raw)} bytes")
    (_, _, header, size, site, width, height, *numbers) = _HEADER.unpack_from(raw)
    if size != len(raw):
        raise ValueError(f"is damaged: it has {len(raw)} bytes instead of {size}")
    checksum = _CHECKSUM.unpack_from(raw, size - _CHECKSUM.size)[0]
    if checksum != zlib.crc32(raw[:-_CHECKSUM.size]):
        raise ValueError("is damaged: its checksum is wrong")
    stations, numbers = np.array(numbers[:8]).reshape(N_STATIONS, 2), numbers[8:]
    nx, ny, usable, flags, particles, frequency, bandwidth, sf, payload, frames, period, *numbers = numbers
    correlation, noise, offset, offset_sd, low, high, leg = numbers
    cells = N_STATIONS * nx * ny
    if not (header == _HEADER.size and size == header + 4 * cells + _CHECKSUM.size and min(nx, ny) >= 2
            and CELL_RANGE[0] <= nx * ny <= CELL_RANGE[1] and PARTICLE_RANGE[0] <= particles <= PARTICLE_RANGE[1]
            and usable & 0b1111 and frames > 0 and period > 0
            and np.isfinite([width, height, *stations.ravel(), *numbers]).all()
            and min(width, height, correlation, noise, leg) > 0 and min(offset_sd, low, high) >= 0):
        raise ValueError("holds numbers that are not allowed")

    def grid(kind, start):
        return np.frombuffer(raw, kind, cells, start).reshape(N_STATIONS, ny, nx) / STEPS_PER_DB

    return DeviceMap(
        id=f"{checksum:08x}", size=size, site_id=f"{site:08x}", width_m=width, height_m=height, stations=stations,
        usable=np.array([bool(usable >> j & 1) for j in range(N_STATIONS)]), refreshed=bool(flags & 1),
        particles=particles, frequency_hz=frequency, bandwidth_hz=bandwidth, sf=sf, payload_bytes=payload,
        frames=frames, period_ms=period, correlation_m=correlation, noise_db2=noise, offset_db=offset,
        offset_sd_db=offset_sd, body_loss_db=(low, high), leg_s=leg, rssi=grid("<i2", header),
        variance=grid("<u2", header + 2 * cells))


def read_device_map(path, site):
    """The :class:`DeviceMap` of the map file at ``path``; ValueError, naming the file, if it cannot be read, is none
    or is not a map of this ``site``."""
    shown = repr(str(path))
    try:
        with open(path, "rb") as fh:
            raw = fh.read()
    except OSError as exc:
        raise ValueError(f"cannot read the map {shown}: {os_error_text(exc)}") from None
    try:
        device_map = parse_device_map(raw)
    except ValueError as exc:
        raise ValueError(f"{shown} {exc}") from None
    if device_map.site_id != site.id:
        raise ValueError(f"the map {shown} is of another site: its site id is {device_map.site_id}, that of "
                         f"{site.name!r} is {site.id}")
    return device_map
