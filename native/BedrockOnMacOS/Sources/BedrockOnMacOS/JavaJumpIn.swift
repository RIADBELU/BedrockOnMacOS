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
/// each with Play to start its installation and go straight in. The new look shows it beside the news (JavaPlayPage).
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

    /// opens Direct Connect
    var directConnect: () -> Void = {}

    var body: some View {
        panel
            .task(id: java.running) {
                // a game that stops has written its servers and worlds: read them again
                guard let data = try? await java.data(["java-dashboard"]),
                      let decoded = try? JSONDecoder().decode(JavaDashboard.self, from: data) else { return }
                dashboard = decoded
            }
    }

    /// beside the news: the recent servers and worlds, scrolling, with Direct Connect along the bottom
    private var panel: some View {
        DashboardFrame(padding: 14) {
            VStack(alignment: .leading, spacing: 6) {
                Text("JUMP IN").font(.system(size: 9, weight: .heavy)).tracking(1.2)
                    .foregroundStyle(LauncherTheme.muted).accessibilityAddTraits(.isHeader)
                if entries.isEmpty {
                    VStack(spacing: 8) {
                        Image(systemName: "server.rack").font(.system(size: 22))
                        Text(dashboard == nil ? "Reading your installations…" : "Servers and worlds you play appear here.")
                            .font(.system(size: 11))
                    }.foregroundStyle(LauncherTheme.muted).frame(maxWidth: .infinity, maxHeight: .infinity)
                } else {
                    ScrollView { list }.scrollIndicators(.automatic)
                }
                // a footer, as the classic look's Jump in has its own
                Button { directConnect() } label: {
                    Text("DIRECT CONNECT").font(.system(size: 9, weight: .bold)).tracking(0.8)
                        .foregroundStyle(LauncherTheme.muted).frame(maxWidth: .infinity).frame(height: 34)
                        .background(LauncherTheme.surface, in: RoundedRectangle(cornerRadius: LauncherLook.radius(12, 4)))
                        .contentShape(Rectangle())
                }
                    .buttonStyle(.plain).disabled(java.instances.isEmpty || !canPlay)
                    .help("Type a server's address and join it")
            }
        }
    }

    private var list: some View {
        VStack(spacing: 0) {
            ForEach(Array(entries.enumerated()), id: \.element.id) { index, entry in
                row(entry)
                if index < entries.count - 1 { LauncherDivider() }
            }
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
    }

    /// one entry: icon, then its name (with the server's status), where and when it was played, and the server's message
    /// or the world's mode; Play and More on the right
    private func row(_ entry: Entry) -> some View {
        let installation = instance(entry)
        return HStack(alignment: .center, spacing: 12) {
            Group {
                switch entry {
                case .server(let server): JavaServerIconView(server: server, fallback: dashboard?.defaultImage, size: 38)
                case .world(let world):
                    if let image = world.image ?? LauncherImages.asset(.javaKeyArt) {
                        Image(nsImage: image).resizable().interpolation(.none).scaledToFill()
                    } else { LauncherTheme.surface }
                }
            }.frame(width: 38, height: 38).clipShape(RoundedRectangle(cornerRadius: LauncherLook.radius(9)))
            VStack(alignment: .leading, spacing: 3) {
                HStack(spacing: 8) {
                    Text(title(entry)).font(.system(size: 12, weight: .semibold)).lineLimit(1).truncationMode(.middle)
                    switch entry {
                    case .server(let server): JavaServerBadge(address: server.address).fixedSize()
                    case .world(let world):
                        Text((world.hardcore ? "Hardcore" : world.mode.capitalized) + " · Singleplayer")
                            .font(.system(size: 11)).foregroundStyle(LauncherTheme.muted).lineLimit(1).fixedSize()
                    }
                }
                HStack(spacing: 5) {
                    Text(installation.map { $0.name } ?? "Installation removed")
                    if entry.lastPlayed > 0 {
                        Text("·")
                        Text(Date(timeIntervalSince1970: TimeInterval(entry.lastPlayed)), format: .relative(presentation: .named))
                    }
                }.font(.system(size: 10)).foregroundStyle(LauncherTheme.muted).lineLimit(1)
                if case .server(let server) = entry { JavaServerMOTD(address: server.address) }
            }.frame(maxWidth: .infinity, alignment: .leading)
            Button("PLAY") { play(entry) }
                .buttonStyle(LauncherButtonStyle()).disabled(!canPlay || installation == nil).fixedSize()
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
            } label: {
                Image(systemName: "ellipsis").font(.system(size: 11, weight: .bold)).foregroundStyle(LauncherTheme.muted)
                    .frame(width: 28, height: 28).background(LauncherTheme.text.opacity(0.05), in: Circle())
            }
                .menuStyle(.borderlessButton).menuIndicator(.hidden).fixedSize()
                .accessibilityLabel("More for " + title(entry))
        }
        .padding(.vertical, 9)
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
            if let status {
                if status.online {
                    HStack(spacing: 4) {
                        Circle().fill(.green).frame(width: 6, height: 6)
                        Text("\(status.players ?? 0) online")
                    }.font(.system(size: 11)).foregroundStyle(.green)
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
        Group {
            if let line = status?.motd.first(where: { !$0.isEmpty }) {
                Text(JavaServerStatus.styled(line)).font(.system(size: 10, design: .monospaced)).lineLimit(1)
                    .foregroundStyle(LauncherTheme.muted)
                    .help((status?.motd ?? []).map { $0.replacingOccurrences(of: "§[0-9a-fk-or]", with: "", options: [.regularExpression, .caseInsensitive]) }
                        .joined(separator: "\n"))
            }
        }.task(id: address) { status = await JavaServerStatus.load(address) }
    }
}
