import SwiftUI

struct OnboardingStatus: Decodable {
    struct Rosetta: Decodable { let ready: Bool; let message: String? }
    let store: StoreStatus
    let storeScope: String
    let xodusAvailable: Bool
    let xboxLinked: Bool?
    let xboxPrepared: Bool?
    let rosetta: Rosetta
    func isSignedIn(unified: Bool) -> Bool {
        store.available && store.saved &&
            (!unified || (xboxLinked == true && xboxPrepared == true))
    }
    func isReady(unified: Bool) -> Bool { isSignedIn(unified: unified) && rosetta.ready }
}

enum OnboardingStep: Int, CaseIterable {
    case signIn, compatibility, ready
    var title: String {
        switch self { case .signIn: return "Microsoft sign-in"; case .compatibility: return "Your Mac"; case .ready: return "Ready to go" }
    }
    var subtitle: String {
        switch self {
        case .signIn: return "Connect the account that owns Minecraft."
        case .compatibility: return "Make sure everything can run smoothly."
        case .ready: return "Your next adventure starts here."
        }
    }
}

@MainActor
final class LauncherOnboardingModel: ObservableObject {
    private let defaults: UserDefaults
    @Published var step: OnboardingStep = .signIn
    @Published private(set) var snapshot: OnboardingStatus?
    @Published private(set) var working = false
    @Published private(set) var operation = ""
    @Published private(set) var message: String?
    @Published var agreedToRosetta = false

    init(defaults: UserDefaults = .standard) { self.defaults = defaults }

    func check(_ model: LauncherModel) async { await perform(["onboarding-status"], label: "Checking your setup…", model: model) }
    func signIn(_ model: LauncherModel) async {
        guard let snapshot else { return }
        await perform(["onboarding-login", "--expected-store-scope", snapshot.storeScope], label: "Finish signing in with Microsoft", model: model)
    }
    func installRosetta(_ model: LauncherModel) async {
        guard agreedToRosetta else { return }
        await perform(["install-rosetta", "--agree-to-license"], label: "Installing Rosetta…", model: model)
    }

    private func perform(_ arguments: [String], label: String, model: LauncherModel) async {
        guard !working, model.canOperate else { return }
        let profile = model.selectedProfileID
        working = true; operation = label; message = nil; model.busy = true
        defer { working = false; model.busy = false }
        do {
            let result = try await model.request(arguments, as: OnboardingStatus.self)
            guard profile == model.selectedProfileID else {
                snapshot = nil; step = .signIn
                message = "Your profile changed. Check setup again to continue."
                return
            }
            snapshot = result
            let signedIn = result.isSignedIn(unified: model.unifiedSignInEnabled)
            if !signedIn { step = .signIn }
            if step == .ready && !result.isReady(unified: model.unifiedSignInEnabled) {
                step = signedIn ? .compatibility : .signIn
            }
        } catch {
            let detail = error.localizedDescription.trimmingCharacters(in: .whitespacesAndNewlines)
            message = detail.isEmpty ? "Setup could not finish. Please try again." : detail
        }
    }

    func finish(_ model: LauncherModel) {
        guard snapshot?.isReady(unified: model.unifiedSignInEnabled) == true, !working else { return }
        defaults.set(true, forKey: "onboardingCompleted.v1")
        model.onboardingPresented = false
    }
}

struct LauncherOnboardingView: View {
    @EnvironmentObject private var model: LauncherModel
    @ObservedObject var setup: LauncherOnboardingModel
    @Environment(\.accessibilityReduceMotion) private var reduceMotion
    var finish: () -> Void
    @State private var showingHelp = false

    var body: some View {
        GeometryReader { geometry in
            ScrollView {
                VStack(alignment: .leading, spacing: geometry.size.width < 1100 ? 16 : 24) {
                    topBar
                    HStack(alignment: .center, spacing: geometry.size.width < 1100 ? 36 : 76) {
                        introduction.frame(maxWidth: .infinity, alignment: .leading)
                        setupCard.frame(width: geometry.size.width < 1100 ? 440 : 480)
                    }
                    footer
                }
                .padding(.horizontal, geometry.size.width < 1100 ? 40 : 64)
                .padding(.top, geometry.size.width < 1100 ? 28 : 38)
                .padding(.bottom, geometry.size.width < 1100 ? 18 : 24)
                .frame(maxWidth: 1220, minHeight: geometry.size.height, alignment: .center)
                .frame(maxWidth: .infinity)
            }.scrollIndicators(.hidden)
        }
        .animation(LauncherMotion.animation(reduceMotion: reduceMotion), value: setup.step)
        .animation(LauncherMotion.animation(reduceMotion: reduceMotion), value: signedIn)
        .task { await setup.check(model) }
    }

    private var topBar: some View {
        HStack(spacing: 12) {
            BedrockMark().frame(width: 30, height: 30)
            Text("Blockintosh").font(.system(size: 17, weight: .heavy))
            Spacer()
            Text("LET’S GET YOU SET UP").font(.system(size: 9, weight: .heavy)).tracking(1.8)
                .foregroundStyle(LauncherTheme.wallpaperSecondary)
        }
    }

    private var introduction: some View {
        VStack(alignment: .leading, spacing: 24) {
            HStack(spacing: 8) {
                Circle().fill(LauncherTheme.mint).frame(width: 6, height: 6)
                Text("MINECRAFT. MEET MAC.").font(.system(size: 9, weight: .heavy)).tracking(2)
            }.foregroundStyle(LauncherTheme.mint)
            Text(setup.step == .ready ? "Your world.\nYour Mac." : "A little setup.\nA lot of adventure.")
                .font(.system(size: 40, weight: .heavy)).tracking(-1.4).lineSpacing(-1)
                .fixedSize(horizontal: false, vertical: true)
            Text("Let’s get Minecraft Bedrock ready for your Mac. We’ll walk you through the important bits.")
                .font(.system(size: 13, weight: .medium)).foregroundStyle(LauncherTheme.text.opacity(0.58))
                .lineSpacing(5).frame(maxWidth: 320, alignment: .leading)
                .fixedSize(horizontal: false, vertical: true)
            VStack(alignment: .leading, spacing: 18) {
                ForEach(OnboardingStep.allCases, id: \.rawValue) { step in
                    HStack(spacing: 13) {
                        ZStack {
                            Circle().fill(step == setup.step ? LauncherTheme.mint : LauncherTheme.text.opacity(0.06))
                            if completed(step) {
                                Image(systemName: "checkmark").font(.system(size: 11, weight: .bold))
                            } else {
                                Text(String(step.rawValue + 1)).font(.system(size: 11, weight: .heavy, design: .monospaced))
                            }
                        }.foregroundStyle(step == setup.step ? LauncherTheme.onAccent : LauncherTheme.mint)
                            .frame(width: 30, height: 30)
                        VStack(alignment: .leading, spacing: 4) {
                            Text(step.title).font(.system(size: 12, weight: .bold))
                                .foregroundStyle(step == setup.step ? LauncherTheme.text : LauncherTheme.text.opacity(0.60))
                            Text(step.subtitle).font(.system(size: 10)).foregroundStyle(LauncherTheme.wallpaperSecondary)
                        }
                    }.accessibilityElement(children: .combine)
                        .accessibilityAddTraits(step == setup.step ? .isSelected : [])
                }
            }.padding(.top, 8)
        }.launcherEntrance()
    }

    private func completed(_ step: OnboardingStep) -> Bool {
        switch step {
        case .signIn: return setup.snapshot?.signedIn == true
        case .compatibility: return setup.snapshot?.rosetta.ready == true
        case .ready: return false
        }
    }

    private var setupCard: some View {
        VStack(alignment: .leading, spacing: 16) {
            HStack {
                Text("QUICK SETUP").font(.system(size: 8, weight: .heavy)).tracking(1.7).foregroundStyle(LauncherTheme.muted)
                Spacer()
                Text(String(format: "%02d / 03", setup.step.rawValue + 1))
                    .font(.system(size: 9, weight: .bold, design: .monospaced)).foregroundStyle(LauncherTheme.mint)
            }
            VStack(alignment: .leading, spacing: 16) {
                switch setup.step {
                case .signIn: signInContent
                case .compatibility: compatibilityContent
                case .ready: readyContent
                }
            }.id(setup.step).launcherTransition()
            if let message = setup.message {
                Label(message, systemImage: "exclamationmark.circle")
                    .font(.system(size: 11, weight: .medium)).foregroundStyle(LauncherTheme.sand)
                    .fixedSize(horizontal: false, vertical: true).textSelection(.enabled)
            }
            actions
            HStack(spacing: 8) {
                ForEach(OnboardingStep.allCases, id: \.rawValue) { step in
                    Capsule().fill(step.rawValue <= setup.step.rawValue ? LauncherTheme.mint : LauncherTheme.text.opacity(0.10)).frame(height: 3)
                }
            }.accessibilityHidden(true)
        }
        .padding(24)
        .background(LauncherTheme.surface, in: RoundedRectangle(cornerRadius: 23))
        .padding(9).background(LauncherTheme.frame, in: RoundedRectangle(cornerRadius: 32))
        .overlay(RoundedRectangle(cornerRadius: 32).strokeBorder(LauncherTheme.border))
        .launcherEntrance(delay: 0.07)
    }

    private var signInContent: some View {
        Group {
            HStack {
                ZStack {
                    RoundedRectangle(cornerRadius: 18).fill(LauncherTheme.text.opacity(0.04))
                    MicrosoftSetupMark().padding(17)
                }.frame(width: 64, height: 64)
                Spacer()
                statusPill(signedIn ? "CONNECTED" : "REQUIRED", verified: signedIn)
            }
            VStack(alignment: .leading, spacing: 9) {
                Text(signedIn ? "You’re signed in." : (model.unifiedSignInEnabled
                     ? "Sign in to Microsoft." : "Sign in to Microsoft Store."))
                    .font(.system(size: 26, weight: .heavy)).tracking(-0.7)
                Text(signedIn
                     ? (model.unifiedSignInEnabled
                        ? "Your Store and Xbox sign-in are saved together. Continue to your Mac’s setup."
                        : "Your Microsoft Store credentials are saved. You can continue to your Mac’s setup.")
                     : (model.unifiedSignInEnabled
                        ? "Use the Microsoft account that owns Minecraft. One sign-in connects the Store and Xbox."
                        : "Use the Microsoft account that owns Minecraft. Xbox sign-in can use a different account."))
                    .font(.system(size: 12)).foregroundStyle(LauncherTheme.muted).lineSpacing(4)
            }
            if LauncherRelease.hasUnifiedAuthEngine {
                Toggle(isOn: $model.unifiedSignInEnabled) {
                    VStack(alignment: .leading, spacing: 4) {
                        Text("Use one sign-in for Store + Xbox").font(.system(size: 11, weight: .semibold))
                        Text(model.unifiedSignInEnabled
                             ? "Turn off to connect Store and Xbox accounts separately."
                             : "Turn on to connect both with the same Microsoft account.")
                            .font(.system(size: 10)).foregroundStyle(LauncherTheme.muted)
                    }
                }.toggleStyle(.switch).disabled(setup.working || !model.canOperate)
            }
            VStack(alignment: .leading, spacing: 12) {
                instruction("1", title: "Open Microsoft sign-in", detail: "A separate sign-in window will appear.")
                instruction("2", title: "Use the account that owns Minecraft",
                            detail: model.unifiedSignInEnabled
                                ? "This connects Store licensing and Xbox online play."
                                : "Finish every prompt. Xbox can be connected separately later.")
                instruction("3", title: "Come back here", detail: "We’ll confirm your sign-in was saved before you continue.")
            }.padding(14).frame(maxWidth: .infinity, alignment: .leading)
                .background(LauncherTheme.frame.opacity(0.38), in: RoundedRectangle(cornerRadius: 15))
            if setup.working { workingStatus }
            else if setup.snapshot?.xodusAvailable == false {
                note("Microsoft sign-in components are missing. Reinstall Blockintosh to sign in.", symbol: "exclamationmark.circle")
            } else {
                note(model.unifiedSignInEnabled
                     ? "The same Microsoft account connects Store licensing and Xbox online play."
                     : "Xbox online sign-in is separate. You can add it in Accounts after setup.", symbol: "info.circle")
            }
        }
    }

    private var compatibilityContent: some View {
        Group {
            HStack {
                setupIcon("desktopcomputer", verified: setup.snapshot?.rosetta.ready == true)
                Spacer()
                statusPill(setup.snapshot?.rosetta.ready == true ? "READY" : "ONE MORE THING", verified: setup.snapshot?.rosetta.ready == true)
            }
            VStack(alignment: .leading, spacing: 9) {
                Text(setup.snapshot?.rosetta.ready == true ? "Your Mac checks out." : "A small install. A big help.")
                    .font(.system(size: 26, weight: .heavy)).tracking(-0.7)
                Text(setup.snapshot?.rosetta.ready == true
                     ? "Your Mac can run the launcher’s Intel game runtime. There’s nothing else to install here."
                     : "Rosetta lets your Apple silicon Mac run the Intel game runtime used by Minecraft.")
                    .font(.system(size: 12)).foregroundStyle(LauncherTheme.muted).lineSpacing(4)
            }
            HStack(spacing: 13) {
                Image(systemName: setup.snapshot?.rosetta.ready == true ? "checkmark.circle.fill" : "cpu")
                    .font(.system(size: 26)).foregroundStyle(LauncherTheme.mint)
                VStack(alignment: .leading, spacing: 5) {
                    Text("Game runtime compatibility").font(.system(size: 12, weight: .bold))
                    Text(setup.snapshot?.rosetta.ready == true ? "Execution check passed" : "Rosetta 2 is needed")
                        .font(.system(size: 11)).foregroundStyle(LauncherTheme.muted)
                }
            }.padding(20).frame(maxWidth: .infinity, alignment: .leading)
                .background(LauncherTheme.frame.opacity(0.38), in: RoundedRectangle(cornerRadius: 15))
            if setup.snapshot?.rosetta.ready != true {
                if let message = setup.snapshot?.rosetta.message, !message.contains("Rosetta 2 is required") {
                    note(message, symbol: "exclamationmark.circle")
                }
                Toggle(isOn: $setup.agreedToRosetta) {
                    Text("I agree to Apple’s software license for Rosetta.").font(.system(size: 11))
                }.toggleStyle(.checkbox).disabled(setup.working)
                Link("Read Apple’s software license", destination: URL(string: "https://www.apple.com/legal/sla/")!)
                    .font(.system(size: 10)).foregroundStyle(LauncherTheme.mint)
                note("macOS may ask for an administrator password. Keep Blockintosh open while installation finishes.", symbol: "lock.shield")
            }
            if setup.working { workingStatus }
        }
    }

    private var readyContent: some View {
        Group {
            HStack {
                setupIcon("checkmark", verified: true)
                Spacer()
                statusPill("ALL SET", verified: true)
            }
            VStack(alignment: .leading, spacing: 9) {
                Text("Let’s make some worlds.").font(.system(size: 28, weight: .heavy)).tracking(-0.8)
                Text(model.installed.isEmpty ? "Your sign-in is saved and your Mac is ready. Next, choose a Minecraft build to install." : "Your sign-in is saved and your Mac is ready. Your installed builds are waiting for you.")
                    .font(.system(size: 12)).foregroundStyle(LauncherTheme.muted).lineSpacing(4)
            }
            HStack(spacing: 20) {
                LauncherAssetImage(.minecraftBlock).frame(width: 76, height: 90)
                VStack(alignment: .leading, spacing: 12) {
                    Label("Microsoft Store connected", systemImage: "checkmark.circle.fill")
                    Label("Mac compatibility checked", systemImage: "checkmark.circle.fill")
                }.font(.system(size: 11, weight: .medium)).foregroundStyle(LauncherTheme.mint)
            }.padding(18).frame(maxWidth: .infinity, alignment: .leading)
                .background(LauncherTheme.frame.opacity(0.38), in: RoundedRectangle(cornerRadius: 15))
            note(model.unifiedSignInEnabled
                 ? "Minecraft checks your Store license when you download or play. Xbox uses the same Microsoft sign-in."
                 : "Minecraft checks your Store license when you download or play. Xbox online play can use another account.",
                 symbol: "checkmark.shield")
        }
    }

    private var actions: some View {
        VStack(spacing: 12) {
            Button(action: primaryAction) {
                HStack(spacing: 9) {
                    Text(primaryTitle)
                    Image(systemName: setup.step == .signIn && !signedIn ? "arrow.up.right" : "arrow.right")
                }.frame(maxWidth: .infinity).padding(.vertical, 7)
            }.buttonStyle(MintButtonStyle()).disabled(!primaryEnabled)
            HStack {
                if setup.step != .signIn {
                    Button("Back") { setup.step = setup.step == .ready ? .compatibility : .signIn }
                        .disabled(setup.working)
                } else {
                    Button(showingHelp ? "Hide help" : "Having trouble signing in?") { showingHelp.toggle() }
                        .disabled(setup.working)
                }
                Spacer()
                Button("Check again") { Task { await setup.check(model) } }.disabled(setup.working || !model.canOperate)
            }.font(.system(size: 10, weight: .medium)).buttonStyle(.plain).foregroundStyle(LauncherTheme.muted)
            if showingHelp && setup.step == .signIn {
                Text("Keep the Microsoft window open through every prompt. Closing it early may leave sign-in unfinished. If it closes without connecting, try again. For multiple accounts, use the same account that owns Minecraft for Windows.")
                    .font(.system(size: 11)).foregroundStyle(LauncherTheme.muted).lineSpacing(3)
            }
        }
    }

    private var primaryTitle: String {
        if setup.working { return setup.operation == "Checking your setup…" ? "CHECKING…" : "WAITING FOR SETUP…" }
        switch setup.step {
        case .signIn: return signedIn ? "CONTINUE" : "SIGN IN WITH MICROSOFT"
        case .compatibility: return setup.snapshot?.rosetta.ready == true ? "CONTINUE" : "INSTALL ROSETTA"
        case .ready: return model.installed.isEmpty ? "CHOOSE A MINECRAFT BUILD" : "OPEN LAUNCHER"
        }
    }
    private var primaryEnabled: Bool {
        guard !setup.working, model.canOperate, let snapshot = setup.snapshot else { return false }
        switch setup.step {
        case .signIn: return snapshot.isSignedIn(unified: model.unifiedSignInEnabled) || snapshot.xodusAvailable
        case .compatibility: return snapshot.rosetta.ready || setup.agreedToRosetta
        case .ready: return snapshot.isReady(unified: model.unifiedSignInEnabled)
        }
    }
    private func primaryAction() {
        switch setup.step {
        case .signIn:
            if signedIn { setup.step = .compatibility }
            else { Task { await setup.signIn(model) } }
        case .compatibility:
            if setup.snapshot?.rosetta.ready == true { setup.step = .ready }
            else { Task { await setup.installRosetta(model) } }
        case .ready:
            setup.finish(model); finish()
        }
    }

    private var signedIn: Bool {
        setup.snapshot?.isSignedIn(unified: model.unifiedSignInEnabled) == true
    }

    private var footer: some View {
        HStack {
            note("Your sign-in stays in macOS Keychain.", symbol: "lock.fill")
            Spacer()
            Button("Set up later") { model.onboardingPresented = false }
                .buttonStyle(.plain).font(.system(size: 10, weight: .medium)).foregroundStyle(LauncherTheme.muted)
                .disabled(setup.working || model.busy)
                .help("Explore the launcher. Sign-in is required before downloading or playing. Setup returns next time.")
        }
    }
    private var workingStatus: some View {
        HStack(spacing: 10) {
            ProgressView().controlSize(.small)
            Text(setup.operation + (setup.operation.contains("Microsoft") ? ". Keep its window open until all prompts finish." : ""))
                .font(.system(size: 11)).foregroundStyle(LauncherTheme.mint).fixedSize(horizontal: false, vertical: true)
        }
    }
    private func instruction(_ number: String, title: String, detail: String) -> some View {
        HStack(alignment: .top, spacing: 12) {
            Text(number).font(.system(size: 9, weight: .bold, design: .monospaced))
                .foregroundStyle(LauncherTheme.mint).frame(width: 19, height: 19)
                .background(LauncherTheme.mint.opacity(0.08), in: Circle())
            VStack(alignment: .leading, spacing: 4) {
                Text(title).font(.system(size: 11, weight: .semibold))
                Text(detail).font(.system(size: 10)).foregroundStyle(LauncherTheme.muted).lineSpacing(2)
            }
        }
    }
    private func note(_ text: String, symbol: String) -> some View {
        Label(text, systemImage: symbol).font(.system(size: 10)).foregroundStyle(LauncherTheme.muted)
            .lineSpacing(3).fixedSize(horizontal: false, vertical: true)
    }
    private func statusPill(_ text: String, verified: Bool) -> some View {
        HStack(spacing: 5) {
            Image(systemName: verified ? "checkmark.circle.fill" : "circle.dotted")
            Text(text).tracking(1)
        }.font(.system(size: 8, weight: .heavy)).foregroundStyle(verified ? LauncherTheme.mint : LauncherTheme.sand)
            .padding(.horizontal, 11).padding(.vertical, 8)
            .background((verified ? LauncherTheme.mint : LauncherTheme.sand).opacity(0.08), in: Capsule())
    }
    private func setupIcon(_ symbol: String, verified: Bool) -> some View {
        Image(systemName: symbol).font(.system(size: 27, weight: .medium)).foregroundStyle(LauncherTheme.mint)
            .frame(width: 64, height: 64).background(LauncherTheme.mint.opacity(verified ? 0.10 : 0.04), in: RoundedRectangle(cornerRadius: 18))
    }
}

private struct MicrosoftSetupMark: View {
    private let colors: [Color] = [Color(red: 0.96, green: 0.31, blue: 0.14), Color(red: 0.50, green: 0.73, blue: 0.0),
                                  Color(red: 0.0, green: 0.64, blue: 0.94), Color(red: 1.0, green: 0.73, blue: 0.0)]
    var body: some View {
        LazyVGrid(columns: [GridItem(.flexible(), spacing: 3), GridItem(.flexible(), spacing: 3)], spacing: 3) {
            ForEach(colors.indices, id: \.self) { index in Rectangle().fill(colors[index]).aspectRatio(1, contentMode: .fit) }
        }.accessibilityHidden(true)
    }
}
