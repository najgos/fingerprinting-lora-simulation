"""Makes a flash as the present version leaves it, for test_old_data.py:

    PYTHONPATH=. .venv/bin/python firmware/tests/make_old_data.py stage-N

Run it once at the end of a stage. A set that has been made is never made again or changed: it stands for the flash of
the user, which later versions must still open. It is a new folder old-data/stage-N with two files:

flash.bin.xz   the whole partition `files`, compressed
expected.txt   `partition files SIZE`: the partition of partitions.csv and its bytes; then `SIZE SHA256 NAME` for every
               file. They come from what was written here, not from reading the flash. A name that starts with a dot
               is internal and not shown: `.new` is what a power cut left over, `.skipped-SITE` the marks of a site

Stage 2: the site "garden" with plan.csv has a finished scan, a map made from it, and four walks; "yard" with
plan-yard.csv is being scanned. What is in the recordings stands in `fill_flash`. The signals of the garden are those of
the virtual receiver of the desktop program, those of the yard are made up here.
"""
import argparse
import csv
import hashlib
import lzma
import pathlib
import sys
import tempfile

from build_host import build
from conftest import TESTS, Host
from test_scan import at, frame, frames

from lorasim.device_map import make_device_map, refresh_walk
from lorasim.recordings import SCAN_HEADER, read_scan
from lorasim.routes import make_lines, make_route, save_route
from lorasim.simulation import REALISTIC_EFFECTS, Settings
from lorasim.sites import Site, save_plan
from lorasim.virtual_receiver import simulate_scan, simulate_walk
from lorasim.walk_recordings import WALK_HEADER, read_walk

GARDEN = Site("garden", Settings(width_m=30.0, height_m=20.0, spacing_m=10.0), 3)
YARD = Site("yard", Settings(width_m=20.0, height_m=10.0, spacing_m=10.0), 5)
WORLD = Settings(**REALISTIC_EFFECTS)  # of the virtual receiver
ROUND = make_route(GARDEN, [(0, 0), (30, 0), (30, 20), (0, 20), (0, 5)])
LINES = make_lines(GARDEN, 5)
ZERO = at(1, 0)  # when cycle 0 of a walk begins


def text(lines):
    return "".join(line + "\n" for line in lines).encode()


def partition(name):
    """Its offset and its size in partitions.csv."""
    with open(TESTS.parent / "partitions.csv", encoding="utf-8") as table:
        rows = csv.reader(line for line in table if not line.startswith("#"))
        found, = ((int(row[3], 0), int(row[4], 0)) for row in rows if row[0] == name)
    return found


def by_the_program(folder):
    """{name: content} of the plans and routes that the desktop program writes for the receiver."""
    save_plan(GARDEN, folder / "plan.csv")
    save_plan(YARD, folder / "plan-yard.csv")
    save_route(GARDEN, ROUND, folder / "Żółty ogród 2.csv")
    save_route(GARDEN, LINES, folder / "refresh.csv")
    return {path.name: path.read_bytes() for path in folder.iterdir()}


def make_map(folder, scan, refresh=None):
    """The map that the desktop program makes of these recordings of the garden."""
    path = folder / "recording.csv"
    path.write_bytes(scan)
    scan = read_scan(GARDEN, [path])
    if refresh is None:
        return make_device_map(GARDEN, scan)
    path.write_bytes(refresh)
    return make_device_map(GARDEN, scan, refresh_walk(scan, read_walk(path, GARDEN)))


def raw(rssi, snr):
    """The numbers of the chip for the levels in a row."""
    numbers = -2 * float(rssi), 4 * float(snr)
    assert all(number.is_integer() for number in numbers)
    return tuple(map(int, numbers))


def signal(cycle, station):
    """RssiPkt and SnrPkt of a frame, made up; None when it is lost."""
    if (3 * cycle + 5 * station) % 17 == 0:
        return None
    return 90 + 9 * station + 7 * cycle % 13, 40 - 2 * station - cycle % 5


def scan(host, plan, site, steps, signal=signal, power_cut=False):
    """Plays the scan from a power-up on, and gives the rows it has to record. A step is `start N D`, which measures
    this one to its end, or another command. `signal`: what is heard, by cycle and station. With `power_cut` the power
    fails when the end of the last measurement is stored: only its start is left."""
    cycle, events, rows = 0, [], []
    for step in steps:
        command, *measurement = step.split(" ")
        if command != "start":
            events.append((at(cycle), step))
            cycle += 1
            continue
        events.append((at(cycle), command))
        place = ",".join(measurement)
        kept = len(rows) + 1
        rows.append(f"{place},0,0,,")
        for seq in range(1, site.frames_per_direction + 1):  # they begin with the next cycle
            rows += [f"{place},{s},{seq},{heard[0] / -2},{heard[1] / 4}" for s in (1, 2, 3, 4)
                     if (heard := signal(cycle + seq, s))]
        rows.append(f"{place},0,{site.frames_per_direction},,")
        cycle += site.frames_per_direction + 1
    events += [frame(c, s, *signal(c, s), site=site.id.upper()) for c in range(cycle + 1) for s in (1, 2, 3, 4)
               if signal(c, s)]
    lines = text(f"{time} {what}" for time, what in sorted(events))
    start = host.flash.read_bytes()
    operations = host.operations("scan", plan, data=lines)
    if power_cut:
        host.flash.write_bytes(start)
        assert host.run("scan", plan, options=["--cut", operations], data=lines).returncode == 3
        rows = rows[:kept]
    return text(rows)


def whole_scan(host):
    """Plays the whole scan of the garden, in which the virtual receiver tells what is heard."""
    count = GARDEN.frames_per_direction
    heard = {}
    for row in simulate_scan(GARDEN, WORLD):
        node, direction, station, seq, *levels = row.split(",")
        if station != "0":
            measurement = 4 * (int(node) - 1) + int(direction) - 1
            heard[measurement * (count + 1) + int(seq), int(station)] = raw(*levels)
    steps = [f"start {node} {direction}" for node in range(1, len(GARDEN.nodes) + 1) for direction in (1, 2, 3, 4)]
    return scan(host, "plan.csv", GARDEN, steps,
                lambda cycle, station: heard.get((cycle, station)) if cycle % (count + 1) else signal(cycle, station))


def walk(host, route, number, options, map_id="none", before=(), detour=(), power_cut=False):
    """Plays walk `number` of the virtual receiver along the route in the garden, and gives the recording it has to
    leave. `before`: events before the start. `detour`: more presses as (ms, command, row or None). With `power_cut` the
    power fails in the middle, when the rows of an update are stored: those of the updates before are left."""
    events = [*frames([0], site=GARDEN.id.upper()), *before, (at(0), "start")]
    rows, pressed = [], None  # rows: (when it happens, row)
    for row in simulate_walk(GARDEN, route, WORLD, number).rows:
        time, event, what, _, _, *levels = row.split(",")
        moment = ZERO + int(time) * 1000
        if event == "frame":
            moment, heard = frame(1 + int(time) // GARDEN.period_ms, int(what), *raw(*levels), site=GARDEN.id.upper())
            events.append((moment, heard))
        elif event == "point":
            events.append((moment, "same" if what == pressed else "next"))
            pressed = what
        else:
            events.append((moment, "finish"))
            moment = float("inf")
        rows.append((moment, row))
    for time, command, row in detour:
        events.append((ZERO + time * 1000, command))
        rows += [(ZERO + time * 1000, f"{time},{row}")] if row else []
    options = [*options, "--calculate", 800]
    cut = []
    if power_cut:
        lines = text(f"{time} {what}" for time, what in sorted(events, key=lambda event: event[0]))
        start = host.flash.read_bytes()
        cut = ["--cut", host.operations("walk", *map(str, options), data=lines) // 2]
        host.flash.write_bytes(start)
    shown = host.play("walk", *options, events=events, before=cut, code=3 if cut else 0)
    # The position is calculated with random numbers of the firmware, so its row can only be taken from the screen.
    positions = [(moment, what.split(" ")[1:]) for moment, what in shown if what.startswith("position ")]
    update = GARDEN.frames_per_update * GARDEN.period_ms
    rows += [(moment, f"{update * n},live,{heard},{x},{y},,") for n, (moment, (x, y, heard)) in enumerate(positions, 1)]
    if cut:
        rows = [(moment, row) for moment, row in rows if moment <= ZERO + len(positions) * update * 1000]
    return walk_head(map_id) + text(row for _, row in sorted(rows, key=lambda row: row[0]))


def fill_flash(host, folder):
    """{name: content}, written as a device does, and the map that the program makes last. The content of recordings and
    marks is put together here, and must be what scans and walks have left."""
    files = by_the_program(folder) | {"empty.txt": b"", "station.txt": b"3\n"}  # one flash for all devices
    for name, data in files.items():
        host.ok("put", name, data=data)
    files["scan-001.csv"] = scan_head(GARDEN) + whole_scan(host)
    files["map.bin"] = make_map(folder, files["scan-001.csv"])
    host.ok("put", "map.bin", data=files["map.bin"])
    files["walk-001.csv"] = walk(host, LINES, 1, ["--plan", "plan.csv", "--route", "refresh.csv"])

    map_id = f"{int.from_bytes(files['map.bin'][-4:], 'little'):08x}"
    with_map = ["--map", "map.bin", "--plan", "plan.csv", "--route", "Żółty ogród 2.csv"]
    # Ended before cycle 0 has begun, which leaves only the header. Then the walk, with checkpoint 2 skipped and 3
    # pressed by mistake; after the undo 2 is the next one again.
    too_short = [(at(0, 0.1), "start"), (at(0, 0.2), "finish")]
    mistake = [(5000, "skip", None), (5500, "next", "point,3,30.0,20.0,,"), (6500, "undo", "undo,3,,,,")]
    files["walk-002.csv"] = walk_head(map_id)
    files["walk-003.csv"] = walk(host, ROUND, 5, [*with_map, "--seed", 5], map_id, too_short, mistake)
    files["walk-004.csv"] = walk(host, ROUND, 3, [*with_map, "--seed", 9], map_id, power_cut=True)

    yard = scan(host, "plan-yard.csv", YARD, ["start 1 1", "start 1 2", "skip direction", "start 1 4", "repeat 1 2",
                                              "start 1 2", "skip node", "start 3 1"])
    more = scan(host, "plan-yard.csv", YARD, ["start 3 2", "repeat 5 1", "start 5 1"], power_cut=True)
    files["scan-002.csv"] = scan_head(YARD) + yard + b"\n" + more  # a power-up ends a line that may be cut
    # Marks: 4 bits for each node, direction 1 is the lowest.
    internal = {f".skipped-{site.id}": (b"#lorasim-skipped,1\n" + marks).ljust(513, b"\0")
                for site, marks in ((GARDEN, b""), (YARD, b"\xF4"))}
    assert host.files() == files
    assert {name: host.ok("get-internal", name) for name in internal} == internal
    return files | internal, make_map(folder, files["scan-001.csv"], files["walk-001.csv"])


def scan_head(site):
    return text(["#lorasim-scan,1", f"#site,{site.id}", SCAN_HEADER])


def walk_head(map_id):
    return text(["#lorasim-walk,1", f"#site,{GARDEN.id}", f"#map,{map_id}", f"#period,{GARDEN.period_ms}",
                 f"#update,{GARDEN.frames_per_update}", WALK_HEADER])


def interrupt_replacing(host, name, new):
    """Cuts the power in the last operation that still leaves the old file: `new` lies whole in the temporary file."""
    start = host.flash.read_bytes()
    old = host.ok("get", name)
    for cut in range(host.operations("put", name, data=new), 0, -1):
        host.flash.write_bytes(start)
        assert host.run("put", name, options=["--cut", cut], data=new).returncode == 3
        left = host.flash.read_bytes()  # every further command would tidy up
        if host.ok("get", name) == old:
            host.flash.write_bytes(left)
            return
    sys.exit("No power cut leaves the old file.")


def main():
    parser = argparse.ArgumentParser(description="Make a flash of the present version for test_old_data.py.")
    parser.add_argument("name", help="folder to create in old-data/, e.g. stage-2")
    folder = TESTS / "old-data" / parser.parse_args().name
    if folder.exists():
        sys.exit(f"{folder} exists already, and old data is never made anew.")
    with tempfile.TemporaryDirectory() as work:
        work = pathlib.Path(work)
        host = Host(build(work / "build"), work / "flash.bin")
        _, size = partition("files")
        host.ok("format", str(size))
        by_program = work / "by the program"
        by_program.mkdir()
        files, new_map = fill_flash(host, by_program)
        interrupt_replacing(host, "map.bin", new_map)
        flash = host.flash.read_bytes()
    files[".new"] = new_map
    folder.mkdir(parents=True)
    (folder / "flash.bin.xz").write_bytes(lzma.compress(flash, preset=9))
    lines = [f"{len(data)} {hashlib.sha256(data).hexdigest()} {name}" for name, data in sorted(files.items())]
    (folder / "expected.txt").write_bytes(text([f"partition files {size}", *lines]))


if __name__ == "__main__":
    main()
