import SwiftUI

/// Join a server from Bedrock Edition's Play: type its address, and Play starts Minecraft and joins it once it's in
/// (Bedrock's minecraft://connect link, scripts/launcher_bedrock_connect.py). The port is 19132 when left out.
/// launcher_bedrock_servers.listing: played lately, added in Minecraft, and Minecraft's featured servers
struct BedrockServers: Decodable {
    struct Server: Decodable, Identifiable {
        let name: String
        let address: String?
        var lastPlayed: Int? = nil
        var featured = false
        var id: String { (address ?? "") + "|" + name }
    }
    var recent: [Server] = []
    var saved: [Server] = []
    var featured: [Server] = []
}

struct BedrockJoinServerSheet: View {
    @EnvironmentObject private var model: LauncherModel
    @Environment(\.dismiss) private var dismiss
    @State private var address = ""
    @AppStorage("bedrockJoinRecent") private var recentStorage = ""
    @State private var servers: BedrockServers?

    private var recent: [String] { recentStorage.split(separator: "\n").map(String.init) }
    private var server: String? { JavaDirectConnectSheet.normalized(address) }

    var body: some View {
        VStack(alignment: .leading, spacing: 16) {
            Text("Join Server").font(.system(size: 18, weight: .bold))
            VStack(alignment: .leading, spacing: 6) {
                Text("Server address").font(.system(size: 11, weight: .semibold)).foregroundStyle(LauncherTheme.muted)
                TextField("play.example.net or 127.0.0.1:19132", text: $address)
                    .textFieldStyle(.roundedBorder).onSubmit(join)
                Text("Minecraft starts with " + (model.selectedBuild?.version ?? "the selected build") + " and joins the server once it's in. The port is 19132 unless you add one.")
                    .font(.system(size: 10)).foregroundStyle(LauncherTheme.muted).fixedSize(horizontal: false, vertical: true)
            }
            ScrollView {
                VStack(alignment: .leading, spacing: 14) {
                    section("Recent", servers?.recent.filter { $0.address != nil } ?? [])
                    section("Your servers", servers?.saved ?? [])
                    section("Featured", servers?.featured ?? [])
                    if servers == nil {
                        Text("Reading your servers…").font(.system(size: 11)).foregroundStyle(LauncherTheme.muted)
                    }
                }.frame(maxWidth: .infinity, alignment: .leading)
            }.frame(height: 300)
            HStack {
                Spacer()
                Button("Cancel") { dismiss() }.keyboardShortcut(.cancelAction)
                Button("Join", action: join).keyboardShortcut(.defaultAction).disabled(server == nil || !model.canOperate)
            }
        }
        .padding(22).frame(width: 480)
        .onAppear { if address.isEmpty { address = recent.first ?? "" } }
        .task { servers = try? await model.request(["bedrock-servers"], as: BedrockServers.self) }
    }

    @ViewBuilder private func section(_ title: String, _ list: [BedrockServers.Server]) -> some View {
        if !list.isEmpty {
            VStack(alignment: .leading, spacing: 6) {
                Text(title.uppercased()).font(.system(size: 9, weight: .heavy)).tracking(0.8).foregroundStyle(LauncherTheme.muted)
                ForEach(list) { server in row(server) }
            }
        }
    }

    private func row(_ entry: BedrockServers.Server) -> some View {
        HStack(spacing: 10) {
            Image(systemName: entry.featured ? "star.fill" : "server.rack").font(.system(size: 13))
                .foregroundStyle(entry.featured ? Color.yellow : LauncherTheme.muted).frame(width: 22)
            VStack(alignment: .leading, spacing: 2) {
                Text(entry.name).font(.system(size: 12, weight: .semibold)).lineLimit(1)
                HStack(spacing: 4) {
                    Text(entry.address ?? "")
                    if let played = entry.lastPlayed {
                        Text("·")
                        Text(Date(timeIntervalSince1970: TimeInterval(played)), format: .relative(presentation: .named))
                    }
                }.font(.system(size: 10)).foregroundStyle(LauncherTheme.muted).lineLimit(1)
            }
            Spacer(minLength: 8)
            Button("Join") { if let address = entry.address { join(address) } }
                .buttonStyle(MintButtonStyle()).disabled(entry.address == nil || !model.canOperate)
        }
        .padding(.horizontal, 10).padding(.vertical, 7)
        .background(LauncherTheme.surface, in: RoundedRectangle(cornerRadius: 10))
    }

    private func join() {
        guard let server else { return }
        join(server)
    }

    private func join(_ server: String) {
        guard model.canOperate else { return }
        recentStorage = ([server] + recent.filter { $0 != server }).prefix(5).joined(separator: "\n")
        model.join(server: server)
        dismiss()
    }
}
