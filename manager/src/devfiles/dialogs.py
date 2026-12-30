"""Questions and lists shown over the panes."""

import asyncio
from collections.abc import Callable, Sequence
from dataclasses import dataclass

from textual import events, work
from textual.app import ComposeResult
from textual.binding import Binding
from textual.containers import Horizontal, Vertical
from textual.content import Content
from textual.screen import ModalScreen
from textual.widgets import Input, OptionList, Static
from textual.widgets.option_list import Option

from .core.commands import Command, best, matching
from .core.entries import display
from .info import Measurement


@dataclass(frozen=True)
class Choice[Result]:
    key: str
    label: str
    result: Result


class ChoiceDialog[Result](ModalScreen[Result | None]):
    """A question answered with one key, the arrows and return, or a click. Esc gives None."""

    BINDINGS = [Binding("escape", "dismiss(None)", show=False)]

    def __init__(self, title: str, detail: str, choices: Sequence[Choice[Result]]) -> None:
        super().__init__()
        self._title, self._detail, self._choices = title, detail, choices

    def compose(self) -> ComposeResult:
        with Vertical(classes="dialog"):
            yield Static(Content(self._title), classes="dialog-title")
            if self._detail:
                yield Static(Content(self._detail), classes="dialog-detail")
            yield OptionList(*(Option(Content(f"{choice.key}  {choice.label}")) for choice in self._choices))

    def on_key(self, event) -> None:
        for choice in self._choices:
            if event.key == choice.key:
                event.stop()
                self.dismiss(choice.result)
                return

    def on_option_list_option_selected(self, event: OptionList.OptionSelected) -> None:
        self.dismiss(self._choices[event.option_index].result)


class ListDialog(ModalScreen[int | None]):
    """A list to choose one row from, in the middle of the screen or at a point on it. Esc or a click beside it gives None."""

    BINDINGS = [Binding("escape", "dismiss(None)", show=False)]

    def __init__(
        self, title: str, rows: Sequence[str], highlighted: int = 0, at: tuple[int, int] | None = None
    ) -> None:
        super().__init__()
        self._title, self._rows, self._highlighted, self._at = title, rows, highlighted, at

    def compose(self) -> ComposeResult:
        with Vertical(classes="dialog menu" if self._at else "dialog"):
            yield Static(Content(display(self._title)), classes="dialog-title")
            yield OptionList(*(Option(Content(display(row))) for row in self._rows))

    def on_mount(self) -> None:
        self.query_one(OptionList).highlighted = self._highlighted
        if self._at:
            self.styles.align = ("left", "top")
            self.call_after_refresh(self._place)

    def _place(self) -> None:
        """Put the menu at the point, or as near as it fits."""
        menu = self.query_one(".menu")
        x, y = self._at or (0, 0)
        menu.styles.offset = (
            max(0, min(x, self.size.width - menu.outer_size.width)),
            max(0, min(y, self.size.height - menu.outer_size.height)),
        )

    def on_click(self, event: events.Click) -> None:
        if event.widget is self:
            self.dismiss(None)

    def on_option_list_option_selected(self, event: OptionList.OptionSelected) -> None:
        self.dismiss(event.option_index)


class InfoDialog(ModalScreen[None]):
    """Labels and values about one item. The size of a folder is counted while it is open."""

    BINDINGS = [Binding("escape,enter,space,super+i", "dismiss(None)", show=False)]

    def __init__(self, title: str, rows: Sequence[tuple[str, str]], contents: Measurement | None) -> None:
        super().__init__()
        self._title, self._rows, self._contents = title, rows, contents

    def compose(self) -> ComposeResult:
        with Vertical(classes="dialog"):
            yield Static(Content(display(self._title)), classes="dialog-title info-title")
            for label, value in self._rows:
                with Horizontal(classes="info-row"):
                    yield Static(label, classes="info-label", markup=False)
                    yield Static(
                        Content(display(value)), classes="info-value", id=f"info-{label.split()[0].lower()}"
                    )

    def on_mount(self) -> None:
        if self._contents:
            self._show_size()
            self.set_interval(0.2, self._show_size)
            self._measure(self._contents)

    def on_unmount(self) -> None:
        # Quitting waits for threads.
        if self._contents:
            self._contents.stop = True

    @work
    async def _measure(self, contents: Measurement) -> None:
        await asyncio.to_thread(contents.run)
        self._show_size()

    def _show_size(self) -> None:
        if self._contents:
            self.query_one("#info-size", Static).update(Content(self._contents.text))

    def on_click(self, event: events.Click) -> None:
        if event.widget is self:
            self.dismiss(None)


class PromptDialog(ModalScreen[str | None]):
    """Asks for a line of text. `check` returns what is wrong with it, or nothing."""

    BINDINGS = [Binding("escape", "dismiss(None)", show=False)]

    def __init__(
        self,
        title: str,
        value: str = "",
        check: Callable[[str], str] = lambda _: "",
        select: int | None = None,
    ) -> None:
        super().__init__()
        self._title, self._value, self._check, self._select = title, value, check, select

    def compose(self) -> ComposeResult:
        with Vertical(classes="dialog"):
            yield Static(Content(self._title), classes="dialog-title")
            yield Input(self._value, select_on_focus=False)
            yield Static("", classes="dialog-problem")

    def on_mount(self) -> None:
        field = self.query_one(Input)
        end = len(self._value) if self._select is None else self._select
        field.selection = type(field.selection)(0, end)

    def on_input_changed(self) -> None:
        self.query_one(".dialog-problem", Static).update("")

    def on_input_submitted(self, event: Input.Submitted) -> None:
        problem = self._check(event.value)
        if problem:
            self.query_one(".dialog-problem", Static).update(Content(problem))
        else:
            self.dismiss(event.value)


@dataclass(frozen=True)
class Switch:
    label: str
    is_on: Callable[[], bool]
    toggle: Callable[[], None]


class SwitchesDialog(ModalScreen[None]):
    """Options that are turned on and off with return or space."""

    BINDINGS = [Binding("escape", "dismiss(None)", show=False), Binding("space", "toggle", show=False)]

    def __init__(self, title: str, switches: Sequence[Switch]) -> None:
        super().__init__()
        self._title, self._switches = title, switches

    def compose(self) -> ComposeResult:
        with Vertical(classes="dialog"):
            yield Static(Content(self._title), classes="dialog-title")
            yield OptionList(*(Option(self._text(switch)) for switch in self._switches))
            yield Static("return or space changes an option, esc closes", classes="dialog-detail")

    @staticmethod
    def _text(switch: Switch) -> Content:
        return Content(f"{'●' if switch.is_on() else '○'}  {switch.label}")

    def action_toggle(self) -> None:
        index = self.query_one(OptionList).highlighted
        if index is not None:
            self._switch(index)

    def on_option_list_option_selected(self, event: OptionList.OptionSelected) -> None:
        self._switch(event.option_index)

    def _switch(self, index: int) -> None:
        self._switches[index].toggle()
        listed = self.query_one(OptionList)
        for number, switch in enumerate(self._switches):
            listed.replace_option_prompt_at_index(number, self._text(switch))


class CommandList(OptionList):
    """A click only highlights a command, so that its description can be read. A double click runs it."""

    def on_click(self, event: events.Click) -> None:
        event.prevent_default()
        index = event.style.meta.get("option")
        if index is not None:
            self.highlighted = index
            if event.chain == 2:
                self.action_select()


class CommandsDialog(ModalScreen[str | None]):
    """Every command with its keys and what it does, to search and sort. Return runs the highlighted one."""

    BINDINGS = [
        Binding("escape", "dismiss(None)", show=False),
        Binding("up", "move(-1)", show=False),
        Binding("down", "move(1)", show=False),
        # ⌘ may still be down from ⌘P.
        Binding("super+enter", "run", show=False),
    ]
    FUNCTION_WIDTH = 10
    KEYS_WIDTH = 20
    HEADINGS = {"function": "Function", "written": "Keys", "label": "Command"}

    def __init__(self, commands: Sequence[Command]) -> None:
        super().__init__()
        self._commands = list(commands)
        # The column that the list is sorted by. At first the commands are grouped by what they are for.
        self._sort = ""
        self._reverse = False

    def compose(self) -> ComposeResult:
        with Vertical(classes="dialog commands"):
            yield Static("Commands", classes="dialog-title")
            with Horizontal(classes="command-search"):
                yield Static(id="function-space")
                yield Input(placeholder="Search keys", id="written-search", compact=True)
                yield Input(placeholder="Search commands", id="label-search", compact=True)
            with Horizontal(classes="command-headings"):
                for name in self.HEADINGS:
                    yield Static(id=name, markup=False)
            yield CommandList()
            yield Static("", classes="command-description", markup=False)
            yield Static("return or a double click runs the command, esc closes", classes="dialog-detail")

    def on_mount(self) -> None:
        self.query_one("#label-search").focus()
        self._show()

    def _show(self) -> None:
        """List the commands that fit both boxes, with the one that fits best highlighted."""
        listed = self.query_one(CommandList)
        label, written = (self.query_one(f"#{name}-search", Input).value for name in ("label", "written"))
        found = matching(self._commands, label, written)
        if self._sort:
            found.sort(key=lambda command: getattr(command, self._sort).casefold(), reverse=self._reverse)
        for name, title in self.HEADINGS.items():
            arrow = (" ▼" if self._reverse else " ▲") if name == self._sort else ""
            self.query_one(f"#{name}", Static).update(title + arrow)
        listed.clear_options()
        listed.add_options(Option(Content(self._row(command)), id=command.action) for command in found)
        listed.highlighted = best(found, label, written) if found else None
        self._describe()

    def _row(self, command: Command) -> str:
        return f"{command.function:<{self.FUNCTION_WIDTH}}{command.written:<{self.KEYS_WIDTH}}{command.label}"

    def _describe(self) -> None:
        option = self.query_one(CommandList).highlighted_option
        text = next(
            (command.description for command in self._commands if option and command.action == option.id), ""
        )
        self.query_one(".command-description", Static).update(text or "No command matches")

    def on_click(self, event: events.Click) -> None:
        name = event.widget.id if event.widget else None
        if name in self.HEADINGS:
            self._reverse = not self._reverse if name == self._sort else False
            self._sort = name
            self._show()

    def on_input_changed(self) -> None:
        self._show()

    def on_input_submitted(self) -> None:
        self.action_run()

    def action_run(self) -> None:
        self.query_one(CommandList).action_select()

    def action_move(self, step: int) -> None:
        listed = self.query_one(CommandList)
        if step > 0:
            listed.action_cursor_down()
        else:
            listed.action_cursor_up()

    def on_option_list_option_highlighted(self) -> None:
        self._describe()

    def on_option_list_option_selected(self, event: OptionList.OptionSelected) -> None:
        self.dismiss(event.option.id)
