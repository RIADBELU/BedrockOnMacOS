# Frame pacing in build 27

The reported 0.6.3-beta build 25 failure had two causes. The launcher treated
Minecraft's saved options as the requested preference, and the Mac graphics
layer could retain display synchronization despite `gfx_vsync:0`.

An isolated run of Release 1.26.5203.0 reproduced Minecraft rewriting
`gfx_max_framerate:144` to `60` and `gfx_max_framerate_advanced:144` to `0`.
VSync remained `0`. This establishes the options normalization and the launcher
reset mechanism independently of the affected M4/macOS 27.0.1 system.

Settings → Display & performance → Apply frame pacing now saves VSync and the requested
limit in the profile's `launch-settings.json`, separately for Release and
Preview. Status reads that preference after exit. Existing profiles without a
saved preference continue reading game options until the user applies a choice.
Reapply the desired FPS once after upgrading; an older game-normalized `60`
does not retain enough information to recover the user's previous request.

Before Play, Editor and shortcut launches, the launcher passes only the selected
profile's saved preferences to the child runtime. After AppData recovery, the
child reapplies VSync and sets both game-side limiters to Unlimited in every
existing options file for the selected edition, including Shared and account
folders. This covers sign-in/account changes and seeds newly cloned account
options from Shared. Original files receive backups only when changed. Every
target is validated before editing; publication failures roll earlier edits back.
Profile archives preserve preferences; old archives default to no override.

As of 0.6.5, the launcher-owned `libBlockintoshMetal.dylib` applies
`BOM_METAL_VSYNC` and `BOM_METAL_MAX_FPS` to community mcSoda's CAMetalLayer backed by WineMetalView (and the earlier
WineMetalLayer) through
public Objective-C/CAMetalLayer methods. It leaves other Metal layers alone.
The helper is injected only for an explicit saved preference, including
Unlimited, and follows Play, Editor, shortcuts and the native Game Mode host.
It sleeps between frames using a monotonic clock, preserves cadence across
scheduler oversleep and resets after a missed interval without a catch-up burst.
The timing lock is released before asking CAMetalLayer for a drawable.
No override retains upstream behavior; stale inherited caps are cleared.
The same path supports GPTK 4 and optional GPTK 3.

Build it with `python3 scripts/build-metal-frame-pacing.py`; the app builder
runs this automatically and packages it beside the other native helpers.
The pacing helper does not patch Wine's compiled code. The original build 27 driver
implementation has been retired in favor of `native/metal_frame_pacing.m`.

Regression tests cover persistence after a simulated game rewrite, edition and
profile isolation, account changes, launch environment handoff, Unlimited,
older options without the advanced limiter, validation and rollback, and profile
archive compatibility. `scripts/probe-frame-pacing.py` uses a real D3D11 swapchain
with Present(0) in a disposable prefix. Both GPTK pairs have been measured at
approximately 30, 60, 120 and 144 FPS; VSync-on restores this test display's
approximately 60 Hz cadence. Higher caps remain ceilings subject to available
rendering throughput. The exact M4/macOS 27.0.1 gameplay report remains a retest
on the affected system.

## 0.6.4 build 30: keep native bootstrap free of x64 injection

A saved pacing preference in build 29 placed the x86_64 helper in
DYLD_INSERT_LIBRARIES before launching ARM-native Xodus. dyld rejected that
library before Xodus could run. Prefix setup and Repair succeeded because
they never passed through this game-launch branch.

Preparation now carries BOM_METAL_FRAME_PACING_LIBRARY as an inert path through
Xodus and the ARM Python handoff. The handoff starts the native picker bridge
with a clean environment and adds DYLD_INSERT_LIBRARIES only to the final x64
Wine or Game Mode host child. Experimental Metal compatibility injection follows
the same boundary. Inherited instances of this helper are cleared during
preparation, including profiles without a saved override; unrelated injection
libraries are preserved.

Tests cover both final launchers, unchanged parent/picker environments, stale
relay/injection cleanup and exact helper selection. The relocated package check
now actually starts native Xodus and bundled Python with a saved pacing setting,
then loads the helper into the x64 Game Mode host. Direct Wine probes alone did
not exercise the native bootstrap boundary.


## 0.6.5 community runtime

Community mcSoda uses a plain CAMetalLayer with WineMetalView as its delegate.
The helper recognizes that view as well as the former WineMetalLayer, while
leaving unrelated Metal layers alone. Disposable GPTK 4 D3D11 presentation
checks measured 30.535 FPS for a 30 FPS ceiling and 118.860 FPS for 120 FPS.


## Opaque Metal presentation

The helper now also loads for profiles without a saved cap, configuring only
Wine's Metal layer. It declares the layer opaque and disables transaction-bound
presentation, while unset VSync/FPS preferences retain upstream timing. Surface
properties are recorded once per change. macOS selects Direct presentation when
fullscreen and display conditions allow it; windowed mode can remain Composited.


## Build 45 report: saved 60 FPS versus approximately 143 FPS

The tester reports a 60 FPS setting saved through Blockintosh's Apply frame
pacing action, while the GPTK D3D12 HUD shows approximately 143 FPS. This is
an open report, not established as game-slider normalization or user error.

The pacing diagnostic now supports `--api d3d12`, `--metal4`, `--fullscreen`
and `--host /path/to/MinecraftGameHost` in addition to its existing D3D11 path.
The D3D12 probe uses real swapchain buffers, render-target clears, transitions,
presentation and fence completion, in a disposable prefix with no game data.
Local 60 FPS results with fs4 and the current helper:

| Path | Measured FPS |
|---|---:|
| D3D11, Metal 3 | 59.994 |
| D3D12, Metal 3 | 59.996 |
| D3D12, Metal 4 | 59.993 |
| D3D12, fullscreen native Game Mode host, Metal 3 | 59.991 |

Evidence is saved under `artifacts/frame-pacing-build45-*`. Thirteen launcher
video tests pass. These local results do not resolve the affected tester's
report. The subsequently supplied Activity log contains three launches with
`Frame pacing: VSync off, 144 FPS limit` and final child
`BOM_METAL_MAX_FPS=144`; the helper is injected in each. Thus those launches
used 144 rather than demonstrating a bypass of 60. The reason the user's
intended 60 did not become the effective launch setting is unconfirmed.
The tester has not yet checked whether selecting 60, clicking Apply and
reopening Performance settings retains 60 or reverts to 144. No limiter
implementation change or public release was made for this report.


## 0.6.6: FEX presentation parity

The helper is now universal (x86_64 + ARM64). Integrated MetalSharp identifies
both local and remote swapchain layers as `WineMetalLayer`; the helper also
recognizes Mullion's `MullionMetalView`. This keeps caps, VSync and opaque layer
policy on the actual rendering path for both FEX renderers. Prefix setup,
Xodus and the native picker remain outside the injection boundary.

Real D3D12 swapchain probes through the ARM64 host are recorded in
`docs/fex-host-parity.md`. The FEX tests use a three-second warmup to avoid
counting initial Vulkan swapchain/cache setup as steady pacing.
