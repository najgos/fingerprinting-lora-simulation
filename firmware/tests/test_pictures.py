"""The pictures of the screens: what every one of them must be like, and a few pixels and places worked out by hand.

The letters are compared with the font file of Adafruit GFX itself. By "The description of a picture", "Interface" in
firmware/docs/decisions.md.
"""
import random
import re

import numpy as np
import pytest
from conftest import TESTS, Host, fill
from draw_screens import FILES, OPENED, hears, map_file, plan_file, route_file, take_shots
from PIL import Image
from test_receiver import S, tap
from test_receiver_walks import REFRESH, STARTED, WALK
from test_scan import at

FONT = np.array([int(byte, 16) for byte in re.findall(
    r"0x(\w\w)", (TESTS.parent / ".deps/adafruit-gfx/glcdfont.c").read_text().split("PROGMEM = {")[1])], np.uint8)
BAR = 24, 48, 90  # (30, 50, 90), the dark blue of the sketch, in 5, 6 and 5 bits
WHITE, YELLOW = (255, 255, 255), (255, 210, 0)


def letters(text, size):
    """Where the pixels of the text are, as an array of 8 * size rows."""
    columns = np.concatenate([[*FONT[5 * ord(c):5 * ord(c) + 5], 0] for c in text]).astype(np.uint8)
    return np.unpackbits(columns[None], axis=0, bitorder="little").astype(bool).repeat(size, 0).repeat(size, 1)


def contrast(one, other):
    """By WCAG 2."""
    def light(color):
        parts = [c / 255 / 12.92 if c / 255 <= 0.04045 else ((c / 255 + 0.055) / 1.055) ** 2.4 for c in color]
        return np.dot(parts, (0.2126, 0.7152, 0.0722)) + 0.05
    return max(light(one) / light(other), light(other) / light(one))


class Shot:
    """`texts`: [(x, y, size, color, text)]"""

    def __init__(self, folder, name):
        self.pixels = np.array(Image.open(folder / f"{name}.ppm"))
        self.texts, self.boxes, self.colors = [], {}, {}
        for line in (folder / f"{name}.txt").read_text().splitlines():
            word, *rest = line.split(" ")
            if word == "text":
                x, y, size, color = line.split(" ", 5)[1:5]
                self.texts.append((int(x), int(y), int(size), tuple(bytes.fromhex(color)), line.split(" ", 5)[5]))
            elif word in ("picture", "area"):
                self.boxes[word] = tuple(map(int, rest))
            else:
                self.colors[word] = tuple(bytes.fromhex(rest[0]))

    def text(self, wanted):
        """The place of this text."""
        (place,) = [(x, y) for x, y, _, _, text in self.texts if text == wanted]
        return place

    def with_color(self, color):
        """The places [(x, y)] of all pixels of this color, in the picture of the site if there is one."""
        ys, xs = np.nonzero((self.pixels == color).all(axis=2))
        x0, y0, x1, y1 = self.boxes.get("picture", (0, 0, 239, 239))
        return np.array([(x, y) for x, y in zip(xs, ys, strict=True) if x0 <= x <= x1 and y0 <= y <= y1])

    def dot(self):
        return self.with_color(self.colors["dot"]).mean(axis=0)


def check(shot, screen):
    """What holds for every picture."""
    assert shot.pixels.shape == (240, 240, 3)
    shown = [text.strip("[]") for text in screen.split("|")]
    assert sorted(" ".join(text for *_, text in shot.texts).split()) == sorted(" ".join(shown).split())
    taken = np.zeros((240, 240), bool)
    if "picture" in shot.boxes:
        x0, y0, x1, y1 = shot.boxes["picture"]
        taken[y0:y1 + 1, x0:x1 + 1] = True
    for x, y, size, color, text in shot.texts:
        wanted = letters(text, size)
        height, width = wanted.shape
        assert size >= 2 and x >= 0 and y >= 0 and x + width <= 240 and y + height <= 240, text
        assert not taken[y:y + height, x:x + width].any(), f"{text} lies on something else"
        taken[y:y + height, x:x + width] = True
        cells = shot.pixels[y:y + height, x:x + width]
        ground = cells[0, -1]
        assert (cells == np.where(wanted[..., None], np.array(color, np.uint8), ground)).all(), text
        assert text == "-" or contrast(color, ground) >= 4.5, text
        assert not (22 > y > 22 - height or 184 > y > 184 - height), f"{text} lies on the edge of a bar"
    assert [text for x, y, *_, text in shot.texts if y >= 184] == shown[-3:]  # the buttons, each in its row
    if "area" in shot.boxes:
        check_site(shot)


def check_site(shot):
    x0, y0, x1, y1 = shot.boxes["area"]
    assert max(x1 - x0, y1 - y0) >= 40
    (left, top), (right, bottom) = (f(shot.with_color(shot.colors["dot"]), axis=0) for f in (np.min, np.max))
    assert (right - left, bottom - top) == (8, 8)  # whole
    dot = shot.dot()
    assert x0 <= dot[0] <= x1 and y0 <= dot[1] <= y1
    if "arrow" in shot.colors:
        assert np.ptp(shot.with_color(shot.colors["arrow"]), axis=0).max() >= 12


def take(host, folder, files, events, shot_at, *options):
    """One picture: {time: name} or a time, checked."""
    times = shot_at if isinstance(shot_at, dict) else {shot_at: "shot"}
    fill(host, files)
    more = [(time, what) for time, name in times.items() for what in (f"shot {name}", "look")]
    shown = host.play("receiver", "--shots", folder, *options, events=[*events, *more])
    looks = [what.removeprefix("look ") for _, what in shown if what.startswith("look ")]
    shots = [Shot(folder, name) for name in times.values()]
    for shot, screen in zip(shots, looks, strict=True):
        check(shot, screen)
    return shots if isinstance(shot_at, dict) else shots[0]


@pytest.fixture
def host(fwhost, tmp_path):
    host = Host(fwhost, tmp_path / "flash.bin")
    host.ok("format", str(512 * 1024))
    return host


# --- all kinds of screens --------------------------------------------------------------------------------------------

def test_every_kind_of_screen(host, tmp_path):
    shots = take_shots(host, tmp_path)
    for name, (_, screen) in shots.items():
        try:
            check(Shot(tmp_path, name), screen)
        except AssertionError as error:
            raise AssertionError(f"{name}: {screen}") from error
    titles = {screen.split("|")[0] for _, screen in shots.values()}
    assert titles == {"RECEIVER", "WHICH PLAN?", "WHICH ROUTE?", "SCAN", "SCAN MENU", "REPEAT", "FINISH SCAN?", "WALK",
                      "REFRESH WALK", "REFRESH", "WALK MENU", "FINISH WALK?", "INFORMATION", "USB DISK", "DISK REMOVED",
                      "BATTERY", "RADIO", "READING"}
    texts = {text for _, screen in shots.values() for text in screen.split("|")}
    assert texts >= {"ALL MEASURED", "GET READY", "STAND STILL", "WAITING", "OTHER SITE", "NOTHING SAVED", "SAVING",
                     "PLEASE WAIT", "NO PLAN", "PLAN REFUSED", "MAP REFUSED", "NO MAP", "NO ROUTE", "OTHER PERIOD",
                     "ROUTE FINISHED", "SAVED", "NOT SAVED", "no frames", "BATTERY WEAK", "RADIO FAILED",
                     "MEMORY FAILED", "MEMORY FULL", "NO NEW FILE", "there is not enough", "an earlier copy",
                     "and 2 more", "10:04:32", "node 40000", "next 999", "of 999", "y 1990.0", "1 -71 !"}


@pytest.mark.parametrize("seed", range(12))
def test_random_presses_on_random_sites(host, tmp_path, seed):
    rng = random.Random(seed)
    width, height = (round(10 ** rng.uniform(0.5, rng.choice([2, 6])), 1) for _ in range(2))
    places = [(rng.choice([0, rng.random(), 1]) * width, rng.choice([0, rng.random(), 1]) * height) for _ in range(9)]
    far = [(rng.uniform(-1.9e6, 1.9e6), rng.uniform(-1.9e6, 1.9e6)) for _ in range(3)]
    files = {"plan.csv": plan_file("n" * rng.randint(1, 40), width, height, frames=rng.choice([1, 5, 1000]),
                                   nodes=places),
             "route.csv": route_file(rng.sample(places + far, 12))}
    if seed % 3:
        files["map.bin"] = map_file(width, height)
    pressed = [rng.choice(["up", "middle", "middle", "down"]) for _ in range(120)]
    buttons = [event for i, button in enumerate(pressed) for event in tap(S + i * 700_000, button)]
    heard = hears(range(22), rng.sample([1, 2, 3, 4], 3))
    take(host, tmp_path, files, [*rng.choice([OPENED, WALK, REFRESH]), *heard, *buttons],
         {S + i * 700_000 + 600_000: str(i) for i in range(120)}, "--seed", seed)


# --- by hand ---------------------------------------------------------------------------------------------------------

def test_pixels_worked_out_by_hand(host, tmp_path):
    """The S of SCAN in the upper left corner, in twice the size, and the parts of the picture around it."""
    shot = take(host, tmp_path, FILES, OPENED, at(0))
    x, y = shot.text("SCAN")
    letter = [".###.", "#...#", "#....", ".###.", "....#", "#...#", ".###."]
    assert ["".join("#" if tuple(shot.pixels[y + 2 * row, x + 2 * column]) == WHITE else "." for column in range(5))
            for row in range(7)] == letter
    assert tuple(shot.pixels[0, 0]) == tuple(shot.pixels[21, 239]) == tuple(shot.pixels[184, 0]) == BAR
    assert tuple(shot.pixels[239, 239]) == BAR
    assert not shot.pixels[22].any() and not shot.pixels[183].any()  # black next to the bars


def test_the_signs_of_the_buttons(host, tmp_path):
    """Yellow where a button does something: a triangle upwards, a circle, a triangle downwards."""
    menu = take(host, tmp_path, FILES, [], S)
    widths = [int(((row[:19] - np.array(YELLOW, int)).__abs__().max(axis=1) < 8).sum())
              for row in menu.pixels[184:].astype(int)]
    signs = [[n for n in widths[i:i + 18] if n] for i in (0, 18, 36)]
    assert signs[0] == sorted(signs[0]) and signs[2] == sorted(signs[2], reverse=True) and signs[0][0] < signs[0][-1]
    assert signs[1] == signs[1][::-1] and max(signs[1]) == 11
    ready = take(host, tmp_path, FILES, OPENED, at(0))
    assert not (ready.pixels[184:202, :19] == ready.pixels[204 + 7, 9]).all(axis=2).any()  # `-`: no yellow


def test_a_map_thinner_than_a_millimetre(host, tmp_path):
    """Made by hand: the program has no such area. The dot stands in its middle."""
    for width, height in ((0.0001, 20.0), (20.0, 0.0001), (0.0001, 0.0001)):
        shot = take(host, tmp_path, {"map.bin": map_file(width, height)}, [*WALK, *STARTED, *hears(range(6))], at(5))
        x0, y0, x1, y1 = shot.boxes["area"]
        assert (x1 - x0 < 2, y1 - y0 < 2) == (width < height, height < width)


def test_a_place_1000_km_away(host, tmp_path):
    """Its x is wider than a column, and the y beside it is short."""
    plan = plan_file(width=1.5e6, height=20.0, nodes=[(1e6, 5.0)])
    shot = take(host, tmp_path, {"plan.csv": plan}, OPENED, S)
    (x, x_row), (y, y_row) = shot.text("x 1000000.0"), shot.text("y 5.0")
    assert x_row == y_row and y >= x + 11 * 12 + 5


@pytest.mark.parametrize("place", [(0, 0), (390, 0), (0, 25), (390, 25), (97.5, 12.5), (292.5, 25)])
def test_the_dot_stands_where_the_node_is(host, tmp_path, place):
    """Of a very wide site, and of the same one turned."""
    x, y = place
    for width, height, node in ((390.0, 25.0, (x, y)), (25.0, 390.0, (y, x))):
        shot = take(host, tmp_path, {"plan.csv": plan_file(width=width, height=height, nodes=[node])}, OPENED, S)
        x0, y0, x1, y1 = shot.boxes["area"]
        assert shot.dot() == pytest.approx((x0 + (x1 - x0) * node[0] / width, y1 - (y1 - y0) * node[1] / height), abs=1)
        assert (x1 - x0) / width == pytest.approx((y1 - y0) / height, abs=1 / 25)  # one scale


def test_the_arrow_points_where_the_person_faces(host, tmp_path):
    """Direction 1 is +x, then a quarter turn to the left each time: up, left, down."""
    skip = [event for i in range(1, 4) for event in tap(i * S, "down", "middle")]
    shots = take(host, tmp_path, FILES, [*OPENED, *skip], {i * S + S - 1: str(i) for i in range(4)})
    for shot, towards in zip(shots, ((1, 0), (0, -1), (-1, 0), (0, 1)), strict=True):
        arrow = shot.with_color(shot.colors["arrow"]) - shot.dot()
        along, across = arrow @ towards, arrow @ (towards[1], towards[0])
        assert along.min() == 5 and along.max() == 20 and across.mean() == 0  # from the edge of the dot on
        assert (along == 20).sum() == 1 and (along == 12).sum() == 9  # the tip, and the widest place of its head


def find(shot, text):
    """Where this text stands in the picture of the site, in size 2 and in any one colour on black."""
    x0, y0, x1, y1 = shot.boxes["picture"]
    wanted = letters(text, 2)
    height, width = wanted.shape
    is_lit = shot.pixels.any(axis=2)
    return [(x + width / 2, y + height / 2) for y in range(y0, y1 - height + 2) for x in range(x0, x1 - width + 2)
            if (is_lit[y:y + height, x:x + width] == wanted).all()]


def test_the_numbers_of_the_stations_in_the_picture(host, tmp_path):
    """Outside the corners, as in the plan: 1 lower left, 2 lower right, 3 upper left, 4 upper right. The dot and the
    arrow are never in their way."""
    skip = [event for i in range(1, 4) for event in tap(i * S, "down", "middle")]
    for width, height in ((30.0, 20.0), (390.0, 25.0), (25.0, 390.0)):
        for node in ((0.0, 0.0), (width, height), (width / 2, height / 2)):
            host.ok("format", str(512 * 1024))
            for shot in take(host, tmp_path, {"plan.csv": plan_file(width=width, height=height, nodes=[node])},
                             [*OPENED, *skip], {i * S + S - 1: str(i) for i in range(4)}):
                x0, y0, x1, y1 = shot.boxes["area"]
                (one,), (two,), (three,), (four,) = (find(shot, number) for number in "1234")
                assert one[0] < x0 and three[0] < x0 and two[0] > x1 and four[0] > x1
                assert one[1] > y1 and two[1] > y1 and three[1] < y0 and four[1] < y0


def test_the_next_checkpoint_is_yellow(host, tmp_path):
    """At (15, 15) in an area of 30 x 20 m, where others stand too, with its number beside it. The others are white:
    blue is for the stations."""
    files = {**FILES, "route.csv": route_file([(0.0, 0.0), (15.0, 15.0), (15.0, 15.0), (15.1, 15.0), (30.0, 0.0)])}
    events = [*WALK, *STARTED, *hears(range(9)), *tap(at(3), "middle"), *tap(at(4), "middle")]
    shot = take(host, tmp_path, files, events, at(8))
    x0, y0, x1, y1 = shot.boxes["area"]
    x, y = (x0 + x1) // 2, round(y1 - (y1 - y0) * 0.75)
    yellow = shot.with_color((255, 211, 0))
    mark = yellow[(abs(yellow - (x, y)) <= 5).all(axis=1)]
    assert len(mark) == 49 and mark.mean(axis=0) == pytest.approx((x, y), abs=1)
    (number,) = find(shot, "3")
    assert np.hypot(*(np.array(number) - (x, y))) < 22
    assert len(shot.with_color((255, 255, 255))) >= 2 * 25  # checkpoints 1 and 5
    assert not len(shot.with_color((74, 154, 255)))


@pytest.mark.parametrize("place", [(0.0, 0.0), (30.0, 0.0), (0.0, 20.0), (30.0, 20.0), (15.0, 10.0), (20.0, 7.0)])
def test_the_number_of_the_next_checkpoint_covers_nothing(host, tmp_path, place):
    """In every corner, and where the person stands."""
    files = {**FILES, "route.csv": route_file([place, (15.0, 20.0), (0.0, 10.0)])}
    shot = take(host, tmp_path, files, [*WALK, *STARTED, *hears(range(9))], at(8))
    x0, y0, x1, y1 = shot.boxes["area"]
    (number,) = find(shot, "1")
    assert x0 < number[0] - 6 and number[0] + 6 <= x1 and y0 < number[1] - 8 and number[1] + 8 <= y1
    assert np.ptp(shot.with_color(shot.colors["dot"]), axis=0).tolist() == [8, 8]  # the dot is whole


@pytest.mark.parametrize("seed", range(8))
def test_the_number_stands_at_its_own_checkpoint(host, tmp_path, seed):
    """A route in narrow zigzags. No other checkpoint is nearer to the number, or there is no number."""
    rng = random.Random(seed)
    route = [(5.0 + 1.5 * i + rng.random(), rng.uniform(2, 8) if i % 2 else rng.uniform(8, 18)) for i in range(14)]
    files = {**FILES, "route.csv": route_file(route)}
    presses = [event for i in range(8) for event in tap(at(3 + i), "middle")]
    shots = {at(3 + i, 0.9): str(i) for i in range(8)}
    found = 0
    for i, shot in enumerate(take(host, tmp_path, files, [*WALK, *STARTED, *hears(range(12)), *presses], shots)):
        x0, y0, x1, y1 = shot.boxes["area"]
        marks = [np.array((x0 + (x1 - x0) * x / 30, y1 - (y1 - y0) * y / 20)) for x, y in route]
        for number in find(shot, str(i + 2)):
            found += 1
            half = np.array((6 * len(str(i + 2)), 8))
            away = [np.hypot(*np.maximum(abs(mark - number) - half, 0)) for mark in marks]
            others = [a for mark, a in zip(marks, away, strict=True)
                      if (shot.pixels[tuple(mark.round().astype(int))[::-1]] == 255).all()]
            assert len(others) >= 2 and away[i + 1] <= min(others) + 1.5  # they stand on whole pixels
    assert found >= 4


# --- what must not move ----------------------------------------------------------------------------------------------

def places(shot, *texts):
    return [shot.text(text) for text in texts]


def test_nothing_moves_when_a_note_comes_and_goes(host, tmp_path):
    for start, files in ((WALK, FILES), (REFRESH, {name: FILES[name] for name in ("plan.csv", "route.csv")})):
        host.ok("format", str(512 * 1024))
        events = [*start, *STARTED, *hears(range(9)), *tap(at(5), "middle")]
        with_note, without = take(host, tmp_path, files, events, {at(5) + S: "1", at(5) + 4 * S: "2"})
        assert with_note.text("pressed 1")
        same = "next", "of 7", "-71", "-64"
        assert places(with_note, *same) == places(without, *same)
        assert with_note.boxes == without.boxes


def test_nothing_moves_when_a_measurement_begins(host, tmp_path):
    events = [*OPENED, *hears(range(9), (1, 2)), *tap(at(1), "middle")]
    shots = take(host, tmp_path, FILES, events, {at(1, 0.9): "1", at(2, 0.9): "2", at(4, 0.9): "3"})
    assert shots[0].text("GET READY")[1] == shots[1].text("STAND STILL")[1] == shots[2].text("STAND STILL")[1]
    assert shots[1].text("1 of 5")[1] == shots[2].text("3 of 5")[1]
    assert shots[2].text("silent 3 4")


def test_a_picture_needs_a_folder(host, tmp_path):
    for options in ((), ("--shots", tmp_path / "missing")):
        shown = host.run("receiver", *map(str, options), data=b"5 shot a\n")
        assert shown.returncode == 1 and b"error: the picture cannot be written: shot a" in shown.stdout


def test_the_tests_and_the_board_draw_with_the_same_library():
    pin = re.search(r"\sadafruit-gfx \S+ ([0-9a-f]{40})\n", (TESTS / "setup.sh").read_text())[1]
    assert f"/Adafruit-GFX-Library.git#{pin}\n" in (TESTS.parent / "platformio.ini").read_text()
