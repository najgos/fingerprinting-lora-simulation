"""LoRa radio link: time on air, receiver noise floor, sensitivity, reported RSSI and the EU868 sub-bands.

Sources: Semtech AN1200.13 (time on air, SNR limits per spreading factor); ERC/REC 70-03 annex 1 and the
LoRaWAN EU868 regional parameters (sub-bands, duty cycles, e.r.p. limits, channels).
"""
from typing import NamedTuple

import numpy as np

from lorasim._checks import as_result, check_finite, check_positive

SPREADING_FACTORS = (7, 8, 9, 10, 11, 12)

# Lowest SNR (dB) at which a frame is still demodulated, per spreading factor (Semtech).
SNR_LIMIT_DB = {7: -7.5, 8: -10.0, 9: -12.5, 10: -15.0, 11: -17.5, 12: -20.0}

THERMAL_NOISE_DBM_PER_HZ = -174.0

CODING_RATE = 1  # 4/5, as CR in the Semtech formula (4/(4+CR))
PREAMBLE_SYMBOLS = 8
EXPLICIT_HEADER = True
CRC_ON = True
LOW_DATA_RATE_SYMBOL_MS = 16.0  # low data rate optimisation for symbols longer than this

BANDWIDTHS_KHZ = (125, 250, 500)
ERP_BELOW_EIRP_DB = 2.15  # e.r.p. = e.i.r.p. - 2.15 dB (half-wave dipole gain)


class SubBand(NamedTuple):
    low_mhz: float
    high_mhz: float
    channel_mhz: float  # used by a 125 kHz frame; wider channels use the centre of the sub-band
    duty_cycle: float
    erp_limit_mw: float


# ERC/REC 70-03 sub-bands used by LoRaWAN EU868.
SUB_BANDS = {
    "868.0-868.6": SubBand(868.0, 868.6, 868.1, 0.01, 25.0),
    "869.4-869.65": SubBand(869.4, 869.65, 869.525, 0.10, 500.0),
}


def sub_band(name):
    """The ``SubBand`` called ``name``; ValueError for an unknown name."""
    if name not in SUB_BANDS:
        raise ValueError(f"sub-band must be one of {', '.join(SUB_BANDS)} (MHz), got {name!r}")
    return SUB_BANDS[name]


def channel_frequency_mhz(sub_band_name, bw_khz):
    """Carrier frequency in MHz: the 125 kHz channel of the sub-band, or its centre for wider channels.

    ValueError if the sub-band is unknown or the bandwidth is wider than the sub-band.
    """
    band = sub_band(sub_band_name)
    bw = float(check_positive(bw_khz, "bandwidth"))
    width_khz = (band.high_mhz - band.low_mhz) * 1e3
    if bw > width_khz + 1e-6:
        raise ValueError(f"a {bw_khz:g} kHz channel does not fit the {sub_band_name} MHz sub-band "
                         f"({width_khz:g} kHz wide)")
    return band.channel_mhz if bw == 125 else (band.low_mhz + band.high_mhz) / 2


def _check_sf(sf):
    sf_arr = np.asarray(sf)
    if not np.all(np.isin(sf_arr, SPREADING_FACTORS)):
        raise ValueError(f"spreading factor must be one of {SPREADING_FACTORS}, got {sf}")
    return sf_arr.astype(int)


def time_on_air_ms(sf, bw_khz, payload_bytes):
    """Frame duration in ms (Semtech formula: CR 4/5, 8-symbol preamble, explicit header, CRC on)."""
    sf = _check_sf(sf)
    bw_khz = check_positive(bw_khz, "bandwidth")
    payload = check_finite(payload_bytes, "payload")
    if not np.all((payload >= 0) & (payload == np.floor(payload))):
        raise ValueError(f"payload must be a whole number of bytes, not negative, got {payload_bytes}")

    t_sym_ms = 2.0**sf / bw_khz
    de = (t_sym_ms > LOW_DATA_RATE_SYMBOL_MS).astype(int)
    ih = 0 if EXPLICIT_HEADER else 1
    crc = 1 if CRC_ON else 0
    numerator = 8 * payload - 4 * sf + 28 + 16 * crc - 20 * ih
    payload_symbols = 8 + np.maximum(np.ceil(numerator / (4 * (sf - 2 * de))) * (CODING_RATE + 4), 0)
    preamble_ms = (PREAMBLE_SYMBOLS + 4.25) * t_sym_ms
    return as_result(preamble_ms + payload_symbols * t_sym_ms)


def noise_floor_dbm(bw_khz, noise_figure_db):
    """Receiver noise floor in dBm: -174 dBm/Hz + 10·log10(BW) + NF."""
    bw_hz = check_positive(bw_khz, "bandwidth") * 1e3
    noise_figure = check_finite(noise_figure_db, "noise figure")
    return as_result(THERMAL_NOISE_DBM_PER_HZ + 10 * np.log10(bw_hz) + noise_figure)


def sensitivity_dbm(sf, bw_khz, noise_figure_db):
    """Weakest receivable signal in dBm: noise floor plus the SNR limit of the spreading factor."""
    sf = _check_sf(sf)
    snr_limit = np.vectorize(SNR_LIMIT_DB.__getitem__, otypes=[float])(sf)
    return as_result(np.asarray(noise_floor_dbm(bw_khz, noise_figure_db)) + snr_limit)


def reported_rssi(signal_dbm, noise_dbm):
    """RSSI the receiver reports: signal plus noise power, rounded to 0.5 dB steps."""
    total_mw = 10 ** (np.asarray(signal_dbm, dtype=float) / 10) + 10 ** (np.asarray(noise_dbm, dtype=float) / 10)
    return as_result(np.round(2 * 10 * np.log10(total_mw)) / 2)
