# GPTK 4 beta 3 UI regression on macOS 27

Build 28 keeps the complete bundled GPTK 4 beta 3 redistributable and selects
its Metal 3 backend on macOS 27 and later using `D3DM_MTL4=0`. Apple's supplied
`Read Me.rtf` documents that switch: Metal 4 became the default D3D12 backend
on macOS 27; zero selects Metal 3 within the same GPTK 4 installation.

This is a launcher compatibility mitigation for a reproduced renderer bug,
not a repair to Apple's proprietary Metal 4 implementation. It does not
install GPTK 3, mix renderer generations, change Minecraft files, or force
Vibrant Visuals. Simple, Fancy and Vibrant Visuals remain selectable. Backend
selection is fixed at process startup; reading the current graphics mode to
decide the backend would leave a running game vulnerable when modes change.
macOS 26 keeps its existing backend behavior. Inherited `D3DM_MTL4` is cleared
before applying the selected runtime's policy, including when selecting GPTK 3.

## Current Settings control (0.6.4)

Settings → Runtime → GPTK 4 settings → Use Metal 3 fallback saves an explicit
`metal3Fallback` Boolean in the selected profile. Without an explicit choice,
macOS 27 and later default to Metal 3; older systems keep their native behavior.
Turning the fallback off on Golden Gate selects Metal 4. Turning it on sets
`D3DM_MTL4=0` within the included GPTK 4 pair. There is no download or installation
step. The separate GPTK 3 controls have been removed from Settings.

Play, Editor and newly created shortcuts pass the saved choice through the shared
launch environment. Switching modes restarts only the selected prefix before
launch. Profile archives preserve explicit choices; archives without a choice
continue using OS detection. The on-screen note explains the purple/transparent
Simple and Fancy UI issue to Golden Gate users.

## Reproduction and evidence

Controlled runs on October 17, 2026 used the local M1, macOS 27.0.1 (26A434),
Minecraft Release 1.26.5203.0, the same disposable signed-out prefix, game
installation, patched McSoda 11.0-4 runner, and complete GPTK 4 beta 3 pair.

| Run | Backend | Result |
| --- | --- | --- |
| Simple, `D3DM_MTL4=1` | GPTK 4 Metal 4 | Purple logo/text and transparent buttons/character reproduced |
| Same Simple profile, `D3DM_MTL4=0` | GPTK 4 Metal 3 | Normal colors and opaque UI restored |
| Fancy, normal patched launch, inherited `D3DM_MTL4=1` | GPTK 4 Metal 3 | Normal menu and settings; Fancy selection confirmed in-game |
| Fancy → Vibrant Visuals → Simple, same process | GPTK 4 Metal 3 | Settings remained correct; Simple main menu remained opaque |

Screenshots and launch logs are retained in
`artifacts/purple-ui-investigation/`; they are diagnostic artifacts, not app
payload. The HUD identifies GPTK 4.0b3 in both comparison runs and adds
`D3D12 (Metal 4)` only in the corrupt run. No cache deletion or resource-pack
change was needed between runs.

## Metal 4 investigation: MSAA is the trigger

Further controlled launches kept Metal 4 enabled, Simple graphics selected,
and changed only `gfx_msaa` in the disposable profile while Minecraft was
closed:

| Anti-aliasing | Result | Screenshot in `artifacts/purple-ui-investigation/` |
| --- | --- | --- |
| `gfx_msaa:1` | Normal opaque UI, HUD still identifies Metal 4 / GPTK 4.0b3 | `metal4-msaa1.png` |
| `gfx_msaa:2` | Purple/translucent UI | `metal4-simple.png` and `metal4-mpl-no-optimizations.png` |
| `gfx_msaa:4` | Purple/translucent UI | `metal4-msaa4.png` |

This isolates a dependency on multisample anti-aliasing (MSAA) in this game
and backend. It does **not** establish a generic image decoder, UV coordinate,
or texture-sampling defect. The test profile was restored to 2× afterward;
the launcher does not overwrite a player's anti-aliasing preference.

Local DXIL disassembly of Bedrock's `UISprite` material shows an ordinary
2D texture sample using interpolated UVs, color/tint operations, alpha
rounding/discard, and HUD opacity. The readback diagnostic now checks solid
and textured draws at 1×, 2× and 4×, individual sample masks, alpha blending,
MSAA resolve, and single-sample UI drawn after that resolve. It can also run
the locally extracted sprite pixel shader with its actual uniform layout.
All 28 cases pass on Metal 4 with synthetic shaders; the same 28 cases pass
with the game's sprite shader on both Metal 4 and the Metal 3 control.
They do not reproduce the full game's fault; the remaining suspects include
render-target/view state, resource binding, and transitions between passes.
No specific one has been proven responsible.

A captured corrupt frame is retained as `minecraft-metal4.gputrace`.
Pipeline/resource inspection exposes the MSAA intermediate and subsequent
single-sample draws. GPU debugger image exports did not replay reliably
(black output attachments), so they are not used as proof of texture contents
or the exact failing draw. The attempted Metal 3 capture contains no draws
and is not a valid matching frame comparison.

An isolated copy of GPTK 4 with its seven MPL replay debug/optimization flags
disabled still reproduced the corrupt menu at 2×. Its guarded binary edits,
hashes and logs are retained under `mpl-no-optimizations/`; this unsuccessful
experiment is excluded from the app and release. The production framework
remains unmodified.

The existing D3D12 feature-level, direct/indirect root-CBV draw and rasterizer
ordered texture readbacks also passed with Metal 4 and API validation. An
upstream Metal 4 repair or a more specific patch still needs a standalone
failing case and successful full-game verification. Build 28's Metal 3
selection remains the validated compatibility mitigation. Gameplay in worlds,
Preview and other GPU generations remain separate acceptance checks.

## Developer reproduction

Normal Play, Editor and direct-launch apps use the shared graphics plan.
Existing exported apps contain their original backend; recreate them with
build 28 to include this fix.

`scripts/launch-experiment.py --gptk4-metal4` explicitly opts back into the
broken path for diagnosis and requires an explicit test prefix and GPTK 4.
Do not use a player prefix. `scripts/probe-graphics.py --backend d3dmetal
--api d3d12 --execute-indirect --rov-pixels --gptk4-metal4` runs the small
readback diagnostic in its own newly created prefix; its JSON records the
effective Metal backend. Ordinary launches do not inherit the opt-in.

For MSAA readbacks, replace `--rov-pixels` with `--msaa-pixels`. Optionally
add `--msaa-pixel-shader /absolute/path/to/UISprite-004.dxbc` for a locally
extracted shader from Release 1.26.5203.0. That diagnostic variant expects
`COLOR0`, `TEXCOORD0`, `cb1` HUD-opacity/tint uniforms, `t0`, and `s0`; arbitrary
shader variants are not interchangeable. Game bytecode is not bundled with
the probe. Logs and JSON retain the shader hash and source/component hashes.
The synthetic probe requires no game assets. The final shader/overlay run
is retained in `msaa-metal4-sprite-overlay/`, its Metal 3 control in
`msaa-metal3-sprite-overlay/`, and the standalone synthetic run in
`msaa-metal4-synthetic-final/`. Earlier experimental logs include corrected
test-harness errors and should not be treated as renderer failures.

For a future GPTK update, repeat the controlled Simple/Fancy comparison and
mode switching on macOS 27 before removing this compatibility rule. Keeping
Metal 4 active requires an upstream renderer repair or a separately validated
targeted patch; build 28 deliberately makes no such claim.
