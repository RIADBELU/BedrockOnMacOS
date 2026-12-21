import AppKit
import SwiftUI

enum LauncherTheme {
    private static func adaptive(_ light: NSColor, _ dark: NSColor) -> Color {
        Color(nsColor: NSColor(name: nil) { appearance in
            appearance.bestMatch(from: [.aqua, .darkAqua]) == .darkAqua ? dark : light
        })
    }
    static let text = Color.primary
    // Launcher-style palette: flat dark greys and a grass green (the window is shown in dark appearance).
    // The accent follows the player's theme (LauncherAccent); green is the default.
    // The classic look (LauncherLook.classic) keeps Blockintosh's own light/dark palette and its mint accent.
    private static let classicMint = adaptive(NSColor(srgbRed: 0.13, green: 0.36, blue: 0.30, alpha: 1), NSColor(srgbRed: 0.80, green: 0.91, blue: 0.88, alpha: 1))
    static var mint: Color { LauncherLook.classic ? classicMint : LauncherAccent.current.text }       // accent text, underlines and highlights
    static var green: Color { LauncherAccent.current.face }      // the Play button's face
    static var greenLight: Color { LauncherAccent.current.light } // its top bevel
    static var greenDark: Color { LauncherAccent.current.dark }   // its bottom bevel
    // Flat greys, or, in Liquid Glass mode (LauncherGlass), see-through tints of them over the wallpaper.
    static var sidebar: Color { LauncherGlass.tint(Color(red: 0.122, green: 0.122, blue: 0.125), 0.10) }      // #1F1F20
    static var sidebarItem: Color { LauncherGlass.tint(Color(red: 0.165, green: 0.165, blue: 0.169), 0.0) }   // #2A2A2B
    static var sidebarSelected: Color { LauncherGlass.tint(Color(red: 0.235, green: 0.235, blue: 0.239), 0.0, glass: Color.white.opacity(0.10)) }
    static var header: Color { LauncherGlass.tint(Color(red: 0.149, green: 0.149, blue: 0.153), 0.10) }       // #262627
    static var content: Color { LauncherGlass.tint(Color(red: 0.192, green: 0.196, blue: 0.200), 0.10) }      // #313233
    static var bar: Color { LauncherGlass.tint(Color(red: 0.137, green: 0.137, blue: 0.141), 0.10) }
    static var button: Color { LauncherGlass.tint(Color(red: 0.282, green: 0.286, blue: 0.290), 0.0, glass: Color.white.opacity(0.06)) } // #48494A
    private static let classicOnAccent = adaptive(.white, .black)
    static var onAccent: Color { LauncherLook.classic ? classicOnAccent : Color.white }
    private static let classicCanvas = adaptive(.white, .black)
    private static let launcherCanvas = adaptive(.white, NSColor(srgbRed: 0.192, green: 0.196, blue: 0.200, alpha: 1))
    static var canvas: Color { LauncherLook.classic ? classicCanvas : launcherCanvas }
    private static let frameSolid = adaptive(NSColor(srgbRed: 0.89, green: 0.90, blue: 0.91, alpha: 1), NSColor(srgbRed: 0.149, green: 0.149, blue: 0.153, alpha: 1))
    private static let surfaceSolid = adaptive(NSColor(srgbRed: 0.97, green: 0.975, blue: 0.98, alpha: 1), NSColor(srgbRed: 0.118, green: 0.118, blue: 0.122, alpha: 1))
    private static let classicFrame = adaptive(NSColor(srgbRed: 0.89, green: 0.90, blue: 0.91, alpha: 1), .black)
    private static let classicSurface = adaptive(NSColor(srgbRed: 0.97, green: 0.975, blue: 0.98, alpha: 1), NSColor(srgbRed: 0.066, green: 0.064, blue: 0.070, alpha: 1))
    static var frame: Color { LauncherLook.classic ? classicFrame : LauncherGlass.on ? Color.black.opacity(0.10) : frameSolid }
    static var surface: Color { LauncherLook.classic ? classicSurface : LauncherGlass.on ? Color.black.opacity(0.10) : surfaceSolid }
    private static let classicMuted = adaptive(NSColor(srgbRed: 0.34, green: 0.35, blue: 0.37, alpha: 1), NSColor(srgbRed: 0.58, green: 0.58, blue: 0.60, alpha: 1))
    private static let launcherMuted = adaptive(NSColor(srgbRed: 0.34, green: 0.35, blue: 0.37, alpha: 1), NSColor(srgbRed: 0.69, green: 0.69, blue: 0.70, alpha: 1))
    static var muted: Color { LauncherLook.classic ? classicMuted : launcherMuted }
    static let wallpaperSecondary = Color.primary.opacity(0.80)
    private static let classicBorder = adaptive(NSColor.black.withAlphaComponent(0.10), NSColor.white.withAlphaComponent(0.08))
    private static let launcherBorder = adaptive(NSColor.black.withAlphaComponent(0.10), NSColor.white.withAlphaComponent(0.07))
    static var border: Color { LauncherLook.classic ? classicBorder : launcherBorder }
    private static let classicRail = adaptive(NSColor.white.withAlphaComponent(0.48), NSColor.black.withAlphaComponent(0.08))
    private static let launcherRail = adaptive(NSColor.white.withAlphaComponent(0.48), NSColor(srgbRed: 0.122, green: 0.122, blue: 0.125, alpha: 1))
    static var rail: Color { LauncherLook.classic ? classicRail : launcherRail }
    private static let textShadowSolid = adaptive(.clear, NSColor.black.withAlphaComponent(0.35))
    static var textShadow: Color { LauncherGlass.on ? Color.black.opacity(0.12) : textShadowSolid }
    static let brandSurface = adaptive(NSColor(srgbRed: 0.85, green: 0.92, blue: 0.90, alpha: 1), NSColor(srgbRed: 0.075, green: 0.095, blue: 0.095, alpha: 1))
    static let badgeFill = Color(red: 0.75, green: 0.56, blue: 0.44)
    static let sand = adaptive(NSColor(srgbRed: 0.48, green: 0.27, blue: 0.14, alpha: 1), NSColor(srgbRed: 0.75, green: 0.56, blue: 0.44, alpha: 1))
    static let blue = Color(red: 0.26, green: 0.29, blue: 0.94)
}

/// Which launcher the window shows, chosen in Settings (App & Storage) and kept in the app's preferences: the
/// Minecraft Launcher layout (the default from 0.7.0), or the classic Blockintosh one with its icon rails, rounded
/// panels, light and dark appearance and the desktop wallpaper behind the window. Themes and Liquid Glass belong to the
/// Minecraft Launcher layout; the classic look keeps its mint accent.
enum LauncherLook {
    static let key = "launcherClassicLook"
    static var classic: Bool { UserDefaults.standard.bool(forKey: key) }
    /// A corner: the classic look's radius, or the Minecraft Launcher layout's square one (4 points unless given).
    static func radius(_ classic: CGFloat, _ launcher: CGFloat = 4) -> CGFloat { self.classic ? classic : launcher }
    /// A capsule in the classic look; a square corner in the Minecraft Launcher layout.
    static let capsule: CGFloat = 999
}

/// Liquid Glass mode, switched in the theme menu and kept in the app's preferences: the wallpaper shows behind the
/// window, and its chrome, panels and buttons are glass, about 90% transparent with soft shadows (Apple's clear Liquid
/// Glass on macOS 26+, a light frosted material before).
enum LauncherGlass {
    static let key = "launcherGlass"
    static var on: Bool { !LauncherLook.classic && UserDefaults.standard.bool(forKey: key) }
    /// A flat grey, or in glass mode the grey at this opacity (or the given glass colour).
    static func tint(_ solid: Color, _ opacity: Double, glass: Color? = nil) -> Color {
        on ? (glass ?? solid.opacity(opacity)) : solid
    }
    /// Shadows soften to about a third in glass mode.
    static func shadow(_ opacity: Double) -> Double { on ? opacity * 0.35 : opacity }
    /// Glass rounds what the flat look keeps square.
    static func radius(_ flat: CGFloat, glass: CGFloat = 16) -> CGFloat { on ? glass : flat }
}

extension View {
    /// Glass behind this view in Liquid Glass mode; nothing otherwise.
    @ViewBuilder func launcherGlass(cornerRadius: CGFloat = 16, tint: Color? = nil, interactive: Bool = false) -> some View {
        if LauncherGlass.on {
            let shape = RoundedRectangle(cornerRadius: cornerRadius, style: .continuous)
            if #available(macOS 26.0, *) {
                // clear glass: the most transparent Liquid Glass
                let glass: Glass = tint.map { Glass.clear.tint($0) } ?? .clear
                self.glassEffect(interactive ? glass.interactive() : glass, in: shape)
            } else {
                self.background { shape.fill(.ultraThinMaterial).opacity(0.35) }
                    .background(tint?.opacity(0.5) ?? .clear, in: shape)
            }
        } else {
            self
        }
    }
}

/// The launcher's accent colour, chosen with the theme button in the header and kept in the app's preferences.
enum LauncherAccent: String, CaseIterable, Identifiable {
    case green, blue, red, purple, orange
    static let key = "launcherAccent"
    static var current: LauncherAccent { LauncherAccent(rawValue: UserDefaults.standard.string(forKey: key) ?? "") ?? .green }
    var id: String { rawValue }
    var title: String { self == .green ? "Default (Green)" : rawValue.capitalized }
    private var rgb: (face: (Double, Double, Double), light: (Double, Double, Double), dark: (Double, Double, Double), text: (Double, Double, Double)) {
        switch self {
        case .green: ((0.235, 0.522, 0.153), (0.322, 0.647, 0.208), (0.165, 0.392, 0.110), (0.52, 0.80, 0.36))
        case .blue: ((0.184, 0.420, 0.800), (0.290, 0.545, 0.910), (0.118, 0.290, 0.588), (0.47, 0.69, 1.00))
        case .red: ((0.745, 0.196, 0.196), (0.860, 0.318, 0.300), (0.545, 0.118, 0.118), (1.00, 0.49, 0.47))
        case .purple: ((0.490, 0.290, 0.780), (0.600, 0.420, 0.880), (0.345, 0.180, 0.580), (0.75, 0.60, 1.00))
        case .orange: ((0.850, 0.459, 0.118), (0.950, 0.580, 0.240), (0.620, 0.310, 0.059), (1.00, 0.69, 0.37))
        }
    }
    private static func color(_ value: (Double, Double, Double)) -> Color { Color(red: value.0, green: value.1, blue: value.2) }
    var face: Color { Self.color(rgb.face) }
    var light: Color { Self.color(rgb.light) }
    var dark: Color { Self.color(rgb.dark) }
    var text: Color { Self.color(rgb.text) }
}

enum LauncherMotion {
    static func animation(reduceMotion: Bool) -> Animation? {
        reduceMotion ? nil : .spring(response: 0.42, dampingFraction: 0.88)
    }
}

/// The launcher's secondary button: a flat grey block with white text.
struct LauncherButtonStyle: ButtonStyle {
    var fillWidth = false
    @Environment(\.isEnabled) private var enabled
    @State private var hovered = false
    func makeBody(configuration: Configuration) -> some View { styledBody(configuration: configuration).launcherPointer() }
    @ViewBuilder private func styledBody(configuration: Configuration) -> some View {
        if LauncherLook.classic {
            configuration.label
                .font(.system(size: 11, weight: .semibold))
                .padding(.horizontal, 16).padding(.vertical, 10)
                .frame(maxWidth: fillWidth ? .infinity : nil)
                .foregroundStyle(enabled ? LauncherTheme.mint : LauncherTheme.muted)
                .background(configuration.isPressed ? LauncherTheme.mint.opacity(0.18) : LauncherTheme.text.opacity(0.06), in: Capsule())
                .opacity(enabled ? 1 : 0.5)
        } else {
        configuration.label
            .font(.system(size: 11, weight: .semibold))
            .padding(.horizontal, 16).padding(.vertical, 10)
            .frame(maxWidth: fillWidth ? .infinity : nil)
            .foregroundStyle(enabled ? Color.white : LauncherTheme.muted)
            .background(LauncherGlass.on ? Color.clear : configuration.isPressed ? LauncherTheme.sidebar
                        : hovered && enabled ? LauncherTheme.sidebarSelected.opacity(1.4) : LauncherTheme.button,
                        in: PixelCornerShape(step: 2))
            .overlay(PixelCornerShape(step: 2)
                .strokeBorder(Color.white.opacity(LauncherGlass.on ? 0 : hovered && enabled ? 0.25 : 0.08)))
            .launcherGlass(cornerRadius: 20, interactive: enabled)
            .opacity(enabled ? 1 : 0.5)
            .onHover { hovered = $0 }
        }
    }
}

struct LauncherIconButtonStyle: ButtonStyle {
    @Environment(\.isEnabled) private var enabled
    @State private var hovered = false
    func makeBody(configuration: Configuration) -> some View { styledBody(configuration: configuration).launcherPointer() }
    @ViewBuilder private func styledBody(configuration: Configuration) -> some View {
        if LauncherLook.classic {
            configuration.label
                .font(.system(size: 16, weight: .bold))
                .frame(width: 38, height: 38)
                .foregroundStyle(enabled ? LauncherTheme.mint : LauncherTheme.muted)
                .background(LauncherTheme.surface.opacity(0.72), in: Circle())
                .background(configuration.isPressed ? LauncherTheme.mint.opacity(0.20) : LauncherTheme.text.opacity(hovered && enabled ? 0.14 : 0.10), in: Circle())
                .overlay(Circle().strokeBorder(LauncherTheme.border, lineWidth: 1))
                .contentShape(Circle())
                .opacity(enabled ? 1 : 0.5)
                .onHover { hovered = $0 }
        } else {
        configuration.label
            .font(.system(size: 16, weight: .bold))
            .frame(width: 38, height: 38)
            .foregroundStyle(enabled ? Color.white : LauncherTheme.muted)
            .background(LauncherGlass.on ? Color.clear : configuration.isPressed ? LauncherTheme.sidebar
                        : hovered && enabled ? LauncherTheme.sidebarSelected : LauncherTheme.button,
                        in: PixelCornerShape(step: 2))
            .overlay(PixelCornerShape(step: 2).strokeBorder(Color.white.opacity(LauncherGlass.on ? 0 : hovered && enabled ? 0.25 : 0.08), lineWidth: 1))
            .launcherGlass(cornerRadius: 19, interactive: enabled)
            .contentShape(RoundedRectangle(cornerRadius: LauncherGlass.radius(3, glass: 19)))
            .opacity(enabled ? 1 : 0.5)
            .onHover { hovered = $0 }
        }
    }
}

/// The pointing hand over something clickable while it is enabled, so buttons and tabs read as clickable.
private struct LauncherPointer: ViewModifier {
    @Environment(\.isEnabled) private var enabled
    func body(content: Content) -> some View { content.pointerStyle(enabled ? .link : nil) }
}

extension View {
    func launcherPointer() -> some View { modifier(LauncherPointer()) }
}

/// The launcher's primary button: a green block with a lighter top edge and a darker bottom edge.
struct MintButtonStyle: ButtonStyle {
    var fillWidth = false
    /// The Stop button while a game runs: red in both looks, whatever the theme
    var stop = false
    @Environment(\.isEnabled) private var enabled
    @State private var hovered = false
    @Environment(\.accessibilityReduceMotion) private var reduceMotion
    func makeBody(configuration: Configuration) -> some View { styledBody(configuration: configuration).launcherPointer() }
    @ViewBuilder private func styledBody(configuration: Configuration) -> some View {
        if LauncherLook.classic {
            configuration.label
                .font(.system(size: 11, weight: .heavy))
                .foregroundStyle(stop ? Color.white : LauncherTheme.onAccent)
                .padding(.horizontal, 20).padding(.vertical, 9)
                .frame(maxWidth: fillWidth ? .infinity : nil)
                .background((stop ? LauncherAccent.red.face : LauncherTheme.mint).opacity(hovered ? 1 : 0.95), in: Capsule())
                .scaleEffect(configuration.isPressed && !reduceMotion ? 0.96 : 1)
                .opacity(enabled ? 1 : 0.42)
                .onHover { hovered = $0 }
                .animation(reduceMotion ? nil : .easeOut(duration: 0.16), value: configuration.isPressed)
        } else {
        configuration.label
            .font(.system(size: 11, weight: .heavy))
            .foregroundStyle(enabled ? Color.white : Color.white.opacity(0.6))
            .padding(.horizontal, 20).padding(.vertical, 9)
            .frame(maxWidth: fillWidth ? .infinity : nil)
            .background { if !LauncherGlass.on { BlockBevel(pressed: configuration.isPressed, hovered: hovered, enabled: enabled, bevel: 2, accent: stop ? .red : nil) } }
            .launcherGlass(cornerRadius: 20, tint: enabled ? (stop ? LauncherAccent.red.face : LauncherTheme.green).opacity(0.85) : nil, interactive: enabled)
            .offset(y: configuration.isPressed && !LauncherGlass.on ? 1 : 0)
            .onHover { hovered = $0 }
        }
    }
}

/// The Minecraft Launcher's button outline: a rectangle with one pixel-sized step cut from each corner, so the
/// corners read as pixelated rather than square or smoothly rounded.
struct PixelCornerShape: InsettableShape {
    var step: CGFloat = 2
    var inset: CGFloat = 0
    func path(in rect: CGRect) -> Path {
        let r = rect.insetBy(dx: inset, dy: inset)
        let s = min(step, r.width / 2, r.height / 2)
        var path = Path()
        path.move(to: CGPoint(x: r.minX + s, y: r.minY))
        path.addLine(to: CGPoint(x: r.maxX - s, y: r.minY))
        path.addLine(to: CGPoint(x: r.maxX - s, y: r.minY + s))
        path.addLine(to: CGPoint(x: r.maxX, y: r.minY + s))
        path.addLine(to: CGPoint(x: r.maxX, y: r.maxY - s))
        path.addLine(to: CGPoint(x: r.maxX - s, y: r.maxY - s))
        path.addLine(to: CGPoint(x: r.maxX - s, y: r.maxY))
        path.addLine(to: CGPoint(x: r.minX + s, y: r.maxY))
        path.addLine(to: CGPoint(x: r.minX + s, y: r.maxY - s))
        path.addLine(to: CGPoint(x: r.minX, y: r.maxY - s))
        path.addLine(to: CGPoint(x: r.minX, y: r.minY + s))
        path.addLine(to: CGPoint(x: r.minX + s, y: r.minY + s))
        path.closeSubpath()
        return path
    }
    func inset(by amount: CGFloat) -> PixelCornerShape {
        var shape = self
        shape.inset += amount
        return shape
    }
}

/// A raised green block (or grey, disabled): the Play button's look at any size.
struct BlockBevel: View {
    var pressed = false
    var hovered = false
    var enabled = true
    var bevel: CGFloat = 3
    /// A fixed colour instead of the theme's (the red Stop button), else the chosen theme accent
    var accent: LauncherAccent? = nil
    /// the pixel step cut from each corner: larger on the big Play-size blocks
    private var corner: CGFloat { bevel >= 4 ? 3 : 2 }
    var body: some View {
        let dark = accent?.dark ?? LauncherTheme.greenDark
        let face = !enabled ? LauncherTheme.button : pressed ? dark : hovered ? (accent?.light ?? LauncherTheme.greenLight) : (accent?.face ?? LauncherTheme.green)
        ZStack(alignment: .top) {
            Rectangle().fill(enabled ? dark : Color.black.opacity(0.35))
            Rectangle().fill(face).padding(.bottom, pressed ? bevel / 2 : bevel)
            Rectangle().fill(Color.white.opacity(enabled ? (pressed ? 0.08 : 0.22) : 0.08)).frame(height: bevel / 1.5)
        }
        .clipShape(PixelCornerShape(step: corner))
        .overlay(PixelCornerShape(step: corner).strokeBorder(Color.black.opacity(0.55), lineWidth: 1))
    }
}

struct RailButtonStyle: ButtonStyle {
    @Environment(\.isEnabled) private var enabled
    @Environment(\.accessibilityReduceMotion) private var reduceMotion
    @State private var hovered = false
    func makeBody(configuration: Configuration) -> some View { styledBody(configuration: configuration).launcherPointer() }
    @ViewBuilder private func styledBody(configuration: Configuration) -> some View {
        configuration.label
            .brightness(hovered && enabled ? 0.1 : 0)
            .scaleEffect(reduceMotion ? 1 : configuration.isPressed ? 0.93 : hovered ? 1.06 : 1)
            .opacity(enabled ? 1 : 0.45)
            .onHover { hovered = $0 }
            .animation(reduceMotion ? nil : .easeOut(duration: 0.18), value: hovered)
            .animation(reduceMotion ? nil : .easeOut(duration: 0.12), value: configuration.isPressed)
    }
}

// Disabled capability cards still need readable explanations. The lock and
// disabled accessibility state convey availability without dimming the copy.
struct LauncherCapabilityButtonStyle: ButtonStyle {
    func makeBody(configuration: Configuration) -> some View { styledBody(configuration: configuration).launcherPointer() }
    @ViewBuilder private func styledBody(configuration: Configuration) -> some View {
        configuration.label.opacity(configuration.isPressed ? 0.85 : 1)
    }
}

struct DashboardSection<Content: View>: View {
    let title: String
    @ViewBuilder var content: Content
    var body: some View {
        VStack(alignment: .leading, spacing: 14) {
            Text(title).font(.system(size: 14, weight: .heavy)).tracking(1.5)
                .foregroundStyle(LauncherTheme.wallpaperSecondary)
                .shadow(color: LauncherTheme.textShadow, radius: 2, y: 1)
            content
        }
    }
}

struct DashboardFrame<Content: View>: View {
    var padding: CGFloat = 10
    @ViewBuilder var content: Content
    var body: some View {
        content.padding(padding)
            .frame(maxWidth: .infinity, maxHeight: .infinity, alignment: .topLeading)
            .background(LauncherTheme.frame, in: RoundedRectangle(cornerRadius: LauncherLook.radius(25, LauncherGlass.radius(4, glass: 22)), style: .continuous))
            .overlay(RoundedRectangle(cornerRadius: LauncherLook.radius(25, LauncherGlass.radius(4, glass: 22)), style: .continuous).strokeBorder(LauncherTheme.border, lineWidth: 1))
            .launcherGlass(cornerRadius: 22)
    }
}

// Selected build panorama over the supplied default, with a fluid crossfade.
struct LauncherBackdrop: View {
    var imagePath: String? = nil
    var isPanorama = false
    @Environment(\.accessibilityReduceMotion) private var reduceMotion
    var body: some View {
        GeometryReader { geometry in
            ZStack {
                Color(red: 0.09, green: 0.09, blue: 0.12)
                Canvas { context, size in
                    let lights: [(Double, Double, Double, Double, Color)] = [
                        (0.20, -0.17, 0.65, 0.34, Color(red: 0.91, green: 0.93, blue: 0.97)),
                        (0.34, -0.02, 0.30, 0.22, Color(red: 0.60, green: 0.62, blue: 0.72)),
                        (0.64, -0.07, 0.55, 0.30, Color(red: 0.30, green: 0.25, blue: 0.40)),
                        (0.81, -0.04, 0.16, 0.17, Color(red: 0.53, green: 0.42, blue: 0.62)),
                        (0.99, 0.27, 0.39, 0.39, Color(red: 0.43, green: 0.43, blue: 0.43)),
                        (0.27, 0.31, 0.24, 0.26, Color(red: 0.37, green: 0.38, blue: 0.40)),
                        (0.17, 0.66, 0.39, 0.24, Color(red: 0.09, green: 0.14, blue: 0.12))
                    ]
                    for (x, y, w, h, color) in lights {
                        let rect = CGRect(x: size.width * x - size.width * w / 2,
                                          y: size.height * y, width: size.width * w, height: size.height * h)
                        context.fill(Path(ellipseIn: rect), with: .color(color))
                    }
                    var ribbon = Path()
                    ribbon.move(to: CGPoint(x: size.width * 0.17, y: size.height * 0.20))
                    ribbon.addCurve(to: CGPoint(x: size.width * 0.34, y: size.height * 0.49),
                                    control1: CGPoint(x: size.width * 0.47, y: size.height * 0.09),
                                    control2: CGPoint(x: size.width * 0.04, y: size.height * 0.30))
                    context.stroke(ribbon, with: .color(.white.opacity(0.35)), lineWidth: size.width * 0.048)
                }.blur(radius: geometry.size.width * 0.033)
                if let imagePath, let image = LauncherImages.load(imagePath) {
                    Group {
                        if isPanorama {
                            LauncherPanoramaView(imagePath: imagePath, motionEnabled: !reduceMotion)
                        } else {
                            Image(nsImage: image).resizable().scaledToFill()
                        }
                    }
                        .frame(width: geometry.size.width, height: geometry.size.height).clipped()
                        .blur(radius: geometry.size.width * 0.028).opacity(0.78)
                        .id(imagePath).transition(.opacity)
                    Color(red: 0.17, green: 0.13, blue: 0.24).opacity(0.12)
                }
                LinearGradient(stops: [.init(color: .black.opacity(0.03), location: 0),
                                       .init(color: .black.opacity(0.32), location: 0.24),
                                       .init(color: .black.opacity(0.69), location: 0.70),
                                       .init(color: .black.opacity(0.96), location: 1)],
                               startPoint: .top, endPoint: .bottom)
            }
        }.animation(reduceMotion ? nil : .easeInOut(duration: 0.7), value: imagePath)
            .accessibilityHidden(true).allowsHitTesting(false)
    }
}

struct BedrockMark: View {
    var body: some View {
        LauncherAssetImage(.navigationLogo, template: true).foregroundStyle(LauncherTheme.text)
            .shadow(color: .black.opacity(LauncherGlass.shadow(0.12)), radius: 12, y: 1)
    }
}

struct BlockLandscape: View {
    var violet = false
    var body: some View {
        Canvas { context, size in
            context.fill(Path(CGRect(origin: .zero, size: size)), with: .linearGradient(
                Gradient(colors: violet ? [LauncherTheme.blue, Color(red: 0.32, green: 0.23, blue: 0.67)] :
                            [Color(red: 0.14, green: 0.24, blue: 0.25), Color(red: 0.025, green: 0.055, blue: 0.06)]),
                startPoint: .zero, endPoint: CGPoint(x: size.width, y: size.height)))
            let unit = size.width / 14
            for row in 0..<5 {
                for column in 0..<16 {
                    let x = CGFloat(column - row) * unit + size.width * 0.25
                    let y = CGFloat(column + row) * unit * 0.36 + size.height * 0.40
                    let height = CGFloat((column * 13 + row * 7) % 4 + 1) * unit * 0.45
                    var top = Path()
                    top.addLines([CGPoint(x: x, y: y - height), CGPoint(x: x + unit, y: y - height + unit * 0.36),
                                  CGPoint(x: x, y: y - height + unit * 0.72), CGPoint(x: x - unit, y: y - height + unit * 0.36)])
                    top.closeSubpath()
                    var left = Path()
                    left.addLines([CGPoint(x: x - unit, y: y - height + unit * 0.36), CGPoint(x: x, y: y - height + unit * 0.72),
                                   CGPoint(x: x, y: y + unit * 0.72), CGPoint(x: x - unit, y: y + unit * 0.36)])
                    left.closeSubpath()
                    var right = Path()
                    right.addLines([CGPoint(x: x + unit, y: y - height + unit * 0.36), CGPoint(x: x, y: y - height + unit * 0.72),
                                    CGPoint(x: x, y: y + unit * 0.72), CGPoint(x: x + unit, y: y + unit * 0.36)])
                    right.closeSubpath()
                    context.fill(left, with: .color(violet ? Color(red: 0.24, green: 0.27, blue: 0.76) : Color(red: 0.10, green: 0.20, blue: 0.15)))
                    context.fill(right, with: .color(violet ? Color(red: 0.19, green: 0.19, blue: 0.57) : Color(red: 0.07, green: 0.12, blue: 0.11)))
                    context.fill(top, with: .color(violet ? Color(red: 0.40, green: 0.43, blue: 0.97) : Color(red: 0.27, green: 0.39, blue: 0.27)))
                    context.stroke(top, with: .color(.white.opacity(0.05)), lineWidth: 0.5)
                }
            }
        }.accessibilityHidden(true)
    }
}

struct LauncherPageShell<Actions: View, Content: View>: View {
    @EnvironmentObject private var model: LauncherModel
    @Environment(\.accessibilityReduceMotion) private var reduceMotion
    let title: String
    let subtitle: String
    var artwork: LauncherAsset? = nil
    var titleLines = 1
    var scrollResetID: String? = nil
    /// Says why controls are locked while the game runs or an operation does (LauncherLockBanner)
    var lockBanner = true
    /// A tighter header where content navigation immediately follows the profile controls.
    var contentTopSpacing: CGFloat? = nil
    @ViewBuilder var actions: Actions
    @ViewBuilder var content: Content
    var body: some View {
        ScrollViewReader { scroll in
            ScrollView {
                VStack(alignment: .leading, spacing: 0) {
                    Color.clear.frame(height: 0).id("page-top")
                    // the classic look shows the launcher's status above each page; the header shows it otherwise
                    if LauncherLook.classic { LauncherStatus().padding(.top, 26) }
                    Group {
                        if let artwork {
                            header.padding(24).frame(maxWidth: .infinity, alignment: .leading)
                                .background {
                                    GeometryReader { geometry in
                                        if let image = LauncherImages.asset(artwork) {
                                            Image(nsImage: image).resizable().scaledToFill()
                                                .frame(width: geometry.size.width, height: geometry.size.height).clipped()
                                        }
                                        LinearGradient(colors: [LauncherTheme.canvas.opacity(0.85), LauncherTheme.canvas.opacity(0.4), LauncherTheme.canvas.opacity(0.08)], startPoint: .leading, endPoint: .trailing)
                                    }.allowsHitTesting(false)
                                }
                                .clipShape(RoundedRectangle(cornerRadius: LauncherLook.radius(20)))
                                .modifier(ClassicArtworkFrame())
                        } else { header }
                    }.padding(.top, LauncherLook.radius(30, 24)).launcherEntrance(delay: 0)
                    if lockBanner { LauncherLockBanner() }
                    content.padding(.top, contentTopSpacing ?? (LauncherLook.classic ? (artwork == nil ? 38 : 24) : 22)).launcherEntrance(delay: 0.07)
                }.padding(.horizontal, LauncherLook.radius(40, 32)).padding(.bottom, 24)
            }.scrollIndicators(.hidden)
            .onChange(of: scrollResetID) {
                withAnimation(LauncherMotion.animation(reduceMotion: reduceMotion)) {
                    scroll.scrollTo("page-top", anchor: .top)
                }
            }
        }
    }

    // The header tab names the page, as in the Minecraft Launcher: here a short heading, its actions and a note.
    // The classic look keeps its large title.
    private var header: some View {
        VStack(alignment: .leading, spacing: LauncherLook.radius(10, 12)) {
            Text(title).font(.system(size: LauncherLook.radius(42, 20), weight: .bold)).tracking(LauncherLook.classic ? -0.9 : 0)
                .lineLimit(titleLines).minimumScaleFactor(0.75)
                .shadow(color: LauncherTheme.textShadow, radius: 3, y: 1)
            HStack(spacing: 16) {
                actions
                Text(subtitle).font(.system(size: 10, weight: .medium))
                    .foregroundStyle(LauncherTheme.wallpaperSecondary).lineLimit(2)
                Spacer(minLength: 0)
            }.frame(minHeight: 38)
        }
    }
}

/// The page artwork's frame: the classic look's mat around it, or a thin border.
private struct ClassicArtworkFrame: ViewModifier {
    func body(content: Content) -> some View {
        if LauncherLook.classic {
            content.padding(8).background(LauncherTheme.frame, in: RoundedRectangle(cornerRadius: 28))
                .overlay(RoundedRectangle(cornerRadius: 28).strokeBorder(LauncherTheme.border))
        } else {
            content.overlay(RoundedRectangle(cornerRadius: 4).strokeBorder(LauncherTheme.border))
        }
    }
}

struct LauncherStatus: View {
    @EnvironmentObject private var model: LauncherModel
    var body: some View {
        HStack(spacing: 10) {
            Spacer()
            VStack(alignment: .trailing, spacing: 4) {
                Text(model.running ? "MINECRAFT · IN GAME" : model.busy ? "LAUNCHER · WORKING" : "BLOCKINTOSH · " + LauncherRelease.channel.uppercased())
                    .font(.system(size: 9, weight: .heavy))
                Text(model.status.uppercased()).font(.system(size: 8, weight: .bold)).foregroundStyle(LauncherTheme.wallpaperSecondary)
            }
            Group {
                if model.busy { Image(systemName: "ellipsis").foregroundStyle(LauncherTheme.mint) }
                else { LauncherAssetImage(.minecraftBlock).padding(3) }
            }.font(.system(size: 17, weight: .semibold))
                .frame(width: 28, height: 28).background(LauncherTheme.surface, in: RoundedRectangle(cornerRadius: LauncherLook.radius(9)))
                .padding(5).background(LauncherTheme.frame, in: RoundedRectangle(cornerRadius: LauncherLook.radius(13)))
        }.frame(height: 38)
    }
}

struct LauncherPanel<Content: View>: View {
    let title: String
    var badge: String? = nil
    @ViewBuilder var content: Content
    var body: some View {
        VStack(alignment: .leading, spacing: 18) {
            HStack {
                Text(title).font(.system(size: 9, weight: .bold)).tracking(1.2)
                    .foregroundStyle(LauncherTheme.muted)
                Spacer(minLength: 0)
                if let badge { Text(badge).font(.system(size: 9, weight: .medium)).foregroundStyle(LauncherTheme.mint) }
            }
            VStack(alignment: .leading, spacing: 16) { content }
                .font(.system(size: 11, weight: .medium))
        }
        .frame(maxWidth: .infinity, alignment: .leading).padding(20)
        .background(LauncherLook.classic ? LauncherTheme.surface.opacity(0.97) : LauncherTheme.header,
                    in: RoundedRectangle(cornerRadius: LauncherLook.radius(20, LauncherGlass.radius(4, glass: 22)), style: .continuous))
        .overlay(RoundedRectangle(cornerRadius: LauncherLook.radius(20, LauncherGlass.radius(4, glass: 22)), style: .continuous).strokeBorder(LauncherTheme.border))
        .launcherGlass(cornerRadius: 22)
    }
}

struct LauncherDivider: View {
    var body: some View { Rectangle().fill(LauncherTheme.text.opacity(0.07)).frame(height: 1) }
}

struct LauncherToggle: View {
    let title: String
    var detail: String? = nil
    @Binding var isOn: Bool
    /// A longer explanation behind "More about this" (LauncherMore)
    var more: String? = nil
    @Environment(\.isEnabled) private var enabled
    var body: some View {
        HStack(alignment: .center, spacing: 20) {
            VStack(alignment: .leading, spacing: 5) {
                Group {
                    Text(title).font(.system(size: 12, weight: .semibold))
                    if let detail { LauncherNote(detail) }
                }.accessibilityHidden(true)
                if let more { LauncherMore(title: title, text: more) }
            }.frame(maxWidth: .infinity, alignment: .leading)
                .opacity(enabled ? 1 : 0.5)
            Toggle(title, isOn: $isOn)
                .labelsHidden().toggleStyle(.switch).controlSize(.mini)
                .fixedSize()
                .accessibilityHint(detail ?? "")
        }
    }
}

struct LauncherDetail: View {
    let title: String
    let value: String
    var body: some View {
        HStack(alignment: .firstTextBaseline, spacing: 12) {
            Text(title).foregroundStyle(LauncherTheme.muted)
            Spacer(minLength: 0)
            Text(value).fontWeight(.medium).multilineTextAlignment(.trailing).lineLimit(3)
        }.font(.system(size: 11)).accessibilityElement(children: .combine)
    }
}

struct LauncherAction: View {
    let title: String
    var symbol = "chevron.right"
    var role: ButtonRole? = nil
    let action: () -> Void
    var body: some View {
        Button(role: role, action: action) {
            HStack(spacing: 10) {
                Image(systemName: symbol).font(.system(size: 12)).frame(width: 16)
                Text(title)
                Spacer(minLength: 4)
                Image(systemName: "chevron.right").font(.system(size: 8, weight: .semibold)).opacity(0.5)
            }.frame(maxWidth: .infinity, alignment: .leading)
        }.buttonStyle(LauncherRowButtonStyle(destructive: role == .destructive))
    }
}

struct LauncherRowButtonStyle: ButtonStyle {
    var destructive = false
    @Environment(\.isEnabled) private var enabled
    @State private var hovered = false
    func makeBody(configuration: Configuration) -> some View { styledBody(configuration: configuration).launcherPointer() }
    @ViewBuilder private func styledBody(configuration: Configuration) -> some View {
        configuration.label.font(.system(size: 11, weight: .medium))
            .foregroundStyle(destructive ? LauncherTheme.sand : LauncherTheme.mint)
            .padding(.vertical, 9).padding(.horizontal, 10)
            .background(LauncherTheme.text.opacity(configuration.isPressed ? 0.09 : hovered ? 0.05 : 0), in: RoundedRectangle(cornerRadius: LauncherLook.radius(10)))
            .contentShape(RoundedRectangle(cornerRadius: LauncherLook.radius(10)))
            .opacity(enabled ? 1 : 0.4).onHover { hovered = $0 }
    }
}

/// A collapsible section. Its whole title row opens and closes it (a DisclosureGroup on macOS answers only its chevron).
struct LauncherDetails<Content: View>: View {
    var title = "Details"
    @ViewBuilder var content: Content
    @State private var expanded = false
    @Environment(\.accessibilityReduceMotion) private var reduceMotion
    var body: some View {
        VStack(alignment: .leading, spacing: 0) {
            Button { withAnimation(reduceMotion ? nil : .easeOut(duration: 0.18)) { expanded.toggle() } } label: {
                HStack(spacing: 6) {
                    Image(systemName: "chevron.right").font(.system(size: 9, weight: .bold))
                        .rotationEffect(.degrees(expanded ? 90 : 0))
                    Text(title)
                    Spacer(minLength: 0)
                }
                .padding(.vertical, 4)
                .frame(maxWidth: .infinity, alignment: .leading)
                .contentShape(Rectangle())
            }
            .buttonStyle(.plain)
            .accessibilityLabel(title)
            .accessibilityValue(expanded ? "Expanded" : "Collapsed")
            .accessibilityHint(expanded ? "Collapses the section" : "Expands the section")
            if expanded {
                VStack(alignment: .leading, spacing: 12) { content }
                    .frame(maxWidth: .infinity, alignment: .leading).padding(.top, 12)
            }
        }.font(.system(size: 11, weight: .medium)).foregroundStyle(LauncherTheme.muted)
    }
}

struct LauncherColumns<Main: View, Aside: View>: View {
    @ViewBuilder var main: Main
    @ViewBuilder var aside: Aside
    var body: some View {
        LauncherColumnsLayout {
            main
            aside
        }
    }
}

private struct LauncherColumnsLayout: Layout {
    private func widths(_ proposal: ProposedViewSize) -> (CGFloat, CGFloat) {
        let total = proposal.width ?? 1000
        let aside = min(330, max(220, (total - 20) * 0.35))
        return (max(0, total - aside - 20), aside)
    }
    func sizeThatFits(proposal: ProposedViewSize, subviews: Subviews, cache: inout ()) -> CGSize {
        let (main, aside) = widths(proposal)
        let mainSize = subviews[0].sizeThatFits(ProposedViewSize(width: main, height: nil))
        let asideSize = subviews[1].sizeThatFits(ProposedViewSize(width: aside, height: nil))
        return CGSize(width: main + aside + 20, height: max(mainSize.height, asideSize.height))
    }
    func placeSubviews(in bounds: CGRect, proposal: ProposedViewSize, subviews: Subviews, cache: inout ()) {
        let (main, aside) = widths(ProposedViewSize(width: bounds.width, height: nil))
        subviews[0].place(at: bounds.origin, proposal: ProposedViewSize(width: main, height: nil))
        subviews[1].place(at: CGPoint(x: bounds.minX + main + 20, y: bounds.minY), proposal: ProposedViewSize(width: aside, height: nil))
    }
}

struct LauncherTile<Content: View>: View {
    var selected = false
    @ViewBuilder var content: Content
    var body: some View {
        VStack(alignment: .leading, spacing: 12) { content }
            .frame(maxWidth: .infinity, alignment: .leading).padding(16)
            .background(LauncherTheme.surface, in: RoundedRectangle(cornerRadius: LauncherLook.radius(19)))
            .overlay(RoundedRectangle(cornerRadius: LauncherLook.radius(19)).strokeBorder(selected ? LauncherTheme.mint.opacity(0.45) : .clear))
    }
}

struct LauncherMetric: View {
    let title: String
    let value: String
    var symbol = "cube"
    var body: some View {
        HStack(spacing: 10) {
            Group {
                if symbol == "cube" { LauncherAssetImage(.minecraftBlock).padding(5) }
                else if symbol == "globe.americas" { LauncherAssetImage(.worldsBlock).padding(5) }
                else { Image(systemName: symbol) }
            }.font(.system(size: 17)).foregroundStyle(LauncherTheme.mint)
                .frame(width: 32, height: 32).background(LauncherTheme.text.opacity(0.035), in: RoundedRectangle(cornerRadius: LauncherLook.radius(10)))
            VStack(alignment: .leading, spacing: 4) {
                Text(title.uppercased()).font(.system(size: 7, weight: .heavy)).tracking(1).foregroundStyle(LauncherTheme.muted)
                Text(value).font(.system(size: 11, weight: .semibold)).lineLimit(2)
            }
            Spacer(minLength: 0)
        }.accessibilityElement(children: .combine)
    }
}

struct LauncherNote: View {
    let text: String
    init(_ text: String) { self.text = text }
    var body: some View { Text(text).font(.system(size: 10)).foregroundStyle(LauncherTheme.muted).fixedSize(horizontal: false, vertical: true).lineSpacing(3) }
}

/// "ⓘ More about this" under a setting's short note: its longer explanation (what it needs, when it applies, what to try
/// when it doesn't work) in a popover, so the note itself can stay one or two sentences. Paragraphs are split on blank lines.
struct LauncherMore: View {
    let title: String
    let text: String
    @State private var shown = false
    var body: some View {
        Button { shown.toggle() } label: {
            Label("More about this", systemImage: "info.circle").font(.system(size: 10, weight: .medium))
        }
        .buttonStyle(.plain).foregroundStyle(LauncherTheme.mint).launcherPointer()
        .accessibilityLabel("More about " + title)
        .popover(isPresented: $shown, arrowEdge: .trailing) {
            VStack(alignment: .leading, spacing: 10) {
                Text(title).font(.system(size: 13, weight: .bold))
                ForEach(Array(text.components(separatedBy: "\n\n").enumerated()), id: \.offset) { _, paragraph in
                    Text(paragraph).font(.system(size: 11)).fixedSize(horizontal: false, vertical: true).lineSpacing(3)
                }
            }.padding(16).frame(width: 360, alignment: .leading).textSelection(.enabled)
        }
    }
}

struct LauncherEmpty: View {
    let title: String
    let message: String
    let symbol: String
    var body: some View {
        VStack(spacing: 13) {
            Group {
                if symbol == "cube" { LauncherAssetImage(.minecraftBlock).padding(12) }
                else if symbol == "globe.americas" { LauncherAssetImage(.worldsBlock).padding(12) }
                else { Image(systemName: symbol) }
            }.font(.system(size: 29, weight: .light)).foregroundStyle(LauncherTheme.mint)
                .frame(width: 62, height: 62).background(LauncherTheme.surface, in: Circle())
            Text(title).font(.system(size: 16, weight: .bold))
            LauncherNote(message).multilineTextAlignment(.center).frame(maxWidth: 280)
        }.frame(maxWidth: .infinity).padding(.vertical, 42)
    }
}

struct LauncherMenu<Content: View>: View {
    let title: String
    let value: String
    var compact = false
    @ViewBuilder var content: Content
    var body: some View {
        VStack(alignment: .leading, spacing: 7) {
            if !title.isEmpty {
                Text(title.uppercased()).font(.system(size: 7, weight: .heavy)).tracking(1).foregroundStyle(LauncherTheme.muted)
            }
            Menu { content } label: { HStack {
                Text(value).font(.system(size: 11, weight: .semibold)).lineLimit(1)
                Spacer(minLength: 8)
                Image(systemName: "chevron.down").font(.system(size: 8, weight: .bold)).foregroundStyle(LauncherTheme.muted)
            }.padding(.horizontal, 12).padding(.vertical, compact ? 8 : 12)
                    .frame(maxWidth: .infinity)
                    .background(LauncherTheme.text.opacity(0.045), in: RoundedRectangle(cornerRadius: LauncherLook.radius(12)))
                    .contentShape(RoundedRectangle(cornerRadius: LauncherLook.radius(12)))
            }.menuStyle(.borderlessButton).menuIndicator(.hidden)
                .fixedSize(horizontal: false, vertical: true)
                .accessibilityLabel(title.isEmpty ? "Selected profile" : title)
                .accessibilityValue(value)
        }
    }
}

struct LauncherField: View {
    let placeholder: String
    @Binding var text: String
    var body: some View {
        TextField(placeholder, text: $text).textFieldStyle(.plain).font(.system(size: 11))
            .padding(12).background(LauncherTheme.text.opacity(0.045), in: RoundedRectangle(cornerRadius: LauncherLook.radius(12)))
    }
}

struct LauncherMenuOption: View {
    let title: String
    let selected: Bool
    let action: () -> Void
    init(_ title: String, selected: Bool, action: @escaping () -> Void) {
        self.title = title; self.selected = selected; self.action = action
    }
    var body: some View {
        Button(action: action) { Label(title, systemImage: selected ? "checkmark" : "circle") }
            .accessibilityAddTraits(selected ? .isSelected : [])
    }
}

struct LauncherChoice: View {
    let title: String
    let selected: Bool
    let action: () -> Void
    var body: some View {
        Button(action: action) {
            Text(title).font(.system(size: 9, weight: .heavy)).frame(maxWidth: .infinity)
                .padding(.vertical, 10)
                .foregroundStyle(selected ? (LauncherLook.classic ? LauncherTheme.onAccent : Color.white) : LauncherTheme.muted)
                .background(LauncherLook.classic ? (selected ? LauncherTheme.mint : LauncherTheme.text.opacity(0.04))
                            : selected ? LauncherTheme.green.opacity(LauncherGlass.on ? 0.75 : 1) : LauncherTheme.button.opacity(0.6),
                            in: RoundedRectangle(cornerRadius: LauncherLook.radius(LauncherLook.capsule, LauncherGlass.radius(3, glass: 16)), style: .continuous))
                .overlay(RoundedRectangle(cornerRadius: LauncherLook.radius(LauncherLook.capsule, LauncherGlass.radius(3, glass: 16)), style: .continuous)
                    .strokeBorder(Color.black.opacity(selected && !LauncherGlass.on && !LauncherLook.classic ? 0.4 : 0), lineWidth: 1))
        }.buttonStyle(.plain).launcherPointer().accessibilityAddTraits(selected ? .isSelected : [])
    }
}

private struct LauncherEntrance: ViewModifier {
    @Environment(\.accessibilityReduceMotion) private var reduceMotion
    @State private var entered = false
    let delay: Double
    func body(content: Content) -> some View {
        content.opacity(entered || reduceMotion ? 1 : 0)
            .offset(y: entered || reduceMotion ? 0 : LauncherLook.radius(16, 4))
            .onAppear {
                let animation: Animation = LauncherLook.classic ? .easeOut(duration: 0.36).delay(delay) : .easeOut(duration: 0.16).delay(delay / 3)
                withAnimation(reduceMotion ? nil : animation) { entered = true }
            }
    }
}

private struct LauncherContentTransition: ViewModifier {
    @Environment(\.accessibilityReduceMotion) private var reduceMotion
    func body(content: Content) -> some View {
        content.transition(reduceMotion ? .identity : .opacity.combined(with: .offset(y: 8)))
    }
}

private struct LauncherContentAnimation<Value: Equatable>: ViewModifier {
    @Environment(\.accessibilityReduceMotion) private var reduceMotion
    let value: Value
    func body(content: Content) -> some View {
        content.animation(LauncherMotion.animation(reduceMotion: reduceMotion), value: value)
    }
}

extension View {
    func launcherEntrance(delay: Double = 0) -> some View { modifier(LauncherEntrance(delay: delay)) }
    func launcherTransition() -> some View { modifier(LauncherContentTransition()) }
    func launcherAnimation<Value: Equatable>(value: Value) -> some View { modifier(LauncherContentAnimation(value: value)) }
}

/// A panel over the whole window (its rails and header too), dimming everything behind it: a page declares it with
/// launcherWindowModal and LauncherView draws it, so it isn't confined to the page's own frame.
struct LauncherWindowModalKey: PreferenceKey {
    struct Modal: Equatable {
        let id: String
        let view: AnyView
        static func == (lhs: Self, rhs: Self) -> Bool { lhs.id == rhs.id }
    }
    static var defaultValue: Modal? = nil
    static func reduce(value: inout Modal?, nextValue: () -> Modal?) { value = value ?? nextValue() }
}

extension View {
    func launcherWindowModal<Content: View>(_ id: String, isPresented: Bool, @ViewBuilder content: () -> Content) -> some View {
        preference(key: LauncherWindowModalKey.self,
                   value: isPresented ? LauncherWindowModalKey.Modal(id: id, view: AnyView(content())) : nil)
    }

    /// Draws the window modal a page below declares (LauncherView)
    func launcherWindowModalHost() -> some View {
        overlayPreferenceValue(LauncherWindowModalKey.self) { modal in
            ZStack {
                if let modal { modal.view.transition(.opacity) }
            }.animation(.easeOut(duration: 0.16), value: modal?.id)
        }
    }
}
