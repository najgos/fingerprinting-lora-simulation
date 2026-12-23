"""The virtual receiver: the form of its scans, levels worked out by hand, and the simulator's world."""
import dataclasses

import numpy as np
import pytest

from lorasim import virtual_receiver
from lorasim.device_map import make_device_map, parse_device_map
from lorasim.recordings import read_scan
from lorasim.simulation import Settings, preset_settings, scan_map
from lorasim.sites import Site
from lorasim.tracking import track
from lorasim.virtual_receiver import save_scan, simulate_live, simulate_scan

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
