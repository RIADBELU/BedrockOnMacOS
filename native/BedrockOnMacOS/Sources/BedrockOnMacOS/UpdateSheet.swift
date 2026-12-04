import Sparkle
import SwiftUI

/// The launcher's own presentation of Sparkle's update flow.
struct UpdateSheet: View {
    @ObservedObject var updater: LauncherUpdater

    var body: some View {
        VStack(alignment: .leading, spacing: 0) {
            header
            content
            footer
        }
        .frame(width: 560)
        .background(LauncherTheme.surface)

        .tint(LauncherTheme.mint)
    }

    private var header: some View {
        HStack(alignment: .top, spacing: 16) {
            BedrockMark().frame(width: 42, height: 42)
            VStack(alignment: .leading, spacing: 6) {
                Text(title).font(.system(size: 17, weight: .bold)).tracking(-0.3)
                    .fixedSize(horizontal: false, vertical: true)
                if let subtitle { LauncherNote(subtitle) }
            }
            Spacer(minLength: 0)
        }.padding(26).padding(.bottom, 4)
    }

    @ViewBuilder private var content: some View {
        switch updater.stage {
        case let .found(item, _, _):
            notes(for: item)
        case let .downloading(received, expected, _):
            progress(value: expected > 0 ? Double(received) / Double(expected) : nil,
                     detail: expected > 0 ? received.formatted(.byteCount(style: .file)) + " of " + expected.formatted(.byteCount(style: .file)) : nil)
        case let .extracting(value):
            progress(value: value, detail: nil)
        case .checking:
            progress(value: nil, detail: nil)
        case .idle, .readyToInstall, .message:
            EmptyView()
        }
    }

    private func notes(for item: SUAppcastItem) -> some View {
        ScrollView {
            VStack(alignment: .leading, spacing: 15) {
                if let article = updater.notes {
                    ForEach(Array(article.blocks.enumerated()), id: \.offset) { _, block in
                        HStack(alignment: .top, spacing: 10) {
                            if block.kind == "bullet" { Text("•").foregroundStyle(LauncherTheme.mint) }
                            Text(block.text)
                                .font(.system(size: block.kind == "heading" ? 15 : 12, weight: block.kind == "heading" ? .bold : .regular))
                                .foregroundStyle(block.kind == "heading" ? LauncherTheme.text : LauncherTheme.text.opacity(0.84))
                                .lineSpacing(5).fixedSize(horizontal: false, vertical: true)
                        }.padding(.top, block.kind == "heading" ? 8 : 0)
                    }
                } else {
                    LauncherNote("Release notes for " + (item.displayVersionString) + " are not available.")
                }
            }.frame(maxWidth: .infinity, alignment: .leading).padding(20).textSelection(.enabled)
        }.scrollIndicators(.automatic)
            .frame(maxHeight: 280)
            .background(LauncherTheme.frame.opacity(0.45), in: RoundedRectangle(cornerRadius: LauncherLook.radius(18, 4)))
            .overlay(RoundedRectangle(cornerRadius: LauncherLook.radius(18, 4)).strokeBorder(LauncherTheme.border))
            .padding(.horizontal, 26)
    }

    private func progress(value: Double?, detail: String?) -> some View {
        VStack(alignment: .leading, spacing: 8) {
            if let value { ProgressView(value: min(max(value, 0), 1)) } else { ProgressView().controlSize(.small) }
            if let detail { LauncherNote(detail) }
        }.frame(maxWidth: .infinity, alignment: .leading).padding(.horizontal, 26)
    }

    private var footer: some View {
        HStack(spacing: 12) {
            if case let .found(item, _, reply) = updater.stage {
                Button("SKIP THIS VERSION") { reply(.skip) }
                    .buttonStyle(LauncherButtonStyle())
                    .help("Stop offering " + item.displayVersionString)
            }
            Spacer(minLength: 0)
            ForEach(Array(actions.enumerated()), id: \.offset) { _, action in
                if action.primary {
                    Button(action.title, action: action.perform).buttonStyle(MintButtonStyle())
                } else {
                    Button(action.title, action: action.perform).buttonStyle(LauncherButtonStyle())
                }
            }
        }.padding(26)
    }

    private struct Action {
        let title: String
        var primary = false
        let perform: () -> Void
    }

    private var actions: [Action] {
        switch updater.stage {
        case let .found(_, _, reply):
            return [Action(title: "REMIND ME LATER") { reply(.dismiss) },
             Action(title: "INSTALL UPDATE", primary: true) { reply(.install) }]
        case let .checking(cancel):
            return [Action(title: "CANCEL", perform: cancel)]
        case let .downloading(_, _, cancel):
            return [Action(title: "CANCEL", perform: cancel)]
        case let .readyToInstall(reply):
            return [Action(title: "LATER") { reply(.dismiss) },
             Action(title: "RELAUNCH NOW", primary: true) { updater.installAndRelaunch(reply: reply) }]
        case let .message(_, _, acknowledge):
            return [Action(title: "OK", primary: true, perform: acknowledge)]
        case .extracting, .idle:
            return [Action]()
        }
    }

    private var title: String {
        switch updater.stage {
        case .checking: return "Looking for a newer version…"
        case let .found(item, _, _): return "Blockintosh " + item.displayVersionString + " is available"
        case .downloading: return "Downloading the update"
        case .extracting: return "Unpacking the update"
        case .readyToInstall: return "The update is ready"
        case let .message(title, _, _): return title
        case .idle: return ""
        }
    }

    private var subtitle: String? {
        switch updater.stage {
        case let .found(item, _, _):
            return "Build " + item.versionString + ". You have " + LauncherRelease.version + " build " + LauncherRelease.build + "."
        case .readyToInstall: return "Blockintosh quits and relaunches to finish."
        case let .message(_, detail, _): return detail
        case .checking, .downloading, .extracting, .idle: return String?.none
        }
    }
}
