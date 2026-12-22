import DevFilesCore
import Foundation
import Testing

private struct Shared: Decodable {
    struct Key: Decodable { let bytes: String }
    struct Title: Decodable { let title: String; let confirmDelete: Bool; let background: String; let name: String }
    struct QuickLook: Decodable { let title: String; let paths: [String] }
    let keys: [String: Key]
    let titles: [Title]
    let quickLook: QuickLook

    static func load() throws -> Shared {
        let root = URL(fileURLWithPath: #filePath).deletingLastPathComponent().deletingLastPathComponent().deletingLastPathComponent()
        return try JSONDecoder().decode(Shared.self, from: Data(contentsOf: root.appendingPathComponent("protocol/keys.json")))
    }
}

@Test func keysMatchTheSharedList() throws {
    let shared = try Shared.load().keys.mapValues { Array($0.bytes.utf8) }
    let here = Dictionary(uniqueKeysWithValues: ManagerKey.allCases.map { ($0.rawValue, $0.bytes) })
    #expect(here == shared)
}

@Test func titlesMatchTheSharedList() throws {
    let shared = try Shared.load()
    for item in shared.titles {
        let color = try #require(PageColor(hex: item.background))
        #expect(Report(title: item.title) == .state(name: item.name, confirmDelete: item.confirmDelete, background: color))
    }
    #expect(Report(title: shared.quickLook.title) == .quickLook(shared.quickLook.paths))
}

@Test(arguments: [
    "", "zsh", "DEVFILES;state;1;#1e1e20", "DEVFILES;state;2;#1e1e20;a", "DEVFILES;state;1;red;a", "OTHER;state;1;#1e1e20;a",
    "DEVFILES;quicklook;", "DEVFILES;quicklook;relative", "DEVFILES;other;x",
])
func ignoresOtherTitles(title: String) {
    #expect(Report(title: title) == nil)
}

@Test func environmentIsMinimal() {
    let result = ManagerLaunch.environment(from: ["HOME": "/h", "SECRET": "s", "TERM": "dumb"], themeFile: "/t.css")
    #expect(result.contains("HOME=/h"))
    #expect(result.contains("TERM=xterm-256color"))
    #expect(result.contains("DEVFILES_HOST=1"))
    #expect(result.contains("DEVFILES_THEME=/t.css"))
    #expect(!result.contains { $0.hasPrefix("SECRET") })
}

@Test func argumentsProtectOddFolderNames() {
    #expect(ManagerLaunch.arguments(folder: "/-x") == ["--", "/-x"])
    #expect(ManagerLaunch.arguments(folder: nil).isEmpty)
}

@Test func brightnessAndScale() {
    #expect(PageColor(hex: "#1e1e20")?.isDark == true)
    #expect(PageColor(hex: "#ffffff")?.isDark == false)
    #expect(PageColor(hex: "1e1e20") == nil)
    #expect(TextScale.clamp(9) == 3)
}
