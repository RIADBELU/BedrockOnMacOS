# Blockintosh documentation

Design notes for the launcher as it is now, the release process, and release
notes. Setup help and troubleshooting for players are on the
[website](https://blockintosh.multision.dev/docs.html).

**For players:** [settings.md](settings.md) explains every setting: what it
does, its default, what it needs, when it applies and what to try when it
doesn't work. The website's [Settings guide](https://blockintosh.multision.dev/settings.html)
is built from it.

Notes on runtimes and experiments the launcher no longer uses (GameHub Wine,
MetalSharp Wine 4.0, KosmicKrisp, (Not)Proton, the first freeze
investigations, the pre-0.7.0 sign-in) were removed in December 2026. They
are in the Git history.

## Games

| Document | Covers |
|---|---|
| [java-edition.md](java-edition.md) | Minecraft: Java Edition: sign-in, versions, Java, OpenGL on Metal, installations, mods |
| [dungeons.md](dungeons.md) | Minecraft Dungeons, Dungeons II and Legends, and Dungeons mods |
| [ios-backend-phase1.md](ios-backend-phase1.md) | Minecraft for iOS, run natively (experimental) |
| [uwp-feasibility.md](uwp-feasibility.md), [uwp-account-bridge.md](uwp-account-bridge.md) | Windows 10 Edition (UWP) builds and their Xbox account |

## Runtimes and graphics

| Document | Covers |
|---|---|
| [runtime-selection.md](runtime-selection.md) | Blockintosh Wine on FEX and Rosetta, the Intel app, renderers, RTX and DLSS |
| [gptk3-fallback.md](gptk3-fallback.md), [gptk3-raytracing.md](gptk3-raytracing.md) | GPTK 3 on Rosetta, and ray tracing on it |
| [gptk4-macos27-ui.md](gptk4-macos27-ui.md) | GPTK 4's Metal 3 fallback on macOS 27 |
| [gptk2-sonoma-investigation.md](gptk2-sonoma-investigation.md) | The GPTK 2.0 experiment behind `--experimental-gptk2-runtime` |
| [metal-rt-upscale-audit.md](metal-rt-upscale-audit.md), [metalfx-wine-m1.md](metalfx-wine-m1.md) | Metal ray tracing and MetalFX through Wine |
| [fex-host-parity.md](fex-host-parity.md), [metalsharp-graphics-update.md](metalsharp-graphics-update.md) | How the FEX game host and its graphics stack were brought in |
| [game-mode.md](game-mode.md), [native-game-icon.md](native-game-icon.md) | The Game Mode hosts and their Dock icon |
| [frame-pacing.md](frame-pacing.md), [fullscreen-memory-audit.md](fullscreen-memory-audit.md) | VSync, frame limits, full screen and memory |
| [mouse-input-audit.md](mouse-input-audit.md), [input-latency-investigation.md](input-latency-investigation.md) | Mouse and keyboard input |
| [mcsoda.md](mcsoda.md), [mcsoda-compatibility.md](mcsoda-compatibility.md) | mcSoda, the earlier Rosetta runtime. Kept for the patches and source records [THIRD_PARTY_NOTICES.md](../THIRD_PARTY_NOTICES.md) points to |

## Launcher features

| Document | Covers |
|---|---|
| [unified-auth.md](unified-auth.md), [unified-auth-handoff.md](unified-auth-handoff.md) | The single Microsoft sign-in for the Store and Xbox |
| [achievements.md](achievements.md), [xbox-invites.md](xbox-invites.md) | Xbox achievements and game invites |
| [controllers.md](controllers.md) | Controllers in the launcher and in games |
| [shared-minecraft-content.md](shared-minecraft-content.md) | One library of worlds and add-ons for a profile's two runtimes |
| [transition-backups.md](transition-backups.md) | What is backed up when a different build opens your data |
| [optional-enhancements.md](optional-enhancements.md) | LeviLamina, BetterRTX, the Vanilla RTX tuner and DLL injection |
| [arke-enhancements-ux.md](arke-enhancements-ux.md), [arke-shutdown.md](arke-shutdown.md), [arke-arm64ec](arke-arm64ec/README.md) | Arke (a client mod): setup, shutdown and the ARM64EC bridge |
| [addons-page.md](addons-page.md), [news.md](news.md), [onboarding.md](onboarding.md), [delete-builds.md](delete-builds.md) | The Add-ons page, home news, first-run setup and deleting builds |
| [discord-presence.md](discord-presence.md) | Discord Rich Presence |

## Diagnostics

| Document | Covers |
|---|---|
| [launch-diagnostics.md](launch-diagnostics.md) | What a launch log and its events record |
| [game-host-troubleshooting.md](game-host-troubleshooting.md) | Game Mode host startup failures |
| [runtime-setup-diagnostics.md](runtime-setup-diagnostics.md) | Diagnosing Wine setup crashes on a player's Mac |
| [freeze-diagnostics.md](freeze-diagnostics.md), [treatment-cache-workaround.md](treatment-cache-workaround.md) | The Blockintosh Debug build, and the treatment cache workaround |

## Releases

| Document | Covers |
|---|---|
| [beta-release.md](beta-release.md) | Packaging, signing, notarizing and delta updates |
| [open-source-release-checklist.md](open-source-release-checklist.md), [public-release-audit.md](public-release-audit.md) | What was checked before the source went public |
| `build<N>-release-notes.md` | Release notes, build 54 to [build 85](build85-release-notes.md) |
