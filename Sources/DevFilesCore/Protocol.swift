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
        default:
            return nil
        }
    }
}

/// Keys that the menus and the mouse send to the file manager. `protocol/keys.json` lists the same ones, and the
/// tests on both sides check against it.
public enum ManagerKey: String, CaseIterable, Sendable {
    case goUp, open, quit, newTab, closeTab, previousTab, nextTab, newFolder, rename, trash, undo, selectAll, filter
    case quickLook, reveal, download, saveView, showViews, addFavorite, sidebar, dualPane, splitDirection, hiddenFiles
    case columns, confirmDelete, settings, commands, commandDown, commandUp, themeChanged

    public var bytes: [UInt8] {
        Array("\u{1B}[\(code)".utf8)
    }

    private var code: String {
        switch self {
        case .goUp: "1;9A"
        case .open: "1;9B"
        case .trash: "127;9u"
        case .commandDown: "57383;1u"
        case .commandUp: "57384;1u"
        case .themeChanged: "57387;1u"
        default: "\(letter.value);9u"
        }
    }

    private var letter: Unicode.Scalar {
        switch self {
        case .quit: "q"
        case .newTab: "t"
        case .closeTab: "w"
        case .previousTab: "["
        case .nextTab: "]"
        case .newFolder: "n"
        case .rename: "e"
        case .undo: "z"
        case .selectAll: "a"
        case .filter: "f"
        case .quickLook: "y"
        case .reveal: "r"
        case .download: "l"
        case .saveView: "s"
        case .showViews: "j"
        case .addFavorite: "d"
        case .sidebar: "b"
        case .dualPane: "u"
        case .splitDirection: "i"
        case .hiddenFiles: "."
        case .columns: "k"
        case .confirmDelete: "x"
        case .settings: ","
        case .commands: "p"
        case .goUp, .open, .trash, .commandDown, .commandUp, .themeChanged: "\0"
        }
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
