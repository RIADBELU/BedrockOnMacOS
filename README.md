# Blockintosh

A native macOS launcher for Minecraft Bedrock Edition on Apple silicon, now
with Minecraft Dungeons, Minecraft Dungeons II and Minecraft Legends.

Blockintosh brings builds, profiles, worlds, add-ons and Xbox sign-in into one
SwiftUI app, and runs the Windows games through bundled Wine runtimes for FEX
and Rosetta. This repository (`BedrockOnMacOS`) holds the launcher, its Python
backend, the native helpers, the runtime patches and the project website.

[Website](https://blockintosh.multision.dev) ·
[Releases](https://github.com/multision/blockintosh-releases/releases) ·
[Discord](https://discord.gg/GhkEQ6zz9R) ·
[License: AGPL-3.0-only](LICENSE)

> Blockintosh is an independent community project. It is not an official
> Minecraft product and is not approved by or associated with Mojang,
> Microsoft or Apple. You need your own Minecraft for Windows license.
> Minecraft is not included.

## Status

The current release is **0.6.9 beta, build 83**. It is a beta and the app is
not notarized.

**0.7.0 beta, build 84** is in development on `release/0.7.0-b84` and will be
signed and notarized by Apple. It adds Minecraft Dungeons, Dungeons II and
Legends, a new launcher look, Windows 10 Edition as an experiment, separate
Microsoft Store and Xbox sign-ins, Xbox achievements (a work in progress) and
Blockintosh Wine 6.0. See
[docs/build84-release-notes.md](docs/build84-release-notes.md).

Minecraft Bedrock plays stably across supported Macs, on both Rosetta and
FEX, in Release and Preview: singleplayer worlds, Vibrant Visuals, keyboard,
mouse and controller input, Xbox sign-in, servers, Realms, Friends lists and
in-game joining all work.

Known limits:

- **Marketplace** only lets you get free content. Purchases aren't available.
- **Xbox achievements** are a work in progress, and off unless the player
  turns them on.
- **Windows 10 Edition** (experimental): most builds run on both Rosetta and
  FEX, but some only start on Rosetta with GPTK. Builds 0.16 through 1.0.0.16
  have no mouse support; that's in the game itself, with no fix yet.

## Features

- **Builds.** Sign in with your Microsoft account, then download Release or
  Preview builds through your own license. Older catalogued versions can be
  installed alongside each other, and builds can be deleted from the launcher
  without touching worlds or settings.
- **Profiles and accounts.** Separate profiles, each with its own Wine prefix,
  Minecraft build, runtime and graphics settings. Several Xbox accounts can be
  saved, with credentials kept in Apple Keychain. Profiles can be archived,
  restored, recovered and repaired.
- **Worlds and add-ons.** Backups, `.mcworld` export, and import of worlds,
  packs, add-ons, templates and skin packs, including through Finder's Open
  With. FEX and Rosetta share worlds and add-ons within a profile.
- **Runtimes.** Blockintosh Wine 6.0 for both FEX and Rosetta. Rosetta offers
  Apple's GPTK 4 and GPTK 3 (D3DMetal) and experimental Mullion. FEX uses
  VKD3D-Proton by default, with Mullion as an alternative. Experimental RTX
  ray tracing and DLSS via MetalFX depend on the renderer and content.
- **Enhancements.** Opt-in LeviLamina client mod loader (choose, upgrade or
  downgrade its version, with a LeviMC mod library), BetterRTX presets, a
  native Vanilla RTX tuner and DLL injection, all in Add-ons → Enhancements.
- **More Minecraft games** (0.7.0). Minecraft Dungeons, Dungeons II and
  Legends, downloaded from the Microsoft Store or Xbox Game Pass with your own
  account, or located, Steam copies included (they run with your own Steam
  client). Each has its own Game Mode host, achievements and playtime.
  Dungeons and Dungeons II have a Mods tab (CurseForge and Nexus Mods). The
  game folder is never changed. See [docs/dungeons.md](docs/dungeons.md).
- **Windows 10 Edition** (0.7.0, experimental). The old UWP builds, 0.x
  included, with your Store licence and Xbox sign-in. Most builds run on both
  Rosetta and FEX; some only on Rosetta with GPTK. Turn it on in Settings →
  Advanced compatibility.
- **Launcher look** (0.7.0). A Minecraft Launcher layout with theme colours
  and Liquid Glass, or the classic look from Settings → App & Storage.
- **Controllers.** Navigate the launcher and play with a controller.
  DualSense and DualShock 4 mappings are set up automatically.
- **Online.** Xbox presence, an online friends list and Discord Rich Presence.
- **Updates.** Sparkle updates, with small delta downloads between recent
  releases.

0.7.0 stores Microsoft Store sign-in per profile and Xbox sign-in separately.
See [docs/unified-auth.md](docs/unified-auth.md).

## Requirements

| Component | Requirement |
|---|---|
| Mac | Apple silicon recommended. An experimental x86_64 build is available for Intel Macs; gameplay and graphics compatibility remain unverified on physical Intel hardware |
| Launcher and FEX gameplay | macOS 15.0 or later |
| Rosetta with GPTK 3 | macOS 15.4 or later, Rosetta installed |
| Rosetta with GPTK 4 | macOS 27.0 or later, Rosetta installed |
| Mullion | macOS 15.0 or later |
| Game | A Microsoft account with a Minecraft for Windows license |
| Dungeons, Dungeons II, Legends | Your own copy: Microsoft Store, Xbox Game Pass or Steam |

## Install

Download the latest release from the
[website](https://blockintosh.multision.dev) or the
[releases page](https://github.com/multision/blockintosh-releases/releases).
Unzip it, move `Blockintosh.app` to Applications and open it. The packaged app
includes its backend and runtimes, so you do not need this repository to play.
Setup help and troubleshooting are on the
[documentation page](https://blockintosh.multision.dev/docs.html).

## Building from source

Building is macOS-only and needs:

- an Apple silicon Mac with Xcode and Swift 6.2
- Python 3.9 or later
- Rust 1.98 or later and `protoc`, to build Xodus. The helper uses the
  installed nightly toolchain. Set `BOM_RUST_TOOLCHAIN=stable` to use a new
  enough stable toolchain instead
- Homebrew's `mingw-w64` (`x86_64-w64-mingw32-gcc`), for the Windows modules
- the GitHub CLI, for downloading the pinned runtime releases

Upstream sources, runtimes and build output go in `upstream/` and
`artifacts/`, which Git ignores. Everything is pinned by checksum in
[sources.lock.json](sources.lock.json). The usual order is:

```bash
python3 scripts/prepare-sources.py --gdk
```

```bash
python3 scripts/build-xodus.py
```

```bash
python3 scripts/install-metalsharp.py
```

```bash
python3 scripts/build-gdk.py && python3 scripts/build-winrt.py && python3 scripts/build-gameinput.py
```

Xbox-linked launches also need the GDK threading delegate. Download the pinned
[GDK-Proton 10-32 archive](https://github.com/Weather-OS/GDK-Proton/releases/tag/release10-32)
to `artifacts/runtimes/downloads/GDK-Proton10-32.tar.gz`, then run:

```bash
python3 scripts/prepare-threading.py
```

Build the DLL-injection helper and the launcher's private Python, then the
app:

```bash
python3 scripts/build-dll-injector.py
```

```bash
python3 scripts/prepare-launcher-auth.py
```

```bash
python3 scripts/build-native-app.py
```

Add `--development` for a development launcher that uses this checkout. To
edit the app, open `native/BedrockOnMacOS/Package.swift` in Xcode. Release
packaging, signing and delta updates are described in
[docs/beta-release.md](docs/beta-release.md). Runtime details are in
[docs/runtime-selection.md](docs/runtime-selection.md).

The Store engine can also be used from the command line:

```bash
python3 bedrock_macos.py doctor
```

`login`, `resolve` and `download --destination <folder>` sign in, look up and
download a build with your own account. Add `--edition preview` for Minecraft
Preview.

## Tests

Run the regression suite with the launcher's private Python:

```bash
artifacts/launcher-python/bin/python3 -B -m unittest discover -s tests
```

The profile lifecycle check uses real Wine in temporary scratch profiles. It
launches no game and performs no sign-in:

```bash
artifacts/launcher-python/bin/python3 -B scripts/check-profile-lifecycle.py
```

## Repository layout

| Path | Contents |
|---|---|
| `native/BedrockOnMacOS` | SwiftUI launcher (Swift package) |
| `native/` | Native helpers: game hosts, frame pacing, overlay, DLL injector, WinRT pickers |
| `scripts/` | Python backend, build, packaging and diagnostic scripts |
| `patches/` | Changes to Xodus, WineGDK, Wine runtimes, Mullion and VKD3D-Proton |
| `tests/` | Python regression tests and native probes |
| `docs/` | Design notes, investigations, release notes and validation records |
| `licenses/` | Third-party license texts bundled with the app |
| `news/` | Launcher news feed |
| `sites/blockintosh` | Project website |

The project's earlier README, with the original investigation notes, is kept
as [docs/development-history.md](docs/development-history.md).

## Contributing

Contributions are welcome. Please read [CONTRIBUTING.md](CONTRIBUTING.md) and
[CONTRIBUTOR-TERMS.md](CONTRIBUTOR-TERMS.md) first. Do not post security
problems in public issues.

## License

Blockintosh is free software, licensed under the
[GNU Affero General Public License v3.0 only](LICENSE).

Copyright (C) 2026 the Blockintosh contributors.

Patches to other projects and code adapted from them keep their own
licenses, such as GPL-3.0 for Xodus changes, LGPL-2.1-or-later for Wine and
WineGDK changes, and MIT for code from BedrockOnLinux. Bundled runtimes and
libraries, including Apple's proprietary Game Porting Toolkit, keep their own
terms. See [LICENSING.md](LICENSING.md) for the full breakdown and
[THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md) for every component.

The Blockintosh name and logo are covered by [TRADEMARKS.md](TRADEMARKS.md),
not by the code license. If you publish a modified build, please give it its
own name and icon.

## Credits

Blockintosh is built by [its contributors](CONTRIBUTORS.md) on top of
[BedrockOnLinux](https://github.com/Wyze3306/BedrockOnLinux),
[Xodus](https://github.com/xodus-gaming/xodus),
[WineGDK](https://github.com/Weather-OS/WineGDK),
[Blockintosh Wine](https://github.com/aaf2tbz/blockintosh-wine),
[Mullion](https://github.com/aaf2tbz/mullion), the
[MetalSharp](https://github.com/metalsharp) projects,
[Wine](https://www.winehq.org), [FEX](https://github.com/FEX-Emu/FEX),
VKD3D-Proton, MoltenVK and Apple's Game Porting Toolkit. DLL injection was
inspired by [Injectosh](https://github.com/NaySurGithub/Injectosh) by
NaySurGithub. The full list is in [CONTRIBUTORS.md](CONTRIBUTORS.md).

Minecraft is a trademark of Mojang Synergies AB. Xbox and Microsoft are
trademarks of Microsoft Corporation. Apple, Mac and macOS are trademarks of
Apple Inc.
