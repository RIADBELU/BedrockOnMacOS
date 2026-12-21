# Ray tracing on GPTK 3 — October 20, 2026

Minecraft's ray-traced worlds render on the installed GPTK 3.0 renderer and do
not render on the bundled GPTK 4. This is a renderer-selection result, not a
code change: GPTK 3 support already shipped in build 34, and no launcher source
change is required.

## Selecting it

Ray tracing needs the GPTK 3 backend for the profile:

```sh
python3 scripts/launcher_service.py graphics-backend --backend d3dmetal-gptk3
```

Settings → Runtime → **GPTK 3** (with Rosetta selected) is the supported
in-app equivalent. The saved value is `graphicsBackend` in the profile's
`launch-settings.json`. Nothing else is needed: the working runs set no
`D3DM_SUPPORT_DXR`, no `D3DM_ENABLE_METALFX`, and no MetalFX bridge. The only
worktree reference to `D3DM_SUPPORT_DXR` is the logging allowlist in
`scripts/launcher_diagnostics.py`, which sets nothing.

## Why GPTK 4 fails

Loading an RTX world on GPTK 4 aborts while building acceleration structures:

```text
-[IOGPUMetalHeap newSubResourceAtOffset:withLength:alignment:options:]:293:
failed assertion `The requested storage mode (MTLStorageModePrivate) is not
compatible with the heap's mode (MTLStorageModeShared)'
```

Symbolication maps the failing frame to
`D3D12GraphicsCommandListMTL::BuildRaytracingAccelerationStructure` in the
installed `D3DMetal.framework`. The game is then SIGKILLed (exit 137) and the
window stays black. This reproduces on GPTK 4's Metal 3 backend as well
(`D3DM_MTL4=0`), so it is not a Metal 4 regression. Keep complete renderer
stacks together; do not mix GPTK 3 files into GPTK 4.

## GPTK 4: the Metal helper's private twin heaps — November 9, 2026

The abort above, and the empty sky that follows once it is avoided, have one cause.
`D3D12AccelerationStructure::GetAccelerationStructure` places each acceleration
structure in the Metal heap behind the game's D3D12 buffer, at the buffer's
offset (`newAccelerationStructureWithSize:offset:`), with a 64-byte private
buffer beside it (`newBufferWithLength:64 options:Private offset:`). That heap is
a shared placement heap (8 MB and 32 MB in an RTX world), which holds neither:
Metal returns nil for the acceleration structure and asserts on the private
buffer.

With GPTK 4 ray tracing on, the launcher sets `BOM_METAL_SHADOW_HEAPS=1` and the
Metal helper (`native/metal_shadow_heaps.m`) makes each such acceleration
structure in a private placement heap of the same size (the heap's twin), at
the same offset, and adds the twin to every residency set the heap is in.
Private buffers and textures stay in place with the heap's storage: the 64-byte
buffer sits at the game's D3D12 address, where D3DMetal's GPU code reads it —
moved to the twin, the GPU faulted (`kIOGPUCommandBufferCallbackErrorPageFault`).
An RTX world renders on GPTK 4 with its Metal 3 backend, with no GPU errors.

## Measured performance

Four Metal System Trace captures of a ray-traced world on the complete GPTK 3
stack, attached to the live `MinecraftGameHost` process:

```sh
xcrun xctrace record --template "Metal System Trace" --attach <pid> \
  --time-limit 20s --output rtx.trace
```

The installed app is ad-hoc signed with no hardened runtime, so attaching needs
no entitlement change and no capture hook in the launcher's Metal helper.

**The game is GPU-bound.** Non-overlapping union of GPU intervals in the
baseline capture:

| Channel | Busy | Share of wall |
| --- | --- | --- |
| Compute | 21.11 s | 99.7% |
| Vertex | 20.98 s | 99.1% |
| Fragment | 20.99 s | 99.1% |
| Any | 21.11 s | 99.7% |

Total CPU encoding across all 10,255 encoders was 593 ms of 21,000 ms, under 3%.
Frame pacing, vsync, drawable waits, autorelease scoping and memory bounding
therefore cannot improve this frame rate. The earlier hypothesis that submission
gaps or full Retina dispatch caused the slowness is not supported.

Per frame the game submits a fixed 15.2 render, 9.9 compute and 5.0 blit
encoders. D3DMetal sets no debug labels and `gpu-shader-profiler-interval` is
empty unless shader profiling is enabled, so these captures cannot attribute
cost to an individual shader.

| Run | Drawable | Frames | FPS |
| --- | --- | --- | --- |
| Baseline | 1800x1024 | 341 / 21.0 s | 16.2 |
| Manually resized window | 1209x796 | 564 / 20.0 s | 28.2 |

**Cost is dominated by per-pixel work.** At 52% of the baseline pixel count the
frame rate rose 1.74x against a 1.92x theoretical ceiling, about 91% of perfect
linear scaling. Per-frame encoder counts were unchanged. A smaller window or a
lower display resolution is therefore the available frame-rate lever.

GPTK 3.0's HUD reports ray-tracing counters that GPTK 4 does not. With
`Draw 393` and `Dispatch 77` it showed `Ray Query 12`, `Acceleration Encoders 4`
and **`Build BVH 2` per frame**. This is the first direct evidence for the
per-frame acceleration-structure rebuilds previously recorded as unknown, and it
is a cost that resolution cannot reduce. Confirming whether those rebuilds are
avoidable needs a labelled frame capture or shader profiling.

## Negative results — do not retry

These were measured, not inferred. Each run is a 20 s capture of the same world
on the same stack.

| Change | Drawable | Frames | FPS |
| --- | --- | --- | --- |
| Baseline | 1800x1024 | 341 / 21.0 s | 16.2 |
| `upscaling_percentage:50` | 1800x1024 | 330 | 16.5 |
| `target_resolution:0` | 1800x1024 | 330 | 16.5 |

**Both in-game resolution options are inert.** Neither changed the frame rate
nor the per-frame encoder census, and Minecraft rewrote `upscaling_percentage`
back to `0` on exit, so it parses the value and normalises it away. They are
gated behind the same unavailable NGX feature as the greyed-out in-game
Upscaling control. The player's `options.txt` was restored byte-for-byte
afterwards.

**Scaling `CAMetalLayer.drawableSize` does not reduce cost.** An experimental
render-scale hook in `native/metal_frame_pacing.m` set the drawable to half size
from inside the existing `nextDrawable` swizzle. The HUD confirmed `900x512`,
but the result was 17.45 FPS at 58.21 ms GPU, no better than baseline. The
drawable is only the presentation surface; the game still renders its own
targets, ray queries and acceleration structures at the window size and blits
down at the end, so only the final blit became cheaper while the image became
softer. The change was reverted and is not in the tree. A real reduction
requires the game itself to choose a smaller render resolution.

In-game upscaling remains unavailable; its loader rejection is a separate
unresolved issue and is not required for ray tracing to render.

## Outstanding

Washed or translucent-looking surfaces and motion ghosting are both unexplained.
Timing traces measure cost, not correctness, and say nothing about either. MSAA
is ruled out as the cause of the translucency: the affected profile has
`gfx_msaa:1`, so the trigger documented in `gptk4-macos27-ui.md` does not apply.

## GPTK 4 no longer advertises DXR

Because GPTK 4 aborts in
`D3D12GraphicsCommandListMTL::BuildRaytracingAccelerationStructure` and the
game is SIGKILLed with a black window, the launcher now refuses the
capability instead of leaving the setting reachable.
`launcher_graphics.runtime_plan` sets `D3DM_SUPPORT_DXR=0` for the GPTK 4
backend, and `apply_environment` clears any inherited value first, so an
exported variable cannot re-enable it. Minecraft sees no ray-tracing support
and does not offer the option.

Measured with `scripts/probe-graphics.py --backend d3dmetal --api d3d12`:

| condition | result |
|---|---|
| before the change | `raytracing_tier=11 status=advertised` |
| after the change | `raytracing_tier=0 status=unsupported` |
| `--gptk4-dxr` (new) | `raytracing_tier=11 status=advertised` |

GPTK 3 and DXMT are untouched: neither sets the variable, so selecting
`d3dmetal-gptk3` still renders ray-traced worlds as described above. The new
`--gptk4-dxr` probe flag exists only so GPTK 4's DXR path can still be
diagnosed; it is not reachable from a game launch.
