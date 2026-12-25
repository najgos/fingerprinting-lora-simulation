"""Walks and refresh walks: what the receiver shows and records, by the rules of docs/device-files.md.

The stations are those of test_scan.py, with a period of 4122 ms. A walk started with `at(0)` begins with their cycle 1,
which is cycle 0 of the walk.
"""
import concurrent.futures
import pathlib
import random
import re

import numpy as np
import pytest
from conftest import SCAN, Host, fill
from test_plan import PLAN
from test_position import map_with
from test_scan import START, P, at, frame, frames

from lorasim.simulation import Settings
from lorasim.sites import Site
from lorasim.walk_recordings import read_walk

DOCUMENT_FILE = pathlib.Path(__file__).resolve().parents[2] / "docs/device-files.md"
DOCUMENT = re.search("```csv walk\n(.*?)```", DOCUMENT_FILE.read_text(), re.S)[1]
HEADER_LINES = 6
ROUTE = b"#lorasim-route,1\n#site,32a93ba7\npoint,x_m,y_m\n1,0.0,0.0\n2,20.0,0.0\n3,20.0,10.0\n"
NO_MAP = "--plan", "plan.csv", "--route", "route.csv"
WITH_MAP = "--map", "map.bin", "--seed", 5


def site_map(**changes):
    """A map of the site of the plan. Its numbers are made up."""
    rng = np.random.default_rng(1)
    numbers = {"width": 20.0, "height": 10.0, "nx": 50, "ny": 50, "usable": 15, "frames": 1, "period": 4122,
               "particles": 100, "x2": 20.0, "y3": 10.0, "x4": 20.0, "y4": 10.0} | changes
    return map_with(rng.uniform(-90, -40, (4, 2500)), rng.uniform(5, 15, (4, 2500)), **numbers)


@pytest.fixture
def walk(host):
    """A flash with plan, map and route."""
    fill(host, {"plan.csv": PLAN, "map.bin": site_map(), "route.csv": ROUTE})
    return host


def play(host, events, *options, **more):
    return host.play("walk", *options, events=events, **more)


def texts(host, events, *options, **more):
    """What is shown after `fits`."""
    first, *others = play(host, events, *options, **more)
    assert re.fullmatch(r"fits \d+", first[1]) and first[0] == 0
    return [what for _, what in others]


def rows(host, number=1, kind=""):
    """The rows of a walk with this event, or all."""
    lines = host.files()[f"walk-{number:03d}.csv"].decode().splitlines()[HEADER_LINES:]
    return [line for line in lines if f",{kind}" in line]


def positions(host, tmp_path, updates, seed):
    """[(stations heard, x, y)] by `fwhost position`."""
    path = tmp_path / "position.bin"
    path.write_bytes(host.files()["map.bin"])
    lines = "".join(" ".join("-" if level is None else str(level) for level in one) + "\n" for one in updates)
    shown = Host(host.program, path).ok("position", "--seed", str(seed), data=lines.encode()).decode().splitlines()
    return [(int(heard), pytest.approx(float(x), abs=0.0011), pytest.approx(float(y), abs=0.0011))
            for x, y, heard in (line.split() for line in shown)]


def live_rows(host, number=1):
    """[(stations heard, x, y)]"""
    return [(int(heard), float(x), float(y))
            for _, _, heard, x, y, *_ in (row.split(",") for row in rows(host, number, "live"))]


# --- the recording ---------------------------------------------------------------------------------------------------

def test_the_walk_of_the_document(walk, tmp_path):
    """Without its map: the same rows but for the live positions, and the program reads them."""
    zero, events, wanted = at(1, 0), [*frames([0]), (at(0), "start")], []
    pressed = set()
    for line in DOCUMENT.splitlines()[HEADER_LINES:]:
        time, event, number, _, _, rssi, snr = line.split(",")
        if event == "live":
            continue
        wanted.append(line)
        if event == "frame":
            events.append(frame(1 + int(time) // 4122, int(number), int(-2 * float(rssi)), int(4 * float(snr))))
        else:
            word = "finish" if event == "end" else "same" if number in pressed else "next"
            events.append((zero + int(time) * 1000, word))
            pressed.add(number)
    shown = texts(walk, events, *NO_MAP)
    assert shown == ["waiting", "begin", "checkpoint 1", "pressed 1", "checkpoint 2", "pressed 2", "checkpoint 3",
                     "pressed 2", "checkpoint 3", "pressed 3", "route finished", "saved"]
    data = walk.files()["walk-001.csv"]
    head = DOCUMENT.splitlines()[:HEADER_LINES]
    head[2] = "#map,none"
    assert data.decode().splitlines() == head + wanted
    path = tmp_path / "walk.csv"
    path.write_bytes(data)
    read = read_walk(path, Site("example", Settings(width_m=20.0, height_m=10.0, spacing_m=10.0), 2))
    assert not read.warnings and [p.number for p in read.presses] == [1, 2, 2, 3]


def test_when_things_are_shown(walk):
    shown = play(walk, [*frames(range(5)), (at(0), "start"), (at(2), "next"), (at(4), "finish")], *WITH_MAP,
                 "--route", "route.csv", "--calculate", 1000)
    assert [(t, what.split()[0]) for t, what in shown[1:]] == [
        (at(0), "waiting"), (at(1, 0), "begin"), (at(1, 0), "checkpoint"), (at(2, 0) + 1_000_000, "position"),
        (at(2), "pressed"), (at(2), "checkpoint"), (at(3, 0) + 1_000_000, "position"),
        (at(4, 0) + 1_000_000, "position"), (at(4), "saved")]


def test_what_gets_no_row(walk):
    """Damaged and foreign frames, station 5, a wrong length, a frame twice; the ends of what the chip can report."""
    wrong = [frame(1, 1, word="damaged"), frame(1, 2, site="DEADBEEF"), (at(1), frame(1, 5)[1]),
             (at(1, 0.7), frame(1, 3)[1].replace("B9 ", "B900 ")), frame(2, 4, 255, 127),
             (frame(2, 4)[0] + 9, frame(2, 4, 90, 9)[1]), frame(2, 3, 0, -128), frame(2, 2, 1, -127)]
    texts(walk, [*frames([0]), *wrong, (at(0), "start"), (at(3), "finish")], *NO_MAP)
    assert rows(walk) == ["5667,frame,2,,,-0.5,-31.75", "6698,frame,3,,,0.0,-32.0", "7728,frame,4,,,-127.5,31.75",
                          "10304,end,,,,,"]


def test_the_map_decides_about_updates_and_period(walk):
    """Three cycles in an update, where the plan has another period and would give one."""
    fill(walk, {"map.bin": site_map(frames=3), "plan.csv": PLAN.replace(b"#period,4122", b"#period,5000")})
    texts(walk, [*frames(range(12)), (at(0), "start"), (at(11), "finish")], *WITH_MAP, "--plan", "plan.csv")
    assert walk.files()["walk-001.csv"].decode().splitlines()[3:5] == ["#period,4122", "#update,3"]
    assert [row.split(",")[0] for row in rows(walk, kind="live")] == ["12366", "24732", "37098"]


def test_long_updates_are_written_in_pieces(walk):
    fill(walk, {"map.bin": site_map(frames=50)})
    texts(walk, [*frames(range(80)), (at(0), "start"), (at(78), "finish")], *WITH_MAP)
    assert len(rows(walk, kind="frame")) == 4 * 77 + 2 and len(rows(walk, kind="live")) == 1


# --- the live position -----------------------------------------------------------------------------------------------

def test_every_walk_begins_anew(walk, tmp_path):
    """The mean RSSI of each update goes into the calculation, and walk 2 has other random numbers than walk 1."""
    fill(walk, {"map.bin": site_map(frames=2)})
    levels = [(100, 110, 120, 130), (101, None, 121, 133), (None, 90, 131, None), (90, None, 80, None),
              (None, None, None, None), (None, None, None, None), (70, 71, 72, 73), (None, 74, 75, 77)]
    means = [(-50.25, -55.0, -60.25, -65.75), (-45.0, -45.0, -52.75, None), (None,) * 4, (-35.0, -36.25, -36.75, -37.5)]
    events = [*frames([0, 10]), (at(0), "start"), (at(9), "finish"), (at(10), "start"), (at(19), "finish")]
    for k, cycle in enumerate(levels):
        events += [frame(k + first, s, raw) for first in (1, 11) for s, raw in enumerate(cycle, 1) if raw]
    shown = texts(walk, events, *WITH_MAP)
    assert [w for w in shown if not w.startswith("position")] == ["waiting", "begin", "saved"] * 2
    for number in (1, 2):
        assert live_rows(walk, number) == positions(walk, tmp_path, means, 4 + number)
    assert live_rows(walk, 1) != live_rows(walk, 2)


def test_no_position_before_a_station_of_the_map_is_heard(walk):
    fill(walk, {"map.bin": site_map(usable=2)})
    events = [*frames(range(3), [1, 3]), *frames([3]), *frames([4, 5], [1, 4]), (at(0), "start"), (at(5), "finish")]
    shown = texts(walk, events, *WITH_MAP)
    assert [w.split()[-1] for w in shown if w.startswith("position")] == ["1", "0"]
    assert [row.split(",")[0:3:2] for row in rows(walk, kind="live")] == [["12366", "1"], ["16488", "0"]]


@pytest.mark.parametrize("length", [1, 2])
def test_a_clock_that_is_ahead(walk, tmp_path, length):
    """The clock is 0.1 % too fast. After 130 cycles in which nothing was heard cycle 131 begins 536 ms too early for
    it, before the last frame of cycle 130: this one has its row there, but no position uses it."""
    fill(walk, {"map.bin": site_map(frames=length)})
    late = 129 if length == 1 else 131
    events = [*frames([0, 1]), frame(1 + late, 4, 99), frame(2 + late, 2, 77),
              (at(0), "start"), (at(5 + late), "finish")]
    texts(walk, events, *WITH_MAP, "--ppm", 1000)
    assert f"{late * 4122 + 3606},frame,4,,,-49.5,10.0" in rows(walk)
    heard = [(-60.0,) * 4] + [(None,) * 4] * ((late + 1) // length - 1) + [(None, -38.5, None, None)]
    assert live_rows(walk)[:len(heard)] == positions(walk, tmp_path, heard, 5)


def test_a_frame_behind_its_update_is_safe_at_once(walk):
    late, _ = heard = frame(130, 4)
    texts(walk, [*frames([0, 1]), heard, (at(0), "start"), (late + 1, "off")], *NO_MAP, "--ppm", 1000, code=3)
    assert rows(walk)[-1] == f"{129 * 4122 + 3606},frame,4,,,-60.0,10.0"


@pytest.mark.parametrize("length", [1, 2])
def test_a_clock_that_is_behind(walk, tmp_path, length):
    """0.1 % too slow: the first frame of a cycle arrives while the cycle before is still running for the clock. It ends
    that cycle, and does not count in its update."""
    fill(walk, {"map.bin": site_map(frames=length)})
    early = 140  # 577 ms behind, after the turn of station 1
    events = [*frames([0, 1]), frame(1 + early, 1, 99), (at(0), "start"), (at(4 + early), "finish")]
    shown = play(walk, events, *WITH_MAP, "--ppm", -1000)
    assert f"{early * 4122 + 515},frame,1,,,-49.5,10.0" in rows(walk)
    heard = [(-60.0,) * 4] + [(None,) * 4] * (early // length - 1) + [(-49.5, None, None, None)]
    assert live_rows(walk)[:len(heard)] == positions(walk, tmp_path, heard, 5)
    ended = [t for t, what in shown if what.startswith("position")][early // length - 1]
    assert ended == frame(1 + early, 1)[0]


@pytest.mark.parametrize("width, edge", [(0.00051, 0), (0.011, 0.011)])
def test_a_position_stays_inside_after_rounding(walk, width, edge):
    """All is as strong as received only in the last of 50 columns, the last 1 %. In an area of 0.51 mm 0.505 mm would
    be rounded to 0.001 m. But 0.011 m are inside an area of 11 mm, though the map holds 0.01099999994."""
    rssi = np.full((4, 2500), -120.0)
    rssi[:, 49::50] = -60
    near_edge = {"width": width, "height": 10.0, "nx": 50, "ny": 50, "usable": 15, "frames": 1, "period": 4122,
                 "particles": 2000, "noise": 1.0, "offset": 0.0, "offset_sd": 0.0, "body2": 0.0}
    fill(walk, {"map.bin": map_with(rssi, np.ones((4, 2500)), **near_edge)})
    texts(walk, [*frames(range(2)), (at(0), "start"), (at(2), "finish")], *WITH_MAP)
    [(_, x, _)] = live_rows(walk)
    assert x == edge


def test_a_calculation_that_takes_longer_than_an_update(walk):
    """The updates wait in their order, and no row is lost. The end waits for all of them."""
    events = [*frames(range(20)), (at(0), "start"), (at(19), "finish"), (at(19) + 1000, "start")]
    quick = walk.flash.read_bytes()
    texts(walk, events, *WITH_MAP)
    wanted = sorted(rows(walk))
    walk.flash.write_bytes(quick)
    shown = play(walk, events, *WITH_MAP, "--calculate", 6000)
    assert sorted(rows(walk)) == wanted and rows(walk)[-1] == f"{18 * 4122 + 2061},end,,,,,"
    assert shown[-1] == (at(2, 0) + 18 * 6_000_000, "saved")
    assert (at(19) + 1000, "refused") in shown, "the walk is not over before its end is safe"


def test_a_calculation_that_is_far_too_slow(walk):
    """33 updates wait: the receiver ends the walk, with every position up to there."""
    events = [*frames(range(60)), (at(0), "start")]
    shown = texts(walk, events, *WITH_MAP, "--calculate", 20_000)
    assert shown.count("falling behind") == 1 and shown[-1] == "saved"
    *others, end = rows(walk)
    updates = int(end.split(",")[0]) // 4122
    assert 33 < updates < 60 and end == f"{updates * 4122},end,,,,,"
    assert [row.split(",")[0] for row in others if ",live," in row] == [str(4122 * k) for k in range(1, updates + 1)]
    assert len([row for row in others if ",frame," in row]) == 4 * updates


def test_a_late_position_is_safe_at_once(walk):
    """The first calculation takes longer than the next update, so its row is stored right after it."""
    done = at(2, 0) + 5_000_000
    texts(walk, [*frames(range(3)), (at(0), "start"), (done + 1, "off")], *WITH_MAP, "--calculate", 5000, code=3)
    assert len(live_rows(walk)) == 1


# --- the clock -------------------------------------------------------------------------------------------------------

def test_the_counter_jumps(walk):
    """The example of the document: cycle 10 has lasted 2780 ms when station 2 appears with a new counter."""
    jump = at(11, 0) + 2_780_000
    again = [(jump + k * P, frame(k, 2, counter=0)[1]) for k in (0, 2)]
    texts(walk, [*frames(range(9)), *again, (at(0), "start"), (jump + 3 * P, "finish")], *NO_MAP)
    assert [row for row in rows(walk) if int(row.split(",")[0]) > 40_000] == [
        "46887,frame,2,,,-60.0,10.0", "55131,frame,2,,,-60.0,10.0", "59253,end,,,,,"]


def test_the_counter_jumps_while_waiting(walk):
    """Cycle 0 is the next one of the stations, wherever their cycles lie now."""
    heard = at(0, 0.4)
    begin = heard - P // 8 + P
    shown = play(walk, [*frames([0], [1]), (at(0, 0.3), "start"), (heard, frame(0, 1, counter=9)[1]),
                        (begin + P // 8, frame(1, 1, counter=9)[1]), (begin + P // 2, "finish")], "--plan", "plan.csv")
    assert shown[1:3] == [(at(0, 0.3), "waiting"), (pytest.approx(begin, abs=1), "begin")]
    assert rows(walk)[0] == "515,frame,1,,,-60.0,10.0"


def test_a_clock_set_back_between_presses(walk):
    """The clock is 0.1 % too fast. A press after 31 cycles stands at 128 ms too much. Then a frame sets the clock back:
    nothing stands before that press."""
    turn = frame(32, 1)[0]
    events = [*frames([0, 1]), frame(32, 1), (at(0), "start"), (turn - 1000, "next"), (turn + 1000, "next"),
              (turn + 2000, "undo"), (turn + 3000, "finish")]
    texts(walk, events, *NO_MAP, "--ppm", 1000)
    first, *others, end = [int(row.split(",")[0]) for row in rows(walk) if ",frame," not in row]
    assert first == pytest.approx(31 * 4122 + 514 + 30 * 4.122 + 1, abs=2) and {*others, end} == {first}


def test_the_end_is_never_before_a_frame(walk):
    """Station 1 is out of step with the others, half a cycle late: it sets the clock back."""
    events = [*frames([0, 1]), *frames([2], [2, 3]), (at(2, 0.7), frame(2, 1)[1]), (at(2, 0.71), "finish"),
              (at(0), "start")]
    texts(walk, events, *NO_MAP)
    assert rows(walk)[-2:] == ["4637,frame,1,,,-60.0,10.0", "6698,end,,,,,"]


def test_waiting_for_a_station(walk):
    """No walk begins by the clock of the receiver alone. The first frame tells when the next cycle begins."""
    shown = play(walk, [(at(0), "start"), (at(3), "next"), *frames([20, 21], [3]), (at(22), "finish")], *NO_MAP)
    assert shown[1:] == [(at(0), "waiting"), (at(3), "refused"), (at(21, 0), "begin"), (at(21, 0), "checkpoint 1"),
                         (at(22), "saved")]
    assert rows(walk) == ["2576,frame,3,,,-60.0,10.0", "6183,end,,,,,"]


def test_only_stations_of_another_site(walk):
    strange = frames(range(9), site="DEADBEEF")
    shown = play(walk, [*strange, (at(1), "start"), (at(8), "finish")], *WITH_MAP)
    assert [what for _, what in shown[1:]] == ["waiting", "other site", "too short", "closed"]
    assert shown[2][0] <= at(6)
    shown = texts(walk, [*strange, *frames([3]), (at(1), "start"), (at(8), "finish")], *WITH_MAP)
    assert "other site" not in shown and shown[-1] == "saved"
    shown = texts(walk, [*strange, *[(at(k), w) for k, w in ((1, "start"), (8, "finish"), (9, "start"))],
                         (at(20), "finish")], *WITH_MAP)
    assert shown.count("other site") == 1, "nothing is heard during the second walk"
    shown = texts(walk, [*frames(range(20), site="DEADBEEF"), (at(1), "start"), (at(8), "finish"), (at(9), "start"),
                         (at(19), "finish")], *WITH_MAP)
    assert shown.count("other site") == 2, "once per walk"


# --- presses ---------------------------------------------------------------------------------------------------------

def test_presses(walk):
    words = ["same", "undo", "next", "skip", "same", "undo", "undo", "undo", "skip", "next", "next", "next", "skip",
             "undo", "same"]
    events = [*frames(range(6)), (at(0), "start"), (at(0, 0.6), "next"), (at(5), "finish"), (at(5, 0.6), "next")]
    events += [(at(2) + 20_000 * i, word) for i, word in enumerate(words)]
    assert texts(walk, events, *NO_MAP) == [
        "waiting", "refused", "begin", "checkpoint 1", "refused", "refused",
        "pressed 1", "checkpoint 2", "skipped 2", "checkpoint 3", "pressed 1", "checkpoint 3",
        "undone 1", "checkpoint 2", "undone 1", "checkpoint 1", "refused", "skipped 1", "checkpoint 2",
        "pressed 2", "checkpoint 3", "pressed 3", "route finished", "route finished", "route finished",
        "undone 3", "checkpoint 3", "pressed 2", "checkpoint 3", "saved", "refused"]
    places = {1: "0.0,0.0", 2: "20.0,0.0", 3: "20.0,10.0"}
    wanted = [(2, "point", 1), (4, "point", 1), (5, "undo", 1), (6, "undo", 1), (9, "point", 2), (10, "point", 3),
              (13, "undo", 3), (14, "point", 2)]
    assert [row for row in rows(walk) if ",frame," not in row][:-1] == [
        f"{4122 + 2061 + 20 * i},{event},{number},{places[number] if event == 'point' else ','},,"
        for i, event, number in wanted]


def test_the_next_walk_begins_at_checkpoint_1(walk):
    events = [*frames(range(9)), (at(0), "start"), (at(2), "next"), (at(3), "finish"), (at(4), "start"),
              (at(6), "same"), (at(6, 0.6), "next"), (at(7), "finish")]
    assert texts(walk, events, *NO_MAP)[6:] == ["waiting", "begin", "checkpoint 1", "refused", "pressed 1",
                                                "checkpoint 2", "saved"]


def test_commands_that_make_no_sense(walk):
    events = [*frames(range(5)), (at(0), "finish"), (at(1), "start"), (at(1, 0.6), "start"), (at(2), "start"),
              (at(2, 0.6), "next"), (at(3), "finish"), (at(3, 0.6), "finish")]
    assert texts(walk, events, "--plan", "plan.csv") == ["refused", "waiting", "refused", "begin", "refused", "refused",
                                                         "saved", "refused"]


# --- the end ---------------------------------------------------------------------------------------------------------

def test_walks_that_are_too_short(walk):
    """Before cycle 0 there is only the header. Within the first update there is an end, but the person is told."""
    events = [*frames(range(3)), (at(0), "start"), (at(0, 0.7), "finish"), (at(1), "start"), (at(2, 0.7), "finish")]
    assert texts(walk, events, *NO_MAP) == ["waiting", "too short", "closed", "waiting", "begin", "checkpoint 1",
                                            "too short", "saved"]
    assert rows(walk) == [] and rows(walk, 2)[-1] == "2885,end,,,,,"


def test_24_hours(walk):
    """86,400,000 ms are 20,960 cycles and 2880 ms."""
    over = at(1, 0) + 86_400_000_000
    shown = play(walk, [*frames([0, 1]), (at(0), "start"), (over + 5, "next"), (over + 9, "finish")], *NO_MAP)
    assert shown[-4:] == [(over, "time over"), (over, "saved"), (over + 5, "refused"), (over + 9, "refused")]
    assert rows(walk)[-1] == "86400000,end,,,,,"


def test_24_hours_with_a_clock_that_is_behind(walk):
    """A frame of cycle 20,961, which begins after 24 hours, arrives 2 s earlier for the clock. The walk is over, and no
    update ends later."""
    walk.ok("format", str(1 << 20))
    fill(walk, {"map.bin": site_map(frames=3)})
    heard = [frame(1 + cycle, 1) for cycle in [*range(0, 20_401, 200), 20_461, 20_961]]
    shown = texts(walk, [*frames([0]), *heard, (at(0), "start")], *WITH_MAP, "--ppm", -1000)
    assert [w for w in shown if not w.startswith("position")] == ["waiting", "begin", "time over", "saved"]
    assert rows(walk)[-1] == "86400000,end,,,,," and rows(walk, kind="live")[-1].startswith(f"{20_958 * 4122},")


def test_the_end_of_the_events_ends_the_walk(walk):
    assert texts(walk, [*frames(range(4)), (at(0), "start"), (at(3, 0.95), "next")], *NO_MAP)[-1] == "checkpoint 2"
    assert rows(walk)[-1] == f"{2 * 4122 + 3915},end,,,,,"


def test_an_error_at_the_end_of_the_events_is_shown(walk):
    events = [*frames(range(4)), (at(0), "start"), (at(3, 0.95), "break")]
    assert texts(walk, events, *NO_MAP) == ["waiting", "begin", "checkpoint 1", "failed"]


# --- the flash -------------------------------------------------------------------------------------------------------

def test_wrong_files_begin_no_walk(walk):
    fill(walk, {"cut.csv": ROUTE[:-1], "cut.bin": site_map()[:-1], "far.csv": ROUTE.replace(b"a7", b"a8")})
    before = walk.files()
    for options, reason in ((("--map", "cut.bin"), "the map is damaged: it was cut or is too long"),
                            (("--map", "map.bin", "--route", "cut.csv"), "the route is cut off"),
                            (("--plan", "plan.csv", "--route", "far.csv"), "the route is of another site"),
                            (("--plan", "route.csv"), ""), (("--map", "nothing"), "there is no file"),
                            (("--route", "route.csv"), "a walk needs"), (("--map",), "wrong option of walk"),
                            (("--seed", "x"), "wrong option of walk")):
        said = walk.refused("walk", *options, data=b"1000 start\n")
        assert said.startswith("error: " + reason) and said.count("\n") == 1
    assert walk.refused("walk", *NO_MAP, data=b"1000 skip node\n").startswith("error: wrong event")
    assert walk.files() == before


def test_names(walk):
    fill(walk, {"walk-9.csv": b"old", "WALK-011.CSV": b"old", "scan-040.csv": SCAN})
    events = [*frames(range(9)), (at(0), "start"), (at(3), "finish"), (at(4), "start"), (at(7), "finish")]
    texts(walk, events, *NO_MAP)
    assert {"walk-012.csv", "walk-013.csv"} < set(walk.files())
    fill(walk, {"walk-999999999.csv": b"the last one"})
    assert texts(walk, events[-4:-2], *NO_MAP) == ["failed", "refused"]


def test_rows_are_safe_after_their_update(walk):
    """The power goes 10 ms after the end of update 3, while its position is calculated."""
    texts(walk, [*frames(range(6)), (at(0), "start"), (at(4), "next"), (at(5, 0) + 10_000, "off")], *WITH_MAP,
          "--route", "route.csv", "--calculate", 3000, code=3)
    assert len(rows(walk, kind="frame")) == 16 and len(rows(walk, kind="point")) == 1
    assert len(rows(walk, kind="live")) == 3


def test_rows_are_safe_while_the_end_waits(walk):
    """The person ends the walk while a position is calculated, and that takes longer than the update would."""
    texts(walk, [*frames(range(6)), (at(0), "start"), (at(4, 0.95), "finish"), (at(5, 0), "off")], *WITH_MAP,
          "--calculate", 4500, code=3)
    assert len(rows(walk, kind="frame")) == 16


def test_a_power_cut_at_every_operation(walk):
    """The walk is whole up to there and stays as it is. The next one is a new file."""
    fill(walk, {"walk-001.csv": b"old\n" * 300})
    blank = walk.flash.read_bytes()
    events = [*frames(range(14)), (at(0), "start"), (at(3), "next"), (at(6), "undo"), (at(13), "finish")]
    options = *WITH_MAP, "--route", "route.csv"
    texts(walk, events, *options)
    whole = walk.files()["walk-002.csv"]
    walk.flash.write_bytes(blank)
    lines = "".join(f"{t} {what}\n" for t, what in sorted(events, key=lambda e: e[0])).encode()
    count = walk.operations("walk", *map(str, options), data=lines)

    def cut(operation):
        mine = Host(walk.program, walk.flash.with_name(f"cut-{operation}.bin"))
        mine.flash.write_bytes(blank)
        shown = play(mine, events, *options, before=["--cut", operation], code=3)
        left = mine.files().get("walk-002.csv")
        assert (left is not None or "begin" not in [w for _, w in shown])
        assert left is None or (whole.startswith(left) and left.count(b"\n") >= HEADER_LINES and left.endswith(b"\n"))
        texts(mine, events, *options)
        files = mine.files()
        assert files["walk-001.csv"] == b"old\n" * 300 and files.get("walk-002.csv", whole) == (left or whole)
        assert left is None or files["walk-003.csv"] == whole

    assert count > 20
    with concurrent.futures.ThreadPoolExecutor(4) as pool:
        list(pool.map(cut, range(1, count + 1)))


@pytest.mark.parametrize("calculate", [0, 5000])
def test_a_flash_that_fails_during_a_walk(walk, calculate):
    """The person is told when something should have been stored, and the walk is over."""
    events = [*frames(range(7)), (at(0), "start"), (at(3), "break"), (at(5), "finish"), (at(5, 0.6), "start")]
    shown = play(walk, events, *WITH_MAP, "--calculate", calculate)
    assert not any(t > at(4, 0) and what.startswith("position") for t, what in shown)
    shown = [line for line in shown if not line[1].startswith("position")]
    assert shown[1:] == [(at(0), "waiting"), (at(1, 0), "begin"), (at(4, 0), "failed"), (at(5), "refused"),
                         (at(5, 0.6), "failed")]
    left = rows(walk)
    assert len([row for row in left if ",frame," in row]) >= 8, "the updates before stay"


def test_a_flash_that_fails_at_the_end(walk):
    events = [*frames(range(5)), (at(0), "start"), (at(4), "break"), (at(4, 0.6), "finish")]
    assert texts(walk, events, *NO_MAP) == ["waiting", "begin", "checkpoint 1", "failed"]


def test_a_slow_flash(walk):
    """A program operation of 400 ms: the header is not safe before the next cycle, and the frames and presses made
    meanwhile keep their times."""
    events = [*frames(range(20)), (at(0), "start"), *((at(k), "next") for k in (12, 13)), (at(19), "finish")]
    shown = play(walk, events, *NO_MAP, "--program", 400)
    zero = round((next(t for t, w in shown if w == "begin") - START) / P)
    assert zero > 1
    assert [row for row in rows(walk) if ",point," in row] == [
        f"{(12 - zero) * 4122 + 2061},point,1,0.0,0.0,,", f"{(13 - zero) * 4122 + 2061},point,2,20.0,0.0,,"]
    data = rows(walk, kind="frame")
    assert {int(row.split(",")[0]) % 4122 for row in data} <= {515, 1545, 2576, 3606}


def test_room_is_kept_for_the_positions_that_are_waited_for(host):
    """The flash is full while more than 20 updates wait. All get their rows without a block more than the walk may
    take: one is left beside the reserve, so a small file still fits."""
    fill(host, {"map.bin": site_map()})
    shown = texts(host, [*frames(range(600)), (at(0), "start")], *WITH_MAP, "--calculate", 4400)
    assert len(shown[shown.index("full"):]) > 22 and shown[-1] == "saved"
    host.ok("put", "small", data=b"x" * 4000)


def test_presses_do_not_wait_for_a_calculation(walk):
    """Each takes 1.5 updates here, and an erase 100 ms. A press waits only while the chip stands still."""
    fill(walk, {"walk-001.csv": b"x" * 5000})
    presses = [at(3 + k // 4, 0.1 + k % 4 / 5) for k in range(60)]
    events = [*frames(range(20)), (at(0), "start"), *((t, "same" if k else "next") for k, t in enumerate(presses)),
              (at(19), "finish")]
    shown = play(walk, events, *WITH_MAP, "--route", "route.csv", "--erase", 100, "--program", 2, "--calculate", 6183)
    answers = [t for t, what in shown if what == "pressed 1"]
    assert len(answers) == 60 and all(0 <= t - press <= 900_000 for t, press in zip(answers, presses, strict=True))
    last = [t for t, what in shown if what.startswith("position")][-1]
    assert last > at(19), "the positions come later and later"


def test_100_presses_count_in_what_fits(walk):
    """The longest row of a press here, `86400000,point,3,20.0,10.0,,`, has 29 bytes, that of a frame 33. So 100 presses
    take the room of 2900 / (4 * 33) = 22 cycles or 90.6 s."""
    fits = [int(play(walk, [], *options)[0][1].split()[1]) for options in (("--plan", "plan.csv"), NO_MAP)]
    assert fits[0] - fits[1] == pytest.approx(90.6, abs=4.2)


def full_walk(fwhost, flash, case):
    """`fits` and how long the walk really was until the flash was full, with the longest rows and 100 presses; None
    when it was not started."""
    rng = random.Random(case)
    host = Host(fwhost, flash)
    size = rng.choice([128, 192, 256, 384]) * 1024
    host.ok("format", str(size))
    fill(host, {"plan.csv": PLAN, "route.csv": ROUTE.replace(b"20.0", b"19.875")})
    for i in range(rng.randrange(25)):
        name = f"{rng.choice('arz')}{'n' * rng.choice([1, 5, 40, 150])}{i}.txt"
        host.run("put", name, data=b"x" * rng.choice([0, 50, 200, 400, 512, 600, 3000]))  # as far as they fit
    options = [*NO_MAP]
    if case % 2:
        length = rng.choice([1, 2, 5])
        fill(host, {"map.bin": site_map(frames=length)})
        options += WITH_MAP
    junk = rng.randrange(size)
    while host.run("put", "junk", data=b"x" * junk).returncode != 0:
        junk = junk * 4 // 5
    cycles = (size - junk) // 88 + 10
    if case % 4 == 3:  # so slow that some 20 updates wait at the end
        options += ["--calculate", round(4122 * length * (1 + 30 * length / cycles))]
    events = [*frames(range(cycles), rssi=255, snr=-127), (at(1), "start"), (at(3), "next")]
    events += [(at(4 + i // 4, 0.2 + i % 4 / 5), "same") for i in range(99)]
    before = host.files()
    shown = play(host, events, *options)
    fits = int(shown[0][1].split()[1])
    others = [what for _, what in shown[1:] if re.fullmatch("waiting|begin|full|saved|failed", what)]
    after = host.files()
    assert {name: after.get(name) for name in before} == before
    if others == ["full"]:
        assert fits == 0 and set(after) == set(before)
        return None
    assert others == ["waiting", "begin", "full", "saved"]
    end = int(rows(host)[-1].split(",")[0])
    heard = {(int(t) // 4122, int(s)) for t, _, s, *_ in (row.split(",") for row in rows(host, kind="frame"))}
    assert heard >= {(k, s) for k in range(end // 4122 + 1) for s in (1, 2, 3, 4)
                     if k * 4122 + (2 * s - 1) * 4122 // 8 < end}
    if case % 2:
        assert len(rows(host, kind="live")) == end // (4122 * length)
    return fits, end / 1000, len(after["walk-001.csv"])


def test_a_full_flash(fwhost, tmp_path):
    """The receiver ends the walk itself, with every frame up to there. It was not shorter than announced, whatever else
    the flash holds: the folder takes blocks too. And it was not much longer: the rows are a few percent shorter than
    the longest, and 12 kB may be kept for the folder."""
    # The folder of the last four grows: two of them as soon as they are written, two with the name of the walk.
    cases = [*range(60), 249, 446, 148, 155]
    with concurrent.futures.ThreadPoolExecutor(4) as pool:
        results = list(pool.map(lambda case: full_walk(fwhost, tmp_path / str(case), case), cases))
    played = [result for result in results if result]
    assert [r for r in played if not (0.9 - 12288 / r[2]) * r[1] <= r[0] <= r[1]] == []
    assert len(played) > 30 and None in results
