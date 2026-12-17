import math

import numpy as np
import pytest

from lorasim import multipath_frames_db, multipath_gain_db, rice_amplitudes
from lorasim.multipath import _SERIES_MAX_K, _mean_log_power, correlate_frames


def _k_moments(h):
    """K-factor from the first two moments of |h|²: var/mean² = (1 + 2K) / (1 + K)²."""
    p = np.abs(h) ** 2
    root = math.sqrt(max(0.0, 1 - p.var() / p.mean() ** 2))
    return root / (1 - root)


@pytest.mark.parametrize("k_db", [0.0, 6.0, 9.0, 15.0])
def test_rice_mean_power_and_k_factor(k_db):
    h = rice_amplitudes(k_db, 200_000, np.random.default_rng(1))
    assert h.shape == (200_000,) and np.iscomplexobj(h)
    assert np.mean(np.abs(h) ** 2) == pytest.approx(1.0, abs=0.01)
    assert 10 * math.log10(_k_moments(h)) == pytest.approx(k_db, abs=0.3)


def test_rayleigh_has_no_line_of_sight_part():
    h = rice_amplitudes("rayleigh", 200_000, np.random.default_rng(2))
    assert np.mean(np.abs(h) ** 2) == pytest.approx(1.0, abs=0.01)
    assert abs(np.mean(h)) < 0.01
    assert _k_moments(h) < 0.05


@pytest.mark.parametrize("k_factor", ["rayleigh", -10.0, 0.0, 9.0, 20.0])
def test_gain_has_zero_mean_in_db(k_factor):
    g = multipath_gain_db(k_factor, 400_000, np.random.default_rng(3))
    assert abs(g.mean()) < 0.02


def test_mean_log_power_matches_monte_carlo_and_known_values():
    assert _mean_log_power(0.0) == pytest.approx(-np.euler_gamma, abs=1e-12)  # Rayleigh: -2.51 dB
    rng = np.random.default_rng(4)
    for k_lin in (0.1, 1.0, 10 ** 0.9, 100.0):
        h = rice_amplitudes(10 * math.log10(k_lin), 1_000_000, rng)
        assert _mean_log_power(k_lin) == pytest.approx(np.mean(np.log(np.abs(h) ** 2)), abs=0.003)
    # Very small K approaches Rayleigh; the series meets its large-K limit ln(K / (K + 1)).
    assert _mean_log_power(1e-9) == pytest.approx(-np.euler_gamma, abs=1e-8)
    assert _mean_log_power(_SERIES_MAX_K) == pytest.approx(math.log(_SERIES_MAX_K / (_SERIES_MAX_K + 1)), abs=1e-12)


def test_none_gives_no_fading():
    assert np.array_equal(rice_amplitudes("none", 10, np.random.default_rng(5)), np.ones(10))
    assert np.array_equal(multipath_gain_db("none", (3, 4), np.random.default_rng(5)), np.zeros((3, 4)))


def test_same_seed_same_samples_and_shape():
    a = multipath_gain_db(9.0, (4, 5), np.random.default_rng(7))
    assert a.shape == (4, 5)
    assert np.array_equal(a, multipath_gain_db(9.0, (4, 5), np.random.default_rng(7)))


@pytest.mark.parametrize("k_factor", ["rice", "Rayleigh", float("nan"), float("inf"), None, True, [9.0]])
def test_invalid_k_factor(k_factor):
    with pytest.raises(ValueError):
        rice_amplitudes(k_factor, 10, np.random.default_rng(0))
    with pytest.raises(ValueError):
        multipath_gain_db(k_factor, 10, np.random.default_rng(0))


@pytest.mark.parametrize("k_factor", [9.0, "rayleigh", "none"])
def test_invalid_rng(k_factor):
    with pytest.raises(ValueError):
        rice_amplitudes(k_factor, 10, 42)
    with pytest.raises(ValueError):
        multipath_gain_db(k_factor, 10, None)


# multipath_frames_db: a fixed part per receiver position plus a share new in every frame.

def test_frames_shape_and_zero_share_repeats_per_position():
    g = multipath_frames_db(9.0, 0.0, 50, 3, 7, np.random.default_rng(10))
    assert g.shape == (50, 7)
    for f in range(7):
        assert np.array_equal(g[:, f], g[:, f % 3])
    assert not np.allclose(g[:, 0], g[:, 1])
    one = multipath_frames_db("rayleigh", 0.0, 20, 1, 5, np.random.default_rng(11))
    assert np.array_equal(one, np.repeat(one[:, :1], 5, axis=1))


def _power_corr(g, a, b):
    p = 10 ** (g / 10)
    return np.corrcoef(p[:, a], p[:, b])[0, 1]


def test_frames_correlation_between_frames_and_positions():
    rng = np.random.default_rng(12)
    n = 200_000
    # Different positions are independent; a share of 1 makes frames at one position independent.
    assert abs(_power_corr(multipath_frames_db("rayleigh", 0.0, n, 2, 2, rng), 0, 1)) < 0.01
    assert abs(_power_corr(multipath_frames_db("rayleigh", 1.0, n, 1, 2, rng), 0, 1)) < 0.01
    # Rayleigh with share s: correlation of linear power between frames at one position is (1 - s)².
    assert _power_corr(multipath_frames_db("rayleigh", 0.5, n, 1, 2, rng), 0, 1) == pytest.approx(0.25, abs=0.01)


@pytest.mark.parametrize("k_factor, share", [(9.0, 0.0), (9.0, 0.5), (3.0, 1.0), ("rayleigh", 0.3)])
def test_frames_keep_k_factor_and_zero_mean(k_factor, share):
    g = multipath_frames_db(k_factor, share, 100_000, 2, 4, np.random.default_rng(13))
    assert abs(g.mean()) < 0.02
    p = 10 ** (g / 10)
    p = p / p.mean()  # undo the dB shift: back to mean power 1
    k_lin = 0.0 if k_factor == "rayleigh" else 10 ** (k_factor / 10)
    assert p.var() == pytest.approx((1 + 2 * k_lin) / (1 + k_lin) ** 2, rel=0.03)


def test_frames_none_and_reproducible():
    assert np.array_equal(multipath_frames_db("none", 0.5, 4, 2, 3, np.random.default_rng(0)), np.zeros((4, 3)))
    assert multipath_frames_db(9.0, 0.2, 0, 1, 5, np.random.default_rng(0)).shape == (0, 5)
    a = multipath_frames_db(9.0, 0.2, 6, 2, 5, np.random.default_rng(14))
    assert np.array_equal(a, multipath_frames_db(9.0, 0.2, 6, 2, 5, np.random.default_rng(14)))


def test_frame_correlation_of_the_per_frame_part():
    plain = multipath_frames_db(9.0, 0.7, 30, 2, 6, np.random.default_rng(15))
    assert np.array_equal(plain, multipath_frames_db(9.0, 0.7, 30, 2, 6, np.random.default_rng(15),
                                                     frame_correlation=0.0))
    # r = 1 with share 1 and one position: every frame of a point is the first one.
    one = multipath_frames_db("rayleigh", 1.0, 30, 1, 6, np.random.default_rng(16), frame_correlation=1.0)
    assert np.array_equal(one, np.repeat(one[:, :1], 6, axis=1))
    # Rayleigh, share 1: the linear power of frames i and j correlates with r^(2|i-j|); mean in dB stays 0.
    g = multipath_frames_db("rayleigh", 1.0, 200_000, 1, 3, np.random.default_rng(17), frame_correlation=0.7)
    assert _power_corr(g, 0, 1) == pytest.approx(0.49, abs=0.01)
    assert _power_corr(g, 0, 2) == pytest.approx(0.7 ** 4, abs=0.01)
    assert abs(g.mean()) < 0.02
    with pytest.raises(ValueError):
        multipath_frames_db(9.0, 0.5, 4, 1, 3, np.random.default_rng(0), frame_correlation=1.2)


def test_correlate_frames_recursion():
    e = np.random.default_rng(18).standard_normal((5, 4))
    x = correlate_frames(e.copy(), 0.5)
    assert np.array_equal(x[:, 0], e[:, 0])
    for f in range(1, 4):
        assert np.allclose(x[:, f], 0.5 * x[:, f - 1] + math.sqrt(0.75) * e[:, f], rtol=0, atol=1e-15)
    assert np.array_equal(correlate_frames(e.copy(), 0.0), e)


@pytest.mark.parametrize("args", [
    ("rice", 0.0, 4, 1, 3), (9.0, -0.1, 4, 1, 3), (9.0, 1.1, 4, 1, 3), (9.0, float("nan"), 4, 1, 3),
    (9.0, "0.5", 4, 1, 3), (9.0, True, 4, 1, 3), (9.0, 0.0, -1, 1, 3), (9.0, 0.0, 4, 0, 3),
    (9.0, 0.0, 4, 1, 0), (9.0, 0.0, 4.0, 1, 3), (9.0, 0.0, 4, 1.5, 3), ("none", 0.0, 4, 1, True),
])
def test_frames_invalid_input(args):
    with pytest.raises(ValueError):
        multipath_frames_db(*args, np.random.default_rng(0))
    with pytest.raises(ValueError):
        multipath_frames_db(9.0, 0.0, 4, 1, 3, 42)
