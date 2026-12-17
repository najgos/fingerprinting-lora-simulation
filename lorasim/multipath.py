"""Multipath: Ricean fading amplitudes with a K-factor in dB, Rayleigh fading, or none.

A Ricean amplitude with mean power 1 is h = ν + s·(Z1 + j·Z2) with Z1, Z2 standard normal,
line-of-sight power ν² = K / (K + 1) and scattered power 2s² = 1 / (K + 1); K is the ratio of the two.
Rayleigh fading is K = 0 (no line-of-sight part). The line-of-sight phase is set to 0: only |h| is used.

The power gain in dB has zero mean in dB: 10·log10|h|² minus its expectation. That expectation follows
from |h|² / s² being noncentral chi-square with 2 degrees of freedom and noncentrality ν² / s² = 2K, which
is a Poisson mixture: given J ~ Poisson(K) it is chi-square with 2 + 2J degrees of freedom, i.e. twice a
Gamma(1 + J) variable, whose log has mean ψ(1 + J) = −γ + H_J (γ Euler's constant, H_J the J-th harmonic
number). Hence

    E[ln |h|²] = ln(2s²) + E[ψ(1 + J)] = −ln(K + 1) − γ + Σ_j Poisson(j; K)·H_j,

which is −γ for Rayleigh (−2.51 dB). The sum equals ln(K / (K + 1)) + E1(K); E1(K) < e^(−K) / K, so above
``_SERIES_MAX_K`` the closed limit ln(K / (K + 1)) is used (difference far below round-off).
Both forms were confirmed against Monte Carlo means and a quadrature of E1 (the series gives
E1(10) = 4.157e-6).
"""
import math

import numpy as np

from lorasim._checks import check_count, check_fraction, check_rng

RAYLEIGH = "rayleigh"
NO_FADING = "none"

# Above this the Poisson series is replaced by its limit ln(K / (K + 1)): E1(50) ≈ 4e-24 is far below
# the round-off of the series (about 1e-14 here), which grows with K.
_SERIES_MAX_K = 50.0


def _k_linear(k_factor):
    """K-factor as a linear power ratio (0 for Rayleigh), or None for no fading."""
    if isinstance(k_factor, str):
        if k_factor == RAYLEIGH:
            return 0.0
        if k_factor == NO_FADING:
            return None
        raise ValueError(f"K-factor must be a number in dB, '{RAYLEIGH}' or '{NO_FADING}', got '{k_factor}'")
    if isinstance(k_factor, bool) or not isinstance(k_factor, (int, float, np.integer, np.floating)):
        raise ValueError(f"K-factor must be a number in dB, '{RAYLEIGH}' or '{NO_FADING}', got {k_factor!r}")
    k_db = float(k_factor)
    if not math.isfinite(k_db):
        raise ValueError(f"K-factor in dB must be finite, got {k_factor}")
    try:
        return 10.0 ** (k_db / 10.0)
    except OverflowError:
        raise ValueError(f"K-factor in dB is too large, got {k_factor}") from None


def _mean_log_power(k_lin):
    """E[ln |h|²] of a Ricean amplitude with mean power 1 and linear K-factor ``k_lin`` (module docstring)."""
    if k_lin == 0.0:
        return -float(np.euler_gamma)
    if k_lin > _SERIES_MAX_K:
        return math.log(k_lin / (k_lin + 1.0))
    j_max = math.ceil(k_lin + 12.0 * math.sqrt(k_lin) + 30.0)  # Poisson tail beyond this is negligible
    j = np.arange(1, j_max + 1, dtype=float)
    log_pmf = -k_lin + np.concatenate(([0.0], np.cumsum(np.log(k_lin) - np.log(j))))  # ln Poisson(j; K)
    harmonic = np.concatenate(([0.0], np.cumsum(1.0 / j)))
    return -math.log(k_lin + 1.0) - float(np.euler_gamma) + float(np.sum(np.exp(log_pmf) * harmonic))


def rice_amplitudes(k_factor, size, rng):
    """Complex fading amplitudes with mean power 1.

    ``k_factor`` is the K-factor in dB, ``"rayleigh"`` (no line-of-sight part) or ``"none"`` (all
    amplitudes 1). ``size`` is a number of samples or a shape; ``rng`` a ``numpy.random.Generator``.
    """
    k_lin = _k_linear(k_factor)
    rng = check_rng(rng)
    if k_lin is None:
        return np.ones(size, dtype=complex)
    los = math.sqrt(k_lin / (k_lin + 1.0))
    s = math.sqrt(0.5 / (k_lin + 1.0))
    return los + s * (rng.standard_normal(size) + 1j * rng.standard_normal(size))


def multipath_gain_db(k_factor, size, rng):
    """Power gain 10·log10|h|² in dB of ``rice_amplitudes``, shifted to zero mean in dB.

    Arguments as for ``rice_amplitudes``; ``"none"`` gives all zeros.
    """
    k_lin = _k_linear(k_factor)
    if k_lin is None:
        check_rng(rng)
        return np.zeros(size)
    h = rice_amplitudes(k_factor, size, rng)
    mean_db = 10.0 / math.log(10.0) * _mean_log_power(k_lin)
    return 10.0 * np.log10(np.abs(h) ** 2) - mean_db


def correlate_frames(values, r):
    """Correlate consecutive frames along the last axis of ``values``, in place; returns ``values``.

    The independent draws e_f become x_0 = e_0, x_f = r·x_(f−1) + √(1 − r²)·e_f, so every x_f keeps the
    variance of e_f and x_i, x_j correlate with r^|i−j|. r = 0 leaves ``values`` untouched (bit for bit),
    r = 1 makes every frame equal to the first.
    """
    r = float(r)
    if r == 0.0:
        return values
    new = math.sqrt(1.0 - r * r)
    for f in range(1, values.shape[-1]):
        values[..., f] = r * values[..., f - 1] + new * values[..., f]
    return values


def multipath_frames_db(k_factor, frame_share, n_points, n_positions, n_frames, rng, frame_correlation=0.0):
    """Multipath gain in dB per point and frame, shape ``(n_points, n_frames)``.

    Frame f is taken at receiver position ``f % n_positions``. The amplitude is

        h = √(K/(K+1)) + √((1−s)/(K+1))·g_pos + √(s/(K+1))·g_frame

    with s = ``frame_share`` and g standard complex normal (mean power 1): g_pos is drawn once per point
    and position, g_frame once per point and frame. The scattered parts add up to power 1/(K+1), so every
    frame is a Ricean amplitude of the same K and the zero-mean-in-dB correction of ``multipath_gain_db``
    applies. ``k_factor`` as for ``rice_amplitudes``; ``"none"`` gives all zeros. g_pos is drawn before
    g_frame, whatever s, so the same seed gives the same per-position part for every share.

    ``frame_correlation`` r (0-1) correlates g_frame of consecutive frames of a point with
    :func:`correlate_frames`, in both its real and imaginary part; each g_frame keeps power 1, so the K-factor
    and the zero mean in dB stay. r = 0 gives exactly the uncorrelated values, r = 1 one g_frame per point.
    """
    k_lin = _k_linear(k_factor)
    share = check_fraction(frame_share, "frame share")
    n_points = check_count(n_points, "number of points", 0)
    n_positions = check_count(n_positions, "number of positions", 1)
    n_frames = check_count(n_frames, "number of frames", 1)
    r = check_fraction(frame_correlation, "frame correlation")
    rng = check_rng(rng)
    if k_lin is None:
        return np.zeros((n_points, n_frames))

    scale = math.sqrt(0.5 / (k_lin + 1.0))  # per real component of a complex normal with power 1/(K+1)
    g_pos = rng.standard_normal((2, n_points, n_positions))
    g_frame = correlate_frames(rng.standard_normal((2, n_points, n_frames)), r)
    g_pos = g_pos[:, :, np.arange(n_frames) % n_positions]  # position of every frame
    part_pos = math.sqrt(1.0 - share) * scale
    part_frame = math.sqrt(share) * scale
    re = math.sqrt(k_lin / (k_lin + 1.0)) + part_pos * g_pos[0] + part_frame * g_frame[0]
    im = part_pos * g_pos[1] + part_frame * g_frame[1]
    mean_db = 10.0 / math.log(10.0) * _mean_log_power(k_lin)
    return 10.0 * np.log10(re * re + im * im) - mean_db
