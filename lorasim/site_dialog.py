"""The dialog of the tab "Real site" that asks for the values of a new site, those of ``field new``."""
import dataclasses

from PySide6.QtWidgets import (
    QAbstractSpinBox,
    QComboBox,
    QDialog,
    QFormLayout,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QVBoxLayout,
)

from lorasim.options import CHOICE, OPTIONS_BY_FIELD, TEXT, name_settings
from lorasim.reports import MODEL_ERRORS, duration_text
from lorasim.simulation import MAX_PAYLOAD_BYTES, Settings
from lorasim.sites import DEFAULT_FRAMES, DEFAULT_SPACING_M, MIN_PAYLOAD_BYTES, SITE_FIELDS, SITE_GROUPS, Site
from lorasim.widgets import LABELS, CountBox, choice_texts, default_text, make_input, read_input, show_input

# As in the panel of the simulator, but among the heights above ground here "Height" alone could be one of those.
SITE_LABELS = {**LABELS, "width_m": "Area width (m)", "height_m": "Area height (m)"}
SITE_ROWS = {name: dataclasses.replace(OPTIONS_BY_FIELD[name], label=SITE_LABELS[name]) for name in SITE_FIELDS}
NOT_KNOWN = "Nodes and measuring time: not known yet."


class SiteDialog(QDialog):
    """Asks for the values of a new site. ``site`` is the :class:`~lorasim.sites.Site` after "Create". The values stay
    for the next time until :meth:`reset`."""

    def __init__(self, parent):
        super().__init__(parent)
        self.setObjectName("site_dialog")
        self.setWindowTitle("New site")
        self.site = None
        self._inputs = {}
        self._name_input = QLineEdit()
        self._name_input.setObjectName("site_name")
        self._name_input.setMaxLength(100)  # too long a name is refused with a reason, not cut
        self._name_input.setPlaceholderText("for example: garden")
        self._name_input.setToolTip("Tells your sites apart, so give every one its own: 1 to 40 letters without "
                                    "accents, digits, spaces, - and _.")
        self._frames = CountBox()
        self._frames.setObjectName("site_frames_per_direction")
        self._frames.setToolTip("How many frames of every station the receiver takes at a node in each of the four "
                                "directions, 1 to 1000. More make the scan more accurate and longer.\n"
                                f"Default: {DEFAULT_FRAMES}")
        groups = {title: QFormLayout() for title in ("Name and scan", *SITE_GROUPS)}
        for form in groups.values():
            form.setFieldGrowthPolicy(QFormLayout.FieldGrowthPolicy.AllNonFixedFieldsGrow)
        self._add(groups["Name and scan"], "Name", self._name_input)
        self._add(groups["Name and scan"], "Frames per direction", self._frames)
        for name, row in SITE_ROWS.items():
            field = self._inputs[name] = make_input(row)
            field.setObjectName(f"site_{name}")
            default = {"spacing_m": f"{DEFAULT_SPACING_M:g}"}.get(name) or default_text(name)
            about = f"payload in bytes, {MIN_PAYLOAD_BYTES}-{MAX_PAYLOAD_BYTES}; the radio frame needs " \
                    f"{MIN_PAYLOAD_BYTES}" if name == "payload_bytes" else row.help
            field.setToolTip(f"{about}{row.panel_note}\nDefault: {default}")
            self._add(groups[row.group], row.label, field)

        columns = QHBoxLayout()
        left, right = QVBoxLayout(), QVBoxLayout()
        for title, column in zip(groups, (left, left, right), strict=True):
            box = QGroupBox(title)
            box.setLayout(groups[title])
            column.addWidget(box)
        right.addStretch(1)
        left.addStretch(1)
        columns.addLayout(left, 1)
        columns.addLayout(right, 1)
        self._summary = QLabel()
        self._summary.setObjectName("site_summary")
        self._summary.setWordWrap(True)
        self._error = QLabel()
        self._error.setObjectName("site_error")
        self._error.setWordWrap(True)
        self._error.setStyleSheet("color: #b00020; font-weight: bold;")
        create, cancel = QPushButton("Create"), QPushButton("Cancel")
        create.setObjectName("site_create")
        create.setToolTip("Checks the values, then asks where to save the site file.")
        create.setDefault(True)
        create.clicked.connect(self._create)
        cancel.setObjectName("site_cancel")
        cancel.setToolTip("Closes without a new site; the values stay for the next time.")
        cancel.clicked.connect(self.reject)
        buttons = QHBoxLayout()
        buttons.addStretch(1)
        buttons.addWidget(create)
        buttons.addWidget(cancel)
        layout = QVBoxLayout(self)
        layout.addLayout(columns)
        layout.addWidget(self._summary)
        layout.addWidget(self._error)
        layout.addStretch(1)
        layout.addLayout(buttons)

        self.reset()
        for field in (self._frames, *self._inputs.values()):
            changed = field.currentTextChanged if isinstance(field, QComboBox) else field.textChanged
            changed.connect(self._update_summary)
            if isinstance(field, QAbstractSpinBox):  # its own signal does not come for a text that is no number
                field.lineEdit().textChanged.connect(self._update_summary)
        self._name_input.textChanged.connect(self._error.clear)
        self._update_summary()
        self.setMinimumWidth(max(720, self.sizeHint().width()))

    @staticmethod
    def _add(form, text, field):
        label = QLabel(text)
        label.setBuddy(field)
        label.setToolTip(field.toolTip())
        form.addRow(label, field)

    def reset(self):
        """Show the default values."""
        settings = Settings(spacing_m=DEFAULT_SPACING_M)
        self._name_input.clear()
        self._frames.setValue(DEFAULT_FRAMES)
        for name, field in self._inputs.items():
            row, value = SITE_ROWS[name], getattr(settings, name)
            show_input(field, choice_texts(row).index(str(value)) if row.kind == CHOICE
                       else row.show(value) if row.kind == TEXT else value)

    def showEvent(self, event):
        self._error.clear()
        self._name_input.setFocus()
        super().showEvent(event)

    def _read(self, name):
        """The site of the values shown; ValueError, with the labels of the inputs, for one that is not allowed."""
        try:
            frames = self._frames.shown_value()
        except ValueError as exc:
            raise ValueError(f"Frames per direction: {exc}") from None
        settings = Settings(**{field: read_input(SITE_ROWS[field], widget)
                               for field, widget in self._inputs.items()})
        try:
            return Site(name, settings, frames)
        except MODEL_ERRORS as exc:
            raise ValueError(name_settings(str(exc), SITE_LABELS)) from None

    def _update_summary(self, *_):
        self._error.clear()  # it may be put right now
        try:
            site = self._read("site")  # the name does not matter here
        except ValueError as exc:
            self._summary.setText(f"{NOT_KNOWN} {_sentence(exc)}")
            return
        self._summary.setText(f"{len(site.nodes)} nodes; measuring takes {duration_text(site.measuring_time_s)}, "
                              "without walking and turning.")

    def _create(self):
        try:
            self.site = self._read(self._name_input.text())
        except ValueError as exc:
            if _sentence(exc) in self._summary.text():
                self._summary.setText(NOT_KNOWN)  # the reason moves to the error line
            self._error.setText(_sentence(exc))
            return
        self.accept()


def _sentence(exc):
    text = str(exc)
    return f"{text[:1].upper()}{text[1:]}."
