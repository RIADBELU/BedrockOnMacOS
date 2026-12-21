"""Launch licensed Minecraft with a selectable macOS Wine runtime."""
import argparse
import os
from pathlib import Path
import subprocess
import sys
import uuid
from contextlib import ExitStack
import launcher_metalfx
import launcher_diagnostics as diagnostics
from prefix_setup import configure_registry, install_dll, install_gameinput, ensure_gameinput_registration
from threading_runtime import verify_delegate
import launcher_graphics
import launcher_display
import launcher_controllers
import launcher_user_paths
from launcher_wine_paths import profile_prefix, wine_prefix
import launcher_engine
import launcher_metalsharp as metalsharp
import launcher_content_migration
import launcher_shared_content
import launcher_video
from launcher_requirements import require_game_macos, require_loadable_runtime, require_rosetta, runtime_os_error
import launcher_game_host
import launcher_installation
from launcher_paths import RUNTIME_ROOT, ENGINE, LEGACY_ENGINE, canonical_engine, engine_root, default_prefix

def main(launch_context):
    ROOT = Path(__file__).resolve().parent.parent
    runtime = RUNTIME_ROOT
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--engine", choices=(ENGINE, LEGACY_ENGINE, metalsharp.ENGINE, "gamehub-fex", "gamehub-10"), default=ENGINE)
    parser.add_argument("--game-dir", type=Path, help="Launch a separately installed licensed Minecraft build")
    parser.add_argument("--wine", type=Path, help="Use an independently installed macOS Wine executable")
    parser.add_argument("--wine-dllpath", type=Path, help="External Wine component directory for a custom engine")
    parser.add_argument("--prefix", type=Path, help="Use an isolated experimental Wine prefix")
    parser.add_argument("--graphics", type=launcher_graphics.canonical_backend, choices=(*launcher_graphics.BACKENDS, "builtin"), help="Defaults to D3DMetal GPTK 4 beta 4")
    parser.add_argument('--gptk4-metal4', action='store_true', help='Diagnostic: reproduce the macOS 27 Metal 4 regression; requires GPTK 4 and an explicit test prefix')
    parser.add_argument('--metalfx', action='store_true', help='Experimental matched GPTK DLSS-to-MetalFX bridge; requires an explicit test prefix and in-game upscaling')
    parser.add_argument('--metalfx-nvidia', action='store_true', help='Experimental NVIDIA vendor/device identity for the MetalFX launch; requires --metalfx')
    parser.add_argument('--gptk-dxr', choices=('on', 'off'), help='The profile\'s ray tracing preference for GPTK: offer DirectX Raytracing to the game, or refuse it')
    parser.add_argument('--gptk-dlss', action='store_true', help='The profile\'s DLSS via MetalFX for GPTK: the MetalFX bridge and NVIDIA identity, without its trace')
    parser.add_argument('--experimental-vkd3d-runtime', type=Path, help='Matched DXGI/D3D12/MoltenVK diagnostic bundle; requires an explicit isolated prefix')
    parser.add_argument('--experimental-gptk2-runtime', type=Path, help='Pinned complete GPTK 2.0 renderer; requires an explicit isolated Rosetta prefix')
    parser.add_argument('--metal-compatibility-library', type=Path, help='Explicit experimental Metal attachment bridge; requires --experimental-vkd3d-runtime')
    api = parser.add_mutually_exclusive_group()
    api.add_argument('--disable-d3d12', action='store_true', help='Diagnostic: disable D3D12 DLL loading to test whether this game falls back to D3D11')
    api.add_argument('--require-d3d12', action='store_true', help='Diagnostic: disable D3D11 so a D3D12 experiment cannot silently fall back')
    parser.add_argument('--disable-ags', action='store_true', help='Diagnostic: disable the optional AMD AGS helper')
    parser.add_argument("--winegdk-gameinput", action="store_true", help="Use the standalone WineGDK input module in this disposable prefix")
    parser.add_argument("--install-gameinput", action="store_true", help="Extract the licensed game's GameInput payload into this prefix if missing")
    parser.add_argument("--repair-gameinput", action="store_true", help="Restore the licensed GameInput payload during prefix repair")
    parser.add_argument("--native-gameinput", action="store_true", help="Use Microsoft GameInput already installed in this disposable prefix")
    parser.add_argument("--gameinput-probe", action="store_true", help="Test native GameInputCreate instead of Minecraft (implies --native-gameinput)")
    parser.add_argument("--winrt-probe", action="store_true", help="Install WinRT and run its lifecycle probe instead of Minecraft")
    parser.add_argument("--native-threading", action="store_true", help="Use the verified upstream GDK threading delegate for Xbox async calls")
    parser.add_argument("--winrt", action="store_true", help="Install experimental WineGDK WinRT classes in the disposable prefix")
    parser.add_argument("--setup-only", action="store_true", help="Verify/install prefix setup without launching Minecraft")
    parser.add_argument("--editor", action="store_true", help="Launch Bedrock Editor using protocol activation")
    parser.add_argument("--server", help="host or host:port (19132 when left out) to join once Minecraft starts, by protocol activation")
    parser.add_argument("--game-mode", action="store_true", help="Run Minecraft inside the native macOS Game Mode app host")
    parser.add_argument("--hidpi", choices=("on", "off"), default="on" if os.environ.get("BOM_HIDPI") == "1" else "off", help="Render at Retina pixel resolution")
    parser.add_argument('--metal3-fallback', choices=('on', 'off'),
                        default={'1': 'on', '0': 'off'}.get(os.environ.get('BOM_METAL3_FALLBACK')),
                        help='Use Metal 3 to avoid purple/transparent UI on Golden Gate')
    parser.add_argument("--metal-hud", action="store_true", help="Enable Apple Metal Performance HUD for this launch")
    parser.add_argument("--debugger", action="store_true", help="Launch under the selected engine's WineDbg")
    parser.add_argument("--debugger-commands", type=Path, help="WineDbg command file (implies --debugger)")
    parser.add_argument("--startup-trace", type=Path, help="Diagnostic Windows debugger executable")
    parser.add_argument("--trace-log", type=Path, help="Output for the direct startup tracer")
    parser.add_argument("--trace-timeout", type=int, choices=range(1, 601), metavar='1..600', help="Stop the diagnostic game after this many seconds (requires --startup-trace)")
    parser.add_argument("--inspect-rva", action="append", default=[], help="Disassemble START:STOP RVAs from the RAM copy, up to 16 KiB per range")
    parser.add_argument("--trace-rva", action="append", type=lambda value: int(value, 0), default=[], help="One-shot function breakpoint RVA in the licensed main image")
    parser.add_argument("--advanced-freeze-diagnostics", action="store_true")
    parser.add_argument("--debug-channels", default=diagnostics.DEFAULT_DEBUG_CHANNELS)
    args = parser.parse_args()
    args.engine = canonical_engine(args.engine)  # Accept the former engine name.
    if args.experimental_gptk2_runtime and (not args.prefix or args.engine != ENGINE or
            args.graphics not in (None, 'd3dmetal') or args.experimental_vkd3d_runtime or
            args.wine_dllpath or args.gptk4_metal4 or args.metalfx):
        parser.error('--experimental-gptk2-runtime requires an isolated Rosetta D3DMetal launch without other renderer overlays')
    if args.engine == metalsharp.ENGINE:
        metalsharp.require_supported()
    else:
        require_rosetta()
    game_dir = args.game_dir or ROOT / 'artifacts/Minecraft'
    # Play verified this build a moment ago (launcher_service.py); a direct run verifies it here.
    if os.environ.get('BOM_INSTALL_VERIFIED') != str(Path(game_dir).resolve()):
        launcher_installation.verify(game_dir)
    if args.metal_compatibility_library and (not args.experimental_vkd3d_runtime or not args.metal_compatibility_library.resolve().is_file()):
        parser.error('--metal-compatibility-library requires an existing dylib and --experimental-vkd3d-runtime')
    if args.experimental_vkd3d_runtime and (not args.prefix or args.disable_d3d12 or args.engine != ENGINE or args.graphics not in (None, 'builtin')):
        parser.error('--experimental-vkd3d-runtime requires --prefix, ' + ENGINE + ' and builtin graphics, with D3D12 enabled')
    if args.native_gameinput and args.winegdk_gameinput:
        raise SystemExit("Choose one GameInput implementation per launch.")
    if args.repair_gameinput and not (args.install_gameinput and args.native_gameinput and args.setup_only):
        raise SystemExit("GameInput repair requires --install-gameinput, --native-gameinput and --setup-only.")
    if args.wine and not args.prefix:
        raise SystemExit("A custom Wine executable requires --prefix to keep runtime comparisons isolated.")
    if args.engine == metalsharp.ENGINE and (args.wine or args.wine_dllpath or args.advanced_freeze_diagnostics or args.metalfx):
        parser.error('MetalSharp FEX requires its matched runtime without custom DLLs, freeze instrumentation or MetalFX')
    label = args.prefix.name if args.wine else args.engine
    fex = args.engine == "gamehub-fex" and args.wine is None
    engine = engine_root(args.engine)
    wine = args.wine.resolve() if args.wine else engine / "bin/wine"
    graphics = args.graphics or ("builtin" if fex or args.experimental_vkd3d_runtime else launcher_graphics.DEFAULT)
    if args.engine == metalsharp.ENGINE:
        if args.graphics not in (None, *launcher_graphics.FEX_BACKENDS):
            parser.error('MetalSharp FEX requires its matched graphics')
        graphics = args.graphics or 'fex-vkd3d'
    elif graphics in launcher_graphics.FEX_BACKENDS:
        parser.error('ARM64 graphics requires --engine metalsharp-fex')
    if graphics == 'dxmt' and args.wine_dllpath:
        parser.error('Mullion requires its matched runtime stack; custom DLL paths are unavailable')
    if args.gptk4_metal4 and (not args.prefix or graphics != 'd3dmetal'):
        parser.error('--gptk4-metal4 requires an explicit test prefix and GPTK 4 graphics')
    if args.gptk_dxr and graphics not in launcher_graphics.GPTK_BACKENDS:
        parser.error('--gptk-dxr requires GPTK graphics')
    if args.gptk_dlss:
        args.metalfx = args.metalfx_nvidia = True
    if args.metalfx and (not args.prefix or graphics not in launcher_graphics.GPTK_BACKENDS or args.wine_dllpath or args.disable_d3d12 or args.experimental_vkd3d_runtime):
        parser.error('--metalfx requires an explicit test prefix and a complete GPTK D3D12 stack')
    if args.metalfx_nvidia and not args.metalfx:
        parser.error('--metalfx-nvidia requires --metalfx')
    if graphics != "builtin":
        launcher_graphics.require_supported(graphics)
    if graphics in launcher_graphics.BACKENDS:
        require_game_macos(graphics)
    if fex and graphics in launcher_graphics.BACKENDS:
        raise SystemExit("The installed D3DMetal Unix library is x86_64; it cannot serve this native ARM64 engine.")
    game = (args.game_dir or ROOT / "artifacts/Minecraft").expanduser().resolve()
    gdk = ROOT / "artifacts/gdk-build/xgameruntime.dll"
    for path in (game / "Minecraft.Windows.exe", gdk, wine):
        if not path.is_file():
            raise SystemExit("Missing game, GDK DLL, or Wine executable: " + str(path))
    delegate = verify_delegate() if args.native_threading else None
    env = dict(os.environ)
    env.pop('BOM_GAME_HOST_CHAIN', None)
    launcher_controllers.environment(env, wine)
    env['BOM_CPU_RUNTIME'] = args.engine
    if args.advanced_freeze_diagnostics or env.get('BOM_HANG_TRACE') == '1':
        import launcher_hang
        if b'BOM_SYNC_WAIT_' not in (wine.parent.parent / 'lib/wine/x86_64-unix/ntdll.so').read_bytes():
            raise SystemExit('Advanced Freeze Diagnostics requires the separately built Blockintosh Debug runtime.')
        env['BOM_HANG_TRACE'] = '1'
        if not env.get('BOM_LAUNCH_LOG'):
            env = diagnostics.new_launch(env, profile='diagnostic', engine=args.engine, backend=graphics)
        if not env.get('BOM_DIAGNOSTICS_DIR'):
            env = launcher_hang.prepare(env)
    if args.engine == metalsharp.ENGINE:
        # Pin release defaults for reproducible comparisons; never inherit GPTK.
        env['WINEMSYNC'] = '1'
        env['FEX_TSOENABLED'] = '1'
        env.pop('WINEDLLPATH', None)
    if args.engine == ENGINE and args.wine is None:
        env['WINEMSYNC'] = '0'
    # The native Game Mode host loads Wine directly.
    env['GST_PLUGIN_SYSTEM_PATH_1_0'] = str(wine.parent.parent / 'lib/gstreamer-1.0')
    env['GST_PLUGIN_SCANNER'] = str(wine.parent.parent / 'libexec/gstreamer-1.0/gst-plugin-scanner')
    env['GST_PLUGIN_SCANNER_1_0'] = env['GST_PLUGIN_SCANNER']
    # Never inherit Editor mode from a previous launch or the parent shell.
    env.pop('BOM_EDITOR_URI', None)
    env.pop('BOM_CONNECT_URI', None)
    if args.editor and args.server:
        parser.error('--editor and --server can\'t be used together')
    if args.editor:
        scheme = 'minecraft-preview' if launcher_game_host.bundle_for_game(game) == launcher_game_host.PREVIEW_BUNDLE else 'minecraft'
        env['BOM_EDITOR_URI'] = scheme + '://creator/?Editor=true'
    if args.server:
        import launcher_bedrock_connect
        scheme = 'minecraft-preview' if launcher_game_host.bundle_for_game(game) == launcher_game_host.PREVIEW_BUNDLE else 'minecraft'
        env['BOM_CONNECT_URI'] = launcher_bedrock_connect.uri(args.server, scheme)
    env["BOM_GAME_DIR"] = str(game)
    env["BOM_WINE_EXEC"] = str(wine)
    env["BOM_GDK_DLL"] = str(gdk)
    env.pop('BOM_GAME_HOST_EXEC', None)
    if args.game_mode:
        if args.wine or args.engine not in (ENGINE, metalsharp.ENGINE) or args.debugger or args.debugger_commands or args.startup_trace or args.gameinput_probe or args.winrt_probe or args.setup_only:
            parser.error('--game-mode requires a normal mcSoda or MetalSharp Minecraft launch')
        env['BOM_GAME_HOST_EXEC'] = str(launcher_game_host.executable(wine, game=game))

    env["WINEPREFIX"] = str(wine_prefix(args.prefix or default_prefix(args.engine)))
    # Wine gets the path above, which is an alias in /private/tmp when the real one has a folder name Wine cannot
    # use. The profile's library, data recovery and backups compare paths with the profile's own folder, so they get
    # that folder; WINEPREFIX itself is left as Wine needs it.
    profile = profile_prefix(env["WINEPREFIX"])
    env["WINEDEBUG"] = args.debug_channels
    env['BOM_GRAPHICS_BACKEND'] = graphics
    env.pop('BOM_EXPERIMENTAL_VKD3D_RUNTIME', None)
    env.pop('BOM_METAL_COMPATIBILITY_LIBRARY', None)
    if args.metal_compatibility_library:
        env['BOM_METAL_COMPATIBILITY_LIBRARY'] = str(args.metal_compatibility_library.resolve())
    env.pop('BOM_GRAPHICS_DISABLE_D3D12', None)
    if args.disable_d3d12:
        env['BOM_GRAPHICS_DISABLE_D3D12'] = '1'
    if args.metal_hud:
        env["MTL_HUD_ENABLED"] = "1"
    if args.inspect_rva:
        ranges = []
        for value in args.inspect_rva:
            start, stop = (int(part, 0) for part in value.split(":"))
            if not 0 <= start < stop or stop - start > 0x4000:
                raise SystemExit("Inspection ranges must be positive and at most 16 KiB.")
            ranges.append(f"{start}:{stop}")
        env["BOM_INSPECT_RVAS"] = ",".join(ranges)
    else:
        env.pop("BOM_INSPECT_RVAS", None)
    if args.trace_rva and not args.startup_trace:
        raise SystemExit("--trace-rva requires --startup-trace.")
    if args.trace_timeout and not args.startup_trace:
        raise SystemExit("--trace-timeout requires --startup-trace.")
    env.pop('BOM_STARTUP_TRACE_TIMEOUT_SECONDS', None)
    if args.trace_timeout:
        env['BOM_STARTUP_TRACE_TIMEOUT_SECONDS'] = str(args.trace_timeout)
    if any(value < 0 for value in args.trace_rva):
        raise SystemExit("Trace RVAs must be positive.")
    env["BOM_TRACE_RVAS"] = ",".join(hex(value) for value in args.trace_rva)
    if args.startup_trace:
        trace = args.startup_trace.resolve()
        if not trace.is_file():
            raise SystemExit("Startup tracer does not exist.")
        env["BOM_STARTUP_TRACE"] = str(trace)
        trace_log = (args.trace_log or ROOT / "artifacts" / ("startup-" + label + ".log")).resolve()
        env["BOM_STARTUP_TRACE_LOG"] = "Z:" + str(trace_log).replace("/", "\\")
    else:
        env.pop("BOM_STARTUP_TRACE", None)
        env.pop("BOM_STARTUP_TRACE_LOG", None)
    if args.startup_trace and (args.debugger or args.debugger_commands):
        raise SystemExit("Choose one debugger per launch.")
    if args.debugger or args.debugger_commands:
        debugger = wine.parent / "winedbg"
        if not debugger.is_file():
            raise SystemExit("This runtime does not provide a neighboring winedbg executable.")
        env["BOM_WINE_DEBUGGER"] = str(debugger)
        env.pop("BOM_WINE_DEBUG_COMMANDS", None)
        if args.debugger_commands:
            command_file = args.debugger_commands.resolve()
            if not command_file.is_file():
                raise SystemExit("Debugger command file does not exist.")
            env["BOM_WINE_DEBUG_COMMANDS"] = "Z:" + str(command_file).replace("/", "\\")
    else:
        env.pop("BOM_WINE_DEBUGGER", None)
        env.pop("BOM_WINE_DEBUG_COMMANDS", None)
    for key in ("MICROSOFT_WINDOWSAPPRUNTIME_BOOTSTRAP_INITIALIZE_SHOWUI",
                "MICROSOFT_WINDOWSAPPRUNTIME_BOOTSTRAP_INITIALIZE_FAILFAST",
                "MICROSOFT_WINDOWSAPPRUNTIME_DEPLOYMENT_INITIALIZE_ONERRORSHOWUI"):
        env[key] = "0"
    components = []
    # Minecraft uses neither Wine Mono nor Gecko. Their automatic installers
    # can crash at long App Translocation paths and leave Wine's boot incomplete.
    overrides = ["winemenubuilder.exe=d", "mscoree,mshtml=d", "xgameruntime=n,b"]
    if fex:
        components.append(runtime / "downloads/FEX-0826/wine")
        overrides += ["libarm64ecfex=n,b", "libwow64fex=n,b"]
    if graphics != "builtin":
        fallback = None if args.metal3_fallback is None else args.metal3_fallback == 'on'
        plan = launcher_graphics.apply_environment(graphics, env, runtime, d3d11_only=args.disable_d3d12,
                                                  metal4=args.gptk4_metal4, metal3_fallback=fallback,
                                                  dxr=None if args.gptk_dxr is None else args.gptk_dxr == 'on',
                                                  gptk2_runtime=args.experimental_gptk2_runtime)
        components.extend(Path(path) for path in plan['components'])
        overrides.extend(plan['overrides'])
        print('Graphics stack:', plan['description'], flush=True)
        env.pop('BOM_METAL_SHADOW_HEAPS', None)
        if graphics in launcher_graphics.GPTK_BACKENDS and not args.metalfx_nvidia:
            # Blockintosh Wine shows a game that comes with DLSS an NVIDIA GPU, D3DMetal's included (D3DM_VENDOR_ID),
            # and with an NVIDIA GPU Minecraft's ray tracing turns on its own DLSS upscaling. Without the profile's
            # GPTK DLSS, GPTK keeps its own identity (AMD Compatibility Mode), so the game renders at the size it is
            # shown and MetalFX spatial upscaling alone scales it.
            env['D3DM_VENDOR_ID'] = '0x1002'
        if graphics in launcher_graphics.GPTK4_BACKENDS and args.gptk_dxr == 'on':
            # GPTK 4 places acceleration structures and private buffers in shared heaps, which hold neither: the Metal
            # helper makes them in a private twin of the heap (native/metal_shadow_heaps.m)
            env['BOM_METAL_SHADOW_HEAPS'] = '1'
        if env.get('BOM_METALFX_SPATIAL_FACTOR') and graphics in launcher_graphics.GPTK_BACKENDS:
            # the Metal helper upscales the frames D3DMetal presents through Metal 3 command buffers
            env['D3DM_MTL4'] = '0'
            print('MetalFX spatial upscaling: ' + env['BOM_METALFX_SPATIAL_FACTOR'] + 'x; automatic input resolution = output / ' +
                  env['BOM_METALFX_SPATIAL_FACTOR'] + '; sharpening ' +
                  '%g%%' % (100 * float(env.get('BOM_METALFX_SHARPNESS') or 0)) + '.', flush=True)
    else:
        for key in ('WINE_GPTK_LIBD3DSHARED_PATH', 'CX_APPLEGPTK_LIBD3DSHARED_PATH',
                    'CX_ACTIVE_GRAPHICS_BACKEND', 'WINEDLLPATH_PREPEND'):
            env.pop(key, None)
    if args.experimental_vkd3d_runtime:
        plan = launcher_graphics.experimental_d3d12_plan(args.experimental_vkd3d_runtime)
        env['BOM_EXPERIMENTAL_VKD3D_RUNTIME'] = str(args.experimental_vkd3d_runtime.resolve())
        env.update(plan['environment'])
        overrides.extend(plan['overrides'])
        print('Experimental runtime:', env['BOM_EXPERIMENTAL_VKD3D_RUNTIME'], flush=True)
    if args.wine_dllpath:
        components.insert(0, args.wine_dllpath.resolve())
    for component in components:
        if not component.is_dir():
            raise SystemExit("Missing runtime component: " + str(component))
    if components:
        env["WINEDLLPATH"] = ":".join(map(str, components))
    else:
        env.pop("WINEDLLPATH", None)
    env["WINEDLLOVERRIDES"] = ";".join(overrides)
    if args.metalfx:
        env = launch_context.enter_context(launcher_metalfx.launch_environment(plan, env,
            metal4_diagnostic=args.gptk4_metal4, nvidia=args.metalfx_nvidia, trace=not args.gptk_dlss))
        if args.metalfx_nvidia:
            print('Experimental NVIDIA adapter identity: 10de:2684; D3D12 and device capability queries remain enabled.', flush=True)
        print('MetalFX test backend: Metal ' + ('4 diagnostic' if args.gptk4_metal4 else '3 compatibility (per-launch override)'), flush=True)
        print(('DLSS via MetalFX enabled for GPTK; select DLSS in the game.' if args.gptk_dlss else
               'Experimental MetalFX bridge enabled; select upscaling in the game. Gameplay is unverified.'), flush=True)
    if args.disable_d3d12 and graphics == 'builtin':
        # a renderer's plan has its own DirectX 11 rules (launcher_graphics.directx11): its d3d12.dll stays loadable
        env['WINEDLLOVERRIDES'] += ';d3d12,d3d12core=d'
    if args.require_d3d12:
        env['WINEDLLOVERRIDES'] += ';d3d11,d3d10core=d'
    if args.disable_ags:
        env['WINEDLLOVERRIDES'] += ';amd_ags_x64=d'
    print("Runtime:", wine, "| Graphics:", graphics, "| Prefix:", env["WINEPREFIX"], flush=True)
    entries = {r"Software\Microsoft\Windows NT\CurrentVersion\OEM": {"ConsoleMode": 8}}
    if fex:
        for arch, dll in (("amd64", "libarm64ecfex.dll"), ("x86", "libwow64fex.dll")):
            entries[r"Software\Microsoft\Wow64" + "\\" + arch] = {"": dll}
    if args.winrt or args.winrt_probe:
        classes = ("Windows.Security.ExchangeActiveSyncProvisioning.EasClientDeviceInformation",
                   "Windows.System.Profile.AnalyticsInfo", "Windows.System.UserProfile.AdvertisingManager",
                   "Windows.UI.ViewManagement.ApplicationView",
                   "Windows.ApplicationModel.DataTransfer.DataTransferManager",
                   "Windows.ApplicationModel.Core.CoreApplication")
        modules = {name: "twinapi.appcore" for name in classes}
        for name in ("Windows.Data.Json.JsonValue", "Windows.Data.Json.JsonObject", "Windows.Data.Json.JsonArray"):
            modules[name] = "windows.web"
        modules["Windows.Foundation.Metadata.ApiInformation"] = "wintypes"
        modules["Windows.UI.ViewManagement.Core.CoreInputView"] = "windows.ui.core.textinput"
        modules["Microsoft.Windows.Storage.Pickers.FileOpenPicker"] = "blockintosh.pickers"
        # Structure and world exports: the Windows App SDK's picker in current builds, the UWP one in earlier ones
        modules["Microsoft.Windows.Storage.Pickers.FileSavePicker"] = "blockintosh.pickers"
        modules["Windows.Storage.Pickers.FileSavePicker"] = "blockintosh.pickers"
        modules["Windows.Storage.StorageFile"] = "blockintosh.pickers"
        for name, module in modules.items():
            entries[r"Software\Microsoft\WindowsRuntime\ActivatableClassId" + "\\" + name] = {
                "DllPath": "C:\\windows\\system32\\" + module + ".dll", "ThreadingModel": "Both"}
    require_loadable_runtime(wine, env)
    launcher_shared_content.prepare(profile)
    retained_user = launcher_user_paths.user_directory(profile)
    launcher_engine.prepare(wine, env["WINEPREFIX"], env)
    launcher_controllers.apply(wine, env["WINEPREFIX"], env)
    if graphics != "builtin":
        launcher_graphics.prepare_session(wine, env["WINEPREFIX"], env, graphics)
    roaming = launcher_user_paths.apply(wine, env["WINEPREFIX"], env, user=retained_user)
    configure_registry(wine, env["WINEPREFIX"], env, entries)
    launcher_display.apply(wine, env["WINEPREFIX"], env, args.hidpi == "on")
    launcher_shared_content.prepare(profile)
    launcher_content_migration.prepare(wine, profile, env, roaming=roaming)
    # GDK initialization searches the system runtime location, not the game directory.
    system = Path(env["WINEPREFIX"]) / "drive_c/windows/system32"
    if not system.is_dir():
        raise SystemExit("Wine prefix initialization did not create system32.")
    def install_component(source, name):
        if install_dll(source, system / name):
            print("Installed:", name, flush=True)
    install_component(gdk, "xgameruntime.dll")
    if delegate:
        install_component(delegate, "xgameruntime.dll.threading")
        print("Xbox threading: verified native delegate.", flush=True)
    if args.winegdk_gameinput:
        input_dll = ROOT / "artifacts/gameinput-build/gameinput.dll"
        if not input_dll.is_file():
            raise SystemExit("Build scripts/build-gameinput.py first.")
        install_component(input_dll, "GameInput.dll")
        env["WINEDLLOVERRIDES"] += ";gameinput=n,b"
    elif args.native_gameinput or args.gameinput_probe:
        redist = Path(env["WINEPREFIX"]) / "drive_c/Program Files/Microsoft GameInput/x64/GameInputRedist.dll"
        if args.install_gameinput:
            installer = game / "Installers/GameInputRedist.msi"
            install_gameinput(wine, env['WINEPREFIX'], installer, env,
                              repair=args.repair_gameinput)
        if not redist.is_file():
            raise SystemExit("Install the game's bundled Installers/GameInputRedist.msi in this experimental prefix first.")
        # The stock engine's GameInputCreate is a stub. Use the bundled Microsoft
        # implementation, only in this disposable prefix. GameInput.dll forwards
        # to GameInputRedist.dll (native/gameinput_forward): as a second copy of
        # it, a client DLL that loads GameInput.dll by name (Latite's SDL) started
        # a second GameInput beside the game's, which crashed Minecraft.
        forward = ROOT / "artifacts/dll-injector/gameinput_forward.dll"
        install_component(forward if forward.is_file() else redist, "GameInput.dll")
        install_component(redist, "GameInputRedist.dll")
        ensure_gameinput_registration(wine, env["WINEPREFIX"], env)
        env["WINEDLLOVERRIDES"] += ";gameinput,gameinputredist=n,b"
    if args.winrt or args.winrt_probe:
        winrt = ROOT / "artifacts/winrt-build/twinapi.appcore.dll"
        if not winrt.is_file():
            raise SystemExit("Install the WinRT DLLs first: scripts/winrt_cache.py install.")
        for name in ("twinapi.appcore", "wintypes", "windows.ui.core.textinput", "windows.web", "blockintosh.pickers"):
            install_component(ROOT / "artifacts/winrt-build" / (name + ".dll"), name + ".dll")
        env["WINEDLLOVERRIDES"] += ";twinapi.appcore,wintypes,windows.ui.core.textinput,windows.web,blockintosh.pickers=n,b"
    if args.setup_only:
        print("Prefix setup verified; Minecraft was not launched.", flush=True)
        return
    edition = 'preview' if launcher_game_host.bundle_for_game(game) == launcher_game_host.PREVIEW_BUNDLE else 'release'
    if not args.gameinput_probe and not args.winrt_probe:
        # The game prunes premium_cache by itself; put the player's global skin packs back.
        import launcher_global_skins
        launcher_global_skins.restore(profile, edition, emit=lambda message: print(message, flush=True))
    if not args.gameinput_probe and not args.winrt_probe and graphics in launcher_graphics.BACKENDS:
        import launcher_treatment_cache
        launcher_treatment_cache.prepare(env['WINEPREFIX'], edition, env,
                                        emit=lambda message: print(message, flush=True))
        launcher_video.prepare(env['WINEPREFIX'], edition, graphics, env)
        launcher_metalfx.prepare_options(env['WINEPREFIX'], edition, graphics, env)
    if args.game_mode:
        launcher_game_host.prepare_session(wine, env)
    print("Starting licensed Minecraft" + (" with Metal HUD enabled." if args.metal_hud else "."), flush=True)
    if args.gameinput_probe:
        probe = ROOT / "artifacts/gameinput_probe.exe"
        log = ROOT / "artifacts" / ("gameinput-probe-" + label + ".log")
        subprocess.run([str(wine), str(probe), "Z:" + str(log).replace("/", "\\")],
                       env=env, check=True, timeout=120)
        print(log.read_text(), end="")
        raise SystemExit(0)
    if args.winrt_probe:
        probe = ROOT / "artifacts/winrt-build/winrt_probe.exe"
        log = ROOT / "artifacts" / ("winrt-probe-" + label + ".log")
        subprocess.run([str(wine), str(probe), "Z:" + str(log).replace("/", "\\")],
                       env=env, check=True, timeout=120)
        print(log.read_text(), end="")
        raise SystemExit(0)
    env['BOM_LAUNCH_ATTEMPT'] = uuid.uuid4().hex
    import launcher_auth
    core = launcher_auth.core_path() if launcher_auth.enabled() else ROOT / "upstream/xodus/target/release/xodus-cli"
    result = subprocess.run([str(core), "run",
                    str(game), str(ROOT / "scripts/wine-handoff.py")],
                   env=env)
    diagnostics.finish_xodus(result, env)


if __name__ == "__main__":
    try:
        with ExitStack() as launch_context:
            main(launch_context)
    except KeyboardInterrupt:
        print("\nLaunch interrupted.", file=sys.stderr)
        raise SystemExit(130)
    except RuntimeError as error:
        raise SystemExit(str(error))
    except OSError as error:
        raise SystemExit(runtime_os_error(error))
    except subprocess.TimeoutExpired:
        raise SystemExit("Wine command timed out; see the last reported setup or probe stage.")
    except subprocess.CalledProcessError as error:
        print(f"Child command failed (raw return code {error.returncode}, exit status {diagnostics.exit_status(error.returncode)}): {error.cmd[0]}", file=sys.stderr)
        raise SystemExit(diagnostics.exit_status(error.returncode))
