"""The only module that changes the person's files.

The rules it keeps:

* Nothing is ever overwritten. An item that is replaced goes to the Trash first.
* A copy is made under a temporary name in the destination folder and gets its real name when it is complete.
* A move to another disk removes the original only after comparing every byte of the copy with it.
* `delete` erases items for good. It is only called after the person confirmed it, and never leaves the item's disk.
* Nothing else is removed, except the unfinished copies that this module made itself.
"""

import contextlib
import errno
import os
import stat
import uuid
from collections.abc import Callable, Iterable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Protocol

from . import macos, scan
from .core.plan import Step, is_within, same_name
from .macos import Cancelled

PARTIAL_PREFIX = ".devfiles-partial-"
_COMPANION = "._"
_CHUNK = 1 << 20


class System(Protocol):
    """The macOS calls that change files. Tests put a guard or a fake here."""

    def copy_item(self, source: Path, target: Path, cancelled: Callable[[], bool]) -> None: ...
    def copy_metadata(self, source: Path, target: Path) -> None: ...
    def rename_exclusive(self, source: Path, target: Path) -> None: ...
    def trash(self, path: Path) -> Path: ...


@dataclass
class Progress:
    """Shared by the operation, which writes it, and the screen, which reads it and may cancel."""

    verb: str = ""
    done: int = 0
    total: int = 0
    name: str = ""
    stop: bool = False

    def check(self) -> None:
        if self.stop:
            raise Cancelled


@dataclass(frozen=True)
class Change:
    """One finished change, with what is needed to undo it."""

    kind: str  # "copy", "move", "trash", "create" or "delete", which can't be undone
    before: Path | None
    after: Path
    # Where the item that was replaced is in the Trash.
    replaced: Path | None = None
    # What a copy or new item looked like, so that undoing it can't take something else that has its name now.
    made: os.stat_result | None = field(default=None, compare=False)


@dataclass
class Outcome:
    changes: list[Change] = field(default_factory=list)
    problems: list[str] = field(default_factory=list)
    cancelled: bool = False


class Operations:
    def __init__(self, system: System = macos) -> None:
        self._system = system

    # ---------- What people ask for ----------

    def copy(self, steps: Iterable[Step], progress: Progress) -> Outcome:
        return self._each(steps, progress, "Copying", self._copy)

    def move(self, steps: Iterable[Step], progress: Progress) -> Outcome:
        return self._each(steps, progress, "Moving", self._move)

    def trash(self, paths: Iterable[Path], progress: Progress) -> Outcome:
        def one(path: Path, _: Progress) -> Change:
            return Change("trash", path, self._system.trash(path))

        return self._each(paths, progress, "Moving to the Trash", one)

    def delete(self, paths: Iterable[Path], progress: Progress) -> Outcome:
        """Erase items without the Trash. This can't be undone."""

        def one(path: Path, progress: Progress) -> Change:
            self._erase(path, path.parent.stat().st_dev, progress)
            return Change("delete", path, path)

        return self._each(paths, progress, "Deleting", one)

    def rename(self, source: Path, target: Path) -> Change:
        if source.name != target.name and same_name(source.name, target.name) and _same_item(source, target):
            # Only the case or accents differ, so the item in the way is this one.
            middle = self._partial(source.parent)
            self._system.rename_exclusive(source, middle)
            try:
                self._system.rename_exclusive(middle, target)
            except OSError:
                self._system.rename_exclusive(middle, source)
                raise
        else:
            self._system.rename_exclusive(source, target)
        return Change("move", source, target)

    def create_folder(self, path: Path) -> Change:
        path.mkdir()
        return Change("create", None, path, made=path.lstat())

    def create_file(self, path: Path) -> Change:
        path.touch(exist_ok=False)
        return Change("create", None, path, made=path.lstat())

    def download(self, paths: Iterable[Path], progress: Progress) -> Outcome:
        """Read online-only files, which makes macOS download them. Nothing is changed."""

        def one(path: Path, progress: Progress) -> None:
            with path.open("rb") as file:
                while file.read(_CHUNK):
                    progress.check()

        return self._each(paths, progress, "Downloading", one)

    def undo(self, changes: Iterable[Change], progress: Progress) -> Outcome:
        """Take back changes, last one first. Copies and new items go to the Trash."""

        def one(change: Change, progress: Progress) -> Change:
            if change.kind in {"copy", "create"}:
                if change.made and _is_another(change.made, change.after.lstat()):
                    raise OSError(errno.ESTALE, "another item has its name now", str(change.after))
                self._system.trash(change.after)
            elif change.before is not None:
                self._relocate(change.after, change.before, progress)
            if change.replaced is not None:
                self._system.rename_exclusive(change.replaced, change.after)
            return change

        return self._each(list(changes)[::-1], progress, "Undoing", one)

    # ---------- How it is done ----------

    def _each[Item](
        self,
        items: Iterable[Item],
        progress: Progress,
        verb: str,
        work: Callable[[Item, Progress], Change | None],
    ) -> Outcome:
        """Do the items one by one. A problem with one doesn't stop the others."""
        listed = list(items)
        progress.verb, progress.total, progress.done = verb, len(listed), 0
        outcome = Outcome()
        for item in listed:
            subject = (
                item.source if isinstance(item, Step) else item.after if isinstance(item, Change) else item
            )
            progress.name = getattr(subject, "name", "")
            try:
                progress.check()
                change = work(item, progress)
            except Cancelled:
                outcome.cancelled = True
                break
            except OSError as error:
                outcome.problems.append(f"“{progress.name}”: {describe(error)}")
            else:
                if change:
                    outcome.changes.append(change)
            progress.done += 1
        return outcome

    def _copy(self, step: Step, progress: Progress) -> Change:
        partial = self._partial(step.target.parent)
        try:
            self._copy_tree(step.source, partial, progress)
            made = partial.lstat()
            return Change("copy", step.source, step.target, self._place_copy(partial, step), made)
        except BaseException:
            self._discard(partial)
            raise

    def _move(self, step: Step, progress: Progress) -> Change:
        self._fetch(step.source, step.target.parent, progress)
        if step.source.lstat().st_dev == step.target.parent.stat().st_dev:
            try:
                return Change("move", step.source, step.target, self._place(step.source, step))
            except OSError as error:
                if error.errno != errno.EXDEV:
                    raise
        partial = self._partial(step.target.parent)
        try:
            self._copy_tree(step.source, partial, progress)
            checked = self._compare(step.source, partial, progress)
            replaced = self._place_copy(partial, step)
        except BaseException:
            self._discard(partial)
            raise
        self._remove_checked(checked)
        return Change("move", step.source, step.target, replaced)

    def _relocate(self, source: Path, target: Path, progress: Progress) -> None:
        self._move(Step(source, target), progress)

    def _place_copy(self, partial: Path, step: Step) -> Path | None:
        """Name a finished copy. The copy of a locked item is locked too, so it is unlocked while it is renamed."""
        flags = partial.lstat().st_flags
        if not flags & stat.UF_IMMUTABLE:
            return self._place(partial, step)
        os.chflags(partial, flags & ~stat.UF_IMMUTABLE, follow_symlinks=False)
        replaced = self._place(partial, step)
        with contextlib.suppress(OSError):
            os.chflags(step.target, flags, follow_symlinks=False)
        return replaced

    def _place(self, item: Path, step: Step) -> Path | None:
        """Give an item its final name. What it replaces goes to the Trash, and comes back if this fails."""
        if not step.replace or not os.path.lexists(step.target):
            self._system.rename_exclusive(item, step.target)
            return None
        if is_within(step.source, step.target) or _same_item(step.source, step.target):
            raise OSError(errno.EINVAL, "It can't replace a folder that contains it", str(step.target))
        replaced = self._system.trash(step.target)
        try:
            self._system.rename_exclusive(item, step.target)
        except OSError:
            self._system.rename_exclusive(replaced, step.target)
            raise
        return replaced

    def _fetch(self, source: Path, folder: Path, progress: Progress) -> None:
        """Download online-only files before they leave the cloud folder that can supply them."""
        home = _cloud_root(source)
        if home is None or is_within(folder.resolve(), home):
            return
        for path in scan.online_only_files([source], lambda: progress.stop):
            with path.open("rb") as file:
                while file.read(_CHUNK):
                    progress.check()
        progress.check()

    def _erase(self, path: Path, device: int, progress: Progress) -> None:
        """Remove an item and what is in it. Links are removed, not followed. The first problem stops it."""
        progress.check()
        info = path.lstat()
        if not stat.S_ISDIR(info.st_mode):
            path.unlink()
            return
        if info.st_dev != device:
            raise OSError(errno.EXDEV, "It contains or is another disk", str(path))
        for name in os.listdir(path):
            self._erase(path / name, device, progress)
        path.rmdir()

    def _copy_tree(self, source: Path, target: Path, progress: Progress) -> None:
        progress.check()
        mode = source.lstat().st_mode
        if stat.S_ISDIR(mode):
            target.mkdir(mode=0o700)
            for item in sorted(os.listdir(source)):
                self._copy_tree(source / item, target / item, progress)
            # Last, because it can make the folder read-only and adding items changes its date.
            self._system.copy_metadata(source, target)
        elif stat.S_ISREG(mode) or stat.S_ISLNK(mode):
            self._system.copy_item(source, target, lambda: progress.stop)
        else:
            raise OSError(errno.ENOTSUP, "It is not a file or folder", str(source))

    def _compare(self, source: Path, copy: Path, progress: Progress) -> list[tuple[Path, os.stat_result]]:
        """Check a finished copy. Returns the originals that are safe to remove, folders last."""
        progress.check()
        info = source.lstat()
        checked: list[tuple[Path, os.stat_result]] = []
        if stat.S_ISDIR(info.st_mode):
            names = os.listdir(source)
            # A disk that can't store tags and the like, such as exFAT, keeps them in "._name" files beside the items.
            expected = {*names, *(f"{_COMPANION}{name}" for name in names)}
            if not set(names) <= set(os.listdir(copy)) <= expected:
                raise OSError(errno.EIO, "It changed while it was being copied", str(source))
            for name in names:
                checked += self._compare(source / name, copy / name, progress)
        elif stat.S_ISLNK(info.st_mode):
            if os.readlink(source) != os.readlink(copy):
                raise OSError(errno.EIO, "The copy is not the same as the original", str(source))
        else:
            macos.flush(copy)
            with source.open("rb") as first, copy.open("rb") as second:
                while True:
                    progress.check()
                    block = first.read(_CHUNK)
                    if block != second.read(_CHUNK):
                        raise OSError(errno.EIO, "The copy is not the same as the original", str(source))
                    if not block:
                        break
        return [*checked, (source, info)]

    def _remove_checked(self, checked: list[tuple[Path, os.stat_result]]) -> None:
        """Remove originals whose copies were compared. Anything changed or added since then stays."""
        left = None
        originals = {path for path, _ in checked}
        for path, before in checked:
            try:
                if stat.S_ISDIR(before.st_mode):
                    path.rmdir()
                    continue
                now = path.lstat()
                if (now.st_ino, now.st_mtime_ns, now.st_size) != (
                    before.st_ino,
                    before.st_mtime_ns,
                    before.st_size,
                ):
                    raise OSError(errno.EBUSY, "it changed during the move", str(path))
                path.unlink()
            except OSError as error:
                # On such a disk, macOS removes "._name" together with the item it belongs to.
                owner = path.with_name(path.name.removeprefix(_COMPANION) or path.name)
                if isinstance(error, FileNotFoundError) and owner != path and owner in originals:
                    continue
                left = left or error
        if left is not None:
            raise OSError(
                left.errno, f"Copied, but some originals were kept: {describe(left)}", left.filename
            )

    def _partial(self, folder: Path) -> Path:
        return folder / f"{PARTIAL_PREFIX}{uuid.uuid4().hex}"

    def _discard(self, partial: Path) -> None:
        """Remove an unfinished copy that this module made."""
        if not partial.name.startswith(PARTIAL_PREFIX) or not os.path.lexists(partial):
            return
        with contextlib.suppress(OSError):
            os.chflags(partial, 0, follow_symlinks=False)
            if partial.is_symlink() or not partial.is_dir():
                partial.unlink()
                return
            for parent, folders, files in os.walk(partial, topdown=True):
                os.chflags(parent, 0)
                os.chmod(parent, 0o700)
                # A copy of a locked file is locked too.
                for name in files:
                    os.chflags(Path(parent, name), 0, follow_symlinks=False)
                for name in [*files, *(name for name in folders if Path(parent, name).is_symlink())]:
                    Path(parent, name).unlink()
            for parent, _, _ in os.walk(partial, topdown=False):
                os.rmdir(parent)


def _same_item(first: Path, second: Path) -> bool:
    try:
        return os.path.samestat(first.lstat(), second.lstat())
    except OSError:
        return False


def _is_another(made: os.stat_result, now: os.stat_result) -> bool:
    """Whether an item isn't the one that was made. Moving it to another disk and back gives it a new number, but not a
    new date or size."""
    same_content = made.st_size == now.st_size and abs(made.st_mtime - now.st_mtime) < 2
    return made.st_ino != now.st_ino and not (
        stat.S_IFMT(made.st_mode) == stat.S_IFMT(now.st_mode) and same_content
    )


def _cloud_root(path: Path) -> Path | None:
    """The cloud service folder that an item is in, such as ~/Library/CloudStorage/Dropbox."""
    resolved = path.parent.resolve() / path.name
    for folder in resolved.parents:
        if folder.parent.name == "CloudStorage":
            return folder
    return None


def describe(error: OSError) -> str:
    match error.errno:
        case errno.EEXIST | errno.ENOTEMPTY:
            return "something with that name is already there"
        case errno.EACCES | errno.EPERM:
            return "macOS didn't allow it"
        case errno.ENOSPC:
            return "the disk is full"
        case errno.ENOENT:
            return "it is no longer there"
        case errno.EROFS:
            return "the disk is read-only"
    return error.strerror or str(error)
