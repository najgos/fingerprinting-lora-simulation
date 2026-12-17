"""Input checks and result conversion shared by the model modules."""
import numpy as np


def check_positive(value, name):
    """Return ``value`` as a float array; raise ValueError unless every element is positive and finite."""
    arr = np.asarray(value, dtype=float)
    if not np.all(np.isfinite(arr) & (arr > 0)):
        raise ValueError(f"{name} must be positive and finite, got {value}")
    return arr


def check_finite(value, name):
    """Return ``value`` as a float array; raise ValueError unless every element is finite."""
    arr = np.asarray(value, dtype=float)
    if not np.all(np.isfinite(arr)):
        raise ValueError(f"{name} must be finite, got {value}")
    return arr


def as_result(value):
    """Return a plain float for scalar results, an array otherwise."""
    value = np.asarray(value, dtype=float)
    return float(value) if value.ndim == 0 else value


def check_rng(rng):
    """Return ``rng``; raise ValueError unless it is a ``numpy.random.Generator``."""
    if not isinstance(rng, np.random.Generator):
        raise ValueError(f"rng must be a numpy.random.Generator, got {type(rng).__name__}")
    return rng


def check_count(value, name, minimum, maximum=None):
    """Return ``value`` as an int; raise ValueError unless it is an integer from ``minimum`` to ``maximum``.

    bool and floats (even 4.0) are refused.
    """
    if (isinstance(value, bool) or not isinstance(value, (int, np.integer)) or value < minimum
            or (maximum is not None and value > maximum)):
        bounds = f"of at least {minimum}" if maximum is None else f"from {minimum} to {maximum}"
        raise ValueError(f"{name} must be an integer {bounds}, got {value!r}")
    return int(value)


def check_fraction(value, name):
    """Return ``value`` as a float; raise ValueError unless it is a number in [0, 1]."""
    if (isinstance(value, bool) or not isinstance(value, (int, float, np.integer, np.floating))
            or not 0.0 <= float(value) <= 1.0):
        raise ValueError(f"{name} must be a number in [0, 1], got {value!r}")
    return float(value)
