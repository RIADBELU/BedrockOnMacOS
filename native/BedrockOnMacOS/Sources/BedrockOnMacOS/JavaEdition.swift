import AppKit
import SwiftUI
import UniformTypeIdentifiers

/* Minecraft: Java Edition. It runs natively on the Mac with no Wine: an installation (scripts/launcher_java_instances.py)
 * is a game version, a mod loader and Java settings with a game folder of its own; Play installs what it is missing
 * (the game, its libraries and assets, and the Java it needs) and starts it with OpenGL on WineMetalGL. Every operation
 * is a java-* command of launcher_service.py (launcher_java_service.py), which keeps its own lock, so Java Edition and a
 * Bedrock operation can run side by side. */

struct JavaInstance: Decodable, Identifiable, Equatable {
    let id: String
    let name: String
    let game: String
    let loader: String
    var loaderVersion: String? = nil
    var created: Int? = nil
    var lastPlayed: Int? = nil
    var memory: Int? = nil
    var renderer: String? = nil
    var width: Int? = nil
    var height: Int? = nil
    var jvmArguments: [String]? = nil
    var account: String? = nil
    var playtime: Int? = nil
    var addons: [String]? = nil
    var detectedAddons: [String]? = nil
    var effectiveAddons: [String] { Array(Set((addons ?? []) + (detectedAddons ?? []))).sorted() }
    /// Sodium and Iris versions the player chose ({"iris": Modrinth version ID}); the others follow the newest
    var addonVersions: [String: String]? = nil
    let gameDirectory: String
    /// another launcher's instance, played in its own folder ("Prism Launcher", "Modrinth App", "Folder" …)
    var linked: JavaLinked? = nil
    /// the modpack it was made from
    var modpack: JavaModpack? = nil

    var loaderTitle: String {
        loader == "vanilla" ? "Vanilla" : JavaLoaders.name(loader) + " " + (loaderVersion ?? "")
    }
    /// "Sodium", "Sodium + Iris"
    var addonsTitle: String? {
        let names = ["sodium", "iris"].filter { effectiveAddons.contains($0) }.compactMap { ["sodium": "Sodium", "iris": "Iris"][$0] }
        return names.isEmpty ? nil : names.joined(separator: " + ")
    }
    var subtitle: String {
        game + " · " + loaderTitle + (addonsTitle.map { " · " + $0 } ?? "") + (linked.map { " · " + $0.label } ?? "")
            + (modpack.map { " · " + $0.title + ($0.number.map { " " + $0 } ?? "") } ?? "")
    }
}

/// Mod loaders Blockintosh installs (scripts/launcher_java_meta.py), in the order the New installation sheet shows them
enum JavaLoaders {
    static let all = ["vanilla", "fabric", "quilt", "forge", "neoforge"]
    static func name(_ loader: String) -> String {
        ["vanilla": "None", "fabric": "Fabric", "quilt": "Quilt", "forge": "Forge", "neoforge": "NeoForge"][loader] ?? loader.capitalized
    }
    /// Sodium and Iris are made for Fabric (which Quilt runs) and NeoForge, not Forge
    static func runsSodium(_ loader: String) -> Bool { loader != "forge" }
}

/// The modpack an installation was made from, and the files its authors allow only on CurseForge's site.
struct JavaModpack: Decodable, Equatable {
    let source: String
    let title: String
    var number: String? = nil
    var icon: String? = nil
    var url: String? = nil
    var manual: [JavaManualFile]? = nil
}

struct JavaManualFile: Decodable, Equatable, Hashable {
    let title: String
    let file: String
    let folder: String
    var url: String? = nil
}

struct JavaModpackHit: Decodable, Identifiable, Equatable {
    let id: String
    let title: String
    let description: String
    var author: String? = nil
    let downloads: Int
    var icon: String? = nil
    var url: String? = nil
    var categories: [String] = []
}

struct JavaModpackResults: Decodable {
    let total: Int
    let offset: Int
    let hits: [JavaModpackHit]
}

struct JavaModpackVersion: Decodable, Identifiable, Hashable {
    let id: String
    let number: String
    var games: [String] = []
    var loaders: [String] = []
    var type: String? = nil
}

struct JavaLinked: Decodable, Equatable, Hashable {
    let source: String
    let path: String
    var origin: String? = nil
    var label: String { source == "Folder" ? "Linked folder" : "From " + source }
}

/// Another launcher’s instance on a mod loader Blockintosh doesn’t install
struct JavaUnsupported: Decodable, Equatable {
    let name: String
    let source: String
    let loader: String
}

struct JavaAccount: Decodable, Identifiable, Equatable {
    let id: String
    let name: String
    let uuid: String
    var xuid: String? = nil
    var gamertag: String? = nil
    var bedrockAccount: String? = nil
    /// "local" for a profile of the player's own (no sign-in); "microsoft" for one signed in here
    var kind: String? = nil
    /// a local profile's skin PNG on disk; a signed-in account's texture URL (not fetched yet)
    var skin: String? = nil
    var local: Bool { kind == "local" }
}

struct JavaAccounts: Decodable, Equatable {
    var selected: String? = nil
    var accounts: [JavaAccount] = []
    /// play offline when Microsoft can't be reached (accounts that have signed in here only)
    var offline: Bool = false
    var current: JavaAccount? { accounts.first { $0.id == selected } }
}

struct JavaStatus: Decodable {
    struct Running: Decodable, Equatable { let instance: String; var started: Int? = nil }
    let intel: Bool
    let winemetalgl: Bool
    var winemetalglReason: String? = nil
    /// Minecraft's own Vulkan renderer (26.2 and later) on Blockintosh Wine's MoltenVK
    var vulkan: Bool? = nil
    var vulkanReason: String? = nil
    let instances: [JavaInstance]
    var accounts: JavaAccounts
    var running: Running? = nil
    var unsupported: [JavaUnsupported]? = nil
}

struct JavaVersion: Decodable, Identifiable, Hashable {
    let id: String
    let type: String
    var releaseTime: String? = nil
    let winemetalgl: Bool
    var vulkan: Bool? = nil
}

struct JavaVersionList: Decodable {
    let latest: [String: String?]
    let versions: [JavaVersion]
}

/// One Modrinth version of Sodium or Iris; an Iris version names the Sodium it was built for.
struct JavaAddonVersion: Decodable, Identifiable, Hashable {
    let id: String
    let number: String
    var type: String? = nil
    var sodium: String? = nil
}

struct JavaLoaderVersion: Decodable, Identifiable, Hashable {
    let id: String
    let stable: Bool
    /// Forge's own recommended build for the game version
    var recommended: Bool? = nil
}

/// One line of a streaming java-* command: progress, a device code, or a result.
struct JavaEvent: Decodable {
    let type: String
    var phase: String? = nil
    var completedBytes: UInt64? = nil
    var totalBytes: UInt64? = nil
    var message: String? = nil
    var code: String? = nil
    var url: String? = nil
    var expiresAt: Double? = nil
    /// "installed": the installation that was made or installed
    var instance: String? = nil
}

@MainActor
final class JavaEditionModel: ObservableObject {
    static let shared = JavaEditionModel()

    @Published var status: JavaStatus?
    @Published var versions: [JavaVersion] = []
    @Published var latestRelease: String?
    /// What the running java-* operation is doing ("Installing", "Starting"); nil when none runs
    @Published var operation: String?
    @Published var progress: JavaEvent?
    /// A Cancel was pressed while the game was starting: the launch is being interrupted
    @Published private(set) var cancellingLaunch = false
    @Published var signInCode: String?
    @Published var signInURL: String?
    @Published var signInExpires: Date?
    @Published var signInMessage = ""
    @Published var signingIn = false
    @Published var error: String?
    /// the latest step of an operation ("Downloading 51 files…"), for a sheet that shows it
    @Published var stepMessage: String?
    /// Java settings (Java Edition's Settings tab) and the Java versions Blockintosh has downloaded
    @Published var settings: JavaSettings?
    @Published var runtimes: [String: JavaRuntime] = [:]
    @Published var selectedInstanceID: String? = UserDefaults.standard.string(forKey: "javaInstance") {
        didSet { UserDefaults.standard.set(selectedInstanceID, forKey: "javaInstance") }
    }

    private weak var launcher: LauncherModel?
    private var process: Process?
    private var signInProcess: Process?

    func attach(_ model: LauncherModel) { launcher = model }

    var instances: [JavaInstance] { status?.instances ?? [] }
    var accounts: JavaAccounts { status?.accounts ?? JavaAccounts() }
    var selectedInstance: JavaInstance? {
        instances.first { $0.id == selectedInstanceID } ?? instances.first
    }
    var running: Bool { status?.running != nil }
    var busy: Bool { operation != nil }
    /// Play's red Cancel: while Java, the game's files or a pre-launch command are being got ready
    var canCancelLaunch: Bool { operation == "Starting" && !running && !cancellingLaunch }

    // MARK: backend

    func data(_ arguments: [String]) async throws -> Data {
        guard let launcher else { throw NSError(domain: "Java", code: 1, userInfo: [NSLocalizedDescriptionKey: "The launcher is not ready."]) }
        let task = try launcher.command(arguments)
        return try await Task.detached {
            let output = Pipe(), errors = Pipe()
            task.standardOutput = output
            task.standardError = errors
            try task.run()
            let data = output.fileHandleForReading.readDataToEndOfFile()
            let message = errors.fileHandleForReading.readDataToEndOfFile()
            task.waitUntilExit()
            guard task.terminationStatus == 0 else {
                let text = String(decoding: message, as: UTF8.self).trimmingCharacters(in: .whitespacesAndNewlines)
                throw NSError(domain: "Java", code: Int(task.terminationStatus),
                              userInfo: [NSLocalizedDescriptionKey: text.isEmpty ? "The Java Edition operation failed." : text])
            }
            return data
        }.value
    }

    func request<T: Decodable>(_ arguments: [String], as type: T.Type) async throws -> T {
        try JSONDecoder().decode(T.self, from: try await data(arguments))
    }

    /// Runs a streaming command: JSON lines go to `event`, the rest (the game's log) to Activity.
    private func stream(_ arguments: [String], event: @escaping @MainActor (JavaEvent) -> Void) async -> Int32 {
        guard let launcher else { return 1 }
        do {
            let task = try launcher.command(arguments)
            let pipe = Pipe(), errors = Pipe()
            task.standardOutput = pipe
            task.standardError = errors
            try task.run()
            if arguments.first == "java-sign-in" { signInProcess = task } else { process = task }
            // a Cancel pressed before the launch process had started
            if arguments.first == "java-play" && cancellingLaunch { task.interrupt() }
            let failure = await Task.detached { () -> String in
                var buffer = Data()
                func deliver(_ line: Data) async {
                    if let parsed = try? JSONDecoder().decode(JavaEvent.self, from: line) {
                        await MainActor.run { event(parsed) }
                    } else {
                        let text = String(decoding: line, as: UTF8.self)
                        await MainActor.run { launcher.appendLog(text) }
                    }
                }
                while true {
                    let chunk = pipe.fileHandleForReading.availableData
                    if chunk.isEmpty { break }
                    buffer.append(chunk)
                    while let newline = buffer.firstIndex(of: 10) {
                        let line = Data(buffer[...newline]); buffer.removeSubrange(...newline)
                        await deliver(line)
                    }
                    if buffer.count > 262_144 { await deliver(buffer); buffer.removeAll() }
                }
                if !buffer.isEmpty { await deliver(buffer) }
                let message = errors.fileHandleForReading.readDataToEndOfFile()
                task.waitUntilExit()
                return String(decoding: message, as: UTF8.self).trimmingCharacters(in: .whitespacesAndNewlines)
            }.value
            if arguments.first == "java-sign-in" { signInProcess = nil } else { process = nil }
            if task.terminationStatus != 0 && task.terminationStatus != 130 {
                error = failure.isEmpty ? "The Java Edition operation failed. See Activity for details." : failure
                launcher.appendLog((failure.isEmpty ? "Java Edition operation failed" : failure) + "\n")
            }
            return task.terminationStatus
        } catch {
            self.error = error.localizedDescription
            return 1
        }
    }

    func refresh() async {
        do {
            let value = try await request(["java-status"], as: JavaStatus.self)
            let wasRunning = running
            status = value
            JavaLauncherBehavior.gameChanged(from: wasRunning, to: running)
            if selectedInstanceID == nil || !value.instances.contains(where: { $0.id == selectedInstanceID }) {
                selectedInstanceID = value.instances.first?.id
            }
        } catch {
            self.error = error.localizedDescription
        }
    }

    func loadSettings() async {
        guard let value = try? await request(["java-settings"], as: JavaSettingsState.self) else { return }
        settings = value.settings; runtimes = value.runtimes
    }

    /// Change some Java settings; nil when saved, else why not.
    func saveSettings(_ changes: [String: Any]) async -> String? {
        guard let encoded = try? JSONSerialization.data(withJSONObject: changes) else { return "The settings could not be saved." }
        do {
            let value = try await request(["java-settings-set", "--json", String(decoding: encoded, as: UTF8.self)],
                                          as: JavaSettingsState.self)
            settings = value.settings; runtimes = value.runtimes
            return nil
        } catch {
            return error.localizedDescription
        }
    }

    func loadVersions(snapshots: Bool, old: Bool) async {
        var arguments = ["java-versions"]
        if snapshots { arguments += ["--include", "snapshot"] }
        if old { arguments += ["--include", "old_beta", "--include", "old_alpha"] }
        do {
            let list = try await request(arguments, as: JavaVersionList.self)
            versions = list.versions
            latestRelease = list.latest["release"] ?? nil
        } catch {
            self.error = error.localizedDescription
        }
    }

    /// The newest Sodium and Iris for a game version and loader ({"sodium": "0.6.13…", "iris": nil})
    func addonVersions(game: String, loader: String) async -> [String: String?] {
        (try? await request(["java-addons", "--game", game, "--loader", loader], as: [String: String?].self)) ?? [:]
    }

    func addonVersionList(_ addon: String, game: String, loader: String) async -> [JavaAddonVersion] {
        struct Listing: Decodable { let versions: [JavaAddonVersion] }
        return (try? await request(["java-addon-versions", "--addon", addon, "--game", game, "--loader", loader],
                                   as: Listing.self))?.versions ?? []
    }

    private func encodedPins(_ pins: [String: String]) -> String {
        (try? JSONEncoder().encode(pins)).map { String(decoding: $0, as: UTF8.self) } ?? "{}"
    }

    func loaderVersions(_ loader: String, game: String) async -> [JavaLoaderVersion] {
        struct Listing: Decodable { let versions: [JavaLoaderVersion] }
        return (try? await request(["java-loader-versions", "--loader", loader, "--game", game], as: Listing.self))?.versions ?? []
    }

    // MARK: installations

    func create(name: String, game: String, loader: String, loaderVersion: String?, addons: [String],
                addonVersions: [String: String] = [:]) async -> Bool {
        var arguments = ["java-instance-create", "--name", name, "--game", game, "--loader", loader,
                         "--addons", addons.joined(separator: ","), "--addon-versions", encodedPins(addonVersions)]
        if let loaderVersion, loader != "vanilla" { arguments += ["--loader-version", loaderVersion] }
        do {
            let created = try await request(arguments, as: JavaInstance.self)
            selectedInstanceID = created.id
            await refresh()
            return true
        } catch {
            self.error = error.localizedDescription
            return false
        }
    }

    /// Settings' Graphics panel: one installation's renderer alone. Why it wasn't saved, if it wasn't.
    func setRenderer(_ renderer: String, for instance: JavaInstance) async -> String? {
        do {
            _ = try await request(["java-instance-edit", "--instance", instance.id, "--renderer", renderer], as: JavaInstance.self)
            await refresh()
            return nil
        } catch { return error.localizedDescription }
    }

    func save(_ instance: JavaInstance, name: String, game: String, loader: String, loaderVersion: String?, addons: [String],
              addonVersions: [String: String] = [:], memory: Int?, renderer: String, width: Int?, height: Int?, jvmArguments: [String], account: String?) async -> Bool {
        var arguments = ["java-instance-edit", "--instance", instance.id, "--name", name, "--game", game, "--loader", loader,
                         "--addons", addons.joined(separator: ","), "--addon-versions", encodedPins(addonVersions),
                         "--renderer", renderer, "--account", account ?? ""]
        // none: the memory in Settings (Java settings)
        if let memory { arguments += ["--memory", String(memory)] } else { arguments.append("--default-memory") }
        if let loaderVersion, loader != "vanilla" { arguments += ["--loader-version", loaderVersion] }
        if let width, let height { arguments += ["--width", String(width), "--height", String(height)] }
        else { arguments.append("--default-size") }
        if let encoded = try? JSONEncoder().encode(jvmArguments) {
            arguments += ["--jvm-arguments", String(decoding: encoded, as: UTF8.self)]
        }
        do {
            _ = try await request(arguments, as: JavaInstance.self)
            await refresh()
            return true
        } catch {
            self.error = error.localizedDescription
            return false
        }
    }

    func duplicate(_ instance: JavaInstance) async {
        do {
            let copy = try await request(["java-instance-duplicate", "--instance", instance.id], as: JavaInstance.self)
            selectedInstanceID = copy.id
        } catch { self.error = error.localizedDescription }
        await refresh()
    }

    func delete(_ instance: JavaInstance) async {
        let alert = NSAlert()
        if let linked = instance.linked {
            alert.messageText = "Remove “" + instance.name + "” from Blockintosh?"
            alert.informativeText = "Its folder, worlds and mods stay where they are" + (linked.source == "Folder" ? "" : ", in " + linked.source)
                + ". Blockintosh won’t list it again unless you find it with Find Installation."
            alert.addButton(withTitle: "Remove")
        } else {
            alert.messageText = "Delete “" + instance.name + "”?"
            alert.informativeText = "Its worlds, mods, resource packs and settings are moved out of Blockintosh’s installations. Shared game files stay for other installations."
            alert.addButton(withTitle: "Delete")
        }
        alert.addButton(withTitle: "Cancel")
        alert.buttons.first?.hasDestructiveAction = true
        guard alert.runModal() == .alertFirstButtonReturn else { return }
        do { _ = try await data(["java-instance-delete", "--instance", instance.id]) }
        catch { self.error = error.localizedDescription }
        await refresh()
    }

    /// Find Installation: pick another launcher's instance or a game folder, and link it
    func findInstallation() async {
        let panel = NSOpenPanel()
        panel.canChooseDirectories = true
        panel.canChooseFiles = false
        panel.allowsMultipleSelection = false
        panel.message = "Choose a Minecraft installation: a Prism, Modrinth or CurseForge instance, or a game folder with its saves and options.txt."
        panel.prompt = "Add Installation"
        panel.directoryURL = FileManager.default.homeDirectoryForCurrentUser.appendingPathComponent("Library/Application Support")
        guard panel.runModal() == .OK, let url = panel.url else { return }
        do {
            let added = try await request(["java-instance-link", "--path", url.path], as: JavaInstance.self)
            selectedInstanceID = added.id
            error = nil
        } catch { self.error = error.localizedDescription }
        await refresh()
    }

    // MARK: modpacks (scripts/launcher_java_modpacks.py)

    func searchModpacks(source: String, query: String, game: String?, loader: String?, offset: Int = 0) async throws -> JavaModpackResults {
        var arguments = ["java-modpack-search", "--source", source, "--query", query, "--offset", String(offset),
                         "--sort", query.isEmpty ? "downloads" : "relevance"]
        if let game { arguments += ["--game", game] }
        if let loader { arguments += ["--loader", loader] }
        return try await request(arguments, as: JavaModpackResults.self)
    }

    func modpackVersions(_ project: String) async -> [JavaModpackVersion] {
        struct Listing: Decodable { let versions: [JavaModpackVersion] }
        return (try? await request(["java-modpack-versions", "--project", project], as: Listing.self))?.versions ?? []
    }

    /// Make an installation from a modpack (a project and version) or a pack file; the new installation, or nil.
    func installModpack(project: String? = nil, version: String? = nil, file: URL? = nil, name: String?) async -> JavaInstance? {
        guard !busy else { return nil }
        var arguments: [String]
        if let file { arguments = ["java-modpack-import", "--path", file.path] }
        else if let project { arguments = ["java-modpack-install", "--project", project] + (version.map { ["--version", $0] } ?? []) }
        else { return nil }
        if let name, !name.isEmpty { arguments += ["--name", name] }
        operation = "Installing"
        error = nil; stepMessage = nil
        launcher?.appendLog("\n› Installing a modpack\n")
        var made: String?
        let status = await stream(arguments) { event in
            if event.type == "installed" { made = event.instance }
            self.receiveProgress(event)
        }
        operation = nil; progress = nil; stepMessage = nil
        await refresh()
        guard status == 0, let made else { return nil }
        selectedInstanceID = made
        return instances.first { $0.id == made }
    }

    func openFolder(_ instance: JavaInstance, subfolder: String? = nil) {
        var url = URL(fileURLWithPath: instance.gameDirectory, isDirectory: true)
        if let subfolder { url.appendPathComponent(subfolder, isDirectory: true) }
        try? FileManager.default.createDirectory(at: url, withIntermediateDirectories: true)
        NSWorkspace.shared.open(url)
    }

    // MARK: install and play

    private func receiveProgress(_ event: JavaEvent) {
        switch event.type {
        case "download-progress": progress = event
        case "installed": progress = nil
        case "progress":
            if let message = event.message { stepMessage = message; launcher?.appendLog(message + "\n") }
        default: break
        }
    }

    func install(_ instance: JavaInstance) {
        guard !busy else { return }
        operation = "Installing"
        error = nil
        launcher?.appendLog("\n› Installing " + instance.name + " (Minecraft " + instance.game + ")\n")
        Task {
            _ = await stream(["java-install", "--instance", instance.id]) { self.receiveProgress($0) }
            operation = nil; progress = nil
            await refresh()
        }
    }

    /// Start the instance; with server (host or host:port), Minecraft joins it once it starts.
    func play(_ instance: JavaInstance, server: String? = nil, world: String? = nil) {
        guard !busy, !running else { return }
        guard !accounts.accounts.isEmpty || LauncherModel.javaOfflineDevelopment else {
            error = "Sign in to Minecraft: Java Edition in Accounts, or create a local profile, first."
            return
        }
        // A local profile launches with no account check, so say what playing a copy the player
        // does not own means before the game starts; every launch asks again.
        if accounts.current?.local == true {
            let alert = NSAlert()
            alert.messageText = "Play Minecraft: Java Edition with a local profile?"
            alert.informativeText = ("A local profile signs in to no account and launches offline. If you pirated "
                                     + "this Minecraft version — that is, you never bought Minecraft: Java Edition — "
                                     + "playing it this way is copyright infringement, and legal actions could fall "
                                     + "against you from Mojang, Microsoft or the law. Continue only with a copy you own.")
            alert.addButton(withTitle: "Play")
            alert.addButton(withTitle: "Cancel")
            guard alert.runModal() == .alertFirstButtonReturn else { return }
        }
        operation = "Starting"
        error = nil
        launcher?.appendLog("\n› Playing " + instance.name + " (Minecraft " + instance.game + ")"
                            + (server.map { ", joining " + $0 } ?? "") + (world.map { ", opening " + $0 } ?? "") + "\n")
        Task {
            // the status poll below shows the game running once Java has started it
            let poll = Task { @MainActor in
                while !Task.isCancelled {
                    try? await Task.sleep(for: .seconds(2))
                    await refresh()
                    if running && !cancellingLaunch { operation = "Playing"; progress = nil }
                    // the game has quit; the launch runs its post-exit command before it ends
                    if !running && operation == "Playing" { operation = "Closing" }
                }
            }
            _ = await stream(["java-play", "--instance", instance.id] + (server.map { ["--server", $0] } ?? [])
                             + (world.map { ["--world", $0] } ?? [])) {
                self.receiveProgress($0)
            }
            poll.cancel()
            if cancellingLaunch {
                // a game started in the moment before the interrupt reached the launch goes too
                _ = try? await data(["java-stop"])
                cancellingLaunch = false
                launcher?.appendLog("Launch cancelled.\n")
            }
            operation = nil; progress = nil
            await refresh()
        }
    }

    /// Play's red Cancel: interrupt the launch (the downloads and checks before the game starts, a pre-launch command)
    func cancelLaunch() {
        guard canCancelLaunch else { return }
        cancellingLaunch = true
        operation = "Cancelling"
        launcher?.appendLog("Cancelling the launch…\n")
        process?.interrupt()
    }

    func stop() {
        Task {
            _ = try? await data(["java-stop"])
            await refresh()
        }
    }

    /// While a game runs that no launch here is following (it was started before the launcher opened, or Stop's one
    /// refresh came before the game had saved and quit), the Play page checks on it, so STOP turns back into PLAY.
    func followRunningGame() async {
        while !Task.isCancelled {
            do { try await Task.sleep(for: .seconds(3)) } catch { return }
            if running && !busy { await refresh() }
        }
    }

    // MARK: accounts

    func signIn() {
        guard !signingIn else { return }
        signingIn = true
        signInCode = nil; signInURL = nil; signInExpires = nil
        signInMessage = "Contacting Microsoft for Java Edition sign-in…"
        error = nil
        Task {
            _ = await stream(["java-sign-in"]) { [self] event in
                if let message = event.message { signInMessage = message }
                if event.type == "device" {
                    signInCode = event.code; signInURL = event.url
                    signInExpires = event.expiresAt.map { Date(timeIntervalSince1970: $0) }
                } else {
                    signInCode = nil; signInURL = nil; signInExpires = nil
                    // device codes never reach Activity
                    if let message = event.message { launcher?.appendLog(message + "\n") }
                }
            }
            signingIn = false
            signInCode = nil; signInURL = nil; signInExpires = nil
            await refresh()
        }
    }

    func cancelSignIn() { signInProcess?.interrupt(); signInMessage = "Cancelling sign-in…" }

    func openSignIn() {
        guard let address = signInURL, let url = URL(string: address), url.scheme == "https" else { return }
        NSWorkspace.shared.open(url)
    }

    func copySignInCode() {
        guard let code = signInCode else { return }
        NSPasteboard.general.clearContents()
        NSPasteboard.general.setString(code, forType: .string)
    }

    func selectAccount(_ account: JavaAccount) async {
        do { _ = try await data(["java-account-select", "--account", account.id]) }
        catch { self.error = error.localizedDescription }
        await refresh()
    }

    func setOffline(_ enabled: Bool) async {
        status?.accounts.offline = enabled
        do { _ = try await data(["java-offline", "--enabled", enabled ? "on" : "off"]) }
        catch { self.error = error.localizedDescription }
        await refresh()
    }

    func signOut(_ account: JavaAccount) async {
        do { _ = try await data(["java-sign-out", "--account", account.id]) }
        catch { self.error = error.localizedDescription }
        await refresh()
    }

    /// A local profile: an offline username with a skin of the player's own, created with no sign-in
    func createLocalProfile(name: String, skin: String?) async -> Bool {
        var arguments = ["java-profile-create", "--name", name]
        if let skin, !skin.isEmpty { arguments += ["--skin", skin] }
        do {
            _ = try await request(arguments, as: JavaAccount.self)
            error = nil
            await refresh()
            return true
        } catch {
            self.error = error.localizedDescription
            return false
        }
    }

    /// A local profile's new username and/or skin; `clearSkin` drops the one it has when none replaces it
    func editLocalProfile(_ account: JavaAccount, name: String, skin: String?, clearSkin: Bool) async -> Bool {
        var arguments = ["java-profile-edit", "--profile", account.id, "--name", name]
        if let skin, !skin.isEmpty { arguments += ["--skin", skin] }
        else if clearSkin { arguments.append("--no-skin") }
        do {
            _ = try await request(arguments, as: JavaAccount.self)
            error = nil
            await refresh()
            return true
        } catch {
            self.error = error.localizedDescription
            return false
        }
    }

    /// Remove a local profile: its username and skin go, installations and worlds stay
    func deleteLocalProfile(_ account: JavaAccount) async {
        let alert = NSAlert()
        alert.messageText = "Remove local profile “" + account.name + "”?"
        alert.informativeText = "Its username and skin are removed. Installations, worlds and settings stay as they are."
        alert.addButton(withTitle: "Remove")
        alert.addButton(withTitle: "Cancel")
        alert.buttons.first?.hasDestructiveAction = true
        guard alert.runModal() == .alertFirstButtonReturn else { return }
        do { _ = try await data(["java-profile-delete", "--profile", account.id]) }
        catch { self.error = error.localizedDescription }
        await refresh()
    }
}

extension LauncherModel {
    /// Development launchers may play Java Edition without signing in when BOM_JAVA_OFFLINE_NAME is set (never packaged).
    static var javaOfflineDevelopment: Bool {
        !LauncherRelease.isPackaged && ProcessInfo.processInfo.environment["BOM_JAVA_OFFLINE_NAME"] != nil
    }
}

/// A Java player's portrait: a local profile's own skin from disk (with its hat layer), the face fetched by a
/// signed-in account's profile UUID, or their initial until it loads or when it can't be fetched.
struct JavaPortrait: View {
    let name: String
    var uuid: String? = nil
    /// a local profile's skin PNG on disk: its face, with no fetch (its offline UUID has no face to fetch)
    var skinPath: String? = nil
    var size: CGFloat = 34
    @State private var face: NSImage?

    var body: some View {
        Group {
            if let skinPath, let local = LauncherImages.load(skinPath, skin: true) {
                // the same ring PlayerPortrait draws, from the file's own pixels
                Image(nsImage: local).resizable().interpolation(.none)
                    .frame(width: size * 0.77, height: size * 0.77)
                    .clipShape(RoundedRectangle(cornerRadius: size * 0.1, style: .continuous))
                    .padding(size * 0.115)
                    .background(LauncherTheme.frame, in: RoundedRectangle(cornerRadius: size * 0.2, style: .continuous))
            } else if let face = face ?? JavaSkinFace.cached(uuid) {
                // the same ring PlayerPortrait draws, with the face's pixels kept sharp
                Image(nsImage: face).resizable().interpolation(.none)
                    .frame(width: size * 0.77, height: size * 0.77)
                    .clipShape(RoundedRectangle(cornerRadius: size * 0.1, style: .continuous))
                    .padding(size * 0.115)
                    .background(LauncherTheme.frame, in: RoundedRectangle(cornerRadius: size * 0.2, style: .continuous))
            } else {
                PlayerPortrait(name: name, size: size)
            }
        }
        .accessibilityLabel(name)
        .task(id: uuid) { face = await JavaSkinFace.load(uuid) }
    }
}

/// Java skins' faces from mc-heads.net (Crafatar when it doesn't answer), by the account's profile UUID: the face and
/// its hat layer, scaled without smoothing. Kept for the session; URLSession's cache keeps them across launches.
@MainActor
enum JavaSkinFace {
    private static var faces: [String: NSImage] = [:]
    private static var loading: [String: Task<NSImage?, Never>] = [:]

    /// the profile UUID as 32 hex digits, or nil for anything else
    static func key(_ uuid: String?) -> String? {
        guard let uuid else { return nil }
        let hex = uuid.replacingOccurrences(of: "-", with: "").lowercased()
        return hex.count == 32 && hex.allSatisfy(\.isHexDigit) ? hex : nil
    }

    static func cached(_ uuid: String?) -> NSImage? { key(uuid).flatMap { faces[$0] } }

    static func load(_ uuid: String?) async -> NSImage? {
        guard let key = key(uuid) else { return nil }
        if let face = faces[key] { return face }
        let task = loading[key] ?? Task { await fetch(key) }
        loading[key] = task
        let face = await task.value
        loading[key] = nil
        if let face { faces[key] = face }
        return face
    }

    private static func fetch(_ key: String) async -> NSImage? {
        for address in ["https://mc-heads.net/avatar/" + key + "/128", "https://crafatar.com/avatars/" + key + "?size=128&overlay"] {
            guard let url = URL(string: address) else { continue }
            var request = URLRequest(url: url, cachePolicy: .returnCacheDataElseLoad, timeoutInterval: 10)
            request.setValue("Blockintosh", forHTTPHeaderField: "User-Agent")
            guard let (data, response) = try? await URLSession.shared.data(for: request),
                  (response as? HTTPURLResponse)?.statusCode == 200,
                  (response.mimeType ?? "").hasPrefix("image/"),
                  let image = NSImage(data: data), image.isValid else { continue }
            return image
        }
        return nil
    }
}

// MARK: - Play

struct JavaPlayPage: View {
    @EnvironmentObject private var model: LauncherModel
    @ObservedObject private var java = JavaEditionModel.shared
    let navigate: (LauncherPage) -> Void
    @State private var selectedNews: NewsArticle?
    @State private var directConnect = false

    var body: some View {
        ZStack {
            playPage.opacity(selectedNews == nil ? 1 : 0)
                .allowsHitTesting(selectedNews == nil)
                .accessibilityHidden(selectedNews != nil)
            if let selectedNews {
                NewsReader(article: selectedNews, back: { self.selectedNews = nil })
            }
        }
        .task {
            java.attach(model)
            await java.refresh()
            await java.followRunningGame()
        }
        .sheet(isPresented: $directConnect) { JavaDirectConnectSheet().environmentObject(model) }
    }

    // As Bedrock's Play tab: the game's artwork, the Play bar beneath it, then news with Jump in beside it.
    private var playPage: some View {
        VStack(spacing: 0) {
            // the game's key art, as the Dungeons and Legends pages show theirs
            ZStack(alignment: .bottomLeading) {
                GeometryReader { geometry in
                    if let image = LauncherImages.asset(.javaKeyArt) {
                        Image(nsImage: image).resizable().interpolation(.high).scaledToFill()
                            .frame(width: geometry.size.width, height: geometry.size.height).clipped()
                    } else {
                        LauncherTheme.header
                    }
                }
                // scaledToFill art reaches past its clipped frame for clicks, over the header's tabs: it is decorative
                .allowsHitTesting(false)
                LinearGradient(colors: [.clear, .clear, .black.opacity(0.55)], startPoint: .top, endPoint: .bottom)
                Text(heroNote).font(.system(size: 11, weight: .medium)).foregroundStyle(.white.opacity(0.9))
                    .shadow(color: .black.opacity(0.6), radius: 3, y: 1)
                    .padding(.horizontal, 20).padding(.bottom, 14)
            }
            .accessibilityElement(children: .ignore)
            .accessibilityLabel("Minecraft: Java Edition key art. " + heroNote)
            .frame(maxWidth: .infinity, maxHeight: .infinity).clipped()
            .overlay(alignment: .top) {
                if let error = java.error {
                    HStack(alignment: .top, spacing: 10) {
                        Image(systemName: "exclamationmark.triangle.fill").foregroundStyle(.yellow)
                        Text(error).font(.system(size: 12)).fixedSize(horizontal: false, vertical: true)
                        Spacer(minLength: 0)
                        Button { java.error = nil } label: { Image(systemName: "xmark") }.buttonStyle(.plain)
                    }.padding(12).background(.black.opacity(0.6), in: RoundedRectangle(cornerRadius: 8)).padding(16)
                }
            }
            playBar
            HStack(spacing: 16) {
                DashboardNews(open: { selectedNews = $0 }, java: true).frame(maxWidth: .infinity)
                // the servers and worlds played lately, and Direct Connect
                JavaJumpIn(directConnect: { directConnect = true })
                    .environmentObject(model).frame(maxWidth: .infinity)
            }
                .frame(height: 262).padding(16)
                .background(LauncherTheme.content)
        }
    }

    private var heroNote: String {
        guard let status = java.status else { return "Loading…" }
        if status.intel { return "Runs natively with Apple’s OpenGL." }
        // versions before 26.2 set to Vulkan play with WineMetalGL (launcher_java_glue.effective)
        if status.vulkan == true, let instance = java.selectedInstance, instance.renderer == "vulkan",
           java.versions.first(where: { $0.id == instance.game })?.vulkan != false {
            return "Runs natively on Apple silicon, with Vulkan on Metal through MoltenVK."
        }
        return status.winemetalgl
            ? "Runs natively on Apple silicon, with OpenGL 4.6 on Metal through WineMetalGL."
            : (status.winemetalglReason ?? "Runs natively with Apple’s OpenGL.")
    }

    private var instancePicker: some View {
        Menu {
            ForEach(java.instances) { instance in
                Button { java.selectedInstanceID = instance.id } label: {
                    if instance.id == java.selectedInstance?.id { Label(instance.name + " · " + instance.subtitle, systemImage: "checkmark") }
                    else { Text(instance.name + " · " + instance.subtitle) }
                }
            }
            Divider()
            Button("Manage installations…") { navigate(.builds) }
        } label: {
            HStack(spacing: 10) {
                LauncherAssetImage(.minecraftBlock).frame(width: 30, height: 30)
                VStack(alignment: .leading, spacing: 2) {
                    Text(java.selectedInstance?.name ?? "No installation").font(.system(size: 13, weight: .semibold)).lineLimit(1)
                    Text(java.selectedInstance?.subtitle ?? "Create one in Installations")
                        .font(.system(size: 10)).foregroundStyle(LauncherTheme.muted).lineLimit(1)
                }
                Image(systemName: "chevron.up.chevron.down").font(.system(size: 10, weight: .semibold)).foregroundStyle(LauncherTheme.muted)
            }.contentShape(Rectangle())
        }.menuStyle(.button).buttonStyle(.plain).menuIndicator(.hidden).fixedSize()
            .accessibilityLabel("Installation: " + (java.selectedInstance?.name ?? "none"))
    }

    @ViewBuilder private var playButton: some View {
        if let progress = java.progress, progress.type == "download-progress" {
            HStack(spacing: 8) {
                VStack(alignment: .leading, spacing: 6) {
                    Text(progress.progressTitle).font(.system(size: 12, weight: .heavy))
                    ProgressView(value: progress.fraction).progressViewStyle(.linear).tint(LauncherTheme.mint)
                    Text(progress.progressDetail).font(.system(size: 10)).foregroundStyle(LauncherTheme.muted).monospacedDigit()
                }.padding(.horizontal, 14).frame(width: 236, height: 52)
                    .background(LauncherTheme.header, in: RoundedRectangle(cornerRadius: 3))
                // a launch's downloads: a red Cancel beside them
                if java.canCancelLaunch || java.cancellingLaunch {
                    LaunchCancelButton(cancelling: java.cancellingLaunch, status: progress.progressTitle, large: true, compact: true,
                                       action: java.cancelLaunch)
                }
            }
        } else if java.canCancelLaunch || java.cancellingLaunch {
            // waiting on the launch: Play becomes a red Cancel
            LaunchCancelButton(cancelling: java.cancellingLaunch, status: (java.operation ?? "Starting") + "…", large: true,
                               action: java.cancelLaunch)
        } else if java.running {
            // The game is open: Play becomes Stop, red whatever the theme, as the other games' are
            Button { java.stop() } label: {
                Text("STOP").frame(width: 236, height: 52)
            }.buttonStyle(PlayButtonStyle(stop: true)).help("Quit Minecraft (it saves first)")
        } else if java.instances.isEmpty {
            Button { navigate(.builds) } label: { Text("NEW INSTALLATION").frame(width: 236, height: 52) }
                .buttonStyle(PlayButtonStyle())
        } else {
            Button { if let instance = java.selectedInstance { java.play(instance) } } label: {
                HStack(spacing: 10) {
                    if java.busy { LauncherProgressRing(symbol: "play.fill", tint: .white, size: 20) }
                    Text(java.busy ? (java.operation ?? "WORKING").uppercased() : "PLAY")
                }.frame(width: 236, height: 52)
            }.buttonStyle(PlayButtonStyle()).disabled(java.busy || java.selectedInstance == nil)
                .help("Install anything missing and start Minecraft " + (java.selectedInstance?.game ?? ""))
        }
    }

    private var playBar: some View {
        HStack(spacing: 16) {
            instancePicker.frame(maxWidth: .infinity, alignment: .leading)
            playButton
            accountChip.frame(maxWidth: .infinity, alignment: .trailing)
        }
        .padding(.horizontal, 20).frame(height: 80)
        .background(LauncherTheme.bar)
        .launcherGlass(cornerRadius: 0)
        .overlay(alignment: .top) { Rectangle().fill(Color.black.opacity(0.5)).frame(height: 1) }
    }

    @ViewBuilder private var accountChip: some View {
        if let account = java.accounts.current {
            HStack(spacing: 10) {
                VStack(alignment: .trailing, spacing: 2) {
                    Text(account.name).font(.system(size: 12, weight: .semibold)).lineLimit(1)
                    Text(account.local ? "Local profile" : "Java Edition")
                        .font(.system(size: 10)).foregroundStyle(LauncherTheme.muted).lineLimit(1)
                }
                // a local profile wears its own skin file; its offline UUID has no face to fetch
                JavaPortrait(name: account.name, uuid: account.local ? nil : account.uuid,
                             skinPath: account.local ? account.skin : nil)
            }.accessibilityElement(children: .combine)
        } else {
            Button("Sign in or create a local profile") { navigate(.accounts) }
                .buttonStyle(.plain).font(.system(size: 12, weight: .semibold)).foregroundStyle(LauncherTheme.mint)
        }
    }
}

/// A java-* download's progress, as both looks' Play pages show it.
extension JavaEvent {
    var fraction: Double {
        guard let total = totalBytes, total > 0, let done = completedBytes else { return phase == "complete" ? 1 : 0 }
        return min(1, Double(done) / Double(total))
    }

    var progressTitle: String {
        switch phase {
        case "downloading": "DOWNLOADING \(Int(fraction * 100))%"
        case "java": "DOWNLOADING JAVA \(Int(fraction * 100))%"
        case "natives": "PREPARING LIBRARIES"
        case "complete": "INSTALLED"
        default: "PREPARING"
        }
    }

    var progressDetail: String {
        guard let total = totalBytes, total > 0 else { return "Reading Minecraft’s version files…" }
        let formatter = ByteCountFormatter()
        formatter.countStyle = .file
        return formatter.string(fromByteCount: Int64(clamping: completedBytes ?? 0)) + " of " +
            formatter.string(fromByteCount: Int64(clamping: total))
    }
}

// MARK: - Installations

struct JavaInstallationsPage: View {
    @EnvironmentObject private var model: LauncherModel
    @ObservedObject private var java = JavaEditionModel.shared
    @State private var editing: JavaInstance?
    @State private var creating = false
    @State private var connecting: JavaInstance?

    var body: some View {
        LauncherPageShell(title: "Installations", subtitle: "Java Edition versions, each with its own worlds, mods and settings · Prism, Modrinth, CurseForge and Minecraft Launcher instances appear here too", lockBanner: false) {
            Button { creating = true } label: { Label("NEW INSTALLATION", systemImage: "plus.circle.fill") }
                .buttonStyle(MintButtonStyle())
            Button { Task { await java.findInstallation() } } label: { Label("Find Installation", systemImage: "folder.badge.plus") }
        } content: {
            DashboardFrame {
                if java.instances.isEmpty {
                    LauncherEmpty(title: "No Java Edition installations yet",
                                  message: "Create one for any Minecraft version, with or without a mod loader. Its game files download when you first play it.",
                                  symbol: "square.stack.3d.up")
                } else {
                    VStack(spacing: 0) {
                        ForEach(java.instances) { instance in
                            row(instance)
                            if instance.id != java.instances.last?.id { LauncherDivider() }
                        }
                    }
                }
            }.fixedSize(horizontal: false, vertical: true)
            if let error = java.error { LauncherNote(error).padding(.top, 10) }
            if let unsupported = java.status?.unsupported, !unsupported.isEmpty {
                LauncherNote("Not shown: " + unsupported.map { $0.name + " (" + $0.source + ", " + $0.loader.capitalized + ")" }
                    .joined(separator: ", ") + ". Blockintosh doesn’t play that mod loader.").padding(.top, 10)
            }
        }
        .sheet(isPresented: $creating) { JavaInstanceSheet(instance: nil).environmentObject(model) }
        .sheet(item: $editing) { instance in JavaInstanceSheet(instance: instance).environmentObject(model) }
        .sheet(item: $connecting) { instance in JavaDirectConnectSheet(instance: instance).environmentObject(model) }
        .task {
            java.attach(model)
            await java.refresh()
        }
    }

    private func row(_ instance: JavaInstance) -> some View {
        HStack(spacing: 14) {
            LauncherAssetImage(.minecraftBlock).frame(width: 40, height: 40)
            VStack(alignment: .leading, spacing: 3) {
                Text(instance.name).font(.system(size: 14, weight: .semibold)).lineLimit(1)
                Text(instance.subtitle + (instance.lastPlayed.map { " · played " + Date(timeIntervalSince1970: TimeInterval($0)).formatted(.relative(presentation: .named)) } ?? ""))
                    .font(.system(size: 11)).foregroundStyle(LauncherTheme.muted).lineLimit(1)
            }
            Spacer(minLength: 10)
            Button("PLAY") { java.selectedInstanceID = instance.id; java.play(instance) }
                .buttonStyle(MintButtonStyle()).disabled(java.busy || java.running)
            Button { java.openFolder(instance) } label: { Image(systemName: "folder") }
                .buttonStyle(.plain).help("Open its game folder (saves, mods, resource packs, shader packs)")
            Menu {
                Button("Edit…") { editing = instance }
                Button("Duplicate") { Task { await java.duplicate(instance) } }
                Button("Join Server…") { connecting = instance }.disabled(java.busy || java.running)
                Button("Create Shortcut…") { java.createShortcut(instance) }
                Button("Download game files") { java.install(instance) }.disabled(java.busy)
                Divider()
                Button(instance.linked == nil ? "Delete…" : "Remove from Blockintosh…", role: .destructive) { Task { await java.delete(instance) } }
                    .disabled(java.status?.running?.instance == instance.id)
            } label: { Image(systemName: "ellipsis").frame(width: 20, height: 24) }
                .menuStyle(.borderlessButton).menuIndicator(.hidden).fixedSize()
                .accessibilityLabel("Actions for " + instance.name)
        }.padding(.vertical, 10).padding(.horizontal, 6)
    }
}

/// New installation, or an installation's settings: name, version, mod loader, renderer, memory, window and Java arguments.
/// A new installation is Blank (a version and a loader, with Sodium and Iris a toggle away) or made from a Modpack
/// (JavaModpackPane), as the Modrinth App's Custom setup and modpack cards and Prism's Custom and platform pages are.
struct JavaInstanceSheet: View {
    @EnvironmentObject private var model: LauncherModel
    @ObservedObject private var java = JavaEditionModel.shared
    @Environment(\.dismiss) private var dismiss
    let instance: JavaInstance?

    @State private var name = ""
    @State private var game = ""
    /// blank or modpack (a new installation only)
    @State private var mode = "blank"
    /// vanilla, fabric, quilt, forge or neoforge; Sodium and Iris are mods on top of Fabric, Quilt or NeoForge
    @State private var loader = "vanilla"
    @State private var sodium = false
    @State private var iris = false
    /// the chosen Sodium and Iris versions (Modrinth version IDs); none means the newest (for Sodium with Iris: Iris's)
    @State private var pins: [String: String] = [:]
    @State private var sodiumVersions: [JavaAddonVersion] = []
    @State private var irisVersions: [JavaAddonVersion] = []
    @State private var addonVersions: [String: String?] = [:]
    @State private var loaderVersion: String?
    @State private var loaderVersions: [JavaLoaderVersion] = []
    @State private var loadingLoaders = false
    /// "loader game" the loader versions are for
    @State private var loaderVersionsFor = ""
    @State private var snapshots = false
    @State private var old = false
    @State private var memory = 4096.0
    /// the memory in Settings, as the other launchers' "use the default" (CurseForge's system memory settings)
    @State private var defaultMemory = true
    @State private var renderer = "winemetalgl"
    @State private var customSize = false
    @State private var width = "1280"
    @State private var height = "720"
    @State private var jvmArguments = ""
    @State private var account: String?
    @State private var saving = false
    @State private var message: String?

    private var memoryLimit: Double {
        let gigabytes = Double(ProcessInfo.processInfo.physicalMemory) / 1_073_741_824
        return max(2048, min(32768, (gigabytes * 0.75).rounded(.down) * 1024))
    }
    private var selectedVersion: JavaVersion? { java.versions.first { $0.id == game } }
    /// Whether the chosen version can play with Vulkan; one the list hasn't loaded isn't held back
    private var vulkanPlays: Bool { java.status?.vulkan == true && selectedVersion?.vulkan != false }

    var body: some View {
        VStack(alignment: .leading, spacing: 16) {
            HStack {
                Text(instance == nil ? "New installation" : "Edit installation").font(.system(size: 18, weight: .bold))
                Spacer()
                if instance == nil {
                    HStack(spacing: 6) {
                        LauncherChoice(title: "Custom installation", selected: mode == "blank") { mode = "blank" }
                        LauncherChoice(title: "Modpack", selected: mode == "modpack") { mode = "modpack" }
                    }.frame(width: 260)
                }
            }
            if instance == nil && mode == "modpack" {
                JavaModpackPane()
            } else {
                blankForm
            }
        }
        .padding(24).frame(width: 680).background(LauncherTheme.canvas)
        .task {
            if let instance {
                name = instance.name; game = instance.game; loader = instance.loader
                sodium = (instance.addons ?? []).contains("sodium"); iris = (instance.addons ?? []).contains("iris")
                pins = instance.addonVersions ?? [:]
                loaderVersion = instance.loaderVersion
                defaultMemory = instance.memory == nil
                memory = Double(instance.memory ?? java.settings?.memory ?? 4096); renderer = instance.renderer ?? "winemetalgl"
                if let w = instance.width, let h = instance.height { customSize = true; width = String(w); height = String(h) }
                jvmArguments = (instance.jvmArguments ?? []).joined(separator: " ")
                account = instance.account
            }
            java.error = nil
            await java.loadSettings()
            if instance?.memory == nil { memory = Double(java.settings?.memory ?? 4096) }
            await java.loadVersions(snapshots: snapshots, old: old)
            if game.isEmpty { game = java.latestRelease ?? java.versions.first?.id ?? "" }
            if name.isEmpty { name = autoName(game, loader) }
            await reloadLoaders()
        }
        .onChange(of: snapshots) { Task { await java.loadVersions(snapshots: snapshots, old: old) } }
        .onChange(of: old) { Task { await java.loadVersions(snapshots: snapshots, old: old) } }
        .onChange(of: game) { old, new in
            if instance == nil && (name.isEmpty || name == autoName(old, loader)) { name = autoName(new, loader) }
            Task { await reloadLoaders() }
        }
        .onChange(of: loader) { old, new in
            if instance == nil && (name.isEmpty || name == autoName(game, old)) { name = autoName(game, new) }
            if new == "vanilla" || !JavaLoaders.runsSodium(new) { sodium = false; iris = false }
            Task { await reloadLoaders() }
        }
        .onChange(of: sodium) { Task { await reloadLoaders() } }
    }

    /// "Minecraft 26.4", "Minecraft 1.21.1 NeoForge": the name a new installation has until the player types one
    private func autoName(_ game: String, _ loader: String) -> String {
        "Minecraft " + game + (loader == "vanilla" ? "" : " " + JavaLoaders.name(loader))
    }

    private func loaderLabel(_ item: JavaLoaderVersion) -> String {
        if item.recommended == true { return item.id + " (recommended)" }
        if loader == "forge" { return item.id + (item.id == loaderVersions.first?.id ? " (latest)" : "") }
        return item.id + (item.stable || item.id.hasSuffix("-beta") ? "" : " (beta)")
    }

    private var blankForm: some View {
        VStack(alignment: .leading, spacing: 16) {
            ScrollView {
                VStack(alignment: .leading, spacing: 16) {
                LauncherPanel(title: "INSTALLATION") {
                    Text("Name").font(.system(size: 12, weight: .semibold))
                    LauncherField(placeholder: "Installation name", text: $name)
                    LauncherMenu(title: "Minecraft version", value: game.isEmpty ? "Loading versions…" : game) {
                        ForEach(java.versions) { version in
                            LauncherMenuOption(version.id + (version.type == "release" ? "" : " (" + version.type.replacingOccurrences(of: "_", with: " ") + ")"), selected: game == version.id) { game = version.id }
                        }
                    }
                    HStack(spacing: 24) {
                        LauncherToggle(title: "Snapshots", isOn: $snapshots)
                        LauncherToggle(title: "Old betas and alphas", isOn: $old)
                    }
                    LauncherDivider()
                    Text("Mod loader").font(.system(size: 12, weight: .semibold))
                    HStack(spacing: 6) {
                        ForEach(JavaLoaders.all, id: \.self) { item in
                            LauncherChoice(title: item == "vanilla" ? "Vanilla" : JavaLoaders.name(item), selected: loader == item) { loader = item }
                        }
                    }
                if loader != "vanilla" {
                    if loadingLoaders {
                        LauncherNote("Finding " + JavaLoaders.name(loader) + " builds for Minecraft " + game + "…")
                    } else if loaderVersions.isEmpty {
                        LauncherNote(JavaLoaders.name(loader) + " has no build for Minecraft " + game + " yet.")
                    } else {
                        LauncherMenu(title: JavaLoaders.name(loader) + " version", value: loaderVersion ?? "Select version") {
                            ForEach(loaderVersions) { item in
                                LauncherMenuOption(loaderLabel(item), selected: loaderVersion == item.id) { loaderVersion = item.id }
                            }
                        }
                    }
                }
                }
                LauncherPanel(title: "PERFORMANCE & SHADERS") {
                LauncherToggle(title: "Sodium", detail: "Manage Sodium through Blockintosh for improved frame rates.", isOn: Binding(get: { sodium }, set: { on in
                    sodium = on
                    if !on { iris = false }
                    if on && loader == "vanilla" { loader = "fabric" }
                })).disabled(!JavaLoaders.runsSodium(loader) || (instance?.detectedAddons ?? []).contains("sodium") && !(instance?.addons ?? []).contains("sodium"))
                LauncherDivider()
                LauncherToggle(title: "Iris Shaders", detail: "Adds shader pack support and requires Sodium.", isOn: Binding(get: { iris }, set: { on in
                    iris = on
                    if on { sodium = true }
                    if on && loader == "vanilla" { loader = "fabric" }
                })).disabled(!JavaLoaders.runsSodium(loader) || (instance?.detectedAddons ?? []).contains("iris") && !(instance?.addons ?? []).contains("iris") || (instance?.detectedAddons ?? []).contains("sodium") && !(instance?.addons ?? []).contains("sodium"))
                if let detected = instance?.detectedAddons, !detected.isEmpty {
                    LauncherNote("Already detected in this installation: " + detected.map { $0.capitalized }.joined(separator: ", ") + ". These files are separate from launcher-managed add-ons.")
                }
                if !JavaLoaders.runsSodium(loader) {
                    LauncherNote("Sodium and Iris are made for NeoForge, Fabric and Quilt, not Forge.")
                }
                if iris && !irisVersions.isEmpty { addonPicker("Iris version", "iris", irisVersions, newest: "Newest") }
                if sodium && !sodiumVersions.isEmpty {
                    addonPicker("Sodium version", "sodium", sodiumVersions, newest: iris ? "The one Iris needs" : "Newest")
                }
                if !addons.isEmpty {
                    LauncherNote(addonNote)
                }
                if let warning = sodiumWarning { LauncherNote(warning) }

                }
                if let pack = instance?.modpack {
                    LauncherPanel(title: "MODPACK") {
                    LabeledContent("Modpack") {
                        if let url = pack.url.flatMap(URL.init(string:)) {
                            Link(pack.title + (pack.number.map { " " + $0 } ?? ""), destination: url)
                        } else { Text(pack.title + (pack.number.map { " " + $0 } ?? "")) }
                    }
                    if let manual = pack.manual, !manual.isEmpty, let instance {
                        JavaManualFiles(files: manual, instance: instance)
                    }
                    }
                }
                if instance != nil {
                    LauncherPanel(title: "GAME SETTINGS") {
                    LauncherMenu(title: "Graphics", value: ["winemetalgl": "WineMetalGL", "vulkan": "Vulkan (Experimental)", "apple": "Apple OpenGL 4.1"][renderer] ?? renderer) {
                        LauncherMenuOption("WineMetalGL (OpenGL 4.6 on Metal)", selected: renderer == "winemetalgl") { renderer = "winemetalgl" }
                        LauncherMenuOption("Vulkan (Experimental)", selected: renderer == "vulkan") { renderer = "vulkan" }.disabled(!vulkanPlays)
                        LauncherMenuOption("Apple OpenGL 4.1", selected: renderer == "apple") { renderer = "apple" }
                    }
                    LauncherNote("WineMetalGL runs OpenGL 4.6 on Metal, so shader packs get their full features. Vulkan is Minecraft’s own newer renderer, on the MoltenVK in Blockintosh Wine; Mojang still calls it experimental, and mods that draw with OpenGL can fail on it. Apple OpenGL 4.1 is the Mac’s own; try it if a version or mod misbehaves.")
                    if java.status?.vulkan == false, let reason = java.status?.vulkanReason {
                        LauncherNote(reason)
                    } else if !vulkanPlays {
                        LauncherNote("Vulkan needs Minecraft 26.2 or later." + (renderer == "vulkan" ? " This installation plays with OpenGL until then." : ""))
                    }
                    if let version = selectedVersion, !version.winemetalgl {
                        LauncherNote("Minecraft " + version.id + " uses LWJGL 2, so it plays with Apple’s OpenGL.")
                    }
                    LauncherToggle(title: "Memory from Settings (" + String(format: "%.1f GB", Double(java.settings?.memory ?? 4096) / 1024) + ")", isOn: $defaultMemory)
                    if !defaultMemory {
                        LabeledContent("Memory") {
                            HStack {
                                Slider(value: $memory, in: 1024...memoryLimit, step: 512)
                                Text(String(format: "%.1f GB", memory / 1024)).monospacedDigit().frame(width: 56, alignment: .trailing)
                            }
                        }
                    }
                    LauncherToggle(title: "Custom window size", isOn: $customSize)
                        .help("Off: the window size or full screen in Settings")
                    if customSize {
                        HStack {
                            LauncherField(placeholder: "Width", text: $width).frame(width: 100)
                            Text("×")
                            LauncherField(placeholder: "Height", text: $height).frame(width: 100)
                        }
                    }
                    LauncherMenu(title: "Account", value: java.accounts.accounts.first { $0.id == account }?.name ?? "Selected Java account") {
                        LauncherMenuOption("Selected Java account", selected: account == nil) { account = nil }
                        ForEach(java.accounts.accounts) { item in
                            LauncherMenuOption(item.name + (item.local ? " (local)" : ""), selected: account == item.id) { account = item.id }
                        }
                    }
                    Text("Java arguments").font(.system(size: 12, weight: .semibold))
                    LauncherField(placeholder: "-XX:+UseG1GC …", text: $jvmArguments)
                    }
                }
                }
            }.frame(maxHeight: 540)
            if let message { LauncherNote(message) }
            HStack {
                if instance != nil, let folder = instance?.gameDirectory {
                    Button("Open folder") { NSWorkspace.shared.open(URL(fileURLWithPath: folder, isDirectory: true)) }.buttonStyle(LauncherButtonStyle())
                }
                Spacer()
                Button("Cancel") { dismiss() }.buttonStyle(LauncherButtonStyle()).keyboardShortcut(.cancelAction)
                Button(saving ? "Saving…" : instance == nil ? "CREATE" : "SAVE") { Task { await save() } }.buttonStyle(MintButtonStyle())
                    .keyboardShortcut(.defaultAction)
                    .disabled(saving || name.trimmingCharacters(in: .whitespaces).isEmpty || game.isEmpty
                              || (loader != "vanilla" && (loaderVersion == nil || loadingLoaders)) || !addonsAvailable)
            }
        }
    }

    private var addons: [String] { (sodium ? ["sodium"] : []) + (iris ? ["iris"] : []) }
    private var chosenPins: [String: String] { pins.filter { addons.contains($0.key) } }

    private func addonPicker(_ title: String, _ addon: String, _ versions: [JavaAddonVersion], newest: String) -> some View {
        LauncherMenu(title: title, value: versions.first { $0.id == pins[addon] }?.number ?? newest) {
            LauncherMenuOption(newest, selected: pins[addon] == nil) { pins[addon] = nil }
            ForEach(versions) { version in
                LauncherMenuOption(version.number + (version.type == nil || version.type == "release" ? "" : " (" + (version.type ?? "") + ")"), selected: pins[addon] == version.id) { pins[addon] = version.id }
            }
        }
    }

    /// A Sodium other than the one the chosen Iris was built for may refuse to start with it.
    private var sodiumWarning: String? {
        guard iris, let sodiumPin = pins["sodium"] else { return nil }
        let chosenIris = pins["iris"].flatMap { id in irisVersions.first { $0.id == id } } ?? irisVersions.first { $0.type == "release" } ?? irisVersions.first
        guard let needed = chosenIris?.sodium, needed != sodiumPin else { return nil }
        let name = sodiumVersions.first { $0.id == needed }?.number ?? "another version"
        return "This Iris was built for Sodium " + name + ". A different Sodium may refuse to start with it."
    }
    private var addonsAvailable: Bool { addons.allSatisfy { (addonVersions[$0] ?? nil) != nil } }
    private var addonNote: String {
        let names = ["sodium": "Sodium", "iris": "Iris"]
        if addonVersions.isEmpty { return "Checking Modrinth…" }
        if let missing = addons.first(where: { (addonVersions[$0] ?? nil) == nil }) {
            return (names[missing] ?? missing) + " has no release for Minecraft " + game + " yet."
        }
        return addons.map { names[$0] ?? $0 }.joined(separator: " and ") + " from Modrinth, installed with "
            + JavaLoaders.name(loader) + " and kept up to date."
    }

    private func reloadAddonVersions() async {
        guard loader != "vanilla", JavaLoaders.runsSodium(loader), !game.isEmpty else { sodiumVersions = []; irisVersions = []; return }
        let (wantedGame, wantedLoader) = (game, loader)
        async let sodiumList = java.addonVersionList("sodium", game: wantedGame, loader: wantedLoader)
        async let irisList = java.addonVersionList("iris", game: wantedGame, loader: wantedLoader)
        let (sodiumFound, irisFound) = await (sodiumList, irisList)
        // a slower answer for a version or loader the player has since changed
        guard game == wantedGame, loader == wantedLoader else { return }
        sodiumVersions = sodiumFound
        irisVersions = irisFound
        // a version chosen for another game version or loader goes back to the newest
        if let pin = pins["sodium"], !sodiumVersions.contains(where: { $0.id == pin }) { pins["sodium"] = nil }
        if let pin = pins["iris"], !irisVersions.contains(where: { $0.id == pin }) { pins["iris"] = nil }
    }

    private func reloadLoaders() async {
        let (wantedGame, wantedLoader) = (game, loader)
        // the last loader's builds never show under this one while this one's are found
        if loaderVersionsFor != wantedLoader + " " + wantedGame {
            loaderVersions = []; loadingLoaders = wantedLoader != "vanilla"
        }
        await reloadAddonVersions()
        if addons.isEmpty { addonVersions = [:] }
        else {
            addonVersions = [:]
            let found = await java.addonVersions(game: wantedGame, loader: wantedLoader)
            guard game == wantedGame, loader == wantedLoader else { return }
            addonVersions = found
        }
        guard loader != "vanilla", !game.isEmpty else { loaderVersions = []; loadingLoaders = false; loaderVersionsFor = ""; return }
        loadingLoaders = loaderVersionsFor != wantedLoader + " " + wantedGame
        let listed = await java.loaderVersions(wantedLoader, game: wantedGame)
        // a slower answer for a version or loader the player has since changed
        guard game == wantedGame, loader == wantedLoader else { return }
        loadingLoaders = false
        loaderVersions = listed
        loaderVersionsFor = wantedLoader + " " + wantedGame
        if loaderVersion == nil || !listed.contains(where: { $0.id == loaderVersion }) {
            loaderVersion = (listed.first { $0.stable } ?? listed.first)?.id
        }
    }

    private func save() async {
        saving = true
        defer { saving = false }
        let trimmed = name.trimmingCharacters(in: .whitespaces)
        if let instance {
            let size = customSize ? (Int(width), Int(height)) : (nil, nil)
            if customSize && (size.0 == nil || size.1 == nil) { message = "Enter the window size in pixels."; return }
            let arguments = jvmArguments.split(separator: " ").map(String.init)
            if await java.save(instance, name: trimmed, game: game, loader: loader, loaderVersion: loaderVersion,
                               addons: addons, addonVersions: chosenPins, memory: defaultMemory ? nil : Int(memory), renderer: renderer, width: size.0, height: size.1,
                               jvmArguments: arguments, account: account) {
                dismiss()
            } else { message = java.error }
        } else if await java.create(name: trimmed, game: game, loader: loader, loaderVersion: loaderVersion, addons: addons,
                                           addonVersions: chosenPins) {
            dismiss()
        } else { message = java.error }
    }
}

/// A new installation from a modpack: Modrinth's or CurseForge's, searched here (for a game version and loader, if
/// chosen), or a .mrpack or CurseForge .zip from disk (scripts/launcher_java_modpacks.py).
struct JavaModpackPane: View {
    @ObservedObject private var java = JavaEditionModel.shared
    @Environment(\.dismiss) private var dismiss
    @AppStorage("javaModpackSource") private var source = "modrinth"
    @State private var query = ""
    /// "" for any
    @State private var game = ""
    @State private var loader = ""
    @State private var results: [JavaModpackHit] = []
    @State private var total = 0
    /// (true until the first search answers, so an empty list never reads "No modpacks found" before it)
    @State private var loading = true
    @State private var searchError: String?
    @State private var selected: JavaModpackHit?
    @State private var packVersions: [JavaModpackVersion] = []
    @State private var packVersion = ""
    @State private var name = ""
    @State private var installing = false
    /// an installation made from a pack that has files to add by hand
    @State private var made: JavaInstance?
    @State private var searchTask: Task<Void, Never>?

    var body: some View {
        if let made, let manual = made.modpack?.manual, !manual.isEmpty {
            VStack(alignment: .leading, spacing: 12) {
                Text(made.name + " is installed.").font(.system(size: 13, weight: .semibold))
                LauncherNote("The authors of these files allow downloads only on CurseForge’s site, so the pack installed without them. Download each from its page into the folder named, then play.")
                ScrollView { JavaManualFiles(files: manual, instance: made).padding(.vertical, 4) }.frame(maxHeight: 300)
                HStack { Spacer(); Button("Done") { dismiss() }.keyboardShortcut(.defaultAction) }
            }
        } else {
            search
        }
    }

    private var search: some View {
        VStack(alignment: .leading, spacing: 12) {
            if let selected {
                Button { self.selected = nil } label: { Label("Back to modpacks", systemImage: "chevron.left") }
                    .buttonStyle(LauncherButtonStyle()).disabled(installing)
                ScrollView {
                    JavaProjectOverview(project: selected.id, title: selected.title, summary: selected.description,
                                        icon: selected.icon, author: selected.author, website: selected.url) { EmptyView() }
                }.frame(height: 300)
                LauncherField(placeholder: "Installation name", text: $name)
                LauncherMenu(title: "Pack version", value: packVersions.first { $0.id == packVersion }.map { $0.number + details($0) } ?? "Loading versions…") {
                    ForEach(packVersions) { version in
                        LauncherMenuOption(version.number + details(version), selected: packVersion == version.id) { packVersion = version.id }
                    }
                }
            } else {
                HStack(spacing: 10) {
                    HStack(spacing: 4) {
                        LauncherChoice(title: "Modrinth", selected: source == "modrinth") { source = "modrinth" }
                        LauncherChoice(title: "CurseForge", selected: source == "curseforge") { source = "curseforge" }
                    }.frame(width: 200)
                    LauncherField(placeholder: "Search modpacks", text: $query)
                }
                HStack(spacing: 10) {
                    LauncherMenu(title: "", value: game.isEmpty ? "Any version" : game, compact: true) {
                        LauncherMenuOption("Any version", selected: game.isEmpty) { game = "" }
                        ForEach(java.versions.filter { $0.type == "release" }) { version in
                            LauncherMenuOption(version.id, selected: game == version.id) { game = version.id }
                        }
                    }
                    LauncherMenu(title: "", value: loader.isEmpty ? "Any loader" : JavaLoaders.name(loader), compact: true) {
                        LauncherMenuOption("Any loader", selected: loader.isEmpty) { loader = "" }
                        ForEach(JavaLoaders.all.dropFirst(), id: \.self) { item in
                            LauncherMenuOption(JavaLoaders.name(item), selected: loader == item) { loader = item }
                        }
                    }
                    Button { importFile() } label: { Label("Import file", systemImage: "square.and.arrow.down") }
                        .buttonStyle(LauncherButtonStyle()).disabled(installing)
                }
                ScrollView {
                    LazyVStack(spacing: 4) {
                        ForEach(results) { hit in row(hit) }
                        if results.isEmpty {
                            Text(loading ? "Searching…" : (searchError ?? "No modpacks found."))
                                .font(.system(size: 12)).foregroundStyle(LauncherTheme.muted).padding(.vertical, 40)
                        }
                    }
                }.frame(height: 360)
            }
            if installing {
                VStack(alignment: .leading, spacing: 6) {
                    if let event = java.progress, let total = event.totalBytes, total > 0 {
                        ProgressView(value: Double(event.completedBytes ?? 0), total: Double(total))
                    } else {
                        ProgressView().progressViewStyle(.linear)
                    }
                    LauncherNote(java.stepMessage ?? "Starting…")
                }
            }
            if let error = java.error, !installing { LauncherNote(error) }
            HStack {
                Text(total > 0 ? String(total) + " modpacks" : "").font(.system(size: 10)).foregroundStyle(LauncherTheme.muted)
                Spacer()
                Button("Cancel") { dismiss() }.buttonStyle(LauncherButtonStyle()).keyboardShortcut(.cancelAction).disabled(installing)
                Button("INSTALL") { install() }.buttonStyle(MintButtonStyle())
                    .keyboardShortcut(.defaultAction)
                    .disabled(selected == nil || packVersion.isEmpty || installing || java.busy || name.trimmingCharacters(in: .whitespaces).isEmpty)
            }
        }
        .task {
            if java.versions.isEmpty { await java.loadVersions(snapshots: false, old: false) }
            reload()
        }
        .onChange(of: source) { reload() }
        .onChange(of: game) { reload() }
        .onChange(of: loader) { reload() }
        .onChange(of: query) {
            searchTask?.cancel()
            searchTask = Task {
                try? await Task.sleep(for: .milliseconds(400))
                if !Task.isCancelled { await runSearch() }
            }
        }
    }

    private func details(_ version: JavaModpackVersion) -> String {
        var parts: [String] = []
        if let game = version.games.first { parts.append(game) }
        if let loader = version.loaders.first(where: { JavaLoaders.all.contains($0) }) { parts.append(JavaLoaders.name(loader)) }
        if let type = version.type, type != "release" { parts.append(type) }
        return parts.isEmpty ? "" : " (" + parts.joined(separator: ", ") + ")"
    }

    private func row(_ hit: JavaModpackHit) -> some View {
        Button { choose(hit) } label: { rowLabel(hit) }
            .buttonStyle(.plain)
            .accessibilityLabel(hit.title)
            .accessibilityAddTraits(selected?.id == hit.id ? .isSelected : [])
    }

    private func rowLabel(_ hit: JavaModpackHit) -> some View {
        HStack(alignment: .top, spacing: 10) {
            ContentIcon(url: hit.icon, size: 38)
            VStack(alignment: .leading, spacing: 2) {
                HStack(spacing: 6) {
                    Text(hit.title).font(.system(size: 13, weight: .semibold)).lineLimit(1)
                    Text((hit.author.map { "by " + $0 + " · " } ?? "") + Self.count(hit.downloads) + " downloads")
                        .font(.system(size: 10)).foregroundStyle(LauncherTheme.muted).lineLimit(1)
                }
                Text(hit.description).font(.system(size: 11)).foregroundStyle(LauncherTheme.muted).lineLimit(2)
            }
            Spacer(minLength: 0)
        }
        .padding(8)
        .background(selected?.id == hit.id ? LauncherTheme.mint.opacity(0.18) : Color.clear,
                    in: RoundedRectangle(cornerRadius: LauncherLook.radius(8, 3)))
        .contentShape(Rectangle())
    }

    static func count(_ value: Int) -> String {
        value >= 1_000_000 ? String(format: "%.1fM", Double(value) / 1_000_000)
            : value >= 1_000 ? String(format: "%.0fK", Double(value) / 1_000) : String(value)
    }

    private func reload() {
        searchTask?.cancel()
        searchTask = Task { await runSearch() }
    }

    private func runSearch() async {
        loading = true
        defer { loading = false }
        do {
            let found = try await java.searchModpacks(source: source, query: query, game: game.isEmpty ? nil : game,
                                                      loader: loader.isEmpty ? nil : loader)
            guard !Task.isCancelled else { return }
            results = found.hits; total = found.total; searchError = nil
            if let selected, !found.hits.contains(where: { $0.id == selected.id }) { self.selected = nil }
        } catch {
            guard !Task.isCancelled else { return }
            results = []; total = 0; searchError = error.localizedDescription
        }
    }

    private func choose(_ hit: JavaModpackHit) {
        guard selected?.id != hit.id else { return }
        if name.isEmpty || name == selected?.title { name = String(hit.title.prefix(48)) }
        selected = hit
        packVersions = []; packVersion = ""
        Task {
            let listed = await java.modpackVersions(hit.id)
            guard selected?.id == hit.id else { return }
            // the versions for the chosen game version and loader first, as the search was for them
            packVersions = listed
            let fitting = listed.first { version in
                (game.isEmpty || version.games.contains(game)) && (loader.isEmpty || version.loaders.contains(loader))
                    && (version.type ?? "release") == "release"
            }
            packVersion = (fitting ?? listed.first { ($0.type ?? "release") == "release" } ?? listed.first)?.id ?? ""
        }
    }

    private func install() {
        guard let selected else { return }
        installing = true
        Task {
            let result = await java.installModpack(project: selected.id, version: packVersion.isEmpty ? nil : packVersion,
                                                   name: name.trimmingCharacters(in: .whitespaces))
            installing = false
            finish(result)
        }
    }

    private func importFile() {
        let panel = NSOpenPanel()
        panel.allowedContentTypes = [UTType(filenameExtension: "mrpack") ?? .zip, .zip]
        panel.allowsMultipleSelection = false
        panel.message = "Choose a Modrinth modpack (.mrpack) or a CurseForge modpack (.zip)."
        panel.prompt = "Install Modpack"
        guard panel.runModal() == .OK, let url = panel.url else { return }
        installing = true
        Task {
            let result = await java.installModpack(file: url, name: nil)
            installing = false
            finish(result)
        }
    }

    private func finish(_ result: JavaInstance?) {
        guard let result else { return }
        if let manual = result.modpack?.manual, !manual.isEmpty { made = result } else { dismiss() }
    }
}

/// Modpack files to add by hand (their authors allow downloads only on CurseForge's site), each with its page.
struct JavaManualFiles: View {
    @ObservedObject private var java = JavaEditionModel.shared
    let files: [JavaManualFile]
    let instance: JavaInstance

    var body: some View {
        VStack(alignment: .leading, spacing: 6) {
            ForEach(files, id: \.self) { file in
                HStack(spacing: 8) {
                    VStack(alignment: .leading, spacing: 1) {
                        Text(file.title).font(.system(size: 12, weight: .medium)).lineLimit(1)
                        Text(file.file + " → " + file.folder).font(.system(size: 10)).foregroundStyle(LauncherTheme.muted).lineLimit(1)
                    }
                    Spacer()
                    if let url = file.url.flatMap(URL.init(string:)) { Link("Open page", destination: url).font(.system(size: 11)) }
                }
            }
            Button("Open mods folder") { java.openFolder(instance, subfolder: "mods") }
        }
    }
}

// MARK: - Accounts

/// Java Edition's sign-ins, on the Accounts page: Mojang accepts only its own launcher's Microsoft client, so Java
/// Edition signs in apart from Bedrock (with a code at microsoft.com/link), and shows which Bedrock account is the
/// same. A local profile is the other way in: a username and a skin, with no sign-in at all.
struct JavaAccountsPanel: View {
    @EnvironmentObject private var model: LauncherModel
    @ObservedObject private var java = JavaEditionModel.shared
    @State private var creatingLocal = false

    var body: some View {
        LauncherPanel(title: "JAVA EDITION") {
            if java.signingIn {
                LauncherNote(java.signInMessage)
                if let code = java.signInCode {
                    Text(code).font(.system(size: 27, weight: .bold, design: .monospaced)).tracking(2).textSelection(.enabled)
                        .frame(maxWidth: .infinity).padding(.vertical, 16)
                        .background(LauncherTheme.frame.opacity(0.4), in: RoundedRectangle(cornerRadius: LauncherLook.radius(13, 4)))
                    Button("OPEN MICROSOFT", action: java.openSignIn).buttonStyle(MintButtonStyle())
                    HStack { Button("Copy code", action: java.copySignInCode); Button("Cancel", action: java.cancelSignIn) }
                    if let deadline = java.signInExpires { LauncherNote("Expires at " + deadline.formatted(date: .omitted, time: .shortened)) }
                } else {
                    ProgressView().controlSize(.small)
                    Button("Cancel sign-in", action: java.cancelSignIn)
                }
            } else {
                // signed-in Java accounts show as squares under Saved Accounts
                if let current = java.accounts.current {
                    LauncherDetail(title: "Playing Java as", value: current.name)
                }
                Button(java.accounts.accounts.isEmpty ? "SIGN IN TO JAVA EDITION" : "ADD JAVA ACCOUNT") { java.signIn() }
                    .buttonStyle(MintButtonStyle())
                Button("CREATE LOCAL PROFILE") { creatingLocal = true }
                    .buttonStyle(LauncherButtonStyle())
                LauncherToggle(title: "Play offline when Microsoft can’t be reached",
                               detail: "Without a connection, an account that has signed in here plays downloaded installations offline: singleplayer and LAN work, online servers don’t.",
                               isOn: Binding(get: { java.accounts.offline }, set: { on in Task { await java.setOffline(on) } }))
                LauncherNote("Java Edition signs in with the Microsoft account that owns it, using a code at microsoft.com/link. Only a renewable sign-in is kept, in your Keychain.")
                LauncherNote("A local profile plays with no sign-in at all: a username and a skin of your own, for installations from other launchers, singleplayer and LAN. Servers that check accounts turn it away.")
                if let error = java.error { LauncherNote(error) }
            }
        }
        .sheet(isPresented: $creatingLocal) { JavaLocalProfileSheet(account: nil) }
        .task {
            java.attach(model)
            await java.refresh()
        }
    }
}

/// Creating or editing a local profile: its username, and a skin PNG of the player's own (kept under
/// DATA/java/skins, shown on the account tiles — the game shows it where skins come from local files).
struct JavaLocalProfileSheet: View {
    @ObservedObject private var java = JavaEditionModel.shared
    @Environment(\.dismiss) private var dismiss
    let account: JavaAccount?

    @State private var name = ""
    @State private var chosenSkin: String?
    @State private var storedSkin: String?
    @State private var originalSkin: String?
    @State private var message: String?
    @State private var saving = false

    private var skinPath: String? { chosenSkin ?? storedSkin }
    private var validName: Bool { name.range(of: "^[A-Za-z0-9_]{1,16}$", options: .regularExpression) != nil }

    var body: some View {
        VStack(alignment: .leading, spacing: 16) {
            Text(account == nil ? "Local profile" : "Edit local profile").font(.system(size: 18, weight: .bold))
            HStack(alignment: .top, spacing: 14) {
                PlayerPortrait(name: name.isEmpty ? "?" : name, imagePath: skinPath, skin: skinPath != nil, size: 54)
                VStack(alignment: .leading, spacing: 6) {
                    TextField("Username", text: $name, prompt: Text("Steve"))
                    LauncherNote("1–16 letters, numbers or underscores: the name the game plays as.")
                }
            }
            HStack(spacing: 10) {
                Button(skinPath == nil ? "CHOOSE SKIN…" : "CHANGE SKIN…") { chooseSkin() }
                    .buttonStyle(LauncherButtonStyle())
                if skinPath != nil {
                    Button("Remove skin") { chosenSkin = nil; storedSkin = nil }.buttonStyle(.plain)
                }
                Spacer(minLength: 0)
            }
            LauncherNote("A local profile plays with no Microsoft sign-in: installations from other launchers, "
                         + "singleplayer and LAN. Servers that check accounts turn it away. The skin is kept with "
                         + "the profile and shown here; in the game it appears where skins come from local files, "
                         + "such as skin mods.")
            if let message { LauncherNote(message) }
            HStack {
                Spacer(minLength: 0)
                Button("Cancel") { dismiss() }.keyboardShortcut(.cancelAction)
                Button(account == nil ? "Create" : "Save") { Task { await save() } }
                    .keyboardShortcut(.defaultAction)
                    .disabled(saving || !validName)
            }
        }
        .padding(22).frame(width: 480)
        .task {
            if let account {
                name = account.name
                originalSkin = account.local ? account.skin : nil
                storedSkin = originalSkin
            }
        }
    }

    private func chooseSkin() {
        let panel = NSOpenPanel()
        panel.canChooseFiles = true
        panel.canChooseDirectories = false
        panel.allowsMultipleSelection = false
        panel.allowedContentTypes = [.png]
        panel.message = "Choose a Minecraft skin: a PNG, 64×64 or the classic 64×32."
        panel.prompt = "Choose Skin"
        panel.directoryURL = FileManager.default.homeDirectoryForCurrentUser
        guard panel.runModal() == .OK, let url = panel.url else { return }
        chosenSkin = url.path
    }

    private func save() async {
        saving = true
        defer { saving = false }
        let trimmed = name.trimmingCharacters(in: .whitespaces)
        let ok: Bool
        if let account {
            let removed = originalSkin != nil && skinPath == nil
            ok = await java.editLocalProfile(account, name: trimmed, skin: chosenSkin, clearSkin: removed)
        } else {
            ok = await java.createLocalProfile(name: trimmed, skin: chosenSkin)
        }
        if ok { dismiss() } else { message = java.error }
    }
}
