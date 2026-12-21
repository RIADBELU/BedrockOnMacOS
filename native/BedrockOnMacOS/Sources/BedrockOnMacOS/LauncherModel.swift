import AppKit
import SwiftUI
import UniformTypeIdentifiers

struct InstalledBuild: Codable, Identifiable, Hashable {
    let path: String
    let version: String
    let edition: String
    var id: String { path }
}
struct TransitionSnapshot: Decodable, Identifiable, Hashable {
    struct Build: Decodable, Hashable { let version: String?; let build: String?; let signing: String? }
    let name: String
    let reason: String?
    let created: Double?
    let from: Build?
    let files: Int
    var id: String { name }
    /// the build whose state this snapshot holds
    var title: String {
        guard let from, let version = from.version else { return "the previous build" }
        return version + (from.build.map { " build " + $0 } ?? "")
    }
    var date: Date { Date(timeIntervalSince1970: created ?? 0) }
}
struct CatalogueBuild: Codable, Identifiable {
    let version: String
    var id: String { version }
}
/// the community index's builds (catalogue --details): when it was fetched, and whether the saved copy stands in
private struct CatalogueStatus: Decodable {
    let builds: [CatalogueBuild]
    let fetchedAt: Double?
    let stale: Bool
}
/// After Builds installs a newer build of the edition the profile plays: ask before moving the profile to it.
struct BuildSwitchOffer: Identifiable {
    let profileID: String
    let profileName: String
    let build: InstalledBuild
    let current: String
    /// Latest found nothing newer: Microsoft still offers this build, which was already installed
    let alreadyLatest: Bool
    var id: String { profileID + ":" + build.path }
    var message: String {
        (alreadyLatest ? "Microsoft is still offering Minecraft \(build.version) to this account, and it was already installed. " : "")
            + "\(profileName) still uses \(current). Worlds and settings stay with the profile."
    }
}
struct DeletedBuild: Decodable {
    let path: String
    let version: String
    let edition: String
    let freedBytes: Int64
}
private struct InstalledBuildResult: Decodable {
    let type: String
    let build: InstalledBuild
}
private struct AlreadyLatestResult: Decodable {
    let type: String
    let version: String
}
struct VideoSettings: Codable {
    let available: Bool
    var vsync: Bool?
    var fps: Int?
    var path: String?
}
struct GameProfile: Codable, Identifiable {
    let id: String
    let name: String
    let prefixes: [String: String]
    let managed: Bool
}
struct RemovedProfile: Codable, Identifiable {
    let id: String
    let name: String
}
struct ProfileInventory: Decodable {
    struct Issue: Decodable { let id: String; let reason: String }
    let profiles: [GameProfile]
    let removedProfiles: [RemovedProfile]
    let issues: [Issue]
    let dataDirectory: String
}
struct SavedWorld: Codable, Identifiable {
    let id: String
    let name: String
    let path: String
    let modified: Double
    var edition: String? = nil
}
struct GameSessionStatus: Codable {
    let running: Bool
    let inGame: Bool
    let label: String
    let detail: String?
    let startedAt: Double?
    let iconPath: String?
    let inspectionAvailable: Bool?
}
struct RichGameActivity: Codable {
    let label: String
    let detail: String?
    let titleID: Int
}
struct XboxAccount: Codable {
    let linked: Bool
    let gamertag: String?
    let prepared: Bool
}
struct StoreStatus: Codable {
    let saved: Bool
    let available: Bool
    var label: String { !available ? "Store status unavailable" : saved ? "Store credentials saved" : "Store sign-in needed" }
}
struct SavedXboxAccount: Codable, Identifiable {
    let id: String
    let linked: Bool
    let gamertag: String?
    let prepared: Bool
    let store: StoreStatus
    var avatarPath: String? = nil
    /// Saved before unified sign-in (0.7.0); needs one more Microsoft sign-in.
    var needsSignIn: Bool? = nil
    var name: String { gamertag ?? "Microsoft account" }
}
struct XboxEvent: Decodable {
    let type: String
    let message: String?
    let code: String?
    let url: String?
    let expiresAt: Double?
}
struct BackendStatus: Codable {
    let installed: [InstalledBuild]
    let running: Bool
    /// The iOS edition's game is the one running (scripts/launcher_ios.py)
    var iosRunning: Bool? = nil
    /// The Dungeons and Legends games running now (launcher_dungeons.running_games), for their Stop buttons
    var dungeonsRunning: [String]? = nil
    let gameSession: GameSessionStatus
    let graphics: VideoSettings
    let graphicsByEdition: [String: VideoSettings]
    let graphicsBackend: String
    let graphicsBackends: [GraphicsBackend]
    let highDPI: Bool?
    /// Blockintosh Intel (x86_64, for Intel Macs): Blockintosh Wine Intel with DXVK and VKD3D-Proton, no FEX
    var intelBuild: Bool? = nil
    var metal3Fallback: Bool? = nil
    var fexMetalFXScale: String? = nil
    var fexRayTracing: Bool? = nil
    var uwpAvailable: Bool? = nil
    var uwpExperimental: Bool? = nil
    /// The ARM64X Windows 10 Edition DLLs are present, so those builds run on FEX with Mullion too.
    var uwpFEXAvailable: Bool? = nil
    var fexDLSS: Bool? = nil
    var fexDLSSQuality: String? = nil
    var fexMetalFXSharpness: String? = nil
    var mullionDLSSQuality: String? = nil
    var mullionMetalFXSharpness: String? = nil
    var mullionMetalFXScale: String? = nil
    var mullionRayTracing: Bool? = nil
    var mullionDLSS: Bool? = nil
    var gptkDLSS: Bool? = nil
    var gptkDLSSQuality: String? = nil
    var gptkMetalFXScale: String? = nil
    var gptkMetalFXSharpness: String? = nil
    var gptk4RayTracing: Bool? = nil
    var gptk3RayTracing: Bool? = nil
    var treatmentCacheWorkaround: [String: Bool]? = nil
    var treatmentCacheBackupsPath: String? = nil
    let runtimeCompatibilityRetry: Bool
    let xboxPresence: Bool
    var xboxAchievements: Bool? = nil
    let xodusAvailable: Bool
    let profiles: [GameProfile]
    let removedProfiles: [RemovedProfile]
    let selectedProfile: String
    let contentPath: String?
    var launchLogsPath: String? = nil
    let skinPath: String?
    let worlds: [SavedWorld]
    let worldActivity: [WorldSaveDay]
    let packs: [InstalledPack]
    let xbox: XboxAccount
    let accounts: [SavedXboxAccount]
    let selectedAccount: String?
    let effectiveAccount: String?
    let profileAccount: String
    let store: StoreStatus
}

struct GraphicsBackend: Codable, Identifiable {
    let id: String
    let available: Bool
    let experimental: Bool
    let description: String
}
struct XboxFriend: Decodable, Identifiable {
    let id: String
    let name: String
    let bedrock: Bool
    let away: Bool
    let online: Bool?
    var isOnline: Bool { online ?? true }
    let presence: String
    let avatarURL: String?
    let joinable: Bool
}
struct FriendsStatus: Decodable {
    let accountID: String?
    let state: String
    let friends: [XboxFriend]
    let message: String
    let total: Int
    let selfState: String?
    let selfActivity: RichGameActivity?
}
struct LaunchCheck: Decodable {
    let ready: Bool
    let store: StoreStatus
    let effectiveAccount: String?
    let storeScope: String
    let accountName: String?
}
struct RuntimeCheck: Decodable { let ready: Bool }
struct StoreLaunchPrompt {
    let profileID: String
    let scope: String
    let accountName: String?
    var message: String {
        if let accountName {
            return "Xbox account \(accountName) is selected, but this profile still needs Microsoft Store access. Sign in to the Store with the account that owns Minecraft, then press Play again."
        }
        return "This profile needs Microsoft Store access to verify its Minecraft license, including for Offline play. Sign in with the account that owns Minecraft, then press Play again."
    }
}

@MainActor
final class LauncherModel: ObservableObject {
    let notificationInbox = NotificationInbox()
    let discordPresence = DiscordPresence()
    private let launcherStartedAt = Date().timeIntervalSince1970
    private var discordGameStartedAt: Double?
    private var discordLaunching = false
    private var discordInstalling = false
    private var discordEditor = false
    var discordPage = "Play" { didSet { updateDiscordPresence() } }
    /// The sidebar's game (LauncherGame), for launcher activity
    var discordGame = LauncherGame.bedrock.rawValue { didSet { if discordGame != oldValue { updateDiscordPresence() } } }
    /// When each Dungeons or Legends game was first seen running, for Discord's elapsed time
    private var discordDungeonsStartedAt: [String: Double] = [:]
    /// The activity Discord shows (game and phase) and when it began: a stable start for one with no game clock
    private var discordActivity = ""
    private var discordActivityStartedAt = Date().timeIntervalSince1970
    private var discordJavaChecked = false
    private var discordJavaRefreshed = Date.distantPast
    private let preview: Bool
    @Published var workspace: String
    @Published private(set) var runtimeCompatibilityRetry = false
    @Published private(set) var xboxPresence = true
    @Published private(set) var xboxAchievements = false
    @Published private(set) var friends: [XboxFriend] = []
    @Published private(set) var totalFriends = 0
    @Published private(set) var xboxPresenceState: String?
    @Published private(set) var friendsState = "offline"
    @Published private(set) var friendsMessage = "Select a signed-in Xbox account to see friends."
    private var friendsContext = ""
    private var friendsLoading = false
    private var friendsUpdated = Date.distantPast
    @Published var installed: [InstalledBuild] = []
    @Published var catalogue: [CatalogueBuild] = []
    @Published var versionPickerPresented = false
    private var versionChangeContext: (profile: String, previousPath: String, edition: String)?
    private var versionChangeBuild: InstalledBuild?
    /// Builds' own install (not a profile update): the profile to offer the new build to, and what the backend reported
    private var buildInstallProfile: String?
    private var buildInstallResult: InstalledBuild?
    private var buildInstallAlreadyLatest: String?
    @Published var buildSwitchOffer: BuildSwitchOffer?
    @Published var catalogueFetchedAt: Date?
    @Published var catalogueStale = false
    private var catalogueLoaded: (edition: String, at: Date)?
    @Published var selectedPath = "" {
        didSet {
            if !preview && !directLaunch {
                LauncherPreferences.saveBuildPath(selectedPath, for: selectedProfileID)
            }
            loadSelectedVideoSettings()
        }
    }
    private var graphicsByEdition: [String: VideoSettings] = [:]
    @Published private(set) var treatmentCacheWorkaround: [String: Bool] = [:]
    @Published private(set) var treatmentCacheBackupsPath: String?
    var treatmentCacheEdition: String { selectedBuild?.edition ?? "release" }
    var treatmentCacheEditionName: String { treatmentCacheEdition == "preview" ? "Preview" : "Release" }
    var treatmentCacheWorkaroundEnabled: Bool { treatmentCacheWorkaround[treatmentCacheEdition] ?? false }
    @Published var profiles: [GameProfile] = []
    @Published var removedProfiles: [RemovedProfile] = []
    @Published var worlds: [SavedWorld] = []
    @Published var worldActivity: [WorldSaveDay] = []
    @Published var installedPacks: [InstalledPack] = []
    private var contentLoading = false
    private var statusLoading = false
    private var lastProfileDiscoveryMessage = ""
    @Published var contentPath: String?
    @Published var launchLogsPath: String?
    @Published var skinPath: String?
    private var picturesLoading = false
    private var attemptedPictures = Set<String>()
    var playerImagePath: String? {
        if let skinPath, LauncherImages.load(skinPath, skin: true) != nil { return skinPath }
        return accounts.first { $0.id == effectiveAccountID }?.avatarPath
    }
    var showingSkin: Bool { skinPath != nil && playerImagePath == skinPath }
    @Published var selectedProfileID: String {
        didSet {
            graphicsByEdition = [:]
            treatmentCacheWorkaround = [:]
            treatmentCacheBackupsPath = nil
            videoAvailable = false
            if !preview && !directLaunch {
                UserDefaults.standard.set(selectedProfileID, forKey: "profile")
                selectedPath = LauncherPreferences.buildPath(for: selectedProfileID, fallback: selectedPath)
            }
        }
    }
    @Published var xbox = XboxAccount(linked: false, gamertag: nil, prepared: false)
    @Published var accounts: [SavedXboxAccount] = []
    @Published var globalAccountID = "offline"
    @Published var profileAccountChoice = "inherit"
    @Published var effectiveAccountID: String?
    @Published var store = StoreStatus(saved: false, available: false)
    @Published var unifiedSignInEnabled: Bool {
        didSet {
            if oldValue != unifiedSignInEnabled {
                UserDefaults.standard.set(unifiedSignInEnabled, forKey: "unifiedSignInEnabled.v1")
            }
        }
    }
    var globalAccount: SavedXboxAccount? { accounts.first { $0.id == globalAccountID } }
    var effectiveAccountName: String { effectiveAccountID == nil ? "Offline" : (accounts.first { $0.id == effectiveAccountID }?.name ?? xbox.gamertag ?? "Microsoft account") }
    @Published var xboxSigningIn = false
    @Published var xboxCode: String?
    @Published var xboxURL: String?
    @Published var xboxExpires: Date?
    @Published var xboxMessage = ""
    @Published var directLaunch = false
    @Published var onboardingPresented = false
    private var directConfiguration: [String: Any]?
    private var attemptedDirectLaunch = false
    @Published var edition = "release"
    /// The iOS edition is chosen under Install a build. It is not an `edition`: those are Windows builds, and the
    /// download, graphics and add-on code reads `edition` (IOSEdition.swift).
    @Published var iosSelected = false
    /// The running game is the iOS edition's: Play, the quit key and Stop go to its backend.
    @Published private(set) var iosRunning = false
    lazy var ios = IOSEditionModel(model: self)
    @Published var downloadVersion = "latest"
    @Published var downloadProduct = "standard"
    @Published var customDownloadProductID = ""
    @Published var downloadConnections = 8
    @Published var engine: String { didSet { if !preview { UserDefaults.standard.set(engine, forKey: "engine") } } }
    @Published private(set) var highDPI = false
    @Published private(set) var metal3Fallback = ProcessInfo.processInfo.operatingSystemVersion.majorVersion >= 27
    @Published private(set) var fexMetalFXScale = "off"
    @Published private(set) var fexRayTracing = false
    /// Windows 10 Edition (UWP) builds, an experiment turned on in Settings (scripts/launcher_uwp.py)
    @Published private(set) var uwpAvailable = false
    @Published private(set) var uwpExperimental = false
    @Published private(set) var uwpFEXAvailable = false
    /// Launcher state saved when a different Blockintosh build first opened this data (scripts/launcher_transition.py)
    @Published private(set) var transitionSnapshots: [TransitionSnapshot] = []
    @Published private(set) var fexDLSS = false
    // DLSS's render scale (ultra_performance, performance, balanced, quality) and MetalFX sharpening, for FEX's lane and Rosetta's Mullion
    @Published private(set) var fexDLSSQuality = "performance"
    @Published private(set) var fexMetalFXSharpness = "auto"
    @Published private(set) var mullionDLSSQuality = "performance"
    @Published private(set) var mullionMetalFXSharpness = "auto"
    // Rosetta's Mullion (backend "dxmt") keeps its own MetalFX, DLSS and ray tracing preferences, apart from FEX's
    @Published private(set) var mullionMetalFXScale = "off"
    @Published private(set) var mullionRayTracing = false
    @Published private(set) var mullionDLSS = false
    // GPTK 4 and 3: Apple's DLSS-to-MetalFX bridge with an NVIDIA identity
    @Published private(set) var gptkDLSS = false
    // the DLSS mode Apple's bridge renders at on GPTK; Quality leaves it to the game (launcher_gptk_dlss)
    @Published private(set) var gptkDLSSQuality = "quality"
    // each GPTK's own DirectX Raytracing preference (GPTK 3 on, GPTK 4 off unless chosen)
    // both GPTKs: MetalFX spatial upscaling by Blockintosh's Metal helper
    @Published private(set) var gptkMetalFXScale = "off"
    @Published private(set) var gptkMetalFXSharpness = "auto"
    @Published private(set) var gptk4RayTracing = false
    @Published private(set) var gptk3RayTracing = true
    var automaticMetalFXInput: Bool {
        (engine == Self.fexEngineID && ["fex-mullion", "fex-vkd3d"].contains(graphicsBackend) && fexMetalFXScale != "off") ||
        (engine == Self.engineID && graphicsBackend == "dxmt" && mullionMetalFXScale != "off") ||
        (gptkSelected && gptkMetalFXScale != "off")
    }
    /// GPTK 4 or 3 on Rosetta, or GPTK 4 on FEX: they share the profile's GPTK settings (launcher_metalfx)
    var gptkSelected: Bool {
        engine == Self.engineID && ["d3dmetal", "d3dmetal-gptk3"].contains(graphicsBackend) || engine == Self.fexEngineID && graphicsBackend == "fex-d3dmetal"
    }
    var gptk4Selected: Bool { gptkSelected && graphicsBackend != "d3dmetal-gptk3" }
    @Published private(set) var graphicsBackend = LauncherModel.compiledForIntel ? "intel-dxvk" : "d3dmetal"
    @Published private(set) var graphicsBackends: [GraphicsBackend] = []
    /// Blockintosh Intel.app is this code built for x86_64; its backend says so too (status intelBuild), which also
    /// covers a source checkout testing the Intel lanes (BOM_INTEL=1).
    static let compiledForIntel: Bool = {
        #if arch(x86_64)
        return true
        #else
        return false
        #endif
    }()
    @Published private(set) var intelBuild = LauncherModel.compiledForIntel
    /// The runtime the selected lane runs Minecraft on, as Settings and the session details show it
    var runtimeDescription: String {
        if intelBuild { return "Blockintosh Wine Intel 7.0 · Wine 11.20 · x86_64" }
        return engine == Self.fexEngineID ? "Blockintosh Wine 9.0 · Wine 12.0-rc1 · FEX" : "Blockintosh Wine 9.0 · Wine 12.0-rc1 · Rosetta"
    }
    /// Located Minecraft Dungeons installations, by game ID (dungeons, dungeons2; GameSlots.swift)
    @Published var dungeonsInstalls: [String: DungeonsInstall] = [:]
    /// Blockintosh's own Steam, for the games' Steam editions (GameInstallation.swift); nil until steam-status answers
    @Published var steam: SteamStatus?
    /// Opening or closing that Steam (opening can update its prefix to the selected runtime first)
    @Published var steamWorking = false
    /// Whether dungeons-status has answered once, so a Dungeons page doesn't offer DOWNLOAD before it knows
    @Published var dungeonsLoaded = false
    /// The Dungeons and Legends games running now: their Play buttons turn into Stop
    @Published private(set) var dungeonsRunning: Set<String> = [] {
        didSet {
            // as `running` does for Bedrock: an open game's launch can't be cancelled, and a closed one says so
            if let game = launchGame, dungeonsRunning.contains(game), !oldValue.contains(game) { launchPending = false; gameOpenedAt = Date() }
            for game in oldValue.subtracting(dungeonsRunning) { gameDidClose(game) }
        }
    }
    /// Each Dungeons game's installed mods, and whether the game is running (DungeonsModsPage.swift)
    @Published var dungeonsMods: [String: [InstalledDungeonsMod]] = [:]
    @Published var dungeonsGameRunning: [String: Bool] = [:]
    /// Mods in each game folder's own ~mods, which load too and stay the player's to manage
    @Published var dungeonsGameFolderMods: [String: [InstalledDungeonsMod]] = [:]
    /// Whose Nexus Mods API key is in Keychain (the key itself never leaves Keychain and the backend)
    @Published var nexusAccount: NexusAccount?
    @Published var storeLaunchPrompt: StoreLaunchPrompt?
    /// Play on GPTK with Arke on asks first (Arke renders incorrectly there): the pending launch is The Editor's when true
    // Storage/CLI ID of the runtime, matching launcher_paths.ENGINE. The former
    // name is still read so saved preferences and shortcuts keep working.
    static let engineID = "mcsoda-x64"
    static let legacyEngineID = "gamehub-x64"
    static func canonicalEngine(_ identifier: String) -> String {
        identifier == legacyEngineID ? engineID : identifier
    }
    static let fexEngineID = "metalsharp-fex"
    /// GPTK 4 and the FEX runtime need macOS 27 (release.json; launcher_requirements.py refuses them before it too).
    /// BOM_MACOS_MAJOR stands in for the Mac's version in development builds, to check the page an older one shows.
    static let runsMacOS27: Bool = {
        let version = LauncherRelease.isPackaged ? nil : ProcessInfo.processInfo.environment["BOM_MACOS_MAJOR"].flatMap(Int.init)
        return (version ?? ProcessInfo.processInfo.operatingSystemVersion.majorVersion) >= 27
    }()
    /// The runtime a new player starts on: FEX from macOS 28, Rosetta before it (scripts/launcher_defaults.py).
    static var defaultEngine: String {
        !compiledForIntel && ProcessInfo.processInfo.operatingSystemVersion.majorVersion >= 28 ? fexEngineID : engineID
    }
    var supportedRuntime: Bool { engine == Self.engineID || engine == Self.fexEngineID }
    @Published var metalHUD: Bool { didSet { if !preview { UserDefaults.standard.set(metalHUD, forKey: "metalHUD") } } }
    // Wine debug channels for the next launch. Every launch already writes a
    // log; this only decides how much detail goes into it.
    static let verboseDebugChannels = "-all,err+all,warn+seh,+loaddll"
    @Published var verboseLogging: Bool { didSet { if !preview { UserDefaults.standard.set(verboseLogging, forKey: "verboseLogging") } } }
    @Published var latencyTrace: Bool { didSet { if !preview { UserDefaults.standard.set(latencyTrace, forKey: "latencyTrace") } } }
    @Published var tripleBuffering: Bool { didSet { if !preview { UserDefaults.standard.set(tripleBuffering, forKey: "tripleBuffering") } } }
    /// Caps a game at 30 FPS while the player is tabbed out (libBlockintoshMetal and BlockintoshFramePacing.mm)
    @Published var backgroundFrameCap: Bool { didSet { if !preview { UserDefaults.standard.set(backgroundFrameCap, forKey: "backgroundFrameCap") } } }
    /// The background cap's frames a second, 15 to 60
    @Published var backgroundFPS: Int { didSet { if !preview { UserDefaults.standard.set(backgroundFPS, forKey: "backgroundFPS") } } }
    @Published var advancedFreezeDiagnostics: Bool { didSet { if !preview { UserDefaults.standard.set(advancedFreezeDiagnostics, forKey: "advancedFreezeDiagnostics") } } }
    @Published var diagnosticTestID = "Luki-A"
    @Published var diagnosticRenderDistance = "8"
    struct DiagnosticReply: Decodable { let message: String?; let path: String? }
    @Published var running = false {
        didSet {
            if running && !oldValue { discordGameStartedAt = discordGameStartedAt ?? Date().timeIntervalSince1970 }
            if !running && oldValue { discordGameStartedAt = nil }
            if running != oldValue { LauncherQuitHotKey.shared.setActive(running) { [weak self] in self?.quitGame() } }
            // The game is open, so its launch is no longer one to cancel. The launch process outlives the game (it
            // releases the RAM disk): Play shows CLOSING until it ends (LauncherSession.swift), not Cancel.
            if running && !oldValue { launchPending = false; gameOpenedAt = Date() }
            if !running && oldValue { gameDidClose(nil) }
        }
    }
    /// When the running game was first seen, so a quit can be told from a blip in the status poll
    var gameOpenedAt: Date?

    /// Cmd+Opt+Q while Minecraft runs: stop this profile's Wine session at once, the game and any zombie with it
    func quitGame() {
        if iosRunning { ios.stop(); return }
        appendLog("Quitting Minecraft (Cmd+Opt+Q)…\n")
        Task {
            do { _ = try await backendOutput(["stop-game"]) } catch { self.error = "Could not quit Minecraft: \(error.localizedDescription)" }
            await refreshAfterStop()
        }
    }
    /// The Stop button on a Dungeons or Legends page: every Wine process of the game's prefixes, as its Cmd+Opt+Q
    func stopDungeons(_ game: LauncherGame) {
        guard dungeonsRunning.contains(game.rawValue) else { return }
        appendLog("Stopping " + game.accessibilityName + "…\n")
        Task {
            do { _ = try await backendOutput(["dungeons-stop", "--game", game.rawValue]) }
            catch { self.error = "Could not stop " + game.accessibilityName + ": " + error.localizedDescription }
            dungeonsRunning.remove(game.rawValue)
            await refreshAfterStop()
        }
    }
    /// The red Cancel on Play while the player waits on a launch. Checks still under way are dropped. Once the launch
    /// process runs it's interrupted, and what it started is stopped as Stop would (stop-game or dungeons-stop, which
    /// end the Wine session of the game's prefixes, and the launch then finishes as a quit), again until everything
    /// the launch started has exited: a step that was still preparing doesn't start the game afterwards.
    func cancelLaunch() {
        guard launchPending, busy, !running, !cancellingLaunch else { return }
        let game = launchGame
        if let game, dungeonsRunning.contains(game) { return }
        launchAttempt += 1
        launchPending = false
        guard let task = process, task.isRunning else {
            busy = false; launchGame = nil
            status = "Launch cancelled"
            appendLog("Launch cancelled.\n")
            return
        }
        cancellingLaunch = true; cancelledLaunch = task
        status = "Cancelling the launch…"
        appendLog("Cancelling the launch…\n")
        let stop = game.map { ["dungeons-stop", "--game", $0] } ?? ["stop-game"]
        Task {
            var tree = await Task.detached { LaunchProcessTree.tree([task.processIdentifier]) }.value
            task.interrupt()
            let started = Date()
            while !tree.isEmpty {
                _ = try? await backendOutput(stop)
                try? await Task.sleep(for: .seconds(1))
                let known = tree
                tree = await Task.detached { LaunchProcessTree.tree(known) }.value
                let waited = Date().timeIntervalSince(started)
                if waited > 10, task.isRunning { task.terminate() }
                if waited > 45 {
                    for pid in tree { kill(pid, SIGKILL) }
                    appendLog("The launch didn't stop by itself; it was ended.\n")
                    break
                }
            }
            cancelledLaunch = nil; cancellingLaunch = false; launchGame = nil
            busy = false
            status = "Launch cancelled"
            appendLog("Launch cancelled.\n")
            if game != nil { await refreshDungeons() }
            await refresh()
        }
    }
    @Published private(set) var gameSession: GameSessionStatus?
    @Published private var richGameActivity: RichGameActivity?
    @Published private var remoteGameStarted: Date?
    private var richActivityUpdated = Date.distantPast
    private var localWorldEnded = Date.distantPast

    private var currentRichActivity: RichGameActivity? {
        let title = selectedBuild?.edition == "preview" ? 0x717D695F : 0x35760C07
        guard running, let activity = richGameActivity, activity.titleID == title,
              Date().timeIntervalSince(richActivityUpdated) < 45, richActivityUpdated > localWorldEnded else { return nil }
        return activity
    }
    var inWorld: Bool { running && (gameSession?.inGame == true || currentRichActivity != nil) }
    var gameStatusTitle: String {
        guard inWorld else { return "Minecraft" }
        if gameSession?.label == "Singleplayer" { return "Singleplayer · IN-GAME" }
        return (currentRichActivity?.label ?? gameSession?.label ?? "Minecraft") + " · IN-GAME"
    }
    func gameStatusSubtitle(at date: Date) -> String? {
        guard inWorld else { return nil }
        let started = gameSession?.inGame == true ? gameSession?.startedAt.map(Date.init(timeIntervalSince1970:)) : remoteGameStarted
        guard let started else { return nil }
        let minutes = max(0, Int(date.timeIntervalSince(started) / 60))
        let elapsed = minutes >= 60 ? "\(minutes / 60)H \(minutes % 60)MIN" : minutes == 0 ? "<1MIN" : "\(minutes)MIN"
        let detail = currentRichActivity?.detail ?? gameSession?.detail
        return detail.map { elapsed + " · " + $0.uppercased() } ?? elapsed
    }
    @Published var busy = false {
        // advice belongs to the operation whose output it was read from
        didSet { if busy && !oldValue { seenAdvice = nil } }
    }
    /// Read from the running operation's output (appendLog), for the alert its failure raises
    private var seenAdvice: FailureAdvice?
    /// What the player can do about `error`, when the backend's output said (FailureAdvice.swift)
    @Published private(set) var errorAdvice: FailureAdvice?
    @Published private(set) var buildDownload: BuildDownloadProgress?
    @Published private(set) var gptk3Download: BuildDownloadProgress?
    /// A Minecraft Dungeons download from the Microsoft Store (GameSlots.swift): the game, and its progress
    @Published var dungeonsDownloadGame: String?
    @Published var dungeonsDownload: BuildDownloadProgress?
    private var lastDungeonsDownloadError: String?
    var gptk3Installed: Bool { graphicsBackends.contains { $0.id == "d3dmetal-gptk3" && $0.available } }
    @Published var loadingCatalogue = false
    @Published var status = "Checking installation…"
    @Published var error: String? {
        didSet {
            guard let error else { errorAdvice = nil; return }
            errorAdvice = FailureAdvice.recognise(error) ?? FailureAdvice.remembered(for: error) ?? seenAdvice
            seenAdvice = nil
        }
    }
    @Published var arkeSettingsNotice: ArkeSettingsPresentation?
    @Published var arkeSettingsMessage: String?
    @Published var arkeSettingsWarningPresented = false
    private var pendingArkeSettingsChange: (context: String, arguments: [String], label: String)?
    private var pendingArkeLaunch: (context: String, arguments: [String], label: String)?
    private var arkeLaunchContext: String { selectedProfileID + "|" + engine + "|" + selectedPath }
    /// Activity's output. It publishes on its own (only Activity watches it), so a chatty launch doesn't redraw
    /// every page several times a second (LauncherActivityLog.swift).
    let activity = LauncherActivityLog()
    var log: String {
        get { activity.text }
        set { activity.replace(newValue) }
    }
    @Published var vsync = true
    @Published var fps = 0
    @Published var videoAvailable = false
    private var process: Process?
    private var outputPipe: Pipe?
    /// A game launch the player is waiting on (Play pressed, the game not open yet): Play becomes a red Cancel.
    /// launchGame is the Dungeons game launching (nil for Bedrock); launchAttempt changes when one is cancelled, so the
    /// checks still under way drop their result.
    @Published private(set) var launchPending = false
    @Published private(set) var launchGame: String?
    @Published private(set) var cancellingLaunch = false
    /// The running operation is a game's launch (play or dungeons-play), which lasts until the game has closed
    @Published private(set) var playOperation = false
    private var launchAttempt = 0
    /// The launch process a Cancel interrupted: its exit is the cancel, not a failure
    private var cancelledLaunch: Process?
    /// Cancel for a game's Play button: Bedrock's (nil) or a Dungeons game's
    func canCancelLaunch(_ game: String?) -> Bool { launchPending && busy && !running && launchGame == game && !cancellingLaunch }
    func cancellingLaunch(_ game: String?) -> Bool { cancellingLaunch && launchGame == game }
    private var polling: Task<Void, Never>?
    var canOperate: Bool { !busy && !running && arkeSettingsNotice == nil && !arkeSettingsWarningPresented }
    var selectedBuild: InstalledBuild? { installed.first { $0.path == selectedPath } }
    var selectedProfile: GameProfile? { profiles.first { $0.id == selectedProfileID } }
    var selectedProfileName: String { selectedProfile?.name ?? (selectedProfileID == "default" ? "Default" : "Choose profile") }
    var prefix: String {
        if let path = selectedProfile?.prefixes[engine] { return path }
        let name = engine == "gamehub-fex" ? "minecraft-fex-probe-prefix" : engine == "gamehub-10" ? "minecraft-10-probe-prefix" : "minecraft-probe-prefix"
        return workspace + "/artifacts/" + name
    }

    init(preview: Bool = false) {
        self.preview = preview
        let saved = UserDefaults.standard.string(forKey: "workspace")
        let bundled = Bundle.main.url(forResource: "Workspace", withExtension: "plist")
            .flatMap { NSDictionary(contentsOf: $0) }?["Path"] as? String
        workspace = LauncherRelease.isPackaged ? LauncherRelease.backend!.path :
            ProcessInfo.processInfo.environment["BOM_ROOT"] ?? MetalFXLaunchOptions.current.developmentWorkspace(saved: saved, bundled: bundled) ?? FileManager.default.currentDirectoryPath
        let direct = Bundle.main.url(forResource: "DirectLaunch", withExtension: "plist")
            .flatMap { NSDictionary(contentsOf: $0) as? [String: Any] }
        directConfiguration = direct
        directLaunch = direct != nil
        onboardingPresented = !preview && direct == nil && !UserDefaults.standard.bool(forKey: "onboardingCompleted.v1")
        selectedProfileID = direct?["profile"] as? String ?? UserDefaults.standard.string(forKey: "profile") ?? "default"
        // A new player: nothing saved yet (every run saves the runtime). They start on this Mac's automatic defaults
        // (scripts/launcher_defaults.py): the runtime for its macOS, and the Metal HUD off.
        let newPlayer = direct == nil && UserDefaults.standard.object(forKey: "engine") == nil
        let requestedEngine = Self.canonicalEngine(direct?["engine"] as? String ?? UserDefaults.standard.string(forKey: "engine") ?? Self.defaultEngine)
        // Retain either supported runtime while recovering stale legacy preferences. Intel Macs have no FEX:
        // Blockintosh Intel runs the x86_64 engine alone. So does a Mac before macOS 27, whatever was saved there.
        engine = (direct == nil && ![Self.engineID, Self.fexEngineID].contains(requestedEngine)) ||
            ((Self.compiledForIntel || !Self.runsMacOS27) && requestedEngine == Self.fexEngineID) ? Self.engineID : requestedEngine
        unifiedSignInEnabled = UserDefaults.standard.object(forKey: "unifiedSignInEnabled.v1") as? Bool ?? LauncherRelease.hasUnifiedAuthEngine
        metalHUD = direct?["metalHUD"] as? Bool ?? UserDefaults.standard.object(forKey: "metalHUD") as? Bool ?? false
        verboseLogging = UserDefaults.standard.bool(forKey: "verboseLogging")
        latencyTrace = UserDefaults.standard.bool(forKey: "latencyTrace")
        tripleBuffering = UserDefaults.standard.bool(forKey: "tripleBuffering")
        backgroundFrameCap = UserDefaults.standard.object(forKey: "backgroundFrameCap") as? Bool ?? true
        backgroundFPS = min(max(UserDefaults.standard.object(forKey: "backgroundFPS") as? Int ?? 30, 15), 60)
        advancedFreezeDiagnostics = UserDefaults.standard.bool(forKey: "advancedFreezeDiagnostics")
        if engine == Self.fexEngineID { graphicsBackend = "fex-vkd3d" }
        let legacyBuild = UserDefaults.standard.string(forKey: "selectedBuildPath") ?? ""
        selectedPath = direct?["gamePath"] as? String ?? LauncherPreferences.buildPath(for: selectedProfileID, fallback: legacyBuild)
        guard !preview else { return }
        if direct == nil { LauncherPreferences.saveBuildPath(selectedPath, for: selectedProfileID) }
        if newPlayer { UserDefaults.standard.set(false, forKey: "metalHUD") }
        if direct == nil && UserDefaults.standard.string(forKey: "engine") != engine {
            UserDefaults.standard.set(engine, forKey: "engine")
        }
        discordPresence.onChange = { [weak self] in self?.updateDiscordPresence() }
        polling = Task { [weak self] in
            while !Task.isCancelled {
                self?.updateDiscordPresence()
                if self?.busy == true { await self?.refreshContent() }
                else { await self?.refresh() }
                if self?.running == true && self?.discordPresence.enabled == true && self?.discordPresence.shareActivity == true {
                    await self?.refreshFriends()
                }
                self?.updateDiscordPresence()
                await self?.waitForNextPoll()
            }
        }
    }

    private func python() throws -> String {
        if LauncherRelease.isPackaged {
            let path = workspace + "/python/Python.framework/Versions/Current/bin/python3"
            guard FileManager.default.isExecutableFile(atPath: path) else {
                throw NSError(domain: "Launcher", code: 1, userInfo: [NSLocalizedDescriptionKey: "The bundled Python runtime is missing. Reinstall Blockintosh."])
            }
            return path
        }
        for path in [workspace + "/artifacts/launcher-python/bin/python3", "/opt/homebrew/bin/python3", "/usr/local/bin/python3", "/usr/bin/python3"] {
            if FileManager.default.isExecutableFile(atPath: path) { return path }
        }
        throw NSError(domain: "Launcher", code: 1, userInfo: [NSLocalizedDescriptionKey: "Install Python 3 to use this development launcher."])
    }

    /// A backend process for one of the launcher's command scripts, set up like the main service's
    /// (the iOS edition's scripts/launcher_ios.py uses it: IOSEdition.swift).
    func backendProcess(script: String, _ arguments: [String]) throws -> Process {
        try command(arguments, script: script)
    }

    /// Text for Activity from a backend that isn't the main service.
    func appendActivity(_ text: String) { appendLog(text) }

    func command(_ arguments: [String], environment extra: [String: String] = [:], script: String = "launcher_service.py") throws -> Process {
        guard FileManager.default.fileExists(atPath: workspace + "/scripts/" + script) else {
            throw NSError(domain: "Launcher", code: 2, userInfo: [NSLocalizedDescriptionKey: LauncherRelease.isPackaged ? "The bundled launcher backend is missing. Reinstall Blockintosh." : "Choose the BedrockOnMacOS source folder in Settings."])
        }
        let task = Process()
        let interpreter = try python()
        task.executableURL = URL(fileURLWithPath: interpreter)
        task.arguments = ["-u", "-B", workspace + "/scripts/" + script, "--profile", selectedProfileID, "--runtime", engine] + arguments
        task.currentDirectoryURL = URL(fileURLWithPath: workspace)
        var env = ProcessInfo.processInfo.environment
        if LauncherRelease.hasUnifiedAuthEngine { env["BOM_UNIFIED_AUTH"] = "1" }
        env["BOM_SIGN_IN_MODE"] = unifiedSignInEnabled ? "unified" : "separate"
        if LauncherRelease.unifiedAuthSharesData { env["BOM_UNIFIED_AUTH_DATA"] = "shared" }
        // The backend's own python3 comes first, so the scripts it starts through `#!/usr/bin/env python3` (Xodus runs
        // wine-handoff.py that way) get the same Python, not macOS's 3.9, which lacks tomllib.
        env["PATH"] = (interpreter as NSString).deletingLastPathComponent + ":/opt/homebrew/bin:/usr/local/bin:/usr/bin:/bin:/usr/sbin:/sbin"
        env["BOM_CREDENTIAL_HELPER"] = Bundle.main.bundleURL.appendingPathComponent("Contents/MacOS/BedrockCredentials").path
        if LauncherRelease.isPackaged {
            env["PATH"] = workspace + "/python/Python.framework/Versions/Current/bin:/usr/bin:/bin:/usr/sbin:/sbin"
            env["PYTHONHOME"] = workspace + "/python/Python.framework/Versions/Current"
            env["PYTHONNOUSERSITE"] = "1"
            env["PYTHONDONTWRITEBYTECODE"] = "1"
            env["SSL_CERT_FILE"] = workspace + "/python/cert.pem"
            env.removeValue(forKey: "PYTHONPATH")
            env.removeValue(forKey: "VIRTUAL_ENV")
        } else if env["SSL_CERT_FILE"] == nil, FileManager.default.fileExists(atPath: "/etc/ssl/cert.pem") {
            // The development Python (artifacts/launcher-python, a Homebrew build) looks for Homebrew OpenSSL's
            // certificate list, which a Mac without that package lacks, and then every HTTPS connection fails
            // (Microsoft sign-in reports no connection). Packaging falls back to macOS's list too
            // (package-native-backend.py).
            env["SSL_CERT_FILE"] = "/etc/ssl/cert.pem"
        }
        // values that stay out of the arguments, such as a Nexus Mods download link's key (dungeons-mods-nxm)
        env.merge(extra) { _, new in new }
        // Every game launched from here inherits the background frame cap (0 turns it off)
        let cap = backgroundFrameCap ? String(backgroundFPS) : "0"
        env["BOM_METAL_BACKGROUND_FPS"] = cap
        env["BOM_BACKGROUND_FPS"] = cap
        // and Battery saver, the step-down when the Mac is hot, and full screen at launch
        env.merge(LauncherPowerSettings.shared.environment) { _, new in new }
        task.environment = env
        return task
    }

    func request<T: Decodable>(_ arguments: [String], as type: T.Type) async throws -> T {
        let data = try await backendOutput(arguments)
        return try JSONDecoder().decode(T.self, from: data)
    }

    private func backendOutput(_ arguments: [String]) async throws -> Data {
        let task = try command(arguments)
        return try await Task.detached {
            let pipe = Pipe(), errors = Pipe()
            task.standardOutput = pipe
            task.standardError = errors
            try task.run()
            let data = pipe.fileHandleForReading.readDataToEndOfFile()
            let errorData = errors.fileHandleForReading.readDataToEndOfFile()
            task.waitUntilExit()
            guard task.terminationStatus == 0 else {
                FailureAdvice.remember(OperationFailure.last(in: data))   // the alert's advice for this error
                throw NSError(domain: "Backend", code: Int(task.terminationStatus), userInfo: [NSLocalizedDescriptionKey: String(decoding: errorData, as: UTF8.self)])
            }
            return data
        }.value
    }

    private func discoverProfiles(for identifier: String) async throws -> Bool {
        let inventory = try await request(["profile-list"], as: ProfileInventory.self)
        guard identifier == selectedProfileID, !busy else { return false }
        profiles = inventory.profiles
        removedProfiles = inventory.removedProfiles
        guard profiles.contains(where: { $0.id == identifier }) else {
            let detail = inventory.issues.first { $0.id == identifier }?.reason
                ?? "Its metadata was not found in this data directory."
            let message = "Saved profile \(identifier) is unavailable. \(detail)\nData directory: \(inventory.dataDirectory)\nChoose an available profile in Profiles, or create/restore one. Existing files and sign-ins were left untouched."
            if lastProfileDiscoveryMessage != message { appendLog(message + "\n"); error = message }
            lastProfileDiscoveryMessage = message
            worlds = []; worldActivity = []; installedPacks = []; contentPath = nil; skinPath = nil
            xbox = XboxAccount(linked: false, gamertag: nil, prepared: false)
            accounts = []; effectiveAccountID = nil
            friends = []; totalFriends = 0; friendsContext = ""; friendsState = "offline"
            videoAvailable = false; gameSession = nil; richGameActivity = nil
            store = StoreStatus(saved: false, available: false)
            if directLaunch { attemptedDirectLaunch = true }
            status = "Choose an available profile"
            return false
        }
        lastProfileDiscoveryMessage = ""
        return true
    }

    func refresh() async {
        guard !preview, !busy, !statusLoading else { return }
        statusLoading = true
        defer { statusLoading = false }
        guard supportedRuntime else {
            let message = "This shortcut selects an unsupported runtime (\(engine)). Recreate it with the current launcher."
            if status != "Choose Bundled Wine in Settings" { appendLog(message + "\n"); error = message }
            status = "Choose Bundled Wine in Settings"
            return
        }
        let requestedProfile = selectedProfileID
        let requestedEngine = engine
        do {
            if profiles.isEmpty || selectedProfile == nil {
                guard try await discoverProfiles(for: requestedProfile) else { return }
            }
            let result = try await request(["status"], as: BackendStatus.self)
            guard requestedProfile == selectedProfileID, requestedEngine == engine, !busy else { return }
            profiles = result.profiles
            removedProfiles = result.removedProfiles
            worlds = result.worlds
            worldActivity = result.worldActivity
            installedPacks = result.packs
            xbox = result.xbox
            accounts = result.accounts
            globalAccountID = result.selectedAccount ?? "offline"
            effectiveAccountID = result.effectiveAccount
            let context = selectedProfileID + ":" + (effectiveAccountID ?? "offline")
            if context != friendsContext {
                richGameActivity = nil; remoteGameStarted = nil; richActivityUpdated = .distantPast
                friends = []; totalFriends = 0; xboxPresenceState = nil; friendsState = effectiveAccountID == nil ? "offline" : "loading"
                friendsMessage = effectiveAccountID == nil ? "Select a signed-in Xbox account to see friends." : "Loading Xbox friends…"
                friendsUpdated = .distantPast
                friendsContext = context
            }
            profileAccountChoice = result.profileAccount
            store = result.store
            contentPath = result.contentPath
            launchLogsPath = result.launchLogsPath
            skinPath = result.skinPath
            installed = result.installed
            running = result.running
            iosRunning = result.iosRunning ?? false
            dungeonsRunning = Set(result.dungeonsRunning ?? [])
            updateGameSession(result.gameSession)
            graphicsByEdition = result.graphicsByEdition
            highDPI = result.highDPI ?? false
            metal3Fallback = result.metal3Fallback ?? (ProcessInfo.processInfo.operatingSystemVersion.majorVersion >= 27)
            fexMetalFXScale = result.fexMetalFXScale ?? "off"
            fexRayTracing = result.fexRayTracing ?? false
            uwpAvailable = result.uwpAvailable ?? false
            uwpExperimental = result.uwpExperimental ?? false
            uwpFEXAvailable = result.uwpFEXAvailable ?? false
            if !uwpExperimental && !LauncherRelease.isUWPPrototype && edition == "uwp" { edition = "release" }
            fexDLSS = result.fexDLSS ?? false
            fexDLSSQuality = result.fexDLSSQuality ?? "performance"
            fexMetalFXSharpness = result.fexMetalFXSharpness ?? "auto"
            mullionDLSSQuality = result.mullionDLSSQuality ?? "performance"
            mullionMetalFXSharpness = result.mullionMetalFXSharpness ?? "auto"
            mullionMetalFXScale = result.mullionMetalFXScale ?? "off"
            mullionRayTracing = result.mullionRayTracing ?? false
            mullionDLSS = result.mullionDLSS ?? false
            gptkDLSS = result.gptkDLSS ?? false
            gptkDLSSQuality = result.gptkDLSSQuality ?? "quality"
            gptkMetalFXScale = result.gptkMetalFXScale ?? "off"
            gptkMetalFXSharpness = result.gptkMetalFXSharpness ?? "auto"
            gptk4RayTracing = result.gptk4RayTracing ?? false
            gptk3RayTracing = result.gptk3RayTracing ?? true
            treatmentCacheWorkaround = result.treatmentCacheWorkaround ?? [:]
            treatmentCacheBackupsPath = result.treatmentCacheBackupsPath
            graphicsBackend = result.graphicsBackend
            graphicsBackends = result.graphicsBackends
            intelBuild = result.intelBuild ?? Self.compiledForIntel
            if intelBuild && engine == Self.fexEngineID {
                engine = Self.engineID
                Task { await refresh() }
            }
            runtimeCompatibilityRetry = result.runtimeCompatibilityRetry
            xboxPresence = result.xboxPresence
            xboxAchievements = result.xboxAchievements ?? false
            if selectedPath.isEmpty && !directLaunch { selectedPath = installed.first?.path ?? "" }
            loadSelectedVideoSettings()
            status = running ? "Minecraft is running" : installed.isEmpty ? "Install Minecraft to begin" : "Ready to play"
            if !running && !installed.isEmpty && selectedBuild == nil { status = "Choose an installed build for this profile" }
            if directLaunch && !attemptedDirectLaunch {
                attemptedDirectLaunch = true
                guard selectedProfile != nil, selectedBuild != nil, !running else {
                    error = "The shortcut's profile or build is unavailable, or Minecraft is already running."
                    return
                }
                play()
            }
        } catch {
            // A profile may have disappeared since the last poll. Discovery
            // must still populate the chooser so the launcher can recover.
            if let available = try? await discoverProfiles(for: requestedProfile), !available { return }
            if status != "Backend unavailable" {
                appendLog("Launcher backend failed: " + error.localizedDescription + "\n")
                self.error = error.localizedDescription
            }
            status = "Backend unavailable"
        }
    }

    func refreshContent() async {
        guard !preview, supportedRuntime, !contentLoading else { return }
        let profile = selectedProfileID, runtime = engine
        contentLoading = true
        defer { contentLoading = false }
        do {
            let snapshot = try await request(["content-status"], as: ContentSnapshot.self)
            guard profile == selectedProfileID, runtime == engine else { return }
            worlds = snapshot.worlds
            worldActivity = snapshot.worldActivity
            installedPacks = snapshot.packs
            updateGameSession(snapshot.gameSession)
            if let games = snapshot.dungeonsRunning { dungeonsRunning = Set(games) }
        } catch {
            // Retain the last snapshot across a transient read failure during play.
        }
    }

    private func loadSelectedVideoSettings() {
        let settings = graphicsByEdition[selectedBuild?.edition ?? "release"]
        videoAvailable = settings?.available ?? false
        vsync = settings?.vsync ?? true
        fps = settings?.fps ?? 0
    }

    private func updateGameSession(_ next: GameSessionStatus) {
        if next.running && next.inspectionAvailable == false { running = true; return }
        if gameSession?.inGame == true && !next.inGame { localWorldEnded = Date() }
        gameSession = next
        // The Windows game's session, or the iOS edition's game (which has no Wine session)
        running = next.running || iosRunning
        if !next.running {
            richGameActivity = nil; remoteGameStarted = nil; richActivityUpdated = .distantPast
        }
    }

    func updateDiscordPresence() {
        guard !preview else { return }
        let now = Date().timeIntervalSince1970
        for game in dungeonsRunning where discordDungeonsStartedAt[game] == nil { discordDungeonsStartedAt[game] = now }
        discordDungeonsStartedAt = discordDungeonsStartedAt.filter { dungeonsRunning.contains($0.key) }
        let java = JavaEditionModel.shared
        // Java Edition's status refreshes while its pages or its Play are open. A game started before this launcher
        // opened is found once at start, then followed here until it stops.
        if (java.status == nil && !discordJavaChecked || java.running && java.operation == nil)
            && Date().timeIntervalSince(discordJavaRefreshed) >= 10 {
            discordJavaChecked = true; discordJavaRefreshed = Date()
            java.attach(self)
            Task { await java.refresh() }
        }
        let javaInstance = java.status?.running.flatMap { running in java.instances.first { $0.id == running.instance } }

        // The title Discord shows: a running game (the latest started, when several run), else one starting, else
        // one installing, else the launcher
        var running: [(game: String, started: Double)] = []
        if self.running { running.append(("bedrock", discordGameStartedAt ?? now)) }
        if let javaRunning = java.status?.running { running.append(("java", javaRunning.started.map(Double.init) ?? now)) }
        for (game, started) in discordDungeonsStartedAt { running.append((game, started)) }
        let current = running.max { $0.started < $1.started }
        let game: String, phase: String
        if let current {
            game = current.game
            phase = game == "bedrock" && inWorld ? "world" : "game"
        } else if discordLaunching {
            game = "bedrock"; phase = "launching"
        } else if java.operation == "Starting" {
            game = "java"; phase = "launching"
        } else if launchPending, let launching = launchGame {
            game = launching; phase = "launching"
        } else if discordInstalling {
            game = "bedrock"; phase = "installing"
        } else if java.operation == "Installing" {
            game = "java"; phase = "installing"
        } else if dungeonsDownload != nil, let downloading = dungeonsDownloadGame {
            game = downloading; phase = "installing"
        } else {
            game = discordGame; phase = "launcher"
        }
        let key = phase == "launcher" ? "launcher" : game + ":" + (phase == "world" ? "game" : phase)
        if key != discordActivity { discordActivity = key; discordActivityStartedAt = now }

        var snapshot: [String: Any] = ["phase": phase, "page": discordPage, "launcherStartedAt": launcherStartedAt]
        if phase == "launcher" {
            snapshot["browsing"] = discordGame
        } else {
            snapshot["game"] = game
            snapshot["gameStartedAt"] = current?.started ?? (game == "bedrock" ? discordGameStartedAt : nil) ?? discordActivityStartedAt
        }
        switch phase == "launcher" ? "" : game {
        case "":
            break
        case "bedrock":
            snapshot["editor"] = discordEditor
            // a download is of the edition chosen under Install a build, not the selected build's
            snapshot["edition"] = phase == "installing" ? edition : selectedBuild?.edition ?? "release"
            snapshot["version"] = phase == "installing" ? "" : selectedBuild?.version ?? ""
            if inWorld {
                snapshot["label"] = gameSession?.label == "Singleplayer" ? "Singleplayer" : currentRichActivity?.label ?? gameSession?.label
                snapshot["detail"] = currentRichActivity?.detail ?? gameSession?.detail
                snapshot["startedAt"] = gameSession?.inGame == true ? gameSession?.startedAt : remoteGameStarted?.timeIntervalSince1970
            }
        case "java":
            if let instance = javaInstance ?? java.selectedInstance {
                snapshot["version"] = instance.game
                snapshot["loader"] = instance.loader
                snapshot["loaderVersion"] = instance.loaderVersion ?? ""
                snapshot["installation"] = instance.name
                if let modpack = instance.modpack { snapshot["modpack"] = modpack.title }
            }
        default:
            let mods = (dungeonsMods[game] ?? []) + (dungeonsGameFolderMods[game] ?? [])
            snapshot["mods"] = mods.filter { $0.problem == nil }.count
        }
        discordPresence.update(snapshot) { try command(["discord-presence"]) }
    }

    func searchMods(query: String, kind: String, sort: Int, page: Int) async throws -> ModSearchResult {
        try await request(["mods-search", "--query", query, "--type", kind, "--sort", String(sort), "--page", String(page)], as: ModSearchResult.self)
    }

    func news(edition: String, version: String? = nil, force: Bool = false) async throws -> LauncherNews {
        // Windows 10 Edition builds show the changelog for their own version.
        let versionArguments = edition == "uwp" ? ["--version", version ?? ""] : []
        return try await request(["news", "--edition", edition] + versionArguments + (force ? ["--force"] : []), as: LauncherNews.self)
    }

    func modFiles(project: Int, page: Int) async throws -> ModFilesResult {
        try await request(["mods-files", "--project", String(project), "--page", String(page)], as: ModFilesResult.self)
    }

    func modDetail(project: Int) async throws -> ModDetail {
        try await request(["mods-detail", "--project", String(project)], as: ModDetail.self)
    }

    func installMod(project: Int, file: Int, page: Int) {
        guard canOperate else { return }
        run(["mods-install", "--project", String(project), "--file", String(file), "--page", String(page),
             "--edition", selectedBuild?.edition ?? "release"], label: "Installing CurseForge content")
    }

    func refreshFriends(force: Bool = false) async {
        guard !preview, !friendsLoading, supportedRuntime else { return }
        let profile = selectedProfileID, account = effectiveAccountID
        guard account != nil else {
            richGameActivity = nil; remoteGameStarted = nil; richActivityUpdated = .distantPast
            friends = []; totalFriends = 0; xboxPresenceState = nil; friendsState = "offline"
            friendsMessage = "Select a signed-in Xbox account to see friends."
            return
        }
        guard force || Date().timeIntervalSince(friendsUpdated) >= 30 else { return }
        friendsLoading = true
        if friends.isEmpty { friendsState = "loading" }
        defer { friendsLoading = false }
        do {
            let result = try await request(["friends"], as: FriendsStatus.self)
            guard profile == selectedProfileID, account == effectiveAccountID, result.accountID == account else { return }
            friends = result.friends; totalFriends = result.total; friendsState = result.state; friendsMessage = result.message
            xboxPresenceState = result.selfState
            if running, let activity = result.selfActivity {
                if richGameActivity?.label != activity.label || richGameActivity?.titleID != activity.titleID {
                    remoteGameStarted = Date()
                }
                richGameActivity = activity; richActivityUpdated = Date()
            } else {
                richGameActivity = nil; remoteGameStarted = nil; richActivityUpdated = .distantPast
            }
            friendsUpdated = Date()
            updateDiscordPresence()
        } catch {
            guard profile == selectedProfileID, account == effectiveAccountID else { return }
            friends = []; totalFriends = 0; xboxPresenceState = nil; friendsState = "unavailable"
            richGameActivity = nil; remoteGameStarted = nil; richActivityUpdated = .distantPast
            friendsMessage = "Xbox friends could not be loaded. Retrying automatically."
            friendsUpdated = Date()
        }
    }

    func watchNotifications() async {
        let account = effectiveAccountID
        notificationInbox.selectAccount(account, workspace: workspace)
        guard !preview, let account else { return }
        guard supportedRuntime else {
            notificationInbox.unavailable("Select Bundled Wine in Settings to receive notifications.")
            return
        }
        do {
            let worker = try command(["social-watch", "--account", account, "--edition", selectedBuild?.edition ?? "release"])
            await notificationInbox.watch(worker, account: account) { [weak self] in
                Task { await self?.refreshFriends(force: true) }
            }
        } catch {
            notificationInbox.unavailable("Xbox notifications could not start. Check the launcher setup.")
        }
    }

    func refreshAccountPictures(force: Bool = false, accountID: String? = nil) async {
        guard !preview, !picturesLoading else { return }
        let pending = accounts.filter { account in
            account.linked && (accountID == nil || account.id == accountID) &&
                (force || (account.avatarPath == nil && !attemptedPictures.contains(account.id)))
        }
        guard !pending.isEmpty else { return }
        picturesLoading = true
        defer { picturesLoading = false }
        for account in pending {
            attemptedPictures.insert(account.id)
            var arguments = ["account-picture", "--account", account.id]
            if force { arguments.append("--force") }
            struct PictureResult: Decodable { let available: Bool }
            // Pictures are optional. No Keychain access, credential refresh, or
            // user-facing alert is triggered by a missing/expired cached token.
            let result = try? await request(arguments, as: PictureResult.self)
            if force { xboxMessage = result?.available == true ? "Xbox gamerpic refreshed." : "Gamerpic unavailable. Refresh Xbox sign-in and try again." }
        }
        await refresh()
    }

    func refreshCatalogue() {
        guard !loadingCatalogue else { return }
        loadingCatalogue = true
        let channel = edition
        Task {
            defer { loadingCatalogue = false }
            do {
                let result = try await request(["catalogue", "--edition", channel, "--details"], as: CatalogueStatus.self)
                if channel == edition {
                    catalogue = result.builds
                    catalogueFetchedAt = result.fetchedAt.map { Date(timeIntervalSince1970: $0) }
                    catalogueStale = result.stale
                    catalogueLoaded = (channel, Date())
                }
            } catch { self.error = error.localizedDescription }
        }
    }

    /// The Builds page and app activation: a new release reaches the community index hours after it ships, so a list
    /// loaded at launch goes out of date while the launcher stays open.
    func refreshCatalogueIfOld() {
        if catalogue.isEmpty || catalogueLoaded?.edition != edition
            || Date().timeIntervalSince(catalogueLoaded?.at ?? .distantPast) >= 600 { refreshCatalogue() }
    }

    func versions(for edition: String) async throws -> [CatalogueBuild] {
        try await request(["catalogue", "--edition", edition], as: [CatalogueBuild].self)
    }

    func run(_ arguments: [String], label: String, environment: [String: String] = [:]) {
        guard !busy else { return }
        launchPending = ["play", "dungeons-play"].contains(arguments.first ?? "")
        launchGame = arguments.first == "dungeons-play"
            ? arguments.firstIndex(of: "--game").flatMap { arguments.indices.contains($0 + 1) ? arguments[$0 + 1] : nil } : nil
        let attempt = launchAttempt
        guard ["play", "setup", "repair", "download"].contains(arguments.first ?? "") else {
            runOperation(arguments, label: label, environment: environment)
            return
        }
        busy = true; status = "Checking runtime requirements…"
        Task {
            do {
                let backendIndex = arguments.firstIndex(of: "--graphics-backend")
                let backend = backendIndex.flatMap { arguments.indices.contains($0 + 1) ? arguments[$0 + 1] : nil } ?? graphicsBackend
                let check = try await request(["runtime-check", "--graphics-backend", backend], as: RuntimeCheck.self)
                guard attempt == launchAttempt else { return }   // cancelled
                guard check.ready else { throw NSError(domain: "Runtime", code: 1, userInfo: [NSLocalizedDescriptionKey: "Runtime requirements are not ready."]) }
                busy = false
                runOperation(arguments, label: label)
            } catch {
                guard attempt == launchAttempt else { return }
                busy = false; launchPending = false; status = "Runtime requirements not met"
                versionChangeContext = nil; versionChangeBuild = nil
                self.error = error.localizedDescription
                appendLog(error.localizedDescription + "\n")
            }
        }
    }

    private func runOperation(_ arguments: [String], label: String, environment: [String: String] = [:]) {
        guard !busy else { return }
        do {
            let task = try command(arguments, environment: environment)
            let pipe = Pipe()
            outputPipe = pipe
            task.standardOutput = pipe
            task.standardError = pipe
            busy = true
            status = label
            playOperation = ["play", "dungeons-play"].contains(arguments.first ?? "")
            if arguments.first == "play" {
                discordLaunching = true
                discordEditor = arguments.contains("--editor")
                discordGameStartedAt = Date().timeIntervalSince1970
            }
            discordInstalling = arguments.first == "download"
            updateDiscordPresence()
            log += "\n› " + label + "\n"
            if arguments.first == "download" {
                buildDownload = .preparing
                appendLog("Preparing Minecraft download…\n")
                process = task
                try task.run()
                readBuildDownload(task, pipe: pipe)
                return
            }
            if arguments.first == "dungeons-download" {
                dungeonsDownload = .preparing
                dungeonsDownloadGame = arguments.firstIndex(of: "--game").flatMap { arguments.indices.contains($0 + 1) ? arguments[$0 + 1] : nil }
                process = task
                try task.run()
                readDungeonsDownload(task, pipe: pipe, label: label)
                return
            }
            if arguments.first == "install-gptk3" {
                gptk3Download = .preparing
                process = task
                try task.run()
                readGPTK3Download(task, pipe: pipe)
                return
            }
            let activityOutput = LauncherLogBuffer()
            let failures = OperationFailureCapture()
            pipe.fileHandleForReading.readabilityHandler = { [weak self] handle in
                let data = handle.availableData
                guard !data.isEmpty else { handle.readabilityHandler = nil; return }
                failures.append(data)
                guard activityOutput.append(data) else { return }
                Task { @MainActor in
                    try? await Task.sleep(for: .milliseconds(100))
                    self?.appendLog(activityOutput.take())
                }
            }
            task.terminationHandler = { [weak self] completed in
                Task { @MainActor in
                    guard let self else { return }
                    self.process = nil
                    self.launchPending = false
                    self.playOperation = false
                    self.discordLaunching = false
                    self.discordInstalling = false
                    self.discordEditor = false
                    if !self.running { self.discordGameStartedAt = nil }
                    // a cancelled launch: the Cancel finishes up (what the launch left running) and says so
                    if self.cancelledLaunch === completed { self.updateDiscordPresence(); return }
                    self.busy = false
                    self.status = completed.terminationStatus == 0 ? "Completed" : "Operation failed (exit \(completed.terminationStatus))"
                    if completed.terminationStatus != 0 {
                        // why, in the backend's words (its failure line), once the reader has the last of the output
                        try? await Task.sleep(for: .milliseconds(200))
                        self.error = failures.message(status: completed.terminationStatus)
                    }
                    await self.refresh()
                    self.updateDiscordPresence()
                }
            }
            process = task
            try task.run()
        } catch {
            busy = false; launchPending = false; playOperation = false
            versionChangeContext = nil; versionChangeBuild = nil
            buildDownload = nil
            gptk3Download = nil
            dungeonsDownload = nil; dungeonsDownloadGame = nil
            process = nil
            discordLaunching = false
            discordInstalling = false
            if !running { discordGameStartedAt = nil }
            updateDiscordPresence()
            self.error = error.localizedDescription
        }
    }

    private func readGPTK3Download(_ task: Process, pipe: Pipe) {
        Task {
            await Task.detached {
                var output = BuildDownloadOutput()
                while true {
                    let data = pipe.fileHandleForReading.availableData
                    for (event, text) in output.append(data, final: data.isEmpty) {
                        await self.receiveGPTK3Download(event, text: text)
                    }
                    if data.isEmpty { break }
                }
                task.waitUntilExit()
            }.value
            process = nil; outputPipe = nil; busy = false; gptk3Download = nil
            let succeeded = task.terminationStatus == 0
            status = succeeded ? "GPTK 3 ready for this profile" : "GPTK 3 installation failed"
            if !succeeded { error = "GPTK 3 could not be installed. See Activity for details, then retry in Settings." }
            await refresh()
        }
    }

    private func readDungeonsDownload(_ task: Process, pipe: Pipe, label: String) {
        Task {
            await Task.detached {
                var output = BuildDownloadOutput()
                while true {
                    let data = pipe.fileHandleForReading.availableData
                    for (event, text) in output.append(data, final: data.isEmpty) {
                        await self.receiveDungeonsDownload(event, text: text)
                    }
                    if data.isEmpty { break }
                }
                task.waitUntilExit()
            }.value
            process = nil; outputPipe = nil; busy = false
            dungeonsDownload = nil; dungeonsDownloadGame = nil
            let succeeded = task.terminationStatus == 0
            status = succeeded ? "Completed" : "Download failed"
            if !succeeded {
                appendLog("Download failed. See the output above for details.\n")
                error = lastDungeonsDownloadError ?? "The download failed. See Activity for details. Choose Download again to resume."
            }
            lastDungeonsDownloadError = nil
            await refreshDungeons()
            await refresh()
        }
    }

    private func receiveDungeonsDownload(_ event: BuildDownloadProgress?, text: String) {
        if let event {
            let changed = dungeonsDownload?.phase != event.phase
            dungeonsDownload = event
            status = event.phase == "downloading" ? event.title.capitalized : event.phase == "verifying" ? "Checking the download…" : "Contacting Microsoft Store…"
            if changed && event.phase != "downloading" { appendLog(status + "\n") }
        } else {
            // the backend's own reason, shown in the alert rather than a generic one
            struct Failure: Decodable { let type: String; let message: String }
            if let failure = try? JSONDecoder().decode(Failure.self, from: Data(text.utf8)), failure.type == "download-error" {
                lastDungeonsDownloadError = failure.message
            } else if !text.hasPrefix("Minecraft download: ") {
                appendLog(text)
            }
        }
    }

    private func receiveGPTK3Download(_ event: BuildDownloadProgress?, text: String) {
        if let event {
            let changed = gptk3Download?.phase != event.phase
            gptk3Download = event
            status = event.phase == "downloading" ? "Downloading GPTK 3…" : event.phase == "verifying" ? "Verifying GPTK 3…" : "Preparing GPTK 3…"
            if changed { appendLog(status + "\n") }
        } else { appendLog(text) }
    }

    private func readBuildDownload(_ task: Process, pipe: Pipe) {
        let failures = OperationFailureCapture()
        Task {
            // Read off the main actor, delivering records in order. EOF is drained
            // before resetting state so late progress cannot revive a finished UI.
            await Task.detached {
                var output = BuildDownloadOutput()
                while true {
                    let data = pipe.fileHandleForReading.availableData
                    failures.append(data)
                    let records = output.append(data, final: data.isEmpty)
                    for (event, text) in records {
                        await self.receiveBuildDownload(event, text: text)
                    }
                    if data.isEmpty { break }
                }
                task.waitUntilExit()
            }.value
            let runtimeFailed = buildDownload?.phase == "runtime"
            let changingContext = versionChangeContext
            let changedBuild = versionChangeBuild
            versionChangeContext = nil; versionChangeBuild = nil
            process = nil; outputPipe = nil; busy = false
            buildDownload = nil; discordInstalling = false
            let succeeded = task.terminationStatus == 0
            let failureStatus = runtimeFailed ? "Runtime preparation failed" : "Installation failed"
            status = succeeded ? "Completed" : failureStatus
            if !succeeded {
                appendLog(failureStatus + ". See the output above for details.\n")
                // the backend's own reason, when it gave one
                if let failure = failures.reported() {
                    FailureAdvice.remember(failure)
                    error = failure.message
                } else {
                    error = runtimeFailed
                        ? "Minecraft was downloaded, but runtime preparation failed. Retry installation or use Prepare runtime in Settings. See Activity for details."
                        : "The installation failed. See Activity for details."
                }
            }
            // Commit the backend's verified result before status polling can
            // choose a fallback build or the user starts another operation.
            if succeeded, let changingContext {
                if changingContext.profile == selectedProfileID, changingContext.previousPath == selectedPath,
                   canOperate, let changedBuild, changedBuild.edition == changingContext.edition {
                    if !installed.contains(changedBuild) { installed.append(changedBuild) }
                    selectedPath = changedBuild.path
                    appendLog("Selected Minecraft \(changedBuild.version) for \(selectedProfileName). Existing profile data and settings kept.\n")
                } else {
                    error = "The build was installed, but could not be selected for this profile. Choose it in Builds."
                }
            }
            await refresh()
            if !succeeded, let changingContext, changingContext.profile == selectedProfileID,
               changingContext.previousPath.isEmpty { selectedPath = "" }
            if succeeded, changingContext?.profile == selectedProfileID, let changedBuild, selectedPath == changedBuild.path {
                status = "Minecraft \(changedBuild.version) ready for \(selectedProfileName)"
            }
            if !succeeded { status = failureStatus }
            if succeeded { offerInstalledBuild(profileUpdate: changingContext != nil) }
            buildInstallProfile = nil; buildInstallResult = nil; buildInstallAlreadyLatest = nil
            updateDiscordPresence()
        }
    }

    /// Builds installs beside what the profile uses. When the new build is newer than the profile's build of the
    /// same edition, ask whether to use it: Realms and multiplayer refuse the older one after a release.
    /// A profile update selects its build itself; it only needs telling when Latest found nothing newer.
    private func offerInstalledBuild(profileUpdate: Bool) {
        let already = buildInstallAlreadyLatest
        if !profileUpdate, let profile = buildInstallProfile, profile == selectedProfileID, let build = buildInstallResult,
           let current = selectedBuild, current.edition == build.edition, current.path != build.path,
           build.version.compare(current.version, options: .numeric) == .orderedDescending,
           installed.contains(where: { $0.path == build.path }) {
            buildSwitchOffer = BuildSwitchOffer(profileID: profile, profileName: selectedProfileName, build: build,
                                                current: current.version, alreadyLatest: already != nil)
        } else if let already {
            error = "Microsoft is still offering Minecraft \(already) to this account, and it is already installed. "
                + "A new release can take a few hours to reach every account. Try Latest from Microsoft Store again later."
        }
    }
    func acceptBuildSwitch(_ offer: BuildSwitchOffer) {
        buildSwitchOffer = nil
        guard selectedProfileID == offer.profileID, let build = installed.first(where: { $0.path == offer.build.path }) else { return }
        changeVersion(to: build)
    }

    private func receiveBuildDownload(_ event: BuildDownloadProgress?, text: String) {
        if let event {
            let phaseChanged = buildDownload?.phase != event.phase
            buildDownload = event
            status = event.title.capitalized
            if phaseChanged {
                if event.phase == "preparing" { appendLog("Preparing Minecraft download…\n") }
                if event.phase == "verifying" { appendLog("Verifying downloaded Minecraft build…\n") }
                if event.phase == "runtime" { appendLog("Preparing runtime for the selected profile…\n") }
                if event.phase == "complete" { appendLog("Minecraft installed and runtime ready.\n") }
            }
        } else if let result = try? JSONDecoder().decode(InstalledBuildResult.self, from: Data(text.utf8)), result.type == "installed-build" {
            if versionChangeContext != nil { versionChangeBuild = result.build }
            buildInstallResult = result.build
        } else if let result = try? JSONDecoder().decode(AlreadyLatestResult.self, from: Data(text.utf8)), result.type == "already-latest" {
            buildInstallAlreadyLatest = result.version
        } else {
            appendLog(text)
        }
    }

    func appendLog(_ text: String) {
        // Xbox achievement unlocks become a card over the game, not log noise.
        let text = AchievementToaster.shared.consume(text)
        // Wine took the game out of its host app: say so over the game (the line stays in the log for reports).
        GameHostNotice.shared.consume(text)
        if let advice = FailureAdvice.recognise(text) { seenAdvice = advice }
        activity.append(text)
        if text.contains("Licensed main image staged on verified RAM disk") { status = "Minecraft is running"; running = true }
    }

    func signInXbox(account: String? = nil) {
        guard canOperate else { return }
        do {
            let task = try command(account.map { ["xbox-login", "--account", $0] } ?? ["xbox-add"])
            let pipe = Pipe()
            task.standardOutput = pipe; task.standardError = pipe
            process = task; busy = true; xboxSigningIn = true
            xboxCode = nil; xboxURL = nil; xboxExpires = nil
            xboxMessage = "Contacting Microsoft for Xbox sign-in…"
            status = "Xbox sign-in"
            try task.run()
            Task {
                await Task.detached {
                    var buffer = Data()
                    while true {
                        let chunk = pipe.fileHandleForReading.availableData
                        if chunk.isEmpty { break }
                        buffer.append(chunk)
                        while let newline = buffer.firstIndex(of: 10) {
                            let line = Data(buffer[..<newline]); buffer.removeSubrange(...newline)
                            if let event = try? JSONDecoder().decode(XboxEvent.self, from: line) {
                                await self.receiveXbox(event)
                            }
                        }
                        if buffer.count > 65536 { buffer.removeAll() }
                    }
                    task.waitUntilExit()
                }.value
                self.process = nil; self.busy = false; self.xboxSigningIn = false
                self.xboxCode = nil; self.xboxURL = nil; self.xboxExpires = nil
                if task.terminationStatus != 0 && self.error == nil {
                    self.error = "Xbox sign-in could not complete. Try again."
                }
                await self.refresh()
            }
        } catch {
            process = nil; busy = false; xboxSigningIn = false
            self.error = error.localizedDescription
        }
    }
    private func receiveXbox(_ event: XboxEvent) {
        if let message = event.message { xboxMessage = message }
        if event.type == "device" {
            xboxCode = event.code; xboxURL = event.url
            xboxExpires = event.expiresAt.map { Date(timeIntervalSince1970: $0) }
        } else if event.type == "linked" || event.type == "ready" {
            xboxCode = nil; xboxURL = nil; xboxExpires = nil
        } else if event.type == "error" { error = event.message }
        // Device codes and tokens are never copied into Activity.
        if event.type != "device", let message = event.message { appendLog(message + "\n") }
    }
    func cancelXboxSignIn() { process?.interrupt(); xboxMessage = "Cancelling sign-in…" }
    func openXboxSignIn() {
        guard let address = xboxURL, let url = URL(string: address), url.scheme == "https" else { return }
        NSWorkspace.shared.open(url)
    }
    func copyXboxCode() {
        guard let code = xboxCode else { return }
        NSPasteboard.general.clearContents(); NSPasteboard.general.setString(code, forType: .string)
    }
    func removeXboxAccount(_ identifier: String) {
        guard canOperate else { return }
        run(["xbox-logout", "--account", identifier], label: "Removing saved Xbox account")
    }
    func selectAccount(_ identifier: String) {
        guard canOperate else { return }
        run(["account-select", "--account", identifier], label: "Selecting global Xbox account")
    }
    func assignAccount(_ identifier: String) {
        guard canOperate else { return }
        run(["profile-account", "--account", identifier], label: "Saving profile account")
    }
    func signInStore(profile: String) {
        guard canOperate else { return }
        run(["account-store-login", "--profile", profile], label: "Opening Microsoft Store sign-in")
    }

    func play() { launchMinecraft(editor: false) }
    /// Play, then join server (host or host:port) once Minecraft starts: Bedrock's own minecraft://connect link
    func join(server: String) { launchMinecraft(editor: false, server: server) }
    func openEditor() { launchMinecraft(editor: true) }

    /// A Quick launch shortcut's renderer, unless this Mac's macOS is too old for it: one made with FEX or GPTK 4 then
    /// plays with the profile's Rosetta renderer.
    private var shortcutBackend: String? {
        guard let backend = directConfiguration?["graphicsBackend"] as? String else { return nil }
        return Self.runsMacOS27 || backend != "d3dmetal" && !backend.hasPrefix("fex-") ? backend : nil
    }

    private func launchMinecraft(editor: Bool, server: String? = nil) {
        guard canOperate, selectedProfile != nil, !selectedPath.isEmpty else { return }
        // An iOS edition build runs natively: none of the Windows launch checks or settings apply (IOSEdition.swift).
        if let build = selectedBuild, build.edition == "ios" {
            if !editor { ios.play(build) }
            return
        }
        let profile = selectedProfileID, game = selectedPath, runtime = engine
        let metalFX = MetalFXLaunchOptions.current
        let backend = runtime == Self.fexEngineID || intelBuild ? graphicsBackend : metalFX.gptk3
            ? "d3dmetal-gptk3" : (shortcutBackend ?? graphicsBackend)
        busy = true; status = "Checking Microsoft Store sign-in…"
        launchPending = true; launchGame = nil
        let attempt = launchAttempt
        Task {
            do {
                if metalFX.enabled {
                    let help = try await backendOutput(["play", "--help"])
                    let missing = metalFX.unsupportedArguments(in: String(decoding: help, as: UTF8.self))
                    guard missing.isEmpty else {
                        throw NSError(domain: "Launcher", code: 3, userInfo: [NSLocalizedDescriptionKey:
                            "The selected source folder has an older launcher backend that does not support \(missing.joined(separator: ", ")). Update that checkout to the current MetalFX test code, or choose the updated source folder in Settings.\nSource folder: \(workspace)"])
                    }
                }
                let check = try await request(["launch-check", "--game-dir", game, "--graphics-backend", backend], as: LaunchCheck.self)
                guard attempt == launchAttempt else { return }   // cancelled
                busy = false
                guard profile == selectedProfileID, game == selectedPath, runtime == engine else { launchPending = false; return }
                store = check.store
                if !check.ready {
                    launchPending = false
                    status = "Microsoft Store sign-in required"
                    storeLaunchPrompt = StoreLaunchPrompt(profileID: profile, scope: check.storeScope, accountName: check.accountName)
                    return
                }
                var args = ["play", "--game-dir", game, "--engine", runtime, "--graphics-backend", backend]
                if runtime == Self.engineID { args += metalFX.launchArguments }
                if metalFX.enabled {
                    appendLog("MetalFX experiment: \(backend), NVIDIA identity \(metalFX.nvidiaIdentity ? "on" : "off").\nWorkspace: \(workspace)\n")
                }
                if editor { args.append("--editor") }
                else if let server { args += ["--server", server] }
                if metalHUD || metalFX.enabled { args.append("--metal-hud") }
                if runtime == Self.engineID && LauncherRelease.isDiagnostic && advancedFreezeDiagnostics { args.append("--advanced-freeze-diagnostics") }
                if verboseLogging { args.append("--debug-channels=" + Self.verboseDebugChannels) }
                if latencyTrace { args.append("--latency-trace") }
                if tripleBuffering { args.append("--triple-buffering") }
                busy = true; status = "Preparing launch settings…"
                let arke = try await request(["arke-prepare", "--game-dir", game, "--graphics-backend", backend], as: ArkePreparation.self)
                guard attempt == launchAttempt else { return }
                busy = false
                guard profile == selectedProfileID, game == selectedPath, runtime == engine else { launchPending = false; return }
                // Arke's settings were just saved: reload them, so Settings shows what this launch uses
                if !arke.changes.isEmpty { await refresh() }
                let label = editor ? "Starting The Editor" : "Starting Minecraft"
                if let notice = arke.notice {
                    launchPending = false
                    pendingArkeLaunch = (arkeLaunchContext, args, label)
                    arkeSettingsMessage = nil
                    arkeSettingsNotice = ArkeSettingsPresentation(notice: notice, profileName: selectedProfileName,
                                                                 destination: editor ? "The Editor" : "Minecraft")
                    status = "Arke settings updated"
                    return
                }
                run(args, label: label)
            } catch {
                guard attempt == launchAttempt else { return }
                busy = false; launchPending = false
                status = "Could not prepare Minecraft"
                self.error = error.localizedDescription
            }
        }
    }
    func completeArkeSetup(launch: Bool) {
        guard !busy, let presentation = arkeSettingsNotice, let pending = pendingArkeLaunch else { return }
        guard pending.context == arkeLaunchContext else {
            arkeSettingsNotice = nil; pendingArkeLaunch = nil
            return
        }
        busy = true; arkeSettingsMessage = nil
        Task {
            do {
                struct Reply: Decodable { let acknowledged: Bool }
                let reply = try await request(["arke-settings-ack", "--graphics-backend", presentation.notice.backend,
                                               "--notice", presentation.notice.id], as: Reply.self)
                guard reply.acknowledged else { throw CocoaError(.fileWriteUnknown) }
                busy = false
                arkeSettingsNotice = nil; pendingArkeLaunch = nil
                guard pending.context == arkeLaunchContext else { return }
                if launch { run(pending.arguments, label: pending.label) }
                else { status = "Ready to play" }
            } catch {
                busy = false
                if launch { arkeSettingsMessage = error.localizedDescription }
                else {
                    // The explanation can be offered again next time if its
                    // acknowledgment could not be saved; Back must still work.
                    arkeSettingsNotice = nil; pendingArkeLaunch = nil
                    status = "Ready to play"
                    appendLog("Could not save the Arke notice acknowledgment: " + error.localizedDescription + "\n")
                }
            }
        }
    }
    func signInForLaunch(_ prompt: StoreLaunchPrompt) {
        guard canOperate, selectedProfileID == prompt.profileID else { return }
        run(["login", "--expected-store-scope", prompt.scope], label: "Opening Microsoft Store sign-in")
    }
    /// Builds' install: always beside the builds already there (--side-by-side), so choosing a version, or the latest,
    /// never replaces one a profile uses
    func install() {
        guard canOperate else { return }
        buildInstallProfile = selectedProfileID; buildInstallResult = nil; buildInstallAlreadyLatest = nil
        run(downloadArguments(edition: edition, version: downloadVersion) + ["--side-by-side"],
            label: downloadVersion == "latest" ? "Installing the latest Minecraft" : "Installing Minecraft " + downloadVersion)
    }
    private func downloadArguments(edition: String, version: String) -> [String] {
        var arguments = ["download", "--edition", edition, "--version", version,
                         "--connections", String(downloadConnections), "--graphics-backend", graphicsBackend]
        if version == "latest" {
            if downloadProduct == "bundle", edition == "release" {
                arguments += ["--product-id", "9NXP44L49SHJ"]
            } else if downloadProduct == "custom" {
                arguments += ["--product-id", customDownloadProductID]
            }
        }
        return arguments
    }
    func openVersionPicker() {
        guard canOperate, selectedProfile != nil, !directLaunch else { return }
        versionPickerPresented = true
    }
    func changeVersion(to build: InstalledBuild) {
        guard canOperate, selectedProfile != nil, !directLaunch,
              installed.contains(build), build.edition == (selectedBuild?.edition ?? edition) else { return }
        selectedPath = build.path
        status = "Minecraft \(build.version) selected for \(selectedProfileName)"
        appendLog("Selected Minecraft \(build.version) for \(selectedProfileName). Existing profile data and settings kept.\n")
    }
    func installProfileVersion(_ version: String, edition targetEdition: String) {
        guard canOperate, selectedProfile != nil, !directLaunch,
              targetEdition == (selectedBuild?.edition ?? edition) else { return }
        versionChangeContext = (selectedProfileID, selectedPath, targetEdition)
        versionChangeBuild = nil
        run(downloadArguments(edition: targetEdition, version: version) + ["--side-by-side"],
            label: "Updating Minecraft for \(selectedProfileName)")
    }
    func applyVideo(vsync: Bool, fps: Int) {
        guard canOperate else { return }
        run(["graphics", "--edition", selectedBuild?.edition ?? "release", "--vsync", vsync ? "on" : "off", "--fps", String(fps)], label: "Saving video settings")
    }
    func chooseWorkspace() {
        guard canOperate else { return }
        let panel = NSOpenPanel()
        panel.canChooseDirectories = true
        panel.canChooseFiles = false
        panel.message = "Choose the BedrockOnMacOS source folder."
        if panel.runModal() == .OK, let url = panel.url {
            workspace = url.path
            UserDefaults.standard.set(workspace, forKey: "workspace")
            selectedPath = ""
            Task { await refresh() }
        }
    }
    func switchProfile(_ identifier: String) {
        guard canOperate, profiles.contains(where: { $0.id == identifier }) else { return }
        selectedProfileID = identifier
        gameSession = nil; richGameActivity = nil; remoteGameStarted = nil; richActivityUpdated = .distantPast; localWorldEnded = .distantPast
        worlds = []; worldActivity = []; installedPacks = []; contentPath = nil; skinPath = nil; videoAvailable = false
        xbox = XboxAccount(linked: false, gamertag: nil, prepared: false); xboxMessage = ""
        effectiveAccountID = nil
        store = StoreStatus(saved: false, available: false)
        status = "Checking profile…"
        Task { await refresh() }
    }
    func switchRuntime(_ requested: String) {
        let identifier = Self.canonicalEngine(requested)
        guard canOperate, [Self.engineID, Self.fexEngineID].contains(identifier), engine != identifier,
              !((intelBuild || !Self.runsMacOS27) && identifier == Self.fexEngineID) else { return }
        engine = identifier
        if identifier == Self.fexEngineID { graphicsBackend = "fex-vkd3d" }
        gameSession = nil; richGameActivity = nil; remoteGameStarted = nil; richActivityUpdated = .distantPast; localWorldEnded = .distantPast
        worlds = []; worldActivity = []; installedPacks = []; contentPath = nil; skinPath = nil; videoAvailable = false
        status = "Checking runtime…"
        Task { await refresh() }
    }
    func selectGraphicsBackend(_ identifier: String) {
        guard canOperate, supportedRuntime, identifier != "d3dmetal" || Self.runsMacOS27,
              graphicsBackends.contains(where: { $0.id == identifier && $0.available }) else { return }
        graphicsBackend = identifier
        run(["graphics-backend", "--backend", identifier], label: "Saving graphics backend")
    }
    func installMetalSharp() {
        guard canOperate else { return }
        run(["install-metalsharp"], label: "Installing Blockintosh Wine 9.0")
    }
    func installGPTK3() {
        guard canOperate, supportedRuntime else { return }
        run(["install-gptk3", "--agree-to-license"], label: "Installing GPTK 3 compatibility renderer")
    }
    /// Install GPTK 3 from an image the player downloaded themselves, for when
    /// the automatic download cannot reach the mirror.
    func installGPTK3FromImage() {
        guard canOperate, supportedRuntime else { return }
        let panel = NSOpenPanel()
        panel.canChooseDirectories = true
        panel.canChooseFiles = true
        panel.allowedContentTypes = [UTType.diskImage]
        panel.allowsOtherFileTypes = false
        panel.message = "Choose Evaluation environment for Windows games 3.0.dmg, or its mounted volume."
        guard panel.runModal() == .OK, let url = panel.url else { return }
        run(["install-gptk3", "--source", url.path], label: "Installing GPTK 3 from the selected image")
    }
    private func changeArkeSetting(_ arguments: [String], label: String) {
        guard canOperate else { return }
        let pending = (context: arkeLaunchContext, arguments: arguments, label: label)
        busy = true; status = "Checking Arke settings…"
        Task {
            do {
                struct Reply: Decodable { let required: Bool }
                let warning = try await request(["arke-settings-warning"], as: Reply.self)
                busy = false
                guard pending.context == arkeLaunchContext else { return }
                if warning.required {
                    pendingArkeSettingsChange = pending
                    arkeSettingsWarningPresented = true
                    status = "Review Arke settings change"
                } else {
                    run(pending.arguments, label: pending.label)
                }
            } catch {
                busy = false; status = "Could not check Arke settings"
                self.error = error.localizedDescription
            }
        }
    }

    func completeArkeSettingsChange(continueChange: Bool) {
        arkeSettingsWarningPresented = false
        guard let pending = pendingArkeSettingsChange else { return }
        pendingArkeSettingsChange = nil
        guard continueChange, pending.context == arkeLaunchContext else {
            status = "Ready to play"
            return
        }
        busy = true; status = "Saving Arke settings choice…"
        Task {
            do {
                struct Reply: Decodable { let required: Bool }
                let reply = try await request(["arke-settings-warning", "--acknowledge"], as: Reply.self)
                guard !reply.required else { throw CocoaError(.fileWriteUnknown) }
                busy = false
                guard pending.context == arkeLaunchContext else { return }
                run(pending.arguments, label: pending.label)
            } catch {
                busy = false; status = "Could not save Arke settings choice"
                self.error = error.localizedDescription
            }
        }
    }

    func setMetal3Fallback(_ enabled: Bool) {
        guard canOperate, supportedRuntime else { return }
        changeArkeSetting(["metal3-setting", "--enabled", enabled ? "on" : "off"], label: "Saving Metal 3 fallback")
    }
    /// lane: "fex" (FEX's Mullion and VKD3D), "mullion" (Rosetta's Mullion) or "gptk" (GPTK 4 and 3)
    func setDLSSQuality(_ quality: String, lane: String) {
        guard canOperate, ["ultra_performance", "performance", "balanced", "quality"].contains(quality) else { return }
        changeArkeSetting(["fex-dlss-quality", "--quality", quality, "--lane", lane], label: "Saving DLSS quality")
    }
    func setMetalFXSharpness(_ sharpness: String, lane: String) {
        guard canOperate, ["auto", "0", "10", "15", "25"].contains(sharpness) else { return }
        changeArkeSetting(["fex-metalfx-setting", "--sharpness", sharpness, "--lane", lane], label: "Saving MetalFX sharpening")
    }
    func setFEXMetalFXScale(_ scale: String) {
        guard canOperate, engine == Self.fexEngineID, ["off", "1.5", "1.75", "2"].contains(scale) else { return }
        changeArkeSetting(["fex-metalfx-setting", "--scale", scale], label: "Saving MetalFX scale")
    }
    func setFEXRayTracing(_ enabled: Bool) {
        guard canOperate, engine == Self.fexEngineID, ["fex-mullion", "fex-vkd3d"].contains(graphicsBackend) else { return }
        changeArkeSetting(["fex-feature-setting", "--feature", "rtx", "--enabled", enabled ? "on" : "off"], label: "Saving FEX ray tracing")
    }
    func setFEXDLSS(_ enabled: Bool) {
        guard canOperate, engine == Self.fexEngineID, ["fex-mullion", "fex-vkd3d"].contains(graphicsBackend) else { return }
        changeArkeSetting(["fex-feature-setting", "--feature", "dlss", "--enabled", enabled ? "on" : "off"], label: "Saving DLSS via MetalFX")
    }
    func setMullionMetalFXScale(_ scale: String) {
        guard canOperate, engine == Self.engineID, graphicsBackend == "dxmt", ["off", "1.5", "1.75", "2"].contains(scale) else { return }
        changeArkeSetting(["fex-metalfx-setting", "--scale", scale, "--lane", "mullion"], label: "Saving Mullion MetalFX scale")
    }
    func setMullionRayTracing(_ enabled: Bool) {
        guard canOperate, engine == Self.engineID, graphicsBackend == "dxmt" else { return }
        changeArkeSetting(["fex-feature-setting", "--feature", "rtx", "--enabled", enabled ? "on" : "off", "--lane", "mullion"], label: "Saving Mullion ray tracing")
    }
    func setMullionDLSS(_ enabled: Bool) {
        guard canOperate, engine == Self.engineID, graphicsBackend == "dxmt" else { return }
        changeArkeSetting(["fex-feature-setting", "--feature", "dlss", "--enabled", enabled ? "on" : "off", "--lane", "mullion"], label: "Saving Mullion DLSS via MetalFX")
    }
    func setGPTKMetalFXScale(_ scale: String) {
        guard canOperate, gptkSelected,
              ["off", "1.5", "1.75", "2"].contains(scale) else { return }
        changeArkeSetting(["gptk-metalfx-setting", "--scale", scale], label: "Saving GPTK MetalFX scale")
    }
    func setGPTKMetalFXSharpness(_ sharpness: String) {
        guard canOperate, gptkSelected,
              ["auto", "0", "10", "15", "25"].contains(sharpness) else { return }
        changeArkeSetting(["gptk-metalfx-setting", "--sharpness", sharpness], label: "Saving GPTK MetalFX sharpening")
    }
    func setGPTKRayTracing(_ enabled: Bool) {
        guard canOperate, gptkSelected else { return }
        changeArkeSetting(["gptk-rtx-setting", "--backend", graphicsBackend, "--enabled", enabled ? "on" : "off"],
            label: "Saving " + (gptk4Selected ? "GPTK 4" : "GPTK 3") + " ray tracing")
    }
    func setGPTKDLSS(_ enabled: Bool) {
        guard canOperate, gptkSelected else { return }
        changeArkeSetting(["gptk-dlss-setting", "--enabled", enabled ? "on" : "off"], label: "Saving GPTK DLSS via MetalFX")
    }
    func setTreatmentCacheWorkaround(_ enabled: Bool) {
        guard canOperate, supportedRuntime, selectedProfile != nil else { return }
        run(["treatment-cache-setting", "--edition", treatmentCacheEdition, "--enabled", enabled ? "on" : "off"],
            label: "Saving treatment cache workaround")
    }
    func clearTreatmentCache() {
        guard canOperate, supportedRuntime, selectedProfile != nil else { return }
        run(["clear-treatment-cache", "--edition", treatmentCacheEdition], label: "Backing up and clearing treatment caches")
    }
    func setHighDPI(_ enabled: Bool) {
        guard canOperate, supportedRuntime else { return }
        run(["display-setting", "--hidpi", enabled ? "on" : "off"], label: "Saving HiDPI display setting")
    }
    func setUWPExperimental(_ enabled: Bool) {
        guard canOperate, uwpAvailable else { return }
        if !enabled && edition == "uwp" { edition = "release"; catalogue = []; downloadVersion = "latest" }
        run(["uwp-setting", "--enabled", enabled ? "on" : "off"], label: "Saving the Windows 10 Edition option")
    }
    func loadTransitionSnapshots() {
        Task {
            if let snapshots = try? await request(["transition-list"], as: [TransitionSnapshot].self) {
                transitionSnapshots = snapshots
            }
        }
    }
    func restoreTransitionSnapshot(_ snapshot: TransitionSnapshot) {
        guard canOperate else { return }
        run(["transition-restore", "--snapshot", snapshot.name], label: "Restoring launcher state from before " + snapshot.title)
    }
    func setRuntimeCompatibility(_ enabled: Bool) {
        guard canOperate, supportedRuntime else { return }
        run(["runtime-compatibility", "--enabled", enabled ? "on" : "off"], label: "Saving app-wide compatibility option")
    }
    func setXboxAchievements(_ enabled: Bool) {
        guard canOperate, supportedRuntime else { return }
        xboxAchievements = enabled
        run(["achievements-setting", "--enabled", enabled ? "on" : "off"], label: "Saving Xbox achievements option")
    }
    func setXboxPresence(_ enabled: Bool) {
        guard canOperate, supportedRuntime else { return }
        run(["presence-setting", "--enabled", enabled ? "on" : "off"], label: "Saving Xbox presence option")
    }
    func createProfile(name: String) {
        guard canOperate else { return }
        busy = true; status = "Creating profile"
        Task {
            do {
                let profile = try await request(["profile-create", "--name", name], as: GameProfile.self)
                selectedProfileID = profile.id
                log += "\nCreated profile: " + profile.name + "\n"
            } catch { self.error = error.localizedDescription }
            busy = false
            await refresh()
        }
    }
    func renameProfile(name: String) {
        guard canOperate, selectedProfileID != "default" else { return }
        busy = true
        Task {
            do { _ = try await request(["profile-rename", "--name", name], as: GameProfile.self) }
            catch { self.error = error.localizedDescription }
            busy = false
            await refresh()
        }
    }
    func archiveProfile() {
        guard canOperate else { return }
        let panel = NSSavePanel()
        panel.allowedContentTypes = [UTType(filenameExtension: "bomprofile") ?? .zip]
        let name = (selectedProfile?.name ?? "Default").replacingOccurrences(of: "/", with: "_").replacingOccurrences(of: ":", with: "_")
        panel.nameFieldStringValue = name + ".bomprofile"
        panel.message = "Archive all runtime worlds, packs and settings. Saved sign-in credentials stay on this Mac."
        if panel.runModal() == .OK, let url = panel.url {
            run(["profile-archive", "--destination", url.path], label: "Archiving profile data")
        }
    }
    func restoreProfile() {
        guard canOperate else { return }
        let panel = NSOpenPanel()
        panel.allowedContentTypes = [UTType(filenameExtension: "bomprofile") ?? .zip]
        panel.message = "Restore Minecraft data into a new Offline profile."
        if panel.runModal() == .OK, let url = panel.url { restoreProfile(from: url) }
    }
    func restoreProfile(from url: URL) {
        selectProfileOperation(["profile-restore", "--source", url.path], label: "Restoring profile data")
    }
    private func selectProfileOperation(_ arguments: [String], label: String) {
        guard canOperate else { return }
        busy = true; status = label
        Task {
            do {
                let profile = try await request(arguments, as: GameProfile.self)
                selectedProfileID = profile.id
                log += "\n" + label + ": " + profile.name + "\n"
            } catch { self.error = error.localizedDescription }
            busy = false
            await refresh()
        }
    }
    func deleteProfile(_ archived: RemovedProfile? = nil) {
        guard canOperate, archived != nil || selectedProfile?.managed == true else { return }
        let identifier = archived?.id ?? selectedProfileID
        let name = archived?.name ?? selectedProfile?.name ?? "profile"
        let alert = NSAlert()
        alert.alertStyle = .critical
        alert.messageText = "Delete " + name + " permanently?"
        alert.informativeText = "Deletes this profile’s worlds, packs, settings, runtime data and local backups. This cannot be undone. Archives saved elsewhere, shared game builds and saved accounts are kept."
        alert.addButton(withTitle: "Delete permanently")
        alert.addButton(withTitle: "Cancel")
        if archived == nil { alert.addButton(withTitle: "Keep archive instead") }
        let response = alert.runModal()
        if response == .alertThirdButtonReturn { removeProfile(); return }
        guard response == .alertFirstButtonReturn else { return }
        busy = true; status = "Deleting profile"
        Task {
            do {
                var arguments = ["--profile", identifier, "profile-delete"]
                if archived != nil { arguments.append("--removed") }
                let deleted = try await request(arguments, as: RemovedProfile.self)
                LauncherPreferences.forgetProfile(identifier)
                log += "\nDeleted profile permanently: " + deleted.name + "\n"
                if selectedProfileID == identifier { selectedProfileID = "default" }
            } catch { self.error = error.localizedDescription }
            busy = false
            await refresh()
        }
    }
    /// Removes a shared Minecraft build from the library. Profiles keep their worlds, packs and enhancements;
    /// any profile that used this build chooses another one.
    func deleteBuild(_ build: InstalledBuild) {
        guard canOperate, installed.contains(build) else { return }
        let users = LauncherPreferences.profiles(using: build.path)
            .compactMap { id in profiles.first { $0.id == id }?.name }
        let edition = build.edition == "preview" ? "Preview" : build.edition == "ios" ? "iOS" : "Release"
        let alert = NSAlert()
        alert.alertStyle = .critical
        alert.messageText = "Delete Minecraft \(build.version) (\(edition))?"
        var detail = "Removes this build’s game files from your library. Worlds, packs, enhancements, settings and sign-ins are kept. You can install the same version again from Builds."
        if !users.isEmpty {
            detail += "\n\nUsed by: " + users.joined(separator: ", ") + ". " + (users.count == 1 ? "That profile" : "Those profiles") + " will need another build selected before playing."
        }
        alert.informativeText = detail
        alert.addButton(withTitle: "Delete build")
        alert.addButton(withTitle: "Cancel")
        guard alert.runModal() == .alertFirstButtonReturn else { return }
        busy = true; status = "Deleting Minecraft \(build.version)"
        Task {
            do {
                let deleted = try await request(["delete-build", "--game-dir", build.path], as: DeletedBuild.self)
                LauncherPreferences.forgetBuildPath(build.path)
                installed.removeAll { $0.path == build.path }
                if selectedPath == build.path { selectedPath = "" }
                let freed = ByteCountFormatter.string(fromByteCount: deleted.freedBytes, countStyle: .file)
                appendLog("Deleted Minecraft \(deleted.version) (\(edition)), freeing \(freed). Profile data was kept.\n")
                status = "Minecraft \(deleted.version) deleted"
            } catch { self.error = error.localizedDescription }
            busy = false
            await refresh()
        }
    }
    func removeProfile() {
        guard canOperate, selectedProfile?.managed == true else { return }
        let alert = NSAlert()
        alert.messageText = "Archive " + (selectedProfile?.name ?? "profile") + " on this Mac?"
        alert.informativeText = "Its data is kept in Archived profiles and can be recovered here. Saved accounts, Store sign-in and world backups are preserved."
        alert.addButton(withTitle: "Archive profile")
        alert.addButton(withTitle: "Cancel")
        guard alert.runModal() == .alertFirstButtonReturn else { return }
        busy = true; status = "Removing profile"
        Task {
            do {
                let removed = try await request(["profile-remove"], as: RemovedProfile.self)
                log += "\nRemoved profile (recoverable): " + removed.name + "\n"
                selectedProfileID = "default"
            } catch { self.error = error.localizedDescription }
            busy = false
            await refresh()
        }
    }
    func resetLauncher() {
        guard canOperate else { return }
        let alert = NSAlert()
        alert.alertStyle = .critical
        alert.messageText = "Reset Blockintosh settings?"
        alert.informativeText = "Launcher preferences, every saved Microsoft account (including sign-ins saved before 0.7.0), the Microsoft sign-in window's cookies and the prepared Wine runtime are erased, and setup starts again from the beginning. Your web browsers aren't touched. Your worlds, add-ons and world backups are kept."
        alert.addButton(withTitle: "Reset launcher")
        alert.addButton(withTitle: "Cancel")
        guard alert.runModal() == .alertFirstButtonReturn else { return }
        // Clear this app's own preferences, then let the backend clear stored
        // settings and credentials. The development source folder is not a
        // preference: losing it would leave this launcher without a backend.
        let sourceFolder = workspace
        if let domain = Bundle.main.bundleIdentifier {
            UserDefaults.standard.removePersistentDomain(forName: domain)
        }
        if LauncherRelease.isDiagnostic {
            UserDefaults.standard.set(true, forKey: LauncherPreferences.diagnosticMigration)
        }
        if !LauncherRelease.isPackaged { UserDefaults.standard.set(sourceFolder, forKey: "workspace") }
        selectedProfileID = "default"
        engine = Self.defaultEngine
        metalHUD = false
        verboseLogging = false
        latencyTrace = false
        backgroundFrameCap = true
        backgroundFPS = 30
        LauncherPowerSettings.shared.reset()
        tripleBuffering = false
        advancedFreezeDiagnostics = false
        downloadProduct = "standard"
        customDownloadProductID = ""
        downloadConnections = 8
        downloadVersion = "latest"
        selectedPath = ""
        notificationInbox.selectAccount(nil, workspace: sourceFolder)
        discordPresence.reset()
        run(["reset-launcher"], label: "Resetting launcher settings")
        // First-run setup is where a reset launcher belongs.
        onboardingPresented = true
    }
    func recoverProfile(_ profile: RemovedProfile) {
        selectProfileOperation(["profile-recover", "--id", profile.id], label: "Recovering profile")
    }
    func repairProfile() {
        guard canOperate, selectedBuild != nil else { return }
        run(["repair", "--game-dir", selectedPath, "--engine", engine], label: "Backing up data and repairing runtime")
    }
    func prepareProfile() {
        guard canOperate, selectedBuild != nil else { return }
        run(["setup", "--game-dir", selectedPath, "--engine", engine], label: "Preparing profile runtime")
    }
    func importContent() {
        guard canOperate else { return }
        let panel = NSOpenPanel()
        panel.allowsMultipleSelection = true
        panel.allowedContentTypes = ["mcworld", "mcpack", "mcaddon", "mctemplate", "mcskin", "zip"].compactMap { UTType(filenameExtension: $0) }
        panel.message = "Import into " + (selectedProfile?.name ?? "Default") + " · " + (selectedBuild?.edition == "preview" ? "Preview" : "Release") + ". Pack types are detected from their contents."
        if panel.runModal() == .OK { importFiles(panel.urls) }
    }
    func removePack(_ pack: InstalledPack) {
        guard canOperate else { return }
        run(["remove-pack", "--pack", pack.id, "--edition", pack.edition], label: "Removing " + pack.name)
    }
    func importFiles(_ urls: [URL]) {
        guard !urls.isEmpty else { return }
        guard canOperate else { error = "Close Minecraft and finish the current launcher operation before importing content."; return }
        if urls.contains(where: { $0.pathExtension.lowercased() == "bomprofile" }) {
            guard urls.count == 1 else { error = "Restore one profile archive at a time."; return }
            restoreProfile(from: urls[0])
            return
        }
        run(["import-content", "--edition", selectedBuild?.edition ?? "release", "--files"] + urls.map(\.path), label: "Importing Minecraft content")
    }
    func exportWorld(_ world: SavedWorld) {
        guard canOperate else { return }
        let panel = NSSavePanel()
        panel.allowedContentTypes = [UTType(filenameExtension: "mcworld") ?? .zip]
        let safeName = world.name.replacingOccurrences(of: "/", with: "_").replacingOccurrences(of: ":", with: "_")
        panel.nameFieldStringValue = safeName + ".mcworld"
        if panel.runModal() == .OK, let url = panel.url {
            run(["export-world", "--world", world.id, "--destination", url.path], label: "Exporting " + world.name)
        }
    }
    func backupWorld(_ world: SavedWorld) {
        guard canOperate else { return }
        run(["backup-world", "--world", world.id], label: "Backing up " + world.name)
    }
    func openBackups() {
        let path = FileManager.default.homeDirectoryForCurrentUser.path + "/Library/Application Support/BedrockOnMacOS/backups/" + selectedProfileID
        do { try FileManager.default.createDirectory(atPath: path, withIntermediateDirectories: true); reveal(path) }
        catch { self.error = error.localizedDescription }
    }
    func createShortcut() {
        guard canOperate, selectedBuild != nil else { return }
        let panel = NSSavePanel()
        panel.allowedContentTypes = [.application]
        let name = (selectedProfile?.name ?? "Default").replacingOccurrences(of: "/", with: "_").replacingOccurrences(of: ":", with: "_")
        panel.nameFieldStringValue = "Minecraft - " + name + ".app"
        panel.message = "Create an app that starts this profile and build directly."
        if panel.runModal() == .OK, let url = panel.url {
            var arguments = ["shortcut", "--destination", url.path, "--template-app", Bundle.main.bundleURL.path,
                             "--game-dir", selectedPath, "--engine", engine, "--graphics-backend", graphicsBackend]
            if metalHUD { arguments.append("--metal-hud") }
            run(arguments, label: "Creating direct-launch app")
        }
    }
    func diagnosticControl(_ action: String) {
        var args = ["diagnostic-control", "--action", action, "--test-id", diagnosticTestID]
        if let distance = Int(diagnosticRenderDistance) { args += ["--render-distance", String(distance)] }
        Task {
            do { let reply = try await request(args, as: DiagnosticReply.self); appendLog((reply.message ?? "Diagnostics updated") + "\n") }
            catch { self.error = error.localizedDescription }
        }
    }
    func exportDiagnostics() {
        let panel = NSSavePanel()
        panel.allowedContentTypes = [.zip]
        panel.nameFieldStringValue = "Blockintosh-Diagnostics.zip"
        panel.message = "Export a sanitized local diagnostic bundle. Review it before sharing. Nothing is uploaded."
        if panel.runModal() == .OK, let url = panel.url {
            Task {
                do { let reply = try await request(["diagnostic-export", "--destination", url.path], as: DiagnosticReply.self)
                    appendLog("Exported diagnostics: " + (reply.path ?? url.path) + "\n") }
                catch { self.error = error.localizedDescription }
            }
        }
    }
    func reveal(_ path: String) { NSWorkspace.shared.open(URL(fileURLWithPath: path)) }
    func copyLog() { NSPasteboard.general.clearContents(); NSPasteboard.general.setString(log, forType: .string) }
}

/// The processes a launch started, found by parent: a cancelled launch waits for all of them to exit.
enum LaunchProcessTree {
    /// these processes, those still running, and every process they started (and those started)
    nonisolated static func tree(_ roots: Set<pid_t>) -> Set<pid_t> {
        let parents = parents()
        var tree = roots.filter { parents[$0] != nil }
        var grew = true
        while grew {
            grew = false
            for (pid, parent) in parents where tree.contains(parent) && !tree.contains(pid) {
                tree.insert(pid); grew = true
            }
        }
        return tree
    }

    /// every running process's parent (zombies left out)
    private nonisolated static func parents() -> [pid_t: pid_t] {
        var mib: [Int32] = [CTL_KERN, KERN_PROC, KERN_PROC_ALL, 0]
        var size = 0
        guard sysctl(&mib, 4, nil, &size, nil, 0) == 0 else { return [:] }
        let stride = MemoryLayout<kinfo_proc>.stride
        var processes = [kinfo_proc](repeating: kinfo_proc(), count: size / stride + 32)
        size = processes.count * stride
        guard sysctl(&mib, 4, &processes, &size, nil, 0) == 0 else { return [:] }
        var parents: [pid_t: pid_t] = [:]
        for process in processes.prefix(size / stride) where Int32(process.kp_proc.p_stat) != SZOMB {
            parents[process.kp_proc.p_pid] = process.kp_eproc.e_ppid
        }
        return parents
    }
}
