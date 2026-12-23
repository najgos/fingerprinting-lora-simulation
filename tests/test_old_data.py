"""Files written by earlier versions, tests/old-data/: they are read with the result that stands beside them."""
import json
from pathlib import Path

import numpy as np
import pytest

from lorasim.__main__ import main
from lorasim.device_map import read_device_map
from lorasim.sites import read_site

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
