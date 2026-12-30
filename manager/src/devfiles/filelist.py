"""The list of files in a pane. It draws only the rows on screen, so a folder can be any size."""

from dataclasses import dataclass
from pathlib import Path
from time import monotonic

from rich.cells import cell_len, set_cell_size
from rich.segment import Segment
from rich.style import Style
from textual import events
from textual.geometry import Region, Size
from textual.message import Message
from textual.scroll_view import ScrollView
from textual.strip import Strip
from textual.widget import Widget

from .core.entries import TITLES, Entry, Layout, date_text, display, find_typed, size_text
from .core.tags import COLOR_TOKENS

WIDTHS = {"size": 9, "tag": 16, "kind": 20, "modified": 17, "created": 17}
# Used when the pane is too narrow for the widths above. Dates lose their time.
NARROW = {"size": 8, "tag": 10, "kind": 10, "modified": 11, "created": 11}
MIN_NAME = 18
ICON_WIDTH = 4
INDENT = 2
# Characters typed within this many seconds of each other make up one name.
TYPING_PAUSE = 1.0


def shown_columns(layout: Layout, width: int) -> list[tuple[str, int]]:
    """The columns that fit, with their widths. The name gets what is left."""
    names = [name for name in layout.columns if name != "name"]
    room = width - MIN_NAME - ICON_WIDTH
    widths = WIDTHS if sum(WIDTHS[name] for name in names) <= room else NARROW
    while names and sum(widths[name] for name in names) > room:
        names.pop()
    return [
        ("name", max(1, width - sum(widths[name] for name in names))),
        *((name, widths[name]) for name in names),
    ]


def fit(text: str, width: int, right: bool = False) -> str:
    """Text cut or padded to a number of cells, with the last cell left free."""
    room = max(0, width - 1)
    if cell_len(text) > room:
        text = set_cell_size(text, max(0, room - 1)) + "…" if room else ""
    padding = " " * (room - cell_len(text))
    return (padding + text if right else text + padding) + " " * (width - room)


class Header(Widget):
    """Column titles. Clicking one sorts by it."""

    class Sort(Message):
        def __init__(self, header: "Header", column: str) -> None:
            super().__init__()
            self.header, self.column = header, column

    layout_shown: Layout = Layout()

    def show(self, layout: Layout) -> None:
        self.layout_shown = layout
        self.refresh()

    def render_line(self, y: int) -> Strip:
        segments = []
        for name, width in shown_columns(self.layout_shown, self.size.width):
            arrow = (" ▼" if self.layout_shown.reverse else " ▲") if name == self.layout_shown.sort else ""
            title = (" " * ICON_WIDTH if name == "name" else "") + TITLES[name] + arrow
            segments.append(Segment(fit(title, width, name == "size"), self.rich_style))
        return Strip(segments).adjust_cell_length(self.size.width, self.rich_style)

    def on_click(self, event: events.Click) -> None:
        left = 0
        for name, width in shown_columns(self.layout_shown, self.size.width):
            left += width
            if event.x < left:
                self.post_message(self.Sort(self, name))
                return


class FileList(ScrollView, can_focus=True, inherit_bindings=False):
    @dataclass
    class Moved(Message):
        """The cursor or the selection changed."""

        files: "FileList"

    @dataclass
    class Activated(Message):
        files: "FileList"

    @dataclass
    class Previewed(Message):
        """Space was pressed."""

        files: "FileList"

    @dataclass
    class Dragging(Message):
        """Items are being dragged over a point on the screen."""

        files: "FileList"
        x: int
        y: int

    @dataclass
    class Dropped(Message):
        files: "FileList"
        x: int
        y: int
        copy: bool

    def __init__(self) -> None:
        super().__init__()
        self.entries: list[Entry] = []
        self.marked: set[Path] = set()
        self.cursor = 0
        self.columns = Layout()
        self.message = ""
        self.drop_row: int | None = None
        self.drag_paths: list[Path] = []
        self._anchor = 0
        self._typed = ""
        self._typed_at = 0.0
        self._pressed: tuple[int, int, int] | None = None

    # ---------- Contents ----------

    def show(
        self, entries: list[Entry], layout: Layout, message: str = "", select: Path | None = None
    ) -> None:
        """Show a listing. The cursor stays on the same item, or near its old place if that is gone."""
        wanted = select or (self.current.path if self.current else None)
        self.entries, self.columns, self.message = entries, layout, message
        paths = {entry.path: index for index, entry in enumerate(entries)}
        self.marked &= paths.keys()
        self.cursor = paths.get(wanted, min(self.cursor, max(0, len(entries) - 1)))
        self._anchor = self.cursor
        self._resize()
        self._reveal()
        self.refresh()
        self.post_message(self.Moved(self))

    def reset(self) -> None:
        """Forget the cursor and selection, for a different folder."""
        self.entries, self.marked, self.cursor, self._anchor = [], set(), 0, 0
        self._typed = ""
        self.stop_drag()
        self.scroll_to(0, 0, animate=False)

    @property
    def current(self) -> Entry | None:
        return self.entries[self.cursor] if self.cursor < len(self.entries) else None

    @property
    def chosen(self) -> list[Entry]:
        """What a command works on: the selected items, or the one at the cursor."""
        if self.marked:
            return [entry for entry in self.entries if entry.path in self.marked]
        return [self.current] if self.current else []

    # ---------- Moving and selecting ----------

    def move(self, index: int, extend: bool = False) -> None:
        if not self.entries:
            return
        index = max(0, min(index, len(self.entries) - 1))
        if extend:
            low, high = sorted((self._anchor, index))
            self.marked = {entry.path for entry in self.entries[low : high + 1]}
        else:
            self._anchor = index
            self.marked = set()
        self.cursor = index
        self._changed()

    def toggle_mark(self, index: int) -> None:
        if index < len(self.entries):
            self.marked ^= {self.entries[index].path}
            self.cursor = self._anchor = index
            self._changed()

    def mark_all(self) -> None:
        self.marked = {entry.path for entry in self.entries}
        self._changed()

    def clear_marks(self) -> None:
        self.marked = set()
        self._changed()

    def _changed(self) -> None:
        self._reveal()
        self.refresh()
        self.post_message(self.Moved(self))

    def _reveal(self) -> None:
        self.scroll_to_region(Region(0, self.cursor, 1, 1), animate=False, force=True)

    # ---------- Typing a name ----------

    def on_key(self, event: events.Key) -> None:
        if not event.is_printable or event.character is None:
            self._typed = ""
            return
        if event.character in "[]`":
            # These go to the previous and next tab.
            self._typed = ""
            return
        event.stop()
        if monotonic() - self._typed_at > TYPING_PAUSE:
            self._typed = ""
        if event.character == " " and not self._typed:
            self.post_message(self.Previewed(self))
            return
        self._typed += event.character
        self._typed_at = monotonic()
        row = find_typed([entry.name for entry in self.entries], self._typed, self.cursor)
        if row is not None:
            self.move(row)

    # ---------- Drawing ----------

    def on_resize(self) -> None:
        self._resize()

    def _resize(self) -> None:
        self.virtual_size = Size(self.scrollable_content_region.width, len(self.entries))

    def render_line(self, y: int) -> Strip:
        colors = self.app.ds
        base = self.rich_style
        width = self.scrollable_content_region.width
        row = y + self.scroll_offset.y
        if row >= len(self.entries):
            text = self.message if y == 0 and not self.entries else ""
            style = base + Style(color=colors["muted"])
            return Strip([Segment(fit(f"  {display(text)}", width), style)]).adjust_cell_length(width, base)
        entry = self.entries[row]
        if row == self.drop_row:
            base += Style(bgcolor=colors["selection-match"])
        elif entry.path in self.marked:
            base += Style(bgcolor=colors["selection"])
        if row == self.cursor:
            if self.has_focus:
                base += Style(bgcolor=colors["accent"], color=colors["fg-on-accent"])
            elif entry.path not in self.marked:
                base += Style(bgcolor=colors["active-line"])
        on_accent = row == self.cursor and self.has_focus
        segments = []
        for name, size in shown_columns(self.columns, width):
            segments += self._cell(entry, name, size, base, on_accent)
        return Strip(segments).adjust_cell_length(width, base)

    def _cell(self, entry: Entry, name: str, width: int, base: Style, on_accent: bool) -> list[Segment]:
        colors = self.app.ds

        def tinted(token: str) -> Style:
            return base if on_accent else base + Style(color=colors[token])

        if name == "name":
            icon = ("▾" if entry.is_expanded else "▸") if entry.is_folder else "↪" if entry.is_link else " "
            cloud = {True: "☁", False: "✓", None: " "}[entry.online_only]
            mark = "•" if entry.path in self.marked else " "
            style = tinted("link") if entry.is_folder else base
            # However deep it is, some of the name stays in view.
            indent = max(0, min(entry.depth * INDENT, width - MIN_NAME))
            return [
                Segment(f"{mark}{' ' * indent}{icon}", style),
                Segment(f"{cloud} ", tinted("info" if entry.online_only else "success")),
                Segment(fit(display(entry.name), max(0, width - ICON_WIDTH - indent)), style),
            ]
        if name == "tag":
            segments, room = [], width - 1
            for tag in entry.tags:
                text = f"●{display(tag.name)} "
                if cell_len(text) > room:
                    text = set_cell_size(text, max(0, room - 1)) + "…" if room > 2 else ""
                segments.append(Segment(text, tinted(COLOR_TOKENS[tag.color])))
                room -= cell_len(text)
                if room <= 2:
                    break
            return [*segments, Segment(" " * (room + 1), base)]
        text = {
            "size": lambda: size_text(entry.size),
            "kind": lambda: display(entry.kind),
            "modified": lambda: date_text(entry.modified)[: width - 1].strip(),
            "created": lambda: date_text(entry.created)[: width - 1].strip(),
        }[name]()
        return [Segment(fit(text, width, name == "size"), tinted("muted"))]

    # ---------- Mouse ----------

    def row_at(self, screen_y: int) -> int | None:
        """The row at a height on the screen."""
        row = screen_y - self.content_region.y + self.scroll_offset.y
        return row if 0 <= row < len(self.entries) else None

    def on_mouse_down(self, event: events.MouseDown) -> None:
        if (
            event.button != 1
            or event.screen_x >= self.content_region.x + self.scrollable_content_region.width
        ):
            return
        self.focus()
        row = self.row_at(event.screen_y)
        if row is None:
            self.clear_marks()
            return
        self.capture_mouse()
        self._pressed = (row, event.screen_x, event.screen_y)
        if event.shift:
            self.move(row, extend=True)
        elif not self._adds(event) and self.entries[row].path not in self.marked:
            self.move(row)

    def on_mouse_move(self, event: events.MouseMove) -> None:
        if self._pressed is None or event.shift:
            return
        row, x, y = self._pressed
        if not self.drag_paths:
            if (event.screen_x, event.screen_y) == (x, y) or row >= len(self.entries):
                return
            path = self.entries[row].path
            self.drag_paths = [entry.path for entry in self.chosen] if path in self.marked else [path]
        self.post_message(self.Dragging(self, event.screen_x, event.screen_y))

    def on_mouse_up(self, event: events.MouseUp) -> None:
        if self._pressed is None:
            return
        row = self._pressed[0]
        if self.drag_paths:
            self.release_mouse()
            self._pressed = None
            self.post_message(self.Dropped(self, event.screen_x, event.screen_y, self._adds(event)))
            return
        self.stop_drag()
        if self._adds(event):
            self.toggle_mark(row)
        elif not event.shift:
            self.move(row)

    def _adds(self, event: events.MouseEvent) -> bool:
        """⌘ in the Mac app. A terminal doesn't report ⌘ with the mouse, so control or option work there."""
        return self.app.command_held or event.ctrl or event.meta

    def stop_drag(self) -> None:
        if self._pressed is not None:
            self.release_mouse()
        self._pressed = None
        self.drag_paths = []

    def on_click(self, event: events.Click) -> None:
        if event.chain == 2 and self.row_at(event.screen_y) is not None and not self._adds(event):
            self.post_message(self.Activated(self))
