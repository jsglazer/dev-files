"""Every command, with its keys and what it does, and the search in that list."""

import re
from typing import NamedTuple


class Command(NamedTuple):
    action: str
    keys: str
    # How the keys are written.
    written: str
    label: str
    description: str
    # What the command is for, in a word.
    function: str


# The ⌘ keys come from the Mac menus. So do f25 and later: those stand for menu items without a key. The only
# characters are [, ] and `, because typing goes to a file's name.
COMMANDS = [
    Command(
        "open",
        "super+enter,ctrl+down,super+down,super+o",
        "⌘return ⌃↓ ⌘↓ ⌘O",
        "Open, a folder in a new tab",
        "Opens the item at the cursor. A folder opens in a new tab of the same pane, and a file in its app.",
        "File",
    ),
    Command(
        "open_behind",
        "shift+super+down",
        "⇧⌘↓",
        "Open the folder in a tab behind this one",
        "Opens the folder at the cursor in a new tab to the right of the current one, which stays in front.",
        "Tabs",
    ),
    Command(
        "open_opposite",
        "shift+super+up",
        "⇧⌘↑",
        "Open the folder in the other pane",
        "Opens the folder at the cursor in the last tab of the other pane, and shows that pane if it is hidden.",
        "Tabs",
    ),
    Command(
        "go_up",
        "ctrl+up,super+up",
        "⌃↑ ⌘↑",
        "Go up a folder",
        "Shows the folder that this one is in. In search results, it shows the folder that the item is in.",
        "Go",
    ),
    Command(
        "go_to_folder",
        "shift+super+g",
        "⇧⌘G",
        "Go to a folder",
        "Asks for a folder and opens it in a new tab.",
        "Go",
    ),
    Command(
        "back",
        "alt+super+left_square_bracket",
        "⌥⌘[",
        "Go back",
        "Shows the folder that was in this pane before, in its own tab if that is still open.",
        "Go",
    ),
    Command(
        "forward",
        "alt+super+right_square_bracket",
        "⌥⌘]",
        "Go forward",
        "Shows the folder that Go back left. Going anywhere else ends this.",
        "Go",
    ),
    Command(
        "find",
        "super+f",
        "⌘F",
        "Find in this folder and its subfolders",
        "Finds files and folders by name, in the open folder and everything in it. Esc ends the search.",
        "Find",
    ),
    Command(
        "find_everywhere",
        "alt+super+f",
        "⌥⌘F",
        "Find on This Mac",
        "Finds files and folders by name on the whole Mac, with Spotlight. During a search it widens that one.",
        "Find",
    ),
    Command(
        "filter",
        "shift+super+f",
        "⇧⌘F",
        "Filter this folder",
        "Shows only the items in this list whose name has the text you type. Esc clears it.",
        "Find",
    ),
    Command(
        "move",
        "super+left,super+right",
        "⌘← ⌘→",
        "Move to the other pane",
        "Moves the selected items to the folder in the other pane. With one pane, it asks where to.",
        "Edit",
    ),
    Command(
        "copy",
        "alt+super+left,alt+super+right",
        "⌥⌘← ⌥⌘→",
        "Copy to the other pane",
        "Copies the selected items to the folder in the other pane. With one pane, it asks where to.",
        "Edit",
    ),
    Command(
        "copy_path('tilde')",
        "shift+super+c",
        "⇧⌘C",
        "Copy the path, as ~/…",
        "Puts the paths of the selected items on the clipboard, one per line, such as ~/big folder/a.txt.",
        "Paths",
    ),
    Command(
        "copy_path('home')",
        "shift+super+h",
        "⇧⌘H",
        "Copy the path, as $HOME/…",
        "Puts the paths of the selected items on the clipboard, one per line, such as $HOME/big folder/a.txt.",
        "Paths",
    ),
    Command(
        "copy_path('shell')",
        "shift+super+s",
        "⇧⌘S",
        "Copy the path for a shell, as ~/…",
        "As ⇧⌘C, with a backslash before spaces and other special characters, such as ~/big\\ folder/a.txt.",
        "Paths",
    ),
    Command(
        "copy_path('name')",
        "shift+super+n",
        "⇧⌘N",
        "Copy the name",
        "Puts the names of the selected items on the clipboard, one per line.",
        "Paths",
    ),
    Command(
        "trash",
        "backspace,delete,f30",
        "delete",
        "Move to the Trash",
        "Moves the selected items to the Trash. In the sidebar, it removes a View or a favorite.",
        "Edit",
    ),
    Command(
        "delete",
        "super+backspace",
        "⌘delete",
        "Delete immediately, without the Trash",
        "Deletes the selected items for good. It always asks first, and it can't be undone.",
        "Edit",
    ),
    Command(
        "undo",
        "super+u,super+z",
        "⌘U ⌘Z",
        "Undo the last change",
        "Reverses the last copy, move, rename, new item or move to the Trash.",
        "Edit",
    ),
    Command(
        "refresh",
        "super+r",
        "⌘R",
        "Refresh",
        "Reads the open folders and the Finder tags again. A search runs again.",
        "View",
    ),
    Command(
        "rename",
        "shift+super+r",
        "return ⇧⌘R",
        "Rename",
        "Renames the item at the cursor, or the View that is chosen in the sidebar.",
        "Edit",
    ),
    Command(
        "duplicate",
        "super+d",
        "⌘D",
        "Duplicate",
        "Copies the selected items in the folder they are in, under a free name such as “a 2.txt”.",
        "Edit",
    ),
    Command("new_folder", "super+n", "⌘N", "New folder", "Creates a folder in the open folder.", "Edit"),
    Command(
        "new_file", "alt+super+n", "⌥⌘N", "New file", "Creates an empty file in the open folder.", "Edit"
    ),
    Command(
        "quick_look",
        "super+y",
        "space ⌘Y",
        "Quick Look",
        "Previews the selected items without opening them.",
        "File",
    ),
    Command(
        "info",
        "super+i",
        "⌘I",
        "Get Info",
        "Shows the kind, size, place, dates, tags and permissions of the item at the cursor. For a folder it adds up "
        "everything inside.",
        "File",
    ),
    Command(
        "toggle_mark",
        "shift+super+a",
        "⇧⌘A",
        "Select or deselect the item",
        "Adds the item at the cursor to the selection, or takes it out.",
        "Edit",
    ),
    Command("select_all", "ctrl+a,super+a", "⌃A ⌘A", "Select all", "Selects every item in the list.", "Edit"),
    Command(
        "next_area(1)",
        "tab",
        "tab",
        "Next of the sidebar and the panes",
        "Moves the keyboard to the next of the sidebar and the panes that are showing.",
        "Go",
    ),
    Command(
        "next_area(-1)",
        "shift+tab",
        "⇧tab",
        "Previous of the sidebar and the panes",
        "Moves the keyboard to the previous of the sidebar and the panes that are showing.",
        "Go",
    ),
    Command(
        "new_tab",
        "super+t",
        "⌘T",
        "New tab",
        "Opens the selected folder in a new tab, or else the open one again. It does nothing if that would show a "
        "folder twice in the pane and Settings prevents it.",
        "Tabs",
    ),
    Command(
        "close_tab",
        "super+w",
        "⌘W",
        "Close tab",
        "Closes the tab. A locked tab stays, and so does the last tab of a pane.",
        "Tabs",
    ),
    Command(
        "lock_tab",
        "shift+super+t",
        "⇧⌘T",
        "Lock or unlock the tab",
        "A locked tab can't be closed and keeps its folder: going to another one from it opens a new tab.",
        "Tabs",
    ),
    Command(
        "previous_tab",
        "left_square_bracket,super+left_square_bracket,alt+grave_accent",
        "[ ⌘[ ⌥`",
        "Previous tab",
        "Shows the tab to the left, or the last one from the first.",
        "Tabs",
    ),
    Command(
        "next_tab",
        "right_square_bracket,super+right_square_bracket,grave_accent",
        "] ⌘] `",
        "Next tab",
        "Shows the tab to the right, or the first one from the last.",
        "Tabs",
    ),
    Command(
        "move_tab(-1)",
        "shift+super+left_square_bracket",
        "⇧⌘[",
        "Move the tab left",
        "Puts the tab before the one to its left.",
        "Tabs",
    ),
    Command(
        "move_tab(1)",
        "shift+super+right_square_bracket",
        "⇧⌘]",
        "Move the tab right",
        "Puts the tab after the one to its right.",
        "Tabs",
    ),
    Command(
        "favorite",
        "ctrl+f",
        "⌃F",
        "Add to the favorites",
        "Adds the selected folders to Folders in the sidebar and the selected files to Files. In an empty folder, it "
        "adds that folder.",
        "Favs",
    ),
    Command(
        "update_view",
        "super+s",
        "⌘S",
        "Save the open tabs in the current View",
        "Saves the tabs of both panes in the current View. Without one, it asks for a name.",
        "View",
    ),
    Command(
        "save_view",
        "alt+super+s",
        "⌥⌘S",
        "Save the open tabs as a new View",
        "Saves the tabs of both panes under a name, listed under Views in the sidebar.",
        "View",
    ),
    Command(
        "views",
        "shift+super+v",
        "⇧⌘V",
        "Choose a View",
        "Lists the saved Views. Choosing one replaces the open tabs.",
        "View",
    ),
    Command("sidebar", "super+b", "⌘B", "Show or hide the sidebar", "Shows or hides the sidebar.", "View"),
    Command(
        "download",
        "shift+super+d",
        "⇧⌘D",
        "Dropbox: download online-only files now",
        "Downloads the online-only files among the selected items, and inside selected folders.",
        "File",
    ),
    Command(
        "hidden",
        "super+full_stop",
        "⌘.",
        "Show or hide hidden files",
        "Shows or hides items whose name starts with a period. A search follows this too.",
        "View",
    ),
    Command(
        "dual",
        "f25",
        "menu",
        "One or two panes",
        "Switches between one and two panes. The pane in use stays.",
        "View",
    ),
    Command(
        "split",
        "f26",
        "menu",
        "Panes side by side or stacked",
        "Puts the two panes beside each other, or one above the other.",
        "View",
    ),
    Command(
        "reveal",
        "f27",
        "menu",
        "Show in Finder",
        "Shows the first selected item in a Finder window.",
        "File",
    ),
    Command("columns", "f28", "menu", "Columns", "Chooses the columns of the file lists.", "View"),
    Command(
        "settings",
        "super+comma",
        "⌘,",
        "Settings",
        "Asking before the Trash, duplicate folders in a pane, columns and hidden files.",
        "App",
    ),
    Command(
        "confirm_delete",
        "f31",
        "menu",
        "Ask before moving to the Trash, on or off",
        "Turns the question before moving items to the Trash on or off.",
        "App",
    ),
    Command("commands", "f1,super+p", "F1 ⌘P", "All commands", "Shows this list.", "App"),
    Command(
        "quit",
        "ctrl+q",
        "⌃Q ⌘Q",
        "Quit",
        "Saves the open tabs and quits. It asks first if files are still being changed.",
        "App",
    ),
]

_NAMES = {
    "⇧": ("shift",),
    "⌃": ("ctrl", "control"),
    "⌥": ("opt", "option", "alt"),
    "⌘": ("cmd", "command"),
    "↑": ("up",),
    "↓": ("down",),
    "←": ("left",),
    "→": ("right",),
}


def matching(commands: list[Command], label: str, keys: str) -> list[Command]:
    """The commands whose name has the text of one box and whose keys fit the other."""
    words = label.casefold().split()
    return [
        command
        for command in commands
        if all(word in command.label.casefold() for word in words) and has_keys(command.written, keys)
    ]


def best(commands: list[Command], label: str, keys: str) -> int:
    """Which of the matching commands is meant: "new folder" is that one, not "Open, a folder in a new tab"."""
    text = " ".join(label.casefold().split())

    def fit(command: Command) -> tuple[bool, bool, bool]:
        name = command.label.casefold()
        return name == text, bool(text) and name.startswith(text), _is_shortcut(command.written, keys)

    # The first one, if several fit equally well.
    return max(range(len(commands)), key=lambda index: fit(commands[index]))


def has_keys(written: str, query: str) -> bool:
    """Whether one of the shortcuts has every key asked for, as symbols or words: "⇧⌘C" or "shift cmd c"."""
    wanted = _keys(query)
    return any(all(_has_key(shortcut, key) for key in wanted) for shortcut in written.split())


def _is_shortcut(written: str, query: str) -> bool:
    """Whether one of the shortcuts has the keys asked for and no others."""
    wanted = _keys(query)
    for shortcut in written.split():
        main = shortcut.lstrip("⇧⌃⌥⌘")
        if (
            len(wanted) == len(shortcut) - len(main) + 1
            and all(_has_key(shortcut, key) for key in wanted)
            and any(key in wanted for key in (main.casefold(), *_NAMES.get(main, ())))
        ):
            return True
    return False


def _keys(query: str) -> list[str]:
    return re.findall(rf"[{''.join(_NAMES)}]|[^\s+{''.join(_NAMES)}-]+", query.casefold())


def _has_key(shortcut: str, key: str) -> bool:
    symbols = [character for character in shortcut if character in _NAMES]
    rest = "".join(character for character in shortcut if character not in _NAMES).casefold()
    if key in _NAMES:
        return key in symbols
    # One letter is the key itself, not the start of "command".
    names = [name for symbol in symbols for name in _NAMES[symbol]] if len(key) > 1 else []
    return rest.startswith(key) or any(name.startswith(key) for name in names)
