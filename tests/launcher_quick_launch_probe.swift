import Foundation

// swiftc -parse-as-library native/BedrockOnMacOS/Sources/BedrockOnMacOS/LauncherQuickLaunch.swift \
//   tests/launcher_quick_launch_probe.swift -D QUICK_LAUNCH_PROBE -o /tmp/quick-launch-probe

@main struct LauncherQuickLaunchProbe {
    static func main() {
        precondition(QuickLaunchRequest(arguments: []) == nil)
        precondition(QuickLaunchRequest(arguments: ["-s", "127.0.0.1"]) == nil)
        precondition(QuickLaunchRequest(arguments: ["-l"]) == nil)
        let prism = QuickLaunchRequest(arguments: ["-l", "ed4d116c", "-s", "127.0.0.1"])!
        precondition(prism.instance == "ed4d116c" && prism.server == "127.0.0.1")
        let long = QuickLaunchRequest(arguments: ["--metalfx", "--launch=My World", "--server=mc.example.net:25566"])!
        precondition(long.instance == "My World" && long.server == "mc.example.net:25566")
        precondition(QuickLaunchRequest(arguments: ["-l", "a", "-s", " "])!.server == nil)
        let link = QuickLaunchRequest(url: URL(string: "blockintosh://launch?instance=Fabric%201.21&server=play.example.net")!)!
        precondition(link.instance == "Fabric 1.21" && link.server == "play.example.net")
        precondition(QuickLaunchRequest(url: URL(string: "blockintosh:launch?instance=x")!)?.instance == "x")
        precondition(QuickLaunchRequest(url: URL(string: "blockintosh://other?instance=x")!) == nil)
        precondition(QuickLaunchRequest(url: URL(string: "nxm://launch?instance=x")!) == nil)
        let instances = [(id: "ed4d116c", name: "Survival"), (id: "b2", name: "ed4d116c")]
        precondition(prism.resolve(in: instances) == "ed4d116c")
        precondition(QuickLaunchRequest(instance: "survival", server: nil)!.resolve(in: instances) == "ed4d116c")
        precondition(QuickLaunchRequest(instance: "missing", server: nil)!.resolve(in: instances) == nil)
        // a shortcut's link reads back as the same request
        let shortcut = QuickLaunchRequest(instance: "Fabric 1.21 & Co", server: "play.example.net:25566")!
        precondition(QuickLaunchRequest(url: shortcut.url) == shortcut)
        precondition(QuickLaunchRequest(instance: "a", server: nil)!.url.absoluteString == "blockintosh://launch?instance=a")
        print("quick launch probe passed")
    }
}
