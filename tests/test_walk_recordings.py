"""Reading the recording of a walk: everything expected here is worked out by hand."""
import math
from types import SimpleNamespace

import numpy as np
import pytest

from lorasim.simulation import Settings
from lorasim.sites import Site
from lorasim.walk_recordings import read_walk


def site(gap_ms, **settings):
    return Site("Test site", Settings(width_m=20.0, height_m=10.0, spacing_m=10.0, gap_ms=gap_ms,
                                      sub_band="869.4-869.65", **settings), 2)


# A frame is 41.216 ms in the air, so 4 stations with this gap need 1 s; an update of about 2 s has 2 frames.
SITE = site(208.784)
COLUMNS = "time_ms,event,number,x_m,y_m,rssi_dbm,snr_db"
HEADER = ["#lorasim-walk,1", f"#site,{SITE.id}", "#map,dd70c903", "#period,1000", "#update,2", COLUMNS]

# 16 m in 8 s, 4 s of standing, checkpoint 3 not pressed, 16 m back in 8 s, 3 s more.
PRESSES = ["0,point,1,0.0,0.0,,", "8000,point,2,16.0,0.0,,", "12000,point,2,16.0,0.0,,", "16000,point,4,16.0,10.0,,",
           "24000,point,5,0.0,10.0,,"]
FRAMES = ["100,frame,1,,,-60.0,9.5", "1900,frame,2,,,-70,9", "1100,frame,1,,,-61.0,9.5",  # update 0
          "2000,frame,1,,,-50.5,9.5", "3999,frame,1,,,-51.5,-3.25", "3999,frame,4,,,-90,1",  # update 1
          "25999,frame,3,,,-80.0,1",  # update 12, the last whole one
          "26500,frame,3,,,-20.0,1"]  # in the second that is left over
LIVE = ["2000,live,2,1.5,2.5,,", "4000,live,2,3.0,4.0,,", "26000,live,0,5.0,6.0,,"]
END = "27000,end,,,,,"
ALL = [*PRESSES, *FRAMES, *LIVE, END]
KNOWN = {0: (2, 0), 1: (6, 0), 2: (10, 0), 3: (14, 0), 4: (16, 0), 5: (16, 0),
         8: (14, 10), 9: (10, 10), 10: (6, 10), 11: (2, 10)}
NOT_PRESSED = "walk.csv: not pressed: checkpoint 3"


def write(tmp_path, rows, header=HEADER, end="\n"):
    path = tmp_path / "walk.csv"
    path.write_bytes(("\n".join([*header, *rows]) + end).encode("latin-1"))
    return path


def read(tmp_path, rows, **form):
    return read_walk(write(tmp_path, rows, **form), SITE)


def refusal(tmp_path, rows, where=SITE, device_map=None, **form):
    with pytest.raises(ValueError) as refused:
        read_walk(write(tmp_path, rows, **form), where, device_map)
    assert "walk.csv" in str(refused.value)
    return str(refused.value)


def lines_named(walk):
    """The numbers of the lines in the warnings, and the warnings about anything else."""
    named = [w.split("line ")[1].split(":")[0] for w in walk.warnings if w.startswith("walk.csv, line ")]
    return [int(n) for n in named], [w for w in walk.warnings if not w.startswith("walk.csv, line ")]


def assert_known(walk, expected):
    for update, place in enumerate(walk.known):
        assert place.tolist() == pytest.approx(expected.get(update, (math.nan, math.nan)), nan_ok=True), update


def assert_same(walk, other):
    for name in ("rssi", "live", "known", "facing"):
        assert np.array_equal(getattr(walk, name), getattr(other, name), equal_nan=True), name
    assert walk.presses == other.presses and walk.duration_s == other.duration_s


def test_a_whole_walk(tmp_path):
    walk = read(tmp_path, ALL)
    assert (walk.map_id, walk.period_ms, walk.frames, walk.duration_s) == ("dd70c903", 1000, 2, 27.0)
    # 27 s hold 13 whole updates of 2 s; the middle of the first is at 1 s.
    assert walk.interval_s == 2.0 and walk.time_s.tolist() == [1 + 2 * k for k in range(13)]
    rssi = np.full((13, 4), np.nan)
    rssi[0, :2], rssi[1, 0], rssi[1, 3], rssi[12, 2] = (-60.5, -70), -51.0, -90, -80
    assert np.array_equal(walk.rssi, rssi, equal_nan=True)
    live = np.full((13, 2), np.nan)
    live[0], live[1], live[12] = (1.5, 2.5), (3, 4), (5, 6)
    assert np.array_equal(walk.live, live, equal_nan=True)
    assert_known(walk, KNOWN)
    assert walk.facing.tolist() == pytest.approx([0] * 4 + [math.nan] * 4 + [math.pi] * 4 + [math.nan], nan_ok=True)
    assert walk.points_pressed == [1, 2, 4, 5] and walk.presses[2] == (12000, 2, 16.0, 0.0)
    assert walk.warnings == [NOT_PRESSED] and walk.points_missing == [3]
    # The way from checkpoint 2 to 4 is not known, and at 2 the person stands.
    # In steps of an update.
    times, places = walk.known_path
    gap = [math.nan] * 2
    assert times.tolist() == pytest.approx([0, 2, 4, 6, 8, 10, 12, math.nan, 16, 18, 20, 22, 24], nan_ok=True)
    assert np.array_equal(places, [(0, 0), (4, 0), (8, 0), (12, 0), (16, 0), (16, 0), (16, 0), gap, (16, 10), (12, 10),
                                   (8, 10), (4, 10), (0, 10)], equal_nan=True)


def test_the_order_of_the_rows_and_the_line_ends_do_not_matter(tmp_path):
    walk = read(tmp_path, ALL)
    assert_same(read(tmp_path, [*ALL[-2::-1], END]), walk)
    assert_same(read(tmp_path, [row + "\r" for row in [*ALL, ""]], header=[row + "\r" for row in HEADER]), walk)


def test_a_place_at_the_time_of_a_press(tmp_path):
    # The middle of update 0 is the moment of a press, those of 1 and 2 of the two presses of a pause.
    walk = read(tmp_path, ["1000,point,1,2.0,3.0,,", "3000,point,2,4.0,3.0,,", "5000,point,2,4.0,3.0,,",
                           "9000,point,3,4.0,7.0,,", *FRAMES, END])
    assert_known(walk, {0: (2, 3), 1: (4, 3), 2: (4, 3), 3: (4, 5), 4: (4, 7)})
    assert walk.facing[:5].tolist() == pytest.approx([0, 0, math.nan, math.pi / 2, math.pi / 2], nan_ok=True)


def test_without_enough_presses_nothing_is_known(tmp_path):
    for presses in ([], PRESSES[:1], [PRESSES[0], PRESSES[3]]):
        walk = read(tmp_path, [*presses, *FRAMES, END])
        assert np.isnan(walk.known).all() and np.isnan(walk.facing).all() and len(walk.presses) == len(presses)
        assert walk.known_path[0].size == 0 and walk.known_path[1].shape == (0, 2)


# (rows added below the presses, frames and live rows; the lines named; the presses that count as (time in s, number)).
# The first added row is line 23.
@pytest.mark.parametrize(("added", "named", "pressed"), [
    # A press by mistake, taken back; then the right one.
    (["13000,point,3,16.0,5.0,,", "13500,undo,3,,,,"], [], "0:1 8:2 12:2 16:4 24:5"),
    (["13000,point,3,16.0,5.0,,", "13500,undo,3,,,,", "14000,point,3,16.0,5.0,,"], [], "0:1 8:2 12:2 14:3 16:4 24:5"),
    # The undo of a second press leaves the first, two undos take both.
    (["12500,undo,2,,,,"], [], "0:1 8:2 16:4 24:5"),
    (["12500,undo,2,,,,", "12600,undo,2,,,,"], [], "0:1 16:4 24:5"),
    # The undo of everything, and one more.
    (["100,undo,1,,,,"], [], "8:2 12:2 16:4 24:5"),
    (["100,undo,1,,,,", "101,undo,1,,,,"], [24], "8:2 12:2 16:4 24:5"),
    (["0,undo,1,,,,"], [], "8:2 12:2 16:4 24:5"),  # at the time of the press, in a later line
    # With another number than that of the latest press.
    (["12500,undo,1,,,,"], [23], "0:1 8:2 12:2 16:4 24:5"),
    (["17000,undo,2,,,,", "17001,undo,4,,,,"], [23], "0:1 8:2 12:2 24:5"),
    # An earlier checkpoint again, also as the latest press before an undo: that takes back the latest one that counts.
    (["17000,point,2,16.0,0.0,,"], [23], "0:1 8:2 12:2 16:4 24:5"),
    (["17000,point,2,16.0,0.0,,", "17001,undo,4,,,,", "17002,undo,2,,,,"], [], "0:1 8:2 12:2 24:5"),
    # A press taken back does not stand in the way of a smaller number.
    (["13000,point,9,16.0,5.0,,", "13500,undo,9,,,,", "14000,point,3,16.0,5.0,,"], [], "0:1 8:2 12:2 14:3 16:4 24:5"),
    # The same checkpoint at another place.
    (["12500,point,2,16.0,0.5,,"], [23], "0:1 8:2 12:2 16:4 24:5"),
])
def test_presses_taken_back_and_out_of_order(added, named, pressed, tmp_path):
    walk = read(tmp_path, [*ALL[:-1], *added, "26999,end,,,,,"])
    assert lines_named(walk)[0] == named
    assert " ".join(f"{p.time_ms / 1000:g}:{p.number}" for p in walk.presses) == pressed


@pytest.mark.parametrize("row", [
    "200,frame,1,,,-20.0,9.5",  # a second frame of the station in the cycle
    "2000,live,4,9.0,9.0,,",  # a second live row of the update
    "2001,live,4,9.0,9.0,,",  # not at the end of an update
    "1000,live,4,9.0,9.0,,",  # at the end of a cycle only
    "0,live,4,9.0,9.0,,",  # no update ends there
    "6000,live,5,9.0,9.0,,",
    "6000,live,4,20.5,9.0,,",
    "6000,live,4,9.0,-0.5,,",
    "6000,live,4,9.0,9.0,-60,",
    "13000,point,0,16.0,5.0,,",
    "13000,point,1000,16.0,5.0,,",
    "13000,point,3,16.0,10.5,,",
    "13000,point,3,,,,",
    "13000,point,3,16.0,5.0,,1",
    "12500,undo,2,16.0,0.0,,",
    "12500,undo,,,,,",
    "5000,frame,0,,,-60,9",
    "5000,frame,5,,,-60,9",
    "5000,frame,1,,,-200.5,9",
    "5000,frame,1,,,20.5,9",
    "5000,frame,1,,,-60,50.5",
    "5000,frame,1,,,-60,",
    "5000,frame,1,1.0,1.0,-60,9",
    "-1,frame,1,,,-60,9",
    "5e3,frame,1,,,-60,9",
    "86400001,frame,1,,,-60,9",
    "27001,frame,1,,,-60,9",  # later than the end
    "27001,undo,5,,,,",
    "27000,end,1,,,,",
    "5000,Frame,1,,,-60,9",
    "5000,frame,1,,,-60",
    "5000,frame,1,,,-60,95000,frame,1,,,-60,9",
    "",
    "\x00\x00\x00",
])
def test_a_faulty_row_is_left_out_alone(row, tmp_path):
    walk = read(tmp_path, [*ALL[:-1], row, END])
    named, others = lines_named(walk)
    assert named == ([23] if row else []) and others == [NOT_PRESSED]
    assert_same(walk, read(tmp_path, ALL))


def test_the_limits_of_every_column(tmp_path):
    walk = read(tmp_path, ["0,frame,4,,,-200,-50", "86399999,frame,1,,,20.0,50.0", "0,point,1,20.0,10.0,,",
                           "86400000,point,999,0,0,,", "86400000,live,0,20.0,10,,", "86400000,end,,,,,"])
    assert lines_named(walk)[0] == [] and len(walk.rssi) == 43200 and walk.rssi[-1, 0] == 20
    assert "checkpoints 2, 3" in walk.warnings[0] and "and 977 more" in walk.warnings[0]


def test_nothing_counts_below_the_end(tmp_path):
    walk = read(tmp_path, [*ALL, "5000,frame,1,,,-60,9", "", "26000,point,6,5.0,5.0,,", "30000,end,,,,,", "x"])
    assert lines_named(walk)[0] == [24, 26, 27, 28]
    assert_same(walk, read(tmp_path, ALL))


def test_a_walk_without_an_end(tmp_path):
    """It ends with the cycle of its last frame: the frame at 5.3 s is in the cycle from 5 to 6 s."""
    rows = ["0,point,1,0.0,0.0,,", "8000,point,2,16.0,0.0,,", *FRAMES[:6], "5300,frame,1,,,-60,9", *LIVE[:2],
            "6000,live,1,7.0,8.0,,", "8000,live,0,1.0,1.0,,"]
    walk = read(tmp_path, rows)
    assert walk.duration_s == 6.0 and len(walk.rssi) == 3
    assert_known(walk, {0: (2, 0), 1: (6, 0), 2: (10, 0)})  # the press after it counts
    assert walk.live.tolist() == [[1.5, 2.5], [3, 4], [7, 8]]
    assert lines_named(walk) == ([], [walk.warnings[0]]) and "walk.csv has no end" in walk.warnings[0]


@pytest.mark.parametrize("last", ["5300,frame,1,,,-60,9", END, "53"])
def test_a_last_line_without_a_line_end_is_left_out(last, tmp_path):
    """It may be cut inside a number and look right all the same."""
    rows = [*PRESSES[:2], *FRAMES[:6]]
    walk = read(tmp_path, [*rows, last], end="")
    assert walk.duration_s == 4.0  # the last whole row is at 3.999 s
    named, others = lines_named(walk)
    assert named == [15] and len(others) == 1 and "has no end" in others[0]
    assert_same(walk, read(tmp_path, rows))
    # Below the end it takes nothing away.
    assert_same(read(tmp_path, [*ALL, last], end=""), read(tmp_path, ALL))


def test_a_walk_without_a_map(tmp_path):
    header = [*HEADER[:2], "#map,none", *HEADER[3:]]
    walk = read(tmp_path, ALL, header=header)
    assert walk.map_id is None and np.isnan(walk.live).all()
    assert lines_named(walk)[0] == [20, 21, 22]  # there cannot be a live row


def test_refused_as_a_whole(tmp_path):
    def changed(old, new):
        assert old in HEADER
        return refusal(tmp_path, ALL, header=[new if row == old else row for row in HEADER])

    assert "says that it is a scan" in changed(HEADER[0], "#lorasim-scan,1")
    assert "format version 2" in changed(HEADER[0], "#lorasim-walk,2")
    assert "of another site" in changed(HEADER[1], "#site,01234567")
    assert "period" in changed("#period,1000", "#period,1001")
    assert "frames per update" in changed("#update,2", "#update,1")
    for row in HEADER[2:]:
        assert "incomplete header" in refusal(tmp_path, ALL, header=[other for other in HEADER if other != row])
        assert "incomplete header" in changed(row, row[:-1] + "?")
    for length in range(2, 6):
        assert "incomplete header" in refusal(tmp_path, [], header=HEADER[:length])
        assert "incomplete header" in refusal(tmp_path, [], header=HEADER[:length], end="")
    assert "no frame" in refusal(tmp_path, [])
    assert "no frame" in refusal(tmp_path, [*PRESSES, *LIVE, END])
    message = refusal(tmp_path, [*PRESSES, "100,frame,1,,,-300,9", END])
    assert "no frame" in message and "line 12: RSSI" in message
    assert "too short" in refusal(tmp_path, [*FRAMES[:3], "1999,end,,,,,"])
    assert "too short" in refusal(tmp_path, FRAMES[:1])
    assert "no frame in a whole update" in refusal(tmp_path, [*FRAMES[-1:], END])
    assert "cannot read the walk" in str(pytest.raises(ValueError, read_walk, tmp_path / "none.csv", SITE).value)


def test_the_frames_per_update(tmp_path):
    """The gap makes a cycle of 444.3 ms: 2 s / 0.4443 s = 4.501 is 5 frames. A receiver without a map knows only the
    rounded period, and 2000 / 445 = 4.494 is 4."""
    odd = site(69.859)
    assert odd.period_ms == 445

    def header(frames, period=445):
        return [HEADER[0], f"#site,{odd.id}", "#map,none", f"#period,{period}", f"#update,{frames}", COLUMNS]

    rows = [*FRAMES[:6], END]
    for frames in (4, 5):
        assert read_walk(write(tmp_path, rows, header=header(frames)), odd).interval_s == frames * 0.445
    for frames in (3, 6):
        assert "instead of 4 or 5" in refusal(tmp_path, rows, odd, header=header(frames))
    # With a map only its own timing is right, whatever the site says.
    device_map = SimpleNamespace(period_ms=500, frames=3)
    assert read_walk(write(tmp_path, rows, header=header(3, 500)), odd, device_map).interval_s == 1.5
    assert "than the map: 4 instead of 3" in refusal(tmp_path, rows, odd, device_map, header=header(4, 500))
    assert "than the map: 445 ms instead of 500 ms" in refusal(tmp_path, rows, odd, device_map, header=header(3))
