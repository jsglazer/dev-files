"""What Get Info shows. Nothing here opens a file, so it never downloads one."""

import grp
import os
import pwd
import stat
from dataclasses import dataclass
from pathlib import Path

from . import macos, scan
from .core.entries import date_text, short, size_text


@dataclass
class Measurement:
    """The size of everything in a folder, added up in a thread while the dialog shows it."""

    path: Path
    size: int = 0
    on_disk: int = 0
    items: int = 0
    # Folders that can't be read, or are only in the cloud. Looking inside those would make macOS fetch them.
    skipped: int = 0
    finished: bool = False
    stop: bool = False

    def run(self) -> None:
        pending = [str(self.path)]
        while pending and not self.stop:
            try:
                with os.scandir(pending.pop()) as items:
                    for item in items:
                        if self.stop:
                            return
                        self._add(item, pending)
            except OSError:
                self.skipped += 1
        self.finished = not self.stop

    def _add(self, item: os.DirEntry, pending: list[str]) -> None:
        try:
            info = item.stat(follow_symlinks=False)
        except OSError:
            # It was removed meanwhile.
            return
        self.items += 1
        if not stat.S_ISDIR(info.st_mode):
            self.size += info.st_size
            self.on_disk += info.st_blocks * 512
        elif macos.is_dataless(info):
            self.skipped += 1
        else:
            pending.append(item.path)

    @property
    def text(self) -> str:
        if not self.finished and not self.items:
            return "Calculating…"
        parts = [_size(self.size, self.on_disk), f"{self.items:,} item{'s' * (self.items != 1)}"]
        if self.skipped:
            parts.append(f"{self.skipped:,} folder{'s' * (self.skipped != 1)} left out")
        return ", ".join(parts) + ("" if self.finished else "…")


def facts(path: Path, cloud: Path) -> tuple[list[tuple[str, str]], Measurement | None]:
    """The labels and values for an item, and what measures it if it has contents. Raises OSError if it is gone."""
    info = path.lstat()
    entry = scan.read(path, scan.in_dropbox(path.parent, cloud))
    if entry is None:
        raise FileNotFoundError(2, "No such file or directory", str(path))
    has_contents = stat.S_ISDIR(info.st_mode)
    rows = [
        ("Kind", entry.kind),
        ("Size", "" if has_contents else _size(info.st_size, info.st_blocks * 512)),
        ("Where", short(path.parent, Path.home())),
    ]
    if entry.is_link:
        rows.append(("Original", os.readlink(path)))
    opened = macos.last_opened(path)
    rows += [
        ("Created", date_text(entry.created)),
        ("Modified", date_text(entry.modified)),
        ("Last opened", date_text(opened) if opened is not None else "--"),
        ("Tags", ", ".join(tag.name for tag in entry.tags) or "None"),
        ("Permissions", f"{stat.filemode(info.st_mode)}  {_owner(info)}"),
    ]
    if info.st_flags & (stat.UF_IMMUTABLE | stat.SF_IMMUTABLE):
        rows.append(("Locked", "Yes"))
    if entry.online_only is not None:
        rows.append(("Dropbox", "Online-only" if entry.online_only else "On this Mac"))
    return rows, Measurement(path) if has_contents else None


def _size(size: int, on_disk: int) -> str:
    exact = f"{size:,} byte{'s' * (size != 1)}"
    return f"{exact if size < 1000 else f'{size_text(size)} ({exact})'}, {size_text(on_disk)} on disk"


def _owner(info: os.stat_result) -> str:
    try:
        user = pwd.getpwuid(info.st_uid).pw_name
    except KeyError:
        user = str(info.st_uid)
    try:
        return f"{user}:{grp.getgrgid(info.st_gid).gr_name}"
    except KeyError:
        return f"{user}:{info.st_gid}"
