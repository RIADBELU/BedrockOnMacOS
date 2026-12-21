#!/usr/bin/env python3
"""Expose licensed decrypted images on Xodus's verified RAM disk to Wine."""
import os
from pathlib import Path, PureWindowsPath
import plistlib
import subprocess
import struct
import sys
import launcher_graphics
import launcher_metalfx
import launcher_fex_metalfx
import launcher_video
import launcher_controllers
import launcher_ramdisk
import launcher_diagnostics as diagnostics

def plist(command):
    return plistlib.loads(subprocess.run(command, check=True, capture_output=True).stdout)

ram = Path(os.environ.get("XODUS_RAMDISK_DIR", "")).resolve()
game = Path(os.environ["BOM_GAME_DIR"]).resolve()
wine = Path(os.environ["BOM_WINE_EXEC"]).resolve()
# macOS strips DYLD_* on the way into this handoff. Restore WineBus's SDL search path before anything here runs
# Wine (LeviLamina's PeEditor starts the session's services, WineBus among them, before the game host does).
launcher_controllers.sdl_search_path(os.environ, wine)
info = plist(["/usr/sbin/diskutil", "info", "-plist", str(ram)])
device = "/dev/" + info["DeviceIdentifier"]
images = plist(["/usr/bin/hdiutil", "info", "-plist"])["images"]
if not any(str(image.get("image-path", "")).startswith("ram://") and
           any(entry.get("dev-entry") == device for entry in image.get("system-entities", []))
           for image in images):
    raise SystemExit("Refusing to stage plaintext outside a verified RAM disk.")
if Path(info["MountPoint"]).resolve() != ram:
    raise SystemExit("Unexpected RAM disk mount point.")
stage = ram / "BedrockOnMacOS"
stage.mkdir(mode=0o700)
ntroot = ("\\??\\Z:" + str(game).replace("/", "\\") + "\\").casefold()
entries = {}
for entry in os.environ.get("WINE_DLL_FILE_MAP", "").split("|"):
    fd, _, ntname = entry.partition(":")
    if not fd.isdigit() or not ntname.casefold().startswith(ntroot):
        raise SystemExit("Invalid inherited image map.")
    relative = PureWindowsPath(ntname[len(ntroot):])
    if relative.is_absolute() or ".." in relative.parts:
        raise SystemExit("Invalid mapped image path.")
    destination = stage.joinpath(*relative.parts)
    destination.parent.mkdir(parents=True, exist_ok=True)
    launcher_ramdisk.transfer_image(int(fd), destination, ram)
    # Same 16 MiB PE stack reserve fix used by BedrockOnLinux (MIT),
    # applied only to the licensed plaintext image on the RAM disk.
    with destination.open("r+b") as image:
        header = image.read(0x400)
        if header[:2] == b"MZ":
            pe = struct.unpack_from("<I", header, 0x3c)[0]
            optional = pe + 24
            if optional + 80 <= len(header) and header[pe:pe + 4] == bytes.fromhex("50450000") and struct.unpack_from("<H", header, optional)[0] == 0x20b:
                reserve = struct.unpack_from("<Q", header, optional + 72)[0]
                if reserve < 0x1000000:
                    image.seek(optional + 72)
                    image.write(struct.pack("<Q", 0x1000000))
    entries[ntname.casefold()] = destination

# All decrypted destinations already exist. Link an entire asset directory
# only when it has no staged encrypted descendants; otherwise recurse.
def link_assets(source_dir, destination_dir):
    for source in source_dir.iterdir():
        if source.name.startswith(".xodus"):
            continue
        destination = destination_dir / source.name
        if destination.exists() or destination.is_symlink():
            if source.is_dir() and destination.is_dir() and not destination.is_symlink():
                link_assets(source, destination)
            continue
        destination.symlink_to(source, target_is_directory=source.is_dir())
link_assets(game, stage)
import launcher_enhancements
launcher_enhancements.prepare_launch(Path(os.environ['WINEPREFIX']), game, stage, wine, dict(os.environ))
# a LeviLamina session: the worlds saved while it runs are listed under LeviLamina as played with its mods
mod_session = launcher_enhancements.begin_mod_session(Path(os.environ['WINEPREFIX']), game)
launcher_metalfx.stage_bridge(os.environ, stage)
backend = os.environ.get('BOM_GRAPHICS_BACKEND', 'builtin')
if os.environ.get('BOM_EXPERIMENTAL_VKD3D_RUNTIME'):
    plan = launcher_graphics.experimental_d3d12_plan(os.environ['BOM_EXPERIMENTAL_VKD3D_RUNTIME'])
    launcher_graphics.stage_native(plan, stage)
elif backend != 'builtin':
    plan = launcher_graphics.runtime_plan(backend,
        d3d11_only=os.environ.get('BOM_GRAPHICS_DISABLE_D3D12') == '1')
    launcher_graphics.stage_native(plan, stage)
extra = Path(os.environ["BOM_GDK_DLL"]).resolve()
destination = stage / "xgameruntime.dll"
if destination.exists() or destination.is_symlink():
    raise SystemExit("Game already has an xgameruntime.dll; refusing to replace it.")
destination.symlink_to(extra)
if len(sys.argv) != 2 or sys.argv[1].casefold() not in entries:
    raise SystemExit("No mapped main executable selected.")
env = dict(os.environ)
env.pop("WINE_DLL_FILE_MAP", None)
import launcher_arke_bridge
launcher_arke_bridge.prepare(stage, backend, env)
launcher_fex_metalfx.prepare(backend, stage, env)
bridge = None
if env.get('BOM_METAL_COMPATIBILITY_LIBRARY'):
    if not env.get('BOM_EXPERIMENTAL_VKD3D_RUNTIME'):
        raise SystemExit('Metal compatibility injection requires the explicit experimental runtime.')
    bridge = Path(env['BOM_METAL_COMPATIBILITY_LIBRARY']).resolve()
    if not bridge.is_file():
        raise SystemExit('Missing Metal compatibility library.')
    print('Metal attachment compatibility:', bridge, flush=True)
print("Licensed main image staged on verified RAM disk.", flush=True)
if env.get("BOM_INSPECT_RVAS"):
    image_path = entries[sys.argv[1].casefold()]
    with image_path.open("rb") as source:
        header = source.read(0x400)
    pe = struct.unpack_from("<I", header, 0x3c)[0]
    base = struct.unpack_from("<Q", header, pe + 24 + 24)[0]
    for value in env["BOM_INSPECT_RVAS"].split(","):
        start, stop = (int(part) for part in value.split(":"))
        if not 0 <= start < stop or stop - start > 0x4000:
            raise SystemExit("Invalid inspection range.")
        subprocess.run(["x86_64-w64-mingw32-objdump", "-d", f"--start-address={base + start}",
                        f"--stop-address={base + stop}", str(image_path)], check=True)
runner = env.get("BOM_WINE_DEBUGGER", str(wine))
bootstrap = []
if env.get('BOM_GAME_HOST_EXEC'):
    import launcher_game_host
    host = launcher_game_host.executable(wine, game=game)
    if str(host) != env['BOM_GAME_HOST_EXEC'] or env.get('BOM_WINE_DEBUGGER') or env.get('BOM_STARTUP_TRACE'):
        raise SystemExit('Invalid Game Mode host launch configuration.')
    # The verified native host is the game's own process on both runtimes. FEX launches used to run start.exe
    # /exec in Wine's native loader and let Wine exec its CreateProcess child into the host (loader_exec).
    # Blockintosh Wine 6.0 arm64 starts children with posix_spawn (spawn_wineloader), which never routes them
    # into BOM_GAME_HOST_EXEC, so that child stayed in Wine's generic wine.app: no Game Mode host, no Dock
    # identity. Started directly, the host runs the game in place (no start.exe and no second Dock app), keeps
    # DYLD_INSERT_LIBRARIES for the Metal helper, and its exit status is the game's.
    runner = str(host)
    print('Native Minecraft game host: Game Mode support declared; use macOS fullscreen.', flush=True)
command = [runner, *bootstrap]
if env.get("BOM_WINE_DEBUGGER") and env.get("BOM_WINE_DEBUG_COMMANDS"):
    command += ["--file", env["BOM_WINE_DEBUG_COMMANDS"]]
if env.get("BOM_STARTUP_TRACE"):
    command = [str(wine), env["BOM_STARTUP_TRACE"]]
image_path = str(entries[sys.argv[1].casefold()])
command.append('Z:' + image_path.replace('/', '\\') if bootstrap else image_path)
if bootstrap:
    env['BOM_GAME_HOST_TARGET'] = command[-1]
editor_uri = env.get('BOM_EDITOR_URI')
if editor_uri:
    if editor_uri not in ('minecraft://creator/?Editor=true', 'minecraft-preview://creator/?Editor=true'):
        raise SystemExit('Invalid Editor activation URI.')
    command.append(editor_uri)
connect_uri = env.get('BOM_CONNECT_URI')
if connect_uri and not editor_uri:
    import launcher_bedrock_connect
    if not launcher_bedrock_connect.valid_uri(connect_uri):
        raise SystemExit('Invalid server activation URI.')
    command.append(connect_uri)
import launcher_quit
# a game killed mid-write (the quit shortcut, a crash, a forced stop) leaves options.txt cut short and Minecraft then
# resets every setting: recover one already damaged, keep them as launched, and forget an earlier quit request
launcher_quit.consume(os.environ['WINEPREFIX'])
launcher_quit.recover_options(Path(os.environ['WINEPREFIX']), emit=lambda message: print(message, flush=True))
options_snapshot = launcher_quit.snapshot_options(Path(os.environ['WINEPREFIX']))
from launcher_file_picker import native_file_picker
with native_file_picker(env) as picker_env:
    wine_env = launcher_video.wine_environment(picker_env)
    wine_env = diagnostics.force_locale(wine_env)
    if bridge is not None:
        wine_env['DYLD_INSERT_LIBRARIES'] = ':'.join(filter(None, [wine_env.get('DYLD_INSERT_LIBRARIES'), str(bridge)]))
    import launcher_hang
    wine_env = launcher_hang.attempt_environment(wine_env)
    if wine_env.get('BOM_HANG_TRACE') == '1':
        with entries[sys.argv[1].casefold()].open('rb') as image:
            header = image.read(4096)
        pe = struct.unpack_from('<I', header, 0x3c)[0]
        if pe + 84 <= len(header):
            wine_env['BOM_GAME_IMAGE_SIZE'] = str(struct.unpack_from('<I', header, pe + 24 + 56)[0])
    diagnostics.record_graphics(command, stage, wine_env)
    # player-chosen DLLs (Add-ons → Enhancements → DLL injection), loaded once the game is running
    import launcher_dll_injection
    injector = launcher_dll_injection.start(Path(os.environ['WINEPREFIX']), game, wine, wine_env,
                                            emit=lambda message: print(message, flush=True),
                                            d3d11on12=(backend in launcher_dll_injection.DIRECTX11_BACKENDS and
                                                       os.environ.get('BOM_GRAPHICS_DISABLE_D3D12') != '1'))
    # the profile's DLSS mode for GPTK's DLSS bridge, loaded as soon as the game starts
    import launcher_gptk_dlss
    gptk_dlss = launcher_gptk_dlss.start(wine, wine_env, emit=lambda message: print(message, flush=True))
    if (stage / 'mods/arke/arke.dll').is_file():
        import launcher_arke_shutdown
        from launcher_process import run_streamed
        evidence = launcher_arke_shutdown.ShutdownEvidence()

        def supervise_arke(child):
            diagnostics.record({'type': 'game-host-pid', 'pid': child.pid,
                                'attempt': wine_env.get('BOM_LAUNCH_ATTEMPT')}, wine_env)
            return launcher_hang.supervise(child, wine_env)

        # Output is already captured by the outer launch worker. Observe this
        # child's stream directly without starting another log collector.
        raw = run_streamed(command, cwd=stage, env=wine_env, on_line=evidence.observe,
                           persist_log=False,
                           supervise=supervise_arke if wine_env.get('BOM_HANG_TRACE') == '1' else None)
        diagnostics.record_exit('wine', raw, wine_env)
        result = subprocess.CompletedProcess(command,
            launcher_arke_shutdown.finish(wine, wine_env, evidence, raw))
    elif wine_env.get('BOM_HANG_TRACE') == '1':
        with subprocess.Popen(command, cwd=stage, env=wine_env) as child:
            diagnostics.record({'type': 'game-host-pid', 'pid': child.pid,
                                'attempt': wine_env.get('BOM_LAUNCH_ATTEMPT')}, wine_env)
            with launcher_hang.supervise(child, wine_env):
                result = subprocess.CompletedProcess(command, child.wait())
    else:
        result = subprocess.run(command, cwd=stage, env=wine_env)
    launcher_dll_injection.stop(injector)
    launcher_gptk_dlss.stop(gptk_dlss, emit=lambda message: print(message, flush=True))
    if not (stage / 'mods/arke/arke.dll').is_file():
        diagnostics.record_exit('wine', result.returncode, wine_env)
if launcher_quit.consume(os.environ['WINEPREFIX']):
    print('Minecraft quit with the quit shortcut; its Wine session was stopped.', flush=True)
    # the launch reads the game's exit back from its events: this one was asked for
    diagnostics.record({'type': 'quit-shortcut', 'attempt': wine_env.get('BOM_LAUNCH_ATTEMPT')}, wine_env)
    result = subprocess.CompletedProcess(result.args, 0)
# every exit, not only the quit shortcut: a crash or forced stop can cut options.txt short too
launcher_quit.repair_options(options_snapshot, emit=lambda message: print(message, flush=True))
try:
    launcher_enhancements.end_mod_session(Path(os.environ['WINEPREFIX']), game, mod_session)
except (OSError, ValueError, RuntimeError) as error:
    print('Could not record the LeviLamina session: ' + str(error), flush=True)
sys.exit(diagnostics.exit_status(result.returncode))
