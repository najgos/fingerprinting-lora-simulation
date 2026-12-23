"""Tests of the simulated world of the tracking: timing, walks, refresh walk and the RSSI of both."""
import dataclasses
import math
import time

import numpy as np
import pytest

from lorasim import Cancelled, Settings, free_space_loss_db, preset_settings, reported_rssi, simulate, station_shadows
from lorasim.walks import STRAY_M, _Receiver, _stray, _world, check_walks, simulate_walks, update_timing

NOISE_125_6 = -174 + 10 * math.log10(125e3) + 6
CORNERS = ((0.0, 0.0), (100.0, 0.0), (0.0, 100.0), (100.0, 100.0))


def free_space(**kw):
    """Free space with nothing random but the walks."""
    return dataclasses.replace(preset_settings("free-space"), **kw)


def shadow(sigma, key, x, y, distance=10.0, rho=0.5):
    fields = station_shadows(4, sigma, distance, rho, np.random.default_rng(key))
    return np.stack([np.asarray(f(x, y)) for f in fields], axis=-1)


def power(x, y, facing=None, body=0.0):
    """13 dBm + 2 x 3 dBi, free-space loss over the 3-D distance and the body loss, written out here."""
    out = []
    for sx, sy in CORNERS:
        p = 19.0 - free_space_loss_db(np.hypot(np.hypot(x - sx, y - sy), 0.8), 868.1)
        if body:
            p = p - body * (1 - np.cos(np.arctan2(sy - y, sx - x) - facing)) / 2
        out.append(p)
    return np.stack(out, axis=-1)


def moved(w):
    return np.hypot(np.diff(w.true_x), np.diff(w.true_y))


@pytest.mark.parametrize("kw, frame_s, n_frames", [
    ({}, 4.1216, 1),  # 41.216 ms / 1 %
    ({"sub_band": "869.4-869.65"}, 0.41216, 5),  # 2 / 0.41216 = 4.85
    ({"sub_band": "869.4-869.65", "gap_ms": 100.0}, 0.564864, 4),  # 4 x 141.216 ms, longer than the duty cycle asks
])
def test_update_timing_follows_the_duty_cycle_and_the_gap(kw, frame_s, n_frames):
    s = Settings(**kw, track_walks=2, refresh_gap_m=0.0)
    got, n = update_timing(s)
    assert got == pytest.approx(frame_s, abs=1e-12) and n == n_frames
    w = simulate_walks(s)
    assert w.interval_s == pytest.approx(frame_s * n_frames, abs=1e-12)
    updates = math.floor(600 / (frame_s * n_frames))
    assert w.rssi.shape == (2, updates, 4) and w.true_x.shape == w.true_y.shape == w.facing.shape == (2, updates)
    assert np.allclose(w.time_s, (np.arange(updates) + 0.5) * frame_s * n_frames, rtol=0, atol=1e-9)


def test_a_walk_shorter_than_an_update_has_one():
    w = simulate_walks(Settings(track_minutes=0.01, track_walks=3))
    assert w.rssi.shape == (3, 1, 4) and w.time_s == pytest.approx([2.0608])


def test_people_walk_straight_at_walking_speed_inside_the_area_and_sometimes_stand():
    s = free_space(width_m=120.0, height_m=50.0, track_walks=30, sub_band="869.4-869.65", refresh_gap_m=0.0, seed=3)
    w = simulate_walks(s)
    assert w.true_x.min() >= 0 and w.true_x.max() <= 120 and w.true_y.min() >= 0 and w.true_y.max() <= 50
    assert np.ptp(w.true_x) > 110 and np.ptp(w.true_y) > 45
    step = moved(w)
    speed = step / w.interval_s
    assert speed.max() <= 1.4 + 1e-9
    stands = step == 0
    turned = np.abs(np.diff(w.facing)) > 1e-12
    # A step with neither a turn nor standing in it or beside it lies within one leg (a stop lasts over two updates),
    # so it goes at the leg's speed.
    broken = stands | turned
    straight = ~(broken[:, 2:] | broken[:, 1:-1] | broken[:, :-2])
    assert speed[:, 1:-1][straight].min() >= 0.6 - 1e-9
    # Standing is 0.3 x 17.5 s per leg; legs in 120 m x 50 m take about 46 m x E[1/v] = 1.06 s/m, so near 10 %.
    assert 0.05 < stands.mean() < 0.16
    direction = np.arctan2(np.diff(w.true_y), np.diff(w.true_x))
    assert np.allclose(np.cos(direction - w.facing[:, 1:])[:, 1:-1][straight], 1, atol=1e-9)


def test_quiet_walk_is_path_loss_body_loss_and_offset_with_the_turn_of_the_walk():
    s = free_space(body_loss_db=10.0, rssi_offset_db=2.7, facing_spread_deg=20.0, track_walks=50, track_minutes=3.0)
    w = simulate_walks(s)
    expected = reported_rssi(power(w.true_x, w.true_y, w.facing, 10.0), NOISE_125_6) + 2.7
    assert np.abs(w.rssi - expected).max() < 1e-9
    planned = reported_rssi(power(w.refresh_x, w.refresh_y, w.refresh_facing, 10.0), NOISE_125_6) + 2.7
    gap = np.abs(w.refresh_rssi - planned)
    assert np.median(gap) <= 0.5 and gap.max() > 0  # about 1 m beside the plan
    # The angle between the walking direction and the body is constant within a walk and N(0, 20 degrees) over walks.
    turns = []
    for x, y, facing in zip(w.true_x, w.true_y, w.facing, strict=True):
        dx, dy = np.diff(x), np.diff(y)
        same = (np.diff(facing) == 0) & (np.hypot(dx, dy) > 0)
        turn = np.angle(np.exp(1j * (facing[1:] - np.arctan2(dy, dx))))[same]
        turns.append(np.median(turn))
        assert np.mean(np.abs(turn - turns[-1]) < 1e-9) > 0.9
    assert 15 < np.degrees(np.std(turns)) < 25


def test_shadowing_and_both_changes_are_the_fields_of_the_seed():
    s = free_space(sigma_db=4.0, time_sigma_db=3.0, drift_sigma_db=2.0, correlation_distance_m=15.0, rho=0.3, seed=9,
                   track_walks=3)
    w = simulate_walks(s)

    def expected(x, y, *fields):
        p = power(x, y) - sum(shadow(sigma, key, x, y, 15.0, 0.3) for sigma, key in fields)
        return reported_rssi(p, NOISE_125_6)

    scan, change, drift = (4.0, 9), (3.0, [9, 5]), (2.0, [9, 6])
    assert np.abs(w.rssi - expected(w.true_x, w.true_y, scan, change, drift)).max() < 1e-9
    # The refresh walk sees S and T, not D; the person is about 1 m beside the plan.
    seen = w.refresh_rssi - power(w.refresh_x, w.refresh_y)
    without = seen + shadow(4.0, 9, w.refresh_x, w.refresh_y, 15.0, 0.3) \
        + shadow(3.0, [9, 5], w.refresh_x, w.refresh_y, 15.0, 0.3)
    d = shadow(2.0, [9, 6], w.refresh_x, w.refresh_y, 15.0, 0.3)
    assert np.sqrt(np.mean(without ** 2)) < 2.5
    assert abs(np.corrcoef(without.ravel(), d.ravel())[0, 1]) < 0.15
    # S is the shadowing of the scan of simulate.
    m = simulate(dataclasses.replace(s, frame_noise_db=0.0))
    assert np.abs(m.map_rssi - expected(m.map_x, m.map_y, scan)).max() < 1e-9


def test_fading_and_noise_are_new_in_every_update_at_full_strength():
    # Rayleigh fading in dB has the standard deviation 10 / ln 10 x pi / sqrt(6) = 5.570 dB.
    for kw, expected in (({"k_factor": "rayleigh"}, 5.570), ({"frame_noise_db": 4.0}, 4.0),
                         ({"k_factor": "rayleigh", "frame_noise_db": 4.0}, math.hypot(5.570, 4.0))):
        w = simulate_walks(free_space(**kw, track_walks=30, seed=2, frame_correlation=0.9, frame_share=0.2,
                                      loc_positions=3))
        e = w.rssi - power(w.true_x, w.true_y)
        moving = moved(w) > 0
        assert np.std(e[:, 1:][moving]) == pytest.approx(expected, rel=0.03)
        assert abs(np.mean(e[:, 1:][moving])) < 0.15
        assert abs(np.corrcoef(e[:, 1:][moving].ravel(), e[:, :-1][moving].ravel())[0, 1]) < 0.03
        # independent between the stations
        assert np.abs(np.corrcoef(e[:, 1:][moving].T) - np.eye(4)).max() < 0.06
        r = w.refresh_rssi - power(w.refresh_x, w.refresh_y)
        assert np.std(r) == pytest.approx(expected, rel=0.08)


def test_standing_still_keeps_the_fading_but_not_the_noise():
    base = free_space(k_factor="rayleigh", track_walks=30, refresh_gap_m=0.0, sub_band="869.4-869.65")
    w = simulate_walks(base)
    still = moved(w) == 0
    # An update between two others at the same place lies wholly within the stop.
    inside = still[:, 1:] & still[:, :-1]
    assert inside.sum() > 50
    assert np.all(np.diff(w.rssi, axis=1)[:, 1:][inside & np.roll(inside, -1, axis=1)] == 0)
    noisy = simulate_walks(dataclasses.replace(base, frame_noise_db=4.0))
    assert np.array_equal(noisy.true_x, w.true_x)
    e = (noisy.rssi - w.rssi)[:, 1:-1][inside]
    assert np.std(e) == pytest.approx(4.0 / math.sqrt(5), rel=0.12)


def test_an_update_averages_the_received_frames_only():
    s = free_space(model="log-distance", n=5.0, frame_noise_db=3.0, sub_band="869.4-869.65", rssi_offset_db=5.0,
                   width_m=300.0, height_m=300.0, refresh_gap_m=60.0)
    w = simulate_walks(s)
    for rssi in (w.rssi, w.refresh_rssi):
        lost = np.isnan(rssi)
        assert 0.02 < lost.mean() < 0.9
        # Even the weakest received frame, 7.5 dB below the noise floor, is reported as signal plus noise.
        assert np.nanmin(rssi) >= NOISE_125_6 + 5.0
        # Means of 1 to 5 values in steps of 0.5 dB.
        values = (rssi[~lost] - 5.0) * 2
        assert np.all(np.min([np.abs(values * k - np.round(values * k)) for k in range(1, 6)], axis=0) < 1e-6)
    none = simulate_walks(dataclasses.replace(s, n=9.0))
    assert np.isnan(none.rssi).mean() > 0.9


def test_refresh_walk_covers_the_area_along_alternating_lines():
    w = simulate_walks(free_space())
    assert w.refresh_time_s == pytest.approx(1090.0, abs=1e-9)  # 10 lines of 100 m and 9 steps of 10 m at 1 m/s
    assert w.refresh_x.shape == (264,) and w.refresh_rssi.shape == (264, 4)  # floor(1090 / 4.1216)
    # Update 0 is 2.0608 m along the first line, update 25 at 105.1008 m: 5.1008 m up the right edge.
    assert (w.refresh_x[0], w.refresh_y[0], w.refresh_facing[0]) == pytest.approx((2.0608, 5.0, 0.0))
    assert (w.refresh_x[25], w.refresh_y[25], w.refresh_facing[25]) == pytest.approx((100.0, 10.1008, math.pi / 2))
    # Update 27 at 113.344 m: 3.344 m back along the second line.
    assert (w.refresh_x[27], w.refresh_y[27], abs(w.refresh_facing[27])) == pytest.approx((96.656, 15.0, math.pi))
    # 60 m / 35 m gives 2 lines, at 15 m and 45 m: 2 x 100 + 30 m.
    w = simulate_walks(free_space(height_m=60.0, refresh_gap_m=35.0))
    assert w.refresh_time_s == pytest.approx(230.0, abs=1e-9)
    assert {15.0, 45.0} <= set(np.round(w.refresh_y, 9))


def test_straying_is_smooth_and_about_one_metre():
    assert STRAY_M == 1.0
    rng = np.random.default_rng(1)
    t = np.arange(0.0, 1000.0, 1.0)
    d = np.array([_stray(t, rng) for _ in range(40)])  # (runs, 2, times)
    assert math.sqrt(np.mean(np.sum(d ** 2, axis=1))) == pytest.approx(1.0, rel=0.05)
    assert abs(d.mean()) < 0.05
    assert np.abs(np.diff(d)).max() < 0.35  # m per second, far below the walking speed


def test_without_a_refresh_walk_the_walks_stay_the_same():
    s = dataclasses.replace(preset_settings("realistic"), track_walks=2, track_minutes=3.0)
    w, none = simulate_walks(s), simulate_walks(dataclasses.replace(s, refresh_gap_m=0.0))
    assert none.refresh_time_s == 0 and none.refresh_x.shape == none.refresh_facing.shape == (0,)
    assert none.refresh_rssi.shape == (0, 4)
    assert np.array_equal(none.rssi, w.rssi)
    # An area too small for one update of the refresh walk has a refresh walk without measurements.
    tiny = simulate_walks(dataclasses.replace(s, width_m=1.0, height_m=1.0, spacing_m=1.0))
    assert tiny.refresh_time_s == pytest.approx(1.0) and tiny.refresh_rssi.shape == (0, 4)


def test_same_seed_same_world():
    s = dataclasses.replace(preset_settings("realistic"), track_walks=2, track_minutes=3.0)
    a, b, other = (simulate_walks(x) for x in (s, s, dataclasses.replace(s, seed=2)))
    for f in dataclasses.fields(a):
        assert np.array_equal(getattr(a, f.name), getattr(b, f.name), equal_nan=True), f.name
    assert not np.array_equal(a.true_x, other.true_x)


def test_stop_is_asked_at_least_every_few_seconds():
    calls = []

    def stop():
        calls.append(time.perf_counter())
        return len(calls) > 4

    s = dataclasses.replace(preset_settings("realistic"), track_walks=50, track_minutes=60.0, sub_band="869.4-869.65")
    start = time.perf_counter()
    with pytest.raises(Cancelled):
        simulate_walks(s, stop=stop)
    assert len(calls) == 5
    assert np.diff([start, *calls]).max() < 5.0


@pytest.mark.parametrize("bad", [
    {"refresh_gap_m": 0.01},  # 10 000 lines of 100 m
    {"refresh_gap_m": 1e-320},
    {"width_m": 1e-6, "refresh_gap_m": 1e-8},  # short, but 10^10 lines
    {"width_m": 400.0, "height_m": 400.0},  # 40 lines of 400 m: 16 390 s, more than 10 800 s
    {"gap_ms": 1e12},  # one update of 4e9 s
    {"track_walks": 0},
])
def test_refused_before_any_work(bad):
    s = dataclasses.replace(Settings(), **bad)
    with pytest.raises(ValueError):
        check_walks(s)
    with pytest.raises(ValueError):
        simulate_walks(s, stop=lambda: pytest.fail("work started"))
    if "track_walks" not in bad and "gap_ms" not in bad:
        check_walks(dataclasses.replace(s, refresh_gap_m=0.0))


def test_refusal_names_a_gap_that_is_enough():
    # 26 lines of 400 m and 25 steps of 400/26 m take 10 784.6 s, 27 lines more than 10 800 s: 15.38 m or more.
    s = Settings(width_m=400.0, height_m=400.0)
    with pytest.raises(ValueError, match=r"refresh_gap_m of 15\.5 m or more"):
        check_walks(s)
    check_walks(dataclasses.replace(s, refresh_gap_m=15.5))
    # Not even one line of 20 km fits.
    with pytest.raises(ValueError, match="set refresh_gap_m to 0"):
        check_walks(Settings(width_m=20_000.0, spacing_m=500.0))


def test_power_too_large_to_compute_is_refused():
    with pytest.raises(ValueError, match="drift_sigma_db"):
        simulate_walks(free_space(drift_sigma_db=1.7e308, track_walks=1))


def test_a_frame_of_one_station_is_the_one_among_those_of_all():
    """Computed alone, to save time, a frame has the same random numbers and power, whatever the others are."""
    s = preset_settings("realistic")
    rng = np.random.default_rng(1)
    x, y, facing = rng.uniform(0, 100, (3, 5000))
    stays, senders = rng.random(5000) < 0.3, rng.integers(0, 4, 5000)
    since_scan, drift = _world(s, np.random.default_rng([1, 6]))
    every, one = (_Receiver(s, np.random.default_rng(2)).frames(x, y, facing, stays, [*since_scan, drift], *chosen)
                  for chosen in ((), (senders,)))
    for values, single in zip(every, one, strict=True):
        assert single.shape == (5000, 1) and np.array_equal(single[:, 0], values[np.arange(5000), senders])
