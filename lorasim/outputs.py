"""Checks and writing of the files the program is told to write; a refusal is a ``UsageError`` in English.

A file of the receiver (its first line starts with ``#lorasim-``, a map with ``LMAP``) may hold hours of measuring, so
no command and no export of the window replaces one: :func:`device_kind` recognizes it for both.
"""
import codecs
import contextlib
import itertools
import os
import re
import shutil

from lorasim.arguments import UsageError
from lorasim.device_map import MAGIC
from lorasim.reports import os_error_text

# For the help of the options that name such files.
EXISTING_FILE = "an existing file is overwritten, but not one of the receiver"
EXISTING_FILES = "existing files are overwritten, but not those of the receiver"


def check_output(path, what, inputs, replaces=None):
    """:func:`check_output_file`, which also refuses a file that is one of the ``inputs``, the paths of the files the
    output is made from."""
    for name in inputs:
        if real_path(path) == real_path(name) or (
                os.path.exists(path) and os.path.exists(name) and os.path.samefile(path, name)):
            raise UsageError(f"cannot write the {what} {path!r}: it is one of the files read for it; choose another "
                             "name")
    check_output_file(path, what, replaces)


def refuse_existing(path, what):
    """Refuse an output that would replace anything at all."""
    if os.path.lexists(path):
        raise UsageError(f"cannot write the {what} {path!r}: it already exists")


def check_output_file(path, what, replaces=None):
    """Refuse, before a long run, a file that cannot be written: an empty path, a folder, a file in a missing folder,
    or one the system does not let the program open for writing; and one of the receiver, unless it is of the kind
    ``replaces``. An existing file keeps its content."""
    if not path:
        raise UsageError(f"cannot write the {what} {path!r}: the path is empty")
    folder = os.path.dirname(os.path.abspath(path))
    if os.path.isdir(path):
        raise UsageError(f"cannot write the {what} {path!r}: it is a folder")
    if not os.path.isdir(folder):
        raise UsageError(f"cannot write the {what} {path!r}: the folder '{folder}' does not exist")
    existed = os.path.exists(path)
    write_output(path, what, lambda: open(path, "ab").close())
    if not existed:
        with contextlib.suppress(OSError):
            os.remove(path)
    refuse_device_file(path, what, replaces)


def refuse_device_file(path, what, replaces=None):
    """Refuse to write over a file of the receiver, unless it is of the kind ``replaces``."""
    kind = device_kind(path)
    if kind is not None and kind != replaces:
        raise UsageError(f"cannot write the {what} {path!r}: a {kind} of the receiver already exists there")


def device_kind(path):
    """``"plan"``, ``"scan"``, ``"map"``, ``"route"`` or ``"walk"`` for an existing file of that kind, of any
    version and also a damaged one, None for one that is not of the receiver and without a file. What the reader of the
    recordings skips, a byte order mark and blank lines, may stand before a kind that is text."""
    if not os.path.isfile(path):  # the terminal, for example, whose first bytes would never come
        return None
    start = _start_of(path)
    if start.startswith(MAGIC):
        return "map"
    found = re.match(rb"\s*#lorasim-([a-z]{0,20})", start.removeprefix(codecs.BOM_UTF8))
    return None if found is None else found[1].decode("ascii") or "file"


def _start_of(path):
    """The first bytes of a file that an output would replace."""
    try:
        with open(path, "rb") as fh:
            return fh.read(1000)
    except OSError as exc:
        raise UsageError(f"cannot read {path!r}, the file to replace: {os_error_text(exc)}") from None


def check_output_folder(path, what):
    """Refuse, before a long run, an empty folder path or one whose nearest existing part is not a folder."""
    if not path:
        raise UsageError(f"cannot create the {what} {path!r}: the path is empty")
    current = os.path.abspath(path)
    while not os.path.exists(current) and os.path.dirname(current) != current:
        current = os.path.dirname(current)
    if not os.path.isdir(current):
        raise UsageError(f"cannot create the {what} {path!r}: '{current}' is not a folder")


def write_output(path, what, write):
    """Call ``write()``; an OSError becomes a UsageError naming the file, in English (``os_error_text``)."""
    try:
        write()
    except OSError as exc:
        raise UsageError(f"cannot write the {what} {path!r}: {os_error_text(exc)}") from None


def replace_file(path, content):
    """:func:`write_whole` of the bytes ``content``."""
    def write(new):
        with open(new, "wb") as fh:
            fh.write(content)

    write_whole(path, write)


def write_whole(path, write, ready=None):
    """Call ``write(new)`` with the path of a new file beside ``path``, which takes its place only when it is complete:
    a full disk, a power cut or an error leaves the old file whole, or none where there was none. ``ready()`` (optional)
    is called just before that; what it raises keeps the old file too. OSError as from ``open``."""
    path = os.path.realpath(path)  # a link keeps pointing to the file
    names = (os.path.join(os.path.dirname(path), f"lorasim-{os.getpid()}-{i}.tmp") for i in itertools.count())
    new = next(name for name in names if not os.path.lexists(name))
    try:
        write(new)
        with open(new, "rb+") as fh:
            os.fsync(fh.fileno())
        if os.path.exists(path):
            shutil.copymode(path, new)
        if ready is not None:
            ready()
        os.replace(new, path)
    except BaseException:
        with contextlib.suppress(OSError):
            os.remove(new)
        raise


def real_path(path):
    """One text for every way to write the path of a file."""
    return os.path.normcase(os.path.realpath(path))


def refuse_same_file(first, second, path):
    raise UsageError(f"{first} and {second} name the same file {path!r}; give each its own")
