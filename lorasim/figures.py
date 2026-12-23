"""Figures of a simulation, a sweep, a comparison and a tracked walk, as matplotlib ``Figure`` objects; those of a real
site are in ``lorasim.site_figures``.

``matplotlib.pyplot`` is never imported and the global backend is never changed: every figure is a plain
``matplotlib.figure.Figure`` and :func:`save_figure` renders it through ``FigureCanvasAgg``. No window can open,
and the desktop window can embed the same figures. Nothing here depends on time or randomness, so the same
result always gives the same pixels.

Every axis label has the form "name (unit)"; a dimensionless axis uses "(-)".
"""
import math
from collections.abc import Callable
from typing import NamedTuple

import numpy as np
from matplotlib.backends.backend_agg import FigureCanvasAgg
from matplotlib.collections import LineCollection
from matplotlib.colors import LinearSegmentedColormap, Normalize, to_rgb
from matplotlib.figure import Figure
from matplotlib.layout_engine import ConstrainedLayoutEngine
from matplotlib.legend_handler import HandlerTuple
from matplotlib.lines import Line2D
from matplotlib.patheffects import withStroke
from matplotlib.transforms import offset_copy

from lorasim._checks import check_count
from lorasim.tracking import TRACK_PATHS

MIN_WIDTH_PX = 1000
MIN_HEIGHT_PX = 600
SAVE_DPI = 100

# Sweep parameter -> x-axis label; each label names the parameter and its unit.
SWEEP_LABELS = {
    "spacing_m": "grid spacing (m)",
    "zone_m": "zone size, longer side of the area (m)",
    "scan_frames": "scan frames per station (-)",
    "loc_frames": "localization frames per station (-)",
    "scan_positions": "scan positions per node (-)",
    "rho": "station correlation rho (-)",
    "h_station_m": "station antenna height (m)",
    "k": "k, neighbours in WkNN (-)",
}

STATION_COLOUR = "#d62728"
GRID_COLOUR = "#9a9a9a"
TEST_COLOUR = "#1f77b4"
ESTIMATE_COLOUR = "#ff7f0e"

# The paths of a tracked walk (TRACK_PATHS): shades from early over the middle to late, and the one main colour of
# their marks and of the lines over time.
TRACK_SHADES = {"true": ("#dcdcdc", "#9a9a9a", "#4a4a4a"), "now": ("#9ed3f7", "#2183d6", "#07285e"),
                "later": ("#ffc58c", "#ee6c0c", "#6e2300")}
TRACK_MAIN = {"true": "#6f6f6f", "now": "#1769bd", "later": "#d95f02"}
ARROW_COLOUR = "#222222"
PALE_SHARE = 0.18  # what a path keeps of its colour while another one is highlighted; the rest is white
WIDE_SHARE = 0.6  # the same for the wide true path while no path is highlighted, so that it does not outweigh them

# Figures whose size follows the area's shape stay within these limits (inches at SAVE_DPI); the minimum gives
# the smallest PNG at SAVE_DPI itself, so save_figure never needs a higher resolution for them.
FIG_MAX_IN = (16.0, 11.0)
FIG_MIN_IN = (MIN_WIDTH_PX / SAVE_DPI, MIN_HEIGHT_PX / SAVE_DPI)

# Room in inches around one panel for its tick labels, axis labels, title and colour bar (measured renders).
RSSI_EXTRA_IN = (1.75, 0.85)
RSSI_TOP_IN = 0.45  # the suptitle
COLOUR_BAR_GAP_IN, COLOUR_BAR_WIDTH_IN = 0.1, 0.18
MAP_TOP_IN = 0.75  # the two-line suptitle
MAP_EXTRA_IN = {"right": (0.85 + 1.9, 0.65), "below": (0.85, 0.65 + 0.45)}  # legend beside or under the axes
MAP_LEGEND_SHIFT_IN = {"right": 0.4, "below": 0.5}

# The figures of a tracked walk.
TRACK_SMOOTH_S = 12.0  # the line "now" on the map: half the time its positions are averaged over
TRACK_DOTS = 300  # updates of a walk up to which every one gets a dot over time
TRACK_TOP_IN = 0.6  # the two-line suptitle
TRACK_BAR_IN = 0.2  # planned height of a time bar; the drawn height depends on the canvas (0.07 to 0.32 in measured)
TRACK_EXTRA_IN = {"right": (0.85 + 1.8, 1.0), "below": (0.85, 1.0 + 0.6)}  # labels, and the legend beside or below
TRACK_CROSSINGS = 10  # walks longer than this many times the longer side of the area get thinner lines
ARROW_GAP_IN, MIN_ARROWS, MAX_ARROWS = 1.05, 5, 60
ARROW_LENGTH_IN = 0.08
RING_WIDTHS = {"true": 4.2, "now": 3.6, "later": 3.0}
MARK_SIZES = {"true": 24.0, "now": 18.0, "later": 9.5}  # nested, so that marks at one place all stay visible
# Marks, lines and arrows keep their full size on a map whose shorter side is drawn at least this long (inches), which
# holds for a square site in the window's default size; on a smaller one they shrink with it, down to MIN_MARK_SCALE.
FULL_MARKS_IN, MIN_MARK_SCALE = 4.5, 0.4
MIN_ARROW_SCALE = 0.6  # smaller arrows no longer show a direction


def _new_figure(width_in, height_in):
    return Figure(figsize=(width_in, height_in), dpi=SAVE_DPI, layout="constrained")


def fit_panels(aspect, rows, cols, extra_in, top_in):
    """``(width, height)`` in inches of the largest panels with ``width / height == aspect`` that fit
    ``rows x cols`` of them into FIG_MAX_IN, each with ``extra_in`` (width, height) for its labels."""
    max_w, max_h = FIG_MAX_IN
    width = min(max_w / cols - extra_in[0], aspect * ((max_h - top_in) / rows - extra_in[1]))
    return width, width / aspect


def fitted_figure(rows, cols, panel_in, extra_in, top_in):
    """A figure just large enough for ``rows x cols`` panels of ``panel_in`` inches, but not below FIG_MIN_IN."""
    width = cols * (panel_in[0] + extra_in[0])
    height = rows * (panel_in[1] + extra_in[1]) + top_in
    return _new_figure(max(width, FIG_MIN_IN[0]), max(height, FIG_MIN_IN[1]))


def _stations(result):
    return np.asarray(result.stations, dtype=float).reshape(-1, 2)


def _limits(values, pad_share=0.04):
    """Axis limits around ``values`` with a margin of ``pad_share`` of their range (1 m if they all coincide)."""
    low, high = float(np.min(values)), float(np.max(values))
    pad = pad_share * (high - low) if high > low else 1.0
    return low - pad, high + pad


def figure_map(result):
    """The site: stations, grid nodes, test points and their estimates (thin lines join each pair).

    x and y have the same scale in metres; the figure's size follows the site's shape, and the legend goes beside
    a tall or square site and under a wide one, whichever leaves the larger axes.
    """
    stations = _stations(result)
    map_x, map_y = np.asarray(result.map_x, dtype=float), np.asarray(result.map_y, dtype=float)
    test_x, test_y = np.asarray(result.test_x, dtype=float), np.asarray(result.test_y, dtype=float)
    est_x, est_y = np.asarray(result.est_x, dtype=float), np.asarray(result.est_y, dtype=float)
    xlim = _limits(np.concatenate([map_x, test_x, est_x, stations[:, 0]]))
    ylim = _limits(np.concatenate([map_y, test_y, est_y, stations[:, 1]]))
    aspect = (xlim[1] - xlim[0]) / (ylim[1] - ylim[0])
    fits = {place: fit_panels(aspect, 1, 1, extra, MAP_TOP_IN) for place, extra in MAP_EXTRA_IN.items()}
    place = max(fits, key=lambda name: fits[name][0])
    fig = fitted_figure(1, 1, fits[place], MAP_EXTRA_IN[place], MAP_TOP_IN)
    ax = fig.add_subplot()
    segments = np.stack([np.column_stack([test_x, test_y]), np.column_stack([est_x, est_y])], axis=1)
    ax.add_collection(LineCollection(segments, colors="#b0b0b0", linewidths=0.6, zorder=1), autolim=False)
    # Markers on the edge of the site are drawn whole (clip_on=False); the limits keep them inside the axes.
    ax.plot(map_x, map_y, linestyle="none", marker="s", markersize=3, color=GRID_COLOUR, label="grid nodes",
            zorder=2, clip_on=False)
    ax.plot(test_x, test_y, linestyle="none", marker="o", markersize=4, color=TEST_COLOUR, label="test points",
            zorder=3, clip_on=False)
    ax.plot(est_x, est_y, linestyle="none", marker="x", markersize=5, color=ESTIMATE_COLOUR, label="estimates",
            zorder=4, clip_on=False)
    ax.plot(stations[:, 0], stations[:, 1], linestyle="none", marker="^", markersize=12, color=STATION_COLOUR,
            markeredgecolor="black", label="stations", zorder=5, clip_on=False)
    for i, (x, y) in enumerate(stations):
        ax.annotate(f"s{i + 1}", (x, y), xytext=(8, 6), textcoords="offset points", fontsize=11,
                    fontweight="bold", zorder=6, annotation_clip=False)
    ax.set_xlim(*xlim)
    ax.set_ylim(*ylim)
    ax.set_aspect("equal", adjustable="box")
    ax.set_xlabel("x (m)")
    ax.set_ylabel("y (m)")
    fig.suptitle(f"Map: {result.n_nodes} grid nodes, {test_x.size} test points, mean error {result.mean_error_m:.1f} m"
                 "\n(lines join each test point to its estimate)")
    _legend_outside(fig, ax, place, ncols=4)
    return fig


def _legend_outside(fig, ax, place, ncols, **legend):
    """The legend of a map beside it (``place`` "right") or under it ("below", in ``ncols`` columns)."""
    # It is anchored to the axes, moved in inches past the station names beside them or past the x label under them;
    # "compressed" keeps the title and the legend next to the axes when the figure has room to spare.
    if place == "right":
        beside = offset_copy(ax.transAxes, fig=fig, x=MAP_LEGEND_SHIFT_IN["right"], units="inches")
        ax.legend(loc="upper left", bbox_to_anchor=(1.0, 1.0), bbox_transform=beside, borderaxespad=0.0, **legend)
    else:
        below = offset_copy(ax.transAxes, fig=fig, y=-MAP_LEGEND_SHIFT_IN["below"], units="inches")
        ax.legend(loc="upper center", bbox_to_anchor=(0.5, 0.0), bbox_transform=below, ncols=ncols, borderaxespad=0.0,
                  **legend)
    fig.set_layout_engine("compressed")


def grid_shape(result):
    """``(nx, ny)`` of the map: nodes run row by row with x fastest, so the first row holds nx nodes."""
    map_y = np.asarray(result.map_y, dtype=float)
    nx = int(np.count_nonzero(map_y == map_y[0]))
    return nx, map_y.size // nx


def _rssi_layout(aspect, top_in=RSSI_TOP_IN):
    """``(rows, cols, panel_in)`` for the four RSSI panels: 2 x 2, stacked 4 x 1 for a wide area or side by side
    1 x 4 for a tall one, whichever gives the largest panels."""
    layouts = [(rows, cols, fit_panels(aspect, rows, cols, RSSI_EXTRA_IN, top_in))
               for rows, cols in ((2, 2), (4, 1), (1, 4))]
    return max(layouts, key=lambda layout: layout[2][0])


def _map_extent(result):
    """``(left, right, bottom, top)`` in m of the cells around the nodes of a map."""
    map_x, map_y = np.asarray(result.map_x, dtype=float), np.asarray(result.map_y, dtype=float)
    dx, dy = float(result.spacing_x_m), float(result.spacing_y_m)
    return map_x.min() - dx / 2, map_x.max() + dx / 2, map_y.min() - dy / 2, map_y.max() + dy / 2


def draw_station_map(ax, result, values, i, vmin, vmax):
    """Draw ``values[:, i]`` on the grid of ``result`` and station ``i`` (from 0) into ``ax``; returns the image."""
    nx, ny = grid_shape(result)
    extent = _map_extent(result)
    image = ax.imshow(values[:, i].reshape(ny, nx), origin="lower", extent=extent, cmap="viridis",
                      vmin=vmin, vmax=vmax, interpolation="nearest")
    sx, sy = _stations(result)[i]
    ax.plot([sx], [sy], linestyle="none", marker="^", markersize=10, color=STATION_COLOUR,
            markeredgecolor="white", label=f"station s{i + 1}")
    ax.set_xlim(extent[0], extent[1])
    ax.set_ylim(extent[2], extent[3])
    ax.set_title(f"s{i + 1} at ({sx:g}, {sy:g}) m")
    ax.set_xlabel("x (m)")
    ax.set_ylabel("y (m)")
    return image


def station_maps(result, values, title, label, vmin, vmax, extend, top_in=RSSI_TOP_IN):
    """One panel per station showing ``values[:, i]`` (one value per map node) on the grid, in metres with y upwards.

    x and y have the same scale; the panels are arranged and the figure sized after the area's shape, all panels
    share the colour scale ``vmin``..``vmax``, and each colour bar, labelled ``label``, is as tall as its panel.
    A node whose value is nan stays empty. ``top_in`` is the room above and below all panels, in inches.
    """
    extent = _map_extent(result)
    rows, cols, panel_in = _rssi_layout((extent[1] - extent[0]) / (extent[3] - extent[2]), top_in)
    fig = fitted_figure(rows, cols, panel_in, RSSI_EXTRA_IN, top_in)
    fig.suptitle(title)
    # "compressed" closes the gaps between the equal-aspect panels and gives each colour bar its panel's height.
    # fraction and pad are shares of the width the layout gives a panel (more than the panel's own width when the
    # figure was widened to its minimum), aspect the bar's height over its width; the room is a little wider than
    # the bar, so that the bar keeps its panel's full height when the layout gives the panel less width than planned.
    fig.set_layout_engine("compressed")
    cell_width = fig.get_figwidth() / cols - RSSI_EXTRA_IN[0]
    bar = {"fraction": 1.4 * COLOUR_BAR_WIDTH_IN / cell_width, "pad": COLOUR_BAR_GAP_IN / cell_width,
           "aspect": panel_in[1] / COLOUR_BAR_WIDTH_IN}
    for i, ax in enumerate(fig.subplots(rows, cols, squeeze=False).flat):
        image = draw_station_map(ax, result, values, i, vmin, vmax)
        fig.colorbar(image, ax=ax, label=label, extend=extend, **bar)
    return fig


def rssi_scale(rssi):
    """The colour scale ``(vmin, vmax)`` of RSSI maps with the values ``rssi``."""
    # The node at a station and stations with no frame (-140 dBm) would stretch the scale: clip it to the
    # 1st-99th percentile of all panels; the colour bars' arrows show that values lie beyond it.
    vmin, vmax = (float(v) for v in np.percentile(rssi, [1, 99]))
    return (vmin - 0.5, vmax + 0.5) if vmin == vmax else (vmin, vmax)


def figure_rssi(result):
    """One panel per station with that station's map fingerprints on the grid (see :func:`station_maps`)."""
    rssi = np.asarray(result.map_rssi, dtype=float)
    return station_maps(result, rssi, "RSSI map: mean fingerprint per grid node and station "
                         "(one colour scale, 1st-99th percentile)", "RSSI (dBm)", *rssi_scale(rssi), "both")


def figure_coverage(result, scan_frames):
    """One panel per station with the share of that station's scan frames received at each grid node, in %.

    ``scan_frames`` is the number of scan frames per station of the run that produced ``result``; the layout is
    that of :func:`figure_rssi`, with a fixed scale from 0 to 100 %.
    """
    if isinstance(scan_frames, bool) or not isinstance(scan_frames, (int, np.integer)) or scan_frames < 1:
        raise ValueError(f"scan_frames must be a whole number of at least 1, got {scan_frames!r}")
    share = 100.0 * np.asarray(result.map_frames, dtype=float) / scan_frames
    return station_maps(result, share, f"Coverage: received scan frames per grid node and station "
                         f"(of {scan_frames} per station)", "received frames (%)", 0.0, 100.0, "neither")


def figure_errors(result):
    """The cumulative distribution of the localization errors with the mean and the 90th percentile marked."""
    errors = np.sort(np.asarray(result.errors_m, dtype=float))
    m = errors.size
    fig = _new_figure(10, 6.5)
    ax = fig.add_subplot()
    ax.plot(errors, np.arange(1, m + 1) / m, drawstyle="steps-post", color=TEST_COLOUR, linewidth=2, label="CDF")
    mean, p90 = float(result.mean_error_m), float(result.p90_error_m)
    ax.axvline(mean, color="#2ca02c", linestyle="--", linewidth=1.5, label="mean")
    ax.axvline(p90, color=STATION_COLOUR, linestyle=":", linewidth=2, label="90th percentile")
    ax.annotate(f"mean {mean:.1f} m", (mean, 0.06), xytext=(5, 0), textcoords="offset points", color="#2ca02c")
    ax.annotate(f"90th percentile {p90:.1f} m", (p90, 0.16), xytext=(5, 0), textcoords="offset points",
                color=STATION_COLOUR)
    ax.set_xlim(left=0)
    ax.set_ylim(0, 1.02)
    ax.grid(True, alpha=0.3)
    ax.set_xlabel("error (m)")
    ax.set_ylabel("share of test points (-)")
    ax.set_title(f"Localization error, {m} test points: median {result.median_error_m:.1f} m, "
                 f"maximum {result.max_error_m:.1f} m")
    ax.legend(loc="lower right")
    return fig


def figure_sweep(sweep_result):
    """The mean and the 90th-percentile error over the values of a sweep, joined in increasing value order."""
    values = np.asarray(sweep_result.values, dtype=float)
    order = np.argsort(values, kind="stable")  # values given out of order (e.g. 20 2 5) must not zigzag
    values = values[order]
    fig = _new_figure(10, 6.5)
    ax = fig.add_subplot()
    ax.plot(values, np.asarray(sweep_result.mean_error_m, dtype=float)[order], marker="o", color=TEST_COLOUR,
            linewidth=2, label="mean error")
    ax.plot(values, np.asarray(sweep_result.p90_error_m, dtype=float)[order], marker="s", color=STATION_COLOUR,
            linewidth=2, linestyle="--", label="90th percentile")
    parameter = sweep_result.parameter
    ax.set_xlabel(SWEEP_LABELS.get(parameter, f"{parameter} (-)"))
    ax.set_ylabel("error (m)")
    ax.set_ylim(bottom=0)
    ax.grid(True, alpha=0.3)
    seeds = list(sweep_result.seeds)
    ax.set_title(f"Sweep of {parameter}: mean over {len(seeds)} seed{'s' if len(seeds) != 1 else ''}")
    ax.legend(loc="best")
    return fig


def figure_compare(compare_result):
    """Bars of the mean and the 90th-percentile error per comparison row, the rows on the x axis."""
    labels = list(compare_result.labels)
    mean = np.asarray(compare_result.mean_error_m, dtype=float)
    p90 = np.asarray(compare_result.p90_error_m, dtype=float)
    x = np.arange(len(labels), dtype=float)
    width = 0.38
    fig = _new_figure(10, 6.5)
    ax = fig.add_subplot()
    ax.bar(x - width / 2, mean, width, color=TEST_COLOUR, label="mean error")
    ax.bar(x + width / 2, p90, width, color=STATION_COLOUR, label="90th percentile")
    # Slanted and a little smaller, so that long row names do not run into each other in a narrow figure (the
    # window's canvas at its minimum width); the texts stay the row labels.
    ax.set_xticks(x, labels, rotation=40, horizontalalignment="right", rotation_mode="anchor", fontsize="small")
    ax.set_xlabel("comparison row (-)")
    ax.set_ylabel("error (m)")
    ax.set_ylim(bottom=0)
    ax.grid(True, axis="y", alpha=0.3)
    seeds = list(compare_result.seeds)
    # Two short lines, which fit the narrow canvas as well.
    ax.set_title(f"Ideal and realistic results\nmean over {len(seeds)} seed{'s' if len(seeds) != 1 else ''}",
                 fontsize="large")
    ax.legend(loc="upper left", fontsize="small")
    return fig


def _check_walk(track_result, walk):
    return check_count(walk, "walk", 0, track_result.true_x.shape[0] - 1)


class PathLook(NamedTuple):
    """The colours of the paths by name; those that are not highlighted are pale."""

    highlight: str | None
    shares: dict  # what is left of the colour
    colours: dict  # of the marks and of the lines over time
    cmaps: dict  # the shades of the lines on the map
    norm: Normalize  # of these shades, minutes


def path_look(highlight, total_min):
    """The :class:`PathLook` of a walk of ``total_min`` minutes; ValueError for a ``highlight`` that is no path."""
    if highlight not in (None, *TRACK_PATHS):
        raise ValueError(f"highlight must be None or one of {', '.join(TRACK_PATHS)}, got {highlight!r}")
    shares = {name: 1.0 if highlight in (None, name) else PALE_SHARE for name in TRACK_PATHS}
    shade_shares = {**shares, "true": WIDE_SHARE} if highlight is None else shares
    cmaps = {name: LinearSegmentedColormap.from_list(name, [_on_white(c, share) for c in TRACK_SHADES[name]])
             for name, share in shade_shares.items()}
    colours = {name: _on_white(TRACK_MAIN[name], shares[name]) for name in TRACK_PATHS}
    return PathLook(highlight, shares, colours, cmaps, Normalize(0, total_min))


def _track_positions(track_result, walk):
    """``{path: positions (updates, 2)}`` of one walk, in metres."""
    return {name: np.column_stack([getattr(track_result, f"{name}_x")[walk], getattr(track_result, f"{name}_y")[walk]])
            for name in TRACK_PATHS}


def _track_labels(track_result):
    return {"true": "true path", "now": "now", "later": f"after {track_result.delay_s:g} s"}


def _on_white(colour, share):
    """``colour`` mixed with white: opaque, so that nothing below it shines through."""
    return tuple(1 - share * (1 - value) for value in to_rgb(colour))


def smoothed(points, interval_s):
    """``points`` ``(n, 2)`` averaged over about TRACK_SMOOTH_S to either side, the near ones counting more.

    The window is symmetric everywhere: it shrinks towards the ends, and the first and the last point stay. A point that
    is nan stays nan, and those before and after it are smoothed as two paths of their own.
    """
    widest = round(TRACK_SMOOTH_S / interval_s)
    result = np.full((len(points), 2), np.nan)
    for first, end in _runs(points):
        for i in range(first, end):
            half = min(widest, i - first, end - 1 - i)
            weights = np.hanning(2 * half + 3)[1:-1]
            result[i] = weights @ points[i - half:i + half + 1] / weights.sum()
    return result


def _runs(points):
    """``(first, end)`` of every stretch of ``points`` without a nan."""
    there = np.isfinite(points).all(axis=1)
    return np.flatnonzero(np.diff(np.pad(there, 1).astype(int))).reshape(-1, 2)


def _between_gaps(points):
    """(n,) which of the ``points`` have a nan, or the end of the path, on both sides, so that no line shows them; none
    in a path of a single point, whose start and stop are marked."""
    alone = np.zeros(len(points), dtype=bool)
    if len(points) > 1:
        alone[[first for first, end in _runs(points) if end - first == 1]] = True
    return alone


def _steps(points, minutes, most=None):
    """The path ``points`` as lines from each to the next, a list of arrays (k, 2), and when each begins. There is none
    to a point that is nan; a point between two of those gets a line too short to see, whose round ends make a dot.
    With ``most``, about so many lines at most, each through several points if there are more."""
    size = 1 if most is None else math.ceil(len(points) / most)
    alone = _between_gaps(points)
    lines, begins = [], []
    for first, end in _runs(points):
        if alone[first]:
            # Slanted, because an upright or level line would be moved to whole pixels, which leaves nothing of it.
            lines.append(np.stack([points[first], points[first] + 0.001]))
            begins.append(minutes[first])
        for i in range(first, end - 1, size):
            lines.append(points[i:min(i + size, end - 1) + 1])
            begins.append(minutes[i])
    return lines, np.array(begins)


def mark_scale(side_in):
    """The size of the marks and lines on a map whose shorter side is ``side_in`` inches long, as a share of the full
    one."""
    return min(1.0, max(MIN_MARK_SCALE, side_in / FULL_MARKS_IN))


class _TrackLayout(ConstrainedLayoutEngine):
    """The layout of the map of a walk ``ax`` over its time bars, worked out before every drawing, because the window
    resizes the figure.

    Each time bar is planned TRACK_BAR_IN high and the map gets the height that is left; the layout then scales all of
    them to the room between the labels. ``set_sizes(scale)`` fits the marks, lines and arrows to the size of the map: 1
    for full size, less on a small map.
    """

    def __init__(self, ax, place, set_sizes):
        super().__init__()
        self._ax, self._set_sizes = ax, set_sizes
        self._map_in = ax.get_gridspec().get_height_ratios()[0]
        self._others_in = TRACK_TOP_IN + 3 * TRACK_BAR_IN + TRACK_EXTRA_IN[place][1]

    def execute(self, fig):
        map_in = max(self._map_in, fig.get_figheight() - self._others_in)
        self._ax.get_gridspec().set_height_ratios([map_in, *[TRACK_BAR_IN] * 3])
        super().execute(fig)
        self._ax.apply_aspect()
        box = self._ax.get_window_extent()
        self._set_sizes(mark_scale(min(box.width, box.height) / fig.dpi))


def draw_arrows(ax, points, moving, inch_m, outline):
    """Arrowheads along the path ``points``, evenly spread over the distance walked in the steps that are ``moving``;
    returns them.

    ``inch_m`` is the length of an inch of the map in metres; ``outline`` gives them a white edge. Nobody moving means
    no arrows.
    """
    steps = np.diff(points, axis=0)
    lengths = np.where(moving, np.hypot(steps[:, 0], steps[:, 1]), 0.0)
    walked = np.concatenate([[0.0], np.cumsum(lengths)])
    if walked[-1] == 0:
        return []
    look = {"arrowstyle": "-|>", "facecolor": ARROW_COLOUR, "edgecolor": "white" if outline else ARROW_COLOUR,
            "linewidth": 0, "shrinkA": 0, "shrinkB": 0}
    count = min(max(round(walked[-1] / (ARROW_GAP_IN * inch_m)), MIN_ARROWS), MAX_ARROWS)
    arrows = []
    for distance in (np.arange(count) + 0.5) / count * walked[-1]:
        i = int(np.searchsorted(walked, distance, side="right")) - 1  # the step that passes this distance
        way = steps[i] / lengths[i]
        middle = points[i] + (distance - walked[i]) * way
        half = way * ARROW_LENGTH_IN / 2 * inch_m
        arrow = ax.annotate("", xy=middle + half, xytext=middle - half, zorder=6, arrowprops=dict(look))
        arrow.set_in_layout(False)
        arrows.append(arrow)
    return arrows


def size_arrows(arrows, scale, outline):
    for arrow in arrows:
        arrow.arrowprops["mutation_scale"] = 15 * max(scale, MIN_ARROW_SCALE)
        arrow.arrow_patch.set_linewidth(0.8 * scale if outline else 0)


def map_limits(stations, area):
    """The limits ``(x, y)`` of a map of the ``area`` (width, height) with its ``stations``."""
    # The same margin on all sides, wide enough for the marks of a path that ends at the edge of the site.
    x = np.append(stations[:, 0], [0.0, area[0]])
    y = np.append(stations[:, 1], [0.0, area[1]])
    pad = 0.05 * max(np.ptp(x), np.ptp(y))
    return (x.min() - pad, x.max() + pad), (y.min() - pad, y.max() + pad)


def prepare_map(ax, xlim, ylim):
    """Limits, labels and grid of the map of a site, whose x and y have the same scale."""
    ax.set_xlim(*xlim)
    ax.set_ylim(*ylim)
    ax.set_aspect("equal", adjustable="box")
    ax.set_xlabel("x (m)")
    ax.set_ylabel("y (m)")
    ax.set_axisbelow(True)
    ax.grid(True, alpha=0.2)


def _track_axes(track_result):
    """``(figure, map axes, three axes for the time bars, legend place, metres per inch of the map)``, empty.

    The figure's size follows the site's shape, and the legend goes under the bars or, for a tall site, beside the map.
    """
    xlim, ylim = map_limits(_stations(track_result), (track_result.width_m, track_result.height_m))
    aspect = (xlim[1] - xlim[0]) / (ylim[1] - ylim[0])
    place = "right" if aspect < 0.75 else "below"  # the legend: beside a tall site there is room for it
    bars_in = 3 * TRACK_BAR_IN
    width_in, height_in = fit_panels(aspect, 1, 1, TRACK_EXTRA_IN[place], TRACK_TOP_IN + bars_in)
    fig = fitted_figure(1, 1, (width_in, height_in), TRACK_EXTRA_IN[place], TRACK_TOP_IN + bars_in)
    ax, *bars = fig.subplots(4, 1, height_ratios=[height_in, *[TRACK_BAR_IN] * 3])
    prepare_map(ax, xlim, ylim)
    return fig, ax, bars, place, (xlim[1] - xlim[0]) / width_in


def draw_time_bars(axes, look, labels, xlabel):
    """One bar for each path in ``labels``: which shade is which minute."""
    norm = look.norm
    shades = np.linspace(norm.vmin, norm.vmax, 256)[None, :]
    for ax, name in zip(axes, labels, strict=True):
        ax.imshow(shades, cmap=look.cmaps[name], norm=norm, aspect="auto", extent=(norm.vmin, norm.vmax, 0, 1))
        ax.set_yticks([])
        ax.set_ylabel(labels[name], rotation=0, horizontalalignment="right", verticalalignment="center")
        ax.tick_params(bottom=ax is axes[-1], labelbottom=ax is axes[-1])
    axes[-1].set_xlabel(xlabel)


def path_entries(look, labels):
    """The entries ``{text: handle}`` for the legend of the map: the paths in ``labels`` in their middle shades, and the
    start and the stop once for all of them."""
    def line(name, width):
        return Line2D([], [], color=look.cmaps[name](0.5), linewidth=width, solid_capstyle="butt")

    entries = {}
    if "true" in labels:
        entries[labels["true"]] = line("true", 8)
    if "now" in labels:
        entries[labels["now"]] = Line2D([], [], linestyle="none", marker="o", markersize=5,
                                        color=look.cmaps["now"](0.5), alpha=0.6)
        entries[f"{labels['now']}, smoothed"] = line("now", 2.6)
    if "later" in labels:
        entries[labels["later"]] = line("later", 3.2)
    entries["start"] = tuple(Line2D([], [], linestyle="none", marker="o", markersize=7, markerfacecolor="white",
                                    markeredgecolor=look.colours[name], markeredgewidth=2.2) for name in labels)
    entries["stop"] = tuple(Line2D([], [], linestyle="none", marker="s", markersize=8, color=look.colours[name])
                            for name in labels)
    entries["stations"] = Line2D([], [], linestyle="none", marker="^", markersize=10, color=STATION_COLOUR,
                                 markeredgecolor="black")
    return entries


# Compact enough for the narrow canvas beside the window's table, and beside a tall map clear of the title. The handler
# puts the marks of all paths side by side.
PATH_LEGEND = {"handler_map": {tuple: HandlerTuple(ndivide=None, pad=0.3)}, "handlelength": 2.0, "handletextpad": 0.5,
               "columnspacing": 0.9}


class DrawnPaths(NamedTuple):
    """Result of :func:`draw_paths`."""

    set_sizes: Callable  # scale -> None: the size of everything drawn on the map, full size times ``scale``
    rings: dict  # the marks at the start by path
    squares: dict  # and at the stop


def draw_paths(ax, stations, points, positions, minutes, look, thin, most_steps=None):
    """Draw the ``stations`` and the paths of a walk on the map ``ax``: the lines through ``points``, the marks at the
    first and the last of the ``positions`` and a dot at every one of "now". All three are dicts by name, ``minutes``
    too, which holds the times of the points; points may be nan, and paths may be missing. ``thin`` makes the lines
    narrower. ``most_steps``: about so many shades of a line at most, because each takes its time to draw.
    """
    highlight, shares, colours, cmaps, norm = look
    widths = {"true": thin * (8 if highlight == "true" else 10), "now": thin * (3.6 if highlight == "now" else 2.6),
              "later": thin * 3.2}
    levels = {name: 4 if name == highlight else level for level, name in enumerate(TRACK_PATHS, start=1)}
    triangles, = ax.plot(stations[:, 0], stations[:, 1], linestyle="none", marker="^", color=STATION_COLOUR,
                         markeredgecolor="black", label="stations", zorder=5, clip_on=False)
    paths, rings, squares = {}, {}, {}
    for level, name in enumerate(TRACK_PATHS, start=7):
        if name not in points:
            continue
        lines, begins = _steps(points[name], minutes[name], most_steps)
        paths[name] = ax.add_collection(LineCollection(
            lines, array=begins, cmap=cmaps[name], norm=norm, capstyle="round", joinstyle="round", zorder=levels[name],
            gid=name), autolim=False)
        first, last = positions[name][np.flatnonzero(np.isfinite(positions[name]).all(axis=1))[[0, -1]]]
        rings[name], = ax.plot(*first[:, None], linestyle="none", marker="o", markerfacecolor="white",
                               markeredgecolor=colours[name], zorder=level, gid=f"start {name}", clip_on=False)
        squares[name], = ax.plot(*last[:, None], linestyle="none", marker="s", color=colours[name],
                                 markeredgecolor="white", zorder=level + 0.5, gid=f"stop {name}", clip_on=False)
    dots = None
    if "now" in points:
        dots = ax.scatter(*positions["now"].T, c=minutes["now"], cmap=cmaps["now"], norm=norm, linewidths=0,
                          gid="dots now", alpha=0.55 if shares["now"] == 1 else None, zorder=levels["now"] - 0.2)

    def set_sizes(scale):
        triangles.set(markersize=11 * scale, markeredgewidth=scale)
        for name, path in paths.items():
            path.set_linewidths(widths[name] * scale)
            if shares[name] != PALE_SHARE:
                # A white edge under every step shows which leg crosses over which. Its flat ends keep it off the step
                # before.
                path.set_path_effects([withStroke(linewidth=(widths[name] + 2.4) * scale, foreground="white",
                                                  capstyle="butt")])
            size, ring = MARK_SIZES[name] * scale, RING_WIDTHS[name]
            rings[name].set(markersize=size, markeredgewidth=ring * scale)
            rings[name].set_path_effects([withStroke(linewidth=(ring + 2.4) * scale, foreground="white")])
            squares[name].set(markersize=size, markeredgewidth=1.8 * scale)
        if dots is not None:
            dots.set_sizes([thin * (24 if highlight == "now" else 15) * scale ** 2])

    return DrawnPaths(set_sizes, rings, squares)


def thinner(walked_m, longer_side_m):
    """The width of the lines of a walk as a share of the full one: a long walk crosses the map again and again, and
    thinner lines leave more of it visible."""
    return min(1.0, max(0.5, math.sqrt(TRACK_CROSSINGS * longer_side_m / max(walked_m, 1e-9))))


def figure_track(track_result, walk=0, highlight=None):
    """The map of one walk of a :class:`~lorasim.tracking.TrackResult` (from 0): from where to where every path goes.

    Each path has a colour of its own that darkens with time, a ring at its start and a square at its stop. "now" is
    drawn as dots with a smoothed line, because the positions themselves jump by metres and hide the route; only the
    drawing is smoothed. ``highlight`` ("true", "now" or "later") pales the other two paths and moves the arrows, which
    otherwise follow the delayed path. The bars under the map show which shade is which minute.
    """
    r = track_result
    walk = _check_walk(r, walk)
    walks, updates = r.true_x.shape
    look, labels = path_look(highlight, updates * r.interval_s / 60), _track_labels(r)
    minutes = dict.fromkeys(TRACK_PATHS, np.asarray(r.time_s, dtype=float) / 60)

    fig, ax, bars, place, inch_m = _track_axes(r)
    positions = _track_positions(r, walk)
    lines = {**positions, "now": smoothed(positions["now"], r.interval_s)}
    steps_m = np.hypot(*np.diff(positions["true"], axis=0).T)
    drawn = draw_paths(ax, _stations(r), lines, positions, minutes, look,
                       thinner(steps_m.sum(), max(r.width_m, r.height_m)))
    # An edge on the wide grey band, which gets almost as dark as the arrows are.
    outline = highlight == "true"
    arrows = draw_arrows(ax, lines[highlight or "later"], steps_m > 1e-6, inch_m, outline)

    def set_sizes(scale):
        drawn.set_sizes(scale)
        size_arrows(arrows, scale, outline)

    set_sizes(1.0)
    fig.set_layout_engine(_TrackLayout(ax, place, set_sizes))
    draw_time_bars(bars, look, labels, "time since the start (min), from light to dark")
    entries = path_entries(look, labels)
    where = {"right": {"loc": "outside center right"}, "below": {"loc": "outside lower center", "ncols": 4}}[place]
    fig.legend(entries.values(), entries.keys(), **PATH_LEGEND, **where)
    fig.suptitle(f"Walk {walk + 1} of {walks}, simulated, {look.norm.vmax:.1f} min\nmean error of all walks: "
                 f"now {r.mean_now_m:.1f} m, {labels['later']} {r.mean_later_m:.1f} m")
    return fig


def figure_track_time(track_result, walk=0, highlight=None):
    """x and y of one walk (from 0) over the time since its start: the true path and both results, not smoothed.

    ``highlight`` as in :func:`figure_track`.
    """
    r = track_result
    walk = _check_walk(r, walk)
    walks, updates = r.true_x.shape
    look = path_look(highlight, updates * r.interval_s / 60)
    fig = _new_figure(12.6, 7.8)
    axes = draw_over_time(fig, _track_positions(r, walk),
                          dict.fromkeys(TRACK_PATHS, np.asarray(r.time_s, dtype=float) / 60), look, _track_labels(r),
                          (r.width_m, r.height_m), updates)
    fig.suptitle(f"Walk {walk + 1} of {walks}, simulated: position over time")
    fig.legend(handles=axes[0].get_lines(), loc="outside lower center", ncols=3)
    return fig


def draw_over_time(fig, positions, minutes, look, labels, area, updates):
    """Two axes in ``fig``, returned, with x and y over the time: the ``positions`` at the ``minutes``, both dicts by
    name, of the paths in ``labels``, of a walk of so many ``updates`` in the ``area`` (width, height). A position that
    is nan leaves a gap."""
    highlight, colours = look.highlight, dict(look.colours)
    if highlight is None:
        colours["true"] = _on_white(TRACK_MAIN["true"], WIDE_SHARE)
    # Wide below the others, but thin on top of them, where a wide line would hide the pale ones within 2-3 m.
    widths = {"true": 2.0 if highlight == "true" else 8, "now": 1.4, "later": 2.8}
    # Dots at the updates "now"; a single update has no line to draw, so there all three get one, nested.
    dots = {"true": 0, "now": 3 if updates <= TRACK_DOTS else 0, "later": 0}
    if updates == 1:
        dots = {"true": 12, "now": 7, "later": 3}
    axes = fig.subplots(2, 1, sharex=True)
    for k, (ax, size) in enumerate(zip(axes, area, strict=True)):
        for level, name in enumerate(TRACK_PATHS, start=2):
            if name not in labels:
                continue
            line, = ax.plot(minutes[name], positions[name][:, k], color=colours[name], linewidth=widths[name],
                            marker="o" if dots[name] else "none", markersize=dots[name], label=labels[name],
                            zorder=5 if name == highlight and updates > 1 else level, gid=name)
            alone = _between_gaps(positions[name])
            if not dots[name] and alone.any():
                line.set(marker="o", markersize=widths[name] + 1, markevery=alone)
        ax.set_xlim(0, look.norm.vmax)
        ax.set_ylim(*_limits([0.0, size], 0.02))
        ax.set_ylabel(f"{'xy'[k]} (m)")
        ax.grid(True, alpha=0.3)
    axes[1].set_xlabel("time since the start (min)")
    return axes


def save_figure(fig, path):
    """Write ``fig`` to ``path`` as a PNG of at least 1000 x 600 pixels, through ``FigureCanvasAgg``.

    The resolution is raised when the figure is too small for that at its own dpi. A missing folder raises
    ``OSError``.
    """
    width_in, height_in = fig.get_size_inches()
    dpi = max(float(fig.dpi), MIN_WIDTH_PX / width_in, MIN_HEIGHT_PX / height_in)
    dpi = math.ceil(dpi)
    FigureCanvasAgg(fig)
    fig.savefig(path, format="png", dpi=dpi, metadata={"Software": None})
