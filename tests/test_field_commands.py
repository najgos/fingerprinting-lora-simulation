"""The terminal commands ``field new``, ``field plan``, ``field simulate-scan``, ``field scan``, ``field map``,
``field simulate-live``, ``field route``, ``field simulate-walk`` and ``field walk``."""
import csv
import errno
import json
import math
import os
import re
import struct
import subprocess
import sys
import zlib
from pathlib import Path

import pytest

from lorasim import field_commands
from lorasim.__main__ import main
from lorasim.sites import read_site

ROOT = Path(__file__).resolve().parent.parent
SMALL = ["--name", "Test site", "--width", "20", "--height", "10", "--frames-per-direction", "2"]


def good(capsys, *args):
    assert main(["field", *map(str, args)]) == 0
    return capsys.readouterr().out


def refused(capsys, *args):
    with pytest.raises(SystemExit) as stop:
        main(["field", *map(str, args)])
    captured = capsys.readouterr()
    assert stop.value.code == 2 and captured.out == ""
    assert captured.err.startswith("error: ") and captured.err.count("\n") == 1
    return captured.err


@pytest.fixture
def site(tmp_path, capsys):
    good(capsys, "new", tmp_path / "site.json", *SMALL)
    return tmp_path / "site.json"


def recording(path, site_id, nodes=(1,), rssi=-70):
    lines = ["#lorasim-scan,1", f"#site,{site_id}", "node,direction,station,seq,rssi_dbm,snr_db"]
    for node in nodes:
        for d in range(1, 5):
            lines += [f"{node},{d},0,0,,", *(f"{node},{d},{s},1,{rssi},8.5" for s in range(1, 5)), f"{node},{d},0,2,,"]
    path.write_text("\n".join(lines) + "\n", encoding="ascii", newline="\n")
    return path


def site_id(capsys, site):
    return json.loads(good(capsys, "plan", site, "--out", site.with_name("plan.csv"), "--json"))["site"]


def test_new_plan_and_scan(site, tmp_path, capsys):
    report = json.loads(good(capsys, "plan", site, "--out", tmp_path / "plan.csv", "--json"))
    assert (tmp_path / "plan.csv").read_text(encoding="ascii").splitlines()[1] == f"#site,{report['site']}"
    # The default spacing 10 m gives 6 nodes; 6 x 4 x 2 frames x 4.1216 s
    assert report == {"site": report["site"], "nodes": 6, "frames_per_direction": 2,
                      "measuring_time_s": pytest.approx(197.8368), "warnings": []}
    assert "3.3 min" in good(capsys, "plan", site, "--out", tmp_path / "plan.csv")
    scan = recording(tmp_path / "scan.csv", report["site"], nodes=(3, 1))
    out = json.loads(good(capsys, "scan", site, scan, "--csv", tmp_path / "map.csv", "--json"))
    assert out == {"site": report["site"], "nodes_planned": 6, "nodes_measured": 2, "nodes_missing": [2, 4, 5, 6],
                   "nodes_partial": [], "frames_expected": 16, "frames_received": [8] * 4,
                   "frame_loss_percent": [50.0] * 4, "warnings": ["not measured: nodes 2, 4, 5, 6"]}
    with open(tmp_path / "map.csv", encoding="ascii", newline="") as fh:
        assert list(csv.reader(fh))[1:] == [["0.0", "0.0", *["-70.0"] * 4, *["4"] * 4],
                                            ["20.0", "0.0", *["-70.0"] * 4, *["4"] * 4]]
    text = good(capsys, "scan", site, scan)
    assert "2 of 6 measured" in text and "8 of 16 frames received, loss 50.0 %" in text
    assert "warning: not measured: nodes 2, 4, 5, 6" in text


def test_new_keeps_an_existing_file_and_names_the_option(site, tmp_path, capsys):
    before = site.read_bytes()
    assert "already exists" in refused(capsys, "new", site, *SMALL)
    assert site.read_bytes() == before
    for bad, words in ((["--width", "0"], "--width must be"), (["--payload", "9"], "--payload must be at least 10"),
                       (["--frames-per-direction", "1001"], "frames per direction"), (["--name", ""], "the name"),
                       (["--sf", "13"], "--sf"), (["--gap", "1e308"], "--gap"),
                       (["--preset", "realistic"], "--preset"),
                       (["--sub-band", "869.4-869.65", "--bw", "500"], "does not fit")):
        assert words in refused(capsys, "new", tmp_path / "bad.json", *SMALL, *bad)
    assert "--name" in refused(capsys, "new", tmp_path / "bad.json")
    assert "does not exist" in refused(capsys, "new", tmp_path / "none" / "bad.json", *SMALL)
    assert os.listdir(tmp_path) == ["site.json"]


def test_the_help_of_new_gives_the_smallest_payload(capsys):
    with pytest.raises(SystemExit):
        main(["field", "new", "--help"])
    # 10 bytes: site id 4, station 1, cycle counter 4, battery 1
    assert "payload in bytes, 10-255" in " ".join(capsys.readouterr().out.split())


def test_the_help_says_what_an_option_does_not_do(capsys):
    for command, words in (("simulate-walk", "no effect on a walk"), ("simulate-live", "no effect on a walk"),
                           ("scan", "but not those of the receiver"), ("map", "but not those of the receiver")):
        with pytest.raises(SystemExit):
            main(["field", command, "--help"])
        assert words in " ".join(capsys.readouterr().out.split())


def test_the_measuring_time_is_in_minutes_up_to_two_hours(tmp_path, capsys):
    # 15 nodes x 4 directions x 4.1216 s for a frame: 20 of them take 82.4 min, 30 take 2.06 h.
    for frames, words in ((20, "82.4 min"), (30, "2.1 h")):
        text = good(capsys, "new", tmp_path / f"{frames}.json", "--name", "Test", "--width", "20", "--height", "10",
                    "--spacing", "5", "--frames-per-direction", frames)
        assert f"Measuring time:  {words}, without" in text


def test_an_input_is_never_overwritten(site, tmp_path, capsys, monkeypatch):
    scan = recording(tmp_path / "scan.csv", site_id(capsys, site))
    os.link(scan, tmp_path / "link.csv")
    monkeypatch.chdir(tmp_path)
    before = site.read_bytes(), scan.read_bytes()
    for command in (["plan", site, "--out", site], ["plan", site, "--out", "site.json"],
                    ["scan", site, scan, "--csv", site], ["scan", site, scan, "--csv", "scan.csv"],
                    ["scan", site, scan, "--csv", "link.csv"], ["scan", site, scan, "none.csv", "--csv", "none.csv"]):
        assert "one of the files read for it" in refused(capsys, *command)
    assert (site.read_bytes(), scan.read_bytes()) == before and not (tmp_path / "none.csv").exists()


def test_a_refused_scan_writes_nothing(site, tmp_path, capsys):
    right = recording(tmp_path / "right.csv", site_id(capsys, site))
    # Another site that differs only in its name: a complete recording of it, and its plan.
    good(capsys, "new", tmp_path / "other.json", *SMALL, "--name", "Other")
    other_id = json.loads(good(capsys, "plan", tmp_path / "other.json", "--out", tmp_path / "other_plan.csv",
                               "--json"))["site"]
    recording(tmp_path / "other_scan.csv", other_id, nodes=range(1, 7))
    (tmp_path / "unfinished.csv").write_text("\n".join(right.read_text().splitlines()[:5]), encoding="ascii")
    old, new = tmp_path / "map.csv", tmp_path / "new.csv"
    old.write_text("old", encoding="ascii")
    for name in ("other_scan.csv", "other_plan.csv", "missing.csv", "unfinished.csv"):
        for files in ([name],) if name == "unfinished.csv" else ([name], ["right.csv", name]):
            for out in (old, new):
                error = refused(capsys, "scan", site, *(tmp_path / file for file in files), "--csv", out)
                assert name in error
    assert old.read_text(encoding="ascii") == "old" and not new.exists()
    assert "plan.csv" in refused(capsys, "scan", tmp_path / "plan.csv", right)


def test_a_message_about_a_site_file_keeps_its_name(tmp_path, capsys):
    """'tx_dbm' in the name of a file is not the setting."""
    (tmp_path / "tx_dbm.json").write_text("{", encoding="ascii")
    assert "tx_dbm.json" in refused(capsys, "plan", tmp_path / "tx_dbm.json", "--out", tmp_path / "plan.csv")


def test_a_file_name_the_output_cannot_show(site, tmp_path, capsys):
    scan = recording(tmp_path / "\u0142\u4e2d.csv", site_id(capsys, site))
    with open(scan, "a", encoding="ascii") as fh:
        fh.write("x\n")
    result = subprocess.run([sys.executable, "-m", "lorasim", "field", "scan", str(site), str(scan)], cwd=ROOT,
                            env=dict(os.environ, PYTHONIOENCODING="cp1250"), capture_output=True, timeout=60)
    assert result.returncode == 0, result.stderr
    assert "\u0142\\u4e2d.csv, line 28: 1 column instead of 6" in result.stdout.decode("cp1250")


def test_a_plan_with_too_much_power_warns(site, tmp_path, capsys):
    good(capsys, "new", tmp_path / "loud.json", *SMALL, "--tx", "15")
    plan = ("plan", tmp_path / "loud.json", "--out", tmp_path / "plan.csv")
    warnings = json.loads(good(capsys, *plan, "--json"))["warnings"]
    # 15 dBm + 3 dBi - 2.15 dB = 15.85 dBm = 38.5 mW
    assert len(warnings) == 1 and "e.r.p. 38.5 mW" in warnings[0] and "exceeds the 25 mW limit" in warnings[0]
    assert main(["evaluate", "--tx", "15", "--spacing", "50", "--json"]) == 0
    # A plan computes no result, it sets the power of real transmitters.
    assert json.loads(capsys.readouterr().out)["warnings"] == [warnings[0] + "; the result is computed anyway"]
    assert "computed" not in good(capsys, "new", tmp_path / "loud2.json", *SMALL, "--tx", "15")
    assert f"warning: {warnings[0]}" in good(capsys, *plan)
    # The 10 % sub-band allows 500 mW.
    good(capsys, "new", tmp_path / "other.json", *SMALL, "--tx", "15", "--sub-band", "869.4-869.65")
    assert "warning" not in good(capsys, "plan", tmp_path / "other.json", "--out", tmp_path / "plan.csv")


def test_simulate_scan(site, tmp_path, capsys):
    out = tmp_path / "scan.csv"
    report = json.loads(good(capsys, "simulate-scan", site, "--out", out, "--preset", "realistic", "--json"))
    # 6 nodes x 4 directions x (start + end + 2 frames of 4 stations)
    assert report == {"site": site_id(capsys, site), "nodes": 6, "rows": 240}
    assert len(out.read_bytes().split(b"\n")) == 3 + 240 + 1
    assert "240" in good(capsys, "simulate-scan", site, "--out", tmp_path / "again.csv")
    assert json.loads(good(capsys, "scan", site, out, "--json"))["warnings"] == []
    before = site.read_bytes(), out.read_bytes()
    # An existing file could be a real scan of hours.
    for path in (out, site):
        assert f"{path.name}': it already exists" in refused(capsys, "simulate-scan", site, "--out", path)
    for bad, words in ((["--sigma", "-1"], "--sigma must not be negative"), (["--n", "3"], "--model log-distance"),
                       (["--width", "50"], "--width"), (["--seed", "-1"], "--seed must be")):
        assert words in refused(capsys, "simulate-scan", site, "--out", tmp_path / "new.csv", *bad)
    assert (site.read_bytes(), out.read_bytes()) == before and not (tmp_path / "new.csv").exists()


def test_scan_figures(site, tmp_path, capsys):
    scan = recording(tmp_path / "scan.csv", site_id(capsys, site), nodes=(3,))
    folder = tmp_path / "new" / "figures"
    good(capsys, "scan", site, scan, "--figures", folder)
    assert sorted(os.listdir(folder)) == ["coverage.png", "rssi.png"]
    assert all((folder / name).read_bytes().startswith(b"\x89PNG") for name in os.listdir(folder))
    # No input and no other output is replaced, and a refusal writes nothing.
    for name in ("rssi.png", "coverage.png"):
        recording(tmp_path / name, site_id(capsys, site))
        assert "one of the files read for it" in refused(capsys, "scan", site, tmp_path / name, "--figures", tmp_path)
        assert "name the same file" in refused(capsys, "scan", site, scan, "--figures", folder, "--csv", folder / name)
        (tmp_path / name).unlink()  # or the next round is refused because of this recording
    other = tmp_path / "other"
    assert "name the same file" in refused(capsys, "scan", site, scan, "--figures", other, "--csv", other)
    for deep in (other / "figures", other / "a" / ".." / "b" / "figures"):
        assert "a folder that --figures needs" in refused(capsys, "scan", site, scan, "--figures", deep, "--csv", other)
    assert "is not a folder" in refused(capsys, "scan", site, scan, "--figures", scan, "--csv", tmp_path / "map.csv")
    assert "missing.csv" in refused(capsys, "scan", site, tmp_path / "missing.csv", "--figures", other)
    assert not other.exists() and not (tmp_path / "map.csv").exists()
    # A figure that cannot be written is refused before the map is.
    (folder / "coverage.png").unlink()
    (folder / "coverage.png").mkdir()
    before = (folder / "rssi.png").read_bytes()
    assert "coverage.png" in refused(capsys, "scan", site, scan, "--figures", folder, "--csv", tmp_path / "map.csv")
    assert (folder / "rssi.png").read_bytes() == before and not (tmp_path / "map.csv").exists()


def test_map(site, tmp_path, capsys):
    scan, out = recording(tmp_path / "scan.csv", site_id(capsys, site), nodes=(1, 2, 4)), tmp_path / "map.bin"
    report = json.loads(good(capsys, "map", site, scan, "--out", out, "--json"))
    raw = out.read_bytes()
    nx, ny = report["cells"]
    assert report == {"site": site_id(capsys, site), "map": raw[:-5:-1].hex(), "bytes": len(raw), "cells": [nx, ny],
                      "particles": 2000, "usable_stations": [1, 2, 3, 4], "nodes_measured": 3,
                      "refresh": None,
                      "warnings": ["not measured: nodes 3, 5, 6",
                                   *(f"only 3 nodes heard station {s}: the uncertainty is assumed"
                                     for s in range(1, 5))]}
    assert len(raw) == 128 + 16 * nx * ny + 4
    text = good(capsys, "map", site, scan, "--out", out, "--figures", tmp_path / "figures")
    assert f"id {report['map']}" in text and "3 of 6 measured" in text and "Refresh walk:    none" in text
    assert "warning: not measured: nodes 3" in text
    assert out.read_bytes() == raw and sorted(os.listdir(tmp_path / "figures")) == ["map_rssi.png",
                                                                                    "map_uncertainty.png"]
    # A station the scan never received.
    lines = scan.read_text(encoding="ascii").splitlines()
    scan.write_text("\n".join(line for line in lines if line.split(",")[2:3] != ["3"]), encoding="ascii")
    report = json.loads(good(capsys, "map", site, scan, "--out", out, "--json"))
    assert report["usable_stations"] == [1, 2, 4]
    assert report["warnings"][1:3] == ["station 3 was never received",
                                       "the map cannot use station 3: the scan has no frame of it"]
    assert len(report["warnings"]) == 6 and not any("heard station 3" in text for text in report["warnings"])


@pytest.fixture
def refresh(tmp_path, capsys):
    """A site of 40 m x 20 m with its scan and a refresh walk of 3 lines."""
    site, scan, route, walk = (tmp_path / name for name in ("large.json", "large.csv", "lines.csv", "refresh.csv"))
    good(capsys, "new", site, "--name", "Large", "--width", "40", "--height", "20", "--frames-per-direction", "2")
    good(capsys, "simulate-scan", site, "--out", scan, "--preset", "realistic")
    good(capsys, "route", site, "--out", route, "--lines", "7")
    good(capsys, "simulate-walk", site, route, "--out", walk, "--preset", "realistic", "--drift-sigma", "0")
    return site, scan, walk


def test_a_map_corrected_by_a_refresh_walk(refresh, tmp_path, capsys):
    site, scan, walk = refresh
    out = tmp_path / "map.bin"
    before = json.loads(good(capsys, "map", site, scan, "--out", out, "--json"))
    old = out.read_bytes()
    walk.write_text(walk.read_text(encoding="ascii") + "9,frame,1,,,-60,1\n", encoding="ascii", newline="\n")
    report = json.loads(good(capsys, "map", site, scan, "--refresh", walk, "--out", out, "--json"))
    raw = out.read_bytes()
    offset, _, body_loss, _ = struct.unpack_from("<4f", raw, 88)
    assert (old[61], raw[61]) == (0, 1) and report["refresh"].pop("updates") >= 20
    assert report == {**before, "map": raw[:-5:-1].hex(), "refresh": {"offset_db": offset, "body_loss_db": body_loss},
                      "warnings": [f"refresh.csv, line {len(walk.read_bytes().splitlines())}: below the end of the "
                                   "walk; left out"]} and report["map"] != before["map"]
    text = good(capsys, "map", site, scan, "--refresh", walk, "--out", out, "--figures", tmp_path / "figures")
    assert f"found receiver offset {offset:.1f} dB, body loss {body_loss:.1f} dB" in text
    assert "warning: refresh.csv, line" in text
    assert out.read_bytes() == raw and len(os.listdir(tmp_path / "figures")) == 2
    assert json.loads(good(capsys, "simulate-live", site, out, *WALKS, "--json"))["map"] == report["map"]


def test_refresh_walks_that_are_refused(refresh, tmp_path, capsys):
    site, scan, walk = refresh
    out, folder = tmp_path / "map.bin", tmp_path / "figures"
    options = "--out", out, "--figures", folder
    before = {path: path.read_bytes() for path in tmp_path.iterdir()}
    lines = walk.read_text(encoding="ascii").splitlines()
    few = tmp_path / "few.csv"
    few.write_text("\n".join(line for line in lines if ",point," not in line) + "\n", encoding="ascii")
    message = refused(capsys, "map", site, scan, "--refresh", few, *options)
    assert "few.csv" in message and "has 0 updates" in message and "20 are needed" in message
    assert "is not a walk" in refused(capsys, "map", site, scan, "--refresh", scan, *options)
    assert "missing.csv" in refused(capsys, "map", site, scan, "--refresh", tmp_path / "missing.csv", *options)
    assert "one of the files read for it" in refused(capsys, "map", site, scan, "--refresh", walk, "--out", walk)
    assert "--refresh is given 2 times" in refused(capsys, "map", site, scan, "--refresh", few, "--refresh", walk,
                                                  *options)
    picture = tmp_path / "map_rssi.png"
    picture.write_bytes(walk.read_bytes())
    assert "one of the files read for it" in refused(capsys, "map", site, scan, "--refresh", picture, "--out", out,
                                                  "--figures", tmp_path)
    picture.unlink()
    few.unlink()
    assert {path: path.read_bytes() for path in tmp_path.iterdir()} == before


def test_a_scan_and_a_refresh_walk_of_the_same_name(refresh, tmp_path, capsys):
    site, scan, walk = refresh
    (tmp_path / "walks").mkdir()
    same = tmp_path / "walks" / scan.name
    same.write_text(walk.read_text(encoding="ascii") + "9,frame,1,,,-60,1\n", encoding="ascii", newline="\n")
    scan.write_text(scan.read_text(encoding="ascii") + "1,1,0,0,,\n", encoding="ascii", newline="\n")
    warnings = json.loads(good(capsys, "map", site, scan, "--refresh", same, "--out", tmp_path / "map.bin",
                               "--json"))["warnings"]
    assert [text.split(", line")[0] for text in warnings] == [str(scan), str(same)]
    same = same.rename(tmp_path / "walks" / "refresh.csv")
    warnings = json.loads(good(capsys, "map", site, scan, "--refresh", same, "--out", tmp_path / "map.bin",
                               "--json"))["warnings"]
    assert [text.split(", line")[0] for text in warnings] == ["large.csv", "refresh.csv"]


def test_a_map_replaces_only_a_map(site, tmp_path, capsys):
    scan = recording(tmp_path / "scan.csv", site_id(capsys, site))
    out = tmp_path / "map.bin"
    good(capsys, "map", site, scan, "--out", out)
    raw = out.read_bytes()
    out.write_bytes(b"LMAP, damaged")
    good(capsys, "map", site, scan, "--out", out)
    assert out.read_bytes() == raw
    for content in (b"Dear diary", b"", b"LMA"):
        out.write_bytes(content)
        assert "map.bin': a file that is not a map" in refused(capsys, "map", site, scan, "--out", out)
        assert out.read_bytes() == content
    before = site.read_bytes(), scan.read_bytes()
    for path in (site, scan):
        assert "one of the files read for it" in refused(capsys, "map", site, scan, "--out", path)
    assert (site.read_bytes(), scan.read_bytes()) == before


def test_a_refused_map_writes_nothing(site, tmp_path, capsys):
    out, folder = tmp_path / "map.bin", tmp_path / "figures"
    silent = tmp_path / "silent.csv"
    silent.write_text(f"#lorasim-scan,1\n#site,{site_id(capsys, site)}\n1,1,0,0,,\n1,1,0,2,,\n", encoding="ascii")
    options = "--out", out, "--figures", folder
    message = refused(capsys, "map", site, silent, *options)
    assert "silent.csv" in message and "no station was heard" in message
    assert "missing.csv" in refused(capsys, "map", site, tmp_path / "missing.csv", *options)
    scan = recording(tmp_path / "map_rssi.png", site_id(capsys, site))
    before = scan.read_bytes()
    assert "one of the files read for it" in refused(capsys, "map", site, scan, "--out", out, "--figures", tmp_path)
    assert "name the same file" in refused(capsys, "map", site, scan, "--out", folder, "--figures", folder)
    assert "a folder that --figures needs" in refused(capsys, "map", site, scan, "--out", folder, "--figures",
                                                      folder / "deep")
    assert scan.read_bytes() == before and not out.exists() and not folder.exists()


def test_a_map_is_replaced_only_by_a_complete_one(site, tmp_path, capsys, monkeypatch):
    first, second = (recording(tmp_path / f"{rssi}.csv", site_id(capsys, site), rssi=rssi) for rssi in (-70, -60))
    out = tmp_path / "map.bin"
    good(capsys, "map", site, first, "--out", out)
    old, files = out.read_bytes(), sorted(os.listdir(tmp_path))
    out.chmod(0o640)

    def full(_):
        assert not out.exists() or out.read_bytes() == old  # still there while the new one is written
        raise OSError(errno.ENOSPC, "")

    with monkeypatch.context() as patched:
        patched.setattr(os, "fsync", full)
        assert "cannot write the map" in refused(capsys, "map", site, second, "--out", out)
        assert out.read_bytes() == old
        out.rename(tmp_path / "kept.bin")
        assert "no space left" in refused(capsys, "map", site, second, "--out", out)
        assert not out.exists()
    (tmp_path / "kept.bin").rename(out)
    good(capsys, "map", site, second, "--out", out)
    assert out.read_bytes() != old and sorted(os.listdir(tmp_path)) == files
    if os.name == "posix":
        assert out.stat().st_mode & 0o777 == 0o640


@pytest.fixture
def small_map(site, tmp_path, capsys):
    good(capsys, "simulate-scan", site, "--out", tmp_path / "scan.csv", "--preset", "realistic")
    good(capsys, "map", site, tmp_path / "scan.csv", "--out", tmp_path / "map.bin")
    return tmp_path / "map.bin"


WALKS = ["--preset", "realistic", "--track-walks", "2", "--track-minutes", "2"]


def test_simulate_live(site, small_map, tmp_path, capsys):
    out = tmp_path / "live.csv"
    report = json.loads(good(capsys, "simulate-live", site, small_map, *WALKS, "--csv", out, "--json"))
    with open(out, encoding="ascii", newline="") as fh:
        rows = list(csv.reader(fh))
    assert rows[0] == ["walk", "time_s", "true_x_m", "true_y_m", "live_x_m", "live_y_m"]
    # 120 s hold 29 updates of 4.1216 s; the middle of the first is at 2.0608 s, of the 15th at 59.8 s.
    assert [row[0] for row in rows[1:]] == ["1"] * 29 + ["2"] * 29 and float(rows[1][1]) == pytest.approx(2.0608)
    numbers = [[float(v) for v in row[1:]] for row in rows[1:]]
    assert all(0 <= x <= 20 and 0 <= y <= 10 for _, _, _, x, y in numbers)
    errors = [((a - x) ** 2 + (b - y) ** 2) ** 0.5 for t, a, b, x, y in numbers if t >= 60]
    assert report == {"site": site_id(capsys, site), "map": small_map.read_bytes()[:-5:-1].hex(), "walks": 2,
                      "updates": 29, "interval_s": pytest.approx(4.1216),
                      "mean_live_m": pytest.approx(sum(errors) / 28), "p90_live_m": report["p90_live_m"],
                      "warnings": []}
    assert report["mean_live_m"] < report["p90_live_m"] < max(errors)
    text = good(capsys, "simulate-live", site, small_map, *WALKS, "--csv", tmp_path / "again.csv")
    assert f"Mean error:      {report['mean_live_m']:.2f} m" in text and "first 60 s" in text
    assert (tmp_path / "again.csv").read_bytes() == out.read_bytes()
    good(capsys, "simulate-live", site, small_map, *WALKS, "--seed", "2", "--csv", tmp_path / "other.csv")
    assert (tmp_path / "other.csv").read_bytes() != out.read_bytes()


def test_simulate_live_refuses(site, small_map, tmp_path, capsys):
    raw, out = small_map.read_bytes(), tmp_path / "live.csv"

    def bad(content):
        (tmp_path / "bad.bin").write_bytes(content)
        return refused(capsys, "simulate-live", site, tmp_path / "bad.bin", *WALKS, "--csv", out)

    def signed(offset, form, value):
        new = struct.pack(form, value)
        body = raw[:offset] + new + raw[offset + len(new):-4]
        return body + struct.pack("<I", zlib.crc32(body))

    for content, words in ((raw[:-1], "is damaged"), (b"Dear diary", "is not a map"),
                           (signed(4, "<H", 2), "has format version 2"), (signed(12, "<I", 1), "of another site"),
                           # The numbers are allowed, but the square of an offset of 1e30 dB is no 32-bit float.
                           (signed(88, "<f", 1e30), "too large to compute with")):
        message = bad(content)
        assert "bad.bin" in message and words in message
    assert "missing.bin" in refused(capsys, "simulate-live", site, tmp_path / "missing.bin")
    for path in (site, small_map):
        assert "one of the files read for it" in refused(capsys, "simulate-live", site, small_map, "--csv", path)
    for option, words in ((["--track-walks", "0"], "--track-walks must be"), (["--refresh-gap", "5"], "--refresh-gap"),
                          (["--width", "50"], "--width"), (["--n", "3"], "--model log-distance")):
        assert words in refused(capsys, "simulate-live", site, small_map, "--csv", out, *option)
    assert small_map.read_bytes() == raw and not out.exists()


def test_a_map_made_before_the_site_was_corrected(site, small_map, tmp_path, capsys):
    """Another station position or gap keeps the site id, so the map is still read; the user has to hear of it."""
    def corrected(*options):
        path = tmp_path / "corrected.json"
        path.unlink(missing_ok=True)
        good(capsys, "new", path, *SMALL, *options)
        return path

    command = ("simulate-live", corrected("--stations", "0,0", "20,0", "0,10", "19,10"), small_map, *WALKS)
    warnings = json.loads(good(capsys, *command, "--json"))["warnings"]
    assert len(warnings) == 1 and "outdated" in warnings[0] and "site file for: stations;" in warnings[0]
    assert f"warning: {warnings[0]}" in good(capsys, *command)
    slow = corrected("--gap", "2000")
    warnings = json.loads(good(capsys, "simulate-live", slow, small_map, *WALKS, "--json"))["warnings"]
    assert "site file for: period;" in warnings[0]
    fast = corrected("--gap", "2000", "--stations", "0,0", "20,0", "0,10", "19,10")
    raw = small_map.read_bytes()
    body = raw[:16] + struct.pack("<f", 21.0) + raw[20:74] + struct.pack("<H", 2) + raw[76:-4]
    (tmp_path / "other.bin").write_bytes(body + struct.pack("<I", zlib.crc32(body)))
    warnings = json.loads(good(capsys, "simulate-live", fast, tmp_path / "other.bin", *WALKS, "--json"))["warnings"]
    assert "site file for: area, stations, period, frames per update;" in warnings[0]
    # A walk recorded with another timing could never be read again.
    good(capsys, "route", slow, "--out", tmp_path / "route.csv", "--points", "0,0", "20,10")
    message = refused(capsys, "simulate-walk", slow, tmp_path / "route.csv", "--out", tmp_path / "walk.csv", "--map",
                      small_map)
    assert "map.bin" in message and "another timing" in message and not (tmp_path / "walk.csv").exists()


def test_route(site, tmp_path, capsys):
    out = tmp_path / "route.csv"
    report = json.loads(good(capsys, "route", site, "--out", out, "--points", "0,0", "20,0", "20,7.5", "--json"))
    assert report == {"site": site_id(capsys, site), "points": 3, "length_m": 27.5, "walking_time_s": 27.5,
                      "warnings": []}
    assert out.read_text(encoding="ascii") == (f"#lorasim-route,1\n#site,{report['site']}\npoint,x_m,y_m\n"
                                               "1,0.0,0.0\n2,20.0,0.0\n3,20.0,7.5\n")
    text = good(capsys, "route", site, "--out", out, "--lines", "5")  # a route may be replaced
    assert "Checkpoints:     4" in text and "Length:          45.0 m" in text
    assert out.read_text(encoding="ascii").splitlines()[3:] == ["1,0.0,2.5", "2,20.0,2.5", "3,20.0,7.5", "4,0.0,7.5"]
    before = out.read_bytes()
    for options, words in ((["--points", "0,0"], "2 to 999"), (["--points", "0,0", "-5,3"], "outside the area"),
                           (["--points", "0,0", "0,x"], "not a number"), (["--points", "0,0", "5"], "X,Y in m"),
                           (["--lines", "0"], "greater than 0"), (["--lines", "inf"], "finite"),
                           ([], "--points --lines"), (["--points", "0,0", "5,5", "--lines", "5"], "not allowed with")):
        for path in (out, tmp_path / "new.csv"):
            assert words in refused(capsys, "route", site, "--out", path, *options)
    assert out.read_bytes() == before and not (tmp_path / "new.csv").exists()


def test_simulate_walk(site, small_map, tmp_path, capsys):
    route, out = tmp_path / "route.csv", tmp_path / "walk.csv"
    good(capsys, "route", site, "--out", route, "--points", "0,0", "20,0", "20,10", "0,10")
    command = ("simulate-walk", site, route, "--preset", "realistic")
    report = json.loads(good(capsys, *command, "--map", small_map, "--out", out, "--json"))
    lines = out.read_text(encoding="ascii").splitlines()
    assert lines[:6] == ["#lorasim-walk,1", f"#site,{report['site']}", f"#map,{report['map']}", "#period,4122",
                         "#update,1", "time_ms,event,number,x_m,y_m,rssi_dbm,snr_db"]
    assert report == {"site": site_id(capsys, site), "map": small_map.read_bytes()[:-5:-1].hex(),
                      "duration_s": int(lines[-1].split(",")[0]) / 1000, "rows": len(lines) - 6, "warnings": []}
    assert lines[6] == "0,point,1,0.0,0.0,," and lines[-1].endswith(",end,,,,,")
    assert "none, so no live positions" in good(capsys, *command, "--out", tmp_path / "bare.csv")
    good(capsys, *command, "--map", small_map, "--walk", "1", "--out", tmp_path / "again.csv")
    good(capsys, *command, "--map", small_map, "--walk", "2", "--out", tmp_path / "other.csv")
    assert (tmp_path / "again.csv").read_bytes() == out.read_bytes() != (tmp_path / "other.csv").read_bytes()
    before = {path: path.read_bytes() for path in tmp_path.iterdir()}
    for path in (out, route, site, small_map):
        assert "already exists" in refused(capsys, *command, "--map", small_map, "--out", path)
    new = tmp_path / "new.csv"
    for options, words in ((["--walk", "0"], "--walk"), (["--width", "5"], "--width"), (["--tx", "1"], "--tx"),
                           (["--time-sigma", "1"], "--time-sigma"), (["--map", route], "route.csv' is not a map"),
                           (["--drift-sigma", "-1"], "--drift-sigma must")):
        assert words in refused(capsys, *command, "--out", new, *options)
    good(capsys, "route", site, "--out", tmp_path / "short.csv", "--points", "0,0", "2,0")
    assert "the walk is too short" in refused(capsys, "simulate-walk", site, tmp_path / "short.csv", "--out", new)
    (tmp_path / "short.csv").unlink()
    assert "scan.csv' is not a route" in refused(capsys, "simulate-walk", site, tmp_path / "scan.csv", "--out", new)
    far = tmp_path / "far.json"
    good(capsys, "new", far, *SMALL, "--name", "Far")
    assert "route.csv' is of another site" in refused(capsys, "simulate-walk", far, route, "--out", new)
    far.unlink()
    assert {path: path.read_bytes() for path in tmp_path.iterdir()} == before


def test_no_output_replaces_a_file_of_the_receiver(site, small_map, tmp_path, capsys):
    """Each could hold hours of measuring. Only a plan makes way for a plan, and a route for a route."""
    route = tmp_path / "route.csv"
    good(capsys, "route", site, "--out", route, "--points", "0,0", "20,0")
    good(capsys, "plan", site, "--out", tmp_path / "plan.csv")
    good(capsys, "simulate-walk", site, route, "--out", tmp_path / "walk.csv")
    good(capsys, "simulate-scan", site, "--out", tmp_path / "scan2.csv")
    folder = tmp_path / "figures"
    folder.mkdir()
    # Whatever else the reader of the recordings accepts, and a version of the future.
    (folder / "rssi.png").write_bytes(b"\xef\xbb\xbf\r\n\n" + (tmp_path / "walk.csv").read_bytes())
    (folder / "map_rssi.png").write_bytes(b"#lorasim-scan,2\n")
    (tmp_path / "odd.csv").write_bytes(b"#lorasim-")
    before = {path: path.read_bytes() for path in [*tmp_path.iterdir(), *folder.iterdir()] if path.is_file()}
    scan = tmp_path / "scan.csv"
    csv_files = [tmp_path / name for name in ("plan.csv", "route.csv", "walk.csv", "scan2.csv", "odd.csv")]
    # Its checksum and most of its rows are gone, but only a new map may take its place.
    damaged = tmp_path / "damaged.csv"
    damaged.write_bytes(small_map.read_bytes()[:300])
    (folder / "coverage.png").write_bytes(b"LMAP")
    before |= {path: path.read_bytes() for path in (damaged, folder / "coverage.png")}
    recorded = tmp_path / "walk.csv"
    for path in (small_map, damaged):
        words = f"{path.name}': a map of the receiver already exists there"
        assert words in refused(capsys, "scan", site, scan, "--csv", path)
        assert words in refused(capsys, "plan", site, "--out", path)
        assert words in refused(capsys, "route", site, "--points", "0,0", "5,5", "--out", path)
    assert "damaged.csv': a map of" in refused(capsys, "walk", site, small_map, recorded, "--csv", damaged)
    assert "damaged.csv': a map of" in refused(capsys, "simulate-live", site, small_map, *WALKS, "--csv", damaged)
    for path in csv_files:
        words = f"{path.name}': a "
        assert words in refused(capsys, "scan", site, scan, "--csv", path)
        assert words in refused(capsys, "simulate-live", site, small_map, *WALKS, "--csv", path)
        assert words in refused(capsys, "map", site, scan, "--out", path)
        if path.name != "plan.csv":
            assert words in refused(capsys, "plan", site, "--out", path)
        if path.name != "route.csv":
            assert words in refused(capsys, "route", site, "--points", "0,0", "5,5", "--out", path)
    assert "a walk of the receiver" in refused(capsys, "scan", site, scan, "--figures", folder)
    assert "a scan of the receiver" in refused(capsys, "map", site, scan, "--out", small_map, "--figures", folder)
    # A route replaces nothing but a route.
    (tmp_path / "notes.txt").write_text("notes")
    for path in (site, small_map, tmp_path / "notes.txt"):
        refused(capsys, "route", site, "--points", "0,0", "5,5", "--out", path)
    assert (tmp_path / "notes.txt").read_text() == "notes"
    assert {path: path.read_bytes() for path in before} == before
    # Any other file still makes way for a CSV file.
    good(capsys, "scan", site, scan, "--csv", tmp_path / "notes.txt")
    good(capsys, "scan", site, scan, "--csv", tmp_path / "notes.txt")
    good(capsys, "plan", site, "--out", tmp_path / "plan.csv")
    (folder / "rssi.png").unlink()
    assert "coverage.png': a map of the receiver" in refused(capsys, "scan", site, scan, "--figures", folder)
    assert not (folder / "rssi.png").exists() and (folder / "coverage.png").read_bytes() == b"LMAP"


# (update at whose start the button was pressed, checkpoint, x, y). 10 updates on the way to checkpoint 2, 4 without a
# known position, 4 standing at checkpoint 4 and 2 on the way to 5.
PRESSES = [(0, 1, 0, 0), (10, 2, 20, 0), (14, 4, 10, 9), (18, 4, 10, 9), (20, 5, 10, 1)]


def hand_walk(site, small_map, path, presses=PRESSES, live=range(20), map_id=None):
    """A recording of 20 updates of 4.122 s with a frame of every station in each. After the updates in ``live`` the
    receiver showed the position (10, 5)."""
    rows = [f"{round(update * 4122)},point,{n},{x},{y},," for update, n, x, y in presses]
    rows += [f"{k * 4122 + 900 * s},frame,{s},,,-50.0,9.0" for k in range(20) for s in (1, 2, 3, 4)]
    rows += [f"{(k + 1) * 4122},live,4,10.0,5.0,," for k in live]
    path.write_text("\n".join([
        "#lorasim-walk,1", f"#site,{read_site(site).id}", f"#map,{map_id or small_map.read_bytes()[:-5:-1].hex()}",
        "#period,4122", "#update,1", "time_ms,event,number,x_m,y_m,rssi_dbm,snr_db", *rows, "82440,end,,,,,"]) + "\n",
        encoding="ascii", newline="\n")
    return path


def test_walk(site, small_map, tmp_path, capsys):
    walk, out, folder = hand_walk(site, small_map, tmp_path / "walk.csv"), tmp_path / "out.csv", tmp_path / "new" / "f"
    command = ("walk", site, small_map, walk)
    report = json.loads(good(capsys, *command, "--csv", out, "--figures", folder, "--json"))
    map_id = small_map.read_bytes()[:-5:-1].hex()
    corrected = {name: report.pop(name) for name in ("mean_corrected_m", "p90_corrected_m")}
    # The middle of update 15 is the first after 60 s. From there on the live position is 4 m off three times and then
    # 2 m twice, where the person walks from y = 9 m to 1 m: at 7 m and 3 m. The 90th percentile of 2, 2, 4, 4, 4 is 4.
    assert report == {"site": read_site(site).id, "map": map_id, "recorded_with": map_id, "updates": 20,
                      "interval_s": 4.122, "duration_s": 82.44, "points_pressed": [1, 2, 4, 5], "updates_compared": 5,
                      "mean_live_m": pytest.approx(3.2), "p90_live_m": pytest.approx(4),
                      "warnings": ["walk.csv: not pressed: checkpoint 3"]}
    with open(out, encoding="ascii", newline="") as fh:
        rows = list(csv.reader(fh))
    assert rows[0] == ["time_s", "known_x_m", "known_y_m", "live_x_m", "live_y_m", "corrected_x_m", "corrected_y_m"]
    assert len(rows) == 21 and [float(v) for v in rows[1][:5]] == pytest.approx([2.061, 1, 0, 10, 5])
    assert rows[11][1:5] == ["", "", "10.0", "5.0"] and [float(v) for v in rows[19][1:3]] == pytest.approx([10, 7])
    errors = sorted(math.hypot(float(r[5]) - 10, float(r[6]) - y)
                    for r, y in zip(rows[16:], (9, 9, 9, 7, 3), strict=True))
    assert corrected["mean_corrected_m"] == pytest.approx(sum(errors) / 5)
    assert corrected["p90_corrected_m"] == pytest.approx(errors[3] + 0.6 * (errors[4] - errors[3]))
    assert sorted(os.listdir(folder)) == ["errors.png", "walk.png", "walk_time.png"]
    for name in os.listdir(folder):
        assert (folder / name).read_bytes().startswith(b"\x89PNG")
    before = out.read_bytes()
    text = good(capsys, *command, "--csv", out)  # an earlier result may be replaced
    assert out.read_bytes() == before
    for words in ("Recorded with:   this map", "1.4 min, 20 updates", "checkpoints 1, 2, 4, 5", "known in 16 of 20",
                  "Live route:      mean error 3.20 m, 90th percentile 4.00 m, over 5 updates",
                  "Not compared:    15 updates in the first 60 s", "warning: walk.csv: not pressed: checkpoint 3"):
        assert words in text


def test_walk_with_less_to_compare(site, small_map, tmp_path, capsys):
    def text(*presses, live=range(20), **form):
        return good(capsys, "walk", site, small_map, hand_walk(site, small_map, tmp_path / "walk.csv", presses, live,
                                                               **form), "--figures", tmp_path / "figures")

    # The live position is missing in the updates 17 to 19; 18 and 19 are not known either: 3 and 2 are left.
    shown = text((0, 1, 0, 0), (18, 2, 18, 0), live=range(17))
    assert "Live route:      mean error" in shown and "over 2 updates" in shown and "over 3 updates" in shown
    assert "15 updates in the first 60 s, while the person is being found; 2 later, where the known" in shown
    assert "for the live route also 1, where it has no position; the two errors are therefore not of the" in shown
    shown = text(*PRESSES, live=())
    assert "Live route:      no error, because the recording has no live position" in shown
    assert "Corrected route: mean error" in shown
    # The middle of the first update is at half of it.
    between = "missing: no update has its middle between the presses of two checkpoints in a row"
    for presses, why in (((), "no two checkpoints in a row were pressed"),
                         (((0, 1, 0, 0), (10, 3, 20, 0)), "no two checkpoints in a row were pressed"),
                         (((0, 1, 0, 0), (0.25, 2, 1, 0)), between),
                         (((0, 1, 0, 0), (0.25, 2, 1, 0), (9, 4, 9, 0)), between),
                         (PRESSES[:2], "the known position is missing after the first 60 s; the time before does not "
                                       "count, because the person is still being found")):
        shown = text(*presses)
        assert shown.count("no error, because ") == 2 and shown.count(why) == 2 and "Not compared" not in shown
    assert "Pressed:         no checkpoint" in text()
    shown = text(*PRESSES, map_id="0123abcd")
    new_id = small_map.read_bytes()[:-5:-1].hex()
    assert "another map, id 0123abcd" in shown
    assert f"warning: walk.csv was recorded with the map 0123abcd, not with {new_id}" in shown


def test_walk_without_frames_for_minutes(tmp_path, capsys):
    """With updates of 28.877 s one update from the nearest frame is allowed, two (57.8 s) are not."""
    site, map_file, walk = tmp_path / "site.json", tmp_path / "map.bin", tmp_path / "walk.csv"
    good(capsys, "new", site, "--name", "Slow radio", "--sf", "10", "--spacing", "20")
    good(capsys, "simulate-scan", site, "--out", tmp_path / "scan.csv")
    good(capsys, "map", site, tmp_path / "scan.csv", "--out", map_file)
    good(capsys, "route", site, "--out", tmp_path / "route.csv", "--lines", "25")
    good(capsys, "simulate-walk", site, tmp_path / "route.csv", "--map", map_file, "--out", walk)
    rows = [line.split(",") for line in walk.read_text().splitlines()]
    kept = [row for row in rows if row[1:2] != ["frame"] or not 5 <= int(row[0]) // 28877 <= 15]
    assert len(rows) - len(kept) > 30
    walk.write_text("".join(",".join(row) + "\n" for row in kept))
    report = json.loads(good(capsys, "walk", site, map_file, walk, "--csv", tmp_path / "out.csv", "--json"))
    with open(tmp_path / "out.csv", encoding="ascii", newline="") as fh:
        updates = list(csv.DictReader(fh))
    there = [k for k, row in enumerate(updates) if row["corrected_x_m"]]
    assert report["interval_s"] == 28.877 and there == [*range(6), *range(15, len(updates))]
    # The first whole update after 60 s is the third; what is left out does not count in the error either.
    assert report["updates_compared"] == sum(k >= 2 and updates[k]["known_x_m"] != "" for k in there)


def test_walk_refuses_a_map_with_numbers_too_large(site, small_map, tmp_path, capsys):
    """As ``field simulate-live`` does: the square of an offset of 1e30 dB is no 32-bit float."""
    walk, raw = hand_walk(site, small_map, tmp_path / "walk.csv"), small_map.read_bytes()
    body = raw[:88] + struct.pack("<f", 1e30) + raw[92:-4]
    (tmp_path / "bad.bin").write_bytes(body + struct.pack("<I", zlib.crc32(body)))
    message = refused(capsys, "walk", site, tmp_path / "bad.bin", walk, "--csv", tmp_path / "new.csv", "--figures",
                      tmp_path / "figures")
    assert "bad.bin" in message and "too large to compute with" in message
    assert not (tmp_path / "new.csv").exists() and not (tmp_path / "figures").exists()


def test_walk_refuses(site, small_map, tmp_path, capsys):
    walk = hand_walk(site, small_map, tmp_path / "walk.csv")
    good(capsys, "simulate-walk", site, _route(site, tmp_path, capsys), "--out", tmp_path / "other.csv")
    before = {path: path.read_bytes() for path in tmp_path.iterdir()}
    new, command = tmp_path / "new.csv", ("walk", site, small_map, walk)
    for path in (site, small_map, walk):
        assert "one of the files read for it" in refused(capsys, *command, "--csv", path)
    for name in ("other.csv", "scan.csv", "route.csv"):
        assert f"{name}': a " in refused(capsys, *command, "--csv", tmp_path / name)
    assert "needs" in refused(capsys, *command, "--csv", tmp_path / "f", "--figures", tmp_path / "f" / "g")
    assert "scan.csv' is not a walk" in refused(capsys, "walk", site, small_map, tmp_path / "scan.csv", "--csv", new)
    assert "walk.csv' is not a map" in refused(capsys, "walk", site, walk, walk, "--csv", new)
    assert "missing.csv" in refused(capsys, "walk", site, small_map, tmp_path / "missing.csv", "--csv", new)
    # A map that cannot use the only station heard.
    raw = small_map.read_bytes()
    body = raw[:60] + bytes([0b0111]) + raw[61:-4]
    (tmp_path / "three.bin").write_bytes(body + struct.pack("<I", zlib.crc32(body)))
    fourth = [line for line in walk.read_text().splitlines() if ",frame," not in line or ",frame,4," in line]
    (tmp_path / "fourth.csv").write_text("\n".join(fourth) + "\n")
    message = refused(capsys, "walk", site, tmp_path / "three.bin", tmp_path / "fourth.csv", "--csv", new)
    assert "fourth.csv" in message and "no station that the map can use was heard" in message
    assert {path: path.read_bytes() for path in before} == before and not new.exists()


def test_long_durations_are_given_in_hours(tmp_path, capsys):
    site, route, walk = (tmp_path / name for name in ("site.json", "route.csv", "walk.csv"))
    good(capsys, "new", site, "--name", "Field", "--width", "1000", "--height", "1000", "--spacing", "100")
    # 10 lines of 1000 m between two checkpoints: 10,000 s at 1 m/s; walked at 0.6 to 1.4 m/s.
    points = ["0,0", "1000,0"] * 5 + ["0,0"]
    assert "10000.0 m, 2.8 h at 1 m/s" in good(capsys, "route", site, "--out", route, "--points", *points)
    text = good(capsys, "simulate-walk", site, route, "--out", walk)
    assert re.search(r"Duration: +\d\.\d h$", text, re.M), text


def test_a_setting_name_in_the_name_of_a_site_stays(tmp_path, capsys):
    site, message = tmp_path / "site.json", "got 'tx_dbm '"
    assert message in refused(capsys, "new", site, "--name", "tx_dbm ")
    # Python writes a text with an apostrophe in double quotes, one with both in single quotes and a backslash.
    assert """got "it's tx_dbm \"""" in refused(capsys, "new", site, "--name", "it's tx_dbm ")
    assert "tx_dbm \"x\"'" in refused(capsys, "new", site, "--name", "it's tx_dbm \"x\"")
    assert "|--tx| + " in refused(capsys, "new", site, "--name", "tx_dbm", "--tx", "1000")
    good(capsys, "new", site, "--name", "tx_dbm", "--spacing", "1", "--frames-per-direction", "1000")
    assert "of the site 'tx_dbm' would" in refused(capsys, "simulate-scan", site, "--out", tmp_path / "scan.csv")


def _route(site, tmp_path, capsys):
    good(capsys, "route", site, "--out", tmp_path / "route.csv", "--points", "0,0", "20,0")
    return tmp_path / "route.csv"


def test_a_long_walk_says_how_far_it_is(site, small_map, tmp_path, capsys, monkeypatch):
    monkeypatch.setattr(field_commands, "PROGRESS_S", 0.0)
    walk = hand_walk(site, small_map, tmp_path / "walk.csv")
    assert main(["field", "walk", str(site), str(small_map), str(walk), "--json"]) == 0
    captured = capsys.readouterr()
    assert json.loads(captured.out)["updates"] == 20
    said = captured.err.splitlines()
    assert said[0] == "map check: 1 of 20 updates" and said[-1] == "corrected route: 20 of 20 updates"


def test_simulated_live_walks_say_how_far_they_are(site, small_map, capsys, monkeypatch):
    monkeypatch.setattr(field_commands, "PROGRESS_S", 0.0)
    assert main(["field", "simulate-live", str(site), str(small_map), "--track-walks", "3", "--track-minutes", "1",
                 "--json"]) == 0
    captured = capsys.readouterr()
    total = 3 * json.loads(captured.out)["updates"]
    assert captured.err.splitlines() == [*(f"simulated walks: {k} of 3 done" for k in (1, 2)),
                                         *(f"live position: {k} of {total} updates" for k in range(1, total + 1))]
