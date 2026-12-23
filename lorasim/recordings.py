"""Reading the recordings of the receiver: the scan of a site. That of a walk is read by ``lorasim.walk_recordings``.

A recording holds raw frames. The receiver runs on a battery, so a line may be cut and a measurement may lack its end
anywhere. Only whole measurements count (one node in one body direction, with its start and its end); everything else
is left out with a warning, never guessed. A file of another kind, version or site is refused.

Fingerprint of a node and station: the mean RSSI of every direction with a received frame, averaged over those
directions, so that the body of the person weighs the same however many frames were lost behind it.
"""
import codecs
import os
import re
from dataclasses import dataclass

import numpy as np

from lorasim.reports import nodes_text, os_error_text
from lorasim.simulation import N_STATIONS, NO_SIGNAL_DBM
from lorasim.sites import DIRECTIONS, MAX_FRAMES
from lorasim.sweeps import stoppable

SCAN_HEADER = "node,direction,station,seq,rssi_dbm,snr_db"
RSSI_RANGE_DBM = (-200, 20)
SNR_RANGE_DB = (-50, 50)

_FIRST_LINE = re.compile(rb"#lorasim-([a-z]{1,20}),(\d{1,9})")
_SITE_LINE = re.compile(rb"#site,([0-9a-f]{8})")
_WHOLE = re.compile(rb"\d{1,9}")
_DECIMAL = re.compile(rb"-?\d+(\.\d+)?")
_START = re.compile(rb"[^,]*,[^,]*,0+,0+(,|$)")  # station 0 and seq 0, whatever the rest of the line is


@dataclass(frozen=True)
class Measurement:
    """One node measured in one body direction."""

    node: int
    direction: int  # 1 = facing +x, 2 = +y, 3 = -x, 4 = -y
    sent: int  # frames every station sent
    frames: tuple  # per station the received frames: {seq: (RSSI in dBm, SNR in dB)}


@dataclass(frozen=True)
class Scan:
    """The recordings of one scan put together; the ``map_`` arrays hold the measured nodes by node number."""

    paths: list  # of the recordings, each once
    measurements: dict  # (node, direction) -> the Measurement used
    nodes_planned: int
    nodes_missing: list  # node numbers without any measurement
    nodes_partial: list  # node numbers measured in some directions only
    map_nodes: np.ndarray  # node numbers
    map_x: np.ndarray  # m
    map_y: np.ndarray
    map_rssi: np.ndarray  # (n, 4) dBm, NO_SIGNAL_DBM without a received frame
    map_frames: np.ndarray  # (n, 4) received frames
    map_sent: np.ndarray  # (n,) frames every station sent
    frames_expected: int  # the sum of map_sent
    frames_received: list  # per station
    file_warnings: list  # as in named_warnings
    scan_warnings: list  # texts about the whole scan

    @property
    def frame_loss_percent(self):
        """Per station, the share of the frames that were not received."""
        return [100.0 * (1.0 - received / self.frames_expected) for received in self.frames_received]

    @property
    def warnings(self):
        return self.warnings_beside(())

    def warnings_beside(self, paths):
        """The warnings of a report that names the files at ``paths`` too."""
        return [*named_warnings(self.file_warnings, self.paths, paths), *self.scan_warnings]


def read_scan(site, paths, stop=None, progress=None):
    """The :class:`Scan` of ``site`` from its recordings, read in the given order: a later measurement of the same
    node and direction replaces the earlier one, unless only the earlier one has frames. A file given twice is read
    once. ValueError, naming the file, for one that is refused. ``stop`` as in :func:`~lorasim.sweeps.stop_point`, asked
    many times a second; ``progress`` (optional) is called as often with a text that says how far it is."""
    once, repeated = [], []
    for path in paths:
        same = next((other for other in once if _same_file(path, other)), None)
        if same is None:
            once.append(path)
        elif same not in repeated:
            repeated.append(same)
    paths = once
    used, warnings = {}, []
    for path in paths:
        lines, _ = read_recording(path, "scan", site)
        if lines and lines[0][1] == SCAN_HEADER.encode("ascii"):  # it may be missing: a power cut can take it
            del lines[0]
        found, faults = _read_measurements(lines_in_parts(path, lines, stop, progress), len(site.nodes))
        for m in found:
            before = used.get((m.node, m.direction))
            if before is None or any(m.frames) or not any(before.frames):
                used[m.node, m.direction] = m
        warnings += [(path, f", {fault}") for fault in faults]
    if not used:
        shown = ", ".join(repr(str(path)) for path in paths)
        first = f"; first problem: {named_warnings(warnings, paths)[0]}" if warnings else ""
        raise ValueError(f"no complete measurement in {shown}{first}")
    warnings += [(path, ": given twice") for path in paths if path in repeated]
    return _put_together(site, paths, used, warnings)


def named_warnings(file_warnings, paths, beside=()):
    """The texts of ``file_warnings``, pairs of one of the ``paths`` and what follows its name. A file is called by its
    bare name, or by its path as given when two of them, or one of them and one ``beside`` them, share a name."""
    names = [os.path.basename(path) for path in paths]
    if len(set(names)) < len(names) or not set(names).isdisjoint(os.path.basename(path) for path in beside):
        names = [str(path) for path in paths]
    names = dict(zip(paths, names, strict=True))
    return [names[path] + text for path, text in file_warnings]


def lines_in_parts(path, lines, stop, progress):
    """The ``lines`` of the file at ``path`` one by one, with ``stop`` and ``progress`` as in :func:`read_scan`."""
    return stoppable(lines, stop, None if progress is None else lambda done: progress(
        f"reading {os.path.basename(path)}: {done} of {len(lines)} lines"))


def _same_file(first, second):
    try:
        return os.path.samefile(first, second)
    except OSError:  # one that cannot be read is refused later, with its name
        return False


def read_recording(path, kind, site):
    """``(lines, cut)`` of a file of the receiver: the lines after the first two as ``(number, bytes)``, numbered from
    1, without blank ones, and whether the last line of the file lacks its line end.

    ValueError, naming the file, unless the first two lines say that it is of this ``kind`` (e.g. ``"scan"``), of
    format version 1 and of this ``site``. A UTF-8 byte order mark, which some editors put at the start, is ignored.
    """
    shown = repr(str(path))
    try:
        with open(path, "rb") as fh:
            data = fh.read()
    except OSError as exc:
        raise ValueError(f"cannot read the {kind} {shown}: {os_error_text(exc)}") from None
    data = data.removeprefix(codecs.BOM_UTF8)
    lines = [(number, line.removesuffix(b"\r")) for number, line in enumerate(data.split(b"\n"), start=1)
             if line.strip(b" \t\r")]
    if not lines:
        raise ValueError(f"the {kind} {shown} is empty")
    first = _FIRST_LINE.fullmatch(lines[0][1])
    if first is None:
        raise ValueError(f"{shown} is not a {kind}: its first line is not '#lorasim-{kind},1'")
    found_kind, version = (group.decode("ascii") for group in first.groups())
    if found_kind != kind:
        raise ValueError(f"{shown} is not a {kind}: its first line says that it is a {found_kind}")
    if version != "1":
        raise ValueError(f"the {kind} {shown} has format version {version}; this program reads version 1")
    named = _SITE_LINE.fullmatch(lines[1][1]) if len(lines) > 1 else None
    if named is None:
        raise ValueError(f"the {kind} {shown} does not say which site it is of: its second line is not '#site,' and "
                         "8 hex digits")
    site_id = named[1].decode("ascii")
    if site_id != site.id:
        raise ValueError(f"the {kind} {shown} is of another site: its site id is {site_id}, that of {site.name!r} is "
                         f"{site.id}")
    return lines[2:], bool(data.rpartition(b"\n")[2].strip(b" \t\r"))


def _read_measurements(lines, n_nodes):
    """The whole measurements in ``lines``, and a text for every stretch that is left out."""
    done, faults = [], []
    running = None  # the measurement between its start and its end, with the number of its first line
    spoilt = False  # a faulty line came; everything up to the next start is left out

    def unfinished():
        m, number = running
        faults.append(f"line {number}: node {m.node}, direction {m.direction} was started but not finished; left out")

    for number, line in lines:
        row, reason = None, None
        try:
            row = _parse_row(line, n_nodes)
        except ValueError as exc:
            reason = str(exc)
        if _START.match(line):
            if running is not None:
                unfinished()
            running, spoilt = None, row is None
            if spoilt:
                faults.append(f"line {number}: {reason}; left out up to the next start")
            else:
                running = Measurement(row[0], row[1], 0, tuple({} for _ in range(N_STATIONS))), number
            continue
        if spoilt:
            continue
        if running is None:
            reason = reason or "a row without a start before it"
            faults.append(f"line {number}: {reason}; left out up to the next start")
            spoilt = True
            continue
        m = running[0]
        reason = reason or _misfit(m, row)
        if reason is not None:
            faults.append(f"line {number}: {reason}; node {m.node}, direction {m.direction} left out")
            running, spoilt = None, True
            continue
        _, _, station, seq, *levels = row
        if station == 0:
            done.append(Measurement(m.node, m.direction, seq, m.frames))
            running = None
        else:
            m.frames[station - 1][seq] = tuple(levels)
    if running is not None:
        unfinished()
    return done, faults


def _parse_row(line, n_nodes):
    """``(node, direction, station, seq, RSSI, SNR)``, the levels None at a start or an end; ValueError with the
    reason if the line alone breaks a rule."""
    fields = _cells(line, 6)
    node = _whole(fields[0], "node", 1, n_nodes)
    direction = _whole(fields[1], "direction", 1, DIRECTIONS)
    station = _whole(fields[2], "station", 0, N_STATIONS)
    seq = _whole(fields[3], "seq", 1 if station else 0, MAX_FRAMES)
    if station == 0:
        if fields[4] or fields[5]:
            raise ValueError("a start or an end with an RSSI or an SNR")
        return node, direction, station, seq, None, None
    rssi = _level(fields[4], "RSSI", *RSSI_RANGE_DBM)
    return node, direction, station, seq, rssi, _level(fields[5], "SNR", *SNR_RANGE_DB)


def _misfit(m, row):
    """Why ``row``, faultless alone, does not fit the running measurement ``m``, or None."""
    node, direction, station, seq = row[:4]
    if (node, direction) != (m.node, m.direction):
        return f"a row of node {node}, direction {direction} in another measurement"
    if station == 0:
        last, sender = max((max(frames, default=0), i) for i, frames in enumerate(m.frames, start=1))
        if last > seq:
            return f"the end gives {seq} sent, but frame {last} of station {sender} was received"
    elif seq in m.frames[station - 1]:
        return f"frame {seq} of station {station} twice"
    return None


def _cells(line, columns):
    cells = line.split(b",")
    if len(cells) != columns:
        raise ValueError(f"{len(cells)} column{'s' if len(cells) != 1 else ''} instead of {columns}")
    return cells


def _whole(field, name, low, high):
    if _WHOLE.fullmatch(field) is None or not low <= int(field) <= high:
        raise ValueError(f"{name} must be a whole number from {low} to {high}, got {_shown(field)}")
    return int(field)


def _level(field, name, low, high):
    if _DECIMAL.fullmatch(field) is None or not low <= float(field) <= high:
        raise ValueError(f"{name} must be a number from {low} to {high}, got {_shown(field)}")
    return float(field)


def _shown(field):
    """A field for a message: ASCII, in quotes, cut after 12 characters."""
    return ascii(field[:12].decode("latin-1")) + ("..." if len(field) > 12 else "")


def _put_together(site, paths, used, file_warnings):
    """The :class:`Scan` of the measurements ``used``, with the warnings about the whole scan."""
    n_nodes = len(site.nodes)
    by_node = {}
    for m in used.values():
        by_node.setdefault(m.node, []).append(m)
    nodes = np.array(sorted(by_node))
    rssi = np.full((nodes.size, N_STATIONS), NO_SIGNAL_DBM)
    frames = np.zeros((nodes.size, N_STATIONS), dtype=int)
    for i, node in enumerate(nodes):
        for s in range(N_STATIONS):
            heard = [[level for level, _ in m.frames[s].values()] for m in by_node[node] if m.frames[s]]
            if heard:
                rssi[i, s] = np.mean([sum(levels) / len(levels) for levels in heard])
                frames[i, s] = sum(len(levels) for levels in heard)
    missing = [node for node in range(1, n_nodes + 1) if node not in by_node]
    partial = [node for node in sorted(by_node) if len(by_node[node]) < DIRECTIONS]
    sent = np.array([sum(m.sent for m in by_node[node]) for node in nodes])
    received = [int(count) for count in frames.sum(axis=0)]
    warnings = []
    if missing:
        warnings.append(f"not measured: {nodes_text(missing)}")
    if partial:
        warnings.append(f"not measured in all {DIRECTIONS} directions: {nodes_text(partial)}")
    warnings += [f"station {s} was never received" for s, count in enumerate(received, start=1) if count == 0]
    silent = nodes[(frames == 0).all(axis=1)].tolist()
    if silent:
        warnings.append(f"no station heard: {nodes_text(silent)}")
    places = site.nodes[nodes - 1]
    return Scan(paths=paths, measurements=used, nodes_planned=n_nodes, nodes_missing=missing, nodes_partial=partial,
                map_nodes=nodes, map_x=places[:, 0], map_y=places[:, 1], map_rssi=rssi, map_frames=frames,
                map_sent=sent, frames_expected=int(sent.sum()), frames_received=received,
                file_warnings=file_warnings, scan_warnings=warnings)
