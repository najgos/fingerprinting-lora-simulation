"""tests/emulator.py and whole_devices.py with a made-up image and a program in place of the emulator. GitHub Actions
has the real ones."""
import base64
import dataclasses
import hashlib
import re
import struct
import sys
import time

import emulator
import pytest
import whole_devices

from lorasim.device_map import parse_device_map
from lorasim.routes import make_route
from lorasim.virtual_receiver import save_scan, save_walk, simulate_scan, simulate_walk

LOADED = 0x42000020
CODE = bytes(range(256))
PLACES = {"adc_hal_self_calibration": 16, "adc_oneshot_hal_convert": 40, "main": 80}  # in CODE


def app(code=CODE):
    """A program of two pieces as the compiler leaves it: checksum in the last of 16 bytes, then the SHA-256."""
    pieces = [(0x3FC00000, b"data"), (LOADED, code)]
    image = bytes([0xE9, len(pieces)]) + bytes(21) + b"\1"
    check = 0xEF
    for load, content in pieces:
        image += struct.pack("<II", load, len(content)) + content
        for byte in content:
            check ^= byte
    image += bytes(15 - len(image) % 16) + bytes([check])
    return image + hashlib.sha256(image).digest()


def elf(names):
    texts, symbols = b"\0", bytes(16)
    for name in names:
        symbols += struct.pack("<IIIBBH", len(texts), LOADED + PLACES[name], 12, 0x12, 0, 1)
        texts += name.encode() + b"\0"
    table = 52 + len(symbols) + len(texts)
    header = bytearray(52)
    struct.pack_into("<I", header, 32, table)
    struct.pack_into("<HH", header, 46, 40, 3)
    sections = [(0,) * 10, (0, 2, 0, 0, 52, len(symbols), 2, 0, 4, 16),
                (0, 3, 0, 0, 52 + len(symbols), len(texts), 0, 0, 1, 0)]
    return bytes(header) + symbols + texts + b"".join(struct.pack("<10I", *s) for s in sections)


def test_only_the_two_functions_of_the_adc_are_replaced():
    before = b"\xe9" + bytes(emulator.APP - 1)
    expected = bytearray(CODE)
    for name, code in emulator.NO_ADC.items():
        code = bytes.fromhex(code)
        expected[PLACES[name]:PLACES[name] + len(code)] = code
    changed, names = emulator.without_adc(before + app(), elf(PLACES))
    assert changed == before + app(bytes(expected)) and names == sorted(emulator.NO_ADC)
    assert emulator.without_adc(before + app(), elf(["main"])) == (before + app(), [])


@pytest.fixture
def start(tmp_path):
    """Makes the folder with builds, in it NAME, and a program that says these lines when it is started."""
    def start(name, lines):
        folder = tmp_path / "builds" / name
        folder.mkdir(parents=True)
        image = bytes(emulator.APP) + app()
        (folder / "firmware.elf").write_bytes(elf(PLACES))
        (folder / "firmware.factory.bin").write_bytes(image)
        (tmp_path / f"{name}.bin").write_bytes(image)
        qemu = tmp_path / "qemu"
        qemu.write_text(f"#!{sys.executable}\nprint({chr(10).join(lines)!r})\n")
        qemu.chmod(0o755)
        return qemu, tmp_path / "builds"
    return start


BOOT = ["ESP-ROM:esp32s3-20210327", "rst:0x1 (POWERON),boot:0x4 (SPI_FLASH_BOOT)"]
ALIVE = [f"alive {t} memory 259092 display 5924 radio 6928" for t in range(0, 60, 5)]


@pytest.mark.parametrize("lines, facts", [
    ([*BOOT, *ALIVE], "30 1 0"),
    ([*BOOT, *ALIVE[:3], "Guru Meditation Error: Core  0 panic'ed (LoadProhibited).", *BOOT, *ALIVE], "10 2 1"),
    ([*BOOT, *ALIVE[:2], "E (9) task_wdt: Task watchdog got triggered. The following tasks", *ALIVE[2:]], "30 1 1"),
    ([*BOOT, *ALIVE[:6]], "25 1 0"),  # and then nothing more
    ([], "0 0 0")])
def test_what_it_says_about_an_image(tmp_path, start, capsys, monkeypatch, lines, facts):
    qemu, builds = start("receiver", lines)
    monkeypatch.setattr(sys, "argv", ["emulator.py", "--images", str(tmp_path), "--builds", str(builds),
                                      "--qemu", str(qemu)])
    assert emulator.main() == (0 if facts == "30 1 0" else 1)
    said = capsys.readouterr().out.splitlines()
    assert said[-1] == f"emulator image receiver.bin {facts}" and "adc_oneshot_hal_convert" in said[0]


def test_an_emulator_that_does_not_obey(start):
    """It is ended after the longest wait, also when it has said all."""
    qemu, _ = start("x", [])
    ignore = "import signal, time; signal.signal(signal.SIGTERM, signal.SIG_IGN)"
    qemu.write_text(f"#!{sys.executable}\n{ignore}\nprint('end', flush=True)\ntime.sleep(30)\n")
    begin = time.monotonic()
    run = emulator.run_image(qemu, b"", lambda run: True, longest=1)
    assert run.lines == ["end"] and time.monotonic() - begin < 10


def test_a_message_that_comes_again_and_again_stands_in_the_log_once():
    lines = [f"[{ms:6}][E][esp32-hal-adc.c:352] {what}" for ms in (368, 12_345, 1_234_567) for what in ("one", "two")]
    lines += ["E (368) adc_cali: three", "E (868) adc_cali: three", "", "alive 5", "alive 10"]
    said = emulator.readable("x.bin", lines, [])
    assert [line[-5:] for line in said] == ["] one", "] two", "three", "ive 5", "ve 10"]


def test_the_last_line_of_a_program():
    run = emulator.Run()
    run.add(ALIVE[-1])
    assert (run.seconds, run.memory, run.stacks) == (55, 259092, {"display": 5924, "radio": 6928})
    run.add("E (5) x: alive 99 memory 1")  # another message has got into the line
    assert run.seconds == 55


# --- the whole devices -----------------------------------------------------------------------------------------------

def sent(counters):
    """The frames of station 2 at 3.90 V, by docs/device-files.md. The site id is that of the plan."""
    return [f"sent ac49f00002{counter:08x}c3" for counter in counters]


CYCLES = range(1000, 1060)


@pytest.mark.parametrize("lines, wrong", [
    ([*BOOT, *ALIVE[:2], *sent(CYCLES), ALIVE[2]], None),
    ([*BOOT, *ALIVE[:2], *sent([*CYCLES][:59]), ALIVE[2]], "not come to the end"),
    ([*BOOT, *sent([*CYCLES][:59]), "sent ac49f0E (5) x: y", ALIVE[2]], "not come to the end"),
    ([*BOOT, *sent(CYCLES)[:9], "sent ac49f0E (5) x: y", *sent(range(1010, 1061)), "sent a", ALIVE[2]], None),
    ([*BOOT, *sent(range(1000, 1120, 2)), ALIVE[2]], "cycles are left out"),
    ([*BOOT, *sent([*CYCLES][::-1]), ALIVE[2]], "cycles are left out"),
    ([*BOOT, *sent(CYCLES), "abort() was called at PC 0x4037", ALIVE[2]], "1 starts, 1 faults"),
    ([*BOOT, *sent(CYCLES), ALIVE[2].replace("5924", "799")], "free stacks"),
    ([*BOOT, *sent(CYCLES), ALIVE[2].replace("259092", "29999")], "free memory")])
def test_what_it_says_about_a_station(start, fwhost, capsys, lines, wrong):
    qemu, builds = start("transmitter-emulator", lines)
    assert emulator.try_device(qemu, fwhost, "transmitter", builds) == (wrong is None)
    said = capsys.readouterr().out.splitlines()
    assert ("WRONG" in said[-1] and wrong in said[-1]) if wrong else said[-1] == "emulator end transmitter 1 0"
    if wrong is None:
        assert [line for line in said if line.startswith("emulator ")] == [
            "emulator file transmitter plan.csv 0 "
            + base64.b64encode(whole_devices.files_of("transmitter")["plan.csv"]).decode(),
            "emulator file transmitter station.txt 0 Mgo=",
            *(f"emulator {line}" for line in lines if line.startswith("sent ac") and "E" not in line),
            "emulator stack transmitter display 5924", "emulator stack transmitter radio 6928",
            "emulator memory transmitter 259092", "emulator end transmitter 1 0"]


@pytest.fixture(scope="module")
def recorded(tmp_path_factory):
    """The files of the receiver with a scan and a walk of the virtual receiver of the desktop program."""
    files, site = whole_devices.files_of("receiver"), whole_devices.SITE
    folder = tmp_path_factory.mktemp("recorded")
    slow = dataclasses.replace(site.settings, walk_speed_mps=0.5)
    route, device_map = make_route(site, whole_devices.ROUTE), parse_device_map(files["map.bin"])
    walk = simulate_walk(site, route, slow, device_map=device_map)
    save_scan(site, simulate_scan(site, site.settings), folder / "scan-001.csv")
    save_walk(site, walk, folder / "walk-001.csv")
    return files | {path.name: path.read_bytes() for path in folder.iterdir()}


def without(content, *wrong):
    return b"".join(line for line in content.splitlines(True) if not any(part in line for part in wrong))


@pytest.mark.parametrize("name, change, wrong", [
    (None, None, None),
    ("scan-001.csv", lambda scan: without(scan, b"4,4,"), "lacks nodes"),
    ("scan-001.csv", lambda scan: without(scan, b"1,1,1,1,", b"1,2,1,1,"), "frames are lost"),
    ("scan-001.csv", lambda scan: scan.replace(b"ac49f000", b"ac49f001"), "refuses"),
    ("walk-001.csv", lambda walk: without(walk, b",end,"), "has no end"),
    ("walk-001.csv", lambda walk: without(walk, b",point,5,"), "4 presses"),
    ("walk-001.csv", lambda walk: without(walk, b",live,"), "0 positions"),
    ("walk-001.csv", lambda walk: re.sub(rb"(,live,\d),[^,]*,[^,]*", rb"\1,5.0,5.0", walk), "positions are wrong"),
    ("map.bin", lambda content: content[:-1], "map.bin was changed")])
def test_what_it_says_about_recordings(recorded, name, change, wrong):
    files = recorded if name is None else recorded | {name: change(recorded[name])}
    run = emulator.Run()
    for line in [*BOOT, "person 90.0 done", ALIVE[-1]]:
        run.add(line)
    faults = whole_devices.faults_of("receiver", files, run)
    assert (not faults) if wrong is None else any(wrong in fault for fault in faults), faults
