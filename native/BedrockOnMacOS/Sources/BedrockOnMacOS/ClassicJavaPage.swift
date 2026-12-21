import AppKit
import SwiftUI

/// What the classic Java page shows beyond the installations (java-dashboard, launcher_java_activity.py): playtime by
/// day from Minecraft's logs, the servers the installations joined most recently and every server they know.
struct JavaDashboard: Decodable, Equatable {
    struct Day: Decodable, Equatable { let day: String; let minutes: Int }
    struct Server: Decodable, Equatable, Identifiable {
        let name: String
        let address: String
        var icon: String? = nil
        /// when an installation last joined it (Unix time); none if only saved in a multiplayer list
        var lastPlayed: Int? = nil
        var instance: String? = nil
        var id: String { address }
        /// what to call it: the name the player gave it, or its address while it keeps Minecraft's default name
        var displayName: String {
            let trimmed = name.trimmingCharacters(in: .whitespaces)
            return trimmed.isEmpty || trimmed.caseInsensitiveCompare("Minecraft Server") == .orderedSame ? address : trimmed
        }
        /// the server's own icon from the multiplayer list (a base64 PNG)
        var image: NSImage? { icon.flatMap { Data(base64Encoded: $0) }.flatMap(NSImage.init(data:)) }
    }
    /// a singleplayer world (launcher_java_activity.saved_worlds): folder is its name in saves/, which opens it
    struct World: Decodable, Equatable, Identifiable {
        let name: String
        let folder: String
        var lastPlayed: Int? = nil
        var mode: String = "survival"
        var hardcore: Bool = false
        var icon: String? = nil
        var instance: String? = nil
        var id: String { (instance ?? "") + "/" + folder }
        var image: NSImage? { icon.flatMap { Data(base64Encoded: $0) }.flatMap(NSImage.init(data:)) }
    }
    let activity: [Day]
    let servers: [Server]
    var allServers: [Server] = []
    var worlds: [World] = []
    /// the icon Minecraft draws for a server without one, from a client jar on this Mac (a base64 PNG)
    var defaultIcon: String? = nil
    var defaultImage: NSImage? { defaultIcon.flatMap { Data(base64Encoded: $0) }.flatMap(NSImage.init(data:)) }

    enum CodingKeys: String, CodingKey { case activity, servers, allServers, worlds, defaultIcon }
    init(from decoder: Decoder) throws {
        let container = try decoder.container(keyedBy: CodingKeys.self)
        activity = try container.decode([Day].self, forKey: .activity)
        servers = try container.decode([Server].self, forKey: .servers)
        allServers = try container.decodeIfPresent([Server].self, forKey: .allServers) ?? servers
        defaultIcon = try container.decodeIfPresent(String.self, forKey: .defaultIcon)
        worlds = try container.decodeIfPresent([World].self, forKey: .worlds) ?? []
    }
}

/// Server icons the multiplayer list doesn't have, from mcsrvstat.us (the icon a server sends while online), kept for
/// the session; a server offline or without one has none.
@MainActor
enum JavaServerIcon {
    private static var cache: [String: NSImage?] = [:]
    private static var loading: [String: Task<NSImage?, Never>] = [:]

    static func cached(_ address: String) -> NSImage?? { cache[address] }

    static func load(_ address: String) async -> NSImage? {
        if let known = cache[address] { return known }
        if let task = loading[address] { return await task.value }
        let task = Task.detached(priority: .utility) { await fetch(address) }
        loading[address] = task
        let image = await task.value
        cache[address] = image
        loading[address] = nil
        return image
    }

    nonisolated private static func fetch(_ address: String) async -> NSImage? {
        await JavaServerStatus.load(address)?.icon
    }
}

/// A server's icon: its own from the multiplayer list, else the one it sends (JavaServerIcon), else Minecraft's
/// default for a server without one.
struct JavaServerIconView: View {
    let server: JavaDashboard.Server
    let fallback: NSImage?
    /// a square icon of this size; none fills the space it's given (a tile's artwork), cropped to it
    var size: CGFloat? = 40
    @State private var fetched: NSImage?

    var body: some View {
        Group {
            if let image = server.image ?? fetched ?? JavaServerIcon.cached(server.address).flatMap({ $0 }) ?? fallback {
                Image(nsImage: image).resizable().interpolation(.medium).scaledToFill()
            } else {
                Image(systemName: "server.rack").font(.system(size: (size ?? 40) * 0.5)).foregroundStyle(LauncherTheme.muted)
            }
        }.frame(width: size, height: size).frame(maxWidth: size == nil ? .infinity : nil, maxHeight: size == nil ? .infinity : nil)
            .clipShape(RoundedRectangle(cornerRadius: (size ?? 0) * 0.18))
            .task(id: server.address) { if server.image == nil { fetched = await JavaServerIcon.load(server.address) } }
            .accessibilityHidden(true)
    }
}

/// The classic look's Play page for Java Edition: the classic dashboard's layout (ClassicDashboard), as Blockintosh's
/// Sense-style design draws it. A status chip at the top; the hero (name, Play, last played, total playtime and the
/// installation); News (Java Edition's and Blockintosh's) beside the installations; then weekly activity, the servers and
/// worlds played most recently (Jump in) and the Blockintosh Discord. The window's background is Java Edition's key art unless the desktop wallpaper
/// is shown.
struct ClassicJavaPage: View {
    @EnvironmentObject private var model: LauncherModel
    @ObservedObject private var java = JavaEditionModel.shared
    let navigate: (LauncherPage) -> Void
    @State private var dashboardData: JavaDashboard?
    @State private var selectedNews: NewsArticle?
    @State private var showingServers = false
    @State private var connecting: JavaInstance?

    var body: some View {
        ZStack {
            dashboard.opacity(selectedNews == nil ? 1 : 0)
                .allowsHitTesting(selectedNews == nil)
                .accessibilityHidden(selectedNews != nil)
            if let selectedNews {
                NewsReader(article: selectedNews, back: { self.selectedNews = nil })
            }
        }
        // over the whole window, so the rails and header dim too
        .launcherWindowModal("java-servers", isPresented: showingServers) { serversModal.environmentObject(model) }
        .sheet(item: $connecting) { instance in JavaDirectConnectSheet(instance: instance).environmentObject(model) }
        .task {
            java.attach(model)
            await java.refresh()
            await java.followRunningGame()
        }
        // the logs a game writes are what the weekly activity and recent servers read: reload when one stops
        .task(id: java.running) { await loadDashboard() }
    }

    private func loadDashboard() async {
        guard let data = try? await java.data(["java-dashboard"]),
              let decoded = try? JSONDecoder().decode(JavaDashboard.self, from: data) else { return }
        dashboardData = decoded
    }

    private var dashboard: some View {
        GeometryReader { geometry in
            let gap: CGFloat = 20
            let available = geometry.size.width - 80
            ScrollView {
                VStack(alignment: .leading, spacing: 0) {
                    statusHeader.padding(.top, 26)
                    hero.padding(.top, 30).launcherEntrance()
                    if let error = java.error { errorNote(error).padding(.top, 16) }
                    HStack(alignment: .top, spacing: gap) {
                        DashboardSection(title: "NEWS") {
                            DashboardNews(open: { selectedNews = $0 }, java: true).frame(height: 248)
                        }
                            .frame(width: (available - gap) * 0.62)
                        DashboardSection(title: "INSTALLATIONS") { installations.frame(height: 248) }
                            .frame(maxWidth: .infinity)
                    }.padding(.top, 40).launcherEntrance(delay: 0.07)
                    HStack(alignment: .top, spacing: gap) {
                        DashboardSection(title: "WEEKLY ACTIVITY") { weeklyActivity.frame(height: 164) }
                            .frame(width: (available - gap) * 0.38)
                        DashboardSection(title: "JUMP IN") { recentServers.frame(height: 164) }
                            .frame(maxWidth: .infinity)
                        DashboardSection(title: "COMMUNITY") {
                            // no inner padding: the artwork and Join Now reach the frame's edges, clipped to its corners
                            DashboardFrame(padding: 0) { DashboardDiscordCard() }
                                .clipShape(RoundedRectangle(cornerRadius: LauncherLook.radius(25, LauncherGlass.radius(4, glass: 22)),
                                                            style: .continuous))
                                .frame(height: 164)
                        }
                            .frame(width: 230)
                    }.padding(.top, 20).launcherEntrance(delay: 0.12)
                }.padding(.horizontal, 40).padding(.bottom, 24)
            }.scrollIndicators(.hidden)
        }
    }

    // MARK: Status and hero

    /// the account's face and name, and how long Minecraft has been running while it is
    private var statusHeader: some View {
        HStack(spacing: 10) {
            Spacer()
            VoltraBanner().padding(.trailing, 8)
            TimelineView(.periodic(from: .now, by: 1)) { context in
                VStack(alignment: .trailing, spacing: 4) {
                    Text(statusTitle).font(.system(size: 9, weight: .heavy)).lineLimit(1).truncationMode(.tail)
                    Text(statusSubtitle(at: context.date)).font(.system(size: 8, weight: .bold)).monospacedDigit()
                        .foregroundStyle(LauncherTheme.wallpaperSecondary).lineLimit(1)
                }
            }.shadow(color: LauncherTheme.textShadow, radius: 2, y: 1)
            Button { navigate(.accounts) } label: {
                // a local profile wears its own skin file; a signed-in account fetches its face by UUID
                JavaFace(uuid: java.accounts.current?.local == true ? nil : java.accounts.current?.uuid,
                         skinPath: java.accounts.current?.local == true ? java.accounts.current?.skin : nil)
                    .frame(width: 28, height: 28).clipShape(RoundedRectangle(cornerRadius: 9))
                    .background(LauncherTheme.surface, in: RoundedRectangle(cornerRadius: 9))
                    .padding(5).background(LauncherTheme.frame, in: RoundedRectangle(cornerRadius: 13))
            }.buttonStyle(RailButtonStyle()).accessibilityLabel(statusTitle).help("Java Edition accounts")
        }.frame(height: 38)
    }

    private var statusTitle: String {
        let name = java.accounts.current?.name.uppercased() ?? "NOT SIGNED IN"
        return java.running ? name + " • IN GAME" : name
    }

    private func statusSubtitle(at date: Date) -> String {
        if java.running, let started = java.status?.running?.started {
            let minutes = max(0, Int(date.timeIntervalSince1970) - started) / 60
            return (minutes < 60 ? "\(minutes)MIN" : "\(minutes / 60)H \(minutes % 60)MIN") + " · " + (runningInstance?.name.uppercased() ?? "MINECRAFT")
        }
        guard let current = java.accounts.current else { return "SIGN IN TO PLAY" }
        return current.local ? "LOCAL PROFILE" : "JAVA EDITION"
    }

    private var runningInstance: JavaInstance? {
        java.status?.running.flatMap { running in java.instances.first { $0.id == running.instance } }
    }

    private var hero: some View {
        VStack(alignment: .leading, spacing: 9) {
            Text("Minecraft: Java Edition").font(.system(size: 42, weight: .bold)).tracking(-0.9)
                .foregroundStyle(LauncherTheme.text).lineLimit(1).minimumScaleFactor(0.6)
                .shadow(color: LauncherTheme.textShadow, radius: 3, y: 1)
            HStack(spacing: 18) {
                primary
                stat("LAST PLAYED", value: lastPlayed, symbol: "clock.arrow.circlepath")
                stat("TOTAL PLAYTIME", value: ClassicGamePage.duration(java.instances.reduce(0) { $0 + ($1.playtime ?? 0) } / 60).uppercased(),
                     symbol: "hourglass")
                stat("INSTALLATION", value: (java.selectedInstance.map { $0.name + " · " + $0.game } ?? "NONE").uppercased(),
                     symbol: "square.stack.3d.up")
                Spacer(minLength: 0)
            }
            if java.busy && java.progress?.type != "download-progress", let operation = java.operation {
                Text(operation + "…").font(.system(size: 11)).foregroundStyle(LauncherTheme.muted)
            }
        }
    }

    private var lastPlayed: String {
        guard let last = java.instances.compactMap(\.lastPlayed).max() else { return "NEVER" }
        let date = Date(timeIntervalSince1970: TimeInterval(last))
        if Calendar.current.isDateInToday(date) { return "TODAY" }
        if Calendar.current.isDateInYesterday(date) { return "YESTERDAY" }
        return date.formatted(.relative(presentation: .named)).uppercased()
    }

    @ViewBuilder private var primary: some View {
        if java.status == nil {
            LauncherLoadingButton(title: "CHECKING", symbol: "magnifyingglass")
        } else if let progress = java.progress, progress.type == "download-progress" {
            HStack(spacing: 10) {
                LauncherProgressRing(fraction: progress.fraction, symbol: "arrow.down", tint: LauncherTheme.mint, size: 22)
                VStack(alignment: .leading, spacing: 2) {
                    Text(progress.progressTitle).font(.system(size: 10, weight: .heavy))
                    Text(progress.progressDetail).font(.system(size: 9)).foregroundStyle(LauncherTheme.muted).monospacedDigit()
                }
                // a launch's downloads: a red Cancel beside them
                if java.canCancelLaunch || java.cancellingLaunch {
                    LaunchCancelButton(cancelling: java.cancellingLaunch, status: progress.progressTitle, compact: true,
                                       action: java.cancelLaunch)
                }
            }.accessibilityElement(children: .contain)
        } else if java.canCancelLaunch || java.cancellingLaunch {
            // waiting on the launch: Play becomes a red Cancel
            LaunchCancelButton(cancelling: java.cancellingLaunch, status: (java.operation ?? "Starting") + "…",
                               action: java.cancelLaunch)
        } else if java.running {
            // The game is open: Play becomes Stop, in red
            Button { java.stop() } label: {
                HStack(spacing: 10) {
                    Image(systemName: "stop.circle.fill").font(.system(size: 13))
                    Text("STOP")
                }.padding(.vertical, 3)
            }.buttonStyle(MintButtonStyle(stop: true))
                .help("Quit Minecraft (it saves first)")
        } else if java.instances.isEmpty {
            Button { navigate(.builds) } label: {
                HStack(spacing: 10) {
                    Image(systemName: "plus.circle.fill").font(.system(size: 13))
                    Text("NEW INSTALLATION")
                }.padding(.vertical, 3)
            }.buttonStyle(MintButtonStyle())
        } else {
            Button { if let instance = java.selectedInstance { java.play(instance) } } label: {
                HStack(spacing: 10) {
                    Image(systemName: "play.circle.fill").font(.system(size: 13))
                    Text(java.busy ? (java.operation ?? "WORKING").uppercased() : "PLAY")
                }.padding(.vertical, 3)
            }.buttonStyle(MintButtonStyle()).disabled(java.busy || java.selectedInstance == nil)
                .help("Install anything missing and start Minecraft " + (java.selectedInstance?.game ?? ""))
        }
    }

    // MARK: Installations

    private var installations: some View {
        DashboardFrame {
            if java.instances.isEmpty {
                VStack(spacing: 10) {
                    Image(systemName: "square.stack.3d.up").font(.system(size: 22))
                    Text("No installations yet").font(.system(size: 9))
                    Button("NEW INSTALLATION") { navigate(.builds) }.buttonStyle(MintButtonStyle())
                }.foregroundStyle(LauncherTheme.muted).frame(maxWidth: .infinity, maxHeight: .infinity)
            } else {
                ScrollView {
                    VStack(spacing: 8) {
                        ForEach(java.instances) { instance in installationRow(instance) }
                    }
                }.scrollIndicators(.automatic)
            }
        }
    }

    /// one installation, as the design draws a session: its own play (or stop) button, its name and version, and when
    /// it was last played
    private func installationRow(_ instance: JavaInstance) -> some View {
        let selected = instance.id == java.selectedInstance?.id
        let running = java.status?.running?.instance == instance.id
        return HStack(spacing: 10) {
            Button {
                if running { java.stop() } else { java.selectedInstanceID = instance.id; java.play(instance) }
            } label: {
                Image(systemName: running ? "stop.fill" : "play.fill").font(.system(size: 10, weight: .bold))
                    .foregroundStyle(running ? Color.white : LauncherTheme.muted)
                    .frame(width: 30, height: 30)
                    .background(running ? LauncherAccent.red.face : LauncherTheme.text.opacity(0.06), in: Circle())
            }.buttonStyle(.plain).disabled(!running && (java.busy || java.running))
                .help(running ? "Quit Minecraft (it saves first)" : "Play " + instance.name)
                .accessibilityLabel((running ? "Stop " : "Play ") + instance.name)
            Button { java.selectedInstanceID = instance.id } label: {
                HStack(spacing: 10) {
                    VStack(alignment: .leading, spacing: 3) {
                        Text(instance.name).font(.system(size: 10, weight: .bold)).foregroundStyle(LauncherTheme.text).lineLimit(1)
                        Text((instance.game + " · " + instance.loaderTitle).uppercased())
                            .font(.system(size: 7, weight: .heavy)).tracking(0.6).foregroundStyle(LauncherTheme.muted).lineLimit(1)
                    }
                    Spacer(minLength: 6)
                    VStack(alignment: .trailing, spacing: 3) {
                        Text(running ? "IN GAME" : instance.linked.map { $0.source == "Folder" ? "LINKED" : $0.source.uppercased() } ?? "BLOCKINTOSH")
                            .font(.system(size: 7, weight: .heavy)).tracking(0.6)
                            .foregroundStyle(running ? LauncherTheme.mint : LauncherTheme.text.opacity(0.8)).lineLimit(1)
                        Text(instance.lastPlayed.map { Date(timeIntervalSince1970: TimeInterval($0)).formatted(.relative(presentation: .named)) } ?? "Not played yet")
                            .font(.system(size: 7)).foregroundStyle(LauncherTheme.muted).lineLimit(1)
                    }
                    LauncherAssetImage(.minecraftBlock).frame(width: 26, height: 26)
                        .padding(3).background(LauncherTheme.text.opacity(0.05), in: RoundedRectangle(cornerRadius: 8))
                }.contentShape(Rectangle())
            }.buttonStyle(.plain).disabled(java.running)
                .accessibilityLabel(instance.name + ", " + instance.subtitle).accessibilityAddTraits(selected ? .isSelected : [])
        }
        .padding(.horizontal, 10).padding(.vertical, 8)
        .background(LauncherTheme.surface, in: RoundedRectangle(cornerRadius: 17))
        .overlay(RoundedRectangle(cornerRadius: 17).strokeBorder(selected ? LauncherTheme.mint.opacity(0.35) : .clear))
        .contextMenu {
            Button("Play") { java.selectedInstanceID = instance.id; java.play(instance) }.disabled(java.busy || java.running)
            Button("Open game folder") { java.openFolder(instance) }
            Button("Join Server…") { connecting = instance }.disabled(java.busy || java.running)
            Button("Create Shortcut…") { java.createShortcut(instance) }
            Button("Manage installations…") { navigate(.builds) }
        }
    }

    // MARK: Weekly activity

    private var weeklyActivity: some View {
        let days = dashboardData?.activity ?? []
        let total = days.reduce(0) { $0 + $1.minutes }
        let peak = max(60, days.map(\.minutes).max() ?? 0)
        return DashboardFrame {
            VStack(spacing: 8) {
                HStack(spacing: 10) {
                    // a local profile wears its own skin file; a signed-in account fetches its face by UUID
                    JavaPortrait(name: java.accounts.current?.name ?? "?",
                                 uuid: java.accounts.current?.local == true ? nil : java.accounts.current?.uuid,
                                 skinPath: java.accounts.current?.local == true ? java.accounts.current?.skin : nil,
                                 size: 44)
                    GeometryReader { geometry in
                        HStack(alignment: .bottom, spacing: 5) {
                            ForEach(Array(lastSevenDays.enumerated()), id: \.offset) { _, date in
                                let minutes = days.first { $0.day == Self.dayKey(date) }?.minutes ?? 0
                                VStack(spacing: 5) {
                                    ZStack(alignment: .bottom) {
                                        RoundedRectangle(cornerRadius: 3).fill(LauncherTheme.text.opacity(0.025))
                                        RoundedRectangle(cornerRadius: 3).fill(Color(red: 0.43, green: 0.68, blue: 0.73))
                                            .frame(height: minutes == 0 ? 0 : max(5, 48 * CGFloat(minutes) / CGFloat(peak)))
                                    }.frame(height: 48)
                                    Text(date.formatted(.dateTime.weekday(.narrow))).font(.system(size: 6, weight: .bold)).foregroundStyle(LauncherTheme.muted)
                                }.frame(width: max(5, (geometry.size.width - 30) / 7))
                                    .accessibilityElement()
                                    .accessibilityLabel(date.formatted(date: .abbreviated, time: .omitted) + ": " + ClassicGamePage.duration(minutes))
                            }
                        }
                    }.frame(height: 60)
                }.padding(10).frame(maxWidth: .infinity).frame(height: 86)
                    .background(LauncherTheme.surface, in: RoundedRectangle(cornerRadius: 16))
                VStack(spacing: 4) {
                    Text(total == 0 ? "NO PLAY THIS WEEK" : ClassicGamePage.duration(total).uppercased() + " THIS WEEK")
                        .font(.system(size: 7, weight: .bold)).tracking(0.7)
                    Text("Playtime · past 7 days, from every installation").font(.system(size: 7))
                }.foregroundStyle(LauncherTheme.muted).frame(maxWidth: .infinity).frame(height: 47)
                    .background(LauncherTheme.surface, in: RoundedRectangle(cornerRadius: 12))
            }
        }
    }

    private var lastSevenDays: [Date] {
        (0..<7).map { Calendar.current.date(byAdding: .day, value: $0 - 6, to: Date()) ?? Date() }
    }

    static func dayKey(_ date: Date) -> String {
        let components = Calendar.current.dateComponents([.year, .month, .day], from: date)
        return String(format: "%04d-%02d-%02d", components.year ?? 0, components.month ?? 0, components.day ?? 0)
    }

    // MARK: Recent servers

    /// the servers joined most recently, as the classic dashboard's builds card draws its builds
    private var recentServers: some View {
        let servers = dashboardData?.servers ?? []
        return DashboardFrame {
            VStack(spacing: 8) {
                // square tiles, as many as fit across, each server's icon filling its tile
                GeometryReader { geometry in
                    let side: CGFloat = 81, gap: CGFloat = 6
                    let fits = max(1, Int((geometry.size.width + gap) / (side + gap)))
                    HStack(spacing: gap) {
                        ForEach(jumpIn.prefix(fits)) { entry in
                            Group {
                                switch entry {
                                case .server(let server): serverTile(server)
                                case .world(let world): worldTile(world)
                                }
                            }.frame(width: side, height: side)
                        }
                        if jumpIn.isEmpty {
                            VStack(spacing: 8) {
                                Image(systemName: "server.rack").font(.system(size: 22))
                                Text(dashboardData == nil ? "Reading your installations…" : "Servers and worlds you play appear here").font(.system(size: 9))
                            }.foregroundStyle(LauncherTheme.muted).frame(maxWidth: .infinity).frame(height: side)
                        }
                    }
                }.frame(height: 81)
                HStack(spacing: 6) {
                    Button { connecting = java.selectedInstance } label: {
                        Text("DIRECT CONNECT").font(.system(size: 7, weight: .bold)).tracking(0.7)
                            .foregroundStyle(LauncherTheme.muted).frame(maxWidth: .infinity).frame(height: 47)
                            .background(LauncherTheme.surface, in: RoundedRectangle(cornerRadius: 12))
                    }.buttonStyle(.plain).disabled(java.selectedInstance == nil || java.busy || java.running)
                    Button { showingServers = true } label: {
                        Text("VIEW ALL SERVERS").font(.system(size: 7, weight: .bold)).tracking(0.7)
                            .foregroundStyle(LauncherTheme.muted).frame(maxWidth: .infinity).frame(height: 47)
                            .background(LauncherTheme.surface, in: RoundedRectangle(cornerRadius: 12))
                    }.buttonStyle(.plain).disabled(dashboardData == nil)
                }
            }
        }
    }

    /// one recent server: its icon fills the square, its name over a shade along the bottom; a click plays the
    /// selected installation and joins it
    /// Jump in: the servers and singleplayer worlds played most recently, newest first
    private var jumpIn: [JavaJumpIn.Entry] {
        let all = (dashboardData?.servers ?? []).map(JavaJumpIn.Entry.server) + (dashboardData?.worlds ?? []).map(JavaJumpIn.Entry.world)
        return all.filter { $0.lastPlayed > 0 }.sorted { $0.lastPlayed > $1.lastPlayed }
    }

    /// one recent world: its icon fills the square, its name beneath; a click plays its installation and opens it
    private func worldTile(_ world: JavaDashboard.World) -> some View {
        let instance = java.instances.first { $0.id == world.instance }
        return Button {
            guard let instance, !java.busy, !java.running else { return }
            java.selectedInstanceID = instance.id
            java.play(instance, world: world.folder)
        } label: {
            ZStack(alignment: .bottom) {
                LauncherTheme.surface
                if let image = world.image ?? LauncherImages.asset(.javaKeyArt) {
                    Image(nsImage: image).resizable().interpolation(.none).scaledToFill()
                }
                LinearGradient(colors: [.clear, .black.opacity(0.8)], startPoint: .center, endPoint: .bottom)
                VStack(spacing: 1) {
                    Text(world.name.uppercased()).font(.system(size: 7, weight: .bold))
                    Text("SINGLEPLAYER").font(.system(size: 5, weight: .bold)).opacity(0.7)
                }.foregroundStyle(.white).lineLimit(1).minimumScaleFactor(0.6).padding(.horizontal, 5).padding(.bottom, 6)
            }.clipShape(RoundedRectangle(cornerRadius: 10))
                .contentShape(RoundedRectangle(cornerRadius: 10))
        }.buttonStyle(.plain).disabled(instance == nil || java.busy || java.running)
            .help(instance.map { "Play " + $0.name + " and open " + world.name } ?? "Its installation is gone")
            .accessibilityLabel("Play " + world.name + ", singleplayer")
    }

    private func serverTile(_ server: JavaDashboard.Server) -> some View {
        Button { join(server) } label: {
            ZStack(alignment: .bottom) {
                LauncherTheme.surface
                JavaServerIconView(server: server, fallback: dashboardData?.defaultImage, size: nil)
                LinearGradient(colors: [.clear, .black.opacity(0.8)], startPoint: .center, endPoint: .bottom)
                Text(server.displayName.uppercased()).font(.system(size: 7, weight: .bold)).foregroundStyle(.white)
                    .lineLimit(1).minimumScaleFactor(0.6).padding(.horizontal, 5).padding(.bottom, 7)
            }.clipShape(RoundedRectangle(cornerRadius: 10))
                .contentShape(RoundedRectangle(cornerRadius: 10))
        }.buttonStyle(.plain).disabled(!canJoin)
            .help(joinHelp(server))
            .accessibilityLabel("Join " + server.displayName + ", " + server.address)
    }

    private var canJoin: Bool { java.selectedInstance != nil && !java.busy && !java.running }

    /// the installation that last joined server, else the selected one
    private func joinInstance(_ server: JavaDashboard.Server) -> JavaInstance? {
        java.instances.first { $0.id == server.instance } ?? java.selectedInstance
    }

    /// play the installation that last joined server (else the selected one) and join it once Minecraft starts
    private func join(_ server: JavaDashboard.Server) {
        guard canJoin, let instance = joinInstance(server) else { return }
        java.selectedInstanceID = instance.id
        java.play(instance, server: server.address)
    }

    private func joinHelp(_ server: JavaDashboard.Server) -> String {
        if java.running { return server.address + " · quit Minecraft to join another server" }
        guard let instance = joinInstance(server) else { return server.address + " · add an installation to join it" }
        return "Play " + instance.name + " and join " + server.address
    }

    private var serverCountLabel: String {
        let count = dashboardData?.allServers.count ?? 0
        return count == 1 ? "1 server · every installation" : "\(count) servers · every installation"
    }

    // MARK: All servers

    /// every server the installations saved or joined, in a classic-look panel over the page
    private var serversModal: some View {
        let servers = dashboardData?.allServers ?? []
        return ZStack {
            Color.black.opacity(0.55).ignoresSafeArea()
                .onTapGesture { showingServers = false }
                .accessibilityHidden(true)
            VStack(alignment: .leading, spacing: 14) {
                HStack(alignment: .firstTextBaseline, spacing: 10) {
                    Text("ALL SERVERS").font(.system(size: 14, weight: .heavy)).tracking(1.5)
                    Text(serverCountLabel.uppercased()).font(.system(size: 7, weight: .bold)).tracking(0.7)
                        .foregroundStyle(LauncherTheme.muted)
                    Spacer(minLength: 0)
                    Button("DIRECT CONNECT") { showingServers = false; connecting = java.selectedInstance }
                        .font(.system(size: 7, weight: .bold)).buttonStyle(LauncherButtonStyle())
                        .disabled(java.selectedInstance == nil || java.busy || java.running)
                        .help("Type a server's address and join it")
                    Button { showingServers = false } label: {
                        Image(systemName: "xmark").font(.system(size: 10, weight: .bold)).foregroundStyle(LauncherTheme.muted)
                            .frame(width: 26, height: 26).background(LauncherTheme.text.opacity(0.06), in: Circle())
                    }.buttonStyle(.plain).keyboardShortcut(.cancelAction).help("Close").accessibilityLabel("Close")
                }
                if servers.isEmpty {
                    VStack(spacing: 8) {
                        Image(systemName: "server.rack").font(.system(size: 22))
                        Text("No servers yet. Servers you add or join in Minecraft appear here.").font(.system(size: 9))
                    }.foregroundStyle(LauncherTheme.muted).frame(maxWidth: .infinity).frame(height: 140)
                } else {
                    ScrollView {
                        VStack(spacing: 8) {
                            ForEach(servers) { server in serverRow(server) }
                        }
                    }.scrollIndicators(.automatic)
                        // rows are 56 points with 8 between: the panel fits the list, up to six rows, then scrolls
                        .frame(height: min(CGFloat(servers.count) * 64 - 8, 376))
                }
                Text("From every installation's multiplayer list and the servers its logs say it joined.")
                    .font(.system(size: 7)).foregroundStyle(LauncherTheme.muted)
            }.padding(20)
                .frame(width: 560)
                .background(LauncherTheme.frame, in: RoundedRectangle(cornerRadius: LauncherLook.radius(25, 4), style: .continuous))
                .background(LauncherTheme.surface.opacity(0.98), in: RoundedRectangle(cornerRadius: LauncherLook.radius(25, 4), style: .continuous))
                .overlay(RoundedRectangle(cornerRadius: LauncherLook.radius(25, 4), style: .continuous).strokeBorder(LauncherTheme.border, lineWidth: 1))
                .shadow(color: .black.opacity(0.45), radius: 30, y: 12)
                .accessibilityElement(children: .contain)
                .accessibilityAddTraits(.isModal)
                .accessibilityLabel("All servers")
        }
    }

    private func serverRow(_ server: JavaDashboard.Server) -> some View {
        let installation = installationName(server.instance)
        return Button {
            showingServers = false
            join(server)
        } label: {
            HStack(spacing: 12) {
                JavaServerIconView(server: server, fallback: dashboardData?.defaultImage, size: 36)
                VStack(alignment: .leading, spacing: 3) {
                    Text(server.displayName).font(.system(size: 10, weight: .bold)).foregroundStyle(LauncherTheme.text).lineLimit(1)
                    Text(server.address).font(.system(size: 8)).foregroundStyle(LauncherTheme.muted).lineLimit(1)
                }
                Spacer(minLength: 8)
                VStack(alignment: .trailing, spacing: 3) {
                    Text((installation ?? "").uppercased()).font(.system(size: 7, weight: .heavy)).tracking(0.6)
                        .foregroundStyle(LauncherTheme.text.opacity(0.7)).lineLimit(1)
                    Group {
                        if let played = server.lastPlayed {
                            Text("Joined ") + Text(Date(timeIntervalSince1970: TimeInterval(played)), format: .relative(presentation: .named))
                        } else {
                            Text("Saved, not joined lately")
                        }
                    }.font(.system(size: 7)).foregroundStyle(LauncherTheme.muted).lineLimit(1)
                }
            }.padding(10).frame(maxWidth: .infinity)
                .background(LauncherTheme.surface, in: RoundedRectangle(cornerRadius: 12))
                .overlay(RoundedRectangle(cornerRadius: 12).strokeBorder(server.instance != nil && server.instance == java.selectedInstance?.id
                                                                       ? LauncherTheme.mint.opacity(0.35) : .clear))
                .contentShape(RoundedRectangle(cornerRadius: 12))
        }.buttonStyle(.plain).disabled(!canJoin)
            .help(joinHelp(server))
            .contextMenu {
                Button("Copy Address") {
                    NSPasteboard.general.clearContents()
                    NSPasteboard.general.setString(server.address, forType: .string)
                }
                // the installation that last joined it, else the selected one, as Join plays
                if let instance = java.instances.first(where: { $0.id == server.instance }) ?? java.selectedInstance {
                    Button("Create Shortcut for " + instance.name + "…") { java.createShortcut(instance, server: server.address) }
                }
            }
            .accessibilityLabel("Join " + server.displayName + ", " + server.address + (installation.map { ", " + $0 } ?? ""))
    }

    private func installationName(_ identifier: String?) -> String? {
        identifier.flatMap { id in java.instances.first { $0.id == id }?.name }
    }

    // MARK: Pieces

    private func errorNote(_ error: String) -> some View {
        HStack(alignment: .top, spacing: 10) {
            Image(systemName: "exclamationmark.triangle.fill").foregroundStyle(.yellow)
            Text(error).font(.system(size: 11)).fixedSize(horizontal: false, vertical: true)
            Spacer(minLength: 0)
            Button { java.error = nil } label: { Image(systemName: "xmark") }.buttonStyle(.plain).accessibilityLabel("Dismiss")
        }.padding(12).background(LauncherTheme.surface.opacity(0.95), in: RoundedRectangle(cornerRadius: 14))
    }

    private func stat(_ title: String, value: String, symbol: String) -> some View {
        HStack(spacing: 7) {
            Image(systemName: symbol).font(.system(size: 15, weight: .semibold))
            VStack(alignment: .leading, spacing: 3) {
                Text(title).font(.system(size: 8, weight: .heavy)).foregroundStyle(LauncherTheme.text.opacity(0.90))
                Text(value).font(.system(size: 8, weight: .bold)).foregroundStyle(LauncherTheme.wallpaperSecondary)
                    .lineLimit(1).truncationMode(.tail)
            }
        }.shadow(color: LauncherTheme.textShadow, radius: 2, y: 1)
            .accessibilityElement(children: .combine)
    }
}

/// A Java account's skin face, square, for small chips; Minecraft's block until it loads or without an account.
private struct JavaFace: View {
    let uuid: String?
    /// a local profile's skin PNG on disk: its face, with no fetch (its offline UUID has no face to fetch)
    var skinPath: String? = nil
    @State private var face: NSImage?
    var body: some View {
        Group {
            if let skinPath, let local = LauncherImages.load(skinPath, skin: true) {
                Image(nsImage: local).resizable().interpolation(.none)
            } else if let face = face ?? JavaSkinFace.cached(uuid) {
                Image(nsImage: face).resizable().interpolation(.none)
            } else {
                LauncherAssetImage(.minecraftBlock).padding(3)
            }
        }.task(id: uuid) { face = await JavaSkinFace.load(uuid) }
    }
}
