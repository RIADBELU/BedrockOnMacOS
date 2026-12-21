import AppKit
import SwiftUI

/* The iOS edition (Blockintosh Native): the player's own Minecraft for iOS, run natively as a Mac Catalyst app.
 * Each kept copy is a build in the library (scripts/launcher_service.py lists it), selected, played and deleted like
 * the Windows builds. Install a build → iOS guides the one-time setup (ipsw, this Mac's App Store authorization, the
 * Apple Account sign-in) and, once it is done, gets Minecraft. The backend is scripts/launcher_ios.py. Built from the
 * shared launcher components, so the new and classic looks both apply. */

struct IOSStatus: Decodable, Equatable {
    let enabled: Bool
    let brew: String?
    let ipsw: String?
    let ipswVersion: String?
    let ipswTap: String?
    let ipswReady: Bool
    let ipswStep: String?
    let authorized: Bool
    let signedIn: Bool
    /// The first setup step still to do ("install", "authorize", "signin"), or nil once setup is done
    let setupStep: String?
    let runtimeReady: Bool
    let running: Bool
    let storeFront: String
    /// Display & performance for the game (BlockintoshFramePacing.mm): VSync (on when absent) and the frame limit
    var vsync: Bool? = nil
    var frameLimit: Int? = nil
}

private struct IOSEvent: Decodable {
    let type: String
    let stage: String?
    let done: Double?
    let total: Double?
    let message: String?
    let reason: String?
    let need: String?
    let version: String?
}

@MainActor
final class IOSEditionModel: ObservableObject {
    private weak var model: LauncherModel?
    @Published private(set) var status: IOSStatus?
    @Published private(set) var busy = false
    @Published private(set) var stage: String?
    @Published private(set) var fraction: Double?
    @Published private(set) var detail = ""
    @Published var error: String?
    /// Why the last setup step failed, for its own guidance ("app-store", "credentials", ...)
    @Published private(set) var errorReason: String?
    /// Apple asked the sign-in for a verification code
    @Published private(set) var needsCode = false
    @Published var storeFront = "US"
    private var process: Process?
    private var input: FileHandle?
    private var activation: NSObjectProtocol?
    private var watching: Task<Void, Never>?

    static let storeFronts = ["US", "GB", "CA", "AU", "NZ", "IE", "DE", "AT", "CH", "FR", "BE", "NL", "IT", "ES", "PT",
                              "SE", "NO", "DK", "FI", "PL", "CZ", "BR", "MX", "JP", "KR", "TR", "IN"]

    init(model: LauncherModel) {
        self.model = model
        // A step finished outside the launcher (Terminal, the App Store): look again when the player comes back.
        activation = NotificationCenter.default.addObserver(forName: NSApplication.didBecomeActiveNotification, object: nil,
                                                            queue: .main) { [weak self] _ in
            Task { @MainActor in await self?.refresh() }
        }
    }

    var enabled: Bool { status?.enabled ?? false }

    func refresh() async {
        guard let model, !busy else { return }
        do {
            let task = try model.backendProcess(script: "launcher_ios.py", ["status"])
            let data: Data = try await Task.detached {
                let output = Pipe()
                task.standardOutput = output
                task.standardError = Pipe()
                try task.run()
                let data = output.fileHandleForReading.readDataToEndOfFile()
                task.waitUntilExit()
                guard task.terminationStatus == 0 else {
                    throw NSError(domain: "iOS", code: Int(task.terminationStatus),
                                  userInfo: [NSLocalizedDescriptionKey: "The iOS edition's status couldn't be read."])
                }
                return data
            }.value
            let fresh = try JSONDecoder().decode(IOSStatus.self, from: data)
            if status == nil || status?.storeFront != fresh.storeFront { storeFront = fresh.storeFront }
            status = fresh
            if !fresh.enabled { model.iosSelected = false }
            watchWhileRunning()
        } catch {
            self.error = error.localizedDescription
        }
    }

    /// While the game runs, notice when it closes.
    private func watchWhileRunning() {
        guard status?.running == true, watching == nil else { return }
        watching = Task { [weak self] in
            while !Task.isCancelled {
                try? await Task.sleep(for: .seconds(4))
                guard let self else { return }
                await self.refresh()
                if self.status?.running != true { await self.model?.refresh(); break }
            }
            self?.watching = nil
        }
    }

    func setEnabled(_ on: Bool) {
        run(["setting", "--enabled", on ? "on" : "off"], label: on ? "Turning on the iOS edition" : "Turning off the iOS edition")
        if !on { model?.iosSelected = false }
    }

    /// Settings → Display & performance's VSync and Frame limit, for an iOS edition build
    func setFramePacing(vsync: Bool, fps: Int) {
        run(["frame-pacing", "--vsync", vsync ? "on" : "off", "--fps", String(fps)], label: "Saving frame pacing for Minecraft for iOS")
    }

    // Setup

    func installIPSW() { run(["install-ipsw"], label: "Installing ipsw from blacktop/tap", stage: "install") }
    func authorize() { run(["authorize"], label: "Authorizing this Mac for ipsw", stage: "authorize") }
    func openTerminal(_ step: String) { run(["terminal", "--step", step], label: "Opening Terminal") }
    func openAppStore() { NSWorkspace.shared.open(URL(fileURLWithPath: "/System/Applications/App Store.app")) }
    func openHomebrew() { NSWorkspace.shared.open(URL(string: "https://brew.sh")!) }

    /// Signs ipsw in. The account and password go to the backend on standard input, once, and are not kept here.
    func signIn(account: String, password: String) {
        guard !account.isEmpty, !password.isEmpty else { return }
        needsCode = false
        let pipe = Pipe()
        run(["signin"], label: "Signing in to your Apple Account for downloads", stage: "signin", input: pipe)
        send(["account": account, "password": password])
    }

    func submitCode(_ code: String) {
        guard needsCode, !code.isEmpty else { return }
        needsCode = false
        send(["code": code])
    }

    private func send(_ answer: [String: String]) {
        guard let input, var line = try? JSONSerialization.data(withJSONObject: answer) else { return }
        line.append(10)
        try? input.write(contentsOf: line)
        line.resetBytes(in: 0..<line.count)
    }

    // Getting Minecraft

    func getMinecraft() {
        run(["acquire", "--store-front", storeFront], label: "Getting Minecraft for iOS", stage: "download")
    }

    func importIPA() {
        let panel = NSOpenPanel()
        panel.title = "Import Minecraft for iOS"
        panel.message = "Choose a decrypted Minecraft IPA you own. Blockintosh checks it and adds it to your library."
        panel.allowedContentTypes = [.init(filenameExtension: "ipa") ?? .data]
        panel.allowsMultipleSelection = false
        guard panel.runModal() == .OK, let url = panel.url else { return }
        run(["import", "--file", url.path], label: "Importing Minecraft for iOS", stage: "check")
    }

    // Playing (from the library's selected build: LauncherModel.launchMinecraft and quitGame)

    func play(_ build: InstalledBuild) {
        let prepared = FileManager.default.fileExists(atPath: (build.path as NSString).deletingLastPathComponent
            .replacingOccurrences(of: "/ipas", with: "/apps") + "/\(build.version)/prepared.json")
        run(["play", "--version", build.version], label: "Starting Minecraft \(build.version) for iOS",
            stage: prepared ? "launch" : "prepare")
    }

    func stop() {
        guard !busy else { return }
        run(["stop"], label: "Closing Minecraft for iOS")
    }

    private func run(_ arguments: [String], label: String, stage initial: String? = nil, input pipe: Pipe? = nil) {
        guard let model, !busy else { return }
        do {
            let task = try model.backendProcess(script: "launcher_ios.py", arguments)
            let output = Pipe()
            task.standardOutput = output
            task.standardError = output
            if let pipe { task.standardInput = pipe; input = pipe.fileHandleForWriting }
            busy = true; stage = initial; fraction = nil; detail = ""; error = nil; errorReason = nil
            model.appendActivity("\n› " + label + "\n")
            let lines = LineSplitter()
            output.fileHandleForReading.readabilityHandler = { [weak self] handle in
                let data = handle.availableData
                guard !data.isEmpty else { handle.readabilityHandler = nil; return }
                let complete = lines.append(data)
                guard !complete.isEmpty else { return }
                Task { @MainActor in complete.forEach { self?.handle($0) } }
            }
            task.terminationHandler = { [weak self] finished in
                let rest = lines.flush()
                Task { @MainActor in
                    guard let self else { return }
                    rest.forEach { self.handle($0) }
                    try? self.input?.close()
                    self.input = nil
                    self.process = nil
                    self.busy = false
                    self.stage = nil
                    self.fraction = nil
                    self.needsCode = false
                    if finished.terminationStatus != 0 && self.error == nil {
                        self.error = "\(label) failed. See Activity for details."
                    }
                    await self.refresh()
                    // A new or removed copy, or the game starting or stopping, changes the library and Play.
                    await self.model?.refresh()
                }
            }
            process = task
            try task.run()
        } catch {
            busy = false; stage = nil
            self.error = error.localizedDescription
        }
    }

    private func handle(_ line: String) {
        if line.hasPrefix("{"), let event = try? JSONDecoder().decode(IOSEvent.self, from: Data(line.utf8)) {
            switch event.type {
            case "ios-stage":
                stage = event.stage; fraction = nil; detail = ""
            case "ios-progress":
                if let done = event.done, let total = event.total, total > 0 {
                    fraction = done / total
                    detail = ByteCountFormatter.string(fromByteCount: Int64(done), countStyle: .file) + " of "
                        + ByteCountFormatter.string(fromByteCount: Int64(total), countStyle: .file)
                }
            case "ios-signin":
                needsCode = event.need == "code"
            case "ios-error":
                error = event.message; errorReason = event.reason
            default:
                break
            }
            return
        }
        model?.appendActivity(line + "\n")
    }

    var stageTitle: String {
        switch stage {
        case "install": "INSTALLING IPSW"
        case "authorize": "WAITING FOR macOS"
        case "signin": needsCode ? "VERIFICATION CODE" : "SIGNING IN"
        case "download": fraction.map { "DOWNLOADING · \(Int($0 * 100))%" } ?? "DOWNLOADING"
        case "decrypt": "DECRYPTING"
        case "check": "CHECKING"
        case "keep": "ADDING TO YOUR LIBRARY"
        case "prepare": "PREPARING FOR THIS MAC"
        case "launch": "STARTING"
        default: "WORKING"
        }
    }

    var stageDetail: String {
        if !detail.isEmpty { return detail }
        switch stage {
        case "install": return "Homebrew is installing ipsw"
        case "authorize": return "Approve in the administrator dialog"
        case "signin": return needsCode ? "Enter the code Apple sent you" : "Talking to Apple"
        case "download": return "From the App Store, with your Apple Account"
        case "decrypt": return "With this Mac's App Store authorization"
        case "check": return "Every part must be decrypted arm64"
        case "prepare": return "Converting to a Mac app, once per version"
        default: return ""
        }
    }
}

/// Splits streamed output into whole lines across reads.
private final class LineSplitter: @unchecked Sendable {
    private var buffer = Data()
    private let lock = NSLock()
    func append(_ data: Data) -> [String] {
        lock.lock(); defer { lock.unlock() }
        buffer.append(data)
        var lines: [String] = []
        while let newline = buffer.firstIndex(of: 10) {
            lines.append(String(decoding: buffer[buffer.startIndex..<newline], as: UTF8.self))
            buffer.removeSubrange(buffer.startIndex...newline)
        }
        return lines
    }
    func flush() -> [String] {
        lock.lock(); defer { lock.unlock() }
        guard !buffer.isEmpty else { return [] }
        let line = String(decoding: buffer, as: UTF8.self)
        buffer.removeAll()
        return [line]
    }
}

// MARK: - Install a build: the iOS choice and panel

/// The iOS choice beside RELEASE, PREVIEW and WIN 10, once the experiment is on.
struct IOSEditionChoice: View {
    @EnvironmentObject private var model: LauncherModel
    @ObservedObject var ios: IOSEditionModel
    var body: some View {
        if ios.enabled {
            LauncherChoice(title: "iOS", selected: model.iosSelected) { model.iosSelected = true }
        }
    }
}

/// Install a build → iOS: the guided setup until it is done, then getting Minecraft. Kept copies are builds in the
/// library beside this panel, not listed here.
struct IOSEditionPanel: View {
    @EnvironmentObject private var model: LauncherModel
    @ObservedObject var ios: IOSEditionModel
    @State private var account = ""
    @State private var password = ""
    @State private var code = ""

    var body: some View {
        VStack(alignment: .leading, spacing: 16) {
            if let status = ios.status {
                if let step = status.setupStep {
                    setup(status, step: step)
                } else {
                    acquisition(status)
                }
            } else {
                HStack(spacing: 8) { ProgressView().controlSize(.small); LauncherNote("Checking the iOS edition…") }
            }
            LauncherDetails(title: "About the iOS edition") {
                LauncherNote("Your own Minecraft for iOS, running natively on Apple silicon with Metal. It is the mobile edition: Windows enhancements (LeviLamina, BetterRTX, DLL injection) and the Wine runtimes don't apply to it, and its worlds and settings are kept apart from your Windows builds.")
                LauncherNote("Blockintosh gets it with ipsw, a separate tool by blacktop installed with Homebrew. Your administrator password goes only to macOS. Your Apple Account sign-in is typed into ipsw and kept in its own Keychain item; Blockintosh doesn't save it. Only a copy your account already owns is downloaded, and it is never shared.")
                if let version = ios.status?.ipswVersion, ios.status?.setupStep == nil {
                    LauncherDetail(title: "ipsw", value: version + " · " + (ios.status?.ipswTap ?? "Homebrew"))
                }
            }
        }
        .task { await ios.refresh() }
    }

    // MARK: Setup, one step at a time

    private static let steps = ["install", "authorize", "signin"]

    @ViewBuilder private func setup(_ status: IOSStatus, step: String) -> some View {
        let index = (Self.steps.firstIndex(of: step) ?? 0) + 1
        VStack(alignment: .leading, spacing: 14) {
            HStack(spacing: 8) {
                Text("SET UP · STEP \(index) OF 3").font(.system(size: 7, weight: .heavy)).tracking(1)
                    .foregroundStyle(LauncherTheme.muted)
                Spacer(minLength: 0)
                ForEach(1...3, id: \.self) { dot in
                    Capsule().fill(dot <= index ? LauncherTheme.mint : LauncherTheme.text.opacity(0.12))
                        .frame(width: dot == index ? 16 : 6, height: 6)
                }
            }.accessibilityElement(children: .ignore).accessibilityLabel("Setup, step \(index) of 3")
            switch step {
            case "install": installStep(status)
            case "authorize": authorizeStep(status)
            default: signInStep(status)
            }
            if ios.busy, ios.stage != nil { progress }
            if let error = ios.error { errorLine(error) }
            LauncherDivider()
            HStack(spacing: 8) {
                LauncherNote("Already have a decrypted copy?")
                Spacer(minLength: 4)
                Button { ios.importIPA() } label: { Text("IMPORT IPA") }
                    .buttonStyle(LauncherButtonStyle()).disabled(ios.busy)
            }
        }
    }

    private func stepHeader(_ title: String, _ explanation: String) -> some View {
        VStack(alignment: .leading, spacing: 5) {
            Text(title).font(.system(size: 13, weight: .bold))
            LauncherNote(explanation)
        }
    }

    @ViewBuilder private func installStep(_ status: IOSStatus) -> some View {
        if status.brew == nil {
            stepHeader("Install Homebrew",
                       "ipsw installs with Homebrew, the macOS package manager. Install Homebrew from brew.sh, then come back here.")
            Button { ios.openHomebrew() } label: { IOSButtonLabel("OPEN BREW.SH", symbol: "safari") }
                .buttonStyle(MintButtonStyle(fillWidth: true))
        } else {
            stepHeader(status.ipswStep == "update" ? "Update ipsw" : "Install ipsw",
                       status.ipswStep == "tap"
                        ? "The ipsw installed now is Homebrew's own build, which can't decrypt apps. Blockintosh replaces it with blacktop's."
                        : "Homebrew installs ipsw from blacktop's tap, which Blockintosh trusts for this. It's the only build of ipsw that can decrypt the copy you own.")
            if !ios.busy {
                Button { ios.installIPSW() } label: {
                    IOSButtonLabel(status.ipswStep == "update" ? "UPDATE IPSW" : "INSTALL IPSW", symbol: "arrow.down.circle.fill")
                }.buttonStyle(MintButtonStyle(fillWidth: true))
            }
        }
    }

    @ViewBuilder private func authorizeStep(_ status: IOSStatus) -> some View {
        stepHeader("Authorize this Mac",
                   "ipsw decrypts Minecraft with this Mac's App Store authorization. macOS asks for your administrator password to export it; Blockintosh never sees the password.")
        VStack(alignment: .leading, spacing: 6) {
            requirement("This Mac is signed in to the App Store with the Apple Account that bought Minecraft: yours, or, for a copy shared through Family Sharing, the family member's who bought it. They can sign out once Minecraft is in your library.")
            requirement("It has downloaded at least one app from the App Store (any free app will do).")
        }
        if !ios.busy {
            VStack(spacing: 8) {
                Button { ios.authorize() } label: { IOSButtonLabel("AUTHORIZE THIS MAC", symbol: "checkmark.shield.fill") }
                    .buttonStyle(MintButtonStyle(fillWidth: true))
                Button { ios.openAppStore() } label: { IOSButtonLabel("OPEN APP STORE", symbol: "bag") }
                    .buttonStyle(LauncherButtonStyle(fillWidth: true))
            }
        }
        if !ios.busy {
            Button("Use Terminal instead") { ios.openTerminal("authorize") }
                .buttonStyle(.link).font(.system(size: 10)).frame(maxWidth: .infinity)
        }
    }

    @ViewBuilder private func signInStep(_ status: IOSStatus) -> some View {
        stepHeader("Sign in for downloads",
                   "Sign in with the Apple Account that bought Minecraft (for Family Sharing, the buyer's). ipsw keeps the sign-in in its own Keychain item for later downloads; Blockintosh doesn't save it.")
        if ios.needsCode {
            secureField("Verification code", text: $code)
                .onSubmit(submitCode)
            Button(action: submitCode) { IOSButtonLabel("VERIFY", symbol: "checkmark.circle.fill") }
                .buttonStyle(MintButtonStyle(fillWidth: true)).disabled(code.isEmpty)
        } else if !ios.busy {
            LauncherField(placeholder: "Apple Account (email)", text: $account)
                .textContentType(.username)
            secureField("Password", text: $password)
                .onSubmit(signIn)
            Button(action: signIn) { IOSButtonLabel("SIGN IN", symbol: "person.badge.key.fill") }
                .buttonStyle(MintButtonStyle(fillWidth: true)).disabled(account.isEmpty || password.isEmpty)
            Button("Use Terminal instead") { ios.openTerminal("signin") }
                .buttonStyle(.link).font(.system(size: 10)).frame(maxWidth: .infinity)
        }
    }

    private func signIn() {
        guard !account.isEmpty, !password.isEmpty else { return }
        ios.signIn(account: account, password: password)
        password = ""
    }

    private func submitCode() {
        ios.submitCode(code)
        code = ""
    }

    private func requirement(_ text: String) -> some View {
        HStack(alignment: .firstTextBaseline, spacing: 7) {
            Image(systemName: "checkmark.circle").font(.system(size: 9)).foregroundStyle(LauncherTheme.muted)
            LauncherNote(text)
        }
    }

    private func secureField(_ placeholder: String, text: Binding<String>) -> some View {
        SecureField(placeholder, text: text).textFieldStyle(.plain).font(.system(size: 11))
            .padding(12).background(LauncherTheme.text.opacity(0.045), in: RoundedRectangle(cornerRadius: LauncherLook.radius(12)))
    }

    // MARK: Getting Minecraft, once setup is done

    @ViewBuilder private func acquisition(_ status: IOSStatus) -> some View {
        VStack(alignment: .leading, spacing: 12) {
            LauncherNote("Downloads the newest Minecraft for iOS your Apple Account owns, decrypts it on this Mac, checks every part and adds it to your library as a build.")
            HStack(spacing: 12) {
                Text("APP STORE COUNTRY").font(.system(size: 7, weight: .heavy)).tracking(1).foregroundStyle(LauncherTheme.muted)
                Spacer(minLength: 8)
                LauncherMenu(title: "", value: ios.storeFront, compact: true) {
                    ForEach(Array(Set(IOSEditionModel.storeFronts + [ios.storeFront])).sorted(), id: \.self) { code in
                        LauncherMenuOption(code, selected: ios.storeFront == code) { ios.storeFront = code }
                    }
                }.fixedSize().disabled(ios.busy)
                    .accessibilityLabel("App Store country")
            }
            LauncherNote("The App Store country your Apple Account uses. Minecraft is downloaded from that country’s store.")
            if ios.busy, ios.stage != nil {
                progress
            } else {
                IOSButtonRow {
                    Button { ios.getMinecraft() } label: { IOSButtonLabel("GET MINECRAFT", symbol: "arrow.down.circle.fill") }
                        .buttonStyle(MintButtonStyle(fillWidth: true)).disabled(ios.busy)
                    Button { ios.importIPA() } label: { IOSButtonLabel("IMPORT IPA") }
                        .buttonStyle(LauncherButtonStyle(fillWidth: true)).disabled(ios.busy)
                }
            }
            if let error = ios.error { errorLine(error) }
            if !status.runtimeReady {
                LauncherNote("PearRuntime isn't built in this development copy yet: run scripts/ios_native_poc.py build.")
            }
        }
    }

    // MARK: Shared pieces

    private var progress: some View {
        VStack(alignment: .leading, spacing: 8) {
            HStack(spacing: 10) {
                LauncherProgressRing(fraction: ios.fraction, symbol: ios.stage == "download" ? "arrow.down" : "gearshape")
                VStack(alignment: .leading, spacing: 4) {
                    Text(ios.stageTitle).font(.system(size: 9, weight: .heavy)).monospacedDigit()
                    Text(ios.stageDetail).font(.system(size: 8)).monospacedDigit().foregroundStyle(LauncherTheme.muted)
                }.lineLimit(1)
            }
            .accessibilityElement(children: .ignore)
            .accessibilityLabel("Minecraft for iOS")
            .accessibilityValue(ios.stageTitle + ". " + ios.stageDetail)
            if let fraction = ios.fraction {
                ProgressView(value: fraction).progressViewStyle(.linear).tint(LauncherTheme.mint)
                    .accessibilityLabel("Minecraft for iOS download progress")
            }
        }
    }

    @ViewBuilder private func errorLine(_ error: String) -> some View {
        VStack(alignment: .leading, spacing: 8) {
            Label(error, systemImage: "exclamationmark.triangle.fill")
                .font(.system(size: 10)).foregroundStyle(LauncherTheme.sand)
                .fixedSize(horizontal: false, vertical: true)
            if ios.errorReason == "app-store" {
                Button { ios.openAppStore() } label: { IOSButtonLabel("OPEN APP STORE", symbol: "bag") }
                    .buttonStyle(LauncherButtonStyle(fillWidth: true))
            }
        }
    }
}

/// Buttons side by side that share the card's width equally and match in height, whatever their style.
private struct IOSButtonRow<Content: View>: View {
    @ViewBuilder var content: Content
    var body: some View {
        HStack(spacing: 8) { content }.fixedSize(horizontal: false, vertical: true)
    }
}

/// A button title on one line that grows to the row's height, so the button styles' differing padding evens out.
private struct IOSButtonLabel: View {
    let title: String
    var symbol: String? = nil
    init(_ title: String, symbol: String? = nil) { self.title = title; self.symbol = symbol }
    var body: some View {
        HStack(spacing: 6) {
            if let symbol { Image(systemName: symbol) }
            Text(title).lineLimit(1).minimumScaleFactor(0.85)
        }.frame(maxHeight: .infinity)
    }
}

/// Settings → Experimental: the experiment switch.
struct IOSEditionToggle: View {
    @ObservedObject var ios: IOSEditionModel
    var body: some View {
        LauncherToggle(title: "iOS edition (Blockintosh Native)",
                       detail: "Offer your own Minecraft for iOS under Install a build (iOS). It runs natively with Metal, needs ipsw from Homebrew, and keeps its worlds apart from your Windows builds.",
                       isOn: Binding(get: { ios.enabled }, set: ios.setEnabled), more: SettingsHelp.ios)
            .disabled(ios.busy || ios.status == nil)
            .task { await ios.refresh() }
    }
}
