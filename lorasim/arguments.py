"""The command-line options of the settings, shared by the terminal commands (``lorasim.__main__``) and the window
command (``lorasim.window``), so that neither imports the other.

The options come from the table ``lorasim.options.SETTING_OPTIONS``: one option per ``Settings`` field, plus
``--preset``. Bad options print ``error: ...`` on stderr and exit with code 2.
"""
import argparse
import dataclasses
import functools
import re
import sys

from lorasim.options import CHOICE, LOG_DISTANCE_FIELDS, SETTING_OPTIONS
from lorasim.simulation import PRESETS, Settings, preset_settings

# Arguments argparse takes as values, not options, although they start with '-': its own negative numbers
# ("-5", "-.5") and stations with a negative x ("-5,50", "-5,-5").
NEGATIVE_VALUE = re.compile(r"^-\d+$|^-\d*\.\d+$|^-\.?\d[^,]*,")


class UsageError(Exception):
    """Input the command refuses; reported as ``error: ...`` with exit code 2."""


def fail(message):
    """Prints ``error: message`` on stderr and exits with code 2."""
    sys.stderr.write(f"error: {message}\n")
    sys.exit(2)


class Parser(argparse.ArgumentParser):
    """ArgumentParser whose errors print ``error: ...`` on stderr and exit with code 2.

    It also reads a station with a negative x, e.g. ``--stations -5,50 ...``, as a value.
    """

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self._negative_number_matcher = NEGATIVE_VALUE

    def error(self, message):
        fail(f"{message} (see '{self.prog} --help')")


def argument_type(parse):
    """``parse`` (text -> value, ValueError) as an argparse type, whose message argparse prints as it is."""

    @functools.wraps(parse)
    def convert(text):
        try:
            return parse(text)
        except ValueError as exc:
            raise argparse.ArgumentTypeError(str(exc)) from None

    return convert


def add_setting_options(parser, defaults=None, groups=None, preset=True, fields=(), help_texts=None):
    """The options of the settings, shared by 'evaluate', 'sweep', 'compare', 'track' and 'window':
    --preset and one per field. The 'field' commands take only some ``groups`` of the table and single ``fields`` of
    the others; ``defaults`` (``Settings``) are the values the help names, ``help_texts`` gives
    single fields another help than the table."""
    if preset:
        parser.add_argument("--preset", choices=tuple(PRESETS), default="open-two-ray",
                            help="starting settings (default: open-two-ray; free-space: log-distance with n = 2, "
                                 "no shadowing, no multipath, no frame noise; realistic: open-two-ray with the "
                                 "real-world effects on)")
    defaults = defaults or Settings()
    for row in SETTING_OPTIONS:
        if groups is not None and row.group not in groups and row.field not in fields:
            continue
        default = getattr(defaults, row.field)
        help_text = (help_texts or {}).get(row.field, row.help)
        text = f"{help_text} (default: {row.none_text if default is None else default})".replace("%", "%%")
        if row.kind == CHOICE:
            parser.add_argument(row.option, dest=row.field, type=row.parse, choices=row.choices, help=text)
        else:
            parser.add_argument(row.option, dest=row.field, type=argument_type(row.parse), nargs=row.nargs,
                                metavar=row.metavar, help=text)


def given_settings(args):
    """The value of every given setting option by field."""
    given = {}
    for row in SETTING_OPTIONS:
        value = getattr(args, row.field, None)  # a 'field' command has only some of the options
        if value is not None:
            given[row.field] = tuple(value) if row.nargs is not None else value
    return given


def evaluate_settings(args):
    """Settings of the preset with every given option applied; UsageError for options that do not fit the model."""
    given = given_settings(args)
    settings = dataclasses.replace(preset_settings(args.preset), **given)
    if settings.model != "log-distance":
        options = [row.option for row in SETTING_OPTIONS if row.field in LOG_DISTANCE_FIELDS and row.field in given]
        if options:
            verb = "applies" if len(options) == 1 else "apply"
            raise UsageError(f"{', '.join(options)} {verb} only to --model log-distance")
    return settings
