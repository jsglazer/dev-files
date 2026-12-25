import DevFilesCore
import Foundation
import Testing

private struct Shared: Decodable {
    struct Key: Decodable { let bytes: String }
    struct Title: Decodable { let title: String; let confirmDelete: Bool; let background: String; let name: String }
    struct QuickLook: Decodable { let title: String; let paths: [String] }
    struct ChooseFolder: Decodable { let title: String; let path: String }
    struct PastedPath: Decodable { let text: String; let path: String }
    let keys: [String: Key]
    let titles: [Title]
    let quickLook: QuickLook
    let chooseFolder: ChooseFolder
    let goTo: PastedPath
    let show: PastedPath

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
    #expect(Report(title: shared.chooseFolder.title) == .chooseFolder(start: shared.chooseFolder.path))
    #expect(PathMessage.goToFolder.text(path: shared.goTo.path) == shared.goTo.text)
    #expect(PathMessage.show.text(path: shared.show.path) == shared.show.text)
}

@Test(arguments: [
    ("devfiles://show?file=/a/b.txt", "/a/b.txt"),
    ("DEVFILES://Show/?file=%2Fa%2Fb%20%C3%A9%26%3F%23%3B%25.pdf", "/a/b é&?#;%.pdf"),
    ("devfiles://show?file=/a+b", "/a+b"),
])
func readsLinks(link: String, path: String) throws {
    #expect(ShowLink.path(in: try #require(URL(string: link))) == path)
}

@Test(arguments: [
    "devfiles://show", "devfiles://show?file=", "devfiles://show?file=a.txt", "devfiles://show?file=~/a", "devfiles://show?path=/a",
    "devfiles://open?file=/a", "devfiles://delete?file=/a", "devfiles://show/delete?file=/a", "devfiles:show?file=/a",
    "devfiles://show?file=/a&file=/b", "devfiles://show?file=/a&run=1", "devfiles://show?file=/a%00b", "devfiles://show?file=/%FF",
    "https://show?file=/a", "file:///a", "devfiles://show?file=/\(String(repeating: "a", count: 1024))",
])
func ignoresOtherLinks(link: String) throws {
    #expect(ShowLink.path(in: try #require(URL(string: link))) == nil)
}

@Test func linksCannotTypeIntoTheManager() {
    let sent = PathMessage.show.text(path: "/a\u{1B}[201~\r\u{7F}")
    #expect(sent.unicodeScalars.allSatisfy { (0x21 ... 0x7E).contains($0.value) })
}

@Test(arguments: [
    "", "zsh", "DEVFILES;state;1;#1e1e20", "DEVFILES;state;2;#1e1e20;a", "DEVFILES;state;1;red;a", "OTHER;state;1;#1e1e20;a",
    "DEVFILES;quicklook;", "DEVFILES;quicklook;relative", "DEVFILES;other;x", "DEVFILES;choosefolder;relative",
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
