"""Decides what a copy or move will do before anything changes on disk."""

import unicodedata
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from enum import Enum
from pathlib import Path


class Answer(Enum):
    REPLACE = "replace"
    KEEP_BOTH = "keep both"
    SKIP = "skip"


@dataclass(frozen=True)
class Step:
    source: Path
    target: Path
    # The person agreed to replace what is at the target. It goes to the Trash.
    replace: bool = False


class PlanError(Exception):
    """Something that can't be done, worded for the person using the app."""


def is_within(path: Path, folder: Path) -> bool:
    """Whether a path is a folder or inside it. Both must already be resolved."""
    return path == folder or folder in path.parents


def check_name(name: str) -> str:
    """A name for a new or renamed item, or PlanError."""
    if not name.strip():
        raise PlanError("Enter a name")
    if name in {".", ".."} or "/" in name or "\0" in name:
        raise PlanError("A name can't be “.” or “..”, or contain “/”")
    if len(name.encode("utf-8", "surrogateescape")) > 255:
        raise PlanError("That name is too long")
    return name


def spare_name(name: str, taken: Callable[[str], bool], is_folder: bool = False) -> str:
    """A free name like Finder's: "a 2.txt", "a 3.txt" and so on."""
    stem, suffix = (name, "") if is_folder else _split(name)
    number = 2
    while True:
        ending = f" {number}{suffix}"
        # File names can't be longer than 255 bytes.
        room = 255 - len(ending.encode("utf-8", "surrogateescape"))
        short = stem.encode("utf-8", "surrogateescape")[:room].decode("utf-8", "ignore")
        candidate = (stem if len(stem.encode("utf-8", "surrogateescape")) <= room else short) + ending
        if not taken(candidate):
            return candidate
        number += 1


def _split(name: str) -> tuple[str, str]:
    path = Path(name)
    if name.lower().endswith((".tar.gz", ".tar.bz2", ".tar.xz")):
        return name[: -len("".join(path.suffixes[-2:]))], "".join(path.suffixes[-2:])
    return path.stem, path.suffix


def same_name(first: str, second: str) -> bool:
    """Whether two names are one on a Mac disk, which usually ignores case and Unicode form."""
    return _folded(first) == _folded(second)


def _folded(name: str) -> str:
    return unicodedata.normalize("NFD", name).casefold()


def plan_duplicates(
    sources: Iterable[Path], exists: Callable[[Path], bool], is_folder: Callable[[Path], bool]
) -> list[Step]:
    """The steps that copy each item inside the folder it is in, under a free name."""
    folders: dict[Path, list[Path]] = {}
    for source in sources:
        folders.setdefault(source.parent, []).append(source)
    steps: list[Step] = []
    for folder, items in folders.items():
        # Nothing is in the way of a free name, so there is nothing to ask.
        steps += plan(items, folder, False, exists, is_folder, ask=lambda *_: None) or []
    return steps


def plan(
    sources: Iterable[Path],
    destination: Path,
    moving: bool,
    exists: Callable[[Path], bool],
    is_folder: Callable[[Path], bool],
    ask: Callable[[Path, Path], Answer | None],
) -> list[Step] | None:
    """The steps that copy or move items into a folder, or None if the person cancels.

    Every path must be resolved apart from its last part. `ask` gets a source and the item in its way.
    """
    items = list(dict.fromkeys(sources))
    for source in items:
        if is_folder(source) and is_within(destination, source):
            raise PlanError(f"Can't put “{source.name}” inside itself")
    # An item inside another one that is also going would be handled twice.
    items = [item for item in items if not any(item != other and is_within(item, other) for other in items)]
    steps: list[Step] = []
    claimed: set[str] = set()

    def taken(name: str) -> bool:
        return _folded(name) in claimed or exists(destination / name)

    for source in items:
        target = destination / source.name
        replace = False
        if source.parent == destination:
            if moving:
                continue
            target = destination / spare_name(source.name, taken, is_folder(source))
        elif taken(source.name):
            answer = ask(source, target)
            if answer is None:
                return None
            if answer is Answer.SKIP:
                continue
            # Two items with one name can both be kept, but one can't replace the other.
            if answer is Answer.REPLACE and _folded(source.name) not in claimed:
                if is_within(source, target):
                    raise PlanError(f"Can't replace “{target.name}”, because it contains the item")
                replace = True
            else:
                target = destination / spare_name(source.name, taken, is_folder(source))
        claimed.add(_folded(target.name))
        steps.append(Step(source, target, replace))
    return steps
