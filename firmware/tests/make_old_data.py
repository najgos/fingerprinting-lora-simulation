"""Makes a flash as the present version leaves it, for test_old_data.py: python firmware/tests/make_old_data.py stage-N

Run it once at the end of a stage. A set that has been made is never made again or changed: it stands for the flash of
the user, which later versions must still open. It is a new folder old-data/stage-N with two files:

flash.bin.xz   the whole partition `files`, compressed
expected.txt   `partition files SIZE`: the partition of partitions.csv and its bytes; then `SIZE SHA256 NAME` for every
               file. They come from what was written here, not from reading the flash. A name that starts with a dot
               is internal and not shown: `.new` is what a power cut left over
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

SCAN_HEADER = ["#lorasim-scan,1", "#site,32a93ba7", "node,direction,station,seq,rssi_dbm,snr_db"]
WALK_HEADER = ["#lorasim-walk,1", "#site,32a93ba7", "#map,none", "#period,4122", "#update,1",
               "time_ms,event,number,x_m,y_m,rssi_dbm,snr_db"]


def text(lines):
    return "".join(line + "\n" for line in lines).encode()


def scan():
    for node in range(1, 41):
        for direction in range(1, 5):
            yield f"{node},{direction},0,0,,"
            for station in range(1, 5):
                yield f"{node},{direction},{station},1,-{40 + (7 * node + 5 * direction + 11 * station) % 60}.5,9.25"
            yield f"{node},{direction},0,1,,"


def partition(name):
    """Its offset and its size in partitions.csv."""
    with open(TESTS.parent / "partitions.csv", encoding="utf-8") as table:
        rows = csv.reader(line for line in table if not line.startswith("#"))
        found, = ((int(row[3], 0), int(row[4], 0)) for row in rows if row[0] == name)
    return found


def fill_flash(host):
    """{name: content}, written as a device does: recordings line by line, other files whole. The content is made up."""
    files = {
        "plan.csv": text(["#lorasim-plan,1", "#site,32a93ba7", "#name,example", "node,x_m,y_m", "1,0.0,0.0"]),
        "Żółty ogród 2.csv": text(["#lorasim-route,1", "#site,32a93ba7", "point,x_m,y_m", "1,0.0,0.0", "2,20.0,0.0"]),
        "empty.txt": b"",
        "map.bin": b"LMAP" + bytes(i * i % 251 for i in range(6000))}
    for name, data in files.items():
        host.ok("put", name, data=data)
    recordings = {
        "scan-001.csv": text([*SCAN_HEADER, *scan()]),  # several blocks
        "walk-001.csv": text([*WALK_HEADER, "0,point,1,0.0,0.0,,", "515,frame,1,,,-10.5,9.75", "9000,end,,,,,"])}
    for name, data in recordings.items():
        host.ok("append", name, data=data)
    return files | recordings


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
        files = fill_flash(host)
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
