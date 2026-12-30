# DevFiles

[![GitHub release](https://img.shields.io/github/v/release/jsglazer/dev-files?logo=github)](https://github.com/jsglazer/dev-files/releases) [![License](https://img.shields.io/badge/License-MIT-blue.svg)](https://github.com/jsglazer/dev-files/blob/main/LICENSE) [![Made with Claude](https://img.shields.io/badge/Made_with-Claude-D97756?logo=anthropic)](https://claude.ai) [![CI](https://github.com/jsglazer/dev-files/actions/workflows/ci.yml/badge.svg)](https://github.com/jsglazer/dev-files/actions/workflows/ci.yml) [![CodeQL](https://github.com/jsglazer/dev-files/actions/workflows/codeql.yml/badge.svg)](https://github.com/jsglazer/dev-files/actions/workflows/codeql.yml) [![OpenSSF Scorecard](https://api.scorecard.dev/projects/github.com/jsglazer/dev-files/badge)](https://securityscorecards.dev/viewer/?uri=github.com/jsglazer/dev-files)

A keyboard-first file manager for the Mac, with one or two panes, tabs and saved Views.

DevFiles is a [Textual](https://textual.textualize.io) app inside a small native Mac window. The app carries its own Python, so nothing else needs to be installed. The same file manager also runs in any terminal.

## Keys

Type the start of a name to jump to it. Commands work on the selected items, or on the one at the cursor. They are also in the menus, and `⌘P` or `F1` lists them all. In that list you can search by name or keys (`⇧⌘C` or `shift cmd c`) and click a column label to sort. The first column says what a command is for, such as Edit, View, Favs or Paths. A click shows what a command does; `return` or a double click runs it. As you search, the command that fits best is highlighted.

| Key | Does |
|---|---|
| `↑` `↓` | Previous and next item; with `shift` they extend the selection |
| `→` `←` | Expand and collapse the folder at the cursor. On an item inside an expanded folder, `←` goes to that folder |
| `home` `end` | Top and bottom of the list (`fn` with `←` and `→`) |
| `tab` `⇧tab` | Go round the sidebar and each pane |
| `⌘return` `⌃↓` `⌘↓` `⌘O` | Open the file, or the folder in a new tab |
| `⌃↑` `⌘↑` | Go up a folder. From a search result, go to the folder that it is in |
| `⌥⌘[` `⌥⌘]` | Go back and forward through the folders that the pane has shown |
| `⇧⌘↓` | Open the folder in a new tab to the right, without leaving the current one |
| `⇧⌘↑` | Open the folder in the last tab of the other pane |
| `⇧⌘G` | Go to a folder in a new tab, with the Mac's own dialog |
| `⌘←` `⌘→` | Move to the folder in the other pane. With one pane, DevFiles asks where |
| `⌥⌘←` `⌥⌘→` | Copy to the folder in the other pane |
| `delete` | Move to the Trash |
| `⌘delete` | Delete for good, without the Trash. DevFiles always asks first |
| `⌘U` `⌘Z` | Undo the last copy, move, rename, new item or Trash |
| `⌘R` | Refresh |
| `return` `⇧⌘R` | Rename |
| `⌘D` | Duplicate in the same folder, as `a 2.txt` |
| `⌘N` `⌥⌘N` | New folder, new file |
| `⇧⌘C` | Copy the path as `~/big folder/a.txt` |
| `⇧⌘H` | Copy the path as `$HOME/big folder/a.txt` |
| `⇧⌘S` | Copy the path for a shell, as `~/big\ folder/a.txt` |
| `⇧⌘N` | Copy the name |
| `space` `⌘Y` | Quick Look. In the Mac app, `↑` and `↓` go on to the previous and next item while it is open |
| `⌘I` | Get Info: kind, size, place, dates, tags and permissions. For a folder it adds up everything inside |
| `⌘F` | Find by name in the open folder and its subfolders |
| `⌥⌘F` | Find by name on This Mac |
| `⇧⌘F` | Filter the folder as you type; `esc` clears it |
| `⇧⌘A` `⌘A` | Select or deselect one item, select all |
| `⌘T` `⌘W` | New tab, close tab |
| `⇧⌘T` | Lock or unlock the tab |
| `[` `]` | Previous and next tab, with or without `⌘` |
| `` ` `` ``⌥` `` | Next tab, previous tab |
| `⇧⌘[` `⇧⌘]` | Move the tab left, move the tab right |
| `⌥↑` `⌥↓` | In the sidebar, move the View, favorite or tag up or down in its section |
| `⌃F` | Add the selected folders and files to the favorites. In an empty folder, add that folder |
| `⌘S` | Save the open tabs of both panes in the current View. If there is none, DevFiles asks for a name |
| `⌥⌘S` `⇧⌘V` | Save the open tabs as a new View, choose a View |
| `⌘B` | Show or hide the sidebar |
| `⇧⌘D` | Dropbox: download online-only files now |
| `⌘.` | Show or hide hidden files |
| `⌘,` | Settings |

One or two panes, side by side or stacked, Show in Finder and Columns are in the menus only. In a terminal, choose them from the `F1` list. Many terminals keep the `⌘` shortcuts for themselves, and that list has those commands too.

macOS uses `⌃↑` and `⌃↓` for Mission Control and App Exposé unless you turn those off in System Settings ▸ Keyboard ▸ Keyboard Shortcuts. The `⌘` keys always work in the Mac app.

## Search

`⌘F` reads the open folder and its subfolders. `⌥⌘F` asks Spotlight about the whole Mac, and widens a search that is already open. Results appear as you type, and commands work on them as on any other files. The line above the list shows where the item at the cursor is, and `esc` goes back to the folder.

A search shows the first 2,000 matches, and leaves out hidden items unless hidden files are shown. `⌘F` doesn't look inside folders that are only in the cloud, and says how many it left out.

In a very large folder, `⌘F` shows the first matches while it goes on reading. It keeps the names it has read for the next letters you type, for up to 30 seconds after it has read them all. `⌘R` reads them again at once.

## Tabs

Tabs that don't fit in one row go on in the next. The active tab of the pane in use has a coloured background.

The bar above the panes has buttons to go back, go forward, and move the tab left or right. They work on the pane in use. Each pane has its own history. Going back shows the tab that has the folder, or opens it in the current tab if that one was closed.

A folder opens only once in each pane: opening it again shows the tab that has it, and `⌘T` does nothing in a folder that is already open. Both panes can show the same folder. To allow duplicates, turn off "Prevent duplicate folders in a pane" in Settings.

A locked tab has a 🔒 and can't be closed. It also keeps its folder: going to another one from it, such as with `⌘↑`, opens a new tab. Lock or unlock a tab with `⇧⌘T`, or right-click it. Locks are saved with the open tabs and in Views. Opening a View still replaces all open tabs, locked ones too.

Right-click a tab to lock or close it, to move it left, right, first or last, or to move it to the other pane. A tab keeps its lock when it moves. If the other pane is hidden, it appears; if it already has the folder, it shows that tab. The last tab of a pane can't move away.

## Sidebar

The sidebar lists your Views, favorite folders, favorite files and Finder tags. `→` and `←` expand and collapse the section that the cursor is in, and clicking its title does the same. Files and Tags start collapsed.

`return` opens an item. A click only selects an item: double-click a View, favorite or tag to open it. A favorite folder opens in a new tab in the left or top pane. `delete` removes a View or a favorite from the list, without deleting any files. Right-click a View to save the open tabs in it, or to rename, duplicate or delete it.

To put Views, favorites or tags in another order, select one and press `⌥↑` or `⌥↓` (`⇧↑` and `⇧↓` do the same), or drag it to its new place. The right-click menu of a favorite also has Move up and Move down. Each section keeps its own order, and tags that you haven't moved yet come last, by name.

## Status bar

The left side lists what DevFiles has done. The right side shows the selection, the current View, and how many GB and what percent of the main disk are free. As in Finder, space that macOS can clear when it needs to counts as free.

## Mouse

Drag items to the other pane, a folder, a tab or a favorite to move them. Hold `⌘` to copy instead, and `⌘`-click to select several. A terminal doesn't report `⌘` with the mouse, so use control or option there. Click a column title to sort. Dragging to or from other apps isn't supported.

## Links from other apps

`devfiles://show?file=<full path, percent-encoded>` shows a file in its folder, with the cursor on it. It goes to the tab that has the folder, or opens a new one, and brings the window to the front. A link to a folder opens that folder. If a dialog is open, the link waits until you close it, and only the newest one waits. A link never opens, runs, moves or changes a file, and DevFiles ignores every other kind.

- If the path doesn't exist, the status bar says so and nothing else changes.
- A link clears the filter, search or selection in the pane it uses, so that the file is visible and the next command works only on it.
- For a hidden file, the folder opens and the status bar says that `⌘.` shows hidden files.
- Links need the Mac app. They don't reach DevFiles running in a terminal.

[DevPDF](https://github.com/jsglazer/dev-pdf) uses this link for Show in DevFiles, in the right-click menu of a tab.

```sh
open 'devfiles://show?file=/Users/me/Documents/My%20file.pdf'
```

## Your files are safe

- Nothing is overwritten without asking. An item you replace goes to the Trash.
- `delete` moves to the Trash. Only `⌘delete` erases items for good, and it asks every time.
- Moving to another disk removes the original only after comparing every byte of the copy with it.
- A copy that is stopped or fails leaves nothing behind under the final name.

## Dropbox

In a Dropbox folder, `☁` marks a file that is online-only and `✓` one that is on this Mac. `⇧⌘D` downloads online-only files. Dropbox may make them online-only again when the disk is low on space. To keep one offline for good, choose File ▸ Show in Finder, then "Make available offline" there.

## Style

The colours and the monospaced font come from the shared [DevStyle](https://github.com/jsglazer/devstyle) profile. Choose another in View ▸ Style Profile. The folder path above each file list has its own colour, `path`, which you can change in [DevStyle for Mac](https://github.com/jsglazer/dev-style); a profile without it uses its `muted` colour. The background of the sidebar's section titles, of the column headers above each file list and of the column labels in the command list is `heading-bg`; a profile without it uses its `selection` colour.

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
