import AppKit
import DevFilesCore
import DevStyleKit

@MainActor
final class AppDelegate: NSObject, NSApplicationDelegate, NSMenuDelegate, NSMenuItemValidation {
    private var controller: ManagerWindowController?
    private var folder: String?
    /// From a link that arrived before there was a window.
    private var linkedPath: String?
    private lazy var style = StyleBridge()
    private let profileMenu = NSMenu(title: "Style Profile")

    func applicationWillFinishLaunching(_: Notification) {
        NSWindow.allowsAutomaticWindowTabbing = false
        profileMenu.delegate = self
        NSApp.mainMenu = MainMenu.make(profileMenu: profileMenu)
        style.onChange = { [weak self] in self?.controller?.applyStyle() }
    }

    func applicationDidFinishLaunching(_: Notification) {
        guard let manager = Bundle.main.resourceURL?.appendingPathComponent("manager/devfiles"),
              FileManager.default.isExecutableFile(atPath: manager.path)
        else {
            let alert = NSAlert()
            alert.messageText = "DevFiles is damaged"
            alert.informativeText = "The file manager inside the app is missing. Install DevFiles again."
            alert.runModal()
            NSApp.terminate(nil)
            return
        }
        controller = ManagerWindowController(manager: manager, folder: folder, style: style)
        controller?.showWindow(nil)
        NSApp.activate()
        if let linkedPath { controller?.show(path: linkedPath) }
        linkedPath = nil
    }

    /// Links from other apps. When one launches DevFiles, this comes before `applicationDidFinishLaunching`.
    func application(_: NSApplication, open urls: [URL]) {
        guard let path = urls.compactMap(ShowLink.path).last else { return }
        if let controller {
            controller.show(path: path)
        } else {
            linkedPath = path
        }
    }

    func applicationShouldTerminateAfterLastWindowClosed(_: NSApplication) -> Bool { true }

    func applicationShouldTerminate(_: NSApplication) -> NSApplication.TerminateReply {
        guard let controller, controller.isRunning else { return .terminateNow }
        // The manager saves the open tabs and quits. The app follows when its window closes.
        controller.requestClose()
        return .terminateCancel
    }

    // MARK: Menu commands

    @objc func sendKey(_ sender: NSMenuItem) {
        if let name = sender.representedObject as? String, let key = ManagerKey(rawValue: name) { controller?.send(key) }
    }

    @objc func pasteText(_ sender: Any?) { controller?.paste(sender) }
    @objc func makeTextBigger(_: Any?) { style.scale *= 1.1 }
    @objc func makeTextSmaller(_: Any?) { style.scale /= 1.1 }
    @objc func resetTextSize(_: Any?) { style.scale = 1 }
    @objc func followSharedStyle(_: Any?) { style.store.setFollowsShared(!style.store.followsShared) }

    @objc func chooseProfile(_ sender: NSMenuItem) {
        if let id = sender.representedObject as? String { style.choose(id) }
    }

    func validateMenuItem(_ item: NSMenuItem) -> Bool {
        if item.action == #selector(followSharedStyle) {
            item.state = style.store.followsShared ? .on : .off
            return style.store.canShare
        }
        if item.action == #selector(sendKey) || item.action == #selector(pasteText) {
            if item.representedObject as? String == ManagerKey.confirmDelete.rawValue {
                item.state = controller?.confirmsDelete == true ? .on : .off
            }
            return controller?.takesCommands == true
        }
        return true
    }

    func menuNeedsUpdate(_ menu: NSMenu) {
        guard menu === profileMenu else { return }
        let showing = style.theme.profile.id
        menu.items = DSSelection.menuProfiles(style.store.profiles).map { profile in
            let item = NSMenuItem(title: profile.name, action: #selector(chooseProfile), keyEquivalent: "")
            item.representedObject = profile.id
            item.state = profile.id == showing ? .on : .off
            return item
        }
        menu.items.append(.separator())
        menu.items.append(NSMenuItem(title: "Follow Shared Style", action: #selector(followSharedStyle), keyEquivalent: ""))
    }
}
