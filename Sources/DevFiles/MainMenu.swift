import AppKit
import DevFilesCore

@MainActor
enum MainMenu {
    private static let up = String(UnicodeScalar(NSUpArrowFunctionKey).map(Character.init) ?? " ")
    private static let down = String(UnicodeScalar(NSDownArrowFunctionKey).map(Character.init) ?? " ")

    static func make(profileMenu: NSMenu) -> NSMenu {
        let main = NSMenu()
        add("DevFiles", to: main, [
            item("About DevFiles", #selector(NSApplication.orderFrontStandardAboutPanel(_:))),
            .separator(),
            key("Settings…", .settings, ","),
            .separator(),
            item("Hide DevFiles", #selector(NSApplication.hide(_:)), "h"),
            item("Hide Others", #selector(NSApplication.hideOtherApplications(_:)), "h", [.command, .option]),
            item("Show All", #selector(NSApplication.unhideAllApplications(_:))),
            .separator(),
            item("Quit DevFiles", #selector(NSApplication.terminate(_:)), "q"),
        ])
        add("File", to: main, fileItems)
        add("Edit", to: main, [
            key("Undo Last Change", .undo, "z"),
            .separator(),
            item("Paste Text", #selector(AppDelegate.pasteText), "v"),
            key("Select All", .selectAll, "a"),
            .separator(),
            key("Filter…", .filter, "f"),
        ])
        add("View", to: main, viewItems(profileMenu))
        add("Go", to: main, [
            key("Enclosing Folder", .goUp, up),
            key("Open Selected", .open, down),
            .separator(),
            key("Previous Tab", .previousTab, "["),
            key("Next Tab", .nextTab, "]"),
            .separator(),
            key("Go to Views", .showViews, "j"),
            key("Save View…", .saveView, "s"),
            key("Add to Favorites", .addFavorite, "d"),
        ])
        NSApp.windowsMenu = add("Window", to: main, [
            item("Minimize", #selector(NSWindow.performMiniaturize(_:)), "m"),
            item("Zoom", #selector(NSWindow.performZoom(_:))),
        ])
        return main
    }

    private static var fileItems: [NSMenuItem] {
        [
            key("Open", .open, "o"),
            key("Quick Look", .quickLook, "y"),
            key("Show in Finder", .reveal, "r"),
            key("Download Now", .download, "l"),
            .separator(),
            key("New Tab", .newTab, "t"),
            key("Close Tab", .closeTab, "w"),
            key("New Folder…", .newFolder, "n"),
            key("Rename…", .rename, "e"),
            .separator(),
            key("Move to Trash", .trash, "\u{8}"),
            key("Ask Before Moving to Trash", .confirmDelete, ""),
        ]
    }

    private static func viewItems(_ profileMenu: NSMenu) -> [NSMenuItem] {
        [
            key("Toggle Sidebar", .sidebar, "b"),
            key("One or Two Panes", .dualPane, "u"),
            key("Side by Side or Stacked", .splitDirection, "i"),
            .separator(),
            key("Columns…", .columns, "k"),
            key("Toggle Hidden Files", .hiddenFiles, "."),
            key("All Commands…", .commands, "p"),
            .separator(),
            submenu("Style Profile", profileMenu),
            item("Bigger", #selector(AppDelegate.makeTextBigger), "+"),
            item("Smaller", #selector(AppDelegate.makeTextSmaller), "-"),
            item("Standard Size", #selector(AppDelegate.resetTextSize), "0"),
            .separator(),
            item("Enter Full Screen", #selector(NSWindow.toggleFullScreen(_:)), "f", [.command, .control]),
        ]
    }

    @discardableResult
    private static func add(_ title: String, to main: NSMenu, _ items: [NSMenuItem]) -> NSMenu {
        let menu = NSMenu(title: title)
        menu.items = items
        main.addItem(submenu(title, menu))
        return menu
    }

    private static func submenu(_ title: String, _ menu: NSMenu) -> NSMenuItem {
        let holder = NSMenuItem(title: title, action: nil, keyEquivalent: "")
        holder.submenu = menu
        return holder
    }

    /// A command that the file manager carries out.
    private static func key(_ title: String, _ key: ManagerKey, _ equivalent: String) -> NSMenuItem {
        let made = item(title, #selector(AppDelegate.sendKey), equivalent)
        made.representedObject = key.rawValue
        return made
    }

    private static func item(
        _ title: String, _ action: Selector, _ key: String = "", _ modifiers: NSEvent.ModifierFlags = .command
    ) -> NSMenuItem {
        let item = NSMenuItem(title: title, action: action, keyEquivalent: key)
        item.keyEquivalentModifierMask = modifiers
        return item
    }
}
