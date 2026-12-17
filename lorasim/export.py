"""Export of results to CSV files, written only where the user asks."""
import numpy as np

MAP_HEADER = ("x_m", "y_m", "rssi_s1", "rssi_s2", "rssi_s3", "rssi_s4",
              "frames_s1", "frames_s2", "frames_s3", "frames_s4")
SWEEP_HEADER = ("value", "mean_error_m", "p90_error_m")
COMPARE_HEADER = ("label", "mean_error_m", "median_error_m", "p90_error_m", "frame_loss_percent", "scan_time_h",
                  "localizations_per_hour")


def _write_lines(path, lines):
    with open(path, "w", encoding="utf-8", newline="\n") as fh:
        fh.write("\n".join(lines) + "\n")


def _number_text(value):
    """An int as a whole number, anything else as ``repr(float(value))`` (reads back exactly)."""
    if isinstance(value, (int, np.integer)) and not isinstance(value, bool):
        return str(int(value))
    return repr(float(value))


def save_map_csv(result, path):
    """Write the fingerprint map of a :class:`~lorasim.simulation.SimulationResult` to ``path``.

    One header line, then one row per node in map order: position, the four fingerprints in dBm and the four
    received frame counts. Floats are written with ``repr`` so they read back exactly, frame counts as integers.
    An existing file is overwritten; a missing folder raises ``OSError``.
    """
    map_x = np.asarray(result.map_x, dtype=float)
    map_y = np.asarray(result.map_y, dtype=float)
    rssi = np.asarray(result.map_rssi, dtype=float)
    frames = np.asarray(result.map_frames)
    lines = [",".join(MAP_HEADER)]
    for i in range(map_x.size):
        values = [repr(float(map_x[i])), repr(float(map_y[i]))]
        values += [repr(float(v)) for v in rssi[i]]
        values += [str(int(v)) for v in frames[i]]
        lines.append(",".join(values))
    _write_lines(path, lines)


def save_sweep_csv(sweep_result, path):
    """Write a :class:`~lorasim.sweeps.SweepResult` to ``path`` as ``value,mean_error_m,p90_error_m``.

    One header line, then one row per value in the sweep's order. The errors are written with ``repr`` so
    they read back exactly; a value as applied (an int for the integer parameters). An existing file is
    overwritten; a missing folder raises ``OSError``.
    """
    lines = [",".join(SWEEP_HEADER)]
    for value, mean, p90 in zip(sweep_result.values, sweep_result.mean_error_m, sweep_result.p90_error_m,
                                strict=True):
        lines.append(",".join((_number_text(value), repr(float(mean)), repr(float(p90)))))
    _write_lines(path, lines)


def save_compare_csv(compare_result, path):
    """Write a :class:`~lorasim.comparison.CompareResult` to ``path``, one row per label in the comparison's order.

    Header ``label,mean_error_m,median_error_m,p90_error_m,frame_loss_percent,scan_time_h,localizations_per_hour``;
    every value is the mean over the seeds, written with ``repr`` so it reads back exactly; ``scan_time_h`` is
    ``scan_time_s / 3600``. An existing file is overwritten; a missing folder raises ``OSError``.
    """
    c = compare_result
    lines = [",".join(COMPARE_HEADER)]
    for row in zip(c.labels, c.mean_error_m, c.median_error_m, c.p90_error_m, c.frame_loss_percent, c.scan_time_s,
                   c.localizations_per_hour, strict=True):
        label, mean, median, p90, loss, scan_s, per_hour = row
        numbers = (mean, median, p90, loss, float(scan_s) / 3600.0, per_hour)
        lines.append(",".join((str(label), *(repr(float(v)) for v in numbers))))
    _write_lines(path, lines)
