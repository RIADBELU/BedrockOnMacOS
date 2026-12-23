import SwiftUI

enum LauncherPage: String, CaseIterable, Identifiable {
    case play = "Play", builds = "Builds", mods = "Add-ons", profiles = "Profiles", accounts = "Accounts", worlds = "Worlds", settings = "Settings", activity = "Activity"
    /// The selected game's own settings, the last of its tabs; .settings is the launcher's, for every game
    case gameSettings = "Game Settings"
    /// Java Edition's resource packs and shader packs (JavaContentPage); Bedrock has neither
    case resourcePacks = "Resource Packs", shaders = "Shader Packs"
    var id: String { rawValue }
    var symbol: String { switch self { case .play: "gamecontroller"; case .builds: "doc.text"; case .mods: "shippingbox"; case .profiles: "square.stack.3d.up"; case .accounts: "person.2"; case .worlds: "globe.americas"; case .settings: "gearshape"; case .gameSettings: "slider.horizontal.3"; case .activity: "terminal"; case .resourcePacks: "paintpalette"; case .shaders: "sparkles" } }
}

/// The launcher's page navigation, for the Navigate menu. A closure can't be compared, so SwiftUI would treat every
/// redraw's new one as a changed focused value and refresh the menus, the scene and the whole window again on each
/// frame. This is equal while the look and Reduce Motion it reads stay the same.
struct LauncherNavigation: Equatable {
    let classic: Bool
    let reduceMotion: Bool
    let navigate: (LauncherPage) -> Void
    static func == (lhs: Self, rhs: Self) -> Bool { lhs.classic == rhs.classic && lhs.reduceMotion == rhs.reduceMotion }
}

private struct LauncherNavigationKey: FocusedValueKey {
    typealias Value = LauncherNavigation
}
extension FocusedValues {
    var launcherNavigation: LauncherNavigation? {
        get { self[LauncherNavigationKey.self] }
        set { self[LauncherNavigationKey.self] = newValue }
    }
}

struct LauncherView: View {
    @EnvironmentObject private var model: LauncherModel
    @State private var page: LauncherPage = .play
    /// Development builds only: BOM_OPEN_PAGE opens the launcher on a page (a page name, or "ios" for Install a
    /// build with the iOS edition chosen), for checking a page without clicking to it.
    static var developmentPage: LauncherPage? {
        guard !LauncherRelease.isPackaged, let name = ProcessInfo.processInfo.environment["BOM_OPEN_PAGE"]?.lowercased() else { return nil }
        return name == "ios" ? .builds : LauncherPage.allCases.first { $0.rawValue.lowercased() == name }
    }
    // The sidebar's game: Bedrock, or the Dungeons slots (LauncherGame)
    @State private var game: LauncherGame = .bedrock
    private let wallpaperImage: NSImage?
    @StateObject private var onboarding = LauncherOnboardingModel()
    @ObservedObject private var updater = LauncherUpdater.shared
    @Environment(\.accessibilityReduceMotion) private var reduceMotion
    @Namespace private var navigation
    // The theme (LauncherAccent): changing it redraws the window in the new accent, on the same page.
    @AppStorage(LauncherAccent.key) private var accentName = LauncherAccent.green.rawValue
    @AppStorage(LauncherGlass.key) private var glass = false
    // The classic Blockintosh look (General settings, App & Storage) instead of the Minecraft Launcher layout.
    @AppStorage(LauncherLook.key) private var classic = false
    private var accent: Color { classic ? LauncherTheme.mint : LauncherAccent(rawValue: accentName)?.text ?? LauncherTheme.mint }

    /// Where the launcher was when it was last used: its game in the sidebar and that game's tab (or a launcher page).
    static let lastGameKey = "lastGame", lastPageKey = "lastPage"
    static func pages(of game: LauncherGame) -> [LauncherPage] {
        game.tabs + LauncherPage.launcherPages
    }
    /// The game and page the launcher opens on: Bedrock Edition's Play the first time, though Java Edition is listed
    /// above it, and after that wherever it was left. Activity is a launch's page, not one to come back to.
    static func remembered(defaults: UserDefaults = .standard) -> (game: LauncherGame, page: LauncherPage) {
        let game = defaults.string(forKey: lastGameKey).flatMap(LauncherGame.init(rawValue:)) ?? .bedrock
        let page = defaults.string(forKey: lastPageKey).flatMap(LauncherPage.init(rawValue:)) ?? .play
        return (game, page != .activity && pages(of: game).contains(page) ? page : .play)
    }

    init(initialPage: LauncherPage? = nil, initialGame: LauncherGame? = nil, wallpaperImage: NSImage? = nil) {
        let remembered = Self.remembered()
        _page = State(initialValue: Self.developmentPage ?? initialPage ?? (initialGame == nil ? remembered.page : .play))
        _game = State(initialValue: initialGame ?? remembered.game)
        self.wallpaperImage = wallpaperImage
    }

    var body: some View {
        layout
        .ignoresSafeArea()
        // a page's panel over the whole window: the rails and header dim with the page (LauncherWindowModalKey)
        .launcherWindowModalHost()
        // the Minecraft Launcher's look is a dark one; the classic look follows the system's appearance
        .preferredColorScheme(classic ? nil : .dark)
        .tint(accent)
        .foregroundStyle(LauncherTheme.text)
        .buttonStyle(LauncherButtonStyle())
        // a click on the launcher while another app (often the game's Wine, just closed) is in front presses what it
        // lands on, rather than only bringing the window forward
        .allowsWindowActivationEvents(true)

        .focusedSceneValue(\.launcherNavigation, model.onboardingPresented ? nil :
                            LauncherNavigation(classic: classic, reduceMotion: reduceMotion, navigate: navigate))
        .onAppear {
            if model.directLaunch { page = .activity }
            if Self.developmentPage != nil, ProcessInfo.processInfo.environment["BOM_OPEN_PAGE"]?.lowercased() == "ios" { model.iosSelected = true }
            model.discordPage = page.rawValue
            model.discordGame = game.rawValue
        }
        .onChange(of: page) {
            model.discordPage = page.rawValue
            UserDefaults.standard.set(page.rawValue, forKey: Self.lastPageKey)
        }
        .onChange(of: game) {
            model.discordGame = game.rawValue
            UserDefaults.standard.set(game.rawValue, forKey: Self.lastGameKey)
        }
        .onAppear { LauncherControllerNavigation.shared.start() }
        // LB / RB on a controller: the previous or next page
        .onReceive(NotificationCenter.default.publisher(for: .launcherControllerPage)) { note in
            guard !model.onboardingPresented, let delta = note.object as? Int,
                  let index = visiblePages.firstIndex(of: page) else { return }
            let pages = visiblePages
            navigate(pages[(index + delta + pages.count) % pages.count])
        }
        .task { await model.refresh(); await model.refreshAccountPictures() }
        .task(id: notificationContext) { await model.watchNotifications() }
        .alert("Launcher", isPresented: Binding(get: { model.error != nil }, set: { if !$0 { model.error = nil } })) {
            // a failure the player can fix: the one thing to do about it, and the operation's output beside OK
            if let advice = model.errorAdvice {
                if let action = advice.action {
                    Button(action.title) { model.error = nil; perform(action) }
                }
                if let action = advice.alternative {
                    Button(action.title) { model.error = nil; perform(action) }
                }
                Button("Show Details") { model.error = nil; navigate(.activity) }
            }
            Button("OK", role: .cancel) { model.error = nil }
        } message: { Text(model.errorAdvice?.message ?? model.error ?? "") }
        .alert("Microsoft Store sign-in required", isPresented: Binding(get: { model.storeLaunchPrompt != nil }, set: { if !$0 { model.storeLaunchPrompt = nil } }), presenting: model.storeLaunchPrompt) { prompt in
            Button("Sign in to Microsoft Store") { model.signInForLaunch(prompt) }
            Button("Cancel", role: .cancel) {}
        } message: { prompt in Text(prompt.message) }
        .alert(model.buildSwitchOffer.map { "Use Minecraft \($0.build.version) for \($0.profileName)?" } ?? "",
               isPresented: Binding(get: { model.buildSwitchOffer != nil }, set: { if !$0 { model.buildSwitchOffer = nil } }),
               presenting: model.buildSwitchOffer) { offer in
            Button("Use \(offer.build.version)") { model.acceptBuildSwitch(offer) }
            Button("Not now", role: .cancel) {}
        } message: { offer in Text(offer.message) }
        .sheet(isPresented: $model.arkeSettingsWarningPresented) {
            ArkeSettingsWarningSheet(profileName: model.selectedProfileName,
                                     finish: model.completeArkeSettingsChange)
        }
        .sheet(isPresented: $model.versionPickerPresented) {
            ProfileVersionSheet(edition: model.selectedBuild?.edition ?? model.edition).environmentObject(model)
        }
        .sheet(item: $model.arkeSettingsNotice) { presentation in
            ArkeSettingsSheet(presentation: presentation, saving: model.busy,
                              message: model.arkeSettingsMessage, finish: model.completeArkeSetup)
        }
        .sheet(isPresented: Binding(get: { updater.isPresented }, set: { _ in }),
               onDismiss: { updater.updateSheetDidDismiss() }) {
            UpdateSheet(updater: updater)
                .interactiveDismissDisabled()
        }
    }

    private var notificationContext: String {
        [model.workspace, model.selectedProfileID, model.effectiveAccountID ?? "offline",
         model.selectedBuild?.edition ?? "release", model.engine].joined(separator: ":")
    }

    private var layout: some View {
        GeometryReader { geometry in
            ZStack {
                if model.onboardingPresented && !model.directLaunch {
                    if let wallpaperImage { LauncherWallpaperSurface(image: wallpaperImage) }
                    else { LauncherWallpaperBackdrop() }
                    LauncherOnboardingView(setup: onboarding) {
                        navigate(model.installed.isEmpty ? .builds : .play)
                    }.launcherTransition()
                } else if classic {
                    // the classic look: the wallpaper behind icon rails at either side of the page; for Dungeons,
                    // Dungeons II and Legends their key art, unless the desktop wallpaper is shown
                    if let wallpaperImage { LauncherWallpaperSurface(image: wallpaperImage) }
                    else { LauncherWallpaperBackdrop(fallback: game == .bedrock ? nil : game.keyArt.flatMap(LauncherImages.asset)) }
                    HStack(spacing: 0) {
                        navigationRail
                        ZStack {
                            pageContent
                                .id(page.rawValue + ":" + game.rawValue)
                                .launcherTransition()
                                .frame(maxWidth: .infinity, maxHeight: .infinity)
                        }
                        .clipped()
                        accountRail
                    }
                    .id("classic")
                    .launcherTransition()
                } else {
                    // Liquid Glass mode: the wallpaper (or the launcher's art) behind the glass
                    if glass {
                        if let wallpaperImage { LauncherWallpaperSurface(image: wallpaperImage) }
                        else { LauncherWallpaperBackdrop() }
                    }
                    // the Minecraft Launcher's layout: sidebar, then the game's header and tabs over the page
                    HStack(spacing: 0) {
                        LauncherSidebar(page: page, game: game, select: selectGame, navigate: navigate)
                        VStack(spacing: 0) {
                            // Above the page for drawing and clicks: clipping is only visual, and a page taller than a
                            // short window would otherwise take the tabs' clicks.
                            LauncherHeader(page: page, game: game, navigate: navigate).zIndex(1)
                            ZStack(alignment: .top) {
                                pageContent
                                    .id(page.rawValue + ":" + game.rawValue)
                                    .launcherTransition()
                                    .frame(maxWidth: .infinity, maxHeight: .infinity, alignment: .top)
                            }
                            .clipped()
                        }
                        .background(LauncherTheme.content)
                    }
                    .id(accentName + (glass ? ":glass" : ""))
                    .launcherTransition()
                }
            }
            .frame(width: geometry.size.width, height: geometry.size.height)
            .animation(LauncherMotion.animation(reduceMotion: reduceMotion), value: model.onboardingPresented)
        }
    }

    // Tabs switch at once, as the Minecraft Launcher's do; the header's underline slides and the page fades in briefly.
    private func navigate(_ destination: LauncherPage) {
        if classic {
            withAnimation(LauncherMotion.animation(reduceMotion: reduceMotion)) { page = destination }
            return
        }
        var transaction = Transaction()
        transaction.disablesAnimations = true
        withTransaction(transaction) { page = destination }
    }

    /// A failure alert's button (FailureAdvice.swift)
    private func perform(_ action: FailureAction) {
        switch action {
        case .storeSignIn: model.signInStore(profile: model.selectedProfileID)
        case .xboxSignIn: navigate(.accounts)
        case .installRosetta: model.onboardingPresented = true   // its Rosetta step, with Apple's licence
        // after the alert has gone: Repair asks first in an alert of its own
        case .repairWindows: DispatchQueue.main.async { model.repairWindowsEnvironment() }
        case .reinstallBuild: navigate(.builds)
        case .runtimeSettings:
            if game == .java { game = .bedrock }   // Java Edition has no Wine runtime
            navigate(.gameSettings)
        case .manageDevices: NSWorkspace.shared.open(FailureAdvice.devicesPage)
        case .getMinecraft: NSWorkspace.shared.open(FailureAdvice.storePage)
        }
    }

    /// The pages of the selected game, its tabs, then the launcher's own. The classic look's rail shows these, and a controller's LB / RB steps through them.
    private var visiblePages: [LauncherPage] {
        Self.pages(of: game)
    }

    /// A game in the sidebar (or the classic rail): its Play tab (a game keeps the tab it was on when chosen again).
    private func selectGame(_ selected: LauncherGame) {
        let destination: LauncherPage = selected == game && page.isGameTab ? page : .play
        if classic {
            withAnimation(LauncherMotion.animation(reduceMotion: reduceMotion)) { game = selected }
        } else {
            game = selected
        }
        navigate(selected.tabs.contains(destination) ? destination : .play)
    }

    @ViewBuilder private var pageContent: some View {
        if page == .gameSettings {
            GameSettingsPage(navigate: navigate).environmentObject(model).environment(\.launcherGame, game).id(game)
        } else if game == .java && page.isGameTab {
            switch page {
            case .builds: JavaInstallationsPage().environmentObject(model)
            case .mods: JavaContentPage(kind: "mod", navigate: navigate).environmentObject(model).id("mod")
            case .resourcePacks: JavaContentPage(kind: "resourcepack", navigate: navigate).environmentObject(model).id("resourcepack")
            case .shaders: JavaContentPage(kind: "shader", navigate: navigate).environmentObject(model).id("shader")
            default:
                if classic { ClassicJavaPage(navigate: navigate).environmentObject(model) }
                else { JavaPlayPage(navigate: navigate).environmentObject(model) }
            }
        } else if game.hasMods && page == .mods {
            DungeonsModsPage(game: game).environmentObject(model)
        } else if game.managesInstallation && page == .builds {
            GameInstallationPage(game: game, navigate: navigate).environmentObject(model)
        } else if classic && game != .bedrock && page == .play {
            ClassicGamePage(game: game, navigate: navigate).environmentObject(model)
        } else if game != .bedrock && page.isGameTab {
            GameSlotPage(game: game, navigate: navigate).environmentObject(model)
        } else {
            pageSwitch
        }
    }

    @ViewBuilder private var pageSwitch: some View {
        switch page {
        case .play:
            if classic { ClassicDashboard(navigate: navigate).environmentObject(model) }
            else { BedrockDashboard(navigate: navigate).environmentObject(model) }
        case .builds: BuildsPage(navigate: navigate).environmentObject(model)
        case .mods: ModsPage().environmentObject(model)
        case .profiles: ProfilesPage().environmentObject(model)
        case .accounts: AccountsPage().environmentObject(model)
        case .worlds: WorldsPage().environmentObject(model)
        case .settings: SettingsPage().environmentObject(model)
        case .activity: ActivityPage().environmentObject(model)
        case .shaders, .resourcePacks, .gameSettings: Color.clear
        }
    }

    // The classic look's rails: the selected game's pages on the left, the games on the right.
    private var navigationRail: some View {
        VStack(spacing: 0) {
            Button { navigate(.play) } label: {
                BedrockMark().frame(width: 34, height: 34)
            }.buttonStyle(.plain).help("Blockintosh · Home").accessibilityLabel("Home")
                .padding(.top, 52)
            Spacer(minLength: 40)
            // the selected game's pages: Bedrock's all, a Dungeons game's Play and Mods, Legends' Play, then the
            // launcher's own (Accounts, Activity, Settings)
            VStack(spacing: 10) {
                railButton(.play)
                VStack(spacing: 5) {
                    ForEach(visiblePages.filter { $0 != .play }) { item in railButton(item) }
                }.padding(6).background(LauncherTheme.frame, in: Capsule())
            }
            .animation(LauncherMotion.animation(reduceMotion: reduceMotion), value: game)
            Spacer(minLength: 40)
        }
        .frame(width: 100)
        .frame(maxHeight: .infinity)
        .background(LauncherTheme.rail)
        .overlay(alignment: .trailing) { Rectangle().fill(LauncherTheme.text.opacity(0.075)).frame(width: 1) }
    }

    /// The games, as the new look's sidebar lists them: each one's block, the selected one ringed in the accent.
    private var gameSwitcher: some View {
        VStack(spacing: 6) {
            ForEach(LauncherGame.allCases) { entry in
                Button { selectGame(entry) } label: {
                    LauncherAssetImage(entry.icon).frame(width: 30, height: 30)
                        .clipShape(RoundedRectangle(cornerRadius: 7, style: .continuous))
                        .opacity(game == entry ? 1 : 0.62)
                        .padding(4)
                        .overlay {
                            if game == entry {
                                RoundedRectangle(cornerRadius: 10, style: .continuous).strokeBorder(accent, lineWidth: 2)
                                    .matchedGeometryEffect(id: "game", in: navigation)
                            }
                        }
                }.buttonStyle(RailButtonStyle()).help(entry.accessibilityName).accessibilityLabel(entry.accessibilityName)
                    .accessibilityAddTraits(game == entry ? .isSelected : [])
            }
        }.padding(5).background(LauncherTheme.frame, in: Capsule())
    }

    private func railButton(_ item: LauncherPage) -> some View {
        // a Dungeons game's Add-ons are its Mods
        let title = item.isGameTab ? game.tabTitle(item) : item.tabTitle
        let symbol = item == .mods && game.hasMods ? "hammer" : item == .builds && game.managesInstallation ? "externaldrive" : item.symbol
        return Button { navigate(item) } label: {
            ZStack {
                Circle().fill(LauncherTheme.surface)
                if page == item {
                    Circle().fill(accent).matchedGeometryEffect(id: "navigation", in: navigation)
                }
                Image(systemName: symbol).font(.system(size: 17, weight: .medium))
                    .foregroundStyle(page == item ? LauncherTheme.onAccent : LauncherTheme.muted)
            }.frame(width: 38, height: 38)
                .padding(item == .play ? 6 : 0)
                .background(item == .play ? LauncherTheme.frame : .clear, in: Circle())
        }.buttonStyle(RailButtonStyle()).help(title).accessibilityLabel(title)
            .accessibilityAddTraits(page == item ? .isSelected : [])
            .transition(.opacity.combined(with: .scale(scale: 0.8)))
    }

    private var accountRail: some View {
        VStack(spacing: 0) {
            AccountNotificationButton(inbox: model.notificationInbox) { navigate(.accounts) }
                .padding(.top, 38)
            Spacer(minLength: 60)
            // the games, where the profiles were (profiles switch from the Play page and Profiles)
            gameSwitcher
            Spacer(minLength: 60)
            // version over build: the 100pt rail is too narrow for both on one readable line
            Text(LauncherRelease.label.replacingOccurrences(of: " · ", with: "\n"))
                .font(.system(size: 10, weight: .medium, design: .monospaced))
                .multilineTextAlignment(.center).lineSpacing(2)
                .foregroundStyle(LauncherTheme.muted).padding(.bottom, 26)
                .lineLimit(2).minimumScaleFactor(0.8).padding(.horizontal, 6)
        }.frame(width: 100).frame(maxHeight: .infinity)
            .background(LauncherTheme.rail)
            .overlay(alignment: .leading) { Rectangle().fill(LauncherTheme.text.opacity(0.075)).frame(width: 1) }
    }
}
