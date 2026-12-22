# DevFiles

A keyboard-first file manager for the Mac, with one or two panes, tabs and saved Views.

DevFiles is a [Textual](https://textual.textualize.io) app inside a small native Mac window. The app carries its own Python, so nothing else needs to be installed. The same file manager also runs in any terminal.

## Keys

Type the start of a name to jump to it. Commands work on the selected items, or on the one at the cursor. They are also in the menus, and `⌘P` or `F1` lists them all.

| Key | Does |
|---|---|
| `↑` `↓` | Previous and next item; with `shift` they extend the selection |
| `→` `←` | Expand and collapse the folder at the cursor. On an item inside an expanded folder, `←` goes to that folder |
| `home` `end` | Top and bottom of the list (`fn` with `←` and `→`) |
| `tab` `⇧tab` | Go round the sidebar and each pane |
| `⌃↓` `⌘↓` `⌘O` | Open the folder or file |
| `⌃↑` `⌘↑` | Go up a folder |
| `⇧⌘G` | Go to a folder, with the Mac's own dialog |
| `⌘←` `⌘→` | Move to the folder in the other pane. With one pane, DevFiles asks where |
| `⌥⌘←` `⌥⌘→` | Copy to the folder in the other pane |
| `delete` | Move to the Trash |
| `⌘delete` | Delete for good, without the Trash. DevFiles always asks first |
| `⌘U` `⌘Z` | Undo the last copy, move, rename, new item or Trash |
| `⌘R` | Refresh |
| `⇧⌘R` `⌘N` `⇧⌘N` | Rename, new folder, new file |
| `space` `⌘Y` | Quick Look |
| `⌥⌘F` | Filter the folder as you type; `esc` clears it |
| `⇧⌘A` `⌘A` | Select or deselect one item, select all |
| `⌘T` `⌘W` `⌘[` `⌘]` | New tab, close tab, previous and next tab |
| `⌘F` | Add the selected folder to the favorites, or the open one if no folder is selected |
| `⇧⌘F` | Add the selected file to the favorites |
| `⇧⌘S` `⇧⌘V` | Save the open tabs of both panes as a View, choose a View |
| `⌘B` | Show or hide the sidebar |
| `⇧⌘D` | Dropbox: download online-only files now |
| `⌘.` | Show or hide hidden files |

One or two panes, side by side or stacked, Show in Finder, Columns and Settings are in the menus only. In a terminal, choose them from the `F1` list. Many terminals keep the `⌘` shortcuts for themselves, and that list has those commands too.

macOS uses `⌃↑` and `⌃↓` for Mission Control and App Exposé unless you turn those off in System Settings ▸ Keyboard ▸ Keyboard Shortcuts. The `⌘` keys always work in the Mac app.

## Sidebar

The sidebar lists your Views, favorite folders, favorite files and Finder tags. `→` and `←` expand and collapse the section that the cursor is in, and clicking its title does the same. Files and Tags start collapsed.

`return` or a click opens an item. `delete` removes a View or a favorite from the list, without deleting any files. Right-click a View to rename, duplicate or delete it.

## Mouse

Drag items to the other pane, a folder, a tab or a favorite to move them. Hold `⌘` to copy instead, and `⌘`-click to select several. A terminal doesn't report `⌘` with the mouse, so use control or option there. Click a column title to sort. Dragging to or from other apps isn't supported.

## Your files are safe

- Nothing is overwritten without asking. An item you replace goes to the Trash.
- `delete` moves to the Trash. Only `⌘delete` erases items for good, and it asks every time.
- Moving to another disk removes the original only after comparing every byte of the copy with it.
- A copy that is stopped or fails leaves nothing behind under the final name.

## Dropbox

In a Dropbox folder, `☁` marks a file that is online-only and `✓` one that is on this Mac. `⇧⌘D` downloads online-only files. Dropbox may make them online-only again when the disk is low on space. To keep one offline for good, choose File ▸ Show in Finder, then "Make available offline" there.

## Style

The colours and the monospaced font come from the shared [DevStyle](https://github.com/jsglazer/devstyle) profile. Choose another in View ▸ Style Profile.

## What it stores

Settings, Views, favorites and the action log are in `~/.config/devfiles`.

## Building

DevFiles needs macOS 14 or later on a Mac with Apple silicon, Xcode and [uv](https://docs.astral.sh/uv/).

```sh
make app     # build and sign build/DevFiles.app
make dmg     # build, notarize and package dist/DevFiles-<version>.dmg
make check   # every test, ruff and SwiftLint
cd manager && uv run devfiles   # run in this terminal
```

## License

MIT
