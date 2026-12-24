"""What the parts of the window share: the inputs for the settings of ``lorasim.options`` (their boxes for numbers show
and read them as the terminal options do), the place of a figure, the status line and the font of the reports."""
import re

import numpy as np
from matplotlib.backends.backend_qtagg import FigureCanvasQTAgg
from PySide6.QtCore import QLocale, Qt
from PySide6.QtGui import QFontDatabase, QFontInfo, QPainter, QValidator
from PySide6.QtWidgets import QComboBox, QDoubleSpinBox, QLabel, QLineEdit, QSpinBox, QWidget

from lorasim.options import CHOICE, FLOAT, INT, OPTIONS_BY_FIELD, SETTING_OPTIONS, number_text
from lorasim.simulation import Settings

FLOAT_RANGE = (-1e6, 1e6)
FLOAT_DECIMALS = 6
INT_RANGE = (0, 2**31 - 1)
# Text a float input reads, as the terminal options do (an exponent is allowed), once ',' has become '.'.
FLOAT_TEXT = re.compile(r"[+-]?(?:\d+\.?\d*|\.\d+)(?:[eE][+-]?\d+)?")
INT_TEXT = re.compile(r"[+-]?\d+")

LABELS = {row.field: row.label for row in SETTING_OPTIONS}

# What each input means, for its tooltip: the help texts of the terminal options with the panel's notes.
DESCRIPTIONS = {row.field: f"{row.help}{row.panel_note} ({row.option})" for row in SETTING_OPTIONS}


def default_text(name):
    """The default of the setting ``name`` as its input shows it."""
    value = getattr(Settings(), name)
    if value is None:
        return OPTIONS_BY_FIELD[name].none_text
    return number_text(value) if isinstance(value, float) else str(value)


def choice_texts(row):
    """The item texts of a choice input: each value as text (``"7"`` for SF 7)."""
    return tuple(str(value) for value in row.choices)


def panel_float(value):
    """``value`` as a float when a float input holds it exactly, else ValueError (inputs never round or clamp)."""
    if isinstance(value, bool) or not isinstance(value, (int, float, np.integer, np.floating)):
        raise ValueError(f"must be a number, got {value!r}")
    value = float(value)
    low, high = FLOAT_RANGE
    if not (low <= value <= high and float(f"{value:.{FLOAT_DECIMALS}f}") == value):
        raise ValueError(f"the window takes numbers from {low:.0f} to {high:.0f} with at most {FLOAT_DECIMALS} "
                         f"decimals, got {number_text(value)}")
    return value


def panel_int(value):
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
    return panel_float(float(text))


def _read_int(text):
    """The whole number typed into an int input; else ValueError."""
    text = text.strip()
    if not INT_TEXT.fullmatch(text):
        raise ValueError(f"not a whole number: {text!r}")
    return panel_int(int(text))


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


class NumberBox(_TypedBox, QDoubleSpinBox):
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


class CountBox(_TypedBox, QSpinBox):
    """A spin box for a whole number."""

    _read = staticmethod(_read_int)

    def __init__(self):
        super().__init__()
        self.setLocale(QLocale.c())
        self.setRange(*INT_RANGE)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)


def make_input(row):
    """An empty input for the setting of the ``row`` of ``lorasim.options.SETTING_OPTIONS``."""
    if row.kind == FLOAT:
        return NumberBox()
    if row.kind == INT:
        return CountBox()
    if row.kind == CHOICE:
        field = QComboBox()
        field.addItems(choice_texts(row))
        return field
    field = QLineEdit()
    if row.placeholder:
        field.setPlaceholderText(row.placeholder)
    return field


def read_input(row, field):
    """The value the input ``field`` shows for the setting of the ``row``; ValueError, naming it, for text that is
    none."""
    if row.kind in (FLOAT, INT):
        try:
            return field.shown_value()
        except ValueError as exc:
            raise ValueError(f"{row.label}: {exc}") from None
    return row.parse(field.currentText()) if row.kind == CHOICE else row.read(field.text())


def show_input(field, value):
    """Show ``value`` in the input ``field``: a number, the index of a choice or a text."""
    if isinstance(field, QComboBox):
        field.setCurrentIndex(value)
    elif isinstance(field, QLineEdit):
        field.setText(value)
    else:
        field.setValue(value)


def fixed_font():
    """The system's fixed-pitch font; a known fixed-pitch family where the platform maps it to a proportional one
    (the offscreen platform does)."""
    font = QFontDatabase.systemFont(QFontDatabase.SystemFont.FixedFont)
    if not QFontInfo(font).fixedPitch():
        font.setFamilies(["Consolas", "Courier New", "DejaVu Sans Mono", "Liberation Mono", font.family()])
    return font


def figure_note(text):
    """What stands in the place of a figure until there is one."""
    note = QLabel(text)
    note.setAlignment(Qt.AlignmentFlag.AlignCenter)
    note.setWordWrap(True)  # a long note must not make its side of a splitter wide and squeeze the table
    return note


def replace_canvas(layout, old, name, figure):
    """Show ``figure`` in ``layout`` in a new canvas named ``name`` in place of the widget ``old``, which is removed and
    deleted, so that ``findChild`` finds only the new canvas; returns it. It draws with ``draw_idle`` (in the event
    loop)."""
    canvas = FigureCanvasQTAgg(figure)
    canvas.setObjectName(name)
    layout.replaceWidget(old, canvas)
    old.setParent(None)
    old.deleteLater()
    canvas.draw_idle()
    return canvas


class StatusLine(QLabel):
    """A label of one line. Of a text that is too long it shows the start and the end, where a refusal names the file
    and says what is wrong, and the whole one as its tooltip."""

    def setText(self, text):
        super().setText(text)
        self.setToolTip(text)

    def paintEvent(self, event):
        room = self.contentsRect()
        shown = self.fontMetrics().elidedText(self.text(), Qt.TextElideMode.ElideMiddle, room.width())
        if shown == self.text():
            super().paintEvent(event)
        else:
            QPainter(self).drawText(room, Qt.AlignmentFlag.AlignVCenter, shown)
