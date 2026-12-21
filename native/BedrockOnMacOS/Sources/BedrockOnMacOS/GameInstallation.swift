import AppKit
import SwiftUI

/* The Manage installation tab of Minecraft Dungeons, Dungeons II and Legends: where the game is installed and how
 * to change that, and Steam for its Steam edition. Blockintosh can set up its own Steam (scripts/launcher_steam.py):
 * the player opens it, signs in and installs the game there, and the game then appears here and plays with that Steam. */

/// Blockintosh's own Steam, as steam-status reports it.
struct SteamStatus: Decodable, Equatable {
    let installed: Bool
    var client: String? = nil
    let prefix: String
    /// the runtime its prefix last ran on: "rosetta" or "fex"
    var lane: String? = nil
    let running: Bool
    /// the selected runtime isn't that one: the next start updates the prefix in place
    let needsUpdate: Bool
    /// the games it has fully installed, by game ID
    let games: [String: String]
    /// a Steam folder the player located themselves
    var located: String? = nil
    var laneName: String? { lane == "fex" ? "FEX" : lane == "rosetta" ? "Rosetta" : nil }
}

extension LauncherModel {
    private func steamArguments(_ command: String, _ game: LauncherGame) -> [String] {
        [command, "--game", game.rawValue, "--engine", engine, "--graphics-backend", graphicsBackend]
    }

    func refreshSteam(for game: LauncherGame) async {
        if let found = try? await request(steamArguments("steam-status", game), as: SteamStatus.self) { steam = found }
    }

    /// On a game's Play page: while Blockintosh's Steam is set up and the game isn't installed, look for Steam
    /// finishing it, so DOWNLOAD turns into PLAY without a click. Steam only installs while it is open, so the
    /// installations are read again only then.
    func watchSteamGame(_ game: LauncherGame) async {
        await refreshSteam(for: game)
        while !Task.isCancelled, steam?.installed == true, dungeonsInstalls[game.rawValue]?.usable != true {
            try? await Task.sleep(for: .seconds(8))
            if Task.isCancelled || busy || steamWorking { continue }
            await refreshSteam(for: game)
            if steam?.running == true || steam?.games[game.rawValue] != nil { await refreshDungeons() }
        }
    }

    /// SET UP STEAM: downloads Valve's installer and installs Steam for Windows in Blockintosh, on the selected runtime.
    func setUpSteam(for game: LauncherGame) {
        guard canOperate else { return }
        let alert = NSAlert()
        alert.icon = NSApp.applicationIconImage
        alert.messageText = "Set up Steam in Blockintosh?"
        alert.informativeText = "Blockintosh downloads Steam for Windows from Valve and installs it in its own data folder. "
            + "You then open it, sign in and install " + game.accessibilityName + " there, as on a PC. "
            + "Steam’s own terms apply, and your Steam sign-in stays with Steam."
        alert.addButton(withTitle: "Set Up Steam")
        alert.addButton(withTitle: "Cancel")
        guard alert.runModal() == .alertFirstButtonReturn else { return }
        run(steamArguments("steam-setup", game), label: "Setting up Steam")
    }

    /// OPEN STEAM: its own window, to sign in and install games. Its prefix is first updated to the selected runtime
    /// when it last ran on the other one.
    func openSteam(for game: LauncherGame) {
        guard canOperate, !steamWorking else { return }
        steamWorking = true
        if steam?.needsUpdate == true { status = "Updating Steam to " + (engine == Self.fexEngineID ? "FEX" : "Rosetta") + "…" }
        Task {
            do {
                steam = try await request(steamArguments("steam-open", game), as: SteamStatus.self)
                log += "\nStarted Blockintosh’s Steam.\n"
                // Wine's session takes a moment to come up: wait for it, so the button turns into Stop Steam
                for _ in 0..<20 where steam?.running != true {
                    try? await Task.sleep(for: .milliseconds(500))
                    await refreshSteam(for: game)
                }
            } catch {
                self.error = error.localizedDescription
            }
            status = "Ready"
            steamWorking = false
        }
    }

    /// UNINSTALL STEAM: deletes Blockintosh's Steam, its sign-in files and the games installed in it. Asks first.
    func uninstallSteam(for game: LauncherGame) {
        guard canOperate, !steamWorking, let steam, steam.installed else { return }
        let names = LauncherGame.allCases.filter { steam.games[$0.rawValue]?.hasPrefix(steam.prefix + "/") == true }.map(\.accessibilityName)
        let alert = NSAlert()
        alert.icon = NSApp.applicationIconImage
        alert.alertStyle = .warning
        alert.messageText = "Uninstall Steam from Blockintosh?"
        alert.informativeText = "This deletes Blockintosh’s Steam and everything installed in it"
            + (names.isEmpty ? "" : ", including " + names.formatted(.list(type: .and)))
            + ". This can’t be undone; you can set Steam up and download your games again later. "
            + "Your Steam account and its cloud saves aren’t affected. Saves kept only on this Mac inside that Steam are deleted with it."
        alert.addButton(withTitle: "Uninstall Steam")
        alert.buttons.first?.hasDestructiveAction = true
        alert.addButton(withTitle: "Cancel")
        guard alert.runModal() == .alertFirstButtonReturn else { return }
        run(steamArguments("steam-uninstall", game), label: "Uninstalling Steam")
    }

    func closeSteam(for game: LauncherGame) {
        guard !steamWorking else { return }
        steamWorking = true
        Task {
            do { steam = try await request(steamArguments("steam-close", game), as: SteamStatus.self) }
            catch { self.error = error.localizedDescription }
            steamWorking = false
            await refreshDungeons()
        }
    }
}

struct GameInstallationPage: View {
    @EnvironmentObject private var model: LauncherModel
    let game: LauncherGame
    let navigate: (LauncherPage) -> Void
    private var install: DungeonsInstall? { model.dungeonsInstalls[game.rawValue] }
    private var steam: SteamStatus? { model.steam }

    private var source: String {
        guard let install else { return "Not installed" }
        if !install.usable { return "Folder missing" }
        if let store = install.store { return store == "gamepass" ? "Xbox Game Pass" : "Microsoft Store" }
        if install.ownSteam == true { return "Steam, set up in Blockintosh" }
        return install.steam == true ? "Steam" : "Your folder"
    }

    var body: some View {
        LauncherPageShell(title: "Manage installation", subtitle: game.accessibilityName + " · " + source) {
            EmptyView()
        } content: {
            LauncherColumns {
                DashboardSection(title: "INSTALLATION") {
                    DashboardFrame(padding: 20) { installation }.fixedSize(horizontal: false, vertical: true)
                }
            } aside: {
                LauncherPanel(title: "STEAM", badge: steamBadge) { steamPanel }
            }
        }
        .task(id: game.rawValue) { await refresh() }
        // a finished operation (Set Up Steam, a download, a launch) can change both
        .onChange(of: model.busy) { if !model.busy { Task { await refresh() } } }
        // while Steam is set up: Start turns into Stop when it runs (also when Play started it), and a game it
        // finishes installing appears here without a click
        .task(id: steam?.installed == true) {
            guard steam?.installed == true else { return }
            while !Task.isCancelled {
                try? await Task.sleep(for: .seconds(5))
                if !model.busy && !model.steamWorking { await refresh() }
            }
        }
    }

    private func refresh() async {
        await model.refreshSteam(for: game)
        await model.refreshDungeons()
    }

    // MARK: Installation

    @ViewBuilder private var installation: some View {
        VStack(alignment: .leading, spacing: 16) {
            HStack(spacing: 14) {
                LauncherAssetImage(game.icon).frame(width: 44, height: 44)
                VStack(alignment: .leading, spacing: 4) {
                    Text(game.accessibilityName).font(.system(size: 15, weight: .semibold))
                    Group {
                        if let install, install.usable {
                            Text(install.path).truncationMode(.middle).help(install.path).textSelection(.enabled)
                        } else if let install {
                            Text(install.problem ?? "The located folder is gone.")
                        } else {
                            Text("Download it from the Microsoft Store or with Xbox Game Pass, locate your Steam or Xbox PC installation, or install it with Steam.")
                        }
                    }.font(.system(size: 10)).foregroundStyle(LauncherTheme.muted).lineLimit(2)
                }
                Spacer(minLength: 0)
            }
            LauncherDivider()
            VStack(alignment: .leading, spacing: 9) {
                LauncherDetail(title: "Installed from", value: source)
                if let install, install.usable {
                    LauncherDetail(title: "Edition", value: install.gdk == true ? (install.steam == true ? "Steam (Xbox services)" : "Xbox PC") : "Steam")
                }
            }
            LauncherDivider()
            VStack(alignment: .leading, spacing: 2) {
                if let install, install.usable {
                    LauncherAction(title: "Show in Finder", symbol: "folder") {
                        NSWorkspace.shared.activateFileViewerSelecting([URL(fileURLWithPath: install.path)])
                    }
                }
                LauncherAction(title: install == nil ? "Locate installation…" : "Change folder…", symbol: "folder.badge.gearshape") {
                    model.locateDungeons(game)
                }.disabled(!model.canOperate)
                if install?.usable != true {
                    LauncherAction(title: "Download from the Microsoft Store or Xbox Game Pass…", symbol: "arrow.down.circle") {
                        model.downloadDungeons(game)
                    }.disabled(!model.canOperate)
                }
                if let install {
                    LauncherAction(title: install.store != nil ? "Uninstall…" : "Remove from Blockintosh…", symbol: "trash", role: .destructive) {
                        model.uninstallDungeons(game)
                    }.disabled(!model.canOperate)
                }
            }
            if install?.ownSteam == true {
                LauncherNote("Steam installed this copy. Removing it here only stops Blockintosh using it; to delete or update the game, open Steam.")
            } else if let install, install.store == nil {
                LauncherNote("Blockintosh runs the game from this folder and never changes it.")
            }
        }
    }

    // MARK: Steam

    private var steamBadge: String? {
        guard let steam, steam.installed else { return nil }
        return steam.running ? "RUNNING" : steam.laneName.map { "ON " + $0.uppercased() }
    }

    /// A Steam the game already uses that isn't Blockintosh's own: the one beside its library, or one the player located.
    private var otherSteam: String? {
        if let client = install?.steamClient, install?.ownSteam != true { return client }
        return steam?.located
    }

    @ViewBuilder private var steamPanel: some View {
        if let steam {
            if steam.installed {
                ownSteam(steam)
            } else if let client = otherSteam {
                Text("Your Steam").font(.system(size: 13, weight: .semibold))
                LauncherNote(URL(fileURLWithPath: client).deletingLastPathComponent().path)
                LauncherNote("The Steam edition starts this Steam when you press Play, and Steam checks that you own the game.")
                LauncherAction(title: "Change Steam folder…", symbol: "folder") { Task { await model.locateSteam(for: game); await refresh() } }
                    .disabled(!model.canOperate)
            } else {
                // no Steam found anywhere: set one up here
                Text("No Steam found").font(.system(size: 13, weight: .semibold))
                LauncherNote("If you own " + game.accessibilityName + " on Steam, Blockintosh can set up Steam for Windows for you. You sign in to it and install the game there, and it appears here ready to play.")
                Button { model.setUpSteam(for: game) } label: { Label("SET UP STEAM", systemImage: "arrow.down.circle.fill") }
                    .buttonStyle(MintButtonStyle(fillWidth: true)).disabled(!model.canOperate)
                LauncherAction(title: "I already have Steam for Windows…", symbol: "folder") { Task { await model.locateSteam(for: game); await refresh() } }
                    .disabled(!model.canOperate)
                LauncherNote("Setting it up takes about a minute and around 1 GB, on " + (model.engine == LauncherModel.fexEngineID ? "FEX" : "Rosetta") + ", the runtime selected in Settings.")
            }
        } else {
            ProgressView().controlSize(.small).frame(maxWidth: .infinity)
        }
    }

    @ViewBuilder private func ownSteam(_ steam: SteamStatus) -> some View {
        Text("Steam is set up in Blockintosh").font(.system(size: 13, weight: .semibold))
        if steam.games[game.rawValue] != nil {
            LauncherNote(install?.ownSteam == true
                         ? game.accessibilityName + " is installed in it. Play starts Steam with the game."
                         : game.accessibilityName + " is installed in it, and Blockintosh is using another folder. Choose Change folder to use Steam’s copy.")
        } else {
            LauncherNote("Start Steam, sign in and install " + game.accessibilityName + ". It appears here when Steam has finished downloading it.")
        }
        if steam.running {
            // Steam is running (started here, or by Play with the game): Start becomes Stop, in red
            Button { model.closeSteam(for: game) } label: { Label(model.steamWorking ? "STOPPING" : "STOP STEAM", systemImage: "stop.circle.fill") }
                .buttonStyle(MintButtonStyle(fillWidth: true, stop: true)).disabled(model.steamWorking)
                .help("Close Steam. A game playing with it has to be closed first.")
        } else {
            Button { model.openSteam(for: game) } label: { Label(model.steamWorking ? "STARTING" : "START STEAM", systemImage: "play.circle.fill") }
                .buttonStyle(MintButtonStyle(fillWidth: true)).disabled(model.steamWorking || !model.canOperate)
        }
        if steam.needsUpdate, !steam.running {
            let selected = model.engine == LauncherModel.fexEngineID ? "FEX" : "Rosetta"
            LauncherNote("It last ran on " + (steam.laneName ?? "the other runtime") + ". The next time it starts, here or with Play, Blockintosh updates it in place to " + selected + ", the runtime now selected. Steam, its sign-in and its games stay.")
        } else if let lane = steam.laneName {
            LauncherNote("It runs on " + lane + ". Change the runtime in Settings and it is updated in place the next time it starts.")
        }
        LauncherAction(title: "Show Steam’s folder in Finder", symbol: "folder") {
            if let client = steam.client { NSWorkspace.shared.activateFileViewerSelecting([URL(fileURLWithPath: client)]) }
        }
        LauncherAction(title: "Uninstall Steam…", symbol: "trash", role: .destructive) { model.uninstallSteam(for: game) }
            .disabled(!model.canOperate || model.steamWorking)
    }
}
