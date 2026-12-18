import SwiftUI

/// Direct Connect, as Modrinth's and Prism's: type a server's address, pick an installation, and Join starts it and
/// joins the server once the game is in. Create Shortcut saves the same as a file to double-click (LauncherQuickLaunch).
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
        VStack(alignment: .leading, spacing: 16) {
            Text("Direct Connect").font(.system(size: 18, weight: .bold))
            VStack(alignment: .leading, spacing: 6) {
                Text("Server address").font(.system(size: 11, weight: .semibold)).foregroundStyle(LauncherTheme.muted)
                TextField("play.example.net or 127.0.0.1:25565", text: $address)
                    .textFieldStyle(.roundedBorder).onSubmit(join)
                if !recent.isEmpty {
                    HStack(spacing: 6) {
                        Text("Recent:").font(.system(size: 10)).foregroundStyle(LauncherTheme.muted)
                        ForEach(recent, id: \.self) { item in
                            Button(item) { address = item }.buttonStyle(.link).font(.system(size: 10)).lineLimit(1)
                        }
                    }
                }
            }
            VStack(alignment: .leading, spacing: 6) {
                Text("Installation").font(.system(size: 11, weight: .semibold)).foregroundStyle(LauncherTheme.muted)
                Picker("Installation", selection: Binding(get: { chosen?.id }, set: { instanceID = $0 })) {
                    ForEach(java.instances) { instance in
                        Text(instance.name + " · " + instance.subtitle).tag(Optional(instance.id))
                    }
                }.labelsHidden()
            }
            if java.running {
                Text("Minecraft is already running. Quit it to join another server.")
                    .font(.system(size: 11)).foregroundStyle(LauncherTheme.muted)
            }
            HStack {
                Button("Create Shortcut…") {
                    guard let server, let chosen else { return }
                    remember(server)
                    java.createShortcut(chosen, server: server)
                }.disabled(server == nil || chosen == nil)
                    .help("Save a shortcut that starts this installation and joins this server")
                Spacer()
                Button("Cancel") { dismiss() }.keyboardShortcut(.cancelAction)
                Button("Join", action: join).keyboardShortcut(.defaultAction).disabled(!canJoin)
            }
        }
        .padding(22).frame(width: 460)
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
