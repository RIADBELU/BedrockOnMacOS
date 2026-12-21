import Foundation

/// The longer explanations behind Settings' "More about this" (LauncherMore). The one- or two-sentence notes stay beside
/// each setting; these say what a setting needs, when it applies and what to try when it doesn't work. Keep them in step
/// with docs/settings.md and with what the backend does (scripts/launcher_*.py).
enum SettingsHelp {
    static let runtime = """
    Minecraft for Windows is made for Intel and AMD processors. A runtime translates it for Apple silicon. Both runtimes use Blockintosh Wine.

    Rosetta is Apple’s own translator, part of macOS. Blockintosh’s Intel version of Wine runs on it, with GPTK 4, GPTK 3 or Mullion for graphics. Rosetta must be installed: if it isn’t, Play says to run softwareupdate --install-rosetta in Terminal.

    FEX is an open-source translator that comes inside Blockintosh Wine. Wine runs natively on Apple silicon and FEX translates only the game, with Mullion, VKD3D-Proton or GPTK 4 for graphics. It needs macOS 27 or later and nothing else to install.

    The runtime applies to every profile, from the next launch. Each runtime keeps its own renderer and graphics settings; worlds and add-ons are shared between them. New players start on FEX on macOS 28 and later, and on Rosetta before that.

    If Minecraft won’t start, try the other runtime, and look at the launch log (Launcher activity → OPEN LAUNCH LOGS) for the reason.
    """

    static let rosettaRenderers = """
    A renderer turns Minecraft’s DirectX graphics into Metal, the Mac’s graphics system. Each profile keeps its own, from the next launch.

    GPTK 4 is Apple’s Game Porting Toolkit 4. It needs macOS 27 or later. Ray tracing on it is experimental. If menus look purple or see-through, keep Use Metal 3 fallback on.

    GPTK 3 is Apple’s Game Porting Toolkit 3. It needs macOS 15.4 or later. Ray-traced worlds have rendered on it longest.

    Mullion is Blockintosh’s own DirectX 12 and 11 renderer on Metal, for macOS 15 or later, with ray tracing, DLSS and MetalFX upscaling. New profiles start on it. It’s experimental: if Minecraft won’t start, try a GPTK.

    A greyed-out button means this Mac doesn’t meet that renderer’s macOS requirement, or its files are missing.
    """

    static let fexRenderers = """
    A renderer turns Minecraft’s DirectX graphics into Metal, the Mac’s graphics system. Each profile keeps its own, from the next launch. The FEX renderers need macOS 27 or later.

    Mullion is Blockintosh’s own DirectX 12 renderer on Metal. New profiles start on it on FEX. It’s experimental: if Minecraft won’t start, try VKD3D-Proton.

    VKD3D-Proton turns DirectX 12 into Vulkan, which MoltenVK runs on Metal. Profiles from earlier Blockintosh versions keep it on FEX until you change it.

    GPTK 4 is Apple’s Game Porting Toolkit 4 in its Apple silicon version. It shares its ray tracing, DLSS and upscaling settings with GPTK 4 on Rosetta, and is experimental on FEX.

    Mullion and VKD3D-Proton share FEX’s ray tracing, DLSS and upscaling settings. Windows 10 Edition builds always use Mullion on FEX.
    """

    static let intelRenderers = """
    DXVK runs Minecraft on DirectX 11 through Vulkan and MoltenVK. It works on every Intel Mac GPU and is the default.

    VKD3D-Proton runs Minecraft on DirectX 12 through MoltenVK. It’s experimental and needs an AMD Radeon GPU: Intel graphics have no DirectX 12 here. If it won’t start, go back to DXVK.

    MetalFX upscaling, ray tracing and DLSS are for Apple silicon only. Set Minecraft’s resolution and graphics in its own video settings.
    """

    static func rayTracing(_ renderer: String) -> String {
        let lane: String
        switch renderer {
        case "GPTK 4":
            lane = "On GPTK 4 this is experimental. GPTK 4 alone closes the game when a ray-traced world loads; Blockintosh moves its ray-tracing data to GPU-only memory so the world renders. If Minecraft still closes as ray tracing turns on, try GPTK 3. GPTK 4 and GPTK 3 keep separate switches, and DLL injection’s DirectX 11 setting turns ray tracing off while it’s on."
        case "GPTK 3":
            lane = "GPTK 4 and GPTK 3 keep separate switches, and DLL injection’s DirectX 11 setting turns ray tracing off while it’s on."
        case "VKD3D-Proton":
            lane = "On VKD3D-Proton this uses MoltenVK’s ray tracing and is experimental. Blockintosh reports an NVIDIA RTX GPU to Minecraft so it offers ray tracing. On FEX, with ray tracing on and MetalFX spatial upscaling Off, DLSS is used at the DLSS quality you pick, even if the DLSS switch is off."
        default:
            lane = "On Mullion this is experimental. Blockintosh reports an NVIDIA RTX GPU to Minecraft so it offers ray tracing. On FEX, with ray tracing on and MetalFX spatial upscaling Off, DLSS is used at the DLSS quality you pick, even if the DLSS switch is off."
        }
        return """
        Ray tracing (RTX) draws real reflections, shadows and light. This switch lets the renderer offer it to Minecraft; Minecraft still has to turn it on.

        To see it: turn this on, start Minecraft, activate an RTX resource pack (or open a world that comes with one), then turn on ray tracing in Minecraft’s video settings. Vibrant Visuals is a different look and doesn’t need this.

        \(lane)

        If ray tracing doesn’t show up: check the switch is on for the renderer you’re using, close Minecraft completely and start it again, check the RTX pack is active, and look in the launch log for the renderer’s ray-tracing line. Ray tracing is heavy: use DLSS or a lower render distance if it’s slow.
        """
    }

    static func dlss(_ renderer: String) -> String {
        let lane: String
        switch renderer {
        case "GPTK 4", "GPTK 3":
            lane = "On GPTK this uses Apple’s DLSS-to-MetalFX bridge, reports an NVIDIA GPU to Minecraft, and runs GPTK on Metal 3."
        case "VKD3D-Proton":
            lane = "On VKD3D-Proton, DLSS runs on MetalFX’s temporal scaler at the DLSS quality below."
        default:
            lane = "On Mullion, DLSS runs on MetalFX when the game version includes DLSS. Ray Reconstruction needs macOS 26 or later; Frame Generation needs macOS 27 and a game version that has it."
        }
        return """
        DLSS is NVIDIA’s upscaler: the game renders fewer pixels and DLSS fills in the detail, for a higher frame rate. Macs have no NVIDIA GPU, so Blockintosh runs DLSS on Apple’s MetalFX instead.

        Minecraft offers DLSS with ray tracing. Keep Ray tracing on too, then choose DLSS as the upscaler in Minecraft’s video settings.

        \(lane)

        DLSS and MetalFX spatial upscaling don’t stack: turning DLSS on sets spatial upscaling to Off, and picking a spatial factor turns DLSS off.

        If DLSS isn’t offered in Minecraft: check ray tracing is on in Minecraft with an RTX pack, close Minecraft completely and start it again, and check the launch log’s DLSS line.
        """
    }

    static let dlssQuality = """
    The DLSS quality is the size DLSS renders at before upscaling to the window: Ultra Performance at a third, Performance at half, Balanced at 58% and Quality at two thirds. Lower is faster and softer.

    Minecraft always asks for Quality with ray tracing, so Blockintosh uses this choice whichever mode the game asks for. On GPTK, any choice but Quality loads a small Blockintosh DLL into the game to set it, the same way DLL injection does.

    DLSS starts off in new profiles. Turned on, it starts at Ultra Performance on M1 to M4 Macs and Performance on M5 and later. Applies with DLSS on, from the next launch.
    """

    static let spatial = """
    MetalFX spatial upscaling makes Minecraft render at the window’s size divided by the factor, then Apple’s MetalFX scales the picture back up. 1.5× is sharpest, 2× fastest. It works in any world, with or without ray tracing, and needs no change in Minecraft.

    While it’s on, HiDPI resolution is managed for you, and DLSS turns off. On GPTK, Blockintosh also turns off Minecraft’s own upscaling option, so the picture isn’t upscaled twice, and turns it back on when you set this to Off.

    Each renderer family (GPTK, Rosetta’s Mullion and FEX) keeps its own factor, shared with Windows 10 Edition builds and the Dungeons games on it. Changing it restarts that profile’s Wine session on the next launch.

    On FEX, a fanless MacBook Air with ray tracing off always uses 1.5× with DLSS off, to keep it cool.
    """

    static let sharpening = """
    Upscaled pictures look softer. Sharpening brings back detail after MetalFX, more where the picture is soft and less at hard edges, so it doesn’t add halos.

    Automatic matches the factor: none at 1.5×, 10% at 1.75× and 15% at 2×. Pick Off or an amount if you prefer. It only works with spatial upscaling on, from the next launch.
    """

    static let metal3 = """
    GPTK 4 can draw with Metal 4 or Metal 3. With Metal 4, macOS 27 (Golden Gate) can show Minecraft’s menus purple or see-through. This switch keeps GPTK 4 on Metal 3, which doesn’t have that problem.

    It’s on by default on macOS 27 and later. Turn it off only to try Metal 4. It doesn’t change GPTK 4’s macOS 27 requirement. DLSS via MetalFX runs GPTK on Metal 3 either way. Applies from the next launch.
    """

    static let framePacing = """
    VSync waits for your display’s refresh before showing each frame, so the picture doesn’t tear. Off can lower input delay, but uses more power and can tear.

    The frame limit is the most frames per second Minecraft draws; it’s a ceiling, not a promise. Blockintosh paces frames itself and sets Minecraft’s own frame-rate limits to Unlimited, so change it here rather than in Minecraft.

    Both are saved when you press Apply frame pacing, with Minecraft closed, separately for Release and Preview, and apply from the next launch. Minecraft’s options file is backed up first. If they’re greyed out, launch that edition once so Minecraft creates its settings.
    """

    static let backgroundCap = """
    While a game isn’t the app you’re using (you switched apps, hid it or changed Spaces), Blockintosh draws it at the background limit to save battery and keep your Mac cooler. Full speed returns as soon as you switch back. A lower frame limit still wins.

    It applies to every profile, from the next launch. Turn it off if you watch a game in the background and want it smooth.
    """

    static let treatmentCache = """
    Some Macs freeze on Minecraft’s menu on every launch after the first one that worked. Clearing Minecraft’s Flighting and treatments folders (its downloaded experiment settings) fixes that until Minecraft downloads them again.

    With this on, Blockintosh moves both folders into a dated backup before every launch of this profile and edition (Release or Preview). Worlds, options and sign-ins stay. Back up & clear caches now does it once.

    Turn it on only if you see the freeze. It doesn’t apply to the Dungeons games.
    """

    static let gamingServices = """
    Some Minecraft builds stop at launch because they ask for a newer Gaming Services than Blockintosh provides. With this on, Blockintosh starts that build once more, telling it the newer version is there.

    It applies to every profile. A build that really uses newer Gaming Services features still needs a Blockintosh update; the launch log says when that’s the case.
    """

    static let directX11 = """
    DLL injection loads your own 64-bit Windows DLLs into Minecraft after it starts, in list order, after the wait you choose. Only add DLLs you trust; some servers don’t allow client changes.

    Some client DLLs draw their menu through DirectX 11 and don’t show on DirectX 12. This setting starts Minecraft with DirectX 11 while DLLs load. Ray tracing, DLSS, MetalFX and shader packs stay off while it’s on.

    It works on GPTK 4 and GPTK 3. Other renderers have no DirectX 11 mode, so they start Minecraft on DirectX 12 and the launch log says so.

    If a client crashes Minecraft as it starts, try a longer wait.
    """

    static let uwp = """
    Windows 10 Edition builds are the Minecraft for Windows releases from before the GDK version, 0.x included. With this on, Install a build shows them under WIN 10. Your Store account must own Minecraft for Windows; they sign in with the profile’s Xbox account.

    They run on Rosetta with GPTK 4, GPTK 3 or Mullion, and on FEX with Mullion when this Blockintosh has the components. They have no ray tracing or DLSS; MetalFX spatial upscaling and the Metal HUD apply.

    Most builds run on both runtimes; some only start on Rosetta with GPTK. Builds 0.16 to 1.0.0.16 have no mouse support in the game itself. Turning this off moves Install back to Release.
    """

    static let ios = """
    Plays your own copy of Minecraft for iOS natively on Apple silicon with Metal, without Wine. It’s the mobile edition: its worlds are kept apart from your Windows builds, and LeviLamina, BetterRTX and DLL injection don’t apply.

    To get it, Blockintosh installs ipsw from Homebrew, then downloads the newest Minecraft for iOS your Apple Account owns, decrypts it on this Mac and adds it as a build. You need Homebrew and your own copy on your Apple Account. Your Apple Account sign-in goes only to ipsw.

    VSync and the frame limit in Display & performance apply to it. Not available on Blockintosh Intel.
    """
}
