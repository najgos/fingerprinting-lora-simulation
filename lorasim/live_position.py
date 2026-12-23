"""The live position as the receiver computes it: the model that the firmware is ported from.

:class:`LivePosition` gets the parsed map file (:class:`~lorasim.device_map.DeviceMap`) and then, update by update, the
RSSI of the 4 stations, and nothing else. It is the particle filter of ``lorasim.tracking`` for the position now, in
the form a small chip can afford: 32-bit floats only, 64 bytes per particle and nothing else that grows with their
number except a 16-bit count, so 66 bytes in all, or 132 kB for 2000 particles.

One update, in this order:

1. :meth:`~LivePosition._move` every particle walks on for the time of one update (not in the first update);
2. :meth:`~LivePosition._predict` its map error loses a part of what is known about it, by the distance walked;
3. :meth:`~LivePosition._weigh` every station heard changes the weight and the map error of the particle;
4. :meth:`~LivePosition._mean` the weighted mean of all particles is the position;
5. :meth:`~LivePosition._resample` heavy particles replace light ones once few of them carry the weight.

A particle is one guess of everything the receiver does not know: ``PARTICLE`` lists it. Its map error is what the map
says wrongly at its place, one value per station: a Kalman filter, with the value ``error`` and its ``variance``.

The code works on all particles at a time, the firmware on one after the other. Steps 1 to 3 need no other particle, so
the firmware may do all three for a particle before the next one; the other arrays here are then single local numbers.

The constants below are built into the firmware; everything about the site comes from the map file. The values are those
of ``lorasim.tracking``, repeated here on purpose: a change there improves the program at once, a change here needs
new firmware.
"""
import math

import numpy as np

# Start: anywhere in the area, in any direction.
START_STANDING_SHARE = 0.1  # share of the particles that stand still at the start
TURN_SD_RAD = math.radians(20.0)  # rad, the body against the walking direction
# Walking: straight legs, sometimes a stop at the end of one.
SPEED_MIN_MPS, SPEED_MAX_MPS = 0.5, 1.5  # m/s
STAND_SHARE = 0.3  # share of the legs that end with a stop
STAND_S = 17.0  # s, mean length of a stop
STEP_S = 5.0  # s, a longer update is walked in steps
MAX_STEPS = 60  # after five minutes anybody can be anywhere
WANDER_M = 0.15  # m, the next three: standard deviation after one second, growing with the square root of the time
WANDER_RAD = 0.03  # rad
WANDER_MPS = 0.03  # m/s
# Resampling.
RESAMPLE_SHARE = 0.5  # resampled when the weight is worth fewer equal particles than this share of them
# What stays the same during a walk moves a little at every resampling, or its guesses would run out.
JITTER_OFFSET_DB = 0.1  # dB
JITTER_HALF_LOSS_DB = 0.1  # dB
JITTER_TURN_RAD = 0.02  # rad

STATIONS = 4
FLOAT = np.float32
PARTICLE = np.dtype([  # 16 floats, 64 bytes
    ("x", FLOAT), ("y", FLOAT),  # m
    ("direction", FLOAT),  # rad, walking direction, 0 along +x
    ("speed", FLOAT),  # m/s, 0 while standing
    ("turn", FLOAT),  # rad, the body against the walking direction
    ("offset", FLOAT),  # dB, what the receiver reports too much
    ("half_loss", FLOAT),  # dB, half the loss of a body between the receiver and the station
    ("log_weight", FLOAT),  # natural logarithm of the weight, up to a constant
    ("error", FLOAT, STATIONS),  # dB, RSSI missing in the map at this place
    ("variance", FLOAT, STATIONS),  # dB², how uncertain that is
])


class LivePosition:
    """Follows one walk. ``rng`` (``numpy.random.Generator``) stands for the random numbers of the chip."""

    def __init__(self, device_map, rng):
        m = device_map
        self._rng = rng
        self._n = m.particles
        self._width, self._height = m.width_m, m.height_m
        self._stations = m.stations.astype(FLOAT)
        self._usable = m.usable
        # The firmware leaves both grids in 16 bits, and turns the value of a cell into a float when it needs it.
        self._rows, self._columns = m.rssi.shape[1:]
        self._map_rssi = m.rssi.reshape(STATIONS, -1).astype(FLOAT)
        self._map_variance = m.variance.reshape(STATIONS, -1).astype(FLOAT)
        self._correlation_m, self._noise_db2 = m.correlation_m, m.noise_db2

        # The time of one update in steps, and what the walking needs for one step.
        update_s = m.frames * m.period_ms / 1000.0
        self._steps = min(MAX_STEPS, math.ceil(update_s / STEP_S))
        self._step_s = min(update_s / self._steps, STEP_S)
        self._leg_ends = 1.0 - math.exp(-self._step_s / m.leg_s)  # probability in one step
        self._stand_ends = 1.0 - math.exp(-self._step_s / STAND_S)
        root = math.sqrt(self._step_s)
        self._wander_m, self._wander_rad, self._wander_mps = WANDER_M * root, WANDER_RAD * root, WANDER_MPS * root

        n = self._n
        p = self._particles = np.zeros(n, PARTICLE)
        p["x"], p["y"] = self._uniform(n) * self._width, self._uniform(n) * self._height
        p["direction"] = (2.0 * self._uniform(n) - 1.0) * math.pi
        p["speed"] = np.where(self._uniform(n) < START_STANDING_SHARE, 0.0, self._new_speed(n))
        p["turn"] = TURN_SD_RAD * self._normal(n)
        p["offset"] = m.offset_db + m.offset_sd_db * self._normal(n)
        first, second = m.body_loss_db
        if m.refreshed:  # mean and standard deviation
            p["half_loss"] = 0.5 * np.abs(first + second * self._normal(n))
        else:  # lowest and highest value
            p["half_loss"] = 0.5 * (first + (second - first) * self._uniform(n))
        self._started = False

    def update(self, rssi):
        """The position ``(x, y)`` in m after one update: ``rssi`` holds its mean RSSI of stations 1 to 4 in dBm, nan
        for a station that was not heard."""
        rssi = np.asarray(rssi, dtype=FLOAT)
        if self._started:
            x0, y0 = self._particles["x"].copy(), self._particles["y"].copy()
            for _ in range(self._steps):
                self._move()
            cell = self._cell()
            self._predict(cell, x0, y0)
        else:
            cell = self._cell()
            # Nothing is known about the map error yet; its value is 0.
            self._particles["variance"] = self._map_variance[:, cell].T
            self._started = True
        self._weigh(cell, rssi)
        position, total, total_of_squares = self._mean()
        if total * total < RESAMPLE_SHARE * self._n * total_of_squares:
            self._resample(total)
        return position

    # --- random numbers -----------------------------------------------------------------------------------------

    def _uniform(self, n):
        """From 0 to 1, without 1."""
        return self._rng.random(n, dtype=FLOAT)

    def _normal(self, n):
        """Normal, with the mean 0 and the standard deviation 1."""
        return self._rng.standard_normal(n, dtype=FLOAT)

    def _new_speed(self, n):
        return SPEED_MIN_MPS + (SPEED_MAX_MPS - SPEED_MIN_MPS) * self._uniform(n)

    # --- the steps of one update --------------------------------------------------------------------------------

    def _move(self):
        """Every particle walks on for one step."""
        p, n, step_s, width, height = self._particles, self._n, self._step_s, self._width, self._height
        walks = p["speed"] > 0
        # Who walks strays a little in direction and speed.
        direction = p["direction"] + self._wander_rad * (walks * self._normal(n))
        speed = walks * np.clip(p["speed"] + self._wander_mps * self._normal(n), SPEED_MIN_MPS, SPEED_MAX_MPS)
        vx, vy = speed * np.cos(direction), speed * np.sin(direction)
        x, y = p["x"] + step_s * vx, p["y"] + step_s * vy
        # A leg ends by chance or at the edge of the area, a stop by chance.
        outside = (x < 0) | (x > width) | (y < 0) | (y > height)
        event = self._uniform(n)
        i = np.flatnonzero(np.where(walks, (event < self._leg_ends) | outside, event < self._stand_ends))
        # These particles go on as before for a part of the step ...
        part_s = step_s * self._uniform(i.size)
        cx = np.clip(p["x"][i] + part_s * vx[i], 0.0, width)
        cy = np.clip(p["y"][i] + part_s * vy[i], 0.0, height)
        # ... then stand still, or walk to a new random point of the area for the rest of it.
        goes = ~walks[i] | (self._uniform(i.size) >= STAND_SHARE)
        to_x, to_y = self._uniform(i.size) * width, self._uniform(i.size) * height
        direction[i] = np.where(goes, np.arctan2(to_y - cy, to_x - cx), direction[i])
        speed[i] = goes * self._new_speed(i.size)
        x[i] = cx + (step_s - part_s) * speed[i] * np.cos(direction[i])
        y[i] = cy + (step_s - part_s) * speed[i] * np.sin(direction[i])
        # Who walks now strays a little from the straight line.
        walks = speed > 0
        p["x"] = np.clip(x + self._wander_m * (walks * self._normal(n)), 0.0, width)
        p["y"] = np.clip(y + self._wander_m * (walks * self._normal(n)), 0.0, height)
        p["direction"], p["speed"] = direction, speed

    def _cell(self):
        """The number of the nearest cell of the map for every particle, in the order of the grids."""
        p = self._particles
        column = (p["x"] / self._width * (self._columns - 1) + 0.5).astype(np.int32)
        row = (p["y"] / self._height * (self._rows - 1) + 0.5).astype(np.int32)
        return row * self._columns + column

    def _predict(self, cell, x0, y0):
        """The map error between the place (x0, y0) of the last update and that of now: it keeps the share a of its
        value and gains the rest of the variance of the cell."""
        p = self._particles
        dx, dy = p["x"] - x0, p["y"] - y0
        a = np.exp(-np.sqrt(dx * dx + dy * dy) / self._correlation_m)
        for j in range(STATIONS):
            p["error"][:, j] *= a
            p["variance"][:, j] = a * a * p["variance"][:, j] + (1.0 - a * a) * self._map_variance[j][cell]

    def _weigh(self, cell, rssi):
        """Compare the RSSI of every station heard with what the particle expects there."""
        p = self._particles
        facing = p["direction"] + p["turn"]
        along, across = p["half_loss"] * np.cos(facing), p["half_loss"] * np.sin(facing)
        for j in range(STATIONS):
            if not (self._usable[j] and np.isfinite(rssi[j])):
                continue
            # The body: +half_loss while facing the station, -half_loss with the back to it, 0 at the station itself.
            dx, dy = self._stations[j, 0] - p["x"], self._stations[j, 1] - p["y"]
            distance = np.sqrt(dx * dx + dy * dy)
            body = (dx * along + dy * across) / np.where(distance > 0, distance, 1.0)
            surprise = rssi[j] - (self._map_rssi[j][cell] + p["offset"] + body + p["error"][:, j])
            total = p["variance"][:, j] + self._noise_db2
            gain = p["variance"][:, j] / total
            p["error"][:, j] += gain * surprise
            p["variance"][:, j] *= 1.0 - gain
            p["log_weight"] -= 0.5 * (surprise * surprise / total + np.log(total))

    def _mean(self):
        """``((x, y), total, total_of_squares)``: the weighted mean position and the sums of the weights and of their
        squares. The largest weight becomes 1, so that no weight is too large for a float and not all are 0."""
        p = self._particles
        p["log_weight"] -= p["log_weight"].max()
        weight = np.exp(p["log_weight"])
        total = _sum(weight)
        x, y = _sum(weight * p["x"]) / total, _sum(weight * p["y"]) / total
        # The rounding of a mean at the edge may not lead out of the area.
        return (min(float(x), self._width), min(float(y), self._height)), total, _sum(weight * weight)

    def _resample(self, total):
        """Copy the particles by their weight, in place; all weights are then the same."""
        p, n = self._particles, self._n
        # n marks at equal distances over the sum of all weights, the first at a random place. A particle is copied
        # once for every mark in its own stretch of the sum; the last one takes those that rounding leaves over.
        distance = total / n
        marks = (np.arange(n, dtype=FLOAT) + self._uniform(1)) * distance
        below = np.searchsorted(marks, np.cumsum(np.exp(p["log_weight"])))
        below[-1] = n
        count = np.diff(below, prepend=0).astype(np.uint16)
        # A particle with the count 0 is overwritten by the next one, in order, that has copies to give; so nothing is
        # needed beside the count: for every particle, while count > 1: go on to the next particle with the count 0,
        # copy to it, set its count to 1 and take 1 from the count here.
        free = np.flatnonzero(count == 0)
        p[free] = p[np.repeat(np.arange(n), np.maximum(count, 1) - 1)]
        p["log_weight"] = 0.0
        p["offset"] += JITTER_OFFSET_DB * self._normal(n)
        p["half_loss"] = np.abs(p["half_loss"] + JITTER_HALF_LOSS_DB * self._normal(n))
        p["turn"] += JITTER_TURN_RAD * self._normal(n)


def _sum(values):
    """The sum in 32 bits, one value after the other as on the chip; ``numpy.sum`` adds in another order."""
    return np.cumsum(values)[-1]
