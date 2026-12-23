"""Comparison of ideal and realistic results: the effect of each real-world effect alone and of all together.

The rows are "ideal" (every effect off), then one row per effect of ``EFFECTS`` that is on in the settings (the
ideal settings plus that effect's fields), then "all effects" (the settings themselves). Every row runs
``simulate(replace(row_settings, seed=seed))`` with the same seeds and reports the mean over the seeds.
"""
import dataclasses
from dataclasses import dataclass

import numpy as np

from lorasim.simulation import Settings, _check_settings, simulate
from lorasim.sweeps import check_stop, default_seeds, stop_point

# Effect label -> the Settings fields it consists of, in the order of the comparison rows.
EFFECTS = {
    "time change": ("time_sigma_db",),
    "body loss": ("body_loss_db",),
    "receiver offset": ("rssi_offset_db",),
    "walking": ("walk_speed_mps", "setup_s"),
    "frame correlation": ("frame_correlation",),
}
EFFECT_FIELDS = tuple(name for fields in EFFECTS.values() for name in fields)
# The real-world effects that act only on the tracking: off in the ideal settings, but no rows of a comparison.
TRACKING_EFFECT_FIELDS = ("drift_sigma_db", "facing_spread_deg")
IDEAL_LABEL = "ideal"
ALL_LABEL = "all effects"
# Why a comparison with every effect off is refused; it names the effects as the comparison rows do, which reads the
# same in the terminal and the window (the fields' option and panel names differ between them).
NO_EFFECT_TEXT = ("a comparison needs at least one real-world effect on (" + ", ".join(EFFECTS) + "): turn one of "
                  "them on (a value other than 0), or use the preset realistic")
# The SimulationResult values a comparison reports, each as the mean over the seeds.
COMPARE_VALUES = ("mean_error_m", "median_error_m", "p90_error_m", "frame_loss_percent", "scan_time_s",
                  "localizations_per_hour")


@dataclass
class CompareResult:
    """Result of :func:`compare`: per row label the mean over the seeds of each reported value."""

    labels: list
    seeds: list
    mean_error_m: list
    median_error_m: list
    p90_error_m: list
    frame_loss_percent: list
    scan_time_s: list
    localizations_per_hour: list  # a float mean of the ints of the runs


def _check_type(settings):
    if not isinstance(settings, Settings):
        raise ValueError(f"settings must be a Settings object, got {type(settings).__name__}")


def ideal_settings(settings):
    """``settings`` with every real-world effect off (all effect fields at 0, those of the tracking too)."""
    _check_type(settings)
    return dataclasses.replace(settings, **{name: 0.0 for name in EFFECT_FIELDS + TRACKING_EFFECT_FIELDS})


def _is_on(settings, fields):
    return any(getattr(settings, name) != 0 for name in fields)


def compare_rows(settings):
    """The rows of a comparison as ``(label, settings)`` pairs; ValueError when no effect is on."""
    _check_type(settings)
    ideal = ideal_settings(settings)
    rows = [(IDEAL_LABEL, ideal)]
    for label, fields in EFFECTS.items():
        if _is_on(settings, fields):
            rows.append((label, dataclasses.replace(ideal, **{name: getattr(settings, name) for name in fields})))
    if len(rows) == 1:
        raise ValueError(NO_EFFECT_TEXT)
    rows.append((ALL_LABEL, settings))
    return rows


def compare(settings, seeds=None, stop=None):
    """Compare the ideal model with each effect that is on alone and with all effects; returns a CompareResult.

    ``seeds=None`` takes ``settings.seed + i`` for i = 0..4; every row runs on the same seeds. ``stop``
    (optional) is called before every simulation and once after the last; when it returns True the comparison
    raises :class:`~lorasim.sweeps.Cancelled`, so a stop during the last simulation discards it as well.
    ValueError when no effect is on, for no seeds, or for any setting the simulation refuses.
    """
    rows = compare_rows(settings)
    check_stop(stop)
    seeds = default_seeds(settings, seeds)
    if not seeds:
        raise ValueError("a comparison needs at least one seed")
    # Every row is checked before the first simulation, so a refused setting fails at once.
    for _, row in rows:
        _check_settings(row)
    values = {name: [] for name in COMPARE_VALUES}
    for _, row in rows:
        runs = []
        for seed in seeds:
            stop_point(stop)
            runs.append(simulate(dataclasses.replace(row, seed=seed)))
        for name in COMPARE_VALUES:
            values[name].append(float(np.mean([getattr(r, name) for r in runs])))
    stop_point(stop)  # a stop during the last simulation discards it too
    return CompareResult(labels=[label for label, _ in rows], seeds=[int(s) for s in seeds], **values)
