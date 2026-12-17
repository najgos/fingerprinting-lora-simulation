"""LoRa RSSI fingerprinting simulator: radio and propagation model, scan, localization and timing.

Modules:
- radio: time on air, noise floor, sensitivity, reported RSSI
- propagation: free-space, log-distance and two-ray loss, ground values (ITU-R P.527-6)
- shadowing: spectrally generated Gaussian shadowing fields, correlated between stations
- multipath: Ricean / Rayleigh fading amplitudes and zero-mean gain in dB, per frame and receiver position
- localization: NN and WkNN fingerprint matching
- simulation: settings and presets, grid, scan, localization at random test points, timing
- sweeps: the error versus one parameter, as the mean over several seeds; ``stop`` and ``Cancelled``
- comparison: the ideal model against each real-world effect alone and all effects together
- export: the fingerprint map, a sweep and a comparison as CSV files
- figures: matplotlib figures of a result, a sweep and a comparison, saved as PNG (``lorasim.figures``, not re-exported)
- options: the table of the settings (option, kind, panel label and group) and the shared text parsers
- reports: the report of a run and English error texts, shown by the terminal and the window
- arguments: the command-line options of the settings, built from the table (terminal and window command)
The terminal command (``python -m lorasim``) and the window only call these functions; neither imports the other.
"""
from lorasim.comparison import EFFECTS, CompareResult, compare, ideal_settings
from lorasim.export import save_compare_csv, save_map_csv, save_sweep_csv
from lorasim.localization import locate
from lorasim.multipath import multipath_frames_db, multipath_gain_db, rice_amplitudes
from lorasim.propagation import MIN_DISTANCE_M, free_space_loss_db, ground_values, log_distance_loss_db, two_ray_loss_db
from lorasim.radio import noise_floor_dbm, reported_rssi, sensitivity_dbm, time_on_air_ms
from lorasim.shadowing import ShadowField, station_shadows
from lorasim.simulation import Settings, SimulationResult, make_grid, preset_settings, simulate
from lorasim.sweeps import SWEEP_PARAMETERS, Cancelled, SweepResult, apply_sweep_value, sweep

__all__ = [
    "EFFECTS",
    "MIN_DISTANCE_M",
    "SWEEP_PARAMETERS",
    "Cancelled",
    "CompareResult",
    "Settings",
    "ShadowField",
    "SimulationResult",
    "SweepResult",
    "apply_sweep_value",
    "compare",
    "free_space_loss_db",
    "ground_values",
    "ideal_settings",
    "locate",
    "log_distance_loss_db",
    "make_grid",
    "multipath_frames_db",
    "multipath_gain_db",
    "noise_floor_dbm",
    "preset_settings",
    "reported_rssi",
    "rice_amplitudes",
    "save_compare_csv",
    "save_map_csv",
    "save_sweep_csv",
    "sensitivity_dbm",
    "simulate",
    "station_shadows",
    "sweep",
    "time_on_air_ms",
    "two_ray_loss_db",
]
