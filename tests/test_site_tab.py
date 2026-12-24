"""The tab "Real site" of the window, rendered offscreen: what works when, and what every step changes and leaves."""
import os

os.environ["QT_QPA_PLATFORM"] = "offscreen"

import time  # noqa: E402

import pytest  # noqa: E402
from PySide6.QtCore import QObject, QTimer  # noqa: E402
from PySide6.QtWidgets import QApplication, QFileDialog, QPushButton, QWidget  # noqa: E402

from lorasim import field_steps as steps  # noqa: E402
from lorasim import site_figures, site_tab  # noqa: E402
from lorasim.__main__ import main  # noqa: E402
from lorasim.site_tab import BUTTONS, Stop, _name_order  # noqa: E402
from lorasim.sweeps import Cancelled  # noqa: E402
from lorasim.window import MainWindow  # noqa: E402

POINTS = "5,5 35,5 35,15 5,15"
VIEWS = ["Site", "Scan: RSSI", "Scan: coverage", "Map: RSSI", "Map: uncertainty", "Walk: routes", "Walk: over time",
         "Walk: errors"]


@pytest.fixture(scope="module")
def app():
    return QApplication.instance() or QApplication([])


@pytest.fixture(scope="module")
def recorded(tmp_path_factory):
    """The files of a whole path at one site, made in the terminal, and the file of another site."""
    folder = tmp_path_factory.mktemp("recorded")
    at = {name: str(folder / name) for name in ("site.json", "other.json", "scan.csv", "lines.csv", "refresh.csv",
                                                "map.bin", "route.csv", "walk.csv")}
    world = ("--preset", "realistic")
    for args in (("new", at["site.json"], "--name", "Yard", "--width", "40", "--height", "20", "--frames-per-direction",
                  "2"),
                 ("new", at["other.json"], "--name", "Other", "--width", "30", "--height", "20"),
                 ("simulate-scan", at["site.json"], "--out", at["scan.csv"], *world),
                 ("route", at["site.json"], "--lines", "7", "--out", at["lines.csv"]),
                 ("simulate-walk", at["site.json"], at["lines.csv"], "--out", at["refresh.csv"], *world,
                  "--drift-sigma", "0"),
                 ("map", at["site.json"], at["scan.csv"], "--out", at["map.bin"]),
                 ("route", at["site.json"], "--points", *POINTS.split(), "--out", at["route.csv"]),
                 ("simulate-walk", at["site.json"], at["route.csv"], "--map", at["map.bin"], "--walk", "2", "--out",
                  at["walk.csv"], *world)):
        assert main(["field", *args]) == 0, args
    return at


class Tab:
    """The tab as its user works with it: ``click`` presses a button, answers the file dialog and waits."""

    def __init__(self, app, monkeypatch):
        self.app = app
        self.window = MainWindow()
        self.window.show()
        self.window._tabs.setCurrentIndex(6)
        self.files, self.asked = [], []
        for name in ("getOpenFileName", "getSaveFileName", "getOpenFileNames"):
            monkeypatch.setattr(QFileDialog, name, staticmethod(lambda *a, _name=name, **k: (self._answer(_name), "")))
        monkeypatch.setattr(QFileDialog, "getExistingDirectory", staticmethod(lambda *a, **k: self._answer("folder")))

    def _answer(self, name):
        self.asked.append(name)
        return self.files.pop(0)

    def find(self, name):
        found = self.window.findChild(QObject, name)
        assert found is not None, name
        return found

    def press(self, name, *files):
        assert self.find(name).isEnabled(), self.find(name).toolTip()
        self.files = [file if isinstance(file, list) else str(file) for file in files]
        self.find(name).click()

    def wait(self, until=None):
        end = time.monotonic() + 30
        while (self.window.is_busy() if until is None else not until()):
            assert time.monotonic() < end
            self.app.processEvents()
            time.sleep(0.002)
        self.app.processEvents()
        return self.status

    def click(self, name, *files):
        self.press(name, *files)
        return self.wait()

    @property
    def status(self):
        return self.find("status").text()

    @property
    def views(self):
        return [self.find("site_view").itemText(i) for i in range(self.find("site_view").count())]

    def enabled(self):
        return {name for name in BUTTONS if self.find(name).isEnabled()}

    def shown(self):
        """What must stay after a step that is refused or cancelled."""
        return (self.views, self.find("site_view").currentText(), self.find("site_report").toPlainText(),
                self.window._site_tab._state, self.find("site_canvas"), self.enabled())

    def up_to(self, recorded, *names):
        for name in names:
            button, file = {"site": ("site_open", "site.json"), "scan": ("scan_read", ["scan.csv"]),
                            "map": ("map_open", "map.bin"), "walk": ("walk_read", "walk.csv"),
                            "refresh": ("refresh_read", "refresh.csv")}[name]
            status = self.click(button, [recorded[f] for f in file] if isinstance(file, list) else recorded[file])
            assert not status.startswith("error"), status


@pytest.fixture
def tab(app, monkeypatch):
    tab = Tab(app, monkeypatch)
    yield tab
    tab.window.close()
    tab.window.deleteLater()
    app.processEvents()


def test_the_buttons_work_when_what_they_need_is_there(tab, recorded, tmp_path):
    always = {"site_new", "site_open"}
    assert tab.enabled() == always and tab.status == "Ready."
    assert "New site" in tab.find("scan_read").toolTip()
    tab.up_to(recorded, "site")
    with_site = always | {"plan_save", "scan_read", "map_open", "refresh_route_save", "route_save", "pictures_save",
                          "virtual_scan"}
    assert tab.enabled() == with_site
    assert "a scan: press \"Read scan...\"" in tab.find("map_save").toolTip()
    tab.up_to(recorded, "scan")
    with_scan = with_site | {"scan_csv_save", "map_save", "refresh_read"}
    assert tab.enabled() == with_scan
    tab.up_to(recorded, "refresh")
    assert tab.enabled() == with_scan | {"refresh_forget"}
    tab.click("refresh_forget")
    tab.up_to(recorded, "map")
    assert tab.enabled() == with_scan | {"walk_read"}
    tab.up_to(recorded, "walk")
    assert tab.enabled() == with_scan | {"walk_read", "walk_csv_save"} and tab.views == VIEWS
    tab.click("refresh_route_save", tmp_path / "lines.csv")
    assert tab.find("virtual_refresh").isEnabled() and not tab.find("virtual_walk").isEnabled()
    tab.find("route_points").setText(POINTS)
    tab.click("route_save", tmp_path / "route.csv")
    assert tab.enabled() == set(BUTTONS) - {"refresh_forget"}
    assert tab.find("site_view").currentText() == "Site"


def test_another_site_clears_and_another_map_removes_the_walk(tab, recorded, tmp_path):
    tab.up_to(recorded, "site", "scan", "map", "walk")
    tab.click("map_save", tmp_path / "new.bin")
    assert tab.views == VIEWS[:5] and tab.find("site_view").currentText() == "Map: RSSI"
    assert not tab.find("walk_csv_save").isEnabled()
    tab.up_to(recorded, "walk", "scan", "refresh")
    assert tab.views == VIEWS  # a new scan or refresh walk keeps the map and the walk
    tab.up_to(recorded, "map")
    assert tab.views == VIEWS[:5]
    tab.click("site_open", recorded["other.json"])
    assert tab.views == ["Site"] and "Other" in tab.find("site_report").toPlainText()
    assert "scan" in tab.find("map_save").toolTip() and not tab.find("map_save").isEnabled()


def test_the_panel_makes_room_for_the_tab_and_comes_back(tab):
    tabs, panel = tab.window._tabs, tab.window._panel
    tabs.setCurrentIndex(0)
    width = panel.width()
    tabs.setCurrentIndex(6)
    assert not panel.isVisible()
    tabs.setCurrentIndex(5)
    tab.app.processEvents()
    assert panel.isVisible() and panel.width() == width


def test_the_virtual_world_is_named_as_the_panel_has_it(tab):
    world = lambda: tab.find("site_world").text()  # noqa: E731
    assert "preset Open area, line of sight (two-ray), seed 1" in world()
    tab.window._tabs.setCurrentIndex(0)
    tab.find("sigma_db").setValue(9.0)
    tab.find("seed").setValue(12)
    tab.window._tabs.setCurrentIndex(6)
    assert "own settings instead of a preset, seed 12" in world()


def test_cancelled_file_dialogs_change_nothing(tab, recorded):
    tab.up_to(recorded, "site", "scan", "map", "walk", "refresh")
    tab.find("route_points").setText(POINTS)
    before, status = tab.shown(), tab.status
    for name in set(BUTTONS) - {"site_new", "refresh_forget", "virtual_refresh", "virtual_walk"}:
        tab.press(name, [] if name == "scan_read" else "")
        assert tab.asked and not tab.window.is_busy()
        assert (tab.shown(), tab.status) == (before, status), name
        tab.asked.clear()


def test_refused_steps_keep_everything(tab, recorded, tmp_path):
    tab.up_to(recorded, "site", "scan", "map", "walk")
    before = tab.shown()
    files = {name: open(path, "rb").read() for name, path in recorded.items()}
    tab.find("route_points").setText(POINTS)
    for name, file, reason in (("site_open", "scan.csv", "is not a site file"),
                               ("scan_read", ["walk.csv"], ""), ("map_open", "site.json", ""),
                               ("walk_read", "scan.csv", ""), ("refresh_read", "map.bin", ""),
                               ("site_open", "gone.json", ""), ("plan_save", "map.bin", "map"),
                               ("plan_save", "scan.csv", ""), ("map_save", "site.json", ""),
                               ("route_save", "walk.csv", ""), ("scan_csv_save", "map.bin", "map"),
                               ("walk_csv_save", "walk.csv", ""), ("virtual_scan", "scan.csv", "exists"),
                               ("pictures_save", "map.bin", "")):
        path = [recorded.get(f, str(tmp_path / f)) for f in ([file] if isinstance(file, str) else file)]
        status = tab.click(name, path if isinstance(file, list) else path[0])
        assert status.startswith("error: ") and reason in status, (name, file, status)
        assert tab.shown() == before, (name, file)
    assert {name: open(path, "rb").read() for name, path in recorded.items()} == files


@pytest.mark.parametrize("text, reason", [("", "no checkpoints yet"), ("5,5", ""), ("5,5 x", "a checkpoint"),
                                          ("5,5 500,5", ""),
                                          ("5,5 nan,5", "a checkpoint must be a finite number, got 'nan'")])
def test_a_wrong_route_is_refused_before_a_file_is_asked_for(tab, recorded, text, reason):
    tab.up_to(recorded, "site")
    tab.asked.clear()
    tab.find("route_points").setText(text)
    assert reason in tab.click("route_save") and tab.status.startswith("error: ") and not tab.asked


def test_checkpoints_may_be_typed_with_brackets_and_spaces(tab, recorded, tmp_path):
    tab.up_to(recorded, "site")
    tab.find("route_points").setText(" (5, 5) (35 ,5); (35,15)  (5,15) ")
    tab.click("route_save", tmp_path / "route.csv")
    assert (tmp_path / "route.csv").read_bytes() == open(recorded["route.csv"], "rb").read()


def test_commas_between_checkpoints_in_brackets_do_not_matter():
    assert site_tab._read_points("(1,2),(3, 4) , (5,6)") == [(1, 2), (3, 4), (5, 6)]


def test_a_wrong_setting_of_the_panel_is_named_for_the_virtual_receiver(tab, recorded):
    tab.up_to(recorded, "site")
    tab.asked.clear()
    tab.find("sigma_db").setValue(-1)  # a number, but not one that is allowed
    status = tab.click("virtual_scan")
    assert status.startswith("error: Standard deviation") and status.endswith("(in the panel of the other tabs)")
    tab.find("k_factor").setText("x")
    status = tab.click("virtual_scan")
    assert status.startswith("error: ") and "panel of the other tabs" in status and not tab.asked


def test_a_walk_without_errors_is_not_said_to_have_them(tab, recorded, tmp_path):
    tab.up_to(recorded, "site", "map", "walk")
    assert tab.status.endswith("The report has the errors.")
    lines = open(recorded["walk.csv"], encoding="ascii").read().splitlines()
    path = tmp_path / "walk.csv"
    path.write_text("".join(line + "\n" for line in lines if ",point," not in line), encoding="ascii")
    assert tab.click("walk_read", path).endswith("The report says why there is no error.")
    assert "no error, because" in tab.find("site_report").toPlainText()


def test_save_figures_in_the_menu_saves_the_pictures_of_the_tab_shown(tab, recorded, tmp_path):
    action, tabs = tab.find("save_figures"), tab.window._tabs
    assert not action.isEnabled()
    tab.up_to(recorded, "site")
    assert action.isEnabled()
    tab.files = [str(tmp_path)]
    action.trigger()
    assert tab.wait().startswith("Saved site.png") and os.listdir(tmp_path) == ["site.png"]
    tabs.setCurrentIndex(0)
    assert not action.isEnabled()  # no result of the simulator yet
    tabs.setCurrentIndex(6)
    assert action.isEnabled()


def waiting(monkeypatch, name, tab):
    """``field_steps.<name>`` that says a lot and waits until it is stopped; returns what it saw."""
    seen = {"calls": 0, "stopped": False}

    def step(*args):
        stop, progress = args[-2:]
        while not stop():
            seen["calls"] += 1
            progress(f"part {seen['calls']} of many")
        seen["stopped"] = True
        raise Cancelled("stopped")

    monkeypatch.setattr(steps, name, step)
    return seen


def test_cancel_ends_the_work_and_keeps_everything(tab, recorded, tmp_path, monkeypatch):
    tab.up_to(recorded, "site", "scan", "map", "walk")
    before = tab.shown()
    seen = waiting(monkeypatch, "make_map", tab)
    said = []
    say = tab.window.say
    monkeypatch.setattr(tab.window, "say", lambda text: (said.append(text), say(text)))
    tab.press("map_save", tmp_path / "new.bin")
    assert tab.enabled() == set() and not tab.find("run").isEnabled() and tab.find("cancel").isEnabled()
    assert "Wait until the running work has ended" in tab.find("site_open").toolTip()
    tab.wait(lambda: len(said) >= 2)
    assert all(text.startswith("Part ") for text in said)
    assert seen["calls"] > 100 * len(said)  # shown from time to time, however often the step says it
    tab.find("cancel").click()
    assert "Cancelling" in tab.status
    assert tab.wait() == "Making the map cancelled; nothing has changed."
    assert seen["stopped"] and tab.shown() == before and os.listdir(tmp_path) == []


def test_other_tabs_can_be_used_while_a_step_runs(tab, recorded, tmp_path, monkeypatch):
    tab.up_to(recorded, "site", "scan")
    waiting(monkeypatch, "make_map", tab)
    tab.press("map_save", tmp_path / "new.bin")
    for index in (0, 3, 5, 6):
        tab.window._tabs.setCurrentIndex(index)
        tab.app.processEvents()
    tab.find("site_view").setCurrentText("Scan: coverage")
    tab.window.run()  # refused: one thing at a time
    assert tab.window.is_busy()
    tab.find("cancel").click()
    tab.wait()
    assert tab.window.result() is None and tab.find("site_view").currentText() == "Scan: coverage"


def test_the_steps_wait_while_the_simulator_works(tab, recorded):
    tab.up_to(recorded, "site")
    tab.find("test_points").setValue(10)
    tab.window.run()
    assert tab.enabled() == set()
    tab.wait()
    assert tab.window.result() is not None and "scan_read" in tab.enabled()


def test_closing_the_window_ends_the_step(tab, recorded, tmp_path, monkeypatch):
    tab.up_to(recorded, "site", "scan")
    seen = waiting(monkeypatch, "make_map", tab)
    tab.press("map_save", tmp_path / "new.bin")
    tab.window.close()
    assert seen["stopped"] and not tab.window._worker.isRunning() and os.listdir(tmp_path) == []


def test_an_unexpected_error_is_shown_and_keeps_everything(tab, recorded, tmp_path, monkeypatch):
    tab.up_to(recorded, "site", "scan", "map")
    before = tab.shown()

    def fail(*_, **__):
        raise RuntimeError("something is broken")

    monkeypatch.setattr(steps, "work_out_routes", fail)
    assert "something is broken" in tab.click("walk_read", recorded["walk.csv"]) and tab.shown() == before
    monkeypatch.undo()
    monkeypatch.setattr(QFileDialog, "getOpenFileName", staticmethod(lambda *a, **k: (recorded["walk.csv"], "")))
    monkeypatch.setattr(site_figures, "figure_walk", fail)
    assert "something is broken" in tab.click("walk_read") and tab.shown() == before


def test_files_read_before_may_be_gone(tab, recorded, tmp_path):
    copies = {name: tmp_path / name for name in ("site.json", "scan.csv", "map.bin")}
    for name, path in copies.items():
        path.write_bytes(open(recorded[name], "rb").read())
    tab.click("site_open", copies["site.json"])
    tab.click("scan_read", [str(copies["scan.csv"])])
    for path in copies.values():
        path.unlink()
    assert tab.click("map_save", copies["map.bin"]).startswith("Saved a map")
    assert copies["map.bin"].read_bytes() == open(recorded["map.bin"], "rb").read()


def test_a_folder_that_cannot_be_written_is_refused(tab, recorded, tmp_path):
    tab.up_to(recorded, "site", "scan")
    before = tab.shown()
    for name in ("plan_save", "map_save", "scan_csv_save", "virtual_scan"):
        assert tab.click(name, tmp_path / "missing" / "file").startswith("error: ") and tab.shown() == before, name


def test_a_recording_that_appears_meanwhile_is_not_replaced(tab, recorded, tmp_path, monkeypatch):
    tab.up_to(recorded, "site")
    path, simulate = tmp_path / "scan.csv", site_tab.simulate_scan

    def slow(*args):
        rows = simulate(*args)
        path.write_text("precious")
        return rows

    monkeypatch.setattr(site_tab, "simulate_scan", slow)
    assert "exists" in tab.click("virtual_scan", path)
    assert path.read_text() == "precious" and os.listdir(tmp_path) == ["scan.csv"]


def test_the_highlight_is_for_the_routes_only(tab, recorded):
    tab.up_to(recorded, "site", "scan", "map")
    assert not tab.find("site_highlight").isEnabled()
    tab.up_to(recorded, "walk")
    assert tab.find("site_highlight").isEnabled()
    canvas = tab.find("site_canvas")
    tab.find("site_highlight").setCurrentText("Corrected")
    assert tab.find("site_canvas") is not canvas
    tab.find("site_view").setCurrentText("Walk: errors")
    assert not tab.find("site_highlight").isEnabled()


def in_dialog(tab, steps_there):
    """Open the dialog of a new site and do ``steps_there(dialog)`` in it."""
    failed = []

    def work():
        dialog = QApplication.activeModalWidget()
        try:
            steps_there(dialog)
        except BaseException as exc:
            failed.append(exc)
        finally:
            if dialog.isVisible():
                dialog.reject()

    QTimer.singleShot(0, work)
    tab.find("site_new").click()
    if failed:
        raise failed[0]
    return tab.wait()


def test_the_dialog_of_a_new_site(tab, tmp_path):
    def part(dialog, name):
        return dialog.findChild(QWidget, name)

    def wrong(dialog):
        assert "121 nodes" in part(dialog, "site_summary").text()
        part(dialog, "site_width_m").setValue(50)
        assert "66 nodes" in part(dialog, "site_summary").text()
        dialog.findChild(QPushButton, "site_create").click()
        assert dialog.isVisible() and "ame" in part(dialog, "site_error").text()
        part(dialog, "site_name").setText("Yard")
        assert part(dialog, "site_error").text() == ""
        part(dialog, "site_spacing_m").lineEdit().setText("1o")  # typed by mistake
        assert "not known yet" in part(dialog, "site_summary").text()
        part(dialog, "site_spacing_m").lineEdit().setText("10")
        assert "66 nodes" in part(dialog, "site_summary").text()
        part(dialog, "site_stations").setText("1,1")
        dialog.findChild(QPushButton, "site_create").click()
        assert dialog.isVisible() and part(dialog, "site_error").text().startswith("Stations")
        assert part(dialog, "site_summary").text().endswith("not known yet.")  # the reason does not stand twice

    in_dialog(tab, wrong)
    assert tab.views == [] and tab.status == "Ready."

    def right(dialog):  # with the values of the last time
        assert part(dialog, "site_name").text() == "Yard" and part(dialog, "site_width_m").text() == "50"
        part(dialog, "site_stations").setText("")
        dialog.findChild(QPushButton, "site_create").click()

    tab.files = [""]
    assert "not saved" in in_dialog(tab, right) and tab.views == []
    tab.files = [str(tmp_path / "site.json")]
    assert in_dialog(tab, right).startswith("Saved the site") and tab.views == ["Site"]
    assert steps.open_site(str(tmp_path / "site.json")) == tab.window._site_tab._state.site
    tab.files = [str(tmp_path / "site.json")]

    def again(dialog):  # the former values are gone, and no site file is replaced
        assert part(dialog, "site_name").text() == "" and part(dialog, "site_width_m").text() == "100"
        part(dialog, "site_name").setText("Second")
        dialog.findChild(QPushButton, "site_create").click()

    assert "exists" in in_dialog(tab, again)
    assert steps.open_site(str(tmp_path / "site.json")).name == "Yard"


def test_a_step_is_either_stopped_or_writes():
    stopped = Stop()
    stopped.set()
    with pytest.raises(Cancelled):
        stopped.commit()
    writing = Stop()
    writing.commit()
    writing.set()
    assert stopped.is_set() and not writing.is_set()


def test_the_files_of_a_scan_are_taken_in_the_order_of_their_numbers():
    assert sorted(["b/scan-10.csv", "a/scan-9.csv", "c/Scan-2.csv", "2.csv", "x²1.csv"], key=_name_order) == [
        "2.csv", "c/Scan-2.csv", "a/scan-9.csv", "b/scan-10.csv", "x²1.csv"]
