"""No operation of the store may ever change another file: many random histories, compared byte by byte after each step.

tests/host/store_histories.cpp puts, renames, removes and appends on flashes that are almost empty to almost full, with
small files in a folder of several pairs of blocks, and also checks that no block belongs to two files. With littlefs
2.11.3 as it is, without the change described in common/littlefs/README.md, each of these cases finds a mistake.
"""
import pathlib
import re
import subprocess

from conftest import fill
from test_plan import larger_plan

BOARD = 7_012_352  # the partition `files`

# Flash, bytes for the search for free blocks, a power cut in one of so many steps (0: never), histories, steps in each.
CASES = [(196_608, 128, 3, 150, 80), (131_072, 8, 0, 200, 80), (524_288, 8, 2, 150, 80), (BOARD, 128, 3, 60, 80)]


def test_random_histories(fwhost):
    program = pathlib.Path(fwhost).with_name("store_histories")
    runs = [subprocess.Popen([program, *map(str, (size, lookahead, cuts, 1, count, steps))], stdout=subprocess.PIPE,
                             stderr=subprocess.STDOUT, text=True) for size, lookahead, cuts, count, steps in CASES]
    said = [run.communicate()[0] for run in runs]
    assert [run.returncode for run in runs] == [0] * len(CASES), said
    for (_, _, cuts, count, steps), text in zip(CASES, said, strict=True):
        done, cut, full, pairs = map(int, re.fullmatch(r"steps (\d+), .* (\d+), .* (\d+), .* (\d+) pairs .*\n",
                                                       text).groups())
        assert done == count * steps and full > done / 100 and pairs >= 4
        assert cut > done / 10 if cuts else cut == 0


# What once happened. When the pair of blocks with the old name is divided while a file is renamed, the file that
# follows this name in the folder was overwritten: here always map.bin.

def test_opening_a_scan_changes_no_other_file(host):
    sizes = {"walk-006.csv": 0, "route-1.csv": 367, "route-7.csv": 331, "route-5.csv": 435, "walk-002.csv": 117,
             "walk-007.csv": 144, "map.bin": 81_920, "walk-003.csv": 90, "route-6.csv": 268, "route-8.csv": 433,
             "route-2.csv": 197, "walk-005.csv": 313, "plan.csv": 0, "walk-004.csv": 90, "walk-001.csv": 90,
             "route-4.csv": 293, "route-3.csv": 401}
    content = {name: b"x" * size for name, size in sizes.items()} | {"plan.csv": larger_plan(60)}
    for size in range(80, 90):  # about every second one led to the damage: where littlefs searches is random
        content["walk-006.csv"] = b"x" * size
        host.ok("format", "196608")
        fill(host, content)
        host.ok("scan", "plan.csv")
        files = host.files()
        assert files.pop("scan-001.csv").startswith(b"#lorasim-scan,1\n")
        assert files == content


def test_renaming_on_the_usb_disk_changes_no_other_file(host, disk):
    host.ok("format", "196608")
    sizes = {"walk-001.csv": 401, "route-2.csv": 221, "route-1.csv": 301, "route-8.csv": 412, "walk-008.csv": 301,
             "walk-002.csv": 435, "route-7.csv": 347, "map.bin": 60_000, "walk-005.csv": 317, "route-3.csv": 431,
             "route-5.csv": 402, "route-6.csv": 269, "walk-003.csv": 256, "walk-004.csv": 384, "walk-007.csv": 343,
             "walk-006.csv": 419, "route-4.csv": 386}
    content = {name: name.encode() * (size // len(name)) for name, size in sizes.items()}
    fill(host, content)
    disk.export().rename("walk-004.csv", "a.csv")
    assert disk.take_over() == []
    content["a.csv"] = content.pop("walk-004.csv")
    assert host.files() == content
