"""The route of a recorded walk, corrected afterwards: what it takes from the map file, its gaps and its errors."""
import dataclasses
import math

import numpy as np
import pytest

from lorasim.corrected_route import WalkResult, _walk_model, correct_route
from lorasim.device_map import DeviceMap
from lorasim.sweeps import Cancelled
from lorasim.walk_recordings import Walk

STATIONS = np.array([[0, 0], [100, 0], [0, 50], [100, 50]], dtype=float)
X, Y = np.meshgrid(np.linspace(0, 100, 101), np.linspace(0, 50, 51))


def expected_rssi(x, y):
    """In dBm, (4, ...): falling by 30 dB per decade, 0.5 dB steps left out."""
    return np.stack([-40 - 15 * np.log10((x - sx) ** 2 + (y - sy) ** 2 + 1) for sx, sy in STATIONS])


def device_map(**numbers):
    """A map without errors of 100 m x 50 m with cells 1 m apart."""
    return DeviceMap(**{
        "id": "0", "size": 0, "site_id": "0", "width_m": 100.0, "height_m": 50.0, "stations": STATIONS,
        "usable": np.ones(4, dtype=bool), "refreshed": True, "particles": 100, "frequency_hz": 868_100_000,
        "bandwidth_hz": 125_000, "sf": 7, "payload_bytes": 10, "frames": 1, "period_ms": 4000, "correlation_m": 10.0,
        "noise_db2": 2.0, "offset_db": 0.0, "offset_sd_db": 0.3, "body_loss_db": (0.0, 0.1), "leg_s": 37.5,
        "rssi": expected_rssi(X, Y), "variance": np.full(X.shape, 0.5) * np.ones((4, 1, 1)), **numbers})


# 25 updates of 4 s along the middle, from x = 10 m to 82 m at 0.75 m/s.
WAY = np.column_stack([10 + 3.0 * np.arange(25), np.full(25, 25.0)])
RSSI = expected_rssi(*WAY.T).T


def far_off(route, way=WAY):
    return np.hypot(*(route - way).T)


def test_the_model_takes_its_numbers_from_the_map_file():
    rssi, variance = np.arange(24.0).reshape(4, 2, 3), np.arange(24.0, 48.0).reshape(4, 2, 3)
    m = _walk_model(device_map(rssi=rssi, variance=variance, usable=np.array([True, False, True, True]),
                               offset_db=1.5, offset_sd_db=2.5, body_loss_db=(4.0, 9.0), refreshed=False))
    assert m.size == (100.0, 50.0) and m.shape == (3, 2) and m.usable.tolist() == [True, False, True, True]
    # Row by row from y = 0: cell 4 of station 2 lies at (50, 50), its values are the 6 + 4 = 10th.
    assert m.mean[1, 4] == 10 and m.variance[1, 4] == 34
    # From there station 2 at (100, 0) lies 45 degrees to the right and down, station 4 at (100, 50) straight ahead.
    assert (m.cos[1, 4], m.sin[1, 4]) == pytest.approx((math.sqrt(0.5), -math.sqrt(0.5)))
    assert (m.cos[3, 4], m.sin[3, 4]) == (1, 0)
    assert (m.correlation_m, m.leg_s, m.refreshed) == (10.0, 37.5, False)
    assert m.offset_db == (1.5, 2.5) and m.body_loss_db == (4.0, 9.0)


@pytest.mark.parametrize(("refreshed", "in_file", "used"), [(True, 2, 2), (False, 2, 4), (False, 10, 16),
                                                            (False, 20, 20)])
def test_the_noise_without_a_refresh_walk_is_taken_larger(refreshed, in_file, used):
    assert _walk_model(device_map(refreshed=refreshed, noise_db2=float(in_file))).noise_db2 == used


def test_the_route_of_a_world_without_errors():
    route = correct_route(device_map(), RSSI, 4.0)
    assert far_off(route).max() < 3
    assert np.array_equal(correct_route(device_map(), RSSI, 4.0), route)
    # What the receiver reports too much is in the map file, and without a refresh walk it is found on the way.
    assert far_off(correct_route(device_map(offset_db=6.0), RSSI + 6.0, 4.0)).max() < 3
    unrefreshed = device_map(refreshed=False, offset_sd_db=5.0, body_loss_db=(0.0, 1.0))
    assert far_off(correct_route(unrefreshed, RSSI + 6.0, 4.0)).mean() < 5


def test_a_station_the_map_cannot_use_changes_nothing():
    m = device_map(usable=np.array([True, True, True, False]))
    other = RSSI.copy()
    other[:, 3] = -20
    route = correct_route(m, RSSI, 4.0)
    assert np.array_equal(correct_route(m, other, 4.0), route) and far_off(route).max() < 5
    other[:, :3] = np.nan
    for heard_nothing in (other, np.full((5, 4), np.nan)):
        with pytest.raises(ValueError, match="no station that the map can use was heard"):
            correct_route(m, heard_nothing, 4.0)


def test_no_position_far_from_every_frame():
    # Frames in the updates 10 and 30 only. 30 s hold 7 whole updates of 4 s, so 7 before and after them count.
    rssi = np.full((45, 4), np.nan)
    rssi[[10, 30]] = RSSI[0]
    there = np.isfinite(correct_route(device_map(), rssi, 4.0)).all(axis=1)
    assert np.flatnonzero(there).tolist() == [*range(3, 18), *range(23, 38)]
    # Two updates of 28.877 s are 57.8 s, too far; one update counts however long it is.
    for interval_s in (28.877, 100.0):
        there = np.isfinite(correct_route(device_map(), rssi, interval_s)).all(axis=1)
        assert np.flatnonzero(there).tolist() == [9, 10, 11, 29, 30, 31]
    # Exactly 30 s are not too far: 25 updates of 1.2 s.
    there = np.isfinite(correct_route(device_map(), np.vstack([rssi[:11], np.full((40, 4), np.nan)]), 1.2)).all(axis=1)
    assert np.flatnonzero(there).tolist() == [*range(36)]


def test_progress_and_stop():
    done = []
    correct_route(device_map(), RSSI, 4.0, progress=done.append)
    assert done == list(range(1, 26))
    with pytest.raises(Cancelled):
        correct_route(device_map(), RSSI, 4.0, stop=lambda: True)


def result(known, live, corrected):
    """Of updates of 20 s, so those from the fourth one on (its middle at 70 s) count."""
    n = len(known)
    walk = Walk(map_id=None, period_ms=20_000, frames=1, duration_s=20.0 * n, rssi=np.zeros((n, 4)),
                live=np.array(live, dtype=float), known=np.array(known, dtype=float), facing=np.full(n, np.nan))
    return WalkResult(walk, np.array(corrected, dtype=float))


def test_errors():
    nan = (math.nan, math.nan)
    r = result([(0, 0)] * 6 + [nan], [(9, 9)] * 3 + [(3, 4), nan, (0, 10), (1, 1)], [(9, 9)] * 3 + [(0, 1)] * 4)
    assert r.distances_m("live").tolist() == pytest.approx([math.hypot(9, 9)] * 3 + [5, math.nan, 10, math.nan],
                                                           nan_ok=True)
    # 5 m and 10 m: the 90th percentile lies at 0.9 of the way between them.
    assert r.errors("live") == (2, 7.5, 9.5)
    assert r.errors("corrected") == (3, 1, 1)
    only_early = dataclasses.replace(r.walk, known=np.array([(0, 0)] * 3 + [nan] * 4))
    assert WalkResult(only_early, r.corrected).errors("corrected") == (0, None, None)
