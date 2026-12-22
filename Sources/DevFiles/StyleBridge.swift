import AppKit
import DevFilesCore
import DevStyleKit
import Observation

/// Follows the DevStyle profile. Its CSS goes to a file that the file manager reads, and its monospaced font to the
/// terminal. A terminal has one font, so the profile's other fonts can't be used.
@MainActor
final class StyleBridge {
    let store = DevStyleStore()
    let file: URL
    var onChange: (() -> Void)?

    private static let scaleKey = "TextScale"
    private var appearance: NSKeyValueObservation?

    init() {
        file = FileManager.default.homeDirectoryForCurrentUser.appendingPathComponent(".config/devfiles/theme.css")
        write()
        observe()
        appearance = NSApp.observe(\.effectiveAppearance) { [weak self] _, _ in
            Task { @MainActor in self?.changed() }
        }
    }

    var scale: Double {
        get {
            let saved = UserDefaults.standard.double(forKey: Self.scaleKey)
            return saved == 0 ? 1 : TextScale.clamp(saved)
        }
        set {
            UserDefaults.standard.set(TextScale.clamp(newValue), forKey: Self.scaleKey)
            onChange?()
        }
    }

    var slot: DSAppearance {
        // The system's own appearance: the windows may be forced to the profile's.
        NSApp.effectiveAppearance.bestMatch(from: [.aqua, .darkAqua]) == .darkAqua ? .dark : .light
    }

    var theme: DSTheme { store.theme(for: slot) }

    var font: NSFont {
        let font = theme.platformFont("mono-font", sizeToken: "mono-size", scale: scale)
        return font.isFixedPitch ? font : .monospacedSystemFont(ofSize: font.pointSize, weight: .regular)
    }

    func choose(_ id: String) {
        do {
            try store.chooseProfile(id)
        } catch {
            NSAlert(error: error).runModal()
        }
    }

    private func observe() {
        withObservationTracking {
            _ = store.light
            _ = store.dark
        } onChange: { [weak self] in
            Task { @MainActor in
                self?.changed()
                self?.observe()
            }
        }
    }

    private func changed() {
        write()
        onChange?()
    }

    /// Without the file the manager uses its own copy of the default profile.
    private func write() {
        try? FileManager.default.createDirectory(at: file.deletingLastPathComponent(), withIntermediateDirectories: true)
        try? Data(theme.profile.css.utf8).write(to: file, options: .atomic)
    }
}
