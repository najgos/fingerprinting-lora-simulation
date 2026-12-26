"""A whole station: its radio chip, its light, the USB disk and the serial port, as they are seen from outside.

The stations around it are made up here: cycle k begins at START + k periods. Times are in us from the power-up. What
the bytes to the radio chip mean stands in the data sheet of the SX1262.
"""
import base64
import concurrent.futures
import re
import zlib

import pytest
from conftest import CLOCK_MV, fill, putting, request
from test_plan import PLAN, larger_plan

S = 1_000_000
START = 700_000
AIR = 41_216 // 2  # a frame of SF 7 at 250 kHz: half of that at 125 kHz, see test_stations.py
P = 207_000        # the shortest period of the program
FAST = (PLAN.replace(b"868100000,7,125000,13.0", b"869525000,7,250000,14.0").replace(b"#period,4122", b"#period,207"))
SITE, OTHER_SITE = "32a93ba7", "00c0ffee"
OTHER = FAST.replace(b"32a93ba7", OTHER_SITE.encode()).replace(b"869525000,7", b"868300000,8").replace(b",207", b",412")


def place(cycle, station, period=P, start=START):
    """When the frame ends: the ends are a quarter of a period apart."""
    return start + cycle * period + (2 * station - 1) * period // 8


def content(cycle, station, site=SITE, battery=185):
    return f"{site}{station:02x}{500 + cycle:08x}{battery:02x}"


def others(cycles, me, period=P, start=START, site=SITE, word="frame"):
    """The three other stations in step."""
    return [(place(k, s, period, start), f"{word} {content(k, s, site)} 120 40")
            for k in cycles for s in (1, 2, 3, 4) if s != me]


@pytest.fixture
def station(host, tmp_path):
    """Plays a station and returns [(time, text)] and the lines of the log of its pins as (time, words)."""
    def play(files, events, *options, before=(), code=0):
        fill(host, files)
        log = tmp_path / "chips.txt"
        shown = host.play("transmitter", *options, "--chips", log, events=events, before=before, code=code)
        lines = [line.split(" ") for line in log.read_text().splitlines()]
        return shown, [(int(t), *rest) for t, *rest in lines]
    return play


@pytest.fixture
def copy(tmp_path):
    def event(time, name, data):
        path = tmp_path / f"{time}.copy"
        path.write_bytes(data)
        return time, f"copy {name} {path}"
    return event


def sent(shown):
    return [(t, text.removeprefix("sent ")) for t, text in shown if text.startswith("sent ")]


def when(shown, word):
    return [t for t, text in shown if text == word]


def is_in_step(shown, me, cycles, off=150, period=P, start=START, site=SITE, battery=185):
    """In each of these cycles there is one frame, the right one, at its place."""
    found = {raw: t for t, raw in sent(shown)}
    assert len(found) == len(sent(shown))
    errors = [found.get(content(k, me, site, battery), 0) - place(k, me, period, start) for k in cycles]
    assert all(abs(error) <= off for error in errors), errors
    return True


def blinks(log, since, until):
    """How long the light is dark and lit in this time, without the parts at the edges, in ms."""
    times = [t for t, word, *rest in log if word == "pin" and rest[0] == "48" and since <= t <= until]
    return [(b - a) // 1000 for a, b in zip(times, times[1:], strict=False)]


def commands(log, *codes):
    """The bytes of these commands to the radio chip."""
    return [bytes.fromhex(rest[0]) for _, word, *rest in log if word == "radio" and int(rest[0][:2], 16) in codes]


def times(log, code):
    """When this command was given to the radio chip."""
    return [t for t, word, *rest in log if word == "radio" and rest[0][:2] == code]


FILES = {"plan.csv": FAST, "station.txt": b"3\n"}


@pytest.mark.parametrize("delay, ppm", [(0, 0), (1000, 30), (300, -30)])
def test_it_sends_at_its_place(station, delay, ppm):
    shown, log = station(FILES, [(0, "battery 3700"), *others(range(60), 3), (place(60, 1), "off")],
                         "--send-delay", delay, "--ppm", ppm, code=3)
    first = next(k for k in range(60) if any(raw == content(k, 3) for _, raw in sent(shown)))
    assert first <= 8
    assert is_in_step(shown, 3, range(first, first + 2), off=1100)
    assert is_in_step(shown, 3, range(first + 2, 60), off=20)


def test_it_goes_on_while_files_are_saved(station, copy):
    big = bytes(range(256)) * 200
    end = place(100, 4)
    shown, log = station({**FILES, "old.txt": b"x" * 9000},
                         [(0, "battery 3700"), (S, "connect"), copy(3 * S, "big.txt", big), *others(range(100), 3),
                          (end, "off")], "--erase", 45, "--program", 1, code=3)
    assert is_in_step(shown, 3, range(10, 100))
    [saved] = when(shown, "saved")
    assert 8 * S + 13 * 45_000 < saved < 13 * S  # at least 13 blocks were erased, after 5 s without a write


def test_a_flash_that_takes_longer_than_a_pause(station, copy):
    """A turn may be left out then, but no frame is at a wrong place, although the chip overwrites frames."""
    shown, _ = station(FILES, [(0, "battery 3700"), (S, "connect"), copy(3 * S, "big.txt", b"b" * 40_000),
                               *others(range(150), 3), (place(150, 1), "off")], "--erase", 330, code=3)
    assert when(shown, "saved")
    during = [(t, raw) for t, raw in sent(shown) if t > 5 * S]
    assert len(during) > 90
    for t, raw in during:
        k = int(raw[10:18], 16) - 500
        assert raw == content(k, 3) and abs(t - place(k, 3)) <= 150


def test_saving_ends_also_when_no_pause_is_long_enough(station, copy):
    plan = FAST.replace(b"7,250000", b"7,500000").replace(b"#period,207", b"#period,60")
    shown, _ = station({**FILES, "plan.csv": plan},
                       [(0, "battery 3700"), (S, "connect"), copy(2 * S, "big.txt", b"b" * 30_000),
                        *others(range(400), 3, 60_000), (place(400, 1, 60_000), "off")], "--erase", 45, code=3)
    [saved] = when(shown, "saved")
    assert is_in_step(shown, 3, range(saved // 60_000, 400), period=60_000)


def test_new_files_count_when_they_are_saved(station, copy, host):
    later = 12 * S
    shown, log = station(FILES, [(0, "battery 3700"), *others(range(50), 3), (S, "connect"),
                                 copy(3 * S, "station.txt", b"2"), copy(3 * S + 1, "plan.csv", OTHER),
                                 *others(range(40), 2, 412_000, later, OTHER_SITE), (later + 40 * 412_000, "off")],
                         code=3)
    [saved] = when(shown, "saved")
    assert is_in_step(shown, 3, range(10, 35))
    assert not [raw for t, raw in sent(shown) if t > saved and raw.startswith(SITE)]
    assert is_in_step(shown, 2, range(12, 39), period=412_000, start=later, site=OTHER_SITE)
    assert host.files() == {"station.txt": b"2", "plan.csv": OTHER}
    # 869.525 and 868.3 MHz are so many steps of 32 MHz / 2 ** 25; SF, bandwidth, coding rate, optimisation
    assert [round(int.from_bytes(c[1:], "big") / 2 ** 20, 2) for c in commands(log, 0x86)] == [869.52, 868.3]
    assert commands(log, 0x8B)[-1] == bytes([0x8B, 8, 5, 1, 0])


def test_what_is_the_same_does_not_disturb_the_station(station, copy):
    """Another name and other nodes: nothing changes on the air."""
    plan = FAST.replace(b"example", b"garden").replace(b"6,0.0,10.0\n", b"")
    shown, log = station(FILES, [(0, "battery 3700"), *others(range(70), 3), (S, "connect"),
                                 copy(3 * S, "plan.csv", plan), (place(70, 1), "off")], code=3)
    assert when(shown, "saved") and is_in_step(shown, 3, range(10, 70))
    assert len(commands(log, 0x86)) == 1


def test_the_chip_is_set_up_as_a_whole_each_time(station, copy):
    _, log = station(FILES, [(S, "connect"), copy(2 * S, "plan.csv", OTHER), (9 * S, "off")], code=3)
    parts = " ".join("reset" if words[1:] == ("pin", "42", "0") else words[2] for words in log
                     if words[1] == "radio" or words[1:] == ("pin", "42", "0")).split("reset")
    used = [part for part in parts if "82ffffff" in part]
    assert len(used) == 2
    for part in used:
        supply = {1800: "9702", 3000: "9706"}[CLOCK_MV]
        for needed in (supply, "8a01", "9601", "9d01", "98d7db", "0d07401424", "0d08e738"):  # the last one: 140 mA
            assert f" {needed}" in part, needed
    assert not commands(log, 0x94, 0xC5, 0xD1, 0xD2)


def test_only_whole_frames_count(station):
    """Those of another cycle would pull the station away if it believed them."""
    wrong = others(range(10, 40), 3, start=START + 90_000, word="damaged")
    wrong = [(t, text.replace("000002", "000003")) for t, text in wrong]  # ahead by 256 cycles
    shown, _ = station(FILES, [(0, "battery 3700"), *others(range(40), 3), *wrong, (place(40, 1), "off")], code=3)
    assert is_in_step(shown, 3, range(10, 40))


@pytest.mark.parametrize("off", [0, 9_092, 15_000, 6 * S])
def test_a_dead_radio(station, copy, host, off):
    """The light tells it, nothing hangs, and the station comes back. In the second and third case the chip dies while
    it is being set up.
    """
    start = 21 * S
    shown, log = station(FILES, [(0, "battery 3700"), (off, "radio off"), (off + S, "connect"),
                                 copy(off + 2 * S, "a.txt", b"a"), (20 * S, "radio on"),
                                 *others(range(60), 3, start=start), (place(60, 1, start=start), "off")], code=3)
    listens = next(t for t in times(log, "82") if t > 20 * S)
    assert not [t for t, _ in sent(shown) if off < t < listens + P]  # its clock may be wrong by now: it listens first
    [saved] = when(shown, "saved")
    assert off + 7 * S - 1000 <= saved < off + 7.2 * S and host.files()["a.txt"] == b"a"
    assert set(blinks(log, off + 8 * S, 20 * S)) == {100}
    assert is_in_step(shown, 3, range(12, 60), start=start)


@pytest.mark.parametrize("after", [-500, 500, 1500, 5_000, 20_000, 45_000])
def test_a_dead_radio_that_gets_its_supply_during_a_reset(station, after):
    """The reset may have come too early for it: another one follows before the chip is set up."""
    dead = [(0, "battery 3700"), (0, "radio off")]
    _, log = station(FILES, [*dead, (5 * S, "off")], code=3)
    reset = [t for t, *rest in log if rest == ["pin", "42", "0"]][-1]
    _, log = station(FILES, [*dead, (reset + after, "radio on"), (8 * S, "off")], code=3)
    listens = times(log, "82")[0]
    assert [t for t, *rest in log if rest == ["pin", "42", "0"] and reset + after < t < listens]


@pytest.mark.parametrize("before", [100, 900, 1400, 1700, 10_000, 45_000])
def test_a_radio_that_restarts(station, before):
    """At any moment before its frame: what the chip would send with its first settings is no LoRa frame."""
    restart = place(20, 3) - AIR - before
    shown, log = station(FILES, [(0, "battery 3700"), (restart, "radio restart"), *others(range(60), 3),
                                 (place(60, 1), "off")], code=3)
    assert is_in_step(shown, 3, range(10, 20)) and is_in_step(shown, 3, range(40, 60))
    assert not [t for t, _ in sent(shown) if restart < t < restart + P]
    if before > 2000:  # otherwise the frame is on its way to the chip
        reset = next(t for t, *rest in log if rest == ["pin", "42", "0"] and t > restart)
        assert not [t for t in times(log, "83") if restart < t < reset]
    assert blinks(log, 10 * S, 13 * S)[:3] != [100] * 3


def test_a_radio_that_dies_when_it_begins_to_send(station, copy, host):
    """The driver waits then until the chip is no longer busy."""
    off = place(30, 3) - AIR - 150
    shown, _ = station(FILES, [(0, "battery 3700"), *others(range(100), 3), (S, "connect"), (off, "radio off"),
                               copy(off + S, "a.txt", b"a"), (off + 7 * S, "radio on"), (place(100, 1), "off")], code=3)
    [saved] = when(shown, "saved")
    assert saved < off + 6.2 * S and host.files()["a.txt"] == b"a"
    assert is_in_step(shown, 3, range(80, 100))


def test_a_radio_that_restarts_while_it_listens(station):
    """It has to listen again soon, not only when the next turn comes."""
    _, log = station({**FILES, "plan.csv": FAST.replace(b"#period,207", b"#period,60000")},
                     [(10 * S, "radio restart"), (20 * S, "off")], code=3)
    listens = times(log, "82")
    assert len(listens) == 2 and 10 * S < listens[1] < 11.1 * S


def test_a_restart_while_it_sends(station):
    restart = place(20, 3) - AIR // 2
    shown, _ = station(FILES, [(0, "battery 3700"), (restart, "radio restart"), *others(range(60), 3),
                               (place(60, 1), "off")], code=3)
    assert content(20, 3) not in [raw for _, raw in sent(shown)]
    assert is_in_step(shown, 3, range(40, 60))


NO_CLOCK, CLOCK = f"clock {CLOCK_MV + 1}", f"clock {CLOCK_MV}"
IN_ITS_FRAME = place(40, 3) - AIR // 2


@pytest.mark.parametrize("fault, repair, broken", [
    (NO_CLOCK, CLOCK, 0), (NO_CLOCK, CLOCK, place(40, 1)), (NO_CLOCK, CLOCK, IN_ITS_FRAME),
    ("dio1 off", "dio1 on", 0), ("dio1 off", "dio1 on", IN_ITS_FRAME)])
@pytest.mark.parametrize("alone", [False, True])
def test_a_radio_that_answers_but_cannot_send(station, fault, repair, broken, alone):
    """The oscillator stands still, or nobody hears that a frame has ended. When the oscillator stops during a frame,
    the chip does not listen afterwards, and each turn comes too late."""
    good = 40 * S
    shown, log = station(FILES, [(0, "battery 3700"), (broken, fault), (good, repair),
                                 *([] if alone else others(range(380), 3)), (80 * S, "off")], code=3)
    if broken:
        assert set(blinks(log, 3 * S, broken)) == {200, 1400}
    longest = 10 * S + 12 * P
    assert set(blinks(log, broken + longest, good)) == {100}
    assert set(blinks(log, good + longest, 80 * S)) == {200, 1400}
    if fault == NO_CLOCK:
        assert not [t for t, _ in sent(shown) if broken + AIR < t < good]
    again = [(t, text) for t, text in shown if t > good + longest]
    assert len(sent(again)) > 80 and (alone or is_in_step(again, 3, range((good + longest) // P, 375)))


def test_a_long_period_without_the_end_of_a_frame(station):
    period = 4_122_000
    _, log = station({**FILES, "plan.csv": PLAN}, [(0, "battery 3700"), (100 * S, "dio1 off"),
                                                   (100 * S + 11 * period, "off")], code=3)
    assert set(blinks(log, 10 * S, 101 * S)) == {200, 1400}
    assert set(blinks(log, 100 * S + 10 * period, 100 * S + 11 * period)) == {100}


@pytest.mark.parametrize("plan, period", [(FAST, P), (PLAN, 4_122_000)])
@pytest.mark.parametrize("alone", [False, True])
def test_a_chip_that_restarts_now_and_then_is_no_fault(station, plan, period, alone):
    """Nor is it one to hear no other station."""
    restarts = [(20 * S + i * 15 * S, "radio restart") for i in range(20)]
    around = [] if alone else others(range(320 * S // period), 3, period)
    shown, log = station({**FILES, "plan.csv": plan}, [(0, "battery 3700"), *restarts, *around, (320 * S, "off")],
                         code=3)
    assert set(blinks(log, S, 320 * S)) == {200, 1400}
    assert len(sent(shown)) > 0.3 * 320 * S / period


def test_the_errors_of_the_chip_are_read_before_they_are_cleared(station):
    """After every reset they tell that the oscillator had no supply until then. That is no fault."""
    _, log = station(FILES, [(5 * S, "radio restart"), (10 * S, "off")], code=3)
    steps = []
    for _, word, *rest in log:
        if (word, *rest) == ("pin", "42", "0"):
            steps = ["reset"]
        elif word == "radio" and rest[0][:2] in ("17", "07", "82"):
            code, answer = rest[0][:2], rest[1][6:]
            steps += [code, answer] if code == "17" else [code]
        if steps[-1:] == ["82"]:
            assert steps[:4] == ["reset", "17", "20", "07"]
    assert steps[-3:] == ["82", "17", "00"] and len([t for t in times(log, "82") if t > 5 * S]) > 3


@pytest.mark.parametrize("number", [1, 2, 3, 4])
def test_the_light_says_the_number(station, number):
    _, log = station({**FILES, "station.txt": b"%d" % number}, [(20 * S, "off")], code=3)
    pattern = blinks(log, S, 20 * S)
    # lit and dark for the same time, and a pause from the beginning of one blink to the next at least 1.5 times as long
    assert "".join("-" if x == 200 else "|" for x in pattern).strip("-").count("|" + "-" * (2 * number - 1) + "|") >= 3
    assert set(pattern) == {200, 1400}


def test_the_light_before_the_files_are_read(station):
    """It says nothing yet: steady would mean that something is not saved."""
    _, log = station(FILES, [(20 * S, "off")], "--read", 100, code=3)
    changes = [(t, rest[1]) for t, word, *rest in log if word == "pin" and rest[0] == "48"]
    assert changes[0] == (0, "0") and changes[1][0] > S
    assert set(blinks(log, changes[1][0], 20 * S)) == {200, 1400}


def test_the_light_with_the_cable_in_at_power_up(station, host):
    """The computer gets its disk at once, and the files are read only then. With a large plan that takes seconds, in
    which the light says nothing: fast would mean that the files are wrong."""
    host.ok("format", str(1 << 20))
    files = {**FILES, "plan.csv": larger_plan(9000)}
    shown, log = station(files, [(0, "connect"), (20 * S, "off")], "--read", 1, code=3)
    [disk] = when(shown, "disk-on")
    changes = [(t, rest[1]) for t, word, *rest in log if word == "pin" and rest[0] == "48"]
    first = next(t for t, state in changes if state == "1")
    assert changes[0] == (0, "0") and disk < S and disk + S < first < disk + 5 * S
    assert set(blinks(log, first, 20 * S)) == {200, 1400}


def test_the_light_while_files_are_copied(station, copy):
    _, log = station(FILES, [(S, "connect"), copy(5 * S, "a.txt", b"a"), (6 * S, "suspend"), (20 * S, "connect"),
                             copy(25 * S, "a.txt", b"a"), (25 * S + 100_000, "suspend"), (40 * S, "connect"),
                             (45 * S, "eject"), (55 * S, "off")], code=3)
    assert blinks(log, 5 * S + 200_000, 9 * S) == []  # steady while something is not saved
    assert set(blinks(log, 12 * S, 25 * S)) == {200, 1400}
    assert set(blinks(log, 30 * S, 45 * S)) == {100}  # the computer slept in the middle of copying: not saved
    assert set(blinks(log, 47 * S, 55 * S)) == {200, 1400}


def test_an_interrupted_copy_is_told_until_files_come(station, copy):
    """Also files copied again as they were. The computer wakes and sleeps again without copying. Then it writes to the
    new disk, but brings no file, as Windows does with its own folder."""
    _, log = station(FILES, [(S, "connect"), copy(3 * S, "a.txt", b"a"), (3 * S + 100_000, "suspend"),
                             (10 * S, "connect"), (12 * S, "suspend"), (20 * S, "connect"),
                             copy(22 * S, "w.txt", b"x"), (22 * S + 1, "delete w.txt"), (35 * S, "off")], code=3)
    for since, until in ((8, 10), (16, 19), (29, 35)):
        assert set(blinks(log, since * S, until * S)) == {100}
    end = [(3 * S, "connect"), copy(5 * S, "b.txt", b"b"), (5 * S + 100_000, "suspend"), (12 * S, "connect")]
    for saved in ([copy(14 * S, "b.txt", b"b")], [copy(14 * S, "station.txt", FILES["station.txt"])],
                  [(14 * S + n, f"serial {request(n, text).hex()}") for n, text in putting(1, "c.txt", b"c")]):
        _, log = station(FILES, [*end, *saved, (30 * S, "off")], code=3)
        assert set(blinks(log, 9 * S, 14 * S)) == {100} and set(blinks(log, 23 * S, 30 * S)) == {200, 1400}


def test_what_did_not_fit_and_was_deleted_again_is_not_lost(station, copy):
    _, log = station(FILES, [(S, "connect"), copy(2 * S, "big.txt", bytes(300_000)), (12 * S, "delete big.txt"),
                             (30 * S, "off")], "--erase", 1, code=3)
    assert set(blinks(log, 8 * S, 12 * S)) == {100} and set(blinks(log, 18 * S, 30 * S)) == {200, 1400}


@pytest.mark.parametrize("files", [{}, {"plan.csv": FAST}, {"station.txt": b"3"}, {**FILES, "station.txt": b"5"},
                                   {**FILES, "plan.csv": FAST[:-15]}])
def test_without_good_files_it_does_not_send(station, copy, files):
    start = 9 * S
    shown, log = station(files, [(0, "battery 3700"), (S, "connect"), copy(2 * S, "plan.csv", FAST),
                                 copy(2 * S + 1, "station.txt", b"3"), *others(range(40), 3, start=start),
                                 (place(40, 1, start=start), "off")], code=3)
    assert set(blinks(log, S // 2, 2 * S)) == {100}
    assert not [t for t, _ in sent(shown) if t < 7 * S] and is_in_step(shown, 3, range(12, 40), start=start)


def test_files_through_the_serial_port(station, host):
    """They count at once; the answers are those of the protocol."""
    start = 6 * S
    part = base64.b64encode(OTHER)
    lines = [f"put {len(OTHER)} {zlib.crc32(OTHER):08x} plan.csv", f"data 0 {part.decode()}", "end", "list 0"]
    events = [(3 * S + i * 100_000, f"serial {request(i + 1, line).hex()}") for i, line in enumerate(lines)]
    shown, _ = station(FILES, [(0, "battery 3700"), (S, "connect"), *events,
                               *others(range(40), 3, 412_000, start, OTHER_SITE), (start + 40 * 412_000, "off")],
                       "--erase", 45, code=3)
    said = b"".join(bytes.fromhex(text.split(" ")[1]) for _, text in shown if text.startswith("serial ")).decode()
    answers = [line.split(" ", 2)[1:] for line in said.splitlines() if line.startswith("@") and "busy" not in line]
    assert answers[:3] == [["1", "go"], ["2", "go"], ["3", "done"]]
    assert base64.b64decode(answers[3][1].split(" ")[2]) == b"%d plan.csv\n2 station.txt\n" % len(OTHER)
    assert len(when(shown, "disk-off")) == 1  # the disk would show the old file
    assert is_in_step(shown, 3, range(12, 39), period=412_000, start=start, site=OTHER_SITE)


def test_the_battery_without_its_dips(station):
    events = [(0, "battery 3700"), (3 * S, "battery 3100"), (3 * S + 600_000, "battery 3705"), (10 * S, "battery 3500")]
    shown, _ = station(FILES, [*events, *others(range(120), 3), (place(120, 1), "off")], code=3)
    values = [(t, int(raw[18:20], 16)) for t, raw in sent(shown)]
    assert {v for t, v in values if t < 10 * S} == {185}  # in steps of 20 mV
    assert {v for t, v in values if t > 20 * S} == {175}


def test_a_weak_battery_is_told_from_the_power_up_on(station):
    """It is no dip of the power-up, so the station does not wait for it to end."""
    shown, _ = station(FILES, [(0, "battery 3480"), *others(range(50), 3), (place(50, 1), "off")], code=3)
    assert is_in_step(shown, 3, range(6, 50), battery=174)


def test_the_battery_is_the_middle_value(station):
    """Five of eleven values are higher, later five are lower: the middle one is neither."""
    events = [(0, "battery 3700"), (20 * S + 100_000, "battery 3900"), (22 * S + 600_000, "battery 3700"),
              (40 * S + 100_000, "battery 3500"), (42 * S + 600_000, "battery 3700")]
    shown, _ = station(FILES, [*events, *others(range(240), 3), (place(240, 1), "off")], code=3)
    assert {int(raw[18:20], 16) for _, raw in sent(shown)} == {185}


def test_when_the_power_goes(station, copy, host):
    """At the end of the events, in the middle of saving, and in any operation of the flash."""
    events = [(S, "connect"), copy(2 * S, "plan.csv", OTHER), copy(2 * S + 1, "a.txt", b"a" * 9000)]
    shown, _ = station(FILES, [*events, (7 * S + 60_000, "battery 3700")], "--erase", 45)
    assert not when(shown, "saved") and "a.txt" not in host.files()
    before, count = host.flash.read_bytes(), 0
    while True:
        count += 1
        host.flash.write_bytes(before)
        lines = "".join(f"{t} {what}\n" for t, what in [*events, (8 * S, "battery 3700")]).encode()
        r = host.run("transmitter", "--chips", "/dev/null", options=("--cut", count), data=lines)
        found = host.files()
        assert found["plan.csv"] in (FAST, OTHER) and found["station.txt"] == b"3\n" and len(found) <= 3
        if r.returncode == 0:
            break
        assert r.returncode == 3
    assert count > 5 and found["plan.csv"] == OTHER


@pytest.mark.parametrize("options, events, problem", [
    ((), "", "--chips is missing"), (("--send-delay", "1001", "--chips", "/dev/null"), "", "wrong option"),
    (("--chips", "/dev/null"), "0 radio loud\n", "wrong event"),
    (("--chips", "/dev/null"), "900 copy a b\n", "no disk")])
def test_what_the_command_refuses(host, options, events, problem):
    assert problem in host.refused("transmitter", *options, data=events.encode())


def test_pins_and_bus(station):
    _, log = station(FILES, [(5 * S, "off")], code=3)
    assert [words[2:] for words in log if words[1] == "bus"] == [("radio", "8000000", "0", "7", "8", "9", "41")]
    outputs = {words[2] for words in log if words[1] == "pin"}
    assert outputs == {"38", "42", "48"}
    assert [words[3] for words in log if words[1:3] == ("pin", "38")] == ["1"]  # the antenna switch has its supply


def test_many_moments_of_a_restart(host, tmp_path):
    """Also while the chip is being set up: afterwards it always has all settings and the station is in step."""
    fill(host, FILES)
    flash = host.flash.read_bytes()

    def one(i):
        folder = tmp_path / str(i)
        folder.mkdir()
        own = type(host)(host.program, folder / "flash.bin")
        own.flash.write_bytes(flash)
        log = folder / "log"
        first = 5 * S + i * 13_007
        events = [(0, "battery 3700"), (first, "radio restart"), (first + i * 1_709, "radio restart"),
                  *others(range(60), 3), (place(60, 1), "off")]
        assert is_in_step(own.play("transmitter", "--chips", log, events=events, code=3), 3, range(45, 60))
        frequencies = re.findall(r" radio 86(\w+) ", log.read_text())
        assert len(frequencies) >= 2 and len(set(frequencies)) == 1

    with concurrent.futures.ThreadPoolExecutor(4) as pool:
        list(pool.map(one, range(40)))
