"""The four stations with a fake radio: they find one common cycle, whatever happened before.

The world is made up here. Times are in periods of the plan, unless they are called `us`.
"""
import collections
import concurrent.futures
import itertools
import random
import subprocess

import pytest

AIR = 41_216  # us, a frame of the plan below
PLAN = """\
#lorasim-plan,1
#site,32a93ba7
#name,example
#area,20.0,10.0
#station,1,0.0,0.0
#station,2,20.0,0.0
#station,3,0.0,10.0
#station,4,20.0,10.0
#radio,868100000,7,125000,13.0,10
#period,{}
#frames,2
node,x_m,y_m
1,0.0,0.0
"""
ON = [(0, "on 3"), (3, "on 1"), (6, "on 4"), (9, "on 2")]


class Site:
    """Four stations and a plan with this period, in ms."""

    def __init__(self, program, folder, period):
        self.program, self.period = program, period * 1000
        self.plan = folder / f"plan-{period}.csv"
        self.plan.write_text(PLAN.format(period), newline="\n")

    def play(self, events, *options):
        """`events`: (time, event). Returns every frame as (its end in us, station, counter)."""
        lines = "".join(f"{round(t * self.period)} {event}\n" for t, event in events)
        r = subprocess.run([self.program, "stations", self.plan, *map(str, options)], input=lines, capture_output=True,
                           text=True, timeout=60)
        assert r.returncode == 0, (r.stdout[-200:], r.stderr)
        frames = []
        for t, station, data in map(str.split, r.stdout.splitlines()):
            raw = bytes.fromhex(data)
            assert len(raw) == 10 and raw[:5] == bytes([0x32, 0xA9, 0x3B, 0xA7, int(station)]) and raw[9] == 185
            frames.append((int(t), int(station), int.from_bytes(raw[5:9], "big")))
        return frames

    def shortest_gap(self, frames):
        """Between two frames of one station."""
        last, gap = {}, float("inf")
        for t, station, _ in frames:
            gap = min(gap, t - last.get(station, float("-inf")))
            last[station] = t
        return gap / self.period

    def in_order_since(self, frames):
        """From when on every station sends once in every cycle, at its place, until the end."""
        cycles = collections.defaultdict(dict)
        for t, station, counter in frames:  # the frame of station s ends (2s - 1) / 8 of the period after the begin
            cycles[counter][station] = t - (2 * station - 1) * self.period / 8
        since, counter = None, frames[-1][2] - 1  # the last cycle may be cut
        while len(cycles.get(counter, ())) == 4:
            begins = cycles[counter].values()
            if max(begins) - min(begins) > 2000 or (since and abs(since - min(begins) - self.period) > 1000):
                break
            since, counter = min(begins), counter - 1
        assert since is not None, "not in order at the end"
        # A frame of another cycle after that would lie between the frames of the common one.
        late = [t for t, *_ in frames if t > since]
        assert min(b - a for a, b in zip(late, late[1:], strict=False)) > self.period / 4 - 2000
        return since / self.period


@pytest.fixture
def site(fwhost, tmp_path):
    return lambda period: Site(fwhost, tmp_path, period)


def clocks(rng):
    """Mostly clocks at the ends of what they may be off."""
    worst = rng.random() < 0.7
    return "--ppm", ",".join(str(rng.choice((-40, 40)) if worst else rng.randint(-40, 40)) for _ in range(4))


def in_parallel(job, seeds):
    with concurrent.futures.ThreadPoolExecutor(4) as pool:
        return list(pool.map(lambda seed: job(random.Random(seed), "--seed", seed), range(seeds)))


# --- one station -----------------------------------------------------------------------------------------------------

def test_a_station_alone(site):
    """It listens for 1 to 2 periods, begins at counter 0, and keeps the same place in every cycle."""
    s = site(4122)
    begins = []
    for seed in range(20):
        frames = s.play([(0, "on 2"), (400, "end")], "--seed", seed)
        t, station, counter = frames[0]
        assert (station, counter) == (2, 0)
        begins.append((t - 1_545_750) / s.period)  # the example of the document: station 2 at 4122 ms
        assert all(u - t == c * s.period for u, _, c in frames)
        assert 260 < len(frames) < 335  # one turn in 4 is left out, 300 are expected
    assert 1 <= min(begins) < 1.3 and 1.7 < max(begins) <= 2


def test_a_station_pulled_forward_does_not_send_too_often(site):
    """One frame of station 1, a little ahead, comes just before a turn of station 2. The turn may come earlier by up to
    1/1000 of the period, the tolerance of the duty cycle. After that it is left out."""
    s = site(4122)
    for seed in range(5):
        on, end = (0, "on 2"), (30, "end")
        before, turn = next(pair for pair in itertools.pairwise(s.play([on, end], "--seed", seed))
                            if pair[1][2] - pair[0][2] == 1 and pair[0][2] > 5)
        for pull in (0.0005, 0.0008, 0.00095, 0.00105, 0.0015, 0.002):  # periods
            place = turn[0] / s.period - pull  # station 1 ends its frame 1/4 of a period earlier
            frames = s.play([on, (place - 1 / 4, f"foreign {frame(turn[2], station=1)}"), end], "--seed", seed)
            assert before in frames and s.shortest_gap(frames) >= 0.999
            sent = [t for t, _, counter in frames if counter == turn[2]]
            assert [round(t / s.period - place, 5) for t in sent] == ([0] if pull < 0.0009 else [])
            assert {round((t / s.period - place) % 1, 4) % 1 for t, *_ in frames if t > turn[0]} == {0}


def test_the_frame_of_station_1_can_begin_before_its_cycle(site):
    """At 200 ms it ends 25 ms after the cycle has begun and lasts 41 ms, so the first turn is that of cycle 1."""
    s = site(200)
    assert {s.play([(0, "on 1"), (9, "end")], "--seed", seed)[0][2] for seed in range(20)} == {1}
    assert {s.play([(0, "on 2"), (9, "end")], "--seed", seed)[0][2] for seed in range(20)} == {0}


def test_a_fast_clock(site):
    """100 millionths too fast: after 10,000 cycles of 4122 ms it is a cycle ahead."""
    s = site(4122)
    frames = s.play([(0, "on 3"), (10_010, "end")], "--ppm", "0,0,100,0")
    (t0, _, c0), (t1, _, c1) = frames[0], next(f for f in frames if f[2] >= 10_000)
    assert abs((t1 - t0) - (c1 - c0) * 4_121_587.84) < 100  # 4,122,000 / 1.0001


# --- four stations ---------------------------------------------------------------------------------------------------

@pytest.mark.parametrize("period", [412, 200])  # at 200 ms a frame lasts a fifth of the period
@pytest.mark.parametrize("capture", [(), ("--capture",)])
def test_all_at_once(site, period, capture):
    """In the same moment or nearly. The limit is 600 periods."""
    s = site(period)

    def play(rng, *options):
        spread = rng.choice((0, 0, 0.5, 5))
        on = sorted((rng.uniform(0, spread), f"on {n}") for n in rng.sample(range(1, 5), 4))
        frames = s.play([*on, (400, "end")], *options, *clocks(rng), *capture)
        assert s.shortest_gap(frames) >= 0.999
        return s.in_order_since(frames)
    assert max(in_parallel(play, 250)) < 300


def test_one_after_the_other(site):
    s = site(412)

    def play(rng, *options):
        t, on = 0, []
        for n in rng.sample(range(1, 5), 4):
            t += rng.uniform(2.5, 40)
            on.append((t, f"on {n}"))
        return s.in_order_since(s.play([*on, (t + 100, "end")], *options, *clocks(rng))) - t
    assert max(in_parallel(play, 200)) < 35


def test_one_comes_back(site):
    """After a short or a long time, to three that are in step."""
    s = site(412)

    def play(rng, *options):
        order = rng.sample(range(1, 5), 4)
        off = rng.uniform(100, 101)
        back = off + rng.choice((rng.uniform(0.1, 3), rng.uniform(3, 40), rng.uniform(40, 200)))
        n = rng.choice(order)
        on = [(3 * i, f"on {m}") for i, m in enumerate(order)]
        frames = s.play([*on, (off, f"off {n}"), (back, f"on {n}"), (back + 40, "end")], *options, *clocks(rng))
        assert min(t for t, m, _ in frames if m == n and t > back * s.period) < (back + 5) * s.period
        assert not [t for t, m, _ in frames if m == n and off * s.period < t < back * s.period]
        return s.in_order_since(frames) - back
    assert max(in_parallel(play, 200)) < 11


@pytest.mark.parametrize("period", [412, 200])
@pytest.mark.parametrize("group", [1, 2])
@pytest.mark.parametrize("capture", [(), ("--capture",)])
def test_two_groups_meet(site, period, group, capture):
    """Two pairs, or one station and three, at any distance of their cycles. The limit is 600 periods."""
    s = site(period)

    def play(rng, *options):
        order = rng.sample(range(1, 5), 4)
        on = [(rng.uniform(0, 40), f"on {n}") for n in order]
        together = rng.uniform(100, 101)
        events = [(0, "apart " + ",".join(map(str, order[:group]))), *sorted(on), (together, "together"),
                  (together + 400, "end")]
        frames = s.play(events, *options, *clocks(rng), *capture)
        assert s.shortest_gap(frames) >= 0.999
        return s.in_order_since(frames) - together
    assert max(in_parallel(play, 80)) < 300


def test_on_and_off_at_any_moment(site):
    s = site(412)

    def play(rng, *options):
        t, events, on = 0, [], set()
        for _ in range(rng.randrange(5, 40)):
            t += rng.uniform(0, rng.choice((0.05, 1, 10)))
            n = rng.randint(1, 4)
            events.append((t, f"{'off' if n in on else 'on'} {n}"))
            on ^= {n}
        for n in {1, 2, 3, 4} - on:
            t += rng.uniform(0, 2)
            events.append((t, f"on {n}"))
        return s.in_order_since(s.play([*events, (t + 400, "end")], *options, *clocks(rng))) - t
    assert max(in_parallel(play, 200)) < 300


def test_frames_almost_a_quarter_of_the_period_long(site):
    """At 175 ms only 2.5 ms lie between the frames of two stations."""
    s = site(175)

    def play(rng, *options):
        return s.in_order_since(s.play([*ON, (300, "end")], *options, *clocks(rng)))
    assert max(in_parallel(play, 40)) < 100


def test_three_stations(site):
    """Each leaves out one turn in 32: 97 % of the turns are used. The fourth was there at first."""
    s = site(412)
    frames = s.play([*ON, (60, "off 4"), (5100, "end")], "--ppm", "40,-40,-40,40")
    late = [f for f in frames if f[0] > 100 * s.period]
    for n in (1, 2, 3):
        assert 4700 < sum(m == n for _, m, _ in late) < 4910  # 4844 are expected
    assert all(b[0] - a[0] > AIR for a, b in zip(late, late[1:], strict=False))


def test_days(site):
    """The clock of the board passes 2^32 us after 72 minutes; nothing happens then, nor later."""
    s = site(4122)
    end = 3 * 86_400_000 / 4122
    frames = s.play([*ON, (end - 200, "off 2"), (end - 100, "on 2"), (end, "end")], "--ppm", "-40,40,-40,40")
    assert s.in_order_since(frames) < end - 100 + 11
    frames = [f for f in frames if f[0] < (end - 200) * s.period]
    assert s.in_order_since(frames) < 40 and s.shortest_gap(frames) >= 0.999


# --- other frames ----------------------------------------------------------------------------------------------------

def frame(counter, station=4, site="32A93BA7"):
    return f"{site}{station:02X}{counter % 2 ** 32:08X}B9"


def test_frames_that_are_not_ours(site):
    """Another site, a wrong checksum, no station, too short: as if nothing had come."""
    s = site(412)
    wrong = [f"foreign {frame(900, site='32A93BA8')}", f"damaged {frame(900)}", f"foreign {frame(900, station=0)}",
             f"foreign {frame(900, station=5)}", f"foreign {frame(900)[:-2]}", "damaged 00"]
    quiet = s.play([*ON, (100, "end")])
    assert s.play([*ON, *((20 + 1.37 * i, event) for i, event in enumerate(wrong * 5)), (100, "end")]) == quiet


def test_a_higher_counter_is_followed(site):
    """Two frames of a station far ahead. The end of the frame gives the cycle: that of station 4 ends 7/8 after it."""
    s = site(412)
    frames = s.play([*ON, (50, f"foreign {frame(900)}"), (53, f"foreign {frame(903)}"), (100, "end")])
    assert s.in_order_since(frames) < 55
    t, station, counter = frames[-1]
    assert abs(t / s.period - (50 - 7 / 8 + counter - 900 + (2 * station - 1) / 8)) < 0.01


def test_the_counter_overflows(site):
    s = site(412)
    events = [(50 + i, f"foreign {frame(2 ** 32 - 30 + i)}") for i in range(3)]
    frames = [f for f in s.play([*ON, *events, (100, "end")]) if f[0] > 60 * s.period]
    assert [c for _, n, c in frames if n == 1] == [c % 2 ** 32 for c in range(2 ** 32 - 19, 2 ** 32 + 21)]
    frames = [(t, n, (c + 100) % 2 ** 32) for t, n, c in frames]
    assert s.in_order_since(frames) < 62


# --- the board is held up --------------------------------------------------------------------------------------------

def test_a_turn_missed_is_left_out(site):
    """1 ms late is in time. Later the frame does not go out late but not at all, and the next one is in its place."""
    s = site(412)
    quiet = s.play([*ON, (100, "end")])
    assert s.play([*ON, (50.3, "late 3 1000"), (100, "end")]) == quiet
    for us, lost in ((1001, 1), (50_000, 1), (430_000, 2)):
        frames = s.play([*ON, (50.3, f"late 3 {us}"), (100, "end")])
        assert len(quiet) - len(frames) == lost
        assert {(n, c) for _, n, c in frames} < {(n, c) for _, n, c in quiet}
        assert s.in_order_since(frames) < 54


# --- the command -----------------------------------------------------------------------------------------------------

def test_wrong_input_is_refused(fwhost, tmp_path, site):
    plan = site(412).plan

    def refused(*args, lines=""):
        r = subprocess.run([fwhost, "stations", *args], input=lines, capture_output=True, text=True, timeout=60)
        return r.returncode == 1 and r.stdout.startswith("error: ")
    assert refused(tmp_path / "none.csv")
    for options in (["--seed"], ["--seed", "x"], ["--ppm", "1,2,3"], ["--ppm", "1,2,3,x"], ["--battery", "-1"], ["x"]):
        assert refused(plan, *options)
    for lines in ("5 on 0\n", "5 on\n", "on 1\n", "5 on 1\n4 end\n", "5 what\n", "5 foreign 1\n", "5 apart 5\n"):
        assert refused(plan, lines=lines), lines
    plan.write_text(PLAN.format(100), newline="\n")
    assert refused(plan)
