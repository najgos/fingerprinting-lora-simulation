"""The terminal commands ``python -m lorasim field ...`` for a real site: its file, the plan, the scan, the map, the
routes, the walks and the live position.

- ``field new`` writes the site file: the area, the stations, the radio, the grid and the frames per direction.
- ``field plan`` writes the plan the receiver follows: the nodes in walking order.
- ``field simulate-scan`` writes the recording of a virtual receiver that follows the plan, for trials.
- ``field route`` writes the route of a walk for the receiver: numbered checkpoints, given one by one or as the lines of
  a refresh walk.
- ``field simulate-walk`` writes the recording of a virtual receiver that is carried along a route.
- ``field scan`` reads the recordings of a scan and reports what was measured, what is missing and what was left out;
  ``--csv PATH`` also writes the fingerprint map, ``--figures DIR`` the figures rssi.png and coverage.png.
- ``field map`` reads a scan in the same way and writes the map file for the receiver, corrected by a refresh walk with
  ``--refresh PATH``; ``--figures DIR`` also writes the figures map_rssi.png and map_uncertainty.png.
- ``field walk`` reads the recording of a walk and reports how far the live route and the route corrected afterwards
  are from the known one; ``--csv PATH`` also writes the three routes, ``--figures DIR`` the figures walk.png,
  walk_time.png and errors.png.
- ``field simulate-live`` lets the virtual receiver follow simulated walks with nothing but the map file and reports the
  errors of its live position; ``--csv PATH`` also writes the positions.

The work is done in ``lorasim.sites``, ``lorasim.routes``, ``lorasim.virtual_receiver`` and ``lorasim.field_steps``;
here are only the options and what is printed. A file of the receiver is never replaced (``lorasim.outputs``), except a
plan by a new plan, a map by a new map and a route by a new route.
"""
import json
import os
import sys
import time
from pathlib import PurePath

from lorasim import field_steps as steps
from lorasim._checks import check_count
from lorasim.arguments import UsageError, add_setting_options, argument_type, evaluate_settings, given_settings
from lorasim.device_map import outdated_warnings
from lorasim.export import save_live_csv, save_map_csv, save_walk_csv
from lorasim.options import parse_count, parse_number, parse_station
from lorasim.outputs import (
    EXISTING_FILE,
    EXISTING_FILES,
    check_output,
    check_output_file,
    real_path,
    refuse_existing,
    refuse_same_file,
    write_output,
)
from lorasim.reports import (
    format_device_map,
    format_live,
    format_plan,
    format_route,
    format_scan,
    format_virtual_scan,
    format_virtual_walk,
    format_walk,
    live_report,
    plan_report,
    route_report,
    scan_report,
    virtual_scan_report,
)
from lorasim.routes import MAX_POINTS, make_lines, make_route, read_route, save_route
from lorasim.simulation import MAX_PAYLOAD_BYTES, Settings
from lorasim.sites import (
    DEFAULT_FRAMES,
    DEFAULT_SPACING_M,
    MAX_FRAMES,
    MIN_PAYLOAD_BYTES,
    SITE_GROUPS,
    Site,
    save_plan,
    save_site,
)
from lorasim.virtual_receiver import save_scan, save_walk, simulate_live, simulate_scan

WORLD_GROUPS = ("Path loss", "Shadowing", "Multipath and frame noise")  # of the options, for the virtual receiver
WALK_HELP = {"frame_share": "share of the multipath power new in every frame of a scan, 0-1; no effect on a walk, "
                            "where all of it is new in every frame while the person moves"}

PROGRESS_S = 5.0  # between two lines about a long calculation


def add_field_parser(commands):
    field = commands.add_parser(
        "field", allow_abbrev=False, help="a real site: its plan, scan and map for the receiver, and walks",
        description="Work with a real site: describe it once, write the plan for the receiver, read the scan the "
                    "receiver recorded, compute its map, and read the walks recorded with it.")
    parts = field.add_subparsers(dest="field_command", metavar="COMMAND", required=True, title="commands")
    new = parts.add_parser(
        "new", allow_abbrev=False, help="write the site file: area, stations, radio and grid",
        description="Describe a site: its name, area, stations, radio, grid and frames per body direction. The other "
                    "field commands read this file.")
    new.add_argument("site", metavar="SITE.json", help="the site file to write; an existing file is refused")
    new.add_argument("--name", required=True, metavar="TEXT",
                     help="the name of the site, different for every site: 1 to 40 of the characters A-Z a-z 0-9 "
                          "space - _")
    add_setting_options(new, Settings(spacing_m=DEFAULT_SPACING_M), SITE_GROUPS, preset=False,
                        help_texts={"payload_bytes": f"payload in bytes, {MIN_PAYLOAD_BYTES}-{MAX_PAYLOAD_BYTES}; the "
                                                     f"radio frame needs {MIN_PAYLOAD_BYTES}"})
    new.add_argument("--frames-per-direction", type=argument_type(parse_count), default=DEFAULT_FRAMES, metavar="N",
                     help="frames of every station at a node in each of the 4 body directions, 1 to "
                          f"{MAX_FRAMES} (default: {DEFAULT_FRAMES})")
    plan = parts.add_parser(
        "plan", allow_abbrev=False, help="write the plan for the receiver: the nodes in walking order",
        description="Write the plan for the receiver: the site, the radio and the nodes in walking order.")
    plan.add_argument("site", metavar="SITE.json", help="the site file")
    plan.add_argument("--out", required=True, metavar="PATH",
                      help="write the plan to this CSV file (an existing file is overwritten, but not another one "
                           "of the receiver)")
    virtual = parts.add_parser(
        "simulate-scan", allow_abbrev=False, help="write the scan of a virtual receiver, for trials without hardware",
        description="Write the recording of a virtual receiver that measures every node of the plan in all 4 body "
                    "directions, in a simulated world. The area, the stations and the radio always come from the "
                    "site file, also with --preset. The same seed and options give the same scan.")
    virtual.add_argument("site", metavar="SITE.json", help="the site file")
    virtual.add_argument("--out", required=True, metavar="PATH",
                         help="write the scan to this CSV file; an existing file is refused, it could be a real scan")
    add_setting_options(virtual, groups=WORLD_GROUPS, fields=("seed", "body_loss_db"))
    route = parts.add_parser(
        "route", allow_abbrev=False, help="write a route for the receiver: the checkpoints of a walk",
        description="Write a route for the receiver: numbered checkpoints. The person walks straight from one to the "
                    "next and presses a button at each. Give the checkpoints one by one, or take the lines of a "
                    "refresh walk, which corrects the map.")
    route.add_argument("site", metavar="SITE.json", help="the site file")
    route.add_argument("--out", required=True, metavar="PATH",
                       help="write the route to this CSV file; an existing route is overwritten, any other existing "
                            "file is refused")
    way = route.add_mutually_exclusive_group(required=True)
    way.add_argument("--points", nargs="+", type=argument_type(_parse_point), metavar="X,Y",
                     help=f"the checkpoints in walking order, 2 to {MAX_POINTS} positions in m, at least 1 m apart")
    way.add_argument("--lines", type=argument_type(parse_number), metavar="GAP",
                     help="the ends of parallel lines over the whole area, at most GAP m apart")
    walk = parts.add_parser(
        "simulate-walk", allow_abbrev=False,
        help="write the recording of a virtual receiver on a walk, for trials without hardware",
        description="Write the recording of a virtual receiver that a person carries along a route in a simulated "
                    "world, pressing the button at every checkpoint. The area, the stations and the radio always come "
                    "from the site file, also with --preset. With the seed and the options of 'field simulate-scan' "
                    "the walk takes place in the world of that scan. A refresh walk needs --drift-sigma 0: nothing "
                    "has changed since it yet.")
    walk.add_argument("site", metavar="SITE.json", help="the site file")
    walk.add_argument("route", metavar="ROUTE.csv", help="the route, written by 'field route'")
    walk.add_argument("--out", required=True, metavar="PATH",
                      help="write the walk to this CSV file; an existing file is refused, it could be a real walk")
    walk.add_argument("--map", metavar="MAP.bin",
                      help="the map file the receiver uses for its live position (default: none, no live position)")
    walk.add_argument("--walk", type=argument_type(parse_count), default=1, metavar="N",
                      help="another number, from 1, gives another walk in the same world (default: 1)")
    add_setting_options(walk, groups=WORLD_GROUPS,
                        fields=("seed", "body_loss_db", "drift_sigma_db", "facing_spread_deg"), help_texts=WALK_HELP)
    scan = parts.add_parser(
        "scan", allow_abbrev=False, help="read the recordings of a scan and report what was measured",
        description="Read the recordings of a scan. A node and direction measured again, later in a file or in a "
                    "later file, replaces the earlier measurement. Broken lines and unfinished measurements are left "
                    "out and reported.")
    scan.add_argument("site", metavar="SITE.json", help="the site file")
    scan.add_argument("scans", nargs="+", metavar="SCAN.csv", help="the recordings, in the order they were made")
    scan.add_argument("--csv", metavar="PATH",
                      help="also write the fingerprint map to this CSV file (x_m, y_m, rssi_s1..s4, frames_s1..s4; "
                           f"{EXISTING_FILE})")
    scan.add_argument("--figures", metavar="DIR",
                      help="also write the figures rssi.png and coverage.png, one map per station, into this folder "
                           f"(created with any missing parent folders; {EXISTING_FILES})")
    device_map = parts.add_parser(
        "map", allow_abbrev=False, help="compute the map file for the receiver from a scan",
        description="Compute the map file for the receiver from the recordings of a scan: the expected RSSI of every "
                    "station anywhere in the area, how uncertain it is, and every other number the receiver needs to "
                    "show the position during a walk. The recordings are read as by 'field scan'. The recording of a "
                    "refresh walk corrects the map: it shows the receiver offset, the body loss and what has changed "
                    "at the site since the scan.")
    device_map.add_argument("site", metavar="SITE.json", help="the site file")
    device_map.add_argument("scans", nargs="+", metavar="SCAN.csv", help="the recordings, in the order they were made")
    device_map.add_argument("--out", required=True, metavar="PATH",
                            help="write the map to this file; an existing map file is overwritten, any other existing "
                                 "file is refused")
    device_map.add_argument("--refresh", action="append", metavar="WALK.csv",
                            help="correct the map with this recording of a walk along known lines, made shortly "
                                 "before the map is used (default: none)")
    device_map.add_argument("--figures", metavar="DIR",
                            help="also write the figures map_rssi.png and map_uncertainty.png, one map per station, "
                                 f"into this folder (created with any missing parent folders; {EXISTING_FILES})")
    recorded = parts.add_parser(
        "walk", allow_abbrev=False, help="read a recorded walk: its live and its corrected route, with their errors",
        description="Read the recording of a walk and compare two routes with the known one. The known route comes "
                    "from the button presses: straight and at even pace from one checkpoint to the next. The live "
                    "route is what the receiver showed. The corrected route is computed from the map file and the "
                    "frames of the whole walk alone, with later frames helping earlier positions. The errors leave out "
                    "the first minute, while the person is being found. Broken rows are left out and reported.")
    recorded.add_argument("site", metavar="SITE.json", help="the site file")
    recorded.add_argument("map", metavar="MAP.bin",
                          help="the map file for the corrected route, normally the one the receiver used")
    recorded.add_argument("walk", metavar="WALK.csv", help="the recording of the walk")
    recorded.add_argument("--csv", metavar="PATH",
                          help="also write the three routes to this CSV file, one row per update (time_s, known_x_m, "
                               "known_y_m, live_x_m, live_y_m, corrected_x_m, corrected_y_m; "
                               f"{EXISTING_FILE})")
    recorded.add_argument("--figures", metavar="DIR",
                          help="also write the figures walk.png, the three routes on the map, walk_time.png, their "
                               "positions over time, and errors.png, the errors over time, into this folder "
                               "(created with any missing parent folders; "
                               f"{EXISTING_FILES})")
    live = parts.add_parser(
        "simulate-live", allow_abbrev=False,
        help="follow simulated walks with a virtual receiver that knows only the map file",
        description="Follow simulated walks with a virtual receiver that knows nothing but the map file and the RSSI, "
                    "and report how far its live position is off. The area, the stations and the radio of the "
                    "simulated world always come from the site file, also with --preset. With the seed and the "
                    "options of 'field simulate-scan' the walks take place in the world of that scan. There is no "
                    "refresh walk.")
    live.add_argument("site", metavar="SITE.json", help="the site file")
    live.add_argument("map", metavar="MAP.bin", help="the map file, written by 'field map'")
    add_setting_options(live, groups=(*WORLD_GROUPS, "Real-world effects"),
                        fields=("seed", "drift_sigma_db", "facing_spread_deg", "track_walks", "track_minutes"),
                        help_texts=WALK_HELP)
    live.add_argument("--csv", metavar="PATH",
                      help="also write the true and the live position of every update to this CSV file (walk, time_s, "
                           f"true_x_m, true_y_m, live_x_m, live_y_m; {EXISTING_FILE})")
    for command in (new, plan, virtual, route, walk, scan, device_map, recorded, live):
        command.add_argument("--json", action="store_true", help="print one JSON object instead of text")


def run_field(args):
    """The text a ``field`` command prints."""
    run = {"new": _run_new, "plan": _run_plan, "simulate-scan": _run_simulate_scan, "route": _run_route,
           "simulate-walk": _run_simulate_walk, "scan": _run_scan, "map": _run_map,
           "walk": _run_walk, "simulate-live": _run_simulate_live}[args.field_command]
    return run(args)


def _run_new(args):
    refuse_existing(args.site, "site file")
    site = Site(args.name, Settings(**{"spacing_m": DEFAULT_SPACING_M, **given_settings(args)}),
                args.frames_per_direction)
    check_output_file(args.site, "site file")
    write_output(args.site, "site file", lambda: save_site(site, args.site))
    return _output(args, plan_report(site), format_plan, site)


def _run_plan(args):
    check_output(args.out, "plan", [args.site], replaces="plan")
    site = steps.open_site(args.site)
    write_output(args.out, "plan", lambda: save_plan(site, args.out))
    return _output(args, plan_report(site), format_plan, site)


def _run_simulate_scan(args):
    settings = evaluate_settings(args)
    refuse_existing(args.out, "scan")
    check_output_file(args.out, "scan")
    site = steps.open_site(args.site)
    rows = simulate_scan(site, settings, progress=_progress())
    write_output(args.out, "scan", lambda: save_scan(site, rows, args.out))
    return _output(args, virtual_scan_report(site, rows), format_virtual_scan, site)


def _run_route(args):
    steps.check_route_file(args.out, [args.site])
    site = steps.open_site(args.site)
    if args.points is not None:
        route = steps.or_refused(make_route, site, args.points)
    else:
        route = steps.or_refused(make_lines, site, args.lines)
    write_output(args.out, "route", lambda: save_route(site, route, args.out))
    return _output(args, route_report(site, route), format_route, site)


def _run_simulate_walk(args):
    settings = evaluate_settings(args)
    check_count(args.walk, "--walk", 1)
    refuse_existing(args.out, "walk")
    check_output_file(args.out, "walk")
    site = steps.open_site(args.site)
    route = steps.or_refused(read_route, args.route, site)
    device_map = None if args.map is None else steps.open_map(site, args.map)
    walk, report = steps.record_virtual_walk(site, route, settings, args.walk, device_map, args.map,
                                             progress=_progress())
    write_output(args.out, "walk", lambda: save_walk(site, walk, args.out))
    return _output(args, report, format_virtual_walk, site)


def _run_scan(args):
    inputs = [args.site, *args.scans]
    _check_results(args, steps.SCAN_FIGURES, inputs)
    site = steps.open_site(args.site)
    progress = _progress()
    scan = steps.open_scan(site, args.scans, progress=progress)
    if args.csv is not None:
        write_output(args.csv, "CSV file", lambda: save_map_csv(scan, args.csv))
    if args.figures is not None:
        steps.save_figures(args.figures, [(steps.SCAN_FIGURES, (site, scan))], progress=progress)
    return _output(args, scan_report(site, scan), format_scan, site)


def _run_map(args):
    walks = args.refresh or []
    if len(walks) > 1:
        raise UsageError(f"--refresh is given {len(walks)} times, but only one walk can correct the map")
    inputs, progress = [args.site, *args.scans, *walks], _progress()
    steps.check_map_file(args.out, inputs)
    if args.figures is not None:
        _check_figures(args.figures, steps.MAP_FIGURES, "--out", args.out, inputs)
    site = steps.open_site(args.site)
    scan = steps.open_scan(site, args.scans, progress=progress)
    walk = steps.open_refresh_walk(site, scan, walks[0], progress=progress) if walks else None
    made = steps.make_map(site, scan, walk, progress=progress)
    steps.save_map(made, args.out)
    if args.figures is not None:
        steps.save_figures(args.figures, [(steps.MAP_FIGURES, (site, scan, made.device_map))], progress=progress)
    return _output(args, made.report, format_device_map, site)


def _run_walk(args):
    _check_results(args, steps.WALK_FIGURES, [args.site, args.map, args.walk])
    site = steps.open_site(args.site)
    device_map, progress = steps.open_map(site, args.map), _progress()
    result, report = steps.work_out_routes(site, device_map, args.map, args.walk, progress=progress)
    if args.csv is not None:
        write_output(args.csv, "CSV file", lambda: save_walk_csv(result, args.csv))
    if args.figures is not None:
        steps.save_figures(args.figures, [(steps.WALK_FIGURES, (site, device_map, result))], progress=progress)
    return _output(args, report, lambda site, report: format_walk(site, report, result), site)


def _run_simulate_live(args):
    settings = evaluate_settings(args)
    if args.csv is not None:
        check_output(args.csv, "CSV file", [args.site, args.map])
    site = steps.open_site(args.site)
    device_map = steps.open_map(site, args.map)
    live = simulate_live(site, device_map, settings, _progress())
    steps.check_live(live.mean_live_m, args.map)
    if args.csv is not None:
        write_output(args.csv, "CSV file", lambda: save_live_csv(live, args.csv))
    return _output(args, live_report(site, device_map, live, outdated_warnings(site, device_map)), format_live, site)


def _parse_point(text):
    return parse_station(text, "a checkpoint")


def _progress():
    """What tells the user every few seconds, on stderr, how far a long calculation is."""
    shown = time.monotonic()

    def progress(text):
        nonlocal shown
        if time.monotonic() - shown >= PROGRESS_S:
            shown = time.monotonic()
            print(text, file=sys.stderr, flush=True)

    return progress


def _check_results(args, files, inputs):
    """Refuse, before anything is read, a ``--csv`` or a ``--figures`` that cannot be written."""
    if args.csv is not None:
        check_output(args.csv, "CSV file", inputs)
    if args.figures is not None:
        _check_figures(args.figures, files, "--csv", args.csv, inputs)


def _check_figures(folder, files, option, output, inputs):
    """Refuse a folder whose figures cannot be written or would replace another file, such as the ``output`` of this
    ``option`` (None without one)."""
    # The folder itself too, and those above it: where one does not exist yet, the other output would take its place.
    if output is not None:
        if real_path(output) in {real_path(os.path.join(folder, name)) for name in ("", *(name for name, _ in files))}:
            refuse_same_file("--figures", option, output)
        if PurePath(real_path(output)) in PurePath(real_path(folder)).parents:
            raise UsageError(f"{option} names {output!r}, a folder that --figures needs; give it another name")
    steps.check_figures(folder, files, inputs)


def _output(args, report, format_report, site):
    if args.json:
        return json.dumps(report, allow_nan=False)
    # The warnings name files, whose names the encoding of the output may lack.
    encoding = getattr(sys.stdout, "encoding", None) or "utf-8"
    return format_report(site, report).encode(encoding, "backslashreplace").decode(encoding)
