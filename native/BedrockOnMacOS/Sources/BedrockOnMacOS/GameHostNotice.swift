import AppKit
import SwiftUI

/// Tells the player when the game left its host app.
///
/// libBlockintoshMetal prints `BOM_GAME_HOST_LEFT pid=… executable=… host=…` (native/game_overlay.m) when Wine
/// replaced the game host with another loader in the same process, as Blockintosh Wine 9.0's Rosetta AVX re-exec
/// did. The game keeps running, but macOS shows it under that loader's name ("wine"), without Game Mode, the launch
/// overlay or the quit shortcuts, and nothing else says why. The line stays in the activity log for reports; this
/// shows a click-through card over the game once per game process.
@MainActor
final class GameHostNotice {
    static let shared = GameHostNotice()
    static let marker = "BOM_GAME_HOST_LEFT "
    private var tail = ""
    private var reported: Set<String> = []
    private var panel: NSPanel?

    /// Looks for the marker in launch output, which arrives in chunks that can split a line.
    func consume(_ chunk: String) {
        let text = tail + chunk
        tail = text.split(separator: "\n", omittingEmptySubsequences: false).last.map(String.init) ?? ""
        guard text.contains(Self.marker) else { return }
        for line in text.split(separator: "\n", omittingEmptySubsequences: false).dropLast()
        where line.hasPrefix(Self.marker) {
            let fields = Self.fields(line.dropFirst(Self.marker.count))
            let pid = fields["pid"] ?? ""
            guard reported.insert(pid).inserted else { continue }
            let name = fields["executable"].map { URL(fileURLWithPath: $0).lastPathComponent } ?? "another program"
            show(replacement: name)
        }
    }

    /// `pid=… executable=… host=…`, whose paths may contain spaces: each value runs until the next known key.
    static func fields(_ text: Substring) -> [String: String] {
        var values: [String: String] = [:]
        var rest = String(text)
        for (key, next) in [("pid=", " executable="), ("executable=", " host="), ("host=", nil)] {
            guard rest.hasPrefix(key) else { break }
            rest.removeFirst(key.count)
            if let next, let end = rest.range(of: next) {
                values[String(key.dropLast())] = String(rest[..<end.lowerBound])
                rest = String(rest[end.lowerBound...].dropFirst())
            } else {
                values[String(key.dropLast())] = rest.trimmingCharacters(in: .whitespacesAndNewlines)
            }
        }
        return values
    }

    private func show(replacement: String) {
        panel?.orderOut(nil)
        let size = NSSize(width: 460, height: 104)
        let mouse = NSEvent.mouseLocation
        guard let screen = NSScreen.screens.first(where: { NSMouseInRect(mouse, $0.frame, false) }) ?? NSScreen.main
        else { return }
        let area = screen.frame
        let shown = NSRect(x: round(area.midX - size.width / 2), y: area.maxY - size.height - 56,
                           width: size.width, height: size.height)
        let panel = NSPanel(contentRect: shown, styleMask: [.borderless, .nonactivatingPanel],
                            backing: .buffered, defer: false)
        panel.level = .screenSaver
        panel.isOpaque = false
        panel.backgroundColor = .clear
        panel.hasShadow = true
        panel.ignoresMouseEvents = true
        panel.hidesOnDeactivate = false
        panel.isReleasedWhenClosed = false
        panel.collectionBehavior = [.canJoinAllSpaces, .fullScreenAuxiliary, .stationary, .ignoresCycle]
        panel.contentView = NSHostingView(rootView: GameHostNoticeCard(replacement: replacement))
        panel.alphaValue = 0
        panel.orderFrontRegardless()
        self.panel = panel
        NSAnimationContext.runAnimationGroup { context in
            context.duration = 0.3
            panel.animator().alphaValue = 1
        }
        Task { @MainActor [weak self] in
            try? await Task.sleep(for: .seconds(10))
            NSAnimationContext.runAnimationGroup({ context in
                context.duration = 0.4
                panel.animator().alphaValue = 0
            }, completionHandler: {
                Task { @MainActor in
                    panel.orderOut(nil)
                    if self?.panel === panel { self?.panel = nil }
                }
            })
        }
    }
}

private struct GameHostNoticeCard: View {
    let replacement: String

    var body: some View {
        HStack(alignment: .top, spacing: 14) {
            ZStack {
                Color.orange.opacity(0.85)
                Image(systemName: "exclamationmark.triangle.fill").font(.system(size: 22)).foregroundStyle(.white)
            }
            .frame(width: 48, height: 48)
            .clipShape(RoundedRectangle(cornerRadius: 10, style: .continuous))
            VStack(alignment: .leading, spacing: 4) {
                Text("Game Mode host lost")
                    .font(.system(size: 15, weight: .semibold))
                    .foregroundStyle(.white)
                Text("Wine is running the game as “\(replacement)” instead of its own app, so Game Mode, the launch overlay and the quit shortcuts won’t work this session. Please report this with the launch log.")
                    .font(.system(size: 11.5))
                    .foregroundStyle(.white.opacity(0.8))
                    .fixedSize(horizontal: false, vertical: true)
            }
            Spacer(minLength: 0)
        }
        .padding(16)
        .frame(maxWidth: .infinity, maxHeight: .infinity, alignment: .topLeading)
        .background(RoundedRectangle(cornerRadius: 18, style: .continuous).fill(.ultraThinMaterial))
        .background(RoundedRectangle(cornerRadius: 18, style: .continuous).fill(Color.black.opacity(0.35)))
        .environment(\.colorScheme, .dark)
    }
}
