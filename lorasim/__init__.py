"""LoRa RSSI fingerprinting simulator: radio and propagation model, scan, localization and timing.

Modules:
- radio: time on air, noise floor, sensitivity, reported RSSI
- propagation: free-space, log-distance and two-ray loss, ground values (ITU-R P.527-6)
- shadowing: spectrally generated Gaussian shadowing fields, correlated between stations
- multipath: Ricean / Rayleigh fading amplitudes and zero-mean gain in dB, per frame and receiver position
- localization: NN and WkNN fingerprint matching
- simulation: settings and presets, grid, scan, localization at random test points, timing
- walks: the simulated world of the tracking: update timing, walks, refresh walk and their RSSI (not re-exported)
- radiomap: the map of the tracking, learnt from the scan and the refresh walk by Gaussian processes (not re-exported)
- tracking: the tracker that locates a walking person from observations only, and its evaluation on simulated walks
- sweeps: the error versus one parameter, as the mean over several seeds; ``stop`` and ``Cancelled``
- comparison: the ideal model against each real-world effect alone and all effects together
- sites: a real site, its file and the plan for the receiver (not re-exported)
- recordings: the scan of a real site, read from the files of the receiver (not re-exported)
- routes: the checkpoints of a walk at a real site, for the receiver (not re-exported)
- walk_recordings: a walk at a real site, read from the file of the receiver (not re-exported)
- device_map: the map file of the receiver, computed from a scan (not re-exported)
- corrected_route: the route of a recorded walk corrected afterwards, and its errors (not re-exported)
- live_position: the position as the receiver computes it, the model for its firmware (not re-exported)
- virtual_receiver: simulated scans and walks at a real site in the form the receiver writes, and its live position on
  simulated walks, for trials (not re-exported)
- export: the fingerprint map, a sweep, a comparison, tracked walks and live positions as CSV files
- figures: matplotlib figures of a result, a sweep, a comparison and a tracked walk, saved as PNG (``lorasim.figures``),
  and of a real site, its scan, its map and a recorded walk (``lorasim.site_figures``); not re-exported
- options: the table of the settings (option, kind, panel label and group) and the shared text parsers
- reports: the report of a run and English error texts, shown by the terminal and the window
- arguments: the command-line options of the settings, built from the table (terminal and window command)
- outputs: checks and writing of the files the program is told to write
- field_steps: the steps at a real site with their checks, for the terminal and the window
- field_commands: the terminal commands ``field ...`` for a real site
- figure_layout: fits the figures of a real site to the window (not re-exported)
The terminal command (``python -m lorasim``) and the window (``window``, with ``site_tab``, ``site_dialog`` and
``widgets``) only call these functions; neither imports the other.
"""
import os

# OpenBLAS, the matrix library inside numpy, reads this once, when numpy is loaded, so it stands before every import
# that loads numpy. Only the tracking uses matrices, and they are too small for several threads: those mostly wait for
# each other, for many seconds when other programs keep the processor busy. A value the user has set stays, and so
# does the number of threads of a program that loaded numpy earlier; the results are the same.
os.environ.setdefault("OPENBLAS_NUM_THREADS", "1")

from lorasim.comparison import EFFECTS, CompareResult, compare, ideal_settings
from lorasim.export import save_compare_csv, save_map_csv, save_sweep_csv, save_track_csv
from lorasim.localization import locate
from lorasim.multipath import multipath_frames_db, multipath_gain_db, rice_amplitudes
from lorasim.propagation import MIN_DISTANCE_M, free_space_loss_db, ground_values, log_distance_loss_db, two_ray_loss_db
from lorasim.radio import noise_floor_dbm, reported_rssi, sensitivity_dbm, time_on_air_ms
from lorasim.shadowing import ShadowField, station_shadows
from lorasim.simulation import Settings, SimulationResult, make_grid, preset_settings, simulate
from lorasim.sweeps import SWEEP_PARAMETERS, Cancelled, SweepResult, apply_sweep_value, sweep
from lorasim.tracking import Tracker, TrackResult, track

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
    "TrackResult",
    "Tracker",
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
    "save_track_csv",
    "sensitivity_dbm",
    "simulate",
    "station_shadows",
    "sweep",
    "time_on_air_ms",
    "track",
    "two_ray_loss_db",
]
