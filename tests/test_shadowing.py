import math

import numpy as np
import pytest

from lorasim import ShadowField, station_shadows


def test_same_point_gives_same_value_in_any_call():
    field = ShadowField(4.0, 10.0, np.random.default_rng(1))
    rng = np.random.default_rng(2)
    x, y = rng.uniform(-50, 150, 5000), rng.uniform(-50, 150, 5000)  # more points than one block
    values = field(x, y)
    order = rng.permutation(x.size)
    assert np.array_equal(field(x[order], y[order]), values[order])
    for i in (0, 2047, 2048, 4999):
        assert field(x[i], y[i]) == values[i]
    assert isinstance(field(1.5, 2.5), float)
    assert field(x.reshape(50, 100), y.reshape(50, 100)).shape == (50, 100)


def test_same_seed_gives_same_field():
    a = ShadowField(4.0, 10.0, np.random.default_rng(5))
    b = ShadowField(4.0, 10.0, np.random.default_rng(5))
    assert a(12.3, 45.6) == b(12.3, 45.6)
    assert a(12.3, 45.6) != ShadowField(4.0, 10.0, np.random.default_rng(6))(12.3, 45.6)


def test_standard_deviation_gaussian_shape_and_correlation_over_seeds():
    sigma, dc = 3.0, 8.0
    rng = np.random.default_rng(0)
    pts = rng.uniform(0, 200, size=(40, 2))
    a, b = [], []
    for seed in range(400):
        field = ShadowField(sigma, dc, np.random.default_rng(1000 + seed))
        a.append(field(pts[:, 0], pts[:, 1]))
        b.append(field(pts[:, 0] + dc, pts[:, 1]))
    a, b = np.concatenate(a), np.concatenate(b)
    assert abs(a.std() - sigma) < 0.2
    assert abs(a.mean()) < 0.2
    kurtosis = np.mean((a - a.mean()) ** 4) / a.var() ** 2
    assert abs(kurtosis - 3.0) < 0.3
    assert abs(np.corrcoef(a, b)[0, 1] - math.exp(-1)) < 0.06


@pytest.mark.parametrize("rho", [0.0, 0.5, 1.0])
def test_station_correlation(rho):
    s1, s2 = [], []
    pts = np.random.default_rng(0).uniform(0, 100, size=(40, 2))
    for seed in range(300):
        fields = station_shadows(2, 4.0, 10.0, rho, np.random.default_rng(seed))
        s1.append(fields[0](pts[:, 0], pts[:, 1]))
        s2.append(fields[1](pts[:, 0], pts[:, 1]))
    s1, s2 = np.concatenate(s1), np.concatenate(s2)
    assert abs(s1.std() - 4.0) < 0.25
    assert abs(np.corrcoef(s1, s2)[0, 1] - rho) < 0.06


def test_station_fields_count_and_zero_sigma():
    fields = station_shadows(4, 0.0, 10.0, 0.5, np.random.default_rng(0))
    assert len(fields) == 4
    assert np.all(fields[2](np.arange(5.0), np.zeros(5)) == 0)


@pytest.mark.parametrize(
    "args",
    [(-1.0, 10.0), (float("nan"), 10.0), (4.0, 0.0), (4.0, -5.0), (4.0, float("inf"))],
)
def test_invalid_field_input(args):
    with pytest.raises(ValueError):
        ShadowField(*args, np.random.default_rng(0))


def test_invalid_station_input_and_points():
    rng = np.random.default_rng(0)
    with pytest.raises(ValueError):
        ShadowField(4.0, 10.0, 42)
    with pytest.raises(ValueError):
        station_shadows(0, 4.0, 10.0, 0.5, rng)
    with pytest.raises(ValueError):
        station_shadows(2.5, 4.0, 10.0, 0.5, rng)
    with pytest.raises(ValueError):
        station_shadows(2, 4.0, 10.0, 1.5, rng)
    with pytest.raises(ValueError):
        ShadowField(4.0, 10.0, rng)(np.array([0.0, np.nan]), 0.0)
