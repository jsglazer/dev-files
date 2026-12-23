"""The bar above the panes. Its buttons work on the active pane."""

from collections.abc import Set as AbstractSet
from dataclasses import dataclass

from rich.cells import cell_len
from rich.segment import Segment
from rich.style import Style
from textual import events
from textual.message import Message
from textual.strip import Strip
from textual.widget import Widget

# Each command with what its button says.
BUTTONS = {
    "back": "‹ Back",
    "forward": "Forward ›",
    "move_tab(-1)": "« Move tab left",
    "move_tab(1)": "Move tab right »",
}


class MenuBar(Widget):
    @dataclass
    class Chosen(Message):
        action: str

    def __init__(self) -> None:
        super().__init__(id="menu-bar")
        self.usable: AbstractSet[str] = frozenset()

    def show(self, usable: AbstractSet[str]) -> None:
        """Say which buttons do something now."""
        self.usable = usable
        self.refresh()

    def render_line(self, y: int) -> Strip:
        colors = self.app.ds
        segments = [
            Segment(
                f" {text} ",
                self.rich_style
                + Style(
                    color=colors["fg" if action in self.usable else "muted"], dim=action not in self.usable
                ),
            )
            for action, text in BUTTONS.items()
        ]
        return Strip(segments).adjust_cell_length(self.size.width, self.rich_style)

    def on_click(self, event: events.Click) -> None:
        left = 0
        for action, text in BUTTONS.items():
            left += cell_len(text) + 2
            if event.x < left:
                self.post_message(self.Chosen(action))
                return
