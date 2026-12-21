import AppKit
import SwiftUI

/* Java Edition's Mods, Resource Packs and Shader Packs pages: Modrinth's or CurseForge's catalogue for the selected
 * installation's version and loader, installed into that installation's own folders with one click
 * (scripts/launcher_java_content.py). Mods bring the mods they require; a shader pack becomes Iris's choice when none
 * is chosen yet. A page whose installation can't use what it lists (mods without a mod loader, shaders without
 * Iris) offers to set that up first; Iris doesn't run on Forge. */

struct JavaContentHit: Decodable, Identifiable, Equatable {
    let id: String
    var slug: String? = nil
    let title: String
    let description: String
    var author: String? = nil
    let downloads: Int
    var icon: String? = nil
    var categories: [String] = []
    /// the project's page on Modrinth or CurseForge
    var url: String? = nil
    let installed: Bool
}

struct JavaContentResults: Decodable {
    let total: Int
    let offset: Int
    let hits: [JavaContentHit]
}

struct JavaContentEntry: Decodable, Identifiable, Equatable {
    let file: String
    let title: String
    var project: String? = nil
    var version: String? = nil
    var icon: String? = nil
    var aliases: [String]? = nil
    var summary: String? = nil
    var url: String? = nil
    var downloads: Int? = nil
    var identitySource: String? = nil
    var dependency: Bool = false
    var managed: Bool = false
    let enabled: Bool
    var active: Bool = false
    var id: String { file }
}

struct JavaContentInstalled: Decodable {
    let kind: String
    let folder: String
    let entries: [JavaContentEntry]
    var detectedAddons: [String]? = nil
    var needsIdentification: Bool? = nil
}

extension JavaEditionModel {
    func contentSearch(_ instance: JavaInstance, kind: String, query: String, sort: String, offset: Int,
                       source: String) async throws -> JavaContentResults {
        try await request(["java-content-search", "--instance", instance.id, "--kind", kind, "--query", query,
                           "--sort", sort, "--offset", String(offset), "--source", source], as: JavaContentResults.self)
    }

    func contentInstalled(_ instance: JavaInstance, kind: String) async throws -> JavaContentInstalled {
        try await request(["java-content-installed", "--instance", instance.id, "--kind", kind], as: JavaContentInstalled.self)
    }

    func contentChange(_ arguments: [String]) async throws -> JavaContentInstalled {
        try await request(arguments, as: JavaContentInstalled.self)
    }

    /// Puts an installation on a loader with add-ons (Fabric for mods, Fabric with Sodium and Iris for shaders).
    func setUp(_ instance: JavaInstance, loader: String, addons: [String]) async throws {
        _ = try await data(["java-instance-edit", "--instance", instance.id, "--loader", loader,
                            "--addons", addons.joined(separator: ",")])
        await refresh()
    }
}

struct JavaContentPage: View {
    @EnvironmentObject private var model: LauncherModel
    @ObservedObject private var java = JavaEditionModel.shared
    /// mod, resourcepack or shader
    let kind: String
    let navigate: (LauncherPage) -> Void

    @State private var query = ""
    @Environment(\.accessibilityReduceMotion) private var reduceMotion
    @State private var library = true
    @State private var libraryQuery = ""
    @State private var selectedProject: JavaContentHit?
    @State private var identifying = false
    @State private var identificationGeneration = UUID()
    @State private var pendingRemoval: JavaContentEntry?
    @State private var installedError: String?
    @State private var searchGeneration = UUID()
    @State private var sort = "relevance"
    /// modrinth or curseforge, remembered across the three pages
    @AppStorage("javaContentSource") private var source = "modrinth"
    @State private var offset = 0
    @State private var results: JavaContentResults?
    @State private var installed: JavaContentInstalled?
    @State private var loading = false
    @State private var message: String?
    @State private var working: String?
    @State private var searchTask: Task<Void, Never>?

    private let pageSize = 24
    private var currentKind: String { kind }
    private var sourceName: String { source == "curseforge" ? "CurseForge" : "Modrinth" }
    private var instance: JavaInstance? { java.selectedInstance }
    private var noun: String {
        switch currentKind { case "shader": "shader packs"; case "resourcepack": "resource packs"; default: "mods" }
    }
    /// What the installation lacks for this kind, if anything: (explanation, button title, loader, add-ons)
    private var missing: (String, String, String, [String])? {
        guard let instance else { return nil }
        let addons = instance.addons ?? []
        let effective = Set(addons + (installed?.detectedAddons ?? instance.detectedAddons ?? []))
        if currentKind == "mod" && instance.loader == "vanilla" {
            return ("Mods run on a mod loader. " + instance.name + " has none yet.", "USE FABRIC", "fabric", addons)
        }
        if currentKind == "shader" && !effective.contains("iris") && !JavaLoaders.runsSodium(instance.loader) {
            return ("Shader packs run on Iris, which is made for NeoForge, Fabric and Quilt. " + instance.name
                    + " uses Forge: add a Forge shader mod such as Oculus from Mods, then put packs in its shaderpacks folder.", "", "", [])
        }
        if currentKind == "shader" && !effective.contains("iris") {
            if (installed?.detectedAddons ?? instance.detectedAddons ?? []).contains("sodium"), !addons.contains("sodium") {
                return ("Sodium is already installed. Add a compatible Iris release from Mods to avoid replacing your existing Sodium.", "", "", [])
            }
            let loader = instance.loader == "vanilla" ? "fabric" : instance.loader
            return ("Shader packs run on Iris. Turn it on for " + instance.name + " (with Sodium, on " + JavaLoaders.name(loader) + ").",
                    "TURN ON IRIS", loader, Array(Set(addons + ["sodium", "iris"])).sorted())
        }
        return nil
    }

    var body: some View {
        LauncherPageShell(title: kind == "shader" ? "Shader Packs" : kind == "resourcepack" ? "Resource Packs" : "Mods",
                          subtitle: instance.map { "Minecraft " + $0.subtitle } ?? "Create an installation first", scrollResetID: selectedProject?.id ?? (library ? "installed" : "browse"), lockBanner: false, contentTopSpacing: 10) {
            installationMenu
            if let instance {
                Button { java.openFolder(instance, subfolder: folderName) } label: { Label("Open folder", systemImage: "folder") }.buttonStyle(LauncherButtonStyle())
            }
        } content: {
            if instance == nil {
                DashboardFrame {
                    LauncherEmpty(title: "No installation yet", message: "Create a Java Edition installation, then add " + noun + " to it here.",
                                  symbol: "square.stack.3d.up")
                    Button("NEW INSTALLATION") { navigate(.builds) }.buttonStyle(MintButtonStyle())
                }.fixedSize(horizontal: false, vertical: true)
            } else {
                VStack(alignment: .leading, spacing: 16) {
                    HStack(spacing: 12) {
                        if selectedProject != nil {
                            Button { selectedProject = nil } label: {
                                Image(systemName: "chevron.left")
                            }
                            .buttonStyle(LauncherIconButtonStyle())
                            .accessibilityLabel(library ? "Back to installed content" : "Back to results")
                            .help(library ? "Back to installed content" : "Back to results")
                            .transition(.asymmetric(insertion: .move(edge: .leading).combined(with: .opacity),
                                                    removal: .move(edge: .leading).combined(with: .opacity)))
                        }
                        HStack(spacing: 8) {
                            LauncherChoice(title: "Installed" + (installed.map { " (\($0.entries.count))" } ?? ""), selected: library) {
                                library = true; selectedProject = nil
                            }
                            LauncherChoice(title: "Browse " + noun, selected: !library) {
                                library = false; selectedProject = nil
                            }
                        }.frame(maxWidth: 360)
                    }
                    .animation(LauncherMotion.animation(reduceMotion: reduceMotion), value: selectedProject != nil)
                    if let missing { requirement(missing) }
                    if let hit = selectedProject {
                        JavaProjectOverview(project: hit.id, title: hit.title, summary: hit.description, icon: hit.icon,
                                            author: hit.author, website: hit.url, instanceID: instance?.id, kind: currentKind) {
                            if installedHere(hit) {
                                Label("Installed", systemImage: "checkmark").foregroundStyle(LauncherTheme.mint)
                            } else {
                                Button(working == hit.id ? "Installing…" : "INSTALL") { install(hit) }
                                    .buttonStyle(MintButtonStyle())
                                    .disabled(missing != nil || working != nil || java.running && java.status?.running?.instance == instance?.id)
                            }
                        }
                    } else if library {
                        HStack {
                            LauncherField(placeholder: "Find installed " + noun, text: $libraryQuery)
                            if identifying {
                                ProgressView().controlSize(.small)
                                Text("Identifying files…").font(.system(size: 11)).foregroundStyle(LauncherTheme.muted)
                            }
                        }
                        installedPanel
                    } else {
                        controls
                        discover
                    }
                }

            }
        }
        .task(id: (instance?.id ?? "") + currentKind + (instance?.loader ?? "") + (instance?.addons ?? []).joined()) {
            java.attach(model)
            if java.status == nil { await java.refresh() }
            offset = 0
            selectedProject = nil
            pendingRemoval = nil
            installed = nil
            await reload()
        }
        .alert("Remove \(pendingRemoval?.title ?? noun)?", isPresented: Binding(get: { pendingRemoval != nil }, set: { if !$0 { pendingRemoval = nil } })) {
            Button("Cancel", role: .cancel) { pendingRemoval = nil }
            Button("Remove", role: .destructive) {
                if let entry = pendingRemoval, let instance {
                    change(["java-content-remove", "--instance", instance.id, "--kind", currentKind, "--file", entry.file])
                }
                pendingRemoval = nil
            }
        } message: { Text("This moves the file out of this installation.") }
        .onChange(of: sort) { offset = 0; Task { await search() } }
        .onChange(of: source) { offset = 0; Task { await search() } }
        .onChange(of: query) {
            searchTask?.cancel()
            searchTask = Task {
                try? await Task.sleep(for: .milliseconds(350))
                guard !Task.isCancelled else { return }
                offset = 0
                await search()
            }
        }
    }

    private var folderName: String {
        switch currentKind { case "shader": "shaderpacks"; case "resourcepack": "resourcepacks"; default: "mods" }
    }

    private var installationMenu: some View {
        LauncherMenu(title: "", value: instance?.name ?? "Installation", compact: true) {
            ForEach(java.instances) { item in
                LauncherMenuOption(item.name, selected: item.id == instance?.id) { java.selectedInstanceID = item.id }
            }
        }.frame(width: 300)
    }

    private func requirement(_ need: (String, String, String, [String])) -> some View {
        HStack(spacing: 12) {
            Image(systemName: "info.circle.fill").foregroundStyle(LauncherTheme.mint)
            Text(need.0).font(.system(size: 12)).fixedSize(horizontal: false, vertical: true)
            Spacer(minLength: 8)
            if !need.1.isEmpty { Button(need.1) {
                guard let instance else { return }
                Task {
                    do { try await java.setUp(instance, loader: need.2, addons: need.3) }
                    catch { message = error.localizedDescription }
                }
            }.buttonStyle(MintButtonStyle()) }
        }
        .padding(12).background(LauncherTheme.frame.opacity(0.5), in: RoundedRectangle(cornerRadius: LauncherLook.radius(12, 4)))
    }

    private var controls: some View {
        HStack(spacing: 10) {
            HStack(spacing: 4) {
                LauncherChoice(title: "Modrinth", selected: source == "modrinth") { source = "modrinth" }
                LauncherChoice(title: "CurseForge", selected: source == "curseforge") { source = "curseforge" }
            }.frame(width: 190)
            HStack(spacing: 6) {
                Image(systemName: "magnifyingglass").foregroundStyle(LauncherTheme.muted)
                TextField("Search " + sourceName + " for " + noun, text: $query).textFieldStyle(.plain)
                if !query.isEmpty { Button { query = "" } label: { Image(systemName: "xmark.circle.fill") }.buttonStyle(.plain) }
            }
            .padding(.horizontal, 10).padding(.vertical, 7)
            .background(LauncherTheme.frame.opacity(0.5), in: RoundedRectangle(cornerRadius: LauncherLook.radius(9, 3)))
            LauncherMenu(title: "", value: sort == "follows" ? (source == "curseforge" ? "Popularity" : "Follows") : sort.capitalized, compact: true) {
                ForEach(["relevance", "downloads", "follows", "newest", "updated"], id: \.self) { option in
                    LauncherMenuOption(option == "follows" ? (source == "curseforge" ? "Popularity" : "Follows") : option.capitalized, selected: sort == option) { sort = option }
                }
            }.frame(width: 132)

        }
    }

    private var discover: some View {
        VStack(alignment: .leading, spacing: 12) {
            HStack {
                Text(query.isEmpty ? "POPULAR ON " + sourceName.uppercased() : "SEARCH RESULTS").font(.system(size: 10, weight: .heavy)).tracking(1.2)
                Spacer()
                if let results { Text(results.total.formatted() + " " + noun).font(.system(size: 10)).foregroundStyle(LauncherTheme.muted) }
            }
            if loading {
                HStack { ProgressView().controlSize(.small); Text("Finding " + noun + "…").font(.system(size: 11)) }
                    .frame(maxWidth: .infinity, minHeight: 120)
            } else if let message {
                VStack(spacing: 8) {
                    LauncherNote(message)
                    Button("Try again") { self.message = nil; Task { await reload() } }
                }.frame(maxWidth: .infinity, minHeight: 120)
            } else if let results {
                if results.hits.isEmpty {
                    LauncherEmpty(title: "Nothing found", message: "Try another search, or another version of Minecraft.", symbol: "magnifyingglass")
                }
                LazyVGrid(columns: [GridItem(.adaptive(minimum: 240), spacing: 12)], spacing: 12) {
                    ForEach(results.hits) { hit in card(hit) }
                }
                if offset > 0 || offset + pageSize < results.total {
                    HStack {
                        Button("Previous") { offset = max(0, offset - pageSize); Task { await search() } }.disabled(offset == 0)
                        Spacer()
                        Text("Page \(offset / pageSize + 1) of \(max(1, (results.total + pageSize - 1) / pageSize))")
                            .font(.system(size: 10)).foregroundStyle(LauncherTheme.muted)
                        Spacer()
                        Button("Next") { offset += pageSize; Task { await search() } }.disabled(offset + pageSize >= results.total)
                    }
                }
            }
        }
    }

    /// Installed from this site, or recognised by name: a pack or mod installed from the other site has the same title
    private func installedHere(_ hit: JavaContentHit) -> Bool {
        guard let entries = installed?.entries else { return hit.installed }
        return entries.contains { $0.project == hit.id || ($0.aliases ?? []).contains(hit.id) }
    }

    /// A title reduced to its letters and digits, without bracketed notes such as "(Fabric/Forge)" or "[1.21]":
    /// "Complementary Shaders - Reimagined" and "complementary shaders reimagined" match.
    static func comparable(_ title: String) -> String {
        var depth = 0
        var kept = ""
        for character in title.lowercased() {
            if "([{".contains(character) { depth += 1 }
            else if ")]}".contains(character) { depth = max(0, depth - 1) }
            else if depth == 0 && (character.isLetter || character.isNumber) { kept.append(character) }
        }
        return kept
    }

    private func card(_ hit: JavaContentHit) -> some View {
        VStack(alignment: .leading, spacing: 8) {
            HStack(alignment: .top, spacing: 10) {
                ContentIcon(url: hit.icon, size: 44)
                VStack(alignment: .leading, spacing: 2) {
                    Button { selectedProject = hit } label: {
                        Text(hit.title).font(.system(size: 13, weight: .semibold)).lineLimit(2)
                    }.buttonStyle(.plain).launcherPointer()
                    Text((hit.author.map { "by " + $0 + " · " } ?? "") + hit.downloads.formatted(.number.notation(.compactName)) + " downloads")
                        .font(.system(size: 10)).foregroundStyle(LauncherTheme.muted).lineLimit(1)
                }
            }
            Text(hit.description).font(.system(size: 11)).foregroundStyle(LauncherTheme.text.opacity(0.85))
                .lineLimit(3).frame(maxWidth: .infinity, minHeight: 42, alignment: .topLeading)
            HStack {
                Button("Details") { selectedProject = hit }.buttonStyle(LauncherButtonStyle())
                Spacer()
                if working == hit.id {
                    ProgressView().controlSize(.small)
                } else if installedHere(hit) {
                    Label("INSTALLED", systemImage: "checkmark").font(.system(size: 10, weight: .heavy)).foregroundStyle(LauncherTheme.mint)
                } else {
                    Button("INSTALL") { install(hit) }.buttonStyle(MintButtonStyle())
                        .disabled(missing != nil || working != nil || java.running && java.status?.running?.instance == instance?.id)
                }
            }
        }
        .padding(12)
        .background(LauncherTheme.frame.opacity(0.45), in: RoundedRectangle(cornerRadius: LauncherLook.radius(12, 4)))
    }

    private var installedPanel: some View {
        LauncherPanel(title: "IN THIS INSTALLATION", badge: installed.map { String($0.entries.count) }) {
            if let installedError {
                LauncherNote(installedError)
                Button("Retry") { Task { await loadInstalled() } }.buttonStyle(LauncherButtonStyle())
            } else if let installed, !installed.entries.isEmpty {
                let filtered = installed.entries.filter { libraryQuery.isEmpty || $0.title.localizedCaseInsensitiveContains(libraryQuery) || $0.file.localizedCaseInsensitiveContains(libraryQuery) }
                if filtered.isEmpty { LauncherNote("No matching files.") }
                ForEach(filtered) { entry in
                    row(entry)
                    LauncherDivider()
                }
            } else if installed == nil {
                ProgressView().controlSize(.small)
            } else {
                LauncherNote("Nothing yet. Install " + noun + " from Modrinth or CurseForge, or put files in the " + folderName + " folder.")
            }
            if currentKind == "shader", installed?.entries.contains(where: { $0.active }) == true {
                LauncherDivider()
                Button("Turn shaders off") { change(["java-shader-use", "--instance", instance?.id ?? "", "--file", ""]) }
                    .buttonStyle(.plain).font(.system(size: 11, weight: .semibold)).foregroundStyle(LauncherTheme.mint)
            }
            if java.running && java.status?.running?.instance == instance?.id {
                LauncherNote("Changes apply the next time this installation starts.")
            }
        }
    }

    /// The line under an installed file's name (a function: as one expression it was too slow to type-check)
    private func detail(_ entry: JavaContentEntry) -> String {
        var parts: [String] = []
        if let number = entry.version { parts.append(number) }
        if entry.managed { parts.append("From installation settings") }
        else if entry.dependency { parts.append("Required by another mod") }
        else if entry.active { parts.append("In use") }
        if let project = entry.project {
            parts.append(project.hasPrefix("cf:") ? "CurseForge" : "Modrinth")
        } else {
            parts.append(entry.identitySource == "local" ? "Local mod" : "Local file")
        }
        return parts.joined(separator: " · ")
    }

    private func openInstalled(_ entry: JavaContentEntry) {
        guard let project = entry.project else { return }
        selectedProject = JavaContentHit(id: project, title: entry.title, description: entry.summary ?? "",
                                         downloads: entry.downloads ?? 0, icon: entry.icon, url: entry.url,
                                         installed: true)
    }

    private func row(_ entry: JavaContentEntry) -> some View {
        HStack(spacing: 10) {
            ContentIcon(url: entry.icon, size: 30)
            VStack(alignment: .leading, spacing: 2) {
                if entry.project != nil {
                    Button { openInstalled(entry) } label: {
                        Text(entry.title).font(.system(size: 13, weight: .semibold)).lineLimit(2)
                            .foregroundStyle(entry.enabled ? LauncherTheme.text : LauncherTheme.muted)
                    }.buttonStyle(.plain).launcherPointer().help("View project details")
                } else {
                    Text(entry.title).font(.system(size: 13, weight: .semibold)).lineLimit(2)
                        .foregroundStyle(entry.enabled ? LauncherTheme.text : LauncherTheme.muted)
                }
                Text(detail(entry))
                    .font(.system(size: 9)).foregroundStyle(entry.active ? LauncherTheme.mint : LauncherTheme.muted).lineLimit(1)
            }
            Spacer(minLength: 4)
            if entry.project != nil {
                Button { openInstalled(entry) } label: { Image(systemName: "chevron.right").font(.system(size: 10, weight: .semibold)) }
                    .buttonStyle(.plain).launcherPointer().foregroundStyle(LauncherTheme.muted).help("Project details")
            }
            if currentKind == "shader" {
                if !entry.active {
                    Button("Use") { change(["java-shader-use", "--instance", instance?.id ?? "", "--file", entry.file]) }
                        .buttonStyle(LauncherButtonStyle()).disabled(missing != nil)
                }
            } else if !entry.managed {
                Toggle("", isOn: Binding(get: { entry.enabled }, set: { on in
                    change(["java-content-toggle", "--instance", instance?.id ?? "", "--kind", currentKind, "--file", entry.file,
                            "--enabled", on ? "on" : "off"])
                })).toggleStyle(.switch).controlSize(.mini).labelsHidden().help(entry.enabled ? "Turn off" : "Turn on")
            }
            if !entry.managed {
                Button { pendingRemoval = entry } label: {
                    Image(systemName: "trash")
                }.buttonStyle(.plain).foregroundStyle(LauncherTheme.muted).help("Remove")
            }
        }
    }

    // MARK: actions

    private func reload() async {
        async let browsing: Void = search()
        await loadInstalled()
        await browsing
    }

    private func search() async {
        guard let instance else { results = nil; return }
        let generation = UUID()
        searchGeneration = generation
        loading = true
        defer { if searchGeneration == generation { loading = false } }
        do {
            let found = try await java.contentSearch(instance, kind: currentKind, query: query, sort: sort, offset: offset, source: source)
            guard !Task.isCancelled, searchGeneration == generation, self.instance?.id == instance.id else { return }
            results = found
            message = nil
        } catch {
            guard !Task.isCancelled, searchGeneration == generation else { return }
            message = error.localizedDescription
        }
    }

    private func loadInstalled() async {
        guard let instance else { installed = nil; return }
        let generation = UUID()
        identificationGeneration = generation
        identifying = false
        let requestedKind = currentKind
        do {
            let found = try await java.contentInstalled(instance, kind: requestedKind)
            guard !Task.isCancelled, identificationGeneration == generation, self.instance?.id == instance.id, currentKind == requestedKind else { return }
            installed = found
            installedError = nil
            if found.needsIdentification == true {
                identifying = true
                defer { if identificationGeneration == generation { identifying = false } }
                if let enriched: JavaContentInstalled = try? await java.request(["java-content-identify", "--instance", instance.id, "--kind", requestedKind], as: JavaContentInstalled.self),
                   !Task.isCancelled, identificationGeneration == generation, self.instance?.id == instance.id, currentKind == requestedKind {
                    installed = enriched
                }
            }
        } catch {
            guard !Task.isCancelled, identificationGeneration == generation, self.instance?.id == instance.id else { return }
            installedError = error.localizedDescription
        }
    }

    private func install(_ hit: JavaContentHit) {
        guard let instance else { return }
        identificationGeneration = UUID()
        identifying = false
        working = hit.id
        model.appendLog("Installing " + hit.title + " into " + instance.name + "…\n")
        Task {
            defer { working = nil }
            do {
                let updated = try await java.contentChange(["java-content-install", "--instance", instance.id, "--kind", currentKind,
                                                          "--project", hit.id])
                if self.instance?.id == instance.id { installed = updated }
                await java.refresh()
                model.appendLog(hit.title + " installed.\n")
            } catch {
                message = nil
                java.error = error.localizedDescription
                model.appendLog(error.localizedDescription + "\n")
                // a CurseForge author who allows downloads only on CurseForge's site: offer the project's page
                let page = error.localizedDescription.contains("only on CurseForge") ? hit.url.flatMap(URL.init(string:)) : nil
                showError(error.localizedDescription, page: page)
            }
        }
    }

    private func change(_ arguments: [String]) {
        let target = instance?.id
        identificationGeneration = UUID()
        identifying = false
        Task {
            do {
                let updated = try await java.contentChange(arguments)
                if instance?.id == target { installed = updated }
                await java.refresh()
            } catch { showError(error.localizedDescription) }
        }
    }

    private func showError(_ text: String, page: URL? = nil) {
        let alert = NSAlert()
        alert.messageText = "Blockintosh couldn’t finish that"
        alert.informativeText = text
        if let page {
            alert.addButton(withTitle: "Open on CurseForge")
            alert.addButton(withTitle: "Cancel")
            if alert.runModal() == .alertFirstButtonReturn { NSWorkspace.shared.open(page) }
        } else {
            alert.runModal()
        }
    }
}

/// A Modrinth or CurseForge project's icon (cdn.modrinth.com, media.forgecdn.net), or a placeholder block.
struct ContentIcon: View {
    let url: String?
    var size: CGFloat = 40
    var body: some View {
        Group {
            if let url, let address = URL(string: url), ["cdn.modrinth.com", "media.forgecdn.net", "mediafilez.forgecdn.net"].contains(address.host ?? "") {
                AsyncImage(url: address) { image in image.resizable().interpolation(.medium).scaledToFill() }
                    placeholder: { LauncherTheme.frame }
            } else {
                Image(systemName: "shippingbox.fill").font(.system(size: size * 0.45)).foregroundStyle(LauncherTheme.muted)
                    .frame(maxWidth: .infinity, maxHeight: .infinity).background(LauncherTheme.frame)
            }
        }
        .frame(width: size, height: size)
        .clipShape(RoundedRectangle(cornerRadius: size * 0.2, style: .continuous))
    }
}

struct JavaProjectMetadata: Decodable {
    let body: String
    var bodyHTML: String? = nil
    let images: [String]
    struct Release: Decodable {
        let name: String
        let dependencies: Int
    }
    var versions: [Release]? = nil
}

/// A shared project overview, using Blockintosh's existing panels and action styles.
struct JavaProjectOverview<Actions: View>: View {
    let project: String
    let title: String
    let summary: String
    let icon: String?
    let author: String?
    let website: String?
    var instanceID: String? = nil
    var kind: String? = nil
    @ViewBuilder var actions: Actions
    @State private var metadata: JavaProjectMetadata?
    @State private var error: String?

    var body: some View {
        VStack(alignment: .leading, spacing: 18) {
            HStack(alignment: .top, spacing: 16) {
                ContentIcon(url: icon, size: 72)
                VStack(alignment: .leading, spacing: 6) {
                    Text(title).font(.system(size: 22, weight: .bold))
                    if let author { Text("by " + author).foregroundStyle(LauncherTheme.muted) }
                    Text(summary).font(.system(size: 12))
                }
                Spacer(minLength: 8)
                actions
            }
            if let website, let url = URL(string: website), url.scheme == "https" {
                Button { NSWorkspace.shared.open(url) } label: {
                    Label("View original project", systemImage: "arrow.up.right.square")
                }.buttonStyle(LauncherButtonStyle())
            }
            if let metadata {
                if !metadata.images.isEmpty {
                    LauncherPanel(title: "GALLERY") {
                        ScrollView(.horizontal) {
                            HStack(spacing: 12) {
                                ForEach(Array(metadata.images.enumerated()), id: \.offset) { _, image in
                                    if let url = URL(string: image) {
                                        AsyncImage(url: url) { result in
                                            if let image = result.image { image.resizable().scaledToFit() }
                                            else { Rectangle().fill(LauncherTheme.frame) }
                                        }.frame(width: 300, height: 170)
                                    }
                                }
                            }
                        }
                    }
                }
                if let versions = metadata.versions {
                    LauncherPanel(title: "COMPATIBLE RELEASES") {
                        if versions.isEmpty { LauncherNote("No releases explicitly list this Minecraft version and loader.") }
                        ForEach(Array(versions.enumerated()), id: \.offset) { _, release in
                            LauncherDetail(title: release.name, value: release.dependencies == 0 ? "" : "\(release.dependencies) required dependencies")
                        }
                    }
                }
                if !metadata.body.isEmpty {
                    LauncherPanel(title: "ABOUT") {
                        if let html = metadata.bodyHTML {
                            JavaRichDescription(html: html)
                        } else {
                            Text(metadata.body).font(.system(size: 13)).textSelection(.enabled)
                                .frame(maxWidth: .infinity, alignment: .leading)
                        }
                    }
                }
            } else if let error {
                LauncherNote("Project details unavailable: " + error)
            } else {
                HStack { ProgressView().controlSize(.small); Text("Loading project details…") }
            }
        }
        .task(id: project) {
            metadata = nil; error = nil
            do {
                var arguments = ["java-project-detail", "--project", project]
                if let instanceID, let kind { arguments += ["--instance", instanceID, "--kind", kind] }
                let result = try await JavaEditionModel.shared.request(arguments, as: JavaProjectMetadata.self)
                if !Task.isCancelled { metadata = result }
            } catch { if !Task.isCancelled { self.error = error.localizedDescription } }
        }
    }
}
