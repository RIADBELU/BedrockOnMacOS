# Blockintosh Native (iOS edition): Phase 1 report

Status: research complete, proof of concept not started. 2026-12-01, for 0.7.1.

This covers Phase 1 of the iOS backend handoff: the existing codebase, the four
upstream projects, licensing, and the cleanest way in. Nothing here has been
built or run yet. Every upstream statement below comes from reading source at
the revisions listed, not from running it.

## Summary

1. **Upstream has abandoned Mac Catalyst.** PearRuntime deleted its Catalyst
   layer on 2026-11-22 (`31e82a7`, "retire Mac Catalyst layer") and PearSilicon
   made its own UIKit reimplementation ("PearHost") the only 64-bit launch path
   on 2026-11-21 (`5ba4790`). The Catalyst runtime the handoff describes now
   exists only in history. Whatever we take, we maintain ourselves.
2. **The build that actually ran Minecraft is the Objective-C++ runtime at
   PearRuntime `f25e65e1` (2026-11-13).** The later Rust port (`c1e458db`,
   2026-11-19) was never re-tested on Minecraft and needs nightly Rust. Our
   recommended baseline is `f25e65e1`, trimmed to the modules Minecraft needs.
3. **Minecraft renders with native Metal under the Catalyst runtime.** ANGLE
   routed 92 GL imports but Minecraft never created an EAGL context. ANGLE is
   not needed in our path.
4. **The game must be supplied as an IPA with a decrypted executable.**
   PearSilicon and mcbe-macos both refuse `cryptid != 0`. Neither decrypts.
5. **Acquisition uses ipsw, installed by the player.** Its open-source legacy
   downloader still downloads apps the account already owns (paid included);
   its closed default downloader is documented as free apps only. Decryption
   uses ipsw's closed FairPlay engine. Blockintosh bundles none of it
   (see Acquisition, and `scripts/launcher_ios_acquire.py`).
6. **mcbe-macos has no license.** Its patches must be reimplemented clean-room,
   or its authors asked for a license.
7. **Blockintosh has a ready precedent:** the 0.7.0 Windows 10 Edition (`uwp`)
   edition. An `ios` edition fits the same seams without touching the Wine path.

## Proof of concept result (2026-12-01)

**Minecraft 1.26.62 for iOS runs natively on macOS from Blockintosh**, M6 / macOS
27.2.1, with native Metal, pointer lock, keyboard and mouse. No Wine, Rosetta, FEX
or graphics translation.

| Piece | Where | Notes |
|---|---|---|
| Acquisition | `scripts/launcher_ios_acquire.py` | ipsw (blacktop/tap) download + decrypt; all 7 Mach-O binaries checked for `cryptid` 0 |
| Runtime build | `scripts/ios_native_poc.py build` | PearRuntime `f25e65e1` without `graphics-gl`, plus `native/ios_runtime/*.mm`; 612 KB Catalyst dylib, built in ~3 s |
| Preparation | `scripts/ios_native_poc.py prepare` | `vtool` platform rewrite to Mac Catalyst (keeping each binary's SDK), execute bits restored, Info.plist patched, ad hoc signing inside out |
| Launch | `scripts/ios_native_poc.py launch`, `scripts/launcher_ios.py play` | `DYLD_INSERT_LIBRARIES`, iOSSupport framework paths, own `HOME`/Keychain folder, `PEAR_ALLOW_POINTER_LOCK=1` |
| Launcher GUI | `IOSEdition.swift`, `scripts/launcher_ios.py` | Install a build → iOS (behind Settings → Experimental); both looks share the panel |

Main menu: 60 FPS (vsync), ~393 MB Metal, ~800 MB resident, ~97% CPU at the menu.

### Pink UI textures and solid glyphs: found and worked around

The corruption PearSilicon could not explain reproduces reliably: **open an Ore UI
screen (Play, Realms, Servers), then resize the window or enter or leave full
screen.** Every Ore UI image becomes magenta (Minecraft's missing texture) and every
glyph a solid box. The JSON-UI main menu is unaffected. A fresh data folder never
fixed it; those runs simply never resized.

Ruled out, by switching each off or matching it: PearRuntime's device identity
(fake 6 GB iPhone), its UIScreen size and scale (Mac idiom with exactly matching
sizes still corrupts), the Metal layer shim (idle after start-up), texture
streaming (`gfx_texture_streaming:0`). Metal's validation layer reports no errors.
Switching all of PearRuntime's graphics modules off makes it worse: the game then
renders at Catalyst's raw full-display size and is entirely magenta.

The game recovers whenever it loses and regains active status: it logs
`[Graphics] The graphics context was lost` / `... gained` and rebuilds everything
at the current size. **`native/ios_runtime/BlockintoshResizeRecovery.mm`** does that
once after each live resize and full screen change: it reports the app as inactive,
then background, then active again, with the delegate methods and notifications at
each step. The state override matters: the game ignores the delegate calls and the
notifications while `applicationState` still reads active. Confirmed fixed by hand
on 1.26.62. On by default; `BOM_RESIZE_RECOVERY=0` turns it off.

The fault is in Minecraft's Ore UI (Coherent Gameface, statically linked) resize
path on Catalyst, not in PearRuntime, so this is not a PearRuntime patch. Upstream
also no longer has a Catalyst runtime to patch.

Side effects to watch: each recovery ends and restarts the game's analytics
session and reconnects its signaling websocket, and in a world the game may pause
as it would when the window loses focus.

### Window resizes: the engine is told its new size

On iOS a game's screen only changes size when the device rotates, so Minecraft tells
its engine the size once: `-[minecraftpeViewControllerBase initView]` stores
`nativeWidth`/`nativeHeight` in its platform object and passes `width`/`height` to two
virtual methods of `_minecraftGame` (`IMinecraftGame`, vtable `+0x300` and `+0x310` in
1.26.62: the rendering and UI size). Vibrant Visuals draws through MetalKit and follows
a window resize anyway; every other mode (Fancy) kept rendering and laying its UI out at
the size from launch, boxed in white or stretched in a resized or full screen window.
Its renderer (bgfx, in RenderDragon) is created at that size and never reset: calling
bgfx's `Context::reset` with the new size fixed the frame but not the engine's views.

**`native/ios_runtime/BlockintoshEngineResize.mm`** calls those two methods with the
view controller's `width`/`height` whenever the game's view lays out at a new size (once
per run-loop pass while dragging); the engine then resets bgfx and lays its UI out again.
It finds the methods in `-initView`'s own code (its last two vtable calls, which must be
adjacent slots) rather than hard-coding them, and turns itself off if they aren't found.
Checked on 1.26.62 in Fancy and Vibrant Visuals with drags (growing and shrinking) and
full screen in and out: the drawable matches the window each time (Metal HUD).
`BOM_ENGINE_RESIZE=0` turns it off.

### Frame rate and VSync

Minecraft for iOS runs each frame from its view controller's display link
(`minecraftpeViewControllerImpl -drawFrame`, created through
`-[UIScreen displayLinkWithTarget:selector:]`) and draws through an MTKView fixed at
60 frames a second; its Metal layer always waits for the display, its VSync option
is locked on, and `gfx_vsync:0` is ignored. `native/ios_runtime/BlockintoshFramePacing.mm`:

- with VSync on and no lower limit, asks the game's display link and view for the
  display's real maximum (120 on a 120 Hz Mac);
- with VSync off, or a frame limit below the display's refresh, stops the game's
  display link and calls its frame callback from Blockintosh's own timer, at the limit
  or as fast as the Mac runs it (the Mac ignores a lower rate asked of the game's
  display link, which the game also sets itself); with VSync off the Metal layer also
  stops waiting for the display. The game's own pause and stop of its link still
  decide when nothing runs. The timer is a run-loop timer on the main run loop, not a
  main-queue dispatch timer: an always-due dispatch timer keeps the run loop from
  reaching the point where UIKit lays out and Core Animation commits, so the game
  never followed a window resize with VSync off.

The controls are the existing Settings → Display & performance card's VSync and Frame
limit: for an iOS build they're saved with the iOS edition (`iosVSync`,
`iosFrameLimit`, `launcher_ios.py frame-pacing`) and passed as `BOM_VSYNC` and
`BOM_FRAME_LIMIT`; HiDPI, a Wine option, is hidden there.

Measured at the main menu on a 60 Hz display (drawables acquired per 5 s, PearRuntime's
`PEAR_PERF_TRACE`): VSync on, unlimited: 60 FPS; VSync on, limit 30: 30; VSync off,
limit 90: 90; VSync off, unlimited: 120 to 450 depending on the window's presentation
mode (the GPU needs about 0.25 ms a frame there). Metal's HUD reports "inf" FPS with
VSync off; the drawable count is the reliable figure.

With VSync off the game follows window resizes and full screen in every graphics mode
(BlockintoshEngineResize.mm, above): checked in Fancy and Vibrant Visuals with drags
and a full screen round trip, the drawable matching the window at about 220 to 300 FPS.
The few seconds after leaving full screen run at the display's rate while the game
rebuilds its graphics.

### Other findings

- **Shutdown hangs.** SIGTERM (and `stop`) leaves the game at 0% CPU: a static
  destructor locks a destroyed mutex (`mutex lock failed: Invalid argument`) and
  the game's crash handler loops through `std::terminate`. Needs an exit fix like
  mcbe-macos's `exit` → `_exit` (clean-room). Until then `stop` does not close it.
- **Catalyst iPad scaling.** Catalyst shows an iPad app at 77%: UIKit saw 1330×998
  points for a 1024×768 window, so the game rendered ~30% more pixels than shown and
  macOS scaled them down. The Mac idiom (`UIDeviceFamily` with 6) renders 1:1 but
  changes the game's UI layout; not adopted. Instead
  **`native/ios_runtime/BlockintoshNativeScale.mm`** sets the scene view's
  `fixedSceneToSceneViewScaleFactor` to 1 (and keeps it there: Catalyst sets 0.77 again
  on full screen changes), so the game's screen is the window in Mac points at the
  display's backing scale. Minecraft sizes its UI from the resolution, so the layout
  looks the same. In full screen on a 1920×1080 display: 2494×1403 became 1920×1080,
  presented directly instead of composited, Metal memory 652 MB became 488 MB, GPU time
  7.5 ms became 4.8 ms a frame. Checked windowed, with drags and in full screen, in Fancy
  and Vibrant Visuals. `BOM_NATIVE_SCALE=0` keeps Catalyst's 77%.
- **Title bar.** PearRuntime's WindowChromeShim moves the game's view below the title
  bar, but Catalyst keeps sizing the scene for the whole window (the scene view's
  `sceneSize` and its 41 px top `sceneContentInsets` describe the window, and setting
  them doesn't reach UIKit), so the game drew a title bar taller than its view and its
  bottom edge (©Mojang, the version) was cut off. The launch sets
  `PEAR_KEEP_TITLEBAR_OVERLAP=1`: the game fills the window under the transparent title
  bar, its size matches the window exactly (windowed and full screen), and UIKit reports
  the title bar as a top safe area.
- **Keyboard and mouse.** The game reads them through GameController (`GCKeyboard`,
  `GCMouse`), not UIKit key presses, so every key press also went unhandled back to
  AppKit: a beep each time, and Esc left full screen. Mac Catalyst also doesn't grant the
  game's `prefersPointerLocked` in a window, so the cursor stayed free in play.
  **`native/ios_runtime/BlockintoshInput.mm`** marks key presses in the game's window as
  handled (added to `UIWindow` only; text fields still get theirs), and while the game
  asks for pointer lock and its window is key, hides the cursor, holds it in the middle
  of the window and detaches it from the mouse (the game keeps reading `GCMouse`),
  letting go in menus or when the window loses focus. Checked in a world, windowed and
  in full screen. The game marks its buttons as pointer regions without a pointer style,
  so UIKit's automatic effect snapped the cursor onto them; the module gives its view
  controller `pointerInteraction:styleForRegion:` returning the system pointer.
  `BOM_QUIET_KEYS=0`, `BOM_POINTER_LOCK=0` and `BOM_SYSTEM_POINTER=0` turn the parts off.
- **No mouse-to-touch.** PearRuntime's `PEAR_MOUSE_TOUCH` fallback synthesizes a finger
  when a click's own touch is late; one such finger put the game in touch mode on a
  full screen change, which hides the cursor and asks for the pointer lock on the menus
  (stuck on Play until Cmd+Tab). Catalyst already sends clicks as pointer touches, so the
  launch no longer sets it.
- **File limit.** Games started from the launcher inherit macOS's 256 open files;
  the game used ~125 at the menu. Raise it before launch.
- `os_proc_available_memory` is interposed for the game only; code inside the
  runtime dylib sees the system stub (0).
- Packaging: the app ships PearRuntime. Packaging builds it at the pinned commit
  (`ios_native_poc.py build --output`) into `backend/runtime/pearruntime`, and a
  packaged backend uses that copy; a development copy still builds its own into the
  data folder. See `docs/beta-release.md`.

## Host baseline

| Item | Value |
|---|---|
| Mac | Apple M6, 16 GB |
| macOS | 27.2.1 (26B131), SIP enabled |
| Catalyst support | `/System/iOSSupport` present (UIKit, MetalKit, GameController) |
| Xcode | 27.1 on an external volume (not selected; command-line tools are). Builds pass it with `BOM_XCODE`/`DEVELOPER_DIR` |
| Mach-O tooling | `/usr/bin/vtool` present; no `ldid`, no `insert_dylib` |
| Signing | Developer ID Application identities in the login keychain |
| Go | not installed |

## Upstream revisions

| Project | Revision | Date | Role |
|---|---|---|---|
| PearSilicon | `00e82068d24221a912b389243d9e2b3c87a02e23` (HEAD) | 2026-11-26 | Reference for IPA intake, Mach-O rewrite, signing |
| PearSilicon | `5ba4790^` | 2026-11-21 | Last revision with a Catalyst launch path |
| PearRuntime | `cf52340d77feb775182a9ff5c719954bfe30a53a` (HEAD) | 2026-11-29 | PearHost / Linux runtime; no Catalyst |
| PearRuntime | `1000c00788c15e1cbeb7fc771ba24088e09dd92c` | 2026-11-26 | PearSilicon's submodule pin; 38 commits behind HEAD, no Catalyst |
| PearRuntime | `c1e458db7e446d83479ad6323431f93fa352be14` | 2026-11-19 | Last Catalyst runtime (Rust, untested on Minecraft) |
| PearRuntime | `f25e65e12f839556b0df04884e398695846a276a` | 2026-11-13 | Objective-C++ runtime that ran Minecraft. **Recommended baseline** |
| mcbe-macos | `a4c8e54eef22a3991101e678145b45e209003f2a` (HEAD) | 2026-10-07 | Reference only (no license) |
| blacktop/ipsw | `b7c78d3da084aaab765a526bbda30dc6785eec20` (HEAD), release v3.1.758 | 2026-12-01 | Acquisition research only |

PearRuntime history was squashed on 2026-11-22; `f25e65e1` and `c1e458db` are
still served by GitHub by SHA. The `archive/2026-11-22` tag that PearSilicon's
`THIRD_PARTY_NOTICES` points to does not exist on the remote, so we should
mirror the baseline commit ourselves rather than rely on upstream keeping it.

## License audit

| Component | License | Bundle with AGPL-3.0? | Notes |
|---|---|---|---|
| PearSilicon | MIT ("PearSilicon contributors") | Yes, keep notice | |
| PearRuntime (all revisions above) | MIT ("PearSilicon contributors") | Yes, keep notice | `ARCHITECTURE.md` makes no clean-room claim and compares itself to PlayTools; much of the code is AI-assisted. Even if PlayTools-derived (GPL-3.0), AGPL §13 permits the combination |
| PearRuntime `third_party/angle` | BSD-3-Clause (+ Apache-2.0, Zlib, BSD-2, MIT deps) | Yes | Not needed for Minecraft; exclude |
| PearSilicon legacy 32-bit engine (touchHLE fork) | MPL-2.0 sources, GPL-3.0+ binary (OpenAL Soft) | n/a | Excluded |
| PearSilicon legacy JIT (Dynarmic fork) | 0BSD + MIT/BSD/BSL deps | n/a | Excluded |
| mcbe-macos | **None** (all rights reserved) | **No** | Clean-room reimplementation or ask authors (Hashim, Erkam) |
| blacktop/ipsw | MIT for public code; FairPlay engine `libipsw_fp.a` and `pkg/ext` closed and proprietary | **Do not bundle** | See Acquisition |

Excluding ANGLE, the legacy engine and the JIT keeps the iOS backend to MIT
code plus our own. The extracted runtime would carry PearRuntime's MIT notice
in `THIRD_PARTY_NOTICES.md` and `licenses/`.

## Findings by upstream

### PearSilicon (preparation pipeline)

Files under `Sources/PearSilicon/Core/Services/` at HEAD.

- **IPA intake** (`PackageInstaller.swift`, 1530 lines): reads the ZIP central
  directory first and rejects traversal, absolute and ambiguous paths, then
  `unzip -t`, then `ditto -x -k --noacl`. Prepares on a staged APFS clone and
  swaps atomically. This matches the handoff's security requirements and is
  the part worth adapting most closely.
- **Encryption:** `BinaryPatcher.swift:450-455` refuses encrypted images.
- **Platform rewrite** (`BinaryPatcher.swift`, 908 lines, custom, not `vtool`):
  `LC_BUILD_VERSION` platform to Mac Catalyst (6), converts
  `LC_VERSION_MIN_IPHONEOS` in place, thins to arm64, refuses arm64e, repairs
  chained fixups, weak-links unavailable imports. `patchInfoPlist`
  (`PackageInstaller.swift:1144`) sets `CFBundleSupportedPlatforms=[MacOSX]`,
  `LSMinimumSystemVersion`, GameController keys.
- **Injection:** `addLoadDylib` (`BinaryPatcher.swift:758`) adds an absolute
  `LC_LOAD_DYLIB` to the runtime in header padding. An experimental mode uses
  `DYLD_INSERT_LIBRARIES`, which is what the Minecraft probe used.
- **Signing:** ad hoc, inside out, no hardened runtime, empty entitlements.
  Nothing requires disabling SIP, AMFI or library validation.
- **Launch environment** (`AppLauncher.buildEnvironment`): DYLD framework and
  library paths into `/System/iOSSupport`, `HOME`/`CFFIXED_USER_HOME` per game,
  `PEAR_KEYCHAIN_DIR`.
- **Device profile** (`DeviceProfile.swift`, 231 lines): one default,
  iPhone19,2, phone idiom, iOS 27.2.1. No iPad profile exists. The runtime at
  `c1e458db` knows iPhone19,2/19,3/19,7, iPhone15,2 and a generic iPad.

### PearRuntime (Catalyst runtime, historical)

- Hooks via ObjC `method_setImplementation`/`class_addMethod`, dyld
  `__DATA,__interpose`, and a custom import-slot rebinder for GL. Modules start
  from module initialisers and can be toggled with `PEAR_RUNTIME_DISABLE` /
  `PEAR_RUNTIME_ONLY`.
- **Needed for Minecraft:** core/bootstrap, device identity, pointer lock,
  mouse, controller, storage path redirection, credentials and keychain,
  platform services (memory), screen and window chrome, Metal layer,
  performance (App Nap off, QoS, Game Mode).
- **Not needed:** all GL/ANGLE routing, keymapper, virtual gamepad, consent,
  tracking, on-demand resources, cloud, legacy.
- **Pointer lock is off by default.** Minecraft needs
  `PEAR_ALLOW_POINTER_LOCK=1`.
- **Memory:** interposes `os_proc_available_memory` (returns free + inactive +
  speculative + purgeable pages). **Also fakes `hw.memsize` and
  `NSProcessInfo.physicalMemory` as 6 GB and the CPU count as 6** ("A16
  class"). That may cap Minecraft's memory-dependent settings and is the first
  thing to test in the memory investigation (handoff §6).
- **Keychain:** interposes `SecItem*` and `SecKey*` and stores items as
  **unencrypted per-item plists** in `PEAR_KEYCHAIN_DIR`, because ad-hoc apps
  get `-34018` without `keychain-access-groups`. Not acceptable for Xbox
  tokens in a shipped build.
- **No `sched_yield`, thermal or jetsam handling.**
- **No Microsoft or Xbox sign-in testing** anywhere in either repo.

Minecraft evidence (`STATUS.md` lines 805–899, `docs/ANGLE_INTEGRATION.md`
162–224): on 2026-11-13 the Catalyst runtime started Minecraft with native
Metal, pointer capture and correct input, but only in a fresh home directory.
The original install showed pink UI textures, corrupted Mojangles glyphs and,
with device identity off, blurriness. Resource files were byte-identical to
the IPA and nothing failed in the logs. The cause is recorded as still
unknown. Minecraft version for that entry is not stated; other notes cover
1.26.52 and 1.26.60.

### mcbe-macos (Minecraft patches)

A Catalyst dylib (`macfix/macfix.m`, 429 lines) added to `minecraftpe` with
`LC_LOAD_WEAK_DYLIB`, for PlayCover. None of the hooks depends on PlayCover.

| Patch | Mechanism | Port effort |
|---|---|---|
| Yield backoff | Interposes `sched_yield`. Only threads named `Streaming Pool*`; after 16 yields each under 20 µs apart, sleeps 50 µs instead. Off with `MACFIX_YIELD=spin` | ~1 day |
| Pointer-lock throttle | Forwards `setNeedsUpdateOfPrefersPointerLocked` only on change or every 0.5 s | ~1 day |
| 120 Hz / power-aware FPS | Sets `preferredFrameRateRange`; 60 FPS on battery or Low Power Mode | ~1 day |
| `getaddrinfo("Error")` | Returns `EAI_NONAME` at once instead of a 5 s stall (VPN freeze) | <1 day |
| Scroll fix, no-beep | `GCDeviceCursor` handler wrap; ignore unhandled `keyDown:` | <1 day |
| Input repair | Re-runs mouse/keyboard handler setup on connect | 2–3 days, only if reproduced |
| Clean exit | Hooks termination; `exit` to `_exit` | 2–3 days, only if reproduced |

Upstream benchmark (README and PR #4, M3 Pro, macOS 26.5, Minecraft 1.26.50):
game CPU 412% to 211%, streaming threads 260% to 67%, FPS 99.8 to 102.5.
**The PR table also shows p99 frame time rising from 20.8 ms to 25 ms**, which
the README omits. Our implementation must measure frame pacing, not only CPU
(handoff §5). The thread-name match is version-fragile; we should detect the
spinning pattern per thread and keep the name only as a filter.

The mcbe-macos README points users to a third-party IPA site. We must not
link to or rely on it.

### blacktop/ipsw (acquisition)

- `ipsw download ipa` signs in to the Apple Account with its own
  GrandSlam/SAP client and downloads from the App Store. No iOS device or
  jailbreak.
- `ipsw macho export-auth` uses `sudo` to copy this Mac's App Store FairPlay
  authorization to `~/.config/ipsw/fairplay/authorization.fpauth`. It needs
  an interactive terminal.
- `--decrypt` / `ipsw macho decrypt-ipa` decrypt with a closed engine that
  reimplements FairPlay outside Apple's code (it runs on Linux too).
- Docs say downloads work for **free apps only**. The open legacy downloader
  (`internal/download/appstore.go:1243`) refuses to buy paid apps but appears
  to download already-owned ones (`volumeStoreDownloadProduct` has no price
  check). Unverified.
- Only the `blacktop/tap` binary includes the feature. Homebrew core's
  `ipsw` (3.1.757) and source builds do not.

## Acquisition

Decision (2026-12-01): continue with ipsw for the player's own copy. Blockintosh
does not ship ipsw, an IPA or any credential; the player installs ipsw and
signs in themselves.

**Result (2026-12-01, M6, macOS 27.2.1, ipsw 3.1.758 from blacktop/tap):**
`launcher_ios_acquire.py acquire` downloaded Minecraft **1.26.62** (build
1.26.62.01, 874 MiB IPA, 14,257 files) and decrypted it non-interactively in
about one minute. All 7 Mach-O binaries (the executable, `xsapi-c`,
`MinecraftSwift`, `PlayFabMultiplayerFramework_iOS`, `Xal`, `HttpClient`,
`libswift_Concurrency.dylib`) are arm64, platform iOS, `cryptid` 0. The
executable's minimum iOS is 14.0. Kept at
`DATA/ios/ipas/1.26.62/Minecraft.ipa`, SHA-256
`19fca0f150698e1d74f4822cf301a54242f77f1d94b6f2c7a24f6d366fc26025`.

Setup findings:

- **`ipsw macho export-auth` fails with "authorization export helper failed"
  until this Mac has downloaded something from the App Store.** The helper
  hides its own error; run directly
  (`sudo ipsw --config-quiet macho _export-auth-helper | wc -c`) it reports
  `offline operation could not read or write its files`, because
  `/private/var/db/fpsd/SC Info/` is empty until a first App Store download
  writes `SC Info.sidb`. Signing in alone does not. macOS 27.2.1 uses the
  same layout (`fpsd/adi/adi.pb`, `fpsd/SC Info/SC Info.sidb`) ipsw expects;
  no compatibility layer is needed.
- **The default (FairPlay) downloader downloads owned paid apps**, despite
  its "free apps only" documentation. `--store-front` did not select the
  legacy downloader in 3.1.758; the default one ran ("Registering with
  Apple") and fetched Minecraft. The analysis below of the legacy
  downloader still holds as a fallback.

**Owned paid apps.** Nothing was removed from ipsw. When ipsw 3.1.752 made its
closed FairPlay downloader the default (`1a8c424`), the open-source legacy
downloader stayed in the release binary, selected by any legacy flag
(`--store-front`, `--sms`, `--password`, ...). Its download request
(`internal/download/appstore.go`, `downloadWithAuthRetry`) has no price check.
It calls `Purchase` only when Apple answers "license not found" (failure type
9610), and `Purchase` refuses paid apps (`:1243`). So it downloads a paid app
the account owns and never buys one.

**Flow** (`scripts/launcher_ios_acquire.py`):

| Step | Who | Command |
|---|---|---|
| Install ipsw from blacktop/tap (only build with the FairPlay engine; Homebrew asks to trust the tap) | Player, once | `brew trust --formula blacktop/tap/ipsw`, `brew install blacktop/tap/ipsw` |
| Sign in to the Mac App Store with the owning Apple Account and download any app once, so `SC Info.sidb` exists | Player, once | App Store |
| Export this Mac's App Store authorization (asks for the admin password) | Player, once, in Terminal | `ipsw macho export-auth` |
| Sign in for downloads (Apple Account password and 2FA code, saved by ipsw in its Keychain item) | Player, once, in Terminal | `ipsw download ipa --store-front US --output ~/Downloads com.mojang.minecraftpe` |
| Download, decrypt, check, keep | Blockintosh | `launcher_ios_acquire.py acquire [--store-front GB]` |

`acquire` runs ipsw with no terminal (stdin closed, own session), so a needed
sign-in fails at once with the Terminal command instead of hanging. ipsw's
output is redacted (Apple Account addresses, named secrets) before it is shown
or logged. The decrypted IPA must pass the same checks as an import: no
traversal, absolute, duplicate or escaping-link paths, size limits, one app,
bundle ID `com.mojang.minecraftpe`, a plain arm64 iOS executable, every
arm64 framework and library with `cryptid` 0, and the same version as the
download. It is then published
atomically to `DATA/ios/ipas/<version>/Minecraft.ipa` with a receipt (SHA-256,
version, ipsw version and tap, store front). `import` keeps an already
decrypted IPA the player has, with the same checks.

Caveats to keep in view:

- The decryption is FairPlay circumvention by a closed engine; ownership is
  not by itself an exception under US DMCA §1201. ipsw's docs restrict it to
  research and say not to use it to obtain paid apps. Keeping it a
  player-installed tool, not bundled, and never fetching or sharing IPAs, is
  the line this design holds. A legal opinion before a public release is
  still advisable.
- Three `decrypt-ipa` bugs were open upstream on 2026-12-01 (#1428, #1432,
  #1433). Minecraft 1.26.62 was not affected, but a future version could be;
  the engine is closed, so fixes come from ipsw.
- ipsw warns that Apple may lock accounts that download in bulk. Blockintosh
  downloads one app, on request.

## Integration approach in Blockintosh

No profile stores a game kind today. The kind lives in a build's `edition`
(`release`, `preview`, `uwp`) or in the sidebar `LauncherGame` slot. The iOS
edition should follow the **`uwp` edition pattern**: it is Minecraft Bedrock,
so it belongs on the Bedrock page with builds, worlds and settings, while
having its own launch path.

| Layer | Change | Precedent |
|---|---|---|
| Backend module | New `scripts/launcher_ios.py`: `EDITION = "ios"`, marker file, `record()`, `installed()`, `import_ipa()`, `prepare()`, `play()`, `stop()` | `scripts/launcher_uwp.py` |
| Service | Branch in `game_record` and `installed_games`, `ios-import` subcommand, `ios` play branch before the Wine path, status keys | `scripts/launcher_service.py:98,121,1163` |
| Storage | `DATA/ios/builds/<version>`, `DATA/ios/homes/<profile>` (game data, redirected `HOME`), `DATA/ios/keychain/<profile>`, `DATA/ios/runtime/<revision>`. Nothing shared with Windows data | `DATA/uwp/prefixes/<profile>` |
| Runtime | `native/ios_runtime/` (trimmed `f25e65e1` modules plus our Minecraft module), built as a Catalyst dylib, pinned in `sources.lock.json` | `native/` helpers, `sources.lock.json` |
| Preparation | Swift helper adapted from PearSilicon's intake and `BinaryPatcher` (~1.1k lines) | `BlockintoshFilePicker`, `BedrockCredentials` targets |
| Swift UI | `edition == "ios"` checks alongside the existing `uwp` ones; edition choice next to WIN 10 | `LauncherPages.swift:32-50`, `RuntimeSettingsView.swift:13` |
| Gating | Hide Enhancements (LeviLamina, BetterRTX, DLL injection), GPTK/FEX/Rosetta and renderer panes for `ios` builds. The Enhancements tab is not gated in Swift today (`ModsPage.swift:187-195`) and needs it | `uwpSelected`, `dungeonsSelected` |
| Process tracking | Running/stop detection is `pgrep Minecraft.Windows.exe` plus wineserver (`launcher_service.py:87`, `launcher_game_session.py:71`); add a pid-file based check for the iOS app | |
| Signing | New `entitlements_for` rule in `scripts/sign_release_app.py` | Game host rules |
| Logs | Reuse `launcher_process.run_streamed` and `launcher_diagnostics.new_launch` with `backend: ios` | |

### Signing

PearSilicon signs ad hoc without hardened runtime so DYLD variables and
unsigned dylibs load. Blockintosh signs with Developer ID and hardened
runtime. For our path:

- Load the runtime with an `LC_LOAD_DYLIB` command (not
  `DYLD_INSERT_LIBRARIES`), and sign the game, its frameworks and our runtime
  with the same Team ID. Library validation then passes without
  `disable-library-validation`.
- The prepared game is signed locally on the user's Mac, which needs either
  ad hoc signing (as PearSilicon does) or shipping a signing step that does
  not need our private key. Developer ID signing on user machines is not
  possible, so **ad hoc, non-hardened signing of the prepared game is the
  realistic shipping model**, with our runtime dylib pre-signed. Verify that
  an ad hoc main executable can load a Developer ID dylib, and whether
  `com.apple.security.cs.disable-library-validation` is needed.
- `keychain-access-groups` is restricted and needs a provisioning profile,
  which an ad hoc app cannot have. Xbox tokens therefore need our own
  encrypted store (for example, keyed by a Keychain item owned by the signed
  launcher) instead of PearRuntime's plaintext plists.

## Proof of concept plan

Goal: Minecraft (current iOS release) reaches a world from a Blockintosh
debug build, native Metal, keyboard and mouse, pointer lock.

1. Mirror PearRuntime `f25e65e1` to our org, build its runtime unmodified as
   a Catalyst dylib with Xcode 27.1, and confirm it builds on macOS 27.2.
2. Standalone script (not yet in the launcher): validate the IPA, refuse if
   encrypted, rewrite to Catalyst, add the runtime load command, sign ad hoc,
   launch with a fresh `HOME` and `PEAR_ALLOW_POINTER_LOCK=1`, keymapper and
   virtual gamepad off. Record a baseline compatibility report.
3. Trim the runtime to the Minecraft module list above; confirm parity.
4. Add `launcher_ios.py`, the `ios-import` flow and `play`; produce a debug
   build.
5. Then Phase 3: clean-room yield backoff behind a setting, memory
   investigation (start with the 6 GB `hw.memsize` spoof), rendering
   corruption with a persistent home.

Step 2 is unblocked: a decrypted Minecraft 1.26.62 is kept in
`DATA/ios/ipas/1.26.62/`. Local IPAs are not used.

The iOS path uses no Wine, Rosetta, FEX or graphics translation: Minecraft
for iOS is native arm64 and Metal. Everything else it needs comes from what
Blockintosh already has (signing, pinned sources, logging, paths, the game
host's Dock and Game Mode handling) rather than PearSilicon's equivalents.

## Risks

1. We own a Catalyst runtime upstream no longer maintains.
2. Rendering corruption with a non-fresh data home is unexplained.
3. Microsoft/Xbox sign-in is completely untested under any Pear runtime.
4. PearRuntime's provenance is uncertain (no clean-room claim, heavy AI
   assistance). Review what we import.
5. Acquisition depends on ipsw's closed FairPlay engine and on Apple
   continuing to serve owned apps to its legacy download endpoint.
6. Ad hoc signing of the prepared game, library validation and Keychain
   access need confirming early, because they constrain the whole design.
