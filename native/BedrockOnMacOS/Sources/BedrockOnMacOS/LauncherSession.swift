import AppKit
import SwiftUI

/// The launcher's state around a running game: Play's CLOSING state, why controls are locked, and the window coming
/// back when the game quits.
extension LauncherModel {
    /// Play after the game has closed while its launch is still finishing (releasing the RAM disk): a disabled CLOSING,
    /// not Cancel or a lock with no reason. game is the Dungeons game, nil for Bedrock.
    func closingGame(_ game: String?) -> Bool {
        guard playOperation, busy, !launchPending, !cancellingLaunch, launchGame == game else { return false }
        return game.map { !dungeonsRunning.contains($0) } ?? !running
    }

    /// The game a launch started has closed (running, or dungeonsRunning, lost it).
    func gameDidClose(_ game: String?) {
        if playOperation && busy && launchGame == game {
            status = "Closing " + (game.flatMap(LauncherGame.init(rawValue:))?.accessibilityName ?? "Minecraft") + "…"
        }
        guard let opened = gameOpenedAt else { return }
        gameOpenedAt = nil
        // a game seen for a moment only is the status poll catching a launch mid-way, not a quit
        if Date().timeIntervalSince(opened) > 15 { LauncherWindowFocus.returnAfterGame(workspace: workspace) }
    }

    /// After Stop. refresh() waits while an operation runs, and the launch runs until the game has gone, so this
    /// reads the game's state as the status poll does.
    func refreshAfterStop() async {
        if busy { await refreshContent() } else { await refresh() }
    }

    /// Why the controls that change the game are locked (canOperate is false), in a few words; nil when they aren't.
    var lockReason: String? {
        if running { return iosRunning ? "Minecraft for iOS is running" : "Minecraft is running" }
        if arkeSettingsNotice != nil || arkeSettingsWarningPresented { return "Waiting on the Arke settings" }
        guard busy else { return nil }
        if closingGame(launchGame) { return status }
        if xboxSigningIn { return "Signing in to Xbox" }
        return status.isEmpty ? "The launcher is busy" : status
    }
}

/// Brings the launcher back to the front when a game it started quits, so the next click acts at once rather than
/// only activating the window.
@MainActor
enum LauncherWindowFocus {
    static func returnAfterGame(workspace: String) {
        // Not when the player hid Blockintosh, nor when they've since gone to another app of their own
        guard !NSApp.isHidden, !NSApp.isActive else { return }
        if let front = NSWorkspace.shared.frontmostApplication, front.processIdentifier != getpid(),
           !belongsToGame(front, workspace: workspace) { return }
        NSApp.activate(ignoringOtherApps: true)
        NSApp.windows.first { $0.isVisible && !$0.isMiniaturized && $0.canBecomeMain }?.makeKeyAndOrderFront(nil)
    }

    /// Wine's processes, which can stay in front for a moment after the game's window has gone
    private static func belongsToGame(_ app: NSRunningApplication, workspace: String) -> Bool {
        let path = (app.executableURL ?? app.bundleURL)?.path ?? ""
        return path.hasPrefix(workspace + "/") || path.localizedCaseInsensitiveContains("wine")
            || (app.localizedName ?? "").lowercased().hasSuffix(".exe")
            || app.bundleIdentifier?.hasPrefix("dev.bedrockonmacos.") == true
    }
}

/// Above a page while the controls that change the game are locked: why, and Stop when it's the game.
struct LauncherLockBanner: View {
    @EnvironmentObject private var model: LauncherModel
    var body: some View {
        if let reason = model.lockReason {
            HStack(spacing: 12) {
                Image(systemName: model.running ? "lock.fill" : "hourglass").font(.system(size: 13, weight: .semibold))
                    .foregroundStyle(LauncherTheme.sand)
                VStack(alignment: .leading, spacing: 3) {
                    Text(reason).font(.system(size: 12, weight: .semibold)).lineLimit(1)
                    LauncherNote(model.running ? "Settings that change the game are locked until it closes."
                                               : "Settings that change the game are locked until this finishes.")
                }
                Spacer(minLength: 0)
                if model.running {
                    Button(action: model.quitGame) { Text("STOP GAME") }
                        .buttonStyle(MintButtonStyle(stop: true))
                        .help("Stop Minecraft now (Cmd+Opt+Q)")
                }
            }
            .padding(.horizontal, 16).padding(.vertical, 12)
            .background(LauncherTheme.sand.opacity(0.1), in: RoundedRectangle(cornerRadius: LauncherLook.radius(14, 4)))
            .overlay(RoundedRectangle(cornerRadius: LauncherLook.radius(14, 4)).strokeBorder(LauncherTheme.sand.opacity(0.35)))
            .padding(.top, 18)
            .accessibilityElement(children: .contain)
        }
    }
}

/// A custom-drawn control that dims while disabled, as the launcher's button styles do. Put it before .disabled.
private struct LauncherDisabledLook: ViewModifier {
    @Environment(\.isEnabled) private var enabled
    func body(content: Content) -> some View { content.opacity(enabled ? 1 : 0.45) }
}

extension View {
    func launcherDisabledLook() -> some View { modifier(LauncherDisabledLook()) }
}
