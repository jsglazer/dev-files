"""How DevFiles talks to DevFiles.app, which runs it in an embedded terminal.

The app sends keys, listed in protocol/keys.json. DevFiles answers through the window title:

``DEVFILES;state;<ask before deleting 0|1>;<#rrggbb background>;<percent-encoded name>`` describes the window.
``DEVFILES;quicklook;<percent-encoded path>;...`` asks the app to preview items.
``DEVFILES;choosefolder;<percent-encoded path>`` asks the app to show the Mac's dialog for choosing a folder, starting in
that one. The app answers by pasting ``DEVFILES;goto;<percent-encoded path>``.

The app also pastes ``DEVFILES;show;<percent-encoded path>`` when it gets a ``devfiles://show?file=`` link. Any app or web
page can send one, so it must never do more than show where something is.

The Swift side is Sources/DevFilesCore/Protocol.swift. The tests on both sides read protocol/keys.json.
"""

import os
from collections.abc import Iterable
from pathlib import Path
from urllib.parse import quote, unquote

QUICK_LOOK_LIMIT = 50
# Asks the terminal to report shift with the mouse instead of selecting text itself.
CAPTURE_SHIFT = "\x1b[>1s"


def is_hosted() -> bool:
    return "DEVFILES_HOST" in os.environ


def theme_file(config: Path) -> Path:
    """The DevStyle profile that DevFiles.app shows. A terminal uses the last one."""
    return Path(os.environ.get("DEVFILES_THEME") or config / "theme.css")


def state(name: str, confirm_delete: bool, background: str) -> str:
    if is_hosted():
        return f"DEVFILES;state;{int(confirm_delete)};{background};{_encoded(name)}"
    return f"{''.join(character for character in name if character.isprintable())} — DevFiles"


def quick_look(paths: Iterable[Path]) -> str:
    return ";".join(["DEVFILES;quicklook", *(_encoded(str(path)) for path in list(paths)[:QUICK_LOOK_LIMIT])])


def choose_folder(start: Path) -> str:
    return f"DEVFILES;choosefolder;{_encoded(str(start))}"


def chosen_folder(pasted: str) -> Path | None:
    """The folder in the app's answer, or None for any other pasted text."""
    return _pasted_path("DEVFILES;goto;", pasted)


def linked_item(pasted: str) -> Path | None:
    """The file or folder that a link asks to show, or None for any other pasted text."""
    return _pasted_path("DEVFILES;show;", pasted)


def _pasted_path(prefix: str, pasted: str) -> Path | None:
    if not is_hosted() or not pasted.startswith(prefix):
        return None
    path = unquote(pasted.removeprefix(prefix), errors="surrogateescape")
    # Python keeps two slashes at the start, which would make it another path than the same one with one.
    return Path("/" + path.lstrip("/")) if path.startswith("/") and "\0" not in path else None


def _encoded(text: str) -> str:
    return quote(text, errors="surrogateescape")


def title_sequence(text: str) -> str:
    return f"\x1b]2;{text}\x07"
