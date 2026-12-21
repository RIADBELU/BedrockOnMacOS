import AppKit
import SwiftUI

/* The games in the sidebar: Minecraft: Bedrock Edition, and Minecraft Dungeons, Minecraft Dungeons II and Minecraft Legends,
 * which run from the player's own installation once it is located or downloaded (scripts/launcher_dungeons.py). */

enum LauncherGame: String, CaseIterable, Identifiable {
    // the sidebar's order (and the classic look's rail): Java Edition first as in the Minecraft Launcher, the newer
    // Dungeons game above the first
    case java, bedrock, dungeons2, dungeons, legends
    var id: String { rawValue }
    /// The sidebar's two lines, as the Minecraft Launcher names its games.
    var overline: String { self == .bedrock || self == .java ? "MINECRAFT:" : "MINECRAFT" }
    var name: String {
        switch self {
        case .bedrock: "BEDROCK EDITION"
        case .java: "JAVA EDITION"
        case .dungeons: "DUNGEONS"
        case .dungeons2: "DUNGEONS II"
        case .legends: "LEGENDS"
        }
    }
    /// The header's line above the tabs.
    var title: String { self == .bedrock || self == .java ? "MINECRAFT: " + name : "MINECRAFT " + name }
    var accessibilityName: String {
        switch self {
        case .bedrock: "Minecraft: Bedrock Edition"
        case .java: "Minecraft: Java Edition"
        case .dungeons: "Minecraft Dungeons"
        case .dungeons2: "Minecraft Dungeons II"
        case .legends: "Minecraft Legends"
        }
    }
    var icon: LauncherAsset {
        switch self {
        case .bedrock: .bedrockSidebarBlock
        case .java: .minecraftBlock
        case .dungeons: .dungeonsBlock
        case .dungeons2: .dungeons2Block
        case .legends: .legendsBlock
        }
    }
    /// Key art for the Play tab's hero. It carries the game's own logo, so the page shows no wordmark over it.
    var keyArt: LauncherAsset? {
        switch self {
        case .bedrock: nil
        case .java: .javaKeyArt
        case .dungeons: .dungeonsKeyArt
        case .dungeons2: .dungeons2KeyArt
        case .legends: .legendsKeyArt
        }
    }
    /// Bedrock has the launcher's own tabs; Dungeons and Dungeons II show Play, Mods (DungeonsModsPage) and Manage
    /// installation (GameInstallation.swift), Legends Play and Manage installation. Every game ends with its Settings.
    var isPlayable: Bool { self == .bedrock }
    /// Java Edition: Play, Installations, Mods, Resource Packs and Shader Packs (JavaEdition.swift, JavaContentPage.swift).
    var tabs: [LauncherPage] { isPlayable ? LauncherPage.gameTabs : self == .java ? [.play, .builds, .mods, .resourcePacks, .shaders, .gameSettings] : hasMods ? [.play, .mods, .builds, .gameSettings] : [.play, .builds, .gameSettings] }
    var hasMods: Bool { self == .dungeons || self == .dungeons2 }
    /// Dungeons, Dungeons II and Legends: one installation each, managed on its own tab (the Builds page's slot)
    var managesInstallation: Bool { self == .dungeons || self == .dungeons2 || self == .legends }
    /// The header's name for a tab: a Dungeons game's add-ons, and Java Edition's, are its Mods.
    func tabTitle(_ tab: LauncherPage) -> String {
        tab == .mods && (hasMods || self == .java) ? "Mods" : tab == .builds && managesInstallation ? "Manage installation" : tab.tabTitle
    }
    /// Where a Dungeons game's mods come from.
    var modProvider: String { self == .dungeons2 ? "NEXUS MODS" : "CURSEFORGE" }
}

/// The game selected in the sidebar, for pages shared by all games (GameSettingsPage).
private struct LauncherGameKey: EnvironmentKey { static let defaultValue: LauncherGame = .bedrock }
extension EnvironmentValues {
    var launcherGame: LauncherGame {
        get { self[LauncherGameKey.self] }
        set { self[LauncherGameKey.self] = newValue }
    }
}

/// A located Dungeons installation, as scripts/launcher_dungeons.py reports it.
struct DungeonsInstall: Decodable, Equatable {
    let game: String
    let name: String
    let path: String
    var gdk: Bool? = nil
    var steam: Bool? = nil
    var steamClient: String? = nil
    var steamAppId: String? = nil
    /// installed with Blockintosh's own Steam: it runs in that Steam's prefix
    var ownSteam: Bool? = nil
    var missing: Bool? = nil
    var problem: String? = nil
    /// A Microsoft Store download: "gamepass" or "store", as it was installed
    var store: String? = nil
    var usable: Bool { missing != true }
    /// A Steam edition whose Steam client hasn't been found: PLAY asks for the Steam folder first.
    var needsSteam: Bool { steam == true && steamClient == nil }
}

/// What the profile's Microsoft account can install, as scripts/launcher_dungeons_store.py reads it.
struct DungeonsAccess: Decodable {
    let game: String
    let name: String
    let owned: Bool
    let gamePass: Bool
    let passes: [String]
    let size: Int64
    let storeURL: String
    /// where the install folder choice starts: an earlier download's folder, else Blockintosh's own
    let folder: String
    var passName: String { passes.first ?? "Xbox Game Pass" }
    var sizeText: String {
        size > 0 ? ByteCountFormatter.string(fromByteCount: size, countStyle: .file) : "several GB"
    }
}

extension LauncherModel {
    func refreshDungeons() async {
        guard let found = try? await request(["dungeons-status"], as: [String: DungeonsInstall?].self) else { return }
        let installs = found.compactMapValues { $0 }
        // a game Blockintosh's Steam finished installing is taken up by dungeons-status: say so once
        for (game, install) in installs where install.ownSteam == true && dungeonsLoaded && dungeonsInstalls[game]?.path != install.path {
            log += "\nFound " + install.name + " in Blockintosh’s Steam: " + install.path + "\n"
        }
        dungeonsInstalls = installs
        dungeonsLoaded = true
    }

    /// LOCATE: the folder the game is installed in (a Steam or Xbox PC installation, or a copy of one).
    func locateDungeons(_ game: LauncherGame) {
        guard canOperate else { return }
        let panel = NSOpenPanel()
        panel.canChooseDirectories = true
        panel.canChooseFiles = false
        panel.prompt = "Locate"
        panel.message = "Choose the folder " + game.accessibilityName + " is installed in. Blockintosh runs it from there and doesn’t change it."
        if let current = dungeonsInstalls[game.rawValue] { panel.directoryURL = URL(fileURLWithPath: current.path) }
        guard panel.runModal() == .OK, let url = panel.url else { return }
        Task {
            do {
                let found = try await request(["dungeons-locate", "--game", game.rawValue, "--folder", url.path], as: DungeonsInstall.self)
                dungeonsInstalls[game.rawValue] = found
                log += "\nLocated " + found.name + ": " + found.path + "\n"
            } catch {
                self.error = error.localizedDescription
            }
        }
    }

    /// DOWNLOAD: from the Microsoft Store, with a purchase or with Xbox Game Pass. A Game Pass member chooses which.
    func downloadDungeons(_ game: LauncherGame) {
        guard canOperate else { return }
        busy = true; status = "Checking your Microsoft account…"
        Task {
            let access: DungeonsAccess
            do {
                access = try await request(["dungeons-access", "--game", game.rawValue], as: DungeonsAccess.self)
                busy = false
            } catch {
                busy = false; status = "Couldn’t check your Microsoft account"
                self.error = error.localizedDescription
                return
            }
            guard let method = chooseDungeonsMethod(access), let folder = chooseDungeonsFolder(access) else { status = "Ready"; return }
            run(["dungeons-download", "--game", game.rawValue, "--method", method, "--folder", folder.path],
                label: "Downloading " + access.name + (method == "gamepass" ? " with " + access.passName : " from the Microsoft Store"))
        }
    }

    /// The way to install: asks a Game Pass member which one; nil when there is none, or the player cancels.
    private func chooseDungeonsMethod(_ access: DungeonsAccess) -> String? {
        let alert = NSAlert()
        alert.icon = NSApp.applicationIconImage
        if access.gamePass {
            alert.messageText = "How do you want to install " + access.name + "?"
            alert.informativeText = "Your Microsoft account has " + access.passName + ", which includes " + access.name + ". "
                + (access.owned ? "You also bought it in the Microsoft Store. " : "")
                + "Either way, Blockintosh downloads the Xbox PC version (" + access.sizeText + ").\n\n"
                + "Xbox Game Pass: plays while your membership is active.\n"
                + "Microsoft Store: your own copy" + (access.owned ? "." : ". You haven’t bought it yet, so this opens the Microsoft Store.")
            alert.addButton(withTitle: "Xbox Game Pass")
            alert.addButton(withTitle: "Microsoft Store")
            alert.addButton(withTitle: "Cancel")
            switch alert.runModal() {
            case .alertFirstButtonReturn: return "gamepass"
            case .alertSecondButtonReturn:
                if access.owned { return "store" }
                openStorePage(access)
                return nil
            default: return nil
            }
        }
        if access.owned {
            alert.messageText = "Download " + access.name + "?"
            alert.informativeText = "Blockintosh downloads the Xbox PC version you bought in the Microsoft Store (" + access.sizeText + ")."
            alert.addButton(withTitle: "Download")
            alert.addButton(withTitle: "Cancel")
            return alert.runModal() == .alertFirstButtonReturn ? "store" : nil
        }
        alert.messageText = "This Microsoft account doesn’t have " + access.name
        alert.informativeText = "Buy it in the Microsoft Store, or join PC Game Pass, then choose Download again. If you have it on Steam, choose Locate instead."
        alert.addButton(withTitle: "Open Microsoft Store")
        alert.addButton(withTitle: "Cancel")
        if alert.runModal() == .alertFirstButtonReturn { openStorePage(access) }
        return nil
    }

    /// Where to install: the game gets its own folder inside the one chosen. A drive without room is refused here,
    /// before anything downloads; choosing the same place again resumes a stopped download.
    private func chooseDungeonsFolder(_ access: DungeonsAccess) -> URL? {
        let panel = NSOpenPanel()
        panel.canChooseDirectories = true
        panel.canChooseFiles = false
        panel.canCreateDirectories = true
        panel.prompt = "Install Here"
        panel.message = "Choose where to install " + access.name + " (about " + access.sizeText + "). Blockintosh puts it in a “"
            + access.name + "” folder there."
        let start = URL(fileURLWithPath: access.folder)
        try? FileManager.default.createDirectory(at: start, withIntermediateDirectories: true)
        panel.directoryURL = start
        while panel.runModal() == .OK, let url = panel.url {
            let target = url.lastPathComponent == access.name ? url : url.appendingPathComponent(access.name)
            // what is already downloaded there counts toward the size
            let present = (try? FileManager.default.contentsOfDirectory(at: target, includingPropertiesForKeys: nil)).map { _ in
                (FileManager.default.enumerator(at: target, includingPropertiesForKeys: [.totalFileAllocatedSizeKey])?
                    .compactMap { ($0 as? URL).flatMap { try? $0.resourceValues(forKeys: [.totalFileAllocatedSizeKey]).totalFileAllocatedSize } }
                    .reduce(0, +)) ?? 0
            } ?? 0
            let free = (try? url.resourceValues(forKeys: [.volumeAvailableCapacityForImportantUsageKey]))?.volumeAvailableCapacityForImportantUsage ?? 0
            let needed = max(0, access.size - Int64(present))
            if access.size == 0 || free == 0 || free >= needed { return url }
            let alert = NSAlert()
            alert.messageText = "Not enough space there"
            alert.informativeText = access.name + " needs about " + ByteCountFormatter.string(fromByteCount: needed, countStyle: .file)
                + " more, and that drive has " + ByteCountFormatter.string(fromByteCount: free, countStyle: .file) + " free. Choose another place."
            alert.addButton(withTitle: "Choose Another Folder")
            alert.addButton(withTitle: "Cancel")
            guard alert.runModal() == .alertFirstButtonReturn else { return nil }
            panel.directoryURL = url
        }
        return nil
    }

    private func openStorePage(_ access: DungeonsAccess) {
        if let url = URL(string: access.storeURL), url.scheme == "https" { NSWorkspace.shared.open(url) }
    }

    /// UNINSTALL: a download Blockintosh made is deleted; an installation the player located is only forgotten.
    /// Saves and settings stay either way.
    func uninstallDungeons(_ game: LauncherGame) {
        guard canOperate, let install = dungeonsInstalls[game.rawValue] else { return }
        let downloaded = install.store != nil
        let alert = NSAlert()
        alert.icon = NSApp.applicationIconImage
        if downloaded {
            alert.alertStyle = .warning
            alert.messageText = "Uninstall " + game.accessibilityName + "?"
            alert.informativeText = "This deletes the downloaded game from " + install.path
                + ". This can't be undone; you can download it again later. Your saves and settings are kept."
            alert.addButton(withTitle: "Uninstall")
            alert.buttons.first?.hasDestructiveAction = true
        } else {
            alert.messageText = "Remove " + game.accessibilityName + " from Blockintosh?"
            alert.informativeText = "Blockintosh stops using your installation at " + install.path
                + ". Nothing in that folder is deleted, and your saves and settings are kept."
            alert.addButton(withTitle: "Remove")
        }
        alert.addButton(withTitle: "Cancel")
        guard alert.runModal() == .alertFirstButtonReturn else { return }
        busy = true; status = "Uninstalling " + game.accessibilityName + "…"
        Task {
            struct Result: Decodable { let action: String; let installs: [String: DungeonsInstall?] }
            do {
                let result = try await request(["dungeons-uninstall", "--game", game.rawValue], as: Result.self)
                dungeonsInstalls = result.installs.compactMapValues { $0 }
                log += "\n" + game.accessibilityName + (result.action == "deleted" ? " uninstalled; its download was deleted.\n"
                                                                                  : " removed from Blockintosh.\n")
                status = "Ready"
            } catch {
                self.error = error.localizedDescription
                status = "Uninstall failed"
            }
            busy = false
        }
    }

    /// The player's Steam folder, for a Steam edition whose client wasn't found beside it. Returns whether one was set.
    @discardableResult
    func locateSteam(for game: LauncherGame) async -> Bool {
        let panel = NSOpenPanel()
        panel.canChooseDirectories = true
        panel.canChooseFiles = false
        panel.prompt = "Use Steam"
        panel.message = game.accessibilityName + " is the Steam edition, so it needs Steam running. Choose the folder Steam for Windows is installed in (the one with steam.exe)."
        if let current = dungeonsInstalls[game.rawValue]?.steamClient {
            panel.directoryURL = URL(fileURLWithPath: current).deletingLastPathComponent()
        }
        guard panel.runModal() == .OK, let url = panel.url else { return false }
        do {
            let found = try await request(["dungeons-steam", "--folder", url.path], as: [String: DungeonsInstall?].self)
            dungeonsInstalls = found.compactMapValues { $0 }
            return dungeonsInstalls[game.rawValue]?.needsSteam == false
        } catch {
            self.error = error.localizedDescription
            return false
        }
    }

    func playDungeons(_ game: LauncherGame) {
        guard canOperate, let install = dungeonsInstalls[game.rawValue], install.usable else { return }
        if install.needsSteam {
            // no Steam for this Steam edition: its Manage installation tab sets one up or locates one
            error = game.accessibilityName + " is the Steam edition, and Blockintosh hasn’t found Steam for it. Open Manage installation to set up Steam or locate yours."
            return
        }
        var arguments = ["dungeons-play", "--game", game.rawValue, "--engine", engine, "--graphics-backend", graphicsBackend]
        if metalHUD { arguments.append("--metal-hud") }
        run(arguments, label: "Starting " + game.accessibilityName)
    }
}

/// A Dungeons game: its key art, and a Play bar that locates the installation, then plays it.
struct GameSlotPage: View {
    @EnvironmentObject private var model: LauncherModel
    let game: LauncherGame
    let navigate: (LauncherPage) -> Void

    var body: some View {
        VStack(spacing: 0) {
            ZStack(alignment: .bottomLeading) {
                GeometryReader { geometry in
                    if let asset = game.keyArt, let image = LauncherImages.asset(asset) {
                        Image(nsImage: image).resizable().interpolation(.high).scaledToFill()
                            .frame(width: geometry.size.width, height: geometry.size.height).clipped()
                    } else {
                        LauncherTheme.header
                    }
                }
                // scaledToFill art reaches past its clipped frame for clicks, over the header's tabs: it is decorative
                .allowsHitTesting(false)
                LinearGradient(colors: [.clear, .clear, .black.opacity(0.45)], startPoint: .top, endPoint: .bottom)
            }
            .accessibilityElement(children: .ignore)
            .accessibilityLabel(game.accessibilityName + " key art")
            .frame(maxWidth: .infinity, maxHeight: .infinity).clipped()
            playBar
        }
        .task { await model.refreshDungeons() }
        .task(id: game.rawValue) { await model.watchSteamGame(game) }
    }

    private var install: DungeonsInstall? { model.dungeonsInstalls[game.rawValue] }
    @State private var otherWaysOpen = false

    /// Uninstall (a download) or forget (a located folder), beside PLAY as the Editor's pencil is beside Bedrock's;
    /// it asks first. 2 points per pixel keeps the 9×9 trash can sharp.
    private var deleteButton: some View {
        Button { model.uninstallDungeons(game) } label: {
            Group {
                if let trash = LauncherImages.asset(.deleteTrash) {
                    Image(nsImage: trash).renderingMode(.template).interpolation(.none).resizable().frame(width: 18, height: 18)
                } else { Image(systemName: "trash").font(.system(size: 17, weight: .bold)) }
            }.frame(width: 46, height: 52)
        }.buttonStyle(PlayButtonStyle()).disabled(!model.canOperate)
            .accessibilityLabel("Uninstall " + game.accessibilityName)
            .help(install?.store != nil ? "Delete the downloaded " + game.accessibilityName
                                        : "Stop using this installation; its folder isn't changed")
    }

    /// The dropdown beside DOWNLOAD: locate an installation the player already has (Steam, or an Xbox PC copy).
    private var otherWays: some View {
        VStack(alignment: .leading, spacing: 0) {
            Button {
                otherWaysOpen = false
                model.locateDungeons(game)
            } label: {
                HStack(spacing: 10) {
                    Image(systemName: "folder").font(.system(size: 15, weight: .semibold)).foregroundStyle(LauncherTheme.mint)
                        .frame(width: 22)
                    VStack(alignment: .leading, spacing: 2) {
                        Text("Locate installation…").font(.system(size: 12, weight: .semibold))
                        Text("Your Steam or Xbox PC copy").font(.system(size: 10)).foregroundStyle(LauncherTheme.muted)
                    }
                    Spacer(minLength: 0)
                }.padding(10).frame(width: 250, alignment: .leading).contentShape(Rectangle())
            }.buttonStyle(SidebarItemStyle())
        }
        .padding(4).background(LauncherTheme.header)
    }

    private var playBar: some View {
        HStack(spacing: 16) {
            VStack(alignment: .leading, spacing: 3) {
                Text(game.accessibilityName).font(.system(size: 13, weight: .semibold))
                Group {
                    if let install, install.usable, let store = install.store {
                        Text(store == "gamepass" ? "Installed with Xbox Game Pass" : "Installed from the Microsoft Store")
                            .help(install.path)
                    } else if let install, install.usable {
                        Text(install.path).truncationMode(.middle).help(install.path)
                    } else if let install {
                        Text(install.problem ?? "The located folder is gone.")
                    } else {
                        Text("Download it from the Microsoft Store or with Xbox Game Pass, or locate your Steam or Xbox PC installation.")
                    }
                }.font(.system(size: 10)).foregroundStyle(LauncherTheme.muted).lineLimit(1)
                // its folder, Steam and uninstalling are on the Manage installation tab
                Button(install?.needsSteam == true ? "Set up Steam" : "Manage installation") { navigate(.builds) }
                    .buttonStyle(.plain).font(.system(size: 10, weight: .semibold)).foregroundStyle(LauncherTheme.mint)
            }.frame(maxWidth: .infinity, alignment: .leading)
            if !model.dungeonsLoaded {
                ProgressView().controlSize(.small).frame(width: 236, height: 52)
            } else if model.dungeonsDownloadGame == game.rawValue, let progress = model.dungeonsDownload {
                BuildDownloadIndicator(progress: progress)
                    .frame(width: 236, height: 52).background(LauncherTheme.header, in: RoundedRectangle(cornerRadius: 3))
            } else if let install, install.usable {
                HStack(spacing: 10) {
                    if model.dungeonsRunning.contains(game.rawValue) {
                        // The game is open: Play becomes Stop (its Cmd+Opt+Q), red whatever the theme
                        Button { model.stopDungeons(game) } label: {
                            Text("STOP").frame(width: 236, height: 52)
                        }.buttonStyle(PlayButtonStyle(stop: true))
                            .help("Stop " + game.accessibilityName + " now (Cmd+Opt+Q)")
                    } else if model.canCancelLaunch(game.rawValue) || model.cancellingLaunch(game.rawValue) {
                        LaunchCancelButton(cancelling: model.cancellingLaunch(game.rawValue), status: model.status, large: true,
                                           action: model.cancelLaunch)
                    } else {
                        Button { model.playDungeons(game) } label: {
                            HStack(spacing: 10) {
                                if model.busy { LauncherProgressRing(symbol: "play.fill", tint: .white, size: 20) }
                                Text(model.closingGame(game.rawValue) ? "CLOSING…" : model.busy ? "WORKING" : "PLAY")
                            }.frame(width: 236, height: 52)
                        }.buttonStyle(PlayButtonStyle()).disabled(!model.canOperate)
                            .help("Launch " + game.accessibilityName + " from your installation")
                    }
                    deleteButton
                }
            } else {
                // DOWNLOAD, with the other way in (locating an installation) behind its dropdown arrow
                HStack(spacing: 2) {
                    Button { model.downloadDungeons(game) } label: {
                        HStack(spacing: 10) {
                            if model.busy { LauncherProgressRing(symbol: "arrow.down", tint: .white, size: 20) }
                            Text("DOWNLOAD")
                        }.frame(width: 188, height: 52)
                    }.buttonStyle(PlayButtonStyle()).disabled(!model.canOperate)
                        .help("Download " + game.accessibilityName + " from the Microsoft Store or with Xbox Game Pass")
                    Button { otherWaysOpen.toggle() } label: {
                        Image(systemName: otherWaysOpen ? "chevron.up" : "chevron.down").font(.system(size: 15, weight: .heavy))
                            .frame(width: 46, height: 52)
                    }.buttonStyle(PlayButtonStyle()).disabled(!model.canOperate)
                        .accessibilityLabel("More ways to install")
                        .help("Other ways to add " + game.accessibilityName)
                        .popover(isPresented: $otherWaysOpen, arrowEdge: .top) { otherWays }
                    // a located folder that is gone can still be forgotten
                    if install != nil { deleteButton.padding(.leading, 8) }
                }
            }
            HStack(spacing: 10) {
                VStack(alignment: .trailing, spacing: 2) {
                    Text(model.effectiveAccountName).font(.system(size: 12, weight: .semibold)).lineLimit(1)
                    Text(model.selectedProfileName).font(.system(size: 10)).foregroundStyle(LauncherTheme.muted).lineLimit(1)
                }
                PlayerPortrait(name: model.effectiveAccountName, imagePath: model.playerImagePath, skin: model.showingSkin, size: 34)
            }.frame(maxWidth: .infinity, alignment: .trailing)
                .accessibilityElement(children: .combine)
        }
        .padding(.horizontal, 20).frame(height: 80)
        .background(LauncherTheme.bar)
        .launcherGlass(cornerRadius: 0)
        .overlay(alignment: .top) { Rectangle().fill(Color.black.opacity(0.5)).frame(height: 1) }
    }
}

/// What a game page's Achievements and Playtime cards show (dungeons-stats): the account's Xbox record of the game, and
/// Steam's playtime for a Steam installation.
struct GameStats: Decodable {
    struct Xbox: Decodable {
        struct Summary: Decodable {
            var current: Int? = nil
            var total: Int? = nil
            var gamerscore: Int? = nil
            var totalGamerscore: Int? = nil
            var percent: Double? = nil
        }
        struct Achievement: Decodable, Identifiable {
            let name: String
            var description: String? = nil
            var icon: String? = nil
            var unlocked: String? = nil
            var gamerscore: Int? = nil
            var id: String { name + (unlocked ?? "") }
        }
        let state: String
        var message: String? = nil
        var lastPlayed: String? = nil
        var achievements: Summary? = nil
        var recent: [Achievement]? = nil
        var minutes: Int? = nil
    }
    struct Steam: Decodable {
        let minutes: Int
        var lastPlayed: String? = nil
    }
    let xbox: Xbox
    var steam: Steam? = nil
    /// how the installation is played: "steam" or "xbox"
    var source: String? = nil
}


/// The classic look's Play page for Dungeons, Dungeons II and Legends, laid out as the classic dashboard: the game's
/// hero (name, Play, uninstall and details), then Xbox friends, achievements and playtime, and the installation's
/// folder at the bottom. The window's background is the game's key art unless the desktop wallpaper is shown.
struct ClassicGamePage: View {
    @EnvironmentObject private var model: LauncherModel
    let game: LauncherGame
    let navigate: (LauncherPage) -> Void
    @State private var stats: GameStats?
    @State private var statsLoaded = false
    private var install: DungeonsInstall? { model.dungeonsInstalls[game.rawValue] }

    private var source: String {
        guard let install else { return "NOT INSTALLED" }
        if !install.usable { return "FOLDER MISSING" }
        if let store = install.store { return store == "gamepass" ? "XBOX GAME PASS" : "MICROSOFT STORE" }
        return install.steam == true ? "STEAM" : "YOUR FOLDER"
    }

    var body: some View {
        GeometryReader { geometry in
            ScrollView {
                VStack(alignment: .leading, spacing: 0) {
                    hero.padding(.top, 94).launcherEntrance()
                    HStack(alignment: .top, spacing: 20) {
                        XboxFriendsPanel(navigate: navigate, highlight: game.accessibilityName)
                            .frame(maxWidth: .infinity, maxHeight: .infinity)
                        achievements.frame(maxWidth: .infinity, maxHeight: .infinity)
                        playtime.frame(maxWidth: .infinity, maxHeight: .infinity)
                    }.frame(height: Self.cardHeight).padding(.top, 40).launcherEntrance(delay: 0.07)
                    Spacer(minLength: 24)
                    footer.launcherEntrance(delay: 0.12)
                }
                .padding(.horizontal, 40).padding(.bottom, 24)
                .frame(minHeight: geometry.size.height, alignment: .top)
            }.scrollIndicators(.hidden)
        }
        .task { await model.refreshDungeons() }
        .task(id: game.rawValue) { await model.watchSteamGame(game) }
        .task(id: game.rawValue + ":" + (model.effectiveAccountID ?? "offline") + ":" + (install?.path ?? "")) {
            stats = try? await model.request(["dungeons-stats", "--game", game.rawValue], as: GameStats.self)
            statsLoaded = true
        }
    }

    private var hero: some View {
        VStack(alignment: .leading, spacing: 9) {
            Text(game.accessibilityName).font(.system(size: 42, weight: .bold)).tracking(-0.9)
                .foregroundStyle(LauncherTheme.text).lineLimit(1).minimumScaleFactor(0.6)
                .shadow(color: LauncherTheme.textShadow, radius: 3, y: 1)
            HStack(spacing: 18) {
                primary
                if install != nil {
                    Button { model.uninstallDungeons(game) } label: { Image(systemName: "trash") }
                        .buttonStyle(LauncherIconButtonStyle()).disabled(!model.canOperate)
                        .accessibilityLabel("Uninstall " + game.accessibilityName)
                        .help(install?.store != nil ? "Delete the downloaded " + game.accessibilityName
                                                    : "Stop using this installation; its folder isn't changed")
                }
                stat("INSTALLED FROM", value: source, symbol: "shippingbox")
                stat("ACCOUNT", value: model.effectiveAccountName.uppercased(), symbol: "person.crop.circle")
                stat("PROFILE", value: model.selectedProfileName.uppercased(), symbol: "square.stack.3d.up")
                Spacer(minLength: 0)
            }
            if model.busy && !model.running && model.dungeonsDownload == nil {
                Text(model.status).font(.system(size: 11)).foregroundStyle(LauncherTheme.muted)
                    .lineLimit(2).fixedSize(horizontal: false, vertical: true)
            }
        }
    }

    @ViewBuilder private var primary: some View {
        if !model.dungeonsLoaded {
            LauncherLoadingButton(title: "CHECKING", symbol: "magnifyingglass")
        } else if model.dungeonsDownloadGame == game.rawValue, let progress = model.dungeonsDownload {
            BuildDownloadIndicator(progress: progress)
        } else if let install, install.usable {
            if model.dungeonsRunning.contains(game.rawValue) {
                // The game is open: Play becomes Stop (its Cmd+Opt+Q), in red
                Button { model.stopDungeons(game) } label: {
                    HStack(spacing: 10) {
                        Image(systemName: "stop.circle.fill").font(.system(size: 13))
                        Text("STOP")
                    }.padding(.vertical, 3)
                }.buttonStyle(MintButtonStyle(stop: true))
                    .help("Stop " + game.accessibilityName + " now (Cmd+Opt+Q)")
            } else if model.canCancelLaunch(game.rawValue) || model.cancellingLaunch(game.rawValue) {
                LaunchCancelButton(cancelling: model.cancellingLaunch(game.rawValue), status: model.status, action: model.cancelLaunch)
            } else {
                Button { model.playDungeons(game) } label: {
                    HStack(spacing: 10) {
                        Image(systemName: "play.circle.fill").font(.system(size: 13))
                        Text(model.closingGame(game.rawValue) ? "CLOSING…" : model.busy ? "WORKING" : "PLAY")
                    }.padding(.vertical, 3)
                }.buttonStyle(MintButtonStyle()).disabled(!model.canOperate)
                    .help("Launch " + game.accessibilityName + " from your installation")
            }
        } else {
            HStack(spacing: 10) {
                Button { model.downloadDungeons(game) } label: {
                    HStack(spacing: 10) {
                        Image(systemName: "arrow.down.circle.fill").font(.system(size: 13))
                        Text(model.busy ? "WORKING" : "DOWNLOAD")
                    }.padding(.vertical, 3)
                }.buttonStyle(MintButtonStyle()).disabled(!model.canOperate)
                    .help("Download " + game.accessibilityName + " from the Microsoft Store or with Xbox Game Pass")
                Button { model.locateDungeons(game) } label: { Image(systemName: "folder") }
                    .buttonStyle(LauncherIconButtonStyle()).disabled(!model.canOperate)
                    .accessibilityLabel("Locate installation")
                    .help("Locate your Steam or Xbox PC installation")
            }
        }
    }

    // MARK: Achievements

    private var achievements: some View {
        let xbox = stats?.xbox
        let summary = xbox?.achievements
        return LauncherPanel(title: "XBOX ACHIEVEMENTS", badge: summary?.current.flatMap { current in summary?.total.map { "\(current) / \($0)" } }) {
            if let xbox, xbox.state == "ready", let summary {
                VStack(alignment: .leading, spacing: 7) {
                    HStack(alignment: .firstTextBaseline) {
                        Text("\(Int((summary.percent ?? 0).rounded()))%").font(.system(size: 22, weight: .bold)).monospacedDigit()
                        Text("complete").font(.system(size: 10)).foregroundStyle(LauncherTheme.muted)
                        Spacer(minLength: 0)
                        if let score = summary.gamerscore {
                            Text("\(score)" + (summary.totalGamerscore.map { " / \($0)" } ?? "") + " G")
                                .font(.system(size: 10, weight: .bold)).foregroundStyle(LauncherTheme.muted).monospacedDigit()
                        }
                    }
                    GeometryReader { bar in
                        ZStack(alignment: .leading) {
                            Capsule().fill(LauncherTheme.text.opacity(0.08))
                            Capsule().fill(LauncherTheme.mint)
                                .frame(width: max(summary.percent ?? 0 > 0 ? 6 : 0, bar.size.width * min(1, (summary.percent ?? 0) / 100)))
                        }
                    }.frame(height: 6)
                        .accessibilityElement().accessibilityLabel("\(Int((summary.percent ?? 0).rounded())) percent complete")
                }
                let recent = xbox.recent ?? []
                if recent.isEmpty {
                    note("trophy", "No achievements unlocked yet.")
                } else {
                    ScrollView {
                    VStack(spacing: 6) {
                        ForEach(recent) { achievement in
                            HStack(spacing: 10) {
                                XboxImage(url: achievement.icon, symbol: "trophy.fill").frame(width: 30, height: 30)
                                    .clipShape(RoundedRectangle(cornerRadius: 7))
                                VStack(alignment: .leading, spacing: 2) {
                                    Text(achievement.name).font(.system(size: 10, weight: .bold)).lineLimit(1)
                                    Text(achievement.description ?? "").font(.system(size: 8)).foregroundStyle(LauncherTheme.muted).lineLimit(1)
                                }
                                Spacer(minLength: 0)
                                if let date = achievement.unlocked.flatMap(Self.date) {
                                    Text(date, format: .relative(presentation: .named)).font(.system(size: 8)).foregroundStyle(LauncherTheme.muted)
                                        .lineLimit(1)
                                }
                            }.accessibilityElement(children: .combine)
                        }
                        if stats?.source == "steam" {
                            Text("Your Xbox progress. Steam keeps its own achievements for the Steam edition.")
                                .font(.system(size: 8)).foregroundStyle(LauncherTheme.muted)
                                .frame(maxWidth: .infinity, alignment: .leading).fixedSize(horizontal: false, vertical: true)
                        }
                    }.padding(.trailing, 6)
                    }.scrollIndicators(.automatic).frame(maxHeight: .infinity, alignment: .top)
                }
            } else if !statsLoaded {
                ProgressView().controlSize(.small).frame(maxWidth: .infinity, maxHeight: .infinity)
            } else {
                note("trophy", xbox?.message ?? "Achievements couldn’t be loaded.", account: xbox?.state == "offline")
            }
        }
    }

    // MARK: Playtime

    private var playtime: some View {
        LauncherPanel(title: "PLAYTIME") {
            let xboxMinutes = stats?.xbox.minutes
            let steam = stats?.steam
            if xboxMinutes != nil || steam != nil {
                ScrollView {
                    VStack(alignment: .leading, spacing: 8) {
                        if let steam {
                            playtimeRow("STEAM", minutes: steam.minutes, last: steam.lastPlayed)
                        }
                        if let xboxMinutes {
                            playtimeRow("XBOX", minutes: xboxMinutes, last: stats?.xbox.lastPlayed)
                        }
                        Text(steam != nil && xboxMinutes != nil ? "Steam and Xbox count their time separately."
                             : steam != nil ? "From Steam on this Mac. Time in other editions isn’t included."
                             : "From your Xbox account, across the devices it played on.")
                            .font(.system(size: 8)).foregroundStyle(LauncherTheme.muted).fixedSize(horizontal: false, vertical: true)
                    }.padding(.trailing, 6)
                }.scrollIndicators(.automatic).frame(maxHeight: .infinity, alignment: .top)
            } else if !statsLoaded {
                ProgressView().controlSize(.small).frame(maxWidth: .infinity, maxHeight: .infinity)
            } else {
                note("clock", stats?.xbox.state == "offline" ? (stats?.xbox.message ?? "") :
                        "No playtime recorded yet. Xbox and Steam record it as you play.",
                     account: stats?.xbox.state == "offline")
            }
        }
    }

    private func playtimeRow(_ title: String, minutes: Int, last: String?) -> some View {
        HStack(alignment: .center, spacing: 12) {
            VStack(alignment: .leading, spacing: 3) {
                Text(title).font(.system(size: 7, weight: .heavy)).tracking(1).foregroundStyle(LauncherTheme.muted)
                Text(Self.duration(minutes)).font(.system(size: 20, weight: .bold)).monospacedDigit().lineLimit(1)
                    .minimumScaleFactor(0.7)
            }
            Spacer(minLength: 0)
            if let date = last.flatMap(Self.date) {
                VStack(alignment: .trailing, spacing: 3) {
                    Text("LAST PLAYED").font(.system(size: 7, weight: .heavy)).tracking(1).foregroundStyle(LauncherTheme.muted)
                    Text(date, format: .relative(presentation: .named)).font(.system(size: 10, weight: .semibold)).lineLimit(1)
                }
            }
        }.padding(12).frame(maxWidth: .infinity, alignment: .leading)
            .background(LauncherTheme.surface, in: RoundedRectangle(cornerRadius: 13))
            .accessibilityElement(children: .combine)
    }

    // MARK: Footer

    /// where the installation is, and the way to its Manage installation tab: the bottom of the page
    private var footer: some View {
        HStack(alignment: .center, spacing: 14) {
            Image(systemName: install?.usable == false ? "exclamationmark.triangle" : "folder")
                .font(.system(size: 13, weight: .semibold)).foregroundStyle(LauncherTheme.mint)
            Group {
                if let install, install.usable {
                    Text(install.path).truncationMode(.middle).help(install.path)
                } else if let install {
                    Text(install.problem ?? "The located folder is gone.")
                } else {
                    Text("Download it from the Microsoft Store or with Xbox Game Pass, or locate your Steam or Xbox PC installation.")
                }
            }.font(.system(size: 10)).foregroundStyle(LauncherTheme.muted).lineLimit(1)
            Spacer(minLength: 10)
            // its folder, Steam and uninstalling are on the Manage installation tab
            Button(install?.needsSteam == true ? "Set up Steam" : "Manage installation") { navigate(.builds) }
                .buttonStyle(.plain).font(.system(size: 10, weight: .semibold)).foregroundStyle(LauncherTheme.mint).fixedSize()
        }.padding(.horizontal, 16).padding(.vertical, 12)
            .background(LauncherTheme.surface.opacity(0.85), in: RoundedRectangle(cornerRadius: 14))
    }

    // MARK: Pieces

    private func note(_ symbol: String, _ message: String, account: Bool = false) -> some View {
        VStack(spacing: 8) {
            Image(systemName: symbol).foregroundStyle(LauncherTheme.muted)
            Text(message).font(.system(size: 10)).foregroundStyle(LauncherTheme.muted).multilineTextAlignment(.center)
                .fixedSize(horizontal: false, vertical: true)
            if account {
                Button("SELECT ACCOUNT") { navigate(.accounts) }.font(.system(size: 8, weight: .bold)).buttonStyle(.plain)
            }
        }.frame(maxWidth: .infinity, maxHeight: .infinity)
    }

    private func stat(_ title: String, value: String, symbol: String) -> some View {
        HStack(spacing: 7) {
            Image(systemName: symbol).font(.system(size: 15, weight: .semibold))
            VStack(alignment: .leading, spacing: 3) {
                Text(title).font(.system(size: 8, weight: .heavy)).foregroundStyle(LauncherTheme.text.opacity(0.90))
                Text(value).font(.system(size: 8, weight: .bold)).foregroundStyle(LauncherTheme.wallpaperSecondary)
                    .lineLimit(1).truncationMode(.tail)
            }
        }.shadow(color: LauncherTheme.textShadow, radius: 2, y: 1)
            .accessibilityElement(children: .combine)
    }

    /// the friends, achievements and playtime cards' shared height; what doesn't fit scrolls inside its card
    static let cardHeight: CGFloat = 300

    static func duration(_ minutes: Int) -> String {
        minutes < 60 ? "\(minutes) min" : minutes % 60 == 0 || minutes >= 6000 ? "\(minutes / 60) h" : "\(minutes / 60) h \(minutes % 60) min"
    }

    static func date(_ text: String) -> Date? {
        let formatter = ISO8601DateFormatter()
        formatter.formatOptions = [.withInternetDateTime, .withFractionalSeconds]
        if let date = formatter.date(from: text) { return date }
        formatter.formatOptions = [.withInternetDateTime]
        return formatter.date(from: String(text.prefix(19)) + "Z") ?? formatter.date(from: text)
    }
}

/// An image from Xbox's own hosts (achievement icons), with a symbol until it loads
private struct XboxImage: View {
    let url: String?
    let symbol: String
    private var imageURL: URL? {
        guard let url, let parsed = URL(string: url), parsed.scheme == "https", let host = parsed.host,
              host.hasSuffix(".xboxlive.com") || host.hasSuffix(".xbox.com") else { return nil }
        return parsed
    }
    var body: some View {
        AsyncImage(url: imageURL) { phase in
            if let image = phase.image { image.resizable().scaledToFill() }
            else { ZStack { LauncherTheme.text.opacity(0.05); Image(systemName: symbol).font(.system(size: 12)).foregroundStyle(LauncherTheme.mint) } }
        }.accessibilityHidden(true)
    }
}
