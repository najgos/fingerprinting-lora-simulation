"""The tab "Real site" of the window: the way from the description of a site to the routes of a recorded walk, with the
virtual receiver for practice.

The steps are those of the terminal commands ``field ...`` (``lorasim.field_steps``), one button each, with the same
files, reports and refusals. :class:`SiteTab` keeps what the steps gave in a :class:`_State`, which is replaced only
when a step has ended well, after its picture and its report were made: a step that is refused, cancelled or fails
leaves the tab as it was.

Every step that reads, computes or writes runs in the worker thread of the window (``host.start_work``), one at a time
with the work of the other tabs. It touches no widget there. What it says about its progress, up to thousands of times a
second, is only kept, and a timer of the main thread shows the latest. A file is written beside its place and moved
there when it is complete (``lorasim.outputs.write_whole``); :meth:`Stop.commit` makes sure that a step either was
cancelled and wrote nothing or has written everything.

Every widget the user works with is found by its ``objectName``.
"""
import dataclasses
import os
import re
import threading
from typing import NamedTuple

from PySide6.QtCore import QSignalBlocker, Qt, QTimer
from PySide6.QtWidgets import (
    QApplication,
    QComboBox,
    QDialog,
    QFileDialog,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPlainTextEdit,
    QPushButton,
    QSplitter,
    QVBoxLayout,
    QWidget,
)

from lorasim import field_steps as steps
from lorasim import site_figures
from lorasim.device_map import DeviceMap, outdated_warnings
from lorasim.export import save_map_csv, save_walk_csv
from lorasim.options import parse_station
from lorasim.outputs import check_output, check_output_file, refuse_existing, write_output, write_whole
from lorasim.recordings import Scan
from lorasim.reports import (
    duration_text,
    format_device_map,
    format_opened_map,
    format_plan,
    format_refresh_walk,
    format_route,
    format_scan,
    format_virtual_scan,
    format_virtual_walk,
    format_walk,
    plan_report,
    route_report,
    scan_report,
    virtual_scan_report,
)
from lorasim.routes import Route, make_lines, make_route, save_route
from lorasim.simulation import _check_settings
from lorasim.site_dialog import SiteDialog
from lorasim.sites import Site, save_plan, save_site
from lorasim.sweeps import Cancelled
from lorasim.virtual_receiver import save_scan, save_walk, simulate_scan
from lorasim.walk_recordings import Walk
from lorasim.widgets import NumberBox, figure_note, fixed_font, replace_canvas

NO_SITE_TEXT = ("No site yet.\n\nPress \"New site...\" to describe yours: its size, where the stations stand and how "
                "they send. Or press \"Open site...\" to go on with one described before.\n\nThen go through the steps "
                "on the left from top to bottom. A button that does not work yet says in its tooltip what is missing.")
# The smallest picture that can still be read (it also sets the minimum size of the window).
CANVAS_MIN_SIZE = (400, 300)
STEPS_WIDTH = 428  # at first; the user can drag it wider for the report
REPORT_MIN_LINES = 8
SHOW_PROGRESS_MS = 200
DEFAULT_LINES_M = 10.0
HIGHLIGHTS = {"All paths": None, "Known route": "true", "Live": "now", "Corrected": "later"}
HIGHLIGHTED_VIEWS = ("Walk: routes", "Walk: over time")

# What a step may need -> how to get it.
NEEDS = {
    "site": "a site: press \"New site...\" or \"Open site...\"",
    "scan": "a scan: press \"Read scan...\"",
    "device_map": "a map: press \"Make map for the receiver...\" or \"Open map...\"",
    "refresh": "a refresh walk: press \"Read refresh walk...\"",
    "refresh_route": "a refresh route of this site: press \"Save refresh route...\"",
    "route": "a route of this site: press \"Save route...\"",
    "routes": "a walk: press \"Read walk...\"",
}
CSV, SITES, MAPS = (f"{kind};;All files (*)" for kind in ("CSV files (*.csv)", "Site files (*.json)",
                                                          "Map files (*.bin)"))


class _Button(NamedTuple):
    text: str
    needs: tuple  # keys of NEEDS
    tip: str


BUTTONS = {
    "site_new": _Button("New site...", (), (
        "Describes a new site: its size, the places of the four stations, the radio and the grid of nodes.\n"
        "Writes the site file (JSON), which every later step needs. An existing file is never replaced.")),
    "site_open": _Button("Open site...", (), (
        "Opens the file of a site described before. Everything read or made for another site leaves the tab; its "
        "files stay.")),
    "plan_save": _Button("Save plan for the receiver...", ("site",), (
        "Writes the plan (CSV) for the receiver: the nodes in the order in which you walk to them, and the radio "
        "settings.\nCopy it onto the receiver, then measure every node in the four directions.")),
    "scan_read": _Button("Read scan...", ("site",), (
        "Reads what the receiver recorded at the nodes (CSV) and tells what is missing or was left out.\n"
        "Choose all files of the scan at once if there are several. Of a node measured twice the later measurement "
        "counts; the files are taken in the order of their names.")),
    "scan_csv_save": _Button("Save RSSI map as CSV...", ("scan",), (
        "Writes the mean RSSI of every station and the frames received at every measured node (CSV), for other "
        "programs. The receiver does not need this file.")),
    "map_save": _Button("Make map for the receiver...", ("scan",), (
        "Computes the map from the scan, and from the refresh walk if one is read, and writes it (BIN).\n"
        "Copy it onto the receiver: with it the receiver shows the position during a walk. An older map file may be "
        "replaced.")),
    "map_open": _Button("Open map...", ("site",), (
        "Opens a map file made before (BIN), to read the walks recorded with it. It then takes the place of the map "
        "used so far.")),
    "refresh_route_save": _Button("Save refresh route...", ("site",), (
        "Writes the route of a refresh walk (CSV) for the receiver: parallel lines over the whole area, at most so far "
        "apart.\nThe refresh walk is optional. Walked shortly before the actual walk, it shows what has changed since "
        "the scan and makes the positions clearly more accurate.")),
    "refresh_read": _Button("Read refresh walk...", ("scan",), (
        "Reads the recording of a refresh walk (CSV). Then make the map again: every map is corrected with this walk "
        "until you forget it.")),
    "refresh_forget": _Button("Forget refresh walk", ("refresh",), (
        "The next map is made from the scan alone again. Maps made before and all files stay as they are.")),
    "route_save": _Button("Save route...", ("site",), (
        "Writes the route of the actual walk (CSV) for the receiver: the checkpoints above, numbered in this order.\n"
        "You walk straight from one to the next and press the button at each, so that the program knows where you "
        "were.")),
    "walk_read": _Button("Read walk...", ("device_map",), (
        "Reads the recording of a walk (CSV) and works out the corrected route with the map made or opened last.\n"
        "The report and the pictures compare it, and the live route the receiver showed, with the known route.")),
    "walk_csv_save": _Button("Save routes as CSV...", ("routes",), (
        "Writes the known, the live and the corrected route of the walk (CSV), one line per update, for other "
        "programs.")),
    "pictures_save": _Button("Save pictures...", ("site",), (
        "Writes all pictures that \"Show\" offers now into a folder, as PNG files. Pictures of these names in the "
        "folder are replaced.")),
    "virtual_scan": _Button("Record virtual scan...", ("site",), (
        "The virtual receiver measures every node of the plan. Writes the recording (CSV); read it with "
        "\"Read scan...\". An existing file is never replaced.")),
    "virtual_refresh": _Button("Record virtual refresh walk...", ("refresh_route",), (
        "The virtual receiver is carried along the refresh route saved last. Writes the recording (CSV); read it with "
        "\"Read refresh walk...\". An existing file is never replaced.")),
    "virtual_walk": _Button("Record virtual walk...", ("route", "device_map"), (
        "The virtual receiver is carried along the route saved last and shows its position with the map made or "
        "opened last. Writes the recording (CSV); read it with \"Read walk...\". An existing file is never "
        "replaced.")),
}


@dataclasses.dataclass(frozen=True)
class _State:
    """What the steps gave so far; None for what is not there."""

    site: Site | None = None
    site_path: str | None = None
    scan: Scan | None = None
    refresh: Walk | None = None
    device_map: DeviceMap | None = None
    map_path: str | None = None
    map_scan: Scan | None = None  # the scan the map was made from in this tab
    routes: steps.WalkRoutes | None = None  # of the walk read with this map
    refresh_route: Route | None = None
    route: Route | None = None

    def pictures(self):
        """What there is to see, in the order of the steps: triples of the names in the list "Show", the files and
        functions for them, and what these functions show."""
        site = self.site
        return [(names, files, shown) for there, names, files, shown in (
            (site, ("Site",), steps.SITE_FIGURES, (site, self.refresh_route, self.route)),
            (self.scan, ("Scan: RSSI", "Scan: coverage"), steps.SCAN_FIGURES, (site, self.scan)),
            (self.device_map, ("Map: RSSI", "Map: uncertainty"), steps.MAP_FIGURES,
             (site, self.map_scan, self.device_map)),
            (self.routes, ("Walk: routes", "Walk: over time", "Walk: errors"), steps.WALK_FIGURES,
             (site, self.device_map, self.routes and self.routes.result))) if there is not None]

    def views(self):
        """``{name in the list "Show": (name of the function, what it shows)}``."""
        return {name: (function, shown) for names, files, shown in self.pictures()
                for name, (_, function) in zip(names, files, strict=True)}

    def files_read(self):
        """The paths of the files all this comes from, without the map, which a new map may replace."""
        return [self.site_path, *(self.scan.paths if self.scan else ()),
                *(walk.path for walk in (self.refresh, self.routes and self.routes.result.walk) if walk)]

    def files_and_map(self):
        """The same with the map."""
        return [*self.files_read(), *([self.map_path] if self.map_path else [])]


class Stop:
    """What tells a step in the worker thread to stop, as a ``threading.Event`` does, until it writes its file."""

    def __init__(self):
        self._lock = threading.Lock()
        self._is_set = self._committed = False

    def set(self):
        """Ask the step to stop. Without effect once it writes its file: that ends in a moment."""
        with self._lock:
            self._is_set = not self._committed

    def is_set(self):
        return self._is_set

    def commit(self):
        """The step is about to write: :class:`~lorasim.sweeps.Cancelled` if it was asked to stop, and never again
        afterwards."""
        with self._lock:
            if self._is_set:
                raise Cancelled("stopped before anything was written")
            self._committed = True


class SiteTab(QWidget):
    """The tab. ``host`` is the window: it gives ``start_work``, ``is_busy``, ``say``, ``say_error``,
    ``world_settings`` and ``world_text``."""

    def __init__(self, host):
        super().__init__()
        self._host = host
        self._state = _State()
        self._dialog = None  # made when it is needed first; keeps the values of a site that was not saved
        self._folder = ""  # where the file dialogs open: at first Qt's choice
        self._stop, self._said = None, []  # of the step that runs; its latest progress
        self._came_from = None  # the button whose step runs, and what has had the focus since
        self._buttons = {}
        self._timer = QTimer(self)
        self._timer.setInterval(SHOW_PROGRESS_MS)
        self._timer.timeout.connect(self._show_progress)

        parts = QSplitter(Qt.Orientation.Horizontal)
        parts.addWidget(self._build_steps())
        parts.addWidget(self._build_picture())
        parts.setStretchFactor(0, 0)
        parts.setStretchFactor(1, 1)
        parts.setChildrenCollapsible(False)
        parts.setSizes([STEPS_WIDTH, 2 * STEPS_WIDTH])
        layout = QVBoxLayout(self)
        layout.setContentsMargins(6, 6, 6, 4)
        layout.addWidget(parts)
        self._show_views({}, None)

    # --- layout -------------------------------------------------------------------------------------------

    def _build_steps(self):
        """The buttons in the order of the steps, and the report of the last one below them."""
        self._lines = NumberBox()
        self._lines.setObjectName("refresh_lines")
        self._lines.setValue(DEFAULT_LINES_M)
        self._lines.setToolTip("The largest distance between two lines of the refresh walk. Lines closer together "
                               "correct the map better and take longer to walk.")
        self._points = QLineEdit()
        self._points.setObjectName("route_points")
        self._points.setPlaceholderText("x,y in m, for example: 5,5 55,5 55,35")
        self._points.setToolTip("The checkpoints of the walk in walking order, each as x,y in m, with spaces between "
                                "them.\nChoose places you can find again at the site, at least 1 m apart. The picture "
                                "\"Site\" shows the route once it is saved.")

        grid = QGridLayout()
        grid.setContentsMargins(0, 0, 0, 0)
        grid.setHorizontalSpacing(8)
        grid.setVerticalSpacing(4)
        grid.setColumnStretch(1, 1)
        row = 0
        for heading, rows in (
                ("1. Site", (("site_new", "site_open"), ("plan_save",))),
                ("2. Scan", (("scan_read", "scan_csv_save"),)),
                ("3. Map", (("map_save", "map_open"),)),
                ("4. Refresh walk (optional)", ((self._labelled("Lines at most", self._lines, "m apart"),),
                                                ("refresh_route_save",), ("refresh_read", "refresh_forget"))),
                ("5. Walk", ((self._labelled("Checkpoints", self._points),), ("route_save",),
                             ("walk_read", "walk_csv_save"))),
                ("Practice without hardware", (("virtual_scan",), ("virtual_refresh",), ("virtual_walk",)))):
            if row:
                line = QFrame()
                line.setFrameShape(QFrame.Shape.HLine)
                line.setFrameShadow(QFrame.Shadow.Sunken)
                grid.addWidget(line, row, 0, 1, 2)
                row += 1
            title = QLabel(f"<b>{heading}</b>")
            title.setWordWrap(True)
            title.setFixedWidth(78)
            title.setContentsMargins(0, 4, 0, 0)
            grid.addWidget(title, row, 0, len(rows), 1, Qt.AlignmentFlag.AlignTop)
            for parts in rows:
                box = QHBoxLayout()
                box.setSpacing(6)
                for part in parts:
                    box.addWidget(self._make_button(part) if isinstance(part, str) else part, 1)
                grid.addLayout(box, row, 1)
                row += 1

        grid.addWidget(self._build_world(), row, 0, 1, 2)

        self._report = QPlainTextEdit()
        self._report.setObjectName("site_report")
        self._report.setReadOnly(True)
        self._report.setFont(fixed_font())
        self._report.setPlaceholderText("The report of the last step appears here.")
        self._report.setMinimumHeight(self._report.fontMetrics().lineSpacing() * REPORT_MIN_LINES
                                      + 2 * self._report.frameWidth() + 8)
        side = QWidget()
        layout = QVBoxLayout(side)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addLayout(grid)
        layout.addWidget(self._report, 1)
        return side

    def _make_button(self, name):
        button = QPushButton(BUTTONS[name].text)
        button.setObjectName(name)
        button.clicked.connect(getattr(self, f"_{name}"))
        self._buttons[name] = button
        return button

    @staticmethod
    def _labelled(before, field, after=None):
        """The input ``field`` with its label before it and its unit after it."""
        box = QWidget()
        layout = QHBoxLayout(box)
        layout.setContentsMargins(0, 0, 0, 0)
        label = QLabel(before)
        label.setBuddy(field)
        label.setToolTip(field.toolTip())
        layout.addWidget(label)
        layout.addWidget(field, 1)
        if after is not None:
            layout.addWidget(QLabel(after))
        return box

    def _build_world(self):
        self._world = QLabel()
        self._world.setObjectName("site_world")
        self._world.setWordWrap(True)
        self._world.setMinimumHeight(3 * self._world.fontMetrics().lineSpacing())
        self._world.setAlignment(Qt.AlignmentFlag.AlignTop)
        self._world.setToolTip(
            "The virtual receiver takes the signals from a simulated world. The preset, the seed, the path loss, the "
            "shadowing and the real-world effects of the panel make it; the area, the stations and the radio always "
            "come from the site.\nKeep the same settings from the virtual scan to the walk: then all of them take "
            "place in one world.")
        return self._world

    def _build_picture(self):
        """The picture, below the choice of it and the button that saves all of them."""
        self._view = QComboBox()
        self._view.setObjectName("site_view")
        self._view.setToolTip("The picture to see. Every step adds its own to this list.")
        self._view.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToContents)
        self._view.setMinimumContentsLength(16)
        self._view.currentIndexChanged.connect(self._choice_changed)
        self._highlight = QComboBox()
        self._highlight.setObjectName("site_highlight")
        self._highlight.addItems(list(HIGHLIGHTS))
        self._highlight.setToolTip(
            "The route to follow in the pictures \"Walk: routes\" and \"Walk: over time\"; the others stay visible but "
            "pale.\nKnown route: straight from checkpoint to checkpoint, at even pace between two button presses.\n"
            "Live: what the receiver showed during the walk.\n"
            "Corrected: worked out now from the measurements of the whole walk.")
        self._highlight.currentIndexChanged.connect(self._choice_changed)
        choices = QHBoxLayout()
        for text, field in (("Show", self._view), ("Highlight", self._highlight)):
            label = QLabel(text)
            label.setBuddy(field)
            label.setToolTip(field.toolTip())
            choices.addWidget(label)
            choices.addWidget(field)
            choices.addSpacing(12)
        choices.addStretch(1)
        choices.addWidget(self._make_button("pictures_save"))
        self._canvas = figure_note(NO_SITE_TEXT)  # until there is a picture
        self._canvas.setMargin(40)
        self._place = QWidget()
        self._place.setMinimumSize(*CANVAS_MIN_SIZE)
        layout = QVBoxLayout(self._place)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addWidget(self._canvas, 1)
        side = QWidget()
        layout = QVBoxLayout(side)
        layout.setContentsMargins(6, 0, 0, 0)
        layout.addLayout(choices)
        layout.addWidget(self._place, 1)
        return side

    @property
    def pictures_button(self):
        """The button "Save pictures...", for the menu of the window."""
        return self._buttons["pictures_save"]

    # --- what the tab shows -------------------------------------------------------------------------------

    def update_buttons(self):
        """A button works when what its step needs is there and no work runs; if not, its tooltip says why."""
        busy = self._host.is_busy()
        if not busy:
            self._timer.stop()
        for name, (_, needs, tip) in BUTTONS.items():
            missing = [NEEDS[need] for need in needs if getattr(self._state, need) is None]
            button = self._buttons[name]
            button.setEnabled(not busy and not missing)
            if missing:
                tip = f"Needs first {', and '.join(missing)}.\n\n{tip}"
            elif busy:
                tip = f"Wait until the running work has ended, or press Cancel.\n\n{tip}"
            button.setToolTip(tip)
        if not busy and self._came_from is not None:
            # A disabled button loses the focus; it gets it back unless the user has gone elsewhere.
            button, focus = self._came_from
            self._came_from = None
            if button.isEnabled() and QApplication.focusWidget() is focus:
                button.setFocus()

    def update_world(self):
        """Name the world of the virtual receiver as the panel gives it now."""
        self._world.setText(f"Simulated world: {self._host.world_text()}. To choose another one, use the panel of the "
                            "other tabs.")

    def _show_views(self, views, chosen):
        """Fill the list of the pictures and choose one, without drawing it."""
        with QSignalBlocker(self._view):
            self._view.clear()
            self._view.addItems(list(views))
            self._view.setCurrentText(chosen or "")
        self._view.setEnabled(bool(views))
        self._update_highlight()

    def _update_highlight(self):
        self._highlight.setEnabled(self._view.currentText() in HIGHLIGHTED_VIEWS)

    def _figure(self, state, view):
        """The picture ``view`` of what ``state`` holds, for the canvas as large as it is now."""
        function, shown = state.views()[view]
        more = {}
        if view in HIGHLIGHTED_VIEWS:
            more["highlight"] = HIGHLIGHTS[self._highlight.currentText()]
        size = self._place.size()
        return getattr(site_figures, function)(
            *shown, **more, size_px=(max(size.width(), CANVAS_MIN_SIZE[0]), max(size.height(), CANVAS_MIN_SIZE[1])))

    def _show_figure(self, figure):
        self._canvas = replace_canvas(self._place.layout(), self._canvas, "site_canvas", figure)

    def _choice_changed(self, *_):
        """Draw the picture chosen, or the same one with another highlight; nothing is calculated again."""
        self._update_highlight()
        view = self._view.currentText()
        if view not in self._state.views():
            return
        try:
            self._show_figure(self._figure(self._state, view))
        except Exception as exc:  # shown in the status line, never raised out of the event loop
            self._host.say_error(exc)

    def _done(self, status, state=None, view=None, report=None):
        """A step has ended well: take over the new ``state``, choose the picture ``view`` and show the ``report``; None
        for what stays as it is."""
        if state is not None:
            views = state.views()
            chosen = view or self._view.currentText()
            figure = None if view is None else self._figure(state, view)  # the last thing that can fail
            self._state = state
            self._show_views(views, chosen)
            if figure is not None:
                self._show_figure(figure)
        if report is not None:
            self._report.setPlainText(report)
        self._host.say(status)
        self.update_buttons()

    # --- running a step -----------------------------------------------------------------------------------

    def _run(self, what, job, show):
        """Run ``job(stop, progress)`` in the worker thread, then ``show(value)`` here with what it returned. ``what``
        it does stands in the status line: "Reading the scan"."""
        stop, said = Stop(), []

        def progress(text):  # called in the worker thread: only keeps the text
            said[:] = [text]

        self._stop, self._said = stop, said
        button = QApplication.focusWidget()
        self._host.start_work(lambda: job(stop, progress), show, f"{what} ...", stop, what)
        self._came_from = (button, QApplication.focusWidget()) if button in self._buttons.values() else None
        self._timer.start()

    def _show_progress(self):
        if self._host.is_busy() and not self._stop.is_set() and self._said:
            text = self._said[0]
            self._host.say(text[:1].upper() + text[1:])

    # --- asking for files ---------------------------------------------------------------------------------

    def _ask_open(self, title, kinds):
        path, _ = QFileDialog.getOpenFileName(self, title, self._folder, kinds)
        return self._remember(path)

    def _ask_save(self, title, name, kinds, replaces=True):
        """``replaces``: whether an existing file may be replaced, which the system then asks about."""
        options = {} if replaces else {"options": QFileDialog.Option.DontConfirmOverwrite}
        path, _ = QFileDialog.getSaveFileName(self, title, os.path.join(self._folder, name), kinds, **options)
        return self._remember(path)

    def _remember(self, path):
        if path:
            self._folder = os.path.dirname(path)
        return path

    # --- the site -----------------------------------------------------------------------------------------

    def _site_new(self):
        if self._dialog is None:
            self._dialog = SiteDialog(self)
        if self._dialog.exec() != QDialog.DialogCode.Accepted:
            return
        site = self._dialog.site
        path = self._ask_save("Save the new site", "site.json", SITES, replaces=False)
        if not path:
            self._host.say("The new site was not saved; \"New site...\" shows its values again.")
            return

        def write(stop, _):
            refuse_existing(path, "site file")
            check_output_file(path, "site file")
            _write_new(path, "site file", lambda new: save_site(site, new), stop)

        def show(_):
            self._show_site(site, path, f"Saved the site to {_name(path)}.")
            self._dialog.reset()

        self._run("Saving the site", write, show)

    def _site_open(self):
        path = self._ask_open("Open a site", SITES)
        if path:
            self._run("Opening the site", lambda *_: steps.open_site(path),
                      lambda site: self._show_site(site, path, f"Opened the site {site.name}."))

    def _show_site(self, site, path, status):
        self._done(f"{status} Next: save the plan and measure the nodes.", _State(site=site, site_path=path), "Site",
                   format_plan(site, plan_report(site)))

    def _plan_save(self):
        state, site = self._state, self._state.site
        path = self._ask_save("Save the plan for the receiver", "plan.csv", CSV)
        if not path:
            return

        def write(stop, _):
            check_output(path, "plan", state.files_read(), replaces="plan")
            _write(path, "plan", lambda new: save_plan(site, new), stop)

        self._run("Saving the plan", write, lambda _: self._done(
            f"Saved the plan to {_name(path)}. Next: copy it onto the receiver, measure the nodes and read the scan.",
            report=format_plan(site, plan_report(site))))

    # --- the scan -----------------------------------------------------------------------------------------

    def _scan_read(self):
        paths, _ = QFileDialog.getOpenFileNames(self, "Read the recordings of a scan", self._folder, CSV)
        if not paths:
            return
        self._remember(paths[0])
        site, paths = self._state.site, sorted(paths, key=_name_order)

        def show(scan):
            self._done(f"Read the scan: {len(scan.map_nodes)} of {scan.nodes_planned} nodes measured"
                       f"{_warnings_text(scan.warnings)}. Next: make the map for the receiver.",
                       dataclasses.replace(self._state, scan=scan), "Scan: RSSI",
                       format_scan(site, scan_report(site, scan)))

        self._run("Reading the scan", lambda stop, progress: steps.open_scan(site, paths, stop.is_set, progress), show)

    def _scan_csv_save(self):
        self._save_csv("RSSI map", "rssi-map.csv", lambda new: save_map_csv(self._state.scan, new))

    def _save_csv(self, what, name, save):
        path = self._ask_save(f"Save the {what} as CSV", name, CSV)
        if not path:
            return
        read = self._state.files_and_map()

        def write(stop, _):
            check_output(path, "CSV file", read)
            _write(path, "CSV file", save, stop)

        self._run(f"Saving the {what}", write, lambda _: self._done(f"Saved the {what} to {_name(path)}."))

    # --- the map ------------------------------------------------------------------------------------------

    def _map_save(self):
        state = self._state
        path = self._ask_save("Save the map for the receiver", "map.bin", MAPS)
        if not path:
            return

        def make(stop, progress):
            steps.check_map_file(path, state.files_read())
            made = steps.make_map(state.site, state.scan, state.refresh, stop.is_set, progress)
            stop.commit()
            steps.save_map(made, path)
            return made

        def show(made):
            how = "a map without a refresh walk" if state.refresh is None else "a map corrected by the refresh walk"
            self._show_map(made.device_map, path, state.scan, f"Saved {how} to {_name(path)}"
                           f"{_warnings_text(made.report['warnings'])}. Next: copy it onto the receiver and walk.",
                           format_device_map(state.site, made.report))

        self._run("Making the map", make, show)

    def _map_open(self):
        site = self._state.site
        path = self._ask_open("Open a map", MAPS)
        if not path:
            return

        def show(device_map):
            warnings = outdated_warnings(site, device_map)
            self._show_map(device_map, path, None, f"Opened the map {device_map.id}{_warnings_text(warnings)}. Next: "
                           "read a walk recorded with it.",
                           format_opened_map(site, os.path.basename(path), device_map, warnings))

        self._run("Opening the map", lambda *_: steps.open_map(site, path), show)

    def _show_map(self, device_map, path, scan, status, report):
        """Another map also removes what was worked out with the former one."""
        self._done(status, dataclasses.replace(self._state, device_map=device_map, map_path=path, map_scan=scan,
                                               routes=None), "Map: RSSI", report)

    # --- the routes to walk ------------------------------------------------------------------------------

    def _refresh_route_save(self):
        try:
            gap_m = self._lines.shown_value()
        except ValueError as exc:
            self._host.say_error(ValueError(f"the distance of the lines: {exc}"))
            return
        self._save_route("refresh route", "refresh-route.csv", "refresh_route",
                         lambda: make_lines(self._state.site, gap_m), "walk it with the receiver and read the refresh "
                         "walk")

    def _route_save(self):
        self._save_route("route", "route.csv", "route",
                         lambda: make_route(self._state.site, _read_points(self._points.text())),
                         "walk it with the receiver and read the walk")

    def _save_route(self, what, name, field, make, following):
        site, inputs = self._state.site, self._state.files_read()
        try:
            route = make()  # before the file is asked for: what is wrong is corrected in the tab
        except ValueError as exc:
            self._host.say_error(exc)
            return
        path = self._ask_save(f"Save the {what} for the receiver", name, CSV)
        if not path:
            return

        def write(stop, _):
            steps.check_route_file(path, inputs)
            _write(path, "route", lambda new: save_route(site, route, new), stop)

        def show(_):
            report = route_report(site, route)
            self._done(f"Saved the {what} to {_name(path)}: {len(route.points)} checkpoints, "
                       f"{duration_text(route.walking_time_s)}{_warnings_text(report['warnings'])}. Next: {following}.",
                       dataclasses.replace(self._state, **{field: route}), "Site", format_route(site, report))

        self._run(f"Saving the {what}", write, show)

    # --- the recordings of walks -------------------------------------------------------------------------

    def _refresh_read(self):
        site, scan = self._state.site, self._state.scan
        path = self._ask_open("Read the recording of a refresh walk", CSV)
        if not path:
            return

        def read(stop, progress):
            walk = steps.open_refresh_walk(site, scan, path, stop.is_set, progress)
            return walk, len(steps.refresh_updates(scan, walk).rssi)

        def show(value):
            walk, updates = value
            self._done(f"Read the refresh walk: {updates} updates can correct the map{_warnings_text(walk.warnings)}. "
                       "Next: make the map again.", dataclasses.replace(self._state, refresh=walk),
                       report=format_refresh_walk(site, walk, updates))

        self._run("Reading the refresh walk", read, show)

    def _refresh_forget(self):
        self._done("Forgot the refresh walk: the next map is made from the scan alone.",
                   dataclasses.replace(self._state, refresh=None))

    def _walk_read(self):
        state = self._state
        path = self._ask_open("Read the recording of a walk", CSV)
        if not path:
            return

        def show(routes):
            result, report = routes
            compared = any(result.errors(route)[0] for route in ("live", "corrected"))
            self._done(f"Read the walk of {duration_text(report['duration_s'])}{_warnings_text(report['warnings'])}. "
                       f"The report {'has the errors' if compared else 'says why there is no error'}.",
                       dataclasses.replace(self._state, routes=routes), "Walk: routes",
                       format_walk(state.site, report, result))

        self._run("Reading the walk", lambda stop, progress: steps.work_out_routes(
            state.site, state.device_map, state.map_path, path, stop.is_set, progress), show)

    def _walk_csv_save(self):
        self._save_csv("routes", "routes.csv", lambda new: save_walk_csv(self._state.routes.result, new))

    # --- pictures ----------------------------------------------------------------------------------------

    def _pictures_save(self):
        state = self._state
        folder = QFileDialog.getExistingDirectory(self, "Save the pictures into a folder", self._folder)
        if not folder:
            return
        self._folder = folder
        groups = [(files, shown) for _, files, shown in state.pictures()]
        names = [name for files, _ in groups for name, _ in files]

        def draw(stop, progress):
            steps.check_figures(folder, [file for files, _ in groups for file in files], state.files_and_map())
            steps.save_figures(folder, groups, stop.is_set, progress, stop.commit)

        self._run("Saving the pictures", draw, lambda _: self._done(
            f"Saved {', '.join(names)} in the folder {_name(folder)}."))

    # --- the virtual receiver ----------------------------------------------------------------------------

    def _record(self, what, name, record, save, show):
        """Ask for a new file and let the virtual receiver record: ``record(settings, stop, progress)`` in the world of
        the panel, ``save(value, path)`` and ``show(value, path)``."""
        self.update_world()
        try:
            world = self._host.world_settings()
            _check_settings(world)
        except ValueError as exc:
            self._host.say_error(ValueError(f"{exc} (in the panel of the other tabs)"))
            return
        path = self._ask_save(f"Record a {what}", name, CSV, replaces=False)
        if not path:
            return
        kind = "scan" if "scan" in what else "walk"

        def job(stop, progress):
            refuse_existing(path, kind)
            check_output_file(path, kind)
            value = record(world, stop.is_set, progress)
            _write_new(path, kind, lambda new: save(value, new), stop)
            return value

        self._run(f"Recording the {what}", job, lambda value: show(value, path))

    def _virtual_scan(self):
        site = self._state.site
        self._record("virtual scan", "virtual-scan.csv",
                     lambda world, stop, progress: simulate_scan(site, world, stop, progress),
                     lambda rows, path: save_scan(site, rows, path),
                     lambda rows, path: self._done(
                         f"Recorded the virtual scan to {_name(path)}. Next: read it with \"Read scan...\".",
                         report=format_virtual_scan(site, virtual_scan_report(site, rows))))

    def _virtual_refresh(self):
        # Nothing has changed at the site since the refresh walk yet.
        self._record_walk("virtual refresh walk", self._state.refresh_route, 1, {"drift_sigma_db": 0.0}, None,
                          "Read refresh walk...")

    def _virtual_walk(self):
        self._record_walk("virtual walk", self._state.route, 2, {}, self._state.device_map, "Read walk...")

    def _record_walk(self, what, route, number, changes, device_map, button):
        site, map_path = self._state.site, self._state.map_path
        self._record(what, f"{what.replace(' ', '-')}.csv",
                     lambda world, stop, progress: steps.record_virtual_walk(
                         site, route, dataclasses.replace(world, **changes), number, device_map, map_path, stop,
                         progress),
                     lambda recorded, path: save_walk(site, recorded.walk, path),
                     lambda recorded, path: self._done(
                         f"Recorded the {what} to {_name(path)}{_warnings_text(recorded.report['warnings'])}. Next: "
                         f"read it with \"{button}\".", report=format_virtual_walk(site, recorded.report)))


def _write(path, what, write, stop):
    """``write(new path)``; the file takes the place of ``path`` when it is complete and the step was not cancelled."""
    write_output(path, what, lambda: write_whole(path, write, stop.commit))


def _write_new(path, what, write, stop):
    """The same for a file that never replaces one, also none that came while the step ran."""
    def ready():
        refuse_existing(path, what)
        stop.commit()

    write_output(path, what, lambda: write_whole(path, write, ready))


def _name_order(path):
    """Sorts files by their names, and numbers in them by their size: scan-2 comes before scan-10."""
    return [(0, int(part), "") if part.isdecimal() else (1, 0, part)
            for part in re.split(r"(\d+)", os.path.basename(path).lower()) if part]


def _name(path):
    return f"'{os.path.basename(path) or path}'"


def _warnings_text(warnings):
    n = len(warnings)
    return f"; {n} warning{'s' if n != 1 else ''} in the report" if n else ""


def _read_points(text):
    """The checkpoints typed as ``"5,5 55,5"``, pairs of m; brackets, spaces beside the commas and commas between two
    pairs in brackets do not matter."""
    text = re.sub(r"\)\s*,\s*\(", " ", text)
    text = re.sub(r"\s*,\s*", ",", re.sub(r"[();]", " ", text).strip())
    if not text:
        raise ValueError("no checkpoints yet: type them as x,y in m with spaces between them, for example 5,5 55,5")
    return [parse_station(part, "a checkpoint") for part in text.split()]
