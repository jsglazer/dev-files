import AppKit
import DevFilesCore

@MainActor
enum MainMenu {
    private static let up = String(UnicodeScalar(NSUpArrowFunctionKey).map(Character.init) ?? " ")
    private static let down = String(UnicodeScalar(NSDownArrowFunctionKey).map(Character.init) ?? " ")
    private static let left = String(UnicodeScalar(NSLeftArrowFunctionKey).map(Character.init) ?? " ")
    private static let right = String(UnicodeScalar(NSRightArrowFunctionKey).map(Character.init) ?? " ")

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
        add("Edit", to: main, editItems)
        add("View", to: main, viewItems(profileMenu))
        add("Go", to: main, [
            key("Back", .back, "[", [.command, .option]),
            key("Forward", .forward, "]", [.command, .option]),
            key("Enclosing Folder", .goUp, up),
            key("Open Selected", .open, down),
            alsoKey(.openWithReturn, "\r"),
            key("Open in Tab Behind", .openBehind, down, [.command, .shift]),
            key("Open in Other Pane", .openOpposite, up, [.command, .shift]),
            key("Go to Folder…", .goToFolder, "g", [.command, .shift]),
            .separator(),
            key("Previous Tab", .previousTab, "["),
            key("Next Tab", .nextTab, "]"),
            // With shift the Mac looks for the character that the key types.
            key("Move Tab Left", .moveTabLeft, "{", [.command, .shift]),
            key("Move Tab Right", .moveTabRight, "}", [.command, .shift]),
            .separator(),
            key("Views…", .showViews, "v", [.command, .shift]),
            key("Save View", .updateView, "s"),
            key("Save View As…", .saveView, "s", [.command, .option]),
            .separator(),
            key("Add to Favorites", .addFavorite, "f", [.control]),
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
            key("Get Info", .info, "i"),
            key("Show in Finder", .reveal),
            key("Download Online-Only Files", .download, "d", [.command, .shift]),
            .separator(),
            key("New Tab", .newTab, "t"),
            key("Close Tab", .closeTab, "w"),
            key("Lock or Unlock Tab", .lockTab, "t", [.command, .shift]),
            key("New Folder…", .newFolder, "n"),
            key("New File…", .newFile, "n", [.command, .option]),
            key("Rename…", .rename, "r", [.command, .shift]),
            key("Duplicate", .duplicate, "d"),
            .separator(),
            key("Move to Other Pane", .move, right),
            alsoKey(.move, left),
            key("Copy to Other Pane", .copy, right, [.command, .option]),
            alsoKey(.copy, left, [.command, .option]),
            .separator(),
            // The Delete key does this too. It isn't shown, because a menu would take it from text fields.
            key("Move to Trash", .trash),
            key("Delete Immediately…", .delete, "\u{8}"),
            key("Ask Before Moving to Trash", .confirmDelete),
        ]
    }

    private static var editItems: [NSMenuItem] {
        [
            key("Undo Last Change", .undo, "u"),
            alsoKey(.undo, "z"),
            .separator(),
            item("Paste Text", #selector(AppDelegate.pasteText), "v"),
            key("Select All", .selectAll, "a"),
            key("Select or Deselect Item", .toggleMark, "a", [.command, .shift]),
            .separator(),
            key("Copy Path", .copyPath, "c", [.command, .shift]),
            key("Copy Path with $HOME", .copyHomePath, "h", [.command, .shift]),
            key("Copy Path for a Shell", .copyShellPath, "s", [.command, .shift]),
            key("Copy Name", .copyName, "n", [.command, .shift]),
            .separator(),
            key("Find…", .find, "f"),
            key("Find on This Mac…", .findEverywhere, "f", [.command, .option]),
            key("Filter…", .filter, "f", [.command, .shift]),
        ]
    }

    private static func viewItems(_ profileMenu: NSMenu) -> [NSMenuItem] {
        [
            key("Refresh", .refresh, "r"),
            .separator(),
            key("Toggle Sidebar", .sidebar, "b"),
            key("One or Two Panes", .dualPane),
            key("Side by Side or Stacked", .splitDirection),
            .separator(),
            key("Columns…", .columns),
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
    private static func key(
        _ title: String, _ key: ManagerKey, _ equivalent: String = "", _ modifiers: NSEvent.ModifierFlags = .command
    ) -> NSMenuItem {
        let made = item(title, #selector(AppDelegate.sendKey), equivalent, modifiers)
        made.representedObject = key.rawValue
        return made
    }

    /// A second shortcut for a command. A menu item shows only one.
    private static func alsoKey(
        _ command: ManagerKey, _ equivalent: String, _ modifiers: NSEvent.ModifierFlags = .command
    ) -> NSMenuItem {
        let made = key("", command, equivalent, modifiers)
        made.isHidden = true
        made.allowsKeyEquivalentWhenHidden = true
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
