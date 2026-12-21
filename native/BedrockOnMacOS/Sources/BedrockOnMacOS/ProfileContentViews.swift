import SwiftUI

struct ProfilesPage: View {
    @EnvironmentObject var model: LauncherModel
    @State private var newName = ""
    @State private var renamedName = ""
    private var accountChoiceName: String {
        model.profileAccountChoice == "inherit" ? "Use global selection" : model.profileAccountChoice == "offline" ? "Offline" : model.accounts.first { $0.id == model.profileAccountChoice }?.name ?? "Account unavailable"
    }
    var body: some View {
        LauncherPageShell(title: "Your profiles", subtitle: "Separate worlds and settings · shared builds") {
            Button("RESTORE ARCHIVE", action: model.restoreProfile).buttonStyle(MintButtonStyle()).disabled(!model.canOperate)
        } content: {
            LauncherColumns {
                VStack(spacing: 20) {
                    DashboardSection(title: "PLAYER SPACES") {
                        DashboardFrame {
                            LazyVGrid(columns: [GridItem(.adaptive(minimum: 260), spacing: 10)], spacing: 10) {
                                ForEach(model.profiles) { profile in
                                    Button { model.switchProfile(profile.id) } label: {
                                        LauncherTile(selected: profile.id == model.selectedProfileID) {
                                            HStack {
                                                PlayerPortrait(name: profile.name, imagePath: profile.id == model.selectedProfileID ? model.playerImagePath : nil, skin: profile.id == model.selectedProfileID && model.showingSkin, size: 48, online: profile.id == model.selectedProfileID)
                                                Spacer()
                                                if profile.id == model.selectedProfileID { Image(systemName: "checkmark.circle.fill").foregroundStyle(LauncherTheme.mint) }
                                            }
                                            Text(profile.name).font(.system(size: 17, weight: .bold)).foregroundStyle(LauncherTheme.text)
                                            Text(profile.managed ? "SEPARATE GAME DATA" : "EXISTING GAME DATA")
                                                .font(.system(size: 7, weight: .heavy)).tracking(1).foregroundStyle(LauncherTheme.muted)
                                            Text(profile.id == model.selectedProfileID ? "CURRENT PROFILE" : "SWITCH PROFILE")
                                                .font(.system(size: 8, weight: .heavy)).foregroundStyle(LauncherTheme.mint).padding(.top, 12)
                                        }
                                    }.buttonStyle(.plain).disabled(!model.canOperate)
                                }
                            }
                        }.fixedSize(horizontal: false, vertical: true)
                    }
                    LauncherPanel(title: "CREATE A PROFILE") {
                        HStack(spacing: 10) {
                            LauncherField(placeholder: "Profile name", text: $newName).onSubmit(create)
                            Button("CREATE", action: create).buttonStyle(MintButtonStyle()).disabled(!canCreate)
                        }
                        LauncherNote("A fresh space for worlds, packs, and game settings. Installed builds and saved accounts stay available.")
                    }
                    if !model.removedProfiles.isEmpty {
                        LauncherPanel(title: "ARCHIVED PROFILES") {
                            ForEach(model.removedProfiles) { profile in
                                HStack {
                                    Text(profile.name); Spacer()
                                    Button("Recover") { model.recoverProfile(profile) }
                                    Button("Delete", role: .destructive) { model.deleteProfile(profile) }
                                }.disabled(!model.canOperate)
                            }
                            LauncherNote("Archived profile data stays on this Mac until recovered or permanently deleted.")
                        }
                    }
                }
            } aside: {
                VStack(spacing: 20) {
                    LauncherPanel(title: "MINECRAFT VERSION") {
                        Text(model.selectedBuild?.version ?? "Choose a build").font(.system(size: 17, weight: .semibold))
                        LauncherNote(model.selectedProfileName)
                        LauncherAction(title: "Update or change version", symbol: "arrow.triangle.2.circlepath", action: model.openVersionPicker)
                            .disabled(!model.canOperate || model.selectedProfile == nil || model.directLaunch)
                        LauncherNote("Keep your worlds, settings, skins, and packs in this profile when updating Minecraft.")
                    }
                    LauncherPanel(title: "PROFILE ACCOUNT") {
                        HStack(spacing: 10) {
                            PlayerPortrait(name: model.effectiveAccountName, imagePath: model.playerImagePath, skin: model.showingSkin, size: 42, online: model.xbox.linked)
                            VStack(alignment: .leading, spacing: 5) {
                                Text(model.effectiveAccountName).font(.system(size: 13, weight: .bold)).lineLimit(1)
                                Text(model.xbox.linked ? "XBOX ACCOUNT" : "OFFLINE PLAY").font(.system(size: 7, weight: .heavy)).foregroundStyle(LauncherTheme.muted)
                            }
                        }
                        LauncherMenu(title: "Xbox account", value: accountChoiceName) {
                            LauncherMenuOption("Use global selection", selected: model.profileAccountChoice == "inherit") { model.assignAccount("inherit") }
                            LauncherMenuOption("Offline", selected: model.profileAccountChoice == "offline") { model.assignAccount("offline") }
                            ForEach(model.accounts) { account in LauncherMenuOption(account.name, selected: model.profileAccountChoice == account.id) { model.assignAccount(account.id) } }
                        }.disabled(!model.canOperate)
                        LauncherNote("The Xbox account this profile plays with. Use global selection follows the account chosen in Accounts; Offline plays without Xbox sign-in, so online features are off.")
                        LauncherNote(model.store.label)
                        LauncherAction(title: "Microsoft Store sign-in", symbol: "bag") { model.run(["login"], label: "Signing in for " + (model.selectedProfile?.name ?? "profile")) }.disabled(!model.canOperate)
                    }
                    LauncherPanel(title: "PROFILE TOOLS") {
                        Text(model.selectedProfileName).font(.system(size: 17, weight: .semibold))
                        LauncherAction(title: "Archive profile", symbol: "archivebox", action: model.archiveProfile).disabled(!model.canOperate)
                        LauncherDivider()
                        LauncherDetails(title: "Runtime tools") {
                            LauncherAction(title: "Prepare runtime", symbol: "checkmark.circle", action: model.prepareProfile)
                            LauncherAction(title: "Repair runtime", symbol: "wrench.and.screwdriver", action: model.repairProfile)
                            LauncherNote("Prepare installs GameInput. Repair backs up Minecraft data before checking runtime files.")
                        }.disabled(!model.canOperate || model.selectedBuild == nil)
                        if model.selectedProfileID != "default" {
                            LauncherDetails(title: "Manage profile") {
                                LauncherField(placeholder: "New profile name", text: $renamedName)
                                LauncherAction(title: "Rename profile", symbol: "pencil") { model.renameProfile(name: renamedName); renamedName = "" }
                                    .disabled(!model.canOperate || renamedName.trimmingCharacters(in: .whitespaces).isEmpty)
                                LauncherAction(title: "Delete profile", symbol: "trash", role: .destructive) { model.deleteProfile() }.disabled(!model.canOperate)
                                LauncherAction(title: "Archive on this Mac", symbol: "archivebox", action: model.removeProfile).disabled(!model.canOperate)
                            }
                        }
                    }
                }
            }
        }
    }
    private var canCreate: Bool { model.canOperate && !newName.trimmingCharacters(in: .whitespaces).isEmpty }
    private func create() { guard canCreate else { return }; model.createProfile(name: newName); newName = "" }
}

struct WorldsPage: View {
    @EnvironmentObject var model: LauncherModel
    var body: some View {
        LauncherPageShell(title: "Your worlds", subtitle: "\(model.worlds.count) saves in " + (model.selectedProfileName)) {
            Button(action: model.importContent) { Label("IMPORT CONTENT", systemImage: "square.and.arrow.down") }
                .buttonStyle(MintButtonStyle()).disabled(!model.canOperate || model.contentPath == nil)
            Button { Task { await model.refresh() } } label: { Image(systemName: "arrow.clockwise") }.disabled(model.busy).help("Refresh worlds").accessibilityLabel("Refresh worlds")
        } content: {
            LauncherColumns {
                DashboardSection(title: "SAVED WORLDS") {
                    DashboardFrame {
                        if model.worlds.isEmpty {
                            LauncherEmpty(title: "No saved worlds", message: "Create a world in Minecraft, or import a .mcworld file into this profile.", symbol: "globe.americas")
                        } else {
                            LazyVGrid(columns: [GridItem(.adaptive(minimum: 260), spacing: 10)], spacing: 10) {
                                ForEach(model.worlds.sorted { $0.modified > $1.modified }) { world in worldCard(world) }
                            }
                        }
                    }.fixedSize(horizontal: false, vertical: true)
                }
            } aside: {
                LauncherPanel(title: "WORLD STORAGE") {
                    Text(model.selectedProfileName).font(.system(size: 17, weight: .semibold))
                    Button(action: model.openBackups) { Label("Open backups", systemImage: "archivebox").frame(maxWidth: .infinity) }
                        .buttonStyle(MintButtonStyle())
                    if let path = model.contentPath { LauncherAction(title: "Open content folder", symbol: "folder") { model.reveal(path) } }
                    LauncherDivider()
                    LauncherNote("Close Minecraft before changing saves.").foregroundStyle(LauncherTheme.sand)
                    LauncherDetails(title: "Import & export") {
                        LauncherNote("Import worlds, packs, add-ons, templates and skins. World backups and exports use .mcworld archives; importing keeps the existing save.")
                    }
                }
            }
        }
    }
    private func worldCard(_ world: SavedWorld) -> some View {
        VStack(alignment: .leading, spacing: 0) {
            WorldArtwork(path: world.path).frame(height: 132).clipped()
            VStack(alignment: .leading, spacing: 12) {
                Text(world.name).font(.system(size: 16, weight: .bold)).lineLimit(1)
                Text(world.edition == "preview" ? "PREVIEW" : "RELEASE").font(.system(size: 8, weight: .bold)).foregroundStyle(LauncherTheme.mint)
                Text("Saved " + Date(timeIntervalSince1970: world.modified).formatted(date: .abbreviated, time: .shortened))
                    .font(.system(size: 8)).foregroundStyle(LauncherTheme.muted)
                HStack(spacing: 6) {
                    Button("BACK UP") { model.backupWorld(world) }.buttonStyle(MintButtonStyle()).disabled(!model.canOperate)
                    Spacer(minLength: 0)
                    Menu {
                        Button("Export .mcworld") { model.exportWorld(world) }.disabled(!model.canOperate)
                        Button("Reveal in Finder") { model.reveal(world.path) }
                    } label: { Image(systemName: "ellipsis").frame(width: 24, height: 24) }
                    .menuStyle(.borderlessButton).menuIndicator(.hidden).accessibilityLabel("Actions for " + world.name)
                }
            }.padding(15)
        }.background(LauncherTheme.surface).clipShape(RoundedRectangle(cornerRadius: LauncherLook.radius(19, 4)))
    }
}

struct WorldArtwork: View {
    let path: String
    var body: some View {
        GeometryReader { geometry in
            if let image = LauncherImages.load(path + "/world_icon.jpeg") {
                // scaledToFill reaches past the clip for clicks: the shape keeps them to the frame
                Image(nsImage: image).resizable().scaledToFill().frame(width: geometry.size.width, height: geometry.size.height).clipped()
                    .contentShape(Rectangle())
            } else {
                ZStack {
                    BlockLandscape()
                    LauncherAssetImage(.worldsBlock).frame(width: 42, height: 42)
                }
            }
        }.accessibilityHidden(true)
    }
}
