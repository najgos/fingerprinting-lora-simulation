"""Checks the criteria of the firmware project from the outside. See "Interface" in .autopilot/DECISIONS.md.

verify.py [--stage N | --only E0.K1]   exit code 0: everything that ran has passed
"""
import argparse
import concurrent.futures
import hashlib
import io
import json
import lzma
import os
import pathlib
import random
import re
import shlex
import shutil
import subprocess
import sys
import tempfile
import time
import traceback
import zipfile

ROOT = pathlib.Path(__file__).resolve().parents[2]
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

_host = None


def host():
    """The path of fwhost, built once per run into a temporary folder."""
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

@criterion("E0.K1", "no file of the desktop program, its tests, documents and workflow has changed")
def unchanged():
    ours = [":(exclude)firmware", ":(exclude).autopilot", ":(exclude).gitignore",
            ":(exclude).github/workflows/firmware.yml"]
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


@criterion("E0.K4", "the USB disk shows the files of the flash, and changes made on it come back safely")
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


@criterion("E0.K6", "the serial fallback copies files both ways and never takes over a damaged transfer")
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
    need(len(re.findall(r"uploaded\b", re.sub(r"#.*", "", text))) == 2,
         "the folder 'uploaded' may appear only in the download and in the describing step")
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
    artifact into `uploaded`, describe the files there, with no other step between them. The digest of the artifact
    stands in the log of the upload and of the download, which ties both to the artifact that the user gets.
    """
    for text in texts:
        steps = re.split(r"^\S+Z ##\[group\]Run ", text, flags=re.M)
        for upload, fetch, describe in zip(steps, steps[1:], steps[2:], strict=False):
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

    def __init__(self, site, rng, start=None, counter=None, loss=0.1):
        self.site, self.rng, self.loss = site, rng, loss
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


@criterion("E1.K1", "the four stations find one common cycle, and each sends one right frame per cycle")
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


@criterion("E1.K3", "a scan records exactly the frames of its cycles, and the program accepts it")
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


@criterion("E1.K4", "the receiver always shows the right next measurement: repeats, skips, several files, power-ups")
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


@criterion("E1.K6", "the receiver tells what still fits, and a full flash loses nothing")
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


@criterion("E1.K7", "no frame is lost while the flash is erased, and a start is stored before its first cycle")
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
