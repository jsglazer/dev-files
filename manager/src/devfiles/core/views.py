"""Tabs, panes and Views. A View is a named set of the open tabs in both panes."""

from collections.abc import Iterable
from dataclasses import dataclass, field, replace
from pathlib import Path

HISTORY_LIMIT = 100


@dataclass(frozen=True)
class Place:
    """What a tab shows: a folder, or everything with a Finder tag."""

    folder: Path | None = None
    tag: str = ""
    # A locked tab can't be closed or show another place. Two places are the same with or without it.
    locked: bool = field(default=False, compare=False)

    @property
    def title(self) -> str:
        if self.folder is None:
            return f"Tag: {self.tag}"
        return self.folder.name or str(self.folder)

    def to_json(self) -> dict:
        what = {"tag": self.tag} if self.folder is None else {"folder": str(self.folder)}
        return {**what, "locked": True} if self.locked else what

    @staticmethod
    def from_json(value: object) -> "Place | None":
        if isinstance(value, dict):
            folder, tag, locked = value.get("folder"), value.get("tag"), value.get("locked") is True
            if isinstance(folder, str) and folder.startswith("/"):
                return Place(folder=Path(folder), locked=locked)
            if isinstance(tag, str) and tag:
                return Place(tag=tag, locked=locked)
        return None


@dataclass(frozen=True)
class PaneTabs:
    """The tabs of one pane. There is always at least one."""

    places: tuple[Place, ...]
    active: int = 0

    @property
    def place(self) -> Place:
        return self.places[self.active]

    def going_to(self, place: Place) -> "PaneTabs":
        """Show a place in the active tab, or in a new one if that is locked."""
        if self.place.locked:
            return self.adding(place)
        place = replace(place, locked=False)
        return replace(self, places=(*self.places[: self.active], place, *self.places[self.active + 1 :]))

    def adding(self, place: Place) -> "PaneTabs":
        after = self.active + 1
        return PaneTabs((*self.places[:after], replace(place, locked=False), *self.places[after:]), after)

    def adding_behind(self, place: Place) -> "PaneTabs":
        """Add a tab to the right of the active one, which stays active."""
        return replace(self.adding(place), active=self.active)

    def adding_last(self, place: Place) -> "PaneTabs":
        return PaneTabs((*self.places, place), len(self.places))

    def opening(self, place: Place) -> "PaneTabs":
        """Show the tab that has a place, or add one."""
        return self.showing(self.places.index(place)) if place in self.places else self.adding(place)

    def without_duplicates(self) -> "PaneTabs":
        locked = {place for place in self.places if place.locked}
        places = tuple(replace(place, locked=place in locked) for place in dict.fromkeys(self.places))
        return PaneTabs(places, places.index(self.place))

    def locking(self, index: int, locked: bool) -> "PaneTabs":
        places = list(self.places)
        places[index] = replace(places[index], locked=locked)
        return replace(self, places=tuple(places))

    def closing(self, index: int) -> "PaneTabs":
        if len(self.places) == 1 or not 0 <= index < len(self.places) or self.places[index].locked:
            return self
        return self.without(index)

    def without(self, index: int) -> "PaneTabs":
        """Take a tab out, even a locked one. It must not be the only one."""
        rest = self.places[:index] + self.places[index + 1 :]
        active = self.active - 1 if index < self.active else self.active
        return PaneTabs(rest, min(active, len(rest) - 1))

    def showing(self, index: int) -> "PaneTabs":
        return replace(self, active=index % len(self.places))

    def moving(self, step: int) -> "PaneTabs":
        """Swap the active tab with the one beside it. At the end of the row it stays."""
        return self.putting(self.active, self.active + step)

    def putting(self, index: int, target: int) -> "PaneTabs":
        """Put a tab at another position in the row. The active one stays active."""
        if not 0 <= target < len(self.places):
            return self
        order = list(range(len(self.places)))
        order.insert(target, order.pop(index))
        return PaneTabs(tuple(self.places[old] for old in order), order.index(self.active))

    def to_json(self) -> dict:
        return {"tabs": [place.to_json() for place in self.places], "active": self.active}

    @staticmethod
    def from_json(value: object) -> "PaneTabs | None":
        if not isinstance(value, dict) or not isinstance(value.get("tabs"), list):
            return None
        places = tuple(place for item in value["tabs"] if (place := Place.from_json(item)))
        if not places:
            return None
        active = value.get("active")
        return PaneTabs(places, active if type(active) is int and 0 <= active < len(places) else 0)


@dataclass(frozen=True)
class History:
    """The places that a pane showed before the one it shows now, and those that going back left. The last is next."""

    earlier: tuple[Place, ...] = ()
    later: tuple[Place, ...] = ()

    def leaving(self, place: Place) -> "History":
        return History((*self.earlier, place)[-HISTORY_LIMIT:])

    def going_back(self, place: Place) -> "History":
        """Go to the last earlier place from the one showing."""
        return History(self.earlier[:-1], (*self.later, place))

    def going_forward(self, place: Place) -> "History":
        return History((*self.earlier, place), self.later[:-1])


@dataclass(frozen=True)
class Arrangement:
    """The tabs of both panes and how the panes are laid out."""

    panes: tuple[PaneTabs, PaneTabs]
    dual: bool = True
    # Side by side, or one above the other.
    side_by_side: bool = True

    def to_json(self) -> dict:
        return {
            "panes": [pane.to_json() for pane in self.panes],
            "dual": self.dual,
            "side_by_side": self.side_by_side,
        }

    @staticmethod
    def from_json(value: object) -> "Arrangement | None":
        if not isinstance(value, dict) or not isinstance(value.get("panes"), list):
            return None
        panes = [PaneTabs.from_json(item) for item in value["panes"]]
        if len(panes) != 2 or panes[0] is None or panes[1] is None:
            return None
        return Arrangement(
            (panes[0], panes[1]), value.get("dual") is not False, value.get("side_by_side") is not False
        )


class NameTaken(ValueError):
    pass


@dataclass(frozen=True)
class Library:
    """The saved Views and the favorite folders and files, in the order they are listed, and the order of the tags."""

    views: dict[str, Arrangement] = field(default_factory=dict)
    favorites: tuple[Path, ...] = ()
    files: tuple[Path, ...] = ()
    # The names of the Finder tags that were put in order. The others come after them.
    tags: tuple[str, ...] = ()

    def saving(self, name: str, arrangement: Arrangement) -> "Library":
        return replace(self, views={**self.views, name: arrangement})

    def renaming(self, old: str, new: str) -> "Library":
        if new != old and new in self.views:
            raise NameTaken(new)
        return replace(self, views={new if name == old else name: view for name, view in self.views.items()})

    def duplicating(self, name: str) -> "Library":
        """Add a copy of a View under it, named as Finder names copies."""
        if name not in self.views:
            return self
        copy, number = f"{name} copy", 2
        while copy in self.views:
            copy, number = f"{name} copy {number}", number + 1
        views = {}
        for key, view in self.views.items():
            views[key] = view
            if key == name:
                views[copy] = view
        return replace(self, views=views)

    def without_view(self, name: str) -> "Library":
        return replace(self, views={key: view for key, view in self.views.items() if key != name})

    def adding_favorites(self, folders: Iterable[Path]) -> "Library":
        return replace(self, favorites=tuple(dict.fromkeys((*self.favorites, *folders))))

    def without_favorite(self, folder: Path) -> "Library":
        return replace(self, favorites=tuple(path for path in self.favorites if path != folder))

    def adding_files(self, files: Iterable[Path]) -> "Library":
        return replace(self, files=tuple(dict.fromkeys((*self.files, *files))))

    def without_file(self, file: Path) -> "Library":
        return replace(self, files=tuple(path for path in self.files if path != file))

    def moving(self, path: Path, target: Path) -> "Library":
        """Put a favorite where another one of its section is. Those in between make room."""
        return replace(
            self, favorites=_moved(self.favorites, path, target), files=_moved(self.files, path, target)
        )

    def moving_view(self, name: str, target: str) -> "Library":
        return replace(self, views={key: self.views[key] for key in _moved(tuple(self.views), name, target)})

    def moving_tag(self, name: str, target: str, listed: Iterable[str]) -> "Library":
        """Put a tag where another one is, given the names of all tags as they are listed."""
        return replace(self, tags=_moved(tuple(dict.fromkeys((*self.tags, *listed))), name, target))

    def tag_position(self, name: str) -> int:
        return self.tags.index(name) if name in self.tags else len(self.tags)

    def to_json(self) -> dict:
        return {
            "views": [{"name": name, **view.to_json()} for name, view in self.views.items()],
            "favorites": [str(path) for path in self.favorites],
            "files": [str(path) for path in self.files],
            "tags": list(self.tags),
        }

    @staticmethod
    def from_json(value: object) -> "Library":
        if not isinstance(value, dict):
            return Library()
        views = {}
        saved = value.get("views")
        for item in saved if isinstance(saved, list) else []:
            view = Arrangement.from_json(item)
            if view and isinstance(item.get("name"), str) and item["name"]:
                views[item["name"]] = view
        tags = value.get("tags")
        names = [name for name in tags if isinstance(name, str)] if isinstance(tags, list) else []
        return Library(
            views, _paths(value.get("favorites")), _paths(value.get("files")), tuple(dict.fromkeys(names))
        )


def _moved[T](items: tuple[T, ...], item: T, target: T) -> tuple[T, ...]:
    if item not in items or target not in items:
        return items
    rest = [other for other in items if other != item]
    rest.insert(items.index(target), item)
    return tuple(rest)


def _paths(value: object) -> tuple[Path, ...]:
    listed = value if isinstance(value, list) else []
    paths = [Path(item) for item in listed if isinstance(item, str) and item.startswith("/")]
    return tuple(dict.fromkeys(paths))
