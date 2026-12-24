"""The steps shared by the terminal and the window: one by one, as the window does them, with ``stop`` and
``progress``."""
import dataclasses
import json
import os
import re
import threading
import time

import pytest

from lorasim import field_steps as steps
from lorasim.__main__ import main
from lorasim.arguments import UsageError
from lorasim.routes import make_lines, make_route
from lorasim.simulation import Settings, preset_settings
from lorasim.sites import Site, save_site
from lorasim.sweeps import Cancelled
from lorasim.virtual_receiver import save_scan, save_walk, simulate_scan

SITE = Site("Steps", Settings(width_m=40.0, height_m=20.0, spacing_m=10.0), 2)
WORLD = preset_settings("realistic")
SAME_WORLD = dataclasses.replace(WORLD, drift_sigma_db=0.0)  # as at the refresh walk
ROUTE = make_route(SITE, [(5, 5), (35, 5), (35, 15), (5, 15)])


@pytest.fixture(scope="module")
def folder(tmp_path_factory):
    """The files of the whole path, written by the steps: site.json, scan.csv, refresh.csv, map.bin and walk.csv."""
    folder = tmp_path_factory.mktemp("steps")
    save_site(SITE, folder / "site.json")
    save_scan(SITE, simulate_scan(SITE, WORLD), folder / "scan.csv")
    refresh = steps.record_virtual_walk(SITE, make_lines(SITE, 7.0), SAME_WORLD)
    save_walk(SITE, refresh.walk, folder / "refresh.csv")
    scan = steps.open_scan(SITE, [str(folder / "scan.csv")])
    made = steps.make_map(SITE, scan, steps.open_refresh_walk(SITE, scan, str(folder / "refresh.csv")))
    steps.save_map(made, str(folder / "map.bin"))
    walk = steps.record_virtual_walk(SITE, ROUTE, WORLD, 2, made.device_map, str(folder / "map.bin"))
    save_walk(SITE, walk.walk, folder / "walk.csv")
    return folder


def by_terminal(capsys, *args):
    assert main(["field", *map(str, args), "--json"]) == 0
    return json.loads(capsys.readouterr().out)


def test_the_steps_give_what_the_terminal_gives(folder, tmp_path, capsys):
    site, scan, refresh, walk = (folder / name for name in ("site.json", "scan.csv", "refresh.csv", "walk.csv"))
    report = by_terminal(capsys, "map", site, scan, "--refresh", refresh, "--out", tmp_path / "map.bin")
    assert (tmp_path / "map.bin").read_bytes() == (folder / "map.bin").read_bytes()
    read = steps.open_scan(steps.open_site(str(site)), [str(scan)])
    refresh_read = steps.open_refresh_walk(SITE, read, str(refresh))
    made = steps.make_map(SITE, read, refresh_read)
    assert made.report == report and len(steps.refresh_updates(read, refresh_read).rssi) == report["refresh"]["updates"]
    # The refresh walk is forgotten again.
    assert steps.make_map(SITE, read).report == by_terminal(capsys, "map", site, scan, "--out", tmp_path / "bare.bin")
    routes = steps.work_out_routes(SITE, made.device_map, "map.bin", str(walk))
    assert routes.report == by_terminal(capsys, "walk", site, folder / "map.bin", walk)


def test_files_of_one_name_are_told_apart_where_one_report_names_both(folder, tmp_path):
    """The window reads the scan before anybody knows of the refresh walk, and forgets that walk again."""
    (tmp_path / "walks").mkdir()
    first, second = tmp_path / "001.csv", tmp_path / "walks" / "001.csv"
    first.write_bytes((folder / "scan.csv").read_bytes() + b"1,1,0,0,,\n")
    second.write_bytes((folder / "refresh.csv").read_bytes() + b"9,frame,1,,,-60,1\n")

    def named(report_or_file):
        warnings = report_or_file["warnings"] if isinstance(report_or_file, dict) else report_or_file.warnings
        return [text.split(", line")[0] for text in warnings if ", line" in text]

    scan = steps.open_scan(SITE, [str(first)])
    walk = steps.open_refresh_walk(SITE, scan, str(second))
    assert named(scan) == named(walk) == ["001.csv"]
    assert named(steps.make_map(SITE, scan, walk).report) == [str(first), str(second)]
    assert named(steps.make_map(SITE, scan).report) == ["001.csv"]
    other = steps.open_refresh_walk(SITE, scan, str(folder / "refresh.csv"))
    assert named(steps.make_map(SITE, scan, other).report) == ["001.csv"]


def long_steps(folder):
    """Every long calculation, as ``name -> function(stop=..., progress=...)``."""
    scan = steps.open_scan(SITE, [str(folder / "scan.csv")])
    walk = steps.open_refresh_walk(SITE, scan, str(folder / "refresh.csv"))
    device_map = steps.open_map(SITE, str(folder / "map.bin"))
    return {
        "scan": lambda **k: steps.open_scan(SITE, [str(folder / "scan.csv")], **k).warnings,
        "map": lambda **k: steps.make_map(SITE, scan, **k).raw,
        "corrected map": lambda **k: steps.make_map(SITE, scan, walk, **k).raw,
        "routes": lambda **k: steps.work_out_routes(SITE, device_map, "map.bin", str(folder / "walk.csv"), **k).report,
        "virtual scan": lambda **k: simulate_scan(SITE, WORLD, **k),
        "virtual walk": lambda **k: steps.record_virtual_walk(SITE, ROUTE, WORLD, 2, **k).walk.rows,
        "virtual walk with a map": lambda **k: steps.record_virtual_walk(SITE, ROUTE, WORLD, 2, device_map, "map.bin",
                                                                         **k).walk.rows}


@pytest.mark.parametrize("name", ["scan", "map", "corrected map", "routes", "virtual scan", "virtual walk",
                                  "virtual walk with a map"])
def test_a_long_step_can_be_followed_and_stopped_anywhere(name, folder):
    step, asked, said = long_steps(folder)[name], [], []
    assert step(stop=lambda: asked.append(1), progress=said.append) == step()
    if name != "scan":  # one of so few lines is read at once
        assert said and all(re.search(r"\d", text) for text in said)
    # The first time it asks, in the middle, and the last time, when all the work is done.
    for nth in {1, len(asked) // 2 + 1, len(asked)}:
        left = [False] * (nth - 1) + [True]
        with pytest.raises(Cancelled):
            step(stop=lambda left=left: left.pop(0))
        assert left == []


@pytest.mark.parametrize("name, what", [("routes", "map check"), ("virtual walk with a map", None)])
def test_a_stop_reaches_the_live_positions(name, what, folder, monkeypatch):
    """They ask themselves; the steps around them would notice a stop only once all the positions are there."""
    from lorasim import virtual_receiver
    done, live = [], virtual_receiver.live_positions

    def watched(device_map, rssi, rng, stop=None, progress=None):
        def count(updates):
            done.append(updates)
            if progress is not None:
                progress(updates)

        return live(device_map, rssi, rng, stop and (lambda: len(done) >= 3 or stop()), count)

    monkeypatch.setattr(virtual_receiver, "live_positions", watched)
    monkeypatch.setattr(steps, "live_positions", watched)
    with pytest.raises(Cancelled):
        long_steps(folder)[name](stop=lambda: False)
    assert len(done) == 3


def test_what_the_progress_says(folder):
    said = []
    updates = long_steps(folder)["routes"](progress=said.append)["updates"]
    assert said == [f"{what}: {k} of {updates} updates" for what in ("map check", "corrected route")
                    for k in range(1, updates + 1)]


@pytest.mark.parametrize("live", [False, True])
def test_a_stop_ends_a_walk_of_a_day_at_once(live, folder):
    """23 hours with 4 frames every 0.413 s; the whole recording takes a minute or more."""
    where = Site("Day", Settings(width_m=100.0, height_m=100.0, spacing_m=50.0, sub_band="869.4-869.65"), 5)
    route = make_route(where, [(0, 0), (100, 100)] * 250)
    device_map = None
    if live:
        save_scan(where, simulate_scan(where, WORLD), folder / "day.csv")
        device_map = steps.make_map(where, steps.open_scan(where, [str(folder / "day.csv")])).device_map
    stop = threading.Event()
    timer = threading.Timer(0.5, stop.set)
    timer.start()
    begin = time.monotonic()
    with pytest.raises(Cancelled):
        steps.record_virtual_walk(where, route, WORLD, 1, device_map, "map.bin", stop=stop.is_set)
    assert time.monotonic() - begin < 3
    timer.join()


def test_a_refresh_walk_with_too_few_updates_is_refused_when_it_is_read(folder, tmp_path):
    scan = steps.open_scan(SITE, [str(folder / "scan.csv")])
    few = tmp_path / "few.csv"
    save_walk(SITE, steps.record_virtual_walk(SITE, make_route(SITE, [(5, 5), (35, 5)]), SAME_WORLD).walk, few)
    with pytest.raises(UsageError, match=r"^'[^']*few.csv' cannot correct a map: .* the refresh walk has "
                                         r"\d+ updates; 20 are needed$"):
        steps.open_refresh_walk(SITE, scan, str(few))


def test_no_message_names_a_terminal_command(folder, tmp_path):
    """The window shows them as well."""
    said = []
    for refused in (lambda: steps.open_site(str(folder / "scan.csv")),
                    lambda: steps.check_map_file(str(folder / "scan.csv"), [str(folder / "scan.csv")]),
                    lambda: steps.check_map_file(str(folder / "site.json"), []),
                    lambda: steps.check_route_file(str(folder / "map.bin"), []),
                    lambda: steps.check_figures(str(folder / "map.bin"), steps.MAP_FIGURES, [])):
        with pytest.raises(UsageError) as refusal:
            refused()
        said.append(str(refusal.value))
    assert "is not a site file" in said[0] and "one of the files read for it" in said[1]
    assert "a file that is not a map already exists" in said[2] and "a map of the receiver already" in said[3]
    device_map = steps.open_map(SITE, str(folder / "map.bin"))
    slow = dataclasses.replace(SITE, settings=dataclasses.replace(SITE.settings, gap_ms=2000.0))
    with pytest.raises(UsageError, match="another timing than the site") as refusal:
        steps.record_virtual_walk(slow, ROUTE, WORLD, 1, device_map, "map.bin")
    moved = dataclasses.replace(SITE, settings=dataclasses.replace(
        SITE.settings, stations=((0.0, 0.0), (40.0, 0.0), (0.0, 20.0), (39.0, 20.0))))
    walk = steps.work_out_routes(moved, device_map, "map.bin", str(folder / "walk.csv"))
    (outdated,) = walk.report["warnings"]
    assert "outdated" in outdated and "stations; make the map again" in outdated
    for text in (*said, str(refusal.value), outdated):
        assert "'field" not in text and not re.search(r"(^|\s)--[a-z]", text), text


def test_a_step_that_is_refused_or_stopped_writes_nothing(folder):
    before = {name: (folder / name).read_bytes() for name in os.listdir(folder)}
    for step in long_steps(folder).values():
        with pytest.raises(Cancelled):
            step(stop=lambda: True)
    assert {name: (folder / name).read_bytes() for name in os.listdir(folder)} == before


def test_the_pictures_are_written_only_when_all_are_drawn(folder, tmp_path):
    scan = steps.open_scan(SITE, [str(folder / "scan.csv")])
    groups = [(steps.SITE_FIGURES, (SITE,)), (steps.SCAN_FIGURES, (SITE, scan))]
    target, said, asked = tmp_path / "pictures", [], []

    def not_now():
        raise Cancelled("not now")

    for options in ({"stop": lambda: asked.append(1) or len(asked) == 3}, {"ready": not_now}):
        with pytest.raises(Cancelled):
            steps.save_figures(str(target), groups, **options)
        assert not target.exists()
    steps.save_figures(str(target), groups, progress=said.append)
    assert said == [f"drawing the pictures: {n} of 3 done" for n in range(3)]
    assert sorted(os.listdir(target)) == ["coverage.png", "rssi.png", "site.png"]


def test_a_file_is_replaced_only_by_a_whole_one(tmp_path):
    from lorasim.outputs import write_whole
    path = tmp_path / "file.csv"

    def write(new):
        with open(new, "w") as fh:
            fh.write("new")

    def half(new):
        write(new)
        raise OSError("no space left")

    def not_now():
        raise Cancelled("not now")

    for old in (None, "old"):
        if old:
            path.write_text(old)
        for error, args in ((OSError, (half,)), (Cancelled, (write, not_now))):
            with pytest.raises(error):
                write_whole(path, *args)
            assert os.listdir(tmp_path) == (["file.csv"] if old else [])
    assert path.read_text() == "old"
    write_whole(path, write)
    assert path.read_text() == "new" and os.listdir(tmp_path) == ["file.csv"]
