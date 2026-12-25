"""Makes a flash as the present version leaves it, for test_old_data.py:

    PYTHONPATH=. .venv/bin/python firmware/tests/make_old_data.py stage-N

Run it once at the end of a stage. A set that has been made is never made again or changed: it stands for the flash of
the user, which later versions must still open. It is a new folder old-data/stage-N with two files:

flash.bin.xz   the whole partition `files`, compressed
expected.txt   `partition files SIZE`: the partition of partitions.csv and its bytes; then `SIZE SHA256 NAME` for every
               file. They come from what was written here, not from reading the flash. A name that starts with a dot
               is internal and not shown: `.new` is what a power cut left over, `.skipped-SITE` the marks of a site

Stage 3: days of work with the receiver in the hand, everything by its buttons and its USB disk. The garden (plan.csv)
has a finished scan with one direction skipped, a map made from it, the same map corrected by a refresh walk and in use
as map.bin, and four walks; the scan of the meadow was switched off in a measurement; the plan of the yard was only
copied. The last copy was cut off by the battery. What happened, and what the recordings have to say, stands in
`fill_flash`. The signals of the garden are those of the virtual receiver of the desktop program, those of the meadow
are made up here.
"""
import argparse
import csv
import hashlib
import lzma
import pathlib
import sys
import tempfile

from build_host import build
from conftest import TESTS, Host
from test_receiver import S, tap
from test_scan import at, frame, frames

from lorasim.device_map import make_device_map, refresh_walk
from lorasim.recordings import SCAN_HEADER, read_scan
from lorasim.routes import make_lines, make_route, save_route
from lorasim.simulation import REALISTIC_EFFECTS, Settings
from lorasim.sites import Site, save_plan
from lorasim.virtual_receiver import simulate_scan, simulate_walk
from lorasim.walk_recordings import WALK_HEADER, read_walk

GARDEN = Site("garden", Settings(width_m=30.0, height_m=20.0, spacing_m=10.0), 3)
MEADOW = Site("meadow", Settings(width_m=20.0, height_m=10.0, spacing_m=10.0), 5)
YARD = Site("yard", Settings(width_m=10.0, height_m=10.0, spacing_m=5.0), 2)
WORLD = Settings(**REALISTIC_EFFECTS)  # of the virtual receiver
ROUND = make_route(GARDEN, [(0, 0), (30, 0), (30, 20), (0, 20), (0, 5)])
LINES = make_lines(GARDEN, 5)
ZERO = at(1, 0)  # when cycle 0 of a walk begins

# Buttons. In a list `down` goes to the next line, and a menu is opened with `down` too.
SKIP_DIRECTION, SKIP_NODE = "down middle", "down down middle"
REPEAT = "down down down middle"  # shows the measurement completed last
FINISH_SCAN, FINISH_WHOLE_SCAN = "down down down down middle down", "down down middle down"
WALK_BUTTONS = {"next": "middle", "same": "up", "skip": "down middle", "undo": "down down middle",
                "finish": "down down middle down"}  # with one line above it
LATE_MS = 300  # so much later than the virtual person the one with the buttons presses


def text(lines):
    return "".join(line + "\n" for line in lines).encode()


def partition(name):
    """Its offset and its size in partitions.csv."""
    with open(TESTS.parent / "partitions.csv", encoding="utf-8") as table:
        rows = csv.reader(line for line in table if not line.startswith("#"))
        found, = ((int(row[3], 0), int(row[4], 0)) for row in rows if row[0] == name)
    return found


def by_the_program(folder):
    """{name: content} of the plans and routes that the desktop program writes for the receiver."""
    save_plan(GARDEN, folder / "plan.csv")
    save_plan(MEADOW, folder / "plan łąki.csv")
    save_plan(YARD, folder / "plan podwórka.csv")
    save_route(GARDEN, ROUND, folder / "trasa wokół domu.csv")
    save_route(GARDEN, LINES, folder / "refresh.csv")
    return {path.name: path.read_bytes() for path in folder.iterdir()}


def make_map(folder, scan, refresh=None):
    """The map that the desktop program makes of these recordings of the garden."""
    path = folder / "recording.csv"
    path.write_bytes(scan)
    scan = read_scan(GARDEN, [path])
    if refresh is None:
        return make_device_map(GARDEN, scan)
    path.write_bytes(refresh)
    return make_device_map(GARDEN, scan, refresh_walk(scan, read_walk(path, GARDEN)))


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


def signals_of_the_garden():
    """{(place, seq, station): RssiPkt and SnrPkt} of the frames that the virtual receiver hears in its scan."""
    rows = (row.split(",") for row in simulate_scan(GARDEN, WORLD))
    return {(f"{node},{direction}", int(seq), int(station)): raw(*levels)
            for node, direction, station, seq, *levels in rows if station != "0"}


def signal_of_the_meadow(place, seq, station):
    return made_up(int(place.replace(",", "")) + seq, station)


def scan(host, site, opening, steps, signal):
    """Plays a scan from the power-up on, and gives the rows it has to record. `opening`: the buttons from there to the
    first measurement. A step is `N,D`, which starts this measurement and waits for its end, or buttons.
    `N,D without S`: station S is not heard. `N,D off`, the last step: the receiver is switched off in the middle, and
    only the start is left."""
    events, rows, air, cycle = tap(100_000, *opening.split(" ")), [], {}, 1
    for step in steps:
        place, _, event = step.partition(" ")
        if "," not in place:
            events += tap(at(cycle), *step.split(" "))
            cycle += 1
            continue
        events += tap(at(cycle), "middle")
        rows.append(f"{place},0,0,,")
        if event == "off":
            events.append((at(cycle + 3), "off"))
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
        events += [frame(c, s, *levels, site=site.id.upper()) for s, levels in heard if levels]
    host.play("receiver", events=events, code=3 if steps[-1].endswith("off") else 0)
    return text(rows)


def walk(host, opening, route, number, options, map_id="none", mistake_at=None, skipped=None):
    """Plays walk `number` of the virtual receiver along the route in the garden, and gives the recording it has to
    leave. `opening`: the buttons from the power-up to the screen before the walk. `mistake_at`: when checkpoint 2 is
    pressed much too early, in ms, and taken back. `skipped`: the number of a checkpoint that cannot be reached."""
    air, rows, presses = frames([0], site=GARDEN.id.upper()), [], []  # presses: (ms, command, row or None)
    pressed = 0
    for row in simulate_walk(GARDEN, route, WORLD, number).rows:
        time, event, what, _, _, *levels = row.split(",")
        ms = int(time)
        if event == "frame":
            moment, heard = frame(1 + ms // GARDEN.period_ms, int(what), *raw(*levels), site=GARDEN.id.upper())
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
    rows += [(ZERO + ms * 1000, f"{ms},{row}") for ms, _, row in presses if row]

    # The position is calculated with random numbers of the firmware. The screen shows it only to 0.1 m, so it is taken
    # from the same walk with `fwhost walk`, in a copy of the flash.
    copy = Host(host.program, host.flash.with_suffix(".copy"))
    copy.flash.write_bytes(host.flash.read_bytes())
    timing = "--seed", number, "--calculate", 800
    commands = [(at(0), "start"), *((ZERO + ms * 1000, command) for ms, command, _ in presses)]
    shown = copy.play("walk", *options, *timing, events=[*air, *commands])
    positions = [(moment, what.split(" ")[1:]) for moment, what in shown if what.startswith("position ")]
    update = GARDEN.frames_per_update * GARDEN.period_ms
    rows += [(moment, f"{update * n},live,{heard},{x},{y},,") for n, (moment, (x, y, heard)) in enumerate(positions, 1)]

    buttons = tap(100_000, *opening.split(" ")) + tap(at(0), "middle")
    for ms, command, _ in presses:
        names = WALK_BUTTONS[command].split(" ")
        buttons += tap(ZERO + ms * 1000 - 200_000 * (len(names) - 1), *names)  # the last one counts
    host.play("receiver", *timing, events=[*air, *buttons])
    rows.sort(key=lambda row: (row[1].endswith("end,,,,,"), row[0]))
    return walk_head(map_id) + text(row for _, row in rows)


def cable(folder, copied, deleted=()):
    """The events from the power-up on: a computer copies these files to the disk, deletes some, and ejects it."""
    events = [(S, "connect"), *((3 * S, f"delete {name}") for name in deleted), (4 * S, "eject")]
    for number, (name, content) in enumerate(copied.items()):
        path = folder / f"copied-{number}"
        path.write_bytes(content)
        events.append((2 * S + number, f"copy {name} {path}"))
    return [*events, *tap(6 * S, "middle")]


def map_id_of(content):
    return f"{int.from_bytes(content[-4:], 'little'):08x}"


def fill_flash(host, folder):
    """{name: content}, and the map that is copied last. The content of recordings and marks is put together
    here, and must be what the receiver has left."""
    program = folder / "program"
    program.mkdir()
    files = by_the_program(program)
    yard = files.pop("plan podwórka.csv")
    files["opis działki.txt"] = "Dąb przy węźle 2.\n".encode()
    host.play("receiver", events=cable(folder, files | {"stare notatki.txt": b"x\n"}))

    # Two days. A tree stands in one direction of node 2, and at node 4 a station was not heard at first.
    signals = signals_of_the_garden()
    places = [f"{node},{direction}" for node in range(1, 13) for direction in (1, 2, 3, 4)]
    days = ([*places[:6], SKIP_DIRECTION, *places[7:12], "4,1 without 4", f"{REPEAT} middle", *places[12:24],
             FINISH_SCAN], [*places[24:], FINISH_WHOLE_SCAN])
    parts = [scan(host, GARDEN, "middle down middle middle", steps, lambda *frame: signals.get(frame))
             for steps in days]
    files["scan-001.csv"] = scan_head(GARDEN) + b"\n".join(parts)  # a power-up ends a line that may be cut

    # A trial of a few seconds, which is deleted later, and the refresh walk.
    refresh = "down middle down middle middle"
    trial = [*tap(100_000, *refresh.split(" ")), *tap(at(0), "middle"), *tap(at(1), *WALK_BUTTONS["finish"].split(" "))]
    host.play("receiver", events=[*trial, *frames(range(4), site=GARDEN.id.upper())])
    assert "walk-001.csv" in host.files()
    files["walk-002.csv"] = walk(host, refresh, LINES, 1, ["--plan", "plan.csv", "--route", "refresh.csv"],
                                 mistake_at=10_000, skipped=6)

    files["map.bin"] = first_map = make_map(folder, files["scan-001.csv"])
    files["plan podwórka.csv"] = yard
    files["opis działki.txt"] += "Pokrzywy przy żywopłocie.\n".encode()
    copied = {name: files[name] for name in ("map.bin", "plan podwórka.csv", "opis działki.txt")}
    host.play("receiver", events=cable(folder, copied, ["walk-001.csv", "stare notatki.txt"]))
    along = ["--plan", "plan.csv", "--route", "trasa wokół domu.csv"]
    to_maps = "down down middle down down middle"  # `Walk`, and the last plan
    files["walk-003.csv"] = walk(host, f"{to_maps} down middle", ROUND, 5, ["--map", "map.bin", *along],
                                 map_id_of(first_map), mistake_at=5000)

    # The corrected map takes the place of the first one, which stays under another name.
    files["mapa bez poprawki.bin"] = first_map
    files["map.bin"] = make_map(folder, files["scan-001.csv"], files["walk-002.csv"])
    copied = {name: files[name] for name in ("mapa bez poprawki.bin", "map.bin")}
    host.play("receiver", events=cable(folder, copied))
    files["walk-004.csv"] = walk(host, f"{to_maps} middle down middle", ROUND, 3, ["--map", "map.bin", *along],
                                 map_id_of(files["map.bin"]), skipped=3)
    files["walk-005.csv"] = walk(host, f"{to_maps} down down middle down middle", ROUND, 2, along)

    # Another day, which ends when the receiver is switched off.
    steps = ["1,1", "1,2", SKIP_DIRECTION, "1,4", f"{REPEAT} up up middle", "1,2", SKIP_NODE, "3,1", "3,2",
             f"{REPEAT} down down down down middle", "4,2 off"]
    files["scan-002.csv"] = scan_head(MEADOW) + scan(host, MEADOW, "middle down middle middle", steps,
                                                     signal_of_the_meadow)
    # Marks: 4 bits for each node, direction 1 is the lowest.
    internal = {f".skipped-{site.id}": (b"#lorasim-skipped,1\n" + marks).ljust(513, b"\0")
                for site, marks in ((GARDEN, b"\x40"), (MEADOW, b"\xF4"))}
    assert host.files() == files
    assert {name: host.ok("get-internal", name) for name in internal} == internal
    return files | internal, first_map


def scan_head(site):
    return text(["#lorasim-scan,1", f"#site,{site.id}", SCAN_HEADER])


def walk_head(map_id):
    return text(["#lorasim-walk,1", f"#site,{GARDEN.id}", f"#map,{map_id}", f"#period,{GARDEN.period_ms}",
                 f"#update,{GARDEN.frames_per_update}", WALK_HEADER])


def interrupt_copying(host, folder, name, new):
    """Copies the file over the USB and cuts the power in the last operation that still leaves the old one: `new` lies
    whole in the temporary file."""
    start = host.flash.read_bytes()
    old = host.ok("get", name)
    lines = text(f"{time} {what}" for time, what in sorted(cable(folder, {name: new})))
    for cut in range(host.operations("receiver", data=lines), 0, -1):
        host.flash.write_bytes(start)
        assert host.run("receiver", options=["--cut", cut], data=lines).returncode == 3
        left = host.flash.read_bytes()  # every further command would tidy up
        if host.ok("get", name) == old:
            host.flash.write_bytes(left)
            return
    sys.exit("No power cut leaves the old file.")


def main():
    parser = argparse.ArgumentParser(description="Make a flash of the present version for test_old_data.py.")
    parser.add_argument("name", help="folder to create in old-data/, e.g. stage-3")
    folder = TESTS / "old-data" / parser.parse_args().name
    if folder.exists():
        sys.exit(f"{folder} exists already, and old data is never made anew.")
    with tempfile.TemporaryDirectory() as work:
        work = pathlib.Path(work)
        host = Host(build(work / "build"), work / "flash.bin")
        _, size = partition("files")
        host.ok("format", str(size))
        files, last_map = fill_flash(host, work)
        interrupt_copying(host, work, "map.bin", last_map)
        flash = host.flash.read_bytes()
    files[".new"] = last_map
    folder.mkdir(parents=True)
    (folder / "flash.bin.xz").write_bytes(lzma.compress(flash, preset=9))
    lines = [f"{len(data)} {hashlib.sha256(data).hexdigest()} {name}" for name, data in sorted(files.items())]
    (folder / "expected.txt").write_bytes(text([f"partition files {size}", *lines]))


if __name__ == "__main__":
    main()
