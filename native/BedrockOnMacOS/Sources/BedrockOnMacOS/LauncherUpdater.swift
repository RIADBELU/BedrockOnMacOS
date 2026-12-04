import Combine
import Sparkle
import SwiftUI

/// Sparkle's standard windows do not match the launcher, so the launcher drives
/// the update flow itself and presents it as a sheet in the launcher's own style.
/// Builds without an appcast configured (SUFeedURL) keep the flow dormant
/// instead of starting an updater Sparkle would immediately fail to use.
@MainActor
final class LauncherUpdater: NSObject, ObservableObject, SPUUserDriver {
    enum Stage {
        case idle
        case checking(cancel: () -> Void)
        case found(item: SUAppcastItem, userInitiated: Bool, reply: (SPUUserUpdateChoice) -> Void)
        case downloading(received: UInt64, expected: UInt64, cancel: () -> Void)
        case extracting(progress: Double)
        case readyToInstall(reply: (SPUUserUpdateChoice) -> Void)
        case message(title: String, detail: String, acknowledge: () -> Void)
    }

    static let shared = LauncherUpdater()
    @Published private(set) var stage: Stage = .idle
    @Published private(set) var canCheck = false
    /// Release notes in the launcher's own news shape, published beside the archive.
    @Published private(set) var notes: NewsArticle?
    private var updater: SPUUpdater?
    private var observation: AnyCancellable?
    private var afterSheetDismissal: (() -> Void)?
    private var dismissalTask: Task<Void, Never>?

    private override init() {
        super.init()
        guard Bundle.main.object(forInfoDictionaryKey: "SUFeedURL") != nil else { return }
        let updater = SPUUpdater(hostBundle: .main, applicationBundle: .main, userDriver: self, delegate: nil)
        do { try updater.start() } catch { return }
        self.updater = updater
        observation = updater.publisher(for: \.canCheckForUpdates).assign(to: \.canCheck, on: self)
    }

    var isPresented: Bool { if case .idle = stage { return false } else { return true } }

    /// Set once Sparkle starts installing, so the quit it sends is allowed through.
    @Published private(set) var isInstalling = false

    func check() { updater?.checkForUpdates() }

    private func finish() {
        dismissalTask?.cancel()
        dismissalTask = nil
        afterSheetDismissal = nil
        stage = .idle
        notes = nil
        isInstalling = false
    }

    /// Wait for SwiftUI's actual dismissal, rather than just changing its binding.
    /// Sparkle can send the quit event before the dismissal animation finishes.
    func installAndRelaunch(reply: @escaping (SPUUserUpdateChoice) -> Void) {
        afterSheetDismissal = { reply(.install) }
        beginInstalling()
    }

    func updateSheetDidDismiss() {
        guard afterSheetDismissal != nil, dismissalTask == nil else { return }
        dismissalTask = Task { @MainActor [weak self] in
            // SwiftUI's onDismiss can run before AppKit detaches the sheet.
            // Wait for the native modal state too, rather than guessing an
            // animation duration or sending another quit on the same run loop.
            while NSApp.modalWindow != nil || NSApp.windows.contains(where: { $0.attachedSheet != nil }) {
                do { try await Task.sleep(for: .milliseconds(25)) } catch { return }
                guard !Task.isCancelled else { return }
            }
            guard !Task.isCancelled, let self else { return }
            let action = self.afterSheetDismissal
            self.afterSheetDismissal = nil
            self.dismissalTask = nil
            action?()
        }
    }

    /// An open sheet keeps the app in a modal session, where AppKit cancels the
    /// quit Sparkle sends before the delegate even runs. Close it and step aside;
    /// Sparkle's own installer shows the remaining progress.
    private func beginInstalling() {
        isInstalling = true
        stage = .idle
        notes = nil
    }

    private func loadNotes(for item: SUAppcastItem) {
        notes = nil
        // generate_appcast links the HTML notes; the JSON beside it carries the
        // same news entry as structured blocks the launcher can render natively.
        guard let link = item.releaseNotesURL else { return }
        let source = link.deletingPathExtension().appendingPathExtension("json")
        Task { [weak self] in
            guard let data = try? await URLSession.shared.data(from: source).0,
                  let article = try? JSONDecoder().decode(NewsArticle.self, from: data) else { return }
            self?.notes = article
        }
    }

    private func acknowledged(title: String, _ error: any Error) async {
        await withCheckedContinuation { continuation in
            stage = .message(title: title, detail: error.localizedDescription) { continuation.resume() }
        }
        finish()
    }

    // MARK: - SPUUserDriver

    func show(_ request: SPUUpdatePermissionRequest, reply: @escaping (SUUpdatePermissionResponse) -> Void) {
        // Automatic checks stay off unless the Info.plist asks for them.
        reply(SUUpdatePermissionResponse(automaticUpdateChecks: false, sendSystemProfile: false))
    }

    func showUserInitiatedUpdateCheck(cancellation: @escaping () -> Void) {
        stage = .checking(cancel: cancellation)
    }

    func showUpdateFound(with appcastItem: SUAppcastItem, state: SPUUserUpdateState, reply: @escaping (SPUUserUpdateChoice) -> Void) {
        loadNotes(for: appcastItem)
        switch state.stage {
        case .installing:
            // A resumed installer may not have presented our sheet yet.
            if isPresented {
                installAndRelaunch(reply: reply)
            } else {
                beginInstalling()
                reply(.install)
            }
        default:
            stage = .found(item: appcastItem, userInitiated: state.userInitiated, reply: reply)
        }
    }

    func showUpdateReleaseNotes(with downloadData: SPUDownloadData) {}

    func showUpdateReleaseNotesFailedToDownloadWithError(_ error: any Error) {}

    func showUpdateNotFoundWithError(_ error: any Error) async {
        await withCheckedContinuation { continuation in
            stage = .message(title: "You are up to date",
                             detail: "Blockintosh " + LauncherRelease.label + " is the newest version available.") { continuation.resume() }
        }
        finish()
    }

    func showUpdaterError(_ error: any Error) async {
        await acknowledged(title: "The update could not be completed", error)
    }

    func showDownloadInitiated(cancellation: @escaping () -> Void) {
        stage = .downloading(received: 0, expected: 0, cancel: cancellation)
    }

    func showDownloadDidReceiveExpectedContentLength(_ expectedContentLength: UInt64) {
        guard case let .downloading(_, _, cancel) = stage else { return }
        stage = .downloading(received: 0, expected: expectedContentLength, cancel: cancel)
    }

    func showDownloadDidReceiveData(ofLength length: UInt64) {
        guard case let .downloading(received, expected, cancel) = stage else { return }
        stage = .downloading(received: received + length, expected: expected, cancel: cancel)
    }

    func showDownloadDidStartExtractingUpdate() { stage = .extracting(progress: 0) }

    func showExtractionReceivedProgress(_ progress: Double) { stage = .extracting(progress: progress) }

    func showReady(toInstallAndRelaunch reply: @escaping (SPUUserUpdateChoice) -> Void) {
        stage = .readyToInstall(reply: reply)
    }

    func showInstallingUpdate(withApplicationTerminated applicationTerminated: Bool, retryTerminatingApplication: @escaping () -> Void) {
        let wasPresented = isPresented
        if !applicationTerminated && wasPresented {
            afterSheetDismissal = retryTerminatingApplication
        }
        beginInstalling()
        if !applicationTerminated && !wasPresented {
            // Recover a quit event rejected before this callback arrived. Sparkle
            // permits this retry and does not repeat the installing callback.
            DispatchQueue.main.async { retryTerminatingApplication() }
        }
    }

    func showUpdateInstalledAndRelaunched(_ relaunched: Bool) async {
        finish()
    }

    func dismissUpdateInstallation() { finish() }
}

struct CheckForUpdatesButton: View {
    @ObservedObject private var updater = LauncherUpdater.shared
    var body: some View {
        Button("Check for Updates…") { updater.check() }.disabled(!updater.canCheck)
    }
}
