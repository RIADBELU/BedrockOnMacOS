import AppKit
import SwiftUI

/// Java Edition's launcher settings (launcher_java_settings.py): what every installation uses unless its own settings
/// say otherwise, as CurseForge, the Modrinth App and Prism Launcher arrange them. Memory and Java, Java arguments,
/// environment variables, the game window, launch hooks, and what Blockintosh does while the game runs.
struct JavaSettings: Decodable, Equatable {
    var memory: Int
    var java: [String: String]
    var jvmArguments: [String]
    var environment: [String: String]
    var width: Int?
    var height: Int?
    var fullscreen: Bool
    var preLaunch: String
    var wrapper: String
    var postExit: String
}

/// A Java version Blockintosh downloaded (Azul Zulu)
struct JavaRuntime: Decodable, Equatable {
    let version: String?
    let path: String
}

struct JavaSettingsState: Decodable {
    let settings: JavaSettings
    let runtimes: [String: JavaRuntime]
}

/// What Blockintosh does while a Java Edition game runs (Prism's "close the launcher after the game window opens", the
/// CurseForge app's launcher behavior)
enum JavaLauncherBehavior {
    static let hideKey = "javaHideWhilePlaying"
    static let reopenKey = "javaReopenAfterPlaying"

    @MainActor static func gameChanged(from wasRunning: Bool, to running: Bool) {
        guard wasRunning != running, UserDefaults.standard.bool(forKey: hideKey) else { return }
        if running {
            NSApp.hide(nil)
        } else if UserDefaults.standard.object(forKey: reopenKey) as? Bool ?? true {
            NSApp.unhide(nil)
            NSApp.activate(ignoringOtherApps: true)
        }
    }
}

/// The Java versions Minecraft versions ask for: 8 (up to 1.16), 16 (1.17), 17 (1.18 to 1.20.4), 21 (1.20.5 and
/// later) and 25 (the newest snapshots)
private let javaMajors: [(major: String, minecraft: String)] = [("8", "Minecraft 1.16 and older"), ("16", "Minecraft 1.17"),
                                                                ("17", "Minecraft 1.18 to 1.20.4"), ("21", "Minecraft 1.20.5 and later"),
                                                                ("25", "The newest snapshots")]

/// Settings' panels with Java Edition selected, in Settings' design for either look.
struct JavaSettingsPanels: View {
    @EnvironmentObject private var model: LauncherModel
    @ObservedObject private var java = JavaEditionModel.shared
    @AppStorage(JavaLauncherBehavior.hideKey) private var hideWhilePlaying = false
    @AppStorage(JavaLauncherBehavior.reopenKey) private var reopenAfterPlaying = true

    @State private var memory = 4096.0
    @State private var jvmArguments = ""
    @State private var environment = ""
    @State private var customSize = false
    @State private var width = "1280"
    @State private var height = "720"
    @State private var preLaunch = ""
    @State private var wrapper = ""
    @State private var postExit = ""
    /// why the last change in a panel wasn't saved, by panel
    @State private var problems: [String: String] = [:]
    @State private var loaded = false

    private var memoryLimit: Double {
        let gigabytes = Double(ProcessInfo.processInfo.physicalMemory) / 1_073_741_824
        return max(2048, min(32768, (gigabytes * 0.75).rounded(.down) * 1024))
    }

    var body: some View {
        VStack(spacing: 20) {
            graphicsPanel
            memoryPanel
            argumentsPanel
            windowPanel
            hooksPanel
            behaviorPanel
        }
        .disabled(!loaded)
        .task {
            java.attach(model)
            await java.loadSettings()
            take(java.settings)
            loaded = java.settings != nil
            // the installations, when Settings opens before Java's Play page
            if java.status == nil { await java.refresh() }
            // which versions have Vulkan and WineMetalGL, for the Graphics panel
            if java.versions.isEmpty { await java.loadVersions(snapshots: false, old: false) }
        }
    }

    // MARK: Panels

    /// The selected installation's renderer, as its own settings show it: each installation keeps its own.
    private var graphicsPanel: some View {
        LauncherPanel(title: "GRAPHICS", badge: java.selectedInstance.map { rendererTitle($0.renderer ?? "winemetalgl") }) {
            if let instance = java.selectedInstance {
                let version = java.versions.first { $0.id == instance.game }
                let vulkan = java.status?.vulkan == true && version?.vulkan != false
                let chosen = instance.renderer ?? "winemetalgl"
                if java.instances.count > 1 {
                    HStack {
                        Text("Installation").font(.system(size: 12, weight: .semibold))
                        Spacer()
                        Picker("Installation", selection: Binding(get: { instance.id }, set: { java.selectedInstanceID = $0 })) {
                            ForEach(java.instances) { Text($0.name).tag($0.id) }
                        }.labelsHidden().frame(width: 230)
                    }
                    LauncherDivider()
                }
                HStack(spacing: 8) {
                    rendererButton("WineMetalGL", "winemetalgl", chosen: chosen, instance: instance)
                    rendererButton("Vulkan", "vulkan", chosen: chosen, instance: instance).disabled(!vulkan)
                    rendererButton("Apple OpenGL", "apple", chosen: chosen, instance: instance)
                }
                switch chosen {
                case "vulkan": LauncherNote("Minecraft’s own newer renderer, on the MoltenVK in Blockintosh Wine. Mojang still calls it experimental, and mods that draw with OpenGL can fail on it.")
                case "apple": LauncherNote("The Mac’s own OpenGL 4.1. Try it if a version or mod misbehaves on WineMetalGL.")
                default: LauncherNote("OpenGL 4.6 on Metal, so shader packs get their full features.")
                }
                if java.status?.vulkan == false, let reason = java.status?.vulkanReason {
                    LauncherNote(reason)
                } else if !vulkan {
                    LauncherNote("Vulkan needs Minecraft 26.2 or later; " + instance.name + " plays Minecraft " + instance.game + ".")
                }
                if let version, !version.winemetalgl {
                    LauncherNote("Minecraft " + version.id + " uses LWJGL 2, so it plays with Apple’s OpenGL.")
                }
                LauncherNote("For " + instance.name + ", from its next launch. Each installation keeps its own renderer.")
                problem("graphics")
            } else if java.status == nil {
                LauncherNote("Loading your installations…")
            } else {
                LauncherNote("Add an installation first. Each one keeps its own renderer: WineMetalGL, Vulkan or Apple’s OpenGL.")
            }
        }
    }

    private func rendererTitle(_ renderer: String) -> String {
        ["vulkan": "Vulkan", "apple": "Apple OpenGL"][renderer] ?? "WineMetalGL"
    }

    private func rendererButton(_ title: String, _ renderer: String, chosen: String, instance: JavaInstance) -> some View {
        let selected = renderer == chosen
        return Button {
            Task { problems["graphics"] = await java.setRenderer(renderer, for: instance) }
        } label: {
            HStack(spacing: 7) {
                if selected { Image(systemName: "checkmark") }
                Text(title).font(.system(size: 12, weight: .semibold))
            }.frame(maxWidth: .infinity).padding(.vertical, 11)
                .foregroundStyle(selected ? LauncherTheme.mint : LauncherTheme.muted)
                .background(selected ? LauncherTheme.mint.opacity(0.1) : Color.white.opacity(0.025))
                .clipShape(RoundedRectangle(cornerRadius: LauncherLook.radius(11, 4)))
                .overlay(RoundedRectangle(cornerRadius: LauncherLook.radius(11, 4)).strokeBorder(selected ? LauncherTheme.mint.opacity(0.4) : Color.white.opacity(0.08)))
        }.buttonStyle(.plain).launcherDisabledLook()
            .accessibilityValue(selected ? "Selected" : "Not selected")
    }

    private var memoryPanel: some View {
        LauncherPanel(title: "JAVA & MEMORY", badge: String(format: "%.1f GB", memory / 1024)) {
            VStack(alignment: .leading, spacing: 8) {
                Text("Memory").font(.system(size: 12, weight: .semibold))
                Slider(value: $memory, in: 1024...memoryLimit, step: 512) { editing in
                    if !editing { save("memory", ["memory": Int(memory)]) }
                }.controlSize(.small).accessibilityValue(String(format: "%.1f gigabytes", memory / 1024))
                LauncherNote("The most memory an installation may use, unless its own settings set it. Blockintosh suggests up to "
                             + String(format: "%.0f GB", memoryLimit / 1024) + " on this Mac.")
            }
            LauncherDivider()
            ForEach(javaMajors, id: \.major) { entry in javaRow(entry.major, for: entry.minecraft) }
            LauncherNote("Each Minecraft version plays with the Java it asks for. Blockintosh downloads Azul Zulu when it’s needed; choose your own (a java program or a JDK’s folder) to use it instead.")
            problem("memory")
        }
    }

    private func javaRow(_ major: String, for minecraft: String) -> some View {
        let chosen = java.settings?.java[major]
        let downloaded = java.runtimes[major]
        return HStack(alignment: .center, spacing: 12) {
            VStack(alignment: .leading, spacing: 4) {
                Text("Java " + major).font(.system(size: 12, weight: .semibold))
                Text(minecraft).font(.system(size: 9)).foregroundStyle(LauncherTheme.muted)
            }.frame(width: 150, alignment: .leading)
            Text(chosen ?? downloaded.map { "Zulu " + ($0.version ?? major) } ?? "Downloads when needed")
                .font(.system(size: 10, design: chosen == nil ? .default : .monospaced))
                .foregroundStyle(chosen == nil ? LauncherTheme.muted : LauncherTheme.text)
                .lineLimit(1).truncationMode(.middle).frame(maxWidth: .infinity, alignment: .leading)
                .help(chosen ?? downloaded?.path ?? "")
            if chosen != nil {
                Button("Use Blockintosh’s") { save("memory", ["java": [major: ""]]) }
                    .buttonStyle(.plain).font(.system(size: 10, weight: .semibold)).foregroundStyle(LauncherTheme.muted)
            }
            Button("Choose") { choose(major) }
                .font(.system(size: 10, weight: .semibold))
                .help("Choose your own Java " + major).accessibilityLabel("Choose Java " + major)
        }.accessibilityElement(children: .contain)
    }

    private var argumentsPanel: some View {
        LauncherPanel(title: "JAVA ARGUMENTS & ENVIRONMENT") {
            VStack(alignment: .leading, spacing: 8) {
                Text("Java arguments").font(.system(size: 12, weight: .semibold))
                LauncherField(placeholder: "-XX:+UseG1GC -XX:MaxGCPauseMillis=50", text: $jvmArguments)
                    .font(.system(size: 11, design: .monospaced))
                    .onSubmit { saveArguments() }
                LauncherNote("For every installation, ahead of its own. Memory and the game’s own arguments are set by Blockintosh.")
            }
            LauncherDivider()
            VStack(alignment: .leading, spacing: 8) {
                Text("Environment variables").font(.system(size: 12, weight: .semibold))
                TextEditor(text: $environment)
                    .font(.system(size: 11, design: .monospaced)).scrollContentBackground(.hidden)
                    .frame(height: 64).padding(8)
                    .background(LauncherTheme.text.opacity(0.045), in: RoundedRectangle(cornerRadius: LauncherLook.radius(12)))
                    .accessibilityLabel("Environment variables, one NAME=value a line")
                LauncherNote("One NAME=value a line, set for the game and the launch commands.")
            }
            HStack {
                problem("arguments")
                Spacer(minLength: 0)
                Button("SAVE") { saveArguments() }.buttonStyle(MintButtonStyle()).disabled(!argumentsChanged)
            }
        }
    }

    private var windowPanel: some View {
        LauncherPanel(title: "GAME WINDOW") {
            LauncherToggle(title: "Full screen", detail: "Minecraft starts in full screen, unless an installation sets its own window size.",
                           isOn: Binding(get: { java.settings?.fullscreen ?? false },
                                         set: { on in save("window", ["fullscreen": on]) }))
            LauncherDivider()
            LauncherToggle(title: "Window size", detail: "The window Minecraft opens in. Off, Minecraft chooses (854 × 480).",
                           isOn: Binding(get: { customSize }, set: { on in
                               customSize = on
                               if !on { save("window", ["width": NSNull(), "height": NSNull()]) }
                           }))
            if customSize {
                HStack(spacing: 8) {
                    LauncherField(placeholder: "Width", text: $width).frame(width: 90).onSubmit { saveSize() }
                    Text("×").foregroundStyle(LauncherTheme.muted)
                    LauncherField(placeholder: "Height", text: $height).frame(width: 90).onSubmit { saveSize() }
                    Spacer(minLength: 0)
                    Button("SAVE") { saveSize() }.buttonStyle(MintButtonStyle()).disabled(!sizeChanged)
                }
            }
            problem("window")
        }
    }

    private var hooksPanel: some View {
        LauncherPanel(title: "LAUNCH HOOKS") {
            hookField("Pre-launch command", text: $preLaunch, prompt: "say \"Starting $INST_NAME\"",
                      note: "Runs before Minecraft starts; if it fails, Minecraft doesn’t start.")
            hookField("Wrapper command", text: $wrapper, prompt: "/usr/bin/caffeinate -i",
                      note: "Starts Minecraft, with Java and its arguments after it.")
            hookField("Post-exit command", text: $postExit, prompt: "open \"$INST_MC_DIR/screenshots\"",
                      note: "Runs after Minecraft quits.")
            LauncherNote("Shell commands, as Prism Launcher and the Modrinth App run them, with INST_ID, INST_NAME, INST_DIR, INST_MC_DIR and INST_JAVA set. Their output goes to Activity.")
            HStack {
                problem("hooks")
                Spacer(minLength: 0)
                Button("SAVE") {
                    save("hooks", ["preLaunch": preLaunch, "wrapper": wrapper, "postExit": postExit])
                }.buttonStyle(MintButtonStyle()).disabled(!hooksChanged)
            }
        }
    }

    private var behaviorPanel: some View {
        LauncherPanel(title: "WHILE PLAYING") {
            LauncherToggle(title: "Hide Blockintosh", detail: "Hides the launcher once Minecraft starts.", isOn: $hideWhilePlaying)
            if hideWhilePlaying {
                LauncherToggle(title: "Show Blockintosh again after playing", detail: "Brings the launcher back when Minecraft quits.",
                               isOn: $reopenAfterPlaying)
            }
        }
    }

    // MARK: Pieces

    private func hookField(_ title: String, text: Binding<String>, prompt: String, note: String) -> some View {
        VStack(alignment: .leading, spacing: 8) {
            Text(title).font(.system(size: 12, weight: .semibold))
            LauncherField(placeholder: prompt, text: text).font(.system(size: 11, design: .monospaced))
            LauncherNote(note)
        }
    }

    @ViewBuilder private func problem(_ panel: String) -> some View {
        if let message = problems[panel] {
            Label(message, systemImage: "exclamationmark.triangle.fill").font(.system(size: 10))
                .foregroundStyle(LauncherAccent.red.face).fixedSize(horizontal: false, vertical: true)
        }
    }

    // MARK: Saving

    private var argumentsChanged: Bool {
        guard let settings = java.settings else { return false }
        return words(jvmArguments) != settings.jvmArguments || parsedEnvironment != settings.environment
    }

    private var sizeChanged: Bool {
        guard let settings = java.settings else { return false }
        return Int(width) != settings.width || Int(height) != settings.height
    }

    private var hooksChanged: Bool {
        guard let settings = java.settings else { return false }
        return preLaunch.trimmingCharacters(in: .whitespaces) != settings.preLaunch
            || wrapper.trimmingCharacters(in: .whitespaces) != settings.wrapper
            || postExit.trimmingCharacters(in: .whitespaces) != settings.postExit
    }

    private func words(_ text: String) -> [String] { text.split(whereSeparator: \.isWhitespace).map(String.init) }

    /// NAME=value lines; a line without = is kept as a name with no value, so the backend says what's wrong with it
    private var parsedEnvironment: [String: String] {
        var result: [String: String] = [:]
        for line in environment.split(whereSeparator: \.isNewline) {
            let text = line.trimmingCharacters(in: .whitespaces)
            guard !text.isEmpty, !text.hasPrefix("#") else { continue }
            let parts = text.split(separator: "=", maxSplits: 1, omittingEmptySubsequences: false)
            result[String(parts[0]).trimmingCharacters(in: .whitespaces)] = parts.count > 1 ? String(parts[1]) : ""
        }
        return result
    }

    private func saveArguments() {
        save("arguments", ["jvmArguments": words(jvmArguments), "environment": parsedEnvironment])
    }

    private func saveSize() {
        guard let w = Int(width), let h = Int(height) else {
            problems["window"] = "Enter the window size in pixels."
            return
        }
        save("window", ["width": w, "height": h])
    }

    private func choose(_ major: String) {
        let panel = NSOpenPanel()
        panel.title = "Choose Java " + major
        panel.message = "Choose a java program, or a JDK’s or JRE’s folder, for Java " + major + "."
        panel.prompt = "Choose"
        panel.canChooseFiles = true
        panel.canChooseDirectories = true
        panel.treatsFilePackagesAsDirectories = true
        panel.allowsMultipleSelection = false
        panel.directoryURL = URL(fileURLWithPath: "/Library/Java/JavaVirtualMachines", isDirectory: true)
        guard panel.runModal() == .OK, let url = panel.url else { return }
        save("memory", ["java": [major: url.path]])
    }

    private func save(_ panel: String, _ changes: [String: Any]) {
        Task {
            problems[panel] = await java.saveSettings(changes)
            if problems[panel] == nil { take(java.settings) }
        }
    }

    /// show saved settings in the fields
    private func take(_ settings: JavaSettings?) {
        guard let settings else { return }
        memory = Double(settings.memory)
        jvmArguments = settings.jvmArguments.joined(separator: " ")
        environment = settings.environment.sorted { $0.key < $1.key }.map { $0.key + "=" + $0.value }.joined(separator: "\n")
        customSize = settings.width != nil
        if let w = settings.width, let h = settings.height { width = String(w); height = String(h) }
        preLaunch = settings.preLaunch; wrapper = settings.wrapper; postExit = settings.postExit
    }
}

/// The Java versions Blockintosh has downloaded, beside Settings' panels
struct JavaRuntimesPanel: View {
    @ObservedObject private var java = JavaEditionModel.shared

    var body: some View {
        LauncherPanel(title: "JAVA VERSIONS") {
            if java.runtimes.isEmpty {
                LauncherNote("None downloaded yet. Blockintosh downloads the Java a Minecraft version needs the first time it plays.")
            } else {
                ForEach(java.runtimes.keys.sorted { (Int($0) ?? 0) < (Int($1) ?? 0) }, id: \.self) { major in
                    LauncherDetail(title: "Java " + major, value: "Zulu " + (java.runtimes[major]?.version ?? major))
                }
                if let path = java.runtimes.values.first?.path {
                    LauncherAction(title: "Show in Finder", symbol: "folder") {
                        NSWorkspace.shared.activateFileViewerSelecting([URL(fileURLWithPath: path)])
                    }
                }
            }
            if java.settings?.java.isEmpty == false {
                LauncherNote("Your own Java plays " + (java.settings?.java.keys.sorted { (Int($0) ?? 0) < (Int($1) ?? 0) }
                    .map { "Java " + $0 }.joined(separator: ", ") ?? "") + ".")
            }
        }
    }
}
