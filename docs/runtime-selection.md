# Runtime selection

Current builds use **Blockintosh Wine 9.0 / MetalSharp Wine 15.0** for both
Rosetta and FEX (Wine 12.0-rc1 on both). Storage/CLI IDs stay `mcsoda-x64`
and `metalsharp-fex`, so existing profile prefixes and shortcuts retain their
identity. Wine prefix preparation detects the changed core and updates it
before restoring the profile’s paths and settings.

Install both signed release archives with:

```sh
python3 scripts/install-metalsharp.py
```

Automatic development downloads require the GitHub CLI and access to
https://github.com/aaf2tbz/blockintosh-wine/releases/tag/v9.0. Offline, use
`--archive Blockintosh-Wine-9.0-arm64.zip` and then
`--archive Blockintosh-Wine-9.0-x86_64.zip`. `--arch arm64` or `--arch x86_64`
selects a single lane. Each install checks its pinned archive SHA-256 and bundle
signatures, validates the sealed runtime record, and replaces the matching
runtime and hosts together, rolling back on failure. The archives, their
checksums and the Wine, Mullion, VKD3D-Proton and FEX commits they were built
from are in `sources.lock.json` (`blockintosh_wine_release`,
`blockintosh_wine_release_x86_64`, `metalsharp_blockintosh`,
`metalsharp_blockintosh_x86_64`).

Development locations are `artifacts/runtime/engines/blockintosh-wine-9.0-arm64`
and `-x86_64`. Packaged apps contain read-only, complete signed bundles, retain
FEX’s entitled hosts and provisioning profiles, and build Rosetta hosts against
the x86_64 core. Update packaged runtimes by updating the complete launcher.

Rosetta uses the bundled GPTK 4 beta 4 on macOS 27+ and defaults to bundled GPTK 3
on earlier supported systems (macOS 15+). Explicit saved renderer choices remain
supported within their OS requirements. The Metal 3 fallback preference is kept.
The DirectX 11 compatibility lane uses the runtime’s matched Mullion libraries.
On FEX, profiles that follow automatic defaults (new ones) start on Mullion and
older profiles keep VKD3D-Proton (`launcher_defaults.py`). Each runtime
retains independent renderer preferences and prefixes. Worlds and add-ons are
shared between a profile's two runtimes (see
[shared Minecraft content](shared-minecraft-content.md)).

## Blockintosh Intel

`Blockintosh Intel.app` (x86_64, macOS 15+) has one runtime, Blockintosh Wine
Intel 7.0 (`blockintosh-wine-7.0-intel`, Wine 11.20), installed for
development with `python3 scripts/install-metalsharp.py --arch intel` and
packaged by `scripts/build-intel-app.py`. A source checkout runs as the Intel
build on an Intel Mac, or with `BOM_INTEL=1`. Its renderers are:

| Renderer | Direct3D | DLLs | Notes |
|---|---|---|---|
| `intel-dxvk` (default) | 9, 10, 11 | Wine's builtin DXVK 3.1.1 | Khronos MoltenVK; any GPU |
| `intel-vkd3d` (experimental) | 11, 12 | VKD3D-Proton, staged native next to the game | MetalVulkan's MoltenVK (`BLOCKINTOSH_MOLTENVK`); AMD GPUs only |

Apple silicon renderers (GPTK, Mullion, FEX) are reported unavailable there,
and each build keeps a profile's renderer to its own list. Game Mode hosts,
Windows 10 Edition and FEX are not part of the Intel app. It updates from its
own Sparkle feed, `updates/appcast-intel.xml`.

See [optional enhancements](optional-enhancements.md) for client mods and RTX
presets. The signed archives themselves and real-game compatibility must be
validated before distributing a release built from these changes.

## GPTK 4 on FEX

`fex-d3dmetal` is Apple's arm64 D3DMetal (Game Porting Toolkit 4 beta 4), which Blockintosh Wine's ntdll loads itself
(`GRAPHICS_BACKEND=d3dmetal`, `D3DMETAL_RUNTIME_DIR`). It uses the GPTK preferences: `gptk4RayTracing`, `gptkDLSS`,
`gptkDLSSQuality`, `gptkMetalFXScale` and the Metal 3 fallback.

- **DLSS:** beta 4 turns DLSS on only when `nvngx_dlss.dll` is beside the program, on Rosetta too; without it NGX
  answers `0xBAD00004` (feature not found). Earlier betas and GPTK 3 didn't look. Minecraft ships none, so the launcher
  puts an empty one in the launch's temporary folder (`launcher_metalfx.stage_feature_module`).
- **Spatial upscaling:** FEX's Wine divides the display for D3DMetal only with `GRAPHICS_BACKEND` unset,
  `ACTIVE_GRAPHICS_BACKEND=d3dmetal` and the factor in `MULLION_CONFIG` (`launcher_graphics.fex_gptk_display`).

Check it without Minecraft with `scripts/probe-gptk-dlss-quality.py --backend fex-d3dmetal` and
`scripts/probe-graphics.py --fex --backend fex-d3dmetal`.

## FEX advanced graphics

- **RTX ray tracing (experimental):** on Mullion, exposes Mullion's DXR
  support and an NVIDIA adapter identity for compatible worlds/resource packs.
  On VKD3D-Proton, the same toggle turns on MoltenVK's ray tracing.
- **DLSS via MetalFX (experimental):** stages the renderer's signed NGX core
  and NVAPI when the game supplies DLSS, on Mullion and on VKD3D-Proton. The
  render scale is the profile's DLSS quality (Performance by default). Ray
  Reconstruction needs macOS 26; Frame Generation needs macOS 27 and game
  support.
- **Spatial MetalFX:** Off (default), 1.5× Quality, 1.75× Balanced or 2×
  Performance on either FEX renderer. Wine automatically presents the display
  divided by the factor, and MetalFX restores native output. No Minecraft
  resolution setting is edited. Aspect-preserving rounding follows upstream.
  The driver selects the display's actual native backing scale while active,
  retaining the profile's saved HiDPI choice for Off. DLSS and spatial scaling disable each
  other when selected to avoid double upscaling.

Preferences persist per profile and apply on the next launch. Renderer, runtime
generation, scale and RTX/DLSS changes restart only the selected prefix before
launch. Config files and bridge links are created in the launch's private RAM
stage; installed game assets and immutable renderer libraries are preserved.
Disabling DLSS explicitly blocks NGX/NVAPI loading, including inherited settings.

`patches/metalsharp5/` rebases the existing native host/window/input behavior
and child-process host routing. The core also recognizes verified Blockintosh
host launches for upstream's MetalFX/display/GPU setup without writing
`.metalsharp/launch.env` into the game. Upstream now implements automatic scaling
in ntdll/win32u; the old custom display scaling patches are not layered on it.
The driver port also corrects native backing-size selection on 1× external
screens and prevents GDI from multiplying the already virtualized size again, including
HiDPI rendering when MetalFX is Off.

## Blockintosh Wine

Both runtimes are Blockintosh Wine, released on its own
([aaf2tbz/blockintosh-wine v9.0](https://github.com/aaf2tbz/blockintosh-wine/releases/tag/v9.0)).
The FEX release is the signed `Blockintosh Wine.app` and the two arm64 FEX game hosts signed for it, pinned in
`sources.lock.json` (`blockintosh_wine_release`, with its SHA-256; `metalsharp_blockintosh` is its record).
Install it into a checkout with

```sh
python3 scripts/install-metalsharp.py                          # downloads it with gh
python3 scripts/install-metalsharp.py --archive <release zip>  # or a downloaded zip
```

(the launcher's Install button runs the same). It puts the runtime in
`artifacts/runtime/engines/blockintosh-wine-9.0-arm64`: the app, with `bin`, `lib`, `share`, `libexec` and
`.blockintosh-runtime.json` linked relative to it. The hosts go in `artifacts/`; they find the runtime by a relative
path and check its `ntdll.so`. A host must be signed like the runtime (Developer ID with the provisioning profile for
FEX's cross-architecture entitlement, `BOM_FEX_HOST_SIGN_IDENTITY`, `BOM_FEX_HOST_PROFILE`, `BOM_FEX_HOST_BUNDLE_ID`
in `scripts/build-game-host.py`), because the runtime's loader starts it with 4K pages; the release's hosts are.
Packaging (`build-native-app.py`, `package-native-backend.py`) copies the app in whole with relative links
(`build_runtime.stage_fex_runtime`) and leaves its signatures alone.

On VKD3D, the profile's RTX toggle turns on MoltenVK's ray tracing and DLSS renders at the profile's DLSS quality
(`METALSHARP_DLSS_SCALE`; Performance by default, overridden by `BOM_FEX_DLSS_SCALE`). A new prefix needs no setup for DLSS: Wine's first boot
puts the signed NGX core in `system32`, and DXVK's DXGI registers it and trusts its certificate on the first launch
shown an NVIDIA GPU.

## FEX hosts

Earlier integration notes: [FEX host parity](fex-host-parity.md),
[graphics update](metalsharp-graphics-update.md), and [GPTK 3 RTX](gptk3-raytracing.md).

FEX hosted launches run `start.exe /exec` in the SDK-12 native Wine loader, preserving the Metal helper injection. The loader routes only the staged game executable (`BOM_GAME_HOST_TARGET`) into the verified native host; prefix helpers retain the ordinary Wine loader. The bootstrap waits for Minecraft and propagates its status before Xodus releases the RAM disk. Empty first-launch options files are left for Minecraft to initialize; native frame pacing still applies.
