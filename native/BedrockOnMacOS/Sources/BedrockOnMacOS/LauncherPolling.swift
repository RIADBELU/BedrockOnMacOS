import AppKit

extension LauncherModel {
    /// The status poll's pause: 5 seconds, or 30 while a game runs (or a launch is under way) and the launcher is in
    /// the background. Each poll starts a Python process that scans the profile's worlds and packs, which a player in
    /// the game doesn't see. It wakes within 5 seconds of the launcher coming to the front.
    func waitForNextPoll() async {
        let started = Date()
        repeat {
            try? await Task.sleep(for: .seconds(5))
        } while !Task.isCancelled && (running || busy) && !NSApp.isActive && Date().timeIntervalSince(started) < 30
    }
}
