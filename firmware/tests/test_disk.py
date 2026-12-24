"""The USB disk: a FAT image from the files in the flash, and its changes taken back. mtools play the computer."""
import itertools
import re
import subprocess

import pytest

SCAN = b"#lorasim-scan,1\n#site,32a93ba7\nnode,direction,station,seq,rssi_dbm,snr_db\n1,1,0,0,,\n"


def tool(*args):
    r = subprocess.run([str(a) for a in args], capture_output=True, timeout=60)
    assert r.returncode == 0, (args, r)
    return r.stdout


class Disk:
    def __init__(self, host, folder):
        self.host, self.folder, self.image = host, folder, folder / "disk.img"

    def export(self):
        self.host.ok("disk-export", self.image)
        tool("fsck.fat", "-n", self.image)
        return self

    def files(self):
        names = [n[3:] for n in tool("mdir", "-b", "-i", self.image, "::/").decode().splitlines()]
        return {n: tool("mtype", "-i", self.image, f"::/{n}") for n in names if n and not n.endswith("/")}

    def write(self, name, data):
        source = self.folder / "source.tmp"
        source.write_bytes(data)
        tool("mcopy", "-o", "-i", self.image, source, f"::/{name}")

    def delete(self, name):
        tool("mdel", "-i", self.image, f"::/{name}")

    def rename(self, old, new):
        tool("mren", "-i", self.image, f"::/{old}", f"::/{new}")

    def take_over(self, how="--eject"):
        """The names of the kept files."""
        *kept, last = self.host.ok("disk-import", self.image, how).decode().splitlines()
        assert last == "Saved" and all(line.startswith("kept ") for line in kept)
        return [line.removeprefix("kept ") for line in kept]

    def refused(self, message, how="--eject"):
        before = self.host.flash.read_bytes()
        said = self.host.refused("disk-import", self.image, how)
        assert re.fullmatch(f"error: {message}.*\n", said), said
        assert self.host.flash.read_bytes() == before, "a refused disk changed the flash"


@pytest.fixture
def disk(host, tmp_path):
    return Disk(host, tmp_path)


def fill(host, content):
    for name, data in content.items():
        host.ok("put", name, data=data)


# --- the disk --------------------------------------------------------------------------------------------------------

@pytest.mark.parametrize("size", [32_768, 1_048_576, 1_830_912, 1_880_064, 1_929_216, 2_097_152, 6_291_456])
def test_disks_of_all_sizes(host, disk, size):
    """Between FAT12 and FAT16 (4085 clusters, a disk of about 2 MB) FatFs and Windows draw the line differently."""
    host.ok("format", str(size))
    content = {"map.bin": b"m" * 5000, "Żółw 2.csv": b"", "scan-001.csv": SCAN}
    fill(host, content)
    disk.export()
    boot = disk.image.read_bytes()[:512]

    def number(at):
        return int.from_bytes(boot[at:at + 2], "little")
    assert number(11) == 512 and number(510) == 0xAA55
    sectors = number(19) or int.from_bytes(boot[32:36], "little")
    clusters = (sectors - number(14) - boot[16] * number(22) - number(17) // 16) // boot[13]
    assert not 4085 - 16 < clusters < 4085 + 16
    assert disk.image.stat().st_size == size + 256 * 1024
    assert disk.files() == content
    assert host.operations("disk-import", disk.image, "--eject") == 0


def test_the_short_name_of_one_file_can_be_the_name_of_another(host, disk):
    """For a long name FAT also needs a short one, here LONGNA~1.CSV."""
    names = ["LONGNA~1.CSV", "a long name.csv", "long name 1.csv", "long name 2.csv", "longna~2.csv", "ALONGN~1.CSV"]
    content = {name: name.encode() for name in names}
    fill(host, content)
    assert disk.export().files() == content


def test_names_differ_only_as_on_the_disk(host, disk):
    fill(host, {"Ż.csv": b"old", "Ωя.csv": b"1", "ß": b"2"})
    host.ok("put", "ż.csv", data=b"new")
    assert host.files() == {"Ż.csv": b"new", "Ωя.csv": b"1", "ß": b"2"}
    host.refused("put", "a\uffff.csv", data=b"x")  # FAT fills its entries with this character
    fill(host, {"𝄞 clef": b"3", " space.x": b"4", "+,;=[].t": b"5", "x" * 255: b"6", "ą" * 127: b"7"})
    disk.export()
    assert host.operations("disk-import", disk.image, "--eject") == 0


def test_a_folder_of_the_flash_with_many_files(host, disk):
    host.ok("format", str(1024 * 1024))
    content = {f"walk-{i:03} of the large garden.csv": b"%d" % i for i in range(300)}
    fill(host, content)
    host.ok("put", "map.bin", data=b"m" * 700_000)
    assert disk.export().files() == {**content, "map.bin": b"m" * 700_000}


# --- changes ---------------------------------------------------------------------------------------------------------

def test_new_changed_and_deleted_files(host, disk):
    fill(host, {"plan.csv": b"old plan", "map.bin": b"m" * 3000, "route.csv": b"r"})
    disk.export()
    disk.write("PLAN.CSV", b"new plan" * 900)
    disk.write("a new file.txt", b"n" * 600)
    disk.write("empty", b"")
    disk.delete("route.csv")
    tool("mmd", "-i", disk.image, "::/folder")
    disk.write("folder/ignored.txt", b"i")
    disk.write(".ignored too", b"i")
    new = {"plan.csv": b"new plan" * 900, "map.bin": b"m" * 3000, "a new file.txt": b"n" * 600, "empty": b""}
    assert disk.take_over("--unplug") == []
    assert host.files() == {**new, "route.csv": b"r"}
    assert host.operations("disk-import", disk.image, "--unplug") == 0
    assert disk.take_over() == []
    assert host.files() == new


def test_a_recording_is_never_changed(host, disk):
    recordings = {"Scan-001.CSV": b"by its name", "walk-7.csv": b"", "old.txt": SCAN, "w": b"#lorasim-walk,1\n"}
    others = {"scan.csv": b"no recording", "walk-1.txt": b"#lorasim-plan,1\n", "ascan-1.csv": b"x"}
    fill(host, {**recordings, **others})
    disk.export()
    for name in [*recordings, *others]:
        disk.write(name, b"spoiled")
    assert sorted(disk.take_over()) == sorted(recordings)
    assert host.files() == {**recordings, **dict.fromkeys(others, b"spoiled")}


def test_a_renamed_recording_is_never_missing(host, disk):
    """Deleting the old name first would lose the recording when the power fails before the copy is written."""
    content = {"scan-001.csv": SCAN * 200, "map.bin": b"m" * 2000}
    fill(host, content)
    disk.export()
    disk.rename("scan-001.csv", "garden in june.csv")
    start = host.flash.read_bytes()
    for cut in itertools.count(1):
        host.flash.write_bytes(start)
        r = host.run("disk-import", disk.image, "--eject", options=["--cut", cut])
        assert SCAN * 200 in host.files().values(), f"cut {cut}"
        if r.returncode == 0:
            break
    assert cut > 1 and host.files() == {"garden in june.csv": SCAN * 200, "map.bin": b"m" * 2000}


def test_a_recording_renamed_to_a_kept_one_stays(host, disk):
    content = {"scan-001.csv": SCAN, "scan-002.csv": SCAN * 2}
    fill(host, content)
    disk.export()
    disk.delete("scan-001.csv")
    disk.rename("scan-002.csv", "scan-001.csv")
    assert sorted(disk.take_over()) == ["scan-001.csv", "scan-002.csv"]
    assert host.files() == content


# --- damaged and too full disks --------------------------------------------------------------------------------------

@pytest.fixture
def changed(host, disk):
    """A disk with a good change beside every damage. FAT12, so the table begins at 512 with 1.5 bytes per cluster."""
    fill(host, {"a.bin": b"a" * 1000, "b.bin": b"b" * 1000, "c.bin": b"c" * 1000})  # clusters 2-3, 4-5, 6-7
    disk.export()
    disk.write("new.bin", b"n" * 100)  # cluster 8
    disk.good = disk.image.read_bytes()
    root = disk.good.index(b"A       BIN")

    def damage(at, data):
        image = bytearray(disk.good)
        image[at:at + len(data)] = data
        disk.image.write_bytes(image)

    def link(cluster, to):
        at = 512 + cluster + cluster // 2
        both = int.from_bytes(disk.good[at:at + 2], "little")
        both = both & 0x000F | to << 4 if cluster % 2 else both & 0xF000 | to
        damage(at, both.to_bytes(2, "little"))
    disk.damage, disk.link, disk.root = damage, link, root
    return disk


def test_the_disk_without_damage_is_taken_over(changed, host):
    changed.link(2, 3)  # as it was
    assert changed.image.read_bytes() == changed.good
    changed.take_over()
    assert host.files()["new.bin"] == b"n" * 100


@pytest.mark.parametrize("cluster, to", [
    (2, 0),       # the rest of the file is marked as free
    (2, 0xFFF),   # it ends too early
    (3, 8),       # it goes on into another file
    (3, 9),       # it is too long
    (2, 2),       # it goes round in circles
    (3, 2),
    (2, 1),       # outside the disk
    (2, 0xFF0),
    (2, 0xFF7),   # a bad sector
])
def test_a_damaged_file_changes_nothing(changed, cluster, to):
    changed.link(cluster, to)
    changed.refused("the disk is damaged")
    changed.refused("the disk is damaged", "--unplug")


def test_two_files_in_the_same_clusters(changed):
    changed.damage(changed.root + 32 + 26, b"\x02\x00")  # b.bin begins where a.bin does
    changed.refused("the disk is damaged")
    changed.refused("the disk is damaged", "--unplug")


def test_wrong_entries_of_the_folder(changed):
    entry = changed.good[changed.root:changed.root + 32]
    for bad in (entry[:28] + b"\xff\xff\xff\xff",  # the size
                entry[:28] + bytes(4),             # empty, but with clusters
                entry[:26] + bytes(2) + entry[28:],
                b"B" + entry[1:],                  # a second b.bin
                b"\x01" + entry[1:],               # no character of a name
                entry[:11] + b"\x18" + entry[12:]):
        changed.damage(changed.root, bad)
        changed.refused("the disk is damaged")
        changed.refused("the disk is damaged", "--unplug")


def test_a_lost_folder_deletes_nothing(changed, host):
    """The disk looks empty, but its table still knows the clusters of the files."""
    changed.damage(changed.root, bytes(512))
    changed.refused("the disk is damaged")
    changed.take_over("--unplug")  # nothing new, and deletions do not count
    assert set(host.files()) == {"a.bin", "b.bin", "c.bin"}


def test_a_folder_that_contains_itself(changed):
    changed.image.write_bytes(changed.good)
    tool("mmd", "-i", changed.image, "::/one")
    tool("mmd", "-i", changed.image, "::/one/two")
    changed.good = changed.image.read_bytes()
    first = changed.good.index(b"ONE        \x10")
    second = changed.good.index(b"TWO        \x10")
    changed.damage(second + 26, changed.good[first + 26:first + 28])
    changed.refused("the disk is damaged", "--unplug")


@pytest.mark.parametrize("at, data", [
    (0, bytes(512)),
    (11, b"\x00\x04"),               # sectors of 1024 bytes
    (13, b"\x00"),                   # no sectors in a cluster
    (14, b"\xff\xff"),               # the table begins behind the end
    (16, b"\x03"),                   # three tables
    (17, b"\xf0\xff"),               # a root folder larger than the disk
    (19, b"\xff\xff"),               # more sectors than the image has
    (22, b"\x01\x00"),               # a table too short for the clusters
    (512, bytes(3)),                 # the first entry of the table
])
def test_a_wrong_boot_sector(changed, at, data):
    changed.damage(at, data)
    changed.refused("the disk is damaged")
    changed.refused("the disk is damaged", "--unplug")


@pytest.mark.parametrize("size", [0, 1, 511, 512, 700, 5000, 70_000, 390_000])
def test_an_image_that_ends_too_early(changed, size):
    changed.image.write_bytes(changed.good[:size])
    changed.refused("the disk is damaged")


def test_what_does_not_fit_changes_nothing(host, disk):
    """A flash of 32 blocks: 2 for the folder, 13 for the map, 5 for the scan; 4 stay in reserve: 8 are left."""
    content = {"map.bin": b"m" * 50_000, "scan-001.csv": b"s" * 20_000}
    fill(host, content)
    disk.export()
    disk.write("a.bin", b"a" * 1000)
    disk.write("map.bin", b"n" * 40_000)
    disk.refused("not enough space")
    disk.write("map.bin", b"n" * 20_000)
    disk.take_over()
    assert host.files() == {**content, "a.bin": b"a" * 1000, "map.bin": b"n" * 20_000}


def test_deletions_make_room(host, disk):
    content = {"map.bin": b"m" * 50_000, "scan-001.csv": b"s" * 40_000}
    fill(host, content)
    disk.export()
    disk.delete("scan-001.csv")
    disk.write("new map.bin", b"n" * 40_000)
    disk.refused("not enough space", "--unplug")
    disk.take_over()
    assert host.files() == {"map.bin": b"m" * 50_000, "new map.bin": b"n" * 40_000}


def test_errors(host, tmp_path):
    assert host.refused("disk-import", tmp_path / "missing.img", "--eject").startswith("error: ")
    assert host.refused("disk-import", tmp_path / "missing.img").startswith("error: usage")
    assert host.refused("disk-import", tmp_path / "missing.img", "--now").startswith("error: usage")
    assert host.refused("disk-export", tmp_path / "missing" / "disk.img").startswith("error: ")
