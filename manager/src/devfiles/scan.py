"""Reads folders. Nothing here opens a file, so listing never downloads one."""

import os
import stat
from collections import deque
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from pathlib import Path

from . import macos
from .core import tags
from .core.entries import Entry, Tag, folded

SEARCH_LIMIT = 2000
_kinds: dict[str, str] = {}


def folder(path: Path, cloud: Path | None = None) -> list[Entry]:
    """Everything in a folder. Items that vanish while it is read are left out."""
    marked = cloud is not None and _in_dropbox(path, cloud)
    with os.scandir(path) as items:
        return [entry for item in items if (entry := read(Path(item.path), marked))]


def tagged(name: str, cloud: Path | None = None) -> list[Entry]:
    """Everything that Spotlight knows with a Finder tag."""
    return _items(macos.spotlight(tags.query(name)), cloud)


@dataclass(frozen=True)
class Found:
    """What a search found."""

    entries: list[Entry]
    # Whether it stopped at the limit.
    limited: bool = False
    # Folders that are only in the cloud. Looking inside would make macOS fetch them.
    skipped: int = 0


def search(
    text: str,
    root: Path | None,
    hidden: bool,
    cancelled: Callable[[], bool],
    cloud: Path | None = None,
    limit: int = SEARCH_LIMIT,
) -> Found:
    """Items with some text in their name: in a folder and its subfolders, or on the whole Mac without one."""
    if root is None:
        paths = macos.spotlight_first(tags.name_query(text), limit, cancelled)
        shown = [path for path in paths if hidden or not any(part.startswith(".") for part in path.parts)]
        return Found(_items(shown, cloud), limited=len(paths) == limit)
    wanted = folded(text)
    paths, skipped = [], 0
    # Level by level, so that the nearest items come first. The first folder must be readable, others may not be.
    pending = deque([root])
    while pending and not cancelled():
        where = pending.popleft()
        try:
            with os.scandir(where) as items:
                for item in items:
                    if not hidden and item.name.startswith("."):
                        continue
                    path = Path(item.path)
                    if wanted in folded(item.name):
                        paths.append(path)
                        if len(paths) == limit:
                            return Found(_items(paths, cloud), limited=True, skipped=skipped)
                    if not item.is_dir(follow_symlinks=False) or (path.suffix and macos.is_package(path)):
                        continue
                    if macos.is_dataless(item.stat(follow_symlinks=False)):
                        skipped += 1
                    else:
                        pending.append(path)
        except OSError:
            if where == root:
                raise
    return Found(_items(paths, cloud), skipped=skipped)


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
