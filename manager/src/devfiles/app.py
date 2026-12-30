"""The app: turns keys, clicks and menu commands into file operations and changes to the panes."""

import asyncio
import os
from collections.abc import Awaitable, Callable
from concurrent.futures import Future
from dataclasses import replace
from pathlib import Path

from textual import events, work
from textual.app import App, ComposeResult
from textual.binding import Binding
from textual.containers import Horizontal, Vertical
from textual.css.query import NoMatches
from textual.screen import ModalScreen
from textual.theme import Theme
from textual.widgets import Input

from . import host, info, macos, scan
from .core import theme as devstyle
from .core.commands import COMMANDS
from .core.entries import (
    COLUMNS,
    TITLES,
    Tag,
    count_text,
    display,
    free_text,
    shell_path,
    short,
    size_text,
)
from .core.plan import Answer, PlanError, Step, check_name, plan, plan_duplicates, same_name
from .core.views import Arrangement, History, NameTaken, PaneTabs, Place
from .dialogs import (
    Choice,
    ChoiceDialog,
    CommandsDialog,
    InfoDialog,
    ListDialog,
    PromptDialog,
    Switch,
    SwitchesDialog,
)
from .filelist import FileList, Header
from .menubar import MenuBar
from .operations import Change, Operations, Outcome, Progress, describe
from .pane import Pane, TabStrip
from .sidebar import Item, Sidebar
from .statusbar import StatusBar
from .store import Store

PACKAGE = Path(__file__).parent


class DevFilesApp(App[None]):
    TITLE = "DevFiles"
    CSS_PATH = "devfiles.tcss"
    ENABLE_COMMAND_PALETTE = False
    BINDINGS = [
        # The screen has its own use for tab, so these go first.
        *(
            Binding(keys, action, label, show=False, priority="tab" in keys)
            for action, keys, _, label, *_ in COMMANDS
        ),
        Binding("super+q", "close_app", show=False, priority=True),
        Binding("up", "cursor(-1)", show=False),
        Binding("down", "cursor(1)", show=False),
        Binding("shift+up", "extend(-1)", show=False),
        Binding("shift+down", "extend(1)", show=False),
        Binding("alt+up", "reorder(-1)", show=False),
        Binding("alt+down", "reorder(1)", show=False),
        Binding("left", "expand(False)", show=False),
        Binding("right", "expand(True)", show=False),
        Binding("home", "end(False)", show=False),
        Binding("end", "end(True)", show=False),
        Binding("pageup", "page(-1)", show=False),
        Binding("pagedown", "page(1)", show=False),
        Binding("enter", "choose", show=False),
        Binding("escape", "escape", show=False),
        Binding("f20", "command_held(True)", show=False, priority=True),
        Binding("f21", "command_held(False)", show=False, priority=True),
        # The arrows in the Quick Look panel of the Mac app.
        Binding("f22", "preview(-1)", show=False, priority=True),
        Binding("f23", "preview(1)", show=False, priority=True),
        Binding("f24", "load_theme", show=False, priority=True),
    ]

    def __init__(
        self,
        start: Path | None = None,
        config: Path | None = None,
        operations: Operations | None = None,
        cloud: Path | None = None,
        find_tags: Callable[[], list[Tag]] = scan.all_tags,
        system=macos,
    ) -> None:
        self._css = PACKAGE / "default-dark.css"
        self.ds = devstyle.flatten("", self._css.read_text(encoding="utf-8"))
        super().__init__()
        self._store = Store(config or Path.home() / ".config/devfiles")
        self._operations = operations or Operations()
        self._cloud = cloud or Path.home() / "Library/CloudStorage"
        self._find_tags = find_tags
        self._system = system
        self.settings = self._store.settings()
        self.library = self._store.library()
        self._tags: list[Tag] | None = None
        session, self.view = self._store.session()
        home = PaneTabs((Place(folder=Path.home()),))
        self.arrangement = session or Arrangement((home, home))
        if start:
            first = self.arrangement.panes[0]
            tabs = (
                self._with_tab(first, Place(folder=start.resolve()))
                if session
                else PaneTabs((Place(folder=start.resolve()),))
            )
            self.arrangement = replace(self.arrangement, panes=(tabs, self.arrangement.panes[1]))
        self._active = 0
        self.command_held = False
        self._jobs: asyncio.Queue[Callable[[], Awaitable[None]]] = asyncio.Queue()
        self._waiting = 0
        self._progress = Progress()
        self._question: Future | None = None
        self._undo: list[list[Change]] = []
        # What the last undo couldn't take back. Trying it once more in vain skips it.
        self._stuck: list[Change] | None = None
        self._sent_title = ""

    # ---------- Setting up ----------

    def compose(self) -> ComposeResult:
        with Horizontal(id="main"):
            yield Sidebar()
            with Vertical(id="work"):
                yield MenuBar()
                with Horizontal(id="panes"):
                    for index, tabs in enumerate(self.arrangement.panes):
                        yield Pane(tabs, self._cloud, id=f"pane-{index}")
        yield StatusBar()

    def on_mount(self) -> None:
        self.action_load_theme()
        for pane in self.panes:
            pane.use_layouts(lambda key: (self.settings.layout_for(key), self.settings.hidden_files))
        self.query_one(Sidebar).display = self.settings.sidebar
        self._show_arrangement()
        self.pane.files.focus()
        self._write_terminal(host.CAPTURE_SHIFT)
        self._work_through_jobs()
        self._load_tags()
        self._show_free_space()
        self.set_interval(10, self._show_free_space)
        self.set_interval(2, self._notice_changes)
        self.set_interval(0.2, self._show_progress)

    def on_unmount(self) -> None:
        # Let the operation's thread finish, so that quitting can't hang.
        self._progress.stop = True
        if self._question and not self._question.done():
            self._question.set_result(None)

    def get_css_variables(self) -> dict[str, str]:
        return {**super().get_css_variables(), **{f"ds-{name}": value for name, value in self.ds.items()}}

    def action_load_theme(self) -> None:
        """Take the colours of the DevStyle profile that the Mac app shows, or the bundled default."""
        try:
            css = host.theme_file(self._store.folder).read_text(encoding="utf-8")
        except (OSError, UnicodeDecodeError):
            css = ""
        dark = devstyle.is_dark(css) if css else True
        fallback = (PACKAGE / f"default-{'dark' if dark else 'light'}.css").read_text(encoding="utf-8")
        self.ds = colors = devstyle.flatten(css, fallback)
        name = "devstyle-a" if self.theme != "devstyle-a" else "devstyle-b"
        self.register_theme(
            Theme(
                name=name,
                dark=dark,
                primary=colors["accent"],
                secondary=colors["link"],
                accent=colors["accent"],
                background=colors["bg"],
                surface=colors["panel"],
                panel=colors["raised"],
                foreground=colors["fg"],
                error=colors["error"],
                warning=colors["warning"],
                success=colors["success"],
            )
        )
        self.theme = name
        # Textual redraws only what its style sheet changes, but several widgets take colours from `ds` themselves.
        for screen in self.screen_stack:
            for widget in screen.walk_children(with_self=True):
                widget.refresh()
        self._report()

    # ---------- The panes ----------

    @property
    def panes(self) -> list[Pane]:
        return list(self.query(Pane))

    @property
    def pane(self) -> Pane:
        return self.query_one(f"#pane-{self._active}", Pane)

    @property
    def other(self) -> Pane | None:
        return self.query_one(f"#pane-{1 - self._active}", Pane) if self.arrangement.dual else None

    @property
    def status(self) -> StatusBar:
        return self.query_one(StatusBar)

    def _with_tab(self, tabs: PaneTabs, place: Place) -> PaneTabs:
        """Add a tab, or show the one that has the place already if folders may not repeat."""
        return tabs.opening(place) if self.settings.unique_folders else tabs.adding(place)

    def _show_arrangement(self) -> None:
        if self.settings.unique_folders:
            first, second = self.arrangement.panes
            unique = (first.without_duplicates(), second.without_duplicates())
            self.arrangement = replace(self.arrangement, panes=unique)
        container = self.query_one("#panes")
        dual = self.arrangement.dual
        if not dual and self._active:
            self._active = 0
            self.pane.files.focus()
        container.set_class(dual, "dual")
        container.set_class(self.arrangement.side_by_side, "beside")
        container.set_class(not self.arrangement.side_by_side, "stacked")
        for index, pane in enumerate(self.panes):
            pane.display = dual or index == 0
            pane.show_tabs(self.arrangement.panes[index])
        self._mark_active()
        self._show_sidebar()

    def _show_tabs(
        self, pane: Pane, tabs: PaneTabs, select: Path | None = None, history: History | None = None
    ) -> None:
        self._keep_tabs(pane, tabs)
        pane.show_tabs(tabs, select, history)
        self._show_menu_bar()
        self._report()

    def _keep_tabs(self, pane: Pane, tabs: PaneTabs) -> None:
        panes = list(self.arrangement.panes)
        panes[self.panes.index(pane)] = tabs
        self.arrangement = replace(self.arrangement, panes=(panes[0], panes[1]))

    def _show_menu_bar(self) -> None:
        """Show which buttons do something in the active pane."""
        tabs, history = self.pane.tabs, self.pane.history
        usable = {
            "back": bool(history.earlier),
            "forward": bool(history.later),
            "move_tab(-1)": tabs.active > 0,
            "move_tab(1)": tabs.active < len(tabs.places) - 1,
        }
        self.query_one(MenuBar).show({action for action, works in usable.items() if works})

    async def on_menu_bar_chosen(self, event: MenuBar.Chosen) -> None:
        await self.run_action(event.action)

    def _go(self, place: Place, select: Path | None = None) -> None:
        """Show a place in the active tab, or go to the tab that has it if folders may not repeat."""
        tabs = self.pane.tabs
        repeats = self.settings.unique_folders and place in tabs.places
        self._show_tabs(self.pane, tabs.opening(place) if repeats else tabs.going_to(place), select)

    def _open_folder(self, folder: Path) -> None:
        """Show a folder in a new tab of the active pane."""
        self._show_tabs(self.pane, self._with_tab(self.pane.tabs, Place(folder=folder)))
        self.record(f"Opened {_home(folder)}")

    def _mark_active(self) -> None:
        for index, pane in enumerate(self.panes):
            pane.strip.is_active = index == self._active
            pane.strip.refresh()
        self._show_menu_bar()
        self._describe_selection()
        self._report()

    def on_descendant_focus(self, event) -> None:
        for index, pane in enumerate(self.panes):
            if pane in event.widget.ancestors and index != self._active:
                self._active = index
                self._mark_active()

    def on_file_list_moved(self, event: FileList.Moved) -> None:
        self._describe_selection()

    def on_pane_loaded(self, event: Pane.Loaded) -> None:
        self._describe_selection()

    def on_header_sort(self, event: Header.Sort) -> None:
        pane = next(pane for pane in self.panes if pane in event.header.ancestors)
        self._use_layout(pane, self.settings.layout_for(pane.key).sorted_by(event.column))

    def on_tab_strip_chosen(self, event: TabStrip.Chosen) -> None:
        pane = next(pane for pane in self.panes if pane in event.strip.ancestors)
        self._show_tabs(pane, pane.tabs.showing(event.index))
        pane.files.focus()

    @work
    async def on_tab_strip_menu_asked(self, event: TabStrip.MenuAsked) -> None:
        pane = next(pane for pane in self.panes if pane in event.strip.ancestors)
        index, last = event.index, len(pane.tabs.places) - 1
        place = pane.tabs.places[index]
        rows = ["Unlock tab" if place.locked else "Lock tab"]
        rows += ["Close tab"] if last and not place.locked else []
        rows += ["Move left"] if index > 0 else []
        rows += ["Move right"] if index < last else []
        rows += ["Move to first"] if index > 0 else []
        rows += ["Move to last"] if index < last else []
        rows += ["Move to other pane"] if last else []
        choice = await self.push_screen_wait(ListDialog(place.title, rows, at=(event.x, event.y)))
        match rows[choice] if choice is not None else "":
            case "Lock tab" | "Unlock tab":
                self._toggle_lock(pane, index)
            case "Close tab":
                self._close_tab(pane, index)
            case "Move left":
                self._change_tabs(pane, pane.tabs.putting(index, index - 1))
            case "Move right":
                self._change_tabs(pane, pane.tabs.putting(index, index + 1))
            case "Move to first":
                self._change_tabs(pane, pane.tabs.putting(index, 0))
            case "Move to last":
                self._change_tabs(pane, pane.tabs.putting(index, last))
            case "Move to other pane":
                self._move_to_other_pane(pane, index)

    def _describe_selection(self) -> None:
        if self._waiting:
            return
        files = self.pane.files
        chosen = files.chosen
        size = sum(entry.size or 0 for entry in chosen)
        if files.marked:
            text = f"{len(chosen)} of {len(files.entries)} selected, {size_text(size)}"
        elif files.current:
            text = f"{display(files.current.name)} — {files.cursor + 1} of {len(files.entries)}"
        else:
            text = ""
        self.status.show_selection(text)

    @work(exclusive=True, group="space")
    async def _show_free_space(self) -> None:
        try:
            free, total = await asyncio.to_thread(self._system.free_space)
        except OSError:
            free = total = 0
        self.status.show_free_space(free_text(free, total))

    async def _notice_changes(self) -> None:
        for pane in self.panes:
            if pane.display and not pane.files.drag_paths:
                await pane.reload_if_changed()

    def _refresh_panes(self, select: Path | None = None) -> None:
        for pane in self.panes:
            shows = select and (select.parent == pane.place.folder or select.parent in pane.inside)
            pane.reload(select if shows else None)

    # ---------- What the person sees about it ----------

    def record(self, text: str) -> None:
        """Every action goes to the status bar and the log file."""
        self.status.add(display(text))
        try:
            self._store.log(display(text))
        except OSError as error:
            self.status.add(f"Can't write the action log: {describe(error)}")

    def _report(self) -> None:
        """Tell the terminal or the Mac app what the window shows."""
        try:
            name = self.pane.place.title
        except NoMatches:
            return
        title = host.state(name, self.settings.confirm_delete, self.ds["bg"])
        if title != self._sent_title:
            self._sent_title = title
            self._write_terminal(host.title_sequence(title))

    def _write_terminal(self, text: str) -> None:
        if self._driver and not self.is_headless:
            self._driver.write(text)

    def _show_progress(self) -> None:
        progress = self._progress
        if self._waiting and progress.total:
            position = f"{min(progress.done + 1, progress.total)} of {progress.total}"
            self.status.show_selection(f"{progress.verb} {position}: {display(progress.name)} — esc stops")

    def _save_settings(self, **changes) -> None:
        self.settings = replace(self.settings, **changes)
        try:
            self._store.save_settings(self.settings)
        except OSError as error:
            self.record(f"Can't save the settings: {describe(error)}")
        self._report()

    def _change_library(self, change, done: str) -> None:
        try:
            self.library = self._store.update_library(change)
        except OSError as error:
            self.record(f"Can't save that: {describe(error)}")
            return
        self.record(done)
        self._show_sidebar()

    def _show_sidebar(self) -> None:
        if self.view not in self.library.views:
            self.view = ""
        self.query_one(Sidebar).show(self.library, self._tags, self.view, self.settings.collapsed)
        self.status.show_view(self.view)

    @work(exclusive=True, group="tags")
    async def _load_tags(self) -> None:
        self._tags = await asyncio.to_thread(self._find_tags)
        self._show_sidebar()

    # ---------- Moving around ----------

    def check_action(self, action: str, parameters: tuple[object, ...]) -> bool | None:
        # Commands wait while a dialog is open. Without this they would act on the files behind it.
        always = {"command_held", "load_theme"}
        if len(self.screen_stack) > 1 and action in _APP_ACTIONS - always:
            return False
        # In the filter these keys belong to the text, so they must not change files.
        if isinstance(self.focused, Input) and action in _TEXT_KEYS:
            return False
        return super().check_action(action, parameters)

    @property
    def _in_sidebar(self) -> bool:
        return self.query_one(Sidebar).has_focus

    def action_cursor(self, step: int) -> None:
        if self._in_sidebar:
            self.query_one(Sidebar).move(step)
        else:
            self.pane.files.move(self.pane.files.cursor + step)

    def action_extend(self, step: int) -> None:
        """⇧↑ and ⇧↓: extend the selection, or move an item of the sidebar."""
        if self._in_sidebar:
            self.action_reorder(step)
        else:
            self.pane.files.move(self.pane.files.cursor + step, extend=True)

    def action_reorder(self, step: int) -> None:
        """⌥↑ and ⌥↓: move a View, favorite or tag in its section of the sidebar."""
        sidebar = self.query_one(Sidebar)
        if sidebar.has_focus and sidebar.selected:
            sidebar.shift(sidebar.selected, step)

    def action_page(self, step: int) -> None:
        if not self._in_sidebar:
            files = self.pane.files
            files.move(files.cursor + step * max(1, files.size.height - 1))

    def action_end(self, last: bool) -> None:
        if self._in_sidebar:
            self.query_one(Sidebar).go_to_end(last)
        else:
            self.pane.files.move(len(self.pane.files.entries) - 1 if last else 0)

    def action_expand(self, expanded: bool) -> None:
        if self._in_sidebar:
            self.query_one(Sidebar).fold(not expanded)
        elif expanded:
            self.pane.expand()
        else:
            self.pane.collapse()

    def on_pane_not_expanded(self, event: Pane.NotExpanded) -> None:
        self.record(f"Can't show {_home(event.folder)}: {event.problem}")

    def on_file_list_previewed(self, event: FileList.Previewed) -> None:
        self.action_quick_look()

    def action_choose(self) -> None:
        """Return: open an item of the sidebar, or rename a file as in Finder."""
        if self._in_sidebar:
            self.query_one(Sidebar).choose()
        else:
            self.action_rename()

    def action_escape(self) -> None:
        """Esc: stop a drag, leave the sidebar, then clear the filter, the selection or the operation."""
        if self.query_one(Sidebar).stop_drag():
            return
        for pane in self.panes:
            if pane.files.drag_paths:
                pane.files.stop_drag()
                self._show_drop(None)
                return
        if self._in_sidebar:
            self.pane.files.focus()
        elif self.pane.end_filter():
            pass
        elif self.pane.files.marked:
            self.pane.files.clear_marks()
        elif self._waiting:
            self._progress.stop = True

    def on_file_list_activated(self, event: FileList.Activated) -> None:
        self.action_open()

    def action_open(self) -> None:
        if self._in_sidebar:
            self.query_one(Sidebar).choose()
            return
        entry = self.pane.files.current
        if entry is None:
            return
        if entry.is_folder:
            self._open_folder(entry.path)
            return
        self._open_file(entry.path)

    def _folder_at_cursor(self) -> Path | None:
        entry = None if self._in_sidebar else self.pane.files.current
        if entry and entry.is_folder:
            return entry.path
        self.record("Choose a folder first")
        return None

    def action_open_behind(self) -> None:
        """Open the folder at the cursor in a tab that doesn't come to the front."""
        if not (folder := self._folder_at_cursor()):
            return
        pane, place = self.pane, Place(folder=folder)
        if self.settings.unique_folders and place in pane.tabs.places:
            self.record(f"Already open: {place.title}")
            return
        self._change_tabs(pane, pane.tabs.adding_behind(place))
        self.record(f"New tab behind this one: {place.title}")

    def action_open_opposite(self) -> None:
        """Open the folder at the cursor in the other pane. The keyboard stays in this one."""
        if folder := self._folder_at_cursor():
            self._show_opposite(self.pane, Place(folder=folder))
            self.record(f"Opened {_home(folder)} in the other pane")

    def _show_opposite(self, pane: Pane, place: Place) -> None:
        """Show a place in the last tab of the pane beside this one, or in the tab there that has it already."""
        if not self.arrangement.dual:
            self.arrangement = replace(self.arrangement, dual=True)
            self._show_arrangement()
        other = next(shown for shown in self.panes if shown is not pane)
        repeats = self.settings.unique_folders and place in other.tabs.places
        tabs = other.tabs.opening(place) if repeats else other.tabs.adding_last(place)
        self._show_tabs(other, tabs.locking(tabs.active, True) if place.locked else tabs)

    def _move_to_other_pane(self, pane: Pane, index: int) -> None:
        """Move a tab, with its lock. The keyboard stays where it is."""
        place = pane.tabs.places[index]
        self._show_opposite(pane, place)
        tabs = pane.tabs.without(index)
        if index == pane.tabs.active:
            self._show_tabs(pane, tabs)
        else:
            self._change_tabs(pane, tabs)
        self.record(f"Moved tab to the other pane: {place.title}")

    @work
    async def _open_file(self, path: Path) -> None:
        problem = await asyncio.to_thread(self._system.open_item, path)
        self.record(f"Can't open “{path.name}”: {problem}" if problem else f"Opened “{path.name}”")

    def action_go_up(self) -> None:
        if self._in_sidebar:
            return
        folder = self.pane.place.folder
        if self.pane.shows_results:
            if entry := self.pane.files.current:
                self._go(Place(folder=entry.path.parent), select=entry.path)
                self.record(f"Opened {_home(entry.path.parent)}")
        elif folder and folder.parent != folder:
            self._go(Place(folder=folder.parent), select=folder)
            self.record(f"Opened {_home(folder.parent)}")

    def action_go_to_folder(self) -> None:
        """Ask for a folder: with the Mac's own dialog in the app, and with a line of text in a terminal."""
        start = self.pane.place.folder or Path.home()
        # The answer must not end up in the filter.
        self.pane.files.focus()
        if host.is_hosted():
            self._send_request(host.choose_folder(start))
        else:
            self._ask_for_folder(start)

    @work
    async def _ask_for_folder(self, start: Path) -> None:
        answer = await self.push_screen_wait(PromptDialog("Go to which folder?", str(start), _check_folder))
        if answer is not None:
            self._go_to(Path(answer).expanduser())

    def on_paste(self, event: events.Paste) -> None:
        folder = host.chosen_folder(event.text)
        if folder and len(self.screen_stack) == 1:
            self._go_to(folder)

    async def on_event(self, event: events.Event) -> None:
        # Links are taken here, before a dialog or the filter gets them as text.
        if isinstance(event, events.Paste) and (path := host.linked_item(event.text)):
            self._show_linked(path)
        else:
            await super().on_event(event)

    @work(exclusive=True, group="link")
    async def _show_linked(self, path: Path) -> None:
        """Show what a link names: a folder, or a file in its folder. A newer link replaces one that is waiting."""
        await self._until_free()
        try:
            folder, item = await asyncio.to_thread(scan.locate, path)
        except FileNotFoundError:
            self.record(f"Can't show {_home(path)}: it doesn't exist")
            return
        except OSError as error:
            self.record(f"Can't show {_home(path)}: {describe(error)}")
            return
        await self._until_free()
        self._point_at(folder, item)

    async def _until_free(self) -> None:
        """Wait until no dialog is open and nothing is being dragged, since both are about the files on the screen."""

        def is_busy() -> bool:
            return len(self.screen_stack) > 1 or any(pane.files.drag_paths for pane in self.panes)

        while is_busy():
            while is_busy():
                await asyncio.sleep(0.1)
            # The command that was chosen runs, or asks something else, before this goes on.
            await asyncio.sleep(0.2)

    def _point_at(self, folder: Path, item: Path | None) -> None:
        """Show the tab that has a folder, or open it in a new one, and put the cursor on an item in it."""
        place = Place(folder=folder)
        showing = [self.pane, self.other] if self.other else [self.pane]
        pane = next((pane for pane in showing if place in pane.tabs.places), self.pane)
        self._active = self.panes.index(pane)
        if not pane.searching:
            # A filter could leave the item out.
            pane.clear_filter()
        pane.files.clear_marks()
        self._show_tabs(pane, pane.tabs.opening(place), item)
        self._mark_active()
        pane.files.focus()
        if item and item.name.startswith(".") and not self.settings.hidden_files:
            self.record(f"Opened {_home(folder)}. “{item.name}” is hidden: ⌘. shows hidden files")
        else:
            self.record(f"Showing {_home(item or folder)}")

    def _go_to(self, folder: Path) -> None:
        self._open_folder(folder)
        self.pane.files.focus()

    def action_next_area(self, step: int) -> None:
        """Go round the sidebar and the panes that are showing."""
        sidebar = self.query_one(Sidebar)
        areas = [area for area in (sidebar, *self.panes) if area.display]
        index = areas.index(sidebar if self._in_sidebar else self.pane)
        area = areas[(index + step) % len(areas)]
        (area.files if isinstance(area, Pane) else area).focus()

    def action_refresh(self) -> None:
        self._refresh_panes()
        self._load_tags()
        self.record("Refreshed")

    def action_dual(self) -> None:
        self.arrangement = replace(self.arrangement, dual=not self.arrangement.dual)
        if not self.arrangement.dual and self._active == 1:
            # Keep the pane that is in use.
            self.arrangement = replace(self.arrangement, panes=self.arrangement.panes[::-1])
            histories = [pane.history for pane in self.panes]
            self._show_arrangement()
            for pane, history in zip(self.panes, reversed(histories), strict=True):
                pane.history = history
            self._show_menu_bar()
        else:
            self._show_arrangement()
        self.record("Showing two panes" if self.arrangement.dual else "Showing one pane")

    def action_split(self) -> None:
        self.arrangement = replace(
            self.arrangement, side_by_side=not self.arrangement.side_by_side, dual=True
        )
        self._show_arrangement()
        self.record("Panes side by side" if self.arrangement.side_by_side else "Panes stacked")

    def action_new_tab(self) -> None:
        entry = self.pane.files.current
        inside = entry and entry.is_folder and entry.path in self.pane.files.marked
        place = Place(folder=entry.path) if inside else self.pane.place
        if not inside and self.settings.unique_folders:
            self.record(f"Already open: {place.title}")
            return
        self._show_tabs(self.pane, self._with_tab(self.pane.tabs, place))
        self.record(f"New tab: {place.title}")

    def action_close_tab(self) -> None:
        self._close_tab(self.pane, self.pane.tabs.active)

    def _close_tab(self, pane: Pane, index: int) -> None:
        tabs, place = pane.tabs, pane.tabs.places[index]
        if place.locked:
            self.record(f"The tab is locked: {place.title}. ⇧⌘T unlocks it")
        elif len(tabs.places) > 1:
            if index == tabs.active:
                self._show_tabs(pane, tabs.closing(index))
            else:
                self._change_tabs(pane, tabs.closing(index))
            self.record(f"Closed tab: {place.title}")

    def action_lock_tab(self) -> None:
        self._toggle_lock(self.pane, self.pane.tabs.active)

    def _toggle_lock(self, pane: Pane, index: int) -> None:
        place = pane.tabs.places[index]
        self._change_tabs(pane, pane.tabs.locking(index, not place.locked))
        self.record(f"{'Unlocked' if place.locked else 'Locked'} tab: {place.title}")

    def _change_tabs(self, pane: Pane, tabs: PaneTabs) -> None:
        """Change the tabs of a pane, with the active one still in front."""
        self._keep_tabs(pane, tabs)
        pane.move_tab(tabs)
        self._show_menu_bar()

    def action_previous_tab(self) -> None:
        self._show_tabs(self.pane, self.pane.tabs.showing(self.pane.tabs.active - 1))

    def action_next_tab(self) -> None:
        self._show_tabs(self.pane, self.pane.tabs.showing(self.pane.tabs.active + 1))

    def action_move_tab(self, step: int) -> None:
        self._change_tabs(self.pane, self.pane.tabs.moving(step))

    def action_back(self) -> None:
        """Show the place that was in this pane before."""
        history = self.pane.history
        if history.earlier:
            self._revisit(history.earlier[-1], history.going_back(self.pane.place))

    def action_forward(self) -> None:
        history = self.pane.history
        if history.later:
            self._revisit(history.later[-1], history.going_forward(self.pane.place))

    def _revisit(self, place: Place, history: History) -> None:
        """Go to the tab that has a place, or show it in the active one."""
        tabs = self.pane.tabs
        self._show_tabs(
            self.pane, tabs.opening(place) if place in tabs.places else tabs.going_to(place), history=history
        )
        self.record(f"Showing {_home(place.folder) if place.folder else place.title}")

    def action_filter(self) -> None:
        self.pane.start_filter()

    def action_find(self) -> None:
        self.pane.start_search(everywhere=False)

    def action_find_everywhere(self) -> None:
        self.pane.start_search(everywhere=True)

    def action_toggle_mark(self) -> None:
        if not self._in_sidebar:
            self.pane.files.toggle_mark(self.pane.files.cursor)

    def action_select_all(self) -> None:
        if not self._in_sidebar:
            self.pane.files.mark_all()

    def action_command_held(self, held: bool) -> None:
        self.command_held = held

    # ---------- Views, favorites and tags ----------

    def action_sidebar(self) -> None:
        sidebar = self.query_one(Sidebar)
        if sidebar.has_focus:
            self.pane.files.focus()
        sidebar.display = not sidebar.display
        self._save_settings(sidebar=sidebar.display)

    def on_sidebar_folded(self, event: Sidebar.Folded) -> None:
        self._save_settings(collapsed=self.settings.collapsed ^ {event.section})
        self._show_sidebar()

    @work
    async def action_views(self) -> None:
        names = list(self.library.views)
        if not names:
            self.record("There are no saved Views")
            return
        current = names.index(self.view) if self.view in names else 0
        choice = await self.push_screen_wait(ListDialog("Views", names, current))
        if choice is not None:
            self._open_view(names[choice])

    def _open_view(self, name: str) -> None:
        view = self.library.views.get(name)
        if view is None:
            return
        self.arrangement, self.view = view, name
        self._show_arrangement()
        self.record(f"Opened the View “{name}”")
        self.pane.files.focus()

    @work
    async def on_sidebar_menu_asked(self, event: Sidebar.MenuAsked) -> None:
        item = event.item
        if item.is_favorite:
            await self._show_favorite_menu(event)
            return
        if item.kind != "view":
            return
        choice = await self.push_screen_wait(
            ListDialog(item.title, ["Save", "Rename…", "Duplicate", "Delete…"], at=(event.x, event.y))
        )
        if choice == 0:
            await self._save_view(item.title)
        elif choice == 1:
            await self._rename_view(item)
        elif choice == 2:
            self._change_library(
                lambda library: library.duplicating(item.title), f"Duplicated the View “{item.title}”"
            )
        elif choice == 3:
            await self._remove_from_sidebar(item)

    async def _show_favorite_menu(self, event: Sidebar.MenuAsked) -> None:
        sidebar, item = self.query_one(Sidebar), event.item
        rows = ["Open"]
        rows += ["Move up"] if sidebar.beside(item, -1) else []
        rows += ["Move down"] if sidebar.beside(item, 1) else []
        rows.append("Remove…")
        choice = await self.push_screen_wait(ListDialog(item.title, rows, at=(event.x, event.y)))
        match rows[choice] if choice is not None else "":
            case "Open":
                self.on_sidebar_chosen(Sidebar.Chosen(item))
            case "Move up":
                sidebar.shift(item, -1)
            case "Move down":
                sidebar.shift(item, 1)
            case "Remove…":
                await self._remove_from_sidebar(item)

    def on_sidebar_reordered(self, event: Sidebar.Reordered) -> None:
        item, target = event.item, event.target
        if item.kind == "view":
            self._change_library(
                lambda library: library.moving_view(item.title, target.title),
                f"Moved the View “{item.title}”",
            )
        elif item.kind == "tag":
            listed = [other.title for other in self.query_one(Sidebar).items if other.kind == "tag"]
            self._change_library(
                lambda library: library.moving_tag(item.title, target.title, listed),
                f"Moved the tag “{item.title}”",
            )
        elif item.path and target.path:
            path, place = item.path, target.path
            self._change_library(
                lambda library: library.moving(path, place), f"Moved the favorite “{item.title}”"
            )

    def on_sidebar_chosen(self, event: Sidebar.Chosen) -> None:
        item = event.item
        if item.kind == "view":
            self._open_view(item.title)
        elif item.kind == "file" and item.path:
            self._open_file(item.path)
            return
        elif item.folder:
            # Favorites always open in the first pane, which is the left or the top one.
            self._active = 0
            self._mark_active()
            self._open_folder(item.folder)
        else:
            self._go(Place(tag=item.title))
            self.record(f"Showing the tag “{item.title}”")
        self.pane.files.focus()

    def action_update_view(self) -> None:
        """Save the open tabs in the current View, or ask for a name if there is none."""
        if self.view:
            self._store_view(self.view)
        else:
            self.action_save_view()

    @work
    async def action_save_view(self) -> None:
        name = await self.push_screen_wait(
            PromptDialog("Save the open tabs as a View", self.view, _check_view_name)
        )
        if name is not None:
            await self._save_view(name.strip())

    async def _save_view(self, name: str) -> None:
        """Save the open tabs under a name. This asks before replacing a View other than the current one."""
        if name in self.library.views and name != self.view:
            choices = [Choice("r", "Replace it", True), Choice("n", "Don't save", False)]
            if not await self.push_screen_wait(
                ChoiceDialog(f"Replace the View “{name}” with the open tabs?", "", choices)
            ):
                return
        self._store_view(name)

    def _store_view(self, name: str) -> None:
        self.view = name
        self._change_library(
            lambda library: library.saving(name, self.arrangement), f"Saved the View “{name}”"
        )

    def action_favorite(self) -> None:
        """Add the selected folders and files to their sections, or the open folder if it is empty."""
        if self._in_sidebar:
            return
        chosen = self.pane.files.chosen
        folders = [entry.path for entry in chosen if entry.is_folder]
        files = [entry.path for entry in chosen if not entry.is_folder]
        if not chosen and self.pane.folder:
            folders = [self.pane.folder]
        if folders or files:
            self._change_library(
                lambda library: library.adding_favorites(folders).adding_files(files),
                f"Added {count_text(folders + files)} to favorites",
            )

    async def _rename_view(self, item: Item) -> None:
        def check(name: str) -> str:
            taken = name.strip() != item.title and name.strip() in self.library.views
            return f"There is already a View called “{name.strip()}”" if taken else _check_view_name(name)

        name = await self.push_screen_wait(PromptDialog(f"Rename the View “{item.title}”", item.title, check))
        if name is None or name.strip() == item.title:
            return
        name = name.strip()
        if self.view == item.title:
            self.view = name
        try:
            self._change_library(
                lambda library: library.renaming(item.title, name),
                f"Renamed the View “{item.title}” to “{name}”",
            )
        except NameTaken:
            self.record(f"There is already a View called “{name}”")

    async def _remove_from_sidebar(self, item: Item) -> None:
        if item.kind not in {"view", "folder", "file"}:
            return
        what = "View" if item.kind == "view" else "favorite"
        choices = [Choice("y", f"Remove the {what}", True), Choice("n", "Keep it", False)]
        detail = "No files are deleted."
        if not await self.push_screen_wait(
            ChoiceDialog(f"Remove the {what} “{display(item.title)}”?", detail, choices)
        ):
            return
        if item.kind == "view":
            self._change_library(
                lambda library: library.without_view(item.title), f"Removed the View “{item.title}”"
            )
        elif item.path:
            path, is_file = item.path, item.kind == "file"
            self._change_library(
                lambda library: library.without_file(path) if is_file else library.without_favorite(path),
                f"Removed “{item.title}” from favorites",
            )

    # ---------- Settings ----------

    def _use_layout(self, pane: Pane, layout) -> None:
        self._save_settings(**vars(self.settings.with_layout(pane.key, layout)))
        for shown in self.panes:
            shown.rearrange()

    def action_columns(self) -> None:
        pane = self.pane

        def switch(name: str) -> Switch:
            return Switch(
                TITLES[name],
                lambda: name in self.settings.layout_for(pane.key).columns,
                lambda: self._use_layout(pane, self.settings.layout_for(pane.key).toggled(name)),
            )

        self.push_screen(
            SwitchesDialog(
                "Columns", [*(switch(name) for name in COLUMNS if name != "name"), self._same_columns()]
            )
        )

    def _same_columns(self) -> Switch:
        def toggle() -> None:
            self._save_settings(same_columns=not self.settings.same_columns)
            for pane in self.panes:
                pane.rearrange()

        return Switch("Use the same columns in every folder", lambda: self.settings.same_columns, toggle)

    def action_settings(self) -> None:
        self.push_screen(
            SwitchesDialog(
                "Settings",
                [
                    Switch(
                        "Ask before moving to the Trash",
                        lambda: self.settings.confirm_delete,
                        self.action_confirm_delete,
                    ),
                    Switch(
                        "Prevent duplicate folders in a pane",
                        lambda: self.settings.unique_folders,
                        self._toggle_unique_folders,
                    ),
                    self._same_columns(),
                    Switch("Show hidden files", lambda: self.settings.hidden_files, self.action_hidden),
                ],
            )
        )

    def _toggle_unique_folders(self) -> None:
        self._save_settings(unique_folders=not self.settings.unique_folders)
        self._show_arrangement()
        self.record(f"Preventing duplicate folders: {'on' if self.settings.unique_folders else 'off'}")

    def action_confirm_delete(self) -> None:
        self._save_settings(confirm_delete=not self.settings.confirm_delete)
        self.record(f"Asking before moving to the Trash: {'on' if self.settings.confirm_delete else 'off'}")

    def action_hidden(self) -> None:
        self._save_settings(hidden_files=not self.settings.hidden_files)
        for pane in self.panes:
            pane.rearrange()
            if pane.searching:
                # A search leaves out what is in hidden folders.
                pane.reload()
        self.record(f"Hidden files {'shown' if self.settings.hidden_files else 'hidden'}")

    @work
    async def action_commands(self) -> None:
        action = await self.push_screen_wait(CommandsDialog(COMMANDS))
        if not action:
            return
        if isinstance(self.focused, Input) and action in _TEXT_KEYS:
            # Choosing a command by name isn't editing the filter.
            self.screen.set_focus(self.pane.files)
        await self.run_action(action)

    # ---------- File operations ----------

    def _chosen(self) -> list[Path]:
        """The items a command works on. The sidebar never stands for files."""
        if self._in_sidebar:
            return []
        chosen = [entry.path for entry in self.pane.files.chosen]
        listed = set(chosen)
        # An expanded folder brings its contents along.
        return [path for path in chosen if listed.isdisjoint(path.parents)]

    def action_copy_path(self, style: str) -> None:
        """Put the paths or names of the selected items on the clipboard, one per line."""
        if self._in_sidebar:
            item = self.query_one(Sidebar).selected
            paths = [item.path] if item and item.path else []
        else:
            paths = [entry.path for entry in self.pane.files.chosen]
        if not paths:
            self.record("Select something to copy its path or name")
            return
        home = Path.home()
        written = {
            "tilde": _home,
            "home": lambda path: short(path, home, "$HOME"),
            "shell": lambda path: shell_path(path, home),
            "name": lambda path: path.name or "/",
        }[style]
        lines = [written(path) for path in paths]
        if self._system.copy_text("\n".join(lines)):
            what = lines[0] if len(lines) == 1 else f"{len(lines)} {'names' if style == 'name' else 'paths'}"
            self.record(f"On the clipboard: {what}")
        else:
            self.record("Can't use the clipboard")

    def action_copy(self) -> None:
        self._transfer(self._chosen(), moving=False)

    def action_move(self) -> None:
        self._transfer(self._chosen(), moving=True)

    @work
    async def _transfer(self, sources: list[Path], moving: bool, folder: Path | None = None) -> None:
        if not sources:
            return
        if folder is None and self.other:
            folder = self.other.folder
            if folder is None:
                shown = "search results" if self.other.shows_results else "a tag"
                self.record(f"The other pane shows {shown}, not a folder")
                return
        if folder is None:
            verb = "Move" if moving else "Copy"
            start = str(self.pane.place.folder or Path.home())
            answer = await self.push_screen_wait(
                PromptDialog(f"{verb} {count_text(sources)} to which folder?", start, _check_folder)
            )
            if answer is None:
                return
            folder = Path(answer).expanduser()
        destination = folder
        self._start(lambda: self._run_transfer(sources, destination, moving))

    async def _run_transfer(self, sources: list[Path], folder: Path, moving: bool) -> None:
        def prepare() -> list[Step] | None:
            target = folder.resolve(strict=True)
            resolved = [path.parent.resolve(strict=True) / path.name for path in sources]
            for path in resolved:
                path.lstat()
            return plan(
                resolved,
                target,
                moving,
                exists=os.path.lexists,
                is_folder=lambda path: path.is_dir() and not path.is_symlink(),
                ask=self._ask_from_thread(len(resolved)),
            )

        try:
            steps = await asyncio.to_thread(prepare)
        except PlanError as error:
            self.record(str(error))
            return
        except OSError as error:
            self.record(f"Can't {'move' if moving else 'copy'} to {_home(folder)}: {describe(error)}")
            return
        if steps is None:
            self.record("Move cancelled" if moving else "Copy cancelled")
            return
        if not steps:
            self.record("Nothing to move" if moving else "Nothing to copy")
            return
        work_on = self._operations.move if moving else self._operations.copy
        outcome = await asyncio.to_thread(work_on, steps, self._progress)
        self._finish(
            outcome, "Moved" if moving else "Copied", [step.source for step in steps], f" to {_home(folder)}"
        )

    def action_duplicate(self) -> None:
        """Copy the selected items beside themselves. The cursor goes to the first copy."""
        sources = self._chosen()
        if not sources:
            self.record("Select something to duplicate")
            return

        async def run() -> None:
            steps = await asyncio.to_thread(
                plan_duplicates,
                sources,
                exists=os.path.lexists,
                is_folder=lambda path: path.is_dir() and not path.is_symlink(),
            )
            outcome = await asyncio.to_thread(self._operations.copy, steps, self._progress)
            first = outcome.changes[0].after if outcome.changes else None
            self._finish(outcome, "Duplicated", sources, "", select=first)

        self._start(run)

    def _ask_from_thread(self, count: int) -> Callable[[Path, Path], Answer | None]:
        """Asks about name conflicts from an operation's thread, which waits for the answer."""
        remembered: list[Answer] = []

        def ask(source: Path, target: Path) -> Answer | None:
            if remembered:
                return remembered[0]
            choices = [
                Choice("k", "Keep both", (Answer.KEEP_BOTH, False)),
                Choice("s", "Skip", (Answer.SKIP, False)),
                Choice("r", "Replace (the one there goes to the Trash)", (Answer.REPLACE, False)),
            ]
            if count > 1:
                choices += [
                    Choice("K", "Keep both, for all", (Answer.KEEP_BOTH, True)),
                    Choice("S", "Skip all", (Answer.SKIP, True)),
                    Choice("R", "Replace all", (Answer.REPLACE, True)),
                ]
            dialog = ChoiceDialog(
                f"“{display(target.name)}” is already there", f"In {display(_home(target.parent))}", choices
            )
            result: Future = Future()
            self._question = result
            if self._progress.stop:
                return None
            self.call_from_thread(
                self.push_screen, dialog, lambda value: result.done() or result.set_result(value)
            )
            value = result.result()
            if value is None:
                return None
            answer, for_all = value
            if for_all:
                remembered.append(answer)
            return answer

        return ask

    @work
    async def action_trash(self) -> None:
        if self._in_sidebar:
            if item := self.query_one(Sidebar).selected:
                await self._remove_from_sidebar(item)
            return
        paths = self._chosen()
        if not paths:
            return
        if self.settings.confirm_delete:
            choices = [Choice("y", "Move to the Trash", True), Choice("n", "Cancel", False)]
            if not await self.push_screen_wait(
                ChoiceDialog(f"Move {count_text(paths)} to the Trash?", "", choices)
            ):
                return

        async def run() -> None:
            outcome = await asyncio.to_thread(self._operations.trash, paths, self._progress)
            self._finish(outcome, "Moved", paths, " to the Trash")

        self._start(run)

    @work
    async def action_delete(self) -> None:
        """Delete without the Trash. This always asks, whatever the settings say."""
        paths = self._chosen()
        if not paths:
            return
        choices = [Choice("n", "Cancel", False), Choice("y", "Delete immediately", True)]
        detail = "This doesn't use the Trash and can't be undone."
        if not await self.push_screen_wait(
            ChoiceDialog(f"Delete {count_text(paths)} for good?", detail, choices)
        ):
            return

        async def run() -> None:
            outcome = await asyncio.to_thread(self._operations.delete, paths, self._progress)
            self._finish(outcome, "Deleted", paths, " for good", can_undo=False)

        self._start(run)

    @work
    async def action_rename(self) -> None:
        if self._in_sidebar:
            item = self.query_one(Sidebar).selected
            if item and item.kind == "view":
                await self._rename_view(item)
            return
        entry = self.pane.files.current
        if entry is None:
            return
        source = entry.path

        def check(name: str) -> str:
            try:
                check_name(name)
            except PlanError as error:
                return str(error)
            taken = not same_name(name, source.name) and os.path.lexists(source.with_name(name))
            return "Something with that name is already there" if taken else ""

        stem = None if entry.is_folder else len(source.stem)
        name = await self.push_screen_wait(
            PromptDialog(f"Rename “{display(source.name)}”", source.name, check, stem)
        )
        if name is None or name == source.name:
            return
        self._simple_change(
            lambda: self._operations.rename(source, source.with_name(name)),
            f"Renamed “{source.name}” to “{name}”",
        )

    def action_new_folder(self) -> None:
        self._create("folder", "untitled folder", self._operations.create_folder)

    def action_new_file(self) -> None:
        self._create("file", "untitled.txt", self._operations.create_file)

    @work
    async def _create(self, what: str, suggested: str, create: Callable[[Path], Change]) -> None:
        parent = self.pane.folder
        if self._in_sidebar:
            return
        if parent is None:
            self.record(f"Open a folder to make a new {what} in it")
            return

        def check(name: str) -> str:
            try:
                check_name(name)
            except PlanError as error:
                return str(error)
            return "Something with that name is already there" if os.path.lexists(parent / name) else ""

        stem = len(Path(suggested).stem)
        name = await self.push_screen_wait(PromptDialog(f"New {what}", suggested, check, stem))
        if name is not None:
            self._simple_change(lambda: create(parent / name), f"Created the {what} “{name}”")

    def _simple_change(self, change: Callable[[], Change], done: str) -> None:
        async def run() -> None:
            try:
                result = await asyncio.to_thread(change)
            except OSError as error:
                self.record(f"That didn't work: {describe(error)}")
                return
            self._undo.append([result])
            self.record(done)
            self._refresh_panes(result.after)

        self._start(run)

    def action_undo(self) -> None:
        async def run() -> None:
            if not self._undo:
                self.record("Nothing to undo")
                return
            changes = self._undo.pop()
            outcome = await asyncio.to_thread(self._operations.undo, changes, self._progress)
            left = [change for change in changes if change not in outcome.changes]
            for problem in outcome.problems:
                self.record(f"Can't undo {problem}")
            if left and changes is self._stuck and outcome.problems and not outcome.changes:
                self._stuck = None
                self.record("Skipped it. Undo now goes on with the change before it")
            elif left:
                self._undo.append(left)
                self._stuck = left if outcome.problems else None
                if outcome.problems:
                    self.record("Undo again to retry, or to skip it if it still can't be undone")
            if outcome.changes:
                names = [change.before or change.after for change in outcome.changes]
                kind = {"copy": "copying", "move": "moving", "trash": "deleting", "create": "creating"}[
                    changes[0].kind
                ]
                self.record(f"Undid {kind} {count_text(names)}")
            self._refresh_panes()

        self._start(run)

    @work
    async def action_download(self) -> None:
        chosen = self._chosen()
        if not chosen:
            return

        async def run() -> None:
            files = await asyncio.to_thread(scan.online_only_files, chosen, lambda: self._progress.stop)
            if not files:
                self.record("Nothing to download: it is all on this Mac")
                return
            outcome = await asyncio.to_thread(self._operations.download, files, self._progress)
            for problem in outcome.problems:
                self.record(f"Can't download {problem}")
            done = self._progress.done - len(outcome.problems)
            self.record(f"Downloaded {done} of {len(files)} online-only files")
            self._refresh_panes()

        self._start(run)

    @work
    async def action_reveal(self) -> None:
        chosen = self._chosen() or ([self.pane.folder] if self.pane.folder else [])
        if chosen:
            problem = await asyncio.to_thread(self._system.reveal, chosen[0])
            self.record(
                f"Can't show it in Finder: {problem}" if problem else f"Showed “{chosen[0].name}” in Finder"
            )

    def action_quick_look(self) -> None:
        paths = self._chosen()
        if not paths:
            return
        if host.is_hosted():
            self._send_request(host.quick_look(paths))
        else:
            self._system.quick_look(paths[: host.QUICK_LOOK_LIMIT])
        self.record(f"Quick Look: {count_text(paths)}")

    def action_preview(self, step: int) -> None:
        """Go to the previous or next item and preview that one, while the Quick Look panel has the keyboard."""
        files = self.pane.files
        before = files.chosen
        files.move(files.cursor + step)
        if files.current and files.chosen != before:
            self._send_request(host.quick_look([files.current.path]))

    @work(exclusive=True, group="info")
    async def action_info(self) -> None:
        """Show what is known about the item at the cursor, or about a favorite in the sidebar."""
        item = self.query_one(Sidebar).selected if self._in_sidebar else self.pane.files.current
        if item is None or item.path is None:
            self.record("Choose a file or folder first")
            return
        path = item.path
        try:
            rows, contents = await asyncio.to_thread(info.facts, path, self._cloud)
        except OSError as error:
            self.record(f"Can't show info about “{path.name}”: {describe(error)}")
            return
        self.push_screen(InfoDialog(path.name or "/", rows, contents))

    def _send_request(self, title: str) -> None:
        """Ask the Mac app for something."""
        self._write_terminal(host.title_sequence(title))
        # The title now holds the request, so the next report has to be sent again.
        self._sent_title = ""
        self._report()

    def _finish(
        self,
        outcome: Outcome,
        verb: str,
        asked: list[Path],
        ending: str,
        can_undo: bool = True,
        select: Path | None = None,
    ) -> None:
        if outcome.changes:
            if can_undo:
                self._undo.append(outcome.changes)
            self.record(
                f"{verb} {count_text([change.before or change.after for change in outcome.changes])}{ending}"
            )
        for problem in outcome.problems:
            self.record(f"Not {verb.lower()}: {problem}")
        if outcome.cancelled:
            self.record(f"Stopped after {len(outcome.changes)} of {len(asked)} items")
        for pane in self.panes:
            pane.files.marked -= {change.before for change in outcome.changes if change.before}
        self._refresh_panes(select)

    # ---------- One change at a time ----------

    def _start(self, job: Callable[[], Awaitable[None]]) -> None:
        self._waiting += 1
        self._jobs.put_nowait(job)

    @work(group="jobs")
    async def _work_through_jobs(self) -> None:
        while True:
            job = await self._jobs.get()
            self._progress = Progress()
            try:
                await job()
            except OSError as error:
                self.record(f"That didn't work: {describe(error)}")
            finally:
                self._waiting -= 1
                self._describe_selection()

    # ---------- Dragging ----------

    def on_file_list_dragging(self, event: FileList.Dragging) -> None:
        target = self._drop_target(event.x, event.y)
        self._show_drop(event if target else None)
        verb = "Copy" if self.command_held else "Move"
        paths = event.files.drag_paths
        if paths:
            place = f" to {display(target.name or '/')}" if target else ""
            self.status.show_selection(f"{verb} {count_text(paths)}{place}")

    def on_file_list_dropped(self, event: FileList.Dropped) -> None:
        paths = event.files.drag_paths
        event.files.stop_drag()
        self._show_drop(None)
        target = self._drop_target(event.x, event.y)
        if target and paths and not (not event.copy and all(path.parent == target for path in paths)):
            self._transfer(paths, moving=not event.copy, folder=target)
        self._describe_selection()

    def _widget_at(self, x: int, y: int):
        try:
            return self.screen.get_widget_at(x, y)[0]
        except NoMatches:
            return None

    def _drop_target(self, x: int, y: int) -> Path | None:
        """The folder under the pointer: a folder row, the one a row is in, a pane, a tab or a favorite."""
        widget = self._widget_at(x, y)
        if isinstance(widget, Sidebar):
            row = widget.row_at(y)
            return widget.items[row].folder if row is not None else None
        pane = next((pane for pane in self.panes if widget and pane in widget.ancestors), None)
        if pane is None:
            return None
        if isinstance(widget, TabStrip):
            index = widget.index_at(x, y)
            return pane.tabs.places[index].folder if index is not None else None
        if isinstance(widget, FileList):
            row = widget.row_at(y)
            if row is not None:
                entry = widget.entries[row]
                if entry.is_folder and not any(entry.path in shown.files.drag_paths for shown in self.panes):
                    return entry.path
                if entry.depth:
                    return entry.path.parent
        return pane.folder

    def _show_drop(self, event: FileList.Dragging | None) -> None:
        """Highlight what the items would be dropped on."""
        widget = self._widget_at(event.x, event.y) if event else None
        sidebar = self.query_one(Sidebar)
        sidebar.drop_row = sidebar.row_at(event.y) if event and widget is sidebar else None
        sidebar.refresh()
        for pane in self.panes:
            pane.strip.drop_index = (
                pane.strip.index_at(event.x, event.y) if event and widget is pane.strip else None
            )
            pane.strip.refresh()
            row = pane.files.row_at(event.y) if event and widget is pane.files else None
            pane.files.drop_row = row if row is not None and pane.files.entries[row].is_folder else None
            pane.files.refresh()

    # ---------- Quitting ----------

    def action_close_app(self) -> None:
        """⌘Q and the window's close button work with a dialog open. Closing it answers "cancel"."""
        if isinstance(self.screen, ModalScreen):
            self.screen.dismiss(None)
        self.call_after_refresh(self.action_quit)

    @work
    async def action_quit(self) -> None:
        if self._waiting:
            choices = [Choice("n", "Keep working", False), Choice("y", "Stop and quit", True)]
            detail = "Items that are finished stay where they are. Unfinished copies are removed."
            if not await self.push_screen_wait(
                ChoiceDialog("Files are still being changed", detail, choices)
            ):
                return
            self._progress.stop = True
            while not self._jobs.empty():
                self._jobs.get_nowait()
                self._waiting -= 1
            while self._waiting:
                await asyncio.sleep(0.05)
        try:
            self._store.save_session(self.arrangement, self.view)
        except OSError as error:
            self.record(f"Can't save the open tabs: {describe(error)}")
        self.exit()


_APP_ACTIONS = {action.partition("(")[0] for action, *_ in COMMANDS} | {
    "cursor",
    "extend",
    "reorder",
    "preview",
    "expand",
    "page",
    "end",
    "choose",
    "escape",
}

# Their keys edit text while the filter has the keyboard.
_TEXT_KEYS = {"copy", "move", "trash", "delete"}


def _check_view_name(name: str) -> str:
    return "" if name.strip() else "Enter a name"


def _check_folder(text: str) -> str:
    path = Path(text).expanduser() if text.strip() else None
    return "" if path and path.is_absolute() and path.is_dir() else "That folder doesn't exist"


def _home(path: Path) -> str:
    return short(path, Path.home())
