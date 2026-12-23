import AppKit
import Foundation

/// The one thing the launcher's alert offers to do about a failure (launcher_failure.py's actions).
enum FailureAction: String, Equatable {
    case storeSignIn = "store-sign-in", xboxSignIn = "xbox-sign-in", installRosetta = "install-rosetta"
    case repairWindows = "repair-windows", reinstallBuild = "reinstall-build", runtimeSettings = "runtime-settings"
    case manageDevices = "manage-devices", getMinecraft = "get-minecraft"

    var title: String {
        switch self {
        case .storeSignIn, .xboxSignIn: "Sign In Again"
        case .installRosetta: "Install Rosetta"
        case .repairWindows: "Repair Windows Environment"
        case .reinstallBuild: "Reinstall Build"
        case .runtimeSettings: "Open Settings"
        case .manageDevices: "Manage Devices"
        case .getMinecraft: "Get Minecraft"
        }
    }
}

/// The line the backend prints before a failed exit: {"type": "failure", "class", "message", "action", "detail"}
struct OperationFailure: Decodable, Equatable {
    let type: String
    let kind: String
    let message: String
    let action: String?
    let detail: String?
    enum CodingKeys: String, CodingKey { case type, kind = "class", message, action, detail }

    static func parse<S: StringProtocol>(_ line: S) -> OperationFailure? {
        let line = line.trimmingCharacters(in: .whitespacesAndNewlines)
        guard line.hasPrefix("{"), line.contains("\"failure\""),
              let failure = try? JSONDecoder().decode(OperationFailure.self, from: Data(line.utf8)),
              failure.type == "failure" else { return nil }
        return failure
    }

    /// The last failure line in an operation's output
    static func last(in data: Data) -> OperationFailure? {
        String(decoding: data, as: UTF8.self).split(separator: "\n").reversed().lazy.compactMap { parse($0) }.first
    }
}

/// A failure the player can fix themselves, so the launcher's alert gives the reason and one thing to do about it,
/// not an exit code.
struct FailureAdvice: Equatable {
    let message: String
    let action: FailureAction?
    /// Another way out, beside the first: an account without Minecraft can be the wrong one, or need to buy it
    var alternative: FailureAction?

    /// Minecraft for Windows is sold only with Java Edition; the site picks the player's language
    static let storePage = URL(string: "https://www.minecraft.net/store/minecraft-java-bedrock-edition-pc")!
    static let devicesPage = URL(string: "https://account.microsoft.com/devices/content")!

    /// Microsoft's device limit for Store games: the engine's own words ("not entitled to this content: Device group
    /// is full…"), or the backend's sentence for it (launcher_auth.DEVICE_GROUP_FULL).
    static let deviceGroupFull = FailureAdvice(
        message: "Too many devices are linked to this Microsoft account, so Microsoft will not license the game to this Mac.\n\nRemove a device you no longer use in your Microsoft account, then try again.",
        action: .manageDevices)

    private static let kept = "\n\nYour worlds, add-ons, skins and sign-ins are kept."
    /// By the backend's failure class: the plain message (nil keeps the backend's, which names versions and builds)
    /// and the alert's button.
    static let table: [String: (message: String?, action: FailureAction?)] = [
        "windows-environment": ("Windows couldn’t start in this profile. Its Windows files are damaged, or an earlier setup didn’t finish.\n\nRepair Windows Environment sets them up again." + kept, .repairWindows),
        "windows-setup": ("Setting up Windows for this profile didn’t finish.\n\nRepair Windows Environment sets it up again." + kept, .repairWindows),
        "setup-timeout": ("Setting up Windows took too long and was stopped. Press Play again and Blockintosh starts over.\n\nIf it happens again, use Repair Windows Environment." + kept, .repairWindows),
        "runtime-incomplete": ("Blockintosh is missing some of its own files, which happens when a download or copy is interrupted.\n\nDownload Blockintosh again and replace the app." + kept, nil),
        "crash": ("Minecraft closed unexpectedly. Press Play again.\n\nIf it keeps happening, choose another graphics option in Settings → Runtime.", .runtimeSettings),
        "disk-full": ("Your Mac is out of storage space. Free up some space, then try again.", nil),
        "rosetta-missing": ("Minecraft needs Rosetta 2, Apple’s tool for running Intel apps, and this Mac doesn’t have it yet.\n\nInstall Rosetta, then try again.", .installRosetta),
        "macos-too-old": (nil, .runtimeSettings),
        "device-group-full": (deviceGroupFull.message, .manageDevices),
        "not-entitled": (nil, .storeSignIn),
        "store-sign-in": ("This profile’s Microsoft Store sign-in has expired or is missing.\n\nSign in again with the account that owns Minecraft. Your worlds and settings are kept.", .storeSignIn),
        "xbox-sign-in": ("Your Xbox sign-in needs to be renewed. Sign in again in Accounts.", .xboxSignIn),
        "graphics-missing": ("The graphics option this profile uses isn’t installed. Choose or install one in Settings → Runtime.", .runtimeSettings),
        "build-damaged": ("This Minecraft build is incomplete or damaged. Install it again in Builds. Your worlds are kept.", .reinstallBuild),
    ]

    init(message: String, action: FailureAction?) {
        self.message = message
        self.action = action
    }

    init(_ failure: OperationFailure) {
        let entry = Self.table[failure.kind]
        message = entry?.message ?? failure.message
        action = entry.map { $0.action } ?? failure.action.flatMap(FailureAction.init(rawValue:))
        alternative = failure.kind == "not-entitled" ? .getMinecraft : nil
    }

    static func recognise(_ text: String) -> FailureAdvice? {
        text.contains("Device group is full") || text.contains("account.microsoft.com/devices") ? deviceGroupFull : nil
    }

    // The failure the last operation reported, kept until the alert for it is shown
    private static let lock = NSLock()
    nonisolated(unsafe) private static var reported: OperationFailure?

    static func remember(_ failure: OperationFailure?) {
        lock.lock(); defer { lock.unlock() }
        reported = failure
    }

    /// Advice for an error text, when it is the one the remembered failure was reported with
    static func remembered(for text: String) -> FailureAdvice? {
        lock.lock(); defer { lock.unlock() }
        guard let failure = reported else { return nil }
        let detail = failure.detail?.trimmingCharacters(in: .whitespacesAndNewlines) ?? ""
        guard text == failure.message || (!detail.isEmpty && text.contains(detail)) else { return nil }
        reported = nil
        return FailureAdvice(failure)
    }
}

/// What a running operation printed that its failure is read from: the backend's failure line, else its last line.
final class OperationFailureCapture: @unchecked Sendable {
    private let lock = NSLock()
    private var partial = Data()
    private var failure: OperationFailure?
    private var lastLine: String?

    func append(_ data: Data) {
        lock.lock(); defer { lock.unlock() }
        partial.append(data)
        while let newline = partial.firstIndex(of: 10) {
            take(Data(partial[partial.startIndex..<newline]))
            partial.removeSubrange(partial.startIndex...newline)
        }
        if partial.count > 65_536 { take(partial); partial.removeAll() }
    }

    private func take(_ line: Data) {
        let text = String(decoding: line, as: UTF8.self).trimmingCharacters(in: .whitespacesAndNewlines)
        if let found = OperationFailure.parse(text) { failure = found; return }
        // Activity's technical lines say nothing a player can use
        if !text.isEmpty, !text.hasPrefix("{"), !text.hasPrefix("BOM_DIAGNOSTIC "),
           !text.hasPrefix("Launch child process returned") { lastLine = text }
    }

    /// The backend's failure line, once the output has ended
    func reported() -> OperationFailure? {
        lock.lock(); defer { lock.unlock() }
        if !partial.isEmpty { take(partial); partial.removeAll() }
        return failure
    }

    /// The alert's text for an operation that exited with this status: the backend's reason, else the last thing it
    /// printed. The failure is remembered for its advice.
    func message(status: Int32) -> String {
        let failure = reported()
        FailureAdvice.remember(failure)
        if let failure { return failure.message }
        lock.lock(); defer { lock.unlock() }
        return lastLine.map { $0 + "\n\nSee Activity for details." }
            ?? "The operation failed (exit \(status)). See Activity for details."
    }
}

extension LauncherModel {
    /// Settings → Repair Windows environment, and the button on a failure that needs it: the profile's Windows files
    /// are set up again around its worlds, add-ons and skins. Sign-ins and settings stay as they are.
    func repairWindowsEnvironment() {
        guard canOperate, selectedBuild != nil else { return }
        let alert = NSAlert()
        alert.messageText = "Repair the Windows environment?"
        alert.informativeText = "Minecraft runs in a small Windows environment that Blockintosh keeps for each profile. If it is damaged, Minecraft won’t start (for example “exit 53”).\n\nRepair backs up your Minecraft data, then sets up this profile’s Windows files again. Your worlds, add-ons, skins, settings and sign-ins are kept. It can take a few minutes."
        alert.addButton(withTitle: "Repair")
        alert.addButton(withTitle: "Cancel")
        guard alert.runModal() == .alertFirstButtonReturn else { return }
        run(["repair", "--rebuild-windows", "--game-dir", selectedPath, "--engine", engine],
            label: "Repairing the Windows environment")
    }
}
