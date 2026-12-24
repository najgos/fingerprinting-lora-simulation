"""The site of a real scan: its description, its file, and the plan the receiver follows.

A site is a name, the area, the stations and the radio (the groups "Area and stations" and "Radio" of
``lorasim.options``) and the frames per station and body direction. Its nodes are the points of
``lorasim.simulation.make_grid`` numbered from 1 in walking order: line by line, every other line backwards.

The site id stands in every file of the receiver, so that files of different sites cannot be mixed. It depends on what
the recordings depend on: the name, the area, the radio line of the plan and the nodes. The station positions and the
number of frames do not count, so correcting them keeps the scan usable.

The site file is JSON, read and written only by this program. The plan is a CSV file for the receiver.
"""
import functools
import hashlib
import json
import math
import re
from dataclasses import dataclass

import numpy as np

from lorasim._checks import check_count
from lorasim.export import _write_lines
from lorasim.options import SETTING_OPTIONS
from lorasim.radio import channel_frequency_mhz
from lorasim.reports import MODEL_ERRORS, os_error_text
from lorasim.simulation import Settings, _check_settings, _station_positions, make_grid
from lorasim.walks import update_timing

DIRECTIONS = 4  # body directions per node: facing +x, +y, -x, -y
MAX_FRAMES = 1000  # per station and direction
MIN_PAYLOAD_BYTES = 10  # the radio frame: site id, station number, cycle counter, battery
SITE_GROUPS = ("Area and stations", "Radio")
SITE_FIELDS = tuple(row.field for row in SETTING_OPTIONS if row.group in SITE_GROUPS)
DEFAULT_SPACING_M = 10.0  # coarser than the simulator's 5 m: a real scan at that spacing takes about 10 h
DEFAULT_FRAMES = 5

_KIND, _VERSION = "lorasim-site", 1
_NAME = re.compile(r"(?! )[A-Za-z0-9 _-]{1,40}(?<! )")


@dataclass(frozen=True)
class Site:
    """One site; ValueError for a value that is not allowed. Of ``settings`` only ``SITE_FIELDS`` count."""

    name: str
    settings: Settings
    frames_per_direction: int = DEFAULT_FRAMES

    def __post_init__(self):
        if not isinstance(self.name, str) or not _NAME.fullmatch(self.name):
            raise ValueError("the name of the site must have 1 to 40 of the characters A-Z a-z 0-9 space - _ and no "
                             f"space at either end, got {self.name!r}")
        check_count(self.frames_per_direction, "the number of frames per direction", 1, MAX_FRAMES)
        s = self.settings
        _check_settings(s)
        if s.payload_bytes < MIN_PAYLOAD_BYTES:
            raise ValueError(f"payload_bytes must be at least {MIN_PAYLOAD_BYTES}, the size of the radio frame, got "
                             f"{s.payload_bytes}")
        channel_frequency_mhz(s.sub_band, s.bw_khz)  # refuses a channel wider than the sub-band
        _ = self.nodes  # refuses too many
        if not (math.isfinite(1000.0 * self.frame_s) and math.isfinite(self.measuring_time_s)):
            raise ValueError("the time between two frames of one station is too large to compute; gap_ms "
                             f"{float(s.gap_ms):g} is too long")

    @functools.cached_property
    def nodes(self):
        """The nodes in walking order, (n, 2) in m; node number i is row i - 1."""
        s = self.settings
        x, y = make_grid(s.width_m, s.height_m, s.spacing_m)
        lines = np.stack([x, y], axis=1).reshape(-1, int(np.count_nonzero(y == y[0])), 2)
        lines[1::2] = lines[1::2, ::-1].copy()
        return lines.reshape(-1, 2)

    @property
    def stations(self):
        """The four (x, y) station positions in m."""
        return _station_positions(self.settings)

    @functools.cached_property
    def largest_xy(self):
        """The largest x and y in m in the files of the receiver. They can lie a little outside the area: the plan has
        it rounded like every coordinate, the map as 32-bit floats."""
        sizes = (float(self.settings.width_m), float(self.settings.height_m))
        return tuple(max(size, round(size, 3), round(float(np.float32(size)), 3)) for size in sizes)

    @property
    def frame_s(self):
        """Seconds between two frames of one station."""
        return update_timing(self.settings)[0]

    @property
    def frames_per_update(self):
        """Frames of a station averaged in one update of a walk."""
        return update_timing(self.settings)[1]

    @property
    def period_ms(self):
        """:attr:`frame_s` in whole ms, rounded up, as in the files of the receiver."""
        return math.ceil(round(self.frame_s * 1000, 6))  # rounded first, so that 412.0000000001 stays 412

    @property
    def frequency_hz(self):
        return round(channel_frequency_mhz(self.settings.sub_band, self.settings.bw_khz) * 1e6)

    @property
    def measuring_time_s(self):
        """Seconds of measuring at all nodes in all directions, without walking and turning."""
        return len(self.nodes) * DIRECTIONS * self.frames_per_direction * self.frame_s

    @functools.cached_property
    def id(self):
        """The site id, 8 lowercase hex digits."""
        text = "\n".join((*self._name_and_area(), self._radio_line(), *self._node_lines()))
        return hashlib.sha256(text.encode("ascii")).hexdigest()[:8]

    def _name_and_area(self):
        return f"#name,{self.name}", f"#area,{_metres(self.settings.width_m)},{_metres(self.settings.height_m)}"

    def _radio_line(self):
        s = self.settings
        return f"#radio,{self.frequency_hz},{int(s.sf)},{int(s.bw_khz) * 1000},{_decimal(s.tx_dbm)},{s.payload_bytes}"

    def _node_lines(self):
        return [f"{i},{_metres(x)},{_metres(y)}" for i, (x, y) in enumerate(self.nodes, start=1)]

    def plan_lines(self):
        """The lines of the plan for the receiver."""
        return ["#lorasim-plan,1", f"#site,{self.id}", *self._name_and_area(),
                *(f"#station,{i},{_metres(x)},{_metres(y)}" for i, (x, y) in enumerate(self.stations, start=1)),
                self._radio_line(), f"#period,{self.period_ms}", f"#frames,{self.frames_per_direction}",
                "node,x_m,y_m", *self._node_lines()]


def _decimal(value):
    """The digits of ``repr(float(value))``, but never with an exponent: 0.00001, not 1e-05."""
    return np.format_float_positional(float(value), trim="0")


def _metres(value):
    return _decimal(round(float(value), 3) + 0.0)  # + 0.0 turns -0.0 into 0.0


def save_plan(site, path):
    """Write the plan for the receiver to ``path``; an existing file is overwritten."""
    _write_lines(path, site.plan_lines())


def save_site(site, path):
    """Write the site file to ``path``; ``FileExistsError`` if there already is one."""
    content = {"kind": _KIND, "version": _VERSION, "name": site.name,
               "frames_per_direction": site.frames_per_direction,
               "settings": {name: getattr(site.settings, name) for name in SITE_FIELDS}}
    text = json.dumps(content, indent=2, allow_nan=False) + "\n"
    with open(path, "x", encoding="utf-8", newline="\n") as fh:
        fh.write(text)


def read_site(path):
    """The :class:`Site` of a site file; ValueError naming the file if it cannot be read or is none."""
    shown = repr(str(path))
    try:
        with open(path, encoding="utf-8-sig") as fh:  # some editors put a byte order mark at the start
            content = json.load(fh)
    except OSError as exc:
        raise ValueError(f"cannot read the site file {shown}: {os_error_text(exc)}") from None
    except (ValueError, RecursionError):
        content = None
    if not isinstance(content, dict) or content.get("kind") != _KIND:
        raise ValueError(f"{shown} is not a site file; describing a new site makes one")
    if content.get("version") != _VERSION:
        raise ValueError(f"the site file {shown} has another version than {_VERSION}, the one this program reads")
    values = content.get("settings")
    if not isinstance(values, dict) or set(values) != set(SITE_FIELDS):
        raise ValueError(f"the site file {shown} is damaged: its settings are not complete")
    try:
        return Site(content.get("name"), Settings(**values), content.get("frames_per_direction"))
    except (*MODEL_ERRORS, TypeError) as exc:
        raise ValueError(f"the site file {shown} is damaged: {exc}") from None
