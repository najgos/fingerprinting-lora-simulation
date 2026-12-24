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
                                                                     "Compare", "Tracking", "Real site"]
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


def test_preset_list_follows_the_settings(win, app):
    from PySide6.QtCore import Qt
    from PySide6.QtTest import QTest
    preset = find(win, "preset", QComboBox)
    assert preset.currentData() == "open-two-ray"
    for key in ("realistic", "free-space", "open-two-ray"):
        win.set_settings(preset_settings(key))
        assert preset.currentData() == key
    win.set_settings(OTHER)
    assert preset.currentIndex() == -1 and preset.placeholderText() == "None (own settings)"
    assert win.settings() == OTHER and preset.count() == 3
    # The user edits the values of a preset, opens the list and chooses the preset shown there again.
    win.set_settings(preset_settings("realistic"))
    find(win, "sigma_db").setValue(7.0)
    assert preset.currentData() == "realistic" and win.settings() != preset_settings("realistic")
    preset.showPopup()
    app.processEvents()
    QTest.keyClick(preset.view(), Qt.Key.Key_Return)
    app.processEvents()
    assert win.settings() == preset_settings("realistic") and preset.currentData() == "realistic"


@pytest.mark.parametrize("changed, start", [
    ({"run": {"spacing_m": 0.0}}, "Grid spacing (m) must be greater than 0"),
    ({"run_sweep": {"k": 0}}, "Neighbours k (WkNN) must be an integer of at least 1"),
    ({"run_compare": {"body_loss_db": -1.0}}, "Body loss (dB) must not be negative"),
    ({"run_track": {"track_minutes": 0.0}}, "Length of a walk (min) must be greater than 0"),
])
def test_a_refusal_of_the_model_names_the_label_of_the_panel(win, app, changed, start):
    (method, fields), = changed.items()
    win.set_settings(Settings(**fields))
    getattr(win, method)()
    wait(win, app)
    assert find(win, "status").text().startswith(f"error: {start}")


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
        assert find(window, "preset").currentIndex() == -1  # the options changed the preset's values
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
    for name in ("save_figures", "export_csv", "export_sweep_csv", "export_compare_csv", "export_track_csv"):
        assert not find(win, name, QAction).isEnabled()
    for call in (win.save_figures, win.export_csv, win.export_sweep_csv, win.export_compare_csv,
                 win.export_track_csv):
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


@pytest.mark.parametrize("kind, content", [("walk", b"#lorasim-walk,1\n#site,01234567\n"), ("map", b"LMAP\x01\x00")])
def test_no_export_replaces_a_file_of_the_receiver(kind, content, win, app, tmp_path):
    win.set_settings(Settings(spacing_m=20, test_points=20, seed=2))
    win.run()
    wait(win, app)
    for name, save in (("map.csv", lambda: win.export_csv(tmp_path / "map.csv")),
                       ("errors.png", lambda: win.save_figures(tmp_path))):
        (tmp_path / name).write_bytes(content)
        save()
        text = find(win, "status").text()
        assert text.startswith("error: cannot") and name in text and f"is a {kind} of the receiver" in text, text
        assert [p.name for p in tmp_path.iterdir()] == [name] and (tmp_path / name).read_bytes() == content
        (tmp_path / name).write_bytes(b"#lorasin")  # any other file makes way as before
        save()
        assert not find(win, "status").text().startswith("error:") and (tmp_path / name).read_bytes() != b"#lorasin"
        for path in tmp_path.iterdir():
            path.unlink()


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


WORK_BUTTONS = ("run", "sweep_run", "compare_run", "track_run")
QUICK_TRACK = dataclasses.replace(preset_settings("realistic"), seed=6, spacing_m=20.0, test_points=20, track_walks=3,
                                  track_minutes=1.5, track_delay_s=20.0)


def track_table(win):
    from PySide6.QtWidgets import QTableWidget
    table = find(win, "track_table", QTableWidget)
    return [[table.item(r, c).text() for c in range(table.columnCount())] for r in range(table.rowCount())]


def track_title(win):
    (canvas,) = canvases(win, "track_canvas")
    return canvas.figure.get_suptitle()


def test_track_tab_shows_the_tracking_and_redraws_without_calculating(win, app, monkeypatch):
    from PySide6.QtWidgets import QSpinBox

    from lorasim import track
    walk = find(win, "track_walk", QSpinBox)
    view, highlight = find(win, "track_view", QComboBox), find(win, "track_highlight", QComboBox)
    choices = (walk, view, highlight)
    assert [view.itemText(i) for i in range(view.count())] == ["Map", "Over time"]
    assert [highlight.itemText(i) for i in range(4)] == ["All paths", "True path", "Now", "After the delay"]
    assert win.track_result() is None and not any(field.isEnabled() for field in choices)
    win.set_settings(QUICK_TRACK)
    find(win, "track_run", QPushButton).click()
    assert win.is_busy() and find(win, "cancel").isEnabled()
    assert not any(find(win, name).isEnabled() for name in WORK_BUTTONS)
    win.run_track()  # ignored while busy
    wait(win, app)
    assert all(find(win, name).isEnabled() for name in WORK_BUTTONS) and not find(win, "cancel").isEnabled()
    got, expected = win.track_result(), track(QUICK_TRACK)
    assert np.array_equal(got.later_x, expected.later_x) and win.result() is None
    assert track_table(win) == [
        ["WkNN", f"{expected.mean_wknn_m:.2f}", f"{expected.p90_wknn_m:.2f}"],
        ["now", f"{expected.mean_now_m:.2f}", f"{expected.p90_now_m:.2f}"],
        ["after 20 s", f"{expected.mean_later_m:.2f}", f"{expected.p90_later_m:.2f}"]]
    assert (walk.minimum(), walk.maximum(), walk.value()) == (1, 3, 1) and all(field.isEnabled() for field in choices)
    assert track_title(win).startswith("Walk 1 of 3, simulated, ")
    note = find(win, "track_note", QPlainTextEdit).toPlainText()
    assert "after 20 s: " in note and "Refresh walk" in note and "18.2 min" in note  # 10 x 100 m + 90 m

    def never(*args, **kwargs):
        raise AssertionError("a choice must not start a calculation")

    monkeypatch.setattr(win, "_start", never)
    status = find(win, "status").text()
    walk.setValue(3)
    assert track_title(win).startswith("Walk 3 of 3, simulated, ")
    highlight.setCurrentText("Now")
    lines = {ln.get_gid(): ln for ln in canvases(win, "track_canvas")[0].figure.axes[0].get_lines()}
    assert lines["stop now"].get_markerfacecolor() != lines["stop later"].get_markerfacecolor()
    pale = lines["stop later"].get_markerfacecolor()
    view.setCurrentText("Over time")
    assert track_title(win) == "Walk 3 of 3, simulated: position over time"
    line = canvases(win, "track_canvas")[0].figure.axes[0].get_lines()[2]
    assert line.get_color() == pale and np.array_equal(line.get_ydata(), expected.later_x[2])
    highlight.setCurrentText("After the delay")
    line = canvases(win, "track_canvas")[0].figure.axes[1].get_lines()[2]
    assert line.get_color() != pale and np.array_equal(line.get_ydata(), expected.later_y[2])
    assert not win.is_busy() and win.track_result() is got and find(win, "status").text() == status


def test_a_second_tracking_with_fewer_walks_and_a_refused_and_a_cancelled_one(win, app):
    walk = find(win, "track_walk")
    win.set_settings(QUICK_TRACK)
    win.run_track()
    wait(win, app)
    walk.setValue(3)
    find(win, "track_highlight", QComboBox).setCurrentText("True path")
    find(win, "track_view", QComboBox).setCurrentText("Over time")
    win.set_settings(dataclasses.replace(QUICK_TRACK, track_walks=2, track_delay_s=0.0))
    win.run_track()
    wait(win, app)
    got = win.track_result()
    assert got.true_x.shape[0] == 2 and (walk.maximum(), walk.value(), walk.text()) == (2, 2, "2 of 2")
    assert track_title(win).startswith("Walk 2 of 2, ")  # the view and the highlight stay, too
    assert find(win, "track_highlight").currentText() == "True path"
    table, figure = track_table(win), find(win, "track_canvas").figure
    assert table[2][0] == "after 0 s" and "the same as now" in find(win, "track_note").toPlainText()

    def check_kept():
        assert win.track_result() is got and track_table(win) == table
        assert find(win, "track_canvas").figure is figure and walk.maximum() == 2
        assert all(find(win, name).isEnabled() for name in WORK_BUTTONS) and not find(win, "cancel").isEnabled()

    win.set_settings(dataclasses.replace(QUICK_TRACK, track_minutes=61.0))  # refused by the model
    win.run_track()
    wait(win, app)
    text = find(win, "status").text()
    assert text.startswith("error: Length of a walk (min) must not exceed 60") and "\n" not in text, text
    check_kept()
    win.set_settings(QUICK_TRACK)
    type_into(win, "track_delay_s", "4x")  # refused before any work starts
    win.run_track()
    assert not win.is_busy() and find(win, "status").text().startswith("error: Delay of the second result (s)")
    check_kept()

    win.set_settings(dataclasses.replace(QUICK_TRACK, track_walks=50, track_minutes=60.0))  # takes minutes
    win.run_track()
    walk.setValue(1)  # the previous tracking can still be looked at
    assert track_title(win).startswith("Walk 1 of 2, ") and win.is_busy()
    figure = find(win, "track_canvas").figure
    find(win, "cancel", QPushButton).click()
    assert not find(win, "cancel").isEnabled()
    wait(win, app, timeout=15)
    text = find(win, "status").text()
    assert "cancel" in text.lower() and "previous tracking" in text and not text.startswith("error:"), text
    check_kept()


def test_a_typed_walk_is_drawn_once_complete(win, app, monkeypatch):
    from PySide6.QtCore import Qt
    from PySide6.QtTest import QTest
    win.set_settings(dataclasses.replace(QUICK_TRACK, track_walks=12, track_minutes=0.5))
    win.run_track()
    wait(win, app)
    walk = find(win, "track_walk")
    drawn, make = [], win._track_figure
    monkeypatch.setattr(win, "_track_figure", lambda result, n: drawn.append(n) or make(result, n))
    find(win, "tabs", QTabWidget).setCurrentIndex(5)
    walk.selectAll()
    QTest.keyClicks(walk, "12")
    assert drawn == []
    QTest.keyClick(walk, Qt.Key.Key_Return)
    assert drawn == [12] and track_title(win).startswith("Walk 12 of 12, ")
    QTest.keyClick(walk, Qt.Key.Key_Down)
    assert drawn == [12, 11]


def test_saving_a_tracking_alone(win, app, tmp_path):
    from PIL import Image
    from PySide6.QtGui import QAction

    from lorasim import figures, save_track_csv
    win.set_settings(QUICK_TRACK)
    win.run_track()
    assert not find(win, "export_track_csv", QAction).isEnabled()  # disabled while work runs
    wait(win, app)
    assert find(win, "export_track_csv", QAction).isEnabled() and find(win, "save_figures", QAction).isEnabled()
    find(win, "track_walk").setValue(2)
    find(win, "track_highlight", QComboBox).setCurrentText("After the delay")
    out, result = tmp_path / "figs", win.track_result()
    win.save_figures(out)
    status = find(win, "status").text()
    assert status.startswith("Saved track.png and track_time.png") and "no comparison yet" in status, status
    assert sorted(p.name for p in out.iterdir()) == ["track.png", "track_time.png"]
    for name, draw in (("track.png", figures.figure_track), ("track_time.png", figures.figure_track_time)):
        figures.save_figure(draw(result, 1, "later"), tmp_path / name)
        assert np.array_equal(np.asarray(Image.open(out / name)), np.asarray(Image.open(tmp_path / name)))
    win.export_track_csv(tmp_path / "t.csv")
    save_track_csv(result, tmp_path / "api.csv")
    assert (tmp_path / "t.csv").read_bytes() == (tmp_path / "api.csv").read_bytes()
    win.export_track_csv(tmp_path / "missing" / "t.csv")
    assert find(win, "status").text().startswith("error:")


def test_track_canvas_keeps_its_height_in_a_small_window(win, app):
    tabs = find(win, "tabs", QTabWidget)
    tabs.setCurrentIndex(5)
    win.set_settings(dataclasses.replace(QUICK_TRACK, track_walks=1, track_delay_s=600.0))
    win.run_track()
    wait(win, app)
    table = find(win, "track_table")
    for size in ((1360, 880), (100, 100)):
        win.resize(*size)
        app.processEvents()
        canvas = find(win, "track_canvas")
        assert canvas.height() >= 480 and canvas.width() >= 480
        assert win.height() <= 880
        # The whole table is visible without a scroll bar.
        assert not table.horizontalScrollBar().isVisible() and not table.verticalScrollBar().isVisible()
    # The tab does not make the smallest window wider than the Compare tab already does.
    assert tabs.widget(5).minimumSizeHint().width() <= tabs.widget(4).minimumSizeHint().width()


def test_closing_during_a_tracking_cancels_it_and_waits(app):
    import time
    window = MainWindow(dataclasses.replace(QUICK_TRACK, track_walks=50, track_minutes=60.0))
    window.show()
    window.run_track()
    worker = window._worker
    start = time.perf_counter()
    window.close()
    assert time.perf_counter() - start < 10
    assert not worker.isRunning() and window.track_result() is None
    app.processEvents()
    assert not window.is_busy()
    window.deleteLater()
    app.processEvents()
