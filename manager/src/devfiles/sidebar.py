"""The sidebar: Views, then favorites, then Finder tags, as one list."""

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
    kind: str  # "heading", "view", "favorite", "tag" or "note"
    title: str
    folder: Path | None = None
    color: int = 0

    @property
    def is_choice(self) -> bool:
        return self.kind in {"view", "favorite", "tag"}


class Sidebar(ScrollView, can_focus=True, inherit_bindings=False):
    @dataclass
    class Chosen(Message):
        item: Item

    def __init__(self) -> None:
        super().__init__(id="sidebar")
        self.items: list[Item] = []
        self.cursor = 0
        self.current_view = ""
        self.drop_row: int | None = None

    def show(self, library: Library, tags: list[Tag] | None, current_view: str) -> None:
        before = self.selected
        self.current_view = current_view
        views = [Item("view", name) for name in library.views]
        favorites = [Item("favorite", path.name or "/", path) for path in library.favorites]
        listed = [Item("tag", tag.name, color=tag.color) for tag in tags or []]
        self.items = [
            Item("heading", "Views"),
            *(views or [Item("note", "s saves the open tabs")]),
            Item("heading", "Favorites"),
            *(favorites or [Item("note", "f adds a folder")]),
            Item("heading", "Tags"),
            *(listed or [Item("note", "Looking…" if tags is None else "None")]),
        ]
        choices = [index for index, item in enumerate(self.items) if item.is_choice]
        if before in self.items:
            self.cursor = self.items.index(before)
        elif self.cursor not in choices:
            self.cursor = min(choices, key=lambda index: abs(index - self.cursor), default=0)
        self.virtual_size = Size(self.scrollable_content_region.width, len(self.items))
        self.refresh()

    @property
    def selected(self) -> Item | None:
        item = self.items[self.cursor] if self.cursor < len(self.items) else None
        return item if item and item.is_choice else None

    def go_to_views(self) -> None:
        """Put the cursor on the current View, or on the first one."""
        views = [index for index, item in enumerate(self.items) if item.kind == "view"]
        named = [index for index in views if self.items[index].title == self.current_view]
        if views:
            self._go(named[0] if named else views[0])
        self.focus()

    def move(self, step: int) -> None:
        index = self.cursor + step
        while 0 <= index < len(self.items):
            if self.items[index].is_choice:
                self._go(index)
                return
            index += step

    def go_to_end(self, last: bool) -> None:
        choices = [index for index, item in enumerate(self.items) if item.is_choice]
        if choices:
            self._go(choices[-1] if last else choices[0])

    def _go(self, index: int) -> None:
        self.cursor = index
        self.scroll_to_region(Region(0, index, 1, 1), animate=False, force=True)
        self.refresh()

    def choose(self) -> None:
        if self.selected:
            self.post_message(self.Chosen(self.selected))

    def row_at(self, screen_y: int) -> int | None:
        row = screen_y - self.content_region.y + self.scroll_offset.y
        return row if 0 <= row < len(self.items) else None

    def on_click(self, event: events.Click) -> None:
        row = self.row_at(event.screen_y)
        if row is not None and self.items[row].is_choice:
            self._go(row)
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
        if item.kind == "heading":
            return Strip([Segment(fit(item.title, width), base + Style(color=colors["muted"], bold=True))])
        if item.kind == "note":
            return Strip([Segment(fit(f"  {item.title}", width), base + Style(color=colors["muted"]))])
        is_current = item.kind == "view" and item.title == self.current_view
        mark, token = {
            "view": ("▶" if is_current else " ", "accent"),
            "favorite": ("▸", "link"),
            "tag": ("●", COLOR_TOKENS[item.color]),
        }[item.kind]
        mark_style = base + Style(color=colors[token])
        if row == self.drop_row:
            base += Style(bgcolor=colors["selection-match"])
            mark_style += Style(bgcolor=colors["selection-match"])
        elif row == self.cursor and self.has_focus:
            base += Style(bgcolor=colors["accent"], color=colors["fg-on-accent"])
            mark_style = base
        elif is_current:
            base += Style(color=colors["accent"], bold=True)
        name = Segment(fit(display(item.title), width - 3), base)
        return Strip([Segment(f" {mark} ", mark_style), name]).adjust_cell_length(width, base)
