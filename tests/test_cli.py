"""The terminal command ``python -m lorasim``, run as a subprocess."""
import dataclasses
import errno
import json
import math
import os
import subprocess
import sys
from pathlib import Path

import numpy as np
import pytest

from lorasim import (
    Settings,
    compare,
    free_space_loss_db,
    ground_values,
    noise_floor_dbm,
    preset_settings,
    simulate,
    sweep,
    time_on_air_ms,
    track,
    two_ray_loss_db,
)

ROOT = Path(__file__).resolve().parent.parent
TRACK_SMALL = ["--track-walks", "1", "--track-minutes", "1", "--refresh-gap", "0", "--test-points", "10",
               "--spacing", "20"]


def run(*args):
    return subprocess.run([sys.executable, "-m", "lorasim", *args], cwd=ROOT, capture_output=True, text=True,
                          check=False, timeout=60)


def link_json(*args):
    result = run("link", *args, "--json")
    assert result.returncode == 0, result.stderr
    return json.loads(result.stdout)


def test_help_lists_the_commands():
    result = run("--help")
    assert result.returncode == 0
    for command in ("link", "evaluate", "sweep", "compare", "track", "window", "defaults"):
        assert command in result.stdout


def test_link_help_shows_options():
    result = run("link", "--help")
    assert result.returncode == 0
    for option in ("--sf", "--bw", "--sub-band", "--nf", "--payload", "--model", "--ground", "--h-station",
                   "--h-receiver", "--d0", "--pl0", "--n", "--distance", "--json"):
        assert option in result.stdout


def test_defaults_json():
    out = link_json()
    assert set(out) == {"frequency_mhz", "time_on_air_ms", "noise_floor_dbm", "sensitivity_dbm", "ground",
                        "distances_m", "path_loss_db"}
    assert out["frequency_mhz"] == 868.1
    assert out["time_on_air_ms"] == pytest.approx(41.216, abs=1e-9)
    assert out["noise_floor_dbm"] == pytest.approx(-117.03, abs=0.005)
    assert out["sensitivity_dbm"] == pytest.approx(-124.53, abs=0.005)
    assert out["ground"]["eps_real"] == pytest.approx(15.490, rel=1e-3)
    assert out["ground"]["eps_imag"] == pytest.approx(1.760, rel=1e-3)
    assert out["ground"]["sigma_s_per_m"] == pytest.approx(0.0850, rel=1e-2)
    assert out["distances_m"] == [100.0]
    assert out["path_loss_db"] == pytest.approx([two_ray_loss_db(100.0, 2.0, 1.2, 868.1, 0.30)], abs=1e-9)


def test_settings_reach_the_model():
    out = link_json("--sf", "12", "--bw", "250", "--nf", "4", "--payload", "20", "--ground", "dry",
                    "--h-station", "3", "--h-receiver", "1.5", "--distance", "0", "50", "1000")
    assert out["frequency_mhz"] == pytest.approx(868.3)
    assert out["time_on_air_ms"] == pytest.approx(time_on_air_ms(12, 250, 20))
    assert out["noise_floor_dbm"] == pytest.approx(noise_floor_dbm(250, 4))
    assert out["sensitivity_dbm"] == pytest.approx(noise_floor_dbm(250, 4) - 20.0)
    assert out["ground"]["eps_real"] == pytest.approx(ground_values(868.3, 0.07)[0])
    assert out["distances_m"] == [0.0, 50.0, 1000.0]
    expected = two_ray_loss_db(np.array([0.0, 50.0, 1000.0]), 3.0, 1.5, 868.3, 0.07)
    assert out["path_loss_db"] == pytest.approx(list(expected))


@pytest.mark.parametrize(("sub_band", "bw", "frequency"), [
    ("868.0-868.6", "125", 868.1),
    ("868.0-868.6", "500", 868.3),
    ("869.4-869.65", "125", 869.525),
    ("869.4-869.65", "250", 869.525),
])
def test_channel_frequency(sub_band, bw, frequency):
    assert link_json("--sub-band", sub_band, "--bw", bw)["frequency_mhz"] == pytest.approx(frequency)


def test_free_space_uses_3d_distance():
    out = link_json("--model", "free-space", "--distance", "100", "1000")
    slant = [math.hypot(100.0, 0.8), math.hypot(1000.0, 0.8)]
    assert out["path_loss_db"] == pytest.approx([free_space_loss_db(d, 868.1) for d in slant])
    assert out["path_loss_db"][1] == pytest.approx(91.2, abs=0.05)


@pytest.mark.parametrize("model", ["free-space", "log-distance", "two-ray"])
def test_equal_heights_at_distance_0_give_the_loss_at_the_minimum_distance(model):
    out = link_json("--model", model, "--h-station", "1.2", "--distance", "0", "0.1")
    if model == "two-ray":
        assert out["path_loss_db"][0] == pytest.approx(two_ray_loss_db(0.0, 1.2, 1.2, 868.1, 0.30))
    else:
        assert out["path_loss_db"] == pytest.approx([free_space_loss_db(0.1, 868.1)] * 2)


def test_evaluate_runs_with_equal_heights():
    result = run("evaluate", "--model", "free-space", "--h-station", "1.2", "--test-points", "20", "--json")
    assert result.returncode == 0, result.stderr
    assert math.isfinite(json.loads(result.stdout)["mean_error_m"])


def test_log_distance_defaults_equal_free_space():
    out = link_json("--model", "log-distance", "--distance", "10", "300")
    slant = [math.hypot(10.0, 0.8), math.hypot(300.0, 0.8)]
    assert out["path_loss_db"] == pytest.approx([free_space_loss_db(d, 868.1) for d in slant])


def test_log_distance_options():
    out = link_json("--model", "log-distance", "--d0", "10", "--pl0", "60", "--n", "3.5", "--h-station", "2",
                    "--h-receiver", "2", "--distance", "1000")
    assert out["path_loss_db"] == pytest.approx([130.0])


def test_text_output_has_values_and_units():
    result = run("link", "--distance", "100", "200")
    assert result.returncode == 0
    text = result.stdout
    for part in ("Frequency:", "868.100 MHz", "Time on air:", "41.216 ms", "Noise floor:", "-117.03 dBm",
                 "Sensitivity:", "-124.53 dBm", "Ground:", "15.490", "S/m", "Path loss:", "100.0 m", "200.0 m", "dB"):
        assert part in text


@pytest.mark.parametrize("args", [
    ["link", "--sf", "13"],
    ["link", "--sf", "6"],
    ["link", "--sf", "7.5"],
    ["link", "--bw", "200"],
    ["link", "--sub-band", "869.4-869.65", "--bw", "500"],
    ["link", "--sub-band", "870"],
    ["link", "--payload", "10.5"],
    ["link", "--payload", "-1"],
    ["link", "--payload", "256"],
    ["link", "--nf", "abc"],
    ["link", "--nf", "inf"],
    ["link", "--nf", "nan"],
    ["link", "--h-station", "inf"],
    ["link", "--h-station", "0"],
    ["link", "--h-receiver", "nan"],
    ["link", "--distance", "inf"],
    ["link", "--distance", "1e400"],
    ["link", "--distance", "-5"],
    ["link", "--model", "log-distance", "--d0", "inf"],
    ["link", "--model", "log-distance", "--d0", "0"],
    ["link", "--model", "log-distance", "--pl0", "nan"],
    ["link", "--model", "log-distance", "--n", "-inf"],
    ["link", "--pl0", "60"],
    ["link", "--model", "okumura"],
    ["link", "--ground", "mud"],
    ["link", "--unknown"],
    ["walk"],
    [],
])
def test_bad_input_gives_error_and_code_2(args):
    result = run(*args)
    assert result.returncode == 2
    assert result.stderr.startswith("error:")
    assert "Traceback" not in result.stderr
    assert result.stdout == ""


EVALUATE_KEYS = {"n_nodes", "spacing_x_m", "spacing_y_m", "method", "k", "seed", "mean_error_m", "median_error_m",
                 "p90_error_m", "max_error_m", "frame_loss_percent", "scan_time_h", "scan_transmit_min",
                 "scan_walk_h", "scan_setup_h", "localization_time_s", "localizations_per_hour", "erp_mw",
                 "erp_limit_mw", "warnings"}


def evaluate_json(*args):
    result = run("evaluate", *args, "--json")
    assert result.returncode == 0, result.stderr
    return json.loads(result.stdout)


def assert_report_equals_model(out, settings):
    model = simulate(settings)
    assert set(out) == EVALUATE_KEYS
    for key in ("n_nodes", "spacing_x_m", "spacing_y_m", "mean_error_m", "median_error_m", "p90_error_m",
                "max_error_m", "frame_loss_percent", "localization_time_s", "localizations_per_hour", "erp_mw",
                "erp_limit_mw", "warnings"):
        assert out[key] == getattr(model, key), key  # not rounded: exactly the model's value
    assert out["scan_time_h"] == model.scan_time_s / 3600
    assert out["scan_transmit_min"] == model.scan_transmit_s / 60
    assert out["scan_walk_h"] == model.scan_walk_s / 3600
    assert out["scan_setup_h"] == model.scan_setup_s / 3600
    assert (out["method"], out["k"], out["seed"]) == (settings.method, settings.k, settings.seed)


def test_evaluate_json_equals_the_model():
    out = evaluate_json("--seed", "3", "--spacing", "10", "--test-points", "200")
    assert_report_equals_model(out, dataclasses.replace(Settings(), seed=3, spacing_m=10, test_points=200))
    assert out["n_nodes"] == 121 and out["warnings"] == []


def test_every_option_sets_its_field():
    out = evaluate_json(
        "--width", "120", "--height", "80", "--spacing", "8", "--stations", "10,20", "110,5", "60,75", "0,-40",
        "--h-station", "5", "--h-receiver", "1.5", "--sub-band", "869.4-869.65", "--sf", "8", "--bw", "250",
        "--tx", "10", "--gain", "0", "--payload", "20", "--gap", "5", "--nf", "8", "--model", "log-distance",
        "--ground", "dry", "--d0", "10", "--pl0", "60", "--n", "3", "--sigma", "6", "--dc", "20", "--k-factor",
        "rayleigh", "--frame-noise", "1", "--frame-share", "0.3", "--rho", "0.2", "--scan-frames", "10",
        "--loc-frames", "5", "--scan-positions", "2", "--loc-positions", "3", "--test-points", "150",
        "--method", "nn", "--k", "3", "--seed", "9")
    expected = Settings(
        width_m=120, height_m=80, spacing_m=8, stations=((10, 20), (110, 5), (60, 75), (0, -40)), h_station_m=5,
        h_receiver_m=1.5, sub_band="869.4-869.65", sf=8, bw_khz=250, tx_dbm=10, gain_dbi=0, payload_bytes=20,
        gap_ms=5, noise_figure_db=8, model="log-distance", ground="dry", d0_m=10, pl0_db=60, n=3, sigma_db=6,
        correlation_distance_m=20, k_factor="rayleigh", frame_noise_db=1, frame_share=0.3, rho=0.2,
        scan_frames=10, loc_frames=5, scan_positions=2, loc_positions=3, test_points=150, method="nn", k=3, seed=9)
    assert_report_equals_model(out, expected)
    assert out["erp_limit_mw"] == 500


@pytest.mark.parametrize("stations", [
    ((0, 0), (100, 0), (0, 100), (-5, 50)),
    ((-5, -5), (100, 0), (0, 100), (100, 100)),
    ((-0.5, 0), (-20.5, -10), (0, 100), (100, -5)),
])
def test_stations_with_negative_coordinates(stations):
    texts = [f"{x:g},{y:g}" for x, y in stations]
    out = evaluate_json("--test-points", "5", "--stations", *texts)
    assert_report_equals_model(out, Settings(test_points=5, stations=stations))


def test_numeric_k_factor_and_free_space_model():
    out = evaluate_json("--k-factor", "6", "--model", "free-space", "--test-points", "50")
    assert_report_equals_model(out, Settings(k_factor=6.0, model="free-space", test_points=50))


def test_option_given_with_a_preset_overrides_it():
    out = evaluate_json("--preset", "free-space", "--sigma", "2", "--n", "2.5", "--seed", "5", "--test-points", "100")
    expected = dataclasses.replace(preset_settings("free-space"), sigma_db=2, n=2.5, seed=5, test_points=100)
    assert_report_equals_model(out, expected)


def test_evaluate_text_report():
    result = run("evaluate", "--test-points", "100")
    assert result.returncode == 0, result.stderr
    out = evaluate_json("--test-points", "100")
    text = result.stdout
    for word in ("mean error", "median", "90th percentile", "frame loss", "scan time", "per hour"):
        assert word in text.lower()
    for part in (f"{out['mean_error_m']:.2f} m", f"{out['median_error_m']:.2f} m", f"{out['p90_error_m']:.2f} m",
                 "441 nodes", "10.10 h", "30.1 min", "4.10 s", "at most 43", "24.3 mW", "25 mW"):
        assert part in text
    assert "warning:" not in text


def test_evaluate_csv_writes_the_map_and_still_reports(tmp_path):
    path = tmp_path / "map.csv"
    result = run("evaluate", "--test-points", "30", "--spacing", "20", "--csv", str(path))
    assert result.returncode == 0, result.stderr
    assert "mean error" in result.stdout.lower()
    model = simulate(Settings(test_points=30, spacing_m=20))
    rows = path.read_text(encoding="utf-8").splitlines()
    assert rows[0] == "x_m,y_m,rssi_s1,rssi_s2,rssi_s3,rssi_s4,frames_s1,frames_s2,frames_s3,frames_s4"
    data = np.array([[float(v) for v in row.split(",")] for row in rows[1:]])
    assert np.array_equal(data[:, 2:6], model.map_rssi) and np.array_equal(data[:, 6:10], model.map_frames)


def test_evaluate_csv_in_a_missing_folder_is_an_error(tmp_path):
    result = run("evaluate", "--test-points", "10", "--csv", str(tmp_path / "missing" / "map.csv"))
    assert result.returncode == 2 and result.stderr.startswith("error:") and "Traceback" not in result.stderr
    assert result.stdout == ""


def test_evaluate_figures_creates_the_folder_and_matches_the_functions(tmp_path):
    from lorasim.figures import figure_errors, figure_map, figure_rssi, save_figure

    folder = tmp_path / "a" / "b"
    result = run("evaluate", "--test-points", "30", "--spacing", "20", "--seed", "4", "--figures", str(folder))
    assert result.returncode == 0, result.stderr
    assert "mean error" in result.stdout.lower()
    model = simulate(Settings(test_points=30, spacing_m=20, seed=4))
    for name, function in (("map", figure_map), ("rssi", figure_rssi), ("errors", figure_errors)):
        own = tmp_path / f"own_{name}.png"
        save_figure(function(model), own)
        assert (folder / f"{name}.png").read_bytes() == own.read_bytes(), name


def test_evaluate_figures_below_a_file_is_an_error(tmp_path):
    blocker = tmp_path / "file.txt"
    blocker.write_text("x", encoding="utf-8")
    for target in (blocker, blocker / "sub"):
        result = run("evaluate", "--test-points", "10", "--figures", str(target))
        assert result.returncode == 2 and result.stderr.startswith("error:") and "Traceback" not in result.stderr


# Texts Windows gives in Polish for a bad name and a missing path: the program must never print them.
POLISH_BAD_NAME = "Nazwa pliku, nazwa katalogu lub składnia etykiety woluminu jest niepoprawna"
POLISH_NO_PATH = "System nie może odnaleźć określonej ścieżki"


def test_os_error_text_ignores_the_localized_strerror():
    from lorasim.__main__ import os_error_text

    assert os_error_text(OSError(errno.ENOENT, POLISH_NO_PATH, "")) == "no such file or folder"
    text = os_error_text(OSError(errno.EINVAL, POLISH_BAD_NAME, "bad<name"))
    assert text.startswith("invalid argument") and "niepoprawna" not in text
    unknown = os_error_text(OSError(errno.EDOM, "Polski tekst systemu"))
    assert unknown == "system error EDOM" and "Polski" not in unknown
    windows = OSError(errno.EINVAL, POLISH_BAD_NAME, "bad<name")
    windows.winerror = 123
    assert os_error_text(windows).endswith("(Windows error 123)")
    assert os_error_text(OSError("cannot save the PNG")) == "cannot save the PNG"
    for code in (errno.ENOENT, errno.EINVAL, errno.EACCES, errno.EDOM):
        assert os_error_text(OSError(code, "żółć")).isascii()


def run_main(*args):
    from lorasim.__main__ import main

    with pytest.raises(SystemExit) as stop:
        main(list(args))
    return stop.value.code


@pytest.mark.parametrize("target", ["makedirs", "save_figure", "save_map_csv", "save_sweep_csv", "save_compare_csv",
                                    "save_track_csv"])
def test_every_write_path_prints_english_os_errors(target, tmp_path, monkeypatch, capsys):
    import lorasim.__main__ as cli
    import lorasim.figures as figures

    def fail(*args, **kwargs):
        raise OSError(errno.EINVAL, POLISH_BAD_NAME, "x")

    owner = {"makedirs": cli.os, "save_figure": figures}.get(target, cli)
    monkeypatch.setattr(owner, target, fail)
    if target == "save_track_csv":
        args = ["track", *TRACK_SMALL, "--csv", str(tmp_path / "t.csv")]
    elif target == "save_compare_csv":
        args = ["compare", "--body-loss", "5", "--repeats", "1", "--test-points", "10", "--spacing", "20",
                "--csv", str(tmp_path / "c.csv")]
    elif target == "save_sweep_csv":
        args = ["sweep", "--param", "k", "--values", "1", "--repeats", "1", "--test-points", "10",
                "--csv", str(tmp_path / "s.csv")]
    elif target == "save_map_csv":
        args = ["evaluate", "--test-points", "10", "--csv", str(tmp_path / "m.csv")]
    else:
        args = ["evaluate", "--test-points", "10", "--figures", str(tmp_path / "figs")]
    assert run_main(*args) == 2
    err = capsys.readouterr().err
    assert err.startswith("error: cannot write the ") and "invalid argument" in err
    assert "niepoprawna" not in err


def test_an_os_error_outside_the_write_paths_is_english(monkeypatch, capsys):
    import lorasim.__main__ as cli

    def fail(settings):
        raise OSError(errno.EACCES, "Odmowa dostępu")

    monkeypatch.setattr(cli, "simulate", fail)
    assert run_main("evaluate", "--test-points", "10") == 2
    assert capsys.readouterr().err == "error: permission denied\n"


@pytest.mark.parametrize("args", [["evaluate", "--figures", ""], ["evaluate", "--csv", ""],
                                  ["sweep", "--param", "k", "--png", ""], ["sweep", "--param", "k", "--csv", ""],
                                  ["compare", "--body-loss", "5", "--png", ""],
                                  ["compare", "--body-loss", "5", "--csv", ""],
                                  ["track", "--png", ""], ["track", "--csv", ""]])
def test_an_empty_output_path_is_refused_in_english(args):
    result = run(*args, "--test-points", "10")
    assert result.returncode == 2 and result.stdout == ""
    assert result.stderr.startswith("error: cannot ") and result.stderr.rstrip().endswith("the path is empty")


@pytest.mark.skipif(sys.platform != "win32", reason="'<' is a valid file name character outside Windows")
def test_a_name_windows_refuses_gives_an_english_error(tmp_path):
    for args in (["--figures", str(tmp_path / "bad<name")], ["--csv", str(tmp_path / "bad<name.csv")]):
        result = run("evaluate", "--test-points", "10", *args)
        assert result.returncode == 2 and result.stdout == "", result.stderr
        assert result.stderr.startswith("error: cannot write the ") and "invalid argument" in result.stderr
        assert result.stderr.isascii(), result.stderr


SWEEP_BASE = ("--test-points", "30", "--spacing", "20")


def test_sweep_json_equals_the_model():
    result = run("sweep", "--param", "spacing_m", "--values", "25", "10", "--repeats", "2", "--seed", "3",
                 "--method", "nn", "--test-points", "30", "--json")
    assert result.returncode == 0, result.stderr
    out = json.loads(result.stdout)
    model = sweep(Settings(test_points=30, seed=3, method="nn"), "spacing_m", values=[25, 10], seeds=[3, 4])
    assert out == {"parameter": "spacing_m", "values": [25.0, 10.0], "seeds": [3, 4],
                   "mean_error_m": model.mean_error_m, "p90_error_m": model.p90_error_m}


def test_sweep_default_values_and_repeats():
    out = json.loads(run("sweep", "--param", "scan_positions", "--repeats", "1", *SWEEP_BASE, "--json").stdout)
    assert out["values"] == [1, 2, 4, 8] and out["seeds"] == [1]
    out = json.loads(run("sweep", "--param", "k", "--values", "2", "--seed", "7", *SWEEP_BASE, "--json").stdout)
    assert out["seeds"] == [7, 8, 9, 10, 11]


def test_sweep_table_csv_and_png(tmp_path):
    from lorasim.figures import figure_sweep, save_figure

    csv_path, png_path = tmp_path / "s.csv", tmp_path / "s.png"
    result = run("sweep", "--param", "k", "--values", "4", "1", "--repeats", "2", *SWEEP_BASE,
                 "--csv", str(csv_path), "--png", str(png_path))
    assert result.returncode == 0, result.stderr
    model = sweep(Settings(test_points=30, spacing_m=20), "k", values=[4, 1], seeds=[1, 2])
    lines = result.stdout.splitlines()
    header = next(line for line in lines if "90th percentile" in line)
    assert "mean" in header
    rows = [line.split() for line in lines[lines.index(header) + 2:]]
    assert rows == [[str(v), f"{m:.2f}", f"{p:.2f}"]
                    for v, m, p in zip(model.values, model.mean_error_m, model.p90_error_m, strict=True)]
    csv_rows = csv_path.read_text(encoding="utf-8").splitlines()
    assert csv_rows[0] == "value,mean_error_m,p90_error_m"
    assert [[float(v) for v in row.split(",")] for row in csv_rows[1:]] == \
        [[v, m, p] for v, m, p in zip(model.values, model.mean_error_m, model.p90_error_m, strict=True)]
    own = tmp_path / "own.png"
    save_figure(figure_sweep(model), own)
    assert png_path.read_bytes() == own.read_bytes()


@pytest.mark.parametrize("args", [
    ["--param", "nonsense"],
    ["--values", "1"],
    ["--param", "k", "--values", "0"],
    ["--param", "k", "--values", "1.5"],
    ["--param", "spacing_m", "--values", "-5"],
    ["--param", "k", "--repeats", "0"],
    ["--param", "k", "--values"],
    ["--param", "k", "--csv", "{tmp}/missing/x.csv"],
    ["--param", "k", "--png", "{tmp}/missing/x.png"],
    ["--param", "k", "--csv", "{tmp}"],
])
def test_bad_sweep_input_gives_error_and_code_2(args, tmp_path):
    args = [arg.replace("{tmp}", str(tmp_path)) for arg in args]
    result = run("sweep", *args, "--test-points", "10")
    assert result.returncode == 2, result.stdout
    assert result.stderr.startswith("error:") and "Traceback" not in result.stderr
    assert result.stdout == ""


COMPARE_BASE = ("--test-points", "30", "--spacing", "20")
COMPARE_KEYS = ("mean_error_m", "median_error_m", "p90_error_m", "frame_loss_percent", "localizations_per_hour")


def test_compare_json_equals_the_model():
    result = run("compare", "--time-sigma", "3", "--walk-speed", "1", "--seed", "2", "--repeats", "2", *COMPARE_BASE,
                 "--json")
    assert result.returncode == 0, result.stderr
    out = json.loads(result.stdout)
    model = compare(Settings(time_sigma_db=3.0, walk_speed_mps=1.0, seed=2, test_points=30, spacing_m=20),
                    seeds=[2, 3])
    assert out["labels"] == ["ideal", "time change", "walking", "all effects"] == model.labels
    assert out["seeds"] == [2, 3]
    for key in COMPARE_KEYS:
        assert out[key] == getattr(model, key), key  # not rounded
    assert out["scan_time_h"] == [s / 3600 for s in model.scan_time_s]


def test_compare_default_repeats_and_preset():
    out = json.loads(run("compare", "--preset", "realistic", "--seed", "4", *COMPARE_BASE, "--json").stdout)
    assert out["seeds"] == [4, 5, 6, 7, 8]
    assert out["labels"] == ["ideal", "time change", "body loss", "receiver offset", "walking", "frame correlation",
                             "all effects"]
    model = compare(dataclasses.replace(preset_settings("realistic"), seed=4, test_points=30, spacing_m=20))
    assert out["mean_error_m"] == model.mean_error_m


def test_compare_table_csv_and_png(tmp_path):
    from lorasim.figures import figure_compare, save_figure

    csv_path, png_path = tmp_path / "c.csv", tmp_path / "c.png"
    result = run("compare", "--body-loss", "6", "--rssi-offset", "-2", "--repeats", "2", *COMPARE_BASE,
                 "--csv", str(csv_path), "--png", str(png_path))
    assert result.returncode == 0, result.stderr
    model = compare(Settings(body_loss_db=6.0, rssi_offset_db=-2.0, test_points=30, spacing_m=20), seeds=[1, 2])
    lines = result.stdout.splitlines()
    header = next(line for line in lines if "90th percentile" in line)
    assert "mean" in header and "seeds 1-2" in result.stdout
    rows = lines[lines.index(header) + 2:]
    assert len(rows) == len(model.labels)
    for row, i in zip(rows, range(len(model.labels)), strict=True):
        label = model.labels[i]
        assert row.startswith(label)
        assert row[len(label):].split() == [
            f"{model.mean_error_m[i]:.2f}", f"{model.median_error_m[i]:.2f}", f"{model.p90_error_m[i]:.2f}",
            f"{model.frame_loss_percent[i]:.3f}", f"{model.scan_time_s[i] / 3600:.2f}",
            f"{model.localizations_per_hour[i]:.1f}"]
    csv_rows = csv_path.read_text(encoding="utf-8").splitlines()
    assert csv_rows[0] == ("label,mean_error_m,median_error_m,p90_error_m,frame_loss_percent,scan_time_h,"
                           "localizations_per_hour")
    assert [row.split(",")[0] for row in csv_rows[1:]] == model.labels
    own = tmp_path / "own.png"
    save_figure(figure_compare(model), own)
    assert png_path.read_bytes() == own.read_bytes()


@pytest.mark.parametrize("args", [
    [],
    ["--preset", "free-space"],
    ["--body-loss", "5", "--repeats", "0"],
    ["--body-loss", "5", "--repeats", "x"],
    ["--body-loss", "-1"],
    ["--frame-correlation", "1.5"],
    ["--time-sigma", "inf"],
    ["--body-loss", "5", "--csv", "{tmp}/missing/x.csv"],
    ["--body-loss", "5", "--png", "{tmp}/missing/x.png"],
    ["--body-loss", "5", "--csv", "{tmp}"],
])
def test_bad_compare_input_gives_error_and_code_2(args, tmp_path):
    args = [arg.replace("{tmp}", str(tmp_path)) for arg in args]
    result = run("compare", *args, "--test-points", "10", "--spacing", "20")
    assert result.returncode == 2, result.stdout
    assert result.stderr.startswith("error:") and "Traceback" not in result.stderr
    assert result.stdout == ""


def test_evaluate_reports_walking_and_setup_only_when_counted():
    args = ("--walk-speed", "0.5", "--setup", "8", "--test-points", "20", "--spacing", "10")
    out = evaluate_json(*args)
    model = simulate(Settings(walk_speed_mps=0.5, setup_s=8.0, test_points=20, spacing_m=10))
    assert out["scan_walk_h"] == model.scan_walk_s / 3600 and out["scan_setup_h"] == model.scan_setup_s / 3600
    assert out["scan_walk_h"] == (11 * 100 + 100) / 0.5 / 3600 and out["scan_setup_h"] == 121 * 8 / 3600
    text = run("evaluate", *args).stdout.lower()
    assert f"walking:           {out['scan_walk_h']:.2f} h" in text
    assert f"set-up:            {out['scan_setup_h']:.2f} h" in text
    text = run("evaluate", "--setup", "8", "--test-points", "20", "--spacing", "10").stdout.lower()
    assert "set-up" in text and "walking" not in text
    text = run("evaluate", "--test-points", "20", "--spacing", "10").stdout.lower()
    assert "walking" not in text and "set-up" not in text


def test_erp_above_the_limit_warns_and_still_reports():
    result = run("evaluate", "--tx", "14", "--test-points", "50")
    assert result.returncode == 0, result.stderr
    warnings = [line for line in result.stdout.splitlines() if line.startswith("warning:")]
    assert len(warnings) == 1 and "e.r.p." in warnings[0]
    assert "mean error" in result.stdout.lower()
    out = evaluate_json("--tx", "14", "--test-points", "50")
    assert len(out["warnings"]) == 1 and "e.r.p." in out["warnings"][0] and out["erp_limit_mw"] == 25


def test_defaults_json_lists_every_setting_with_its_source():
    result = run("defaults", "--json")
    assert result.returncode == 0, result.stderr
    table = json.loads(result.stdout)
    base = Settings()
    assert list(table) == [f.name for f in dataclasses.fields(Settings)]
    references = ("itu-r", "3gpp", "semtech", "erc/rec", "lorawan", "etsi")
    for name, entry in table.items():
        assert set(entry) == {"value", "source"}
        assert entry["value"] == getattr(base, name), name
        source = entry["source"].lower()
        assert "assumption" in source or any(r in source for r in references), name
    named = {"sigma_db": "3gpp tr 38.901", "correlation_distance_m": "3gpp tr 38.901", "k_factor": "3gpp tr 38.901",
             "rho": "3gpp tr 36.942", "ground": "itu-r p.527-6", "sub_band": "erc/rec 70-03"}
    for name, reference in named.items():
        assert reference in table[name]["source"].lower(), name


def test_defaults_text_table():
    result = run("defaults")
    assert result.returncode == 0, result.stderr
    lines = result.stdout.splitlines()
    assert lines[0].split() == ["setting", "default", "source"]
    for f in dataclasses.fields(Settings):
        assert any(line.split()[0] == f.name for line in lines[2:]), f.name
    assert "ERC/REC 70-03" in result.stdout and "assumption" in result.stdout


@pytest.mark.parametrize("args", [
    ["evaluate", "--spacing", "0.4"],
    ["evaluate", "--k", "0"],
    ["evaluate", "--method", "nn", "--k", "500"],
    ["evaluate", "--test-points", "0"],
    ["evaluate", "--preset", "nonsense"],
    ["evaluate", "--frame-share", "1.5"],
    ["evaluate", "--rho", "2"],
    ["evaluate", "--rho", "-0.1"],
    ["evaluate", "--sub-band", "869.4-869.65", "--bw", "500"],
    ["evaluate", "--sf", "13"],
    ["evaluate", "--payload", "256"],
    ["evaluate", "--seed", "-1"],
    ["evaluate", "--seed", "1.5"],
    ["evaluate", "--scan-frames", "2.0"],
    ["evaluate", "--width", "0"],
    ["evaluate", "--width", "nan"],
    ["evaluate", "--sigma", "-1"],
    ["evaluate", "--k-factor", "rice"],
    ["evaluate", "--stations", "1,2", "3,4", "5,6"],
    ["evaluate", "--stations", "1,2", "3,4", "5,6", "7"],
    ["evaluate", "--stations", "1,2", "3,4", "5,6", "-7"],
    ["evaluate", "--stations", "-1,2", "3,4", "5,6"],
    ["evaluate", "--stations", "-1,2,3", "3,4", "5,6", "7,8"],
    ["evaluate", "--stations", "-x,2", "3,4", "5,6", "7,8"],
    ["evaluate", "--pl0", "60"],
    ["evaluate", "--width", "1e300", "--spacing", "1e-300"],
    ["evaluate", "--k-factor", "1e300"],
    ["evaluate", "--tx", "1e300"],
    ["evaluate", "--sigma", "1e200"],
    ["evaluate", "--frame-noise", "1e200"],
    ["evaluate", "--gap", "1e308"],
    ["evaluate", "--scan-frames", "100000000"],
    ["evaluate", "--unknown"],
    ["defaults", "--unknown"],
])
def test_bad_evaluate_input_gives_error_and_code_2(args):
    result = run(*args)
    assert result.returncode == 2
    assert result.stderr.startswith("error:")
    assert "Traceback" not in result.stderr
    assert result.stdout == ""


def test_extreme_but_valid_sizes_still_report():
    out = evaluate_json("--width", "1e-10", "--test-points", "20")
    assert out["n_nodes"] == 42 and out["spacing_x_m"] == 1e-10


def run_window(*args):
    env = dict(os.environ, QT_QPA_PLATFORM="offscreen")
    result = subprocess.run([sys.executable, "-m", "lorasim", "window", *args], cwd=ROOT, capture_output=True,
                            text=True, check=False, timeout=120, env=env)
    # Qt's offscreen platform on Linux writes this warning before the program's own output
    result.stderr = "".join(line for line in result.stderr.splitlines(keepends=True)
                            if "does not support propagateSizeHints" not in line)
    return result


def test_window_command_saves_a_screenshot_and_exits(tmp_path):
    png = tmp_path / "window.png"
    result = run_window("--preset", "free-space", "--spacing", "20", "--test-points", "20", "--screenshot", str(png))
    assert result.returncode == 0, result.stderr
    data = png.read_bytes()
    assert data.startswith(b"\x89PNG\r\n\x1a\n")
    width, height = int.from_bytes(data[16:20], "big"), int.from_bytes(data[20:24], "big")
    assert width >= 1200 and height >= 800


@pytest.mark.parametrize("args", [
    ["--spacing", "0"],  # refused by the run
    ["--seed", "99999999999"],  # the panel cannot show it
    ["--d0", "3"],  # log-distance only
    ["--k-factor", "strong"],
    ["--nonsense"],
])
def test_bad_window_input_gives_error_and_code_2(args, tmp_path):
    result = run_window(*args, "--screenshot", str(tmp_path / "x.png"))
    assert result.returncode == 2
    assert result.stderr.startswith("error:") and "Traceback" not in result.stderr
    assert not (tmp_path / "x.png").exists()


@pytest.mark.parametrize("name", ["", "missing/x.png", pytest.param("bad<name.png", marks=pytest.mark.skipif(
    sys.platform != "win32", reason="'<' is a valid file name character outside Windows"))])
def test_window_screenshot_path_that_cannot_be_written(name, tmp_path):
    result = run_window("--spacing", "50", "--test-points", "5", "--screenshot", str(tmp_path / name))
    assert result.returncode == 2
    assert result.stderr.startswith("error: cannot write the screenshot") and "Traceback" not in result.stderr


def test_window_help_and_terminal_commands_without_qt():
    assert "window" in run("--help").stdout
    assert "--screenshot" in run("window", "--help").stdout
    code = "import sys; from lorasim.__main__ import main; main(['defaults']); assert 'PySide6' not in sys.modules"
    result = subprocess.run([sys.executable, "-c", code], cwd=ROOT, capture_output=True, text=True, check=False,
                            timeout=60)
    assert result.returncode == 0, result.stderr


TRACK_KEYS = ("seed", "interval_s", "delay_s", "offset_db", "body_loss_db", "mean_wknn_m", "p90_wknn_m", "mean_now_m",
              "p90_now_m", "mean_later_m", "p90_later_m")


def test_track_equals_the_model_in_json_csv_png_and_text(tmp_path):
    from lorasim import save_track_csv
    from lorasim.figures import figure_track, figure_track_time, save_figure

    args = ["track", "--preset", "realistic", "--track-walks", "2", "--track-minutes", "2", "--refresh-gap", "20",
            "--track-delay", "12", "--spacing", "10", "--seed", "4"]
    model = track(dataclasses.replace(preset_settings("realistic"), track_walks=2, track_minutes=2.0,
                                      refresh_gap_m=20.0, track_delay_s=12.0, spacing_m=10.0, seed=4))
    csv_path, png_path = tmp_path / "t.csv", tmp_path / "t.png"
    result = run(*args, "--json", "--csv", str(csv_path), "--png", str(png_path), "--walk", "2",
                 "--time-png", str(tmp_path / "time.png"), "--highlight", "now")
    assert result.returncode == 0, result.stderr
    out = json.loads(result.stdout)
    assert set(out) == {*TRACK_KEYS, "walks", "updates", "refresh_min"}
    for key in TRACK_KEYS:
        assert out[key] == getattr(model, key), key  # not rounded, and not dependent on the number of threads
    assert (out["walks"], out["updates"]) == (2, 29)  # 120 s / 4.1216 s
    assert out["refresh_min"] == pytest.approx(580 / 60)  # 5 lines of 100 m and 4 steps of 20 m at 1 m/s
    save_track_csv(model, tmp_path / "own.csv")
    save_figure(figure_track(model, 1, "now"), tmp_path / "own.png")
    save_figure(figure_track_time(model, 1, "now"), tmp_path / "own_time.png")
    assert csv_path.read_bytes() == (tmp_path / "own.csv").read_bytes()
    assert png_path.read_bytes() == (tmp_path / "own.png").read_bytes()
    assert (tmp_path / "time.png").read_bytes() == (tmp_path / "own_time.png").read_bytes()

    text = run(*args).stdout
    assert "9.7 min" in text and "simulated, not measured" in text and "leave out the first 60 s" in text
    lines = text.splitlines()
    header = next(i for i, line in enumerate(lines) if "90th percentile" in line)
    assert "mean" in lines[header]
    for line, label, name in zip(lines[header + 2:], ("WkNN", "now", "after 12 s"), ("wknn", "now", "later"),
                                 strict=False):
        assert line.startswith(label)
        assert line[len(label):].split() == [f"{getattr(model, f'mean_{name}_m'):.2f}",
                                             f"{getattr(model, f'p90_{name}_m'):.2f}"]


def test_track_without_a_refresh_walk():
    result = run("track", *TRACK_SMALL, "--json")
    out = json.loads(result.stdout)
    assert out["refresh_min"] == 0 and out["offset_db"] is None and out["body_loss_db"] is None
    text = run("track", *TRACK_SMALL).stdout
    assert "Refresh walk:  none" in text and "leave out" not in text  # the last update is before 60 s


@pytest.mark.parametrize("args", [
    ["--track-walks", "0"],
    ["--track-minutes", "61"],
    ["--walk", "0"],
    ["--walk", "9"],
    ["--walk", "1.5"],
    ["--csv", "{tmp}/missing/x.csv"],
    ["--png", "{tmp}/missing/x.png"],
    ["--png", "{tmp}"],
    ["--time-png", "{tmp}/missing/x.png"],
    ["--time-png", "{tmp}"],
    ["--time-png", ""],
    ["--highlight", "wknn"],
])
def test_bad_track_input_is_refused_before_the_calculation(args, tmp_path, monkeypatch, capsys):
    import lorasim.__main__ as cli

    def track_must_not_run(settings):
        raise AssertionError("the calculation started")

    monkeypatch.setattr(cli, "track", track_must_not_run)
    assert run_main("track", *(arg.replace("{tmp}", str(tmp_path)) for arg in args)) == 2
    captured = capsys.readouterr()
    assert captured.err.startswith("error:") and captured.out == ""
    assert os.listdir(tmp_path) == []


def test_a_read_only_output_is_refused_before_the_calculation(tmp_path, monkeypatch, capsys):
    import lorasim.__main__ as cli

    def track_must_not_run(settings):
        raise AssertionError("the calculation started")

    monkeypatch.setattr(cli, "track", track_must_not_run)
    locked = tmp_path / "read-only.csv"
    locked.write_text("mine", encoding="utf-8")
    locked.chmod(0o444)
    if os.access(locked, os.W_OK):
        pytest.skip("this user may write read-only files")
    assert run_main("track", "--csv", str(locked)) == 2
    assert capsys.readouterr().err.startswith("error: cannot write the CSV file")
    assert locked.read_text(encoding="utf-8") == "mine" and os.listdir(tmp_path) == ["read-only.csv"]


@pytest.mark.parametrize("command", [["sweep", "--param", "k"], ["compare", "--body-loss", "5"], ["track"]])
def test_two_outputs_with_one_path_are_refused_before_the_calculation(command, tmp_path, monkeypatch, capsys):
    import lorasim.__main__ as cli

    def must_not_run(*args, **kwargs):
        raise AssertionError("the calculation started")

    monkeypatch.setattr(cli, command[0], must_not_run)
    monkeypatch.chdir(tmp_path)
    (tmp_path / "sub").mkdir()
    same = [str(tmp_path / "x.out"), "x.out", "sub/../x.out"]
    if os.name == "nt":
        same.append("X.OUT")
    pairs = [("--csv", "--png")] + ([("--png", "--time-png"), ("--csv", "--time-png")] if command == ["track"] else [])
    for first, second in pairs:
        for path in same:
            assert run_main(*command, first, "x.out", second, path) == 2
            err = capsys.readouterr().err
            assert err.startswith(f"error: {first} and {second} name the same file") and err.count("\n") == 1, err
    assert os.listdir(tmp_path) == ["sub"]


@pytest.mark.parametrize("name", ["map.png", "rssi.png", "errors.png"])
def test_a_csv_that_is_one_of_the_figures_is_refused_before_the_calculation(name, tmp_path, monkeypatch, capsys):
    import lorasim.__main__ as cli

    def must_not_run(settings):
        raise AssertionError("the calculation started")

    monkeypatch.setattr(cli, "simulate", must_not_run)
    monkeypatch.chdir(tmp_path)
    (tmp_path / "figs").mkdir()
    same = [str(tmp_path / "figs" / name), f"figs/{name}", f"figs/../figs/{name}"]
    if os.name == "nt":
        same.append(f"FIGS/{name.upper()}")
    for path in same:
        assert run_main("evaluate", "--figures", "figs", "--csv", path) == 2
        err = capsys.readouterr().err
        assert err.startswith("error: --figures and --csv name the same file") and err.count("\n") == 1, err
    assert os.listdir(tmp_path) == ["figs"] and os.listdir(tmp_path / "figs") == []


@pytest.mark.parametrize("csv, start", [
    ("new", "--figures and --csv name the same file"),
    ("sub/../new", "--figures and --csv name the same file"),
    ("new/map.png", "cannot write the CSV file"),  # its folder does not exist yet
])
def test_a_csv_in_the_way_of_a_new_figures_folder_is_refused_before_the_calculation(csv, start, tmp_path, monkeypatch,
                                                                                    capsys):
    import lorasim.__main__ as cli

    def must_not_run(settings):
        raise AssertionError("the calculation started")

    monkeypatch.setattr(cli, "simulate", must_not_run)
    monkeypatch.chdir(tmp_path)
    (tmp_path / "sub").mkdir()
    assert run_main("evaluate", "--figures", "new", "--csv", csv) == 2
    err = capsys.readouterr().err
    assert err.startswith(f"error: {start}") and err.count("\n") == 1, err
    assert os.listdir(tmp_path) == ["sub"]


def test_a_csv_beside_the_figures_is_written(tmp_path):
    csv = tmp_path / "map.csv"
    run("evaluate", "--test-points", "10", "--spacing", "50", "--figures", str(tmp_path), "--csv", str(csv))
    assert sorted(os.listdir(tmp_path)) == ["errors.png", "map.csv", "map.png", "rssi.png"]


def test_track_report_with_one_update_and_no_delay():
    text = run("track", "--track-walks", "1", "--track-minutes", "0.1", "--track-delay", "0", "--refresh-gap", "0",
               "--spacing", "20").stdout
    assert " 1 update each, " in text  # 6 s hold one update of 4.12 s
    assert "after 0 s: the same as now" in text


@pytest.mark.parametrize("args, start", [
    (["evaluate", "--spacing", "0"], "--spacing must be greater than 0"),
    (["evaluate", "--k", "2000"], "--k must not exceed the number of grid nodes"),
    (["compare", "--body-loss", "-1"], "--body-loss must not be negative"),
    (["track", "--track-minutes", "61"], "--track-minutes must not exceed 60"),
    (["sweep", "--param", "k", "--values", "1.5"], "k must be a whole number"),  # as --param names it
    (["sweep", "--param", "k", "--sigma", "-1"], "--sigma must not be negative"),
])
def test_a_refusal_of_the_model_names_the_option(args, start, capsys):
    assert run_main(*args) == 2
    assert capsys.readouterr().err.startswith(f"error: {start}")


def test_window_screenshot_names_the_option_in_a_refusal(tmp_path):
    result = run_window("--spacing", "0", "--screenshot", str(tmp_path / "x.png"))
    assert result.returncode == 2 and result.stderr.startswith("error: --spacing must be greater than 0")
    assert os.listdir(tmp_path) == []


def test_checking_an_output_path_leaves_the_files_as_they_are(tmp_path):
    from lorasim.outputs import check_output_file

    old = tmp_path / "old.csv"
    old.write_text("mine", encoding="utf-8")
    check_output_file(str(old), "CSV file")
    check_output_file(str(tmp_path / "new.csv"), "CSV file")
    assert old.read_text(encoding="utf-8") == "mine" and os.listdir(tmp_path) == ["old.csv"]


@pytest.mark.parametrize("command, option, name", [
    *(("evaluate", option, name) for option, name in (("--csv", "scan.csv"), ("--figures", "map.png"),
                                                      ("--figures", "errors.png"))),
    *((command, option, "scan.csv") for command in ("sweep", "compare", "track") for option in ("--csv", "--png")),
    ("track", "--time-png", "scan.csv"), ("window", "--screenshot", "scan.csv")])
@pytest.mark.parametrize("kind, content", [("scan", b"#lorasim-scan,1\n#site,01234567\n"), ("map", b"LMAP\x01\x00")])
def test_no_command_replaces_a_file_of_the_receiver(command, option, name, kind, content, tmp_path, monkeypatch,
                                                    capsys):
    import lorasim.__main__ as cli

    def must_not_run(*args, **kwargs):
        raise AssertionError("the calculation started")

    for function in ("simulate", "sweep", "compare", "track"):
        monkeypatch.setattr(cli, function, must_not_run)
    path = tmp_path / name
    path.write_bytes(content)
    needed = ["--param", "k"] if command == "sweep" else []
    assert run_main(command, *needed, option, str(tmp_path if option == "--figures" else path)) == 2
    err = capsys.readouterr().err
    assert err.startswith("error: cannot write the ") and name in err and f"a {kind} of the receiver" in err, err
    assert path.read_bytes() == content and os.listdir(tmp_path) == [name]
