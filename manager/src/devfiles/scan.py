"""Reads folders. Nothing here opens a file, so listing never downloads one."""

import os
import stat
from collections.abc import Callable, Iterable
from pathlib import Path

from . import macos
from .core import tags
from .core.entries import Entry, Tag

_kinds: dict[str, str] = {}


def folder(path: Path, cloud: Path | None = None) -> list[Entry]:
    """Everything in a folder. Items that vanish while it is read are left out."""
    marked = cloud is not None and _in_dropbox(path, cloud)
    with os.scandir(path) as items:
        return [entry for item in items if (entry := read(Path(item.path), marked))]


def tagged(name: str, cloud: Path | None = None) -> list[Entry]:
    """Everything that Spotlight knows with a Finder tag."""
    return _items(macos.spotlight(tags.query(name)), cloud)


def _items(paths: Iterable[Path], cloud: Path | None) -> list[Entry]:
    return [
        entry
        for path in paths
        if (entry := read(path, cloud is not None and _in_dropbox(path.parent, cloud)))
    ]


def all_tags(limit: int = 5000) -> list[Tag]:
    """The Finder tags in use, by name."""
    found: dict[str, Tag] = {}
    for path in macos.spotlight('kMDItemUserTags == "*"')[:limit]:
        for tag in tags.parse(macos.attribute(path, tags.ATTRIBUTE)):
            if tag.name not in found or not found[tag.name].color:
                found[tag.name] = tag
    return sorted(found.values(), key=lambda tag: tag.name.casefold())


def read(path: Path, in_dropbox: bool = False) -> Entry | None:
    try:
        info = path.lstat()
    except OSError:
        return None
    is_link = stat.S_ISLNK(info.st_mode)
    is_folder = stat.S_ISDIR(info.st_mode)
    if is_link:
        try:
            is_folder = stat.S_ISDIR(path.stat().st_mode)
        except OSError:
            is_folder = False
    package = is_folder and bool(path.suffix) and macos.is_package(path)
    dataless = macos.is_dataless(info)
    status = None
    if in_dropbox and (dataless or stat.S_ISREG(info.st_mode)):
        status = dataless
    return Entry(
        path=path,
        is_folder=is_folder and not package,
        is_link=is_link,
        size=info.st_size if stat.S_ISREG(info.st_mode) else None,
        kind="Alias" if is_link else _kind(path, is_folder),
        modified=info.st_mtime,
        created=getattr(info, "st_birthtime", info.st_ctime),
        tags=tags.parse(macos.attribute(path, tags.ATTRIBUTE)),
        online_only=status,
    )


def _kind(path: Path, is_folder: bool) -> str:
    """macOS's name for a type. Files with one extension share it, so it is looked up once."""
    if not path.suffix:
        return "Folder" if is_folder else "Document"
    key = f"{path.suffix.lower()}{'/' if is_folder else ''}"
    if key not in _kinds:
        _kinds[key] = macos.kind(path) or path.suffix[1:].upper()
    return _kinds[key]


def _in_dropbox(path: Path, cloud: Path) -> bool:
    """Whether a folder is in Dropbox, given the folder where macOS keeps cloud storage."""
    try:
        parts = path.resolve().relative_to(cloud.resolve()).parts
    except (OSError, ValueError):
        return False
    return bool(parts) and parts[0].startswith("Dropbox")


def signature(path: Path) -> int | None:
    """Changes when items are added to or removed from a folder."""
    try:
        return path.stat().st_mtime_ns
    except OSError:
        return None


def online_only_files(paths: Iterable[Path], cancelled: Callable[[], bool] = lambda: False) -> list[Path]:
    """The online-only files among some items, looking inside folders."""
    found = []
    pending = list(paths)
    while pending and not cancelled():
        path = pending.pop()
        try:
            info = path.lstat()
            if stat.S_ISDIR(info.st_mode):
                pending.extend(Path(item.path) for item in os.scandir(path))
            elif stat.S_ISREG(info.st_mode) and macos.is_dataless(info):
                found.append(path)
        except OSError:
            continue
    return found
