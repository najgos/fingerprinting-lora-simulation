"""The steps at a real site that the terminal commands ``field ...`` and the window share: reading the files, making the
map, working out the routes of a walk, and writing the results, with their refusals and warnings.

No user interface here, and no order either: every step takes what the earlier ones returned, so the terminal does them
all in one command and the window one by one. A step that is refused raises :class:`~lorasim.arguments.UsageError`; its
text names the file and must stay as it is, unlike a ValueError about a setting, whose name the terminal replaces by
its option and the window by its label.

``stop`` (optional) is a callable without arguments that is asked several times a second; when it returns True,
:class:`~lorasim.sweeps.Cancelled` is raised. ``progress`` (optional) is called as often with a text that says
how far the step is; whoever gets it chooses how often to show one.

No step writes but those called ``save_...``, so after a refusal or a stop nothing has changed. What they write is
checked before the work by the ``check_...`` of the same file.
"""
import io
import os
from typing import NamedTuple

import numpy as np

from lorasim.arguments import UsageError
from lorasim.corrected_route import WalkResult, correct_route
from lorasim.device_map import (
    DeviceMap,
    make_device_map,
    map_warnings,
    outdated_warnings,
    parse_device_map,
    read_device_map,
    refresh_walk,
)
from lorasim.outputs import check_output, check_output_folder, device_kind, replace_file, write_output
from lorasim.recordings import read_scan
from lorasim.reports import MODEL_ERRORS, device_map_report, virtual_walk_report, walk_report
from lorasim.sites import read_site
from lorasim.sweeps import stop_point
from lorasim.virtual_receiver import RecordedWalk, live_positions, simulate_walk
from lorasim.walk_recordings import read_walk

# The pictures of a site, a scan, a map and a walk: name of the file -> name of the function in lorasim.site_figures.
SITE_FIGURES = (("site.png", "figure_site"),)
SCAN_FIGURES = (("rssi.png", "figure_scan_rssi"), ("coverage.png", "figure_scan_coverage"))
MAP_FIGURES = (("map_rssi.png", "figure_device_map_rssi"), ("map_uncertainty.png", "figure_device_map_uncertainty"))
WALK_FIGURES = (("walk.png", "figure_walk"), ("walk_time.png", "figure_walk_time"),
                ("errors.png", "figure_walk_errors"))


class MadeMap(NamedTuple):
    """Result of :func:`make_map`."""

    raw: bytes  # of the map file
    device_map: DeviceMap  # what it says
    report: dict  # for ``lorasim.reports.format_device_map``


class WalkRoutes(NamedTuple):
    """Result of :func:`work_out_routes`."""

    result: WalkResult
    report: dict  # for ``lorasim.reports.format_walk``


class VirtualWalk(NamedTuple):
    """Result of :func:`record_virtual_walk`."""

    walk: RecordedWalk
    report: dict  # for ``lorasim.reports.format_virtual_walk``


# --- reading ---------------------------------------------------------------------------------------------------------

def or_refused(function, *args, **options):
    """``function(...)``; a ValueError, whose message is about a file or a route, becomes a UsageError."""
    try:
        return function(*args, **options)
    except ValueError as exc:
        raise UsageError(str(exc)) from None


def open_site(path):
    """The :class:`~lorasim.sites.Site` in the site file."""
    return or_refused(read_site, path)


def open_scan(site, paths, stop=None, progress=None):
    """The :class:`~lorasim.recordings.Scan` in the recordings at ``paths``."""
    return or_refused(read_scan, site, paths, stop=stop, progress=progress)


def open_refresh_walk(site, scan, path, stop=None, progress=None):
    """The :class:`~lorasim.walk_recordings.Walk` in the recording of a refresh walk; one with too few updates to
    correct the map of this ``scan`` is refused at once."""
    walk = or_refused(read_walk, path, site, stop=stop, progress=progress)
    refresh_updates(scan, walk)
    return walk


def open_map(site, path):
    """The :class:`~lorasim.device_map.DeviceMap` in the map file."""
    return or_refused(read_device_map, path, site)


# --- the map ---------------------------------------------------------------------------------------------------------

def refresh_updates(scan, walk):
    """The :class:`~lorasim.device_map.RefreshWalk`, the updates of a ``walk`` that correct the map of the ``scan``."""
    try:
        return refresh_walk(scan, walk)
    except MODEL_ERRORS as exc:
        raise _no_map(scan, walk, exc) from None


def make_map(site, scan, walk=None, stop=None, progress=None):
    """The :class:`MadeMap` of a ``scan``, corrected by the refresh ``walk`` (:func:`open_refresh_walk`) if one is
    given."""
    refresh = None if walk is None else refresh_updates(scan, walk)
    try:
        raw = make_device_map(site, scan, refresh, stop, None if progress is None else lambda done: progress(
            f"making the map: {done} steps done"))
    except MODEL_ERRORS as exc:
        raise _no_map(scan, walk, exc) from None
    device_map = parse_device_map(raw)
    updates, warnings = None, map_warnings(scan)
    if walk is not None:
        # The names of the files tell the scan and the walk apart.
        updates, warnings = len(refresh.rssi), [*walk.warnings_beside(scan.paths), *warnings]
    warnings = [*scan.warnings_beside([] if walk is None else [walk.path]), *warnings]
    return MadeMap(raw, device_map, device_map_report(site, scan, device_map, updates, warnings))


def _no_map(scan, walk, reason):
    paths = [*scan.paths, *([] if walk is None else [walk.path])]
    return UsageError(f"no map can be made from {', '.join(repr(str(path)) for path in paths)}: {reason}")


# --- a walk ----------------------------------------------------------------------------------------------------------

def work_out_routes(site, device_map, map_path, path, stop=None, progress=None):
    """The :class:`WalkRoutes` of the walk recorded at ``path``, with the ``device_map`` that is in the file at
    ``map_path``."""
    walk = or_refused(read_walk, path, site, device_map, stop=stop, progress=progress)
    # The corrected route has 64-bit numbers and would hide that the receiver, with 32 bits, cannot use this map. Only
    # whether the positions are finite counts here, so any random numbers will do.
    updates = len(walk.rssi)
    check_live(live_positions(device_map, walk.rssi, np.random.default_rng(0), stop,
                              _updates_done(progress, "map check", updates)), map_path)
    try:
        corrected = correct_route(device_map, walk.rssi, walk.interval_s, stop,
                                  _updates_done(progress, "corrected route", updates))
    except ValueError as exc:
        raise UsageError(f"no route can be computed from the walk {str(path)!r}: {exc}") from None
    result = WalkResult(walk, corrected)
    warnings = outdated_warnings(site, device_map)
    if walk.map_id not in (None, device_map.id):
        warnings = [f"{os.path.basename(path)} was recorded with the map {walk.map_id}, not with {device_map.id}, "
                    "the map given here: the live route comes from the former, the corrected route from the latter",
                    *warnings]
    return WalkRoutes(result, walk_report(site, device_map, result, warnings))


def _updates_done(progress, what, updates):
    return None if progress is None else lambda done: progress(f"{what}: {done} of {updates} updates")


def check_live(live, map_path):
    """Refuse the map at ``map_path`` when the ``live`` positions, or their errors, are not finite."""
    if not np.isfinite(live).all():
        raise UsageError(f"the map {str(map_path)!r} gives no position: its numbers are too large to compute with")


def record_virtual_walk(site, route, settings, number=1, device_map=None, map_path=None, stop=None, progress=None):
    """The :class:`VirtualWalk` of :func:`~lorasim.virtual_receiver.simulate_walk`, with the live position from the
    ``device_map`` in the file at ``map_path`` if one is given. ValueError for settings that are not allowed."""
    warnings = []
    if device_map is not None:
        warnings = outdated_warnings(site, device_map)
        if (device_map.period_ms, device_map.frames) != (site.period_ms, site.frames_per_update):
            raise UsageError(f"the map {str(map_path)!r} has another timing than the site: a period of "
                             f"{device_map.period_ms} ms and {device_map.frames} frames per update instead of "
                             f"{site.period_ms} ms and {site.frames_per_update}; make the map again")
    walk = simulate_walk(site, route, settings, number, device_map, stop, progress)
    check_live(walk.live, map_path)
    return VirtualWalk(walk, virtual_walk_report(site, walk, warnings))


# --- writing ---------------------------------------------------------------------------------------------------------

def check_map_file(path, inputs):
    """Refuse a file for a map that is one of the ``inputs``, cannot be written or is anything but a map, whole or
    damaged."""
    check_output(path, "map", inputs, replaces="map")
    _refuse_other(path, "map", os.path.exists(path))


def check_route_file(path, inputs):
    """The same for a route."""
    check_output(path, "route", inputs, replaces="route")
    _refuse_other(path, "route", os.path.isfile(path))


def _refuse_other(path, kind, exists):
    if exists and device_kind(path) != kind:
        raise UsageError(f"cannot write the {kind} {path!r}: a file that is not a {kind} already exists there")


def save_map(made, path):
    """Write the :class:`MadeMap`; an older map is replaced only by a complete one."""
    write_output(path, "map", lambda: replace_file(path, made.raw))


def check_figures(folder, files, inputs):
    """Refuse a folder where the figures ``files``, one of the lists above, cannot be written or would replace one of
    the ``inputs`` or a file of the receiver."""
    check_output_folder(folder, "figures folder")
    if os.path.isdir(folder):
        for name, _ in files:
            check_output(os.path.join(folder, name), "figure", inputs)


def save_figures(folder, groups, stop=None, progress=None, ready=None):
    """Draw the figures of the ``groups``, pairs of one of the lists above and what its functions show, and write them
    into the ``folder``. Nothing is written before all are drawn. ``ready()`` (optional) is called just before the first
    file; :class:`~lorasim.sweeps.Cancelled` raised there still leaves everything as it was."""
    # Imported here so that the commands without figures do not load matplotlib.
    from lorasim import site_figures
    from lorasim.figures import save_figure

    wanted = [(name, function, shown) for files, shown in groups for name, function in files]
    drawn = {}
    for name, function, shown in wanted:
        stop_point(stop)
        if progress is not None:
            progress(f"drawing the pictures: {len(drawn)} of {len(wanted)} done")
        content = io.BytesIO()
        save_figure(getattr(site_figures, function)(*shown), content)
        drawn[name] = content.getvalue()
    stop_point(stop)
    if ready is not None:
        ready()
    write_output(folder, "figures folder", lambda: os.makedirs(folder, exist_ok=True))
    for name, content in drawn.items():
        path = os.path.join(folder, name)
        write_output(path, "figure", lambda path=path, content=content: replace_file(path, content))
