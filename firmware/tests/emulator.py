"""Starts the images for the board in the emulator of Espressif, a QEMU that plays the ESP32-S3, and says how it went.

    python firmware/tests/emulator.py --images images --builds firmware/.pio/build

`images` holds NAME.bin for address 0, as they are flashed, and `builds` holds NAME/firmware.elf for each. It prints for
each image

    emulator image NAME.bin SECONDS STARTS FAULTS

for how long the program has run, by its own lines `alive SECONDS ...` on UART0 (see common/board/tasks.h), how often
the chip has started and how many faults it has reported. The exit code is 0 when all of them ran well.

There is no radio, no display, no cable and nobody at the buttons, so this shows only that memory, tasks and drivers
begin and go on. The emulator has no ADC either: an image that measures a voltage would wait for it for ever. So in a
copy of the image the two functions that wait are replaced; the log says so. The image that is flashed stays as it is.
Nor does the watchdog of the tasks run out: the emulator waits for a bit that ESP-IDF does not set on this chip. A task
that hangs shows itself only by missing lines `alive`, which come from the task of the files.
"""
import argparse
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

QEMU_URL = ("https://github.com/espressif/qemu/releases/download/esp-develop-9.2.2-20261109/"
            "qemu-xtensa-softmmu-esp_develop_9.2.2_20261109-x86_64-linux-gnu.tar.xz")
QEMU_SHA256 = "fbc3bffa9fa71192847969a627a584aabe2e86d85bed4902a096ff06c2b8a815"

DEPS = pathlib.Path(__file__).resolve().parents[1] / ".deps"
FLASH_BYTES = 8 * 1024 * 1024
APP = 0x10000         # where the program lies in the image, see partitions.csv
SECONDS = 30          # so long each program has to run
LONGEST_WAIT = 240   # seconds, for a computer that is busy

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


def run_image(qemu, image, is_over):
    """Starts the chip with this flash. It ends when `is_over(run)`, when it starts again, or after LONGEST_WAIT."""
    run = Run()
    with tempfile.TemporaryDirectory() as folder:
        flash = pathlib.Path(folder, "flash.bin")
        flash.write_bytes(image.ljust(FLASH_BYTES, b"\xff"))
        command = [qemu, "-nographic", "-nic", "none", "-machine", "esp32s3", "-m", "8M",
                   "-global", "driver=ssi_psram,property=is_octal,value=true",
                   "-drive", f"file={flash},if=mtd,format=raw"]
        with subprocess.Popen(command, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                              text=True, errors="replace") as process:
            timer = threading.Timer(LONGEST_WAIT, process.kill)
            timer.start()
            for line in process.stdout:
                run.add(line.strip())
                if is_over(run) or run.starts > 1:
                    break
            timer.cancel()
            process.kill()
            with contextlib.suppress(ValueError):
                process.stdout.read()
    return run


def try_image(qemu, image, builds):
    content, replaced = without_adc(image.read_bytes(), (builds / image.stem / "firmware.elf").read_bytes())
    run = run_image(qemu, content, lambda run: run.seconds >= SECONDS)
    said = [f"{image.name}: replaced for the emulator, which has no ADC: {', '.join(replaced)}"] if replaced else []
    # Each measured voltage brings the complaint of an ADC without calibration, only the time in it differs.
    lines = {}
    for line in filter(None, run.lines):
        lines.setdefault(re.sub(r"\(\d+\)", "", line), line)
    said += [f"{image.name}: | {line}" for line in lines.values()]
    print("\n".join([*said, f"emulator image {image.name} {run.seconds} {run.starts} {run.faults}"]), flush=True)
    return run.is_good()


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--images", type=pathlib.Path, required=True, help="the folder with NAME.bin")
    parser.add_argument("--builds", type=pathlib.Path, required=True, help="the folder with NAME/firmware.elf")
    parser.add_argument("--qemu", type=pathlib.Path, help="the program, if it is not to be fetched")
    options = parser.parse_args()
    images = sorted(options.images.glob("*.bin"))
    if not images:
        sys.exit("there are no images")
    qemu = options.qemu or fetch_qemu()
    with concurrent.futures.ThreadPoolExecutor(2) as pool:  # a chip has two processors
        good = list(pool.map(lambda image: try_image(qemu, image, options.builds), images))
    return 0 if all(good) else 1


if __name__ == "__main__":
    sys.exit(main())
