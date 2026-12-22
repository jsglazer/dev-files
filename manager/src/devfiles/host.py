"""How DevFiles talks to DevFiles.app, which runs it in an embedded terminal.

The app sends keys, listed in protocol/keys.json. DevFiles answers through the window title:

``DEVFILES;state;<ask before deleting 0|1>;<#rrggbb background>;<percent-encoded name>`` describes the window.
``DEVFILES;quicklook;<percent-encoded path>;...`` asks the app to preview items.

The Swift side is Sources/DevFilesCore/Protocol.swift. The tests on both sides read protocol/keys.json.
"""

import os
from collections.abc import Iterable
from pathlib import Path
from urllib.parse import quote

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


def _encoded(text: str) -> str:
    return quote(text, errors="surrogateescape")


def title_sequence(text: str) -> str:
    return f"\x1b]2;{text}\x07"
