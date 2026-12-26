"""The flash of the user still opens: the sets in old-data/, one or two per stage, made by the version of that time.

How a set is made, and what its files say, stands in make_old_data.py.
"""
import hashlib
import json
import lzma
import re

import pytest
from conftest import TESTS, Disk, Host, partition
from test_receiver import tap
from test_receiver_walks import finish
from test_scan import at, frames, texts
from test_transmitter import S, blinks, others, sent

from lorasim.__main__ import main
from lorasim.device_map import read_device_map
from lorasim.recordings import read_scan
from lorasim.simulation import Settings
from lorasim.sites import Site, save_site

SETS = sorted(folder.name for folder in (TESTS / "old-data").iterdir())


def read_expected(folder):
    """The bytes of the partition and {name: (size, checksum)}."""
    partition, *entries = (folder / "expected.txt").read_text(encoding="utf-8").splitlines()
    split = [line.split(" ", 2) for line in entries]
    return int(partition.removeprefix("partition files ")), {name: (int(size), sha) for size, sha, name in split}


def open_set(fwhost, tmp_path, name):
    """A flash with the content of the set."""
    host = Host(fwhost, tmp_path / "flash.bin")
    host.flash.write_bytes(lzma.decompress((TESTS / "old-data" / name / "flash.bin.xz").read_bytes()))
    return host


def test_there_is_old_data():
    # A set that is missing would be left out silently below.
    assert {"stage-0", "stage-1", "stage-2", "stage-3", "stage-4", "stage-4-station"} <= set(SETS)


def test_the_files_stay_in_their_place():
    """Anywhere else a new program would not find the files that are on the devices."""
    assert partition("files") == (0x150000, 0x6B0000)


def size_and_sha(data):
    return len(data), hashlib.sha256(data).hexdigest()


@pytest.mark.parametrize("name", SETS)
def test_an_old_flash_still_opens(fwhost, tmp_path, name):
    size, expected = read_expected(TESTS / "old-data" / name)
    host = open_set(fwhost, tmp_path, name)
    # littlefs refuses a partition of another size than the one it was formatted for
    assert host.flash.stat().st_size == size == partition("files")[1]

    is_cut = expected.pop(".new", None) is not None
    assert (host.operations("list") > 0) == is_cut, "the first command removes what a power cut left over"
    assert host.operations("list") == 0
    shown = {file: entry for file, entry in expected.items() if not file.startswith(".")}
    files = host.files()
    assert {file: size_and_sha(data) for file, data in files.items()} == shown

    files["a new file.bin"] = b"new" * 5000
    host.ok("put", "a new file.bin", data=files["a new file.bin"])
    disk = Disk(host, tmp_path).export()
    assert disk.files() == files
    assert host.operations("disk-import", disk.image, "--eject") == 0
    assert disk.take_over() == [] and host.files() == files
    internal = {file: entry for file, entry in expected.items() if file.startswith(".")}
    assert {file: size_and_sha(host.ok("get-internal", file)) for file in internal} == internal


def go_on(host, tmp_path, site, plan, recording, events):
    """Goes on with an old scan. Gives what is shown, the rows added to the recording, and what the desktop program
    makes of the recording before and after."""
    def read():
        path = tmp_path / recording
        path.write_bytes(host.files()[recording])
        return read_scan(site, [path])

    old, before = read(), host.files()
    assert before[plan] == ("\n".join(site.plan_lines()) + "\n").encode()
    shown = texts(host, [*frames(range(60), rssi=120, snr=40, site=site.id.upper()), *events], plan=plan)
    new, after = read(), host.files()
    rows = after.pop(recording).removeprefix(before.pop(recording)).decode()
    assert after == before, "only the recording has changed"
    return shown, rows, old, new


def rows_of(place, count):
    """A measurement as in `go_on`, without a frame lost; the line end before it is the one after a power-up."""
    return (f"\n{place},0,0,,\n" + "".join(f"{place},{station},{seq},-60.0,10.0\n" for seq in range(1, count + 1)
                                          for station in (1, 2, 3, 4)) + f"{place},0,{count},,\n")


def test_the_scan_of_stage_1_goes_on_where_the_power_was_cut(fwhost, tmp_path):
    """1 3 was skipped, 1 2 repeated, 4 1 chosen by hand and broken off. Of 80 measurements 5 are complete."""
    site = Site("garden", Settings(width_m=40.0, height_m=30.0, spacing_m=10.0), 20)
    shown, rows, old, new = go_on(open_set(fwhost, tmp_path, "stage-1"), tmp_path, site, "plan.csv", "scan-001.csv",
                                  [(at(0), "start"), (at(25), "finish")])
    assert shown == ["fits 74 of 74", "next 4 1", "waiting 4 1", "begin 4 1", "done 4 1", "next 2 3", "closed"]
    assert rows == rows_of("4,1", 20)
    complete = {(1, 1), (1, 2), (1, 4), (2, 1), (2, 2)}
    assert set(old.measurements) == complete and set(new.measurements) == complete | {(4, 1)}
    # About the file itself: only the one broken off. That the scan is not finished stands in other warnings.
    for scan in (old, new):
        (path, warning), = scan.file_warnings
        assert "node 4, direction 1 was started but not finished; left out" in warning
    # 5 and 6 measurements of 20 frames, some lost on the way
    assert old.frames_expected == 100 and all(90 <= n < 100 for n in old.frames_received)
    assert new.frames_received == [n + 20 for n in old.frames_received]


def test_the_other_scan_of_stage_1_goes_on_with_its_own_marks(fwhost, tmp_path):
    """Node 1 and 2 2 were skipped, 2 1 and 2 3 are complete, of 24 measurements."""
    site = Site("yard", Settings(width_m=20.0, height_m=10.0, spacing_m=10.0), 5)
    skipped = [f"skipped {n} {d}" for n, d in [(1, 1), (1, 2), (1, 3), (1, 4), (2, 2)]]
    host = open_set(fwhost, tmp_path, "stage-1")
    shown, rows, old, new = go_on(host, tmp_path, site, "plan-yard.csv", "scan-002.csv", [
        (at(0), "start"), *((at(10 + i), "skip node") for i in range(4)), (at(20), "finish")])
    assert shown == ["fits 17 of 17", "next 2 4", "waiting 2 4", "begin 2 4", "done 2 4", "next 3 1", "next 4 1",
                     "next 5 1", "next 6 1", "finished", *skipped,
                     *(f"skipped {n} {d}" for n in (3, 4, 5, 6) for d in (1, 2, 3, 4)), "closed"]
    assert rows == rows_of("2,4", 5)
    assert set(old.measurements) == {(2, 1), (2, 3)} and set(new.measurements) == {(2, 1), (2, 3), (2, 4)}
    assert old.file_warnings == new.file_warnings == []


# --- stage 2 ---------------------------------------------------------------------------------------------------------

GARDEN_2 = Site("garden", Settings(width_m=30.0, height_m=20.0, spacing_m=10.0), 3)
ROUTE_2 = "Żółty ogród 2.csv"
WITH_MAP_2 = "--map", "map.bin", "--plan", "plan.csv", "--route", ROUTE_2


@pytest.fixture
def stage_2(fwhost, tmp_path):
    return open_set(fwhost, tmp_path, "stage-2")


@pytest.fixture
def field(tmp_path, capsys):
    """Runs a `field` command for the site and gives its report. The site file and all others are in `tmp_path`."""
    def run(command, *names, site=GARDEN_2):
        path = tmp_path / f"{site.name}.json"
        if not path.exists():
            save_site(site, path)
        paths = [name if name.startswith("--") else str(tmp_path / name) for name in names]
        assert main(["field", command, str(path), *paths, "--json"]) == 0
        return json.loads(capsys.readouterr().out)
    return run


def test_the_scan_of_stage_2_goes_on_where_the_power_was_cut(stage_2, tmp_path):
    """1 3 and node 2 were skipped, 1 2 repeated, 5 1 chosen by hand and broken off. Of 24 measurements 5 are
    complete."""
    site = Site("yard", Settings(width_m=20.0, height_m=10.0, spacing_m=10.0), 5)
    shown, rows, old, new = go_on(stage_2, tmp_path, site, "plan-yard.csv", "scan-002.csv",
                                  [(at(0), "start"), (at(8), "finish")])
    assert shown == ["fits 14 of 14", "next 5 1", "waiting 5 1", "begin 5 1", "done 5 1", "next 3 3", "closed"]
    assert rows == rows_of("5,1", 5)
    complete = {(1, 1), (1, 2), (1, 4), (3, 1), (3, 2)}
    assert set(old.measurements) == complete and set(new.measurements) == complete | {(5, 1)}
    for scan in (old, new):
        (path, warning), = scan.file_warnings
        assert "node 5, direction 1 was started but not finished; left out" in warning


def test_the_finished_scan_of_stage_2(stage_2, tmp_path):
    """12 nodes, all measured."""
    before = stage_2.files()
    assert texts(stage_2, [(1000, "finish")]) == ["fits 0 of 0", "finished", "closed"]
    assert stage_2.files() == before
    (tmp_path / "scan.csv").write_bytes(before["scan-001.csv"])
    scan = read_scan(GARDEN_2, [tmp_path / "scan.csv"])
    assert len(scan.measurements) == 48 and scan.warnings == []


def test_the_map_and_the_routes_of_stage_2(stage_2):
    lines = stage_2.ok("map", "map.bin", "--plan", "plan.csv").decode().splitlines()
    shown = dict(line.split(" ", 1) for line in lines)
    assert shown["site"] == GARDEN_2.id and shown["refreshed"] == "no" and shown["usable"] == "1 2 3 4"
    assert (shown["period"], shown["frames"], shown["particles"]) == ("4122", "1", "2000")
    # lines at most 5 m apart in an area of 30 m x 20 m, and a round
    lines = [(0.0, 2.5), (30.0, 2.5), (30.0, 7.5), (0.0, 7.5), (0.0, 12.5), (30.0, 12.5), (30.0, 17.5), (0.0, 17.5)]
    for name, points in (("refresh.csv", lines),
                         (ROUTE_2, [(0.0, 0.0), (30.0, 0.0), (30.0, 20.0), (0.0, 20.0), (0.0, 5.0)])):
        assert stage_2.ok("route", name, "--site", GARDEN_2.id).decode().splitlines() == [
            f"points {len(points)}", *(f"point {n} {x} {y}" for n, (x, y) in enumerate(points, 1))]


def test_the_files_of_a_station_of_stage_2(stage_2):
    assert stage_2.ok("station").decode().startswith(f"station 3\nsite {GARDEN_2.id}\nname garden\nnodes 12\n")


def test_the_program_reads_the_walks_of_stage_2(stage_2, tmp_path, field):
    """2: ended before it began. 3: with a map; 2 skipped and 3 pressed by mistake and taken back. 4: the power was
    cut in update 14."""
    for name, data in stage_2.files().items():
        (tmp_path / name).write_bytes(data)
    presses = [line.split(",")[1:3] for line in (tmp_path / "walk-003.csv").read_text().splitlines()
               if ",point," in line or ",undo," in line]
    assert presses == [["point", "1"], ["point", "3"], ["undo", "3"], ["point", "2"], ["point", "2"], ["point", "3"],
                       ["point", "4"], ["point", "5"]]
    whole, cut = (field("walk", "map.bin", f"walk-{number}.csv") for number in ("003", "004"))
    assert whole["warnings"] == [] and whole["recorded_with"] == whole["map"] == cut["recorded_with"]
    assert whole["points_pressed"] == [1, 2, 3, 4, 5] and whole["updates"] == 28 and whole["mean_live_m"] < 10
    assert cut["warnings"] == ["walk-004.csv has no end: the walk is taken to end with its last frame"]
    assert cut["points_pressed"] == [1, 2, 3] and cut["updates"] == 13
    header = (tmp_path / "walk-002.csv").read_text().splitlines()
    assert len(header) == 6 and header[2] == f"#map,{whole['map']}"


def test_the_refresh_walk_of_stage_2_corrects_the_map(stage_2, tmp_path, field):
    for name in ("scan-001.csv", "map.bin", "walk-001.csv"):
        (tmp_path / name).write_bytes(stage_2.ok("get", name))
    read = field("walk", "map.bin", "walk-001.csv")
    assert read["warnings"] == [] and read["recorded_with"] is None and read["points_pressed"] == [*range(1, 9)]
    made = field("map", "scan-001.csv", "--refresh", "walk-001.csv", "--out", "new.bin")
    assert made["warnings"] == [] and made["refresh"]["updates"] > 20
    stage_2.ok("put", "map.bin", data=(tmp_path / "new.bin").read_bytes())
    assert b"\nrefreshed yes\n" in stage_2.ok("map", "map.bin", "--plan", "plan.csv")


def test_the_next_walk_of_stage_2_is_a_new_file(stage_2, tmp_path, field):
    internal = [f".skipped-{site}" for site in ("21378cb4", "841bea5d")]

    def everything():
        return stage_2.files() | {name: stage_2.ok("get-internal", name) for name in internal}

    before = everything()
    events = [*frames(range(12), site=GARDEN_2.id.upper()), (at(0), "start"), (at(2), "next"), (at(6), "next"),
              (at(11), "finish")]
    shown = [what for _, what in stage_2.play("walk", *WITH_MAP_2, events=events)][1:]
    assert [what for what in shown if not what.startswith("position ")] == [
        "waiting", "begin", "checkpoint 1", "pressed 1", "checkpoint 2", "pressed 2", "checkpoint 3", "saved"]
    after = everything()
    (tmp_path / "walk.csv").write_bytes(after.pop("walk-005.csv"))
    assert after == before
    (tmp_path / "map.bin").write_bytes(before["map.bin"])
    report = field("walk", "map.bin", "walk.csv")
    assert report["warnings"] == [] and report["updates"] == 10 and report["points_pressed"] == [1, 2]


# --- stage 3 ---------------------------------------------------------------------------------------------------------
# By the buttons. The lists show `plan podwórka.csv`, `plan łąki.csv`, `plan.csv`, then `map.bin`,
# `mapa bez poprawki.bin`, then `refresh.csv`, `trasa wokół domu.csv`. The garden is that of stage 2.

MEADOW_3 = Site("meadow", Settings(width_m=20.0, height_m=10.0, spacing_m=10.0), 5)
YARD_3 = Site("yard", Settings(width_m=10.0, height_m=10.0, spacing_m=5.0), 2)


@pytest.fixture
def stage_3(fwhost, tmp_path):
    """{name: content}"""
    return open_set(fwhost, tmp_path, "stage-3").files()


def use_receiver(host, before, events, *options):
    """Gives the answers to `look`, and the files that are new or have changed: {name: (content before, content after)}.
    It is the first program that opens the old flash, with the files `before`."""
    shown = host.play("receiver", *options, events=events)
    after = host.files()
    assert set(before) <= set(after)
    return ([what.removeprefix("look ") for _, what in shown if what.startswith("look ")],
            {name: (before.get(name, b""), data) for name, data in after.items() if before.get(name) != data})


@pytest.fixture
def by_hand(fwhost, tmp_path, stage_3):
    """Presses these buttons from the power-up on, then plays the events, see `use_receiver`."""
    def run(buttons, events):
        return use_receiver(open_set(fwhost, tmp_path, "stage-3"), stage_3,
                            [*tap(100_000, *buttons.split(" ")), *events])
    return run


def heard_at(site):
    """The stations of the site, with the signal of `rows_of`."""
    return frames(range(12), rssi=120, snr=40, site=site.id.upper())


def test_the_finished_scan_of_stage_3(by_hand):
    """One direction of the 12 nodes was skipped."""
    shown, changed = by_hand("middle down down middle", [(at(0, 0), "look"), *tap(at(0), "middle"), (at(1), "look")])
    assert shown == [f"SCAN|3.90V|garden|site {GARDEN_2.id}|nodes 12|left 0|room for all|back|start|other plan",
                     "SCAN|3.90V|ALL MEASURED|skipped 1|2 direction 3|-|-|menu"]
    assert changed == {}


def test_the_scan_of_stage_3_goes_on_where_it_was_switched_off(by_hand, tmp_path):
    """Of 24 measurements 5 are complete; 1 3 and node 2 were skipped, 1 2 repeated, 4 2 chosen by hand and broken
    off. The nodes 1 to 3 are the row at y = 0 from the left, 4 to 6 the one at y = 10 from the right."""
    shown, changed = by_hand("middle down middle", [
        (at(0, 0), "look"), *tap(at(0), "middle"), *heard_at(MEADOW_3), (at(1), "look"), *tap(at(2), "middle"),
        (at(8), "look")])
    ready = "SCAN|3.90V|node {}|direction {}|x {}|y {}|1 -60|2 -60|3 -60|4 -60|-|START measuring|menu"
    assert shown == [f"SCAN|3.90V|meadow|site {MEADOW_3.id}|nodes 6|left 14|room for all|back|start|other plan",
                     ready.format(4, 2, "20.0", "10.0"), ready.format(3, 3, "20.0", "0.0")]
    (name, (before, after)), = changed.items()
    assert name == "scan-002.csv" and after == before + rows_of("4,2", 5).encode()
    complete = {(1, 1), (1, 2), (1, 4), (3, 1), (3, 2)}
    for content, measured in ((before, complete), (after, complete | {(4, 2)})):
        (tmp_path / name).write_bytes(content)
        assert set(read_scan(MEADOW_3, [tmp_path / name]).measurements) == measured


def test_the_next_scan_of_stage_3_is_a_new_file(by_hand):
    """The plan of the yard was only copied."""
    shown, changed = by_hand("middle middle", [(at(0, 0), "look"), *tap(at(0), "middle"), *heard_at(YARD_3),
                                               *tap(at(1), "middle"), (at(4), "look")])
    assert shown[0] == f"SCAN|3.90V|yard|site {YARD_3.id}|nodes 9|left 36|room for all|back|start|other plan"
    assert shown[1].startswith("SCAN|3.90V|node 1|direction 2|")
    head = f"#lorasim-scan,1\n#site,{YARD_3.id}\nnode,direction,station,seq,rssi_dbm,snr_db"
    assert changed == {"scan-003.csv": (b"", (head + rows_of("1,1", 2)).encode())}


def test_the_next_walk_of_stage_3_uses_the_corrected_map(by_hand, tmp_path, field, stage_3):
    (tmp_path / "map.bin").write_bytes(stage_3["map.bin"])
    corrected = read_device_map(tmp_path / "map.bin", GARDEN_2)
    assert corrected.refreshed
    shown, changed = by_hand("down down middle down down middle middle down middle", [
        (at(0, 0.48), "look"), *tap(at(0), "middle"), *heard_at(GARDEN_2), (at(2) - 1, "look"), *tap(at(2), "middle"),
        *tap(at(4), "up"), *tap(at(6), "middle"), *finish(at(11)), (at(12), "look")])
    before, begun, saved = shown
    assert re.fullmatch(rf"WALK\|3.90V\|site {GARDEN_2.id}\|map {corrected.id}\|route 5 points\|room for \d+ h"
                        r"\|back\|start\|other files", before)
    assert re.fullmatch(r"WALK\|3.90V\|0:06\|next 1\|of 5\|heard 4\|x [\d.]+\|y [\d.]+\|1 -60\|2 -60\|3 -60\|4 -60"
                        r"\|-\|CHECKPOINT 1\|menu", begun)
    assert saved == "WALK|3.90V|SAVED|walk-006.csv|-|ok|-"  # 001 was deleted, 002 to 005 are there
    (name, (_, walk)), = changed.items()
    assert name == "walk-006.csv"
    (tmp_path / name).write_bytes(walk)
    report = field("walk", "map.bin", name)
    assert report["warnings"] == [] and report["recorded_with"] == report["map"] == corrected.id
    assert report["updates"] == 10 and report["points_pressed"] == [1, 2]


def test_the_program_reads_the_files_of_stage_3(stage_3, tmp_path, field):
    """Walk 2: the refresh walk, 6 skipped. 3: with the first map. 4: with the corrected one, 3 skipped. 5: without a
    map. In 2 and 3 checkpoint 2 was pressed too early and taken back."""
    for name, data in stage_3.items():
        (tmp_path / name).write_bytes(data)
    for name, site in (("plan.csv", GARDEN_2), ("plan łąki.csv", MEADOW_3), ("plan podwórka.csv", YARD_3)):
        assert stage_3[name].decode().splitlines() == site.plan_lines()
    assert len(read_scan(GARDEN_2, [tmp_path / "scan-001.csv"]).measurements) == 47
    first, corrected = (read_device_map(tmp_path / name, GARDEN_2).id for name in ("mapa bez poprawki.bin", "map.bin"))
    for number, map_id, points in ((2, None, [1, 2, 3, 4, 5, 7, 8]), (3, first, [1, 2, 3, 4, 5]),
                                   (4, corrected, [1, 2, 4, 5]), (5, None, [1, 2, 3, 4, 5])):
        report = field("walk", "map.bin", f"walk-00{number}.csv")
        assert (report["recorded_with"], report["points_pressed"]) == (map_id, points)
        assert (b",undo,2," in stage_3[f"walk-00{number}.csv"]) == (number in (2, 3))
    field("map", "scan-001.csv", "--refresh", "walk-002.csv", "--out", "new.bin")
    assert (tmp_path / "new.bin").read_bytes() == stage_3["map.bin"]


# --- stage 4 ---------------------------------------------------------------------------------------------------------
# The whole devices. The lists show `plan łąki.csv`, `plan.csv`, then `map.bin`, `mapa bez poprawki.bin`, then
# `refresh.csv`, `trasa wokół sadu.csv`. The orchard has the short period of the other band.

ORCHARD_4 = Site("orchard", Settings(width_m=30.0, height_m=20.0, spacing_m=10.0, sub_band="869.4-869.65", sf=8,
                                     bw_khz=250, payload_bytes=12), 5)
MEADOW_4 = Site("meadow", Settings(width_m=20.0, height_m=10.0, spacing_m=10.0), 3)
START_4 = 4 * S  # when cycle 0 of the stations begins
FAST_4 = 413_000


def around_4(cycles, me=0):
    """The stations of the orchard but this one. Its frames have two bytes more than what they say."""
    return [(time, what.replace(" 120 40", "0000 120 40"))
            for time, what in others(cycles, me, FAST_4, START_4, ORCHARD_4.id)]


@pytest.fixture
def stage_4(fwhost, tmp_path):
    """{name: content}"""
    return open_set(fwhost, tmp_path, "stage-4").files()


@pytest.fixture
def whole_receiver(fwhost, tmp_path, stage_4):
    """Presses these buttons from the first second on, then plays the events, see `use_receiver`."""
    def run(buttons, events):
        return use_receiver(open_set(fwhost, tmp_path, "stage-4"), stage_4, [
            (0, "battery 3900"), *tap(S, *buttons.split(" ")), *events], "--chips", tmp_path / "chips.txt")
    return run


def test_the_finished_scan_of_stage_4(whole_receiver):
    """One direction of the 12 nodes was skipped."""
    shown, changed = whole_receiver("middle down middle", [(3 * S, "look"), *tap(4 * S, "middle"), (5 * S, "look")])
    assert shown == [f"SCAN|3.90V|orchard|site {ORCHARD_4.id}|nodes 12|left 0|room for all|back|start|other plan",
                     "SCAN|3.90V|ALL MEASURED|skipped 1|2 direction 3|-|-|menu"]
    assert changed == {}


def test_the_scan_of_stage_4_goes_on_where_it_was_switched_off(whole_receiver, tmp_path):
    """Of 24 measurements 5 are complete; 1 3 and node 2 were skipped, 1 2 repeated, 4 2 chosen by hand and broken
    off."""
    def cycle(number):
        return START_4 + number * 4_122_000

    heard = others(range(9), 0, 4_122_000, START_4, MEADOW_4.id)
    shown, changed = whole_receiver("middle middle", [(3 * S, "look"), *tap(cycle(0), "middle"), *heard,
                                                      *tap(cycle(2) - S, "middle"), (cycle(7), "look")])
    assert shown[0] == f"SCAN|3.90V|meadow|site {MEADOW_4.id}|nodes 6|left 14|room for all|back|start|other plan"
    assert shown[1].startswith("SCAN|3.90V|node 3|direction 3|x 20.0|y 0.0|")
    (name, (before, after)), = changed.items()
    assert name == "scan-002.csv" and after == before + rows_of("4,2", 3).encode()
    complete = {(1, 1), (1, 2), (1, 4), (3, 1), (3, 2)}
    for content, measured in ((before, complete), (after, complete | {(4, 2)})):
        (tmp_path / name).write_bytes(content)
        assert set(read_scan(MEADOW_4, [tmp_path / name]).measurements) == measured


def test_the_next_walk_of_stage_4_uses_the_corrected_map(whole_receiver, tmp_path, field, stage_4):
    (tmp_path / "map.bin").write_bytes(stage_4["map.bin"])
    corrected = read_device_map(tmp_path / "map.bin", ORCHARD_4)
    assert corrected.refreshed
    begin = START_4 + 5 * FAST_4  # the walk begins with this cycle
    shown, changed = whole_receiver("down down middle down middle middle down middle", [
        (START_4 - S // 2, "look"), *around_4(range(80)), *tap(begin - FAST_4 // 2, "middle"),
        *tap(begin + 5 * S, "middle"), *tap(begin + 12 * S, "middle"), *finish(begin + 21 * S),
        (begin + 23 * S, "look")])
    before, saved = shown
    assert re.fullmatch(rf"WALK\|3.90V\|site {ORCHARD_4.id}\|map {corrected.id}\|route 5 points\|room for \d+ h"
                        r"\|back\|start\|other files", before)
    assert saved == "WALK|3.90V|SAVED|walk-006.csv|-|ok|-"  # 001 was deleted, 002 to 005 are there
    (name, (_, walk)), = changed.items()
    assert name == "walk-006.csv"
    (tmp_path / name).write_bytes(walk)
    report = field("walk", "map.bin", name, site=ORCHARD_4)
    assert report["warnings"] == [] and report["recorded_with"] == report["map"] == corrected.id
    assert report["updates"] == 10 and report["points_pressed"] == [1, 2]  # 21.8 s, 2.065 s each


def test_the_program_reads_the_files_of_stage_4(stage_4, tmp_path, field):
    """Walk 2: the refresh walk, 6 skipped. 3: with the first map. 4: with the corrected one, 3 skipped. 5: without a
    map. In 2 and 3 checkpoint 2 was pressed too early and taken back."""
    for name, data in stage_4.items():
        (tmp_path / name).write_bytes(data)
    for name, site in (("plan.csv", ORCHARD_4), ("plan łąki.csv", MEADOW_4)):
        assert stage_4[name].decode().splitlines() == site.plan_lines()
    assert len(read_scan(ORCHARD_4, [tmp_path / "scan-001.csv"]).measurements) == 47
    first, corrected = (read_device_map(tmp_path / name, ORCHARD_4).id
                        for name in ("mapa bez poprawki.bin", "map.bin"))
    for number, map_id, points in ((2, None, [1, 2, 3, 4, 5, 7, 8]), (3, first, [1, 2, 3, 4, 5]),
                                   (4, corrected, [1, 2, 4, 5]), (5, None, [1, 2, 3, 4, 5])):
        report = field("walk", "map.bin", f"walk-00{number}.csv", site=ORCHARD_4)
        assert (report["recorded_with"], report["points_pressed"]) == (map_id, points)
        assert (b",undo,2," in stage_4[f"walk-00{number}.csv"]) == (number in (2, 3))
    field("map", "scan-001.csv", "--refresh", "walk-002.csv", "--out", "new.bin", site=ORCHARD_4)
    assert (tmp_path / "new.bin").read_bytes() == stage_4["map.bin"]


def test_the_station_of_stage_4_goes_on_sending(fwhost, tmp_path, stage_4):
    """Its files took the place of those of the meadow. It is number 3 in the orchard, after 2 and 4."""
    host, log = open_set(fwhost, tmp_path, "stage-4-station"), tmp_path / "chips.txt"
    before = host.files()
    assert before == {"station.txt": b"3", **{name: stage_4[name] for name in ("plan.csv", "map.bin")}}
    heard, end = around_4(range(41), 3), START_4 + 41 * FAST_4
    shown = host.play("transmitter", "--chips", log, code=3, events=[(0, "battery 3700"), *heard, (end, "off")])
    found = {raw: time for time, raw in sent(shown)}
    missing = [(time, what.split(" ")[1]) for time, what in around_4(range(10, 41)) if (time, what) not in heard]
    assert len(missing) == 31 and all(abs(found.get(raw, 0) - time) <= 150 for time, raw in missing)
    lines = [line.split(" ") for line in log.read_text().splitlines()]
    pattern = blinks([(int(time), *rest) for time, *rest in lines], S, end)
    assert "1400 200 200 200 200 200 1400" in " ".join(map(str, pattern))
    assert host.files() == before
