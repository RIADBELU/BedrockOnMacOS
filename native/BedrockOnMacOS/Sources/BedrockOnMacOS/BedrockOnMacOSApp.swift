import AppKit
import SwiftUI

@main
struct BedrockOnMacOSApp: App {
    @NSApplicationDelegateAdaptor(LauncherDelegate.self) private var delegate
    @StateObject private var model: LauncherModel
    @FocusedValue(\.launcherNavigation) private var navigate
    init() {
        let migration = LauncherInstallation.migrateIfNeeded()
        if case .relaunched = migration { exit(EXIT_SUCCESS) }
        LauncherPreferences.importNormalChoices()
        let model = LauncherModel()
        if case let .failed(message) = migration { model.error = message }
        _model = StateObject(wrappedValue: model)
    }
    var body: some Scene {
        WindowGroup {
            LauncherView().environmentObject(model)
                .frame(minWidth: 960, minHeight: 660)
                .onAppear { delegate.model = model; NSApp.setActivationPolicy(.regular); NSApp.activate(ignoringOtherApps: true) }
        }
        .defaultSize(width: 1280, height: 760)
        .windowStyle(.hiddenTitleBar)
        .commands {
            CommandGroup(replacing: .newItem) {}
            CommandGroup(after: .appInfo) { CheckForUpdatesButton() }
            CommandMenu("Navigate") {
                ForEach(Array(LauncherPage.allCases.filter { !$0.isJavaOnly }.enumerated()), id: \.element.id) { index, page in
                    Button(page.menuTitle) { navigate?.navigate(page) }
                        .keyboardShortcut(KeyEquivalent(Character(String(index + 1))), modifiers: .command)
                        .disabled(navigate == nil)
                }
            }
            CommandMenu("Minecraft") {
                Button("Set Up Blockintosh…") { model.onboardingPresented = true }
                    .disabled(!model.canOperate || model.directLaunch)
                Divider()
                Button("The Editor", action: model.openEditor).disabled(model.onboardingPresented || !model.canOperate || model.selectedProfile == nil || model.selectedBuild == nil)
                Button("Play", action: model.play).keyboardShortcut("p").disabled(model.onboardingPresented || !model.canOperate || model.selectedProfile == nil || model.selectedBuild == nil)
                Button("Open Game Folder") { if let build = model.selectedBuild { model.reveal(build.path) } }
            }
        }
    }
}

@MainActor
final class LauncherDelegate: NSObject, NSApplicationDelegate {
    private var pendingURLs: [URL] = []
    /// -l/-s on the command line (LauncherQuickLaunch.swift), run once the launcher is ready
    private var pendingQuickLaunch = QuickLaunchRequest(arguments: Array(ProcessInfo.processInfo.arguments.dropFirst()))
    weak var model: LauncherModel? {
        didSet {
            if let model {
                // An automatic update only restarts the launcher when nothing is running or in progress.
                LauncherUpdater.shared.isIdle = { [weak model] in
                    guard let model else { return false }
                    let java = JavaEditionModel.shared
                    return !model.busy && !model.running && !model.dungeonsGameRunning.values.contains(true)
                        && !java.busy && !java.running
                }
            }
            if let model, let request = pendingQuickLaunch {
                pendingQuickLaunch = nil
                JavaEditionModel.shared.quickLaunch(request, launcher: model)
            }
            if let model, !pendingURLs.isEmpty {
                let urls = pendingURLs
                pendingURLs = []
                open(urls, in: model)
            }
        }
    }
    func application(_ application: NSApplication, open urls: [URL]) {
        if let model { open(urls, in: model) }
        else { pendingURLs += urls }
    }
    /// Files to import, nxm:// links from Nexus Mods' Mod Manager Download (Minecraft Dungeons II mods)
    /// and blockintosh://launch quick launches
    private func open(_ urls: [URL], in model: LauncherModel) {
        for url in urls { if let request = QuickLaunchRequest(url: url) { JavaEditionModel.shared.quickLaunch(request, launcher: model) } }
        let links = urls.filter { $0.scheme?.lowercased() == "nxm" }
        for link in links { model.installNexusLink(link) }
        let files = urls.filter { !["nxm", "blockintosh"].contains($0.scheme?.lowercased() ?? "") }
        if !files.isEmpty { model.importFiles(files) }
    }
    func applicationShouldTerminate(_ sender: NSApplication) -> NSApplication.TerminateReply {
        // Installing an update quits the launcher on the user's own instruction;
        // blocking it here leaves Sparkle waiting on a quit that never arrives.
        if LauncherUpdater.shared.isInstalling { return .terminateNow }
        guard model?.busy == true else { return .terminateNow }
        let alert = NSAlert()
        alert.messageText = "A launcher operation is still active"
        alert.informativeText = "Close Minecraft normally, or finish the sign-in or download, before quitting. The backend needs to finish releasing its resources."
        alert.addButton(withTitle: "Keep launcher open")
        alert.runModal()
        return .terminateCancel
    }
    func applicationWillTerminate(_ notification: Notification) {
        model?.discordPresence.stop()
    }
}
