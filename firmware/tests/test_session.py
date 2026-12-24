"""When the USB disk appears, saves and goes. The expected times follow from the rules: saved 5 s after the last
write, away from the bus after 3 s of sleep."""
import pytest
from conftest import SCAN, fill, tool

BEFORE = {"scan-001.csv": SCAN * 9, "scan-002.csv": SCAN, "plan.csv": b"old plan"}
COPIED = {**BEFORE, "plan.csv": b"new plan" * 900, "map.bin": b"m" * 3000}  # taken over without deletions
EJECTED = {name: data for name, data in COPIED.items() if name != "scan-002.csv"}
GONE = ["leave-bus", "disk-off", "saved", "join-bus"]


class Session:
    def __init__(self, host, folder):
        self.host, self.folder = host, folder

    def image(self, name, data):
        path = self.folder / name
        path.write_bytes(data)
        return path

    def play(self, *events, options=()):
        """What the device does, as {time: words}; `write` alone is the changed disk."""
        lines = [f"{e} {self.changed}" if e.endswith("write") else e for e in events]
        self.result = self.host.run("disk-session", options=options, data="\n".join(lines).encode())
        done = {}
        for line in self.result.stdout.decode().splitlines():
            time, word = line.split(" ")
            done.setdefault(int(time), []).append(word)
        return done


@pytest.fixture
def session(host, disk, tmp_path):
    fill(host, BEFORE)
    session = Session(host, tmp_path)
    disk.export()
    session.damaged = session.image("damaged.img", bytes(disk.image.stat().st_size))
    disk.write("plan.csv", COPIED["plan.csv"])
    disk.write("map.bin", COPIED["map.bin"])
    disk.delete("scan-002.csv")
    session.changed = session.image("changed.img", disk.image.read_bytes())
    disk.write("huge.bin", b"h" * 200_000)
    session.too_full = session.image("full.img", disk.image.read_bytes())
    return session


@pytest.mark.parametrize("events, done, files", [
    # Writing.
    (["0 connect", "60000 end"], {0: ["disk-on"]}, BEFORE),
    (["0 connect", *(f"{t} write" for t in range(1000, 200_000, 4000)), "210000 end"],  # the last one at 197 s
     {0: ["disk-on"], 202_000: ["saved"]}, COPIED),
    (["0 connect", "1000 write", "6000 write", "20000 end"],
     {0: ["disk-on"], 6000: ["saved"], 11_000: ["saved"]}, COPIED),
    # Ejecting. The 5 s after the write do not count any more.
    (["0 connect", "1000 write", "1001 eject", "9000 end"], {0: ["disk-on"], 1001: ["disk-off", "saved"]}, EJECTED),
    (["0 connect", "1000 write", "6000 eject", "9000 end"],
     {0: ["disk-on"], 6000: ["saved", "disk-off", "saved"]}, EJECTED),
    (["0 connect", "1000 eject", "2000 write", "3000 eject", "9000 end"],
     {0: ["disk-on"], 1000: ["disk-off", "saved"]}, BEFORE),
    (["0 connect", "1000 write", "2000 suspend", "3000 eject", "9000 resume", "20000 end"],
     {0: ["disk-on"], 3000: ["disk-off", "saved"]}, EJECTED),
    (["0 connect", "1000 eject", "2000 suspend", "9000 resume", "10000 connect", "11000 end"],
     {0: ["disk-on"], 1000: ["disk-off", "saved"], 10_000: ["disk-on"]}, BEFORE),
    # Sleeping.
    (["0 connect", "1000 write", "2000 suspend", "4999 resume", "20000 end"],
     {0: ["disk-on"], 6000: ["saved"]}, COPIED),
    (["0 connect", "1000 write", "3000 suspend", "9000 end"], {0: ["disk-on"], 6000: GONE}, COPIED),
    (["0 connect", "1000 write", "4000 suspend", "9000 end"], {0: ["disk-on"], 6000: ["saved"], 7000: GONE}, COPIED),
    (["0 connect", "1000 suspend", "3000 resume", "3500 suspend", "6000 resume", "20000 end"],
     {0: ["disk-on"]}, BEFORE),
    (["0 connect", "1000 suspend", "9000 resume", "10000 connect", "11000 end"],
     {0: ["disk-on"], 4000: GONE, 10_000: ["disk-on"]}, BEFORE),
    # The cable pulled and plugged in again at once: the disk is still there with what was written to it.
    (["0 connect", "1000 write", "2000 suspend", "3000 connect", "20000 end"],
     {0: ["disk-on"], 6000: ["saved"]}, COPIED),
    (["0 connect", "1000 write", "2000 suspend", "3000 connect", "4000 eject", "20000 end"],
     {0: ["disk-on"], 4000: ["disk-off", "saved"]}, EJECTED),
    # Measuring.
    (["0 measure", "100 connect", "200 suspend", "9000 finish", "10000 measure", "20000 end"], {}, BEFORE),
    (["0 measure", "100 connect", "200 suspend", "9000 finish", "10000 resume", "20000 end"],
     {10_000: ["disk-on"]}, BEFORE),
    (["0 measure", "100 connect", "200 suspend", "900 connect", "1000 finish", "2000 end"],
     {1000: ["disk-on"]}, BEFORE),
    (["0 measure", "100 connect", "200 eject", "1000 finish", "2000 end"], {}, BEFORE),
    (["0 connect", "1000 measure", "2000 finish", "3000 suspend", "5999 measure", "6000 measure", "7000 connect",
      "8000 finish", "9000 end"],
     {0: ["disk-on"], 1000: ["refused"], 5999: ["refused"], 6000: GONE, 8000: ["disk-on"]}, BEFORE),
    (["0 connect", "1000 eject", "2000 measure", "3000 connect", "4000 finish", "5000 end"],
     {0: ["disk-on"], 1000: ["disk-off", "saved"], 4000: ["disk-on"]}, BEFORE),
])
def test_orders_of_events(session, host, events, done, files):
    assert session.play(*events) == done
    assert host.files() == files


@pytest.mark.parametrize("kind", ["damaged", "too_full"])
def test_after_a_failure_one_can_try_again(session, host, kind):
    start, bad = host.flash.read_bytes(), f"write {getattr(session, kind)}"
    assert session.play("0 connect", f"1000 {bad}", "7000 write", "20000 end") == {
        0: ["disk-on"], 6000: ["failed"], 12_000: ["saved"]}
    assert host.files() == COPIED
    host.flash.write_bytes(start)
    assert session.play("0 connect", f"1000 {bad}", "7000 eject", "8000 connect", "9000 write", "10000 eject",
                        "11000 end") == {
        0: ["disk-on"], 6000: ["failed"], 7000: ["disk-off", "failed"], 8000: ["disk-on"],
        10_000: ["disk-off", "saved"]}
    assert host.files() == EJECTED
    host.flash.write_bytes(start)
    assert session.play("0 connect", f"1000 {bad}", "2000 suspend", "6000 measure", "7000 finish", "8000 connect",
                        "9000 write", "10000 suspend", "14000 end") == {
        0: ["disk-on"], 5000: ["leave-bus", "disk-off", "failed", "join-bus"], 8000: ["disk-on"], 13_000: GONE}
    assert host.files() == COPIED


def test_a_disk_that_cannot_be_made_does_not_block_measuring(host, disk, tmp_path):
    """1000 tiny files take 1000 sectors on the disk but few blocks in the flash, and the rest of the flash is full."""
    host.ok("format", str(1024 * 1024))
    disk.export()
    names = [tmp_path / f"{i:03}.txt" for i in range(1000)]
    for name in names:
        name.write_bytes(b"x")
    tool("mcopy", "-i", disk.image, *names, "::/")
    disk.take_over()
    host.ok("put", "map.bin", data=b"m" * 800_000)
    session = Session(host, tmp_path)
    assert session.play("0 connect", "1000 measure", "2000 finish", "3000 connect", "3500 end") == {
        0: ["failed"], 3000: ["failed"]}
    host.ok("put", "map.bin", data=b"m")
    assert session.play("0 connect", "1000 end") == {0: ["disk-on"]}


def test_a_power_cut_at_any_moment(session, host):
    """Saved without deletions at 6 s, saved again with them at 7 s."""
    start = host.flash.read_bytes()
    events = ["0 connect", "1000 write", "7000 eject", "8000 end"]
    count = host.operations("disk-session", data="\n".join(
        f"{e} {session.changed}" if e.endswith("write") else e for e in events).encode())
    assert count > 5
    for cut in range(1, count + 1):
        host.flash.write_bytes(start)
        done = session.play(*events, options=["--cut", cut])
        assert session.result.returncode == 3
        files = host.files()
        assert files["scan-001.csv"] == BEFORE["scan-001.csv"], f"cut {cut}"
        assert files["plan.csv"] in (BEFORE["plan.csv"], COPIED["plan.csv"]), f"cut {cut}"
        assert files.get("map.bin", COPIED["map.bin"]) == COPIED["map.bin"], f"cut {cut}"
        if "saved" in done.get(6000, []):
            assert {**files, "scan-002.csv": SCAN} == COPIED, f"cut {cut}"
        else:
            assert files["scan-002.csv"] == SCAN, f"cut {cut}"
        assert session.play(*events)[7000] == ["disk-off", "saved"], f"cut {cut}"
        assert host.files() == EJECTED, f"cut {cut}"


@pytest.mark.parametrize("lines", ["connect", "0 connected", "5 connect\n4 end", "0 write", "-1 end", "0 write no.img"])
def test_wrong_events(host, lines):
    assert host.refused("disk-session", data=lines.encode()).startswith("error: line ")
