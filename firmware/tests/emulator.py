"""Starts programs for the board in the emulator of Espressif, a QEMU that plays the ESP32-S3, and says how it went.
The exit code is 0 when all of them ran well.

    PYTHONPATH=. .venv/bin/python firmware/tests/emulator.py --images images --builds firmware/.pio/build

starts the images for address 0, as they are flashed: `images` holds NAME.bin, and `builds` NAME/firmware.elf for each.
It prints for each

    emulator image NAME.bin SECONDS STARTS FAULTS

for how long the program has run, by its own lines `alive SECONDS ...` on UART0 (see common/board/tasks.h), how often
the chip has started and how many faults it has reported. There is no radio, no display, no cable and nobody at the
buttons, so this shows only that memory, tasks and drivers begin and go on.

    PYTHONPATH=. .venv/bin/python firmware/tests/emulator.py --devices --builds firmware/.pio/build

starts the two programs of tests/chip/, which `builds` holds as transmitter-emulator and receiver-emulator: the whole
devices, with the tasks, the flash and the memory of the chip, but a played radio chip, buttons and battery. The station
sends in the company of three others. A person who reads the screen of the receiver does a scan and a walk. What they
must leave behind is in whole_devices.py. It prints for each

    emulator file DEVICE NAME OFFSET BASE64    the files in the flash at the end, in parts
    emulator sent HEX                          every frame of the station
    emulator stack DEVICE TASK FREE            the bytes of its stack that this task has never used
    emulator memory DEVICE FREE                the least free internal memory
    emulator end DEVICE STARTS FAULTS

Their clock counts the instructions of the chip instead of the time, so nothing is too late on a slow computer.

The emulator has no ADC: an image that measures a voltage would wait for it for ever. So in a copy of the image the two
functions that wait are replaced; the log says so. The image that is flashed stays as it is. Nor does the watchdog of
the tasks run out: the emulator waits for a bit that ESP-IDF does not set on this chip. A task that hangs shows itself
only by missing lines `alive`, which come from the task of the files.
"""
import argparse
import base64
import concurrent.futures
import contextlib
import hashlib
import pathlib
import re
import struct
import subprocess
import sys
import tarfile
import tempfile
import threading
import urllib.request

import whole_devices
from build_host import build
from conftest import Host, fill, partition

QEMU_URL = ("https://github.com/espressif/qemu/releases/download/esp-develop-9.2.2-20261109/"
            "qemu-xtensa-softmmu-esp_develop_9.2.2_20261109-x86_64-linux-gnu.tar.xz")
QEMU_SHA256 = "fbc3bffa9fa71192847969a627a584aabe2e86d85bed4902a096ff06c2b8a815"

DEPS = pathlib.Path(__file__).resolve().parents[1] / ".deps"
FLASH_BYTES = 8 * 1024 * 1024
APP = 0x10000         # where the program lies in the image, see partitions.csv
SECONDS = 30          # so long each program has to run
LONGEST_WAIT = 240   # seconds, for a computer that is busy
LONGEST_DAY = 480    # the same for all the work of a whole device

# The clock goes on by 4 ns with each instruction, and jumps when all tasks rest.
BY_INSTRUCTIONS = "-icount", "shift=2,sleep=off"
PART_BYTES = 3000    # of a file in one line

# Machine code of the ESP32-S3 in place of the two functions of ESP-IDF that wait for the ADC.
NO_ADC = {
    # entry a1, 32;  movi a2, 0;  retw                       the correction found is 0
    "adc_hal_self_calibration": "364100 22a000 900000",
    # entry a1, 32;  movi a2, 1200;  slli a2, a2, 1;  s32i a2, a3, 0;  movi a2, 1;  retw         the value read is 2400
    "adc_oneshot_hal_convert": "364100 22a4b0 f02211 226300 22a001 900000",
}

FAULT = re.compile(r"Guru Meditation|abort\(\) was called|assert failed|Task watchdog got triggered|stack overflow|"
                   r"Stack smashing|CORRUPT HEAP|ESP_ERROR_CHECK failed", re.I)


def fetch_qemu():
    """The path of the program, fetched once."""
    folder = DEPS / f"qemu-{QEMU_SHA256[:12]}"
    program = folder / "qemu/bin/qemu-system-xtensa"
    if not program.is_file():
        with urllib.request.urlopen(QEMU_URL, timeout=120) as answer:
            archive = answer.read()
        found = hashlib.sha256(archive).hexdigest()
        if found != QEMU_SHA256:
            sys.exit(f"the emulator has another checksum than expected: {found}")
        folder.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryFile() as file:
            file.write(archive)
            file.seek(0)
            with tarfile.open(fileobj=file, mode="r:xz") as tar:
                tar.extractall(folder, filter="data")
    return program


# --- the image -------------------------------------------------------------------------------------------------------

def addresses(elf, names):
    """{name: address} of those of these functions that the program has, from the symbol table of the ELF file."""
    section_table, = struct.unpack_from("<I", elf, 32)
    size, count = struct.unpack_from("<HH", elf, 46)
    sections = [struct.unpack_from("<10I", elf, section_table + i * size) for i in range(count)]
    found = {}
    for _, kind, _, _, start, length, link, *_ in sections:
        if kind != 2:  # SHT_SYMTAB
            continue
        texts = sections[link][4]
        for at in range(start, start + length, 16):
            text, address = struct.unpack_from("<II", elf, at)
            name = elf[texts + text:elf.index(b"\0", texts + text)].decode()
            if name in names:
                found[name] = address
    return found


def without_adc(image, elf):
    """A copy of the image that does not wait for the ADC, and the names of the functions that were replaced."""
    image = bytearray(image)
    replaced = addresses(elf, NO_ADC)
    assert image[APP] == 0xE9 and image[APP + 23] == 1, "no image of a program with a checksum"
    at, check = APP + 24, 0xEF
    done = set()
    for _ in range(image[APP + 1]):
        load, length = struct.unpack_from("<II", image, at)
        at += 8
        for name, address in replaced.items():
            code = bytes.fromhex(NO_ADC[name])
            if load <= address and address + len(code) <= load + length:
                image[at + address - load:at + address - load + len(code)] = code
                done.add(name)
        for byte in image[at:at + length]:
            check ^= byte
        at += length
    assert done == set(replaced), "a function is in the program, but not in the image"
    end = (at // 16 + 1) * 16  # the check byte is the last one of 16
    image[end - 1] = check
    image[end:end + 32] = hashlib.sha256(image[APP:end]).digest()
    return bytes(image), sorted(done)


# --- running it ------------------------------------------------------------------------------------------------------

class Run:
    """What a program has told so far, from the lines of its UART0."""

    def __init__(self):
        self.lines = []
        self.seconds = self.starts = self.faults = 0
        self.memory = None  # the least free internal memory
        self.stacks = {}    # the least free bytes of the stack of each task
        self.flash = b""    # at the end

    def add(self, line):
        self.lines.append(line)
        self.starts += line.count("ESP-ROM:")
        self.faults += len(FAULT.findall(line))
        if told := re.match(r"alive (\d+) memory (\d+)((?: \w+ \d+)*)$", line):
            self.seconds, self.memory = int(told[1]), int(told[2])
            words = told[3].split()
            self.stacks = {task: int(free) for task, free in zip(words[::2], words[1::2], strict=True)}

    def is_good(self):
        return self.seconds >= SECONDS and self.starts == 1 and self.faults == 0


def run_image(qemu, image, is_over, options=(), longest=LONGEST_WAIT):
    """Starts the chip with this flash. It ends when `is_over(run)`, when it starts again, or after `longest` s."""
    run = Run()
    with tempfile.TemporaryDirectory() as folder:
        flash = pathlib.Path(folder, "flash.bin")
        flash.write_bytes(image.ljust(FLASH_BYTES, b"\xff"))
        command = [qemu, "-nographic", "-nic", "none", "-machine", "esp32s3", "-m", "8M",
                   "-global", "driver=ssi_psram,property=is_octal,value=true",
                   "-drive", f"file={flash},if=mtd,format=raw", *options]
        with subprocess.Popen(command, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                              text=True, errors="replace") as process:
            timer = threading.Timer(longest, process.kill)
            timer.start()
            for line in process.stdout:
                run.add(line.strip())
                if is_over(run) or run.starts > 1:
                    break
            process.terminate()  # it still writes the flash then
            with contextlib.suppress(ValueError):
                process.stdout.read()
            timer.cancel()  # only now: it also ends one that does not obey
        run.flash = flash.read_bytes()
    return run


def readable(name, lines, replaced):
    """What a program has said, for the log. Each measured voltage brings the complaint of an ADC without calibration,
    only the time in it differs."""
    said = [f"{name}: replaced for the emulator, which has no ADC: {', '.join(replaced)}"] if replaced else []
    different = {}
    for line in filter(None, lines):
        different.setdefault(re.sub(r"\(\d+\)|\[ *\d+\]", "", line), line)
    return said + [f"{name}: | {line}" for line in different.values()]


def try_image(qemu, image, builds):
    content, replaced = without_adc(image.read_bytes(), (builds / image.stem / "firmware.elf").read_bytes())
    run = run_image(qemu, content, lambda run: run.seconds >= SECONDS)
    said = readable(image.name, run.lines, replaced)
    print("\n".join([*said, f"emulator image {image.name} {run.seconds} {run.starts} {run.faults}"]), flush=True)
    return run.is_good()


def try_device(qemu, fwhost, device, builds):
    """One of the whole devices, from power-up to the end of its work."""
    folder = builds / f"{device}-emulator"
    image, elf = (folder / "firmware.factory.bin").read_bytes(), (folder / "firmware.elf").read_bytes()
    image, replaced = without_adc(image, elf)
    offset, size = partition("files")
    assert len(image) <= offset, "the program reaches into the files"

    def is_over(run):  # the numbers of the last line `alive` must be of the end
        last = run.lines[-1]
        return last.startswith("gives up") or (last.startswith("alive ") and whole_devices.is_done(device, run.lines))

    with tempfile.TemporaryDirectory() as temporary:
        host = Host(fwhost, pathlib.Path(temporary, "files.bin"))
        host.ok("format", str(size))
        fill(host, whole_devices.files_of(device))
        run = run_image(qemu, image.ljust(offset, b"\xff") + host.flash.read_bytes(), is_over, BY_INSTRUCTIONS,
                        LONGEST_DAY)
        host.flash.write_bytes(run.flash[offset:offset + size])
        files = host.files()
    said = readable(device, [line for line in run.lines if not line.startswith("sent ")], replaced)
    for name, content in files.items():
        said += [f"emulator file {device} {name} {at} {base64.b64encode(content[at:at + PART_BYTES]).decode()}"
                 for at in range(0, len(content), PART_BYTES)]
    said += [f"emulator sent {frame}" for frame in whole_devices.sent_frames(run.lines)]
    said += [f"emulator stack {device} {task} {free}" for task, free in run.stacks.items()]
    said += [f"emulator memory {device} {run.memory}", f"emulator end {device} {run.starts} {run.faults}"]
    faults = whole_devices.faults_of(device, files, run)
    said += [f"{device}: WRONG: {fault}" for fault in faults]
    print("\n".join(said), flush=True)
    return not faults


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--images", type=pathlib.Path, help="the folder with NAME.bin")
    parser.add_argument("--devices", action="store_true", help="start the whole devices")
    parser.add_argument("--builds", type=pathlib.Path, required=True, help="the folder with NAME/firmware.elf")
    parser.add_argument("--qemu", type=pathlib.Path, help="the program, if it is not to be fetched")
    parser.add_argument("--fwhost", type=pathlib.Path, help="the host program, if it is not to be built")
    options = parser.parse_args()
    images = sorted(options.images.glob("*.bin")) if options.images else []
    if not images and not options.devices:
        sys.exit("there are no images")
    qemu = options.qemu or fetch_qemu()
    with concurrent.futures.ThreadPoolExecutor(2) as pool:  # a chip has two processors
        runs = [pool.submit(try_image, qemu, image, options.builds) for image in images]
        if options.devices:
            fwhost = options.fwhost or build(DEPS.parent / "build")
            runs += [pool.submit(try_device, qemu, fwhost, device, options.builds) for device in whole_devices.DEVICES]
        good = [run.result() for run in runs]
    return 0 if all(good) else 1


if __name__ == "__main__":
    sys.exit(main())
