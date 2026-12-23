"""The route of a walk at a real site: numbered checkpoints that the person walks to in a straight line, one after the
other, and where they press a button. The receiver shows them; its recording names them by their numbers.

The checkpoints are given one by one (:func:`make_route`) or are the ends of the parallel lines of a refresh walk
(:func:`make_lines`). The route is a CSV file for the receiver. Its coordinates are rounded like those of the plan; what
is checked here is what stands in the file.
"""
import dataclasses
import itertools
import math
from dataclasses import dataclass

import numpy as np

from lorasim.device_map import MIN_REFRESH_UPDATES
from lorasim.export import _write_lines
from lorasim.recordings import _cells, _level, _whole, read_recording
from lorasim.reports import updates_text
from lorasim.sites import _metres
from lorasim.walks import MAX_REFRESH_S, refresh_route

ROUTE_HEADER = "point,x_m,y_m"
MAX_POINTS = 999
MIN_STEP_M = 1.0  # between two checkpoints that follow each other
WALKING_SPEED_MPS = 1.0  # for the time the walk takes
MAX_WALK_MS = 86_400_000  # 24 hours, the longest walk in a recording


@dataclass(frozen=True)
class Route:
    """The checkpoints in walking order; number n is row n - 1."""

    points: np.ndarray  # (n, 2) m
    refresh_warnings: tuple = ()  # what keeps the lines of a refresh walk from correcting a map

    @property
    def length_m(self):
        return float(np.hypot(*np.diff(self.points, axis=0).T).sum())

    @property
    def walking_time_s(self):
        """Without pauses."""
        return self.length_m / WALKING_SPEED_MPS

    @property
    def warnings(self):
        too_long = 1000.0 * self.walking_time_s > MAX_WALK_MS
        return [*self.refresh_warnings, *([
            f"the walk takes about {self.walking_time_s / 3600:.0f} hours, but a recording ends after "
            f"{MAX_WALK_MS / 3_600_000:g} hours"] if too_long else [])]


def make_route(site, points):
    """The :class:`Route` through ``points``, pairs of m, at the ``site``; ValueError if they do not make one."""
    if not 2 <= len(points) <= MAX_POINTS:
        raise ValueError(f"a route has 2 to {MAX_POINTS} checkpoints, got {len(points)}")
    points = np.array([[round(float(x), 3), round(float(y), 3)] for x, y in points]) + 0.0  # no -0.0
    for number, (x, y) in enumerate(points, start=1):
        if not (0.0 <= x <= site.largest_xy[0] and 0.0 <= y <= site.largest_xy[1]):
            raise ValueError(f"checkpoint {number} at {_metres(x)},{_metres(y)} is outside the area of "
                             f"{site.settings.width_m:g} m x {site.settings.height_m:g} m")
    for number, (here, there) in enumerate(itertools.pairwise(points), start=1):
        step = round(math.dist(here, there), 6)  # rounded, so that 10.1 - 9.1 is 1
        if step < MIN_STEP_M:
            raise ValueError(f"checkpoints {number} and {number + 1} are {step:.3g} m apart, less than "
                             f"{MIN_STEP_M:g} m")
    return Route(points)


def make_lines(site, gap_m):
    """The :class:`Route` of a refresh walk: lines parallel to the x axis at most ``gap_m`` apart, walked in alternate
    directions. Its warnings tell when it gives too few updates, at 1 m/s and without pauses, to correct a map.
    ValueError if it takes too long or does not make a route."""
    if not gap_m > 0:
        raise ValueError(f"the distance of the lines must be greater than 0, got {gap_m:g}")
    try:
        corners = refresh_route(dataclasses.replace(site.settings, refresh_gap_m=gap_m))
    except ValueError:
        raise ValueError(f"a walk along lines {gap_m:g} m apart would take longer than {MAX_REFRESH_S / 3600:g} hours; "
                         "use a larger distance or give the checkpoints one by one") from None
    route = make_route(site, np.transpose(corners))
    updates = math.floor(1000.0 * route.walking_time_s / (site.frames_per_update * site.period_ms))
    if updates >= MIN_REFRESH_UPDATES:
        return route
    return dataclasses.replace(route, refresh_warnings=(
        f"this walk gives only {updates_text(updates)} at {WALKING_SPEED_MPS:g} m/s, but a refresh walk needs "
        f"{MIN_REFRESH_UPDATES} to correct a map; use a smaller distance of the lines",))


def save_route(site, route, path):
    """Write the route for the receiver to ``path``; an existing file is overwritten."""
    _write_lines(path, ["#lorasim-route,1", f"#site,{site.id}", ROUTE_HEADER,
                        *(f"{n},{_metres(x)},{_metres(y)}" for n, (x, y) in enumerate(route.points, start=1))])


def read_route(path, site):
    """The :class:`Route` in the file at ``path``. Nothing in it is left out: ValueError, naming the file, for anything
    that is not right."""
    lines, cut = read_recording(path, "route", site)
    if cut:
        raise ValueError(f"the route {str(path)!r} was cut: its last line has no line end")
    if not lines or lines[0][1] != ROUTE_HEADER.encode("ascii"):
        raise ValueError(f"the route {str(path)!r} has an incomplete header: the line {ROUTE_HEADER!r} is missing "
                         "below the site id")
    points = []
    for expected, (number, line) in enumerate(lines[1:], start=1):
        try:
            fields = _cells(line, 3)
            if _whole(fields[0], "point", 1, MAX_POINTS) != expected:
                raise ValueError(f"checkpoint {int(fields[0])} where {expected} should be")
            points.append([_level(field, name, 0, largest) for field, name, largest in
                           zip(fields[1:], ("x_m", "y_m"), site.largest_xy, strict=True)])
        except ValueError as exc:
            raise ValueError(f"the route {str(path)!r}, line {number}: {exc}") from None
    try:
        return make_route(site, points)
    except ValueError as exc:
        raise ValueError(f"the route {str(path)!r}: {exc}") from None
