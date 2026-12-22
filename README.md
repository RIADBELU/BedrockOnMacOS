<div align="center">

<img width="512" height="512" alt="Blockintosh" src="https://github.com/user-attachments/assets/f57bb488-7759-4f47-9402-bed8adc66cbf" />

# Blockintosh 

</div>

<div align="center">
  
**A native macOS launcher for Minecraft Bedrock Edition on Apple silicon. Now
with Minecraft Java, Minecraft Dungeons, Minecraft Dungeons II and Minecraft Legends!**

<a href="https://github.com/multision/blockintosh-releases/releases"><img src="https://img.shields.io/github/v/release/multision/blockintosh-releases?include_prereleases&style=for-the-badge" alt="Release"></a>
<a href="https://blockintosh.org"><img src="https://img.shields.io/badge/Website-blockintosh.org-brightgreen?style=for-the-badge" alt="Website"></a>
<a href="LICENSE"><img src="https://img.shields.io/badge/License-AGPL--3.0-purple.svg?style=for-the-badge" alt="License"></a>
<a href="https://discord.gg/5ebGWsEd57"><img src="https://img.shields.io/badge/Discord-Join%20Chat-5865F2?style=for-the-badge&logo=discord&logoColor=white" alt="Discord"></a>


</div>

___

Blockintosh brings builds, profiles, worlds, add-ons and Xbox sign-in into one
SwiftUI app, and runs the Windows games through bundled Wine runtimes for FEX
and Rosetta. This repository (`BedrockOnMacOS`) holds the launcher, its Python
backend, the native helpers, the runtime patches and the project website.

> Blockintosh is an independent community project. It is not an official
> Minecraft product and is not approved by or associated with Mojang,
> Microsoft or Apple. You need your own Minecraft for Windows license.
> Minecraft is not included.

<img width="2784" height="1748" alt="image" src="https://github.com/user-attachments/assets/bc64eb72-a021-4202-870f-483fb531f92c" />

## Overview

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
  With. FEX and Rosetta share worlds and add-ons within a profile. See
  [docs/shared-minecraft-content.md](docs/shared-minecraft-content.md).
- **Runtimes.** Blockintosh Wine 9.0 for both FEX and Rosetta. Rosetta offers
  Apple's GPTK 4 and GPTK 3 (D3DMetal) and experimental Mullion. FEX uses
  VKD3D-Proton by default, with Mullion as an alternative. Experimental RTX
  ray tracing and DLSS via MetalFX depend on the renderer and content.
- **Intel Macs** (experimental). `Blockintosh Intel.app`, a separate download,
  is the same launcher built for x86_64 on Blockintosh Wine Intel 7.0 (Wine
  11.20). It renders with DXVK (Direct3D 11, the default) or VKD3D-Proton
  (Direct3D 12, AMD GPUs only), chosen in Settings → Runtime. Game Mode hosts,
  Windows 10 Edition, FEX and GPTK are Apple silicon only.
- **Enhancements.** Opt-in LeviLamina client mod loader (choose, upgrade or
  downgrade its version, with a LeviMC mod library), BetterRTX presets, a
  native Vanilla RTX tuner and DLL injection, all in Add-ons → Enhancements.
  From 0.7.1, client DLLs such as Vesper and Latite work with DLL injection,
  on GPTK too. See
  [docs/optional-enhancements.md](docs/optional-enhancements.md).
- **Minecraft: Java Edition** (0.7.1). Runs natively on Java (Azul Zulu,
  downloaded for you) without Wine, with OpenGL 4.6 on Metal through
  WineMetalGL. Installations of any release, snapshot or old version, vanilla,
  Fabric or Quilt, with Sodium and Iris; mods, resource packs and shader packs
  from Modrinth or CurseForge; and your Prism Launcher, MultiMC, Modrinth App,
  CurseForge and Minecraft Launcher instances, played in their own folders.
  Recent servers can be joined from the Play page in one click, and Settings
  has the Java settings other Java launchers have: memory, your own Java per
  version, Java arguments and environment variables, the game window, and
  pre-launch, wrapper and post-exit commands. See
  [docs/java-edition.md](docs/java-edition.md).
- **More Minecraft games** (0.7.0). Minecraft Dungeons, Dungeons II and
  Legends, downloaded from the Microsoft Store or Xbox Game Pass with your own
  account, or located, Steam copies included (they run with your own Steam
  client). Each has its own Game Mode host, achievements and playtime.
  Dungeons and Dungeons II have a Mods tab (CurseForge and Nexus Mods). The
  game folder is never changed. See [docs/dungeons.md](docs/dungeons.md).
- **Windows 10 Edition** (0.7.0, experimental). The old UWP builds, 0.x
  included, with your Store licence and Xbox sign-in. Most builds run on both
  Rosetta and FEX; some only on Rosetta with GPTK. Turn it on in Settings →
  Experimental.
- **Launcher look** (0.7.0). A Minecraft Launcher layout with theme colours
  and Liquid Glass, or the classic look from Settings → App & Storage.
- **Minecraft for iOS** (0.7.1, experimental). Your own Minecraft for iOS,
  downloaded with your Apple Account through ipsw and run natively on Apple
  silicon with Metal (PearRuntime), at the Mac's own resolution, with keyboard
  and mouse. Turn it on in Settings → Experimental. See
  [docs/ios-backend-phase1.md](docs/ios-backend-phase1.md).
- **Play, Cancel and Stop.** While a game starts, Play turns into a red Cancel
  that stops the launch; while it's open, a red Stop that quits it.
- **Controllers.** Navigate the launcher and play with a controller.
  DualSense, DualShock 4 and Nintendo Switch pads are set up automatically,
  with the Switch pads' buttons in the Xbox layout. See
  [docs/controllers.md](docs/controllers.md).
- **Online.** Xbox presence, an online friends list and Discord Rich Presence.
- **Updates.** Sparkle updates, with small delta downloads between recent
  releases.

0.7.0 uses a single Microsoft sign-in for both the Store and Xbox, passkeys
included. See [docs/unified-auth.md](docs/unified-auth.md).

## Requirements

| Component | Requirement |
|---|---|
| Mac | Apple silicon, or an Intel Mac with `Blockintosh Intel.app` (experimental) |
| Intel Macs | MacOS 15.0 or later. VKD3D-Proton needs an AMD GPU; DXVK also runs on Intel graphics |
| Launcher | MacOS 15.0 or later |
| FEX gameplay | MacOS 27.0 or later |
| Rosetta with GPTK 3 | MacOS 15.4 or later, Rosetta installed |
| Rosetta with GPTK 4 | MacOS 27.0 or later, Rosetta installed |
| Mullion on Rosetta | MacOS 15.0 or later |
| Game | A Microsoft account with a Minecraft for Windows license |
| Dungeons, Dungeons II, Legends | Your own copy: Microsoft Store, Xbox Game Pass or Steam |

## Install

Download the latest release from the
[website](https://blockintosh.multision.dev) or the
[releases page](https://github.com/multision/blockintosh-releases/releases).
Open the disk image and drag `Blockintosh.app` to Applications, then open it.
On an Intel Mac, download `Blockintosh-Intel-<version>.dmg` and use
`Blockintosh Intel.app` instead. The packaged app
includes its backend and runtimes, so you do not need this repository to play.
Setup help and troubleshooting are on the
[documentation page](https://blockintosh.multision.dev/docs.html).

## AI disclosure

AI is used in this project. Blockintosh is AI-assisted engineering, not vibe
coding: it is built by developers who already know how to code, and every
decision and code change is reviewed, tested and confirmed by them before it
ships. That is one reason releases come slowly and the project is still a
beta.

- **Which AI.** Mainly Codex Astra, Claude Fable and Claude Opus.
- **Review.** Every commit is audited before it is merged, contributors'
  commits included.
- **Your Microsoft account.** Blockintosh has no sign-in of its own. You sign
  in on Microsoft's own page, and the app keeps the token it gets back
  privately, in your Keychain. It is never shared.
- **Your data.** Blockintosh collects nothing: no analytics and no tracking.
- **Microsoft's protections.** Blockintosh uses a modified
  [Xodus](https://github.com/xodus-gaming/xodus), which supports more than
  Xodus does on its own, and adds Windows 10 Edition (UWP) support for things
  such as Xbox achievements. It doesn't tamper with your account or get
  around Microsoft's handling of it.

This is the maintainers' answer to
[issue #27](https://github.com/multision/BedrockOnMacOS/issues/27#issuecomment-7427522074),
where the full statement is.

## Building from source

Building is macOS-only and needs:

- an Apple silicon Mac with the full Xcode app and Swift 6.2. The standalone
  Command Line Tools are not enough: they have no SwiftUI, and the launcher
  fails to compile with SwiftUI errors
- Python 3.9 or later
- Rust 1.98 or later, CMake and `protoc`, to build Xodus. The helper uses the
  installed nightly toolchain. Set `BOM_RUST_TOOLCHAIN=stable` to use a new
  enough stable toolchain instead
- Homebrew's `mingw-w64` (`x86_64-w64-mingw32-gcc`), for the Windows modules
- the GitHub CLI, signed in, for downloading the pinned runtime releases

Install the tools with [Homebrew](https://brew.sh) and
[rustup](https://rustup.rs):

```bash
brew install cmake protobuf mingw-w64 gh
```

```bash
rustup toolchain install nightly
```

```bash
gh auth login
```

Point the build at Xcode rather than the Command Line Tools, and let Xcode
finish its first-launch setup:

```bash
sudo xcode-select --switch /Applications/Xcode.app/Contents/Developer
```

```bash
sudo xcodebuild -runFirstLaunch
```

Upstream sources, runtimes and build output go in `upstream/` and
`artifacts/`, which Git ignores. Everything is pinned by checksum in
[sources.lock.json](sources.lock.json). Run the steps below in order from the
repository root. Each step needs the ones before it, so if a command fails,
fix that before going on: a later step will only fail in a less obvious way.
The usual order is:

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
python3 scripts/gdk_cache.py install && python3 scripts/winrt_cache.py install
```

`install-metalsharp.py` downloads the pinned Wine runtimes with the GitHub CLI.
The last step installs the prebuilt GDK runtime and WinRT DLLs, which every
Bedrock launch needs. Only a change to `patches/gdk`, `patches/winegdk`,
`native/winrt` or the WineGDK pin needs them built again, with `build-gdk.py`
and `build-winrt.py` (see [docs/beta-release.md](docs/beta-release.md)).

Xbox-linked launches also need the GDK threading delegate. Download the pinned
[GDK-Proton 10-32 archive](https://github.com/Weather-OS/GDK-Proton/releases/tag/release10-32)
(about 525 MB) to `artifacts/runtimes/downloads/GDK-Proton10-32.tar.gz`:

```bash
gh release download release10-32 --repo Weather-OS/GDK-Proton --pattern GDK-Proton10-32.tar.gz --dir artifacts/runtimes/downloads
```

Then extract the delegate from it:

```bash
python3 scripts/prepare-threading.py
```

The launcher's private Python is built from pinned Homebrew bottles: Python
3.13.16 and the OpenSSL, xz, SQLite and mpdecimal libraries it links, about
33 MB in all. Download them to `artifacts/` (the names, addresses and
checksums are under `launcher_python` and `launcher_native_libraries` in
[sources.lock.json](sources.lock.json)):

```bash
python3 -c "import json; d = json.load(open('sources.lock.json')); [print(r['archive'], r['url']) for r in [d['launcher_python'], *d['launcher_native_libraries']]]" | while read archive url; do curl -fL -H 'Authorization: Bearer QQ==' -o "artifacts/$archive" "$url" || break; done
```

`QQ==` is the anonymous token GitHub's package registry accepts for public
bottles; no account is involved. `prepare-launcher-auth.py` checks each
archive's checksum and names any that is missing or wrong.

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
| `docs/` | Design notes, the release process and release notes ([index](docs/README.md)) |
| `licenses/` | Third-party license texts bundled with the app |
| `news/` | Launcher news feed |
| `sites/blockintosh` | Project website |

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
