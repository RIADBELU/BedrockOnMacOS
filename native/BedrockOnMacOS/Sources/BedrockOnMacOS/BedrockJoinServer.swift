import SwiftUI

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

/// Join a server from Bedrock Edition's Play: type its address or pick one, and Minecraft starts and joins it once it's
/// in (Bedrock's minecraft://connect link, scripts/launcher_bedrock_connect.py). The port is 19132 when left out.
/// Drawn as the launcher's own sheets are (ProfileVersionSheet): panels, fields and its buttons.
struct BedrockJoinServerSheet: View {
    @EnvironmentObject private var model: LauncherModel
    @Environment(\.dismiss) private var dismiss
    @State private var address = ""
    @AppStorage("bedrockJoinRecent") private var recentStorage = ""
    @State private var servers: BedrockServers?

    private var recent: [String] { recentStorage.split(separator: "\n").map(String.init) }
    private var server: String? { JavaDirectConnectSheet.normalized(address) }

    var body: some View {
        VStack(alignment: .leading, spacing: 22) {
            HStack(spacing: 14) {
                LauncherAssetImage(.minecraftBlock).frame(width: 42, height: 42)
                VStack(alignment: .leading, spacing: 6) {
                    Text("Join Server").font(.system(size: 21, weight: .bold)).tracking(-0.3)
                    LauncherNote("Minecraft " + (model.selectedBuild?.version ?? "") + " starts and joins the server once it's in.")
                }
            }
            LauncherPanel(title: "SERVER ADDRESS", badge: "PORT 19132 UNLESS YOU ADD ONE") {
                LauncherField(placeholder: "play.example.net or 127.0.0.1:19132", text: $address).onSubmit(join)
            }
            ScrollView {
                VStack(alignment: .leading, spacing: 14) {
                    section("RECENT", servers?.recent.filter { $0.address != nil } ?? [])
                    section("YOUR SERVERS", servers?.saved ?? [])
                    section("FEATURED", servers?.featured ?? [])
                    if servers == nil { LauncherNote("Reading your servers…") }
                }
            }.scrollIndicators(.automatic).frame(height: 290)
            LauncherDivider()
            HStack(spacing: 12) {
                Button("CANCEL") { dismiss() }.buttonStyle(LauncherButtonStyle()).keyboardShortcut(.cancelAction)
                Spacer()
                Button("JOIN SERVER", action: join).buttonStyle(MintButtonStyle()).keyboardShortcut(.defaultAction)
                    .disabled(server == nil || !model.canOperate)
            }
        }
        .padding(26).frame(width: 560)
        .background(LauncherTheme.surface)
        .foregroundStyle(LauncherTheme.text).tint(LauncherTheme.mint)
        .onAppear { if address.isEmpty { address = recent.first ?? "" } }
        .task { servers = try? await model.request(["bedrock-servers"], as: BedrockServers.self) }
    }

    @ViewBuilder private func section(_ title: String, _ list: [BedrockServers.Server]) -> some View {
        if !list.isEmpty {
            LauncherPanel(title: title) {
                VStack(spacing: 0) {
                    ForEach(Array(list.enumerated()), id: \.element.id) { index, server in
                        row(server)
                        if index < list.count - 1 { LauncherDivider() }
                    }
                }
            }
        }
    }

    private func row(_ entry: BedrockServers.Server) -> some View {
        HStack(spacing: 12) {
            Image(systemName: entry.featured ? "star.fill" : "server.rack").font(.system(size: 12, weight: .semibold))
                .foregroundStyle(entry.featured ? LauncherTheme.mint : LauncherTheme.muted)
                .frame(width: 30, height: 30).background(LauncherTheme.text.opacity(0.05), in: RoundedRectangle(cornerRadius: LauncherLook.radius(9)))
            VStack(alignment: .leading, spacing: 3) {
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
            Button("JOIN") { if let address = entry.address { join(address) } }
                .buttonStyle(LauncherButtonStyle()).disabled(entry.address == nil || !model.canOperate)
                .accessibilityLabel("Join " + entry.name)
        }.padding(.vertical, 8)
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
