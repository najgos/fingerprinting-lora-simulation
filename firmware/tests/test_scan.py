"""The scan: what the receiver shows, what it records, and where it goes on after the power was off.

The stations are made up here. Times are in us from the power-up. The plan is the one of docs/device-files.md.
"""
import concurrent.futures
import re

import pytest
from conftest import Host
from test_plan import PLAN, larger_plan

from lorasim.recordings import read_scan
from lorasim.simulation import Settings
from lorasim.sites import Site

P = 4_122_000
HEAD = "#lorasim-scan,1\n#site,32a93ba7\nnode,direction,station,seq,rssi_dbm,snr_db\n"
START = 700_000  # when cycle 0 of the stations begins


def frame(cycle, station, rssi=120, snr=40, start=START, counter=500, word="frame", site="32A93BA7"):
    """What the receiver hears of a station: its frame ends (2s - 1) / 8 of a period after the cycle began."""
    content = f"{site}{station:02X}{counter + cycle:08X}B9"
    return start + cycle * P + (2 * station - 1) * P // 8, f"{word} {content} {rssi} {snr}"


def frames(cycles, stations=(1, 2, 3, 4), **more):
    return [frame(c, s, **more) for c in cycles for s in stations]


def at(cycle, part=0.5):
    """A moment within a cycle of the stations."""
    return START + int((cycle + part) * P)


def play(host, events, *options, plan="plan.csv", before=(), code=0):
    return host.play("scan", plan, *options, events=events, before=before, code=code)


def texts(host, events, *options, **more):
    return [what for _, what in play(host, events, *options, **more)]


def measured(*measurements, frames=2):
    """The rows of complete measurements in which nothing was heard."""
    return "".join(f"{n},{d},0,0,,\n{n},{d},0,{frames},,\n" for n, d in measurements)


def comes_next(host):
    """What the receiver shows after a power-up."""
    return texts(host, [(1000, "finish")])[1]


@pytest.fixture
def scan(host):
    """A flash with the plan."""
    host.ok("put", "plan.csv", data=PLAN)
    return host


@pytest.fixture
def scan_30(host):
    """With 30 frames in a measurement: more rows than are kept in the memory."""
    host.ok("put", "plan.csv", data=PLAN.replace(b"#frames,2", b"#frames,30"))
    return host


# --- the recording ---------------------------------------------------------------------------------------------------

def test_the_recording_of_the_document(scan):
    signals = [[(42, 49), (107, 44), (116, 43), (123, 37)], [(43, 50), (108, 45), None, (124, 36)],
               [(41, 49), (120, 40), (102, 46), (121, 38)], [(41, 48), (119, 41), (103, 45), (122, 37)]]
    heard = [frame(cycle, s, *raw) for cycle, row in zip((1, 2, 4, 5), signals, strict=True)
             for s, raw in enumerate(row, 1) if raw]
    shown = play(scan, [*frames([0, 3, 6]), *heard, (at(0), "start"), (at(3), "start"), (at(6), "finish")])
    assert shown == [(0, "fits 24 of 24"), (0, "next 1 1"),
                     (at(0), "waiting 1 1"), (at(1, 0), "begin 1 1"), (at(3, 0), "done 1 1"), (at(3, 0), "next 1 2"),
                     (at(3), "waiting 1 2"), (at(4, 0), "begin 1 2"), (at(6, 0), "done 1 2"), (at(6, 0), "next 1 3"),
                     (at(6), "closed")]
    assert scan.files()["scan-001.csv"].decode() == HEAD + """\
1,1,0,0,,
1,1,1,1,-21.0,12.25
1,1,2,1,-53.5,11.0
1,1,3,1,-58.0,10.75
1,1,4,1,-61.5,9.25
1,1,1,2,-21.5,12.5
1,1,2,2,-54.0,11.25
1,1,4,2,-62.0,9.0
1,1,0,2,,
1,2,0,0,,
1,2,1,1,-20.5,12.25
1,2,2,1,-60.0,10.0
1,2,3,1,-51.0,11.5
1,2,4,1,-60.5,9.5
1,2,1,2,-20.5,12.0
1,2,2,2,-59.5,10.25
1,2,3,2,-51.5,11.25
1,2,4,2,-61.0,9.25
1,2,0,2,,
"""


def test_what_gets_no_row(scan):
    """Damaged and foreign frames, station 5, a frame twice; the ends of what the chip can report."""
    wrong = [frame(1, 1, word="damaged"), frame(1, 2, site="DEADBEEF"), (at(1), frame(1, 5)[1]),
             frame(2, 4, 255, 127), (at(2, 0.9), frame(2, 4, 90, 9)[1]), frame(2, 3, 0, -128), frame(2, 2, 1, -1)]
    texts(scan, [*frames([0, 3]), *wrong, (at(0), "start"), (at(3), "finish")])
    assert scan.files()["scan-001.csv"].decode() == HEAD + """\
1,1,0,0,,
1,1,2,2,-0.5,-0.25
1,1,3,2,0.0,-32.0
1,1,4,2,-127.5,31.75
1,1,0,2,,
"""


def test_a_long_measurement(scan_30):
    """More rows than are kept in the memory, and the program accepts them."""
    heard = [frame(c, s, 60 + c + s, c - s) for c in range(33) for s in (1, 2, 3, 4)]
    shown = texts(scan_30, [*heard, (at(1), "start"), (at(32), "finish")], "--ppm", -40)
    assert shown[-3:] == ["done 1 1", "next 1 2", "closed"]
    data = scan_30.files()["scan-001.csv"].decode()
    rows = [f"1,1,{s},{seq},{(61 + seq + s) / -2},{(seq + 1 - s) / 4}" for seq in range(1, 31) for s in (1, 2, 3, 4)]
    assert data == HEAD + "\n".join(["1,1,0,0,,", *rows, "1,1,0,30,,", ""])


def test_the_end_of_the_events_leaves_the_scan(scan):
    """Without a word, but the frames received by then get their rows."""
    blank = scan.flash.read_bytes()
    events = [*frames(range(2)), (at(0), "start")]
    left = texts(scan, [*events, (at(2), "finish")])
    file = scan.files()["scan-001.csv"]
    assert left[-1] == "closed" and file.count(b"\n") == 3 + 1 + 4
    scan.flash.write_bytes(blank)
    assert texts(scan, [*events, (at(2), "repeat 99 1")]) == [*left[:-1], "refused"]
    assert scan.files()["scan-001.csv"] == file


def test_the_program_reads_a_whole_scan(scan, tmp_path):
    presses = [(at(4 * i), "start") for i in range(24)]
    assert texts(scan, [*frames(range(98)), *presses, (at(97), "finish")])[-2:] == ["finished", "closed"]
    path = tmp_path / "scan-001.csv"
    path.write_bytes(scan.files()["scan-001.csv"])
    result = read_scan(Site("example", Settings(width_m=20.0, height_m=10.0, spacing_m=10.0), 2), [path])
    assert not result.warnings and result.nodes_missing == result.nodes_partial == []
    assert result.frames_received == [48] * 4


# --- when a measurement begins ---------------------------------------------------------------------------------------

def test_without_stations_it_listens_for_one_cycle_first(scan):
    shown = play(scan, [(1000, "start"), (4 * P, "finish")])
    assert shown[2:] == [(1000, "waiting 1 1"), (P, "begin 1 1"), (3 * P, "done 1 1"), (3 * P, "next 1 2"),
                         (4 * P, "closed")]
    assert scan.files()["scan-001.csv"].decode() == HEAD + "1,1,0,0,,\n1,1,0,2,,\n"


def test_stations_heard_late_begin_it_again(scan):
    """It has begun at P by its own clock; the stations send from 1.5 P on."""
    start = P * 3 // 2
    heard = frames(range(9), start=start)
    shown = play(scan, [(1000, "start"), *heard, (start + 4 * P, "finish")])
    again = heard[0][0]  # with the first frame
    assert shown[3:] == [(P, "begin 1 1"), (again, "again 1 1"), (start + P, "begin 1 1"), (start + 3 * P, "done 1 1"),
                         (start + 3 * P, "next 1 2"), (start + 4 * P, "closed")]
    *rows, end = scan.files()["scan-001.csv"].decode().removeprefix(HEAD).splitlines()
    assert rows[:2] == ["1,1,0,0,,"] * 2 and len(rows) == 10 and end == "1,1,0,2,,"


def test_stations_first_heard_while_it_waits(scan):
    """It would begin at P by its own clock. No new start is needed."""
    start = P // 5
    shown = play(scan, [(1000, "start"), *frames(range(4), start=start), (start + 3 * P + 1000, "finish")])
    assert shown[2:5] == [(1000, "waiting 1 1"), (start + P, "begin 1 1"), (start + 3 * P, "done 1 1")]
    assert scan.files()["scan-001.csv"].count(b"\n") == 3 + 2 + 8


@pytest.mark.parametrize("counter", [0, 497, 505, 2 ** 32 - 2])
def test_stations_switched_off_and_on_begin_it_again(scan, counter):
    """Their counter was 502 in the cycle that is running, and is another one now."""
    start = at(2, 0.3)
    later = [e for c in range(9) for e in frames([0], start=start + c * P, counter=(counter + c) % 2 ** 32)]
    shown = texts(scan, [*frames(range(2)), (at(0), "start"), *later, (start + 4 * P, "finish")])
    assert shown[2:] == ["waiting 1 1", "begin 1 1", "again 1 1", "begin 1 1", "done 1 1", "next 1 2", "closed"]
    data = scan.files()["scan-001.csv"].decode().removeprefix(HEAD)
    first, second = re.fullmatch(r"1,1,0,0,,\n(.+?)1,1,0,0,,\n(.+)1,1,0,2,,\n", data, re.S).groups()
    assert (first.count("\n"), second.count("\n")) == (4, 8), "what was received before the jump has its rows"


@pytest.mark.parametrize("ppm", [-900, 900])
def test_every_frame_corrects_a_clock_that_is_off(scan, ppm):
    """After 40 cycles in which only station 4 is heard. The clock alone would be off by 150 ms then."""
    shown = play(scan, [*frames(range(40), [4]), *frames(range(40, 45)), (at(40), "start"), (at(44), "finish")],
                 "--ppm", ppm)
    times = {what: t for t, what in shown}
    assert abs(times["begin 1 1"] - at(41, 0)) < 5000 and abs(times["done 1 1"] - at(43, 0)) < 5000
    assert scan.files()["scan-001.csv"].count(b"\n") == 3 + 2 + 8


# The cycle and the begin of the running cycle, the cycle of the frame. D of station 2 is 1,545,750.
def test_the_clock_of_the_cycles(host):
    """The table and the example under "The clock of a walk"."""
    def ask(*questions):
        return host.ok("radio", data="\n".join(["clock 4122 0", *questions]).encode()).decode().splitlines()

    # Nothing heard: cycle 0 begins after one period. The next one is the first that begins now or later.
    assert ask("cycle 0", "cycle 4122000", "cycle 4122001", "cycle 50000000") == [
        "0 4122000 0", "0 4122000 0", "0 4122000 1", "11 49464000 12"]
    # A frame heard before that: its cycle has begun already. Then n = c, c + 1, c - 1, a little early or late.
    assert ask("heard 2000000 2 7", "heard 6123000 2 8", "cycle 8697249", "heard 10243000 2 9",
               "cycle 12819251", "heard 14364000 2 9") == [
        "0 454250 0 jumped", "1 4577250 1 follows", "1 4577250 2", "2 8697250 2 follows",
        "3 12819250 4", "3 16940250 2 follows"]
    # Here c is ahead only by the frame: the clock is a little slow, or a little fast with an end behind the border.
    assert ask("heard 2000000 2 7", "heard 4600000 1 8", "heard 8720000 4 8") == [
        "0 454250 0 jumped", "1 4084750 1 follows", "2 9235250 1 follows"]
    # Cycle 10 has lasted 2780 ms when station 2 is heard with a new counter: it is 10.3 cycles, so cycle 11.
    first = 4_122_000 + 515_250  # station 1 in cycle 0, by the clock alone
    now = 4_122_000 + 10 * 4_122_000 + 2_780_000
    assert ask(f"heard {first} 1 100", f"heard {now} 2 3", f"heard {now + 4_122_000} 2 4") == [
        "1 4122000 1 jumped", f"12 {now - 1_545_750} 12 jumped", f"13 {now + 2_576_250} 13 follows"]
    # 500 ms after the border the frame belongs to a cycle that began before it: it stays the running one.
    now = 4_122_000 + 10 * 4_122_000 + 500_000
    assert ask(f"heard {first} 1 100", f"heard {now} 2 3")[1] == f"11 {now - 1_545_750} 11 jumped"


# --- what comes next -------------------------------------------------------------------------------------------------

def test_the_order_and_the_commands(scan):
    events = [*frames(range(40)), (at(1), "skip direction"), (at(2), "start"), (at(3), "start"),
              (at(6), "start"), (at(8), "skip node"),  # node 1 is skipped while direction 3 is measured
              (at(9), "repeat 1 1"), (at(10), "start"), (at(14), "repeat 9 1"), (at(14), "repeat 6 5"),
              (at(15), "repeat 6 4"), (at(16), "start"), (at(18), "repeat 6 4"), (at(19), "finish")]
    assert texts(scan, events) == [
        "fits 24 of 24", "next 1 1", "next 1 2", "waiting 1 2", "begin 1 2", "refused", "done 1 2", "next 1 3",
        "waiting 1 3", "begin 1 3", "next 2 1", "next 1 1", "waiting 1 1", "begin 1 1", "done 1 1", "next 2 1",
        "refused", "refused", "next 6 4", "waiting 6 4", "begin 6 4", "next 6 4", "closed"]
    # after a power-up the measurement broken off comes first, and only once
    events = [*frames(range(40)), (at(0), "start"), (at(4), "finish")]
    assert texts(scan, events) == ["fits 20 of 20", "next 6 4", "waiting 6 4", "begin 6 4", "done 6 4", "next 2 1",
                                   "closed"]


def test_a_measurement_skipped_while_it_runs_does_not_come_back(scan):
    assert texts(scan, [*frames(range(9)), (at(0), "start"), (at(2), "skip direction")])[-1] == "next 1 2"
    assert comes_next(scan) == "next 1 2"


def test_a_finished_scan_shows_what_was_skipped(scan):
    scan.ok("put", "scan-001.csv", data=(HEAD + measured(*[(n, 1) for n in range(1, 7)])).encode())
    nodes = [(at(n), "skip node") for n in range(6)]
    skipped = [f"skipped {n} {d}" for n in range(1, 7) for d in (2, 3, 4)]
    assert texts(scan, [*nodes, (at(7), "start"), (at(8), "skip node"), (at(9), "finish")]) == [
        "fits 18 of 18", *(f"next {n} 2" for n in range(1, 7)), "finished", *skipped, "refused", "refused", "closed"]
    # one is measured after all: the mark is gone, also after a power-up
    events = [(1000, "repeat 4 3"), (2000, "start"), (5 * P, "finish")]
    skipped.remove("skipped 4 3")
    assert texts(scan, events) == ["fits 0 of 0", "finished", *skipped[:10], "skipped 4 3", *skipped[10:], "next 4 3",
                                   "waiting 4 3", "begin 4 3", "done 4 3", "finished", *skipped, "closed"]
    assert texts(scan, []) == ["fits 0 of 0", "finished", *skipped]


@pytest.mark.parametrize(("rows", "shown"), [
    # the three examples of the document, with fewer nodes
    (measured((1, 1), (1, 2), (1, 3), (1, 4), (1, 2)) + "2,1,0,0,,\n", "next 2 1"),
    (measured((1, 1), (1, 2), (1, 3), (1, 4)) + "1,2,0,0,,\n1,2,1,1,-60.5,9.0\n", "next 1 2"),
    ([measured((1, 1), (1, 2), (1, 3), (1, 4)) + "2,1,0,0,,\n", "2,1,0,0,,\n"], "next 2 1"),
    # the interrupted one is in an older file
    ([measured((1, 1), (1, 2)) + "1,1,0,0,,\n", ""], "next 1 1"),
    ([measured((1, 1)) + "3,1,0,0,,\n", measured((1, 2))], "next 1 3"),
    # a start or an end is whole with all its commas, also without the line end
    (measured((1, 1)) + "3,1,0,0,,", "next 3 1"),
    (measured((1, 1)) + "3,1,0,0,", "next 1 2"),
    ("1,1,0,0,,\n1,1,0,2,,", "next 1 2"),
    ("1,1,0,0,,\n1,1,0,2,", "next 1 1"),
    # an end counts only for its own start, whatever the number of frames; a node in another order does no harm
    ("1,1,0,0,,\n1,2,0,2,,\n1,3,0,0,,\n", "next 1 3"),
    ("1,2,0,0,,\n1,1,0,0,,\n1,1,0,1000,,\n", "next 1 2"),
    (measured((6, 4), (2, 1), (1, 1), frames=7), "next 1 2"),
    # rows without a start in their own file, as after a file cut in two
    ([measured((1, 1)) + "1,2,0,0,,\n", "1,2,0,2,,\n"], "next 1 2"),
])
def test_where_the_scan_goes_on(scan, rows, shown):
    for i, text in enumerate([rows] if isinstance(rows, str) else rows, 1):
        scan.ok("put", f"scan-{i:03}.csv", data=(HEAD + text).encode())
    assert comes_next(scan) == shown


def test_only_recordings_of_the_site_count(scan):
    """In the order of their numbers, files with other names before them."""
    foreign = HEAD.replace("32a93ba7", "32a93ba8")
    for name, text in {
        "scan-009.csv": HEAD + "2,1,0,0,,\n", "scan-1000.csv": HEAD + "3,1,0,0,,\n", "Zebra.csv": HEAD + "4,1,0,0,,\n",
        "SCAN-002.CSV": HEAD + measured((1, 1)), "scan-2000.csv": foreign + measured((1, 2)) + "5,1,0,0,,\n",
        "scan-2001.csv": (HEAD + "5,2,0,0,,\n").replace("\n", "\r\n"), "scan-2002.csv": "\ufeff" + HEAD + "5,3,0,0,,\n",
        "scan-2003.csv": HEAD[:25], "scan-2004.csv": "", "walk-001.csv": HEAD.replace("scan", "walk") + "5,4,0,0,,\n",
    }.items():
        scan.ok("put", name, data=text.encode())
    before = scan.files()
    assert comes_next(scan) == "next 3 1"
    texts(scan, [(1000, "start"), (4 * P, "finish")])
    after = scan.files()
    assert after.pop("scan-1000.csv") == before.pop("scan-1000.csv") + b"\n3,1,0,0,,\n3,1,0,2,,\n"
    assert after == before


def test_a_new_recording_gets_the_next_number(scan):
    for name in ("scan-007.csv", "Scan-41.csv", "scan-x99.csv", "scan-1234567890.csv", "walk-099.csv"):
        scan.ok("put", name, data=b"something else")
    assert comes_next(scan) == "next 1 1"
    assert scan.files()["scan-042.csv"].decode() == HEAD


def test_without_a_number_for_a_new_recording(scan):
    """Names count up to 9 digits: with one more, the scan of a third site took the place of that of the second."""
    scan.ok("put", "scan-999999998.csv", data=b"something else")
    assert comes_next(scan) == "next 1 1"
    files = scan.files()
    assert files["scan-999999999.csv"].decode() == HEAD
    scan.ok("put", "plan.csv", data=PLAN.replace(b"32a93ba7", b"0badcafe"))
    assert texts(scan, [(1000, "start"), (2000, "skip node"), (3000, "finish")]) == [
        "fits 0 of 24", "next 1 1", "failed", "failed", "closed"]
    assert scan.files() | {"plan.csv": PLAN} == files


def test_the_recording_goes_on_after_a_cut_row(scan):
    """The example of the document under "Duties after a power cut"."""
    start = (HEAD + measured((1, 1), (1, 2), (1, 3), (1, 4)) + "2,1,0,0,,\n2,1,1,1,-48.5,11.75\n2,1,2,1,-4").encode()
    scan.ok("put", "scan-001.csv", data=start)
    assert comes_next(scan) == "next 2 1"
    assert scan.files()["scan-001.csv"] == start, "nothing was measured, so nothing is written"
    texts(scan, [*frames(range(5), [1], rssi=98, snr=46), (at(1), "start"), (at(4), "finish")])
    assert scan.files()["scan-001.csv"] == start + b"""
2,1,0,0,,
2,1,1,1,-49.0,11.5
2,1,1,2,-49.0,11.5
2,1,0,2,,
"""


# --- marks -----------------------------------------------------------------------------------------------------------

def test_marks_are_hidden_and_do_not_count_in_a_new_scan(scan, disk):
    texts(scan, [(1000, "skip node"), (2000, "finish")])
    assert comes_next(scan) == "next 2 1"
    assert set(scan.files()) == {"plan.csv", "scan-001.csv"} == set(disk.export().files())
    assert "cannot have this name" in scan.refused("get", ".skipped-32a93ba7")
    disk.delete("scan-001.csv")
    disk.take_over()
    assert [comes_next(scan) for _ in range(2)] == ["next 1 1"] * 2


def test_every_site_has_its_own_marks(scan):
    texts(scan, [(1000, "skip node")])
    scan.ok("put", "plan.csv", data=PLAN.replace(b"32a93ba7", b"0badcafe"))
    assert texts(scan, [(1000, "skip direction")]) == ["fits 24 of 24", "next 1 1", "next 1 2"]
    scan.ok("put", "plan.csv", data=PLAN)
    assert comes_next(scan) == "next 2 1"


# --- the flash -------------------------------------------------------------------------------------------------------

def test_what_a_power_cut_leaves_of_a_long_measurement(scan_30):
    """A direction is skipped while rows are written and not yet synchronized. The power fails at every operation."""
    events = [*frames(range(45)), (at(0), "skip direction"), (at(1), "start"), (at(32), "start"),
              (at(32 + 25), "skip direction"), (at(60), "finish")]
    events += frames(range(45, 61))
    blank = scan_30.flash.read_bytes()
    assert texts(scan_30, events)[1:] == ["next 1 1", "next 1 2", "waiting 1 2", "begin 1 2", "done 1 2", "next 1 3",
                                          "waiting 1 3", "begin 1 3", "next 1 4", "closed"]
    whole = scan_30.files()["scan-001.csv"].decode()
    assert whole.count("\n") == 3 + 122 + 1 + 98, "cycle 57 is cut off after two frames"
    scan_30.flash.write_bytes(blank)
    count = int(scan_30.run("scan", "plan.csv", options=["--count"], data="".join(
        f"{t} {what}\n" for t, what in sorted(events, key=lambda e: e[0])).encode()).stderr.split()[1])

    def cut(operation):
        mine = Host(scan_30.program, scan_30.flash.with_name(f"cut-{operation}.bin"))
        mine.flash.write_bytes(blank)
        shown = texts(mine, events, "--erase", 45, "--program", 2, before=["--cut", operation], code=3)
        left = mine.files().get("scan-001.csv", b"").decode()
        assert whole.startswith(left) and (not left or left.endswith("\n"))
        last = next((what for what in reversed(shown) if what.startswith("next")), "next 1 1")
        now = comes_next(mine)
        order = ["next 1 1", "next 1 2", "next 1 3", "next 1 4"]
        assert now in order[order.index(last):order.index(last) + 2], f"cut {operation}: {last}, then {now}"
        assert ("done 1 2" in shown) <= ("1,2,0,30,,\n" in left)
        assert ("begin 1 3" in shown) <= ("1,3,0,0,,\n" in left)

    assert count > 30
    with concurrent.futures.ThreadPoolExecutor(4) as pool:
        list(pool.map(cut, range(1, count + 1)))


@pytest.mark.parametrize(("command", "last"), [
    ("finish", ["failed", "closed"]), ("skip direction", ["failed", "failed"]), ("repeat 2 1", ["failed"]),
    ("start", ["refused", "failed"])])
def test_a_flash_that_fails_during_a_measurement(scan, command, last):
    """What was received by then cannot be stored any more, and the person is told: at once, or when the end of the
    events ends the scan."""
    events = [*frames(range(3)), (at(0), "start"), (at(2, 0.1), "break"), (at(2, 0.9), command)]
    shown = texts(scan, events)
    assert shown[:4] == ["fits 24 of 24", "next 1 1", "waiting 1 1", "begin 1 1"]
    assert shown[4:] == last
    assert scan.files()["scan-001.csv"].decode() == HEAD + "1,1,0,0,,\n", "rows committed before stay"


def test_the_chip_stands_still_during_a_flash_operation(scan):
    """The first operation begins at the power-up and takes 5 s: only the later one of two frames is noticed."""
    def begins(*times):
        events = [(t, frame(0, 1)[1]) for t in times]
        shown = play(scan, [*events, (100 * P, "start"), (104 * P, "finish")], "--program", 5000)
        scan.flash.write_bytes(blank)
        return next(t for t, what in shown if what == "begin 1 1") % P

    blank = scan.flash.read_bytes()
    turn = P // 8
    assert begins(2_000_000) == (2_000_000 - turn) % P
    assert begins(2_000_000, 3_000_000) == begins(3_000_000) == 3_000_000 - turn
    assert begins(4_900_000, 5_100_000) == (5_100_000 - turn) % P, "the first one was fetched in between"


def test_a_start_that_is_stored_late_begins_with_a_later_cycle(scan):
    """A program operation of 3 s: storing the row takes more than one cycle."""
    shown = play(scan, [*frames(range(30)), (at(10), "start"), (at(29), "finish")], "--program", 3000)
    begin = next(t for t, what in shown if what == "begin 1 1")
    assert begin in (at(12, 0), at(13, 0))
    assert scan.files()["scan-001.csv"].count(b"\n") == 3 + 2 + 8


def test_an_operation_under_way_when_the_power_goes_is_not_done(scan):
    blank = scan.flash.read_bytes()
    events = [(5 * P, "start"), (5 * P + 99_000, "off")]
    texts(scan, events, "--program", 100, code=3)
    assert scan.files()["scan-001.csv"].decode() == HEAD
    scan.flash.write_bytes(blank)
    assert texts(scan, [(1000, "off")], "--erase", 100, "--program", 100, code=3) == []
    assert scan.flash.read_bytes() == blank


def test_a_full_flash(host):
    """At least as many measurements as announced fit; then nothing is started, and everything is still there."""
    host.ok("put", "plan.csv", data=PLAN.replace(b"#frames,2", b"#frames,40"))
    host.ok("put", "map.bin", data=b"m" * 68_000)
    start = host.flash.read_bytes()
    events = [*frames(range(1010)), *((at(1 + 42 * i), "start") for i in range(24)), (at(1009), "finish")]
    shown = texts(host, events)
    fits, done = int(shown[0].split()[1]), sum(what.startswith("done") for what in shown)
    assert 2 <= fits <= done < 24 and fits >= 0.6 * done - 3
    assert shown[-(24 - done) - 1:] == ["full"] * (24 - done) + ["closed"]
    data = host.files()["scan-001.csv"].decode()
    assert data.count(",0,40,,\n") == data.count(",0,0,,\n") == done and data.count("\n") == 3 + done * 162
    # no room for a new recording at all: the scan can be opened, but not used
    host.flash.write_bytes(start)
    host.run("append", "more.bin", data=(b"x" * 999 + b"\n") * 60)  # until nothing more fits
    assert texts(host, [(1000, "start"), (2000, "skip node"), (3000, "finish")]) == [
        "fits 0 of 24", "next 1 1", "full", "full", "closed"]
    assert set(host.files()) == {"plan.csv", "map.bin", "more.bin"}


def how_much_fits(fwhost, flash, files, sessions=False, nodes=100, skips=()):
    """`fits` of the first power-up and the measurements really done until the flash is full, with the longest rows.

    `files`: the sizes of the others; None when they do not fit. With `sessions` the receiver is switched off after
    every third measurement. `skips`: the cycles in which a direction is skipped, after the first power-up.
    """
    host = Host(fwhost, flash)
    host.ok("format", "262144")
    host.ok("put", "plan.csv", data=larger_plan(nodes, frames=5))
    for name, size in files.items():
        r = host.run("put", name, data=b"x" * size)
        if r.returncode == 1 and r.stdout.startswith(b"error: not enough space"):
            return None
        assert r.returncode == 0, r
    fits, done = None, 0
    while True:
        count = 3 if sessions else 100
        events = [*frames(range(8 * count + 3), rssi=255, snr=-127), *((at(1 + 8 * i), "start") for i in range(count))]
        if fits is None:
            events += [(at(cycle, 0.2), "skip direction") for cycle in skips]
        shown = texts(host, events)
        if fits is None:
            fits = int(shown[0].split()[1])
        done += sum(what.startswith("done") for what in shown)
        if "full" in shown:
            return fits, done


def test_what_fits_with_a_folder_that_grows(fwhost, tmp_path):
    """The folder takes blocks too. With 3 to 12 small files, as a person has them, it will need more or has them."""
    cases = [({**{f"route-{i}.csv": 400 for i in range(small)}, "map.bin": 1024 * large}, sessions)
             for small in (0, 1, 2, 3, 4, 5, 6, 8, 12) for large in (188, 204, 208, 212) for sessions in (False, True)]

    with concurrent.futures.ThreadPoolExecutor(4) as pool:
        results = list(pool.map(lambda i: how_much_fits(fwhost, tmp_path / str(i), *cases[i]), range(len(cases))))
    played = [(len(files) - 1, files["map.bin"], sessions, *result)
              for (files, sessions), result in zip(cases, results, strict=True) if result]
    assert [case for case in played if not 0.6 * case[-1] - 3 <= case[-2] <= case[-1]] == []
    assert sum(done > 0 for *_, done in played) > 40


@pytest.mark.parametrize("nodes", [980, 2000])  # marks of 509 and 1019 bytes; up to 512 a file lies in the folder
def test_what_fits_when_something_is_skipped(fwhost, tmp_path, nodes):
    """The first mark takes room, and so does the folder when it grows for it: as many fit as was said before."""
    cases = [({**{f"route-{i}.csv": 300 for i in range(small)}, "map.bin": 1024 * large}, skips)
             for small in (0, 2, 4, 6) for large in (156, 168, 180) for skips in ((0, 0, 0), (0, 10, 20))]

    def play_case(number):
        files, skips = cases[number]
        return how_much_fits(fwhost, tmp_path / str(number), files, nodes=nodes, skips=skips)
    with concurrent.futures.ThreadPoolExecutor(4) as pool:
        results = list(pool.map(play_case, range(len(cases))))
    played = [(len(files) - 1, files["map.bin"], skips, *result)
              for (files, skips), result in zip(cases, results, strict=True) if result]
    assert [case for case in played if not 0.6 * case[-1] - 3 <= case[-2] <= case[-1]] == []
    assert sum(done > 0 for *_, done in played) > 10


def test_marks_of_a_large_plan_need_a_block(fwhost, tmp_path):
    """A node is skipped while rows are not yet synchronized: the recording must not count twice then. The flash has 64
    blocks, the recording 26 of them."""
    host = Host(fwhost, tmp_path / "large.bin")
    host.ok("format", str(256 * 1024))
    site = Site("large", Settings(width_m=490.0, height_m=390.0, spacing_m=10.0), 30)
    assert len(site.nodes) == 2000
    host.ok("put", "plan.csv", data=("\n".join(site.plan_lines()) + "\n").encode())
    rows = measured(*[(n, d) for n in range(1, 1140) for d in (1, 2, 3, 4)])
    host.ok("put", "scan-001.csv", data=(HEAD.replace("32a93ba7", site.id) + rows).encode())
    heard = [(t, text.replace("32A93BA7", site.id)) for t, text in frames(range(30))]
    shown = texts(host, [*heard, (at(0), "start"), (at(20), "skip node")])
    assert shown[1:] == ["next 1140 1", "waiting 1140 1", "begin 1140 1", "next 1141 1"]
    assert comes_next(host) == "next 1141 1"


def test_wrong_input(scan):
    for line in ("1000 begin", "x start", "1000 frame 00 256 0", "1000 frame 0 90 0", "1000 repeat 1",
                 "5 start\n4 start"):
        assert scan.refused("scan", "plan.csv", data=line.encode()).startswith("error: wrong event")
    assert scan.refused("scan", "plan.csv", "--erase", "x").startswith("error: wrong option")
    assert scan.refused("scan", "nothing.csv").startswith("error: there is no file")
    scan.ok("put", "plan.csv", data=PLAN[:-1])
    assert scan.refused("scan", "plan.csv") == "error: the plan is cut off, copy it again\n"
    assert set(scan.files()) == {"plan.csv"}
