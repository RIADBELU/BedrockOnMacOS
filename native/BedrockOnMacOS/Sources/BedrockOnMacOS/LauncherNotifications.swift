import AppKit
import SwiftUI

struct LauncherNotification: Codable, Identifiable {
    let id: String
    let kind: String
    let title: String
    let message: String
    let createdAt: Double
    let expiresAt: Double?
    let count: Int?
    var read = false

    var expired: Bool { expiresAt.map { $0 <= Date().timeIntervalSince1970 } ?? false }
    var symbol: String { kind == "gameInvite" ? "gamecontroller" : "person.badge.plus" }
}

extension LauncherNotification {
    init(from decoder: Decoder) throws {
        let values = try decoder.container(keyedBy: CodingKeys.self)
        id = try values.decode(String.self, forKey: .id)
        kind = try values.decode(String.self, forKey: .kind)
        title = try values.decode(String.self, forKey: .title)
        message = try values.decode(String.self, forKey: .message)
        createdAt = try values.decode(Double.self, forKey: .createdAt)
        expiresAt = try values.decodeIfPresent(Double.self, forKey: .expiresAt)
        count = try values.decodeIfPresent(Int.self, forKey: .count)
        read = try values.decodeIfPresent(Bool.self, forKey: .read) ?? false
    }
}

private struct SocialEvent: Decodable {
    let accountID: String
    let type: String
    let state: String?
    let message: String?
    let notification: LauncherNotification?
}

// Separate from launcher operations so notifications continue during gameplay,
// downloads and navigation. Credentials stay inside the Python worker.
@MainActor
final class NotificationInbox: ObservableObject {
    @Published private(set) var items: [LauncherNotification] = []
    @Published private(set) var state = "offline"
    @Published private(set) var message = "Select a signed-in Xbox account to receive notifications."
    private var storageKey: String?
    private var generation = UUID()
    private var dismissedInvites: [String] = []
    private var friendRequestCount: Int?
    private let defaults: UserDefaults

    init(defaults: UserDefaults = .standard) { self.defaults = defaults }

    var unreadCount: Int { items.filter { !$0.read && !$0.expired }.count }

    private func save() {
        guard let storageKey, let data = try? JSONEncoder().encode(items) else { return }
        defaults.set(data, forKey: storageKey)
        defaults.set(dismissedInvites, forKey: storageKey + ":dismissed")
        defaults.set(friendRequestCount, forKey: storageKey + ":requestCount")
    }

    func selectAccount(_ account: String?, workspace: String) {
        generation = UUID()
        storageKey = account.map { "notificationInbox:" + workspace + ":" + $0 }
        items = storageKey.flatMap { defaults.data(forKey: $0) }
            .flatMap { try? JSONDecoder().decode([LauncherNotification].self, from: $0) } ?? []
        items = Array(items.prefix(100))
        dismissedInvites = storageKey.flatMap { defaults.stringArray(forKey: $0 + ":dismissed") } ?? []
        friendRequestCount = storageKey.flatMap { defaults.object(forKey: $0 + ":requestCount") as? Int }
        state = account == nil ? "offline" : "connecting"
        message = account == nil ? "Select a signed-in Xbox account to receive notifications." : "Connecting to Xbox notifications…"
    }

    func markRead(_ id: String) {
        guard let index = items.firstIndex(where: { $0.id == id }) else { return }
        items[index].read = true
        save()
    }

    func markAllRead() {
        for index in items.indices { items[index].read = true }
        save()
    }

    func dismiss(_ id: String) {
        if items.contains(where: { $0.id == id && $0.kind == "gameInvite" }) {
            dismissedInvites = Array((dismissedInvites + [id]).suffix(256))
        }
        items.removeAll { $0.id == id }
        save()
    }

    func unavailable(_ text: String) { state = "unavailable"; message = text }

    private func receive(_ event: SocialEvent) {
        if event.type == "status" {
            state = event.state ?? "unavailable"
            message = event.message ?? "Xbox notifications are unavailable."
        }
        guard event.type == "notification", var item = event.notification else { return }
        if item.kind == "friendRequest" {
            guard item.count != friendRequestCount else { return }
            friendRequestCount = item.count
            if item.count == 0 { dismiss(item.id); return }
        }
        guard !dismissedInvites.contains(item.id) else { return }
        if let existing = items.first(where: { $0.id == item.id }) {
            guard item.kind == "friendRequest", item.count != existing.count else { return }
            item.read = (item.count ?? 0) > (existing.count ?? 0) ? false : existing.read
            items.removeAll { $0.id == item.id }
        }
        guard !item.expired else { return }
        items.insert(item, at: 0)
        items = Array(items.prefix(100))
        save()
    }

    func watch(_ process: Process, account: String, friendsChanged: @escaping @MainActor () -> Void) async {
        let session = generation
        let pipe = Pipe()
        process.standardOutput = pipe
        // Backend errors may contain service details; they never enter Activity.
        process.standardError = FileHandle.nullDevice
        do { try process.run() }
        catch { unavailable("Xbox notifications could not start. Check the launcher setup."); return }
        await withTaskCancellationHandler {
            if Task.isCancelled, process.isRunning { process.terminate() }
            await Task.detached(priority: .utility) {
                var buffer = Data()
                while true {
                    let chunk = pipe.fileHandleForReading.availableData
                    if chunk.isEmpty { break }
                    buffer.append(chunk)
                    while let newline = buffer.firstIndex(of: 10) {
                        let line = Data(buffer[..<newline])
                        buffer.removeSubrange(...newline)
                        guard line.count <= 65536, let event = try? JSONDecoder().decode(SocialEvent.self, from: line),
                              event.accountID == account else { continue }
                        await MainActor.run {
                            guard self.generation == session else { return }
                            self.receive(event)
                            if event.type == "friendsChanged" { friendsChanged() }
                        }
                    }
                    if buffer.count > 65536 { buffer.removeAll() }
                }
                process.waitUntilExit()
            }.value
        } onCancel: {
            if process.isRunning { process.terminate() }
        }
        if generation == session, !Task.isCancelled, state != "unavailable" {
            unavailable("Xbox notifications disconnected. Restart Blockintosh to reconnect.")
        }
    }
}

struct AccountNotificationButton: View {
    @EnvironmentObject private var model: LauncherModel
    @ObservedObject var inbox: NotificationInbox
    @ObservedObject private var updater = LauncherUpdater.shared
    let manageAccounts: () -> Void
    @State private var showingInbox = false
    /// The version whose update the player has already seen in the panel: the bell rings until then.
    @State private var seenUpdate: String?

    /// An update counts as one more unread notification.
    private var badgeCount: Int { inbox.unreadCount + (updater.availableVersion == nil ? 0 : 1) }

    var body: some View {
        Button {
            showingInbox.toggle()
            if showingInbox { seenUpdate = updater.availableVersion }
        } label: {
            // A bell, not the player's picture: the account is already shown at the top of the sidebar.
            NotificationBell(size: 44, ringing: updater.availableVersion != nil && updater.availableVersion != seenUpdate)
                .overlay(alignment: .bottomTrailing) {
                    TimelineView(.periodic(from: .now, by: 30)) { _ in
                        if badgeCount > 0 {
                            Text(badgeCount > 99 ? "99+" : String(badgeCount))
                                .font(.system(size: 8, weight: .heavy)).monospacedDigit()
                                .foregroundStyle(LauncherTheme.onAccent).padding(.horizontal, 4).frame(minWidth: 16, minHeight: 16)
                                .background(LauncherTheme.mint, in: RoundedRectangle(cornerRadius: LauncherLook.radius(LauncherLook.capsule, 3)))
                                .overlay(RoundedRectangle(cornerRadius: LauncherLook.radius(LauncherLook.capsule, 3)).stroke(LauncherTheme.frame, lineWidth: 2))
                                .offset(x: 1, y: 1)
                        }
                    }.allowsHitTesting(false)
                }
        }.buttonStyle(RailButtonStyle())
            .help(updater.availableVersion.map { "Blockintosh " + $0 + " is available" } ?? "Notifications · " + model.effectiveAccountName)
            .accessibilityLabel("Notifications, \(inbox.unreadCount) unread" + (updater.availableVersion == nil ? "" : ", update available"))
            .popover(isPresented: $showingInbox, arrowEdge: .leading) {
                NotificationPopover(inbox: inbox, accountName: model.effectiveAccountName, manageAccounts: {
                    showingInbox = false
                    manageAccounts()
                }, update: {
                    showingInbox = false
                    updater.check()
                }).environmentObject(model)
            }
    }
}

/// The notifications button's face: the new look's 8-bit bell, or an SF Symbol bell in the classic look.
private struct NotificationBell: View {
    let size: CGFloat
    /// An update is out and the player hasn't opened the panel yet: the bell swings as if rung.
    var ringing = false
    @Environment(\.accessibilityReduceMotion) private var reduceMotion
    /// False while another app is in front: the bell stops swinging, and stops redrawing at 30 FPS during a game
    @Environment(\.appearsActive) private var appearsActive

    var body: some View {
        ZStack {
            Circle().fill(LauncherTheme.frame)
            if ringing && !reduceMotion {
                TimelineView(.animation(minimumInterval: 1.0 / 30, paused: !appearsActive)) { timeline in
                    bell.rotationEffect(.degrees(Self.swing(at: timeline.date.timeIntervalSinceReferenceDate)), anchor: .top)
                }
            } else {
                bell
            }
        }
        .foregroundStyle(ringing ? LauncherTheme.mint : Color.white.opacity(0.9))
        .frame(width: size, height: size)
        .accessibilityHidden(true)
    }

    @ViewBuilder private var bell: some View {
        if !LauncherLook.classic, let bell = LauncherImages.asset(.notificationBell) {
            // 2 points per pixel keeps the 9×9 bell sharp
            Image(nsImage: bell).renderingMode(.template).interpolation(.none).resizable()
                .frame(width: 18, height: 18)
        } else {
            Image(systemName: "bell.fill").font(.system(size: size * 0.36, weight: .semibold))
        }
    }

    /// The bell's angle, in degrees: every three seconds it is struck and swings from its top, five times a
    /// second, dying away over a second and a quarter; then it hangs still.
    static func swing(at time: TimeInterval) -> Double {
        let phase = time.truncatingRemainder(dividingBy: 3)
        guard phase < 1.25 else { return 0 }
        let fade = 1 - phase / 1.25
        return 22 * fade * fade * sin(phase * 2 * .pi * 5)
    }
}

private struct NotificationPopover: View {
    @EnvironmentObject private var model: LauncherModel
    @ObservedObject var inbox: NotificationInbox
    @ObservedObject private var updater = LauncherUpdater.shared
    let accountName: String
    let manageAccounts: () -> Void
    /// Closes the panel and starts the update, whose notes and progress the launcher shows in its update sheet.
    let update: () -> Void

    var body: some View {
        VStack(alignment: .leading, spacing: 16) {
            HStack(spacing: 10) {
                VStack(alignment: .leading, spacing: 5) {
                    Text("NOTIFICATIONS").font(.system(size: 12, weight: .heavy)).tracking(1)
                    Text(accountName).font(.system(size: 11)).foregroundStyle(LauncherTheme.muted)
                }
                Spacer()
                if inbox.unreadCount > 0 {
                    Button("Mark all read", action: inbox.markAllRead).font(.system(size: 10, weight: .semibold))
                        .buttonStyle(.plain).foregroundStyle(LauncherTheme.mint)
                }
            }
            if let version = updater.availableVersion { updateRow(version) }
            TimelineView(.periodic(from: .now, by: 30)) { _ in
                if inbox.items.isEmpty && updater.availableVersion != nil {
                    // the update is the notification: no "nothing yet" beneath it
                    EmptyView()
                } else if inbox.items.isEmpty {
                    VStack(spacing: 10) {
                        Image(systemName: "bell").font(.system(size: 25, weight: .light)).foregroundStyle(LauncherTheme.mint)
                        Text(inbox.state == "offline" ? "Sign in to stay connected" : "No notifications yet")
                            .font(.system(size: 13, weight: .bold))
                        Text("Game invites and friend request updates will appear here.")
                            .font(.system(size: 11)).foregroundStyle(LauncherTheme.muted).multilineTextAlignment(.center)
                    }.padding(.vertical, 30).frame(maxWidth: .infinity)
                } else {
                    ScrollView {
                        LazyVStack(spacing: 8) {
                            ForEach(inbox.items) { item in notificationRow(item) }
                        }
                    }.scrollIndicators(.hidden).frame(maxHeight: 300)
                }
            }
            HStack(alignment: .top, spacing: 8) {
                Image(systemName: inbox.state == "connected" ? "bolt.horizontal.circle" : "info.circle")
                    .foregroundStyle(inbox.state == "connected" ? LauncherTheme.mint : LauncherTheme.muted)
                Text(inbox.message).font(.system(size: 10)).foregroundStyle(LauncherTheme.muted)
                    .fixedSize(horizontal: false, vertical: true)
            }
            Text("Live updates while Blockintosh is open. Join games from Minecraft’s Friends tab; review friend requests in the Xbox app.")
                .font(.system(size: 9)).foregroundStyle(LauncherTheme.muted).fixedSize(horizontal: false, vertical: true)
            Rectangle().fill(LauncherTheme.text.opacity(0.08)).frame(height: 1)
            Button(action: manageAccounts) {
                Label("Manage accounts", systemImage: "person.crop.circle").frame(maxWidth: .infinity)
            }
        }.padding(20).frame(width: 360)
            .background(LauncherTheme.frame).tint(LauncherTheme.mint)
    }

    /// A new Blockintosh is out: what it is, and the button that updates to it.
    private func updateRow(_ version: String) -> some View {
        HStack(alignment: .center, spacing: 10) {
            Image(systemName: "arrow.down.circle.fill").font(.system(size: 15)).foregroundStyle(LauncherTheme.mint)
                .frame(width: 28, height: 28).background(LauncherTheme.mint.opacity(0.08), in: RoundedRectangle(cornerRadius: LauncherLook.radius(8, 4)))
            VStack(alignment: .leading, spacing: 5) {
                Text("Blockintosh " + version + " is available").font(.system(size: 11, weight: .bold)).foregroundStyle(LauncherTheme.text)
                Text("You have " + LauncherRelease.label + ". Updating restarts Blockintosh.")
                    .font(.system(size: 10)).foregroundStyle(LauncherTheme.muted).fixedSize(horizontal: false, vertical: true)
            }
            Spacer(minLength: 6)
            Button("Update", action: update).buttonStyle(MintButtonStyle())
                .disabled(!updater.canCheck || model.busy)
                .help(model.busy ? "Wait for the current task to finish" : "See what's new and install it")
        }.padding(12).background(LauncherTheme.surface, in: RoundedRectangle(cornerRadius: LauncherLook.radius(13, 4)))
            .overlay(RoundedRectangle(cornerRadius: LauncherLook.radius(13, 4)).strokeBorder(LauncherTheme.mint.opacity(0.45)))
            .accessibilityElement(children: .contain)
    }

    private func notificationRow(_ item: LauncherNotification) -> some View {
        HStack(alignment: .top, spacing: 10) {
            Image(systemName: item.symbol).font(.system(size: 15)).foregroundStyle(LauncherTheme.mint)
                .frame(width: 28, height: 28).background(LauncherTheme.mint.opacity(0.08), in: RoundedRectangle(cornerRadius: LauncherLook.radius(8, 4)))
            VStack(alignment: .leading, spacing: 5) {
                HStack(spacing: 6) {
                    Text(item.title).font(.system(size: 11, weight: .bold)).foregroundStyle(LauncherTheme.text)
                    if !item.read && !item.expired { Circle().fill(LauncherTheme.mint).frame(width: 5, height: 5) }
                }
                Text(item.message).font(.system(size: 10)).foregroundStyle(LauncherTheme.muted)
                    .fixedSize(horizontal: false, vertical: true)
                HStack {
                    Text(item.expired ? "Invite expired" : Date(timeIntervalSince1970: item.createdAt).formatted(date: .abbreviated, time: .shortened))
                        .font(.system(size: 8)).foregroundStyle(LauncherTheme.muted)
                    Spacer()
                    if !item.read {
                        Button("Mark read") { inbox.markRead(item.id) }.font(.system(size: 9, weight: .semibold))
                            .buttonStyle(.plain).foregroundStyle(LauncherTheme.mint)
                    }
                }
            }
            Button { inbox.dismiss(item.id) } label: {
                Image(systemName: "xmark").font(.system(size: 9)).foregroundStyle(LauncherTheme.muted).padding(3)
            }.buttonStyle(.plain).help("Dismiss notification").accessibilityLabel("Dismiss " + item.title)
        }.padding(12).background(LauncherTheme.surface, in: RoundedRectangle(cornerRadius: LauncherLook.radius(13, 4)))
            .opacity(item.expired ? 0.6 : 1)
    }
}
