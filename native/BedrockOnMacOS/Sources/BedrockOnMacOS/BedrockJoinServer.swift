import SwiftUI

/// Join a server from Bedrock Edition's Play: type its address, and Play starts Minecraft and joins it once it's in
/// (Bedrock's minecraft://connect link, scripts/launcher_bedrock_connect.py). The port is 19132 when left out.
struct BedrockJoinServerSheet: View {
    @EnvironmentObject private var model: LauncherModel
    @Environment(\.dismiss) private var dismiss
    @State private var address = ""
    @AppStorage("bedrockJoinRecent") private var recentStorage = ""

    private var recent: [String] { recentStorage.split(separator: "\n").map(String.init) }
    private var server: String? { JavaDirectConnectSheet.normalized(address) }

    var body: some View {
        VStack(alignment: .leading, spacing: 16) {
            Text("Join Server").font(.system(size: 18, weight: .bold))
            VStack(alignment: .leading, spacing: 6) {
                Text("Server address").font(.system(size: 11, weight: .semibold)).foregroundStyle(LauncherTheme.muted)
                TextField("play.example.net or 127.0.0.1:19132", text: $address)
                    .textFieldStyle(.roundedBorder).onSubmit(join)
                if !recent.isEmpty {
                    HStack(spacing: 6) {
                        Text("Recent:").font(.system(size: 10)).foregroundStyle(LauncherTheme.muted)
                        ForEach(recent, id: \.self) { item in
                            Button(item) { address = item }.buttonStyle(.link).font(.system(size: 10)).lineLimit(1)
                        }
                    }
                }
                Text("Minecraft starts with " + (model.selectedBuild?.version ?? "the selected build") + " and joins the server once it's in. The port is 19132 unless you add one.")
                    .font(.system(size: 10)).foregroundStyle(LauncherTheme.muted).fixedSize(horizontal: false, vertical: true)
            }
            HStack {
                Spacer()
                Button("Cancel") { dismiss() }.keyboardShortcut(.cancelAction)
                Button("Join", action: join).keyboardShortcut(.defaultAction).disabled(server == nil || !model.canOperate)
            }
        }
        .padding(22).frame(width: 440)
        .onAppear { if address.isEmpty { address = recent.first ?? "" } }
    }

    private func join() {
        guard let server, model.canOperate else { return }
        recentStorage = ([server] + recent.filter { $0 != server }).prefix(5).joined(separator: "\n")
        model.join(server: server)
        dismiss()
    }
}
