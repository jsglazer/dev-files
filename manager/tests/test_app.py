"""Tests that drive the whole app with keys and the mouse."""

import asyncio
import json
import re
from pathlib import Path

import pytest
from textual._xterm_parser import XTermParser

from devfiles import __version__, host
from devfiles.app import COMMANDS, DevFilesApp
from devfiles.core.entries import Tag
from devfiles.dialogs import ChoiceDialog, CommandsDialog, PromptDialog, SwitchesDialog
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
        for key, cursor in [("down", 1), ("right", 3), ("down", 3), ("up", 2), ("left", 0), ("up", 0)]:
            await press(app, pilot, key)
            assert files.cursor == cursor, key
        await press(app, pilot, "shift+down", "shift+down")
        assert len(files.marked) == 3
        await press(app, pilot, "escape")
        assert not files.marked


@pytest.mark.parametrize("open_key", ["ctrl+down", "super+down", "super+o"])
@pytest.mark.parametrize("up_key", ["ctrl+up", "super+up"])
async def test_open_and_go_up(make, places, system, open_key, up_key):
    app = make()
    async with app.run_test(size=SIZE) as pilot:
        await settle(app, pilot)
        await press(app, pilot, open_key)
        assert app.pane.place.folder == places[0] / "sub"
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
        await press(app, pilot, "down", "c")
        assert listed(app, 1) == ["a.txt"]
        assert (left / "a.txt").exists()
        assert last(app).endswith(f"Copied “a.txt” to {right}")
        await press(app, pilot, "down", "shift+down", "m")
        assert listed(app, 1) == ["a.txt", "b.txt", "c.txt"]
        assert listed(app) == ["sub", "a.txt"]
        await press(app, pilot, "u")
        assert listed(app) == ["sub", "a.txt", "b.txt", "c.txt"]
        await press(app, pilot, "super+z")
        assert listed(app, 1) == []
        await press(app, pilot, "u")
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
        await press(app, pilot, "down", "c")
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
        await press(app, pilot, "super+a", "c", "S")
        assert listed(app, 1) == ["sub", "a.txt", "b.txt", "c.txt"]
        assert (right / "a.txt").read_text() == "old"


async def test_delete_asks_unless_turned_off(make, places, system):
    app = make()
    async with app.run_test(size=SIZE) as pilot:
        await settle(app, pilot)
        await press(app, pilot, "down", "d")
        assert isinstance(app.screen, ChoiceDialog)
        await press(app, pilot, "n")
        assert "a.txt" in listed(app)
        await press(app, pilot, "d", "y")
        assert "a.txt" not in listed(app)
        await press(app, pilot, "super+x", "d")
        assert len(app.screen_stack) == 1
        assert listed(app) == ["sub", "c.txt"]
        assert len(list(system.bin.iterdir())) == 2
        await press(app, pilot, "u", "u")
        assert listed(app) == ["sub", "a.txt", "b.txt", "c.txt"]
    assert not make().settings.confirm_delete


async def test_one_pane_asks_where_to(make, places):
    left, _ = places
    app = make()
    async with app.run_test(size=SIZE) as pilot:
        await settle(app, pilot)
        await press(app, pilot, "p", "down", "c")
        assert isinstance(app.screen, PromptDialog)
        await pilot.press("enter")
        await settle(app, pilot)
        assert (left / "a 2.txt").read_text() == "a.txt"


async def test_rename_and_new_folder(make, places):
    left, _ = places
    app = make()
    async with app.run_test(size=SIZE) as pilot:
        await settle(app, pilot)
        await press(app, pilot, "down", "r")
        # The name is selected without its extension.
        await press(app, pilot, "z", "enter")
        assert (left / "z.txt").read_text() == "a.txt"
        assert app.pane.files.current.name == "z.txt"
        await press(app, pilot, "r", "b", "enter")
        assert isinstance(app.screen, PromptDialog)
        await press(app, pilot, "escape", "n", "N", "enter")
        assert (left / "N").is_dir()
        await press(app, pilot, "u", "u")
        assert listed(app) == ["sub", "a.txt", "b.txt", "c.txt"]


async def test_views(make, places, tmp_path):
    left, right = places
    app = make()
    async with app.run_test(size=SIZE) as pilot:
        await settle(app, pilot)
        await press(app, pilot, "t", "ctrl+down", "s", "W", "enter")
        assert app.view == "W"
        await press(app, pilot, "w", "tab", "ctrl+up", "s", "super+a", "V", "enter")
        assert list(app.library.views) == ["W", "V"]
        await press(app, pilot, "v")
        sidebar = app.query_one(Sidebar)
        assert sidebar.has_focus and sidebar.selected.title == "V"
        await press(app, pilot, "up", "enter")
        assert app.view == "W"
        assert [place.folder for place in app.panes[0].tabs.places] == [left, left / "sub"]
        assert app.panes[1].place.folder == right
        await press(app, pilot, "v", "r", "super+a", "X", "enter")
        assert list(app.library.views) == ["X", "V"] and app.view == "X"
        assert "View: X" in str(app.query_one("#view-name").render())
        await press(app, pilot, "v", "d", "y")
        assert list(app.library.views) == ["V"]
    assert list(make().library.views) == ["V"]


async def test_a_view_with_a_missing_folder_still_opens(make, places):
    left, _ = places
    app = make()
    async with app.run_test(size=SIZE) as pilot:
        await settle(app, pilot)
        await press(app, pilot, "ctrl+down", "s", "W", "enter")
        (left / "sub/inner.txt").unlink()
        (left / "sub").rmdir()
        await press(app, pilot, "v", "enter")
        assert "no longer there" in app.pane.files.message
        await press(app, pilot, "ctrl+up")
        assert "a.txt" in listed(app)


async def test_favorites_and_tags(make, places):
    left, _ = places
    app = make()
    async with app.run_test(size=SIZE) as pilot:
        await settle(app, pilot)
        await press(app, pilot, "f")
        assert app.library.favorites == (left,)
        headings = [item.title for item in app.query_one(Sidebar).items if item.kind == "heading"]
        assert headings == ["Views", "Favorites", "Tags"]
        assert "Red" in [item.title for item in app.query_one(Sidebar).items]
        await press(app, pilot, "b")
        assert not app.query_one(Sidebar).display


async def test_filter(make):
    app = make()
    async with app.run_test(size=SIZE) as pilot:
        await settle(app, pilot)
        await press(app, pilot, "slash", "b", "full_stop")
        assert listed(app) == ["b.txt"]
        await press(app, pilot, "enter", "c")
        assert listed(app, 1) == ["b.txt"]
        await press(app, pilot, "escape")
        assert len(listed(app)) == 4


async def test_columns_everywhere_or_per_folder(make):
    app = make()
    async with app.run_test(size=SIZE) as pilot:
        await settle(app, pilot)
        await press(app, pilot, "k")
        assert isinstance(app.screen, SwitchesDialog)
        await press(app, pilot, "space", "escape")
        assert all("size" not in pane.files.columns.columns for pane in app.panes)
        await press(app, pilot, "comma", "down", "enter", "escape")
        assert not app.settings.same_columns
        await press(app, pilot, "k", "space", "escape")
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
        await press(app, pilot, "question_mark")
        assert isinstance(app.screen, CommandsDialog)
        await press(app, pilot, "m", "c", "super+backspace", "super+down")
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
        await press(app, pilot, "super+a", "d")
        assert isinstance(app.screen, ChoiceDialog)


async def test_actions_are_logged(make, tmp_path):
    app = make()
    async with app.run_test(size=SIZE) as pilot:
        await settle(app, pilot)
        await press(app, pilot, "down", "c", "u")
    lines = (tmp_path / "config/actions.log").read_text().splitlines()
    assert ["Copied" in lines[0], "Undid copying" in lines[1]] == [True, True]


async def test_quit_saves_the_tabs(make, places):
    app = make()
    async with app.run_test(size=SIZE) as pilot:
        await settle(app, pilot)
        await press(app, pilot, "ctrl+down")
        await pilot.press("question_mark")
        await pilot.press("super+q")
        for _ in range(50):
            if app._exit:
                break
            await asyncio.sleep(0.02)
    assert make().arrangement.panes[0].place.folder == places[0] / "sub"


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


def test_every_command_has_an_action_and_keys_are_unique():
    keys = [key for _, keys, *_ in COMMANDS for key in keys.split(",")]
    assert len(keys) == len(set(keys))
    for action, *_ in COMMANDS:
        assert hasattr(DevFilesApp, f"action_{action}")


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
