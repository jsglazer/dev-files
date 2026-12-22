# DevFiles

A keyboard-first file manager for the Mac, with one or two panes, tabs and saved Views.

DevFiles is a [Textual](https://textual.textualize.io) app inside a small native Mac window. The app carries its own Python, so nothing else needs to be installed. The same file manager also runs in any terminal.

## Keys

Commands work on the selected items, or on the one at the cursor. Press `?` for the full list. In the Mac app, most commands are also in the menus with a `⌘` shortcut.

| Key | Does |
|---|---|
| `↑` `↓` | Previous and next item; with `shift` they extend the selection |
| `←` `→` | Top and bottom of the list |
| `⌃↓` `⌘↓` `⌘O` | Open the folder or file |
| `⌃↑` `⌘↑` | Go up a folder |
| `c` `m` | Copy or move to the folder in the other pane. With one pane, DevFiles asks where |
| `d` | Move to the Trash |
| `u` | Undo the last copy, move, rename, new folder or Trash |
| `r` `n` | Rename, new folder |
| `space` | Quick Look |
| `/` | Filter the folder as you type; `esc` clears it |
| `x` `⌘A` | Select one item, select all |
| `tab` | Go to the other pane |
| `p` `o` | One or two panes, side by side or stacked |
| `t` `w` `[` `]` | New tab, close tab, previous and next tab |
| `v` | Go to the Views; `return` opens one, `r` renames it, `d` removes it |
| `s` | Save the open tabs of both panes as a View |
| `f` | Add the folder to the favorites |
| `b` | Show or hide the sidebar |
| `g` | Dropbox: download online-only files now |
| `e` | Show in Finder |
| `k` `,` | Columns, settings |
| `.` | Show or hide hidden files |

macOS uses `⌃↑` and `⌃↓` for Mission Control and App Exposé unless you turn those off in System Settings ▸ Keyboard ▸ Keyboard Shortcuts. The `⌘` keys always work in the Mac app.

## Mouse

Drag items to the other pane, a folder, a tab or a favorite to move them. Hold `⌘` to copy instead, and `⌘`-click to select several. A terminal doesn't report `⌘` with the mouse, so use control or option there. Click a column title to sort. Dragging to or from other apps isn't supported.

## Your files are safe

- Nothing is overwritten without asking. An item you replace goes to the Trash.
- `d` moves to the Trash. DevFiles has no permanent delete.
- Moving to another disk removes the original only after comparing every byte of the copy with it.
- A copy that is stopped or fails leaves nothing behind under the final name.

## Dropbox

In a Dropbox folder, `☁` marks a file that is online-only and `✓` one that is on this Mac. `g` downloads online-only files. Dropbox may make them online-only again when the disk is low on space. To keep one offline for good, press `e` and choose "Make available offline" in Finder.

## Style

The colours and the monospaced font come from the shared [DevStyle](https://github.com/jsglazer/devstyle) profile. Choose another in View ▸ Style Profile.

## What it stores

Settings, Views and the action log are in `~/.config/devfiles`.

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
