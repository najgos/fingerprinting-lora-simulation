"""tests/emulator.py with a made-up image and a program in place of the emulator. GitHub Actions has the real one."""
import hashlib
import struct
import subprocess
import sys

import emulator
import pytest
from conftest import TESTS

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


BOOT = ["ESP-ROM:esp32s3-20210327", "rst:0x1 (POWERON),boot:0x4 (SPI_FLASH_BOOT)"]
ALIVE = [f"alive {t} memory 259092 display 5924 radio 6928" for t in range(0, 60, 5)]


@pytest.mark.parametrize("lines, facts", [
    ([*BOOT, *ALIVE], "30 1 0"),
    ([*BOOT, *ALIVE[:3], "Guru Meditation Error: Core  0 panic'ed (LoadProhibited).", *BOOT, *ALIVE], "10 2 1"),
    ([*BOOT, *ALIVE[:2], "E (9) task_wdt: Task watchdog got triggered. The following tasks", *ALIVE[2:]], "30 1 1"),
    ([*BOOT, *ALIVE[:6]], "25 1 0"),  # and then nothing more
    ([], "0 0 0")])
def test_what_it_says_about_an_image(tmp_path, lines, facts):
    images, builds, qemu = tmp_path / "images", tmp_path / "builds", tmp_path / "qemu"
    images.mkdir()
    (builds / "receiver").mkdir(parents=True)
    (images / "receiver.bin").write_bytes(bytes(emulator.APP) + app())
    (builds / "receiver/firmware.elf").write_bytes(elf(PLACES))
    qemu.write_text(f"#!{sys.executable}\nprint({chr(10).join(lines)!r})\n")
    qemu.chmod(0o755)
    r = subprocess.run([sys.executable, TESTS / "emulator.py", "--images", images, "--builds", builds, "--qemu", qemu],
                       capture_output=True, text=True, timeout=60)
    assert r.stdout.splitlines()[-1] == f"emulator image receiver.bin {facts}", r
    assert "adc_oneshot_hal_convert" in r.stdout.splitlines()[0]
    assert r.returncode == (0 if facts == "30 1 0" else 1)


def test_the_last_line_of_a_program():
    run = emulator.Run()
    run.add(ALIVE[-1])
    assert (run.seconds, run.memory, run.stacks) == (55, 259092, {"display": 5924, "radio": 6928})
    run.add("E (5) x: alive 99 memory 1")  # another message has got into the line
    assert run.seconds == 55
