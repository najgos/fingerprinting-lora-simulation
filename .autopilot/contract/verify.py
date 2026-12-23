"""Checks every criterion of PLAN.md by running the program from the outside, on temporary data.

    verify.py             all criteria
    verify.py --stage N   criteria of stage N and the fast ones of earlier stages
    verify.py --only ID   one criterion
    verify.py --record    write the baseline of stage 0 (only on the version before this project)
"""
import argparse
import csv
import itertools
import json
import math
import os
import random
import re
import shlex
import shutil
import struct
import subprocess
import sys
import tarfile
import tempfile
import time
import zlib
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
BASELINE = Path(__file__).resolve().parent / "baseline"
OLD_COMMIT = "a7eb699d31b29ecbd1aaded5b3bcfa023d15158b"
KNOWN_FAILURES = ("test_track_map_nothing_is_cut_off_or_overlaps[40.0-150.0-narrow canvas beside the table]",
                  "test_save_figures_checks_every_target_before_writing_any",
                  # Expects exactly six tabs; the rest of the test is in E4.K5.
                  "test_window.py::test_layout_and_defaults")
CRITERIA = []


class Bad(Exception):
    """The program does not meet the criterion."""


def criterion(name, text, slow=False):
    def add(run):
        CRITERIA.append((name, text, slow, run))
        return run
    return add


def need(condition, message):
    if not condition:
        raise Bad(message)


def program(*args, limit=60):
    env = dict(os.environ, QT_QPA_PLATFORM="offscreen", PYTHONUTF8="1")
    try:
        return subprocess.run([sys.executable, "-m", "lorasim", *map(str, args)], cwd=ROOT, env=env, timeout=limit,
                              capture_output=True, encoding="utf-8", errors="replace", stdin=subprocess.DEVNULL)
    except subprocess.TimeoutExpired:
        raise Bad(f"'{' '.join(map(str, args[:3]))}' took longer than {limit} s") from None


def good(*args, limit=60):
    r = program(*args, limit=limit)
    need(r.returncode == 0, f"'{' '.join(map(str, args[:2]))}' ended with {r.returncode}: {r.stderr.strip()[-300:]}")
    return r.stdout


def data(*args, limit=60):
    out = good(*args, "--json", limit=limit)
    try:
        return json.loads(out)
    except ValueError:
        raise Bad(f"'{' '.join(map(str, args[:2]))} --json' did not print one JSON object: {out[:200]!r}") from None


def close(a, b, tolerance):
    return math.isclose(a, b, rel_tol=tolerance, abs_tol=tolerance)


def same(old, new, where="result", tolerance=1e-6):
    """Everything in ``old`` is in ``new``; added keys of an object are allowed."""
    if isinstance(old, dict):
        need(isinstance(new, dict), f"{where} is no longer an object")
        for key, value in old.items():
            need(key in new, f"{where}: {key} is missing")
            same(value, new[key], f"{where}.{key}", tolerance)
    elif isinstance(old, list):
        need(isinstance(new, list) and len(new) == len(old), f"{where} has another length")
        for i, (a, b) in enumerate(zip(old, new, strict=True)):
            same(a, b, f"{where}[{i}]", tolerance)
    elif isinstance(old, float) or isinstance(new, float):
        need(isinstance(new, int | float) and close(old, new, tolerance), f"{where} was {old}, is {new}")
    else:
        need(old == new, f"{where} was {old!r}, is {new!r}")


def table(path):
    need(path.is_file(), f"{path.name} was not written")
    with open(path, encoding="utf-8", newline="") as fh:
        return list(csv.reader(fh))


def is_png(path):
    return path.is_file() and path.stat().st_size > 5000 and path.read_bytes()[:8] == b"\x89PNG\r\n\x1a\n"


# ----- stage 0 -----

SMALL = ("--spacing", "20", "--test-points", "50")
OLD_COMMANDS = {
    "evaluate": ("evaluate", "--preset", "realistic", "--spacing", "10"),
    "evaluate_log": ("evaluate", "--model", "log-distance", "--n", "2.7", "--k-factor", "rayleigh", *SMALL),
    "sweep": ("sweep", "--param", "spacing_m", "--values", "10", "20", "--repeats", "2", *SMALL),
    "compare": ("compare", "--preset", "realistic", "--repeats", "2", *SMALL),
    "track": ("track", "--preset", "realistic", "--track-walks", "2", "--track-minutes", "3"),
    "link": ("link", "--distance", "10", "50", "200"),
    "defaults": ("defaults",),
}
OLD_CSV = {"evaluate_csv": ("evaluate", "--preset", "realistic", "--spacing", "10"),
           "track_csv": ("track", "--preset", "realistic", "--track-walks", "2", "--track-minutes", "3")}


def old_table(name, tmp):
    good(*OLD_CSV[name], "--csv", tmp / f"{name}.csv")
    return table(tmp / f"{name}.csv")


@criterion("E0.K1", "the tests of the version before this project pass", slow=True)
def old_tests(tmp):
    archive = tmp / "old.tar"
    subprocess.run(["git", "-C", str(ROOT), "archive", "-o", str(archive), OLD_COMMIT], check=True, timeout=60)
    with tarfile.open(archive) as tar:
        tar.extractall(tmp / "old", filter="data")
    old = tmp / "old"
    # The old tests and settings with today's program.
    shutil.rmtree(old / "lorasim")
    shutil.copytree(ROOT / "lorasim", old / "lorasim", ignore=shutil.ignore_patterns("__pycache__"))
    parts = [["tests/test_window.py"], ["tests/test_tracking.py", "tests/test_walks.py"], ["tests/test_cli.py"]]
    named = {f for part in parts for f in part}
    parts.append(sorted(f"tests/{p.name}" for p in (old / "tests").glob("test_*.py") if f"tests/{p.name}" not in named))
    # One thread per process: more would fight over the processor and take five times as long.
    env = dict(os.environ, QT_QPA_PLATFORM="offscreen", PYTHONPATH=str(old), OPENBLAS_NUM_THREADS="1")

    def run(i):
        return subprocess.run([sys.executable, "-m", "pytest", "-q", "-rfE", "-p", "no:cacheprovider",
                               f"--basetemp={tmp / f'pytest{i}'}", *parts[i]], cwd=old, env=env, timeout=600,
                              capture_output=True, encoding="utf-8", errors="replace").stdout

    with ThreadPoolExecutor(len(parts)) as pool:
        outputs = list(pool.map(run, range(len(parts))))
    passed, failed = 0, []
    for out in outputs:
        summary = re.search(r"(\d+) passed", out)
        need(summary, f"pytest did not finish: {out[-300:]}")
        passed += int(summary[1])
        failed += [line for line in out.splitlines() if re.match(r"(FAILED|ERROR) ", line)]
    new = [line for line in failed if not any(name in line for name in KNOWN_FAILURES)]
    need(not new, f"{len(new)} tests fail, first: {new[:1]}")
    need(passed >= 655, f"only {passed} tests passed, 658 before")


@criterion("E0.K2", "the existing commands give the recorded numbers")
def old_numbers(tmp):
    with ThreadPoolExecutor(3) as pool:
        results = dict(zip(OLD_COMMANDS, pool.map(lambda c: data(*c), OLD_COMMANDS.values()), strict=True))
    for name, result in results.items():
        same(json.loads((BASELINE / f"{name}.json").read_text(encoding="utf-8")), result, name, 1e-4)


@criterion("E0.K3", "the CSV files of evaluate and track keep columns, rows and numbers")
def old_files(tmp):
    for name in OLD_CSV:
        old, new = table(BASELINE / f"{name}.csv"), old_table(name, tmp)
        need(old[0] == new[0], f"{name}: the columns changed to {new[0]}")
        same([[float(v) for v in row] for row in old[1:]], [[float(v) for v in row] for row in new[1:]], name, 1e-3)


@criterion("E0.K4", "the window starts and saves its screenshot")
def old_window(tmp):
    good("window", *SMALL, "--screenshot", tmp / "window.png")
    need(is_png(tmp / "window.png"), "no picture was written")


# ----- stage 1 -----

SMALL_SITE = ("--width", "20", "--height", "10", "--spacing", "10", "--frames-per-direction", "2")


def new_site(tmp, *options, name="site"):
    """The site file, its plan's lines and the site id."""
    site, plan = tmp / f"{name}.json", tmp / f"{name}_plan.csv"
    good("field", "new", site, *(() if "--name" in options else ("--name", "Test site")), *options)
    good("field", "plan", site, "--out", plan)
    need(b"\r" not in plan.read_bytes(), "the plan has CRLF line ends")
    lines = plan.read_text(encoding="ascii").splitlines()
    ids = [line for line in lines if re.fullmatch(r"#site,[0-9a-f]{8}", line)]
    need(len(ids) == 1, f"the plan needs one line '#site,<8 hex digits>', has {ids}")
    return site, lines, ids[0].split(",")[1]


def nodes_of(lines):
    start = lines.index("node,x_m,y_m") if "node,x_m,y_m" in lines else None
    need(start is not None, "the plan has no line 'node,x_m,y_m'")
    rows = [line.split(",") for line in lines[start + 1:]]
    need([row[0] for row in rows] == [str(i + 1) for i in range(len(rows))], "the nodes are not numbered from 1")
    return [(float(x), float(y)) for _, x, y in rows]


def write_scan(path, site_id, *measurements, first="#lorasim-scan,1", newline="\n"):
    """A recording; a measurement is (node, direction, frames sent, {station: {seq: rssi}}) or a list of raw lines."""
    lines = [first, f"#site,{site_id}", "node,direction,station,seq,rssi_dbm,snr_db"]
    for m in measurements:
        if isinstance(m, list):
            lines += m
            continue
        node, direction, sent, stations = m
        lines.append(f"{node},{direction},0,0,,")
        lines += [f"{node},{direction},{s},{seq},{rssi},8.5" for s, frames in stations.items()
                  for seq, rssi in frames.items()]
        lines.append(f"{node},{direction},0,{sent},,")
    path.write_bytes((newline.join(lines) + newline).encode("ascii"))
    return path


def full_node(node, rssi=-70.0):
    """One node, complete, every frame of every station at ``rssi``."""
    return [(node, d, 2, {s: {1: rssi, 2: rssi} for s in range(1, 5)}) for d in range(1, 5)]


def scan_map(path):
    rows = table(path)
    need(rows[0] == ["x_m", "y_m", *(f"rssi_s{i}" for i in range(1, 5)), *(f"frames_s{i}" for i in range(1, 5))],
         f"the columns of the map are {rows[0]}")
    return {(float(r[0]), float(r[1])): [float(v) for v in r[2:]] for r in rows[1:]}


def node_row(found, place, rssi, frames):
    need(place in found, f"the map has no point {place}, only {sorted(found)[:6]}")
    row = found[place]
    for s in range(4):
        need(close(row[s], rssi[s], 1e-6), f"point {place}, station {s + 1}: {row[s]} dBm instead of {rssi[s]}")
        need(row[4 + s] == frames[s], f"point {place}, station {s + 1}: {row[4 + s]} frames instead of {frames[s]}")


@criterion("E1.K1", "a site gives a plan with every point once, in walking order, and the measuring time")
def site_and_plan(tmp):
    site, lines, site_id = new_site(tmp)
    need(lines[0] == "#lorasim-plan,1", f"the first line is {lines[0]!r}")
    nodes = nodes_of(lines)
    grid = {(10.0 * i, 10.0 * j) for i in range(11) for j in range(11)}
    need(len(nodes) == 121 and set(nodes) == grid, f"{len(nodes)} points, not the 121 of a 10 m grid")
    need(nodes[0] == (0.0, 0.0), f"the first point is {nodes[0]}")
    need(max(math.dist(a, b) for a, b in zip(nodes, nodes[1:], strict=False)) <= 10.0 + 1e-9,
         "two points in a row are further apart than the grid spacing")
    need("#area,100.0,100.0" in lines and "#station,4,100.0,100.0" in lines, "area or station 4 missing in the plan")
    # SF7, 125 kHz, 10 bytes: 40.25 symbols of 1.024 ms = 41.216 ms; at 1 % duty cycle one frame per 4.1216 s.
    need("#radio,868100000,7,125000,13.0,10" in lines, "wrong or missing #radio line")
    need("#period,4122" in lines and "#frames,5" in lines, "wrong or missing #period or #frames line")
    report = data("field", "plan", site, "--out", tmp / "again.csv")
    need(report["nodes"] == 121 and report["frames_per_direction"] == 5 and report["site"] == site_id, f"{report}")
    need(close(report["measuring_time_s"], 121 * 4 * 5 * 4.1216, 1e-3), f"time {report['measuring_time_s']} s")
    need((tmp / "again.csv").read_text().splitlines() == lines, "the same site gives another plan")
    # An area the spacing does not divide, own stations, the 10 % sub-band.
    options = "--width 25 --height 10 --spacing 10 --stations 1,2 24,0 0,9.5 25,10 --sub-band 869.4-869.65 --tx 14"
    _, other, other_id = new_site(tmp, *options.split(), name="other")
    wide = nodes_of(other)
    need(len(wide) == 8 and [round(x, 3) for x, _ in wide[:4]] == [0.0, 8.333, 16.667, 25.0], f"points {wide}")
    need("#station,1,1.0,2.0" in other and "#station,3,0.0,9.5" in other, "own station positions are not in the plan")
    need("#radio,869525000,7,125000,14.0,10" in other, "wrong #radio line for the 10 % sub-band")
    need("#period,413" in other, "wrong #period for the 10 % sub-band")  # 41.216 ms / 10 % = 412.16 ms
    need(other_id != site_id, "two different sites have the same id")
    changed = [new_site(tmp, *o, name=f"v{i}")[2] for i, o in enumerate(
        [("--spacing", "9"), ("--sf", "8"), ("--width", "110"), ("--sub-band", "869.4-869.65")])]
    need(len({site_id, *changed}) == 5, "another grid, area or radio keeps the site id")
    kept = [new_site(tmp, *o, name=f"k{i}")[2] for i, o in enumerate(
        [("--frames-per-direction", "4"), ("--stations", "0,0", "100,0", "0,100", "99,100")])]
    need(kept == [site_id] * 2, "a corrected station or another number of frames changes the site id")
    need("#name,Test site" in lines, "no #name line in the plan")
    need(new_site(tmp, "--name", "Test site 2", name="named")[2] != site_id, "another name keeps the site id")
    before = site.read_bytes()
    r = program("field", "new", site, "--name", "Test site")
    need(r.returncode == 2 and r.stderr.startswith("error: ") and site.read_bytes() == before,
         "an existing site file was not refused")
    for bad in (("--width", "0"), ("--frames-per-direction", "0"), ("--frames-per-direction", "1001"),
                ("--spacing", "0.01"), ("--payload", "9"), ("--name", ""), ("--name", "a,b"),
                ("--name", "\u0141\u0105ka"), ("--name", "x" * 41), ("--name", " x"), ("--name", "x "), None):
        # The last --name counts; None: no name at all.
        r = program("field", "new", tmp / "bad.json", *(() if bad is None else ("--name", "Test site", *bad)))
        bad = bad or ("no --name",)
        need(r.returncode == 2 and r.stderr.startswith("error: ") and not (tmp / "bad.json").exists(),
             f"{' '.join(bad)} was not refused")


@criterion("E1.K2", "the virtual receiver makes a scan of the documented form, with 4 directions and body loss")
def virtual_scan(tmp):
    site, lines, site_id = new_site(tmp, "--spacing", "25", "--frames-per-direction", "3")
    n = len(nodes_of(lines))
    quiet = ("--sigma", "0", "--k-factor", "none", "--frame-noise", "0")

    def scan(name, *options):
        good("field", "simulate-scan", site, "--out", tmp / name, *options)
        need(b"\r" not in (tmp / name).read_bytes(), "the scan has CRLF line ends")
        return (tmp / name).read_text(encoding="ascii").splitlines()

    rows = scan("a.csv", "--preset", "realistic", "--seed", "3")
    need(rows[:3] == ["#lorasim-scan,1", f"#site,{site_id}", "node,direction,station,seq,rssi_dbm,snr_db"],
         f"the scan starts with {rows[:3]}")
    need(scan("b.csv", "--preset", "realistic", "--seed", "3") == rows, "the same seed gives another scan")
    need(scan("c.csv", "--preset", "realistic", "--seed", "4") != rows, "another seed gives the same scan")
    order = []
    for line in rows[3:]:
        need(re.fullmatch(r"\d+,[1-4],(0,\d+,,|[1-4],\d+,-?\d+(\.\d+)?,-?\d+(\.\d+)?)", line), f"bad row {line!r}")
        node, direction, station, seq = line.split(",")[:4]
        if station == "0":
            need(seq in ("0", "3"), f"bad start or end {line!r}")
            order.append((int(node), int(direction), seq))
    need(order == [(i, d, s) for i in range(1, n + 1) for d in range(1, 5) for s in ("0", "3")],
         "not every point is measured in the directions 1 to 4 in order")
    report = data("field", "scan", site, tmp / "a.csv")
    need(report["nodes_measured"] == n and report["nodes_missing"] == [] and report["warnings"] == [], f"{report}")
    # Without noise only the body differs: at the centre (50, 50) station 1 (0, 0) is behind a person facing +x or +y.
    # A one-cosine body of 10 dB: 0 dB ahead, 10 dB behind, so 8.54 dB behind-left and 1.46 dB ahead-right.
    centre = nodes_of(lines).index((50.0, 50.0)) + 1
    seen = {}
    for line in scan("quiet.csv", *quiet, "--body-loss", "10")[3:]:
        node, direction, station, _, rssi, _ = line.split(",")
        if int(node) == centre and station == "1":
            seen.setdefault(int(direction), []).append(float(rssi))
    need(sorted(seen) == [1, 2, 3, 4], f"directions of the centre: {sorted(seen)}")
    level = {d: sum(v) / len(v) for d, v in seen.items()}
    for ahead, behind in ((3, 1), (4, 2)):
        need(abs(level[ahead] - level[behind] - 7.07) <= 1.0, f"body loss at the centre, RSSI by direction: {level}")
    # Free space at 868.1 MHz over 70.7 m: 68.2 dB; 13 dBm + 2 x 3 dBi gives -49.2 dBm.
    good("field", "simulate-scan", site, "--out", tmp / "free.csv", "--preset", "free-space")
    free = tmp / "free_map.csv"
    good("field", "scan", site, tmp / "free.csv", "--csv", free)
    middle = scan_map(free)[(50.0, 50.0)]
    need(abs(middle[0] + 49.2) <= 0.6, f"free space at the centre: {middle}")


@criterion("E1.K3", "a hand-written scan gives the fingerprints worked out by hand")
def fingerprints(tmp):
    site, lines, site_id = new_site(tmp, *SMALL_SITE)
    nodes = nodes_of(lines)
    need(nodes == [(0.0, 0.0), (10.0, 0.0), (20.0, 0.0), (20.0, 10.0), (10.0, 10.0), (0.0, 10.0)], f"nodes {nodes}")
    first = write_scan(
        tmp / "first.csv", site_id,
        (1, 1, 2, {1: {1: -60, 2: -62}, 2: {2: -80.5}, 3: {1: -90}}),
        (1, 2, 2, {1: {2: -70}, 2: {1: -81.5}, 3: {1: -90, 2: -91}}),
        (1, 3, 2, {2: {1: -82, 2: -83}}),
        (1, 4, 3, {1: {1: -50, 2: -50, 3: -50}}),
        *full_node(3, -75.25), *full_node(4), (4, 2, 2, {1: {1: -40}}), newline="\r\n")
    out = tmp / "map.csv"
    report = data("field", "scan", site, first, "--csv", out)
    found = scan_map(out)
    need(list(found) == [nodes[0], nodes[2], nodes[3]], f"points of the map: {list(found)}")
    # Station 1: directions -61, -70 and -50. Station 2: -80.5, -81.5, -82.5. Station 3: -90, -90.5. Station 4: none.
    node_row(found, nodes[0], [-181 / 3, -81.5, -90.25, -140.0], [6, 4, 3, 0])
    node_row(found, nodes[2], [-75.25] * 4, [8] * 4)
    # Direction 2 again, with one frame of station 1 only: (3 x -70 - 40) / 4; the others keep three directions.
    node_row(found, nodes[3], [-62.5, -70, -70, -70], [7, 6, 6, 6])
    need(report["nodes_planned"] == 6 and report["nodes_measured"] == 3, f"{report}")
    need(report["nodes_missing"] == [2, 5, 6] and report["nodes_partial"] == [], f"{report}")
    need(report["frames_expected"] == 25 and report["frames_received"] == [21, 18, 17, 14], f"{report}")
    same([16.0, 28.0, 32.0, 44.0], report["frame_loss_percent"], "frame loss", 0.06)
    # A second file: points 2, 5 and 6 are new, point 1 is measured again in direction 4.
    second = write_scan(tmp / "second.csv", site_id, *full_node(2, -66), *full_node(6), *full_node(5),
                        (1, 4, 2, {1: {1: -52}, 4: {1: -100}}))
    data("field", "scan", site, first, second, "--csv", out)
    found = scan_map(out)
    need(list(found) == nodes, f"points of the map from two files, not by node number: {list(found)}")
    node_row(found, nodes[0], [-61.0, -81.5, -90.25, -100.0], [4, 4, 3, 1])
    data("field", "scan", site, second, first, "--csv", out)
    node_row(scan_map(out), nodes[0], [-181 / 3, -81.5, -90.25, -140.0], [6, 4, 3, 0])
    only = write_scan(tmp / "silent.csv", site_id, *[(n, d, 2, {s: {1: -70} for s in (1, 2, 4)})
                                                    for n in range(1, 7) for d in range(1, 5)])
    warnings = data("field", "scan", site, only)["warnings"]
    need(len(warnings) == 1 and "station 3" in warnings[0].lower(), f"station 3 was never received: {warnings}")


@criterion("E1.K4", "broken lines, interrupted measurements and missing points are left out and reported")
def damaged_scan(tmp):
    site, lines, site_id = new_site(tmp, *SMALL_SITE)
    nodes = nodes_of(lines)
    text = write_scan(tmp / "cut.csv", site_id, *full_node(1)).read_text(encoding="ascii")
    lines, wanted = text.splitlines(), {}
    # Behind "<": what the report must say about this line, or about the measurement of the line.
    for line in """
        2,1,0,0,,
        2,1,1,1,-30,8.5
        2,1,1,2,-3              < cut by a power loss, node 2
        2,1,0,0,,
        2,1,1,1,-71,8.5
        2,1,2,1,-71,8.5
        2,1,3,1,-71,8.5
        2,1,4,1,-71,8.5
        2,1,0,2,,
        2,3,0,0,,               < power loss between two lines, node 2, 4 lines
        2,3,1,1,-30,8.5

        2,3,0,0,,
        2,3,1,2,-71,8.5
        2,3,0,2,,
        5,2,0                   < cut start
        5,2,1,1,-70,8.5
        5,2,0,1,,
        1,1,0,0,,
        1,1,1,1,-30,60          < SNR out of range, node 1
        1,1,0,1,,
        1,2,0,0,,               < unfinished repeat, node 1, 3 lines
        1,2,1,1,-30,8.5
        2,2,0,0,,
        2,2,1,1,-72,8.5
        2,2,9,1,-72,8.5         < no station 9, node 2
        2,2,0,2,,
        3,1,0,0,,
        3,1,1,1,-72,8.5
        3,1,1,1,-72,8.5         < the same frame twice, node 3
        3,1,0,2,,
        3,2,0,0,,
        3,2,1,1,300,8.5         < RSSI out of range, node 3
        3,2,0,2,,
        99,1,0,0,,              < no node 99
        99,1,1,1,-72,8.5
        99,1,0,2,,

        4,1,0,0,,
        4,2,1,1,-72,8.5         < another direction, node 4
        4,1,0,2,,
        4,2,0,0,,               < frame 3 of 2, node 4, 3 lines
        4,2,1,3,-72,8.5
        4,2,0,2,,
        5,1,0,0,,
        5,1,1,1,nan,8.5         < not a number, node 5
        5,1,0,2,,
        6,1,0,0,,               < the file ends, node 6, 2 lines
        6,1,1,1,-72,8.5""".split("\n")[1:]:
        row, _, why = line.partition("<")
        lines.append(row.strip())
        if why:
            node, count = re.search(r"node (\d+)", why), re.search(r"(\d) lines", why)
            wanted[why.strip()] = (range(len(lines), len(lines) + (int(count[1]) if count else 1)),
                                   node[1] if node and "no node" not in why else None)
    path = tmp / "cut.csv"
    path.write_text("\n".join(lines) + "\n", encoding="ascii", newline="\n")
    report = data("field", "scan", site, path, "--csv", tmp / "map.csv")
    found = scan_map(tmp / "map.csv")
    need(list(found) == nodes[:2], f"points of the map: {list(found)}")
    node_row(found, nodes[0], [-70] * 4, [8] * 4)
    node_row(found, nodes[1], [-71] * 4, [2, 1, 1, 1])
    need(report["nodes_missing"] == [3, 4, 5, 6] and report["nodes_partial"] == [2], f"{report}")
    warnings = report["warnings"]
    for why, (numbers, node) in wanted.items():
        one = [w for w in warnings if any(re.search(rf"\bline {n}\b", w) for n in numbers)]
        need(one, f"no warning names line {numbers[0]} ({why}): {warnings}")
        need(all("cut.csv" in w for w in one), f"a warning does not name the file: {one}")
        need(node is None or any(re.search(rf"\bnode {node}\b", w) for w in one),
             f"the warning of line {numbers[0]} does not name node {node}: {one}")
    need(any("nodes 3, 4, 5, 6" in w for w in warnings), f"no warning names the missing nodes: {warnings}")
    need(any(re.search(r"\bnode 2\b", w) and not re.search(r"\bline \d", w) for w in warnings),
         f"no warning names the partial node 2: {warnings}")
    need(len(warnings) == len(wanted) + 2, f"{len(warnings)} warnings instead of {len(wanted) + 2}: {warnings}")
    shown = " ".join(good("field", "scan", site, path).split())
    for warning in warnings:
        need(" ".join(warning.split()) in shown, f"the readable report leaves out: {warning}")
    # Bytes that are no text at all, in the middle of the file.
    raw = write_scan(tmp / "raw.csv", site_id, *full_node(1), *full_node(2)).read_bytes().splitlines(keepends=True)
    (tmp / "raw.csv").write_bytes(b"".join(raw[:45]) + b"\x00\xff\xfe\x81garbage\n" + b"".join(raw[45:]))
    report = data("field", "scan", site, tmp / "raw.csv")
    need(report["nodes_partial"] == [2] and re.search(r"\bline 46\b", "\n".join(report["warnings"])), f"{report}")


@criterion("E1.K5", "wrong files are refused with a clear message and nothing is written")
def refused_scan(tmp):
    site, lines, site_id = new_site(tmp, *SMALL_SITE)
    other = "00000000" if site_id != "00000000" else "11111111"
    right = write_scan(tmp / "right.csv", site_id, *full_node(1))
    empty, picture = tmp / "empty.csv", tmp / "picture.csv"
    empty.write_bytes(b"")
    picture.write_bytes(b"\x89PNG\r\n\x1a\n" + bytes(range(256)) * 20)
    cases = {
        "another site": write_scan(tmp / "other_site.csv", other, *full_node(1)),
        "a plan": tmp / "site_plan.csv",
        "another version": write_scan(tmp / "version2.csv", site_id, *full_node(1), first="#lorasim-scan,2"),
        "an empty file": empty, "a picture": picture, "a missing file": tmp / "nowhere.csv",
        "no complete measurement": write_scan(tmp / "unfinished.csv", site_id, ["1,1,0,0,,", "1,1,1,1,-70,8.5"]),
    }
    # Two sites that differ only in the name and the stations: a real recording of the other one.
    second, _, _ = new_site(tmp, *SMALL_SITE, "--name", "Other", "--stations", "5,5", "15,5", "5,9", "15,9",
                            name="second")
    good("field", "simulate-scan", second, "--out", tmp / "second_scan.csv")
    cases["a real scan of another site"] = tmp / "second_scan.csv"
    out, figures = tmp / "map.csv", tmp / "figures"
    out.write_text("old")
    messages = {}
    for name, path in cases.items():
        for files in ((path,), (right, path)) if name != "no complete measurement" else ((path,),):
            r = program("field", "scan", site, *files, "--csv", out, "--figures", figures)
            need(r.returncode == 2 and r.stderr.startswith("error: ") and "Traceback" not in r.stderr,
                 f"{name}: exit code {r.returncode}, {r.stderr.strip()[-200:]!r}")
            need(path.name in r.stderr, f"{name}: the message does not name the file: {r.stderr.strip()}")
            need(out.read_text() == "old" and not (figures / "rssi.png").exists(), f"{name}: something was written")
        messages[name] = r.stderr.replace(path.name, "")
    for name, word in {"another site": "site", "another version": "version"}.items():
        need(word in messages[name].lower(), f"{name}: unclear message {messages[name]!r}")
    need(len({messages["another site"], messages["a plan"], messages["another version"],
              messages["no complete measurement"]}) == 4, "different faults get the same message")
    for name, content in {"broken": "{", "list": "[]", "foreign": '{"a": 1}'}.items():
        bad = tmp / f"{name}.json"
        bad.write_text(content)
        r = program("field", "scan", bad, right)
        need(r.returncode == 2 and r.stderr.startswith("error: ") and bad.name in r.stderr,
             f"{name} site: {r.stderr!r}")
    keep = right.read_bytes()
    r = program("field", "scan", site, right, "--csv", right)
    need(r.returncode == 2 and right.read_bytes() == keep, "the map may overwrite the scan it was made from")
    keep = site.read_bytes()
    for command in (("scan", site, right, "--csv", site), ("plan", site, "--out", site),
                    ("simulate-scan", site, "--out", site)):
        r = program("field", *command)
        need(r.returncode == 2 and site.read_bytes() == keep, f"'field {command[0]}' may overwrite the site file")


@criterion("E1.K6", "a full scan of 441 points loads within 10 s and gives report, map and pictures")
def full_scan(tmp):
    site, _, _ = new_site(tmp, "--spacing", "5")
    good("field", "simulate-scan", site, "--out", tmp / "scan.csv", "--preset", "realistic")
    begin = time.monotonic()
    report = data("field", "scan", site, tmp / "scan.csv", "--csv", tmp / "map.csv")
    took = time.monotonic() - begin
    need(took <= 10, f"loading took {took:.1f} s")
    need(report["nodes_measured"] == 441 and report["frames_expected"] == 441 * 20, f"{report}")
    found = scan_map(tmp / "map.csv")
    need(len(found) == 441, f"{len(found)} points in the map")
    for s, corner in enumerate(((0.0, 0.0), (100.0, 0.0), (0.0, 100.0), (100.0, 100.0))):
        near = [v[s] for p, v in found.items() if 5 <= math.dist(p, corner) < 20]
        far = [v[s] for p, v in found.items() if math.dist(p, corner) >= 100]
        need(sum(near) / len(near) > sum(far) / len(far) + 15, f"station {s + 1} is not stronger near its corner")
    text = good("field", "scan", site, tmp / "scan.csv", "--figures", tmp / "figures")
    need("441" in text, "the readable report does not give the number of points")
    need(is_png(tmp / "figures" / "rssi.png") and is_png(tmp / "figures" / "coverage.png"), "a picture is missing")
    # Only point 1 of 441: the list of the missing ones is cut after 20.
    start = (tmp / "scan.csv").read_text(encoding="ascii").splitlines()
    first = [line for line in start if line.startswith(("#", "node,", "1,"))]
    (tmp / "start.csv").write_text("\n".join(first) + "\n", encoding="ascii", newline="\n")
    warnings = data("field", "scan", site, tmp / "start.csv")["warnings"]
    need(any(", 20, 21 and 420 more" in w for w in warnings) and not any("22" in w for w in warnings),
         f"missing nodes 2 to 441: {warnings}")
    # Pictures of an incomplete scan, one point only.
    small, _, small_id = new_site(tmp, *SMALL_SITE, name="small")
    good("field", "scan", small, write_scan(tmp / "one.csv", small_id, *full_node(5)), "--figures", tmp / "one")
    need(is_png(tmp / "one" / "rssi.png") and is_png(tmp / "one" / "coverage.png"), "no pictures of one point")
    pictures = []
    for name, loud in (("left", (1, 6)), ("right", (3, 4))):
        rows = [m for n in range(1, 7) for m in full_node(n, -50 if n in loud else -90)]
        good("field", "scan", small, write_scan(tmp / f"{name}.csv", small_id, *rows), "--figures", tmp / name)
        pictures.append((tmp / name / "rssi.png").read_bytes())
    need(pictures[0] != pictures[1], "two different scans give the same RSSI picture")


@criterion("E1.K7", "docs/device-files.md: its examples are what the program writes and accepts")
def documented(tmp):
    path = ROOT / "docs" / "device-files.md"
    need(path.is_file(), "docs/device-files.md does not exist")
    text = path.read_text(encoding="utf-8")
    for word in ("line end", "cycle counter", "moved"):
        need(word in " ".join(text.split()), f"the document does not say anything about: {word}")
    site, lines, _ = new_site(tmp, "--name", "example", *SMALL_SITE)
    blocks = {name: re.findall(rf"^```csv {name}\n(.*?)^```", text, re.M | re.S) for name in ("plan", "scan")}
    need(all(len(b) == 1 for b in blocks.values()), "the document needs one block 'csv plan' and one 'csv scan'")
    need(blocks["plan"][0].splitlines() == lines, "the plan in the document is not the one the program writes")
    (tmp / "doc.csv").write_text(blocks["scan"][0], encoding="ascii", newline="\n")
    report = data("field", "scan", site, tmp / "doc.csv")
    need(report["nodes_measured"] >= 1 and not re.search(r"\bline \d", " ".join(report["warnings"])), f"{report}")


# ----- stage 2 -----

def simulated(tmp, *options, seed=1, name="world", world=("--preset", "realistic")):
    """A site and a simulated scan of it."""
    site, scan = tmp / f"{name}.json", tmp / f"{name}.csv"
    good("field", "new", site, *(() if "--name" in options else ("--name", "Test site")), *options)
    good("field", "simulate-scan", site, "--out", scan, "--seed", seed, *world)
    return site, scan


class MapFile:
    """map.bin read by the table in DECISIONS.md."""

    def __init__(self, path):
        raw = self.raw = path.read_bytes()
        need(raw[:4] == b"LMAP", f"the map starts with {raw[:4]!r}")
        self.version, header, size, site = struct.unpack_from("<HHII", raw, 4)
        need((self.version, header, size) == (1, 128, len(raw)), f"version, header, size: {self.version, header, size}")
        self.site = f"{site:08x}"
        self.area, self.stations = struct.unpack_from("<2f", raw, 16), struct.unpack_from("<8f", raw, 24)
        self.nx, self.ny, self.usable, self.flags, self.particles = struct.unpack_from("<HHBBH", raw, 56)
        self.radio = struct.unpack_from("<IIBBHI", raw, 64)
        self.numbers = struct.unpack_from("<7f", raw, 80)
        need(raw[108:128] == bytes(20), "bytes 108 to 127 are not zero")
        n = self.nx * self.ny
        need(min(self.nx, self.ny) >= 2 and 2500 <= n <= 10_000, f"{self.nx} x {self.ny} cells")
        need(len(raw) == 128 + 16 * n + 4, f"{len(raw)} bytes for {self.nx} x {self.ny} cells")
        need(struct.unpack_from("<I", raw, len(raw) - 4)[0] == zlib.crc32(raw[:-4]), "wrong checksum")
        self.id = f"{zlib.crc32(raw[:-4]):08x}"
        rssi, variance = struct.unpack_from(f"<{4 * n}h", raw, 128), struct.unpack_from(f"<{4 * n}H", raw, 128 + 8 * n)
        self.rssi = [[v / 100 for v in rssi[s * n:(s + 1) * n]] for s in range(4)]
        self.variance = [[v / 100 for v in variance[s * n:(s + 1) * n]] for s in range(4)]

    def cells(self):
        return [(i * self.area[0] / (self.nx - 1), j * self.area[1] / (self.ny - 1))
                for j in range(self.ny) for i in range(self.nx)]

    def mean_variance(self, station, inside):
        found = [v for v, place in zip(self.variance[station], self.cells(), strict=True) if inside(*place)]
        return sum(found) / len(found)


def signed(raw):
    """A map with changed bytes and a right checksum."""
    return raw[:-4] + struct.pack("<I", zlib.crc32(raw[:-4]))


WORLD_WALKS = ("--preset", "realistic", "--track-walks", "4", "--track-minutes", "10")


def live_errors(path):
    """The errors of the live position from 60 s on, sorted, from the CSV file of simulate-live."""
    rows = table(path)
    need(rows[0] == ["walk", "time_s", "true_x_m", "true_y_m", "live_x_m", "live_y_m"], f"columns {rows[0]}")
    late = [[float(v) for v in r[2:]] for r in rows[1:] if float(r[1]) >= 60]
    return sorted(math.dist(r[:2], r[2:]) for r in late)


def live_error(path):
    errors = live_errors(path)
    return sum(errors) / len(errors)


REFERENCE = """
import csv, dataclasses, sys
import numpy as np
from lorasim.simulation import preset_settings
from lorasim.tracking import Tracker
from lorasim.walks import simulate_walks
seed, width, height = int(sys.argv[2]), float(sys.argv[3]), float(sys.argv[4])
a = np.array([[float(v) for v in row] for row in list(csv.reader(open(sys.argv[1])))[1:]])
s = dataclasses.replace(preset_settings("realistic"), seed=seed, width_m=width, height_m=height, spacing_m=10.0,
                        track_walks=4, track_minutes=10.0, refresh_gap_m=0.0)
w = simulate_walks(s)
corners = [(0, 0), (width, 0), (0, height), (width, height)]
tracker = Tracker(corners, width, height, a[:, 0], a[:, 1], a[:, 2:6], a[:, 6:10])
now, _ = tracker.locate(w.rssi, w.interval_s, 40.0, seed)
late = w.time_s >= 60
print(repr(float(np.hypot(now[..., 0] - w.true_x, now[..., 1] - w.true_y)[:, late].mean())))
print(repr(float(w.true_x[0, 0])), repr(float(w.true_x[3, -1])), w.true_x.shape[1])
"""


def compared(tmp, seed, width, height):
    """(error of the virtual receiver, error of the existing tracking) on the same scan and walks."""
    corners = ("0,0", f"{width},0", f"0,{height}", f"{width},{height}")
    options = ("--width", width, "--height", height, "--stations", *corners)
    site, scan = simulated(tmp, *options, seed=seed, name=f"w{seed}")
    good("field", "scan", site, scan, "--csv", tmp / f"w{seed}_nodes.csv")
    good("field", "map", site, scan, "--out", tmp / f"w{seed}.bin")
    scan.unlink()  # the virtual receiver has the map only
    out = tmp / f"w{seed}_live.csv"
    report = data("field", "simulate-live", site, tmp / f"w{seed}.bin", "--seed", seed, *WORLD_WALKS, "--csv", out)
    live = live_error(out)
    need(close(report["mean_live_m"], live, 1e-6), f"mean_live_m {report['mean_live_m']}, from the file {live}")
    command = [sys.executable, "-c", REFERENCE, tmp / f"w{seed}_nodes.csv", seed, width, height]
    r = subprocess.run([str(c) for c in command], cwd=ROOT, timeout=60, capture_output=True, encoding="utf-8",
                       env=dict(os.environ, OPENBLAS_NUM_THREADS="1"))
    need(r.returncode == 0, f"the existing tracking failed: {r.stderr[-300:]}")
    lines = r.stdout.split()
    rows = table(out)[1:]
    need(len(rows) == 4 * int(lines[3]) and close(float(rows[0][2]), float(lines[1]), 1e-6)
         and close(float(rows[-1][2]), float(lines[2]), 1e-6), "the walks are not those of simulate_walks")
    # The 90th percentile, linear between the two nearest errors, and the other numbers of the report.
    errors = live_errors(out)
    place = 0.9 * (len(errors) - 1)
    low = int(place)
    p90 = errors[low] + (place - low) * (errors[min(low + 1, len(errors) - 1)] - errors[low])
    need(close(report["p90_live_m"], p90, 1e-6) and report["walks"] == 4 and report["updates"] == int(lines[3])
         and close(report["interval_s"], float(rows[1][1]) - float(rows[0][1]), 1e-6), f"{report}, p90 in CSV {p90}")
    return live, float(lines[0])


def compare_worlds(tmp, seeds, margin, width=100, height=100):
    tmp.mkdir(exist_ok=True)
    with ThreadPoolExecutor(4) as pool:
        pairs = list(pool.map(lambda seed: compared(tmp, seed, width, height), seeds))
    live, reference = (sum(p[i] for p in pairs) / len(pairs) for i in (0, 1))
    need(live <= margin * reference,
         f"{width} m x {height} m: mean live error {live:.2f} m, the existing tracking {reference:.2f} m")


@criterion("E2.K1", "the site and the scan saved by stage 1 are read with the same result")
def old_data(tmp):
    for folder in sorted((ROOT / "tests" / "old-data").glob("stage-*")):
        copy = shutil.copytree(folder, tmp / folder.name)
        expected = (copy / "expected.txt").read_text(encoding="utf-8")
        head, _, rest = expected.partition("field scan site.json scan.csv --json\n")
        report, _, rows = rest.partition("\n\nfield scan site.json scan.csv --csv\n")
        need(head and rows, f"{folder.name}/expected.txt was changed")
        same(json.loads(report), data("field", "scan", copy / "site.json", copy / "scan.csv", "--csv", tmp / "map.csv"))
        new = table(tmp / "map.csv")
        old = [line.split(",") for line in rows.splitlines()]
        need(new[0] == old[0] and len(new) == 14, f"{len(new) - 1} nodes, columns {new[0]}")
        same([[float(v) for v in r] for r in old[1:]], [[float(v) for v in r] for r in new[1:]], "map")
    need((tmp / "stage-1").is_dir(), "tests/old-data/stage-1 is missing")


@criterion("E2.K2", "field map writes the documented file, and in a world without noise its RSSI is right")
def map_file(tmp):
    options = ("--width", "120", "--height", "60", "--stations", "0,0", "120,5", "0,60", "115,60", "--sf", "8")
    site, scan = simulated(tmp, *options, world=("--preset", "free-space"))
    out = tmp / "map.bin"
    report = data("field", "map", site, scan, "--out", out)
    m = MapFile(out)
    need(report["map"] == m.id and report["site"] == m.site and report["bytes"] == len(m.raw)
         and report["cells"] == [m.nx, m.ny] and report["particles"] == m.particles, f"{report}")
    need(report["usable_stations"] == [1, 2, 3, 4] and m.usable == 15 and m.flags == 0, f"{report}, bits {m.usable}")
    need(f"#site,{m.site}" in scan.read_text(encoding="ascii").splitlines(), "map and scan differ in the site id")
    same([120.0, 60.0, 0.0, 0.0, 120.0, 5.0, 0.0, 60.0, 115.0, 60.0], [*m.area, *m.stations], "area and stations")
    # SF8, 125 kHz, 10 bytes: 8 + ceil((80 - 32 + 28 + 16) / 32) x 5 = 23 symbols, with the preamble 35.25 symbols of
    # 2.048 ms = 72.192 ms; at 1 % one frame every 7219.2 ms, rounded up, so one frame makes an update.
    need(m.radio == (868100000, 125000, 8, 10, 1, 7220), f"radio {m.radio}")
    need(100 <= m.particles <= 10_000, f"{m.particles} particles")
    need(all(math.isfinite(v) and v >= 0 for v in m.numbers) and m.numbers[0] > 0 and m.numbers[1] > 0, f"{m.numbers}")
    # Free space at 868.1 MHz: 20 log10(d) + 31.22 dB, d with 0.8 m between the antenna heights; 13 dBm + 6 dBi.
    for s in range(4):
        x, y = m.stations[2 * s:2 * s + 2]
        wrong = [abs(rssi - (19 - 31.22 - 10 * math.log10((cx - x) ** 2 + (cy - y) ** 2 + 0.64)))
                 for rssi, (cx, cy) in zip(m.rssi[s], m.cells(), strict=True) if math.dist((cx, cy), (x, y)) >= 10]
        need(sum(wrong) / len(wrong) <= 1.0 and max(wrong) <= 3.0,
             f"station {s + 1}: RSSI wrong by {sum(wrong) / len(wrong):.2f} dB on average, {max(wrong):.2f} dB at most")
    good("field", "map", site, scan, "--out", tmp / "again.bin")
    need((tmp / "again.bin").read_bytes() == m.raw, "the same scan gives another map")
    good("field", "map", site, scan, "--out", out, "--figures", tmp / "figures")
    need(is_png(tmp / "figures" / "map_rssi.png") and is_png(tmp / "figures" / "map_uncertainty.png"), "no pictures")
    # Every frame 3 dB up or down in turn: the means stay, one frame then scatters by 9 dB2 (12 with n - 1) more.
    even, even_scan = simulated(tmp, "--frames-per-direction", "4", name="even", world=("--preset", "free-space"))
    lines = []
    for line in even_scan.read_text(encoding="ascii").splitlines():
        cells = line.split(",")
        if len(cells) == 6 and cells[4] and cells[0].isdigit():
            cells[4] = str(float(cells[4]) + (3 if int(cells[3]) % 2 else -3))
        lines.append(",".join(cells))
    loud = tmp / "loud.csv"
    loud.write_text("\n".join(lines) + "\n", encoding="ascii", newline="\n")
    noise = []
    for path in (even_scan, loud):
        good("field", "map", even, path, "--out", tmp / "noise.bin")
        noise.append(MapFile(tmp / "noise.bin").numbers[1])
    need(5 <= noise[1] - noise[0] <= 25, f"noise {noise[0]:.2f} dB2, with 9 dB2 more scatter {noise[1]:.2f} dB2")
    # The largest grid in time: 441 nodes.
    big, big_scan = simulated(tmp, "--spacing", "5", name="big")
    begin = time.monotonic()
    good("field", "map", big, big_scan, "--out", tmp / "big.bin")
    need(time.monotonic() - begin <= 20, f"the map of 441 nodes took {time.monotonic() - begin:.0f} s")
    MapFile(tmp / "big.bin")


@criterion("E2.K3", "the map is honest about missing, partial and silent data")
def doubtful_data(tmp):
    site, scan = simulated(tmp)
    lines = scan.read_text(encoding="ascii").splitlines()
    nodes = {str(n) for n in range(56, 67)}  # the line y = 50 of the 10 m grid, 11 nodes

    def variant(name, keep):
        path = tmp / f"{name}.csv"
        rows = [line for line in lines if line.startswith(("#", "node")) or keep(*line.split(",")[:3])]
        path.write_text("\n".join(rows) + "\n", encoding="ascii", newline="\n")
        report = data("field", "map", site, path, "--out", tmp / f"{name}.bin")
        return report, MapFile(tmp / f"{name}.bin")

    def near(x, y):
        return abs(y - 50) <= 2

    _, whole = variant("whole", lambda n, d, s: True)
    report, missing = variant("missing", lambda n, d, s: n not in nodes)
    need(any("nodes 56, 57" in w for w in report["warnings"]), f"missing nodes not named: {report['warnings']}")
    _, partial = variant("partial", lambda n, d, s: n not in nodes or d == "1")
    # Within one map: the variance near the line y = 50 divided by that near the whole line y = 20.
    def ratio(m):
        beside = sum(m.mean_variance(s, lambda x, y: abs(y - 20) <= 2) for s in range(4))
        return sum(m.mean_variance(s, near) for s in range(4)) / beside

    ratios = [ratio(m) for m in (whole, partial, missing)]
    need(ratios[0] <= 1.05 and ratios[1] >= 1.08 and ratios[2] >= 1.15, f"variance whole, partial, missing: {ratios}")
    report, dead = variant("dead", lambda n, d, s: s != "3")
    need(dead.usable == 0b1011 and report["usable_stations"] == [1, 2, 4], f"station 3 is dead: bits {dead.usable}")
    need(set(dead.rssi[2]) == {0} and set(dead.variance[2]) == {0}, "an unusable station has numbers in its cells")
    need(any("station 3" in w for w in report["warnings"]), f"no warning about station 3: {report['warnings']}")
    # Silence: stations off at nodes 3 and 4, and a silent repeat of node 1, direction 1.
    small, _, small_id = new_site(tmp, *SMALL_SITE, name="small")
    silent = [(n, d, 2, {}) for n in (3, 4) for d in range(1, 5)]
    path = write_scan(tmp / "silent.csv", small_id, *full_node(1), *full_node(2), *silent, *full_node(5), *full_node(6),
                      (1, 1, 2, {}))
    report = data("field", "scan", small, path, "--csv", tmp / "silent_map.csv")
    found = scan_map(tmp / "silent_map.csv")
    node_row(found, (0.0, 0.0), [-70] * 4, [8] * 4)
    node_row(found, (20.0, 0.0), [-140] * 4, [0] * 4)
    need(report["warnings"] and any("no station heard: nodes 3, 4" in w for w in report["warnings"])
         and report["nodes_measured"] == 6, f"{report}")
    good("field", "map", small, path, "--out", tmp / "silent.bin")
    m = MapFile(tmp / "silent.bin")
    need(all(-75 <= v <= -65 for grid in m.rssi for v in grid), "a silent node pulls the expected RSSI down")
    # The same file twice, and a byte order mark in the scan and in the site file.
    twice = data("field", "scan", small, path, path)
    need(any("silent.csv: given twice" in w for w in twice["warnings"]), f"a file twice: {twice['warnings']}")
    need(twice["frames_received"] == report["frames_received"], f"a file given twice counts twice: {twice}")
    marked, marked_site = tmp / "marked.csv", tmp / "marked.json"
    marked.write_bytes(b"\xef\xbb\xbf" + path.read_bytes())
    marked_site.write_bytes(b"\xef\xbb\xbf" + small.read_bytes())
    same({**report, "warnings": 0}, {**data("field", "scan", marked_site, marked), "warnings": 0}, "byte order mark")
    nothing = write_scan(tmp / "nothing.csv", small_id, (1, 1, 2, {}))
    r = program("field", "map", small, nothing, "--out", tmp / "nothing.bin")
    need(r.returncode == 2 and r.stderr.startswith("error: ") and not (tmp / "nothing.bin").exists(),
         f"a scan without any frame: {r.returncode}, {r.stderr!r}")


@criterion("E2.K4", "the virtual receiver follows walks from the map file alone")
def follows_walks(tmp):
    compare_worlds(tmp, (1, 2, 3), 1.25)
    compare_worlds(tmp / "wide", (1, 2, 3), 1.25, width=120, height=60)
    m = MapFile(tmp / "w1.bin")
    n = 2 * m.nx * m.ny
    grids = [m.raw[128 + i * n:128 + (i + 1) * n] for i in range(8)]
    correlation, noise, offset, spread, low, high, leg = m.numbers
    # Plausible values in the units of the table: a map and a receiver with the same wrong unit agree with each other.
    middle = sorted(v for grid in m.variance for v in grid)[2 * m.nx * m.ny]
    for name, value, least, most in (
            ("correlation distance, m", correlation, 2, 150), ("noise variance, dB2", noise, 1, 60),
            ("median variance of a cell, dB2", middle, 4, 40), ("receiver offset, dB", offset, -10, 10),
            ("its deviation, dB", spread, 2, 10), ("least body loss, dB", low, 0, 15),
            ("largest body loss, dB", high, 8, 30), ("leg, s", leg, 10, 120)):
        need(least <= value <= most, f"{name}: {value:.4g} in the file, plausible {least} to {most}")
    variances = struct.unpack(f"<{2 * n}H", b"".join(grids[4:]))
    more = struct.pack(f"<{2 * n}H", *(min(65535, 10 * v) for v in variances))
    half = n // 2  # cells
    in_order = [v for s in range(4) for v in sorted(variances[s * half:(s + 1) * half])]
    turned = [v for s in (3, 2, 1, 0) for v in m.stations[2 * s:2 * s + 2]]
    # What is wrong in the file: (offset, bytes, how many times the error has to grow; None: any change).
    wrong = {
        "RSSI of stations 1 and 4 exchanged": (128, grids[3] + grids[1] + grids[2] + grids[0], 1.5),
        "variances x 10": (128 + 4 * n, more, 1.1),
        "variances of every station sorted": (128 + 4 * n, struct.pack(f"<{2 * n}H", *in_order), None),
        "station positions reversed": (24, struct.pack("<8f", *turned), 1.2),
        "period / 10": (76, struct.pack("<I", m.radio[5] // 10), 1.5),
        "noise x 100": (84, struct.pack("<f", 100 * noise), 1.1),
        "receiver offset 15 dB": (88, struct.pack("<2f", 15, 1), 1.5),
        "body loss 40 dB": (96, struct.pack("<2f", 40, 40), 1.5),
        "half the width": (16, struct.pack("<f", m.area[0] / 2), 1.5),
        "frames per update x 10": (74, struct.pack("<H", 10 * m.radio[4]), 1.3),
        "station 4 not usable": (60, bytes([0b0111]), None),
        "correlation x 100": (80, struct.pack("<f", 100 * correlation), None),
        "leg 1 s": (104, struct.pack("<f", 1), None),
        "100 particles": (62, struct.pack("<H", 100), None),
    }
    right = live_error(tmp / "w1_live.csv")

    def led_astray(item):
        name, (offset, new, times) = item
        stem = re.sub(r"\W+", "_", name)
        path, out = tmp / f"{stem}.bin", tmp / f"{stem}.csv"
        path.write_bytes(signed(m.raw[:offset] + new + m.raw[offset + len(new):]))
        good("field", "simulate-live", tmp / "w1.json", path, "--seed", 1, *WORLD_WALKS, "--csv", out)
        need(out.read_bytes() != (tmp / "w1_live.csv").read_bytes(), f"{name}: the same positions")
        error = live_error(out)
        need(times is None or error >= times * right, f"{name}: error {error:.1f} m, right {right:.1f} m")

    with ThreadPoolExecutor(4) as pool:
        list(pool.map(led_astray, wrong.items()))
    again = tmp / "again.csv"
    good("field", "simulate-live", tmp / "w1.json", tmp / "w1.bin", "--seed", 1, *WORLD_WALKS, "--csv", again)
    need(again.read_bytes() == (tmp / "w1_live.csv").read_bytes(), "the same command gives other positions")


@criterion("E2.K5", "in 12 worlds the live error is at most 10 % above the existing tracking", slow=True)
def as_good_as_before(tmp):
    compare_worlds(tmp, range(1, 13), 1.10)


@criterion("E2.K6", "wrong maps are refused, inputs are not overwritten, corrected stations give another map id")
def refused_map(tmp):
    site, scan = simulated(tmp, "--spacing", "20")
    path = tmp / "map.bin"
    report = data("field", "map", site, scan, "--out", path)
    raw = path.read_bytes()
    middle = len(raw) // 2
    other_site, other_scan = simulated(tmp, "--spacing", "20", "--name", "Other", name="other")
    good("field", "map", other_site, other_scan, "--out", tmp / "foreign.bin")
    cases = {"damaged": raw[:middle] + bytes([raw[middle] ^ 1]) + raw[middle + 1:], "cut": raw[:-100], "empty": b"",
             "longer": raw + b"\0", "version": signed(raw[:4] + b"\2\0" + raw[6:]), "text": scan.read_bytes(),
             "foreign": (tmp / "foreign.bin").read_bytes()}
    messages = {}
    for name, content in cases.items():
        bad, out = tmp / f"bad_{name}.bin", tmp / f"{name}_out.csv"
        bad.write_bytes(content)
        r = program("field", "simulate-live", site, bad, "--csv", out, "--track-walks", "1")
        need(r.returncode == 2 and r.stderr.startswith("error: ") and "Traceback" not in r.stderr
             and bad.name in r.stderr,
             f"{name}: exit code {r.returncode}, {r.stderr.strip()[-200:]!r}")
        need(not out.exists(), f"{name}: something was written")
        messages[name] = r.stderr.replace(bad.name, "")
    need("version" in messages["version"].lower() and "site" in messages["foreign"].lower(), f"unclear: {messages}")
    need(len({messages[k] for k in ("damaged", "version", "text", "foreign")}) == 4, f"a message twice: {messages}")
    kept = {p: p.read_bytes() for p in (site, scan, path)}
    commands = [("map", site, scan, "--out", site), ("map", site, scan, "--out", scan),
                ("simulate-live", site, path, "--csv", path), ("simulate-live", site, path, "--csv", site)]
    foreign_file = tmp / "letter.txt"
    foreign_file.write_text("Dear diary")
    kept[foreign_file] = foreign_file.read_bytes()
    commands.append(("map", site, scan, "--out", foreign_file))
    for command in commands:
        r = program("field", *command)
        need(r.returncode == 2 and all(p.read_bytes() == b for p, b in kept.items()),
             f"'field {command[0]} {command[-2]}' may overwrite {Path(command[-1]).name}")
    good("field", "map", site, scan, "--out", path)  # an old map may be replaced
    fixed = tmp / "fixed.json"
    good("field", "new", fixed, "--name", "Test site", "--spacing", "20",
         "--stations", "0,0", "100,0", "0,100", "95,100")
    corrected = data("field", "map", fixed, scan, "--out", tmp / "fixed.bin")
    need(corrected["site"] == report["site"] and corrected["map"] != report["map"],
         "a corrected station must change the map id")
    same([95.0, 100.0], list(MapFile(tmp / "fixed.bin").stations[6:8]), "corrected station")


@criterion("E2.K7", "docs/device-files.md describes the map and the live calculation")
def documented_map(tmp):
    text = (ROOT / "docs" / "device-files.md").read_text(encoding="utf-8")
    tables = [t for t in re.findall(r"(?:^\|.*\n)+", text, re.M) if re.search(r"^\| *0 *\|.*LMAP", t, re.M)]
    need(len(tables) == 1, f"{len(tables)} tables with a row at offset 0 that says LMAP")
    rows = {int(offset): kind for offset, kind in re.findall(r"^\| *(\d+) *\| *([^|]+?) *\|", tables[0], re.M)}
    expected = {0: "char", 4: "u16", 6: "u16", 8: "u32", 12: "u32", 16: "f32", 24: "f32", 56: "u16", 60: "u8", 61: "u8",
                62: "u16", 64: "u32", 68: "u32", 72: "u8", 73: "u8", 74: "u16", 76: "u32", 80: "f32", 84: "f32",
                88: "f32", 96: "f32", 104: "f32", 128: "i16"}
    wrong = [offset for offset, kind in expected.items() if not rows.get(offset, "").startswith(kind)]
    need(not wrong, f"the table of map.bin has no or another type at offset {wrong}")
    for word in ("CRC-32", "map id"):
        need(word in text, f"the document does not say anything about: {word}")
    start = re.search(r"^(#+) Live position.*\n", text, re.M)
    need(start, "no section 'Live position'")
    rest = text[start.end():]
    # The end of the section: the next heading of its level, but not a comment in a fenced block.
    hidden = re.sub(r"^```.*?^```", lambda block: re.sub(r"[^\n]", " ", block[0]), rest, flags=re.M | re.S)
    end = re.search(rf"^#{{1,{len(start[1])}}} ", hidden, re.M)
    section = " ".join(rest[:end.start() if end else None].split())
    need(re.search(r"\d\s*[kK]B", section), "'Live position' does not give the memory in kB")
    for word in ("particles", "period", "noise variance", "correlation distance", "receiver offset", "body loss",
                 "straight leg", "variance"):
        need(word in section, f"'Live position' does not say anything about: {word}")


# ----- stage 3 -----

WALK_COLUMNS = "time_ms,event,number,x_m,y_m,rssi_dbm,snr_db"


class WalkFile:
    """walk.csv read by its description in DECISIONS.md; only for files without faults."""

    def __init__(self, path):
        raw = path.read_bytes()
        need(b"\r" not in raw and raw.endswith(b"\n"), f"{path.name}: CRLF, or no line end at the end")
        lines = raw.decode("ascii").splitlines()
        need(lines[0] == "#lorasim-walk,1" and lines[5] == WALK_COLUMNS, f"{path.name} begins with {lines[:6]}")
        head = dict(line[1:].split(",") for line in lines[1:5])
        need(list(head) == ["site", "map", "period", "update"], f"{path.name}: the header names {list(head)}")
        self.site, self.map, self.period, self.per_update = head["site"], head["map"], int(head["period"]), int(
            head["update"])
        rows = [line.split(",") for line in lines[6:]]
        need(all(len(r) == 7 for r in rows) and rows[-1][1:] == ["end", "", "", "", "", ""], f"{path.name}: rows")
        self.end_ms = int(rows[-1][0])
        kinds = {kind: [r for r in rows[:-1] if r[1] == kind] for kind in ("frame", "point", "live")}
        need(sum(map(len, kinds.values())) == len(rows) - 1, f"{path.name}: unknown events")
        need(all(r[5] == r[6] == "" for r in kinds["point"] + kinds["live"])
             and all(r[3] == r[4] == "" for r in kinds["frame"]), f"{path.name}: cells that must be empty are not")
        self.frames = [(int(r[0]), int(r[2]), float(r[5])) for r in kinds["frame"]]
        self.presses = sorted((int(r[0]), int(r[2]), float(r[3]), float(r[4])) for r in kinds["point"])
        self.update_ms = self.period * self.per_update
        self.live = {}
        for r in kinds["live"]:
            need(int(r[0]) % self.update_ms == 0, f"{path.name}: a live row at {r[0]} ms")
            self.live[int(r[0]) // self.update_ms - 1] = float(r[3]), float(r[4])
        need(len(self.live) == len(kinds["live"]), f"{path.name}: two live rows of one update")
        cells = {(ms // self.period, station) for ms, station, _ in self.frames}
        need(len(cells) == len(self.frames) and {s for _, s in cells} <= {1, 2, 3, 4}, f"{path.name}: frames twice")
        self.updates = self.end_ms // self.update_ms

    def rssi(self):
        """Per update and station the mean RSSI, None for no frame."""
        found = [[[] for _ in range(4)] for _ in range(self.updates)]
        for ms, station, rssi in self.frames:
            if ms // self.update_ms < self.updates:
                found[ms // self.update_ms][station - 1].append(rssi)
        return [[sum(v) / len(v) if v else None for v in update] for update in found]

    def known(self, ms):
        """(x, y, direction or None while standing), or None."""
        for (t1, n1, x1, y1), (t2, n2, x2, y2) in itertools.pairwise(self.presses):
            if t1 <= ms <= t2 and t1 < t2:
                if n1 == n2:
                    return x1, y1, None
                share = (ms - t1) / (t2 - t1)
                return (x1 + share * (x2 - x1), y1 + share * (y2 - y1), math.atan2(y2 - y1, x2 - x1)
                        ) if n2 == n1 + 1 else None
        return None

    def middles(self):
        return [(k + 0.5) * self.update_ms for k in range(self.updates)]


def route_file(tmp, site, name, *points):
    path = tmp / f"{name}.csv"
    good("field", "route", site, "--out", path, "--points", *(f"{x},{y}" for x, y in points))
    return path


def mean(values):
    values = list(values)
    return sum(values) / len(values)


def percentile_90(values):
    values = sorted(values)
    place = 0.9 * (len(values) - 1)
    low = int(place)
    return values[low] + (place - low) * (values[min(low + 1, len(values) - 1)] - values[low])


def walk_table(path):
    """Rows of the CSV of field walk: numbers, None for an empty cell."""
    rows = table(path)
    need(rows[0] == ["time_s", "known_x_m", "known_y_m", "live_x_m", "live_y_m", "corrected_x_m", "corrected_y_m"],
         f"columns {rows[0]}")
    return [[float(v) if v else None for v in r] for r in rows[1:]]


@criterion("E3.K1", "the files saved by stages 1 and 2 are read with the same result, the map included")
def earlier_files(tmp):
    old_data(tmp)
    folder = shutil.copytree(ROOT / "tests" / "old-data" / "stage-2", tmp / "map-2")
    site, old_map = folder / "site.json", folder / "map.bin"
    expected = json.loads((folder / "expected-map.txt").read_text(encoding="utf-8").partition("\n")[2])
    m = MapFile(old_map)
    need(m.id == expected["field map --json"]["map"] == "dd70c903", f"the old map was changed: {m.id}")
    need(data("field", "simulate-live", site, old_map, "--track-walks", "1", "--track-minutes", "2")["map"] == m.id,
         "simulate-live names another map")
    route, walk = route_file(tmp, site, "route", (0, 0), (40, 0), (40, 20), (0, 20)), tmp / "walk.csv"
    good("field", "simulate-walk", site, route, "--map", old_map, "--out", walk, "--preset", "realistic")
    report = data("field", "walk", site, old_map, walk)
    need(report["map"] == report["recorded_with"] == m.id and report["mean_corrected_m"] < 20, f"{report}")


@criterion("E3.K2", "routes and the recordings of the virtual receiver have the documented form")
def routes(tmp):
    site, scan = simulated(tmp)
    route = tmp / "route.csv"
    places = [(0, 0), (60.5, 0), (60.5, 80), (10, 40), (50, 40), (50, 90), (5, 90), (5, 50), (55, 50), (90, 20),
              (40, 20), (90, 90)]
    report = data("field", "route", site, "--out", route, "--points", *(f"{x},{y}" for x, y in places))
    kind = ("--preset", "realistic")
    site_line = scan.read_text(encoding="ascii").splitlines()[1]
    need(route.read_bytes().decode("ascii").split("\n") == [
        "#lorasim-route,1", site_line, "point,x_m,y_m",
        *(f"{n},{x:.1f},{y:.1f}" for n, (x, y) in enumerate(places, 1)), ""],
        f"the route is {route.read_text(encoding='ascii')!r}")
    length = sum(math.dist(a, b) for a, b in itertools.pairwise(places))
    need(report["points"] == 12 and close(report["length_m"], length, 1e-3)
         and close(report["walking_time_s"], length, 1e-3) and report["warnings"] == [], f"{report}")
    lines = data("field", "route", site, "--out", tmp / "lines.csv", "--lines", "20")
    rows = [[float(v) for v in r] for r in table_after(tmp / "lines.csv", 3)]
    corners = [(x, y) for i, y in enumerate((10, 30, 50, 70, 90)) for x in ((0, 100) if i % 2 == 0 else (100, 0))]
    same([[n, *c] for n, c in enumerate(corners, 1)], rows, "lines")
    need(lines["points"] == 10 and close(lines["length_m"], 580, 1e-3), f"{lines}")
    for wrong in (("0,0",), ("0,0", "101,0"), ("0,0", "0,0"), ("0,0", "nan,5"), ("0,0", "5")):
        r = program("field", "route", site, "--out", tmp / "no.csv", "--points", *wrong)
        need(r.returncode == 2 and "Traceback" not in r.stderr and not (tmp / "no.csv").exists(), f"--points {wrong}")

    good("field", "map", site, scan, "--out", tmp / "map.bin")
    map_id = MapFile(tmp / "map.bin").id
    paused = 0
    for number in (1, 2, 3, 4):
        out = tmp / f"walk{number}.csv"
        report = data("field", "simulate-walk", site, route, "--out", out, "--map", tmp / "map.bin",
                      "--walk", number, *kind)
        w = WalkFile(out)
        need(f"#site,{w.site}" == site_line and w.map == report["map"] == map_id
             and (w.period, w.per_update) == (4122, 1),
             f"header of the walk: {w.site}, {w.map}, {w.period}, {w.per_update}")
        need(close(report["duration_s"], w.end_ms / 1000, 1e-6), f"{report}, the end is at {w.end_ms} ms")
        need([n for n, _ in itertools.groupby(p[1] for p in w.presses)] == list(range(1, 13)),
             f"presses {w.presses}")
        need(all(math.dist(p[2:], places[p[1] - 1]) < 1e-9 for p in w.presses), f"places of the presses {w.presses}")
        for (t1, n1, *p1), (t2, n2, *p2) in itertools.pairwise(w.presses):
            seconds = (t2 - t1) / 1000
            need(4.9 <= seconds <= 30.1 if n1 == n2 else 0.59 <= math.dist(p1, p2) / seconds <= 1.41,
                 f"{seconds} s from checkpoint {n1} to {n2}, {math.dist(p1, p2):.1f} m")
            paused += n1 == n2
        need(len(w.frames) >= 3.2 * w.updates and set(w.live) == set(range(w.updates)), "frames or live rows missing")
    need(2 <= paused <= 28, f"{paused} pauses at 40 checkpoints, about 12 expected")
    first = (tmp / "walk1.csv").read_bytes()
    need(first != (tmp / "walk2.csv").read_bytes(), "--walk changes nothing")
    good("field", "simulate-walk", site, route, "--out", tmp / "again.csv", "--map", tmp / "map.bin", *kind)
    need((tmp / "again.csv").read_bytes() == first, "the same command gives another recording")
    report = data("field", "simulate-walk", site, route, "--out", tmp / "bare.csv", "--preset", "realistic")
    bare = WalkFile(tmp / "bare.csv")
    need(bare.map == "none" and report["map"] is None and not bare.live, "a walk without a map")
    need(bare.frames == WalkFile(tmp / "walk1.csv").frames, "the map changes the frames received")
    for option in (("--drift-sigma", "0"), ("--facing-spread", "0"), ("--body-loss", "0"), ("--seed", "2")):
        good("field", "simulate-walk", site, route, "--out", tmp / f"other{option[0]}.csv", *kind, *option)
        need(WalkFile(tmp / f"other{option[0]}.csv").frames != bare.frames, f"{option[0]} changes nothing")
    # Another sub-band: 10 % duty cycle, several frames in one update.
    fast, fast_scan = simulated(tmp, "--sub-band", "869.4-869.65", name="fast")
    good("field", "map", fast, fast_scan, "--out", tmp / "fast.bin")
    fast_route = route_file(tmp, fast, "fast_route", *places)
    good("field", "simulate-walk", fast, fast_route, "--out", tmp / "fast_walk.csv", "--map", tmp / "fast.bin")
    w = WalkFile(tmp / "fast_walk.csv")
    m = MapFile(tmp / "fast.bin")
    need((w.period, w.per_update) == (m.radio[5], m.radio[4]) and w.per_update > 1, f"{w.period}, {w.per_update}")
    report = data("field", "walk", fast, tmp / "fast.bin", tmp / "fast_walk.csv", "--csv", tmp / "fast_out.csv")
    need(report["updates"] == w.updates and close(report["interval_s"], w.update_ms / 1000, 1e-9)
         and report["mean_corrected_m"] <= 8, f"{report}")
    for k, (row, ms) in enumerate(zip(walk_table(tmp / "fast_out.csv"), w.middles(), strict=True)):
        place = w.known(ms)
        need(close(row[0], ms / 1000, 1e-3) and (None not in row[1:3] and math.dist(row[1:3], place[:2]) < 2e-3 if place
                                                 else row[1:3] == [None, None]), f"update {k}: {row[:3]}, not {place}")


def table_after(path, header_lines):
    return [line.split(",") for line in path.read_text(encoding="ascii").splitlines()[header_lines:]]


P_MS = 4122  # the period of the default radio settings; one frame makes an update


def hand_walk(site_id, map_id):
    """Rows of a walk of 41 updates, and the places of the person. Speed 80 m in 20 cycles, a pause of 4 cycles,
    checkpoint 3 not pressed, 20 m in 8 cycles."""
    stations = [(0, 0), (100, 0), (0, 20), (100, 20)]
    presses = [(0, 1, 0, 10), (20, 2, 80, 10), (24, 2, 80, 10), (32, 4, 80, 20), (40, 5, 60, 20)]
    known = {k: (80 * (k + 0.5) / 20, 10) for k in range(20)} | {k: (80, 10) for k in range(20, 24)}
    known |= {k: (80 - 20 * (k - 32 + 0.5) / 8, 20) for k in range(32, 40)}
    rows = [f"{c * P_MS},point,{n},{x}.0,{y}.0,," for c, n, x, y in presses]
    for k in range(41):
        x, y = known.get(k, (80, 15) if k < 32 else (60, 20))
        for s, place in enumerate(stations, 1):
            rssi = 19 - 31.22 - 10 * math.log10(math.dist((x, y), place) ** 2 + 0.64)
            rows.append(f"{k * P_MS + 900 * s},frame,{s},,,{rssi:.1f},9.5")
        if k < 20:  # 5 m beside the known position, 10 m in update 19
            dx, dy = (3, 4) if k < 19 else (-6, 8)
            rows.append(f"{(k + 1) * P_MS},live,4,{x + dx:.3f},{y + dy:.3f},,")
    rows.sort(key=lambda row: int(row.split(",")[0]))
    head = ["#lorasim-walk,1", f"#site,{site_id}", f"#map,{map_id}", f"#period,{P_MS}", "#update,1", WALK_COLUMNS]
    return head, rows, f"{41 * P_MS + 100},end,,,,,", known


@criterion("E3.K3", "a hand-written recording gives the positions and errors worked out by hand")
def hand_written_walk(tmp):
    options = ("--width", "100", "--height", "20", "--stations", "0,0", "100,0", "0,20", "100,20")
    site, scan = simulated(tmp, *options, world=("--preset", "free-space"))
    good("field", "map", site, scan, "--out", tmp / "map.bin")
    m = MapFile(tmp / "map.bin")
    head, rows, end, known = hand_walk(m.site, m.id)

    def read(name, lines, last="\n"):
        path, out = tmp / f"{name}.csv", tmp / f"{name}_out.csv"
        path.write_bytes(("\n".join(lines) + last).encode("ascii"))
        report = data("field", "walk", site, tmp / "map.bin", path, "--csv", out, "--figures", tmp / f"{name}_figures")
        return report, walk_table(out)

    report, found = read("whole", [*head, *rows, end])
    need(len(found) == report["updates"] == 41 and report["points_pressed"] == [1, 2, 4, 5]
         and close(report["interval_s"], 4.122, 1e-9) and report["recorded_with"] == report["map"] == m.id, f"{report}")
    for k, (time_s, *cells) in enumerate(found):
        need(close(time_s, (k + 0.5) * 4.122, 1e-6), f"row {k + 1} is at {time_s} s")
        if k in known:
            need(None not in cells[:2] and math.dist(cells[:2], known[k]) < 1e-3,
                 f"update {k}: {cells[:2]}, not {known[k]}")
        else:
            need(cells[:2] == [None, None], f"update {k}: the position is unknown, not {cells[:2]}")
        need((cells[2] is None) == (k >= 20), f"update {k}: live {cells[2:4]}")
        need(None not in cells[4:] and 0 <= cells[4] <= 100 and 0 <= cells[5] <= 20,
             f"update {k}: corrected {cells[4:]}")
    # From 60 s on: updates 15 to 19 with the errors 5, 5, 5, 5, 10: mean 6, 90th percentile 5 + 0.6 x 5 = 8.
    need(close(report["mean_live_m"], 6, 1e-3) and close(report["p90_live_m"], 8, 1e-3), f"live errors: {report}")
    late = [math.dist(found[k][5:7], known[k]) for k in known if k >= 15]
    need(report["updates_compared"] == len(late) == 17 and close(report["mean_corrected_m"], mean(late), 1e-3)
         and close(report["p90_corrected_m"], percentile_90(late), 1e-3), f"corrected errors: {report}")
    need(mean(late) <= 8, f"the corrected route is {mean(late):.1f} m wrong on average, without any noise")
    need(report["warnings"] and all("not pressed: checkpoint 3" in w for w in report["warnings"]),
         f"{report['warnings']}")
    for name in ("walk.png", "errors.png"):
        need(is_png(tmp / "whole_figures" / name), f"no picture {name}")

    # The corrected route comes from the frames alone.
    for kind in ("point", "live"):
        less, rest = read(f"no_{kind}", [*head, *(row for row in rows if f",{kind}," not in row), end])
        need([r[5:7] for r in rest] == [r[5:7] for r in found], f"the {kind} rows change the corrected route")
        need(less["mean_live_m"] is None and (kind == "live" or less["points_pressed"] == []),
             f"no {kind} rows: {less}")
    # A press by mistake, taken back.
    mistake = [f"{5 * P_MS + 10},point,3,80.0,15.0,,", f"{6 * P_MS + 10},undo,3,,,,"]
    undone, same_route = read("undone", [*head, *rows, *mistake, end])
    need(same_route == found and undone["points_pressed"] == [1, 2, 4, 5]
         and not re.search(r"\bline \d", " ".join(undone["warnings"])), f"a press taken back: {undone}")
    # The same with a second press of a checkpoint: the presses before it still count.
    mistake = [f"{26 * P_MS + 10},point,2,80.0,10.0,,", f"{27 * P_MS + 10},undo,2,,,,"]
    undone, same_route = read("undone2", [*head, *rows, *mistake, end])
    need(same_route == found and undone["points_pressed"] == [1, 2, 4, 5]
         and not re.search(r"\bline \d", " ".join(undone["warnings"])), f"a second press taken back: {undone}")

    # The rows in another order.
    again, mixed = read("mixed", [*head, *rows[::-1], end])
    need(mixed == found and again["mean_live_m"] == report["mean_live_m"], "the order of the rows changes the result")

    # Faulty rows, each left out alone and named with its line.
    faulty = {0: "0,undo,1,,,,", 3: "4000,frame,7,,,-61.0,9.5", 20: "20000,frame,2,,,-261.0,9.5",
              40: f"{5 * P_MS + 950},frame,1,,,-20.0,9.5",
              60: f"{7 * P_MS},live,4,1.0,1.0,,", 80: "33000,frame,1,,-61.0,9.5", 90: "33000,jump,1,,,,",
              100: "-5,frame,1,,,-61.0,9.5", 110: f"{30 * P_MS},point,1,0.0,10.0,,",
              120: f"{33 * P_MS + 7},live,4,1.0,1.0,,", 130: f"{38 * P_MS},point,5,160.0,20.0,,",
              140: f"{35 * P_MS},undo,2,,,,", 150: f"{41 * P_MS + 200},point,5,60.0,20.0,,"}
    lines, numbers = [], []
    for i, row in enumerate(rows):
        if i in faulty:
            # The good row of the same update or cycle stands before: it counts.
            lines.append(faulty[i])
            numbers.append(len(head) + len(lines))
        lines.append(row)
    # The two rows that repeat a good one go behind it.
    for i in (40, 60):
        at = lines.index(faulty[i])
        lines.pop(at)
        lines.append(faulty[i])
    numbers = [len(head) + lines.index(row) + 1 for row in faulty.values()]
    after_end = f"{42 * P_MS},frame,1,,,-61.0,9.5"
    report2, found2 = read("faulty", [*head, *lines, end, after_end])
    numbers.append(len(head) + len(lines) + 2)
    text = " | ".join(report2["warnings"])
    need(all(re.search(rf"faulty\.csv, line {n}\b", text) for n in numbers),
         f"not all of the lines {numbers} are named: {text}")
    need(found2 == found, "faulty rows change the result")

    # The battery is cut in the last row; the last whole frame is of cycle 40.
    frames = [row for row in rows if not row.startswith(f"{40 * P_MS + 3600},")]
    report3, found3 = read("cut", [*head, *frames, f"{40 * P_MS + 3600},frame,4,,,-5"], last="")
    need(len(found3) == 41 and any("has no end" in w for w in report3["warnings"])
         and close(report3["mean_live_m"], 6, 1e-3), f"a cut recording: {len(found3)} updates, {report3}")
    # Without live positions and shorter than a minute there is nothing to compare.
    short = [row for row in rows if int(row.split(",")[0]) < 10 * P_MS and ",live," not in row]
    head[2] = "#map,none"
    report4, found4 = read("short", [*head, *short, f"{10 * P_MS},end,,,,,"])
    need(len(found4) == 10 and report4["recorded_with"] is None and report4["updates_compared"] == 0
         and report4["mean_live_m"] is report4["mean_corrected_m"] is report4["p90_live_m"] is None, f"{report4}")


@criterion("E3.K4", "a refresh walk gives the offset and the body loss, and corrects the map where the site changed")
def refreshed(tmp):
    site, scan = simulated(tmp, world=("--preset", "free-space", "--body-loss", "10"))
    route, walk = tmp / "lines.csv", tmp / "refresh.csv"
    good("field", "route", site, "--out", route, "--lines", "20")
    good("field", "simulate-walk", site, route, "--out", walk, "--preset", "free-space", "--body-loss", "10")
    before = data("field", "map", site, scan, "--out", tmp / "before.bin")
    old = MapFile(tmp / "before.bin")
    need(before["refresh"] is None and old.flags & 1 == 0, f"a map without a refresh walk: {before['refresh']}")
    w = WalkFile(walk)
    ways = [(w.known(ms), any(v is not None for v in rssi)) for ms, rssi in zip(w.middles(), w.rssi(), strict=True)]
    used = sum(heard and place is not None and place[2] is not None for place, heard in ways)
    need(used >= 100, f"only {used} updates on the way in a refresh walk of 580 m")

    def corrected(name, change):
        """The map corrected by the refresh walk with ``change(x, y, station)`` dB added to its frames."""
        path, lines = tmp / f"{name}.csv", []
        for line in walk.read_text(encoding="ascii").splitlines():
            cells = line.split(",")
            if len(cells) == 7 and cells[1] == "frame":
                place = w.known(int(cells[0]))
                cells[5] = str(round(float(cells[5]) + (change(place[0], place[1], int(cells[2])) if place else 0), 2))
            lines.append(",".join(cells))
        lines.append("5000,frame,1,,,-61.0,9.5")  # below the end
        path.write_text("\n".join(lines) + "\n", encoding="ascii", newline="\n")
        report = data("field", "map", site, scan, "--refresh", path, "--out", tmp / f"{name}.bin")
        m = MapFile(tmp / f"{name}.bin")
        need(m.flags & 1 == 1 and m.id == report["map"] != before["map"] and m.site == old.site, f"{name}: {report}")
        need(close(report["refresh"]["offset_db"], m.numbers[2], 0.01)
             and close(report["refresh"]["body_loss_db"], m.numbers[4], 0.01) and report["refresh"]["updates"] == used,
             f"{name}: {report['refresh']}, in the file {m.numbers[2:6]}, {used} updates on the way")
        need(f"{name}.csv, line {len(lines)}" in " ".join(report["warnings"]), f"the faulty row is not named: {report}")
        need(0 < m.numbers[3] <= 3 and 0 < m.numbers[5] <= 3, f"{name}: deviations {m.numbers[3], m.numbers[5]}")
        return m

    plain = corrected("plain", lambda x, y, s: 0)
    louder = corrected("louder", lambda x, y, s: 6)
    need(abs(plain.numbers[2]) <= 1 and abs(louder.numbers[2] - plain.numbers[2] - 6) <= 0.5,
         f"offset {plain.numbers[2]:.2f} dB, with 6 dB more {louder.numbers[2]:.2f} dB")
    need(abs(plain.numbers[4] - 10) <= 0.5, f"body loss {plain.numbers[4]:.1f} dB, true 10 dB")
    # Station 1 becomes 12 dB weaker where x > 60 m. The common offset takes a part, so the two sides are compared.
    changed = corrected("changed", lambda x, y, s: -12 if s == 1 and x > 60 else 0)

    def step(m, station):
        side = {True: [], False: []}
        for value, (x, _) in zip(m.rssi[station], m.cells(), strict=True):
            if x > 70 or x < 50:
                side[x > 70].append(value)
        return mean(side[True]) - mean(side[False])

    found = [step(changed, s) - step(plain, s) for s in range(4)]
    need(-14 <= found[0] <= -8, f"station 1: {found[0]:.1f} dB, true -12")
    need(all(abs(v) <= 1.5 for v in found[1:]), f"stations that did not change were changed: {found}")
    # Several frames in one update.
    fast, fast_scan = simulated(tmp, "--sub-band", "869.4-869.65", "--spacing", "20", name="fast")
    fast_route = route_file(tmp, fast, "fast_route", (0, 20), (100, 20), (100, 60), (0, 60))
    good("field", "simulate-walk", fast, fast_route, "--out", tmp / "fast_walk.csv")
    f = WalkFile(tmp / "fast_walk.csv")
    ways = [(f.known(ms), any(v is not None for v in rssi)) for ms, rssi in zip(f.middles(), f.rssi(), strict=True)]
    on_way = sum(heard and place is not None and place[2] is not None for place, heard in ways)
    report = data("field", "map", fast, fast_scan, "--refresh", tmp / "fast_walk.csv", "--out", tmp / "fast.bin")
    need(f.per_update > 1 and report["refresh"]["updates"] == on_way,
         f"{report['refresh']}, {on_way} updates on the way")
    # Without presses: no known way, so nothing to learn from.
    few = tmp / "few.csv"
    kept = [line for line in walk.read_text(encoding="ascii").splitlines() if ",point," not in line]
    few.write_text("\n".join(kept) + "\n", encoding="ascii", newline="\n")
    r = program("field", "map", site, scan, "--refresh", few, "--out", tmp / "few.bin")
    need(r.returncode == 2 and "few.csv" in r.stderr and not (tmp / "few.bin").exists(), f"no presses: {r.stderr!r}")


REFERENCE_WALK = """
import csv, json, sys
import numpy as np
from lorasim.tracking import Tracker
given = json.load(open(sys.argv[1]))
a = np.array([[float(v) for v in row] for row in list(csv.reader(open(given["nodes"])))[1:]])
tracker = Tracker([(0, 0), (100, 0), (0, 100), (100, 100)], 100, 100, a[:, 0], a[:, 1], a[:, 2:6], a[:, 6:10])
def rssi(rows):
    return np.array([[np.nan if v is None else v for v in row] for row in rows])
r = given["refresh"]
x, y, facing = np.array(r["known"]).T
tracker.refresh(x, y, facing, rssi(r["rssi"]), given["interval_s"])
for walk in given["walks"]:
    now, later = tracker.locate(rssi(walk)[None], given["interval_s"], 40.0, given["seed"])
    print(json.dumps([now[0].tolist(), later[0].tolist()]))
"""


def recorded_world(tmp, seed):
    """Mean errors (live, corrected, existing tracking live, existing tracking 40 s later) in one world, with a refresh
    walk and two walks of about 10 minutes along random checkpoints."""
    chance = random.Random(seed)
    site, scan = simulated(tmp, seed=seed, name=f"w{seed}")
    names = ("nodes.csv", "lines.csv", "refresh.csv", "map.bin")
    nodes, lines, refresh, map_bin = (tmp / f"w{seed}_{name}" for name in names)
    good("field", "scan", site, scan, "--csv", nodes)
    good("field", "route", site, "--out", lines, "--lines", "20")
    world = ("--preset", "realistic", "--seed", seed)
    good("field", "simulate-walk", site, lines, "--out", refresh, *world, "--drift-sigma", "0", "--walk", "9")
    good("field", "map", site, scan, "--refresh", refresh, "--out", map_bin)
    w = WalkFile(refresh)
    known = [(place, rssi) for place, rssi in zip(map(w.known, w.middles()), w.rssi(), strict=True)
             if place and place[2] is not None]
    given = {"nodes": str(nodes), "seed": seed, "interval_s": w.update_ms / 1000, "walks": [],
             "refresh": {"known": [k[0] for k in known], "rssi": [k[1] for k in known]}}
    errors, walks = [], []
    for number in (1, 2):
        points = [(chance.uniform(0, 100), chance.uniform(0, 100))]
        while sum(math.dist(a, b) for a, b in itertools.pairwise(points)) < 550:
            place = chance.uniform(0, 100), chance.uniform(0, 100)
            if math.dist(place, points[-1]) >= 10:
                points.append(place)
        route = route_file(tmp, site, f"w{seed}_route{number}", *((round(x, 1), round(y, 1)) for x, y in points))
        path, out = tmp / f"w{seed}_walk{number}.csv", tmp / f"w{seed}_out{number}.csv"
        good("field", "simulate-walk", site, route, "--out", path, "--map", map_bin, *world, "--walk", number)
        report = data("field", "walk", site, map_bin, path, "--csv", out)
        walk = WalkFile(path)
        late = [(k, place[:2]) for k, place in enumerate(map(walk.known, walk.middles()))
                if place and (k + 0.5) * walk.update_ms >= 60_000]
        found = walk_table(out)
        live = mean(math.dist(walk.live[k], place) for k, place in late if k in walk.live)
        later = mean(math.dist(found[k][5:7], place) for k, place in late)
        need(close(report["mean_live_m"], live, 0.01) and close(report["mean_corrected_m"], later, 0.01)
             and report["updates_compared"] == len(late) >= 60, f"seed {seed}: {report}, by the check {live}, {later}")
        given["walks"].append(walk.rssi())
        walks.append(late)
        errors.append([live, later])
    (tmp / f"w{seed}.txt").write_text(json.dumps(given))
    r = subprocess.run([sys.executable, "-c", REFERENCE_WALK, str(tmp / f"w{seed}.txt")], cwd=ROOT, timeout=60,
                       capture_output=True, encoding="utf-8", env=dict(os.environ, OPENBLAS_NUM_THREADS="1"))
    need(r.returncode == 0, f"the existing tracking failed: {r.stderr[-300:]}")
    for late, error, line in zip(walks, errors, r.stdout.splitlines(), strict=True):
        error += [mean(math.dist(route[k], place) for k, place in late) for route in json.loads(line)]
    return [mean(e[i] for e in errors) for i in range(4)]


@criterion("E3.K5", "in 12 worlds the live and the corrected route are as good as the existing tracking", slow=True)
def good_routes(tmp):
    with ThreadPoolExecutor(4) as pool:
        worlds = list(pool.map(lambda seed: recorded_world(tmp, seed), range(1, 13)))
    live, corrected, old_live, old_later = (mean(w[i] for w in worlds) for i in range(4))
    text = f"live {live:.2f} m (existing {old_live:.2f}), corrected {corrected:.2f} m (existing {old_later:.2f})"
    need(6.0 <= old_live <= 8.2 and 4.4 <= old_later <= 6.4, f"{text}: not recordings of the preset realistic")
    need(live <= 1.1 * old_live and corrected <= 1.1 * old_later and corrected <= 0.9 * live, text)


@criterion("E3.K6", "wrong recordings are refused, inputs and recordings are never overwritten")
def refused_walk(tmp):
    site, scan = simulated(tmp, "--spacing", "20")
    route, walk, map_bin = tmp / "route.csv", tmp / "walk.csv", tmp / "map.bin"
    good("field", "map", site, scan, "--out", map_bin)
    good("field", "route", site, "--out", route, "--points", "0,50", "100,50", "50,0")
    good("field", "simulate-walk", site, route, "--out", walk, "--map", map_bin, "--preset", "realistic")
    text = walk.read_text(encoding="ascii")
    rows = text.splitlines()
    cases = {"empty": "", "scan": scan.read_text(encoding="ascii"), "route": route.read_text(encoding="ascii"),
             "version": text.replace("#lorasim-walk,1", "#lorasim-walk,2"),
             "site": text.replace(rows[1], "#site,01234567"),
             "header": "\n".join(rows[:4]) + "\n",
             "period": text.replace("#period,4122", "#period,4000"), "update": text.replace("#update,1", "#update,2"),
             "silent": "\n".join(r for r in rows if ",frame," not in r) + "\n",
             "moment": "\n".join([*rows[:6], "0,point,1,0.0,50.0,,", "100,frame,1,,,-61.0,9.5", "900,end,,,,,"]) + "\n"}
    for name, content in cases.items():
        bad = tmp / f"bad_{name}.csv"
        bad.write_text(content, encoding="ascii", newline="\n")
        for command in (("walk", site, map_bin, bad, "--csv", tmp / "out.csv"),
                        ("map", site, scan, "--refresh", bad, "--out", tmp / "out.bin")):
            r = program("field", *command)
            need(r.returncode == 2 and r.stderr.startswith("error: ") and "Traceback" not in r.stderr
                 and bad.name in r.stderr, f"{command[0]}, {name}: {r.returncode}, {r.stderr.strip()[-200:]!r}")
            need(not (tmp / "out.csv").exists() and not (tmp / "out.bin").exists(), f"{command[0]}, {name}: written")
    # A map of another site, and another map of this site.
    other_site, other_scan = simulated(tmp, "--spacing", "20", "--name", "Other", name="other")
    good("field", "map", other_site, other_scan, "--out", tmp / "other.bin")
    r = program("field", "walk", site, tmp / "other.bin", walk)
    need(r.returncode == 2 and "other.bin" in r.stderr, f"a map of another site: {r.stderr!r}")
    good("field", "simulate-scan", site, "--out", tmp / "scan2.csv", "--preset", "realistic", "--seed", "5")
    good("field", "map", site, tmp / "scan2.csv", "--out", tmp / "map2.bin")
    report = data("field", "walk", site, tmp / "map2.bin", walk)
    old_id, new_id = MapFile(map_bin).id, MapFile(tmp / "map2.bin").id
    need(report["recorded_with"] == old_id and report["map"] == new_id
         and any(old_id in w and new_id in w for w in report["warnings"]), f"another map: {report}")
    # Nothing given or recorded may be lost.
    kept = {p: p.read_bytes() for p in (site, scan, route, walk, map_bin, tmp / "scan2.csv")}
    second = tmp / "scan2.csv"
    commands = [("simulate-walk", site, route, "--out", walk), ("simulate-walk", site, route, "--out", second),
                ("walk", site, map_bin, walk, "--csv", walk), ("walk", site, map_bin, walk, "--csv", second),
                ("walk", site, map_bin, walk, "--csv", map_bin), ("walk", site, map_bin, walk, "--csv", site),
                ("map", site, scan, "--refresh", walk, "--out", walk), ("scan", site, scan, "--csv", walk),
                ("simulate-live", site, map_bin, "--csv", second),
                ("route", site, "--points", "0,0", "50,50", "--out", walk), ("plan", site, "--out", walk),
                ("route", site, "--points", "0,0", "50,50", "--out", site)]
    for command in commands:
        r = program("field", *command)
        need(r.returncode == 2 and all(p.read_bytes() == b for p, b in kept.items()),
             f"'field {command[0]}' may overwrite {Path(command[-1]).name}")
    good("field", "route", site, "--points", "0,0", "50,50", "--out", route)  # a route may be replaced


@criterion("E3.K7", "docs/device-files.md: its route and walk are what the program writes and accepts")
def documented_walk(tmp):
    text = (ROOT / "docs" / "device-files.md").read_text(encoding="utf-8")
    site, scan = tmp / "example.json", tmp / "scan.csv"
    good("field", "new", site, "--name", "example", *SMALL_SITE)
    good("field", "simulate-scan", site, "--out", scan)
    good("field", "map", site, scan, "--out", tmp / "map.bin")
    blocks = {name: re.findall(rf"^```csv {name}\n(.*?)^```", text, re.M | re.S) for name in ("route", "walk")}
    need(all(len(b) == 1 for b in blocks.values()), "the document needs one block 'csv route' and one 'csv walk'")
    route = route_file(tmp, site, "route", (0, 0), (20, 0), (20, 10))
    need(blocks["route"][0] == route.read_text(encoding="ascii"), "the route is not the one the program writes")
    walk = tmp / "walk.csv"
    walk.write_text(blocks["walk"][0], encoding="ascii", newline="\n")
    report = data("field", "walk", site, tmp / "map.bin", walk)
    need(report["points_pressed"] == [1, 2, 3] and not re.search(r"\bline \d", " ".join(report["warnings"])),
         f"{report}")
    events = {line.split(",")[1] for line in blocks["walk"][0].splitlines()[6:]}
    need(events == {"frame", "point", "live", "end"}, f"the walk of the document shows only {events}")
    words = " ".join(text.split())
    for word in ("refresh walk", "time_ms", "even pace", "undo", "power cut"):
        need(word in words, f"the document does not say anything about: {word}")


# ----- stage 4 -----

PANEL = ("--preset", "realistic", "--seed", "3")
SITE_NUMBERS = {"site_name": "Garden", "site_width_m": 60, "site_height_m": 40, "site_spacing_m": 10,
                "site_stations": "1,2 60,0 0,40 58.5,40", "site_frames_per_direction": 3}
SITE_OPTIONS = ("--name", "Garden", "--width", "60", "--height", "40", "--spacing", "10", "--stations", "1,2", "60,0",
                "0,40", "58.5,40", "--frames-per-direction", "3")
POINTS = "5,5 55,5 55,20 5,20 5,35 55,35 5,5"


def window(tmp, *steps, options=PANEL, limit=110, longest_gap=2.0):
    """What the tab "Real site" shows after every step; see window_driver.py."""
    plan = tmp / f"steps{len(list(tmp.glob('steps*')))}.json"
    plan.write_text(json.dumps(steps, default=str), encoding="utf-8")
    env = dict(os.environ, QT_QPA_PLATFORM="offscreen", PYTHONUTF8="1")
    r = subprocess.run([sys.executable, str(Path(__file__).with_name("window_driver.py")), str(plan), *options],
                       cwd=ROOT, env=env, timeout=limit, capture_output=True, encoding="utf-8", errors="replace")
    need(r.returncode == 0, f"the window: {r.stderr.strip()[-300:]}")
    shown = json.loads(r.stdout.strip().splitlines()[-1])
    for step, after in zip(steps, shown, strict=True):
        need(after["unexpected"] == [], f"{step}: another dialog opened: {after['unexpected']}")
        need(after["clicked"] is not False, f"{step}: the button is disabled")
        need(after["gap_s"] <= longest_gap, f"{step}: the window did not react for {after['gap_s']:.1f} s")
        need("'field " not in after["status"] + after["report"], f"{step}: names a terminal command: {after['status']}")
        need(not after["views"] or after["canvas"] is not None, f"{step}: no picture is shown")
    need("Traceback" not in r.stderr, f"an error in the window: {r.stderr.strip()[-300:]}")
    return shown


def click(name, file=None, **more):
    return {"click": name, **({} if file is None else {"file": file}), **more}


def went_well(steps, shown):
    for step, after in zip(steps, shown, strict=True):
        need(not after["status"].startswith("error"), f"{step}: {after['status']}")


@criterion("E4.K1", "the files saved by stages 1 to 3 give the same results in the window and in the terminal")
def files_in_window(tmp):
    folder = shutil.copytree(ROOT / "tests" / "old-data" / "stage-3", tmp / "data")
    expected = json.loads((folder / "expected-walk.txt").read_text(encoding="utf-8").partition("\n")[2])
    rows = expected["field walk ... --csv"]
    old_map = MapFile(folder / "corrected-map.bin")

    def same_walk(path):
        found = [r for r in table(path)[1:]]
        need(len(found) == len(rows) - 1, f"{path.name}: {len(found)} updates")
        for old, now in zip(rows[1:], found, strict=True):
            same([float(v) if v else None for v in old[:5]], [float(v) if v else None for v in now[:5]], path.name)
            need(math.dist(map(float, old[5:]), map(float, now[5:])) <= 2, f"{path.name}: corrected {now[5:]}")

    def same_map(path):
        m = MapFile(path)
        need(m.flags == 1 and all(close(a, b, 0.01) for a, b in zip(old_map.numbers, m.numbers, strict=True))
             and all(abs(a - b) < 0.05 for s in range(4) for a, b in zip(old_map.rssi[s], m.rssi[s], strict=True)),
             f"{path.name} is not the map of stage 3")

    site, scan, refresh, walk = (folder / f"{n}" for n in ("site.json", "scan.csv", "refresh.csv", "walk.csv"))
    report = data("field", "map", site, scan, "--refresh", refresh, "--out", tmp / "terminal.bin")
    same(expected["field map site.json scan.csv --refresh refresh.csv --json"]["refresh"], report["refresh"], "refresh",
         1e-3)
    same_map(tmp / "terminal.bin")
    good("field", "walk", site, folder / "corrected-map.bin", walk, "--csv", tmp / "terminal.csv")
    same_walk(tmp / "terminal.csv")
    steps = [click("site_open", site), click("scan_read", [scan]), click("scan_csv_save", tmp / "scan_map.csv"),
             click("refresh_read", refresh), click("map_save", tmp / "window.bin"),
             click("map_open", folder / "corrected-map.bin"), click("walk_read", walk),
             click("walk_csv_save", tmp / "window.csv")]
    for number in (1, 2):
        old = shutil.copytree(ROOT / "tests" / "old-data" / f"stage-{number}", tmp / f"data-{number}")
        steps += [click("site_open", old / "site.json"), click("scan_read", [old / "scan.csv"]),
                  click("scan_csv_save", tmp / f"scan_map-{number}.csv")]
    went_well(steps, window(tmp, *steps))
    same_walk(tmp / "window.csv")
    same_map(tmp / "window.bin")
    for name, stage in (("scan_map.csv", 3), ("scan_map-1.csv", 1), ("scan_map-2.csv", 2)):
        text = (ROOT / "tests" / "old-data" / f"stage-{stage}" / "expected.txt").read_text(encoding="utf-8")
        old = [line.split(",") for line in text.partition("scan.csv --csv\n")[2].splitlines()[1:]]
        same([[float(v) for v in r] for r in old], [[float(v) for v in r] for r in table(tmp / name)[1:]], name)


@criterion("E4.K2", "the whole path in the window writes the same files and reports as the terminal commands")
def whole_path(tmp):
    w, t = tmp / "window", tmp / "terminal"
    w.mkdir()
    t.mkdir()
    steps = [
        click("site_new", w / "site.json", site=SITE_NUMBERS), click("plan_save", w / "plan.csv", set={"seed": 3}),
        click("virtual_scan", w / "scan.csv"), click("scan_read", [w / "scan.csv"]),
        click("scan_csv_save", w / "nodes.csv"), click("map_save", w / "first.bin"),
        click("refresh_route_save", w / "lines.csv", set={"refresh_lines": 10}),
        click("virtual_refresh", w / "refresh.csv"), click("refresh_read", w / "refresh.csv"),
        click("map_save", w / "map.bin"), click("route_save", w / "route.csv", set={"route_points": POINTS}),
        click("virtual_walk", w / "walk.csv"), click("walk_read", w / "walk.csv"),
        click("walk_csv_save", w / "routes.csv"), click("pictures_save", w / "pictures"),
        click("map_open", w / "first.bin"), click("walk_read", w / "walk.csv"),
        click("walk_csv_save", w / "other-map.csv"), click("refresh_forget"), click("map_save", w / "without.bin")]
    world = PANEL
    commands = [
        ("new", t / "site.json", *SITE_OPTIONS), ("plan", t / "site.json", "--out", t / "plan.csv"),
        ("simulate-scan", t / "site.json", "--out", t / "scan.csv", *world), ("scan", t / "site.json", t / "scan.csv"),
        ("scan", t / "site.json", t / "scan.csv", "--csv", t / "nodes.csv"),
        ("map", t / "site.json", t / "scan.csv", "--out", t / "first.bin"),
        ("route", t / "site.json", "--out", t / "lines.csv", "--lines", "10"),
        ("simulate-walk", t / "site.json", t / "lines.csv", "--out", t / "refresh.csv", *world, "--drift-sigma", "0"),
        None,
        ("map", t / "site.json", t / "scan.csv", "--refresh", t / "refresh.csv", "--out", t / "map.bin"),
        ("route", t / "site.json", "--out", t / "route.csv", "--points", *POINTS.split()),
        ("simulate-walk", t / "site.json", t / "route.csv", "--map", t / "map.bin", "--out", t / "walk.csv", *world,
         "--walk", "2"),
        ("walk", t / "site.json", t / "map.bin", t / "walk.csv"),
        ("walk", t / "site.json", t / "map.bin", t / "walk.csv", "--csv", t / "routes.csv", "--figures",
         tmp / "terminal-pictures"),
        None, None, ("walk", t / "site.json", t / "first.bin", t / "walk.csv", "--csv", t / "other-map.csv")]
    with ThreadPoolExecutor(1) as pool:
        running = pool.submit(window, tmp, *steps, options=PANEL[:2])
        said = [good("field", *c) if c else "" for c in commands]
        shown = running.result()
    went_well(steps, shown)
    for path in sorted(t.iterdir()):
        need((w / path.name).is_file() and (w / path.name).read_bytes() == path.read_bytes(),
             f"{path.name} of the window is not that of the terminal")
    need((w / "without.bin").read_bytes() == (t / "first.bin").read_bytes(), "the refresh walk is not forgotten")
    # Every line of the terminal's report is in the window's.
    for i in (0, 3, 5, 9, 12, 17):
        lines = [line.strip() for line in said[i if i != 17 else -1].splitlines() if line.strip()]
        need(lines and all(line in shown[i]["report"] for line in lines),
             f"{steps[i]['click']}: {shown[i]['report']!r}")
    for i, views in ((0, ["Site"]), (3, ["Site", "Scan: RSSI", "Scan: coverage"]),
                     (5, ["Site", "Scan: RSSI", "Scan: coverage", "Map: RSSI", "Map: uncertainty"]),
                     (12, ["Site", "Scan: RSSI", "Scan: coverage", "Map: RSSI", "Map: uncertainty", "Walk: routes",
                           "Walk: over time", "Walk: errors"]),
                     (15, ["Site", "Scan: RSSI", "Scan: coverage", "Map: RSSI", "Map: uncertainty"])):
        need(shown[i]["views"] == views, f"after {steps[i]['click']} the pictures are {shown[i]['views']}")
    pictures = {p.name for p in (w / "pictures").iterdir()}
    need(pictures == {"site.png", "rssi.png", "coverage.png", "map_rssi.png", "map_uncertainty.png", "walk.png",
                      "walk_time.png", "errors.png"} and all(is_png(w / "pictures" / p) for p in pictures),
         f"pictures {pictures}")
    pictures = {p.name for p in (tmp / "terminal-pictures").iterdir()}
    need(pictures == {"walk.png", "walk_time.png", "errors.png"}, f"'field walk --figures' writes {pictures}")


@criterion("E4.K3", "the tab offers only what is possible, and a refused or cancelled step changes nothing")
def guarded_tab(tmp):
    first, scan1 = simulated(tmp, "--width", "40", "--height", "20", name="first")
    second, scan2 = simulated(tmp, "--name", "Other", "--width", "40", "--height", "20", name="second")
    good("field", "map", first, scan1, "--out", tmp / "map.bin")
    good("field", "map", second, scan2, "--out", tmp / "other.bin")
    route = route_file(tmp, first, "route", *((0, 0), (40, 0), (40, 20), (0, 20)) * 3)
    good("field", "simulate-walk", first, route, "--map", tmp / "map.bin", "--out", tmp / "walk.csv")
    good("field", "simulate-walk", first, route, "--out", tmp / "refresh.csv")
    kept = {p: p.read_bytes() for p in tmp.iterdir()}
    (tmp / "new").mkdir()
    site = {"site_new", "site_open", "plan_save", "scan_read", "map_open", "refresh_route_save", "route_save",
            "pictures_save", "virtual_scan"}
    scan = site | {"scan_csv_save", "map_save", "refresh_read"}
    walk = scan | {"walk_read", "walk_csv_save"}
    routes = walk | {"refresh_forget", "virtual_refresh", "virtual_walk"}
    points = "route_points"
    # Every step with what it does: the name of a file refused, None for a dialog that was cancelled, or the buttons
    # that work afterwards.
    plan = [
        ({}, {"site_new", "site_open"}),
        (click("site_open", scan1), "first.csv"), (click("site_open"), None),
        (click("site_new", tmp / "no.json", site={"site_name": "bad/name"}), None),
        (click("site_new", first, site={"site_name": "Third"}), "first.json"),
        (click("site_new", site={}), None),
        (click("site_open", first), site),
        (click("scan_read", [scan2]), "second.csv"), (click("scan_read"), None), (click("scan_read", [scan1]), scan),
        (click("scan_read", [tmp / "walk.csv"]), "walk.csv"), (click("map_save", scan1), "first.csv"),
        (click("map_open", tmp / "other.bin"), "other.bin"),
        (click("map_open", tmp / "map.bin"), scan | {"walk_read"}),
        (click("walk_read", scan1), "first.csv"), (click("walk_read", tmp / "walk.csv"), walk),
        (click("walk_read", tmp / "second.csv"), "second.csv"), (click("walk_csv_save", scan1), "first.csv"),
        (click("walk_csv_save", tmp / "map.bin"), "map.bin"), (click("virtual_scan", scan1), "first.csv"),
        (click("plan_save", tmp / "walk.csv"), "walk.csv"),
        (click("route_save", tmp / "bad.csv", set={points: "0,0 90,0"}), ""),
        (click("route_save", tmp / "bad.csv", set={points: "0,0 here"}), ""),
        (click("refresh_read", scan1), "first.csv"),
        (click("refresh_read", tmp / "refresh.csv"), walk | {"refresh_forget"}),
        (click("scan_read", [scan1]), walk | {"refresh_forget"}),
        (click("refresh_route_save", tmp / "new" / "lines.csv"), walk | {"refresh_forget", "virtual_refresh"}),
        (click("route_save", tmp / "new" / "route.csv", set={points: "0,0 40,0 40,20"}), routes),
        (click("virtual_walk", tmp / "walk.csv"), "walk.csv"),
        (click("site_open", second), site)]
    steps = [step for step, _ in plan]
    shown = window(tmp, *steps)
    need({p: p.read_bytes() for p in kept} == kept, "a file of the user was changed")
    left = {p.name for p in tmp.iterdir()} - {p.name for p in kept} - {"new"}
    need(all(name.startswith("steps") for name in left), f"a refused step wrote {left}")
    before = None
    for (step, outcome), after in zip(plan, shown, strict=True):
        if isinstance(outcome, set):
            need(not after["status"].startswith("error"), f"{step}: {after['status']}")
            need(set(after["enabled"]) == outcome, f"{step}: the buttons that work differ in "
                 f"{sorted(set(after['enabled']) ^ outcome)}")
        else:
            need(all(after[k] == before[k] for k in ("enabled", "views", "view", "report")), f"{step} changed the tab")
        if isinstance(outcome, str):
            need(after["status"].startswith("error: ") and outcome in after["status"], f"{step}: {after['status']!r}")
        before = after
    need(shown[3]["site_error"] and shown[3]["asked"] == [], f"a wrong name in the dialog: {shown[3]['site_error']!r}")
    need(shown[5]["site_start"] == "Third", "the values of a site that could not be saved are lost")
    need("Walk: routes" in shown[25]["views"], "a new scan removes the results of the map and the walk")
    need(shown[-1]["views"] == ["Site"], f"another site keeps the pictures {shown[-1]['views']}")


@criterion("E4.K4", "a long calculation shows its progress, keeps the window alive and can be cancelled", slow=True)
def long_walk(tmp):
    site, scan = simulated(tmp, "--spacing", "20")
    good("field", "map", site, scan, "--out", tmp / "map.bin")
    route = route_file(tmp, site, "route", *((0, 0) if i % 2 else (100, 100) for i in range(80)))
    good("field", "simulate-walk", site, route, "--map", tmp / "map.bin", "--out", tmp / "long.csv")
    route = route_file(tmp, site, "route2", (0, 0), (100, 0), (100, 100))
    good("field", "simulate-walk", site, route, "--map", tmp / "map.bin", "--out", tmp / "short.csv")
    steps = [click("site_open", site), click("map_open", tmp / "map.bin"), click("walk_read", tmp / "short.csv"),
             click("walk_read", tmp / "long.csv", cancel_after=6), click("walk_read", tmp / "short.csv"),
             click("route_save", tmp / "again.csv", set={"route_points": " ".join(["0,0 100,100"] * 140)}),
             click("virtual_walk", tmp / "virtual.csv", cancel_after=1)]
    shown = window(tmp, *steps, longest_gap=1.5)
    went_well(steps, shown)
    cut = shown[3]
    need(cut["stopped_s"] is not None, "the long walk was over before it could be cancelled")
    need(cut["stopped_s"] <= 5, f"Cancel took {cut['stopped_s']:.1f} s")
    need(cut["still_works_s"] <= 0.4, "the cancelled calculation goes on")
    need(len({s for s in cut["statuses"][:-1] if re.search(r"\d", s)}) >= 2, f"no progress: {cut['statuses']}")
    need("cancelled" in cut["status"] and all(cut[k] == shown[2][k] for k in ("enabled", "views", "view", "report")),
         f"after Cancel: {cut['status']!r}")
    need(shown[4]["report"] == shown[2]["report"], "the window does not work after Cancel")
    virtual = shown[6]
    need(virtual["stopped_s"] is not None, "the virtual walk was over before it could be cancelled")
    need(virtual["stopped_s"] <= 2.5 and virtual["still_works_s"] <= 0.4,
         f"Cancel took {virtual['stopped_s']:.1f} s for the virtual walk, or it goes on")
    need("cancelled" in virtual["status"] and not (tmp / "virtual.csv").exists(), f"after it: {virtual['status']!r}")


@criterion("E4.K5", "at the usual and at the smallest size no button is cut and the picture chosen is shown")
def sizes(tmp):
    site, scan = simulated(tmp, "--spacing", "20")
    good("field", "map", site, scan, "--out", tmp / "map.bin")
    steps = [{}, click("site_open", site, screenshot=tmp / "usual.png"), click("scan_read", [scan]),
             click("map_open", tmp / "map.bin"), {"set": {"site_view": "Site"}}, {"set": {"site_view": "Scan: RSSI"}},
             {"set": {"site_view": "Map: uncertainty"}},
             {"set": {"site_view": "Site"}}, {"size": [10, 10], "screenshot": tmp / "smallest.png"},
             {"tab": "Map", "size": [1360, 880]}]
    shown = window(tmp, *steps)
    went_well(steps, shown)
    need(shown[0]["tabs"] == ["Map", "RSSI / coverage", "Error", "Sweeps", "Compare", "Tracking", "Real site"]
         and shown[0]["first_status"] == "Ready.", f"at the start: {shown[0]['tabs']}, {shown[0]['first_status']}")
    seen = [after["canvas"]["picture"] for after in shown[4:8]]
    need(seen[0] == seen[3] and len({*seen}) == 3, "site_view does not choose the picture")
    need([after["view"] for after in shown[1:4]] == ["Site", "Scan: RSSI", "Map: RSSI"], "not the picture of the step")
    need(len({after["canvas"]["picture"] for after in shown[1:4]}) == 3,
         "a step chooses a picture but does not show it")
    for after, least in [*((after, (900, 500)) for after in shown[1:8]), (shown[8], (400, 300))]:
        size = after["canvas"]["size"]
        need(size[0] >= least[0] and size[1] >= least[1], f"only {size} pixels of the picture are seen")
    need([after["panel"] for after in shown] == [False] * 9 + [True],
         "the panel of the simulator is to be hidden in the tab Real site only")
    for after in shown[:-1]:
        need(after["cut"] == [], f"cut buttons: {after['cut']}")
        need(after["smallest"][0] <= 1270 and after["smallest"][1] <= 720, f"the window needs {after['smallest']}")
    need(is_png(tmp / "usual.png") and is_png(tmp / "smallest.png"), "no screenshots")
    # Every picture of a site like the one in the README, drawn for the size it has in the tab.
    world, recorded = simulated(tmp, "--width", "60", "--height", "40", name="garden")
    good("field", "map", world, recorded, "--out", tmp / "garden.bin")
    route = route_file(tmp, world, "route", *(tuple(map(float, p.split(","))) for p in POINTS.split()))
    good("field", "simulate-walk", world, route, "--map", tmp / "garden.bin", "--out", tmp / "walk.csv")
    steps = [click("site_open", world), click("scan_read", [recorded]), click("map_open", tmp / "garden.bin"),
             click("walk_read", tmp / "walk.csv"),
             *({"set": {"site_view": view}} for view in ("Scan: coverage", "Map: uncertainty", "Walk: errors",
                                                              "Walk: over time", "Walk: routes")),
             *({"set": {"site_highlight": name}} for name in ("Known route", "Live", "Corrected", "All paths"))]
    shown = window(tmp, *steps)
    for after in shown:
        canvas, least = after["canvas"], 0.65 if after["view"].startswith(("Scan", "Map")) else 0.75
        need(canvas["cut_off"] <= 2, f"{after['view']}: {canvas['cut_off']:.0f} pixels of the picture are cut off")
        alone = after["view"] in ("Site", "Walk: routes")
        need(canvas["plot"] >= least and (not alone or canvas["largest"] >= 0.7),
             f"{after['view']}: the plot takes only {canvas['largest']:.0%} of the picture")
    look = shown[3]["canvas"]
    need(look["timed"] == ["later", "now", "true"], f"only {look['timed']} darken with time, as in the tab Tracking")
    seen = [after["canvas"]["picture"] for after in shown[8:13]]
    need(seen[0] == seen[4] and len(set(seen)) == 4, "site_highlight does not change the picture")


@criterion("E4.K6", "a refresh route that is too short is announced, and no CSV file replaces a map")
def leftovers(tmp):
    site, scan = simulated(tmp, "--sf", "12", "--spacing", "50")
    report = data("field", "route", site, "--out", tmp / "short.csv", "--lines", "30")
    need(any("20" in w and "refresh" in w for w in report["warnings"]), f"no warning: {report}")
    report = data("field", "route", site, "--out", tmp / "long.csv", "--lines", "3")
    need(report["warnings"] == [], f"{report}")
    good("field", "new", tmp / "usual.json", "--name", "Usual")
    report = data("field", "route", tmp / "usual.json", "--out", tmp / "usual.csv", "--lines", "30")
    need(report["warnings"] == [], f"a warning about a route long enough: {report}")
    good("field", "map", site, scan, "--out", tmp / "map.bin")
    before = (tmp / "map.bin").read_bytes()
    (tmp / "pictures").mkdir()
    (tmp / "pictures" / "rssi.png").write_bytes(before)
    r = program("field", "scan", site, scan, "--figures", tmp / "pictures")
    need(r.returncode == 2 and [p.read_bytes() for p in (tmp / "pictures").iterdir()] == [before], f"{r.stderr!r}")
    r = program("field", "scan", site, scan, "--csv", tmp / "map.bin")
    need(r.returncode == 2 and "map.bin" in r.stderr and (tmp / "map.bin").read_bytes() == before, f"{r.stderr!r}")


@criterion("E4.K7", "the README leads through the window and the field, and its practice commands work", slow=True)
def readme(tmp):
    text = (ROOT / "README.md").read_text(encoding="utf-8")
    words = " ".join(text.split())
    for old in ("not yet in the window", "does not read real measurements"):
        need(old not in words, f"the README still says: {old}")
    parts = dict(re.findall(r"^### (.+?)\n(.*?)(?=^#{2,3} |\Z)", text, re.M | re.S))
    need({"In the window", "In the field"} <= set(parts), f"the README has the parts {sorted(parts)}")
    texts = window(tmp, {})[0]["texts"]
    missing = [t for t in texts.values() if t.rstrip(". …") not in " ".join(parts["In the window"].split())]
    need(missing == [], f"'In the window' does not name the buttons {missing}")
    field = " ".join(parts["In the field"].split())
    absent = [w for w in ("height", "button", "checkpoint", "power cut", "refresh walk") if w not in field.lower()]
    need(absent == [] and len(field.split()) >= 300, f"'In the field' says nothing of {absent}, or is a stub")
    lines = [line for line in text.splitlines() if line.startswith("python -m lorasim field") and "practice" in line]
    need(len(lines) >= 12, f"{len(lines)} practice commands")
    env = dict(os.environ, PYTHONPATH=str(ROOT), PYTHONUTF8="1", QT_QPA_PLATFORM="offscreen")
    for line in lines:
        r = subprocess.run([sys.executable, *shlex.split(line)[1:]], cwd=tmp, env=env, capture_output=True, timeout=60,
                           encoding="utf-8", errors="replace")
        need(r.returncode == 0, f"{line}: {r.stderr.strip()[-200:]}")


def record():
    BASELINE.mkdir(exist_ok=True)
    for name, command in OLD_COMMANDS.items():
        (BASELINE / f"{name}.json").write_text(json.dumps(data(*command), indent=1) + "\n", encoding="utf-8")
    with tempfile.TemporaryDirectory() as tmp:
        for name in OLD_CSV:
            old_table(name, Path(tmp))
            (BASELINE / f"{name}.csv").write_bytes((Path(tmp) / f"{name}.csv").read_bytes())


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--stage", type=int)
    parser.add_argument("--only")
    parser.add_argument("--record", action="store_true")
    args = parser.parse_args()
    if args.record:
        record()
        return 0
    chosen = []
    for name, text, slow, run in CRITERIA:
        stage = int(name[1:name.index(".")])
        if args.only is not None:
            wanted = name == args.only
        elif args.stage is not None:
            wanted = stage == args.stage or (stage < args.stage and not slow)
        else:
            wanted = True
        if wanted:
            chosen.append((name, text, run))
    if not chosen:
        print("no such criterion")
        return 1
    passed = 0
    for name, text, run in chosen:
        try:
            with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp:
                run(Path(tmp))
        except Bad as exc:
            print(f"FAIL {name} {text}: {exc}", flush=True)
        except Exception as exc:  # an error in one criterion does not stop the others
            print(f"FAIL {name} {text}: {type(exc).__name__}: {exc}", flush=True)
        else:
            passed += 1
            print(f"OK {name} {text}", flush=True)
    print(f"RESULT: {passed}/{len(chosen)}")
    return 0 if passed == len(chosen) else 1


if __name__ == "__main__":
    sys.exit(main())
