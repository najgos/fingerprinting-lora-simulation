"""The flash of the user still opens: one set per stage in old-data/, made by the version of that time.

How a set is made, and what its files say, stands in make_old_data.py.
"""
import hashlib
import lzma

import pytest
from conftest import TESTS, Disk, Host
from make_old_data import partition

SETS = sorted(folder.name for folder in (TESTS / "old-data").iterdir())


def read_expected(folder):
    """The bytes of the partition and {name: (size, checksum)}."""
    partition, *entries = (folder / "expected.txt").read_text(encoding="utf-8").splitlines()
    split = [line.split(" ", 2) for line in entries]
    return int(partition.removeprefix("partition files ")), {name: (int(size), sha) for size, sha, name in split}


def test_there_is_old_data():
    assert "stage-0" in SETS  # without any set the test below would be left out silently


def test_the_files_stay_in_their_place():
    """Anywhere else a new program would not find the files that are on the devices."""
    assert partition("files") == (0x150000, 0x6B0000)


@pytest.mark.parametrize("name", SETS)
def test_an_old_flash_still_opens(fwhost, tmp_path, name):
    folder = TESTS / "old-data" / name
    size, expected = read_expected(folder)
    flash = lzma.decompress((folder / "flash.bin.xz").read_bytes())
    # littlefs refuses a partition of another size than the one it was formatted for
    assert len(flash) == size == partition("files")[1]
    host = Host(fwhost, tmp_path / "flash.bin")
    host.flash.write_bytes(flash)

    assert ".new" in expected
    assert host.operations("list") > 0, "the first command removes what the power cut left over"
    assert host.operations("list") == 0
    shown = {file: entry for file, entry in expected.items() if not file.startswith(".")}
    files = host.files()
    assert {file: (len(data), hashlib.sha256(data).hexdigest()) for file, data in files.items()} == shown

    files["a new file.bin"] = b"new" * 5000
    host.ok("put", "a new file.bin", data=files["a new file.bin"])
    disk = Disk(host, tmp_path).export()
    assert disk.files() == files
    assert host.operations("disk-import", disk.image, "--eject") == 0
    assert disk.take_over() == [] and host.files() == files
