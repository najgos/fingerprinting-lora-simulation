"""docs/device-files.md: its examples are what the program writes and accepts."""
import math
import re
import struct
import zlib
from pathlib import Path

import numpy as np
import pytest

from lorasim import live_position
from lorasim.device_map import CELLS, PARTICLES, DeviceMap, make_device_map, parse_device_map
from lorasim.live_position import PARTICLE, LivePosition
from lorasim.recordings import read_scan
from lorasim.simulation import Settings
from lorasim.sites import Site
from lorasim.virtual_receiver import save_scan, simulate_scan

DOCUMENT = (Path(__file__).resolve().parent.parent / "docs" / "device-files.md").read_text(encoding="utf-8")
EXAMPLE = Site("example", Settings(width_m=20.0, height_m=10.0, spacing_m=10.0), 2)


def block(name):
    """The lines of the one fenced block of this name."""
    (text,) = re.findall(rf"^```{name}\n(.*?)^```", DOCUMENT, re.M | re.S)
    return text.splitlines()


def table(start):
    """The cells of the one table whose first column is headed ``start``: {first cell of a row: the other cells}."""
    (text,) = re.findall(rf"^\| {re.escape(start)} \|.*\n\|[-|]+\n((?:\|.*\n)+)", DOCUMENT, re.M)
    return {row[0]: row[1:] for row in ([cell.strip() for cell in line.split("|")[1:-1]] for line in text.splitlines())}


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


def test_the_table_of_the_map(tmp_path):
    save_scan(EXAMPLE, simulate_scan(EXAMPLE, Settings()), tmp_path / "scan.csv")
    raw = make_device_map(EXAMPLE, read_scan(EXAMPLE, [tmp_path / "scan.csv"]))
    m, rows, n = parse_device_map(raw), table("Offset"), 0
    _, ny, nx = m.rssi.shape
    expected = {4: 1, 6: 128, 8: 132 + 16 * nx * ny, 12: int(EXAMPLE.id, 16), 16: 20, 20: 10, 56: nx, 58: ny,
                60: 0b1111, 61: 0, 62: 2000, 64: 868_100_000, 68: 125_000, 72: 7, 73: 10, 74: 1, 76: 4122,
                80: m.correlation_m, 84: m.noise_db2, 88: 0, 92: 5, 96: 0, 100: 15, 104: 7.5}
    for offset, value in expected.items():
        form = {"u8": "<B", "u16": "<H", "u32": "<I", "f32": "<f"}[rows[str(offset)][0]]
        assert struct.unpack_from(form, raw, offset) == (value,), offset
    for offset, (kind, _) in rows.items():  # without a gap from the first byte to the last
        assert eval(re.sub(r" nx ny", f" * {nx * ny}", offset)) == n, offset
        size, count = re.fullmatch(r"(char|u8|u16|u32|i16|f32|20 bytes)(?: x (.+))?", kind).groups()
        n += ({"char": 1, "u8": 1, "u16": 2, "i16": 2, "u32": 4, "f32": 4, "20 bytes": 20}[size]
              * {None: 1, "4": 4, "8": 8, "4 nx ny": 4 * nx * ny}[count])
    assert n == len(raw)
    # Station 3 in column 5 and row 2, by the formulas in the text.
    c = 2 * nx + 5
    assert struct.unpack_from("<h", raw, 128 + 2 * (2 * nx * ny + c))[0] == round(100 * m.rssi[2, 2, 5])
    assert (struct.unpack_from("<H", raw, 128 + 8 * nx * ny + 2 * (2 * nx * ny + c))[0]
            == round(100 * m.variance[2, 2, 5]))
    assert f"give 0x{zlib.crc32(b'123456789'):08X}" in DOCUMENT


def test_the_constants_of_the_firmware():
    names = {"V_MIN, V_MAX": ("SPEED_MIN_MPS", "SPEED_MAX_MPS"), "STAND_START": ("START_STANDING_SHARE",),
             "TURN_SD": ("TURN_SD_RAD",), "STAND_SHARE": ("STAND_SHARE",), "STAND": ("STAND_S",),
             "WANDER_POS": ("WANDER_M",), "WANDER_DIR": ("WANDER_RAD",), "WANDER_SPEED": ("WANDER_MPS",),
             "STEP_MAX": ("STEP_S",), "STEPS_MAX": ("MAX_STEPS",), "RESAMPLE": ("RESAMPLE_SHARE",),
             "JITTER_OFFSET": ("JITTER_OFFSET_DB",), "JITTER_BODY": ("JITTER_HALF_LOSS_DB",),
             "JITTER_TURN": ("JITTER_TURN_RAD",)}
    rows = table("Name here | Value")
    assert rows.keys() == names.keys()
    for name, constants in names.items():
        values = [float(v) for v in rows[name][0].split(" (")[0].split(", ")]
        assert values == pytest.approx([getattr(live_position, c) for c in constants], rel=1e-6), name


class NoRandomNumbers:
    """Every uniform number is 0.5 and every normal one is 0."""

    def random(self, n, dtype):
        return np.full(n, 0.5, dtype)

    def standard_normal(self, n, dtype):
        return np.zeros(n, dtype)


def example_map(rssi, variance, particles):
    """The map of the worked example; ``rssi`` and ``variance`` are (stations, cells)."""
    return DeviceMap(
        id="0", size=0, site_id="0", width_m=100.0, height_m=50.0,
        stations=np.array([[0, 0], [100, 0], [0, 50], [100, 50]], dtype=float),
        usable=np.array([True, True, True, False]), refreshed=False, particles=particles, frequency_hz=868_100_000,
        bandwidth_hz=125_000, sf=7, payload_bytes=10, frames=2, period_ms=2000, correlation_m=20.0, noise_db2=6.0,
        offset_db=0.0, offset_sd_db=5.0, body_loss_db=(0.0, 15.0), leg_s=50.0, rssi=rssi.reshape(4, 51, 101),
        variance=variance.reshape(4, 51, 101))


def test_the_worked_example_of_the_live_position():
    """The numbers in the document were worked out from its formulas in 64 bits, without this program."""
    def close(name, values):
        """The row ``name`` of the table looked at has these values."""
        assert np.asarray(values).tolist() == pytest.approx([float(v) for v in rows[name]], abs=1e-3), name

    def particles(*names):
        for name in names:
            field, _, station = name.partition("[")
            field = {"var": "variance", "half": "half_loss", "logw": "log_weight"}.get(field, field)
            yield name, p[field][:, int(station[:-1]) - 1] if station else p[field]

    rssi, variance = np.full((2, 4, 51 * 101), 99.0)  # in the cells that the example does not name
    for cell, values in table("Cell").items():
        rssi[:3, int(cell)], variance[:3, int(cell)] = [float(v) for v in values[:3]], [float(v) for v in values[3:]]
    m = example_map(rssi, variance, 2)
    live, nan = LivePosition(m, NoRandomNumbers()), math.nan
    p = live._particles
    rows = table("Before the update")
    for name, values in particles(*rows):
        values[:] = [float(v) for v in rows[name]]
    start, x0, y0 = p.copy(), p["x"].copy(), p["y"].copy()
    assert (live._steps, live._step_s) == (1, 4)
    assert (live._leg_ends, live._stand_ends) == pytest.approx((0.0769, 0.2097), abs=1e-4)

    live._move()
    rows = table("After step 1")
    for name, values in particles("x", "y", "direction", "speed"):
        close(name, values)
    cell = live._cell()
    live._predict(cell, x0, y0)
    rows = table("After step 2")
    close("c", cell)
    d = np.hypot(p["x"] - x0, p["y"] - y0)
    close("d", d)
    close("a", np.exp(-d / 20))
    for name, values in particles("error[1]", "error[2]", "error[3]", "var[1]", "var[2]", "var[3]"):
        close(name, values)
    for j, heard in enumerate(([-60.5, nan, nan, -70], [nan, -62, nan, -70])):
        before = p.copy()
        live._weigh(cell, np.array(heard, dtype=np.float32))
        rows = table(f"Step 3, station {j + 1}")
        for name, values in particles(f"error[{j + 1}]", f"var[{j + 1}]", "logw"):
            close(name, values)
        gain = 1 - p["variance"][:, j] / before["variance"][:, j]
        close("gain", gain)
        close("total", before["variance"][:, j] + 6)
        close("surprise", (p["error"][:, j] - before["error"][:, j]) / gain)
        close("expected", heard[j] - (p["error"][:, j] - before["error"][:, j]) / gain)
        # What is left of the expected RSSI after the map, the offset and the map error; and the distance.
        close("body", [float(e) - float(table("Cell")[str(c)][j]) - q["offset"] - q["error"][j]
                       for e, c, q in zip(rows["expected"], cell, before, strict=True)])
        close("dist", np.hypot(m.stations[j, 0] - p["x"], m.stations[j, 1] - p["y"]))
    position, total, squares = live._mean()
    rows = table("Step 4")
    for name, values in particles("logw"):
        close(name, values)
    close("w", np.exp(p["log_weight"]))
    result = re.search(r"^sum = (.*), sum2 = (.*), position = \((.*), (.*)\)\. Step 5 does nothing", DOCUMENT, re.M)
    assert (total, squares, *position) == pytest.approx([float(v) for v in result.groups()], abs=1e-3)

    # The same in one call, with the mean RSSI given in the text.
    after = p.copy()
    p[:] = start
    live._started = True
    assert "The mean RSSI is -60.5 and -62.0 dBm" in DOCUMENT
    assert live.update([-60.5, -62.0, nan, -70.0]) == position
    assert p.tobytes() == after.tobytes()


def test_the_worked_example_of_the_resampling():
    rows = table("Step 5")
    live = LivePosition(example_map(*np.zeros((2, 4, 51 * 101)), 5), NoRandomNumbers())
    live._particles["x"] = [1, 2, 3, 4, 5]
    with np.errstate(divide="ignore"):
        live._particles["log_weight"] = np.log([float(w) for w in rows["w"]])
    _, total, squares = live._mean()
    assert (total, squares) == pytest.approx((1.5, 1.11)) and "sum = 1.5, sum² = 2.25 and sum2 = 1.11" in DOCUMENT
    live._resample(total)
    parents = [int(v) for v in rows["afterwards a copy of particle"]]
    assert live._particles["x"].tolist() == parents
    assert [parents.count(i) for i in range(1, 6)] == [int(v) for v in rows["count"]]


def test_the_memory():
    assert (PARTICLE.itemsize * PARTICLES, 2 * PARTICLES, 16 * CELLS) == (128_000, 4000, 80_000)
    assert [row[-1] for row in table("What | Bytes").values()] == ["128 kB", "4 kB", "80 kB", "212 kB"]
