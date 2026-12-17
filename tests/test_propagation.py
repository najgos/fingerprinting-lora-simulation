import numpy as np
import pytest

from lorasim import MIN_DISTANCE_M, free_space_loss_db, ground_values, log_distance_loss_db, two_ray_loss_db

F = 868.1


def test_free_space_loss():
    assert free_space_loss_db(1000.0, 868.0) == pytest.approx(91.2, abs=0.05)
    near, far = free_space_loss_db(np.array([100.0, 200.0]), 868.0)
    assert far - near == pytest.approx(6.02, abs=0.01)


def test_log_distance_formula_and_free_space_floor():
    assert log_distance_loss_db(100.0, 868.0, 1.0, 31.2, 3.0) == pytest.approx(91.2)
    assert log_distance_loss_db(1000.0, 868.0, 10.0, 60.0, 3.5) == pytest.approx(130.0)
    d = np.array([1.0, 10.0, 100.0, 1000.0])
    loss = log_distance_loss_db(d, 868.0, 1.0, free_space_loss_db(1.0, 868.0), 1.5)
    np.testing.assert_allclose(loss, free_space_loss_db(d, 868.0))  # n < 2 falls below free space: floored


@pytest.mark.parametrize(
    ("water", "eps_real", "eps_imag", "sigma"),
    [(0.07, 4.196, 0.488, 0.0236), (0.30, 15.490, 1.760, 0.0850), (0.50, 30.141, 2.985, 0.1442)],
)
def test_ground_values_match_p527_references(water, eps_real, eps_imag, sigma):
    got = ground_values(F, water)
    np.testing.assert_allclose(got, (eps_real, eps_imag, sigma), rtol=2e-3)


def test_two_ray_near_free_space_before_breakpoint_and_40_db_per_decade_after():
    d = np.linspace(1.0, 28.0, 55)
    free = free_space_loss_db(np.hypot(d, 0.8), F)
    assert np.max(np.abs(two_ray_loss_db(d, 2.0, 1.2, F, 0.30) - free)) <= 6.0
    slope = two_ray_loss_db(3000.0, 2.0, 1.2, F, 0.30) - two_ray_loss_db(300.0, 2.0, 1.2, F, 0.30)
    assert slope == pytest.approx(40.0, abs=1.0)


def test_two_ray_accepts_zero_horizontal_distance():
    assert np.isfinite(two_ray_loss_db(0.0, 2.0, 1.2, F, 0.30))


def test_direct_distance_is_at_least_the_minimum_distance():
    assert MIN_DISTANCE_M == 0.1
    near = np.array([0.0, 0.05, 0.1])
    np.testing.assert_array_equal(free_space_loss_db(near, F), free_space_loss_db(0.1, F))
    np.testing.assert_array_equal(log_distance_loss_db(near, F, 0.05, 20.0, 2.0),
                                  log_distance_loss_db(0.1, F, 0.05, 20.0, 2.0))
    assert log_distance_loss_db(0.0, F, 0.05, 20.0, 2.0) == pytest.approx(20 + 20 * np.log10(2))
    # Equal heights: the direct ray is 0.1 m long (amplitude and phase), the reflected ray 2·h.
    eps_real, eps_imag, _ = ground_values(F, 0.30)
    eps = eps_real - 1j * eps_imag
    lam = 299_792_458.0 / (F * 1e6)
    k = 2 * np.pi / lam
    gamma = (eps - np.sqrt(eps)) / (eps + np.sqrt(eps))  # grazing angle 90°
    field = np.exp(-1j * k * 0.1) / 0.1 + gamma * np.exp(-1j * k * 2.4) / 2.4
    expected = -20 * np.log10(lam / (4 * np.pi) * abs(field))
    assert two_ray_loss_db(0.0, 1.2, 1.2, F, 0.30) == pytest.approx(expected, abs=1e-9)
    # At 0.1 m or more the distance is used as it is.
    assert free_space_loss_db(0.5, F) == pytest.approx(20 * np.log10(4 * np.pi * 0.5 / lam))


@pytest.mark.parametrize(
    "call",
    [
        lambda: free_space_loss_db(-1.0, 868.0),
        lambda: log_distance_loss_db(-1.0, 868.0, 1.0, 31.2, 3.0),
        lambda: free_space_loss_db(100.0, -1.0),
        lambda: log_distance_loss_db(100.0, 868.0, 0.0, 31.2, 3.0),
        lambda: ground_values(F, 0.0),
        lambda: ground_values(F, 1.5),
        lambda: two_ray_loss_db(-1.0, 2.0, 1.2, F, 0.30),
        lambda: two_ray_loss_db(10.0, 0.0, 1.2, F, 0.30),
    ],
)
def test_bad_input_is_refused(call):
    with pytest.raises(ValueError):
        call()


@pytest.mark.parametrize("bad", [float("inf"), float("nan")])
def test_non_finite_inputs_are_refused(bad):
    with pytest.raises(ValueError):
        free_space_loss_db(bad, 868.1)
    with pytest.raises(ValueError):
        log_distance_loss_db(100.0, 868.1, bad, 31.2, 2.0)
    with pytest.raises(ValueError):
        two_ray_loss_db(bad, 2.0, 1.2, 868.1, 0.3)
    with pytest.raises(ValueError):
        two_ray_loss_db(100.0, bad, 1.2, 868.1, 0.3)
    with pytest.raises(ValueError):
        two_ray_loss_db(100.0, 2.0, bad, 868.1, 0.3)
