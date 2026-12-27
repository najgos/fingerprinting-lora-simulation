"""Draws all kinds of screens of the receiver, played with its real code, and puts them on one sheet to look at:

    PYTHONPATH=. .venv/bin/python firmware/tests/draw_screens.py --out DIR

DIR gets a picture NAME.ppm with its description NAME.txt for every screen, and sheet.png with all of them in twice
their size. main.png is the picture at the top of ../README.md. The sites and signals are made up. test_pictures.py
checks the pictures of the sheet.
"""
import argparse
import pathlib
import tempfile
from dataclasses import dataclass, field

from build_host import build
from conftest import SCAN, Host, fill
from PIL import Image, ImageDraw, ImageFont
from test_receiver import S, tap
from test_receiver_walks import REFRESH, STARTED, WALK, finish
from test_scan import P, at, frame, frames
from test_walk import site_map

SITE = "32a93ba7"
LONG = "a very long name of a garden"
OPENED = tap(100_000, "middle", "middle")  # from the power-up to the first measurement


def plan_file(name="garden", width=30.0, height=20.0, spacing=3.0, frames=5, nodes=None):
    """A plan with the stations in the corners. `nodes`: their places, else a grid from the lower left corner."""
    corners = [(0.0, 0.0), (width, 0.0), (0.0, height), (width, height)]
    if nodes is None:
        nodes = [(x * spacing, y * spacing) for y in range(int(height / spacing) + 1)
                 for x in range(int(width / spacing) + 1)]
    lines = ["#lorasim-plan,1", f"#site,{SITE}", f"#name,{name}", f"#area,{width},{height}",
             *(f"#station,{s},{x},{y}" for s, (x, y) in enumerate(corners, 1)),
             "#radio,868100000,7,125000,13.0,10", "#period,4122", f"#frames,{frames}", "node,x_m,y_m",
             *(f"{n},{x:.1f},{y:.1f}" for n, (x, y) in enumerate(nodes, 1))]
    return "".join(line + "\n" for line in lines).encode()


def map_file(width=30.0, height=20.0):
    return site_map(width=width, height=height, x2=width, y3=height, x4=width, y4=height)


def route_file(points):
    lines = ["#lorasim-route,1", f"#site,{SITE}", "point,x_m,y_m", *(f"{n},{x:.1f},{y:.1f}" for n, (x, y) in
                                                                   enumerate(points, 1))]
    return "".join(line + "\n" for line in lines).encode()


def hears(cycles, stations=(1, 2, 3, 4)):
    """Frames with the levels -71, -83, -90 and -64."""
    return [event for s in stations for event in frames(cycles, [s], rssi=(0, 142, 166, 180, 128)[s])]


def weak(heard):
    """The same frames, from batteries with 3.44 V."""
    return [(time, event.replace("B9 ", "AC ")) for time, event in heard]


@dataclass
class Session:
    """One power-up. `shots`: {name: (time, caption)}"""
    files: dict
    events: list
    shots: dict
    options: tuple = ()
    copies: dict = field(default_factory=dict)  # {time: (name, content)} copied to the disk by the computer
    megabytes: float = 1


GARDEN = plan_file()
ROUTE = [(0.0, 0.0), (15.0, 0.0), (15.0, 15.0), (30.0, 15.0), (30.0, 0.0), (20.0, 5.0), (10.0, 20.0)]
FILES = {"plan.csv": GARDEN, "map.bin": map_file(), "route.csv": route_file(ROUTE)}
NO_MAP = {name: data for name, data in FILES.items() if name != "map.bin"}
HUGE = plan_file(f"{LONG} by the lake", 1990.0, 1990.0, frames=1000, nodes=[(0.0, 0.0)] * 39_999 + [(1990.0, 1990.0)])
RECORDINGS = {f"{name}-of-the-old-garden.csv": SCAN for name in ("scan-2025", "scan-2026")}
RECORDED = "".join(f"{n},{d},0,0,,\n{n},{d},0,1000,,\n" for n in range(1, 251) for d in (1, 2, 3, 4)).encode()


def press(cycle, *buttons, part=0.5):
    return tap(at(cycle, part), *buttons)


def long_walk(cycles):
    """All 999 checkpoints up to the last, from cycle 2 on."""
    start = at(2, 0.05)
    return [event for i in range(998) for event in tap(start + i * 500_000, "middle")] + hears(range(cycles))


SESSIONS = [
    Session(FILES, [], {"menu": (S, "main menu")}),
    Session(FILES, [*OPENED, *hears(range(9), (1, 2, 3)), *press(1, "middle"), *press(9, "down"),
                    *press(10, "down", "down", "middle"), *press(11, "middle", "down"),
                    *press(12, "down", "down", "down", "down", "middle")],
            {"scan-before": (200_000, "scan before it begins"), "scan-ready": (at(0), "ready to measure"),
             "scan-get-ready": (at(1, 0.6), "started"), "scan-first": (at(2, 0.9), "measuring, first cycle"),
             "scan-measuring": (at(4, 0.9), "measuring"), "scan-second": (at(8), "facing up"),
             "scan-menu": (at(9, 0.9), "menu of the scan"), "scan-repeat": (at(10, 0.9), "repeat"),
             "scan-menu-next": (at(11, 0.9), "its longest menu"), "scan-finish": (at(12, 0.9), "finish the scan?")}),
    Session({"plan.csv": plan_file(nodes=[(0.0, 0.0), (15.0, 10.0)])},
            [*OPENED, *press(0, "down", "down", "middle"), *press(1, "down", "down", "middle")],
            {"scan-finished": (at(2), "all measured")}),
    Session({"plan.csv": HUGE, "scan-001.csv": f"#lorasim-scan,1\n#site,{SITE}\n"
             "node,direction,station,seq,rssi_dbm,snr_db\n".encode() + RECORDED},
            [*tap(3 * S, "middle"), *tap(10 * S, "middle", "down", "down", "down", "middle"), (12 * S, "low down"),
             (52 * S, "high down"), *tap(53 * S, "middle"), *tap(54 * S, "middle"),
             *((time + 12 * P, what) for time, what in hears(range(5), (1,)))],
            {"huge-before": (9 * S, "a site that does not fit"),
             "huge-repeat": (52 * S + 500_000, "repeat, 40000 nodes"),
             "huge-ready": (53 * S + 500_000, "node 40000, upper right corner"),
             "huge-measuring": (54 * S + 5 * P // 2, "measuring, 1000 frames")}, megabytes=6),
    Session({f"plan-{LONG}-{n}.csv": GARDEN for n in range(8)} | {"plan.csv": GARDEN},
            [*tap(S, "middle"), *tap(2 * S, "down", "down", "down", "down")], {"files": (3 * S, "choosing a plan")}),
    Session(FILES | {"route 2.csv": FILES["route.csv"], f"{LONG}.csv": FILES["route.csv"]},
            [*WALK, *tap(S, "middle")],
            {"routes": (900_000, "choosing a route"), "walk-before": (2 * S, "before a walk")}),
    Session({"plan.csv": GARDEN}, WALK, {"walk-no-map": (S, "no map, no route")}),
    Session(FILES | {"plan.csv": GARDEN.replace(b"4122", b"5000")}, WALK,
            {"walk-period": (S, "map of another period")}),
    Session(FILES, [*WALK, *STARTED, *hears(range(3, 40), (1, 2, 3)), *press(5, "middle"), *press(6, "middle"),
                    *press(8, "down"), *press(9, "down", "down", "middle"),
                    *press(10, "up"), *(e for i in range(11, 16) for e in press(i, "middle"))],
            {"walk-waiting": (at(1), "waiting for the stations"),
             "walk-begun": (at(4, 0.2), "before the first position"),
             "walk-pressed": (at(6, 0.7), "just after a press"), "walk": (at(7, 0.9), "walk with a map"),
             "walk-menu": (at(8, 0.9), "menu of a walk"), "walk-finish": (at(9, 0.9), "finish the walk?"),
             "walk-route-finished": (at(17), "at the end of the route")}, ("--seed", 3)),
    Session(NO_MAP, [*REFRESH, *hears(range(30), (1, 2, 3)), *STARTED, *press(2, "middle"), *press(3, "middle"),
                     *(e for i in range(4, 9) for e in press(i, "middle")), *finish(at(11), 1)],
            {"refresh-before": (at(0, 0.1), "before a refresh walk"), "refresh-pressed": (at(3, 0.7), "refresh walk"),
             "refresh-route-finished": (at(10), "at the end of the route"), "walk-saved": (at(12), "after a walk")}),
    Session(NO_MAP | {"route.csv": route_file([(i * 0.1, 1990.0) for i in range(1, 1000)])},
            [*REFRESH, *STARTED, *long_walk(130),
             *((time + 36_000 * S // P * P, what) for time, what in hears(range(200))),
             (S, "battery 4180")],
            {"huge-refresh": (at(0, 0) + 36_272 * S + S // 2, "999 checkpoints, 10 hours")}, megabytes=4),
    Session({"map.bin": map_file(1990.0, 1990.0), "route.csv": route_file([(i * 1.9, 1990.0) for i in range(1, 1000)])},
            [*WALK, *STARTED, *long_walk(135)], {"huge-walk": (at(124), "999 checkpoints, 1990 m")}, megabytes=4),
    Session({"map.bin": map_file(390.0, 25.0), "route.csv": route_file([(i * 1.9, 20.0) for i in range(1, 100)])},
            [*WALK, *STARTED, *hears(range(6))], {"walk-wide": (at(5), "a site of 390 x 25 m")}),
    Session({"map.bin": map_file()}, [*WALK, *STARTED, *hears(range(6))],
            {"walk-no-route": (at(5), "without a route")}),
    Session(FILES, [*WALK, *frames(range(6), site="11111111"), *STARTED, *press(5, "down", "middle", "down")],
            {"walk-other-site": (at(4), "stations of another site"),
             "walk-nothing": (at(6), "a walk that never began")}),
    Session(NO_MAP, [*REFRESH, *hears([0]), *STARTED, *finish(at(5), 1)], {"walk-silent": (at(6), "no station heard")}),
    Session(FILES, [*tap(S, "middle"), *hears(range(2), (1, 2)), *weak([frame(1, 3)]), *press(2, "middle"),
                    *press(3, "up"), *press(4, "down", "down", "down", "middle"), *press(5, "down")],
            {"information": (at(5, 0.4), "information"), "information-battery": (at(6), "batteries of the stations")}),
    Session(FILES | {"map.bin": map_file()[:5000]}, WALK, {"map-refused": (2 * S, "a cut map")}),
    Session({f"{LONG}.csv": GARDEN.replace(b"#period,4122", b"#period,150")}, tap(S, "middle"),
            {"plan-refused": (3 * S, "the longest reason")}),
    Session({}, tap(S, "middle"), {"no-plan": (2 * S, "without files")}),
    Session(RECORDINGS | {f"scan-{n}.csv": SCAN for n in (3, 4)},
            [(S, "connect"), (15 * S, "eject"), *tap(30 * S, "middle"), (40 * S, "connect"), (42 * S, "eject")],
            {"disk": (2 * S, "USB disk"), "disk-kept": (12 * S, "recordings changed on the disk"),
             "disk-kept-gone": (16 * S, "the same, ejected"), "disk-too-much": (43 * S, "too much on the disk")},
            copies={4 * S: ("plan.csv", GARDEN), 4 * S + 1: ("scan-3.csv", b"x"), 4 * S + 2: ("scan-4.csv", b"x"),
                    **{4 * S + 3 + i: (name, b"x") for i, name in enumerate(RECORDINGS)},
                    41 * S: ("large.bin", bytes(1_100_000))}),
    Session({}, [(S, "connect")], {"disk-saved": (8 * S, "copied")}, copies={2 * S: ("plan.csv", GARDEN)}),
    Session({}, [(S, "connect"), (2 * S + 200_000, "suspend"), (8 * S, "connect")],
            {"disk-interrupted": (6 * S, "cable pulled too early"), "disk-again": (9 * S, "and plugged in again")},
            copies={2 * S: ("plan.csv", GARDEN)}),
    Session(FILES, [(S, "battery 3444"), *tap(8 * S, "middle"), *tap(9 * S, "middle"), *weak(hears([3, 4, 5])),
                    *press(4, "middle"), *press(5, "middle", part=0.9)],
            {"battery": (7 * S, "weak battery"), "battery-stations": (at(3, 0.99), "weak stations"),
             "weak-ready": (at(6, 0.2), "the signals of weak stations")}),
    Session(NO_MAP | {"junk": bytes(20 * 4096)}, [*REFRESH, *hears(range(500)), *STARTED],
            {"walk-full": (at(499), "a walk that fills the memory")}, megabytes=0.125),
    Session({"plan.csv": GARDEN, "scan-999999999.csv": b""}, [*OPENED, *tap(S, "middle")],
            {"no-number": (2 * S, "no number for a new recording")}),
    Session(FILES, [*OPENED, (S, "break"), *tap(2 * S, "middle")], {"failed": (4 * S, "broken memory")}),
    Session(FILES, [*WALK, *hears(range(7)), *STARTED, (at(3), "break"), *press(5, "middle")],
            {"please-wait": (at(6), "a calculation goes on")}, ("--calculate", 20000)),
    Session(NO_MAP, [*REFRESH, *hears(range(6)), *STARTED, *finish(at(4), 1)],
            {"saving": (at(4) + 800_000, "saving a walk")}, ("--erase", 400)),
    Session({**NO_MAP, "scan-001.csv": SCAN + bytes(400_000)}, tap(S, "middle"),
            {"reading": (S + 100, "reading the files")},
            ("--program", 30)),
    Session(FILES, [(S, "radio off")], {"radio-failed": (6 * S, "the radio does not answer")}),
]


# The few pictures in ../README.md: a day on which nothing goes wrong.
MAIN_SESSIONS = [
    Session(FILES, [], {"main-menu": (S, "main menu")}),
    Session(FILES, [*OPENED, *hears(range(9)), *press(2, "middle")],
            {"main-ready": (at(2, 0.4), "scan: ready to measure"), "main-measuring": (at(6, 0.4), "scan: measuring")}),
    Session({"plan.csv": plan_file(nodes=[(0.0, 0.0)])},
            [*OPENED, *hears(range(30)), *(e for i in range(4) for e in press(1 + 7 * i, "middle"))],
            {"main-finished": (at(29), "scan: all measured")}),
    Session(FILES, [*WALK, *STARTED, *frames(range(20), rssi=150), *press(5, "middle"), *press(6, "middle")],
            {"main-walk": (at(7, 0.95), "walk: position on the map")}, ("--seed", 3)),
    Session({}, [(S, "connect")], {"main-saved": (8 * S, "files copied over USB")},
            copies={2 * S: ("plan.csv", GARDEN)}),
]


def take_shots(host, folder, sessions=SESSIONS):
    """Plays the sessions. {name: (caption, texts of the screen)}, in their order; the pictures are in the folder."""
    shots = {}
    for session in sessions:
        host.ok("format", str(int(session.megabytes * 256) * 4096))
        fill(host, session.files)
        events = [*session.events, *((time, what) for name, (time, _) in session.shots.items()
                                     for what in (f"shot {name}", "look"))]
        for time, (name, content) in session.copies.items():
            path = folder / f"{time}.copy"
            path.write_bytes(content)
            events.append((time, f"copy {name} {path}"))
        shown = host.play("receiver", "--shots", folder, *session.options, events=events)
        looks = {time: what.removeprefix("look ") for time, what in shown if what.startswith("look ")}
        for path in folder.glob("*.copy"):
            path.unlink()
        shots |= {name: (caption, looks[time]) for name, (time, caption) in session.shots.items()}
    return shots


def draw_sheet(path, folder, shots, columns=6):
    size, gap, above = 480, 24, 30
    rows = (len(shots) + columns - 1) // columns
    sheet = Image.new("RGB", (columns * (size + gap) + gap, rows * (size + above + gap) + gap), "#ebebeb")
    draw = ImageDraw.Draw(sheet)
    for i, (name, (caption, _)) in enumerate(shots.items()):
        x, y = gap + i % columns * (size + gap), gap + i // columns * (size + above + gap)
        draw.text((x, y), f"{i + 1}  {caption}", "black", ImageFont.load_default(20))
        with Image.open(folder / f"{name}.ppm") as picture:
            sheet.paste(picture.resize((size, size), Image.Resampling.NEAREST), (x, y + above))
    sheet.save(path)


def main():
    parser = argparse.ArgumentParser(description="Draw all kinds of screens of the receiver.")
    parser.add_argument("--out", type=pathlib.Path, required=True, metavar="DIR", help="folder for the pictures")
    folder = parser.parse_args().out.resolve()
    folder.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory() as work:
        work = pathlib.Path(work)
        host = Host(build(work / "build"), work / "flash.bin")
        shots, main_shots = take_shots(host, folder), take_shots(host, folder, MAIN_SESSIONS)
    draw_sheet(folder / "sheet.png", folder, shots)
    draw_sheet(folder / "main.png", folder, main_shots, columns=3)
    print(folder / "sheet.png")


if __name__ == "__main__":
    main()
