import SwiftUI

/// General settings → Background & battery's power choices, for every game launched from here. The Metal helper in the game
/// reads them (native/metal_frame_pacing.m); full screen is scripts/launcher_video.py's.
@MainActor
final class LauncherPowerSettings: ObservableObject {
    static let shared = LauncherPowerSettings()

    enum BatterySaver: String, CaseIterable {
        case off, battery, always
        var title: String { self == .off ? "Off" : self == .battery ? "On battery" : "Always" }
    }
    static let limits = [30, 60]

    @Published var batterySaver: BatterySaver { didSet { UserDefaults.standard.set(batterySaver.rawValue, forKey: "batterySaver") } }
    @Published var batterySaverFPS: Int { didSet { UserDefaults.standard.set(batterySaverFPS, forKey: "batterySaverFPS") } }
    /// The helper's step-down when the Mac reports a serious thermal state or Low Power Mode is on
    @Published var lowerFPSWhenHot: Bool { didSet { UserDefaults.standard.set(lowerFPSWhenHot, forKey: "lowerFPSWhenHot") } }
    @Published var startFullScreen: Bool { didSet { UserDefaults.standard.set(startFullScreen, forKey: "startFullScreen") } }

    private init() {
        let defaults = UserDefaults.standard
        batterySaver = BatterySaver(rawValue: defaults.string(forKey: "batterySaver") ?? "") ?? .off
        let fps = defaults.integer(forKey: "batterySaverFPS")
        batterySaverFPS = Self.limits.contains(fps) ? fps : 30
        lowerFPSWhenHot = defaults.object(forKey: "lowerFPSWhenHot") as? Bool ?? true
        startFullScreen = defaults.object(forKey: "startFullScreen") as? Bool ?? true
    }

    /// For every backend process, which passes it on to the games it starts
    var environment: [String: String] {
        ["BOM_METAL_POWER_FPS": batterySaver == .off ? "0" : String(batterySaverFPS),
         "BOM_METAL_POWER_MODE": batterySaver == .always ? "always" : "battery",
         "BOM_METAL_THERMAL_FPS": lowerFPSWhenHot ? "45" : "0",
         "BOM_FULLSCREEN_AT_LAUNCH": startFullScreen ? "1" : "0"]
    }

    /// Reset launcher: the defaults again
    func reset() {
        batterySaver = .off
        batterySaverFPS = 30
        lowerFPSWhenHot = true
        startFullScreen = true
    }
}

/// Background & battery's rows for the settings above
struct PowerSettingsRows: View {
    @ObservedObject private var settings = LauncherPowerSettings.shared

    var body: some View {
        HStack(alignment: .center, spacing: 20) {
            VStack(alignment: .leading, spacing: 5) {
                Text("Battery saver").font(.system(size: 12, weight: .semibold))
                LauncherNote("Caps games to save battery and reduce heat. Applies on the next launch.")
            }.frame(maxWidth: .infinity, alignment: .leading)
            LauncherMenu(title: "", value: settings.batterySaver.title) {
                ForEach(LauncherPowerSettings.BatterySaver.allCases, id: \.self) { mode in
                    LauncherMenuOption(mode.title, selected: settings.batterySaver == mode) { settings.batterySaver = mode }
                }
            }.fixedSize().frame(width: 150, alignment: .trailing)
                .accessibilityLabel("Battery saver")
        }
        HStack(alignment: .center, spacing: 20) {
            Text("Battery saver limit").font(.system(size: 12, weight: .semibold))
            Spacer(minLength: 0)
            LauncherMenu(title: "", value: "\(settings.batterySaverFPS) FPS") {
                ForEach(LauncherPowerSettings.limits, id: \.self) { fps in
                    LauncherMenuOption("\(fps) FPS", selected: settings.batterySaverFPS == fps) { settings.batterySaverFPS = fps }
                }
            }.fixedSize().frame(width: 150, alignment: .trailing)
                .accessibilityLabel("Battery saver limit")
        }.disabled(settings.batterySaver == .off)
        LauncherToggle(title: "Lower FPS when hot", detail: "Drops games to 30–45 FPS while your Mac is hot or in Low Power Mode, then restores them.",
                       isOn: $settings.lowerFPSWhenHot)
        if !LauncherModel.compiledForIntel {  // Blockintosh Intel starts games in a window
            LauncherDivider()
            LauncherToggle(title: "Start in full screen", detail: "Minecraft opens in macOS full screen. Applies on the next launch.",
                           isOn: $settings.startFullScreen)
        }
    }
}
