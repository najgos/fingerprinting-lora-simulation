"""Reading the recordings of a scan: fingerprints worked out by hand, and what is left out of damaged files."""
import re

import pytest

from lorasim.recordings import nodes_text, read_scan
from lorasim.simulation import Settings
from lorasim.sites import Site

SITE = Site("Test site", Settings(width_m=20.0, height_m=10.0, spacing_m=10.0), 2)  # 6 nodes
HEADER = ["#lorasim-scan,1", f"#site,{SITE.id}", "node,direction,station,seq,rssi_dbm,snr_db"]
GOOD = ["1,1,0,0,,", "1,1,1,1,-70,8.5", "1,1,0,2,,"]  # one frame of station 1


def write(path, lines, newline="\n", end="\n"):
    path.write_bytes((newline.join([*HEADER, *lines]) + end).encode("latin-1"))
    return path


def faults(scan):
    """The warnings about lines, without those about the whole scan."""
    return [w for w in scan.warnings if re.search(r"\bline \d", w)]


def read(tmp_path, lines, **form):
    return read_scan(SITE, [write(tmp_path / "scan.csv", lines, **form)])


@pytest.mark.parametrize("newline", ["\n", "\r\n"])
def test_directions_weigh_the_same_however_many_frames_came(newline, tmp_path):
    scan = read(tmp_path, [
        "2,1,0,0,,", "2,1,1,1,-60,8", "2,1,1,2,-62.5,-3.25", "2,1,2,2,-80,8", "2,1,0,2,,",
        "", "2,3,0,0,,", "2,3,1,3,-70,8", "2,3,0,3,,"], newline=newline)
    # Station 1: (-61.25 - 70) / 2; station 2 only in one direction; stations 3 and 4 never.
    assert scan.map_rssi.tolist() == [[-65.625, -80.0, -140.0, -140.0]]
    assert scan.map_frames.tolist() == [[3, 1, 0, 0]]
    assert (scan.map_nodes.tolist(), scan.map_x.tolist(), scan.map_y.tolist()) == ([2], [10.0], [0.0])
    assert scan.frames_expected == 5 and scan.frames_received == [3, 1, 0, 0]
    assert scan.frame_loss_percent == pytest.approx([40.0, 80.0, 100.0, 100.0])
    assert scan.nodes_planned == 6 and scan.nodes_missing == [1, 3, 4, 5, 6] and scan.nodes_partial == [2]
    assert scan.measurements[2, 1].frames[0] == {1: (-60.0, 8.0), 2: (-62.5, -3.25)}
    assert faults(scan) == []
    assert ["nodes 1, 3, 4, 5, 6" in scan.warnings[0], "node 2" in scan.warnings[1]] == [True, True]
    assert scan.warnings[2:] == ["station 3 was never received", "station 4 was never received"]


def test_the_later_measurement_counts_in_the_file_and_across_files(tmp_path):
    a = write(tmp_path / "a.csv", [*GOOD, "1,1,0,0,,", "1,1,2,1,-50,8", "1,1,0,1,,"])
    b = write(tmp_path / "b.csv", [*GOOD, "1,1,0,0,,", "1,1,2,1,-40,8"])  # the repeat is not finished
    assert read_scan(SITE, [a]).map_rssi.tolist() == [[-140, -50, -140, -140]]
    assert read_scan(SITE, [b, a]).map_rssi.tolist() == [[-140, -50, -140, -140]]
    assert read_scan(SITE, [a, b]).map_rssi.tolist() == [[-70, -140, -140, -140]]


# (the lines after the header, the numbers of the lines the warnings name); the header has lines 1 to 3. Every case
# also holds the measurement GOOD, which must survive.
@pytest.mark.parametrize(("lines", "named"), [
    # The limits of every column.
    (["6,4,0,0,,", "6,4,4,1000,-200,-50", "6,4,1,1,20.0,50.0", "6,4,0,1000,,", *GOOD], []),
    (["2,1,0,0,,", "2,1,0,1001,,", *GOOD], [5]),
    (["2,1,0,0,,", "2,1,1,0,-70,8", "2,1,0,2,,", *GOOD], [5]),
    (["2,1,0,0,,", "2,1,5,1,-70,8", "2,1,0,2,,", *GOOD], [5]),
    (["2,1,0,0,,", "2,1,1,1,-200.5,8", "2,1,0,2,,", *GOOD], [5]),
    (["2,1,0,0,,", "2,1,1,1,20.5,8", "2,1,0,2,,", *GOOD], [5]),
    (["2,1,0,0,,", "2,1,1,1,-70,-50.5", "2,1,0,2,,", *GOOD], [5]),
    # Fields that Python would read as numbers, but no receiver writes.
    (["2,1,0,0,,", "2,1,1,1,-7e1,8", "2,1,0,2,,", *GOOD], [5]),
    (["2,1,0,0,,", "2,1,1,1, -70,8", "2,1,0,2,,", *GOOD], [5]),
    (["2,1,0,0,,", "2,1,1,1_0,-70,8", "2,1,0,2,,", *GOOD], [5]),
    (["2,1,0,0,,", "2,1,1,\u00b2,-70,8", "2,1,0,2,,", *GOOD], [5]),
    (["2,1,0,0,,", "2,1,1,1,-70,", "2,1,0,2,,", *GOOD], [5]),
    (["2,1,0,0,,", "2,1,0,2,-70,8", *GOOD], [5]),
    (["2,1,0,0,,", "2,1,1," + "9" * 5000 + ",-70,8", "2,1,0,2,,", *GOOD], [5]),
    # An end that is glued to the next start, and a row without a start after an end.
    (["2,1,0,0,,", "2,1,0,2,,1,1,0,0,,", "2,1,0,2,,", *GOOD], [5]),
    ([*GOOD, "1,1,1,2,-60,8", "1,1,0,2,,"], [7]),
    # Several faults in one stretch give one warning; a blank line does not end the stretch.
    ([*GOOD, "x", "", "y", "1,1,1,1,-60,8"], [7]),
    # A faulty start ends the running measurement and always opens a stretch of its own.
    (["2,1,0,0,,", "7,1,0,0,,", "0,1,0,0,,", "2,1,0,2,,", *GOOD], [4, 5, 6]),
    (["2,5,0,0", "2,1,0,2,,", *GOOD], [4]),
    (["2,1,0,0,-70,8", "2,1,0,2,,", *GOOD], [4]),
    # A start cut before its seq cannot be told from any other line.
    (["2,1,0,0,,", "2,1,0", "2,1,0,2,,", *GOOD], [5]),
    # A second header.
    ([*GOOD, *HEADER], [7]),
    (["2,1,0,0,,", "2,1,0,0,,", *GOOD], [4, 5]),
    # A lone CR is no line end.
    (["2,1,0,0,,\r2,1,0,2,,", *GOOD], [4]),
])
def test_what_is_left_out(lines, named, tmp_path):
    scan = read(tmp_path, lines)
    found = [int(re.search(r"\bline (\d+)\b", w)[1]) for w in faults(scan)]
    assert found == named, scan.warnings
    assert all(w.startswith("scan.csv, line ") and w.isascii() and len(w) < 200 for w in faults(scan))
    assert scan.measurements[1, 1].frames == ({1: (-70.0, 8.5)}, {}, {}, {})
    assert set(scan.measurements) - {(6, 4)} == {(1, 1)}


def test_a_warning_names_the_node_of_the_start(tmp_path):
    scan = read(tmp_path, [*GOOD, "4,2,0,0,,", "5,2,1,1,-70,8", "3,1,0,0,,"])
    assert "node 4, direction 2 left out" in faults(scan)[0] and "node 3, direction 1" in faults(scan)[1]


@pytest.mark.parametrize("length", range(len("\n".join(["2,1,0,0,,", "2,1,1,1,-71,8.5", "2,1,0,2,,"])) + 1))
def test_a_power_cut_after_any_character_never_changes_a_value(length, tmp_path):
    """The receiver goes on as the format demands: a line end, then the interrupted measurement from its start."""
    whole = ["2,1,0,0,,", "2,1,1,1,-71,8.5", "2,1,0,2,,"]
    cut = "\n".join(whole)[:length]
    scan = read(tmp_path, [*GOOD, cut, *whole])
    assert set(scan.measurements) == {(1, 1), (2, 1)}
    assert scan.measurements[2, 1].frames[0] == {1: (-71.0, 8.5)} and scan.measurements[2, 1].sent == 2
    assert len(faults(scan)) == (0 if cut in ("", "\n".join(whole)) else 1)


def test_an_end_without_a_line_end_and_a_missing_column_line(tmp_path):
    assert read(tmp_path, GOOD, end="").warnings[0].startswith("not measured: nodes 2, 3, 4, 5, 6")
    path = tmp_path / "no_columns.csv"
    path.write_text("\n".join(HEADER[:2] + GOOD), encoding="ascii")
    assert faults(read_scan(SITE, [path])) == []


def test_two_files_of_one_name_are_told_apart(tmp_path):
    paths = []
    for folder in ("first", "second"):
        (tmp_path / folder).mkdir()
        paths.append(write(tmp_path / folder / "scan.csv", [*GOOD, "x"]))
    assert [("first" in w, "second" in w) for w in faults(read_scan(SITE, paths))] == [(True, False), (False, True)]


@pytest.mark.parametrize(("content", "message"), [
    (b"", "is empty"),
    (b"\n\r\n", "is empty"),
    (b"\x89PNG\r\n\x1a\n" + bytes(range(256)), "is not a scan: its first line is not"),
    (b"#lorasim-scan\n", "is not a scan: its first line is not"),
    (b"#lorasim-plan,1\n#site,00000000\n", "is not a scan: its first line says that it is a plan"),
    (b"#lorasim-scan,2\n", "has format version 2; this program reads version 1"),
    (b"#lorasim-scan,1\n", "does not say which site"),
    (b"#lorasim-scan,1\n#site,1234\n", "does not say which site"),
    (b"#lorasim-scan,1\n#site,00000000\n", "is of another site: its site id is 00000000"),
    ("\n".join([*HEADER, "1,1,0,0,,"]).encode("ascii"), "no complete measurement in .*problem: bad.csv, line 4"),
    ("\n".join(HEADER).encode("ascii"), "no complete measurement in"),
], ids=["empty", "blank", "picture", "no version", "plan", "version 2", "no site", "broken site", "other site",
        "unfinished", "nothing measured"])
def test_refused_files_are_named_with_the_reason(content, message, tmp_path):
    bad = tmp_path / "bad.csv"
    bad.write_bytes(content)
    with pytest.raises(ValueError, match=message) as refusal:
        read_scan(SITE, [bad])
    assert "bad.csv" in str(refusal.value)
    if "no complete" not in message:  # beside a good file such a one only adds nothing
        with pytest.raises(ValueError, match=message):
            read_scan(SITE, [write(tmp_path / "good.csv", GOOD), bad])


def test_a_missing_file_and_a_folder(tmp_path):
    for path in (tmp_path / "none.csv", tmp_path):
        with pytest.raises(ValueError, match="cannot read the scan") as refusal:
            read_scan(SITE, [path])
        assert path.name in str(refusal.value)


def test_long_lists_of_nodes_are_cut():
    assert nodes_text([2]) == "node 2"
    assert nodes_text(list(range(1, 21))).endswith(", 19, 20")
    assert nodes_text(list(range(1, 28))).endswith(", 19, 20 and 7 more")
