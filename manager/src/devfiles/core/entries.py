"""What a pane lists, and how it is sorted, filtered and written out."""

import re
import unicodedata
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, replace
from datetime import datetime
from pathlib import Path

COLUMNS = ("name", "size", "tag", "kind", "modified", "created")
TITLES = {
    "name": "Name",
    "size": "Size",
    "tag": "Tags",
    "kind": "Kind",
    "modified": "Modified",
    "created": "Created",
}


@dataclass(frozen=True)
class Tag:
    name: str
    # Finder's colour number: 0 none, 1 grey, 2 green, 3 purple, 4 blue, 5 yellow, 6 red, 7 orange.
    color: int = 0


@dataclass(frozen=True)
class Entry:
    path: Path
    # A folder you can go into. Packages such as apps are not folders here.
    is_folder: bool = False
    is_link: bool = False
    size: int | None = None
    kind: str = ""
    modified: float = 0
    created: float = 0
    tags: tuple[Tag, ...] = ()
    # True for a file whose contents are only in the cloud, False for one that is on this Mac, and None where
    # that isn't known or doesn't apply.
    online_only: bool | None = None
    # Where it is in a list with expanded folders: how many folders it is inside, and whether it is expanded.
    depth: int = 0
    is_expanded: bool = False

    @property
    def name(self) -> str:
        return self.path.name


@dataclass(frozen=True)
class Layout:
    """The columns of a pane and how it is sorted."""

    columns: tuple[str, ...] = COLUMNS
    sort: str = "name"
    reverse: bool = False

    def sorted_by(self, column: str) -> "Layout":
        """Sort by a column. Sorting by the same one again turns the order round."""
        return Layout(self.columns, column, not self.reverse if column == self.sort else False)

    def toggled(self, column: str) -> "Layout":
        """Show or hide a column. The name always stays."""
        if column == "name" or column not in COLUMNS:
            return self
        shown = set(self.columns) ^ {column}
        return Layout(tuple(name for name in COLUMNS if name in shown), self.sort, self.reverse)

    def to_json(self) -> dict:
        return {"columns": list(self.columns), "sort": self.sort, "reverse": self.reverse}

    @staticmethod
    def from_json(value: object) -> "Layout":
        if not isinstance(value, dict):
            return Layout()
        shown = value.get("columns")
        shown = shown if isinstance(shown, list) else list(COLUMNS)
        sort = value.get("sort")
        return Layout(
            tuple(name for name in COLUMNS if name == "name" or name in shown),
            sort if isinstance(sort, str) and sort in COLUMNS else "name",
            value.get("reverse") is True,
        )


def folded(text: str) -> str:
    """Text to compare without regard to case or to how accents are stored."""
    return unicodedata.normalize("NFC", text).casefold()


def natural(text: str) -> tuple:
    """A sort key that puts "file 9" before "file 10" and ignores case, as Finder does."""
    parts: list[tuple[int, int, str]] = []
    digits = word = ""
    for character in folded(text) + "\0":
        if character in "0123456789":
            if word:
                parts.append((1, 0, word))
                word = ""
            digits += character
        else:
            if digits:
                # The length stands in for the value, so that no name is too long to convert.
                value = digits.lstrip("0")
                parts.append((0, len(value), value))
                digits = ""
            word += character
    parts.append((1, 0, word))
    return tuple(parts)


def arrange(entries: Iterable[Entry], layout: Layout, pattern: str = "", hidden: bool = False) -> list[Entry]:
    """The entries to show: folders first, filtered and in order."""
    wanted = folded(pattern)
    shown = [
        entry
        for entry in entries
        if (hidden or not entry.name.startswith(".")) and wanted in folded(entry.name)
    ]
    shown.sort(key=lambda entry: (natural(entry.name), str(entry.path)))
    if layout.sort == "name":
        if layout.reverse:
            shown.reverse()
    else:
        shown.sort(key=lambda entry: _value(entry, layout.sort), reverse=layout.reverse)
    shown.sort(key=lambda entry: not entry.is_folder)
    return shown


def outline(
    entries: Iterable[Entry],
    inside: Mapping[Path, list[Entry]],
    layout: Layout,
    pattern: str = "",
    hidden: bool = False,
) -> list[Entry]:
    """The rows to show, with the contents of each expanded folder under it.

    `inside` has the contents of the expanded folders. A folder also stays when only something in it matches.
    """
    listed = list(entries)
    # In a list of tagged items, one can also be inside another.
    top = {entry.path for entry in listed}

    def rows(items: Iterable[Entry], depth: int) -> list[Entry]:
        items = list(items)
        matching = {entry.path for entry in arrange(items, layout, pattern, hidden)}
        found = []
        for entry in arrange(items, layout, hidden=hidden):
            if depth and entry.path in top:
                continue
            contents = inside.get(entry.path) if entry.is_folder else None
            below = rows(contents, depth + 1) if contents else []
            if below or entry.path in matching:
                found += [replace(entry, depth=depth, is_expanded=contents is not None), *below]
        return found

    return rows(listed, 0)


def find_typed(names: list[str], typed: str, cursor: int) -> int | None:
    """The row that typing goes to: the first name that starts with it. Repeating one character goes on to the next."""
    plain = [folded(name) for name in names]
    wanted = folded(typed)
    for index, name in enumerate(plain):
        if name.startswith(wanted):
            return index
    if len(set(wanted)) == 1:
        matches = [index for index, name in enumerate(plain) if name.startswith(wanted[0])]
        return next((index for index in matches if index > cursor), matches[0] if matches else None)
    return None


def _value(entry: Entry, column: str):
    match column:
        case "size":
            return -1 if entry.size is None else entry.size
        case "tag":
            # Items without tags come after those with them.
            return (not entry.tags, [natural(tag.name) for tag in entry.tags])
        case "kind":
            return natural(entry.kind)
        case "modified":
            return entry.modified
    return entry.created


def size_text(size: int | None) -> str:
    if size is None:
        return "--"
    if size < 1000:
        return f"{size} B"
    value = float(size)
    for unit in ("KB", "MB", "GB", "TB"):
        value /= 1000
        if value < 999.5:
            return f"{value:.0f} {unit}" if value >= 99.95 or unit == "KB" else f"{value:.1f} {unit}"
    return f"{value / 1000:.1f} PB"


def free_text(free: int, total: int) -> str:
    """The free space of a disk, such as "412 GB free (41%)". Nothing if it isn't known."""
    if total <= 0:
        return ""
    size = free / 1e9
    return f"{size:.{0 if size >= 99.95 else 1}f} GB free ({free / total:.0%})"


def date_text(timestamp: float) -> str:
    try:
        return datetime.fromtimestamp(timestamp).strftime("%Y-%m-%d %H:%M")
    except (OverflowError, OSError, ValueError):
        return "--"


def display(text: str) -> str:
    """A name that is safe to draw: control and direction characters can't move the cursor or reorder text."""
    return "".join(character if _is_plain(character) else "\N{REPLACEMENT CHARACTER}" for character in text)


def _is_plain(character: str) -> bool:
    # Joiners are part of many emoji.
    return character == "\u200d" or unicodedata.category(character) not in {"Cc", "Cf", "Cs", "Zl", "Zp"}


def count_text(paths: Iterable[Path]) -> str:
    """How a group of items is named in messages."""
    listed = list(paths)
    return f"“{display(listed[0].name)}”" if len(listed) == 1 else f"{len(listed)} items"


def short(folder: Path, home: Path, sign: str = "~") -> str:
    """A path with the home folder written as ~, or as another sign such as $HOME."""
    if folder == home:
        return sign
    return f"{sign}/{folder.relative_to(home)}" if home in folder.parents else str(folder)


def shell_path(path: Path, home: Path) -> str:
    """A path to paste in a shell: ~ for the home folder, and a backslash before each special character."""
    text = short(path, home)
    sign = "~" if path == home or home in path.parents else ""
    escaped = re.sub(r"[^\w/.,:=@%+\n-]", r"\\\g<0>", text.removeprefix(sign))
    # A shell would drop an escaped line break.
    return sign + escaped.replace("\n", "$'\\n'")
