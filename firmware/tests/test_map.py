"""The map and the routes: read as the desktop program writes them, and refused with the reasons of
docs/device-files.md."""
import re
import struct
import zlib

import pytest
from test_plan import PLAN

from lorasim.device_map import make_device_map
from lorasim.recordings import read_scan
from lorasim.routes import make_route, save_route
from lorasim.simulation import Settings
from lorasim.sites import Site
from lorasim.virtual_receiver import save_scan, simulate_scan

NOT_A_MAP = "this is not a map"
NEWER = "the map has a newer format, the firmware is too old for it"
CUT = "the map is damaged: it was cut or is too long"
DAMAGED = "the map is damaged"
NUMBERS = "the map holds numbers that are not allowed"
OTHER_SITE = "the map is of another site"
TOO_LARGE = "the map is too large for this receiver"
RADIO = "the map has impossible radio settings"

# Offset, type and value of every number of the header, from the table of the document.
HEADER = {
    "magic": (0, "4s", b"LMAP"), "version": (4, "H", 1), "header": (6, "H", 128), "size": (8, "I", None),
    "site": (12, "I", 0x32A93BA7), "width": (16, "f", 20.0), "height": (20, "f", 10.0), "x1": (24, "f", 0.0),
    "y1": (28, "f", 0.0), "x2": (32, "f", 20.0), "y2": (36, "f", 0.0), "x3": (40, "f", 0.0), "y3": (44, "f", 10.0),
    "x4": (48, "f", 20.0), "y4": (52, "f", 10.0), "nx": (56, "H", 100), "ny": (58, "H", 50), "usable": (60, "B", 11),
    "flags": (61, "B", 0), "particles": (62, "H", 2000), "frequency": (64, "I", 868_100_000),
    "bandwidth": (68, "I", 125_000), "sf": (72, "B", 7), "payload": (73, "B", 10), "frames": (74, "H", 3),
    "period": (76, "I", 4122), "correlation": (80, "f", 20.0), "noise": (84, "f", 6.0), "offset": (88, "f", -2.0),
    "offset_sd": (92, "f", 5.0), "body1": (96, "f", 0.0), "body2": (100, "f", 15.0), "leg": (104, "f", 7.5)}


def with_checksum(body):
    return body + struct.pack("<I", zlib.crc32(body))


def map_file(grids=None, **changes):
    numbers = {name: value for name, (_, _, value) in HEADER.items()} | changes
    if grids is None:
        grids = 16 * numbers["nx"] * numbers["ny"]
    if numbers["size"] is None:
        numbers["size"] = 132 + grids
    head = bytearray(128)
    for name, (offset, kind, _) in HEADER.items():
        struct.pack_into("<" + kind, head, offset, numbers[name])
    return with_checksum(bytes(head) + (bytes(range(256)) * (grids // 256 + 1))[:grids])


def shown(host, content, *options):
    """The lines of the map, or the reason why it is refused."""
    host.ok("put", "map.bin", data=content)
    r = host.run("map", "map.bin", *map(str, options))
    text = r.stdout.decode()
    if r.returncode == 0:
        return text.splitlines()
    assert r.returncode == 1
    return re.fullmatch("error: (.+)\n", text)[1]


@pytest.fixture
def maps(host):
    host.ok("format", str(1 << 20))
    host.ok("put", "plan.csv", data=PLAN)
    host.ok("put", "other.csv", data=PLAN.replace(b"32a93ba7", b"32a93ba8"))
    return host


# --- map.bin ---------------------------------------------------------------------------------------------------------

def test_a_map(maps):
    content = map_file()
    lines = ["site 32a93ba7", f"map {zlib.crc32(content[:-4]):08x}", "cells 100 50", "particles 2000", "frames 3",
             "period 4122", "radio 868100000 7 125000 10", "refreshed no", "usable 1 2 4"]
    assert shown(maps, content) == shown(maps, content, "--plan", "plan.csv") == lines
    # the document says which bits and bytes to ignore
    content = map_file(usable=0xF4, flags=0xFF)
    content = with_checksum(content[:108] + b"\xff" * 20 + content[128:-4])
    assert shown(maps, content)[2:] == [*lines[2:7], "refreshed yes", "usable 3"]
    assert maps.refused("map", "none.bin") == "error: there is no file none.bin\n"


def test_the_map_of_the_program(maps, tmp_path):
    site = Site("example", Settings(width_m=20.0, height_m=10.0, spacing_m=10.0), 2)
    save_scan(site, simulate_scan(site, site.settings), tmp_path / "scan.csv")
    content = make_device_map(site, read_scan(site, [tmp_path / "scan.csv"]))
    lines = shown(maps, content, "--plan", "plan.csv")
    assert (len(content) - 132) / 16 == int(lines[2].split()[1]) * int(lines[2].split()[2])
    assert lines == ["site 32a93ba7", f"map {content[-4:][::-1].hex()}", lines[2], "particles 2000", "frames 1",
                     "period 4122", "radio 868100000 7 125000 10", "refreshed no", "usable 1 2 3 4"]


@pytest.mark.parametrize("changes", [
    {"nx": 100, "ny": 100, "particles": 10_000}, {"nx": 50, "ny": 50, "particles": 100}, {"nx": 2, "ny": 5000},
    {"nx": 1250, "ny": 2}, {"usable": 0x01}, {"frames": 65535}, {"period": 2 ** 32 - 1},
    # four frames take 164.864 ms, see AN1200.13; with SF 12, 125 kHz and 255 bytes 4 x 9019.392 ms
    {"frames": 1, "period": 165}, {"sf": 12, "payload": 255, "period": 36_078}, {"sf": 12, "bandwidth": 500_000},
    {"frequency": 863_000_000}, {"frequency": 870_000_000, "bandwidth": 250_000},
    {"offset_sd": 0.0, "body1": 0.0, "body2": 0.0}, {"x1": -1e30, "offset": 1e30, "noise": 1e-40}])
def test_the_ends_of_what_is_allowed(maps, changes):
    assert isinstance(shown(maps, map_file(**changes)), list)


@pytest.mark.parametrize("changes", [
    {"header": 127}, {"header": 0}, {"nx": 1, "ny": 2500}, {"nx": 2500, "ny": 1}, {"nx": 0}, {"nx": 49, "ny": 51},
    {"nx": 73, "ny": 137}, {"nx": 65535, "ny": 65535, "grids": 16 * 5000}, {"nx": 101, "grids": 16 * 5000},
    {"grids": 0}, {"grids": 16 * 5000 + 1}, {"usable": 0}, {"usable": 0xF0}, {"particles": 99}, {"particles": 10_001},
    {"frames": 0}, {"period": 0},
    *({name: 0.0} for name in ("width", "height", "correlation", "noise", "leg")),
    *({name: -1e-3} for name in ("width", "height", "correlation", "noise", "leg", "offset_sd", "body1", "body2")),
    *({name: float(value)} for name, (_, kind, _) in HEADER.items() if kind == "f" for value in ("nan", "inf", "-inf")),
], ids=str)
def test_numbers_that_are_not_allowed(maps, changes):
    assert shown(maps, map_file(**changes), "--plan", "other.csv") == NUMBERS


def test_the_first_check_that_fails_gives_the_reason(maps):
    good = map_file()
    for content, reason in (
            (b"", NOT_A_MAP), (b"LMA", NOT_A_MAP), (PLAN, NOT_A_MAP), (map_file(magic=b"lmap", version=2), NOT_A_MAP),
            (b"LMAP", CUT), (b"LMAP\2", CUT), (b"LMAP\1\0", CUT), (b"LMAP\2\0", NEWER), (b"LMAP\0\0", NEWER),
            (map_file(version=2, size=7), NEWER), (map_file(version=257)[:-9], NEWER),
            (good[:131], CUT), (good[:-1], CUT), (good + b"\0", CUT), (good + good, CUT), (good[:-4], CUT),
            (map_file(size=131), CUT), (map_file(size=0), CUT), (map_file(size=2 ** 32 - 1, usable=0), CUT),
            (map_file(size=len(good) - 1), CUT), (map_file(size=len(good) + 1), CUT),
            (map_file(usable=0)[:-4] + b"\0\0\0\0", DAMAGED)):
        assert shown(maps, content, "--plan", "other.csv", "--memory", 0) == reason, (content[:20], len(content))
    assert shown(maps, good, "--plan", "other.csv", "--memory", 0) == OTHER_SITE
    assert shown(maps, good, "--memory", 0) == TOO_LARGE


@pytest.mark.parametrize("changes", [
    {"sf": 6}, {"sf": 13}, {"sf": 0}, {"bandwidth": 0}, {"bandwidth": 62_500}, {"bandwidth": 124_999},
    {"bandwidth": 375_000}, {"frequency": 862_999_999}, {"frequency": 870_000_001}, {"payload": 9}, {"period": 164},
    {"sf": 12, "payload": 255, "period": 36_077}], ids=str)
def test_impossible_radio_settings(maps, changes):
    assert shown(maps, map_file(**changes), "--plan", "plan.csv") == RADIO
    assert shown(maps, map_file(**changes), "--plan", "other.csv") == OTHER_SITE
    assert shown(maps, map_file(**changes), "--memory", 0) == TOO_LARGE


def test_a_map_changed_anywhere_is_damaged(maps):
    good = map_file()
    places = [*range(12, 128), *range(128, len(good), 3001), *range(len(good) - 5, len(good))]
    for at in places:
        assert shown(maps, good[:at] + bytes([good[at] ^ 0x40]) + good[at + 1:]) == DAMAGED, at


@pytest.mark.parametrize("changes, needed", [
    ({}, 212_000), ({"nx": 100, "ny": 100, "particles": 10_000}, 820_000),  # both from the document
    ({"nx": 50, "ny": 50, "particles": 101}, 46_666)])
def test_the_memory(maps, changes, needed):
    content = map_file(**changes)
    assert isinstance(shown(maps, content, "--memory", needed), list)
    for less in (needed - 1, len(content) - 132, len(content) - 133, 1):
        assert shown(maps, content, "--memory", less) == TOO_LARGE


# --- route.csv -------------------------------------------------------------------------------------------------------

ROUTE = b"#lorasim-route,1\n#site,32a93ba7\npoint,x_m,y_m\n1,0.0,0.0\n2,20.0,0.0\n3,20.0,10.0\n"  # of the document
CUT_ROUTE = "the route is cut off, copy it again"


def route(host, content, site="32a93ba7"):
    """The lines of the route, or the reason why it is refused."""
    host.ok("put", "route.csv", data=content)
    r = host.run("route", "route.csv", "--site", site)
    text = r.stdout.decode()
    if r.returncode == 0:
        return text.splitlines()
    assert r.returncode == 1
    return re.fullmatch("error: (.+)\n", text)[1]


def test_the_route_of_the_document(host):
    assert route(host, ROUTE) == ["points 3", "point 1 0.0 0.0", "point 2 20.0 0.0", "point 3 20.0 10.0"]
    # exactly as they stand there, for the rows of a walk
    assert route(host, ROUTE.replace(b"20.0,0.0", b"20,0.000"))[2] == "point 2 20 0.000"
    assert route(host, ROUTE, "32a93ba8") == "the route is of another site"


def test_the_longest_route_of_the_program(host, tmp_path):
    site = Site("large", Settings(width_m=1234.567, height_m=987.654, spacing_m=100.0))
    points = [(i * 1.234, i % 7 * 100.001) for i in range(999)]
    save_route(site, make_route(site, points), tmp_path / "route.csv")
    content = (tmp_path / "route.csv").read_bytes()
    rows = content.decode().splitlines()[3:]
    assert len(rows) == 999
    assert route(host, content, site.id) == ["points 999", *("point " + row.replace(",", " ") for row in rows)]
    assert route(host, content + b"1000,5.0,5.0\n", site.id) == "the route has more than 999 checkpoints"


def test_a_cut_route(host):
    """Cut anywhere but behind a checkpoint: that only their number shows."""
    ends = [len(b"".join(ROUTE.splitlines(keepends=True)[:n])) for n in (5, 6)]
    for size in range(len(ROUTE)):
        assert isinstance(route(host, ROUTE[:size]), list) == (size in ends), size
    for size in (0, 47, 57, len(ROUTE) - 1):  # nothing, no checkpoint, one, no line end
        assert route(host, ROUTE[:size]) == CUT_ROUTE


@pytest.mark.parametrize("number, line, reason", [
    (1, "#lorasim-route,2", "this is no route"), (1, "#lorasim-plan,1", "this is no route"),
    (1, "#lorasim-route,1 ", "this is no route"), (1, None, "this is no route"),
    (1, "\ufeff#lorasim-route,1", "an editor has changed the route"),
    (1, "#lorasim-route,1\r", "an editor has changed the route"),
    *((n, line, f"line {n} of the route is wrong") for n, line in (
        (2, None), (2, "#site,32A93BA7"), (2, "#site,32a93ba"), (3, None), (3, "node,x_m,y_m"), (4, None), (5, None),
        (4, "0,0.0,0.0"), (5, "1,20.0,0.0"), (5, "3,20.0,0.0"), (5, ""), (5, "2,20.0"), (5, "2,20.0,0.0,"),
        (5, "2,20.0,0.0\r"), (5, "2,,0.0"), (5, "2,x,0.0"), (5, "2,nan,0.0"), (5, "2,2e1,0.0"), (5, "2, 20.0,0.0"),
        (5, "2,20.0001,0.0"), (5, "+2,20.0,0.0")))])
def test_wrong_routes(host, number, line, reason):
    lines = ROUTE.splitlines(keepends=True)
    lines[number - 1:number] = [] if line is None else [line.encode() + b"\n"]
    assert route(host, b"".join(lines)).startswith(reason)
