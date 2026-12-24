"""Texts that the terminal commands and the window both show: the report of a run and English error texts.

No user interface here: ``lorasim.__main__`` prints these texts, ``lorasim.window`` shows them.
"""
import errno
import os

import numpy as np

from lorasim.simulation import erp_check
from lorasim.tracking import SKIPPED_S

# Errors of the model for invalid or extreme settings; reported as ``error:`` (exit code 2 in the terminal).
MODEL_ERRORS = (ValueError, OverflowError, FloatingPointError)

MAX_LISTED_NODES = 20  # in a list of numbers

# English texts for the errors of writing files and folders, by errno. The operating system's own text
# (``OSError.strerror``) is in the user's language on Windows, and every text the program prints is English.
OS_ERROR_TEXTS = {
    errno.ENOENT: "no such file or folder",
    errno.ENOTDIR: "a part of the path is not a folder",
    errno.EISDIR: "it is a folder",
    errno.EEXIST: "a file or folder of that name already exists",
    errno.EACCES: "permission denied",
    errno.EPERM: "operation not permitted",
    errno.EINVAL: "invalid argument, for example a name with characters the system does not allow",
    errno.ENAMETOOLONG: "the name is too long",
    errno.ENOSPC: "no space left on the device",
    errno.EROFS: "the file system is read-only",
    errno.EBUSY: "the file or folder is in use",
    errno.EMFILE: "too many open files",
    errno.ENFILE: "too many open files",
    errno.EIO: "input/output error",
}


def os_error_text(exc):
    """An English description of ``exc``, an OSError, that does not depend on the system's language.

    The text comes from ``OS_ERROR_TEXTS`` by errno, never from ``exc.strerror``; a Windows error code is
    added as a number. An OSError without errno was raised by Python code, not by the system, so its own
    message is used.
    """
    if exc.errno is None:
        return str(exc) or type(exc).__name__
    text = OS_ERROR_TEXTS.get(exc.errno)
    if text is None:
        text = f"system error {errno.errorcode.get(exc.errno, exc.errno)}"
    winerror = getattr(exc, "winerror", None)
    if winerror is not None:
        text += f" (Windows error {winerror})"
    return text


def nodes_text(numbers, what="node"):
    """``"node 2"`` or ``"nodes 3, 4, 5"``; after ``MAX_LISTED_NODES`` numbers ``"and 7 more"``."""
    text = ", ".join(str(number) for number in numbers[:MAX_LISTED_NODES])
    more = len(numbers) - MAX_LISTED_NODES
    return f"{what}{'s' if len(numbers) != 1 else ''} {text}" + (f" and {more} more" if more > 0 else "")


def updates_text(n):
    """``"1 update"`` or ``"20 updates"``."""
    return f"{n} update{'s' if n != 1 else ''}"


def duration_text(seconds):
    """Minutes, or hours from 2 hours on."""
    return f"{seconds / 3600:.1f} h" if seconds >= 7200 else f"{seconds / 60:.1f} min"


def evaluate_report(settings, result):
    """Values of the report as a dict with the JSON keys of ``evaluate``, not rounded."""
    return {
        "n_nodes": result.n_nodes,
        "spacing_x_m": result.spacing_x_m,
        "spacing_y_m": result.spacing_y_m,
        "method": settings.method,
        "k": settings.k,
        "seed": settings.seed,
        "mean_error_m": result.mean_error_m,
        "median_error_m": result.median_error_m,
        "p90_error_m": result.p90_error_m,
        "max_error_m": result.max_error_m,
        "frame_loss_percent": result.frame_loss_percent,
        "scan_time_h": result.scan_time_s / 3600.0,
        "scan_transmit_min": result.scan_transmit_s / 60.0,
        "scan_walk_h": result.scan_walk_s / 3600.0,
        "scan_setup_h": result.scan_setup_s / 3600.0,
        "localization_time_s": result.localization_time_s,
        "localizations_per_hour": result.localizations_per_hour,
        "erp_mw": result.erp_mw,
        "erp_limit_mw": result.erp_limit_mw,
        "warnings": list(result.warnings),
    }


def format_evaluate(settings, report):
    """Readable text with units for the values of :func:`evaluate_report`; warnings on 'warning:' lines."""
    method = "NN" if settings.method == "nn" else f"WkNN, k = {settings.k}"
    lines = [
        f"Grid:                {report['n_nodes']} nodes, spacing {report['spacing_x_m']:.3f} m x "
        f"{report['spacing_y_m']:.3f} m over {settings.width_m:g} m x {settings.height_m:g} m",
        f"Localization:        {method}, {settings.test_points} random test points, seed {report['seed']}",
        f"Mean error:          {report['mean_error_m']:.2f} m",
        f"Median error:        {report['median_error_m']:.2f} m",
        f"90th percentile:     {report['p90_error_m']:.2f} m",
        f"Maximum error:       {report['max_error_m']:.2f} m",
        f"Frame loss:          {report['frame_loss_percent']:.3f} % (scan and localizations)",
        f"Scan time:           {report['scan_time_h']:.2f} h (transmission {report['scan_transmit_min']:.1f} min; "
        f"{settings.scan_frames} frames per station and node)",
    ]
    if report["scan_walk_h"] != 0:
        lines.append(f"  walking:           {report['scan_walk_h']:.2f} h (route between the grid nodes at "
                     f"{settings.walk_speed_mps:g} m/s, part of the scan time)")
    if report["scan_setup_h"] != 0:
        lines.append(f"  set-up:            {report['scan_setup_h']:.2f} h ({settings.setup_s:g} s per grid node, "
                     "part of the scan time)")
    lines += [
        f"One localization:    {report['localization_time_s']:.2f} s ({settings.loc_frames} frames per station)",
        f"Localizations per hour: at most {report['localizations_per_hour']} (duty cycle and localization time)",
        f"e.r.p.:              {report['erp_mw']:.1f} mW (limit {report['erp_limit_mw']:g} mW in the "
        f"{settings.sub_band} MHz sub-band)",
    ]
    lines += [f"warning: {text}" for text in report["warnings"]]
    return "\n".join(lines)


def refresh_text(minutes, offset_db, body_loss_db):
    """How long the refresh walk of a tracking run took and what it found; the estimates are None without one."""
    if minutes == 0:
        return "none"
    if offset_db is None:
        return f"{minutes:.1f} min, too little to learn from"
    return f"{minutes:.1f} min; found receiver offset {offset_db:.1f} dB, body loss {body_loss_db:.1f} dB"


def plan_report(site):
    """Values of the plan of a :class:`~lorasim.sites.Site` as a dict with the JSON keys of ``field plan``."""
    return {
        "site": site.id,
        "nodes": len(site.nodes),
        "frames_per_direction": site.frames_per_direction,
        "measuring_time_s": site.measuring_time_s,
        "warnings": erp_check(site.settings)[2],
    }


def format_plan(site, report):
    """Readable text with units for the values of :func:`plan_report`; warnings on 'warning:' lines."""
    s = site.settings
    return "\n".join([
        f"Site:            {site.name} (id {report['site']}), {s.width_m:g} m x {s.height_m:g} m",
        f"Nodes:           {report['nodes']}, at most {s.spacing_m:g} m apart",
        f"Frames:          {report['frames_per_direction']} per station in each of the 4 directions, one every "
        f"{site.frame_s:.2f} s",
        f"Measuring time:  {duration_text(report['measuring_time_s'])}, without walking and turning",
        *(f"warning: {text}" for text in report["warnings"]),
    ])


def virtual_scan_report(site, rows):
    """Values of a scan of the virtual receiver, its ``rows`` below the header, as a dict with the JSON keys of
    ``field simulate-scan``."""
    return {"site": site.id, "nodes": len(site.nodes), "rows": len(rows)}


def format_virtual_scan(site, report):
    """Readable text for the values of :func:`virtual_scan_report`."""
    return "\n".join([
        f"Site:            {site.name} (id {report['site']})",
        f"Nodes:           {report['nodes']}, each in 4 directions with {site.frames_per_direction} frames per station",
        f"Rows:            {report['rows']}, simulated and not measured",
    ])


def route_report(site, route):
    """Values of a :class:`~lorasim.routes.Route` as a dict with the JSON keys of ``field route``."""
    return {"site": site.id, "points": len(route.points), "length_m": route.length_m,
            "walking_time_s": route.walking_time_s, "warnings": route.warnings}


def format_route(site, report):
    """Readable text with units for the values of :func:`route_report`; warnings on 'warning:' lines."""
    return "\n".join([
        f"Site:            {site.name} (id {report['site']})",
        f"Checkpoints:     {report['points']}",
        f"Length:          {report['length_m']:.1f} m, {duration_text(report['walking_time_s'])} at 1 m/s, "
        "without pauses",
        *(f"warning: {text}" for text in report["warnings"]),
    ])


def virtual_walk_report(site, walk, warnings):
    """Values of a :class:`~lorasim.virtual_receiver.RecordedWalk` as a dict with the JSON keys of
    ``field simulate-walk``. ``warnings``: those of ``lorasim.device_map.outdated_warnings``."""
    return {"site": site.id, "map": walk.map_id, "duration_s": walk.end_ms / 1000.0, "rows": len(walk.rows),
            "warnings": warnings}


def format_virtual_walk(site, report):
    """Readable text with units for the values of :func:`virtual_walk_report`; warnings on 'warning:' lines."""
    return "\n".join([
        f"Site:            {site.name} (id {report['site']})",
        f"Map:             {'none, so no live positions' if report['map'] is None else 'id ' + report['map']}",
        f"Duration:        {duration_text(report['duration_s'])}",
        f"Rows:            {report['rows']}, simulated and not measured",
        *(f"warning: {text}" for text in report["warnings"]),
    ])


def walk_report(site, device_map, result, warnings):
    """Values of a :class:`~lorasim.corrected_route.WalkResult` as a dict with the JSON keys of ``field walk``.
    ``warnings``: those beside the ones of the recording."""
    walk = result.walk
    _, mean_live, p90_live = result.errors("live")
    compared, mean_corrected, p90_corrected = result.errors("corrected")
    return {
        "site": site.id,
        "map": device_map.id,
        "recorded_with": walk.map_id,
        "updates": len(walk.rssi),
        "interval_s": walk.interval_s,
        "duration_s": walk.duration_s,
        "points_pressed": walk.points_pressed,
        "updates_compared": compared,
        "mean_live_m": mean_live,
        "p90_live_m": p90_live,
        "mean_corrected_m": mean_corrected,
        "p90_corrected_m": p90_corrected,
        "warnings": [*walk.warnings, *warnings],
    }


def format_walk(site, report, result):
    """Readable text with units for the values of :func:`walk_report`; warnings on 'warning:' lines."""
    updates, pressed = report["updates"], report["points_pressed"]
    known = np.isfinite(result.known[:, 0])
    if report["recorded_with"] is None:
        recorded_with = "no map, so no live positions"
    elif report["recorded_with"] == report["map"]:
        recorded_with = "this map"
    else:
        recorded_with = f"another map, id {report['recorded_with']}"
    lines = [
        f"Site:            {site.name} (id {report['site']})",
        f"Map:             id {report['map']}",
        f"Recorded with:   {recorded_with}",
        f"Walk:            {duration_text(report['duration_s'])}, {updates_text(updates)}, one every "
        f"{report['interval_s']:.2f} s",
        f"Pressed:         {nodes_text(pressed, 'checkpoint') if pressed else 'no checkpoint'}",
        f"Known route:     known in {known.sum()} of {updates_text(updates)}, from the presses: straight and at even "
        "pace from one checkpoint to the next",
        f"Live route:      {_error_text(result, 'live')}",
        f"Corrected route: {_error_text(result, 'corrected')}",
        "The live route is what the receiver showed. The corrected route is computed now, from this map and the frames "
        "of the whole walk, without the presses.",
    ]
    if report["updates_compared"]:
        lines.append("The error is the distance to the known position at the same time, the middle of an update.")
        unknown = int((result.late & ~known).sum())
        early = updates_text(int((~result.late).sum()))
        left_out = [f"{early} in the first {SKIPPED_S:g} s, while the person is being found"]
        left_out += [f"{unknown} later, where the known position is missing"] if unknown else []
        lines.append(f"Not compared:    {'; '.join(left_out)}")
        # Where the place is known, but one of the two routes has a gap.
        for route in ("live", "corrected"):
            gaps = int((result.late & known & np.isnan(getattr(result, route)[:, 0])).sum())
            if gaps and result.errors(route)[0]:
                lines.append(f"                 for the {route} route also {gaps}, where it has no position; the two "
                             "errors are therefore not of the same updates")
    lines += [f"warning: {text}" for text in report["warnings"]]
    return "\n".join(lines)


def _error_text(result, route):
    """The errors of the ``route`` (as in :meth:`~lorasim.corrected_route.WalkResult.errors`), or why there are none."""
    compared, mean, p90 = result.errors(route)
    if compared:
        return f"mean error {mean:.2f} m, 90th percentile {p90:.2f} m, over {updates_text(compared)}"
    return f"no error, because {why_no_error(result, route)}"


def why_no_error(result, route):
    """Why no update of the ``route`` can be compared with the known position."""
    known = np.isfinite(result.known[:, 0])
    if np.isnan(getattr(result, route)[:, 0]).all():
        return f"the recording has no {route} position"
    if not known.any():
        if 1 not in np.diff(result.walk.points_pressed):
            return "the known position is missing: no two checkpoints in a row were pressed"
        return ("the known position is missing: no update has its middle between the presses of two checkpoints in a "
                "row")
    early = "the time before does not count, because the person is still being found"
    if not result.late.any():
        return f"the walk has no update after the first {SKIPPED_S:g} s; {early}"
    if not (known & result.late).any():
        return f"the known position is missing after the first {SKIPPED_S:g} s; {early}"
    return f"there is no {route} position where the known one is there after the first {SKIPPED_S:g} s"


def scan_report(site, scan):
    """Values of a :class:`~lorasim.recordings.Scan` as a dict with the JSON keys of ``field scan``."""
    return {
        "site": site.id,
        "nodes_planned": scan.nodes_planned,
        "nodes_measured": len(scan.map_nodes),
        "nodes_missing": list(scan.nodes_missing),
        "nodes_partial": list(scan.nodes_partial),
        "frames_expected": scan.frames_expected,
        "frames_received": list(scan.frames_received),
        "frame_loss_percent": scan.frame_loss_percent,
        "warnings": list(scan.warnings),
    }


def device_map_report(site, scan, device_map, updates, warnings):
    """Values of a :class:`~lorasim.device_map.DeviceMap` made from a scan as a dict with the JSON keys of
    ``field map``. ``updates``: how many updates of a refresh walk corrected it, None without one.
    ``warnings``: all of them, those of the scan too."""
    _, ny, nx = device_map.rssi.shape
    return {
        "site": site.id,
        "map": device_map.id,
        "bytes": device_map.size,
        "cells": [nx, ny],
        "particles": device_map.particles,
        "usable_stations": [station for station, usable in enumerate(device_map.usable, start=1) if usable],
        "nodes_measured": len(scan.map_nodes),
        "refresh": None if updates is None else {"updates": updates, "offset_db": device_map.offset_db,
                                                 "body_loss_db": device_map.body_loss_db[0]},
        "warnings": warnings,
    }


def format_device_map(site, report):
    """Readable text with units for the values of :func:`device_map_report`; warnings on 'warning:' lines."""
    nx, ny = report["cells"]
    stations = ", ".join(str(station) for station in report["usable_stations"])
    refresh = "none" if report["refresh"] is None else (
        f"{updates_text(report['refresh']['updates'])}; found receiver offset {report['refresh']['offset_db']:.1f} dB, "
        f"body loss {report['refresh']['body_loss_db']:.1f} dB")
    return "\n".join([
        f"Site:            {site.name} (id {report['site']})",
        f"Map:             id {report['map']}, {report['bytes'] / 1000:.1f} kB, {nx} x {ny} cells",
        f"Stations:        {stations}",
        f"Nodes:           {report['nodes_measured']} of {len(site.nodes)} measured",
        f"Refresh walk:    {refresh}",
        f"Live position:   {report['particles']} particles",
        *(f"warning: {text}" for text in report["warnings"]),
    ])


def live_report(site, device_map, live, warnings):
    """Values of the :class:`~lorasim.virtual_receiver.LiveWalks` as a dict with the JSON keys of
    ``field simulate-live``. ``warnings``: those of ``lorasim.device_map.outdated_warnings``."""
    walks, updates = live.true_x.shape
    return {
        "site": site.id,
        "map": device_map.id,
        "walks": walks,
        "updates": updates,
        "interval_s": live.interval_s,
        "mean_live_m": live.mean_live_m,
        "p90_live_m": live.p90_live_m,
        "warnings": warnings,
    }


def format_live(site, report):
    """Readable text with units for the values of :func:`live_report`; warnings on 'warning:' lines."""
    updates, interval_s = report["updates"], report["interval_s"]
    lines = [
        f"Site:            {site.name} (id {report['site']})",
        f"Map:             id {report['map']}",
        f"Walks:           {report['walks']} of {duration_text(updates * interval_s)}, "
        f"{updates_text(updates)} each, one every {interval_s:.2f} s; simulated, not measured",
        f"Mean error:      {report['mean_live_m']:.2f} m",
        f"90th percentile: {report['p90_live_m']:.2f} m",
    ]
    if (updates - 0.5) * interval_s >= SKIPPED_S:
        lines.append(f"The errors leave out the first {SKIPPED_S:g} s of every walk, while the person is being found.")
    lines += [f"warning: {text}" for text in report["warnings"]]
    return "\n".join(lines)


def format_scan(site, report):
    """Readable text with units for the values of :func:`scan_report`; warnings on 'warning:' lines."""
    partial = len(report["nodes_partial"])
    lines = [
        f"Site:            {site.name} (id {report['site']})",
        f"Nodes:           {report['nodes_measured']} of {report['nodes_planned']} measured"
        + (f", {partial} of them not in all 4 directions" if partial else ""),
    ]
    for station, (received, loss) in enumerate(zip(report["frames_received"], report["frame_loss_percent"],
                                                   strict=True), start=1):
        lines.append(f"Station {station}:       {received} of {report['frames_expected']} frames received, "
                     f"loss {loss:.1f} %")
    lines += [f"warning: {text}" for text in report["warnings"]]
    return "\n".join(lines)


def format_refresh_walk(site, walk, updates):
    """Readable text about the recording of a refresh ``walk`` (:class:`~lorasim.walk_recordings.Walk`), of which so
    many ``updates`` can correct the map; its warnings on 'warning:' lines."""
    return "\n".join([
        f"Site:            {site.name} (id {site.id})",
        f"Refresh walk:    {os.path.basename(walk.path)}, {duration_text(walk.duration_s)}",
        f"Usable:          {updates} of {updates_text(len(walk.rssi))} can correct the map: those on the way between "
        "two checkpoints with a station of the map heard",
        *(f"warning: {text}" for text in walk.warnings),
    ])


def format_opened_map(site, name, device_map, warnings):
    """Readable text about the map file ``name`` with this :class:`~lorasim.device_map.DeviceMap`; ``warnings`` on
    'warning:' lines."""
    stations = ", ".join(str(i) for i, usable in enumerate(device_map.usable, start=1) if usable)
    return "\n".join([
        f"Site:            {site.name} (id {site.id})",
        f"Map:             id {device_map.id}, {name}",
        f"Stations:        {stations}",
        f"Refresh walk:    {'corrected by one' if device_map.refreshed else 'none, not corrected'}",
        *(f"warning: {text}" for text in warnings),
    ])
