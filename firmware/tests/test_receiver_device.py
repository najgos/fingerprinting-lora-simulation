"""The receiver as a whole device: its radio chip, its display, its buttons and its battery, as seen from outside.

The stations are those of test_scan.py, or of test_transmitter.py for the shortest period. Times are in us from the
power-up. What the bytes to the radio chip and to the display mean stands in the data sheets of the SX1262 and ST7789.
"""
import concurrent.futures
import subprocess

import numpy as np
import pytest
from conftest import Host, fill
from draw_screens import SESSIONS
from PIL import Image
from test_plan import PLAN, larger_plan
from test_receiver import FIRST, MAIN, tap
from test_receiver_walks import finish
from test_scan import at, frame, frames
from test_transmitter import FAST, others, place, times
from test_walk import ROUTE, rows, site_map

S = 1_000_000
OPENED = tap(S, "middle", "middle")  # from the main menu to the first measurement
SCAN_BEFORE = "SCAN|3.90V|example|site 32a93ba7|nodes 6|left 24|room for all|back|start|-"
EMPTY = "|0.00V|||"
NOBODY = 0  # is silent


def play_on(host, folder, events, *options, code=0):
    """[(time, word, screen)] and the lines of the log as (time, words)."""
    log = folder / "chips.txt"
    shown = host.play("receiver", *options, "--chips", log, events=events, code=code)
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
                    self.dots[y0:y1 + 1, x0:x1 + 1] = np.frombuffer(values, ">u2").reshape(y1 + 1 - y0, x1 + 1 - x0)

    def picture(self):
        """What the person sees, with 8 bits for each color. The display has 240 of the 320 rows."""
        dots = self.dots[80:]
        assert self.settings[0x36] == b"\xc0"  # counted from the end in both directions, colors as they are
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


def test_the_display_is_set_up(play):
    _, log = play({}, [(S, "look")])
    (reset, *_), (free, *_) = [line for line in log if line[1:3] == ("pin", "6")]
    first = next(t for t, word, *_ in log if word == "command")
    assert free - reset >= 10 and first - free >= 5000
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


def test_every_frame_is_recorded_while_the_flash_is_busy(play, host):
    """At the shortest period, with a flash that is slow at everything."""
    plan = FAST.replace(b"#frames,2", b"#frames,40")
    cycles = range(100)
    events = [*others(cycles, NOBODY), *OPENED, *tap(2 * S, "middle"), (place(100, 1), "look")]
    play({"plan.csv": plan}, events, "--erase", 45, "--program", 1)
    assert sum(b",-60.0,10.0" in line for line in host.files()["scan-001.csv"].splitlines()) == 40 * 4


# --- buttons, battery, pins ------------------------------------------------------------------------------------------

def test_a_bouncing_button_is_one_press(play):
    bouncing = [(S + t, f"{level} down") for t, level in
                ((0, "low"), (300, "high"), (900, "low"), (2000, "high"), (2100, "low"), (80_000, "high"),
                 (80_400, "low"), (81_000, "high"))]
    shown, _ = play({}, bouncing)
    assert len(shown) == 2 and "[Refresh walk]" in shown[1][2]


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


def test_a_power_cut(play):
    shown, log = play({"plan.csv": PLAN}, [*OPENED, (2 * S, "off"), (3 * S, "look")], code=3)
    assert FIRST in screens(shown) and not looks(shown) and log[-1][0] <= 2 * S
