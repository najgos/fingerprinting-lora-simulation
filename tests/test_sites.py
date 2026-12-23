"""The site of a real scan: its nodes, its id, the plan and the site file."""
import json

import pytest

from lorasim.simulation import Settings
from lorasim.sites import SITE_FIELDS, Site, read_site, save_plan, save_site

# Written by hand from the description of the file. The id is the start of the SHA-256 of its lines #name, #area,
# #radio and of the nodes, computed with sha256sum; a program that computes another one refuses the scans made so far.
EXAMPLE_PLAN = """\
#lorasim-plan,1
#site,32a93ba7
#name,example
#area,20.0,10.0
#station,1,0.0,0.0
#station,2,20.0,0.0
#station,3,0.0,10.0
#station,4,20.0,10.0
#radio,868100000,7,125000,13.0,10
#period,4122
#frames,2
node,x_m,y_m
1,0.0,0.0
2,10.0,0.0
3,20.0,0.0
4,20.0,10.0
5,10.0,10.0
6,0.0,10.0
"""


def example(name="example", frames=2, **settings):
    return Site(name, Settings(**{"width_m": 20.0, "height_m": 10.0, "spacing_m": 10.0, **settings}), frames)


def test_plan_of_the_example(tmp_path):
    save_plan(example(), tmp_path / "plan.csv")
    assert (tmp_path / "plan.csv").read_bytes() == EXAMPLE_PLAN.encode("ascii")


def test_every_other_line_runs_backwards_and_coordinates_are_rounded():
    site = example(width_m=25.0, height_m=20.0)
    nodes = [line.split(",")[1:] for line in site.plan_lines()[-12:]]
    there = ["0.0", "8.333", "16.667", "25.0"]
    assert nodes == [[x, "0.0"] for x in there] + [[x, "10.0"] for x in there[::-1]] + [[x, "20.0"] for x in there]


def test_no_number_of_the_plan_has_an_exponent():
    site = example(tx_dbm=0.00001, stations=((1e17, 0), (-2.5e16, 0), (0, 0.00001), (20, 0.001)))
    lines = site.plan_lines()
    assert lines[4:9] == ["#station,1,100000000000000000.0,0.0", "#station,2,-25000000000000000.0,0.0",
                          "#station,3,0.0,0.0", "#station,4,20.0,0.001", "#radio,868100000,7,125000,0.00001,10"]
    wide = example(width_m=1e17, height_m=1e17, spacing_m=1e17).plan_lines()
    assert wide[3] == "#area,100000000000000000.0,100000000000000000.0"
    assert wide[-1] == "4,0.0,100000000000000000.0"


def test_measuring_time_worked_out_by_hand():
    # 41.216 ms on the air at 1 % duty cycle: 4.1216 s; x 6 nodes x 4 directions x 2 frames = 197.8368 s
    assert example().measuring_time_s == pytest.approx(197.8368, abs=1e-9)
    # In the 10 % sub-band 412.16 ms, rounded up in the plan.
    assert "#period,413" in example(sub_band="869.4-869.65").plan_lines()


def test_only_what_the_recordings_depend_on_changes_the_id():
    site = example()
    same = [example(frames=3), example(stations=((0, 0), (20, 0), (0, 10), (19, 10))), example(gap_ms=20.0),
            example(h_station_m=3.0)]
    others = [example(name="example 2"), example(width_m=20.5), example(spacing_m=9.0), example(sf=8),
              example(tx_dbm=12.0), example(payload_bytes=11), example(sub_band="869.4-869.65"), example(bw_khz=250)]
    assert {other.id for other in same} == {site.id}
    assert len({site.id, *(other.id for other in others)}) == 9


@pytest.mark.parametrize("name", ["a", "x" * 40, "Test site-2_b", "-"])
def test_names(name):
    assert example(name=name).name == name


@pytest.mark.parametrize("name", ["", " ", " a", "a ", "x" * 41, "a,b", "\u0141ka", "a\n", "a\tb", None])
def test_refused_names(name):
    with pytest.raises(ValueError, match="the name of the site"):
        example(name=name)


@pytest.mark.parametrize("change", [
    {"frames": 0}, {"frames": 1001}, {"frames": 2.0}, {"width_m": 0.0}, {"payload_bytes": 9}, {"spacing_m": 0.01},
    {"sub_band": "869.4-869.65", "bw_khz": 500}, {"stations": ((0, 0),)},
    {"gap_ms": 1e308}, {"gap_ms": 4.5e307}])  # a period that is not finite in s, or only in the ms of the plan
def test_refused_values(change):
    with pytest.raises(ValueError):
        example(**change)


def test_the_site_file_reads_back(tmp_path):
    path = tmp_path / "site.json"
    site = example(stations=((1.0, 2.0), (19.5, 0.0), (0.0, 9.0), (20.0, 10.0)), sf=9, gap_ms=20.0, frames=7)
    save_site(site, path)
    again = read_site(path)
    assert again.plan_lines() == site.plan_lines() and again.frames_per_direction == 7
    assert [getattr(again.settings, f) for f in ("sf", "gap_ms", "h_station_m")] == [9, 20.0, 2.0]
    before = path.read_bytes()
    with pytest.raises(FileExistsError):
        save_site(example(), path)
    assert path.read_bytes() == before


def test_a_byte_order_mark_is_ignored(tmp_path):
    save_site(example(), tmp_path / "site.json")
    (tmp_path / "marked.json").write_bytes(b"\xef\xbb\xbf" + (tmp_path / "site.json").read_bytes())
    assert read_site(tmp_path / "marked.json") == example()


def test_a_site_file_holds_every_setting_of_the_site():
    assert set(SITE_FIELDS) == {
        "width_m", "height_m", "spacing_m", "stations", "h_station_m", "h_receiver_m", "sub_band", "sf", "bw_khz",
        "tx_dbm", "gain_dbi", "payload_bytes", "gap_ms", "noise_figure_db"}


@pytest.mark.parametrize("change", [
    {"kind": "other"}, {"version": 2}, {"name": ""}, {"name": 5}, {"frames_per_direction": 0}, {"settings": {}},
    {"settings": None}, {"width_m": -1.0}, {"width_m": "20"}, {"width_m": 10**400}, {"sub_band": []}, {"sf": 13},
    {"stations": 5}, {"payload_bytes": 5}])
def test_a_damaged_site_file_is_refused_by_name(change, tmp_path):
    path = tmp_path / "site.json"
    save_site(example(), path)
    content = json.loads(path.read_text(encoding="utf-8"))
    key, value = next(iter(change.items()))
    (content if key in content else content["settings"])[key] = value
    path.write_text(json.dumps(content), encoding="utf-8")
    with pytest.raises(ValueError, match="site.json"):
        read_site(path)


@pytest.mark.parametrize("content", [b"", b"{", b"[]", b'{"a": 1}', b"\x89PNG\xff\x00", b"[" * 100_000],
                         ids=["empty", "broken", "list", "foreign", "picture", "deep"])
def test_a_file_that_is_no_site_file(content, tmp_path):
    (tmp_path / "x.json").write_bytes(content)
    with pytest.raises(ValueError, match="x.json' is not a site file"):
        read_site(tmp_path / "x.json")


def test_a_missing_site_file(tmp_path):
    with pytest.raises(ValueError, match="cannot read the site file .*none.json': no such file"):
        read_site(tmp_path / "none.json")
