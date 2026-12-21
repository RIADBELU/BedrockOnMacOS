import SwiftUI

/* The launcher's window chrome, laid out the way the Minecraft Launcher is: a sidebar with the account at the top, the
 * game in the middle and the launcher's own pages at the bottom, and a header naming the game above a row of tabs
 * underlined in green. Only the layout and colours follow it; the artwork and type are Blockintosh's own. */

extension LauncherPage {
    /// The game's tabs, in the header's order; the other pages sit at the bottom of the sidebar.
    static let gameTabs: [LauncherPage] = [.play, .builds, .worlds, .mods, .profiles, .gameSettings]
    static let launcherPages: [LauncherPage] = [.accounts, .activity, .settings]
    var isGameTab: Bool { Self.gameTabs.contains(self) || isJavaOnly }
    /// Java Edition's own tabs, which Bedrock and the Navigate menu leave out
    var isJavaOnly: Bool { self == .resourcePacks || self == .shaders }
    /// The Navigate menu's name, which tells the two settings pages apart.
    var menuTitle: String { self == .settings ? "General Settings" : rawValue }
    /// The tab's label: Builds are the launcher's "Installations".
    var tabTitle: String {
        switch self {
        case .builds: "Installations"
        case .activity: "Launch activity"
        case .settings: "General settings"
        case .gameSettings: "Settings"
        default: rawValue
        }
    }
}

struct LauncherSidebar: View {
    @EnvironmentObject private var model: LauncherModel
    let page: LauncherPage
    let game: LauncherGame
    let select: (LauncherGame) -> Void
    let navigate: (LauncherPage) -> Void

    var body: some View {
        VStack(alignment: .leading, spacing: 0) {
            accountChip.padding(.horizontal, 8).padding(.top, 40).padding(.bottom, 10)
            Rectangle().fill(Color.black.opacity(0.35)).frame(height: 1)
            VStack(spacing: 0) {
                ForEach(LauncherGame.allCases) { entry in
                    item(selected: page.isGameTab && game == entry, label: entry.accessibilityName) { select(entry) } content: {
                        LauncherAssetImage(entry.icon).frame(width: 26, height: 26)
                            .clipShape(RoundedRectangle(cornerRadius: 5, style: .continuous))
                        VStack(alignment: .leading, spacing: 1) {
                            Text(entry.overline).font(.system(size: 10, weight: .medium))
                            Text(entry.name).font(.system(size: 11, weight: .heavy))
                        }
                    }
                }
            }.padding(.top, 6)
            Spacer(minLength: 20)
            partner
            ForEach(LauncherPage.launcherPages) { destination in
                item(selected: page == destination, label: destination.tabTitle) { navigate(destination) } content: {
                    Image(systemName: destination.symbol).font(.system(size: 15, weight: .medium)).frame(width: 26, height: 26)
                    Text(destination.tabTitle.uppercased()).font(.system(size: 11, weight: .heavy))
                }
            }
            Text(LauncherRelease.label).font(.system(size: 9, weight: .medium, design: .monospaced))
                .foregroundStyle(LauncherTheme.muted).lineLimit(1).minimumScaleFactor(0.7)
                .padding(.horizontal, 14).padding(.vertical, 10)
        }
        .frame(width: 220).frame(maxHeight: .infinity)
        .background(LauncherTheme.sidebar)
        .launcherGlass(cornerRadius: 0)
        .overlay(alignment: .trailing) { Rectangle().fill(Color.black.opacity(LauncherGlass.on ? 0.15 : 0.45)).frame(width: 1) }
    }

    /// Our hosting partner (VoltraPartner), laid out as a game's row. The arrow says it leaves the launcher.
    private var partner: some View {
        item(selected: false, label: VoltraPartner.sidebarTitle + " " + VoltraPartner.sidebarDetail + VoltraPartner.name,
             action: VoltraPartner.open) {
            VoltraTile(size: 26, cornerRadius: 5)
            VStack(alignment: .leading, spacing: 1) {
                Text(VoltraPartner.sidebarTitle).font(.system(size: 11, weight: .heavy))
                (Text(VoltraPartner.sidebarDetail) + Text(VoltraPartner.name).foregroundStyle(VoltraPartner.yellow))
                    .font(.system(size: 10, weight: .medium))
            }
            Spacer(minLength: 0)
            Image(systemName: "arrow.up.right").font(.system(size: 9, weight: .bold)).foregroundStyle(LauncherTheme.muted)
        }.help(VoltraPartner.help).accessibilityHint(VoltraPartner.hint)
    }

    /// The signed-in account, as the launcher shows it above its games; its menu switches profiles.
    private var accountChip: some View {
        Menu {
            Section("Profiles") {
                ForEach(model.profiles) { profile in
                    Button { model.switchProfile(profile.id) } label: {
                        if profile.id == model.selectedProfileID { Label(profile.name, systemImage: "checkmark") } else { Text(profile.name) }
                    }.disabled(!model.canOperate)
                }
            }
            Divider()
            Button("Manage accounts…") { navigate(.accounts) }
            Button("Manage profiles…") { navigate(.profiles) }
        } label: {
            HStack(spacing: 10) {
                PlayerPortrait(name: model.effectiveAccountName, imagePath: model.playerImagePath, skin: model.showingSkin,
                               size: 34, online: model.effectiveAccountID != nil)
                VStack(alignment: .leading, spacing: 2) {
                    Text(model.effectiveAccountName).font(.system(size: 13, weight: .semibold)).lineLimit(1)
                    Text(model.effectiveAccountID == nil ? "Offline · " + model.selectedProfileName
                                                         : "Microsoft account · " + model.selectedProfileName)
                        .font(.system(size: 10)).foregroundStyle(LauncherTheme.muted).lineLimit(1)
                }
                Spacer(minLength: 0)
                Image(systemName: "chevron.down").font(.system(size: 10, weight: .semibold)).foregroundStyle(LauncherTheme.muted)
            }
            .padding(.horizontal, 8).padding(.vertical, 8)
            .background(LauncherTheme.sidebarItem, in: RoundedRectangle(cornerRadius: 3))
            .launcherGlass(cornerRadius: 16, interactive: true)
            .contentShape(Rectangle())
        }
        .menuStyle(.button).buttonStyle(.plain).menuIndicator(.hidden)
        .accessibilityLabel("Account: " + model.effectiveAccountName + ", profile " + model.selectedProfileName)
    }

    private func item<Content: View>(selected: Bool, label: String, action: @escaping () -> Void,
                                     @ViewBuilder content: () -> Content) -> some View {
        Button(action: action) {
            HStack(spacing: 10) { content() }
                .foregroundStyle(selected ? Color.white : Color.white.opacity(0.82))
                .padding(.horizontal, 12).frame(maxWidth: .infinity, minHeight: 50, alignment: .leading)
                .background(selected ? LauncherTheme.sidebarSelected : LauncherTheme.sidebarItem,
                            in: RoundedRectangle(cornerRadius: LauncherGlass.radius(0, glass: 14), style: .continuous))
                .overlay(alignment: .leading) { if selected && !LauncherGlass.on { Rectangle().fill(Color.white).frame(width: 3) } }
                .overlay(alignment: .bottom) { if !LauncherGlass.on { Rectangle().fill(Color.black.opacity(0.4)).frame(height: 1) } }
                .padding(.horizontal, LauncherGlass.on ? 8 : 0).padding(.vertical, LauncherGlass.on ? 2 : 0)
                .contentShape(Rectangle())
        }.buttonStyle(SidebarItemStyle()).accessibilityLabel(label)
            .accessibilityAddTraits(selected ? .isSelected : [])
    }
}

struct SidebarItemStyle: ButtonStyle {
    @State private var hovered = false
    func makeBody(configuration: Configuration) -> some View { styledBody(configuration: configuration).launcherPointer() }
    @ViewBuilder private func styledBody(configuration: Configuration) -> some View {
        configuration.label.brightness(configuration.isPressed ? -0.04 : hovered ? 0.05 : 0)
            .onHover { hovered = $0 }
    }
}

/// The game's name above its tabs; the selected tab is underlined in green.
struct LauncherHeader: View {
    @EnvironmentObject private var model: LauncherModel
    let page: LauncherPage
    let game: LauncherGame
    let navigate: (LauncherPage) -> Void
    @Namespace private var underline
    @Environment(\.accessibilityReduceMotion) private var reduceMotion
    /// The tab the underline is under. It follows the page in its own animated transaction: pages switch without
    /// animation (LauncherView.navigate), which would otherwise stop the underline sliding too.
    @State private var underlined: LauncherPage?

    var body: some View {
        HStack(alignment: .bottom, spacing: 0) {
            VStack(alignment: .leading, spacing: 10) {
                Text(page.isGameTab ? game.title : "BLOCKINTOSH")
                    .font(.system(size: 11, weight: .heavy)).tracking(0.4)
                // Each tab answers anywhere in its column, the gap beside it and the space above it, not only on its
                // text: the padding is part of the button, the 30-point gap between labels is split across it.
                HStack(spacing: 0) {
                    ForEach(page.isGameTab ? game.tabs : [page]) { tab in
                        Button { navigate(tab) } label: {
                            Text(page.isGameTab ? game.tabTitle(tab) : tab.tabTitle).font(.system(size: 15, weight: page == tab ? .semibold : .regular))
                                // one line at its own width: a narrow window must not break "Installations" in two
                                .lineLimit(1).fixedSize()
                                .foregroundStyle(page == tab ? Color.white : Color.white.opacity(0.72))
                                .padding(.bottom, 9)
                                .overlay(alignment: .bottom) {
                                    if (underlined ?? page) == tab {
                                        Rectangle().fill(LauncherTheme.mint).frame(height: 3)
                                            .matchedGeometryEffect(id: "tab", in: underline)
                                    }
                                }
                                .padding(.horizontal, 15).padding(.top, 8)
                                .background(Color.white.opacity(0.001))
                                .contentShape(Rectangle())
                        }.buttonStyle(SidebarItemStyle())
                            .accessibilityLabel(page.isGameTab ? game.tabTitle(tab) : tab.tabTitle).accessibilityAddTraits(page == tab ? .isSelected : [])
                    }
                }
                .padding(.leading, -15).padding(.top, -8)
                .onAppear { underlined = page }
                .onChange(of: page) {
                    withAnimation(reduceMotion ? nil : .easeOut(duration: 0.22)) { underlined = page }
                }
            }
            Spacer(minLength: 20)
            // The theme and notifications buttons alone, as a pair of round icons (no status text in this look).
            HStack(spacing: 8) {
                ThemeButton()
                AccountNotificationButton(inbox: model.notificationInbox) { navigate(.accounts) }
            }.padding(.bottom, 12)
        }
        .padding(.leading, 28).padding(.trailing, 20).padding(.top, 34)
        .frame(maxWidth: .infinity, alignment: .leading)
        .background(LauncherTheme.header)
        .launcherGlass(cornerRadius: 0)
        .overlay(alignment: .bottom) { Rectangle().fill(Color.black.opacity(LauncherGlass.on ? 0.12 : 0.45)).frame(height: 1) }
    }
}

/// The theme picker at the top right: the accent colour of buttons, tabs and highlights.
struct ThemeButton: View {
    @AppStorage(LauncherAccent.key) private var accentName = LauncherAccent.green.rawValue
    @AppStorage(LauncherGlass.key) private var glass = false
    private var selected: LauncherAccent { LauncherAccent(rawValue: accentName) ?? .green }

    var body: some View {
        Menu {
            Section("Style") {
                Toggle("Liquid Glass", isOn: $glass)
            }
            Section("Theme") {
                ForEach(LauncherAccent.allCases) { accent in
                    Button { accentName = accent.rawValue } label: {
                        Label { Text(accent.title) } icon: { Image(nsImage: swatch(accent)) }
                    }
                    .accessibilityAddTraits(accent == selected ? .isSelected : [])
                }
            }
        } label: {
            // A round icon like the notifications bell beside it; the theme's colour is its corner badge, where the
            // bell shows its unread count.
            ZStack {
                Circle().fill(LauncherTheme.frame)
                if let palette = LauncherImages.asset(.themePalette) {
                    // one point per pixel keeps the 20×20 palette sharp, at the bell's visual size
                    Image(nsImage: palette).renderingMode(.template).interpolation(.none).resizable()
                        .frame(width: 20, height: 20)
                } else {
                    Image(systemName: "paintpalette.fill").font(.system(size: 16, weight: .semibold))
                }
            }
            .foregroundStyle(Color.white.opacity(0.9))
            .frame(width: 44, height: 44)
            .overlay(alignment: .bottomTrailing) {
                RoundedRectangle(cornerRadius: 2).fill(selected.face).frame(width: 11, height: 11)
                    .overlay(RoundedRectangle(cornerRadius: 2).stroke(LauncherTheme.frame, lineWidth: 2))
                    .offset(x: -3, y: -3)
            }
            .contentShape(Circle())
        }
        .menuStyle(.button).buttonStyle(RailButtonStyle()).menuIndicator(.hidden).fixedSize()
        .help("Theme: " + selected.title + (glass ? " · Liquid Glass" : ""))
        .accessibilityLabel("Theme")
        .accessibilityValue(selected.title)
    }

    /// A menu item's swatch (menus draw images, not shapes), with a check on the selected theme.
    private func swatch(_ accent: LauncherAccent) -> NSImage {
        let size = NSSize(width: 14, height: 14)
        let image = NSImage(size: size, flipped: false) { rect in
            NSColor(accent.face).setFill()
            NSBezierPath(roundedRect: rect.insetBy(dx: 1, dy: 1), xRadius: 2, yRadius: 2).fill()
            NSColor.black.withAlphaComponent(0.5).setStroke()
            NSBezierPath(roundedRect: rect.insetBy(dx: 1.5, dy: 1.5), xRadius: 2, yRadius: 2).stroke()
            if accent == selected {
                let check = NSBezierPath()
                check.move(to: NSPoint(x: 4, y: 7)); check.line(to: NSPoint(x: 6.2, y: 4.6)); check.line(to: NSPoint(x: 10, y: 9.6))
                check.lineWidth = 1.8; NSColor.white.setStroke(); check.stroke()
            }
            return true
        }
        return image
    }
}

/// The big Play button: a raised green block with heavy white type. As the Stop button while a game runs, red
/// whatever the theme.
struct PlayButtonStyle: ButtonStyle {
    var stop = false
    @Environment(\.isEnabled) private var enabled
    @State private var hovered = false
    func makeBody(configuration: Configuration) -> some View { styledBody(configuration: configuration).launcherPointer() }
    @ViewBuilder private func styledBody(configuration: Configuration) -> some View {
        configuration.label
            .font(.system(size: 21, weight: .heavy)).tracking(1.5)
            .foregroundStyle(enabled ? Color.white : Color.white.opacity(0.55))
            .shadow(color: .black.opacity(enabled ? LauncherGlass.shadow(0.45) : 0), radius: LauncherGlass.on ? 2 : 0, x: LauncherGlass.on ? 0 : 1, y: LauncherGlass.on ? 1 : 2)
            .background { if !LauncherGlass.on { BlockBevel(pressed: configuration.isPressed, hovered: hovered, enabled: enabled, bevel: 5, accent: stop ? .red : nil) } }
            .launcherGlass(cornerRadius: 26, tint: enabled ? (stop ? LauncherAccent.red.face : LauncherTheme.green).opacity(0.85) : nil, interactive: enabled)
            .offset(y: configuration.isPressed && !LauncherGlass.on ? 2 : 0)
            .onHover { hovered = $0 }
    }
}

extension InstalledBuild {
    /// The name the installation picker shows, as the launcher names its installations.
    var installationTitle: String {
        switch edition {
        case "preview": "Minecraft Preview"
        case "uwp": "Windows 10 Edition"
        case "ios": "Minecraft for iOS"
        default: "Minecraft Release"
        }
    }

    /// A kept iOS edition copy: its folder holds the checked IPA and its receipt (scripts/launcher_ios_acquire.py).
    static func isIOSFolder(_ folder: URL) -> Bool {
        FileManager.default.fileExists(atPath: folder.appendingPathComponent("Minecraft.ipa").path) &&
            FileManager.default.fileExists(atPath: folder.appendingPathComponent("receipt.json").path)
    }
}

/// The installations dropdown at the left of the Play bar: the selected build, and the others to switch to.
struct InstallationPicker: View {
    @EnvironmentObject private var model: LauncherModel
    let navigate: (LauncherPage) -> Void
    @State private var open = false

    var body: some View {
        Button { open.toggle() } label: {
            HStack(spacing: 10) {
                thumbnail(model.selectedBuild)
                VStack(alignment: .leading, spacing: 2) {
                    Text(model.selectedBuild?.installationTitle ?? "No installation").font(.system(size: 12, weight: .semibold)).lineLimit(1)
                    Text(model.selectedBuild?.version ?? "Install a build to play").font(.system(size: 10))
                        .foregroundStyle(LauncherTheme.muted).lineLimit(1)
                }
                Spacer(minLength: 6)
                Image(systemName: open ? "chevron.down" : "chevron.up").font(.system(size: 10, weight: .bold))
                    .foregroundStyle(LauncherTheme.muted)
            }
            .padding(7).frame(width: 270)
            .background(LauncherTheme.header, in: RoundedRectangle(cornerRadius: LauncherGlass.radius(3, glass: 16), style: .continuous))
            .overlay(RoundedRectangle(cornerRadius: LauncherGlass.radius(3, glass: 16), style: .continuous)
                .strokeBorder(open ? LauncherTheme.mint.opacity(0.8) : Color.white.opacity(LauncherGlass.on ? 0 : 0.10)))
            .launcherGlass(cornerRadius: 16, interactive: true)
            .contentShape(Rectangle())
        }
        .buttonStyle(SidebarItemStyle()).disabled(!model.canOperate)
        .accessibilityLabel("Installation: " + (model.selectedBuild.map { $0.installationTitle + " " + $0.version } ?? "none"))
        .popover(isPresented: $open, arrowEdge: .top) { list }
    }

    private var list: some View {
        VStack(alignment: .leading, spacing: 0) {
            ForEach(model.installed) { build in
                Button {
                    model.selectedPath = build.path
                    open = false
                } label: {
                    HStack(spacing: 10) {
                        thumbnail(build)
                        VStack(alignment: .leading, spacing: 2) {
                            Text(build.installationTitle).font(.system(size: 12, weight: .semibold))
                            Text(build.version).font(.system(size: 10)).foregroundStyle(LauncherTheme.muted)
                        }
                        Spacer(minLength: 0)
                        if build.path == model.selectedPath { Image(systemName: "checkmark").foregroundStyle(LauncherTheme.mint) }
                    }.padding(8).frame(width: 280, alignment: .leading)
                        .background(build.path == model.selectedPath ? LauncherTheme.sidebarSelected : Color.clear)
                        .contentShape(Rectangle())
                }.buttonStyle(SidebarItemStyle())
            }
            if model.installed.isEmpty {
                Text("No installed builds").font(.system(size: 11)).foregroundStyle(LauncherTheme.muted).padding(12)
            }
            Rectangle().fill(Color.white.opacity(0.08)).frame(height: 1)
            Button { open = false; navigate(.builds) } label: {
                Label("Manage installations", systemImage: "square.stack.3d.up").font(.system(size: 11, weight: .semibold))
                    .padding(10).frame(width: 280, alignment: .leading).contentShape(Rectangle())
            }.buttonStyle(SidebarItemStyle())
        }
        .padding(4).background(LauncherTheme.header)
    }

    private func thumbnail(_ build: InstalledBuild?) -> some View {
        MinecraftArtwork(buildPath: build?.path, violet: build?.edition == "preview")
            .frame(width: 34, height: 34).clipShape(RoundedRectangle(cornerRadius: 2))
            .overlay(RoundedRectangle(cornerRadius: 2).strokeBorder(Color.black.opacity(0.5)))
    }
}
