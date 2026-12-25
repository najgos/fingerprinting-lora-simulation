"""The flash of the user still opens: one set per stage in old-data/, made by the version of that time.

How a set is made, and what its files say, stands in make_old_data.py.
"""
import hashlib
import lzma

import pytest
from conftest import TESTS, Disk, Host
from make_old_data import partition
from test_scan import at, frames, texts

from lorasim.recordings import read_scan
from lorasim.simulation import Settings
from lorasim.sites import Site

SETS = sorted(folder.name for folder in (TESTS / "old-data").iterdir())


def read_expected(folder):
    """The bytes of the partition and {name: (size, checksum)}."""
    partition, *entries = (folder / "expected.txt").read_text(encoding="utf-8").splitlines()
    split = [line.split(" ", 2) for line in entries]
    return int(partition.removeprefix("partition files ")), {name: (int(size), sha) for size, sha, name in split}


def open_set(fwhost, tmp_path, name):
    """A flash with the content of the set."""
    host = Host(fwhost, tmp_path / "flash.bin")
    host.flash.write_bytes(lzma.decompress((TESTS / "old-data" / name / "flash.bin.xz").read_bytes()))
    return host


def test_there_is_old_data():
    assert {"stage-0", "stage-1"} <= set(SETS)  # a set that is missing would be left out silently below


def test_the_files_stay_in_their_place():
    """Anywhere else a new program would not find the files that are on the devices."""
    assert partition("files") == (0x150000, 0x6B0000)


def size_and_sha(data):
    return len(data), hashlib.sha256(data).hexdigest()


@pytest.mark.parametrize("name", SETS)
def test_an_old_flash_still_opens(fwhost, tmp_path, name):
    size, expected = read_expected(TESTS / "old-data" / name)
    host = open_set(fwhost, tmp_path, name)
    # littlefs refuses a partition of another size than the one it was formatted for
    assert host.flash.stat().st_size == size == partition("files")[1]

    expected.pop(".new")
    assert host.operations("list") > 0, "the first command removes what the power cut left over"
    assert host.operations("list") == 0
    shown = {file: entry for file, entry in expected.items() if not file.startswith(".")}
    files = host.files()
    assert {file: size_and_sha(data) for file, data in files.items()} == shown

    files["a new file.bin"] = b"new" * 5000
    host.ok("put", "a new file.bin", data=files["a new file.bin"])
    disk = Disk(host, tmp_path).export()
    assert disk.files() == files
    assert host.operations("disk-import", disk.image, "--eject") == 0
    assert disk.take_over() == [] and host.files() == files
    internal = {file: entry for file, entry in expected.items() if file.startswith(".")}
    assert {file: size_and_sha(host.ok("get-internal", file)) for file in internal} == internal


def go_on(host, tmp_path, site, plan, recording, events):
    """Goes on with an old scan. Gives what is shown, the rows added to the recording, and what the desktop program
    makes of the recording before and after."""
    def read():
        path = tmp_path / recording
        path.write_bytes(host.files()[recording])
        return read_scan(site, [path])

    old, before = read(), host.files()
    assert before[plan] == ("\n".join(site.plan_lines()) + "\n").encode()
    shown = texts(host, [*frames(range(60), rssi=120, snr=40, site=site.id.upper()), *events], plan=plan)
    new, after = read(), host.files()
    rows = after.pop(recording).removeprefix(before.pop(recording)).decode()
    assert after == before, "only the recording has changed"
    return shown, rows, old, new


def rows_of(place, count):
    """A measurement as in `go_on`, without a frame lost; the line end before it is the one after a power-up."""
    return (f"\n{place},0,0,,\n" + "".join(f"{place},{station},{seq},-60.0,10.0\n" for seq in range(1, count + 1)
                                          for station in (1, 2, 3, 4)) + f"{place},0,{count},,\n")


def test_the_scan_of_stage_1_goes_on_where_the_power_was_cut(fwhost, tmp_path):
    """1 3 was skipped, 1 2 repeated, 4 1 chosen by hand and broken off. Of 80 measurements 5 are complete."""
    site = Site("garden", Settings(width_m=40.0, height_m=30.0, spacing_m=10.0), 20)
    shown, rows, old, new = go_on(open_set(fwhost, tmp_path, "stage-1"), tmp_path, site, "plan.csv", "scan-001.csv",
                                  [(at(0), "start"), (at(25), "finish")])
    assert shown == ["fits 74 of 74", "next 4 1", "waiting 4 1", "begin 4 1", "done 4 1", "next 2 3", "closed"]
    assert rows == rows_of("4,1", 20)
    complete = {(1, 1), (1, 2), (1, 4), (2, 1), (2, 2)}
    assert set(old.measurements) == complete and set(new.measurements) == complete | {(4, 1)}
    # About the file itself: only the one broken off. That the scan is not finished stands in other warnings.
    for scan in (old, new):
        (path, warning), = scan.file_warnings
        assert "node 4, direction 1 was started but not finished; left out" in warning
    # 5 and 6 measurements of 20 frames, some lost on the way
    assert old.frames_expected == 100 and all(90 <= n < 100 for n in old.frames_received)
    assert new.frames_received == [n + 20 for n in old.frames_received]


def test_the_other_scan_of_stage_1_goes_on_with_its_own_marks(fwhost, tmp_path):
    """Node 1 and 2 2 were skipped, 2 1 and 2 3 are complete, of 24 measurements."""
    site = Site("yard", Settings(width_m=20.0, height_m=10.0, spacing_m=10.0), 5)
    skipped = [f"skipped {n} {d}" for n, d in [(1, 1), (1, 2), (1, 3), (1, 4), (2, 2)]]
    host = open_set(fwhost, tmp_path, "stage-1")
    shown, rows, old, new = go_on(host, tmp_path, site, "plan-yard.csv", "scan-002.csv", [
        (at(0), "start"), *((at(10 + i), "skip node") for i in range(4)), (at(20), "finish")])
    assert shown == ["fits 17 of 17", "next 2 4", "waiting 2 4", "begin 2 4", "done 2 4", "next 3 1", "next 4 1",
                     "next 5 1", "next 6 1", "finished", *skipped,
                     *(f"skipped {n} {d}" for n in (3, 4, 5, 6) for d in (1, 2, 3, 4)), "closed"]
    assert rows == rows_of("2,4", 5)
    assert set(old.measurements) == {(2, 1), (2, 3)} and set(new.measurements) == {(2, 1), (2, 3), (2, 4)}
    assert old.file_warnings == new.file_warnings == []
