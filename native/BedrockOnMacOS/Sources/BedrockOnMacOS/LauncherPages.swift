import SwiftUI

struct BuildsPage: View {
    @EnvironmentObject private var model: LauncherModel
    let navigate: (LauncherPage) -> Void
    var body: some View {
        page.task { model.refreshCatalogueIfOld() }
            .onReceive(NotificationCenter.default.publisher(for: NSApplication.didBecomeActiveNotification)) { _ in
                if !model.catalogue.isEmpty { model.refreshCatalogueIfOld() }
            }
    }
    private var page: some View {
        LauncherPageShell(title: "Minecraft builds", subtitle: "\(model.installed.count) installed · shared by all profiles") {
            Button { model.refreshCatalogue() } label: { Label(model.loadingCatalogue ? "LOADING" : "REFRESH VERSIONS", systemImage: "arrow.clockwise") }
                .buttonStyle(MintButtonStyle()).disabled(model.loadingCatalogue)
        } content: {
            LauncherColumns {
                DashboardSection(title: "YOUR LIBRARY") {
                    DashboardFrame {
                        if model.installed.isEmpty {
                            LauncherEmpty(title: "Your library starts here", message: "Choose an edition and install Minecraft with your Microsoft account and license.", symbol: "cube")
                        } else {
                            LazyVGrid(columns: [GridItem(.adaptive(minimum: 260), spacing: 10)], spacing: 10) {
                                ForEach(model.installed) { build in buildCard(build) }
                            }
                        }
                    }.fixedSize(horizontal: false, vertical: true)
                }
            } aside: {
                VStack(spacing: 20) {
                    LauncherPanel(title: "INSTALL A BUILD") {
                        HStack(spacing: 6) {
                            LauncherChoice(title: "RELEASE", selected: !model.iosSelected && model.edition == "release") { setEdition("release") }
                            LauncherChoice(title: "PREVIEW", selected: !model.iosSelected && model.edition == "preview") { setEdition("preview") }
                            if LauncherRelease.isUWPPrototype || model.uwpExperimental {
                                LauncherChoice(title: "WIN 10", selected: !model.iosSelected && model.edition == "uwp") { setEdition("uwp") }
                            }
                            IOSEditionChoice(ios: model.ios)
                        }.disabled(!model.canOperate)
                        if model.iosSelected {
                            IOSEditionPanel(ios: model.ios)
                        } else {
                        if model.uwpAvailable && !model.uwpExperimental && !LauncherRelease.isUWPPrototype {
                            LauncherNote("Windows 10 Edition (UWP) builds are an experiment: turn them on in Settings → Experimental.")
                        }
                        versionList.disabled(!model.canOperate)
                        BuildDownloadOptions(edition: model.edition, latest: model.downloadVersion == "latest")
                        if let progress = model.buildDownload {
                            BuildDownloadIndicator(progress: progress)
                            ProgressView(value: progress.fraction).progressViewStyle(.linear).tint(LauncherTheme.mint)
                                .accessibilityLabel("Minecraft download progress")
                        } else {
                            Button(action: model.install) { Label("INSTALL BUILD", systemImage: "arrow.down.circle.fill") }
                                .buttonStyle(MintButtonStyle()).disabled(!model.canOperate)
                        }
                        if model.edition == "uwp" {
                            LauncherNote("Windows 10 Edition (UWP) builds are experimental. They come from Windows Update after Microsoft confirms your Store account owns Minecraft for Windows, and run on Rosetta with GPTK or Mullion" + (model.uwpFEXAvailable ? ", or on FEX with Mullion" : "") + ". Profiles with an Xbox account sign in to Xbox in the game; online features are still limited. The game is told it is licensed only when Microsoft issues your Store account a licence at launch.")
                        }
                        LauncherDetails(title: "About installation") {
                            LauncherNote("Builds install beside the ones you have; nothing is replaced. Select one for a profile in Play or Profiles. Downloads require your Microsoft Store account and Minecraft license. The selected profile’s runtime is prepared automatically.")
                        }
                        }
                    }
                    .task { await model.ios.refresh() }
                    LauncherPanel(title: "READY TO LAUNCH") {
                        Text(model.selectedBuild?.version ?? "No build selected").font(.system(size: 17, weight: .semibold))
                        LauncherNote(model.selectedProfileName)
                        LauncherAction(title: "Go to Play", symbol: "play") { navigate(.play) }.disabled(model.selectedBuild == nil)
                    }
                }
            }
        }
    }
    private func setEdition(_ value: String) {
        model.iosSelected = false
        model.edition = value; model.catalogue = []; model.downloadVersion = "latest"
        model.refreshCatalogue()
    }
    /// every version Microsoft offers for this edition, visible and selectable; installed ones are marked
    private var versionList: some View {
        VStack(alignment: .leading, spacing: 7) {
            HStack {
                Text("VERSION").font(.system(size: 7, weight: .heavy)).tracking(1).foregroundStyle(LauncherTheme.muted)
                Spacer()
                if model.loadingCatalogue { ProgressView().controlSize(.mini) }
            }
            ScrollView {
                VStack(spacing: 3) {
                    // Microsoft's own newest; the numbered list below can be hours behind a release
                    versionRow("latest", title: "Latest from Microsoft Store", tag: model.edition == "uwp" ? nil : "NEWEST")
                    ForEach(model.catalogue) { build in
                        let installed = model.installed.contains { $0.edition == model.edition && $0.version == build.version }
                        // Windows 10 Edition's list comes from Windows Update itself, so its top entry is the newest
                        let newest = model.edition == "uwp" && build.id == model.catalogue.first?.id
                        versionRow(build.version, title: build.version, tag: installed ? "INSTALLED" : newest ? "NEWEST" : nil)
                    }
                    if model.catalogue.isEmpty && !model.loadingCatalogue {
                        Text("Versions couldn’t be loaded. Refresh to try again.").font(.system(size: 10))
                            .foregroundStyle(LauncherTheme.muted).frame(maxWidth: .infinity, alignment: .leading).padding(8)
                    }
                }.padding(4)
            }.frame(height: 196)
                .background(LauncherTheme.text.opacity(0.03), in: RoundedRectangle(cornerRadius: LauncherLook.radius(12, 4)))
            if model.edition != "uwp" { LauncherNote(catalogueNote) }
        }
    }
    private var catalogueNote: String {
        let note = "Numbered versions come from a community index and can be a few hours behind a new release. Latest from Microsoft Store comes straight from Microsoft."
        guard model.catalogueStale, let fetched = model.catalogueFetchedAt else { return note }
        return "The index couldn’t be reached. This list was saved " + fetched.formatted(date: .abbreviated, time: .shortened) + ". " + note
    }
    private func versionRow(_ value: String, title: String, tag: String?) -> some View {
        let selected = model.downloadVersion == value
        return Button { model.downloadVersion = value } label: {
            HStack(spacing: 8) {
                Image(systemName: selected ? "checkmark.circle.fill" : "circle").font(.system(size: 11))
                    .foregroundStyle(selected ? LauncherTheme.mint : LauncherTheme.muted)
                Text(title).font(.system(size: 11, weight: selected ? .semibold : .regular)).lineLimit(1)
                Spacer(minLength: 4)
                if let tag {
                    Text(tag).font(.system(size: 7, weight: .heavy)).tracking(0.7)
                        .foregroundStyle(tag == "INSTALLED" ? LauncherTheme.muted : LauncherTheme.mint)
                }
            }.padding(.horizontal, 9).padding(.vertical, 7)
                .background(selected ? LauncherTheme.mint.opacity(0.1) : .clear, in: RoundedRectangle(cornerRadius: LauncherLook.radius(8, 4)))
                .contentShape(RoundedRectangle(cornerRadius: LauncherLook.radius(8, 4)))
        }.buttonStyle(.plain).accessibilityAddTraits(selected ? .isSelected : [])
    }
    private func buildCard(_ build: InstalledBuild) -> some View {
        VStack(alignment: .leading, spacing: 0) {
            ZStack(alignment: .bottomLeading) {
                MinecraftArtwork(buildPath: build.path, violet: build.edition == "preview")
                LinearGradient(colors: [.clear, .black.opacity(0.45)], startPoint: .top, endPoint: .bottom)
                BuildWordmark(edition: build.edition).padding(.horizontal, 24).padding(.vertical, 24)
                    .frame(maxWidth: .infinity, maxHeight: .infinity)
            }.frame(height: 132).clipped()
            VStack(alignment: .leading, spacing: 15) {
                HStack {
                    VStack(alignment: .leading, spacing: 4) {
                        Text(build.edition == "ios" ? "iOS EDITION · VERSION" : "VERSION").font(.system(size: 7, weight: .heavy)).tracking(1).foregroundStyle(LauncherTheme.muted)
                        Text(build.version).font(.system(size: 12, weight: .bold))
                    }
                    Spacer()
                    if model.selectedPath == build.path { Image(systemName: "checkmark.circle.fill").foregroundStyle(LauncherTheme.mint) }
                }
                HStack(spacing: 12) {
                    Button("Reveal") { model.reveal(build.path) }
                    Button { model.deleteBuild(build) } label: { Image(systemName: "trash") }
                        .buttonStyle(.plain).foregroundStyle(LauncherTheme.sand)
                        .help("Delete this build").accessibilityLabel("Delete Minecraft \(build.version)")
                        .disabled(!model.canOperate)
                    Spacer(minLength: 0)
                    Button(model.selectedPath == build.path ? "SELECTED" : "SELECT") { model.selectedPath = build.path }
                        .buttonStyle(MintButtonStyle()).disabled(!model.canOperate)
                }
            }.padding(15)
        }.background(LauncherTheme.surface).clipShape(RoundedRectangle(cornerRadius: LauncherLook.radius(19, 4)))
            .overlay(RoundedRectangle(cornerRadius: LauncherLook.radius(19, 4)).strokeBorder(model.selectedPath == build.path ? LauncherTheme.mint.opacity(0.4) : .clear))
    }
}

/// General settings: the launcher's own, for every game and profile. Each game's are its Settings tab (GameSettingsPage).
struct SettingsPage: View {
    @EnvironmentObject private var model: LauncherModel
    @AppStorage(LauncherLook.key) private var classic = false
    @ObservedObject private var updater = LauncherUpdater.shared
    var body: some View {
        LauncherPageShell(title: "General settings", subtitle: "For every game and profile. Each game’s own settings are in its Settings tab.") {
            EmptyView()
        } content: {
            LauncherColumns {
                VStack(spacing: 20) {
                    LauncherPanel(title: "APP & STORAGE") {
                        LauncherDetail(title: "Version", value: LauncherRelease.label)
                        LauncherToggle(title: "Install updates automatically",
                                       detail: updater.downloadedVersion.map { "Blockintosh " + $0 + " is downloaded. It installs when no game is running and the launcher is in the background, or when you quit." }
                                           ?? "Downloads new versions of Blockintosh in the background and installs them when no game is running, or when you quit. Off, the bell tells you about new versions and you choose when to update.",
                                       isOn: $updater.automaticUpdates)
                        if LauncherRelease.hasUnifiedAuthEngine {
                            LauncherDivider()
                            LauncherToggle(title: "One sign-in for Store + Xbox",
                                           detail: model.unifiedSignInEnabled
                                               ? "Use the same Microsoft account for Store licensing and Xbox online play. Applies to your next sign-in."
                                               : "Sign in to Store and Xbox separately. Applies to your next sign-in.",
                                           isOn: Binding(get: { model.unifiedSignInEnabled },
                                                         set: { model.unifiedSignInEnabled = $0 }))
                                .disabled(!model.canOperate)
                        }
                        LauncherToggle(title: "Classic launcher", detail: "Blockintosh’s earlier look: icon rails, rounded panels, light or dark appearance and your desktop wallpaper behind the window. Off, the launcher uses the Minecraft Launcher layout with themes and Liquid Glass.", isOn: $classic)
                        LauncherDivider()
                        LauncherAction(title: "Sign-in & runtime setup",
                                       symbol: "person.badge.key") { model.onboardingPresented = true }
                            .disabled(!model.canOperate || model.directLaunch)
                        LauncherDivider()
                        StorageCachesView()
                        LauncherDivider()
                        TransitionRestoreView()
                        LauncherDivider()
                        LauncherDetails(title: "Reset launcher") {
                            LauncherAction(title: "Reset settings & sign-out", symbol: "arrow.counterclockwise", role: .destructive) { model.resetLauncher() }
                                .disabled(!model.canOperate)
                            LauncherNote("Restores every launcher preference to its default, erases saved Xbox accounts and Microsoft Store sign-in, and clears the prepared Wine runtime so first-run setup starts again. Your worlds, add-ons and world backups are kept. Close Minecraft first.")
                        }
                        if LauncherRelease.isPackaged {
                            LauncherNote("Your profiles, worlds and backups are stored in Application Support.")
                        } else {
                            LauncherDetails(title: "Development workspace") {
                                LauncherAction(title: "Choose source folder", symbol: "folder.badge.gearshape", action: model.chooseWorkspace)
                                    .disabled(!model.canOperate)
                                LauncherNote(model.workspace).textSelection(.enabled)
                            }
                        }
                    }
                    BackgroundSettingsView()
                }
            } aside: {
                VStack(spacing: 20) {
                    WallpaperSettingsView(note: classic ? nil : "Shows behind the window in Liquid Glass mode (theme menu) and on the setup screens.")
                    DiscordSettingsView(presence: model.discordPresence)
                }
            }
        }
    }
}

/// A game's Settings tab. Bedrock Edition has all of the Windows runtime's, Java Edition its own (JavaSettings.swift),
/// and the Dungeons games and Legends the runtime and renderer they share with Bedrock.
struct GameSettingsPage: View {
    @EnvironmentObject private var model: LauncherModel
    @Environment(\.launcherGame) private var game
    let navigate: (LauncherPage) -> Void
    var body: some View {
        LauncherPageShell(title: "Settings", subtitle: game == .java ? "Java Edition · defaults for every installation"
                                                                        : game.accessibilityName + " · " + model.selectedProfileName) {
            EmptyView()
        } content: {
            LauncherColumns {
                VStack(spacing: 20) {
                    switch game {
                    case .java: JavaSettingsPanels()
                    case .bedrock: bedrock
                    default: RuntimeSettingsView()
                    }
                }
            } aside: {
                VStack(spacing: 20) {
                    if game == .java { JavaRuntimesPanel() }
                    if game == .bedrock { quickLaunch }
                    LauncherPanel(title: "EVERY GAME") {
                        LauncherNote(game == .java ? "Sign-in, storage, Discord and the launcher’s look are in General settings."
                                                   : "Background FPS, battery saver, full screen, sign-in, storage, Discord and the launcher’s look are in General settings.")
                        LauncherAction(title: "General settings", symbol: "gearshape") { navigate(.settings) }
                    }
                }
            }
        }
    }

    @ViewBuilder private var bedrock: some View {
        VideoSettingsView(ios: model.ios).id(model.selectedProfileID + model.engine)
        RuntimeSettingsView()
        LauncherPanel(title: "MINECRAFT STARTUP") {
            LauncherDetail(title: "Applies to", value: model.selectedProfileName + " · " + model.treatmentCacheEditionName)
            LauncherToggle(title: "Treatment cache workaround", detail: "Only if Minecraft freezes on its menu after the first launch that worked. Backs up and clears two of Minecraft’s download caches before every launch of this profile and edition; Minecraft downloads them again.",
                           isOn: Binding(get: { model.treatmentCacheWorkaroundEnabled }, set: model.setTreatmentCacheWorkaround),
                           more: SettingsHelp.treatmentCache)
                .disabled(!model.canOperate || !model.supportedRuntime || model.selectedProfile == nil)
            LauncherAction(title: "Back up & clear caches now", symbol: "arrow.clockwise") { model.clearTreatmentCache() }
                .disabled(!model.canOperate || !model.supportedRuntime || model.selectedProfile == nil)
            if let path = model.treatmentCacheBackupsPath {
                LauncherAction(title: "Open cache backups", symbol: "folder") { model.reveal(path) }
            }
            LauncherNote("Close Minecraft first. Worlds, game options and sign-ins are kept. Switch the selected build to configure its Release or Preview edition.")
        }
        LauncherPanel(title: "GAME FILES") {
            LauncherAction(title: "Open content folder", symbol: "folder") { if let path = model.contentPath { model.reveal(path) } }
                .disabled(model.contentPath == nil)
            LauncherDivider()
            LauncherAction(title: "Repair Windows environment", symbol: "wrench.and.screwdriver") { model.repairWindowsEnvironment() }
                .disabled(!model.canOperate || model.selectedBuild == nil || model.directLaunch)
            LauncherNote("If Minecraft won’t start, for example with “exit 53”, this sets up the selected profile’s Windows files again. Worlds, add-ons, skins, settings and sign-ins are kept. Close Minecraft first.")
        }
        ExperimentalSettingsView()
    }

    private var quickLaunch: some View {
        LauncherPanel(title: "QUICK LAUNCH") {
            Text(model.selectedBuild?.version ?? "Choose a Minecraft build")
                .font(.system(size: 17, weight: .semibold))
            LauncherNote(model.selectedProfileName)
            Button(action: model.createShortcut) {
                Label("Create shortcut", systemImage: "arrow.up.forward.app").frame(maxWidth: .infinity)
            }.buttonStyle(MintButtonStyle()).disabled(!model.canOperate || model.selectedBuild == nil)
            LauncherNote("Launch from Finder or add the shortcut to Steam.")
        }
    }
}

/// General settings → Background & battery: how every game runs while it isn't in front, and on battery.
private struct BackgroundSettingsView: View {
    @EnvironmentObject private var model: LauncherModel
    var body: some View {
        LauncherPanel(title: "BACKGROUND & BATTERY") {
            LauncherToggle(title: "Lower FPS in background", detail: "Runs games at the background limit while you use another app, to save battery and heat. For every profile, from the next launch.", isOn: $model.backgroundFrameCap,
                           more: SettingsHelp.backgroundCap)
            HStack(spacing: 14) {
                Text("Background limit").font(.system(size: 12, weight: .semibold))
                Slider(value: Binding(get: { Double(model.backgroundFPS) }, set: { model.backgroundFPS = Int($0) }),
                       in: 15...60, step: 5).tint(LauncherTheme.mint)
                Text("\(model.backgroundFPS) FPS").font(.system(size: 11, design: .monospaced)).frame(width: 52, alignment: .trailing)
            }.accessibilityElement(children: .combine).accessibilityLabel("Background limit")
                .accessibilityValue("\(model.backgroundFPS) FPS")
                .disabled(!model.backgroundFrameCap)
            LauncherNote("Frames per second while a game isn’t the active app. Full speed returns when you switch back.")
            LauncherDivider()
            PowerSettingsRows()
            LauncherNote("For Bedrock Edition, Dungeons, Dungeons II and Legends. Java Edition runs without these, at the limits in its own video settings.")
        }
    }
}

private struct VideoSettingsView: View {
    @EnvironmentObject var model: LauncherModel
    /// An iOS edition build keeps its VSync and frame limit with the iOS edition (scripts/launcher_ios.py)
    @ObservedObject var ios: IOSEditionModel
    @State private var proposedVSync = true
    @State private var proposedFPS = 0
    private let limits = [0, 30, 60, 90, 120, 144, 165, 240]
    private var isIOS: Bool { model.selectedBuild?.edition == "ios" }
    private var available: Bool { isIOS ? ios.status != nil : model.videoAvailable }
    private var currentVSync: Bool { isIOS ? ios.status?.vsync ?? true : model.vsync }
    private var currentFPS: Int { isIOS ? ios.status?.frameLimit ?? 0 : model.fps }
    var body: some View {
        LauncherPanel(title: "DISPLAY & PERFORMANCE") {
            // HiDPI is the Wine renderer's resolution: Minecraft for iOS renders at the display's own scale.
            if !isIOS {
                LauncherToggle(title: "HiDPI resolution", detail: model.automaticMetalFXInput ? "Set for you while MetalFX spatial upscaling is on (Runtime): it picks the render size and still shows a full-resolution picture." : "Renders at your display’s full Retina resolution: sharper, but harder on the GPU. For this profile, from the next launch.",
                               isOn: Binding(get: { model.highDPI }, set: model.setHighDPI))
                    .disabled(!model.canOperate || !model.supportedRuntime || model.automaticMetalFXInput)
                LauncherDivider()
            }
            LauncherToggle(title: "VSync", detail: isIOS
                ? "Match presentation to your display’s refresh rate. Off runs Minecraft for iOS’s frames uncapped, or at the frame limit: lower latency, with more power and heat, and possible tearing."
                : "Waits for your display’s refresh so frames don’t tear. Off can lower input delay, but can tear, and with no frame limit uses more power and heat.", isOn: $proposedVSync,
                more: SettingsHelp.framePacing).disabled(!model.canOperate || !available)
            HStack(alignment: .center, spacing: 20) {
                Text("Frame limit").font(.system(size: 12, weight: .semibold))
                Spacer(minLength: 0)
                LauncherMenu(title: "", value: proposedFPS == 0 ? "Unlimited" : "\(proposedFPS) FPS") {
                    ForEach(limits, id: \.self) { value in LauncherMenuOption(value == 0 ? "Unlimited" : "\(value) FPS", selected: proposedFPS == value) { proposedFPS = value } }
                    if !limits.contains(proposedFPS) { Text("\(proposedFPS) FPS") }
                }.fixedSize().frame(width: 150, alignment: .trailing)
                    .accessibilityLabel("Frame limit")
            }.disabled(!model.canOperate || !available)
            LauncherNote(isIOS ? "The most frames per second Minecraft for iOS draws. Saved with Apply frame pacing."
                               : "The most frames per second Minecraft draws. Blockintosh sets Minecraft’s own frame limit to Unlimited and paces frames itself. Saved with Apply frame pacing.")
            LauncherDivider()
            HStack(spacing: 12) {
                Button("Apply frame pacing") {
                    if isIOS { ios.setFramePacing(vsync: proposedVSync, fps: proposedFPS) }
                    else { model.applyVideo(vsync: proposedVSync, fps: proposedFPS) }
                }
                    .buttonStyle(MintButtonStyle()).disabled(!model.canOperate || !available || ios.busy)
                Text(isIOS ? "iOS" : model.selectedBuild?.edition == "preview" ? "Preview" : model.selectedBuild?.edition == "uwp" ? "Windows 10 (UWP)" : "Release")
                    .font(.system(size: 10)).foregroundStyle(LauncherTheme.muted)
            }
            if !available && !isIOS {
                LauncherNote("Launch this Minecraft edition once to create its video settings.")
            }
            LauncherDetails(title: "About these settings") {
                if isIOS {
                    LauncherNote("Minecraft for iOS’s own VSync option stays locked on its settings screen; these apply to it instead, on the next launch. With VSync off it runs as fast as this Mac allows, or at the frame limit.")
                    LauncherNote("A frame limit is a ceiling; performance depends on the scene and graphics settings.")
                } else {
                    LauncherNote("HiDPI stays with this profile and applies on the next launch. VSync and the frame limit are saved when you press Apply frame pacing, separately for Release and Preview, and apply on the next launch. Lower FPS in background is in General settings.")
                    LauncherNote("Close Minecraft before applying. Minecraft’s options file is backed up first. A frame limit is a ceiling; performance depends on the scene and graphics settings.")
                }
            }
        }
            .onAppear { proposedVSync = currentVSync; proposedFPS = currentFPS }
            .task { if isIOS { await ios.refresh() } }
            .onChange(of: model.videoAvailable) {
                if model.videoAvailable && !isIOS { proposedVSync = model.vsync; proposedFPS = model.fps }
            }
            .onChange(of: model.vsync) { if !isIOS { proposedVSync = model.vsync } }
            .onChange(of: model.fps) { if !isIOS { proposedFPS = model.fps } }
            .onChange(of: ios.status) { if isIOS { proposedVSync = currentVSync; proposedFPS = currentFPS } }
            .onChange(of: model.selectedBuild?.edition) { proposedVSync = currentVSync; proposedFPS = currentFPS }
    }
}

struct ActivityPage: View {
    @EnvironmentObject private var model: LauncherModel
    var body: some View {
        LauncherPageShell(title: "Launcher activity", subtitle: "Output from sign-in, installation, and play", lockBanner: false) {
            Button { model.copyLog() } label: { Label("COPY LOG", systemImage: "doc.on.doc") }.buttonStyle(MintButtonStyle())
            Button { if let path = model.launchLogsPath { model.reveal(path) } } label: {
                Label("OPEN LAUNCH LOGS", systemImage: "folder")
            }.buttonStyle(MintButtonStyle()).disabled(model.launchLogsPath == nil)
            Button { model.exportDiagnostics() } label: { Label("EXPORT DIAGNOSTICS", systemImage: "square.and.arrow.up") }.buttonStyle(MintButtonStyle())
            Button("Clear") { model.log = "" }
        } content: {
            LauncherColumns {
                DashboardSection(title: "LIVE OUTPUT") {
                    DashboardFrame {
                        ScrollView {
                            ActivityLogText(log: model.activity)
                                .font(.system(size: 11, design: .monospaced)).foregroundStyle(LauncherTheme.text.opacity(0.75)).lineSpacing(5)
                                .textSelection(.enabled).frame(maxWidth: .infinity, alignment: .leading).padding(18)
                        }.frame(height: 360).background(LauncherTheme.surface, in: RoundedRectangle(cornerRadius: LauncherLook.radius(19, 4)))
                    }.fixedSize(horizontal: false, vertical: true)
                }
            } aside: {
                VStack(spacing: 20) {
                    if model.advancedFreezeDiagnostics {
                        LauncherPanel(title: "WORLD-LOADING DIAGNOSTICS") {
                            TextField("Nonpersonal test ID", text: $model.diagnosticTestID)
                            TextField("Render distance (chunks, recorded only)", text: $model.diagnosticRenderDistance)
                            LauncherAction(title: "Begin world-loading test", symbol: "record.circle") { model.diagnosticControl("observe") }
                            LauncherAction(title: "Confirm game is frozen", symbol: "pause.circle") { model.diagnosticControl("frozen") }
                            LauncherAction(title: "World loaded / recovered", symbol: "checkmark.circle") { model.diagnosticControl("recovered") }
                            LauncherAction(title: "Capture now (10 seconds)", symbol: "waveform.path") { model.diagnosticControl("capture") }
                            LauncherNote("Enable Advanced Freeze Diagnostics before launch. Begin immediately before loading the test world; observation lasts five minutes. Record the distance selected in Minecraft. This does not edit the world or video settings.")
                        }
                    }
                    LauncherPanel(title: "CURRENT SESSION") {
                        Text(model.status).font(.system(size: 16, weight: .semibold))
                        LauncherDivider()
                        LauncherDetail(title: "Profile", value: model.selectedProfileName)
                        LauncherDetail(title: "Build", value: model.selectedBuild?.version ?? "Not installed")
                        LauncherDetail(title: "Account", value: model.effectiveAccountName)
                        LauncherDetails(title: "Session details") {
                            LauncherNote("Complete launch output is saved to disk. Open launch logs to share the .log and matching .events.jsonl files when reporting a crash. Clear only clears this view.")
                            LauncherNote(model.runtimeDescription)
                            LauncherNote("Close Minecraft from its game window. Keep Blockintosh open until the RAM disk is released.")
                        }
                    }
                }
            }
        }
    }
}

struct WallpaperSettingsView: View {
    /// Where the wallpaper shows, when that isn't behind the whole window (the Minecraft Launcher layout is solid).
    var note: String? = nil
    @AppStorage(WallpaperAccess.enabledKey) private var enabled = true
    var body: some View {
        LauncherPanel(title: "LAUNCHER BACKGROUND") {
            LauncherToggle(title: "Desktop wallpaper", detail: "Show your current wallpaper, including live wallpaper apps, behind the launcher’s blur. Requires Screen Recording access.", isOn: $enabled)
            if let note { LauncherNote(note) }
            if enabled {
                if !WallpaperAccess.granted {
                    if WallpaperAccess.staleAfterUpdate {
                        LauncherAction(title: "Fix Screen Recording permission", symbol: "photo") { WallpaperAccess.requestAccess() }
                        LauncherNote("Blockintosh updated, and macOS treats each update as a new app for Screen Recording. The switch in System Settings may still look on, but it belongs to the previous version. Fix clears that old entry and asks again. Turn Blockintosh on in System Settings, then reopen it.")
                    } else {
                        LauncherAction(title: "Allow wallpaper snapshots", symbol: "photo") { WallpaperAccess.requestAccess() }
                        LauncherNote("Screen Recording access is off, so the launcher shows its default artwork. If Blockintosh already looks on in System Settings, this clears that entry and asks again. After allowing it, reopen Blockintosh if the wallpaper doesn’t appear.")
                    }
                }
                LauncherNote("Only the wallpaper is captured. Snapshots stay in memory. The background only changes when your wallpaper does.")
            }
        }
    }
}

/// Settings → Experimental: the features still being tried out, in one place whichever game or runtime is selected.
struct ExperimentalSettingsView: View {
    @EnvironmentObject private var model: LauncherModel
    var body: some View {
        LauncherPanel(title: "EXPERIMENTAL") {
            LauncherNote("Features still being tried out. They can change, or stop working, from one build to the next.")
            LauncherToggle(title: "Windows 10 Edition (UWP) builds", detail: model.uwpAvailable
                ? (model.uwpFEXAvailable
                    ? "Offer the pre-GDK Windows 10 Edition builds under Install a build (WIN 10). Your Store account must own Minecraft for Windows. They run on Rosetta (GPTK 4, GPTK 3 or Mullion) or FEX (Mullion) and sign in with the profile’s Xbox account."
                    : "Offer the pre-GDK Windows 10 Edition builds under Install a build (WIN 10). Your Store account must own Minecraft for Windows. They run on Rosetta and sign in with the profile’s Xbox account.")
                : "This Blockintosh build doesn’t include the Windows 10 Edition components.",
                isOn: Binding(get: { model.uwpExperimental }, set: model.setUWPExperimental), more: SettingsHelp.uwp)
                .disabled(!model.canOperate || !model.uwpAvailable)
            LauncherDivider()
            // Minecraft for iOS is arm64: Blockintosh Intel can't run it.
            if !model.intelBuild {
                IOSEditionToggle(ios: model.ios)
                LauncherDivider()
            }
            LauncherToggle(title: "Xbox achievements",
                           detail: "Sends the game's own Xbox Live events for the profile's Xbox account, as Minecraft for Windows does, so Xbox can grant achievements. Blockintosh never creates or changes events. Third-party clients are a gray area under Xbox's terms; off by default.",
                           isOn: Binding(get: { model.xboxAchievements }, set: model.setXboxAchievements))
                .disabled(!model.canOperate || !LauncherRelease.hasUnifiedAuthEngine)
        }
    }
}
