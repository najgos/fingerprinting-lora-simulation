"""The route of a walk: its file, the lines of a refresh walk, and what is refused."""
import pytest

from lorasim.routes import make_lines, make_route, read_route, save_route
from lorasim.simulation import Settings
from lorasim.sites import Site

SITE = Site("Test site", Settings(width_m=20.0, height_m=10.0, spacing_m=10.0), 2)


def test_the_file_and_its_length(tmp_path):
    route = make_route(SITE, [(0, 0), (3, 4), (3, 9.12349)])
    save_route(SITE, route, tmp_path / "route.csv")
    assert (tmp_path / "route.csv").read_bytes().decode("ascii") == (
        f"#lorasim-route,1\n#site,{SITE.id}\npoint,x_m,y_m\n1,0.0,0.0\n2,3.0,4.0\n3,3.0,9.123\n")
    assert route.length_m == route.walking_time_s == pytest.approx(5 + 5.123)
    assert route.warnings == []
    assert read_route(tmp_path / "route.csv", SITE).points.tolist() == [[0, 0], [3, 4], [3, 9.123]]


def test_lines_of_a_refresh_walk():
    # 10 m high, at most 4 m apart: 3 lines, each in the middle of a third of the area, there and back.
    route = make_lines(SITE, 4.0)
    assert route.points.tolist() == [[0, 1.667], [20, 1.667], [20, 5], [0, 5], [0, 8.333], [20, 8.333]]
    assert route.length_m == pytest.approx(3 * 20 + 2 * 10 / 3, abs=0.01)


def test_a_coordinate_may_be_rounded_out_of_the_area():
    """The plan gives the width 20.0006 m as 20.001, so the receiver may too."""
    wide = Site("Test site", Settings(width_m=20.0006, height_m=10.0, spacing_m=10.0), 2)
    assert make_route(wide, [(0, 0), (20.0006, 0)]).points[1].tolist() == [20.001, 0]
    with pytest.raises(ValueError, match="checkpoint 2 at 20.002,0.0 is outside"):
        make_route(wide, [(0, 0), (20.002, 0)])


@pytest.mark.parametrize(("points", "words"), [
    ([(0, 0)], "2 to 999 checkpoints, got 1"),
    ([(0, 5 * (i % 2)) for i in range(1000)], "2 to 999 checkpoints, got 1000"),
    ([(0, 0), (20.1, 0)], "checkpoint 2 at 20.1,0.0 is outside the area of 20 m x 10 m"),
    ([(0, -0.1), (5, 5)], "checkpoint 1 at 0.0,-0.1 is outside"),
    ([(0, 0), (5, 5), (5, 5.99)], "checkpoints 2 and 3 are 0.99 m apart, less than 1 m"),
])
def test_no_route(points, words):
    with pytest.raises(ValueError) as refusal:
        make_route(SITE, points)
    assert words in str(refusal.value)


def test_checkpoints_one_metre_apart():
    # 10.1 - 9.1 is a little less than 1 in the computer.
    assert len(make_route(SITE, [(9.1, 0), (10.1, 0), (10.7, 0.8)]).points) == 3


@pytest.mark.parametrize(("gap", "words"), [(0.0, "greater than 0"), (0.5, "0.5 m apart, less than 1 m"),
                                            (1e-9, "longer than 3 hours")])
def test_no_lines(gap, words):
    with pytest.raises(ValueError, match=words):
        make_lines(SITE, gap)


@pytest.mark.parametrize(("width", "band", "updates"), [
    # One line. Every station sends once in 4.122 s, so 20 updates take 82.44 s; in the other sub-band once in 0.413 s
    # with 5 frames in an update, so 41.3 s.
    (82.4, "868.0-868.6", 19), (82.5, "868.0-868.6", None), (4.2, "868.0-868.6", 1),
    (41.2, "869.4-869.65", 19), (41.4, "869.4-869.65", None)])
def test_lines_too_short_for_a_refresh_walk_warn(width, band, updates):
    narrow = Site("Narrow", Settings(width_m=width, height_m=2.0, spacing_m=10.0, sub_band=band), 1)
    warnings = make_lines(narrow, 5.0).warnings
    if updates is None:
        assert warnings == []
    else:
        (text,) = warnings
        assert f"only {updates} update{'s' if updates > 1 else ''} at 1 m/s" in text
        assert "a refresh walk needs 20 to correct a map" in text
    # Any other route may be as short as the person likes.
    assert make_route(narrow, [(0, 1), (width, 1)]).warnings == []


def test_a_walk_longer_than_a_recording_warns():
    # 100 km there and back at 1 m/s: 55.6 hours.
    huge = Site("Huge", Settings(width_m=100_000.0, height_m=10.0, spacing_m=50_000.0), 1)
    warnings = make_route(huge, [(0, 0), (100_000, 0), (0, 0)]).warnings
    assert len(warnings) == 1 and "about 56 hours" in warnings[0] and "24 hours" in warnings[0]


@pytest.mark.parametrize(("rows", "words"), [
    (["1,0.0,0.0", "3,5.0,0.0"], "line 5: checkpoint 3 where 2 should be"),
    (["1,0.0,0.0", "2,5.0"], "line 5: 2 columns instead of 3"),
    (["1,0.0,0.0", "2,20.5,0.0"], "line 5: x_m must be a number from 0 to 20.0"),
    (["1,0.0,0.0", "2,nan,0.0"], "line 5: x_m must be"),
    (["1,0.0,0.0"], "2 to 999 checkpoints"),
    (["1,0.0,0.0", "2,0.5,0.0"], "0.5 m apart"),
])
def test_a_faulty_route_is_refused_as_a_whole(rows, words, tmp_path):
    path = tmp_path / "bad.csv"
    path.write_text("\n".join(["#lorasim-route,1", f"#site,{SITE.id}", "point,x_m,y_m", *rows]) + "\n")
    with pytest.raises(ValueError) as refusal:
        read_route(path, SITE)
    assert "bad.csv" in str(refusal.value) and words in str(refusal.value)


@pytest.mark.parametrize(("content", "words"), [
    (b"#lorasim-route,1\n#site,SITE\n1,0.0,0.0\n2,5.0,0.0\n", "the line 'point,x_m,y_m' is missing"),
    (b"#lorasim-route,1\n#site,SITE\n", "the line 'point,x_m,y_m' is missing"),
    # The last coordinate could have been 12.5: the end of the file is missing.
    (b"#lorasim-route,1\n#site,SITE\npoint,x_m,y_m\n1,0.0,0.0\n2,12", "was cut: its last line has no line end"),
    (b"#lorasim-route,1\n#site,SITE\npoint,x_m,y_m\n1,0.0,0.0\n2,1.0,0.0", "was cut: its last line has no line end"),
])
def test_a_cut_route_is_refused(content, words, tmp_path):
    path = tmp_path / "cut.csv"
    path.write_bytes(content.replace(b"SITE", SITE.id.encode("ascii")))
    with pytest.raises(ValueError) as refusal:
        read_route(path, SITE)
    assert "cut.csv" in str(refusal.value) and words in str(refusal.value)
