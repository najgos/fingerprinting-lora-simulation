"""Tests of the figures: artists and their data, unit labels, PNG size, identical renders, no pyplot."""
import subprocess
import sys
from pathlib import Path

import matplotlib.image as mpimg
import numpy as np
import pytest
from matplotlib.backends.backend_agg import FigureCanvasAgg

from lorasim import Settings, SweepResult, simulate, sweep
from lorasim.figures import figure_coverage, figure_errors, figure_map, figure_rssi, figure_sweep, save_figure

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
