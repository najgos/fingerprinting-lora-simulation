"""The trial of the buttons and of the battery voltage: what it says, and the green light."""
import re

import pytest
from conftest import Trial, texts, typed

S, MS = 1_000_000, 1000


@pytest.fixture
def trial(fwhost, tmp_path):
    return Trial(fwhost, "buttons-trial", tmp_path / "chips.txt")


def changes(button, *times, levels=("low", "high")):
    """The button is pressed at the first of these times, let go at the second, and so on."""
    return [(t, f"{levels[i % 2]} {button}") for i, t in enumerate(times)]


def about_buttons(shown):
    """[(time, line)]"""
    return [(t, x) for t, _, x in shown if re.match("(up|middle|down) (pressed|released)|RESULT", x)]


def light(log):
    """[(time, level)]"""
    return [(t, int(rest[1])) for t, word, *rest in log if word == "pin" and rest[0] == "48"]


def voltages(shown):
    return [(t, x) for t, _, x in shown if x.startswith("battery ")]


def test_every_button_by_its_name(trial):
    shown = trial.play([*changes("up", 2 * S, 2 * S + 300 * MS), *changes("middle", 3 * S, 3 * S + 80 * MS),
                        *changes("down", 4 * S, 5 * S), *changes("up", 6 * S, 6 * S + 30 * MS), (8 * S, "off")])
    assert texts(shown)[0] == "start: the power came on"
    assert [x for _, x in about_buttons(shown)] == [
        "up pressed", "up released after 300 ms, 2 changes", "middle pressed", "middle released after 80 ms, 2 changes",
        "down pressed", "down released after 1000 ms, 2 changes", "RESULT: ok",
        "up pressed", "up released after 30 ms, 2 changes"]
    log = trial.pins()
    assert {tuple(rest) for _, word, *rest in log if word == "input"} == {(n, "pullup") for n in "234"}
    assert not [line for line in log if line[1:3] == ("pin", "21")]


@pytest.mark.parametrize("phase", range(0, 100, 9))
def test_the_light_follows_the_button(trial, phase):
    """At once, also for a press that is shorter than a step of the light of the devices."""
    begin, end = 2 * S + phase * MS, 2 * S + (phase + 25) * MS
    trial.play([*changes("middle", begin, end), (3 * S, "off")])
    (_, dark), (on, lit), (off, dark_again) = light(trial.pins())
    assert (dark, lit, dark_again) == (0, 1, 0)
    assert begin <= on <= begin + 100 * MS and end <= off <= end + 200 * MS


def test_two_buttons_at_the_same_time(trial):
    shown = trial.play([*changes("up", 2 * S, 4 * S), *changes("down", 3 * S, 5 * S), (6 * S, "off")])
    assert [x for _, x in about_buttons(shown)] == [
        "up pressed", "down pressed", "up released after 2000 ms, 2 changes", "down released after 2000 ms, 2 changes"]
    [_, (on, _), (off, _)] = light(trial.pins())
    assert on == 2 * S and 5 * S < off <= 5 * S + 200 * MS


def test_a_contact_that_bounces(trial):
    """At both ends. 19 ms up is still a bounce, 21 ms up is the end of the press."""
    up = 2 * S
    bouncing = [up, up + 700, up + 1500, up + 1600, up + 2300, up + 400 * MS, up + 401 * MS, up + 401 * MS + 100]
    shown = trial.play([*changes("up", *bouncing), *changes("down", 4 * S, 4 * S + 50 * MS, 4 * S + 69 * MS, 5 * S),
                        *changes("middle", 7 * S, 7 * S + 50 * MS, 7 * S + 71 * MS, 8 * S), (9 * S, "off")])
    assert [x for _, x in about_buttons(shown)] == [
        "up pressed", "up released after 401 ms, 8 changes", "down pressed", "down released after 1000 ms, 4 changes",
        "middle pressed", "middle released after 50 ms, 2 changes", "RESULT: ok",
        "middle pressed", "middle released after 929 ms, 2 changes"]
    told = [t for t, x in about_buttons(shown) if "RESULT" not in x]
    assert told[0] <= up + 100 * MS and bouncing[-1] <= told[1] <= bouncing[-1] + 200 * MS


def test_a_press_while_the_voltage_is_measured(trial):
    """That takes 50 us, twice a second. The button was let go 20.02 ms before, so it is a new press."""
    times = []
    for i in range(12):
        up = 2 * S + i * S - 20 * MS + 8 * i
        times += [up - 100 * MS, up, up + 20_020, up + 200 * MS]
    said = [x for _, x in about_buttons(trial.play([*changes("up", *times), (15 * S, "off")]))]
    assert said == ["up pressed", "up released after 100 ms, 2 changes",
                    "up pressed", "up released after 180 ms, 2 changes"] * 12


def test_a_button_that_is_always_down(trial):
    """It is named, and counts after it was let go. Until then it is no press and lights nothing."""
    shown = trial.play([(0, "low middle"), *changes("up", 5 * S, 6 * S), *changes("down", 7 * S, 8 * S),
                        *changes("middle", 9 * S, 9 * S + 500, 9 * S + 900, levels=("high", "low")),
                        *changes("middle", 10 * S, 11 * S), (12 * S, "off")])
    [told] = [t for t, _, x in shown if x == "middle is held down since the start"]
    assert told <= 4 * S
    said = about_buttons(shown)
    assert [x for _, x in said][4:] == ["middle pressed", "middle released after 1000 ms, 2 changes", "RESULT: ok"]
    assert said[4][0] >= 10 * S
    assert [level for t, level in light(trial.pins()) if t < 5 * S] == [0]
    assert len([x for x in texts(shown) if x.startswith("middle was let go")]) == 1


def test_a_button_that_is_down_only_at_power_up(trial):
    shown = trial.play([(0, "low up"), (S, "high up"), *changes("up", 3 * S, 4 * S), (5 * S, "off")])
    assert not [x for x in texts(shown) if "since the start" in x]
    assert [t for t, _ in about_buttons(shown)][0] == 3 * S and len(about_buttons(shown)) == 2


def test_the_voltage(trial):
    """Of the cell, twice as much as at the pin. A dip and some noise change nothing."""
    noise = [(12 * S + i * 700 * MS, f"battery {3900 + 10 * (-1) ** i}") for i in range(12)]
    shown = trial.play([(0, "battery 3900"), (8 * S, "battery 3000"), (8 * S + 100 * MS, "battery 3900"), *noise,
                        (21 * S, "battery 3900"), (30 * S, "battery 3880"), (40 * S, "off")])
    (first, text), (then, other) = voltages(shown)
    assert first <= 8 * S and text == "battery 3.90 V" and 30 * S < then < 38 * S and other == "battery 3.88 V"


def test_a_dip_at_power_up(trial):
    """The first line waits until it is outweighed. A person would compare a wrong voltage with the multimeter."""
    dip = [(0, "battery 3000"), (300 * MS, "battery 3900")]
    [(told, text)] = voltages(trial.play([*dip, (20 * S, "off")]))
    assert told <= 8 * S and text == "battery 3.90 V"


def test_a_voltage_that_falls_quickly(trial):
    """At most a line every 5 s, and the last one is right. The first change comes just before the first line."""
    falling = [(3 * S + i * S, f"battery {4100 - 25 * i}") for i in range(20)]
    told = voltages(trial.play([(0, "battery 4100"), *falling, (45 * S, "off")]))
    assert all(b[0] - a[0] >= 5 * S for a, b in zip(told, told[1:], strict=False)) and len(told) >= 4
    assert abs(float(told[-1][1].split(" ")[1]) - 3.625) <= 0.02


def test_no_battery_at_all(trial):
    """The divider is not connected: that is told too."""
    assert [x for _, x in voltages(trial.play([(0, "battery 0"), (20 * S, "off")]))] == ["battery 0.00 V"]


def test_words(trial):
    shown = trial.play([(2 * S, typed("ok")), (3 * S, typed("log")), (4 * S, "off")])
    [said] = texts(shown, 2 * S, 3 * S)
    assert re.fullmatch(r"not possible: ok\. Words, each with Enter: log \(.*\)", said)
    assert texts(shown, 3 * S) == texts(shown, 0, 3 * S)
