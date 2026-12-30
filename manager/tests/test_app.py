"""Tests that drive the whole app with keys and the mouse."""

import asyncio
import json
import re
from pathlib import Path
from urllib.parse import quote

import pytest
from rich.color import Color
from textual import events
from textual._xterm_parser import XTermParser

from devfiles import __version__, host, macos, pane
from devfiles.app import COMMANDS, DevFilesApp
from devfiles.core.entries import Tag
from devfiles.dialogs import (
    ChoiceDialog,
    CommandList,
    CommandsDialog,
    InfoDialog,
    ListDialog,
    PromptDialog,
    SwitchesDialog,
)
from devfiles.menubar import MenuBar
from devfiles.pane import TabStrip
from devfiles.sidebar import Sidebar
from devfiles.store import Settings, Store

PROTOCOL = json.loads((Path(__file__).parents[2] / "protocol/keys.json").read_text())
SIZE = (150, 40)


@pytest.fixture
def places(tmp_path):
    left, right = tmp_path / "left", tmp_path / "right"
    (left / "sub").mkdir(parents=True)
    right.mkdir()
    for name in ("a.txt", "b.txt", "c.txt"):
        (left / name).write_text(name)
    (left / "sub/inner.txt").write_text("inner")
    return left.resolve(), right.resolve()


@pytest.fixture
def make(tmp_path, places, operations, system):
    config = tmp_path / "config"

    def build(session=True):
        if session and not (config / "session.json").exists():
            config.mkdir(exist_ok=True)
            panes = [{"tabs": [{"folder": str(path)}], "active": 0} for path in places]
            (config / "session.json").write_text(json.dumps({"panes": panes}))
        return DevFilesApp(
            config=config,
            operations=operations,
            find_tags=lambda: [Tag("Red", 6)],
            system=system,
            cloud=tmp_path / "cloud",
        )

    return build


async def settle(app, pilot):
    """Wait until files are listed and operations are finished, unless a question is open."""
    for _ in range(300):
        await pilot.pause()
        busy = [worker for worker in app.workers if worker.group == "load" and not worker.is_finished]
        if not busy and (not app._waiting or len(app.screen_stack) > 1):
            await pilot.pause()
            return
        await asyncio.sleep(0.01)
    raise AssertionError("The app is still busy")


async def press(app, pilot, *keys):
    for key in keys:
        await pilot.press(key)
        await settle(app, pilot)


def listed(app, index=0):
    return [entry.name for entry in app.panes[index].files.entries]


def last(app):
    return app.status.actions[-1] if app.status.actions else ""


async def test_starts_with_the_last_tabs_and_shows_the_version(make):
    app = make()
    async with app.run_test(size=SIZE) as pilot:
        await settle(app, pilot)
        assert listed(app) == ["sub", "a.txt", "b.txt", "c.txt"]
        assert listed(app, 1) == []
        version = app.query_one("#version")
        assert str(version.render()) == f"DevFiles {__version__}"
        assert version.region.bottom_right == (SIZE[0] - 1, SIZE[1])
        assert app.status.size.height == 2


async def test_arrows(make):
    app = make()
    async with app.run_test(size=SIZE) as pilot:
        await settle(app, pilot)
        files = app.pane.files
        for key, cursor in [("down", 1), ("end", 3), ("down", 3), ("up", 2), ("home", 0), ("up", 0)]:
            await press(app, pilot, key)
            assert files.cursor == cursor, key
        await press(app, pilot, "shift+down", "shift+down")
        assert len(files.marked) == 3
        await press(app, pilot, "escape")
        assert not files.marked


@pytest.mark.parametrize("open_key", ["super+enter", "ctrl+down", "super+down", "super+o"])
@pytest.mark.parametrize("up_key", ["ctrl+up", "super+up"])
async def test_open_and_go_up(make, places, system, open_key, up_key):
    app = make()
    async with app.run_test(size=SIZE) as pilot:
        await settle(app, pilot)
        await press(app, pilot, open_key)
        assert [place.folder for place in app.pane.tabs.places] == [places[0], places[0] / "sub"]
        assert app.pane.tabs.active == 1
        await press(app, pilot, open_key)
        assert system.opened == [places[0] / "sub/inner.txt"]
        await press(app, pilot, up_key)
        assert app.pane.place.folder == places[0]
        assert app.pane.files.current.name == "sub"


async def test_copy_move_and_undo(make, places):
    left, right = places
    app = make()
    async with app.run_test(size=SIZE) as pilot:
        await settle(app, pilot)
        await press(app, pilot, "down", "alt+super+right")
        assert listed(app, 1) == ["a.txt"]
        assert (left / "a.txt").exists()
        assert last(app).endswith(f"Copied “a.txt” to {right}")
        await press(app, pilot, "down", "shift+down", "super+right")
        assert listed(app, 1) == ["a.txt", "b.txt", "c.txt"]
        assert listed(app) == ["sub", "a.txt"]
        await press(app, pilot, "super+u")
        assert listed(app) == ["sub", "a.txt", "b.txt", "c.txt"]
        await press(app, pilot, "super+z")
        assert listed(app, 1) == []
        await press(app, pilot, "super+u")
        assert last(app).endswith("Nothing to undo")


@pytest.mark.parametrize(
    ("key", "expected"),
    [
        ("k", {"a.txt": "old", "a 2.txt": "a.txt"}),
        ("s", {"a.txt": "old"}),
        ("r", {"a.txt": "a.txt"}),
        ("escape", {"a.txt": "old"}),
    ],
)
async def test_name_conflicts_ask(make, places, system, key, expected):
    _, right = places
    (right / "a.txt").write_text("old")
    app = make()
    async with app.run_test(size=SIZE) as pilot:
        await settle(app, pilot)
        await press(app, pilot, "down", "alt+super+left")
        assert isinstance(app.screen, ChoiceDialog)
        await press(app, pilot, key)
        assert {path.name: path.read_text() for path in right.iterdir()} == expected
        assert len(list(system.bin.iterdir())) == (key == "r")


async def test_one_answer_for_all_conflicts(make, places):
    _, right = places
    for name in ("a.txt", "b.txt", "c.txt"):
        (right / name).write_text("old")
    app = make()
    async with app.run_test(size=SIZE) as pilot:
        await settle(app, pilot)
        await press(app, pilot, "super+a", "alt+super+left", "S")
        assert listed(app, 1) == ["sub", "a.txt", "b.txt", "c.txt"]
        assert (right / "a.txt").read_text() == "old"


async def test_delete_asks_unless_turned_off(make, places, system):
    app = make()
    async with app.run_test(size=SIZE) as pilot:
        await settle(app, pilot)
        await press(app, pilot, "down", "backspace")
        assert isinstance(app.screen, ChoiceDialog)
        await press(app, pilot, "n")
        assert "a.txt" in listed(app)
        await press(app, pilot, "delete", "y")
        assert "a.txt" not in listed(app)
        await press(app, pilot, "f31", "f30")
        assert len(app.screen_stack) == 1
        assert listed(app) == ["sub", "c.txt"]
        assert len(list(system.bin.iterdir())) == 2
        await press(app, pilot, "super+u", "super+u")
        assert listed(app) == ["sub", "a.txt", "b.txt", "c.txt"]
    assert not make().settings.confirm_delete


async def test_one_pane_asks_where_to(make, places):
    left, _ = places
    app = make()
    async with app.run_test(size=SIZE) as pilot:
        await settle(app, pilot)
        await press(app, pilot, "f25", "down", "alt+super+right")
        assert isinstance(app.screen, PromptDialog)
        await pilot.press("enter")
        await settle(app, pilot)
        assert (left / "a 2.txt").read_text() == "a.txt"


async def test_rename_and_new_folder(make, places):
    left, _ = places
    app = make()
    async with app.run_test(size=SIZE) as pilot:
        await settle(app, pilot)
        await press(app, pilot, "down", "enter")
        # The name is selected without its extension.
        await press(app, pilot, "z", "enter")
        assert (left / "z.txt").read_text() == "a.txt"
        assert app.pane.files.current.name == "z.txt"
        await press(app, pilot, "shift+super+r", "b", "enter")
        assert isinstance(app.screen, PromptDialog)
        await press(app, pilot, "escape", "super+n", "N", "enter")
        assert (left / "N").is_dir()
        await press(app, pilot, "super+u", "super+u")
        assert listed(app) == ["sub", "a.txt", "b.txt", "c.txt"]


async def test_views(make, places, tmp_path):
    left, right = places
    app = make()
    async with app.run_test(size=SIZE) as pilot:
        await settle(app, pilot)
        await press(app, pilot, "ctrl+down", "alt+super+s", "W", "enter")
        assert app.view == "W"
        await press(app, pilot, "super+w", "tab", "ctrl+up", "alt+super+s", "super+a", "V", "enter")
        assert list(app.library.views) == ["W", "V"]
        await press(app, pilot, "shift+super+v")
        assert isinstance(app.screen, ListDialog)
        await press(app, pilot, "up", "enter")
        assert app.view == "W"
        assert [place.folder for place in app.panes[0].tabs.places] == [left, left / "sub"]
        assert app.panes[1].place.folder == right
        await press(app, pilot, "tab", "home", "down", "shift+super+r", "super+a", "X", "enter")
        assert list(app.library.views) == ["X", "V"] and app.view == "X"
        assert "View: X" in str(app.query_one("#view-name").render())
        await press(app, pilot, "backspace", "y")
        assert list(app.library.views) == ["V"]
    assert list(make().library.views) == ["V"]


async def test_a_view_with_a_missing_folder_still_opens(make, places):
    left, _ = places
    app = make()
    async with app.run_test(size=SIZE) as pilot:
        await settle(app, pilot)
        await press(app, pilot, "ctrl+down", "alt+super+s", "W", "enter")
        (left / "sub/inner.txt").unlink()
        (left / "sub").rmdir()
        await press(app, pilot, "shift+super+v", "enter")
        assert "no longer there" in app.pane.files.message
        await press(app, pilot, "ctrl+up")
        assert "a.txt" in listed(app)


async def test_favorites_and_tags(make, places):
    left, _ = places
    app = make()
    async with app.run_test(size=SIZE) as pilot:
        await settle(app, pilot)
        await press(app, pilot, "ctrl+f")
        assert app.library.favorites == (left / "sub",)
        headings = [item.title for item in app.query_one(Sidebar).items if item.kind == "heading"]
        assert headings == ["Views", "Folders", "Files", "Tags"]
        assert "Red" not in [item.title for item in app.query_one(Sidebar).items]
        await press(app, pilot, "super+b")
        assert not app.query_one(Sidebar).display


async def test_filter(make):
    app = make()
    async with app.run_test(size=SIZE) as pilot:
        await settle(app, pilot)
        await press(app, pilot, "shift+super+f", "b", "full_stop")
        assert listed(app) == ["b.txt"]
        await press(app, pilot, "enter", "alt+super+right")
        assert listed(app, 1) == ["b.txt"]
        await press(app, pilot, "escape")
        assert len(listed(app)) == 4


async def test_columns_everywhere_or_per_folder(make):
    app = make()
    async with app.run_test(size=SIZE) as pilot:
        await settle(app, pilot)
        await press(app, pilot, "f28")
        assert isinstance(app.screen, SwitchesDialog)
        await press(app, pilot, "space", "escape")
        assert all("size" not in pane.files.columns.columns for pane in app.panes)
        await press(app, pilot, "super+comma", "down", "down", "enter", "escape")
        assert not app.settings.same_columns
        await press(app, pilot, "f28", "space", "escape")
        assert "size" in app.panes[0].files.columns.columns
        assert "size" not in app.panes[1].files.columns.columns


async def test_header_click_sorts(make):
    app = make()
    async with app.run_test(size=SIZE) as pilot:
        await settle(app, pilot)
        await pilot.click("#pane-0 Header", offset=(8, 0))
        await settle(app, pilot)
        assert listed(app) == ["sub", "c.txt", "b.txt", "a.txt"]


def row(app, pane, index):
    region = app.panes[pane].files.content_region
    return region.x + 6, region.y + index


async def drag(app, pilot, start, end, **modifiers):
    await pilot.mouse_down(offset=start, **modifiers)
    await pilot.hover(offset=end)
    await pilot.mouse_up(offset=end, **modifiers)
    await settle(app, pilot)


async def test_drag_moves_and_with_a_modifier_copies(make, places):
    left, right = places
    app = make()
    async with app.run_test(size=SIZE) as pilot:
        await settle(app, pilot)
        await drag(app, pilot, row(app, 0, 1), row(app, 1, 3))
        assert (right / "a.txt").exists() and not (left / "a.txt").exists()
        await drag(app, pilot, row(app, 0, 1), row(app, 1, 3), control=True)
        assert (right / "b.txt").exists() and (left / "b.txt").exists()
        # ⌘ arrives from the Mac window as its own key.
        await press(app, pilot, "f20")
        await drag(app, pilot, row(app, 0, 2), row(app, 1, 3))
        await press(app, pilot, "f21")
        assert (right / "c.txt").exists() and (left / "c.txt").exists()
        # Onto a folder in the same pane.
        await drag(app, pilot, row(app, 0, 1), row(app, 0, 0))
        assert (left / "sub/b.txt").exists() and not (left / "b.txt").exists()


async def test_clicks_select(make):
    app = make()
    async with app.run_test(size=SIZE) as pilot:
        await settle(app, pilot)
        await pilot.click(offset=row(app, 0, 1))
        await pilot.click(offset=row(app, 0, 3), control=True)
        assert {path.name for path in app.pane.files.marked} == {"c.txt"}
        await pilot.click(offset=row(app, 0, 1), control=True)
        assert {path.name for path in app.pane.files.marked} == {"a.txt", "c.txt"}
        await pilot.click(offset=row(app, 0, 2))
        assert not app.pane.files.marked
        await pilot.click(offset=row(app, 0, 0), times=2)
        await settle(app, pilot)
        assert app.pane.place.title == "sub"


async def test_dialogs_keep_commands_from_the_files_behind(make, places):
    app = make()
    async with app.run_test(size=SIZE) as pilot:
        await settle(app, pilot)
        await press(app, pilot, "f1")
        assert isinstance(app.screen, CommandsDialog)
        await press(app, pilot, "super+right", "alt+super+right", "super+backspace", "super+down")
        assert isinstance(app.screen, CommandsDialog)
        await press(app, pilot, "escape")
        assert len(listed(app)) == 4 and listed(app, 1) == []


async def test_changes_made_elsewhere_appear(make, places):
    app = make()
    async with app.run_test(size=SIZE) as pilot:
        await settle(app, pilot)
        (places[0] / "later.txt").write_text("x")
        await app._notice_changes()
        await settle(app, pilot)
        assert "later.txt" in listed(app)


async def test_odd_names_are_drawn_safely(make, places):
    for name in ("x\x1b[31m\nred", "[bold]y", "👩‍👩‍👧 z"):
        (places[0] / name).write_text("")
    app = make()
    async with app.run_test(size=SIZE) as pilot:
        await settle(app, pilot)
        files = app.pane.files
        for y in range(files.size.height):
            strip = files.render_line(y)
            assert strip.cell_length == files.size.width
            assert not re.search(r"[\x00-\x1f\x7f]", strip.text)
        assert any("[bold]y" in files.render_line(y).text for y in range(files.size.height))
        await press(app, pilot, "super+a", "delete")
        assert isinstance(app.screen, ChoiceDialog)


async def test_actions_are_logged(make, tmp_path):
    app = make()
    async with app.run_test(size=SIZE) as pilot:
        await settle(app, pilot)
        await press(app, pilot, "down", "alt+super+right", "super+u")
    lines = (tmp_path / "config/actions.log").read_text().splitlines()
    assert ["Copied" in lines[0], "Undid copying" in lines[1]] == [True, True]


async def test_quit_saves_the_tabs(make, places):
    app = make()
    async with app.run_test(size=SIZE) as pilot:
        await settle(app, pilot)
        await press(app, pilot, "ctrl+down")
        await pilot.press("f1")
        await pilot.press("super+q")
        for _ in range(50):
            if app._exit:
                break
            await asyncio.sleep(0.02)
    assert make().arrangement.panes[0].place.folder == places[0] / "sub"


async def test_folders_expand_in_the_list(make, places):
    left, right = places
    (left / "sub/deep").mkdir()
    (left / "sub/deep/x.txt").write_text("x")
    app = make()
    async with app.run_test(size=SIZE) as pilot:
        await settle(app, pilot)
        await press(app, pilot, "right")
        assert listed(app) == ["sub", "deep", "inner.txt", "a.txt", "b.txt", "c.txt"]
        await press(app, pilot, "down", "right", "down")
        assert app.pane.files.current.name == "x.txt" and app.pane.files.current.depth == 2
        # Left goes to the folder that the item is in, then collapses it.
        await press(app, pilot, "left")
        assert app.pane.files.current.name == "deep"
        await press(app, pilot, "left")
        assert "x.txt" not in listed(app)
        # Changes inside an expanded folder are noticed.
        (left / "sub/new.txt").write_text("")
        await app._notice_changes()
        await settle(app, pilot)
        assert "new.txt" in listed(app)
        # The contents of a chosen folder are not handled twice.
        await press(app, pilot, "super+a", "super+right")
        assert listed(app) == []
        assert {path.name for path in right.iterdir()} == {"sub", "a.txt", "b.txt", "c.txt"}
        assert (right / "sub/deep/x.txt").exists()


async def test_dropping_on_an_item_in_an_expanded_folder(make, places):
    left, _ = places
    app = make()
    async with app.run_test(size=SIZE) as pilot:
        await settle(app, pilot)
        await press(app, pilot, "right")
        await drag(app, pilot, row(app, 0, 2), row(app, 0, 1))
        assert (left / "sub/a.txt").exists()


async def test_typing_goes_to_a_name(make, places, system):
    left, right = places
    for name in ("b 2.txt", "m.txt", "d.txt"):
        (left / name).write_text("")
    app = make()
    async with app.run_test(size=SIZE) as pilot:
        await settle(app, pilot)
        files = app.pane.files
        before = sorted(left.iterdir())
        await pilot.press("m")
        assert files.current.name == "m.txt"
        files._typed = ""
        await pilot.press("b", "space", "2")
        assert files.current.name == "b 2.txt"
        files._typed = ""
        await pilot.press("b", "b")
        assert files.current.name == "b.txt"
        assert not system.opened
        files._typed = ""
        for key in "cmdurnxptwvsfbgekq":
            await press(app, pilot, key)
        assert len(app.screen_stack) == 1 and app.is_running
        assert sorted(left.iterdir()) == before and not list(right.iterdir())
        files._typed = ""
        await press(app, pilot, "space")
        assert system.opened == [files.current.path]


async def test_delete_immediately_always_asks(make, places, system):
    left, _ = places
    (left / "sub/link").symlink_to(left / "a.txt")
    app = make()
    async with app.run_test(size=SIZE) as pilot:
        await settle(app, pilot)
        await press(app, pilot, "f31", "super+backspace")
        assert isinstance(app.screen, ChoiceDialog)
        # Return takes the safe answer.
        await press(app, pilot, "enter")
        assert (left / "sub").exists()
        await press(app, pilot, "super+backspace", "y")
        assert listed(app) == ["a.txt", "b.txt", "c.txt"]
        assert not list(system.bin.iterdir())
        await press(app, pilot, "super+u")
        assert last(app).endswith("Nothing to undo")


async def test_the_filter_keeps_file_keys(make, places):
    app = make()
    async with app.run_test(size=SIZE) as pilot:
        await settle(app, pilot)
        await press(
            app, pilot, "shift+super+f", "a", "super+left", "alt+super+left", "f30", "super+backspace"
        )
        assert len(app.screen_stack) == 1
        assert not list(places[1].iterdir()) and (places[0] / "a.txt").exists()


async def test_new_file(make, places):
    left, _ = places
    app = make()
    async with app.run_test(size=SIZE) as pilot:
        await settle(app, pilot)
        await press(app, pilot, "alt+super+n", "n", "enter")
        assert (left / "n.txt").read_bytes() == b""
        assert app.pane.files.current.name == "n.txt"
        await press(app, pilot, "super+u")
        assert not (left / "n.txt").exists()


async def test_tab_goes_round_the_sidebar_and_panes(make):
    app = make()
    async with app.run_test(size=SIZE) as pilot:
        await settle(app, pilot)
        sidebar, (first, second) = app.query_one(Sidebar), app.panes
        for key, area in [
            ("tab", second.files),
            ("tab", sidebar),
            ("tab", first.files),
            ("shift+tab", sidebar),
            ("shift+tab", second.files),
        ]:
            await press(app, pilot, key)
            assert app.focused is area
        await press(app, pilot, "super+b", "tab")
        assert app.focused is first.files
        await press(app, pilot, "f25", "tab")
        assert app.focused is first.files


async def test_file_favorites_and_sections(make, places, system):
    left, _ = places
    app = make()
    async with app.run_test(size=SIZE) as pilot:
        await settle(app, pilot)
        sidebar = app.query_one(Sidebar)
        await press(app, pilot, "down", "ctrl+f", "shift+tab")
        assert app.library.files == (left / "a.txt",)
        titles = [item.title for item in sidebar.items]
        assert titles[-2:] == ["Files", "Tags"]
        # Expand, open with return, and collapse again from an item.
        await press(app, pilot, "end", "up", "right", "down", "enter")
        assert system.opened == [left / "a.txt"]
        await press(app, pilot, "left")
        assert sidebar.selected.title == "Files" and "a.txt" not in [item.title for item in sidebar.items]
        await press(app, pilot, "enter")
        spot = [item.title for item in sidebar.items].index("a.txt")
        await pilot.click(Sidebar, offset=(5, spot))
        await settle(app, pilot)
        assert len(system.opened) == 1 and sidebar.selected.title == "a.txt"
        await pilot.click(Sidebar, offset=(6, spot), times=2)
        await settle(app, pilot)
        assert len(system.opened) == 2
        await press(app, pilot, "delete", "y")
        assert not app.library.files and (left / "a.txt").exists()
    assert make().settings.collapsed == {"Tags"}


async def test_right_click_on_a_view(make):
    app = make()
    async with app.run_test(size=SIZE) as pilot:
        await settle(app, pilot)
        app._save_settings(unique_folders=False)
        await press(app, pilot, "alt+super+s", "W", "enter")

        async def choose(*keys):
            await pilot.click(Sidebar, offset=(5, 1), button=3)
            await settle(app, pilot)
            assert isinstance(app.screen, ListDialog)
            assert app.screen.query_one(".menu").region.offset == (5, 1)
            await press(app, pilot, *keys)

        await press(app, pilot, "super+t")
        await choose("enter")
        assert len(app.library.views["W"].panes[0].places) == 2
        await choose("down", "down", "enter")
        assert list(app.library.views) == ["W", "W copy"]
        await choose("down", "enter", "super+a", "X", "enter")
        assert list(app.library.views) == ["X", "W copy"]
        await choose("end", "enter", "y")
        assert list(app.library.views) == ["W copy"]
        await pilot.click(Sidebar, offset=(5, 1), button=3)
        await settle(app, pilot)
        await pilot.click(offset=(100, 30))
        assert len(app.screen_stack) == 1


async def test_saving_the_current_view(make):
    app = make()
    async with app.run_test(size=SIZE) as pilot:
        await settle(app, pilot)
        app._save_settings(unique_folders=False)
        # Without a current View this asks for a name.
        await press(app, pilot, "super+s", "W", "enter", "super+t", "super+s")
        assert len(app.screen_stack) == 1
        assert len(app.library.views["W"].panes[0].places) == 2
        await press(app, pilot, "alt+super+s", "super+a", "V", "enter", "super+t")
        # Saving in a View that isn't the current one asks first.
        for answer, tabs, current in [("n", 2, "V"), ("r", 3, "W")]:
            await pilot.click(Sidebar, offset=(5, 1), button=3)
            await settle(app, pilot)
            await press(app, pilot, "enter")
            assert isinstance(app.screen, ChoiceDialog)
            await press(app, pilot, answer)
            assert len(app.library.views["W"].panes[0].places) == tabs and app.view == current


async def test_brackets_change_tabs(make):
    app = make()
    async with app.run_test(size=SIZE) as pilot:
        await settle(app, pilot)
        app._save_settings(unique_folders=False)
        await press(app, pilot, "super+t", "left_square_bracket")
        assert app.pane.tabs.active == 0
        await press(app, pilot, "a", "right_square_bracket")
        assert app.pane.tabs.active == 1
        await press(app, pilot, "shift+super+f", "left_square_bracket")
        assert app.pane.pattern == "[" and app.pane.tabs.active == 1


async def test_favorite_folders_open_in_the_first_pane(make, places):
    left, right = places
    app = make()
    async with app.run_test(size=SIZE) as pilot:
        await settle(app, pilot)
        await press(app, pilot, "tab", "ctrl+f")
        spot = [item.title for item in app.query_one(Sidebar).items].index("right")
        await pilot.click(Sidebar, offset=(5, spot))
        await settle(app, pilot)
        assert [place.folder for place in app.panes[0].tabs.places] == [left]
        await pilot.click(Sidebar, offset=(6, spot), times=2)
        await settle(app, pilot)
        assert [place.folder for place in app.panes[0].tabs.places] == [left, right]
        assert app.panes[0].tabs.active == 1 and len(app.panes[1].tabs.places) == 1
        assert app.focused is app.panes[0].files and app.pane is app.panes[0]


async def test_favorites_can_be_put_in_order(make, places):
    left, right = places
    app = make()
    async with app.run_test(size=SIZE) as pilot:
        await settle(app, pilot)
        app._change_library(lambda library: library.adding_favorites([left, right, left / "sub"]), "Added")
        sidebar = app.query_one(Sidebar)

        def order():
            return [path.name for path in app.library.favorites]

        def spot(name):
            return 5, [item.title for item in sidebar.items].index(name)

        await drag(app, pilot, spot("left"), spot("sub"))
        assert order() == ["right", "sub", "left"] and sidebar.selected.title == "left"
        assert sidebar.drop_row is None and len(app.pane.tabs.places) == 1
        # Another section is no place for it, and Esc gives up.
        await drag(app, pilot, spot("left"), spot("Views"))
        await pilot.mouse_down(offset=spot("left"))
        await pilot.hover(offset=spot("right"))
        assert sidebar.drop_row == spot("right")[1]
        await press(app, pilot, "escape")
        await pilot.mouse_up(offset=spot("right"))
        await settle(app, pilot)
        assert order() == ["right", "sub", "left"] and sidebar.drop_row is None
        await press(app, pilot, "shift+up", "shift+up", "shift+up")
        assert order() == ["left", "right", "sub"]
        await press(app, pilot, "shift+down")
        assert order() == ["right", "left", "sub"]
        # The first favorite has no "Move up" in its menu.
        await pilot.click(Sidebar, offset=spot("right"), button=3)
        await settle(app, pilot)
        await press(app, pilot, "down", "enter")
        assert order() == ["left", "right", "sub"]
    assert [path.name for path in make().library.favorites] == ["left", "right", "sub"]


async def test_a_locked_tab_stays(make, places):
    left, _ = places
    app = make()

    def names():
        return [place.title for place in app.pane.tabs.places]

    async def menu(x, *keys):
        await pilot.click(TabStrip, offset=(x, 0), button=3)
        await settle(app, pilot)
        assert isinstance(app.screen, ListDialog)
        await press(app, pilot, *keys)

    async with app.run_test(size=SIZE) as pilot:
        await settle(app, pilot)
        await press(app, pilot, "super+o", "shift+super+t")
        assert app.pane.place.locked and "🔒" in app.pane.strip.render_line(0).text
        await press(app, pilot, "super+w")
        assert names() == ["left", "sub"] and "locked" in last(app)
        # Going up shows the tab that has the folder, and once that is closed it opens a new one.
        await press(app, pilot, "super+up")
        assert names() == ["left", "sub"] and app.pane.tabs.active == 0
        await press(app, pilot, "super+w", "super+up")
        assert names() == ["sub", "left"] and app.pane.tabs.active == 1 and not app.pane.place.locked
        # The menu works on the tab under the pointer, which doesn't come to the front.
        await menu(1, "enter")
        assert not app.pane.tabs.places[0].locked and app.pane.tabs.active == 1
        await menu(1, "down", "enter")
        assert names() == ["left"] and app.pane.place.folder == left
        await menu(1, "enter")
        assert app.pane.place.locked
        await press(app, pilot, "ctrl+q")
    assert make().arrangement.panes[0].place.locked


async def test_free_space_is_at_the_top_right_of_the_status_bar(make):
    app = make()
    async with app.run_test(size=SIZE) as pilot:
        await settle(app, pilot)
        for _ in range(100):
            space = app.query_one("#free-space")
            if str(space.render()):
                break
            await asyncio.sleep(0.01)
            await pilot.pause()
        await pilot.pause()
        assert str(space.render()) == "250 GB free (25%)"
        assert space.region.bottom_right == (SIZE[0] - 1, SIZE[1] - 1)


async def test_go_to_folder(make, places, monkeypatch):
    app = make()
    async with app.run_test(size=SIZE) as pilot:
        await settle(app, pilot)
        await press(app, pilot, "shift+super+g")
        assert isinstance(app.screen, PromptDialog)
        await press(app, pilot, "escape")
        monkeypatch.setenv("DEVFILES_HOST", "1")
        asked = []
        monkeypatch.setattr(app, "_write_terminal", asked.append)
        await press(app, pilot, "shift+super+g")
        assert "choosefolder" in asked[0]
        app.post_message(events.Paste(f"DEVFILES;goto;{places[0]}/sub"))
        await settle(app, pilot)
        assert app.pane.place.folder == places[0] / "sub"


async def follow(app, pilot, path):
    """Send what the Mac app sends for a link."""
    app.post_message(events.Paste(f"DEVFILES;show;{quote(str(path))}"))
    await pilot.pause()
    for _ in range(300):
        if not any(worker.group == "link" and not worker.is_finished for worker in app.workers):
            break
        await asyncio.sleep(0.01)
    await settle(app, pilot)


async def test_link_shows_a_file(make, places, system, monkeypatch):
    left, right = places
    (right / "r.txt").write_text("r")
    monkeypatch.setenv("DEVFILES_HOST", "1")
    app = make()
    async with app.run_test(size=SIZE) as pilot:
        await settle(app, pilot)
        # In a new tab, and then in the tab that has the folder.
        await follow(app, pilot, left / "sub/inner.txt")
        assert [place.folder for place in app.pane.tabs.places] == [left, left / "sub"]
        assert app.pane.files.current.name == "inner.txt"
        assert last(app).endswith("sub/inner.txt")
        await follow(app, pilot, left / "sub/../C.TXT")
        assert len(app.pane.tabs.places) == 2 and app.pane.tabs.active == 0
        assert app.pane.files.current.name == "c.txt"
        # The other pane has this one.
        await follow(app, pilot, right / "r.txt")
        assert app.pane is app.panes[1] and app.pane.files.has_focus
        assert app.pane.files.current.name == "r.txt" and len(app.pane.tabs.places) == 1
        assert system.opened == []


async def test_link_shows_a_folder_or_says_what_is_wrong(make, places, monkeypatch):
    left, _ = places
    (left / ".secret").write_text("")
    monkeypatch.setenv("DEVFILES_HOST", "1")
    app = make()
    async with app.run_test(size=SIZE) as pilot:
        await settle(app, pilot)
        before = app.arrangement
        for missing in ("gone.txt", "gone/a.txt", "a.txt/b", "x" * 300):
            await follow(app, pilot, left / missing)
            assert "Can't show" in last(app)
            assert app.arrangement == before and app.pane.files.cursor == 0
        await follow(app, pilot, left / ".secret")
        assert "is hidden" in last(app) and app.arrangement == before
        await follow(app, pilot, left / "sub")
        assert app.pane.place.folder == left / "sub" and len(app.pane.tabs.places) == 2


async def test_link_clears_a_filter_search_and_selection(make, places, monkeypatch):
    left, _ = places
    monkeypatch.setenv("DEVFILES_HOST", "1")
    app = make()
    async with app.run_test(size=SIZE) as pilot:
        await settle(app, pilot)
        for key in ("shift+super+f", "super+f"):
            await press(app, pilot, key, "a")
            assert "b.txt" not in listed(app)
            await follow(app, pilot, left / "b.txt")
            assert listed(app) == ["sub", "a.txt", "b.txt", "c.txt"], key
            assert app.pane.files.current.name == "b.txt" and app.pane.files.has_focus
        await press(app, pilot, "super+a")
        await follow(app, pilot, left / "c.txt")
        assert [entry.name for entry in app.pane.files.chosen] == ["c.txt"]


async def test_link_waits_for_a_dialog(make, places, monkeypatch):
    left, _ = places
    monkeypatch.setenv("DEVFILES_HOST", "1")
    app = make()
    async with app.run_test(size=SIZE) as pilot:
        await settle(app, pilot)
        await press(app, pilot, "down", "enter")
        assert isinstance(app.screen, PromptDialog)
        text = app.screen.query_one("Input").value
        for name in ("b.txt", "c.txt"):
            app.post_message(events.Paste(f"DEVFILES;show;{quote(str(left / name))}"))
        await asyncio.sleep(0.4)
        await settle(app, pilot)
        assert app.screen.query_one("Input").value == text
        assert app.pane.files.current.name == "a.txt"
        await press(app, pilot, "escape")
        await asyncio.sleep(0.5)
        await settle(app, pilot)
        # The newest one.
        assert app.pane.files.current.name == "c.txt"
        assert sorted(path.name for path in left.iterdir()) == ["a.txt", "b.txt", "c.txt", "sub"]


async def test_folders_open_once_in_a_pane(make, places):
    left, right = places
    app = make()
    async with app.run_test(size=SIZE) as pilot:
        await settle(app, pilot)

        def tabs(index=0):
            return [place.folder for place in app.panes[index].tabs.places]

        await press(app, pilot, "super+t")
        assert tabs() == [left] and "Already open" in last(app)
        await press(app, pilot, "super+down", "super+t")
        assert tabs() == [left, left / "sub"]
        # Going up shows the tab that has the folder, and so does opening it again.
        await press(app, pilot, "super+up")
        assert app.pane.tabs.active == 0 and app.pane.files.current.name == "sub"
        await press(app, pilot, "super+down")
        assert tabs() == [left, left / "sub"] and app.pane.tabs.active == 1
        # The other pane may have the same folder.
        app._active = 1
        app._open_folder(left)
        assert tabs(1) == [right, left]
        await press(app, pilot, "super+comma", "down", "enter", "escape")
        assert not app.settings.unique_folders
        await press(app, pilot, "super+t")
        assert tabs(app._active).count(app.pane.place.folder) == 2
        await press(app, pilot, "super+comma", "down", "enter", "escape")
        assert all(len(set(tabs(index))) == len(tabs(index)) for index in (0, 1))
    assert make().settings.unique_folders


async def test_copying_paths_and_names(make, places, system, monkeypatch):
    left, _ = places
    monkeypatch.setenv("HOME", str(left.parent))
    (left / "big folder").mkdir()
    app = make()
    async with app.run_test(size=SIZE) as pilot:
        await settle(app, pilot)
        for key, text in [
            ("shift+super+c", "~/left/big folder"),
            ("shift+super+h", "$HOME/left/big folder"),
            ("shift+super+s", "~/left/big\\ folder"),
            ("shift+super+n", "big folder"),
        ]:
            await press(app, pilot, key)
            assert system.clipboard == text
        await press(app, pilot, "shift+down", "shift+super+c")
        assert system.clipboard == "~/left/big folder\n~/left/sub"
        await press(app, pilot, "ctrl+f", "shift+tab", "home", "down", "down", "shift+super+n")
        assert system.clipboard == "big folder"


async def test_finding_in_subfolders(make, places):
    left, right = places
    (left / "sub/deep").mkdir()
    (left / "sub/deep/a found.txt").write_text("x")
    (left / ".secret").mkdir()
    (left / ".secret/a hidden.txt").write_text("x")
    app = make()
    async with app.run_test(size=SIZE) as pilot:
        await settle(app, pilot)
        await press(app, pilot, "super+f", "A")
        assert listed(app) == ["a found.txt", "a.txt"]
        assert str(app.pane.query_one(".found").render()) == "2 found"
        await press(app, pilot, "enter")
        assert str(app.pane.query_one(".path").render()).endswith("left/sub/deep")
        await press(app, pilot, "super+full_stop")
        assert listed(app) == ["a found.txt", "a hidden.txt", "a.txt"]
        # A result isn't dropped into the folder that was searched.
        await drag(app, pilot, row(app, 0, 0), row(app, 0, 2))
        assert (left / "sub/deep/a found.txt").exists()
        await press(app, pilot, "home", "super+right")
        assert (right / "a found.txt").exists() and "a found.txt" not in listed(app)
        await press(app, pilot, "super+u")
        assert "a found.txt" in listed(app)
        await press(app, pilot, "home", "super+up")
        assert app.pane.place.folder == left / "sub/deep"
        assert app.pane.files.current.name == "a found.txt" and not app.pane.searching


async def test_finding_on_this_mac_and_ending_a_search(make, places, monkeypatch):
    left, right = places
    asked = []

    def spotlight(query, limit, cancelled):
        asked.append(query)
        return [left / "sub/inner.txt", right / "gone.txt"]

    monkeypatch.setattr(macos, "spotlight_first", spotlight)
    (right / "x.txt").write_text("x")
    app = make()
    async with app.run_test(size=SIZE) as pilot:
        await settle(app, pilot)
        await press(app, pilot, "end", "super+f", "i", "n")
        assert listed(app) == ["inner.txt"] and not asked
        await press(app, pilot, "alt+super+f")
        assert asked == ['kMDItemFSName == "*in*"c'] and listed(app) == ["inner.txt"]
        # Nothing can be moved into search results.
        await press(app, pilot, "tab", "super+left")
        assert "search results" in last(app)
        await press(app, pilot, "shift+tab", "escape")
        assert listed(app) == ["sub", "a.txt", "b.txt", "c.txt"]
        assert app.pane.files.current.name == "c.txt"
        # The filter takes over from a search.
        await press(app, pilot, "super+f", "i", "shift+super+f", "b", "full_stop")
        assert listed(app) == ["b.txt"] and not app.pane.searching


async def test_the_list_of_commands(make):
    app = make()
    async with app.run_test(size=SIZE) as pilot:
        await settle(app, pilot)
        await press(app, pilot, "f1")
        dialog, commands = app.screen, app.screen.query_one(CommandList)

        def labels():
            return [
                str(option.prompt)[dialog.FUNCTION_WIDTH + dialog.KEYS_WIDTH :] for option in commands.options
            ]

        def description():
            return str(dialog.query_one(".command-description").render())

        assert len(labels()) == len(COMMANDS)
        await pilot.click("#label")
        assert labels() == sorted(labels(), key=str.casefold)
        await pilot.click("#label")
        assert labels() == sorted(labels(), key=str.casefold, reverse=True)
        await pilot.click("#written")
        assert str(dialog.query_one("#written").render()) == "Keys ▲"
        await pilot.click("#function")
        functions = [str(option.prompt).split()[0] for option in commands.options]
        assert functions == sorted(functions, key=str.casefold)
        assert {"Edit", "View", "Favs", "Paths"} < set(functions)
        await pilot.click("#written")
        # One click only highlights.
        await pilot.click(CommandList, offset=(30, 3))
        assert app.screen is dialog and commands.highlighted == 3
        chosen = next(item for item in COMMANDS if item.action == commands.highlighted_option.id)
        assert description() == chosen.description
        await pilot.click("#label-search")
        await pilot.press(*"tab")
        assert labels() and all("tab" in label.casefold() for label in labels())
        await pilot.press("q", "enter")
        assert app.screen is dialog and not labels() and description() == "No command matches"
        await pilot.press(*["backspace"] * 4)
        await pilot.click("#written-search")
        await pilot.press(*"cmd", "space", "full_stop", "enter")
        await settle(app, pilot)
        assert app.settings.hidden_files and len(app.screen_stack) == 1
        await press(app, pilot, "f1")
        spot = [item.action for item in COMMANDS].index("filter")
        await pilot.click(CommandList, offset=(30, spot), times=2)
        await settle(app, pilot)
        assert app.pane._field.display


async def test_return_runs_the_chosen_command(make, places):
    _, right = places
    app = make()
    async with app.run_test(size=SIZE) as pilot:
        await settle(app, pilot)
        # "Open, a folder in a new tab" has these words too.
        await press(app, pilot, "super+p", *"new", "space", *"folder", "enter")
        assert isinstance(app.screen, PromptDialog)
        await press(app, pilot, "escape")
        # With ⌘ still down from ⌘P.
        await press(app, pilot, "super+p", *"refresh", "super+enter")
        assert len(app.screen_stack) == 1 and last(app).endswith(" Refreshed")
        # From the filter, where the command's own keys edit the text.
        await press(app, pilot, "shift+super+f", "c", "alt+super+right")
        assert not list(right.iterdir())
        await press(app, pilot, "super+p", *"copy", "space", *"to", "enter")
        assert [path.name for path in right.iterdir()] == ["c.txt"]


async def test_duplicate(make, places):
    left, right = places
    app = make()
    async with app.run_test(size=SIZE) as pilot:
        await settle(app, pilot)
        await press(app, pilot, "super+d")
        assert (left / "sub 2/inner.txt").read_text() == "inner"
        assert app.pane.files.current.name == "sub 2" and last(app).endswith("Duplicated “sub”")
        await press(app, pilot, "super+u")
        assert listed(app) == ["sub", "a.txt", "b.txt", "c.txt"]
        # Items in different folders stay in their own.
        await press(app, pilot, "home", "right", "down", "shift+down", "super+d")
        assert (left / "sub/inner 2.txt").read_text() == "inner"
        assert (left / "a 2.txt").read_text() == "a.txt"
        assert not list(right.iterdir())
        await press(app, pilot, "shift+tab", "super+d")
        assert last(app).endswith("Select something to duplicate")


async def test_back_forward_and_moving_tabs(make, places):
    left, right = places
    app = make()

    def shown():
        return [place.folder.name for place in app.pane.tabs.places], app.pane.place.folder

    async with app.run_test(size=SIZE) as pilot:
        await settle(app, pilot)
        bar = app.query_one(MenuBar)
        assert not bar.usable
        await press(app, pilot, "super+o")
        assert shown() == (["left", "sub"], left / "sub")
        assert bar.usable == {"back", "move_tab(-1)"}
        await press(app, pilot, "alt+super+left_square_bracket")
        assert shown() == (["left", "sub"], left) and app.pane.files.current.name == "sub"
        assert bar.usable == {"forward", "move_tab(1)"}
        await press(app, pilot, "alt+super+left_square_bracket", "alt+super+right_square_bracket")
        assert shown() == (["left", "sub"], left / "sub")
        # The folder of a closed tab opens in the current one.
        await press(app, pilot, "super+w", "alt+super+left_square_bracket")
        assert shown() == (["sub"], left / "sub")
        await press(app, pilot, "super+up", "super+o")
        assert shown() == (["left", "sub"], left / "sub")
        await press(app, pilot, "shift+super+left_square_bracket")
        assert shown() == (["sub", "left"], left / "sub")
        await press(app, pilot, "shift+super+left_square_bracket", "shift+super+right_square_bracket")
        assert shown() == (["left", "sub"], left / "sub")
        # Moving a tab leaves a search open, and the buttons do the same as the keys.
        await press(app, pilot, "super+f", "i")
        await pilot.click(MenuBar, offset=(24, 0))
        await settle(app, pilot)
        assert app.pane.tabs.active == 0 and app.pane.searching and listed(app) == ["inner.txt"]
        await pilot.click(MenuBar, offset=(2, 0))
        await settle(app, pilot)
        assert app.pane.place.folder == left and not app.pane.searching
        # Each pane has its own history, which stays with it when the other one is hidden.
        await press(app, pilot, "tab")
        assert app.pane.place.folder == right and not bar.usable
        app.pane.history = app.pane.history.leaving(app.panes[0].place)
        app.action_dual()
        await settle(app, pilot)
        assert app.pane.place.folder == right and bar.usable == {"back"}


async def test_tabs_wrap_and_the_active_one_has_a_background(make, places):
    left, _ = places
    folders = [left / f"a rather long name {number}" for number in range(9)]
    for folder in folders:
        folder.mkdir()
    app = make()
    async with app.run_test(size=SIZE) as pilot:
        await settle(app, pilot)
        for folder in folders:
            app._open_folder(folder)
        await settle(app, pilot)
        strip = app.pane.strip
        assert strip.size.height > 1 and app.panes[1].strip.size.height == 1
        last_row = strip.size.height - 1
        assert strip.index_at(strip.content_region.x, strip.content_region.y + last_row) > 0
        await pilot.click(TabStrip, offset=(1, 1))
        await settle(app, pilot)
        assert 0 < app.pane.tabs.active < 9

        def has_background(pane):
            accent = Color.parse(app.ds["accent"])
            segments = [part for y in range(pane.strip.size.height) for part in pane.strip.render_line(y)]
            return any(part.style and part.style.bgcolor == accent for part in segments)

        assert has_background(app.panes[0]) and not has_background(app.panes[1])
        await press(app, pilot, "tab")
        assert not has_background(app.panes[0]) and has_background(app.panes[1])


async def test_a_long_search_shows_what_it_has(make, places, monkeypatch):
    left, _ = places
    for number in range(4):
        (left / f"sub/{number}/x").mkdir(parents=True)
        (left / f"sub/{number}/x/a{number}").write_text("")
    monkeypatch.setattr(pane, "FIRST_RESULTS", 0)
    counts = []
    show = pane.Pane._show_so_far
    monkeypatch.setattr(
        pane.Pane, "_show_so_far", lambda self, found: (counts.append(len(found.entries)), show(self, found))
    )
    app = make()
    async with app.run_test(size=SIZE) as pilot:
        await settle(app, pilot)
        await press(app, pilot, "super+f", "a")
        assert counts and counts[0] == 1 and app.pane.files.cursor == 0
        assert listed(app) == ["a0", "a1", "a2", "a3", "a.txt"]


async def test_a_changed_profile_colour_shows_at_once(make, tmp_path):
    app = make()
    async with app.run_test(size=SIZE) as pilot:
        await settle(app, pilot)

        def drawn():
            strip = app.screen._compositor.render_strips()[0]
            return next(part.style.bgcolor.name for part in strip if part.style and part.style.bgcolor)

        assert drawn() == app.ds["heading-bg"]
        # Only a colour that the sidebar takes itself changes.
        css = tmp_path / "config/theme.css"
        css.write_text("/* devstyle: appearance=dark */ --ds-heading-bg: #123456;")
        await press(app, pilot, "f24")
        assert drawn() == "#123456" != app.ds["selection"]


async def test_a_tab_menu_puts_tabs_in_order(make, places):
    left, _ = places
    app = make()

    def names(index=0):
        return [place.title for place in app.panes[index].tabs.places]

    async def menu(tab, row):
        strip = app.panes[0].strip
        x = next(
            x for x in range(60) if strip.index_at(strip.content_region.x + x, strip.content_region.y) == tab
        )
        await pilot.click(TabStrip, offset=(x, 0), button=3)
        await settle(app, pilot)
        rows = list(app.screen._rows)
        await press(app, pilot, *["down"] * rows.index(row), "enter")
        return rows

    async with app.run_test(size=SIZE) as pilot:
        await settle(app, pilot)
        (left / "third").mkdir()
        await press(app, pilot, "super+r", "super+o")
        app._go_to(left / "third")
        await settle(app, pilot)
        assert names() == ["left", "sub", "third"]
        # The active tab stays in front, whichever one moves.
        rows = await menu(0, "Move right")
        assert "Move left" not in rows and "Move to first" not in rows
        assert names() == ["sub", "left", "third"] and app.pane.place.title == "third"
        await menu(2, "Move to first")
        assert names() == ["third", "sub", "left"] and app.pane.tabs.active == 0
        await menu(0, "Move to last")
        await menu(1, "Move left")
        assert names() == ["left", "sub", "third"] and app.pane.place.title == "third"
        # A tab takes its lock along, and a hidden pane appears.
        app.action_dual()
        await settle(app, pilot)
        await menu(1, "Lock tab")
        await menu(1, "Move to other pane")
        assert app.arrangement.dual and names() == ["left", "third"] and names(1) == ["right", "sub"]
        assert app.panes[1].place.locked and app.pane is app.panes[0]
        await menu(1, "Move to other pane")
        assert names() == ["left"] and app.pane.place.folder == left and names(1) == ["right", "sub", "third"]
        # The other pane shows a folder only once, and the last tab stays.
        app._go_to(left / "sub")
        await settle(app, pilot)
        await menu(1, "Move to other pane")
        assert names(1) == ["right", "sub", "third"] and app.panes[1].tabs.active == 1
        assert "Move to other pane" not in await menu(0, "Lock tab")


async def test_views_and_tags_open_with_a_double_click_and_can_be_put_in_order(make, places):
    app = make()
    app._find_tags = lambda: [Tag("Blue", 4), Tag("Green", 2), Tag("Red", 6)]
    async with app.run_test(size=SIZE) as pilot:
        await settle(app, pilot)
        await press(app, pilot, "alt+super+s", "V", "enter", "alt+super+s", "super+a", "W", "enter")
        app._save_settings(collapsed=frozenset())
        app._show_sidebar()
        sidebar = app.query_one(Sidebar)

        def spot(name):
            return 5, [item.title for item in sidebar.items].index(name)

        def tags():
            return [item.title for item in sidebar.items if item.kind == "tag"]

        await pilot.click(Sidebar, offset=spot("V"))
        await settle(app, pilot)
        assert app.view == "W" and sidebar.selected.title == "V" and sidebar.has_focus
        await press(app, pilot, "alt+down")
        assert list(app.library.views) == ["W", "V"] and sidebar.selected.title == "V"
        await press(app, pilot, "alt+down", "alt+up")
        assert list(app.library.views) == ["V", "W"]
        await pilot.click(Sidebar, offset=(6, spot("V")[1]), times=2)
        await settle(app, pilot)
        assert app.view == "V"
        await pilot.click(Sidebar, offset=spot("Red"))
        await settle(app, pilot)
        assert app.pane.place.folder and sidebar.selected.title == "Red"
        await press(app, pilot, "alt+up", "alt+up")
        assert tags() == ["Red", "Blue", "Green"]
        # A tag that is new goes to the end.
        app._tags = [Tag("Amber", 5), *app._tags]
        app._show_sidebar()
        assert tags() == ["Red", "Blue", "Green", "Amber"]
        await pilot.click(Sidebar, offset=(6, spot("Red")[1]), times=2)
        await settle(app, pilot)
        assert app.pane.place.tag == "Red"
    assert make().library.tags == ("Red", "Blue", "Green") and list(make().library.views) == ["V", "W"]


async def test_the_key_above_tab_changes_tabs(make):
    app = make()
    async with app.run_test(size=SIZE) as pilot:
        await settle(app, pilot)
        app._save_settings(unique_folders=False)
        await press(app, pilot, "super+t", "super+t", "grave_accent")
        assert app.pane.tabs.active == 0
        await press(app, pilot, "grave_accent", "alt+grave_accent", "alt+grave_accent")
        assert app.pane.tabs.active == 2
        await press(app, pilot, "shift+super+f", "grave_accent")
        assert app.pane.pattern == "`" and app.pane.tabs.active == 2


async def test_get_info(make, places):
    left, _ = places
    app = make()

    def value(name):
        return str(app.screen.query_one(f"#info-{name}").render())

    async with app.run_test(size=SIZE) as pilot:
        await settle(app, pilot)
        await press(app, pilot, "super+i")
        assert isinstance(app.screen, InfoDialog) and value("kind") == "Folder"
        for _ in range(100):
            if "1 item" in value("size") and "…" not in value("size"):
                break
            await asyncio.sleep(0.01)
            await pilot.pause()
        assert value("size").startswith("5 bytes") and value("size").endswith("1 item")
        await press(app, pilot, "super+i", "down", "super+i")
        assert value("size").startswith("5 bytes") and value("tags") == "None"
        assert value("permissions").startswith("-rw")
        await press(app, pilot, "escape")
        assert len(app.screen_stack) == 1
        # A favorite in the sidebar has info too, but a heading doesn't.
        await press(app, pilot, "up", "ctrl+f", "shift+tab", "home", "super+i")
        assert last(app).endswith("Choose a file or folder first")
        sidebar = app.query_one(Sidebar)
        sidebar._go([item.title for item in sidebar.items].index("sub"))
        await press(app, pilot, "super+i")
        assert value("kind") == "Folder"
        await press(app, pilot, "enter")
        app.pane.files.focus()
        app.pane.files.move(1)
        (left / "a.txt").unlink()
        await press(app, pilot, "super+i")
        assert len(app.screen_stack) == 1 and "Can't show info" in last(app)


async def test_the_arrows_go_on_during_a_preview(make, places, monkeypatch):
    left, _ = places
    app = make()
    sent = []
    async with app.run_test(size=SIZE) as pilot:
        await settle(app, pilot)
        monkeypatch.setattr(app, "_send_request", sent.append)
        await press(app, pilot, "f23", "f23", "f22", "f22", "f22")
        assert sent == [host.quick_look([left / name]) for name in ("a.txt", "b.txt", "a.txt", "sub")]
        # After several items, it goes on from the one at the cursor.
        await press(app, pilot, "super+a", "f23")
        assert not app.pane.files.marked and sent[-1] == host.quick_look([left / "a.txt"])
        await press(app, pilot, "super+i", "f23")
        assert len(sent) == 5


# ---------- The Mac app ----------


@pytest.mark.parametrize("name", PROTOCOL["keys"])
def test_menu_keys_reach_a_command(name):
    item = PROTOCOL["keys"][name]
    parser = XTermParser()
    events = [*parser.feed(item["bytes"]), *parser.feed("")]
    assert [event.key for event in events] == [item["key"]]
    bound = {key for binding in DevFilesApp.BINDINGS for key in binding.key.split(",")}
    assert item["key"] in bound


def test_titles_match_the_protocol(monkeypatch):
    monkeypatch.setenv("DEVFILES_HOST", "1")
    for item in PROTOCOL["titles"]:
        assert host.state(item["name"], item["confirmDelete"], item["background"]) == item["title"]
    quick = PROTOCOL["quickLook"]
    assert host.quick_look(Path(path) for path in quick["paths"]) == quick["title"]
    choose, go = PROTOCOL["chooseFolder"], PROTOCOL["goTo"]
    assert host.choose_folder(Path(choose["path"])) == choose["title"]
    assert host.chosen_folder(go["text"]) == Path(go["path"])
    assert host.chosen_folder("DEVFILES;goto;relative") is None
    assert host.chosen_folder("/a") is None
    show = PROTOCOL["show"]
    assert host.linked_item(show["text"]) == Path(show["path"])
    assert host.linked_item("DEVFILES;show;//a") == Path("/a")
    for text in ("DEVFILES;show;relative", "DEVFILES;show;/a%00", go["text"], "/a"):
        assert host.linked_item(text) is None
    monkeypatch.delenv("DEVFILES_HOST")
    assert host.linked_item(show["text"]) is None


def test_every_command_has_an_action_and_keys_are_unique():
    keys = [key for _, keys, *_ in COMMANDS for key in keys.split(",")]
    assert len(keys) == len(set(keys))
    for action, *_ in COMMANDS:
        assert hasattr(DevFilesApp, f"action_{action.partition('(')[0]}")


# ---------- What is remembered ----------


def test_damaged_files_are_kept_aside(tmp_path):
    store = Store(tmp_path / "config")
    store.save_settings(Settings(confirm_delete=False))
    assert not store.settings().confirm_delete
    (store.folder / "views.json").write_text("{broken")
    assert not store.library().views
    store.update_library(lambda library: library.adding_favorites([Path("/a")]))
    kept = [path for path in store.folder.iterdir() if "damaged" in path.name]
    assert [path.read_text() for path in kept] == ["{broken"]


def test_two_copies_of_devfiles_keep_each_others_favorites(tmp_path):
    first, second = Store(tmp_path / "config"), Store(tmp_path / "config")
    first.update_library(lambda library: library.adding_favorites([Path("/a")]))
    second.update_library(lambda library: library.adding_favorites([Path("/b")]))
    assert first.library().favorites == (Path("/a"), Path("/b"))


async def test_open_behind_and_in_the_other_pane(make, places):
    left, _ = places
    app = make()

    def names(index):
        return [place.folder.name for place in app.panes[index].tabs.places]

    async with app.run_test(size=SIZE) as pilot:
        await settle(app, pilot)
        await press(app, pilot, "shift+super+down")
        assert names(0) == ["left", "sub"] and app.pane.place.folder == left
        await press(app, pilot, "shift+super+down")
        assert names(0) == ["left", "sub"] and last(app).endswith("Already open: sub")
        await press(app, pilot, "shift+super+up")
        assert names(1) == ["right", "sub"] and app.panes[1].place.folder == left / "sub"
        assert app.pane is app.panes[0] and app.pane.place.folder == left
        # A file opens in neither, and a hidden pane appears.
        await press(app, pilot, "down", "shift+super+up")
        assert last(app).endswith("Choose a folder first")
        await press(app, pilot, "up", "f25", "shift+super+up")
        assert app.arrangement.dual and app.panes[1].place.folder == left / "sub"


async def test_a_clicked_button_lights_up(make, places):
    app = make()
    async with app.run_test(size=SIZE) as pilot:
        await settle(app, pilot)
        bar = app.query_one(MenuBar)
        await pilot.click(MenuBar, offset=(2, 0))
        assert bar.lit == ""
        await press(app, pilot, "super+o")
        await pilot.click(MenuBar, offset=(2, 0))
        assert bar.lit == "back"
        await pilot.pause(0.3)
        assert bar.lit == ""


async def test_a_change_that_cannot_be_undone_can_be_skipped(make, places):
    left, _ = places
    app = make()
    async with app.run_test(size=SIZE) as pilot:
        await settle(app, pilot)
        await press(app, pilot, "alt+super+n", "o", "enter", "alt+super+n", "p", "enter")
        (left / "p.txt").unlink()
        await press(app, pilot, "super+u")
        assert (left / "o.txt").exists()
        await press(app, pilot, "super+u", "super+u")
        assert not (left / "o.txt").exists()
