"""Finder tags, as stored in the extended attribute com.apple.metadata:_kMDItemUserTags."""

import plistlib

from .entries import Tag

ATTRIBUTE = "com.apple.metadata:_kMDItemUserTags"
# DevStyle tokens for Finder's colours, by number.
COLOR_TOKENS = {
    0: "muted",
    1: "muted",
    2: "success",
    3: "syn-heading-6",
    4: "info",
    5: "syn-heading-3",
    6: "error",
    7: "syn-heading-2",
}


def parse(data: bytes | None) -> tuple[Tag, ...]:
    """Read the attribute. Damaged data gives no tags."""
    if not data:
        return ()
    try:
        values = plistlib.loads(data)
    except Exception:  # noqa: BLE001 - plistlib raises many kinds of error for damaged data
        return ()
    if not isinstance(values, list):
        return ()
    found = []
    for value in values:
        if not isinstance(value, str):
            continue
        name, _, color = value.partition("\n")
        if name:
            found.append(Tag(name, int(color) if color in set("01234567") else 0))
    return tuple(found)


def query(name: str) -> str:
    """The Spotlight query for items with a tag."""
    return f'kMDItemUserTags == "{_escaped(name)}"'


def name_query(text: str) -> str:
    """The Spotlight query for items with some text in their name, in capitals or not."""
    return f'kMDItemFSName == "*{_escaped(text)}*"c'


def _escaped(text: str) -> str:
    return text.replace("\\", "\\\\").replace('"', '\\"').replace("*", "\\*")
