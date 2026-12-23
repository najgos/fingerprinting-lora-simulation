"""Uses the tab "Real site" of the window as a person does; started by verify.py, also good for screenshots.

python window_driver.py STEPS.json [setting options of the window]: carries out the steps and prints one JSON list with
what the window showed after each of them. A step is an object with any of these, done in this order:
  "size": [width, height]     of the window
  "tab": text                 the tab to show; it is "Real site" at first
  "set": {name: value}        into the inputs with these object names
  "click": name               the button with this object name; file dialogs answer with "file" (a path, or a list of
                              paths to open); without it they are closed with Cancel
  "site": {name: value}       fills the dialog of "New site" and presses "Create"; the dialog is cancelled if it
                              stays or comes back
  "cancel_after": seconds     presses Cancel that long after the click
  "screenshot": path          of the window, at the end
"""
import hashlib
import json
import os
import sys
import time
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from matplotlib.collections import LineCollection  # noqa: E402
from PySide6.QtCore import QTimer  # noqa: E402
from PySide6.QtWidgets import (  # noqa: E402
    QAbstractButton,
    QApplication,
    QComboBox,
    QDialog,
    QDoubleSpinBox,
    QFileDialog,
    QLabel,
    QLineEdit,
    QPlainTextEdit,
    QPushButton,
    QSpinBox,
    QTabWidget,
    QWidget,
)

from lorasim import window as window_module  # noqa: E402

LIMIT_S = 90.0
BUTTONS = ("site_new", "site_open", "plan_save", "scan_read", "scan_csv_save", "map_save", "map_open",
           "refresh_route_save", "refresh_read", "refresh_forget", "route_save", "walk_read", "walk_csv_save",
           "pictures_save", "virtual_scan", "virtual_refresh", "virtual_walk")


def is_cut(button):
    seen, needed = button.visibleRegion().boundingRect(), button.minimumSizeHint()
    return seen.width() < needed.width() or seen.height() < needed.height()


def drawing(canvas):
    """How many pixels of the figure stick out of the canvas, and the share of the canvas its plots take
    together, from the left end of the first to the right end of the last or from the lowest to the highest."""
    figure = canvas.figure
    canvas.draw()
    needed, dpi = figure.get_tightbbox(canvas.get_renderer()), figure.dpi
    width, height = figure.get_size_inches()
    boxes = [axes.get_position() for axes in figure.axes]
    timed = [line.get_gid() for axes in figure.axes for line in axes.collections
             if isinstance(line, LineCollection) and line.get_array() is not None and len(set(line.get_array())) > 1]
    return {"timed": sorted(filter(None, timed)), "largest": max(max(b.width, b.height) for b in boxes),
            "cut_off": dpi * max(0, -needed.x0, -needed.y0, needed.x1 - width, needed.y1 - height),
            "plot": max(max(b.x1 for b in boxes) - min(b.x0 for b in boxes),
                        max(b.y1 for b in boxes) - min(b.y0 for b in boxes))}


class Driver:
    def __init__(self, options):
        getattr(window_module, "_offscreen_fonts", lambda: None)()
        self.app = QApplication.instance() or QApplication(["lorasim"])
        self.window = window_module.build_window(options)
        self.window.show()
        self.tabs = self.window.findChild(QTabWidget, "tabs")
        names = [self.tabs.tabText(i) for i in range(self.tabs.count())]
        if "Real site" not in names:
            sys.exit(f"no tab 'Real site', only {names}")
        self.tabs.setCurrentIndex(names.index("Real site"))
        self.answer, self.asked, self.site_error, self.site_start, self.unexpected = None, [], None, None, []
        self.first_tabs, self.first_status = names, self.find(QLabel, "status").text()
        self.filled = False
        QFileDialog.getOpenFileName = staticmethod(lambda *a, **k: self.file("open", False))
        QFileDialog.getOpenFileNames = staticmethod(lambda *a, **k: self.file("open", True))
        QFileDialog.getSaveFileName = staticmethod(lambda *a, **k: self.file("save", False))
        QFileDialog.getExistingDirectory = staticmethod(lambda *a, **k: self.file("folder", None))
        self.site_values = None
        self.modal_timer = QTimer()
        self.modal_timer.timeout.connect(self.modal)
        self.modal_timer.start(30)

    def file(self, kind, many):
        self.asked.append(kind)
        answer = self.answer
        if many is None:
            return answer or ""
        if many:
            return ([answer] if isinstance(answer, str) else answer or []), ""
        return (answer[0] if isinstance(answer, list) else answer or ""), ""

    def find(self, kind, name, parent=None):
        found = (parent or self.window).findChild(kind, name)
        if found is None:
            sys.exit(f"no {kind.__name__} with the object name {name!r}")
        return found

    def fill(self, name, value, parent=None):
        field = self.find(QWidget, name, parent)
        if isinstance(field, QComboBox):
            place = field.findText(str(value))
            if place < 0:
                sys.exit(f"{name} has no choice {value!r}, only {[field.itemText(i) for i in range(field.count())]}")
            field.setCurrentIndex(place)
        elif isinstance(field, QLineEdit | QPlainTextEdit):
            field.clear()
            field.setText(str(value)) if isinstance(field, QLineEdit) else field.setPlainText(str(value))
        elif isinstance(field, QSpinBox | QDoubleSpinBox):
            field.setValue(value)
        else:
            sys.exit(f"{name} is a {type(field).__name__}")

    def modal(self):
        """Works in a modal dialog while its exec() runs: the site dialog is filled once, others are closed."""
        dialog = QApplication.activeModalWidget()
        if dialog is None:
            return
        if dialog.objectName() == "site_dialog" and self.site_values is not None and not self.filled:
            self.filled = True
            self.site_start = self.find(QLineEdit, "site_name", dialog).text()
            for name, value in self.site_values.items():
                self.fill(name, value, dialog)
            self.find(QAbstractButton, "site_create", dialog).click()
        elif dialog.objectName() == "site_dialog":
            self.site_error = self.find(QLabel, "site_error", dialog).text()
            dialog.reject()
        else:
            self.unexpected.append(f"{type(dialog).__name__}: {dialog.windowTitle()}")
            dialog.reject() if isinstance(dialog, QDialog) else dialog.close()

    def step(self, step):
        self.answer, self.asked, self.site_values = step.get("file"), [], step.get("site")
        self.filled, self.site_error, self.site_start, self.unexpected = False, None, None, []
        if "size" in step:
            self.window.resize(*step["size"])
        if "tab" in step:
            self.tabs.setCurrentIndex(self.first_tabs.index(step["tab"]))
        for name, value in step.get("set", {}).items():
            self.fill(name, value)
        statuses, gap, cancelled = [], 0.0, None
        begin = last = time.monotonic()
        clicked = None
        if "click" in step:
            button = self.find(QAbstractButton, step["click"])
            clicked = button.isEnabled()
            button.click()
        last = time.monotonic()
        if step.get("site") is None:  # filling the dialog is the driver's own time
            gap = last - begin
        while True:
            self.app.processEvents()
            now = time.monotonic()
            gap, last = max(gap, now - last), now
            text = self.find(QLabel, "status").text()
            if not statuses or statuses[-1] != text:
                statuses.append(text)
            # A dialog that does not block click() is waited for: it is filled a moment later.
            dialog_due = clicked and self.site_values is not None and self.site_error is None and not self.asked
            if not self.window.is_busy() and not (dialog_due and now - begin < 10):
                break
            if now - begin > LIMIT_S:
                sys.exit(f"step {step} still runs after {LIMIT_S} s, status {text!r}")
            if cancelled is None and now - begin >= step.get("cancel_after", LIMIT_S + 1):
                cancelled = now
                self.find(QPushButton, "cancel").click()
            time.sleep(0.005)
        end = time.monotonic()
        for _ in range(3):
            self.app.processEvents()
        still_works_s = None
        if cancelled is not None:  # processor time of a calculation that was only hidden
            still_works_s = -time.process_time()
            time.sleep(1.0)
            still_works_s += time.process_time()
        buttons = {name: self.find(QAbstractButton, name) for name in BUTTONS}
        view = self.find(QComboBox, "site_view")
        canvas = self.window.findChild(QWidget, "site_canvas")
        if canvas is not None:
            seen = canvas.visibleRegion().boundingRect()
            image = canvas.grab().toImage()
            canvas = {"size": [seen.width(), seen.height()],
                      "picture": hashlib.sha256(bytes(image.constBits())).hexdigest(), **drawing(canvas)}
        result = {
            "tabs": self.first_tabs, "first_status": self.first_status, "canvas": canvas,
            "panel": not self.find(QPushButton, "run").visibleRegion().isEmpty(),
            "site_start": self.site_start, "still_works_s": still_works_s,
            "clicked": clicked, "asked": self.asked, "site_error": self.site_error, "unexpected": self.unexpected,
            "status": self.find(QLabel, "status").text(), "statuses": statuses, "gap_s": gap,
            "stopped_s": None if cancelled is None else end - cancelled,
            "report": self.find(QPlainTextEdit, "site_report").toPlainText(),
            "enabled": [name for name, button in buttons.items() if button.isEnabled()],
            "texts": {name: button.text().replace("&", "") for name, button in buttons.items()},
            "cut": [name for name, button in buttons.items() if is_cut(button)],
            "views": [view.itemText(i) for i in range(view.count())], "view": view.currentText(),
            "smallest": [self.window.minimumSizeHint().width(), self.window.minimumSizeHint().height()]}
        if "screenshot" in step:
            self.window.grab().save(step["screenshot"], "PNG")
        return result


def main():
    driver = Driver(sys.argv[2:])
    steps = json.loads(Path(sys.argv[1]).read_text(encoding="utf-8"))
    print(json.dumps([driver.step(step) for step in steps]))
    driver.window.close()


main()
