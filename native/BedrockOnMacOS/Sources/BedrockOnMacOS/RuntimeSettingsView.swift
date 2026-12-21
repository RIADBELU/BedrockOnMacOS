import SwiftUI

struct RuntimeSettingsView: View {
    @EnvironmentObject private var model: LauncherModel
    private var fex: Bool { model.engine == LauncherModel.fexEngineID }
    /// Blockintosh Intel: Blockintosh Wine Intel with DXVK (DirectX 11) or VKD3D-Proton (DirectX 12) on MoltenVK
    private var intel: Bool { model.intelBuild }
    private var vkd3d: Bool { model.graphicsBackend == "fex-vkd3d" }
    // Rosetta's Mullion: the x86_64 runtime's matched Mullion (backend "dxmt", its former DXMT name)
    private var rosettaMullion: Bool { !fex && !intel && model.graphicsBackend == "dxmt" }
    private var gptk: Bool { !intel && model.gptkSelected }
    /* A Windows 10 Edition (UWP) build: it runs on Rosetta with GPTK 4, GPTK 3 or Mullion, and on FEX with Mullion when
     * this Blockintosh has the ARM64X components. Of the renderer settings only MetalFX spatial upscaling, its sharpening
     * and the Metal HUD apply to it (it has no ray tracing, and DLSS needs Minecraft's RTX path); the GDK options don't. */
    private var uwpSelected: Bool { !dungeonsSelected && model.selectedBuild?.edition == "uwp" }
    /* Minecraft Dungeons and Dungeons II: MetalFX spatial upscaling, its sharpening and the Metal HUD alone. They have no
     * ray tracing or DLSS here (scripts/launcher_dungeons.py turns both off), and the Bedrock options don't apply. */
    @Environment(\.launcherGame) private var game
    private var dungeonsSelected: Bool { game != .bedrock }
    private var uwpNote: String {
        model.uwpFEXAvailable
            ? "Windows 10 Edition builds run on Rosetta with GPTK 4, GPTK 3 or Mullion, or on FEX with Mullion (D3D11). On FEX they always use Mullion. Only MetalFX upscaling and the Metal HUD apply to them; the GDK options here apply to GDK builds."
            : "Windows 10 Edition builds run on Rosetta with GPTK 4, GPTK 3 or Mullion. This Blockintosh has no FEX components for them, so with FEX selected this build starts on GPTK 3. Only MetalFX upscaling and the Metal HUD apply to them."
    }
    private let vkd3dRTXReason = "Lets Minecraft use ray tracing, through MoltenVK. Needs an RTX resource pack or world, then ray tracing on in Minecraft’s video settings. Applies on the next launch."
    private let vkd3dDLSSReason = "Makes Minecraft offer DLSS with ray tracing, upscaled by MetalFX at the DLSS quality below. Choose DLSS in Minecraft’s video settings. Applies on the next launch."
    private let mullionRTXDetail = "Lets Minecraft use ray tracing on Mullion. Needs an RTX resource pack or world, then ray tracing on in Minecraft’s video settings. Applies on the next launch."
    private let mullionDLSSDetail = "Makes Minecraft offer DLSS with ray tracing, upscaled by MetalFX at the DLSS quality below. Choose DLSS in Minecraft’s video settings. Applies on the next launch."
    private let gptkDLSSDetail = "Makes Minecraft offer DLSS with ray tracing, upscaled by Apple’s MetalFX. Choose DLSS in Minecraft’s video settings. Runs GPTK on Metal 3. Applies on the next launch."
    /// DLSS and spatial upscaling turn each other off (launcher_metalfx, launcher_fex_features, launcher_fex_metalfx)
    private let upscalerNote = "DLSS and MetalFX spatial upscaling don’t stack: turning on DLSS sets spatial upscaling to Off, and picking a factor turns DLSS off. Spatial upscaling works in any world."
    /// What launcher_fex_metalfx.configure_launch does at launch, whatever the switches say
    private let fexLaunchNote = "At launch on FEX: with RTX on and spatial upscaling Off, DLSS is used even if its switch is off. On a fanless MacBook Air with RTX off, 1.5× spatial upscaling is used and DLSS stays off, whatever is set here."
    private var fexInstalled: Bool { model.graphicsBackends.contains { $0.id == "fex-vkd3d" && $0.available } }
    private var rendererName: String {
        if intel { return model.graphicsBackend == "intel-vkd3d" ? "VKD3D-Proton" : "DXVK" }
        if fex { return model.graphicsBackend == "fex-mullion" ? "Mullion" : gptk ? "GPTK 4" : "VKD3D-Proton" }
        return model.graphicsBackend == "dxmt" ? "Mullion" : model.graphicsBackend == "d3dmetal-gptk3" ? "GPTK 3" : "GPTK 4"
    }
    private var graphicsName: String {
        rendererName + (["fex-mullion", "fex-d3dmetal", "dxmt", "intel-vkd3d"].contains(model.graphicsBackend) ? " · Experimental" : "")
    }
    private var graphicsNote: String {
        switch model.graphicsBackend {
        case "d3dmetal-gptk3":
            return "Apple’s Game Porting Toolkit 3, with ray tracing and DLSS; needs macOS 15.4 or later."
        case "dxmt":
            return "Blockintosh’s own DirectX 12 and 11 renderer on Metal, with ray tracing and DLSS, for macOS 15 or later. New profiles start on it. Experimental: try GPTK if Minecraft won’t start."
        case "fex-vkd3d":
            return "Runs DirectX 12 through Vulkan and MoltenVK. Profiles from earlier Blockintosh versions use it on FEX; new profiles start on Mullion."
        case "fex-mullion":
            return "Blockintosh’s own DirectX 12 renderer on Metal. New profiles start on it on FEX. Experimental: try VKD3D-Proton if Minecraft won’t start."
        case "fex-d3dmetal":
            return "Apple’s Game Porting Toolkit 4 for Apple silicon, with DirectX 12 and 11, ray tracing and DLSS. It keeps the same settings as GPTK 4 on Rosetta. Experimental: try Mullion if Minecraft won’t start."
        case "intel-dxvk":
            return "DXVK runs Minecraft on DirectX 11 through Vulkan and MoltenVK, on any Intel Mac GPU. It is the default renderer for Intel Macs."
        case "intel-vkd3d":
            return "VKD3D-Proton runs Minecraft on DirectX 12 through MetalVulkan's MoltenVK. Experimental; it needs an AMD Radeon GPU (Intel graphics have no DirectX 12 here). Use DXVK if it doesn't start."
        default:
            return "Apple’s Game Porting Toolkit 4, with ray tracing and DLSS; needs macOS 27."
        }
    }

    /// An iOS edition build runs natively, with no Wine runtime or Windows graphics pipeline (IOSEdition.swift).
    private var iosSelected: Bool { !dungeonsSelected && model.selectedBuild?.edition == "ios" }

    var body: some View {
        if iosSelected {
            LauncherPanel(title: "RUNTIME") {
                LauncherDetail(title: "Selected build", value: "Minecraft for iOS " + (model.selectedBuild?.version ?? ""))
                LauncherDetail(title: "Runs on", value: "Apple silicon, natively · Metal")
                LauncherNote("Minecraft for iOS runs natively on this Mac, so the Wine runtimes, graphics pipelines and Windows options here don't apply to it. Select a Windows build to change them.")
                LauncherDivider()
                LauncherDetails(title: "Advanced compatibility") {
                    IOSEditionToggle(ios: model.ios)
                }
            }
        } else {
            windowsRuntime
        }
    }

    private var windowsRuntime: some View {
        LauncherPanel(title: "RUNTIME") {
            HStack(spacing: 8) {
                if intel {
                    runtimeButton("Intel", detail: "Blockintosh Wine Intel 7.0", symbol: "cpu", selected: true, engine: LauncherModel.engineID)
                } else {
                    runtimeButton("Rosetta", detail: "Blockintosh Wine 9.0", symbol: "cpu", selected: !fex, engine: LauncherModel.engineID)
                    runtimeButton("FEX", detail: LauncherModel.runsMacOS27 ? "Blockintosh Wine 9.0" : "Needs macOS 27", symbol: "bolt", selected: fex, engine: LauncherModel.fexEngineID)
                        .disabled(!LauncherModel.runsMacOS27 || uwpSelected && !model.uwpFEXAvailable)
                }
            }
            .padding(.bottom, 6)
            if intel {
                LauncherNote("Blockintosh Intel runs Minecraft directly on this Intel Mac with Blockintosh Wine Intel.")
            } else {
                LauncherNote("Rosetta: Apple’s translator runs Minecraft as Intel code, with GPTK or Mullion. FEX: a translator inside Blockintosh Wine, with Mullion, VKD3D-Proton or GPTK 4. For every profile, from the next launch.")
                if !LauncherModel.runsMacOS27 {
                    LauncherNote("FEX and GPTK 4 need macOS 27 or later. Update macOS to use them.")
                }
                LauncherMore(title: "Rosetta and FEX", text: SettingsHelp.runtime)
            }
            if uwpSelected { LauncherNote(uwpNote) }
            LauncherDetail(title: "Wine", value: model.runtimeDescription)
            LauncherDetail(title: "Graphics", value: graphicsName)
            if fex {
                if !fexInstalled {
                    LauncherNote("The bundled FEX runtime is unavailable. Reinstall Blockintosh to restore it.")
                }
            }
            LauncherDivider()
            if intel {
                HStack(spacing: 8) {
                    rendererButton("DXVK", identifier: "intel-dxvk")
                    rendererButton("VKD3D-Proton", identifier: "intel-vkd3d")
                }
            } else if fex {
                HStack(spacing: 8) {
                    rendererButton("VKD3D-Proton", identifier: "fex-vkd3d")
                    rendererButton("Mullion", identifier: "fex-mullion")
                    rendererButton("GPTK 4", identifier: "fex-d3dmetal")
                }.disabled(uwpSelected)
            } else {
                HStack(spacing: 8) {
                    rendererButton("GPTK 4", identifier: "d3dmetal").disabled(!LauncherModel.runsMacOS27)
                        .help(LauncherModel.runsMacOS27 ? "" : "GPTK 4 needs macOS 27 or later.")
                    rendererButton("GPTK 3", identifier: "d3dmetal-gptk3")
                    rendererButton("Mullion", identifier: "dxmt")
                }
            }
            LauncherNote(graphicsNote)
            LauncherMore(title: "Renderers", text: intel ? SettingsHelp.intelRenderers : fex ? SettingsHelp.fexRenderers : SettingsHelp.rosettaRenderers)
            if intel, let reason = intelUnavailableReason { LauncherNote(reason) }
            if !fex && !intel && !model.gptk3Installed { GPTKCompatibilityView() }
            LauncherDivider()
            LauncherDetails(title: rendererName + " settings") {
                if intel {
                    LauncherNote("MetalFX upscaling, ray tracing and DLSS are the Apple-silicon renderers'. Set Minecraft's resolution and graphics in its own video settings.")
                } else if dungeonsSelected {
                    dungeonsRendererSettings
                } else if uwpSelected {
                    uwpRendererSettings.disabled(fex && !model.uwpFEXAvailable)
                } else if fex && !gptk {
                    fexRendererSettings
                } else if rosettaMullion {
                    rosettaMullionSettings
                } else {
                    gptkSettings
                }
                LauncherToggle(title: "Metal performance HUD", detail: "Shows Apple’s overlay with frame rate and GPU use while playing. For every profile, from the next launch.", isOn: $model.metalHUD)
            }
            if !dungeonsSelected {
            LauncherDivider()
            LauncherDetails(title: "Advanced compatibility") {
                LauncherToggle(title: "Gaming Services retry", detail: "If a build stops because it wants newer Gaming Services, starts it once more. For every profile. A build that needs new Gaming Services features still needs a Blockintosh update.",
                    isOn: Binding(get: { model.runtimeCompatibilityRetry }, set: model.setRuntimeCompatibility), more: SettingsHelp.gamingServices)
                    .disabled(!model.canOperate || !model.supportedRuntime || uwpSelected)
                LauncherDivider()
                LauncherToggle(title: "Detailed launch logging", detail: "Adds which Windows libraries load to the launch log, to find a component that’s missing or rejected. Rosetta only; leave off for normal play.", isOn: $model.verboseLogging)
                    .disabled(fex || uwpSelected)
                LauncherDivider()
                LauncherToggle(title: "Input latency tracing", detail: "Record input age and frame timing in the launch log. No keys, text or click positions are saved. Applies on the next launch.", isOn: $model.latencyTrace)
                    .disabled(uwpSelected)
                LauncherDivider()
                LauncherToggle(title: "Use three frame buffers", detail: "Lets one more frame queue up, as older builds did: can raise FPS with no frame limit, but adds a frame of input delay. Applies on the next launch.", isOn: $model.tripleBuffering)
                    .disabled(uwpSelected)
                LauncherNote("Every launch writes a log. Open them from Launcher activity → OPEN LAUNCH LOGS.")
            }
            }
        }
    }

    // VKD3D-Proton and Mullion on FEX share the FEX runtime's preferences.
    @ViewBuilder private var fexRendererSettings: some View {
        LauncherToggle(title: "RTX ray tracing · Experimental", detail: vkd3d ? vkd3dRTXReason : mullionRTXDetail,
            isOn: Binding(get: { model.fexRayTracing }, set: model.setFEXRayTracing), more: SettingsHelp.rayTracing(rendererName))
            .disabled(!model.canOperate)
            .help(vkd3d ? vkd3dRTXReason : "Enable experimental RTX for Mullion on the next launch.")
        LauncherDivider()
        LauncherToggle(title: "DLSS via MetalFX · Experimental", detail: vkd3d ? vkd3dDLSSReason : mullionDLSSDetail,
            isOn: Binding(get: { model.fexDLSS }, set: model.setFEXDLSS), more: SettingsHelp.dlss(rendererName))
            .disabled(!model.canOperate)
            .help(vkd3d ? vkd3dDLSSReason : "Enable experimental DLSS via MetalFX for Mullion on the next launch.")
        LauncherNote(upscalerNote)
        LauncherNote(fexLaunchNote)
        LauncherDivider()
        dlssQualityPicker(selection: Binding(get: { model.fexDLSSQuality }, set: { model.setDLSSQuality($0, lane: "fex") }),
                          enabled: model.fexDLSS)
        LauncherDivider()
        metalFXPicker(selection: Binding(get: { model.fexMetalFXScale }, set: model.setFEXMetalFXScale))
        LauncherDivider()
        sharpeningPicker(selection: Binding(get: { model.fexMetalFXSharpness }, set: { model.setMetalFXSharpness($0, lane: "fex") }),
                         enabled: model.fexMetalFXScale != "off")
        LauncherDivider()
    }

    /* Windows 10 Edition builds: only the renderer lane's MetalFX spatial upscaling and sharpening (the HUD follows),
     * the same preferences GDK builds on that renderer use: GPTK's, Rosetta Mullion's or FEX's. */
    @ViewBuilder private var uwpRendererSettings: some View {
        LauncherNote("Windows 10 Edition builds offer MetalFX spatial upscaling and the Metal HUD. They have no ray tracing, so RTX and DLSS don’t apply. The upscaling setting is shared with GDK builds on " + rendererName + ", and choosing a factor turns DLSS off for them, as it does there.")
        LauncherDivider()
        metalFXSettings
    }

    @ViewBuilder private var dungeonsRendererSettings: some View {
        LauncherNote(game.accessibilityName + " offers MetalFX spatial upscaling and the Metal HUD. Ray tracing and DLSS stay off for it. The upscaling setting is shared with Minecraft on " + rendererName + ".")
        LauncherDivider()
        metalFXSettings
    }

    /// The renderer lane's MetalFX spatial upscaling and sharpening: GPTK's, Rosetta Mullion's or FEX's.
    @ViewBuilder private var metalFXSettings: some View {
        if fex && !gptk {
            metalFXPicker(selection: Binding(get: { model.fexMetalFXScale }, set: model.setFEXMetalFXScale))
            LauncherDivider()
            sharpeningPicker(selection: Binding(get: { model.fexMetalFXSharpness }, set: { model.setMetalFXSharpness($0, lane: "fex") }),
                             enabled: model.fexMetalFXScale != "off")
        } else if rosettaMullion {
            metalFXPicker(selection: Binding(get: { model.mullionMetalFXScale }, set: model.setMullionMetalFXScale))
            LauncherDivider()
            sharpeningPicker(selection: Binding(get: { model.mullionMetalFXSharpness }, set: { model.setMetalFXSharpness($0, lane: "mullion") }),
                             enabled: model.mullionMetalFXScale != "off")
        } else {
            metalFXPicker(selection: Binding(get: { model.gptkMetalFXScale }, set: model.setGPTKMetalFXScale))
            LauncherDivider()
            sharpeningPicker(selection: Binding(get: { model.gptkMetalFXSharpness }, set: model.setGPTKMetalFXSharpness),
                             enabled: model.gptkMetalFXScale != "off")
        }
        LauncherDivider()
    }

    // Rosetta's Mullion keeps its own preferences, apart from FEX's.
    @ViewBuilder private var rosettaMullionSettings: some View {
        LauncherToggle(title: "RTX ray tracing · Experimental", detail: mullionRTXDetail,
            isOn: Binding(get: { model.mullionRayTracing }, set: model.setMullionRayTracing), more: SettingsHelp.rayTracing("Mullion"))
            .disabled(!model.canOperate)
            .help("Enable experimental RTX for Mullion on the next launch.")
        LauncherDivider()
        LauncherToggle(title: "DLSS via MetalFX · Experimental", detail: mullionDLSSDetail,
            isOn: Binding(get: { model.mullionDLSS }, set: model.setMullionDLSS), more: SettingsHelp.dlss("Mullion"))
            .disabled(!model.canOperate)
            .help("Enable experimental DLSS via MetalFX for Mullion on the next launch.")
        LauncherNote(upscalerNote)
        LauncherDivider()
        dlssQualityPicker(selection: Binding(get: { model.mullionDLSSQuality }, set: { model.setDLSSQuality($0, lane: "mullion") }),
                          enabled: model.mullionDLSS)
        LauncherDivider()
        metalFXPicker(selection: Binding(get: { model.mullionMetalFXScale }, set: model.setMullionMetalFXScale))
        LauncherDivider()
        sharpeningPicker(selection: Binding(get: { model.mullionMetalFXSharpness }, set: { model.setMetalFXSharpness($0, lane: "mullion") }),
                         enabled: model.mullionMetalFXScale != "off")
        LauncherDivider()
    }

    @ViewBuilder private var gptkSettings: some View {
        let gptk4 = model.gptk4Selected
        LauncherToggle(title: "Ray tracing" + (gptk4 ? " · Experimental" : ""),
            detail: "Lets Minecraft use ray tracing on " + rendererName + ". Needs an RTX resource pack or world, then ray tracing on in Minecraft’s video settings. Applies on the next launch.",
            isOn: Binding(get: { gptk4 ? model.gptk4RayTracing : model.gptk3RayTracing }, set: model.setGPTKRayTracing),
            more: SettingsHelp.rayTracing(rendererName))
            .disabled(!model.canOperate || !gptk)
            .help("Offer ray tracing to the game on the selected GPTK on the next launch.")
        LauncherDivider()
        LauncherToggle(title: "DLSS via MetalFX · Experimental", detail: gptkDLSSDetail,
            isOn: Binding(get: { model.gptkDLSS }, set: model.setGPTKDLSS), more: SettingsHelp.dlss(rendererName))
            .disabled(!model.canOperate || !gptk)
            .help("Enable experimental DLSS via MetalFX for GPTK on the next launch.")
        LauncherNote(upscalerNote)
        LauncherDivider()
        dlssQualityPicker(selection: Binding(get: { model.gptkDLSSQuality }, set: { model.setDLSSQuality($0, lane: "gptk") }),
                          enabled: model.gptkDLSS)
        LauncherDivider()
        metalFXPicker(selection: Binding(get: { model.gptkMetalFXScale }, set: model.setGPTKMetalFXScale))
        LauncherDivider()
        sharpeningPicker(selection: Binding(get: { model.gptkMetalFXSharpness }, set: model.setGPTKMetalFXSharpness),
                         enabled: model.gptkMetalFXScale != "off")
        LauncherDivider()
        if model.gptk4Selected {
            LauncherToggle(title: "Use Metal 3 fallback", detail: "Runs GPTK 4 on Metal 3 instead of Metal 4. Keep it on with macOS 27 (Golden Gate) if menus look purple or see-through. Applies on the next launch.",
                isOn: Binding(get: { model.metal3Fallback }, set: model.setMetal3Fallback), more: SettingsHelp.metal3)
                .disabled(!model.canOperate)
            LauncherDivider()
        }
    }

    private func sharpeningPicker(selection: Binding<String>, enabled: Bool) -> some View {
        VStack(alignment: .leading, spacing: 12) {
            HStack {
                Text("MetalFX sharpening").font(.system(size: 12, weight: .semibold))
                Spacer()
                Picker("MetalFX sharpening", selection: selection) {
                    Text("Automatic").tag("auto")
                    Text("Off").tag("0")
                    Text("10%").tag("10")
                    Text("15%").tag("15")
                    Text("25%").tag("25")
                }
                .labelsHidden().frame(width: 190)
                .disabled(!model.canOperate || !enabled)
            }
            LauncherNote("Brings back detail after upscaling, more where the picture is soft. Automatic: none at 1.5×, 10% at 1.75×, 15% at 2×. Only with spatial upscaling; applies on the next launch.")
            LauncherMore(title: "MetalFX sharpening", text: SettingsHelp.sharpening)
        }
    }

    private func dlssQualityPicker(selection: Binding<String>, enabled: Bool) -> some View {
        VStack(alignment: .leading, spacing: 12) {
            HStack {
                Text("DLSS quality").font(.system(size: 12, weight: .semibold))
                Spacer()
                Picker("DLSS quality", selection: selection) {
                    Text("Ultra Performance").tag("ultra_performance")
                    Text("Performance").tag("performance")
                    Text("Balanced").tag("balanced")
                    Text("Quality").tag("quality")
                }
                .labelsHidden().frame(width: 190)
                .disabled(!model.canOperate || !enabled)
            }
            LauncherNote("The size DLSS renders at before upscaling: a third (Ultra Performance), half (Performance), 58% (Balanced) or two thirds (Quality) of the window. Lower is faster. Applies with DLSS on the next launch.")
            LauncherMore(title: "DLSS quality", text: SettingsHelp.dlssQuality)
        }
    }

    private func metalFXPicker(selection: Binding<String>) -> some View {
        VStack(alignment: .leading, spacing: 12) {
            HStack {
                Text("MetalFX spatial upscaling").font(.system(size: 12, weight: .semibold))
                Spacer()
                Picker("MetalFX scale", selection: selection) {
                    Text("Off").tag("off")
                    Text("1.5× · Quality").tag("1.5")
                    Text("1.75× · Balanced").tag("1.75")
                    Text("2× · Performance").tag("2")
                }
                .labelsHidden().frame(width: 190)
                .disabled(!model.canOperate)
            }
            LauncherNote("Renders at the window size ÷ the factor, then MetalFX scales it up: more FPS, slightly softer. Works in any world; no Minecraft setting needed. Applies on the next launch.")
            // launcher_metalfx.prepare_options: GDK launches on GPTK only
            if gptk && !dungeonsSelected && !uwpSelected {
                LauncherNote("On GPTK it also turns off Minecraft’s own upscaling option while it’s on, and turns it back on after.")
            }
            LauncherMore(title: "MetalFX spatial upscaling", text: SettingsHelp.spatial)
        }
    }

    /// Why VKD3D-Proton can't be selected on this Mac, as the backend reports it (no AMD GPU, a damaged runtime)
    private var intelUnavailableReason: String? {
        guard let vkd3d = model.graphicsBackends.first(where: { $0.id == "intel-vkd3d" }), !vkd3d.available else { return nil }
        return "VKD3D-Proton isn't available on this Mac: it needs an AMD Radeon GPU, and Intel graphics have no DirectX 12 through MoltenVK."
    }

    private func runtimeButton(_ title: String, detail: String, symbol: String, selected: Bool, engine: String) -> some View {
        Button { model.switchRuntime(engine) } label: {
            HStack(spacing: 10) {
                Image(systemName: symbol).font(.system(size: 16, weight: .semibold))
                VStack(alignment: .leading, spacing: 3) {
                    Text(title).font(.system(size: 13, weight: .bold))
                    Text(detail).font(.system(size: 10)).foregroundStyle(selected ? LauncherTheme.mint.opacity(0.8) : LauncherTheme.muted)
                }
                Spacer(minLength: 0)
                if selected { Image(systemName: "checkmark.circle.fill") }
            }
            .foregroundStyle(selected ? LauncherTheme.mint : LauncherTheme.muted)
            .padding(14).frame(maxWidth: .infinity)
            .background(selected ? LauncherTheme.mint.opacity(0.1) : Color.white.opacity(0.025))
            .clipShape(RoundedRectangle(cornerRadius: LauncherLook.radius(14, 4)))
            .overlay(RoundedRectangle(cornerRadius: LauncherLook.radius(14, 4)).strokeBorder(selected ? LauncherTheme.mint.opacity(0.45) : Color.white.opacity(0.08)))
        }.buttonStyle(.plain).launcherDisabledLook().disabled(!model.canOperate).accessibilityLabel("Use " + title)
    }

    private func rendererButton(_ title: String, identifier: String) -> some View {
        let selected = model.graphicsBackend == identifier
        return Button { model.selectGraphicsBackend(identifier) } label: {
            HStack(spacing: 7) {
                if selected { Image(systemName: "checkmark") }
                Text(title).font(.system(size: 12, weight: .semibold))
            }.frame(maxWidth: .infinity).padding(.vertical, 11)
                .foregroundStyle(selected ? LauncherTheme.mint : LauncherTheme.muted)
                .background(selected ? LauncherTheme.mint.opacity(0.1) : Color.white.opacity(0.025))
                .clipShape(RoundedRectangle(cornerRadius: LauncherLook.radius(11, 4)))
                .overlay(RoundedRectangle(cornerRadius: LauncherLook.radius(11, 4)).strokeBorder(selected ? LauncherTheme.mint.opacity(0.4) : Color.white.opacity(0.08)))
        }.buttonStyle(.plain).launcherDisabledLook()
            .disabled(!model.canOperate || !model.graphicsBackends.contains { $0.id == identifier && $0.available })
            .accessibilityValue(selected ? "Selected" : "Not selected")
    }
}


/// Launcher state (account selection, profiles, settings, prefix registries) saved the first time a different
/// Blockintosh build opened this data. Restoring keeps a copy of the current state first.
struct TransitionRestoreView: View {
    @EnvironmentObject private var model: LauncherModel
    @State private var pending: TransitionSnapshot?

    var body: some View {
        LauncherDetails(title: "Restore from before an update") {
            if model.transitionSnapshots.isEmpty {
                LauncherNote("When a different Blockintosh build first opens your data, its launcher state and prefix registries are saved here. Worlds and games are never changed by an update.")
            }
            ForEach(model.transitionSnapshots.prefix(5)) { snapshot in
                HStack {
                    VStack(alignment: .leading, spacing: 2) {
                        Text("From " + snapshot.title).font(.system(size: 11, weight: .semibold))
                        Text(snapshot.date.formatted(date: .abbreviated, time: .shortened) + " · " + String(snapshot.files) + " files")
                            .font(.system(size: 10)).foregroundStyle(LauncherTheme.muted)
                    }
                    Spacer()
                    Button("Restore") { pending = snapshot }.disabled(!model.canOperate)
                }
            }
        }
        .onAppear { model.loadTransitionSnapshots() }
        .confirmationDialog("Restore launcher state from " + (pending?.title ?? "") + "?",
                            isPresented: Binding(get: { pending != nil }, set: { if !$0 { pending = nil } })) {
            Button("Restore") { if let pending { model.restoreTransitionSnapshot(pending) }; pending = nil }
            Button("Cancel", role: .cancel) { pending = nil }
        } message: {
            Text("Account selection, profiles, settings and prefix registries go back to how that build left them. Your current state is saved first, so this can be undone. Worlds and games are not touched.")
        }
    }
}
