"""Terminal commands of the ``lorasim`` model.

- ``python -m lorasim link`` computes one LoRa link.
- ``python -m lorasim evaluate`` runs ``simulate`` and prints the report; ``--csv PATH`` also writes the map,
  ``--figures DIR`` the figures map.png, rssi.png and errors.png.
- ``python -m lorasim sweep`` runs ``sweep`` over one parameter and prints a table of the mean and the
  90th-percentile error per value; ``--csv PATH`` and ``--png PATH`` also write the table and the figure.
- ``python -m lorasim compare`` runs ``compare``: the ideal model, each real-world effect that is on alone and all
  of them together, and prints a table of the errors and times; ``--csv PATH`` and ``--png PATH`` also write the
  table and the figure.
- ``python -m lorasim track`` runs ``track``: simulated walks located from their RSSI, and prints the errors of WkNN,
  of the position now and of the position after the delay; ``--csv PATH`` also writes every position, ``--png PATH``
  the map of the walk ``--walk N`` and ``--time-png PATH`` its x and y over time, with the path ``--highlight``.
- ``python -m lorasim defaults`` lists every setting with its default and its source.
- ``python -m lorasim window`` opens the desktop window with the settings of the same options as ``evaluate``;
  ``--screenshot PATH`` runs once, saves a picture of the window and exits. Only this command loads Qt.

Bad input prints a message starting with ``error:`` on stderr and exits with code 2.
"""
import argparse
import contextlib
import dataclasses
import json
import os
import sys

from lorasim import (
    compare,
    ground_values,
    noise_floor_dbm,
    save_compare_csv,
    save_map_csv,
    save_sweep_csv,
    save_track_csv,
    sensitivity_dbm,
    simulate,
    sweep,
    time_on_air_ms,
    track,
)
from lorasim.arguments import Parser, UsageError, add_setting_options, argument_type, evaluate_settings, fail
from lorasim.comparison import EFFECTS
from lorasim.options import SETTING_OPTIONS, name_settings, parse_count, parse_number, parse_payload
from lorasim.propagation import GROUND_WATER, MODELS, path_loss_db
from lorasim.radio import BANDWIDTHS_KHZ, SPREADING_FACTORS, SUB_BANDS, channel_frequency_mhz
from lorasim.reports import MODEL_ERRORS, evaluate_report, format_evaluate, os_error_text, refresh_text
from lorasim.simulation import DEFAULT_SOURCES, Settings
from lorasim.sweeps import DEFAULT_REPEATS, SWEEP_PARAMETERS
from lorasim.tracking import SKIPPED_S, TRACK_PATHS
from lorasim.walks import check_walks

# Files written by 'evaluate --figures DIR': name -> name of the figure function in lorasim.figures.
FIGURE_FILES = (("map.png", "figure_map"), ("rssi.png", "figure_rssi"), ("errors.png", "figure_errors"))

_number = argument_type(parse_number)
_integer = argument_type(parse_count)
_payload = argument_type(parse_payload)


def _positive(text):
    value = _number(text)
    if value <= 0:
        raise argparse.ArgumentTypeError(f"must be greater than 0, got {text!r}")
    return value


def _not_negative(text):
    value = _number(text)
    if value < 0:
        raise argparse.ArgumentTypeError(f"must not be negative, got {text!r}")
    return value


def build_parser():
    parser = Parser(prog="python -m lorasim", allow_abbrev=False,
                    description="LoRa 868 MHz RSSI fingerprinting simulator.")
    commands = parser.add_subparsers(dest="command", metavar="COMMAND", required=True, title="commands")
    link = commands.add_parser(
        "link", allow_abbrev=False, help="compute one link: time on air, noise floor, sensitivity, path loss",
        description="Compute one link: frequency, time on air, noise floor, sensitivity, ground values "
                    "and path loss at one or more distances.")
    link.add_argument("--sf", type=int, choices=SPREADING_FACTORS, default=7, metavar="{7..12}",
                      help="spreading factor (default: 7)")
    link.add_argument("--bw", type=int, choices=BANDWIDTHS_KHZ, default=125,
                      help="bandwidth in kHz (default: 125)")
    link.add_argument("--sub-band", choices=tuple(SUB_BANDS), default="868.0-868.6",
                      help="sub-band in MHz (default: 868.0-868.6; channel 868.1 MHz, or the band centre "
                           "for wider channels; 869.4-869.65: 869.525 MHz)")
    link.add_argument("--nf", type=_not_negative, default=6.0, help="receiver noise figure in dB (default: 6)")
    link.add_argument("--payload", type=_payload, default=10, help="payload in bytes, 0-255 (default: 10)")
    link.add_argument("--model", choices=MODELS, default="two-ray", help="path loss model (default: two-ray)")
    link.add_argument("--ground", choices=tuple(GROUND_WATER), default="moist",
                      help="silty loam water content: dry (7 %%), moist (30 %%), wet (50 %%); default: moist")
    link.add_argument("--h-station", type=_positive, default=2.0, help="station antenna height in m (default: 2)")
    link.add_argument("--h-receiver", type=_positive, default=1.2,
                      help="receiver antenna height in m (default: 1.2)")
    link.add_argument("--d0", type=_positive, help="log-distance only: reference distance in m (default: 1)")
    link.add_argument("--pl0", type=_number,
                      help="log-distance only: loss at d0 in dB (default: free-space loss at d0, i.e. at 1 m)")
    link.add_argument("--n", type=_number, help="log-distance only: path loss exponent (default: 2)")
    link.add_argument("--distance", type=_not_negative, nargs="+", default=[100.0], metavar="M",
                      help="one or more horizontal distances in m (default: 100); free-space and log-distance "
                           "use the 3-D distance between the antennas, two-ray the horizontal distance and heights; "
                           "every model uses a direct 3-D distance of at least 0.1 m")
    link.add_argument("--json", action="store_true", help="print one JSON object instead of text")
    _add_evaluate_parser(commands)
    _add_sweep_parser(commands)
    _add_compare_parser(commands)
    _add_track_parser(commands)
    _add_window_parser(commands)
    defaults = commands.add_parser(
        "defaults", allow_abbrev=False, help="list every setting with its default and its source",
        description="List every setting of 'evaluate' with its default (preset open-two-ray) and its source: "
                    "a reference, or an assumption with the reason for the value.")
    defaults.add_argument("--json", action="store_true",
                          help='print one JSON object {"field": {"value": ..., "source": ...}} instead of a table')
    return parser


def _add_evaluate_parser(commands):
    evaluate = commands.add_parser(
        "evaluate", allow_abbrev=False, help="run the simulation and print the localization error and timing",
        description="Scan the grid, localize random test points and report the error and the timing. Every "
                    "option sets one setting; an option given with --preset overrides the preset. Defaults: "
                    "see 'python -m lorasim defaults'.")
    add_setting_options(evaluate)
    evaluate.add_argument("--csv", metavar="PATH",
                          help="also write the fingerprint map to this CSV file (x_m, y_m, rssi_s1..s4, "
                               "frames_s1..s4; an existing file is overwritten)")
    evaluate.add_argument("--figures", metavar="DIR",
                          help="also write the figures map.png, rssi.png and errors.png into this folder "
                               "(created with any missing parent folders; existing files are overwritten)")
    evaluate.add_argument("--json", action="store_true", help="print one JSON object instead of text")


def _add_sweep_parser(commands):
    names = ", ".join(SWEEP_PARAMETERS)
    defaults = "; ".join(f"{name}: {' '.join(f'{v:g}' for v in values)}" for name, values in SWEEP_PARAMETERS.items())
    sweep_parser = commands.add_parser(
        "sweep", allow_abbrev=False, help="run the simulation over the values of one parameter",
        description="Run the simulation for every value of one parameter with the same seeds and report, per "
                    "value, the mean over the seeds of the mean error and of the 90th-percentile error. The "
                    "setting options and --preset give the base settings, as for 'evaluate'. zone_m sets the "
                    "longer side of the area and scales the area, the grid spacing and given stations together.")
    sweep_parser.add_argument("--param", required=True, choices=tuple(SWEEP_PARAMETERS), metavar="NAME",
                              help=f"the parameter to sweep: {names}")
    sweep_parser.add_argument("--values", type=_number, nargs="+", metavar="V",
                              help=f"the values of the parameter (default: {defaults})")
    sweep_parser.add_argument("--repeats", type=_integer, default=DEFAULT_REPEATS, metavar="N",
                              help=f"seeds per value: seed .. seed + N - 1 (default: {DEFAULT_REPEATS})")
    add_setting_options(sweep_parser)
    sweep_parser.add_argument("--csv", metavar="PATH",
                              help="also write the table to this CSV file (value, mean_error_m, p90_error_m; "
                                   "an existing file is overwritten)")
    sweep_parser.add_argument("--png", metavar="PATH",
                              help="also write the sweep figure to this PNG file (an existing file is overwritten)")
    sweep_parser.add_argument("--json", action="store_true", help="print one JSON object instead of the table")


def _add_compare_parser(commands):
    effects = "; ".join(f"{label}: {', '.join(fields)}" for label, fields in EFFECTS.items())
    compare_parser = commands.add_parser(
        "compare", allow_abbrev=False, help="compare the ideal model with the real-world effects that are on",
        description="Run the ideal model (every real-world effect off), each effect that is on by itself and all "
                    "of them together, with the same seeds, and report per row the mean over the seeds of the "
                    "errors, the frame loss, the scan time and the localizations per hour. The setting options "
                    "and --preset give the settings, as for 'evaluate'; at least one effect must be on, e.g. "
                    f"--preset realistic. Effects and their settings: {effects}.")
    compare_parser.add_argument("--repeats", type=_integer, default=DEFAULT_REPEATS, metavar="N",
                                help=f"seeds per row: seed .. seed + N - 1 (default: {DEFAULT_REPEATS})")
    add_setting_options(compare_parser)
    compare_parser.add_argument("--csv", metavar="PATH",
                                help="also write the table to this CSV file (label, mean_error_m, median_error_m, "
                                     "p90_error_m, frame_loss_percent, scan_time_h, localizations_per_hour; an "
                                     "existing file is overwritten)")
    compare_parser.add_argument("--png", metavar="PATH",
                                help="also write the comparison figure to this PNG file (an existing file is "
                                     "overwritten)")
    compare_parser.add_argument("--json", action="store_true", help="print one JSON object instead of the table")


def _add_track_parser(commands):
    track_parser = commands.add_parser(
        "track", allow_abbrev=False, help="follow simulated walking people by their RSSI",
        description="Simulate people walking about the area, locate them from the RSSI of consecutive updates, and "
                    "report the mean and the 90th percentile of the errors: of every update located alone (WkNN), of "
                    "the position known at once (now), and of the position corrected with the measurements of the "
                    "following seconds (after the delay, --track-delay). The setting options and --preset give the "
                    "settings, as for 'evaluate'. A longer or a more frequent recording (--track-walks, "
                    "--track-minutes, sub-band 869.4-869.65) takes longer.")
    add_setting_options(track_parser)
    track_parser.add_argument("--csv", metavar="PATH",
                              help="also write every position to this CSV file (walk, time_s, and x and y of the true "
                                   "position, now, later and wknn; an existing file is overwritten)")
    track_parser.add_argument("--png", metavar="PATH",
                              help="also write the map of one walk to this PNG file: the true path and both results, "
                                   "each from its start to its stop (an existing file is overwritten)")
    track_parser.add_argument("--time-png", metavar="PATH",
                              help="also write x and y of the same walk over time to this PNG file (an existing file "
                                   "is overwritten)")
    track_parser.add_argument("--walk", type=_integer, default=1, metavar="N",
                              help="the walk drawn in both figures, from 1 (default: 1)")
    track_parser.add_argument("--highlight", choices=TRACK_PATHS,
                              help="the path that stands out in both figures: the true path, the position now or the "
                                   "one after the delay (later); the others are drawn pale (default: all alike)")
    track_parser.add_argument("--json", action="store_true", help="print one JSON object instead of the table")


def _add_window_parser(commands):
    window = commands.add_parser(
        "window", allow_abbrev=False, help="open the desktop window, with the setting options of evaluate",
        description="Open the simulator's window (parameter panel, tabs Map, RSSI / coverage, Error, Sweeps, "
                    "Compare and Tracking) with the settings of the options, as for 'evaluate'. The command ends when "
                    "the window is closed. Start: .venv/Scripts/python -m lorasim window")
    add_setting_options(window)
    window.add_argument("--screenshot", metavar="PATH",
                        help="run the simulation once, save a PNG picture of the window (Map tab) to this file and "
                             "exit without waiting; works without a screen with QT_QPA_PLATFORM=offscreen "
                             "(an existing file is overwritten)")


def defaults_table():
    """Every field of ``Settings`` with its default and its source, in field order."""
    base = Settings()
    return {f.name: {"value": getattr(base, f.name), "source": DEFAULT_SOURCES[f.name]}
            for f in dataclasses.fields(Settings)}


def format_defaults(table):
    """The defaults as a readable table: setting, default, source."""
    rows = [(name, "corners" if name == "stations" and entry["value"] is None
             else "free-space loss at d0" if entry["value"] is None else str(entry["value"]), entry["source"])
            for name, entry in table.items()]
    width_name = max(len("setting"), *(len(row[0]) for row in rows))
    width_value = max(len("default"), *(len(row[1]) for row in rows))
    lines = [f"{'setting':<{width_name}}  {'default':<{width_value}}  source",
             f"{'-' * width_name}  {'-' * width_value}  ------"]
    lines += [f"{name:<{width_name}}  {value:<{width_value}}  {source}" for name, value, source in rows]
    return "\n".join(lines)


def compute_link(args):
    """Values of one link as a dict with the JSON keys of the terminal command."""
    if args.model != "log-distance":
        given = [name for name in ("d0", "pl0", "n") if getattr(args, name) is not None]
        if given:
            options = ", ".join(f"--{name}" for name in given)
            verb = "applies" if len(given) == 1 else "apply"
            raise UsageError(f"{options} {verb} only to --model log-distance")
    freq = channel_frequency_mhz(args.sub_band, args.bw)
    water = GROUND_WATER[args.ground]
    eps_real, eps_imag, sigma = ground_values(freq, water)
    distances = [float(d) for d in args.distance]
    losses = path_loss_db(args.model, distances, args.h_station, args.h_receiver, freq, args.ground,
                          d0_m=1.0 if args.d0 is None else args.d0, pl0_db=args.pl0,
                          n=2.0 if args.n is None else args.n)

    return {
        "frequency_mhz": freq,
        "time_on_air_ms": time_on_air_ms(args.sf, args.bw, args.payload),
        "noise_floor_dbm": noise_floor_dbm(args.bw, args.nf),
        "sensitivity_dbm": sensitivity_dbm(args.sf, args.bw, args.nf),
        "ground": {"eps_real": eps_real, "eps_imag": eps_imag, "sigma_s_per_m": sigma},
        "distances_m": distances,
        "path_loss_db": [float(loss) for loss in losses],
    }


def format_text(args, result):
    """Readable text with units for the values of :func:`compute_link`."""
    ground = result["ground"]
    model = {"two-ray": "two-ray over flat ground (horizontal distance, heights "
                        f"{args.h_station:g} m and {args.h_receiver:g} m)",
             "free-space": "free space, ITU-R P.525 (3-D distance between the antennas)",
             "log-distance": "log-distance, never below free space (3-D distance between the antennas)"}[args.model]
    lines = [
        f"Frequency:      {result['frequency_mhz']:.3f} MHz (sub-band {args.sub_band} MHz, bandwidth {args.bw} kHz)",
        f"Time on air:    {result['time_on_air_ms']:.3f} ms (SF{args.sf}, {args.payload}-byte payload, CR 4/5)",
        f"Noise floor:    {result['noise_floor_dbm']:.2f} dBm (noise figure {args.nf:g} dB)",
        f"Sensitivity:    {result['sensitivity_dbm']:.2f} dBm",
        f"Ground:         silty loam, {args.ground} ({GROUND_WATER[args.ground]:.0%} water): "
        f"eps' {ground['eps_real']:.3f}, eps'' {ground['eps_imag']:.3f}, sigma {ground['sigma_s_per_m']:.4f} S/m",
        f"Path loss:      {model}",
    ]
    for distance, loss in zip(result["distances_m"], result["path_loss_db"], strict=True):
        lines.append(f"  {distance:10.1f} m   {loss:7.2f} dB")
    return "\n".join(lines)


def _check_output_file(path, what):
    """Refuse, before a long run, a file that cannot be written: an empty path, a folder, a file in a missing folder,
    or one the system does not let the program open for writing. An existing file keeps its content."""
    if not path:
        raise UsageError(f"cannot write the {what} {path!r}: the path is empty")
    folder = os.path.dirname(os.path.abspath(path))
    if os.path.isdir(path):
        raise UsageError(f"cannot write the {what} {path!r}: it is a folder")
    if not os.path.isdir(folder):
        raise UsageError(f"cannot write the {what} {path!r}: the folder '{folder}' does not exist")
    existed = os.path.exists(path)
    _write(path, what, lambda: open(path, "ab").close())
    if not existed:
        with contextlib.suppress(OSError):
            os.remove(path)


def _check_output_folder(path, what):
    """Refuse, before a long run, an empty folder path or one whose nearest existing part is not a folder."""
    if not path:
        raise UsageError(f"cannot create the {what} {path!r}: the path is empty")
    current = os.path.abspath(path)
    while not os.path.exists(current) and os.path.dirname(current) != current:
        current = os.path.dirname(current)
    if not os.path.isdir(current):
        raise UsageError(f"cannot create the {what} {path!r}: '{current}' is not a folder")


def _write(path, what, write):
    """Call ``write()``; an OSError becomes a UsageError naming the file, in English (``os_error_text``)."""
    try:
        write()
    except OSError as exc:
        raise UsageError(f"cannot write the {what} {path!r}: {os_error_text(exc)}") from None


def _save_figures(result, folder):
    # Imported here so that the commands without figures do not load matplotlib.
    from lorasim import figures

    _write(folder, "figures folder", lambda: os.makedirs(folder, exist_ok=True))
    for name, function in FIGURE_FILES:
        path = os.path.join(folder, name)
        figure = getattr(figures, function)(result)
        _write(path, "figure", lambda figure=figure, path=path: figures.save_figure(figure, path))


def _real_path(path):
    """One text for every way to write the path of a file."""
    return os.path.normcase(os.path.realpath(path))


def _refuse_same_file(first, second, path):
    raise UsageError(f"{first} and {second} name the same file {path!r}; give each its own")


def _check_table_outputs(args):
    """The checks of --csv, --png and --time-png before a long run, shared by 'sweep', 'compare' and 'track': every
    file can be written, and no two are the same one, however their paths are written."""
    options = {}  # the real path of an output -> its option
    for option, what in (("--csv", "CSV file"), ("--png", "PNG file"), ("--time-png", "PNG file")):
        path = getattr(args, option[2:].replace("-", "_"), None)  # only 'track' has --time-png
        if path is None:
            continue
        _check_output_file(path, what)
        first = options.setdefault(_real_path(path), option)
        if first != option:
            _refuse_same_file(first, option, path)


def _save_table_outputs(args, save_csv, make_figure):
    """Write the files of --csv, with ``save_csv(path)``, and --png, with the figure ``make_figure(figures)``."""
    if args.csv is not None:
        _write(args.csv, "CSV file", lambda: save_csv(args.csv))
    if args.png is not None:
        _save_png(args.png, make_figure)


def _save_png(path, make_figure):
    """Write the figure ``make_figure(figures)`` to ``path``."""
    # Imported here so that the commands without figures do not load matplotlib.
    from lorasim import figures

    _write(path, "PNG file", lambda: figures.save_figure(make_figure(figures), path))


def _table_lines(headers, rows, first="<"):
    """The lines of a text table: header, rule and rows; numbers right-aligned, the first column by ``first``."""
    widths = [max(len(text) for text in column) for column in zip(headers, *rows, strict=True)]

    def line(texts):
        return "  ".join(f"{text:{first if i == 0 else '>'}{width}}"
                         for i, (text, width) in enumerate(zip(texts, widths, strict=True)))

    return [line(headers), "  ".join("-" * width for width in widths), *(line(row) for row in rows)]


def _run_evaluate(args):
    settings = evaluate_settings(args)
    if args.csv is not None:
        _check_output_file(args.csv, "CSV file")
    if args.figures is not None:
        _check_output_folder(args.figures, "figures folder")
        # The folder itself too: where it does not exist yet, the CSV file would take its place.
        taken = {_real_path(os.path.join(args.figures, name)) for name in ("", *(name for name, _ in FIGURE_FILES))}
        if args.csv is not None and _real_path(args.csv) in taken:
            _refuse_same_file("--figures", "--csv", args.csv)
    result = simulate(settings)
    if args.csv is not None:
        _write(args.csv, "CSV file", lambda: save_map_csv(result, args.csv))
    if args.figures is not None:
        _save_figures(result, args.figures)
    report = evaluate_report(settings, result)
    return json.dumps(report, allow_nan=False) if args.json else format_evaluate(settings, report)


def sweep_report(result):
    """Values of a sweep as a dict with the JSON keys of ``sweep``, not rounded."""
    return {
        "parameter": result.parameter,
        "values": list(result.values),
        "seeds": list(result.seeds),
        "mean_error_m": list(result.mean_error_m),
        "p90_error_m": list(result.p90_error_m),
    }


def format_sweep(report):
    """The sweep as a table: one row per value with the mean and the 90th-percentile error in m."""
    seeds = report["seeds"]
    seed_text = f"seed {seeds[0]}" if len(seeds) == 1 else f"seeds {seeds[0]}-{seeds[-1]}"
    headers = (report["parameter"], "mean error (m)", "90th percentile (m)")
    rows = [(f"{value:g}", f"{mean:.2f}", f"{p90:.2f}")
            for value, mean, p90 in zip(report["values"], report["mean_error_m"], report["p90_error_m"],
                                        strict=True)]
    return "\n".join([f"Sweep of {report['parameter']}: each row is the mean over {seed_text}",
                      *_table_lines(headers, rows, first=">")])


def _run_sweep(args):
    settings = evaluate_settings(args)
    if args.repeats < 1:
        raise UsageError(f"--repeats must be at least 1, got {args.repeats}")
    _check_table_outputs(args)
    if isinstance(settings.seed, bool) or not isinstance(settings.seed, int):
        raise UsageError(f"the seed must be a whole number, got {settings.seed!r}")
    seeds = [settings.seed + i for i in range(args.repeats)]
    # Always lists: sweep() refuses a single number for values or seeds.
    values = None if args.values is None else list(args.values)
    result = sweep(settings, args.param, values=values, seeds=seeds)
    _save_table_outputs(args, lambda path: save_sweep_csv(result, path), lambda figures: figures.figure_sweep(result))
    report = sweep_report(result)
    return json.dumps(report, allow_nan=False) if args.json else format_sweep(report)


def compare_report(result):
    """Values of a comparison as a dict with the JSON keys of ``compare``, not rounded."""
    return {
        "labels": list(result.labels),
        "seeds": list(result.seeds),
        "mean_error_m": list(result.mean_error_m),
        "median_error_m": list(result.median_error_m),
        "p90_error_m": list(result.p90_error_m),
        "frame_loss_percent": list(result.frame_loss_percent),
        "scan_time_h": [scan_s / 3600.0 for scan_s in result.scan_time_s],
        "localizations_per_hour": list(result.localizations_per_hour),
    }


def format_compare(report):
    """The comparison as a table: one row per label with the errors in m, the frame loss and the times."""
    seeds = report["seeds"]
    seed_text = f"seed {seeds[0]}" if len(seeds) == 1 else f"seeds {seeds[0]}-{seeds[-1]}"
    headers = ("row", "mean error (m)", "median (m)", "90th percentile (m)", "frame loss (%)", "scan time (h)",
               "localizations per hour")
    rows = [(label, f"{mean:.2f}", f"{median:.2f}", f"{p90:.2f}", f"{loss:.3f}", f"{scan_h:.2f}", f"{per_hour:.1f}")
            for label, mean, median, p90, loss, scan_h, per_hour in zip(
                report["labels"], report["mean_error_m"], report["median_error_m"], report["p90_error_m"],
                report["frame_loss_percent"], report["scan_time_h"], report["localizations_per_hour"],
                strict=True)]
    return "\n".join([f"Comparison of the real-world effects: each row is the mean over {seed_text}",
                      *_table_lines(headers, rows)])


def _run_compare(args):
    settings = evaluate_settings(args)
    if args.repeats < 1:
        raise UsageError(f"--repeats must be at least 1, got {args.repeats}")
    _check_table_outputs(args)
    if isinstance(settings.seed, bool) or not isinstance(settings.seed, int):
        raise UsageError(f"the seed must be a whole number, got {settings.seed!r}")
    result = compare(settings, seeds=[settings.seed + i for i in range(args.repeats)])
    _save_table_outputs(args, lambda path: save_compare_csv(result, path),
                        lambda figures: figures.figure_compare(result))
    report = compare_report(result)
    return json.dumps(report, allow_nan=False) if args.json else format_compare(report)


def track_report(result):
    """Values of a tracking run as a dict with the JSON keys of ``track``, not rounded."""
    walks, updates = result.true_x.shape
    return {
        "seed": result.seed,
        "walks": walks,
        "updates": updates,
        "interval_s": result.interval_s,
        "delay_s": result.delay_s,
        "refresh_min": result.refresh_time_s / 60.0,
        "offset_db": result.offset_db,
        "body_loss_db": result.body_loss_db,
        "mean_wknn_m": result.mean_wknn_m,
        "p90_wknn_m": result.p90_wknn_m,
        "mean_now_m": result.mean_now_m,
        "p90_now_m": result.p90_now_m,
        "mean_later_m": result.mean_later_m,
        "p90_later_m": result.p90_later_m,
    }


def format_track(report):
    """The tracking run as text: the walks, the refresh walk, a table of the errors in m and what its rows mean."""
    walks, updates, interval_s, delay = (report[key] for key in ("walks", "updates", "interval_s", "delay_s"))
    after = f"after {delay:g} s"
    refresh = refresh_text(report["refresh_min"], report["offset_db"], report["body_loss_db"])
    rows = [(label, f"{report[f'mean_{name}_m']:.2f}", f"{report[f'p90_{name}_m']:.2f}")
            for label, name in (("WkNN", "wknn"), ("now", "now"), (after, "later"))]
    lines = ["Tracking of simulated walks: the terrain, the walks and the RSSI are simulated, not measured",
             f"Walks:         {walks} of {updates * interval_s / 60:.1f} min, "
             f"{updates} update{'s' if updates != 1 else ''} each, one every {interval_s:.2f} s, seed {report['seed']}",
             f"Refresh walk:  {refresh}",
             "",
             *_table_lines(("position", "mean error (m)", "90th percentile (m)"), rows),
             "",
             "WkNN: every update located alone.",
             "now: the position at the moment of the update, from the measurements up to then."]
    if delay > 0:
        lines.append(f"{after}: the position at the same moment, corrected with the measurements of the next "
                     f"{delay:g} s.")
    else:
        lines.append(f"{after}: the same as now, because the delay is 0.")
    if (updates - 0.5) * interval_s >= SKIPPED_S:
        lines.append(f"The errors leave out the first {SKIPPED_S:g} s of every walk, while the person is being found.")
    return "\n".join(lines)


def _run_track(args):
    settings = evaluate_settings(args)
    check_walks(settings)  # before --walk, which depends on the number of walks
    if not 1 <= args.walk <= settings.track_walks:
        raise UsageError(f"--walk must be from 1 to the number of walks ({settings.track_walks}), got {args.walk}")
    _check_table_outputs(args)
    result = track(settings)
    _save_table_outputs(args, lambda path: save_track_csv(result, path),
                        lambda figures: figures.figure_track(result, args.walk - 1, args.highlight))
    if args.time_png is not None:
        _save_png(args.time_png, lambda figures: figures.figure_track_time(result, args.walk - 1, args.highlight))
    report = track_report(result)
    return json.dumps(report, allow_nan=False) if args.json else format_track(report)


def _run_window(args):
    evaluate_settings(args)  # refused options before Qt starts
    if args.screenshot is not None:
        _check_output_file(args.screenshot, "screenshot")
    # Imported here so that the other commands do not load Qt.
    from lorasim.window import open_window

    return open_window(args, args.screenshot)


def _run_link(args):
    result = compute_link(args)
    return json.dumps(result) if args.json else format_text(args, result)


def _run_defaults(args):
    table = defaults_table()
    return json.dumps(table) if args.json else format_defaults(table)


def main(argv=None):
    args = build_parser().parse_args(argv)
    run = {"link": _run_link, "evaluate": _run_evaluate, "sweep": _run_sweep,
           "compare": _run_compare, "track": _run_track, "defaults": _run_defaults, "window": _run_window}[args.command]
    try:
        output = run(args)
    except UsageError as exc:
        fail(str(exc))
    except MODEL_ERRORS as exc:
        # The parameter of a sweep keeps its name: that is what --param was given.
        names = {row.field: row.option for row in SETTING_OPTIONS if row.field != getattr(args, "param", None)}
        fail(name_settings(str(exc), names) or type(exc).__name__)
    except OSError as exc:
        # Any other OSError (the write paths go through _write), still without the system's localized text.
        fail(os_error_text(exc))
    if args.command == "window":
        return output  # the exit code of the window; it prints nothing
    print(output)
    return 0


if __name__ == "__main__":
    sys.exit(main())
