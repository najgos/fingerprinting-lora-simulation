"""The radio map of the tracking: the expected RSSI of every station anywhere in the area, and how uncertain it is.

Everything here is learnt from observations (the scan and a refresh walk). Nothing about the site is told: not the
noise, the shadowing, its correlation distance, the change since the scan, nor the antenna heights.

Scan: one Gaussian process per station with the mean a + b·log10(√(d² + 1)), d the horizontal distance in m, and the
covariance s²·exp(−Δ / ℓ), measured with a noise variance q·s² at every node (body, multipath and frame noise). ℓ and
q are the same for all stations and have the largest marginal likelihood on the grid of :func:`_hill_climb`; a, b and
s² follow from them. Fingerprints are averaged over cells first when there are more than ``MAX_POINTS``.

Refresh walk: RSSI − map = offset + L/2·cos(θ_s − φ) + (what the map does not know + the change since the scan) +
noise. The scan met every body direction, so the map holds the mean body loss L/2 and only the cosine is left. The
variances of the change and of the noise have the largest likelihood, with the offset and L/2 by generalized least
squares; the walk is split for this into independent blocks of at most ``_BLOCK`` updates. Then what remains of the
RSSI corrects the map as further observations of the Gaussian process.

The map is stored on a raster of about ``MAX_CELLS`` cells (1 m on a site of 100 m x 100 m).

What the map gives is rounded to ``_DECIMALS``. The last digits of the matrix products depend on how many threads
OpenBLAS uses; the particle filter would carry them into the positions, and the same settings would give another file
on another number of threads.
"""
import math

import numpy as np

MAX_POINTS = 900  # observations of one Gaussian process; the work grows with the third power
MAX_CELLS = 10_000
_BLOCK = 300
_CELLS_PER_PART = 2500  # raster cells computed between two calls of ``stop``
_MIN_VARIANCE = 0.02  # dB², the 0.5 dB steps of the reported RSSI: 0.25 / 12
_SLOPE_DB, _SLOPE_SD_DB = -30.0, 10.0  # per decade: between free space (−20) and flat ground (−40)
_DECIMALS = 4  # dB or dB², far below the 0.5 dB steps of the RSSI and far above the rounding errors of the matrices
_RATIO = math.sqrt(2.0)  # step of the grids of ℓ and of the variances


def _lattice(width, height, cells):
    """Columns and rows of about square cells, at least 1 each and at most ``cells`` in all."""
    if width < height:
        return _lattice(height, width, cells)[::-1]
    ny = max(1, min(int(math.sqrt(cells)), math.floor(math.sqrt(cells * (height / width)))))
    return max(1, min(cells // ny, math.ceil(ny * (width / height)) if ny > 1 else cells)), ny


def _kernel(x1, y1, x2, y2, ell):
    return np.exp(-np.hypot(x1[:, None] - x2, y1[:, None] - y2) / ell)


def _hill_climb(score, start, shape, stop):
    """The index of the largest ``score`` reached by steps to better neighbours on a grid of the given shape.

    A score that is not finite is worse than every other, so every step goes to a larger number and the search ends;
    without any finite score near it the start is returned.
    """
    known = {}

    def value(i):
        if i not in known:
            stop()
            found = score(*i)
            known[i] = found if math.isfinite(found) else -math.inf
        return known[i]

    best = start
    while True:
        near = [(best[0] + a, best[1] + b) for a in (-1, 0, 1) for b in (-1, 0, 1)]
        top = max((i for i in near if 0 <= i[0] < shape[0] and 0 <= i[1] < shape[1]), key=value)
        if value(top) <= value(best):
            return best
        best = top


def raster_points(size, shape):
    """x and y of all cells of a raster over an area of this ``size``, row by row from y = 0. ``shape`` is its columns
    and rows."""
    x, y = np.meshgrid(np.linspace(0.0, size[0], shape[0]), np.linspace(0.0, size[1], shape[1]))
    return x.ravel(), y.ravel()


def raster_cell(x, y, size, shape):
    """Index of the raster cell nearest to points inside the area."""
    (width, height), (nx, ny) = size, shape
    return (np.rint(y * ((ny - 1) / height)) * nx + np.rint(x * ((nx - 1) / width))).astype(np.intp)


def station_directions(stations, x, y):
    """The cosine and the sine of the directions θ from the places to the ``stations``, each (stations, places); both
    are 0 at a station itself."""
    dx, dy = stations[:, 0, None] - x, stations[:, 1, None] - y
    d = np.hypot(dx, dy)
    return dx / np.where(d == 0, 1.0, d), dy / np.where(d == 0, 1.0, d)


class _Scan:
    """The Gaussian process of the stations that were received at the same places."""

    def __init__(self, x, y, averaged, rssi, stations):
        # averaged: fingerprints behind every point, or the sum of their weights
        self.x, self.y, self.rssi, self.stations = x, y, rssi, stations
        self.averaged = averaged.mean()
        self.noise_share = self.averaged / averaged  # a mean of more fingerprints is less noisy

    def _mean_terms(self, x, y, j):
        d2 = (x - self.stations[j, 0]) ** 2 + (y - self.stations[j, 1]) ** 2
        return np.column_stack([np.ones(x.size), 0.5 * np.log10(d2 + 1.0)])

    def fit(self, ell, q):
        """Take ℓ and q; returns the log-likelihood."""
        n = self.x.size
        lower = np.linalg.cholesky(_kernel(self.x, self.y, self.x, self.y, ell) + np.diag(q * self.noise_share))
        self.ell, self.q, self._white = ell, q, np.linalg.inv(lower)
        self._coefficients, self._residual, self.variance = [], [], np.empty(len(self.stations))
        for j in range(len(self.stations)):
            terms = self._white @ self._mean_terms(self.x, self.y, j)
            seen = self._white @ self.rssi[:, j]
            # The slope of a distance loss, as one weak observation, keeps a map of a few nodes reasonable.
            c = np.linalg.lstsq(np.vstack([terms, [0.0, 1.0 / _SLOPE_SD_DB]]),
                                np.append(seen, _SLOPE_DB / _SLOPE_SD_DB), rcond=None)[0]
            e = seen - terms @ c
            self._coefficients.append(c)
            self._residual.append(e)
            self.variance[j] = max(e @ e / n, _MIN_VARIANCE)
        return -0.5 * n * np.log(self.variance).sum() - len(self.stations) * np.log(np.diag(lower)).sum()

    def half(self, x, y):
        """H with prior covariance − HᵀH = posterior covariance, both in units of s²."""
        return self._white @ _kernel(self.x, self.y, x, y, self.ell)

    def mean(self, x, y, half):
        return np.stack([self._mean_terms(x, y, j) @ c + half.T @ e
                         for j, (c, e) in enumerate(zip(self._coefficients, self._residual, strict=True))])


class RadioMap:
    """Expected RSSI ``mean`` and its variance ``variance``, both (stations, cells), on a raster of the area.

    ``usable`` tells which stations the scan received at all; the others have no map. ``correlation_m`` is the
    distance over which errors of the map are alike, ``noise_db2`` the noise variance of one measurement: a guess
    from the scan, which includes the body, until :meth:`refresh` has measured it. ``terrain_db2`` is the variance s² of
    every station, 0 for one that is not usable, and ``scan_variance`` their mean.

    ``weight`` (optional, positive, like ``frames``): for each station the noise variance of a fingerprint is in
    inverse proportion to it. The factor is the noise share q times the s² of the station times the mean weight of its
    group, the stations with the same weights at all nodes; so the same weight can mean another noise at another
    station. ``noise_db2`` is then that of weight 1, averaged over the groups. ``shape`` (optional) is the raster,
    columns and rows, at least 2 each.
    """

    def __init__(self, stations, width_m, height_m, x, y, rssi, frames, stop, weight=None, shape=None):
        self.stations = stations
        self._size = width_m, height_m
        nx, ny = shape or (max(2, n) for n in _lattice(width_m, height_m, MAX_CELLS))
        self.shape = nx, ny
        self._x, self._y = raster_points(self._size, self.shape)
        self.usable = (frames > 0).any(axis=0)
        self._groups = self._group(x, y, rssi, np.where(frames > 0, 1.0 if weight is None else weight, 0.0))
        self.correlation_m, self.noise_db2, self.scan_variance = math.hypot(width_m, height_m), 1.0, 1.0
        self.terrain_db2 = np.zeros(len(stations))
        self.change_db2 = None
        self.offset_db = self.offset_sd_db = self.body_loss_db = self.body_loss_sd_db = None
        self.mean, self.variance = np.zeros((2, len(stations), self._x.size))
        self.cos, self.sin = station_directions(stations, self._x, self._y)
        if self._groups:
            self._fit(stop)
            self._draw(stop)
            self._round()

    def _group(self, x, y, rssi, weight):
        """One :class:`_Scan` per set of stations with the same weights, 0 where a station was not received:
        ``[(station indices, scan)]``."""
        cell = np.arange(x.size)
        if x.size > MAX_POINTS:
            nx, ny = _lattice(*self._size, MAX_POINTS)
            cell = (np.clip(np.floor(x / self._size[0] * nx), 0, nx - 1)
                    + nx * np.clip(np.floor(y / self._size[1] * ny), 0, ny - 1)).astype(int)
        same = {}
        for j in np.flatnonzero(self.usable):
            same.setdefault(weight[:, j].tobytes(), []).append(j)
        groups = []
        for members in same.values():
            ok = weight[:, members[0]] > 0
            w = weight[ok, members[0]]
            inverse = np.unique(cell[ok], return_inverse=True)[1]
            count = np.bincount(inverse, w)

            def average(values, w=w, inverse=inverse, count=count):
                return np.bincount(inverse, w * values) / count

            groups.append((np.array(members), _Scan(
                average(x[ok]), average(y[ok]), count,
                np.column_stack([average(rssi[ok, j]) for j in members]), self.stations[members])))
        return groups

    def _fit(self, stop):
        width, height = self._size
        n = max(scan.x.size for _, scan in self._groups)
        shortest = 0.5 * math.sqrt(width / n) * math.sqrt(height)
        steps = max(1, math.ceil(math.log(0.5 * math.hypot(width, height) / shortest, _RATIO)))
        ells = shortest * _RATIO ** np.arange(steps + 1)
        shares = 0.02 * _RATIO ** np.arange(20)  # up to 14 times the variance of the field

        def score(i, k):
            total = 0
            for _, scan in self._groups:
                stop()
                total += scan.fit(ells[i], shares[k])
            return total

        best = _hill_climb(score, (min(4, steps), 8), (steps + 1, shares.size), stop)
        if not math.isfinite(score(*best)):
            raise ValueError("no map can be computed from the scan: its RSSI or its coordinates are too large")
        self.correlation_m = float(ells[best[0]])
        for members, scan in self._groups:
            self.terrain_db2[members] = scan.variance
        self.scan_variance = float(np.mean(np.concatenate([scan.variance for _, scan in self._groups])))
        averaged = float(np.mean([scan.averaged for _, scan in self._groups]))
        self.noise_db2 = float(shares[best[1]]) * self.scan_variance * averaged

    def _parts(self, stop):
        for start in range(0, self._x.size, _CELLS_PER_PART):
            stop()
            yield slice(start, start + _CELLS_PER_PART)

    def _draw(self, stop):
        for members, scan in self._groups:
            for part in self._parts(stop):
                half = scan.half(self._x[part], self._y[part])
                self.mean[members, part] = scan.mean(self._x[part], self._y[part], half)
                self.variance[members, part] = scan.variance[:, None] * np.maximum(1 - (half ** 2).sum(axis=0), 0)

    def _round(self):
        self.mean, self.variance = np.round(self.mean, _DECIMALS), np.round(self.variance, _DECIMALS)
        for name in ("scan_variance", "noise_db2", "change_db2", "offset_db", "offset_sd_db", "body_loss_db",
                     "body_loss_sd_db"):
            value = getattr(self, name)
            if value is not None:
                setattr(self, name, round(value, _DECIMALS))

    def raise_terrain(self, least_db2):
        """Take a terrain variance s² of at least ``least_db2``, one value per station, where the scan cannot show it.
        The expected RSSI stays, its variance grows with s²; a refresh walk has to come after this."""
        ratio = np.ones(len(self.stations))
        ratio[self.usable] = np.maximum(least_db2[self.usable] / self.terrain_db2[self.usable], 1.0)
        self.scan_variance += float(((ratio - 1.0) * self.terrain_db2)[self.usable].mean())
        self.terrain_db2 = self.terrain_db2 * ratio
        self.variance = self.variance * ratio[:, None]
        for members, scan in self._groups:
            scan.variance = scan.variance * ratio[members]

    def refresh(self, x, y, facing, rssi, stop):
        """Learn from a refresh walk (see the module's text). ``rssi`` is (r, stations), nan for no frame."""
        blocks = []  # per station and block: noise-free covariance parts and the columns 1, cosine, RSSI − map
        columns = {}
        for members, scan in self._groups:
            stop()
            half = scan.half(x, y)
            mean = scan.mean(x, y, half)
            for i, j in enumerate(members):
                ok = np.flatnonzero(np.isfinite(rssi[:, j]))
                dx, dy = self.stations[j, 0] - x, self.stations[j, 1] - y
                d = np.hypot(dx, dy)
                cosine = (dx * np.cos(facing) + dy * np.sin(facing)) / np.where(d == 0, 1.0, d)
                columns[j] = ok, np.column_stack([np.ones(x.size), cosine, rssi[:, j] - mean[i]])
                for part in np.array_split(ok, math.ceil(ok.size / _BLOCK)) if ok.size else ():
                    stop()
                    k = _kernel(x[part], y[part], x[part], y[part], scan.ell)
                    unknown = scan.variance[i] * (k - half[:, part].T @ half[:, part])
                    blocks.append((unknown, k, columns[j][1][part]))
        seen = sum(len(b[2]) for b in blocks)
        if seen < 3:  # too little for an offset, a body loss and their uncertainty
            return
        total = np.vstack([b[2] for b in blocks])
        fit = np.linalg.lstsq(total[:, :2], total[:, 2], rcond=None)[0]
        spread = max(float(np.mean((total[:, 2] - total[:, :2] @ fit) ** 2)), _MIN_VARIANCE)
        levels = 2.0 * spread / _RATIO ** np.arange(24)  # down to 1 / 1400 of the spread

        def solve(change, noise):
            normal, logdet = np.zeros((3, 3)), 0.0
            for unknown, k, c in blocks:
                stop()
                lower = np.linalg.cholesky(unknown + change * k + noise * np.eye(len(c)))
                white = np.linalg.solve(lower, c)
                normal += white.T @ white
                logdet += 2.0 * np.log(np.diag(lower)).sum()
            # One weak observation, a body loss of 0 ± 30 dB, for a walk that cannot tell it from the offset.
            a = normal[:2, :2] + np.diag([1e-6, 1.0 / 15.0 ** 2])
            return a, normal[:2, 2], normal[2, 2], logdet

        def score(i, k):
            a, b, square, logdet = solve(levels[i], levels[k])
            return -0.5 * (square - b @ np.linalg.solve(a, b) + logdet + np.linalg.slogdet(a)[1])

        i, k = _hill_climb(score, (4, 4), (levels.size, levels.size), stop)
        change, noise = float(levels[i]), float(levels[k])
        a, b, _, _ = solve(change, noise)
        offset, half_loss = np.linalg.solve(a, b)
        if not (math.isfinite(offset) and math.isfinite(half_loss)):
            raise ValueError("nothing can be learnt from the refresh walk: its RSSI or its coordinates are too large")
        if half_loss < 0:
            offset, half_loss = b[0] / a[0, 0], 0.0
        self.offset_db, self.body_loss_db = float(offset), float(2.0 * half_loss)
        self.offset_sd_db, half_loss_sd = np.sqrt(np.diag(np.linalg.inv(a))).tolist()
        self.body_loss_sd_db = 2.0 * half_loss_sd
        self.change_db2, self.noise_db2 = change, noise
        self._correct(x, y, {j: (ok, c[:, 2] - offset - half_loss * c[:, 1]) for j, (ok, c) in columns.items()}, stop)
        self._round()

    def _correct(self, x, y, residuals, stop):
        """Condition the map on the ``residuals`` of the refresh walk: RSSI − map − offset − body, per station."""
        self._draw(stop)  # a second refresh walk replaces the first
        for members, scan in self._groups:
            for i, j in enumerate(members):
                ok, e = residuals[j]
                if not ok.size:
                    continue
                stop()
                # Consecutive updates are averaged when there are too many.
                run = np.arange(ok.size) // math.ceil(ok.size / MAX_POINTS)
                count = np.bincount(run)
                px, py, e = (np.bincount(run, v[ok]) / count for v in (x, y, e))
                half = scan.half(px, py)
                s2 = scan.variance[i]
                both = s2 + self.change_db2
                covariance = both * _kernel(px, py, px, py, scan.ell) - s2 * half.T @ half
                white = np.linalg.inv(np.linalg.cholesky(covariance + np.diag(self.noise_db2 / count)))
                e = white @ e
                for part in self._parts(stop):
                    gx, gy = self._x[part], self._y[part]
                    gain = white @ (both * _kernel(px, py, gx, gy, scan.ell) - s2 * half.T @ scan.half(gx, gy))
                    self.mean[j, part] += gain.T @ e
                    self.variance[j, part] = np.maximum(
                        self.variance[j, part] + self.change_db2 - (gain ** 2).sum(axis=0), 0.0)
