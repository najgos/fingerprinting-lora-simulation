"""Makes the flashes as the present version leaves them, for test_old_data.py:

    PYTHONPATH=. .venv/bin/python firmware/tests/make_old_data.py stage-N

Run it once at the end of a stage. A set that has been made is never made again or changed: it stands for the flash of
the user, which later versions must still open. There are two: old-data/stage-N of the receiver, and
old-data/stage-N-station of a station (from stage 4 on). Each is a new folder with two files:

flash.bin.xz   the whole partition `files`, compressed
expected.txt   `partition files SIZE`: the partition of partitions.csv and its bytes; then `SIZE SHA256 NAME` for every
               file. They come from what was written here, not from reading the flash. A name that starts with a dot
               is internal and not shown: `.new` is what a power cut left over, `.skipped-SITE` the marks of a site

Stage 4: the whole devices, with their radio chip, display, buttons and battery. The receiver was used for a day. The
orchard (plan.csv, with the short period of the other band) has a finished scan with one direction skipped, a map made
from it, the same map corrected by a refresh walk and in use as map.bin, and four walks; the scan of the meadow, with
other radio settings, was switched off in a measurement. The last copy was cut off by the battery. The station went
from the meadow to the orchard: new files took the place of the old ones, over the USB disk and the serial port, while
it was sending. What happened, and what the files have to say, stands in `fill_receiver` and `fill_station`. The signals
of the orchard are those of the virtual receiver of the desktop program, those of the meadow are made up here.
"""
import argparse
import hashlib
import lzma
import pathlib
import sys
import tempfile

from build_host import build
from conftest import TESTS, Host, partition, putting, request
from test_receiver import S, tap
from test_transmitter import content, place, sent, when

from lorasim.device_map import make_device_map, refresh_walk
from lorasim.recordings import SCAN_HEADER, read_scan
from lorasim.routes import make_lines, make_route, save_route
from lorasim.simulation import REALISTIC_EFFECTS, Settings
from lorasim.sites import Site, save_plan
from lorasim.virtual_receiver import simulate_scan, simulate_walk
from lorasim.walk_recordings import WALK_HEADER, read_walk

ORCHARD = Site("orchard", Settings(width_m=30.0, height_m=20.0, spacing_m=10.0, sub_band="869.4-869.65", sf=8,
                                   bw_khz=250, payload_bytes=12), 5)
MEADOW = Site("meadow", Settings(width_m=20.0, height_m=10.0, spacing_m=10.0), 3)
WORLD = Settings(**REALISTIC_EFFECTS)  # of the virtual receiver
ROUND = make_route(ORCHARD, [(0, 0), (30, 0), (30, 20), (0, 20), (0, 5)])
LINES = make_lines(ORCHARD, 5)
OPENING = S       # when the first button is pressed after the power-up
START = 4 * S     # when cycle 0 of the stations begins

# Buttons. In a list `down` goes to the next line, and a menu is opened with `down` too.
SKIP_DIRECTION, SKIP_NODE = "down middle", "down down middle"
REPEAT = "down down down middle"  # shows the measurement completed last
FINISH_SCAN, FINISH_WHOLE_SCAN = "down down down down middle down", "down down middle down"
WALK_BUTTONS = {"next": "middle", "same": "up", "skip": "down middle", "undo": "down down middle",
                "finish": "down down middle down"}  # with one line above it
LATE_MS = 300  # so much later than the virtual person the one with the buttons presses


def text(lines):
    return "".join(line + "\n" for line in lines).encode()


def at(site, cycle, part=0.5):
    """A moment within a cycle of the stations."""
    return START + int((cycle + part) * site.period_ms * 1000)


def frame(site, cycle, station, levels):
    """What is heard of a station. The bytes behind the content of a frame are 0."""
    frame_bytes = content(cycle, station, site.id).ljust(2 * site.settings.payload_bytes, "0")
    return place(cycle, station, site.period_ms * 1000, START), " ".join(map(str, ("frame", frame_bytes, *levels)))


def play(host, device, events, *options, code=0):
    """Plays the whole device from the power-up on."""
    log = host.flash.with_suffix(".log")
    return host.play(device, *options, "--chips", log, events=[(0, "battery 3700"), *events], code=code)


def by_the_program(folder):
    """{name: content} of the plans and routes that the desktop program writes for the receiver."""
    save_plan(ORCHARD, folder / "plan.csv")
    save_plan(MEADOW, folder / "plan łąki.csv")
    save_route(ORCHARD, ROUND, folder / "trasa wokół sadu.csv")
    save_route(ORCHARD, LINES, folder / "refresh.csv")
    return {path.name: path.read_bytes() for path in folder.iterdir()}


def make_map(folder, scan, refresh=None):
    """The map that the desktop program makes of these recordings of the orchard."""
    path = folder / "recording.csv"
    path.write_bytes(scan)
    scan = read_scan(ORCHARD, [path])
    if refresh is None:
        return make_device_map(ORCHARD, scan)
    path.write_bytes(refresh)
    return make_device_map(ORCHARD, scan, refresh_walk(scan, read_walk(path, ORCHARD)))


def raw(rssi, snr):
    """The numbers of the chip for the levels in a row."""
    numbers = -2 * float(rssi), 4 * float(snr)
    assert all(number.is_integer() for number in numbers)
    return tuple(map(int, numbers))


def made_up(number, station):
    """RssiPkt and SnrPkt of a frame; None when it is lost."""
    if (3 * number + 5 * station) % 17 == 0:
        return None
    return 90 + 9 * station + 7 * number % 13, 40 - 2 * station - number % 5


def signals_of_the_orchard():
    """{(place, seq, station): RssiPkt and SnrPkt} of the frames that the virtual receiver hears in its scan."""
    rows = (row.split(",") for row in simulate_scan(ORCHARD, WORLD))
    return {(f"{node},{direction}", int(seq), int(station)): raw(*levels)
            for node, direction, station, seq, *levels in rows if station != "0"}


def signal_of_the_meadow(place, seq, station):
    return made_up(int(place.replace(",", "")) + seq, station)


def scan(host, site, opening, steps, signal):
    """Plays a scan from the power-up on, and gives the rows it has to record. `opening`: the buttons from there to the
    first measurement. A step is `N,D`, which starts this measurement and waits for its end, or buttons.
    `N,D without S`: station S is not heard. `N,D off`, the last step: the receiver is switched off in the middle, and
    only the start is left."""
    events, rows, air, cycle = tap(OPENING, *opening.split(" ")), [], {}, 1
    for step in steps:
        place, _, event = step.partition(" ")
        if "," not in place:
            events += tap(at(site, cycle), *step.split(" "))
            cycle += 1 + len(step.split(" ")) * 200 // site.period_ms
            continue
        events += tap(at(site, cycle), "middle")
        rows.append(f"{place},0,0,,")
        if event == "off":
            events.append((at(site, cycle + 2), "off"))
            continue
        for seq in range(1, site.frames_per_direction + 1):  # they begin with the next cycle
            for s in (1, 2, 3, 4):
                heard = air[cycle + seq, s] = None if event == f"without {s}" else signal(place, seq, s)
                if heard:
                    rows.append(f"{place},{s},{seq},{heard[0] / -2},{heard[1] / 4}")
        rows.append(f"{place},0,{site.frames_per_direction},,")
        cycle += site.frames_per_direction + 1
    for c in range(cycle + 3):
        heard = [(s, air.get((c, s), made_up(c, s))) for s in (1, 2, 3, 4)]
        events += [frame(site, c, s, levels) for s, levels in heard if levels]
    play(host, "receiver", events, code=3 if steps[-1].endswith("off") else 0)
    return text(rows)


def quiet_air(cycles):
    """The stations of the orchard before the walk, all heard."""
    return [frame(ORCHARD, c, s, (120, 40)) for c in range(cycles) for s in (1, 2, 3, 4)]


def walk(host, opening, route, number, options, map_id="none", mistake_at=None, skipped=None):
    """Plays walk `number` of the virtual receiver along the route in the orchard, and gives the recording it has to
    leave. `opening`: the buttons from the power-up to the screen before the walk. `mistake_at`: when checkpoint 2 is
    pressed much too early, in ms, and taken back. `skipped`: the number of a checkpoint that cannot be reached."""
    air, rows, presses = quiet_air(1), [], []  # presses: (ms, command, row or None)
    pressed, zero = 0, at(ORCHARD, 1, 0)  # when cycle 0 of the walk begins
    for row in simulate_walk(ORCHARD, route, WORLD, number).rows:
        time, event, what, _, _, *levels = row.split(",")
        ms = int(time)
        if event == "frame":
            moment, heard = frame(ORCHARD, 1 + ms // ORCHARD.period_ms, int(what), raw(*levels))
            air.append((moment, heard))
            rows.append((moment, row))
        elif event == "point" and int(what) != skipped:
            presses.append((ms + LATE_MS, "same" if int(what) == pressed else "next", row.partition(",")[2]))
            pressed = int(what)
        elif event == "point" and pressed < skipped:
            presses.append((ms + LATE_MS, "skip", None))
            pressed = skipped
        elif event == "end":
            presses.append((ms + 3000, "finish", "end,,,,,"))
    if mistake_at:
        early = next(row for _, _, row in presses if row and row.startswith("point,2,"))
        presses += [(mistake_at, "next", early), (mistake_at + 1500, "undo", "undo,2,,,,")]
    rows += [(zero + ms * 1000, f"{ms},{row}") for ms, _, row in presses if row]

    # The position is calculated with random numbers of the firmware. The screen shows it only to 0.1 m, so it is taken
    # from the same walk with `fwhost walk`, in a copy of the flash.
    copy = Host(host.program, host.flash.with_suffix(".copy"))
    copy.flash.write_bytes(host.flash.read_bytes())
    timing = "--seed", number, "--calculate", 800
    commands = [(at(ORCHARD, 0), "start"), *((zero + ms * 1000, command) for ms, command, _ in presses)]
    shown = copy.play("walk", *options, *timing, events=[*air, *commands])
    positions = [(moment, what.split(" ")[1:]) for moment, what in shown if what.startswith("position ")]
    update = ORCHARD.frames_per_update * ORCHARD.period_ms
    rows += [(moment, f"{update * n},live,{heard},{x},{y},,") for n, (moment, (x, y, heard)) in enumerate(positions, 1)]

    buttons = tap(OPENING, *opening.split(" ")) + tap(at(ORCHARD, 0), "middle")
    for ms, command, _ in presses:
        names = WALK_BUTTONS[command].split(" ")
        buttons += tap(zero + ms * 1000 - 200_000 * (len(names) - 1), *names)  # the last one counts
    play(host, "receiver", [*air, *buttons], *timing)
    rows.sort(key=lambda row: (row[1].endswith("end,,,,,"), row[0]))
    return walk_head(map_id) + text(row for _, row in rows)


def copies(folder, files):
    """The events with which a computer copies these files to the disk."""
    events = []
    for number, (name, data) in enumerate(files.items()):
        path = folder / f"copied-{number}"
        path.write_bytes(data)
        events.append((2 * S + number, f"copy {name} {path}"))
    return events


def cable(folder, copied, deleted=()):
    """The events from the power-up on: a computer copies these files to the disk, deletes some, and ejects it."""
    return [(S, "connect"), *copies(folder, copied), *((3 * S, f"delete {name}") for name in deleted), (4 * S, "eject")]


def serial_cable(name, data):
    """The same with a file that comes through the serial port. The disk that is visible goes before."""
    return [(S, "connect"), *((3 * S + n, f"serial {request(n, line).hex()}") for n, line in putting(1, name, data))]


def map_id_of(content):
    return f"{int.from_bytes(content[-4:], 'little'):08x}"


def fill_receiver(host, folder):
    """{name: content}, and the map that is copied last. The content of recordings and marks is put together
    here, and must be what the receiver has left."""
    program = folder / "program"
    program.mkdir()
    ok = tap(6 * S, "middle")  # to `SAVED`
    files = by_the_program(program)
    files["opis działki.txt"] = "Dąb przy węźle 2.\n".encode()
    play(host, "receiver", [*cable(folder, files | {"stare notatki.txt": b"x\n"}), *ok])

    # Two parts of the day. A tree stands in one direction of node 2, and at node 4 a station was not heard at first.
    signals = signals_of_the_orchard()
    places = [f"{node},{direction}" for node in range(1, 13) for direction in (1, 2, 3, 4)]
    parts = ([*places[:6], SKIP_DIRECTION, *places[7:12], "4,1 without 4", f"{REPEAT} middle", *places[12:24],
              FINISH_SCAN], [*places[24:], FINISH_WHOLE_SCAN])
    parts = [scan(host, ORCHARD, "middle down middle middle", steps, lambda *frame: signals.get(frame))
             for steps in parts]
    files["scan-001.csv"] = scan_head(ORCHARD) + b"\n".join(parts)  # a power-up ends a line that may be cut

    # A trial of a few seconds, which is deleted later, and the refresh walk.
    refresh = "down middle down middle middle"
    trial = [*tap(OPENING, *refresh.split(" ")), *tap(at(ORCHARD, 0), "middle"),
             *tap(at(ORCHARD, 9), *WALK_BUTTONS["finish"].split(" "))]
    play(host, "receiver", [*trial, *quiet_air(15)])
    assert "walk-001.csv" in host.files()
    files["walk-002.csv"] = walk(host, refresh, LINES, 1, ["--plan", "plan.csv", "--route", "refresh.csv"],
                                 mistake_at=10_000, skipped=6)

    files["map.bin"] = first_map = make_map(folder, files["scan-001.csv"])
    play(host, "receiver", [*cable(folder, {"map.bin": first_map}, ["walk-001.csv", "stare notatki.txt"]), *ok])
    files["opis działki.txt"] += "Pokrzywy przy żywopłocie.\n".encode()
    play(host, "receiver", [*serial_cable("opis działki.txt", files["opis działki.txt"]), *ok])
    along = ["--plan", "plan.csv", "--route", "trasa wokół sadu.csv"]
    to_maps = "down down middle down middle"  # `Walk`, and the last plan
    files["walk-003.csv"] = walk(host, f"{to_maps} down middle", ROUND, 5, ["--map", "map.bin", *along],
                                 map_id_of(first_map), mistake_at=5000)

    # The corrected map takes the place of the first one, which stays under another name.
    files["mapa bez poprawki.bin"] = first_map
    files["map.bin"] = make_map(folder, files["scan-001.csv"], files["walk-002.csv"])
    copied = {name: files[name] for name in ("mapa bez poprawki.bin", "map.bin")}
    play(host, "receiver", [*cable(folder, copied), *ok])
    files["walk-004.csv"] = walk(host, f"{to_maps} middle down middle", ROUND, 3, ["--map", "map.bin", *along],
                                 map_id_of(files["map.bin"]), skipped=3)
    files["walk-005.csv"] = walk(host, f"{to_maps} down down middle down middle", ROUND, 2, along)

    # The other site, until the receiver is switched off.
    steps = ["1,1", "1,2", SKIP_DIRECTION, "1,4", f"{REPEAT} up up middle", "1,2", SKIP_NODE, "3,1", "3,2",
             f"{REPEAT} down down down down middle", "4,2 off"]
    files["scan-002.csv"] = scan_head(MEADOW) + scan(host, MEADOW, "middle middle middle", steps, signal_of_the_meadow)
    # Marks: 4 bits for each node, direction 1 is the lowest.
    internal = {f".skipped-{site.id}": (b"#lorasim-skipped,1\n" + marks).ljust(513, b"\0")
                for site, marks in ((ORCHARD, b"\x40"), (MEADOW, b"\xF4"))}
    assert host.files() == files
    assert {name: host.ok("get-internal", name) for name in internal} == internal
    return files | internal, first_map


def fill_station(host, folder, first_map, last_map):
    """{name: content}. The station gets all files of the receiver that the person had at hand."""
    note = "opis działki.txt"

    def use(site, number, cable):
        """One power-up with the other three stations around. At its end the station sends as this one."""
        cycles = range(20 * S // (site.period_ms * 1000), 60 * S // (site.period_ms * 1000))
        around = [frame(site, c, s, (120, 40)) for c in cycles for s in (1, 2, 3, 4) if s != number]
        end = at(site, cycles[-1], 1), "off"
        shown = play(host, "transmitter", [*cable, *around, end], "--erase", 45, "--program", 1, code=3)
        assert when(shown, "saved") and not when(shown, "failed")
        for (_, last), cycle in zip(sent(shown)[-3:], cycles[-3:], strict=True):
            assert last == frame(site, cycle, number, ())[1].removeprefix("frame ")

    first, second = (text(site.plan_lines()) for site in (MEADOW, ORCHARD))
    use(MEADOW, 2, cable(folder, {"plan.csv": first, "station.txt": b"2\n", "map.bin": first_map, note: b"x\n"}))
    use(ORCHARD, 4, cable(folder, {"plan.csv": second, "station.txt": b"4\r\n", "map.bin": last_map}, [note]))
    # The number was wrong. This time the cable is only pulled out.
    use(ORCHARD, 3, [*serial_cable("station.txt", b"3"), (10 * S, "suspend")])
    files = {"plan.csv": second, "station.txt": b"3", "map.bin": last_map}
    assert host.files() == files
    return files


def scan_head(site):
    return text(["#lorasim-scan,1", f"#site,{site.id}", SCAN_HEADER])


def walk_head(map_id):
    return text(["#lorasim-walk,1", f"#site,{ORCHARD.id}", f"#map,{map_id}", f"#period,{ORCHARD.period_ms}",
                 f"#update,{ORCHARD.frames_per_update}", WALK_HEADER])


def interrupt_copying(host, folder, name, new):
    """Copies the file over the USB and cuts the power in the last operation that still leaves the old one: `new` lies
    whole in the temporary file."""
    start = host.flash.read_bytes()
    old = host.ok("get", name)
    lines = text(f"{time} {what}" for time, what in [*cable(folder, {name: new}), (6 * S, "look")])
    device = "receiver", "--chips", host.flash.with_suffix(".log")
    for cut in range(host.operations(*device, data=lines), 0, -1):
        host.flash.write_bytes(start)
        assert host.run(*device, options=["--cut", cut], data=lines).returncode == 3
        left = host.flash.read_bytes()  # every further command would tidy up
        if host.ok("get", name) == old:
            host.flash.write_bytes(left)
            return
    sys.exit("No power cut leaves the old file.")


def save_set(folder, flash, files):
    folder.mkdir(parents=True)
    (folder / "flash.bin.xz").write_bytes(lzma.compress(flash.read_bytes(), preset=9))
    lines = [f"{len(data)} {hashlib.sha256(data).hexdigest()} {name}" for name, data in sorted(files.items())]
    (folder / "expected.txt").write_bytes(text([f"partition files {flash.stat().st_size}", *lines]))


def main():
    parser = argparse.ArgumentParser(description="Make the flashes of the present version for test_old_data.py.")
    parser.add_argument("name", help="folder to create in old-data/, e.g. stage-4; the other one is stage-4-station")
    name = parser.parse_args().name
    folders = [TESTS / "old-data" / folder for folder in (name, f"{name}-station")]
    for folder in folders:
        if folder.exists():
            sys.exit(f"{folder} exists already, and old data is never made anew.")
    with tempfile.TemporaryDirectory() as work:
        work = pathlib.Path(work)
        program = build(work / "build")
        receiver, station = (Host(program, work / f"{device}.bin") for device in ("receiver", "station"))
        for host in (receiver, station):
            host.ok("format", str(partition("files")[1]))
        files, first_map = fill_receiver(receiver, work)
        interrupt_copying(receiver, work, "map.bin", first_map)
        of_station = fill_station(station, work, first_map, files["map.bin"])
        save_set(folders[0], receiver.flash, files | {".new": first_map})
        save_set(folders[1], station.flash, of_station)


if __name__ == "__main__":
    main()
