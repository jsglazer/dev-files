"""Reads folders. Nothing here opens a file, so listing never downloads one."""

import os
import stat
import threading
from collections import deque
from collections.abc import Callable, Iterable
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from pathlib import Path
from time import monotonic

from . import macos
from .core import tags
from .core.entries import Entry, Tag, folded
from .core.plan import same_name

SEARCH_LIMIT = 2000
READERS = 4
READ_AT_ONCE = 256
# Seconds that the names read for a search are used for the next one.
TREE_LIFETIME = 30
_kinds: dict[str, str] = {}


def folder(path: Path, cloud: Path | None = None) -> list[Entry]:
    """Everything in a folder. Items that vanish while it is read are left out."""
    marked = cloud is not None and _in_dropbox(path, cloud)
    with os.scandir(path) as items:
        return [entry for item in items if (entry := read(Path(item.path), marked))]


def locate(path: Path) -> tuple[Path, Path | None]:
    """The folder to open to show an item, and the item to point at in it. A folder is shown by opening it."""
    if ".." in path.parts:
        path = path.resolve()
    path.lstat()
    item = read(path)
    if item and item.is_folder:
        return path, None
    try:
        names = os.listdir(path.parent)
    except OSError:
        return path.parent, path
    if path.name not in names:
        # The disk may write the name with other capitals or another form of its accents.
        path = path.with_name(next((name for name in names if same_name(name, path.name)), path.name))
    return path.parent, path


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
    # Whether it looked everywhere, or as far as the limit.
    finished: bool = True


def search_mac(
    text: str,
    hidden: bool,
    cancelled: Callable[[], bool],
    cloud: Path | None = None,
    limit: int = SEARCH_LIMIT,
) -> Found:
    """Items on the whole Mac with some text in their name."""
    paths = macos.spotlight_first(tags.name_query(text), limit, cancelled)
    shown = [path for path in paths if hidden or not any(part.startswith(".") for part in path.parts)]
    return Found(_items(shown, cloud), limited=len(paths) == limit)


class Tree:
    """The names in a folder and its subfolders, to search in.

    Folders are read only as far as a search needs. What was read is kept, so the next search goes on from there.
    """

    def __init__(self, root: Path, hidden: bool) -> None:
        self.root, self.hidden = root, hidden
        self._skipped = 0
        # Each folder with the names in it, and the same names folded as one text, which is quick to look through.
        self._read: list[tuple[str, list[str], str]] = []
        # Level by level, so that the nearest items come first.
        self._pending = deque([str(root)])
        self._finished_at: float | None = None
        # A search that was replaced may still be stopping.
        self._lock = threading.Lock()

    @property
    def is_stale(self) -> bool:
        """Whether it was read so long ago that a new search should read it again."""
        return self._finished_at is not None and monotonic() - self._finished_at > TREE_LIFETIME

    def search(
        self,
        text: str,
        cancelled: Callable[[], bool],
        cloud: Path | None = None,
        limit: int = SEARCH_LIMIT,
        seconds: float = float("inf"),
    ) -> Found:
        """Items with some text in their name. After some seconds this returns what it has, to be called again."""
        end = monotonic() + seconds
        wanted = folded(text)
        paths: list[Path] = []
        with self._lock:
            looked, has_read = 0, False
            while not cancelled():
                for where, names, plain in self._read[looked:]:
                    if wanted in plain:
                        paths += [
                            Path(where, name)
                            for name, other in zip(names, plain.split("\0"), strict=True)
                            if wanted in other
                        ]
                        if len(paths) >= limit:
                            return Found(_items(paths[:limit], cloud), limited=True, skipped=self._skipped)
                looked = len(self._read)
                # It always reads something, so that calling it again gets further.
                if not self._pending or (has_read and monotonic() > end):
                    break
                self._read_more()
                has_read = True
            return Found(_items(paths, cloud), skipped=self._skipped, finished=not self._pending)

    def _read_more(self) -> None:
        """Read the next folders. The first one must be readable, others may not be."""
        group = [self._pending.popleft() for _ in range(min(READ_AT_ONCE, len(self._pending)))]
        if not self._read:
            try:
                results = [_names(group[0], self.hidden)]
            except OSError:
                self._pending.append(group[0])
                raise
        else:
            # More threads than this are slower, because they wait for each other.
            with ThreadPoolExecutor(READERS) as readers:
                results = list(readers.map(self._names_if_readable, group, chunksize=READ_AT_ONCE // 16))
        for where, (names, folders) in zip(group, results, strict=True):
            self._read.append((where, names, folded("\0".join(names))))
            for name, dataless in folders:
                path = os.path.join(where, name)
                if "." in name and macos.is_package(Path(path)):
                    continue
                if dataless:
                    self._skipped += 1
                else:
                    self._pending.append(path)
        if not self._pending:
            self._finished_at = monotonic()

    def _names_if_readable(self, where: str) -> tuple[list[str], list[tuple[str, bool]]]:
        try:
            return _names(where, self.hidden)
        except OSError:
            return [], []


def _names(where: str, hidden: bool) -> tuple[list[str], list[tuple[str, bool]]]:
    """The names in a folder, and which of them are folders, with whether each is only in the cloud."""
    names, folders = [], []
    with os.scandir(where) as items:
        for item in items:
            name = item.name
            if not hidden and name.startswith("."):
                continue
            names.append(name)
            if item.is_dir(follow_symlinks=False):
                try:
                    folders.append((name, macos.is_dataless(item.stat(follow_symlinks=False))))
                except OSError:
                    # It was removed meanwhile.
                    continue
    return names, folders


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
