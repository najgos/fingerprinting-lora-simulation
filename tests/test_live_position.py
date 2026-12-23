"""The live calculation of the receiver, worked out by hand for a few particles, and against the existing tracking."""
import dataclasses
import math
import sys

import numpy as np
import pytest

from lorasim import live_position
from lorasim.device_map import DeviceMap, make_device_map, parse_device_map
from lorasim.live_position import PARTICLE, LivePosition
from lorasim.recordings import read_scan
from lorasim.simulation import Settings, preset_settings
from lorasim.sites import Site
from lorasim.tracking import Tracker, position_errors
from lorasim.virtual_receiver import save_scan, simulate_live, simulate_scan
from lorasim.walks import simulate_walks

NAN = math.nan


def device_map(**numbers):
    """An area of 100 m x 50 m with cells 10 m apart, -60 dBm and 4 dB2 in all of them."""
    return DeviceMap(**{
        "id": "0", "size": 0, "site_id": "0", "width_m": 100.0, "height_m": 50.0,
        "stations": np.array([[0, 0], [100, 0], [0, 50], [100, 50]], dtype=float), "usable": np.ones(4, dtype=bool),
        "refreshed": False, "particles": 1, "frequency_hz": 868_100_000, "bandwidth_hz": 125_000, "sf": 7,
        "payload_bytes": 10, "frames": 1, "period_ms": 4000, "correlation_m": 10 / math.log(2), "noise_db2": 6.0,
        "offset_db": 0.0, "offset_sd_db": 5.0, "body_loss_db": (0.0, 15.0), "leg_s": 50.0,
        "rssi": np.full((4, 6, 11), -60.0), "variance": np.full((4, 6, 11), 4.0), **numbers})


def receiver(values=None, **numbers):
    """A receiver with these ``values`` in its particles, one list per name, and these numbers in its map."""
    if values:
        numbers["particles"] = len(next(iter(values.values())))
    live = LivePosition(device_map(**numbers), np.random.default_rng(1))
    for name, column in (values or {}).items():
        live._particles[name] = column
    return live


def test_a_station_changes_the_weight_and_the_map_error():
    # One particle in the middle, facing station 2 exactly: 2 dB offset, 6 dB body loss, so 3 dB more while facing it.
    live = receiver({"x": [50], "y": [0], "direction": [0], "turn": [0], "offset": [2], "half_loss": [3]})
    live._particles["variance"] = 4
    live._weigh(live._cell(), np.array([NAN, -50, NAN, NAN], dtype=np.float32))
    p = live._particles[0]
    # Expected -60 + 2 + 3 = -55 dBm, 5 dB less than heard. Variance 4 + 6 = 10, gain 0.4.
    assert p["error"].tolist() == pytest.approx([0, 2, 0, 0])
    assert p["variance"].tolist() == pytest.approx([4, 2.4, 4, 4])
    assert p["log_weight"] == pytest.approx(-0.5 * (25 / 10 + 2.302585))
    # Station 1 lies behind: -60 + 2 - 3 dBm. With the body turned by a quarter both are at the side: -60 + 2 dBm.
    live._weigh(live._cell(), np.array([-61, NAN, NAN, NAN], dtype=np.float32))
    assert live._particles[0]["error"][0] == pytest.approx(0, abs=1e-5)
    live._particles["turn"] = math.pi / 2
    live._weigh(live._cell(), np.array([-58, NAN, NAN, NAN], dtype=np.float32))
    assert live._particles[0]["error"][0] == pytest.approx(0, abs=1e-5)


def test_the_next_update_expects_the_map_error_learnt_so_far():
    # The particle of the test above, after its first update: -53 dBm is now expected, 3 dB less than heard. Variance
    # 2.4 + 6 = 8.4, gain 2 / 7.
    live = receiver({"x": [50], "y": [0], "direction": [0], "turn": [0], "offset": [2], "half_loss": [3]})
    live._particles["error"], live._particles["variance"] = [[0, 2, 0, 0]], [[4, 2.4, 4, 4]]
    live._weigh(live._cell(), np.array([NAN, -50, NAN, NAN], dtype=np.float32))
    p = live._particles[0]
    assert p["error"].tolist() == pytest.approx([0, 2 + 6 / 7, 0, 0])
    assert p["variance"].tolist() == pytest.approx([4, 12 / 7, 4, 4])
    assert p["log_weight"] == pytest.approx(-0.5 * (9 / 8.4 + 2.128232))


def test_the_map_error_is_forgotten_with_the_distance():
    variance = np.full((4, 6, 11), 4.0)
    variance[:, 0, 6] = 8.0  # the cell at (60, 0)
    live = receiver({"x": [60], "y": [0]}, variance=variance)
    live._particles["error"], live._particles["variance"] = 2, 2.4
    # 10 m on from (50, 0) with a correlation distance of 10 / ln 2: the share 0.5 of the error is left, and of the
    # variance 0.25 x 2.4 + 0.75 x 8 = 6.6.
    live._predict(live._cell(), np.float32([50]), np.float32([0]))
    assert live._particles["error"][0].tolist() == pytest.approx([1] * 4)
    assert live._particles["variance"][0].tolist() == pytest.approx([6.6] * 4)


def test_the_nearest_cell_row_by_row():
    live = receiver({"x": [0, 4.9, 5.1, 100, 100, 0], "y": [0, 0, 0, 0, 50, 5.1]})
    assert live._cell().tolist() == [0, 0, 1, 10, 65, 11]


def test_the_first_update_takes_the_variance_of_the_cell():
    variance = np.full((4, 6, 11), 4.0)
    variance[1, 5, 10] = 9.0
    live = receiver({"x": [100, 0], "y": [50, 0]}, variance=variance)
    assert live.update([NAN] * 4) == pytest.approx((50, 25))
    assert live._particles["variance"].tolist() == [[4, 9, 4, 4], [4, 4, 4, 4]]


def test_resampling_in_place():
    live = receiver({"x": [10, 20, 30, 40], "y": [1, 2, 3, 4], "half_loss": [3] * 4,
                     "log_weight": [0, -200, math.log(0.5), math.log(0.5)]})
    (x, y), total, squares = live._mean()
    assert (x, y) == pytest.approx((45 / 2, 4.5 / 2)) and (total, squares) == pytest.approx((2, 1.5))
    # Four marks 0.5 apart on a sum of 2: two copies of the first, none of the second, one each of the others.
    live._resample(total)
    p = live._particles
    assert p["x"].tolist() == [10, 10, 30, 40] and p["y"].tolist() == [1, 1, 3, 4] and not p["log_weight"].any()
    # What is constant during a walk moves by about 0.1 dB, so the copies differ.
    assert p["half_loss"][0] != p["half_loss"][1] and p["half_loss"].tolist() == pytest.approx([3] * 4, abs=0.5)


def test_one_heavy_particle_takes_all_places():
    live = receiver({"x": [10, 20, 30], "y": [1, 2, 3], "log_weight": [-300, 0, -300]})
    live._resample(live._mean()[1])
    assert live._particles["x"].tolist() == [20, 20, 20]


def test_copies_differ_in_what_is_constant_during_a_walk():
    n = 5000
    live = receiver({"offset": [2] * n, "half_loss": [3] * n, "turn": [0.5] * n, "log_weight": [0] + [-300] * (n - 1)})
    live._resample(live._mean()[1])
    p = live._particles
    # The standard deviations 0.1 dB, 0.1 dB and 0.02 rad.
    for name, mean, sd in (("offset", 2, 0.1), ("half_loss", 3, 0.1), ("turn", 0.5, 0.02)):
        assert p[name].mean() == pytest.approx(mean, abs=0.1 * sd), name
        assert p[name].std() == pytest.approx(sd, rel=0.05), name


def test_long_updates_are_walked_in_steps():
    for frames, period_ms, steps, step_s in ((1, 4122, 1, 4.122), (3, 4122, 3, 4.122), (5, 413, 1, 2.065),
                                             (1, 3_600_000, 60, 5.0)):
        live = receiver(frames=frames, period_ms=period_ms)
        assert (live._steps, live._step_s) == (steps, pytest.approx(step_s))


def test_an_update_walks_all_its_steps():
    n = 2000
    live = receiver({"x": [10] * n, "y": [25] * n}, frames=3, period_ms=4000, leg_s=1e9)
    live.update([NAN] * 4)
    for name, value in (("x", 10), ("y", 25), ("direction", 0), ("speed", 1)):
        live._particles[name] = value
    x, _ = live.update([NAN] * 4)
    # 12 s at 1 m/s in three steps of 4 s, along +x.
    assert x == pytest.approx(22, abs=0.1) and np.median(live._particles["x"]) == pytest.approx(22, abs=0.1)


def test_the_start_uses_the_numbers_of_the_map():
    p = receiver(particles=5000, offset_db=3.0, offset_sd_db=2.0, body_loss_db=(4.0, 10.0))._particles
    assert p["offset"].mean() == pytest.approx(3, abs=0.15) and p["offset"].std() == pytest.approx(2, abs=0.1)
    assert p["half_loss"].min() == pytest.approx(2, abs=0.05) and p["half_loss"].max() == pytest.approx(5, abs=0.05)
    assert p["x"].max() == pytest.approx(100, abs=1) and p["y"].max() == pytest.approx(50, abs=1)
    assert (p["speed"] == 0).mean() == pytest.approx(0.1, abs=0.02)
    # The body is turned by 20 degrees against the walking direction, 0.349 rad.
    assert p["turn"].mean() == pytest.approx(0, abs=0.02) and p["turn"].std() == pytest.approx(0.349, abs=0.015)
    # With a refresh walk the two numbers are the mean and the standard deviation.
    p = receiver(particles=5000, refreshed=True, body_loss_db=(10.0, 1.0))._particles
    assert p["half_loss"].mean() == pytest.approx(5, abs=0.05) and p["half_loss"].std() == pytest.approx(0.5, abs=0.03)


def test_walking():
    n = 20_000
    live = receiver({"x": [50] * n, "y": [25] * n, "direction": [0] * n, "speed": [1] * (n // 2) + [0] * (n // 2)})
    live._move()
    p, half = live._particles, n // 2
    # In 4 s a leg of 50 s ends with 1 - exp(-0.08) = 7.7 %, 30 % of them with a stop; a stop of 17 s ends with 21 %.
    assert (p["speed"][:half] == 0).mean() == pytest.approx(0.0231, abs=0.006)
    assert (p["speed"][half:] > 0).mean() == pytest.approx(0.2097, abs=0.02)
    stood = p["speed"][half:] == 0
    assert (p["x"][half:][stood] == 50).all() and (p["y"][half:][stood] == 25).all()
    # The others are 4 m further along +x, give or take 0.15 m x 2 of wandering and their change of speed.
    assert np.median(p["x"][:half]) == pytest.approx(54, abs=0.05)
    for _ in range(100):
        live._move()
        speed = p["speed"][p["speed"] > 0]
        assert 0.5 <= speed.min() and speed.max() <= 1.5
        assert 0 <= p["x"].min() and p["x"].max() <= 100 and 0 <= p["y"].min() and p["y"].max() <= 50


def test_stations_that_were_not_heard():
    # A station not heard and one that is not usable are the same, whatever the RSSI of the latter.
    heard = [[-60, -55, NAN, -70], [-61, -56, NAN, -69], [-62, -57, NAN, -68]]
    first, second = receiver(particles=500), receiver(particles=500, usable=np.array([True, True, False, True]))
    for rssi in heard:
        assert first.update(rssi) == second.update([-40 if math.isnan(v) else v for v in rssi])
    # Without any station the particles walk on and the weights stay.
    before = first._particles.copy()
    x, y = first.update([NAN] * 4)
    after = first._particles
    assert 0 <= x <= 100 and 0 <= y <= 50 and not np.array_equal(before["x"], after["x"])
    assert np.ptp(after["log_weight"] - before["log_weight"]) == pytest.approx(0, abs=1e-5)
    assert after["variance"][:, 0].mean() > before["variance"][:, 0].mean()


def test_64_bytes_per_particle_and_no_64_bit_floats():
    assert PARTICLE.itemsize == 64
    live, wide = receiver(particles=300, frames=3), set()

    def look(frame, event, _):
        if event == "return" and frame.f_code.co_filename == live_position.__file__:
            wide.update((frame.f_code.co_name, name) for name, value in frame.f_locals.items()
                        if isinstance(value, np.ndarray | np.generic) and value.dtype == np.float64)

    sys.setprofile(look)
    try:
        for level in (-60, -90, -40, NAN):
            live.update([level, -60, -61, NAN])
    finally:
        sys.setprofile(None)
    assert not wide


def test_as_good_as_the_tracking_it_is_made_from(tmp_path):
    """The virtual receiver has the map file and 2000 particles, the tracking the nodes and 5000."""
    site = Site("Test site", Settings(spacing_m=10.0), 5)
    world = dataclasses.replace(preset_settings("realistic"), seed=3, track_walks=4, track_minutes=10.0)
    save_scan(site, simulate_scan(site, world), tmp_path / "scan.csv")
    scan = read_scan(site, [tmp_path / "scan.csv"])
    live = simulate_live(site, parse_device_map(make_device_map(site, scan)), world)
    walks = simulate_walks(dataclasses.replace(world, spacing_m=10.0, refresh_gap_m=0.0))
    assert np.array_equal(live.true_x, walks.true_x) and np.array_equal(live.time_s, walks.time_s)
    tracker = Tracker(site.stations, 100.0, 100.0, scan.map_x, scan.map_y, scan.map_rssi, scan.map_frames)
    now, _ = tracker.locate(walks.rssi, walks.interval_s, 0.0, 3)
    tracking, _ = position_errors(walks.time_s, walks.true_x, walks.true_y, now[..., 0], now[..., 1])
    assert live.mean_live_m < 1.25 * tracking and live.p90_live_m > live.mean_live_m
