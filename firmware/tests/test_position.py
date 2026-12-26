"""The live position: the worked examples of docs/device-files.md, short walks worked out by hand, the firmware's own
random numbers, and whole walks beside the desktop program."""
import itertools
import math
import subprocess

import numpy as np
import pytest
from test_map import map_file, with_checksum

from lorasim.device_map import parse_device_map
from lorasim.live_position import PARTICLE, LivePosition

NX, NY = 101, 51  # of the worked example: one cell per metre
# RSSI and variance of the stations 1 to 3 in the two cells it needs.
CELLS = {1209: ((-66.25, -57, -72), (12, 7.5, 11)), 2054: ((-63, -64.5, -70), (9, 8, 10))}
STAY = [0.5]  # the numbers of a step for a particle that stands and goes on standing
STRAIGHT = [0, 0, 0.5, 0, 0]  # for one that walks straight on


def map_with(rssi, variance, **changes):
    """A map of 100 m x 50 m with these grids, in dBm and dB²: [station, cell]."""
    corners = {"x1": 0.0, "y1": 0.0, "x2": 100.0, "y2": 0.0, "x3": 0.0, "y3": 50.0, "x4": 100.0, "y4": 50.0}
    numbers = {"width": 100.0, "height": 50.0, "nx": NX, "ny": NY, "usable": 7, "correlation": 20.0, "noise": 6.0,
               "leg": 50.0, "frames": 2, "period": 2000, **corners} | changes
    grids = [np.round(np.asarray(grid) * 100).astype(kind).tobytes() for grid, kind in ((rssi, "<i2"),
                                                                                       (variance, "<u2"))]
    return with_checksum(map_file(**numbers)[:128] + b"".join(grids))


@pytest.fixture
def example():
    rssi, variance = np.zeros((2, 4, NX * NY))
    for cell, (levels, variances) in CELLS.items():
        rssi[:3, cell], variance[:3, cell] = levels, variances
    return lambda **changes: map_with(rssi, variance, **changes)


@pytest.fixture
def position(fwhost, tmp_path):
    """Runs `fwhost position`. The result is its lines, and the particles afterwards; or the reason of a refusal."""
    def run(content, updates, seed=None, numbers=None, particles=None):
        (tmp_path / "map.bin").write_bytes(content)
        options = ["--dump", tmp_path / "dump.bin"]
        if seed is not None:
            options += ["--seed", str(seed)]
        for name, values in (("--numbers", numbers), ("--particles", particles)):
            if values is not None:
                (tmp_path / name).write_bytes(np.array(values, "<f4").tobytes())
                options += [name, tmp_path / name]
        lines = "".join(" ".join("-" if level is None else str(level) for level in one) + "\n" for one in updates)
        r = subprocess.run([fwhost, "position", tmp_path / "map.bin", *options], input=lines, capture_output=True,
                           text=True, timeout=60)
        if r.returncode != 0:
            assert r.returncode == 1 and r.stdout.startswith("error: ") and r.stdout.count("\n") == 1
            return r.stdout[len("error: "):-1]
        return [line.split(" ") for line in r.stdout.splitlines()], np.fromfile(tmp_path / "dump.bin", PARTICLE)
    return run


def particle(x, y, direction=0, speed=0, turn=0, offset=0, half=0, logw=0, error=(0, 0, 0, 0), var=(0, 0, 0, 0)):
    return [x, y, direction, speed, turn, offset, half, logw, *error, *var]


NOBODY = [None] * 4


def test_the_worked_example(position, example):
    before = [particle(30, 20, 0, 1, 0.2, 2, 3, 0, (1, -2, 0.5, 0), (3, 4, 5, 0)),
              particle(98.5, 10, 0, 1.5, -0.3, -1, 5, -0.5, (0, 1, -1, 0), (2, 3, 4, 0))]
    # The second particle ends its leg: five uniform numbers more.
    numbers = [*STRAIGHT, 0, 0, 0.5, *[0.5] * 5, 0, 0]
    lines, after = position(example(), [[-60.5, -62.0, None, -70.0]], numbers=numbers, particles=before)
    [[x, y, heard]] = lines
    assert (float(x), float(y)) == pytest.approx((56.7853, 16.6488), abs=1e-3)
    assert heard == "2"  # station 4 is received, but the map does not know it
    want = [particle(34, 20, 0, 1, 0.2, 2, 3, 0, (1.9604, -1.8741, 0.4094, 0), (2.7207, 2.8194, 6.6484, 0)),
            particle(98.0843, 10.5747, 2.8501, 1, -0.3, -1, 5, -0.5947, (0.9033, 0.4384, -0.9652, 0),
                     (1.8548, 2.1324, 4.4793, 0))]
    for got, expected in zip(after, want, strict=True):
        assert np.array([got]).view("f4") == pytest.approx(expected, abs=1e-3)

    assert position(example(), [NOBODY], numbers=numbers[:-1], particles=before) == "there are too few random numbers"
    assert "not between 0 and 1" in position(example(), [NOBODY], numbers=[0, 0, 1.0, 0, 0, *numbers[5:]],
                                             particles=before)


def test_the_example_of_copying(position, example):
    """Weights 0.1, 1, 0, 0.3 and 0.1: afterwards the particles are copies of 2, 2, 2, 4 and 2."""
    before = [particle(10 * n, 10, offset=n, half=1, logw=math.log(w) if w else -500)
              for n, w in enumerate((0.1, 1, 0, 0.3, 0.1), 1)]
    changes = [1, -15, 2, *[0] * 12]  # of offset, half and turn: 0.1 dB, 0.1 dB and 0.02 rad for each 1
    lines, after = position(example(), [NOBODY], numbers=[*STAY * 5, 0.5, *changes], particles=before)
    assert lines[0][2] == "0"
    assert float(lines[0][0]) == pytest.approx((1 + 20 + 12 + 5) / 1.5, abs=1e-3)
    assert after["x"].tolist() == [20, 20, 20, 40, 20]
    assert after["log_weight"].tolist() == [0] * 5
    assert after["offset"] == pytest.approx([2.1, 2, 2, 4, 2])
    assert after["half_loss"] == pytest.approx([0.5, 1, 1, 1, 1])  # |1 - 1.5|
    assert after["turn"] == pytest.approx([0.04, 0, 0, 0, 0])


def test_how_people_walk(position, example):
    """The constants of the document in one step of 4 s: STAND 17 s, STAND_SHARE 0.3, WANDER 0.15 m, 0.03 rad and
    0.03 m/s after one second, so twice as much here, and the speed from 0.5 to 1.5 m/s."""
    go_on = [0.5, 0.5, 0.25, 0, 0]  # towards the middle of the area with 0.75 m/s
    steps = [
        # A stop ends with the probability 1 - exp(-4 / 17) = 0.20966, here after 2 s.
        ((30, 25, 0), [0.2097], (30, 25, 0, 0)),
        ((30, 25, 0), [0.2096, 0.5, *go_on], (31.5, 25, 0, 0.75)),
        # A leg ends with the probability 1 - exp(-4 / 50) = 0.07688, and 3 of 10 end with a stop.
        ((30, 25, 1), [0, 0, 0.0768, 0.5, 0.2999], (32, 25, 0, 0)),
        ((30, 25, 1), [0, 0, 0.0768, 0.5, 0.3001, *go_on], (33.5, 25, 0, 0.75)),
        ((30, 25, 1), [0, 0, 0.0769, 0, 0], (34, 25, 0, 1)),
        # 3.52 m in the direction 0.06: 3.5137 along x, 0.2111 along y; then 0.3 m more and less.
        ((30, 20, 1), [1, -2, 0.5, 1, -1], (33.8137, 19.9111, 0.06, 0.88)),
        ((30, 20, 1.47), [0, 1, 0.5, 0, 0], (36, 20, 0, 1.5)),
        ((30, 20, 0.52), [0, -1, 0.5, 0, 0], (32, 20, 0, 0.5))]
    before = [particle(x, y, speed=speed) for (x, y, speed), _, _ in steps]
    _, after = position(example(), [NOBODY], numbers=[n for _, numbers, _ in steps for n in numbers], particles=before)
    for got, (_, numbers, wanted) in zip(after, steps, strict=True):
        assert got.tolist()[:4] == pytest.approx(wanted, abs=1e-4), numbers


@pytest.mark.parametrize("weight, after", [(0.156, [1, 2, 3, 4]), (0.154, [1, 1, 3, 1])])
def test_when_particles_are_copied(position, example, weight, after):
    """Four particles with the weights 1, w, w and w: (1 + 3 w)² is below 0.5 * 4 * (1 + 3 w²) when w is below 0.1547.
    With w = 0.154 the marks stand at 0.183, 0.548, 0.914 and 1.279, and the stretches end at 1, 1.154, 1.308, 1.462."""
    before = [particle(10, 10, offset=n, logw=math.log(w)) for n, w in enumerate((1, weight, weight, weight), 1)]
    copying = [0.5, *[0] * 12] if after != [1, 2, 3, 4] else []
    _, particles = position(example(), [NOBODY], numbers=[*STAY * 4, *copying], particles=before)
    assert particles["offset"].tolist() == after
    assert particles["log_weight"] == pytest.approx([0] * 4 if copying else [0, *[math.log(weight)] * 3])


def test_marks_left_over_by_rounding(position, example):
    """Weights 1, 0, 0, 0 and 1, and the largest random number below 1. In 32 bits 4 + u is 5, so the last of the five
    marks, 0.4 apart, stands at 2, the end of the line, where no particle is. It belongs to the last one."""
    before = [particle(10, 10, offset=n, logw=logw) for n, logw in enumerate((0, -500, -500, -500, 0), 1)]
    _, after = position(example(), [NOBODY], numbers=[*STAY * 5, 1 - 2**-24, *[0] * 15], particles=before)
    assert after["offset"].tolist() == [1, 1, 5, 5, 5]


def test_the_mean_stays_inside_the_area(position, example):
    """All particles stand in the corner (100, 50), and so does their mean, however it is rounded."""
    rng = np.random.default_rng(1)
    for _ in range(10):
        before = [particle(100, 50, logw=logw) for logw in rng.uniform(-1, 0, 50)]
        [[x, y, _]], _ = position(example(), [NOBODY], numbers=STAY * 50, particles=before)
        assert 99.9999 < float(x) <= 100 and 49.9999 < float(y) <= 50


@pytest.mark.parametrize("period, frames, steps, seconds", [
    (5000, 1, 1, 5), (5001, 1, 2, 5.001), (4000, 3, 3, 12), (100_000, 4, 60, 300)])
def test_a_long_update_is_walked_in_steps(position, example, period, frames, steps, seconds):
    """At most 60 steps of at most 5 s. The map error goes down once for the whole way."""
    content = example(width=1000.0, period=period, frames=frames)
    before = [particle(10, 20, speed=1, error=(1, 0, 0, 0))]
    lines, after = position(content, [NOBODY], numbers=STRAIGHT * steps, particles=before)
    assert float(lines[0][0]) == pytest.approx(10 + seconds, abs=1e-3)
    assert after["error"][0, 0] == pytest.approx(math.exp(-seconds / 20), abs=1e-5)
    too_few = position(content, [NOBODY], numbers=(STRAIGHT * steps)[:-1], particles=before)
    assert too_few == "there are too few random numbers"


def test_new_particles_do_not_walk_in_the_first_update(position):
    variance = np.arange(4 * NX * NY).reshape(4, -1) % 5000 / 100
    content = map_with(np.zeros((4, NX * NY)), variance, particles=100, offset=2.0, offset_sd=3.0, body1=4.0,
                       body2=10.0)
    #          x    y     direction stands speed turn offset half
    walking = [0.25, 0.5, 0.75, 0.1, 0.25, 1, -1, 0.5]
    standing = [0.5, 0.25, 0.5, 0.0625, 0, 2, 0]  # no number for the speed
    _, after = position(content, [NOBODY], numbers=[*walking, *standing] * 50)
    assert after[0].tolist()[:8] == pytest.approx((25, 25, math.pi / 2, 0.75, 0.349066, -1, 3.5, 0))
    assert after[1].tolist()[:8] == pytest.approx((50, 12.5, 0, 0, 0, 8, 2, 0))
    assert after["variance"][0] == pytest.approx(variance[:, 25 * NX + 25])
    assert after["variance"][1] == pytest.approx(variance[:, 13 * NX + 50])  # 12.5 is rounded up

    refreshed = map_with(np.zeros((4, NX * NY)), variance, particles=100, body1=4.0, body2=10.0, flags=1)
    _, after = position(refreshed, [NOBODY], numbers=[*walking[:-1], -1] * 100)
    assert after["half_loss"] == pytest.approx([3] * 100)  # |4 - 10| / 2


def xoshiro128pp(state):
    """The numbers of xoshiro128++, by its description at prng.di.unimi.it."""
    def rotated(number, left):
        return (number << left | number >> (32 - left)) % 2**32

    a, b, c, d = state
    while True:
        yield (rotated((a + d) % 2**32, 7) + a) % 2**32
        c, d = c ^ a, d ^ b
        a, b, c, d = a ^ d, b ^ c, c ^ (b << 9) % 2**32, rotated(d, 11)


def seeded(seed):
    """Its first state: two numbers of splitmix64, the lower half of each first."""
    for k in (1, 2):
        z = (seed + k * 0x9E3779B97F4A7C15) % 2**64
        z = (z ^ z >> 30) * 0xBF58476D1CE4E5B9 % 2**64
        z = (z ^ z >> 27) * 0x94D049BB133111EB % 2**64
        z ^= z >> 31
        yield from (z % 2**32, z >> 32)


@pytest.mark.parametrize("state, numbers", [
    ((1, 2, 3, 4), (641, 1573767, 3222811527, 3517856514, 836907274, 4247214768, 3867114732, 1355841295, 495546011,
                    621204420)),
    (seeded(0), (1179900579, 1938959192, 3089844957)), (seeded(1), (2146930148, 2585199205, 3670091704))])
def test_the_generator_of_this_test(state, numbers):
    """Published numbers, from the package rand_xoshiro of Rust."""
    assert tuple(itertools.islice(xoshiro128pp(state), len(numbers))) == numbers


@pytest.mark.parametrize("seed", [0, 1, 2**32 - 1])
def test_the_generator(position, example, seed):
    """New particles, with the numbers in the order in which the document names them. A number from 0 to 1 is made of
    the upper 24 bits."""
    _, particles = position(example(width=1.0, height=1.0, offset=0.0), [NOBODY], seed=seed)
    numbers = ((number >> 8) / 2**24 for number in xoshiro128pp(seeded(seed)))
    for p in particles:
        assert (p["x"], p["y"]) == (next(numbers), next(numbers))
        assert p["direction"] == pytest.approx((2 * next(numbers) - 1) * math.pi, abs=1e-6)
        assert p["speed"] == (0 if next(numbers) < 0.1 else pytest.approx(0.5 + next(numbers), abs=1e-6))
        radius, angle = math.sqrt(-2 * math.log(1 - next(numbers))), math.tau * next(numbers)
        assert p["turn"] == pytest.approx(0.349066 * radius * math.cos(angle), abs=1e-5)
        assert p["offset"] == pytest.approx(5 * radius * math.sin(angle), abs=1e-4)
        next(numbers)  # for the body loss


def test_its_own_random_numbers(position, example):
    """Step 0 with 10,000 particles, for two seeds that follow each other."""
    content = example(particles=10_000, offset=0.0, offset_sd=1.0)
    one, two = (position(content, [NOBODY], seed=seed)[1] for seed in (7, 8))
    for p in (one, two):
        columns = {"x": p["x"] / 100, "y": p["y"] / 50, "direction": p["direction"] / math.tau + 0.5}
        for name, values in columns.items():
            assert 0 <= values.min() < 0.002 and 0.998 < values.max() <= 1, name
            counts = np.histogram(values, 20, (0, 1))[0]
            assert np.sum((counts - 500) ** 2 / 500) < 55, name  # chi squared, 19 degrees of freedom: 1 in 40,000
        # The shares of a normal distribution within 1, 2 and 3 standard deviations.
        for values in (p["turn"] / math.radians(20), p["offset"]):
            assert abs(values.mean()) < 0.045
            for limit, share in ((1, 0.6827), (2, 0.9545), (3, 0.9973)):
                assert np.mean(np.abs(values) < limit) == pytest.approx(share, abs=4.5 * math.sqrt(share * (1 - share))
                                                                        / 100)
    for name in ("x", "direction", "offset"):
        assert abs(np.corrcoef(one[name], two[name])[0, 1]) < 0.045
    _, again = position(content, [NOBODY], seed=7)
    assert again.tobytes() == one.tobytes()


def test_walks_are_followed_as_well_as_by_the_program(position):
    """Somebody walks along y = 20 through a made-up map, whose RSSI goes down evenly with the distance."""
    at = np.stack([np.tile(np.arange(NX), NY), np.repeat(np.arange(NY), NX)], axis=1).astype(float)
    corners = np.array([(0, 0), (100, 0), (0, 50), (100, 50)], float)
    rssi = -40 - 0.4 * np.hypot(*(at[None] - corners[:, None]).transpose(2, 0, 1))
    content = map_with(rssi, np.full(rssi.shape, 4.0), particles=500, usable=15, offset=0.0, offset_sd=3.0, body1=0.0,
                       body2=5.0)
    way = np.stack([10 + 4 * np.arange(20.0), np.full(20, 20.0)], axis=1)
    noise = np.random.default_rng(3).normal(0, 2, (20, 4))
    levels = np.round(-40 - 0.4 * np.hypot(*(way[:, None] - corners).transpose(2, 0, 1)) + noise, 1)

    def error(places):
        return np.hypot(*(np.array(places, float) - way)[8:].T).mean()

    ours = [error([line[:2] for line in position(content, levels.tolist(), seed=seed)[0]]) for seed in range(40)]
    device_map = parse_device_map(content)
    theirs = []
    for seed in range(40):
        live = LivePosition(device_map, np.random.default_rng(seed))
        theirs.append(error([live.update(one) for one in levels]))
    chance = math.sqrt((np.var(ours) + np.var(theirs)) / 40)
    assert np.mean(ours) == pytest.approx(np.mean(theirs), abs=5 * chance)
    assert chance < 0.3, "the test itself shows nothing"


def test_absurd_maps_and_wrong_input(position, example):
    lines, _ = position(example(noise=1e-38, correlation=1e-38, offset=3e38, offset_sd=3e38), [[-60.0] * 4, NOBODY],
                        seed=1)
    assert lines == [["none", "3"], ["none", "0"]]
    assert position(example()[:-1], [NOBODY]) == "the map is damaged: it was cut or is too long"
    for update in ([-60.0] * 3, [-60.0] * 5, ["nan", 1, 1, 1], ["-60x", 1, 1, 1]):
        assert position(example(), [update]).startswith("wrong update"), update
    assert position(example(), [NOBODY], particles=[1.0] * 17).startswith("the file of the particles")
