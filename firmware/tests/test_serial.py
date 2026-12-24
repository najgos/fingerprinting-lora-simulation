"""The serial fallback: the protocol of the device, and firmware/bringup/serial_files.py on the computer."""
import base64
import os
import pathlib
import random
import re
import shlex
import subprocess
import sys
import tempfile
import threading
import time
import zlib

import pytest
from conftest import SCAN, fill, request

TOOL = pathlib.Path(__file__).resolve().parents[1] / "bringup" / "serial_files.py"
sys.path.insert(0, str(TOOL.parent))
import serial_files  # noqa: E402

CONTENT = {"scan-001.csv": SCAN * 200, "Żółta ścieżka 2.csv": b"r" * 5000, "empty.txt": b"",
           "map.bin": b"old map " * 99}


# --- the device ------------------------------------------------------------------------------------------------------

def answers(host, *lines, code=0, options=()):
    """What the device answers, as (ID, text)."""
    r = host.run("serial", data=b"".join(lines), options=options)
    assert r.returncode == code, r
    found = []
    for line in r.stdout.split(b"\n"):
        if line:
            crc, body = re.fullmatch(rb"@([0-9a-f]{8}) (.*)", line).groups()
            assert int(crc, 16) == zlib.crc32(body)
            number, _, text = body.decode().partition(" ")
            found.append((int(number), text))
    return found


def put_lines(name, data, first=1, crc=None):
    parts = [data[i:i + 3072] for i in range(0, len(data), 3072)]
    texts = [f"put {len(data)} {zlib.crc32(data) if crc is None else crc:08x} {name}",
             *(f"data {i * 3072} {base64.b64encode(part).decode()}" for i, part in enumerate(parts)), "end"]
    return [request(first + i, text) for i, text in enumerate(texts)]


def test_lines_as_described(host):
    """The checksums were worked out with the crc32 of another program (gzip)."""
    fill(host, {"plan of 1.csv": b"plan\n"})
    r = host.run("serial", data=b"@57acbd7c 7 list 0\n@6f295299 8 read 0 plan of 1.csv\n")
    assert r.stdout.split(b"\n")[1].endswith(b" " + base64.b64encode(b"5 plan of 1.csv\n"))
    assert r.stdout.split(b"\n")[3].endswith(b" cGxhbgo=")


@pytest.mark.parametrize("before", [
    b"ESP-ROM:esp32s3-20210327\r\nrst:0x1 (POWERON)", b"@", b"@1234", b"\0\xff\n\n@ \n@00000000 \n", b"x" * 10_000,
    request(1, "delete map.bin")[:-3], request(1, "delete map.bin").replace(b"map", b"mbp"),
    request(1, "delete map.bin").replace(b"@", b"@0"), request("-1", "delete map.bin"), request("x", "delete map.bin")])
def test_other_text_and_damaged_lines_are_ignored(host, before):
    fill(host, CONTENT)
    assert answers(host, before, request(2, "delete empty.txt"), before) == [(2, "done")]
    assert host.files() == {k: v for k, v in CONTENT.items() if k != "empty.txt"}


@pytest.mark.parametrize("text", [
    "", "put", "put 5", "put 5 12345678", "put 5 1234567x a.csv", "put -5 12345678 a.csv", "put 5000000000 0 a.csv",
    "data 0 AAAA", "data", "end", "end 5", "read", "read x map.bin", "read 0", "read 0 ", "read 0 nothing.csv",
    "delete", "delete ", "delete nothing.csv", "delete .new", "put 1 0 .new", "put 1 0 a/b", "put 1 0 a:b", "format"])
def test_wrong_requests_change_nothing(host, text):
    fill(host, CONTENT)
    (_, answer), = answers(host, request(1, text))
    assert answer.split(" ")[0] in ("error", "restart") and len(answer) > 20
    assert host.files() == CONTENT


@pytest.mark.parametrize("data", ["0 AAA", "0 A===", "0 AA=A", "0 AA AA", "0 ====", "0 AA-A", "1 AAAA", "0 AAAAAAAA"])
def test_wrong_parts_are_not_taken(host, data):
    said = answers(host, request(1, f"put 3 {zlib.crc32(bytes(3)):08x} new.bin"), request(2, "data " + data),
                   request(3, "data 0 AAAA"), request(4, "end"))
    assert said[1][1].split(" ")[0] in ("error", "restart")
    assert said[3] == (4, "done") and host.files() == {"new.bin": bytes(3)}


def test_repeated_requests_do_no_harm(host):
    """After a lost answer the computer sends the same line again."""
    fill(host, CONTENT)
    new = random.Random(1).randbytes(10_000)
    lines = put_lines("map.bin", new)
    said = answers(host, *(line for line in lines for _ in range(3)), *[request(9, "delete scan-001.csv")] * 3,
                   *put_lines("scan-001.csv", SCAN, 20))
    assert [text for _, text in said] == ["go"] * 15 + ["done"] * 6 + ["go", "go", "done"]
    assert host.files() == {**CONTENT, "map.bin": new, "scan-001.csv": SCAN}
    # The whole transfer once more, also of a recording: it is already there.
    for name, data in (("map.bin", new), ("scan-001.csv", SCAN)):
        first = put_lines(name, data)[0]
        assert host.operations("serial", data=first) == 0
        assert answers(host, first) == [(1, "busy"), (1, "done")]


def test_a_recording_is_never_replaced(host):
    content = {"scan-001.csv": SCAN, "WALK-1.CSV": b"x", "garden.csv": SCAN}
    fill(host, content)
    for name in ("SCAN-001.csv", "walk-1.csv", "garden.csv"):
        for data in (SCAN * 2, SCAN[:-1] + b"!", b"", b"y"):
            assert {text.split(" ")[0] for _, text in answers(host, *put_lines(name, data))} <= \
                {"busy", "error", "restart"}
    assert host.files() == content


def test_a_file_that_did_not_arrive_whole_is_dropped(host):
    fill(host, CONTENT)
    new = random.Random(2).randbytes(10_000)
    lines = put_lines("map.bin", new)
    for wrong in (lines[:-1], lines[:2], lines[:2] + lines[3:], put_lines("map.bin", new, crc=5),
                  lines[:3] + [request(50, "delete empty.txt")] + lines[3:]):
        assert "done" not in answers(host, *wrong)[-1]
        assert host.files()["map.bin"] == CONTENT["map.bin"]
    assert answers(host, *lines[:3], *put_lines("map.bin", new, 60))[-1] == (64 + 1, "done")
    assert host.files()["map.bin"] == new


def test_a_full_flash(host):
    fill(host, {"map.bin": b"m" * 60_000})
    message = "error not enough space on the device, 45056 bytes are free"  # 32 blocks: 2 + 15 used, 4 in reserve
    assert answers(host, *put_lines("map.bin", b"n" * 80_000))[0] == (1, message)
    said = answers(host, *put_lines("map.bin", b"n" * 49_000))  # that it does not fit shows only at the end
    assert said[0] == (1, "go") and said[-1][1] == message
    assert host.files() == {"map.bin": b"m" * 60_000}


def test_a_power_cut_at_any_moment(host):
    fill(host, CONTENT)
    start, new = host.flash.read_bytes(), random.Random(3).randbytes(10_000)
    lines = [*put_lines("map.bin", new), request(9, "delete scan-001.csv")]
    count = host.operations("serial", data=b"".join(lines))
    for cut in range(1, count + 1):
        host.flash.write_bytes(start)
        said = answers(host, *lines, code=3, options=["--cut", cut])
        files = host.files()
        assert files.pop("map.bin") in ([new] if (5, "done") in said else [new, CONTENT["map.bin"]]), f"cut {cut}"
        assert files.pop("scan-001.csv", SCAN * 200) == SCAN * 200 and (9, "done") not in said
        assert set(files) == {"empty.txt", "Żółta ścieżka 2.csv"}
        assert answers(host, *lines)[-1] == (9, "done") or cut == count
        assert host.files()["map.bin"] == new


# --- the program of the computer -------------------------------------------------------------------------------------

def run_tool(*args, env=None):
    r = subprocess.run([sys.executable, TOOL, *map(str, args)], capture_output=True, timeout=60,
                       env={**os.environ, **(env or {})})
    assert b"Traceback" not in r.stderr, r.stderr.decode()
    return r


def through(program):
    return ["--command", shlex.join(map(str, program)), "--timeout", "0.5"]


@pytest.fixture
def device(host):
    return through([host.program, "serial", host.flash])


def test_all_commands(host, device, tmp_path):
    fill(host, CONTENT)
    assert run_tool(*device, "list").stdout == host.ok("list")
    out = tmp_path / "new folder" / "of the garden"
    assert run_tool(*device, "get", *CONTENT, "--to", out).returncode == 0
    assert {p.name: p.read_bytes() for p in out.iterdir()} == CONTENT
    new = {"Zażółć 1.csv": b"z" * 3072, "map.bin": b"new" * 9999, "nothing": b""}
    for name, data in new.items():
        (tmp_path / name).write_bytes(data)
    for _ in range(2):
        r = run_tool(*device, "put", *(tmp_path / name for name in new))
        assert r.returncode == 0 and "Zażółć 1.csv is on the device" in r.stdout.decode()
    r = run_tool(*device, "delete", "scan-001.csv", "no.csv", "empty.txt")
    assert r.returncode == 1 and r.stderr.decode() == "error: no.csv: there is no such file on the device\n"
    assert host.files() == {"Żółta ścieżka 2.csv": b"r" * 5000, **new}


def test_a_long_list(host, device):
    host.ok("format", str(1024 * 1024))
    fill(host, {f"walk-{i:03} of the large garden in the north.csv": b"%d" % i for i in range(150)})
    assert len(host.ok("list")) > 2 * 3072
    assert run_tool(*device, "list").stdout == host.ok("list")


def test_a_large_file(host, device, tmp_path):
    host.ok("format", str(6 * 1024 * 1024))
    data = random.Random(4).randbytes(1_500_000)
    (tmp_path / "map.bin").write_bytes(data)
    assert run_tool(*device, "put", tmp_path / "map.bin").returncode == 0
    assert run_tool(*device, "get", "map.bin", "--to", tmp_path / "out").returncode == 0
    assert (tmp_path / "out" / "map.bin").read_bytes() == data == host.ok("get", "map.bin")


def test_a_recording_of_the_computer_is_never_replaced(host, device, tmp_path):
    fill(host, {"scan-001.csv": SCAN * 2, "map.bin": b"new"})
    target = tmp_path / "scan-001.csv"
    for old, code in ((SCAN[:-1] + b"!", 1), (SCAN * 3, 1), (SCAN, 0), (SCAN * 2, 0)):  # the last two: it has grown
        target.write_bytes(old)
        (tmp_path / "map.bin").write_bytes(b"old")
        r = run_tool(*device, "get", "scan-001.csv", "map.bin", "--to", tmp_path)
        assert r.returncode == code and (b"never replaced" in r.stderr) == bool(code)
        assert target.read_bytes() == (old if code else SCAN * 2)
        assert (tmp_path / "map.bin").read_bytes() == b"new", "the other file is copied all the same"
    assert {p.name for p in tmp_path.iterdir()} == {"scan-001.csv", "map.bin", "flash.bin"}


class Noisy(serial_files.Program):
    """A connection that loses, doubles and changes bytes, adds text or ends, `count` times."""

    def __init__(self, command, rng, kinds, count):
        super().__init__(command)
        self.rng, self.kinds, self.count = rng, kinds, count

    def damage(self, data):
        if not data or self.count == 0 or self.rng.random() > 0.3:
            return data
        self.count -= 1
        kind, at = self.rng.choice(self.kinds), self.rng.randrange(len(data))
        end = at + self.rng.choice([1, 1, 5, 500])
        if kind == "end":
            super().send(data[:at])
            raise serial_files.Disconnected("the cable")
        return data[:at] + {"lose": b"", "double": data[at:end] * 2, "all": data[at:] + data,
                            "change": bytes([data[at] ^ 1 << self.rng.randrange(8)]) + data[at + 1:end],
                            "text": b"\nboot: @ 1\r\n" + data[at:end]}[kind] + data[end:]

    def send(self, data):
        super().send(self.damage(data))

    def receive(self):
        return self.damage(super().receive())


@pytest.mark.parametrize("seed", range(30))
def test_a_disturbed_connection(host, tmp_path, seed):
    """Up to 2 disturbances cost only time. With more, or when the connection ends, every file is the old or the new."""
    rng = random.Random(seed)
    fill(host, CONTENT)
    new, scan = rng.randbytes(20_000), SCAN * 100
    count = [2, 2, 1000][seed % 3]
    link = Noisy(shlex.join([host.program, "serial", str(host.flash)]), rng,
                 ["lose", "double", "all", "change", "text"] + ["end"] * (count > 2), count)
    device = serial_files.Device(link, 0.15)
    got = {}

    def job(name, function, *args):
        got[name] = function(*args)
    good = serial_files.carry_out(device, [
        ("put", lambda: job("put", device.put, b"map.bin", new)),
        ("put scan", lambda: job("put scan", device.put, b"scan-002.csv", scan)),
        ("get", lambda: job("get", device.read, b"read", "Żółta ścieżka 2.csv".encode())),
        ("delete", lambda: job("delete", device.delete, b"scan-001.csv"))])
    link.close()
    assert good or count > 2
    assert good == (len(got) == 4)
    files = host.files()
    assert files["map.bin"] in ([new] if "put" in got else [new, CONTENT["map.bin"]])
    assert files.get("scan-002.csv", None if "put scan" in got else scan) == scan
    assert got.get("get", b"r" * 5000) == b"r" * 5000
    assert files.get("scan-001.csv", SCAN * 200) == SCAN * 200 and not ("delete" in got and "scan-001.csv" in files)


def test_an_answer_lost_after_busy_costs_only_one_wait(host):
    """The device says that it is busy before it compares a file with one of the same size."""
    fill(host, {"map.bin": b"a" * 9000})
    link = serial_files.Program(shlex.join([host.program, "serial", str(host.flash)]))
    receive, lost = link.receive, []

    def lose_first_done():
        data = receive()
        if b"done" in data and not lost:
            lost.append(data)
            data = data[:data.index(b"busy") + 5] if b"busy" in data else b""
        return data
    link.receive = lose_first_done
    begun = time.monotonic()
    serial_files.Device(link, 0.5).put(b"map.bin", b"a" * 9000)
    assert lost and time.monotonic() - begun < 5
    link.close()


def test_files_that_change_while_they_are_copied(host):
    """Between two parts of a file something else replaces it, as the USB disk can."""
    fill(host, {"map.bin": b"a" * 9000})
    link = serial_files.Program(shlex.join([host.program, "serial", str(host.flash)]))
    device = serial_files.Device(link, 1)
    ask, new = device.ask, [b"b" * 9000]

    def ask_and_change(text, *expected):
        answer = ask(text, *expected)
        if new and text == b"read 3072 map.bin":
            other = serial_files.Device(link, 1)
            other.put(b"map.bin", new.pop())
        return answer
    device.ask = ask_and_change
    assert device.read(b"read", b"map.bin") == b"b" * 9000
    link.close()


SILENT = [sys.executable, "-c", "import sys; sys.stdin.read()"]


@pytest.mark.parametrize("args, message", [
    ([*through(SILENT), "list"], "error: The program does not answer.\n"),
    ([*through(SILENT), "put", TOOL, "b", "c"], "error: {tool}: The program does not answer.\n"
                                                "error: not tried any more: b, c\n"),
    ([*through(["false"]), "list"], "error: The program has ended the connection.\n"
                                    "error: The program has failed with exit code 1.\n"),
    ([*through(["no-such-program"]), "list"], "error: The program cannot be started: "),
    (["--command", "", "list"], "error: The program cannot be started: "),
    (["--port", "/dev/no-such-port", "list"], "error: There is no port /dev/no-such-port. Ports of this computer: "),
    (["--port", "/dev/null", "list"], "error: /dev/null cannot be used: ")])
def test_messages_about_the_connection(args, message):
    r = run_tool(*args)
    assert r.returncode == 1 and r.stderr.decode().startswith(message.format(tool=TOOL))


def test_messages_about_files(host, device, tmp_path):
    (tmp_path / "large.bin").write_bytes(b"x" * (8 * 1024 * 1024 + 1))
    (tmp_path / "file").write_bytes(b"x")
    (tmp_path / "a:b").write_bytes(b"x")
    for args, message in [
            (["put", tmp_path], "it is a folder"), (["put", tmp_path / "missing.csv"], "cannot be read"),
            (["put", tmp_path / "large.bin"], "larger than the whole flash"),
            (["put", tmp_path / "a:b"], "cannot have this name"),
            (["get", "a\nb", "--to", tmp_path], "cannot have this name"),
            (["get", "../file", "--to", tmp_path / "x"], "cannot have this name"),
            (["get", b"a\xff", "--to", tmp_path], "cannot have this name"),
            (["get", "map.bin", "--to", tmp_path / "file"], "cannot be used"),
            (["get", "map.bin", "--to", tmp_path], "no such file")]:
        r = subprocess.run([sys.executable, TOOL, *device, *args], capture_output=True, timeout=60)
        said = r.stderr.decode()
        assert r.returncode == 1 and said.startswith("error: ") and message in said and said.count("\n") <= 2, said
    assert host.files() == {}


def test_a_folder_without_write_permission(host, tmp_path, capsys, monkeypatch):
    """As on Windows, where `tempfile` of Python before 3.14.4 tries 2147483647 times."""
    fill(host, CONTENT)
    link = serial_files.Program(shlex.join([host.program, "serial", str(host.flash)]))
    device, tries = serial_files.Device(link, 1), []

    def refuse(*args, **options):
        tries.append(args)
        if len(tries) > 9:
            pytest.fail("it tries again and again")
        raise PermissionError(13, "Permission denied")
    with monkeypatch.context() as windows:
        windows.setattr(os, "open", refuse)
        windows.setattr(serial_files, "open", refuse, raising=False)
        windows.setattr(tempfile, "TMP_MAX", 2147483647)
        windows.setattr(os, "name", "nt")
        good = serial_files.carry_out(device, [("map.bin", lambda: serial_files.get_file(device, "map.bin", tmp_path))])
    link.close()
    assert not good and tries
    target = tmp_path / "map.bin"
    assert capsys.readouterr().err == f"error: map.bin: {target} cannot be written: Permission denied\n"
    assert [p.name for p in tmp_path.iterdir()] == ["flash.bin"]


def test_equal_names_in_one_call_are_refused(host, device, tmp_path):
    """The later file would take the place of the earlier one, on the device or on the computer."""
    fill(host, CONTENT)
    for folder, name in (("a", "plan.csv"), ("b", "PLAN.csv")):
        (tmp_path / folder).mkdir()
        (tmp_path / folder / name).write_bytes(b"new")
    for args in (["put", tmp_path / "a" / "plan.csv", tmp_path / "b" / "PLAN.csv"],
                 ["get", "map.bin", "Map.bin", "--to", tmp_path / "out"]):
        r = run_tool(*device, *args)
        assert r.returncode == 1 and r.stdout == b""
        assert r.stderr.decode().startswith(f"error: {pathlib.Path(args[1]).name}: there are two")
    assert host.files() == CONTENT and not (tmp_path / "out").exists()


def test_a_real_serial_port(host, tmp_path):
    """pyserial on a pseudo terminal, with the device at its other end."""
    fill(host, CONTENT)
    ours, theirs = os.openpty()
    with subprocess.Popen([host.program, "serial", host.flash], stdin=ours, stdout=ours) as fwhost:
        os.close(ours)
        port = ["--port", os.ttyname(theirs), "--timeout", "2"]
        (tmp_path / "map.bin").write_bytes(bytes(range(256)) * 100)
        for args in (["list"], ["put", tmp_path / "map.bin"], ["get", *CONTENT, "--to", tmp_path / "out"]):
            r = run_tool(*port, *args)
            assert r.returncode == 0, r
        os.close(theirs)
        fwhost.wait(10)
    assert (tmp_path / "out" / "map.bin").read_bytes() == bytes(range(256)) * 100 == host.files()["map.bin"]

    ours, theirs = os.openpty()  # the cable is pulled
    timer = threading.Timer(1, os.close, [ours])
    timer.start()
    r = run_tool("--port", os.ttyname(theirs), "--timeout", "20", "list")
    os.close(theirs)
    assert r.returncode == 1 and r.stderr.decode().startswith("error: The connection to /dev/pts/")


@pytest.mark.parametrize("module, message", [
    # as pyserial 3.5 reports them on Windows
    ('''raise SerialException("could not open port 'COM5': PermissionError(13, 'Access is denied.', None, 5)")''',
     "error: COM5 cannot be opened. Another program uses it, for example a serial monitor: close it.\n"),
    ('''raise SerialException("could not open port 'COM5': FileNotFoundError(2, 'The system cannot find the file "
                              "specified.', None, 2)")''',
     "error: There is no port COM5. Ports of this computer: USB Serial Device (COM7)\n"),
    ("pass", "error: COM5 does not answer. Is it the port of the device, and is the device ready? "
             "Ports of this computer: USB Serial Device (COM7)\n")])
def test_messages_of_windows(tmp_path, module, message):
    folder = tmp_path / "serial"
    (folder / "tools").mkdir(parents=True)
    (folder / "__init__.py").write_text(f"""
import time
class SerialException(IOError): pass
class SerialTimeoutException(SerialException): pass
class Serial:
    in_waiting = 0
    def __init__(self, *args, **options): {module}
    def write(self, data): raise SerialTimeoutException("Write timeout")
    def read(self, size): time.sleep(0.01); return b""
    def close(self): pass
""")
    (folder / "tools" / "__init__.py").write_text("")
    (folder / "tools" / "list_ports.py").write_text("""
class Found: device, description = "COM7", "USB Serial Device (COM7)"
def comports(): return [Found]
""")
    r = run_tool("--port", "COM5", "--timeout", "0.1", "list", env={"PYTHONPATH": str(tmp_path)})
    assert (r.returncode, r.stderr.decode()) == (1, message)


def test_without_pyserial(tmp_path):
    (tmp_path / "serial.py").write_text("")  # another package of this name
    r = run_tool("--port", "COM5", "list", env={"PYTHONPATH": str(tmp_path)})
    assert r.returncode == 1 and b"python -m pip install pyserial==3.5" in r.stderr
