"""The files of a device in its flash: replacing, appending, names, a full flash and power cuts."""
import pathlib
import random
import re
import subprocess

import pytest
from conftest import fill

BLOCK = 4096


def lines(first, last):
    return [b"%d,1,1,%d,-71.5,9.25\n" % (i, i) for i in range(first, last + 1)]


# --- files and names -------------------------------------------------------------------------------------------------

def test_files_of_all_sizes_come_back(host):
    rng = random.Random(1)
    content = {f"file {size}.bin": rng.randbytes(size) for size in (0, 1, 511, 512, 513, 4096, 4097, 30_000)}
    fill(host, content)
    assert host.files() == content


def test_a_file_is_replaced_whatever_the_case_of_its_name(host):
    host.ok("put", "map.bin", data=b"old" * 5000)
    host.ok("put", "MAP.bin", data=b"new")
    host.ok("append", "Map.BIN", data=b" and more")
    assert host.files() == {"map.bin": b"new and more"}
    assert host.ok("get", "MAP.BIN") == b"new and more"


@pytest.mark.parametrize("name", ["Żółw 2.csv", "a.b.c", "~$plan.csv", "ą" * 127])
def test_possible_names(host, name):
    host.ok("put", name, data=b"x")
    assert host.files() == {name: b"x"}


@pytest.mark.parametrize("name", [
    "", ".", "..", ".new", ".hidden", "folder/a.csv", "a\\b", "a:b", "a?", "a*", 'a"', "a<b", "a>b", "a|b", "a\nb",
    "a\x7f", "end.", "end ", "ą" * 128,
    # not UTF-8: a stray byte, a cut character, "/" written too long, a surrogate, beyond the last character
    b"a\xb1", b"a\xc5", b"a\xc0\xaf", b"a\xed\xa0\x80", b"a\xf4\x90\x80\x80"])
def test_names_windows_cannot_show_are_refused(host, name):
    before = host.flash.read_bytes()
    for command in ("put", "append", "get"):
        assert host.refused(command, name, data=b"x\n") == "error: a file cannot have this name\n"
    assert host.flash.read_bytes() == before


def test_errors(host, tmp_path):
    assert host.refused("get", "nothing.csv") == "error: there is no file nothing.csv\n"
    assert host.refused("format", "5000").startswith("error: ")
    assert host.refused("put").startswith("error: usage")
    host.flash.write_bytes(bytes(128 * 1024))
    assert host.refused("list").startswith("error: ")
    host.flash = tmp_path / "missing.bin"
    assert host.refused("list").startswith("error: ")


def test_append_synchronizes_every_line(host):
    host.ok("put", "scan-001.csv", data=b"header\n")
    assert host.ok("append", "scan-001.csv", data=b"a\n\nlast") == b"synced 1\nsynced 2\nsynced 3\n"
    assert host.files() == {"scan-001.csv": b"header\na\n\nlast"}


def test_reading_does_not_touch_the_flash(host):
    host.ok("put", "map.bin", data=b"x" * 9000)
    assert host.operations("list") == host.operations("get", "map.bin") == 0
    assert host.operations("put", "map.bin", data=b"y" * 9000) > 0


# --- a full flash ----------------------------------------------------------------------------------------------------

def test_a_file_that_does_not_fit_changes_nothing(host):
    content = {"map.bin": b"m" * 50_000, "scan-001.csv": b"s" * 30_000}
    fill(host, content)
    # 32 blocks, 2 of them for the folder, 13 and 8 for the files (50,000 and 30,000 bytes), 4 in reserve: 5 are left
    message = r"error: not enough space for \S+, 20480 bytes are free\n"
    assert re.fullmatch(message, host.refused("put", "plan.csv", data=b"p" * 60_000))
    assert re.fullmatch(message, host.refused("put", "map.bin", data=b"p" * 40_000)), "the old one stays until the end"
    assert host.files() == content
    host.ok("put", "plan.csv", data=b"p" * 20_000)


def test_a_flash_full_of_small_files_refuses_the_next_one(host):
    """Files up to 512 bytes lie in the blocks of the folder. If it cannot grow, writing on would stop littlefs."""
    content = {}
    for i in range(300):
        name, data = f"file {i:03}.csv", b"%03d" % i * 100
        r = host.run("put", name, data=data)
        if r.returncode != 0:
            assert r.returncode == 1, r.stderr
            break
        content[name] = data
    assert len(content) > 50
    for name in ("a.bin", "file 010x.bin", "z.bin"):
        for size in (0, 100, 511, 512, 513, 4000):
            assert host.refused("put", name, data=b"x" * size).startswith("error: not enough space"), (size, name)
    assert host.files() == content


def test_a_full_flash_keeps_every_synchronized_line(host):
    host.ok("put", "map.bin", data=b"m" * 80_000)
    line = b"x" * 999 + b"\n"
    r = host.run("append", "walk-001.csv", data=line * 200)
    *synced, error = r.stdout.decode().splitlines()
    assert r.returncode == 1 and error.startswith("error: not enough space")
    assert synced == [f"synced {i}" for i in range(1, len(synced) + 1)] and len(synced) > 20
    assert host.files() == {"map.bin": b"m" * 80_000, "walk-001.csv": line * len(synced)}


# --- power cuts ------------------------------------------------------------------------------------------------------

def test_the_operation_of_the_cut_is_done_in_half(host):
    size = 8 * BLOCK
    new = b"\xff" * size

    def after(cut):
        r = host.run("format", str(size), options=["--cut", cut, "--count"])
        assert (r.returncode, r.stdout) == (3, b"")
        return host.flash.read_bytes()

    # The first operation erases a block: its first half is erased, the other holds random bytes.
    first = after(1)
    changed = [i for i in range(size) if first[i] != new[i]]
    block = changed[0] // BLOCK * BLOCK
    assert block + BLOCK // 2 <= changed[0] and changed[-1] < block + BLOCK
    assert len(set(first[block + BLOCK // 2:block + BLOCK])) > 200
    # The second one programs the erased block, in pieces of at least 128 bytes.
    whole, half = after(3)[block:block + BLOCK], after(2)[block:block + BLOCK]
    end = len(half.rstrip(b"\xff"))
    assert 0 < end <= BLOCK // 2 and half[:end] == whole[:end] != b"\xff" * end


def test_a_cut_after_the_last_operation_does_not_happen(host):
    start = host.flash.read_bytes()
    count = host.operations("put", "a.bin", data=b"a" * 5000)
    for cut, code in ((count, 3), (count + 1, 0)):
        host.flash.write_bytes(start)
        assert host.run("put", "a.bin", options=["--cut", cut], data=b"a" * 5000).returncode == code


def test_what_a_cut_leaves_over_is_hidden_and_its_space_comes_back(host):
    old, new = b"o" * 50_000, b"n" * 50_000
    host.ok("put", "map.bin", data=old)
    start = host.flash.read_bytes()
    count = host.operations("put", "map.bin", data=new)
    contents = []
    for cut in range(1, count + 1):
        host.flash.write_bytes(start)
        assert host.run("put", "map.bin", options=["--cut", cut], data=new).returncode == 3
        found = host.files()
        assert found in ({"map.bin": old}, {"map.bin": new}), f"cut {cut}"
        contents.append(found["map.bin"])
        host.ok("put", "map.bin", data=new)  # fits only when nothing is left over: 30 blocks, 13 for each file
        assert host.files() == {"map.bin": new}
    assert old in contents


def test_a_cut_hides_no_other_file(host):
    """With many files the folder has several parts, and a new file moves from one to another."""
    content = {f"file {i:03}.csv": b"%d" % i for i in range(150)}
    fill(host, content)
    start = host.flash.read_bytes()
    for name in ("z.bin", "file 075.csv"):
        host.flash.write_bytes(start)
        for cut in range(1, host.operations("put", name, data=b"new") + 1):
            host.flash.write_bytes(start)
            assert host.run("put", name, options=["--cut", cut], data=b"new").returncode == 3
            names = [line.split(" ", 1)[1] for line in host.ok("list").decode().splitlines()]
            assert set(content) - set(names) == set(), f"cut {cut}"
            assert host.ok("get", "file 000.csv") == b"0"


def test_many_power_cuts_in_a_row(host):
    """Appending and replacing on one flash that is never repaired, with a power cut in most commands."""
    rng = random.Random(2)
    rows, map_bin, cuts = b"", None, 0
    for step in range(300):
        options = ["--cut", rng.randint(1, 25)] if rng.random() < 0.8 else []
        if rng.random() < 0.6:
            more = lines(step * 10, step * 10 + rng.randint(0, 5))
            r = host.run("append", "scan-001.csv", options=options, data=b"".join(more))
            synced = r.stdout.count(b"synced")
            left = host.files().get("scan-001.csv", b"")
            # one more line may have arrived than was reported
            assert left in {rows + b"".join(more[:n]) for n in (synced, synced + 1)}, f"step {step}"
            rows = left
        else:
            new = rng.randbytes(rng.choice([100, 3000, 20_000]))
            r = host.run("put", "map.bin", options=options, data=new)
            left = host.files().get("map.bin")
            assert left == new if r.returncode == 0 else left in (map_bin, new), f"step {step}"
            map_bin = left
        assert r.returncode in ((0, 3) if options else (0,)), r
        cuts += r.returncode == 3
        assert host.files().get("scan-001.csv", b"") == rows and host.files().get("map.bin") == map_bin
    assert cuts > 100 and len(rows) > 5000


# --- the board is switched on ----------------------------------------------------------------------------------------

def test_how_a_board_starts(host, fwhost):
    """It never formats what could be recordings. `unreadable` leads to the advice to format: not when only the reading
    has failed, the files may be good then."""
    def start(good=1_000_000):
        r = subprocess.run([pathlib.Path(fwhost).with_name("flash_start"), host.flash, str(good)], capture_output=True,
                           text=True, timeout=60)
        assert r.returncode == 0, r
        answer, changes, files = r.stdout.split()
        assert files == ("listed" if answer in ("ok", "formatted") else "refused")
        return answer, int(changes)

    host.ok("put", "scan-001.csv", data=b"x" * 5000)
    files = host.flash.read_bytes()
    answers = [start(good) for good in range(50)]
    assert answers[-1] == ("ok", 0)
    failures = answers.index(("ok", 0))
    assert failures > 3 and set(answers[:failures]) == {("failed", 0)}

    for content in (b"\xff" * len(files), random.Random(1).randbytes(len(files))):  # a new board, another program
        host.flash.write_bytes(content)
        answer, changes = start()
        assert answer == "formatted" and changes > 0
        assert start(0) == ("failed", 0) and start(20)[0] == "failed"

    word = files.index(b"littlefs") + 8
    host.flash.write_bytes(files[:word] + b"\0" * (2 * BLOCK - word) + files[2 * BLOCK:])
    assert start() == ("unreadable", 0)
    assert start(0) == start(1) == ("failed", 0)
