import AppKit
import SwiftUI

/// Blockintosh's partner for Minecraft server hosting, Voltra.gg: the one link and wording both looks use. The
/// Minecraft Launcher layout shows it as a sidebar row above the launcher's own pages (LauncherSidebar); the classic
/// look as a banner in the top row of the Bedrock and Java Play pages (VoltraBanner).
enum VoltraPartner {
    static let url = URL(string: "https://voltra.gg/minecraft-hosting?ref=blockintosh")!
    static let name = "Voltra.gg"
    static let sidebarTitle = "Need a Server?"
    static let sidebarDetail = "Hosted by "
    static let bannerTitle = "Minecraft Hosting"
    static let bannerOffer = "2 Day Free Trial"
    /// The logo's yellow. Only on the launcher's dark surfaces: it can't be read on the classic look's light ones.
    static let yellow = Color(red: 1, green: 213 / 255, blue: 0)
    static let help = "Minecraft server hosting from our partner Voltra.gg. Opens voltra.gg in your browser."
    static let hint = "Opens voltra.gg in your browser"
    static func open() { NSWorkspace.shared.open(url) }
}

/// Voltra's yellow V on its black tile, which keeps it legible in light and dark appearance.
struct VoltraTile: View {
    let size: CGFloat
    let cornerRadius: CGFloat
    var body: some View {
        LauncherAssetImage(.voltraMark).padding(size * 0.2).frame(width: size, height: size)
            .background(Color.black, in: RoundedRectangle(cornerRadius: cornerRadius, style: .continuous))
    }
}

/// The classic Play pages' partner banner, in their top row: the same height, corners and tile as the Minecraft block it
/// sits beside, with the row's own type.
struct VoltraBanner: View {
    var body: some View {
        Button(action: VoltraPartner.open) {
            HStack(spacing: 9) {
                VoltraTile(size: 28, cornerRadius: 9)
                VStack(alignment: .leading, spacing: 4) {
                    Text(VoltraPartner.bannerTitle).font(.system(size: 9, weight: .heavy)).foregroundStyle(LauncherTheme.text)
                    Text(VoltraPartner.name + " · " + VoltraPartner.bannerOffer).font(.system(size: 8, weight: .bold))
                        .foregroundStyle(LauncherTheme.muted)
                }
                Image(systemName: "arrow.up.right").font(.system(size: 8, weight: .heavy)).foregroundStyle(LauncherTheme.muted)
                    .padding(.leading, 5).padding(.trailing, 7)
            }.lineLimit(1).fixedSize().padding(5)
        }.buttonStyle(VoltraBannerStyle())
            .help(VoltraPartner.help)
            .accessibilityLabel(VoltraPartner.bannerTitle + ", " + VoltraPartner.name + ", " + VoltraPartner.bannerOffer)
            .accessibilityHint(VoltraPartner.hint)
    }
}

/// Voltra's yellow stays on the logo until the pointer is over the banner, which then gets a yellow outline.
private struct VoltraBannerStyle: ButtonStyle {
    @Environment(\.accessibilityReduceMotion) private var reduceMotion
    @State private var hovered = false
    func makeBody(configuration: Configuration) -> some View {
        let shape = RoundedRectangle(cornerRadius: 13)
        configuration.label
            .background(LauncherTheme.frame, in: shape)
            .overlay(shape.strokeBorder(hovered ? VoltraPartner.yellow.opacity(0.7) : LauncherTheme.border))
            .contentShape(shape)
            .brightness(hovered ? 0.04 : 0)
            .scaleEffect(configuration.isPressed && !reduceMotion ? 0.97 : 1)
            .onHover { hovered = $0 }
            .animation(reduceMotion ? nil : .easeOut(duration: 0.18), value: hovered)
            .animation(reduceMotion ? nil : .easeOut(duration: 0.12), value: configuration.isPressed)
            .launcherPointer()
    }
}
