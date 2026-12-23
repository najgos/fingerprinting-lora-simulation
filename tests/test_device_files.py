"""docs/device-files.md: its examples are what the program writes and accepts."""
import math
import re
import struct
import zlib
from pathlib import Path

import numpy as np
import pytest

from lorasim import live_position, recordings, routes
from lorasim.device_map import CELLS, MIN_REFRESH_UPDATES, PARTICLES, DeviceMap, make_device_map, parse_device_map
from lorasim.live_position import PARTICLE, LivePosition
from lorasim.recordings import read_scan
from lorasim.routes import make_route, read_route, save_route
from lorasim.simulation import Settings
from lorasim.sites import Site
from lorasim.virtual_receiver import save_scan, save_walk, simulate_scan, simulate_walk
from lorasim.walk_recordings import read_walk
from lorasim.walks import update_timing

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


def write(path, lines):
    path.write_text("\n".join(lines) + "\n", encoding="ascii", newline="\n")
    return path


def walk_of(tmp_path, lines, site=EXAMPLE):
    return read_walk(write(tmp_path / "walk.csv", lines), site)


@pytest.fixture(scope="module")
def example_route():
    return make_route(EXAMPLE, [(0, 0), (20, 0), (20, 10)])


def test_the_route(tmp_path, example_route):
    save_route(EXAMPLE, example_route, tmp_path / "route.csv")
    assert (tmp_path / "route.csv").read_bytes().decode("ascii").splitlines() == block("csv route")
    read = read_route(write(tmp_path / "copy.csv", block("csv route")), EXAMPLE)
    assert read.points.tolist() == [[0, 0], [20, 0], [20, 10]]
    assert (routes.MAX_POINTS, routes.MIN_STEP_M) == (999, 1)
    assert "There are 2 to 999." in DOCUMENT and "at least 1 m apart" in DOCUMENT


def test_the_walk_is_what_the_virtual_receiver_writes(tmp_path, example_route):
    """By the commands in the text. Other processors round other digits, so the map id and the positions are compared
    only roughly: the seed gives the same particles everywhere."""
    assert "simulate-walk example.json route.csv --map map.bin --walk 13 --out walk.csv" in DOCUMENT
    save_scan(EXAMPLE, simulate_scan(EXAMPLE, Settings()), tmp_path / "scan.csv")
    device_map = parse_device_map(make_device_map(EXAMPLE, read_scan(EXAMPLE, [tmp_path / "scan.csv"])))
    save_walk(EXAMPLE, simulate_walk(EXAMPLE, example_route, Settings(), 13, device_map), tmp_path / "written.csv")
    written, shown = (tmp_path / "written.csv").read_text(encoding="ascii").splitlines(), block("csv walk")
    assert [line for line in written[:6] if line[:5] != "#map,"] == [line for line in shown[:6] if line[:5] != "#map,"]
    assert re.fullmatch("#map,[0-9a-f]{8}", shown[2]) and len(written) == len(shown)
    for ours, theirs in zip(written[6:], shown[6:], strict=True):
        ours, theirs = ours.split(","), theirs.split(",")
        assert ours[:3] == theirs[:3]
        assert [bool(cell) for cell in ours] == [bool(cell) for cell in theirs]
        # One step of the RSSI; a rounding can change which particles are copied, and then the mean of all a little.
        near = 2.0 if ours[1] == "live" else 0.5
        assert [float(c) for c in ours[3:] if c] == pytest.approx([float(c) for c in theirs[3:] if c], abs=near)


def test_the_walk_fits_together(tmp_path):
    walk = walk_of(tmp_path, block("csv walk"))
    assert walk.warnings == [] and walk.points_pressed == [1, 2, 3]
    assert walk.duration_s == 36.816 and walk.rssi.shape == (8, 4)  # 36816 / 4122 = 8.93 cycles
    assert np.isfinite(walk.rssi).all() and np.isfinite(walk.live).all() and np.isfinite(walk.known).all()
    rows = [row.split(",") for row in block("csv walk")[6:]]
    assert {row[1] for row in rows} == {"frame", "point", "live", "end"}
    assert [int(row[0]) for row in rows] == sorted(int(row[0]) for row in rows)
    # Every cycle has the stations in their turns, at the places given in the text.
    assert "515, 1545, 2576 and 3606 ms after the cycle began" in DOCUMENT
    assert [(int(row[0]), row[2]) for row in rows if row[1] == "frame"] == [
        (4122 * cycle + place, station) for cycle in range(9)
        for place, station in ((515, "1"), (1545, "2"), (2576, "3"), (3606, "4"))]
    assert [(row[0], row[2]) for row in rows if row[1] == "live"] == [(str(4122 * k), "4") for k in range(1, 9)]


def test_the_known_position_worked_out_in_the_text(tmp_path):
    """Middle of update 7: 1462 of the 7363 ms between the presses at 29,453 and 36,816 ms, on 10 m along y."""
    walk = walk_of(tmp_path, block("csv walk"))
    assert "= 1462 / 7363 = 0.1986, so the known position is x = 20 m, y = 0.1986 · 10 m = 1.986 m" in DOCUMENT
    assert [press[:2] for press in walk.presses[-2:]] == [(29453, 2), (36816, 3)]
    assert walk.time_s[7] == pytest.approx(30.915) and "7.5 · 4122 = 30,915 ms" in DOCUMENT
    assert walk.known[7].tolist() == pytest.approx([20, 1.986], abs=5e-4)
    assert walk.known[5].tolist() == [20, 0]  # 22.671 s, in the pause at checkpoint 2
    assert math.dist(walk.live[7], walk.known[7]) == pytest.approx(3.61, abs=0.005) and "it is 3.61 m away" in DOCUMENT


def test_the_undo(tmp_path):
    lines = block("csv walk")
    walk = walk_of(tmp_path, [*lines[:6], *block("csv undo"), *(row for row in lines[6:] if ",point," not in row)])
    assert walk.warnings == [] and [press[:2] for press in walk.presses] == [(0, 1), (20096, 2)]


def test_every_faulty_row_of_the_table_is_left_out(tmp_path):
    lines, words = block("csv walk"), []
    for row in table("Row added to the example"):
        walk = walk_of(tmp_path, [*lines[:-1], row.strip("`"), lines[-1]])
        (warning,) = walk.warnings
        assert warning.startswith(f"walk.csv, line {len(lines)}: ") and warning.endswith("; left out"), row
        words.append(warning.split(": ", 1)[1].removesuffix("; left out"))
    for word, reason in zip(("6 columns", "time_ms must be", "unknown event",
                             "station must be a whole number from 1 to 4",
                             "checkpoint must be a whole number from 1 to 999",
                             "RSSI must be a number from -200 to 20", "frame with a position", "y_m must be",
                             "a second frame of station 1 in the cycle",
                             "at another time than the end of an update", "a second live position of the update",
                             "checkpoint 1 pressed after checkpoint 2", "checkpoint 2 at another place",
                             "undo of checkpoint 3", "later than the end of the walk"), words, strict=True):
        assert word in reason
    # What the text below the table adds.
    below = walk_of(tmp_path, [*lines, "36816,frame,1,,,-60.0,9.5"])
    assert below.warnings == [f"walk.csv, line {len(lines) + 1}: below the end of the walk; left out"]
    assert len(walk_of(tmp_path, [*lines[:2], "#map,none", *lines[3:]]).warnings) == 8


def test_the_ranges_of_a_walk():
    assert f"0 to {routes.MAX_WALK_MS:,} (24 hours)" in DOCUMENT and routes.MAX_WALK_MS == 24 * 3600 * 1000
    rows = table("Event")
    assert recordings.RSSI_RANGE_DBM == (-200, 20) and recordings.SNR_RANGE_DB == (-50, 50)
    assert rows["`frame`"][:3] == ["station, 1 to 4", "empty", "RSSI, -200 to 20, and SNR, -50 to 50"]
    assert rows["`point`"][0] == f"checkpoint, 1 to {routes.MAX_POINTS}"
    assert f"at least {MIN_REFRESH_UPDATES} such updates" in DOCUMENT


# Gap after a frame of 41.216 ms, with 4 frames in a cycle.
@pytest.mark.parametrize(("period", "gap_ms"), [(1000, 208.784), (800, 158.784), (445, 69.859)])
def test_the_frames_per_update_without_a_map(tmp_path, period, gap_ms):
    rows = table("Period, ms")
    assert list(rows) == ["4122", "1000", "800", "445"] and rows["4122"][1] == "1" == block("csv walk")[4][-1]
    site = Site("example", Settings(width_m=20.0, height_m=10.0, spacing_m=10.0, gap_ms=gap_ms,
                                    sub_band="869.4-869.65"), 2)
    assert site.period_ms == period
    frames = int(rows[str(period)][1])
    lines = ["#lorasim-walk,1", f"#site,{site.id}", "#map,none", f"#period,{period}", f"#update,{frames}",
             block("csv walk")[5], "515,frame,1,,,-60.0,9.5", "9000,end,,,,,"]
    assert walk_of(tmp_path, lines, site).frames == frames
    # The one case of the table in which a map holds another number: the text says that one more or less is possible.
    assert update_timing(site.settings)[1] == {1000: 2, 800: 2, 445: 5}[period]


def test_a_jump_of_the_counter_worked_out_in_the_text():
    period, cycle, lasted, turn = 4122, 10, 2780, 1545
    began = cycle * period + lasted - turn
    assert began == 42455 and "= 42,455, which is 10.3 cycles. It becomes cycle 11" in DOCUMENT
    assert (began // period + 1) * period + turn == 46887 and "11 · 4122 + 1545 = 46,887" in DOCUMENT
