import Foundation

/// Start a Java Edition installation straight from the command line or a link, without pressing Play:
///
///     Blockintosh.app/Contents/MacOS/<executable> -l <installation> [-s host[:port]]
///     open 'blockintosh://launch?instance=<installation>&server=host:port'
///
/// The installation is its ID or its name (case ignored). The link also reaches a launcher that is already open,
/// which launch arguments can't.
struct QuickLaunchRequest: Equatable {
    let instance: String
    let server: String?

    /// -l/--launch and -s/--server (also as --launch=… and --server=…); nil without an installation
    init?(arguments: [String]) {
        var instance: String?, server: String?
        var index = arguments.startIndex
        while index < arguments.endIndex {
            let argument = arguments[index]
            func value(_ names: [String]) -> String?? {
                for name in names where name.hasPrefix("--") && argument.hasPrefix(name + "=") {
                    return .some(String(argument.dropFirst(name.count + 1)))
                }
                guard names.contains(argument) else { return nil }
                let next = arguments.index(after: index)
                guard next < arguments.endIndex else { return .some(nil) }
                index = next
                return .some(arguments[next])
            }
            if let found = value(["-l", "--launch"]) { instance = found }
            else if let found = value(["-s", "--server"]) { server = found }
            index = arguments.index(after: index)
        }
        self.init(instance: instance, server: server)
    }

    /// blockintosh://launch?instance=…&server=…
    init?(url: URL) {
        guard url.scheme?.lowercased() == "blockintosh",
              (url.host ?? url.path.trimmingCharacters(in: CharacterSet(charactersIn: "/"))).lowercased() == "launch",
              let items = URLComponents(url: url, resolvingAgainstBaseURL: false)?.queryItems else { return nil }
        func item(_ name: String) -> String? { items.first { $0.name == name }?.value }
        self.init(instance: item("instance"), server: item("server"))
    }

    init?(instance: String?, server: String?) {
        guard let instance = instance?.trimmingCharacters(in: .whitespaces), !instance.isEmpty else { return nil }
        self.instance = instance
        let server = server?.trimmingCharacters(in: .whitespaces)
        self.server = server?.isEmpty == false ? server : nil
    }

    /// The ID of the installation named: by ID first, else by name
    func resolve(in instances: [(id: String, name: String)]) -> String? {
        (instances.first { $0.id == instance }
            ?? instances.first { $0.name.compare(instance, options: .caseInsensitive) == .orderedSame })?.id
    }
}

#if !QUICK_LAUNCH_PROBE
@MainActor
extension JavaEditionModel {
    /// Starts the installation a quick launch names, once Java Edition's status has loaded
    func quickLaunch(_ request: QuickLaunchRequest, launcher model: LauncherModel) {
        attach(model)
        Task {
            await refresh()
            guard let id = request.resolve(in: instances.map { ($0.id, $0.name) }),
                  let instance = instances.first(where: { $0.id == id }) else {
                let message = "Quick launch: no Java Edition installation is called “" + request.instance + "”."
                error = message
                model.appendLog(message + "\n")
                return
            }
            guard !running else {
                model.appendLog("Quick launch: Minecraft: Java Edition is already running.\n")
                return
            }
            selectedInstanceID = instance.id
            play(instance, server: request.server)
        }
    }
}
#endif
