"""Checks every criterion of PLAN.md by running the program from the outside, on temporary data.

    verify.py             all criteria
    verify.py --stage N   criteria of stage N and the fast ones of earlier stages
    verify.py --only ID   one criterion
    verify.py --record    write the baseline of stage 0 (only on the version before this project)
"""
import argparse
import csv
import json
import math
import os
import re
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
                  "test_save_figures_checks_every_target_before_writing_any")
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
    turned = [v for s in (3, 2, 1, 0) for v in m.stations[2 * s:2 * s + 2]]
    # What is wrong in the file: (offset, bytes, how many times the error has to grow; None: any change).
    wrong = {
        "RSSI of stations 1 and 4 exchanged": (128, grids[3] + grids[1] + grids[2] + grids[0], 1.5),
        "variances x 10": (128 + 4 * n, more, 1.1),
        "variance the same in all cells": (128 + 4 * n, struct.pack("<H", round(100 * middle)) * 2 * n, None),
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
