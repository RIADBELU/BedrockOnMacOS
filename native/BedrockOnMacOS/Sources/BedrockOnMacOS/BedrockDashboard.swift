import SwiftUI

struct BedrockDashboard: View {
    @EnvironmentObject private var model: LauncherModel
    @State private var joiningServer = false
    let navigate: (LauncherPage) -> Void
    @State var selectedNews: NewsArticle? = nil
    @Environment(\.scenePhase) private var scenePhase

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

    // The Minecraft Launcher's Play tab: the game's artwork, the Play bar beneath it, then news and friends.
    private var dashboard: some View {
        VStack(spacing: 0) {
            hero.frame(maxWidth: .infinity, maxHeight: .infinity).clipped()
            playBar
            HStack(alignment: .top, spacing: 16) {
                DashboardNews(open: { selectedNews = $0 })
                session.frame(width: 300)
            }
            .frame(height: 262).padding(16)
            .background(LauncherTheme.content)
        }
    }

    private var edition: String { model.selectedBuild?.edition ?? model.edition }

    private var hero: some View {
        ZStack {
            // the game's full-resolution banner, else the build's own key art, else the launcher's bundled landscape
            if let path = LauncherImages.heroArtworkPath(model.selectedPath.isEmpty ? nil : model.selectedPath,
                                                         installed: model.installed.map(\.path)),
               let image = LauncherImages.load(path) {
                GeometryReader { geometry in
                    Image(nsImage: image).resizable().interpolation(.high).scaledToFill()
                        .frame(width: geometry.size.width, height: geometry.size.height).clipped()
                }
                // the 3840×1200 banner reaches past its clipped frame for clicks, over the sidebar: it is decorative
                .allowsHitTesting(false)
                if edition == "preview" { LauncherTheme.blue.opacity(0.35) }
            } else if !model.selectedPath.isEmpty, LauncherImages.gameArtworkPath(model.selectedPath) != nil {
                MinecraftArtwork(buildPath: model.selectedPath, violet: edition == "preview")
            } else if let image = LauncherWallpaperFallback.image ?? LauncherImages.asset(.worldsCardBackground) {
                GeometryReader { geometry in
                    Image(nsImage: image).resizable().scaledToFill()
                        .frame(width: geometry.size.width, height: geometry.size.height).clipped()
                }.allowsHitTesting(false)
            } else {
                MinecraftArtwork(violet: edition == "preview")
            }
            LinearGradient(colors: [.black.opacity(0.35), .clear, .black.opacity(0.35)], startPoint: .top, endPoint: .bottom)
            VStack(spacing: 10) {
                if edition == "uwp" || edition == "ios" {
                    Text(edition == "ios" ? "iOS EDITION" : "WINDOWS 10 EDITION").font(.system(size: 13, weight: .heavy)).tracking(2)
                        .padding(.horizontal, 10).padding(.vertical, 5).background(Color.black.opacity(0.45))
                }
                BuildWordmark(edition: edition).frame(maxWidth: 440, maxHeight: 110)
                    .shadow(color: .black.opacity(LauncherGlass.shadow(0.5)), radius: LauncherGlass.on ? 6 : 8, y: LauncherGlass.on ? 2 : 3)
                Spacer(minLength: 0)
                if model.busy && !model.running && model.buildDownload == nil {
                    Text(model.status).font(.system(size: 11, weight: .medium)).lineLimit(2)
                        .padding(.horizontal, 12).padding(.vertical, 7).background(Color.black.opacity(0.55))
                        .frame(maxWidth: .infinity, alignment: .leading)
                }
            }.padding(.top, 26).padding(18)
        }
    }

    private var playBar: some View {
        HStack(spacing: 16) {
            InstallationPicker(navigate: navigate).frame(maxWidth: .infinity, alignment: .leading)
            HStack(spacing: 8) {
                if let progress = model.buildDownload {
                    BuildDownloadIndicator(progress: progress)
                        .frame(width: 236, height: 52).background(LauncherTheme.header, in: RoundedRectangle(cornerRadius: 3))
                } else if model.running {
                    // The game is open: Play becomes Stop (Cmd+Opt+Q), red whatever the theme
                    Button(action: model.quitGame) {
                        Text("STOP").frame(width: 236, height: 52)
                    }.buttonStyle(PlayButtonStyle(stop: true))
                        .help("Stop Minecraft now (Cmd+Opt+Q)")
                } else if model.canCancelLaunch(nil) || model.cancellingLaunch(nil) {
                    // waiting on the launch: Play becomes a red Cancel
                    LaunchCancelButton(cancelling: model.cancellingLaunch(nil), status: model.status, large: true,
                                       action: model.cancelLaunch)
                } else {
                    Button(action: model.play) {
                        HStack(spacing: 10) {
                            if model.busy {
                                LauncherProgressRing(symbol: "play.fill", tint: .white, size: 20)
                            }
                            Text(model.closingGame(nil) ? "CLOSING…" : model.busy ? (model.status.hasPrefix("Starting") ? "STARTING" : "PREPARING") : "PLAY")
                        }.frame(width: 236, height: 52)
                    }.buttonStyle(PlayButtonStyle())
                        .disabled(!model.canOperate || model.selectedProfile == nil || model.selectedBuild == nil)
                        .help(model.selectedBuild == nil ? "Install a Minecraft build to play" : model.lockReason ?? "Launch the selected Minecraft build")
                        .keyboardShortcut(.defaultAction)
                }
                // The Editor is a Windows Bedrock tool: not offered for an iOS edition build.
                if model.selectedBuild?.edition != "ios" {
                Button { joiningServer = true } label: {
                    Image(systemName: "server.rack").font(.system(size: 15, weight: .semibold)).frame(width: 46, height: 52)
                }.buttonStyle(PlayButtonStyle())
                    .disabled(!model.canOperate || model.selectedProfile == nil || model.selectedBuild == nil)
                    .accessibilityLabel("Join Server")
                    .help("Join a server: Minecraft starts and joins it once it's in")
                    .sheet(isPresented: $joiningServer) { BedrockJoinServerSheet().environmentObject(model) }
                Button(action: model.openEditor) {
                    Group {
                        // 2 points per pixel keeps the 8×8 pencil sharp
                        if let pencil = LauncherImages.asset(.editorPencil) {
                            Image(nsImage: pencil).renderingMode(.template).interpolation(.none).resizable().frame(width: 16, height: 16)
                        } else { Image(systemName: "square.and.pencil").font(.system(size: 17, weight: .bold)) }
                    }.frame(width: 46, height: 52)
                }.buttonStyle(PlayButtonStyle())
                    .disabled(!model.canOperate || model.selectedProfile == nil || model.selectedBuild == nil)
                    .accessibilityLabel("The Editor")
                    .help(model.selectedBuild == nil ? "Install a Minecraft build to use The Editor" : "Launch The Editor with the selected Minecraft build")
                }
            }
            HStack(spacing: 10) {
                VStack(alignment: .trailing, spacing: 2) {
                    Text(model.effectiveAccountName).font(.system(size: 12, weight: .semibold)).lineLimit(1)
                    Text(model.selectedProfileName + " · \(model.worlds.count) worlds").font(.system(size: 10))
                        .foregroundStyle(LauncherTheme.muted).lineLimit(1)
                }
                PlayerPortrait(name: model.effectiveAccountName, imagePath: model.playerImagePath, skin: model.showingSkin, size: 34)
            }.frame(maxWidth: .infinity, alignment: .trailing)
                .accessibilityElement(children: .combine)
        }
        .padding(.horizontal, 20).frame(height: 80)
        .background(LauncherTheme.bar)
        .launcherGlass(cornerRadius: 0)
        .overlay(alignment: .top) { Rectangle().fill(Color.black.opacity(0.5)).frame(height: 1) }
        .overlay(alignment: .bottom) { Rectangle().fill(Color.black.opacity(0.5)).frame(height: 1) }
    }

    private var session: some View {
        LauncherPanel(title: "XBOX FRIENDS", badge: model.friendsState == "ready" ? "\(model.friends.filter(\.isOnline).count) online" : nil) {
            VStack(alignment: .leading, spacing: 12) {
                let visible = model.friends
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
                        .clipShape(RoundedRectangle(cornerRadius: 4, style: .continuous))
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
                    .background(LauncherTheme.surface, in: RoundedRectangle(cornerRadius: 4))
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
