import SwiftUI

/// Activity's output, kept apart from LauncherModel so only the Activity page redraws for it. A launch writes many
/// small pieces a second: they are gathered and shown at most four times a second, and the length is counted as text
/// arrives rather than over the whole log on every append.
@MainActor
final class LauncherActivityLog: ObservableObject {
    static let limit = 120_000, kept = 100_000
    /// What Activity shows
    @Published private(set) var shown = ""
    private var pending = ""
    private var count = 0
    private var flushScheduled = false

    /// Everything so far, with what isn't shown yet
    var text: String { pending.isEmpty ? shown : shown + pending }

    func append(_ text: String) {
        guard !text.isEmpty else { return }
        pending += text
        guard !flushScheduled else { return }
        flushScheduled = true
        Task { @MainActor [weak self] in
            try? await Task.sleep(for: .milliseconds(250))
            self?.flush()
        }
    }

    func replace(_ text: String) {
        pending = ""
        count = text.count
        shown = text
        trim()
    }

    private func flush() {
        flushScheduled = false
        guard !pending.isEmpty else { return }
        count += pending.count
        shown += pending
        pending = ""
        trim()
    }

    private func trim() {
        guard count > Self.limit else { return }
        shown = String(shown.suffix(Self.kept))
        count = Self.kept
    }
}

/// Activity's live output: the only view that watches the log.
struct ActivityLogText: View {
    @ObservedObject var log: LauncherActivityLog
    var body: some View {
        Text(log.shown.isEmpty ? "Ready when you are.\nLauncher output will appear here." : log.shown)
    }
}
