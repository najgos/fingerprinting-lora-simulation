"""Tests of the comparison: rows, seeds, means of separate simulations, refusals, stop, CSV and figure."""
import csv
import dataclasses

import numpy as np
import pytest

from lorasim import EFFECTS, Cancelled, CompareResult, Settings, compare, ideal_settings, save_compare_csv, simulate
from lorasim import sweep as run_sweep
from lorasim.figures import figure_compare


def small(**kw):
    return dataclasses.replace(Settings(spacing_m=20.0, test_points=30, seed=3), **kw)


def test_effects_and_ideal_settings():
    assert list(EFFECTS) == ["time change", "body loss", "receiver offset", "walking", "frame correlation"]
    s = ideal_settings(small(time_sigma_db=3.0, setup_s=4.0, frame_correlation=0.5))
    assert s == small()


def test_the_effects_of_the_tracking_are_off_in_the_ideal_settings_but_no_rows():
    tracking = small(drift_sigma_db=1.0, facing_spread_deg=10.0, refresh_gap_m=5.0)
    assert ideal_settings(tracking) == small(refresh_gap_m=5.0)
    with pytest.raises(ValueError):
        compare(tracking, seeds=[1])


def test_rows_are_the_mean_of_separate_simulations_on_the_same_seeds():
    cfg = small(body_loss_db=6.0, walk_speed_mps=1.0)
    got = compare(cfg, seeds=[3, 7])
    assert isinstance(got, CompareResult)
    assert got.labels == ["ideal", "body loss", "walking", "all effects"] and got.seeds == [3, 7]
    rows = [small(), small(body_loss_db=6.0), small(walk_speed_mps=1.0), cfg]
    for i, row in enumerate(rows):
        runs = [simulate(dataclasses.replace(row, seed=seed)) for seed in (3, 7)]
        for name in ("mean_error_m", "median_error_m", "p90_error_m", "frame_loss_percent", "scan_time_s",
                     "localizations_per_hour"):
            assert getattr(got, name)[i] == pytest.approx(np.mean([getattr(r, name) for r in runs]), abs=1e-12)
    # Walking changes only the scan time.
    assert got.mean_error_m[2] == got.mean_error_m[0] and got.scan_time_s[2] > got.scan_time_s[0]


def test_default_seeds_and_refusals():
    assert compare(small(rssi_offset_db=-2.0)).seeds == [3, 4, 5, 6, 7]
    for bad in (lambda: compare(small()), lambda: compare(small(setup_s=1.0), seeds=[]),
                lambda: compare(small(body_loss_db=-1.0), seeds=[1]), lambda: compare("settings")):
        with pytest.raises(ValueError):
            bad()


def test_stop_is_asked_before_every_simulation_and_cancels():
    assert issubclass(Cancelled, Exception) and not issubclass(Cancelled, ValueError)
    calls = []

    def stop_after_three():
        calls.append(1)
        return len(calls) > 3

    with pytest.raises(Cancelled):
        compare(small(time_sigma_db=2.0), seeds=[1, 2], stop=stop_after_three)
    assert len(calls) == 4  # three simulations ran, the fourth was stopped

    def raises():
        raise Cancelled("stop")

    with pytest.raises(Cancelled):
        run_sweep(small(), "k", values=[1, 2], seeds=[1], stop=raises)
    seen = []
    run_sweep(small(), "k", values=[1, 2], seeds=[1, 2], stop=lambda: bool(seen.append(1)))
    assert len(seen) == 5  # before each of the four simulations and once after the last


def test_a_stop_during_the_last_simulation_discards_it():
    # stop() turns True only after it was asked before the last simulation, i.e. while that one runs.
    for run, simulations in ((lambda stop: compare(small(time_sigma_db=2.0), seeds=[1, 2], stop=stop), 6),
                             (lambda stop: run_sweep(small(), "k", values=[1, 2], seeds=[1], stop=stop), 2)):
        calls = []

        def stop_during_last(calls=calls, simulations=simulations):
            calls.append(1)
            return len(calls) > simulations

        with pytest.raises(Cancelled):
            run(stop_during_last)
        assert len(calls) == simulations + 1


def test_csv_and_figure(tmp_path):
    c = compare(small(frame_correlation=0.5, walk_speed_mps=2.0), seeds=[1])
    path = tmp_path / "compare.csv"
    save_compare_csv(c, path)
    with open(path, newline="", encoding="utf-8") as fh:
        rows = list(csv.reader(fh))
    assert rows[0] == ["label", "mean_error_m", "median_error_m", "p90_error_m", "frame_loss_percent", "scan_time_h",
                       "localizations_per_hour"]
    assert [r[0] for r in rows[1:]] == c.labels
    assert [float(r[1]) for r in rows[1:]] == c.mean_error_m
    assert [float(r[5]) for r in rows[1:]] == [t / 3600 for t in c.scan_time_s]
    fig = figure_compare(c)
    ax = fig.axes[0]
    bars = {cont.get_label(): [p.get_height() for p in cont.patches] for cont in ax.containers}
    assert bars == {"mean error": c.mean_error_m, "90th percentile": c.p90_error_m}
    assert [t.get_text() for t in ax.get_xticklabels()] == c.labels and ax.get_ylabel() == "error (m)"


def test_no_effect_names_the_effects_not_the_fields():
    with pytest.raises(ValueError) as caught:
        compare(small(), seeds=[1])
    text = str(caught.value)
    assert all(label in text for label in EFFECTS) and "time_sigma_db" not in text and "_" not in text
