import AppKit
import SwiftUI

/// A server's status as mcsrvstat.us reports it (whether it's up, who's on, its message of the day and icon), kept for a
/// minute so the Play page and the server icons share one request.
struct JavaServerStatus {
    let online: Bool
    let players: Int?
    /// the message of the day, one line per line, with Minecraft's § formatting codes
    let motd: [String]
    let icon: NSImage?

    @MainActor private static var cache: [String: (status: JavaServerStatus?, time: Date)] = [:]
    @MainActor private static var loading: [String: Task<JavaServerStatus?, Never>] = [:]

    @MainActor static func load(_ address: String) async -> JavaServerStatus? {
        if let known = cache[address], Date().timeIntervalSince(known.time) < 60 { return known.status }
        if let task = loading[address] { return await task.value }
        let task = Task.detached(priority: .utility) { await fetch(address) }
        loading[address] = task
        let status = await task.value
        cache[address] = (status, Date())
        loading[address] = nil
        return status
    }

    nonisolated private static func fetch(_ address: String) async -> JavaServerStatus? {
        guard let path = address.addingPercentEncoding(withAllowedCharacters: .urlPathAllowed),
              let url = URL(string: "https://api.mcsrvstat.us/3/" + path) else { return nil }
        var request = URLRequest(url: url, timeoutInterval: 10)
        request.setValue("Blockintosh", forHTTPHeaderField: "User-Agent")
        guard let (data, response) = try? await URLSession.shared.data(for: request),
              (response as? HTTPURLResponse)?.statusCode == 200,
              let status = try? JSONSerialization.jsonObject(with: data) as? [String: Any] else { return nil }
        var icon: NSImage?
        if let text = status["icon"] as? String, text.hasPrefix("data:image/png;base64,"),
           let png = Data(base64Encoded: String(text.dropFirst("data:image/png;base64,".count))), png.count <= 64 * 1024 {
            icon = NSImage(data: png)
        }
        let motd = (status["motd"] as? [String: Any])?["raw"] as? [String] ?? []
        return JavaServerStatus(online: status["online"] as? Bool == true,
                                players: (status["players"] as? [String: Any])?["online"] as? Int,
                                motd: motd.map { $0.trimmingCharacters(in: .whitespaces) }, icon: icon)
    }

    /// A line with § colour and style codes as styled text
    static func styled(_ line: String) -> AttributedString {
        let colors: [Character: Color] = [
            "0": Color(white: 0), "1": Color(red: 0, green: 0, blue: 0.67), "2": Color(red: 0, green: 0.67, blue: 0),
            "3": Color(red: 0, green: 0.67, blue: 0.67), "4": Color(red: 0.67, green: 0, blue: 0), "5": Color(red: 0.67, green: 0, blue: 0.67),
            "6": Color(red: 1, green: 0.67, blue: 0), "7": Color(white: 0.67), "8": Color(white: 0.33),
            "9": Color(red: 0.33, green: 0.33, blue: 1), "a": Color(red: 0.33, green: 1, blue: 0.33), "b": Color(red: 0.33, green: 1, blue: 1),
            "c": Color(red: 1, green: 0.33, blue: 0.33), "d": Color(red: 1, green: 0.33, blue: 1), "e": Color(red: 1, green: 1, blue: 0.33),
            "f": Color(white: 1)]
        var result = AttributedString()
        var color: Color? = nil, bold = false, italic = false
        var characters = Array(line)[...]
        while let character = characters.popFirst() {
            if character == "§", let code = characters.popFirst().map({ Character($0.lowercased()) }) {
                if let found = colors[code] { color = found; bold = false; italic = false }
                else if code == "l" { bold = true }
                else if code == "o" { italic = true }
                else if code == "r" { color = nil; bold = false; italic = false }
                continue
            }
            var piece = AttributedString(String(character))
            if let color { piece.foregroundColor = color }
            if bold || italic {
                var font = Font.system(size: 10, design: .monospaced)
                if bold { font = font.bold() }
                if italic { font = font.italic() }
                piece.font = font
            }
            result += piece
        }
        return result
    }
}

/// Jump in, as Modrinth's: the servers and singleplayer worlds played most recently in any installation, newest first,
/// each with Play to start its installation and go straight in. It opens from the server button beside Play (JavaPlayPage).
struct JavaJumpIn: View {
    @EnvironmentObject private var model: LauncherModel
    @ObservedObject private var java = JavaEditionModel.shared
    @State private var dashboard: JavaDashboard?
    var limit = 8

    enum Entry: Identifiable {
        case server(JavaDashboard.Server)
        case world(JavaDashboard.World)
        var id: String { switch self { case .server(let s): "server:" + s.address; case .world(let w): "world:" + w.id } }
        var lastPlayed: Int { switch self { case .server(let s): s.lastPlayed ?? 0; case .world(let w): w.lastPlayed ?? 0 } }
        var instance: String? { switch self { case .server(let s): s.instance; case .world(let w): w.instance } }
    }

    private var entries: [Entry] {
        guard let dashboard else { return [] }
        let all = dashboard.servers.map(Entry.server) + dashboard.worlds.map(Entry.world)
        return Array(all.filter { $0.lastPlayed > 0 }.sorted { $0.lastPlayed > $1.lastPlayed }.prefix(limit))
    }

    /// closes the popover: after Play, or to open Direct Connect
    var done: () -> Void = {}
    var directConnect: () -> Void = {}

    var body: some View {
        VStack(alignment: .leading, spacing: 10) {
            Text("Jump in").font(.system(size: 15, weight: .bold))
            if entries.isEmpty {
                VStack(spacing: 8) {
                    Image(systemName: "arrow.right.circle").font(.system(size: 22))
                    Text(dashboard == nil ? "Reading your installations…" : "Servers and worlds you play appear here, a click from going straight in.")
                        .font(.system(size: 11)).multilineTextAlignment(.center)
                }.foregroundStyle(LauncherTheme.muted).frame(maxWidth: .infinity).frame(height: 110)
            } else {
                ScrollView {
                    VStack(spacing: 6) { ForEach(entries) { row($0) } }
                }.scrollIndicators(.automatic)
                    // rows are about 50 points: the list fits up to five, then scrolls
                    .frame(height: min(CGFloat(entries.count) * 56, 280))
            }
            HStack {
                Text("Recent servers and worlds from every installation").font(.system(size: 10)).foregroundStyle(LauncherTheme.muted)
                Spacer()
                Button { directConnect() } label: { Label("Direct Connect…", systemImage: "plus") }
                    .disabled(java.instances.isEmpty || !canPlay)
                    .help("Type a server's address and join it")
            }
        }
        .padding(16).frame(width: 640)
        .task(id: java.running) {
            // a game that stops has written its servers and worlds: read them again
            guard let data = try? await java.data(["java-dashboard"]),
                  let decoded = try? JSONDecoder().decode(JavaDashboard.self, from: data) else { return }
            dashboard = decoded
        }
    }

    private func instance(_ entry: Entry) -> JavaInstance? { java.instances.first { $0.id == entry.instance } }
    private var canPlay: Bool { !java.busy && !java.running }

    private func play(_ entry: Entry) {
        guard canPlay, let instance = instance(entry) else { return }
        java.attach(model)
        java.selectedInstanceID = instance.id
        switch entry {
        case .server(let server): java.play(instance, server: server.address)
        case .world(let world): java.play(instance, world: world.folder)
        }
        done()
    }

    private func row(_ entry: Entry) -> some View {
        let installation = instance(entry)
        return HStack(spacing: 12) {
            Group {
                switch entry {
                case .server(let server): JavaServerIconView(server: server, fallback: dashboard?.defaultImage, size: 38)
                case .world(let world):
                    if let image = world.image ?? LauncherImages.asset(.javaKeyArt) {
                        Image(nsImage: image).resizable().interpolation(.none).scaledToFill()
                    } else { LauncherTheme.surface }
                }
            }.frame(width: 38, height: 38).clipShape(RoundedRectangle(cornerRadius: 7))
            VStack(alignment: .leading, spacing: 4) {
                HStack(spacing: 8) {
                    Text(title(entry)).font(.system(size: 13, weight: .semibold)).lineLimit(1)
                    switch entry {
                    case .server(let server): JavaServerBadge(address: server.address)
                    case .world:
                        Label("Singleplayer", systemImage: "person").font(.system(size: 11)).foregroundStyle(LauncherTheme.muted)
                    }
                }
                HStack(spacing: 6) {
                    Text(installation.map { $0.name + " · " + $0.game } ?? "Installation removed")
                    if entry.lastPlayed > 0 {
                        Text("•")
                        Text(Date(timeIntervalSince1970: TimeInterval(entry.lastPlayed)), format: .relative(presentation: .named))
                    }
                }.font(.system(size: 11)).foregroundStyle(LauncherTheme.muted).lineLimit(1)
            }.frame(minWidth: 180, maxWidth: 260, alignment: .leading)
            Spacer(minLength: 8)
            Group {
                switch entry {
                case .server(let server): JavaServerMOTD(address: server.address)
                case .world(let world):
                    Label((world.hardcore ? "Hardcore" : world.mode.capitalized) + " mode",
                          systemImage: world.hardcore ? "heart.fill" : "square.grid.2x2")
                        .font(.system(size: 12, weight: .medium)).foregroundStyle(LauncherTheme.muted)
                }
            }.frame(maxWidth: .infinity)
            Spacer(minLength: 8)
            Button { play(entry) } label: { Label("Play", systemImage: "play").font(.system(size: 12, weight: .semibold)) }
                .buttonStyle(MintButtonStyle()).disabled(!canPlay || installation == nil)
                .help(installation.map { "Play " + $0.name + " and go straight into " + title(entry) } ?? "Its installation is gone")
            Menu {
                if let installation {
                    if case .server(let server) = entry {
                        Button("Create Shortcut…") { java.createShortcut(installation, server: server.address) }
                    }
                    Button("Open game folder") { java.openFolder(installation) }
                }
                if case .server(let server) = entry {
                    Button("Copy Address") {
                        NSPasteboard.general.clearContents()
                        NSPasteboard.general.setString(server.address, forType: .string)
                    }
                }
            } label: { Image(systemName: "ellipsis").rotationEffect(.degrees(90)).frame(width: 20, height: 24) }
                .menuStyle(.borderlessButton).menuIndicator(.hidden).fixedSize()
                .accessibilityLabel("More for " + title(entry))
        }
        .padding(.horizontal, 10).padding(.vertical, 6)
        .background(LauncherTheme.surface, in: RoundedRectangle(cornerRadius: 12))
    }

    private func title(_ entry: Entry) -> String {
        switch entry { case .server(let s): s.displayName; case .world(let w): w.name }
    }
}

/// a server's link badge and how many are on (green while it's up)
private struct JavaServerBadge: View {
    let address: String
    @State private var status: JavaServerStatus?
    var body: some View {
        HStack(spacing: 6) {
            Image(systemName: "link").font(.system(size: 10, weight: .bold)).foregroundStyle(LauncherTheme.mint)
                .padding(.horizontal, 8).padding(.vertical, 3)
                .background(LauncherTheme.mint.opacity(0.15), in: Capsule())
                .help(address)
            if let status {
                if status.online {
                    Label("\(status.players ?? 0) online", systemImage: "cellularbars")
                        .font(.system(size: 11)).foregroundStyle(.green)
                } else {
                    Image(systemName: "exclamationmark.triangle").font(.system(size: 11)).foregroundStyle(.yellow)
                        .help("Not reachable right now")
                }
            }
        }.task(id: address) { status = await JavaServerStatus.load(address) }
    }
}

/// a server's message of the day, in its own colours
private struct JavaServerMOTD: View {
    let address: String
    @State private var status: JavaServerStatus?
    var body: some View {
        VStack(spacing: 2) {
            ForEach(Array((status?.motd ?? []).prefix(2).enumerated()), id: \.offset) { _, line in
                Text(JavaServerStatus.styled(line)).font(.system(size: 10, design: .monospaced)).lineLimit(1)
            }
        }
        .foregroundStyle(LauncherTheme.muted).multilineTextAlignment(.center)
        .task(id: address) { status = await JavaServerStatus.load(address) }
    }
}
