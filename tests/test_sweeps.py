"""Tests of the sweeps: applying a value, zone scaling, integer values, seeds and the mean over seeds."""
import dataclasses

import numpy as np
import pytest

from lorasim import SWEEP_PARAMETERS, Settings, apply_sweep_value, make_grid, simulate, sweep

STATIONS = ((0.0, 0.0), (100.0, 0.0), (0.0, 60.0), (100.0, 60.0))


def small(**kw):
    return dataclasses.replace(Settings(width_m=100, height_m=60, spacing_m=10, stations=STATIONS, test_points=40),
                               **kw)


def test_default_values():
    assert list(SWEEP_PARAMETERS) == ["spacing_m", "zone_m", "scan_frames", "loc_frames", "scan_positions", "rho",
                                      "h_station_m", "k"]
    assert SWEEP_PARAMETERS["spacing_m"] == (2, 3, 5, 7.5, 10, 15, 20)
    assert SWEEP_PARAMETERS["zone_m"] == (25, 50, 100, 200, 400)


def test_zone_scales_area_spacing_and_stations():
    z = apply_sweep_value(small(), "zone_m", 50)  # factor 0.5 from the longer side, 100 m
    assert (z.width_m, z.height_m, z.spacing_m) == (50.0, 30.0, 5.0)
    assert np.allclose(z.stations, np.asarray(STATIONS) * 0.5)
    tall = apply_sweep_value(small(width_m=60, height_m=100), "zone_m", 200)
    assert (tall.width_m, tall.height_m, tall.spacing_m) == (120.0, 200.0, 20.0)
    corners = apply_sweep_value(small(stations=None), "zone_m", 400)
    assert corners.stations is None and corners.width_m == 400.0
    n = make_grid(100, 60, 10)[0].size
    for value in SWEEP_PARAMETERS["zone_m"]:
        zz = apply_sweep_value(small(), "zone_m", value)
        assert make_grid(zz.width_m, zz.height_m, zz.spacing_m)[0].size == n


def test_integer_parameters():
    s = apply_sweep_value(small(), "k", 4.0)
    assert s.k == 4 and isinstance(s.k, int)
    assert isinstance(apply_sweep_value(small(), "scan_frames", np.int64(3)).scan_frames, int)
    for name in ("scan_frames", "loc_frames", "scan_positions", "k"):
        with pytest.raises(ValueError):
            apply_sweep_value(small(), name, 2.5)
    with pytest.raises(ValueError):
        apply_sweep_value(small(), "k", True)
    assert apply_sweep_value(small(), "rho", 0.25).rho == 0.25


def test_sweep_is_mean_over_seeds():
    base = small(seed=4)
    r = sweep(base, "k", values=[2, 3.0])
    assert r.parameter == "k" and r.values == [2, 3] and r.seeds == [4, 5, 6, 7, 8]
    for i, k in enumerate((2, 3)):
        runs = [simulate(dataclasses.replace(base, k=k, seed=s)) for s in range(4, 9)]
        assert r.mean_error_m[i] == pytest.approx(np.mean([x.mean_error_m for x in runs]), abs=1e-12)
        assert r.p90_error_m[i] == pytest.approx(np.mean([x.p90_error_m for x in runs]), abs=1e-12)


def test_sweep_refusals():
    base = small()
    for call in (lambda: sweep(base, "width_m", values=[50]),
                 lambda: sweep(base, "k", values=[]),
                 lambda: sweep(base, "k", values=[2], seeds=[]),
                 lambda: sweep(base, "k", values=[0], seeds=[1]),
                 lambda: sweep(base, "rho", values=[1.5], seeds=[1]),
                 lambda: sweep(base, "zone_m", values=[0], seeds=[1]),
                 lambda: sweep(base, "spacing_m", values=["5"], seeds=[1])):
        with pytest.raises(ValueError):
            call()


def test_result_holds_station_positions():
    assert simulate(small(test_points=5)).stations == STATIONS
    r = simulate(small(stations=None, test_points=5))
    assert r.stations == ((0.0, 0.0), (100.0, 0.0), (0.0, 60.0), (100.0, 60.0))
