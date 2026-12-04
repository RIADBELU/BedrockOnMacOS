import Foundation

enum LauncherRelease {
    static var hasUnifiedAuthEngine: Bool {
        Bundle.main.object(forInfoDictionaryKey: "BlockintoshUnifiedAuth") as? Bool == true ||
        ProcessInfo.processInfo.environment["BOM_UNIFIED_AUTH"] == "1"
    }
    /// A Development app using the broker on the player's normal data folder instead of an isolated test folder.
    static var unifiedAuthSharesData: Bool {
        Bundle.main.object(forInfoDictionaryKey: "BlockintoshUnifiedAuthSharedData") as? Bool == true
    }
    /// Prototype builds offer Minecraft for Windows 10 (UWP) builds as a third edition (scripts/launcher_uwp.py)
    static var isUWPPrototype: Bool { Bundle.main.object(forInfoDictionaryKey: "BlockintoshUWPPrototype") as? Bool ?? false }
    static var isFeatureDebug: Bool { Bundle.main.object(forInfoDictionaryKey: "BlockintoshFeatureDebugBuild") as? Bool ?? false }
    static var isDiagnostic: Bool { Bundle.main.object(forInfoDictionaryKey: "BlockintoshDiagnosticBuild") as? Bool ?? false }
    static var version: String { Bundle.main.object(forInfoDictionaryKey: "CFBundleShortVersionString") as? String ?? "0.6.7" }
    static var build: String { Bundle.main.object(forInfoDictionaryKey: "CFBundleVersion") as? String ?? "0" }
    static var channel: String { Bundle.main.object(forInfoDictionaryKey: "BlockintoshReleaseChannel") as? String ?? "development" }
    static var label: String {
        if isFeatureDebug { return version + "-debug · build " + build }
        return version + "-" + channel + (isDiagnostic ? " · Freeze3 build " + (Bundle.main.object(forInfoDictionaryKey: "CFBundleVersion") as? String ?? "") : "") }
    static var backend: URL? { Bundle.main.resourceURL?.appendingPathComponent("backend").standardizedFileURL }
    static var isPackaged: Bool {
        if channel == "beta" || channel == "release" { return true }
        guard let backend else { return false }
        return FileManager.default.fileExists(atPath: backend.appendingPathComponent("bundle.json").path)
    }
}
