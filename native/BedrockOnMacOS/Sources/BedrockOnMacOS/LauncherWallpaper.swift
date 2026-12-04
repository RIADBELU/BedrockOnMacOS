import AppKit
import ScreenCaptureKit
import SwiftUI

enum WallpaperSnapshot {
    // Match the desktop-background band: everything under the desktop-icon
    // layer that covers the display. macOS 27 draws the system wallpaper in a
    // WindowManager window one level below `desktopWindow`; older releases and
    // third-party renderers (WallpaperMachine, Plash, ...) use `desktopWindow`
    // itself. Window Server backstops have no bundle ID, Finder's icons and
    // WindowManager's event shield sit at the icon layer, and app windows are
    // far above, so none of them can be selected.
    static func isWallpaper(bundleID: String?, layer: Int, frame: CGRect, displayFrame: CGRect) -> Bool {
        let desktop = Int(CGWindowLevelForKey(.desktopWindow))
        guard let bundleID, !bundleID.isEmpty, bundleID != "com.apple.finder",
              layer >= desktop - 2, layer < Int(CGWindowLevelForKey(.desktopIconWindow)),
              displayFrame.width > 0, displayFrame.height > 0 else { return false }
        let overlap = frame.intersection(displayFrame)
        return !overlap.isNull && overlap.width >= displayFrame.width - 2 && overlap.height >= displayFrame.height - 2
    }

    static func capture(displayID: CGDirectDisplayID) async -> NSImage? {
        guard CGPreflightScreenCaptureAccess() else { return nil }
        do {
            // The on-screen-only query can omit desktop windows even when
            // SCWindow.isOnScreen is true. Query all, then select the active
            // Space's wallpaper explicitly; never select an off-Space window.
            let content = try await SCShareableContent.excludingDesktopWindows(false, onScreenWindowsOnly: false)
            guard !Task.isCancelled,
                  let display = content.displays.first(where: { $0.displayID == displayID }),
                  let wallpaper = content.windows.first(where: {
                      $0.isOnScreen && isWallpaper(bundleID: $0.owningApplication?.bundleIdentifier, layer: $0.windowLayer,
                                  frame: $0.frame, displayFrame: display.frame)
                  }) else { return nil }
            #if compiler(>=5.9)
            let filter = SCContentFilter(desktopIndependentWindow: wallpaper)
            let config = SCStreamConfiguration()
            // The surface is heavily blurred, so a small frame is plenty and
            // keeps frequent live refreshes cheap.
            let scale = min(1, 1280 / max(display.frame.width, display.frame.height))
            config.width = max(1, Int(display.frame.width * scale))
            config.height = max(1, Int(display.frame.height * scale))
            config.showsCursor = false
            let image = try await SCScreenshotManager.captureImage(contentFilter: filter, configuration: config)
            guard !Task.isCancelled else { return nil }
            return NSImage(cgImage: image, size: NSSize(width: image.width, height: image.height))
            #else
            // Swift 5.8 builds (macOS 13 SDK) have no SCScreenshotManager: use the neutral surface.
            _ = wallpaper
            return nil
            #endif
        } catch {
            if ProcessInfo.processInfo.environment["BOM_WALLPAPER_DIAGNOSTICS"] == "1" {
                NSLog("Wallpaper snapshot failed: %@", String(describing: error))
            }
            // Permission can be revoked, or the wallpaper can disappear during
            // a Space/display change. Use the neutral surface and retry later.
            return nil
        }
    }
}

@MainActor enum WallpaperAccess {
    static let enabledKey = "launcherWallpaperSnapshotEnabled"
    private static let offeredKey = "launcherWallpaperSnapshotOffered"
    /// The build that last had working Screen Recording access.
    private static let grantedBuildKey = "launcherWallpaperGrantedBuild"
    /// The build that last showed the "turn it back on" alert after an update.
    private static let reofferedBuildKey = "launcherWallpaperReofferedBuild"
    static var enabled: Bool { UserDefaults.standard.object(forKey: enabledKey) as? Bool ?? true }
    static var granted: Bool { CGPreflightScreenCaptureAccess() }
    private static var build: String { Bundle.main.object(forInfoDictionaryKey: "CFBundleVersion") as? String ?? "" }

    /// Release apps are ad-hoc signed, so macOS ties a Screen Recording grant to
    /// that exact build's code hash. After an update the switch in System
    /// Settings still shows on, but it no longer covers the new app, and access
    /// is denied until the old entry is removed. True when an earlier build had
    /// access and this one doesn't.
    static var staleAfterUpdate: Bool {
        guard let previous = UserDefaults.standard.string(forKey: grantedBuildKey) else { return false }
        return !granted && previous != build
    }

    private static func noteGrant() {
        if granted { UserDefaults.standard.set(build, forKey: grantedBuildKey) }
    }

    static func offerIfNeeded() {
        noteGrant()
        guard enabled, !granted else { return }
        if staleAfterUpdate {
            guard UserDefaults.standard.string(forKey: reofferedBuildKey) != build else { return }
            UserDefaults.standard.set(build, forKey: reofferedBuildKey)
            let alert = NSAlert()
            alert.messageText = "Turn the wallpaper back on?"
            alert.informativeText = "Blockintosh updated, and macOS treats each update as a new app for Screen Recording. The switch in System Settings may still look on, but it belongs to the previous version. Blockintosh can clear that old entry and ask again, then turn Blockintosh on in System Settings and reopen it."
            alert.addButton(withTitle: "Fix permission")
            alert.addButton(withTitle: "Not now")
            if alert.runModal() == .alertFirstButtonReturn { requestAccess() }
            return
        }
        guard !UserDefaults.standard.bool(forKey: offeredKey) else { return }
        UserDefaults.standard.set(true, forKey: offeredKey)
        let alert = NSAlert()
        alert.messageText = "Use your desktop wallpaper?"
        alert.informativeText = "Blockintosh can show your wallpaper, including live wallpaper apps, behind its blurred background instead of its default artwork. macOS requires Screen Recording access for this. Only the wallpaper is captured, with no app windows, desktop icons or cursor. Snapshots stay in memory on your Mac. You can change this in Settings."
        alert.addButton(withTitle: "Use wallpaper")
        alert.addButton(withTitle: "Use default artwork")
        if alert.runModal() == .alertFirstButtonReturn { requestAccess() }
        else { UserDefaults.standard.set(false, forKey: enabledKey) }
    }

    static func requestAccess() {
        guard !CGPreflightScreenCaptureAccess() else { noteGrant(); return }
        // Clear any entry left by an earlier build (see staleAfterUpdate), so
        // macOS asks again instead of keeping a switch that no longer applies.
        // This only touches Blockintosh's own Screen Recording entry.
        resetOwnEntry()
        if !CGRequestScreenCaptureAccess(),
           let url = URL(string: "x-apple.systempreferences:com.apple.preference.security?Privacy_ScreenCapture") {
            NSWorkspace.shared.open(url)
        }
    }

    private static func resetOwnEntry() {
        guard let bundleID = Bundle.main.bundleIdentifier else { return }
        let reset = Process()
        reset.executableURL = URL(fileURLWithPath: "/usr/bin/tccutil")
        reset.arguments = ["reset", "ScreenCapture", bundleID]
        reset.standardOutput = FileHandle.nullDevice
        reset.standardError = FileHandle.nullDevice
        do {
            try reset.run()
            reset.waitUntilExit()
        } catch {
            // Without the reset, the request below still opens System Settings,
            // where the old entry can be removed by hand.
        }
    }
}


/// Bundled launcher art shown whenever no desktop wallpaper is available:
/// snapshots turned off, Screen Recording access missing, or no wallpaper
/// window found on the launcher's display.
@MainActor enum LauncherWallpaperFallback {
    static let image: NSImage? = Bundle.main.url(forResource: "launcher-default-background", withExtension: "png")
        .flatMap(NSImage.init(contentsOf:))
}

struct LauncherWallpaperBackdrop: View {
    /// art shown in place of the bundled background while no desktop wallpaper is captured (the classic look's game
    /// key art), less blurred so it reads as the game's
    var fallback: NSImage? = nil
    @State private var image: NSImage?
    var body: some View {
        ZStack {
            LauncherWallpaperSurface(image: image ?? fallback ?? LauncherWallpaperFallback.image,
                                     softness: image == nil && fallback != nil ? 0.3 : 1)
            WallpaperObserver(image: $image).frame(width: 0, height: 0)
        }.accessibilityHidden(true).allowsHitTesting(false)
    }
}

struct LauncherWallpaperSurface: View {
    let image: NSImage?
    /// how much of the usual blur to apply (1: a desktop wallpaper's)
    var softness: CGFloat = 1
    @Environment(\.colorScheme) private var colorScheme
    private var wash: Color { colorScheme == .dark ? .black : .white }
    var body: some View {
        GeometryReader { geometry in
            ZStack {
                colorScheme == .dark ? Color(red: 0.09, green: 0.09, blue: 0.11) : Color.white
                if let image {
                    ZStack {
                        Image(nsImage: image).resizable().scaledToFill()
                            .frame(width: geometry.size.width, height: geometry.size.height).clipped()
                            .blur(radius: min(18, geometry.size.width * 0.012) * softness).opacity(0.78)
                        wash.opacity(colorScheme == .dark ? WallpaperContrast.dimming(for: image) : WallpaperContrast.lightening(for: image))
                    }
                    // Crossfade real wallpaper changes instead of popping.
                    .id(ObjectIdentifier(image)).transition(.opacity)
                }
                LinearGradient(stops: [.init(color: wash.opacity(0.12), location: 0),
                                       .init(color: wash.opacity(0.35), location: 0.24),
                                       .init(color: wash.opacity(0.69), location: 0.70),
                                       .init(color: wash.opacity(0.96), location: 1)],
                               startPoint: .top, endPoint: .bottom)
            }
            .animation(.easeInOut(duration: 0.8), value: image.map(ObjectIdentifier.init))
        }.accessibilityHidden(true).allowsHitTesting(false)
    }
}

enum WallpaperContrast {
    /// Sample the image rather than the system theme: a dark desktop can use a
    /// bright photo, and a light desktop can use an almost-black wallpaper.
    private static func luminances(for image: NSImage) -> [Double] {
        guard let source = image.cgImage(forProposedRect: nil, context: nil, hints: nil),
              let context = CGContext(data: nil, width: 32, height: 32, bitsPerComponent: 8, bytesPerRow: 128,
                                      space: CGColorSpace(name: CGColorSpace.sRGB)!,
                                      bitmapInfo: CGImageAlphaInfo.premultipliedLast.rawValue),
              let data = context.data?.assumingMemoryBound(to: UInt8.self) else { return [] }
        context.interpolationQuality = .high
        context.draw(source, in: CGRect(x: 0, y: 0, width: 32, height: 32))
        func linear(_ byte: UInt8) -> Double {
            let value = Double(byte) / 255
            return value <= 0.04045 ? value / 12.92 : pow((value + 0.055) / 1.055, 2.4)
        }
        var luminances: [Double] = []
        for pixel in 0..<1024 {
            let offset = pixel * 4
            luminances.append(0.2126 * linear(data[offset]) + 0.7152 * linear(data[offset + 1]) + 0.0722 * linear(data[offset + 2]))
        }
        // Ignore isolated highlights. Protect exposed copy over broad bright
        // areas while leaving already-dark wallpapers at their normal level.
        return luminances.sorted()
    }
    static func dimming(for image: NSImage) -> Double {
        let values = luminances(for: image)
        guard !values.isEmpty else { return 0 }
        let bright = values[values.count * 9 / 10]
        return bright > 0.10 ? min(0.70, 1 - pow(0.10 / bright, 1 / 2.2)) : 0
    }
    static func lightening(for image: NSImage) -> Double {
        let values = luminances(for: image)
        guard !values.isEmpty else { return 0 }
        let dark = pow(values[values.count / 10], 1 / 2.2)
        return dark < 0.70 ? min(0.62, (0.70 - dark) / (1 - dark)) : 0
    }
}

enum WallpaperSignature {
    /// Mean per-channel difference (0...1) a new snapshot needs before it
    /// replaces the one on screen. Repeated captures of an unchanged desktop
    /// measure 0, a different wallpaper ~0.2-0.3, and a 10% brightness shift
    /// 0.10, so animation drift and capture noise never cause a visible swap.
    static let changeThreshold = 0.04

    /// A 16x9 sRGB thumbnail: coarse enough to ignore motion inside a live
    /// wallpaper, fine enough to notice a new wallpaper or a theme variant.
    static func of(_ image: NSImage) -> [Double] {
        let width = 16, height = 9
        guard let source = image.cgImage(forProposedRect: nil, context: nil, hints: nil),
              let context = CGContext(data: nil, width: width, height: height, bitsPerComponent: 8, bytesPerRow: width * 4,
                                      space: CGColorSpace(name: CGColorSpace.sRGB)!,
                                      bitmapInfo: CGImageAlphaInfo.premultipliedLast.rawValue),
              let data = context.data?.assumingMemoryBound(to: UInt8.self) else { return [] }
        context.interpolationQuality = .medium
        context.draw(source, in: CGRect(x: 0, y: 0, width: width, height: height))
        var values: [Double] = []
        for pixel in 0..<(width * height) {
            for channel in 0..<3 { values.append(Double(data[pixel * 4 + channel]) / 255) }
        }
        return values
    }

    static func changed(_ new: [Double], from old: [Double]) -> Bool {
        guard new.count == old.count, !new.isEmpty else { return true }
        return zip(new, old).reduce(0) { $0 + abs($1.0 - $1.1) } / Double(new.count) >= changeThreshold
    }
}

private struct WallpaperObserver: NSViewRepresentable {
    @Binding var image: NSImage?
    func makeNSView(context: Context) -> WallpaperTrackingView {
        let view = WallpaperTrackingView()
        view.onImage = { image = $0 }
        return view
    }
    func updateNSView(_ view: WallpaperTrackingView, context: Context) {}
}

final class WallpaperTrackingView: NSView {
    var onImage: ((NSImage?) -> Void)?
    var imageURL: (NSScreen) -> URL? = { NSWorkspace.shared.desktopImageURL(for: $0) }
    // Follow the desktop's appearance even if an individual preview or window
    // has an appearance override.
    var systemIsDark: () -> Bool = {
        UserDefaults.standard.persistentDomain(forName: UserDefaults.globalDomain)?["AppleInterfaceStyle"] as? String == "Dark"
    }
    private var observers: [NSObjectProtocol] = []
    private var workspaceObserver: NSObjectProtocol?
    private var appearanceObserver: NSObjectProtocol?
    private var timer: Timer?
    private var loadTask: Task<Void, Never>?
    private var fingerprint: String?
    private var lastSnapshot = Date.distantPast
    /// Signature of the snapshot on screen; nil while the fallback art shows.
    private var displayed: [Double]?
    var captureAllowed: () -> Bool = { WallpaperAccess.enabled && CGPreflightScreenCaptureAccess() }
    var snapshot: (CGDirectDisplayID) async -> NSImage? = { await WallpaperSnapshot.capture(displayID: $0) }
    var offerAccess: () -> Void = { WallpaperAccess.offerIfNeeded() }

    /// How often a visible launcher checks the wallpaper for changes macOS
    /// doesn't report. A new snapshot only reaches the screen when it differs
    /// visibly from the current one (see `WallpaperSignature`).
    var liveInterval: TimeInterval = 4

    init() {
        super.init(frame: .zero)
        for name in [NSWindow.didChangeScreenNotification, NSWindow.didChangeOcclusionStateNotification,
                     NSApplication.didChangeScreenParametersNotification, NSApplication.didBecomeActiveNotification] {
            observers.append(NotificationCenter.default.addObserver(forName: name, object: nil, queue: .main) { [weak self] _ in
                self?.refresh(force: true)
            })
        }
        // Space switches and appearance changes animate the wallpaper over a
        // second or so; capture immediately and again once it has settled.
        workspaceObserver = NSWorkspace.shared.notificationCenter.addObserver(forName: NSWorkspace.activeSpaceDidChangeNotification, object: nil, queue: .main) { [weak self] _ in self?.refreshAcrossTransition() }
        appearanceObserver = DistributedNotificationCenter.default().addObserver(forName: Notification.Name("AppleInterfaceThemeChangedNotification"), object: nil, queue: .main) { [weak self] _ in self?.refreshAcrossTransition() }
    }
    private func refreshAcrossTransition() {
        refresh(force: true)
        Task { @MainActor [weak self] in
            try? await Task.sleep(for: .milliseconds(1500))
            self?.refresh(force: true)
        }
    }
    required init?(coder: NSCoder) { fatalError("Use init()") }
    deinit {
        observers.forEach(NotificationCenter.default.removeObserver)
        if let workspaceObserver { NSWorkspace.shared.notificationCenter.removeObserver(workspaceObserver) }
        if let appearanceObserver { DistributedNotificationCenter.default().removeObserver(appearanceObserver) }
        timer?.invalidate(); loadTask?.cancel()
    }
    override var acceptsFirstResponder: Bool { false }
    override func hitTest(_ point: NSPoint) -> NSView? { nil }
    override func viewDidMoveToWindow() {
        super.viewDidMoveToWindow()
        timer?.invalidate(); timer = nil
        guard window != nil else { loadTask?.cancel(); return }
        refresh()
        Task { @MainActor [weak self] in
            try? await Task.sleep(for: .milliseconds(500))
            guard let self, self.window?.isVisible == true else { return }
            self.offerAccess()
            self.refresh(force: true)
        }
        // Metadata catches photo changes; periodic snapshots follow dynamic and
        // video wallpapers (and wallpaper changes macOS doesn't report).
        timer = Timer.scheduledTimer(withTimeInterval: 2, repeats: true) { [weak self] _ in self?.refresh() }
    }
    func refresh(force: Bool = false) {
        guard let window, window.isVisible, !window.isMiniaturized,
              let screen = window.screen ?? NSScreen.main,
              let displayID = screen.deviceDescription[NSDeviceDescriptionKey("NSScreenNumber")] as? CGDirectDisplayID else { return }
        let url = imageURL(screen)
        let dark = systemIsDark()
        let allowed = captureAllowed()
        let metadata = url.flatMap { try? $0.resourceValues(forKeys: [.contentModificationDateKey, .fileSizeKey]) }
        let key = "\(displayID):\(url?.path ?? ""):\(metadata?.contentModificationDate?.timeIntervalSince1970 ?? 0):\(metadata?.fileSize ?? 0):\(dark):\(allowed)"
        // Live refreshes only run while some of the launcher is actually visible.
        let due = allowed && window.occlusionState.contains(.visible) && Date().timeIntervalSince(lastSnapshot) >= liveInterval
        let contextChanged = key != fingerprint
        guard force || contextChanged || due else { return }
        fingerprint = key
        lastSnapshot = Date()
        loadTask?.cancel()
        let snapshot = self.snapshot
        loadTask = Task { @MainActor [weak self] in
            let decoded = allowed ? await snapshot(displayID) : nil
            guard !Task.isCancelled, let self, self.fingerprint == key else { return }
            let signature = decoded.map(WallpaperSignature.of)
            if !contextChanged, let displayed = self.displayed {
                // Same display, wallpaper file, appearance and permission:
                // keep the current image through a transient capture failure
                // and through frames that look the same once blurred, so the
                // background never pulses on a polling tick.
                guard let signature, WallpaperSignature.changed(signature, from: displayed) else { return }
            }
            self.displayed = signature
            self.onImage?(decoded)
        }
    }
}
