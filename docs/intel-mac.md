# Blockintosh on Intel Macs (experimental)

The `intel` branch runs the launcher and Minecraft Bedrock on Intel Macs, which the Apple-silicon runtimes
(Blockintosh Wine, GPTK/D3DMetal, Mullion, FEX) can't run on.

**Tested:** one 2017 13" MacBook Pro (Intel Iris Plus 640), macOS 13.7.8. Play from the launcher reaches a world;
an Xbox Wireless Controller works in-game. Xbox Live sign-in inside the game, other GPUs and other macOS versions
are untested.

## Runtime

Play uses the Intel Wine build from [aaf2tbz/blockintosh-wine, branch `intel-x86_64`](https://github.com/aaf2tbz/blockintosh-wine/tree/intel-x86_64/intel):
upstream Wine 11.20 with DXVK 3.1.1 patched for MoltenVK, Minecraft's Direct3D 11 renderer, SDL2 for controllers.
Build it with that branch's `intel/scripts/01-04`; it installs to `~/wine-build/out`.

`scripts/launcher_intel.py` switches the launcher to it when Python runs natively on an Intel Mac (not under Rosetta)
and the Wine executable exists (`$BOM_INTEL_WINE`, default `~/wine-build/out/bin/wine`). Then:

- Play launches with `--wine <Intel Wine> --graphics builtin --disable-d3d12` instead of `--engine`/`--graphics`.
- `engine_root` for the x64 engine is the Intel build (its `wineserver`, `widl`, `winebuild`, headers).
- The GPTK/Mullion macOS minimums, GPTK ray tracing/DLSS flags and the Game Mode host (Apple-silicon only) are
  skipped.
- Settings → Runtime still shows the Apple-silicon renderers; Play ignores the choice.

## Launcher (Swift 5.8, macOS 13)

macOS 13's newest Command Line Tools have Swift 5.8 and the macOS 13 SDK; `Package.swift` needs Swift 6.2 and
macOS 15. `scripts/build-native-app-macos13.sh` builds the launcher with `swiftc` instead (development layout,
`artifacts/BedrockOnMacOS.app`, backend run from this checkout). The source changes it needs keep building on
newer Swift:

- `Swift58Compatibility.swift`, compiled only below Swift 5.9: `MainActor.assumeIsolated`, macOS 14's
  zero-argument `onChange`, `onGeometryChange` and the `.scrollView` coordinate space.
- Explicit `return`s where a `switch`/`if` was used as an expression (Swift 5.9).
- `Group`s around view builders with more than 10 children (Swift 5.8's limit).
- `weak self` captured into a constant before `Task { @MainActor in }` (Swift 5.8 rejects the direct capture).
- Explicit types for `[]`/`nil` in two `switch` expressions.
- The wallpaper snapshot (`SCScreenshotManager`, macOS 14) falls back to the neutral surface under Swift 5.8.

The launcher's Python backend uses `/usr/bin/python3`; GameInput extraction needs `olefile`
(`/usr/bin/python3 -m pip install --user olefile`).

## Building the GDK, WinRT and GameInput modules

`scripts/build-gdk.py`, `build-winrt.py` and `build-gameinput.py` take `--engine ~/wine-build/out`. With llvm-mingw
(no Homebrew on Intel) they currently need a `x86_64-w64-mingw32-gcc` wrapper first on `PATH` that compiles
against Wine's own headers: `-nostdlibinc -isystem <wine>/include/wine/msvcrt -isystem <wine>/include/wine/windows
-include stdarg.h`, adds `-D_SECURITY_ATTRIBUTES_` when WineGDK's headers (`*-build/include`) are used (its
`minwinbase.h` defines the struct unguarded), and links Wine's `libucrtbase.a` (for `_wcstold_l`).

`scripts/prepare-sources.py` clones with `--no-checkout` and then refuses the fresh clone as having changes; check
out the pinned commits from `sources.lock.json` by hand first.

## Graphics on older Intel GPUs

Lower Minecraft's graphics (render distance 6 chunks; MSAA, smooth lighting, fancy skies, transparent leaves and
clouds off; V-Sync on) or camera and movement lag badly. Don't turn V-Sync off or set
`dxgi.maxFrameLatency = 1`: on the Iris Plus 640 that hung the GPU and caused a kernel panic.
