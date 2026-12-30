import Foundation

/// An sRGB colour with components from 0 to 1.
public struct PageColor: Equatable, Sendable {
    public let red: Double
    public let green: Double
    public let blue: Double

    /// Parses `#rrggbb`.
    public init?(hex: String) {
        guard hex.count == 7, hex.hasPrefix("#"), let value = UInt32(hex.dropFirst(), radix: 16) else { return nil }
        red = Double((value >> 16) & 0xFF) / 255
        green = Double((value >> 8) & 0xFF) / 255
        blue = Double(value & 0xFF) / 255
    }

    public var isDark: Bool {
        0.2126 * red + 0.7152 * green + 0.0722 * blue < 0.5
    }
}

/// What the file manager says through its terminal title. The format is defined in `manager/src/devfiles/host.py`.
public enum Report: Equatable, Sendable {
    case state(name: String, confirmDelete: Bool, background: PageColor)
    case quickLook([String])
    case chooseFolder(start: String)

    /// Returns nil for a title that is not a report.
    public init?(title: String) {
        let fields = title.split(separator: ";", omittingEmptySubsequences: false).map(String.init)
        guard fields.count >= 3, fields[0] == "DEVFILES" else { return nil }
        switch fields[1] {
        case "state":
            guard fields.count == 5, fields[2] == "0" || fields[2] == "1", let color = PageColor(hex: fields[3]),
                  let name = fields[4].removingPercentEncoding
            else { return nil }
            self = .state(name: name, confirmDelete: fields[2] == "1", background: color)
        case "quicklook":
            let paths = fields.dropFirst(2).compactMap(\.removingPercentEncoding).filter { $0.hasPrefix("/") }
            if paths.isEmpty { return nil }
            self = .quickLook(paths)
        case "choosefolder":
            guard fields.count == 3, let path = fields[2].removingPercentEncoding, path.hasPrefix("/") else { return nil }
            self = .chooseFolder(start: path)
        default:
            return nil
        }
    }
}

/// Keys that the menus and the mouse send to the file manager. `protocol/keys.json` lists the same ones, and the
/// tests on both sides check against it.
public enum ManagerKey: String, CaseIterable, Sendable {
    case goUp, back, forward, open, openWithReturn, openBehind, openOpposite, goToFolder, quit
    case newTab, closeTab, lockTab, previousTab, nextTab, moveTabLeft, moveTabRight
    case newFolder, newFile, rename, duplicate, move, copy
    case trash, delete, undo, refresh, selectAll, toggleMark, filter, find, findEverywhere
    case copyPath, copyHomePath, copyShellPath, copyName, quickLook, info, download, updateView, saveView
    case showViews, addFavorite, sidebar, hiddenFiles, commands, dualPane, splitDirection, reveal, columns
    case settings, confirmDelete, commandDown, commandUp, previewUp, previewDown, themeChanged

    public var bytes: [UInt8] {
        Array("\u{1B}[\(Self.codes[self] ?? "")".utf8)
    }

    /// The part after the semicolon is the modifiers: 5 is ⌃, 9 is ⌘, 10 is ⇧⌘ and 11 is ⌥⌘. The commands with 1 have no
    /// shortcut, or one that also edits text, so they use function keys that no keyboard has.
    private static let codes: [ManagerKey: String] = [
        .goUp: "1;9A",
        .open: "1;9B",
        .openWithReturn: "13;9u",
        .openBehind: "1;10B",
        .openOpposite: "1;10A",
        .move: "1;9D",
        .copy: "1;11D",
        .delete: "127;9u",
        .quit: letter("q"),
        .newTab: letter("t"),
        .closeTab: letter("w"),
        .lockTab: letter("t", 10),
        .previousTab: letter("["),
        .nextTab: letter("]"),
        .moveTabLeft: letter("[", 10),
        .moveTabRight: letter("]", 10),
        .back: letter("[", 11),
        .forward: letter("]", 11),
        .newFolder: letter("n"),
        .duplicate: letter("d"),
        .undo: letter("u"),
        .refresh: letter("r"),
        .selectAll: letter("a"),
        .quickLook: letter("y"),
        .info: letter("i"),
        .addFavorite: letter("f", 5),
        .find: letter("f"),
        .sidebar: letter("b"),
        .hiddenFiles: letter("."),
        .updateView: letter("s"),
        .commands: letter("p"),
        .goToFolder: letter("g", 10),
        .newFile: letter("n", 11),
        .copyPath: letter("c", 10),
        .copyHomePath: letter("h", 10),
        .copyShellPath: letter("s", 10),
        .copyName: letter("n", 10),
        .rename: letter("r", 10),
        .toggleMark: letter("a", 10),
        .download: letter("d", 10),
        .saveView: letter("s", 11),
        .showViews: letter("v", 10),
        .filter: letter("f", 10),
        .findEverywhere: letter("f", 11),
        .commandDown: "57383;1u",
        .commandUp: "57384;1u",
        .previewUp: "57385;1u",
        .previewDown: "57386;1u",
        .themeChanged: "57387;1u",
        .dualPane: "57388;1u",
        .splitDirection: "57389;1u",
        .reveal: "57390;1u",
        .columns: "57391;1u",
        .settings: letter(","),
        .trash: "57393;1u",
        .confirmDelete: "57394;1u",
    ]

    private static func letter(_ letter: Unicode.Scalar, _ modifiers: Int = 9) -> String {
        "\(letter.value);\(modifiers)u"
    }
}

/// A path for the file manager, sent as pasted text.
public enum PathMessage: String, Sendable {
    /// The answer to `Report.chooseFolder`.
    case goToFolder = "goto"
    /// The file or folder in a `ShowLink`.
    case show

    public func text(path: String) -> String {
        // Escaping everything unusual keeps control characters out of the terminal.
        let plain = CharacterSet(charactersIn: "abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789-._~/")
        return "DEVFILES;\(rawValue);\(path.addingPercentEncoding(withAllowedCharacters: plain) ?? "")"
    }

    public func bytes(path: String) -> [UInt8] {
        Array("\u{1B}[200~\(text(path: path))\u{1B}[201~".utf8)
    }
}

/// `devfiles://show?file=<absolute path, percent-encoded>`, the only link that DevFiles accepts. Any app or web page can
/// send one, so it must never do more than show where something is.
public enum ShowLink {
    /// The longest path that macOS accepts, in bytes.
    private static let longestPath = 1024

    /// The path in a link, or nil for any other link.
    public static func path(in link: URL) -> String? {
        guard let parts = URLComponents(url: link, resolvingAgainstBaseURL: false),
              parts.scheme?.lowercased() == "devfiles", parts.host?.lowercased() == "show", ["", "/"].contains(parts.path),
              let items = parts.queryItems, items.count == 1, items[0].name == "file",
              let path = items[0].value, path.hasPrefix("/"), !path.contains("\0"), path.utf8.count < longestPath
        else { return nil }
        return path
    }
}

public enum ManagerLaunch {
    /// Environment for the bundled file manager: the few variables it needs, plus its terminal's abilities.
    public static func environment(from current: [String: String], themeFile: String) -> [String] {
        var values = current.filter { ["HOME", "USER", "LOGNAME", "PATH", "TMPDIR"].contains($0.key) }
        values["LANG"] = "en_US.UTF-8"
        values["TERM"] = "xterm-256color"
        values["COLORTERM"] = "truecolor"
        values["DEVFILES_HOST"] = "1"
        values["DEVFILES_THEME"] = themeFile
        // Milliseconds to wait before a lone Esc counts as the Esc key.
        values["ESCDELAY"] = "25"
        return values.map { "\($0.key)=\($0.value)" }.sorted()
    }

    public static func arguments(folder: String?) -> [String] {
        folder.map { ["--", $0] } ?? []
    }
}

public enum TextScale {
    public static func clamp(_ scale: Double) -> Double {
        min(3, max(0.6, scale))
    }
}
