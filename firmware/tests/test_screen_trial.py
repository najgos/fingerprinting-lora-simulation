"""The trial of the screen: its six pictures on the display, seen by a person who holds it, and the words that turn it.

The expected pictures are drawn here by "Screen trial" under "Interface", stage 5, in firmware/docs/decisions.md.
"""
import re

import numpy as np
import pytest
from conftest import SCREEN_ROTATION, Trial, texts, typed
from test_pictures import letters
from test_receiver_device import Panel, S

RED, GREEN, BLUE, WHITE, YELLOW = (255, 0, 0), (0, 255, 0), (0, 0, 255), (255, 255, 255), (255, 255, 0)
NAMES = ["edges", "red", "green", "blue", "white", "dots"]


@pytest.fixture
def trial(fwhost, tmp_path):
    return Trial(fwhost, "screen-trial", tmp_path / "chips.txt")


def pictures(shown):
    """[(time, number, name, T)]"""
    found = [(t, re.fullmatch(r"picture (\d) (\w+), (\d+) ms", rest)) for t, _, rest in shown]
    return [(t, int(m[1]), m[2], int(m[3])) for t, m in found if m]


def is_plain(picture, color):
    return (picture == color).all()


def is_edges(picture):
    """The arrow is looked at by its rows, everything else dot by dot."""
    wanted = np.zeros((240, 240, 3), np.uint8)
    wanted[[0, -1]] = wanted[:, [0, -1]] = WHITE
    for color, y, x in ((RED, 10, 10), (GREEN, 10, 190), (BLUE, 190, 10), (YELLOW, 190, 190)):
        wanted[y:y + 40, x:x + 40] = color
    wanted[148:172, 103:139][letters("up", 3)] = WHITE
    arrow = np.array(picture[60:140, 60:180])
    rest = np.array(picture)
    rest[60:140, 60:180] = 0
    assert (rest == wanted).all()

    lit = (arrow == WHITE).all(axis=2)
    assert (arrow[~lit] == 0).all()
    rows = [np.flatnonzero(row) + 60 for row in lit[lit.any(axis=1)]]
    assert all(row[-1] - row[0] + 1 == len(row) and row[0] + row[-1] == 239 for row in rows)
    wide = [len(row) for row in rows]
    assert len(rows) >= 40 and wide[0] <= 9 and max(wide) >= 40
    assert wide.index(max(wide)) < len(wide) / 2 and wide[-1] <= max(wide) / 2
    return True


def is_dots(picture):
    odd = np.add.outer(range(240), range(240)) % 2 == 1
    one, other = picture[odd], picture[~odd]
    return {(one == 0).all(), (other == 0).all()} == {(one == 255).all(), (other == 255).all()} == {False, True}


LOOKS = [is_edges, *(lambda picture, color=color: is_plain(picture, color) for color in (RED, GREEN, BLUE, WHITE)),
         is_dots]


@pytest.mark.parametrize("rotation", [None, 0, 1, 2, 3])
def test_the_pictures(trial, rotation):
    """Whichever way the picture is turned, a person who turns the display back sees the same."""
    word = [] if rotation is None else [(2 * S, typed(f"rotation {rotation}"))]
    shown = trial.play([*word, (45 * S, "off")])
    first, *_ = found = pictures(shown)
    assert first[0] <= 1.5 * S and first[1:3] == (1, "edges")
    if word:
        found = [picture for picture in found if picture[0] >= 2 * S]
        assert found[0][0] <= 2.5 * S
    assert [name for _, _, name, _ in found][:8] == [*NAMES, *NAMES[:2]]
    assert all(NAMES[number - 1] == name for _, number, name, _ in found)
    assert all(3 * S <= b[0] - a[0] <= 8 * S for a, b in zip(found, found[1:], strict=False))

    log = trial.pins()
    panel = Panel(log)
    drawn = [t for t, word, *_ in log if word in ("command", "data")]
    for time, number, name, took in found:
        began = next(t for t in drawn if t >= time - (took + 1) * 1000)
        assert abs(time - began - took * 1000) <= 1500, name
        for later in (0, 2.5 * S):  # whole when it is told, and it stays
            panel.go_on_to(time + later)
            picture = panel.picture(SCREEN_ROTATION if rotation is None else rotation)
            assert LOOKS[number - 1](picture), name


def test_the_display_is_set_up_as_in_the_receiver(trial, host, tmp_path):
    """The same bytes until the first picture: speed, pins, reset and the way up."""
    trial.play([(S, "off")])
    host.play("receiver", "--chips", tmp_path / "receiver.txt", events=[(S, "look")])

    def start(log):
        lines = [line.split(" ", 1)[1] for line in log.read_text().splitlines()]
        lines = [line for line in lines if re.match("bus screen|pin 6 |command|data", line)]
        return lines[:next(i for i, line in enumerate(lines) if line == "command 2c")]
    before = start(trial.log)
    assert before == start(tmp_path / "receiver.txt") and "bus screen 40000000 3 44 43" in before


def test_it_describes_each_picture_once(trial):
    """So `log` goes on showing the start. After a rotation each is described once more: the way up may be another."""
    shown = trial.play([(100 * S, typed("rotation 1")), (300 * S, typed("log")), (301 * S, "off")])
    def described(since, until):
        said = texts(shown, since, until)
        behind = [said[i - 1] for i, line in enumerate(said) if line.startswith("to be seen now: ")]
        return [line.split()[2].rstrip(",") for line in behind]
    assert described(0, 100 * S) == described(100 * S, 300 * S) == NAMES
    assert texts(shown, 300 * S)[0] == "start: the power came on"


def test_what_it_says_about_a_rotation(trial):
    """The number that looks right is the new value of the constant."""
    shown = trial.play([*((S * (2 + n), typed(f"rotation {n}")) for n in range(4)), (6 * S, "off")])
    for n in range(4):
        [said] = [x for x in texts(shown) if x.startswith(f"rotation {n}: ")]
        assert ("not turned" if n == 0 else f"turned by {90 * n} degrees to the right") in said
        if n == SCREEN_ROTATION:
            assert said.endswith(f"the receiver is right as it is: SCREEN_ROTATION in firmware/common/pins.h is {n}")
        else:
            assert said.endswith(f"SCREEN_ROTATION in firmware/common/pins.h has to be {n}")


def test_other_words_change_nothing(trial):
    words = ["rotation 4", "rotation", "rotation -1", "rotation 1 1", "up"]
    shown = trial.play([*((2 * S + i, typed(word)) for i, word in enumerate(words)), (3 * S, typed("log")),
                        (4 * S, "off")])
    said = texts(shown, 2 * S, 3 * S)
    assert [x.split(". Words, each with Enter: rotation 0 to rotation 3 ")[0] for x in said] == [
        f"not possible: {word}" for word in words]
    assert texts(shown, 3 * S) == texts(shown, 0, 3 * S)
    assert len(pictures(shown)) == 2  # the second one by `log`


@pytest.mark.parametrize("line", ["0 connect", "0 look", "0 low left"])
def test_what_the_host_refuses(trial, line):
    r = trial.run([(0, line.split(" ", 1)[1])])
    assert r.returncode == 1 and r.stdout.startswith("error: ")
