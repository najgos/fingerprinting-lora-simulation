"""Checks the criteria of the firmware project from the outside. See "Interface" in .autopilot/DECISIONS.md.

verify.py [--stage N | --only E0.K1]   exit code 0: everything that ran has passed
"""
import argparse
import collections
import concurrent.futures
import contextlib
import dataclasses
import hashlib
import io
import json
import lzma
import math
import multiprocessing
import os
import pathlib
import queue
import random
import re
import shlex
import shutil
import struct
import subprocess
import sys
import tempfile
import threading
import time
import traceback
import zipfile
import zlib
from statistics import NormalDist, fmean, variance

ROOT = pathlib.Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))  # the desktop program
START = "03816565e0b8faed8e9f0ce00e90d37f0e21b456"  # main when this work began
REPOSITORY = "najgos/fingerprinting-lora-simulation"
WORKERS = 4
CRITERIA = []
SCAN = b"#lorasim-scan,1\n#site,32a93ba7\nnode,direction,station,seq,rssi_dbm,snr_db\n1,1,0,0,,\n1,1,0,5,,\n"


class Skip(Exception):
    pass


def criterion(name, text, slow=False):
    def add(function):
        CRITERIA.append((name, text, slow, function))
        return function
    return add


def need(condition, reason):
    if not condition:
        raise AssertionError(reason)


def run(*args, data=None, timeout=60, cwd=ROOT, env=None):
    return subprocess.run([str(a) for a in args], input=data, capture_output=True, timeout=timeout, cwd=cwd,
                          env={**os.environ, **(env or {})})


def git(*args):
    r = run("git", *args)
    need(r.returncode == 0, f"git {args[0]} failed, is the whole history here (git fetch --unshallow)? "
                            f"{r.stderr.decode()[-200:]}")
    return r.stdout.decode().strip()


# --- the host program ------------------------------------------------------------------------------------------------

_host, _building = None, threading.Lock()


def host():
    """The path of fwhost, built once per run into a temporary folder."""
    with _building:
        return _built_host()


def _built_host():
    global _host
    if _host is None:
        script = ROOT / "firmware/tests/build_host.py"
        need(script.is_file(), "firmware/tests/build_host.py does not exist")
        out = pathlib.Path(tempfile.mkdtemp(prefix="fwhost-", dir=TEMP))
        r = run(sys.executable, script, "--out", out, timeout=300)
        need(r.returncode == 0, f"build_host.py failed: {r.stdout.decode()[-300:]} {r.stderr.decode()[-600:]}")
        _host = pathlib.Path(r.stdout.decode().strip().splitlines()[-1])
        need(_host.is_file(), f"build_host.py printed no program: {_host}")
    return _host


def fw(*args, data=None, ok=True, timeout=60):
    r = run(host(), *args, data=data, timeout=timeout)
    if ok:
        said = (r.stdout[-200:] + b" " + r.stderr[-200:]).decode(errors="replace")
        need(r.returncode == 0, f"fwhost {' '.join(map(str, args))[:90]}: exit {r.returncode}, {said}")
    need(r.returncode in (0, 1, 3), f"fwhost {' '.join(map(str, args))[:90]} crashed: exit {r.returncode}")
    return r


def files(flash):
    """{name: content} of a flash, and the sizes of the list agree with the contents."""
    found = {}
    for line in fw("list", flash).stdout.decode().splitlines():
        size, name = line.split(" ", 1)
        found[name] = fw("get", flash, name).stdout
        need(len(found[name]) == int(size), f"list says {size} bytes for {name}, get gives {len(found[name])}")
    return found


def new_flash(folder, size, content):
    flash = folder / "flash.bin"
    flash.unlink(missing_ok=True)
    fw("format", flash, size)
    need(flash.stat().st_size == size, "the flash file does not have the size asked for")
    for name, data in content.items():
        fw("put", flash, name, data=data)
    need(files(flash) == content, "files read back differ from those written")
    return flash


def operations(*args, data=None):
    r = fw("--count", *args, data=data)
    found = re.search(r"^operations (\d+)$", r.stderr.decode(), re.M)
    need(found, "--count prints no 'operations N' on stderr")
    return int(found[1])


def cuts(total, most):
    """All cuts from 1 to total, or a spread of them."""
    return range(1, total + 1) if total <= most else sorted({1 + i * (total - 1) // (most - 1) for i in range(most)})


def parallel(function, items):
    with concurrent.futures.ThreadPoolExecutor(WORKERS) as pool:
        return list(pool.map(function, items))


# --- stage 0 ---------------------------------------------------------------------------------------------------------

# The only changes outside firmware/, word for word as the user approved them with contract 10.
APPROVED = {"README.md": [
    ("The firmware of the radio boards does not exist yet; a virtual receiver takes its place for practice.",
     "The firmware of the radio boards is in the folder [firmware/](firmware/README.md); nobody has tried it on real "
     "boards yet. For practice there is a virtual receiver."),
    ("**The firmware does not exist yet.** Firmware is the program that runs on the transmitters and on the receiver. "
     "Without it they cannot measure anything, so for now only the practice with a simulated receiver is possible. "
     "[docs/device-files.md](docs/device-files.md) is the instruction for writing the firmware. This text describes "
     "the devices as they will behave when they follow it.",
     "**Nobody has tried the firmware on real devices yet.** Firmware is the program that runs on the transmitters and "
     "on the receiver. It is in the folder [firmware/](firmware/README.md), with instructions for flashing it and for "
     "the first start. Without the devices you can practise with a simulated receiver. "
     "[docs/device-files.md](docs/device-files.md) describes the files and radio frames of the devices exactly."),
], "docs/device-files.md": [
    ("**The firmware does not exist yet**, neither for the stations nor for the receiver. Until then "
     "`field simulate-scan` and `field simulate-walk` write the recordings of a virtual receiver,",
     "**The firmware is in the folder [firmware/](../firmware/README.md)**, for the stations and for the receiver. "
     "Nobody has tried it on real devices yet. `field simulate-scan` and `field simulate-walk` write the recordings of "
     "a virtual receiver,"),
]}


def approved_text(name):
    """The document as it was, and as the user has approved it."""
    before = after = git("show", f"{START}:{name}")
    for old, new in APPROVED[name]:
        need(after.count(old) == 1, f"the check itself is wrong: {name} does not hold {old[:50]!r} once")
        after = after.replace(old, new)
    return before, after


@criterion("E0.K1", "no file of the desktop program, its tests, documents and workflow has changed, but approved texts")
def unchanged():
    ours = [":(exclude)firmware", ":(exclude).autopilot", ":(exclude).gitignore",
            ":(exclude).github/workflows/firmware.yml", *(f":(exclude){name}" for name in APPROVED)]
    for name in APPROVED:
        need((ROOT / name).read_text(encoding="utf-8").rstrip("\n") in [x.rstrip("\n") for x in approved_text(name)],
             f"{name} has other changes than the approved ones")
    changed = git("diff", "--name-only", START, "--", ".", *ours)
    need(not changed, f"changed: {changed.split()}")
    new = git("ls-files", "--others", "--exclude-standard", "--", ".", *ours)
    need(not new, f"new files outside firmware/: {new.split()}")
    before = git("show", f"{START}:.gitignore").splitlines()
    need((ROOT / ".gitignore").read_text().splitlines()[:len(before)] == before, ".gitignore lost or changed a line")


@criterion("E0.K2", "all tests of the desktop program pass: in GitHub Actions, and without --stage here too")
def program_tests():
    pending = None
    try:
        finished_run("tests.yml", ".", ":(exclude).autopilot")
    except Skip as e:
        pending = e
    if STAGE is not None:
        if pending:
            raise pending
        return

    def one(path):
        extra = []
        if path.name == "test_window.py" and hasattr(os, "geteuid") and os.geteuid() == 0:
            extra = ["--deselect", "tests/test_window.py::test_save_figures_checks_every_target_before_writing_any"]
        r = run(sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider", path, *extra, timeout=1500,
                env={"QT_QPA_PLATFORM": "offscreen", "OMP_NUM_THREADS": "1", "OPENBLAS_NUM_THREADS": "1"})
        return path.name, r.returncode, r.stdout.decode()[-400:]
    paths = sorted((ROOT / "tests").glob("test_*.py"), key=lambda p: -p.stat().st_size)
    need(len(paths) >= 25, "test files are missing")
    bad = [f"{name}: {text}" for name, code, text in parallel(one, paths) if code != 0]
    need(not bad, "\n".join(bad))
    if pending:
        raise Skip(f"passed here; GitHub Actions: {pending}")


@criterion("E0.K3", "files in the flash survive a power cut at any flash operation")
def power_cuts():
    rng = random.Random(3)
    old = {"map.bin": rng.randbytes(40_132), "scan-001.csv": SCAN * 300}
    rows = [f"{i},1,1,{i},-{rng.randint(20, 120)}.5,{rng.randint(-9, 9)}.25".encode() for i in range(1, 41)]
    with tempfile.TemporaryDirectory(dir=TEMP) as folder:
        folder = pathlib.Path(folder)
        flash = new_flash(folder, 256 * 1024, old)
        start = flash.read_bytes()

        def cut_append(n):
            mine = folder / f"a{n}.bin"
            mine.write_bytes(start)
            r = fw("--cut", n, "append", mine, "scan-002.csv", data=b"".join(x + b"\n" for x in rows), ok=False)
            need(r.returncode == 3, f"--cut {n} during append: exit {r.returncode} instead of 3")
            need(n > 1 or mine.read_bytes() != start, "a cut operation leaves no trace: it must be done in part")
            synced = len(re.findall(rb"^synced \d+$", r.stdout, re.M))
            now = files(mine)
            got = now.pop("scan-002.csv", b"")
            need(now == old, f"cut {n} during append damaged another file")
            whole = b"".join(x + b"\n" for x in rows)
            need(whole.startswith(got), f"cut {n}: the file holds something never written")
            left = got.count(b"\n")
            need(left >= synced, f"cut {n}: {synced} rows were synchronized, {left} are left")
            fw("append", mine, "scan-002.csv", data=b"after\n")
            need(files(mine)["scan-002.csv"] == got + b"after\n", f"cut {n}: writing cannot go on")
            mine.unlink()
            return synced

        def cut_put(n):
            mine = folder / f"p{n}.bin"
            mine.write_bytes(start)
            r = fw("--cut", n, "put", mine, "map.bin", data=new_map, ok=False)
            need(r.returncode == 3, f"--cut {n} during put: exit {r.returncode} instead of 3")
            now = files(mine)
            got = now.pop("map.bin", None)
            need(got in (old["map.bin"], new_map), f"cut {n}: map.bin is neither the old nor the new one")
            need(now == {"scan-001.csv": old["scan-001.csv"]}, f"cut {n} during put: other files {sorted(now)}")
            mine.unlink()
            return got == new_map

        new_map = rng.randbytes(60_132)
        count = folder / "count.bin"
        count.write_bytes(start)
        total = operations("append", count, "scan-002.csv", data=b"".join(x + b"\n" for x in rows))
        need(total >= len(rows), f"{total} flash operations for {len(rows)} synchronized rows")
        need(files(count)["scan-002.csv"] == b"".join(x + b"\n" for x in rows), "append without a cut lost rows")
        synced = parallel(cut_append, cuts(total, 250))
        need(synced[0] == 0 and max(synced) >= len(rows) - 2, "the cuts do not spread over the whole append")
        count.write_bytes(start)
        parallel(cut_put, cuts(operations("put", count, "map.bin", data=new_map), 120))


def on_disk(image):
    """{name: content} of the root folder of a FAT image, read by mtools."""
    r = run("mdir", "-b", "-i", image, "::/")
    need(r.returncode == 0, f"mtools cannot read the disk: {r.stderr.decode()[-200:]}")
    names = [n[3:] for n in r.stdout.decode().splitlines() if n and not n.endswith("/")]
    return {n: run("mtype", "-i", image, f"::/{n}").stdout for n in names}


def copy_to_disk(folder, image, name, data):
    source = folder / "source.tmp"
    source.write_bytes(data)
    r = run("mcopy", "-o", "-i", image, source, f"::/{name}")
    need(r.returncode == 0, f"mtools cannot write {name} to the disk: {r.stderr.decode()[-200:]}")


def imported(flash, image, how, ok=True, before=()):
    r = fw(*before, "disk-import", flash, image, how, ok=ok)
    if r.returncode == 0:
        need(r.stdout.decode().strip().splitlines()[-1:] == ["Saved"], "disk-import does not end with 'Saved'")
    return r


def small_change(folder, image):
    """A flash with a few small files and a disk with one replaced, one new and one deleted: (old, new, flash)."""
    old = {"map.bin": b"old" * 700, "plan.csv": b"plan" * 300, "scan-001.csv": SCAN, "scan-002.csv": SCAN * 2}
    flash = new_flash(folder, 256 * 1024, old)
    fw("disk-export", flash, image)
    copy_to_disk(folder, image, "map.bin", b"new" * 900)
    copy_to_disk(folder, image, "a.bin", b"a" * 3000)
    need(run("mdel", "-i", image, "::/scan-002.csv").returncode == 0, "mdel failed")
    new = {**old, "map.bin": b"new" * 900, "a.bin": b"a" * 3000}
    del new["scan-002.csv"]
    return old, new, flash.read_bytes()


def break_chain(image, name):
    """Mark the first cluster of a file as free, so that its size and its clusters no longer agree."""
    raw = bytearray(image.read_bytes())
    first = int(re.search(rb"<(\d+)", run("mshowfat", "-i", image, f"::/{name}").stdout)[1])
    word = lambda at: int.from_bytes(raw[at:at + 2], "little")  # noqa: E731
    reserved, tables, root, length = word(14), raw[16], word(17), word(22)
    sectors = word(19) or int.from_bytes(raw[32:36], "little")
    clusters = (sectors - reserved - tables * length - (root * 32 + 511) // 512) // raw[13]
    for i in range(tables):
        table = (reserved + i * length) * 512
        if clusters >= 4085:
            raw[table + 2 * first:table + 2 * first + 2] = b"\0\0"
        else:
            at = table + first + first // 2
            raw[at:at + 2] = (word(at) & (0x000F if first % 2 else 0xF000)).to_bytes(2, "little")
    image.write_bytes(raw)
    need(run("fsck.fat", "-n", image).returncode != 0, "the check could not damage the disk")


@criterion("E0.K4", "the USB disk shows the files of the flash, and changes made on it come back safely", slow=True)
def usb_disk():
    for tool in ("mcopy", "fsck.fat"):
        need(shutil.which(tool), f"{tool} is missing: run the install command")
    rng = random.Random(4)
    long_name = "refresh route of the large garden 2.csv"
    content = {"scan-001.csv": SCAN * 15_000, "scan-002.csv": SCAN, "walk-001.csv": b"", "old scan.csv": SCAN * 2,
               "map.bin": rng.randbytes(80_132), long_name: rng.randbytes(4096), "plan.csv": rng.randbytes(700_000)}
    with tempfile.TemporaryDirectory(dir=TEMP) as folder:
        folder = pathlib.Path(folder)
        size = 6 * 1024 * 1024
        flash, image = new_flash(folder, size, content), folder / "disk.img"
        fw("disk-export", flash, image)
        raw = image.read_bytes()
        need(int.from_bytes(raw[11:13], "little") == 512, "the sectors of the disk do not have 512 bytes")
        need(len(raw) <= size + 256 * 1024, "the disk is larger than the flash and 256 kB")
        check = run("fsck.fat", "-n", image)
        need(check.returncode == 0, f"fsck.fat: {check.stdout.decode()[-300:]}")
        need(on_disk(image) == content, "the disk does not show the files of the flash")
        need(operations("disk-import", flash, image, "--eject") == 0, "an unchanged disk writes to the flash")
        need(files(flash) == content, "an unchanged disk changed the flash")

        # New, replaced and deleted files, a folder, which does not count, and recordings, which are never replaced.
        plan, new_map = rng.randbytes(123_457), rng.randbytes(60_132)
        copy_to_disk(folder, image, "route garden.csv", b"#lorasim-route,1\n")
        copy_to_disk(folder, image, "map.bin", new_map)
        copy_to_disk(folder, image, "plan.csv", plan)
        for name in ("scan-001.csv", "walk-001.csv", "old scan.csv"):
            copy_to_disk(folder, image, name, b"#lorasim-scan,1,,,,\nspoiled by a spreadsheet\n")
        copy_to_disk(folder, image, "scan-000.csv", SCAN * 3)  # a recording brought back from the computer
        need(run("mdel", "-i", image, "::/scan-002.csv").returncode == 0, "mdel failed")
        need(run("mmd", "-i", image, "::/System Volume Information").returncode == 0, "mmd failed")
        copy_to_disk(folder, image, "System Volume Information/x.dat", b"x")
        changed = {**content, "route garden.csv": b"#lorasim-route,1\n", "map.bin": new_map, "plan.csv": plan,
                   "scan-000.csv": SCAN * 3}
        pulled = folder / "pulled.bin"
        shutil.copy(flash, pulled)
        before = flash.read_bytes()
        kept = set(re.findall(r"^kept (.+)$", imported(pulled, image, "--unplug").stdout.decode(), re.M))
        need(kept == {"scan-001.csv", "walk-001.csv", "old scan.csv"}, f"reported as kept: {kept}")
        need(files(pulled) == changed, "after pulling the cable: new files must come, deletions and recordings not")
        ejected = {k: v for k, v in changed.items() if k != "scan-002.csv"}
        total = operations("disk-import", flash, image, "--eject")
        need(files(flash) == ejected, "after ejecting, the flash does not hold what the disk shows")

        def cut(n):
            mine = folder / f"c{n}.bin"
            mine.write_bytes(before)
            r = imported(mine, image, "--eject", ok=False, before=("--cut", n))
            need(r.returncode == 3, f"--cut {n} during the import: exit {r.returncode} instead of 3")
            now = files(mine)
            for name in set(now) | set(content):
                allowed = {content.get(name), ejected.get(name)}
                need(now.get(name) in allowed, f"cut {n} during the import: {name} is neither old nor new")
            imported(mine, image, "--eject")
            need(files(mine) == ejected, f"cut {n}: a second import does not finish the first")
            mine.unlink()
        parallel(cut, cuts(total, 24))
        content, ejected, before = small_change(folder, image)
        flash.write_bytes(before)
        parallel(cut, cuts(operations("disk-import", flash, image, "--eject"), 400))

        # One damaged file among good changes: nothing is taken over.
        copy_to_disk(folder, image, "z.bin", rng.randbytes(9000))
        break_chain(image, "z.bin")
        for how in ("--eject", "--unplug"):
            flash.write_bytes(before)
            r = imported(flash, image, how, ok=False)
            need(r.returncode == 1 and r.stdout.startswith(b"error: "), f"a disk with a damaged file: no error ({how})")
            need(files(flash) == content, f"a disk with one damaged file was taken over in part ({how})")

        # A disk damaged as a whole changes nothing.
        flash.write_bytes(before)
        fw("disk-export", flash, image)
        copy_to_disk(folder, image, "map.bin", b"new" * 900)
        good = image.read_bytes()
        fats = slice(int.from_bytes(good[14:16], "little") * 512,
                     (int.from_bytes(good[14:16], "little") + good[16] * int.from_bytes(good[22:24], "little")) * 512)
        need(fats.stop > fats.start, "the disk is neither FAT12 nor FAT16")
        tables = bytearray(good)
        tables[fats] = bytes(fats.stop - fats.start)
        for what, bad in {"without a boot sector": bytes(512) + good[512:], "with empty tables": bytes(tables),
                          "of zeros": bytes(len(good)), "of random bytes": rng.randbytes(len(good))}.items():
            image.write_bytes(bad)
            for how in ("--eject", "--unplug"):
                r = imported(flash, image, how, ok=False)
                need(r.returncode == 1 and r.stdout.startswith(b"error: "), f"a disk {what} was not refused ({how})")
                need(files(flash) == content, f"a disk {what} changed the flash ({how})")

        # As many files as promised.
        content = {f"{i:03} a file with a long name.csv": b"%d" % i for i in range(512)}
        flash = new_flash(folder, 1024 * 1024, content)
        fw("disk-export", flash, image)
        need(on_disk(image) == content, "a disk with 512 files does not show all of them")

        # A flash filled to the last block can still be copied from.
        content = {f"walk-{i:03}.csv": rng.randbytes(1_100_000) for i in range(1, 6)}
        flash = new_flash(folder, size, content)
        for step in (100_000, 4000):
            for i in range(200):
                data = rng.randbytes(step)
                if fw("put", flash, f"walk-{step + i}.csv", data=data, ok=False).returncode:
                    break
                content[f"walk-{step + i}.csv"] = data
        need(files(flash) == content, "a file that did not fit damaged the others")
        fw("disk-export", flash, image)
        need(run("fsck.fat", "-n", image).returncode == 0, "the disk of a full flash has errors")
        need(on_disk(image) == content, "the disk of a full flash does not show all files")

        # More on the disk than fits into the flash: all or nothing.
        content = {"scan-001.csv": SCAN * 6000}
        flash = new_flash(folder, 1024 * 1024, content)
        fw("disk-export", flash, image)
        step, wanted = 60_000, dict(content)
        for i in range(40):
            data = rng.randbytes(step)
            (folder / "source.tmp").write_bytes(data)
            if run("mcopy", "-i", image, folder / "source.tmp", f"::/f{i}.bin").returncode:
                run("mdel", "-i", image, f"::/f{i}.bin")
                break
            wanted[f"f{i}.bin"] = data
        need(len(wanted) > 1, "nothing could be copied to a disk with free space")
        r = imported(flash, image, "--eject", ok=False)
        need(files(flash) == (wanted if r.returncode == 0 else content), "a full disk was taken over in part")
        need(r.returncode == 0 or r.stdout.startswith(b"error: "), "a full disk gives no message")


@criterion("E0.K5", "the disk appears, saves and goes at the right time: copying, ejecting, pulled cable, measuring")
def disk_session():
    rng = random.Random(6)
    content = {"scan-001.csv": SCAN * 5, "scan-002.csv": SCAN, "plan.csv": rng.randbytes(3000)}
    with tempfile.TemporaryDirectory(dir=TEMP) as folder:
        folder = pathlib.Path(folder)
        flash, image, broken = new_flash(folder, 512 * 1024, content), folder / "disk.img", folder / "broken.img"
        start = flash.read_bytes()
        fw("disk-export", flash, image)
        copy_to_disk(folder, image, "map.bin", b"new map")
        need(run("mdel", "-i", image, "::/scan-002.csv").returncode == 0, "mdel failed")
        broken.write_bytes(bytes(image.stat().st_size))
        added = {**content, "map.bin": b"new map"}
        ejected = {k: v for k, v in added.items() if k != "scan-002.csv"}

        def session(what, events, expected, after):
            flash.write_bytes(start)
            r = fw("disk-session", flash, data="".join(e + "\n" for e in events).encode())
            said = [line.split(" ", 1) for line in r.stdout.decode().splitlines()]
            need([word for _, word in said] == [word for _, word in expected],
                 f"{what}: {said} instead of {expected}")
            for (now, word), (due, _) in zip(said, expected, strict=True):
                need(due <= int(now) <= due + 100, f"{what}: '{word}' at {now} ms instead of {due} ms")
            need(files(flash) == after, f"{what}: the flash holds {sorted(files(flash))}")

        write = f"1000 write {image}"
        on = (0, "disk-on")
        session("power cut 4.9 s after copying", ["0 connect", write, "5900 end"], [on], content)
        session("5 s after copying", ["0 connect", write, "8000 end"], [on, (6000, "saved")], added)
        session("copying in two parts", ["0 connect", f"1000 write {broken}", f"4000 write {image}", "8900 end"],
                [on], content)
        session("ejecting",
                ["0 connect", write, "2000 eject", "3000 measure", "4000 finish", "5000 connect", "9000 end"],
                [on, (2000, "disk-off"), (2000, "saved"), (5000, "disk-on")], ejected)
        session("pulled cable", ["0 connect", write, "2000 suspend", "6000 measure", "7000 end"],
                [on, (5000, "leave-bus"), (5000, "disk-off"), (5000, "saved"), (5000, "join-bus")], added)
        session("plugged in again", ["0 connect", write, "2000 suspend", "8000 connect", f"9000 write {image}",
                                     "10000 eject", "11000 suspend", "15000 connect", "16000 end"],
                [on, (5000, "leave-bus"), (5000, "disk-off"), (5000, "saved"), (5000, "join-bus"), (8000, "disk-on"),
                 (10000, "disk-off"), (10000, "saved"), (15000, "disk-on")], ejected)
        session("short sleep", ["0 connect", "2000 suspend", "4900 resume", "9000 end"], [on], content)
        session("sleep while the disk is away", ["0 connect", "1000 eject", "2000 suspend", "9000 connect", "9500 end"],
                [on, (1000, "disk-off"), (1000, "saved"), (9000, "disk-on")], content)
        session("connecting during a measurement", ["0 measure", "100 connect", "7000 finish", "7500 end"],
                [(7000, "disk-on")], content)
        session("measuring while the disk is visible", ["0 connect", "500 measure", "900 end"],
                [on, (500, "refused")], content)
        session("a damaged disk", ["0 connect", f"1000 write {broken}", "8000 eject", "9000 end"],
                [on, (6000, "failed"), (8000, "disk-off"), (8000, "failed")], content)


NEVER = 10 ** 9
DAMAGE = """
import subprocess, sys, threading
at, way, command = int(sys.argv[1]), sys.argv[2], sys.argv[3:]
p = subprocess.Popen(command, stdin=subprocess.PIPE, stdout=subprocess.PIPE, bufsize=0)
broken = threading.Event()
def close_in():
    try:
        p.stdin.close()
    except OSError:
        pass
def pump(source, sink, mine):
    n = 0
    while True:
        b = source.read(1)
        if not b:
            break
        if n == at and way == mine:
            b = bytes([b[0] ^ 0x15])
        if n == at and way == "cut-" + mine:
            broken.set()
            close_in()
        n += 1
        if broken.is_set():
            if mine == "in":
                return
            continue
        try:
            sink.write(b)
            sink.flush()
        except (OSError, ValueError):
            break
    if mine == "in":
        close_in()
def raw(stream):
    return getattr(stream.buffer, "raw", stream.buffer)
threading.Thread(target=pump, args=(raw(sys.stdin), p.stdin, "in"), daemon=True).start()
pump(p.stdout, raw(sys.stdout), "out")
p.wait()
"""


@criterion("E0.K6", "the serial fallback copies files both ways and never takes over a damaged transfer", slow=True)
def serial_fallback():
    tool = ROOT / "firmware/bringup/serial_files.py"
    need(tool.is_file(), "firmware/bringup/serial_files.py does not exist")
    rng = random.Random(5)
    content = {"scan-001.csv": SCAN * 3000, "bytes.bin": rng.randbytes(50_003),
               "walk-001.csv": b"", "map.bin": bytes(range(256)) * 40}
    with tempfile.TemporaryDirectory(dir=TEMP) as folder:
        folder = pathlib.Path(folder)
        flash = new_flash(folder, 1024 * 1024, content)
        damage = folder / "damage.py"
        damage.write_text(DAMAGE)

        def serial(command, *args, timeout=60, wait=0.5):
            return run(sys.executable, tool, "--command", shlex.join(map(str, command)), "--timeout", wait, *args,
                       timeout=timeout)

        direct = [host(), "serial", flash]
        r = serial(direct, "list")
        listed = {}
        for line in r.stdout.decode().splitlines():
            size, name = line.split(" ", 1)
            listed[name] = int(size)
        need(r.returncode == 0 and listed == {k: len(v) for k, v in content.items()}, f"list: {r.stdout[-300:]}")
        out = folder / "out"
        out.mkdir()
        r = serial(direct, "get", *content, "--to", out)
        need(r.returncode == 0, f"get failed: {r.stdout[-200:]} {r.stderr[-300:]}")
        need({p.name: p.read_bytes() for p in out.iterdir()} == content, "get: the files differ")
        plan = folder / "plan of the garden.csv"
        plan.write_bytes(rng.randbytes(70_001))
        need(serial(direct, "put", plan).returncode == 0, "put failed")
        scan = folder / "scan-001.csv"
        scan.write_bytes(b"spoiled\n")
        need(serial(direct, "put", scan).returncode != 0, "put replaces a recording")
        need(serial(direct, "delete", "walk-001.csv").returncode == 0, "delete failed")
        content[plan.name] = plan.read_bytes()
        del content["walk-001.csv"]
        need(files(flash) == content, "after put and delete the flash is wrong")
        need(serial(direct, "get", "nothing.csv", "--to", out).returncode != 0, "get of a missing file succeeds")

        new = folder / "map.bin"
        new.write_bytes(rng.randbytes(20_000))
        start = flash.read_bytes()

        def damaged(case):
            i, (way, at) = case
            mine, target = folder / f"d{i}.bin", folder / f"out{i}"
            mine.write_bytes(start)
            target.mkdir()
            command = [sys.executable, "-u", damage, at, way, host(), "serial", mine]
            wait = 5 if at == NEVER else 0.5
            r = serial(command, "put", new, timeout=90, wait=wait)
            now = files(mine)
            got = now.pop("map.bin", None)
            if at == NEVER:
                need(r.returncode == 0 and got == new.read_bytes(), "put fails through the wrapper of the check")
            need(now == {k: v for k, v in content.items() if k != "map.bin"}, f"damage {case}: another file changed")
            need(got in (content["map.bin"], new.read_bytes()), f"damage {case}: a damaged file was taken over")
            need(r.returncode != 0 or got == new.read_bytes(), f"damage {case}: put says it worked, but it did not")
            mine.write_bytes(start)
            r = serial(command, "get", "map.bin", "--to", target, timeout=90, wait=wait)
            got = {p.name: p.read_bytes() for p in target.iterdir()}
            if at == NEVER:
                need(r.returncode == 0 and got, "get fails through the wrapper of the check")
            need(got in ({}, {"map.bin": content["map.bin"]}), f"damage {case}: get left a damaged file")
            need(r.returncode != 0 or got, f"damage {case}: get says it worked, but it did not")
        parallel(damaged, enumerate([(w, a) for w in ("in", "out", "cut-in", "cut-out")
                                   for a in (0, 3, 9, 25, 700, 6000, 15_000, NEVER)]))

        begun = time.monotonic()
        silent = [sys.executable, "-c", "import sys; sys.stdin.read()"]
        need(serial(silent, "put", new).returncode != 0, "put works without an answer")
        need(time.monotonic() - begun < 20, "the tool waits too long for a device that never answers")


def finished_run(workflow, *paths):
    """The newest finished run of a workflow on a commit whose files under ``paths`` are those of now."""
    if git("status", "--porcelain", "--", *paths):
        raise Skip("not committed yet")
    r = run("gh", "api", f"repos/{REPOSITORY}/actions/workflows/{workflow}/runs?per_page=30&branch="
            + git("branch", "--show-current"))
    need(r.returncode == 0, f"no runs of {workflow}: {r.stdout.decode()[-200:]}")
    running = None
    for one in json.loads(r.stdout)["workflow_runs"]:
        if run("git", "diff", "--quiet", one["head_sha"], "HEAD", "--", *paths).returncode == 0:
            if one["conclusion"] == "cancelled":
                continue
            if one["status"] != "completed":
                running = one["id"]
                continue
            need(one["conclusion"] == "success", f"run {one['html_url']} ended with {one['conclusion']}")
            return one["id"]
    raise Skip(f"run {running} is not finished" if running else "not pushed yet, or no run on this version")


def judge_logs(texts):
    """What is wrong with the logs of a run of firmware.yml, one text per job or step, or None."""
    if any(re.search(r"\b\d+ (failed|errors?)\b.* in [\d.]+s", text) for text in texts):
        return "tests failed"
    # The command of a step stands in the log before its output.
    if not any(re.search(r"pytest[^\n]*firmware/tests.*?\b[1-9]\d* passed\b[^\n]* in ", text, re.S) for text in texts):
        return "no test of firmware/tests has run"
    return None


@criterion("E0.K7", "GitHub Actions compiles the USB disk trial with pinned versions and leaves an image to flash")
def actions():
    path = ROOT / ".github/workflows/firmware.yml"
    need(path.is_file(), ".github/workflows/firmware.yml does not exist")
    text = path.read_text()
    need(re.search(r"^permissions:\n  contents: read\n(?! )", text, re.M), "permissions are not 'contents: read' alone")
    need(len(re.findall(r"permissions:", text)) == 1 and "secrets." not in text, "other permissions or secrets")
    ini = (ROOT / "firmware/platformio.ini").read_text()
    platforms = re.findall(r"^platform\s*=\s*(\S*)", ini, re.M)
    need(platforms and all(p.startswith("https://github.com/pioarduino/platform-espressif32/releases/download/55.03.313/")
                           for p in platforms), f"the platform is not pinned to pioarduino 55.03.313: {platforms}")
    for block in re.findall(r"^lib_deps\s*=((?:.*\n(?:[ \t]+.*\n|\s*\n)*))", ini + "\n", re.M):
        for line in block.splitlines():
            line = line.split(";")[0].strip()
            need(not line or line.startswith("${") or re.search(r"#([0-9a-f]{40}|v?\d+\.\d+\.\d+)$", line),
                 f"library without an exact version: {line}")
    downloads = len(re.findall(r"uses: actions/download-artifact@", text))
    need(downloads and len(re.findall(r"uploaded\b", re.sub(r"#.*", "", text))) == 1 + downloads,
         "the folder 'uploaded' may appear only in the downloads and in the describing step")
    number = finished_run("firmware.yml", "firmware", ".github/workflows/firmware.yml")
    r = run("gh", "api", f"repos/{REPOSITORY}/actions/runs/{number}/logs", timeout=120)
    need(r.returncode == 0, f"the log of run {number} cannot be read: {r.stderr.decode()[-200:]}")
    logs = zipfile.ZipFile(io.BytesIO(r.stdout))
    texts = [re.sub(r"\x1b\[[0-9;]*m", "", logs.read(n).decode(errors="replace")) for n in logs.namelist()]
    fault = judge_logs(texts)
    need(not fault, f"run {number}: {fault}")
    listed = json.loads(run("gh", "api", f"repos/{REPOSITORY}/actions/runs/{number}/artifacts").stdout)["artifacts"]
    images = [a for a in listed if a["name"] == "firmware-images"]
    need(images, f"no artifact firmware-images in run {number}")
    newest = max(images, key=lambda a: a["created_at"])  # a run that is repeated leaves one artifact each time
    need(not newest["expired"], "the artifact has expired: a new run is needed")
    check_image(uploaded_facts(texts, newest["digest"]), "usb-disk.bin")


DESCRIBE = r"""
set -o pipefail
for image in uploaded/*; do
  name=$(basename "$image")
  size=$(stat -c %s "$image")
  echo "image $name $size"
  for part in 0:16 32768:3072 65536:16; do
    hex=$(od -An -v -tx1 -j "${part%:*}" -N "${part#*:}" "$image" | tr -d ' \n')
    echo "bytes $name ${part%:*} $hex"
  done
done
"""


def uploaded_facts(texts, digest):
    """What the run prints about the artifact after fetching it back.

    The storage of the artifacts cannot be reached from every place. So the steps must be: upload images/, fetch the
    artifact into `uploaded`, describe the files there, with no other step between them but a download that failed and
    a pause before it is tried again. The digest of the artifact
    stands in the log of the upload and of the download, which ties both to the artifact that the user gets.
    """
    for text in texts:
        steps = re.split(r"^\S+Z ##\[group\]Run ", text, flags=re.M)
        for i in range(2, len(steps)):
            fetch, describe, first = steps[i - 1], steps[i], i - 2
            while first > 0 and (steps[first].startswith("actions/download-artifact@") or
                                 steps[first].startswith("sleep ") and
                                 re.fullmatch(r"sleep \d+", "\n".join(commands(steps[first])))):
                first -= 1
            upload = steps[first]
            if (upload.startswith("actions/upload-artifact@") and re.search(r"Z   path: images/\s*$", upload, re.M)
                    and digest.removeprefix("sha256:") in upload
                    and fetch.startswith("actions/download-artifact@") and digest.removeprefix("sha256:") in fetch
                    and re.search(r"Z   name: firmware-images\s*$", fetch, re.M)
                    and re.search(r"Z   path: uploaded\s*$", fetch, re.M)
                    and commands(describe) == DESCRIBE.strip().splitlines()):
                return describe
    raise AssertionError("the log does not show: upload of images/, download into uploaded, description of uploaded/*")


def commands(step):
    """The script of a step as the log shows it, without comments."""
    shown = step.split("##[endgroup]")[0].split("shell:")[0].splitlines()[1:]  # the first line is only the title
    lines = [re.sub(r"^\S+Z ", "", line).rstrip() for line in shown]
    title = step.splitlines()[0].strip()
    need(title.startswith("#") or title in lines, f"a step begins with something its script does not show: {title}")
    return [line for line in lines if line and not line.startswith("#")]


def check_image(log, name):
    """A merged image for address 0: boot loader, partition table, app; it ends before the files."""
    line = rf"^\S+Z {{}} {re.escape(name)} {{}}\s*$"
    sizes = set(re.findall(line.format("image", r"(\d+)"), log, re.M))
    need(len(sizes) == 1, f"the log does not state the size of {name} once: {sorted(sizes)}")
    dumps = set(re.findall(line.format("bytes", r"(\d+) ([0-9a-f]+)"), log, re.M))
    data = {int(at): bytes.fromhex(text) for at, text in dumps}
    need(len(data) == len(dumps), f"the log states the bytes of {name} twice")
    need(data.get(0, b"")[:1] == b"\xe9", f"{name} has no boot loader at address 0")
    table, parts = data.get(0x8000, b""), []
    need(len(table) == 0xC00, f"the log shows {len(table)} bytes of the partition table, not 3072")
    for at in range(0, len(table), 32):
        if table[at:at + 2] != b"\xaa\x50":
            break
        parts.append((table[at + 2], table[at + 12:at + 28].rstrip(b"\0").decode(),
                      int.from_bytes(table[at + 4:at + 8], "little"), int.from_bytes(table[at + 8:at + 12], "little")))
    apps = [p for p in parts if p[0] == 0]
    stores = [p for p in parts if p[0] == 1 and p[1] == "files"]
    need(len(apps) == 1 and len(stores) == 1, f"partitions of {name}: {parts}")
    need(data.get(apps[0][2], b"")[:1] == b"\xe9", f"{name} has no app in its partition")
    need(stores[0][3] >= 6 * 1024 * 1024, f"the partition 'files' has {stores[0][3]} bytes, not 6 MB")
    need(stores[0][2] + stores[0][3] <= 8 * 1024 * 1024, "the partitions do not fit the flash of 8 MB")
    size = int(sizes.pop())
    need(apps[0][2] + 100_000 < size <= stores[0][2], f"{name} has {size} bytes: too few, or into the files")


# --- running ---------------------------------------------------------------------------------------------------------

# --- stage 1 ---------------------------------------------------------------------------------------------------------
# The world is played here: times in whole microseconds, stations at their fixed places, presses at chosen moments.

QUARTERS = 8  # the frame of station s ends (2s - 1) / 8 of the period after the cycle begins


def make_site(name="yard", frames=5, width=60.0, height=40.0, spacing=10.0, **radio):
    """A site of the desktop program, and its plan as the program writes it."""
    if str(ROOT) not in sys.path:
        sys.path.insert(0, str(ROOT))
    from lorasim.simulation import Settings
    from lorasim.sites import Site
    site = Site(name, Settings(width_m=width, height_m=height, spacing_m=spacing, **radio), frames)
    return site, ("\n".join(site.plan_lines()) + "\n").encode()


FAST = {"sub_band": "869.4-869.65", "bw_khz": 250}  # a period of 207 ms, the shortest there is


def frame_us(site):
    from lorasim.radio import time_on_air_ms
    s = site.settings
    return float(time_on_air_ms(s.sf, s.bw_khz, s.payload_bytes)) * 1000


def frame_hex(site, station, counter, battery=185):
    raw = bytes.fromhex(site.id) + bytes([station]) + (counter % 2 ** 32).to_bytes(4, "big") + bytes([battery])
    return raw.ljust(site.settings.payload_bytes, b"\0").hex().upper()


class Air:
    """The four stations in step: cycle k begins at start + k periods and has the counter `counter` + k."""

    def __init__(self, site, rng, start=None, counter=None, loss=0.1, damaged=False):
        self.site, self.rng, self.loss, self.damaged = site, rng, loss, damaged
        self.period = site.period_ms * 1000
        self.start = rng.randrange(1000, self.period) if start is None else start
        self.counter = rng.randrange(0, 5000) if counter is None else counter
        self.heard = {}  # (cycle, station) -> (RSSI, SNR) in raw numbers

    def begin(self, k):
        return self.start + k * self.period

    def next_cycle(self, now):
        return -((self.start - now) // self.period)

    def frames(self, cycles, silent=()):
        events = []
        for k in cycles:
            for s in range(1, 5):
                if s in silent or self.rng.random() < self.loss:
                    if self.damaged and s not in silent:  # it arrives, but its checksum is wrong, and so is the rest
                        events.append((self.begin(k) + (2 * s - 1) * self.period // QUARTERS,
                                       f"damaged {frame_hex(self.site, s, self.counter + k + 1000)} 90 20"))
                    continue
                self.heard[k, s] = self.rng.randrange(60, 250), self.rng.randrange(-60, 50)
                end = self.begin(k) + (2 * s - 1) * self.period // QUARTERS
                events.append((end, "frame {} {} {}".format(frame_hex(self.site, s, self.counter + k),
                                                            *self.heard[k, s])))
        return events

    def rows(self, first):
        """What a measurement that begins with cycle `first` has to record: {(station, seq): (RSSI, SNR)}."""
        return {(s, k - first + 1): (raw[0] / -2, raw[1] / 4) for (k, s), raw in self.heard.items()
                if first <= k < first + self.site.frames_per_direction}


def scan(flash, events, *options, plan="plan.csv", before=(), ok=True, timeout=60):
    """Plays the events; the lines the receiver shows as (time, text), and the exit code."""
    text = "".join(f"{t} {what}\n" for t, what in sorted(events, key=lambda e: e[0]))
    r = fw(*before, "scan", flash, plan, *options, data=text.encode(), ok=ok, timeout=timeout)
    shown = [line.split(" ", 1) for line in r.stdout.decode().splitlines() if line and not line.startswith("error")]
    need(all(len(x) == 2 and x[0].isdigit() for x in shown), f"lines that are not 'US WORD...': {shown[:3]}")
    return [(int(t), what) for t, what in shown], r.returncode


def words(shown):
    """The texts without `fits`, and without a `next` that says the same as the line before."""
    texts = [w for _, w in shown if not w.startswith("fits")]
    return [w for i, w in enumerate(texts) if i == 0 or w != texts[i - 1]]


def scan_number(name):
    found = re.fullmatch(r"scan-(\d+)\.csv", name.lower())
    return (1, int(found[1]), "") if found else (0, 0, name.lower())


def recordings(content, site):
    """The recordings of the site in their order, as the document defines them: [(name, lines below the site id)]."""
    head = f"#lorasim-scan,1\n#site,{site.id}\n".encode()
    return [(n, content[n][len(head):].split(b"\n")) for n in sorted(content, key=scan_number)
            if content[n].startswith(head)]


def measurements(content, site):
    """Every start in the recordings with what follows: [(node, direction, complete, rows)]."""
    found = []
    for _, lines in recordings(content, site):
        running = None
        for i, line in enumerate(lines):
            cells = line.decode("latin-1").split(",")
            if len(cells) != 6 or cells[0] == "node":
                continue
            if cells[2:] == ["0", "0", "", ""]:
                running = [int(cells[0]), int(cells[1]), False, {}]
                found.append(running)
            elif running is None:
                raise AssertionError(f"a row without a start: {line}")
            elif cells[2] == "0":
                need([int(cells[0]), int(cells[1])] == running[:2], f"a wrong end: {line}")
                running[2], running = True, None
            elif i + 1 < len(lines) and lines[i + 1] and not lines[i + 1].endswith(b",0,0,,"):  # else it may be cut
                where = int(cells[2]), int(cells[3])
                need(where not in running[3], f"a frame twice: {line}")
                need(all(re.fullmatch(r"-?\d+\.\d+", c) for c in cells[4:]), f"numbers not as in the document: {line}")
                running[3][where] = float(cells[4]), float(cells[5])
    return found


def what_next(content, site, marks):
    """The next measurement after power-up, from the rules of the document; None when the scan is finished."""
    complete, last = set(), None
    for _, lines in recordings(content, site):
        running = None
        for line in lines:
            start = re.fullmatch(rb"(\d+),([1-4]),0,0,,", line)
            end = re.fullmatch(rb"(\d+),([1-4]),0,[1-9]\d*,,", line)
            if start:
                running = int(start[1]), int(start[2])
                last = running, False
            elif end and running == (int(end[1]), int(end[2])):
                complete.add(running)
                last, running = (running, True), None
    if last and not last[1] and last[0] not in marks:
        return last[0]
    return first_open(site, complete | marks)


def every(site):
    return [(n, d) for n in range(1, len(site.nodes) + 1) for d in range(1, 5)]


def first_open(site, done):
    return next((m for m in every(site) if m not in done), None)


class Person:
    """Presses the buttons, and knows from the document what the receiver has to show and to record."""

    def __init__(self, site, complete=(), marks=(), first=None):
        self.site, self.complete, self.marks = site, set(complete), set(marks)
        self.presses, self.text, self.states, self.records = [], [], [], []
        self.show(first)
        self.note()

    def note(self):
        """What is safe in the flash once these lines are shown: marks, number of starts."""
        starts = sum(w.startswith("waiting") for w in self.text)
        self.states.append((len(self.text), frozenset(self.marks), starts))

    def show(self, target=None):
        self.target = target or first_open(self.site, self.complete | self.marks)
        if self.target:
            line = "next {} {}".format(*self.target)
            self.text += [line] if self.text[-1:] != [line] else []
        else:
            self.text.append("finished")
            self.text += [f"skipped {n} {d}" for n, d in every(self.site) if (n, d) in self.marks - self.complete]

    def press(self, t, what):
        self.presses.append((t, what))

    def measure(self, t, air, until=None):
        """Begins the shown measurement; `until`: something else happens at that time. Returns when it is over."""
        self.press(t, "start")
        n, d = self.target
        self.marks.discard((n, d))
        self.text.append(f"waiting {n} {d}")
        self.note()
        k = air.next_cycle(t)
        over = air.begin(k + self.site.frames_per_direction)
        if until is None or until > air.begin(k):
            self.text.append(f"begin {n} {d}")
        if until is None or until > over:
            self.complete.add((n, d))
            self.records.append((n, d, True, k))
            self.text.append(f"done {n} {d}")
            self.show()
        else:
            self.records.append((n, d, False, k))
        self.note()
        return over

    def skip(self, t, node=False):
        self.press(t, "skip node" if node else "skip direction")
        n, d = self.target
        self.marks |= {(n, i) for i in range(1, 5)} if node else {(n, d)}
        self.show()
        self.note()

    def refused(self, t):
        """`start` while a measurement is running, or when the scan is finished."""
        self.press(t, "start")
        self.text += ["refused"] if self.text[-1:] != ["refused"] else []

    def repeat(self, t, n, d):
        self.press(t, f"repeat {n} {d}")
        self.show((n, d))
        self.note()


def same_words(shown, person, what):
    got, want = words(shown), person.text
    for i, (a, b) in enumerate(zip(got + [None], want + [None], strict=False)):
        need(a == b, f"{what}: line {i + 1} is {a!r} instead of {b!r}, after {want[max(0, i - 3):i]}")
    need(len(got) == len(want), f"{what}: {len(got)} lines instead of {len(want)}")


def same_records(found, person, air, what):
    """`found`: the measurements that this session has added."""
    need([m[:3] for m in found] == [list(r[:3]) for r in person.records],
         f"{what}: recorded {[m[:3] for m in found][-6:]} instead of {[r[:3] for r in person.records][-6:]}")
    for (n, d, complete, rows), (*_, k) in zip(found, person.records, strict=True):
        want = air.rows(k)
        need(rows == want if complete else rows.items() <= want.items(),
             f"{what}: node {n}, direction {d}: rows {sorted(rows.items())[:4]} instead of {sorted(want.items())[:4]}")


def quiet(air, k, rng):
    """A moment in cycle k that is not close to its borders."""
    return air.begin(k) + rng.randrange(air.period // 8, air.period * 7 // 8)


def field_scan(folder, site, content):
    """The desktop program reads the recordings: its Scan."""
    from lorasim.recordings import read_scan
    paths = []
    for name, _ in recordings(content, site):
        paths.append(folder / name)
        paths[-1].write_bytes(content[name])
    return read_scan(site, paths)


def grown(before, after, site):
    """The old files are whole; only the last recording has grown, or one new file has come."""
    changed = [n for n in after if after[n] != before.get(n)]
    need(set(before) <= set(after), f"files are gone: {sorted(set(before) - set(after))}")
    need(len(changed) <= 1, f"more than one file has changed: {changed}")
    for name in changed:
        new = after[name][len(before.get(name, b"")):]
        need(all(int(n) == site.frames_per_direction for n in re.findall(rb"^\d+,\d,0,([1-9]\d*),,$", new, re.M)),
             f"{name}: the row of an end does not give the number of frames")
        if name in before:
            old = [n for n, _ in recordings(before, site)]
            need(old and name == old[-1], f"{name} was changed, which is not the last recording of the site")
            need(after[name].startswith(before[name] + b"\n"), f"{name} does not go on with a line end")
        else:
            number = max([scan_number(n)[1] for n in before], default=0) + 1
            need(name == f"scan-{number:03d}.csv", f"the new recording is called {name}, not number {number}")
            head = f"#lorasim-scan,1\n#site,{site.id}\nnode,direction,station,seq,rssi_dbm,snr_db\n".encode()
            need(after[name].startswith(head), f"{name} does not begin with the three header lines")


# The stations

def play_stations(folder, plan, events, *options):
    path = folder / f"plan-{hash((plan, tuple(events), options)) & 0xffffffff:x}.csv"
    path.write_bytes(plan)
    r = fw("stations", path, *options, data="".join(f"{t} {e}\n" for t, e in events).encode())
    path.unlink()
    frames = [line.split() for line in r.stdout.decode().splitlines()]
    return [(int(t), int(s), bytes.fromhex(raw)) for t, s, raw in frames]


def judge_stations(site, frames, since, whole_since, until, stations=(1, 2, 3, 4), least=1.0, battery=185):
    """From `since` on all frames belong to one common cycle; from `whole_since` on every station sends in each one, or
    at least in the share `least` of them."""
    period, air = site.period_ms * 1000, frame_us(site)
    begins, sent = {}, {}
    for t, s, raw in frames:
        need(len(raw) == site.settings.payload_bytes, f"a frame of {len(raw)} bytes")
        counter = int.from_bytes(raw[5:9], "big")
        need(raw.hex().upper() == frame_hex(site, s, counter, battery), f"wrong bytes from station {s}: {raw.hex()}")
        if s in sent:
            need(t - sent[s][0] >= period * 0.999, f"station {s} sends again after {(t - sent[s][0]) / 1000} ms")
        if t >= since:
            begins.setdefault(counter, {})[s] = t - (2 * s - 1) * period / QUARTERS
            need(s not in sent or sent[s][0] < since or counter > sent[s][1], f"the counter of station {s} goes back")
        sent[s] = t, counter
    late = [f for f in sorted(frames) if f[0] >= since]
    for (t0, s0, _), (t1, s1, _) in zip(late, late[1:], strict=False):
        need(t1 - t0 >= air, f"the stations {s0} and {s1} send at the same time at {t1} us")
    need(begins, "no frames at all")
    for counter, own in begins.items():
        need(max(own.values()) - min(own.values()) <= 2000 + period / 10_000,
             f"cycle {counter}: the stations are not in step: {own}")
    order = sorted(begins)
    for a, b in zip(order, order[1:], strict=False):
        gap = min(begins[b].values()) - min(begins[a].values()) - (b - a) * period
        need(abs(gap) <= 3000 + (b - a) * period / 1000, f"cycle {b} begins {gap / 1000} ms beside its time")
    inside = [c for c in order if whole_since <= min(begins[c].values()) <= until - 1.5 * period]
    need(len(inside) >= 10, "too few cycles to judge")
    need(least < 1 or inside == list(range(inside[0], inside[-1] + 1)), "a cycle without any frame")
    for s in stations:
        share = sum(s in begins[c] for c in inside) / (inside[-1] - inside[0] + 1)
        need(share >= least, f"station {s} has sent in {share:.0%} of the cycles")
    need(all(set(begins[c]) <= set(stations) for c in inside), "a station sends that is switched off")
    return begins


@criterion("E1.K1", "the four stations find one common cycle, and each sends one right frame per cycle", slow=True)
def stations_in_step():
    sites = [make_site(), make_site(**FAST), make_site(payload_bytes=30, sf=12)]
    with tempfile.TemporaryDirectory(dir=TEMP) as folder:
        folder = pathlib.Path(folder)

        def play(case):
            (site, plan), kind, seed = case
            rng = random.Random(f"{site.period_ms} {kind} {seed}")
            p = site.period_ms * 1000
            clocks = "--ppm", ",".join(str(rng.randrange(-40, 41)) for _ in range(4))
            order = rng.sample(range(1, 5), 4)
            options = ("--seed", seed, *clocks, "--battery", 4195)
            what = f"period {site.period_ms}, {kind}, seed {seed}"

            def on(times):
                return sorted((int(t), f"on {s}") for t, s in zip(times, order, strict=True))
            try:
                if kind == "one after the other":
                    events = on([1000, 3.3 * p, 6.1 * p, 9.7 * p])
                    for i in range(40):  # another site, a damaged frame: nobody may follow them
                        raw = frame_hex(site, rng.randrange(1, 5), 5000 + i)
                        kind_of = rng.choice(("foreign 0BADCAFE" + raw[8:], f"damaged {raw}"))
                        events.append((rng.randrange(1000, 60 * p), kind_of))
                    frames = play_stations(folder, plan, [*sorted(events), (110 * p, "end")], *options)
                    judge_stations(site, frames, 40 * p, 75 * p, 110 * p, battery=210)
                    need(max(int.from_bytes(raw[5:9], "big") for *_, raw in frames) < 200,
                         "a foreign counter was taken")
                    first = min(t for t, *_ in frames)
                    need(p <= first <= 10 * p, f"the first frame ends {first / p:.2f} periods after switching on")
                elif kind == "at once":
                    frames = play_stations(folder, plan, [*on([1000] * 4), (640 * p, "end")], *options)
                    judge_stations(site, frames, 600 * p, 600 * p, 640 * p, battery=210)
                elif kind == "off and on":
                    one = order[0]
                    others = tuple(sorted(order[1:]))
                    events = [*on([1000, 3 * p, 6 * p, 9 * p]), (int(100.4 * p), f"off {one}"),
                              (int(400.7 * p), f"on {one}"), (int(450 * p), "end")]
                    frames = play_stations(folder, plan, events, *options)
                    before = [f for f in frames if f[0] < 100.4 * p]
                    judge_stations(site, before, 40 * p, 75 * p, 100 * p, battery=210)
                    middle = [f for f in frames if f[0] < 400.7 * p]
                    need(not [f for f in middle if f[1] == one and f[0] > 100.4 * p], "a station sends while it is off")
                    judge_stations(site, middle, 40 * p, 102 * p, 400 * p, others, 0.9, battery=210)
                    for s in others:
                        turns = [t for t, n, _ in middle if n == s and t > 135 * p]
                        need(max(b - a for a, b in zip(turns, turns[1:], strict=False)) > 1.5 * p,
                             f"station {s} never leaves out a turn while station {one} is missing")
                    judge_stations(site, frames, 40 * p, 412 * p, 450 * p, battery=210)
                    back = min(f[0] for f in frames if f[1] == one and f[0] > 400.7 * p)
                    need(back <= 406 * p, f"station {one} sends only {back / p - 400.7:.1f} periods after switching on")
                else:
                    a, b = order[:2], order[2:]
                    events = [(0, f"apart {a[0]},{a[1]}"), (1000, f"on {a[0]}"), (int(rng.uniform(1, 3) * p),
                              f"on {a[1]}"), (int(rng.uniform(40, 41) * p), f"on {b[0]}"),
                              (int(rng.uniform(42, 45) * p), f"on {b[1]}"), (100 * p, "together"), (740 * p, "end")]
                    frames = play_stations(folder, plan, events, *options)
                    last = {s: int.from_bytes(raw[5:9], "big") for t, s, raw in frames if t < 100 * p}
                    need(min(last[s] for s in a) - max(last[s] for s in b) >= 20,
                         f"the pairs know of each other before they meet: counters {last}")
                    judge_stations(site, frames, 700 * p, 700 * p, 740 * p, battery=210)
            except AssertionError as e:
                raise AssertionError(f"{what}: {e}") from None

        cases = [(site, kind, seed) for i, site in enumerate(sites) for kind, seeds in
                 (("one after the other", 6), ("at once", 25), ("off and on", 6), ("two pairs", 25))
                 for seed in range(1, (seeds if i < 2 else 4) + 1)]
        parallel(play, cases)


# Plan and station number

@criterion("E1.K2", "plan and station.txt are read as the program writes them, and refused when cut or impossible")
def plans():
    cases = [({}, "868100000 7 125000 13 10 off"), (FAST, "869525000 7 250000 13 10 off"),
             ({"sf": 12, "payload_bytes": 40, "tx_dbm": 13.9}, "868100000 12 125000 13 40 on"),
             ({"sf": 12, "bw_khz": 250, "tx_dbm": -0.5}, "868300000 12 250000 -1 10 on"),
             ({"sf": 11, "bw_khz": 250}, "868300000 11 250000 13 10 off"),
             ({"sf": 11}, "868100000 11 125000 13 10 on")]
    with tempfile.TemporaryDirectory(dir=TEMP) as folder:
        flash = new_flash(pathlib.Path(folder), 4 << 20, {})

        def lines(site, radio, *nodes):
            return [f"site {site.id}", f"name {site.name}", f"nodes {len(site.nodes)}",
                    f"frames {site.frames_per_direction}", f"period {site.period_ms}", f"radio {radio}",
                    *(f"node {n} " + site.plan_lines()[11 + n].split(",", 1)[1].replace(",", " ") for n in nodes)]

        def shown(*command):
            return fw(*command).stdout.decode().splitlines()

        for i, (options, radio) in enumerate(cases):
            site, plan = make_site(f"Yard {i}_-", frames=1000 if i == 1 else 5, **options)
            fw("put", flash, "plan.csv", data=plan)
            need(shown("plan", flash, "plan.csv", 1, 35, 9) == lines(site, radio, 1, 35, 9),
                 f"plan {i}: {shown('plan', flash, 'plan.csv', 1, 35, 9)}")
        largest, plan = make_site("largest", width=1990.0, height=1990.0, spacing=10.0)
        need(len(largest.nodes) == 40_000, "the check has no plan of 40,000 nodes")
        fw("put", flash, "big.csv", data=plan)
        need(shown("plan", flash, "big.csv", 1, 39_999, 40_000, 20_001) == lines(
            largest, "868100000 7 125000 13 10 off", 1, 39_999, 40_000, 20_001), "the plan of 40,000 nodes")
        site, good = make_site("yard", width=20.0, spacing=10.0, height=10.0, frames=2)
        rows = good.decode().splitlines()
        need(len(rows) == 18, "the small plan has another size")

        def change(number, text):
            return ("\n".join([*rows[:number], *([] if text is None else [text]), *rows[number + 1:]]) + "\n").encode()

        bad = {f"line {i + 1} missing": change(i, None) for i in range(17)}
        # Cut at the end of a node: only the number of nodes tells.
        bad |= {f"cut after byte {i}": good[:i] for i in range(len(good))
                if not (good[:i].endswith(b"\n") and good[:i].count(b"\n") > 12)}
        bad["two lines changed over"] = ("\n".join([*rows[:5], rows[6], rows[5], *rows[7:]]) + "\n").encode()
        bad |= {f"line {i + 1}: {text}": change(i, text) for i, text in (
            (0, "#lorasim-plan,2"), (0, "#lorasim-plan,10"), (0, "#lorasim-scan,1"), (0, "#lorasim-plan,1 "),
            (0, "\ufeff#lorasim-plan,1"), (0, "#lorasim-plan,1\r"), (1, "#site,32a93ba"), (1, "#site,32A93BA7"),
            (1, "#site,32a93ba7f"), (2, "#name,"), (2, "#name," + "x" * 41), (3, "#area,20.0"), (3, "#area,0.0,10.0"),
            (4, "#station,2,0.0,0.0"), (7, "#station,5,20.0,10.0"), (8, "#radio,868100000,6,125000,13.0,10"),
            (8, "#radio,868100000,13,125000,13.0,10"), (8, "#radio,868100000,7,62500,13.0,10"),
            (8, "#radio,868100000,7,125000,13.0,9"), (8, "#radio,868100000,7,125000,13.0,256"),
            (8, "#radio,868100000,7,125000,23.0,10"), (8, "#radio,868100000,7,125000,-9.5,10"),
            (8, "#radio,434100000,7,125000,13.0,10"), (8, "#radio,868100000,7,125000,13.0"), (9, "#period,0"),
            (9, "#period,160"), (9, "#period,4122.5"), (9, "#period,-4122"), (9, "#period,99999999999"),
            (10, "#frames,0"), (10, "#frames,1001"), (11, "node,x,y"), (12, "2,0.0,0.0"), (13, "3,10.0,0.0"),
            (13, "2,10.0"), (13, "2,10.0,0.0,1"), (13, "2,ten,0.0"), (13, ""))}
        fw("put", flash, "yard.csv", data=good)
        need(shown("plan", flash, "yard.csv")[2] == "nodes 6", "the small plan is not read")

        def refused(item):
            name, content = item
            mine = pathlib.Path(folder) / f"{abs(hash(name))}.bin"
            fw("format", mine, 64 * 1024)
            fw("put", mine, "plan.csv", data=content)
            r = fw("plan", mine, "plan.csv", ok=False)
            need(r.returncode == 1 and r.stdout.startswith(b"error: "), f"a wrong plan is accepted: {name}")
            r = fw("scan", mine, "plan.csv", data=b"", ok=False)
            need(r.returncode == 1, f"a scan begins with a wrong plan: {name}")
            mine.unlink()

        parallel(refused, bad.items())
        fw("put", flash, "plan.csv", data=good)
        for text in (b"3", b"3\n", b"3\r\n", b" 3 \r\n\r\n"):
            fw("put", flash, "station.txt", data=text)
            got = shown("station", flash)
            need(got == ["station 3", *lines(site, "868100000 7 125000 13 10 off")], f"station.txt {text}: {got}")
        for text in (b"", b"0", b"5\n", b"33", b"3 4\n", b"station 3\n", b"-1", b"3.0"):
            fw("put", flash, "station.txt", data=text)
            need(fw("station", flash, ok=False).returncode == 1, f"station.txt with {text} is accepted")
        fw("put", flash, "station.txt", data=b"3")
        fw("put", flash, "plan.csv", data=good[:-1])
        need(fw("station", flash, ok=False).returncode == 1, "a station starts with a cut plan")
        empty = new_flash(pathlib.Path(folder), 64 * 1024, {})
        need(fw("station", empty, ok=False).returncode == 1, "a station starts without files")


# The scan

def ready(folder, name, site_plan, size=512 * 1024, **content):
    flash = folder / f"{name}.bin"
    fw("format", flash, size)
    fw("put", flash, "plan.csv", data=site_plan[1])
    for n, data in content.items():
        fw("put", flash, n, data=data)
    return flash


def scan_files(flash):
    return {n: c for n, c in files(flash).items() if n != "plan.csv"}


@criterion("E1.K3", "a scan records exactly the frames of its cycles, and the program accepts it", slow=True)
def scan_records():
    small = make_site(width=20.0, height=10.0, spacing=10.0, frames=3)
    site = small[0]
    p = site.period_ms * 1000
    with tempfile.TemporaryDirectory(dir=TEMP) as folder:
        folder = pathlib.Path(folder)

        def plain(seed):
            """Lost frames, foreign and damaged ones, a clock that is off."""
            rng = random.Random(seed)
            flash = ready(folder, f"plain{seed}", small)
            air = Air(site, rng, loss=rng.choice((0, 0.1, 0.5)))
            person = Person(site)
            k = 5  # by then a station has been heard
            while person.target:
                person.measure(quiet(air, k, rng), air)
                k += site.frames_per_direction + 1 + rng.randrange(1, 3) + (rng.random() < 0.05) * 40
            events, last = air.frames(range(k + 1), silent=(rng.randrange(1, 12),)), k
            for _ in range(200):
                k = rng.randrange(last + 1)
                good = frame_hex(site, rng.randrange(1, 5), air.counter + k)
                t = air.begin(k) + rng.randrange(air.period)
                wrong = rng.choice(("deadbeef" + good[8:], good[:8] + "05" + good[10:], good[:8] + "00" + good[10:],
                                    good[:18], None))
                events.append((t, f"damaged {good} 90 20" if wrong is None else f"frame {wrong} 90 20"))
            shown, _ = scan(flash, [*events, *person.presses], "--ppm", rng.randrange(-40, 41))
            same_words(shown, person, f"seed {seed}")
            for t, w in shown:
                if w.startswith(("begin", "done")):
                    beside = (t - air.start + 50_000) % p - 50_000
                    need(-5_000 <= beside <= (100_000 if w[0] == "d" else 5_000),
                         f"seed {seed}: '{w}' comes {beside / 1000} ms beside the border of a cycle")
            content = scan_files(flash)
            grown({}, content, site)
            same_records(measurements(content, site), person, air, f"seed {seed}")

        def silent_first(seed):
            """Nothing is heard at first: one cycle of listening, then by its own clock, then again in step."""
            rng = random.Random(seed)
            flash = ready(folder, f"silent{seed}", small)
            press = rng.randrange(1000, 3 * p)
            shown, _ = scan(flash, [(press, "start"), (press + 9 * p, "finish")])
            begin = [t for t, w in shown if w == "begin 1 1"]
            done = [t for t, w in shown if w == "done 1 1"]
            need(len(begin) == 1 and max(press, p) <= begin[0] <= press + 2.1 * p,
                 f"without stations the measurement begins at {begin}, the button was pressed at {press}")
            need(len(done) == 1 and 0 <= done[0] - begin[0] - 3 * p <= 100_000, "it does not end after 3 periods")
            need(measurements(scan_files(flash), site) == [[1, 1, True, {}]], "a silent measurement is not recorded")
            flash = ready(folder, f"silent{seed}", small)
            air = Air(site, rng, start=begin[0] + rng.randrange(p // 10, int(1.8 * p)), loss=0)
            events = air.frames(range(12))
            shown, _ = scan(flash, [(press, "start"), *events, (air.begin(11), "finish")])
            texts = words(shown)
            need(texts == ["next 1 1", "waiting 1 1", "begin 1 1", "again 1 1", "begin 1 1", "done 1 1", "next 1 2",
                           "closed"], f"stations heard late: {texts}")
            found = measurements(scan_files(flash), site)
            need([m[2] for m in found] == [False, True], "the measurement does not begin again with a new start")
            again = [t for t, w in shown if w == "again 1 1"][0]
            first = [t for t, w in shown if w == "begin 1 1"][1]
            need(first - again <= p + 5000 and found[1][3] == air.rows(air.next_cycle(first - 5000)),
                 "it does not go on with the next cycle")

        def jump(seed):
            """The stations are switched off and on during a measurement: another counter, another moment."""
            rng = random.Random(seed)
            flash = ready(folder, f"jump{seed}", small)
            before = Air(site, rng, loss=0, counter=rng.choice((10, 90_000)))
            press = quiet(before, 2, rng)
            after = Air(site, rng, start=before.begin(4) + rng.randrange(p // 10, p), loss=0,
                        counter=rng.choice((0, 7, 1_000_000)))
            events = before.frames(range(4)) + after.frames(range(14))
            shown, _ = scan(flash, [(press, "start"), *events, (after.begin(12), "finish")])
            texts = words(shown)
            need(texts == ["next 1 1", "waiting 1 1", "begin 1 1", "again 1 1", "begin 1 1", "done 1 1", "next 1 2",
                           "closed"], f"the counter jumps: {texts}")
            found = measurements(scan_files(flash), site)
            need([m[2] for m in found] == [False, True], "after a jump the measurement does not begin again")
            first = [t for t, w in shown if w == "begin 1 1"][1]
            need(found[1][3] == after.rows(after.next_cycle(first - 5000)), "wrong rows after a jump")
            need(first <= after.begin(2) + 5000, "the measurement does not begin again with the next cycle")

        parallel(lambda job: job[0](job[1]), [*((plain, i) for i in range(12)), *((silent_first, i) for i in range(8)),
                                              *((jump, i) for i in range(12))])

        # A whole scan with the real station code, read by the desktop program itself.
        whole = make_site(frames=2)
        site = whole[0]
        p = site.period_ms * 1000
        cycles = 140 * 4 + 30
        sent = play_stations(folder, whole[1], [(1000 + s * 100_000, f"on {s}") for s in range(1, 5)]
                             + [((cycles + 320) * p, "end")], "--seed", 5, "--ppm", "10,-20,30,-5")
        events = [(t - 310 * p, f"frame {raw.hex()} {80 + 10 * s} 30") for t, s, raw in sent if t > 310 * p]
        flash = ready(folder, "whole", whole)
        presses = [(int((3.1 + 4 * i) * p), "start") for i in range(140)]
        shown, _ = scan(flash, [*events, *presses, ((cycles - 1) * p, "finish")], "--ppm", 25)
        need(words(shown)[-2:] == ["finished", "closed"], f"the scan does not finish: {words(shown)[-3:]}")
        for name, data in scan_files(flash).items():
            (folder / name).write_bytes(data)
        r = run(sys.executable, "-m", "lorasim", "field", "new", folder / "s.json", "--name", "yard", "--width", 60,
                "--height", 40, "--spacing", 10, "--frames-per-direction", 2)
        need(r.returncode == 0, "the check cannot describe its site")
        r = run(sys.executable, "-m", "lorasim", "field", "scan", folder / "s.json", folder / "scan-001.csv", "--json")
        need(r.returncode == 0, f"the program refuses the scan: {r.stderr.decode()[-300:]}")
        result = field_scan(folder, site, scan_files(flash))
        need(not result.warnings, f"the program complains: {result.warnings[:3]}")
        need(result.frames_received == [280] * 4 and result.nodes_missing == [] == result.nodes_partial,
             f"frames received: {result.frames_received} of 280")


def random_session(site, rng, content, marks):
    """What a person does in one session: (events, Person, Air). `marks` as the receiver has them now."""
    air = Air(site, rng, counter=rng.choice((None, None, 2 ** 32 - 9)))
    old = {(m[0], m[1]) for m in measurements(content, site) if m[2]}
    person = Person(site, old, marks, what_next(content, site, marks))
    k = 2
    for _ in range(rng.randrange(2, 12)):
        t = quiet(air, k, rng)
        action = rng.choice(("measure", "measure", "measure", "skip", "node", "repeat", "break"))
        if person.target is None and action != "repeat":
            person.refused(t)
        elif action == "repeat":
            person.repeat(t, rng.randrange(1, len(site.nodes) + 1), rng.randrange(1, 5))
        elif action == "measure":
            person.measure(t, air)
            k += site.frames_per_direction + 1
        elif action in ("skip", "node"):
            person.skip(t, action == "node")
        elif action == "break":
            stop = k + rng.randrange(1, site.frames_per_direction + 1)
            later = quiet(air, stop, rng)
            person.measure(t, air, later)
            if rng.random() < 0.3:
                person.refused(later - 1000)
            if rng.random() < 0.5:
                person.skip(later, rng.random() < 0.3)
            else:
                person.repeat(later, rng.randrange(1, len(site.nodes) + 1), rng.randrange(1, 5))
            k = stop
        k += 1
    if person.target and rng.random() < 0.4:  # the power goes, or the person leaves, in the middle
        t = quiet(air, k, rng)
        k += rng.randrange(1, site.frames_per_direction + 1)
        last = quiet(air, k, rng)
        person.measure(t, air, last)
    else:
        last = quiet(air, k, rng)
    end = rng.choice(("off", "finish"))
    if end == "finish":
        person.text.append("closed")
    return [*air.frames(range(k + 2)), *person.presses, (last, end)], person, air


def odd_recordings(site, rng):
    """Files as they may lie on a receiver: several of the site, cut ones, foreign ones, one with its head cut."""
    content = {}
    names = [f"scan-{i:03d}.csv" for i in sorted(rng.sample(range(1, 1100), 4))] + ["Old scan.csv"]
    todo = every(site)
    for name in rng.sample(names, rng.randrange(1, 5)):
        head = f"#lorasim-scan,1\n#site,{site.id}\nnode,direction,station,seq,rssi_dbm,snr_db\n"
        kind = rng.choice(("ours", "ours", "ours", "foreign", "headless"))
        if kind == "foreign":
            head = head.replace(site.id, "0badcafe")
        rows = []
        start = rng.randrange(len(todo))
        measured = rng.sample(todo, 3) + todo[start:start + rng.randrange(1, 20)] if rng.random() < 0.8 else []
        f = rng.choice((site.frames_per_direction, 1, 12))  # a plan with another number of frames has the same id
        for n, d in measured:
            rows += [f"{n},{d},0,0,,", *(f"{n},{d},{s},{i},-60.5,9.25" for i in range(1, f + 1) for s in (1, 3, 4))]
            rows += [f"{n},{d},0,{f},,"] if rng.random() < 0.85 else ["", ]
        text = head + "".join(row + "\n" for row in rows)
        if kind == "headless":
            text = head[:rng.randrange(1, 30)]
        elif rows and rng.random() < 0.6:
            text = text[:-rng.randrange(1, 60)]
        content[name] = text.encode()
    return content


@criterion("E1.K4", "the receiver always shows the right next measurement: repeats, skips, several files, power-ups",
           slow=True)
def scan_order():
    small = make_site(width=30.0, height=10.0, spacing=10.0, frames=3)
    site = small[0]
    with tempfile.TemporaryDirectory(dir=TEMP) as folder:
        folder = pathlib.Path(folder)

        def life(seed):
            """One receiver over several sessions, sometimes with recordings from elsewhere."""
            rng = random.Random(seed)
            flash = ready(folder, f"life{seed}", small)
            if seed % 3 == 0:
                for name, data in odd_recordings(site, rng).items():
                    fw("put", flash, name, data=data)
            marks = set()
            for session in range(rng.randrange(3, 7)):
                before = scan_files(flash)
                what = f"seed {seed}, session {session + 1}"
                if not recordings(before, site):
                    marks = set()
                events, person, air = random_session(site, rng, before, marks)
                shown, code = scan(flash, events, "--ppm", rng.randrange(-30, 31), ok=False)
                need(code == (3 if events[-1][1] == "off" else 0), f"{what}: exit code {code}")
                same_words(shown, person, what)
                left = len(set(every(site)) - {(m[0], m[1]) for m in measurements(before, site) if m[2]} - marks)
                need(shown[0][1] == f"fits {left} of {left}", f"{what}: the first line is {shown[0][1]!r}, not {left}")
                after = scan_files(flash)
                grown(before, after, site)
                count = len(measurements(before, site))
                same_records(measurements(after, site)[count:], person, air, what)
                marks = set(person.marks)

        parallel(life, range(1, 61))

        # A new scan of the same site: the user has moved the recordings away, the marks no longer count.
        flash = ready(folder, "anew", small)
        air = Air(site, random.Random(1), loss=0)
        person = Person(site)
        person.skip(quiet(air, 1, air.rng), node=True)
        person.measure(quiet(air, 2, air.rng), air)
        scan(flash, [*air.frames(range(9)), *person.presses, (air.begin(8), "finish")])
        need(scan(flash, [(1000, "finish")])[0][1][1] == "next 2 2", "the skipped node comes again")
        image = folder / "anew.img"
        fw("disk-export", flash, image)
        need(run("mdel", "-i", image, "::/scan-001.csv").returncode == 0, "mdel failed")
        imported(flash, image, "--eject")
        shown, _ = scan(flash, [(1000, "finish")])
        need([w for _, w in shown] == ["fits 32 of 32", "next 1 1", "closed"], f"a new scan: {shown}")
        need(not [n for n in files(flash) if n.startswith(".")], "internal files are listed")


@criterion("E1.K5", "a power cut costs at most the running measurement, and the finished scan is complete")
def scan_power_cuts():
    small = make_site(width=20.0, height=10.0, spacing=10.0, frames=2)
    site = small[0]
    p = site.period_ms * 1000
    with tempfile.TemporaryDirectory(dir=TEMP) as folder:
        folder = pathlib.Path(folder)
        rng = random.Random(5)
        flash = ready(folder, "start", small)
        air = Air(site, rng, loss=0.1)
        person = Person(site)
        k = 2
        for action in ("measure", "skip", "measure", "node", "measure", "repeat 1 2", "measure", "measure",
                       "repeat 1 1", "measure", "break", "measure", "skip", "measure"):
            t = air.begin(k) + rng.randrange(p // 8, p // 3)  # early in the cycle: slow flash operations follow
            if action == "measure":
                person.measure(t, air)
                k += 4
            elif action == "break":
                later = air.begin(k + 2) + p // 2
                person.measure(t, air, later)
                person.repeat(later, 3, 1)
                k += 3
            elif action.startswith("repeat"):
                person.repeat(t, *map(int, action.split()[1:]))
            else:
                person.skip(t, action == "node")
            k += 1
        events = [*air.frames(range(k + 2)), *person.presses, (air.begin(k + 1), "finish")]
        person.text.append("closed")
        blank = flash.read_bytes()
        slow = "--erase", 45, "--program", 2

        def judge(mine, shown, what):
            """The files and the next measurement after a cut fit what the person has seen."""
            got, want = words(shown), person.text
            need(got == want[:len(got)], f"{what}: shown {got[-3:]}, expected {want[max(0, len(got) - 3):len(got)]}")
            content = scan_files(mine)
            found = measurements(content, site)
            done = [w for w in got if w.startswith("done")]
            complete = [m for m in found if m[2]]
            need(len(complete) >= len(done), f"{what}: {len(done)} measurements were done, {len(complete)} are left")
            starts = len([w for w in got if w.startswith("begin")])
            need(len(found) >= starts, f"{what}: {starts} measurements had begun, {len(found)} starts are left")
            for (n, d, whole, rows), (n1, d1, _, cycle) in zip(found, person.records, strict=False):
                need((n, d) == (n1, d1), f"{what}: node {n}, direction {d} recorded instead of {n1}, {d1}")
                wanted = air.rows(cycle)
                need(rows == wanted if whole else rows.items() <= wanted.items(), f"{what}: rows of {n}, {d}")
            # What was shown is safe in the flash; the event after it may be safe already. `waiting` comes before the
            # mark of a skipped measurement is removed, but once the start is in the flash the mark is gone.
            at = max(i for i, state in enumerate(person.states) if state[0] <= len(got) or i == 0)
            first = at - 1 if at and got[-1].startswith("waiting") else at
            near = person.states[first:at + 2]
            possible = {marks for _, marks, starts in near if starts >= len(found)}
            need(possible, f"{what}: {len(found)} starts in the flash after {got[-3:]}")
            if not recordings(content, site):
                possible = {frozenset()}
            nexts = {what_next(content, site, set(m)) for m in possible}
            line = words(scan(mine, [(1000, "finish")])[0])[0]
            need(line in {"next {} {}".format(*n) if n else "finished" for n in nexts},
                 f"{what}: after power-up '{line}', expected one of {nexts}")

        def finish(mine, what):
            """The person measures on until nothing is left."""
            rest = Air(site, random.Random(what), loss=0)
            events = rest.frames(range(130)) + [(rest.begin(2 + 4 * i) + p // 2, "start") for i in range(30)]
            shown, _ = scan(mine, [*events, (rest.begin(128), "finish")])
            texts = words(shown)
            need("finished" in texts, f"{what}: the scan does not come to its end")
            skipped = {tuple(map(int, w.split()[1:])) for w in texts if w.startswith("skipped")}
            result = field_scan(mine.with_suffix(""), site, scan_files(mine))
            need(set(result.measurements) | skipped == set(every(site)) and not set(result.measurements) & skipped,
                 f"{what}: the program finds {len(result.measurements)} measurements beside {len(skipped)} skipped")

        def cut(n):
            mine = folder / f"cut{n}.bin"
            mine.write_bytes(blank)
            shown, code = scan(mine, events, *slow, before=("--cut", n), ok=False)
            need(code == 3, f"--cut {n}: exit code {code}")
            judge(mine, shown, f"cut {n}")
            if n % 6 == 0:
                mine.with_suffix("").mkdir()
                finish(mine, f"cut {n}")
            mine.unlink()

        def switch_off(i):
            t = random.Random(i).randrange(1000, air.begin(k))
            mine = folder / f"off{i}.bin"
            mine.write_bytes(blank)
            shown, code = scan(mine, [*(e for e in events if e[0] < t), (t, "off")], *slow, ok=False)
            need(code == 3, f"'off' at {t}: exit code {code}")
            judge(mine, shown, f"off at {t}")
            mine.unlink()

        whole = folder / "whole.bin"
        whole.write_bytes(blank)
        r = fw("--count", "scan", whole, "plan.csv", *slow, data="".join(
            f"{t} {e}\n" for t, e in sorted(events, key=lambda e: e[0])).encode())
        total = int(re.search(r"^operations (\d+)$", r.stderr.decode(), re.M)[1])
        shown = [(int(x.split(" ", 1)[0]), x.split(" ", 1)[1]) for x in r.stdout.decode().splitlines()]
        same_words(shown, person, "without a cut")
        need(total >= 30, f"only {total} flash operations in a whole session")
        parallel(cut, cuts(total, 160))
        parallel(switch_off, range(60))

        # Marks of an older scan, whose recordings the user has moved away: they must be gone before the new recording
        # exists, wherever the power fails.
        old = ready(folder, "marks", small)
        person = Person(site)
        person.skip(air.begin(1) + p // 2, node=True)
        person.measure(air.begin(2) + p // 2, air)
        scan(old, [*air.frames(range(9)), *person.presses, (air.begin(8), "finish")])
        image = folder / "marks.img"
        fw("disk-export", old, image)
        need(run("mdel", "-i", image, "::/scan-001.csv").returncode == 0, "mdel failed")
        imported(old, image, "--eject")
        blank = old.read_bytes()
        events = [*air.frames(range(9)), (air.begin(2) + p // 4, "start"), (air.begin(7), "finish")]

        def anew(case):
            how, value, slow = case
            mine = folder / f"anew{how}{value}-{slow}.bin"
            mine.write_bytes(blank)
            options = "--erase", 45, "--program", slow
            if how == "cut":
                _, code = scan(mine, events, *options, before=("--cut", value), ok=False)
            else:
                _, code = scan(mine, [*(e for e in events if e[0] < value), (value, "off")], *options, ok=False)
            need(code == 3, f"{how} {value} at the start of a new scan: exit code {code}")
            shown, _ = scan(mine, [(1000, "finish")])
            complete = any(m[2] for m in measurements(scan_files(mine), site))
            wanted = ["fits 23 of 23", "next 1 2"] if complete else ["fits 24 of 24", "next 1 1"]
            need([w for _, w in shown][:2] == wanted,
                 f"{how} {value} at the start of a new scan: old marks count, it shows {shown}")
            mine.unlink()

        whole.write_bytes(blank)
        whole_events = "".join(f"{t} {e}\n" for t, e in sorted(events, key=lambda e: e[0])).encode()
        r = fw("--count", "scan", whole, "plan.csv", "--erase", 45, "--program", 1, data=whole_events)
        total = int(re.search(r"^operations (\d+)$", r.stderr.decode(), re.M)[1])
        shown, _ = scan(whole, [(1000, "finish")])
        need(shown[1][1] == "next 1 2", f"a new scan after an older one: {shown}")
        press = air.begin(2) + p // 4
        times = [*range(1000, 1_200_000, 40_000), *range(press + 1000, press + 1_200_000, 40_000)]
        parallel(anew, [*(("cut", n, 1) for n in range(1, total + 1)), *(("off", t, 60) for t in times)])


@criterion("E1.K6", "the receiver tells what still fits, and a full flash loses nothing", slow=True)
def scan_full():
    site_plan = make_site()
    site = site_plan[0]
    p = site.period_ms * 1000
    with tempfile.TemporaryDirectory(dir=TEMP) as folder:
        folder = pathlib.Path(folder)

        def fill(free):
            flash = ready(folder, f"full{free}", site_plan, 256 * 1024)
            fw("put", flash, "filler.bin", data=random.Random(free).randbytes(256 * 1024 - free * 1024))
            air = Air(site, random.Random(free), loss=0)
            events = air.frames(range(7 * 142)) + [(air.begin(2 + 7 * i) + p // 2, "start") for i in range(140)]
            shown, _ = scan(flash, [*events, (air.begin(7 * 142), "finish")])
            fits = re.fullmatch(r"fits (\d+) of 140", shown[0][1])
            need(fits, f"{free} kB free: the first line is {shown[0][1]!r}")
            texts = words(shown)
            done = len([w for w in texts if w.startswith("done")])
            need("full" in texts, f"{free} kB free: the flash never gets full, {done} measurements")
            need(not [w for w in texts[texts.index("full"):] if w.startswith(("begin", "waiting", "done"))],
                 f"{free} kB free: a measurement begins although the flash is full")
            need(0.6 * done - 3 <= int(fits[1]) <= done, f"{free} kB free: {fits[1]} fit, {done} were measured")
            content = scan_files(flash)
            found = measurements(content, site)
            need(len(found) == done and all(m[2] and len(m[3]) == 20 for m in found),
                 f"{free} kB free: {done} measurements done, recorded {len(found)}, not all whole")
            fw("plan", flash, "plan.csv")
            image = folder / f"full{free}.img"
            fw("disk-export", flash, image)
            need(on_disk(image).keys() == files(flash).keys(), f"{free} kB free: the USB disk does not show the files")
            need(run("mdel", "-i", image, "::/filler.bin").returncode == 0, "mdel failed")
            imported(flash, image, "--eject")
            need(scan_files(flash) == {n: c for n, c in content.items() if n != "filler.bin"},
                 "the recording was damaged")
            shown, _ = scan(flash, [(1000, "finish")])
            need([w for _, w in shown][:2] == [f"fits {140 - done} of {140 - done}",
                                               "next {} {}".format(*every(site)[done])],
                 f"{free} kB free: after deleting it shows {shown}")
            return done

        done = parallel(fill, (46, 50, 55, 61, 66, 72))
        need(done == sorted(done) and done[-1] >= 20, f"measurements on flashes with more and more space: {done}")

        # The largest plan with full recordings is ready within a few seconds.
        largest = make_site("largest", width=1990.0, height=1990.0, spacing=10.0, frames=1)
        flash = ready(folder, "largest", largest, 7_012_352)
        rows = [f"{n},{d},0,0,,\n{n},{d},1,1,-60.5,9.25\n{n},{d},0,1,,\n" for n, d in every(largest[0])[:110_000]]
        head = f"#lorasim-scan,1\n#site,{largest[0].id}\nnode,direction,station,seq,rssi_dbm,snr_db\n"
        for i in range(2):
            fw("put", flash, f"scan-{i + 1:03d}.csv", data=(head + "".join(rows[i * 55_000:(i + 1) * 55_000])).encode())
        begin = time.time()
        shown, _ = scan(flash, [(1000, "finish")])
        need([w for _, w in shown][1:] == ["next 27501 1", "closed"] and shown[0][1].endswith(" of 50000"),
             f"the largest plan: {shown}")
        need(time.time() - begin < 20, f"the largest plan takes {time.time() - begin:.0f} s")


@criterion("E1.K7", "no frame is lost while the flash is erased, and a start is stored before its first cycle",
           slow=True)
def scan_stalls():
    fast, normal = make_site(**FAST), make_site()
    need(fast[0].period_ms == 207 and normal[0].period_ms == 4122, "the check has other periods")
    long = make_site(frames=1000, width=10.0, height=10.0, spacing=10.0, **FAST)
    with tempfile.TemporaryDirectory(dir=TEMP) as folder:
        folder = pathlib.Path(folder)

        def whole(case):
            name, site_plan, count, stall, others = case
            site = site_plan[0]
            step = site.frames_per_direction + 8  # time enough for waiting and for storing the end
            walks = {f"walk-{i:03d}.csv": b"x" * 5000 for i in range(others)}
            options = "--erase", stall, "--program", 1, "--ppm", 35
            flash = ready(folder, name, site_plan, 7_012_352, **walks)
            air = Air(site, random.Random(name), loss=0)
            presses = [(air.begin(14 + step * i) + air.period // 4, "start") for i in range(count)]
            events = [*air.frames(range(step * count + 15)), *presses]
            shown, _ = scan(flash, [*events, (air.begin(step * count + 14), "finish")], *options)
            found = measurements(scan_files_of(flash), site)
            need([m[:3] for m in found] == [[*m, True] for m in every(site)[:count]],
                 f"{name}: {len(found)} measurements, {sum(m[2] for m in found)} complete, instead of {count}")
            lost = sum(4 * site.frames_per_direction - len(m[3]) for m in found)
            need(not lost, f"{name}: {lost} frames were lost while the flash was busy")
            begins = [t for t, w in shown if w.startswith("begin")]
            for (press, _), t, m in zip(presses, begins, found, strict=True):
                k = round((t - air.start) / air.period)
                need(m[3] == air.rows(k) and abs(t - air.begin(k)) < 60_000, f"{name}: the rows do not fit 'begin'")
                need(t - press <= 3.2 * air.period,
                     f"{name}: the measurement begins {(t - press) / 1000} ms after the press")
            # The power goes the moment the first cycle begins.
            for t in begins[:6]:
                mine = ready(folder, f"{name}-{t}", site_plan, 7_012_352, **walks)
                scan(mine, [*(e for e in events if e[0] <= t), (t + 1, "off")], *options, ok=False)
                left = measurements(scan_files_of(mine), site)
                need(len(left) == begins.index(t) + 1,
                     f"{name}: the start of measurement {begins.index(t) + 1} was not safe when its first cycle began")
                mine.unlink()

        # The fake radio and the simulated flash do stand still: a start that takes longer than a cycle begins later.
        air = Air(fast[0], random.Random(1), loss=0)
        events = [*air.frames(range(40)), (air.begin(14) + air.period // 4, "start"), (air.begin(39), "finish")]
        begins = []
        for program in (0, 230):
            shown, _ = scan(ready(folder, f"still{program}", fast), events, "--program", program)
            begins.append(next((t for t, w in shown if w.startswith("begin")), 0))
        need(begins[1] - begins[0] > air.period // 2, f"--program has no effect: the first cycle begins at {begins}")

        # Two frames end within the first flash operation after power-up, a good one and a damaged one: the good one is
        # lost, so it cannot set the clock. Without the damaged one it does.
        site = normal[0]
        for second in (True, False):
            begins = []
            for ms in (300, 400):
                flash = ready(folder, f"lost{second}{ms}", normal)
                events = [(ms * 1000, f"frame {frame_hex(site, 1, 50)} 90 20"), (30_000_000, "start"),
                          (70_000_000, "finish")]
                if second:
                    events.append((600_000, f"damaged {frame_hex(site, 2, 50)} 90 20"))
                shown, _ = scan(flash, events, "--program", 1000)
                begins.append(next((t for t, w in shown if w.startswith("begin")), 0))
            need((begins[0] == begins[1]) == second, "of two frames that end during one flash operation the first is "
                 f"{'not ' if second else 'always '}lost: the first cycles begin at {begins}")

        parallel(whole, [("fast", fast, 140, 45, 0), ("fast-files", fast, 40, 45, 30), ("long", long, 3, 45, 0),
                         ("normal", normal, 20, 45, 0), ("slow-flash", normal, 12, 400, 10)])


def scan_files_of(flash):
    return {n: c for n, c in files(flash).items() if n.startswith("scan-")}


@criterion("E1.K8", "a flash of stage 0 opens with every file, and all shared code compiles for the board (guards)")
def old_data_and_board():
    sets = sorted((ROOT / "firmware/tests/old-data").glob("stage-*"))
    need([s.name for s in sets][:1] == ["stage-0"], "firmware/tests/old-data/stage-0 is gone")
    with tempfile.TemporaryDirectory(dir=TEMP) as folder:
        for one in sets:
            flash = pathlib.Path(folder) / f"{one.name}.bin"
            flash.write_bytes(lzma.decompress((one / "flash.bin.xz").read_bytes()))
            head, *rows = (one / "expected.txt").read_text().splitlines()
            need(head == f"partition files {flash.stat().st_size}", f"{one.name}: {head}, the flash has another size")
            want = {name: (int(size), digest) for size, digest, name in (r.split(" ", 2) for r in rows)}
            found = {n: (len(c), hashlib.sha256(c).hexdigest()) for n, c in files(flash).items()}
            need(found == {n: v for n, v in want.items() if not n.startswith(".")},
                 f"{one.name}: files {sorted(found)}")
    text = (ROOT / "firmware/partitions.csv").read_text()
    table = [[c.strip() for c in line.split(",")] for line in text.splitlines()]
    need([r[3:5] for r in table if r[0] == "files"] in ([["0x150000", "0x6B0000"]], [["0x150000", "7012352"]]),
         "the partition 'files' has moved or changed its size: the files of the user would be lost")
    number = finished_run("firmware.yml", "firmware", ".github/workflows/firmware.yml")
    r = run("gh", "api", f"repos/{REPOSITORY}/actions/runs/{number}/logs", timeout=120)
    need(r.returncode == 0, f"the log of run {number} cannot be read")
    logs = zipfile.ZipFile(io.BytesIO(r.stdout))
    text = "\n".join(logs.read(n).decode(errors="replace") for n in logs.namelist())
    for source in sorted((ROOT / "firmware/common").rglob("*.cpp")):
        name = re.escape(source.relative_to(ROOT / "firmware").as_posix())
        need(re.search(rf"Compiling \.pio/build/\S+/{name}\.o", text), f"{source.name} is not compiled for the board")


# --- stage 2 ---------------------------------------------------------------------------------------------------------
# Again the world is played here. `Follower` is the clock of a walk, written from the document alone; `Reference` is the
# calculation of the live position, one particle after the other, also written from the document.

MAP_HEADER = struct.Struct("<4sHHIIff8fHHBBHIIBBHI7f20x")
MAP_FIELDS = ("magic version header size site width height sx1 sy1 sx2 sy2 sx3 sy3 sx4 sy4 nx ny usable flags "
              "particles frequency bandwidth sf payload frames period correlation noise offset offset_sd body1 body2 "
              "leg").split()
NOT_A_MAP, NEWER = "this is not a map", "the map has a newer format, the firmware is too old for it"
CUT, DAMAGED = "the map is damaged: it was cut or is too long", "the map is damaged"
NUMBERS, OTHER_SITE = "the map holds numbers that are not allowed", "the map is of another site"
TOO_LARGE = "the map is too large for this receiver"
WALK_HEAD = "time_ms,event,number,x_m,y_m,rssi_dbm,snr_db"


def f32(value):
    return struct.unpack("<f", struct.pack("<f", value))[0]


def with_crc(body):
    return body + zlib.crc32(body).to_bytes(4, "little")


def map_fields(raw):
    return dict(zip(MAP_FIELDS, MAP_HEADER.unpack_from(raw), strict=True))


def map_with(raw, **changes):
    """The map with other numbers in its header, and the right checksum."""
    fields = map_fields(raw) | changes
    return with_crc(MAP_HEADER.pack(*(fields[f] for f in MAP_FIELDS)) + raw[MAP_HEADER.size:-4])


def grid_map(raw, nx, ny, **changes):
    """A map with other grids, made up: smooth, and different for every station."""
    cells = nx * ny
    rssi = [-5000 - 1000 * s - (7 * c) % 3000 for s in range(4) for c in range(cells)]
    variance = [400 + 100 * s + (3 * c) % 900 for s in range(4) for c in range(cells)]
    body = struct.pack(f"<{4 * cells}h", *rssi) + struct.pack(f"<{4 * cells}H", *variance)
    fields = map_fields(raw) | {"nx": nx, "ny": ny, "size": 132 + 16 * cells} | changes
    return with_crc(MAP_HEADER.pack(*(fields[f] for f in MAP_FIELDS)) + body)


def scanned(folder, site, seed=1, **settings):
    """The scan of a site in the world of the desktop program, as it reads it."""
    from lorasim.recordings import read_scan
    from lorasim.virtual_receiver import save_scan, simulate_scan
    path = folder / f"scan-of-{site.id}-{seed}.csv"
    save_scan(site, simulate_scan(site, dataclasses.replace(site.settings, seed=seed, **settings)), path)
    return read_scan(site, [path])


def map_of(folder, site, seed=1):
    from lorasim.device_map import make_device_map
    return make_device_map(site, scanned(folder, site, seed))


def route_of(site, points):
    """A route as the program writes it, and its checkpoints as they stand there: [(x, y)]."""
    from lorasim.routes import make_route, save_route
    with tempfile.TemporaryDirectory(dir=TEMP) as folder:
        path = pathlib.Path(folder) / "route.csv"
        save_route(site, make_route(site, points), path)
        raw = path.read_bytes()
    return raw, [tuple(line.split(",")[1:]) for line in raw.decode().splitlines()[3:]]


def refusal(result, what, reason=None):
    text = result.stdout.decode(errors="replace").splitlines()
    need(result.returncode == 1 and text and text[0].startswith("error: "), f"{what}: not refused, {text[:2]}")
    need(reason is None or text[0] == f"error: {reason}", f"{what}: says {text[0]!r} instead of {reason!r}")


# The clock of a walk

class Follower:
    """What the receiver has to record and to show, from the section "The clock of a walk" and those below it. Its own
    clock runs `ppm` too fast. Times are in us of its clock, inside a walk from the beginning of cycle 0."""

    def __init__(self, period_us, frames, usable=(1, 2, 3, 4), route=None, with_map=True, ppm=0):
        self.period, self.frames, self.usable, self.route = period_us, frames, usable, route
        self.with_map, self.rate = with_map, 1 + ppm / 1e6
        self.began = self.counter = None  # the running cycle: when it began, and its counter
        self.waiting = self.walking = False
        self.words, self.walks, self.risky = [], [], set()

    def advance(self, now):
        while self.began is not None and now >= self.began + self.period:
            self.next_cycle()

    def next_cycle(self):
        self.began += self.period
        self.counter += 1
        if self.walking:
            self.c += 1
            if self.c % self.frames == 0:
                self.close_update()
        elif self.waiting:
            self.waiting, self.walking, self.c, self.base = False, True, 0, self.counter
            self.words.append("begin")
            self.show_next()

    def show_next(self):
        if self.route:
            self.words.append(f"checkpoint {self.next}" if self.next <= len(self.route) else "route finished")

    def close_update(self):
        levels = [self.levels.get(s) for s in range(1, 5)]
        self.levels = {}
        means = [sum(x) / len(x) if x else None for x in levels]
        heard = sum(m is not None and s in self.usable for s, m in enumerate(means, 1))
        self.walk["updates"].append(means)
        if self.with_map and (heard or self.walk["live"]):
            at = self.c * self.period // 1000
            self.walk["live"].append((at, heard, len(self.walk["updates"]) - 1))
            self.words.append(f"position {heard}")
            self.latest = max(self.latest, at)

    def time(self, now):
        """The time of a row in whole ms, never smaller than that of an earlier press or live position."""
        at = int((self.c * self.period + min(max(now - self.began, 0), self.period - 1000)) // 1000)
        self.latest = max(self.latest, at)
        return self.latest

    def frame(self, now, station, counter, raw):
        turn = (2 * station - 1) * self.period // QUARTERS
        if not self.walking:
            self.began, self.counter = now - turn, counter
            return
        n = (counter - self.base + 2 ** 31) % 2 ** 32 - 2 ** 31
        if abs(n - self.c) > 1:
            t = self.c * self.period + (now - self.began) - turn
            share = t / self.period % 1
            if not 0.05 < share < 0.95:
                self.risky.add(self.event)
            n = int(t // self.period) + 1
            self.base = counter - n
        if n == self.c + 1:
            self.next_cycle()
        self.began, self.counter = now - turn + (self.c - n) * self.period, counter + self.c - n
        if n < 0 or (n, station) in self.walk["frames"]:
            return
        self.walk["frames"][n, station] = raw[0] / -2, raw[1] / 4
        if n // self.frames == self.c // self.frames:
            self.levels.setdefault(station, []).append(raw[0] / -2)

    def press(self, now, what):
        if self.began is not None:
            p = (now - self.began) % self.period
            if not 8000 < p < self.period - 8000:
                self.risky.add(self.event)
        if what == "start":
            if self.walking or self.waiting:
                self.words.append("refused")
                return
            self.waiting, self.next, self.counting, self.latest, self.levels = True, 1, [], 0, {}
            self.walk = {"frames": {}, "presses": [], "live": [], "updates": [], "end": None}
            self.walks.append(self.walk)
            self.words.append("waiting")
        elif what == "finish":
            if self.waiting:
                self.waiting = False
                self.words += ["too short", "closed"]
            elif self.walking:
                rows = [(n * self.period + (2 * s - 1) * self.period // QUARTERS) // 1000 for n, s in
                        self.walk["frames"]]
                self.walk["end"] = max([self.time(now), *rows])
                self.words += [*(["too short"] if self.c < self.frames else []), "saved"]
                self.walking = False
            else:
                self.words.append("refused")
        elif not self.walking or not self.route or (what in ("same", "undo") and not self.counting):
            self.words.append("refused")
        elif what in ("next", "skip") and self.next > len(self.route):
            self.words.append("route finished")
        else:
            number = self.next if what in ("next", "skip") else self.counting[-1]
            if what in ("next", "same"):
                self.counting.append(number)
                self.walk["presses"].append((self.time(now), "point", number, *self.route[number - 1]))
            elif what == "undo":
                self.counting.pop()
                self.walk["presses"].append((self.time(now), "undo", number, "", ""))
            if what in ("next", "skip"):
                self.next = number + 1
            elif what == "undo":
                self.next = self.counting[-1] + 1 if self.counting else 1
            self.words.append({"next": "pressed", "same": "pressed", "skip": "skipped", "undo": "undone"}[what]
                              + f" {number}")
            self.show_next()

    def play(self, events):
        """`events`: [(us, text)] as for fwhost, in their order."""
        for self.event, (t, text) in enumerate(events):
            now = t * self.rate
            self.advance(now)
            what, *cells = text.split(" ")
            if what == "frame":
                raw = bytes.fromhex(cells[0])
                if cells[0].startswith(self.site.upper()) and 1 <= raw[4] <= 4 and len(raw) == self.size:
                    self.frame(now, raw[4], int.from_bytes(raw[5:9], "big"), (int(cells[1]), int(cells[2])))
            elif what != "damaged":
                self.press(now, what)
        return self


def follow(site, events, frames=None, route=None, with_map=True, usable=(1, 2, 3, 4), ppm=0):
    """(events, Follower) without the events that lie too close to the border of a cycle to have one right result."""
    events = sorted(events, key=lambda e: e[0])
    while True:
        one = Follower(site.period_ms * 1000, frames or site.frames_per_update, usable, route, with_map, ppm)
        one.site, one.size = site.id, site.settings.payload_bytes
        one.play(events)
        if not one.risky:
            return events, one
        # A frame is taken as not received, a press comes a little later.
        events = [e if i not in one.risky else (e[0] + 20_011, e[1]) for i, e in enumerate(events)
                  if i not in one.risky or not e[1].startswith("frame")]
        events.sort(key=lambda e: e[0])


# Playing walks

def play_walk(flash, events, *options, before=(), ok=True, timeout=60):
    """The lines the receiver shows as (time, text), and the exit code."""
    text = "".join(f"{t} {what}\n" for t, what in sorted(events, key=lambda e: e[0]))
    r = fw(*before, "walk", flash, *options, data=text.encode(), ok=ok, timeout=timeout)
    shown = [line.split(" ", 1) for line in r.stdout.decode().splitlines() if line and not line.startswith("error")]
    need(all(len(x) == 2 and x[0].isdigit() for x in shown), f"lines that are not 'US WORD...': {shown[:3]}")
    shown = [(int(t), what) for t, what in shown]
    need([t for t, _ in shown] == sorted(t for t, _ in shown), "the lines are not in the order of their times")
    if r.returncode == 0 or shown and r.returncode == 3:
        need(shown and re.fullmatch(r"fits \d+", shown[0][1]), f"the first line is {shown[:1]} instead of 'fits S'")
        need(sum(w.startswith("fits") for _, w in shown) == 1, "'fits' stands there more than once")
    return shown, r.returncode


def short(shown):
    """The texts without `fits`, and of a position only the number of stations."""
    return [re.sub(r"^position \S+ \S+ ", "position ", w) for _, w in shown
            if not w.startswith("fits") and w != "other site"]


def walks_of(flash):
    return {n: c for n, c in files(flash).items() if n.startswith("walk-")}


def header_of(site, map_id, frames):
    return [f"#lorasim-walk,1\n#site,{site.id}\n#map,{map_id}\n#period,{site.period_ms}\n#update,{frames}\n"
            f"{WALK_HEAD}\n"][0].encode()


def rows_of(raw, header, what):
    """The rows of a walk by event, every one judged by its form: {event: [cells]}, in the order of the file."""
    need(raw.startswith(header), f"{what}: the header is {raw[:120]!r}")
    need(raw.endswith(b"\n"), f"{what}: the last line has no line end")
    found = {"frame": [], "press": [], "live": [], "end": []}
    lines = raw[len(header):].decode().splitlines()
    forms = {"frame": r"\d+,frame,[1-4],,,-?\d+\.\d+,-?\d+\.\d+", "point": r"\d+,point,\d+,[\d.]+,[\d.]+,,",
             "undo": r"\d+,undo,\d+,,,,", "live": r"\d+,live,[0-4],\d+(\.\d{1,3})?,\d+(\.\d{1,3})?,,",
             "end": r"\d+,end,,,,,"}
    latest = 0
    for i, line in enumerate(lines):
        event = line.split(",")[1] if "," in line else ""
        need(event in forms and re.fullmatch(forms[event], line), f"{what}: a row is not as in the document: {line!r}")
        cells = line.split(",")
        found["press" if event in ("point", "undo") else event].append(cells)
        if event in ("point", "undo", "end"):
            need(int(cells[0]) >= latest, f"{what}: the time goes back at {line!r}")
        if event in ("point", "undo", "live"):
            latest = max(latest, int(cells[0]))
        need(event != "end" or i == len(lines) - 1, f"{what}: rows below the end")
    return found


def judge_walk(raw, site, walk, follower, header, what, positions=None, slack=3):
    """The recording holds exactly the rows of the model. `slack`: ms by which the time of a press may differ."""
    found = rows_of(raw, header, what)
    period = site.period_ms
    got = {}
    for t, _, s, _, _, rssi, snr in found["frame"]:
        n = int(t) // period
        need((n, int(s)) not in got, f"{what}: station {s} stands twice in cycle {n}")
        need(abs(int(t) - n * period - (2 * int(s) - 1) * period / QUARTERS) <= 1.01,
             f"{what}: the frame of station {s} at {t} ms does not stand at the turn of its cycle")
        got[n, int(s)] = float(rssi), float(snr)
    want = walk["frames"]
    need(got == want, f"{what}: {len(got)} frames instead of {len(want)}; missing "
                      f"{sorted(set(want.items()) - set(got.items()))[:3]}, wrong "
                      f"{sorted(set(got.items()) - set(want.items()))[:3]}")
    presses = [(c[1], int(c[2]), c[3], c[4]) for c in found["press"]]
    need(presses == [p[1:] for p in walk["presses"]], f"{what}: the presses are {presses[-4:]} instead of "
                                                      f"{[p[1:] for p in walk['presses']][-4:]}")
    for cells, (t, *_) in zip(found["press"], walk["presses"], strict=True):
        need(abs(int(cells[0]) - t) <= slack, f"{what}: a press stands at {cells[0]} ms instead of {t}")
    live = sorted((int(c[0]), int(c[2])) for c in found["live"])
    need(live == [x[:2] for x in walk["live"]], f"{what}: live rows {live[:5]} instead of "
                                                f"{[x[:2] for x in walk['live']][:5]} ({len(live)}, "
                                                f"{len(walk['live'])})")
    if positions is not None:
        at = {int(c[0]): (float(c[3]), float(c[4])) for c in found["live"]}
        for t, _, update in walk["live"]:
            need(math.dist(at[t], positions[update]) < 0.02, f"{what}: the position at {t} ms is {at[t]}, from the "
                 f"mean RSSI of the update comes {positions[update]}")
    ends = [int(c[0]) for c in found["end"]]
    need(len(ends) == (walk["end"] is not None), f"{what}: {len(ends)} rows of an end")
    need(not ends or abs(ends[0] - walk["end"]) <= slack, f"{what}: the end is {ends} instead of {walk['end']}")
    return found


def field_walk(folder, raw, site, device_map=None, end=True, refused=False):
    """The desktop program reads the walk: without any remark, except checkpoints that were not pressed."""
    from lorasim.walk_recordings import read_walk
    path = folder / f"read-{hashlib.sha256(raw).hexdigest()[:12]}.csv"
    path.write_bytes(raw)
    try:
        walk = read_walk(path, site, device_map)
    except ValueError as e:
        need(refused, f"the program refuses the walk: {e}")
        return None
    left = [w for w in walk.warnings if "not pressed" not in w and (end or "has no end" not in w)]
    need(not left, f"the program reports: {left[:2]}")
    return walk


def positions(folder, raw_map, updates, *options):
    """[(x, y) or None] and the stations heard, from `fwhost position`."""
    path = folder / f"map-{hashlib.sha256(raw_map).hexdigest()[:12]}.bin"
    handle, fresh = tempfile.mkstemp(dir=folder)  # others may be reading the same map
    os.close(handle)
    fresh = pathlib.Path(fresh)
    fresh.write_bytes(raw_map)
    fresh.replace(path)
    text = "".join(" ".join("-" if r is None else repr(float(r)) for r in one) + "\n" for one in updates)
    lines = fw("position", path, *options, data=text.encode()).stdout.decode().splitlines()
    need(len(lines) == len(updates), f"position: {len(lines)} lines for {len(updates)} updates")
    cells = [line.split(" ") for line in lines]
    return [None if c[0] == "none" else (float(c[0]), float(c[1])) for c in cells], [int(c[-1]) for c in cells]


# The live position

class Tape:
    """Random numbers for the reference, all exact in 32 bits, and the list of those used."""

    def __init__(self, seed=None):
        self.rng, self.used = random.Random(seed), []
        self.fixed = seed is None

    def u(self):
        self.used.append(0.5 if self.fixed else self.rng.getrandbits(24) / 2 ** 24)
        return self.used[-1]

    def z(self):
        self.used.append(0.0 if self.fixed else f32(self.rng.gauss(0, 1)))
        return self.used[-1]

    def save(self, path):
        path.write_bytes(struct.pack(f"<{len(self.used)}f", *self.used))
        return path


class Reference:
    """Steps 0 to 5 of the document. A particle is a list: x y direction speed turn offset half logw error[4] var[4].
    `calls`: the same random numbers in the order in which the desktop program asks for them."""

    def __init__(self, raw, tape, particles=None):
        self.m = m = map_fields(raw)
        cells = m["nx"] * m["ny"]
        self.rssi = struct.unpack_from(f"<{4 * cells}h", raw, 128)
        self.variance = struct.unpack_from(f"<{4 * cells}H", raw, 128 + 8 * cells)
        self.cells, self.tape, self.calls = cells, tape, []
        self.usable = [bool(m["usable"] >> s & 1) for s in range(4)]
        self.stations = [(m[f"sx{s}"], m[f"sy{s}"]) for s in range(1, 5)]
        t = m["frames"] * m["period"] / 1000
        self.steps = min(60, math.ceil(t / 5))
        self.dt = min(t / self.steps, 5)
        self.p_leg, self.p_stand = 1 - math.exp(-self.dt / m["leg"]), 1 - math.exp(-self.dt / 17)
        self.root = math.sqrt(self.dt)
        self.first = particles is None
        self.p = particles or self.step0()

    def step0(self):
        m, u, z = self.m, self.tape.u, self.tape.z
        particles, drawn = [], []
        for _ in range(m["particles"]):
            x, y, turned, stands = u(), u(), u(), u()
            pace = u() if stands >= 0.1 else 0.5
            turn, off, half = z(), z(), z() if m["flags"] & 1 else u()
            drawn.append((x, y, turned, stands, pace, turn, off, half))
            particles.append([m["width"] * x, m["height"] * y, (2 * turned - 1) * math.pi,
                              0.0 if stands < 0.1 else 0.5 + pace, math.radians(20) * turn,
                              m["offset"] + m["offset_sd"] * off,
                              0.5 * abs(m["body1"] + m["body2"] * half) if m["flags"] & 1
                              else 0.5 * (m["body1"] + (m["body2"] - m["body1"]) * half), 0.0, *[0.0] * 8])
        self.calls += map(list, zip(*drawn, strict=True))
        return particles

    def walk(self, p, step):
        m, u, z, dt = self.m, self.tape.u, self.tape.z, self.dt
        w, h = m["width"], m["height"]
        x, y, direction, speed = p[:4]
        walks, z1, z2 = speed > 0, 0.0, 0.0
        if walks:
            z1, z2 = z(), z()
            direction += 0.03 * self.root * z1
            speed = min(max(speed + 0.03 * self.root * z2, 0.5), 1.5)
        vx, vy = speed * math.cos(direction), speed * math.sin(direction)
        x1, y1 = x + dt * vx, y + dt * vy
        event, ended = u(), None
        if (walks and (event < self.p_leg or not (0 <= x1 <= w and 0 <= y1 <= h))) or (
                not walks and event < self.p_stand):
            ended = [u(), 0.5, 0.5, 0.5, 0.5]
            part = dt * ended[0]
            cx, cy = min(max(x + part * vx, 0), w), min(max(y + part * vy, 0), h)
            if walks:
                ended[1] = u()
            if not walks or ended[1] >= 0.3:
                ended[2:] = u(), u(), u()
                direction = math.atan2(h * ended[3] - cy, w * ended[2] - cx)
                speed = 0.5 + ended[4]
            else:
                speed = 0.0
            x1 = cx + (dt - part) * speed * math.cos(direction)
            y1 = cy + (dt - part) * speed * math.sin(direction)
        z3 = z4 = 0.0
        if speed > 0:
            z3, z4 = z(), z()
            x1, y1 = x1 + 0.15 * self.root * z3, y1 + 0.15 * self.root * z4
        p[:4] = min(max(x1, 0.0), w), min(max(y1, 0.0), h), direction, speed
        step.append((z1, z2, event, ended, z3, z4))

    def update(self, rssi):
        """((x, y), stations heard) after steps 1 to 5."""
        m, particles = self.m, self.p
        steps = [[] for _ in range(self.steps)]
        heard = [s for s in range(4) if rssi[s] is not None and self.usable[s]]
        for p in particles:
            x0, y0 = p[:2]
            if not self.first:
                for step in steps:
                    self.walk(p, step)
            i = math.floor(p[0] / m["width"] * (m["nx"] - 1) + 0.5)
            j = math.floor(p[1] / m["height"] * (m["ny"] - 1) + 0.5)
            c = j * m["nx"] + i
            variance = [self.variance[s * self.cells + c] / 100 for s in range(4)]
            if self.first:
                p[12:] = variance
            else:
                a = math.exp(-math.hypot(p[0] - x0, p[1] - y0) / m["correlation"])
                for s in range(4):
                    p[8 + s] *= a
                    p[12 + s] = a * a * p[12 + s] + (1 - a * a) * variance[s]
            facing = p[2] + p[4]
            for s in heard:
                dx, dy = self.stations[s][0] - p[0], self.stations[s][1] - p[1]
                dist = math.hypot(dx, dy)
                body = p[6] * (dx * math.cos(facing) + dy * math.sin(facing)) / dist if dist else 0.0
                surprise = rssi[s] - (self.rssi[s * self.cells + c] / 100 + p[5] + body + p[8 + s])
                total = p[12 + s] + m["noise"]
                gain = p[12 + s] / total
                p[8 + s] += gain * surprise
                p[12 + s] *= 1 - gain
                p[7] -= 0.5 * (surprise * surprise / total + math.log(total))
        if not self.first:
            for step in steps:
                ends = [e for *_, e, _, _ in step if e]
                z1, z2, event, _, z3, z4 = map(list, zip(*step, strict=True))
                self.calls += [z1, z2, event, *(list(x) for x in (zip(*ends, strict=True) if ends else [[]] * 5)),
                               z3, z4]
        self.first = False
        top = max(p[7] for p in particles)
        for p in particles:
            p[7] -= top
        weights = [math.exp(p[7]) for p in particles]
        total = sum(weights)
        place = (min(sum(w * p[0] for w, p in zip(weights, particles, strict=True)) / total, m["width"]),
                 min(sum(w * p[1] for w, p in zip(weights, particles, strict=True)) / total, m["height"]))
        if total * total < 0.5 * len(particles) * sum(w * w for w in weights):
            self.copy(weights, total)
        return place, len(heard)

    def copy(self, weights, total):
        particles, n = self.p, len(self.p)
        u = self.tape.u()
        k, reach, count = 0, 0.0, []
        for w in weights:
            reach += w
            count.append(0)
            while k < n and (k + u) * (total / n) < reach:
                count[-1] += 1
                k += 1
        count[-1] += n - k
        free = 0
        for i in range(n):
            while count[i] > 1:
                while count[free]:
                    free += 1
                particles[free] = list(particles[i])
                count[free] = 1
                count[i] -= 1
        jitter = [(self.tape.z(), self.tape.z(), self.tape.z()) for _ in particles]
        for p, (z1, z2, z3) in zip(particles, jitter, strict=True):
            p[7], p[5], p[6], p[4] = 0.0, p[5] + 0.1 * z1, abs(p[6] + 0.1 * z2), p[4] + 0.02 * z3
        self.calls += [[u], *map(list, zip(*jitter, strict=True))]


class Replay:
    """Gives the desktop program the numbers that the reference has used."""

    def __init__(self, calls):
        self.calls = iter(calls)

    def random(self, n, dtype):
        import numpy as np
        numbers = next(self.calls)
        need(len(numbers) == n, "the check itself is wrong: the program asks for other random numbers")
        return np.array(numbers, dtype)

    standard_normal = random


def same_places(got, want, limit, what):
    need(len(got) == len(want), f"{what}: {len(got)} positions instead of {len(want)}")
    for i, (a, b) in enumerate(zip(got, want, strict=True)):
        need(a is not None and math.dist(a, b) <= limit, f"{what}: position {i + 1} is {a} instead of {b}")


@criterion("E2.K1", "map and routes are read as the program writes them, and refused with the reason of the document",
           slow=True)
def maps_and_routes():
    from lorasim.device_map import parse_device_map
    with tempfile.TemporaryDirectory(dir=TEMP) as folder:
        folder = pathlib.Path(folder)
        site, plan = make_site()
        other, other_plan = make_site("other", width=70.0)
        good = map_of(folder, site)
        cells = map_fields(good)["nx"] * map_fields(good)["ny"]
        flash = new_flash(folder, 4 << 20, {"plan.csv": plan, "other.csv": other_plan})

        def shown(raw, *options):
            fw("put", flash, "Map 2.bin", data=raw)
            return fw("map", flash, "Map 2.bin", *options, ok=False)

        def lines(raw):
            m = parse_device_map(raw)
            return [f"site {m.site_id}", f"map {m.id}", f"cells {m.rssi.shape[2]} {m.rssi.shape[1]}",
                    f"particles {m.particles}", f"frames {m.frames}", f"period {m.period_ms}",
                    f"radio {m.frequency_hz} {m.sf} {m.bandwidth_hz} {m.payload_bytes}",
                    f"refreshed {'yes' if m.refreshed else 'no'}",
                    "usable " + " ".join(str(i + 1) for i in range(4) if m.usable[i])]

        fast = make_site(**FAST)[0]
        accepted = {"small site": good, "another radio": map_of(folder, fast),
                    "largest": grid_map(good, 100, 100, particles=10_000), "smallest": grid_map(good, 50, 50,
                                                                                                particles=100),
                    "long": grid_map(good, 2, 5000), "narrow": grid_map(good, 1250, 2),
                    "one station": map_with(good, usable=0b0100), "bits to ignore": map_with(good, usable=0xF5,
                                                                                             flags=0xFF),
                    "zeros": map_with(good, offset_sd=0.0, body1=0.0, body2=0.0),
                    "last bytes": with_crc(good[:108] + b"\xff" * 20 + good[128:-4])}
        for name, raw in accepted.items():
            r = shown(raw)
            need(r.returncode == 0 and r.stdout.decode().splitlines() == lines(raw),
                 f"map '{name}': {r.stdout.decode()[:300]!r} instead of {lines(raw)}")
        need(shown(good, "--plan", "plan.csv").returncode == 0, "the map is refused beside the plan of its site")
        need_bytes = 66 * 2000 + 16 * cells
        need(shown(good, "--memory", need_bytes + 1000).returncode == 0, "the map is refused though the memory is "
                                                                         "enough")
        nan, inf = float("nan"), float("inf")
        floats = "width height sx1 sy4 correlation noise offset offset_sd body1 body2 leg".split()
        numbers = [{"header": 124}, {"header": 132}, {"nx": 1}, {"ny": 1}, {"usable": 0}, {"usable": 0xF0},
                   {"particles": 99}, {"particles": 10_001}, {"frames": 0}, {"period": 0}, {"width": 0.0},
                   {"width": -60.0}, {"height": -0.0}, {"correlation": 0.0}, {"noise": 0.0}, {"noise": -1.0},
                   {"leg": 0.0}, {"offset_sd": -0.1}, {"body1": -0.1}, {"body2": -0.1},
                   {"nx": map_fields(good)["nx"] + 1}, *({f: x} for f in floats for x in (nan, inf, -inf))]
        refused = [(good[:0], NOT_A_MAP), (b"LMA", NOT_A_MAP), (plan, NOT_A_MAP), (b"lmap" + good[4:], NOT_A_MAP),
                   (map_with(good, magic=b"LMAQ", version=2), NOT_A_MAP), (b"LMAP", CUT), (good[:5], CUT),
                   (good[:4] + b"\2\0", NEWER), (map_with(good, version=2), NEWER), (map_with(good, version=0), NEWER),
                   (map_with(good, version=257)[:300], NEWER), (map_with(good, version=2, size=5), NEWER),
                   (good[:6], CUT), (good[:131], CUT), (good[:-1], CUT), (good + b"\0", CUT), (good[:-4], CUT),
                   (good[:4096], CUT), (map_with(good, size=len(good) + 1, usable=0), CUT),
                   (map_with(good, size=2 ** 32 - 1), CUT),
                   *((good[:i] + bytes([good[i] ^ 4]) + good[i + 1:], DAMAGED) for i in
                     (12, 60, 62, 110, 128, 5000, len(good) - 5, len(good) - 1)),
                   (map_with(good, usable=0)[:-4] + b"abcd", DAMAGED),
                   *((map_with(good, **change), NUMBERS) for change in numbers),
                   (grid_map(good, 49, 51), NUMBERS), (grid_map(good, 101, 100), NUMBERS),
                   (grid_map(good, 1, 2500), NUMBERS),
                   (with_crc(good[:-4] + b"\0" * 16)[:8] + (len(good) + 16).to_bytes(4, "little"), CUT)]
        for i, (raw, reason) in enumerate(refused):
            refusal(shown(raw), f"wrong map {i} ({len(raw)} bytes)", reason)
        longer = bytearray(good[:-4] + b"\0" * 16)
        longer[8:12] = (len(good) + 16).to_bytes(4, "little")
        refusal(shown(with_crc(bytes(longer))), "a map with 16 bytes too many", NUMBERS)
        refusal(shown(good, "--plan", "other.csv"), "a map beside the plan of another site", OTHER_SITE)
        refusal(shown(map_with(good, usable=0), "--plan", "other.csv"), "wrong numbers and another site", NUMBERS)
        refusal(shown(good, "--memory", need_bytes - 1), "too little memory", TOO_LARGE)
        refusal(shown(good, "--memory", 1000, "--plan", "other.csv"), "another site and too little memory", OTHER_SITE)
        refusal(fw("map", flash, "none.bin", ok=False), "a map that is not there")

        # A walk does not begin with a wrong map, and the file stays as it is.
        for raw, options in ((good[:-1], ()), (map_with(good, usable=0), ()), (good, ("--plan", "other.csv"))):
            fw("put", flash, "map.bin", data=raw)
            shown_walk, code = play_walk(flash, [(5, "start")], "--map", "map.bin", *options, ok=False)
            need(code == 1 and not shown_walk, "a walk begins with a wrong map")
            need(fw("get", flash, "map.bin").stdout == raw and not walks_of(flash), "a refused map leaves traces")

        # Routes
        points = [(0, 0), (60, 0), (60, 40), (0.001, 39.999), (12.5, 7), (0, 0)]
        route, places = route_of(site, points)
        many, many_places = route_of(site, [(i % 60, 20 * (i % 2)) for i in range(999)])

        def read(raw, site_id=site.id):
            fw("put", flash, "route.csv", data=raw)
            return fw("route", flash, "route.csv", "--site", site_id, ok=False)

        for raw, want in ((route, places), (many, many_places)):
            r = read(raw)
            need(r.returncode == 0 and r.stdout.decode().splitlines() == [
                f"points {len(want)}", *(f"point {i} {x} {y}" for i, (x, y) in enumerate(want, 1))],
                f"a route of {len(want)} checkpoints: {r.stdout.decode()[:200]!r}")
        rows = route.decode().splitlines()

        def change(number, text):
            return ("\n".join([*rows[:number], *([] if text is None else [text]), *rows[number + 1:]]) + "\n").encode()

        bad = {f"cut after byte {i}": route[:i] for i in range(len(route))
               if not (route[:i].endswith(b"\n") and route[:i].count(b"\n") > 4)}
        bad |= {f"line {i + 1} missing": change(i, None) for i in range(len(rows) - 1)}
        bad |= {f"line {i + 1}: {text!r}": change(i, text) for i, text in (
            (0, "#lorasim-route,2"), (0, "#lorasim-route,10"), (0, "#lorasim-walk,1"), (0, "#lorasim-route,1 "),
            (0, "\ufeff#lorasim-route,1"), (0, "#lorasim-route,1\r"), (1, f"#site,{other.id}"), (1, "#site,"),
            (2, "point,x,y"), (3, "0,0.0,0.0"), (4, "3,60.0,0.0"), (4, "1,60.0,0.0"), (4, "2,60.0"), (4, ""),
            (4, "2,60.0,0.0,1"), (4, "2,sixty,0.0"), (4, "2,,0.0"), (4, "2,nan,0.0"))}
        bad["1000 checkpoints"] = many + b"1000,5.0,5.0\n"
        for name, raw in bad.items():
            refusal(read(raw), f"wrong route, {name}")
        refusal(read(route, other.id), "a route of another site")
        fw("put", flash, "map.bin", data=good)
        fw("put", flash, "route.csv", data=route_of(other, points)[0])
        for options in (("--map", "map.bin"), ("--plan", "plan.csv")):
            shown_walk, code = play_walk(flash, [(5, "start")], *options, "--route", "route.csv", ok=False)
            need(code == 1 and not shown_walk, "a walk begins with the route of another site")


def own_numbers(folder, good):
    """The random numbers of the firmware's own generator: the particles of step 0 and their first walking."""
    import numpy as np
    raw = map_with(good, particles=10_000, flags=1, offset=0.0, offset_sd=1.0, body1=100.0, body2=1.0, period=1000,
                   leg=1e9)

    def particles(updates):
        dump = folder / f"own{updates}.bin"
        positions(folder, raw, [[None] * 4] * updates, "--seed", 1, "--dump", dump)
        return np.fromfile(dump, "<f4").reshape(-1, 16).astype(float)

    first, second, third = (particles(n) for n in (1, 2, 3))
    need(len(first) == 10_000, "--dump does not hold all particles")
    walks = first[:, 3] > 0
    # Far from the edges nobody turns, so the direction changes by 0.03 Z() alone.
    inside = (walks & (first[:, 0] > 4) & (first[:, 0] < 96) & (first[:, 1] > 4) & (first[:, 1] < 56)
              & (second[:, 0] > 2) & (second[:, 0] < 98) & (second[:, 1] > 2) & (second[:, 1] < 58))
    # The firmware may keep directions between -pi and pi.
    one, two = ((((late - early)[inside, 2] + math.pi) % (2 * math.pi) - math.pi) / 0.03
                for early, late in ((first, second), (second, third)))

    def even(v):
        return v

    normal = np.vectorize(NormalDist().cdf)
    for name, values, share in (
            ("x", first[:, 0] / 100, even), ("y", first[:, 1] / 60, even),
            ("direction", (first[:, 2] / math.pi + 1) / 2 % 1, even), ("speed", first[walks, 3] - 0.5, even),
            ("turn", first[:, 4] / math.radians(20), normal), ("offset", first[:, 5], normal),
            ("half", first[:, 6] * 2 - 100, normal), ("straying in direction", one, normal)):
        values = np.sort(values)
        n, below = len(values), share(values)
        far = max(np.max(np.arange(1, n + 1) / n - below), np.max(below - np.arange(n) / n)) * math.sqrt(n)
        need(far < 2.5, f"{name} of new particles is not distributed as in the document ({far:.1f})")
    need(abs(1 - walks.mean() - 0.1) < 0.015, f"{1 - walks.mean():.1%} of the new particles stand still")
    for name, a, b in (("turn and offset", first[:, 4], first[:, 5]), ("offset and half", first[:, 5], first[:, 6]),
                       ("x and y", first[:, 0], first[:, 1]), ("one update and the next", one, two)):
        need(abs(np.corrcoef(a, b)[0, 1]) * math.sqrt(len(a)) < 4.5, f"{name} depend on each other")
    need(abs(one[0] - two[0]) > 1e-3, "every update draws the same random numbers")


@criterion("E2.K2", "the live position is that of the document and of the program, with the same random numbers")
def live_position():
    from lorasim.device_map import parse_device_map
    from lorasim.live_position import LivePosition
    with tempfile.TemporaryDirectory(dir=TEMP) as folder:
        folder = pathlib.Path(folder)
        site = make_site(width=100.0, height=60.0)[0]
        good = map_of(folder, site)

        # The worked example of the document
        nx, ny = 101, 51
        grids = [[0] * (4 * nx * ny) for _ in range(2)]
        for c, values in {1209: (-66.25, -57, -72, 12, 7.5, 11), 2054: (-63, -64.5, -70, 9, 8, 10)}.items():
            for s in range(3):
                grids[0][s * nx * ny + c], grids[1][s * nx * ny + c] = int(values[s] * 100), int(values[3 + s] * 100)
        fields = map_fields(good) | dict(
            nx=nx, ny=ny, size=132 + 16 * nx * ny, width=100.0, height=50.0, sx1=0.0, sy1=0.0, sx2=100.0, sy2=0.0,
            sx3=0.0, sy3=50.0, sx4=100.0, sy4=50.0, usable=7, correlation=20.0, noise=6.0, leg=50.0, frames=2,
            period=2000)
        example = with_crc(MAP_HEADER.pack(*(fields[f] for f in MAP_FIELDS)) + struct.pack(f"<{4 * nx * ny}h",
                           *grids[0]) + struct.pack(f"<{4 * nx * ny}H", *grids[1]))
        half = folder / "numbers.bin"
        dump = folder / "dump.bin"
        start = [[30, 20, 0, 1, 0.2, 2, 3, 0, 1, -2, 0.5, 0, 3, 4, 5, 0],
                 [98.5, 10, 0, 1.5, -0.3, -1, 5, -0.5, 0, 1, -1, 0, 2, 3, 4, 0]]
        # In the order of the document: Z Z U and Z Z for particle 1; Z Z U, U U U U U and Z Z for particle 2.
        half.write_bytes(struct.pack("<15f", 0, 0, .5, 0, 0, 0, 0, .5, .5, .5, .5, .5, .5, 0, 0))
        (folder / "particles.bin").write_bytes(b"".join(struct.pack("<16f", *p) for p in start))
        given = "--numbers", half, "--particles", folder / "particles.bin", "--dump", dump
        update = [[-60.5, -62.0, None, -70.0]]
        got, heard = positions(folder, example, update, *given)
        need(heard == [2], f"the worked example: {heard} stations heard instead of 2")
        same_places(got, [(56.7853, 16.6488)], 0.001, "the worked example")
        left = [struct.unpack_from("<16f", dump.read_bytes(), 64 * i) for i in range(2)]
        want = [[34, 20, 0, 1, 0.2, 2, 3, 0, 1.9604, -1.8741, 0.4094, 0, 2.7207, 2.8194, 6.6484],
                [98.0843, 10.5747, 2.8501, 1, -0.3, -1, 5, -0.5947, 0.9033, 0.4384, -0.9652, 0, 1.8548, 2.1324,
                 4.4793]]
        for i, (a, b) in enumerate(zip(left, want, strict=True), 1):
            need(all(abs(x - y) < 0.001 for x, y in zip(a, b, strict=False)), f"particle {i} is {a} instead of {b}")
        half.write_bytes(half.read_bytes()[:-4])
        need(fw("position", folder / f"map-{hashlib.sha256(example).hexdigest()[:12]}.bin", *given,
                data=b"-60.5 -62.0 - -70.0\n", ok=False).returncode == 1, "missing random numbers are not noticed")

        # Step 5 of the document: five particles that stand still, no station heard
        five = [[10 * i, 10, 0, 0, 0, i, 1, math.log(w) if w else -500, *[0] * 8] for i, w in
                enumerate((0.1, 1, 0, 0.3, 0.1), 1)]
        (folder / "particles.bin").write_bytes(b"".join(struct.pack("<16f", *p) for p in five))
        jitter = [0, 0, 0, 1, 0, 0, 0, -15, 0, 0, 0, 1, 0, 0, 0]  # offset, half and turn of every particle
        half.write_bytes(struct.pack("<21f", *[.5] * 6, *jitter))
        got, heard = positions(folder, example, [[None] * 4], *given)
        need(heard == [0], "without a frame a station counts as heard")
        same_places(got, [(sum(10 * i * w for i, w in enumerate((0.1, 1, 0, 0.3, 0.1), 1)) / 1.5, 10)], 0.001,
                    "the example of step 5")
        left = [struct.unpack_from("<16f", dump.read_bytes(), 64 * i) for i in range(5)]
        want = [(20, 0, 2, 1, 0), (20, 0, 2.1, 1, 0), (20, 0, 2, 0.5, 0), (40, 0.02, 4, 1, 0), (20, 0, 2, 1, 0)]
        for i, (p, w) in enumerate(zip(left, want, strict=True), 1):
            mine = p[0], p[4], p[5], p[6], p[7]
            need(all(abs(a - b) < 1e-4 for a, b in zip(mine, w, strict=True)),
                 f"step 5: particle {i} has x, turn, offset, half, logw = {mine} instead of {w}")

        # Whole walks against the reference and against the program, all with the same numbers
        def compare(case):
            name, raw, updates = case
            tape = Tape(name)
            reference = Reference(raw, tape)
            rng = random.Random(f"{name} rssi")
            m = map_fields(raw)
            x, y, frames = m["width"] / 3, m["height"] / 3, []
            for k in range(updates):
                x = min(max(x + rng.uniform(-3, 5), 0), m["width"])
                y = min(max(y + rng.uniform(-3, 4), 0), m["height"])
                c = round(y / m["height"] * (m["ny"] - 1)) * m["nx"] + round(x / m["width"] * (m["nx"] - 1))
                silent = k in (0, 7, 8, 9) and "silent" in name
                frames.append([None if silent or rng.random() < 0.15 else
                               round(2 * reference.rssi[s * reference.cells + c] / 100 + rng.gauss(0, 6)) / 2
                               for s in range(4)])
            want = [reference.update(one) for one in frames]
            numbers = tape.save(folder / f"{name}.bin")
            got, heard = positions(folder, raw, frames, "--numbers", numbers)
            need(heard == [h for _, h in want], f"{name}: the stations heard are {heard[:9]}")
            program = LivePosition(parse_device_map(raw), Replay(reference.calls))
            theirs = [program.update([float("nan") if r is None else r for r in one]) for one in frames]
            same_places(theirs, [p for p, _ in want], 0.01, f"the check itself is wrong, {name}: the program")
            same_places(got, theirs, 0.01, f"{name}, against the program")

        parallel(compare, [
            ("plainer", map_with(good, particles=300), 40), ("silent", map_with(good, particles=200), 40),
            ("refreshed", map_with(good, particles=200, flags=1, offset=2.5, offset_sd=1.0, body1=8.0, body2=2.0), 30),
            ("small loss", map_with(good, particles=200, flags=1, body1=1.0, body2=4.0), 30),
            ("long updates", map_with(good, particles=100, period=12_000), 25),
            ("very long updates", map_with(good, particles=100, period=100_000, frames=4), 6),
            ("two stations", map_with(good, particles=200, usable=0b1010), 30),
            ("brief legs", map_with(good, particles=200, leg=3.0, frames=3), 30),
            ("grid", grid_map(good, 100, 100, particles=150), 30)])

        # Numbers that break the calculation: no position, no crash; the largest map is calculated
        broken = map_with(good, noise=1e-38, correlation=1e-38, offset=3e38, offset_sd=3e38)
        got, _ = positions(folder, broken, [[-60.0] * 4] * 3)
        need(all(p is None or all(math.isfinite(v) for v in p) for p in got), "a position that is not a number")
        need(None in got, "absurd numbers in the map still give a position")
        got, _ = positions(folder, grid_map(good, 100, 100, particles=10_000), [[-60.0, -70.0, None, -80.0]] * 5)
        need(all(p and 0 <= p[0] <= 100 and 0 <= p[1] <= 60 for p in got), "the largest map")
        same = [positions(folder, good, [[-60.0, -70.0, -65.0, -80.0]] * 5, "--seed", s)[0] for s in (1, 1, 2)]
        need(same[0] == same[1] != same[2], "--seed does not choose the random numbers")
        own_numbers(folder, good)


@criterion("E2.K3", "on whole walks the live position is as good as the program's, also with a refresh walk", slow=True)
def as_good():
    from lorasim.device_map import make_device_map, refresh_walk
    from lorasim.routes import make_lines, make_route
    from lorasim.virtual_receiver import save_walk, simulate_walk
    from lorasim.walk_recordings import read_walk
    with tempfile.TemporaryDirectory(dir=TEMP) as folder:
        folder = pathlib.Path(folder)

        def walked(site, route, number, settings):
            path = folder / f"{site.id}-{number}-{settings.seed}.csv"
            save_walk(site, simulate_walk(site, route, settings, number), path)
            return read_walk(path, site)

        cases = []
        for seed, options in enumerate(({}, {"spacing": 20.0}, FAST), 1):
            site = make_site(f"site {seed}", width=100.0, height=100.0, **options)[0]
            settings = dataclasses.replace(site.settings, seed=seed, body_loss_db=6.0, rssi_offset_db=3.0,
                                           time_sigma_db=1.0)
            scan_read = scanned(folder, site, seed, body_loss_db=6.0)
            line = refresh_walk(scan_read, walked(site, make_lines(site, 20.0), 50, settings))
            for i, refresh in enumerate((None, line)):
                route = make_route(site, [(5, 5), (95, 10), (90, 90), (50, 50), (10, 90), (5, 50), (60, 20)])
                walk = walked(site, route, i, settings)
                cases.append((f"site {seed}{', refreshed' if refresh else ''}",
                              make_device_map(site, scan_read, refresh), walk.rssi, walk.known, walk.time_s))

        def mine(job):
            (_, raw, rssi, known, time_s), seed = job
            updates = [[None if math.isnan(r) else float(r) for r in one] for one in rssi]
            return walk_error(positions(folder, raw, updates, "--seed", seed)[0], known, time_s)

        # Many runs, because chance moves the mean error of a single one by more than a metre.
        ours = parallel(mine, [(case, 100 + i) for case in cases for i in range(60)])
        with concurrent.futures.ProcessPoolExecutor(WORKERS, multiprocessing.get_context("fork")) as pool:
            theirs = list(pool.map(program_error, [(*case[1:], i) for case in cases for i in range(20)]))
        more = []
        for i, (name, *_) in enumerate(cases):
            a, b = ours[60 * i:60 * (i + 1)], theirs[20 * i:20 * (i + 1)]
            spread = math.sqrt(variance(a) / len(a) + variance(b) / len(b))
            more.append(fmean(a) - fmean(b))
            need(more[-1] <= max(0.4, 5 * spread),
                 f"{name}: mean error {fmean(a):.2f} m, that of the program {fmean(b):.2f} m")
        need(fmean(more) <= 0.3, f"on average the error is {fmean(more):.2f} m larger than that of the program")


def walk_error(places, known, time_s):
    """The mean distance in m from the known positions, without the first minute."""
    import numpy as np
    places = np.array([(np.nan, np.nan) if p is None else p for p in places])
    return float(np.nanmean(np.hypot(*(places - known).T)[time_s > 60]))


def program_error(job):
    import numpy as np

    from lorasim.device_map import parse_device_map
    from lorasim.virtual_receiver import live_positions
    raw, rssi, known, time_s, seed = job
    return walk_error(live_positions(parse_device_map(raw), rssi, np.random.default_rng([seed, 5])), known, time_s)


# Recording a walk

SLOW_SITE = {"sf": 8, "sub_band": "869.4-869.65"}  # a period of 722 ms, 3 frames in an update


def random_walk(site, rng, route, with_map=True, usable=(1, 2, 3, 4), jumps=0, frames=None):
    """(events, Follower, ppm) of one or two walks with everything that happens outdoors. `frames`: of an update."""
    ppm = rng.choice([-40, 0, 40, 100])
    period = site.period_ms * 1000
    cycles = rng.randrange(30, 60) * (1 if site.frames_per_update == 1 else 2)
    events, t = [], rng.randrange(1000, 3 * period)
    parts = sorted(rng.sample(range(5, cycles - 5), jumps)) + [cycles]
    done = 0
    for part in parts:
        air = Air(site, rng, t, loss=rng.choice([0, 0.1, 0.4]))
        if rng.random() < 0.3:
            air.counter = 2 ** 32 - rng.randrange(1, 20)
        gone = rng.sample([1, 2, 3, 4], rng.choice([0, 0, 1]))
        quiet_from = rng.randrange(part - done)
        silent = range(quiet_from, quiet_from + rng.randrange(0, 12)) if rng.random() < 0.6 else ()
        events += [e for k in range(part - done) if k not in silent for e in air.frames([k], gone)]
        t = air.begin(part - done) + rng.randrange(0, 3 * period)
        done = part
    over = t
    for _ in range(rng.randrange(6)):
        s, at = rng.randrange(1, 5), rng.randrange(over)
        text = frame_hex(site, s, rng.randrange(5000))
        events.append((at, rng.choice([f"damaged {text} 90 20", "frame {} 90 20".format(
            ("00000000" if rng.random() < 0.5 else "FFFFFFFF") + text[8:]),
            f"frame {text[:8]}{rng.choice(['00', '05', 'FF'])}{text[10:]} 90 20", f"frame {text[:-2]} 90 20",
            f"frame {text}00 90 20"])))
    if rng.random() < 0.5:  # the same frame arrives twice
        at, text = rng.choice([e for e in events if e[1].startswith("frame " + site.id.upper())])
        events.append((at + 7, text))
    begin = rng.randrange(over // 4)
    ends = rng.randrange(over * 3 // 4, over)
    names = ["next"] * 8 + ["same"] * 4 + ["skip"] * 2 + ["undo"] * 4 + ["start"]
    events += [(begin, "start"), (ends, "finish"), (over + period, "finish")]
    events += [(rng.randrange(over), rng.choice(names)) for _ in range(25)]
    if rng.random() < 0.4:  # a second walk in the same session
        middle = (begin + ends) // 2
        events += [(middle, "finish"), (middle + rng.randrange(1000, period), "start")]
    times = {}
    for at, text in events:  # one event per moment
        while at in times:
            at += 1
        times[at] = text
    events, model = follow(site, list(times.items()), frames, route, with_map, usable, ppm)
    return events, model, ppm


def judge_session(folder, name, site, events, model, options, raw_map=None, content=None):
    """Plays the session with the seed 7 and compares everything it shows and records with the model."""
    from lorasim.device_map import parse_device_map
    flash = folder / f"{name}.bin"
    fw("format", flash, 1 << 20)
    content = content or {}
    for n, data in content.items():
        fw("put", flash, n, data=data)
    shown, _ = play_walk(flash, events, "--seed", 7, *options)
    got, want = short(shown), model.words
    for i, (a, b) in enumerate(zip([*got, None], [*want, None], strict=False)):
        need(a == b, f"{name}: line {i + 1} is {a!r} instead of {b!r}, after {want[max(0, i - 3):i]}")
    need(len(got) == len(want), f"{name}: {len(got)} lines instead of {len(want)}: {got[-3:]}, {want[-3:]}")
    after = files(flash)
    number = max([int(m[1]) for n in content if (m := re.fullmatch(r"walk-(\d+)\.csv", n))], default=0)
    names = [f"walk-{number + 1 + i:03d}.csv" for i in range(len(model.walks))]
    need(sorted(after) == sorted([*content, *names]), f"{name}: the files are {sorted(after)}")
    need(all(after[n] == content[n] for n in content), f"{name}: another file has changed")
    device_map = raw_map and parse_device_map(raw_map)
    header = header_of(site, device_map.id if raw_map else "none", model.frames)
    live_lines = [w.split(" ") for _, w in shown if w.startswith("position")]
    for i, (file, walk) in enumerate(zip(names, model.walks, strict=True)):
        places = None
        if raw_map and walk["updates"]:
            places = positions(folder, raw_map, walk["updates"], "--seed", 7 + i)[0]
        rows = judge_walk(after[file], site, walk, model, header, f"{name}, {file}", places)
        mine, live_lines = live_lines[:len(walk["live"])], live_lines[len(walk["live"]):]
        need([c[1:] for c in mine] == [[c[3], c[4], c[2]] for c in sorted(rows["live"], key=lambda c: int(c[0]))],
             f"{name}: the positions shown are not those of the live rows")
        heard = any(m is not None for u in walk["updates"] for m in u)
        reading = field_walk(folder, after[file], site, device_map, refused=not heard)
        if reading and walk["end"] is not None:
            counting = []
            for _, event, number_, *_ in walk["presses"]:
                counting = counting[:-1] if event == "undo" else [*counting, number_]
            need([p.number for p in reading.presses] == counting, f"{name}: the program counts other presses")
    return after, names


@criterion("E2.K4", "a walk records every frame, press and position by the rules of its clock; the program reads it")
def walk_records():
    route_points = [(5, 5), (55, 5), (55.5, 20.25), (10, 35), (0, 0), (60, 40)]
    with tempfile.TemporaryDirectory(dir=TEMP) as folder:
        folder = pathlib.Path(folder)
        sites = [make_site(), make_site("fast", **FAST), make_site("long", payload_bytes=12, **SLOW_SITE)]
        need([(s.period_ms, s.frames_per_update) for s, _ in sites] == [(4122, 1), (207, 10), (825, 2)],
             "the check has other periods")
        maps = [map_of(folder, s) for s, _ in sites]

        def one(case):
            i, with_map, with_route, jumps = case
            rng = random.Random(f"walk {case}")
            (site, plan), raw_map = sites[i % 3], maps[i % 3]
            usable = (1, 2, 3, 4)
            if i % 4 == 1:
                raw_map, usable = map_with(raw_map, usable=0b0101), (1, 3)
            raw_map, frames = map_with(raw_map, particles=100), None
            if with_map and i % 6 in (2, 3):  # the map decides, not the period and not the plan
                frames = site.frames_per_update + 1
                raw_map = map_with(raw_map, frames=frames)
                plan = re.sub(rb"#period,\d+", b"#period,5000", plan)
            route, places = route_of(site, route_points)
            content = {"plan.csv": plan, "map.bin": raw_map, "Refresh route.csv": route}
            if i % 2:
                content |= {"walk-007.csv": b"old", "walk-2.csv": b"older", "scan-012.csv": SCAN}
            events, model, ppm = random_walk(site, rng, places if with_route else None, with_map, usable, jumps,
                                             frames)
            options = ["--ppm", ppm, *(["--map", "map.bin"] if with_map else []),
                       *(["--plan", "plan.csv"] if not with_map or i % 3 else []),
                       *(["--route", "Refresh route.csv"] if with_route else [])]
            judge_session(folder, f"walk{i}", site, events, model, options, raw_map if with_map else None, content)

        parallel(one, [(i, i % 5 != 0, i % 7 != 0, i % 4) for i in range(60)])

        # The example of the document: cycle 10 has lasted 2780 ms when station 2 appears with a new counter.
        site, plan = sites[0]
        air = Air(site, random.Random(3), 1_000_000, 700, loss=0)
        events = [*air.frames(range(8)), (air.begin(0) + 2_000_000, "start")]
        zero = air.begin(1)
        jump = zero + (41_220 + 2780) * 1000
        events += [(jump, f"frame {frame_hex(site, 2, 0)} 100 20"),
                   (jump + 2 * 4_122_000, f"frame {frame_hex(site, 2, 2)} 101 20"),
                   (jump + 3 * 4_122_000, "finish")]
        events, model = follow(site, events, with_map=False)
        need(events[-1][1] == "finish" and (11, 2) in model.walks[0]["frames"], "the check has another example")
        after, names = judge_session(folder, "jump", site, events, model, ["--plan", "plan.csv"], None,
                                     {"plan.csv": plan})
        need(b"\n46887,frame,2,,," in after[names[0]], "the example of the jump: not 46,887 ms")

        # A frame sets the clock back by 41 ms between two presses: no press stands before the one made earlier.
        route, places = route_of(site, route_points)
        air = Air(site, random.Random(4), 5_000_000, 10, loss=0)
        turn = air.begin(104) + 515_250
        events = [*air.frames(range(4)), (air.begin(0) + 2_000_000, "start"), (turn - 5000, "next"),
                  *air.frames([104], (2, 3, 4)), (turn + 5000, "next"), (turn + 9000, "undo"),
                  (turn + 1_000_000, "finish")]
        flash = new_flash(folder, 256 * 1024, {"plan.csv": plan, "route.csv": route})
        play_walk(flash, events, "--plan", "plan.csv", "--route", "route.csv", "--ppm", 100)
        raw = walks_of(flash)["walk-001.csv"]
        rows = rows_of(raw, header_of(site, "none", 1), "a clock set back")
        at = 103 * 4122 + 510 + (turn - air.begin(3) - 3_606_750) / 1e7  # 0.1 ms too much in every second
        need([c[1:3] for c in rows["press"]] == [["point", "1"], ["point", "2"], ["undo", "2"]]
             and abs(int(rows["press"][0][0]) - at) <= 3 and len({c[0] for c in rows["press"]}) == 1,
             f"a clock set back between presses: {rows['press']}, all should stand at {at:.0f} ms")
        need(rows["frame"][-1][0] == str(103 * 4122 + 515), f"a clock set back: the frame is {rows['frame'][-1]}")
        field_walk(folder, raw, site)

        # Long silence: the clock of the receiver is almost a turn off when the next frame comes.
        def silence(case):
            ppm, frames, before = case  # `before`: these stations are silent in the last cycle before the silence ends
            site = sites[1][0]
            raw_map = map_with(maps[1], particles=100, frames=frames)
            route, places = route_of(site, [(i % 50, 10 + 5 * (i % 2)) for i in range(60)])
            rng = random.Random(f"silence {case}")
            air = Air(site, rng, 500_000, loss=0)
            events, k = [*air.frames(range(12)), (air.begin(1) + air.period // 2, "start")], 12
            for _ in range(6):
                k += 4000 + rng.randrange(20)
                events += [*air.frames([k - 1], before), *air.frames(range(k, k + 7)),
                           (air.begin(k) - 45_000, "same"), (air.begin(k) - 12_000, "same")]
                events += [(air.begin(k) + air.period * share // 100 + rng.randrange(900), what)
                           for share, what in ((5, "next"), (20, "next"), (48, "same"), (80, "undo"))]
                k += 7
            events.append((air.begin(k - 1) + air.period * 9 // 10, "finish"))
            events, model = follow(site, events, frames, places, ppm=ppm)
            judge_session(folder, f"silence{ppm}{frames}{len(before)}", site, events, model,
                          ["--ppm", ppm, "--map", "map.bin", "--route", "route.csv"], raw_map,
                          {"map.bin": raw_map, "route.csv": route})

        parallel(silence, [(60, 1, (1, 2, 3)), (-60, 1, (1, 2, 3)), (60, 2, (1, 2, 3)), (-60, 3, (1, 2, 3)),
                           (-60, 1, (1, 2, 3, 4)), (-60, 2, (1, 2, 3, 4))])

        # F without a map: 2000 / period, a half to the even number
        for period, frames in ((4122, 1), (1000, 2), (800, 2), (445, 4), (1333, 2), (1334, 1), (207, 10), (571, 4)):
            other = re.sub(rb"#period,\d+", b"#period,%d" % period, plan)
            flash = new_flash(folder, 256 * 1024, {"plan.csv": other})
            play_walk(flash, [(1_000_000, f"frame {frame_hex(site, 1, 5)} 90 20"), (1_001_000, "start"),
                              (1_000_000 + 4 * period * 1000, "finish")], "--plan", "plan.csv")
            need(walks_of(flash)["walk-001.csv"].decode().splitlines()[3:5] == [f"#period,{period}",
                                                                              f"#update,{frames}"],
                 f"without a map, a period of {period} ms does not give {frames} frames in an update")

        # Stations of another site only
        rng = random.Random(8)
        far = make_site("far", width=80.0)[0]
        near = Air(site, rng, 500_000, loss=0)
        strange = Air(far, rng, 900_000, loss=0)
        flash = new_flash(folder, 256 * 1024, {"map.bin": maps[0]})
        for frames, expected in ((strange.frames(range(12)), 1), (near.frames(range(12)), 0), ([], 0),
                                 ([*strange.frames(range(12)), *near.frames(range(12))], 0)):
            events = sorted([*frames, (strange.begin(2) + 1_000_000, "start"), (strange.begin(11), "finish")])
            shown, _ = play_walk(flash, events, "--map", "map.bin")
            said = [t for t, w in shown if w == "other site"]
            need(len(said) == expected, f"'other site' is shown {len(said)} times instead of {expected}")
            need(all(t - strange.begin(2) <= 6 * strange.period for t in said), "'other site' comes too late")

        # The recording of a refresh walk corrects the map.
        from lorasim.field_steps import make_map
        from lorasim.routes import make_lines
        from lorasim.virtual_receiver import simulate_walk
        site, plan = make_site("refresh", width=80.0, height=60.0)
        scan_read = scanned(folder, site)
        lines = make_lines(site, 20.0)
        recorded = simulate_walk(site, lines, site.settings, 1)
        air = Air(site, rng, 10_000_000, 40, loss=0)
        events = [(air.begin(-1) + 515_250, f"frame {frame_hex(site, 1, 39)} 90 20"),
                  (air.begin(0) - 2_000_000, "start")]
        pressed = set()
        for row in recorded.rows:
            ms, event, number, _, _, rssi, snr = row.split(",")
            if event == "frame":
                n, s = int(ms) // site.period_ms, int(number)
                events.append((air.begin(n) + (2 * s - 1) * air.period // QUARTERS,
                               f"frame {frame_hex(site, s, 40 + n)} {round(-2 * float(rssi))} {round(4 * float(snr))}"))
            else:
                at = air.begin(0) + int(ms) * 1000 + (20_137 if event == "point" else 40_137)
                events.append((at, "finish" if event == "end" else "same" if number in pressed else "next"))
                pressed.add(number)
        events.sort(key=lambda e: e[0])
        flash = new_flash(folder, 1 << 20, {"plan.csv": plan, "lines.csv": route_of(site, lines.points)[0]})
        play_walk(flash, events, "--plan", "plan.csv", "--route", "lines.csv")
        reading = field_walk(folder, walks_of(flash)["walk-001.csv"], site)
        need(len(reading.points_pressed) == len(lines.points), "the refresh walk lacks checkpoints")
        need(make_map(site, scan_read, reading).device_map.refreshed, "the refresh walk does not correct the map")


@criterion("E2.K5", "receiving goes on while the position is calculated and the flash written; rows are safe in time")
def walk_stalls():
    with tempfile.TemporaryDirectory(dir=TEMP) as folder:
        folder = pathlib.Path(folder)
        sites = {"fast": make_site("fast", **FAST), "normal": make_site(), "slow": make_site("slow", **SLOW_SITE)}
        maps = {n: map_with(map_of(folder, s), particles=100) for n, (s, _) in sites.items()}
        points = [(i % 50, 10 + 5 * (i % 2)) for i in range(400)]

        def world(name, rng, updates):
            """Frames in every turn, and presses at any moment of a cycle but close to its borders."""
            site = sites[name][0]
            air = Air(site, rng, loss=0)
            cycles = updates * site.frames_per_update + 6
            events = [*air.frames(range(cycles)), (air.begin(1) + air.period // 2, "start")]
            presses = [(air.begin(k) + rng.randrange(air.period // 10, air.period * 9 // 10),
                        rng.choice(["next", "next", "same", "undo"]))
                       for k in rng.sample(range(6, cycles - 2), min(40, cycles - 8))]
            events += presses
            return site, air, sorted(events), cycles

        def whole(case):
            name, erase, program, share, others = case
            rng = random.Random(f"stall {case}")
            site, air, events, cycles = world(name, rng, 60)
            update = air.period * site.frames_per_update
            events.append((air.begin(cycles - 1) + air.period // 2, "finish"))
            route, places = route_of(site, points)
            content = {"map.bin": maps[name], "route.csv": route,
                       **{f"walk-{i:03d}.csv": b"x" * 5000 for i in range(others)}}
            flash = folder / f"{name}{erase}{others}.bin"
            fw("format", flash, 7_012_352)
            for n, data in content.items():
                fw("put", flash, n, data=data)
            calculate = int(update * share) // 1000
            shown, _ = play_walk(flash, events, "--map", "map.bin", "--route", "route.csv", "--erase", erase,
                                 "--program", program, "--calculate", calculate)
            what = f"{name}, {erase} ms per erase, {calculate} ms per calculation"
            begins = [t for t, w in shown if w == "begin"]
            need(len(begins) == 1, f"{what}: {len(begins)} times 'begin'")
            k0 = round((begins[0] - air.start) / air.period)
            need(abs(begins[0] - air.begin(k0)) < 60_000, f"{what}: 'begin' does not stand at the border of a cycle")
            need(begins[0] - (air.begin(1) + air.period // 2) <= max(2.2 * air.period, 1_200_000),
                 f"{what}: cycle 0 begins {(begins[0] - air.begin(1)) / 1000} ms after the press")
            # The model with the cycle 0 of the receiver: the header is safe at the last moment before it.
            kept = [e if e[1] != "start" else (air.begin(k0) - air.period // 2, "start") for e in events]
            _, model = follow(site, kept, route=places)
            after = files(flash)
            raw = after[f"walk-{others if others else 1:03d}.csv"]
            header = header_of(site, map_with_id(maps[name]), site.frames_per_update)
            walk = model.walks[0]
            judge_walk(raw, site, walk, model, header, what, slack=8)
            need(all(after[n] == content[n] for n in content), f"{what}: another file has changed")
            field_walk(folder, raw, site)
            ends = [air.begin(k0) + (u + 1) * update for *_, u in walk["live"]]
            lines = [t for t, w in shown if w.startswith("position")]
            need(len(lines) == len(ends), f"{what}: {len(lines)} positions instead of {len(ends)}")
            allowed = 5 if erase == 0 else 8 * erase + 100
            for t, end in zip(lines, ends, strict=True):
                late = (t - end) / 1000 - calculate
                need(-5 <= late <= allowed, f"{what}: a position comes {late} ms late")
            # Every press is answered at once, also while a position is calculated.
            presses = [t for t, w in events if w in ("next", "same", "undo")]
            answers = [t for t, w in shown if re.match("pressed|undone|refused", w)
                       or w == "route finished"]
            need(len(answers) == len(presses), f"{what}: {len(answers)} answers to {len(presses)} presses")
            for press, answer in zip(presses, answers, strict=True):
                need(0 <= answer - press <= allowed * 1000,
                     f"{what}: a press is answered after {(answer - press) / 1000} ms")

        parallel(whole, [("fast", 45, 1, 0.9, 1), ("fast", 0, 0, 0.9, 0), ("fast", 45, 1, 0.3, 40),
                         ("normal", 45, 1, 0.9, 1), ("normal", 400, 3, 0.5, 1), ("slow", 45, 1, 0.9, 40)])

        # The power goes at a chosen moment: what the document wants in the flash by then is there.
        def cut(case):
            name, erase, number = case
            rng = random.Random(f"off {case}")
            site, air, events, cycles = world(name, rng, 14)
            site_route, places = route_of(site, points)
            update, frames = air.period * site.frames_per_update, site.frames_per_update
            flash = folder / f"off{name}{erase}{number}.bin"
            fw("format", flash, 7_012_352 if erase else 256 * 1024)
            for n, data in (("map.bin", maps[name]), ("route.csv", site_route)):
                fw("put", flash, n, data=data)
            k0 = 2
            slack = 250_000 if erase else 5000
            u = rng.randrange(1, 12)
            off = air.begin(k0) + (u + 1) * update + slack + 1
            if number == 0:
                off = air.begin(k0) + 5001 if not erase else off
            events = [e for e in events if e[0] < off]
            options = ("--map", "map.bin", "--route", "route.csv", "--erase", erase, "--program", erase // 45,
                       "--calculate", update * 9 // 10_000)
            shown, code = play_walk(flash, [*events, (off, "off")], *options, ok=False)
            need(code == 3, f"'off' ends with the exit code {code}")
            begun = next((t for t, w in shown if w == "begin"), None)
            if begun is None:
                need(erase, "the walk has not begun in the next cycle")
                return
            k0 = round((begun - air.start) / air.period)
            _, model = follow(site, [e if e[1] != "start" else (air.begin(k0) - air.period // 2, "start") for e in
                                     events], route=places)
            what = f"power off {name} {number}, {erase} ms per erase"
            found = walks_of(flash)
            need(list(found) == ["walk-001.csv"], f"{what}: 'begin' was shown, but the files are {sorted(found)}")
            raw = found["walk-001.csv"]
            rows = rows_of(raw, header_of(site, map_with_id(maps[name]), frames), what)
            over = (off - slack - air.begin(k0)) // update  # updates that ended before the time allowed for storing
            walk = model.walks[0]
            got = {(int(c[0]) // site.period_ms, int(c[2])) for c in rows["frame"]}
            want = {x for x in walk["frames"] if x[0] < over * frames}
            need(want <= got <= set(walk["frames"]), f"{what}: {len(want - got)} frames were not safe in time")
            must = [p[1:3] for p in walk["presses"] if p[0] < over * frames * site.period_ms]
            have = [(c[1], int(c[2])) for c in rows["press"]]
            need(have[:len(must)] == must, f"{what}: a press was not safe in time")
            need(have == [p[1:3] for p in walk["presses"]][:len(have)], f"{what}: other presses than were made")
            live = {int(c[0]) for c in rows["live"]}
            need({x[0] for x in walk["live"] if x[2] < over - 1} <= live, f"{what}: a position was not safe in time")
            reading = field_walk(folder, raw, site, end=False, refused=not want)
            need(reading is None or reading.map_id, f"{what}: the map id is gone")

        parallel(cut, [(n, erase, i) for n in sites for erase in (0, 45) for i in range(6)])


def map_with_id(raw):
    """The map id: the checksum at the end of the file."""
    return f"{int.from_bytes(raw[-4:], 'little'):08x}"


@criterion("E2.K6", "after a power cut at any flash operation the walk is whole up to there, and never touched again")
def walk_power_cuts():
    with tempfile.TemporaryDirectory(dir=TEMP) as folder:
        folder = pathlib.Path(folder)
        site, plan = make_site("slow", **SLOW_SITE)
        raw_map = map_with(map_of(folder, site), particles=100)
        route, places = route_of(site, [(5, 5), (55, 5), (55, 35), (5, 35)])
        content = {"plan.csv": plan, "map.bin": raw_map, "route.csv": route, "scan-001.csv": SCAN * 40,
                   "walk-001.csv": b"an old walk\n" * 700, "notes.txt": b"x" * 90}
        base = new_flash(folder, 256 * 1024, content)
        rng = random.Random(11)
        air = Air(site, rng, loss=0.1)
        cycles = 60
        events = [*air.frames(range(cycles)), (air.begin(1) + air.period // 2, "start"),
                  *((quiet(air, k, rng), what) for k, what in
                    ((4, "next"), (15, "next"), (18, "undo"), (22, "next"), (30, "same"), (44, "next"))),
                  (air.begin(cycles - 1) + air.period // 2, "finish")]
        events, model = follow(site, events, route=places)
        options = "--map", "map.bin", "--plan", "plan.csv", "--route", "route.csv", "--seed", 3
        full = folder / "full.bin"
        shutil.copy(base, full)
        text = "".join(f"{t} {what}\n" for t, what in events).encode()
        total = operations("walk", full, *options, data=text)
        whole = files(full)["walk-002.csv"]
        header = header_of(site, map_with_id(raw_map), site.frames_per_update)
        judge_walk(whole, site, model.walks[0], model, header, "the walk without a cut")
        need(total >= 20, f"only {total} flash operations for a walk of 20 updates")
        update = site.period_ms * site.frames_per_update
        zero = air.begin(2)

        def cut(n):
            flash = folder / f"cut{n}.bin"
            shutil.copy(base, flash)
            shown, code = play_walk(flash, events, *options, before=("--cut", n), ok=False)
            need(code == 3, f"cut {n} of {total}: exit code {code}")
            after = files(flash)
            need(all(after.get(name) == data for name, data in content.items()), f"cut {n}: another file has changed")
            need(set(after) - set(content) <= {"walk-002.csv"}, f"cut {n}: the files are {sorted(after)}")
            left = after.get("walk-002.csv")
            said = [w for _, w in shown]
            need(left is not None or "begin" not in said, f"cut {n}: the walk had begun, but its file is missing")
            if left is not None:
                need(whole.startswith(left) and left.startswith(header), f"cut {n}: not the beginning of the walk")
                need("saved" not in said or left == whole, f"cut {n}: 'saved' was shown before the end was safe")
                rows = rows_of(left, header, f"cut {n}")
                last = shown[-1][0] if shown else 0
                safe = (last - 5000 - zero) // (update * 1000)  # these updates had ended well before the cut
                want = [x for x in model.walks[0]["frames"] if x[0] < safe * site.frames_per_update]
                need(len(rows["frame"]) >= len(want), f"cut {n}: {len(want) - len(rows['frame'])} rows were not safe")
            # Switched on again: a new walk with a new file, from checkpoint 1 on.
            shown, _ = play_walk(flash, events, *options)
            now = files(flash)
            new = "walk-003.csv" if left is not None else "walk-002.csv"
            need(left is None or now["walk-002.csv"] == left, f"cut {n}: the walk was changed after power-up")
            need(set(now) == {*after, new}, f"cut {n}: after power-up the files are {sorted(now)}")
            need(now[new] == whole, f"cut {n}: the next walk is not a new one from its beginning")
            flash.unlink()

        parallel(cut, cuts(total, 160))


@criterion("E2.K7", "every walk ends regularly: by the button, when the flash is full, after 24 hours, also too early",
           slow=True)
def walk_ends():
    with tempfile.TemporaryDirectory(dir=TEMP) as folder:
        folder = pathlib.Path(folder)
        site, plan = make_site()
        fast, fast_plan = make_site("fast", **FAST)
        raw_map, fast_map = (map_with(map_of(folder, s), particles=100) for s in (site, fast))
        route, places = route_of(site, [(5, 5), (55, 5), (55, 35), (5, 35)])
        rng = random.Random(5)

        # A full flash
        def fill(case):
            name, one, its_map, size, junk = case
            rng = random.Random(f"full {case[0]}")
            content = {"map.bin": its_map, "scan-001.csv": SCAN * 60, "walk-004.csv": b"old\n" * 100}
            (folder / name).mkdir()
            flash = new_flash(folder / name, size, content)
            while junk:  # as much of it as the flash takes
                if fw("put", flash, "junk", data=junk, ok=False).returncode == 0:
                    content["junk"] = junk
                    break
                junk = junk[:-1024]
            air = Air(one, rng, loss=0)
            cycles = (size - len(junk) - len(its_map)) // 80
            events = [*air.frames(range(cycles)), (air.begin(1) + air.period // 2, "start")]
            shown, _ = play_walk(flash, sorted(events), "--map", "map.bin", timeout=120)
            said = [w for w in short(shown) if not w.startswith("position")]
            after = files(flash)
            need(all(after[n] == content[n] for n in content), f"{name}: another file has changed")
            fits = int(shown[0][1].split()[1])
            if said == ["full"]:
                need(set(after) == set(content), f"{name}: 'full', but there is a new file")
                need(fits == 0, f"{name}: 'fits {fits}', but the walk does not start")
                return "none"
            need(said == ["waiting", "begin", "full", "saved"], f"{name}: shows {said}")
            raw = after["walk-005.csv"]
            header = header_of(one, map_with_id(its_map), one.frames_per_update)
            rows = rows_of(raw, header, name)
            end = int(rows["end"][0][0])
            k0 = 2
            want = {(k - k0, s): (r[0] / -2, r[1] / 4) for (k, s), r in air.heard.items() if k >= k0 and
                    (k - k0) * one.period_ms + (2 * s - 1) * one.period_ms / 8 < end - 2}
            got = {(int(c[0]) // one.period_ms, int(c[2])): (float(c[5]), float(c[6])) for c in rows["frame"]}
            need(want.items() <= got.items(), f"{name}: {len(set(want) - set(got))} frames before the end are missing")
            stop = next(t for t, w in shown if w == "full")
            need(abs((stop - air.begin(k0)) / 1000 - end) <= one.period_ms * one.frames_per_update + 100,
                 f"{name}: 'full' and the end of the walk do not fit together")
            field_walk(folder, raw, one)
            real = end / 1000
            need(fits <= real, f"{name}: 'fits {fits}', but after {real} s the flash was full")
            need(fits >= (0.6 - 12288 / len(raw)) * real, f"{name}: 'fits {fits}', though {real} s fit")
            # Files can still be deleted through the USB disk, and then the next walk begins.
            image = folder / f"{name}.img"
            fw("disk-export", flash, image)
            need(run("mdel", "-i", image, "::/scan-001.csv").returncode == 0, "mdel failed")
            imported(flash, image, "--eject")
            now = files(flash)
            need(now == {n: c for n, c in after.items() if n != "scan-001.csv"}, f"{name}: deleting damages a file")
            return "walk"

        cases = [("normal", site, raw_map, 256 * 1024, b""), ("fast", fast, fast_map, 512 * 1024, b""),
                 ("small", site, raw_map, 192 * 1024, b"x" * 30_000)]
        cases += [(f"nearly{i}", site, raw_map, 256 * 1024, b"x" * (105_000 + 4096 * i)) for i in range(0, 12)]
        results = parallel(fill, cases)
        need(results.count("walk") >= 5 and "none" in results, f"the check fills the flash wrongly: {results}")
        flash = new_flash(folder, 7_012_352, {"map.bin": raw_map})
        fits = int(play_walk(flash, [], "--map", "map.bin")[0][0][1].split()[1])
        need(120_000 <= fits <= 220_000, f"'fits {fits}' on an empty flash, but about 200,000 s fit")
        # As long as there are no more than 100 presses, `fits` holds with them too.
        flash = new_flash(folder, 192 * 1024, {"map.bin": raw_map, "route.csv": route})
        air = Air(site, rng, loss=0)
        events = [*air.frames(range(1500)), (air.begin(1) + air.period // 2, "start"), (quiet(air, 3, rng), "next"),
                  *((quiet(air, k, rng), "same") for k in range(4, 103))]
        shown, _ = play_walk(flash, sorted(events), "--map", "map.bin", "--route", "route.csv", timeout=120)
        need(shown[-2][1] == "full" and shown[-1][1] == "saved", f"with 100 presses: {shown[-2:]}")
        raw = walks_of(flash)["walk-001.csv"]
        need(raw.count(b",point,") == 100, "with 100 presses: some are missing")
        need(int(shown[0][1].split()[1]) <= int(raw.splitlines()[-1].split(b",")[0]) / 1000,
             "with 100 presses the walk is over before the time that 'fits' promised")

        # After 24 hours the receiver ends the walk by itself. The clock runs on when nothing is heard.
        flash = new_flash(folder, 512 * 1024, {"plan.csv": plan, "route.csv": route})
        air = Air(site, rng, loss=0)
        day = 86_400_000_000
        zero = air.begin(2)
        events = [*air.frames(range(30)), (air.begin(1) + air.period // 2, "start"), (quiet(air, 5, rng), "next"),
                  (zero + day - 60_000_000, "next"), (zero + day + 5_000_000, "next"),
                  (zero + day + 9_000_000, "finish")]
        shown, _ = play_walk(flash, events, "--plan", "plan.csv", "--route", "route.csv")
        need(short(shown) == ["waiting", "begin", "checkpoint 1", "pressed 1", "checkpoint 2", "pressed 2",
                              "checkpoint 3", "time over", "saved", "refused", "refused"],
             f"after 24 hours: {short(shown)}")
        raw = walks_of(flash)["walk-001.csv"]
        need(raw.endswith(b"\n86400000,end,,,,,\n"), f"after 24 hours the last row is {raw[-40:]!r}")
        need(abs(next(t for t, w in shown if w == "time over") - zero - day) < 100_000, "24 hours at another time")
        field_walk(folder, raw, site)

        # Too early: before the first station, before cycle 0, before the first update is over
        header = header_of(site, map_with_id(raw_map), 1)
        air = Air(site, rng, 1_000_000, loss=0)
        press = air.begin(3) + 1_000_000
        frames = air.frames(range(8))
        for name, events, want in (
                ("no station", [(press, "start"), (press + 60_000_000, "next"), (press + 90_000_000, "finish")],
                 ["waiting", "refused", "too short", "closed"]),
                ("before cycle 0", [*frames, (press, "start"), (press + 1_000_000, "finish")],
                 ["waiting", "too short", "closed"]),
                ("within the first update", [*frames, (press, "start"), (air.begin(4) + 3_000_000, "finish")],
                 ["waiting", "begin", "checkpoint 1", "too short", "saved"]),
                ("no walk", [*frames, (press, "next"), (press + 1, "finish")], ["refused", "refused"])):
            flash = new_flash(folder, 256 * 1024, {"map.bin": raw_map, "route.csv": route})
            shown, _ = play_walk(flash, sorted(events), "--map", "map.bin", "--route", "route.csv")
            need(short(shown) == want, f"{name}: {short(shown)} instead of {want}")
            found = walks_of(flash)
            if name == "within the first update":
                rows = rows_of(found["walk-001.csv"], header, name)
                need(abs(int(rows["end"][0][0]) - 3000) <= 3 and len(rows["frame"]) == 3 and not rows["live"],
                     f"{name}: {found['walk-001.csv'][-200:]!r}")
            else:
                need(list(found.values()) in ([], [header]) and (found or name == "no walk"),
                     f"{name}: the files are {found}")

        # The calculation that is running is finished and stored before the end.
        flash = new_flash(folder, 256 * 1024, {"map.bin": raw_map})
        finish = air.begin(6) + 1_000_000
        shown, _ = play_walk(flash, sorted([*frames, (press, "start"), (finish, "finish")]), "--map", "map.bin",
                             "--calculate", 3000)
        raw = walks_of(flash)["walk-001.csv"]
        rows = rows_of(raw, header, "a calculation under way")
        need([int(c[0]) for c in rows["live"]] == [4122, 8244], "the live position under way at the end is missing")
        need(abs(int(rows["end"][0][0]) - 9244) <= 3, f"the end has not the time of the button: {rows['end']}")
        need(short(shown)[-2:] == ["position 4", "saved"], f"a calculation under way: {short(shown)[-3:]}")
        need(shown[-1][0] >= air.begin(6) + 3_000_000, "'saved' is shown before the calculation is over")


@criterion("E2.K8", "flashes of the stages 0 and 1 open with every file, and a scan begun there goes on (guard)")
def older_flashes():
    folder = ROOT / "firmware/tests/old-data"
    need({"stage-0", "stage-1"} <= {p.name for p in folder.iterdir()}, "a set of old data is gone")
    with tempfile.TemporaryDirectory(dir=TEMP) as temporary:
        for stage in ("stage-0", "stage-1"):
            flash = pathlib.Path(temporary) / f"{stage}.bin"
            flash.write_bytes(lzma.decompress((folder / stage / "flash.bin.xz").read_bytes()))
            head, *rows = (folder / stage / "expected.txt").read_text().splitlines()
            want = {n: (int(size), digest) for size, digest, n in (r.split(" ", 2) for r in rows)}
            found = {n: (len(c), hashlib.sha256(c).hexdigest()) for n, c in files(flash).items()}
            need(found == {n: v for n, v in want.items() if not n.startswith(".")}, f"{stage}: files {sorted(found)}")
        for plan, following in (("plan.csv", "next 4 1"), ("plan-yard.csv", "next 2 4")):
            shown, _ = scan(flash, [], plan=plan)
            need(following in [w for _, w in shown], f"the scan of {plan} goes on with {shown} instead of {following}")


# --- stage 3 --------------------------------------------------------------------------------------------------------
# A person holds the receiver: looks at the screen, decides, and presses a button. The recordings are compared with
# those of `fwhost scan` and `fwhost walk`, which stages 1 and 2 have judged, with the same frames at the same times.

MENU = ["Scan", "Refresh walk", "Walk", "Information"]
UNPRESSED = 10 ** 15


class Screen:
    """What the receiver shows, from a line of fwhost."""

    def __init__(self, line):
        self.line, items = line, line.split("|")
        need(len(items) >= 5, f"a screen with too few texts: {line!r}")
        self.title, self.volt, *self.texts = items[:-3]
        self.keys = tuple(items[-3:])  # what up, middle and down do
        need(re.fullmatch(r"\d\.\d\dV", self.volt), f"the second text is no voltage: {line!r}")

    def has(self, *texts):
        return all(t in (self.title, *self.texts) for t in texts)

    def get(self, pattern):
        """The groups of the only text of this form, or None."""
        found = [m.groups() for t in self.texts if (m := re.fullmatch(pattern, t))]
        need(len(found) <= 1, f"{len(found)} texts like {pattern!r}: {self.line!r}")
        return found[0] if found else None

    def number(self, name):
        found = self.get(re.escape(name) + r" (\d+)")
        need(found, f"no '{name} N' on the screen {self.line!r}")
        return int(found[0])

    @property
    def measurement(self):
        return self.number("node"), self.number("direction")

    @property
    def chosen(self):
        found = [t[1:-1] for t in self.texts if t.startswith("[") and t.endswith("]")]
        need(len(found) == 1, f"{len(found)} chosen lines: {self.line!r}")
        return found[0]

    @property
    def list(self):
        return [t.strip("[]") for t in self.texts]

    @property
    def is_ready(self):
        return self.title == "SCAN" and self.keys == ("-", "START measuring", "menu")

    @property
    def is_message(self):
        return self.keys == ("-", "ok", "-")

    def says(self, words):
        """A long text, perhaps broken into lines."""
        return words in " ".join((self.title, *self.texts))


class Receiver:
    """The receiver in the hand of a person. `air`: the stations around; `now`: us since power-up."""

    def __init__(self, flash, *options, air=None, rng=None, bounce=True):
        self.process = subprocess.Popen([str(a) for a in (host(), "receiver", flash, *options)], cwd=ROOT,
                                        stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        self.lines, self.rng, self.bounce = queue.Queue(), rng or random.Random(1), bounce
        threading.Thread(target=self._read, daemon=True).start()
        self.now, self.log, self.shown, self.serial = 0, [], [], []
        self.air, self.k, self.coming, self.silent, self.more = air, 0, [], (), []
        self.dark = 1_000_000 if "--chips" in options else 0  # so long the setting up of the real screen may take

    def _read(self):
        for line in self.process.stdout:
            self.lines.put(line.decode())
        self.lines.put(None)

    def _write(self, t, text):
        self.now = max(t, self.now + 1)
        self.log.append((self.now, text))
        try:
            self.process.stdin.write(f"{self.now} {text}\n".encode())
        except OSError:
            self._crashed()

    def _crashed(self):
        self.process.kill()
        with contextlib.suppress(OSError):
            self.process.stdin.close()
        said = self.process.stderr.read().decode(errors="replace")[-300:]
        raise AssertionError(f"the receiver has stopped after {self.log[-3:]}: {said}")

    def _world(self, until):
        while self.air and self.air.begin(self.k) <= until:
            self.coming += self.air.frames([self.k], self.silent)
            self.k += 1
        self.coming = sorted(self.coming + self.more)
        self.more = []
        while self.coming and self.coming[0][0] <= until:
            self._write(*self.coming.pop(0))

    def send(self, t, text):
        self._world(t)
        self._write(t, text)

    def look(self, after=0):
        """What the screen shows `after` us from now."""
        after = max(after, self.dark - self.now)
        self.send(self.now + after, "look")
        try:
            self.process.stdin.flush()
        except OSError:
            self._crashed()
        while True:
            try:
                line = self.lines.get(timeout=60)
            except queue.Empty:
                raise AssertionError(f"no answer for 60 s after {self.log[-3:]}") from None
            if line is None:
                self._crashed()
            t, what, screen = line.rstrip("\n").split(" ", 2)
            if what == "serial":
                self.serial.append(bytes.fromhex(screen))
                continue
            if what == "look":
                need(int(t) == self.now, f"the answer to 'look' is of {t} instead of {self.now}")
                if self.shown:
                    need(self.shown[-1][1].line == screen, f"'look' shows {screen!r}, but the last change was "
                                                           f"{self.shown[-1][1].line!r}")
                return Screen(screen)
            need(what == "screen", f"a line that is no screen: {line!r}")
            need(not self.shown or self.shown[-1][1].line != screen, f"the same screen is printed twice: {line!r}")
            self.shown.append((int(t), Screen(screen)))

    def before(self, t):
        """What the screen showed at that time."""
        return next((s for at, s in reversed(self.shown) if at <= t), None)

    def until(self, condition, within, step=50_000):
        """Looks again and again until the screen is as expected."""
        end = self.now + within
        while True:
            screen = self.look(step)
            if condition(screen):
                return screen
            need(self.now < end, f"after {within / 1e6} s the screen still shows {screen.line!r}")

    def press(self, key, hold=80_000, pause=150_000):
        """Presses a button, whose contact may bounce. The time of the first contact."""
        first = self.now + pause + self.rng.randrange(997)
        self._contact(first, "low", key)
        self._contact(max(self.now + 1, first + hold), "high", key)
        return self.touched

    def _contact(self, t, level, key):
        other = "high" if level == "low" else "low"
        self.send(t, f"{level} {key}")
        if level == "low":
            self.touched = self.now
        for _ in range(self.rng.randrange(4) if self.bounce else 0):
            self.send(self.now + self.rng.randrange(50, 1500), f"{other} {key}")
            self.send(self.now + self.rng.randrange(50, 1500), f"{level} {key}")

    def tap(self, key, answer=100_000):
        """Presses a button; the time of the first contact, and the screen at most 100 ms later (`answer`)."""
        first = self.press(key, hold=min(70_000, answer - 20_000))
        return first, self.look(max(1, first + answer - self.now))

    def pick(self, line):
        """Chooses a line of a list. Returns as `tap`."""
        way = "down"
        for _ in range(80):
            screen = self.look()
            if screen.chosen == line:
                return self.tap("middle")
            if line in screen.list:
                way = "down" if screen.list.index(line) > screen.list.index(screen.chosen) else "up"
            self.tap(way)
            if self.look().chosen == screen.chosen:
                need(line not in screen.list, f"'{way}' does not move in {screen.line!r}")
                way = "up" if way == "down" else "down"
        raise AssertionError(f"no line {line!r} in the list {self.look().line!r}")

    def open(self, line, **files):
        """From the main menu to the screen before a scan or walk. `files`: what to choose, by the word after WHICH."""
        self.since, screen = self.pick(line)
        for _ in range(4):
            if screen.title == "READING" or "READING" in screen.texts:
                screen = self.until(lambda s: "READING" not in (s.title, *s.texts), 20_000_000)
            found = re.fullmatch(r"WHICH (\w+)\?", screen.title)
            if not found:
                return screen
            self.since, screen = self.pick(files[found[1].lower()])
        raise AssertionError(f"the receiver asks again and again: {screen.line!r}")

    def ok(self):
        """Closes a message, after the second in which it ignores every press."""
        self.look(1_100_000)
        return self.tap("middle")[1]

    def off(self):
        self.send(self.now + 10_000, "off")
        return self.close(3)

    def close(self, code=0):
        try:
            self.process.stdin.close()
        except OSError:
            pass
        need(self.process.wait(60) == code, f"exit {self.process.returncode} instead of {code}: "
                                            f"{self.process.stderr.read().decode(errors='replace')[-300:]}")

    def frames(self, since, until=UNPRESSED):
        return [e for e in self.log if since <= e[0] <= until and e[1].split(" ")[0] in ("frame", "damaged")]


def same_files(real, model, what):
    """The recordings of both flashes are the same, apart from the order of the rows of a walk."""
    a, b = files(real), files(model)
    need(sorted(a) == sorted(b), f"{what}: the files are {sorted(a)} instead of {sorted(b)}")
    for name in a:
        if name.startswith("walk-") and a[name] != b[name]:
            x, y = (sorted(c[name].split(b"\n")) for c in (a, b))
            other = sorted(set(x) ^ set(y))
            need(x == y, f"{what}: {name} has other rows than with 'fwhost walk': {other[:4]}")
            need(a[name].split(b"\n")[:6] == b[name].split(b"\n")[:6], f"{what}: the header of {name}")
        else:
            need(a[name] == b[name], f"{what}: {name} is not that of 'fwhost': {a[name][-90:]!r}, {b[name][-90:]!r}")


def signals(rx, site, now):
    """What stands beside every station at that time: a text, or None when it is too close to a change."""
    said = {}
    for s in range(1, 5):
        own = [(t, e.split(" ")) for t, e in rx.frames(rx.since, now)
               if e.startswith(f"frame {site.id.upper()}{s:02X}")]
        if not own:
            said[s] = f"{s} silent"
        elif now - own[-1][0] < 110_000 or abs(now - own[-1][0] - 3 * site.period_ms * 1000) < 110_000:
            said[s] = None
        elif now - own[-1][0] > 3 * site.period_ms * 1000:
            said[s] = f"{s} silent"
        else:
            weak = " !" if int(own[-1][1][1][18:20], 16) * 20 < 3500 else ""
            said[s] = f"{s} {math.floor(int(own[-1][1][2]) / -2)}{weak}"
    return said


def need_signals(rx, site, screen):
    for text in signals(rx, site, rx.now).values():
        need(text is None or text in screen.texts, f"no '{text}' on the screen {screen.line!r}")


@criterion("E3.K1", "one press acts once, at its first contact, on what the screen showed; holding runs through lists")
def buttons():
    with tempfile.TemporaryDirectory(dir=TEMP) as folder:
        folder = pathlib.Path(folder)
        site, plan = make_site(width=20.0, height=10.0, frames=3, **FAST)
        flash = new_flash(folder, 256 * 1024, {"plan.csv": plan})

        # The main menu with a contact that bounces
        rng = random.Random(1)
        rx, at = Receiver(flash, rng=rng), 0
        need(rx.look(200_000).title == "RECEIVER" and rx.look().chosen == "Scan", f"after power-up: {rx.look().line!r}")
        need(rx.look().list[:4] == MENU and rx.look().keys == ("up", "choose", "down"), f"menu: {rx.look().line!r}")
        for _ in range(60):
            key = rng.choice(["up", "down"])
            at = min(at + 1, 3) if key == "down" else max(at - 1, 0)
            rx.press(key, hold=rng.choice([5000, 30_000, 80_000, 300_000]), pause=rng.choice([25_000, 60_000, 200_000]))
            screen = rx.look(max(1, rx.touched + 100_000 - rx.now))
            need(screen.chosen == MENU[at], f"after a press on {key}: {screen.chosen} instead of {MENU[at]}")
        rx.pick("Information")
        rx.press("middle", hold=3_000_000)  # held: no repetition, or the main menu would not stay
        need(rx.look().title == "RECEIVER", f"the middle button held: {rx.look().line!r}")
        rx.off()

        # A button that is held at power-up
        rx = Receiver(flash, bounce=False)
        rx.now = -1  # so that the event is at 0
        rx.send(0, "low middle")
        need(rx.look(2_000_000).title == "RECEIVER", "a button held at power-up acts")
        rx.send(rx.now + 1000, "high middle")
        need(rx.look(200_000).title == "RECEIVER", "letting go of a button acts")
        need(rx.tap("middle")[1].title == "SCAN", "after that the button does not act")
        rx.off()

        # A message ignores every press in its first second.
        rx = Receiver(flash)
        rx.look(500_000)
        rx.send(rx.now + 1000, "battery 3400")
        shown = rx.until(lambda s: s.is_message, 2_000_000, 10_000)
        since = rx.shown[-1][0]
        need(shown.has("BATTERY WEAK"), f"a weak battery: {shown.line!r}")
        while rx.now < since + 700_000:
            need(rx.tap("middle")[1].is_message, f"a message is gone after {rx.now - since} us")
        rx.look(max(1, since + 1_050_000 - rx.now))
        need(rx.tap("middle")[1].title == "RECEIVER", "a message cannot be closed after its first second")
        rx.press("down", hold=1_500_000)
        need(rx.look(100_000).chosen == "Information", f"a button held in the main menu: {rx.look().line!r}")
        rx.off()

        # Pressed while the flash holds everything up: what counts is what the screen showed at that moment.
        def stale(i):
            mine = folder / f"stale{i}"
            mine.mkdir()
            flash = new_flash(mine, 256 * 1024, {"plan.csv": plan})
            rng = random.Random(i)
            rx = Receiver(flash, "--erase", 400, "--program", 20, air=Air(site, rng, loss=0), rng=rng)
            rx.open("Scan")
            rx.until(lambda s: s.keys[1] == "start", 20_000_000)
            rx.look(3 * rx.air.period)
            rx.tap("middle")
            rx.until(lambda s: s.is_ready, 5_000_000)
            rx.press("middle")
            rx.until(lambda s: s.has("STAND STILL"), 5_000_000, 10_000)
            over = rx.shown[-1][0] + site.frames_per_direction * rx.air.period
            t = rx.press("middle", pause=max(1000, over - 150_000 + i * 20_000 - rx.now))
            rx.look(1_500_000)
            showed = rx.before(t)
            begun = [s for at, s in rx.shown if at > t and ("GET READY" in s.texts or "STAND STILL" in s.texts)
                     and s.measurement != (1, 1)]
            need(showed.is_ready or not begun, f"pressed at {t}, when the screen showed {showed.line!r}, and still "
                                               f"{begun and begun[0].line!r} began")
            need(not showed.is_ready or begun, f"pressed at {t} on START, and nothing began")
            rx.off()
        parallel(stale, range(24))

        # 40,000 nodes: the plan opens fast, and holding a button reaches the end.
        big = make_site("big", width=1990.0, height=1990.0, **FAST)[1]
        flash = new_flash(folder, 2 << 20, {"plan.csv": big})
        begun = time.monotonic()
        rx = Receiver(flash)
        screen = rx.open("Scan")
        need(screen.has("nodes 40000", "left 160000"), f"a plan of 40,000 nodes: {screen.line!r}")
        need(time.monotonic() - begun < 20, "opening a plan of 40,000 nodes takes too long")
        rx.tap("middle")
        rx.tap("down")
        screen = rx.pick("Repeat")[1]
        need(screen.title == "REPEAT" and screen.measurement == (1, 1), f"'Repeat' at first shows {screen.line!r}")

        def index(screen):
            node, direction = screen.measurement
            return 4 * (node - 1) + direction - 1
        for expected in (1, 2, 3, 4):
            need(index(rx.tap("down")[1]) == expected, f"one forward: {rx.look().line!r}")
        rx.press("down", hold=450_000)
        need(index(rx.look()) == 5, "a button held for 450 ms repeats already")
        rx.press("down", hold=1_500_000)
        need(8 <= index(rx.look(100_000)) <= 60, f"held for 1.5 s: {index(rx.look()) - 5} steps")
        last = index(rx.look())
        need(index(rx.look(1_000_000)) == last, "after letting go the list still moves")
        rx.press("down", hold=40_000_000)
        need(rx.look(100_000).measurement == (40_000, 4), f"held for 40 s: only at {rx.look().line!r}")
        need(rx.tap("down")[1].measurement == (40_000, 4), "the plan does not end")
        need(rx.tap("up")[1].measurement == (40_000, 3), "one back from the end")
        rx.close()


@criterion("E3.K2", "files are taken or chosen as they should, refused with the reason, and can be compared")
def choosing():
    with tempfile.TemporaryDirectory(dir=TEMP) as folder:
        folder = pathlib.Path(folder)
        site, plan = make_site("garden 2", width=20.0, height=10.0, frames=2)
        yard, yard_plan = make_site("yard", width=30.0, height=10.0, frames=2)
        raw_map = map_with(map_of(folder, site), particles=100)
        route = route_of(site, [(0, 0), (20, 0), (20, 10)])[0]
        lines = route_of(site, [(0, 0), (20, 0), (20, 5), (0, 5), (0, 10), (20, 10)])[0]
        far = route_of(yard, [(0, 0), (30, 0)])[0]
        new_id = f"{map_id(raw_map)}"

        def hold(name, content, size=512 * 1024):
            (folder / name).mkdir()
            return Receiver(new_flash(folder / name, size, content))

        def keys(screen, *want):
            need(screen.keys == want, f"the buttons are {screen.keys} instead of {want}: {screen.line!r}")

        # Nothing there
        rx = hold("empty", {"notes.txt": b"hello\n"})
        for line in MENU[:3]:
            screen = rx.open(line)
            need(screen.is_message and screen.has("NO PLAN"), f"{line} without a plan: {screen.line!r}")
            need(rx.ok().title == "RECEIVER", "after 'NO PLAN' the main menu does not come")
        rx.close()

        # One of each, under other names
        rx = hold("one", {"My plan.txt": plan, "A": raw_map, "B": route, "scan-001.csv": SCAN})
        screen = rx.open("Scan")
        need(screen.title == "SCAN" and screen.has("garden 2", f"site {site.id}", f"nodes {len(site.nodes)}",
                                                   f"left {4 * len(site.nodes)}", "room for all"),
             f"before a scan: {screen.line!r}")
        keys(screen, "back", "start", "-")
        need(rx.tap("up")[1].title == "RECEIVER", "'back' does not lead to the main menu")
        screen = rx.open("Walk")
        need(screen.title == "WALK" and screen.has(f"site {site.id}", f"map {new_id}", "route 3 points")
             and not screen.says("OTHER PERIOD"), f"before a walk: {screen.line!r}")
        keys(screen, "back", "start", "-")
        rx.tap("up")
        screen = rx.open("Refresh walk")
        need(screen.title == "REFRESH WALK" and screen.has(f"site {site.id}", "route 3 points")
             and "map" not in screen.line.lower(), f"before a refresh walk: {screen.line!r}")
        keys(screen, "back", "start", "-")
        rx.tap("up")
        seen, screen = "", rx.pick("Information")[1]
        for _ in range(8):
            need(screen.title == "INFORMATION", f"information: {screen.line!r}")
            keys(screen, "-", "back", "more")
            seen += "|" + "|".join(screen.texts) + "|"
            screen = rx.tap("down")[1]
        for text in (f"nodes {len(site.nodes)}", "recordings 2", *(f"{s} unknown" for s in range(1, 5))):
            need(f"|{text}|" in seen, f"the pages of 'Information' do not show {text!r}: {seen}")
        need(re.search(r"\|free 0\.\d MB\|", seen), f"the pages of 'Information' do not show the free memory: {seen}")
        need(rx.tap("middle")[1].title == "RECEIVER", "'back' from 'Information'")
        rx.close()

        # Several
        content = {"plan.csv": plan, "plan-b.csv": yard_plan, "map.bin": raw_map, "route.csv": route,
                   "refresh.csv": lines, "a very long name of a route.csv": far}
        rx = hold("several", content)
        screen = rx.pick("Scan")[1]
        need(screen.title == "WHICH PLAN?" and sorted(screen.list) == ["Back", "plan-b.csv", "plan.csv"]
             and screen.list[-1] == "Back", f"two plans: {screen.line!r}")
        keys(screen, "up", "choose", "down")
        need(rx.pick("Back")[1].title == "RECEIVER", "'Back' in a list of files")
        screen = rx.open("Scan", plan="plan-b.csv")
        need(screen.has(f"site {yard.id}"), f"the second plan was chosen: {screen.line!r}")
        keys(screen, "back", "start", "other plan")
        screen = rx.tap("down")[1]
        need(screen.title == "WHICH PLAN?" and screen.chosen == "plan-b.csv", f"'other plan': {screen.line!r}")
        screen = rx.pick("plan.csv")[1]
        need(screen.has(f"site {site.id}"), f"the other plan was chosen: {screen.line!r}")
        rx.tap("up")
        need(rx.pick("Scan")[1].chosen == "plan.csv", "the last choice is not offered first")
        rx.pick("Back")
        screen = rx.pick("Walk")[1]
        need(screen.title == "WHICH PLAN?" and screen.chosen == "plan.csv", f"a walk with two plans: {screen.line!r}")
        screen = rx.pick("plan.csv")[1]
        need(screen.title == "WHICH ROUTE?" and screen.list[-2:] == ["no route", "Back"]
             and {"route.csv", "refresh.csv"} < set(screen.list) and len(screen.list) == 5,
             f"three routes: {screen.line!r}")
        short_name = next(t for t in screen.list[:-2] if t not in content)
        need(len(short_name) <= 18 and short_name.startswith("a ver") and short_name.endswith(".csv"),
             f"a long name stands there as {short_name!r}")
        screen = rx.pick(short_name)[1]
        need(screen.is_message and screen.has("ROUTE REFUSED"), f"a route of another site: {screen.line!r}")
        screen = rx.ok()
        need(screen.title == "WHICH ROUTE?", f"after a refused route: {screen.line!r}")
        screen = rx.pick("refresh.csv")[1]
        need(screen.has(f"map {new_id}", "route 6 points"), f"map and route chosen: {screen.line!r}")
        keys(screen, "back", "start", "other files")
        rx.close()

        # Refused: with the reason, and nothing else takes the place
        damaged = raw_map[:200] + bytes([raw_map[200] ^ 1]) + raw_map[201:]
        yard_map = map_with(raw_map, site=int(yard.id, 16))
        for name, one, reason in (("cut", raw_map[:-5], CUT), ("flipped", damaged, DAMAGED),
                                  ("newer", map_with(raw_map, version=99), NEWER),
                                  ("numbers", map_with(raw_map, noise=-1.0), NUMBERS),
                                  ("other site", yard_map, OTHER_SITE)):
            rx = hold(name, {"plan.csv": plan, "map.bin": one, "route.csv": route})
            screen = rx.open("Walk", map="map.bin")
            need(screen.is_message and screen.has("MAP REFUSED") and screen.says(reason) and screen.says("map.bin"),
                 f"{name}: {screen.line!r} instead of {reason!r}")
            screen = rx.ok()
            need(screen.title == "WHICH MAP?" and "no map" in screen.list, f"{name}: then comes {screen.line!r}")
            screen = rx.pick("no map")[1]
            need(screen.has("NO MAP", "route 3 points"), f"{name}: without a map: {screen.line!r}")
            keys(screen, "back", "walk anyway", "other files")
            rx.close()
        rx = hold("two maps", {"map-old.bin": raw_map, "map.bin": damaged, "route.csv": route})
        screen = rx.open("Walk", map="map.bin")
        need(screen.is_message and screen.has("MAP REFUSED"), f"the damaged one of two maps: {screen.line!r}")
        need(rx.ok().title == "WHICH MAP?", "after the damaged one of two maps the list does not come")
        rx.close()
        for name, one in (("cut plan", plan[:-4]), ("plan with a gap", plan.replace(b"\n3,", b"\n4,", 1))):
            rx = hold(name, {"plan.csv": one, "route.csv": route})
            for line in MENU[:3]:
                screen = rx.open(line)
                need(screen.is_message and screen.has("PLAN REFUSED") and screen.says("plan.csv"),
                     f"{name}, {line}: {screen.line!r}")
                need(rx.ok().title == "RECEIVER", f"{name}: the main menu does not come")
            rx.close()

        # Without a route, with another period
        rx = hold("no route", {"plan.csv": plan, "map.bin": raw_map})
        screen = rx.open("Walk")
        need(screen.has("NO ROUTE", f"map {new_id}"), f"without a route: {screen.line!r}")
        keys(screen, "back", "walk anyway", "-")
        rx.tap("up")
        screen = rx.open("Refresh walk")
        need(screen.has("NO ROUTE"), f"refresh walk without a route: {screen.line!r}")
        keys(screen, "back", "walk anyway", "-")
        rx.close()
        other = re.sub(rb"#period,\d+", b"#period,5000", plan)
        rx = hold("period", {"plan.csv": other, "map.bin": raw_map, "route.csv": route})
        screen = rx.open("Walk")
        need(screen.has("OTHER PERIOD"), f"a map with another period than the plan: {screen.line!r}")
        keys(screen, "back", "walk anyway", "-")
        rx.close()

        # What fits is what scan and walk say.
        for name, radio in (("room", {}), ("room fast", FAST)):
            many, many_plan = make_site("many", width=200.0, height=200.0, **radio)
            content = {"plan.csv": many_plan, "route.csv": route_of(many, [(0, 0), (200, 0)])[0]}
            (folder / name).mkdir()
            flash = new_flash(folder / name, 512 * 1024, content)
            copy = folder / name / "copy.bin"
            shutil.copy(flash, copy)
            fits, left = map(int, re.fullmatch(r"fits (\d+) of (\d+)", scan(copy, [])[0][0][1]).groups())
            seconds = int(play_walk(copy, [], "--plan", "plan.csv", "--route", "route.csv")[0][0][1].split(" ")[1])
            need(fits < left and (seconds < 7200) == bool(radio), "the check has another example")
            rx = Receiver(flash)
            screen = rx.open("Scan")
            need(screen.has(f"left {left}", f"ROOM FOR {fits}"), f"a plan too large: {screen.line!r}, not {fits}")
            rx.tap("up")
            screen = rx.open("Refresh walk")
            text = f"room for {seconds // 60} min" if radio else f"room for {seconds // 3600} h"
            need(screen.has(text), f"{text!r} for a walk of {seconds} s: {screen.line!r}")
            rx.close()


def map_id(raw):
    from lorasim.device_map import parse_device_map
    return parse_device_map(raw).id


# A scan by hand

class Scanner:
    """Does a scan by what the screen says, and knows from the document what it has to say."""

    def __init__(self, folder, seed, site, plan, ppm=0, chips=False):
        self.site, self.rng, self.ppm = site, random.Random(f"by hand {seed}"), ppm
        self.more = ["--chips", folder / "chips.txt"] if chips else []
        self.what = f"scan {seed}"
        self.flash = new_flash(folder, 512 * 1024, {"plan.csv": plan})
        self.model = folder / "model.bin"
        shutil.copy(self.flash, self.model)
        self.complete, self.marks, self.latest = set(), set(), None
        self.target = first_open(site, set())
        self.order = every(site)

    def power(self):
        """Switches on, opens the scan."""
        self.rx = Receiver(self.flash, "--ppm", self.ppm, *self.more,
                           air=Air(self.site, self.rng, loss=0.05, damaged=bool(self.more)), rng=self.rng)
        self.rx.look(self.rng.randrange(10_000, 900_000))
        self.enter()

    def enter(self):
        rx = self.rx
        left = len(set(self.order) - self.complete - self.marks)
        screen = rx.open("Scan")
        need(screen.has(f"left {left}"), f"{self.what}: {left} are left, not {screen.line!r}")
        self.commands = []
        rx.look(3 * rx.air.period)
        rx.tap("middle")
        self.target = what_next(files(self.model), self.site, self.marks)
        self.see(rx.look(rx.air.period))

    def leave(self, t, last):
        """The scan is over by `finish` or `off`: `fwhost scan` records the same."""
        scan(self.model, [*self.rx.frames(self.rx.since, t), *self.commands, (t, last)], "--ppm", self.ppm, ok=False)

    def see(self, screen):
        """The screen that waits for the person shows the right measurement."""
        if self.target is None:
            need(screen.has("ALL MEASURED") and screen.keys == ("-", "-", "menu"),
                 f"{self.what}: nothing is left, but {screen.line!r}")
            skipped = [m for m in self.order if m in self.marks - self.complete]
            need(not skipped or screen.number("skipped") == len(skipped), f"{self.what}: skipped {screen.line!r}")
            named = [tuple(map(int, m.groups())) for t in screen.texts
                     if (m := re.fullmatch(r"(\d+) direction (\d)", t))]
            need(named == skipped[:3], f"{self.what}: names {named} as skipped instead of {skipped[:3]}")
            need(len(skipped) <= 3 or screen.has(f"and {len(skipped) - 3} more"), f"{self.what}: {screen.line!r}")
            return
        need(screen.is_ready, f"{self.what}: {screen.line!r} instead of node {self.target}")
        need(screen.measurement == self.target, f"{self.what}: shows {screen.measurement} instead of {self.target}")
        x, y = self.site.nodes[self.target[0] - 1]
        need(screen.has(f"x {x:.1f}", f"y {y:.1f}"), f"{self.what}: node at {x}, {y}: {screen.line!r}")
        need_signals(self.rx, self.site, screen)

    def menu(self, line, running=False):
        """Opens the menu, judges it, and chooses the line. The time of the press."""
        rx = self.rx
        screen = rx.tap("down")[1]
        need(screen.title == "SCAN MENU", f"{self.what}: the menu is {screen.line!r}")
        ahead = first_open(self.site, self.complete | self.marks)
        want = ["Repeat", "Finish scan", "Back"]
        if self.target:
            need(screen.has(f"{self.target[0]} direction {self.target[1]}"), f"{self.what}: menu {screen.line!r}")
            want = ["Skip direction", "Skip whole node", "Repeat", "Finish scan", "Back"]
            if self.target != ahead and not running:
                want.insert(3, "Go to next")
        got = [t for t in screen.list if t in (*want, "Go to next", "Skip direction", "Skip whole node")]
        need(got == want, f"{self.what}: the menu has {got} instead of {want}")
        left = len(set(self.order) - self.complete - self.marks)
        need(running or screen.has(f"left {left}"), f"{self.what}: {left} are left, menu {screen.line!r}")
        return rx.pick(line)

    def measure(self, then):
        """Starts the measurement shown. `then`: what else the person does while it runs. True: the power is off."""
        rx, p = self.rx, self.rx.air.period
        t, screen = rx.tap("middle")
        self.commands.append((t, "start"))
        self.marks.discard(self.target)
        need(screen.measurement == self.target and screen.keys == ("-", "-", "menu")
             and (screen.has("GET READY") or screen.has("STAND STILL")), f"{self.what}: started, {screen.line!r}")
        rx.until(lambda s: s.has("STAND STILL"), 4 * p)
        begun = next(at for at, s in rx.shown if at > t and s.has("STAND STILL"))
        count, first = self.site.frames_per_direction, rx.air.begin(rx.air.next_cycle(begun - 110_000))
        over = first + count * p
        screen = rx.look(p + p // 2)
        cycle = screen.get(r"(\d+) of (\d+)")
        early, late = rx.now - 110_000, rx.now + 5000  # the screen may be that late, the border of a cycle that early
        need(cycle and int(cycle[1]) == count and int(cycle[0]) - 1 in ((early - first) // p, (late - first) // p),
             f"{self.what}: after {(rx.now - first) / p:.1f} cycles the screen says {screen.line!r}")
        heard = [{s for (c, s) in rx.air.heard if first <= rx.air.begin(c) + (2 * s - 1) * p // 8 < t}
                 for t in (early, late)]
        silent = screen.get(r"silent((?: \d)+)")
        said = set(map(int, silent[0].split())) if silent else set()
        need(heard[0] <= {1, 2, 3, 4} - said <= heard[1] and (said or screen.has("all heard")),
             f"{self.what}: heard {heard}, the screen says {screen.line!r}")
        if then == "middle":
            for key in ("middle", "up", "middle"):
                rx.tap(key)
        elif then == "off":
            rx.look(self.rng.randrange(1, max(2, over - rx.now - 20_000)))
            rx.off()
            self.leave(rx.now, "off")
            same_files(self.flash, self.model, self.what)
            self.settle()
            return True
        elif then:
            t, after = self.menu(then, running=True)
            need(t < over - p, "the check needs longer measurements")
            if then == "Finish scan":
                self.finish(after)
                if measurements(files(self.model), self.site)[-1][2]:  # over before the person had confirmed
                    self.complete.add(self.target)
                    self.latest = self.target
                return False
            if then.startswith("Skip"):
                self.skip(t, then)
                self.see(rx.look(p))
                return False
        done = self.target
        self.complete.add(done)
        self.latest = done
        self.target = first_open(self.site, self.complete | self.marks)
        screen = rx.until(lambda s: not s.has("STAND STILL"), over - rx.now + 2 * p)
        need(rx.now > over - p // 2, f"{self.what}: the measurement is over too early")
        self.see(screen)
        return False

    def skip(self, t, line):
        n, d = self.target
        self.commands.append((t, "skip node" if "node" in line else "skip direction"))
        self.marks |= {(n, i) for i in range(1, 5)} if "node" in line else {(n, d)}
        self.target = first_open(self.site, self.complete | self.marks)

    def repeat(self):
        rx = self.rx
        screen = self.menu("Repeat")[1]
        at = self.order.index(self.latest or self.order[0])
        goal = max(0, min(len(self.order) - 1, at + self.rng.randrange(-5, 6)))
        while True:
            m = self.order[at]
            state = "done" if m in self.complete else "skipped" if m in self.marks else "open"
            need(screen.title == "REPEAT" and screen.keys == ("one back", "repeat this", "one forward")
                 and screen.measurement == m, f"{self.what}: 'Repeat' shows {screen.line!r} instead of {m}")
            need([t for t in screen.texts if t in ("done", "skipped", "open")] == [state],
                 f"{self.what}: {m} is {state}, but {screen.line!r}")
            if at == goal:
                break
            step = 1 if goal > at else -1
            at += step
            screen = rx.tap("down" if step > 0 else "up")[1]
        t, screen = rx.tap("middle")
        self.commands.append((t, "repeat {} {}".format(*m)))
        self.target = m
        self.see(rx.look(rx.air.period))

    def finish(self, screen):
        rx = self.rx
        for key in self.rng.choice([(), ("middle",)]):
            screen = rx.tap(key)[1]
        need(screen.title == "FINISH SCAN?" and screen.keys == ("no, go on", "-", "yes, finish"),
             f"{self.what}: 'Finish scan' shows {screen.line!r}")
        t, screen = rx.tap("down")
        need(rx.look(1000).title == "RECEIVER", f"{self.what}: after finishing: {screen.line!r}")
        self.leave(t, "finish")

    def settle(self):
        """What the recordings say after the power was off."""
        self.target = what_next(files(self.model), self.site, self.marks)

    def work(self, steps, sessions):
        """The whole scan, with everything a person may do; at the end nothing is left."""
        self.power()
        while True:
            if self.target is None and steps <= 0:
                break
            steps -= 1
            r = self.rng.random() if steps > 0 else 0
            if self.target is None and r < 0.5:
                self.repeat()
            elif self.target is None or r > 0.96:
                screen = self.menu("Finish scan")[1]
                if self.rng.random() < 0.3:
                    need(self.rx.tap("up")[1].title == "SCAN", f"{self.what}: 'no, go on' does not go on")
                else:
                    self.finish(screen)
                    self.enter()
            elif r > 0.88:
                line = self.rng.choice(["Skip direction", "Skip direction", "Skip whole node"])
                self.skip(self.menu(line)[0], line)
                self.see(self.rx.look(self.rx.air.period))
            elif r > 0.78:
                self.repeat()
                ahead = first_open(self.site, self.complete | self.marks)
                if self.rng.random() < 0.4 and self.target != ahead:
                    t, _ = self.menu("Go to next")
                    if ahead:
                        self.commands.append((t, "repeat {} {}".format(*ahead)))
                    self.target = ahead  # None: nothing is left, and 'ALL MEASURED' comes back
                    self.see(self.rx.look(self.rx.air.period))
            else:
                then = self.rng.choice(["", "", "", "middle", "Back", "Skip direction", "Skip whole node",
                                        "Finish scan", "off"]) if steps > 0 else ""
                was = self.rx
                if then == "off" and sessions <= 0:
                    then = ""
                if self.measure(then):
                    sessions -= 1
                    self.power()
                elif then == "Finish scan":
                    self.enter()
                need(was is self.rx or then == "off", "the check itself is wrong")
        self.repeat()  # shows an older one; 'Go to next' leads back to 'ALL MEASURED'
        self.menu("Go to next")
        self.target = None
        self.see(self.rx.look(self.rx.air.period))
        screen = self.menu("Finish scan")[1]
        self.finish(screen)
        self.rx.close()


@criterion("E3.K3", "a whole scan by hand, by what the screen says, gives the recordings of 'scan'", slow=True)
def scan_by_hand():
    with tempfile.TemporaryDirectory(dir=TEMP) as folder:
        folder = pathlib.Path(folder)

        def one(seed):
            where = folder / f"s{seed}"
            where.mkdir()
            site, plan = make_site(width=20.0, height=10.0, frames=20, **FAST) if seed % 4 else \
                make_site(width=10.0, height=10.0, frames=4)
            person = Scanner(where, seed, site, plan, ppm=[0, 60, -60][seed % 3])
            person.work(30 if seed % 4 else 12, 3)
            same_files(person.flash, person.model, person.what)
            content = files(person.flash)
            done = {tuple(m[:2]) for m in measurements(content, site) if m[2]}
            need(done == person.complete, f"{person.what}: complete are {sorted(done ^ person.complete)[:4]} or not")
            field_scan(where, site, content)

        parallel(one, range(20))

        # Stations silent, foreign ones, and one with a weak battery
        site, plan = make_site(width=20.0, height=10.0, frames=6, **FAST)
        rng = random.Random(3)
        rx = Receiver(new_flash(folder, 256 * 1024, {"plan.csv": plan}), air=Air(site, rng, loss=0), rng=rng)
        rx.silent = (2, 4)
        rx.more = [(700_000 + i * 90_001, f"frame {'00000000' + frame_hex(site, 2, i)[8:]} 90 20") for i in range(60)]
        rx.open("Scan")
        rx.tap("middle")
        screen = rx.look(4 * rx.air.period)
        need_signals(rx, site, screen)
        need(screen.has("2 silent", "4 silent"), f"two stations are silent: {screen.line!r}")
        rx.tap("middle")
        rx.until(lambda s: s.has("STAND STILL"), 4 * rx.air.period)
        screen = rx.look(rx.air.period * 5 // 2)
        need(screen.has("silent 2 4"), f"a measurement with two silent stations: {screen.line!r}")

        # The menu stays when the measurement it names is over meanwhile, and then it skips nothing.
        rx.until(lambda s: s.is_ready, 3_000_000)
        rx.tap("middle")
        rx.until(lambda s: s.has("STAND STILL"), 4 * rx.air.period)
        rx.press("down", hold=1_000_000)
        need(rx.look().chosen == "Skip direction", f"the press that opens the menu moves in it: {rx.look().line!r}")
        screen = rx.look(10 * rx.air.period)
        need(screen.title == "SCAN MENU" and screen.has("1 direction 2"), f"the menu does not stay: {screen.line!r}")
        screen = rx.pick("Skip direction")[1]
        need(screen.is_ready and screen.measurement == (1, 3), f"another measurement is skipped: {screen.line!r}")
        rx.close()


# Walks by hand

class Walker:
    """Walks by what the screen says. `fwhost walk` tells what has to stand in the file and on the screen."""

    def __init__(self, folder, seed, site, content, kind, options=(), places=None, chips=False):
        self.more = ["--chips", folder / "chips.txt"] if chips else []
        self.site, self.rng, self.kind, self.options = site, random.Random(f"walk by hand {seed}"), kind, options
        self.what, self.places = f"{kind} {seed}", places
        self.flash = new_flash(folder, 1 << 20, content)
        self.model = folder / "model.bin"
        shutil.copy(self.flash, self.model)
        self.walks, self.slow = 0, "--erase" in options
        self.answer = 560_000 if self.slow else 100_000

    def power(self, **air):
        self.rx = Receiver(self.flash, *self.options, *self.more, "--seed", 5, air=Air(self.site, self.rng, **air),
                           rng=self.rng)
        self.rx.look(self.rng.randrange(10_000, 900_000))

    def walk(self, steps, names, files_chosen):
        """`names`: the options of `fwhost walk` for the files."""
        rx, p = self.rx, self.rx.air.period
        self.walks += 1
        title = "WALK" if self.kind == "Walk" else "REFRESH"
        screen = rx.open(self.kind, **files_chosen)
        since = rx.since
        rx.look(3 * p)
        t, screen = rx.tap("middle", self.answer)
        commands = [(t, "start")]
        need(screen.title == title and screen.keys[:2] != ("back", "start"), f"{self.what}: started, {screen.line!r}")
        if screen.has("WAITING"):
            need(screen.keys == ("-", "-", "menu"), f"{self.what}: waiting, {screen.line!r}")
        rx.until(lambda s: re.fullmatch(r"\d+:\d\d", s.texts[0] if s.texts else ""), 4 * p + 2_000_000, p // 10)
        total = len(self.places) if self.places else 0
        self.next, self.counting, seen = 1, [], []
        for _ in range(steps):
            rx.look(self.rng.choice([1000, p // 3, p, 3 * p, p * 14 // 10]))
            screen = rx.look()
            self.running(screen, title, total)
            seen.append((rx.now, screen))
            r = self.rng.random()
            if not self.places:
                r = 1
            if r < 0.5 and self.next <= total:
                t, screen = rx.tap("middle", self.answer)
                commands.append((t, "next"))
                self.counting.append(self.next)
                said, self.next = f"pressed {self.next}", self.next + 1
            elif r < 0.6 and self.counting:
                t, screen = rx.tap("up", self.answer)
                commands.append((t, "same"))
                self.counting.append(self.counting[-1])
                said = f"pressed {self.counting[-1]}"
            else:
                screen = rx.tap("down", self.answer)[1]
                want = [*([f"Skip checkpoint {self.next}"] if self.places and self.next <= total else []),
                        *([f"Undo press {self.counting[-1]}"] if self.counting else []), "Finish walk", "Back"]
                got = [x for x in screen.list if x.split(" ")[0] in ("Skip", "Undo", "Finish", "Back")]
                need(screen.title == "WALK MENU" and got == want, f"{self.what}: menu {screen.line!r}, not {want}")
                rx.look(self.rng.choice([1000, p, 2 * p]))  # the receiver goes on behind the menu
                line = self.rng.choice([x for x in want if x != "Finish walk"])
                t, screen = self.pick(line)
                if line == "Back":
                    continue
                if line.startswith("Skip"):
                    commands.append((t, "skip"))
                    said, self.next = f"skipped {self.next}", self.next + 1
                else:
                    commands.append((t, "undo"))
                    said = f"undone {self.counting.pop()}"
                    self.next = self.counting[-1] + 1 if self.counting else 1
            need(screen.has(said), f"{self.what}: no '{said}' on the screen {screen.line!r}")
            self.running(screen, title, total)
        rx.look(p)
        rx.tap("down", self.answer)
        screen = self.pick("Finish walk")[1]
        need(screen.title == "FINISH WALK?" and screen.keys == ("no, go on", "-", "yes, finish"),
             f"{self.what}: 'Finish walk' shows {screen.line!r}")
        need(not total or screen.has(f"{total + 1 - self.next} checkpoints left"), f"{self.what}: {screen.line!r}")
        need(rx.tap("up", self.answer)[1].title == title, f"{self.what}: 'no, go on' does not go on")
        rx.tap("down", self.answer)
        self.pick("Finish walk")
        t = rx.press("down")
        commands.append((t, "finish"))
        screen = rx.until(lambda s: s.is_message, 8_000_000)
        old = [int(m[1]) for n in files(self.model) if (m := re.fullmatch(r"walk-(\d+)\.csv", n))]
        need(screen.has("SAVED") and screen.says(f"walk-{max(old, default=0) + 1:03d}.csv"),
             f"{self.what}: at the end {screen.line!r}")
        need(rx.ok().title == "RECEIVER", f"{self.what}: after the walk {rx.look().line!r}")
        shown, _ = play_walk(self.model, [*rx.frames(since, t), *commands], *self.options, "--seed",
                             5 + self.walks - 1, *names)
        self.compare(shown, seen)

    def pick(self, line):
        rx = self.rx
        for _ in range(8):
            screen = rx.look()
            if screen.chosen == line:
                return rx.tap("middle", self.answer)
            rx.tap("down" if screen.list.index(line) > screen.list.index(screen.chosen) else "up", self.answer)
        raise AssertionError(f"{self.what}: {line!r} cannot be chosen in {rx.look().line!r}")

    def running(self, screen, title, total):
        """Next checkpoint, buttons and signals."""
        need(screen.title == title, f"{self.what}: {screen.line!r} instead of the walk")
        middle = f"CHECKPOINT {self.next}" if self.places and self.next <= total else "-"
        up = f"LEAVING {self.counting[-1]} now" if self.counting else "-"
        need(screen.keys == (up, middle, "menu"), f"{self.what}: buttons {screen.keys} instead of {(up, middle)}")
        if self.places and self.next <= total:
            need(screen.number("next") == self.next and screen.has(f"of {total}"), f"{self.what}: {screen.line!r}")
            if self.kind != "Walk":
                x, y = (float(c) for c in self.places[self.next - 1])
                need(self.near(screen, x, y), f"{self.what}: checkpoint at {x}, {y}: {screen.line!r}")
        else:
            need(screen.has("ROUTE FINISHED") == bool(self.places), f"{self.what}: {screen.line!r}")
        if not self.slow:
            need_signals(self.rx, self.site, screen)

    @staticmethod
    def near(screen, x, y):
        a, b = screen.get(r"x (\d+\.\d)"), screen.get(r"y (\d+\.\d)")
        return a and b and abs(float(a[0]) - x) <= 0.051 and abs(float(b[0]) - y) <= 0.051

    def compare(self, shown, seen):
        """Time and position on the screen are those of the walk."""
        begun = next(t for t, w in shown if w == "begin")
        at = [(t, w.split(" ")[1:]) for t, w in shown if w.startswith("position")]
        judged = 0
        for t, screen in seen:
            clock = [int(x) for x in screen.texts[0].split(":")]
            elapsed = sum(x * 60 ** i for i, x in enumerate(reversed(clock)))
            need(-1.15 <= elapsed - (t - begun) / 1e6 <= 0.1, f"{self.what}: after {(t - begun) / 1e6:.1f} s the time "
                                                              f"is {screen.texts[0]}")
            if self.kind != "Walk" or any(abs(t - x) < (700_000 if self.slow else 110_000) for x, _ in at):
                continue
            latest = [w for x, w in at if x < t]
            if latest:
                judged += 1
                x, y, heard = latest[-1]
                need(self.near(screen, float(x), float(y)) and screen.number("heard") == int(heard),
                     f"{self.what}: the position is {latest[-1]}, the screen {screen.line!r}")
            else:
                need(not screen.get(r"heard (\d)"), f"{self.what}: a position too early, {screen.line!r}")
        self.judged = getattr(self, "judged", 0) + judged


@criterion("E3.K4", "both walks by hand, by what the screen says, give the recordings of 'walk'", slow=True)
def walk_by_hand():
    points = [(5, 5), (55, 5), (55.5, 20.25), (10, 35), (0, 0), (60, 40), (30, 20)]
    with tempfile.TemporaryDirectory(dir=TEMP) as folder:
        folder = pathlib.Path(folder)
        sites = [make_site(), make_site("fast", **FAST)]
        maps = [map_with(map_of(folder, s), particles=100) for s, _ in sites]

        def one(seed):
            where = folder / f"w{seed}"
            where.mkdir()
            site, plan = sites[seed % 2]
            route, places = route_of(site, points)
            content = {"plan.csv": plan, "map.bin": maps[seed % 2], "route.csv": route}
            options = ["--ppm", [0, 60, -60][seed % 3]]
            if seed % 8 == 4:
                options += ["--erase", 45, "--calculate", 1500]
            kind = "Refresh walk" if seed % 3 == 1 else "Walk"
            names = ["--map", "map.bin"] if kind == "Walk" else ["--plan", "plan.csv"]
            chosen = {}
            if seed % 5 == 3:
                content["other.csv"] = route_of(site, points[:2])[0]
                chosen = {"route": "no route"}
                places = None
            else:
                names += ["--route", "route.csv"]
            person = Walker(where, seed, site, content, kind, options, places)
            person.power(loss=[0, 0.1, 0.4][seed // 2 % 3])
            for _ in range(1 + seed % 2):
                person.walk(14, names, chosen)
            person.rx.close()
            same_files(person.flash, person.model, person.what)
            need(kind != "Walk" or person.judged >= 3, "the check judges too few positions")
            for name, raw in walks_of(person.flash).items():
                need((b"#map,none" in raw) == (kind != "Walk"), f"{person.what}: {name} has the wrong map")
                field_walk(where, raw, site)

        parallel(one, range(24))

        # Waiting: nobody is heard, or another site
        site, plan = sites[1]
        far = make_site("far", width=80.0, **FAST)[0]
        content = {"plan.csv": plan, "map.bin": maps[1], "route.csv": route_of(site, points)[0]}
        for name, air in (("nobody", None), ("another site", Air(far, random.Random(4), loss=0))):
            rx = Receiver(new_flash(folder, 512 * 1024, content), air=air)
            rx.open("Walk")
            rx.tap("middle")
            screen = rx.look(6_000_000)
            need(screen.title == "WALK" and screen.has("OTHER SITE" if air else "WAITING")
                 and screen.keys == ("-", "-", "menu"), f"{name}: {screen.line!r}")
            need(rx.tap("middle")[1].line == screen.line, f"{name}: a press before cycle 0 changes the screen")
            need(rx.tap("down")[1].list[-2:] == ["Finish walk", "Back"], f"{name}: menu {rx.look().line!r}")
            rx.pick("Finish walk")
            rx.press("down")
            screen = rx.until(lambda s: s.is_message, 2_000_000)
            need(screen.has("NOTHING SAVED"), f"{name}: at the end {screen.line!r}")
            need(rx.ok().title == "RECEIVER", f"{name}: then comes {rx.look().line!r}")
            rx.close()

        # Too short; one without any frame after the beginning; more than an hour
        site, plan = sites[0]
        content = {"plan.csv": plan, "route.csv": route_of(site, points)[0]}
        for text, seconds, silent in (("too short", 0.5, ()), ("no frames", 9, (1, 2, 3, 4)),
                                      ("no frames", 3700, (1, 2, 3, 4)), ("24 HOURS OVER", 86_400, (1, 2, 3, 4))):
            name = f"a walk of {seconds} s"
            rx = Receiver(new_flash(folder, 512 * 1024, content), air=Air(site, random.Random(6), 400_000, loss=0))
            rx.open("Refresh walk")
            rx.look(4_200_000)
            rx.silent = silent
            rx.look(max(1, rx.air.begin(rx.k) - rx.now + 1000))
            rx.tap("middle")
            rx.until(lambda s: re.match(r"\d+:\d\d", s.texts[0]), 13_000_000)
            screen = rx.look(int(seconds * 1e6))
            need(seconds != 3700 or re.fullmatch(r"1:01:4\d", screen.texts[0]), f"an hour later: {screen.line!r}")
            if seconds < 86_400:
                rx.tap("down")
                rx.pick("Finish walk")
                rx.press("down")
            screen = rx.until(lambda s: s.is_message, 2_000_000)
            need(screen.has("SAVED") and screen.has(text), f"{name}: {screen.line!r}")
            rx.close()

        # Positions that take longer than the updates: after 32 of them the receiver ends the walk itself.
        site, plan = sites[1]
        content = {"plan.csv": plan, "map.bin": maps[1], "route.csv": route_of(site, points)[0]}
        rx = Receiver(new_flash(folder, 512 * 1024, content), "--calculate", 4000, air=Air(site, random.Random(7)))
        rx.open("Walk")
        rx.look(800_000)
        rx.tap("middle")
        screen = rx.until(lambda s: s.is_message, 400_000_000, 1_000_000)
        need(screen.has("SAVED", "TOO SLOW"), f"positions that are far too slow: {screen.line!r}")
        rx.close()


@criterion("E3.K5", "USB disk, weak batteries, a full and a broken flash: right messages at the right time")
def messages():
    with tempfile.TemporaryDirectory(dir=TEMP) as folder:
        folder = pathlib.Path(folder)
        site, plan = make_site(width=20.0, height=10.0, frames=4, **FAST)
        yard_plan = make_site("yard", width=30.0, height=10.0)[1]
        pc = folder / "from-the-computer.csv"
        pc.write_bytes(yard_plan)
        route = route_of(site, [(i % 20, 5 * (i % 2)) for i in range(400)])[0]

        def hold(content, size=512 * 1024):
            flash = new_flash(folder, size, content)
            rx = Receiver(flash, air=Air(site, random.Random(2), loss=0))
            rx.flash = flash
            return rx

        def usb(rx, text, after=200_000):
            rx.send(rx.now + after, text)

        # The disk
        rx = hold({"plan.csv": plan})
        usb(rx, "connect")
        screen = rx.look(250_000)
        need(screen.title == "USB DISK" and screen.has("copy your files") and screen.keys == ("-", "-", "-"),
             f"connected: {screen.line!r}")
        for key in ("middle", "up", "down"):
            need(rx.tap(key)[1].title == "USB DISK", f"'{key}' leaves the disk")
        usb(rx, f"copy new plan.csv {pc}")
        need(not rx.look(4_500_000).has("SAVED"), "'SAVED' before the files are safe")
        need(rx.look(700_000).has("SAVED"), f"5 s after copying: {rx.look().line!r}")
        usb(rx, "delete plan.csv")
        need(not rx.look(1_000_000).has("SAVED"), "'SAVED' still stands there after another change")
        usb(rx, "eject")
        screen = rx.look(250_000)
        need(screen.is_message and screen.has("SAVED"), f"ejected: {screen.line!r}")
        need(rx.ok().title == "RECEIVER", f"after ejecting: {rx.look().line!r}")
        screen = rx.open("Scan")
        need(screen.has("nodes 8"), f"the copied plan is not the only one: {screen.line!r}")
        rx.off()
        need(files(rx.flash).get("new plan.csv") == yard_plan and "plan.csv" not in files(rx.flash),
             f"after the USB disk the files are {sorted(files(rx.flash))}")

        # The cable is pulled: early, and while copying
        for wait, text in ((2_000_000, "SAVED"), (300_000, "NOT SAVED")):
            rx = hold({"plan.csv": plan})
            usb(rx, "connect")
            usb(rx, f"copy new.csv {pc}")
            usb(rx, "suspend", wait)
            need(rx.look(2_800_000).title == "USB DISK", "a short sleep already hides the disk")
            screen = rx.look(400_000)
            need(screen.is_message and screen.has(text), f"pulled {wait} us after copying: {screen.line!r}")
            need(rx.ok().title == "RECEIVER", f"after pulling the cable: {rx.look().line!r}")
            rx.off()
            need(("new.csv" in files(rx.flash)) == (text == "SAVED"), f"{text}, but the files are not so")

        # Connected during a measurement and a walk: nothing changes until the main menu is back.
        rx = hold({"plan.csv": plan, "route.csv": route})
        rx.open("Scan")
        rx.look(800_000)
        rx.tap("middle")
        rx.tap("middle")
        usb(rx, "connect")
        need(rx.look(250_000).title == "SCAN", "the disk comes during a measurement")
        rx.until(lambda s: s.is_ready and s.measurement == (1, 2), 3_000_000)
        rx.tap("down")
        rx.pick("Finish scan")
        rx.tap("down")
        need(rx.look(250_000).title == "USB DISK", f"after the scan the disk does not come: {rx.look().line!r}")
        usb(rx, "eject")
        rx.look(250_000)
        need(rx.ok().title == "RECEIVER", "after ejecting")
        rx.open("Refresh walk")
        usb(rx, "connect")
        need(rx.look(250_000).title == "REFRESH WALK", "the disk comes before a walk")
        need(rx.tap("up")[1] and rx.look(250_000).title == "USB DISK", "after 'back' the disk does not come")
        usb(rx, "eject")
        rx.look(250_000)
        rx.ok()
        rx.open("Refresh walk")
        rx.look(800_000)
        rx.tap("middle")
        rx.until(lambda s: s.keys[1] == "CHECKPOINT 1", 3_000_000)
        usb(rx, "connect")
        need(rx.look(2_500_000).title == "REFRESH", f"the disk comes during a walk: {rx.look().line!r}")
        rx.tap("down")
        rx.pick("Finish walk")
        rx.press("down")
        if rx.until(lambda s: s.is_message or s.title == "USB DISK", 3_000_000).is_message:
            rx.ok()
        need(rx.look(250_000).title == "USB DISK", f"after the walk the disk does not come: {rx.look().line!r}")

        # A recording that the computer has changed stays as it was, and the screen says so.
        usb(rx, f"copy walk-001.csv {pc}")
        screen = rx.look(5_500_000)
        need(screen.has("SAVED", "kept walk-001.csv"), f"a changed recording: {screen.line!r}")
        rx.close()
        need(files(rx.flash)["walk-001.csv"].startswith(b"#lorasim-walk,1\n"), "a recording was replaced")

        # A weak battery: the station first during a measurement, then the receiver, each once
        rx = hold({"plan.csv": plan, "route.csv": route})
        need(rx.look(100_000).volt == "3.90V", f"the voltage: {rx.look().line!r}")
        rx.open("Scan")
        rx.look(800_000)
        rx.tap("middle")
        rx.tap("middle")
        rx.until(lambda s: s.has("STAND STILL"), 2_000_000)
        rx.silent = (3,)
        rx.more = [(rx.air.begin(rx.k + i) + 5 * rx.air.period // 8,
                    f"frame {frame_hex(site, 3, rx.air.counter + rx.k + i, 172)} 100 20") for i in range(400)]
        rx.send(rx.now + 50_000, "battery 3440")
        rx.until(lambda s: not s.has("STAND STILL"), 3_000_000, 10_000)
        need(not any(s.is_message and s.has("STAND STILL") for _, s in rx.shown), "a message in a measurement")
        rx.until(lambda s: s.is_message and s.has("BATTERY WEAK"), 1_000_000)
        found = ""
        while rx.look().is_message:
            found += " " + " ".join(rx.look().texts)
            rx.ok()
        need("receiver 3.44V" in found and "station 3 3.44V" in found, f"weak batteries: {found}")
        screen = rx.look(500_000)
        need(screen.is_ready and screen.volt == "3.44V", f"after the messages: {screen.line!r}")
        need(any(re.fullmatch(r"3 -\d+ !", t) for t in screen.texts), f"no '!' at station 3: {screen.line!r}")
        for _ in range(5):
            need(not rx.look(400_000).is_message, "a weak battery is reported again")
        rx.tap("down")
        rx.pick("Finish scan")
        rx.tap("down")
        screen, seen = rx.pick("Information")[1], ""
        for _ in range(8):
            seen += "|" + "|".join(screen.texts) + "|"
            screen = rx.tap("down")[1]
        need("|1 3.70V|" in seen and "|3 3.44V|" in seen, f"the batteries of the stations: {seen}")
        rx.tap("middle")
        rx.close()
        rx = hold({"plan.csv": plan, "route.csv": route})
        rx.send(1000, "battery 3500")
        need(not rx.look(500_000).is_message and rx.look().volt == "3.50V", "3.50 V is not weak")
        rx.open("Refresh walk")
        rx.look(800_000)
        rx.tap("middle")
        rx.until(lambda s: s.keys[1] == "CHECKPOINT 1", 3_000_000)
        rx.send(rx.now + 1000, "battery 3300")
        for i in range(1, 12):
            screen = rx.tap("middle")[1]
            need(screen.has(f"pressed {i}") and screen.volt == "3.30V", f"a weak battery on a walk: {screen.line!r}")
        rx.tap("down")
        rx.pick("Finish walk")
        rx.press("down")
        need(rx.until(lambda s: s.is_message, 3_000_000).has("SAVED"), "the end of a walk with a weak battery")
        need(rx.ok().has("BATTERY WEAK") or rx.look(500_000).has("BATTERY WEAK"), "after the walk: no message")
        rx.close()

        # The flash is full: no measurement begins, and a walk ends with a message that no press takes away at once.
        junk = b"x" * (256 * 1024)
        while True:
            flash = new_flash(folder, 256 * 1024, {"plan.csv": plan, "route.csv": route})
            if fw("put", flash, "junk", data=junk, ok=False).returncode == 0:
                break
            junk = junk[:-4096]
        for spare, line in ((0, "Scan"), (0, "Refresh walk"), (28_672, "Refresh walk")):
            rx = hold({"plan.csv": plan, "route.csv": route, "junk": junk[spare:]}, 256 * 1024)
            screen = rx.open(line)
            rx.look(800_000)
            if not spare:
                need(line != "Scan" or screen.has("ROOM FOR 0"), f"a full flash: {screen.line!r}")
                screen = rx.tap("middle")[1]
                if screen.is_ready:
                    screen = rx.tap("middle")[1]
                screen = screen if screen.is_message else rx.until(lambda s: s.is_message, 2_000_000)
                need(screen.has("MEMORY FULL"), f"{line} on a full flash: {screen.line!r}")
                rx.close()
                continue
            rx.tap("middle")
            rx.until(lambda s: s.keys[1] == "CHECKPOINT 1", 3_000_000)
            for _ in range(4000):
                if rx.tap("middle")[1].is_message:
                    break
            at = next(t for t, s in rx.shown if s.is_message)
            screen = rx.before(at)
            need(screen.has("MEMORY FULL", "SAVED") and screen.says("walk-001.csv"), f"full: {screen.line!r}")
            while rx.now < at + 700_000:
                need(rx.tap("middle")[1].is_message, "a press takes the message of the full flash away at once")
            need(rx.ok().title == "RECEIVER", f"after the full flash: {rx.look().line!r}")
            rx.close()
            raw = files(rx.flash)["walk-001.csv"]
            need(re.search(rb"\n\d+,end,,,,,\n$", raw), f"the walk on a full flash ends with {raw[-60:]!r}")

        # The flash is broken.
        for line in ("Scan", "Refresh walk"):
            rx = hold({"plan.csv": plan, "route.csv": route})
            rx.open(line)
            rx.look(800_000)
            rx.tap("middle")
            if line == "Scan":
                rx.tap("middle")
            rx.look(200_000)  # a measurement lasts 828 ms
            rx.send(rx.now + 1000, "break")
            screen = rx.until(lambda s: s.is_message, 8_000_000)
            need(screen.has("MEMORY FAILED") and not screen.has("SAVED"), f"{line}, broken flash: {screen.line!r}")
            rx.close()


# The pictures

FONT_SHA = "bd6d60ecb9cc350a83f209d7c62de2fe5f6ce3402d5598cde2988b5b44e83e02"


def font():
    """The built-in font of Adafruit GFX 1.13.0: 5 columns for every character, the lowest bit on top."""
    for path in sorted((ROOT / "firmware/.deps").glob("*/glcdfont.c")):
        raw = path.read_bytes()
        if hashlib.sha256(raw).hexdigest() == FONT_SHA:
            text = raw.decode("latin-1")
            return [int(x, 16) for x in re.findall(r"0x[0-9A-Fa-f]{2}", text[text.index("{"):text.rindex("}")])]
    raise AssertionError("firmware/.deps/*/glcdfont.c of Adafruit GFX 1.13.0 is not there")


class Picture:
    def __init__(self, folder, name):
        raw = (folder / f"{name}.ppm").read_bytes()
        need(raw.startswith(b"P6\n240 240\n255\n"), f"{name}.ppm is no picture of 240 x 240: {raw[:20]!r}")
        self.name, self.raw = name, raw[15:]
        need(len(self.raw) == 240 * 240 * 3, f"{name}.ppm has {len(raw)} bytes")
        self.lines = [x.split(" ") for x in (folder / f"{name}.txt").read_text().splitlines()]

    def at(self, x, y):
        i = 3 * (240 * y + x)
        return self.raw[i:i + 3]

    def line(self, word):
        found = [x[1:] for x in self.lines if x[0] == word]
        need(len(found) <= 1, f"{self.name}: more than one line '{word}'")
        return found[0] if found else None

    def places(self, colour, box):
        x0, y0, x1, y1 = box
        want = bytes.fromhex(colour)
        found = [(x, y) for y in range(y0, y1 + 1) for x in range(x0, x1 + 1) if self.at(x, y) == want]
        need(found, f"{self.name}: nothing in the picture has the colour {colour}")
        return found


def contrast(a, b):
    def light(colour):
        parts = [c / 255 for c in colour]
        parts = [c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4 for c in parts]
        return 0.2126 * parts[0] + 0.7152 * parts[1] + 0.0722 * parts[2]
    high, low = sorted((light(a), light(b)), reverse=True)
    return (high + 0.05) / (low + 0.05)


def judge_picture(folder, name, screen, glyphs):
    """Every text of the screen stands in the picture as described, whole and alone."""
    picture = Picture(folder, name)
    drawn = []
    for cells in picture.lines:
        if cells[0] != "text":
            need(cells[0] in ("picture", "area", "dot", "arrow"), f"{name}.txt: {cells}")
            continue
        x, y, size, colour, text = int(cells[1]), int(cells[2]), int(cells[3]), cells[4], " ".join(cells[5:])
        need(text and all(32 <= ord(c) < 127 for c in text), f"{name}: a text that is no ASCII: {text!r}")
        need(size >= 2 and x >= 0 and y >= 0 and x + (6 * len(text) - 1) * size <= 240 and y + 7 * size <= 240,
             f"{name}: {text!r} at {x}, {y} in size {size} does not fit the screen")
        drawn.append((y, x, size, text))
        fore = bytes.fromhex(colour)
        for i, c in enumerate(text):
            back = {picture.at(x + (6 * i + 4) * size, y)} if c == " " else set()
            for column in range(5):
                bits = glyphs[5 * ord(c) + column]
                for row in range(8):
                    left, top = x + (6 * i + column) * size, y + row * size
                    if top + size > 240:
                        continue
                    for px, py in ((left, top), (left + size - 1, top + size - 1)):
                        here = picture.at(px, py)
                        if bits >> row & 1:
                            need(here == fore, f"{name}: {text!r} is not whole at {px}, {py}")
                        else:
                            back.add(here)
            need(len(back) == 1 and fore not in back, f"{name}: {c!r} of {text!r} has no clear background")
            need(text == "-" or contrast(fore, back.pop()) >= 4.5, f"{name}: {text!r} has too little contrast")
    letters = collections.Counter(re.sub(r"[ |\[\]]", "", "".join(t for *_, t in drawn)))
    shown = collections.Counter(re.sub(r"[ |\[\]]", "", screen.line))
    need(letters == shown, f"{name}: drawn is {sorted(t for *_, t in drawn)}, but the screen is {screen.line!r}")
    rows = sorted(drawn)[-3:]
    need([t for *_, t in rows] == list(screen.keys), f"{name}: the lowest lines are {rows}, not {screen.keys}")
    return picture


def judge_site(picture, site, x, y, facing=None):
    """The dot stands at x, y (m), the arrow points where direction `facing` looks."""
    name = picture.name
    need(all(picture.line(w) for w in ("picture", "area", "dot")), f"{name}: no picture of the site")
    box, (x0, y0, x1, y1) = [int(c) for c in picture.line("picture")], [float(c) for c in picture.line("area")]
    width, height = site.settings.width_m, site.settings.height_m
    need(box[0] <= x0 < x1 <= box[2] and box[1] <= y0 < y1 <= box[3] and box[0] >= 0 and box[1] >= 0
         and box[2] < 240 and box[3] < 240, f"{name}: the area {x0, y0, x1, y1} does not lie in the picture {box}")
    need(abs((x1 - x0) / width * height - (y1 - y0)) <= 2, f"{name}: x and y have different scales")
    need(max(x1 - x0, y1 - y0) >= 40, f"{name}: the picture of the site is too small")
    dot = picture.places(picture.line("dot")[0], box)
    middle = fmean(p[0] for p in dot), fmean(p[1] for p in dot)
    want = x0 + x / width * (x1 - x0), y1 - y / height * (y1 - y0)
    need(math.dist(middle, want) <= 2.5, f"{name}: the dot is at {middle} instead of {want}")
    if facing:
        arrow = picture.places(picture.line("arrow")[0], box)
        way = fmean(p[0] for p in arrow) - middle[0], fmean(p[1] for p in arrow) - middle[1]
        ahead, side = ((way[0], way[1]), (-way[1], way[0]), (-way[0], way[1]), (way[1], way[0]))[facing - 1]
        need(ahead >= 4 and abs(side) <= 2.5, f"{name}: in direction {facing} the arrow points to {way}")


@criterion("E3.K6", "every screen as a picture: texts whole, clear and in their place, arrow and position right")
def pictures():
    glyphs = font()
    with tempfile.TemporaryDirectory(dir=TEMP) as folder:
        folder = pathlib.Path(folder)
        seen = {}

        def shoot(rx, name):
            """The picture of the present screen. More than one second may pass before the next press."""
            screen = rx.look(100_000)
            rx.send(rx.now + 1, f"shot {name}")
            rx.look()
            seen.setdefault((screen.title, screen.keys[1]), name)
            return judge_picture(rx.shots, name, screen, glyphs), screen

        def hold(name, content, size=1 << 20, site=None, **air):
            where = folder / name
            (where / "shots").mkdir(parents=True)
            around = site and Air(site, random.Random(4), **{"loss": 0, **air})
            rx = Receiver(new_flash(where, size, content), "--shots", where / "shots", air=around)
            rx.shots, rx.flash = where / "shots", where / "flash.bin"
            rx.look(200_000)
            return rx

        # Arrows and positions
        small, plan = make_site("small", width=30.0, height=20.0, frames=3, **FAST)
        raw_map = map_with(map_of(folder, small), particles=100)
        route, places = route_of(small, [(0, 0), (30, 0), (30, 20), (0, 20)])
        rx = hold("small", {"plan.csv": plan, "map.bin": raw_map, "route.csv": route}, site=small)
        shoot(rx, "menu")
        rx.open("Scan")
        shoot(rx, "before scan")
        rx.look(900_000)
        rx.tap("middle")
        for i, (n, d) in enumerate(every(small)):
            if n in (1, 4, 6, 7, 9, 12):
                picture, screen = shoot(rx, f"ready{n}{d}")
                need(screen.measurement == (n, d), f"the scan does not go on: {screen.line!r}")
                judge_site(picture, small, *small.nodes[n - 1], d)
            if i == 0:
                rx.tap("middle")
                shoot(rx, "started")
                rx.until(lambda s: s.has("STAND STILL"), 2_000_000)
                shoot(rx, "measuring")
                rx.look(400_000)
                shoot(rx, "measuring2")
                rx.until(lambda s: s.is_ready, 3_000_000)
            else:
                rx.tap("down")
                if i == 5:
                    shoot(rx, "scan menu")
                    rx.pick("Repeat")
                    shoot(rx, "repeat")
                    rx.tap("up")
                    rx.tap("middle")
                    rx.tap("down")
                    shoot(rx, "scan menu 2")
                    rx.pick("Go to next")
                    rx.tap("down")
                rx.pick("Skip direction")
                rx.look(100_000)
        shoot(rx, "all measured")
        rx.tap("down")
        shoot(rx, "scan menu 3")
        rx.pick("Finish scan")
        shoot(rx, "finish scan")
        rx.tap("down")
        rx.open("Walk")
        shoot(rx, "before walk")
        rx.look(900_000)
        rx.tap("middle")
        shoot(rx, "waiting")
        rx.until(lambda s: s.get(r"heard (\d)"), 6_000_000)
        for i in range(12):
            rx.look(700_000)
            picture, screen = shoot(rx, f"walk{i}")
            where = [float(screen.get(rf"{c} (\d+\.\d)")[0]) for c in "xy"]
            judge_site(picture, small, *where)
            if i in (2, 4, 5, 7):
                rx.tap("middle")
                shoot(rx, f"pressed{i}")
            if i == 8:
                need(screen.has("ROUTE FINISHED"), f"four checkpoints are pressed: {screen.line!r}")
        rx.tap("down")
        shoot(rx, "walk menu")
        rx.pick("Finish walk")
        shoot(rx, "finish walk")
        rx.press("down")
        rx.until(lambda s: s.is_message, 3_000_000)
        shoot(rx, "saved")
        rx.ok()
        screen = rx.pick("Information")[1]
        for i in range(5):
            shoot(rx, f"information{i}")
            rx.tap("down")
        rx.tap("middle")
        rx.send(rx.now + 1000, "battery 3123")
        rx.look(200_000)
        need(shoot(rx, "weak")[1].is_message, "no message of a weak battery")
        rx.ok()
        rx.send(rx.now + 1000, "connect")
        rx.look(200_000)
        shoot(rx, "disk")
        pc = folder / "copied"
        pc.write_bytes(plan)
        rx.send(rx.now + 1000, f"copy a file with a really long name for a small screen.csv {pc}")
        rx.look(5_500_000)
        need(shoot(rx, "disk saved")[1].has("SAVED"), "the disk is not saved")
        rx.send(rx.now + 1000, "eject")
        rx.look(200_000)
        shoot(rx, "ejected")
        rx.close()

        # The largest numbers and the longest names
        big, plan = make_site("Forty letters are the longest name there", width=1990.0, height=1990.0, frames=1000,
                              **FAST)
        large_map = map_with(raw_map, site=int(big.id, 16), width=1990.0, height=1990.0)
        points = [(i % 2 * 1990, i * 1.99) for i in range(999)]
        long_name = "the route through the whole wood and back to the car, second try.csv"
        rx = hold("big", {"plan.csv": plan, "map with a long name of its own.bin": large_map,
                          long_name: route_of(big, points)[0], "short.csv": route_of(big, points[:3])[0]}, 4 << 20, big)
        rx.open("Scan")
        need(shoot(rx, "big scan")[1].has("nodes 40000"), "the largest plan")
        rx.look(900_000)
        rx.tap("middle")
        rx.tap("down")
        rx.pick("Repeat")
        rx.press("down", hold=40_000_000)
        shoot(rx, "big repeat")
        rx.tap("middle")
        picture, screen = shoot(rx, "big ready")
        need(screen.measurement == (40_000, 4), f"the last node: {screen.line!r}")
        judge_site(picture, big, *big.nodes[-1], 4)
        rx.tap("down")
        shoot(rx, "big menu")
        rx.pick("Back")
        rx.tap("middle")
        rx.until(lambda s: s.has("STAND STILL"), 2_000_000)
        rx.look(150 * rx.air.period)
        shoot(rx, "big measuring")
        rx.tap("down")
        rx.pick("Finish scan")
        rx.tap("down")
        screen = rx.pick("Walk")[1]
        need(screen.title == "WHICH ROUTE?", f"two routes: {screen.line!r}")
        shoot(rx, "big routes")
        rx.pick(next(t for t in screen.list if t.startswith("the r")))
        need(shoot(rx, "big before walk")[1].has("route 999 points"), "the longest route")
        rx.look(900_000)
        rx.tap("middle")
        rx.until(lambda s: s.get(r"heard (\d)"), 6_000_000)
        for _ in range(130):
            rx.press("middle", hold=20_000, pause=25_000)
        picture, screen = shoot(rx, "big walk")
        need(screen.has("next 131", "of 999"), f"130 presses: {screen.line!r}")
        judge_site(picture, big, *(float(screen.get(rf"{c} (\d+\.\d)")[0]) for c in "xy"))
        rx.silent = (1, 2, 3, 4)
        rx.look(36_000 * 10 ** 6)
        need(re.fullmatch(r"10:0\d:\d\d", shoot(rx, "big walk later")[1].texts[0]), "ten hours later")
        rx.tap("down")
        shoot(rx, "big walk menu")
        rx.pick("Finish walk")
        shoot(rx, "big finish walk")
        rx.close()

        # A finished scan with four digits in the skipped nodes
        wide, wide_plan = make_site("wide", width=390.0, height=250.0, frames=3, **FAST)
        rows = [f"{n},{d},0,0,,\n{n},{d},0,3,,\n" for n, d in every(wide)[:-4]]
        head = f"#lorasim-scan,1\n#site,{wide.id}\nnode,direction,station,seq,rssi_dbm,snr_db\n"
        rx = hold("wide", {"plan.csv": wide_plan, "scan-001.csv": (head + "".join(rows)).encode()}, site=wide)
        need(rx.open("Scan").has("left 4"), f"four measurements are left: {rx.look().line!r}")
        rx.tap("middle")
        rx.tap("down")
        shoot(rx, "wide menu")
        rx.pick("Skip whole node")
        screen = shoot(rx, "wide measured")[1]
        need(screen.has("ALL MEASURED", "skipped 4", f"{len(wide.nodes)} direction 3", "and 1 more"),
             f"four skipped measurements: {screen.line!r}")
        rx.close()

        # Refusals, warnings, a refresh walk
        damaged = raw_map[:200] + bytes([raw_map[200] ^ 1]) + raw_map[201:]
        plan = make_site("small", width=30.0, height=20.0, frames=3, **FAST)[1]
        for i, one in enumerate((damaged, raw_map[:-3], map_with(raw_map, version=9), map_with(raw_map, noise=-1.0))):
            rx = hold(f"refused{i}", {"plan.csv": plan, "map with a long name of its own.bin": one, "route.csv": route})
            need(rx.open("Walk").has("MAP REFUSED"), "a damaged map is not refused")
            shoot(rx, "refused")
            rx.ok()
            shoot(rx, "which map")
            rx.pick("no map")
            shoot(rx, "no map")
            rx.close()
        rx = hold("nothing", {})
        rx.open("Scan")
        shoot(rx, "no plan")
        rx.close()
        rx = hold("refresh", {"plan.csv": plan, "route.csv": route}, site=small)
        rx.open("Refresh walk")
        shoot(rx, "before refresh")
        rx.look(900_000)
        rx.tap("middle")
        rx.until(lambda s: s.keys[1] == "CHECKPOINT 1", 3_000_000)
        rx.tap("middle")
        shoot(rx, "refresh")
        rx.close()
        titles = {t for t, _ in seen}
        want = {"RECEIVER", "SCAN", "SCAN MENU", "REPEAT", "FINISH SCAN?", "WALK", "WALK MENU", "FINISH WALK?",
                "REFRESH WALK", "REFRESH", "INFORMATION", "USB DISK", "WHICH MAP?", "WHICH ROUTE?"}
        need(want <= titles, f"these screens were not seen: {want - titles}")


@criterion("E3.K7", "after a power cut at any moment of a day the receiver goes on, and no file is lost", slow=True)
def cut_by_hand():
    with tempfile.TemporaryDirectory(dir=TEMP) as folder:
        folder = pathlib.Path(folder)
        site, plan = make_site(width=10.0, height=10.0, frames=2, **FAST)
        raw_map = map_with(map_of(folder, site), particles=100)
        route = route_of(site, [(0, 0), (10, 0), (10, 10)])[0]
        lines = route_of(site, [(0, 0), (10, 0), (10, 5), (0, 5)])[0]
        content = {"plan.csv": plan, "map.bin": raw_map, "route.csv": route, "scan-007.csv": SCAN}
        flash = new_flash(folder, 512 * 1024, content)
        start = flash.read_bytes()
        pc = folder / "lines.csv"
        pc.write_bytes(lines)

        # The day: a scan with a skip, a walk, a file over USB, a refresh walk, the scan again
        rx = Receiver(flash, air=Air(site, random.Random(7), loss=0.05))
        marks = [set()]
        rx.open("Scan")
        rx.look(800_000)
        rx.tap("middle")
        for i in range(5):
            screen = rx.until(lambda s: s.is_ready, 3_000_000)
            if i == 2:
                rx.tap("down")
                marks.append(marks[-1] | {screen.measurement})
                rx.pick("Skip direction")
            else:
                rx.tap("middle")
                rx.look(900_000)
        rx.until(lambda s: s.is_ready, 3_000_000)
        rx.tap("down")
        rx.pick("Finish scan")
        rx.tap("down")

        def walk(rx, line, **chosen):
            need(rx.open(line, **chosen).keys[1] == "start", f"{line}: {rx.look().line!r}")
            rx.look(800_000)
            rx.tap("middle")
            for i in range(1, 4):
                rx.until(lambda s, i=i: s.keys[1] == f"CHECKPOINT {i}", 3_000_000)
                rx.tap("middle")
                rx.look(2_100_000)
            rx.tap("down")
            rx.pick("Finish walk")
            rx.press("down")
            screen = rx.until(lambda s: s.is_message, 3_000_000)
            need(screen.has("SAVED"), f"{line}: at the end {screen.line!r}")
            rx.ok()
            return screen
        walk(rx, "Walk")
        rx.send(rx.now + 1000, "connect")
        rx.send(rx.now + 300_000, f"copy lines.csv {pc}")
        rx.look(6_000_000)
        rx.send(rx.now + 1000, "eject")
        rx.look(200_000)
        rx.ok()
        walk(rx, "Refresh walk", route="lines.csv")
        rx.open("Scan")
        rx.tap("middle")
        rx.until(lambda s: s.is_ready, 3_000_000)
        rx.tap("middle")
        rx.look(900_000)
        rx.close()
        final = files(flash)
        need({"walk-001.csv", "walk-002.csv", "scan-008.csv", "lines.csv"} <= set(final), f"files: {sorted(final)}")
        day = "".join(f"{t} {e}\n" for t, e in rx.log).encode()
        flash.write_bytes(start)
        total = operations("receiver", flash, data=day)
        need(files(flash) == final, "the same events give other files")
        need(total >= 60, f"the whole day has only {total} operations of the flash")

        def cut(n):
            what = f"cut at operation {n} of {total}"
            mine = folder / f"cut{n}"
            mine.mkdir()
            flash = mine / "flash.bin"
            flash.write_bytes(start)
            r = fw("--cut", n, "receiver", flash, data=day, ok=False)
            need(r.returncode == 3, f"{what}: exit {r.returncode}")
            after = files(flash)
            need(set(content) <= set(after) <= set(final), f"{what}: the files are {sorted(after)}")
            for name, raw in after.items():
                whole = name in content or name == "lines.csv"
                need(raw == final[name] if whole else final[name].startswith(raw), f"{what}: {name} has changed")
            rng = random.Random(n)
            rx = Receiver(flash, air=Air(site, rng, loss=0), rng=rng)
            need(rx.look(100_000).title == "RECEIVER" and rx.look().chosen == "Scan", f"{what}: {rx.look().line!r}")
            rx.open("Scan")
            rx.look(800_000)
            rx.tap("middle")
            screen = rx.until(lambda s: s.is_ready, 3_000_000)
            possible = [what_next(after, site, m) for m in marks]
            need(screen.measurement in possible, f"{what}: goes on with {screen.measurement}, not {possible}")
            rx.tap("middle")
            next_one = rx.until(lambda s, m=screen.measurement: s.is_ready and s.measurement != m, 4_000_000)
            need(next_one.measurement > (1, 1), f"{what}: then comes {next_one.line!r}")
            rx.tap("down")
            rx.pick("Finish scan")
            rx.tap("down")
            number = sum(x.startswith("walk-") for x in after) + 1
            screen = walk(rx, "Walk", route="route.csv")
            need(screen.says(f"walk-{number:03d}.csv"), f"{what}: the next walk is {screen.line!r}")
            rx.close()
            later = files(flash)
            need(all(later[x] == raw or x.startswith("scan-") and later[x].startswith(raw)
                     for x, raw in after.items()), f"{what}: another file has changed afterwards")
        parallel(cut, range(1, total + 1))


@criterion("E3.K8", "flashes of the stages 0 to 2 open with every file, and scan and walk go on by the buttons")
def older_by_hand():
    folder = ROOT / "firmware/tests/old-data"
    with tempfile.TemporaryDirectory(dir=TEMP) as temporary:
        for stage, plans in (("stage-0", {}), ("stage-1", {"plan.csv": (4, 1), "plan-yard.csv": (2, 4)}),
                             ("stage-2", {"plan.csv": None, "plan-yard.csv": (5, 1)})):
            flash = pathlib.Path(temporary) / f"{stage}.bin"
            flash.write_bytes(lzma.decompress((folder / stage / "flash.bin.xz").read_bytes()))
            head, *rows = (folder / stage / "expected.txt").read_text().splitlines()
            want = {n: (int(size), digest) for size, digest, n in (r.split(" ", 2) for r in rows)
                    if not n.startswith(".")}
            rx = Receiver(flash)
            need(rx.look(100_000).title == "RECEIVER", f"{stage}: {rx.look().line!r}")
            for plan, following in plans.items():
                rx.open("Scan", plan=plan)
                rx.tap("middle")
                screen = rx.look(500_000)
                need(screen.has("ALL MEASURED") if following is None else screen.measurement == following,
                     f"{stage}: the scan of {plan} goes on with {screen.line!r} instead of {following}")
                rx.tap("down")
                rx.pick("Finish scan")
                need(rx.tap("down")[1].title == "RECEIVER", f"{stage}: after finishing {rx.look().line!r}")
            if stage == "stage-0":
                screen = rx.open("Scan")
                need(screen.is_message, f"{stage}: a plan of nonsense gives {screen.line!r}")
                need(rx.ok().title in ("RECEIVER", "WHICH PLAN?"), f"{stage}: then comes {rx.look().line!r}")
            rx.close()
            found = {n: (len(c), hashlib.sha256(c).hexdigest()) for n, c in files(flash).items()}
            need(found == want, f"{stage}: files {sorted(found)}")
        rx = Receiver(flash)
        screen = rx.pick("Walk")[1]
        for _ in range(4):
            choice = {"WHICH PLAN?": "plan.csv", "WHICH MAP?": "map.bin"}.get(screen.title)
            if screen.title == "WHICH ROUTE?":
                choice = next(t for t in screen.list if t not in ("Back", "no route", "refresh.csv"))
            if not choice:
                break
            screen = rx.pick(choice)[1]
        need(screen.keys[1] == "start" and screen.has(f"map {map_id(files(flash)['map.bin'])}"),
             f"a walk with the map of stage 2: {screen.line!r}")
        screen = rx.tap("middle")[1]
        need(screen.title == "WALK" and screen.has("WAITING"), f"that walk does not begin: {screen.line!r}")
        rx.close()


# --- stage 4 ---------------------------------------------------------------------------------------------------------
# The whole programs of the devices with their drivers. The bytes they send to the chips are read here as the data
# sheets of the SX1262 (command numbers in hex) and the ST7789 describe them.

BANDWIDTHS = {125: 4, 250: 5, 500: 6}
OPTIMAL_PA = """2 2 -5,2 1 0,1 1 3,1 2 0,1 1 6,1 2 3,2 2 2,4 1 6,1 1 11,2 1 11,1 1 14,2 1 14,1 1 20,1 1 22,2 2 11,
3 1 21,1 2 17,4 2 13,1 2 20,1 2 22,2 2 21,3 2 21,1 4 19,1 4 20,3 3 20,2 5 19,1 6 22,2 5 22,3 5 22,3 6 22,
4 6 22,4 7 22"""
OPTIMAL_PA = [tuple(map(int, x.split())) for x in OPTIMAL_PA.replace("\n", "").split(",")]  # of RadioLib, from -9 dBm


class Chips:
    """What the log of `--chips` tells: `radio_at` for every begin of sending or listening, the light, the screen."""

    def __init__(self, path, what, restarts=(), radio=True):
        self.what, self.buses, self.pins, self.inputs = what, {}, collections.defaultdict(list), {}
        self.started, self.screen, last = [], [], 0  # started: (time, "send" or "listen", settings)
        self.clocks = set()  # the voltages at DIO3 with which the chip was calibrated, sent or listened
        self.restarts = sorted(restarts)
        self._forget()
        for line in path.read_text().splitlines():
            t, word, *rest = line.split(" ")
            t = int(t)
            need(t >= last, f"{what}: the log goes back in time: {line[:60]}")
            last = t
            while self.restarts and self.restarts[0] <= t:
                self._forget(known=False, lost=self.restarts.pop(0))
            if word == "bus":
                self.buses[rest[0]] = list(map(int, rest[1:]))
            elif word == "pin":
                self.pins[int(rest[0])].append((t, int(rest[1])))
                if rest == ["42", "0"]:
                    self._forget()
            elif word == "radio":
                out, back = bytes.fromhex(rest[0]), bytes.fromhex(rest[1])
                need(out and len(out) == len(back), f"{what}: a transfer with unequal sides: {line[:60]}")
                self._command(t, out)
            elif word == "input":
                self.inputs[int(rest[0])] = rest[1]
            else:
                need(word in ("command", "data"), f"{what}: a line of the log: {line[:60]}")
                self.screen.append((t, word, bytes.fromhex(rest[0])))
        need(not radio or self.buses.get("radio", [])[1:] == [0, 7, 8, 9, 41] and 1e6 <= self.buses["radio"][0] <= 16e6,
             f"{what}: the bus of the radio: {self.buses.get('radio')}")

    def _forget(self, known=True, lost=0):
        self.lost = lost  # since the restart, until the program sets the chip up again
        self.known, self.now, self.registers, self.buffer = known, {}, {}, bytearray(256)

    def _command(self, t, out):
        code, values = out[0], out[1:]
        if code in (0x89, 0x82, 0x83) and 0x97 in self.now:
            self.clocks.add(self.now[0x97][0])
        if code == 0x0D:
            for i, value in enumerate(values[2:]):
                self.registers[int.from_bytes(values[:2], "big") + i] = value
        elif code == 0x0E:
            for i, value in enumerate(values[1:]):
                self.buffer[(values[0] + i) % 256] = value
        elif code in (0x82, 0x83, 0xC5, 0x94, 0xD1, 0xD2):
            now = dict(self.now, sync=bytes(self.registers.get(0x740 + i, b"\x14\x24"[i]) for i in range(2)),
                       antenna=self.pins[38][-1][1] if self.pins[38] else 0, known=self.known, lost=self.lost,
                       argument=values)
            if code == 0x83:
                first, count = self.now.get(0x8F, b"\0")[0], self.now.get(0x8C, bytes(6))[3]
                now["bytes"] = bytes(self.buffer[(first + i) % 256] for i in range(count))
            need(code in (0x82, 0x83), f"{self.what}: listens with breaks or sends a carrier: {out.hex()}")
            self.started.append((t, "send" if code == 0x83 else "listen", now))
        elif code in (0x8A, 0x8B, 0x8C, 0x8E, 0x95, 0x97, 0x9D, 0x98, 0x86, 0x08, 0x8F, 0x96):
            self.now[code] = values

    def judge_radio(self, site, since=0, until=UNPRESSED, sends=True):
        """Every begin of sending and listening in this time has the settings of the site."""
        s, found = site.settings, [x for x in self.started if since <= x[0] < until]
        need(found, f"{self.what}: the radio does nothing between {since} and {until}")
        for t, how, now in found:
            if not now["known"]:
                need(t < now["lost"] + 10_000_000, f"{self.what}, {how} at {t}: not set up again since the chip has "
                                                   f"lost its settings at {now['lost']}")
                continue
            where = f"{self.what}, {how} at {t}"
            hz = round(int.from_bytes(now.get(0x86, b""), "big") * 32e6 / 2 ** 25)
            need(abs(hz - site.frequency_hz) <= 100, f"{where}: frequency {hz} Hz instead of {site.frequency_hz}")
            need(now.get(0x8A) == b"\x01", f"{where}: the packet type is not LoRa")
            slow = 1 if 2 ** s.sf / s.bw_khz > 16 else 0
            need(now.get(0x8B, b"")[:4] == bytes([s.sf, BANDWIDTHS[int(s.bw_khz)], 1, slow]),
                 f"{where}: SF, bandwidth, coding rate, optimisation are {now.get(0x8B, b'').hex()}")
            packet = now.get(0x8C, b"").ljust(6, b"\xff")
            need(packet[:3] == b"\0\x08\0" and packet[4:6] == b"\x01\0" and
                 (packet[3] == s.payload_bytes or how == "listen" and packet[3] >= s.payload_bytes),
                 f"{where}: preamble, header, length, checksum, IQ are {packet.hex()}")
            need(now["sync"] == b"\x14\x24", f"{where}: the sync word is {now['sync'].hex()}")
            need(now.get(0x9D) == b"\x01", f"{where}: DIO2 does not switch the antenna")
            need(now.get(0x97, b"")[:1] == b"\x02" and 1 <= int.from_bytes(now[0x97][1:4], "big") * 15.625 <= 20_000,
                 f"{where}: the clock supply (DIO3) is {now.get(0x97, b'').hex()}, not 1.8 V")
            need(now.get(0x96) == b"\x01", f"{where}: the DC-DC regulator is off")
            band = now.get(0x98, b"\0\0")
            need(len(band) == 2 and band[0] * 4e6 <= site.frequency_hz <= band[1] * 4e6,
                 f"{where}: the image calibration is not for this band: {band.hex()}")
            need(now["antenna"] == 1, f"{where}: GPIO38 is low")
            irq = now.get(0x08, bytes(8))
            both = int.from_bytes(irq[:2], "big") & int.from_bytes(irq[2:4], "big")
            need(both & (1 if how == "send" else 2), f"{where}: DIO1 does not tell the end of a frame: {irq.hex()}")
            if how == "listen":
                need(now["argument"] == b"\xff\xff\xff", f"{where}: listens only for a time: {now['argument'].hex()}")
            else:
                power = math.floor(s.tx_dbm)
                pa, ramp = now.get(0x95, b"").ljust(4, b"\xff"), now.get(0x8E, b"\x80")
                level = ramp[0] - 256 if ramp[0] > 127 else ramp[0]
                duty, high, value = OPTIMAL_PA[power + 9]
                need(pa[2:] == b"\0\x01" and (pa[0], pa[1], level) in ((4, 7, power), (duty, high, value)),
                     f"{where}: {power} dBm asked for, amplifier {pa.hex()}, level {level}")
        need(not sends or any(how == "send" for _, how, _ in found), f"{self.what}: nothing is sent")

    def light(self, since, until):
        """What the light says in this time: `on`, `off`, `fast` or the number of blinks."""
        changes = [(t, level) for t, level in self.pins[48] if t < until]
        at_first = [level for t, level in changes if t <= since]
        inside = [(t, level) for t, level in changes if t > since]
        level, ups = at_first[-1] if at_first else 0, []
        for t, new in inside:
            if new and not level:
                ups.append(t)
            level = new
        if len(ups) < 3:
            return ("on" if level else "off") if not inside else f"{len(ups)} blinks in {(until - since) / 1e6} s"
        gaps = [b - a for a, b in zip(ups, ups[1:], strict=False)]
        if max(gaps) < 1.4 * min(gaps):
            return "fast" if max(gaps) <= 334_000 else 1 if max(gaps) <= 3_000_000 else f"every {gaps[0]} us"
        groups, count = [], 1
        for gap in gaps:
            if gap >= 1.5 * min(gaps):
                groups.append(count)
                count = 1
            else:
                count += 1
        need(len(groups) >= 2 and len(set(groups[1:])) == 1 and groups[0] <= groups[-1],
             f"{self.what}: the light blinks {groups} times between {since} and {until}")
        return groups[-1]


class Panel:
    """The ST7789 with 240 x 240 visible of its 240 x 320 dots."""

    def __init__(self, chips):
        self.chips, self.at, self.next = chips, chips.what, 0
        self.state, self.dots = {}, [bytearray(480) for _ in range(320)]  # as the program addresses them
        self.command, self.values, self.window, self.x, self.y = None, b"", [0, 239, 0, 319], 0, 0
        self.bytes, self.rest = [], b""

    def play(self, until):
        while self.next < len(self.chips.screen) and self.chips.screen[self.next][0] <= until:
            t, word, raw = self.chips.screen[self.next]
            self.next += 1
            self.bytes.append((t, len(raw)))
            if word == "data" and self.command == 0x2C:
                self._write(raw)
            elif word == "data":
                self.values += raw
                self._set()
            for code in raw if word == "command" else b"":
                self.command, self.values, self.rest = code, b"", b""
                self.state.pop({0x10: 0x11, 0x28: 0x29, 0x20: 0x21}.get(code), None)  # asleep, off, not inverted
                self.state[code] = b""
                if code == 0x2C:
                    self.x, self.y = self.window[0], self.window[2]
                if code == 0x01:
                    self.state = {}

    def _set(self):
        self.state[self.command] = self.values
        if self.command in (0x2A, 0x2B) and len(self.values) == 4:
            first = 0 if self.command == 0x2A else 2
            self.window[first:first + 2] = struct.unpack(">HH", self.values)

    def _write(self, raw):
        raw, (x0, x1, y0, y1) = self.rest + raw, self.window
        need(x0 <= x1 < 320 and y0 <= y1 < 320, f"{self.at}: a window that does not exist: {self.window}")
        at, end = 0, len(raw) // 2 * 2
        while at < end:
            count = min(end - at, 2 * (x1 + 1 - self.x))
            need(self.y <= y1, f"{self.at}: more dots than the window {self.window} has")
            row = self.dots[self.y]
            if len(row) < 640 and x1 >= 240:
                row.extend(bytes(640 - len(row)))
            row[2 * self.x:2 * self.x + count] = raw[at:at + count]
            at += count
            self.x += count // 2
            if self.x > x1:
                self.x, self.y = x0, self.y + 1
        self.rest = raw[end:]

    def picture(self):
        """The visible dots, 565, as a person sees them: rows from the top, in the direction of the connector."""
        need(all(c in self.state for c in (0x11, 0x29, 0x21)), f"{self.at}: the screen is asleep, off or not inverted")
        need(self.state.get(0x3A, b"")[:1] in (b"\x55", b"\x05"), f"{self.at}: no 16 bits for a dot")
        turn = self.state.get(0x36, b"\0")[0]
        need(not turn & 0x08, f"{self.at}: red and blue are exchanged")
        rows = []
        for y in range(240):
            row = bytearray()
            for x in range(240):
                a, b = (319 - y if turn & 0x80 else y), (239 - x if turn & 0x40 else x)
                if turn & 0x20:  # rows and columns are exchanged
                    a, b = b, a
                row += self.dots[a][2 * b:2 * b + 2].ljust(2, b"\0")
            rows.append(bytes(row))
        return rows


def turned(rows):
    """The four ways to hold a picture."""
    dots = [[row[i:i + 2] for i in range(0, 480, 2)] for row in rows]
    for _ in range(4):
        yield [b"".join(row) for row in dots]
        dots = [list(row) for row in zip(*dots[::-1], strict=True)]


def in_565(picture):
    raw = picture.raw
    dots = [((raw[i] >> 3) << 11 | (raw[i + 1] >> 2) << 5 | raw[i + 2] >> 3).to_bytes(2, "big")
            for i in range(0, len(raw), 3)]
    return [b"".join(dots[i:i + 240]) for i in range(0, len(dots), 240)]


def play_station(flash, events, log, *options, before=(), ok=True):
    """[(time, word, rest)] of what `fwhost transmitter` prints."""
    text = "".join(f"{t} {what}\n" for t, what in sorted(events, key=lambda e: e[0]))
    r = fw(*before, "transmitter", flash, *options, "--chips", log, data=text.encode(), ok=ok, timeout=120)
    need(r.returncode in (0, 3), f"fwhost transmitter: {(r.stdout[-200:] + r.stderr[-200:]).decode(errors='replace')}")
    return [(int(t), word, " ".join(rest)) for t, word, *rest in
            (line.split(" ") for line in r.stdout.decode().splitlines())]


def judge_sender(what, site, number, air, shown, since, until, ppm=0, battery=185, slack=150):
    """In every cycle that lies in this time the station has sent its frame, at its place."""
    want = {}
    for k in range(air.next_cycle(since), air.next_cycle(until) - 1):
        want[k] = air.begin(k) + (2 * number - 1) * air.period // QUARTERS
    need(len(want) >= 8, f"{what}: the check has too few cycles")
    got = [(t, raw) for t, word, raw in shown if word == "sent" and since <= t < until]
    limit = slack + abs(ppm) * air.period / 1e6
    for k, end in want.items():
        near = [(t, raw) for t, raw in got if abs(t - end) < air.period / 2]
        need(len(near) == 1, f"{what}: {len(near)} frames in cycle {k}, at {end}")
        need(abs(near[0][0] - end) <= limit, f"{what}: the frame of cycle {k} ends {near[0][0] - end} us off")
        need(near[0][1].upper() == frame_hex(site, number, air.counter + k, battery),
             f"{what}: cycle {k}: sent {near[0][1]}")


@criterion("E4.K1", "stations and receiver set the radio alike and as the plan or map says, by the bytes to the chip")
def radio_bytes():
    kinds = [dict(FAST), dict(sf=12, bw_khz=125), dict(sf=11, bw_khz=250, tx_dbm=-3.5), dict(sf=7, bw_khz=500),
             dict(sf=9, bw_khz=250, tx_dbm=18.9), dict(sf=10, payload_bytes=33, tx_dbm=0),
             dict(sf=8, payload_bytes=255, sub_band="869.4-869.65")]
    with tempfile.TemporaryDirectory(dir=TEMP) as folder:
        folder = pathlib.Path(folder)

        def one(i):
            where = folder / f"r{i}"
            where.mkdir()
            radio = dict(kinds[i])
            site, plan = make_site(f"radio {i}", width=20.0, height=10.0, frames=2, **radio)
            other = {n: c for n, c in (("route.csv", route_of(site, [(1, 1), (9, 9)])[0]),)}
            log = where / "station.txt"
            flash = new_flash(where, 256 * 1024, {"plan.csv": plan, "station.txt": b"2\r\n"})
            air = Air(site, random.Random(i), loss=0)
            until = 14 * air.period
            events = [(0, "battery 3700"), *air.frames(range(13), silent=(2,)), (until, "off")]
            shown = play_station(flash, events, log, ok=False)
            chips = Chips(log, f"station with {radio}")
            chips.judge_radio(site)
            at_pins = [(round(t + 300 + frame_us(site)), now["bytes"].hex()) for t, how, now in chips.started
                       if how == "send"]
            printed = [(t, raw.lower()) for t, word, raw in shown if word == "sent"]
            need(len(printed) >= 4 and all(abs(a[0] - b[0]) <= 3 and a[1] == b[1]
                                           for a, b in zip(at_pins, printed, strict=False)),
                 f"{chips.what}: the pins say {at_pins[:2]}, printed is {printed[:2]}")

            log = where / "receiver.txt"
            rx = Receiver(new_flash(where, 512 * 1024, {"plan.csv": plan, **other}), "--chips", log, air=air)
            screen = rx.look(300_000)
            rx.open("Scan" if i % 2 else "Refresh walk")
            begun = rx.now
            screen = rx.look(2 * air.period + 1_100_000)
            rx.tap("middle")
            screen = rx.look(2 * air.period)
            need(any(re.fullmatch(r"[1-4] -\d+.*", t) for t in screen.texts), f"{radio}: heard is {screen.line!r}")
            rx.close()
            Chips(log, f"receiver with {radio}").judge_radio(site, begun - 1_000_000, sends=False)

        parallel(one, range(len(kinds)))

        # A walk with a map: its settings count, not those of the only plan, which is of another site.
        site, plan = make_site(width=20.0, height=10.0, frames=2, **FAST)
        other = make_site("far away", width=30.0, height=20.0, sf=8)[1]
        raw = map_with(map_of(folder, site), particles=100)
        log = folder / "map.txt"
        air = Air(site, random.Random(1), loss=0)
        rx = Receiver(new_flash(folder, 512 * 1024, {"map.bin": raw}), "--chips", log, air=air)
        rx.open("Walk")
        begun = rx.now
        rx.look(2 * air.period + 1_100_000)
        rx.tap("middle")
        need_signals(rx, site, rx.look(4 * air.period))
        rx.close()
        Chips(log, "a walk with a map").judge_radio(site, begun - 1_000_000, sends=False)

        # A plan in use before with other settings does not count for the walk.
        log = folder / "two.txt"
        rx = Receiver(new_flash(folder, 512 * 1024, {"map.bin": raw, "a.csv": plan, "b.csv": other}), "--chips", log,
                      air=Air(site, random.Random(1), loss=0))
        rx.open("Scan", plan="b.csv")
        rx.look(1_500_000)
        rx.tap("up")
        begun = rx.look(200_000) and rx.now
        rx.open("Walk", plan="a.csv")
        rx.look(1_500_000)
        rx.close()
        Chips(log, "a walk after a look at another plan").judge_radio(site, begun, sends=False)

        # Impossible radio settings in a map with a right checksum
        for change in ({"sf": 5}, {"sf": 13}, {"bandwidth": 0}, {"bandwidth": 62_500}, {"frequency": 915_000_000},
                       {"frequency": 0}, {"payload": 9}, {"period": 0}, {"period": 60}):
            flash = new_flash(folder, 512 * 1024, {"map.bin": map_with(raw, **change), "plan.csv": plan})
            r = fw("map", flash, "map.bin", ok=False)
            refusal(r, f"a map with {change}")
            rx = Receiver(flash, "--chips", folder / "bad.txt")
            rx.look(200_000)
            screen = rx.pick("Walk")[1]
            for _ in range(3):
                if screen.title == "WHICH MAP?":
                    screen = rx.pick("map.bin")[1]
            need(screen.has("MAP REFUSED") and screen.is_message, f"a map with {change}: {screen.line!r}")
            rx.close()


@criterion("E4.K2", "a station as a whole device sends at its moment, also while files are saved; its light is right",
           slow=True)
def station_device():
    with tempfile.TemporaryDirectory(dir=TEMP) as folder:
        folder = pathlib.Path(folder)
        site, plan = make_site(frames=2, **FAST)
        slow_site, slow_plan = make_site("slow", sf=9)
        faults = []

        def place(name, **content):
            where = folder / name
            where.mkdir()
            return where, new_flash(where, 512 * 1024, {n.replace("_", "."): c for n, c in content.items()})

        def at_its_place(job):
            number, delay, ppm, fast = job
            its, its_plan = (site, plan) if fast else (slow_site, slow_plan)
            name = f"station {number}, delay {delay}, {'fast' if fast else 'slow'}"
            where, flash = place(name.replace(", ", "-"), plan_csv=its_plan, station_txt=f" {number}\n".encode())
            air = Air(its, random.Random(str(job)), loss=0.05, damaged=True)
            cycles = 100 if fast else 25  # long enough for three patterns of the light
            until = air.begin(cycles)
            events = [(0, "battery 3700"), *air.frames(range(cycles), silent=(number,)), (until, "off")]
            shown = play_station(flash, events, where / "log", "--send-delay", delay, "--ppm", ppm, "--seed", number,
                                 ok=False)
            judge_sender(name, its, number, air, shown, 9 * air.period, until, ppm)
            chips = Chips(where / "log", name)
            chips.judge_radio(its)
            light = chips.light(5_000_000, until)
            need(light == number, f"{name}: the light says {light}")

        parallel(at_its_place, [(n, d, 0 if n == 1 else p, f) for n, d, p, f in (
            (1, 0, 0, True), (2, 1000, 30, True), (3, 300, -30, True), (4, 700, 30, True), (1, 900, 0, False),
            (4, 0, -30, False))])

        # Files are copied to a sending station; the new ones count when they are saved.
        def copied(job):
            number, erase = job
            name = f"copying to station {number}, erase {erase}"
            where, flash = place(f"copy{number}", plan_csv=plan, station_txt=b"%d" % number,
                                 **{f"old{i}_txt": bytes([i]) * 9000 for i in range(8)})
            new = where / "new.csv"
            new_site, new_plan = make_site("new place", width=70.0, frames=3, sf=8)
            new.write_bytes(new_plan)
            other = where / "other.txt"
            other.write_bytes(random.Random(2).randbytes(60_000))
            air = Air(site, random.Random(number), loss=0)
            copy = air.begin(20)
            events = [(0, "battery 3480"), *air.frames(range(200), silent=(number,)), (air.begin(12), "connect"),
                      (copy, f"copy other.txt {other}"), (copy + 300_000, f"copy plan.csv {new}")]
            saves = copy + 5_300_000
            events = [e for e in events if e[0] < saves + 2_000_000]  # so the saving is heard whole
            later = Air(new_site, random.Random(number), start=saves + 2_000_000, loss=0)
            events += later.frames(range(60), silent=(number,)) + [(later.begin(60), "eject"),
                                                                    (later.begin(62), "off")]
            shown = play_station(flash, events, where / "log", "--erase", erase, "--seed", 5, ok=False)
            said = [(t, w) for t, w, _ in shown if w != "sent"]
            need([w for _, w in said] in (["disk-on", "saved", "disk-off", "saved"], ["disk-on", "saved", "disk-off"]),
                 f"{name}: {said}")
            saved = said[1][0]
            need(saves - 100_000 <= saved <= saves + 6_000_000, f"{name}: saved at {saved}, expected about {saves}")
            judge_sender(name, site, number, air, shown, 9 * air.period, min(saves + 1_900_000, saved), battery=174)
            begin = max(later.start, saved) + 12 * later.period
            need(not [t for t, w, raw in shown if w == "sent" and t > saved + 200_000
                      and raw.lower().startswith(site.id)], f"{name}: frames of the old plan after saving")
            judge_sender(name, new_site, number, later, shown, begin, later.begin(59), battery=174)
            chips = Chips(where / "log", name)
            chips.judge_radio(site, 0, copy)
            chips.judge_radio(new_site, saved + 200_000, later.begin(59))
            for a, b, want in ((copy + 1_000_000, saves - 500_000, "on"),
                               (saved + 5_000_000, later.begin(59), number)):
                if b - a > 1_500_000:
                    light = chips.light(a, b)
                    need(light == want or b - a < 4_000_000 and want == number, f"{name}: the light says {light}, "
                                                                               f"not {want}, from {a} to {b}")
            found = files(flash)
            need(found["plan.csv"] == new_plan and found["other.txt"] == other.read_bytes() and len(found) == 11,
                 f"{name}: the files are {sorted(found)}")

        parallel(copied, [(1, 0), (2, 45), (4, 45)])

        # Missing and wrong files, a radio that fails or restarts
        def fault(job):
            name, content, trouble = job
            where, flash = place(name.replace(" ", "-"), **content)
            air = Air(site, random.Random(name), loss=0)
            good, number = where / "good", where / "number"
            good.write_bytes(plan)
            number.write_bytes(b"3")
            events, back = [(0, "battery 3700")], 20_000_000
            if trouble:
                events += [(0 if trouble == "from the start" else 8_000_000,
                            "radio restart" if trouble == "restart" else "radio off")]
                events += [] if trouble == "restart" else [(back, "radio on")]
                back = 8_000_000 if trouble == "restart" else back
            else:
                events += [(15_000_000, "connect"), (15_500_000, f"copy plan.csv {good}"),
                           (15_600_000, f"copy station.txt {number}")]
                back = 21_000_000
            cycles = (back + 40_000_000) // air.period
            until = air.begin(cycles)
            events += [*air.frames(range(cycles), silent=(3,)), (until, "off")]
            shown = play_station(flash, events, where / "log", ok=False)
            restarts = [t for t, e in events if e in ("radio restart", "radio on")]
            chips = Chips(where / "log", name, restarts)
            judge_sender(name, site, 3, air, shown, back + 10_000_000 + 12 * air.period, until)
            chips.judge_radio(site, back)
            light = chips.light(back + 15_000_000, until)
            need(light == 3, f"{name}: at the end the light says {light}")
            if trouble != "restart":
                begin = 5_000_000 if trouble in (None, "from the start") else 13_000_000
                light = chips.light(begin, 14_900_000 if not trouble else 19_900_000)
                need(light == "fast", f"{name}: during the fault the light says {light}")
                quiet = [t for t, w, _ in shown if w == "sent" and begin - 4_800_000 < t < min(back, 20_500_000)]
                need(not quiet, f"{name}: sends during the fault at {quiet[:3]}")

        both = {"plan_csv": plan, "station_txt": b"3\n"}
        for name, content, trouble in [
                ("no files", {}, None), ("no number", {"plan_csv": plan}, None),
                ("station 5", {"plan_csv": plan, "station_txt": b"5"}, None),
                ("a cut plan", {"plan_csv": plan[:-40], "station_txt": b"3"}, None),
                ("the radio fails", both, "later"), ("the radio is dead at first", both, "from the start"),
                ("the radio restarts", both, "restart")]:
            faults.append((name, content, trouble))
        parallel(fault, faults)


@criterion("E4.K3", "the receiver as a whole device: scan and walk through radio and pins, right pictures in time",
           slow=True)
def receiver_device():
    with tempfile.TemporaryDirectory(dir=TEMP) as folder:
        folder = pathlib.Path(folder)

        def scan_one(seed):
            where = folder / f"s{seed}"
            where.mkdir()
            site, plan = make_site(width=20.0, height=10.0, frames=20, **FAST)
            person = Scanner(where, seed, site, plan, ppm=[0, 60, -60][seed % 3], chips=True)
            person.work(24, 2)
            same_files(person.flash, person.model, person.what)
            field_scan(where, site, files(person.flash))

        def walk_one(seed):
            where = folder / f"w{seed}"
            where.mkdir()
            site, plan = make_site("fast", **FAST) if seed % 2 else make_site()
            route, places = route_of(site, [(5, 5), (55, 5), (55.5, 20.25), (10, 35), (0, 0), (60, 40), (30, 20)])
            content = {"plan.csv": plan, "map.bin": map_with(map_of(where, site), particles=100), "route.csv": route}
            kind = "Refresh walk" if seed == 2 else "Walk"
            names = ["--map", "map.bin"] if kind == "Walk" else ["--plan", "plan.csv"]
            person = Walker(where, seed, site, content, kind, ["--ppm", 30, *(["--erase", 45, "--calculate", 1500]
                                                                             if seed == 4 else [])], places, chips=True)
            person.power(loss=0.1)
            person.walk(14, [*names, "--route", "route.csv"], {})
            person.rx.close()
            same_files(person.flash, person.model, person.what)

        parallel(lambda job: job[0](job[1]), [(walk_one, 1), (walk_one, 2), (walk_one, 4), (scan_one, 1), (scan_one, 2),
                                              (scan_one, 3)])

        # The pictures on the real screen are those of `shot`, and they come fast enough.
        site, plan = make_site("fast", **FAST)
        content = {"plan.csv": plan, "map.bin": map_with(map_of(folder, site), particles=100),
                   "plan-2.csv": make_site()[1], "route.csv": route_of(site, [(5, 5), (55, 5), (30, 30)])[0]}
        log, shots = folder / "log", folder / "shots"
        shots.mkdir()
        rx = Receiver(new_flash(folder, 1 << 20, content), "--chips", log, "--shots", shots,
                      air=Air(site, random.Random(3), loss=0.02))
        taken = []

        def shot():
            """At a moment when nothing changes any more."""
            for _ in range(200):
                line = rx.look(3000).line
                count = len(rx.shown)
                rx.look(12_000)
                if len(rx.shown) == count:
                    break
            rx.send(rx.now + 1, f"shot p{len(taken)}")
            taken.append((rx.now, f"p{len(taken)}", line))
            rx.look(1)

        rx.look(400_000)
        shot()
        rx.tap("down")
        shot()
        rx.pick("Scan")
        shot()
        rx.pick("plan.csv")
        rx.look(1_500_000)
        shot()
        rx.tap("middle")
        shot()
        rx.tap("middle")
        rx.until(lambda s: s.has("STAND STILL"), 3_000_000)
        shot()
        rx.tap("down")
        shot()
        rx.pick("Finish scan")
        shot()
        rx.tap("down")
        rx.pick("Information")
        shot()
        rx.tap("middle")
        rx.open("Walk", plan="plan.csv", map="map.bin", route="route.csv")
        shot()
        rx.look(1_000_000)
        rx.tap("middle")
        rx.until(lambda s: re.fullmatch(r"\d+:\d\d", s.texts[0]), 5_000_000)
        walk_begins = rx.now
        for i in range(12):
            rx.look(2_300_000)
            if i in (2, 5, 7):
                rx.tap("middle")
            shot()
        walk_ends = rx.now
        rx.close()
        chips = Chips(log, "the screen")
        speed, *rest = chips.buses.get("screen", [0])
        need(rest == [3, 44, 43] and 1e6 <= speed <= 40e6, f"the bus of the screen: {chips.buses.get('screen')}")
        need([chips.inputs.get(n) for n in (2, 3, 4)] == ["pullup"] * 3, f"the pins of the buttons: {chips.inputs}")
        need(21 not in chips.pins, "GPIO21 is an output")
        panel, way = Panel(chips), None
        for t, name, line in taken:
            panel.play(t)
            want = in_565(Picture(shots, name))
            fits = [i for i, rows in enumerate(turned(panel.picture())) if rows == want]
            need(fits, f"{name}, {line!r}: the screen has not got the picture of 'shot', {different(panel, want)}")
            way = fits if way is None else [i for i in way if i in fits]
            need(way, f"{name}: the picture is turned in another way than before")
        panel.play(UNPRESSED)
        need(panel.bytes[0][0] < 1_000_000, "the screen stays dark for more than 1 s after power-up")
        used = sum(n for t, n in panel.bytes if walk_begins <= t < walk_ends) * 8 / speed
        used /= (walk_ends - walk_begins) / 1e6
        need(used <= 0.2, f"in a walk at the shortest period the screen takes {used:.0%} of the time")


def different(panel, want):
    least = min((sum(a != b for a, b in zip(rows, want, strict=True)) for rows in turned(panel.picture())))
    return f"{least} rows are different"


def request(number, text):
    """A request of the serial fallback as it arrives."""
    body = f"{number} {text}".encode()
    return "serial " + (b"\n@%08x " % zlib.crc32(body) + body + b"\n").hex()


def answers(lines):
    """{number: [answers]} from the bytes of the device."""
    found = {}
    for line in lines.split(b"\n"):
        whole = re.fullmatch(rb".*@([0-9a-fA-F]{8}) ((\d+) (.*?))\r?", line, re.S)
        if whole and int(whole[1], 16) == zlib.crc32(whole[2]):
            found.setdefault(int(whole[3]), []).append(whole[4].decode())
    return found


def putting(start, name, content):
    """The requests that bring a file, numbered from `start`."""
    import base64
    parts = [content[i:i + 3072] for i in range(0, len(content), 3072)]
    return [(start, f"put {len(content)} {zlib.crc32(content):08x} {name}"),
            *((start + 1 + i, f"data {i * 3072} {base64.b64encode(p).decode()}") for i, p in enumerate(parts)),
            (start + 1 + len(parts), "end")]


@criterion("E4.K4", "faults and side paths of the receiver: radio, jittering or low battery, files by the serial port")
def side_paths():
    with tempfile.TemporaryDirectory(dir=TEMP) as folder:
        folder = pathlib.Path(folder)
        site, plan = make_site(width=20.0, height=10.0, frames=20, **FAST)
        yard_plan = make_site("yard", width=30.0, height=10.0)[1]

        def hold(name, content, air=True, at_first=()):
            where = folder / name
            where.mkdir()
            flash = new_flash(where, 512 * 1024, content)
            rx = Receiver(flash, "--chips", where / "log", air=Air(site, random.Random(name), loss=0) if air else None)
            rx.flash, rx.path = flash, where / "log"
            for text in at_first:
                rx.send(0, text)
            return rx

        def weak(rx, seconds):
            begin = len(rx.shown)
            for _ in range(seconds * 2):
                rx.look(500_000)
            return any(s.has("BATTERY WEAK") for _, s in rx.shown[begin:])

        def battery(_):
            rx = hold("battery", {"plan.csv": plan}, air=False, at_first=["battery 3805"])
            screen = rx.look(10_000_000)
            need(abs(float(screen.volt[:-1]) - 3.805) <= 0.026, f"3.805 V: {screen.line!r}")
            begin = len(rx.shown)
            for i in range(300):
                rx.send(rx.now + 200_000, f"battery {3795 + 20 * (i % 2)}")
            rx.look(1)
            need(len(rx.shown) - begin <= 13, f"a jittering voltage changes the screen {len(rx.shown) - begin} times "
                                              "in 60 s")
            rx.send(rx.now + 1, "battery 3300")
            rx.send(rx.now + 100_000, "battery 3800")
            need(not weak(rx, 30), "a dip of 0.1 s makes the battery weak")
            rx.send(rx.now + 1, "battery 3440")
            need(weak(rx, 60), "a voltage of 3.44 V is not reported within 60 s")
            screen = rx.look()
            need(screen.is_message and screen.says("receiver 3.4"), f"a weak battery: {screen.line!r}")
            rx.ok()
            rx.close()

        def radio(_):
            rx = hold("dead at first", {"plan.csv": plan}, at_first=["radio off"])
            screen = rx.until(lambda s: s.is_message, 5_100_000)
            need(screen.has("RADIO FAILED"), f"a dead radio at power-up: {screen.line!r}")
            need(rx.ok().title == "RECEIVER", f"after RADIO FAILED: {rx.look().line!r}")
            rx.send(rx.now + 1, "radio on")
            on = [rx.now]
            rx.open("Scan")
            rx.look(10_000_000 + 2 * rx.air.period)
            rx.tap("middle")  # the signals stand on the next screen
            need_signals(rx, site, rx.look(100_000))
            need(not any(s.has("RADIO FAILED") for t, s in rx.shown if t > on[0]), "RADIO FAILED comes twice")
            # during a measurement
            rx.tap("middle")
            rx.until(lambda s: s.has("STAND STILL"), 3_000_000)
            rx.send(rx.now + 1, "radio off")
            screen = rx.look(1_000_000)
            need(screen.title == "SCAN" and screen.has("STAND STILL"), f"the radio fails: {screen.line!r}")
            screen = rx.until(lambda s: not s.has("STAND STILL"), 12_000_000)
            screen = rx.until(lambda s: s.is_message, 5_100_000)
            need(screen.has("RADIO FAILED"), f"after the measurement: {screen.line!r}")
            screen = rx.ok()
            need(screen.is_ready and screen.measurement == (1, 2), f"after RADIO FAILED the scan: {screen.line!r}")
            rx.send(rx.now + 1, "radio on")
            on.append(rx.now)
            rx.look(10_000_000 + 2 * rx.air.period)
            need_signals(rx, site, rx.look())
            rx.send(rx.now + 1, "radio restart")
            on.append(rx.now)
            rx.look(10_000_000 + 2 * rx.air.period)
            need_signals(rx, site, rx.look())
            need(rx.look().title == "SCAN", f"a restarted radio: {rx.look().line!r}")
            rx.off()
            for i, t in enumerate(on):
                Chips(rx.path, "after a fault", on).judge_radio(site, t, on[i + 1] if i + 1 < len(on) else UNPRESSED,
                                                                sends=False)

        def ask(rx, requests, after=30_000):
            """Sends requests one after the other; the last answer to each."""
            got, begin = [], len(rx.serial)
            for number, text in requests:
                rx.send(rx.now + after, request(number, text))
                for _ in range(100):
                    rx.look(5000)
                    said = [a for a in answers(b"".join(rx.serial[begin:])).get(number, []) if a != "busy"]
                    if said:
                        break
                need(said, f"no answer to {text[:40]!r}")
                got.append(said[-1])
            return got

        def serial(_):
            rx = hold("serial", {"plan.csv": plan})
            rx.look(300_000)
            free = rx.look().get(r"free (\d+\.\d) MB")
            blob = random.Random(1).randbytes(150_000)
            got = ask(rx, putting(1, "big.txt", blob))
            need(got[-1] == "done" and set(got[:-1]) == {"go"}, f"a file by the serial port: {set(got)}")
            now = rx.look(200_000).get(r"free (\d+\.\d) MB")
            need(now and free and float(now[0]) <= float(free[0]) - 0.1, f"free {free} MB before, {now} after")
            got = ask(rx, [(100, "delete plan.csv"), *putting(101, "neu.csv", yard_plan)])
            need(got[0] == got[-1] == "done", f"another plan: {got}")
            screen = rx.open("Scan")
            need(screen.has("nodes 8"), f"the new plan does not count: {screen.line!r}")
            got = ask(rx, [(200, f"put 5 {zlib.crc32(b'hello'):08x} no.txt"), (201, "delete big.txt"), (202, "list 0")])
            need(got[0].startswith("error") and got[1].startswith("error") and got[2].startswith("data "),
                 f"requests before a scan: {[g[:30] for g in got]}")
            need(rx.look().title == "SCAN", f"requests before a scan: {rx.look().line!r}")
            rx.tap("up")
            need(rx.look(100_000).title == "RECEIVER", f"back: {rx.look().line!r}")

            # The disk is there: it is taken over and goes.
            pc = folder / "pc.txt"
            pc.write_bytes(b"from the disk")
            rx.send(rx.now + 1000, "connect")
            need(rx.look(400_000).title == "USB DISK", f"connected: {rx.look().line!r}")
            rx.send(rx.now + 1000, f"copy disk.txt {pc}")
            rx.look(1_000_000)
            got = ask(rx, putting(300, "serial.txt", b"from the port"))
            need(got[-1] == "done", f"while the disk is there: {got}")
            screen = rx.look(200_000)
            if screen.is_message:
                need(screen.has("SAVED"), f"after the disk: {screen.line!r}")
                screen = rx.ok()
            need(screen.title == "RECEIVER", f"after the disk: {screen.line!r}")
            rx.off()
            found = files(rx.flash)
            need(sorted(found) == ["big.txt", "disk.txt", "neu.csv", "scan-001.csv", "serial.txt"]
                 and found["big.txt"] == blob and found["disk.txt"] == b"from the disk"
                 and found["serial.txt"] == b"from the port",
                 f"the files are {sorted(found)}")

        parallel(lambda job: job(0), [battery, radio, serial])


@criterion("E4.K5", "a station survives a power cut while it saves; flashes of the stages 0 to 3 open in both devices")
def device_flashes():
    with tempfile.TemporaryDirectory(dir=TEMP) as folder:
        folder = pathlib.Path(folder)
        site, plan = make_site(frames=2, **FAST)
        new_site, new_plan = make_site("new place", frames=3, **FAST)
        new = folder / "new.csv"
        new.write_bytes(new_plan)
        old = new_flash(folder, 256 * 1024, {"plan.csv": plan, "station.txt": b"2", "note.txt": b"n" * 5000})
        events = [(0, "battery 3700"), (100_000, "connect"), (300_000, f"copy plan.csv {new}"),
                  (7_000_000, "battery 3700")]
        copy = folder / "copy.bin"
        shutil.copy(old, copy)
        text = "".join(f"{t} {e}\n" for t, e in events).encode()
        total = operations("transmitter", copy, "--chips", folder / "log", data=text)
        need(files(copy)["plan.csv"] == new_plan and total >= 3, f"copying needs {total} operations")

        def cut(n):
            flash, log = folder / f"cut{n}.bin", folder / f"cut{n}.txt"
            shutil.copy(old, flash)
            play_station(flash, events, log, before=("--cut", n), ok=False)
            found = files(flash)
            need(found["plan.csv"] in (plan, new_plan) and found["station.txt"] == b"2"
                 and found["note.txt"] == b"n" * 5000 and len(found) == 3, f"cut {n}: files {sorted(found)}")
            now = site if found["plan.csv"] == plan else new_site
            air = Air(now, random.Random(n), loss=0)
            events_after = [(0, "battery 3700"), *air.frames(range(30), silent=(2,)), (air.begin(30), "off")]
            judge_sender(f"after cut {n}", now, 2, air, play_station(flash, events_after, log, ok=False),
                         9 * air.period, air.begin(30))
            flash.unlink()

        parallel(cut, cuts(total, 40))

        sets = sorted((ROOT / "firmware/tests/old-data").glob("stage-*"))
        need([s.name for s in sets][:4] == [f"stage-{i}" for i in range(4)], "sets of old data are gone")
        for one in sets:
            flash = folder / f"{one.name}.bin"
            flash.write_bytes(lzma.decompress((one / "flash.bin.xz").read_bytes()))
            _, *rows = (one / "expected.txt").read_text().splitlines()
            want = {n: (int(size), digest) for size, digest, n in (r.split(" ", 2) for r in rows)
                    if not n.startswith(".")}
            rx = Receiver(flash, "--chips", folder / "old.txt")
            need(rx.look(300_000).title == "RECEIVER", f"{one.name}: {rx.look().line!r}")
            rx.pick("Information")
            rx.close()
            play_station(flash, [(0, "battery 3700"), (3_000_000, "off")], folder / "old.txt", ok=False)
            found = {n: (len(c), hashlib.sha256(c).hexdigest()) for n, c in files(flash).items()}
            need(found == want, f"{one.name}: files {sorted(found)}")


IMAGES = ["receiver.bin", "transmitter.bin", "usb-disk.bin"]
TRIALS = ["buttons-trial.bin", "radio-trial.bin", "screen-trial.bin"]  # from stage 5 on


def latest_logs():
    """The logs of the run of firmware.yml on this version, and the digest of its artifact."""
    number = finished_run("firmware.yml", "firmware", ".github/workflows/firmware.yml")
    r = run("gh", "api", f"repos/{REPOSITORY}/actions/runs/{number}/logs", timeout=120)
    need(r.returncode == 0, f"the log of run {number} cannot be read: {r.stderr.decode()[-200:]}")
    logs = zipfile.ZipFile(io.BytesIO(r.stdout))
    listed = json.loads(run("gh", "api", f"repos/{REPOSITORY}/actions/runs/{number}/artifacts").stdout)["artifacts"]
    images = [a for a in listed if a["name"] == "firmware-images"]
    need(images, f"no artifact firmware-images in run {number}")
    return ([re.sub(r"\x1b\[[0-9;]*m", "", logs.read(n).decode(errors="replace")) for n in logs.namelist()],
            max(images, key=lambda a: a["created_at"])["digest"])


def emulated(texts, word):
    """The values of the lines `emulator WORD ...`, each line once."""
    found = []
    for text in texts:
        for line in re.findall(rf"^\S+Z emulator {word} (.*?)\s*$", text, re.M):
            found += [line.split(" ")] if line.split(" ") not in found else []
    return found


@criterion("E4.K6", "GitHub Actions leaves the images for the devices with pinned libraries; each starts in emulation")
def device_images():
    ini = (ROOT / "firmware/platformio.ini").read_text()
    for name in ("transmitter", "receiver", "usb-disk"):
        need(re.search(rf"^\[env:{name}\]", ini, re.M), f"platformio.ini has no environment {name}")
    for library in ("jgromes/RadioLib", "adafruit/Adafruit-ST7735-Library", "adafruit/Adafruit-GFX-Library"):
        need(re.search(rf"github\.com/{library}(\.git)?#", ini, re.I), f"platformio.ini does not pin {library}")
    judge_images(IMAGES, others=TRIALS)


def judge_images(images, others=()):
    """The artifact holds these images, and no more than `others` besides; each has run in the emulator."""
    texts, digest = latest_logs()
    facts = uploaded_facts(texts, digest)
    listed = sorted(set(re.findall(r"^\S+Z image (\S+) \d+\s*$", facts, re.M)))
    need(set(images) <= set(listed) <= {*images, *others}, f"the artifact holds {listed}")
    for name in listed:
        check_image(facts, name)
    ran = {name: list(map(int, rest)) for name, *rest in emulated(texts, "image")}
    need(sorted(ran) == listed, f"in the emulator ran {sorted(ran)}")
    for name, (seconds, starts, faults) in ran.items():
        need(seconds >= 30 and starts == 1 and faults == 0,
             f"{name} in the emulator: its main loop ran {seconds} s, {starts} starts, {faults} faults")


@criterion("E4.K7", "in the emulator, with real tasks and flash, a station sends, and scan and walk are accepted")
def in_emulator():
    import base64
    need((ROOT / "firmware/tests/emulator.py").is_file(), "firmware/tests/emulator.py does not exist")
    texts, _ = latest_logs()
    held = {"receiver": {}, "transmitter": {}}
    for device, name, at, *raw in sorted(emulated(texts, "file"), key=lambda x: int(x[2])):
        before = held[device].setdefault(name, b"")
        need(len(before) == int(at), f"the log lacks a part of {name} at {len(before)}, there is {at}")
        held[device][name] += base64.b64decode(raw[0]) if raw else b""
    ends = {device: list(map(int, rest)) for device, *rest in emulated(texts, "end")}
    need(ends == {"receiver": [1, 0], "transmitter": [1, 0]}, f"starts and faults: {ends}")
    memory = {device: int(free) for device, free in emulated(texts, "memory")}
    need(sorted(memory) == ["receiver", "transmitter"] and min(memory.values()) >= 30_000, f"free memory: {memory}")
    stacks = emulated(texts, "stack")
    need({s[0] for s in stacks} == set(held) and all(int(s[2]) >= 800 for s in stacks), f"free stacks: {stacks}")

    content = held["receiver"]
    with tempfile.TemporaryDirectory(dir=TEMP) as folder:
        folder = pathlib.Path(folder)
        site, plan = make_site("emulator", width=10.0, height=10.0, frames=5, **FAST)
        need(content.get("plan.csv") == plan, f"the receiver does not hold the plan of the site 'emulator': "
                                              f"{sorted(content)}")
        done = {tuple(m[:2]) for m in measurements(content, site) if m[2]}
        need(done == set(every(site)), f"measured are {len(done)} of {len(every(site))}")
        field_scan(folder, site, content)
        rows = [m[3] for m in measurements(content, site) if m[2]]
        share = sum(map(len, rows)) / (4 * site.frames_per_direction * len(rows))
        need(share >= 0.98, f"only {share:.0%} of the frames are recorded")
        walks = {n: c for n, c in content.items() if n.startswith("walk-")}
        raw_map = next((c for c in content.values() if c.startswith(b"LMAP")), None)
        need(len(walks) == 1 and raw_map, f"walks {sorted(walks)}, a map: {bool(raw_map)}")
        walk = next(iter(walks.values()))
        text = walk.decode()
        need(len(re.findall(r"^\d+,live,", text, re.M)) >= 10, "a walk with fewer than 10 positions")
        need(len(re.findall(r"^\d+,point,", text, re.M)) >= 2, "a walk with fewer than 2 presses")
        need(re.search(r"^\d+,end,.*\n\Z", text, re.M), "the walk has no end")
        from lorasim.device_map import parse_device_map
        field_walk(folder, walk, site, parse_device_map(raw_map))
    sent = [bytes.fromhex(x[0]) for x in emulated(texts, "sent")]
    need(len(sent) >= 50, f"the station has sent {len(sent)} frames")
    counters = [int.from_bytes(raw[5:9], "big") for raw in sent]
    need(all(raw[:4].hex() == site.id and raw[4] == sent[0][4] for raw in sent), "frames of another site or station")
    need(counters == sorted(counters) and counters[-1] - counters[0] <= len(counters) * 1.1,
         f"the counters of the station: {counters[:5]} ... {counters[-3:]}")

# --- stage 5 ---------------------------------------------------------------------------------------------------------

def play_trial(name, events, log, *options):
    """[(time, word, rest)] of what `fwhost NAME-trial` prints; `text` is a line at the serial port."""
    text = "".join(f"{t} {what}\n" for t, what in sorted(events, key=lambda e: e[0]))
    r = fw(f"{name}-trial", *options, "--chips", log, data=text.encode(), timeout=120)
    shown = []
    for line in r.stdout.decode().splitlines():
        t, word, *rest = line.split(" ", 2)
        shown.append((int(t), word, rest[0] if rest else ""))
    return shown


def typed(text):
    return f"serial {(text + chr(13)).encode().hex()}"


def said(shown, pattern, since=0, until=UNPRESSED):
    """[(time, match)] of the lines of text that fit."""
    found = [(t, re.fullmatch(pattern, text)) for t, word, text in shown if word == "text" and since <= t < until]
    return [(t, m) for t, m in found if m]


def lines_of(shown):
    return [text for _, word, text in shown if word == "text"]


def judge_played_chip(log, what, fails=False):
    """The played chip behaves like the real one: after a reset its errors tell a missing clock until they are
    cleared, and a command that fails for want of the clock is told in the status."""
    fresh, asked, failed = False, 0, False
    for line in log.read_text().splitlines():
        _, word, *rest = line.split(" ")
        if word == "pin" and rest == ["42", "0"]:
            fresh = True
        if word != "radio":
            continue
        out, back = bytes.fromhex(rest[0]), bytes.fromhex(rest[1])
        failed = failed or len(back) > 1 and back[1] & 0x0E == 0x0A
        if out[0] == 0x17 and fresh:
            need(back[3] & 0x20, f"{what}: after a reset the played chip does not tell that its clock had no supply")
            fresh, asked = False, asked + 1
        elif out[0] == 0x07:
            need(not fresh, f"{what}: the errors are cleared after a reset without a look at them")
    need(asked, f"{what}: the errors of the chip are never read")
    need(failed or not fails, f"{what}: the played chip never says 'command failed'")


OK_LINES = [r"chip: ok", r"clock 1\.8 V: ok", r"clock 3\.0 V: ok", r"end of sending: ok", r"send delay: (\d+) us",
            r"RESULT: ok"]


@criterion("E5.K1", "the radio trial tells whether the chip answers, its clock runs and sending works, and what fails")
def radio_trial():
    cases = [("good", [], 300, []), ("another delay", [], 700, []),
             ("no chip", [(0, "radio off")], 300, ["chip: no answer"]),
             ("a clock for 3.0 V", [(0, "clock 3000")], 300, [r"clock 1\.8 V: FAILED.*"]),
             ("no clock", [(0, "clock 5000")], 300, [r"clock 1\.8 V: FAILED.*", r"clock 3\.0 V: FAILED.*"]),
             ("no interrupt", [(0, "dio1 off")], 300, ["end of sending: FAILED.*"])]

    def one(case):
        name, events, delay, faults = case
        log = folder / f"{name.replace(' ', '-')}.txt"
        shown = play_trial("radio", [*events, (30_000_000, "off")], log, "--send-delay", delay)
        need(lines_of(shown)[:1] and lines_of(shown)[0].startswith("start: "), f"{name}: begins {lines_of(shown)[:2]}")
        need(sum(w == "sent" for _, w, _ in shown) <= 3, f"{name}: a test sends more than 3 frames")
        results = said(shown, "RESULT: .*")
        need(len(results) == 1 and results[0][0] <= 15_000_000, f"{name}: results {[m[0] for _, m in results]}")
        chips = Chips(log, name)
        if name in ("good", "a clock for 3.0 V"):
            judge_played_chip(log, name, fails=name != "good")
        light = chips.light(results[0][0] + 1_000_000, 30_000_000)
        if not faults:
            for pattern in OK_LINES:
                need(len(said(shown, pattern)) == 1, f"{name}: no line {pattern!r} in {lines_of(shown)}")
            measured = int(said(shown, OK_LINES[4])[0][1][1])
            need(abs(measured - delay) <= 50, f"{name}: a send delay of {measured} us instead of {delay}")
            need(light == "on", f"{name}: the light says {light}")
            need(chips.clocks == {2, 6}, f"{name}: tried the voltages {chips.clocks} of the clock, not 1.8 and 3.0 V")
            need(chips.started[-1][1] == "listen", f"{name}: does not listen afterwards")
            chips.judge_radio(trial_site(9), chips.started[-1][0], sends=False)
        else:
            need(results[0][1][0].startswith("RESULT: FAILED, "), f"{name}: {results[0][1][0]}")
            for pattern in faults:
                need(len(said(shown, pattern)) == 1, f"{name}: no line {pattern!r} in {lines_of(shown)}")
            need(light == "fast", f"{name}: the light says {light}")
            if name == "a clock for 3.0 V":
                need(said(shown, OK_LINES[2]) and "3.0 V" in results[0][1][0], f"{name}: {lines_of(shown)}")

    with tempfile.TemporaryDirectory(dir=TEMP) as folder:
        folder = pathlib.Path(folder)
        parallel(one, cases)
        # after a repair, without switching off; `log` shows everything once more
        shown = play_trial("radio", [(0, "radio off"), (20_000_000, "radio on"), (21_000_000, typed("again")),
                                     (50_000_000, typed("log")), (52_000_000, "off")], folder / "again.txt")
        need(said(shown, "RESULT: ok", 21_000_000, 40_000_000), f"tried again: {lines_of(shown)}")
        first = [x for t, w, x in shown if w == "text" and t < 50_000_000]
        again = [x for t, w, x in shown if w == "text" and t >= 50_000_000]
        need([x for x in again if x in first] == first, f"'log' shows {again}")


def trial_site(sf):
    return make_site("trial", sf=sf, bw_khz=125, tx_dbm=14, payload_bytes=10, sub_band="869.4-869.65")[0]


@criterion("E5.K2", "two boards with the radio trial answer each other: signal both ways, and how late a frame is told")
def two_radios():
    def one(case):
        sf, late = case
        end = {7: 40_000_000, 9: 60_000_000, 12: 240_000_000}[sf]
        where = folder / str(sf)
        where.mkdir()
        both = [(16_000_000, typed(f"sf {sf}"))] if sf != 9 else []
        ask = [*both, (18_000_000, typed("ping")), (end, "off")]
        alone = play_trial("radio", ask, where / "alone.txt", "--late", late)
        asked = [(t, x) for t, w, x in alone if w == "sent" and t > 18_000_000]
        need(len(asked) == 10 and all(len(x) == 20 for _, x in asked), f"SF {sf}: asks {len(asked)} times")
        need(said(alone, "PING: 0 of 10 answered.*"), f"SF {sf}: alone {lines_of(alone)[-3:]}")
        begins = [b[0] - a[0] for a, b in zip(asked, asked[1:], strict=False)]
        need(all(9.99 <= x / frame_us(trial_site(sf)) <= 12.01 for x in begins), f"SF {sf}: asks every {begins} us")

        heard = [(t, f"frame {x} 151 -20") for t, x in asked]
        other = play_trial("radio", [*both, *heard, (end, "off")], where / "other.txt", "--late", late, "--seed", 5)
        answers = [(t, x) for t, w, x in other if w == "sent" and t > 18_000_000]
        need(len(answers) == 10, f"SF {sf}: the other board answers {len(answers)} of 10")
        lost = answers[:3] + answers[4:]
        shown = play_trial("radio", [*ask, *((t, f"frame {x} 101 24") for t, x in lost)], where / "asks.txt",
                           "--late", late)
        need([x for t, w, x in shown if w == "sent" and t > 18_000_000] == [x for _, x in asked],
             f"SF {sf}: the answers change the questions")
        good = said(shown, r"ping (\d+): here (-\d+) dBm, (-?\d+\.\d) dB, there (-\d+) dBm, (-?\d+\.\d) dB")
        need([int(m[1]) for _, m in good] == [1, 2, 3, 5, 6, 7, 8, 9, 10], f"SF {sf}: {lines_of(shown)[-12:]}")
        need(all(m.groups()[1:] == ("-51", "6.0", "-76", "-5.0") for _, m in good), f"SF {sf}: {good[0][1][0]!r}")
        need(len(said(shown, "ping 4: no answer")) == 1, f"SF {sf}: the lost answer is not told")
        total = said(shown, r"PING: 9 of 10 answered, a frame is told (-?\d+) us late")
        need(len(total) == 1 and abs(int(total[0][1][1]) - late) <= 100,
             f"SF {sf}: {[x for x in lines_of(shown) if x.startswith('PING')]} instead of {late} us")
        Chips(where / "asks.txt", f"asks with SF {sf}").judge_radio(trial_site(sf), 18_000_000)
        Chips(where / "other.txt", f"answers with SF {sf}").judge_radio(trial_site(sf), 18_000_000)

    with tempfile.TemporaryDirectory(dir=TEMP) as folder:
        folder = pathlib.Path(folder)
        parallel(one, [(7, 0), (9, 1600), (12, 30_000)])


WHITE, RED, GREEN, BLUE, YELLOW = b"\xff\xff", b"\xf8\0", b"\x07\xe0", b"\0\x1f", b"\xff\xe0"


def judge_edges(what, rows, glyphs):
    """The picture `edges`: a white line all around, four coloured squares, an arrow up and the word `up`."""
    dot = [[row[i:i + 2] for i in range(0, 480, 2)] for row in rows]
    around = {*dot[0], *dot[239], *(row[0] for row in dot), *(row[239] for row in dot)}
    need(around == {WHITE}, f"{what}: the outermost dots are {[x.hex() for x in around][:4]}")
    second = {*dot[1][1:239], *dot[238][1:239], *(row[1] for row in dot[1:239]), *(row[238] for row in dot[1:239])}
    need(second == {b"\0\0"}, f"{what}: the dots beside them are {[x.hex() for x in second][:4]}")
    for name, color, y, x in (("upper left", RED, 10, 10), ("upper right", GREEN, 10, 190),
                              ("lower left", BLUE, 190, 10), ("lower right", YELLOW, 190, 190)):
        square = {c for row in dot[y:y + 40] for c in row[x:x + 40]}
        need(square == {color}, f"{what}: the square at the {name} is {[c.hex() for c in square][:4]}")
    lit = [[x for x in range(60, 180) if row[x] == WHITE] for row in dot[60:140]]
    arrow = lit[next((i for i, x in enumerate(lit) if x), 0):]
    while arrow and not arrow[-1]:
        arrow.pop()
    need(len(arrow) >= 40 and all(x and len(x) == x[-1] - x[0] + 1 and abs(x[0] + x[-1] - 239) <= 2 for x in arrow),
         f"{what}: no arrow that is whole and in the middle")
    wide = [len(x) for x in arrow]
    need(wide[0] <= 9 and max(wide) >= 40 and wide.index(max(wide)) <= len(wide) / 2 and wide[-1] <= max(wide) / 2,
         f"{what}: the arrow does not point up, its rows are {wide} dots wide")
    for i, c in enumerate("up"):
        for y in range(24):
            for x in range(15):
                want = glyphs[5 * ord(c) + x // 3] >> y // 3 & 1
                need(dot[148 + y][103 + 18 * i + x] == (WHITE if want else b"\0\0"), f"{what}: the word 'up' is wrong")


@criterion("E5.K3", "the screen trial shows the edges, the way up, the colours and fine dots, and can be turned")
def screen_trial():
    plain = {"red": RED, "green": GREEN, "blue": BLUE, "white": WHITE}
    names, glyphs = ["edges", *plain, "dots"], font()
    with tempfile.TemporaryDirectory(dir=TEMP) as folder:
        folder = pathlib.Path(folder)
        rx = Receiver(new_flash(folder, 512 * 1024, {}), "--chips", folder / "receiver.txt")
        rx.look(2_000_000)
        rx.close()
        usual = Panel(Chips(folder / "receiver.txt", "the receiver"))
        usual.play(2_000_000)
        usual.picture()

        def one(turns):
            events = [(2_000_000, typed(f"rotation {turns}"))] if turns else []
            log = folder / f"{turns}.txt"
            shown = play_trial("screen", [*events, (60_000_000, "off")], log)
            chips = Chips(log, f"rotation {turns}", radio=False)
            need(chips.buses.get("screen", [0])[0] <= 40e6 and chips.buses["screen"][1:] == [3, 44, 43],
                 f"the bus of the screen: {chips.buses.get('screen')}")
            panel = Panel(chips)
            seen = said(shown, r"picture ([1-6]) (\w+), (\d+) ms", 2_000_000 if turns else 0)
            need(seen and seen[0][0] <= (2_500_000 if turns else 1_500_000) and seen[0][1][2] == "edges",
                 f"begins with {[m[0] for _, m in seen[:1]]}")
            need({m[2] for _, m in seen} == set(names) and all(names[int(m[1]) - 1] == m[2] for _, m in seen),
                 f"the pictures {sorted({m[0] for _, m in seen})}")
            need(all(3e6 <= b[0] - a[0] <= 8e6 for a, b in zip(seen, seen[1:], strict=False)), "not 3 to 8 s for each")
            for t, m in seen[:7]:
                panel.play(t + 2_500_000)
                rows, what = panel.picture(), f"rotation {turns}, picture {m[2]}"
                if m[2] == "edges":
                    edges = rows
                    ways = [w for w in turned(rows) if w[10][20:22] == RED]  # how the panel is built in is not known
                    need(len(ways) == 1, f"{what}: no red square, or several")
                    judge_edges(what, ways[0], glyphs)
                elif m[2] == "dots":
                    need(set(rows) == {(WHITE + b"\0\0") * 120, (b"\0\0" + WHITE) * 120} and
                         all(a != b for a, b in zip(rows, rows[1:], strict=False)), f"{what}: not every second dot")
                else:
                    need(set(rows) == {plain[m[2]] * 240}, f"{what}: not one colour")
            need(turns or panel.state.get(0x36, b"\0")[:1] == usual.state.get(0x36, b"\0")[:1],
                 "rotation 0 is not that of the receiver")
            return edges

        pictures = parallel(one, range(4))
        for turns, rows in enumerate(pictures):
            need(list(turned(pictures[0]))[turns] == rows,
                 f"rotation {turns} is not the picture turned {turns} times to the right")


@criterion("E5.K4", "the buttons trial names each button, counts its bounces, and shows the voltage of the battery")
def buttons_trial():
    with tempfile.TemporaryDirectory(dir=TEMP) as folder:
        folder = pathlib.Path(folder)
        events, want, t, rng = [(0, "battery 3900")], [], 5_037_000, random.Random(7)
        for button in ("up", "middle", "down", "down", "up"):
            bounces, held = rng.randrange(0, 4), rng.randrange(60, 900) * 1000
            at = t
            for _ in range(bounces):
                events += [(at, f"low {button}"), (at + 700, f"high {button}")]
                at += 1500
            events += [(at, f"low {button}"), (t + held, f"high {button}")]
            want.append((button, t, t + held, 2 * bounces + 2))
            t += 2_000_000
        events += [(20_000_000, "battery 3500"), (40_000_000, "off")]
        shown = play_trial("buttons", events, folder / "log.txt")
        pressed = said(shown, "(up|middle|down) pressed")
        released = said(shown, r"(up|middle|down) released after (\d+) ms, (\d+) changes")
        need([m[1] for _, m in pressed] == [w[0] for w in want] == [m[1] for _, m in released],
             f"told are {lines_of(shown)}")
        for (button, begin, end, changes), (a, _), (b, m) in zip(want, pressed, released, strict=True):
            need(0 <= a - begin <= 100_000 and 0 <= b - end <= 200_000, f"{button} at {begin}: told at {a} and {b}")
            need(abs(int(m[2]) - (end - begin) / 1000) <= 2 and int(m[3]) == changes, f"{button} at {begin}: {m[0]!r}")
        done = said(shown, "RESULT: ok")
        need(len(done) == 1 and want[2][2] <= done[0][0] <= want[2][2] + 300_000, f"RESULT at {[t for t, _ in done]}")
        volts = [(t, float(m[1])) for t, m in said(shown, r"battery (\d\.\d\d) V")]
        need(volts and volts[0][0] <= 8_000_000 and abs(volts[0][1] - 3.9) <= 0.02, f"battery {volts[:1]}")
        need(abs(volts[-1][1] - 3.5) <= 0.02 and len(volts) <= 8, f"battery {volts}")
        chips = Chips(folder / "log.txt", "buttons", radio=False)
        need([chips.inputs.get(n) for n in (2, 3, 4)] == ["pullup"] * 3 and 21 not in chips.pins, f"{chips.inputs}")
        for button, begin, end, _ in want:
            if end - begin > 150_000:
                need(chips.light(begin + 110_000, end) == "on", f"the light is not lit while {button} is pressed")
            need(chips.light(end + 200_000, end + 600_000) == "off", f"the light stays on after {button}")

        shown = play_trial("buttons", [(0, "low middle"), (6_000_000, "high middle"), (7_000_000, "low middle"),
                                       (7_500_000, "high middle"), (10_000_000, "off")], folder / "stuck.txt")
        need(len(said(shown, "middle is held down since the start", 0, 4_000_000)) == 1 and
             not said(shown, "RESULT: .*") and [t >= 7_000_000 for t, _ in said(shown, "middle pressed")] == [True] and
             len(said(shown, r"middle released after (498|499|500|501|502) ms, 2 changes")) == 1,
             f"a button that is down at the start: {lines_of(shown)}")
        light = Chips(folder / "stuck.txt", "a button down since the start", radio=False).light(200_000, 6_000_000)
        need(light == "off", f"a button that is down since the start lights the light: {light}")


@criterion("E5.K5", "GitHub Actions leaves all six images, and each starts in the emulator")
def all_images():
    ini = (ROOT / "firmware/platformio.ini").read_text()
    for name in TRIALS:
        need(re.search(rf"^\[env:{name[:-4]}\]", ini, re.M), f"platformio.ini has no environment {name[:-4]}")
    judge_images([*IMAGES, *TRIALS])


@criterion("E5.K6", "station and receiver tell a radio that starts but never sends, or whose clock stands still")
def silent_radio():
    with tempfile.TemporaryDirectory(dir=TEMP) as folder:
        folder = pathlib.Path(folder)
        site, plan = make_site(width=20.0, height=10.0, frames=2, **FAST)
        wait = 10_000_000 + 12 * site.period_ms * 1000

        def station(case):
            name, fault, repair = case
            where = folder / name
            where.mkdir()
            flash = new_flash(where, 512 * 1024, {"plan.csv": plan, "station.txt": b"2\n"})
            broken, good = 20_000_000, 50_000_000
            air = Air(site, random.Random(3), loss=0)
            events = [(0, "battery 3900"), *air.frames(range(int(90e6 / air.period)), silent=(2,)), (90_000_000, "off")]
            if name == "restarts":
                events += [(t, "radio restart") for t in range(broken, 80_000_000, 15_000_000)]
            elif name == "alone":
                events = [events[0], events[-1]]
            else:
                events += [(broken, fault), (good, repair)]
            shown = play_station(flash, events, where / "log.txt", ok=False)
            chips = Chips(where / "log.txt", name)
            need(chips.light(5_000_000, broken) == 2, f"{name}: the light before it: {chips.light(5_000_000, broken)}")
            if not fault:
                need(chips.light(broken, 88_000_000) == 2, f"{name}: the light tells a fault that is none")
                need(sum(w == "sent" for _, w, _ in shown) >= 200, f"{name}: does not send")
                return
            need(chips.light(broken + wait, good) == "fast",
                 f"{name}: the light says {chips.light(broken + wait, good)}, although nothing is sent")
            need(chips.light(good + wait, 89_000_000) == 2, f"{name}: the light after the repair is wrong")
            need(sum(w == "sent" for t, w, _ in shown if t > good + wait) >= 60, f"{name}: does not send again")

        def receiver(_):
            rx = Receiver(new_flash(folder, 512 * 1024, {"plan.csv": plan}), "--chips", folder / "rx.txt",
                          air=Air(site, random.Random(4), loss=0))
            rx.send(0, "clock 3000")
            rx.look(11_000_000)
            if not rx.look().is_message:  # in the main menu it need not try to listen
                rx.open("Scan")
                rx.until(lambda s: s.is_message, 10_100_000)
            need(rx.look().has("RADIO FAILED"), f"a radio whose clock stands still: {rx.look().line!r}")
            rx.send(rx.now + 1, "clock 1700")
            if rx.ok().title == "RECEIVER":
                rx.open("Scan")
            rx.look(10_000_000 + 2 * rx.air.period)
            rx.tap("middle")  # the signals stand on the next screen
            need_signals(rx, site, rx.look(100_000))
            rx.close()

        parallel(lambda job: job[0](job[1]), [
            (station, ("clock", "clock 3000", "clock 1700")), (station, ("interrupt", "dio1 off", "dio1 on")),
            (station, ("restarts", "", "")), (station, ("alone", "", "")), (receiver, None)])


MESSAGES = ["RADIO FAILED", "MEMORY FAILED", "MEMORY FULL", "BATTERY WEAK", "NOT SAVED", "NOTHING SAVED", "NO NEW FILE",
            "OTHER SITE", "OTHER PERIOD", "PLAN REFUSED", "MAP REFUSED", "ROUTE REFUSED", "NO PLAN", "NO MAP",
            "NO ROUTE", "NO DISK", "TOO SLOW", "24 HOURS OVER", "READING", "SAVING", "PLEASE WAIT", "STAND STILL",
            "GET READY"]
WIRES = {"SCL": ("D7", 44), "SDA": ("D6", 43), "RES": ("D5", 6), "DC": ("D4", 5), "up": ("D1", 2), "middle": ("D2", 3),
         "down": ("D3", 4), "battery": ("D0", 1)}


@criterion("E5.K7", "the instructions name every image, wire, message, library and answer of the trials as in code")
def instructions():
    text = (ROOT / "firmware/README.md").read_text(encoding="utf-8")
    rows = [[c.strip() for c in line.strip().strip("|").split("|")] for line in text.splitlines()
            if line.lstrip().startswith("|")]
    for name in [*IMAGES, *TRIALS]:
        need(any(f"`{name}`" in row[0] for row in rows), f"no row of a table tells what {name} is for")
    need(re.search(r"esptool(\.exe)? --chip esp32s3 --port COM\d+ write-flash 0x0 \S+\.bin", text), "no flash command")
    for part, (pin, gpio) in WIRES.items():
        need(any(re.search(rf"\b{part}\b", row[0], re.I) and any(re.search(rf"\b{pin}\b", c) for c in row[1:]) and
                 any(re.search(rf"\bGPIO ?{gpio}\b", c) for c in row[1:]) for row in rows),
             f"the wiring: no row for {part}, {pin}, GPIO{gpio}")
    code = "".join(p.read_text(encoding="utf-8") for p in (ROOT / "firmware").rglob("*.cpp") if ".pio" not in p.parts)
    for message in MESSAGES:
        need(message in code, f"the check itself is wrong: {message}")
        need(f"`{message}`" in text, f"the message {message} is not explained")
    for line in ("RESULT: ok", "RESULT: FAILED", "chip: no answer", "clock 1.8 V: FAILED", "end of sending: FAILED",
                 "no answer", "is held down since the start"):
        need(line in text, f"the answer {line!r} of a trial is not explained")
    need(re.search(r"`rotation [0-3]`", text), "the word 'rotation N' for a trial is not explained")
    for word in ("again", "ping", "sf 7", "log"):
        need(f"`{word}`" in text, f"the word {word!r} for a trial is not explained")
    for constant in ("SCREEN_ROTATION", "CLOCK_SUPPLY"):
        need(f"`{constant}`" in text, f"what to do with the result of a trial: {constant}")
    for thing in ("station.txt.txt", "plan.csv", "map.bin", "route.csv", "antenna", "serial_files.py"):
        need(thing in text, f"{thing} is not mentioned")
    ini = (ROOT / "firmware/platformio.ini").read_text()
    for address, commit in re.findall(r"^\s+https://github\.com/([\w./-]+?)(?:\.git)?#([0-9a-f]{40})", ini, re.M):
        need(any(address.lower() in " ".join(row).lower() and commit[:7] in " ".join(row) for row in rows),
             f"the table of licences lacks {address} at {commit[:7]}")

    def anchor(title):
        plain = re.sub(r"\[([^]]*)\]\([^)]*\)", r"\1", title).strip().lower()
        return re.sub(r"[^\w\- ]", "", plain).replace(" ", "-")
    def without_code(page):
        return re.sub(r"^\s*```.*?^\s*```", "", page, flags=re.M | re.S)
    for target in re.findall(r"\]\(([^)\s]+)\)", without_code(text)):
        if not re.match(r"https?:", target):
            name, _, title = target.partition("#")
            path = ROOT / "firmware" / name if name else ROOT / "firmware/README.md"
            need(path.exists(), f"a link to {target}, which does not exist")
            if title and path.suffix == ".md":
                titles = re.findall(r"^#+ (.*)$", without_code(path.read_text(encoding="utf-8")), re.M)
                need(title in {anchor(t) for t in titles}, f"a link to {target}, which is no title")


@criterion("E5.K8", "README.md and docs/device-files.md say where the firmware is, in the words the user has approved")
def approved_documents():
    for name in APPROVED:
        need((ROOT / name).read_text(encoding="utf-8").rstrip("\n") == approved_text(name)[1].rstrip("\n"),
             f"{name} does not hold the approved text")



@criterion("E5.K9", "after a change of the two lines for the clock and the way up, devices, trials and tests follow",
           slow=True)
def other_constants():
    global _host
    copy = pathlib.Path(tempfile.mkdtemp(prefix="changed-", dir=TEMP))
    for name in [*git("ls-files").splitlines(), *git("ls-files", "--others", "--exclude-standard").splitlines()]:
        if not name.startswith(".autopilot/") and (ROOT / name).is_file():
            (copy / name).parent.mkdir(parents=True, exist_ok=True)
            shutil.copy(ROOT / name, copy / name)
    (copy / "firmware/.deps").symlink_to(ROOT / "firmware/.deps")
    pins = copy / "firmware/common/pins.h"
    text = pins.read_text(encoding="utf-8")
    for old, new in (("constexpr int SCREEN_ROTATION = 0;", "constexpr int SCREEN_ROTATION = 1;"),
                     ("constexpr float CLOCK_SUPPLY = 1.8;", "constexpr float CLOCK_SUPPLY = 3.0;")):
        need(text.count(old) == 1, f"common/pins.h has no line '{old}'")
        text = text.replace(old, new)
    pins.write_text(text, encoding="utf-8")

    usual_host = host()
    r = run(sys.executable, copy / "firmware/tests/build_host.py", "--out", copy / "build", timeout=300, cwd=copy)
    need(r.returncode == 0, f"with the other constants build_host.py fails: {r.stderr.decode()[-400:]}")
    changed_host = pathlib.Path(r.stdout.decode().strip().splitlines()[-1])
    site, plan = make_site(width=20.0, height=10.0, frames=2, **FAST)
    content = {"plan.csv": plan, "station.txt": b"2\n"}
    pictures = []
    try:
        for number, _host in enumerate([usual_host, changed_host]):
            log = copy / f"receiver-{number}.txt"
            flash = new_flash(copy, 512 * 1024, content)
            rx = Receiver(flash, "--chips", log)
            rx.look(2_000_000)
            rx.open("Scan")
            rx.look(2_000_000)
            rx.close()
            chips = Chips(log, "the receiver")
            need(chips.clocks == {6 if number else 2}, f"the receiver has the voltages {chips.clocks} of the clock")
            panel = Panel(chips)
            panel.play(UNPRESSED)
            pictures.append(panel.picture())
        need(list(turned(pictures[0]))[1] == pictures[1], "the picture of the receiver is not turned to the right")
        events = [(0, "battery 3900"), (0, "clock 3000"), (30_000_000, "off")]
        play_station(flash, events, copy / "station.txt", ok=False)
        chips = Chips(copy / "station.txt", "a station")
        need(chips.clocks == {6} and chips.light(12_000_000, 30_000_000) == 2, "a station does not use 3.0 V")
        shown = play_trial("radio", [(0, "clock 3000"), (30_000_000, "off")], copy / "radio.txt")
        chips = Chips(copy / "radio.txt", "the radio trial")
        need(said(shown, "RESULT: ok") and chips.started[-1][1] == "listen" and
             chips.started[-1][2][0x97][0] == 6, f"the radio trial with 3.0 V: {lines_of(shown)}")
        play_trial("screen", [(2_000_000, typed("rotation 0")), (4_000_000, "off")], copy / "screen.txt")
        panel = Panel(Chips(copy / "screen.txt", "the screen trial", radio=False))
        panel.play(1_900_000)
        first = panel.picture()
        panel.play(3_500_000)
        need(list(turned(panel.picture()))[1] == first, "the screen trial does not begin with SCREEN_ROTATION")
    finally:
        _host = usual_host
    if STAGE is not None:  # the tests take minutes: only without --stage, or with --only
        return

    def test(paths):
        r = run(sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider", *paths, timeout=900, cwd=copy)
        need(r.returncode == 0, f"with the other constants the tests fail: {r.stdout.decode()[-600:]}")
    tests = sorted((copy / "firmware/tests").glob("test_*.py"))
    need(len(tests) >= 20, "tests are missing")
    parallel(test, [tests[i::3] for i in range(3)])


def main():
    global TEMP, STAGE
    parser = argparse.ArgumentParser()
    parser.add_argument("--stage", type=int)
    parser.add_argument("--only")
    a = parser.parse_args()
    STAGE = a.stage
    chosen = [c for c in CRITERIA if (not a.only or c[0] == a.only)
              and (a.stage is None or c[0].startswith(f"E{a.stage}.") or
                   (int(c[0][1:].split(".")[0]) < a.stage and not c[2]))]
    if not chosen:
        sys.exit("no such criterion")
    passed = skipped = 0
    with tempfile.TemporaryDirectory(prefix="verify-") as TEMP:
        for name, text, _, function in chosen:
            try:
                function()
            except Skip as e:
                skipped += 1
                print(f"SKIP {name} {text}: {e}", flush=True)
            except Exception as e:
                reason = str(e) if isinstance(e, AssertionError) else traceback.format_exc(limit=-2)
                print(f"FAIL {name} {text}: {reason}", flush=True)
            else:
                passed += 1
                print(f"OK {name} {text}", flush=True)
    ran = len(chosen) - skipped
    print(f"RESULT: {passed}/{ran}" + (f", {skipped} skipped" if skipped else ""))
    sys.exit(0 if passed == ran else 1)


if __name__ == "__main__":
    main()
