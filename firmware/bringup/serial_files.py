"""Copies files from and to a device through its USB serial port, for when its USB disk does not work.

    python serial_files.py --port COM5 list
    python serial_files.py --port COM5 get scan-001.csv walk-001.csv --to D:\\garden
    python serial_files.py --port COM5 put D:\\garden\\plan.csv D:\\garden\\map.bin
    python serial_files.py --port COM5 delete scan-001.csv

It needs pyserial:  python -m pip install pyserial==3.5
Write out every name: Windows does not expand *.csv. The Device Manager of Windows shows the port of the device under
"Ports (COM & LPT)". Only one program at a time can use a port. While the USB disk of the device is visible, `put` and
`delete` make it go, also when they change nothing in the end; it comes back when the cable is pulled and plugged in
again.

--command "PROGRAM ARGS" talks to a program through its standard input and output instead, for the tests.

The protocol is described in firmware/common/serial_files.h.
"""
import argparse
import base64
import math
import os
import pathlib
import queue
import random
import shlex
import subprocess
import sys
import threading
import time
import zlib

TRIES = 3             # per file
PART_BYTES = 3072     # of a file in one request, the most the device takes
MOST_BYTES = 8 << 20  # the whole flash of a device
BUSY_SECONDS = 120    # how long the device may take after it has said that it is busy
END_SECONDS = 30      # the same for a program after the end of its input


class Failed(Exception):
    """One file could not be copied or deleted."""


class Disconnected(Failed):
    """There is no use in trying the next file."""


class Restart(Exception):
    """The transfer of a file must begin anew."""


# --- the connection --------------------------------------------------------------------------------------------------
# Both kinds have the same methods. `receive` waits for a short time only and gives b"" when nothing has come.

class Port:
    def __init__(self, name, timeout):
        try:
            import serial
            from serial.tools import list_ports
            self.error, self.too_slow = serial.SerialException, serial.SerialTimeoutException
        except (ImportError, AttributeError):  # there is another package with the name "serial"
            raise Disconnected("pyserial is missing. Install it with:  python -m pip install pyserial==3.5") from None
        self.name, self.list_ports = name, list_ports
        try:
            self.port = serial.Serial(name, 115200, timeout=0.1, write_timeout=timeout)
        except (serial.SerialException, OSError, ValueError) as e:
            text = str(e)
            if "could not open port" in text and ("PermissionError" in text or "Permission denied" in text):
                text = f"{name} cannot be opened. Another program uses it, for example a serial monitor: close it."
            elif "FileNotFoundError" in text or "No such file" in text:
                text = f"There is no port {name}. {self.others()}"
            else:
                text = f"{name} cannot be used: {text}"
            raise Disconnected(text) from None

    def others(self):
        found = [p.description if p.device in p.description else f"{p.device} ({p.description})"
                 for p in self.list_ports.comports()]
        return "Ports of this computer: " + (", ".join(found) or "none, is the cable plugged in?")

    def no_answer(self):
        return f"{self.name} does not answer. Is it the port of the device, and is the device ready? {self.others()}"

    def send(self, data):
        try:
            self.port.write(data)
        except self.too_slow:
            pass  # there will be no answer
        except (self.error, OSError) as e:
            raise self.ended(e) from None

    def receive(self):
        try:
            return self.port.read(self.port.in_waiting or 1)
        except (self.error, OSError) as e:
            raise self.ended(e) from None

    def ended(self, error):
        return Disconnected(f"The connection to {self.name} has ended: {error}")

    def close(self):
        try:
            self.port.close()
        except (self.error, OSError):
            pass


class Program:
    def __init__(self, command):
        try:
            # Windows takes the line as it is; shlex would remove its backslashes.
            self.process = subprocess.Popen(command if os.name == "nt" else shlex.split(command),
                                            stdin=subprocess.PIPE, stdout=subprocess.PIPE)
        except (OSError, ValueError, IndexError) as e:
            raise Disconnected(f"The program cannot be started: {e}") from None
        self.arrived = queue.Queue()
        threading.Thread(target=self.read, daemon=True).start()

    def read(self):
        while data := os.read(self.process.stdout.fileno(), 65536):
            self.arrived.put(data)
        self.arrived.put(None)

    def no_answer(self):
        return "The program does not answer."

    def send(self, data):
        try:
            self.process.stdin.write(data)
            self.process.stdin.flush()
        except OSError:
            raise Disconnected("The program has ended the connection.") from None

    def receive(self):
        try:
            data = self.arrived.get(timeout=0.1)
        except queue.Empty:
            return b""
        if data is None:
            raise Disconnected("The program has ended the connection.")
        return data

    def close(self):
        try:
            self.process.stdin.close()
        except OSError:
            pass  # it has already ended
        try:
            code = self.process.wait(END_SECONDS)
        except subprocess.TimeoutExpired:
            self.process.kill()
            raise Disconnected("The program did not end.") from None
        if code != 0:
            raise Disconnected(f"The program has failed with exit code {code}.")


# --- the protocol ----------------------------------------------------------------------------------------------------

class Device:
    def __init__(self, link, timeout):
        self.link, self.timeout = link, timeout
        self.id = random.randrange(1 << 31)  # so that a late answer to an earlier run is not taken for one to this
        self.lines, self.rest = [], b""      # that have arrived, and the beginning of the next one
        self.tries_left = 0
        self.has_answered = False

    def attempt(self, transfer):
        """Carries out the transfer of one file, with all its repetitions."""
        self.tries_left = TRIES
        while True:
            try:
                return transfer()
            except Restart as e:
                self.count_try(Failed(f"{e} ({TRIES} tries)"))

    def count_try(self, error):
        self.tries_left -= 1
        if self.tries_left == 0:
            raise error

    def ask(self, request, *expected):
        """The answer as (word, values). `expected` are the words that make sense."""
        self.id += 1
        body = b"%d %s" % (self.id, request)
        line = b"\n@%08x %s\n" % (zlib.crc32(body), body)
        busy_until = None
        self.link.send(line)
        while (answer := self.wait()) in (None, b"busy"):
            if answer is not None:
                busy_until = busy_until or time.monotonic() + BUSY_SECONDS
                continue
            # While the device is busy, asking again costs no try. It only has to be done: the answer may be lost.
            if busy_until is None or time.monotonic() > busy_until:
                self.count_try(Disconnected("The device does not answer any more." if self.has_answered else
                                            self.link.no_answer()))
            self.link.send(line)
        self.has_answered = True
        word, _, values = answer.partition(b" ")
        if word == b"restart":
            raise Restart(values.decode(errors="replace"))
        if word == b"error":
            raise Failed(values.decode(errors="replace"))
        if word not in expected:
            raise Failed("the device gives an answer this program does not know, one of them may be too old")
        return word, values

    def wait(self):
        """The next answer to the last request, or None when none comes in time."""
        end = time.monotonic() + self.timeout
        while True:
            while self.lines:
                crc, _, body = self.lines.pop(0).partition(b" ")
                number, _, answer = body.partition(b" ")
                if crc == b"@%08x" % zlib.crc32(body) and number == b"%d" % self.id:
                    return answer
            if time.monotonic() > end:
                return None
            *self.lines, self.rest = (self.rest + self.link.receive()).split(b"\n")
            self.rest = self.rest[-2 * PART_BYTES:]  # endless text without an end of line is no answer

    def read(self, word, name=b""):
        """The content of a file, or the list."""
        def transfer():
            content, first_mark = bytearray(), None
            while True:
                _, values = self.ask(b"%s %d %s" % (word, len(content), name), b"data")
                mark, _, text = values.partition(b" ")
                if mark != (first_mark or mark):
                    raise Restart("the files on the device change while they are copied")
                first_mark = mark
                part = base64.b64decode(text)
                if not part:
                    return bytes(content)
                content += part
        return self.attempt(transfer)

    def put(self, name, content):
        def transfer():
            word, _ = self.ask(b"put %d %08x %s" % (len(content), zlib.crc32(content), name), b"go", b"done")
            if word == b"done":  # it is already there
                return
            for start in range(0, len(content), PART_BYTES):
                part = base64.b64encode(content[start:start + PART_BYTES])
                self.ask(b"data %d %s" % (start, part), b"go")
            self.ask(b"end", b"done")
        self.attempt(transfer)

    def delete(self, name):
        self.attempt(lambda: self.ask(b"delete " + name, b"done"))


# --- the commands ----------------------------------------------------------------------------------------------------

def encoded(name):
    """The name for the device. It checks the name itself, but an end of line would not even arrive."""
    try:
        if pathlib.PurePath(name).name == name and all(ord(c) >= 32 for c in name):
            return name.encode()
    except UnicodeEncodeError:
        pass
    raise Failed("a file on the device cannot have this name")


def is_recording(name, content):
    name = name.lower()
    return (name.startswith(("scan-", "walk-")) and name.endswith(".csv")
            or content.startswith((b"#lorasim-scan,", b"#lorasim-walk,")))


def save(content, target):
    """Writes the file whole or not at all."""
    # Not from `tempfile`: on Windows it tries almost for ever in a folder without write permission (Python < 3.14.4).
    temporary = target.parent / f".arriving-{random.randrange(1 << 64):016x}"
    try:
        if target.exists():
            old = target.read_bytes()
            # A recording of the computer is as safe as one of the device. The same one may have grown.
            if is_recording(target.name, old) and not content.startswith(old):
                raise Failed(f"{target} is another recording, and a recording is never replaced: use another folder")
        try:
            with open(temporary, "xb") as file:
                file.write(content)
            os.replace(temporary, target)
        finally:
            temporary.unlink(missing_ok=True)
    except OSError as e:
        raise Failed(f"{target} cannot be written: {e.strerror or e}") from None


def list_files(device):
    sys.stdout.write(device.read(b"list").decode(errors="replace"))


def get_file(device, name, folder):
    wanted = encoded(name)
    try:
        folder.mkdir(parents=True, exist_ok=True)
    except OSError as e:
        raise Failed(f"the folder {folder} cannot be used: {e.strerror or e}") from None
    print(f"Fetching {name} ...", flush=True)
    content = device.read(b"read", wanted)
    save(content, folder / name)
    print(f"{folder / name}: {len(content)} bytes", flush=True)


def put_file(device, path):
    name = encoded(path.name)
    try:
        size = path.stat().st_size
        if size > MOST_BYTES:
            raise Failed("the file is larger than the whole flash of the device")
        content = path.read_bytes()
    except OSError as e:
        reason = "it is a folder" if path.is_dir() else e.strerror or e
        raise Failed(f"the file cannot be read: {reason}") from None
    print(f"Sending {path.name}, {size} bytes ...", flush=True)
    device.put(name, content)
    print(f"{path.name} is on the device", flush=True)


def delete_file(device, name):
    device.delete(encoded(name))
    print(f"{name} is deleted", flush=True)


def repeated(names):
    """The first name that stands there twice, for a device and for Windows, or None."""
    names = [name.lower() for name in names]
    return next((name for i, name in enumerate(names) if name in names[:i]), None)


def carry_out(device, jobs):
    """Whether everything worked. `jobs` are pairs of a file and what to do with it."""
    good = True
    for i, (name, job) in enumerate(jobs):
        try:
            job()
        except Failed as e:
            good = False
            complain(f"{name}: {e}" if name else e)
            if isinstance(e, Disconnected):
                left = [str(other) for other, _ in jobs[i + 1:]]
                if left:
                    complain("not tried any more: " + ", ".join(left))
                break
    return good


def complain(text):
    print(f"error: {text}", file=sys.stderr, flush=True)


def seconds(text):
    number = float(text)
    if not (math.isfinite(number) and number > 0):
        raise ValueError
    return number


def main():
    sys.stdout.reconfigure(errors="backslashreplace")  # a file or pipe of Windows may not take every letter
    parser = argparse.ArgumentParser(description="Copy files from and to a device through its USB serial port.")
    link = parser.add_mutually_exclusive_group(required=True)
    link.add_argument("--port", help="the serial port of the device, e.g. COM5")
    link.add_argument("--command", metavar='"PROGRAM ARGS"', help="talk to a program instead of a port")
    parser.add_argument("--timeout", type=seconds, default=3, metavar="S",
                        help="the longest wait for an answer, in seconds (default 3)")
    commands = parser.add_subparsers(dest="action", required=True)
    commands.add_parser("list", help="show the size and the name of every file on the device")
    get = commands.add_parser("get", help="copy files from the device")
    get.add_argument("names", nargs="+", metavar="NAME", help="every name written out, *.csv does not work")
    get.add_argument("--to", type=pathlib.Path, required=True, metavar="DIR", help="folder of the computer")
    put = commands.add_parser("put", help="copy files to the device; an existing recording is never replaced")
    put.add_argument("names", nargs="+", type=pathlib.Path, metavar="FILE",
                     help="every name written out, *.csv does not work on Windows")
    delete = commands.add_parser("delete", help="delete files on the device")
    delete.add_argument("names", nargs="+", metavar="NAME")
    args = parser.parse_args()

    if args.action in ("get", "put"):
        name = repeated(path.name for path in map(pathlib.PurePath, args.names))
        if name is not None:
            complain(f"{name}: there are two files with this name, but only one of them can stay: nothing is copied")
            return 1
    try:
        link = Port(args.port, args.timeout) if args.port is not None else Program(args.command)
    except Disconnected as e:
        complain(e)
        return 1
    device = Device(link, args.timeout)
    if args.action == "list":
        jobs = [("", lambda: list_files(device))]
    elif args.action == "get":
        jobs = [(name, lambda name=name: get_file(device, name, args.to)) for name in args.names]
    elif args.action == "put":
        jobs = [(path, lambda path=path: put_file(device, path)) for path in args.names]
    else:
        jobs = [(name, lambda name=name: delete_file(device, name)) for name in args.names]
    good = carry_out(device, jobs)
    try:
        link.close()
    except Disconnected as e:
        complain(e)
        good = False
    return 0 if good else 1


if __name__ == "__main__":
    try:
        sys.exit(main())
    except KeyboardInterrupt:
        complain("stopped")
        sys.exit(1)
