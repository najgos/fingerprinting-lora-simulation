"""The receiver in the hand of a person: buttons, screens, choosing the files, and the scan.

By "Interface", "Stage 3" in firmware/docs/decisions.md. Times are in us from the power-up, the stations those of
test_scan.py.
"""
import random
import re

import pytest
from conftest import SCAN, fill
from test_plan import PLAN, larger_plan, with_line
from test_scan import START, P, at, frame, frames
from test_walk import ROUTE, site_map

S = 1_000_000
MAIN = "RECEIVER|3.90V|[Scan]|Refresh walk|Walk|Information|free 0.1 MB|up|choose|down"
READY = "SCAN|3.90V|node {}|direction {}|x {}|y {}|1 silent|2 silent|3 silent|4 silent|-|START measuring|menu"
FIRST = READY.format(1, 1, "0.0", "0.0")
OTHER = PLAN.replace(b"32a93ba7", b"11111111").replace(b"example", b"other")


def tap(time, *buttons, held=100_000):
    """Presses the buttons, one every 200 ms."""
    return [(time + i * 200_000 + after, f"{level} {button}") for i, button in enumerate(buttons)
            for after, level in ((0, "low"), (held, "high"))]


def play(host, events, *options, code=0):
    """Every screen, and the answers to `look`: [(time, word, screen)]"""
    shown = host.play("receiver", *options, events=events, code=code)
    return [(time, *what.split(" ", 1)) for time, what in shown]


def screens(host, events, *options, **more):
    """What follows on the main menu, without `READING`."""
    first, *others = [screen for _, word, screen in play(host, events, *options, **more) if word == "screen"]
    assert first.startswith("RECEIVER|3.90V|[Scan]")
    return [screen for screen in others if not screen.startswith("READING|")]


def last(host, events, *options):
    """What is shown one second after the events."""
    end = max(time for time, _ in events) + S
    *_, (time, word, screen) = play(host, [*events, (end, "look")], *options)
    assert (time, word) == (end, "look")
    return screen


@pytest.fixture
def scan(host):
    """A flash with the plan."""
    host.ok("put", "plan.csv", data=PLAN)
    return host


# --- the buttons -----------------------------------------------------------------------------------------------------

def test_a_press_counts_once_at_its_first_contact(host):
    bouncing = [(S + t, f"{level} down") for t, level in
                ((0, "low"), (300, "high"), (900, "low"), (2000, "high"), (2100, "low"),  # 5 bounces, then held
                 (80_000, "high"), (80_400, "low"), (81_000, "high"), (95_000, "low"), (96_000, "high"))]
    shown = play(host, bouncing)
    assert [time for time, *_ in shown] == [0, S]
    assert "[Refresh walk]" in shown[1][2]


def test_a_very_short_press_counts(host):
    assert "[Refresh walk]" in last(host, tap(S, "down", held=5000))


def test_a_button_held_at_power_up_counts_after_it_was_let_go(host):
    assert last(host, [(0, "low down"), (3 * S, "high down")]) == MAIN
    assert "[Refresh walk]" in last(host, [(0, "low down"), (3 * S, "high down"), *tap(4 * S, "down")])


def test_holding_goes_on_until_the_end_of_the_list(host):
    shown = play(host, [(S, "low down"), (4 * S, "high down")])
    chosen = [(time, re.search(r"\[(.*)\]", screen)[1]) for time, _, screen in shown]
    assert chosen == [(0, "Scan"), (S, "Refresh walk"), (S + 500_000, "Walk"), (S + 600_000, "Information")]


def test_after_letting_go_nothing_moves(host):
    assert "[Refresh walk]" in last(host, [(S, "low down"), (S + 499_000, "high down")])
    assert "[Walk]" in last(host, [(S, "low down"), (S + 501_000, "high down")])


def test_the_middle_button_does_not_repeat(scan):
    assert last(scan, [(S, "low middle"), (6 * S, "high middle")]).startswith("SCAN|3.90V|example|")


def test_the_speed_of_holding(host):
    host.ok("format", str(4096 * 1024))
    host.ok("put", "plan.csv", data=larger_plan(40_000))
    to_repeat = [*tap(S, "middle", "middle", "down"), *tap(2 * S, "down", "down", "middle")]
    shown = play(host, [*to_repeat, (3 * S, "low down"), (4 * S + 1000, "look"), (4 * S + 499_000, "look"),
                        (42 * S, "look"), (43 * S, "high down")])
    after_half, after_one_second, at_last = [screen.split("|")[2:4] for _, word, screen in shown if word == "look"]
    assert after_half == ["node 2", "direction 4"]  # the press and those after 500, 600 ... 1000 ms: 7 steps
    assert after_one_second == ["node 3", "direction 4"]  # the press and ten more: 11 steps
    assert at_last == ["node 40000", "direction 4"]


# --- choosing the files ----------------------------------------------------------------------------------------------

def test_without_files(host):
    no_plan = "|3.90V|NO PLAN|copy plan.csv from|the computer|-|ok|-"
    assert last(host, tap(S, "middle")) == "SCAN" + no_plan
    assert last(host, tap(S, "down", "middle")) == "REFRESH WALK" + no_plan
    assert last(host, tap(S, "down", "down", "middle")) == "WALK" + no_plan
    assert host.files() == {}


def test_a_message_ignores_the_first_second(host):
    opened = play(host, tap(S, "middle"))[-1]
    assert opened[2].startswith("SCAN|3.90V|NO PLAN")
    assert "NO PLAN" in last(host, [*tap(S, "middle"), *tap(opened[0] + 999_000, "middle")])
    assert last(host, [*tap(S, "middle"), *tap(opened[0] + S, "middle")]) == MAIN


def test_files_are_told_by_their_first_bytes(host):
    fill(host, {"map.bin": PLAN, "plan.csv": ROUTE, "route.csv": site_map(), "notes.txt": b"nothing"})
    assert last(host, tap(S, "middle")).startswith("SCAN|3.90V|example|site 32a93ba7|nodes 6|left 24|room for all|")
    screen = last(host, tap(S, "down", "down", "middle"))
    assert re.fullmatch(r"WALK\|3.90V\|site 32a93ba7\|map [0-9a-f]{8}\|route 3 points\|room for \d+ (h|min)"
                        r"\|back\|start\|-", screen)


def test_a_message_that_only_changes_its_battery_does_not_begin_anew(host):
    changed = [*tap(S, "middle"), (S + 900_000, "battery 3800")]
    assert last(host, [*changed, *tap(2 * S + 1, "middle")]) == MAIN.replace("3.90", "3.80")
    assert "NO PLAN" in last(host, [*changed, *tap(2 * S - 1000, "middle")])


def test_the_last_choice_is_offered_first(host):
    fill(host, {"a very long name of a site.csv": PLAN, "sitéx.csv": OTHER})
    lines = "|a very lo...te.csv|{}|Back|up|choose|down"
    opened = [*tap(S, "middle"), *tap(2 * S, "down", "middle")]
    shown = screens(host, [*opened, *tap(3 * S, "down"), *tap(4 * S, "up", "middle")])
    assert shown[0] == "WHICH PLAN?|3.90V" + lines.replace("|a very lo...te.csv", "|[a very lo...te.csv]").format(
        "sit?x.csv")
    assert shown[1] == "WHICH PLAN?|3.90V" + lines.format("[sit?x.csv]")
    assert shown[2] == "SCAN|3.90V|other|site 11111111|nodes 6|left 24|room for all|back|start|other plan"
    assert shown[3] == shown[1]  # by `other plan`
    assert shown[5].startswith("SCAN|3.90V|example|site 32a93ba7|")


def shown_as(host, names):
    """The lines of these plans in their list, also those that it shows only after some steps."""
    fill(host, {name: PLAN for name in names})
    events = [*tap(S, "middle"), *tap(2 * S, *["down"] * len(names))]
    lists = [[line.strip("[]") for line in screen.split("|")[2:-3]] for screen in screens(host, events)]
    lines = lists[0]
    for shown in lists[1:]:
        lines += [shown[-1]] if shown[-1] != lines[-1] else []
    assert lines.pop() == "Back"
    return lines


def test_long_names_do_not_look_the_same(host):
    """The end begins where they differ. Other names stay as they were."""
    assert shown_as(host, ["site-north-new-plan.csv", "site-north-old-plan.csv", "the-garden-of-may.plan.csv"]) == [
        "sit...new-plan.csv", "sit...old-plan.csv", "the-garde...an.csv"]


def test_long_names_that_differ_in_two_places(host):
    """Both places are shown, or only the first one when the rest behind the second one is long."""
    names = [f"garden-{year}-plan-{side}.csv" for year in (2025, 2026) for side in ("north", "south")]
    assert shown_as(host, names) == ["g...5-...north.csv", "g...5-...south.csv", "g...6-...north.csv",
                                     "g...6-...south.csv"]
    host.ok("format", str(128 * 1024))
    names = [f"the-first-measurements-{one}-in-the-garden.csv" for one in "ab"]
    assert shown_as(host, names) == ["t...a-in-...en.csv", "t...b-in-...en.csv"]


def test_names_that_no_cut_tells_apart_are_numbered(host):
    names = ["plán.csv", "plàn.csv", *(f"the-first-measurements-{one}-in-the-garden.csv" for one in "áà")]
    assert sorted(shown_as(host, names)) == ["pl?n.csv 1", "pl?n.csv 2", "the-fir...en.csv 1", "the-fir...en.csv 2"]


@pytest.mark.parametrize("names", [
    ["plán.csv", "plàn.csv", "plän.csv 1", "plan.csv 1"],
    ["plán.csv 1", "plàn.csv 1", "plán.csv", "plàn.csv", "plán.csv 1 1", "plán.csv 2"],
    # Real names like the shortened and the numbered ones, and like the other lines of the list.
    ["sit...new-plan.csv", "site-north-new-plan.csv", "site-north-old-plan.csv", "site-nort...an.csv"],
    ["t...a-in-...en.csv", "the-first-measurements-a-in-the-garden.csv", "the-first-measurements-b-in-the-garden.csv"],
    ["Back", "Back 1"],
    [f"{a}{b}{'-' * 20}.csv" for a in "xy" for b in "áàä"],
])
def test_no_two_lines_look_the_same(host, names):
    lines = shown_as(host, names)
    assert len({*lines, "Back"}) == len(lines) + 1 == len(names) + 1, lines
    assert all(len(line) <= 18 for line in lines)
    whole = {name for name in names if len(name) <= 18 and name.isascii() and name != "Back"}
    assert whole <= set(lines)  # what the screen can show whole stays as it is


@pytest.mark.parametrize("seed", range(10))
def test_random_names_never_look_the_same(host, seed):
    rng = random.Random(seed)
    parts = ["a", "á", "à", "...", " 1", " 2", "north", "south", "garden", ".csv", "Back"]
    names = {"".join(rng.choices(parts, k=rng.randint(1, 7))).strip(" .") for _ in range(14)}
    names.discard("")
    lines = shown_as(host, names)
    assert len({*lines, "Back"}) == len(lines) + 1 == len({name.lower() for name in names}) + 1, lines
    assert all(len(line) <= 18 for line in lines)


def test_a_refused_file_is_named_as_in_the_list(host):
    fill(host, {"site-north-new-plan.csv": with_line(10, "#period,0"), "site-north-old-plan.csv": PLAN})
    assert "|PLAN REFUSED|sit...new-plan.csv|" in last(host, tap(S, "middle", "middle"))


def test_a_refused_plan(scan):
    fill(scan, {"plan.csv": with_line(10, "#period,0")})
    refused = "SCAN|3.90V|PLAN REFUSED|plan.csv|"
    message, after = screens(scan, [*tap(S, "middle"), *tap(3 * S, "middle")])
    assert message.startswith(refused) and message.endswith("|-|ok|-") and after == MAIN
    said = scan.refused("plan", "plan.csv").removeprefix("error: ").strip()
    assert " ".join(message.removeprefix(refused).split("|")[:-3]) == said
    fill(scan, {"b.csv": OTHER})
    assert last(scan, [*tap(S, "middle", "down", "middle"), *tap(4 * S, "middle")]).startswith("WHICH PLAN?")


def test_a_refused_route_leaves_a_choice(scan):
    fill(scan, {"route.csv": ROUTE.replace(b"32a93ba7", b"11111111")})
    shown = screens(scan, [*tap(S, "down", "middle"), *tap(3 * S, "middle", "down", "middle")])
    assert shown[1].startswith("REFRESH WALK|3.90V|ROUTE REFUSED|route.csv|")
    assert shown[2] == "WHICH ROUTE?|3.90V|[route.csv]|no route|Back|up|choose|down"
    assert re.fullmatch(r"REFRESH WALK\|3.90V\|NO ROUTE\|site 32a93ba7\|room for \d+ (h|min)"
                        r"\|back\|walk anyway\|other files", shown[4])


def test_files_named_like_the_other_lines(scan):
    fill(scan, {name: ROUTE for name in ("Back", "no route")})
    opened = tap(S, "down", "middle")
    assert last(scan, opened) == "WHICH ROUTE?|3.90V|[Back 1]|no route 1|no route|Back|up|choose|down"
    assert "|route 3 points|" in last(scan, [*opened, *tap(3 * S, "down", "middle")])
    assert "|NO ROUTE|" in last(scan, [*opened, *tap(3 * S, "down", "down", "middle")])


def test_warnings_before_a_walk(scan):
    screen = last(scan, tap(S, "down", "down", "middle"))
    assert screen.startswith("WALK|3.90V|NO MAP|NO ROUTE|site 32a93ba7|room for ")
    assert screen.endswith("|back|walk anyway|-")
    fill(scan, {"map.bin": site_map(), "route.csv": ROUTE, "plan.csv": PLAN.replace(b"4122", b"5000")})
    screen = last(scan, tap(S, "down", "down", "middle"))
    assert "|OTHER PERIOD|" in screen and "|walk anyway|" in screen
    assert "map" not in last(scan, tap(S, "down", "middle")).lower()


# --- information -----------------------------------------------------------------------------------------------------

def test_information(scan):
    fill(scan, {"scan-001.csv": SCAN, "scan-002.csv": SCAN})
    hears = [*tap(S, "middle"), frame(1, 1), *tap(9 * S, "up", "up")]
    first, second = screens(scan, [*hears, *tap(12 * S, "down", "down", "down", "middle", "down")])[-2:]
    assert re.fullmatch(r"INFORMATION\|3.90V\|example\|site 32a93ba7\|nodes 6\|recordings 2\|free \d.\d MB"
                        r"\|-\|back\|more", first)
    # The byte B9 of the frames: 185 x 20 mV.
    assert second == "INFORMATION|3.90V|battery|1 3.70V|2 unknown|3 unknown|4 unknown|-|back|more"


# --- the scan --------------------------------------------------------------------------------------------------------

def test_a_measurement(scan):
    """Its screens, and the recording that `fwhost scan` makes at the same times."""
    heard = [*frames(range(5), stations=(1, 2, 4)), frame(2, 3)]
    opened = tap(100_000, "middle", "middle")
    shown = play(scan, [*opened, *heard, *tap(at(0), "middle"), (at(4), "look")])
    steps = [(time, screen) for time, _, screen in shown if "node 1|direction 1" in screen and "START" not in screen]
    begin = START + P
    same = "SCAN|3.90V|node 1|direction 1|"
    assert steps == [(at(0), same + "GET READY|-|-|menu"), (begin, same + "STAND STILL|1 of 2|-|-|menu"),
                     (begin + P, same + "STAND STILL|2 of 2|silent 3|-|-|menu"),
                     (frame(2, 3)[0], same + "STAND STILL|2 of 2|all heard|-|-|menu")]
    assert shown[-1][2] == ("SCAN|3.90V|node 1|direction 2|x 0.0|y 0.0|1 -60|2 -60|3 -60|4 -60|-|START measuring|menu")
    recorded = scan.files()["scan-001.csv"]
    scan.ok("format", str(128 * 1024))
    scan.ok("put", "plan.csv", data=PLAN)
    scan.play("scan", "plan.csv", events=[*heard, (at(0), "start"), (at(4), "finish")])
    assert sorted(recorded.splitlines()) == sorted(scan.files()["scan-001.csv"].splitlines())


def test_signals_of_the_stations(scan):
    heard = [frame(0, 1, rssi=141), frame(0, 2, rssi=142), frame(1, 1, rssi=141)]
    shown = play(scan, [*tap(100_000, "middle", "middle"), *heard, (heard[1][0] + 3 * P, "look"),
                        (heard[1][0] + 3 * P + 1000, "look")])
    texts = [screen.split("|")[6:10] for _, word, screen in shown if word == "look"]
    assert texts == [["1 -71", "2 -71", "3 silent", "4 silent"], ["1 -71", "2 silent", "3 silent", "4 silent"]]


def test_the_menu_of_the_scan(scan):
    opened = tap(S, "middle", "middle", "down")
    menu = "SCAN MENU|3.90V|{}|1 direction 1|left 24|up|choose|down"
    assert last(scan, opened) == menu.format("[Skip direction]|Skip whole node|Repeat|Finish scan|Back")
    assert last(scan, [*opened, *tap(2 * S, "down", "middle")]) == READY.format(2, 1, "10.0", "0.0")
    # Node 1 is skipped. `Repeat` leads to its first measurement, `Go to next` back to node 2.
    to_repeat = [*opened, *tap(2 * S, "down", "down", "middle")]
    assert last(scan, to_repeat) == ("REPEAT|3.90V|node 1|direction 1|skipped|hold = fast"
                                     "|one back|repeat this|one forward")
    assert last(scan, [*to_repeat, *tap(3 * S, "middle")]) == FIRST
    there = [*to_repeat, *tap(3 * S, "middle", "down")]
    assert "|Repeat|Go to next|Finish scan|Back|1 direction 1|left 20|" in last(scan, there)
    assert last(scan, [*there, *tap(4 * S, "down", "down", "down", "middle")]) == READY.format(2, 1, "10.0", "0.0")


def test_leaving_a_scan(scan):
    """The free room of `MAIN` has changed: there is a recording now."""
    asked = [*tap(S, "middle", "middle", "down"), *tap(2 * S, "down", "down", "down", "middle")]
    assert last(scan, asked) == "FINISH SCAN?|3.90V|left 24|no, go on|-|yes, finish"
    assert last(scan, [*asked, *tap(3 * S, "up")]) == FIRST
    assert last(scan, [*asked, *tap(3 * S, "down")]).startswith("RECEIVER|3.90V|[Scan]|")


def test_the_end_of_a_scan(scan):
    skip_all = [e for i in range(6) for e in tap((2 + i) * S, "down", "down", "middle")]
    end = "SCAN|3.90V|ALL MEASURED|skipped 24|1 direction 1|1 direction 2|1 direction 3|and 21 more|-|-|menu"
    events = [*tap(S, "middle", "middle"), *skip_all]
    assert last(scan, events) == end
    assert last(scan, tap(S, "middle", "middle", "down")) == (  # after another power-up
        "SCAN MENU|3.90V|[Repeat]|Finish scan|Back|left 0|up|choose|down")


def test_a_press_counts_for_what_was_on_the_screen(scan):
    """The flash is slow. Meanwhile the screen shows `GET READY`, with nothing on the middle button."""
    opened = tap(10 * S, "middle")
    started = [*opened, *tap(30 * S, "middle"), *tap(32 * S, "middle")]
    shown = play(scan, [*started, *tap(32 * S + 200_000, "middle", "down")], "--erase", 400)
    assert [screen.split("|")[0] for *_, screen in shown[-2:]] == ["SCAN", "SCAN MENU"]
    assert "GET READY" in shown[-2][2] and shown[-1][0] > shown[-2][0]


def test_a_full_flash(scan):
    junk = 32
    while scan.run("put", "junk", data=bytes(junk * 4096)).returncode != 0:
        junk -= 1
    scan.run("put", "rest", data=bytes(100))
    before = scan.files()
    assert "|ROOM FOR 0|" in last(scan, tap(S, "middle"))
    message = "SCAN|3.90V|MEMORY FULL|"
    events = tap(S, "middle", "middle", "middle")
    assert last(scan, events).startswith(message)
    assert last(scan, [*events, *tap(4 * S, "middle")]) == FIRST
    assert {name: scan.files()[name] for name in before} == before


def test_without_a_number_for_a_new_recording(scan):
    """There are recordings of another site with the highest numbers."""
    fill(scan, {"route.csv": ROUTE, "scan-999999999.csv": SCAN.replace(b"32a93ba7", b"11111111"),
                "walk-999999999.csv": b"#lorasim-walk,1\n"})
    before = scan.files()
    message = "{}|3.90V|NO NEW FILE|rename the file|{}-999999999.csv|on the computer|-|ok|-"
    events = tap(S, "middle", "middle", "middle")
    assert last(scan, events) == message.format("SCAN", "scan")
    assert last(scan, [*events, *tap(4 * S, "middle")]) == MAIN
    assert last(scan, tap(S, "down", "middle", "middle")) == message.format("REFRESH WALK", "walk")
    assert scan.files() == before


def test_a_broken_flash(scan):
    events = [*tap(S, "middle", "middle"), (2 * S, "break"), *tap(3 * S, "middle")]
    failed = "SCAN|3.90V|MEMORY FAILED|switch the receiver|off and on again|-|ok|-"
    assert last(scan, events) == failed
    assert last(scan, [*events, *tap(5 * S, "middle")]).startswith("RECEIVER|")


# --- batteries -------------------------------------------------------------------------------------------------------

def test_a_weak_battery_is_reported_once(scan):
    message = "BATTERY|{}|BATTERY WEAK|receiver {}|charge soon|-|ok|-"
    events = [(S, "battery 3500"), (2 * S, "battery 3499"), (3 * S, "battery 3300"), *tap(4 * S, "middle"),
              (5 * S, "battery 3200")]
    shown = [screen for *_, screen in play(scan, events)]
    assert shown[1] == MAIN.replace("3.90", "3.50")
    assert shown[2:4] == [message.format("3.49V", "3.49V"), message.format("3.30V", "3.49V")]
    assert shown[4:] == [MAIN.replace("3.90", "3.30"), MAIN.replace("3.90", "3.20")]


def test_a_weak_battery_waits_for_the_end_of_a_measurement(scan):
    events = [*tap(100_000, "middle", "middle"), *frames(range(4)), *tap(at(0), "middle"), (at(1), "battery 3444")]
    shown = play(scan, events)
    begin, done = START + P, START + 3 * P
    assert all("BATTERY" not in screen for time, _, screen in shown if time < done)
    assert [screen.split("|")[0] for time, _, screen in shown if time >= done] == ["BATTERY"]
    assert [time for time, _, screen in shown if "STAND STILL|1 of 2" in screen][0] == begin


# --- the radio -------------------------------------------------------------------------------------------------------

RADIO_FAILED = "RADIO|3.90V|RADIO FAILED|switch the receiver|off and on again|-|ok|-"


def test_a_radio_that_fails_is_told_once(scan):
    events = [(S, "radio off"), *tap(3 * S, "middle"), *tap(4 * S, "middle", "middle"), (7 * S, "radio on")]
    assert screens(scan, events[:-1]) == [
        RADIO_FAILED, MAIN, "SCAN|3.90V|example|site 32a93ba7|nodes 6|left 24|room for all|back|start|-", FIRST]
    assert last(scan, [*events, (8 * S, "radio off")]) == RADIO_FAILED  # another failure


def test_the_radio_does_not_cover_what_goes_on(scan):
    """Neither a menu nor a measurement. A failure that is over by then is not told, but what is on the screen stays."""
    measuring = [*tap(100_000, "middle", "middle"), *frames(range(4)), *tap(at(0), "middle"), (at(1), "radio off")]
    shown = [(time, screen) for time, _, screen in play(scan, measuring)]
    assert [time for time, screen in shown if screen == RADIO_FAILED] == [START + 3 * P]
    assert RADIO_FAILED not in screens(scan, [*measuring, (at(1, 0.9), "radio on")])
    assert last(scan, [*measuring, (at(4), "radio on")]) == RADIO_FAILED
    menu = [*tap(S, "middle", "middle", "down"), (2 * S, "radio off")]
    assert last(scan, menu).startswith("SCAN MENU|")
    assert last(scan, [*menu, *tap(3 * S, "up", "middle")]) == RADIO_FAILED  # `Back` is the last line


def test_radio_and_battery_fail_together(host):
    events = [(S, "battery 3400"), (S + 1, "radio off"), *tap(3 * S, "middle"), *tap(5 * S, "middle")]
    assert [screen.split("|")[2] for screen in screens(host, events)] == [
        "BATTERY WEAK", "RADIO FAILED", "BATTERY WEAK", "[Scan]"]


def test_the_disk_comes_after_a_warning(scan):
    """In a scan both wait. The warning is on the main menu first, and the disk does not take its place."""
    events = [*tap(S, "middle", "middle", "down"), (2 * S, "radio off"), (3 * S, "connect"),
              *tap(4 * S, "down", "down", "down", "middle", "down")]
    assert last(scan, events) == RADIO_FAILED
    assert last(scan, [*events, *tap(7 * S, "middle")]).startswith("USB DISK|")


# --- the program itself ----------------------------------------------------------------------------------------------

@pytest.mark.parametrize("line", ["5 press up", "5 low left", "5 battery", "5 battery x", "-1 look", "look"])
def test_wrong_events(host, line):
    r = host.run("receiver", data=f"1 look\n{line}\n".encode())
    assert r.returncode == 1 and r.stdout.decode().splitlines()[1] == "1 look " + MAIN
