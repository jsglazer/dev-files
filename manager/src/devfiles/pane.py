"""One pane: its tabs, where it is, the column titles and the files."""

import asyncio
import threading
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

from rich.cells import cell_len
from rich.segment import Segment
from rich.style import Style
from textual import events, work
from textual.app import ComposeResult
from textual.containers import Horizontal, Vertical
from textual.message import Message
from textual.strip import Strip
from textual.widget import Widget
from textual.widgets import Input, Static

from . import scan
from .core.entries import Entry, Layout, display, outline, short
from .core.views import PaneTabs, Place
from .filelist import FileList, Header, fit
from .operations import describe

TAB_WIDTH = 24
# Seconds without typing before a search starts.
TYPING_DELAY = 0.25


class TabStrip(Widget):
    """The folder tabs. Click one to show it."""

    @dataclass
    class Chosen(Message):
        strip: "TabStrip"
        index: int

    def __init__(self) -> None:
        super().__init__()
        self.tabs: PaneTabs | None = None
        self.is_active = False
        self.drop_index: int | None = None

    def show(self, tabs: PaneTabs) -> None:
        self.tabs = tabs
        self.refresh()

    def _labels(self) -> list[tuple[int, str]]:
        """The tabs that fit, always including the one showing."""
        if self.tabs is None:
            return []
        texts = []
        for place in self.tabs.places:
            title = display(place.title)
            width = min(TAB_WIDTH, cell_len(title) + 3)
            texts.append(f" {fit(title, width - 1)}")
        first = 0
        active = self.tabs.active
        while first < active and sum(map(cell_len, texts[first : active + 1])) > self.size.width:
            first += 1
        return list(enumerate(texts))[first:]

    def render_line(self, y: int) -> Strip:
        colors = self.app.ds
        segments = []
        for index, text in self._labels():
            style = self.rich_style + Style(color=colors["muted"])
            if index == self.drop_index:
                style += Style(bgcolor=colors["selection-match"], color=colors["fg"])
            elif self.tabs and index == self.tabs.active:
                style = self.rich_style + Style(bgcolor=colors["bg"], color=colors["fg"])
                if self.is_active:
                    style += Style(color=colors["accent"], bold=True)
            segments.append(Segment(text, style))
        return Strip(segments).adjust_cell_length(self.size.width, self.rich_style)

    def index_at(self, screen_x: int) -> int | None:
        left = self.content_region.x
        for index, text in self._labels():
            left += cell_len(text)
            if screen_x < left:
                return index
        return None

    def on_click(self, event: events.Click) -> None:
        index = self.index_at(event.screen_x)
        if index is not None:
            self.post_message(self.Chosen(self, index))


class Pane(Vertical):
    @dataclass
    class Loaded(Message):
        pane: "Pane"

    @dataclass
    class NotExpanded(Message):
        """A folder in the list couldn't be read."""

        folder: Path
        problem: str

    def __init__(self, tabs: PaneTabs, cloud: Path, **options) -> None:
        super().__init__(**options)
        self.tabs = tabs
        self.everything: list[Entry] = []
        self.pattern = ""
        # The text to search for. `searching` is where: "" for no search, "folder" or "mac".
        self.wanted = ""
        self.searching = ""
        # Stops the search that is running.
        self._stop = threading.Event()
        self._cloud = cloud
        self._layout: Callable[[str], tuple[Layout, bool]] = lambda _: (Layout(), False)
        # The folders expanded in the list, and the contents of those that are in this one.
        self.expanded: set[Path] = set()
        self.inside: dict[Path, list[Entry]] = {}
        self._signatures: dict[Path, int | None] = {}
        # Where the cursor was in the folders of this session.
        self._remembered: dict[Place, Path] = {}
        self._shown: Place | None = None

    def compose(self) -> ComposeResult:
        yield TabStrip()
        yield Static("", classes="path", markup=False)
        with Horizontal(classes="field"):
            yield Static("", classes="field-label", markup=False)
            yield Input(classes="filter", compact=True)
            yield Static("", classes="found", markup=False)
        yield Header()
        yield FileList()

    def on_mount(self) -> None:
        self._field.display = False

    def on_unmount(self) -> None:
        # Quitting waits for threads.
        self._stop.set()

    @property
    def _field(self) -> Horizontal:
        return self.query_one(".field", Horizontal)

    @property
    def files(self) -> FileList:
        return self.query_one(FileList)

    @property
    def strip(self) -> TabStrip:
        return self.query_one(TabStrip)

    @property
    def place(self) -> Place:
        return self.tabs.place

    @property
    def shows_results(self) -> bool:
        return bool(self.searching and self.wanted)

    @property
    def folder(self) -> Path | None:
        """The folder that the list shows. A tag and search results aren't in one."""
        return None if self.shows_results else self.place.folder

    @property
    def key(self) -> str:
        """What this folder's own columns are saved under."""
        return str(self.place.folder) if self.place.folder else f"tag:{self.place.tag}"

    def use_layouts(self, layout: Callable[[str], tuple[Layout, bool]]) -> None:
        """Where to get the columns of a folder, and whether to show hidden files."""
        self._layout = layout

    # ---------- Going somewhere ----------

    def show_tabs(self, tabs: PaneTabs, select: Path | None = None) -> None:
        if self._shown and self.files.current and not self.searching:
            self._remembered[self._shown] = self.files.current.path
        self.tabs = tabs
        if self._shown != tabs.place or self.searching:
            self.clear_filter()
            self._empty()
            select = select or self._remembered.get(tabs.place)
        self._shown = tabs.place
        self.strip.show(tabs)
        self._show_path()
        self.reload(select)

    def _show_path(self) -> None:
        """The open folder, or the one that the search result at the cursor is in."""
        folder = self.place.folder
        if self.shows_results and self.files.current:
            folder = self.files.current.path.parent
        self.query_one(".path", Static).update(
            display(short(folder, Path.home()) if folder else self.place.title)
        )

    def on_file_list_moved(self) -> None:
        self._show_path()

    @work(exclusive=True, group="load")
    async def reload(self, select: Path | None = None, delay: float = 0) -> None:
        """Read the folder or search again without holding up the screen. A newer request replaces this one."""
        self._stop.set()
        self._stop = stop = threading.Event()
        if delay:
            await asyncio.sleep(delay)
        place = self.place
        problem = summary = ""
        signatures: dict[Path, int | None] = {}
        try:
            if self.shows_results:
                self._summarize("Searching…")
                root = place.folder if self.searching == "folder" else None
                hidden = self._layout(self.key)[1]
                result = await asyncio.to_thread(
                    scan.search, self.wanted, root, hidden, stop.is_set, self._cloud
                )
                found, summary = result.entries, _summary(result)
            elif place.folder:
                # Taken first, so that a change during the scan is noticed later.
                signatures[place.folder] = await asyncio.to_thread(scan.signature, place.folder)
                found = await asyncio.to_thread(scan.folder, place.folder, self._cloud)
            else:
                found = await asyncio.to_thread(scan.tagged, place.tag, self._cloud)
        except OSError as error:
            found, problem = [], f"Can't show this folder: {describe(error)}"
        self._summarize(summary)
        inside, failed = await asyncio.to_thread(self._read_expanded, found, signatures)
        layout, hidden = self._layout(self.key)
        listed = await asyncio.to_thread(outline, found, inside, layout, self.pattern, hidden)
        # The person may have gone elsewhere while this was reading.
        if place != self.place:
            return
        self.everything, self.inside, self._signatures = found, inside, signatures
        for folder, text in failed.items():
            self.expanded.discard(folder)
            self.post_message(self.NotExpanded(folder, text))
        self._show(listed, layout, problem, select)
        self.post_message(self.Loaded(self))

    def _read_expanded(
        self, found: list[Entry], signatures: dict[Path, int | None]
    ) -> tuple[dict[Path, list[Entry]], dict[Path, str]]:
        """The contents of the expanded folders among some items, and why any couldn't be read."""
        inside: dict[Path, list[Entry]] = {}
        failed: dict[Path, str] = {}
        wanted = frozenset(self.expanded)
        pending = list(found)
        while pending:
            entry = pending.pop()
            if entry.path not in wanted or not entry.is_folder or entry.path in inside:
                continue
            signatures[entry.path] = scan.signature(entry.path)
            try:
                inside[entry.path] = scan.folder(entry.path, self._cloud)
            except OSError as error:
                failed[entry.path] = describe(error)
                continue
            pending += inside[entry.path]
        return inside, failed

    async def reload_if_changed(self) -> None:
        place, before = self.place, self._signatures
        now = await asyncio.to_thread(lambda: {folder: scan.signature(folder) for folder in before})
        if now != before and place == self.place and before is self._signatures:
            self.reload()

    # ---------- Expanding folders ----------

    def expand(self) -> None:
        """Show the contents of the folder at the cursor under it."""
        entry = self.files.current
        if entry and entry.is_folder and not entry.is_expanded:
            self.expanded.add(entry.path)
            self.reload()

    def collapse(self) -> None:
        """Hide the contents of the folder at the cursor, or go to the folder that the item is in."""
        entry = self.files.current
        if entry is None:
            return
        if entry.is_expanded:
            self.expanded.discard(entry.path)
            self.inside.pop(entry.path, None)
            self._signatures.pop(entry.path, None)
            self.rearrange()
            # A read that is under way may still include it.
            self.reload()
        elif entry.depth:
            above = range(self.files.cursor - 1, -1, -1)
            self.files.move(next(row for row in above if self.files.entries[row].depth < entry.depth))

    def rearrange(self) -> None:
        """Show the same files with other columns, order or filter."""
        layout, hidden = self._layout(self.key)
        rows = outline(self.everything, self.inside, layout, self.pattern, hidden)
        self._show(rows, layout, "", None)

    def _show(self, entries: list[Entry], layout: Layout, problem: str, select: Path | None) -> None:
        empty = "Nothing matches" if self.pattern or self.shows_results else "Nothing here"
        self.query_one(Header).show(layout)
        self.files.show(entries, layout, problem or empty, select)

    # ---------- Filter and search ----------

    def start_filter(self) -> None:
        if self.searching:
            self.end_filter()
        self._open_field("Filter:")

    def start_search(self, everywhere: bool) -> None:
        """Ask for a name to find. The text of a search or filter that is open is used for this one."""
        folder = None if everywhere else self.place.folder
        if not self.shows_results and self.files.current:
            self._remembered[self.place] = self.files.current.path
        self.searching = "folder" if folder else "mac"
        self.pattern = ""
        self._open_field(f"Find in “{display(folder.name or '/')}”:" if folder else "Find on This Mac:")
        self.wanted = self.query_one(Input).value.strip()
        self.reload()

    def _open_field(self, label: str) -> None:
        self.query_one(".field-label", Static).update(label)
        self._field.display = True
        self.query_one(Input).focus()

    def _summarize(self, text: str) -> None:
        self.query_one(".found", Static).update(text)

    def clear_filter(self) -> bool:
        """Remove the filter or search. Returns whether there was one."""
        field = self.query_one(Input)
        had = self._field.display
        if field.has_focus:
            self.files.focus()
        self._field.display = False
        self.pattern = self.wanted = self.searching = ""
        self._summarize("")
        with field.prevent(Input.Changed):
            field.value = ""
        return had

    def end_filter(self) -> bool:
        """Remove the filter or search and show the folder. Returns whether there was one."""
        searched = self.shows_results
        had = self.clear_filter()
        if searched:
            self._empty()
            self.reload(self._remembered.get(self.place))
        elif had:
            self.rearrange()
        return had

    def _empty(self) -> None:
        """Take away the list until the folder is read."""
        self.everything, self.inside, self._signatures = [], {}, {}
        self.files.reset()
        self.files.show([], self._layout(self.key)[0], "Loading…")

    def on_input_changed(self, event: Input.Changed) -> None:
        event.stop()
        if self.searching:
            self.wanted = event.value.strip()
            self.files.cursor = 0
            self.reload(delay=TYPING_DELAY)
        else:
            self.pattern = event.value
            self.rearrange()

    def on_input_submitted(self, event: Input.Submitted) -> None:
        event.stop()
        self.files.focus()


def _summary(result: scan.Found) -> str:
    count = len(result.entries)
    parts = [f"first {count} found" if result.limited else f"{count} found"]
    if result.skipped:
        parts.append(f"{result.skipped} online-only folder{'s' * (result.skipped > 1)} not searched")
    return ", ".join(parts)
