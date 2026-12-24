"""Figures of a real site, as matplotlib ``Figure`` objects like those of ``lorasim.figures``: the site, its scan, the
map of the receiver and a recorded walk.

Every function draws two versions. Without ``size_px`` it is the picture for a file, whose size follows the shape of the
site, with a title that says everything. With ``size_px``, the width and height in pixels, it is the picture for the
window: a title of one line, and plots as large as they can be, also after the window has resized the figure
(``lorasim.figure_layout``). The walk and the site are arranged in the same way in both.
"""
import functools
import math
from types import SimpleNamespace
from typing import NamedTuple

import numpy as np
from matplotlib.colors import ListedColormap
from matplotlib.figure import Figure
from matplotlib.lines import Line2D
from matplotlib.patches import Patch, Rectangle
from matplotlib.patheffects import withStroke

from lorasim.figure_layout import (
    CanvasLayout,
    Label,
    Legend,
    Title,
    WrappedTitle,
    add_label,
    arrange_map,
    arrange_panels,
    arrange_plots,
    place_labels,
    text_scale,
    wrapped_title,
)
from lorasim.figures import (
    MARK_SIZES,
    PATH_LEGEND,
    RING_WIDTHS,
    SAVE_DPI,
    STATION_COLOUR,
    TRACK_MAIN,
    draw_arrows,
    draw_over_time,
    draw_paths,
    draw_station_map,
    draw_time_bars,
    fit_panels,
    fitted_figure,
    grid_shape,
    map_limits,
    mark_scale,
    path_entries,
    path_look,
    prepare_map,
    rssi_scale,
    size_arrows,
    smoothed,
    station_maps,
    thinner,
)
from lorasim.reports import duration_text, nodes_text, why_no_error
from lorasim.tracking import SKIPPED_S

# What a map has where it has no value, and the mark of a node with too few directions.
HATCH = {"facecolor": "white", "edgecolor": "#a8a8a8", "hatch": "///", "linewidth": 0}
NO_FRAME_COLOUR = "#c9c9c9"
PARTIAL_COLOUR = "black"
SCAN_TOP_IN = 1.0  # the two-line title and the legend
# On a panel with a shorter side than this the marks get smaller; that of the station stays large enough to be found.
FULL_PANEL_IN, MIN_PANEL_SCALE, MIN_STATION_SCALE = 2.0, 0.5, 0.85

# Room in inches around the map of a file for its labels and the legend, with the time bars if there are any, beside
# and below; how high the title is.
SITE_EXTRA_IN, SITE_TOP_IN = ((0.85 + 1.9, 0.75), (0.85, 0.75 + 0.6)), 0.5
WALK_EXTRA_IN, WALK_TOP_IN = ((0.85 + 1.8, 0.75), (0.85, 0.75 + 1.7)), 0.95

ROUTE_COLOURS = {"refresh": TRACK_MAIN["later"], "route": TRACK_MAIN["now"]}
NODE_COLOUR, NODE_ARROW_COLOUR = "#8a8a8a", "#5f5f5f"
MAX_NODE_NUMBERS = 40  # tried on the map
# Kept free on a canvas between a number and its neighbour at the side, in font sizes: about the width of a digit, so
# that two numbers do not read as one, and more around the number of a node, which looks like that of a checkpoint.
NUMBER_SPACE, NODE_NUMBER_SPACE = (0.6, 0.0), (2.0, 0.5)
SAME_PLACE_PT = 3.0  # two checkpoints nearer to each other than this look like one, too close for a number each
ROUTE_LINES = 25  # a route longer than this many times the longer side of the area gets a thinner line

# The routes of a walk have the names of the paths of a tracked walk.
WALK_LABELS = {"true": "known route", "now": "live", "later": "corrected"}
WALK_COLOURS = {"live": TRACK_MAIN["now"], "corrected": TRACK_MAIN["later"]}  # of the errors
WALK_NAMES = {"live": "live route", "corrected": "corrected route"}
WALK_MOVING_MPS = 0.3  # a live or corrected route slower than this gets no arrow: the person may stand
MAX_STEPS = 3000  # shades of a route on the map; of 24 hours the drawing would otherwise take seconds
INNER_SQUARE = 0.55  # the size of the square inside the ring where a route ends at its start
WALK_DOTS = 400  # updates up to which the error of the live route gets a dot for every one
MAX_CHECKPOINT_NAMES = 40  # numbered on the map; of more only every second, third, ...
CHECKPOINT_TICKS = 40  # over time: those nearer to the one before than this part of the walk have no number


def _figure(size_px):
    return Figure(figsize=(size_px[0] / SAVE_DPI, size_px[1] / SAVE_DPI), dpi=SAVE_DPI)


def _map_figure(limits, extras_in, top_in, size_px):
    """The figure for one map with these ``limits``, for a file as large as the shape of the map asks for."""
    if size_px is not None:
        return _figure(size_px)
    (left, right), (bottom, top) = limits
    aspect = (right - left) / (top - bottom)
    fits = {extra: fit_panels(aspect, 1, 1, extra, top_in) for extra in extras_in}
    extra = max(fits, key=lambda one: fits[one][0])
    return fitted_figure(1, 1, fits[extra], extra, top_in)


# --- the site --------------------------------------------------------------------------------------------------------

def figure_site(site, refresh_route=None, route=None, size_px=None):
    """The plan of a :class:`~lorasim.sites.Site`: the area, the stations with their names, the nodes in walking order,
    and the routes given (:class:`~lorasim.routes.Route`) with their numbered checkpoints."""
    s, stations = site.settings, np.asarray(site.stations, dtype=float)
    limits = map_limits(stations, (s.width_m, s.height_m))
    fig = _map_figure(limits, SITE_EXTRA_IN, SITE_TOP_IN, size_px)
    ax = fig.add_subplot()
    prepare_map(ax, *limits)
    entries = {"area": ax.add_patch(Rectangle((0, 0), s.width_m, s.height_m, facecolor="none", edgecolor="#404040",
                                              linewidth=1.2, zorder=1))}
    nodes, = ax.plot(*site.nodes.T, color=NODE_COLOUR, linewidth=0.8, marker="o", markersize=4, zorder=2,
                     clip_on=False)
    entries["nodes in scan order"] = _handle(nodes)
    triangles, = ax.plot(*stations.T, linestyle="none", marker="^", markersize=11, color=STATION_COLOUR,
                         markeredgecolor="black", zorder=6, clip_on=False)
    halo = {"path_effects": [withStroke(linewidth=2.5, foreground="white")]}
    on_canvas = {} if size_px is None else {"among": stations, "needed": True}
    names = [add_label(ax, f"s{i}", place, 11, fontweight="bold", **on_canvas, **halo)
             for i, place in enumerate(stations, start=1)]
    routes = [("refresh", "refresh route", refresh_route), ("route", "route", route)]
    checkpoints = [given.points for *_, given in routes if given is not None]
    # Given to the numbers on a canvas only.
    checkpoints = np.concatenate(checkpoints) if checkpoints and size_px is not None else None
    lines, numbers = {}, []
    for name, text, given in routes:
        if given is None:
            continue
        thin = min(1.0, max(0.4, math.sqrt(ROUTE_LINES * max(s.width_m, s.height_m) / given.length_m)))
        line, = ax.plot(*given.points.T, color=ROUTE_COLOURS[name], linewidth=2.6 * thin, marker="o",
                        markersize=7 * thin, markerfacecolor="white", markeredgewidth=1.6 * thin,
                        zorder=3 + len(lines), gid=name, clip_on=False)
        lines[name] = line
        entries[text] = _handle(line)
        numbers.append(_checkpoint_labels(ax, enumerate(given.points.tolist(), start=1), 10, checkpoints,
                                          color=ROUTE_COLOURS[name], **halo))
    entries["stations"] = _handle(triangles)
    rest = [label for some in numbers for label in some.others]
    rest += _node_labels(ax, site, checkpoints, color=NODE_ARROW_COLOUR, **halo)
    spacing_m = np.hypot(*(site.nodes[1] - site.nodes[0]))
    full_sizes = {line: (line.get_linewidth(), line.get_markersize(), line.get_markeredgewidth())
                  for line in lines.values()}
    arrows, arrows_for = [], None

    def on_map(inch_m):
        nonlocal arrows_for
        scale = _map_mark_scale(limits, inch_m)
        triangles.set(markersize=11 * scale, markeredgewidth=scale)
        # The dots of a fine grid leave most of the line between them visible.
        nodes.set(markersize=min(4 * scale, 0.35 * spacing_m / inch_m * 72))
        for line, (width, size, edge) in full_sizes.items():
            line.set(linewidth=width * scale, markersize=size * scale, markeredgewidth=edge * scale)
        if arrows_for != inch_m:
            _remove(arrows)
            arrows[:] = draw_arrows(ax, site.nodes, np.ones(len(site.nodes) - 1, dtype=bool), 2 * inch_m, False)
            for arrow in arrows:
                arrow.set_zorder(2.5)
                arrow.arrow_patch.set_facecolor(NODE_ARROW_COLOUR)
            arrows_for = inch_m
        size_arrows(arrows, scale, False)
        marks = [(x, y, 6 * scale) for x, y in stations]
        ends = [label for some in numbers for label in some.ends_at(inch_m)]
        # On a canvas even before the names, but not at the cost of a name.
        if size_px is None or not place_labels(ax, [*ends, *names, *rest], marks):
            place_labels(ax, [*names, *ends, *rest], marks)

    title = Title(fig, site.name, f": {s.width_m:g} m x {s.height_m:g} m, {_nodes_count(len(site.nodes))}")
    legend = Legend(ax, entries, handlelength=2.0, handletextpad=0.5, columnspacing=0.9)
    fig.set_layout_engine(CanvasLayout(lambda fig: arrange_map(fig, ax, title, legend, [], on_map)))
    return fig


def _handle(line):
    """The handle of a ``line`` for a legend. Unlike the line it keeps its size, and a wide one does not stick out of
    the frame. Marks at some of the points only are left out."""
    handle = Line2D([], [])
    handle.update_from(line)
    handle.set_solid_capstyle("butt")
    if line.get_markevery() is not None:
        handle.set_marker("none")
    return handle


def _nodes_count(n):
    return f"{n} node{'s' if n != 1 else ''}"


def _map_mark_scale(limits, inch_m):
    return mark_scale(min(high - low for low, high in limits) / inch_m)


def _remove(artists):
    for artist in artists:
        artist.remove()
    artists.clear()


def _node_labels(ax, site, checkpoints, **look):
    """The numbers of the first and the last node and of those at the ends of the lines, as far as there is room. On a
    canvas, for which the places (n, 2) of the ``checkpoints`` are given if there are any, none that could be taken for
    theirs."""
    n = len(site.nodes)
    per_line = int(np.count_nonzero(site.nodes[:, 1] == site.nodes[0, 1]))
    ends = [i for first in range(0, n, per_line) for i in (first, first + per_line - 1)][1:-1]
    chosen = dict.fromkeys([0, n - 1, *ends[::math.ceil(len(ends) / MAX_NODE_NUMBERS) or 1]])
    if checkpoints is not None:
        chosen = [i for i in chosen if not (checkpoints == site.nodes[i]).all(axis=1).any()]
        look |= {"among": checkpoints, "space": NODE_NUMBER_SPACE}
    return [add_label(ax, str(i + 1), site.nodes[i], 8, _legs(site.nodes[max(i - 1, 0):i + 2], min(i, 1)), minor=True,
                      **look)
            for i in chosen]


class _Numbers(NamedTuple):
    """The labels of the checkpoints of a route. On a canvas the ends of all routes choose their places first."""

    ends: list  # the first two to choose: those of the first and the last checkpoint; none for a file
    together: Label | None  # of both, where they are too close for a number each; None when they are at one place
    others: list

    def ends_at(self, inch_m):
        """The labels to place for the ends on a map of so many metres per inch; what they do without is hidden."""
        if self.together is None:
            return self.ends
        first, last = (label.text for label in self.ends)
        joined = math.dist(first.xy, last.xy) / inch_m * 72 < SAME_PLACE_PT
        for text in (first, last) if joined else (self.together.text, self.together.instead.text):
            text.set_visible(False)
        return [self.together] if joined else self.ends


def _checkpoint_labels(ax, numbered, size, among=None, **look):
    """The :class:`_Numbers` of the checkpoints ``numbered``, pairs of a number and a place in walking order. Those at
    one place share a label, on the side where the route does not pass. ``among`` is given for a canvas, which may be
    too small for all: the places (n, 2) of all checkpoints on the map. A number that would not clearly belong to its
    own is left out."""
    numbered = list(numbered)
    numbers, legs = {}, {}
    places = np.array([place for _, place in numbered], dtype=float).reshape(-1, 2)
    for i, (number, place) in enumerate(numbered):
        there = numbers.setdefault(tuple(place), [])
        if number not in there:
            there.append(number)
        legs.setdefault(tuple(place), []).extend(_legs(places[max(i - 1, 0):i + 2], min(i, 1)))
    chosen = list(numbers)[::math.ceil(len(numbers) / MAX_CHECKPOINT_NAMES) or 1]

    def label(among, place, *more):
        """One at the ``place`` for the checkpoints there and at the ``more`` places."""
        there = sorted(number for one in (place, *more) for number in numbers[one])
        return write(among, there, place, *more)

    def write(among, there, place, *more):
        text = ", ".join(map(str, there[:3])) + (", ..." if len(there) > 3 else "")
        return add_label(ax, text, place, size, [leg for one in (place, *more) for leg in legs[one]], among=among,
                         **({} if among is None else {"space": NUMBER_SPACE}), **look)

    if among is None or not numbered:
        return _Numbers([], None, [label(None, place) for place in chosen])
    first, last = chosen[0], tuple(numbered[-1][1])
    labels = [label(among, place) for place in dict.fromkeys([first, last, *chosen])]
    together = None
    if first != last:
        others = among[(among != last).any(axis=1)]
        together = label(others, first, last)
        together.instead = write(others, [numbered[0][0]], first, last)
    return _Numbers(labels[:2], together, labels[2:])


def _legs(points, i):
    """The directions from ``points[i]`` to the others, as unit vectors."""
    steps = [other - points[i] for k, other in enumerate(points) if k != i]
    return [step / np.hypot(*step) for step in steps if step.any()]


# --- the scan and the map of the receiver -----------------------------------------------------------------------------

def figure_scan_rssi(site, scan, size_px=None):
    """The RSSI maps of a real scan (:class:`~lorasim.recordings.Scan` of a :class:`~lorasim.sites.Site`), one panel per
    station as in :func:`~lorasim.figures.figure_rssi`. Only received values are coloured and set the colour scale."""
    heard = scan.map_frames > 0
    rssi = np.where(heard, scan.map_rssi, np.nan)
    scale = rssi_scale(scan.map_rssi[heard]) if heard.any() else (-120.0, -20.0)
    return _figure_scan(site, scan, rssi, "RSSI: mean over the directions, per node and station (one colour scale, "
                        "1st-99th percentile)", "mean RSSI", ("RSSI (dBm)", *scale, "both"), size_px)


def figure_scan_coverage(site, scan, size_px=None):
    """The share of the frames sent during the measurements of a node that arrived, as
    :func:`~lorasim.figures.figure_coverage`."""
    share = 100.0 * scan.map_frames / scan.map_sent[:, None]
    return _figure_scan(site, scan, share, "Coverage: received share of the frames sent, per node and station",
                        "received share of the frames", ("received frames (%)", 0.0, 100.0, "neither"), size_px)


def _figure_scan(site, scan, values, title, short, colours, size_px):
    """:func:`_figure_maps` of ``values`` (measured nodes, 4), nan where a station was not received. The nodes without
    a value and those not measured in all directions are marked and named in a legend."""
    order = np.lexsort(site.nodes.T)  # from walking order to row by row, x fastest
    map_x, map_y = site.nodes[order].T
    measured = np.zeros(len(site.nodes), dtype=bool)
    measured[scan.map_nodes - 1] = True
    grid = np.full((len(site.nodes), values.shape[1]), np.nan)
    grid[scan.map_nodes - 1] = values
    measured, grid = measured[order], grid[order]
    result = SimpleNamespace(map_x=map_x, map_y=map_y, stations=site.stations)
    nx, ny = grid_shape(result)
    result.spacing_x_m, result.spacing_y_m = np.ptp(map_x) / (nx - 1), np.ptp(map_y) / (ny - 1)

    partial = site.nodes[np.array(scan.nodes_partial, dtype=int) - 1]
    silent = measured[:, None] & np.isnan(grid)
    dot = {"linestyle": "none", "marker": "o", "markersize": 5, "color": PARTIAL_COLOUR, "markeredgecolor": "white",
           "markeredgewidth": 1.0}

    def draw_marks(axes):
        for i, ax in enumerate(axes):
            ax.patch.set(**HATCH)
            ax.imshow(np.where(silent[:, i], 1.0, np.nan).reshape(ny, nx), origin="lower", interpolation="nearest",
                      extent=ax.images[0].get_extent(), cmap=ListedColormap([NO_FRAME_COLOUR]))
            ax.plot(*partial.T, zorder=1.9, gid="nodes", **dot)  # below the station (2), which may stand at such a node

    entries = [(not measured.all(), Patch(**HATCH), "not measured"),
               (silent.any(), Patch(facecolor=NO_FRAME_COLOUR), "measured, no frame received"),
               (len(partial) > 0, Line2D([], [], **dot), "not measured in all 4 directions")]
    nodes = f"{len(scan.map_nodes)} of {len(site.nodes)} nodes measured"
    return _figure_maps(site, result, grid, f"{site.name}: {nodes}\n{title}", f": {short}, {nodes}", colours,
                        draw_marks, entries, size_px)


def figure_device_map_rssi(site, scan, device_map, size_px=None):
    """The expected RSSI in the map file of the receiver (:class:`~lorasim.device_map.DeviceMap`), one panel per
    station, with the nodes of the ``scan`` it was made from, or without them for None."""
    return _figure_device_map(site, scan, device_map, device_map.rssi, "Expected RSSI", "expected RSSI", "RSSI (dBm)",
                              size_px)


def figure_device_map_uncertainty(site, scan, device_map, size_px=None):
    """The standard deviation of the expected RSSI in the map file, as :func:`figure_device_map_rssi`."""
    return _figure_device_map(site, scan, device_map, np.sqrt(device_map.variance),
                              "Uncertainty: standard deviation of the expected RSSI",
                              "uncertainty (standard deviation) of the expected RSSI", "std. dev. (dB)", size_px)


def _figure_device_map(site, scan, device_map, values, title, short, label, size_px):
    """:func:`_figure_maps` of the cells ``values`` (4, rows, columns); a station that is not usable stays empty."""
    _, ny, nx = values.shape
    values = np.where(device_map.usable[:, None, None], values, np.nan)
    x, y = np.meshgrid(np.linspace(0.0, device_map.width_m, nx), np.linspace(0.0, device_map.height_m, ny))
    result = SimpleNamespace(map_x=x.ravel(), map_y=y.ravel(), stations=device_map.stations,
                             spacing_x_m=device_map.width_m / (nx - 1), spacing_y_m=device_map.height_m / (ny - 1))
    dot = {"linestyle": "none", "marker": "o", "markeredgecolor": "white", "markeredgewidth": 0.6}
    whole = {**dot, "markersize": 3.5, "color": "#6f6f6f"}
    partial = {**dot, "markersize": 5, "color": PARTIAL_COLOUR, "markeredgewidth": 1.0}
    is_partial = np.zeros(0, dtype=bool) if scan is None else np.isin(scan.map_nodes, scan.nodes_partial)

    def draw_marks(axes):
        for i, ax in enumerate(axes):
            ax.patch.set(**HATCH)
            if scan is not None:
                heard = scan.map_frames[:, i] > 0
                for chosen, look in ((heard & ~is_partial, whole), (heard & is_partial, partial)):
                    ax.plot(scan.map_x[chosen], scan.map_y[chosen], zorder=1.9, gid="nodes", **look)
            # The cells end just outside the area, so the marks at its edge reach over the frame. The layout must not
            # make room for them: it would shrink the panels.
            x, y = device_map.stations[i]
            inside = 0 <= x <= device_map.width_m and 0 <= y <= device_map.height_m
            for line in ax.lines[0 if inside else 1:]:
                line.set_clip_on(False)
                line.set_in_layout(False)

    entries = [(scan is not None, Line2D([], [], **whole), "node where the station was heard"),
               (is_partial.any(), Line2D([], [], **partial), "the same, not measured in all 4 directions"),
               (not device_map.usable.all(), Patch(**HATCH), "station not usable")]
    return _figure_maps(site, result, values.reshape(len(values), -1).T,
                        f"{site.name}: map {device_map.id}\n{title} (one colour scale, 1st-99th percentile)",
                        f": map {device_map.id}, {short}", (label, *rssi_scale(values[device_map.usable]), "both"),
                        draw_marks, entries, size_px)


def _figure_maps(site, result, values, title, short, colours, draw_marks, entries, size_px):
    """A map per station of ``values``, as in :func:`~lorasim.figures.station_maps`, whose arguments ``colours`` are.
    ``draw_marks(axes)`` draws more into the four panels, and the needed ones of the ``entries``, triples (needed,
    handle, text), make the legend. ``short`` follows the name of the site in the title of one line."""
    entries = {text: handle for needed, handle, text in entries if needed}
    if size_px is None:
        fig = station_maps(result, values, title, *colours, top_in=SCAN_TOP_IN)
        draw_marks([ax for ax in fig.axes if ax.images])
        if entries:
            fig.legend(entries.values(), entries.keys(), loc="outside lower center", ncols=len(entries))
        return fig

    label, vmin, vmax, extend = colours
    fig = _figure(size_px)
    axes = [fig.add_subplot(2, 2, i) for i in range(1, 5)]
    images = [draw_station_map(ax, result, values, i, vmin, vmax) for i, ax in enumerate(axes)]
    panels = [(ax, (ax.get_title(), f"s{i}")) for i, ax in enumerate(axes, start=1)]
    draw_marks(axes)
    colour_bar = fig.add_axes((0.9, 0.1, 0.02, 0.8))
    fig.colorbar(images[0], cax=colour_bar, label=label, extend=extend)
    sizes = {line: line.get_markersize() for ax in axes for line in ax.lines}
    # Between two nodes there stays more free than a node takes.
    spacing_m = float(np.hypot(*(site.nodes[1] - site.nodes[0])))

    def on_panel(inch_m, side_in):
        scale = side_in / FULL_PANEL_IN
        room = max(0.45 * spacing_m / inch_m * 72, 1.0)
        for line, size in sizes.items():
            if line.get_gid() == "nodes":
                line.set_markersize(min(size * min(1.0, max(MIN_PANEL_SCALE, scale)), room))
            else:
                line.set_markersize(size * min(1.0, max(MIN_STATION_SCALE, scale)))

    fig.set_layout_engine(CanvasLayout(functools.partial(
        arrange_panels, panels=panels, colour_bar=colour_bar, title=Title(fig, site.name, short),
        legend=Legend(axes[0], entries), on_panel=on_panel)))
    return fig


# --- a recorded walk --------------------------------------------------------------------------------------------------

def figure_walk(site, device_map, result, highlight=None, size_px=None):
    """The map of a recorded walk (:class:`~lorasim.corrected_route.WalkResult`): the known ("true"), the live ("now")
    and the corrected route ("later") in the look of :func:`~lorasim.figures.figure_track`, with the numbers of the
    checkpoints pressed. ``highlight`` as there; a route that the walk does not have cannot be highlighted.

    The known route is drawn from checkpoint to checkpoint; where it is not known, it has a gap, and so have the others
    where they have no position. It starts at the first press and stops at the last one, whether or not the leg there is
    known. Where a route ends at its start, the square stands inside the ring.
    """
    walk, area = result.walk, (device_map.width_m, device_map.height_m)
    stations = np.asarray(device_map.stations, dtype=float)
    positions, minutes, labels, look = _walk_routes(result, highlight)
    limits = map_limits(stations, area)
    fig = _map_figure(limits, WALK_EXTRA_IN, WALK_TOP_IN, size_px)
    ax = fig.add_subplot()
    prepare_map(ax, *limits)
    lines = dict(positions)
    if "now" in lines:
        lines["now"] = smoothed(lines["now"], walk.interval_s)
    pressed = np.array([(press.x, press.y) for press in walk.presses], dtype=float).reshape(-1, 2)
    if "true" in positions:
        positions["true"] = pressed  # for the marks
    walked_m = np.nansum(np.hypot(*np.diff(result.corrected, axis=0).T))
    drawn = draw_paths(ax, stations, lines, positions, minutes, look, thinner(walked_m, max(area)),
                       MAX_STEPS)

    along = lines.get(look.highlight or "later")
    lengths_m = np.nan_to_num(np.hypot(*np.diff(along, axis=0).T))
    # The known route stands still exactly; the others never do.
    moving = lengths_m > (1e-6 if look.highlight == "true" else WALK_MOVING_MPS * walk.interval_s)
    outline = look.highlight == "true"
    numbers = _checkpoint_labels(ax, [(press.number, (press.x, press.y)) for press in walk.presses], 10,
                                 None if size_px is None else pressed,
                                 path_effects=[withStroke(linewidth=3, foreground="white")])
    ends = {name: tuple(np.array(marks[name].get_xydata()[0]) for marks in (drawn.rings, drawn.squares))
            for name in labels}
    arrows, arrows_for = [], None

    def on_map(inch_m):
        nonlocal arrows_for
        scale = _map_mark_scale(limits, inch_m)
        drawn.set_sizes(scale)
        for name, (start, stop) in ends.items():
            size = MARK_SIZES[name] * scale
            if math.dist(start, stop) / inch_m * 72 < 0.75 * size:
                drawn.squares[name].set(markersize=INNER_SQUARE * size, markeredgewidth=0.6 * scale)
        if arrows_for != inch_m:
            _remove(arrows)
            arrows[:] = draw_arrows(ax, along, moving, inch_m, outline)
            arrows_for = inch_m
        size_arrows(arrows, scale, outline)
        marks = [(*place, scale * (MARK_SIZES[name] + RING_WIDTHS[name]) / 2)
                 for name, places in ends.items() for place in places]
        marks += [(x, y, 6 * scale) for x, y in stations]
        place_labels(ax, [*numbers.ends_at(inch_m), *numbers.others], marks)

    bars = [fig.add_axes((0.1, 0.02 + 0.05 * i, 0.5, 0.03)) for i in range(len(labels), 0, -1)]
    draw_time_bars(bars, look, labels, "time (min), light to dark")
    legend = Legend(ax, path_entries(look, labels), **PATH_LEGEND)
    title = WrappedTitle(fig, _walk_title(site, result)) if size_px is None else Title(
        fig, site.name, _short_walk_title(result))
    fig.set_layout_engine(CanvasLayout(lambda fig: arrange_map(fig, ax, title, legend, bars, on_map)))
    return fig


def _walk_routes(result, highlight):
    """What a picture of the walk shows of its routes: the positions, their times in minutes and their labels, by the
    names of the paths of a tracked walk, without those that have no position, and the look of the paths."""
    known_s, known = result.walk.known_path
    positions = {"true": known, "now": np.asarray(result.live, dtype=float), "later": result.corrected}
    minutes = {"true": known_s / 60, "now": result.time_s / 60, "later": result.time_s / 60}
    labels = {name: WALK_LABELS[name] for name, places in positions.items() if np.isfinite(places).any()}
    look = path_look(highlight, result.walk.duration_s / 60)
    if highlight is not None and highlight not in labels:
        look = path_look(None, result.walk.duration_s / 60)
    return {name: positions[name] for name in labels}, {name: minutes[name] for name in labels}, labels, look


def figure_walk_time(site, device_map, result, highlight=None, size_px=None):
    """x and y of a recorded walk over the time since its start: the three routes, not smoothed, in the look of
    :func:`~lorasim.figures.figure_track_time`, with gaps where a position is missing. ``highlight`` as in
    :func:`figure_walk`."""
    walk = result.walk
    positions, minutes, labels, look = _walk_routes(result, highlight)
    fig = _figure((1260, 780) if size_px is None else size_px)
    axes = draw_over_time(fig, positions, minutes, look, labels, (device_map.width_m, device_map.height_m),
                          len(walk.rssi))
    what = f", {duration_text(walk.duration_s)}: position over time"
    title = Title(fig, site.name, what) if size_px is not None else WrappedTitle(
        fig, f"Walk at the site {site.name}{what}{_gap_text(walk)}")
    legend = Legend(axes[0], {line.get_label(): _handle(line) for line in axes[0].get_lines()})
    fig.set_layout_engine(CanvasLayout(lambda fig: arrange_plots(fig, axes, title, legend)))
    return fig


def _mean_errors(result):
    return {name: result.errors(name)[1] for name in ("live", "corrected")}


def _short_walk_title(result):
    """What follows the name of the site in the title of one line; the report has the details."""
    errors = {name: mean for name, mean in _mean_errors(result).items() if mean is not None}
    text = "mean error: " + ", ".join(f"{name} {mean:.1f} m" for name, mean in errors.items()) if errors else (
        f"no error: {why_no_error(result, 'corrected')}")
    return f", {duration_text(result.walk.duration_s)}, {text}"


def _walk_title(site, result):
    """The site, how long the walk took, the mean errors or why there are none, and why the known route has gaps."""
    walk, errors = result.walk, _mean_errors(result)
    first = f"Walk at the site {site.name}, {duration_text(walk.duration_s)}"
    if errors["corrected"] is None:
        second = f"no error: {why_no_error(result, 'corrected')}"
    else:
        live = "none" if errors["live"] is None else f"{errors['live']:.1f} m"
        second = (f"mean distance to the known route after the first {SKIPPED_S:g} s: live {live}, corrected "
                  f"{errors['corrected']:.1f} m")
    return f"{first}\n{second}{_gap_text(walk)}"


def _gap_text(walk):
    missing = walk.points_missing
    return f"\nnot pressed: {nodes_text(missing, 'checkpoint')}, so the known route has a gap there" if missing else ""


def figure_walk_errors(site, device_map, result, size_px=None):
    """The distance of the live and of the corrected position from the known one over the time of the walk
    (:class:`~lorasim.corrected_route.WalkResult`), with the checkpoints pressed. Without a known position there is a
    gap."""
    walk = result.walk
    minutes, total_min = walk.time_s / 60, walk.duration_s / 60
    fig = _figure((1260, 650) if size_px is None else size_px)
    ax = fig.add_subplot()
    known = np.isfinite(result.known[:, 0])
    half_min = walk.interval_s / 120
    # Shades behind the lines: where there is nothing to compare, and what does not count.
    gaps = ax.fill_between(np.repeat(minutes, 2) + np.tile([-half_min, half_min], len(minutes)), 0, 1,
                           where=np.repeat(~known, 2), transform=ax.get_xaxis_transform(), linewidth=0,
                           facecolor="none", edgecolor=HATCH["edgecolor"], hatch=HATCH["hatch"], zorder=0,
                           label="known position missing")
    early = ax.axvspan(0, min(SKIPPED_S / 60, total_min), facecolor="#ececec", zorder=-1,
                       label=f"first {SKIPPED_S:g} s, not counted")
    handles = []
    for name in ("live", "corrected"):
        mean = result.errors(name)[1]
        label = WALK_NAMES[name] + ("" if mean is None else f", mean {mean:.1f} m")
        handles += _draw_errors(ax, name, minutes, result.distances_m(name), label)
    if handles:
        ax.set_ylim(bottom=0)
        handles.append(early)
    else:
        ax.set_yticks([])
    ax.set_xlim(0, total_min)
    ax.set_xlabel("time since the start (min)")
    ax.set_ylabel("distance to the known position (m)")
    ax.grid(True, alpha=0.3)
    handles += [gaps] if (~known).any() else []
    top = None
    if _checkpoint_ticks(walk, total_min / CHECKPOINT_TICKS):
        top = ax.secondary_xaxis("top")
        top.set_xlabel("checkpoint pressed (-)")

    def number_checkpoints(least_min):
        if top is not None:
            ticks = _checkpoint_ticks(walk, least_min)
            top.set_xticks(list(ticks.values()), [str(number) for number in ticks])

    number_checkpoints(total_min / CHECKPOINT_TICKS)
    if size_px is None:
        fig.set_layout_engine("constrained")
        wrapped_title(fig, _walk_title(site, result))
        fig.legend(handles=handles, loc="outside lower center", ncols=len(handles))
        return fig

    title = Title(fig, site.name, _short_walk_title(result))
    legend = Legend(ax, {handle.get_label(): handle for handle in handles})

    def arrange(fig):
        arrange_plots(fig, [ax], title, legend)
        # The numbers on the narrower axis need more of it.
        digits = len(str(max(walk.points_pressed, default=1)))
        width_in = ax.get_position().width * fig.get_figwidth()
        number_checkpoints(total_min * max(1 / CHECKPOINT_TICKS, (digits + 1) * 0.095 * text_scale(fig) / width_in))

    fig.set_layout_engine(CanvasLayout(arrange))
    return fig


def _checkpoint_ticks(walk, least_min):
    """``{checkpoint: minute}`` of the first presses, without those that follow another in less than ``least_min``."""
    ticks = {}
    for press in walk.presses:
        if press.time_ms / 1000 > walk.duration_s:  # after the last frame of a recording without an end
            break
        minute = press.time_ms / 60_000
        if press.number not in ticks and (not ticks or minute - max(ticks.values()) >= least_min):
            ticks[press.number] = minute
    return ticks


def _draw_errors(ax, name, x, y, label):
    """Draw the error of the ``"live"`` or the ``"corrected"`` route, one value per update, with gaps at nan; returns
    the line in a list, which is empty when there is no value.

    The live route jumps by metres, so it is thin, and dots show its positions. Elsewhere only a value between two gaps
    gets a dot: it has no line.
    """
    there = np.isfinite(y)
    if not there.any():
        return []
    beside = np.pad(there, 1)
    alone = there & ~beside[:-2] & ~beside[2:]
    look = {"live": {"linewidth": 1.1, "linestyle": (0, (2.5, 1.5)), "zorder": 2},
            "corrected": {"linewidth": 2.8, "zorder": 3}}[name]
    if name == "live" and len(y) <= WALK_DOTS:
        look |= {"marker": "o"}
    elif alone.any():
        look |= {"marker": "o", "markevery": alone}
    return ax.plot(x, y, color=WALK_COLOURS[name], label=label, gid=name, markersize=3.6, **look)
