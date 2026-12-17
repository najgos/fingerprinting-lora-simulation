"""Figures of a simulation, a sweep and a comparison, built as matplotlib ``Figure`` objects.

``matplotlib.pyplot`` is never imported and the global backend is never changed: every figure is a plain
``matplotlib.figure.Figure`` and :func:`save_figure` renders it through ``FigureCanvasAgg``. No window can open,
and the desktop window can embed the same figures. Nothing here depends on time or randomness, so the same
result always gives the same pixels.

Every axis label has the form "name (unit)"; a dimensionless axis uses "(-)".
"""
import math

import numpy as np
from matplotlib.backends.backend_agg import FigureCanvasAgg
from matplotlib.collections import LineCollection
from matplotlib.figure import Figure
from matplotlib.transforms import offset_copy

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


def _new_figure(width_in, height_in):
    return Figure(figsize=(width_in, height_in), dpi=SAVE_DPI, layout="constrained")


def _fit_panels(aspect, rows, cols, extra_in, top_in):
    """``(width, height)`` in inches of the largest panels with ``width / height == aspect`` that fit
    ``rows x cols`` of them into FIG_MAX_IN, each with ``extra_in`` (width, height) for its labels."""
    max_w, max_h = FIG_MAX_IN
    width = min(max_w / cols - extra_in[0], aspect * ((max_h - top_in) / rows - extra_in[1]))
    return width, width / aspect


def _fitted_figure(rows, cols, panel_in, extra_in, top_in):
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
    fits = {place: _fit_panels(aspect, 1, 1, extra, MAP_TOP_IN) for place, extra in MAP_EXTRA_IN.items()}
    place = max(fits, key=lambda name: fits[name][0])
    fig = _fitted_figure(1, 1, fits[place], MAP_EXTRA_IN[place], MAP_TOP_IN)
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
    # The legend is anchored to the axes, moved in inches past the station names beside them or past the x label
    # under them; "compressed" keeps the title and the legend next to the axes when the figure has room to spare.
    if place == "right":
        beside = offset_copy(ax.transAxes, fig=fig, x=MAP_LEGEND_SHIFT_IN["right"], units="inches")
        ax.legend(loc="upper left", bbox_to_anchor=(1.0, 1.0), bbox_transform=beside, borderaxespad=0.0)
    else:
        below = offset_copy(ax.transAxes, fig=fig, y=-MAP_LEGEND_SHIFT_IN["below"], units="inches")
        ax.legend(loc="upper center", bbox_to_anchor=(0.5, 0.0), bbox_transform=below, ncols=4, borderaxespad=0.0)
    fig.set_layout_engine("compressed")
    return fig


def _grid_shape(result):
    """``(nx, ny)`` of the map: nodes run row by row with x fastest, so the first row holds nx nodes."""
    map_y = np.asarray(result.map_y, dtype=float)
    nx = int(np.count_nonzero(map_y == map_y[0]))
    return nx, map_y.size // nx


def _rssi_layout(aspect):
    """``(rows, cols, panel_in)`` for the four RSSI panels: 2 x 2, stacked 4 x 1 for a wide area or side by side
    1 x 4 for a tall one, whichever gives the largest panels."""
    layouts = [(rows, cols, _fit_panels(aspect, rows, cols, RSSI_EXTRA_IN, RSSI_TOP_IN))
               for rows, cols in ((2, 2), (4, 1), (1, 4))]
    return max(layouts, key=lambda layout: layout[2][0])


def _station_maps(result, values, title, label, vmin, vmax, extend):
    """One panel per station showing ``values[:, i]`` (one value per map node) on the grid, in metres with y upwards.

    x and y have the same scale; the panels are arranged and the figure sized after the area's shape, all panels
    share the colour scale ``vmin``..``vmax``, and each colour bar, labelled ``label``, is as tall as its panel.
    """
    nx, ny = _grid_shape(result)
    map_x, map_y = np.asarray(result.map_x, dtype=float), np.asarray(result.map_y, dtype=float)
    dx, dy = float(result.spacing_x_m), float(result.spacing_y_m)
    extent = (map_x.min() - dx / 2, map_x.max() + dx / 2, map_y.min() - dy / 2, map_y.max() + dy / 2)
    stations = _stations(result)
    rows, cols, panel_in = _rssi_layout((extent[1] - extent[0]) / (extent[3] - extent[2]))
    fig = _fitted_figure(rows, cols, panel_in, RSSI_EXTRA_IN, RSSI_TOP_IN)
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
        image = ax.imshow(values[:, i].reshape(ny, nx), origin="lower", extent=extent, cmap="viridis",
                          vmin=vmin, vmax=vmax, interpolation="nearest")
        sx, sy = stations[i]
        ax.plot([sx], [sy], linestyle="none", marker="^", markersize=10, color=STATION_COLOUR,
                markeredgecolor="white", label=f"station s{i + 1}")
        ax.set_xlim(extent[0], extent[1])
        ax.set_ylim(extent[2], extent[3])
        ax.set_title(f"s{i + 1} at ({sx:g}, {sy:g}) m")
        ax.set_xlabel("x (m)")
        ax.set_ylabel("y (m)")
        fig.colorbar(image, ax=ax, label=label, extend=extend, **bar)
    return fig


def figure_rssi(result):
    """One panel per station with that station's map fingerprints on the grid (see :func:`_station_maps`)."""
    rssi = np.asarray(result.map_rssi, dtype=float)
    # The node at a station and stations with no frame (-140 dBm) would stretch the scale: clip it to the
    # 1st-99th percentile of all panels; the colour bars' arrows show that values lie beyond it.
    vmin, vmax = (float(v) for v in np.percentile(rssi, [1, 99]))
    if vmin == vmax:
        vmin, vmax = vmin - 0.5, vmax + 0.5
    return _station_maps(result, rssi, "RSSI map: mean fingerprint per grid node and station "
                         "(one colour scale, 1st-99th percentile)", "RSSI (dBm)", vmin, vmax, "both")


def figure_coverage(result, scan_frames):
    """One panel per station with the share of that station's scan frames received at each grid node, in %.

    ``scan_frames`` is the number of scan frames per station of the run that produced ``result``; the layout is
    that of :func:`figure_rssi`, with a fixed scale from 0 to 100 %.
    """
    if isinstance(scan_frames, bool) or not isinstance(scan_frames, (int, np.integer)) or scan_frames < 1:
        raise ValueError(f"scan_frames must be a whole number of at least 1, got {scan_frames!r}")
    share = 100.0 * np.asarray(result.map_frames, dtype=float) / scan_frames
    return _station_maps(result, share, f"Coverage: received scan frames per grid node and station "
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
