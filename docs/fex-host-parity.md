# FEX host and presentation parity — 0.6.6 local candidate

FEX launches inside a native ARM64 Minecraft game app, with the same game
category, Game Mode metadata, compiled icons and Release/Preview separation
as Rosetta. The host loads the selected Wine core in its own process instead
of starting the shell wrapper. It preserves the ARM64 loader's SDK 12 build
version (x18/Windows TEB handling) and default 4 GB PAGEZERO; x86_64 retains its
existing reserved layout. Hosts verify their pinned Wine core and app signature.

The shared setup remains responsible for GDK/threading, WinRT and file pickers,
Microsoft GameInput, SDL controller mappings, user paths, HiDPI, content migration,
treatment-cache settings, Xbox state, logs and the Xodus RAM handoff.

The integrated native driver ports the ordinary Blockintosh fullscreen mask,
exit controls/menu/Dock behavior, host icon preservation and button/wheel raw
motion fixes. MetalSharp's automatic fullscreen promotion is bypassed for our
hosts so both CPU runtimes retain the same reversible native controls. Its
wineboot already checks for a null canonical hostname. The hidden freeze
instrumentation remains exclusive to the diagnostic runtime. GPTK/MetalFX is
still a Rosetta graphics feature.

Presentation helper: universal ARM64/x86_64, injected at the final process only.
The driver marks local and remote layers as WineMetalLayer. Mullion's fallback
creates a plain layer with no delegate, then explicitly attaches it to a
MullionMetalView; the helper tracks that attachment with a weak view owner.
It does not replace Mullion's layer delegate or retain its view indefinitely.
This makes FPS/VSync/opaque-layer policy and window observation reach both
renderers. The initial uncapped probes failed and exposed both missing paths;
those results were not accepted as passing.

Build 61 also loads the verified Wine core with global symbol visibility.
GPTK 2's older bridge requires process-wide Nt* callback lookup; the same host
loader policy is shared by both CPU runtimes. See
[GPTK 2 investigation](gptk2-sonoma-investigation.md). Mullion is temporarily
disabled in player selections; old saved choices and shortcuts use VKD3D.

## Verified

- Windows x64 GDK ABI probe inside the ARM64 host: DLL load, version range and
  exports passed; process exit 0 (`artifacts/fex-host-gdk-probe.log`).
- Real D3D12 swapchains, VSync off, after a three-second warmup:
  - FEX/VKD3D: 29.997 FPS requested 30; 59.959 FPS requested 60.
  - FEX/Mullion: 30.094 FPS requested 30; 59.977 FPS requested 60.
  These are small rendering probes, not Minecraft performance benchmarks.
  See `artifacts/fex-host-parity-{vkd3d,mullion}/summary.json` and their Wine logs.
- Packaged Rosetta/GPTK 4 regression: 29.164 FPS requested 30 and 59.986 FPS
  requested 60 through the x86_64 host with the same universal helper
  (`artifacts/rosetta-host-parity/summary.json`).
- Source-derived ARM64 fullscreen controls: 75 checks, 0 failures; the original
  MetalSharp control has 36 failures (`artifacts/fex-fullscreen-controls-probe.log`).
- Fullscreen/Retina mask: 24 layouts, 0 mismatched samples; original control
  reproduces the defect (`artifacts/fex-fullscreen-mask-probe.log`).
- 111 focused Python tests passed, covering host identity, both FEX Play/Editor
  handoffs, frame pacing, graphics, requirements and shared profile setup.

Interactive packaged check: licensed Minecraft 1.26.6005.0 reached its menu
inside MinecraftFEXGameHost.app using FEX/VKD3D. Window → Zoom restored the
initially maximized window; its green fullscreen control then entered native
fullscreen. The Metal HUD changed from Game Mode Off to **Game Mode On**, with
60 FPS at the menu. This verifies actual macOS Game Mode activation for that
FEX launch, not a gameplay performance improvement. The test used the disposable
comparison prefix; no world was opened. Native Window → Exit Full Screen
restored the window, and closing it returned Wine and Xodus exit status 0. Log: `artifacts/fex-packaged-minecraft-host.log`.

At this earlier checkpoint, sustained gameplay and Game Mode activation with
Mullion remained interactive retests; build 59 results follow below.


## Build 59: retain the host across repeated launches

The build 58 checks covered the initial hosted process, not Wine's Windows
child-process loader. A new failing control reproduced the escape: CreateProcess
rendered under `org.winehq.wine` from `aarch64-unix/wine`, despite starting in
MinecraftFEXGameHost. See `artifacts/fex-host-relaunch-control/summary.json`.

The native host now establishes an explicit child-process scope only after
its core is verified. The FEX Wine loader routes 64-bit descendants back into
that same host; a missing host is an error rather than a stock-loader fallback.
Prefix setup stays outside this scope. Each ordinary hosted game launch also
stops and waits for that prefix's setup helpers after setup finishes, including
when the core and renderer markers already match. Both CPU runtimes use that
session boundary. Integration 2 pins the modified native Wine core as well as
the existing window/input driver; FEX, Windows PE modules and renderers retain
the official MetalSharp 4.0 binaries.

Repeated native rendering checks: three direct and three CreateProcess launches
per FEX backend, using a warm prefix without resetting it between runs. All
12 retained `dev.bedrockonmacos.minecraft.fex`, rendered through D3D12 and
respected the 30 FPS cap. Logs: `artifacts/fex-host-relaunch-fixed/summary.json`.
113 focused Python tests passed, including unconditional session cleanup on
three consecutive launches and rejecting failed session shutdown.

Packaged Minecraft VKD3D checks: two consecutive menu launches succeeded with
native fullscreen Game Mode On (confirmed by the user), followed by normal
closure. The second launch did not run a Wine core upgrade and spawned a
second game process: both the entry and child ran the FEX host, and the actual
rendering-window identity was `dev.bedrockonmacos.minecraft.fex`. Logs:
`artifacts/fex-minecraft-repeat-vkd3d-{1,2}.log`. The UI tool timed out attaching
to these game instances, so fullscreen/HUD checks were performed by the user.

Packaged Minecraft Mullion checks: two consecutive menu launches succeeded with
native fullscreen Game Mode On. The user confirmed the first, and the second
screenshot shows the menu, Mullion D3D12 FL_12_2 `8018c44` and Game Mode On.
Both runs recorded the FEX host as the actual rendering-window owner and closed
with Wine and Xodus exit status 0. Logs:
`artifacts/fex-minecraft-repeat-mullion-{1,2}.log`.

These checks establish repeat-launch host identity and Game Mode, not complete
renderer correctness. The user subsequently reported stretched peripheral
block faces/textures in Mullion in both basic and Vibrant Visuals modes, and
provided an annotated menu screenshot. That rendering defect remains under
investigation separately from the host fix. Forcing Mullion to Metal 3 did not
remove it (HUD and persistence confirmed by the user).
