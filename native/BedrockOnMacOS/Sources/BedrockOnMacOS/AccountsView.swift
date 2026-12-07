import SwiftUI

struct AccountsPage: View {
    @EnvironmentObject var model: LauncherModel
    @ObservedObject private var java = JavaEditionModel.shared
    @State private var editingLocal: JavaAccount?
    var body: some View {
        LauncherPageShell(title: "Your accounts",
                          subtitle: model.unifiedSignInEnabled
                              ? "One Microsoft sign-in · Store licensing + Xbox online play"
                              : "Xbox online play · Microsoft Store licensing") {
            Button { model.signInXbox() } label: {
                Label(model.unifiedSignInEnabled ? "ADD MICROSOFT ACCOUNT" : "ADD XBOX ACCOUNT",
                      systemImage: "plus.circle.fill")
            }
                .buttonStyle(MintButtonStyle()).disabled(!model.canOperate)
            Button("Play offline") { model.selectAccount("offline") }.disabled(!model.canOperate)
        } content: {
            LauncherColumns {
                DashboardSection(title: "SAVED ACCOUNTS") {
                    DashboardFrame {
                        if model.accounts.isEmpty && java.accounts.accounts.isEmpty {
                            LauncherEmpty(title: model.unifiedSignInEnabled
                                          ? "Connect your Microsoft account" : "Connect an Xbox account",
                                          message: model.unifiedSignInEnabled
                                              ? "One sign-in connects Microsoft Store licensing and Xbox online play."
                                              : "Sign in to Xbox here for online play and friends. Microsoft Store licensing is managed separately for each profile.",
                                          symbol: "person.crop.circle")
                        } else {
                            LazyVGrid(columns: [GridItem(.adaptive(minimum: 260), spacing: 10)], spacing: 10) {
                                ForEach(model.accounts) { account in accountCard(account) }
                                ForEach(java.accounts.accounts) { account in javaCard(account) }
                            }
                        }
                    }.fixedSize(horizontal: false, vertical: true)
                }
            } aside: {
                VStack(spacing: 20) {
                    if model.xboxSigningIn { signInPanel }
                    else {
                        LauncherPanel(title: "PLAYING AS") {
                            HStack(spacing: 12) {
                                PlayerPortrait(name: model.effectiveAccountName, imagePath: model.playerImagePath, skin: model.showingSkin, size: 46, online: model.xbox.linked)
                                VStack(alignment: .leading, spacing: 5) {
                                    Text(model.effectiveAccountName).font(.system(size: 16, weight: .semibold)).lineLimit(1)
                                    LauncherNote(model.selectedProfileName)
                                }
                            }
                            LauncherDivider()
                            LauncherToggle(title: "Show me online", detail: "Share Minecraft presence on the next launch. Offline play keeps presence off.",
                                           isOn: Binding(get: { model.xboxPresence }, set: model.setXboxPresence)).disabled(!model.canOperate)
                            if !model.xboxMessage.isEmpty { LauncherNote(model.xboxMessage) }
                            LauncherDetails(title: "Account details") {
                                LauncherDetail(title: "Global selection", value: model.globalAccount?.name ?? "Offline")
                                LauncherNote(model.unifiedSignInEnabled
                                             ? "Microsoft Store licensing and Xbox online play use one sign-in."
                                             : "Xbox online play and Microsoft Store licensing use separate sign-ins. Store licensing is configured per profile.")
                                LauncherNote("Profiles can follow the global account, select another saved account or play offline.")
                                LauncherNote(model.showingSkin ? "Showing this profile’s selected classic skin." : "Xbox pictures are cached after sign-in. A selected classic skin appears when its texture is available locally.")
                            }
                            JavaAccountsPanel()
                            LauncherPanel(title: "MICROSOFT STORE") {
                                Text(model.store.label).font(.system(size: 12, weight: .semibold)).foregroundStyle(LauncherTheme.text)
                                if model.unifiedSignInEnabled {
                                    LauncherNote("Store access for " + model.selectedProfileName + " uses the same Microsoft sign-in as Xbox. Use Add Microsoft Account above to connect or refresh it.")
                                } else {
                                    LauncherNote("Store access for " + model.selectedProfileName + " only. Xbox sign-in is managed separately above.")
                                    Button(model.store.saved ? "REFRESH STORE SIGN-IN" : "SIGN IN TO MICROSOFT STORE") {
                                        model.signInStore(profile: model.selectedProfileID)
                                    }.buttonStyle(MintButtonStyle()).disabled(!model.canOperate)
                                }
                            }
                        }
                    }
                }
            }
        }.sheet(item: $editingLocal) { account in JavaLocalProfileSheet(account: account) }
            .task { await model.refreshAccountPictures() }
    }
    private func accountCard(_ account: SavedXboxAccount) -> some View {
        LauncherTile(selected: account.id == model.globalAccountID) {
            HStack {
                PlayerPortrait(name: account.name, imagePath: account.avatarPath, size: 54, online: account.linked)
                Spacer()
                Menu {
                    Button(model.unifiedSignInEnabled ? "Refresh Microsoft sign-in" : "Refresh Xbox sign-in") {
                        model.signInXbox(account: account.id)
                    }.disabled(!model.canOperate)
                    Button("Refresh gamerpic") { Task { await model.refreshAccountPictures(force: true, accountID: account.id) } }
                    Button(model.unifiedSignInEnabled ? "Remove Microsoft account" : "Remove Xbox account", role: .destructive) {
                        model.removeXboxAccount(account.id)
                    }.disabled(!model.canOperate)
                } label: { Image(systemName: "ellipsis").frame(width: 20, height: 24) }
                .menuStyle(.borderlessButton).menuIndicator(.hidden).accessibilityLabel("Actions for " + account.name)
            }
            Text(account.name).font(.system(size: 18, weight: .bold)).lineLimit(1)
            Text(account.needsSignIn == true ? "SIGN IN AGAIN FOR 0.7.0"
                 : account.linked ? (account.prepared ? "READY FOR ONLINE PLAY" : "SAVED · REFRESHES ON PLAY") : "SIGN-IN NEEDED").font(.system(size: 7, weight: .heavy)).tracking(1).foregroundStyle(LauncherTheme.muted)
            if account.needsSignIn == true {
                LauncherNote("Sign in again to reconnect this Xbox account. Your profiles and worlds stay as they are.")
            }
            HStack {
                if account.needsSignIn == true {
                    Button("SIGN IN AGAIN") { model.signInXbox(account: account.id) }
                        .buttonStyle(MintButtonStyle()).disabled(!model.canOperate)
                } else {
                    Button(account.id == model.globalAccountID ? "SELECTED" : "SELECT ACCOUNT") { model.selectAccount(account.id) }
                        .buttonStyle(MintButtonStyle()).disabled(!model.canOperate)
                }
                Spacer(minLength: 0)
            }.padding(.top, 8)
            Rectangle().fill(LauncherTheme.text.opacity(0.07)).frame(height: 1).padding(.vertical, 3)
        }
    }
    // a Java Edition sign-in: its own square beside the Microsoft accounts, chosen separately for Java Edition
    private func javaCard(_ account: JavaAccount) -> some View {
        let selected = account.id == java.accounts.selected
        return LauncherTile(selected: selected) {
            HStack {
                // a local profile wears its own skin file; a signed-in account fetches its face by UUID
                JavaPortrait(name: account.name, uuid: account.local ? nil : account.uuid,
                             skinPath: account.local ? account.skin : nil, size: 54)
                Spacer()
                Menu {
                    if account.local {
                        Button("Edit username or skin…") { editingLocal = account }
                    } else {
                        Button("Sign in again") { java.signIn() }.disabled(java.signingIn)
                    }
                    Button(account.local ? "Remove local profile" : "Sign out of Java Edition", role: .destructive) {
                        Task {
                            if account.local { await java.deleteLocalProfile(account) }
                            else { await java.signOut(account) }
                        }
                    }
                } label: { Image(systemName: "ellipsis").frame(width: 20, height: 24) }
                .menuStyle(.borderlessButton).menuIndicator(.hidden).accessibilityLabel("Actions for " + account.name)
            }
            Text(account.name).font(.system(size: 18, weight: .bold)).lineLimit(1)
            Text(account.local
                  ? "LOCAL PROFILE"
                  : "JAVA EDITION" + (account.gamertag.map { " · XBOX: " + $0.uppercased() } ?? ""))
                .font(.system(size: 7, weight: .heavy)).tracking(1).foregroundStyle(LauncherTheme.muted)
            HStack {
                Button(selected ? "SELECTED" : "USE FOR JAVA EDITION") { Task { await java.selectAccount(account) } }
                    .buttonStyle(MintButtonStyle()).disabled(selected)
                Spacer(minLength: 0)
            }.padding(.top, 8)
            Rectangle().fill(LauncherTheme.text.opacity(0.07)).frame(height: 1).padding(.vertical, 3)
        }
    }
    private var signInPanel: some View {
        LauncherPanel(title: model.unifiedSignInEnabled ? "MICROSOFT SIGN-IN" : "XBOX SIGN-IN") {
            LauncherNote(model.xboxMessage)
            if let code = model.xboxCode {
                Text(code).font(.system(size: 27, weight: .bold, design: .monospaced)).tracking(2).textSelection(.enabled)
                    .frame(maxWidth: .infinity).padding(.vertical, 16).background(LauncherTheme.frame.opacity(0.4), in: RoundedRectangle(cornerRadius: LauncherLook.radius(13, 4)))
                Button("OPEN MICROSOFT", action: model.openXboxSignIn).buttonStyle(MintButtonStyle())
                HStack { Button("Copy code", action: model.copyXboxCode); Button("Cancel", action: model.cancelXboxSignIn) }
                if let deadline = model.xboxExpires { LauncherNote("Expires at " + deadline.formatted(date: .omitted, time: .shortened)) }
            } else {
                ProgressView().controlSize(.small)
                Button("Cancel sign-in", action: model.cancelXboxSignIn)
            }
        }
    }
}
