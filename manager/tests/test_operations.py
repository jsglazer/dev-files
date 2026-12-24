import errno
import os
import stat
from pathlib import Path

import pytest

from devfiles import macos, scan
from devfiles import operations as module
from devfiles.core.plan import Step
from devfiles.core.tags import ATTRIBUTE
from devfiles.operations import PARTIAL_PREFIX, Progress


@pytest.fixture
def folders(tmp_path):
    source, target = tmp_path / "from", tmp_path / "to"
    source.mkdir()
    target.mkdir()
    return source, target


@pytest.fixture
def other_disk(monkeypatch):
    """Make every move behave as if the destination were on another disk."""

    class Everywhere:
        def __eq__(self, _):
            return False

        __hash__ = None

    real = Path.lstat

    def lstat(path):
        info = real(path)
        if not path.name.startswith("moved"):
            return info
        return _Info(info, Everywhere())

    monkeypatch.setattr(Path, "lstat", lstat)


class _Info:
    def __init__(self, info, device):
        self._info, self.st_dev = info, device

    def __getattr__(self, name):
        return getattr(self._info, name)


def tree(folder):
    return sorted(str(path.relative_to(folder)) for path in folder.rglob("*"))


def build(folder):
    (folder / "sub").mkdir(parents=True)
    (folder / "a.txt").write_text("alpha")
    (folder / "sub/b.txt").write_text("beta")
    (folder / "link").symlink_to("a.txt")
    (folder / "broken").symlink_to("nowhere")
    return folder


def no_partials(folder):
    return not [path for path in folder.rglob("*") if path.name.startswith(PARTIAL_PREFIX)]


def test_copy_keeps_links_dates_tags_and_permissions(operations, folders):
    source, target = folders
    item = build(source / "item")
    import plistlib
    import subprocess

    data = plistlib.dumps(["Red\n6"], fmt=plistlib.FMT_BINARY)
    subprocess.run(["/usr/bin/xattr", "-wx", ATTRIBUTE, data.hex(), str(item / "a.txt")], check=True)
    os.chmod(item / "a.txt", 0o640)
    os.utime(item / "sub", (1_000_000, 1_000_000))
    outcome = operations.copy([Step(item, target / "item")], Progress())
    copy = target / "item"
    assert not outcome.problems
    assert tree(copy) == tree(item)
    assert os.readlink(copy / "link") == "a.txt"
    assert macos.attribute(copy / "a.txt", ATTRIBUTE) == data
    assert stat.S_IMODE((copy / "a.txt").stat().st_mode) == 0o640
    assert (copy / "sub").stat().st_mtime == 1_000_000
    assert [tag.name for tag in scan.read(copy / "a.txt").tags] == ["Red"]


def test_nothing_is_overwritten_when_a_name_appears_late(operations, folders):
    source, target = folders
    (source / "x").write_text("new")
    (target / "x").write_text("old")
    for work in (operations.copy, operations.move):
        outcome = work([Step(source / "x", target / "x")], Progress())
        assert outcome.problems == ["“x”: something with that name is already there"]
        assert (target / "x").read_text() == "old"
        assert (source / "x").read_text() == "new"
        assert no_partials(target)


def test_replace_goes_to_the_trash_and_undo_brings_it_back(operations, system, folders):
    source, target = folders
    (source / "x").write_text("new")
    (target / "x").write_text("old")
    outcome = operations.move([Step(source / "x", target / "x", replace=True)], Progress())
    assert (target / "x").read_text() == "new"
    assert [path.read_text() for path in system.bin.iterdir()] == ["old"]
    assert not operations.undo(outcome.changes, Progress()).problems
    assert (target / "x").read_text() == "old"
    assert (source / "x").read_text() == "new"


def test_a_failed_replace_puts_the_old_item_back(operations, system, folders):
    source, target = folders
    (source / "x").write_text("new")
    (target / "x").write_text("old")
    system.rename_error = OSError(errno.EIO, "broken")
    outcome = operations.move([Step(source / "x", target / "x", replace=True)], Progress())
    assert outcome.problems and not outcome.changes
    assert (target / "x").read_text() == "old"
    assert (source / "x").read_text() == "new"


def test_replace_never_trashes_a_folder_that_contains_the_item(operations, folders):
    _, target = folders
    build(target / "x" / "x")
    outcome = operations.move([Step(target / "x/x", target / "x", replace=True)], Progress())
    assert outcome.problems
    assert (target / "x/x/a.txt").read_text() == "alpha"


def test_trash_failure_leaves_the_file(operations, system, folders):
    source, _ = folders
    (source / "x").write_text("keep")
    system.trash_error = OSError(errno.EIO, "no Trash here")
    outcome = operations.trash([source / "x"], Progress())
    assert outcome.problems == ["“x”: no Trash here"]
    assert (source / "x").read_text() == "keep"


def test_trash_and_undo(operations, folders):
    source, _ = folders
    build(source / "item")
    before = tree(source)
    outcome = operations.trash([source / "item"], Progress())
    assert not tree(source)
    assert not operations.undo(outcome.changes, Progress()).problems
    assert tree(source) == before


def test_undo_never_overwrites(operations, folders):
    source, target = folders
    (source / "x").write_text("moved")
    outcome = operations.move([Step(source / "x", target / "x")], Progress())
    (source / "x").write_text("someone else's")
    undone = operations.undo(outcome.changes, Progress())
    assert undone.problems and not undone.changes
    assert (source / "x").read_text() == "someone else's"
    assert (target / "x").read_text() == "moved"


def test_undo_copy_and_new_folder_use_the_trash(operations, system, folders):
    source, target = folders
    (source / "x").write_text("x")
    copied = operations.copy([Step(source / "x", target / "x")], Progress())
    made = operations.create_folder(target / "new")
    assert not operations.undo([*copied.changes, made], Progress()).problems
    assert not tree(target)
    assert len(list(system.bin.iterdir())) == 2


def test_rename_changes_only_the_case(operations, folders):
    source, _ = folders
    (source / "readme").write_text("x")
    operations.rename(source / "readme", source / "README")
    assert tree(source) == ["README"]
    (source / "other").write_text("y")
    with pytest.raises(FileExistsError):
        operations.rename(source / "other", source / "README")
    assert (source / "README").read_text() == "x"


def test_move_to_another_disk_checks_then_removes(operations, folders, other_disk):
    source, target = folders
    item = build(source / "moved")
    before = tree(item)
    outcome = operations.move([Step(item, target / "moved")], Progress())
    assert not outcome.problems
    assert tree(target / "moved") == before
    assert not item.exists()
    assert no_partials(target)


def test_move_to_another_disk_keeps_the_original_if_copying_fails(
    operations, system, folders, other_disk, monkeypatch
):
    source, target = folders
    item = build(source / "moved")
    before = tree(item)
    real = system.copy_item

    def fail_on_second(source, target, cancelled):
        if source.name == "b.txt":
            target.write_text("be")
            raise OSError(errno.ENOSPC, "full")
        real(source, target, cancelled)

    monkeypatch.setattr(system, "copy_item", fail_on_second)
    outcome = operations.move([Step(item, target / "moved")], Progress())
    assert outcome.problems == ["“moved”: the disk is full"]
    assert tree(item) == before
    assert not tree(target)


def test_move_to_another_disk_notices_a_bad_copy(operations, system, folders, other_disk, monkeypatch):
    source, target = folders
    item = source / "moved"
    item.write_text("good")
    monkeypatch.setattr(system, "copy_item", lambda source, target, cancelled: target.write_text("goof"))
    outcome = operations.move([Step(item, target / "moved")], Progress())
    assert "not the same" in outcome.problems[0]
    assert item.read_text() == "good"
    assert not tree(target)


def test_move_to_a_disk_that_keeps_tags_in_companion_files(
    operations, system, folders, other_disk, monkeypatch
):
    source, target = folders
    item = build(source / "moved")
    real = system.copy_item

    def copy(source, target, cancelled):
        real(source, target, cancelled)
        target.with_name(f"._{target.name}").write_bytes(b"tags")

    monkeypatch.setattr(system, "copy_item", copy)
    outcome = operations.move([Step(item, target / "moved")], Progress())
    assert not outcome.problems
    assert not item.exists()
    assert (target / "moved/sub/b.txt").read_text() == "beta"


@pytest.mark.parametrize("extra", ["other.txt", "._other.txt"])
def test_move_notices_an_unexpected_item_in_the_copy(
    operations, system, folders, other_disk, monkeypatch, extra
):
    source, target = folders
    item = build(source / "moved")
    before = tree(item)
    real = system.copy_item

    def copy(source, target, cancelled):
        real(source, target, cancelled)
        target.with_name(extra).write_text("extra")

    monkeypatch.setattr(system, "copy_item", copy)
    outcome = operations.move([Step(item, target / "moved")], Progress())
    assert "changed while it was being copied" in outcome.problems[0]
    assert tree(item) == before


def test_companion_files_that_go_with_their_item_are_no_problem(operations, folders, other_disk, monkeypatch):
    source, target = folders
    item = source / "moved"
    item.mkdir()
    for name in ("a.txt", "._a.txt", "b.txt", "._b.txt"):
        (item / name).write_text(name)
    real = Path.unlink

    def unlink(path, missing_ok=False):
        real(path, missing_ok)
        real(path.with_name(f"._{path.name}"), missing_ok=True)

    monkeypatch.setattr(
        module.os, "listdir", lambda path: sorted((p.name for p in Path(path).iterdir()), reverse=True)
    )
    monkeypatch.setattr(Path, "unlink", unlink)
    outcome = operations.move([Step(item, target / "moved")], Progress())
    assert not outcome.problems
    assert [change.kind for change in outcome.changes] == ["move"]
    assert not item.exists()


def test_a_file_changed_after_the_check_is_kept(operations, folders, other_disk, monkeypatch):
    source, target = folders
    item = build(source / "moved")
    real = operations._place

    def place(partial, step):
        (item / "a.txt").write_text("edited just now")
        (item / "new.txt").write_text("added just now")
        return real(partial, step)

    monkeypatch.setattr(operations, "_place", place)
    outcome = operations.move([Step(item, target / "moved")], Progress())
    assert "originals were kept" in outcome.problems[0]
    assert (item / "a.txt").read_text() == "edited just now"
    assert (item / "new.txt").read_text() == "added just now"


def test_cancel_midway_leaves_no_partial_copy(operations, system, folders, monkeypatch):
    source, target = folders
    item = build(source / "item")
    progress = Progress()
    real = system.copy_item

    def stop_after_one(*arguments):
        real(*arguments)
        progress.stop = True

    monkeypatch.setattr(system, "copy_item", stop_after_one)
    outcome = operations.copy([Step(item, target / "item")], progress)
    assert outcome.cancelled and not outcome.changes
    assert not tree(target)
    assert len(tree(item)) == 5


def test_copy_to_another_disk_can_stop_inside_a_large_file(tmp_path, monkeypatch):
    source = tmp_path / "large"
    source.write_bytes(os.urandom(5 << 20))
    monkeypatch.setattr(macos, "_clone", lambda *_: False)
    macos.copy_item(source, tmp_path / "whole", lambda: False)
    assert (tmp_path / "whole").read_bytes() == source.read_bytes()
    calls = []
    with pytest.raises(macos.Cancelled):
        macos.copy_item(source, tmp_path / "part", lambda: calls.append(1) or len(calls) > 2)
    with pytest.raises(FileExistsError):
        macos.copy_item(source, tmp_path / "whole", lambda: False)


def test_unreadable_file_is_reported_and_the_rest_go_on(operations, folders):
    source, target = folders
    (source / "secret").write_text("x")
    (source / "fine").write_text("y")
    os.chmod(source / "secret", 0)
    steps = [Step(source / name, target / name) for name in ("secret", "fine")]
    outcome = operations.copy(steps, Progress())
    assert outcome.problems == ["“secret”: macOS didn't allow it"]
    assert tree(target) == ["fine"]


ODD_NAMES = ["a\nb", "\x1b[31mred", "[bold]x", "-rf", "👩‍👩‍👧.txt", "a;b'c\"d", "$(touch x)", "é"]


@pytest.mark.parametrize("name", ODD_NAMES)
def test_odd_names_copy_move_rename_and_trash(operations, folders, name):
    source, target = folders
    (source / name).write_text("x")
    assert not operations.copy([Step(source / name, target / name)], Progress()).problems
    operations.rename(target / name, target / f"{name}2")
    assert not operations.trash([target / f"{name}2"], Progress()).problems
    assert not operations.move([Step(source / name, target / name)], Progress()).problems
    assert len(tree(target)) == 1


# ---------- Online-only files ----------


def dataless(monkeypatch, *names):
    monkeypatch.setattr(macos, "is_dataless", lambda info: info.st_ino in inodes)
    inodes = {path.lstat().st_ino for path in names}
    return inodes


def test_listing_never_opens_files(tmp_path, monkeypatch):
    cloud = tmp_path / "CloudStorage"
    folder = cloud / "Dropbox/Dev"
    folder.mkdir(parents=True)
    (folder / "online.txt").write_text("x")
    (folder / "local.txt").write_text("x")
    dataless(monkeypatch, folder / "online.txt")

    def refuse(*_, **__):
        raise AssertionError("a file was opened")

    monkeypatch.setattr("builtins.open", refuse)
    monkeypatch.setattr(os, "open", refuse)
    monkeypatch.setattr(Path, "open", refuse)
    found = {entry.name: entry.online_only for entry in scan.folder(folder, cloud)}
    assert found == {"online.txt": True, "local.txt": False}
    assert {entry.online_only for entry in scan.folder(folder, tmp_path / "elsewhere")} == {None}


def test_download_reads_only_online_files(operations, tmp_path, monkeypatch):
    item = build(tmp_path / "item")
    dataless(monkeypatch, item / "sub/b.txt")
    found = scan.online_only_files([item])
    assert found == [item / "sub/b.txt"]
    outcome = operations.download(found, Progress())
    assert not outcome.problems and not outcome.changes


def test_files_are_downloaded_before_leaving_the_cloud(operations, tmp_path, monkeypatch):
    dropbox = tmp_path / "CloudStorage/Dropbox"
    dropbox.mkdir(parents=True)
    (dropbox / "in").mkdir()
    (tmp_path / "out").mkdir()
    (dropbox / "x").write_text("x")
    asked = []
    monkeypatch.setattr(module.scan, "online_only_files", lambda paths, _: asked.append(list(paths)) or [])
    operations.move([Step(dropbox / "x", dropbox / "in/x")], Progress())
    assert not asked
    operations.move([Step(dropbox / "in/x", tmp_path / "out/x")], Progress())
    assert asked == [[dropbox / "in/x"]]


def test_locked_files_copy_and_leave_nothing_behind(operations, folders):
    source, target = folders
    for item in (source / "file", source / "folder/file"):
        item.parent.mkdir(exist_ok=True)
        item.write_text("x")
        os.chflags(item, stat.UF_IMMUTABLE)
    try:
        steps = [Step(source / name, target / name) for name in ("file", "folder")]
        outcome = operations.copy(steps, Progress())
        assert not outcome.problems
        assert (target / "file").read_text() == (target / "folder/file").read_text() == "x"
        assert (target / "file").stat().st_flags & stat.UF_IMMUTABLE
        assert no_partials(target)
    finally:
        for path in [*source.rglob("*"), *target.rglob("*")]:
            os.chflags(path, 0)


def test_delete_keeps_what_links_point_to(tmp_path, operations):
    kept, doomed = tmp_path / "kept", tmp_path / "doomed"
    kept.mkdir()
    (kept / "a").write_text("a")
    (doomed / "in").mkdir(parents=True)
    (doomed / "in/b").write_text("b")
    (doomed / "link").symlink_to(kept)
    outcome = operations.delete([doomed, tmp_path / "gone"], Progress())
    assert [change.kind for change in outcome.changes] == ["delete"]
    assert len(outcome.problems) == 1
    assert not doomed.exists() and (kept / "a").exists()


def test_delete_refuses_another_disk(tmp_path, operations):
    (tmp_path / "disk").mkdir()
    (tmp_path / "disk/a").write_text("a")
    with pytest.raises(OSError, match="another disk"):
        operations._erase(tmp_path / "disk", -1, Progress())
    assert (tmp_path / "disk/a").exists()


def test_new_file_never_overwrites(tmp_path, operations):
    (tmp_path / "a").write_text("a")
    with pytest.raises(FileExistsError):
        operations.create_file(tmp_path / "a")
    assert (tmp_path / "a").read_text() == "a"


def test_undo_leaves_an_item_that_took_the_name_of_a_copy(operations, folders):
    left, right = folders
    (left / "a.txt").write_text("a")
    copied = operations.copy([Step(left / "a.txt", right / "a.txt")], Progress())
    (right / "a.txt").rename(right / "kept.txt")
    (right / "a.txt").write_text("something else")
    undone = operations.undo(copied.changes, Progress())
    assert undone.problems and not undone.changes
    assert (right / "a.txt").read_text() == "something else"


def test_undo_a_copy_that_was_edited_in_place(operations, folders):
    left, right = folders
    (left / "a.txt").write_text("a")
    copied = operations.copy([Step(left / "a.txt", right / "a.txt")], Progress())
    (right / "a.txt").write_text("edited")
    assert not operations.undo(copied.changes, Progress()).problems
    assert not (right / "a.txt").exists()
