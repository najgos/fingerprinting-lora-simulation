"""Sweeps: the localization error versus one parameter, as the mean over several seeds.

For every value and seed a sweep runs ``simulate(replace(apply_sweep_value(settings, parameter, value),
seed=seed))`` and reports per value the mean over the seeds of ``mean_error_m`` and of ``p90_error_m``.
"""
import dataclasses
import math
from dataclasses import dataclass

import numpy as np

from lorasim.simulation import Settings, _number, simulate

# Parameter name -> default values. Every name except zone_m is a field of Settings.
SWEEP_PARAMETERS = {
    "spacing_m": (2, 3, 5, 7.5, 10, 15, 20),
    "zone_m": (25, 50, 100, 200, 400),
    "scan_frames": (1, 2, 5, 10, 20, 50),
    "loc_frames": (1, 2, 5, 10, 20, 50),
    "scan_positions": (1, 2, 4, 8),
    "rho": (0, 0.25, 0.5, 0.75, 1),
    "h_station_m": (1, 1.2, 2, 3, 5, 10),
    "k": (1, 2, 3, 4, 6, 8),
}
INTEGER_PARAMETERS = ("scan_frames", "loc_frames", "scan_positions", "k")
DEFAULT_REPEATS = 5


class Cancelled(Exception):
    """Raised by :func:`sweep` and :func:`~lorasim.comparison.compare` when ``stop()`` asks to stop."""


def check_stop(stop):
    """``stop`` as given: None or a callable; ValueError otherwise."""
    if stop is not None and not callable(stop):
        raise ValueError(f"stop must be None or a callable, got {stop!r}")
    return stop


def stop_point(stop):
    """Called before every simulation and once after the last: raises :class:`Cancelled` when ``stop()`` returns True.

    The check after the last simulation discards it when the stop came while it ran, so a stop at any moment
    gives ``Cancelled``. A ``Cancelled`` raised by ``stop`` itself propagates as well.
    """
    if stop is not None and stop():
        raise Cancelled("stopped; the simulation that was running is discarded")


def stoppable(items, stop, progress=None, every=2000):
    """The ``items``, for a long loop: :func:`stop_point` comes before every ``every`` of them. ``progress`` (optional)
    is called there with the number of items done, but not before the first."""
    for i, item in enumerate(items):
        if i % every == 0:
            stop_point(stop)
            if progress is not None and i:
                progress(i)
        yield item


def default_seeds(settings, seeds):
    """``seeds`` as a list of ints; None means ``settings.seed + i`` for i = 0 .. DEFAULT_REPEATS - 1."""
    if seeds is None:
        if isinstance(settings.seed, bool) or not isinstance(settings.seed, (int, np.integer)):
            raise ValueError(f"seed must be an integer, got {settings.seed!r}")
        return [int(settings.seed) + i for i in range(DEFAULT_REPEATS)]
    return list(seeds)


@dataclass
class SweepResult:
    """Result of :func:`sweep`: per value the mean over the seeds of the mean and 90th-percentile error."""

    parameter: str
    values: list  # as applied
    seeds: list
    mean_error_m: list
    p90_error_m: list


def _check_parameter(parameter):
    if not isinstance(parameter, str) or parameter not in SWEEP_PARAMETERS:
        raise ValueError(f"sweep parameter must be one of {', '.join(SWEEP_PARAMETERS)}, got {parameter!r}")
    return parameter


def _sweep_value(parameter, value):
    """``value`` as it is applied: an int for the integer parameters, a float otherwise."""
    number = _number(value, parameter)
    if parameter in INTEGER_PARAMETERS:
        if not number.is_integer():
            raise ValueError(f"{parameter} must be a whole number, got {value!r}")
        return int(number)
    return number


def apply_sweep_value(settings, parameter, value):
    """The settings for one sweep value.

    ``zone_m`` sets the longer side of the area: ``f = value / max(width_m, height_m)`` multiplies the width,
    the height, the grid spacing and both coordinates of given stations, so the number of nodes stays the
    same. Whole-number values of the integer parameters (e.g. 4.0) become ints; other fractions are refused.
    """
    if not isinstance(settings, Settings):
        raise ValueError(f"settings must be a Settings object, got {type(settings).__name__}")
    _check_parameter(parameter)
    value = _sweep_value(parameter, value)
    if parameter != "zone_m":
        return dataclasses.replace(settings, **{parameter: value})
    if value <= 0:
        raise ValueError(f"zone_m must be greater than 0, got {value:g}")
    width, height = _number(settings.width_m, "width_m"), _number(settings.height_m, "height_m")
    if width <= 0 or height <= 0:
        raise ValueError(f"the area must have a positive size, got {width:g} x {height:g}")
    f = value / max(width, height)
    stations = settings.stations
    if stations is not None:
        try:
            stations = tuple((_number(x, "station x") * f, _number(y, "station y") * f) for x, y in stations)
        except (TypeError, ValueError):
            raise ValueError(f"stations must be None or 4 (x, y) pairs, got {settings.stations!r}") from None
    return dataclasses.replace(settings, width_m=width * f, height_m=height * f,
                               spacing_m=_number(settings.spacing_m, "spacing_m") * f, stations=stations)


def sweep(settings, parameter, values=None, seeds=None, stop=None):
    """Run the simulation for every value with every seed; returns a :class:`SweepResult`.

    ``values=None`` takes the defaults of ``SWEEP_PARAMETERS``; ``seeds=None`` takes ``settings.seed + i``
    for i = 0..4. ValueError for an unknown parameter, no values, no seeds, or a value the simulation refuses.
    ``stop`` (optional) is called before every simulation and once after the last; when it returns True the
    sweep raises :class:`Cancelled`, so a stop during the last simulation discards it as well.
    """
    _check_parameter(parameter)
    if not isinstance(settings, Settings):
        raise ValueError(f"settings must be a Settings object, got {type(settings).__name__}")
    check_stop(stop)
    values = list(SWEEP_PARAMETERS[parameter] if values is None else values)
    if not values:
        raise ValueError("a sweep needs at least one value")
    seeds = default_seeds(settings, seeds)
    if not seeds:
        raise ValueError("a sweep needs at least one seed")
    # Every value is applied before the first simulation, so a refused value fails at once.
    bases = [apply_sweep_value(settings, parameter, value) for value in values]
    applied = [_sweep_value(parameter, value) for value in values]
    mean_error, p90_error = [], []
    for value, base in zip(values, bases, strict=True):
        runs = []
        for seed in seeds:
            stop_point(stop)
            runs.append(simulate(dataclasses.replace(base, seed=seed)))
        mean_error.append(float(np.mean([r.mean_error_m for r in runs])))
        p90_error.append(float(np.mean([r.p90_error_m for r in runs])))
        if not (math.isfinite(mean_error[-1]) and math.isfinite(p90_error[-1])):
            raise ValueError(f"{parameter} = {value!r} gives a non-finite error")
    stop_point(stop)  # a stop during the last simulation discards it too
    return SweepResult(parameter=parameter, values=applied, seeds=[int(s) for s in seeds],
                       mean_error_m=mean_error, p90_error_m=p90_error)
