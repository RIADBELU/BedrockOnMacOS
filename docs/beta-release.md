# Blockintosh beta release preparation

## Releasing (from the release after build 83)

The **Release** workflow (`.github/workflows/release.yml`) builds, signs, notarizes and publishes a release from a
commit of this repository. Nothing is built on a maintainer's Mac any more.

1. Set the new version and build in `release.json`, and write the notes in `news/launcher.json`. Its title must be
   `Blockintosh <version> <Channel> · Build <N>`. Merge to `main`.
2. Optional, to try the build first: run the workflow by hand,
   `gh workflow run release.yml -R multision/BedrockOnMacOS`. Everything lands on the private draft release
   `staged-v<version>-<channel>.<N>` of this repository: the zip, the deltas, `SHA256SUMS.txt`, the new
   `appcast.xml`, the release text and Apple's notary log. Nothing is public.
3. Publish by pushing the tag on that `main` commit: `git tag v<version>-<channel>.<N> && git push origin
   v<version>-<channel>.<N>`. The run creates the release on multision/blockintosh-releases (a prerelease unless
   the channel is `release`), downloads it back to check the checksums, and only then pushes the appcast item and
   notes to its `main`, which is when players get the update.

Only that tag publishes (`scripts/check_release_trigger.py`). A tag that does not match `release.json`, or that is
on a commit not on `main`, fails before anything is built, and a version already on multision/blockintosh-releases
is refused. Pushing to a branch or merging starts nothing. A manual run with `-f publish=true` also publishes, but
only from `main`.

What one run does, in order:
- Refuses a version that is already released.
- Downloads the latest published release (from the public appcast, checksum-verified): its packaged Python and
  backend infrastructure are the base app, and its Arke import proxy is reused if its recorded source digests still
  match `native/arke_bridge` (the proxy is built against the third-party Arke 0.1.0 DLL, which is not in the repo).
- Downloads the pinned Blockintosh Wine zips (`sources.lock.json`) from aaf2tbz/blockintosh-wine.
- Builds Xodus from the pinned sources and five patches, then unified sign-in (`build-unified-auth.py`:
  BlockintoshAuth and blockintosh-engine, with OpenSSL linked in statically: `build-static-openssl.py` builds
  the release pinned as `openssl_static` for `minimumMacOS`; the build refuses an engine that links anything
  outside the system), installs the prebuilt GDK runtime
  (`scripts/gdk_cache.py install`), then the app (`build-beta-app.py`): fresh Swift products, frame pacing, the
  DLL injector and GPTK DLSS DLL (MinGW), the staged Wine runtimes and game hosts.
- Checks that every binary loads on `minimumMacOS` (GPTK on its own backend minimum).
- Signs with Developer ID (`scripts/sign_release_app.py`), notarizes, staples and checks Gatekeeper.
- Sparkle-signs the zip and makes a delta from each of the latest published releases (four by default), each
  checked to rebuild the new app exactly and to verify with that app's `SUPublicEDKey`.
- Writes the appcast item, `updates/<stem>.html` and `.json` and the release text (`scripts/release_publish.py`).

The app icon needs Xcode 27's actool, which GitHub's runners do not have yet, so it is packaged from
`assets/compiled-icon-cache`. When `blockintosh.icon` changes, run `python3 scripts/build-icon-cache.py` on a Mac
with Xcode 27 and commit the result; packaging refuses a cache that does not match the source.

The GDK runtime (`xgameruntime.dll`) is prebuilt the same way, in `assets/compiled-gdk`: `build-gdk.py` needs
Wine's widl, winebuild and Windows headers, which Blockintosh Wine releases leave out. When `patches/gdk` or the
WineGDK pin changes, run `scripts/build-gdk.py` on a Mac, then `scripts/gdk_cache.py update`, and commit it. The
pull request checks fail while the cache is stale, and packaging refuses it.

The WinRT DLLs every Minecraft launch installs are in `assets/compiled-winrt` for the same reason, so a new checkout
can start Bedrock; `build-native-app.py` installs them when they are missing, and release builds package them in place
of the published app's. When `patches/winegdk`, `native/winrt` or
the WineGDK pin changes, run `scripts/build-winrt.py`, then `scripts/winrt_cache.py update`, and commit it. Both build
scripts take `--engine`, a Wine folder with `bin/widl`, `bin/winebuild` and `include/wine/windows`.

Java Edition's WineMetalGL is built in the release from its pin (`scripts/build-winemetalgl-java.py`), and packaging
refuses to go on without it: an app without it would play Java Edition on Apple's OpenGL.

What signing changes:
- The launcher, Sparkle, the bundled Python and its libraries, the unified sign-in programs (BlockintoshAuth and
  blockintosh-engine) and the file picker get the Developer ID signature, hardened runtime and a secure
  timestamp. Python gets writable executable memory (ctypes/cffi), library validation off
  and `DYLD_*` passthrough for the Wine processes it starts. Nothing else gets an exception.
- Blockintosh Wine (both runtimes), its game hosts and Apple's GPTK files are kept exactly as they are: their
  CDHashes do not change. Re-signing them would drop the FEX provisioning profile. From Blockintosh Wine 6.0 the
  Rosetta game hosts are notarized too; with an older runtime they were re-signed here with Wine's own runtime
  exceptions.
- BlockintoshAuth (the 0.7.0 account vault) and BedrockCredentials (sign-ins saved before 0.7.0) are signed as
  `dev.blockintosh.auth` and `dev.bedrockonmacos.credentials`. Their Keychain identity becomes identifier + team, so players answer one
  Keychain prompt after the first signed update and none after later ones.
- The FEX Windows 10 Edition host (`MinecraftUWPFEXGameHost.app`) isn't in the Wine archive. It is signed with
  the arm64 Blockintosh Wine's provisioning profile and that Wine's App ID. macOS accepts the profile's
  cross-architecture entitlement only from a certificate the profile lists, not from any certificate of the same
  team, so `MACOS_CERTIFICATE_P12` must be that certificate: the one Blockintosh Wine is signed with.
  `sign_release_app.py` refuses any other.

  A Mac with another Developer ID certificate of the team builds the host ad-hoc for release signing. Until it is
  re-signed, the launcher runs Windows 10 Edition on FEX under Wine directly.
- `payload-sha256.json` is refreshed for the re-signed binaries.

Repository secrets: `MACOS_CERTIFICATE_P12` (base64), `MACOS_CERTIFICATE_PASSWORD`, `APPLE_ID`,
`APPLE_APP_SPECIFIC_PASSWORD` and `APPLE_TEAM_ID` (the same as MetalSharp's); `SPARKLE_ED_PRIVATE_KEY` (exported
with `generate_keys --account blockintosh-releases -x`); `RELEASES_TOKEN`, a classic token with `repo` scope that
can read aaf2tbz/blockintosh-wine and push to multision/blockintosh-releases. A separate `BLOCKINTOSH_WINE_TOKEN`
is used for the Wine download when set.

## 0.7.1 beta build 86 (in preparation)

The notes are in `news/launcher.json`, with a Markdown copy in `docs/build85-release-notes.md`, and cover everything
since build 84 up to 2026-12-13. Before tagging, add what came after and set `publishedAt` to the release day: the
website leaves out a release dated in the future, and players see that date.

The iOS edition ships in the app. Packaging (`package-native-backend.py`, and test candidates in
`build-native-app.py`) builds PearRuntime at its pinned commit with Blockintosh's modules for Mac Catalyst
(`ios_native_poc.py build --output`) into `backend/runtime/pearruntime`, so players need no Xcode; a packaged
backend uses that copy, and `sign_release_app.py` signs it with the rest of the app's Mach-O files.
`ios_native_poc.py` ships with the backend scripts (`launcher_ios` imports it at startup), and relocation leaves
`/System/iOSSupport` frameworks alone. Checked on 2026-12-03: the packaged layout finds the bundled runtime, and
Play runs Minecraft 1.26.62 with it signed with the Developer ID and hardened runtime. A full local candidate
stopped earlier, at the pinned Blockintosh Wine 6.0 input check (not installed on that Mac); the Release
workflow installs it.

The production path (`build-beta-app.py`, which the Release workflow runs on top of build 84) shipped neither:
it copies the base app's scripts plus `launcher_*`, so `ios_native_poc.py` was missing and the backend failed
at startup (`launcher_ios` imports it), and it skips the base's `runtime/`. Its assembly
(`build-feature-debug.py`) now ships the script and builds PearRuntime into `backend/runtime/pearruntime`, and
`verify-native-beta.py` accepts the `/System/iOSSupport` (Mac Catalyst) frameworks PearRuntime links, as
packaging already did. Candidate built 2026-12-03 into `artifacts/release-0710-b85/Blockintosh.app` this way,
signed with `sign_release_app.py` (the Developer ID the Wine profile lists), not notarized:
`verify-native-beta.py` passed in full.

## 0.7.0 beta build 84 (in preparation)

Unified Microsoft sign-in with passkeys becomes the only sign-in (see
`docs/unified-auth.md`). Existing accounts are asked to sign in once more;
profiles, worlds and the data folder are unchanged. Also ships the Screen
Recording repair for the launcher wallpaper after app updates (`3cd346d`).
Build `scripts/build-unified-auth.py` before `build-beta-app.py`.

Candidate built 2026-11-27 into `artifacts/release-0700/Blockintosh.app` (2.7 GB) with
`build-beta-app.py --sdk macosx26.5` (Command Line Tools; Xcode is not installed on the build
Mac) from a writable clone of build 83's release app (its files are read-only, which made the
license copy fail) and build 83's verified Blockintosh Wine 5.0 zips. Also ships the GDK runtime
rebuilt from `patches/gdk` 0001–0007 (`build-gdk.py` now writes `gdk-build.json`, which production
packaging checks), Windows-title Xbox sign-in by default, and draft notes in
`docs/build84-release-notes.md` / `news/launcher.json`.

`verify-native-beta.py` passed signatures, payload hashes, links, game hosts, bootstrap and the new
unified sign-in checks. Its optional fresh-prefix setup at the extreme relocated path failed with
exit 53 (`could not load kernel32.dll`), the same known limit recorded for build 82; setup from the
candidate's normal path passed. Not yet signed for Sparkle, delta-built or published.

Candidate r7 (2026-11-28, `artifacts/release-0700-r7`) moves both lanes to Blockintosh Wine 6.0 (MetalSharp
Wine 11.0, Wine 11.22; notarized runtimes and game hosts) and was packaged from the committed GDK cache.
`verify-native-beta.py` passed in full, including the fresh-prefix setup at the relocated path. Launched on FEX
(Mullion) and Rosetta (GPTK 4) with Windows-title Xbox sign-in; each stopped cleanly through the quit-shortcut
path. A dry run of `sign_release_app.py` keeps both Wine runtimes and all four game hosts as notarized and signs
BlockintoshAuth, blockintosh-engine, BedrockCredentials, Sparkle and the app. The Release workflow now builds
unified sign-in (with a pinned static OpenSSL) and installs the GDK cache; it has not run yet.

## 0.6.9 beta build 83

Merged PR #6 on build 82. Pins the signed Blockintosh Wine 5.0 release for FEX
and Rosetta, based on MetalSharp Wine 9.0, with MetalVulkan 7.0 (VKD3D-Proton
and DXVK in one lane), Mullion `2a311095`, WineMetalGL 4.1.0 and FEX `c40db97e`.
Also FEX ray-tracing DLSS pacing with Ultra Performance, the GPTK DLSS quality
DLL (packaged beside the injector and checked in the production product record),
options.txt recovery after forced exits, expired Store session recovery, and the
macOS 27 wallpaper capture fix. The FEX, Mullion and VKD3D-Proton DLSS
performance tuning is by riadkabashi. Unified auth stays out of production builds.

Owner-style notes: `docs/build83-release-notes.md` and `news/launcher.json`.
Public release: https://github.com/multision/blockintosh-releases/releases/tag/v0.6.9-beta.83

## 0.6.8 beta build 82

Pins the signed Blockintosh Wine 4.0 release for FEX and Rosetta, based on
MetalSharp Wine 8.0, with Mullion alpha 4 and VKD3D-Proton-MacOS 6.0. Both
lanes retain their matching signed Release/Preview game hosts. Production
packaging also builds and includes the native DLL-injection helper.

Owner-style notes: `docs/build82-release-notes.md` and `news/launcher.json`.
Public release: https://github.com/multision/blockintosh-releases/releases/tag/v0.6.8-beta.82

Direct signed deltas cover the published 81, 80, 79.5, 73 and 72 apps. The full
signed ZIP remains available for other versions and modified app bundles.

Run regression tests before freezing release artifacts. Test subprocesses may
write Python bytecode even when the parent test runner disables it. Keep that
test interpreter outside the frozen candidate, exclude Finder metadata and
bytecode while packaging, and compare the complete candidate file/symlink set
and permissions with the signed ZIP before verifying deltas. Only clean the
build candidate; never modify someone's installed copy to make a delta fit.

## Delta updates (from the release after build 80)

Installed copies update through Sparkle deltas, so a player downloads only the files that changed. The full zip
stays in every release for new installs and for any copy a delta does not fit.

Run the delta tool with a Python environment that includes `cryptography`; the
launcher’s bundled Python already includes it. Signature verification does not
require a separate Homebrew OpenSSL installation.

After the new app is built, zipped and signed, and before anything is published, make a delta from each recent
release app players may have installed (at least the previous two):

```bash
python3 scripts/release_deltas.py --new-app artifacts/release-0681/Blockintosh.app \
  --old-app artifacts/release-0680b/Blockintosh.app --old-app artifacts/release-0679/Blockintosh.app \
  --publish artifacts/release-0681/publish --stem Blockintosh-0.6.7-build81 \
  --download-url-prefix https://github.com/multision/blockintosh-releases/releases/download/v0.6.7-beta.81/
```

The script does the following for each old app:
- builds the delta in a format the old app's own Sparkle reads;
- applies it to a copy of the old app and requires the result to match the new app file for file and to pass
  `codesign`;
- signs it with `sign_update --account blockintosh-releases` and verifies the signature against
  the old app's `SUPublicEDKey`.

It also writes `publish/deltas.xml` and adds the deltas to `SHA256SUMS.txt`. When publishing:
- upload every `.delta` to the GitHub release with the zip, then download each one back and verify it the same
  way;
- paste `deltas.xml` inside the new `<item>` in `updates/appcast.xml`, after its `<enclosure>`.

An old app must be the exact published release app (keep each release's `artifacts/release-*/Blockintosh.app`).
A player on any other build, or with a changed bundle, gets the full zip: Sparkle checks the installed app before
applying a delta and falls back to the full download.

Checked on 2026-11-10 with 79.5 → 80, served from a local feed and not published:
- the delta is 443 KB against the 740 MB zip;
- the 79.5 app downloaded only the delta, never the zip;
- the updated app was identical to build 80.

A new Wine version (4.0) still works this way. The delta carries the new Wine files compressed, and removes the
old ones, so it grows to roughly the compressed size of the new engine but stays smaller than the full zip.

## 0.6.7 beta build 80

Build 80 is merged PR #5 on build 79.5:
- Controllers on Rosetta: WineBus finds Blockintosh Wine 3.0's SDL there.
- Quit with Cmd+Opt+Q, or hold D-Pad Up + Y / Triangle. The prefix's own `wineserver -k` stops the game, and
  `options.txt` is guarded.
- The launch overlay.
- Controller navigation in the launcher.
- Arke set up on every renderer: MetalFX at 1.75x stands in for DLSS, and the sheet appears on every Arke launch.
- Enhancements are shared by FEX and Rosetta.
- LeviLamina's crash logger runs inside the game.

Built with `build-beta-app.py --sdk macosx27.3` from build 79.5's release app as the base, with the pinned
Blockintosh Wine 3.0 zips, the 79.5 icon cache (its source is unchanged) and the current Arke bridge.

Checks:
- Info.plist differs from 79.5 only in the build number.
- `verify-native-beta.py` passed on the relocated app.
- Signed with `sign_update --account blockintosh-releases`. The signature was verified with OpenSSL against
  79.5's `SUPublicEDKey`.

Archive SHA-256 `8e91996715d0551b43687e9247c60e045c79ed84eb46c7533063fef0a21a753f`. It replaced a first build 80
archive (`6a9116bb…7ebd`) that was pulled the same day because it carried an earlier draft of the release notes.

Delta updates were added to build 80 after release, with no rebuild. Each delta was made from that build's
published app (the 73 and 72 apps came from their release zips, checksum-verified), and the deltas went on the
`v0.6.7-beta.80` release and into its appcast item:
- from 79.5: 443 KB, SHA-256 `ce11577b3ebf3ed1d39275005678387145c061afa8aced9f5f4dd84c6344171f`;
- from 73: 180 MB, SHA-256 `62fa342ccc0e6534b56bda63ed9ef3a2bb22a5b3f5dca06d9a3a42d0cb406616`;
- from 72: 182 MB, SHA-256 `69f0026e32933e95e98a495bcb2dc52f2ac981381c0cda86845e0d6ccae41cde`.

The 73 and 72 deltas are larger because they bring in Blockintosh Wine 3.0, which arrived in 79.5. A 79.5 app
unzipped from the browser-downloaded release zip (quarantined) updated from the live feed in about 9 seconds. It
fetched only the 79.5 delta and ended identical to build 80.

Known issue: Vibrant Visuals is unavailable on FEX (a resource pack fails to load); Rosetta is unaffected.

## 0.6.7 beta build 79.5

Build 79.5 merges PR #4 onto the maintainer's 79.5 candidate: Blockintosh Wine
3.0 (Mullion 5b9d0fd7, VKD3D-Proton-MacOS 5.4) for both runtimes, Rosetta's
Mullion on DirectX 12 with ray tracing and DLSS, GPTK MetalFX spatial upscaling
and GPTK 4 ray tracing, and enhancement management. Built with
`build-beta-app.py --sdk macosx27.3` from build 73's release app as the base
(its published SHA-256 verified), with the Arke bridge rebuilt from the pinned
Arke 0.1.0 and a freshly compiled, source-matched icon cache. Info.plist differs
from build 73 only in version and build. `verify-native-beta.py` passed on the
relocated app. Signed with `sign_update --account blockintosh-releases`; the
signature was verified with OpenSSL against build 73's `SUPublicEDKey`.
Archive SHA-256 `5319a7bf43d8f631845a9ff8d656edde1136e631d10cccbbdb202e86ea7d3aba`.

## 0.6.6 beta build 73

Build 73 bounds Wine's native Metal presentation pool to two drawables, adds
launcher toggles for input latency tracing and three frame buffers, and fixes
FEX frame pacing: KVO-subclassed FEX layers were no longer recognized, so VSync,
the FPS cap and buffering stopped applying after the first frames. Rosetta and
FEX were exercised in game from the packaged app. The engine
`mcsoda-2e65fdd4d801-hostname1` was restored from the installed build 72 runtime;
its tree hash matches the pin. Signed with `sign_update --account
blockintosh-releases`. See `input-latency-investigation.md`.

## 0.6.6 beta build 72

Build 72 includes Blockintosh Wine 1.0 from merged PR #2, experimental RTX/DLSS
on both FEX renderers, Mac editing shortcuts, profile deletion/archive recovery,
concurrent downloads, Store product choices and actual desktop-wallpaper snapshots.
The wallpaper background captures only the desktop-background window, supports
third-party renderers, and offers a plain background without Screen Recording
permission. See [build 72 release notes](build72-release-notes.md) for verification and limits.
The normal app identity, production Sparkle feed and existing update key are
retained. The ZIP contains `Blockintosh.app`; publication is separate.
Previous-version evidence below is historical.

## Build 57 path and log fixes

Build 57 fixes Wine initialization with trailing-dot/space home folders and bounds
runtime and event logs, including output from background Wine services. See
[release notes](build57-release-notes.md). The release asset is
`Blockintosh-0.6.5-build57.zip` containing `Blockintosh.app`; Sparkle uses the
existing production feed and signing identity.

## Build 56 hostname initialization fix

Build 56 includes the user-verified null canonical hostname fix in the bundled
mcSoda runtime. See [release notes](build56-release-notes.md) and
[runtime regression evidence](runtime-setup-diagnostics.md). The public payload
is Blockintosh-0.6.5-build56.zip containing Blockintosh.app, with the existing
Sparkle feed and signing key retained. No source archive is uploaded.


## Build 55 prepared locally

`artifacts/beta-0.6.5-build55-final/Blockintosh-0.6.5-build55.zip` contains
`Blockintosh.app`, version 0.6.5-beta, build 55. The same folder contains release
notes, SHA-256, a signing record, and `updates/appcast.xml` with the prepared
build 55 item and the existing 54/53/52 history. Nothing has been published.
See [build 55 release notes](build55-release-notes.md).

Build 55 adds per-profile Minecraft version switching, desktop wallpaper with
matching HEIC appearance, light cards/rails with dark text in light appearance,
and opt-in Activity freeze controls. Version changes are in Profiles; the Play
page has no update button. Minecraft downloads stage alongside existing builds
and select the verified result only after runtime setup succeeds.

Versioned application names migrate on the first updated launch. The migration
uses an exclusive rename, relaunches from `Blockintosh.app`, and renews matching
Dock tile URLs and bookmarks. Existing canonical apps, custom filenames,
diagnostic apps and direct shortcuts are preserved. A relaunch failure rolls
the rename back when possible.

Validation on 2026-10-23:

- 434 Python regression tests passed. Native download/preferences, installation
  migration, and wallpaper probes passed. Light and dark renders covered all
  launcher pages. HEIC tests cover reversed light/dark indices, invalid metadata,
  live appearance changes and bounded 6K decoding.
- The final full package passed strict signatures, payload hashes, relocation,
  bundled Python/TLS dependencies and native runtime/bootstrap/host checks.
  No Minecraft launch or sign-in was performed as part of these checks.
- A copied production build 54 still named `Blockintosh-0.6.5-build52.app`
  accepted the signed local update, installed build 55, renamed itself and
  relaunched as `Blockintosh.app`. The final uninterrupted startup took longer
  than the initial 40-second probe deadline. A subsequent menu update check
  reported **You are up to date**.
- The actual packaged migration repaired an isolated Dock preference fixture;
  its renewed bookmark resolved to the canonical app, with the tile GUID,
  position and unrelated entry retained. This tests Dock URL/bookmark resolution
  without changing the user's live Dock. Collision and rollback probes also pass.
- Disposable world/settings/skin/profile fixture hashes were retained. Launcher
  choices were isolated from the user's defaults; test-generated window frame
  values were restored after testing. The update used disposable app copies.
- Test copies used a loopback feed and redirected preference domains, with a
  test library added to their Mach-O load commands. Their native instruction
  sections matched the production executables; the release archive contains no
  test library or preference redirection.

The exact release ZIP's Ed25519 signature was independently verified against the
public key embedded in installed production build 54. The named Keychain account
was unavailable on this run; the existing protected release key backup signed the
archive. No key was generated or changed. `release-record.json` records the
archive hash, signature, size and unpublished status. The usual wider beta and
supported-OS gameplay validation below still applies.

Build 54 fixes Microsoft licensing requests with the newer delegation ticket
format and reports licensing service refusals with their HTTP status and service
error. It reuses build 53’s packaged mcSoda runtime; Minecraft launch was
confirmed by the owner using the licensing test app.

Build 54 is published at `multision/blockintosh-releases`, tag
`v0.6.5-beta.54`, with only the application ZIP attached. The production
Sparkle feed is `updates/appcast.xml` on that repository's `main` branch.
Sign the exact uploaded ZIP using `sign_update --account blockintosh-releases`;
the default `ed25519` Keychain account is a different development identity.
Verify its signature against the installed production app's `SUPublicEDKey`
before publishing the feed entry. Build 54's signature was verified against
build 53, and an update check in the installed build 53 offered build 54.

Build 53 enables mcSoda's SDL Xbox-compatible mapping for DualShock 4 and
DualSense automatically, including existing profiles. The mcSoda runtime is
unchanged. See [controller setup and validation](controllers.md).

Build 47 rebuilds the launcher and backend together. An older installed build
that only accepts `gamehub-x64` can show an empty home screen after a newer
launcher saves `mcsoda-x64`; Activity says **Choose Bundled Wine in Settings**
without a backend request. Replace that app with build 47. Do not reset profiles
or sign-ins. Current builds accept both runtime IDs and preserve existing data.
The launcher now ignores unsupported saved runtime choices during normal startup
and records backend failures in Activity. Debug imports missing normal-launcher
profile/setup choices once, preserving explicit Debug choices and diagnostic opt-in.

`--metadata-only` now requires matching build-input provenance. It refuses apps
built from older sources or without provenance; use a full build instead.

Build 48 also fixes a distinct missing-profile lockout. Profile discovery no
longer requires the selected profile to exist. A stale or unreadable selection
leaves the chooser and create/restore/recover operations available, reports the
actual data directory and metadata issue in Activity, and keeps selection
explicit. Prefix migration runs when a profile is used, so a migration failure
cannot silently hide a valid profile. No profile records or sign-ins are reset.

`release.json` owns the app version, build number, release channel and separate
launcher/gameplay macOS requirements. Build 46 is version 0.6.5-beta, with a
macOS 15.0 launcher minimum. Gameplay requires macOS 15.4+ with optional
GPTK 3 or macOS 26.4+ with the included GPTK 4. The
lower-right rail displays `VERSION-CHANNEL`; the B / M mark and duplicate
page footers are removed. The home screen’s Blockintosh article contains only
the 0.6.5 release notes, authored in `news/launcher.json`. Earlier release history
remains in the project documentation.

## Build

```sh
# Prepare the local source archive first; see docs/mcsoda.md.
python3 scripts/setup-mcsoda.py
python3 scripts/build-native-app.py
```

If the installed Command Line Tools lack `actool`, an explicit
`--compiled-icon-cache /path/to/cache` can reuse previously compiled artwork
whose Icon Composer sources have not changed. Each icon's cache folder contains
`Assets.car`, its named `.icns`, `app-icon-info.plist`, and a `manifest.json`
with `sourceSHA256` and per-file `sha256` entries. Source or compiled-file changes
stop the build before copying any cached icon. This preserves appearance variants;
it does not substitute a generated PNG icon. The normal path still uses `actool`.

`--sdk macosx26.5` or an absolute installed SDK path can select a compatible SDK
when the current SDK requires unavailable SwiftUI macro plugins. The builder uses
SwiftPM's native build system and asks it for the actual binary output directory.
Build 46 retains the updated Icon Composer source from build 32 in `Resources/blockintosh.icon`.
Compile it with the selected Xcode so its light, dark and tintable icon stacks,
glass lighting and translucency are retained. The earlier build-28 icon cache
does not match this source and must not be used for this candidate:

```sh
python3 scripts/build-native-app.py \
  --output artifacts/beta-0.6.5-build46/Blockintosh-Beta.app
```

Use `--output artifacts/beta-0.6.5-build46/Blockintosh-Beta.app` to retain a versioned
candidate separately from the default development output.

The output is `artifacts/Blockintosh.app`, locally ad-hoc signed. The
builder stages a new app and verifies its signature before replacing an
existing candidate; an older candidate is retained with a `.previous-…` name.
Failed staging folders remain under `artifacts/.native-app-*` for diagnosis.

The builder needs Xcode, the prepared launcher authentication environment,
built Xodus/GDK/WinRT DLLs and the pinned threading delegate. Its default Wine
and D3DMetal **build inputs** are the checksum-pinned community mcSoda source build at
`artifacts/runtime/engines/mcsoda-2e65fdd4d801` and GPTK 4 beta 3 at
`artifacts/runtime/downloads/gptk-4.0-3`. Override those inputs with
`--runtime-source /path/to/runtime` and
`--python-source /path/to/framework-python` when preparing another machine.
No component is downloaded by this build script.

Build 33 uses checksum-pinned Homebrew arm64 Sequoia bottles for Python's
OpenSSL 3.6.2 and XZ 5.8.4 libraries. Build 46 also pins macOS 15 SQLite
3.54.1 and mpdecimal 4.0.1 bottles to avoid resolving the build machine’s
newer-OS libraries. Download the archives listed under
`launcher_native_libraries` in `sources.lock.json` to their named paths in
`artifacts/` before building. Packaging copies only the named libraries and
notices, relocates their dependencies, and audits their macOS minimums. No
OpenSSL or XZ compilation or changes to the machine's Homebrew installation
are needed. Wine and GPTK retain their original pinned libraries.

Release metadata and offline news can be refreshed without rebuilding code via
`python3 scripts/build-native-app.py --metadata-only`; this recomputes the backend
inventory and re-signs/verifies the existing candidate. Use a full build for code
or runtime changes. Packaging rejects native launcher/backend dependencies whose
declared macOS minimum exceeds `minimumMacOS`. The Wine and GPTK runtime trees
are audited against `minimumGameMacOS`; runtime preparation and gameplay check
that requirement before starting Wine, including Editor and direct shortcuts.

The completed app contains:

- Native launcher, credential helper, artwork and offline beta news.
- A native macOS file picker for Minecraft's Classic Skins import. The WinRT
  picker class is registered in each profile to a separate `blockintosh.pickers`
  module, so Wine's existing storage DLL stays intact. A private per-launch
  bridge opens `NSOpenPanel` and returns the selected Mac file as a Wine Z: path.
  No manual copies into C: are needed. Cancel returns an empty selection, and
  closing the game cleans up the bridge and any open picker.
- Backend scripts, Xodus CLI, patched GDK/WinRT modules and the verified GDK
  threading delegate.
- Community mcSoda x64 and the complete GPTK 4 beta 3 D3DMetal redistributable.
- Python.framework, the standard library, authentication/WebSocket packages,
  native library dependencies and a CA certificate store. Copied Mach-O
  dependencies are relocated before signing; bundle symlinks cannot escape.
- Two Game Mode host apps with a pinned final ntdll hash and relative runtime
  paths, source revision/patch records, available license notices, and a SHA-256
  inventory of the shipped backend.

Video settings read and write the selected edition's options. Preview never
falls back to Release's settings, even when Release was played more recently.
Run each edition once to create its options before changing frame pacing.

Gaming Services compatibility retry is one app-wide opt-in, shared by Release,
Preview and every profile. On first use, an existing opt-in in any active
profile is migrated to `launcher-settings.json` in Application Support. The
saved global choice takes precedence thereafter; profile archives do not export
or restore it. A mismatch may trigger one retry for exactly the observed
services revision, while unsupported GDK interfaces remain rejected. This does
not rewrite Minecraft or implement missing runtime APIs.

At run time the app selects its own backend before any old saved workspace
preference. It uses its bundled Python and Wine without falling back to
GameHub, Homebrew or a source checkout. A missing bundled component is an
installation error. `--development` explicitly retains the source-folder
launcher workflow instead of making a distributable app.

## Player data

The app excludes Minecraft downloads, Wine prefixes, player worlds, accounts,
tokens, caches and development logs. These are never copied from the developer
machine into a candidate. Microsoft credentials remain in Apple Keychain.
The packaged backend writes downloads and caches below
`~/Library/Application Support/BedrockOnMacOS`, with Default’s runtime prefix
under `default/prefixes/gamehub-x64`. Managed profiles and backups retain their
existing Application Support locations. Minecraft GameInput is installed from
the player’s licensed game, including for a fresh Default profile.

Development-checkout Default data is preserved in place and is not silently
migrated. Archive it with the development launcher and restore the `.bomprofile`
in the beta to bring saves and packs across. Re-download Minecraft through
the beta with the licensed Store account. Restored profiles start Offline.

Installed add-ons can be removed through **Add-ons → Installed → pack → Remove
Pack**. Removal uses the shared operation lock and closed-game gate, validates
the exact profile/edition pack, rejects linked content, and moves it into
`<prefix>/.removed-packs/<removal-id>`. The folder includes the original
relative location and pack files for manual recovery while Minecraft is
closed. Worlds and other packs are kept. Multi-pack add-ons are removed one
component at a time. Templates can be removed without deleting worlds created
from them.

Direct-launch apps copy the bundled backend too, so they do not depend on the
development checkout. They are consequently similar in size to the main app;
existing shortcuts created by older launchers retain their old dependencies.

## Release boundary

This output is a **local beta candidate**, not a public release approval.
Developer ID signing/notarization, clean supported-Mac installation and actual
gameplay with the relocated payload still need verification. Rosetta is required
for the x64 game runtime. **The launcher requires macOS 15+, while Minecraft
runtime preparation and gameplay require macOS 15.4+ with GPTK 3 or 26.4+ with GPTK 4**. The copied D3DMetal
framework links `libdxccontainer.dylib`, whose Mach-O minimum OS is 26.4; several
Wine deployment declarations are adjusted to macOS 15.4 and re-signed. The launcher checks the game requirement and
shows a clear error on older systems. The Metal 3 setting uses the same GPTK
payload and does not lower its operating-system requirement. Testing on an
actual macOS 15 system remains outstanding. Supporting gameplay on older macOS
versions requires compatible runtime components and gameplay testing.

Before public distribution, complete component redistribution review for the
Community mcSoda build, Apple D3DMetal/GPTK and GDK threading delegate; retain
the exact corresponding source/build inputs and required license materials
for shipped Xodus/Wine derivatives. Source revision records and patches alone
are not a completed release source package. The local bundle’s inventory
records exactly which bytes were included. Minecraft and user credentials are
excluded from distribution.

Realms, Marketplace, end-to-end invites, sustained performance, repeated
shutdown/recovery and more account combinations remain beta validation work.
Controller navigation, self-update, full prefix rebuild and relocation are
not included. These boundaries also appear in the in-app news article.

## Original 0.6.0 validation on 2026-10-10

- Native Swift release compilation and strict/deep local signature verification
  passed. Home and the full first-beta article were inspected in the running UI;
  the single lower-right version label is visible and the old footers are gone.
- 178 Python regression tests: 169 passed, with nine remaining failures in
  Friends/DXMT tests from the previously confirmed baseline. The compatibility
  tests cover app-wide migration, both editions and profile types, exact-revision
  retry limits, unsupported interfaces, and archive independence. Run with
  `TMPDIR=/private/tmp artifacts/launcher-python/bin/python3 -m unittest discover -s tests`
  to use the authentication dependencies and canonical macOS temporary paths.
- A complete copy moved to a temporary app path containing spaces passed strict
  signature verification, every backend payload hash, and internal-symlink
  checks. All copied Mach-O files were audited; absolute non-system load
  paths and stale Homebrew/Apple build-machine search paths were removed.
- The moved app’s Python imported its authentication/WebSocket and native
  standard-library dependencies with a bundled-only developer-free PATH. Its
  local CA store loaded 188 certificates. Wine 11 and both hashed native game
  hosts ran from the relocated payload. An x64 probe loaded D3DMetal and all
  its native dependencies successfully.
- An isolated fresh Default prefix was prepared from a moved copy using the
  bundled Wine/GDK/WinRT components and the existing licensed game’s GameInput
  installer. Setup passed and the scratch wineserver was stopped. No account
  sign-in, actual game launch, or existing player-world changes were performed.
- Edition-specific video tests cover both save orders and missing Preview
  options. Picker tests cover filters, Unicode/spaces in host paths, Cancel,
  per-game directory lifetime and helper termination. The real macOS dialog
  opened in an isolated Wine probe; in-game skin application still needs a
  gameplay retest. The `NtQueryWnfStateData` log also occurs in previously
  confirmed successful sessions and is not used as proof of the skin failure.

Repeat relocation checks with
`python3 scripts/verify-native-beta.py artifacts/Blockintosh-Beta.app`.
Add `--setup-game /path/to/licensed/Minecraft` for the disposable GameInput/prefix
setup check. This verification helper requires Xcode and Rosetta on the build
Mac; these compiler tools are not app run-time dependencies. Logs for this run
are under ignored `artifacts/beta-*.log`.

### Runtime preparation and Repair in 0.6.1 (build 10)

The original beta could report a successful MSI installation while GameInput
landed under a literal `%SystemDrive%` directory rather than the prefix's
`drive_c/Program Files`. A tester recovered by copying that payload into the
correct directory. The original ZIP does not contain the misplaced tree; an
MSI run can create it relative to its working directory, including inside the
app backend. The `/etc/machine-id` warning also appears in successful runs.

Prepare and Repair now read the licensed game's MSI as an archive using olefile
and macOS libarchive. They validate the File/Component/Directory tables and
cabinet file sizes, then copy the x64/x86 GameInput tree into the canonical
prefix directory without executing MSI installation actions. The input service
DLL registers its COM interfaces and the input service registers from the
correct C: path. The x64 redist continues to be installed under both system32
import names.

Normal Prepare/Play reuses an existing GameInput installation, including a
manual copy. Repair takes the existing mandatory Minecraft-data backup, extracts
fresh files from the selected licensed game, restores damaged or missing runtime
files, and refreshes service registration. Extraction failure stops before any
installed GameInput files are changed. Worlds, packs and account selections are
preserved. No Microsoft GameInput binaries are added to the app payload.

The packaged Wine engine now lives under `runtime/wine` to shorten built-in
module paths during App Translocation. Minecraft's environment disables the
unused Mono/Gecko automatic installers. The relocation verifier uses a deep
path containing spaces and checks fresh setup, repeated setup and real repair
of damaged GameInput components with Minecraft-data backup verification.

0.6.1 validation on October 10, 2026:

- All 60 targeted tests passed: payload extraction, prefix setup, packaging,
  news history, profile backup/lifecycle and account handling.
- The licensed Release and Preview MSIs both extracted five matching GameInput
  payload files. The x64 redist is 895,376 bytes, matching the tester's payload.
- The signed build passed the deep relocation verifier with bundled Python,
  Wine, D3DMetal and both game hosts. Fresh setup succeeded; repeated setup kept
  the installed redist's inode and modification time.
- The real Repair command restored corrupt x64 redist/service files, a missing
  x86 redist, both system32 input aliases and the GDK DLL. A synthetic test world
  was unchanged and present in the verified pre-repair `.bomprofile` backup.
- The complete original 0.6.0 article is retained below the 0.6.1 notes.
  Gameplay and the tester's macOS 27.1 system were not exercised. The standalone
  GameInput object-release probe still hits the previously documented lifecycle
  failure; these checks establish preparation and repair, not gameplay behavior.

The distributable candidate is `artifacts/Blockintosh-0.6.1-beta.zip`, containing
`Blockintosh-Beta.app` version 0.6.1, build 13. Its source app is retained at
`artifacts/beta-0.6.1/Blockintosh-Beta.app`. Build, regression and relocation logs
are `artifacts/beta-061-clean-{build,regression-tests,verification}.log`.

Build picker modules with `python3 scripts/build-winrt.py`. For an interactive
WinRT-to-NSOpenPanel check, run
`python3 scripts/probe-native-file-picker.py --app artifacts/Blockintosh-Beta.app`.
Use `--cancel` to verify cancellation, or `--transport-only` to test the real
Wine API and file-reading path using a scripted host response without a dialog.
Add `--save` to exercise Minecraft's export ABI and verify Wine writes to the
selected host `.mcworld` file; `--save --existing` also checks that picking an
existing file does not truncate it before the caller writes. `--wine PATH`
selects an installed engine when testing from a checkout without a packaged
runtime. Probes use disposable prefixes and synthetic files, without starting
Minecraft or accessing accounts/player worlds.


## Editor and native save picker in 0.6.2

The source launcher now has a secondary icon button next to Play for **The
Editor**. It launches the selected Retail or Preview build using the same
profile, Store sign-in, Xbox preparation and runtime checks as Play. The
activation argument is `minecraft://creator/?Editor=true`, or
`minecraft-preview://creator/?Editor=true` for Preview, as documented by
[Microsoft](https://learn.microsoft.com/en-us/minecraft/creator/documents/bedrockeditor/editorinstallation).
Normal Play clears inherited Editor activation state.

Minecraft's export path activates the legacy
`Windows.Storage.Pickers.FileSavePicker`, and in current builds the WinAppSDK
`Microsoft.Windows.Storage.Pickers.FileSavePicker` (a structure block's export
failed with "Failed to find library" for it, issue #39); Classic Skins uses the
WinAppSDK `Microsoft.Windows.Storage.Pickers.FileOpenPicker`. All three route
to `blockintosh.pickers.dll`. The native helper uses `NSOpenPanel` for imports
and `NSSavePanel` for exports. The bridge carries extension filters, suggested
locations, commit button text, suggested save names and default extensions.
The save panel provides macOS overwrite confirmation. Cancel completes with
no selected file, and game exit terminates any owned panel.

A confirmed save creates a missing destination without truncating an existing
file. The save result implements the `IStorageFile`/`IStorageItem` path handoff
Minecraft consumes, and Minecraft writes the export after receiving the Wine
Z: path. Imports also register `Windows.Storage.StorageFile` in the isolated
picker DLL, implementing `GetFileFromPathAsync` and the file's Name and Path.
Unrelated StorageFile stream/copy/move operations return `E_NOTIMPL`.
Open and save pickers return completed async operations on the calling
apartment when the native panel closes. This avoids Wine's unsupported
cross-apartment continuation path, including when the user cancels.
While a native panel is open, the bridge dispatches Windows messages and
disables its owning game window as a modal picker does. It restores the
window before completing the operation. A queued `WM_QUIT` aborts the
picker and remains queued for the game to process.

The regression probe covers cancel → select → cancel → select on the same
picker, callback-time GetResults/Close, StorageFile conversion, Unicode paths
and missing files, plus queued message delivery while the owner is disabled
and restoration after selection/cancellation. `--quit` checks shutdown message
preservation. Add `--multi` for the multi-file result vector. Run
`python3 scripts/probe-native-file-picker.py --transport-only --sequence`;
add `--sta` to exercise a single-threaded caller.

Rebuild with `python3 scripts/build-winrt.py` and
`python3 scripts/build-native-app.py` to include these changes in a new app.
The 0.6.2 candidate includes these changes; the retained 0.6.1 archive above is historical.
Validation covers native panels and Wine read/write probes using synthetic
files, Unicode names, Cancel and preservation of existing file contents before
the caller writes. The completion regression passes for both single-threaded
and multithreaded callers, plus repeated multi-file picks. The previous DLL
fails the completion check; the bridge before the modal-loop fix also fails
the queued-message/owner-restoration regression. Editor launch has been
confirmed with the licensed 26.52 build; Editor content import still needs
validation. Skin file loading and application have been confirmed by the user,
including the model preview and main-menu avatar. The custom-skin tile refresh and normal completion without
leaving the editor still need in-game retesting after the modal-loop fix.

## 0.6.2-beta (build 15)

This candidate includes the current Editor/native picker changes above and
launcher-owned Discord Rich Presence using application `1558843816000360539`.
Presence follows launcher pages, installation, launch, Release/Preview gameplay,
detected local/Xbox game activity and The Editor. Settings provides immediate
global sharing controls; Offline profiles work independently of Xbox presence.
The local worker handles reconnects, bounded/coalesced updates and shutdown
cleanup without blocking gameplay. See [Discord setup](discord-presence.md)
for the application artwork keys and remaining live profile checks.

Build 15 uses the supplied `blockintosh_colin.icon` Icon Composer design for
the macOS application icon. The SVG artwork displayed inside the launcher
is unchanged. This candidate supersedes 0.6.2-beta build 14.

The app is built at `artifacts/beta-0.6.2-build15/Blockintosh-Beta.app`; the
shareable local archive is `artifacts/Blockintosh-0.6.2-beta-build15.zip`.
The adjacent `.release.txt` record identifies the status, exact ZIP SHA-256
and system requirements. This remains an ad-hoc signed local candidate with
the release boundary described above.

## 0.6.3-beta download progress and runtime preparation

Minecraft Release and Preview acquisition now reports byte progress through an
opt-in Xodus JSON stream (`BOM_XODUS_PROGRESS=1`). Ordinary interactive Xodus
commands retain their terminal bars. The launcher replaces Play with an animated
ring during installation and shows a linear bar, percentage and byte counts in
Builds. Download preparation, build verification and runtime preparation have
distinct states; success is reported only after both the completed-build check
and the selected profile’s runtime setup succeed. Activity and the
CLI console retain readable percentage/byte updates. Reduce Motion disables
ring rotation and progress interpolation.

Rebuild Xodus with `python3 scripts/build-xodus.py` before building the app to
include the byte progress emitter. The current source metadata is 0.6.3-beta,
build 20; the 0.6.2 candidate paths above are historical.

The Install Build action runs the existing setup-only runtime path immediately
after verifying the download, using that exact build, the selected profile’s
prefix, its runtime engine and graphics backend. WinRT, native GameInput and
required prefix components are prepared under the same operation lock as the
download. It does not launch Minecraft or perform Xbox gameplay preparation.
Existing valid runtime components are reused by the normal setup checks.

During setup the install indicator shows “Preparing runtime” and profile/launch
actions remain disabled. A setup failure preserves the downloaded build,
reports that runtime preparation failed and directs the user to retry
installation or use the existing Prepare runtime action in Settings. The
manual action remains available for another profile or a later retry.

Installed add-on names and descriptions now resolve exact manifest keys from
each pack’s `texts/en_US.lang`, with literal manifest/folder fallback when a
translation is missing or unreadable. Each Installed row has a folder button
that opens the pack’s directory in Finder; the existing detail page provides
the same action. See [Add-ons page](addons-page.md) for parsing details.

## Build 19: linked packs and first-run preparation

Installed add-ons include symlinked pack folders and symlinked pack-type
directories. Records retain the installed link path and include a `linked`
flag. The UI labels these packs Linked, opens them through Finder, and disables
Remove Pack. Backend removal continues to reject linked paths and content.

Apple-silicon runtime operations first execute `arch -x86_64 /usr/bin/true`.
A missing translation layer produces Rosetta installation instructions in a
native error dialog; the command is shown to the user rather than run by the
launcher. Prepare and CLI launch also translate bad-CPU errors into readable
guidance. Download is stopped before acquisition if runtime prerequisites fail.
Play prepares an uninitialized profile before accessing Xbox credentials.

Runtime output forwarding observes the main process exit and drains available
final output. It closes pipes retained by background Wine services so setup
or game completion can release the operation lock and permit another launch.
A synthetic pipe-holder test reproduced the old hang and verifies a second
launch completes with the fix. This establishes the completion fix, while
the reported M5/macOS 27.0.1 relaunch failure and VSync-off mouse instability
remain unconfirmed without a matching gameplay reproduction. The submitted
report did not include its third issue or appendix logs.

## Build 20: McSoda and GPTK 4 beta 3

Both beta and development launchers now use McSoda 11.0-4 and GPTK 4 beta 3.
DXVK and DXMT are removed from the launcher choices and runtime plans. Existing
DXVK, DXMT and development GPTK selections resolve to D3DMetal without changing
profile data. The old development preferences overlay is ignored. The internal
`gamehub-x64` identifier is retained solely for save/account/shortcut path
compatibility; it selects McSoda and never loads the old GameHub runtime.

McSoda needs `WINEDLLPATH_PREPEND`, builtin D3D overrides, and its
`CX_APPLEGPTK_LIBD3DSHARED_PATH`/`CX_ACTIVE_GRAPHICS_BACKEND` variables. Pointing
only `WINEDLLPATH` at GPTK incorrectly loads WineD3D. The launcher uses the pinned
read-only redistributable directory directly, preserving the complete framework
and license notices. No graphics DLL is copied into a player's prefix.

The McSoda archive SHA-256, build-recipe revision, component source references,
and GPTK metadata/hashes are pinned in `sources.lock.json`. The runner includes
its upstream `share/mcsoda/SOURCES.json` and LGPL notice. Apple notices remain
beside the full redistributable. Runtime binaries and player-owned Minecraft are
not committed to this repository.

The local candidate remains ad-hoc signed until a Developer ID identity and
notarization credentials are available. Device probes establish API availability;
clean-Mac installation and Minecraft gameplay/relaunch remain release checks.

## Build 21: native mouse runtime registration and HiDPI

Every native GameInput setup/launch now verifies RedistDir in both the 64-bit
and 32-bit registry views, plus the canonical demand-start service entry.
McSoda's regsvr32/serviceconfig commands can return success without these
entries; profiles with existing files previously skipped registration repair.
The check heals those profiles and restores incomplete native installations.
A disposable McSoda profile reproduced missing registration, passed the repair,
and reused it on the next setup. Actual Minecraft mouse movement still requires
an in-game retest; device enumeration alone does not establish live input.

Settings → Display & performance → HiDPI resolution is saved per profile,
included in profile archives and applied to Release, Preview, Editor and
shortcuts on the next launch. It sets Wine's HKCU Mac Driver RetinaMode; the
selected prefix's Wine session restarts when that option changes. Other profile
sessions and Windows UI/font DPI settings are not changed. Higher rendering
resolution can cost performance. HiDPI defaults off for old/new profiles.

## Build 22: relative raw mouse input

McSoda's Mac driver now sends relative raw movement separately from normal
cursor/window events. The original driver exposed screen pixels as normalized
absolute raw input; native GameInput reported no relative movement. A live
human-operated diagnostic reproduced the failure and confirmed movement,
clicks and keyboard input with the patched driver across GameInput v0/v1/v2.
D3DMetal D3D11 and D3D12 device checks also passed. On October 16, 2026, the
user confirmed that Minecraft menus and in-world camera movement work with
build 22. This is an initial gameplay pass; sustained stability and repeated
relaunch testing remain pending.

Only the Mac driver is rebuilt; the upstream McSoda core is preserved. The
local patch and input hashes are pinned in `sources.lock.json`. Exact prepared
source accompanies the source archive.

## Build 23: D3DMetal window resizing

McSoda now updates its bridge-owned D3DMetal render views when window geometry
changes. Windows resize messages and backbuffer resizing already worked, but
the Mac view stayed at its initial size because the bridge bypasses the core's
OpenGL/Vulkan surface registration. The driver refreshes those views on window
events while preserving reference lifetime and lock order. HiDPI on/off resize
probes exercise real D3DMetal presentation. On October 16, 2026, the user
confirmed that Minecraft edge resizing, macOS title-bar fullscreen and returning
to windowed mode all render correctly in build 23. Sustained stability and
repeated relaunch testing remain pending.


## Build 24: guided onboarding

First-run setup now guides Microsoft Store sign-in through Xodus, confirms
saved credential metadata before continuing, checks Rosetta and offers its
installation through macOS authorization after explicit license consent.
Incomplete sign-in and installer failures leave setup retryable. Completion
is saved only when both checks pass. Settings and the Minecraft menu reopen
setup; direct-launch shortcuts retain their existing startup flow.

The new candidate is `artifacts/beta-0.6.3-build24/Blockintosh-Beta.app`.
The ZIP, matching source archive, checksums and release record are retained
in that directory. See [onboarding](onboarding.md) for implementation and
validation details. Live Microsoft authentication and a Rosetta installation
on a clean Mac remain interactive checks.


## Build 25: Wine user-folder data recovery

McSoda uses `crossover` while the former GameHub runtime used `steamuser`.
Minecraft reads the current Windows AppData folder, while the launcher had
continued listing saves from both locations. Both folders on the development
Mac are owned by the same macOS user; this regression was a path mismatch.

Prepare and Play now query the actual runtime AppData path and publish a
staged union of legacy Minecraft data into that directory before Minecraft
starts. Release/Preview and account directories remain separate. Conflicting
world databases stay whole in separate folders. Legacy trees remain untouched;
the previous destination is retained in `.blockintosh-content-backups` inside
the prefix. Completion markers make recovery idempotent and let the launcher
follow the same data tree as Minecraft. Copy failures do not replace live data;
publication failure rolls the destination back.

Validation: recovery regression tests, existing profile/content/lifecycle/service
checks, and a native Windows AppData/FindFirstFile probe under McSoda. The probe
reproduced hidden legacy saves, then found both old and new worlds in Release
and Preview after recovery, with original bytes unchanged. Actual Minecraft
world-list confirmation remains a user gameplay check.

Build 25 artifacts are in `artifacts/beta-0.6.3-build25`.

## Build 26: optional GPTK 3.0 stable graphics

Settings offers Install GPTK 3 beneath the included GPTK 4 beta 3. Select Apple's
stable 3.0 evaluation image or mounted volume to install the complete matched
redistributable and notices outside the app, then select it per profile.
Switching generations restarts the selected Wine session; profile data stays in
place. GPTK 4 remains the default. See [installation and validation](gptk3-fallback.md).

This provides a fallback for reported purple/transparent Fancy and Simple UI.
The supplied screenshot shows GPTK 4 beta 2; the candidate includes beta 3.
The exact M2/macOS 27.0.1 gameplay issue has not been reproduced locally.
Build 26 is a checkpoint for the first reported issue; the second issue is pending.

## Build 27: persistent FPS limits and native Metal VSync

Frame pacing is saved per profile and edition, displayed independently of
Minecraft's normalized options, and reapplied before each launch after data
recovery. The Mac driver now applies the requested VSync and FPS ceiling to
its Metal layer with both GPTK 4 and optional GPTK 3. Both game-side frame limits
are left Unlimited, avoiding Minecraft's rewrite of custom values to 60.
Apply the desired choice once after updating. Existing choices cannot be
recovered after an older build/game has already normalized them to 60.

An isolated Minecraft run reproduced 144 → 60 in the basic option and 144 → 0
in the advanced option. Native swapchain probes establish presentation above
60 with VSync off and restoration of display cadence with it on. Profile,
edition, account-switch, backup/rollback and archive regressions are covered.
See [frame-pacing implementation and checks](frame-pacing.md). The exact
M4/macOS 27.0.1 gameplay case remains an affected-device retest. The GPTK 3
installer fallback from build 26 remains included.

## Build 28: GPTK 4 UI compatibility on macOS 27

The purple/semitransparent Simple/Fancy menu regression is now reproduced on
M1/macOS 27.0.1 with GPTK 4 beta 3. Selecting GPTK 4's documented Metal 3
backend restores normal colors and opacity with the same game and profile.
Build 28 applies this automatically on macOS 27 and later while retaining the
complete GPTK 4 pair. Players can choose Simple, Fancy or Vibrant Visuals;
GPTK 3 remains optional. Recreate previously exported direct-launch apps.

This is a validated backend compatibility mitigation, not a patch inside
Apple's proprietary Metal 4 renderer. The precise failing API/shader remains
unidentified. See [controlled reproduction and diagnostic entry points](gptk4-macos27-ui.md).

## 0.6.4 build 29: return to GameHub Wine 11

The current runtime is GameHub 10000073; the build 20–28 sections above are
historical. Runtime binaries remain unchanged and are checksum-pinned in full.
The retired runtime, its build script and its driver patches are no longer
packaged. GPTK 4 beta 3, optional GPTK 3, the macOS 27 compatibility switch,
onboarding, GameInput registration/repair, save recovery and profile settings
remain in place.

HiDPI retains the 0.6.3 per-profile RetinaMode registry setup, selected-prefix
restart, UI, archive and launch propagation. GameHub's own client-surface
integration handles D3DMetal resizing. Native frame pacing now uses the
launcher-owned helper, without replacing any Wine driver or core binaries.

Minecraft AppData is explicitly bound to the existing profile user folder.
Recovered profiles follow their latest recovery marker; existing crossover
profiles retain crossover, older steamuser-only profiles retain steamuser, and
fresh profiles use crossover. Windows may still report steamuser as its login
name; both the APPDATA environment and Windows known-folder API use the retained
Minecraft data location. Legacy data recovery remains non-destructive.

## 0.6.4 settings and card refresh

The separate GPTK 3 installation and selection controls have been removed from
Settings. Display & Performance now includes a per-profile “Use Metal 3 fallback”
switch with a Golden Gate purple/transparent UI explanation. The default remains
on for macOS 27+. Explicit on/off choices reach Play, Editor and shortcuts and
survive profile archives; the selected prefix restarts when the Metal mode changes.

Display controls occupy the wide column. Launcher panels now use a single surface,
consistent spacing and aligned toggle rows; side cards use compact details and
quiet action rows. Secondary account, runtime and content help is expandable.

## 0.6.4 build 30: repair saved-pacing startup

Build 29 could abort ARM-native Xodus before game startup when VSync or a frame
limit was saved: the x64 Metal helper was injected too early. Build 30 relays
its path without injection through native bootstrap and applies it only to the
final Wine/Game Mode process. The native file picker also keeps a clean launch
environment. Existing settings and data are retained. Relocated package checks
now cover native Xodus/Python with saved pacing and x64 host loading.

## 0.6.4 build 33: pack imports and launcher minimum

Pack manifests now accept line and block comments while preserving strings and
the original pack files. Import, installed-pack metadata and duplicate UUID
detection use the same parser. This fixes Bedrock Developer Art failing at line
59 and applies to nested `.mcaddon` packages and world-template manifests too.
Malformed manifests still fail before any part of an add-on is installed, with
the manifest line and column included in the error.

The launcher minimum is now macOS 15.0. The unchanged GameHub Wine 11/GPTK 4
beta 3 payload has a separate macOS 26.4 requirement, enforced before runtime
preparation or gameplay. The dependency audit retains the macOS 15 limit for
Python and all other launcher dependencies, allowing only the gated Wine/GPTK
trees to use the game minimum. This does not claim macOS 15 gameplay support.

The in-launcher article includes the complete build-32 notes and the build-33
import fix and operating-system requirements. It contains only 0.6.4 changes.
Recreate existing shortcuts to include the new backend and runtime checks.

## 0.6.4 build 34: GPTK 3 inside the launcher

Runtime → Advanced compatibility now downloads and prepares an optional GPTK
3.0 renderer, with a built-in PDF license view, explicit agreement and progress
in Settings and Activity. The 15.6 MB renderer-only mirror, exact archive hash,
size and license-notice hashes are pinned in sources.lock.json. Only the
renderer is installed; GameHub Wine remains unchanged.

The staged copy retains the whole framework, bridge library, paired PE modules
and native bridge symlinks. Validation checks required links and actual native
OS requirements before publication. Installation selects GPTK 3 only after
success; network, archive, notice and validation failures retain the profile's
previous selection. Retry remains inside Settings.

Backend selection remains per profile, including Play, Editor, preparation and
new shortcuts. OS preflight now checks that selected renderer instead of always
requiring GPTK 4's minimum. GPTK 3 requires macOS 15.4 based on its shader compiler;
GPTK 4 keeps the macOS 26.4 requirement. The launcher itself requires macOS 15.
See [GPTK 3 installation and compatibility](gptk3-fallback.md).

## Build 35 diagnostics

Build 35 adds default Wine SEH output, persistent complete launch logs, a final
child graphics snapshot and raw Wine/Xodus exit events. Activity opens the saved
log folder. The Python wrappers preserve child status, and the pinned Xodus
handoff patch maps signals to a nonzero shell status. See
[launch diagnostics](launch-diagnostics.md) for collection and interpretation.


## 0.6.5: community mcSoda and launch stability

The release notes combine all 0.6.5 changes into one article.

- Community mcSoda v0.1.2-blockintosh replaces GameHub Wine 11. The complete
  runtime is pinned to recipe commit `c8cc258aee6c039385f72ae9b1679b9bb91e8f2e`;
  native Game Mode hosts match its Wine core.
- Community raw-input and D3DMetal surface-lifecycle patches retain native
  GameInput relative mouse input and resize tracking.
- Windows Profile, AppData, Local AppData, LocalLow and temp paths use the
  retained player-data directory. Owner access is checked and repaired for
  locally owned data; linked add-on targets remain untouched.
- Default SEH output retains warnings/errors without routine exception tracing.
- A missing server certificate returns a failed TLS/network HRESULT instead of
  crashing in GDK networking, including when WinHTTP fails without an error code.
- Metal surfaces are opaque and use asynchronous presentation, including
  profiles without saved pacing. Native fullscreen permits Direct presentation;
  macOS determines the actual presentation mode.
- Existing profiles, accounts, worlds, HiDPI, GPTK 4, optional GPTK 3, Metal 3
  fallback, frame pacing and persistent launch logs remain available.

The launcher supports macOS 15.0+, GPTK 3 gameplay supports 15.4+, and GPTK 4
requires 26.4+. Older supported operating systems still require validation on
those systems. See [mcSoda](mcsoda.md) for the patch audit and probe evidence.

The user confirmed the freeze and crash fixes. Direct presentation verification
is tracked separately from gameplay stability.

## Build 42 fullscreen/memory test ZIP

`artifacts/Blockintosh-Beta-0.6.5-build42.zip` contains the rebuilt
`Blockintosh-Beta.app` and derived `mcsoda-v0.1.2-blockintosh-fs1` engine.
It includes the external-display local-mask correction, bounded pending UI logs,
per-frame temporary-object cleanup and opt-in performance tracing. It preserves
the macOS 15.4 runtime deployment target. This is a local test candidate, not a
published mcSoda release or proof that the reported eight-second pause is fixed.

Replace the previous app with the extracted app; keep only one installed copy.
Player data stays in the existing Application Support directory. The candidate
uses the existing ad-hoc signing process. See `docs/fullscreen-memory-audit.md`
for the tests completed and the live checks still required.

## Build 43 fullscreen controls test ZIP

`artifacts/Blockintosh-Beta-0.6.5-build43.zip` includes native fullscreen
menu/titlebar coordination, accessible exit controls despite Windows maximized
state, deferred borderless-style updates, and reversible menu-bar restoration
for in-game fullscreen settings. It retains build 42's external-monitor mask
and memory safeguards. Engine: `mcsoda-v0.1.2-blockintosh-fs2` (local derived
candidate, not a published upstream release). Live Minecraft verification remains
pending; see `docs/fullscreen-memory-audit.md` for evidence and limits.

## Build 44 native game Dock icons

`artifacts/Blockintosh-Beta-0.6.5-build44.zip` preserves the rounded Icon Composer
icons for both Minecraft Bedrock and Preview rather than replacing them with
Windows square icons. It retains all build 43 fixes. Replace the app and restart
the game for the Dock icon to refresh. See `docs/native-game-icon.md`.


## Build 45 mouse-input test candidate

`artifacts/Blockintosh-Beta-0.6.5-build45.zip` uses the derived fs4 runtime.
Patch 0012 prevents button and wheel events from generating spurious raw
movement from clipped/warped cursor positions. Both architecture probes pass
10,217 checks; the original control fails 10,078. The prior fullscreen, icon
and memory changes are retained. Actual Minecraft rapid-click jitter and the
reported pointer/menu alignment issue require tester verification. See
`docs/mouse-input-audit.md`. No branch push or public release has been made.
