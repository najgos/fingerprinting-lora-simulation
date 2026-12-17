"""Shadowing: Gaussian random fields with correlation exp(−Δ / d_c), and correlated fields per station.

A field is generated spectrally: a sum of ``N_SINUSOIDS`` cosines with random phases whose spatial
frequencies (wave vectors) are drawn from the spectrum of the correlation function. For an isotropic
correlation exp(−r / a) in two dimensions the spectral density is 2π·a² · (1 + a²k²)^(−3/2), so the
magnitude k of the wave vector has the density a²·k·(1 + a²k²)^(−3/2), whose distribution function
1 − (1 + a²k²)^(−1/2) inverts in closed form; the direction is uniform. Over the random draws each
point then has variance σ² and any two points at distance Δ have covariance σ²·exp(−Δ / a); the sum
of many independent terms makes the values close to Gaussian.

A field is stored as its wave vectors and phases only, so it can be evaluated at any point, on or off a
grid, with memory independent of the number of points, and the same point always gives the same value.
"""
import numpy as np

from lorasim._checks import as_result, check_rng

N_SINUSOIDS = 1000
_POINTS_PER_BLOCK = 2048  # points evaluated together; bounds the memory of one call


def _check_sigma(sigma_db):
    sigma = float(sigma_db)
    if not (np.isfinite(sigma) and sigma >= 0):
        raise ValueError(f"shadowing standard deviation must be finite and not negative, got {sigma_db}")
    return sigma


def _check_correlation_distance(correlation_distance_m):
    distance = float(correlation_distance_m)
    if not (np.isfinite(distance) and distance > 0):
        raise ValueError(f"correlation distance must be finite and positive, got {correlation_distance_m}")
    return distance


class ShadowField:
    """Gaussian shadowing field in dB with standard deviation ``sigma_db`` and correlation exp(−Δ / d_c).

    ``field(x, y)`` returns the value at the points (x, y) in metres; scalars give a float, arrays an
    array of their broadcast shape.
    """

    def __init__(self, sigma_db, correlation_distance_m, rng):
        self.sigma_db = _check_sigma(sigma_db)
        self.correlation_distance_m = _check_correlation_distance(correlation_distance_m)
        rng = check_rng(rng)
        # Inverse of the distribution function of the wave-vector magnitude (see the module docstring);
        # 1 - random() lies in (0, 1], so the magnitude is finite.
        tail = 1.0 - rng.random(N_SINUSOIDS)
        k = np.sqrt(1.0 / tail**2 - 1.0) / self.correlation_distance_m
        direction = rng.uniform(0.0, 2 * np.pi, N_SINUSOIDS)
        self._kx = k * np.cos(direction)
        self._ky = k * np.sin(direction)
        self._phase = rng.uniform(0.0, 2 * np.pi, N_SINUSOIDS)
        self._amplitude = self.sigma_db * np.sqrt(2.0 / N_SINUSOIDS)

    def __call__(self, x, y):
        x, y = np.broadcast_arrays(np.asarray(x, dtype=float), np.asarray(y, dtype=float))
        if not (np.all(np.isfinite(x)) and np.all(np.isfinite(y))):
            raise ValueError("shadowing points must be finite")
        shape = x.shape
        x, y = x.ravel(), y.ravel()
        total = np.empty(x.size)
        for start in range(0, x.size, _POINTS_PER_BLOCK):
            block = slice(start, start + _POINTS_PER_BLOCK)
            # One row per point, summed along its own contiguous row: the order of the additions is
            # the same for every point, so its value does not depend on the other points of the call.
            row_x, row_y = x[block, None], y[block, None]
            total[block] = np.cos(row_x * self._kx + row_y * self._ky + self._phase).sum(axis=1)
        return as_result((self._amplitude * total).reshape(shape))


def station_shadows(n_stations, sigma_db, correlation_distance_m, rho, rng):
    """Shadowing fields for ``n_stations`` stations: S_s = √ρ·C + √(1−ρ)·I_s.

    C is a field shared by all stations and I_s each station's own field, all with ``sigma_db`` and
    ``correlation_distance_m``, so every station field has standard deviation σ and any two are
    correlated with ``rho`` (0 ≤ rho ≤ 1). Returns a list of callables ``field(x, y)``.
    """
    if isinstance(n_stations, bool) or not isinstance(n_stations, (int, np.integer)) or n_stations < 1:
        raise ValueError(f"number of stations must be a positive integer, got {n_stations}")
    rho = float(rho)
    if not 0.0 <= rho <= 1.0:
        raise ValueError(f"station correlation must be between 0 and 1, got {rho}")
    common = ShadowField(sigma_db, correlation_distance_m, rng)
    own = [ShadowField(sigma_db, correlation_distance_m, rng) for _ in range(int(n_stations))]
    return [_StationShadow(common, field, rho) for field in own]


class _StationShadow:
    """Field of one station: √ρ·C + √(1−ρ)·I_s."""

    def __init__(self, common, own, rho):
        self._common, self._own = common, own
        self._w_common, self._w_own = np.sqrt(rho), np.sqrt(1.0 - rho)

    def _combine(self, common_values, x, y):
        return self._w_common * common_values + self._w_own * np.asarray(self._own(x, y))

    def __call__(self, x, y):
        return as_result(self._combine(np.asarray(self._common(x, y)), x, y))


def station_values(fields, x, y):
    """Values of the station fields of :func:`station_shadows` at the points, shape ``(points, stations)``.

    ``x`` and ``y`` are flat arrays. The same values as calling every field, but a shared field C is
    evaluated only once (5 field evaluations instead of 8 for 4 stations), and fields with σ = 0 are zero.
    """
    x, y = np.asarray(x, dtype=float), np.asarray(y, dtype=float)
    out = np.empty((x.size, len(fields)))
    common_values = {}
    for j, field in enumerate(fields):
        if isinstance(field, _StationShadow):
            if field._common.sigma_db == 0.0:
                out[:, j] = 0.0
                continue
            key = id(field._common)
            if key not in common_values:
                common_values[key] = np.asarray(field._common(x, y))
            out[:, j] = field._combine(common_values[key], x, y)
        else:
            out[:, j] = field(x, y)
    return out
