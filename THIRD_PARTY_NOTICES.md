# Third-party notices

Blockintosh's own code is licensed under AGPL-3.0-only (see
[LICENSING.md](LICENSING.md)). The components below come from other projects
and keep their own licenses. Exact versions, commits, archive checksums and
notice files are pinned in [sources.lock.json](sources.lock.json).

This file ships inside every packaged app at
`Contents/Resources/backend/THIRD_PARTY_NOTICES.md`, next to the `licenses`
folder and the AGPL `LICENSE`.

## Inventory

"Bundled" means the component ships inside the packaged app. "Downloaded"
means the launcher or a build script fetches it from its upstream on the
player's or developer's Mac. "Patched" means this repository carries changes
to it.

| Component | Upstream | License | How it is used |
|---|---|---|---|
| BedrockOnLinux | [Wyze3306/BedrockOnLinux](https://github.com/Wyze3306/BedrockOnLinux) | MIT | Code adapted into the Python backend. Patches used for Xodus and WineGDK |
| Xodus | [xodus-gaming/xodus](https://github.com/xodus-gaming/xodus) | GPL-3.0 | Patched, built and bundled as the Store engine |
| WineGDK | [Weather-OS/WineGDK](https://github.com/Weather-OS/WineGDK) | LGPL-2.1-or-later | Patched modules built and bundled |
| wine-uwp | [geoffwoollams/wine-uwp](https://github.com/geoffwoollams/wine-uwp) | LGPL-2.1-or-later | Windows 10 Edition: its Wine patches, with `patches/uwp`, built into WinRT and kernel DLLs bundled in the app (`assets/compiled-uwp`) |
| mc-w10-versiondb | [MCMrARM/mc-w10-versiondb](https://github.com/MCMrARM/mc-w10-versiondb) | See upstream | UWP prototype only: the list of Windows Update IDs per build, read at run time, not bundled |
| GDK-Proton threading delegate | [Weather-OS/GDK-Proton](https://github.com/Weather-OS/GDK-Proton) | See upstream | One checksum-pinned DLL, bundled in the beta app |
| Blockintosh Wine 9.0 | [aaf2tbz/blockintosh-wine](https://github.com/aaf2tbz/blockintosh-wine) | LGPL-2.1-or-later (Wine), see bundle notices | Bundled runtime for FEX and Rosetta |
| Blockintosh Wine Intel 7.0 | [aaf2tbz/blockintosh-wine](https://github.com/aaf2tbz/blockintosh-wine) | Wine LGPL-2.1-or-later, DXVK zlib, VKD3D-Proton LGPL-2.1-or-later, MoltenVK Apache-2.0 | Bundled runtime of Blockintosh Intel |
| Python 3.13 (Intel) | [python.org](https://www.python.org) macOS installer | PSF-2.0 | Private interpreter of Blockintosh Intel |
| MetalSharp Wine | [metalsharp/MetalSharp-Wine](https://github.com/metalsharp/MetalSharp-Wine) | Wine LGPL-2.1-or-later. Build glue AGPL-3.0. WineMetalGL LGPL-3.0 | Base of Blockintosh Wine, patched |
| FEX | [FEX-Emu/FEX](https://github.com/FEX-Emu/FEX) | MIT | Bundled inside the runtime |
| Mullion | [aaf2tbz/mullion](https://github.com/aaf2tbz/mullion) | LGPL-2.1-or-later | Bundled inside the runtime, patched |
| PearRuntime | [denizomer10/PearRuntime](https://github.com/denizomer10/PearRuntime) | MIT | Minecraft for iOS (Blockintosh Native): built at a pinned commit with Blockintosh's own modules and bundled |
| ipsw | [blacktop/ipsw](https://github.com/blacktop/ipsw) | See upstream | Minecraft for iOS: installed with Homebrew on the player's Mac when they set it up, not bundled |
| SDL_GameControllerDB | [mdqinc/SDL_GameControllerDB](https://github.com/mdqinc/SDL_GameControllerDB) | Zlib | Controller mappings for SDL in every Windows game's Wine session: the pinned `gamecontrollerdb.txt`, bundled (`assets/controllers`) |
| MetalVulkan (VKD3D-Proton-MacOS) | [metalsharp/MetalVulkan](https://github.com/metalsharp/MetalVulkan) | LGPL-2.1 | Bundled inside the runtime, patched. Test shaders in `tests/` |
| DXVK-MacOS and DXGI | Shipped with the runtime | zlib | Bundled inside the runtime |
| MoltenVK | [KhronosGroup/MoltenVK](https://github.com/KhronosGroup/MoltenVK) | Apache-2.0 | Bundled inside the runtime |
| DXMT | [3Shain/dxmt](https://github.com/3Shain/dxmt) | See bundle notices | Bundled in the mcSoda runtime |
| mcSoda | [koels-net/mcsoda](https://github.com/koels-net/mcsoda) | See upstream | Earlier Rosetta runtime recipe, patched |
| Mesa KosmicKrisp | [Mesa](https://gitlab.freedesktop.org/mesa/mesa) | MIT | Investigation patches only, not bundled |
| Apple Game Porting Toolkit 3 and 4 | Apple | Apple license (proprietary) | D3DMetal bundled or downloaded with Apple's notices |
| Apple Metal Shader Converter | Apple | Apple license (proprietary) | Unmodified, inside the runtime |
| Sparkle 2.9.6 | [sparkle-project/Sparkle](https://github.com/sparkle-project/Sparkle) | MIT, plus the external licenses in its LICENSE | Framework bundled for app updates |
| Python 3.13 | [python.org](https://www.python.org) via Homebrew | PSF-2.0 | Private interpreter bundled for the backend |
| OpenSSL 3.6.2 | [openssl.org](https://www.openssl.org) via Homebrew | Apache-2.0 | Bundled with the private Python |
| OpenSSL 3.5.9 | [openssl/openssl](https://github.com/openssl/openssl) | Apache-2.0 | Linked statically into blockintosh-engine (package decryption) |
| XZ Utils 5.8.4 (liblzma) | [tukaani.org](https://tukaani.org/xz/) via Homebrew | 0BSD and public domain | Bundled with the private Python |
| SQLite 3.54.1 | [sqlite.org](https://www.sqlite.org) via Homebrew | Public domain | Bundled with the private Python |
| libffi | [libffi/libffi](https://github.com/libffi/libffi) via Homebrew | MIT | Bundled with the private Python |
| mpdecimal 4.0.1 | [bytereef.org](https://www.bytereef.org/mpdecimal/) via Homebrew | BSD-2-Clause | Bundled with the private Python |
| cryptography | [pyca/cryptography](https://github.com/pyca/cryptography) | Apache-2.0 OR BSD-3-Clause | Installed in the private Python |
| cffi | [python-cffi/cffi](https://github.com/python-cffi/cffi) | MIT | Installed in the private Python |
| pycparser | [eliben/pycparser](https://github.com/eliben/pycparser) | BSD-3-Clause | Installed in the private Python |
| olefile 0.47 | [decalage2/olefile](https://github.com/decalage2/olefile) | BSD-2-Clause | Installed in the private Python |
| MinHook 1.3.4 | [TsudaKageyu/minhook](https://github.com/TsudaKageyu/minhook) | BSD-2-Clause | Debug and probe builds only, not in release apps |
| LeviLamina and its tools | [LiteLDev](https://github.com/LiteLDev/LeviLamina) | LGPL-3.0 and GPL-3.0, see upstream | Downloaded only when a player asks for it |
| BetterRTX presets | [bedrock.graphics](https://bedrock.graphics/) | Each author's terms | Chosen and supplied by the player |
| Gcenx Wine builds | [Gcenx/macOS_Wine_builds](https://github.com/Gcenx/macOS_Wine_builds) | LGPL-2.1-or-later | Optional local download for testing, not redistributed |
| Microsoft GameInput | Microsoft, from the licensed game | Microsoft terms | Extracted on the player's Mac, not redistributed |
| Streamline Pixel icons | [Streamline](https://www.streamlinehq.com) ([webalys-hq/streamline-vectors](https://github.com/webalys-hq/streamline-vectors)) | CC-BY-4.0 | One icon, `design-color-painting-palette`, converted to a 20×20 PNG and bundled as the new look's theme button |

Credit for ideas and references that did not contribute code is in
[CONTRIBUTORS.md](CONTRIBUTORS.md).

## BedrockOnLinux (MIT)

Copyright 2026 BedrockOnLinux contributors. The full notice is in
[licenses/BedrockOnLinux-MIT.txt](licenses/BedrockOnLinux-MIT.txt).

- The PE stack-reserve adjustment in `scripts/wine-handoff.py` is adapted from
  BedrockOnLinux `bol/fixups.py`. Its source checkout retains the upstream
  LICENSE.
- The version-catalogue URL validation in `scripts/launcher_service.py` is
  adapted from `bol/xodus.py`.
- The account-aware content-folder selection and pack classification in
  `scripts/launcher_content.py` follow `bol/content.py`. Transactional archive
  staging and world export are local implementations.
- The signed Xbox device, XSTS and SISU chain in `scripts/xbox_preauth.py` and
  the transactional Wine registry writer in `scripts/offline_registry.py` are
  adapted from the pinned `bol/auth.py` and `bol/wine_registry.py`. The macOS
  port keeps canonical refresh tokens in a profile-scoped Apple Keychain entry
  and turns off automatic acceptance of service offers and terms.

The SwiftUI interface is a native rewrite. Linux-specific engine, Qt, X11,
Wayland and package-manager code is not included in the app.

## Xodus and the Blockintosh Store engine (GPL-3.0)

The patches in `patches/xodus` modify GPL-3.0 Xodus source and are part of
that GPL-licensed derivative. Xodus's license is retained in
`upstream/xodus/LICENSE`. The rebuilt binary's corresponding source is the
pinned tree with the five BedrockOnLinux patches and the listed local macOS
patches applied. The profile Keychain patch 0007 is part of the same
derivative.

The experimental Blockintosh unified-auth engine is also a GPL-3.0 Xodus
derivative. It adds the shared-session sign-in patch supplied by Avery Felts
and the private credential transport in `native/BlockintoshCore`. The build
script stages the pinned source, all reviewed patches and that overlay under
`artifacts/unified-auth/source`. Experimental app packages include this
complete corresponding engine source (without build caches) under
`Contents/Resources/backend/sources/blockintosh-core`, including Xodus's
LICENSE.
Its passkey bridge (`native/BlockintoshCore/passkey.rs`) links kanidm's
webauthn-authenticator-rs (MPL-2.0) with its caBLE and USB transports, and the
qrcode crate (MIT OR Apache-2.0). The overlay `Cargo.lock` pins their sources,
which are fetched from crates.io during the engine build.

## WineGDK, Wine and the WinRT modules (LGPL-2.1-or-later)

The WineGDK DLLs are built from LGPL Wine and WineGDK source with the indicated
BedrockOnLinux follow-up patches. Their corresponding build inputs and source
remain under `upstream/WineGDK`, `artifacts/gdk-build`, `artifacts/winrt-build`
and `artifacts/gameinput-build`. The local WinRT changes in `patches/winegdk`
are LGPL-2.1-or-later Wine derivatives. Original copyright and license headers
are retained in copied and patched sources.

The standalone `blockintosh.pickers` DLL uses the pinned WineGDK storage
picker and HSTRING vector implementation (Copyright 2026 BedrockOnLinux
contributors, LGPL-2.1-or-later).

- Its local macOS transport is in `native/winrt/macos_picker.h`, with the
  adaptations in `patches/winegdk/0004-native-macos-file-picker.patch` and
  `0006-native-macos-save-picker.patch`.
- Window ownership and modal message dispatch are added by
  `0008-native-picker-modal-loop.patch`.
- The legacy WinRT save picker is adapted from the pinned BedrockOnLinux
  `winegdk-native5/0010` patch and keeps its LGPL-2.1-or-later notices in
  `patches/winegdk/0005-file-save-picker.patch`.
- The selected-path save result is in `native/winrt/macos_storage_file.h`.
- The Windows App SDK's save picker (`Microsoft.Windows.Storage.Pickers.FileSavePicker`) is
  `patches/winegdk/0009-app-sdk-file-save-picker.patch`. Its interface is declared after Microsoft's
  `Microsoft.Windows.Storage.Pickers.idl` (Windows App SDK 1.8, MIT License).
- The StorageFile activation factory and caller-apartment completion in
  `patches/winegdk/0007-native-picker-completion.patch` are adapted from the
  pinned BedrockOnLinux `winegdk-native5/0002` patch and keep its
  LGPL-2.1-or-later notices.

The Swift NSOpenPanel and NSSavePanel helper and the Python per-launch bridge
are local sources.

The standalone `windows.web` JSON runtime is built from the pinned LGPL
WineGDK source. The local patches in `patches/gdk/`, including the missing
server-certificate guard, are LGPL-2.1-or-later WineGDK derivatives. Their
checksums are recorded in `sources.lock.json`. The corresponding source is the
pinned `xgameruntime` module with the listed BedrockOnLinux follow-ups and
these patches. Original notices are retained. No GameHub engine installation
is modified.

Wine and CrossOver msync keep their LGPL-2.1-or-later terms.
[licenses/Wine-LGPL-2.1.txt](licenses/Wine-LGPL-2.1.txt) is included.

## wine-uwp and Windows 10 Edition (LGPL-2.1-or-later)

Blockintosh (and the UWP prototype app, `scripts/build-uwp-prototype-app.py`) bundles DLLs built by
`scripts/build-uwp-overlay.py` (cached in `assets/compiled-uwp`, for x86_64 and, as ARM64X, for FEX) from
Blockintosh Wine's Wine source (9.0's, for each lane's set), geoffwoollams/wine-uwp's Wine patches at commit `8ffa810`
(tag `11.22-uwp6`, without 0107) and the Blockintosh changes in `patches/uwp`. They are LGPL-2.1-or-later Wine
derivatives; the build script names every input, so the corresponding source can be rebuilt. wine-uwp's DXVK patches
are not used. msxml3's `IXMLHTTPRequest2` transport (patches/uwp 0004) is adapted from BedrockNative/WineGDK's
`dlls/msxml6/httprequest2.c`, and WinHTTP's decompression fixes (0005) from its `dlls/winhttp/request.c` (both
LGPL-2.1-or-later). The Windows Update request format follows what UWP version launchers such as MCMrARM's
mc-w10-version-launcher (GPL-3.0) send; no code from it is included. `assets/uwp/microsoft-root-2011.pem` is
Microsoft's public root certificate, pinned by its SHA-256 fingerprint. Game packages and Microsoft's VC++ framework
package are downloaded on the player's Mac at run time and are never bundled or redistributed.

## Minecraft Dungeons, Dungeons II and Legends

WineGDK's Dungeons changes (`patches/gdk` 0008 onward, LGPL-2.1-or-later like WineGDK) follow the interface layouts
and behaviour documented by multision's Dungeons2_linux_fix and Wanzho's mcd2-crossover (MIT); no code from either
is included. `native/dungeons_compat` applies the same change CodeWeavers' CrossOver makes to Wine's `advapi32`
Keychain credential listing, in memory, finding it by CrossOver's published byte pattern; no CrossOver code is
included. The games themselves, Steam and mod files are never bundled: they come from the player's own copy and
from CurseForge or Nexus Mods at run time.

## GDK-Proton threading delegate

The optional native Windows GDK threading delegate is obtained locally from
Weather-OS/GDK-Proton release10-32, using the archive and DLL checksums pinned
by the referenced BedrockOnLinux release. `sources.lock.json` records those
checksums and the exact archive member. No delegate binary is committed to
this repository. The local beta app includes the checksum-verified delegate.
Its runtime packaging and redistribution terms are separate from the LGPL
source modules above.

## Blockintosh Wine 9.0 (current runtime)

Both current runtime lanes use
[aaf2tbz/blockintosh-wine v9.0](https://github.com/aaf2tbz/blockintosh-wine/releases/tag/v9.0),
based on MetalSharp Wine 15.0 (Wine 12.0-rc1), with MetalVulkan 3ae9e30d (VKD3D-Proton-MacOS
and DXVK-MacOS in one lane), Mullion 03cb3a2a, WineMetalGL 4.7.1 (726c9322) and, on FEX,
FEX a30542b0. The bundles are Developer ID signed and notarized and keep their
`share/licenses` trees, including Apple's unmodified GPTK licenses and
acknowledgements. Source and archive pins are in `sources.lock.json`.

MetalSharp's own build glue and documentation are AGPL-3.0. WineMetalGL is
LGPL-3.0. Apple's Metal Shader Converter is unmodified and keeps its original
signature, license and acknowledgements in `share/licenses/metal-shaderconverter`.

## Blockintosh Wine Intel 7.0 (Blockintosh Intel)

`Blockintosh Intel.app` uses `Blockintosh-Wine-7.0-intel.zip` from the same
[v7.0 release](https://github.com/aaf2tbz/blockintosh-wine/releases/tag/v7.0): Wine 11.20 for x86_64,
DXVK 3.1.1 (patched for MoltenVK on macOS 13 and later) on Khronos MoltenVK 1.4.2, and a Direct3D 12
lane with MetalSharp Wine 12.0's VKD3D-Proton DLLs and MetalVulkan f11586d1's MoltenVK with an AMD
robustness2 patch. Its recipe builds on the Intel work of koels and RIADBELU
(multision/BedrockOnMacOS#25 and #26). The bundle is Developer ID signed and notarized; its record
and per-file checksums are pinned as `metalsharp_blockintosh_intel` and `blockintosh_wine_release_intel`
in `sources.lock.json`. The Wine, DXVK, VKD3D-Proton and MoltenVK licenses are in its `share` tree.

Blockintosh Intel's private Python is python.org's 3.13 macOS installer (`launcher_python_x86_64`,
signature and checksum pinned), thinned to x86_64 without Tcl/Tk. Python's license is included as
`python-org-LICENSE.txt`. cryptography 48.0.1, cffi, pycparser, websocket-client and olefile are
installed into it from `scripts/requirements-auth-x86_64.txt`; OpenSSL 3.5.9 is linked statically into
its sign-in engine as on Apple silicon.

## Earlier runtimes

These notes cover runtimes used by earlier builds. They stay here because
those builds and their sources are still published.

### Blockintosh Wine 6.0 (0.7.0 build 84)

[aaf2tbz/blockintosh-wine v6.0](https://github.com/aaf2tbz/blockintosh-wine/releases/tag/v6.0),
based on MetalSharp Wine 11.0 (Wine 11.22), with MetalVulkan 7.0, Mullion e2c7adc1,
WineMetalGL 4.1.0 (c5c1a35d) and, on FEX, FEX 2b0ddfd8.

### Blockintosh Wine 5.0 (0.6.9 build 83)

[aaf2tbz/blockintosh-wine v5.0](https://github.com/aaf2tbz/blockintosh-wine/releases/tag/v5.0),
based on MetalSharp Wine 9.0, with MetalVulkan 7.0, Mullion 2a311095 and
WineMetalGL 4.1.0, for both lanes.

### MetalSharp Wine 5.0 (0.6.6 build 68, FEX)

The private 0.6.6 build 68 FEX runtime uses the official MetalSharp Wine 5.0
relocatable archive, source commit `7b2c7fe70c3bcdf7a3daa0f0d0c0a644091c38a1`.
It pins:

- Wine `fd0fa901a625d87dc4eff65a481045eb6666190e` (LGPL-2.1-or-later)
- FEX `6f23d9e8e2b24a967f27234e6d5efa83e3e9566e` (MIT)
- Mullion `fd11e7fe4a4ed8e0aaf5c8b4f1e61a5379068521` (LGPL-2.1-or-later)
- VKD3D-Proton-MacOS 5.0, `54537b668dad054b0bcebe7525435c84a205f014` (LGPL-2.1)
- Matched DXGI and DXVK (zlib), MoltenVK (Apache-2.0), NGX cores and NVAPI

The release's other libraries and notices are kept in
`runtime/metalsharp-5.0-blockintosh8/share/licenses` and beside the graphics
modules.

Blockintosh rebuilds only the native Wine core and the window and input driver
with `patches/metalsharp5`. Upstream supplies automatic MetalFX display
scaling. The selected renderer's own NGX and NVAPI implement optional DLSS via
MetalFX. No NVIDIA game feature DLLs are added. Exact archive, patch and output
hashes are recorded in `sources.lock.json`. Build instructions and pinned
source URLs are in `docs/runtime-selection.md` and
`scripts/build-metalsharp5-runtime.py`.

### mcSoda (0.6.5 build 46 and later Rosetta builds)

The build-46 runtime is built from the community mcSoda recipe commit
[`2e65fdd4d801f6df18b96966db5cd93d4f6782b7`](https://github.com/koels-net/mcsoda/commit/2e65fdd4d801f6df18b96966db5cd93d4f6782b7).
Its Valve Wine base is `7fc704ef49c50e9702c9983a5250d5738697bb04`. The local
archive, runtime tree, core components, upstream patches and patched Wine
source diff are pinned in `sources.lock.json`. There is no published release
asset for this build. Upstream patches 0009 to 0012 replace the identical local
copies, and no additional local driver patch is applied.

Wine and its compiled libraries target macOS 15.4 with newer-API availability
errors enabled. Packaging rejects newer deployment targets before relocating
native dependencies and ad-hoc signing. It does not lower their declarations
to claim compatibility.

The runtime also includes DXMT, MoltenVK, wine-mono, wine-gecko, FreeType,
SDL2, GnuTLS and their dependencies. Keep their installed notices and
corresponding source and build materials with any redistribution. The exact
recipe and Wine base are pinned, but build paths, tools and all transitive
source archives are not fully locked for bit-reproducible builds. The recipe
and patched Wine source remain in `upstream/mcsoda`, which may link to a local
build directory. Complete corresponding-source availability remains a
public-release requirement. This release does not use GameHub Wine 11.

## Apple Game Porting Toolkit (proprietary)

Blockintosh adds the complete Apple GPTK 4 beta 3 redistributable from the
locally downloaded evaluation image. `License.rtf`, `Acknowledgements.rtf`,
`Read Me.rtf` and the framework notices remain under
`runtime/downloads/gptk-4.0-3`. Apple components remain subject to those terms.

The optional GPTK 3 installer uses the checksum-pinned
NorseGaud/siliconcellar-renderers r1 mirror and extracts only the complete
framework, bridge and matched Direct3D components. The Apple license,
acknowledgements and readme PDFs are pinned to Sikarugir revision
`9bfd1b8292747687266462ab6e2fe1561d14a730` and kept in
[licenses/](licenses/) and in the installed renderer. The original framework
LICENSE also remains intact. The in-launcher flow shows Apple's license before
the optional download. Minecraft, profiles and credentials are excluded.

GPTK is not covered by the AGPL. Anyone who redistributes it must follow
Apple's license.

## PearRuntime (MIT)

Minecraft for iOS (Blockintosh Native, `scripts/ios_native_poc.py`) runs with
PearRuntime by PearSilicon contributors, at the pinned commit
`f25e65e12f839556b0df04884e398695846a276a` (its Objective-C++ Mac Catalyst
runtime). Packaging builds its core, input, graphics, Metal, device, storage,
services and performance modules together with Blockintosh's own modules
(`native/ios_runtime`) into `runtime/pearruntime/libPearRuntime.dylib` in the
app's backend, with its `libcxxcompat.dylib`. Copyright (c) 2026 PearSilicon
contributors. The license is in
[licenses/PearRuntime-MIT.txt](licenses/PearRuntime-MIT.txt), and a copy ships
beside the runtime.

## SDL_GameControllerDB (Zlib)

Controllers in the Windows games are read by the SDL2 inside Blockintosh Wine, and SDL turns a pad into Xbox
controls only when it has a mapping for it. Blockintosh bundles the community database
`gamecontrollerdb.txt` from SDL_GameControllerDB, unmodified, at the pinned commit
`7593c5fe37f730b9a0dba7f60e1cb2d22ee6e4de` (`assets/controllers/gamecontrollerdb.txt`, checksum in
`sources.lock.json`), and points SDL at its macOS mappings (`scripts/launcher_controllers.py`). Copyright (C)
1997-2025 Sam Lantinga and the SDL_GameControllerDB contributors. The license is in
[licenses/SDL_GameControllerDB-Zlib.txt](licenses/SDL_GameControllerDB-Zlib.txt).

OpenJoystickDriver ([OpenJoystickDriver/OpenJoystickDriver](https://github.com/OpenJoystickDriver/OpenJoystickDriver),
MPL-2.0) is not bundled: when a player has installed its command-line tool, the launcher reads the mappings it prints
for its virtual pads.

## Sparkle (MIT)

The launcher embeds Sparkle 2.9.6 at `Contents/Frameworks/Sparkle.framework`
for update checks and delta updates. Copyright 2006 to 2017 Andy Matuschak,
Elgato Systems GmbH, Kornel Lesiński, Mayur Pawashe, C.W. Betts, Petroules
Corporation, Big Nerd Ranch and others. The full license, including the
external licenses Sparkle lists, is in
[licenses/Sparkle-MIT.txt](licenses/Sparkle-MIT.txt). The framework keeps its
upstream signature.

## Streamline Pixel icon (CC BY 4.0)

The new look's theme button uses the "design color painting palette" icon
from Streamline's free Pixel icons, by Streamline
([streamlinehq.com](https://www.streamlinehq.com),
[webalys-hq/streamline-vectors](https://github.com/webalys-hq/streamline-vectors)),
licensed under
[Creative Commons Attribution 4.0 International](https://creativecommons.org/licenses/by/4.0/).
Changes: its vector drawing was rasterized onto its own 20×20 pixel grid as
`native/BedrockOnMacOS/Sources/BedrockOnMacOS/Resources/theme-palette.png`, and
the launcher draws it as a template in the button's colour.

## Private Python and native libraries

The packaged Python backend uses the prebuilt Homebrew arm64 Sequoia bottles
of Python 3.13, OpenSSL 3.6.2, XZ Utils 5.8.4, SQLite 3.54.1 and mpdecimal
4.0.1. Their download checksums and exact library and notice members are pinned
under `launcher_python` and `launcher_native_libraries` in
`sources.lock.json`. Python's license is included as `python@3.13-LICENSE`
and libffi's as `libffi-LICENSE` in the bundle's `licenses` directory. The OpenSSL Apache-2.0 license and the liblzma `COPYING`,
`COPYING.0BSD` and `AUTHORS` notices are included in the bundle's `licenses`
directory. SQLite's upstream README is kept as `launcher-sqlite-README.txt`,
and mpdecimal's `COPYRIGHT.txt` is kept as `launcher-mpdecimal-COPYRIGHT.txt`.
These private copies replace build-machine dependencies that require newer
macOS versions.

The isolated signing environment depends on cryptography (Apache-2.0 OR
BSD-3-Clause), cffi (MIT) and pycparser (BSD-3-Clause). Installed package
distributions keep their license files. No dependency binaries are committed.

The read-only GameInput archive reader uses olefile 0.47 (BSD-2-Clause) to
read the licensed, player-owned MSI container, and macOS libarchive to
decompress its embedded cabinets. olefile's installed distribution keeps its
license notice in the bundled Python environment.

## Microsoft GameInput and other local inputs

GameInput payloads are extracted on the player's Mac from the licensed game.
No Microsoft GameInput binaries are added to the distributed app.

The independently downloaded Gcenx Wine runtime and the Microsoft GameInput
redistributable from the licensed game remain local external inputs. They are
not redistributed by this repository.

## Test and investigation sources

- `tests/graphics_rov_shaders.h` comes from VKD3D-Proton. Copyright 2023
  Hans-Kristian Arntzen for Valve Corporation, LGPL-2.1. Its header is kept and
  the license is saved beside it as `tests/graphics_rov_shaders.LICENSE`.
- `patches/kosmickrisp/` changes Mesa's KosmicKrisp Vulkan driver for
  investigation builds. Mesa's MIT notices are kept in the patched files. These
  builds are not part of the app.
- The ARM64EC hook probes and the Arke debug bridge build against MinHook 1.3.4
  (BSD-2-Clause). Its file checksums, including `LICENSE.txt`, are pinned in
  `docs/arke-arm64ec/minhook-1.3.4-sha256.json`. MinHook is only used in debug
  and probe builds.

## Native frame pacing

Native frame pacing is implemented by the launcher-owned
`native/metal_frame_pacing.m`, built as `libBlockintoshMetal.dylib`. It uses
public Objective-C and CAMetalLayer methods and does not modify the Wine
runtime binaries. See `docs/mcsoda.md` and `docs/frame-pacing.md`.

## Optional enhancements

LeviLamina and its dependencies are downloaded only on request from their
official LiteLDev repositories. Upstream license files in placed payloads are
kept. LeviLamina is LGPL-3.0 and GPL-3.0 software. See its upstream license and
EULA at <https://github.com/LiteLDev/LeviLamina>.

BetterRTX presets are third-party shader files chosen by the player and are
subject to their authors' terms. <https://bedrock.graphics/>

The native pack tuner implements Minecraft fog and MER formats independently.
It does not redistribute or embed the Windows Vanilla RTX App or its source
code. The upstream project is linked in the launcher for attribution and
reference. <https://github.com/Vanilla-RTX/Vanilla-RTX-App>

DLL injection is a separate implementation of a standard technique. It was
inspired by Injectosh by NaySurGithub, and no Injectosh code is included.
<https://github.com/NaySurGithub/Injectosh>
