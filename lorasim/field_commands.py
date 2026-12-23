"""The terminal commands ``python -m lorasim field ...`` for a real site: its file, the plan and the scan.

- ``field new`` writes the site file: the area, the stations, the radio, the grid and the frames per direction.
- ``field plan`` writes the plan the receiver follows: the nodes in walking order.
- ``field simulate-scan`` writes the recording of a virtual receiver that follows the plan, for trials.
- ``field scan`` reads the recordings of a scan and reports what was measured, what is missing and what was left out;
  ``--csv PATH`` also writes the fingerprint map, ``--figures DIR`` the figures rssi.png and coverage.png.

The work is done in ``lorasim.sites``, ``lorasim.virtual_receiver`` and ``lorasim.recordings``.
"""
import json
import os
import sys
from pathlib import PurePath

from lorasim.arguments import UsageError, add_setting_options, argument_type, evaluate_settings, given_settings
from lorasim.export import save_map_csv
from lorasim.options import parse_count
from lorasim.outputs import check_output_file, check_output_folder, real_path, refuse_same_file, write_output
from lorasim.recordings import read_scan
from lorasim.reports import (
    format_plan,
    format_scan,
    format_virtual_scan,
    plan_report,
    scan_report,
    virtual_scan_report,
)
from lorasim.simulation import MAX_PAYLOAD_BYTES, Settings
from lorasim.sites import (
    DEFAULT_FRAMES,
    DEFAULT_SPACING_M,
    MAX_FRAMES,
    MIN_PAYLOAD_BYTES,
    SITE_GROUPS,
    Site,
    read_site,
    save_plan,
    save_site,
)
from lorasim.virtual_receiver import save_scan, simulate_scan

# Files written by 'field scan --figures DIR': name -> name of the figure function in lorasim.figures.
FIGURE_FILES = (("rssi.png", "figure_scan_rssi"), ("coverage.png", "figure_scan_coverage"))


def add_field_parser(commands):
    field = commands.add_parser(
        "field", allow_abbrev=False, help="a real site: its plan for the receiver and the scan it recorded",
        description="Work with a real site: describe it once, write the plan for the receiver and read the scan the "
                    "receiver recorded.")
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
                      help="write the plan to this CSV file (an existing file is overwritten)")
    virtual = parts.add_parser(
        "simulate-scan", allow_abbrev=False, help="write the scan of a virtual receiver, for trials without hardware",
        description="Write the recording of a virtual receiver that measures every node of the plan in all 4 body "
                    "directions, in a simulated world. The area, the stations and the radio always come from the "
                    "site file, also with --preset. The same seed and options give the same scan.")
    virtual.add_argument("site", metavar="SITE.json", help="the site file")
    virtual.add_argument("--out", required=True, metavar="PATH",
                         help="write the scan to this CSV file; an existing file is refused, it could be a real scan")
    add_setting_options(virtual, groups=("Path loss", "Shadowing", "Multipath and frame noise"),
                        fields=("seed", "body_loss_db"))
    scan = parts.add_parser(
        "scan", allow_abbrev=False, help="read the recordings of a scan and report what was measured",
        description="Read the recordings of a scan. A node and direction measured again, later in a file or in a "
                    "later file, replaces the earlier measurement. Broken lines and unfinished measurements are left "
                    "out and reported.")
    scan.add_argument("site", metavar="SITE.json", help="the site file")
    scan.add_argument("scans", nargs="+", metavar="SCAN.csv", help="the recordings, in the order they were made")
    scan.add_argument("--csv", metavar="PATH",
                      help="also write the fingerprint map to this CSV file (x_m, y_m, rssi_s1..s4, frames_s1..s4; "
                           "an existing file is overwritten)")
    scan.add_argument("--figures", metavar="DIR",
                      help="also write the figures rssi.png and coverage.png, one map per station, into this folder "
                           "(created with any missing parent folders; existing files are overwritten)")
    for command in (new, plan, virtual, scan):
        command.add_argument("--json", action="store_true", help="print one JSON object instead of text")


def run_field(args):
    """The text a ``field`` command prints."""
    run = {"new": _run_new, "plan": _run_plan, "simulate-scan": _run_simulate_scan,
           "scan": _run_scan}[args.field_command]
    return run(args)


def _run_new(args):
    _refuse_existing(args.site, "site file")
    site = Site(args.name, Settings(**{"spacing_m": DEFAULT_SPACING_M, **given_settings(args)}),
                args.frames_per_direction)
    check_output_file(args.site, "site file")
    write_output(args.site, "site file", lambda: save_site(site, args.site))
    return _output(args, plan_report(site), format_plan, site)


def _run_plan(args):
    _check_output(args.out, "plan", "--out", [args.site])
    site = _read(read_site, args.site)
    write_output(args.out, "plan", lambda: save_plan(site, args.out))
    return _output(args, plan_report(site), format_plan, site)


def _run_simulate_scan(args):
    settings = evaluate_settings(args)
    _refuse_existing(args.out, "scan")
    check_output_file(args.out, "scan")
    site = _read(read_site, args.site)
    rows = simulate_scan(site, settings)
    write_output(args.out, "scan", lambda: save_scan(site, rows, args.out))
    return _output(args, virtual_scan_report(site, rows), format_virtual_scan, site)


def _run_scan(args):
    inputs = [args.site, *args.scans]
    if args.csv is not None:
        _check_output(args.csv, "CSV file", "--csv", inputs)
    if args.figures is not None:
        _check_figures(args.figures, args.csv, inputs)
    site = _read(read_site, args.site)
    scan = _read(read_scan, site, args.scans)
    if args.csv is not None:
        write_output(args.csv, "CSV file", lambda: save_map_csv(scan, args.csv))
    if args.figures is not None:
        _save_figures(site, scan, args.figures)
    return _output(args, scan_report(site, scan), format_scan, site)


def _check_figures(folder, csv, inputs):
    """Refuse, before anything is read, a folder whose figures cannot be written or would replace another file."""
    check_output_folder(folder, "figures folder")
    paths = [os.path.join(folder, name) for name, _ in FIGURE_FILES]
    # The folder itself too, and those above it: where one does not exist yet, the CSV file would take its place.
    if csv is not None:
        if real_path(csv) in {real_path(path) for path in (folder, *paths)}:
            refuse_same_file("--figures", "--csv", csv)
        if PurePath(real_path(csv)) in PurePath(real_path(folder)).parents:
            raise UsageError(f"--csv names {csv!r}, a folder that --figures needs; give it another name")
    if os.path.isdir(folder):
        for path in paths:
            _check_output(path, "figure", "--figures", inputs)


def _save_figures(site, scan, folder):
    # Imported here so that the commands without figures do not load matplotlib.
    from lorasim import figures

    made = {name: getattr(figures, function)(site, scan) for name, function in FIGURE_FILES}
    write_output(folder, "figures folder", lambda: os.makedirs(folder, exist_ok=True))
    for name, figure in made.items():
        path = os.path.join(folder, name)
        write_output(path, "figure", lambda figure=figure, path=path: figures.save_figure(figure, path))


def _refuse_existing(path, what):
    if os.path.lexists(path):
        raise UsageError(f"cannot write the {what} {path!r}: it already exists")


def _check_output(path, what, option, inputs):
    """Refuse, before anything is read, an output that is one of the ``inputs`` or cannot be written."""
    for name in inputs:
        if real_path(path) == real_path(name) or (
                os.path.exists(path) and os.path.exists(name) and os.path.samefile(path, name)):
            raise UsageError(f"{option} names {path!r}, a file this command reads; give it another name")
    check_output_file(path, what)


def _read(function, *args):
    """``function(*args)``; its message names a file and stays as it is, unlike one about an option."""
    try:
        return function(*args)
    except ValueError as exc:
        raise UsageError(str(exc)) from None


def _output(args, report, format_report, site):
    if args.json:
        return json.dumps(report, allow_nan=False)
    # The warnings name files, whose names the encoding of the output may lack.
    encoding = getattr(sys.stdout, "encoding", None) or "utf-8"
    return format_report(site, report).encode(encoding, "backslashreplace").decode(encoding)
