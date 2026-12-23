"""What DevFiles remembers, in ~/.config/devfiles."""

import contextlib
import fcntl
import json
import os
import tempfile
from collections.abc import Callable, Iterator
from dataclasses import dataclass, field, replace
from datetime import datetime
from pathlib import Path

from .core.entries import Layout
from .core.views import Arrangement, Library

LOG_LIMIT = 1_000_000


@dataclass(frozen=True)
class Settings:
    confirm_delete: bool = True
    # Use one set of columns for every folder, instead of remembering each folder's own.
    same_columns: bool = True
    hidden_files: bool = False
    # Show a folder only once in each pane.
    unique_folders: bool = True
    sidebar: bool = True
    # The sections of the sidebar that are collapsed.
    collapsed: frozenset[str] = frozenset({"Files", "Tags"})
    layout: Layout = field(default_factory=Layout)
    folder_layouts: dict[str, Layout] = field(default_factory=dict)

    def layout_for(self, key: str) -> Layout:
        return self.layout if self.same_columns else self.folder_layouts.get(key, self.layout)

    def with_layout(self, key: str, layout: Layout) -> "Settings":
        if self.same_columns:
            return replace(self, layout=layout)
        return replace(self, folder_layouts={**self.folder_layouts, key: layout})

    def to_json(self) -> dict:
        return {
            "confirm_delete": self.confirm_delete,
            "same_columns": self.same_columns,
            "hidden_files": self.hidden_files,
            "unique_folders": self.unique_folders,
            "sidebar": self.sidebar,
            "collapsed": sorted(self.collapsed),
            "layout": self.layout.to_json(),
            "folder_layouts": {key: layout.to_json() for key, layout in self.folder_layouts.items()},
        }

    @staticmethod
    def from_json(value: object) -> "Settings":
        if not isinstance(value, dict):
            return Settings()
        folders = value.get("folder_layouts")
        collapsed = value.get("collapsed")
        return Settings(
            confirm_delete=value.get("confirm_delete") is not False,
            same_columns=value.get("same_columns") is not False,
            hidden_files=value.get("hidden_files") is True,
            unique_folders=value.get("unique_folders") is not False,
            sidebar=value.get("sidebar") is not False,
            collapsed=frozenset(name for name in collapsed if isinstance(name, str))
            if isinstance(collapsed, list)
            else Settings.collapsed,
            layout=Layout.from_json(value.get("layout")),
            folder_layouts={
                key: Layout.from_json(item)
                for key, item in (folders if isinstance(folders, dict) else {}).items()
            },
        )


class Store:
    def __init__(self, folder: Path) -> None:
        self.folder = folder
        self._log = folder / "actions.log"

    # ---------- Settings, Views and favorites, and the last session ----------

    def settings(self) -> Settings:
        return Settings.from_json(self._read("settings.json"))

    def save_settings(self, settings: Settings) -> None:
        self._write("settings.json", settings.to_json())

    def library(self) -> Library:
        return Library.from_json(self._read("views.json"))

    def update_library(self, change: Callable[[Library], Library]) -> Library:
        """Change the saved Views or favorites, keeping what another DevFiles saved in the meantime."""
        with self._locked():
            library = change(self.library())
            self._write("views.json", library.to_json())
        return library

    def session(self) -> tuple[Arrangement | None, str]:
        """The tabs that were open last, and the name of the current View."""
        value = self._read("session.json")
        view = value.get("view") if isinstance(value, dict) else None
        return Arrangement.from_json(value), view if isinstance(view, str) else ""

    def save_session(self, arrangement: Arrangement, view: str) -> None:
        self._write("session.json", {**arrangement.to_json(), "view": view})

    # ---------- The action log ----------

    def log(self, text: str) -> None:
        self.folder.mkdir(parents=True, exist_ok=True)
        with contextlib.suppress(FileNotFoundError):
            if self._log.stat().st_size > LOG_LIMIT:
                os.replace(self._log, self.folder / "actions.old.log")
        with self._log.open("a", encoding="utf-8", errors="replace") as file:
            file.write(f"{datetime.now():%Y-%m-%d %H:%M:%S} {text}\n")

    # ---------- Files ----------

    @contextlib.contextmanager
    def _locked(self) -> Iterator[None]:
        self.folder.mkdir(parents=True, exist_ok=True)
        with (self.folder / "views.lock").open("w") as file:
            fcntl.flock(file, fcntl.LOCK_EX)
            yield

    def _read(self, name: str) -> object:
        path = self.folder / name
        try:
            return json.loads(path.read_text(encoding="utf-8"))
        except FileNotFoundError:
            return None
        except (ValueError, RecursionError):
            # Keep a damaged file for the person to look at, instead of saving over it.
            with contextlib.suppress(OSError):
                os.replace(path, path.with_name(f"{name}.damaged-{datetime.now():%Y%m%d-%H%M%S}"))
            return None

    def _write(self, name: str, value: object) -> None:
        self.folder.mkdir(parents=True, exist_ok=True)
        descriptor, temporary = tempfile.mkstemp(prefix=f".{name}-", dir=self.folder)
        try:
            with os.fdopen(descriptor, "w", encoding="utf-8") as file:
                json.dump(value, file, indent=2)
                file.flush()
                os.fsync(file.fileno())
            os.replace(temporary, self.folder / name)
        except BaseException:
            with contextlib.suppress(OSError):
                os.unlink(temporary)
            raise
