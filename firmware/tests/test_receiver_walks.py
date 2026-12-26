"""Walks and refresh walks with the three buttons. Times, stations and files as in test_walk.py: a walk started with
`at(0)` begins with cycle 1 of the stations, at `BEGIN`.
"""
import pytest
from conftest import fill
from test_plan import PLAN
from test_receiver import S, last, play, screens, tap
from test_scan import at, frame, frames
from test_walk import ROUTE, rows, site_map

BEGIN = at(1, 0)
WALK = tap(100_000, "down", "down", "middle")  # from the power-up to the screen before the walk
REFRESH = tap(100_000, "down", "middle")
STARTED = tap(at(0), "middle")
SILENT = "1 silent|2 silent|3 silent|4 silent"
HEARD = "1 -60|2 -60|3 -60|4 -60"


@pytest.fixture
def walk(host):
    """A flash with plan, map and route."""
    fill(host, {"plan.csv": PLAN, "map.bin": site_map(), "route.csv": ROUTE})
    return host


@pytest.fixture
def without_map(host):
    fill(host, {"plan.csv": PLAN, "route.csv": ROUTE})
    return host


def looks(host, events, *options):
    return [screen for _, word, screen in play(host, events, *options) if word == "look"]


def shown_at(host, time, events):
    return looks(host, [*(event for event in events if event[0] < time), (time, "look")])[0]


def finish(time, lines_above=2):
    """Chooses `Finish walk`, with so many lines above it, and confirms it. The walk ends with the last press."""
    return tap(time, "down", *["down"] * lines_above, "middle", "down")


def test_two_walks_give_the_recordings_of_the_command(walk):
    """Slow flash and calculation, presses behind an open menu, and new random numbers for the second walk."""
    options = "--seed", 5, "--erase", 45, "--calculate", 3000
    heard = [frame(c, s, rssi=90 + 7 * (c * s % 11)) for c in range(16) for s in (1, 2, 3, 4) if (c, s) != (4, 2)]
    first = [*tap(at(2), "middle"), *tap(at(3), "up"), *tap(at(4), "down"), *tap(at(5), "middle"),
             *tap(at(6), "middle"), *finish(at(7), 1)]
    second = [*tap(at(9), "middle", "middle"), *tap(at(9, 0.8), "middle"), *tap(at(12), "middle"), *finish(at(13))]
    shown = screens(walk, [*WALK, *heard, *STARTED, *first, *second], *options)
    assert sum("|SAVED|" in screen for screen in shown) == 2
    by_hand = [sorted(rows(walk, n)) for n in (1, 2)]
    walk.ok("format", str(128 * 1024))
    fill(walk, {"plan.csv": PLAN, "map.bin": site_map(), "route.csv": ROUTE})
    commands = [(at(0), "start"), (at(2), "next"), (at(3), "same"), (at(5), "skip"), (at(6), "next"),
                (at(7) + 600_000, "finish"), (at(9, 0.8), "start"), (at(12), "next"), (at(13) + 800_000, "finish")]
    walk.play("walk", "--map", "map.bin", "--plan", "plan.csv", "--route", "route.csv", *options,
              events=[*heard, *commands])
    assert by_hand == [sorted(rows(walk, n)) for n in (1, 2)]
    assert rows(walk, 1, "point") == [
        f"{(at(cycle) - BEGIN) // 1000},point,{place},," for cycle, place in
        ((2, "1,0.0,0.0"), (3, "1,0.0,0.0"), (6, "3,20.0,10.0"))]


def test_the_screens_of_a_walk(walk):
    events = [*WALK, *frames(range(6)), *STARTED, (at(0) + S // 10, "look"), (BEGIN + 1000, "look"), (at(2), "look"),
              *tap(at(3), "middle"), (at(3) + S // 10, "look"), (at(4), "look")]
    waiting, begun, position, pressed, later = looks(walk, events)
    x, y = (float(part) for part in rows(walk, kind="live")[0].split(",")[3:5])
    assert waiting == "WALK|3.90V|WAITING|for the stations|1 -60|2 -60|3 silent|4 silent|-|-|menu"
    assert begun == f"WALK|3.90V|0:00|next 1|of 3|no position yet|{HEARD}|-|CHECKPOINT 1|menu"
    assert position.startswith("WALK|3.90V|0:06|next 1|of 3|heard 4|x ") and position.endswith(
        f"|{HEARD}|-|CHECKPOINT 1|menu")
    shown = [float(text[2:]) for text in position.split("|")[6:8]]
    assert shown == [pytest.approx(x, abs=0.0501), pytest.approx(y, abs=0.0501)]
    assert pressed.startswith("WALK|3.90V|0:10|next 2|of 3|heard 4|x ")
    assert pressed.endswith(f"|pressed 1|{HEARD}|LEAVING 1 now|CHECKPOINT 2|menu")
    assert later.endswith(f"|{HEARD}|LEAVING 1 now|CHECKPOINT 2|menu")


def test_without_a_map_the_next_checkpoint_shows(without_map):
    pressed = [e for i in (1, 2, 3) for e in tap(at(i), "middle")]
    shown = looks(without_map, [*REFRESH, *frames(range(9)), *STARTED, *pressed, (at(1) - 1, "look"),
                                (at(2) - 1, "look"), (at(3, 0.9), "look")])
    place = "REFRESH|3.90V|{}|next {}|of 3|x {}|y {}|"
    assert shown[0] == place.format("0:02", 1, "0.0", "0.0") + HEARD + "|-|CHECKPOINT 1|menu"  # just before the press
    assert shown[1].startswith(place.format("0:06", 2, "20.0", "0.0"))
    assert shown[2] == f"REFRESH|3.90V|0:11|ROUTE FINISHED|pressed 3|{HEARD}|LEAVING 3 now|-|menu"


def test_a_map_with_impossible_radio_settings(walk):
    fill(walk, {"map.bin": site_map(sf=6)})
    opened = last(walk, WALK)
    assert opened == ("WALK|3.90V|MAP REFUSED|map.bin|the map has|impossible radio|settings|-|ok|-")


def test_a_refresh_walk_never_uses_a_map(walk):
    shown = screens(walk, [*REFRESH, *frames(range(5)), *STARTED, *tap(at(3), "down", "down", "middle", "down")])
    assert shown[-1] == "REFRESH WALK|3.90V|SAVED|walk-001.csv|-|ok|-"
    assert b"\n#map,none\n" in walk.files()["walk-001.csv"] and rows(walk, kind="live") == []


def test_the_time_and_the_note(without_map):
    events = [*REFRESH, *frames(range(2)), *STARTED, *tap(at(2), "middle"), (at(2) + 2_900_000, "look"),
              (at(2) + 3_100_000, "look"), (BEGIN + 3599 * S + S // 2, "look"), (BEGIN + 3725 * S + 1000, "look")]
    with_note, without, *hours = looks(without_map, events)
    assert "|pressed 1|" in with_note and "pressed" not in without
    assert [screen.split("|")[2] for screen in hours] == ["59:59", "1:02:05"]


def test_the_menu_of_a_walk(walk):
    begun = [*WALK, *frames(range(9)), *STARTED]
    menu = "WALK MENU|3.90V|{}|Finish walk|Back|up|choose|down"
    assert last(walk, [*WALK, *STARTED, *tap(at(0) + S, "down")]) == menu.replace("|Finish walk", "").format(
        "[Finish walk]")
    assert shown_at(walk, at(2) + S, [*begun, *tap(at(2), "down")]) == menu.format("[Skip checkpoint 1]")
    skipped = [*begun, *tap(at(2), "down", "middle")]
    screen = shown_at(walk, at(2) + S, skipped)
    assert "|next 2|of 3|" in screen and screen.endswith(f"|skipped 1|{HEARD}|-|CHECKPOINT 2|menu")
    undone = [*skipped, *tap(at(3), "middle", "down")]
    assert shown_at(walk, at(3) + S, undone) == menu.format("[Skip checkpoint 3]|Undo press 2")
    screen = shown_at(walk, at(4) + S, [*undone, *tap(at(4), "down", "middle")])
    assert "|next 1|of 3|" in screen and screen.endswith(f"|undone 2|{HEARD}|-|CHECKPOINT 1|menu")


def test_finishing_is_asked(walk):
    asked = [*WALK, *frames(range(9)), *STARTED, *tap(at(2), "middle"), *tap(at(3), "down", "down", "down", "middle")]
    assert shown_at(walk, at(3) + S, asked) == "FINISH WALK?|3.90V|0:11|2 checkpoints left|no, go on|-|yes, finish"
    assert shown_at(walk, at(4) + S, [*asked, *tap(at(4), "up")]).startswith("WALK|3.90V|0:15|next 2|")
    shown = screens(walk, [*asked, *tap(at(4), "down"), *tap(at(5), "middle")])
    assert shown[-2] == "WALK|3.90V|SAVED|walk-003.csv|-|ok|-" and shown[-1].startswith("RECEIVER|3.90V|Scan|")
    assert rows(walk, 3)[-1].split(",")[:2] == [str((at(4) - BEGIN) // 1000), "end"]


def test_a_press_counts_only_for_the_checkpoint_on_the_screen(without_map):
    """The flash is busy after an update, so the screen still says CHECKPOINT 1 at the second press."""
    events = [*REFRESH, *frames(range(6)), *STARTED, *tap(at(3, 0) + 50_000, "middle", held=20_000),
              *tap(at(3, 0) + 120_000, "middle", held=20_000)]
    assert last(without_map, events, "--program", 200).endswith("|LEAVING 1 now|CHECKPOINT 2|menu")
    assert rows(without_map, kind="point") == [f"{(at(3, 0) + 50_000 - BEGIN) // 1000},point,1,0.0,0.0,,"]


def test_a_walk_without_frames(without_map):
    """The stations fall silent when the walk begins."""
    events = [*REFRESH, *frames([0]), *STARTED, (at(4), "look"), *tap(at(5), "down", "down", "middle", "down")]
    shown = play(without_map, events)
    assert f"|{SILENT}|" in next(screen for _, word, screen in shown if word == "look")
    assert shown[-1][2] == "REFRESH WALK|3.90V|SAVED|walk-001.csv|no frames|check the stations|-|ok|-"


def test_the_stations_of_another_site(walk):
    foreign = [frame(c, s, site="DEADBEEF") for c in range(6) for s in (1, 2, 3, 4)]
    events = [*WALK, *foreign, *STARTED]
    assert last(walk, [*events, (at(4), "look")]) == (
        f"WALK|3.90V|OTHER SITE|stations of another|site are heard|{SILENT}|-|-|menu")
    assert last(walk, [*events, *tap(at(4), "down", "middle", "down")]) == (
        "WALK|3.90V|NOTHING SAVED|the walk had not|begun yet|-|ok|-")


def test_a_walk_that_is_too_short(walk):
    assert last(walk, [*WALK, *frames(range(3)), *STARTED, *finish(at(1), 1)]) == (
        "WALK|3.90V|SAVED|walk-001.csv|too short|-|ok|-")


def test_a_full_flash_ends_a_walk(without_map):
    blocks = 31
    while without_map.run("put", "junk", data=bytes(blocks * 4096)).returncode != 0:
        blocks -= 1
    without_map.ok("format", str(128 * 1024))
    fill(without_map, {"plan.csv": PLAN, "route.csv": ROUTE, "junk": bytes((blocks - 6) * 4096)})
    shown = screens(without_map, [*REFRESH, *frames(range(400)), *STARTED])
    assert shown[-1] == "REFRESH WALK|3.90V|SAVED|walk-001.csv|MEMORY FULL|-|ok|-"
    assert rows(without_map)[-1].split(",")[1] == "end"
    without_map.run("put", "more", data=bytes(4096))
    message = last(without_map, [*REFRESH, *STARTED])
    assert message == "REFRESH WALK|3.90V|MEMORY FULL|make room on the|computer: delete|files not needed|-|ok|-"
    assert "walk-002.csv" not in without_map.files()


def test_a_walk_of_24_hours(without_map):
    end = BEGIN + 86_400 * S
    shown = play(without_map, [*REFRESH, *frames(range(2)), *STARTED, (end + S, "look")])
    assert shown[-1][2] == "REFRESH WALK|3.90V|SAVED|walk-001.csv|24 HOURS OVER|-|ok|-"
    assert [time for time, _, screen in shown if "|24 HOURS OVER|" in screen][0] == end


def test_the_flash_breaks_while_a_position_is_calculated(walk):
    """The calculation needs the map until its end, so the main menu has to wait for it."""
    events = [*WALK, *frames(range(6)), *STARTED, (at(3), "break"), *tap(at(4), "middle")]
    assert screens(walk, [*events, (at(8), "look")], "--calculate", 6000)[-3:] == [
        "WALK|3.90V|MEMORY FAILED|switch the receiver|off and on again|-|ok|-", "WALK|3.90V|PLEASE WAIT|-|-|-",
        "RECEIVER|3.90V|Scan|Refresh walk|[Walk]|Information|free ?|up|choose|down"]
