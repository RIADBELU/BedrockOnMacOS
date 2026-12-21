import AppKit
import SwiftUI
import UniformTypeIdentifiers

struct EnhancementSnapshot: Decodable {
    struct Item: Decodable, Identifiable {
        let id: String
        let installed: Bool
        let version: String?
        let detail: String?
        let canInstall: Bool
        var requiresGame: String? = nil
        var installedOn: [String]? = nil
        var enabled: Bool? = nil
        var preset: String? = nil
        /// LeviLamina: the release installed when none is chosen, and whether it is newer than the installed one
        var recommended: String? = nil
        var updateAvailable: Bool? = nil
    }
    struct Pack: Decodable, Identifiable {
        let id: String
        let name: String
        var tuning: SavedTuning? = nil
    }
    /// the multipliers a pack was last tuned with (applied: when), which the controls start from
    struct SavedTuning: Decodable {
        let fog: Double
        let emissivity: Double
        let roughness: Double
        var applied: Double? = nil
    }
    /// a world with a ray-traced resource pack active, which BetterRTX and the RTX tuner show in
    struct RTXWorld: Decodable, Identifiable {
        let id: String
        let name: String
        let path: String
        let modified: Double
        let packs: [String]
        var tunablePacks: [TunablePack]? = nil
    }
    /// a pack the tuner can change for one world: carried in it, or a profile pack it has active (shared)
    struct TunablePack: Decodable, Identifiable {
        let id: String
        let name: String
        let shared: Bool
        var tuning: SavedTuning? = nil
    }
    let items: [Item]
    let packs: [Pack]
    var arkeDetected: Bool? = nil
    var rtxWorlds: [RTXWorld]? = nil
    /// LeviLamina mods installed for this build (besides LeviLamina itself)
    struct InstalledMod: Decodable, Identifiable {
        let folder: String
        let name: String
        var version: String? = nil
        let valid: Bool
        /// installed from the mod library: its catalogue id and version, its LeviLamina range and whether that admits
        /// the installed LeviLamina (false after switching to one it doesn't support)
        var libraryId: String? = nil
        var libraryVersion: String? = nil
        var leviLamina: String? = nil
        var fitsLoader: Bool? = nil
        var id: String { folder }
    }
    var mods: [InstalledMod]? = nil
    /// player-chosen DLLs loaded into Minecraft once it is running (separate from LeviLamina)
    struct DLLInjection: Decodable {
        struct DLL: Decodable, Identifiable {
            /// where a client DLL Blockintosh downloaded came from (Get Latite, Get Flarial)
            struct Source: Decodable {
                let client: String
                var label: String? = nil
                var origin: String? = nil
            }
            let file: String
            let enabled: Bool
            let size: Int64
            var source: Source? = nil
            var id: String { file }
        }
        let enabled: Bool
        let delaySeconds: Int
        /// Minecraft starts with DirectX 11 while DLLs load (for a client DLL that doesn't show on DirectX 12)
        var directx11: Bool? = nil
        let dlls: [DLL]
        let helperAvailable: Bool
        var folder: String? = nil
    }
    var dllInjection: DLLInjection? = nil
}
/// client DLLs from their own release pages, for DLL injection (enhancement-dll-client-check-update)
struct DLLClients: Decodable {
    struct Client: Decodable, Identifiable {
        let id: String
        let name: String
        let origin: String
        var installedFile: String? = nil
        var installedLabel: String? = nil
        var latestLabel: String? = nil
        var updateAvailable: Bool? = nil
        /// the client doesn't list this Minecraft build
        var warning: String? = nil
        var error: String? = nil
    }
    let clients: [Client]
}
/// the LeviLamina releases one build can use (enhancement-levilamina-versions): each is made for one Minecraft build,
/// as its manifest's client runtime data names it
struct LeviLaminaVersions: Decodable {
    struct Release: Decodable, Identifiable {
        let version: String
        let gameVersion: String
        var published: String? = nil
        var prerelease: Bool? = nil
        var verified: Bool? = nil
        var id: String { version }
    }
    struct SupportedGame: Decodable {
        let gameVersion: String
        let newest: String
    }
    let gameVersion: String
    var installed: String? = nil
    var recommended: String? = nil
    let releases: [Release]
    var detail: String? = nil
    var supportedGames: [SupportedGame]? = nil
    var total: Int? = nil
    var error: String? = nil
}

/// a recent .zip in Downloads holding LeviLamina mods
struct ModCandidate: Decodable, Identifiable {
    let path: String
    let name: String
    let mods: [String]
    var id: String { path }
}

struct EnhancementsView: View {
    @EnvironmentObject private var model: LauncherModel
    @State private var snapshot: EnhancementSnapshot?
    @State private var message: String?
    @State private var retry = 0
    @State private var removing: EnhancementSnapshot.Item?
    @State private var pack = ""
    @State private var fog = 1.0
    @State private var emissivity = 1.0
    @State private var roughness = 1.0
    // each world card's Manage Profile drop-down and its own tuning values
    @State private var openWorlds: Set<String> = []
    @State private var worldTuning: [String: WorldTuning] = [:]
    // where each card sits in the page's visible area, to scroll back there when its drop-down closes
    @State private var cardPositions = CardPositions()
    @State private var operationID: String?
    @State private var operationTitle = ""
    // BetterRTX presets found in Downloads, offered before falling back to a file browser
    @State private var presets: [URL] = []
    @State private var choosingPreset = false
    // mod zips found in Downloads, offered before a file browser (Install mod…)
    @State private var modCandidates: [ModCandidate] = []
    @State private var choosingMod = false
    @State private var removingMod: EnhancementSnapshot.InstalledMod?
    @State private var showingMods = false
    // the preset chosen next replaces the installed one (Change preset…)
    @State private var replacingPreset = false
    @State private var removingDLL: EnhancementSnapshot.DLLInjection.DLL?
    // Latite and Flarial: installed, newest release, update (checked on their release pages at most hourly)
    @State private var dllClients: DLLClients?
    // LeviLamina's version picker: the releases for this build, the one chosen to install, a switch to confirm
    @State private var leviVersions: LeviLaminaVersions?
    @State private var leviChoice: String?
    @State private var switchingLevi: String?
    // reloads the status once the picker found releases the status didn't know about yet
    @State private var statusRefresh = 0
    private var context: String { model.selectedProfileID + "|" + model.engine + "|" + model.selectedPath }
    private var loadKey: String { context + "|\(model.busy)|\(retry)|\(statusRefresh)" }
    private var leviKey: String { context + "|\(model.busy)|\(retry)|\(selectedID == "levilamina")" }
    private var clientsKey: String { context + "|\(model.busy)|\(retry)|\(selectedID == "dll-injection")" }
    private var canChange: Bool { model.canOperate && model.selectedBuild != nil && snapshot != nil }

    private let previewSnapshot: EnhancementSnapshot?
    @State private var selectedID = "levilamina"
    private let identifiers = ["levilamina", "betterrtx", "vanillartx-tuner", "dll-injection"]
    init(previewSnapshot: EnhancementSnapshot? = nil) {
        self.previewSnapshot = previewSnapshot
        _snapshot = State(initialValue: previewSnapshot)
    }
    private var selected: EnhancementSnapshot.Item? { snapshot?.items.first { $0.id == selectedID } }

    var body: some View {
        LauncherColumns {
            VStack(alignment: .leading, spacing: 20) {
                DashboardSection(title: "OPTIONAL ENHANCEMENTS") {
                    HStack(alignment: .top, spacing: 10) {
                        ForEach(identifiers, id: \.self) { id in libraryRow(id) }
                    }.fixedSize(horizontal: false, vertical: true)
                }
                if selectedID == "betterrtx" || selectedID == "vanillartx-tuner" {
                    DashboardSection(title: "WORLDS IT APPLIES TO") { worldPreviews }
                }
                // LeviLamina's own section: the LeviMC mod library (it replaced the worlds played with mods)
                if selectedID == "levilamina", snapshot != nil {
                    DashboardSection(title: "MOD LIBRARY") {
                        LeviModLibrary(loaderInstalled: selected?.installed == true, canChange: canChange, retry: retry,
                                       install: { mod in
                                           guard canChange else { return }
                                           operationID = "levilamina"; operationTitle = "Installing mod"
                                           model.run(["enhancement-mod-library-install", "--game-dir", model.selectedPath, "--mod", mod.id],
                                                     label: "Installing " + mod.name)
                                       },
                                       switchLoader: { switchingLevi = $0 })
                    }
                }
                if let message {
                    LauncherPanel(title: "COULDN’T CHECK ENHANCEMENTS") {
                        LauncherNote(message)
                        LauncherAction(title: "Try again", symbol: "arrow.clockwise") { retry += 1 }
                            .disabled(model.busy)
                    }
                }
                if selectedID == "vanillartx-tuner", selected?.installed == true {
                    if otherPacks.isEmpty == false || (snapshot?.rtxWorlds ?? []).isEmpty {
                        LauncherPanel(title: (snapshot?.rtxWorlds ?? []).isEmpty ? "PACK TUNING" : "OTHER PACKS") { tuner }
                    }
                }
                LauncherNote("Optional installs for this profile and build. Select an enhancement to manage it.")
            }
        } aside: {
            VStack(spacing: 20) {
                management
                if model.busy && !model.running && operationID == nil {
                    LauncherPanel(title: "PREPARING MINECRAFT") {
                        HStack(spacing: 12) {
                            LauncherProgressRing(symbol: "play.fill")
                            LauncherNote(model.status)
                        }
                    }
                }
            }
        }
        .task(id: loadKey) {
            guard previewSnapshot == nil, !model.busy, model.selectedBuild != nil else { return }
            message = nil
            let current = context
            do {
                let next = try await model.request(["enhancements-status", "--game-dir", model.selectedPath], as: EnhancementSnapshot.self)
                try Task.checkCancellation()
                guard current == context else { return }
                snapshot = next
                if !next.packs.contains(where: { $0.id == pack }) { pack = next.packs.first?.id ?? "" }
            } catch {
                guard !Task.isCancelled, current == context else { return }
                snapshot = nil; message = error.localizedDescription
            }
        }
        .task(id: leviKey) {
            // LeviLamina's releases for this build, checked on GitHub when the copy on disk is a few hours old
            guard previewSnapshot == nil, !model.busy, model.selectedBuild != nil, selectedID == "levilamina" else { return }
            let current = context
            do {
                let next = try await model.request(["enhancement-levilamina-versions", "--game-dir", model.selectedPath],
                                                   as: LeviLaminaVersions.self)
                try Task.checkCancellation()
                guard current == context else { return }
                leviVersions = next
                if let choice = leviChoice, !next.releases.contains(where: { $0.version == choice }) { leviChoice = nil }
                // newer releases than the status knew: read it again (it now uses the same index)
                if let item = snapshot?.items.first(where: { $0.id == "levilamina" }), item.recommended != next.recommended {
                    statusRefresh += 1
                }
            } catch {
                guard !Task.isCancelled, current == context else { return }
                leviVersions = nil
            }
        }
        .task(id: clientsKey) {
            guard previewSnapshot == nil, !model.busy, model.selectedBuild != nil, selectedID == "dll-injection" else { return }
            let current = context
            do {
                let next = try await model.request(["enhancement-dll-client-check-update", "--game-dir", model.selectedPath],
                                                   as: DLLClients.self)
                try Task.checkCancellation()
                guard current == context else { return }
                dllClients = next
            } catch {
                guard !Task.isCancelled, current == context else { return }
                dllClients = nil
            }
        }
        .onChange(of: context) { snapshot = nil; removing = nil; pack = ""; fog = 1; emissivity = 1; roughness = 1; leviVersions = nil; leviChoice = nil; dllClients = nil }
        .confirmationDialog("Switch LeviLamina to \(switchingLevi ?? "")?", isPresented: Binding(get: { switchingLevi != nil }, set: { if !$0 { switchingLevi = nil } })) {
            if let version = switchingLevi {
                Button(leviIsNewer(version) ? "Upgrade" : "Downgrade") { installLevi(version, replace: true) }
            }
        } message: {
            Text("LeviLamina \(switchingLevi ?? "") replaces \(selected?.version ?? "the installed version") on this build. Your mods, their settings and LeviLamina’s config are kept; a mod made for another LeviLamina version may need its own update.")
        }
        .onChange(of: model.busy) { if !$0 { operationID = nil } }
        .confirmationDialog("Remove \(removing.map { title($0.id) } ?? "enhancement")?", isPresented: Binding(get: { removing != nil }, set: { if !$0 { removing = nil } })) {
            if let removing {
                Button("Remove", role: .destructive) { change(removing.id, remove: true) }
            }
        } message: {
            Text(removing?.id == "vanillartx-tuner" ? "Original files will be restored for packs tuned with these controls." : "This build will launch without this enhancement. Your worlds and resource packs are kept.")
        }
        .confirmationDialog("Install a LeviLamina mod", isPresented: $choosingMod) {
            ForEach(modCandidates) { candidate in
                Button(candidate.mods.joined(separator: ", ") + " · " + candidate.name) { installMod(URL(fileURLWithPath: candidate.path)) }
            }
            Button("Choose another file…") { chooseModFile() }
            Button("Get mods") { NSWorkspace.shared.open(URL(string: "https://levimc.org/mods/")!) }
        } message: {
            Text("Mods found in your Downloads folder, newest first. Blockintosh unzips the mod into this build’s mods folder; it loads the next time you play.")
        }
        .confirmationDialog("Remove \(removingMod?.name ?? "mod")?", isPresented: Binding(get: { removingMod != nil }, set: { if !$0 { removingMod = nil } })) {
            if let removingMod {
                Button("Remove", role: .destructive) {
                    operationID = "levilamina"; operationTitle = "Removing mod"
                    model.run(["enhancement-mod-remove", "--game-dir", model.selectedPath, "--folder", removingMod.folder], label: "Removing " + removingMod.name)
                }
            }
        } message: { Text("Its settings stay in the profile’s LeviLamina config folder.") }
        .confirmationDialog("Remove \(removingDLL?.file ?? "DLL")?", isPresented: Binding(get: { removingDLL != nil }, set: { if !$0 { removingDLL = nil } })) {
            if let removingDLL {
                Button("Remove", role: .destructive) {
                    dllOperation(["enhancement-dll-remove", "--dll", removingDLL.file], title: "Removing DLL")
                }
            }
        } message: { Text("It stops loading into Minecraft from the next launch. The original file you chose is not touched.") }
        .confirmationDialog(replacingPreset ? "Change the BetterRTX preset" : "Install a BetterRTX preset", isPresented: $choosingPreset) {
            ForEach(presets, id: \.self) { url in
                Button(url.deletingPathExtension().lastPathComponent) { change("betterrtx", source: url) }
            }
            Button("Choose another file…") { choosePresetFile() }
            Button("Get presets online") { NSWorkspace.shared.open(website("betterrtx")) }
        } message: {
            Text("Presets found in your Downloads folder, newest first. The preset installs into this profile’s Minecraft \(model.selectedBuild?.version ?? "build") automatically; choose one made for that version.")
        }
    }

    private func title(_ id: String) -> String {
        switch id {
        case "levilamina": "LeviLamina"
        case "betterrtx": "BetterRTX"
        case "dll-injection": "DLL Injection"
        default: "Vanilla RTX Tuner"
        }
    }
    private func detail(_ id: String) -> String {
        switch id {
        case "levilamina": "An experimental client mod loader for native Bedrock mods. Installs the loader and its matching dependencies. Requires a supported Release build; compatibility under Wine may vary."
        case "dll-injection": "Load your own 64-bit Windows DLLs into Minecraft once it’s running, in the order listed. Separate from LeviLamina: nothing is patched, and the game files stay untouched. Each DLL is copied into this profile for this build. A DLL runs with full access to the game, so only add DLLs you trust; some servers don’t allow client modifications."
        case "betterrtx": "Give ray tracing a new look. Download a preset from BetterRTX, then install its .rtpack file for this build. Choose a preset made for your Minecraft version."
        default: "Native controls for fog distance, emissivity and roughness in compatible RTX packs. Changes are backed up and each pass starts from the original. This provides a focused set of tuning tools; the Windows Vanilla RTX App has additional features."
        }
    }
    private func website(_ id: String) -> URL {
        URL(string: id == "levilamina" ? "https://docs.levimc.org/LeviLamina/user_guides/install_on_client/" : id == "betterrtx" ? "https://bedrock.graphics/install/" : "https://github.com/Vanilla-RTX/Vanilla-RTX-App")!
    }
    private func summary(_ id: String) -> String {
        switch id {
        case "levilamina": "Client mod loader"
        case "betterrtx": "Ray tracing shader presets"
        case "dll-injection": "Load your own .dll mods"
        default: "Fog, emissivity & roughness controls"
        }
    }
    private func symbol(_ id: String) -> String {
        id == "levilamina" ? "puzzlepiece.extension" : id == "betterrtx" ? "sun.max" : id == "dll-injection" ? "syringe" : "slider.horizontal.3"
    }
    /// an enhancement as one of three side-by-side tiles
    private func libraryRow(_ id: String) -> some View {
        let injection = id == "dll-injection" ? snapshot?.dllInjection : nil
        let item = injection.map { EnhancementSnapshot.Item(id: id, installed: !$0.dlls.isEmpty, version: nil, detail: nil, canInstall: true, enabled: $0.enabled) }
            ?? snapshot?.items.first { $0.id == id }
        let active = selectedID == id
        // UNAVAILABLE: this build can't take it (LeviLamina is made for one Minecraft version), with what to do about it
        let state = operationID == id && model.busy ? "WORKING" : item == nil && model.selectedBuild != nil && message == nil ? "CHECKING" :
            injection.map { $0.dlls.isEmpty ? "OPTIONAL" : "\($0.dlls.count) DLL\($0.dlls.count == 1 ? "" : "S")" + ($0.enabled ? "" : " · OFF") } ??
            (item?.installed == true ? (item?.enabled == false ? "INSTALLED · OFF" : "INSTALLED") : item?.canInstall == false ? unavailable(item) : "OPTIONAL")
        return Button { selectedID = id } label: {
            VStack(alignment: .leading, spacing: 10) {
                HStack {
                    Image(systemName: symbol(id)).font(.system(size: 17)).foregroundStyle(LauncherTheme.mint)
                        .frame(width: 36, height: 36)
                        .background(LauncherTheme.text.opacity(0.035), in: RoundedRectangle(cornerRadius: LauncherLook.radius(10, 4)))
                    Spacer(minLength: 0)
                    if operationID == id && model.busy {
                        LauncherProgressRing(symbol: "", size: 16)
                    } else if active {
                        Image(systemName: "checkmark.circle.fill").font(.system(size: 14, weight: .semibold))
                            .foregroundStyle(LauncherTheme.mint)
                    }
                }
                VStack(alignment: .leading, spacing: 4) {
                    Text(title(id)).font(.system(size: 13, weight: .bold)).lineLimit(1)
                    Text(summary(id)).font(.system(size: 10)).foregroundStyle(LauncherTheme.muted)
                        .lineLimit(2).fixedSize(horizontal: false, vertical: true)
                }
                Spacer(minLength: 0)
                Text(state).font(.system(size: 8, weight: .heavy)).tracking(0.8).fixedSize(horizontal: false, vertical: true)
                    .foregroundStyle(item?.installed == true ? LauncherTheme.mint : LauncherTheme.muted)
            }.padding(12).frame(maxWidth: .infinity, maxHeight: .infinity, alignment: .leading)
                .background(LauncherTheme.surface, in: RoundedRectangle(cornerRadius: LauncherLook.radius(15, 4)))
                .overlay(RoundedRectangle(cornerRadius: LauncherLook.radius(15, 4)).strokeBorder(active ? LauncherTheme.mint.opacity(0.4) : LauncherTheme.text.opacity(0.04)))
                .contentShape(RoundedRectangle(cornerRadius: LauncherLook.radius(15, 4)))
        }.buttonStyle(.plain)
            .accessibilityLabel(title(id) + ", " + (item?.installed == true ? "installed" : "optional"))
            .accessibilityAddTraits(active ? .isSelected : [])
    }
    /// the installed build to switch to, for LeviLamina installed on another build of this profile and not usable here
    private func switchTarget(_ item: EnhancementSnapshot.Item) -> InstalledBuild? {
        guard item.id == "levilamina", !item.installed, !item.canInstall else { return nil }
        let versions = item.installedOn ?? []
        return model.installed.first { build in
            versions.contains(build.version) && build.edition == (model.selectedBuild?.edition ?? model.edition)
        }
    }
    private func unavailable(_ item: EnhancementSnapshot.Item?) -> String {
        if let item, let other = switchTarget(item) { return "SWITCH TO " + other.version + " TO USE" }
        guard let version = item?.requiresGame else { return "UNAVAILABLE" }
        let installed = model.installed.contains { $0.version == version }
        return "UNAVAILABLE · " + (installed ? "SELECT " + version : "INSTALL " + version + " FIRST")
    }
    /// packs the tuner can change that no RTX world card offers (tuned in the panel below the cards)
    private var otherPacks: [EnhancementSnapshot.Pack] {
        let inWorlds = Set((snapshot?.rtxWorlds ?? []).flatMap { ($0.tunablePacks ?? []).map(\.id) })
        return (snapshot?.packs ?? []).filter { !inWorlds.contains($0.id) }
    }
    /// the worlds with a ray-traced resource pack active, where BetterRTX and the tuner's changes show: two columns of
    /// cards, so a card's Manage Profile drop-down pushes down only the cards below it in its own column
    @ViewBuilder private var worldPreviews: some View {
        let worlds = snapshot?.rtxWorlds ?? []
        let installed = selected?.installed == true
        let enabled = selected?.enabled ?? true
        VStack(alignment: .leading, spacing: 12) {
            LauncherNote(selectedID == "betterrtx"
                ? (!installed ? "Worlds with an RTX resource pack active. Install a preset to use BetterRTX in them."
                   : enabled ? "BetterRTX is on for this build: it applies whenever you play these worlds with ray tracing on."
                             : "BetterRTX is off for this build. Enable it in Manage enhancement to use it in these worlds.")
                : installed ? "Worlds with an RTX resource pack active. Open Manage Profile on a world to tune its packs."
                            : "Worlds with an RTX resource pack active. Install the tuner to adjust their packs.")
            if worlds.isEmpty {
                LauncherNote(snapshot == nil ? "Checking this profile’s worlds…" : "No world has an RTX resource pack active yet. Add one to a world’s resource packs in Minecraft.")
            } else {
                // the page's scroll view follows a Manage Profile drop-down as it opens
                ScrollViewReader { scroll in
                    HStack(alignment: .top, spacing: 12) {
                        ForEach(0..<2, id: \.self) { column in
                            VStack(spacing: 12) {
                                ForEach(Array(worlds.enumerated()).filter { $0.offset % 2 == column }.map(\.element)) { world in
                                    worldCard(world, scroll: scroll)
                                }
                            }.frame(maxWidth: .infinity, alignment: .top)
                        }
                    }
                }
            }
        }
    }
    private static let dropDown = Animation.easeInOut(duration: 0.25)
    private func worldCard(_ world: EnhancementSnapshot.RTXWorld, scroll: ScrollViewProxy) -> some View {
        let manageable = selectedID == "vanillartx-tuner" && selected?.installed == true && !(world.tunablePacks ?? []).isEmpty
        let open = openWorlds.contains(world.id)
        return VStack(alignment: .leading, spacing: 10) {
            WorldArtwork(path: world.path).frame(height: 150).frame(maxWidth: .infinity)
                .clipShape(RoundedRectangle(cornerRadius: LauncherLook.radius(12, 4)))
            HStack(alignment: .firstTextBaseline, spacing: 6) {
                Text(world.name).font(.system(size: 14, weight: .semibold)).lineLimit(1)
                Spacer(minLength: 0)
                // last played, as Recent activity shows it: the world's newest save
                Text(Date(timeIntervalSince1970: world.modified), style: .relative)
                    .font(.system(size: 10)).foregroundStyle(LauncherTheme.muted).lineLimit(1)
            }
            Label(world.packs.joined(separator: ", "), systemImage: "sun.max").font(.system(size: 11))
                .foregroundStyle(LauncherTheme.muted).lineLimit(2)
            if manageable {
                LauncherDivider()
                Button {
                    // the card's place in view before it opens, where closing brings it back
                    if !open { cardPositions.opened[world.id] = cardPositions.top[world.id] }
                    withAnimation(Self.dropDown) {
                        if open { openWorlds.remove(world.id) } else { openWorlds.insert(world.id) }
                    }
                    // scroll with the drop-down's own animation, once it has its place in the layout: opening, until the
                    // card's bottom is in view; closing, back to where the card was
                    DispatchQueue.main.async {
                        if !open {
                            withAnimation(Self.dropDown) { scroll.scrollTo("world-card-" + world.id, anchor: .bottom) }
                        } else if let top = cardPositions.opened.removeValue(forKey: world.id), cardPositions.viewport > 0 {
                            let place = UnitPoint(x: 0.5, y: min(1, max(0, top / cardPositions.viewport)))
                            withAnimation(Self.dropDown) { scroll.scrollTo("world-top-" + world.id, anchor: place) }
                        }
                    }
                } label: {
                    HStack {
                        Label("Manage Profile", systemImage: "slider.horizontal.3").font(.system(size: 12, weight: .semibold))
                        Spacer()
                        Image(systemName: "chevron.down").font(.system(size: 10, weight: .bold))
                            .rotationEffect(.degrees(open ? 180 : 0))
                    }.foregroundStyle(LauncherTheme.mint).contentShape(Rectangle())
                }.buttonStyle(.plain)
                if open { worldTuner(world) }
            }
        }.padding(12)
            .background(LauncherTheme.surface, in: RoundedRectangle(cornerRadius: LauncherLook.radius(16, 4)))
            .overlay(RoundedRectangle(cornerRadius: LauncherLook.radius(16, 4)).strokeBorder(open ? LauncherTheme.mint.opacity(0.3) : .clear))
            .id("world-card-" + world.id)
            .overlay(alignment: .top) { Color.clear.frame(height: 1).id("world-top-" + world.id) }
            .onGeometryChange(for: CGRect.self) { $0.frame(in: .scrollView) } action: { cardPositions.top[world.id] = $0.minY }
            .onGeometryChange(for: CGFloat.self) { $0.bounds(of: .scrollView)?.height ?? 0 } action: { cardPositions.viewport = $0 }
    }
    /// one world's tuning: its packs, the three multipliers, and apply
    private func worldTuner(_ world: EnhancementSnapshot.RTXWorld) -> some View {
        let packs = world.tunablePacks ?? []
        // until changed here, the world's last applied pack and the values it was applied with
        let saved = { (id: String) in WorldTuning(pack: id, tuning: packs.first { $0.id == id }?.tuning) }
        let lastApplied = packs.max { ($0.tuning?.applied ?? -1) < ($1.tuning?.applied ?? -1) }
        let values = Binding(get: { worldTuning[world.id] ?? saved(lastApplied?.id ?? "") },
                             set: { worldTuning[world.id] = $0 })
        // choosing another pack starts from that pack's own saved values
        let pack = Binding(get: { values.wrappedValue.pack }, set: { values.wrappedValue = saved($0) })
        let chosen = packs.first { $0.id == values.wrappedValue.pack }
        return VStack(alignment: .leading, spacing: 12) {
            Picker("Pack", selection: pack) {
                ForEach(packs) { Text($0.name).tag($0.id) }
            }.font(.system(size: 12))
            if chosen?.shared == true {
                LauncherNote("A profile pack: tuning it changes every world that uses it.")
            }
            tuningSlider("Fog distance", value: values.fog)
            tuningSlider("Emissivity", value: values.emissivity)
            tuningSlider("Roughness", value: values.roughness)
            HStack {
                if operationID == "vanillartx-tuner" && model.busy {
                    LauncherLoadingButton(title: "APPLYING", symbol: "slider.horizontal.3")
                } else {
                    Button("APPLY") {
                        let tuning = values.wrappedValue
                        operationID = "vanillartx-tuner"; operationTitle = "Applying"
                        model.run(["enhancement-tune", "--game-dir", model.selectedPath, "--pack", tuning.pack,
                                   "--fog", String(tuning.fog), "--emissivity", String(tuning.emissivity),
                                   "--roughness", String(tuning.roughness)], label: "Tuning " + world.name)
                    }.buttonStyle(MintButtonStyle()).disabled(!canChange || values.wrappedValue.pack.isEmpty)
                }
                Spacer()
                Button("Reset") { values.wrappedValue = WorldTuning(pack: values.wrappedValue.pack) }.font(.system(size: 11))
            }
        }.disabled(!canChange)
    }
    /// what the ray tracing enhancements need to show, in their own Manage panel (LeviLamina has no such need)
    @ViewBuilder private var graphicsRequirement: some View {
        LauncherDivider()
        Label(snapshot?.arkeDetected == true ? "Arke detected" : "DirectX 12 ray tracing", systemImage: "sparkles.tv")
            .font(.system(size: 12, weight: .semibold)).foregroundStyle(LauncherTheme.mint)
        if snapshot?.arkeDetected == true {
            LauncherNote("Arke’s recommended settings are applied once: ray tracing on, DLSS via MetalFX on, spatial upscaling off, and Metal 3 for GPTK 4. You can customize them in Settings → Runtime; your choices are kept on future launches.")
        } else {
            LauncherNote(selectedID == "betterrtx"
                ? "BetterRTX shows with ray tracing on (Settings → Runtime) in a world with an RTX resource pack active."
                : "Tuned packs show with ray tracing on (Settings → Runtime). The tuner changes RTX and PBR packs in this profile or carried inside its worlds.")
        }
    }
    private var management: some View {
        LauncherPanel(title: "MANAGE ENHANCEMENT", badge: selected?.installed == true ? "Installed" : nil) {
            Text(title(selectedID)).font(.system(size: 17, weight: .semibold))
            LauncherNote(selectedID == "levilamina" ? "Load compatible Bedrock client mods. Each LeviLamina release is made for one Minecraft Release build." :
                         selectedID == "betterrtx" ? "Install a .rtpack preset made for your Minecraft version." :
                         selectedID == "dll-injection" ? "Load 64-bit .dll mods into Minecraft after it starts. Works on any build." :
                         "Tune compatible resource packs with original files kept as backups.")
            if let build = model.selectedBuild {
                LauncherDetail(title: "Minecraft", value: build.version)
                LauncherDetail(title: "Profile", value: model.selectedProfileName)
            } else {
                LauncherNote("Select an installed Minecraft build in Play to get started.")
            }
            if selectedID == "dll-injection" {
                if let injection = snapshot?.dllInjection {
                    dllInjectionControls(injection)
                } else if model.selectedBuild != nil, message == nil {
                    LauncherLoadingButton(title: "CHECKING", symbol: "magnifyingglass")
                }
            } else if let item = selected {
                if let reason = item.detail { LauncherNote(reason) }
                if operationID == item.id && model.busy {
                    LauncherLoadingButton(title: operationTitle.uppercased(), symbol: "puzzlepiece.extension")
                    Text(model.status).font(.system(size: 11)).foregroundStyle(LauncherTheme.muted)
                        .fixedSize(horizontal: false, vertical: true)
                } else if item.installed {
                    if item.id == "levilamina" {
                        leviVersionPicker(item)
                        ViewThatFits(in: .horizontal) {
                            HStack(spacing: 8) {
                                installModButton(item)
                                toggleButton(item, fillWidth: true)
                            }
                            VStack(spacing: 8) {
                                installModButton(item)
                                toggleButton(item, fillWidth: true)
                            }
                        }
                        if item.enabled == false {
                            LauncherNote("LeviLamina is off: this build launches without it or any mods. Your mods stay installed.")
                        }
                        modList
                    }
                    if item.id == "betterrtx" {
                        if let preset = item.preset { LauncherDetail(title: "Preset", value: preset) }
                        HStack(spacing: 8) {
                            Button {
                                replacingPreset = true
                                installPreset()
                            } label: { Label("CHANGE PRESET…", systemImage: "arrow.triangle.2.circlepath") }
                                .buttonStyle(MintButtonStyle()).disabled(!canChange)
                            toggleButton(item)
                        }
                    }
                    if item.id == "vanillartx-tuner" {
                        let enabled = item.enabled ?? true
                        // the same Disable / Enable button as BetterRTX's and LeviLamina's
                        HStack(spacing: 8) { toggleButton(item) }
                        if !enabled {
                            LauncherNote("The tuner is off: your packs have their original files back. Enable it to tune them again with your saved values.")
                        }
                    }
                    LauncherAction(title: "Remove enhancement", symbol: "minus.circle", role: .destructive) { removing = item }
                        .disabled(!canChange)
                } else {
                    if let other = switchTarget(item) {
                        // installed on another build of this profile: switching to it is the way to use it
                        Button { model.changeVersion(to: other) } label: {
                            Label("SWITCH TO \(other.version) TO USE LEVILAMINA", systemImage: "arrow.triangle.2.circlepath")
                        }.buttonStyle(MintButtonStyle()).disabled(!model.canOperate)
                    } else {
                    if item.id == "levilamina" { leviVersionPicker(item) }
                    HStack(spacing: 8) {
                        Button { item.id == "levilamina" ? installLevi(leviChoice ?? leviVersions?.recommended, replace: false) : change(item.id) } label: {
                            Label(item.id == "betterrtx" ? "INSTALL PRESET…" : "INSTALL", systemImage: "arrow.down.circle.fill")
                        }.buttonStyle(MintButtonStyle()).disabled(!canChange || !item.canInstall)
                        // BetterRTX's on/off sits beside its preset button; off until a preset is installed
                        if item.id == "betterrtx" { toggleButton(item).disabled(true).help("Install a preset first") }
                    }
                    }
                }
            } else if model.selectedBuild != nil, message == nil {
                VStack(alignment: .leading, spacing: 12) {
                    LauncherLoadingButton(title: "CHECKING", symbol: "magnifyingglass")
                    Text("Checking this profile’s installation…").font(.system(size: 11))
                        .foregroundStyle(LauncherTheme.muted)
                    HStack(spacing: 8) {
                        RoundedRectangle(cornerRadius: LauncherLook.radius(LauncherLook.capsule, 3)).fill(LauncherTheme.text.opacity(0.06)).frame(width: 94, height: 8)
                        RoundedRectangle(cornerRadius: LauncherLook.radius(LauncherLook.capsule, 3)).fill(LauncherTheme.text.opacity(0.04)).frame(width: 52, height: 8)
                    }.accessibilityHidden(true)
                }.padding(.vertical, 3)
            }
            if selectedID != "levilamina" && selectedID != "dll-injection" { graphicsRequirement }
            LauncherDivider()
            if selectedID == "levilamina" {
                // LeviMC's catalogue of LeviLamina mods (linked from its client install guide); downloaded mods go in
                // the mods folder (Open mods folder)
                LauncherAction(title: "Get mods", symbol: "arrow.down.circle") {
                    NSWorkspace.shared.open(URL(string: "https://levimc.org/mods/")!)
                }
                LauncherNote("Choose client mods made for LeviLamina \(snapshot?.items.first { $0.id == "levilamina" }?.version ?? "26.60"), then put them in the mods folder. Server plugins don’t run in the game client.")
            }
            if selectedID != "dll-injection" {
                LauncherAction(title: selectedID == "betterrtx" ? "Browse presets" : "Project & help", symbol: "arrow.up.right") {
                    NSWorkspace.shared.open(website(selectedID))
                }
            }
            LauncherDetails(title: "About this enhancement") { LauncherNote(detail(selectedID)) }
        }
    }
    /// DLL Injection's controls: add, on/off, the delay after start, and the DLLs in load order
    @ViewBuilder private func dllInjectionControls(_ injection: EnhancementSnapshot.DLLInjection) -> some View {
        if operationID == "dll-injection" && model.busy {
            LauncherLoadingButton(title: operationTitle.uppercased(), symbol: "syringe")
            Text(model.status).font(.system(size: 11)).foregroundStyle(LauncherTheme.muted)
                .fixedSize(horizontal: false, vertical: true)
        } else {
            HStack(spacing: 8) {
                Button { chooseDLL() } label: {
                    Label("ADD DLL…", systemImage: "plus.circle.fill").fixedSize(horizontal: true, vertical: false)
                }.buttonStyle(MintButtonStyle(fillWidth: true)).disabled(!canChange || !injection.helperAvailable)
                Button {
                    dllOperation(["enhancement-dll-setting", "--enabled", injection.enabled ? "off" : "on"],
                                 title: injection.enabled ? "Disabling" : "Enabling")
                } label: {
                    Label(injection.enabled ? "DISABLE" : "ENABLE", systemImage: injection.enabled ? "pause.circle" : "play.circle")
                        .fixedSize(horizontal: true, vertical: false)
                }.buttonStyle(LauncherButtonStyle(fillWidth: true)).disabled(!canChange || injection.dlls.isEmpty)
            }
        }
        if injection.helperAvailable, let clients = dllClients?.clients, !clients.isEmpty {
            dllClientButtons(clients)
        }
        if !injection.helperAvailable {
            LauncherNote("The injector helper is missing from this Blockintosh build. Reinstall Blockintosh to use DLL injection.")
        } else if !injection.enabled && !injection.dlls.isEmpty {
            LauncherNote("DLL injection is off: this build launches without these DLLs. They stay in the list.")
        }
        HStack(alignment: .center, spacing: 20) {
            Text("Load after start").font(.system(size: 12, weight: .semibold))
            Spacer(minLength: 0)
            LauncherMenu(title: "", value: injection.delaySeconds == 0 ? "Immediately" : "\(injection.delaySeconds) seconds") {
                ForEach([0, 5, 10, 20, 30, 60], id: \.self) { delay in
                    LauncherMenuOption(delay == 0 ? "Immediately" : "\(delay) seconds", selected: injection.delaySeconds == delay) {
                        dllOperation(["enhancement-dll-setting", "--delay", String(delay)], title: "Saving")
                    }
                }
            }.fixedSize().frame(width: 150, alignment: .trailing).accessibilityLabel("Load after start")
        }.disabled(!canChange)
        LauncherNote("How long to wait once Minecraft has started before loading the DLLs, in list order. If a client crashes the game as it starts, try a longer wait.")
        LauncherToggle(title: "DirectX 11",
                       detail: "Starts Minecraft with DirectX 11 while DLLs load, for a client that doesn’t show on DirectX 12. Ray tracing, DLSS, MetalFX and shader packs stay off. GPTK 4 and GPTK 3 only; other renderers ignore it.",
                       isOn: Binding(get: { injection.directx11 ?? false }, set: { on in
                           dllOperation(["enhancement-dll-setting", "--directx11", on ? "on" : "off"], title: "Saving")
                       }), more: SettingsHelp.directX11).disabled(!canChange)
        if injection.dlls.isEmpty {
            LauncherNote("No DLLs yet. Add a 64-bit (x64) .dll; it loads into Minecraft the next time you play.")
        } else {
            VStack(spacing: 6) {
                ForEach(Array(injection.dlls.enumerated()), id: \.element.id) { index, dll in
                    HStack(spacing: 8) {
                        Button {
                            dllOperation(["enhancement-dll-setting", "--dll", dll.file, "--dll-enabled", dll.enabled ? "off" : "on"],
                                         title: dll.enabled ? "Disabling" : "Enabling")
                        } label: {
                            Image(systemName: dll.enabled ? "checkmark.circle.fill" : "circle").font(.system(size: 12))
                                .foregroundStyle(dll.enabled ? LauncherTheme.mint : LauncherTheme.muted)
                        }.buttonStyle(.plain).help(dll.enabled ? "Loads at launch. Click to skip it." : "Skipped. Click to load it at launch.")
                            .accessibilityLabel((dll.enabled ? "Skip " : "Load ") + dll.file)
                        Text("\(index + 1)").font(.system(size: 10, design: .monospaced)).foregroundStyle(LauncherTheme.muted)
                        VStack(alignment: .leading, spacing: 1) {
                            Text(dll.file).font(.system(size: 12, weight: .semibold)).lineLimit(1).truncationMode(.middle)
                            if let source = dll.source {
                                Text((source.label ?? dll.file) + (source.origin.map { " (from \($0))" } ?? ""))
                                    .font(.system(size: 10)).foregroundStyle(LauncherTheme.muted).lineLimit(1)
                            }
                        }.opacity(dll.enabled ? 1 : 0.55)
                        Spacer(minLength: 4)
                        Text(ByteCountFormatter.string(fromByteCount: dll.size, countStyle: .file))
                            .font(.system(size: 10)).foregroundStyle(LauncherTheme.muted)
                        Button { removingDLL = dll } label: { Image(systemName: "minus.circle") }
                            .buttonStyle(.plain).foregroundStyle(LauncherTheme.muted).help("Remove " + dll.file)
                    }.padding(.horizontal, 10).padding(.vertical, 8)
                        .background(LauncherTheme.text.opacity(0.035), in: RoundedRectangle(cornerRadius: LauncherLook.radius(10, 4)))
                }
            }.disabled(!canChange)
        }
        if let folder = injection.folder {
            LauncherAction(title: "Open DLL folder", symbol: "folder") { model.reveal(folder) }
        }
        LauncherNote("DLLs load in this order once Minecraft is running; Activity shows whether each one loaded. Only add DLLs you trust.")
    }
    /// Get Latite, Get Flarial: each from its own release page, or its update once that page has a newer DLL
    @ViewBuilder private func dllClientButtons(_ clients: [DLLClients.Client]) -> some View {
        if !(operationID == "dll-injection" && model.busy) {
            HStack(spacing: 8) {
                ForEach(clients) { client in
                    let current = client.installedFile != nil && client.updateAvailable != true
                    Button {
                        guard canChange else { return }
                        operationID = "dll-injection"
                        operationTitle = client.installedFile == nil ? "Getting " + client.name : "Updating " + client.name
                        model.run(["enhancement-dll-client-install", "--game-dir", model.selectedPath, "--client", client.id],
                                  label: operationTitle)
                    } label: {
                        Label(client.installedFile == nil ? "GET \(client.name.uppercased())" :
                                client.updateAvailable == true ? "UPDATE \(client.name.uppercased())" : client.name.uppercased(),
                              systemImage: client.installedFile == nil ? "arrow.down.circle" :
                                client.updateAvailable == true ? "arrow.triangle.2.circlepath" : "checkmark.circle")
                            .fixedSize(horizontal: true, vertical: false)
                    }.buttonStyle(LauncherButtonStyle(fillWidth: true)).disabled(!canChange || current)
                        .help(current ? "\(client.installedLabel ?? client.name) is up to date." :
                                client.updateAvailable == true ? "\(client.latestLabel ?? "A newer version") is out. Replaces \(client.installedFile ?? client.name)." :
                                "Downloads \(client.latestLabel ?? client.name) from \(client.origin) into this list.")
                }
            }
        }
        ForEach(clients.compactMap(\.warning), id: \.self) { LauncherNote($0) }
        LauncherNote("Downloaded from the client’s own GitHub releases or website. Blockintosh doesn’t host or change them. Some servers don’t allow client mods.")
        LauncherNote("Flarial v3 and beta need a sign-in through Flarial’s own launcher, so they aren’t available here yet.")
    }
    private func dllOperation(_ arguments: [String], title: String) {
        guard canChange else { return }
        operationID = "dll-injection"; operationTitle = title
        model.run([arguments[0], "--game-dir", model.selectedPath] + arguments.dropFirst(), label: title + " DLL injection")
    }
    private func chooseDLL() {
        let panel = NSOpenPanel()
        panel.allowedContentTypes = [UTType(filenameExtension: "dll") ?? .data]
        panel.allowsMultipleSelection = false
        panel.directoryURL = FileManager.default.urls(for: .downloadsDirectory, in: .userDomainMask).first
        panel.prompt = "Add"
        panel.message = "Choose a 64-bit (x64) Windows .dll to load into Minecraft \(model.selectedBuild?.version ?? "") for this profile."
        guard panel.runModal() == .OK, let url = panel.url else { return }
        dllOperation(["enhancement-dll-add", "--source", url.path], title: "Adding DLL")
    }
    private func installModButton(_ item: EnhancementSnapshot.Item) -> some View {
        Button { findMods() } label: {
            Label("INSTALL MOD", systemImage: "square.and.arrow.down")
                .fixedSize(horizontal: true, vertical: false)
        }.buttonStyle(MintButtonStyle(fillWidth: true)).disabled(!canChange || item.enabled == false)
    }

    /// Disable, or Enable once disabled, beside an enhancement's main button.
    private func toggleButton(_ item: EnhancementSnapshot.Item, fillWidth: Bool = false) -> some View {
        let enabled = item.enabled ?? true
        return Button { setEnabled(item, !enabled) } label: {
            Label(enabled ? "DISABLE" : "ENABLE", systemImage: enabled ? "pause.circle" : "play.circle")
                .fixedSize(horizontal: fillWidth, vertical: false)
        }.buttonStyle(LauncherButtonStyle(fillWidth: fillWidth)).disabled(!canChange)
    }
    private func setEnabled(_ item: EnhancementSnapshot.Item, _ enabled: Bool) {
        operationID = item.id; operationTitle = enabled ? "Enabling" : "Disabling"
        model.run(["enhancement-enable", "--game-dir", model.selectedPath, "--id", item.id, "--enabled", enabled ? "on" : "off"],
                  label: operationTitle + " " + title(item.id))
    }
    /// installed mods in a drop-down (closed until asked for), each with its version and a minus to remove it; a long
    /// list scrolls inside it
    @ViewBuilder private var modList: some View {
        let mods = snapshot?.mods ?? []
        if mods.isEmpty {
            LauncherNote("No mods yet. Install one from a .zip, or Get mods below.")
        } else {
            Button {
                withAnimation(.easeInOut(duration: 0.2)) { showingMods.toggle() }
            } label: {
                HStack {
                    Label("Installed mods (\(mods.count))", systemImage: "puzzlepiece.extension")
                        .font(.system(size: 12, weight: .semibold))
                    Spacer()
                    Image(systemName: "chevron.down").font(.system(size: 10, weight: .bold))
                        .rotationEffect(.degrees(showingMods ? 180 : 0))
                }.foregroundStyle(LauncherTheme.mint).padding(.horizontal, 10).padding(.vertical, 9)
                    .background(LauncherTheme.text.opacity(0.035), in: RoundedRectangle(cornerRadius: LauncherLook.radius(10, 4)))
                    .contentShape(RoundedRectangle(cornerRadius: LauncherLook.radius(10, 4)))
            }.buttonStyle(.plain)
            if showingMods {
            ScrollView {
            VStack(spacing: 6) {
                ForEach(mods) { mod in
                    HStack(spacing: 8) {
                        Image(systemName: mod.valid ? "puzzlepiece.extension" : "exclamationmark.triangle")
                            .font(.system(size: 11)).foregroundStyle(mod.valid ? LauncherTheme.mint : LauncherTheme.muted)
                        Text(mod.name).font(.system(size: 12, weight: .semibold)).lineLimit(1)
                        // a library mod's release version (its manifest's can lag behind, as Arke's does)
                        if let version = mod.libraryVersion ?? mod.version {
                            Text(version).font(.system(size: 10)).foregroundStyle(LauncherTheme.muted)
                        }
                        if mod.fitsLoader == false {
                            // installed from the library for another LeviLamina (before a version switch)
                            Image(systemName: "exclamationmark.triangle").font(.system(size: 10)).foregroundStyle(LauncherTheme.muted)
                                .help("Made for LeviLamina \(mod.leviLamina ?? "another version"); it may not load with \(selected?.version ?? "this one").")
                        }
                        Spacer(minLength: 4)
                        Button { removingMod = mod } label: { Image(systemName: "minus.circle") }
                            .buttonStyle(.plain).foregroundStyle(LauncherTheme.muted).help("Remove " + mod.name)
                            .disabled(!canChange)
                    }.padding(.horizontal, 10).padding(.vertical, 8)
                        .background(LauncherTheme.text.opacity(0.035), in: RoundedRectangle(cornerRadius: LauncherLook.radius(10, 4)))
                        .help(mod.valid ? mod.name : "No readable manifest.json: LeviLamina won’t load this folder.")
                }
            }
            }.frame(maxHeight: 220).fixedSize(horizontal: false, vertical: true)
            }
        }
        if mods.contains(where: { $0.folder.lowercased() == "arke" }) {
            // Arke loads Java (Iris/OptiFine) shader packs from mods/arke/shaderpacks, kept in this profile
            LauncherAction(title: "Open Arke shader packs folder", symbol: "sparkles") { openMods(subfolder: "arke/shaderpacks") }
                .disabled(!canChange)
            LauncherNote("Put Java shader pack .zip files there, then in game use Arke’s settings button (top left) and click Refresh.")
        }
        LauncherAction(title: "Open mods folder", symbol: "folder") { openMods() }.disabled(!canChange)
    }
    /// Install mod…: the mod zips already downloaded, else a file browser starting in Downloads
    private func findMods() {
        Task {
            let found = (try? await model.request(["enhancement-mod-candidates", "--game-dir", model.selectedPath], as: [ModCandidate].self)) ?? []
            modCandidates = found
            if found.isEmpty { chooseModFile() } else { choosingMod = true }
        }
    }
    private func chooseModFile() {
        let panel = NSOpenPanel()
        panel.allowedContentTypes = [.zip, .folder]
        panel.canChooseDirectories = true
        panel.allowsMultipleSelection = false
        panel.directoryURL = FileManager.default.urls(for: .downloadsDirectory, in: .userDomainMask).first
        panel.prompt = "Install"
        panel.message = "Choose a LeviLamina mod’s .zip (or its folder) made for LeviLamina \(selected?.version ?? ""). Blockintosh unzips it into this build’s mods folder."
        guard panel.runModal() == .OK, let url = panel.url else { return }
        installMod(url)
    }
    private func installMod(_ url: URL) {
        guard canChange else { return }
        operationID = "levilamina"; operationTitle = "Installing mod"
        model.run(["enhancement-mod-install", "--game-dir", model.selectedPath, "--source", url.path], label: "Installing mod")
    }
    private func openMods(subfolder: String? = nil) {
        Task {
            do {
                let reply = try await model.request(["enhancement-folder", "--game-dir", model.selectedPath], as: EnhancementFolder.self)
                if let subfolder {
                    let folder = URL(fileURLWithPath: reply.path).appendingPathComponent(subfolder, isDirectory: true)
                    try FileManager.default.createDirectory(at: folder, withIntermediateDirectories: true)
                    NSWorkspace.shared.open(folder)
                } else {
                    model.reveal(reply.path)
                }
            } catch { model.error = error.localizedDescription }
        }
    }

    private var tuner: some View {
        VStack(alignment: .leading, spacing: 14) {
            if !otherPacks.isEmpty {
                Picker("Resource pack", selection: $pack) {
                    ForEach(otherPacks) { Text($0.name).tag($0.id) }
                }.font(.system(size: 12))
                    .onChange(of: pack, initial: true) {
                        // the pack's last applied values, until changed here
                        let tuning = otherPacks.first { $0.id == pack }?.tuning
                        fog = tuning?.fog ?? 1; emissivity = tuning?.emissivity ?? 1; roughness = tuning?.roughness ?? 1
                    }
                tuningSlider("Fog distance", value: $fog)
                tuningSlider("Emissivity", value: $emissivity)
                tuningSlider("Roughness", value: $roughness)
                LauncherNote("Each multiplies the pack’s own values; 1× leaves them as they are. Fog distance: higher pushes fog further away. Emissivity: higher makes glowing blocks brighter. Roughness: higher looks more matte, lower shinier.")
                HStack {
                    if operationID == "vanillartx-tuner" && model.busy {
                        LauncherLoadingButton(title: "APPLYING", symbol: "slider.horizontal.3")
                    } else {
                        Button("APPLY TO PACK") {
                            operationID = "vanillartx-tuner"; operationTitle = "Applying"
                            model.run(["enhancement-tune", "--game-dir", model.selectedPath, "--pack", pack,
                                       "--fog", String(fog), "--emissivity", String(emissivity), "--roughness", String(roughness)], label: "Tuning RTX resource pack")
                        }.buttonStyle(MintButtonStyle()).disabled(!canChange || pack.isEmpty)
                    }
                    Button("Reset controls") { fog = 1; emissivity = 1; roughness = 1 }
                        .font(.system(size: 11))
                }
                LauncherNote("Packs marked with a world name are carried inside that world. Activate a profile pack in Minecraft’s resource settings. Remove the tuner to restore all of its original pack files.")
            } else {
                LauncherNote("No RTX or PBR resource pack in this profile or its worlds yet. Import one (.mcpack or .zip), or open a world that comes with one.")
                Button(action: model.importContent) { Label("IMPORT PACK", systemImage: "square.and.arrow.down") }
                    .buttonStyle(MintButtonStyle()).disabled(!model.canOperate)
            }
        }.disabled(!canChange)
    }
    private func tuningSlider(_ title: String, value: Binding<Double>) -> some View {
        HStack(spacing: 14) {
            Text(title).font(.system(size: 11)).frame(width: 96, alignment: .leading)
            Slider(value: value, in: 0...4, step: 0.05).tint(LauncherTheme.mint)
            Text(value.wrappedValue.formatted(.number.precision(.fractionLength(2))) + "×")
                .font(.system(size: 11, design: .monospaced)).frame(width: 48, alignment: .trailing)
        }.accessibilityElement(children: .combine)
    }
    /// BetterRTX's preset (.rtpack) files in Downloads, where a browser saves them from bedrock.graphics, newest first.
    private func downloadedPresets() -> [URL] {
        guard let downloads = FileManager.default.urls(for: .downloadsDirectory, in: .userDomainMask).first,
              let files = try? FileManager.default.contentsOfDirectory(at: downloads, includingPropertiesForKeys: [.contentModificationDateKey],
                                                                      options: [.skipsHiddenFiles]) else { return [] }
        let modified = { (url: URL) in (try? url.resourceValues(forKeys: [.contentModificationDateKey]).contentModificationDate) ?? .distantPast }
        return Array(files.filter { $0.pathExtension.lowercased() == "rtpack" }.sorted { modified($0) > modified($1) }.prefix(6))
    }
    /// The install location is the profile's own; what is asked for is the preset. Offer the ones already downloaded,
    /// else a file browser that starts in Downloads.
    private func installPreset() {
        presets = downloadedPresets()
        if presets.isEmpty { choosePresetFile() } else { choosingPreset = true }
    }
    private func choosePresetFile() {
        let panel = NSOpenPanel()
        panel.allowedContentTypes = [UTType(filenameExtension: "rtpack") ?? .data]
        panel.allowsMultipleSelection = false
        panel.directoryURL = FileManager.default.urls(for: .downloadsDirectory, in: .userDomainMask).first
        panel.prompt = "Install"
        panel.message = "Choose a BetterRTX .rtpack preset made for Minecraft \(model.selectedBuild?.version ?? "this build"). It installs into this profile automatically. Get presets from bedrock.graphics."
        guard panel.runModal() == .OK, let url = panel.url else { return }
        change("betterrtx", source: url)
    }
    /// LeviLamina's version: which release to install, or another one in place of the installed one (an upgrade or a
    /// downgrade), from the releases made for this build
    @ViewBuilder private func leviVersionPicker(_ item: EnhancementSnapshot.Item) -> some View {
        let releases = leviVersions?.releases ?? []
        let recommended = leviVersions?.recommended ?? item.recommended
        if item.installed {
            LauncherDetail(title: "LeviLamina", value: item.version ?? "Installed")
        }
        if !releases.isEmpty {
            let current = item.installed ? item.version : (leviChoice ?? recommended)
            LauncherMenu(title: item.installed ? "Change version" : "Version", value: current.map { leviLabel($0, recommended: recommended, installed: item.version) } ?? "Choose a version") {
                ForEach(releases) { release in
                    LauncherMenuOption(leviLabel(release.version, recommended: recommended, installed: item.installed ? item.version : nil),
                                       selected: release.version == current) {
                        if item.installed {
                            if release.version != item.version { switchingLevi = release.version }
                        } else {
                            leviChoice = release.version
                        }
                    }
                }
            }.disabled(!canChange).accessibilityLabel(item.installed ? "Change LeviLamina version" : "LeviLamina version")
            if item.installed, item.updateAvailable == true, let recommended {
                LauncherNote("LeviLamina \(recommended) is available for Minecraft \(leviVersions?.gameVersion ?? "this build"). Choose it above to upgrade; your mods are kept.")
            } else {
                LauncherNote("\(releases.count) LeviLamina release\(releases.count == 1 ? "" : "s") made for Minecraft \(leviVersions?.gameVersion ?? "this build"), from LeviLamina’s GitHub releases. Downloads are checked against their published SHA-256.")
            }
        } else if leviVersions == nil, model.selectedBuild != nil, snapshot != nil {
            HStack(spacing: 8) { ProgressView().controlSize(.mini); LauncherNote("Checking LeviLamina releases…") }
        }
        if let error = leviVersions?.error {
            LauncherNote("Couldn’t check for new LeviLamina releases (\(error)). Showing the releases Blockintosh already knows.")
        }
    }
    private func leviLabel(_ version: String, recommended: String?, installed: String?) -> String {
        let release = leviVersions?.releases.first { $0.version == version }
        var tags: [String] = []
        if version == installed { tags.append("Installed") }
        if version == recommended { tags.append("Recommended") }
        if release?.prerelease == true { tags.append("Pre-release") }
        return ([version] + tags).joined(separator: " · ")
    }
    /// whether a LeviLamina version is newer than the installed one (numbers compared part by part)
    private func leviIsNewer(_ version: String) -> Bool {
        guard let installed = selected?.version else { return true }
        return version.compare(installed, options: .numeric) == .orderedDescending
    }
    private func installLevi(_ version: String?, replace: Bool) {
        guard canChange else { return }
        var args = ["enhancement-install", "--game-dir", model.selectedPath, "--id", "levilamina"]
        if let version { args += ["--loader-version", version] }
        if replace { args.append("--replace") }
        operationID = "levilamina"
        operationTitle = replace ? (version.map(leviIsNewer) ?? true ? "Upgrading" : "Downgrading") : "Installing"
        switchingLevi = nil
        model.run(args, label: operationTitle + " LeviLamina" + (version.map { " " + $0 } ?? ""))
    }
    private func change(_ id: String, remove: Bool = false, source: URL? = nil) {
        guard canChange else { return }
        var args = [remove ? "enhancement-remove" : "enhancement-install", "--game-dir", model.selectedPath, "--id", id]
        if id == "betterrtx", !remove {
            guard let source else { replacingPreset = false; installPreset(); return }
            args += ["--source", source.path]
            if replacingPreset { args.append("--replace") }
        }
        operationID = id
        operationTitle = remove ? "Removing" : replacingPreset && id == "betterrtx" ? "Changing preset" : "Installing"
        replacingPreset = false
        model.run(args, label: operationTitle + " " + title(id))
    }
}
private struct EnhancementFolder: Decodable { let path: String }

/// a world card's tuning values: its pack's saved ones until changed, kept while the app is open
struct WorldTuning {
    var pack: String
    var fog = 1.0
    var emissivity = 1.0
    var roughness = 1.0
    init(pack: String, tuning: EnhancementSnapshot.SavedTuning? = nil) {
        self.pack = pack
        fog = tuning?.fog ?? 1; emissivity = tuning?.emissivity ?? 1; roughness = tuning?.roughness ?? 1
    }
}

/// the world cards' tops in the page's visible area (not observed: read only when a drop-down opens or closes)
final class CardPositions {
    var top: [String: CGFloat] = [:]
    var opened: [String: CGFloat] = [:]
    var viewport: CGFloat = 0
}
