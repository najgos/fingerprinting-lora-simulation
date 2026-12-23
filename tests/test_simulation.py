"""Tests of the simulation: grid, settings, fingerprints, frame loss, statistics, timing and e.r.p."""
import dataclasses
import math

import numpy as np
import pytest

from lorasim import (
    Settings,
    free_space_loss_db,
    locate,
    make_grid,
    preset_settings,
    reported_rssi,
    simulate,
    station_shadows,
)
from lorasim.radio import SUB_BANDS, channel_frequency_mhz
from lorasim.shadowing import station_values

NOISE_125_6 = -174 + 10 * math.log10(125e3) + 6
T_AIR_SF7 = 0.041216


def settings(**kw):
    return dataclasses.replace(Settings(), **kw)


def free_space(**kw):
    return dataclasses.replace(preset_settings("free-space"), **kw)


def test_grid_reaches_all_edges():
    x, y = make_grid(100, 100, 5)
    assert x.size == 441 and np.allclose(np.unique(x), np.linspace(0, 100, 21))
    x, y = make_grid(100, 60, 7)
    assert np.unique(x).size == 16 and np.unique(y).size == 10
    assert np.isclose(x.max(), 100) and np.isclose(y.max(), 60) and x.min() == 0 and y.min() == 0
    assert make_grid(1.1, 1.1, 0.1)[0].size == 12 * 12  # 1.1 / 0.1 is 11.000000000000002 in floating point


def test_grid_limit():
    assert make_grid(1990, 1990, 10)[0].size == 40_000
    with pytest.raises(ValueError, match="40000"):
        make_grid(1000, 1000, 5)
    with pytest.raises(ValueError):
        make_grid(100, 0, 5)


def test_presets():
    assert preset_settings("open-two-ray") == Settings()
    fs = preset_settings("free-space")
    assert (fs.model, fs.n, fs.pl0_db, fs.sigma_db, fs.k_factor, fs.frame_noise_db) == \
        ("log-distance", 2.0, None, 0.0, "none", 0.0)
    assert dataclasses.replace(fs, model="two-ray", sigma_db=4.0, k_factor=9.0, frame_noise_db=2.0) == Settings()
    with pytest.raises(ValueError, match="preset"):
        preset_settings("urban")


def test_channel_frequency():
    assert channel_frequency_mhz("868.0-868.6", 125) == 868.1
    assert channel_frequency_mhz("868.0-868.6", 500) == pytest.approx(868.3)
    assert channel_frequency_mhz("869.4-869.65", 125) == 869.525
    assert channel_frequency_mhz("869.4-869.65", 250) == pytest.approx(869.525)
    with pytest.raises(ValueError, match="does not fit"):
        channel_frequency_mhz("869.4-869.65", 500)
    assert SUB_BANDS["868.0-868.6"].duty_cycle == 0.01 and SUB_BANDS["869.4-869.65"].erp_limit_mw == 500


def test_timing_with_defaults():
    r = simulate(settings(test_points=20))
    assert r.scan_time_s == pytest.approx(441 * 20 * T_AIR_SF7 / 0.01)
    assert r.scan_time_s / 3600 == pytest.approx(10.1, abs=0.05)
    assert r.scan_transmit_s == pytest.approx(441 * 4 * 20 * (T_AIR_SF7 + 0.010))
    assert r.scan_transmit_s / 60 == pytest.approx(30.1, abs=0.05)
    assert r.localization_time_s == pytest.approx(4 * 20 * (T_AIR_SF7 + 0.010))
    assert r.localizations_per_hour == 43  # 43.7 rounded down
    assert r.erp_mw == pytest.approx(10 ** ((13 + 3 - 2.15) / 10)) and r.erp_limit_mw == 25
    assert r.warnings == []


def test_timing_when_gaps_dominate_and_at_ten_percent():
    t9 = 0.144384
    r = simulate(settings(sf=9, scan_frames=10, loc_frames=5, gap_ms=20, test_points=20))
    assert r.scan_time_s == pytest.approx(441 * max(4 * 10 * (t9 + 0.02), 10 * t9 / 0.01))
    assert r.localizations_per_hour == 49
    r = simulate(settings(sub_band="869.4-869.65", test_points=20))
    assert r.scan_time_s == pytest.approx(441 * max(4 * 20 * (T_AIR_SF7 + 0.01), 20 * T_AIR_SF7 / 0.1))
    assert r.localizations_per_hour == 436
    assert r.erp_limit_mw == 500


def test_erp_above_limit_warns_and_computes():
    r = simulate(settings(tx_dbm=14, test_points=20))
    assert any("e.r.p." in w for w in r.warnings)
    assert math.isfinite(r.mean_error_m)
    assert simulate(settings(tx_dbm=14, sub_band="869.4-869.65", test_points=20)).warnings == []


def expected_free_space(px, py, stations, freq=868.1, tx=13.0, gain=3.0, dh=0.8, noise=NOISE_125_6):
    cols = [tx + 2 * gain - free_space_loss_db(np.hypot(np.hypot(px - sx, py - sy), dh), freq)
            for sx, sy in stations]
    return np.asarray(reported_rssi(np.column_stack(cols), noise))


def test_free_space_fingerprints_follow_the_formula():
    r = simulate(free_space(test_points=50, scan_positions=3, loc_positions=2))
    corners = [(0, 0), (100, 0), (0, 100), (100, 100)]
    assert np.abs(r.map_rssi - expected_free_space(r.map_x, r.map_y, corners)).max() < 1e-9
    assert np.abs(r.test_rssi - expected_free_space(r.test_x, r.test_y, corners)).max() < 1e-9
    assert np.all(r.map_frames == 20) and np.all(r.test_frames == 20) and r.frame_loss_percent == 0
    stations = ((10.0, 20.0), (90.0, 5.0), (50.0, 95.0), (-10.0, 60.0))
    r = simulate(free_space(test_points=20, stations=stations, sub_band="869.4-869.65", tx_dbm=10, gain_dbi=0))
    assert np.abs(r.map_rssi - expected_free_space(r.map_x, r.map_y, stations, freq=869.525, tx=10, gain=0)).max() \
        < 1e-9



@pytest.mark.parametrize("model", ["free-space", "log-distance", "two-ray"])
def test_equal_heights_run_and_a_node_at_a_station_uses_the_minimum_distance(model):
    r = simulate(free_space(model=model, h_station_m=1.2, test_points=20))
    assert np.all(np.isfinite(r.map_rssi)) and np.all(np.isfinite(r.errors_m))
    corners = [(0, 0), (100, 0), (0, 100), (100, 100)]
    if model != "two-ray":
        assert np.abs(r.map_rssi - expected_free_space(r.map_x, r.map_y, corners, dh=0.0)).max() < 1e-9
        at_s1 = (r.map_x == 0) & (r.map_y == 0)
        assert r.map_rssi[at_s1, 0][0] == reported_rssi(19 - free_space_loss_db(0.1, 868.1), NOISE_125_6)


def test_lossy_stations_are_stored_as_minus_140_with_no_frames():
    r = simulate(free_space(model="log-distance", n=3.5, width_m=2000, height_m=2000, spacing_m=200,
                            test_points=50, scan_frames=6, loc_frames=4))
    lost_map = r.map_frames == 0
    assert lost_map.any() and (~lost_map).any()
    assert np.all((r.map_frames == 0) | (r.map_frames == 6))  # no noise: all frames or none
    assert np.all(r.map_rssi[lost_map] == -140.0)
    lost = (6 - r.map_frames).sum() + (4 - r.test_frames).sum()
    assert r.frame_loss_percent == pytest.approx(100 * lost / (r.map_frames.size * 6 + r.test_frames.size * 4))


def test_frame_noise_decides_reception_per_frame():
    r = simulate(free_space(model="log-distance", n=3.5, width_m=2000, height_m=2000, spacing_m=100,
                            frame_noise_db=3.0, test_points=50))
    partial = (r.map_frames > 0) & (r.map_frames < 20)
    assert partial.any()
    floor = reported_rssi(NOISE_125_6 - 7.5, NOISE_125_6)
    assert r.map_rssi[r.map_frames > 0].min() >= floor  # only received frames are averaged


def test_test_points_are_uniform_and_statistics_are_those_of_the_errors():
    r = simulate(settings(test_points=300, seed=3))
    assert r.test_x.min() >= 0 and r.test_x.max() <= 100 and r.test_y.min() >= 0 and r.test_y.max() <= 100
    assert not np.any(np.isin(r.test_x, r.map_x) & np.isin(r.test_y, r.map_y))
    ex, ey = locate(r.map_rssi, r.map_x, r.map_y, r.test_rssi, method="wknn", k=4)
    assert np.array_equal(ex, r.est_x) and np.array_equal(ey, r.est_y)
    err = np.hypot(r.est_x - r.test_x, r.est_y - r.test_y)
    assert np.array_equal(err, r.errors_m)
    assert r.mean_error_m == err.mean() and r.median_error_m == np.median(err)
    assert r.p90_error_m == np.percentile(err, 90) and r.max_error_m == err.max()


def test_seed_reproduces():
    a, b, c = (simulate(settings(test_points=50, seed=s)) for s in (5, 5, 6))
    assert np.array_equal(a.errors_m, b.errors_m) and np.array_equal(a.map_rssi, b.map_rssi)
    assert not np.array_equal(a.errors_m, c.errors_m)


def test_station_values_match_each_field():
    rng = np.random.default_rng(3)
    fields = station_shadows(4, 4.0, 10.0, 0.5, rng)
    x, y = rng.uniform(0, 50, 300), rng.uniform(0, 50, 300)
    values = station_values(fields, x, y)
    for j, f in enumerate(fields):
        assert np.array_equal(values[:, j], f(x, y))
    assert np.all(station_values(station_shadows(4, 0.0, 10.0, 0.5, rng), x, y) == 0)


@pytest.mark.parametrize("change", [
    {"k": 0}, {"k": 500}, {"test_points": 0}, {"rho": 1.5}, {"frame_share": -0.1}, {"sf": 13},
    {"bw_khz": 300}, {"sub_band": "869.4-869.65", "bw_khz": 500}, {"sub_band": "433"}, {"method": "knn"},
    {"model": "urban"}, {"ground": "sand"}, {"k_factor": "rice"}, {"scan_frames": 2.0}, {"spacing_m": 0},
    {"width_m": 1000, "height_m": 1000, "spacing_m": 5}, {"stations": ((0, 0), (1, 1))}, {"seed": -1},
    {"payload_bytes": 256}, {"noise_figure_db": -1}, {"tx_dbm": float("nan")},
    {"width_m": 1e300, "spacing_m": 1e-300}, {"spacing_m": 1e-300}, {"k_factor": 1e300}, {"tx_dbm": 1e300},
    {"gain_dbi": -2000}, {"sigma_db": 1e200}, {"frame_noise_db": 1e200}, {"gap_ms": 1e308},
    {"scan_frames": 100_000_000}, {"test_points": 10**11, "loc_frames": 1}, {"loc_positions": 10**8},
    {"time_sigma_db": -1}, {"time_sigma_db": math.inf}, {"body_loss_db": -0.5}, {"rssi_offset_db": math.nan},
    {"rssi_offset_db": -math.inf}, {"walk_speed_mps": -1}, {"setup_s": math.nan}, {"frame_correlation": 1.5},
    {"frame_correlation": -0.1}, {"time_sigma_db": "3"},
])
def test_invalid_settings_are_refused(change):
    with pytest.raises(ValueError):
        simulate(settings(**{"test_points": 10, **change}))


def test_side_much_shorter_than_the_spacing_still_has_both_edges():
    x, y = make_grid(1e-10, 100, 5)
    assert np.array_equal(np.unique(x), [0.0, 1e-10]) and np.unique(y).size == 21
    r = simulate(settings(width_m=1e-10, test_points=10))
    assert r.n_nodes == 42 and r.spacing_x_m == 1e-10 and r.spacing_y_m == 5.0
    assert np.isfinite(r.mean_error_m)


def test_default_sources_cover_every_setting():
    from lorasim.simulation import DEFAULT_SOURCES
    assert list(DEFAULT_SOURCES) == [f.name for f in dataclasses.fields(Settings)]
    references = ("itu-r", "3gpp", "semtech", "erc/rec", "lorawan", "etsi")
    for name, source in DEFAULT_SOURCES.items():
        assert "assumption" in source.lower() or any(r in source.lower() for r in references), name


EFFECTS_OFF = {"time_sigma_db": 0.0, "body_loss_db": 0.0, "rssi_offset_db": 0.0, "walk_speed_mps": 0.0,
               "setup_s": 0.0, "frame_correlation": 0.0}


def test_effects_are_off_by_default_and_the_realistic_preset_turns_them_on():
    assert all(getattr(Settings(), name) == off for name, off in EFFECTS_OFF.items())
    assert preset_settings("realistic") == settings(time_sigma_db=3.0, body_loss_db=10.0, rssi_offset_db=3.0,
                                                    walk_speed_mps=1.0, setup_s=10.0, frame_correlation=0.9,
                                                    drift_sigma_db=1.0, facing_spread_deg=10.0)
    r = simulate(settings(test_points=20, spacing_m=20.0))
    assert r.scan_walk_s == 0 and r.scan_setup_s == 0


def test_time_change_is_a_second_field_at_the_test_points_only():
    base = free_space(width_m=200.0, height_m=200.0, spacing_m=20.0, test_points=400, seed=4)
    ideal = simulate(base)
    real = simulate(dataclasses.replace(base, time_sigma_db=5.0))
    for name in ("map_rssi", "map_frames", "test_x", "test_y", "test_frames"):
        assert np.array_equal(getattr(real, name), getattr(ideal, name)), name
    # The change is the station fields of the separate generator [seed, 5], drawn first, at the test points.
    fields = station_shadows(4, 5.0, base.correlation_distance_m, base.rho, np.random.default_rng([4, 5]))
    change = station_values(fields, ideal.test_x, ideal.test_y)
    power = np.column_stack([13.0 + 6.0 - free_space_loss_db(np.hypot(np.hypot(ideal.test_x - sx, ideal.test_y - sy),
                                                                      0.8), 868.1) for sx, sy in real.stations])
    expected = reported_rssi(power - change, NOISE_125_6)
    assert np.abs(real.test_rssi - expected).max() < 1e-9
    assert 4.0 < np.std(real.test_rssi - ideal.test_rssi) < 6.0


def test_time_change_decides_reception():
    base = free_space(model="log-distance", n=5.0, width_m=200.0, height_m=140.0, spacing_m=10.0,
                      frame_noise_db=2.0, test_points=300, seed=3)
    ideal, real = simulate(base), simulate(dataclasses.replace(base, time_sigma_db=6.0))
    assert np.array_equal(real.map_frames, ideal.map_frames)
    assert not np.array_equal(real.test_frames, ideal.test_frames)


@pytest.mark.parametrize("offset", [3.7, -2.5])
def test_receiver_offset_shifts_received_localization_rssi_only(offset):
    base = free_space(model="log-distance", n=5.0, width_m=200.0, height_m=140.0, spacing_m=10.0,
                      frame_noise_db=2.0, test_points=300, seed=3)
    ideal, real = simulate(base), simulate(dataclasses.replace(base, rssi_offset_db=offset))
    for name in ("map_rssi", "map_frames", "test_frames", "test_x", "test_y"):
        assert np.array_equal(getattr(real, name), getattr(ideal, name)), name
    received = ideal.test_frames > 0
    assert (~received).any() and received.any()
    assert np.allclose(real.test_rssi[received], ideal.test_rssi[received] + offset, rtol=0, atol=1e-9)
    assert np.all(real.test_rssi[~received] == -140.0)
    assert real.frame_loss_percent == ideal.frame_loss_percent


def _body_loss(loss_db, px, py, stations, facing):
    theta = np.column_stack([np.arctan2(sy - py, sx - px) for sx, sy in stations])
    at = np.column_stack([(px == sx) & (py == sy) for sx, sy in stations])
    return np.where(at, loss_db / 2, loss_db * (1 - np.cos(theta - facing[:, None])) / 2)


def test_body_loss_uses_one_facing_direction_per_point_from_the_second_generator():
    base = free_space(width_m=40.0, height_m=30.0, spacing_m=5.0, test_points=200, seed=6, scan_positions=2)
    real = simulate(dataclasses.replace(base, body_loss_db=12.0))
    # The facing directions follow the change-over-time fields in the generator [seed, 5]: nodes, then test points.
    rng = np.random.default_rng([6, 5])
    station_shadows(4, 0.0, base.correlation_distance_m, base.rho, rng)
    map_facing = rng.uniform(0.0, 2 * np.pi, real.n_nodes)
    test_facing = rng.uniform(0.0, 2 * np.pi, 200)
    for px, py, facing, got in ((real.map_x, real.map_y, map_facing, real.map_rssi),
                                (real.test_x, real.test_y, test_facing, real.test_rssi)):
        power = np.column_stack([19.0 - free_space_loss_db(np.hypot(np.hypot(px - sx, py - sy), 0.8), 868.1)
                                 for sx, sy in real.stations])
        expected = reported_rssi(power - _body_loss(12.0, px, py, real.stations, facing), NOISE_125_6)
        assert np.abs(got - expected).max() < 1e-9
    # The corner nodes lie at a station: half the loss there.
    ideal = simulate(base)
    assert ideal.map_rssi[0, 0] - real.map_rssi[0, 0] == pytest.approx(6.0, abs=0.5)


def test_body_loss_decides_reception_with_the_same_draws():
    base = free_space(model="log-distance", n=5.0, width_m=200.0, height_m=140.0, spacing_m=10.0,
                      frame_noise_db=2.0, test_points=300, seed=3)
    ideal, real = simulate(base), simulate(dataclasses.replace(base, body_loss_db=10.0))
    for name in ("map_frames", "test_frames"):
        assert np.all(getattr(real, name) <= getattr(ideal, name)) and getattr(real, name).sum() < \
            getattr(ideal, name).sum()
    assert np.array_equal(real.test_x, ideal.test_x)


def test_frame_correlation_off_is_exact_and_one_makes_the_frames_of_a_point_equal():
    base = free_space(width_m=40.0, height_m=40.0, spacing_m=5.0, test_points=100, seed=2, frame_noise_db=3.0,
                      k_factor="rayleigh", frame_share=1.0)
    ideal = simulate(base)
    zero = simulate(dataclasses.replace(base, frame_correlation=0.0))
    assert np.array_equal(zero.map_rssi, ideal.map_rssi) and np.array_equal(zero.test_rssi, ideal.test_rssi)
    one = simulate(dataclasses.replace(base, frame_correlation=1.0))
    # Every frame of a point is the first one: one reported value (a multiple of 0.5 dB), all frames or none.
    for rssi, frames, n in ((one.map_rssi, one.map_frames, base.scan_frames),
                            (one.test_rssi, one.test_frames, base.loc_frames)):
        assert np.array_equal(rssi * 2, np.round(rssi * 2))
        assert np.all((frames == 0) | (frames == n))
    assert not np.array_equal(ideal.map_rssi * 2, np.round(ideal.map_rssi * 2))
    # The test points come from the stage 4 generator and do not move.
    assert np.array_equal(one.test_x, ideal.test_x)


def test_frame_correlation_spreads_the_frame_noise_as_an_ar1_mean():
    base = free_space(spacing_m=2.0, test_points=50, scan_frames=10, seed=5)
    clean = simulate(base)
    sigma, n = 3.0, 10
    for r in (0.0, 0.6, 0.95):
        noisy = simulate(dataclasses.replace(base, frame_noise_db=sigma, frame_correlation=r))
        spread = (noisy.map_rssi - clean.map_rssi).std()
        s = n + 2 * sum((n - k) * r ** k for k in range(1, n))
        expected = math.sqrt(sigma ** 2 * s / n ** 2 + 0.5 ** 2 / 12 * (1 / n + 1))
        assert spread == pytest.approx(expected, rel=0.06)


@pytest.mark.parametrize("width, height, spacing, speed, setup, rows, nodes", [
    (100.0, 60.0, 7.0, 1.2, 8.0, 10, 160),  # 60 / 7 is not whole: ceil gives 10 rows of 16 nodes
    (40.0, 90.0, 10.0, 0.5, 3.0, 10, 50),
    (30.0, 20.0, 4.0, 0.0, 12.5, 6, 54),  # speed 0: walking is not counted, set-up still is
])
def test_walking_follows_the_serpentine_route_and_setup_counts_every_node(width, height, spacing, speed, setup, rows,
                                                                          nodes):
    base = settings(width_m=width, height_m=height, spacing_m=spacing, test_points=30, seed=2)
    ideal = simulate(base)
    real = simulate(dataclasses.replace(base, walk_speed_mps=speed, setup_s=setup))
    assert real.n_nodes == nodes and np.unique(real.map_y).size == rows
    walk = (rows * width + height) / speed if speed > 0 else 0.0
    assert real.scan_walk_s == pytest.approx(walk, rel=1e-12)
    assert real.scan_setup_s == pytest.approx(nodes * setup, rel=1e-12)
    assert real.scan_time_s == pytest.approx(ideal.scan_time_s + walk + nodes * setup, rel=1e-12)
    assert real.scan_transmit_s == ideal.scan_transmit_s
    assert real.localization_time_s == ideal.localization_time_s
    assert real.localizations_per_hour == ideal.localizations_per_hour
    for name in ("map_rssi", "map_frames", "test_rssi", "errors_m"):
        assert np.array_equal(getattr(real, name), getattr(ideal, name)), name


def test_walking_time_too_large_to_compute_is_refused():
    with pytest.raises(ValueError):
        simulate(settings(test_points=10, spacing_m=20.0, walk_speed_mps=1e-320))


def test_scan_time_whose_sum_overflows_is_refused():
    # Walking and set-up are each finite, but their sum with the transmission time is not.
    with pytest.raises(ValueError):
        simulate(settings(test_points=10, spacing_m=20.0, walk_speed_mps=4e-306, setup_s=3e306))


TRACKING_DEFAULTS = {"drift_sigma_db": 0.0, "facing_spread_deg": 0.0, "refresh_gap_m": 10.0, "track_walks": 8,
                     "track_minutes": 10.0, "track_delay_s": 40.0}


def test_tracking_settings_have_their_defaults_and_do_not_change_a_simulation():
    assert {name: getattr(Settings(), name) for name in TRACKING_DEFAULTS} == TRACKING_DEFAULTS
    real = preset_settings("realistic")
    assert {name: getattr(real, name) for name in TRACKING_DEFAULTS} == \
        {**TRACKING_DEFAULTS, "drift_sigma_db": 1.0, "facing_spread_deg": 10.0}
    base = dataclasses.replace(real, spacing_m=20.0, test_points=30)
    a = simulate(base)
    b = simulate(dataclasses.replace(base, drift_sigma_db=5.0, facing_spread_deg=40.0, refresh_gap_m=0.0,
                                     track_walks=1, track_minutes=60.0, track_delay_s=0.0))
    for f in dataclasses.fields(a):
        assert np.array_equal(getattr(a, f.name), getattr(b, f.name)), f.name


@pytest.mark.parametrize("name, bad", [
    *((name, bad) for name in ("drift_sigma_db", "facing_spread_deg", "refresh_gap_m", "track_delay_s")
      for bad in (-0.5, math.inf, math.nan, "1")),
    ("track_walks", 0), ("track_walks", 51), ("track_walks", 2.0),
    ("track_minutes", 0.0), ("track_minutes", 60.5), ("track_minutes", math.nan), ("track_delay_s", 600.5),
])
def test_refused_tracking_settings(name, bad):
    with pytest.raises(ValueError, match=name):
        simulate(settings(test_points=10, spacing_m=20.0, **{name: bad}))
