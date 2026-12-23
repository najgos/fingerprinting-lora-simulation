"""The route of a recorded walk, corrected afterwards on the computer, and how far the live and the corrected route are
from the known one.

The corrected route comes from the map file and the frames alone, never from the button presses or the live positions:
those are what it is compared with. The method is that of ``lorasim.tracking`` with a delay: the position at an update
is the mean, with the weights of ``DELAY_S`` later, of where the particles were at the time. All numbers about the site
come from the map file, with two exceptions: the number of particles, which the memory of the receiver limits and the
computer does not, and the noise of a map without a refresh walk (:func:`_noise_db2`).

Measured in 12 simulated worlds with 2 walks of 10 minutes each: 4.8 m with a refresh walk and 7.3 m without one,
against 5.2 m and 9.0 m of ``lorasim.tracking``. 5000 particles gave 5.3 m with a refresh walk; twice as many as here,
or a delay of 60 to 150 s, made no clear difference. The delay has to have a limit: every resampling leaves fewer
different particles of long ago.
"""
import math
from dataclasses import dataclass

import numpy as np

from lorasim.radiomap import raster_points, station_directions
from lorasim.simulation import N_STATIONS
from lorasim.sweeps import stop_point
from lorasim.tracking import MAX_PARTICLES, SKIPPED_S, ParticleWalk, WalkModel, particle_count
from lorasim.walk_recordings import Walk

DELAY_S = 90.0
SILENCE_S = 30.0  # farther from the nearest frame than this in time, a position would be a guess
MORE_PARTICLES = 3  # times those of the tracking, up to its MAX_PARTICLES
ASSUMED_NOISE_DB2 = 16.0  # of one update without a refresh walk: 4 dB, an assumption
_STREAM = (0, 12)  # of the random numbers; the simulated world and the virtual receiver use others


@dataclass(frozen=True)
class WalkResult:
    """The routes of a recorded walk. The arrays have one row per update, nan where there is no value."""

    walk: Walk
    corrected: np.ndarray  # (n, 2) m

    @property
    def time_s(self):
        return self.walk.time_s

    @property
    def known(self):
        return self.walk.known

    @property
    def live(self):
        return self.walk.live

    @property
    def late(self):
        """(n,) which updates count: not those of the first ``SKIPPED_S``, while the person is being found."""
        return self.time_s >= SKIPPED_S

    def distances_m(self, route):
        """(n,) from the position on the ``route``, ``"live"`` or ``"corrected"``, to the known one at the same time."""
        return np.hypot(*(getattr(self, route) - self.known).T)

    def errors(self, route):
        """``(updates compared, mean, 90th percentile)`` of :meth:`distances_m` over the updates that count and have
        both positions; the last two are None without any."""
        distances = self.distances_m(route)[self.late]
        distances = distances[np.isfinite(distances)]
        if not distances.size:
            return 0, None, None
        return distances.size, float(np.mean(distances)), float(np.percentile(distances, 90))


def correct_route(device_map, rssi, interval_s, stop=None, progress=None):
    """The corrected positions (n, 2) in m from the ``device_map`` (:class:`~lorasim.device_map.DeviceMap`) and the RSSI
    of the updates (n, 4), nan for no frame. The same input always gives the same route.

    A position rests on frames near it in time: where no station of the map was heard in an update at most ``SILENCE_S``
    away, or in the one before or after if updates are longer, it is nan. ValueError when none was heard at all.
    ``stop`` as in :class:`~lorasim.tracking.Tracker`; ``progress`` (optional) is called with the number of updates
    done.
    """
    heard = np.flatnonzero((np.isfinite(rssi) & device_map.usable).any(axis=1))
    if not heard.size:
        raise ValueError("no station that the map can use was heard")
    delay = math.ceil(DELAY_S / interval_s)
    walk = ParticleWalk(_walk_model(device_map), interval_s, np.random.default_rng(_STREAM))
    route = walk.follow(rssi, delay, stop, progress)[1]
    updates = np.arange(len(rssi))
    following = np.searchsorted(heard, updates)
    after = heard[np.minimum(following, heard.size - 1)]
    before = heard[np.maximum(following - 1, 0)]
    distance = np.minimum(np.abs(after - updates), np.abs(updates - before))
    stop_point(stop)
    route[distance > max(1, math.floor(SILENCE_S / interval_s))] = np.nan
    return route


def _walk_model(device_map):
    """What the particles are told, from the map file. Its variance includes later changes of the site."""
    m = device_map
    size, shape = (m.width_m, m.height_m), m.rssi.shape[:0:-1]
    cos, sin = station_directions(m.stations, *raster_points(size, shape))
    return WalkModel(
        particles=min(MORE_PARTICLES * particle_count(*size), MAX_PARTICLES), size=size, shape=shape,
        mean=m.rssi.reshape(N_STATIONS, -1), variance=m.variance.reshape(N_STATIONS, -1), cos=cos, sin=sin,
        usable=m.usable, correlation_m=m.correlation_m, noise_db2=_noise_db2(m),
        offset_db=(m.offset_db, m.offset_sd_db), refreshed=m.refreshed, body_loss_db=m.body_loss_db, leg_s=m.leg_s)


def _noise_db2(device_map):
    """The noise variance of one update. A refresh walk has measured it; without one the map file only knows what the
    scan shows, which is less than what a walk adds. It is then taken up to twice as large, but not above
    ``ASSUMED_NOISE_DB2``. In 12 simulated worlds of 300 m x 300 m this gave 25 m instead of 30 m, on 100 m x 100 m it
    made no clear difference."""
    noise = device_map.noise_db2
    return noise if device_map.refreshed else max(noise, min(2.0 * noise, ASSUMED_NOISE_DB2))
