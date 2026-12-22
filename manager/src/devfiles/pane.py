"""One pane: its tabs, where it is, the column titles and the files."""

import asyncio
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

from rich.cells import cell_len
from rich.segment import Segment
from rich.style import Style
from textual import events, work
from textual.app import ComposeResult
from textual.containers import Vertical
from textual.message import Message
from textual.strip import Strip
from textual.widget import Widget
from textual.widgets import Input, Static

from . import scan
from .core.entries import Entry, Layout, arrange, display, short
from .core.views import PaneTabs, Place
from .filelist import FileList, Header, fit
from .operations import describe

TAB_WIDTH = 24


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

    def __init__(self, tabs: PaneTabs, cloud: Path, **options) -> None:
        super().__init__(**options)
        self.tabs = tabs
        self.everything: list[Entry] = []
        self.pattern = ""
        self._cloud = cloud
        self._layout: Callable[[str], tuple[Layout, bool]] = lambda _: (Layout(), False)
        self._signature: int | None = None
        # Where the cursor was in the folders of this session.
        self._remembered: dict[Place, Path] = {}
        self._shown: Place | None = None

    def compose(self) -> ComposeResult:
        yield TabStrip()
        yield Static("", classes="path", markup=False)
        yield Input(placeholder="Filter this folder", classes="filter", compact=True)
        yield Header()
        yield FileList()

    def on_mount(self) -> None:
        self.query_one(Input).display = False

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
    def key(self) -> str:
        """What this folder's own columns are saved under."""
        return str(self.place.folder) if self.place.folder else f"tag:{self.place.tag}"

    def use_layouts(self, layout: Callable[[str], tuple[Layout, bool]]) -> None:
        """Where to get the columns of a folder, and whether to show hidden files."""
        self._layout = layout

    # ---------- Going somewhere ----------

    def show_tabs(self, tabs: PaneTabs, select: Path | None = None) -> None:
        if self._shown and self.files.current:
            self._remembered[self._shown] = self.files.current.path
        self.tabs = tabs
        if self._shown != tabs.place:
            self.everything = []
            self._signature = None
            self.clear_filter()
            self.files.reset()
            self.files.show([], self._layout(self.key)[0], "Loading…")
            select = select or self._remembered.get(tabs.place)
        self._shown = tabs.place
        self.strip.show(tabs)
        folder = tabs.place.folder
        self.query_one(".path", Static).update(
            display(short(folder, Path.home())) if folder else tabs.place.title
        )
        self.reload(select)

    @work(exclusive=True, group="load")
    async def reload(self, select: Path | None = None) -> None:
        """Read the folder again without holding up the screen. A newer request replaces this one."""
        place = self.place
        problem = ""
        try:
            if place.folder:
                # Taken first, so that a change during the scan is noticed later.
                self._signature = await asyncio.to_thread(scan.signature, place.folder)
                found = await asyncio.to_thread(scan.folder, place.folder, self._cloud)
            else:
                found = await asyncio.to_thread(scan.tagged, place.tag, self._cloud)
        except OSError as error:
            found, problem = [], f"Can't show this folder: {describe(error)}"
        layout, hidden = self._layout(self.key)
        listed = await asyncio.to_thread(arrange, found, layout, self.pattern, hidden)
        # The person may have gone elsewhere while this was reading.
        if place != self.place:
            return
        self.everything = found
        self._show(listed, layout, problem, select)
        self.post_message(self.Loaded(self))

    async def reload_if_changed(self) -> None:
        folder = self.place.folder
        if (
            folder
            and self._signature != await asyncio.to_thread(scan.signature, folder)
            and folder == self.place.folder
        ):
            self.reload()

    def rearrange(self) -> None:
        """Show the same files with other columns, order or filter."""
        layout, hidden = self._layout(self.key)
        self._show(arrange(self.everything, layout, self.pattern, hidden), layout, "", None)

    def _show(self, entries: list[Entry], layout: Layout, problem: str, select: Path | None) -> None:
        empty = "Nothing matches" if self.pattern else "Nothing here"
        self.query_one(Header).show(layout)
        self.files.show(entries, layout, problem or empty, select)

    # ---------- Filter ----------

    def start_filter(self) -> None:
        field = self.query_one(Input)
        field.display = True
        field.focus()

    def clear_filter(self) -> bool:
        """Remove the filter. Returns whether there was one."""
        field = self.query_one(Input)
        had = field.display
        if field.has_focus:
            self.files.focus()
        field.display = False
        self.pattern = ""
        with field.prevent(Input.Changed):
            field.value = ""
        return had

    def on_input_changed(self, event: Input.Changed) -> None:
        event.stop()
        self.pattern = event.value
        self.rearrange()

    def on_input_submitted(self, event: Input.Submitted) -> None:
        event.stop()
        self.files.focus()
