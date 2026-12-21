import Foundation

enum LauncherPreferences {
    static let diagnosticMigration = "normalLauncherPreferencesImported.v1"
    static let inheritedKeys = [
        "onboardingCompleted.v1", "profile", "engine", "selectedBuildPath", "profileBuildPaths",
        "metalHUD", "verboseLogging", "latencyTrace", "tripleBuffering", "backgroundFrameCap", "backgroundFPS", "discordPresence", "discordShowLauncher", "discordShareActivity",
        // LauncherPowerSettings
        "batterySaver", "batterySaverFPS", "lowerFPSWhenHot", "startFullScreen"
    ]

    static func buildPath(for profile: String, fallback: String, defaults: UserDefaults = .standard) -> String {
        (defaults.dictionary(forKey: "profileBuildPaths") as? [String: String])?[profile] ?? fallback
    }

    static func saveBuildPath(_ path: String, for profile: String, defaults: UserDefaults = .standard) {
        var paths = defaults.dictionary(forKey: "profileBuildPaths") as? [String: String] ?? [:]
        paths[profile] = path
        defaults.set(paths, forKey: "profileBuildPaths")
        // Keep the legacy choice for profiles that have never selected a build.
        defaults.set(path, forKey: "selectedBuildPath")
    }

    static func forgetProfile(_ profile: String, defaults: UserDefaults = .standard) {
        var paths = defaults.dictionary(forKey: "profileBuildPaths") as? [String: String] ?? [:]
        paths.removeValue(forKey: profile)
        defaults.set(paths, forKey: "profileBuildPaths")
    }

    /// Profiles (by ID) whose saved build is this path.
    static func profiles(using path: String, defaults: UserDefaults = .standard) -> [String] {
        ((defaults.dictionary(forKey: "profileBuildPaths") as? [String: String]) ?? [:]).filter { $0.value == path }.map(\.key).sorted()
    }

    /// A deleted build: profiles that chose it fall back to choosing another one.
    static func forgetBuildPath(_ path: String, defaults: UserDefaults = .standard) {
        var paths = defaults.dictionary(forKey: "profileBuildPaths") as? [String: String] ?? [:]
        for (profile, saved) in paths where saved == path { paths[profile] = "" }
        defaults.set(paths, forKey: "profileBuildPaths")
        if defaults.string(forKey: "selectedBuildPath") == path { defaults.set("", forKey: "selectedBuildPath") }
    }

    // Copy only missing launcher choices. Accounts, secrets, graphics settings
    // and profiles already use shared storage and must not be copied or reset.
    static func diagnosticAdditions(existing: [String: Any], normal: [String: Any]) -> [String: Any] {
        guard existing[diagnosticMigration] as? Bool != true, !normal.isEmpty else { return [:] }
        var additions: [String: Any] = [diagnosticMigration: true]
        for key in inheritedKeys where existing[key] == nil {
            if let value = normal[key] { additions[key] = value }
        }
        return additions
    }

    static func importNormalChoices(bundle: Bundle = .main, defaults: UserDefaults = .standard) {
        guard bundle.object(forInfoDictionaryKey: "BlockintoshDiagnosticBuild") as? Bool == true,
              let domain = bundle.bundleIdentifier else { return }
        let additions = diagnosticAdditions(
            existing: defaults.persistentDomain(forName: domain) ?? [:],
            normal: defaults.persistentDomain(forName: "dev.bedrockonmacos.launcher") ?? [:])
        for (key, value) in additions { defaults.set(value, forKey: key) }
    }
}
