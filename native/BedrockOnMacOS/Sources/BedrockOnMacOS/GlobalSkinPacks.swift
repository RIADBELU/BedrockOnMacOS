import AppKit
import SwiftUI
import UniformTypeIdentifiers

struct GlobalSkinPack: Decodable, Identifiable {
    let uuid: String
    let name: String
    let version: String
    var skins: Int? = nil
    let hasGeometry: Bool
    let enabled: Bool
    let release: Bool
    let preview: Bool
    let path: String
    var iconPath: String? = nil
    var id: String { uuid }
}

struct GlobalSkinLibrary: Decodable {
    struct Duplicate: Decodable { let uuid: String; let name: String }
    let packs: [GlobalSkinPack]
    var duplicates: [Duplicate]? = nil
}

/// Skin packs the launcher keeps for every profile (scripts/launcher_global_skins.py). Custom geometry packs only
/// load from Minecraft's premium_cache, which the game empties on its own, so each launch copies them back in.
/// Changes don't need Minecraft closed: they reach the game at the next launch.
struct GlobalSkinPacksSection: View {
    @EnvironmentObject private var model: LauncherModel
    @State private var packs: [GlobalSkinPack]?
    @State private var working = false
    @State private var removing: GlobalSkinPack?
    @State private var replaceSource: URL?
    @State private var replaceNames: [String] = []

    var body: some View {
        LauncherPanel(title: "GLOBAL SKIN PACKS", badge: "ALL PROFILES") {
            HStack(spacing: 10) {
                Button { choose() } label: { Label("IMPORT…", systemImage: "square.and.arrow.down") }
                    .buttonStyle(MintButtonStyle()).disabled(working)
                if working { ProgressView().controlSize(.small) }
            }
            if let packs {
                if packs.isEmpty {
                    LauncherNote("No global skin packs yet. Import a skin pack’s .mcpack, .zip or folder, such as a custom geometry pack.")
                } else {
                    VStack(spacing: 6) { ForEach(packs) { row($0) } }.disabled(working)
                }
            }
            LauncherNote("Each launch copies these packs into every profile’s premium_cache for the edition you play, so the game can’t lose them. Turning a pack off or removing it takes it out at the next launch.")
        }
        .task { await perform(["global-skins-list"]) }
        .confirmationDialog("Remove \(removing?.name ?? "skin pack")?", isPresented: Binding(get: { removing != nil }, set: { if !$0 { removing = nil } })) {
            if let removing {
                Button("Remove", role: .destructive) { Task { await perform(["global-skins-remove", "--pack", removing.uuid]) } }
            }
        } message: { Text("It leaves every profile at its next launch. Skin packs you put in premium_cache yourself are not touched.") }
        .confirmationDialog(replaceNames.count == 1 ? "Replace \(replaceNames[0])?" : "Replace \(replaceNames.count) skin packs?",
                            isPresented: Binding(get: { replaceSource != nil }, set: { if !$0 { replaceSource = nil } })) {
            if let replaceSource {
                Button("Replace") { Task { await perform(["global-skins-add", "--source", replaceSource.path, "--replace"]) } }
            }
        } message: { Text("Your global skin packs already have this pack. Replace it with the version you chose?") }
    }

    private func row(_ pack: GlobalSkinPack) -> some View {
        HStack(spacing: 10) {
            Group {
                if let path = pack.iconPath, let image = LauncherImages.load(path) { Image(nsImage: image).resizable().scaledToFit() }
                else { ZStack { LauncherTheme.surface; Image(systemName: "person.crop.square").foregroundStyle(LauncherTheme.mint) } }
            }.frame(width: 34, height: 34).clipShape(RoundedRectangle(cornerRadius: LauncherLook.radius(8, 3))).accessibilityHidden(true)
            VStack(alignment: .leading, spacing: 4) {
                HStack(spacing: 6) {
                    Text(pack.name).font(.system(size: 12, weight: .semibold)).lineLimit(1)
                    if pack.hasGeometry {
                        Text("CUSTOM GEOMETRY").font(.system(size: 8, weight: .heavy)).tracking(0.8).foregroundStyle(LauncherTheme.mint)
                    }
                }
                Text(["v" + pack.version, pack.skins.map { "\($0) skin" + ($0 == 1 ? "" : "s") }].compactMap { $0 }.joined(separator: " · "))
                    .font(.system(size: 10)).foregroundStyle(LauncherTheme.muted)
            }.opacity(pack.enabled ? 1 : 0.55)
            Spacer(minLength: 4)
            edition("Release", on: pack.release, pack: pack, option: "--release")
            edition("Preview", on: pack.preview, pack: pack, option: "--preview")
            Toggle(pack.name, isOn: Binding(get: { pack.enabled }, set: { on in
                Task { await perform(["global-skins-setting", "--pack", pack.uuid, "--enabled", on ? "on" : "off"]) }
            })).labelsHidden().toggleStyle(.switch).controlSize(.mini)
                .help(pack.enabled ? "Copied into profiles at launch. Click to stop." : "Off. Click to copy it into profiles at launch.")
            Button { model.reveal(pack.path) } label: { Image(systemName: "folder") }
                .buttonStyle(.plain).foregroundStyle(LauncherTheme.muted).help("Reveal in Finder")
                .accessibilityLabel("Reveal \(pack.name) in Finder")
            Button { removing = pack } label: { Image(systemName: "minus.circle") }
                .buttonStyle(.plain).foregroundStyle(LauncherTheme.muted).help("Remove " + pack.name)
        }.padding(.horizontal, 10).padding(.vertical, 8)
            .background(LauncherTheme.text.opacity(0.035), in: RoundedRectangle(cornerRadius: LauncherLook.radius(10, 4)))
    }

    /// Whether the pack goes into Release or Preview; a click switches it
    private func edition(_ title: String, on: Bool, pack: GlobalSkinPack, option: String) -> some View {
        Button {
            Task { await perform(["global-skins-setting", "--pack", pack.uuid, option, on ? "off" : "on"]) }
        } label: {
            Text(title.uppercased()).font(.system(size: 8, weight: .heavy)).tracking(0.6)
                .padding(.horizontal, 7).padding(.vertical, 4)
                .foregroundStyle(on ? LauncherTheme.onAccent : LauncherTheme.muted)
                .background(on ? LauncherTheme.mint : LauncherTheme.surface, in: RoundedRectangle(cornerRadius: LauncherLook.radius(LauncherLook.capsule, 3)))
        }.buttonStyle(.plain)
            .help(on ? "Copied into \(title) at launch. Click to skip \(title)." : "Skipped in \(title). Click to copy it in.")
            .accessibilityLabel(title).accessibilityValue(on ? "On" : "Off")
    }

    private func choose() {
        let panel = NSOpenPanel()
        panel.allowedContentTypes = ["mcpack", "mcaddon", "zip"].compactMap { UTType(filenameExtension: $0) } + [.folder]
        panel.canChooseDirectories = true
        panel.allowsMultipleSelection = false
        panel.directoryURL = FileManager.default.urls(for: .downloadsDirectory, in: .userDomainMask).first
        panel.prompt = "Import"
        panel.message = "Choose a skin pack’s .mcpack, .zip or folder. Blockintosh keeps it and copies it into every profile when you play."
        guard panel.runModal() == .OK, let url = panel.url else { return }
        Task { await perform(["global-skins-add", "--source", url.path], source: url) }
    }

    private func perform(_ arguments: [String], source: URL? = nil) async {
        working = true
        defer { working = false }
        do {
            let library = try await model.request(arguments, as: GlobalSkinLibrary.self)
            packs = library.packs
            if let source, let duplicates = library.duplicates, !duplicates.isEmpty {
                replaceNames = duplicates.map(\.name)
                replaceSource = source
            }
        } catch {
            model.error = error.localizedDescription
        }
    }
}
