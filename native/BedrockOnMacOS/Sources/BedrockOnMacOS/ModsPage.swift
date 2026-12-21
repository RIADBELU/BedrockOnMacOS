import SwiftUI

struct InstalledPack: Codable, Identifiable {
    let id: String
    let path: String
    let name: String
    let version: String
    let kind: String
    let edition: String
    let uuid: String
    let iconPath: String?
    var description: String? = nil
    var minimumGameVersion: String? = nil
    var sourceProject: Int? = nil
    var sourceFile: Int? = nil
    var linked: Bool? = nil
    var isLinked: Bool { linked == true }
    var kindLabel: String {
        switch kind {
        case "behavior_packs", "development_behavior_packs": "Behavior pack"
        case "resource_packs", "development_resource_packs": "Resource pack"
        case "skin_packs": "Skin pack"
        case "world_templates": "World template"
        default: "Pack"
        }
    }
}
struct ContentSnapshot: Decodable {
    let worlds: [SavedWorld]
    let worldActivity: [WorldSaveDay]
    let packs: [InstalledPack]
    let gameSession: GameSessionStatus
    /// Polled while the launcher is busy, as it is for the whole of a Dungeons or Legends game
    var dungeonsRunning: [String]? = nil
}
struct WorldSaveDay: Codable, Identifiable {
    let day: String
    let count: Int
    var id: String { day }
}
struct ModProject: Decodable, Identifiable {
    let id: Int
    let name: String
    let slug: String
    let summary: String
    let author: String
    let thumbnailUrl: String?
    var downloads: Int? = nil
}
struct ModSearchResult: Decodable {
    let results: [ModProject]
    let total: Int
    var pageSize: Int? = nil
    func hasNext(page: Int) -> Bool {
        let size = max(1, pageSize ?? 20)
        return !results.isEmpty && (page + 1) * size < min(total, 10000)
    }
}
struct ModFile: Decodable, Identifiable {
    let id: Int
    let displayName: String?
    let fileName: String?
    let fileLength: Int?
    let gameVersions: [String]?
    let isAvailable: Bool?
    var fileDate: String? = nil
    var releaseType: Int? = nil
    var dependencies: [ModDependency]? = nil
    var name: String { displayName ?? fileName ?? "File \(id)" }
    var canImport: Bool {
        let ext = ((fileName ?? "") as NSString).pathExtension.lowercased()
        return isAvailable != false && ["zip", "mcaddon", "mcpack", "mcworld", "mctemplate", "mcskin"].contains(ext)
    }
    var format: String { ((fileName ?? "") as NSString).pathExtension.uppercased() }
    var releaseLabel: String { releaseType == 1 ? "Release" : releaseType == 2 ? "Beta" : releaseType == 3 ? "Alpha" : "File" }
}
struct ModDependency: Decodable {
    let modId: Int
    let relationType: Int
}
struct ModPagination: Decodable {
    let index: Int
    let resultCount: Int
    let totalCount: Int
}
struct ModFilesResult: Decodable {
    let data: [ModFile]
    let pagination: ModPagination?
    let distributionAllowed: Bool
    let websiteUrl: String?
}
struct ModDetail: Decodable {
    let id: Int
    let name: String
    let summary: String
    let authors: [String]
    let description: String
    let descriptionError: String?
    let logoUrl: String?
    let screenshots: [ModScreenshot]
    let categories: [String]
    let downloadCount: Int
    let dateModified: String?
    let distributionAllowed: Bool
    let websiteUrl: String?
}
struct ModScreenshot: Decodable, Identifiable {
    let id: Int
    let url: String?
    let title: String
}

// Keep catalog state mounted while navigating to a project. Returning preserves
// the query, filters, pagination and scroll position without another API call.
struct ModsPage: View {
    @EnvironmentObject private var model: LauncherModel
    @State private var installedTab = false
    @State private var enhancementsTab = false
    @State private var query = ""
    @State private var kind = "addons"
    @State private var sort = 2
    @State private var page = 0
    @State private var retry = 0
    @State private var result: ModSearchResult?
    @State private var loading = true
    @State private var message: String?
    @State private var selected: ModProject?
    @State private var selectedPack: InstalledPack?
    @State private var catalogHasNext = false
    @State private var catalogTotal = 0
    private let kinds = [("addons", "Add-ons"), ("maps", "Maps"), ("texturepacks", "Textures"), ("scripts", "Scripts"), ("skins", "Skins")]
    private var searchKey: String { "\(query)|\(kind)|\(sort)|\(page)|\(retry)|\(installedTab)|\(enhancementsTab)" }
    private var destination: String { (model.selectedProfile?.name ?? "Default") + " · " + (model.selectedBuild?.edition == "preview" ? "Preview" : "Release") }
    private var packs: [InstalledPack] {
        model.installedPacks.filter { pack in
            (query.isEmpty || pack.name.localizedCaseInsensitiveContains(query)) &&
            pack.edition == (model.selectedBuild?.edition ?? "release")
        }
    }
    var body: some View {
        ZStack {
            library.opacity(selected == nil && selectedPack == nil ? 1 : 0)
                .allowsHitTesting(selected == nil && selectedPack == nil)
                .accessibilityHidden(selected != nil || selectedPack != nil)
            if let selected {
                ModDetailPage(project: selected, back: { self.selected = nil })
                    .id(selected.id)
                    .launcherTransition().zIndex(2)
            }
            if let selectedPack {
                InstalledPackPage(pack: selectedPack, back: { self.selectedPack = nil }, showProject: { project in
                    self.selectedPack = nil; selected = project
                })
                    .id(selectedPack.id)
                    .launcherTransition().zIndex(1)
            }
        }
        .launcherAnimation(value: selected?.id)
        .launcherAnimation(value: selectedPack?.id)
        .task(id: searchKey) {
            guard !installedTab, !enhancementsTab else { return }
            loading = true; message = nil; result = nil
            do {
                try await Task.sleep(for: .milliseconds(350))
                let response = try await model.searchMods(query: query, kind: kind, sort: sort, page: page)
                try Task.checkCancellation()
                result = response; catalogHasNext = response.hasNext(page: page)
                catalogTotal = response.total; loading = false
            } catch {
                guard !Task.isCancelled else { return }
                message = error.localizedDescription; loading = false
            }
        }
        .task(id: model.selectedProfileID + model.engine) { await model.refreshContent() }
        .onChange(of: query) { page = 0 }
        .onChange(of: kind) { page = 0 }
        .onChange(of: sort) { page = 0 }
        .onChange(of: model.selectedProfileID) { selectedPack = nil }
        .onChange(of: model.selectedPath) { selectedPack = nil }
    }

    private var library: some View {
        LauncherPageShell(title: "Add-ons", subtitle: "Make it your world. · " + destination, artwork: .modsCardBackground,
                          scrollResetID: "\(query)|\(kind)|\(sort)|\(page)|\(installedTab)|\(enhancementsTab)") {
            Button(action: model.importContent) { Label("IMPORT FILE", systemImage: "square.and.arrow.down") }
                .buttonStyle(MintButtonStyle()).disabled(!model.canOperate)
        } content: {
            VStack(alignment: .leading, spacing: 24) {
                HStack(spacing: 8) {
                    ModTab(title: "Discover", selected: !installedTab && !enhancementsTab) { installedTab = false; enhancementsTab = false }
                    ModTab(title: "Installed", selected: installedTab && !enhancementsTab) { installedTab = true; enhancementsTab = false }
                    // Enhancements are Windows tools (LeviLamina, BetterRTX, DLL injection): not for an iOS edition build.
                    if model.selectedBuild?.edition != "ios" {
                        ModTab(title: "Enhancements", selected: enhancementsTab) { enhancementsTab = true }
                    }
                    Spacer()
                    Text(enhancementsTab ? "OPTIONAL TOOLS" : "POWERED BY CURSEFORGE").font(.system(size: 8, weight: .heavy)).tracking(1.1).foregroundStyle(LauncherTheme.muted)
                }
                if enhancementsTab && model.selectedBuild?.edition != "ios" {
                    EnhancementsView()
                } else {
                DashboardFrame {
                    VStack(alignment: .leading, spacing: 18) {
                        HStack(spacing: 14) {
                            HStack(spacing: 10) {
                                Image(systemName: "magnifyingglass").foregroundStyle(LauncherTheme.muted)
                                TextField(installedTab ? "Search installed packs" : "Find your next adventure", text: $query)
                                    .textFieldStyle(.plain).font(.system(size: 12)).accessibilityLabel("Search add-ons")
                                if !query.isEmpty {
                                    Button { query = "" } label: { Image(systemName: "xmark.circle.fill") }
                                        .buttonStyle(.plain).accessibilityLabel("Clear search")
                                }
                            }.padding(13).background(LauncherTheme.surface, in: RoundedRectangle(cornerRadius: LauncherLook.radius(13, 4)))
                            if !installedTab {
                                LauncherMenu(title: "", value: sortName, compact: true) {
                                    LauncherMenuOption("Popular", selected: sort == 2) { sort = 2 }
                                    LauncherMenuOption("Recently updated", selected: sort == 3) { sort = 3 }
                                    LauncherMenuOption("Most downloaded", selected: sort == 6) { sort = 6 }
                                    LauncherMenuOption("Featured", selected: sort == 1) { sort = 1 }
                                }.frame(width: 160).accessibilityLabel("Sort add-ons")
                            }
                        }
                        ZStack(alignment: .topLeading) {
                            if installedTab { installedLibrary.launcherTransition() }
                            else { discover.launcherTransition() }
                        }.launcherAnimation(value: installedTab)
                    }.padding(8)
                }
                if installedTab { GlobalSkinPacksSection() }
                LauncherNote("Install into a profile, then activate packs in Minecraft’s world settings. Worlds and templates appear in Minecraft’s world library.")
                }
            }
        }
    }

    private var sortName: String { sort == 3 ? "Recently updated" : sort == 6 ? "Most downloaded" : sort == 1 ? "Featured" : "Popular" }

    private var discover: some View {
        VStack(alignment: .leading, spacing: 18) {
            HStack(spacing: 6) {
                ForEach(kinds, id: \.0) { value, title in
                    ModTab(title: title, selected: kind == value) { kind = value }
                }
            }
            HStack {
                Text(query.isEmpty ? sortName.uppercased() : "SEARCH RESULTS").font(.system(size: 10, weight: .heavy)).tracking(1.2)
                Spacer()
                if let result { Text("\(result.total.formatted()) projects").font(.system(size: 10)).foregroundStyle(LauncherTheme.muted) }
            }
            ZStack(alignment: .topLeading) {
                if loading {
                    ModLoading(label: "Finding Bedrock content…").launcherTransition()
                } else if let message {
                    ModError(message: message) { retry += 1 }.launcherTransition()
                } else if let result {
                    VStack(alignment: .leading, spacing: 12) {
                        if result.results.isEmpty {
                            LauncherEmpty(title: "Nothing here yet", message: "Try another search or explore a different content type.", symbol: "magnifyingglass")
                        }
                        LazyVGrid(columns: [GridItem(.adaptive(minimum: 218), spacing: 12)], spacing: 12) {
                            ForEach(result.results) { project in
                                ModProjectCard(project: project, installed: model.installedPacks.contains { $0.sourceProject == project.id && $0.edition == (model.selectedBuild?.edition ?? "release") }) {
                                    selected = project
                                }
                            }
                        }
                    }.launcherTransition()
                }
            }
            .frame(maxWidth: .infinity, alignment: .leading)
            .launcherAnimation(value: loading)
            .launcherAnimation(value: message)
            if page > 0 || catalogTotal > 20 {
                ModPaging(page: page, hasNext: catalogHasNext && message == nil, loading: loading,
                          previous: { loading = true; page = max(0, page - 1) },
                          next: { loading = true; page += 1 })
            }
        }
    }

    private var installedLibrary: some View {
        VStack(alignment: .leading, spacing: 12) {
            if packs.isEmpty {
                LauncherEmpty(title: query.isEmpty ? "Your world starts here" : "No matching packs", message: query.isEmpty ? "Explore Discover or import a .mcpack or .mcaddon file to build your library." : "Try a different pack name.", symbol: "shippingbox")
                if query.isEmpty {
                    Button("EXPLORE ADD-ONS") { installedTab = false }.buttonStyle(MintButtonStyle()).frame(maxWidth: .infinity)
                }
            }
            ForEach(packs) { pack in
                InstalledPackRow(pack: pack, openDetails: { selectedPack = pack }, openFolder: { model.reveal(pack.path) })
            }
        }
    }
}

struct InstalledPackRow: View {
    let pack: InstalledPack
    let openDetails: () -> Void
    let openFolder: () -> Void

    var body: some View {
        HStack(spacing: 12) {
            Button(action: openDetails) {
                HStack(spacing: 14) {
                    PackIcon(pack: pack).frame(width: 56, height: 56).clipShape(RoundedRectangle(cornerRadius: LauncherLook.radius(12, 4)))
                    VStack(alignment: .leading, spacing: 6) {
                        Text(pack.name).font(.system(size: 14, weight: .bold)).lineLimit(1)
                        Text(pack.kindLabel + " · v" + pack.version).font(.system(size: 10)).foregroundStyle(LauncherTheme.muted)
                    }
                    Spacer()
                    Text(pack.isLinked ? "LINKED" : "INSTALLED").font(.system(size: 8, weight: .heavy)).tracking(0.8).foregroundStyle(LauncherTheme.mint)
                }.padding(.vertical, 14).padding(.leading, 14).contentShape(Rectangle())
            }.buttonStyle(.plain).accessibilityLabel("View \(pack.name), \(pack.kindLabel), version \(pack.version)")
            Button(action: openFolder) { Image(systemName: "folder") }
                .buttonStyle(LauncherIconButtonStyle())
                .accessibilityLabel("Open \(pack.name) folder in Finder")
                .help("Open this add-on’s folder in Finder")
                .padding(.trailing, 14)
        }.background(LauncherTheme.surface, in: RoundedRectangle(cornerRadius: LauncherLook.radius(17, 4)))
    }
}

private struct ModProjectCard: View {
    let project: ModProject
    let installed: Bool
    let action: () -> Void
    @State private var hovered = false
    var body: some View {
        Button(action: action) {
            VStack(alignment: .leading, spacing: 0) {
                ZStack(alignment: .bottomLeading) {
                    ModThumbnail(url: project.thumbnailUrl).frame(height: 130).clipped()
                    LinearGradient(colors: [.clear, .black.opacity(0.6)], startPoint: .top, endPoint: .bottom)
                    if installed { Text("INSTALLED").foregroundStyle(.white).font(.system(size: 8, weight: .heavy)).padding(7).background(.black.opacity(0.8), in: RoundedRectangle(cornerRadius: LauncherLook.radius(LauncherLook.capsule, 3))).padding(10) }
                }.frame(height: 130)
                VStack(alignment: .leading, spacing: 8) {
                    Text(project.name).font(.system(size: 14, weight: .bold)).lineLimit(2).frame(height: 36, alignment: .topLeading)
                    Text("by " + project.author).font(.system(size: 10, weight: .medium)).foregroundStyle(LauncherTheme.mint).lineLimit(1)
                    Text(project.summary).font(.system(size: 10)).foregroundStyle(LauncherTheme.muted).lineLimit(2).frame(height: 28, alignment: .topLeading)
                    HStack {
                        if let downloads = project.downloads { Label(downloads.formatted(.number.notation(.compactName)), systemImage: "arrow.down").font(.system(size: 9)).foregroundStyle(LauncherTheme.muted) }
                        Spacer()
                        Text("EXPLORE").font(.system(size: 8, weight: .heavy)).tracking(0.8)
                        Image(systemName: "arrow.right").font(.system(size: 10, weight: .semibold))
                    }.foregroundStyle(LauncherTheme.mint).padding(.top, 6)
                }.padding(15).frame(maxWidth: .infinity, alignment: .leading)
            }.background(LauncherTheme.surface).clipShape(RoundedRectangle(cornerRadius: LauncherLook.radius(18, 4)))
                .overlay(RoundedRectangle(cornerRadius: LauncherLook.radius(18, 4)).strokeBorder(LauncherTheme.mint.opacity(hovered ? 0.45 : 0.06)))
                .contentShape(RoundedRectangle(cornerRadius: LauncherLook.radius(18, 4)))
        }.buttonStyle(.plain).onHover { hovered = $0 }
            .accessibilityLabel("Explore \(project.name) by \(project.author)")
    }
}

struct ModDetailPage: View {
    @EnvironmentObject private var model: LauncherModel
    let project: ModProject
    let back: () -> Void
    // Initial values also allow deterministic native previews of each state.
    @State var detail: ModDetail? = nil
    @State var files: ModFilesResult? = nil
    @State var tab = "overview"
    @State private var detailError: String?
    @State private var filesError: String?
    @State private var detailLoading = true
    @State private var filesLoading = true
    @State private var detailRetry = 0
    @State private var filesRetry = 0
    @State private var filePage = 0
    @State private var screenshotIndex = 0
    @State private var installingFile: Int?
    @State private var filesStarted = false
    @State private var filesHaveNext = false
    private var edition: String { model.selectedBuild?.edition ?? "release" }
    private var destination: String { (model.selectedProfile?.name ?? "Default") + " · " + (edition == "preview" ? "Preview" : "Release") }
    private var currentPacks: [InstalledPack] { model.installedPacks.filter { $0.sourceProject == project.id && $0.edition == edition } }
    private var website: URL? { modWebsite(detail?.websiteUrl ?? files?.websiteUrl) }
    private var hasNext: Bool {
        guard let files else { return false }
        if let pagination = files.pagination { return pagination.resultCount > 0 && pagination.index + pagination.resultCount < min(pagination.totalCount, 10000) }
        return files.data.count == 50
    }
    var body: some View {
        LauncherPageShell(title: detail?.name ?? project.name, subtitle: "by " + (detail?.authors.joined(separator: ", ") ?? project.author), titleLines: 2,
                          scrollResetID: "\(filePage)|\(tab)") {
            Button(action: back) { Label("ALL ADD-ONS", systemImage: "arrow.left") }
                .keyboardShortcut(.escape, modifiers: [])
        } content: {
            VStack(alignment: .leading, spacing: 24) {
                hero
                HStack(spacing: 8) {
                    ModTab(title: "Overview", selected: tab == "overview") { tab = "overview" }
                    ModTab(title: "Files", selected: tab == "files") { tab = "files" }
                    Spacer()
                    if let website { Link(destination: website) { Label("CurseForge", systemImage: "arrow.up.right") }.font(.system(size: 10, weight: .semibold)).foregroundStyle(LauncherTheme.muted) }
                }
                LauncherColumns {
                    ZStack(alignment: .topLeading) {
                        if tab == "overview" { overview.launcherTransition() }
                        else { fileLibrary.launcherTransition() }
                    }.launcherAnimation(value: tab)
                } aside: {
                    VStack(spacing: 20) {
                        LauncherPanel(title: "YOUR MINECRAFT") {
                            Text(model.selectedBuild?.version ?? "No build selected").font(.system(size: 17, weight: .semibold))
                            LauncherNote(destination)
                            if !currentPacks.isEmpty { LauncherDetail(title: "In your library", value: "\(currentPacks.count) packs") }
                            LauncherDetails(title: "Installing this add-on") {
                                LauncherNote("Choose a file for your Minecraft version, then activate imported packs in your world’s settings.")
                            }
                            if model.running { LauncherNote("Close Minecraft before installing content.") }
                            if model.busy {
                                HStack(spacing: 10) { ProgressView().controlSize(.small); Text(model.status).font(.system(size: 10)).foregroundStyle(LauncherTheme.mint) }
                            }
                            if let installingFile, !model.busy, currentPacks.contains(where: { $0.sourceFile == installingFile }) {
                                Label("Added to your library", systemImage: "checkmark.circle.fill").font(.system(size: 11, weight: .semibold)).foregroundStyle(LauncherTheme.mint)
                            }
                        }
                        if let detail {
                            LauncherPanel(title: "PROJECT DETAILS") {
                                LauncherDetail(title: "Downloads", value: detail.downloadCount.formatted())
                                if let date = modDate(detail.dateModified) { LauncherDetail(title: "Updated", value: date) }
                                if !detail.categories.isEmpty { LauncherDetail(title: "Categories", value: detail.categories.joined(separator: ", ")) }
                                LauncherDetail(title: "Creator", value: detail.authors.joined(separator: ", "))
                            }
                        }
                    }
                }
            }
        }
        .task(id: detailRetry) {
            if detail != nil && detailRetry == 0 { detailLoading = false; return }
            detailLoading = true; detailError = nil
            do {
                let response = try await model.modDetail(project: project.id)
                try Task.checkCancellation()
                detail = response; detailLoading = false
            } catch {
                guard !Task.isCancelled else { return }
                detailError = error.localizedDescription; detailLoading = false
            }
        }
        .task(id: "\(filePage):\(filesRetry)") {
            if !filesStarted && files != nil { filesStarted = true; filesLoading = false; return }
            filesStarted = true
            filesLoading = true; filesError = nil; files = nil
            do {
                let response = try await model.modFiles(project: project.id, page: filePage)
                try Task.checkCancellation()
                files = response; filesHaveNext = hasNext; filesLoading = false
            } catch {
                guard !Task.isCancelled else { return }
                filesError = error.localizedDescription; filesLoading = false
            }
        }
        .onExitCommand(perform: back)
    }

    private var hero: some View {
        ZStack(alignment: .leading) {
            GeometryReader { geometry in
                ModThumbnail(url: detail?.screenshots.first?.url ?? detail?.logoUrl ?? project.thumbnailUrl, placeholder: false)
                    .frame(width: geometry.size.width, height: geometry.size.height).clipped()
            }.allowsHitTesting(false)
            LinearGradient(colors: [LauncherTheme.canvas.opacity(0.95), LauncherTheme.canvas.opacity(0.75), LauncherTheme.canvas.opacity(0.12)], startPoint: .leading, endPoint: .trailing)
                .allowsHitTesting(false)
            HStack(alignment: .top, spacing: 20) {
                ModThumbnail(url: detail?.logoUrl ?? project.thumbnailUrl, fit: true)
                    .frame(width: 88, height: 88).clipShape(RoundedRectangle(cornerRadius: LauncherLook.radius(18, 4)))
                VStack(alignment: .leading, spacing: 14) {
                    Text("BUILT FOR BEDROCK").font(.system(size: 8, weight: .heavy)).tracking(1.7).foregroundStyle(LauncherTheme.mint)
                    Text(detail?.summary ?? project.summary).font(.system(size: 13, weight: .medium)).lineSpacing(3).lineLimit(4).frame(maxWidth: 490, alignment: .leading)
                    Button { tab = "files" } label: { Label("BROWSE VERSIONS", systemImage: "arrow.down.circle") }.buttonStyle(MintButtonStyle())
                }
                Spacer(minLength: 0)
            }.padding(26)
        }.frame(height: 208).clipShape(RoundedRectangle(cornerRadius: LauncherLook.radius(20, 4)))
            .padding(8).background(LauncherTheme.frame, in: RoundedRectangle(cornerRadius: LauncherLook.radius(28, 4)))
            .overlay(RoundedRectangle(cornerRadius: LauncherLook.radius(28, 4)).strokeBorder(LauncherTheme.border))
    }

    private var overview: some View {
        VStack(alignment: .leading, spacing: 24) {
            if let detail, !detail.screenshots.isEmpty {
                DashboardSection(title: "IN THE WORLD") {
                    DashboardFrame {
                        VStack(spacing: 12) {
                            ZStack {
                                ModThumbnail(url: detail.screenshots[min(screenshotIndex, detail.screenshots.count - 1)].url, fit: true)
                                    .id(screenshotIndex).launcherTransition()
                            }
                                .frame(height: 245).clipShape(RoundedRectangle(cornerRadius: LauncherLook.radius(16, 4)))
                                .launcherAnimation(value: screenshotIndex)
                                .accessibilityHidden(false).accessibilityLabel("Project screenshot \(screenshotIndex + 1) of \(detail.screenshots.count)")
                            HStack {
                                Button { screenshotIndex = max(0, screenshotIndex - 1) } label: { Image(systemName: "chevron.left") }.disabled(screenshotIndex == 0).accessibilityLabel("Previous screenshot")
                                Spacer()
                                Text("\(screenshotIndex + 1) / \(detail.screenshots.count)").font(.system(size: 10)).foregroundStyle(LauncherTheme.muted)
                                Spacer()
                                Button { screenshotIndex = min(detail.screenshots.count - 1, screenshotIndex + 1) } label: { Image(systemName: "chevron.right") }.disabled(screenshotIndex == detail.screenshots.count - 1).accessibilityLabel("Next screenshot")
                            }
                        }
                    }
                }
            }
            LauncherPanel(title: "ABOUT THIS PROJECT") {
                if detailLoading { ModLoading(label: "Loading project details…") }
                if let detailError { ModError(message: detailError) { detailRetry += 1 } }
                if let detail {
                    if let error = detail.descriptionError {
                        LauncherNote(error)
                        Button("RETRY DESCRIPTION") { detailRetry += 1 }
                    }
                    Text(modDescription(detail.description.isEmpty ? (detail.descriptionError == nil ? "The creator hasn’t added a full description.\n\n" + project.summary : project.summary) : detail.description))
                        .font(.system(size: 12)).lineSpacing(6).textSelection(.enabled).fixedSize(horizontal: false, vertical: true)
                } else if !detailLoading {
                    Text(project.summary).font(.system(size: 12)).lineSpacing(5).textSelection(.enabled)
                }
            }
        }
    }

    private var fileLibrary: some View {
        LauncherPanel(title: "AVAILABLE FILES") {
            LauncherNote("Select a release below. Version labels are supplied by the creator; check the description for setup instructions and dependencies.")
            ZStack(alignment: .topLeading) {
                if filesLoading {
                    ModLoading(label: "Loading available files…").launcherTransition()
                } else if let filesError {
                    ModError(message: filesError) { filesRetry += 1 }.launcherTransition()
                } else if let files {
                    VStack(alignment: .leading, spacing: 16) {
                        if !files.distributionAllowed {
                            LauncherNote("This creator requires downloads through CurseForge. Download there, then use Import File to add the archive to this profile.")
                            Button(action: model.importContent) { Label("IMPORT FILE", systemImage: "square.and.arrow.down") }.buttonStyle(MintButtonStyle()).disabled(!model.canOperate)
                        }
                        if files.data.isEmpty { LauncherEmpty(title: "No files available", message: "Check the creator’s CurseForge page for release information.", symbol: "shippingbox") }
                        ForEach(files.data) { file in fileRow(file, distribution: files.distributionAllowed) }
                    }.launcherTransition()
                }
            }
            .frame(maxWidth: .infinity, alignment: .leading)
            .launcherAnimation(value: filesLoading)
            .launcherAnimation(value: filesError)
            if filePage > 0 || filesHaveNext || hasNext {
                ModPaging(page: filePage, hasNext: hasNext && filesError == nil, loading: filesLoading,
                          previous: { filesLoading = true; filePage = max(0, filePage - 1) },
                          next: { filesLoading = true; filePage += 1 })
            }
        }
    }

    private func fileRow(_ file: ModFile, distribution: Bool) -> some View {
        let installed = currentPacks.contains { $0.sourceFile == file.id }
        return VStack(alignment: .leading, spacing: 12) {
            HStack {
                Text(file.releaseLabel.uppercased()).font(.system(size: 8, weight: .heavy)).tracking(1).foregroundStyle(file.releaseType == 2 || file.releaseType == 3 ? LauncherTheme.sand : LauncherTheme.mint)
                Spacer()
                if let date = modDate(file.fileDate) { Text(date).font(.system(size: 9)).foregroundStyle(LauncherTheme.muted) }
            }
            Text(file.name).font(.system(size: 13, weight: .bold)).textSelection(.enabled).fixedSize(horizontal: false, vertical: true)
            Text(file.format + (file.fileLength.map { " · " + ByteCountFormatter.string(fromByteCount: Int64($0), countStyle: .file) } ?? ""))
                .font(.system(size: 10)).foregroundStyle(LauncherTheme.muted)
            if let versions = file.gameVersions, !versions.isEmpty {
                Text("Minecraft " + versions.joined(separator: ", ")).font(.system(size: 10)).foregroundStyle(LauncherTheme.muted).fixedSize(horizontal: false, vertical: true)
            }
            if let dependencies = file.dependencies {
                let required = dependencies.filter { $0.relationType == 3 }
                if !required.isEmpty {
                    Text("\(required.count) required dependencies · install separately").font(.system(size: 10)).foregroundStyle(LauncherTheme.sand)
                    if let website {
                        Link("View dependencies on CurseForge ↗", destination: website.appendingPathComponent("relations/dependencies")).font(.system(size: 10))
                    }
                }
            }
            HStack {
                if installed { Label("Installed", systemImage: "checkmark.circle.fill").font(.system(size: 10, weight: .semibold)).foregroundStyle(LauncherTheme.mint) }
                else if !file.canImport { Text(file.isAvailable == false ? "Unavailable" : "Import this format manually").font(.system(size: 10)).foregroundStyle(LauncherTheme.muted) }
                Spacer()
                if !distribution, let website {
                    Link("DOWNLOAD ↗", destination: website.appendingPathComponent("files/\(file.id)")).font(.system(size: 10, weight: .bold)).foregroundStyle(LauncherTheme.mint)
                } else {
                    Button(installingFile == file.id && model.busy ? "INSTALLING…" : installed ? "INSTALLED" : "INSTALL") {
                        installingFile = file.id
                        model.installMod(project: project.id, file: file.id, page: filePage)
                    }.buttonStyle(MintButtonStyle()).disabled(!distribution || !model.canOperate || !file.canImport || installed)
                        .accessibilityLabel("Install \(file.name) into \(destination)")
                }
            }
        }.padding(16).frame(maxWidth: .infinity, alignment: .leading).background(LauncherTheme.frame.opacity(0.4), in: RoundedRectangle(cornerRadius: LauncherLook.radius(15, 4)))
    }
}

private struct InstalledPackPage: View {
    @EnvironmentObject private var model: LauncherModel
    let pack: InstalledPack
    let back: () -> Void
    let showProject: (ModProject) -> Void
    @State private var confirmingRemoval = false
    var body: some View {
        LauncherPageShell(title: pack.name, subtitle: pack.kindLabel + " · " + (pack.edition == "preview" ? "Preview" : "Release"), titleLines: 2) {
            Button(action: back) { Label("INSTALLED PACKS", systemImage: "arrow.left") }
                .keyboardShortcut(.escape, modifiers: [])
        } content: {
            LauncherColumns {
                LauncherPanel(title: "ABOUT THIS PACK") {
                    PackIcon(pack: pack).frame(width: 110, height: 110).clipShape(RoundedRectangle(cornerRadius: LauncherLook.radius(20, 4)))
                    Text(pack.description?.isEmpty == false ? pack.description! : "This pack doesn’t include a description in its manifest.").font(.system(size: 13)).lineSpacing(5).textSelection(.enabled)
                    LauncherNote("Activate this pack in Minecraft’s world settings. World templates are available when creating a world.")
                    if let project = pack.sourceProject {
                        Button("VIEW CURSEFORGE PROJECT") {
                            showProject(ModProject(id: project, name: pack.name, slug: "", summary: pack.description ?? "", author: "CurseForge creator", thumbnailUrl: nil))
                        }.buttonStyle(MintButtonStyle())
                    }
                }
            } aside: {
                LauncherPanel(title: "IN YOUR LIBRARY") {
                    LauncherDetail(title: "Version", value: pack.version)
                    LauncherDetail(title: "Profile", value: model.selectedProfile?.name ?? "Default")
                    LauncherDetail(title: "Content type", value: pack.kindLabel)
                    if let minimum = pack.minimumGameVersion, !minimum.isEmpty { LauncherDetail(title: "Minimum Minecraft", value: minimum) }
                    LauncherDivider()
                    LauncherAction(title: "Open pack folder", symbol: "folder") { model.reveal(pack.path) }
                    LauncherAction(title: "Remove pack", symbol: "trash", role: .destructive) { confirmingRemoval = true }
                        .disabled(!model.canOperate || pack.isLinked)
                    if pack.isLinked { LauncherNote("This pack uses a symbolic link. Manage its link and source files in Finder.") }
                    LauncherDetails(title: "Pack details") {
                        LauncherNote("Removing affects only this profile and edition. Worlds are kept; worlds using the pack may need it reinstalled.")
                        LauncherNote("Pack ID: " + pack.uuid).textSelection(.enabled)
                    }
                }
            }
        }.onExitCommand(perform: back)
        .confirmationDialog("Remove \(pack.name)?", isPresented: $confirmingRemoval, titleVisibility: .visible) {
            Button("Remove pack", role: .destructive) { model.removePack(pack) }
            Button("Cancel", role: .cancel) {}
        } message: {
            Text("This removes only this installed pack from \(model.selectedProfile?.name ?? "Default") · \(pack.edition == "preview" ? "Preview" : "Release"). Its files are kept in the profile’s .removed-packs folder for recovery. Worlds are preserved.")
        }
        .onChange(of: model.installedPacks.map(\.id)) {
            if !model.installedPacks.contains(where: { $0.id == pack.id }) { back() }
        }
    }
}

private struct PackIcon: View {
    let pack: InstalledPack
    var body: some View {
        Group {
            if let path = pack.iconPath, let image = LauncherImages.load(path) { Image(nsImage: image).resizable().scaledToFit() }
            else { ZStack { LauncherTheme.surface; Image(systemName: "shippingbox").font(.system(size: 30)).foregroundStyle(LauncherTheme.mint) } }
        }.accessibilityHidden(true)
    }
}
struct ModThumbnail: View {
    let url: String?
    var fit = false
    var placeholder = true
    /// Image hosts: CurseForge's CDN, and Nexus Mods' for Minecraft Dungeons II (DungeonsModsPage)
    var hosts = ["forgecdn.net"]
    private var imageURL: URL? {
        guard let url, let parsed = URL(string: url), parsed.scheme == "https", parsed.user == nil, parsed.password == nil,
              parsed.port == nil || parsed.port == 443,
              let host = parsed.host, hosts.contains(where: { host == $0 || host.hasSuffix("." + $0) }) else { return nil }
        return parsed
    }
    var body: some View {
        GeometryReader { geometry in
            AsyncImage(url: imageURL) { phase in
                if let image = phase.image {
                    if fit { image.resizable().scaledToFit().frame(width: geometry.size.width, height: geometry.size.height) }
                    else { image.resizable().scaledToFill().frame(width: geometry.size.width, height: geometry.size.height).clipped() }
                } else {
                    ZStack {
                        LauncherTheme.surface
                        if placeholder { Image(systemName: phase.error == nil ? "shippingbox" : "photo").font(.system(size: 30)).foregroundStyle(LauncherTheme.mint.opacity(0.6)) }
                    }.frame(width: geometry.size.width, height: geometry.size.height)
                }
            }
        // scaledToFill artwork can extend its hit region outside a clipped
        // frame. Images are decorative; parent cards own their click targets.
        }.background(LauncherTheme.surface).accessibilityHidden(true).allowsHitTesting(false)
    }
}
struct ModTab: View {
    let title: String
    let selected: Bool
    let action: () -> Void
    var body: some View {
        Button(action: action) {
            Text(title).font(.system(size: 11, weight: .semibold)).padding(.horizontal, 16).padding(.vertical, 10)
                .foregroundStyle(selected ? LauncherTheme.onAccent : LauncherTheme.muted)
                .background(selected ? LauncherTheme.mint : LauncherTheme.surface, in: RoundedRectangle(cornerRadius: LauncherLook.radius(LauncherLook.capsule, 3)))
        }.buttonStyle(.plain).accessibilityAddTraits(selected ? .isSelected : [])
            .launcherAnimation(value: selected)
    }
}
struct ModLoading: View {
    let label: String
    var body: some View { ProgressView(label).font(.system(size: 11)).foregroundStyle(LauncherTheme.muted).frame(maxWidth: .infinity).padding(.vertical, 36) }
}
struct ModError: View {
    let message: String
    let retry: () -> Void
    var body: some View {
        VStack(alignment: .leading, spacing: 12) {
            Label("Couldn’t load content", systemImage: "wifi.exclamationmark").font(.system(size: 13, weight: .semibold))
            LauncherNote(message)
            Button("TRY AGAIN", action: retry)
        }.padding(16).frame(maxWidth: .infinity, alignment: .leading)
    }
}
struct ModPaging: View {
    let page: Int
    let hasNext: Bool
    let loading: Bool
    let previous: () -> Void
    let next: () -> Void
    var body: some View {
        HStack {
            Button(action: previous) { Label("Previous", systemImage: "chevron.left") }.disabled(page == 0 || loading)
            Spacer()
            ZStack {
                Text("Page \(page + 1)").id(page).launcherTransition()
            }.font(.system(size: 10)).foregroundStyle(LauncherTheme.muted)
                .launcherAnimation(value: page)
            Spacer()
            Button("Next", action: next).disabled(!hasNext || loading)
        }.padding(.top, 8)
    }
}
private func modWebsite(_ value: String?) -> URL? {
    guard let value, let url = URL(string: value), url.scheme == "https", url.user == nil, url.password == nil,
          url.host == "curseforge.com" || url.host == "www.curseforge.com" else { return nil }
    return url
}
func modDate(_ value: String?) -> String? {
    guard let value else { return nil }
    let formatter = ISO8601DateFormatter()
    formatter.formatOptions = [.withInternetDateTime, .withFractionalSeconds]
    guard let date = formatter.date(from: value) ?? ISO8601DateFormatter().date(from: value) else { return nil }
    return date.formatted(date: .abbreviated, time: .omitted)
}

func modDescription(_ text: String) -> AttributedString {
    var attributed = AttributedString(text)
    if let detector = try? NSDataDetector(types: NSTextCheckingResult.CheckingType.link.rawValue) {
        for match in detector.matches(in: text, range: NSRange(text.startIndex..., in: text)) {
            guard let url = match.url, ["https", "http"].contains(url.scheme),
                  let stringRange = Range(match.range, in: text), let range = Range(stringRange, in: attributed) else { continue }
            attributed[range].link = url
            attributed[range].foregroundColor = LauncherTheme.mint
        }
    }
    return attributed
}
