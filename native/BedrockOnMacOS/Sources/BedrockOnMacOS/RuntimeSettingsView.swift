import SwiftUI

struct RuntimeSettingsView: View {
    @EnvironmentObject private var model: LauncherModel
    private var fex: Bool { model.engine == LauncherModel.fexEngineID }
    private var vkd3d: Bool { model.graphicsBackend == "fex-vkd3d" }
    // Rosetta's Mullion: the x86_64 runtime's matched Mullion (backend "dxmt", its former DXMT name)
    private var rosettaMullion: Bool { !fex && model.graphicsBackend == "dxmt" }
    private var gptk: Bool { !fex && ["d3dmetal", "d3dmetal-gptk3"].contains(model.graphicsBackend) }
    /* A Windows 10 Edition (UWP) build: it runs on Rosetta with GPTK 4, GPTK 3 or Mullion, and on FEX with Mullion when
     * this Blockintosh has the ARM64X components. Of the renderer settings only MetalFX spatial upscaling, its sharpening
     * and the Metal HUD apply to it (it has no ray tracing, and DLSS needs Minecraft's RTX path); the GDK options don't. */
    private var uwpSelected: Bool { model.selectedBuild?.edition == "uwp" }
    /* Minecraft Dungeons and Dungeons II: MetalFX spatial upscaling, its sharpening and the Metal HUD alone. They have no
     * ray tracing or DLSS here (scripts/launcher_dungeons.py turns both off), and the Bedrock options don't apply. */
    @Environment(\.launcherGame) private var game
    private var dungeonsSelected: Bool { game != .bedrock }
    private var uwpNote: String {
        model.uwpFEXAvailable
            ? "Windows 10 Edition builds run on Rosetta with GPTK 4, GPTK 3 or Mullion, or on FEX with Mullion (D3D11). On FEX they always use Mullion. Only MetalFX upscaling and the Metal HUD apply to them; the GDK options here apply to GDK builds."
            : "Windows 10 Edition builds run on Rosetta with GPTK 4, GPTK 3 or Mullion. This Blockintosh has no FEX components for them, so with FEX selected this build starts on GPTK 3. Only MetalFX upscaling and the Metal HUD apply to them."
    }
    private let vkd3dRTXReason = "Experimental on VKD3D: ray-traced worlds through MoltenVK's ray tracing. Use an RTX resource pack and turn on ray tracing in Minecraft's video settings. Applies on the next launch."
    private let vkd3dDLSSReason = "Experimental on VKD3D: DLSS runs on MetalFX's temporal scaler, rendering at half resolution (Performance) for ray tracing's sake. Select DLSS in-game. Applies on the next launch."
    private let mullionRTXDetail = "Expose Mullion’s DXR support for ray-traced worlds. Enable ray tracing in Minecraft with a compatible resource pack. Applies on the next launch."
    private let mullionDLSSDetail = "Use Mullion’s MetalFX bridge when this game version includes DLSS. Select DLSS in-game. Ray Reconstruction requires macOS 26; Frame Generation requires macOS 27 and game support. Applies on the next launch."
    private let gptkDLSSDetail = "Use Apple’s DLSS-to-MetalFX bridge and report an NVIDIA GPU, so Minecraft offers DLSS. Select DLSS in-game. Runs GPTK on Metal 3. Applies on the next launch."
    private var fexInstalled: Bool { model.graphicsBackends.contains { $0.id == "fex-vkd3d" && $0.available } }
    private var availableIntelRendererNames: [String] {
        model.graphicsBackends
            .filter { $0.id.hasPrefix("intel-") && $0.available }
            .map { $0.id == "intel-dxvk" ? "DXVK" : "VKD3D-Proton" }
    }
    private var unavailableIntelRenderers: [GraphicsBackend] {
        model.graphicsBackends.filter { $0.id.hasPrefix("intel-") && !$0.available }
    }
    private var rendererName: String {
        if fex { return model.graphicsBackend == "fex-mullion" ? "Mullion" : "VKD3D-Proton" }
        if model.graphicsBackend == "intel-dxvk" { return "DXVK" }
        if model.graphicsBackend == "intel-vkd3d" { return "VKD3D-Proton" }
        return model.graphicsBackend == "dxmt" ? "Mullion" : model.graphicsBackend == "d3dmetal-gptk3" ? "GPTK 3" : "GPTK 4"
    }
    private var graphicsName: String {
        rendererName + (model.graphicsBackend == "fex-mullion" || model.graphicsBackend == "dxmt" ||
                        model.graphicsBackend.hasPrefix("intel-") ? " · Experimental" : "")
    }
    private var graphicsNote: String {
        switch model.graphicsBackend {
        case "d3dmetal-gptk3":
            return "GPTK 3 offers performance close to GPTK 4 and supports experimental RTX features. Requires macOS 15.0 or later."
        case "dxmt":
            return "Mullion is an experimental DirectX 12 and 11 renderer on Metal for macOS 15.0 or later, with ray tracing, DLSS via MetalFX and MetalFX upscaling. Memory usage can be high; GPTK 4 remains the recommended Rosetta pipeline."
        case "fex-vkd3d":
            return "VKD3D-Proton is the default graphics pipeline for FEX and offers the best performance."
        case "fex-mullion":
            return "Mullion is an experimental DirectX 12 renderer on Metal. Memory usage can be high; VKD3D-Proton remains the recommended FEX pipeline."
        case "intel-dxvk":
            return "On a tested 2019 MacBook Pro with Radeon Pro 5500M, DXVK reached a world but averaged about 3 FPS with flickering, terrain seams and tearing. Other Intel GPUs remain untested."
        case "intel-vkd3d":
            return "On the tested 2019 MacBook Pro with Radeon Pro 5500M, VKD3D-Proton crashed at startup during an ETC2 texture upload. Other Intel GPUs remain untested; ray tracing and MetalFX are unavailable in the Intel build."
        default:
            return "GPTK 4 is the default graphics pipeline for Rosetta and offers the best performance. Requires macOS 27.0 or later."
        }
    }

    var body: some View {
        LauncherPanel(title: "RUNTIME") {
            if model.intelBuild {
                LauncherDetail(title: "Runtime", value: "x86_64 build")
            } else {
                HStack(spacing: 8) {
                    runtimeButton("Rosetta", detail: "Blockintosh Wine 6.0", symbol: "cpu", selected: !fex, engine: LauncherModel.engineID)
                    runtimeButton("FEX", detail: "Blockintosh Wine 6.0", symbol: "bolt", selected: fex, engine: LauncherModel.fexEngineID)
                        .disabled(uwpSelected && !model.uwpFEXAvailable)
                }
                .padding(.bottom, 6)
            }
            if uwpSelected { LauncherNote(uwpNote) }
            LauncherDetail(title: "Wine", value: fex ? "Blockintosh Wine 6.0 · Wine 11.22 · FEX"
                : model.intelBuild ? "Blockintosh Wine 6.0 · Wine 11.22 · x86_64"
                : "Blockintosh Wine 6.0 · Wine 11.22 · Rosetta")
            LauncherDetail(title: "Graphics", value: graphicsName)
            if fex {
                if !fexInstalled {
                    LauncherNote("The bundled FEX runtime is unavailable. Reinstall Blockintosh to restore it.")
                }
            }
            LauncherDivider()
            if model.intelBuild {
                HStack(spacing: 8) {
                    rendererButton("VKD3D-Proton", identifier: "intel-vkd3d")
                    rendererButton("DXVK", identifier: "intel-dxvk")
                }
                LauncherNote(graphicsNote)
                LauncherDetail(title: "Intel graphics drivers", value: availableIntelRendererNames.isEmpty
                    ? "No compatible renderer on this Mac"
                    : "Vulkan · MoltenVK · " + availableIntelRendererNames.joined(separator: " · ") + " · Bundled")
                ForEach(unavailableIntelRenderers) { renderer in
                    LauncherNote(renderer.description)
                }
                if availableIntelRendererNames.isEmpty {
                    LauncherNote("Neither Intel Vulkan renderer can run Minecraft on this Mac. On an M-series Mac, use the Apple-silicon Blockintosh build.")
                }
                LauncherNote("The Intel build is experimental. Physical testing currently covers one 2019 MacBook Pro with Radeon Pro 5500M; both renderers have serious reported issues. On Apple silicon, its x86_64 runtime runs through Rosetta. FEX, GPTK and MetalFX options are intentionally unavailable.")
            } else if fex {
                HStack(spacing: 8) {
                    rendererButton("VKD3D-Proton", identifier: "fex-vkd3d")
                    rendererButton("Mullion", identifier: "fex-mullion")
                }.disabled(uwpSelected)
            } else {
                HStack(spacing: 8) {
                    rendererButton("GPTK 4", identifier: "d3dmetal")
                    rendererButton("GPTK 3", identifier: "d3dmetal-gptk3")
                    rendererButton("Mullion", identifier: "dxmt")
                }
            }
            LauncherNote(graphicsNote)
            if !fex && !model.gptk3Installed { GPTKCompatibilityView() }
            Group { // Swift 5.8: at most 10 views per builder
            LauncherDivider()
            if !model.intelBuild {
                LauncherDetails(title: rendererName + " settings") {
                    if dungeonsSelected {
                        dungeonsRendererSettings
                    } else if uwpSelected {
                        uwpRendererSettings.disabled(fex && !model.uwpFEXAvailable)
                    } else if fex {
                        fexRendererSettings
                    } else if rosettaMullion {
                        rosettaMullionSettings
                    } else {
                        gptkSettings
                    }
                    LauncherToggle(title: "Metal performance HUD", detail: "Show Apple’s performance overlay while playing.", isOn: $model.metalHUD)
                }
            }
            if !dungeonsSelected {
            LauncherDivider()
            LauncherDetails(title: "Advanced compatibility") {
                LauncherToggle(title: "Gaming Services retry", detail: "Retries once if a build requests newer Gaming Services. Applies to all profiles; unsupported GDK interfaces still need a runtime update.",
                    isOn: Binding(get: { model.runtimeCompatibilityRetry }, set: model.setRuntimeCompatibility))
                    .disabled(!model.canOperate || !model.supportedRuntime || uwpSelected)
                LauncherDivider()
                LauncherToggle(title: "Windows 10 Edition (UWP) builds · Experimental", detail: model.uwpAvailable
                    ? (model.uwpFEXAvailable
                        ? "Offer the pre-GDK Windows 10 Edition builds under Install a build (WIN 10). Your Store account must own Minecraft for Windows. They run on Rosetta (GPTK 4, GPTK 3 or Mullion) or FEX (Mullion) and sign in with the profile’s Xbox account."
                        : "Offer the pre-GDK Windows 10 Edition builds under Install a build (WIN 10). Your Store account must own Minecraft for Windows. They run on Rosetta and sign in with the profile’s Xbox account.")
                    : "This Blockintosh build doesn’t include the Windows 10 Edition components.",
                    isOn: Binding(get: { model.uwpExperimental }, set: model.setUWPExperimental))
                    .disabled(!model.canOperate || !model.uwpAvailable)
                LauncherDivider()
                TransitionRestoreView()
                LauncherDivider()
                LauncherToggle(title: "Detailed launch logging", detail: "Record module loading in the launch log to diagnose missing or rejected components. Leave off for normal play.", isOn: $model.verboseLogging)
                    .disabled(fex || uwpSelected)
                LauncherDivider()
                LauncherToggle(title: "Input latency tracing", detail: "Record input age and frame timing in the launch log. No keys, text or click positions are saved. Applies on the next launch.", isOn: $model.latencyTrace)
                    .disabled(uwpSelected)
                LauncherDivider()
                LauncherToggle(title: "Use three frame buffers", detail: "Restore the previous buffering. Can raise uncapped FPS but adds a queued frame of delay. Applies on the next launch.", isOn: $model.tripleBuffering)
                    .disabled(uwpSelected)
                LauncherNote("Every launch writes a log. Open them from Launcher activity → OPEN LAUNCH LOGS.")
            }
            }
        }
    }

    // VKD3D-Proton and Mullion on FEX share the FEX runtime's preferences.
    @ViewBuilder private var fexRendererSettings: some View {
        LauncherToggle(title: "RTX ray tracing · Experimental", detail: vkd3d ? vkd3dRTXReason : mullionRTXDetail,
            isOn: Binding(get: { model.fexRayTracing }, set: model.setFEXRayTracing))
            .disabled(!model.canOperate)
            .help(vkd3d ? vkd3dRTXReason : "Enable experimental RTX for Mullion on the next launch.")
        LauncherDivider()
        LauncherToggle(title: "DLSS via MetalFX · Experimental", detail: vkd3d ? vkd3dDLSSReason : mullionDLSSDetail,
            isOn: Binding(get: { model.fexDLSS }, set: model.setFEXDLSS))
            .disabled(!model.canOperate)
            .help(vkd3d ? vkd3dDLSSReason : "Enable experimental DLSS via MetalFX for Mullion on the next launch.")
        LauncherNote("Enabling DLSS turns spatial upscaling Off. Choosing a spatial factor turns DLSS off. Spatial upscaling works without game-side DLSS support.")
        Group { // Swift 5.8: at most 10 views per builder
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
        if fex {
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
            isOn: Binding(get: { model.mullionRayTracing }, set: model.setMullionRayTracing))
            .disabled(!model.canOperate)
            .help("Enable experimental RTX for Mullion on the next launch.")
        LauncherDivider()
        LauncherToggle(title: "DLSS via MetalFX · Experimental", detail: mullionDLSSDetail,
            isOn: Binding(get: { model.mullionDLSS }, set: model.setMullionDLSS))
            .disabled(!model.canOperate)
            .help("Enable experimental DLSS via MetalFX for Mullion on the next launch.")
        LauncherNote("Enabling DLSS turns spatial upscaling Off. Choosing a spatial factor turns DLSS off. Spatial upscaling works without game-side DLSS support.")
        Group { // Swift 5.8: at most 10 views per builder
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
    }

    @ViewBuilder private var gptkSettings: some View {
        let gptk4 = model.graphicsBackend == "d3dmetal"
        LauncherToggle(title: "Ray tracing" + (gptk4 ? " · Experimental" : ""),
            detail: gptk4 ? "Offer DirectX Raytracing to the game on GPTK 4. Blockintosh places GPTK 4’s acceleration structures in GPU-only memory, which GPTK 4 alone does not, so ray-traced worlds render instead of closing the game. Applies on the next launch."
                          : "Offer DirectX Raytracing to the game, so Minecraft’s ray-traced worlds can turn RTX on. Applies on the next launch.",
            isOn: Binding(get: { gptk4 ? model.gptk4RayTracing : model.gptk3RayTracing }, set: model.setGPTKRayTracing))
            .disabled(!model.canOperate || !gptk)
            .help("Offer ray tracing to the game on the selected GPTK on the next launch.")
        LauncherDivider()
        LauncherToggle(title: "DLSS via MetalFX · Experimental", detail: gptkDLSSDetail,
            isOn: Binding(get: { model.gptkDLSS }, set: model.setGPTKDLSS))
            .disabled(!model.canOperate || !gptk)
            .help("Enable experimental DLSS via MetalFX for GPTK on the next launch.")
        LauncherNote("Enabling DLSS turns spatial upscaling Off. Choosing a spatial factor turns DLSS off. Spatial upscaling works without game-side DLSS support.")
        LauncherDivider()
        dlssQualityPicker(selection: Binding(get: { model.gptkDLSSQuality }, set: { model.setDLSSQuality($0, lane: "gptk") }),
                          enabled: model.gptkDLSS)
        LauncherDivider()
        metalFXPicker(selection: Binding(get: { model.gptkMetalFXScale }, set: model.setGPTKMetalFXScale))
        LauncherDivider()
        sharpeningPicker(selection: Binding(get: { model.gptkMetalFXSharpness }, set: model.setGPTKMetalFXSharpness),
                         enabled: model.gptkMetalFXScale != "off")
        LauncherDivider()
        if model.graphicsBackend == "d3dmetal" {
            LauncherToggle(title: "Use Metal 3 fallback", detail: "Recommended on macOS Golden Gate to avoid purple or transparent UI with GPTK 4. Applies on the next launch.",
                isOn: Binding(get: { model.metal3Fallback }, set: model.setMetal3Fallback))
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
            LauncherNote("Sharpens the upscaled image, more where detail is soft and less at hard edges. Automatic matches the scale: none at 1.5×, 10% at 1.75×, 15% at 2×. Applies with spatial upscaling on the next launch.")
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
            LauncherNote("The resolution DLSS renders at before upscaling: Ultra Performance at a third, Performance at half, Balanced at 58%, Quality at two thirds of the output. Used whichever mode the game asks for. Applies with DLSS on the next launch.")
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
            LauncherNote("Automatically renders at output resolution ÷ the selected factor, then upscales with MetalFX. No in-game resolution changes needed. Applies on the next launch.")
        }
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
        }.buttonStyle(.plain).disabled(!model.canOperate).accessibilityLabel("Use " + title)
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
        }.buttonStyle(.plain)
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
