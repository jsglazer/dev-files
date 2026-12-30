"""The macOS calls DevFiles needs. Reading is free to use; only operations.py may call the ones that change files."""

import contextlib
import ctypes
import errno
import os
import select
import stat
import subprocess
from collections.abc import Callable
from pathlib import Path

import objc
from AppKit import NSPasteboard, NSPasteboardTypeString, NSWorkspace
from Foundation import NSURL, NSFileManager, NSMetadataItem

_libc = ctypes.CDLL(None, use_errno=True)
_libc.getxattr.restype = ctypes.c_ssize_t
_libc.getxattr.argtypes = [
    ctypes.c_char_p,
    ctypes.c_char_p,
    ctypes.c_void_p,
    ctypes.c_size_t,
    ctypes.c_uint32,
    ctypes.c_int,
]
_libc.copyfile.argtypes = [ctypes.c_char_p, ctypes.c_char_p, ctypes.c_void_p, ctypes.c_uint32]
_libc.copyfile_state_alloc.restype = ctypes.c_void_p
_libc.copyfile_state_free.argtypes = [ctypes.c_void_p]
_libc.copyfile_state_set.argtypes = [ctypes.c_void_p, ctypes.c_uint32, ctypes.c_void_p]
_libc.renamex_np.argtypes = [ctypes.c_char_p, ctypes.c_char_p, ctypes.c_uint]
_CALLBACK = ctypes.CFUNCTYPE(
    ctypes.c_int,
    ctypes.c_int,
    ctypes.c_int,
    ctypes.c_void_p,
    ctypes.c_char_p,
    ctypes.c_char_p,
    ctypes.c_void_p,
)

_XATTR_NOFOLLOW = 1
_COPYFILE_METADATA = 0b0111  # access list, stat and extended attributes
_COPYFILE_ALL = 0b1111
_COPYFILE_EXCL = 1 << 17
_COPYFILE_NOFOLLOW = (1 << 18) | (1 << 19)
_COPYFILE_CLONE_FORCE = 1 << 25
_COPYFILE_STATE_STATUS_CB = 6
_RENAME_EXCL = 4


class Cancelled(Exception):
    """The person stopped an operation."""


def is_dataless(info: os.stat_result) -> bool:
    """Whether an item's contents are only in the cloud. Reading them would download them."""
    return bool(info.st_flags & stat.SF_DATALESS)


def attribute(path: Path, name: str) -> bytes | None:
    """An extended attribute. This never downloads an online-only file."""
    raw, key = os.fsencode(path), name.encode()
    size = _libc.getxattr(raw, key, None, 0, 0, _XATTR_NOFOLLOW)
    if size <= 0:
        return None
    buffer = ctypes.create_string_buffer(size)
    size = _libc.getxattr(raw, key, buffer, size, 0, _XATTR_NOFOLLOW)
    return buffer.raw[:size] if size > 0 else None


def kind(path: Path) -> str:
    """Finder's name for a type of file, such as "PDF document"."""
    with objc.autorelease_pool():
        url = NSURL.fileURLWithPath_(str(path))
        _, value, _ = url.getResourceValue_forKey_error_(None, "NSURLLocalizedTypeDescriptionKey", None)
        return str(value or "")


def last_opened(path: Path) -> float | None:
    """When an item was last opened, as Spotlight knows it."""
    with objc.autorelease_pool():
        item = NSMetadataItem.alloc().initWithURL_(NSURL.fileURLWithPath_(str(path)))
        date = item.valueForAttribute_("kMDItemLastUsedDate") if item else None
        return float(date.timeIntervalSince1970()) if date else None


def free_space() -> tuple[int, int]:
    """The free and total bytes of the main disk. As in Finder, space that macOS can clear counts as free."""
    disk = os.statvfs("/")
    free, total = disk.f_bavail * disk.f_frsize, disk.f_blocks * disk.f_frsize
    with objc.autorelease_pool():
        url = NSURL.fileURLWithPath_("/")
        key = "NSURLVolumeAvailableCapacityForImportantUsageKey"
        _, value, _ = url.getResourceValue_forKey_error_(None, key, None)
        return int(value or 0) or free, total


def is_package(path: Path) -> bool:
    """Whether a folder opens as a single item, as apps do."""
    if path.suffix.lower() == ".app":
        return True
    with objc.autorelease_pool():
        return bool(NSWorkspace.sharedWorkspace().isFilePackageAtPath_(str(path)))


def spotlight(query: str) -> list[Path]:
    """Items that match a Spotlight query."""
    result = subprocess.run(
        ["/usr/bin/mdfind", "-0", query], capture_output=True, check=False, stdin=subprocess.DEVNULL
    )
    return [Path(os.fsdecode(path)) for path in result.stdout.split(b"\0") if path.startswith(b"/")]


def spotlight_first(query: str, limit: int, cancelled: Callable[[], bool]) -> list[Path]:
    """The first items that match a Spotlight query. Spotlight can take long, so this stops when it is cancelled."""
    found: list[Path] = []
    rest = b""
    with subprocess.Popen(
        ["/usr/bin/mdfind", "-0", query],
        stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL,
        stdin=subprocess.DEVNULL,
        bufsize=0,
    ) as process:
        try:
            while len(found) < limit and not cancelled():
                if not select.select([process.stdout], [], [], 0.05)[0]:
                    continue
                data = process.stdout.read(65536)
                if not data:
                    break
                *paths, rest = (rest + data).split(b"\0")
                found += [Path(os.fsdecode(path)) for path in paths if path.startswith(b"/")]
        finally:
            process.kill()
    return found[:limit]


def copy_text(text: str) -> bool:
    """Put text on the clipboard."""
    with objc.autorelease_pool():
        board = NSPasteboard.generalPasteboard()
        board.clearContents()
        return bool(
            board.setString_forType_(os.fsencode(text).decode(errors="replace"), NSPasteboardTypeString)
        )


def _run(*arguments: str) -> str:
    """Run a command that shows something. Returns what went wrong, or nothing."""
    result = subprocess.run(
        arguments, capture_output=True, check=False, stdin=subprocess.DEVNULL, text=True, errors="replace"
    )
    return "" if result.returncode == 0 else result.stderr.strip() or "macOS couldn't open it"


# Every path is absolute, so none can be read as an option.
def open_item(path: Path) -> str:
    return _run("/usr/bin/open", os.path.abspath(path))


def reveal(path: Path) -> str:
    return _run("/usr/bin/open", "-R", os.path.abspath(path))


def quick_look(paths: list[Path]) -> None:
    """Preview items from a terminal. In the Mac app its own Quick Look panel is used instead."""
    subprocess.Popen(
        ["/usr/bin/qlmanage", "-p", *(os.path.abspath(path) for path in paths)],
        stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        start_new_session=True,
    )


# ---------- Calls that change files. Only operations.py uses these. ----------


def _check(result: int, path: Path) -> None:
    if result != 0:
        code = ctypes.get_errno()
        raise OSError(code, os.strerror(code), str(path))


def _clone(source: bytes, target: bytes) -> bool:
    """Copy at once by sharing the data, which works within one APFS disk."""
    return _libc.copyfile(source, target, None, _COPYFILE_CLONE_FORCE | _COPYFILE_EXCL) == 0


def copy_item(source: Path, target: Path, cancelled: Callable[[], bool]) -> None:
    """Copy one file or link with its tags, dates and permissions. Fails if the target exists."""
    raw, to = os.fsencode(source), os.fsencode(target)
    if _clone(raw, to):
        return
    if ctypes.get_errno() == errno.EEXIST:
        _check(-1, target)

    def progress(*_: object) -> int:
        return 2 if cancelled() else 0

    callback = _CALLBACK(progress)
    state = _libc.copyfile_state_alloc()
    try:
        _libc.copyfile_state_set(state, _COPYFILE_STATE_STATUS_CB, ctypes.cast(callback, ctypes.c_void_p))
        result = _libc.copyfile(raw, to, state, _COPYFILE_ALL | _COPYFILE_EXCL | _COPYFILE_NOFOLLOW)
        code = ctypes.get_errno()
    finally:
        _libc.copyfile_state_free(state)
    if cancelled():
        raise Cancelled
    if result != 0:
        raise OSError(code, os.strerror(code), str(source))


def copy_metadata(source: Path, target: Path) -> None:
    """Give a copied folder the tags, dates and permissions of the original."""
    _check(
        _libc.copyfile(
            os.fsencode(source), os.fsencode(target), None, _COPYFILE_METADATA | _COPYFILE_NOFOLLOW
        ),
        target,
    )


def rename_exclusive(source: Path, target: Path) -> None:
    """Rename without ever replacing something at the target."""
    result = _libc.renamex_np(os.fsencode(source), os.fsencode(target), _RENAME_EXCL)
    if result != 0 and ctypes.get_errno() in {errno.ENOTSUP, errno.EINVAL}:
        # Some network and USB disks have no exclusive rename. Checking first is the best that they allow.
        if os.path.lexists(target):
            raise FileExistsError(errno.EEXIST, os.strerror(errno.EEXIST), str(target))
        os.rename(source, target)
        return
    _check(result, source if ctypes.get_errno() != errno.EEXIST else target)


def trash(path: Path) -> Path:
    """Move an item to the Trash and return where it went."""
    with objc.autorelease_pool():
        url = NSURL.fileURLWithPath_(str(path))
        done, result, error = NSFileManager.defaultManager().trashItemAtURL_resultingItemURL_error_(
            url, None, None
        )
        if not done or result is None:
            reason = str(error.localizedDescription()) if error else "macOS couldn't move it to the Trash"
            raise OSError(errno.EIO, reason, str(path))
        return Path(str(result.path()))


def flush(path: Path) -> None:
    """Ask the disk to finish writing a file."""
    with contextlib.suppress(OSError):
        descriptor = os.open(path, os.O_RDONLY | os.O_NOFOLLOW)
        try:
            os.fsync(descriptor)
        finally:
            os.close(descriptor)
