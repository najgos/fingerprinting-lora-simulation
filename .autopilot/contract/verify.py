"""Checks the criteria of the firmware project from the outside. See "Interface" in .autopilot/DECISIONS.md.

verify.py [--stage N | --only E0.K1]   exit code 0: everything that ran has passed
"""
import argparse
import concurrent.futures
import io
import json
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
