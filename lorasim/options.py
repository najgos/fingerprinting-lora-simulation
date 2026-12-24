"""The table of the settings: for every ``Settings`` field its command-line option, its kind, its panel label and
group, and the text parsers the terminal and the window share.

No user interface here (no Qt, no argparse): ``lorasim.arguments`` builds the command-line options from the table
and ``lorasim.window`` builds the panel from it. A new setting needs its ``Settings`` field, its ``DEFAULT_SOURCES``
entry and one row in ``SETTING_OPTIONS``; a float, int or choice row needs nothing else.

Kinds:
- ``FLOAT``: a number; the option reads it with ``parse_number``, the panel shows a number input.
- ``INT``: a whole number; the option reads it with ``parse`` (``parse_count`` unless the row says otherwise).
- ``CHOICE``: one of ``choices`` (str or int values); the panel shows them as texts in a list.
- ``TEXT``: a value typed as text; ``parse`` reads one command-line value (``nargs`` of them make the value),
  ``read`` the whole text of the panel input (``ValueError`` naming the setting), ``show`` gives that text.

Every parser raises ``ValueError`` with an English message for text it cannot read.
"""
import dataclasses
import math
import re
from collections.abc import Callable
from dataclasses import dataclass

from lorasim.localization import METHODS
from lorasim.propagation import GROUND_WATER, MODELS
from lorasim.radio import BANDWIDTHS_KHZ, SPREADING_FACTORS, SUB_BANDS
from lorasim.simulation import MAX_PAYLOAD_BYTES

FLOAT, INT, CHOICE, TEXT = "float", "int", "choice", "text"

# The settings only the log-distance model uses.
LOG_DISTANCE_FIELDS = ("d0_m", "pl0_db", "n")


# --- parsers of one command-line value ------------------------------------------------------------------------


def parse_number(text):
    """A finite float from ``text``."""
    try:
        value = float(text)
    except ValueError:
        raise ValueError(f"not a number: {text!r}") from None
    if not math.isfinite(value):
        raise ValueError(f"must be a finite number, got {text!r}")
    return value


def parse_count(text):
    """A whole number from ``text``."""
    try:
        return int(text)
    except ValueError:
        raise ValueError(f"must be a whole number, got {text!r}") from None


def parse_payload(text):
    """A payload in whole bytes, 0 to ``MAX_PAYLOAD_BYTES``."""
    try:
        value = int(text)
    except ValueError:
        raise ValueError(f"must be a whole number of bytes, got {text!r}") from None
    if not 0 <= value <= MAX_PAYLOAD_BYTES:
        raise ValueError(f"must be between 0 and {MAX_PAYLOAD_BYTES} bytes, got {text!r}")
    return value


def parse_station(text):
    """The position ``"x,y"`` of a station in m, as a tuple of two floats."""
    parts = text.split(",")
    if len(parts) != 2:
        raise ValueError(f"a station must be X,Y in m, got {text!r}")
    return parse_number(parts[0]), parse_number(parts[1])


def parse_checkpoint(text):
    """The position ``"x,y"`` of a checkpoint in m, as a tuple of two floats."""
    try:
        return parse_station(text)
    except ValueError as exc:
        raise ValueError(f"a checkpoint {str(exc).removeprefix('a station ')}") from None


def parse_k_factor(text):
    """A K-factor: a number in dB, ``"rayleigh"`` or ``"none"``."""
    if text in ("rayleigh", "none"):
        return text
    try:
        return parse_number(text)
    except ValueError:
        raise ValueError(f"must be a K-factor in dB, 'rayleigh' or 'none', got {text!r}") from None


# --- the texts of the panel's text inputs ----------------------------------------------------------------------


def number_text(value):
    """The shortest text that ``float()`` reads back as ``value``, without a trailing '.0'."""
    text = repr(float(value))
    return text[:-2] if text.endswith(".0") else text


def read_stations(text):
    """Stations from ``"x,y x,y x,y x,y"``: ``None`` when empty, else a tuple of four ``(x, y)`` float tuples."""
    text = re.sub(r"\s*,\s*", ",", text.replace("(", " ").replace(")", " ").strip())
    if not text:
        return None
    parts = text.split()
    if len(parts) != 4:
        raise ValueError(f"stations: give 4 positions as 'x,y x,y x,y x,y' in m, got {len(parts)}")
    try:
        return tuple(parse_station(part) for part in parts)
    except ValueError as exc:
        raise ValueError(f"stations: {exc}") from None


def stations_text(value):
    """The text of ``read_stations`` for the stations ``value``."""
    return "" if value is None else " ".join(f"{number_text(x)},{number_text(y)}" for x, y in value)


def read_pl0(text):
    """The loss at d0: ``None`` (free-space loss at d0) when empty, else a finite float."""
    text = text.strip()
    if not text:
        return None
    try:
        return parse_number(text)
    except ValueError as exc:
        raise ValueError(f"loss at d0: {exc}") from None


def pl0_text(value):
    """The text of ``read_pl0`` for ``value``."""
    return "" if value is None else number_text(value)


def read_k_factor(text):
    """The K-factor typed into the panel (spaces around it are ignored)."""
    try:
        return parse_k_factor(text.strip())
    except ValueError as exc:
        raise ValueError(f"K-factor: {exc}") from None


def k_factor_text(value):
    """The text of ``read_k_factor`` for ``value``."""
    return value if isinstance(value, str) else number_text(value)


# --- the table ---------------------------------------------------------------------------------------------------


@dataclass(frozen=True)
class SettingOption:
    """One ``Settings`` field: how the terminal and the window take it."""

    field: str  # the Settings field
    option: str  # its command-line option
    kind: str  # FLOAT, INT, CHOICE or TEXT
    label: str  # the panel's label, with the unit
    help: str  # what it means: the option's help and the start of the panel's tooltip
    parse: Callable  # one command-line value -> the field's value; ValueError (CHOICE: int or str)
    metavar: str | None = None  # the option's metavar (not CHOICE)
    choices: tuple = ()  # CHOICE: the values, in the panel's order
    nargs: int | None = None  # TEXT: command-line values that make the value (their tuple), None for one
    read: Callable | None = None  # TEXT: the panel's text -> the value; ValueError naming the setting
    show: Callable | None = None  # TEXT: the value -> the panel's text
    none_text: str | None = None  # what a default of None means, for the help and the tooltip
    placeholder: str = ""  # TEXT: shown in the empty panel input
    panel_note: str = ""  # added to ``help`` in the panel's tooltip
    group: str = ""  # the panel's group title (set by the table)


def _float(field, option, metavar, label, help):
    return SettingOption(field, option, FLOAT, label, help, parse_number, metavar=metavar)


def _int(field, option, metavar, label, help, parse=parse_count):
    return SettingOption(field, option, INT, label, help, parse, metavar=metavar)


def _choice(field, option, choices, label, help):
    return SettingOption(field, option, CHOICE, label, help, type(choices[0]), choices=tuple(choices))


def _text(field, option, metavar, label, help, parse, read, show, **more):
    return SettingOption(field, option, TEXT, label, help, parse, metavar=metavar, read=read, show=show, **more)


def _groups(*groups):
    return tuple(dataclasses.replace(row, group=title) for title, rows in groups for row in rows)


# Every Settings field exactly once, in the panel's order (also the order of the command-line help).
SETTING_OPTIONS = _groups(
    ("Area and stations", (
        _float("width_m", "--width", "M", "Width (m)", "area width in m"),
        _float("height_m", "--height", "M", "Height (m)", "area height in m"),
        _float("spacing_m", "--spacing", "M", "Grid spacing (m)", "requested grid spacing in m"),
        _text("stations", "--stations", "X,Y", "Stations s1-s4 (x,y in m)", "positions of s1..s4 in m",
              parse_station, read_stations, stations_text, nargs=4,
              none_text="the corners (0,0) (width,0) (0,height) (width,height)", placeholder="empty = the corners",
              panel_note=" as 'x,y x,y x,y x,y'; empty = the corners (0,0) (width,0) (0,height) (width,height)"),
        _float("h_station_m", "--h-station", "M", "Station antenna height (m)", "station antenna height in m"),
        _float("h_receiver_m", "--h-receiver", "M", "Receiver antenna height (m)", "receiver antenna height in m"),
    )),
    ("Radio", (
        _choice("sub_band", "--sub-band", tuple(SUB_BANDS), "Sub-band (MHz)", "sub-band in MHz"),
        _choice("sf", "--sf", SPREADING_FACTORS, "Spreading factor (SF)", "spreading factor"),
        _choice("bw_khz", "--bw", BANDWIDTHS_KHZ, "Bandwidth (kHz)", "bandwidth in kHz"),
        _float("tx_dbm", "--tx", "DBM", "Tx power (dBm)", "transmit power in dBm"),
        _float("gain_dbi", "--gain", "DBI", "Antenna gain (dBi)",
               "antenna gain in dBi, the same at the station and the receiver"),
        _int("payload_bytes", "--payload", "BYTES", "Payload (bytes)", "payload in bytes, 0-255", parse_payload),
        _float("gap_ms", "--gap", "MS", "Gap after a frame (ms)", "gap after each frame in ms"),
        _float("noise_figure_db", "--nf", "DB", "Noise figure (dB)", "receiver noise figure in dB"),
    )),
    ("Path loss", (
        _choice("model", "--model", MODELS, "Model", "path loss model"),
        _choice("ground", "--ground", tuple(GROUND_WATER), "Ground (two-ray only)",
                "silty loam: dry (7 %), moist (30 %), wet (50 %) water"),
        _float("d0_m", "--d0", "M", "Reference distance d0 (m)", "log-distance only: reference distance in m"),
        _text("pl0_db", "--pl0", "DB", "Loss at d0 (dB)", "log-distance only: loss at d0 in dB",
              parse_number, read_pl0, pl0_text, none_text="free-space loss at d0",
              placeholder="empty = free-space loss at d0", panel_note="; empty = free-space loss at d0"),
        _float("n", "--n", "N", "Exponent n", "log-distance only: path loss exponent"),
    )),
    ("Shadowing", (
        _float("sigma_db", "--sigma", "DB", "Standard deviation (dB)", "shadowing standard deviation in dB"),
        _float("correlation_distance_m", "--dc", "M", "Correlation distance (m)",
               "shadowing correlation distance in m"),
        _float("rho", "--rho", "RHO", "Correlation between stations (0-1)",
               "shadowing correlation between stations, 0-1"),
    )),
    ("Multipath and frame noise", (
        _text("k_factor", "--k-factor", "K", "Ricean K (dB, rayleigh or none)",
              "Ricean K-factor in dB, 'rayleigh' or 'none'", parse_k_factor, read_k_factor, k_factor_text),
        _float("frame_share", "--frame-share", "S", "Share new in every frame (0-1)",
               "share of the multipath power new in every frame, 0-1"),
        _float("frame_noise_db", "--frame-noise", "DB", "Frame noise std. dev. (dB)",
               "frame noise standard deviation in dB"),
    )),
    ("Frames and receiver positions", (
        _int("scan_frames", "--scan-frames", "N", "Scan frames per station", "scan frames per station"),
        _int("loc_frames", "--loc-frames", "N", "Localization frames per station", "localization frames per station"),
        _int("scan_positions", "--scan-positions", "N", "Positions per grid node", "receiver positions per grid node"),
        _int("loc_positions", "--loc-positions", "N", "Positions per test point", "receiver positions per test point"),
    )),
    ("Evaluation", (
        _int("test_points", "--test-points", "N", "Test points", "random test points"),
        _choice("method", "--method", METHODS, "Method", "localization method"),
        _int("k", "--k", "K", "Neighbours k (WkNN)", "neighbours of WkNN (NN needs a map of at least k nodes)"),
        _int("seed", "--seed", "SEED", "Seed", "seed of the random numbers"),
    )),
    ("Real-world effects", (
        _float("time_sigma_db", "--time-sigma", "DB", "Change over time std. dev. (dB)",
               "standard deviation of the change over time between the scan and the localization in dB, 0 = off"),
        _float("body_loss_db", "--body-loss", "DB", "Body loss (dB)",
               "body loss for a station straight behind the person in dB, 0 = off"),
        _float("rssi_offset_db", "--rssi-offset", "DB", "Receiver RSSI offset (dB)",
               "offset added to every RSSI the localization receiver reports in dB, any sign, 0 = off"),
        _float("walk_speed_mps", "--walk-speed", "M/S", "Walking speed (m/s)",
               "walking speed between grid nodes in m/s, 0 = walking not counted"),
        _float("setup_s", "--setup", "S", "Set-up time per node (s)", "set-up time per grid node in s, 0 = off"),
        _float("frame_correlation", "--frame-correlation", "R", "Frame correlation (0-1)",
               "correlation of the per-frame noise and multipath between consecutive frames, 0-1, 0 = off"),
    )),
    ("Tracking a walking person", (
        _float("drift_sigma_db", "--drift-sigma", "DB", "Change after refresh std. dev. (dB)",
               "tracking only: standard deviation of the change over time after the refresh walk in dB, 0 = off"),
        _float("facing_spread_deg", "--facing-spread", "DEG", "Body turn std. dev. (degrees)",
               "tracking only: standard deviation of the constant angle between a walk's direction and the body in "
               "degrees, 0 = off"),
        _float("refresh_gap_m", "--refresh-gap", "M", "Refresh walk line gap (m)",
               "tracking only: largest distance in m between the lines of the refresh walk (before the tracking a "
               "person walks once along known lines, which corrects the map), 0 = no refresh walk"),
        _int("track_walks", "--track-walks", "N", "Walks", "tracking only: simulated walks, 1-50"),
        _float("track_minutes", "--track-minutes", "MIN", "Length of a walk (min)",
               "tracking only: length of a walk in minutes, at most 60"),
        _float("track_delay_s", "--track-delay", "S", "Delay of the second result (s)",
               "tracking only: delay of the second, more accurate position in s, 0-600"),
    )),
)

OPTIONS_BY_FIELD = {row.field: row for row in SETTING_OPTIONS}

# A setting named in a message of the model. Names that are also English words ("seed", "model", "n") count only where
# a refusal starts with them, and none counts in a text of the user, which is found first to skip it:
# in the quotes that repr() gives it.
_USER_TEXT = r"""\b(?:got|site) (?:'(?:[^'\\]|\\.)*'|"(?:[^"\\]|\\.)*")"""
_NAMED_SETTING = re.compile("|".join((_USER_TEXT, *(
    rf"\b{row.field}\b" if "_" in row.field else rf"^{row.field}(?= must )" for row in SETTING_OPTIONS))))


def name_settings(message, names):
    """``message`` of the model with every ``Settings`` field in it called as the user knows it: ``names`` gives the
    panel's label or the command-line option by field; a field it lacks keeps its name. A label among the words of a
    sentence stands in quotation marks, because it has several words itself."""
    def name(found):
        field = found.group()
        text = names.get(field, field)
        among_words = message[:found.start()].endswith(" ")
        return f"'{text}'" if among_words and text != field and not text.startswith("--") else text

    return _NAMED_SETTING.sub(name, message)
