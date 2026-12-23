"""The terminal commands ``field new``, ``field plan`` and ``field scan``."""
import csv
import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

from lorasim.__main__ import main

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
                      "measuring_time_s": pytest.approx(197.8368)}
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
                       (["--sf", "13"], "--sf"), (["--preset", "realistic"], "--preset"),
                       (["--sub-band", "869.4-869.65", "--bw", "500"], "does not fit")):
        assert words in refused(capsys, "new", tmp_path / "bad.json", *SMALL, *bad)
    assert "--name" in refused(capsys, "new", tmp_path / "bad.json")
    assert "does not exist" in refused(capsys, "new", tmp_path / "none" / "bad.json", *SMALL)
    assert os.listdir(tmp_path) == ["site.json"]


def test_an_input_is_never_overwritten(site, tmp_path, capsys, monkeypatch):
    scan = recording(tmp_path / "scan.csv", site_id(capsys, site))
    os.link(scan, tmp_path / "link.csv")
    monkeypatch.chdir(tmp_path)
    before = site.read_bytes(), scan.read_bytes()
    for command in (["plan", site, "--out", site], ["plan", site, "--out", "site.json"],
                    ["scan", site, scan, "--csv", site], ["scan", site, scan, "--csv", "scan.csv"],
                    ["scan", site, scan, "--csv", "link.csv"], ["scan", site, scan, "none.csv", "--csv", "none.csv"]):
        assert "a file this command reads" in refused(capsys, *command)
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
