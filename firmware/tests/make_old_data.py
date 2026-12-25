"""Makes a flash as the present version leaves it, for test_old_data.py:

    PYTHONPATH=. .venv/bin/python firmware/tests/make_old_data.py stage-N

Run it once at the end of a stage. A set that has been made is never made again or changed: it stands for the flash of
the user, which later versions must still open. It is a new folder old-data/stage-N with two files:

flash.bin.xz   the whole partition `files`, compressed
expected.txt   `partition files SIZE`: the partition of partitions.csv and its bytes; then `SIZE SHA256 NAME` for every
               file. They come from what was written here, not from reading the flash. A name that starts with a dot
               is internal and not shown: `.new` is what a power cut left over, `.skipped-SITE` the marks of a site

Stage 1: two sites are being scanned, "garden" with plan.csv and "yard" with plan-yard.csv. What has been measured and
skipped stands in `fill_flash`.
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
from test_scan import at, frame

from lorasim.device_map import make_device_map
from lorasim.recordings import SCAN_HEADER, read_scan
from lorasim.routes import make_lines, make_route, save_route
from lorasim.simulation import Settings
from lorasim.sites import Site, save_plan
from lorasim.virtual_receiver import save_scan, simulate_scan

GARDEN = Site("garden", Settings(width_m=40.0, height_m=30.0, spacing_m=10.0), 20)
YARD = Site("yard", Settings(width_m=20.0, height_m=10.0, spacing_m=10.0), 5)


def text(lines):
    return "".join(line + "\n" for line in lines).encode()


def partition(name):
    """Its offset and its size in partitions.csv."""
    with open(TESTS.parent / "partitions.csv", encoding="utf-8") as table:
        rows = csv.reader(line for line in table if not line.startswith("#"))
        found, = ((int(row[3], 0), int(row[4], 0)) for row in rows if row[0] == name)
    return found


def by_the_program(folder):
    """{name: content} of the files that the desktop program writes for the receiver."""
    whole_scan = folder / "scan.csv"
    save_scan(GARDEN, simulate_scan(GARDEN, GARDEN.settings), whole_scan)
    for site, name in ((GARDEN, "plan.csv"), (YARD, "plan-yard.csv")):
        save_plan(site, folder / name)
    save_route(GARDEN, make_route(GARDEN, [(0, 0), (40, 0), (40, 30)]), folder / "Żółty ogród 2.csv")
    save_route(GARDEN, make_lines(GARDEN, 10), folder / "refresh.csv")
    (folder / "map.bin").write_bytes(make_device_map(GARDEN, read_scan(GARDEN, [whole_scan])))
    whole_scan.unlink()  # only for the map
    return {path.name: path.read_bytes() for path in folder.iterdir()}


def signal(cycle, station):
    """RssiPkt and SnrPkt of a frame, made up; None when it is lost."""
    if (3 * cycle + 5 * station) % 17 == 0:
        return None
    return 90 + 9 * station + 7 * cycle % 13, 40 - 2 * station - cycle % 5


def scan(host, plan, site, steps, power_cut=False):
    """Plays the scan from a power-up on, and gives the rows it has to record. A step is `start N D`, which measures
    this one to its end, or another command. With `power_cut` the power fails when the end of the last measurement is
    stored: only its start is left."""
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


def fill_flash(host, folder):
    """{name: content}, written as a device does. The content of recordings and marks is put together here, and must be
    what the scan has left."""
    files = by_the_program(folder) | {"empty.txt": b""}
    for name, data in files.items():
        host.ok("put", name, data=data)
    garden = scan(host, "plan.csv", GARDEN, ["start 1 1", "start 1 2", "skip direction", "start 1 4", "repeat 1 2",
                                             "start 1 2", "start 2 1"])
    yard = scan(host, "plan-yard.csv", YARD, ["skip node", "start 2 1", "skip direction", "start 2 3"])
    more = scan(host, "plan.csv", GARDEN, ["start 2 2", "repeat 4 1", "start 4 1"], power_cut=True)
    files["scan-001.csv"] = scan_head(GARDEN) + garden + b"\n" + more  # a power-up ends a line that may be cut
    files["scan-002.csv"] = scan_head(YARD) + yard
    # Marks: 4 bits for each node, direction 1 is the lowest.
    internal = {f".skipped-{site.id}": (b"#lorasim-skipped,1\n" + marks).ljust(513, b"\0")
                for site, marks in ((GARDEN, b"\x04"), (YARD, b"\x2F"))}
    assert host.files() == files
    assert {name: host.ok("get-internal", name) for name in internal} == internal
    return files | internal


def scan_head(site):
    return text(["#lorasim-scan,1", f"#site,{site.id}", SCAN_HEADER])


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
    parser.add_argument("name", help="folder to create in old-data/, e.g. stage-1")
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
        files = fill_flash(host, by_program)
        new_map = b"LMAP" + b"new map " * 1200
        interrupt_replacing(host, "map.bin", new_map)
        flash = host.flash.read_bytes()
    files[".new"] = new_map
    folder.mkdir(parents=True)
    (folder / "flash.bin.xz").write_bytes(lzma.compress(flash, preset=9))
    lines = [f"{len(data)} {hashlib.sha256(data).hexdigest()} {name}" for name, data in sorted(files.items())]
    (folder / "expected.txt").write_bytes(text([f"partition files {size}", *lines]))


if __name__ == "__main__":
    main()
