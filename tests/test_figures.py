"""Tests of the figures: artists and their data, unit labels, PNG size, identical renders, no pyplot."""
import dataclasses
import subprocess
import sys
import warnings
from pathlib import Path
from types import SimpleNamespace

import matplotlib.image as mpimg
import numpy as np
import pytest
from matplotlib.backends.backend_agg import FigureCanvasAgg
from matplotlib.colors import to_rgb

from lorasim import Settings, SweepResult, simulate, sweep
from lorasim.corrected_route import WalkResult
from lorasim.device_map import make_device_map, parse_device_map
from lorasim.figures import (
    figure_coverage,
    figure_device_map_rssi,
    figure_device_map_uncertainty,
    figure_errors,
    figure_map,
    figure_rssi,
    figure_scan_coverage,
    figure_scan_rssi,
    figure_sweep,
    figure_track,
    figure_track_time,
    figure_walk,
    figure_walk_errors,
    save_figure,
)
from lorasim.recordings import read_scan
from lorasim.sites import Site
from lorasim.virtual_receiver import save_scan, simulate_scan
from lorasim.walk_recordings import Press, Walk

STATIONS = ((5.0, 5.0), (75.0, 0.0), (0.0, 45.0), (80.0, 50.0))


@pytest.fixture(scope="module")
def result():
    return simulate(Settings(width_m=80, height_m=50, spacing_m=10, stations=STATIONS, test_points=30, seed=2))


def lines(fig):
    return {ln.get_label(): (ax, ln) for ax in fig.axes for ln in ax.get_lines()}


def has_unit(label):
    return label.endswith(")") and " (" in label


def test_map_artists(result):
    found = lines(figure_map(result))
    ax, stations = found["stations"]
    assert np.allclose(np.column_stack(stations.get_data()), STATIONS)
    assert np.array_equal(found["grid nodes"][1].get_xdata(), result.map_x)
    assert np.array_equal(found["test points"][1].get_ydata(), result.test_y)
    assert np.array_equal(found["estimates"][1].get_xdata(), result.est_x)
    assert has_unit(ax.get_xlabel()) and has_unit(ax.get_ylabel())


def test_rssi_panels_in_metres_y_up(result):
    fig = figure_rssi(result)
    panels = [ax for ax in fig.axes if ax.images]
    assert len(panels) == 4
    for i, ax in enumerate(panels):
        assert f"s{i + 1}" in ax.get_title()
        image = ax.images[0]
        values = np.asarray(image.get_array())
        assert values.shape == (6, 9)  # ny x nx
        assert np.array_equal(values[0], result.map_rssi[:9, i])  # lowest y in row 0
        assert image.origin == "lower"
        assert np.allclose(image.get_extent(), (-5, 85, -5, 55))
        assert ax.get_ylim()[0] < ax.get_ylim()[1]
        assert has_unit(ax.get_xlabel()) and has_unit(ax.get_ylabel())
    colour_bars = [ax for ax in fig.axes if not ax.images]
    assert len(colour_bars) == 4 and all(ax.get_ylabel() == "RSSI (dBm)" for ax in colour_bars)


def test_coverage_panels_show_the_received_share_in_percent(result):
    fig = figure_coverage(result, 7)
    panels = [ax for ax in fig.axes if ax.images]
    assert len(panels) == 4
    for i, ax in enumerate(panels):
        assert f"s{i + 1}" in ax.get_title()
        image = ax.images[0]
        values = np.asarray(image.get_array())
        assert values.shape == (6, 9)
        assert np.allclose(values[0], 100 * result.map_frames[:9, i] / 7)  # lowest y in row 0
        assert image.origin == "lower"
        assert np.allclose(image.get_extent(), (-5, 85, -5, 55))
        assert image.get_clim() == (0, 100)
    colour_bars = [ax for ax in fig.axes if not ax.images]
    assert len(colour_bars) == 4 and all(ax.get_ylabel() == "received frames (%)" for ax in colour_bars)


@pytest.mark.parametrize("scan_frames", [0, -3, 2.0, True, None])
def test_coverage_refuses_a_bad_frame_count(result, scan_frames):
    with pytest.raises(ValueError):
        figure_coverage(result, scan_frames)


@pytest.mark.parametrize("width, height", [(100, 100), (300, 60), (400, 20), (50, 250), (20, 400)])
def test_figures_follow_the_area_shape(width, height):
    r = simulate(Settings(width_m=width, height_m=height, test_points=20))
    rssi = figure_rssi(r)
    FigureCanvasAgg(rssi).draw()
    fig_w, fig_h = rssi.bbox.width, rssi.bbox.height
    assert fig_w >= 1000 and fig_h >= 600
    panels = [ax.get_window_extent() for ax in rssi.axes if ax.images]
    bars = [ax.get_window_extent() for ax in rssi.axes if not ax.images]
    # Equal metres on x and y, the four panels fill a fair share of the figure, the colour bars match the panels.
    for panel, bar in zip(panels, bars, strict=True):
        assert panel.width / panel.height == pytest.approx((width + 5) / (height + 5), rel=0.03)
        assert 0.8 * panel.height <= bar.height <= panel.height
        assert 0 < bar.x0 - panel.x1 < 30
    assert sum(p.width * p.height for p in panels) / (fig_w * fig_h) > 0.2
    assert min(min(p.width, p.height) for p in panels) >= 60
    site = figure_map(r)
    FigureCanvasAgg(site).draw()
    ax = site.axes[0]
    box = ax.get_window_extent()
    (x0, y0), (x1, y1) = ax.transData.transform([(0, 0), (width, height)])
    assert (x1 - x0) * (y1 - y0) / (box.width * box.height) > 0.8  # the axes is sized to the site
    assert (x1 - x0) / (y1 - y0) == pytest.approx(width / height, rel=0.01)
    assert site.bbox.width >= 1000 and site.bbox.height >= 600


def scan_panels(fig):
    """The values on the grid (nan where empty) and the cells marked as measured without a frame, per station."""
    def values(image):
        return np.ma.filled(image.get_array().astype(float), np.nan)

    panels = [ax for ax in fig.axes if ax.images]
    assert len(panels) == 4 and all(len(ax.images) == 2 for ax in panels)
    legend = [text.get_text() for legend in fig.legends for text in legend.get_texts()]
    return panels, [values(ax.images[0]) for ax in panels], [values(ax.images[1]) == 1 for ax in panels], legend


def partial_scan(tmp_path):
    """6 nodes: 1 2 3 from the left in the lower line, 6 5 4 in the upper one. Node 4 is complete, node 2 has 3
    directions and never hears station 3, the others are not measured."""
    site = Site("Test site", Settings(width_m=20.0, height_m=10.0, spacing_m=10.0), 2)
    lines = ["#lorasim-scan,1", f"#site,{site.id}"]
    for node, directions, stations, rssi in ((4, 4, (1, 2, 3, 4), -50), (2, 3, (1, 2, 4), -90)):
        for d in range(1, directions + 1):
            lines += [f"{node},{d},0,0,,", *(f"{node},{d},{s},1,{rssi},8" for s in stations), f"{node},{d},0,2,,"]
    (tmp_path / "scan.csv").write_text("\n".join(lines), encoding="ascii")
    return site, read_scan(site, [tmp_path / "scan.csv"])


def test_scan_figures_show_what_is_missing(tmp_path):
    nan = np.nan
    site, scan = partial_scan(tmp_path)
    fig = figure_scan_rssi(site, scan)
    panels, values, silent, legend = scan_panels(fig)
    for i in (0, 1, 3):
        assert np.array_equal(values[i], [[nan, -90, nan], [nan, nan, -50]], equal_nan=True) and not silent[i].any()
    assert np.array_equal(values[2], [[nan, nan, nan], [nan, nan, -50]], equal_nan=True)
    assert np.array_equal(silent[2], [[False, True, False], [False, False, False]])
    # The -140 dBm of a station that was not received does not set the colours.
    assert panels[2].images[0].get_clim()[0] >= -90
    assert all(np.allclose(image.get_extent(), (-5, 25, -5, 15)) for ax in panels for image in ax.images)
    assert [ax.lines[-1].get_xydata().tolist() for ax in panels] == [[[10.0, 0.0]]] * 4  # node 2 is partial
    assert legend == ["not measured", "measured, no frame received", "not measured in all 4 directions"]
    assert "2 of 6 nodes measured" in fig.get_suptitle()
    # The first line is the station: it is drawn above the dots, as at a node with a station both are in one place.
    assert all(ax.lines[0].get_zorder() > ax.lines[-1].get_zorder() for ax in panels)

    panels, values, silent, legend = scan_panels(figure_scan_coverage(site, scan))
    # One of two frames in every direction measured, also where only 3 were.
    assert np.array_equal(values[0], [[nan, 50, nan], [nan, nan, 50]], equal_nan=True)
    assert np.array_equal(values[2], [[nan, 0, nan], [nan, nan, 50]], equal_nan=True) and not silent[2].any()
    assert panels[0].images[0].get_clim() == (0, 100)
    assert legend == ["not measured", "not measured in all 4 directions"]


def test_figures_of_a_whole_scan_and_of_one_without_any_frame(tmp_path):
    site = Site("Test site", Settings(width_m=20.0, height_m=10.0, spacing_m=10.0), 2)
    save_scan(site, simulate_scan(site, Settings()), tmp_path / "scan.csv")
    whole = read_scan(site, [tmp_path / "scan.csv"])
    _, values, silent, legend = scan_panels(figure_scan_rssi(site, whole))
    order = [[0, 1, 2], [5, 4, 3]]
    assert all(np.array_equal(values[i], whole.map_rssi[order, i]) and not silent[i].any() for i in range(4))
    assert legend == []
    (tmp_path / "silent.csv").write_text(f"#lorasim-scan,1\n#site,{site.id}\n1,1,0,0,,\n1,1,0,2,,\n", encoding="ascii")
    nothing = read_scan(site, [tmp_path / "silent.csv"])
    for figure in (figure_scan_rssi, figure_scan_coverage):
        fig = figure(site, nothing)
        save_figure(fig, tmp_path / "x.png")
    assert (tmp_path / "x.png").stat().st_size > 5000


def test_figures_of_the_device_map(tmp_path):
    site, scan = partial_scan(tmp_path)
    device_map = parse_device_map(make_device_map(site, scan))
    _, ny, nx = device_map.rssi.shape
    for figure, shown in ((figure_device_map_rssi, device_map.rssi),
                          (figure_device_map_uncertainty, np.sqrt(device_map.variance))):
        fig = figure(site, scan, device_map)
        panels = [ax for ax in fig.axes if ax.images]
        assert all(np.array_equal(ax.images[0].get_array(), grid) for ax, grid in zip(panels, shown, strict=True))
        assert panels[0].images[0].get_extent() == pytest.approx(
            [-10 / (nx - 1), 20 + 10 / (nx - 1), -5 / (ny - 1), 10 + 5 / (ny - 1)])
        # The station, node 4 (whole) and node 2 (partial), which never heard station 3.
        assert [line.get_xydata().tolist() for line in panels[0].lines] == [[[0, 0]], [[20, 10]], [[10, 0]]]
        assert [line.get_xydata().tolist() for line in panels[2].lines] == [[[0, 10]], [[20, 10]], []]
        legend = [text.get_text() for text in fig.legends[0].get_texts()]
        assert legend == ["node where the station was heard", "the same, not measured in all 4 directions"]
        assert device_map.id in fig.get_suptitle()
    # A station that is not usable has no values and does not set the colours.
    save_scan(site, [row for row in simulate_scan(site, Settings()) if row.split(",")[2] != "2"], tmp_path / "scan.csv")
    scan = read_scan(site, [tmp_path / "scan.csv"])
    device_map = parse_device_map(make_device_map(site, scan))
    fig = figure_device_map_rssi(site, scan, device_map)
    images = [ax.images[0] for ax in fig.axes if ax.images]
    assert np.isnan(np.ma.filled(images[1].get_array(), np.nan)).all() and images[0].get_clim()[1] < 0
    assert fig.legends[0].get_texts()[-1].get_text() == "station not usable"
    with warnings.catch_warnings():
        warnings.simplefilter("error")  # matplotlib warns when the layout does not fit
        save_figure(fig, tmp_path / "x.png")


def test_errors_cdf_and_markers(result):
    found = lines(figure_errors(result))
    x, y = found["CDF"][1].get_data()
    assert np.array_equal(x, np.sort(result.errors_m)) and np.allclose(y, np.arange(1, 31) / 30)
    assert np.allclose(found["mean"][1].get_xdata(), result.mean_error_m)
    assert np.allclose(found["90th percentile"][1].get_xdata(), result.p90_error_m)
    ax = found["CDF"][0]
    assert ax.get_xlabel() == "error (m)" and ax.get_ylabel() == "share of test points (-)"


def test_sweep_curves():
    sr = sweep(Settings(width_m=40, height_m=40, spacing_m=10, test_points=20), "k", values=[1, 2], seeds=[1])
    found = lines(figure_sweep(sr))
    assert np.allclose(found["mean error"][1].get_data(), ([1, 2], sr.mean_error_m))
    assert np.allclose(found["90th percentile"][1].get_data(), ([1, 2], sr.p90_error_m))
    ax = found["mean error"][0]
    assert "k" in ax.get_xlabel() and has_unit(ax.get_xlabel()) and ax.get_ylabel() == "error (m)"


def test_sweep_curves_follow_increasing_values():
    sr = SweepResult(parameter="spacing_m", values=[20.0, 2.0, 5.0], seeds=[1], mean_error_m=[30.0, 3.0, 8.0],
                     p90_error_m=[50.0, 6.0, 12.0])
    found = lines(figure_sweep(sr))
    assert np.allclose(found["mean error"][1].get_data(), ([2, 5, 20], [3, 8, 30]))
    assert np.allclose(found["90th percentile"][1].get_data(), ([2, 5, 20], [6, 12, 50]))


def test_png_size_and_identical_renders(result, tmp_path):
    first, second = tmp_path / "a.png", tmp_path / "b.png"
    save_figure(figure_map(result), first)
    save_figure(figure_map(result), second)
    assert first.read_bytes() == second.read_bytes()
    height, width = mpimg.imread(first).shape[:2]
    assert width >= 1000 and height >= 600
    small = figure_errors(result)
    small.set_size_inches(4, 2)
    save_figure(small, tmp_path / "small.png")
    height, width = mpimg.imread(tmp_path / "small.png").shape[:2]
    assert width >= 1000 and height >= 600
    with pytest.raises(OSError):
        save_figure(figure_errors(result), tmp_path / "missing" / "x.png")


def test_no_pyplot_imported():
    code = ("import sys; from lorasim import Settings, simulate; from lorasim import figures; "
            "r = simulate(Settings(width_m=20, height_m=20, spacing_m=10, test_points=5)); "
            "figures.figure_map(r); figures.figure_rssi(r); figures.figure_errors(r); "
            "print('matplotlib.pyplot' in sys.modules)")
    out = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, check=True,
                         cwd=Path(__file__).resolve().parents[1])
    assert out.stdout.strip() == "False"


PATHS = ("true", "now", "later")


def tracked(updates, width_m=80.0, height_m=50.0):
    """Two walks along the x axis, the first to the east; "now" is 3 m and "after 12.5 s" 1 m north of the person."""
    x = np.stack([np.linspace(10, 70, updates), np.linspace(70, 10, updates)])
    y = np.full(x.shape, 20.0)
    corners = ((0.0, 0.0), (width_m, 0.0), (0.0, height_m), (width_m, height_m))
    return SimpleNamespace(stations=corners, width_m=width_m, height_m=height_m, delay_s=12.5, interval_s=4.0,
                           time_s=(np.arange(updates) + 0.5) * 4.0, true_x=x, true_y=y, now_x=x, now_y=y + 3,
                           later_x=x, later_y=y + 1, mean_now_m=3.0, mean_later_m=1.0)


def by_gid(fig):
    ax = fig.axes[0]
    return {artist.get_gid(): artist for artist in (*ax.collections, *ax.get_lines()) if artist.get_gid()}


def arrows(fig):
    """``[(tail, head)]`` of the arrows on the map, in metres."""
    return [(np.array(t.xyann), np.array(t.xy)) for t in fig.axes[0].texts]


def distance_from_white(colour):
    return float(np.linalg.norm(1 - np.array(to_rgb(colour))))


@pytest.mark.parametrize("updates", [1, 20, 1800])
def test_track_shows_the_chosen_walk(updates, tmp_path):
    fig = figure_track(tracked(updates), 1)
    save_figure(fig, tmp_path / "walk.png")
    found = by_gid(fig)
    x = np.linspace(70, 10, updates)
    for name, y in (("true", 20), ("now", 23), ("later", 21)):
        assert len(found[name].get_segments()) == updates - 1
        if updates == 20:
            joined = np.array(found[name].get_segments())
            assert np.allclose(joined[:, 0, 0], x[:-1]) and np.allclose(joined[:, 1, 0], x[1:]), name
            assert np.allclose(joined[..., 1], y), name
            assert np.allclose(found[name].get_array()[:3], (2 / 60, 6 / 60, 10 / 60)), name  # minutes
        assert found[name].get_clim() == pytest.approx((0, updates * 4 / 60))
        assert np.allclose(found[f"start {name}"].get_data(), [[70], [y]])
        assert np.allclose(found[f"stop {name}"].get_data(), [[70 if updates == 1 else 10], [y]])
        assert (found[f"start {name}"].get_marker(), found[f"stop {name}"].get_marker()) == ("o", "s")
    assert np.allclose(found["dots now"].get_offsets(), np.column_stack([x, np.full(updates, 23)]))
    ax = fig.axes[0]
    assert ax.get_xlabel() == "x (m)" and ax.get_ylabel() == "y (m)" and ax.get_aspect() == 1.0
    assert "Walk 2 of 2" in fig.get_suptitle() and "after 12.5 s 1.0 m" in fig.get_suptitle()
    assert [t.get_text() for t in fig.legends[0].get_texts()] == ["true path", "now", "now, smoothed", "after 12.5 s",
                                                                  "start", "stop", "stations"]
    assert all(t.get_text() == "" for t in ax.texts)  # nothing is written on the map
    assert len(fig.axes) == 4 and "(min)" in fig.axes[-1].get_xlabel()  # the map and three time bars


def test_track_paths_darken_with_time():
    found = by_gid(figure_track(tracked(20)))
    for name in PATHS:
        found[name].update_scalarmappable()
        light = found[name].get_edgecolor()[:, :3].mean(axis=1)
        assert np.all(np.diff(light) < 0) and light[0] - light[-1] > 0.25, name


@pytest.mark.parametrize("highlight, y", [(None, 21), ("true", 20), ("now", 23), ("later", 21)])
def test_track_arrows_point_along_the_highlighted_path(highlight, y):
    for walk, east in ((0, 1), (1, -1)):
        found = arrows(figure_track(tracked(20), walk, highlight))
        assert len(found) >= 5
        for tail, head in found:
            assert tail[1] == pytest.approx(y) and head[1] == pytest.approx(y)
            assert (head[0] - tail[0]) * east > 0
        middles = [(tail[0] + head[0]) / 2 for tail, head in found]
        gaps = np.diff(middles) * east
        assert np.allclose(gaps, gaps[0]) and gaps[0] > 0  # evenly spread, in the order of the walk


def test_track_has_no_arrows_where_the_person_stands_still():
    # East for 40 m, still for ten updates while the results wander off by 20 m, then north for 20 m.
    result = tracked(31)
    x = np.concatenate([np.linspace(10, 50, 11), np.full(20, 50.0)])
    y = np.concatenate([np.full(21, 20.0), np.linspace(22, 40, 10)])
    away = np.zeros(31)
    away[11:20] = 20.0 * (np.arange(9) % 2)
    for name in PATHS:
        setattr(result, f"{name}_x", np.stack([x if name == "true" else x + away] * 2))
        setattr(result, f"{name}_y", np.stack([y, y]))
    found = arrows(figure_track(result, 0, "later"))
    assert len(found) >= 5
    for tail, head in found:
        assert max(tail[0], head[0]) < 51  # none on the way to x = 70 m and back
    still = tracked(12)
    for name in PATHS:
        setattr(still, f"{name}_x", np.full((2, 12), 30.0))
    assert arrows(figure_track(still)) == []


def test_track_smooths_only_the_drawn_line_now():
    # One position 24 m off, updates every 4 s, so up to three neighbours to either side. By hand, the weights are
    # 1 at the ends, (1, 2, 1) / 4 beside them, (1, 3, 4, 3, 1) / 12 one further in and, with r = sqrt(1 / 2),
    # (1 - r, 1, 1 + r, 2, 1 + r, 1, 1 - r) / 8 from the fourth position on.
    result = tracked(9)
    result.now_y = np.zeros((2, 9))
    result.now_y[0, 2] = 24.0
    fig = figure_track(result)
    joined = np.array(by_gid(fig)["now"].get_segments())
    drawn = np.append(joined[:, 0, 1], joined[-1, 1, 1])
    r = 0.5 ** 0.5
    assert np.allclose(drawn, [0, 6, 8, 3 * (1 + r), 3, 3 * (1 - r), 0, 0, 0])
    assert np.allclose(by_gid(fig)["dots now"].get_offsets()[:, 1], [0, 0, 24, 0, 0, 0, 0, 0, 0])
    y_axes = figure_track_time(result).axes[1]
    assert np.allclose(y_axes.get_lines()[1].get_ydata(), [0, 0, 24, 0, 0, 0, 0, 0, 0])
    result.now_y = np.zeros((2, 9))
    result.now_y[0, [0, 8]] = 12.0, 24.0  # the ends stay where they are and count alike for their neighbours
    joined = np.array(by_gid(figure_track(result))["now"].get_segments())
    assert np.allclose(joined[:3, 0, 1], [12, 3, 1]) and np.allclose(joined[-3:, 1, 1], [2, 6, 24])


@pytest.mark.parametrize("highlight", PATHS)
def test_track_highlight_pales_the_other_paths(highlight):
    found = by_gid(figure_track(tracked(20), 0, highlight))
    others = [name for name in PATHS if name != highlight]
    assert found[highlight].get_zorder() > max(found[name].get_zorder() for name in others)
    found["dots now"].update_scalarmappable()
    for artist in (found[name] for name in PATHS):
        artist.update_scalarmappable()
    seen = {"path": lambda name: found[name].get_edgecolor()[-1][:3],
            "start": lambda name: found[f"start {name}"].get_markeredgecolor(),
            "stop": lambda name: found[f"stop {name}"].get_markerfacecolor()}
    for what, colour in seen.items():
        strong = distance_from_white(colour(highlight))
        for name in others:
            assert 0.05 < distance_from_white(colour(name)) < 0.4 * strong, (what, name)
    time_fig = figure_track_time(tracked(20), 0, highlight)
    for ax in time_fig.axes:
        strength = dict(zip(PATHS, (distance_from_white(ln.get_color()) for ln in ax.get_lines()), strict=True))
        assert all(0.05 < strength[name] < 0.4 * strength[highlight] for name in others)


def drawn_sizes(fig, width_in, height_in):
    """Draws ``fig`` at this size, as the window does after resizing its canvas; the height of a time bar in inches and
    the sizes in points on the map: every mark, every line and the arrows."""
    fig.set_size_inches(width_in, height_in)
    FigureCanvasAgg(fig).draw()
    ax = fig.axes[0]
    marks = [ln.get_markersize() for ln in ax.get_lines()]
    lines = [by_gid(fig)[name].get_linewidth()[0] for name in PATHS]
    arrow = ax.texts[0].arrow_patch.get_mutation_scale()
    return fig.axes[1].get_window_extent().height / fig.dpi, [*marks, *lines, arrow]


def test_track_marks_shrink_with_the_drawn_map_and_grow_back():
    fig = figure_track(tracked(20, 100.0, 100.0))
    bar, full = drawn_sizes(fig, *fig.get_size_inches())
    _, usual = drawn_sizes(fig, 6.11, 7.52)  # the canvas of the window at its default size
    _, small = drawn_sizes(fig, 5.27, 4.82)  # and at its smallest
    _, again = drawn_sizes(fig, 6.11, 7.52)
    assert full == usual == again and max(full) == 24.0
    assert all(0.4 * a <= b < 0.7 * a for a, b in zip(full, small, strict=True))
    assert bar == pytest.approx(0.2, abs=0.03)


@pytest.mark.parametrize("width, height", [(200.0, 20.0), (20.0, 200.0)])
def test_track_marks_and_time_bars_of_a_narrow_site(width, height):
    result = tracked(20, width, height)
    result.true_y = result.now_y = result.later_y = np.full((2, 20), 10.0)
    fig = figure_track(result)
    for size in (tuple(fig.get_size_inches()), (6.11, 7.52), (5.27, 4.82)):
        bar, sizes = drawn_sizes(fig, *size)
        assert bar < 0.23 and max(sizes) < 0.7 * 24


def test_track_over_time():
    fig = figure_track_time(tracked(20), 1)
    assert [ax.get_ylabel() for ax in fig.axes] == ["x (m)", "y (m)"]
    assert fig.axes[0].get_xlabel() == "" and fig.axes[1].get_xlabel() == "time since the start (min)"
    for label, y in (("true path", 20), ("now", 23), ("after 12.5 s", 21)):
        for ax, values in zip(fig.axes, (np.linspace(70, 10, 20), np.full(20, y)), strict=True):
            line = next(ln for ln in ax.get_lines() if ln.get_label() == label)
            assert np.allclose(line.get_xdata()[:2], (2 / 60, 6 / 60)) and np.allclose(line.get_ydata(), values)
    assert [t.get_text() for t in fig.legends[0].get_texts()] == ["true path", "now", "after 12.5 s"]
    alone = figure_track_time(tracked(1), 0, "true")
    dots = alone.axes[0].get_lines()  # nested, also with one highlighted: the smaller dots lie on the larger ones
    assert [ln.get_zorder() for ln in dots] == sorted(ln.get_zorder() for ln in dots)
    assert [ln.get_markersize() for ln in dots] == sorted((ln.get_markersize() for ln in dots), reverse=True)
    assert all(ln.get_marker() == "o" and ln.get_markersize() > 0 for ax in alone.axes for ln in ax.get_lines())


def test_track_over_time_the_highlighted_true_path_leaves_the_pale_lines_visible():
    """The delayed path runs 1 m beside the true one: with the true path on top its pale line must still be seen."""
    fig = figure_track_time(tracked(20, 100.0, 100.0), 0, "true")
    agg = FigureCanvasAgg(fig)
    agg.draw()
    ax = fig.axes[1]
    later = ax.get_lines()[2]
    column, row = ax.transData.transform((later.get_xdata()[10], later.get_ydata()[10]))
    pixels = np.asarray(agg.buffer_rgba())[::-1, :, :3] / 255  # rows from below, as in the figure's coordinates
    near = pixels[round(row) - 2:round(row) + 3, round(column)]
    assert np.abs(near - to_rgb(later.get_color())).max(axis=1).min() < 0.02


@pytest.mark.parametrize("draw", [figure_track, figure_track_time])
def test_track_refuses_an_unknown_walk_or_highlight(draw):
    for walk in (-1, 2, 0.0):
        with pytest.raises(ValueError, match="walk"):
            draw(tracked(5), walk)
    for highlight in ("wknn", "", "Now", 1):
        with pytest.raises(ValueError, match="highlight"):
            draw(tracked(5), 0, highlight)


@pytest.mark.parametrize("canvas", [None, (470, 740)], ids=["own size", "narrow canvas beside the table"])
@pytest.mark.parametrize("width, height", [(100.0, 100.0), (300.0, 60.0), (400.0, 20.0), (40.0, 150.0)])
def test_track_map_nothing_is_cut_off_or_overlaps(width, height, canvas):
    fig = figure_track(tracked(20, width, height))
    if canvas is not None:
        fig.set_size_inches(canvas[0] / 100, canvas[1] / 100)
    agg = FigureCanvasAgg(fig)
    agg.draw()
    renderer = agg.get_renderer()
    boxes = [fig.legends[0].get_window_extent(), fig._suptitle.get_window_extent(renderer),
             *(ax.get_tightbbox(renderer) for ax in fig.axes)]
    for i, box in enumerate(boxes):
        assert box.x0 >= 0 and box.x1 <= fig.bbox.width and box.y0 >= 0 and box.y1 <= fig.bbox.height, i
        for k, other in enumerate(boxes[:i]):
            across = min(box.x1, other.x1) - max(box.x0, other.x0)
            assert across <= 1 or min(box.y1, other.y1) - max(box.y0, other.y0) <= 1, (k, i)
    ax = fig.axes[0].get_window_extent()
    assert max(ax.width, ax.height) > 350  # three quarters of the narrow canvas


def walk_result(width=100.0, height=100.0, live=True):
    """Of 40 updates of 6 s: 10 along the lower edge, 10 without a known position, a pause of 10 at checkpoint 4, 10 to
    checkpoint 5, which lies where 1 does. The live route is 3 m and the corrected 1 m beside the known one; in the
    updates 5 and 7 the corrected one is missing."""
    known = np.full((40, 2), np.nan)
    known[:10] = np.column_stack([(np.arange(10) + 0.5) * width / 10, np.zeros(10)])
    known[20:30] = 0, height
    known[30:] = np.column_stack([np.zeros(10), height * (1 - (np.arange(10) + 0.5) / 10)])
    walk = Walk(map_id=None, period_ms=6000, frames=1, duration_s=240.0, rssi=np.zeros((40, 4)),
                live=np.nan_to_num(known, nan=20.0) + (0, 3) if live else np.full((40, 2), np.nan), known=known,
                facing=np.full(40, np.nan),
                presses=[Press(0, 1, 0.0, 0.0), Press(60_000, 2, width, 0.0), Press(120_000, 4, 0.0, height),
                         Press(180_000, 4, 0.0, height), Press(240_000, 5, 0.0, 0.0)])
    corrected = np.nan_to_num(known, nan=20.0) + (1, 0)
    corrected[[5, 7]] = np.nan
    stations = np.array([(0, 0), (width, 0), (0, height), (width, height)])
    return (SimpleNamespace(name="Garden"), SimpleNamespace(width_m=width, height_m=height, stations=stations),
            WalkResult(walk, corrected))


def test_walk_figure():
    shown = walk_result()
    fig = figure_walk(*shown)
    ax = fig.axes[0]
    known = next(c for c in ax.collections if c.get_gid() == "known")
    # A gap where checkpoint 3 was not pressed.
    assert [s.tolist() for s in known.get_segments()] == [[[0, 0], [100, 0]], [[0, 100], [0, 0]]]
    drawn = {ln.get_gid(): ln for ln in ax.get_lines()}
    assert np.array_equal(drawn["live"].get_xydata(), shown[2].live)
    assert np.array_equal(drawn["corrected"].get_xydata(), shown[2].corrected, equal_nan=True)
    # The position between two gaps has no line, so it has a dot.
    assert np.flatnonzero(drawn["corrected"].get_markevery()).tolist() == [6]
    # Width and pattern tell the routes apart without any colour.
    assert known.get_linewidths()[0] > 2 * drawn["corrected"].get_linewidth() > 4 * drawn["live"].get_linewidth()
    assert drawn["live"].is_dashed() and not drawn["corrected"].is_dashed()
    texts = [t.get_text() for t in ax.texts]
    assert {"1, 5", "2", "4"} <= set(texts) and "3" not in texts
    title = fig.get_suptitle()
    for words in ("Garden, 4.0 min", "live 3.0 m, corrected 1.0 m", "not pressed: checkpoint 3"):
        assert words in title
    assert [t.get_text() for t in ax.get_legend().get_texts()] == ["known route", "live route", "corrected route",
                                                                  "checkpoints pressed", "stations"]


@pytest.mark.parametrize("beside", [(3.0, 5.0), (3.0, 1.5), (-3.0, 5.0), (0.0, 0.0)])
def test_a_checkpoint_near_a_station_leaves_its_name_free(beside):
    site, device_map, result = walk_result()
    device_map.stations[:] += 50, 30  # away from the edges
    x, y = device_map.stations[0] + beside
    result.walk.presses[:] = [Press(0, 1, x, y), Press(60_000, 2, x + 40, y)]
    fig = figure_walk(site, device_map, result)
    agg = FigureCanvasAgg(fig)
    agg.draw()
    ax = fig.axes[0]
    name, number = (next(t for t in ax.texts if t.get_text() == text).get_window_extent() for text in ("s1", "1"))
    assert not name.overlaps(number)
    px, py = ax.transData.transform((x, y))
    assert not name.padded(4).contains(px, py)


def test_a_wrapped_title_has_a_margin():
    shown = walk_result(30.0, 150.0)
    presses = shown[2].walk.presses
    presses[:] = [press._replace(number=press.number + 100 + 38 * (i > 1)) for i, press in enumerate(presses)]
    for draw in (figure_walk, figure_walk_errors):
        fig = draw(*shown)
        agg = FigureCanvasAgg(fig)
        agg.draw()
        box = fig._suptitle.get_window_extent(agg.get_renderer())
        assert 0.8 * fig.bbox.width < box.width < 0.97 * fig.bbox.width


def test_walk_errors_figure():
    fig = figure_walk_errors(*walk_result())
    ax = fig.axes[0]
    # The grey of the first minute shows through the hatching of the updates without a known position.
    assert ax.collections[0].get_hatch() and not ax.collections[0].get_facecolor().size
    drawn = {ln.get_gid(): ln for ln in ax.get_lines()}
    expected = np.where((np.arange(40) < 10) | (np.arange(40) >= 20), 3.0, np.nan)
    assert np.allclose(drawn["live"].get_ydata(), expected, equal_nan=True)
    assert drawn["live"].get_xdata()[:2] == pytest.approx((0.05, 0.15))
    names = [t.get_text() for t in fig.legends[0].get_texts()]
    assert names == ["live route, mean 3.0 m", "corrected route, mean 1.0 m", "first 60 s, not counted",
                     "known position missing"]
    top = ax.child_axes[0]
    assert [t.get_text() for t in top.get_xticklabels()] == ["1", "2", "4", "5"]
    assert top.get_xticks() == pytest.approx([0, 1, 2, 4])


def test_walk_errors_without_a_press_during_the_recording():
    """A recording without an end lasts until its last frame; the presses may come later."""
    site, device_map, result = walk_result()
    late = [press._replace(time_ms=press.time_ms + 230_000) for press in result.walk.presses]
    result.walk.presses[:] = late
    ax = figure_walk_errors(site, device_map, result).axes[0]
    assert [t.get_text() for t in ax.child_axes[0].get_xticklabels()] == ["1"]  # at 230 s of 240 s
    result.walk.presses[:] = late[1:]
    assert not figure_walk_errors(site, device_map, result).axes[0].child_axes
    # A walk ended by its last press, at a time whose minutes are rounded in two ways.
    walk = dataclasses.replace(result.walk, duration_s=239.981, presses=[Press(239_981, 5, 0.0, 0.0)])
    ax = figure_walk_errors(site, device_map, WalkResult(walk, result.corrected)).axes[0]
    assert [t.get_text() for t in ax.child_axes[0].get_xticklabels()] == ["5"]


def test_walk_figures_without_live_positions_and_without_presses():
    site, device_map, result = walk_result(live=False)
    ax = figure_walk(site, device_map, result).axes[0]
    assert "live route" not in [t.get_text() for t in ax.get_legend().get_texts()]
    result.walk.presses.clear()
    result.walk.known[:] = np.nan
    for draw in (figure_walk, figure_walk_errors):
        fig = draw(site, device_map, result)
        assert "no error: the known position is missing" in fig.get_suptitle()
        FigureCanvasAgg(fig).draw()


@pytest.mark.parametrize("draw", [figure_walk, figure_walk_errors])
@pytest.mark.parametrize("width, height", [(100.0, 100.0), (300.0, 30.0), (30.0, 150.0)])
@pytest.mark.parametrize("missing", [1, 39])
def test_walk_figures_nothing_is_cut_off_or_overlaps(draw, width, height, missing):
    shown = walk_result(width, height)
    if missing > 1:  # a long name and numbers of three digits
        shown[0].name = "W" * 40
        presses = shown[2].walk.presses
        presses[:] = [press._replace(number=press.number + 100 + (missing - 1) * (i > 1))
                      for i, press in enumerate(presses)]
    assert len(shown[2].walk.points_missing) == missing
    fig = draw(*shown)
    agg = FigureCanvasAgg(fig)
    agg.draw()
    renderer = agg.get_renderer()
    legend = (fig.legends or [fig.axes[0].get_legend()])[0]
    legend.set_in_layout(False)
    boxes = [fig._suptitle.get_window_extent(renderer), legend.get_window_extent(renderer),
             fig.axes[0].get_tightbbox(renderer)]
    for i, box in enumerate(boxes):
        assert box.x0 >= 0 and box.x1 <= fig.bbox.width and box.y0 >= 0 and box.y1 <= fig.bbox.height, i
        for other in boxes[:i]:
            assert (min(box.x1, other.x1) - max(box.x0, other.x0) <= 1
                    or min(box.y1, other.y1) - max(box.y0, other.y0) <= 1), i
