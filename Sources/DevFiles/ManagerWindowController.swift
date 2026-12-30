import AppKit
import DevFilesCore
import Quartz
import SwiftTerm

/// The window: the file manager, running in an embedded terminal. This class only passes on menu commands and the ⌘
/// key, and shows what the manager reports.
@MainActor
final class ManagerWindowController: NSWindowController, NSWindowDelegate, LocalProcessTerminalViewDelegate {
    private let terminal: LocalProcessTerminalView
    private let style: StyleBridge
    private(set) var isRunning = true
    private(set) var confirmsDelete = true
    /// Whether the manager has started and reads what it is sent.
    private var isReady = false
    /// What a link asked to show, until the manager can be told.
    private var linkedPath: String?
    private var commandIsDown = false
    private var monitor: Any?
    private var previews: [URL] = []

    init(manager: URL, folder: String?, style: StyleBridge) {
        // Wide enough for two panes with every column, if the screen is.
        let screen = NSScreen.main?.visibleFrame.size ?? NSSize(width: 1440, height: 900)
        let frame = NSRect(x: 0, y: 0, width: min(1480, screen.width), height: min(840, screen.height))
        terminal = LocalProcessTerminalView(frame: frame)
        self.style = style
        let window = PreviewWindow(
            contentRect: frame, styleMask: [.titled, .closable, .miniaturizable, .resizable], backing: .buffered, defer: false
        )
        super.init(window: window)
        window.previewSource = self
        window.previewKeys = PreviewKeys { [weak self] key in self?.send(key) }
        window.delegate = self
        window.isReleasedWhenClosed = false
        window.isRestorable = false
        window.tabbingMode = .disallowed
        window.titlebarAppearsTransparent = true
        window.title = "DevFiles"
        window.contentMinSize = NSSize(width: 560, height: 300)
        window.contentView = terminal
        window.center()
        window.setFrameAutosaveName("DevFiles")

        terminal.processDelegate = self
        applyStyle()
        watchCommandKey()
        terminal.startProcess(
            executable: manager.path,
            args: ManagerLaunch.arguments(folder: folder),
            environment: ManagerLaunch.environment(from: ProcessInfo.processInfo.environment, themeFile: style.file.path),
            currentDirectory: FileManager.default.homeDirectoryForCurrentUser.path
        )
        window.makeFirstResponder(terminal)
    }

    @available(*, unavailable)
    required init?(coder _: NSCoder) {
        fatalError("ManagerWindowController is created in code")
    }

    /// Whether menu commands can reach the manager. They can't while the dialog for choosing a folder is open.
    var takesCommands: Bool { isRunning && window?.attachedSheet == nil }

    func send(_ key: ManagerKey) {
        if isRunning { terminal.send(key.bytes) }
    }

    func paste(_ sender: Any?) {
        terminal.paste(sender ?? self)
    }

    func applyStyle() {
        terminal.font = style.font
        let page = style.theme.platformColor("bg")
        terminal.nativeBackgroundColor = page
        window?.backgroundColor = page
        window?.appearance = NSAppearance(named: style.theme.appearance == .dark ? .darkAqua : .aqua)
        send(.themeChanged)
    }

    /// Asks the manager to quit. It saves the open tabs, and asks first if files are still being changed.
    func requestClose() {
        window?.makeKeyAndOrderFront(nil)
        send(.quit)
    }

    // MARK: Links

    /// Shows a file in its folder, or a folder. A newer link replaces one that is still waiting.
    func show(path: String) {
        linkedPath = path
        if window?.isMiniaturized == true { window?.deminiaturize(nil) }
        window?.makeKeyAndOrderFront(nil)
        NSApp.activate()
        sendLinkedPath()
    }

    private func sendLinkedPath() {
        guard isReady, takesCommands, let path = linkedPath else { return }
        linkedPath = nil
        terminal.send(PathMessage.show.bytes(path: path))
    }

    func windowDidEndSheet(_: Notification) {
        // The folder chosen in the sheet goes first.
        DispatchQueue.main.async { [weak self] in self?.sendLinkedPath() }
    }

    // MARK: The ⌘ key

    /// Terminals don't report ⌘ with the mouse, so the manager is told when it goes down and up.
    private func watchCommandKey() {
        let events: NSEvent.EventTypeMask = [.flagsChanged, .leftMouseDown, .leftMouseDragged, .leftMouseUp]
        monitor = NSEvent.addLocalMonitorForEvents(matching: events) { [weak self] event in
            MainActor.assumeIsolated {
                guard let self, event.window === self.window else { return }
                self.setCommand(event.modifierFlags.contains(.command))
            }
            return event
        }
    }

    private func setCommand(_ isDown: Bool) {
        guard isDown != commandIsDown else { return }
        commandIsDown = isDown
        send(isDown ? .commandDown : .commandUp)
    }

    func windowDidResignKey(_: Notification) {
        setCommand(false)
    }

    // MARK: Window

    func windowShouldClose(_: NSWindow) -> Bool {
        guard isRunning else { return true }
        requestClose()
        return false
    }

    func windowWillClose(_: Notification) {
        if let monitor { NSEvent.removeMonitor(monitor) }
        monitor = nil
        if isRunning {
            isRunning = false
            terminal.terminate()
        }
    }

    // MARK: The manager's process

    func setTerminalTitle(source _: LocalProcessTerminalView, title: String) {
        guard isRunning, let report = Report(title: title) else { return }
        switch report {
        case let .state(name, confirmDelete, _):
            window?.title = name
            confirmsDelete = confirmDelete
            if !isReady {
                isReady = true
                DispatchQueue.main.async { [weak self] in self?.sendLinkedPath() }
            }
        case let .chooseFolder(start):
            DispatchQueue.main.async { [weak self] in self?.chooseFolder(from: start) }
        case let .quickLook(paths):
            // The panel takes the keyboard, so let the terminal finish reading first.
            DispatchQueue.main.async { [weak self] in self?.preview(paths) }
        }
    }

    private func chooseFolder(from start: String) {
        guard let window, window.attachedSheet == nil else { return }
        let panel = NSOpenPanel()
        panel.canChooseFiles = false
        panel.canChooseDirectories = true
        panel.directoryURL = URL(fileURLWithPath: start)
        panel.prompt = "Go"
        panel.message = "Choose a folder to show. Press ⇧⌘G again to type a path."
        panel.beginSheetModal(for: window) { [weak self] response in
            guard response == .OK, let self, self.isRunning, let url = panel.url else { return }
            self.terminal.send(PathMessage.goToFolder.bytes(path: url.path))
        }
    }

    func processTerminated(source _: TerminalView, exitCode: Int32?) {
        guard isRunning else { return }
        isRunning = false
        // After a crash the window stays, so that the message can be read.
        if exitCode == 0 { window?.close() }
    }

    func processFailedToStart(source _: TerminalView, error _: LocalProcessError) {
        isRunning = false
    }

    func sizeChanged(source _: LocalProcessTerminalView, newCols _: Int, newRows _: Int) {}
    func hostCurrentDirectoryUpdate(source _: TerminalView, directory _: String?) {}
}

// MARK: Quick Look

extension ManagerWindowController: @preconcurrency QLPreviewPanelDataSource {
    private func preview(_ paths: [String]) {
        previews = paths.map { URL(fileURLWithPath: $0) }
        guard let panel = QLPreviewPanel.shared() else { return }
        if panel.isVisible, panel.dataSource === self {
            panel.reloadData()
        }
        panel.makeKeyAndOrderFront(nil)
    }

    func numberOfPreviewItems(in _: QLPreviewPanel?) -> Int { previews.count }

    func previewPanel(_: QLPreviewPanel?, previewItemAt index: Int) -> (any QLPreviewItem)? {
        previews.indices.contains(index) ? previews[index] as NSURL : nil
    }
}

/// Quick Look asks the windows of the app who provides its items.
final class PreviewWindow: NSWindow {
    weak var previewSource: (any QLPreviewPanelDataSource)?
    var previewKeys: PreviewKeys?

    override func acceptsPreviewPanelControl(_: QLPreviewPanel?) -> Bool { previewSource != nil }
    override func beginPreviewPanelControl(_ panel: QLPreviewPanel?) {
        panel?.dataSource = previewSource
        panel?.delegate = previewKeys
    }

    override func endPreviewPanelControl(_ panel: QLPreviewPanel?) {
        panel?.dataSource = nil
        panel?.delegate = nil
    }
}

/// Passes ↑ and ↓ in the Quick Look panel on to the manager, which goes to that item and previews it. The window
/// controller can't be the panel's delegate: that is also a window delegate, so closing the panel would quit.
@MainActor
final class PreviewKeys: NSObject, @preconcurrency QLPreviewPanelDelegate {
    private let send: (ManagerKey) -> Void

    init(send: @escaping (ManagerKey) -> Void) {
        self.send = send
    }

    func previewPanel(_: QLPreviewPanel?, handle event: NSEvent?) -> Bool {
        guard let event, event.type == .keyDown,
              event.modifierFlags.isDisjoint(with: [.command, .option, .control, .shift])
        else { return false }
        switch event.specialKey {
        case .upArrow: send(.previewUp)
        case .downArrow: send(.previewDown)
        default: return false
        }
        return true
    }
}
