import AppKit
import SwiftUI
import UniformTypeIdentifiers

/* The Mods tab of Minecraft Dungeons (CurseForge) and Minecraft Dungeons II (Nexus Mods), laid out like Bedrock's
 * Add-ons tab (ModsPage.swift): a catalog, a project page with Overview and Files, and the installed mods with Remove.
 * Mods are kept in Blockintosh's data folder and linked into the launch folder when the game starts; the player's
 * game folder is never changed (scripts/launcher_dungeons_mods.py). */

struct DungeonsModProject: Decodable, Identifiable, Equatable {
    let id: Int
    let name: String
    let summary: String
    let author: String
    var thumbnailUrl: String? = nil
    var downloads: Int? = nil
    var updatedAt: String? = nil
}
struct DungeonsModSearch: Decodable {
    let results: [DungeonsModProject]
    let total: Int
    var page: Int? = nil
    var pageSize: Int? = nil
    func hasNext(page: Int) -> Bool {
        let size = max(1, pageSize ?? 20)
        return !results.isEmpty && (page + 1) * size < min(total, 10000)
    }
}
struct DungeonsModRequirement: Decodable, Identifiable {
    let name: String
    let notes: String
    let project: Int?
    var id: String { name + ":" + String(project ?? 0) }
}
struct DungeonsModDetail: Decodable {
    let id: Int
    let name: String
    let summary: String
    let authors: [String]
    let description: String
    let descriptionError: String?
    let logoUrl: String?
    let screenshots: [ModScreenshot]
    let categories: [String]
    let downloadCount: Int
    var endorsements: Int? = nil
    let dateModified: String?
    var version: String? = nil
    let distributionAllowed: Bool
    let websiteUrl: String?
    var requirements: [DungeonsModRequirement] = []
}
struct DungeonsModFile: Decodable, Identifiable {
    let id: Int
    let name: String
    var version: String? = nil
    var fileName: String? = nil
    let format: String
    var size: Int? = nil
    var date: String? = nil
    let label: String
    let description: String
    let installable: Bool
    var note: String? = nil
    var websiteUrl: String? = nil
}
struct NexusAccount: Decodable, Equatable {
    let configured: Bool
    var name: String? = nil
    var premium: Bool? = nil
    var supporter: Bool? = nil
}
struct DungeonsModFiles: Decodable {
    let files: [DungeonsModFile]
    let websiteUrl: String?
    let distributionAllowed: Bool
    let hasNext: Bool
    /// "direct": the launcher downloads it; "website": the provider's own page does (CurseForge authors who require it,
    /// and Nexus Mods without Premium, whose Mod Manager Download comes back as an nxm:// link)
    let download: String
    var account: NexusAccount? = nil
}
struct InstalledDungeonsMod: Decodable, Identifiable, Equatable {
    let id: String
    let path: String
    var provider: String? = nil
    var project: Int? = nil
    var file: Int? = nil
    let name: String
    var version: String? = nil
    var fileName: String? = nil
    var author: String? = nil
    var thumbnailUrl: String? = nil
    var websiteUrl: String? = nil
    var installedAt: String? = nil
    let files: [String]
    let size: Int
    var complete: Bool? = nil
    /// Why the game can't load it: made for an earlier version of the game (launcher_dungeons_mods.OUTDATED), so
    /// Blockintosh leaves it out of the launch
    var problem: String? = nil
    var sourceLabel: String {
        switch provider {
        case "nexus": "Nexus Mods"
        case "curseforge": "CurseForge"
        case "game": "Game folder"
        default: "Imported file"
        }
    }
    /// A mod in the game folder's own ~mods: it loads too, and Blockintosh leaves it alone
    var inGameFolder: Bool { provider == "game" }
}
struct InstalledDungeonsMods: Decodable {
    let mods: [InstalledDungeonsMod]
    var gameFolder: [InstalledDungeonsMod]? = nil
    let running: Bool
}

/// Image hosts for each game's catalog (ModThumbnail): CurseForge's CDN, Nexus Mods' static delivery
private func modImageHosts(_ game: LauncherGame) -> [String] {
    game == .dungeons2 ? ["staticdelivery.nexusmods.com"] : ["forgecdn.net"]
}
/// A project or file page on the provider's own website, nowhere else
private func dungeonsModWebsite(_ value: String?) -> URL? {
    guard let value, let url = URL(string: value), url.scheme == "https", url.user == nil, url.password == nil,
          url.port == nil || url.port == 443,
          let host = url.host, ["curseforge.com", "www.curseforge.com", "www.nexusmods.com", "nexusmods.com"].contains(host)
    else { return nil }
    return url
}

extension LauncherModel {
    func refreshDungeonsMods(_ game: LauncherGame) async {
        guard let found = try? await request(["dungeons-mods-installed", "--game", game.rawValue], as: InstalledDungeonsMods.self)
        else { return }
        dungeonsMods[game.rawValue] = found.mods
        dungeonsGameFolderMods[game.rawValue] = found.gameFolder ?? []
        dungeonsGameRunning[game.rawValue] = found.running
    }

    func searchDungeonsMods(_ game: LauncherGame, query: String, sort: String, page: Int) async throws -> DungeonsModSearch {
        try await request(["dungeons-mods-search", "--game", game.rawValue, "--query", query, "--sort", sort, "--page", String(page)],
                          as: DungeonsModSearch.self)
    }

    func dungeonsModDetail(_ game: LauncherGame, project: Int) async throws -> DungeonsModDetail {
        try await request(["dungeons-mods-detail", "--game", game.rawValue, "--project", String(project)], as: DungeonsModDetail.self)
    }

    func dungeonsModFiles(_ game: LauncherGame, project: Int, page: Int) async throws -> DungeonsModFiles {
        try await request(["dungeons-mods-files", "--game", game.rawValue, "--project", String(project), "--page", String(page)],
                          as: DungeonsModFiles.self)
    }

    func installDungeonsMod(_ game: LauncherGame, project: Int, file: Int, page: Int) {
        guard canOperate else { return }
        run(["dungeons-mods-install", "--game", game.rawValue, "--project", String(project), "--file", String(file),
             "--page", String(page)], label: "Installing a " + game.accessibilityName + " mod")
    }

    func removeDungeonsMod(_ game: LauncherGame, _ mod: InstalledDungeonsMod) {
        guard canOperate else { return }
        run(["dungeons-mods-remove", "--game", game.rawValue, "--mod", mod.id], label: "Removing " + mod.name)
    }

    /// Mods the player downloaded themselves: a .pak, or a .zip, .7z or .rar with one
    func importDungeonsMods(_ game: LauncherGame) {
        guard canOperate else { return }
        let panel = NSOpenPanel()
        panel.canChooseFiles = true
        panel.canChooseDirectories = false
        panel.allowsMultipleSelection = true
        panel.allowedContentTypes = ["pak", "zip", "7z", "rar"].compactMap { UTType(filenameExtension: $0) }
        panel.message = "Add mods to " + game.accessibilityName + ". Blockintosh keeps them in its own library and loads them when you play; your game folder isn’t changed."
        guard panel.runModal() == .OK, !panel.urls.isEmpty else { return }
        run(["dungeons-mods-import", "--game", game.rawValue, "--files"] + panel.urls.map(\.path), label: "Importing mods")
    }

    /// An nxm:// link from Nexus Mods' Mod Manager Download. Its download key goes to the backend in the environment,
    /// not the arguments, and isn't logged.
    func installNexusLink(_ url: URL) {
        guard url.host?.lowercased() == "minecraftdungeons2" else {
            error = "That Nexus Mods link is for another game. Blockintosh installs Minecraft Dungeons II mods."
            return
        }
        guard canOperate else {
            error = "Close the game and wait for the current launcher operation to finish, then use Mod Manager Download again."
            return
        }
        run(["dungeons-mods-nxm"], label: "Installing a Minecraft Dungeons II mod from Nexus Mods",
            environment: ["BOM_NXM_URL": url.absoluteString])
    }

    func refreshNexusAccount() async {
        nexusAccount = try? await request(["nexus-account"], as: NexusAccount.self)
    }

    /// Keep the player's personal API key in Keychain (BedrockCredentials, over its stdin), then check it with Nexus.
    func saveNexusKey(_ key: String) async throws {
        let helper = Bundle.main.bundleURL.appendingPathComponent("Contents/MacOS/BedrockCredentials")
        let payload = try JSONSerialization.data(withJSONObject: ["action": "nexus-write", "account": "personal",
                                                                  "value": key.trimmingCharacters(in: .whitespacesAndNewlines)])
        try await Task.detached {
            let task = Process()
            task.executableURL = helper
            let input = Pipe(), output = Pipe()
            task.standardInput = input
            task.standardOutput = output
            task.standardError = output
            try task.run()
            input.fileHandleForWriting.write(payload)
            try input.fileHandleForWriting.close()
            _ = output.fileHandleForReading.readDataToEndOfFile()
            task.waitUntilExit()
            guard task.terminationStatus == 0 else {
                throw NSError(domain: "Nexus", code: 1, userInfo: [NSLocalizedDescriptionKey: "That doesn’t look like a Nexus Mods API key, or Keychain didn’t save it."])
            }
        }.value
        do {
            nexusAccount = try await request(["nexus-validate"], as: NexusAccount.self)
        } catch {
            _ = try? await request(["nexus-forget"], as: NexusAccount.self)
            nexusAccount = NexusAccount(configured: false)
            throw error
        }
    }

    func forgetNexusKey() async {
        if let account = try? await request(["nexus-forget"], as: NexusAccount.self) { nexusAccount = account }
    }
}

struct DungeonsModsPage: View {
    @EnvironmentObject private var model: LauncherModel
    let game: LauncherGame
    // Initial values also allow deterministic native previews (tests/dungeons_mods_probe.swift).
    @State var installedTab = false
    @State var selected: DungeonsModProject? = nil
    @State var selectedMod: InstalledDungeonsMod? = nil
    @State private var query = ""
    @State private var sort = "popular"
    @State private var page = 0
    @State private var retry = 0
    @State private var result: DungeonsModSearch?
    @State private var loading = true
    @State private var message: String?
    @State private var catalogHasNext = false
    private let sorts = [("popular", "Popular"), ("updated", "Recently updated"), ("downloads", "Most downloaded"), ("newest", "Newest")]
    private var sortName: String { sorts.first { $0.0 == sort }?.1 ?? "Popular" }
    private var searchKey: String { "\(game.rawValue)|\(query)|\(sort)|\(page)|\(retry)|\(installedTab)" }
    private var installed: [InstalledDungeonsMod] {
        (model.dungeonsMods[game.rawValue] ?? []).filter { query.isEmpty || $0.name.localizedCaseInsensitiveContains(query) }
    }
    private var gameFolder: [InstalledDungeonsMod] {
        (model.dungeonsGameFolderMods[game.rawValue] ?? []).filter { query.isEmpty || $0.name.localizedCaseInsensitiveContains(query) }
    }

    var body: some View {
        ZStack {
            library.opacity(selected == nil && selectedMod == nil ? 1 : 0)
                .allowsHitTesting(selected == nil && selectedMod == nil)
                .accessibilityHidden(selected != nil || selectedMod != nil)
            if let selected {
                DungeonsModDetailPage(game: game, project: selected, back: { self.selected = nil },
                                      showProject: { self.selected = $0 })
                    .id(selected.id).launcherTransition().zIndex(2)
            }
            if let selectedMod {
                InstalledDungeonsModPage(game: game, mod: selectedMod, back: { self.selectedMod = nil }, showProject: { project in
                    self.selectedMod = nil; selected = project
                }).id(selectedMod.id).launcherTransition().zIndex(1)
            }
        }
        .launcherAnimation(value: selected?.id)
        .launcherAnimation(value: selectedMod?.id)
        .task(id: searchKey) {
            guard !installedTab else { return }
            loading = true; message = nil; result = nil
            do {
                try await Task.sleep(for: .milliseconds(350))
                let response = try await model.searchDungeonsMods(game, query: query, sort: sort, page: page)
                try Task.checkCancellation()
                result = response; catalogHasNext = response.hasNext(page: page); loading = false
            } catch {
                guard !Task.isCancelled else { return }
                message = error.localizedDescription; loading = false
            }
        }
        .task(id: game) {
            await model.refreshDungeonsMods(game)
            if game == .dungeons2 { await model.refreshNexusAccount() }
        }
        // an install, import or removal finished
        .onChange(of: model.busy) { if !model.busy { Task { await model.refreshDungeonsMods(game) } } }
        .onChange(of: query) { page = 0 }
        .onChange(of: sort) { page = 0 }
    }

    private var library: some View {
        LauncherPageShell(title: "Mods", subtitle: game.accessibilityName + " · loaded when you play from Blockintosh",
                          artwork: game.keyArt, scrollResetID: "\(query)|\(sort)|\(page)|\(installedTab)") {
            Button { model.importDungeonsMods(game) } label: { Label("IMPORT FILE", systemImage: "square.and.arrow.down") }
                .buttonStyle(MintButtonStyle()).disabled(!model.canOperate)
                .help("Add a .pak, or a .zip, .7z or .rar with one, that you downloaded yourself")
        } content: {
            VStack(alignment: .leading, spacing: 24) {
                HStack(spacing: 8) {
                    ModTab(title: "Discover", selected: !installedTab) { installedTab = false }
                    ModTab(title: "Installed", selected: installedTab) { installedTab = true }
                    Spacer()
                    Text("POWERED BY " + game.modProvider).font(.system(size: 8, weight: .heavy)).tracking(1.1).foregroundStyle(LauncherTheme.muted)
                }
                DashboardFrame {
                    VStack(alignment: .leading, spacing: 18) {
                        HStack(spacing: 14) {
                            HStack(spacing: 10) {
                                Image(systemName: "magnifyingglass").foregroundStyle(LauncherTheme.muted)
                                TextField(installedTab ? "Search installed mods" : "Find mods for " + game.accessibilityName, text: $query)
                                    .textFieldStyle(.plain).font(.system(size: 12)).accessibilityLabel("Search mods")
                                if !query.isEmpty {
                                    Button { query = "" } label: { Image(systemName: "xmark.circle.fill") }
                                        .buttonStyle(.plain).accessibilityLabel("Clear search")
                                }
                            }.padding(13).background(LauncherTheme.surface, in: RoundedRectangle(cornerRadius: LauncherLook.radius(13, 4)))
                            if !installedTab {
                                LauncherMenu(title: "", value: sortName, compact: true) {
                                    ForEach(sorts, id: \.0) { value, title in
                                        LauncherMenuOption(title, selected: sort == value) { sort = value }
                                    }
                                }.frame(width: 160).accessibilityLabel("Sort mods")
                            }
                        }
                        ZStack(alignment: .topLeading) {
                            if installedTab { installedLibrary.launcherTransition() } else { discover.launcherTransition() }
                        }.launcherAnimation(value: installedTab)
                    }.padding(8)
                }
                if game == .dungeons2 { NexusAccountPanel() }
                LauncherNote(game == .dungeons2
                    ? "Most Dungeons II mods need Blueprint Loader; a mod’s page lists what it needs. Mods load the next time you play from Blockintosh, and your game folder isn’t changed."
                    : "Mods load the next time you play from Blockintosh, from its own library. Your game folder isn’t changed, and mods you put in its ~mods folder keep loading too.")
            }
        }
    }

    private var discover: some View {
        VStack(alignment: .leading, spacing: 18) {
            HStack {
                Text(query.isEmpty ? sortName.uppercased() : "SEARCH RESULTS").font(.system(size: 10, weight: .heavy)).tracking(1.2)
                Spacer()
                if let result { Text("\(result.total.formatted()) mods").font(.system(size: 10)).foregroundStyle(LauncherTheme.muted) }
            }
            ZStack(alignment: .topLeading) {
                if loading {
                    ModLoading(label: "Finding " + game.accessibilityName + " mods…").launcherTransition()
                } else if let message {
                    ModError(message: message) { retry += 1 }.launcherTransition()
                } else if let result {
                    VStack(alignment: .leading, spacing: 12) {
                        if result.results.isEmpty {
                            LauncherEmpty(title: "Nothing here yet", message: "Try another search.", symbol: "magnifyingglass")
                        }
                        LazyVGrid(columns: [GridItem(.adaptive(minimum: 218), spacing: 12)], spacing: 12) {
                            ForEach(result.results) { project in
                                DungeonsModCard(game: game, project: project,
                                                installed: (model.dungeonsMods[game.rawValue] ?? []).contains { $0.project == project.id }) {
                                    selected = project
                                }
                            }
                        }
                    }.launcherTransition()
                }
            }
            .frame(maxWidth: .infinity, alignment: .leading)
            .launcherAnimation(value: loading)
            .launcherAnimation(value: message)
            if page > 0 || catalogHasNext {
                ModPaging(page: page, hasNext: catalogHasNext && message == nil, loading: loading,
                          previous: { loading = true; page = max(0, page - 1) }, next: { loading = true; page += 1 })
            }
        }
    }

    private var installedLibrary: some View {
        VStack(alignment: .leading, spacing: 12) {
            if installed.isEmpty && gameFolder.isEmpty {
                LauncherEmpty(title: query.isEmpty ? "No mods yet" : "No matching mods",
                              message: query.isEmpty ? "Explore Discover, or import a .pak or an archive with one." : "Try a different name.",
                              symbol: "shippingbox")
                if query.isEmpty {
                    Button("EXPLORE MODS") { installedTab = false }.buttonStyle(MintButtonStyle()).frame(maxWidth: .infinity)
                }
            }
            if !installed.isEmpty {
                sectionTitle("IN BLOCKINTOSH’S LIBRARY", count: installed.count)
                ForEach(installed) { mod in row(mod) }
            }
            if !gameFolder.isEmpty {
                sectionTitle("IN YOUR GAME FOLDER", count: gameFolder.count).padding(.top, installed.isEmpty ? 0 : 12)
                LauncherNote("These are in the game’s own ~mods folder. They load when you play from Blockintosh too; Blockintosh doesn’t change that folder, so manage them in Finder.")
                ForEach(gameFolder) { mod in row(mod) }
            }
        }
    }

    private func sectionTitle(_ title: String, count: Int) -> some View {
        HStack {
            Text(title).font(.system(size: 10, weight: .heavy)).tracking(1.2)
            Spacer()
            Text(count == 1 ? "1 mod" : "\(count) mods").font(.system(size: 10)).foregroundStyle(LauncherTheme.muted)
        }
    }

    private func row(_ mod: InstalledDungeonsMod) -> some View {
        HStack(spacing: 12) {
            Button { selectedMod = mod } label: {
                HStack(spacing: 14) {
                    ModThumbnail(url: mod.thumbnailUrl, hosts: modImageHosts(game)).frame(width: 56, height: 56)
                        .clipShape(RoundedRectangle(cornerRadius: LauncherLook.radius(12, 4)))
                    VStack(alignment: .leading, spacing: 6) {
                        Text(mod.name).font(.system(size: 14, weight: .bold)).lineLimit(1)
                        Text(mod.sourceLabel + (mod.version.map { " · " + $0 } ?? "") + " · " +
                             ByteCountFormatter.string(fromByteCount: Int64(mod.size), countStyle: .file))
                            .font(.system(size: 10)).foregroundStyle(LauncherTheme.muted).lineLimit(1)
                    }
                    Spacer()
                    Text(mod.problem != nil ? "NEEDS UPDATE" : mod.inGameFolder ? "GAME FOLDER" : mod.complete == false ? "FILES MISSING" : "INSTALLED")
                        .font(.system(size: 8, weight: .heavy)).tracking(0.8)
                        .foregroundStyle(mod.complete == false || mod.problem != nil ? LauncherTheme.sand : LauncherTheme.mint)
                }.padding(.vertical, 14).padding(.leading, 14).contentShape(Rectangle())
            }.buttonStyle(.plain).accessibilityLabel("View \(mod.name), from \(mod.sourceLabel)")
            Button { model.reveal(mod.path) } label: { Image(systemName: "folder") }
                .buttonStyle(LauncherIconButtonStyle())
                .accessibilityLabel("Open \(mod.name) folder in Finder")
                .help(mod.inGameFolder ? "Open this mod’s folder in your game folder" : "Open this mod’s folder in Blockintosh’s library")
                .padding(.trailing, 14)
        }.background(LauncherTheme.surface, in: RoundedRectangle(cornerRadius: LauncherLook.radius(17, 4)))
    }
}

private struct DungeonsModCard: View {
    let game: LauncherGame
    let project: DungeonsModProject
    let installed: Bool
    let action: () -> Void
    @State private var hovered = false
    var body: some View {
        Button(action: action) {
            VStack(alignment: .leading, spacing: 0) {
                ZStack(alignment: .bottomLeading) {
                    ModThumbnail(url: project.thumbnailUrl, hosts: modImageHosts(game)).frame(height: 130).clipped()
                    LinearGradient(colors: [.clear, .black.opacity(0.6)], startPoint: .top, endPoint: .bottom)
                    if installed {
                        Text("INSTALLED").foregroundStyle(.white).font(.system(size: 8, weight: .heavy)).padding(7)
                            .background(.black.opacity(0.8), in: RoundedRectangle(cornerRadius: LauncherLook.radius(LauncherLook.capsule, 3))).padding(10)
                    }
                }.frame(height: 130)
                VStack(alignment: .leading, spacing: 8) {
                    Text(project.name).font(.system(size: 14, weight: .bold)).lineLimit(2).frame(height: 36, alignment: .topLeading)
                    Text("by " + project.author).font(.system(size: 10, weight: .medium)).foregroundStyle(LauncherTheme.mint).lineLimit(1)
                    Text(project.summary).font(.system(size: 10)).foregroundStyle(LauncherTheme.muted).lineLimit(2).frame(height: 28, alignment: .topLeading)
                    HStack {
                        if let downloads = project.downloads {
                            Label(downloads.formatted(.number.notation(.compactName)), systemImage: "arrow.down").font(.system(size: 9)).foregroundStyle(LauncherTheme.muted)
                        }
                        Spacer()
                        Text("EXPLORE").font(.system(size: 8, weight: .heavy)).tracking(0.8)
                        Image(systemName: "arrow.right").font(.system(size: 10, weight: .semibold))
                    }.foregroundStyle(LauncherTheme.mint).padding(.top, 6)
                }.padding(15).frame(maxWidth: .infinity, alignment: .leading)
            }.background(LauncherTheme.surface).clipShape(RoundedRectangle(cornerRadius: LauncherLook.radius(18, 4)))
                .overlay(RoundedRectangle(cornerRadius: LauncherLook.radius(18, 4)).strokeBorder(LauncherTheme.mint.opacity(hovered ? 0.45 : 0.06)))
                .contentShape(RoundedRectangle(cornerRadius: LauncherLook.radius(18, 4)))
        }.buttonStyle(.plain).onHover { hovered = $0 }
            .accessibilityLabel("Explore \(project.name) by \(project.author)")
    }
}

private struct DungeonsModDetailPage: View {
    @EnvironmentObject private var model: LauncherModel
    let game: LauncherGame
    let project: DungeonsModProject
    let back: () -> Void
    let showProject: (DungeonsModProject) -> Void
    @State private var detail: DungeonsModDetail?
    @State private var files: DungeonsModFiles?
    @State private var tab = "overview"
    @State private var detailError: String?
    @State private var filesError: String?
    @State private var detailLoading = true
    @State private var filesLoading = true
    @State private var detailRetry = 0
    @State private var filesRetry = 0
    @State private var filePage = 0
    @State private var screenshotIndex = 0
    @State private var installingFile: Int?
    /// The installed mod the UNINSTALL button asked about, until the confirmation is answered
    @State private var uninstalling: InstalledDungeonsMod?
    private var installedMods: [InstalledDungeonsMod] { (model.dungeonsMods[game.rawValue] ?? []).filter { $0.project == project.id } }
    private var website: URL? { dungeonsModWebsite(detail?.websiteUrl ?? files?.websiteUrl) }
    private var running: Bool { model.dungeonsGameRunning[game.rawValue] == true }

    var body: some View {
        LauncherPageShell(title: detail?.name ?? project.name, subtitle: "by " + (detail?.authors.joined(separator: ", ") ?? project.author),
                          titleLines: 2, scrollResetID: "\(filePage)|\(tab)") {
            Button(action: back) { Label("ALL MODS", systemImage: "arrow.left") }.keyboardShortcut(.escape, modifiers: [])
        } content: {
            VStack(alignment: .leading, spacing: 24) {
                hero
                HStack(spacing: 8) {
                    ModTab(title: "Overview", selected: tab == "overview") { tab = "overview" }
                    ModTab(title: "Files", selected: tab == "files") { tab = "files" }
                    Spacer()
                    if let website {
                        Link(destination: website) { Label(game == .dungeons2 ? "Nexus Mods" : "CurseForge", systemImage: "arrow.up.right") }
                            .font(.system(size: 10, weight: .semibold)).foregroundStyle(LauncherTheme.muted)
                    }
                }
                LauncherColumns {
                    ZStack(alignment: .topLeading) {
                        if tab == "overview" { overview.launcherTransition() } else { fileLibrary.launcherTransition() }
                    }.launcherAnimation(value: tab)
                } aside: {
                    VStack(spacing: 20) {
                        LauncherPanel(title: "YOUR GAME") {
                            Text(game.accessibilityName).font(.system(size: 17, weight: .semibold))
                            if let install = model.dungeonsInstalls[game.rawValue], install.usable {
                                LauncherNote(install.path)
                            } else {
                                LauncherNote("Locate the game on its Play tab to play with mods. You can install them first.")
                            }
                            if !installedMods.isEmpty { LauncherDetail(title: "In your library", value: installedMods.count == 1 ? "1 file" : "\(installedMods.count) files") }
                            if running { LauncherNote("Close the game before installing or removing mods.") }
                            if model.busy {
                                HStack(spacing: 10) { ProgressView().controlSize(.small); Text(model.status).font(.system(size: 10)).foregroundStyle(LauncherTheme.mint) }
                            }
                            if let installingFile, !model.busy, installedMods.contains(where: { $0.file == installingFile }) {
                                Label("Added to your library", systemImage: "checkmark.circle.fill").font(.system(size: 11, weight: .semibold)).foregroundStyle(LauncherTheme.mint)
                            }
                        }
                        if let detail, !detail.requirements.isEmpty {
                            LauncherPanel(title: "NEEDS") {
                                ForEach(detail.requirements) { requirement in
                                    if let required = requirement.project {
                                        let have = (model.dungeonsMods[game.rawValue] ?? []).contains { $0.project == required }
                                        LauncherAction(title: requirement.name + (have ? " · installed" : ""), symbol: have ? "checkmark.circle" : "puzzlepiece") {
                                            showProject(DungeonsModProject(id: required, name: requirement.name, summary: "", author: "Nexus Mods creator"))
                                        }
                                    } else {
                                        LauncherNote(requirement.name + (requirement.notes.isEmpty ? "" : ": " + requirement.notes))
                                    }
                                }
                            }
                        }
                        if let detail {
                            LauncherPanel(title: "PROJECT DETAILS") {
                                LauncherDetail(title: "Downloads", value: detail.downloadCount.formatted())
                                if let endorsements = detail.endorsements { LauncherDetail(title: "Endorsements", value: endorsements.formatted()) }
                                if let version = detail.version, !version.isEmpty { LauncherDetail(title: "Version", value: version) }
                                if let date = modDate(detail.dateModified) { LauncherDetail(title: "Updated", value: date) }
                                if !detail.categories.isEmpty { LauncherDetail(title: "Categories", value: detail.categories.joined(separator: ", ")) }
                                LauncherDetail(title: "Creator", value: detail.authors.joined(separator: ", "))
                            }
                        }
                    }
                }
            }
        }
        .task(id: detailRetry) {
            detailLoading = true; detailError = nil
            do {
                let response = try await model.dungeonsModDetail(game, project: project.id)
                try Task.checkCancellation()
                detail = response; detailLoading = false
            } catch {
                guard !Task.isCancelled else { return }
                detailError = error.localizedDescription; detailLoading = false
            }
        }
        .task(id: "\(filePage):\(filesRetry)") {
            filesLoading = true; filesError = nil; files = nil
            do {
                let response = try await model.dungeonsModFiles(game, project: project.id, page: filePage)
                try Task.checkCancellation()
                files = response; filesLoading = false
            } catch {
                guard !Task.isCancelled else { return }
                filesError = error.localizedDescription; filesLoading = false
            }
        }
        .onChange(of: model.nexusAccount) { filesRetry += 1 }
        .onExitCommand(perform: back)
        .confirmationDialog("Uninstall \(uninstalling?.name ?? "this mod")?",
                            isPresented: Binding(get: { uninstalling != nil }, set: { if !$0 { uninstalling = nil } }),
                            titleVisibility: .visible, presenting: uninstalling) { mod in
            Button("Uninstall mod", role: .destructive) { model.removeDungeonsMod(game, mod) }
            Button("Cancel", role: .cancel) {}
        } message: { _ in
            Text("It stops loading in \(game.accessibilityName). Its files are kept in Blockintosh’s removed-mods folder for recovery; your game folder isn’t touched.")
        }
    }

    private var hero: some View {
        ZStack(alignment: .leading) {
            GeometryReader { geometry in
                ModThumbnail(url: detail?.screenshots.first?.url ?? detail?.logoUrl ?? project.thumbnailUrl, placeholder: false, hosts: modImageHosts(game))
                    .frame(width: geometry.size.width, height: geometry.size.height).clipped()
            }.allowsHitTesting(false)
            LinearGradient(colors: [LauncherTheme.canvas.opacity(0.95), LauncherTheme.canvas.opacity(0.75), LauncherTheme.canvas.opacity(0.12)],
                           startPoint: .leading, endPoint: .trailing).allowsHitTesting(false)
            HStack(alignment: .top, spacing: 20) {
                ModThumbnail(url: detail?.logoUrl ?? project.thumbnailUrl, fit: true, hosts: modImageHosts(game))
                    .frame(width: 88, height: 88).clipShape(RoundedRectangle(cornerRadius: LauncherLook.radius(18, 4)))
                VStack(alignment: .leading, spacing: 14) {
                    Text("FOR " + game.accessibilityName.uppercased()).font(.system(size: 8, weight: .heavy)).tracking(1.7).foregroundStyle(LauncherTheme.mint)
                    Text(detail?.summary ?? project.summary).font(.system(size: 13, weight: .medium)).lineSpacing(3).lineLimit(4).frame(maxWidth: 490, alignment: .leading)
                    Button { tab = "files" } label: { Label("BROWSE FILES", systemImage: "arrow.down.circle") }.buttonStyle(MintButtonStyle())
                }
                Spacer(minLength: 0)
            }.padding(26)
        }.frame(height: 208).clipShape(RoundedRectangle(cornerRadius: LauncherLook.radius(20, 4)))
            .padding(8).background(LauncherTheme.frame, in: RoundedRectangle(cornerRadius: LauncherLook.radius(28, 4)))
            .overlay(RoundedRectangle(cornerRadius: LauncherLook.radius(28, 4)).strokeBorder(LauncherTheme.border))
    }

    private var overview: some View {
        VStack(alignment: .leading, spacing: 24) {
            if let detail, !detail.screenshots.isEmpty {
                DashboardSection(title: "IN THE GAME") {
                    DashboardFrame {
                        VStack(spacing: 12) {
                            ModThumbnail(url: detail.screenshots[min(screenshotIndex, detail.screenshots.count - 1)].url, fit: true, hosts: modImageHosts(game))
                                .id(screenshotIndex).frame(height: 245).clipShape(RoundedRectangle(cornerRadius: LauncherLook.radius(16, 4)))
                                .accessibilityLabel("Project screenshot \(screenshotIndex + 1) of \(detail.screenshots.count)")
                            if detail.screenshots.count > 1 {
                                HStack {
                                    Button { screenshotIndex = max(0, screenshotIndex - 1) } label: { Image(systemName: "chevron.left") }
                                        .disabled(screenshotIndex == 0).accessibilityLabel("Previous screenshot")
                                    Spacer()
                                    Text("\(screenshotIndex + 1) / \(detail.screenshots.count)").font(.system(size: 10)).foregroundStyle(LauncherTheme.muted)
                                    Spacer()
                                    Button { screenshotIndex = min(detail.screenshots.count - 1, screenshotIndex + 1) } label: { Image(systemName: "chevron.right") }
                                        .disabled(screenshotIndex == detail.screenshots.count - 1).accessibilityLabel("Next screenshot")
                                }
                            }
                        }
                    }
                }
            }
            LauncherPanel(title: "ABOUT THIS MOD") {
                if detailLoading { ModLoading(label: "Loading mod details…") }
                if let detailError { ModError(message: detailError) { detailRetry += 1 } }
                if let detail {
                    if let error = detail.descriptionError {
                        LauncherNote(error)
                        Button("RETRY DESCRIPTION") { detailRetry += 1 }
                    }
                    Text(modDescription(detail.description.isEmpty ? project.summary : detail.description))
                        .font(.system(size: 12)).lineSpacing(6).textSelection(.enabled).fixedSize(horizontal: false, vertical: true)
                } else if !detailLoading {
                    Text(project.summary).font(.system(size: 12)).lineSpacing(5).textSelection(.enabled)
                }
            }
        }
    }

    private var fileLibrary: some View {
        LauncherPanel(title: "AVAILABLE FILES") {
            LauncherNote(game == .dungeons2
                ? "Main files are the mod itself; optional files add to it. Check the description for what to install."
                : "Version labels are supplied by the creator; check the description for setup instructions.")
            ZStack(alignment: .topLeading) {
                if filesLoading {
                    ModLoading(label: "Loading available files…").launcherTransition()
                } else if let filesError {
                    ModError(message: filesError) { filesRetry += 1 }.launcherTransition()
                } else if let files {
                    VStack(alignment: .leading, spacing: 16) {
                        downloadNote(files)
                        if files.files.isEmpty {
                            LauncherEmpty(title: "No files available", message: "Check the mod’s page for release information.", symbol: "shippingbox")
                        }
                        ForEach(files.files) { file in fileRow(file, files: files) }
                    }.launcherTransition()
                }
            }
            .frame(maxWidth: .infinity, alignment: .leading)
            .launcherAnimation(value: filesLoading)
            .launcherAnimation(value: filesError)
            if filePage > 0 || files?.hasNext == true {
                ModPaging(page: filePage, hasNext: files?.hasNext == true && filesError == nil, loading: filesLoading,
                          previous: { filesLoading = true; filePage = max(0, filePage - 1) }, next: { filesLoading = true; filePage += 1 })
            }
        }
    }

    @ViewBuilder private func downloadNote(_ files: DungeonsModFiles) -> some View {
        if game == .dungeons2 {
            if files.account?.configured != true {
                LauncherNote("Add your Nexus Mods API key on the Mods tab to install files. Nexus Mods needs it for every download.")
            } else if files.download == "website" {
                LauncherNote("Without Nexus Mods Premium, downloads start on the website: Mod Manager Download opens the file’s page, and its Mod Manager Download button sends the file back to Blockintosh.")
            }
        } else if !files.distributionAllowed {
            LauncherNote("This creator requires downloads through CurseForge. Download there, then use Import File on the Mods tab.")
        }
    }

    private func fileRow(_ file: DungeonsModFile, files: DungeonsModFiles) -> some View {
        let installedMod = installedMods.first { $0.file == file.id }
        let installed = installedMod != nil
        let fileWebsite = dungeonsModWebsite(file.websiteUrl)
        let keyMissing = game == .dungeons2 && files.account?.configured != true
        return VStack(alignment: .leading, spacing: 10) {
            HStack {
                Text(file.label.uppercased()).font(.system(size: 8, weight: .heavy)).tracking(1)
                    .foregroundStyle(["Beta", "Alpha", "Old version"].contains(file.label) ? LauncherTheme.sand : LauncherTheme.mint)
                Spacer()
                if let date = modDate(file.date) { Text(date).font(.system(size: 9)).foregroundStyle(LauncherTheme.muted) }
            }
            Text(file.name + (file.version.map { " " + $0 } ?? "")).font(.system(size: 13, weight: .bold)).textSelection(.enabled)
                .fixedSize(horizontal: false, vertical: true)
            Text(file.format + (file.size.map { " · " + ByteCountFormatter.string(fromByteCount: Int64($0), countStyle: .file) } ?? ""))
                .font(.system(size: 10)).foregroundStyle(LauncherTheme.muted)
            if !file.description.isEmpty {
                Text(file.description).font(.system(size: 10)).foregroundStyle(LauncherTheme.muted).lineLimit(4).fixedSize(horizontal: false, vertical: true)
            }
            HStack {
                if installed { Label("Installed", systemImage: "checkmark.circle.fill").font(.system(size: 10, weight: .semibold)).foregroundStyle(LauncherTheme.mint) }
                else if let note = file.note { Text(note).font(.system(size: 10)).foregroundStyle(LauncherTheme.muted) }
                Spacer()
                if let installedMod {
                    if installedMod.inGameFolder {
                        // Blockintosh doesn't change the game folder: such a mod is removed there, in Finder
                        Text("IN GAME FOLDER").font(.system(size: 10, weight: .bold)).foregroundStyle(LauncherTheme.muted)
                    } else {
                        Button("UNINSTALL") { uninstalling = installedMod }
                            .buttonStyle(MintButtonStyle(stop: true)).disabled(!model.canOperate || running)
                            .help(running ? "Close the game to uninstall mods." : "Uninstall this mod. It asks first.")
                            .accessibilityLabel("Uninstall \(installedMod.name) from \(game.accessibilityName)")
                    }
                } else if files.download == "website", let fileWebsite {
                    if game == .dungeons2 {
                        Button("MOD MANAGER DOWNLOAD") { NSWorkspace.shared.open(fileWebsite) }
                            .buttonStyle(MintButtonStyle()).disabled(!file.installable || keyMissing || !model.canOperate || running)
                            .help("Opens this file on Nexus Mods. Its Mod Manager Download button sends it to Blockintosh.")
                    } else {
                        Link("DOWNLOAD ↗", destination: fileWebsite).font(.system(size: 10, weight: .bold)).foregroundStyle(LauncherTheme.mint)
                    }
                } else {
                    Button(installingFile == file.id && model.busy ? "INSTALLING…" : "INSTALL") {
                        installingFile = file.id
                        model.installDungeonsMod(game, project: project.id, file: file.id, page: filePage)
                    }.buttonStyle(MintButtonStyle()).disabled(!file.installable || keyMissing || !model.canOperate || running)
                        .accessibilityLabel("Install \(file.name) for \(game.accessibilityName)")
                }
            }
        }.padding(16).frame(maxWidth: .infinity, alignment: .leading)
            .background(LauncherTheme.frame.opacity(0.4), in: RoundedRectangle(cornerRadius: LauncherLook.radius(15, 4)))
    }
}

private struct InstalledDungeonsModPage: View {
    @EnvironmentObject private var model: LauncherModel
    let game: LauncherGame
    let mod: InstalledDungeonsMod
    let back: () -> Void
    let showProject: (DungeonsModProject) -> Void
    @State private var confirmingRemoval = false
    private var running: Bool { model.dungeonsGameRunning[game.rawValue] == true }

    var body: some View {
        LauncherPageShell(title: mod.name, subtitle: mod.sourceLabel + " · " + game.accessibilityName, titleLines: 2) {
            Button(action: back) { Label("INSTALLED MODS", systemImage: "arrow.left") }.keyboardShortcut(.escape, modifiers: [])
        } content: {
            LauncherColumns {
                LauncherPanel(title: "ABOUT THIS MOD") {
                    ModThumbnail(url: mod.thumbnailUrl, fit: true, hosts: modImageHosts(game)).frame(width: 110, height: 110)
                        .clipShape(RoundedRectangle(cornerRadius: LauncherLook.radius(20, 4)))
                    LauncherNote(mod.inGameFolder
                        ? "This mod is in your game folder’s own ~mods. It loads when you play from Blockintosh too. Blockintosh doesn’t change your game folder, so add, update or remove it there in Finder."
                        : "Blockintosh loads this mod from its own library each time you play: it’s linked into the game’s ~mods folder in the launch folder, and your game folder isn’t changed.")
                    if mod.complete == false {
                        LauncherNote("Some of this mod’s files are missing from its folder. Remove it and install it again.")
                    }
                    if let problem = mod.problem {
                        LauncherNote(problem)
                    }
                    LauncherDetails(title: "Files") {
                        ForEach(mod.files, id: \.self) { name in LauncherNote("~mods/" + name).textSelection(.enabled) }
                    }
                    if let project = mod.project, mod.provider == "nexus" || mod.provider == "curseforge" {
                        Button(mod.provider == "nexus" ? "VIEW ON NEXUS MODS" : "VIEW CURSEFORGE PROJECT") {
                            showProject(DungeonsModProject(id: project, name: mod.name, summary: "", author: mod.author ?? "", thumbnailUrl: mod.thumbnailUrl))
                        }.buttonStyle(MintButtonStyle())
                    }
                }
            } aside: {
                LauncherPanel(title: "IN YOUR LIBRARY") {
                    if let version = mod.version, !version.isEmpty { LauncherDetail(title: "Version", value: version) }
                    LauncherDetail(title: "Source", value: mod.sourceLabel)
                    LauncherDetail(title: "Size", value: ByteCountFormatter.string(fromByteCount: Int64(mod.size), countStyle: .file))
                    if let date = modDate(mod.installedAt) ?? mod.installedAt.flatMap({ String($0.prefix(10)) }) { LauncherDetail(title: "Installed", value: date) }
                    LauncherDivider()
                    LauncherAction(title: "Open mod folder", symbol: "folder") { model.reveal(mod.path) }
                    if !mod.inGameFolder {
                        LauncherAction(title: "Remove mod", symbol: "trash", role: .destructive) { confirmingRemoval = true }
                            .disabled(!model.canOperate || running)
                        if running { LauncherNote("Close the game to remove mods.") }
                    }
                }
            }
        }
        .onExitCommand(perform: back)
        .confirmationDialog("Remove \(mod.name)?", isPresented: $confirmingRemoval, titleVisibility: .visible) {
            Button("Remove mod", role: .destructive) { model.removeDungeonsMod(game, mod) }
            Button("Cancel", role: .cancel) {}
        } message: {
            Text("It stops loading in \(game.accessibilityName). Its files are kept in Blockintosh’s removed-mods folder for recovery; your game folder isn’t touched.")
        }
        .onChange(of: model.dungeonsMods[game.rawValue] ?? []) {
            if !mod.inGameFolder && !(model.dungeonsMods[game.rawValue] ?? []).contains(where: { $0.id == mod.id }) { back() }
        }
    }
}

/// The player's Nexus Mods personal API key, kept in Keychain. Nexus needs it for every download.
private struct NexusAccountPanel: View {
    @EnvironmentObject private var model: LauncherModel
    @State private var key = ""
    @State private var saving = false
    @State private var problem: String?
    private let keyPage = URL(string: "https://www.nexusmods.com/users/myaccount?tab=api")!

    var body: some View {
        LauncherPanel(title: "NEXUS MODS ACCOUNT") {
            if let account = model.nexusAccount, account.configured {
                LauncherDetail(title: "Signed in as", value: account.name ?? "Nexus Mods member")
                LauncherDetail(title: "Downloads", value: account.premium == true ? "In the launcher (Premium)" : "Through the website (Mod Manager Download)")
                Button("REMOVE API KEY") { Task { await model.forgetNexusKey() } }.disabled(saving)
            } else {
                LauncherNote("Paste your personal API key from your Nexus Mods account settings. Blockintosh keeps it in macOS Keychain and uses it only for downloads you start.")
                HStack(spacing: 10) {
                    SecureField("Personal API key", text: $key).textFieldStyle(.roundedBorder).font(.system(size: 12))
                        .accessibilityLabel("Nexus Mods personal API key")
                    Button(saving ? "CHECKING…" : "SAVE") {
                        saving = true; problem = nil
                        let entered = key
                        Task {
                            do { try await model.saveNexusKey(entered); key = "" } catch { problem = error.localizedDescription }
                            saving = false
                        }
                    }.buttonStyle(MintButtonStyle()).disabled(key.trimmingCharacters(in: .whitespaces).count < 16 || saving)
                }
                Link("Get your API key on Nexus Mods ↗", destination: keyPage).font(.system(size: 10))
                if let problem { LauncherNote(problem) }
            }
        }
    }
}
