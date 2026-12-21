import SwiftUI

/// The same mint ring used by the build downloader, shared by launch and setup.
struct LauncherProgressRing: View {
    var fraction: Double? = nil
    var symbol = "arrow.down"
    var tint = LauncherTheme.mint
    var size: CGFloat = 30
    @Environment(\.accessibilityReduceMotion) private var reduceMotion

    var body: some View {
        TimelineView(.animation(minimumInterval: 1 / 30, paused: reduceMotion || fraction != nil)) { context in
            let rotation = reduceMotion || fraction != nil ? 0 : context.date.timeIntervalSinceReferenceDate.truncatingRemainder(dividingBy: 1.4) / 1.4 * 360
            ZStack {
                Circle().stroke(tint.opacity(0.18), lineWidth: size < 24 ? 2 : 3)
                Circle().trim(from: 0, to: fraction ?? 0.23)
                    .stroke(tint, style: StrokeStyle(lineWidth: size < 24 ? 2 : 3, lineCap: .round))
                    .rotationEffect(.degrees(-90 + rotation))
                    .animation(reduceMotion ? nil : .easeOut(duration: 0.25), value: fraction)
                if !symbol.isEmpty {
                    Image(systemName: symbol).font(.system(size: size * 0.4, weight: .bold)).foregroundStyle(tint)
                }
            }.frame(width: size, height: size)
        }.accessibilityHidden(true)
    }
}

struct LauncherLoadingButton: View {
    let title: String
    var symbol = "gearshape"
    var body: some View {
        Button {} label: {
            HStack(spacing: 9) {
                LauncherProgressRing(symbol: symbol, tint: LauncherTheme.onAccent, size: 18)
                Text(title)
            }
        }.buttonStyle(MintButtonStyle()).disabled(true)
            .accessibilityLabel(title).accessibilityValue("In progress")
    }
}

/// Play while the player waits on a launch: red, and pressing it cancels the launch. large is the new look's big Play
/// button, the classic look's capsule otherwise; compact is the small one beside a download's progress.
struct LaunchCancelButton: View {
    var cancelling = false
    var status = ""
    var large = false
    var compact = false
    var fraction: Double? = nil
    let action: () -> Void

    var body: some View {
        Group {
            if large { button.buttonStyle(PlayButtonStyle(stop: true)) } else { button.buttonStyle(MintButtonStyle(stop: true)) }
        }
        .allowsHitTesting(!cancelling)
        .help(cancelling ? "Stopping the launch…" : "Cancel the launch" + (status.isEmpty ? "" : " (" + status + ")"))
        .accessibilityLabel(cancelling ? "Cancelling the launch" : "Cancel the launch")
        .accessibilityValue(status)
    }

    private var button: some View {
        Button(action: action) {
            if compact {
                Image(systemName: "xmark").font(.system(size: large ? 17 : 11, weight: .heavy))
                    .frame(width: large ? 46 : nil, height: large ? 52 : nil)
            } else {
                HStack(spacing: 10) {
                    LauncherProgressRing(fraction: fraction, symbol: "xmark", tint: .white, size: large ? 20 : 18)
                    Text(cancelling ? "CANCELLING" : "CANCEL")
                }.frame(width: large ? 236 : nil, height: large ? 52 : nil)
            }
        }
    }
}
