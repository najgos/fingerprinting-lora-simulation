"""Files written by earlier versions, tests/old-data/: they are read with the result that stands beside them."""
import json
import math
from pathlib import Path

import numpy as np
import pytest

from lorasim.__main__ import main
from lorasim.device_map import read_device_map
from lorasim.routes import read_route
from lorasim.sites import read_site
from lorasim.walk_recordings import read_walk

FOLDERS = sorted((Path(__file__).resolve().parent / "old-data").glob("stage-*"))
MAP_FOLDERS = [folder for folder in FOLDERS if (folder / "map.bin").exists()]


def test_there_is_old_data():
    assert "stage-1" in [folder.name for folder in FOLDERS]
    assert "stage-2" in [folder.name for folder in MAP_FOLDERS]


@pytest.mark.parametrize("folder", MAP_FOLDERS, ids=lambda folder: folder.name)
def test_the_old_map_says_what_it_said(folder):
    expected = json.loads((folder / "expected-map.txt").read_text(encoding="utf-8").partition("\n")[2])
    m = read_device_map(folder / "map.bin", read_site(folder / "site.json"))
    report = expected.pop("field map --json")
    assert (m.site_id, m.id, m.size, m.particles) == tuple(report[k] for k in ("site", "map", "bytes", "particles"))
    assert [m.rssi.shape[2], m.rssi.shape[1]] == report["cells"]
    assert (np.flatnonzero(m.usable) + 1).tolist() == report["usable_stations"] and not m.refreshed
    assert list(expected.values()) == [
        [m.width_m, m.height_m], m.stations.ravel().tolist(),
        [m.frequency_hz, m.bandwidth_hz, m.sf, m.payload_bytes, m.frames, m.period_ms],
        [m.correlation_m, m.noise_db2, m.offset_db, m.offset_sd_db, *m.body_loss_db, m.leg_s],
        # The file holds 0.01 dBm and 0.01 dB².
        *(np.rint(grid * 100).sum(axis=(1, 2)).astype(int).tolist() for grid in (m.rssi, m.variance))]


@pytest.mark.parametrize("folder", FOLDERS, ids=lambda folder: folder.name)
def test_the_old_scan_gives_the_old_result(folder, tmp_path, capsys):
    text = (folder / "expected.txt").read_text(encoding="utf-8")
    _, report, rows = (part.strip() for part in text.replace("field scan site.json scan.csv --csv", "\0")
                       .replace("field scan site.json scan.csv --json", "\0").split("\0"))
    site, scan, out = folder / "site.json", folder / "scan.csv", tmp_path / "map.csv"
    assert main(["field", "scan", str(site), str(scan), "--csv", str(out), "--json"]) == 0
    now = json.loads(capsys.readouterr().out)
    assert now == json.loads(report)
    columns, *old = rows.splitlines()
    new_columns, *new = out.read_text(encoding="ascii").splitlines()
    assert new_columns == columns and len(new) == len(old) == now["nodes_measured"]
    for old_row, new_row in zip(old, new, strict=True):
        assert [float(v) for v in new_row.split(",")] == pytest.approx([float(v) for v in old_row.split(",")], abs=1e-9)


def walk_data():
    """The folder of stage 3 and what its expected-walk.txt says, by the command."""
    folder = next(folder for folder in FOLDERS if (folder / "expected-walk.txt").exists())
    return folder, json.loads((folder / "expected-walk.txt").read_text(encoding="utf-8").partition("\n")[2])


def test_the_old_refresh_walk_corrects_the_map_as_before(tmp_path, capsys):
    folder, expected = walk_data()
    site = read_site(folder / "site.json")
    old = read_device_map(folder / "corrected-map.bin", site)
    receiver, rssi, variance = (expected[f"corrected-map.bin: {text}"] for text in (
        "flags, offset mean and deviation, body loss mean and deviation", "sum of the raw RSSI numbers per station",
        "sum of the raw variance numbers per station"))
    assert [old.refreshed, old.offset_db, old.offset_sd_db, *old.body_loss_db] == receiver
    assert [np.rint(grid * 100).sum(axis=(1, 2)).tolist() for grid in (old.rssi, old.variance)] == [rssi, variance]

    out = tmp_path / "map.bin"
    assert main(["field", "map", *(str(folder / name) for name in ("site.json", "scan.csv")), "--refresh",
                 str(folder / "refresh.csv"), "--out", str(out), "--json"]) == 0
    report, before = json.loads(capsys.readouterr().out), expected["field map site.json scan.csv --refresh refresh.csv "
                                                                   "--json"]
    # The last digits may differ on another processor, and with them the id.
    assert report.pop("refresh") == pytest.approx(before.pop("refresh"), abs=1e-3)
    assert {**report, "map": ""} == {**before, "map": ""} and before["map"] == old.id
    new = read_device_map(out, site)
    assert new.id == report["map"] and new.refreshed
    assert [new.noise_db2, new.offset_sd_db, *new.body_loss_db, new.correlation_m] == pytest.approx(
        [old.noise_db2, old.offset_sd_db, *old.body_loss_db, old.correlation_m], abs=1e-2)
    assert np.abs(new.rssi - old.rssi).max() < 0.05 and np.abs(new.variance - old.variance).max() < 0.05


def test_the_old_walk_gives_the_old_routes(tmp_path, capsys):
    folder, expected = walk_data()
    out = tmp_path / "routes.csv"
    assert main(["field", "walk", *(str(folder / name) for name in ("site.json", "corrected-map.bin", "walk.csv")),
                 "--csv", str(out), "--json"]) == 0
    report, before = json.loads(capsys.readouterr().out), expected["field walk site.json corrected-map.bin walk.csv "
                                                                   "--json"]
    # On another processor the particles may go another way: up to 2 m.
    for name in ("mean_corrected_m", "p90_corrected_m"):
        assert report.pop(name) == pytest.approx(before.pop(name), abs=2)
    for name in ("mean_live_m", "p90_live_m"):
        assert report.pop(name) == pytest.approx(before.pop(name))
    assert report == before
    columns, *old = expected["field walk ... --csv"]
    new_columns, *new = (line.split(",") for line in out.read_text(encoding="ascii").splitlines())
    assert new_columns == columns and len(new) == len(old) == report["updates"]
    for old_row, new_row in zip(old, new, strict=True):
        old_row, new_row = ([float(v) if v else math.nan for v in row] for row in (old_row, new_row))
        assert new_row[:5] == pytest.approx(old_row[:5], abs=1e-9, nan_ok=True)
        assert math.dist(new_row[5:], old_row[5:]) <= 2


def test_the_old_routes_are_still_routes():
    folder, _ = walk_data()
    site = read_site(folder / "site.json")
    pressed = read_walk(folder / "walk.csv", site, read_device_map(folder / "corrected-map.bin", site)).presses
    points = read_route(folder / "route.csv", site).points
    assert all((x, y) == tuple(points[number - 1]) for _, number, x, y in pressed)
    walked = read_walk(folder / "refresh.csv", site)
    lines = read_route(folder / "refresh-route.csv", site).points
    assert walked.warnings == [] and walked.points_pressed == list(range(1, len(lines) + 1))
