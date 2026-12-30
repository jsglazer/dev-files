import ast
import plistlib
import subprocess
from pathlib import Path

import pytest

import devfiles
from devfiles import scan
from devfiles.core import tags, theme
from devfiles.core.commands import COMMANDS, best, has_keys, matching
from devfiles.core.entries import (
    COLUMNS,
    Entry,
    Layout,
    Tag,
    arrange,
    count_text,
    display,
    find_typed,
    natural,
    outline,
    shell_path,
    short,
    size_text,
)
from devfiles.core.plan import Answer, PlanError, Step, check_name, plan, spare_name
from devfiles.core.views import Arrangement, History, Library, NameTaken, PaneTabs, Place
from devfiles.filelist import shown_columns

SOURCE = Path(devfiles.__file__).parent


def names(entries):
    return [entry.name for entry in entries]


def entry(name, **options):
    return Entry(Path("/x") / name, **options)


# ---------- The structure the audit asks for ----------


def test_core_never_imports_textual_or_changes_files():
    for file in (SOURCE / "core").glob("*.py"):
        for node in ast.walk(ast.parse(file.read_text())):
            modules = [alias.name for alias in node.names] if isinstance(node, ast.Import) else []
            if isinstance(node, ast.ImportFrom):
                modules = [node.module or ""]
            assert not {module.split(".")[0] for module in modules} & {
                "textual",
                "os",
                "shutil",
                "subprocess",
            }, file


def test_only_operations_uses_the_calls_that_change_files():
    risky = {"copy_item", "copy_metadata", "rename_exclusive", "rmdir", "unlink", "rmtree", "mkdir", "rename"}
    for file in SOURCE.glob("*.py"):
        if file.name in {"operations.py", "macos.py", "store.py"}:
            continue
        used = {
            node.func.attr
            for node in ast.walk(ast.parse(file.read_text()))
            if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute)
        }
        used -= {"rename"} if file.name == "app.py" else set()  # Operations.rename
        assert not used & risky, file


def test_no_shell_and_no_fixed_colours():
    for file in SOURCE.rglob("*.py"):
        assert "shell=True" not in file.read_text()
    assert "#" not in "".join(
        line.split("{", 1)[1] for line in (SOURCE / "devfiles.tcss").read_text().splitlines() if "{" in line
    )


# ---------- Lists ----------


def test_sorting_filtering_and_hidden_files():
    items = [entry("file 10"), entry("File 9"), entry(".secret"), entry("zoo", is_folder=True), entry("Élan")]
    assert names(arrange(items, Layout())) == ["zoo", "File 9", "file 10", "Élan"]
    assert names(arrange(items, Layout().sorted_by("name"))) == ["zoo", "Élan", "file 10", "File 9"]
    assert names(arrange(items, Layout(), "FILE")) == ["File 9", "file 10"]
    assert names(arrange(items, Layout(), "e\u0301l")) == ["Élan"]
    assert ".secret" in names(arrange(items, Layout(), hidden=True))


@pytest.mark.parametrize("column", COLUMNS)
def test_every_column_sorts_both_ways(column):
    first = Entry(Path("/x/a"), size=1, kind="A", modified=1, created=1, tags=(Tag("A"),))
    second = Entry(Path("/x/b"), size=2, kind="B", modified=2, created=2)
    layout = Layout(sort=column)
    assert names(arrange([second, first], layout)) == ["a", "b"]
    assert names(arrange([first, second], layout.sorted_by(column))) == ["b", "a"]


def test_natural_order_takes_any_digits():
    assert natural("²") != natural("2")
    assert natural("1" * 10_000) > natural("9")
    assert natural("007") == natural("7")


def test_columns_keep_their_order_and_the_name():
    layout = Layout().toggled("kind").toggled("name")
    assert layout.columns == ("name", "size", "tag", "modified", "created")
    assert layout.toggled("kind").columns == COLUMNS
    assert Layout.from_json(layout.to_json()) == layout
    assert Layout.from_json({"columns": 3, "sort": []}) == Layout()


def test_sizes():
    assert [size_text(size) for size in (None, 0, 999, 1000, 1_250_000, 999_950_000, 3 * 10**12)] == [
        "--", "0 B", "999 B", "1 KB", "1.2 MB", "1.0 GB", "3.0 TB",
    ]  # fmt: skip


def test_home_is_written_short():
    home = Path("/Users/me")
    assert [short(Path(path), home) for path in ("/Users/me", "/Users/me/a", "/Users/men")] == [
        "~",
        "~/a",
        "/Users/men",
    ]


def test_columns_fit_the_pane():
    everything = Layout()
    for width, columns in [(120, COLUMNS), (72, COLUMNS), (62, COLUMNS[:-1])]:
        assert tuple(name for name, _ in shown_columns(everything, width)) == columns
    for width in range(1, 200):
        assert sum(size for _, size in shown_columns(everything, width)) == width


def test_display_removes_what_could_harm_the_screen():
    assert display("a\nb\x1b[31m\u202egpj") == "a�b�[31m�gpj"
    assert display("[bold]👩‍👩‍👧 é") == "[bold]👩‍👩‍👧 é"
    assert count_text([Path("/a\tb")]) == "“a�b”"


# ---------- Tags ----------


def test_tags_are_read_with_and_without_colours():
    data = plistlib.dumps(["Red\n6", "School", "Odd\n99", "", 4], fmt=plistlib.FMT_BINARY)
    assert tags.parse(data) == (Tag("Red", 6), Tag("School"), Tag("Odd"))


@pytest.mark.parametrize("data", [None, b"", b"bplist00", b"junk", plistlib.dumps({"a": 1})])
def test_damaged_tags_are_ignored(data):
    assert tags.parse(data) == ()


def test_tag_query_escapes():
    assert tags.query('a"b\\c*') == 'kMDItemUserTags == "a\\"b\\\\c\\*"'


# ---------- Views ----------

A, B, C = (Place(folder=Path(path)) for path in ("/a", "/b", "/c"))


def test_tabs():
    tabs = PaneTabs((A,)).adding(B).adding(C)
    assert (tabs.place, tabs.active) == (C, 2)
    assert tabs.closing(2).place == B
    assert tabs.closing(0).place == C
    assert tabs.showing(3).place == A
    assert PaneTabs((A,)).closing(0).places == (A,)


def test_locked_tabs():
    def locks(tabs):
        return [place.locked for place in tabs.places]

    tabs = PaneTabs((A, B)).locking(0, True)
    assert locks(tabs) == [True, False] and tabs.closing(0) == tabs
    # Another place opens in a tab of its own, which isn't locked even if the place comes from a locked one.
    assert tabs.going_to(C) == PaneTabs((A, C, B), 1) and locks(tabs.going_to(C)) == [True, False, False]
    assert locks(tabs.adding(tabs.place)) == [True, False, False]
    assert locks(tabs.showing(1).going_to(tabs.place)) == [True, False]
    assert locks(PaneTabs((A, *tabs.places)).without_duplicates()) == [True, False]
    assert locks(tabs.moving(1)) == [False, True]
    assert locks(PaneTabs.from_json(tabs.to_json())) == [True, False]
    assert tabs.locking(0, False).closing(0).places == (B,)


def test_favorites_move():
    a, b, c = (Path(name) for name in ("/a", "/b", "/c"))
    library = Library(favorites=(a, b, c), files=(c, a))
    assert library.moving(a, c).favorites == (b, c, a)
    assert library.moving(c, a).favorites == (c, a, b)
    assert library.moving(b, c).files == (c, a)
    assert library.moving(a, Path("/gone")) == library


def test_tags_move():
    library = Library().moving_tag("c", "a", ["a", "b", "c"])
    assert library.tags == ("c", "a", "b") and Library.from_json(library.to_json()) == library
    # One that isn't in use now keeps its place.
    assert library.moving_tag("b", "c", ["c", "b", "d"]).tags == ("b", "c", "a", "d")
    assert library.tag_position("new") == 3
    assert Library.from_json({"tags": [3, "x", "x"]}).tags == ("x",)


def test_views_survive_saving():
    arrangement = Arrangement(
        (PaneTabs((A, Place(tag="Red")), 1), PaneTabs((B,))), dual=False, side_by_side=False
    )
    library = Library().saving("Work", arrangement).adding_favorites([Path("/a"), Path("/a")])
    assert Library.from_json(library.to_json()) == library
    assert library.favorites == (Path("/a"),)
    renamed = library.saving("Home", arrangement).renaming("Work", "Job")
    assert list(renamed.views) == ["Job", "Home"]
    with pytest.raises(NameTaken):
        renamed.renaming("Job", "Home")
    assert not library.without_view("Work").views
    assert not library.without_favorite(Path("/a")).favorites


@pytest.mark.parametrize(
    "value",
    [
        None,
        [],
        {"views": 3},
        {"views": [{"name": "x", "panes": [None, {}]}]},
        {"views": [3], "favorites": ["rel", 4]},
    ],
)
def test_damaged_views_are_left_out(value):
    assert Library.from_json(value) == Library()


# ---------- Plans ----------


def make_plan(sources, there=(), moving=True, folders=(), answer=Answer.SKIP, destination="/to"):
    return plan(
        [Path(source) for source in sources],
        Path(destination),
        moving,
        exists=lambda path: str(path) in there,
        is_folder=lambda path: str(path) in folders,
        ask=lambda source, target: answer,
    )


def test_plan_answers():
    assert make_plan(["/a/x"]) == [Step(Path("/a/x"), Path("/to/x"))]
    assert make_plan(["/a/x"], {"/to/x"}) == []
    assert make_plan(["/a/x"], {"/to/x"}, answer=None) is None
    assert make_plan(["/a/x"], {"/to/x"}, answer=Answer.REPLACE) == [Step(Path("/a/x"), Path("/to/x"), True)]
    assert (
        make_plan(["/a/x.txt"], {"/to/x.txt", "/to/x 2.txt"}, answer=Answer.KEEP_BOTH)[0].target.name
        == "x 3.txt"
    )


def test_same_folder():
    assert make_plan(["/to/x"], {"/to/x"}) == []
    assert make_plan(["/to/x"], {"/to/x"}, moving=False)[0].target.name == "x 2"


def test_two_items_with_one_name_never_replace_each_other():
    steps = make_plan(["/a/x", "/b/X"], answer=Answer.REPLACE)
    assert [(step.target.name, step.replace) for step in steps] == [("x", False), ("X 2", False)]


def test_folder_into_itself_is_refused():
    for destination in ("/a", "/a/b/c"):
        with pytest.raises(PlanError):
            make_plan(["/a"], folders={"/a"}, destination=destination)


def test_replacing_a_folder_that_contains_the_item_is_refused():
    with pytest.raises(PlanError):
        make_plan(["/to/x/x"], {"/to/x"}, answer=Answer.REPLACE)


def test_items_inside_other_items_go_once():
    assert len(make_plan(["/a", "/a/b"], folders={"/a"})) == 1


def test_names():
    assert spare_name("a.tar.gz", lambda name: name == "a 2.tar.gz") == "a 3.tar.gz"
    assert spare_name("v1.2", lambda _: False, is_folder=True) == "v1.2 2"
    assert len(spare_name("é" * 127, lambda _: False).encode()) <= 255
    for name in ("", " ", ".", "..", "a/b", "a\0", "x" * 256):
        with pytest.raises(PlanError):
            check_name(name)
    assert check_name("-rf [x]") == "-rf [x]"


# ---------- Colours ----------


def test_theme_flattens_and_falls_back():
    default = (SOURCE / "default-dark.css").read_text()
    colors = theme.flatten("--ds-bg: #000; --ds-fg: rgba(255, 255, 255, 0.5); --ds-accent: url(x);", default)
    assert (colors["bg"], colors["fg"], colors["accent"]) == ("#000000", "#808080", "#8f9bff")
    assert theme.is_dark(default)
    assert not theme.is_dark((SOURCE / "default-light.css").read_text())


def test_path_colour_falls_back_to_the_profiles_muted():
    default = (SOURCE / "default-dark.css").read_text()
    assert theme.flatten("--ds-muted: #657b83;", default)["path"] == "#657b83"
    assert theme.flatten("--ds-muted: #657b83; --ds-path: #4aa3e3;", default)["path"] == "#4aa3e3"
    assert theme.flatten("", default)["path"] == theme.flatten("", default)["muted"]


def test_heading_colour_falls_back_to_the_profiles_selection():
    default = (SOURCE / "default-dark.css").read_text()
    old = "--ds-bg: #000000; --ds-selection: #529a29;"
    assert theme.flatten(old, default)["heading-bg"] == "#529a29"
    own = theme.flatten(old + "--ds-heading-bg: #333333;", default)
    assert (own["heading-bg"], own["selection"]) == ("#333333", "#529a29")


def test_colours_can_have_decimals():
    default = (SOURCE / "default-dark.css").read_text()
    css = "--ds-bg: #000000; --ds-selection: rgba(151.79, 17.93, 300.5, 1);"
    assert theme.flatten(css, default)["selection"] == "#9812ff"


def test_every_colour_used_is_a_token():
    import re

    known = theme.flatten("", (SOURCE / "default-light.css").read_text())
    used = set(re.findall(r"\$ds-([a-z0-9-]+)", (SOURCE / "devfiles.tcss").read_text()))
    for name in ("filelist", "menubar", "pane", "sidebar", "app"):
        used |= set(re.findall(r'(?:colors|ds)\["([a-z0-9-]+)"\]', (SOURCE / f"{name}.py").read_text()))
    assert used | set(tags.COLOR_TOKENS.values()) <= known.keys()


def test_file_favorites_and_duplicated_views():
    home = PaneTabs((Place(folder=Path("/")),))
    library = Library(files=(Path("/a.txt"),)).saving("A", Arrangement((home, home)))
    library = library.saving("B", Arrangement((home, home))).duplicating("A").duplicating("A")
    assert list(library.views) == ["A", "A copy 2", "A copy", "B"]
    assert Library.from_json(library.to_json()) == library
    assert not library.without_file(Path("/a.txt")).files


def test_outline_keeps_folders_with_a_match_inside():
    folder, other = Entry(Path("/f"), is_folder=True), Entry(Path("/z"))
    inside = {folder.path: [Entry(Path("/f/match")), Entry(Path("/f/no"))]}
    rows = outline([other, folder], inside, Layout())
    assert [(row.name, row.depth) for row in rows] == [("f", 0), ("match", 1), ("no", 1), ("z", 0)]
    assert rows[0].is_expanded and not rows[3].is_expanded
    assert [row.name for row in outline([other, folder], inside, Layout(), "MAT")] == ["f", "match"]


def test_find_typed():
    listed = ["Beta", "alpha", "az", "b 2", "7"]
    assert [find_typed(listed, typed, 0) for typed in ("a", "AZ", "b ", "7", "q")] == [1, 2, 3, 4, None]
    assert find_typed(listed, "aa", 1) == 2
    assert find_typed(listed, "aa", 2) == 1


@pytest.mark.parametrize(
    ("path", "written"),
    [
        ("/h", "~"),
        ("/h/Camera Uploads/Pano", "~/Camera\\ Uploads/Pano"),
        ("/h/~a/é (1)'s $x.txt", "~/\\~a/é\\ \\(1\\)\\'s\\ \\$x.txt"),
        ("/other/a&b", "/other/a\\&b"),
        ("/~/a\nb", "/\\~/a$'\\n'b"),
    ],
)
def test_paths_for_a_shell(path, written):
    assert shell_path(Path(path), Path("/h")) == written
    out = subprocess.run(
        ["/bin/zsh", "-fc", f"printf %s {written}"], check=True, capture_output=True, env={"HOME": "/h"}
    )
    assert out.stdout.decode() == path


@pytest.mark.parametrize(
    ("query", "found"),
    [
        ("", True),
        ("⇧⌘C", True),
        ("shift cmd c", True),
        ("Cmd+Shift-C", True),
        ("c", True),
        ("comm", True),
        ("opt", False),
        ("cmd x", False),
        ("⌥", False),
    ],
)
def test_searching_for_keys(query, found):
    assert has_keys("⇧⌘C", query) == found


def test_keys_are_not_mixed_between_shortcuts():
    assert has_keys("⌃↓ ⌘O", "ctrl down") and not has_keys("⌃↓ ⌘O", "ctrl o")


def test_the_name_query_is_escaped():
    assert tags.name_query('a"*\\') == 'kMDItemFSName == "*a\\"\\*\\\\*"c'


def test_search_limit_and_cancelling(tmp_path):
    for number in range(5):
        (tmp_path / f"n{number}").write_text("")
    tree = scan.Tree(tmp_path, False)
    assert not tree.search("n", lambda: True).entries
    found = tree.search("n", lambda: False, limit=3)
    assert len(found.entries) == 3 and found.limited
    gone = scan.Tree(tmp_path / "gone", False)
    for _ in range(2):
        with pytest.raises(OSError):
            gone.search("n", lambda: False)


def test_a_search_goes_on_from_what_was_read(tmp_path, monkeypatch):
    root = tmp_path / "root"
    for number in range(3):
        (root / f"One{number}/deep.x").mkdir(parents=True)
        (root / f"One{number}/deep.x/\u00c9t\u00e9 {number}").write_text("")
    (root / ".one").mkdir()
    read = []
    names = scan._names
    monkeypatch.setattr(scan, "_names", lambda where, hidden: read.append(where) or names(where, hidden))
    tree = scan.Tree(root, False)
    # Out of time after the first folder.
    first = tree.search("one", lambda: False, seconds=0)
    assert not first.finished
    while not tree.search("one", lambda: False, seconds=0).finished:
        pass
    # Case and the way accents are stored don't matter.
    assert len(tree.search("E\u0301T\u00c9", lambda: False).entries) == 3
    assert {entry.name for entry in tree.search("one", lambda: False).entries} == {"One0", "One1", "One2"}
    assert len(read) == len(set(read)) == 7
    assert len(scan.Tree(root, True).search("one", lambda: False).entries) == 4
    assert not tree.is_stale
    monkeypatch.setattr(scan, "TREE_LIFETIME", -1)
    assert tree.is_stale


def test_moving_tabs():
    tabs = PaneTabs((A, B, C), 1)
    assert tabs.moving(-1) == PaneTabs((B, A, C), 0) and tabs.moving(1) == PaneTabs((A, C, B), 2)
    assert tabs.moving(-1).moving(-1) == tabs.moving(-1)
    assert tabs.putting(0, 2) == PaneTabs((B, C, A), 0) and tabs.putting(1, 0) == PaneTabs((B, A, C), 0)
    assert tabs.putting(2, 0) == PaneTabs((C, A, B), 2) and tabs.putting(2, 3) == tabs


def test_history():
    history = History().leaving(A).leaving(B)
    back = history.going_back(C)
    assert back == History((A,), (C,)) and back.going_forward(B) == history
    # Going elsewhere forgets what was ahead.
    assert back.leaving(B) == History((A, B))
    for _ in range(150):
        history = history.leaving(A)
    assert len(history.earlier) == 100


@pytest.mark.parametrize("command", COMMANDS, ids=lambda command: command.action)
def test_a_typed_name_or_shortcut_finds_its_command(command):
    found = matching(COMMANDS, command.label, "")
    assert found[best(found, command.label, "")] is command
    for keys in command.written.split():
        if keys != "menu":
            found = matching(COMMANDS, "", keys)
            assert found[best(found, "", keys)] is command
