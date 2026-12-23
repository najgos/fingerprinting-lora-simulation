"""The virtual receiver: the form of its recordings, levels worked out by hand, and the simulator's world."""
import dataclasses
import itertools
import math

import numpy as np
import pytest

from lorasim import virtual_receiver
from lorasim.corrected_route import correct_route
from lorasim.device_map import make_device_map, parse_device_map
from lorasim.recordings import read_scan
from lorasim.routes import make_route
from lorasim.simulation import Settings, preset_settings, scan_map
from lorasim.sites import Site
from lorasim.tracking import track
from lorasim.virtual_receiver import save_scan, save_walk, simulate_live, simulate_scan, simulate_walk
from lorasim.walk_recordings import read_walk

QUIET = {"sigma_db": 0.0, "k_factor": "none", "frame_noise_db": 0.0}


def site(frames=2, **settings):
    return Site("Test site", Settings(**{"width_m": 20.0, "height_m": 10.0, "spacing_m": 10.0, **settings}), frames)


def read_back(tmp_path, where, settings):
    save_scan(where, simulate_scan(where, settings), tmp_path / "scan.csv")
    return read_scan(where, [tmp_path / "scan.csv"])


def test_every_node_in_four_directions_cycle_by_cycle():
    rows = [row.split(",") for row in simulate_scan(site(), Settings())]
    assert len(rows) == 6 * 4 * (2 + 2 * 4)  # a start, an end and 2 cycles of 4 stations each
    assert [row[:4] for row in rows[10:20]] == [
        ["1", "2", station, seq] for station, seq in
        (("0", "0"), ("1", "1"), ("2", "1"), ("3", "1"), ("4", "1"), ("1", "2"), ("2", "2"), ("3", "2"), ("4", "2"),
         ("0", "2"))]
    assert [row[:2] for row in rows if row[2:4] == ["0", "0"]] == [[str(n), str(d)] for n in range(1, 7)
                                                                   for d in range(1, 5)]


def test_levels_in_free_space_worked_out_by_hand(tmp_path):
    # Station 1 and node 5 are 10 m apart in x and in y, at one height: 14.142 m. Free space at 868.1 MHz:
    # 20 log10(14.142) + 20 log10(868.1) - 27.55 = 54.23 dB; 13 dBm + 2 x 3 dBi - 54.23 dB = -35.23 dBm. A body of 10 dB
    # with the station 135 degrees off (facing +x or +y) takes 10 (1 + 0.7071) / 2 = 8.54 dB, 45 degrees off 1.46 dB.
    where = site(h_station_m=1.2)
    scan = read_back(tmp_path, where, dataclasses.replace(preset_settings("free-space"), body_loss_db=10.0))
    levels = [scan.measurements[5, direction].frames[0][1][0] for direction in (1, 2, 3, 4)]
    assert levels == [-44.0, -44.0, -36.5, -36.5]  # in steps of 0.5 dB
    # Station 2 is on the line of nodes 1 to 3, straight ahead (+x), behind (-x) and at the side of node 2.
    # 10 m: 51.22 dB, so -32.22 dBm, less 0, 5, 10 and 5 dB.
    levels = [scan.measurements[2, direction].frames[1][1][0] for direction in (1, 2, 3, 4)]
    assert levels == [-32.0, -37.0, -42.0, -37.0]


def test_the_scan_is_in_the_world_of_the_simulator(tmp_path):
    """The same seed gives the same shadowing, and the site's area, stations and radio replace those of the settings."""
    where = site(width_m=60.0, height_m=40.0, tx_dbm=10.0, stations=((1.0, 2.0), (60.0, 0.0), (0.0, 40.0), (55.0, 9.0)))
    settings = Settings(**{**QUIET, "sigma_db": 4.0}, seed=7)
    scan = read_back(tmp_path, where, settings)
    simulated = dataclasses.replace(where.settings, sigma_db=4.0, k_factor="none", frame_noise_db=0.0, seed=7)
    _, x, y, rssi, _ = scan_map(simulated)
    by_place = {(a, b): row for a, b, row in zip(x, y, rssi, strict=True)}
    assert np.array_equal(scan.map_rssi, [by_place[place] for place in zip(scan.map_x, scan.map_y, strict=True)])


def test_the_seed_repeats_the_scan():
    realistic = preset_settings("realistic")
    first = simulate_scan(site(), realistic)
    assert simulate_scan(site(), dataclasses.replace(realistic)) == first
    assert simulate_scan(site(), dataclasses.replace(realistic, seed=2)) != first


def test_no_random_numbers_of_another_module(monkeypatch, tmp_path):
    """Only the shadowing fields of the seed are shared. numpy pads a key with zeros: [1, 7] is [1, 7, 0]."""
    keys, make = set(), np.random.default_rng

    def recorded(key):
        key = np.atleast_1d(key).tolist()
        while key and key[-1] == 0:
            key.pop()
        keys.add(tuple(key))
        return make(key)

    monkeypatch.setattr(np.random, "default_rng", recorded)
    settings = dataclasses.replace(preset_settings("realistic"), width_m=30.0, height_m=30.0, spacing_m=10.0,
                                   track_walks=1, track_minutes=1.0, seed=1)
    track(settings)
    others = set(keys)
    assert (1, 7) in others
    keys.clear()
    simulate_scan(site(), settings)
    assert keys & others == {(1,)} and len(keys) == 2
    scans = set(keys)
    # The walks take place in the world of the tracking, but the live position has random numbers of its own.
    device_map = parse_device_map(make_device_map(site(), read_back(tmp_path, site(), settings)))
    keys.clear()
    simulate_live(site(), device_map, dataclasses.replace(settings, track_walks=2))
    assert keys & (others | scans) == {(1,), (1, 5), (1, 6)} and len(keys) == 5
    # The same world for a recorded walk, and random numbers of its own for the walk and for the live position.
    lives = set(keys)
    keys.clear()
    simulate_walk(site(), make_route(site(), [(0, 0), (20, 10)]), settings, 1, device_map)
    assert keys & (others | scans | lives) == {(1,), (1, 5), (1, 6)}
    assert keys - lives == {(1, 10, 1), (1, 11, 1)}
    # The corrected route draws the same numbers for every walk, those of no seed above.
    walks = set(keys)
    keys.clear()
    correct_route(device_map, np.full((2, 4), -70.0), 4.0)
    assert keys == {(0, 12)} and not keys & (others | scans | lives | walks)


def test_weak_frames_have_no_row_and_the_levels_stay_in_the_limits_of_the_format(tmp_path):
    # Noise floor -117.03 dBm, SNR limit -7.5 dB: only what is above -124.53 dBm arrives. Over 1000 m free space takes
    # 91.2 dB, and -40 dBm + 2 x 3 dBi - 91.2 dB = -125.2 dBm: every node hears only the station it stands at.
    far = site(width_m=1000.0, height_m=1000.0, spacing_m=1000.0, tx_dbm=-40.0)
    scan = read_back(tmp_path, far, preset_settings("free-space"))
    assert scan.nodes_missing == []
    assert scan.map_frames.tolist() == [[8, 0, 0, 0], [0, 8, 0, 0], [0, 0, 0, 8], [0, 0, 8, 0]]
    # The near end: far more power than any receiver takes, in a file that the program still reads.
    scan = read_back(tmp_path, site(tx_dbm=100.0), Settings())
    assert scan.nodes_missing == [] and scan.map_rssi.max() == 20.0


def test_every_direction_has_its_own_multipath(tmp_path):
    settings = Settings(**{**QUIET, "k_factor": "rayleigh"})
    scan = read_back(tmp_path, site(), settings)
    levels = [[level for level, _ in scan.measurements[2, d].frames[0].values()] for d in range(1, 5)]
    assert all(len(set(frames)) == 1 for frames in levels)  # held still: the same in every frame
    assert len({frames[0] for frames in levels}) > 1


def test_too_large_a_scan_is_refused(monkeypatch):
    monkeypatch.setattr(virtual_receiver, "MAX_SCAN_FRAMES", 47)  # 6 nodes x 4 directions x 2 frames are 48
    with pytest.raises(ValueError, match="'Test site' would have 48 frames per station"):
        simulate_scan(site(), Settings())


def walk_back(tmp_path, where, points, settings, number=1, device_map=None):
    """The walk along ``points``, written and read again."""
    walk = simulate_walk(where, make_route(where, points), settings, number, device_map)
    save_walk(where, walk, tmp_path / "walk.csv")
    return read_walk(tmp_path / "walk.csv", where, device_map)


def test_levels_of_a_walk_in_free_space_worked_out_by_hand(tmp_path):
    """The recorded times, the presses and the RSSI fit together: at its known position the receiver reports
    13 dBm + 2 x 3 dBi - (20 log10(d) + 20 log10(868.1) - 27.55) dB + 3 dB offset, less the body loss."""
    where = site(width_m=300.0, height_m=100.0, spacing_m=100.0, h_station_m=1.2)
    settings = dataclasses.replace(preset_settings("free-space"), body_loss_db=10.0, rssi_offset_db=3.0)
    walk = walk_back(tmp_path, where, [(50, 50), (250, 50), (250, 60), (50, 60)], settings)
    assert walk.warnings == [] and walk.points_pressed == [1, 2, 3, 4]
    compared = 0
    for (x, y), facing, levels in zip(walk.known, walk.facing, walk.rssi, strict=True):
        assert not math.isnan(x) and not np.isnan(levels).any()
        for (sx, sy), level in zip(where.stations, levels, strict=True):
            d = math.dist((x, y), (sx, sy))
            # Straight ahead nothing is lost, behind 10 dB. The turn at a checkpoint can lie within an update.
            if min(abs(x - 50), abs(x - 250)) > 6 and d > 60:
                ahead = (sx - x) / d * (1 if facing == 0 else -1)  # both long lines run along x
                right = 22 - (20 * math.log10(d) + 58.77 - 27.55) - 10 * (1 - ahead) / 2
                # At most 3 m off the line at 60 m: 0.4 dB, and the frame up to 3/8 of a cycle from the middle.
                assert level == pytest.approx(right, abs=1.5)
                compared += 1
    assert compared > 200


def test_a_walk_keeps_its_speed_and_stands_at_some_checkpoints():
    where, points = site(width_m=100.0, height_m=100.0), [(0, 0), (50, 0), (50, 40), (20, 80)] * 10
    presses = [row.split(",") for row in simulate_walk(where, make_route(where, points), Settings()).rows
               if ",point," in row]
    pauses, speeds = [], []
    for a, b in itertools.pairwise(presses):
        seconds = (int(b[0]) - int(a[0])) / 1000
        if a[2] == b[2]:
            pauses.append(seconds)
        else:
            speeds.append(math.dist(map(float, a[3:5]), map(float, b[3:5])) / seconds)
    assert len(speeds) == 39 and 0.6 <= min(speeds) < 0.7 and 1.3 < max(speeds) <= 1.4
    assert 5 <= len(pauses) <= 18 and 5 <= min(pauses) and max(pauses) <= 30  # 38 checkpoints, 0.3 each: 11.4
    assert (presses[0][0], presses[0][2], presses[1][2], presses[-1][2], presses[-2][2]) == ("0", "1", "2", "40", "39")


def test_while_the_person_stands_the_multipath_stays():
    """With nothing but multipath and straying, every frame of a station in a pause has the same RSSI."""
    where = site(width_m=100.0, height_m=100.0)
    settings = Settings(**{**QUIET, "k_factor": "rayleigh"})
    rows = [row.split(",") for row in
            simulate_walk(where, make_route(where, [(0, 0), (50, 0), (50, 40), (20, 80)] * 10), settings).rows]
    presses = [(int(r[0]), r[2]) for r in rows if r[1] == "point"]
    frames = [(int(r[0]), r[2], r[5]) for r in rows if r[1] == "frame"]
    several = 0
    for (start, a), (end, b) in itertools.pairwise(presses):
        for station in "1234":
            levels = [level for ms, s, level in frames if s == station and start <= ms <= end]
            if len(levels) > 2:
                assert (len(set(levels)) == 1) == (a == b)
                several += a == b
    assert several > 10


def test_a_walk_is_in_the_world_of_the_scan(tmp_path):
    """The shadowing at the nodes passed is that of the scan; it is the only thing that varies here."""
    where = site(width_m=100.0, height_m=100.0)
    settings = Settings(**{**QUIET, "sigma_db": 8.0}, seed=3)
    scan, elsewhere = (read_back(tmp_path, where, dataclasses.replace(settings, seed=seed)) for seed in (3, 4))
    walk = walk_back(tmp_path, where, [(0, 50), (100, 50), (100, 30), (0, 30)], settings)
    near = np.hypot(walk.known[:, 0, None] - scan.map_x, walk.known[:, 1, None] - scan.map_y)
    ok = near.min(axis=1) < 2.5
    assert ok.sum() >= 15
    # Independent shadowing differs by 8 x sqrt(2) = 11 dB; over 3 m of a correlation distance of 20 m the same differs
    # by 11 x sqrt(1 - exp(-3 / 20)) = 4 dB, and the distance to a near station adds a little.
    same, other = (np.sqrt(np.mean((walk.rssi - s.map_rssi[near.argmin(axis=1)])[ok] ** 2)) for s in (scan, elsewhere))
    assert same < 6.5 and other > 9
    # The change since the scan and the one since the refresh walk act as well, and depend on the seed alone.
    for change in ("time_sigma_db", "drift_sigma_db"):
        other = walk_back(tmp_path, where, [(0, 50), (100, 50)], dataclasses.replace(settings, **{change: 8.0}))
        here = walk_back(tmp_path, where, [(0, 50), (100, 50)], settings)
        assert np.abs(other.rssi - here.rssi).mean() > 2


def test_live_rows_of_a_walk(tmp_path):
    where, settings = site(width_m=40.0, height_m=20.0), preset_settings("realistic")
    device_map = parse_device_map(make_device_map(where, read_back(tmp_path, where, settings)))
    points = [(0, 0), (40, 0), (40, 20), (0, 20)]
    walk = walk_back(tmp_path, where, points, settings, 2, device_map)
    assert walk.warnings == [] and walk.map_id == device_map.id and np.isfinite(walk.live).all()
    bare = walk_back(tmp_path, where, points, settings, 2)
    assert np.array_equal(bare.rssi, walk.rssi, equal_nan=True) and bare.presses == walk.presses
    assert np.isnan(bare.live).all() and bare.map_id is None
    # A station that the map does not know is not counted, and gives no position when it is the only one.
    deaf = dataclasses.replace(device_map, usable=np.array([True, False, False, False]))
    rows = [row.split(",") for row in simulate_walk(where, make_route(where, points), settings, 2, deaf).rows]
    assert {row[2] for row in rows if row[1] == "live"} <= {"0", "1"}


def test_no_live_row_before_a_station_is_heard(tmp_path):
    # As in the scan above, -40 dBm: a station is heard over less than about 900 m, here only from the second line on.
    where = site(width_m=3000.0, height_m=10.0, spacing_m=1500.0, tx_dbm=-40.0,
                 stations=((3000.0, 0.0), (3000.0, 10.0), (2990.0, 0.0), (2990.0, 10.0)))
    settings = preset_settings("free-space")
    device_map = parse_device_map(make_device_map(where, read_back(tmp_path, where, settings)))
    rows = [row.split(",") for row in
            simulate_walk(where, make_route(where, [(1800, 5), (2900, 5)]), settings, 1, device_map).rows]
    heard = next(int(row[0]) for row in rows if row[1] == "frame")
    live = [int(row[0]) for row in rows if row[1] == "live"]
    assert heard > 100_000 and live[0] == (heard // 4122 + 1) * 4122
    assert live == list(range(live[0], int(rows[-1][0]) + 1, 4122))  # and then one for every update
    with pytest.raises(ValueError, match="no station is heard"):
        simulate_walk(where, make_route(where, [(0, 5), (100, 5)]), settings)


def test_a_walk_longer_than_a_recording_is_refused():
    where = site(width_m=100_000.0, height_m=10.0, spacing_m=50_000.0)
    with pytest.raises(ValueError, match="longer than the 24 hours"):
        simulate_walk(where, make_route(where, [(0, 0), (100_000, 0), (0, 0)]), Settings())


def test_a_walk_without_a_whole_update_is_refused(tmp_path):
    """An update has 5 cycles of 413 ms, 2.065 s: 1 m takes at most 1 / 0.6 = 1.7 s, 5 m at least 5 / 1.4 = 3.6 s."""
    where = site(sub_band="869.4-869.65")
    with pytest.raises(ValueError, match=r"the walk is too short: it lasts [01]\.\d+ s, one update 2\.065 s"):
        simulate_walk(where, make_route(where, [(0, 0), (1, 0)]), Settings())
    assert len(walk_back(tmp_path, where, [(0, 0), (5, 0)], Settings()).rssi) >= 1
    # The stations are heard over less than about 925 m, so here only at the very end of the walk. Whatever is recorded
    # can be read; a walk with all frames after its last whole update is refused.
    where = site(width_m=3000.0, height_m=10.0, spacing_m=1500.0, tx_dbm=-40.0, stations=((3000.0, 0.0),) * 4)
    refusals = []
    for number in range(1, 40):
        try:
            walk_back(tmp_path, where, [(2040, 5), (2080, 5)], preset_settings("free-space"), number)
        except ValueError as exc:
            refusals.append(str(exc))
    assert 0 < len(refusals) < 39
    assert set(refusals) == {"no station is heard in a whole update of the walk; take a longer route"}
