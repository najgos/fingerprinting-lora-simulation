"""Tests of the figures of a real site: what they show, for files and for a canvas of any size."""
import dataclasses
import functools
import itertools
import warnings
from types import SimpleNamespace

import numpy as np
import pytest
from matplotlib.backends.backend_agg import FigureCanvasAgg
from matplotlib.collections import LineCollection
from matplotlib.colors import to_rgb
from matplotlib.text import Text

from lorasim import Settings, figure_layout
from lorasim.corrected_route import WalkResult
from lorasim.device_map import make_device_map, parse_device_map
from lorasim.figures import save_figure
from lorasim.recordings import read_scan
from lorasim.routes import Route, make_lines, make_route
from lorasim.site_figures import (
    NODE_ARROW_COLOUR,
    ROUTE_COLOURS,
    figure_device_map_rssi,
    figure_device_map_uncertainty,
    figure_scan_coverage,
    figure_scan_rssi,
    figure_site,
    figure_walk,
    figure_walk_errors,
    figure_walk_time,
)
from lorasim.sites import Site
from lorasim.virtual_receiver import save_scan, simulate_scan
from lorasim.walk_recordings import Press, Walk

ROUTES = ("true", "now", "later")
USUAL, SMALLEST = (1000, 580), (400, 300)  # of the canvas in the window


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


def by_gid(fig):
    ax = fig.axes[0]
    return {artist.get_gid(): artist for artist in (*ax.collections, *ax.get_lines()) if artist.get_gid()}


def drawn(fig, size_px=None):
    """The pixels of ``fig``, of the size given."""
    if size_px is not None:
        fig.set_size_inches(size_px[0] / 100, size_px[1] / 100)
    agg, layout = FigureCanvasAgg(fig), fig.get_layout_engine()
    layout.execute(fig)  # draw() would hide a ValueError of the layout
    fig.set_layout_engine("none")
    agg.draw()
    fig.set_layout_engine(layout)
    return np.asarray(agg.buffer_rgba())[:, :, :3].copy()


def legend_texts(fig):
    return [t.get_text() for t in (fig.legends or [fig.axes[0].get_legend()])[0].get_texts()]




def segments(fig, name):
    return [s.tolist() for s in by_gid(fig)[name].get_segments()]


def test_walk_figure_shows_the_routes_like_a_tracked_walk():
    shown = walk_result()
    fig = figure_walk(*shown)
    found = by_gid(fig)
    known = np.array(segments(fig, "true"))
    # A gap where checkpoint 3 was not pressed; no line where the person stood at checkpoint 4.
    walked = known[np.hypot(*(known[:, 1] - known[:, 0]).T) > 0]
    assert walked[0, 0].tolist() == [0, 0] and walked[9, 1].tolist() == [100, 0]
    assert walked[10, 0].tolist() == [0, 100] and walked[-1, 1].tolist() == [0, 0] and len(walked) == 20
    # The time of the presses, not that of the updates, shades the known route: the second leg begins at minute 3.
    begins = found["true"].get_array()
    assert begins[0] == 0 and begins[known[:, 0].tolist().index([0, 100])] == 2 and max(begins) == pytest.approx(3.9)
    assert found["true"].get_clim() == found["now"].get_clim() == found["later"].get_clim() == (0, 4)
    # Of the 40 corrected positions 5 and 7 are missing: 4 + 32 lines, and a dot at 6, which has none.
    corrected = np.array(segments(fig, "later"))
    assert len(corrected) == 4 + 1 + 31
    short = np.hypot(*(corrected[:, 1] - corrected[:, 0]).T) < 0.01
    assert np.flatnonzero(short[:6]).tolist() == [4] and np.allclose(corrected[4, 0], shown[2].corrected[6])
    # One collection for every route, whose colours darken.
    timed = [c.get_gid() for c in fig.axes[0].collections if isinstance(c, LineCollection)]
    assert sorted(timed) == sorted(ROUTES)
    for name in ROUTES:
        found[name].update_scalarmappable()
        light = found[name].get_edgecolor()[:, :3].mean(axis=1)
        assert (np.diff(light) <= 0).all() and light[0] - light[-1] > 0.2, name
    assert np.array_equal(found["dots now"].get_offsets(), shown[2].live)
    assert found["start true"].get_xydata().tolist() == found["stop true"].get_xydata().tolist() == [[0, 0]]
    assert (found["start now"].get_marker(), found["stop now"].get_marker()) == ("o", "s")
    assert [t.get_text() for t in fig.axes[0].texts if t.get_text()] == ["1, 5", "2", "4"]
    assert legend_texts(fig) == ["known route", "live", "live, smoothed", "corrected", "start", "stop", "stations"]
    assert [ax.get_ylabel() for ax in fig.axes[1:]] == ["known route", "live", "corrected"]
    assert "(min)" in fig.axes[-1].get_xlabel()
    title = fig.get_suptitle()
    for words in ("Garden, 4.0 min", "live 3.0 m, corrected 1.0 m", "not pressed: checkpoint 3"):
        assert words in title


@pytest.mark.parametrize("size_px", [None, USUAL])
@pytest.mark.parametrize("numbers, walked_y", [((1, 2, 4), 0), ((1, 3, 4), 30)])
def test_the_marks_of_the_known_route_stand_at_the_first_and_the_last_press(numbers, walked_y, size_px):
    """Also where the checkpoint next to it was not pressed, so that no line leads there."""
    site, device_map, result = walk_result(300.0, 30.0)
    places = {1: (0, 0), 2: (300, 0), 3: (300, 30), 4: (0, 30)}
    result.walk.presses[:] = [Press(60_000 * number, number, *places[number]) for number in numbers]
    for highlight in (None, "true"):
        fig = figure_walk(site, device_map, result, highlight, size_px=size_px)
        found = by_gid(fig)
        assert found["start true"].get_xydata().tolist() == [[0, 0]]
        assert found["stop true"].get_xydata().tolist() == [[0, 30]]
        # The line still shows the one leg that is known.
        known = np.concatenate(segments(fig, "true"))
        assert set(known[:, 1]) == {walked_y} and np.ptp(known[:, 0]) == 300
        drawn(fig)


def test_walk_figure_does_not_smooth_over_a_gap():
    site, device_map, result = walk_result()
    live = np.full((40, 2), 10.0)
    live[:6, 1] = 0, 0, 24, np.nan, 12, 40
    live[6:] = np.nan
    walk = dataclasses.replace(result.walk, period_ms=4000, live=live)
    fig = figure_walk(site, device_map, WalkResult(walk, result.corrected))
    # By hand: only the second point has neighbours on both sides, with the weights (1, 2, 1) / 4.
    assert np.allclose(segments(fig, "now"), [[(10, 0), (10, 6)], [(10, 6), (10, 24)], [(10, 12), (10, 40)]])
    assert by_gid(fig)["stop now"].get_xydata().tolist() == [[10, 40]]


def test_a_position_between_two_gaps_is_seen():
    site, device_map, result = walk_result()
    result.corrected[:] = np.nan
    result.corrected[[3, 20, 39]] = (30, 30), (50.3, 50.3), (70, 70)
    fig = figure_walk(site, device_map, result, size_px=USUAL)
    pixels = drawn(fig)
    x, y = fig.axes[0].transData.transform((50.3, 50.3))
    colour = pixels[len(pixels) - 1 - round(y), round(x)] / 255
    assert colour[0] > 0.8 and colour[2] < 0.3  # orange


def test_a_long_walk_has_fewer_shades_but_its_whole_way():
    site, device_map, result = walk_result()
    n = 7000
    corrected = np.column_stack([np.linspace(0, 100, n), np.arange(n) % 2])
    walk = dataclasses.replace(result.walk, rssi=np.zeros((n, 4)), live=corrected, known=corrected, presses=[],
                               duration_s=n * 6.0)
    lines = by_gid(figure_walk(site, device_map, WalkResult(walk, corrected)))["later"].get_segments()
    assert 2000 < len(lines) <= 3000
    assert np.array_equal(np.concatenate([lines[0][:1], *(line[1:] for line in lines)]), corrected)


@pytest.mark.parametrize("draw", [figure_walk, figure_walk_time])
def test_walk_highlight(draw):
    def strength(colour):
        return float(np.linalg.norm(1 - np.array(to_rgb(colour))))

    def colours(fig):
        if draw is figure_walk_time:
            return {line.get_gid(): line.get_color() for line in fig.axes[0].get_lines()}
        for name in ROUTES:
            by_gid(fig)[name].update_scalarmappable()
        return {name: by_gid(fig)[name].get_edgecolor()[-1][:3] for name in ROUTES}

    shown = walk_result()
    pictures = [drawn(draw(*shown, size_px=USUAL))]
    for highlight in ROUTES:
        fig = draw(*shown, highlight, size_px=USUAL)
        pictures.append(drawn(fig))
        found = {name: strength(colour) for name, colour in colours(fig).items()}
        assert all(0.05 < found[name] < 0.4 * found[highlight] for name in ROUTES if name != highlight)
    assert all((a != b).any() for a, b in itertools.combinations(pictures, 2))
    with pytest.raises(ValueError, match="highlight"):
        draw(*shown, "live")
    # What the walk does not have cannot be highlighted: then nothing is pale.
    shown = walk_result(live=False)
    assert np.array_equal(drawn(draw(*shown, "now", size_px=USUAL)), drawn(draw(*shown, size_px=USUAL)))


@pytest.mark.parametrize("size_px", [USUAL, SMALLEST])
def test_a_walk_that_ends_at_its_start_shows_the_ring_around_the_square(size_px):
    fig = figure_walk(*walk_result(), size_px=size_px)
    drawn(fig)
    found = by_gid(fig)
    ring, square = found["start true"], found["stop true"]
    inside = ring.get_markersize() - ring.get_markeredgewidth()
    assert inside > 2 ** 0.5 * square.get_markersize() + square.get_markeredgewidth()
    # The live route ends where it began too, but the corrected one has its square of full size when it does not.
    site, device_map, result = walk_result()
    result.corrected[-1] = 60, 60
    fig = figure_walk(site, device_map, result, size_px=size_px)
    drawn(fig)
    found = by_gid(fig)
    assert found["stop later"].get_markersize() == found["start later"].get_markersize()


def test_walk_figures_without_live_positions_and_without_presses():
    site, device_map, result = walk_result(live=False)
    fig = figure_walk(site, device_map, result)
    assert legend_texts(fig) == ["known route", "corrected", "start", "stop", "stations"] and len(fig.axes) == 3
    result.walk.presses.clear()
    result.walk.known[:] = np.nan
    for size_px in (None, USUAL, SMALLEST):
        for draw in (figure_walk, figure_walk_time, figure_walk_errors):
            fig = draw(site, device_map, result, size_px=size_px)
            drawn(fig)
            if draw is not figure_walk_time:
                assert "no error: the known position is" in fig.get_suptitle()
        assert legend_texts(figure_walk_time(site, device_map, result, size_px=size_px)) == ["corrected"]


def one_update():
    """A walk of a single update, during which checkpoint 1 was pressed."""
    site, device_map, result = walk_result()
    walk = dataclasses.replace(result.walk, rssi=np.zeros((1, 4)), live=np.array([[30.0, 40.0]]), duration_s=6.0,
                               known=np.full((1, 2), np.nan), facing=np.full(1, np.nan),
                               presses=result.walk.presses[:1])
    return site, device_map, WalkResult(walk, np.array([[60.0, 70.0]]))


@pytest.mark.parametrize("size_px", [None, USUAL, SMALLEST])
def test_a_walk_of_one_update(size_px):
    fig = figure_walk(*one_update(), size_px=size_px)
    drawn(fig)
    assert by_gid(fig)["stop now"].get_xydata().tolist() == [[30, 40]]
    assert [t.get_text() for t in fig.axes[0].texts] == ["1"]
    fig = figure_walk_time(*one_update(), size_px=size_px)
    drawn(fig)
    assert all(line.get_marker() == "o" for line in fig.axes[0].get_lines())


def test_walk_over_time():
    shown = walk_result()
    fig = figure_walk_time(*shown)
    assert [ax.get_ylabel() for ax in fig.axes] == ["x (m)", "y (m)"]
    assert fig.axes[1].get_xlabel() == "time since the start (min)" and fig.axes[0].get_xlim() == (0, 4)
    assert legend_texts(fig) == ["known route", "live", "corrected"]
    known, live, corrected = fig.axes[1].get_lines()
    # From press to press, with a break between those of checkpoint 2 and 4.
    minutes, y = known.get_data()
    assert np.interp([0.5, 2.5, 3.5], minutes[~np.isnan(y)], y[~np.isnan(y)]) == pytest.approx([0, 100, 50])
    assert minutes[np.flatnonzero(np.isnan(y)) - 1] == 1 and minutes[np.flatnonzero(np.isnan(y)) + 1] == 2
    assert np.array_equal(live.get_ydata(), shown[2].live[:, 1]) and live.get_xdata()[:2] == pytest.approx((0.05, 0.15))
    assert np.array_equal(corrected.get_ydata(), shown[2].corrected[:, 1], equal_nan=True)
    assert np.flatnonzero(corrected.get_markevery()).tolist() == [6]  # it has no line
    assert "not pressed: checkpoint 3" in fig.get_suptitle()


# --- the site ---------------------------------------------------------------------------------------------------------

def test_site_figure():
    site = Site("Garden", Settings(width_m=20.0, height_m=10.0, spacing_m=10.0), 2)
    route = make_route(site, [(5, 5), (15, 5), (5, 5)])
    fig = figure_site(site, make_lines(site, 5.0), route, size_px=USUAL)
    drawn(fig)
    ax = fig.axes[0]
    # Line by line, every other one backwards.
    assert ax.lines[0].get_xydata().tolist() == [[0, 0], [10, 0], [20, 0], [20, 10], [10, 10], [0, 10]]
    found = by_gid(fig)
    assert found["route"].get_xydata().tolist() == [[5, 5], [15, 5], [5, 5]]
    assert len(found["refresh"].get_xydata()) == len(make_lines(site, 5.0).points)
    seen = [t.get_text() for t in ax.texts if t.get_text() and t.get_visible()]
    assert {"s1", "s2", "s3", "s4", "1, 3", "2"} <= set(seen)
    assert legend_texts(fig) == ["area", "nodes in scan order", "refresh route", "route", "stations"]
    assert fig.get_suptitle() == "Garden: 20 m x 10 m, 6 nodes"
    assert legend_texts(figure_site(site)) == ["area", "nodes in scan order", "stations"]


def test_site_figure_leaves_out_numbers_without_room_but_no_name_of_a_station():
    site = Site("Garden", Settings(width_m=100.0, height_m=100.0, spacing_m=2.0), 2)
    route = Route(np.random.default_rng(1).uniform(0, 100, (300, 2)))
    fig = figure_site(site, make_lines(site, 1.0), route, size_px=SMALLEST)
    drawn(fig)
    shown = {t.get_text() for t in fig.axes[0].texts if t.get_text() and t.get_visible()}
    hidden = [t for t in fig.axes[0].texts if t.get_text() and not t.get_visible()]
    assert {"s1", "s2", "s3", "s4"} <= shown and hidden


# --- a canvas of any size ---------------------------------------------------------------------------------------------

SHAPES = [(60.0, 40.0), (100.0, 100.0), (40.0, 20.0), (20.0, 60.0), (300.0, 100.0)]


@functools.cache
def scanned(width, height, folder):
    """A site with stations a little beside the corners, one of them outside the area, a long name, a scan with nodes
    that are missing, partial or without any frame, and the map of the whole scan."""
    stations = ((0.0, 0.0), (width, 0.0), (-3.0, height), (width - 2, height - 2))
    site = Site("The long name of a site in 40 characters", Settings(
        width_m=width, height_m=height, spacing_m=max(width, height) / 5, stations=stations), 1)
    rows = simulate_scan(site, Settings())
    save_scan(site, rows, folder / "whole.csv")
    device_map = parse_device_map(make_device_map(site, read_scan(site, [folder / "whole.csv"])))
    kept = [row for row in rows if not row.startswith(("2,", "3,4,")) and not (
        row.startswith("4,") and row.split(",")[2] == "1")]
    save_scan(site, kept, folder / "part.csv")
    return site, read_scan(site, [folder / "part.csv"]), device_map


def canvas_pictures(width, height, folder):
    """``{name: (make(size_px=...), least share of the plots together, least share of the largest)}``"""
    site, scan, device_map = scanned(width, height, folder)
    route = make_route(site, np.array([(0, 0), (1, 0), (1, 1), (0.5, 0.5), (0, 1), (0, 0)]) * (width, height))
    walk = walk_result(width, height)
    named = (site, *walk[1:])
    # Of the same shape, with numbers of three digits, pressed every 5 s.
    presses = [Press(5000 * i, 100 + i, *place) for i, place in enumerate(
        np.random.default_rng(2).uniform(0, (width, height), (48, 2)).tolist())]
    crossing = WalkResult(dataclasses.replace(walk[2].walk, presses=presses), walk[2].corrected)
    pictures = {"site": (functools.partial(figure_site, site, make_lines(site, 10.0), route), 0.75, 0.7),
                "site alone": (functools.partial(figure_site, site), 0.75, 0.7)}
    pictures["scan rssi"] = functools.partial(figure_scan_rssi, site, scan), 0.65, 0
    pictures["map uncertainty"] = functools.partial(figure_device_map_uncertainty, site, scan, device_map), 0.65, 0
    pictures["opened map rssi"] = functools.partial(figure_device_map_rssi, site, None, device_map), 0.65, 0
    if (width, height) == (60, 40):
        pictures["scan coverage"] = functools.partial(figure_scan_coverage, site, scan), 0.65, 0
    for draw in (figure_walk, figure_walk_time, figure_walk_errors):
        for name, shown in {"": named, " crossing": (site, walk[1], crossing), " short": one_update()}.items():
            if (name != " short" or (width, height) == (100, 100)) and (name or draw is not figure_walk_errors):
                pictures[draw.__name__ + name] = functools.partial(draw, *shown), 0.75, 0.7
    return pictures


@pytest.fixture
def texts_drawn(monkeypatch):
    """All texts drawn since the list was cleared, whatever they belong to."""
    seen, draw = [], Text.draw

    def record(self, renderer, *args, **options):
        if self.get_visible() and self.get_text().strip():
            seen.append(self)
        return draw(self, renderer, *args, **options)

    monkeypatch.setattr(Text, "draw", record)
    return seen


def assert_fits(fig, texts, where):
    """Nothing sticks out of the figure and no text lies over another one or, on a map, over the legend."""
    renderer, frame = fig._get_renderer(), fig.bbox
    needed = fig.get_tightbbox(renderer)
    width, height = fig.get_size_inches()
    assert min(needed.x0, needed.y0, width - needed.x1, height - needed.y1) > -0.01, where
    boxes = [(text.get_text(), text.get_window_extent(renderer)) for text in texts]
    for i, (text, box) in enumerate(boxes):
        assert box.x0 >= -1 and box.y0 >= -1 and box.x1 <= frame.x1 + 1 and box.y1 <= frame.y1 + 1, (where, text)
        for other, there in boxes[:i]:
            across = min(box.x1, there.x1) - max(box.x0, there.x0)
            assert across <= 1 or min(box.y1, there.y1) - max(box.y0, there.y0) <= 1, (where, text, other)
    legend = fig.axes[0].get_legend()
    if legend is not None:
        box = legend.get_window_extent(renderer)
        for ax in fig.axes:
            assert not box.padded(-1).overlaps(ax.get_window_extent(renderer)), where


@pytest.mark.parametrize("width, height", SHAPES)
def test_pictures_fill_a_canvas_and_nothing_is_cut_off_or_overlaps(width, height, texts_drawn, tmp_path):
    for name, (make, together, largest) in canvas_pictures(width, height, tmp_path).items():
        fig = make(size_px=USUAL)
        texts_drawn.clear()
        first = drawn(fig)
        assert_fits(fig, texts_drawn, name)
        assert first.shape == (580, 1000, 3)
        boxes = [ax.get_position() for ax in fig.axes]
        span = max(max(b.x1 for b in boxes) - min(b.x0 for b in boxes),
                   max(b.y1 for b in boxes) - min(b.y0 for b in boxes))
        assert span >= together and max(max(b.width, b.height) for b in boxes) >= largest, name
        assert "\n" not in fig.get_suptitle()
        # The window resizes the canvas while the picture is shown.
        for size_px in (SMALLEST, *([(600, 700), (1500, 900)] if width == 100 else []), USUAL):
            texts_drawn.clear()
            pixels = drawn(fig, size_px)
            assert_fits(fig, texts_drawn, (name, size_px))
            if name == "figure_walk":  # no number is missing, although stations, marks and routes stand close
                assert {"1, 5", "2", "4"} <= {text.get_text() for text in texts_drawn}, size_px
        assert np.abs(pixels.astype(int) - first).max() <= 3, name  # the same but for rounding


def test_the_layout_does_not_depend_on_the_size_a_picture_had_before(tmp_path):
    def places(fig, size_px):
        fig.set_size_inches(size_px[0] / 100, size_px[1] / 100)
        fig.get_layout_engine().execute(fig)
        return [ax.get_position().bounds for ax in (*fig.axes, *fig.axes[0].child_axes)], [
            label.get_text() for ax in (*fig.axes, *fig.axes[0].child_axes) for label in ax.get_xticklabels()]

    for name, (make, *_) in canvas_pictures(60.0, 40.0, tmp_path).items():
        resized = make(size_px=USUAL)
        places(resized, USUAL)
        for size_px in (SMALLEST, (1500, 900), (1000, 300), (1000, 430), USUAL):
            assert places(resized, size_px) == places(make(size_px=size_px), size_px), (name, size_px)


@pytest.mark.parametrize("width, height", SHAPES)
def test_a_map_on_the_smallest_canvas_is_large_enough_to_see(width, height, tmp_path):
    pictures = canvas_pictures(width, height, tmp_path)
    for name in ("site", "figure_walk"):
        fig = pictures[name][0](size_px=SMALLEST)
        drawn(fig)
        box = fig.axes[0].get_window_extent()
        assert max(box.width, box.height) >= 200, name


def test_the_title_on_a_canvas_is_cut_to_one_line():
    site, device_map, result = walk_result()
    site.name = "W" * 40
    fig = figure_walk(site, device_map, result, size_px=SMALLEST)
    drawn(fig)
    title = fig.get_suptitle()
    assert title.startswith("WWWWWWWW") and title.endswith("W..., 4.0 min, mean error: live 3.0 m, corrected 1.0 m")
    drawn(fig, (1400, 700))
    assert fig.get_suptitle() == "W" * 40 + ", 4.0 min, mean error: live 3.0 m, corrected 1.0 m"


def test_only_the_name_is_cut_in_the_titles_on_the_smallest_canvas(tmp_path):
    for name, (make, *_) in canvas_pictures(100.0, 100.0, tmp_path).items():
        fig = make(size_px=SMALLEST)
        fig.get_layout_engine().execute(fig)
        assert not fig.get_suptitle().endswith("..."), name


def test_checkpoint_numbers_cover_no_station_and_no_mark():
    site, device_map, result = walk_result()
    device_map.stations[:] += 50, 30  # away from the edges
    x, y = device_map.stations[0]
    result.walk.presses[:] = [Press(0, 1, x, y), Press(60_000, 2, x + 40, y), Press(120_000, 3, x + 3, y + 3)]
    for size_px in (None, USUAL, SMALLEST):
        fig = figure_walk(site, device_map, result, size_px=size_px)
        drawn(fig)
        ax = fig.axes[0]
        numbers = [t.get_window_extent() for t in ax.texts if t.get_text() and t.get_visible()]
        assert len(numbers) == 3
        marks = [line for line in ax.get_lines() if line.get_xydata().size]
        for line in marks:
            for place in ax.transData.transform(line.get_xydata()):
                assert not any(box.contains(*place) for box in numbers)


def lines_walk(site, route):
    """A walk of 4 minutes along the ``route``, whose checkpoints are pressed one after the other at the same pace."""
    _, device_map, result = walk_result(site.settings.width_m, site.settings.height_m)
    device_map.stations = np.asarray(site.stations, dtype=float)
    pressed_ms = np.linspace(0, 240_000, len(route.points)).round().astype(int).tolist()
    known = np.column_stack([np.interp(result.walk.time_s * 1000, pressed_ms, route.points[:, k]) for k in (0, 1)])
    presses = [Press(ms, i, x, y) for i, (ms, (x, y)) in enumerate(zip(pressed_ms, route.points.tolist(), strict=True),
                                                                   start=1)]
    walk = dataclasses.replace(result.walk, known=known, live=known + (3, 4), presses=presses)
    return site, device_map, WalkResult(walk, known + (2, 1))


def numbers_shown(fig, colour=None):
    """``{number: box}`` of the checkpoint numbers seen, those of the ``colour`` given."""
    return {int(text.get_text()): text.get_window_extent() for text in fig.axes[0].texts
            if text.get_visible() and text.get_text().isdigit() and colour in (None, text.get_color())}


def assert_numbers_are_clear(fig, points, numbers, where):
    """The first and the last of the ``numbers`` are there, everyone is nearest to its own of the checkpoints
    ``points``, by its edge and by its middle, and two on the same height do not read as one number."""
    assert {1, len(points)} <= set(numbers), where
    pixels = fig.axes[0].transData.transform(points)
    for number, box in numbers.items():
        middle = np.array([box.x0 + box.x1, box.y0 + box.y1]) / 2
        beyond = np.abs(pixels - middle) - (box.width / 2, box.height / 2)
        for distances in (np.hypot(*np.maximum(beyond, 0).T), np.hypot(*(pixels - middle).T)):
            others = np.delete(distances, number - 1)
            assert distances[number - 1] < others.min(), (where, number, "nearer to", int(others.argmin()))
    boxes = list(numbers.items())
    for i, (number, box) in enumerate(boxes):
        for other, there in boxes[:i]:
            if min(box.y1, there.y1) - max(box.y0, there.y0) > 1:  # 4 px: a space of the smallest text is 3 wide
                assert max(box.x0, there.x0) - min(box.x1, there.x1) >= 4, (where, number, other)


@pytest.mark.parametrize("size_px", [USUAL, SMALLEST])
@pytest.mark.parametrize("width, height", [(100.0, 100.0), (30.0, 150.0), (300.0, 300.0), (300.0, 30.0), (60.0, 40.0)])
def test_checkpoint_numbers_on_a_canvas_belong_to_their_checkpoint(width, height, size_px):
    site = Site("Garden", Settings(width_m=width, height_m=height, spacing_m=10.0), 2)
    route = make_lines(site, 10.0)
    corners = make_route(site, np.array([(0.1, 0.1), (0.9, 0.1), (0.9, 0.9), (0.1, 0.9)]) * (width, height))
    for name, figure in {"walk": figure_walk(*lines_walk(site, route), size_px=size_px),
                         "site": figure_site(site, None, route, size_px=size_px),
                         "both": figure_site(site, route, corners, size_px=size_px)}.items():
        drawn(figure)
        colour = {"walk": None, "site": ROUTE_COLOURS["route"], "both": ROUTE_COLOURS["refresh"]}[name]
        shown = numbers_shown(figure, colour)
        assert_numbers_are_clear(figure, route.points, shown, name)
        if name == "both":
            assert_numbers_are_clear(figure, corners.points, numbers_shown(figure, ROUTE_COLOURS["route"]), name)
        if name != "walk":  # its map has no names
            names = {text.get_text() for text in figure.axes[0].texts if text.get_visible()}
            assert {"s1", "s2", "s3", "s4"} <= names, name
        if (width, height) == (100, 100) and size_px == USUAL:
            assert len(shown) == len(route.points) == 20, name  # there is room for all


@pytest.mark.parametrize("draw", ["walk", "site"])
def test_ends_that_look_like_one_place_share_their_numbers(draw):
    """300 m on about 300 pixels: 1 m apart is one place there, 40 m apart are two."""
    site = Site("Garden", Settings(width_m=300.0, height_m=300.0, spacing_m=30.0), 2)
    for gap_m, expected in ((1, {"1, 4"}), (40, {"1", "4"})):
        route = make_route(site, [(100, 100), (200, 100), (200, 200), (100, 100 + gap_m)])
        fig = (figure_walk(*lines_walk(site, route), size_px=SMALLEST) if draw == "walk"
               else figure_site(site, None, route, size_px=SMALLEST))
        drawn(fig)
        shown = {text.get_text() for text in fig.axes[0].texts if text.get_visible() and text.get_text()[:1].isdigit()
                 and text.get_color() != NODE_ARROW_COLOUR}
        assert shown == {"2", "3", *expected}, gap_m


def test_the_shared_number_is_sorted_and_the_first_number_alone_where_it_has_no_room(monkeypatch):
    site = Site("Garden", Settings(width_m=300.0, height_m=300.0, spacing_m=30.0), 2)
    # The places of checkpoint 1 and 3 and of checkpoint 2 and 5 are 1 m apart: one place on this canvas.
    route = make_route(site, [(100, 100), (100, 101), (100, 100), (200, 200), (100, 101)])
    fig = figure_site(site, None, route, size_px=SMALLEST)
    drawn(fig)

    def shown():
        return {text.get_text() for text in fig.axes[0].texts if text.get_visible() and text.get_text()[:1].isdigit()
                and text.get_color() != NODE_ARROW_COLOUR}

    assert shown() == {"1, 2, 3, ...", "4"}
    find = figure_layout._belongs
    monkeypatch.setattr(figure_layout, "_belongs", lambda centres, half, *places: find(centres, half, *places)
                        & (half[0] < 20))  # no place for a wide text
    drawn(fig)
    assert shown() == {"1", "4"}
    monkeypatch.undo()
    drawn(fig)
    assert shown() == {"1, 2, 3, ...", "4"}


@pytest.mark.parametrize("size_px", [USUAL, SMALLEST])
@pytest.mark.parametrize("width, height, spacing, points", [
    (50.0, 80.0, 10.0, [(5, 5), (45, 5), (45, 75), (5, 75), (5, 5)]),
    (30.0, 300.0, 10.0, [(15, 0), (15, 300)]),
    (60.0, 40.0, 10.0, [(0, 0), (60, 0), (60, 40), (0, 40), (0, 0)]),
    (300.0, 30.0, 10.0, [(1, 1), (299, 1), (299, 29), (1, 29)]),
    (100.0, 100.0, 5.0, [(2, 0), (98, 0), (98, 100), (2, 100)]),
])
def test_every_station_has_its_name_on_a_canvas_whatever_the_routes(width, height, spacing, points, size_px):
    site = Site("Garden", Settings(width_m=width, height_m=height, spacing_m=spacing), 2)
    lines, loop = make_lines(site, 10.0), make_route(site, points)
    for routes in ((lines, loop), (loop, lines), (None, loop), (None, None)):
        fig = figure_site(site, *routes, size_px=size_px)
        drawn(fig)
        ax = fig.axes[0]
        boxes = {text.get_text(): text.get_window_extent() for text in ax.texts if text.get_visible()}
        pixels = ax.transData.transform(site.stations)
        for i in range(4):
            box = boxes[f"s{i + 1}"]
            middle = np.array([box.x0 + box.x1, box.y0 + box.y1]) / 2
            beyond = np.maximum(np.abs(pixels - middle) - (box.width / 2, box.height / 2), 0)
            for distances in (np.hypot(*beyond.T), np.hypot(*(pixels - middle).T)):
                assert distances[i] < np.delete(distances, i).min(), (routes, i + 1)


@pytest.mark.parametrize("size_px", [USUAL, SMALLEST])
def test_the_number_of_a_node_does_not_stand_beside_that_of_a_checkpoint(size_px):
    site = Site("Garden", Settings(width_m=300.0, height_m=30.0, spacing_m=30.0), 2)
    route = make_route(site, [(0, 0), (300, 0), (300, 30), (0, 30)])
    fig = figure_site(site, make_lines(site, 10.0), route, size_px=size_px)
    drawn(fig)
    nodes = numbers_shown(fig, NODE_ARROW_COLOUR).values()
    others = [text.get_window_extent() for text in fig.axes[0].texts
              if text.get_visible() and text.get_text() and text.get_color() != NODE_ARROW_COLOUR]
    assert len(others) >= 8
    for node, other in itertools.product(nodes, others):
        beside = min(node.y1, other.y1) > max(node.y0, other.y0)
        assert not beside or max(node.x0, other.x0) - min(node.x1, other.x1) >= 10
    # Without a route they show the order of the scan.
    fig = figure_site(site, size_px=size_px)
    drawn(fig)
    assert {1, 11} <= set(numbers_shown(fig, NODE_ARROW_COLOUR))


@pytest.mark.parametrize("width, height", SHAPES)
def test_the_stations_are_seen_on_four_small_maps(width, height, tmp_path):
    for name in ("scan rssi", "map uncertainty", "opened map rssi"):
        fig = canvas_pictures(width, height, tmp_path)[name][0](size_px=SMALLEST)
        drawn(fig)
        assert all(ax.lines[0].get_markersize() >= 8 for ax in fig.axes if ax.images and ax.lines), name


@pytest.mark.parametrize("width, height", SHAPES)
def test_the_files_of_the_new_pictures(width, height, texts_drawn, tmp_path):
    pictures = canvas_pictures(width, height, tmp_path)
    for name in ("site", "figure_walk", "figure_walk crossing", "figure_walk_time"):
        fig = pictures[name][0]()
        texts_drawn.clear()
        pixels = drawn(fig)
        assert_fits(fig, texts_drawn, name)
        assert 600 <= len(pixels) <= 1200 and 1000 <= pixels.shape[1] <= 1700
        if name != "figure_walk_time":  # the map takes most of it
            box = fig.axes[0].get_position()
            assert max(box.width, box.height) >= 0.75, name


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


@pytest.mark.parametrize("draw", [figure_walk, figure_walk_time, figure_walk_errors])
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
    drawn(fig)
    renderer = fig._get_renderer()
    legend = (fig.legends or [fig.axes[0].get_legend()])[0]
    legend.set_in_layout(False)
    boxes = [fig._suptitle.get_window_extent(renderer), legend.get_window_extent(renderer),
             *(ax.get_tightbbox(renderer) for ax in fig.axes)]
    for i, box in enumerate(boxes):
        assert box.x0 >= 0 and box.x1 <= fig.bbox.width and box.y0 >= 0 and box.y1 <= fig.bbox.height, i
        for other in boxes[:i]:
            assert (min(box.x1, other.x1) - max(box.x0, other.x0) <= 1
                    or min(box.y1, other.y1) - max(box.y0, other.y0) <= 1), i
