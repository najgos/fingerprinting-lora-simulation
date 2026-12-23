"""docs/device-files.md: its examples are what the program writes and accepts."""
import re
from pathlib import Path

import pytest

from lorasim.recordings import read_scan
from lorasim.simulation import Settings
from lorasim.sites import Site

DOCUMENT = (Path(__file__).resolve().parent.parent / "docs" / "device-files.md").read_text(encoding="utf-8")
EXAMPLE = Site("example", Settings(width_m=20.0, height_m=10.0, spacing_m=10.0), 2)


def block(name):
    """The lines of the one fenced block of this name."""
    (text,) = re.findall(rf"^```{name}\n(.*?)^```", DOCUMENT, re.M | re.S)
    return text.splitlines()


def scan_of(tmp_path, lines):
    (tmp_path / "scan.csv").write_text("\n".join(lines) + "\n", encoding="ascii", newline="\n")
    return read_scan(EXAMPLE, [tmp_path / "scan.csv"])


def test_the_plan():
    assert block("csv plan") == EXAMPLE.plan_lines()


def test_the_scan_and_the_fingerprint_worked_out_in_the_text(tmp_path):
    scan = scan_of(tmp_path, block("csv scan"))
    assert scan.warnings == ["not measured: nodes 2, 3, 4, 5, 6", "not measured in all 4 directions: node 1"]
    assert scan.frames_received == [4, 4, 3, 4]
    assert scan.map_rssi[0, 2] == pytest.approx(-54.625) and "together -54.625 dBm" in DOCUMENT


def test_the_power_cut(tmp_path):
    scan = scan_of(tmp_path, [*block("csv scan"), *block("csv cut"), "2,1,0,2,,"])
    assert scan.measurements[2, 1].frames[0] == {1: (-49.0, 11.5)} and scan.measurements[2, 1].frames[1] == {}
    assert [w for w in scan.warnings if "line " in w] == [
        "scan.csv, line 25: 5 columns instead of 6; node 2, direction 1 left out"]


def test_the_radio_frame():
    station, cycle, battery_mv = 3, 1000, 3700
    frame = bytes.fromhex(EXAMPLE.id) + bytes([station]) + cycle.to_bytes(4, "big") + bytes([battery_mv // 20])
    assert len(frame) == 10 and f"`{frame.hex(' ').upper()}`" in DOCUMENT
