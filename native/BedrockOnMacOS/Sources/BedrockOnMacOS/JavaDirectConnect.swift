import SwiftUI

/// Direct Connect, as Modrinth's and Prism's: type a server's address, pick an installation, and Join starts it and
/// joins the server once the game is in. Create Shortcut saves the same as a file to double-click (LauncherQuickLaunch).
/// Drawn as the launcher's own sheets are (ProfileVersionSheet): panels, fields and its buttons.
struct JavaDirectConnectSheet: View {
    @EnvironmentObject private var model: LauncherModel
    @ObservedObject private var java = JavaEditionModel.shared
    @Environment(\.dismiss) private var dismiss
    @State private var address = ""
    @State private var instanceID: String?
    @AppStorage("javaDirectConnectRecent") private var recentStorage = ""

    /// the instance to start with, else the selected one
    var instance: JavaInstance? = nil

    static func normalized(_ address: String) -> String? {
        let trimmed = address.trimmingCharacters(in: .whitespacesAndNewlines)
        guard !trimmed.isEmpty, !trimmed.contains(where: \.isWhitespace) else { return nil }
        return trimmed
    }

    private var recent: [String] { recentStorage.split(separator: "\n").map(String.init) }
    private var server: String? { Self.normalized(address) }
    private var chosen: JavaInstance? { java.instances.first { $0.id == instanceID } ?? java.selectedInstance }
    private var canJoin: Bool { server != nil && chosen != nil && !java.busy && !java.running }

    var body: some View {
        VStack(alignment: .leading, spacing: 22) {
            HStack(spacing: 14) {
                LauncherAssetImage(.minecraftBlock).frame(width: 42, height: 42)
                VStack(alignment: .leading, spacing: 6) {
                    Text("Direct Connect").font(.system(size: 21, weight: .bold)).tracking(-0.3)
                    LauncherNote("Minecraft: Java Edition starts and joins the server once it's in.")
                }
            }
            LauncherPanel(title: "SERVER") {
                LauncherField(placeholder: "play.example.net or 127.0.0.1:25565", text: $address).onSubmit(join)
                if !recent.isEmpty {
                    HStack(spacing: 6) {
                        Text("RECENT").font(.system(size: 7, weight: .heavy)).tracking(1).foregroundStyle(LauncherTheme.muted)
                        ForEach(recent, id: \.self) { item in
                            Button { address = item } label: {
                                Text(item).font(.system(size: 10, weight: .semibold)).lineLimit(1)
                                    .padding(.horizontal, 10).padding(.vertical, 5)
                                    .background(LauncherTheme.text.opacity(address == item ? 0.12 : 0.05), in: Capsule())
                            }.buttonStyle(.plain).launcherPointer()
                        }
                    }
                }
                LauncherMenu(title: "Installation", value: chosen.map { $0.name + " · " + $0.subtitle } ?? "No installation") {
                    ForEach(java.instances) { instance in
                        LauncherMenuOption(instance.name + " · " + instance.subtitle, selected: instance.id == chosen?.id) {
                            instanceID = instance.id
                        }
                    }
                }
                if java.running { LauncherNote("Minecraft is already running. Quit it to join another server.") }
            }
            LauncherDivider()
            HStack(spacing: 12) {
                Button("CANCEL") { dismiss() }.buttonStyle(LauncherButtonStyle()).keyboardShortcut(.cancelAction)
                Button("CREATE SHORTCUT") {
                    guard let server, let chosen else { return }
                    remember(server)
                    java.createShortcut(chosen, server: server)
                }.buttonStyle(LauncherButtonStyle()).disabled(server == nil || chosen == nil)
                    .help("Save a shortcut that starts this installation and joins this server")
                Spacer()
                Button("JOIN SERVER", action: join).buttonStyle(MintButtonStyle()).keyboardShortcut(.defaultAction)
                    .disabled(!canJoin)
            }
        }
        .padding(26).frame(width: 560)
        .background(LauncherTheme.surface)
        .foregroundStyle(LauncherTheme.text).tint(LauncherTheme.mint)
        .onAppear {
            instanceID = (instance ?? java.selectedInstance)?.id
            if address.isEmpty { address = recent.first ?? "" }
        }
    }

    private func join() {
        guard canJoin, let server, let chosen else { return }
        remember(server)
        java.attach(model)
        java.selectedInstanceID = chosen.id
        java.play(chosen, server: server)
        dismiss()
    }

    /// the last five addresses, newest first
    private func remember(_ server: String) {
        recentStorage = ([server] + recent.filter { $0 != server }).prefix(5).joined(separator: "\n")
    }
}
