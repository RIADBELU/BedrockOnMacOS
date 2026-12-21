import SwiftUI

/// What each cache Settings can clear takes on disk (launcher_caches.py, cache-status)
struct CacheStatus: Decodable {
    struct Kind: Decodable { let kind: String; let bytes: Int64; let items: Int }
    let kinds: [Kind]
}

extension LauncherModel {
    func cacheStatus() async -> CacheStatus? { try? await request(["cache-status"], as: CacheStatus.self) }

    /// The backend refuses while a game runs, as the button does
    func clearCache(_ kind: String, title: String) {
        guard canOperate else { return }
        run(["cache-clear", "--kind", kind], label: "Clearing " + title.lowercased())
    }
}

/// General settings → App & storage: each cache's size, and a Clear for it.
struct StorageCachesView: View {
    @EnvironmentObject private var model: LauncherModel
    @State private var status: CacheStatus?
    @State private var pending: CacheKind?

    struct CacheKind: Identifiable {
        let id: String, title: String, note: String
    }
    private static let kinds = [
        CacheKind(id: "shaders", title: "Shader caches",
                  note: "Rebuilt on the next launch. The first minutes of play may stutter."),
        CacheKind(id: "downloads", title: "Unfinished downloads",
                  note: "Left by downloads that stopped part-way. Installed builds stay."),
        CacheKind(id: "launcher", title: "News and version list", note: "Downloaded again when needed."),
        CacheKind(id: "logs", title: "Old launch logs", note: "The newest launch’s log stays, for reporting a problem."),
        CacheKind(id: "treatment-backups", title: "Treatment cache backups",
                  note: "Copies the treatment cache workaround made. Minecraft downloads these caches again."),
    ]

    var body: some View {
        VStack(alignment: .leading, spacing: 14) {
            Text("Storage & caches").font(.system(size: 12, weight: .semibold))
            ForEach(Self.kinds) { kind in row(kind) }
            LauncherNote("Worlds, settings, sign-ins and installed builds are never cleared here. Close Minecraft first.")
        }
        // again after each operation, a Clear included
        .task(id: model.busy) { if !model.busy { status = await model.cacheStatus() } }
        .confirmationDialog("Clear " + (pending?.title.lowercased() ?? "") + "?",
                            isPresented: Binding(get: { pending != nil }, set: { if !$0 { pending = nil } })) {
            Button("Clear", role: .destructive) {
                if let pending { model.clearCache(pending.id, title: pending.title) }
                pending = nil
            }
            Button("Cancel", role: .cancel) { pending = nil }
        } message: {
            Text(pending?.note ?? "")
        }
    }

    private func row(_ kind: CacheKind) -> some View {
        let entry = status?.kinds.first { $0.kind == kind.id }
        return HStack(alignment: .center, spacing: 12) {
            VStack(alignment: .leading, spacing: 3) {
                Text(kind.title).font(.system(size: 11, weight: .semibold))
                LauncherNote(kind.note)
            }.frame(maxWidth: .infinity, alignment: .leading)
            Text(entry.map { $0.items == 0 ? "Empty" : ByteCountFormatter.string(fromByteCount: $0.bytes, countStyle: .file) } ?? "…")
                .font(.system(size: 10, design: .monospaced)).foregroundStyle(LauncherTheme.muted).fixedSize()
            Button("Clear") { pending = kind }
                .disabled(!model.canOperate || (entry?.items ?? 0) == 0)
                .help(model.lockReason ?? "Clear " + kind.title.lowercased())
                .accessibilityLabel("Clear " + kind.title.lowercased())
        }
    }
}
