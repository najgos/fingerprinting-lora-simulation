"""Tests of the tracker and of ``track``: on measurements made here, on odd sites, and its use of observations only."""
import dataclasses
import math
import os
import pickle
import subprocess
import sys
import time
from pathlib import Path

import numpy as np
import pytest

from lorasim import Cancelled, Settings, Tracker, preset_settings, simulate, track
from lorasim.simulation import scan_map
from lorasim.tracking import particle_count

CORNERS = np.array([(0.0, 0.0), (100.0, 0.0), (0.0, 100.0), (100.0, 100.0)])
INTERVAL_S = 4.0


def loss(x, y, stations=CORNERS):
    """A site without shadowing: -40 dBm at 1 m and 35 dB per decade."""
    d = np.stack([np.hypot(x - sx, y - sy) for sx, sy in stations], axis=-1)
    return -40.0 - 35.0 * np.log10(np.sqrt(d ** 2 + 1.0))


def body(x, y, facing, half_loss, stations=CORNERS):
    """L/2 x the cosine of the angle between the body and the station: what a map of all directions lacks."""
    angle = np.stack([np.arctan2(sy - y, sx - x) for sx, sy in stations], axis=-1)
    return half_loss * np.cos(angle - np.asarray(facing)[..., None])


def nodes(step=10.0, width=100.0, height=100.0):
    x, y = np.meshgrid(np.linspace(0, width, round(width / step) + 1), np.linspace(0, height, round(height / step) + 1))
    return x.ravel(), y.ravel()


def tracker(noise=0.5, seed=1):
    x, y = nodes()
    scan = loss(x, y) + np.random.default_rng(seed).normal(0, noise, (x.size, 4))
    return Tracker(CORNERS, 100.0, 100.0, x, y, scan, np.full(scan.shape, 20))


def refresh_walk(offset, half_loss, noise, seed=2):
    x = np.arange(2.0, 100.0, 4.0)
    x = np.concatenate([x if i % 2 == 0 else 100.0 - x for i in range(5)])
    y = np.repeat(np.arange(10.0, 100.0, 20.0), 25)
    facing = np.repeat([0.0, math.pi, 0.0, math.pi, 0.0], 25)
    rssi = loss(x, y) + offset + body(x, y, facing, half_loss)
    return x, y, facing, rssi + np.random.default_rng(seed).normal(0, noise, rssi.shape), INTERVAL_S


def corner_walk(offset, half_loss, noise, seed=3):
    """Two walks of 60 updates at 1 m/s: 100 s east, then north; and north, then west."""
    s = np.arange(60) * INTERVAL_S
    first = np.minimum(s, 80.0), np.clip(s - 80.0, 0.0, None) * 0.5 + 10.0
    x, y = np.stack([first[0] + 10.0, 90.0 - first[1] + 10.0]), np.stack([first[1], first[0] + 10.0])
    facing = np.stack([np.where(s < 80, 0.0, math.pi / 2), np.where(s < 80, math.pi / 2, math.pi)])
    rssi = loss(x, y) + offset + body(x, y, facing, half_loss)
    return x, y, rssi + np.random.default_rng(seed).normal(0, noise, rssi.shape)


def error(position, x, y):
    return np.hypot(position[..., 0] - x, position[..., 1] - y)


def assert_inside(position, width, height):
    assert np.all(np.isfinite(position))
    assert position.min() >= 0 and position[..., 0].max() <= width and position[..., 1].max() <= height


def small(**kw):
    return dataclasses.replace(preset_settings("realistic"), **{"track_walks": 2, "track_minutes": 2.0,
                                                               "test_points": 5, **kw})


@pytest.mark.parametrize("offset, half_loss", [(4.0, 5.0), (-6.0, 0.0)])
def test_refresh_walk_finds_the_offset_and_the_body_loss(offset, half_loss):
    t = tracker()
    assert t.offset_db is None and t.body_loss_db is None
    t.refresh(*refresh_walk(offset, half_loss, 1.0))
    assert t.offset_db == pytest.approx(offset, abs=0.3)
    assert t.body_loss_db == pytest.approx(2 * half_loss, abs=0.6)


def test_a_known_walk_is_followed_and_the_delay_helps():
    t = tracker()
    t.refresh(*refresh_walk(4.0, 5.0, 2.0))
    # Eight times the same two walks, each with its own noise: one alone varies by about 0.8 m.
    x, y, rssi = (np.concatenate(a) for a in zip(*(corner_walk(4.0, 5.0, 2.0, seed) for seed in range(8)), strict=True))
    now, later = t.locate(rssi, INTERVAL_S, 40.0, 1)
    assert now.shape == later.shape == (16, 60, 2)
    # In the middle, 70 m from every station, the RSSI falls by 35 / ln 10 / 70 = 0.22 dB per metre. Four stations
    # with 2 dB of noise then give 2 / (0.22 x sqrt 2) = 6.5 m per axis, a mean error of 8 m for one measurement alone,
    # even with the offset and the body loss known.
    assert error(now, x, y)[:, 15:].mean() < 6.0
    assert error(later, x, y)[:, 15:].mean() < 4.5
    assert error(later, x, y)[:, 10:50].mean() < error(now, x, y)[:, 10:50].mean()


def test_a_change_of_the_site_seen_by_the_refresh_walk_is_learnt():
    # The scan is right, but since then the west half has lost 8 dB towards every station.
    def change(x):
        return -8.0 * (np.asarray(x) < 50.0)[..., None]

    t, blind = tracker(), tracker()
    x, y, facing, rssi, dt = refresh_walk(0.0, 0.0, 1.0)
    t.refresh(x, y, facing, rssi + change(x), dt)
    blind.refresh(x, y, facing, rssi, dt)
    x, y, rssi = corner_walk(0.0, 0.0, 1.0)
    errors = [error(one.locate(rssi + change(x), dt, 40.0, 1)[1], x, y)[:, 15:].mean() for one in (t, blind)]
    assert errors[0] < 4.0 and errors[0] < 0.5 * errors[1]


def test_no_look_ahead_and_the_same_values_for_a_shorter_recording():
    t = tracker()
    t.refresh(*refresh_walk(4.0, 5.0, 2.0))
    _, _, rssi = corner_walk(4.0, 5.0, 2.0)
    now, later = t.locate(rssi, INTERVAL_S, 18.0, 5)  # 4.5 updates: five of them
    again = t.locate(rssi, INTERVAL_S, 18.0, 5)
    assert np.array_equal(now, again[0]) and np.array_equal(later, again[1])
    assert not np.array_equal(now, t.locate(rssi, INTERVAL_S, 18.0, 6)[0])
    for n in (1, 5, 6, 30):
        now_n, later_n = t.locate(rssi[:, :n], INTERVAL_S, 18.0, 5)
        done = max(0, n - 5)
        assert np.array_equal(now_n, now[:, :n]) and np.array_equal(later_n[:, :done], later[:, :done])
        assert np.array_equal(later_n[:, -1], now[:, n - 1])  # nothing later to use
    other = rssi.copy()
    other[:, 30:] -= 10.0
    now_o, later_o = t.locate(other, INTERVAL_S, 18.0, 5)
    assert np.array_equal(now_o[:, :30], now[:, :30]) and np.array_equal(later_o[:, :25], later[:, :25])
    assert not np.array_equal(later_o[:, 25], later[:, 25])
    # a walk does not depend on the walks after it, nor without a delay "later" on anything more
    assert np.array_equal(t.locate(rssi[:1], INTERVAL_S, 18.0, 5)[0], now[:1])
    now_0, later_0 = t.locate(rssi, INTERVAL_S, 0.0, 5)
    assert np.array_equal(now_0, now) and np.array_equal(later_0, now)


def test_lost_frames_and_stations():
    x, y = nodes()
    scan, frames = loss(x, y), np.full((x.size, 4), 20)
    frames[:, 3] = 0  # never received in the scan
    frames[y > 60, 1] = 0
    scan[frames == 0] = -140.0
    t = Tracker(CORNERS, 100.0, 100.0, x, y, scan, frames)
    rx, ry, facing, rssi, dt = refresh_walk(3.0, 5.0, 1.0)
    rssi[::3] = np.nan
    t.refresh(rx, ry, facing, rssi, dt)
    assert t.offset_db == pytest.approx(3.0, abs=1.0)
    _, _, rssi = corner_walk(3.0, 5.0, 1.0)
    rssi[:, ::4] = np.nan
    rssi[0, :, 0] = np.nan
    for position in t.locate(rssi, dt, 40.0, 1):
        assert_inside(position, 100.0, 100.0)
    for position in t.locate(np.full((2, 9, 4), np.nan), dt, 40.0, 1):
        assert_inside(position, 100.0, 100.0)
    # nothing at all received in the scan, and nothing in the refresh walk
    empty = Tracker(CORNERS, 100.0, 100.0, x, y, np.full(scan.shape, -140.0), np.zeros(scan.shape))
    empty.refresh(rx, ry, facing, np.full((rx.size, 4), np.nan), dt)
    assert empty.offset_db is None
    assert_inside(empty.locate(rssi, dt, 40.0, 1)[1], 100.0, 100.0)


@pytest.mark.parametrize("kw", [
    {"width_m": 1.0, "height_m": 1.0, "spacing_m": 1.0},  # a refresh walk of 1 s, shorter than an update
    {"width_m": 0.02, "height_m": 300.0, "spacing_m": 10.0, "refresh_gap_m": 100.0},
    {"width_m": 9000.0, "height_m": 30.0, "spacing_m": 30.0, "refresh_gap_m": 30.0, "sf": 12},
    {"spacing_m": 100.0},  # four nodes
    {"preset": "free-space"},
    {"model": "log-distance", "n": 9.0},  # hardly a frame arrives
    {"correlation_distance_m": 1000.0},
    {"sigma_db": 60.0},
    {"stations": ((50.0, 50.0),) * 4},
    {"stations": ((-500.0, 0.0), (0.0, 1e6), (50.0, 50.0), (100.0, 0.0))},
    {"gap_ms": 200_000.0, "track_minutes": 60.0},  # an update of 800 s
    {"track_minutes": 0.01},  # one update
    {"track_delay_s": 600.0},
])
def test_odd_sites_give_finite_positions_inside(kw):
    s = small(**{k: v for k, v in kw.items() if k != "preset"})
    if "preset" in kw:
        s = dataclasses.replace(preset_settings(kw["preset"]), track_walks=2, track_minutes=2.0)
    r = track(s)
    for name in ("now", "later", "wknn"):
        x, y = getattr(r, f"{name}_x"), getattr(r, f"{name}_y")
        assert x.shape == y.shape == r.true_x.shape
        assert_inside(np.stack([x, y], axis=-1), s.width_m, s.height_m)
        assert math.isfinite(getattr(r, f"mean_{name}_m")) and math.isfinite(getattr(r, f"p90_{name}_m"))


def test_a_refresh_walk_shorter_than_an_update_works_as_none():
    s = small(width_m=1.0, height_m=1.0, spacing_m=1.0)
    r, none = track(s), track(dataclasses.replace(s, refresh_gap_m=0.0))
    assert r.refresh_time_s == pytest.approx(1.0) and r.refresh_x.size == 0
    assert r.offset_db is None and r.body_loss_db is None and none.refresh_time_s == 0
    assert np.array_equal(r.later_x, none.later_x)


def test_track_gives_what_the_tracker_gives_from_the_observations_in_the_result():
    s = small(seed=5, track_minutes=4.0)
    r = pickle.loads(pickle.dumps(track(s)))
    m = simulate(s)
    assert np.array_equal(r.map_rssi, m.map_rssi) and np.array_equal(r.map_frames, m.map_frames)
    t = Tracker(r.stations, r.width_m, r.height_m, r.map_x, r.map_y, r.map_rssi, r.map_frames)
    t.refresh(r.refresh_x, r.refresh_y, r.refresh_facing, r.refresh_rssi, r.interval_s)
    now, later = t.locate(r.rssi, r.interval_s, r.delay_s, r.seed)
    assert np.array_equal(now, np.stack([r.now_x, r.now_y], -1))
    assert np.array_equal(later, np.stack([r.later_x, r.later_y], -1))
    assert (t.offset_db, t.body_loss_db) == (r.offset_db, r.body_loss_db)
    late = r.time_s >= 60
    assert 0 < late.sum() < late.size
    e = np.hypot(r.later_x - r.true_x, r.later_y - r.true_y)[:, late]
    assert r.mean_later_m == pytest.approx(e.mean()) and r.p90_later_m == pytest.approx(np.percentile(e, 90))


def test_scan_map_is_the_scan_of_simulate():
    s = small(seed=8, model="log-distance", n=5.0, body_loss_db=6.0, frame_correlation=0.4)
    m, (stations, *scan) = simulate(s), scan_map(s)
    assert stations == m.stations
    for got, name in zip(scan, ("map_x", "map_y", "map_rssi", "map_frames"), strict=True):
        assert np.array_equal(got, getattr(m, name)), name


def longest_silence(s):
    """Run ``track`` to its end; the longest time between two calls of ``stop``, the end included, and the result."""
    calls = [time.perf_counter()]
    result = track(s, stop=lambda: calls.append(time.perf_counter()))
    return max(np.diff([*calls, time.perf_counter()])), result


def test_stop_is_asked_every_few_seconds():
    silence, result = longest_silence(small(spacing_m=0.503, refresh_gap_m=0.0, track_walks=1, track_minutes=0.1))
    assert silence < 5.0 and result.map_x.size == 40_000
    # The most particles, and a walk long enough to trace them back over the longest delay.
    silence, result = longest_silence(small(width_m=400.0, height_m=400.0, spacing_m=40.0, refresh_gap_m=200.0,
                                            sub_band="869.4-869.65", track_walks=1, track_minutes=11.0,
                                            track_delay_s=600.0))
    assert silence < 5.0 and particle_count(400.0, 400.0) == 30_000
    assert result.true_x.shape[1] > 600.0 / result.interval_s + 10
    with pytest.raises(Cancelled):
        track(small(), stop=lambda: True)


def test_particles_grow_with_the_area_up_to_a_limit():
    assert [particle_count(*size) for size in ((1.0, 1.0), (100.0, 60.0), (100.0, 100.0))] == [5000] * 3
    assert particle_count(200.0, 100.0) == 10_000 and particle_count(100.0, 400.0) == 20_000
    assert [particle_count(*size) for size in ((400.0, 400.0), (9000.0, 30.0), (1e200, 1e200))] == [30_000] * 3


@pytest.mark.filterwarnings("ignore::RuntimeWarning")  # overflow on the way to the refusal
def test_refused_inputs():
    x, y = nodes()
    scan, frames = loss(x, y), np.full((x.size, 4), 20)

    def refused(**changed):
        args = dict(zip(("stations", "width_m", "height_m", "map_x", "map_y", "map_rssi", "map_frames"),
                        (CORNERS, 100.0, 100.0, x, y, scan, frames), strict=True)) | changed
        with pytest.raises(ValueError):
            Tracker(**args)

    refused(stations=CORNERS[:3])
    refused(width_m=0.0)
    refused(map_x=x[:-1])
    refused(map_rssi=np.full(scan.shape, np.nan))
    refused(map_frames=frames[:, :3])
    refused(map_rssi=np.full(scan.shape, 1e200))
    refused(map_x=x * 1e200)
    t = tracker()
    _, _, rssi = corner_walk(0.0, 0.0, 1.0)
    walk = refresh_walk(4.0, 5.0, 1.0)
    with pytest.raises(ValueError, match="refresh RSSI"):
        t.refresh(*walk[:3], np.full(walk[3].shape, 1e200), INTERVAL_S)
    with pytest.raises(ValueError, match="too large"):
        t.refresh(walk[0] * 1e200, *walk[1:])
    for args in ((np.full(rssi.shape, 1e200), 4.0, 40.0, 1), (rssi[0], 4.0, 40.0, 1),
                 (rssi, 0.0, 40.0, 1), (rssi, 4.0, -1.0, 1), (rssi, 4.0, 40.0, -1),
                 (np.full(rssi.shape, np.inf), 4.0, 40.0, 1)):
        with pytest.raises(ValueError):
            t.locate(*args)
    with pytest.raises(ValueError):
        t.refresh(x, y, x[:-1], scan, 4.0)
    with pytest.raises(ValueError):
        track(Settings(refresh_gap_m=0.01), stop=lambda: pytest.fail("work started"))


# A search that does not end cannot be stopped from inside, so it runs in a process of its own with a time limit.
SEARCH = """
import sys
from lorasim.radiomap import _hill_climb
bad = float(sys.argv[1])
print(_hill_climb(lambda i, k: bad, (4, 4), (24, 24), lambda: None))
print(_hill_climb(lambda i, k: bad if i < 5 else -(i - 7.0) ** 2 - (k - 6.0) ** 2, (4, 4), (24, 24), lambda: None))
print(_hill_climb(lambda i, k: bad if i > 6 else -(i - 7.0) ** 2 - (k - 6.0) ** 2, (4, 4), (24, 24), lambda: None))
"""


@pytest.mark.parametrize("bad", ["nan", "inf", "-inf"])
def test_the_search_ends_on_scores_that_are_not_finite(bad):
    done = subprocess.run([sys.executable, "-c", SEARCH, bad], capture_output=True, text=True, timeout=20, check=True)
    # nowhere a finite score; the best beyond such scores; the best beside them
    assert done.stdout.split("\n")[:3] == ["(4, 4)", "(7, 6)", "(6, 6)"]


@pytest.mark.parametrize("name, value", [
    ("rssi_offset_db", 1e200), ("rssi_offset_db", -1e200), ("rssi_offset_db", 1.7e308), ("rssi_offset_db", 1e160),
    ("time_sigma_db", 1e160), ("time_sigma_db", 1e4), ("drift_sigma_db", 1e160), ("drift_sigma_db", 1e4),
    ("sigma_db", 1e160), ("sigma_db", 1e3), ("frame_noise_db", 1e160), ("frame_noise_db", 1e3),
])
@pytest.mark.parametrize("gap", [10.0, 0.0])
def test_a_value_without_a_finite_result_is_refused_by_name_before_the_scan(name, value, gap):
    s = small(refresh_gap_m=gap, **{name: value})
    with pytest.raises(ValueError, match=name):
        track(s, stop=lambda: pytest.fail("work started"))
    with pytest.raises(ValueError, match=name):
        simulate(s)


@pytest.mark.parametrize("kw", [
    {"rssi_offset_db": 1000.0}, {"rssi_offset_db": -1000.0}, {"rssi_offset_db": -1000.0, "refresh_gap_m": 0.0},
    # every spread at its limit, on the strongest signal
    {"sigma_db": 100.0, "time_sigma_db": 100.0, "drift_sigma_db": 100.0, "frame_noise_db": 100.0, "tx_dbm": 0.0,
     "gain_dbi": 1000.0, "rssi_offset_db": 1000.0},
    # stations of which nothing arrives, as in simulate
    {"body_loss_db": 1.7e308}, {"h_station_m": 1.7e308}, {"h_receiver_m": 1.7e308, "model": "free-space"},
    {"model": "log-distance", "n": 1.7e308}, {"stations": ((1e160, 0.0), (1.7e308, 0.0), (0.0, 100.0), (100.0, 100.0))},
])
def test_the_largest_values_give_finite_results(kw):
    s = small(spacing_m=20.0, **kw)
    assert math.isfinite(simulate(s).mean_error_m)
    r = track(s)
    assert_inside(np.stack([r.now_x, r.now_y], axis=-1), 100.0, 100.0)
    assert_inside(np.stack([r.later_x, r.later_y], axis=-1), 100.0, 100.0)


def in_new_process(code, threads=None):
    """What ``code`` prints in a Python of its own, started with this number of OpenBLAS threads or without one."""
    env = {k: v for k, v in os.environ.items() if k != "OPENBLAS_NUM_THREADS"}
    if threads is not None:
        env["OPENBLAS_NUM_THREADS"] = str(threads)
    return subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, check=True, env=env,
                          cwd=Path(__file__).resolve().parents[1]).stdout.strip()


def test_the_number_of_threads_does_not_change_the_positions():
    code = ("import dataclasses, hashlib; from lorasim import preset_settings, track; "
            "r = track(dataclasses.replace(preset_settings('realistic'), seed=6, track_walks=3, track_minutes=3.0, "
            "refresh_gap_m=20.0)); "
            "print(hashlib.md5(b''.join(v.tobytes() for v in (r.now_x, r.now_y, r.later_x, r.later_y))).hexdigest(), "
            "r.offset_db, r.body_loss_db)")
    assert in_new_process(code, threads=1) == in_new_process(code, threads=4)


def test_the_program_computes_matrices_with_one_thread_unless_told_otherwise():
    # Processor time over elapsed time while matrices are multiplied; other programs can only lower it.
    code = ("import lorasim, time, numpy as np; a = np.ones((1200, 1200)); a @ a; "
            "wall, cpu = time.perf_counter(), time.process_time(); [a @ a for _ in range(15)]; "
            "print((time.process_time() - cpu) / (time.perf_counter() - wall))")
    assert float(in_new_process(code)) < 1.3
    assert in_new_process("import os, lorasim; print(os.environ['OPENBLAS_NUM_THREADS'])", threads=3) == "3"
