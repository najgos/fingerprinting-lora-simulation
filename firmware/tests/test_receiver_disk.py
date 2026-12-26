"""The USB disk as the person sees it, and what it has to do with menus, messages, walks and batteries.

The times follow from the rules of the session, see test_session.py: saved 5 s after the last write, away after 3 s of
sleep.
"""
import re

import pytest
from conftest import SCAN, fill
from test_plan import PLAN
from test_receiver import MAIN, READY, S, last, play, screens, tap
from test_receiver_walks import REFRESH, STARTED, WALK, finish
from test_scan import at, frames
from test_walk import ROUTE, rows, site_map

EMPTY = "USB DISK|3.90V|copy your files|then eject the disk|-|-|-"
SAVED = "USB DISK|3.90V|SAVED|eject, then unplug|-|-|-"
GONE = "DISK REMOVED|3.90V|SAVED|-|ok|-"
INTERRUPTED = "|NOT SAVED|the copying was|interrupted, copy|again|"


@pytest.fixture
def copy(tmp_path):
    """Makes the event that copies this content to the disk."""
    def event(time, name, content):
        path = tmp_path / f"{time}.copy"
        path.write_bytes(content)
        return time, f"copy {name} {path}"
    return event


def steps(host, events, *options):
    """[(time, screen)] without those of a moment, while the disk is made or saved."""
    return [(time, screen) for time, word, screen in play(host, events, *options)
            if word == "screen" and "SAVING" not in screen and not screen.startswith("READING")]


def test_copying_and_ejecting(host, copy):
    fill(host, {"plan.csv": b"old", "scan-001.csv": SCAN, "route.csv": ROUTE})
    events = [(S, "connect"), copy(2 * S, "plan.csv", PLAN), copy(3 * S, "my  notes é.txt", b"new"),
              (4 * S, "delete scan-001.csv"), copy(12 * S, "scan-001.csv", b"changed"), (13 * S, "delete route.csv"),
              (14 * S, "eject")]
    shown = steps(host, [*events, *tap(16 * S, "middle")])
    assert [screen for _, screen in shown[1:-1]] == [EMPTY, SAVED, EMPTY,
                                                    GONE.replace("|-|ok", "|kept scan-001.csv|-|ok")]
    assert [time for time, _ in shown[1:]] == [S, 9 * S, 12 * S, 14 * S, 16 * S]
    assert shown[-1][1].startswith("RECEIVER|3.90V|[Scan]|")
    assert host.files() == {"plan.csv": PLAN, "my  notes é.txt": b"new", "scan-001.csv": SCAN}


def test_nothing_is_deleted_without_an_eject(host):
    fill(host, {"plan.csv": PLAN})
    assert last(host, [(S, "connect"), (2 * S, "delete plan.csv"), (9 * S, "suspend"), (13 * S, "look")]) == GONE
    assert host.files() == {"plan.csv": PLAN}


def test_no_button_works_while_the_disk_is_there(host):
    fill(host, {"plan.csv": PLAN})
    assert last(host, [(S, "connect"), *tap(2 * S, "middle", "down", "up", "middle")]) == EMPTY


def test_a_sleeping_bus(host, copy):
    """After a while without a computer the disk goes. When the sleep began during a copy nothing is taken over."""
    events = [(S, "connect"), copy(2 * S, "a.txt", b"a"), (4 * S, "suspend")]
    assert last(host, [*events, (5 * S, "resume")]) == EMPTY
    assert steps(host, [*events, (9 * S, "look")])[-1] == (7 * S, GONE)
    interrupted = [(S, "connect"), copy(2 * S, "b.txt", b"b"), (2 * S + 400_000, "suspend")]
    assert steps(host, [*interrupted, (9 * S, "look")])[-1] == (5 * S + 400_000,
                                                               f"DISK REMOVED|3.90V{INTERRUPTED}-|ok|-")
    assert list(host.files()) == ["a.txt"]


def test_an_interrupted_copy_is_not_forgotten(host, copy):
    """The computer sleeps in the middle of a copy and wakes. Nobody has seen the message in between. The new disk says
    it until something is saved, and what it says at its own end is about itself."""
    lost = EMPTY.replace("copy your files", "an earlier copy|was not saved|copy your files")
    night = [(S, "connect"), copy(2 * S, "a.txt", b"a"), (2 * S + 400_000, "suspend"), (9 * S, "resume"),
             (9 * S + 1, "connect")]
    assert last(host, night) == lost
    assert steps(host, [*night, copy(12 * S, "b.txt", b"b"), copy(20 * S, "c.txt", b"c"), (28 * S, "eject")])[3:] == [
        (9 * S + 1, lost), (17 * S, SAVED), (20 * S, EMPTY), (25 * S, SAVED), (28 * S, GONE)]
    assert set(host.files()) == {"b.txt", "c.txt"}


def test_an_interrupted_copy_is_not_forgotten_in_a_second_sleep(host, copy):
    """The computer sleeps once more, and nothing was copied again. An eject tells that somebody has been there."""
    lost = EMPTY.replace("copy your files", "an earlier copy|was not saved|copy your files")
    nights = [(S, "connect"), copy(2 * S, "a.txt", b"a"), (2 * S + 400_000, "suspend")]
    for morning in (9 * S, 19 * S, 29 * S):
        nights += [(morning, "resume"), (morning + 1, "connect"), (morning + S, "suspend")]
    awake = nights[:-1]
    assert last(host, awake) == lost
    assert last(host, [*awake, (31 * S, "eject"), (41 * S, "connect")]) == EMPTY
    assert host.files() == {}
    again = [*awake, copy(30 * S, "b.txt", b"b"), (31 * S, "suspend"), (40 * S, "resume"), (40 * S + 1, "connect")]
    assert last(host, again) == EMPTY  # saved when the disk went
    assert set(host.files()) == {"b.txt"}


def test_a_write_that_brings_no_file_does_not_end_the_notice(host, copy):
    """Windows makes a folder of its own on every new disk. It is saved, but the earlier copy is not."""
    lost = EMPTY.replace("copy your files", "an earlier copy|was not saved|copy your files")
    night = [(S, "connect"), copy(2 * S, "a.txt", b"a"), (2 * S + 400_000, "suspend"), (9 * S, "resume"),
             (9 * S + 1, "connect")]
    windows = [copy(12 * S, "w.txt", b"w"), (12 * S + 1, "delete w.txt")]
    assert {screen for _, screen in steps(host, [*night, *windows, (30 * S, "look")])[3:]} == {lost}
    assert last(host, [*night, *windows, copy(30 * S, "b.txt", b"b"), (36 * S, "look")]) == SAVED


def test_a_file_that_comes_again_as_it_was_ends_the_notice(host, copy):
    """The computer slept while the plan was copied that the flash holds already. Then it is copied again."""
    fill(host, {"plan.csv": PLAN, "route.csv": ROUTE})
    night = [(S, "connect"), copy(2 * S, "plan.csv", PLAN), (2 * S + 400_000, "suspend"), (9 * S, "resume"),
             (9 * S + 1, "connect")]
    assert "an earlier copy" in last(host, night)
    again = [*night, copy(12 * S, "plan.csv", PLAN)]
    assert last(host, [*again, (18 * S, "look")]) == SAVED
    assert last(host, [*again, (18 * S, "suspend"), (30 * S, "resume"), (30 * S + 1, "connect")]) == EMPTY
    assert host.files() == {"plan.csv": PLAN, "route.csv": ROUTE}


def test_the_disk_waits_for_the_main_menu(host):
    """Behind every page and behind the message at the end, but not behind the message of an earlier disk."""
    fill(host, {"plan.csv": PLAN})
    scan = [*tap(S, "middle", "middle"), (2 * S, "connect")]
    assert last(host, scan) == READY.format(1, 1, "0.0", "0.0")
    assert last(host, [*scan, *tap(3 * S, "down", "up", "down", "down", "down", "middle", "down")]) == EMPTY
    assert last(host, [*tap(S, "down", "down", "down", "middle"), (2 * S, "connect")]).startswith("INFORMATION|")
    walk = [*REFRESH, *frames(range(5)), *STARTED, (at(1), "connect"), *finish(at(2, 0) + S, 0)]
    message = last(host, [event for event in walk if event[0] < at(3)])
    assert message == "REFRESH WALK|3.90V|SAVED|walk-001.csv|-|ok|-"
    assert last(host, [*walk, *tap(at(5), "middle")]) == EMPTY
    assert last(host, [(S, "connect"), (2 * S, "eject"), (3 * S, "connect")]) == EMPTY


def test_the_same_message_comes_once(host):
    nights = [(day * 10 * S + after, event) for day in range(1, 5) for after, event in
              ((0, "connect"), (S, "suspend"), (6 * S, "resume"))]
    assert last(host, nights) == GONE
    assert last(host, [*nights, *tap(48 * S, "middle")]).startswith("RECEIVER|")


def test_the_message_is_the_result_of_the_disk_that_has_just_gone(host, copy):
    """Nobody has confirmed the message of the first disk when the second one goes. A weak battery is not forgotten.
    What is too much: the disk is larger than the flash."""
    full = "DISK REMOVED|3.90V|NOT SAVED|there is not enough|room|-|ok|-"
    good, too_much = b"g", bytes(200_000)
    for first, second, message, saved in ((good, too_much, full, "a.txt"), (too_much, good, GONE, "b.txt")):
        events = [(S, "connect"), copy(2 * S, "a.txt", first), (2 * S + 1, "battery 3400"), (2 * S + 2, "battery 3900"),
                  (3 * S, "eject"), (11 * S, "connect"), copy(12 * S, "b.txt", second), (13 * S, "eject")]
        assert last(host, events) == message
        assert last(host, [*events, *tap(15 * S, "middle")]).startswith("BATTERY|")
        assert host.files() == {saved: good}
        host.ok("format", str(128 * 1024))


def test_disk_and_map_share_their_memory(host, copy):
    """A disk before and after a walk with a map: the walk is the one of `fwhost walk`, the second disk is whole."""
    files = {"plan.csv": PLAN, "map.bin": site_map(), "route.csv": ROUTE}
    late = 8  # cycles
    before = [(S, "connect"), *(copy(2 * S + i, name, data) for i, (name, data) in enumerate(files.items())),
              (3 * S, "eject"), *tap(5 * S, "middle")]
    walk = [*((6 * S + time, event) for time, event in WALK), *tap(at(late), "middle"), (at(late + 1), "connect"),
            *finish(at(late + 4), 1)]
    heard = frames(range(late + 8))
    after = [*tap(at(late + 6), "middle"), copy(at(late + 6) + S, "b.txt", b"b"), (at(late + 6) + 2 * S, "eject")]
    assert last(host, [*before, *walk, *heard, *after], "--seed", 7, "--calculate", 2000) == GONE
    by_hand = rows(host)
    assert {name: data for name, data in host.files().items() if name != "walk-001.csv"} == {**files, "b.txt": b"b"}
    host.ok("format", str(128 * 1024))
    fill(host, files)
    host.play("walk", "--map", "map.bin", "--route", "route.csv", "--seed", 7, "--calculate", 2000,
              events=[*heard, (at(late), "start"), (at(late + 4) + 600_000, "finish")])
    assert sorted(by_hand) == sorted(rows(host)) and sum(",live," in row for row in by_hand) == 3


def test_a_weak_battery_waits_for_the_disk_to_go(host):
    events = [(S, "connect"), (2 * S, "battery 3400"), (3 * S, "eject"), *tap(5 * S, "middle")]
    assert [screen.split("|")[0] for screen in screens(host, events)] == [
        "USB DISK", "USB DISK", "DISK REMOVED", "DISK REMOVED", "BATTERY"]


def test_a_broken_flash(host, copy):
    broken = [(S, "connect"), (2 * S, "break"), copy(3 * S, "a.txt", b"a")]
    assert last(host, [*broken, (9 * S, "look")]) == "USB DISK|3.90V|NOT SAVED|the memory has|failed|-|-|-"
    assert last(host, [*broken, (4 * S, "eject")]) == "DISK REMOVED|3.90V|NOT SAVED|the memory has|failed|-|ok|-"
    no_disk = last(host, [(S, "break"), (2 * S, "connect")])
    assert no_disk == "NO DISK|3.90V|MEMORY FAILED|switch the receiver|off and on again|-|ok|-"


def test_kept_files_do_not_look_the_same(host, copy):
    """Changed recordings with names that are shortened alike."""
    names = [f"scan-2025-{place}-of-the-garden.csv" for place in ("north", "south")] + ["scan-3.csv", "scan-4.csv"]
    fill(host, {name: SCAN for name in names})
    events = [(S, "connect"), *(copy(2 * S + i, name, b"changed") for i, name in enumerate(names)), (3 * S, "eject")]
    title, _, saved, *kept, _, _, _ = last(host, events).split("|")
    assert (title, saved, kept[-1]) == ("DISK REMOVED", "SAVED", "and 2 more")
    assert kept[0] == kept[2] == "kept" and kept[1] != kept[3] and all(len(text) <= 18 for text in kept)


@pytest.mark.parametrize("events", [[(2 * S, "delete a")], [(S, "connect"), (2 * S, "delete a")],
                                    [(S, "connect"), (2 * S, "copy a /missing")], [(S, "copy a")]])
def test_what_the_computer_cannot_do(host, events):
    shown = host.run("receiver", data="".join(f"{time} {event}\n" for time, event in events).encode())
    assert shown.returncode == 1 and re.search(rb"^error: ", shown.stdout, re.M)
    assert shown.stdout.decode().startswith(f"0 screen {MAIN}\n")
