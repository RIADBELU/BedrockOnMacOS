# macOS Game Mode

Normal launcher Play launches run release builds inside `artifacts/MinecraftGameHost.app`
and Preview builds inside `artifacts/MinecraftPreviewGameHost.app`. Each container
uses its own Icon Composer design from `native/MinecraftGameHost/Resources`,
including appearance variants and a legacy ICNS. The installed package manifest
selects the container, independently of the game folder's name.
The host is a native x86_64 executable, runs through Rosetta, and loads the
installed GameHub x64 Wine runtime in the same process. Its app identity declares
`LSSupportsGameMode`, the legacy `GCSupportsGameMode` key, and the games category.
The launcher itself does not claim Game Mode support.

Game Mode is controlled by macOS. Enter native macOS fullscreen using the green
window button. Wine exposes a maximize button when its Windows window is already
maximized: click it once to restore the window, then click the green fullscreen
button. Minecraft's own fullscreen setting is not proof of native fullscreen or
Game Mode activation. The owner confirmed **Game Mode is On** during the live
fullscreen check on October 8, 2026; the main menu remained signed in to Xbox.
No before/after performance benchmark was performed.

## Build and recovery

`python3 scripts/build-native-app.py` also builds both game containers. They can be rebuilt
independently with `python3 scripts/build-game-host.py`. Each host pins the installed
Wine ntdll library's path and SHA-256; rebuild it after updating the Wine engine.
The launcher checks runtime identity and the app signature before launch. Host
failure is reported rather than silently dropping back to the original loader.

Use `python3 scripts/launcher_service.py play --no-game-mode` to explicitly use
the original Wine loader. The experimental launch CLI opts in with `--game-mode`.
The host currently supports normal GameHub x64 launches; custom engines,
debuggers, setup operations and diagnostic Windows probes retain their existing
launch paths.

## Implementation and validation

`native/MinecraftGameHost/main.c` reserves the same address ranges as the
installed Wine x64 loader: `scripts/build-game-host.py` reads the loader's
`WINE_*` segments (Blockintosh Wine 9.0 has only the low `WINE_RESERVE`; the
original loader also had `WINE_TOP_DOWN`) and fails the build on any it can't
match. An extra reservation the runtime's own loader lacks crashed Rosetta
launches once the game ran in the host. Before reserving them, an x86_64 host
under Rosetta starts itself again with `ROSETTA_ADVERTISE_AVX=1`; otherwise
Wine 9.0's ntdll re-execs through its bare loader for AVX and the game loses
the host's identity. `scripts/game_host_identity.py` checks that at build time,
and libBlockintoshMetal reports `BOM_GAME_HOST_LEFT` if it happens in a launch. It exports `wine_main_preload_info`,
loads the exact ntdll library, and enters `__wine_main` without replacing its
native app process. The existing licensed-image staging stays on the verified
Xodus RAM disk. No licensed binaries are packaged in the host.

`python3 scripts/probe-game-host.py` runs the GDK ABI/COM interface probe through
this host in an isolated Wine prefix. It passed, as did the host/runtime identity
unit tests and launcher service checks. Live Minecraft startup recorded
`BOM_GAME_HOST_STARTED` and successful Xbox sign-in; native fullscreen rendered
correctly and the owner verified Game Mode On in macOS.

Apple documents the Game Mode opt-in at
https://developer.apple.com/documentation/bundleresources/information-property-list/lssupportsgamemode
and native fullscreen activation at https://support.apple.com/105118.
