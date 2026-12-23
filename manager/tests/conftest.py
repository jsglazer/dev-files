"""Fixtures that keep every test inside its own temporary folder."""

import os
import sys
import sysconfig
from pathlib import Path

import pytest

from devfiles import macos
from devfiles.operations import Operations

_allowed: list[str] = []
_CHANGES = {
    "os.remove",
    "os.rename",
    "os.mkdir",
    "os.rmdir",
    "os.truncate",
    "os.chmod",
    "os.link",
    "os.symlink",
}


def _outside(path: object) -> bool:
    if isinstance(path, int) or path is None:
        return False
    text = os.path.abspath(os.fsdecode(path))
    # Python writes its own bytecode caches.
    caches = "__pycache__" in text and text.startswith(
        (str(Path(__file__).parents[1]), sysconfig.get_path("stdlib"))
    )
    return (
        not caches
        and text != "/dev/null"
        and not any(text == root or text.startswith(root + "/") for root in _allowed)
    )


def _audit(event: str, arguments: tuple) -> None:
    if not _allowed:
        return
    if event in _CHANGES:
        changed = (
            arguments[:2]
            if event in {"os.rename", "os.link"}
            else arguments[1:2]
            if event == "os.symlink"
            else arguments[:1]
        )
        if any(_outside(path) for path in changed):
            raise AssertionError(f"A test tried to change {changed} outside its folder ({event})")
    elif event == "open":
        path, _, flags = arguments
        if (
            isinstance(flags, int)
            and flags & (os.O_WRONLY | os.O_RDWR | os.O_CREAT | os.O_TRUNC)
            and _outside(path)
        ):
            raise AssertionError(f"A test tried to write {path} outside its folder")


sys.addaudithook(_audit)


@pytest.fixture(autouse=True)
def only_the_test_folder(tmp_path, monkeypatch):
    """Fail any test that changes a file outside its folder, and hide the real home folder."""
    home = tmp_path / "home"
    home.mkdir()
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.delenv("DEVFILES_HOST", raising=False)
    monkeypatch.delenv("DEVFILES_THEME", raising=False)
    _allowed[:] = [str(tmp_path), str(tmp_path.resolve())]
    yield
    _allowed.clear()


class GuardedSystem:
    """The real macOS calls, kept inside one folder, with a Trash of its own."""

    def __init__(self, root: Path) -> None:
        self.root = root.resolve()
        self.bin = root / "trash"
        self.bin.mkdir()
        self.trash_error: OSError | None = None
        self.rename_error: OSError | None = None
        self.opened: list[Path] = []
        self.clipboard = ""

    def _check(self, *paths: Path) -> None:
        for path in paths:
            assert (path.parent.resolve() / path.name).is_relative_to(self.root), (
                f"{path} is outside the test folder"
            )

    def copy_item(self, source, target, cancelled):
        self._check(source, target)
        macos.copy_item(source, target, cancelled)

    def copy_metadata(self, source, target):
        self._check(source, target)
        macos.copy_metadata(source, target)

    def rename_exclusive(self, source, target):
        self._check(source, target)
        if self.rename_error:
            error, self.rename_error = self.rename_error, None
            raise error
        macos.rename_exclusive(source, target)

    def trash(self, path):
        self._check(path)
        if self.trash_error:
            raise self.trash_error
        target = self.bin / f"{len(list(self.bin.iterdir()))}-{path.name}"
        macos.rename_exclusive(path, target)
        return target

    def free_space(self):
        return 250_000_000_000, 1_000_000_000_000

    def open_item(self, path):
        self.opened.append(path)
        return ""

    def reveal(self, path):
        self.opened.append(path)
        return ""

    def copy_text(self, text):
        self.clipboard = text
        return True

    def quick_look(self, paths):
        self.opened.extend(paths)


@pytest.fixture
def system(tmp_path):
    return GuardedSystem(tmp_path)


@pytest.fixture
def operations(system):
    return Operations(system)
