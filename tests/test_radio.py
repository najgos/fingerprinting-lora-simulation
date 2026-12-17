import numpy as np
import pytest

from lorasim import noise_floor_dbm, reported_rssi, sensitivity_dbm, time_on_air_ms


@pytest.mark.parametrize(
    ("sf", "bw", "payload", "expected_ms"),
    [
        (7, 125, 10, 41.216),
        (9, 125, 10, 144.384),
        (12, 125, 10, 991.232),  # low data rate optimisation on (32.768 ms symbols)
        (11, 125, 10, 577.536),  # 16.384 ms symbols: optimisation on
        (12, 500, 10, 247.808),  # 8.192 ms symbols: optimisation off
        (7, 125, 0, 25.856),
    ],
)
def test_time_on_air(sf, bw, payload, expected_ms):
    assert time_on_air_ms(sf, bw, payload) == pytest.approx(expected_ms, abs=1e-6)


def test_time_on_air_accepts_arrays():
    result = time_on_air_ms(np.array([7, 9, 12]), 125, 10)
    np.testing.assert_allclose(result, [41.216, 144.384, 991.232])


@pytest.mark.parametrize("sf", [6, 13])
def test_bad_spreading_factor_is_refused(sf):
    with pytest.raises(ValueError):
        time_on_air_ms(sf, 125, 10)
    with pytest.raises(ValueError):
        sensitivity_dbm(sf, 125, 6)


def test_noise_floor_and_sensitivity():
    assert noise_floor_dbm(125, 6) == pytest.approx(-117.03, abs=0.01)
    assert noise_floor_dbm(250, 6) - noise_floor_dbm(125, 6) == pytest.approx(3.01, abs=0.01)
    assert sensitivity_dbm(7, 125, 6) == pytest.approx(-124.53, abs=0.01)
    assert sensitivity_dbm(12, 125, 6) == pytest.approx(-137.03, abs=0.01)


def test_reported_rssi_adds_noise_and_rounds():
    assert reported_rssi(-117.0, -117.0) == -114.0
    assert reported_rssi(-80.2, -117.0) == -80.0
    assert reported_rssi(-80.3, -117.0) == -80.5
    values = reported_rssi(np.linspace(-130, -40, 101), -117.0)
    assert values.shape == (101,)
    np.testing.assert_array_equal(values * 2, np.round(values * 2))
    assert np.all(values >= -117.0)


@pytest.mark.parametrize("payload", [10.5, float("nan"), float("inf"), -1])
def test_time_on_air_refuses_bad_payload(payload):
    with pytest.raises(ValueError):
        time_on_air_ms(7, 125, payload)


def test_time_on_air_accepts_whole_float_payload():
    assert time_on_air_ms(7, 125, 10.0) == time_on_air_ms(7, 125, 10)


@pytest.mark.parametrize("noise_figure", [float("nan"), float("inf")])
def test_noise_floor_refuses_non_finite_noise_figure(noise_figure):
    with pytest.raises(ValueError):
        noise_floor_dbm(125, noise_figure)
