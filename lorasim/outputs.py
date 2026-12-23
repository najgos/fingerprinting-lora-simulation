"""Checks and writing of the files a terminal command is told to write; a refusal is a ``UsageError`` in English."""
import contextlib
import os
import shutil

from lorasim.arguments import UsageError
from lorasim.reports import os_error_text


def check_output_file(path, what):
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
    write_output(path, what, lambda: open(path, "ab").close())
    if not existed:
        with contextlib.suppress(OSError):
            os.remove(path)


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
    """Write the bytes ``content`` to a new file beside ``path``, which takes its place only when it is complete: a full
    disk or a power cut leaves the old file whole. OSError as from ``open``."""
    path = os.path.realpath(path)  # a link keeps pointing to the file
    new = os.path.join(os.path.dirname(path), f"lorasim-{os.getpid()}.tmp")
    fh = open(new, "xb")  # never a file that exists already
    try:
        with fh:
            fh.write(content)
            fh.flush()
            os.fsync(fh.fileno())
        if os.path.exists(path):
            shutil.copymode(path, new)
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
