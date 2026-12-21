import SwiftUI

struct NewsBlock: Codable {
    let kind: String
    let text: String
}

struct NewsArticle: Codable, Identifiable {
    let id: String
    let title: String
    let summary: String
    let publishedAt: String
    let source: String
    let sourceUrl: String?
    let blocks: [NewsBlock]
    var dateLabel: String {
        guard let date = ISO8601DateFormatter().date(from: publishedAt) else { return "" }
        return date.formatted(date: .abbreviated, time: .omitted)
    }
}

struct LauncherNews: Decodable {
    let minecraft: NewsArticle?
    let launcher: NewsArticle
    let stale: Bool
    let message: String?
}

struct DashboardNews: View {
    @EnvironmentObject private var model: LauncherModel
    let open: (NewsArticle) -> Void
    /// Java Edition's page: the newest Java release's patch notes in place of Bedrock's changelog
    var java = false
    @State var news: LauncherNews? = nil
    @State private var message: String?
    @State private var loading = true
    @State private var retry = 0
    @State private var loadedEdition: String?
    @State private var launcherArticle: NewsArticle?
    /// The iOS edition has no changelog of its own here: it shows the Release news, labelled iOS.
    private var selectedEdition: String { model.selectedBuild?.edition ?? "release" }
    private var edition: String { java ? "java" : selectedEdition == "ios" ? "release" : selectedEdition }
    private var version: String? { edition == "uwp" ? model.selectedBuild?.version : nil }
    /* Which changelog is showing: one per edition, and one per Windows 10 Edition version. */
    private var newsKey: String { version.map { edition + ":" + $0 } ?? edition }

    var body: some View {
        DashboardFrame {
            HStack(spacing: 10) {
                card(article: news?.minecraft, minecraft: true)
                card(article: news?.launcher ?? launcherArticle, minecraft: false)
            }
        }
        .task(id: "\(newsKey):\(retry)") {
            let local = Bundle.main.url(forResource: "launcher-news", withExtension: "json")
                ?? URL(fileURLWithPath: model.workspace).appendingPathComponent("news/launcher.json")
            if let data = try? Data(contentsOf: local) { launcherArticle = try? JSONDecoder().decode(NewsArticle.self, from: data) }
            while !Task.isCancelled {
                await load()
                do { try await Task.sleep(for: .seconds(15 * 60)) } catch { return }
            }
        }
    }

    private func load() async {
        let key = newsKey
        if loadedEdition != key { news = nil }
        loading = true; message = nil
        do {
            let response = try await model.news(edition: edition, version: version, force: retry > 0)
            try Task.checkCancellation()
            news = response; loadedEdition = key; message = response.message; loading = false
        } catch {
            guard !Task.isCancelled else { return }
            message = "Could not load news. Try again."; loading = false
        }
    }

    private func badge(_ text: String) -> some View {
        Text(text).font(.system(size: 7, weight: .heavy)).tracking(1.1)
            .foregroundStyle(.black).padding(.horizontal, 8).padding(.vertical, 3)
            .background(LauncherTheme.badgeFill, in: RoundedRectangle(cornerRadius: LauncherLook.radius(LauncherLook.capsule, 3)))
    }

    /// one news card: artwork above its badge, date, two-line title and buttons
    private func shell<Artwork: View, Badge: View, Footer: View>(@ViewBuilder artwork: () -> Artwork, @ViewBuilder badge: () -> Badge,
                                                                 date: () -> String, title: () -> String,
                                                                 @ViewBuilder footer: () -> Footer) -> some View {
        VStack(alignment: .leading, spacing: 0) {
            // decorative: scaledToFill art reaches past the clip for clicks, up over the Play bar's buttons
            ZStack { artwork() }.frame(height: 116).clipped().allowsHitTesting(false).accessibilityHidden(true)
            VStack(alignment: .leading, spacing: 7) {
                HStack(spacing: 5) {
                    badge()
                    Spacer(minLength: 0)
                    Text(date()).font(.system(size: 8)).foregroundStyle(LauncherTheme.muted)
                }
                Text(title()).font(.system(size: 13, weight: .bold)).lineLimit(2)
                    .frame(height: 34, alignment: .topLeading).frame(maxWidth: .infinity, alignment: .leading)
                HStack(alignment: .center, spacing: 8) { footer() }.frame(height: 28)
            }.padding(12)
        }.frame(maxWidth: .infinity, maxHeight: .infinity, alignment: .top)
            .background(LauncherTheme.surface)
            .clipShape(RoundedRectangle(cornerRadius: LauncherLook.radius(18, 4)))
    }

    private func card(article: NewsArticle?, minecraft: Bool) -> some View {
        shell {
            if minecraft && java {
                GeometryReader { geometry in
                    if let image = LauncherImages.asset(.javaKeyArt) {
                        Image(nsImage: image).resizable().interpolation(.high).scaledToFill()
                            .frame(width: geometry.size.width, height: geometry.size.height).clipped()
                    }
                }
                Color.black.opacity(0.2)
            } else if minecraft {
                GeometryReader { geometry in
                    if !model.selectedPath.isEmpty, LauncherImages.gameArtworkPath(model.selectedPath) != nil {
                        MinecraftArtwork(buildPath: model.selectedPath, violet: edition == "preview")
                    } else if let image = LauncherImages.asset(.worldsCardBackground) {
                        Image(nsImage: image).resizable().scaledToFill()
                            .frame(width: geometry.size.width, height: geometry.size.height).clipped()
                    }
                }
                Color.black.opacity(0.2)
                BuildWordmark(edition: edition).padding(.horizontal, 24).padding(.vertical, 26)
            } else {
                LauncherTheme.brandSurface
                VStack(spacing: 10) {
                    BedrockMark().frame(width: 34, height: 34)
                    VStack(spacing: 6) {
                        Text("BLOCKINTOSH").font(.system(size: 13, weight: .heavy)).tracking(1.2)
                        Text("RELEASE NOTES").font(.system(size: 7, weight: .bold)).tracking(1.8)
                            .foregroundStyle(LauncherTheme.mint)
                    }
                }.padding(16)
            }
        } badge: {
            badge(minecraft ? (java ? "JAVA EDITION" : edition == "uwp" ? "WINDOWS 10" : selectedEdition == "ios" ? "iOS" : edition.uppercased()) : "LAUNCHER")
        } date: {
            article?.dateLabel ?? ""
        } title: {
            article?.title ?? (loading ? "Loading the latest news…" : "News unavailable")
        } footer: {
            if minecraft && message != nil {
                Button { retry += 1 } label: {
                    Label(news?.stale == true ? "SAVED · RETRY" : "RETRY", systemImage: "arrow.clockwise")
                        .font(.system(size: 7, weight: .bold))
                }.buttonStyle(.plain).foregroundStyle(LauncherTheme.muted).disabled(loading)
                    .help(message ?? "").accessibilityLabel(message ?? "Retry news")
            } else if loading && article == nil { ProgressView().controlSize(.mini) }
            Spacer(minLength: 0)
            Button("READ MORE") { if let article { open(article) } }
                .buttonStyle(MintButtonStyle()).disabled(article == nil)
                .accessibilityLabel("Read more: " + (article?.title ?? "news unavailable"))
        }
    }
}

struct NewsReader: View {
    let article: NewsArticle
    let back: () -> Void

    var body: some View {
        LauncherPageShell(title: "News", subtitle: article.source + " · " + article.dateLabel, lockBanner: false) {
            Button(action: back) { Label("BACK TO NEWS", systemImage: "arrow.left") }
                .keyboardShortcut(.escape, modifiers: [])
        } content: {
            VStack(alignment: .leading, spacing: 26) {
                Text(article.title).font(.system(size: 30, weight: .bold)).tracking(-0.5)
                    .fixedSize(horizontal: false, vertical: true)
                // lazy: Java Edition's patch notes run to thousands of lines
                LazyVStack(alignment: .leading, spacing: 15) {
                    ForEach(Array(article.blocks.enumerated()), id: \.offset) { _, block in
                        HStack(alignment: .top, spacing: 10) {
                            if block.kind == "bullet" { Text("•").foregroundStyle(LauncherTheme.mint) }
                            Text(block.text)
                                .font(.system(size: block.kind == "heading" ? 19 : 13, weight: block.kind == "heading" ? .bold : .regular))
                                .foregroundStyle(block.kind == "heading" ? LauncherTheme.text : LauncherTheme.text.opacity(0.84))
                                .lineSpacing(6).fixedSize(horizontal: false, vertical: true)
                        }.padding(.top, block.kind == "heading" ? 13 : 0)
                    }
                }.textSelection(.enabled)
                if let value = article.sourceUrl, let url = URL(string: value), url.scheme == "https", url.host == "feedback.minecraft.net" {
                    Link(destination: url) { Label("Source · Mojang Studios", systemImage: "arrow.up.right") }
                        .font(.system(size: 11, weight: .semibold)).foregroundStyle(LauncherTheme.mint)
                }
            }.padding(28).frame(maxWidth: 820, alignment: .leading)
                .background(LauncherTheme.surface, in: RoundedRectangle(cornerRadius: LauncherLook.radius(20, 4)))
                .padding(10).background(LauncherTheme.frame, in: RoundedRectangle(cornerRadius: LauncherLook.radius(28, 4)))
                .frame(maxWidth: .infinity, alignment: .leading)
        }.onExitCommand(perform: back)
    }
}

/// The Blockintosh Discord invite as a card of its own: its artwork above (the logo in clear view), and Join Now across
/// the bottom. The classic look's Java Edition page shows it beside Jump in.
struct DashboardDiscordCard: View {
    static let invite = URL(string: "https://discord.gg/5ebGWsEd57")!

    var body: some View {
        VStack(spacing: 0) {
            GeometryReader { geometry in
                if let image = LauncherImages.asset(.discordCard) {
                    Image(nsImage: image).resizable().scaledToFill()
                        .frame(width: geometry.size.width, height: geometry.size.height).clipped()
                } else {
                    Color(red: 0.255, green: 0.31, blue: 0.91)
                }
            }
            // decorative: scaledToFill art reaches past the clip for clicks
            .allowsHitTesting(false).accessibilityHidden(true)
            // the whole strip under the artwork is Join Now, edge to edge with square corners: the card's own
            // rounding is the only rounding
            Button("JOIN NOW") { NSWorkspace.shared.open(Self.invite) }
                .buttonStyle(DiscordStripButtonStyle()).launcherPointer()
                .accessibilityLabel("Join the Blockintosh Discord for updates, help and the community")
        }
        .frame(maxWidth: .infinity, maxHeight: .infinity)
    }
}

/// Join Now as a full-width strip, dark like the footer buttons under Jump in, with none of the system's button shape
private struct DiscordStripButtonStyle: ButtonStyle {
    @State private var hovered = false
    func makeBody(configuration: Configuration) -> some View {
        configuration.label
            .font(.system(size: 8, weight: .bold)).tracking(0.7)
            .foregroundStyle(hovered ? LauncherTheme.text : LauncherTheme.muted)
            .frame(maxWidth: .infinity).frame(height: 44)
            .background(Rectangle().fill(LauncherTheme.surface))
            .overlay(Rectangle().fill(LauncherTheme.text.opacity(configuration.isPressed ? 0.08 : hovered ? 0.04 : 0)))
            .contentShape(Rectangle())
            .onHover { hovered = $0 }
    }
}
