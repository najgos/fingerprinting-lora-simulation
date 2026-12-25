"""The files of a site: the plan as the desktop program writes it, station.txt, and the frames of the radio."""
import itertools
import re

import pytest

from lorasim.radio import time_on_air_ms
from lorasim.simulation import Settings
from lorasim.sites import Site

# The plan of docs/device-files.md.
PLAN = b"""\
#lorasim-plan,1
#site,32a93ba7
#name,example
#area,20.0,10.0
#station,1,0.0,0.0
#station,2,20.0,0.0
#station,3,0.0,10.0
#station,4,20.0,10.0
#radio,868100000,7,125000,13.0,10
#period,4122
#frames,2
node,x_m,y_m
1,0.0,0.0
2,10.0,0.0
3,20.0,0.0
4,20.0,10.0
5,10.0,10.0
6,0.0,10.0
"""
SHOWN = """\
site 32a93ba7
name example
nodes 6
frames 2
period 4122
radio 868100000 7 125000 13 10 off
"""


def written(site):
    return ("\n".join(site.plan_lines()) + "\n").encode()


def with_line(number, text):
    """The plan with another line `number`, counted from 1; without it when `text` is None."""
    lines = PLAN.splitlines(keepends=True)
    lines[number - 1:number] = [] if text is None else [text.encode() + b"\n"]
    return b"".join(lines)


def larger_plan(nodes, frames=2):
    head = PLAN[:PLAN.index(b"node,")].replace(b"#area,20.0", b"#area,40000.0")
    return (head.replace(b"#frames,2", b"#frames,%d" % frames) + b"node,x_m,y_m\n" +
            b"".join(b"%d,%d.0,0.0\n" % (i, i) for i in range(1, nodes + 1)))


def refused(host, content):
    host.ok("put", "plan.csv", data=content)
    (reason,) = re.fullmatch(r"error: (.+)\n", host.refused("plan", "plan.csv")).groups()
    return reason


# --- plan.csv --------------------------------------------------------------------------------------------------------

def test_the_plan_of_the_document(host):
    host.ok("put", "plan.csv", data=PLAN)
    assert host.ok("plan", "plan.csv").decode() == SHOWN
    assert host.ok("plan", "plan.csv", "4", "2").decode() == SHOWN + "node 4 20.0 10.0\nnode 2 10.0 0.0\n"
    for wrong in ("0", "7", "-1", "x"):
        assert host.refused("plan", "plan.csv", wrong) == f"error: the plan has no node {wrong}\n"
    assert host.refused("plan", "other.csv") == "error: there is no file other.csv\n"


def test_the_largest_plan_of_the_program(host):
    """Every node comes back: with 3 decimals, from any place in the file."""
    site = Site("largest", Settings(width_m=1234.567, height_m=987.65, spacing_m=5.57))
    nodes = [line.replace(",", " ") for line in site.plan_lines()[12:]]
    assert 39_000 < len(nodes) <= 40_000
    host.ok("format", str(2 << 20))
    host.ok("put", "plan.csv", data=written(site))
    numbers = [1, 2, 63, 64, 65, 128, 129, 20_000, len(nodes) - 1, len(nodes), *range(7, len(nodes), 997)]
    shown = host.ok("plan", "plan.csv", *map(str, numbers)).decode().splitlines()
    assert shown[2] == f"nodes {len(nodes)}"
    assert shown[6:] == ["node " + nodes[n - 1] for n in numbers]


def test_one_node_too_many(host):
    host.ok("format", str(2 << 20))
    lines = b"".join(b"%d,0.0,0.0\n" % n for n in range(1, 40_002))
    head = b"".join(PLAN.splitlines(keepends=True)[:12])
    assert refused(host, head + lines) == "the plan has more than 40000 nodes"
    host.ok("put", "plan.csv", data=head + lines[:-len(b"40001,0.0,0.0\n")])
    assert b"nodes 40000\n" in host.ok("plan", "plan.csv")


@pytest.mark.parametrize("power, chip", [
    ("13.9", 13), ("22.0", 22), ("22.99", 22), ("-0.0", 0), ("0.00001", 0), ("-0.5", -1), ("-8.0", -8), ("-8.001", -9),
    ("-9.0", -9), ("14", 14)])
def test_the_power_is_rounded_down(host, power, chip):
    host.ok("put", "plan.csv", data=with_line(9, f"#radio,868100000,7,125000,{power},10"))
    assert f"radio 868100000 7 125000 {chip} 10 off\n" in host.ok("plan", "plan.csv").decode()


def test_a_cut_plan(host):
    """Cut anywhere but behind a node: that only the number of nodes shows."""
    ends = [len(b"".join(PLAN.splitlines(keepends=True)[:n])) for n in range(13, 19)]
    for size in range(len(PLAN)):
        host.ok("put", "plan.csv", data=PLAN[:size])
        assert host.run("plan", "plan.csv").returncode == (0 if size in ends else 1), size
    assert refused(host, PLAN[:-1]) == refused(host, PLAN[:ends[0] - 9]) == "the plan is cut off, copy it again"


def test_a_plan_with_a_gap(host):
    for number in range(1, 18):
        assert refused(host, with_line(number, None))
    assert refused(host, with_line(15, None)) == "line 15 of the plan is wrong"


@pytest.mark.parametrize("number, text", [
    (1, "#lorasim-plan,2"), (1, "#lorasim-plan,1 "), (1, "#lorasim-scan,1"), (1, "\ufeff#lorasim-plan,1"),
    (1, "#lorasim-plan,1\r"), (2, "#site,32a93ba"), (2, "#site,32A93BA7"), (2, "#site,32a93ba77"), (2, "#site,"),
    (2, "#site,32a93ba7,"), (3, "#name,"), (3, "#name," + 41 * "x"), (3, "#name,a.b"), (3, "#name,a,b"),
    (4, "#area,0.0,10.0"), (4, "#area,20.0,-10.0"), (4, "#area,20.0"), (4, "#area,20.0,10.0,"),
    (4, "#area,1e3,10.0"), (4, "#area,+20.0,10.0"), (4, "#area, 20.0,10.0"),
    (4, "#area,20.,10.0"), (4, "#area,20.0001,10.0"), (4, "#area,nan,10.0"),
    (5, "#station,2,0.0,0.0"), (5, "station,1,0.0,0.0"), (8, "#station,5,20.0,10.0"), (8, "#station,4,20.0,-.5"),
    (9, "#radio,862999999,7,125000,13.0,10"), (9, "#radio,870000001,7,125000,13.0,10"),
    (9, "#radio,868100000,6,125000,13.0,10"), (9, "#radio,868100000,13,125000,13.0,10"),
    (9, "#radio,868100000,7,62500,13.0,10"), (9, "#radio,868100000,7,125000,-,10"),
    (9, "#radio,868100000,7,125000,13.0,9"), (9, "#radio,868100000,7,125000,13.0,256"),
    (9, "#radio,868100000,7,125000,13.0"), (10, "#period,0"), (10, "#period,-4122"), (10, "#period,4122.0"),
    (10, "#period,4294967296"), (11, "#frames,0"), (11, "#frames,1001"), (12, "node,x,y"),
    (13, "0,0.0,0.0"), (14, "3,10.0,0.0"), (14, "2,10.0"), (14, "2,10.0,0.0,"), (14, "2,20.001,0.0"),
    (14, "2,-0.001,0.0"), (14, "2,10.0,10.001"), (14, ""), (18, "6,0.0,10.0\n"), (18, "6,0.0,10.0" + 500 * "0")])
def test_impossible_values(host, number, text):
    reason = refused(host, with_line(number, text))
    if number > 1 and len(text) < 100:
        assert reason == f"line {number + text.count(chr(10))} of the plan is wrong"


def test_a_station_may_stand_outside(host):
    host.ok("put", "plan.csv", data=with_line(5, "#station,1,-12.5,-0.001"))
    assert host.ok("plan", "plan.csv").decode() == SHOWN


def test_what_the_program_writes_and_the_devices_cannot_use(host):
    """The reason says what to change, or the user copies the same file again and again."""
    def reason(tx=13.0, **settings):
        return refused(host, written(Site("yard", Settings(tx_dbm=tx, spacing_m=settings["width_m"] / 2, **settings))))

    for tx in (-10.0, -9.001, 23.0, 100.0, 900.0):
        assert reason(tx, width_m=20.0) == "the radio can send with -9 to 22 dBm, make a new site with another --tx"
    for size in ({"width_m": 2_000_001.0}, {"width_m": 1e6, "height_m": 5e6}, {"width_m": 1e10, "height_m": 1e10},
                 {"width_m": 20.0, "stations": [(0, 0), (20, 0), (0, -3e6), (20, 20)]}):
        assert reason(**size).startswith("the site is larger than 2000 km, make a new one with smaller --width")
    host.ok("put", "plan.csv", data=written(Site("yard", Settings(width_m=2e6, height_m=2e6, spacing_m=1e6))))
    assert host.ok("plan", "plan.csv", "9").endswith(b"node 9 2000000.0 2000000.0\n")


def test_four_turns_fit_into_the_period(host):
    """A frame of the example lasts 41.216 ms. With 2.5 ms after each, four of them take 174.864 ms."""
    assert refused(host, with_line(10, "#period,174")).startswith("the period of the plan is too short")
    host.ok("put", "plan.csv", data=with_line(10, "#period,175"))
    assert b"period 175\n" in host.ok("plan", "plan.csv")


def test_every_radio_setting_of_the_program_is_accepted(host):
    """With the shortest period it can have: without a gap between the frames."""
    count = 0
    for band, widths in {"868.0-868.6": (125, 250, 500), "869.4-869.65": (125, 250)}.items():
        for sf, khz, payload in itertools.product(range(7, 13), widths, (10, 33, 255)):
            site = Site("yard", Settings(sub_band=band, sf=sf, bw_khz=khz, payload_bytes=payload, gap_ms=0.0,
                                         spacing_m=100.0))
            host.ok("put", "plan.csv", data=written(site))
            assert f"period {site.period_ms}\n" in host.ok("plan", "plan.csv").decode()
            count += 1
    assert count == 90


# --- station.txt -----------------------------------------------------------------------------------------------------

def test_the_number_of_a_station(host):
    assert host.refused("station") == "error: there is no file station.txt\n"
    host.ok("put", "station.txt", data=b"1")
    assert host.refused("station") == "error: there is no file plan.csv\n"
    host.ok("put", "plan.csv", data=PLAN)
    for text in (b"1", b"4\n", b"\r\n\t 2 \r\n\r\n", b" " * 5000 + b"3"):
        host.ok("put", "station.txt", data=text)
        assert host.ok("station").decode() == f"station {text.strip().decode()}\n" + SHOWN
    for text in (b"", b"\n", b"0", b"5", b"12", b"1 1", b"1\n2\n", b"1" + b" " * 5000 + b"2", b"1.0", b"-1",
                 b"station 1", b"1\0"):
        host.ok("put", "station.txt", data=text)
        assert host.refused("station").startswith("error: station.txt must hold the number"), text
    host.ok("put", "station.txt", data=b"1")
    host.ok("put", "plan.csv", data=PLAN[:-1])
    assert host.refused("station") == "error: the plan is cut off, copy it again\n"


# --- frames ----------------------------------------------------------------------------------------------------------

def ask(host, *questions):
    return host.ok("radio", data="\n".join(questions).encode()).decode().splitlines()


def test_the_bytes_of_a_frame(host):
    frame = "32A93BA703000003E8B9"  # of the document
    assert ask(host, "make 32a93ba7 3 1000 3700 10", "make 32a93ba7 3 1000 3700 13",
               "make 00000001 4 4294967295 3711 10", "make 32a93ba7 1 0 6000 10") == [
        frame, frame + "000000", "0000000104FFFFFFFFBA", "32A93BA70100000000FF"]
    assert ask(host, f"read 32a93ba7 {frame}", f"read 32a93ba7 {frame}00FF",
               "read 00000001 0000000104FFFFFFFFBA") == ["3 1000 3700", "3 1000 3700", "4 4294967295 3720"]
    assert ask(host, f"read 32a93ba8 {frame}", f"read 32a93ba7 {frame[:-2]}", "read 32a93ba7 32A93BA700000003E8B9",
               "read 32a93ba7 32A93BA705000003E8B9") == ["none"] * 4


def test_the_time_on_air_is_that_of_the_program(host):
    cases = [(sf, khz, payload) for sf in range(7, 13) for khz in (125, 250, 500) for payload in range(10, 256)]
    shown = ask(host, *(f"air {sf} {khz * 1000} {payload}" for sf, khz, payload in cases))
    slow = {(11, 125), (12, 125), (12, 250)}  # symbols of 16.384 ms and more
    assert shown == [f"{round(float(time_on_air_ms(*case)) * 1000)} {'on' if case[:2] in slow else 'off'}"
                     for case in cases]
    assert ask(host, "air 7 125000 10") == ["41216 off"]


def test_the_turns(host):
    """Station 2 at 4122 ms: 3/8 of the period."""
    assert ask(host, *(f"turn {s} 4122" for s in (1, 2, 3, 4)), "turn 1 207", "turn 4 4294967295") == [
        "515250", "1545750", "2576250", "3606750", "25875", "3758096383125"]
