"""The receiver as a whole device: its radio chip, its display, its buttons and its battery, as seen from outside.

The stations are those of test_scan.py, or of test_transmitter.py for the shortest period. Times are in us from the
power-up. What the bytes to the radio chip and to the display mean stands in the data sheets of the SX1262 and ST7789.
"""
import concurrent.futures
import re
import subprocess

import numpy as np
import pytest
from conftest import CLOCK_MV, SCAN, SCREEN_ROTATION, Host, answers, fill, putting, request
from draw_screens import SESSIONS
from PIL import Image
from test_plan import PLAN, larger_plan
from test_receiver import FIRST, MAIN, RADIO_FAILED, tap
from test_receiver_walks import finish
from test_scan import at, frame, frames
from test_transmitter import FAST, others, place, times
from test_walk import ROUTE, rows, site_map

S = 1_000_000
OPENED = tap(S, "middle", "middle")  # from the main menu to the first measurement
SCAN_BEFORE = "SCAN|3.90V|example|site 32a93ba7|nodes 6|left 24|room for all|back|start|-"
EMPTY = "|0.00V|||"
NOBODY = 0  # is silent


def play_on(host, folder, events, *options, code=0, device="receiver"):
    """[(time, word, screen)] and the lines of the log as (time, words)."""
    log = folder / "chips.txt"
    shown = host.play(device, *options, "--chips", log, events=events, code=code)
    lines = [line.split(" ") for line in log.read_text().splitlines()]
    return [(time, *what.split(" ", 1)) for time, what in shown], [(int(t), *rest) for t, *rest in lines]


@pytest.fixture
def play(host, tmp_path):
    def play(files, events, *options, **more):
        fill(host, files)
        return play_on(host, tmp_path, events, *options, **more)
    return play


def screens(shown):
    return [screen for _, word, screen in shown if word == "screen" and not screen.startswith("READING|")]


def looks(shown):
    return [screen for _, word, screen in shown if word == "look"]


class Panel:
    """The display, by the bytes it gets. `dots`: its memory, 240 x 320 dots."""

    def __init__(self, log):
        self.log = [(t, word, bytes.fromhex(rest[0])) for t, word, *rest in log if word in ("command", "data")]
        self.dots = np.zeros((320, 240), "<u2")
        self.settings, self.next = {}, 0

    def go_on_to(self, time):
        while self.next < len(self.log) and self.log[self.next][0] <= time:
            _, word, values = self.log[self.next]
            self.next += 1
            if word == "command":
                (self.command,) = values
                self.settings[self.command] = b""
            else:
                self.settings[self.command] += values
                if self.command == 0x2C:
                    (x0, x1), (y0, y1) = (np.frombuffer(self.settings[c], ">u2") for c in (0x2A, 0x2B))
                    self.addressed()[y0:y1 + 1, x0:x1 + 1] = np.frombuffer(values, ">u2").reshape(
                        y1 + 1 - y0, x1 + 1 - x0)

    def addressed(self):
        """The memory as the program counts its dots now."""
        order, = self.settings[0x36]
        assert not order & 0x08  # red and blue are not exchanged
        dots = self.dots[::-1] if order & 0x80 else self.dots
        dots = dots[:, ::-1] if order & 0x40 else dots
        return dots.T if order & 0x20 else dots

    def picture(self, rotation=SCREEN_ROTATION):
        """What the person sees, with 8 bits for each color. The display has 240 of the 320 rows, and hangs upside down
        in its memory. The picture is turned to the right `rotation` times, and the person turns the display back."""
        dots = np.rot90(self.dots[:240][::-1, ::-1], rotation)
        red, green, blue = dots >> 11, dots >> 5 & 63, dots & 31
        return np.dstack([red << 3 | red >> 2, green << 2 | green >> 4, blue << 3 | blue >> 2]).astype(np.uint8)


# --- the display -----------------------------------------------------------------------------------------------------

def test_the_first_screen(play):
    shown, log = play({}, [(0, "battery 3810"), (0, "low down"), (10_000, "look"), (900_000, "look"),
                           (S, "high down"), *tap(2 * S, "down")])
    menu = MAIN.replace("3.90V", "3.81V")
    empty, first, second = shown[0], shown[1], shown[-1]
    assert empty == (10_000, "look", EMPTY)
    assert first[0] < 400_000 and first[1:] == ("screen", menu) and looks(shown)[1] == menu
    assert second[2].startswith("RECEIVER|3.81V|Scan|[Refresh walk]|")
    assert len(shown) == 4  # the button that was held from the beginning is no press


def test_the_first_screen_with_a_flash_full_of_files(host, tmp_path):
    """`READING`, with the voltage of the battery, until the free room is known. A press in between is none."""
    host.ok("format", str(1 << 20))
    fill(host, {f"scan-{n:03d}.csv": SCAN + bytes(100_000) for n in range(1, 7)})
    shown, _ = play_on(host, tmp_path, [(0, "battery 3810"), *tap(S, "down"), (20 * S, "look")], "--read", 5)
    (first, _, reading), (then, _, menu), _ = shown
    assert first < S and reading == "READING|3.81V|reading the files|-|-|-"
    assert then > S + 100_000 and menu == looks(shown)[0] and menu.startswith("RECEIVER|3.81V|[Scan]|")


def test_the_display_is_set_up(play):
    _, log = play({}, [(S, "look")])
    (reset, *_), (free, *_) = [line for line in log if line[1:3] == ("pin", "6")]
    first = next(t for t, word, *_ in log if word == "command")
    assert free - reset >= 10 and first - free >= 5000
    bus = next(n for n, line in enumerate(log) if line[1:3] == ("bus", "screen"))
    risen = next(n for n, line in enumerate(log) if line[1:4] == ("pin", "6", "1"))
    assert bus < risen and log[bus][4] == "3", "without CS every edge of the clock counts"
    panel = Panel(log)
    panel.go_on_to(S)
    assert {0x11, 0x21, 0x29} <= panel.settings.keys() and panel.settings[0x3A] == b"\x55"
    buses = [rest for _, word, which, *rest in log if (word, which) == ("bus", "screen")]
    assert buses[-1] == ["40000000", "3", "44", "43"]


def later(time):
    """The first second of a session of draw_screens.py begins only when the display is ready."""
    return time if time >= S else (S + time) // 2


@pytest.mark.parametrize("number", [n for n, session in enumerate(SESSIONS) if session.megabytes == 1])
def test_the_display_shows_every_kind_of_screen(fwhost, tmp_path, number):
    """The same pictures as without the chips, dot by dot, and from one to the next only a part is sent."""
    session = SESSIONS[number]
    # a voltage from the beginning on: a later one takes some seconds to count
    events = [(0 if what.startswith("battery") else later(t), what) for t, what in session.events]
    for time, (name, content) in session.copies.items():
        (tmp_path / f"{time}.copy").write_bytes(content)
        events.append((time, f"copy {name} {tmp_path}/{time}.copy"))
    events += [(later(time), f"shot {name}") for name, (time, _) in session.shots.items()]
    pictures = []
    for folder in ("plain", "chips"):
        (tmp_path / folder).mkdir()
        host = Host(fwhost, tmp_path / folder / "flash.bin")
        host.ok("format", str(1 << 20))
        fill(host, session.files)
        options = *session.options, "--shots", tmp_path / folder
        if folder == "plain":
            host.play("receiver", *options, events=events)
        else:
            _, log = play_on(host, tmp_path / folder, events, *options)
        pictures.append({name: np.array(Image.open(tmp_path / folder / f"{name}.ppm")) for name in session.shots})
    plain, chips = pictures
    panel = Panel(log)
    for name, (time, _) in sorted(session.shots.items(), key=lambda item: item[1]):
        panel.go_on_to(later(time))
        assert (panel.picture() == chips[name]).all(), name
        if name not in ("saving", "reading"):  # they come some milliseconds later on the display
            assert (plain[name] == chips[name]).all(), name


def test_only_what_has_changed_is_sent(play):
    """One step in the main menu: two lines of text and their bars, about a fifth of the display."""
    _, log = play({}, tap(S, "down"))
    sent = [len(rest[0]) // 2 for t, word, *rest in log if word == "data" and t >= S]
    assert 5_000 < sum(sent) < 240 * 240 * 2 / 4


def test_a_walk_at_the_shortest_period_leaves_the_bus_free(play):
    """The stations of other places are heard with other signals every time, so each frame changes the screen."""
    files = {"plan.csv": FAST, "map.bin": site_map(period=207, frequency=869_525_000, bandwidth=250_000)}
    heard = [(t, what.replace("120 40", f"{80 + i % 50} 40")) for i, (t, what) in
             enumerate(others(range(140), NOBODY))]
    events = [*tap(S, "down", "down", "middle"), *tap(2 * S, "middle"), *heard]
    shown, log = play(files, events)
    since, until = 5 * S, 25 * S
    sent = sum(len(rest[0]) // 2 for t, word, *rest in log if word in ("command", "data") and since <= t < until)
    assert sent * 8 / 40e6 < 0.1 * (until - since) / S
    assert sum(since <= t < until for t, *_ in shown) > 15 * 20


def test_a_press_while_the_screen_is_drawn(play):
    """The second press comes 2 ms after the first, before the new screen is whole: it counts for the old one."""
    events = [(S, "low down"), (S + 2000, "low up"), (S + 100_000, "high down"), (S + 100_000, "high up")]
    shown, log = play({}, events)
    assert screens(shown)[-1] == MAIN
    assert all(t <= S + 40_000 for t, *_ in shown)
    assert min(t for t, word, *_ in log if word == "command" and t >= S) < S + 1000


def test_a_screen_that_comes_while_another_one_is_drawn(play):
    """The one that is being drawn becomes whole first, then the new one, dot by dot as when nothing hurries."""
    def pictures(events):
        shown, log = play({}, events)
        panel, found = Panel(log), []
        for time, _, screen in shown:
            panel.go_on_to(time)
            found.append((screen, panel.picture()))
        return found
    calm = dict(pictures(tap(S, "down")) + pictures(tap(S, "middle")))
    for later in range(100, 3_900, 200):  # so long it takes to draw the first one
        _, first, second = pictures([(S, "low down"), (S + later, "low middle"), (S + 100_000, "high middle")])
        assert "[Refresh walk]" in first[0] and "NO PLAN" in second[0]
        assert all((picture == calm[screen]).all() for screen, picture in (first, second)), later


def test_screens_in_quick_succession(host, play):
    """A long press goes through 40,000 nodes ever faster: the display keeps up, and ends with the last screen."""
    host.ok("format", str(4096 * 1024))
    to_repeat = [*OPENED, *tap(2 * S, "down"), *tap(3 * S, "down", "down", "middle")]
    shown, _ = play({"plan.csv": larger_plan(40_000)}, [*to_repeat, (4 * S, "low down"), (43 * S, "look"),
                                                        (44 * S, "high down")])
    assert looks(shown)[0].split("|")[2:4] == ["node 40000", "direction 4"]
    assert len(shown) > 300


# --- the radio -------------------------------------------------------------------------------------------------------

def listening(log):
    """Every begin of listening: (time, frequency in kHz, spreading factor, code of the bandwidth)."""
    found, now = [], {}
    for t, word, *rest in log:
        if word != "radio":
            continue
        command, *values = bytes.fromhex(rest[0])
        now[command] = values
        if command == 0x82:
            assert values == [255, 255, 255]  # without end
            found.append((t, round(int.from_bytes(now[0x86][:4]) * 32e3 / 2**25), *now[0x8B][:2]))
    return found


def test_it_listens_as_the_plan_says_until_the_scan_is_left(play):
    """In the main menu it does not listen, and the next plan has other settings."""
    files = {"a.csv": PLAN, "b.csv": FAST.replace(b"32a93ba7", b"11111111")}
    shown, log = play(files, [(900_000, "look"), *tap(S, "middle", "middle"), *tap(3 * S, "up"), (4 * S, "look"),
                              *tap(5 * S, "middle", "down", "middle"), (8 * S, "look")])
    _, menu, scan = looks(shown)
    assert menu.startswith("RECEIVER|") and "site 11111111" in scan
    (first, *one), (second, *other) = listening(log)
    assert 1.2 * S < first < 1.3 * S and one == [868_100, 7, 4]  # 125 kHz
    assert 5.4 * S < second < 5.5 * S and other == [869_525, 7, 5]  # 250 kHz
    assert any(first + S < t < second for t in times(log, "80"))  # standby


def test_a_walk_listens_as_its_map_says(play):
    files = {"map.bin": site_map(sf=9, bandwidth=500_000, payload=20, frequency=863_000_000)}
    _, log = play(files, tap(S, "down", "down", "middle"))
    (_, *settings), = listening(log)
    assert settings == [863_000, 9, 6]  # 500 kHz


def test_only_frames_with_the_right_settings_from_their_begin_on(play):
    """The scan opens in the middle of a frame: that one is lost, the next one counts."""
    opened = tap(S, "middle")
    heard = [(S + 60_000, frame(0, 1)[1]), (S + 200_000, frame(0, 2)[1])]
    shown, log = play({"plan.csv": PLAN}, [*opened, *tap(S + 300_000, "middle"), *heard])
    begun = listening(log)[0][0]
    assert S + 60_000 - 41_216 < begun < S + 200_000 - 41_216
    assert "|1 silent|2 -60|" in screens(shown)[-1]


@pytest.mark.parametrize("off", [0, 5_000, 200_000, 3 * S])
def test_a_dead_radio(play, host, off):
    """Told in the main menu, where nobody listens. A scan goes on without it, and later hears the stations."""
    measured = [*tap(at(4), "middle"), *frames(range(14))]
    back = at(9)
    shown, log = play({"plan.csv": PLAN}, [(off, "radio off"), *tap(off + 7 * S, "middle"),
                                           *tap(off + 8 * S, "middle", "middle"), *measured, (at(7, 0.9), "look"),
                                           (back, "radio on"), (at(13), "look")])
    told = [t for t, _, screen in shown if screen == RADIO_FAILED]
    assert len(told) == 1 and off < told[0] < off + 5 * S
    nothing, heard = looks(shown)
    assert "node 1|direction 2|" in nothing and "1 silent|2 silent|3 silent|4 silent" in nothing
    assert "1 -60|2 -60|3 -60|4 -60" in heard
    assert host.files()["scan-001.csv"].count(b"\n1,1,") == 2  # the two cycles, without a frame
    assert back < next(t for t, *_ in listening(log) if t > back) < back + 1.2 * S


def test_a_radio_that_fails_in_a_measurement(play):
    """The screen of the measurement stays, and `ok` leads back to the scan."""
    begun = [*OPENED, *frames(range(8)), *tap(at(0), "middle"), (at(1), "radio off")]
    shown, _ = play({"plan.csv": PLAN}, [*begun, *tap(at(4), "middle")])
    failed = [t for t, _, screen in shown if screen == RADIO_FAILED]
    assert len(failed) == 1 and at(3, 0) - 100_000 < failed[0] < at(3, 0) + 100_000
    assert screens(shown)[-1].startswith("SCAN|3.90V|node 1|direction 2|")
    shown, _ = play({"plan.csv": PLAN}, [*begun, (at(2), "radio on"), (at(4), "look")])
    assert RADIO_FAILED not in screens(shown)  # it was over before the person could be told


@pytest.mark.parametrize("menu", [False, True])
def test_a_radio_that_restarts_is_no_failure(play, menu):
    """At any moment, also while it is being set up again. It listens again with all its settings."""
    times_of_restart = [2 * S + i * 1_234_567 for i in range(20)]
    times_of_restart += [t + d for t in times_of_restart[:10] for d in (1_001_000, 1_009_000)]
    shown, log = play({"plan.csv": PLAN}, [*([] if menu else OPENED), *((t, "radio restart") for t in times_of_restart),
                                           *((40 * S + t, what) for t, what in frames(range(3))),
                                           (40 * S + at(2), "look")])
    assert RADIO_FAILED not in screens(shown)
    if menu:
        assert listening(log) == []
    else:
        assert "1 -60|2 -60|3 -60|4 -60" in looks(shown)[0]
        assert {tuple(settings) for _, *settings in listening(log)} == {(868_100, 7, 4)}


def test_a_second_failure_is_told_too(play):
    """The radio comes back just after the scan was left, when nobody listens."""
    first = [*tap(S, "middle"), (2 * S, "radio off"), *tap(6 * S, "middle"), *tap(8 * S, "up")]
    shown, _ = play({"plan.csv": PLAN}, [*first, (8 * S + 300_000, "radio on"), (15 * S, "radio off"),
                                         (20 * S, "look")])
    assert screens(shown).count(RADIO_FAILED) == 2 and looks(shown) == [RADIO_FAILED]


def test_an_oscillator_that_stands_still(play):
    """In the main menu nobody needs it. Told soon after the scan has opened, and later it hears the stations."""
    events = [(0, f"clock {CLOCK_MV + 1}"), *tap(20 * S, "middle"), *tap(40 * S, "middle", "middle"),
              (50 * S, f"clock {CLOCK_MV}"), *((60 * S + t, what) for t, what in frames(range(3))),
              (60 * S + at(2), "look")]
    shown, _ = play({"plan.csv": PLAN}, events)
    told = [t for t, _, screen in shown if screen == RADIO_FAILED]
    assert len(told) == 1 and 20 * S < told[0] < 23 * S
    assert "1 -60|2 -60|3 -60|4 -60" in looks(shown)[0]


# --- files through the serial port -----------------------------------------------------------------------------------

def lines_at(time, requests, step=30_000):
    return [(time + i * step, f"serial {request(*one).hex()}") for i, one in enumerate(requests)]


def said(shown):
    """The last answer to each request, and the latest time of all."""
    found = answers([(t, f"{word} {rest}") for t, word, rest in shown])
    return {number: answer for number, (_, answer) in found.items()}, max(t for t, _ in found.values())


def free(screen):
    return next(float(line.split(" ")[1]) for line in screen.split("|") if line.startswith("free "))


def test_files_count_as_soon_as_they_are_there(play, host):
    """The free space changes under the hand, and the chosen line does not."""
    host.ok("format", str(1 << 20))
    big = bytes(200_000)
    parts = putting(1, "big.bin", big)
    done = 2 * S + len(parts) * 30_000
    shown, _ = play({"old.csv": PLAN}, [*tap(S, "down"), *lines_at(2 * S, [*parts, (100, "delete old.csv")]),
                                        (done, "look"), *lines_at(done + S, [(101, "delete big.bin")]),
                                        (done + 1_200_000, "look"), *lines_at(done + 2 * S, putting(
                                            102, "new.csv", PLAN.replace(b"example", b"garden"))),
                                        *tap(done + 3 * S, "up", "middle")], "--erase", 1)
    (before, _, after, again) = [screen for screen in screens(shown) if screen.startswith("RECEIVER|")][:1] * 2 + looks(
        shown)
    assert "[Refresh walk]" in after and "[Refresh walk]" in again
    assert round(free(before) - free(after), 1) == 0.2 and free(again) == free(before)
    answered, _ = said(shown)
    assert {answered[n] for n in range(1, len(parts))} == {"go"}
    assert answered[len(parts)] == answered[100] == answered[101] == "done"
    assert screens(shown)[-1].startswith("SCAN|3.90V|garden|") and set(host.files()) == {"new.csv", "scan-001.csv"}


@pytest.mark.parametrize("opened, title", [
    (tap(S, "middle"), "SCAN"), (OPENED, "SCAN"), ([*OPENED, *tap(3 * S, "down")], "SCAN MENU"),
    (tap(S, "down", "middle"), "REFRESH WALK"), (tap(S, "down", "down", "down", "middle"), "INFORMATION"),
    ([*tap(S, "down", "middle"), *frames(range(5)), *tap(at(0), "middle")], "REFRESH")])
def test_outside_the_main_menu_files_are_only_read(play, host, opened, title):
    """A file that was on its way when the scan opened is given up, and comes whole at the second attempt."""
    files = {"plan.csv": PLAN, "scan-007.csv": SCAN}
    first, *rest = putting(1, "a.txt", b"a" * 5000)
    asked = [*rest, (10, "delete plan.csv"), (11, "put 1 e8b7be43 b.txt"), (12, "list 0"), (13, "read 0 scan-007.csv")]
    shown, _ = play(files, [*lines_at(500_000, [first]), *opened, *lines_at(at(2), asked), (at(3), "look")])
    answered, _ = said(shown)
    assert answered[1] == "go" and answered[2].startswith("restart ")
    for number in (10, 11):
        assert answered[number].startswith("error ") and "main menu" in answered[number]
    assert answered[12].startswith("data ") and answered[13].startswith("data ")
    assert looks(shown)[0].startswith(f"{title}|")
    found = host.files()
    assert {name: found[name] for name in files} == files and not {"a.txt", "b.txt"} & set(found)


def test_the_port_after_a_scan(play, host):
    """It is open again as soon as the main menu is there."""
    left = [*OPENED, *tap(3 * S, "down"), *tap(4 * S, "down", "down", "down", "middle", "down")]
    shown, _ = play({"plan.csv": PLAN}, [*left, *lines_at(6 * S, putting(1, "a.txt", b"a")), (7 * S, "look")])
    assert said(shown)[0][3] == "done" and host.files()["a.txt"] == b"a"


def test_the_port_while_the_disk_is_there(play, host, tmp_path):
    """The disk is saved and goes first. The free space on the main menu is that after both."""
    host.ok("format", str(1 << 20))
    (tmp_path / "disk").write_bytes(bytes(150_000))
    disk = [(S, "connect"), (2 * S, f"copy disk.bin {tmp_path / 'disk'}")]
    requests = putting(1, "port.bin", bytes(150_000))
    shown, _ = play({}, [*disk, *lines_at(2 * S + 100_000, requests), (5 * S, "look")])
    answered, _ = said(shown)
    assert answered[1].startswith("error ") and looks(shown)[0].startswith("USB DISK|")  # still copying
    (tmp_path / "disk").write_bytes(bytes(150_000))
    host.ok("format", str(1 << 20))
    shown, _ = play({}, [*disk, *lines_at(3 * S, requests), (6 * S, "look"), *tap(7 * S, "middle"), (8 * S, "look")])
    assert said(shown)[0][len(requests)] == "done"
    saved, menu = looks(shown)
    assert saved == "DISK REMOVED|3.90V|SAVED|-|ok|-"
    assert round(free(next(s for s in screens(shown) if s.startswith("RECEIVER|"))) - free(menu), 1) == 0.3
    assert set(host.files()) == {"disk.bin", "port.bin"}


def test_a_button_while_a_file_is_written(play):
    """With a slow flash: the press is not lost, and the answers come one after the other."""
    parts = putting(1, "a.txt", bytes(60_000))
    events = [*lines_at(S, parts), *tap(S + 200_000, "down"), (20 * S, "look")]
    shown, _ = play({}, events, "--erase", 45, "--program", 1)
    assert said(shown)[0][len(parts)] == "done" and "[Refresh walk]" in looks(shown)[0]


def test_a_press_while_the_flash_waits_for_the_display(play, host):
    """The last of three operations of 60 ms lets the display finish first. A press then does not lie there unseen."""
    host.ok("format", str(1 << 20))
    *before, end = putting(1, "a.txt", bytes(9_000))
    for pressed in range(5 * S + 121_000, 5 * S + 128_000, 1_000):
        shown, _ = play({}, [*lines_at(S, before), *tap(5 * S, "down"), *lines_at(5 * S + 2_000, [end]),
                             *tap(pressed, "middle")], "--program", 60)
        assert next(t for t, _, screen in shown if t > pressed and "NO PLAN" in screen) < pressed + 100_000


# --- the recordings --------------------------------------------------------------------------------------------------

def test_a_scan_gives_the_recording_of_the_command(host, tmp_path):
    heard = [frame(c, s, rssi=90 + 7 * (c * s % 11)) for c in range(16) for s in (1, 2, 3, 4) if (c, s) != (4, 2)]
    heard += frames([16], word="damaged")
    fill(host, {"plan.csv": PLAN})
    presses = [event for c in (1, 4, 7, 10) for event in tap(at(c), "middle")]
    options = "--ppm", 40, "--erase", 45, "--program", 1
    shown, _ = play_on(host, tmp_path, [*OPENED, *heard, *presses, (at(17), "look")], *options)
    assert SCAN_BEFORE in screens(shown)
    recorded = host.files()["scan-001.csv"]
    assert recorded.count(b"\n") > 25
    host.ok("format", str(128 * 1024))
    fill(host, {"plan.csv": PLAN})
    host.play("scan", "plan.csv", *options, events=[*heard, *((at(c), "start") for c in (1, 4, 7, 10)),
                                                    (at(17), "finish")])
    assert recorded == host.files()["scan-001.csv"]


def test_a_walk_gives_the_recording_of_the_command(host, tmp_path):
    files = {"plan.csv": PLAN, "map.bin": site_map(), "route.csv": ROUTE}
    options = "--seed", 5, "--erase", 45, "--calculate", 1500
    heard = [frame(c, s, rssi=90 + 7 * (c * s % 11)) for c in range(10) for s in (1, 2, 3, 4) if (c, s) != (4, 2)]
    fill(host, files)
    play_on(host, tmp_path, [*tap(S, "down", "down", "middle"), *heard, *tap(at(0), "middle"), *tap(at(2), "middle"),
                             *tap(at(4), "middle"), *finish(at(7))], *options)
    recorded = rows(host)
    assert len(recorded) > 25
    host.ok("format", str(128 * 1024))
    fill(host, files)
    host.play("walk", "--map", "map.bin", "--plan", "plan.csv", "--route", "route.csv", *options,
              events=[*heard, (at(0), "start"), (at(2), "next"), (at(4), "next"), (at(7) + 800_000, "finish")])
    assert sorted(recorded) == sorted(rows(host))


def test_the_display_goes_on_while_files_are_written(play):
    """`SAVING` is there before the walk is saved."""
    events = [*tap(S, "down", "middle"), *frames(range(6)), *tap(at(0), "middle"), *finish(at(4), 0)]
    shown, _ = play({"plan.csv": PLAN}, events, "--erase", 400)
    saving, saved = screens(shown)[-2:]
    assert "SAVING" in saving and "SAVED" in saved


def test_the_display_goes_on_while_files_are_read(host, tmp_path):
    """A flash full of files is read for seconds after a computer has come and after its eject. The display does not
    show for long what was before."""
    host.ok("format", str(1 << 20))
    fill(host, {f"scan-{n:03d}.csv": SCAN + bytes(100_000) for n in range(1, 7)})
    shown, _ = play_on(host, tmp_path, [(2 * S, "connect"), (20 * S, "eject"), (40 * S, "look")], "--read", 1)
    seen = [(t, re.search("RECEIVER|READING|copy your files|SAVING|SAVED", screen)[0]) for t, word, screen in shown
            if word == "screen"]
    when, words = zip(*seen, strict=True)
    assert words == ("RECEIVER", "READING", "copy your files", "SAVING", "SAVED")
    _, reading, there, saving, saved = when
    assert reading < 2 * S + 200_000 and saving < 20 * S + 200_000
    assert there - reading > S and saved - saving > S  # it takes long, or this would say nothing


def test_every_frame_is_recorded_while_the_flash_is_busy(play, host):
    """At the shortest period, with a flash that is slow at everything."""
    plan = FAST.replace(b"#frames,2", b"#frames,40")
    cycles = range(100)
    events = [*others(cycles, NOBODY), *OPENED, *tap(2 * S, "middle"), (place(100, 1), "look")]
    play({"plan.csv": plan}, events, "--erase", 45, "--program", 1)
    assert sum(b",-60.0,10.0" in line for line in host.files()["scan-001.csv"].splitlines()) == 40 * 4


def test_every_frame_is_recorded_while_files_are_read(play, host):
    """Reading is so slow that it takes 6 s to open the scan. The radio goes on meanwhile."""
    plan = FAST.replace(b"#frames,2", b"#frames,40")
    events = [*others(range(120), NOBODY), *tap(S, "middle"), *tap(8 * S, "middle"), *tap(11 * S, "middle"),
              (place(120, 1), "look")]
    host.ok("format", str(1 << 20))
    play({"plan.csv": plan, "big.bin": bytes(700_000)}, events, "--read", 4)
    assert sum(b",-60.0,10.0" in line for line in host.files()["scan-001.csv"].splitlines()) == 40 * 4


# --- buttons, battery, pins ------------------------------------------------------------------------------------------

def test_a_bouncing_button_is_one_press(play):
    bouncing = [(S + t, f"{level} down") for t, level in
                ((0, "low"), (300, "high"), (900, "low"), (2000, "high"), (2100, "low"), (80_000, "high"),
                 (80_400, "low"), (81_000, "high"))]
    shown, _ = play({}, bouncing)
    assert len(shown) == 2 and "[Refresh walk]" in shown[1][2]


def test_a_button_that_bounces_without_end_while_the_flash_is_erased(play):
    """More changes than there is room for: the last one still counts, so the button is known to be held or not."""
    parts = putting(1, "a.txt", bytes(9_000))
    pressed = S + 400_000
    for changes, chosen in ((60, "[Refresh walk]"), (61, "[Information]")):
        bouncing = [(pressed + i * 3_000, f"{('low', 'high')[i % 2]} down") for i in range(changes)]
        shown, _ = play({}, [*lines_at(S, parts), *bouncing, (6 * S, "look")], "--erase", 400)
        assert chosen in looks(shown)[0]


def test_the_battery(play):
    """A short dip is none, a jitter does not flicker, and a weak battery is told."""
    dip = [(5 * S, "battery 3300"), (5 * S + 100_000, "battery 3900")]
    jitter = [(10 * S + i * 500_000, f"battery {3900 + 10 * (i % 2)}") for i in range(20)]
    shown, _ = play({}, [*dip, *jitter, (30 * S, "battery 3700"), (40 * S, "look"), (41 * S, "battery 3420"),
                         (101 * S, "look")])
    good, weak = looks(shown)
    assert good.startswith("RECEIVER|3.70V|")
    assert weak == "BATTERY|3.42V|BATTERY WEAK|receiver 3.42V|charge soon|-|ok|-"
    assert len([t for t, *_ in shown if t < 30 * S]) <= 3


@pytest.mark.parametrize("dip", [100_000, 2 * S])
def test_a_dip_at_the_power_up_is_no_weak_battery(play, dip):
    """The first value is on the first screen, whatever it is. The only warning is kept for a battery that is weak."""
    shown, _ = play({}, [(0, "battery 3300"), (dip, "battery 3900"), (20 * S, "look"), (21 * S, "battery 3440"),
                         (60 * S, "look")])
    good, weak = looks(shown)
    assert good == MAIN and not [t for t, _, screen in shown if "WEAK" in screen and t < 20 * S]
    assert weak == "BATTERY|3.44V|BATTERY WEAK|receiver 3.44V|charge soon|-|ok|-"


@pytest.mark.parametrize("plan, period", [(PLAN, 4_122_000), (FAST, 207_000)])
@pytest.mark.parametrize("dip", [100_000, 900_000])
def test_a_dip_at_the_power_up_of_a_station_is_no_weak_battery(play, plan, period, dip):
    """The frames of a whole station reach the receiver. Its only warning is kept for a battery that is weak."""
    files = {"plan.csv": plan, "station.txt": b"1"}
    events = [(0, "battery 3300"), (dip, "battery 3900"), (30 * S, "battery 3440"), *others(range(10), 1, period),
              (60 * S, "off")]
    sent = [(t, text) for t, word, text in play(files, events, code=3, device="transmitter")[0] if word == "sent"]
    assert sent[0][0] < 5.5 * S  # so early that the first value has not been outweighed yet
    assert {int(raw[18:20], 16) for t, raw in sent if t < 30 * S} == {195}  # in steps of 20 mV
    heard = [(t, f"frame {raw} 120 40") for t, raw in sent]
    shown, _ = play(files, [*OPENED, *heard, (30 * S, "look"), (60 * S, "look")])
    good, weak = looks(shown)
    assert good.startswith("SCAN|") and "WEAK" not in good and "|1 -60|" in good
    assert "|BATTERY WEAK|station 1 3.44V|" in weak
    assert not [t for t, _, screen in shown if "WEAK" in screen and t < 30 * S]


@pytest.mark.parametrize("every", [90_000, 200_000, 500_000, 700_000])
def test_a_voltage_that_jitters_or_falls_does_not_flicker(play, every):
    """A new number at most every 5 s, never farther than 0.02 V from the middle."""
    rng = np.random.default_rng(every)
    noisy = [(t, f"battery {3795 + 20 * rng.integers(2)}") for t in range(0, 60 * S, every)]
    falling = [(60 * S + i * S, f"battery {3800 - 5 * i + 10 * (-1) ** i}") for i in range(40)]
    shown, _ = play({}, [*noisy, *falling])
    changes = [(t, float(screen.split("|")[1][:-1])) for t, _, screen in shown]
    assert min(b - a for (a, _), (b, _) in zip(changes, changes[1:], strict=False)) >= 5 * S
    assert all(abs(volt - 3.805) <= 0.026 for t, volt in changes if t < 60 * S)
    assert 3.6 <= changes[-1][1] <= 3.68


def test_a_button_held_at_the_power_up_bounces_when_it_is_let_go(play):
    shown, _ = play({}, [(0, "low down"), *((S + t, f"{level} down") for t, level in
                                          ((0, "high"), (300, "low"), (900, "high"))), (2 * S, "look")])
    assert looks(shown) == [MAIN]


def test_a_start_while_the_flash_is_slow(host, tmp_path):
    """The next cycle begins while the recording is made: the measurement takes the one after it, as in the command."""
    recorded = []
    pressed = at(1, 0) - 250_000
    opened = [*tap(S, "middle"), *tap(2_500_000, "middle")]
    heard = [frame(c, s, rssi=100 + 2 * c) for c in range(10) for s in (1, 2, 3, 4)]
    options = "--erase", 400
    for by_hand in (True, False):
        host.ok("format", str(128 * 1024))
        fill(host, {"plan.csv": PLAN})
        if by_hand:
            play_on(host, tmp_path, [*opened, *heard, *tap(pressed, "middle"), (at(8), "look")], *options)
        else:
            host.play("scan", "plan.csv", *options, events=[*heard, (pressed, "start"), (at(8), "finish")])
        recorded.append(host.files()["scan-001.csv"])
    assert recorded[0] == recorded[1] and b"\n1,1,1,1,-52.0," in recorded[0]  # cycle 2


def test_the_pins(play):
    _, log = play({"plan.csv": PLAN}, OPENED)
    inputs = {int(pin): pull for _, word, pin, *pull in log if word == "input"}
    assert all(inputs[pin] == ["pullup"] for pin in (2, 3, 4))
    outputs = {int(rest[0]) for _, word, *rest in log if word == "pin"}
    assert outputs == {5, 6, 38, 42}
    assert ["8000000", "0", "7", "8", "9", "41"] in [rest for _, word, _, *rest in log if word == "bus"]


# --- the command -----------------------------------------------------------------------------------------------------

def test_the_answer_comes_before_the_next_event(host, tmp_path):
    """Whoever sends the events can wait for each answer."""
    command = [host.program, "receiver", host.flash, "--chips", tmp_path / "chips.txt"]
    with subprocess.Popen(command, stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True) as process, \
            concurrent.futures.ThreadPoolExecutor(1) as reader:
        def look(time):
            process.stdin.write(f"{time} look\n")
            process.stdin.flush()
            while " look " not in (line := reader.submit(process.stdout.readline).result(timeout=20)):
                assert line
            return line.rstrip("\n").split(" ", 2)
        assert look(500_000) == ["500000", "look", MAIN]
        process.stdin.write(f"{S} low down\n")
        assert look(S + 1)[2] == MAIN  # the new screen is not there yet
        assert "[Refresh walk]" in look(S + 50_000)[2]
        process.stdin.close()
        assert process.wait(20) == 0


@pytest.mark.parametrize("options, events, problem", [
    ([], [(5, "low left")], "wrong event 5 low left"), ([], [(5, "shot a/b")], "wrong event 5 shot a/b"),
    ([], [(S, "shot a")], "the picture cannot be written: shot a"),
    ([], [(S, "copy a.txt b")], "no disk is visible for copy a.txt b"),
    (["--calculate", "x"], [], "wrong option of receiver"), (["--bad", "1"], [], "wrong option --bad 1")])
def test_what_the_command_refuses(host, tmp_path, options, events, problem):
    lines = "".join(f"{t} {what}\n" for t, what in events).encode()
    said = host.refused("receiver", *options, "--chips", tmp_path / "chips.txt", data=lines)
    assert said.splitlines()[-1] == f"error: {problem}"


def test_no_power_at_all(play):
    assert play({}, []) == ([], [])


def test_a_power_cut(play):
    shown, log = play({"plan.csv": PLAN}, [*OPENED, (2 * S, "off"), (3 * S, "look")], code=3)
    assert FIRST in screens(shown) and not looks(shown) and log[-1][0] <= 2 * S
