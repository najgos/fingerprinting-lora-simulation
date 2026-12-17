"""Path loss: free space, log-distance and two-ray over flat ground.

Sources: ITU-R P.525 (free-space loss), ITU-R P.527-6 (ground permittivity: pure water § 5.1.1,
equations 5-13; soil § 5.2, equations 57-70, silty loam from Table 2).
"""
import numpy as np

from lorasim._checks import as_result, check_finite, check_positive

SPEED_OF_LIGHT_M_S = 299_792_458.0
EPS0_F_M = 8.8541878128e-12  # vacuum permittivity

# ITU-R P.527-6 Table 2, soil type 3 (silty loam), and the soil temperature of the model.
SOIL_SAND_PERCENT = 30.63
SOIL_CLAY_PERCENT = 13.48
SOIL_SPECIFIC_GRAVITY = 2.59  # rho_s, g/cm3
SOIL_BULK_DENSITY = 1.5750  # rho_b, g/cm3 (equation 57 gives the same value)
SOIL_TEMPERATURE_C = 23.0
SOIL_ALPHA = 0.65  # equation 64

GROUND_WATER = {"dry": 0.07, "moist": 0.30, "wet": 0.50}  # volumetric water of the silty loam
MODELS = ("two-ray", "log-distance", "free-space")
MIN_DISTANCE_M = 0.1  # every model uses a direct 3-D distance of at least this


def _direct_distance(distance_m):
    """Return the distance as a float array clamped to ``MIN_DISTANCE_M``; ValueError if negative or not finite."""
    distance = np.asarray(distance_m, dtype=float)
    if not np.all(np.isfinite(distance) & (distance >= 0)):
        raise ValueError(f"distance must be finite and not negative, got {distance_m}")
    return np.maximum(distance, MIN_DISTANCE_M)


def _wavelength_m(frequency_mhz):
    return SPEED_OF_LIGHT_M_S / (check_positive(frequency_mhz, "frequency") * 1e6)


def free_space_loss_db(distance_m, frequency_mhz):
    """Free-space loss in dB (ITU-R P.525): 20·log10(4π·d / λ), with d at least ``MIN_DISTANCE_M``."""
    distance = _direct_distance(distance_m)
    return as_result(20 * np.log10(4 * np.pi * distance / _wavelength_m(frequency_mhz)))


def log_distance_loss_db(distance_m, frequency_mhz, d0_m, pl0_db, n):
    """Log-distance loss pl0 + 10·n·log10(d / d0) in dB, never below free-space loss at the same distance.

    The distance d is at least ``MIN_DISTANCE_M``.
    """
    distance = _direct_distance(distance_m)
    d0 = check_positive(d0_m, "reference distance")
    pl0 = check_finite(pl0_db, "pl0")
    exponent = check_finite(n, "n")
    loss = pl0 + 10 * exponent * np.log10(distance / d0)
    return as_result(np.maximum(loss, free_space_loss_db(distance, frequency_mhz)))


def _pure_water_permittivity(f_ghz, temperature_c):
    """Real and imaginary parts of the permittivity of pure water, P.527-6 equations 6-13."""
    theta = 300.0 / (temperature_c + 273.15) - 1.0
    eps_s = 77.66 + 103.3 * theta
    eps_1 = 0.0671 * eps_s
    eps_inf = 3.52 - 7.52 * theta
    f1 = 20.20 - 146.4 * theta + 316.0 * theta**2
    f2 = 39.8 * f1
    x1, x2 = f_ghz / f1, f_ghz / f2
    real = (eps_s - eps_1) / (1 + x1**2) + (eps_1 - eps_inf) / (1 + x2**2) + eps_inf
    imag = x1 * (eps_s - eps_1) / (1 + x1**2) + x2 * (eps_1 - eps_inf) / (1 + x2**2)
    return real, imag


def ground_values(frequency_mhz, water):
    """Silty loam at 23 °C (ITU-R P.527-6 § 5.2): (eps_real, eps_imag, sigma_s_per_m).

    ``water`` is the volumetric water content (0 < water < 1). ``eps_imag`` is ε″ of P.527-6 and already
    contains the conduction loss; ``sigma = eps_imag · 2π·f·ε0``.
    """
    f_hz = check_positive(frequency_mhz, "frequency") * 1e6
    mv = np.asarray(water, dtype=float)
    if not np.all((mv > 0) & (mv < 1)):
        raise ValueError(f"volumetric water content must be between 0 and 1, got {water}")
    f_ghz = f_hz / 1e9
    sand, clay = SOIL_SAND_PERCENT, SOIL_CLAY_PERCENT
    rho_s, rho_b, alpha = SOIL_SPECIFIC_GRAVITY, SOIL_BULK_DENSITY, SOIL_ALPHA

    # Effective conductivity of the free water, equations 67-70.
    sigma_1 = 0.0467 + 0.2204 * rho_b - 0.004111 * sand - 0.006614 * clay
    sigma_2 = -1.645 + 1.939 * rho_b - 0.0225622 * sand + 0.01594 * clay
    x = f_ghz / 1.35
    sigma_eff_real = x * (sigma_1 - sigma_2) / (1 + x**2)
    sigma_eff_imag = sigma_2 + (sigma_1 - sigma_2) / (1 + x**2)

    # Free water, equations 65-66.
    water_real, water_imag = _pure_water_permittivity(f_ghz, SOIL_TEMPERATURE_C)
    share = (rho_s - rho_b) / (rho_s * mv)
    free_real = water_real + 18 * sigma_eff_real / f_ghz * share
    free_imag = water_imag + 18 * sigma_eff_imag / f_ghz * share

    # Four-component mixture, equations 59-63.
    eps_solid = (1.01 + 0.44 * rho_s) ** 2 - 0.062
    beta_real = 1.2748 - 0.00519 * sand - 0.00152 * clay
    beta_imag = 1.33797 - 0.00603 * sand - 0.00166 * clay
    eps_real = (1 + rho_b / rho_s * (eps_solid**alpha - 1) + mv**beta_real * free_real**alpha - mv) ** (1 / alpha)
    eps_imag = (mv**beta_imag * free_imag**alpha) ** (1 / alpha)
    sigma = eps_imag * 2 * np.pi * f_hz * EPS0_F_M
    return as_result(eps_real), as_result(eps_imag), as_result(sigma)


def two_ray_loss_db(distance_m, h_station_m, h_receiver_m, frequency_mhz, water):
    """Two-ray loss in dB over flat silty loam; ``distance_m`` is the horizontal distance.

    Each ray falls off as 1/r over its own path (direct: 3-D distance; reflected: via the image antenna).
    The reflected ray is weighted by the Fresnel coefficient for vertical polarization at the grazing
    angle, with the complex permittivity ε′ − jε″ from :func:`ground_values`. The direct ray is at least
    ``MIN_DISTANCE_M`` long, in its amplitude and its phase; the reflected ray is unchanged.
    """
    distance = np.asarray(distance_m, dtype=float)
    if not np.all(np.isfinite(distance) & (distance >= 0)):
        raise ValueError(f"distance must be finite and not negative, got {distance_m}")
    h_t = check_positive(h_station_m, "station height")
    h_r = check_positive(h_receiver_m, "receiver height")
    lam = _wavelength_m(frequency_mhz)
    eps_real, eps_imag, _ = ground_values(frequency_mhz, water)
    eps = np.asarray(eps_real) - 1j * np.asarray(eps_imag)

    r1 = np.maximum(np.hypot(distance, h_t - h_r), MIN_DISTANCE_M)
    r2 = np.hypot(distance, h_t + h_r)
    sin_psi = (h_t + h_r) / r2
    root = np.sqrt(eps - (1 - sin_psi**2))
    gamma = (eps * sin_psi - root) / (eps * sin_psi + root)
    k = 2 * np.pi / lam
    field = np.exp(-1j * k * r1) / r1 + gamma * np.exp(-1j * k * r2) / r2
    return as_result(-20 * np.log10(lam / (4 * np.pi) * np.abs(field)))


def path_loss_db(model, distance_m, h_station_m, h_receiver_m, frequency_mhz, ground="moist",
                 d0_m=1.0, pl0_db=None, n=2.0):
    """Path loss in dB of ``model`` (one of ``MODELS``) at the horizontal distances ``distance_m``.

    Two-ray uses the horizontal distance with both heights over the ``ground`` of ``GROUND_WATER``;
    free space and log-distance use the 3-D distance between the antennas. Log-distance takes ``d0_m``,
    ``pl0_db`` (None = free-space loss at d0) and ``n``. Every model uses a direct 3-D distance of at
    least ``MIN_DISTANCE_M``. ValueError for an unknown model or ground.
    """
    if model not in MODELS:
        raise ValueError(f"model must be one of {', '.join(MODELS)}, got {model!r}")
    if ground not in GROUND_WATER:
        raise ValueError(f"ground must be one of {', '.join(GROUND_WATER)}, got {ground!r}")
    distance = np.asarray(distance_m, dtype=float)
    if model == "two-ray":
        return two_ray_loss_db(distance, h_station_m, h_receiver_m, frequency_mhz, GROUND_WATER[ground])
    h_t = check_positive(h_station_m, "station height")
    h_r = check_positive(h_receiver_m, "receiver height")
    slant = np.hypot(distance, h_t - h_r)
    if model == "free-space":
        return free_space_loss_db(slant, frequency_mhz)
    pl0 = free_space_loss_db(d0_m, frequency_mhz) if pl0_db is None else pl0_db
    return log_distance_loss_db(slant, frequency_mhz, d0_m, pl0, n)
