"""Desktop window of the simulator (PySide6): a parameter panel, a Run button and the result tabs.

The window only calls the model. ``MainWindow`` creates no ``QApplication``; the caller does. Every input
of the panel is found by its ``objectName``, which is the name of its ``Settings`` field, and its tooltip
contains the source of its default from ``DEFAULT_SOURCES``.

Run starts ``simulate`` in a worker thread (``QThread``), so the event loop keeps running; when it ends, the main
thread builds the figures of the result and shows them in the tabs. Every error goes to the status line as one
line starting with ``error:``; no method raises and no modal dialog opens. The Sweeps tab's Run sweep starts
``sweep``, the Compare tab's Run comparison ``compare`` and the Tracking tab's Run tracking ``track`` the same way;
while any of them works, all four buttons are disabled. Cancel (in the status bar) stops a sweep or a comparison before
its next simulation, discards the one running (also the last) and keeps the previous result; it stops the tracking
within a few seconds. Closing the window does the same.

The File menu saves the figures as PNG files and exports the map, sweep, comparison and tracking CSV files; its entries
open a file dialog and then call ``save_figures`` / ``export_csv`` / ``export_sweep_csv`` / ``export_compare_csv`` /
``export_track_csv``, which never open one.
"""
import math
import os
import re
import sys
import threading

import numpy as np
from matplotlib.backends.backend_qtagg import FigureCanvasQTAgg
from PySide6.QtCore import QBuffer, QIODevice, QLocale, QSignalBlocker, Qt, QThread, QTimer
from PySide6.QtGui import QAction, QFontDatabase, QFontInfo, QKeySequence, QValidator
from PySide6.QtWidgets import (
    QAbstractItemView,
    QApplication,
    QComboBox,
    QDoubleSpinBox,
    QFileDialog,
    QFormLayout,
    QFrame,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMainWindow,
    QPlainTextEdit,
    QPushButton,
    QScrollArea,
    QSpinBox,
    QSplitter,
    QTableWidget,
    QTableWidgetItem,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from lorasim.arguments import Parser, UsageError, add_setting_options, evaluate_settings
from lorasim.comparison import EFFECTS, compare
from lorasim.export import save_compare_csv, save_map_csv, save_sweep_csv, save_track_csv
from lorasim.figures import (
    SWEEP_LABELS,
    figure_compare,
    figure_coverage,
    figure_errors,
    figure_map,
    figure_rssi,
    figure_sweep,
    figure_track,
    figure_track_time,
    save_figure,
)
from lorasim.options import (
    CHOICE,
    FLOAT,
    INT,
    LOG_DISTANCE_FIELDS,
    OPTIONS_BY_FIELD,
    SETTING_OPTIONS,
    TEXT,
    name_settings,
    number_text,
)
from lorasim.outputs import device_kind
from lorasim.reports import MODEL_ERRORS, evaluate_report, format_evaluate, os_error_text, refresh_text
from lorasim.simulation import DEFAULT_SOURCES, PRESETS, Settings, preset_settings, simulate
from lorasim.sweeps import DEFAULT_REPEATS, SWEEP_PARAMETERS, Cancelled, sweep
from lorasim.tracking import SKIPPED_S, track

TITLE = "LoRa RSSI fingerprinting simulator"
DEFAULT_SIZE = (1360, 880)
TAB_TEXTS = ("Map", "RSSI / coverage", "Error", "Sweeps", "Compare", "Tracking")
RSSI_VIEWS = ("RSSI", "Coverage")
NO_RESULT_TEXT = "No result yet: set the parameters and press Run."
NO_SWEEP_TEXT = "No sweep yet: choose a parameter and its values, then press Run sweep."
SWEEP_HEADERS = ("value", "mean error (m)", "90th percentile (m)")
NO_COMPARE_TEXT = ("No comparison yet: turn on at least one real-world effect in the panel (or choose the preset "
                   "Realistic), then press Run comparison.")
COMPARE_HEADERS = ("row", "mean error (m)", "90th percentile (m)", "scan time (h)")
COMPARE_TIP = ("Compares the ideal model with each real-world effect that is on in the panel by itself ("
               + ", ".join(EFFECTS) + ") and with all of them together.\nEvery row runs with the same seeds; the "
               "table and the figure show the mean over them.")
NO_TRACK_TEXT = ("No tracking yet: press Run tracking.\n\n"
                 "In the simulation people walk across the site and are located from the signals they receive. The map "
                 "here then shows where they went and where they were located.\n\n"
                 "To include the effects of a real site, choose the preset Realistic first.")
TRACK_TIP = ("Simulates people walking across the site and locates them from the RSSI they receive along the way.\n"
             "The walks, the terrain and the RSSI are simulated, not measured. The settings come from the panel; the "
             "group \"Tracking a walking person\" at its bottom sets the walks, the refresh walk and the delay.")
TRACK_HEADERS = ("position", "mean error (m)", "90th percentile (m)")
TRACK_FIGURES = {"Map": figure_track, "Over time": figure_track_time}
TRACK_HIGHLIGHTS = {"All paths": None, "True path": "true", "Now": "now", "After the delay": "later"}
SWEEP_VALUES_TIP = (
    "The values of the parameter. Empty = its default values (shown in grey while the field is empty).\n"
    "Separate values with spaces, or with commas followed by a space: '2 5 10' or '2, 5, 10'.\n"
    "A comma between digits with no space is a decimal comma, as in the panel: '1,5' is 1.5 and '1,5 2,5' is "
    "1.5 and 2.5.\n"
    "Where a comma could be either, the sweep is refused rather than guessed: '1,5, 2' (decimal and separating "
    "commas mixed) or '2,5,10' (more than one comma in a number).")
REPORT_LINES = 13
# The narrowest a sweep's or a comparison's figure gets beside its table, so its labels stay readable (it also sets
# the window's minimum width).
RESULT_FIGURE_MIN_WIDTH = 480
# The smallest canvas of a tracked walk, below which its labels touch (it also sets the window's minimum height).
TRACK_CANVAS_MIN_SIZE = (480, 480)

# Readable names of the presets, in the order of the preset list; the item data is the preset's key.
PRESET_NAMES = {"open-two-ray": "Open area, line of sight (two-ray)", "free-space": "Free space",
                "realistic": "Realistic (two-ray with real-world effects)"}
NO_PRESET_TEXT = "None (own settings)"  # in the preset list for settings that are not those of a preset

# The panel: (group title, ((field, label with unit), ...)), from the table of the settings; every field of Settings
# appears exactly once.
PANEL_GROUPS = tuple((title, tuple((row.field, row.label) for row in SETTING_OPTIONS if row.group == title))
                     for title in dict.fromkeys(row.group for row in SETTING_OPTIONS))

FLOAT_RANGE = (-1e6, 1e6)
FLOAT_DECIMALS = 6
INT_RANGE = (0, 2**31 - 1)
# Text a float input reads, as the terminal options do (an exponent is allowed), once ',' has become '.'.
FLOAT_TEXT = re.compile(r"[+-]?(?:\d+\.?\d*|\.\d+)(?:[eE][+-]?\d+)?")
INT_TEXT = re.compile(r"[+-]?\d+")

LABELS = {row.field: row.label for row in SETTING_OPTIONS}
OPTIONS = {row.field: row.option for row in SETTING_OPTIONS}

# What each input means, for its tooltip: the help texts of the terminal options with the panel's notes.
DESCRIPTIONS = {row.field: f"{row.help}{row.panel_note} ({row.option})" for row in SETTING_OPTIONS}


def _default_text(name):
    value = getattr(Settings(), name)
    if value is None:
        return OPTIONS_BY_FIELD[name].none_text
    return number_text(value) if isinstance(value, float) else str(value)


def _choice_texts(row):
    """The item texts of a choice input: each value as text (``"7"`` for SF 7)."""
    return tuple(str(value) for value in row.choices)


def _panel_float(value):
    """``value`` as a float when a float input holds it exactly, else ValueError (inputs never round or clamp)."""
    if isinstance(value, bool) or not isinstance(value, (int, float, np.integer, np.floating)):
        raise ValueError(f"must be a number, got {value!r}")
    value = float(value)
    low, high = FLOAT_RANGE
    if not (low <= value <= high and float(f"{value:.{FLOAT_DECIMALS}f}") == value):
        raise ValueError(f"the window takes numbers from {low:.0f} to {high:.0f} with at most {FLOAT_DECIMALS} "
                         f"decimals, got {number_text(value)}")
    return value


def _panel_int(value):
    """``value`` as an int when an int input holds it, else ValueError (inputs never clamp)."""
    low, high = INT_RANGE
    if isinstance(value, bool) or not isinstance(value, (int, np.integer)) or not low <= value <= high:
        raise ValueError(f"the window takes whole numbers from {low} to {high}, got {value!r}")
    return int(value)


def _read_float(text):
    """The number typed into a float input: '.' or ',' as the decimal point, an exponent allowed; else ValueError."""
    text = text.strip().replace(",", ".")
    if not FLOAT_TEXT.fullmatch(text):
        raise ValueError(f"not a number: {text!r}")
    return _panel_float(float(text))


def _read_int(text):
    """The whole number typed into an int input; else ValueError."""
    text = text.strip()
    if not INT_TEXT.fullmatch(text):
        raise ValueError(f"not a whole number: {text!r}")
    return _panel_int(int(text))


class _TypedBox:
    """Text handling shared by the spin boxes; ``_read(text)`` gives the value or raises ValueError.

    Text that ``_read`` refuses is Intermediate, never Invalid, so no key is dropped (dropping the 'e' of '2e3'
    would leave '23'). Such text also stays as typed when the focus leaves or Enter is pressed, where Qt would
    put back the last value: ``settings()`` then refuses it, so the panel never works with a number it does not
    show. The mouse wheel only acts when the box has the focus, so scrolling the panel changes nothing.
    """

    _read = None

    def validate(self, text, pos):
        try:
            self._read(text)
        except ValueError:
            return QValidator.State.Intermediate, text, pos
        return QValidator.State.Acceptable, text, pos

    def valueFromText(self, text):
        try:
            return self._read(text)
        except ValueError:
            return self.value()

    def fixup(self, text):
        # Qt's fixup drops the group separator (',' in the C locale), which would turn '1,5' into 15.
        return text

    def shown_value(self):
        """The value the box shows; ValueError for text that is not one."""
        return self._read(self.text())

    def _readable(self):
        try:
            self._read(self.text())
        except ValueError:
            return False
        return True

    def focusOutEvent(self, event):
        if self._readable():
            super().focusOutEvent(event)
        else:
            self.lineEdit().event(event)
            QWidget.focusOutEvent(self, event)

    def keyPressEvent(self, event):
        if event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter) and not self._readable():
            event.ignore()
        else:
            super().keyPressEvent(event)

    def wheelEvent(self, event):
        if self.hasFocus():
            super().wheelEvent(event)
        else:
            event.ignore()


class _NumberBox(_TypedBox, QDoubleSpinBox):
    """A spin box for a float: shows '.' as the decimal point and no trailing zeros; reads '.' or ',' as the
    decimal point and an exponent, like the terminal options."""

    _read = staticmethod(_read_float)

    def __init__(self):
        super().__init__()
        self.setLocale(QLocale.c())
        self.setDecimals(FLOAT_DECIMALS)
        self.setRange(*FLOAT_RANGE)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)

    def textFromValue(self, value):
        text = f"{value:.{self.decimals()}f}".rstrip("0").rstrip(".")
        return "0" if text in ("", "-0") else text

    def validate(self, text, pos):
        # A typed ',' becomes '.' in the box at once, so the box shows the number it holds.
        return super().validate(text.replace(",", "."), pos)


class _CountBox(_TypedBox, QSpinBox):
    """A spin box for a whole number."""

    _read = staticmethod(_read_int)

    def __init__(self):
        super().__init__()
        self.setLocale(QLocale.c())
        self.setRange(*INT_RANGE)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)


def parse_sweep_values(text):
    """The values typed into ``sweep_values``: ``None`` when empty (the defaults), else a list of floats.

    Spaces separate values, and so does a comma with a space before or after it ("2, 5, 10"). A comma between two
    characters with no space is a decimal comma, as in the panel ("1,5" is 1.5; "1,5 2,5" is 1.5 and 2.5). Text
    where a comma could be either is refused with ValueError rather than guessed: decimal commas mixed with
    separating commas ("1,5, 2") or a number with more than one comma ("2,5,10").
    """
    text = text.strip()
    if not text:
        return None
    if re.search(r"\s,|,\s", text):  # commas next to a space separate values
        if re.search(r"[^\s,],[^\s,]", text):
            raise ValueError(f"sweep values: {text!r} is ambiguous: a comma with no space is a decimal comma, but "
                             "other commas here separate values; separate values with spaces only, e.g. '1.5 2'")
        parts = [part for part in re.split(r"[\s,]+", text) if part]
    else:
        parts = text.split()
        for part in parts:
            if part.count(",") > 1:
                raise ValueError(f"sweep values: {part!r} is ambiguous: separate values with spaces or ', ' "
                                 "(e.g. '2 5 10'); a comma with no space is a decimal comma")
    values = []
    for part in parts:
        number = part.replace(",", ".")
        if not FLOAT_TEXT.fullmatch(number) or not math.isfinite(float(number)):
            raise ValueError(f"sweep values: not a number: {part!r}")
        values.append(float(number))
    return values


def _seeds(settings, repeats_box):
    """The seeds ``seed`` ... ``seed + repeats - 1`` for the repeats typed into ``repeats_box``; ValueError for text
    that is not a whole number of at least 1."""
    try:
        repeats = repeats_box.shown_value()
    except ValueError as exc:
        raise ValueError(f"repeats: {exc}") from None
    if repeats < 1:
        raise ValueError(f"repeats must be at least 1, got {repeats}")
    return [settings.seed + i for i in range(repeats)]


def _seed_text(seeds):
    return f"seed {seeds[0]}" if len(seeds) == 1 else f"seeds {seeds[0]}-{seeds[-1]}"


def _fill_table(table, rows, text_columns=0):
    """Puts ``rows`` (tuples of texts) into ``table``, one table row each; the first ``text_columns`` columns are
    aligned left, the numbers after them right."""
    table.setRowCount(len(rows))
    for row, texts in enumerate(rows):
        for column, text in enumerate(texts):
            item = QTableWidgetItem(text)
            side = Qt.AlignmentFlag.AlignLeft if column < text_columns else Qt.AlignmentFlag.AlignRight
            item.setTextAlignment(side | Qt.AlignmentFlag.AlignVCenter)
            table.setItem(row, column, item)
    table.resizeColumnsToContents()
    # Widen the table's side of its splitter when the new columns need more room; never narrow what the user set.
    splitter = table.parentWidget()
    if isinstance(splitter, QSplitter):
        width = _table_width(table)
        sizes = splitter.sizes()
        if width > sizes[0]:
            splitter.setSizes([width, max(sum(sizes) - width, 0)])


def _track_note_text(result):
    """What the rows of the tracking table and the paths of its figure mean, and how the refresh walk of ``result``
    went."""
    refresh = refresh_text(result.refresh_time_s / 60, result.offset_db, result.body_loss_db)
    lines = ["now: the position at that moment, from the measurements up to it."]
    if result.delay_s > 0:
        delay = f"{result.delay_s:g}\N{NO-BREAK SPACE}s"
        lines.append(f"after {delay}: the same moment once the delay has passed, corrected with the measurements of "
                     f"those {delay}.")
    else:
        lines.append("after 0\N{NO-BREAK SPACE}s: the same as now, because the delay is 0.")
    lines.append("WkNN: every measurement located on its own, without following the person.")
    if result.time_s[-1] >= SKIPPED_S:
        lines.append(f"The errors leave out the first {SKIPPED_S:g} s of a walk, while the person is being found.")
    lines.append(f"Refresh walk (one walk along known lines before the tracking, which corrects the map): {refresh}.")
    return "\n\n".join(lines)


def _table_width(table):
    """The width that shows every column of ``table`` and its vertical scroll bar."""
    return (table.horizontalHeader().length() + 2 * table.frameWidth()
            + table.verticalScrollBar().sizeHint().width())


def _panel_values(settings, describe=LABELS.get):
    """What each input shows for ``settings``: a number, a choice index or a text, by field name.

    ValueError for a value the panel cannot show exactly (a choice it does not offer, a number outside its input's
    range or with more decimals); the message starts with ``describe(field)``. Nothing is shown yet, so a refused
    value leaves the panel unchanged.
    """
    values = {}
    for row in SETTING_OPTIONS:
        name = row.field
        value = getattr(settings, name)
        try:
            if row.kind == FLOAT:
                values[name] = _panel_float(value)
            elif row.kind == INT:
                values[name] = _panel_int(value)
            elif row.kind == CHOICE:
                texts = _choice_texts(row)
                if str(value) not in texts:
                    raise ValueError(f"must be one of {', '.join(texts)}, got {value!r}")
                values[name] = texts.index(str(value))
            else:
                values[name] = row.show(value)
                row.read(values[name])
        except ValueError as exc:
            if row.kind == TEXT:
                raise  # the text parsers' messages name the setting already
            raise ValueError(f"{describe(name)}: {exc}") from None
        except TypeError as exc:
            raise ValueError(f"{describe(name)}: cannot be shown: {exc}") from None
    return values


def _fixed_font():
    """The system's fixed-pitch font; a known fixed-pitch family where the platform maps it to a proportional one
    (the offscreen platform does)."""
    font = QFontDatabase.systemFont(QFontDatabase.SystemFont.FixedFont)
    if not QFontInfo(font).fixedPitch():
        font.setFamilies(["Consolas", "Courier New", "DejaVu Sans Mono", "Liberation Mono", font.family()])
    return font


def _reason(exc):
    """``exc`` as one English line (OSError through ``os_error_text``)."""
    if isinstance(exc, OSError):
        text = os_error_text(exc)
    else:
        text = str(exc) or type(exc).__name__
        if not isinstance(exc, MODEL_ERRORS):
            text = f"{type(exc).__name__}: {text}"  # not expected from the model: name the kind of error
    return " ".join(text.split())


def _error_text(exc, names=LABELS):
    """The status line for ``exc``: one English line starting with 'error:' (OSError through ``os_error_text``), in
    which a setting has the label it has in the panel, or its name in ``names``."""
    return "error: " + name_settings(_reason(exc), names)


class _SaveError(Exception):
    """A path that cannot be written, found before writing; its message is the status line's reason."""


def _output_path(path):
    """``path`` (a str or path-like) as an absolute str; _SaveError for an empty one."""
    try:
        text = os.fspath(path)
    except TypeError:
        raise _SaveError(f"not a path: {path!r}") from None
    if not isinstance(text, str):
        text = os.fsdecode(text)
    if not text.strip():
        raise _SaveError("the path is empty")
    return os.path.abspath(text)


def _save_reason(exc):
    """Why saving failed, as one English line."""
    return " ".join(str(exc).split()) if isinstance(exc, (_SaveError, UsageError)) else _reason(exc)


def _check_folder(folder):
    """_SaveError when ``folder`` (absolute) cannot be created: its nearest existing part is not a folder."""
    current = folder
    while not os.path.exists(current) and os.path.dirname(current) != current:
        current = os.path.dirname(current)
    if not os.path.exists(current):
        raise _SaveError(f"'{current}' does not exist")
    if not os.path.isdir(current):
        raise _SaveError(f"'{current}' is a file, not a folder")


def _target_problem(path):
    """Why the file ``path`` (absolute) cannot be overwritten: 'is a folder', 'is read-only' or, for example, 'is a scan
    of the receiver'; ``None`` if it can."""
    if os.path.isdir(path):
        return "is a folder"
    if os.path.exists(path) and not os.access(path, os.W_OK):
        return "is read-only"
    kind = device_kind(path)
    if kind is not None:
        return f"is a {kind} of the receiver"
    return None


def _check_file(path):
    """_SaveError when the file ``path`` (absolute) cannot be written: it is a folder, read-only or of the receiver,
    or its folder is missing (a part of that folder that is a file is named as such)."""
    problem = _target_problem(path)
    if problem is not None:
        raise _SaveError(f"it {problem}")
    folder = os.path.dirname(path)
    if not os.path.isdir(folder):
        _check_folder(folder)  # a file where a folder should be is named first
        raise _SaveError(f"the folder '{folder}' does not exist")


class _Worker(QThread):
    """Runs ``job()`` in its own thread; when ``finished`` is emitted, ``value`` holds what it returned, or
    ``error`` the exception it raised (the main thread reports it)."""

    def __init__(self, job):
        super().__init__()
        self._job = job
        self.value = None
        self.error = None

    def run(self):
        try:
            self.value = self._job()
        except Exception as exc:  # every error is shown in the status line, none may end the thread
            self.error = exc


class MainWindow(QMainWindow):
    """The simulator's main window: parameter panel on the left, result tabs on the right, status line below."""

    def __init__(self, settings=None, names=LABELS):
        """``names``: what a refusal of the model calls the settings, by field."""
        super().__init__()
        self._names = names
        self.setWindowTitle(TITLE)
        self.resize(*DEFAULT_SIZE)
        self._inputs = {}
        self._views = {}  # objectName -> (layout, widget): each tab's figure canvas, or a note before the first run
        self._worker = None  # the thread of the last run; kept until the next one, so it is never deleted running
        self._show_work = None  # what to do in the main thread with the value of the running work
        self._stop = None  # the threading.Event that stops the running sweep, comparison or tracking; None for a run
        self._cancelled = None  # what the running work is ("sweep", ...), for the status line on Cancel
        self._busy = False
        self._closing = False
        self._result = None
        self._result_settings = None  # the settings of the run that produced self._result
        self._sweep_result = None
        self._compare_result = None
        self._track_result = None
        self._save_folder = ""  # where the file dialogs open: the folder of the last save, at first Qt's choice

        splitter = QSplitter(Qt.Orientation.Horizontal)
        splitter.addWidget(self._build_panel())
        splitter.addWidget(self._build_tabs())
        splitter.setStretchFactor(0, 0)
        splitter.setStretchFactor(1, 1)
        splitter.setSizes([430, DEFAULT_SIZE[0] - 430])
        self.setCentralWidget(splitter)

        self._status = QLabel("Ready.")
        self._status.setObjectName("status")
        self._status.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self.statusBar().addWidget(self._status, 1)
        self._cancel_button = QPushButton("Cancel")
        self._cancel_button.setObjectName("cancel")
        self._cancel_button.setToolTip("Stops the running sweep or comparison before its next simulation (the one "
                                       "running finishes and is discarded), or the running tracking within a few "
                                       "seconds; the previous result stays.")
        self._cancel_button.setEnabled(False)
        self._cancel_button.clicked.connect(self.cancel)
        self.statusBar().addPermanentWidget(self._cancel_button)
        self._build_menu()

        self._inputs["model"].currentTextChanged.connect(self._update_model_inputs)
        self.set_settings(Settings() if settings is None else settings)
        self._update_save_actions()

    # --- layout -------------------------------------------------------------------------------------------

    def _build_panel(self):
        preset = QComboBox()
        preset.setObjectName("preset")
        for key in PRESETS:
            preset.addItem(PRESET_NAMES.get(key, key), key)
        preset.setPlaceholderText(NO_PRESET_TEXT)  # shown while no preset is chosen
        preset.setToolTip("Fills in every setting with the values of the chosen preset. Choosing the preset shown "
                          "again undoes later changes in the panel.")
        preset.currentIndexChanged.connect(self._preset_chosen)
        preset.activated.connect(self._preset_chosen)  # also when the user chooses the preset already shown
        self._preset = preset
        preset_row = QHBoxLayout()
        preset_row.addWidget(QLabel("Preset"))
        preset_row.addWidget(preset, 1)

        fields = QWidget()
        fields_layout = QVBoxLayout(fields)
        fields_layout.setContentsMargins(0, 0, 4, 0)
        labels = []
        for title, entries in PANEL_GROUPS:
            group = QGroupBox(title)
            form = QFormLayout(group)
            form.setFieldGrowthPolicy(QFormLayout.FieldGrowthPolicy.AllNonFixedFieldsGrow)
            for name, label in entries:
                field = self._make_input(name)
                text = QLabel(label)
                text.setToolTip(field.toolTip())
                text.setBuddy(field)
                form.addRow(text, field)
                labels.append(text)
            fields_layout.addWidget(group)
        fields_layout.addStretch(1)
        # One label width in every group, so the inputs of all groups line up in one column.
        label_width = max(label.sizeHint().width() for label in labels)
        for label in labels:
            label.setMinimumWidth(label_width)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        scroll.setWidget(fields)

        self._run_button = QPushButton("Run")
        self._run_button.setObjectName("run")
        self._run_button.setToolTip("Runs the simulation with the settings above in the background; the tabs show "
                                    "its result.")
        self._run_button.clicked.connect(self.run)

        panel = QWidget()
        layout = QVBoxLayout(panel)
        layout.addLayout(preset_row)
        layout.addWidget(scroll, 1)
        layout.addWidget(self._run_button)
        panel.setMinimumWidth(360)
        return panel

    def _build_menu(self):
        """The File menu: saving the figures and exporting the CSV files (map, sweep, comparison, tracking), each
        through a file dialog."""
        menu = self.menuBar().addMenu("&File")
        self._save_actions = {}
        for name, text, tip, slot, keys in (
                ("save_figures", "Save figures...", "Saves map.png, rssi.png, coverage.png and errors.png after a "
                 "run, sweep.png after a sweep, compare.png after a comparison, and track.png and track_time.png "
                 "(the walk and highlight shown) after a tracking, into a folder.",
                 self._ask_save_figures, QKeySequence.StandardKey.Save),
                ("export_csv", "Export map CSV...", "Writes the fingerprint map of the last run as a CSV file "
                 "(x_m, y_m, rssi_s1..s4, frames_s1..s4).", self._ask_export_csv, None),
                ("export_sweep_csv", "Export sweep CSV...", "Writes the last sweep as a CSV file "
                 "(value, mean_error_m, p90_error_m).", self._ask_export_sweep_csv, None),
                ("export_compare_csv", "Export comparison CSV...", "Writes the last comparison as a CSV file "
                 "(label, mean, median and 90th-percentile error, frame loss, scan time in hours, localizations "
                 "per hour).", self._ask_export_compare_csv, None),
                ("export_track_csv", "Export tracking CSV...", "Writes all walks of the last tracking as a CSV file: "
                 "per update the time, the true position and the positions now, after the delay and by WkNN.",
                 self._ask_export_track_csv, None)):
            action = QAction(text, self)
            action.setObjectName(name)
            action.setStatusTip(tip)
            action.setToolTip(tip)
            if keys is not None:
                action.setShortcut(keys)
            action.triggered.connect(slot)
            menu.addAction(action)
            self._save_actions[name] = action
        menu.setToolTipsVisible(True)

    def _make_input(self, name):
        row = OPTIONS_BY_FIELD[name]
        if row.kind == FLOAT:
            field = _NumberBox()
        elif row.kind == INT:
            field = _CountBox()
        elif row.kind == CHOICE:
            field = QComboBox()
            field.addItems(_choice_texts(row))
        else:
            field = QLineEdit()
            if row.placeholder:
                field.setPlaceholderText(row.placeholder)
        field.setObjectName(name)
        field.setToolTip(f"{DESCRIPTIONS[name]}\nDefault: {_default_text(name)}\nSource: {DEFAULT_SOURCES[name]}")
        self._inputs[name] = field
        return field

    def _build_tabs(self):
        tabs = QTabWidget()
        tabs.setObjectName("tabs")
        pages = dict.fromkeys(TAB_TEXTS)

        pages["Map"] = QWidget()
        self._add_view(QVBoxLayout(pages["Map"]), "map_canvas")

        pages["RSSI / coverage"] = QWidget()
        layout = QVBoxLayout(pages["RSSI / coverage"])
        self._rssi_view = QComboBox()
        self._rssi_view.setObjectName("rssi_view")
        self._rssi_view.addItems(RSSI_VIEWS)
        self._rssi_view.setToolTip("RSSI: the mean fingerprint per grid node and station.\nCoverage: the share of "
                                   "the scan frames received per grid node and station, in %, for the scan frames "
                                   "of the run shown.")
        self._rssi_view.currentIndexChanged.connect(self._rssi_view_changed)
        row = QHBoxLayout()
        row.addWidget(QLabel("Show"))
        row.addWidget(self._rssi_view)
        row.addStretch(1)
        layout.addLayout(row)
        self._add_view(layout, "rssi_canvas")

        # Error: the error distribution above the report of the run, which has the terminal's text.
        figure_box = QWidget()
        self._add_view(QVBoxLayout(figure_box), "error_canvas")
        self._report = QPlainTextEdit()
        self._report.setObjectName("report")
        self._report.setReadOnly(True)
        self._report.setFont(_fixed_font())  # the report lines up its values in columns
        self._report.setPlaceholderText("The report of the last run appears here.")
        # Room for the whole report (11 lines and a warning or two) without scrolling.
        self._report.setMinimumHeight(self._report.fontMetrics().lineSpacing() * REPORT_LINES
                                      + 2 * self._report.frameWidth() + 12)
        pages["Error"] = QSplitter(Qt.Orientation.Vertical)
        pages["Error"].addWidget(figure_box)
        pages["Error"].addWidget(self._report)
        pages["Error"].setStretchFactor(0, 1)
        pages["Error"].setStretchFactor(1, 0)

        pages["Sweeps"] = self._build_sweeps_page()
        pages["Compare"] = self._build_compare_page()
        pages["Tracking"] = self._build_track_page()

        for text, page in pages.items():
            tabs.addTab(page, text)
        # The buttons that start work in the background; all are disabled while work runs.
        self._work_buttons = (self._run_button, self._sweep_button, self._compare_button, self._track_button)
        return tabs

    def _build_sweeps_page(self):
        """Sweeps: parameter, values and repeats above; the table of the last sweep beside its figure."""
        self._sweep_param = QComboBox()
        self._sweep_param.setObjectName("sweep_param")
        self._sweep_param.addItems(list(SWEEP_PARAMETERS))
        for i, name in enumerate(SWEEP_PARAMETERS):
            self._sweep_param.setItemData(i, SWEEP_LABELS.get(name, name), Qt.ItemDataRole.ToolTipRole)
        self._sweep_param.setToolTip("The parameter the sweep changes; the other settings come from the panel.")
        self._sweep_values = QLineEdit()
        self._sweep_values.setObjectName("sweep_values")
        self._sweep_values.setToolTip(SWEEP_VALUES_TIP)
        self._sweep_repeats = _CountBox()
        self._sweep_repeats.setObjectName("sweep_repeats")
        self._sweep_repeats.setMinimum(1)
        self._sweep_repeats.setValue(DEFAULT_REPEATS)
        self._sweep_repeats.setToolTip("Runs per value, with the seeds seed ... seed + repeats - 1 (seed from the "
                                       "panel); the table shows the mean over them.")
        self._sweep_button = QPushButton("Run sweep")
        self._sweep_button.setObjectName("sweep_run")
        self._sweep_button.setToolTip("Runs the sweep with the panel's settings in the background.")
        self._sweep_button.clicked.connect(self.run_sweep)
        self._sweep_param.currentTextChanged.connect(self._sweep_param_changed)
        self._sweep_param_changed()

        controls = QHBoxLayout()
        for label, field, stretch in (("Parameter", self._sweep_param, 0), ("Values", self._sweep_values, 1),
                                      ("Repeats", self._sweep_repeats, 0)):
            text = QLabel(label)
            text.setBuddy(field)
            text.setToolTip(field.toolTip())
            controls.addWidget(text)
            controls.addWidget(field, stretch)
        controls.addWidget(self._sweep_button)

        self._sweep_table, results = self._build_results("sweep_table", SWEEP_HEADERS, "sweep_canvas", NO_SWEEP_TEXT)
        page = QWidget()
        layout = QVBoxLayout(page)
        layout.addLayout(controls)
        layout.addWidget(results, 1)
        return page

    def _build_compare_page(self):
        """Compare: repeats and Run comparison above; the table of the last comparison beside its figure."""
        self._compare_repeats = _CountBox()
        self._compare_repeats.setObjectName("compare_repeats")
        self._compare_repeats.setMinimum(1)
        self._compare_repeats.setValue(DEFAULT_REPEATS)
        self._compare_repeats.setToolTip("Runs per row, with the seeds seed ... seed + repeats - 1 (seed from the "
                                         "panel); the table shows the mean over them.")
        self._compare_button = QPushButton("Run comparison")
        self._compare_button.setObjectName("compare_run")
        self._compare_button.setToolTip(COMPARE_TIP)
        self._compare_button.clicked.connect(self.run_compare)

        about = QLabel("Rows: ideal, each effect that is on in the panel by itself, all effects.")
        about.setToolTip(COMPARE_TIP)
        controls = QHBoxLayout()
        controls.addWidget(about, 1)
        text = QLabel("Repeats")
        text.setBuddy(self._compare_repeats)
        text.setToolTip(self._compare_repeats.toolTip())
        controls.addWidget(text)
        controls.addWidget(self._compare_repeats)
        controls.addWidget(self._compare_button)

        self._compare_table, results = self._build_results("compare_table", COMPARE_HEADERS, "compare_canvas",
                                                           NO_COMPARE_TEXT)
        page = QWidget()
        layout = QVBoxLayout(page)
        layout.addLayout(controls)
        layout.addWidget(results, 1)
        return page

    def _build_track_page(self):
        """Tracking: Run tracking above; the table of the last tracking, the choice of what the figure shows and an
        explanation beside the figure, which so gets the full height."""
        self._track_button = QPushButton("Run tracking")
        self._track_button.setObjectName("track_run")
        self._track_button.setToolTip(TRACK_TIP)
        self._track_button.clicked.connect(self.run_track)
        about = QLabel("Simulated, not measured: people walk across the site and are located on their way.")
        about.setToolTip(TRACK_TIP)
        controls = QHBoxLayout()
        controls.addWidget(about, 1)
        controls.addWidget(self._track_button)

        self._track_table = self._make_table("track_table", TRACK_HEADERS)
        # As high as its three rows, so that the rest of the column is free for the choices and the explanation.
        self._track_table.setFixedHeight(self._track_table.horizontalHeader().sizeHint().height()
                                         + 3 * self._track_table.verticalHeader().defaultSectionSize()
                                         + 2 * self._track_table.frameWidth())

        self._track_walk = QSpinBox()
        self._track_walk.setObjectName("track_walk")
        self._track_walk.setRange(1, 1)
        self._track_walk.setToolTip("The walk the figure shows. The table counts all walks.")
        self._track_walk.setKeyboardTracking(False)  # a typed walk is drawn once complete: Enter or leaving the field
        self._track_walk.valueChanged.connect(self._track_choice_changed)
        self._track_view = QComboBox()
        self._track_view.setObjectName("track_view")
        self._track_view.addItems(list(TRACK_FIGURES))
        self._track_view.setToolTip("Map: from where to where the paths go; their colours darken with time.\n"
                                    "Over time: x and y of the same paths, to see how far apart they are at a moment.")
        self._track_view.currentIndexChanged.connect(self._track_choice_changed)
        self._track_highlight = QComboBox()
        self._track_highlight.setObjectName("track_highlight")
        self._track_highlight.addItems(list(TRACK_HIGHLIGHTS))
        self._track_highlight.setToolTip(
            "The path to follow; the others stay visible but pale.\n"
            "True path: where the person really walked.\n"
            "Now: where the program located the person at each moment, from the measurements up to then.\n"
            "After the delay: the same moments, corrected with the measurements of the next seconds.")
        self._track_highlight.currentIndexChanged.connect(self._track_choice_changed)
        # These only draw the last result in another way, so they work once there is one, also while work runs.
        self._track_choices = (self._track_walk, self._track_view, self._track_highlight)
        choices = QFormLayout()
        choices.setFieldGrowthPolicy(QFormLayout.FieldGrowthPolicy.AllNonFixedFieldsGrow)
        for label, field in zip(("Walk", "Show", "Highlight"), self._track_choices, strict=True):
            field.setEnabled(False)
            text = QLabel(label)
            text.setBuddy(field)
            text.setToolTip(field.toolTip())
            choices.addRow(text, field)

        self._track_note = QPlainTextEdit()  # not a label: it scrolls where the text does not fit
        self._track_note.setObjectName("track_note")
        self._track_note.setReadOnly(True)
        self._track_note.setFrameShape(QFrame.Shape.NoFrame)
        self._track_note.viewport().setAutoFillBackground(False)

        side = QWidget()
        layout = QVBoxLayout(side)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addWidget(self._track_table)
        layout.addLayout(choices)
        layout.addWidget(self._track_note, 1)
        results = self._beside_figure(side, _table_width(self._track_table), "track_canvas", NO_TRACK_TEXT)
        results.setCollapsible(0, False)  # it holds the choices
        figure_box = results.widget(1)
        figure_box.layout().setContentsMargins(0, 0, 0, 0)
        figure_box.setMinimumSize(*TRACK_CANVAS_MIN_SIZE)
        page = QWidget()
        layout = QVBoxLayout(page)
        layout.addLayout(controls)
        layout.addWidget(results, 1)
        return page

    def _build_results(self, table_name, headers, canvas_name, note):
        """A read-only table named ``table_name`` beside the place of the figure canvas ``canvas_name``; returns
        the table and the splitter holding both."""
        table = self._make_table(table_name, headers)
        return table, self._beside_figure(table, _table_width(table), canvas_name, note)

    def _make_table(self, name, headers):
        """An empty read-only table."""
        table = QTableWidget(0, len(headers))
        table.setObjectName(name)
        table.setHorizontalHeaderLabels(headers)
        table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        table.verticalHeader().setVisible(False)
        table.resizeColumnsToContents()
        # The headers stay readable at the window's minimum width (the splitter can still fold the table away).
        table.setMinimumWidth(_table_width(table))
        return table

    def _beside_figure(self, side, side_width, canvas_name, note):
        """A splitter with the widget ``side``, at first ``side_width`` wide, and the place of the canvas
        ``canvas_name``, where ``note`` stands until there is a figure."""
        figure_box = QWidget()
        figure_box.setMinimumWidth(RESULT_FIGURE_MIN_WIDTH)
        self._add_view(QVBoxLayout(figure_box), canvas_name, note)
        results = QSplitter(Qt.Orientation.Horizontal)
        results.addWidget(side)
        results.addWidget(figure_box)
        results.setStretchFactor(0, 0)
        results.setStretchFactor(1, 1)
        results.setSizes([side_width, DEFAULT_SIZE[0] - side_width])
        return results

    def _add_view(self, layout, name, text=NO_RESULT_TEXT):
        """Reserves the place in ``layout`` of the figure canvas ``name``; a note stands there until the first run."""
        note = QLabel(text)
        note.setAlignment(Qt.AlignmentFlag.AlignCenter)
        note.setWordWrap(True)  # a long note must not make its side of a splitter wide and squeeze the table
        layout.addWidget(note, 1)
        self._views[name] = (layout, note)

    def _set_view(self, name, figure):
        """Shows ``figure`` in a new canvas named ``name`` in place of the old one, which is removed and deleted, so
        that ``findChild`` finds only the new canvas. The canvas draws with ``draw_idle`` (in the event loop)."""
        layout, old = self._views[name]
        canvas = FigureCanvasQTAgg(figure)
        canvas.setObjectName(name)
        layout.replaceWidget(old, canvas)
        old.setParent(None)
        old.deleteLater()
        self._views[name] = (layout, canvas)
        canvas.draw_idle()

    # --- settings -----------------------------------------------------------------------------------------

    def settings(self):
        """The ``Settings`` the panel shows; ValueError for text an input cannot be read as."""
        values = {}
        for name, field in self._inputs.items():
            row = OPTIONS_BY_FIELD[name]
            if row.kind in (FLOAT, INT):
                try:
                    values[name] = field.shown_value()
                except ValueError as exc:
                    raise ValueError(f"{row.label}: {exc}") from None
            elif row.kind == CHOICE:
                values[name] = row.parse(field.currentText())
            else:
                values[name] = row.read(field.text())
        return Settings(**values)

    def set_settings(self, settings):
        """Shows ``settings`` in the panel, and in the preset list the preset with these values or none. ValueError,
        with the panel unchanged, for a value it cannot show exactly: a choice it does not offer, or a number outside
        its input's range or with more than 6 decimals."""
        for name, value in _panel_values(settings).items():
            field = self._inputs[name]
            kind = OPTIONS_BY_FIELD[name].kind
            if kind in (FLOAT, INT):
                field.setValue(value)
            elif kind == CHOICE:
                field.setCurrentIndex(value)
            else:
                field.setText(value)
        self._update_model_inputs()
        shown = self.settings()
        index = next((i for i, key in enumerate(PRESETS) if shown == preset_settings(key)), -1)
        with QSignalBlocker(self._preset):  # the values are filled in already
            self._preset.setCurrentIndex(index)

    # --- running ------------------------------------------------------------------------------------------

    def run(self):
        """The same as clicking Run: starts ``simulate(settings())`` in a worker thread and returns at once.

        Does nothing while work runs. Text an input cannot be read as goes to the status line as ``error:``.
        """
        if self._busy:
            return
        try:
            settings = self.settings()
        except ValueError as exc:
            self._status.setText(_error_text(exc))
            return
        self._start(lambda: simulate(settings), lambda result: self._show_result(settings, result),
                    "Running the simulation in the background ...")

    def run_sweep(self):
        """The same as clicking Run sweep: starts ``sweep(settings(), parameter, values, seeds)`` in a worker thread
        and returns at once; the seeds are ``seed`` ... ``seed + repeats - 1``.

        Does nothing while work runs. Unreadable text goes to the status line as ``error:``, and so does a value
        the model refuses, when the sweep ends; the previous sweep is kept.
        """
        if self._busy:
            return
        try:
            settings = self.settings()
            parameter = self._sweep_param.currentText()
            values = parse_sweep_values(self._sweep_values.text())
            seeds = _seeds(settings, self._sweep_repeats)
        except ValueError as exc:
            self._status.setText(_error_text(exc))
            return
        stop = threading.Event()
        self._start(lambda: sweep(settings, parameter, values=values, seeds=seeds, stop=stop.is_set),
                    self._show_sweep, f"Running the sweep of {parameter} in the background ...",
                    stop=stop, cancelled="sweep")

    def run_compare(self):
        """The same as clicking Run comparison: starts ``compare(settings(), seeds)`` in a worker thread and returns
        at once; the seeds are ``seed`` ... ``seed + repeats - 1``.

        Does nothing while work runs. Unreadable text goes to the status line as ``error:``, and so does a
        comparison the model refuses (no effect on, a refused setting), when the worker ends; the previous
        comparison is kept.
        """
        if self._busy:
            return
        try:
            settings = self.settings()
            seeds = _seeds(settings, self._compare_repeats)
        except ValueError as exc:
            self._status.setText(_error_text(exc))
            return
        stop = threading.Event()
        self._start(lambda: compare(settings, seeds=seeds, stop=stop.is_set), self._show_compare,
                    "Running the comparison in the background ...", stop=stop, cancelled="comparison")

    def run_track(self):
        """The same as clicking Run tracking: starts ``track(settings())`` in a worker thread and returns at once.

        Does nothing while work runs. Unreadable text goes to the status line as ``error:``, and so does a setting
        the model refuses, when the worker ends; the previous tracking is kept.
        """
        if self._busy:
            return
        try:
            settings = self.settings()
        except ValueError as exc:
            self._status.setText(_error_text(exc))
            return
        stop = threading.Event()
        self._start(lambda: track(settings, stop=stop.is_set), self._show_track,
                    "Simulating the walks and locating them in the background ...", stop=stop, cancelled="tracking")

    def cancel(self):
        """The same as clicking Cancel: the running sweep or comparison stops before its next simulation (the one
        running finishes and is discarded, also the last one), the running tracking within a few seconds; the previous
        result, its table and its figure stay. Does nothing while nothing or a single run works."""
        if not self._busy or self._stop is None or self._stop.is_set():
            return
        self._stop.set()
        self._cancel_button.setEnabled(False)
        self._status.setText("Cancelling: stopping the tracking, which takes a few seconds ..."
                             if self._cancelled == "tracking" else
                             "Cancelling: stopping after the current simulation ...")

    def is_busy(self):
        """``True`` while a run, a sweep, a comparison or a tracking works; ``False`` again only once the tabs hold
        its figures (or the status line its error)."""
        return self._busy

    def result(self):
        """The last ``SimulationResult``, or ``None`` before the first successful run."""
        return self._result

    def sweep_result(self):
        """The last ``SweepResult``, or ``None`` before the first successful sweep."""
        return self._sweep_result

    def compare_result(self):
        """The last ``CompareResult``, or ``None`` before the first successful comparison."""
        return self._compare_result

    def track_result(self):
        """The last ``TrackResult``, or ``None`` before the first successful tracking."""
        return self._track_result

    def _start(self, job, show, message, stop=None, cancelled=None):
        """Runs ``job()`` in a worker thread; in the main thread afterwards ``show(value)`` gets what it returned.

        ``stop`` is the ``threading.Event`` that ``job`` checks before every simulation (a sweep or a comparison) or
        every few seconds (a tracking): Cancel sets it, and ``cancelled`` names the work (``"sweep"``) for the status
        line after it stopped.
        """
        self._busy = True
        for button in self._work_buttons:
            button.setEnabled(False)
        self._update_save_actions()
        self._status.setText(message)
        self._show_work = show
        self._stop = stop
        self._cancelled = cancelled
        self._cancel_button.setEnabled(stop is not None)
        self._worker = _Worker(job)
        # A method of this window runs in the window's (main) thread: Qt queues the signal from the worker thread.
        self._worker.finished.connect(self._finish)
        self._worker.start()

    def _finish(self):
        worker = self._worker
        worker.wait()  # finished is emitted just before the thread ends
        try:
            if self._closing:
                pass  # the window was closed while the work ran: nothing more to show
            elif (self._stop is not None and self._stop.is_set()) or isinstance(worker.error, Cancelled):
                # Cancelled, also when the stop came during the last simulation or just before the job returned:
                # whatever the job returned or raised is discarded.
                self._status.setText(self._cancelled_status())
            elif worker.error is not None:
                self._status.setText(_error_text(worker.error, self._names))
            else:
                self._show_work(worker.value)
        except Exception as exc:  # e.g. a figure that cannot be built: shown, never raised out of the event loop
            self._status.setText(_error_text(exc))
        finally:
            self._busy = self._closing = False
            self._stop = None
            self._cancel_button.setEnabled(False)
            for button in self._work_buttons:
                button.setEnabled(True)
            self._update_save_actions()

    def _cancelled_status(self):
        """The status line after Cancel stopped the running sweep, comparison or tracking."""
        what = self._cancelled
        kept = {"sweep": self._sweep_result, "comparison": self._compare_result, "tracking": self._track_result}[what]
        discarded = "" if what == "tracking" else " and the simulation that was running discarded"
        return (f"{what.capitalize()} cancelled{discarded}; "
                + (f"the previous {what}, its table and its figure are kept." if kept is not None
                   else f"there is no {what} to show yet."))

    def _show_result(self, settings, result):
        """Puts the figures and the report of ``result`` (from ``settings``) into the tabs."""
        report = format_evaluate(settings, evaluate_report(settings, result))
        figures = {"map_canvas": figure_map(result), "error_canvas": figure_errors(result)}
        self._result, self._result_settings = result, settings
        for name, figure in figures.items():
            self._set_view(name, figure)
        self._show_rssi_view()
        self._report.setPlainText(report)
        warnings = len(result.warnings)
        self._status.setText(
            f"Done: {result.n_nodes} grid nodes, {settings.test_points} test points; mean error "
            f"{result.mean_error_m:.2f} m, 90th percentile {result.p90_error_m:.2f} m"
            + (f"; {warnings} warning{'s' if warnings != 1 else ''} in the report (Error tab)." if warnings else "."))

    def _show_sweep(self, result):
        """Puts the table and the figure of the sweep ``result`` into the Sweeps tab."""
        figure = figure_sweep(result)
        self._sweep_result = result
        _fill_table(self._sweep_table, [
            (number_text(value), f"{mean:.2f}", f"{p90:.2f}")
            for value, mean, p90 in zip(result.values, result.mean_error_m, result.p90_error_m, strict=True)])
        self._set_view("sweep_canvas", figure)
        self._status.setText(f"Sweep done: {result.parameter} over {len(result.values)} value"
                             f"{'s' if len(result.values) != 1 else ''}, each the mean over "
                             f"{_seed_text(result.seeds)}.")

    def _show_compare(self, result):
        """Puts the table and the figure of the comparison ``result`` into the Compare tab."""
        figure = figure_compare(result)
        self._compare_result = result
        _fill_table(self._compare_table, [
            (label, f"{mean:.2f}", f"{p90:.2f}", f"{scan_s / 3600:.2f}")
            for label, mean, p90, scan_s in zip(result.labels, result.mean_error_m, result.p90_error_m,
                                                result.scan_time_s, strict=True)], text_columns=1)
        self._set_view("compare_canvas", figure)
        self._status.setText(
            f"Comparison done: {len(result.labels)} rows, each the mean over {_seed_text(result.seeds)}; mean error "
            f"{result.mean_error_m[0]:.2f} m ideal, {result.mean_error_m[-1]:.2f} m with all effects.")

    def _show_track(self, result):
        """Puts the table, the explanation and the figure of the tracking ``result`` into the Tracking tab. The chosen
        walk, view and highlight stay; a walk the result does not have becomes its last one."""
        walks = result.true_x.shape[0]
        figure = self._track_figure(result, min(self._track_walk.value(), walks))
        self._track_result = result
        with QSignalBlocker(self._track_walk):  # the figure is made already
            self._track_walk.setMaximum(walks)
            self._track_walk.setSuffix(f" of {walks}")
        for field in self._track_choices:
            field.setEnabled(True)
        after = f"after {result.delay_s:g} s"
        rows = (("WkNN", result.mean_wknn_m, result.p90_wknn_m), ("now", result.mean_now_m, result.p90_now_m),
                (after, result.mean_later_m, result.p90_later_m))
        _fill_table(self._track_table, [(label, f"{mean:.2f}", f"{p90:.2f}") for label, mean, p90 in rows],
                    text_columns=1)
        self._track_table.setMinimumWidth(_table_width(self._track_table))
        self._track_note.setPlainText(_track_note_text(result))
        self._set_view("track_canvas", figure)
        minutes = result.true_x.shape[1] * result.interval_s / 60
        self._status.setText(
            f"Tracking done: {walks} simulated walk{'s' if walks != 1 else ''} of {minutes:.1f} min; mean error now "
            f"{result.mean_now_m:.2f} m, {after} {result.mean_later_m:.2f} m.")

    def _track_figure(self, result, walk):
        """The figure of ``walk`` (from 1) that ``track_view`` and ``track_highlight`` ask for."""
        draw = TRACK_FIGURES[self._track_view.currentText()]
        return draw(result, walk - 1, TRACK_HIGHLIGHTS[self._track_highlight.currentText()])

    def _track_choice_changed(self, *_):
        """Draws the last tracking anew for the chosen walk, view and highlight; nothing is calculated again."""
        if self._track_result is None:
            return
        try:
            self._set_view("track_canvas", self._track_figure(self._track_result, self._track_walk.value()))
        except Exception as exc:  # shown in the status line, never raised out of the event loop
            self._status.setText(_error_text(exc))

    # --- saving -------------------------------------------------------------------------------------------

    def save_figures(self, folder):
        """Writes every figure that exists into ``folder``, creating it and its parents: ``map.png``,
        ``rssi.png``, ``coverage.png`` and ``errors.png`` when a run exists, ``sweep.png`` when a sweep exists,
        ``compare.png`` when a comparison exists, and ``track.png`` and ``track_time.png`` (the walk and the highlight
        chosen on the Tracking tab, whatever its view) when a tracking exists.

        Each file is ``save_figure`` of a new figure from the figure function, not the canvas in the tab (Qt
        resizes those); coverage uses the scan frames of the run that made the result. The last finished run, sweep,
        comparison and tracking are saved, also while new work runs. Every target is checked and every figure built
        before the first file is written, so a refused target leaves no half-written set. The status line names the
        files written and the work not done yet; errors go to it as ``error:``; never raises.
        """
        result, settings, sweep_result = self._result, self._result_settings, self._sweep_result
        compare_result, track_result = self._compare_result, self._track_result
        if all(r is None for r in (result, sweep_result, compare_result, track_result)):
            self._status.setText("error: no figures to save yet: press Run, or run a sweep, a comparison or a tracking "
                                 "first")
            return
        target = None  # the file being written, once the figures are built and the targets checked
        try:
            folder = _output_path(folder)
            _check_folder(folder)
            # All figures first: a figure that cannot be built leaves no file written.
            figures = {}
            if result is not None:
                figures.update({"map.png": figure_map(result), "rssi.png": figure_rssi(result),
                                "coverage.png": figure_coverage(result, settings.scan_frames),
                                "errors.png": figure_errors(result)})
            if sweep_result is not None:
                figures["sweep.png"] = figure_sweep(sweep_result)
            if compare_result is not None:
                figures["compare.png"] = figure_compare(compare_result)
            if track_result is not None:
                shown = self._track_walk.value() - 1, TRACK_HIGHLIGHTS[self._track_highlight.currentText()]
                figures["track.png"] = figure_track(track_result, *shown)
                figures["track_time.png"] = figure_track_time(track_result, *shown)
            for name in figures:  # every target before the first write
                problem = _target_problem(os.path.join(folder, name))
                if problem is not None:
                    raise _SaveError(f"'{os.path.join(folder, name)}' {problem}")
            os.makedirs(folder, exist_ok=True)
            for name, figure in figures.items():
                target = os.path.join(folder, name)
                save_figure(figure, target)
        except Exception as exc:  # every error is shown in the status line, none is raised
            where = f"save the figures in '{folder}'" if target is None else f"write the figure '{target}'"
            self._status.setText(f"error: cannot {where}: {_save_reason(exc)}")
            return
        names = list(figures)
        saved = names[0] if len(names) == 1 else f"{', '.join(names[:-1])} and {names[-1]}"
        missing = [text for value, text in (
            (result, "no run yet"), (sweep_result, "no sweep yet"), (compare_result, "no comparison yet"),
            (track_result, "no tracking yet")) if value is None]
        note = f" ({', '.join(missing)})" if missing else ""
        self._status.setText(f"Saved {saved} in '{folder}'{note}.")

    def export_csv(self, path):
        """Writes the fingerprint map of the last run to ``path``, the same file as ``save_map_csv``. Errors go to
        the status line as ``error:``; never raises."""
        result = self._result
        if result is None:
            self._status.setText("error: no result to export yet: press Run first")
            return
        path = self._write_file("map CSV", path, lambda target: save_map_csv(result, target))
        if path is not None:
            self._status.setText(f"Exported the map CSV ({result.n_nodes} grid nodes) to '{path}'.")

    def export_sweep_csv(self, path):
        """Writes the last sweep to ``path``, the same file as ``save_sweep_csv``. Errors go to the status line as
        ``error:``; never raises."""
        sweep_result = self._sweep_result
        if sweep_result is None:
            self._status.setText("error: no sweep to export yet: run a sweep on the Sweeps tab first")
            return
        path = self._write_file("sweep CSV", path, lambda target: save_sweep_csv(sweep_result, target))
        if path is not None:
            count = len(sweep_result.values)
            self._status.setText(f"Exported the sweep CSV ({count} value{'s' if count != 1 else ''}) to '{path}'.")

    def export_compare_csv(self, path):
        """Writes the last comparison to ``path``, the same file as ``save_compare_csv``. Errors go to the status
        line as ``error:``; never raises."""
        compare_result = self._compare_result
        if compare_result is None:
            self._status.setText("error: no comparison to export yet: run a comparison on the Compare tab first")
            return
        path = self._write_file("comparison CSV", path, lambda target: save_compare_csv(compare_result, target))
        if path is not None:
            self._status.setText(f"Exported the comparison CSV ({len(compare_result.labels)} rows) to '{path}'.")

    def export_track_csv(self, path):
        """Writes all walks of the last tracking to ``path``, the same file as ``save_track_csv``. Errors go to the
        status line as ``error:``; never raises."""
        track_result = self._track_result
        if track_result is None:
            self._status.setText("error: no tracking to export yet: run a tracking on the Tracking tab first")
            return
        path = self._write_file("tracking CSV", path, lambda target: save_track_csv(track_result, target))
        if path is not None:
            walks = track_result.true_x.shape[0]
            self._status.setText(f"Exported the tracking CSV ({walks} walk{'s' if walks != 1 else ''}) to '{path}'.")

    def _write_file(self, what, path, write):
        """Calls ``write(absolute path)``; returns that path, or ``None`` after putting the error in the status
        line."""
        try:
            path = _output_path(path)
            _check_file(path)
            write(path)
        except Exception as exc:  # every error is shown in the status line, none is raised
            self._status.setText(f"error: cannot write the {what} '{path}': {_save_reason(exc)}")
            return None
        return path

    def _update_save_actions(self):
        """The File menu's entries work only when there is something to save and no work runs."""
        idle = not self._busy
        results = (self._result, self._sweep_result, self._compare_result, self._track_result)
        self._save_actions["save_figures"].setEnabled(idle and any(r is not None for r in results))
        self._save_actions["export_csv"].setEnabled(idle and self._result is not None)
        self._save_actions["export_sweep_csv"].setEnabled(idle and self._sweep_result is not None)
        self._save_actions["export_compare_csv"].setEnabled(idle and self._compare_result is not None)
        self._save_actions["export_track_csv"].setEnabled(idle and self._track_result is not None)

    def _ask_save_figures(self):
        folder = QFileDialog.getExistingDirectory(self, "Save the figures into a folder", self._save_folder)
        if folder:
            self._save_folder = folder
            self.save_figures(folder)

    def _ask_file(self, title, name):
        path, _ = QFileDialog.getSaveFileName(self, title, os.path.join(self._save_folder, name),
                                              "CSV files (*.csv);;All files (*)")
        if path:
            self._save_folder = os.path.dirname(path)
        return path

    def _ask_export_csv(self):
        path = self._ask_file("Export the map CSV", "map.csv")
        if path:
            self.export_csv(path)

    def _ask_export_sweep_csv(self):
        path = self._ask_file("Export the sweep CSV", "sweep.csv")
        if path:
            self.export_sweep_csv(path)

    def _ask_export_compare_csv(self):
        path = self._ask_file("Export the comparison CSV", "compare.csv")
        if path:
            self.export_compare_csv(path)

    def _ask_export_track_csv(self):
        path = self._ask_file("Export the tracking CSV", "track.csv")
        if path:
            self.export_track_csv(path)

    def _sweep_param_changed(self, *_):
        """Shows the chosen parameter's default values in the empty values field."""
        defaults = SWEEP_PARAMETERS[self._sweep_param.currentText()]
        self._sweep_values.setPlaceholderText("empty = defaults: " + " ".join(number_text(v) for v in defaults))

    def _rssi_view_changed(self, *_):
        try:
            self._show_rssi_view()
        except Exception as exc:  # shown in the status line, never raised out of the event loop
            self._status.setText(_error_text(exc))

    def _show_rssi_view(self):
        """Shows the RSSI or the coverage figure of the last result, as ``rssi_view`` says."""
        if self._result is None:
            return
        if self._rssi_view.currentText() == "Coverage":
            figure = figure_coverage(self._result, self._result_settings.scan_frames)
        else:
            figure = figure_rssi(self._result)
        self._set_view("rssi_canvas", figure)

    def closeEvent(self, event):
        """Closing while work runs hides the window and waits for the work to end, so the thread is never
        destroyed while running and the program exits normally; a sweep, a comparison or a tracking is cancelled
        first, so the wait lasts at most the current simulation or a few seconds."""
        if self._worker is not None and self._worker.isRunning():
            self._closing = True
            if self._stop is not None:
                self._stop.set()
            self.hide()
            self._worker.wait()
        super().closeEvent(event)

    def _preset_chosen(self, index):
        key = self._preset.itemData(index)
        if key is not None:
            self.set_settings(preset_settings(key))

    def _update_model_inputs(self, *_):
        """Enables the inputs that the chosen path loss model uses; the others keep their values."""
        model = self._inputs["model"].currentText()
        for name in LOG_DISTANCE_FIELDS:
            self._inputs[name].setEnabled(model == "log-distance")
        self._inputs["ground"].setEnabled(model == "two-ray")


def build_window(argv):
    """A ``MainWindow`` showing the settings of the ``evaluate`` setting options in ``argv``.

    Bad options, and values the panel cannot show exactly (e.g. ``--seed`` above 2^31-1), print ``error:`` and
    exit with code 2 (as the terminal commands do); options that do not fit the model raise
    ``lorasim.arguments.UsageError``. The caller creates the ``QApplication`` first.
    """
    parser = Parser(prog="python -m lorasim window", allow_abbrev=False,
                    description="Open the simulator's window with these settings.")
    add_setting_options(parser)
    args = parser.parse_args(argv)
    try:
        return _window_for(args)
    except ValueError as exc:
        parser.error(str(exc))


def _window_for(args, names=LABELS):
    """A ``MainWindow`` for the parsed setting options ``args``; ValueError for a value the panel cannot show,
    UsageError for options that do not fit the model. ``names`` as in ``MainWindow``."""
    settings = evaluate_settings(args)
    _panel_values(settings, OPTIONS.get)
    return MainWindow(settings, names)


def _offscreen_fonts():
    """On the offscreen platform Qt finds no system fonts unless ``QT_QPA_FONTDIR`` names a folder of them, and the
    text would be drawn as boxes; point it to the system's fonts when it is not set. Before the QApplication."""
    if os.environ.get("QT_QPA_PLATFORM", "").split(":")[0] != "offscreen" or os.environ.get("QT_QPA_FONTDIR"):
        return
    candidates = [os.path.join(os.environ.get("WINDIR", r"C:\Windows"), "Fonts")] if os.name == "nt" else \
        ["/usr/share/fonts", "/usr/local/share/fonts", "/System/Library/Fonts", "/Library/Fonts"]
    for folder in candidates:
        if os.path.isdir(folder):
            os.environ["QT_QPA_FONTDIR"] = folder
            return


def open_window(args, screenshot=None):
    """The ``window`` command: shows the window for the parsed setting options ``args`` and runs the Qt event loop
    until it is closed; returns the exit code (0).

    With ``screenshot`` (a PNG path), runs the simulation once, waits for it, shows the Map tab, writes the picture
    of the window there and returns 0 without waiting for the user. Options that do not fit the model, a run that
    ends in ``error:`` or a path that cannot be written raise UsageError with the English reason, and a value the
    panel cannot show ValueError (the caller prints ``error:``, exit code 2).
    """
    _offscreen_fonts()
    app = QApplication.instance() or QApplication([sys.argv[0]])
    # The user of --screenshot sees no panel, only the options typed.
    window = _window_for(args, LABELS if screenshot is None else OPTIONS)
    window.show()
    if screenshot is None:
        return app.exec()
    outcome = {}

    def step():
        if window.is_busy():
            return
        if "ran" not in outcome:
            outcome["ran"] = True
            status = window.findChild(QLabel, "status").text()
            if status.startswith("error:"):
                outcome["error"] = status[len("error:"):].strip()
                timer.stop()
                app.exit(2)
                return
            window.findChild(QTabWidget, "tabs").setCurrentIndex(0)
            return  # one more tick, so the Map tab is laid out and painted before the picture is taken
        timer.stop()
        buffer = QBuffer()
        buffer.open(QIODevice.OpenModeFlag.WriteOnly)
        if not window.grab().save(buffer, "PNG"):
            outcome["error"] = "cannot take the picture of the window"
        else:
            try:
                _write_bytes(screenshot, bytes(buffer.data()))
            except OSError as exc:
                outcome["error"] = f"cannot write the screenshot {screenshot!r}: {os_error_text(exc)}"
        app.exit(0)

    timer = QTimer()
    timer.setInterval(100)
    timer.timeout.connect(step)
    window.run()
    timer.start()
    app.exec()
    window.close()
    if "error" in outcome:
        raise UsageError(outcome["error"])
    return 0


def _write_bytes(path, data):
    with open(path, "wb") as file:
        file.write(data)


__all__ = ["MainWindow", "build_window", "open_window"]
