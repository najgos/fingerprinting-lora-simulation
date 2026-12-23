"""Reading the recording of a walk: the raw frames, the button presses at the checkpoints and the live positions.

The receiver runs on a battery and is carried around, so every row is judged alone: one that breaks a rule is left out
with a warning, and the others count. A file of another kind, version, site or timing is refused.

Times are whole ms since the first cycle of the walk began. In a cycle every station sends once; an update is F cycles
in a row, and frame, press and live position belong to the update their time lies in or ends. The rows may stand in any
order: where the order matters, it is that of the times.

The known position at a time comes from the presses around it: between two presses of the same checkpoint the person
stood there, between those of a checkpoint and the next one they walked the straight line at even pace. Anywhere else,
e.g. where a checkpoint was not pressed, it is unknown.
"""
import itertools
import math
import re
from dataclasses import dataclass, field
from typing import NamedTuple

import numpy as np

from lorasim.recordings import (
    RSSI_RANGE_DBM,
    SNR_RANGE_DB,
    _cells,
    _level,
    _shown,
    _whole,
    lines_in_parts,
    named_warnings,
    read_recording,
)
from lorasim.reports import nodes_text
from lorasim.routes import MAX_POINTS, MAX_WALK_MS
from lorasim.simulation import N_STATIONS
from lorasim.sweeps import stop_point, stoppable
from lorasim.walks import UPDATE_S

WALK_HEADER = "time_ms,event,number,x_m,y_m,rssi_dbm,snr_db"
_HEADER_LINES = (  # after the first two: what the line must be, and how a message calls it
    (re.compile(rb"#map,(none|[0-9a-f]{8})"), "'#map,' and a map id or 'none'"),
    (re.compile(rb"#period,(\d{1,10})"), "'#period,' and a whole number"),
    (re.compile(rb"#update,(\d{1,9})"), "'#update,' and a whole number"),
    (re.compile(re.escape(WALK_HEADER.encode("ascii"))), f"'{WALK_HEADER}'"),
)


class Press(NamedTuple):
    """A button press at a checkpoint."""

    time_ms: int
    number: int  # of the checkpoint
    x: float  # m
    y: float


@dataclass(frozen=True)
class Walk:
    """What the recording of a walk says. The arrays have one row per update, nan where there is no value."""

    map_id: str | None  # of the map the receiver used
    period_ms: int  # duration of a cycle
    frames: int  # cycles in an update
    duration_s: float
    rssi: np.ndarray  # (n, 4) mean of the received frames, dBm
    live: np.ndarray  # (n, 2) position the receiver showed after the update, m
    known: np.ndarray  # (n, 2) known position in the middle of the update, m
    facing: np.ndarray  # (n,) direction from checkpoint to checkpoint, radians; nan while standing at one
    presses: list = field(default_factory=list)  # the Press rows that count, in the order of their times
    path: str = ""  # of the recording
    file_warnings: list = field(default_factory=list)  # as in lorasim.recordings.named_warnings

    @property
    def warnings(self):
        return self.warnings_beside(())

    def warnings_beside(self, paths):
        """The warnings of a report that names the files at ``paths`` too."""
        return named_warnings(self.file_warnings, [self.path], paths)

    @property
    def interval_s(self):
        """Duration of an update."""
        return self.frames * self.period_ms / 1000.0

    @property
    def time_s(self):
        """(n,) the middle of every update."""
        return (np.arange(len(self.rssi)) + 0.5) * self.interval_s

    @property
    def points_pressed(self):
        """The numbers of the checkpoints pressed, each once."""
        return sorted({press.number for press in self.presses})

    @property
    def points_missing(self):
        """The numbers of the checkpoints between the first and the last pressed one that were not pressed."""
        pressed = self.points_pressed
        return sorted(set(range(pressed[0], pressed[-1])) - set(pressed)) if pressed else []

    @property
    def known_path(self):
        """The known route as ``(time in s (m,), position in m (m, 2))``, from press to press in steps no longer than an
        update. A row of nan stands between two parts where the position is unknown."""
        rows, before = [], None
        for a, b in _stretches(self.presses):
            steps = max(1, math.ceil((b.time_ms - a.time_ms) / (self.frames * self.period_ms)))
            part = np.linspace((a.time_ms / 1000, a.x, a.y), (b.time_ms / 1000, b.x, b.y), steps + 1)
            if before is not None:
                part = part[1:] if a is before else np.vstack([np.full((1, 3), np.nan), part])
            rows.append(part)
            before = b
        path = np.concatenate(rows) if rows else np.empty((0, 3))
        return path[:, 0], path[:, 1:]


class _Row(NamedTuple):
    line: int
    time_ms: int
    event: str
    number: int | None = None
    values: tuple = ()  # RSSI and SNR of a frame, x and y of a press or a live position


def read_walk(path, site, device_map=None, stop=None, progress=None):
    """The :class:`Walk` in the file at ``path``, recorded at the ``site``.

    Its timing must be that of the ``device_map`` (:class:`~lorasim.device_map.DeviceMap`), or without one that of the
    site, as for a refresh walk. ``stop`` and ``progress`` as in :func:`~lorasim.recordings.read_scan`. ValueError,
    naming the file, for one that is refused.
    """
    shown = repr(str(path))
    lines, cut = read_recording(path, "walk", site)
    faults = {}  # number of a line that is left out -> why
    if cut and lines:
        faults[lines.pop()[0]] = "cut before its line end"
    map_id, period_ms, frames = _read_header(lines, shown)
    _check_timing(period_ms, frames, site, device_map, shown)

    rows = []
    for number, line in lines_in_parts(path, lines[len(_HEADER_LINES):], stop, progress):
        try:
            rows.append(_Row(number, *_parse_row(line, site)))
        except ValueError as exc:
            faults[number] = str(exc)
    del lines  # a walk of 24 hours can have a million
    end = next((row for row in rows if row.event == "end"), None)
    if end is not None:
        rows = _until(end, rows, faults)
    update_ms = frames * period_ms
    live = _live(rows, update_ms, map_id, faults)
    presses = _presses(rows, faults)
    stop_point(stop)
    received = _frames(rows, period_ms, faults)
    del rows
    stop_point(stop)
    if not received:
        raise ValueError(_with_first("no frame", shown, faults))
    # Without an end the walk ends with the cycle of its last frame.
    end_ms = end.time_ms if end is not None else (max(cycle for cycle, _ in received) + 1) * period_ms
    n = end_ms // update_ms
    if n == 0:
        raise ValueError(f"the walk {shown} is too short: it lasts {end_ms / 1000:g} s, one update "
                         f"{update_ms / 1000:g} s")
    rssi = update_rssi([(cycle // frames, station, level) for (cycle, station), level in received.items()], n,
                       stop)
    if np.isnan(rssi).all():
        raise ValueError(_with_first("no frame in a whole update", shown, faults))
    positions = np.full((n, 2), np.nan)
    for update, position in live.items():
        if update < n:
            positions[update] = position
    known, facing = _known(presses, (np.arange(n) + 0.5) * update_ms)

    warnings = [(path, f", line {number}: {faults[number]}; left out") for number in sorted(faults)]
    if end is None:
        warnings.append((path, " has no end: the walk is taken to end with its last frame"))
    walk = Walk(map_id=map_id, period_ms=period_ms, frames=frames, duration_s=end_ms / 1000.0, rssi=rssi,
                live=positions, known=known, facing=facing, presses=presses, path=path,
                file_warnings=warnings)
    if walk.points_missing:
        warnings.append((path, f": not pressed: {nodes_text(walk.points_missing, 'checkpoint')}"))
    return walk


def update_rssi(frames, n, stop=None):
    """Mean RSSI of ``n`` updates and the 4 stations, (n, 4) in dBm, nan without a frame. ``frames`` are
    ``(update, index of the station, RSSI)``; those of a later update do not count. ``stop`` as in :func:`read_walk`."""
    total, count = np.zeros((2, n, N_STATIONS))
    # Sorted, so that the rounding does not depend on their order.
    for update, station, rssi in stoppable(sorted(frames), stop):
        if update < n:
            total[update, station] += rssi
            count[update, station] += 1
    return np.where(count > 0, total / np.maximum(count, 1), np.nan)


def _with_first(what, shown, faults):
    first = f"; first problem: line {min(faults)}: {faults[min(faults)]}" if faults else ""
    return f"{what} in the walk {shown}{first}"


def _read_header(lines, shown):
    """``(map id or None, period in ms, frames per update)``."""
    values = []
    for i, (form, text) in enumerate(_HEADER_LINES):
        found = form.fullmatch(lines[i][1]) if i < len(lines) else None
        if found is None:
            where = f"line {lines[i][0]} is not" if i < len(lines) else "it ends before"
            raise ValueError(f"the walk {shown} has an incomplete header: {where} {text}")
        values += found.groups()
    map_id, period_ms, frames = values
    return None if map_id == b"none" else map_id.decode("ascii"), int(period_ms), int(frames)


def _check_timing(period_ms, frames, site, device_map, shown):
    if device_map is not None:
        owner, period, allowed = "the map", device_map.period_ms, [device_map.frames]
    else:
        # A receiver without a map works the frames out from the period, which is rounded: one more or less.
        owner, period = "the site", site.period_ms
        allowed = sorted({site.frames_per_update, max(1, round(1000.0 * UPDATE_S / period))})
    if period_ms != period:
        raise ValueError(f"the walk {shown} has another period than {owner}: {period_ms} ms instead of {period} ms")
    if frames not in allowed:
        raise ValueError(f"the walk {shown} has another number of frames per update than {owner}: {frames} instead of "
                         f"{' or '.join(map(str, allowed))}")


def _parse_row(line, site):
    """``(time in ms, event, number, values)`` as in :class:`_Row`; ValueError with the reason if the line alone
    breaks a rule."""
    cells = _cells(line, 7)
    time_ms, event, number, position, levels = cells[0], cells[1], cells[2], cells[3:5], cells[5:]
    time_ms = _whole(time_ms, "time_ms", 0, MAX_WALK_MS)
    if event not in (b"frame", b"point", b"live", b"undo", b"end"):
        raise ValueError(f"unknown event {_shown(event)}")
    event = event.decode("ascii")
    if event != "frame" and any(levels):
        raise ValueError(f"{event} with an RSSI or an SNR")
    if event not in ("point", "live") and any(position):
        raise ValueError(f"{event} with a position")
    if event == "end":
        if number:
            raise ValueError("end with a number")
        return time_ms, event
    name, low, high = {"frame": ("station", 1, N_STATIONS), "live": ("stations heard", 0, N_STATIONS)}.get(
        event, ("checkpoint", 1, MAX_POINTS))
    number = _whole(number, name, low, high)
    if event == "frame":
        return time_ms, event, number, (_level(levels[0], "RSSI", *RSSI_RANGE_DBM),
                                        _level(levels[1], "SNR", *SNR_RANGE_DB))
    if event == "undo":
        return time_ms, event, number
    return time_ms, event, number, tuple(_level(cell, name, 0, largest) for cell, name, largest in
                                         zip(position, ("x_m", "y_m"), site.largest_xy, strict=True))


def _until(end, rows, faults):
    """The ``rows`` without those below the ``end`` or later than it."""
    kept = []
    for row in rows:
        if row.line > end.line:
            faults[row.line] = "below the end of the walk"
        elif row.time_ms > end.time_ms:
            faults[row.line] = "later than the end of the walk"
        else:
            kept.append(row)
    return kept


def _frames(rows, period_ms, faults):
    """``{(cycle, index of the station): RSSI}``."""
    received = {}
    for row in rows:
        if row.event == "frame":
            key = row.time_ms // period_ms, row.number - 1
            if key in received:
                faults[row.line] = f"a second frame of station {row.number} in the cycle"
            else:
                received[key] = row.values[0]
    return received


def _live(rows, update_ms, map_id, faults):
    """``{update: (x, y)}``."""
    live = {}
    for row in rows:
        if row.event == "live":
            update = row.time_ms // update_ms - 1
            if map_id is None:
                faults[row.line] = "a live position in a walk without a map"
            elif row.time_ms % update_ms or update < 0:
                faults[row.line] = "a live position at another time than the end of an update"
            elif update in live:
                faults[row.line] = "a second live position of the update"
            else:
                live[update] = row.values
    return live


def _presses(rows, faults):
    """The :class:`Press` rows that count, in the order of their times."""
    left = []  # the presses not taken back
    for row in sorted((row for row in rows if row.event in ("point", "undo")), key=lambda r: (r.time_ms, r.line)):
        if row.event == "point":
            left.append(row)
            continue
        counting, _ = _judge_presses(left)
        if not counting:
            faults[row.line] = "undo without a press before it that counts"
        elif counting[-1].number != row.number:
            faults[row.line] = (f"undo of checkpoint {row.number}, but the latest press before it that counts is of "
                                f"checkpoint {counting[-1].number}")
        else:
            left.remove(counting[-1])
    counting, wrong = _judge_presses(left)
    faults.update(wrong)
    return [Press(row.time_ms, row.number, *row.values) for row in counting]


def _judge_presses(rows):
    """``(rows that count, {line: why not})`` of presses in the order of their times."""
    counting, wrong = [], {}
    for row in rows:
        before = counting[-1] if counting else row
        if row.number < before.number:
            wrong[row.line] = f"checkpoint {row.number} pressed after checkpoint {before.number}"
        elif row.number == before.number and row.values != before.values:
            wrong[row.line] = f"checkpoint {row.number} at another place than at its press before"
        else:
            counting.append(row)
    return counting, wrong


def _stretches(presses):
    """The presses ``(a, b)`` between which the position is known: of the same checkpoint, or of one and the next."""
    return [(a, b) for a, b in itertools.pairwise(presses) if a.time_ms != b.time_ms and b.number <= a.number + 1]


def _known(presses, times_ms):
    """``(known, facing)`` as in :class:`Walk` at the given times."""
    known, facing = np.full((len(times_ms), 2), np.nan), np.full(len(times_ms), np.nan)
    for a, b in _stretches(presses):
        i = np.flatnonzero((times_ms >= a.time_ms) & (times_ms <= b.time_ms) & np.isnan(known[:, 0]))
        share = (times_ms[i] - a.time_ms) / (b.time_ms - a.time_ms)
        known[i, 0], known[i, 1] = a.x + share * (b.x - a.x), a.y + share * (b.y - a.y)
        if (a.x, a.y) != (b.x, b.y):
            facing[i] = math.atan2(b.y - a.y, b.x - a.x)
    return known, facing
