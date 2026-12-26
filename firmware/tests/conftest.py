"""The host program for the tests, built once, and the disk it makes. mtools play the computer."""
import base64
import csv
import pathlib
import re
import subprocess
import sys
import zlib

import pytest

TESTS = pathlib.Path(__file__).resolve().parent
PINS = (TESTS.parent / "common/pins.h").read_text(encoding="utf-8")


def constant(line):
    """The number in this line of pins.h, where a person may change it: the tests follow."""
    return re.search(f"^{line} = ([0-9.]+);", PINS, re.M)[1]


SCREEN_ROTATION = int(constant("constexpr int SCREEN_ROTATION"))
CLOCK_MV = round(1000 * float(constant("constexpr float CLOCK_SUPPLY")))
SCAN = b"#lorasim-scan,1\n#site,32a93ba7\nnode,direction,station,seq,rssi_dbm,snr_db\n1,1,0,0,,\n"


class Host:
    """fwhost and one flash."""

    def __init__(self, program, flash):
        self.program, self.flash = program, flash

    def run(self, command, *args, options=(), data=b""):
        return subprocess.run([self.program, *map(str, options), command, self.flash, *args], input=data,
                              capture_output=True, timeout=60)

    def ok(self, command, *args, data=b""):
        r = self.run(command, *args, data=data)
        assert r.returncode == 0, (command, args, r.stdout[-200:], r.stderr)
        return r.stdout

    def refused(self, command, *args, data=b""):
        r = self.run(command, *args, data=data)
        assert r.returncode == 1, (command, args, r)
        return r.stdout.decode()

    def operations(self, command, *args, data=b""):
        r = self.run(command, *args, options=["--count"], data=data)
        assert r.returncode == 0
        return int(re.fullmatch(r"operations (\d+)\n", r.stderr.decode())[1])

    def play(self, command, *args, events, before=(), code=0):
        """The lines the receiver shows as (time, text). `events`: [(time, text)], in any order."""
        lines = "".join(f"{t} {what}\n" for t, what in sorted(events, key=lambda e: e[0]))
        r = self.run(command, *map(str, args), options=before, data=lines.encode())
        assert r.returncode == code, (r.stdout[-300:], r.stderr)
        return [(int(t), what) for t, what in (line.split(" ", 1) for line in r.stdout.decode().splitlines())]

    def files(self):
        """{name: content}; the sizes in the list agree with the contents."""
        found = {}
        for line in self.ok("list").decode().splitlines():
            size, name = line.split(" ", 1)
            found[name] = self.ok("get", name)
            assert len(found[name]) == int(size)
        return found


class Trial:
    """The board with a trial program. `log`: the file for what happens at its pins."""

    def __init__(self, program, name, log):
        self.program, self.name, self.log = program, name, log

    def run(self, events, *options):
        lines = "".join(f"{t} {what}\n" for t, what in sorted(events, key=lambda e: e[0]))
        return subprocess.run([self.program, self.name, *map(str, options), "--chips", self.log],
                              input=lines, capture_output=True, text=True, timeout=60)

    def play(self, events, *options):
        """[(time, word, rest)] of everything the board has said and sent."""
        r = self.run(events, *options)
        assert r.returncode == 0 and not r.stderr, (r.stdout[-300:], r.stderr)
        return [(int(t), word, rest) for t, word, rest in (line.split(" ", 2) for line in r.stdout.splitlines())]

    def pins(self):
        return [(int(t), *rest) for t, *rest in (line.split(" ") for line in self.log.read_text().splitlines())]


def typed(text, end="\r"):
    """The event of a word at the serial port."""
    return f"serial {(text + end).encode().hex()}"


def texts(shown, since=0, until=10 ** 12):
    """The lines a trial has said in this time."""
    return [rest for t, word, rest in shown if word == "text" and since <= t < until]


def fill(host, content):
    for name, data in content.items():
        host.ok("put", name, data=data)


def partition(name):
    """Its offset and its size in partitions.csv."""
    with open(TESTS.parent / "partitions.csv", encoding="utf-8") as table:
        rows = csv.reader(line for line in table if not line.startswith("#"))
        found, = ((int(row[3], 0), int(row[4], 0)) for row in rows if row[0] == name)
    return found


def tool(*args):
    r = subprocess.run([str(a) for a in args], capture_output=True, timeout=60)
    assert r.returncode == 0, (args, r)
    return r.stdout


def request(number, text):
    """A line for the serial port, by the description in serial_files.h."""
    body = f"{number} {text}".encode()
    return b"\n@%08x %s\n" % (zlib.crc32(body), body)


def putting(number, name, data):
    """The requests [(number, text)] that write a file through the serial port."""
    parts = [data[i:i + 3072] for i in range(0, len(data), 3072)]
    return [(number, f"put {len(data)} {zlib.crc32(data):08x} {name}"),
            *((number + 1 + i, f"data {i * 3072} {base64.b64encode(part).decode()}") for i, part in enumerate(parts)),
            (number + 1 + len(parts), "end")]


def answers(shown):
    """{number of the request: (time, its last answer)} from the lines `serial HEX` of a played board."""
    said = [(t, bytes.fromhex(text.removeprefix("serial "))) for t, text in shown if text.startswith("serial ")]
    found, line = {}, b""
    for time, part in said:
        *lines, line = (line + part).split(b"\n")
        for whole in filter(None, lines):
            crc, body = whole.removeprefix(b"@").split(b" ", 1)
            assert int(crc, 16) == zlib.crc32(body)
            number, answer = body.decode().split(" ", 1)
            found[int(number)] = time, answer
    return found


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


@pytest.fixture(scope="session")
def fwhost(tmp_path_factory):
    out = tmp_path_factory.mktemp("fwhost")
    r = subprocess.run([sys.executable, TESTS / "build_host.py", "--out", out], capture_output=True, text=True)
    assert r.returncode == 0, r.stdout + r.stderr
    return r.stdout.splitlines()[-1]


@pytest.fixture
def host(fwhost, tmp_path):
    """An empty flash of 128 kB."""
    host = Host(fwhost, tmp_path / "flash.bin")
    host.ok("format", str(128 * 1024))
    return host


@pytest.fixture
def disk(host, tmp_path):
    return Disk(host, tmp_path)
