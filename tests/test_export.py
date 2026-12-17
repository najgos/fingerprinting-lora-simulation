"""Tests of the CSV export of the fingerprint map: header, exact read-back, integer frames, overwrite, errors."""
import csv

import numpy as np
import pytest

from lorasim import Settings, SweepResult, save_map_csv, save_sweep_csv, simulate

STATIONS = ((0.0, 0.0), (60.0, 0.0), (0.0, 40.0), (60.0, 40.0))


def read(path):
    with open(path, newline="", encoding="utf-8") as fh:
        rows = list(csv.reader(fh))
    return rows[0], rows[1:]


def test_map_reads_back_exactly(tmp_path):
    result = simulate(Settings(width_m=60, height_m=40, spacing_m=7, stations=STATIONS, test_points=20, seed=3))
    path = tmp_path / "map.csv"
    save_map_csv(result, path)
    header, rows = read(path)
    assert header == ["x_m", "y_m", "rssi_s1", "rssi_s2", "rssi_s3", "rssi_s4",
                      "frames_s1", "frames_s2", "frames_s3", "frames_s4"]
    assert len(rows) == result.n_nodes
    data = np.array([[float(v) for v in row] for row in rows])
    assert np.array_equal(data[:, 0], result.map_x) and np.array_equal(data[:, 1], result.map_y)
    assert np.array_equal(data[:, 2:6], result.map_rssi)
    assert np.array_equal(data[:, 6:10], result.map_frames)
    assert all(v.isdigit() for row in rows for v in row[6:10])
    assert b"\r" not in path.read_bytes()


def test_overwrite_and_missing_folder(tmp_path):
    small = simulate(Settings(width_m=20, height_m=20, spacing_m=10, test_points=5))
    path = tmp_path / "map.csv"
    path.write_text("old\n" * 1000, encoding="utf-8")
    save_map_csv(small, path)
    assert len(read(path)[1]) == small.n_nodes == 9
    with pytest.raises(OSError):
        save_map_csv(small, tmp_path / "missing" / "map.csv")


def test_sweep_table_reads_back_exactly(tmp_path):
    sr = SweepResult(parameter="k", values=[1, 4], seeds=[1, 2], mean_error_m=[0.1 + 0.2, 13.0 / 7.0],
                     p90_error_m=[2.0 / 3.0, 1e-17])
    path = tmp_path / "sweep.csv"
    save_sweep_csv(sr, path)
    header, rows = read(path)
    assert header == ["value", "mean_error_m", "p90_error_m"]
    assert [row[0] for row in rows] == ["1", "4"]
    assert [float(row[1]) for row in rows] == sr.mean_error_m
    assert [float(row[2]) for row in rows] == sr.p90_error_m
    floats = SweepResult(parameter="rho", values=[0.25, 1.0], seeds=[1], mean_error_m=[1.0, 2.0],
                         p90_error_m=[3.0, 4.0])
    save_sweep_csv(floats, path)
    assert [row[0] for row in read(path)[1]] == ["0.25", "1.0"]
