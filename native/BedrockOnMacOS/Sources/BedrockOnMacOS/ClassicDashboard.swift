import SwiftUI

/* The classic look's Play page (LauncherLook.classic): Blockintosh's own dashboard from before the Minecraft
 * Launcher layout, with world activity, installed builds and recent worlds on the page. */
struct ClassicDashboard: View {
    @EnvironmentObject private var model: LauncherModel
    @State private var joiningServer = false
    let navigate: (LauncherPage) -> Void
    @State var selectedNews: NewsArticle? = nil
    @Environment(\.scenePhase) private var scenePhase
    private var runtimeName: String {
        model.supportedRuntime ? "MCSODA · ROSETTA" : "RUNTIME SELECTION NEEDED"
    }
    private var recentWorlds: [SavedWorld] { model.worlds.sorted { $0.modified > $1.modified } }

    var body: some View {
        ZStack {
            dashboard.opacity(selectedNews == nil ? 1 : 0)
                .allowsHitTesting(selectedNews == nil)
                .accessibilityHidden(selectedNews != nil)
            if let selectedNews {
                NewsReader(article: selectedNews, back: { self.selectedNews = nil })
            }
        }
    }

    private var dashboard: some View {
        GeometryReader { geometry in
            let gap: CGFloat = 20
            let available = geometry.size.width - 80
            let newsWidth = (available - gap) * 0.65
            ScrollView {
                VStack(alignment: .leading, spacing: 0) {
                    statusHeader.padding(.top, 26)
                    hero.padding(.top, 30).launcherEntrance()
                    HStack(alignment: .top, spacing: gap) {
                        DashboardSection(title: "NEWS") {
                            DashboardNews(open: { selectedNews = $0 }).frame(height: 248)
                        }.frame(width: newsWidth)
                        session.frame(height: 300).frame(maxWidth: .infinity)
                    }.padding(.top, 40).launcherEntrance(delay: 0.07)
                    HStack(alignment: .top, spacing: gap) {
                        DashboardSection(title: "WORLD ACTIVITY") {
                            worldActivity.frame(height: 164)
                        }.frame(width: (available - 2 * gap) * 0.265)
                        DashboardSection(title: "INSTALLED BUILDS") {
                            builds.frame(height: 164)
                        }.frame(width: (available - 2 * gap) * 0.25)
                        DashboardSection(title: "RECENT ACTIVITY") {
                            recentActivity.frame(height: 164)
                        }.frame(maxWidth: .infinity)
                    }.padding(.top, 20).launcherEntrance(delay: 0.12)
                }.padding(.horizontal, 40).padding(.bottom, 24)
            }.scrollIndicators(.hidden)
        }
    }

    private var statusHeader: some View {
        HStack(spacing: 10) {
            Spacer()
            VoltraBanner().padding(.trailing, 8)
            TimelineView(.periodic(from: .now, by: 1)) { context in
                VStack(alignment: .trailing, spacing: 4) {
                    Text(model.gameStatusTitle).font(.system(size: 9, weight: .heavy))
                        .lineLimit(1).truncationMode(.tail)
                    if let subtitle = model.gameStatusSubtitle(at: context.date) {
                        Text(subtitle).font(.system(size: 8, weight: .bold)).monospacedDigit()
                            .foregroundStyle(LauncherTheme.wallpaperSecondary).lineLimit(1)
                    }
                }
            }
            Button { navigate(model.busy || model.running ? .activity : .builds) } label: {
                Group {
                    if model.inWorld, let path = model.gameSession?.iconPath, let image = LauncherImages.load(path) {
                        Image(nsImage: image).resizable().scaledToFill()
                    } else { LauncherAssetImage(.minecraftBlock).padding(3) }
                }.font(.system(size: 17, weight: .semibold))
                    .frame(width: 28, height: 28).clipShape(RoundedRectangle(cornerRadius: 9))
                    .background(LauncherTheme.surface, in: RoundedRectangle(cornerRadius: 9))
                    .padding(5).background(LauncherTheme.frame, in: RoundedRectangle(cornerRadius: 13))
            }.buttonStyle(RailButtonStyle()).accessibilityLabel(model.gameStatusTitle)
        }.frame(height: 38)
    }

    private var hero: some View {
        VStack(alignment: .leading, spacing: 9) {
            Text("Minecraft: Bedrock Edition").font(.system(size: 42, weight: .bold)).tracking(-0.9)
                .foregroundStyle(LauncherTheme.text).lineLimit(1).minimumScaleFactor(0.75)
                .shadow(color: LauncherTheme.textShadow, radius: 3, y: 1)
            HStack(spacing: 18) {
                if let progress = model.buildDownload {
                    BuildDownloadIndicator(progress: progress)
                } else if model.canCancelLaunch(nil) || model.cancellingLaunch(nil) {
                    // waiting on the launch: Play becomes a red Cancel
                    LaunchCancelButton(cancelling: model.cancellingLaunch(nil), status: model.status, action: model.cancelLaunch)
                } else if model.busy && !model.running {
                    LauncherLoadingButton(title: model.closingGame(nil) ? "CLOSING…" : model.status.hasPrefix("Starting") ? "STARTING" : "PREPARING", symbol: "play.fill")
                } else if model.running {
                    // The game is open: Play becomes Stop (Cmd+Opt+Q), in red
                    Button(action: model.quitGame) {
                        HStack(spacing: 10) {
                            Image(systemName: "stop.circle.fill").font(.system(size: 13))
                            Text("STOP")
                        }.padding(.vertical, 3)
                    }.buttonStyle(MintButtonStyle(stop: true))
                        .help("Stop Minecraft now (Cmd+Opt+Q)")
                } else {
                    Button(action: model.play) {
                        HStack(spacing: 10) {
                            Image(systemName: "play.circle.fill").font(.system(size: 13))
                            Text(model.busy ? "WORKING" : "PLAY")
                        }.padding(.vertical, 3)
                    }.buttonStyle(MintButtonStyle()).disabled(!model.canOperate || model.selectedProfile == nil || model.selectedBuild == nil)
                        .help(model.selectedBuild == nil ? "Install a Minecraft build to play" : "Launch the selected Minecraft build")
                }
                // The Editor is a Windows Bedrock tool: not offered for an iOS edition build.
                if model.selectedBuild?.edition != "ios" {
                Button { joiningServer = true } label: {
                    Image(systemName: "server.rack")
                }.buttonStyle(LauncherIconButtonStyle())
                    .disabled(!model.canOperate || model.selectedProfile == nil || model.selectedBuild == nil)
                    .accessibilityLabel("Join Server")
                    .help("Join a server: Minecraft starts and joins it once it's in")
                    .sheet(isPresented: $joiningServer) { BedrockJoinServerSheet().environmentObject(model) }
                Button(action: model.openEditor) {
                    Image(systemName: "square.and.pencil")
                }.buttonStyle(LauncherIconButtonStyle())
                    .disabled(!model.canOperate || model.selectedProfile == nil || model.selectedBuild == nil)
                    .accessibilityLabel("The Editor")
                    .help(model.selectedBuild == nil ? "Install a Minecraft build to use The Editor" : "Launch The Editor with the selected Minecraft build")
                }
                stat("SELECTED BUILD", value: model.selectedBuild?.version ?? "NOT INSTALLED", symbol: "clock.arrow.circlepath")
                stat("SAVED WORLDS", value: "\(model.worlds.count) WORLDS", symbol: "hourglass")
                stat("ACCOUNT", value: model.effectiveAccountName.uppercased(), symbol: "person.crop.circle")
                Spacer(minLength: 0)
            }
            if model.busy && !model.running && model.buildDownload == nil {
                Text(model.status).font(.system(size: 11)).foregroundStyle(LauncherTheme.muted)
                    .lineLimit(2).fixedSize(horizontal: false, vertical: true)
            }
        }
    }

    private func stat(_ title: String, value: String, symbol: String) -> some View {
        HStack(spacing: 7) {
            Image(systemName: symbol).font(.system(size: 15, weight: .semibold))
            VStack(alignment: .leading, spacing: 3) {
                Text(title).font(.system(size: 8, weight: .heavy)).foregroundStyle(LauncherTheme.text.opacity(0.90))
                Text(value).font(.system(size: 8, weight: .bold)).foregroundStyle(LauncherTheme.wallpaperSecondary)
                    .lineLimit(1).truncationMode(.tail)
            }
        }.shadow(color: LauncherTheme.textShadow, radius: 2, y: 1)
            .accessibilityElement(children: .combine)
    }

    private var session: some View { XboxFriendsPanel(navigate: navigate) }

    private var worldActivity: some View {
        DashboardFrame {
            VStack(spacing: 8) {
                HStack(spacing: 10) {
                    PlayerPortrait(name: model.effectiveAccountName, imagePath: model.playerImagePath, skin: model.showingSkin, size: 44)
                    GeometryReader { geometry in
                        HStack(alignment: .bottom, spacing: 5) {
                            ForEach(0..<7, id: \.self) { index in
                                let date = Calendar.current.date(byAdding: .day, value: index - 6, to: Date()) ?? Date()
                                let components = Calendar.current.dateComponents([.year, .month, .day], from: date)
                                let day = String(format: "%04d-%02d-%02d", components.year ?? 0, components.month ?? 0, components.day ?? 0)
                                let count = model.worldActivity.first { $0.day == day }?.count ?? 0
                                VStack(spacing: 5) {
                                    ZStack(alignment: .bottom) {
                                        RoundedRectangle(cornerRadius: 3).fill(LauncherTheme.text.opacity(0.025))
                                        RoundedRectangle(cornerRadius: 3).fill(Color(red: 0.43, green: 0.68, blue: 0.73))
                                            .frame(height: count == 0 ? 0 : min(48, CGFloat(count) * 12 + 5))
                                    }.frame(height: 48)
                                    Text(date.formatted(.dateTime.weekday(.narrow))).font(.system(size: 6, weight: .bold)).foregroundStyle(LauncherTheme.muted)
                                }.frame(width: max(5, (geometry.size.width - 30) / 7))
                                    .accessibilityLabel("\(date.formatted(date: .abbreviated, time: .omitted)): \(count) worlds saved")
                            }
                        }
                    }.frame(height: 60)
                }.padding(10).frame(maxWidth: .infinity).frame(height: 86)
                    .background(LauncherTheme.surface, in: RoundedRectangle(cornerRadius: 16))
                Button { navigate(.worlds) } label: {
                    VStack(spacing: 4) {
                        Text("VIEW ALL WORLDS").font(.system(size: 7, weight: .bold)).tracking(0.7)
                        Text("Worlds saved · past 7 days").font(.system(size: 7))
                    }.foregroundStyle(LauncherTheme.muted).frame(maxWidth: .infinity).frame(height: 47)
                        .background(LauncherTheme.surface, in: RoundedRectangle(cornerRadius: 12))
                }.buttonStyle(.plain)
            }
        }
    }

    private var builds: some View {
        DashboardFrame {
            VStack(spacing: 8) {
                HStack(spacing: 6) {
                    ForEach(Array(model.installed.prefix(3))) { build in
                        Button { model.selectedPath = build.path } label: {
                            VStack(spacing: 0) {
                                ZStack {
                                    MinecraftArtwork(buildPath: build.path, violet: build.edition == "preview")
                                    LinearGradient(colors: [.clear, .black.opacity(0.45)], startPoint: .top, endPoint: .bottom)
                                    BuildWordmark(edition: build.edition).padding(10)
                                }.frame(height: 58).clipped()
                                Text(build.version).font(.system(size: 7, weight: .bold)).foregroundStyle(LauncherTheme.muted)
                                    .lineLimit(1).minimumScaleFactor(0.5).frame(height: 23)
                            }.frame(maxWidth: .infinity).background(LauncherTheme.surface)
                                .clipShape(RoundedRectangle(cornerRadius: 10))
                                .overlay(RoundedRectangle(cornerRadius: 10).strokeBorder(model.selectedPath == build.path ? LauncherTheme.mint.opacity(0.35) : .clear))
                        }.buttonStyle(.plain).disabled(!model.canOperate)
                            .help("Select " + build.version).accessibilityLabel("Select build " + build.version)
                    }
                    if model.installed.isEmpty {
                        VStack(spacing: 8) {
                            Image(systemName: "arrow.down.circle").font(.system(size: 22))
                            Text("No installed builds").font(.system(size: 9))
                        }.foregroundStyle(LauncherTheme.muted).frame(maxWidth: .infinity).frame(height: 81)
                    }
                }
                Button { navigate(.builds) } label: {
                    Text("VIEW BUILDS").font(.system(size: 7, weight: .bold)).tracking(0.7)
                        .foregroundStyle(LauncherTheme.muted).frame(maxWidth: .infinity).frame(height: 47)
                        .background(LauncherTheme.surface, in: RoundedRectangle(cornerRadius: 12))
                }.buttonStyle(.plain)
            }
        }
    }

    private var recentActivity: some View {
        DashboardFrame {
            VStack(spacing: 8) {
                ForEach(recentWorlds.prefix(2)) { world in
                    Button { navigate(.worlds) } label: {
                        HStack(spacing: 10) {
                            WorldArtwork(path: world.path).frame(width: 36, height: 36).clipShape(RoundedRectangle(cornerRadius: 10))
                            VStack(alignment: .leading, spacing: 4) {
                                Text(world.name).font(.system(size: 9, weight: .semibold)).foregroundStyle(LauncherTheme.text.opacity(0.8)).lineLimit(1)
                                Text("World saved").font(.system(size: 7)).foregroundStyle(LauncherTheme.muted)
                            }
                            Spacer(minLength: 0)
                            Text(Date(timeIntervalSince1970: world.modified), style: .relative)
                                .font(.system(size: 7)).foregroundStyle(LauncherTheme.muted).lineLimit(1)
                        }.padding(9).frame(height: 59).background(LauncherTheme.surface, in: RoundedRectangle(cornerRadius: 17))
                    }.buttonStyle(.plain)
                }
                if recentWorlds.isEmpty {
                    VStack(alignment: .leading, spacing: 10) {
                        Text("Your next adventure starts here").font(.system(size: 13, weight: .bold)).foregroundStyle(LauncherTheme.text)
                        Text("Launch Minecraft to see your recent activity.").font(.system(size: 10)).foregroundStyle(LauncherTheme.muted)
                        Button(model.selectedBuild == nil ? "VIEW BUILDS" : "PLAY MINECRAFT") {
                            if model.selectedBuild == nil { navigate(.builds) } else { model.play() }
                        }.buttonStyle(MintButtonStyle()).disabled(!model.canOperate)
                    }.padding(15).frame(maxWidth: .infinity, maxHeight: .infinity, alignment: .leading)
                        .background(LauncherTheme.surface, in: RoundedRectangle(cornerRadius: 17))
                }
                Spacer(minLength: 0)
            }
        }
    }
}

/// The classic look's Xbox friends card: presence, the player's own presence and the selected profile. The Play page
/// and the Dungeons, Dungeons II and Legends pages show it; highlight: a game whose players are listed first.
struct XboxFriendsPanel: View {
    @EnvironmentObject private var model: LauncherModel
    @Environment(\.scenePhase) private var scenePhase
    let navigate: (LauncherPage) -> Void
    var highlight: String? = nil

    var body: some View {
        LauncherPanel(title: "XBOX FRIENDS", badge: model.friendsState == "ready" ? "\(model.friends.filter(\.isOnline).count) online" : nil) {
            VStack(alignment: .leading, spacing: 12) {
                // friends playing this page's game first, then as Xbox orders them
                let visible = highlight.map { name in
                    model.friends.filter { $0.isOnline && $0.presence.localizedCaseInsensitiveContains(name) } +
                    model.friends.filter { !($0.isOnline && $0.presence.localizedCaseInsensitiveContains(name)) }
                } ?? model.friends
                if model.friendsState == "ready" && !visible.isEmpty {
                    ScrollView {
                        LazyVStack(spacing: 6) {
                            ForEach(visible) { friend in
                                HStack(spacing: 10) {
                                    FriendPortrait(name: friend.name, imageURL: friend.avatarURL)
                                    VStack(alignment: .leading, spacing: 3) {
                                        Text(friend.name).font(.system(size: 10, weight: .bold)).lineLimit(1)
                                        Text(friend.presence).font(.system(size: 8)).foregroundStyle(LauncherTheme.muted).lineLimit(1)
                                    }
                                    Spacer(minLength: 0)
                                    Circle().fill(!friend.isOnline ? LauncherTheme.muted.opacity(0.5) : friend.away ? LauncherTheme.sand : LauncherTheme.mint).frame(width: 5, height: 5)
                                }.padding(.vertical, 7)
                                    .accessibilityElement(children: .combine)
                                    .accessibilityLabel(friend.name + ". " + friend.presence + (!friend.isOnline ? ". Offline" : friend.away ? ". Away" : ". Online"))
                                    .help(friend.isOnline && friend.bedrock ? "Join from Minecraft’s Friends tab. Joining from Blockintosh is not available with this runtime." : friend.presence)
                            }
                        }.padding(.vertical, 2)
                    }.scrollIndicators(.never)
                        .clipShape(RoundedRectangle(cornerRadius: 11, style: .continuous))
                } else {
                    VStack(spacing: 8) {
                        if model.friendsState == "loading" { ProgressView().controlSize(.small) }
                        else { Image(systemName: "person.2").foregroundStyle(LauncherTheme.muted) }
                        Text(model.friendsState == "ready" ? "No Xbox friends yet" : model.friendsMessage)
                            .font(.system(size: 10)).foregroundStyle(LauncherTheme.muted).multilineTextAlignment(.center)
                        if model.friendsState == "ready" {
                            Text("\(model.totalFriends) Xbox friends")
                                .font(.system(size: 8)).foregroundStyle(LauncherTheme.muted)
                        }
                        if model.friendsState == "offline" {
                            Button("SELECT ACCOUNT") { navigate(.accounts) }.font(.system(size: 8, weight: .bold)).buttonStyle(.plain)
                        }
                    }.frame(maxWidth: .infinity, maxHeight: .infinity)
                }
                if let presence = model.xboxPresenceState {
                    Text("YOUR XBOX PRESENCE · " + presence.uppercased())
                        .font(.system(size: 7, weight: .semibold)).foregroundStyle(LauncherTheme.muted)
                        .padding(.horizontal, 2)
                }
                VStack(alignment: .leading, spacing: 5) {
                    Text("SELECTED PROFILE").font(.system(size: 7, weight: .heavy)).tracking(1).foregroundStyle(LauncherTheme.muted)
                    LauncherMenu(title: "", value: model.selectedProfileName, compact: true) {
                        ForEach(model.profiles) { profile in LauncherMenuOption(profile.name, selected: model.selectedProfileID == profile.id) { model.switchProfile(profile.id) } }
                    }.disabled(!model.canOperate)
                }.padding(12).frame(maxWidth: .infinity, alignment: .leading)
                    .background(LauncherTheme.surface, in: RoundedRectangle(cornerRadius: 13))
            }
        }.task(id: model.selectedProfileID + ":" + (model.effectiveAccountID ?? "offline")) {
            while !Task.isCancelled {
                if scenePhase == .active { await model.refreshFriends() }
                do { try await Task.sleep(for: .seconds(30)) } catch { return }
            }
        }.onChange(of: scenePhase) {
            if scenePhase == .active { Task { await model.refreshFriends(force: true) } }
        }
    }
}
