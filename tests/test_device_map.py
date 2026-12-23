"""The map file of the receiver: its bytes against the description of the format, its noise and its weights worked out
by hand, and what it says about doubtful data."""
import math
import struct
import zlib

import numpy as np
import pytest

from lorasim.device_map import (
    _noise,
    _raster,
    _weights,
    make_device_map,
    map_warnings,
    parse_device_map,
    read_device_map,
)
from lorasim.recordings import read_scan
from lorasim.simulation import Settings, preset_settings
from lorasim.sites import Site
from lorasim.virtual_receiver import save_scan, simulate_scan


def small(**settings):
    return Site("Test site", Settings(**{"width_m": 20.0, "height_m": 10.0, "spacing_m": 10.0, **settings}), 2)


def scan_of(tmp_path, site, world, keep=lambda node, direction, station: True):
    """A scan of the virtual receiver without the rows that ``keep`` refuses."""
    rows = [row for row in simulate_scan(site, world) if keep(*(int(v) for v in row.split(",")[:3]))]
    save_scan(site, rows, tmp_path / "scan.csv")
    return read_scan(site, [tmp_path / "scan.csv"])


def signed(raw):
    return raw[:-4] + struct.pack("<I", zlib.crc32(raw[:-4]))


def changed(raw, offset, form, *values):
    """The map with other values at ``offset`` and a right checksum."""
    new = struct.pack(form, *values)
    return signed(raw[:offset] + new + raw[offset + len(new):])


def test_every_byte_of_the_header(tmp_path):
    site = small(stations=((0, 0), (20, 0.5), (0, 10), (19, 10)))
    raw = make_device_map(site, scan_of(tmp_path, site, Settings()))
    assert raw[:4] == b"LMAP" and struct.unpack_from("<HHI", raw, 4) == (1, 128, len(raw))
    assert struct.unpack_from("<I", raw, 12)[0] == int(site.id, 16)
    assert struct.unpack_from("<10f", raw, 16) == (20, 10, 0, 0, 20, 0.5, 0, 10, 19, 10)
    nx, ny = struct.unpack_from("<HH", raw, 56)
    assert 2500 <= nx * ny <= 5000 and nx / ny == pytest.approx(2, rel=0.03) and len(raw) == 128 + 16 * nx * ny + 4
    assert struct.unpack_from("<BBH", raw, 60) == (0b1111, 0, 2000)
    # 41.216 ms on the air at 1 % duty cycle: a frame every 4121.6 ms, rounded up, and one frame in an update.
    assert struct.unpack_from("<IIBBHI", raw, 64) == (868_100_000, 125_000, 7, 10, 1, 4122)
    # Offset 0 +- 5 dB, body loss 0 to 15 dB, a leg of half the mean side at 1 m/s.
    assert struct.unpack_from("<5f", raw, 88) == (0, 5, 0, 15, 7.5)
    assert raw[108:128] == bytes(20) and struct.unpack_from("<I", raw, len(raw) - 4)[0] == zlib.crc32(raw[:-4])
    # Row by row from y = 0: the strongest cell of every station is the one it stands at.
    rssi = np.frombuffer(raw, "<i2", 4 * nx * ny, 128).reshape(4, ny, nx) / 100
    assert [divmod(int(grid.argmax()), nx) for grid in rssi][0::2] == [(0, 0), (ny - 1, 0)]
    assert [divmod(int(grid.argmax()), nx)[0] for grid in rssi][1::2] == [pytest.approx(ny / 20, abs=2), ny - 1]
    assert make_device_map(site, read_scan(site, [tmp_path / "scan.csv"])) == raw
    # The same scan with a corrected station: the same site, another map.
    corrected = small(stations=((0, 0), (20, 0), (0, 10), (19, 10)))
    again = parse_device_map(make_device_map(corrected, read_scan(corrected, [tmp_path / "scan.csv"])))
    assert again.site_id == site.id and again.id != parse_device_map(raw).id


def test_the_reader_gives_back_what_the_file_says(tmp_path):
    site = small(sub_band="869.4-869.65")
    raw = make_device_map(site, scan_of(tmp_path, site, Settings(), lambda n, d, s: s != 2))
    path = tmp_path / "map.bin"
    path.write_bytes(raw)
    m = read_device_map(path, site)
    assert m.id == f"{zlib.crc32(raw[:-4]):08x}" and m.site_id == site.id and m.size == len(raw)
    assert (m.width_m, m.height_m, m.particles, m.sf, m.payload_bytes, m.bandwidth_hz) == (20, 10, 2000, 7, 10, 125_000)
    # The 10 % sub-band: 412.16 ms between two frames; five of them make an update of about 2 s.
    assert (m.period_ms, m.frames, m.frequency_hz) == (413, 5, 869_525_000)
    assert m.stations.tolist() == [[0, 0], [20, 0], [0, 10], [20, 10]] and m.body_loss_db == (0, 15)
    assert (m.offset_db, m.offset_sd_db, m.leg_s, m.refreshed) == (0, 5, 7.5, False)
    assert m.usable.tolist() == [True, False, True, True] and raw[60] == 0b1101
    assert not m.rssi[1].any() and not m.variance[1].any() and m.variance[0].min() > 0
    n = 4 * m.rssi[0].size
    assert np.rint(100 * m.rssi).astype("<i2").tobytes() == raw[128:128 + 2 * n]
    assert np.rint(100 * m.variance).astype("<u2").tobytes() == raw[128 + 2 * n:-4]


def test_maps_that_are_refused(tmp_path):
    site = small()
    raw = make_device_map(site, scan_of(tmp_path, site, Settings()))
    path = tmp_path / "bad.bin"
    cases = [(b"", "is not a map"), (b"\x89PNG\r\n", "is not a map"), (raw[:5], "is damaged"),
             (raw[:131], "is damaged"),
             (raw[:-1], "is damaged: it has"), (raw + b"\0", "is damaged: it has"),
             (raw[:300] + bytes([raw[300] ^ 1]) + raw[301:], "is damaged: its checksum"),
             (changed(raw, 4, "<H", 2), "has format version 2; this program reads version 1"),
             (changed(raw, 12, "<I", 5), "is of another site: its site id is 00000005"),
             (changed(raw, 6, "<H", 130), "not allowed"), (changed(raw, 56, "<H", 1), "not allowed"),
             (changed(raw, 62, "<H", 0), "not allowed"), (changed(raw, 74, "<H", 0), "not allowed"),
             (changed(raw, 76, "<I", 0), "not allowed"), (changed(raw, 80, "<f", 0), "not allowed"),
             (changed(raw, 84, "<f", math.nan), "not allowed"), (changed(raw, 24, "<f", math.inf), "not allowed"),
             (changed(raw, 92, "<f", -1), "not allowed"),
             # No usable station; the bits 4 to 7 say nothing about one.
             (changed(raw, 60, "<B", 0), "not allowed"), (changed(raw, 60, "<B", 0b11110000), "not allowed")]
    for content, message in cases:
        path.write_bytes(content)
        with pytest.raises(ValueError, match=message) as refusal:
            read_device_map(path, site)
        assert "bad.bin" in str(refusal.value)
    with pytest.raises(ValueError, match="cannot read the map .*none.bin"):
        read_device_map(tmp_path / "none.bin", site)
    # Other numbers in a file with a right checksum are followed.
    assert parse_device_map(changed(raw, 84, "<f", 900.0)).noise_db2 == 900
    # So are maps with unknown bits, which are ignored.
    assert parse_device_map(changed(raw, 60, "<B", 0b10100100)).usable.tolist() == [False, False, True, False]


def test_noise_worked_out_by_hand():
    nan = np.nan
    # Station 1 lies in direction 1: the body gives +5, 0, -5, 0 dB, and +1, -1 dB in the directions 2 and 4 is left.
    # The slope is (5 + 5) / 2 = 5, the rest 1 + 1 with 3 degrees of freedom minus 1 for the slope: 1 dB2. The frames of
    # a direction lie 2 dB above and below their mean: 4 dB2 more.
    mean = np.array([[[-45, -60], [-49, -60], [-55, -60], [-51, nan]]], dtype=float)
    cosine = np.array([[[1, 0], [0, 1], [-1, 0], [0, -1]]], dtype=float)
    scatter = np.where(np.isfinite(mean), 4.0, nan)
    assert _noise(mean, scatter, cosine) == pytest.approx((5, 1, 5))
    # Station 2 was not heard in every direction, so it did not count; with nothing else there is no estimate.
    assert _noise(mean[:, :, 1:], scatter[:, :, 1:], cosine[:, :, 1:]) == (0, 1, None)
    # A station at the node itself has no direction: 3 degrees of freedom for (9 + 1 + 1 + 9) / 3.
    at_node = np.array([[[-47], [-51], [-49], [-53]]], dtype=float)
    assert _noise(at_node, np.zeros((1, 4, 1)), np.zeros((1, 4, 1))) == pytest.approx((0, 20 / 3, 20 / 3))


def test_weights_worked_out_by_hand():
    nan = np.nan
    east = np.array([1.0, 0.0, -1.0, 0.0])
    heard = np.array([[-50, -50, -50, -50], [-50, nan, nan, nan], [-50, nan, -50, nan], [nan, -50, nan, nan]])
    cosine = np.broadcast_to(east[:, None], (4, 4, 1))
    # Rest variance 1, slope 5: one direction towards the station has 1 + 5 squared, two opposite ones 1/2, one across
    # the way to it 1.
    assert _weights(heard[:, :, None], cosine, 5.0, 1.0).ravel() == pytest.approx([4, 1 / 26, 2, 1])


def test_the_raster_of_every_shape_has_enough_cells():
    assert _raster(100.0, 100.0) == (70, 70)
    for ratio in np.geomspace(1e-5, 1e5, 2001):
        nx, ny = _raster(100.0 * ratio, 100.0)
        assert 2500 <= nx * ny <= 5000 and min(nx, ny) >= 2, ratio


def test_doubtful_nodes_make_the_map_uncertain_there(tmp_path):
    world = preset_settings("realistic")
    site = Site("Test site", Settings(width_m=60.0, height_m=60.0, spacing_m=10.0), 3)
    row = [i for i, (_, y) in enumerate(site.nodes, start=1) if y == 30]

    def beside(keep):
        """The mean variance near the line y = 30, and the map."""
        m = parse_device_map(make_device_map(site, scan_of(tmp_path, site, world, keep)))
        y = np.linspace(0, 60, m.rssi.shape[1])
        return m.variance[:, np.abs(y - 30) <= 2].mean() / m.variance[:, np.abs(y - 10) <= 2].mean(), m

    whole, _ = beside(lambda n, d, s: True)
    partial, _ = beside(lambda n, d, s: n not in row or d == 1)
    missing, _ = beside(lambda n, d, s: n not in row)
    silent, m = beside(lambda n, d, s: n not in row or s == 0)
    assert whole < 1.05 and whole + 0.05 < partial < missing
    # A node where nothing was heard says nothing, neither -140 dBm nor anything else.
    assert silent == pytest.approx(missing) and m.rssi.min() > -100


def test_the_noise_follows_the_scatter_of_the_frames(tmp_path):
    """The frames 3 dB up and down in turn: the means stay, and one frame scatters by 9 dB2 more."""
    site = small(spacing_m=5.0)
    scan_of(tmp_path, site, preset_settings("free-space"))
    text = (tmp_path / "scan.csv").read_text(encoding="ascii")
    rows = [row.split(",") for row in text.splitlines()[3:]]
    for row in rows:
        if row[2] != "0":
            row[4] = str(float(row[4]) + (3 if row[3] == "1" else -3))
    save_scan(site, [",".join(row) for row in rows], tmp_path / "loud.csv")
    quiet, loud = (parse_device_map(make_device_map(site, read_scan(site, [tmp_path / name])))
                   for name in ("scan.csv", "loud.csv"))
    assert quiet.noise_db2 == 1 and loud.noise_db2 == pytest.approx(9, abs=0.5)  # 1 dB2 is the least a map gives
    assert np.array_equal(loud.rssi, quiet.rssi)


def test_a_few_nodes_cannot_show_how_much_the_terrain_varies(tmp_path):
    """In free space the RSSI follows the distance exactly, so the scan itself shows no terrain at all."""
    site = small(spacing_m=5.0)  # 15 nodes, 5 m apart

    def made(heard):
        scan = scan_of(tmp_path, site, preset_settings("free-space"), lambda n, d, s: s != 2 or n in heard)
        return parse_device_map(make_device_map(site, scan)), map_warnings(scan)

    sure, warnings = made(range(1, 11))
    assert warnings == [] and sure.variance.max() < 0.2
    assumed, warnings = made(range(1, 10))
    assert warnings == ["only 9 nodes heard station 2: the uncertainty is assumed"]
    # 16 dB2 for station 2 instead of nearly 0, so 4 on average over the stations; a quarter of it, 1 dB2, is added
    # everywhere for later changes. Station 2 has most of its 16 dB2 far from its nodes, the others keep theirs.
    others = assumed.variance[[0, 2, 3]]
    assert others.min() == pytest.approx(1, abs=0.1) and others.max() < 1.25
    assert 8 < assumed.variance[1].max() <= 17.05 and np.array_equal(assumed.rssi, made(range(1, 10))[0].rssi)
    single, warnings = made([4])
    assert warnings == ["only 1 node heard station 2: the uncertainty is assumed"]
    assert single.variance[1].max() == pytest.approx(17, abs=1)


def test_a_scan_that_gives_no_map(tmp_path):
    site = small()
    with pytest.raises(ValueError, match="no station was heard"):
        make_device_map(site, scan_of(tmp_path, site, Settings(), lambda n, d, s: s == 0))
    far = (1e60, 0), (20, 0), (0, 10), (20, 10)
    for settings, words in (({"gap_ms": 2e9}, "period"), ({"stations": far}, "station position")):
        site = small(**settings)
        with pytest.raises(ValueError, match=words):
            make_device_map(site, scan_of(tmp_path, site, Settings()))
