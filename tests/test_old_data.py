"""Files written by earlier versions, tests/old-data/: they are read with the result that stands beside them."""
import json
from pathlib import Path

import pytest

from lorasim.__main__ import main

FOLDERS = sorted((Path(__file__).resolve().parent / "old-data").glob("stage-*"))


def test_there_is_old_data():
    assert "stage-1" in [folder.name for folder in FOLDERS]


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
