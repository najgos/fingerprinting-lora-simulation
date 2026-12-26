"""What the whole devices have in their flash when they start in the emulator, and what they must have done at the end.

The programs are those of `tests/chip/`: the device as it is, and around it played stations and a person. Everything
here is for the site "emulator": a plan, a map and a route from the desktop program, as the receiver gets them.
"""
import pathlib
import re
import tempfile

import numpy as np

from lorasim.device_map import make_device_map, parse_device_map
from lorasim.recordings import read_scan
from lorasim.routes import make_route, save_route
from lorasim.simulation import Settings
from lorasim.sites import Site, save_plan
from lorasim.virtual_receiver import save_scan, simulate_scan
from lorasim.walk_recordings import read_walk

# The shortest period there is, 207 ms.
SITE = Site("emulator", Settings(width_m=10.0, height_m=10.0, spacing_m=10.0, sub_band="869.4-869.65", bw_khz=250), 5)
ROUTE = [(1, 1), (9, 1), (9, 9), (1, 9), (1, 2)]
DEVICES = "receiver", "transmitter"
STATION = 2  # which one the transmitter is

FRAMES = 60          # so many the station sends before it is stopped
UPDATES = 10         # of the walk, at least
POSITION_ERROR = 3.5   # m, in the mean. The virtual receiver of the desktop program has 2.5 to 3.7 on this short route
STACK, MEMORY = 800, 30_000  # bytes that must stay free: of each stack, and of the internal memory


def files_of(device):
    """{name: content}, as a computer has copied them to the device."""
    with tempfile.TemporaryDirectory() as folder:
        folder = pathlib.Path(folder)
        save_plan(SITE, folder / "plan.csv")
        if device == "transmitter":
            (folder / "station.txt").write_bytes(b"%d\n" % STATION)
        else:
            save_route(SITE, make_route(SITE, ROUTE), folder / "route.csv")
            scan = folder / "scan.csv"
            save_scan(SITE, simulate_scan(SITE, SITE.settings), scan)
            (folder / "map.bin").write_bytes(make_device_map(SITE, read_scan(SITE, [scan])))
            scan.unlink()
        return {path.name: path.read_bytes() for path in folder.iterdir()}


def sent_frames(lines):
    """Without those of lines into which another message has got."""
    return [line.removeprefix("sent ") for line in lines if re.fullmatch(r"sent ([0-9a-f]{2})+", line)]


def is_done(device, lines):
    """Whether the program has done, by its lines so far, what it was started for."""
    if device == "transmitter":
        return len(sent_frames(lines)) >= FRAMES
    return any(re.fullmatch(r"person [\d.]+ done", line) for line in lines)


def faults_of(device, files, run):
    """What is wrong, one text each. `files`: those in the flash at the end. `run`: see emulator.py."""
    found = [f"{name} was changed" for name, content in files_of(device).items() if files.get(name) != content]
    if run.starts != 1 or run.faults:
        found.append(f"{run.starts} starts, {run.faults} faults")
    if (run.memory or 0) < MEMORY:
        found.append(f"free memory: {run.memory}")
    if not run.stacks or min(run.stacks.values()) < STACK:
        found.append(f"free stacks: {run.stacks}")
    if not is_done(device, run.lines):
        found.append("it has not come to the end")
    elif device == "transmitter":
        found += _faults_of_frames(sent_frames(run.lines))
    else:
        found += _faults_of_recordings(files)
    return found


def _faults_of_frames(sent):
    begin = bytes.fromhex(SITE.id) + bytes([STATION])
    frames = [bytes.fromhex(frame) for frame in sent]
    counters = [int.from_bytes(frame[5:9], "big") for frame in frames]
    found = []
    if any(frame[:5] != begin or len(frame) != SITE.settings.payload_bytes for frame in frames):
        found.append("frames of another station")
    if counters != sorted(set(counters)) or counters[-1] - counters[0] > 1.1 * len(counters):
        found.append(f"cycles are left out: {counters}")
    return found


def _faults_of_recordings(files):
    """The desktop program must read both without a remark."""
    recordings = [name for name in files if re.fullmatch(r"(scan|walk)-\d+\.csv", name)]
    if sorted(recordings) != ["scan-001.csv", "walk-001.csv"]:
        return [f"the recordings are {recordings}"]
    with tempfile.TemporaryDirectory() as folder:
        paths = [pathlib.Path(folder, name) for name in sorted(recordings)]
        for path in paths:
            path.write_bytes(files[path.name])
        try:
            scan = read_scan(SITE, paths[:1])
            walk = read_walk(paths[1], SITE, parse_device_map(files["map.bin"]))
        except ValueError as error:
            return [f"the program refuses a recording: {error}"]
    found = [f"a remark of the program: {warning}" for warning in [*scan.warnings, *walk.warnings]]
    if scan.nodes_missing or scan.nodes_partial:
        found.append(f"the scan lacks nodes: {scan.nodes_missing} {scan.nodes_partial}")
    if max(scan.frame_loss_percent) > 2:
        found.append(f"frames are lost: {scan.frame_loss_percent} %")
    known = np.isfinite(walk.live).all(axis=1)
    if known.sum() < UPDATES or len(walk.presses) != len(ROUTE):
        found.append(f"the walk has {known.sum()} positions and {len(walk.presses)} presses")
        return found
    error = np.nanmean(np.hypot(*(walk.live - walk.known).T))
    if not error < POSITION_ERROR:
        found.append(f"the positions are wrong by {error:.1f} m")
    return found
