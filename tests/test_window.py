"""The window, rendered offscreen: inputs, settings round trips, presets, build_window, runs and their tabs."""
import os

os.environ["QT_QPA_PLATFORM"] = "offscreen"

import dataclasses  # noqa: E402
import sys  # noqa: E402

import numpy as np  # noqa: E402
import pytest  # noqa: E402
from PySide6.QtWidgets import (  # noqa: E402
    QApplication,
    QComboBox,
    QLabel,
    QLineEdit,
    QPlainTextEdit,
    QPushButton,
    QTabWidget,
)

from lorasim import Settings, preset_settings  # noqa: E402
from lorasim.simulation import DEFAULT_SOURCES  # noqa: E402
from lorasim.window import PANEL_GROUPS, MainWindow, build_window  # noqa: E402

OTHER = Settings(width_m=150.0, height_m=80.0, spacing_m=7.5, stations=((0.0, 0.0), (150.0, 0.0), (0.0, 80.0),
                                                                       (-5.0, 40.25)),
                 h_station_m=3.0, h_receiver_m=1.5, sub_band="869.4-869.65", sf=12, bw_khz=500, payload_bytes=0,
                 gap_ms=0.125, tx_dbm=-3.5, gain_dbi=2.0, noise_figure_db=7.0, model="log-distance",
                 ground="dry", d0_m=2.0, pl0_db=-1.0, n=3.333333, sigma_db=3.0, correlation_distance_m=15.0,
                 rho=0.25, k_factor=-2.5, frame_share=0.3, frame_noise_db=1.5, scan_frames=10, loc_frames=8,
                 scan_positions=2, loc_positions=3, test_points=120, method="nn", k=3, seed=123456)


@pytest.fixture(scope="module")
def app():
    return QApplication.instance() or QApplication([])


@pytest.fixture
def win(app):
    window = MainWindow()
    window.show()
    yield window
    window.close()
    window.deleteLater()
    app.processEvents()


def find(win, name, cls=None):
    from PySide6.QtCore import QObject
    found = win.findChild(QObject, name)
    assert found is not None, name
    if cls is not None:
        assert isinstance(found, cls)
    return found


def test_every_field_once_in_the_panel_with_its_source(win):
    names = [name for _, entries in PANEL_GROUPS for name, _ in entries]
    assert sorted(names) == sorted(f.name for f in dataclasses.fields(Settings))
    for name in names:
        assert DEFAULT_SOURCES[name] in find(win, name).toolTip()


def test_layout_and_defaults(win):
    assert "LoRa" in win.windowTitle()
    assert win.width() >= 1200 and win.height() >= 800
    tabs = find(win, "tabs", QTabWidget)
    assert [tabs.tabText(i) for i in range(tabs.count())] == ["Map", "RSSI / coverage", "Error", "Sweeps",
                                                                     "Compare"]
    find(win, "status", QLabel)
    find(win, "run", QPushButton)
    assert win.settings() == Settings()
    assert not win.is_busy() and win.result() is None


def test_round_trip_of_other_settings(win):
    win.set_settings(OTHER)
    assert win.settings() == OTHER
    assert find(win, "k_factor").text() == "-2.5"
    assert find(win, "stations").text() == "0,0 150,0 0,80 -5,40.25"
    for k_factor in ("rayleigh", "none", 9.0):
        s = dataclasses.replace(OTHER, k_factor=k_factor, stations=None, pl0_db=None)
        win.set_settings(s)
        assert win.settings() == s


def test_numbers_are_shown_without_trailing_zeros(win):
    assert find(win, "width_m").text() == "100"
    assert find(win, "h_receiver_m").text() == "1.2"


@pytest.mark.parametrize("text, expected", [
    ("0,0 100,0 0,100 -5,50", ((0.0, 0.0), (100.0, 0.0), (0.0, 100.0), (-5.0, 50.0))),
    ("  (0, 0) (100, 0)  (0, 100) (1.5,2.5) ", ((0.0, 0.0), (100.0, 0.0), (0.0, 100.0), (1.5, 2.5))),
    ("   ", None),
])
def test_stations_text(win, text, expected):
    find(win, "stations", QLineEdit).setText(text)
    assert win.settings().stations == expected


@pytest.mark.parametrize("name, bad", [
    ("stations", "abc"), ("stations", "0,0 1,1 2,2"), ("stations", "0,0 1,1 2,2 3,x"),
    ("stations", "0,0 1,1 2,2 inf,1"),
    ("pl0_db", "x"), ("pl0_db", "nan"), ("k_factor", "x"), ("k_factor", ""),
])
def test_unreadable_text_raises_value_error(win, name, bad):
    find(win, name, QLineEdit).setText(bad)
    with pytest.raises(ValueError):
        win.settings()


def test_preset_fills_in_its_values(win, app):
    preset = find(win, "preset", QComboBox)
    win.set_settings(OTHER)
    for key in ("free-space", "realistic", "open-two-ray"):
        preset.setCurrentIndex(preset.findData(key))
        app.processEvents()
        assert win.settings() == preset_settings(key)


def test_model_enables_its_inputs(win):
    win.set_settings(Settings(model="log-distance"))
    assert find(win, "pl0_db").isEnabled() and not find(win, "ground").isEnabled()
    win.set_settings(Settings())
    assert not find(win, "pl0_db").isEnabled() and find(win, "ground").isEnabled()


def test_set_settings_refuses_an_unknown_choice(win):
    with pytest.raises(ValueError):
        win.set_settings(Settings(model="nonsense"))


def test_build_window_uses_the_evaluate_options(app):
    window = build_window(["--preset", "free-space", "--tx", "14", "--stations", "-5,50", "1,1", "2,2", "3,3"])
    try:
        expected = dataclasses.replace(preset_settings("free-space"), tx_dbm=14.0,
                                       stations=((-5.0, 50.0), (1.0, 1.0), (2.0, 2.0), (3.0, 3.0)))
        assert window.settings() == expected
        assert find(window, "preset").currentData() == "free-space"
    finally:
        window.close()
        window.deleteLater()


def test_build_window_bad_option_exits_with_code_2(app, capsys):
    with pytest.raises(SystemExit) as exc:
        build_window(["--sf", "13"])
    assert exc.value.code == 2
    assert capsys.readouterr().err.startswith("error:")


def type_into(win, name, text, enter=False):
    """Types ``text`` with real key presses into an emptied input, then moves the focus to another input."""
    from PySide6.QtCore import Qt
    from PySide6.QtTest import QTest
    win.activateWindow()
    assert QTest.qWaitForWindowActive(win)
    box = find(win, name)
    box.setFocus()
    assert box.hasFocus()
    box.selectAll()
    QTest.keyClick(box, Qt.Key.Key_Delete)
    QTest.keyClicks(box, text)
    if enter:
        QTest.keyClick(box, Qt.Key.Key_Return)
    find(win, "seed" if name == "width_m" else "width_m").setFocus()
    QApplication.processEvents()
    assert not box.hasFocus()
    return box


@pytest.mark.parametrize("typed, shown, value", [
    ("1,5", "1.5", 1.5), ("0,25", "0.25", 0.25), (",5", "0.5", 0.5), ("2e3", "2000", 2000.0),
    ("1.5E-3", "0.0015", 0.0015), ("-3", "-3", -3.0),
])
def test_typed_numbers_read_comma_as_decimal_point(win, typed, shown, value):
    box = type_into(win, "h_receiver_m", typed)
    assert box.text() == shown
    assert win.settings().h_receiver_m == value


@pytest.mark.parametrize("name, typed", [
    ("h_receiver_m", "1x5"), ("h_receiver_m", "1 5"), ("h_receiver_m", "1..5"), ("h_receiver_m", "1,5,"),
    ("h_receiver_m", "1e"), ("h_receiver_m", "-"), ("h_receiver_m", "1.2345678"), ("width_m", "2000000"),
    ("seed", "1,5"), ("seed", "2e3"), ("seed", "3000000000"), ("seed", "-1"), ("seed", "1.0"),
])
@pytest.mark.parametrize("enter", [False, True])
def test_typed_text_that_is_not_a_value_stays_and_is_refused(win, name, typed, enter):
    box = type_into(win, name, typed, enter)
    # A float input shows a typed ',' as '.'; an int input keeps it.
    assert box.text() == (typed if name == "seed" else typed.replace(",", "."))
    with pytest.raises(ValueError):
        win.settings()
    win.set_settings(Settings())
    assert win.settings() == Settings() and find(win, "h_receiver_m").text() == "1.2"


def test_typed_whole_numbers(win):
    type_into(win, "seed", "2147483647")
    type_into(win, "test_points", "0077")
    assert win.settings().seed == 2**31 - 1 and win.settings().test_points == 77


@pytest.mark.parametrize("change", [
    {"seed": 3_000_000_000}, {"seed": -1}, {"seed": 5.0}, {"width_m": 2e6}, {"tx_dbm": 13.1234567},
    {"width_m": float("nan")}, {"rho": True}, {"k_factor": float("inf")}, {"stations": ((0.0, 0.0),)},
])
def test_set_settings_refuses_what_the_panel_cannot_show_and_changes_nothing(win, change):
    win.set_settings(OTHER)
    with pytest.raises(ValueError):
        win.set_settings(dataclasses.replace(Settings(), **change))
    assert win.settings() == OTHER


@pytest.mark.parametrize("argv", [
    ["--seed", "3000000000"], ["--width", "2000000", "--height", "2000000", "--spacing", "100000"],
    ["--tx", "13.1234567"],
])
def test_build_window_refuses_what_the_panel_cannot_show(app, capsys, argv):
    with pytest.raises(SystemExit) as exc:
        build_window(argv)
    assert exc.value.code == 2
    err = capsys.readouterr().err
    assert err.startswith("error: " + argv[0]) and "Traceback" not in err


def wait(win, app, timeout=60):
    import time
    start = time.perf_counter()
    while win.is_busy():
        app.processEvents()
        time.sleep(0.002)
        assert time.perf_counter() - start < timeout
    app.processEvents()


def canvases(win, name):
    from matplotlib.backends.backend_qtagg import FigureCanvasQTAgg
    from PySide6.QtCore import QCoreApplication, QEvent
    QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
    return win.findChildren(FigureCanvasQTAgg, name)


def test_run_shows_result_figures_and_report(win, app):
    from lorasim import simulate
    from lorasim.__main__ import evaluate_report, format_evaluate
    small = Settings(spacing_m=10, test_points=30, scan_frames=9, seed=5)
    win.set_settings(small)
    win.run()
    assert win.is_busy() and not find(win, "run").isEnabled() and not find(win, "sweep_run").isEnabled()
    win.run()  # ignored while busy
    wait(win, app)
    assert find(win, "run").isEnabled() and not find(win, "status").text().startswith("error:")
    expected = simulate(small)
    assert np.array_equal(win.result().errors_m, expected.errors_m)
    report = find(win, "report", QPlainTextEdit)
    assert report.isReadOnly()
    assert report.toPlainText() == format_evaluate(small, evaluate_report(small, expected))
    for _ in range(2):  # a second run replaces every canvas; only the new ones remain
        for name in ("map_canvas", "rssi_canvas", "error_canvas"):
            assert len(canvases(win, name)) == 1
        win.run()
        wait(win, app)
    # Coverage uses the scan frames of the run, not the panel's current value.
    find(win, "scan_frames").setValue(3)
    find(win, "rssi_view", QComboBox).setCurrentText("Coverage")
    (canvas,) = canvases(win, "rssi_canvas")
    image = next(ax for ax in canvas.figure.axes if ax.images).images[0]
    assert np.allclose(np.asarray(image.get_array()).ravel(), 100 * expected.map_frames[:, 0] / 9)


@pytest.mark.parametrize("field, text", [("stations", "abc"), ("k_factor", "strong")])
def test_run_with_unreadable_text_shows_an_error(win, app, field, text):
    find(win, field, QLineEdit).setText(text)
    win.run()
    assert not win.is_busy() and win.result() is None
    assert find(win, "status").text().startswith("error:") and find(win, "run").isEnabled()


def test_run_refused_by_the_model_shows_an_error_then_a_valid_run_works(win, app):
    win.set_settings(Settings(spacing_m=50, k=10, test_points=20))
    win.run()
    wait(win, app)
    text = find(win, "status").text()
    assert text.startswith("error:") and "\n" not in text and find(win, "run").isEnabled()
    assert win.result() is None
    win.set_settings(Settings(spacing_m=20, test_points=20))
    win.run()
    wait(win, app)
    assert win.result() is not None and not find(win, "status").text().startswith("error:")


@pytest.mark.parametrize("text, expected", [
    ("", None), ("   ", None), ("2 5 10", [2.0, 5.0, 10.0]), ("2, 5, 10", [2.0, 5.0, 10.0]), ("4 ,1", [4.0, 1.0]),
    ("1,5", [1.5]), ("1,5 2,5", [1.5, 2.5]), (",5", [0.5]), ("1.5, 2", [1.5, 2.0]), ("1e1  7.5", [10.0, 7.5]),
])
def test_sweep_values_text(text, expected):
    from lorasim.window import parse_sweep_values
    assert parse_sweep_values(text) == expected


@pytest.mark.parametrize("text", ["abc", "1,5, 2", "2,5,10", "1;2", "1.5.2", "1e999", "nan", "1,5.2"])
def test_sweep_values_text_that_is_unreadable_or_ambiguous_is_refused(text):
    from lorasim.window import parse_sweep_values
    with pytest.raises(ValueError):
        parse_sweep_values(text)


def test_sweep_tab_runs_the_model_sweep_and_keeps_it_after_an_error(win, app):
    from PySide6.QtWidgets import QTableWidget

    from lorasim import SWEEP_PARAMETERS, sweep
    base = Settings(spacing_m=20, test_points=20, seed=7)
    win.set_settings(base)
    param = find(win, "sweep_param", QComboBox)
    assert [param.itemText(i) for i in range(param.count())] == list(SWEEP_PARAMETERS)
    assert "2 3 5 7.5 10 15 20" in find(win, "sweep_values", QLineEdit).placeholderText()
    param.setCurrentText("rho")
    assert find(win, "sweep_values").placeholderText() == "empty = defaults: 0 0.25 0.5 0.75 1"
    find(win, "sweep_values").setText("1, 0,5")  # ambiguous: refused before any work starts
    win.run_sweep()
    assert not win.is_busy() and win.sweep_result() is None
    assert find(win, "status").text().startswith("error:")
    find(win, "sweep_values").setText("0,5 0")
    find(win, "sweep_repeats").setValue(2)
    win.run_sweep()
    assert win.is_busy() and not find(win, "run").isEnabled() and not find(win, "sweep_run").isEnabled()
    win.run_sweep()  # ignored while busy
    win.run()  # ignored while busy
    wait(win, app)
    expected = sweep(base, "rho", values=[0.5, 0.0], seeds=[7, 8])
    assert win.sweep_result() == expected and win.result() is None
    table = find(win, "sweep_table", QTableWidget)
    assert [[table.item(r, c).text() for c in range(3)] for r in range(table.rowCount())] == [
        [v, f"{m:.2f}", f"{p:.2f}"]
        for v, m, p in zip(("0.5", "0"), expected.mean_error_m, expected.p90_error_m, strict=True)]
    assert len(canvases(win, "sweep_canvas")) == 1
    param.setCurrentText("k")
    find(win, "sweep_values").setText("2.5")
    win.run_sweep()
    wait(win, app)
    text = find(win, "status").text()
    assert text.startswith("error:") and "\n" not in text and find(win, "sweep_run").isEnabled()
    assert win.sweep_result() == expected and table.rowCount() == 2


def test_saving_before_a_result_is_an_error_and_the_menu_is_disabled(win, tmp_path):
    from PySide6.QtGui import QAction
    for name in ("save_figures", "export_csv", "export_sweep_csv", "export_compare_csv"):
        assert not find(win, name, QAction).isEnabled()
    for call in (win.save_figures, win.export_csv, win.export_sweep_csv, win.export_compare_csv):
        call(tmp_path / "x")
        assert find(win, "status").text().startswith("error:")
    assert list(tmp_path.iterdir()) == []


def test_save_figures_and_csv_files_equal_the_terminal_files(win, app, tmp_path):
    from PIL import Image
    from PySide6.QtGui import QAction

    from lorasim import figures, save_map_csv, save_sweep_csv, simulate, sweep
    small = Settings(spacing_m=20, test_points=20, scan_frames=7, seed=3)
    win.set_settings(small)
    win.run()
    assert not find(win, "save_figures", QAction).isEnabled()  # disabled while work runs
    wait(win, app)
    assert find(win, "save_figures", QAction).isEnabled() and not find(win, "export_sweep_csv", QAction).isEnabled()
    find(win, "scan_frames").setValue(3)  # coverage must use the run's 7 scan frames
    out = tmp_path / "a" / "b"
    win.save_figures(out)
    status = find(win, "status").text()
    assert not status.startswith("error:") and str(out) in status
    assert sorted(p.name for p in out.iterdir()) == ["coverage.png", "errors.png", "map.png", "rssi.png"]
    expected = simulate(small)
    figures.save_figure(figures.figure_coverage(expected, 7), tmp_path / "coverage.png")
    assert np.array_equal(np.asarray(Image.open(out / "coverage.png")),
                          np.asarray(Image.open(tmp_path / "coverage.png")))
    win.export_csv(tmp_path / "map.csv")
    save_map_csv(expected, tmp_path / "api_map.csv")
    assert (tmp_path / "map.csv").read_bytes() == (tmp_path / "api_map.csv").read_bytes()

    find(win, "sweep_param", QComboBox).setCurrentText("k")
    find(win, "sweep_values").setText("1 3")
    find(win, "sweep_repeats").setValue(1)
    win.run_sweep()
    wait(win, app)
    assert find(win, "export_sweep_csv", QAction).isEnabled()
    win.save_figures(out)
    assert (out / "sweep.png").is_file()
    win.export_sweep_csv(tmp_path / "sweep.csv")
    save_sweep_csv(sweep(Settings(spacing_m=20, test_points=20, scan_frames=3, seed=3), "k", values=[1.0, 3.0],
                         seeds=[3]), tmp_path / "api_sweep.csv")
    assert (tmp_path / "sweep.csv").read_bytes() == (tmp_path / "api_sweep.csv").read_bytes()

    blocker = tmp_path / "file.txt"
    blocker.write_text("x", encoding="utf-8")
    calls = [lambda: win.export_csv(tmp_path / "missing" / "x.csv"), lambda: win.export_csv(tmp_path),
             lambda: win.export_sweep_csv(""), lambda: win.save_figures(blocker / "sub"),
             lambda: win.save_figures(blocker)]
    if sys.platform == "win32":  # '<' is a valid file name character outside Windows
        calls.append(lambda: win.export_csv(tmp_path / "bad<name.csv"))
    for call in calls:
        call()
        text = find(win, "status").text()
        assert text.startswith("error:") and "\n" not in text and text.isascii(), text


def test_save_figures_after_only_a_sweep_writes_the_sweep_figure(win, app, tmp_path):
    from PIL import Image
    from PySide6.QtGui import QAction

    from lorasim import figures, sweep
    base = Settings(spacing_m=20, test_points=20, seed=4)
    win.set_settings(base)
    find(win, "sweep_param", QComboBox).setCurrentText("k")
    find(win, "sweep_values").setText("1 4")
    find(win, "sweep_repeats").setValue(1)
    win.run_sweep()
    assert not find(win, "save_figures", QAction).isEnabled()  # disabled while work runs
    wait(win, app)
    assert win.result() is None
    assert find(win, "save_figures", QAction).isEnabled() and not find(win, "export_csv", QAction).isEnabled()
    out = tmp_path / "out"
    win.save_figures(out)
    status = find(win, "status").text()
    assert not status.startswith("error:") and "sweep.png" in status and "no run yet" in status, status
    assert [p.name for p in out.iterdir()] == ["sweep.png"]
    figures.save_figure(figures.figure_sweep(sweep(base, "k", values=[1.0, 4.0], seeds=[4])), tmp_path / "api.png")
    assert np.array_equal(np.asarray(Image.open(out / "sweep.png")), np.asarray(Image.open(tmp_path / "api.png")))


def test_save_figures_checks_every_target_before_writing_any(win, app, tmp_path):
    import stat
    win.set_settings(Settings(spacing_m=20, test_points=20, seed=2))
    win.run()
    wait(win, app)
    (tmp_path / "errors.png").mkdir()  # written last: no other figure may be written before the refusal
    win.save_figures(tmp_path)
    text = find(win, "status").text()
    assert text.startswith("error:") and "errors.png" in text and "is a folder" in text, text
    assert [p.name for p in tmp_path.iterdir()] == ["errors.png"]
    (tmp_path / "errors.png").rmdir()
    locked = tmp_path / "errors.png"
    locked.write_bytes(b"old")
    locked.chmod(stat.S_IREAD)
    try:
        win.save_figures(tmp_path)
        text = find(win, "status").text()
        assert text.startswith("error:") and "read-only" in text, text
        assert [p.name for p in tmp_path.iterdir()] == ["errors.png"] and locked.read_bytes() == b"old"
    finally:
        locked.chmod(stat.S_IREAD | stat.S_IWRITE)


def test_a_path_under_a_file_is_named_as_a_file(win, app, tmp_path):
    win.set_settings(Settings(spacing_m=20, test_points=20, seed=2))
    win.run()
    wait(win, app)
    blocker = tmp_path / "file.txt"
    blocker.write_text("x", encoding="utf-8")
    for call in (lambda: win.export_csv(blocker / "x.csv"), lambda: win.export_csv(blocker / "sub" / "x.csv"),
                 lambda: win.save_figures(blocker / "sub")):
        call()
        text = find(win, "status").text()
        assert text.startswith("error:") and f"'{blocker}' is a file, not a folder" in text, text
    win.export_csv(tmp_path / "missing" / "x.csv")
    assert "does not exist" in find(win, "status").text()


def test_effect_inputs_and_the_realistic_preset(win, app):
    for name in ("time_sigma_db", "body_loss_db", "rssi_offset_db", "walk_speed_mps", "setup_s", "frame_correlation"):
        field = find(win, name)
        assert "assumption" in field.toolTip() and field.value() == 0
    preset = find(win, "preset", QComboBox)
    preset.setCurrentIndex(preset.findData("realistic"))
    assert win.settings() == preset_settings("realistic")


def test_compare_tab_runs_the_model_comparison_and_keeps_it_after_an_error(win, app, tmp_path):
    from PIL import Image
    from PySide6.QtGui import QAction
    from PySide6.QtWidgets import QTableWidget

    from lorasim import compare, figures, save_compare_csv
    base = Settings(spacing_m=20, test_points=20, seed=6, time_sigma_db=3.0, walk_speed_mps=1.0, setup_s=5.0)
    win.set_settings(base)
    assert find(win, "compare_repeats").value() == 5 and win.compare_result() is None
    find(win, "compare_repeats").setValue(2)
    win.run_compare()
    assert win.is_busy()
    assert not any(find(win, name, QPushButton).isEnabled() for name in ("run", "sweep_run", "compare_run"))
    assert not find(win, "export_compare_csv", QAction).isEnabled()
    win.run_compare()  # ignored while busy
    wait(win, app)
    expected = compare(base, seeds=[6, 7])
    got = win.compare_result()
    assert got == expected and win.result() is None and win.sweep_result() is None
    assert got.labels == ["ideal", "time change", "walking", "all effects"]
    table = find(win, "compare_table", QTableWidget)
    assert [[table.item(r, c).text() for c in range(4)] for r in range(table.rowCount())] == [
        [label, f"{m:.2f}", f"{p:.2f}", f"{t / 3600:.2f}"]
        for label, m, p, t in zip(got.labels, got.mean_error_m, got.p90_error_m, got.scan_time_s, strict=True)]
    assert len(canvases(win, "compare_canvas")) == 1
    assert all(find(win, name, QPushButton).isEnabled() for name in ("run", "sweep_run", "compare_run"))
    assert not find(win, "status").text().startswith("error:")

    assert find(win, "export_compare_csv", QAction).isEnabled() and find(win, "save_figures", QAction).isEnabled()
    out = tmp_path / "figs"
    win.save_figures(out)  # a comparison alone is enough
    status = find(win, "status").text()
    assert not status.startswith("error:") and "no run yet" in status and "no sweep yet" in status, status
    assert [p.name for p in out.iterdir()] == ["compare.png"]
    figures.save_figure(figures.figure_compare(expected), tmp_path / "api.png")
    assert np.array_equal(np.asarray(Image.open(out / "compare.png")), np.asarray(Image.open(tmp_path / "api.png")))
    win.export_compare_csv(tmp_path / "c.csv")
    save_compare_csv(expected, tmp_path / "api.csv")
    assert (tmp_path / "c.csv").read_bytes() == (tmp_path / "api.csv").read_bytes()
    win.export_compare_csv(tmp_path / "missing" / "c.csv")
    assert find(win, "status").text().startswith("error:")

    win.set_settings(Settings(spacing_m=20, test_points=20))  # every effect off: refused, the comparison is kept
    win.run_compare()
    wait(win, app)
    text = find(win, "status").text()
    assert text.startswith("error:") and "effect" in text and "\n" not in text, text
    assert win.compare_result() is got and table.rowCount() == 4 and len(canvases(win, "compare_canvas")) == 1
    assert find(win, "compare_run").isEnabled()
    find(win, "compare_repeats").lineEdit().setText("0")
    win.set_settings(base)
    win.run_compare()  # refused before any work starts
    assert not win.is_busy() and find(win, "status").text().startswith("error:")


def test_cancel_stops_a_sweep_or_comparison_and_keeps_the_previous_result(win, app):
    from PySide6.QtWidgets import QTableWidget

    base = Settings(spacing_m=20, test_points=20, seed=6, body_loss_db=4.0)
    win.set_settings(base)
    cancel = find(win, "cancel", QPushButton)
    assert not cancel.isEnabled()
    win.run()
    assert not cancel.isEnabled()  # a single run cannot be cancelled
    win.cancel()  # does nothing during a run
    wait(win, app)
    assert win.result() is not None and not cancel.isEnabled()
    find(win, "sweep_values").setText("4")
    find(win, "sweep_repeats").setValue(1)
    win.run_sweep()
    wait(win, app)
    find(win, "compare_repeats").setValue(1)
    win.run_compare()
    wait(win, app)
    previous = {"sweep": win.sweep_result(), "comparison": win.compare_result()}
    find(win, "sweep_values").setText("1 4")
    for what, start, get, table, canvas in (
            ("sweep", win.run_sweep, win.sweep_result, "sweep_table", "sweep_canvas"),
            ("comparison", win.run_compare, win.compare_result, "compare_table", "compare_canvas")):
        rows = find(win, table, QTableWidget).rowCount()
        figure = find(win, canvas).figure
        start()
        assert win.is_busy() and cancel.isEnabled()
        cancel.click()  # before the first simulation ends: the work stops at the next one
        assert not cancel.isEnabled()
        wait(win, app)
        text = find(win, "status").text()
        assert "cancel" in text.lower() and not text.startswith("error:"), text
        assert get() is previous[what] and find(win, table, QTableWidget).rowCount() == rows
        assert find(win, canvas).figure is figure
        assert all(find(win, name, QPushButton).isEnabled() for name in ("run", "sweep_run", "compare_run"))
        assert not cancel.isEnabled()
    win.run_sweep()  # the next sweep works normally
    wait(win, app)
    assert win.sweep_result() is not previous["sweep"] and "cancel" not in find(win, "status").text().lower()


def gate_simulation(monkeypatch, number):
    """Makes simulation ``number`` (counted from 1) of the next sweep or comparison wait: returns the events
    ``started`` (set when it began) and ``release`` (set it to let the simulation go on)."""
    import threading

    import lorasim.comparison
    import lorasim.sweeps

    started, release, calls = threading.Event(), threading.Event(), []
    real = lorasim.sweeps.simulate

    def gated(settings):
        calls.append(1)
        if len(calls) == number:
            started.set()
            if not release.wait(30):
                raise RuntimeError("the test never released the simulation")
        return real(settings)

    monkeypatch.setattr(lorasim.sweeps, "simulate", gated)
    monkeypatch.setattr(lorasim.comparison, "simulate", gated)
    return started, release


def test_cancel_during_the_last_simulation_or_after_it_keeps_the_previous_result(win, app, monkeypatch):
    import threading

    from PySide6.QtWidgets import QTableWidget

    import lorasim.window

    win.set_settings(Settings(spacing_m=20, test_points=20, seed=6, body_loss_db=4.0))
    find(win, "sweep_values").setText("4")
    find(win, "sweep_repeats").setValue(1)
    find(win, "compare_repeats").setValue(1)
    win.run_sweep()
    wait(win, app)
    win.run_compare()
    wait(win, app)
    previous = {"sweep": win.sweep_result(), "comparison": win.compare_result()}
    assert None not in previous.values()
    find(win, "sweep_values").setText("1 4")
    cancel = find(win, "cancel", QPushButton)
    cases = (("sweep", win.run_sweep, win.sweep_result, "sweep_table", "sweep_canvas", 2),
             ("comparison", win.run_compare, win.compare_result, "compare_table", "compare_canvas", 3))

    def check_cancelled(what, get, table, canvas, rows, figure):
        text = find(win, "status").text()
        assert "cancel" in text.lower() and not text.startswith("error:"), text
        assert get() is previous[what] and find(win, table, QTableWidget).rowCount() == rows
        assert find(win, canvas).figure is figure
        assert all(find(win, name, QPushButton).isEnabled() for name in ("run", "sweep_run", "compare_run"))
        assert not cancel.isEnabled() and not win.is_busy()

    # Cancel while the last simulation runs (sweep "1 4" x 1 seed: 2; comparison ideal, body loss, all: 3).
    for what, start, get, table, canvas, last in cases:
        rows, figure = find(win, table, QTableWidget).rowCount(), find(win, canvas).figure
        with monkeypatch.context() as patch:
            started, release = gate_simulation(patch, last)
            start()
            assert started.wait(30), f"the last simulation of the {what} never started"
            cancel.click()
            release.set()
            wait(win, app)
        check_cancelled(what, get, table, canvas, rows, figure)

    # Cancel after the model's last check, just before the job returns its value: the value is discarded too.
    for what, start, get, table, canvas, _ in cases:
        rows, figure = find(win, table, QTableWidget).rowCount(), find(win, canvas).figure
        name = "sweep" if what == "sweep" else "compare"
        real, returning, release = getattr(lorasim.window, name), threading.Event(), threading.Event()

        def late(*args, stop, real=real, returning=returning, release=release, **kwargs):
            value = real(*args, stop=stop, **kwargs)
            returning.set()
            release.wait(30)
            return value

        with monkeypatch.context() as patch:
            patch.setattr(lorasim.window, name, late)
            start()
            assert returning.wait(60), f"the {what} never ended"
            cancel.click()
            release.set()
            wait(win, app)
        check_cancelled(what, get, table, canvas, rows, figure)

    win.run_compare()  # the next comparison works normally
    wait(win, app)
    assert win.compare_result() is not previous["comparison"] and "cancel" not in find(win, "status").text().lower()


def test_closing_during_the_last_simulation_cancels_it_and_waits(app, monkeypatch):
    import threading

    window = MainWindow(Settings(spacing_m=20, test_points=20, seed=6, body_loss_db=4.0))
    window.show()
    window._compare_repeats.setValue(1)
    started, release = gate_simulation(monkeypatch, 3)
    window.run_compare()
    worker = window._worker
    assert started.wait(30)
    threading.Timer(0.2, release.set).start()  # the last simulation goes on while close() waits for it
    window.close()
    assert not worker.isRunning() and window.compare_result() is None
    app.processEvents()
    assert not window.is_busy()
    window.deleteLater()
    app.processEvents()


def test_closing_during_a_comparison_cancels_it_and_waits(app):
    window = MainWindow(Settings(spacing_m=2, test_points=20, seed=6, body_loss_db=4.0))
    window.show()
    window.run_compare()
    worker = window._worker
    window.close()
    assert not worker.isRunning() and window.compare_result() is None
    app.processEvents()
    assert not window.is_busy()
    window.deleteLater()
    app.processEvents()
