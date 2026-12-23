"""The sidebar: Views, then favorite folders and files, then Finder tags, as one list of sections."""

from collections.abc import Set as AbstractSet
from dataclasses import dataclass
from pathlib import Path

from rich.segment import Segment
from rich.style import Style
from textual import events
from textual.geometry import Region, Size
from textual.message import Message
from textual.scroll_view import ScrollView
from textual.strip import Strip

from .core.entries import Tag, display
from .core.tags import COLOR_TOKENS
from .core.views import Library
from .filelist import fit


@dataclass(frozen=True)
class Item:
    kind: str  # "heading", "view", "folder", "file", "tag" or "note"
    title: str
    path: Path | None = None
    color: int = 0

    @property
    def folder(self) -> Path | None:
        """Where items dropped on it go."""
        return self.path if self.kind == "folder" else None


class Sidebar(ScrollView, can_focus=True, inherit_bindings=False):
    @dataclass
    class Chosen(Message):
        item: Item

    @dataclass
    class Folded(Message):
        """A section should be collapsed or expanded."""

        section: str
        collapsed: bool

    @dataclass
    class MenuAsked(Message):
        """An item was right-clicked at a point on the screen."""

        item: Item
        x: int
        y: int

    def __init__(self) -> None:
        super().__init__(id="sidebar")
        self.items: list[Item] = []
        self.cursor = 0
        self.current_view = ""
        self.collapsed: AbstractSet[str] = frozenset()
        self.drop_row: int | None = None

    def show(
        self, library: Library, tags: list[Tag] | None, current_view: str, collapsed: AbstractSet[str]
    ) -> None:
        before = self.selected
        section = self.section
        self.current_view, self.collapsed = current_view, collapsed
        sections = {
            "Views": [Item("view", name) for name in library.views] or [Item("note", "⌘S saves open tabs")],
            "Folders": [Item("folder", path.name or "/", path) for path in library.favorites]
            or [Item("note", "⌃F adds a folder")],
            "Files": [Item("file", path.name, path) for path in library.files]
            or [Item("note", "⌃F adds a file")],
            "Tags": [Item("tag", tag.name, color=tag.color) for tag in tags or []]
            or [Item("note", "Looking…" if tags is None else "None")],
        }
        self.items = []
        for title, items in sections.items():
            self.items += [Item("heading", title), *(items if title not in collapsed else [])]
        if before in self.items:
            self.cursor = self.items.index(before)
        elif section in collapsed:
            self.cursor = self.items.index(Item("heading", section))
        else:
            choices = [index for index, item in enumerate(self.items) if item.kind != "note"]
            self.cursor = min(choices, key=lambda index: abs(index - self.cursor))
        self.virtual_size = Size(self.scrollable_content_region.width, len(self.items))
        self.refresh()

    @property
    def selected(self) -> Item | None:
        return self.items[self.cursor] if self.cursor < len(self.items) else None

    @property
    def section(self) -> str:
        """The section that the cursor is in."""
        headings = [item.title for item in self.items[: self.cursor + 1] if item.kind == "heading"]
        return headings[-1] if headings else ""

    def move(self, step: int) -> None:
        index = self.cursor + step
        while 0 <= index < len(self.items):
            if self.items[index].kind != "note":
                self._go(index)
                return
            index += step

    def go_to_end(self, last: bool) -> None:
        choices = [index for index, item in enumerate(self.items) if item.kind != "note"]
        if choices:
            self._go(choices[-1] if last else choices[0])

    def _go(self, index: int) -> None:
        self.cursor = index
        self.scroll_to_region(Region(0, index, 1, 1), animate=False, force=True)
        self.refresh()

    def fold(self, collapsed: bool) -> None:
        """Collapse or expand the section that the cursor is in."""
        if self.section and collapsed != (self.section in self.collapsed):
            self.post_message(self.Folded(self.section, collapsed))

    def choose(self) -> None:
        item = self.selected
        if item is None:
            return
        if item.kind == "heading":
            self.fold(item.title not in self.collapsed)
        else:
            self.post_message(self.Chosen(item))

    def row_at(self, screen_y: int) -> int | None:
        row = screen_y - self.content_region.y + self.scroll_offset.y
        return row if 0 <= row < len(self.items) else None

    def on_click(self, event: events.Click) -> None:
        row = self.row_at(event.screen_y)
        if row is None or self.items[row].kind == "note":
            return
        self._go(row)
        # A Mac mouse with one button right-clicks with control.
        if event.button == 3 or (event.button == 1 and event.ctrl):
            self.post_message(self.MenuAsked(self.items[row], event.screen_x, event.screen_y))
        elif event.button == 1:
            self.choose()

    def on_resize(self) -> None:
        self.virtual_size = Size(self.scrollable_content_region.width, len(self.items))

    def render_line(self, y: int) -> Strip:
        colors = self.app.ds
        width = self.scrollable_content_region.width
        row = y + self.scroll_offset.y
        base = self.rich_style
        if row >= len(self.items):
            return Strip.blank(width, base)
        item = self.items[row]
        at_cursor = row == self.cursor and self.has_focus
        on_accent = base + Style(bgcolor=colors["accent"], color=colors["fg-on-accent"])
        if item.kind == "heading":
            arrow = "▸" if item.title in self.collapsed else "▾"
            band = base + Style(bgcolor=colors["heading-bg"], color=colors["fg"])
            style = (on_accent if at_cursor else band) + Style(bold=True)
            return Strip([Segment(fit(f"{arrow} {item.title}", width), style)])
        if item.kind == "note":
            return Strip([Segment(fit(f"   {item.title}", width), base + Style(color=colors["muted"]))])
        is_current = item.kind == "view" and item.title == self.current_view
        mark, token = {
            "view": ("▶" if is_current else " ", "accent"),
            "folder": ("▪", "link"),
            "file": ("▫", "muted"),
            "tag": ("●", COLOR_TOKENS[item.color]),
        }[item.kind]
        mark_style = base + Style(color=colors[token])
        if row == self.drop_row:
            base += Style(bgcolor=colors["selection-match"])
            mark_style += Style(bgcolor=colors["selection-match"])
        elif at_cursor:
            base = mark_style = on_accent
        elif is_current:
            base += Style(color=colors["accent"], bold=True)
        name = Segment(fit(display(item.title), width - 3), base)
        return Strip([Segment(f" {mark} ", mark_style), name]).adjust_cell_length(width, base)
