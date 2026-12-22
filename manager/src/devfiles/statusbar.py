"""The two lines at the bottom: the actions so far on the left, the selection, free space and version on the right."""

from datetime import datetime

from textual.app import ComposeResult
from textual.containers import Horizontal, Vertical, VerticalScroll
from textual.content import Content
from textual.widgets import Static

from . import __version__

KEPT = 200


class StatusBar(Horizontal):
    def __init__(self) -> None:
        super().__init__(id="status")
        self.actions: list[str] = []

    def compose(self) -> ComposeResult:
        with VerticalScroll(id="actions", can_focus=False):
            yield Static("Ready", id="action-text")
        with Vertical(id="details"):
            with Horizontal():
                yield Static("", id="selection")
                yield Static("", id="free-space")
            with Horizontal():
                yield Static("", id="view-name")
                yield Static(f"DevFiles {__version__}", id="version")

    def add(self, text: str) -> None:
        """Show an action under the earlier ones. Scroll up to see those."""
        self.actions = [*self.actions, f"{datetime.now():%m-%d %H:%M:%S} {text}"][-KEPT:]
        self.query_one("#action-text", Static).update(Content("\n".join(self.actions)))
        actions = self.query_one("#actions")
        self.call_after_refresh(actions.scroll_end, animate=False)

    def show_selection(self, text: str) -> None:
        self.query_one("#selection", Static).update(Content(text))

    def show_free_space(self, text: str) -> None:
        self.query_one("#free-space", Static).update(Content(text))

    def show_view(self, name: str) -> None:
        self.query_one("#view-name", Static).update(Content(f"View: {name}" if name else "No View"))
