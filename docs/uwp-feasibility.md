# Pre-GDK (UWP) Minecraft Bedrock on Blockintosh: feasibility — 2026-11-28

Can Blockintosh run the Windows 10 Edition builds of Minecraft Bedrock that shipped as UWP packages before the
move to GDK, with real Microsoft sign-in and real Store licences? This spike measured it against Blockintosh Wine
6.0's sources and runtimes. No game package was downloaded or run (see [Prototype](#4-prototype-results)).

## Answer

**Feasible. Recommendation: go, in stages, if aaf2tbz agrees to carry two things in blockintosh-wine** (listed
under [Asks for aaf2tbz](#asks-for-aaf2tbz)). Roughly 13 to 19 engineer-weeks to a supported feature, with a
dev-only "menu on screen" milestone about 3 weeks in, once a package the user owns is available.

| Question | Finding |
|---|---|
| Does wine-uwp apply to Blockintosh Wine 6.0? | **All 135 patches** of `11.22-uwp6` apply to both 6.0 source trees (arm64 and x86_64), in order. One needed a one-line port (0038, an `#include` context line). The patched DLLs **build with 0 errors** for x86_64 (MinGW GCC) and ARM64X (llvm-mingw, aarch64 + arm64ec). |
| Where does it go? | Every wine-uwp change is a PE-side DLL; nothing touches winemac, X11 or Wayland. About 1,100 lines land in core DLLs (ntdll, kernelbase, kernel32, combase, apisetschema, ws2_32) and must go into blockintosh-wine. The rest (twinapi.appcore and the `windows.*` WinRT DLLs) can be built and shipped by Blockintosh as an overlay, like today's WineGDK WinRT DLLs and `compiled-gdk`. |
| Graphics | **No Blockintosh renderer implements `CreateSwapChainForCoreWindow`**: GPTK 3 and GPTK 4 beta 3 D3DMetal, Mullion (Rosetta and FEX), DXVK and VKD3D-Proton all return E_NOTIMPL. **One renderer-independent vtable shim** (CoreWindow → its HWND → the same factory's `CreateSwapChainForHwnd`) made **D3D11 and D3D12 swapchains present on every lane tested**. The one failure, FEX DXVK D3D11, isn't CoreWindow-related: its presenter shader doesn't compile on MoltenVK. |
| Sign-in | wine-uwp's token broker returns a made-up `XBL3.0` token, signature, XUID and gamertag. It has to be replaced, as BedrockNative replaced it, with a broker that asks Blockintosh's engine for real Xbox tokens and request signatures. BedrockNative's Xodus fork is based on **the same Xodus commit BlockintoshCore pins (`64d39eb`)**, so its UWP broker commits port directly. |
| Transport | **Blockintosh Wine 6.0 has no AF_UNIX sockets** (Wine 11.22 lacks them; measured: `socket(AF_UNIX)` returns WSAEAFNOSUPPORT on both runtimes). BedrockNative's bridge depends on its fork's AF_UNIX support in wineserver, ntdll and ws2_32. That is ask 1. |
| Licence | Store licence, receipt and listing come from the engine (BedrockNative/xodus `licensing/store.rs`), passed to `CurrentApp`/`StoreContext`. No licence means the game sees no licence (trial or unlicensed). Nothing is inferred from sign-in. |
| Title identity | The installed GDK package is `Microsoft.MinecraftUWP` with `TitleId 35760C07` (= **896928775**), `MSAAppId 0000000040159362` and `StoreId 9NBLGGH2JHXJ`. BedrockNative uses the same pair for the UWP package. So 896928775 *is* Windows 10 Edition's Xbox title, and the GDK build kept it. What failed in `docs/xbox-invites.md` was asking for it with the **Android** client (`0000000048183522`). The UWP broker must read the title from the package's own `xboxservices.config` and mint tokens with the package's own MSA app ID. |

## Sources examined

| Source | Version | Licence |
|---|---|---|
| [geoffwoollams/wine-uwp](https://github.com/geoffwoollams/wine-uwp) | tag `11.22-uwp6` = `8ffa810` (2026-11-28): 135 Wine patches (not 45), 2 DXVK patches | LGPL-2.1+ (DXVK patches zlib) |
| [BedrockNative/WineGDK](https://github.com/BedrockNative/WineGDK) | `b37732c` (`11.18-17-winrt`), `tools/uwp`, `dlls/windows.security.authentication.onlineid/{webcore,xodus}.c`, `dlls/windows.applicationmodel/store_xodus.c` | Wine files LGPL-2.1+ (SPDX headers) |
| [BedrockNative/xodus](https://github.com/BedrockNative/xodus) | `f78a4a9` (Xodus 0.7.4), forked from xodus-gaming `64d39eb`; UWP commits `c4784f7` (0.7.0), `3f2a363` (0.7.1), `96cae86` | GPL-3.0, like BlockintoshCore |
| Blockintosh Wine 6.0 | `artifacts/bw6/src/wine-6.0` (MetalSharp source `c732a1bc`, Wine 11.22, MetalSharp Wine 10.5) and `wine-x86_64-6.0` (`9a0e1aef`, WineForge 0.6.0.9, Wine 11.22), each with `patches/wine*.patch` applied | |
| Runtimes | `artifacts/runtime/engines/blockintosh-wine-6.0-{arm64,x86_64}` (the v6.0 release apps) | |

The 6.0 base is MetalSharp Wine **10.5** (per blockintosh-wine's `BASES.txt`), not 11.0; both builds are Wine 11.22,
the same Wine as wine-uwp.

## 1. Patch map

### Mechanical result

`tools/uwp-probes/apply-patch-series.sh` applied the series in order to scratch clones of both 6.0 trees (with
Blockintosh's `wine.patch` / `wine-x86_64.patch` already applied):

| | arm64 tree | x86_64 tree |
|---|---|---|
| Clean | 132 | 134 |
| Needed fuzz, applied | 0107, 0114 (`ws2_32/protocol.c` context; MetalSharp's changes nearby) | — |
| Needed a port | 0038 | 0038 |

0038's `kernelbase/loader.c` hunk adds `#include "appmodel.h"` after `kernelbase.h`; MetalSharp added
`#include "launchers.h"` there, so the context doesn't match. Adding the line by hand is the whole port. Before the
port, 0038's failure made 15 later twinapi.appcore patches fail too, all knock-on failures.

The resulting trees then built every DLL the series touches (33 modules) with **0 errors**:

- x86_64: `configure --enable-archs=x86_64 --with-mingw` (MinGW-w64 GCC 16.2, Homebrew bison 3.8), then
  `make dlls/<module>/x86_64-windows/<module>.dll`.
- arm64: `configure --enable-archs=arm64ec,aarch64 --with-mingw=llvm-mingw` (llvm-mingw 20261020), producing ARM64X
  DLLs from aarch64 and arm64ec objects. The 105,600 added lines have no inline assembly or x86-only intrinsics.

Building isn't running: none of these DLLs has been loaded by Minecraft on macOS yet.

### What each patch is for, and what Blockintosh does with it

The target is Minecraft UWP 1.16 to 1.21 (wine-uwp: 1.21.114, 1.19.83 and 1.16.221.1 play offline; 1.0.0.16
fails). These are native C++/CX CoreWindow apps, not XAML apps.

| Group | Patches | Minecraft needs it | Action |
|---|---|---|---|
| UWP host: package identity, CoreApplication/CoreWindow, input, display, lifecycle, dispatcher | 0001, 0004 (host parts), 0009, 0011, 0015, 0021, 0036, 0037, 0038, 0039 (pointer devices, cursor, XHR2 class registration), 0040, 0055, 0057, 0062, 0067, 0079, 0087, 0105, 0109, 0112 | yes | Keep |
| Package services: Package/AppInfo, ApplicationData, StorageFile/Folder, FileIO, resources.pri, ResourceContext/Manager | 0005, 0006, 0065, 0069, 0083, 0084, 0100, 0101, 0102, 0117, 0118, 0122, 0133 | yes | Keep |
| WinRT plumbing: JSON/XML, device enumeration, globalization, crypto, thread pool, DispatcherQueue, ApiInformation, PropertyValue | 0007, 0056, 0058, 0059, 0068, 0076, 0082, 0085, 0103, 0111, 0113, 0134 | yes | Keep |
| Loader and kernel: delay-load hooks, `*FromApp` file functions, CPU sets, per-package class lookup | 0061, 0073, 0080, 0081, 0086 | yes | Keep (core DLLs, see below) |
| Minecraft-specific fixes | 0088–0095 (delay loads, CreateFromIdAsync, InputPane, task priority, CoreTextEditContext, cache folders, Holographic), 0099 (crash when a pad connects), 0114 (LAN broadcast address), 0116 (ConnectionCost: Minecraft disables multiplayer without it) | yes | Keep |
| Real HTTP | 0130 (`Windows.Web.Http.HttpClient` over winhttp) | yes | Keep; it supersedes 0063 |
| Controllers | 0099, 0120, 0126, 0128, 0132 | partly | Keep; 0128 blocks every message *to* the controller (rumble, LEDs), revisit |
| Other games and dialogs | 0010 (GameSaveProvider kept on disk), 0041 (Forza: Game Mode, MemoryManager), 0042 (auto-answer dialogs), 0066, 0070, 0071, 0075, 0078, 0097, 0098 (Mahjong) | some | Keep; they apply cleanly and later patches build on them |
| **Forged sign-in, licence and offline behaviour** | **0003, 0004 (`auth_probe.c`, `xbox_identity.c`, `store.c`), 0008, 0012, 0063, 0064, 0072 (signature), 0074 (add-on licence map), 0077, 0106, 0107, 0108, 0115**, and the offline `MessageWebSocket` in `auth_probe.c` | — | **Replace or drop**: see [section 3](#3-sign-in-licences-and-downloads) |
| Windows.UI.Xaml (milestones 1–5, WinUI groundwork) | 0013, 0014, 0016–0020, 0022–0035, 0043–0054, 0060, 0096, 0104, 0110, 0119, 0121, 0123–0125, 0127, 0129, 0131 | **no** (only pre-1.0 Minecraft, e.g. 0.14, hosts its swapchain in XAML) | Carry in source so the series stays applicable; **don't ship `windows.ui.xaml.dll`** (47,800 of the 84,000 leaf-DLL lines). 0013/0019 are widl fixes the IDL headers need; keep them |
| Asphalt 7 | 0135 | no | Carry, don't depend on |
| dxgi CoreWindow | wine 0002, dxvk 0001–0002 | — | Superseded by the renderer-independent shim (section 2); only Wine's own dxgi and DXVK's would get it, and Blockintosh's main renderers are D3DMetal and Mullion |
| Linux-only | none of the patches; the Linux parts are wine-uwp's scripts (`.desktop` launchers, Docker build, GE-Proton fetch, `xdg-toplevel-icon` via Wine's driver) | — | Not used |

Other things to know:

- **Token logging.** wine-uwp's `create_response` logs the token string in a `FIXME`. That code is replaced anyway,
  and no Blockintosh code may log a token or signature. Blockintosh launches use `WINEDEBUG=-all`, but diagnostic
  channels must not change that rule.
- **Component DLLs.** wine-uwp's releases ship GE-Proton 11-14's `wintypes.dll` and `windows.storage.dll` next to its
  own build (`COMPONENT_DLLS`). Blockintosh already builds WineGDK's versions (`scripts/build-winrt.py`). Which
  version Minecraft UWP needs has to be checked in the first run.
- **Overlay conflicts.** GDK profiles already get WineGDK's `twinapi.appcore`, `wintypes`, `windows.web`,
  `windows.storage` and `windows.ui.core.textinput` (with `patches/winegdk`). wine-uwp's `twinapi.appcore` is a
  different implementation. UWP profiles therefore need their own DLL set, chosen per profile, and GDK profiles stay
  as they are. Porting `patches/winegdk` (macOS file pickers, DataTransferManager) onto the UWP set is part of the work.

### Where each part lives

| Goes into **blockintosh-wine** (aaf2tbz) | Built and shipped by **Blockintosh** (overlay) |
|---|---|
| AF_UNIX sockets (wineserver, ntdll unix side, ws2_32), not in wine-uwp, see section 3 | twinapi.appcore (with the broker client and the dxgi shim) |
| ntdll (0061), kernelbase (0001, 0037, 0038, 0041, 0061, 0073, 0080, 0088), kernel32 spec (0073), apisetschema (0041), combase (0001, 0037, 0081, 0086, 0119), ws2_32 (0114 only; **not 0107**), about 1,100 lines | windows.applicationmodel, windows.storage.applicationdata, windows.web, windows.networking(.connectivity, .hostname), windows.devices.enumeration, windows.globalization, windows.gaming.input, windows.gaming.ui.gamebar, windows.ui, windows.ui.core.textinput, windows.media.devices, windows.media.playback.mediaplayer, windows.graphics, cryptowinrt, threadpoolwinrt, coremessaging, gamingtcui, wintypes, wpnapps, actxprxy |
| widl fixes (0013, 0019) and the series' IDL headers (`include/`, 20,300 lines, build-time only) | msxml3 and msxml6 with a **real** `FreeThreadedXMLHTTP60` (BedrockNative's, replacing 0003) |
| | a new Xbox token broker (`windows.security.authentication.onlineid` in BedrockNative's layout) and Store bridge |

Core DLLs can't be overlaid. On arm64 they are ARM64X system DLLs, and on both builds ntdll and kernelbase have to
match the runtime's unix side. Leaf DLLs can be, with native overrides in the prefix, as the WinRT and GDK DLLs are
today. Blockintosh already runs x86_64 builds of those under FEX on arm64. The same works for the UWP set, and since
the ARM64X build compiles, they can move to native arm64 later.

## 2. Graphics on macOS

A UWP app passes dxgi an `ICoreWindow` instead of an HWND. wine-uwp's twinapi.appcore makes that CoreWindow an
ordinary Win32 window and exposes it through `ICoreWindowInterop::get_WindowHandle`. Its dxgi patch (Wine's and
DXVK's) then calls `CreateSwapChainForHwnd` with that handle.

`tools/uwp-probes/corewindow_probe.c` gives each renderer a stand-in CoreWindow (a Win32 window behind
`ICoreWindowInterop`) and logs every interface the dxgi asks for. It calls `CreateSwapChainForCoreWindow` as the
renderer ships, then again with a shim. The shim patches slot 16 (`CreateSwapChainForCoreWindow`) of the factory's
vtables (`IDXGIFactory2` to `7`) to get the HWND and call slot 15 (`CreateSwapChainForHwnd`) of the same factory.
For each swapchain it clears the back buffer, reads a pixel back through a staging texture and presents 60 frames.
Environments match `scripts/launcher_graphics.py` `runtime_plan()`.

| Lane | Renderer's dxgi | D3D11 as shipped | D3D11 with shim | D3D12 as shipped | D3D12 with shim |
|---|---|---|---|---|---|
| Rosetta, GPTK 3 | Apple D3DMetal 3.0 (closed) | E_NOTIMPL (`Unsupported API: IDXGIFactory2::CreateSwapChainForCoreWindow`) | **ok**: pixel read back, 60 presents | E_NOTIMPL | **ok** |
| Rosetta, GPTK 4 beta 3 (`D3DM_MTL4=0`) | Apple D3DMetal 4.0b3 (closed) | E_NOTIMPL | **ok** | E_NOTIMPL | **ok** |
| Rosetta, Mullion | Mullion `lib/dxmt` | E_NOTIMPL | **ok** | E_NOTIMPL | **ok** |
| Rosetta, Wine builtin (control) | Wine dxgi / wined3d | E_NOTIMPL | **ok** | E_NOTIMPL | **ok** |
| FEX, VKD3D lane (as launched: D3D11 disabled) | DXVK dxgi (`lib/dxvk`) + VKD3D-Proton | — | — | E_NOTIMPL | **ok** |
| FEX, Mullion | Mullion `lib/mullion/aarch64-windows` | E_NOTIMPL | **ok** | E_NOTIMPL | **ok** |
| FEX, DXVK D3D11 (not a launcher lane) | DXVK dxgi + d3d11 | E_NOTIMPL | created and cleared, then **Present fails**: DXVK's built-in presenter shader doesn't compile on MoltenVK (`use of undeclared identifier 's_samplersReduction'`), on the plain HWND path too | — | — |

What this means:

- **One shim covers every renderer, including Apple's closed D3DMetal.** All factories, whether made by
  `CreateDXGIFactory2` or reached through a D3D11 device's adapter, share one vtable per dxgi. Patching it once in
  the process is enough. The natural place is twinapi.appcore, just before it hands the app its CoreWindow
  (`IFrameworkView::SetWindow`). It loads whichever `dxgi.dll` the lane selected, makes a factory, and patches its
  slot-16 entries only if the slot is E_NOTIMPL, so a dxgi that implements CoreWindow swapchains later is left
  alone. Apple's binaries stay unmodified and Apple-signed. The shim only changes a function pointer in the game's
  own process memory.
- The shim should also answer `IDXGISwapChain1::GetCoreWindow`. All five dxgis return E_NOTIMPL or E_FAIL there;
  the probe doesn't know whether Minecraft calls it.
- **Per lane for Minecraft UWP (D3D11 in wine-uwp's tests):** Rosetta: GPTK 3, GPTK 4 and Mullion D3D11 all work.
  FEX: use **Mullion's D3D11**. The FEX lanes disable D3D11 today (`d3d11,d3d10core=d`) so GDK Minecraft takes
  D3D12; a UWP profile has to allow it. DXVK D3D11 on FEX is blocked by the presenter shader bug, which isn't a UWP
  problem. If a later UWP build (RenderDragon, RTX) prefers D3D12, every lane's D3D12 works with the shim.
- **x86_64 6.0 has no `lib/dxvk`.** DXVK stays only under `share/metalsharp/vkd3d/dxvk`, and the launcher offers no
  VKD3D lane on Rosetta, so nothing on Rosetta depends on DXVK.
- The game host (`BOM_GAME_HOST_*` in `wine.patch`) is chosen by environment, not by executable name, so a UWP
  `Minecraft.Windows.exe` would get the native host, fullscreen and raw-mouse paths like the GDK build. That is
  untested with a real CoreWindow.

## 3. Sign-in, licences and downloads

### What Minecraft UWP asks Windows for

From wine-uwp's and BedrockNative's implementations (both written against the real game):

| API | Used for | wine-uwp answers | Blockintosh answers |
|---|---|---|---|
| `WebAuthenticationCoreManager.FindAccountProviderAsync` / `GetTokenSilentlyAsync` / `RequestTokenAsync` with a `WebTokenRequest` (`Target=user.auth.xboxlive.com`, `Policy=MBI_SSL`, `Url`, `HttpMethod`, `RequestHeaders`) | Xbox sign-in, and an `XBL3.0` token **plus request signature** for every Xbox Live call | fixed `XBL3.0 x=<fake XUID>;b2ZmbGluZS10b2tlbg` ("offline-token"), placeholder signature, gamertag from the OS user | real token, signature and claims from the engine (Xbox messages 7/8) |
| response properties `XboxUserId`, `Gamertag`, `ModernGamertag*`, `AgeGroup`, `Privileges`, `Restrictions`, `Sandbox`, `Signature` | profile, privileges | invented | from the XSTS display claims (`xid`, `gtg`, `mgt`, `agg`, `prv`, `usr`, …) |
| `gamingtcui` `CheckGamingPrivilege*` | multiplayer, chat, UGC | every privilege granted (0077) | from the token's `prv` claim |
| `Windows.ApplicationModel.Store.CurrentApp.LicenseInformation` (`IsActive`, `IsTrial`, `ExpirationDate`), `GetAppReceiptAsync`, `AppId`; `StoreContext` | ownership, trial | always licensed, never trial (0008); empty Store ID (0012) | from the engine's Store messages 9/10 (`License`, `AppReceipt`, `Listing`) |
| `IXMLHTTPRequest2` (`FreeThreadedXMLHTTP60`), `Windows.Web.Http`, `MessageWebSocket` | Xbox Live REST, RTA presence and invites, Realms, Marketplace | XHR2 always fails as offline (0003); Xbox Live hosts made unresolvable (0107); WebSockets fail | real: 0130 for `HttpClient`; BedrockNative's XHR2 and WebSocket code for the rest |
| `XboxLiveDeviceAddress` | session/LAN | local stand-in (0039) | keep for LAN; check against online multiplayer sessions before shipping |

### The broker

```
Minecraft (Wine)                          Blockintosh launcher / engine (macOS)
 twinapi.appcore / onlineid broker  ──AF_UNIX──▶  game-session broker (BlockintoshCore, Xodus-derived)
   WebTokenRequest → <XboxTokenRequest>            SISU with the package's MSA app ID and title
   ◀ token, signature, claims (memory only)         → title token, user token, XSTS per relying party
 windows.applicationmodel Store bridge  ─────────▶  licensing/store.rs: content licence, runtime lease, receipt
   ◀ IsActive/IsTrial/receipt, or a failure HRESULT   (fails closed; never manufactures a licence)
```

- **Protocol.** BedrockNative's framing, so its Wine code ports almost verbatim: `"XSDX"`, u16 type, u16 size, an
  XML body. Types 7/8 carry Xbox tokens and 9/10 Store requests (5/6 ownership, 11/12 GDK sessions).
  `<XboxTokenRequest>` carries ClientId, TitleId, PackageFamilyName, RelyingParty, HttpMethod and RequestHeaders. The
  reply carries Token, Signature, Expiry, Xuid, Gamertag, UserHash, AgeGroup, Privileges and the restrictions.
- **Engine side.** Port BedrockNative/xodus `c4784f7`, `3f2a363` and `96cae86` (about 1,600 added lines: the `xml.rs`
  handlers, `auth.rs` broker sessions and signing, `licensing/store.rs`, `models/xgameruntime/xuser.rs`) onto
  BlockintoshCore. They share the `64d39eb` base. BlockintoshCore's own changes (`snapshot.rs` pipes,
  Keychain namespaces, `patches/xodus` 0006–0014) are in other files, so conflicts should be small. The broker runs
  only while a UWP game runs. It reads credentials the way BlockintoshCore already does, over inherited private
  pipes, and the refresh token never goes into the Wine prefix. That is stricter than the GDK path, which writes a
  refresh token into `system.reg` for the session. Short-lived audience tokens and signatures cross the socket
  and live only in the game's memory.
- **Identity.** The broker reads `TitleId` from the package's `xboxservices.config`, the ClientId from the
  `WebTokenRequest`, and the package family name from the package identity (0001). For older builds that leave
  ClientId empty, BedrockNative 0.7.1 maps only `(896928775, Microsoft.MinecraftUWP_8wekyb3d8bbwe)` to the public
  registration `0000000040159362`. That value is the same `MSAAppId` the installed GDK package declares. It grants
  nothing: Xbox still authenticates the user. Blockintosh's launcher signs in as the Android client
  (`0000000048183522`, title `1739947436`) for its own features. The UWP game must instead get tokens minted for its
  own client and title, or Xbox services will treat it as a different title (`docs/xbox-invites.md` saw exactly that
  mismatch).
- **Socket safety.** A per-session socket in a mode-0700 directory, path under 104 bytes (macOS's `sun_path` limit;
  the probe used `$TMPDIR`, 50 bytes). The broker checks the peer's uid (`getpeereid`) and pid (`LOCAL_PEERPID`)
  against the game host it launched, and refuses every relying party that is not an HTTPS/WSS Xbox endpoint from
  title management (BedrockNative already does this). It logs only outcomes and timings, never tokens, signatures,
  response bodies or account IDs.
- **Transport finding.** Blockintosh Wine 6.0 can't create AF_UNIX sockets:
  `tools/uwp-probes/afunix_probe.exe` got WSAEAFNOSUPPORT (10047) on both runtimes, and Wine 11.22's `server/sock.c`
  has no `WS_AF_UNIX`. BedrockNative's fork carries the AF_UNIX patch set (wineserver `sock.c`, ntdll unix
  `socket.c`, ws2_32). Two ways forward:
  1. **aaf2tbz ports AF_UNIX into blockintosh-wine** (preferred: it's the code BedrockNative ships and the Wine
     side ports as-is).
  2. Blockintosh ships its own bridge DLL with a unix library (like Mullion's `winemetal.so` beside `winemetal.dll`,
     found through `WINEDLLPATH_PREPEND`), x86_64-unix for Rosetta and aarch64-unix with an ARM64EC PE side for
     FEX. That avoids wineserver changes but means signing and maintaining a native library per architecture.

### Licences

The Store bridge sends the package family name, market and language, and asks for `License`, `AppReceipt` or
`Listing`. The engine checks package identity, licence type, expiry, policy flags and a fresh runtime lease before
reporting an active licence. A full entitlement beats a trial receipt, and a lease alone never grants ownership
(BedrockNative/xodus 0.7.1 notes). Errors come back as HRESULTs, so the game sees "no licence" and not "licensed".
`CurrentApp`, `StoreContext` and the add-on licence map take their values from that reply. wine-uwp's 0008 and
0012, and the licensed defaults in 0064, 0074 and 0106, go. Purchases, add-on licences and Marketplace checkout stay
unsupported. Minecraft's Marketplace uses its own services, and BedrockNative reports content downloads working.

### Getting old versions the user owns

Two delivery paths. Both run in the engine with the user's own account, **only after asking the user**, and only
after the engine confirms the account's entitlement to `9NBLGGH2JHXJ`.

1. **Microsoft-signed `.appx` from Windows Update (FE3).** This is how existing UWP version launchers fetch old
   builds: by update ID, through `GetExtendedUpdateInfo2`. wine-uwp's README treats Minecraft's packages as plain
   `.appx`, and says only encrypted Store downloads (`.eappx`, `.emsix`) are unusable. Blockintosh sends the
   user's own token, keeps Microsoft's file unmodified, and checks `AppxSignature.p7x` and every block in
   `AppxBlockMap.xml` before setting it up. It needs a list of update IDs per version, which is metadata only and
   could be pinned in `sources.lock.json`-style records.
2. **Encrypted `.eappx`/`.emsix`.** BlockintoshCore already builds with `eappx-rs` (Xodus's `extract-eappx`, local
   files with a key file). The engine would take the content keys from the account's licence (as `xodus license`
   does for MSIXVC) and decrypt into the profile's game folder. Open question: whether the licensing service still
   issues keys for historical UWP package versions.

Nothing is redistributed. Framework packages (`Microsoft.VCLibs.140.00`) come from Microsoft's own copies, as
wine-uwp does, or from the package's own `redist/`.

## 4. Prototype results

Done in this spike (scratch only; no Blockintosh install, prefix or release was touched):

- the wine-uwp series applied to both 6.0 trees and built, as in section 1;
- CoreWindow swapchains on all Rosetta and FEX lanes, as in section 2;
- AF_UNIX from Wine on both runtimes: unsupported, as in section 3.

**Not done in the spike: Minecraft UWP to a rendered menu.** No UWP package was on this Mac, and the game must never
see a forged licence, even in a dev build. The prototype app below fills both gaps: it downloads a build you own and
runs it with no licence reported.

### Prototype app (2026-11-28)

**In 0.7.0** the experiment ships in the app: Settings → Advanced compatibility → **Windows 10 Edition (UWP) builds ·
Experimental**. Release CI packages the DLLs from `assets/compiled-uwp` (`scripts/uwp_cache.py`, checked in PR CI like
`assets/compiled-gdk`). `artifacts/Blockintosh UWP Prototype.app` (`scripts/build-uwp-prototype-app.py`) is a local test
build with the experiment on by default. It is signed with the release Developer ID, has its own bundle identifier and
doesn't update itself, and it uses the player's normal data folder like every other build. The first time any
different build opens that data, the launcher keeps a restorable snapshot (see [transition-backups.md](transition-backups.md)).

**Using it.** Turn the experiment on in Settings (the prototype has it on). In Library, *Install a build* has a third
edition, **WIN 10**. Choose a version from the list (release builds 0.13 to 1.21.51; 1.16.221.1, 1.19.83.1 and 1.20 to
1.21.51 are the interesting ones) and install it. Then select the build for a profile and press Play. Each profile
gets its own Windows 10 Edition prefix (`uwp/prefixes/<profile>` in the data folder), apart from its GDK prefixes. The
first launch prepares it, which takes a few minutes. First test (2026-11-28): a downloaded build launched.

**What happens on install** (`scripts/launcher_uwp.py`):

1. **Ownership first.** Xodus asks Microsoft's licensing service for the profile's Store account's Minecraft for
   Windows licence (`xodus-cli license`, content `7792d9ce-…`). If Microsoft doesn't issue one, the install stops
   before anything is downloaded. The licence's content keys go to a private temporary folder and are deleted at once.
2. **Windows Update.** The build's update ID comes from MCMrARM's mc-w10-versiondb (metadata only). FE3's
   `GetExtendedUpdateInfo2` returns the package URL and its SHA-1 digest over HTTPS, pinned to Microsoft Root
   Certificate Authority 2011 (`assets/uwp`). macOS and Python don't trust that root by default. Release builds
   resolve without a user token, as UWP version launchers have always fetched them.
3. **Checks.** The download must match FE3's digest, be `Microsoft.MinecraftUWP` for x64, and every file must match
   the package's `AppxBlockMap.xml`, block by block. Microsoft's file is not modified. File names are percent-decoded,
   and unsafe names are refused.
4. **Framework.** Microsoft's `Microsoft.VCLibs.140.00` x64 package (14.0.33519.0) is read once from Microsoft's
   winget dependency archive with HTTP range requests, checked against its pinned SHA-256, and its DLLs are put beside
   the game.

**What happens on Play.** Rosetta with D3DMetal (GPTK 3 by default; GPTK 4 beta 3 if the profile chose it). A
per-profile prefix gets the UWP DLLs, which load ahead of Blockintosh Wine's own because they are linked into
D3DMetal's DLL folder for the launch (`$D3DMETAL_RUNTIME_DIR/wine`, which the 6.0 loader searches first), so nothing
in Wine, the app or the prefix is replaced. The DLLs are built by `scripts/build-uwp-overlay.py`: wine-uwp
`11.22-uwp6` without 0107, with the 0038 port, plus `patches/uwp`:

- `0001`: no made-up Xbox sign-in, Store licence or privileges. Token requests end as on Windows with no Xbox
  account (silent: user interaction required; interactive: cancelled), with no token, signature, XUID or gamertag,
  and nothing logs token contents. `CurrentApp`, `StoreContext` and `StoreLicense` report no licence (IsActive and
  IsTrial both false). `CheckGamingPrivilege` grants nothing.
- `0002`: the dxgi CoreWindow shim from section 2, installed just before the game gets its CoreWindow
  (`BOM_UWP_DXGI_SHIM=0` turns it off).

The build checks that every function the 30 DLLs import from a runtime DLL they don't replace exists there.

**Checked without a game** (on the packaged app, both GPTK lanes): our kernel32 and twinapi.appcore load (an export
only our build has; `CurrentApp` activates), `CurrentApp.LicenseInformation` reports no licence, and D3D11 and D3D12
CoreWindow swapchains present 60 frames. The catalogue and FE3 lookups work (128 release builds; 1.19.83.1 resolves
to `tlu.dl.delivery.mp.microsoft.com`). The VCLibs fetch matches its hash. `tests/test_launcher_uwp.py` covers the
ownership gate (refused, or exit 0 without a licence, stops the install before Windows Update is contacted), unsafe
names, block-map tampering and the catalogue filter. The full suite passes on Python 3.13.

**Not checked yet:** a real download and launch. Those need your Store account and a click, and are what the app is
for. Expect these limits:

- **Xbox sign-in comes from the profile's account** through the GDK runtime
  ([uwp-account-bridge.md](uwp-account-bridge.md)); offline profiles stay signed out.
- **A Store licence only when Microsoft issues one now.** At each launch the launcher asks Microsoft's licensing
  service for the profile's Store account's Minecraft for Windows licence (the check the download makes). Only if it
  is issued does the game see an active licence (`BLOCKINTOSH_STORE_LICENCE=verified`, patches/uwp 0009); otherwise
  it sees none, as before. 1.x builds run either way; the 0.x builds (0.13 to 0.16) quit without one.
- **0.x builds are XAML apps.** They need wine-uwp's `windows.ui.xaml` (now in the overlay) and draw into a
  `SwapChainPanel` through a composition swap chain, which patches/uwp 0010 presents on the core window.
- **No Wine Mono or Gecko.** UWP prefixes disable `mscoree` and `mshtml`, as GDK prefixes do, so Wine doesn't prompt
  to install them; Minecraft for Windows 10 is native C++.
- **HTTP is real** (`IXMLHTTPRequest2`, patches/uwp 0004, and `Windows.Web.Http`, wine-uwp 0130), and so are WinRT
  WebSockets (`MessageWebSocket`, patches/uwp 0008).
- **Typing goes to the focused text field** (patches/uwp 0012). wine-uwp's `CoreTextEditContext` never raised its
  events, so typing into the world name, seed and chat fields did nothing. While an edit context has focus, a typed
  character now reaches it as `TextUpdating`, as Windows' text services deliver it, and not as `CharacterReceived`;
  Backspace, Enter and the other control keys stay key events. There is no touch keyboard (`TryShowPrimaryView` is
  false) and the interaction mode is Mouse.
- **The HUD in a window** (patches/uwp 0013). `ApplicationView.VisibleBounds` was the whole screen, so in a window
  smaller than the screen a HUD laid out in it ran off the window (the likely cause of 1.16.200's missing HUD). It is
  now the window's client area, `VisibleBoundsChanged` comes with each resize, and `DiagonalSizeInInches` has a value.
  0012 and 0013 were checked with a test program on Rosetta, not yet with the game.
- **Each lane's DLL set comes from its runtime's own Wine source.** The set replaces system DLLs (`ws2_32`,
  `kernelbase`, `combase`), so `scripts/uwp_cache.py` refuses a set built from another Wine commit than the pinned
  runtime's. Rosetta's set was once left on an earlier Wine: on Blockintosh Wine 8.0 its `ws2_32` failed every
  `sendto` (WSAEFAULT), RakNet's bind test failed, and 0.14.0.1 crashed on the Play screen's first LAN ping.
- **Rosetta with D3DMetal only.** Tested 2026-11-28 with the launcher's five graphics options (0.14.2.1 and 0.16.1.0 for
  45 s each; 1.21.51.1 in the earlier live tests):

  | Option | 1.x | 0.14.2.1 | 0.16.1.0 |
  |---|---|---|---|
  | Rosetta · GPTK 4 (`d3dmetal`) | works | runs | runs (menus ignore the mouse position) |
  | Rosetta · GPTK 3 (`d3dmetal-gptk3`) | works | runs | as above |
  | Rosetta · Mullion (`dxmt`) | fails (DLL search) | works on the linked runtime (0.14.0.1, 2026-11-29) | fails (DLL search) |
  | FEX · Mullion (`fex-mullion`, D3D11 allowed) | — | works (0.14.0.1, 2026-11-29) | — |
  | FEX · VKD3D-Proton | D3D12 only: launches use FEX · Mullion | | |

  Mullion failed fast at start: its DLL search (`WINEDLLPATH_PREPEND`, `DXMT_RUNTIME_DIR`) never puts the UWP DLLs ahead
  of Wine's own, so Wine's `windows.devices.enumeration` and the rest loaded instead. It now runs on a linked copy of
  the x86_64 runtime whose own `x86_64-windows` holds the UWP DLLs (`launcher_uwp.linked_runtime('rosetta')`, the
  same as FEX's below), with its host pointed at that copy's ntdll. Only D3DMetal's slot
  (`$D3DMETAL_RUNTIME_DIR/wine` with the d3dmetal backend active) is searched first. FEX's Wine ships only
  `aarch64-windows` and `i386-windows` builtins, so the x86_64 UWP DLLs can't load there.
- **FEX runs the ARM64X build, with the 6.0 runtime as shipped.** `scripts/build-uwp-overlay.py --arch arm64` builds the same 32 modules from the arm64
  6.0 tree (Wine `4baf68bd` with `wine.patch`) with llvm-mingw 20261020 as ARM64X (aarch64 + arm64ec) into
  `artifacts/uwp-build/aarch64-windows`, import-checked against the runtime (record: `overlay-aarch64.json`). FEX's Wine
  searches its own `lib/wine` before `WINEDLLPATH` and has no searched-first folder like D3DMetal's, so
  `launcher_uwp.fex_runtime()` makes a copy of the arm64 runtime out of links, with the UWP DLLs as its
  `aarch64-windows` builtins. The wine executables, `ntdll.so` and the process loader `aarch64-unix/wine.app` are real
  copies, because Wine resolves its own location through realpath, and `MacOS/`, `Info.plist` and
  `embedded.provisionprofile` too: macOS only honours wine's restricted entitlements (cross-architecture support)
  inside its signed bundle. FEX launches use Mullion with D3D11 allowed (`d3d11,d3d10core=d` dropped), in their own
  prefixes (`uwp/prefixes-fex`). 0.14.0.1 runs signed in to Xbox with the Store licence verified.
- **Its FEX game host.** `MinecraftUWPFEXGameHost.app` ("Minecraft for Windows 10", arm64) is built with the app
  (`build-game-host.py --architecture arm64 --uwp-only`) and pinned to the installed runtime's ntdll like the other
  hosts. A launch sets `BOM_GAME_HOST_NTDLL` to the linked copy's ntdll, which is the same file byte for byte, so
  the pinned digest still holds and Wine there finds the UWP DLLs. The host runs as the game's own process
  (`host <exe>`), not behind `start.exe /exec` as GDK launches on FEX do. Blockintosh Wine 6.0 arm64 starts child
  processes with `posix_spawn` (`spawn_wineloader`), which never routes them into `BOM_GAME_HOST_EXEC`; only the exec
  path (`loader_exec`) did, so a 6.0 GDK launch on FEX also ends up in `wine.app` rather than its host. Like Wine's
  FEX hosts, this one needs the cross-architecture entitlement with Blockintosh Wine's provisioning profile (Wine
  execs hosts with 4K pages). `build-game-host.py` signs it that way when the Mac has a Developer ID identity, and
  release signing (`sign_release_app.py`) does the same with the profile from the bundled arm64 runtime.
- **Renderer settings.** These builds offer only MetalFX spatial upscaling, its sharpening and the Metal HUD, from
  the renderer lane's own preferences that GDK builds also use. GPTK's (`launcher_metalfx`) has the Metal helper
  upscale D3DMetal's frames (Metal 3). Rosetta Mullion's and FEX's (`launcher_fex_metalfx`) have Mullion upscale
  through a per-launch configuration in `uwp/launch/<lane>`. Ray tracing and DLSS stay off on every renderer: GPTK
  isn't offered DXR (`dxr=False`), Mullion's RTX and NVAPI/NGX are disabled, and Runtime settings shows neither.
- **Its own game host.** The game runs in `MinecraftUWPGameHost.app` ("Minecraft for Windows 10"), the native host the
  other editions have (Dock identity, Game Mode), with Blockintosh's overlay and quit shortcuts (Cmd+Opt+Q, D-Pad Up +
  Y). Release builds compile it while the app is assembled (`build-game-host.py --uwp-only`), since the Wine archive
  ships only the GDK hosts; a source checkout without it runs the game under plain `bin/wine`.
- **0.16.1.0 runs, but its menus ignore the mouse position.**
  - **Fixed crash (patches/uwp 0011):** it used to stop a few seconds in with a stack-cookie fail-fast (`c0000409`). RakNet passes `getnameinfo` 65 bytes for a smaller buffer, and macOS's `getnameinfo` fills the whole buffer where Windows writes only the name.
  - **Mouse, still open:** clicks register, keys work, but hover and click positions don't reach its menus. 0.14.2.1's mouse works.
  - **Ruled out:** every input reaches 0.16's handlers, with the right values:
    - pointer moved, pressed and released on the `SwapChainPanel`'s `CoreIndependentInputSource`, and their `CurrentPoint.Position`, read on every event;
    - raw `MouseDevice.MouseMoved` (`WM_INPUT`);
    - `PointerEntered`, once implemented.
  - **Also ruled out:**
    - delivering the input source's events on the thread pumping its dispatcher, as Windows does (0.16 pumps it on its own input thread with `ProcessUntilQuit`);
    - the swapchain (created 1×1, then `ResizeBuffers` to 1920×1080);
    - DPI and scale (96, 100%);
    - the pointer device (Mouse).
  - **What's left:** the game's own handler, a C++/CX delegate at RVA `0x494F90` of `Minecraft.Win10.DX11.exe` 0.16.1.0, and what it does with the position.
- `IDXGISwapChain1::GetCoreWindow` is still unimplemented. Logs: `BOM_UWP_WINEDEBUG` (default `-all,err+all,warn+seh`), kept in the launch's log under `logs/launches`.

**Rebuilding:**

```bash
python3 scripts/build-uwp-overlay.py --work /tmp/uwp-overlay
```

```bash
python3 scripts/uwp_cache.py update
```

```bash
python3 scripts/build-uwp-prototype-app.py --products <swift build products> --identity "Developer ID Application: …" --team TQK8H7V7RP
```

The products come from `xcrun swift build --build-system native -c release` with a full Xcode (`DEVELOPER_DIR`); the
Command Line Tools' macOS 27 SDK lacks SwiftUI's macro plugin.

## 5. Effort

| Work | Owner | Estimate |
|---|---|---|
| AF_UNIX sockets, plus the core-DLL patches above, in blockintosh-wine (both builds), with tests | aaf2tbz | 1.5–2.5 weeks |
| UWP overlay: build script like `build-gdk.py`/`build-winrt.py` from the pinned series, signing, per-profile install, keeping GDK profiles' WinRT set separate | Blockintosh | 1 week |
| dxgi CoreWindow shim and `GetCoreWindow` in twinapi.appcore | Blockintosh | 2–3 days |
| Wine side of sign-in and licence: replace the forged/offline patches, port BedrockNative's broker client, Store bridge, XHR2 and WebSockets/RTA; privileges from claims | Blockintosh | 3–4 weeks (largest risk) |
| Engine side: port the three BedrockNative/xodus commits into BlockintoshCore, game-session broker with peer checks, no-logging review | Blockintosh | 2–3 weeks |
| Package acquisition: entitlement check, FE3 and/or eappx, signature and block-map checks, version picker, data slots per version | Blockintosh | 2–3 weeks |
| Launcher integration: UWP profiles, renderer rules (D3D11 on FEX through Mullion), game host, input, fullscreen | Blockintosh | 1–2 weeks |
| Testing 1.16 / 1.19 / 1.21 across GPTK 3, GPTK 4, Mullion (Rosetta and FEX) | Blockintosh | 1–2 weeks |
| **Total** | | **about 13–19 engineer-weeks**; a dev-only menu is about 3 weeks in |

## 6. Recommendation

**Go, staged, with these gates:**

1. **Gate A (after about 3 weeks): menu.** One owned UWP build (1.19 or 1.21), downloaded with the user's go-ahead,
   reaches its menu on Rosetta/GPTK 3 and FEX/Mullion with the overlay, the core patches and the shim, and the
   fail-closed licence. If it doesn't, stop. Up to this point the cost is mostly the reusable overlay build and
   aaf2tbz's core patches.
2. **Gate B: real sign-in.** The engine broker signs the game in with tokens minted for
   `0000000040159362`/896928775, and an Xbox-signed request (friends or a server list) succeeds. BedrockNative
   reports this working on Linux with the same Xodus base, but Blockintosh's credentials come through a different
   path and need this check.
3. **Gate C: licence and download.** An owned account gets an active licence, an account without it gets
   trial/unlicensed, and an old version downloads with the account and passes signature checks.

No-go signals: aaf2tbz declines the core patches and AF_UNIX (the unix-library bridge is then the fallback, at
about 2 more weeks); Microsoft refuses SISU for that client and title from Blockintosh's device identity; or
historical packages are unobtainable with the user's account.

### Asks for aaf2tbz

1. **AF_UNIX socket support** in blockintosh-wine, both builds: wineserver `server/sock.c`, ntdll
   `unix/socket.c`, ws2_32, from the patch set BedrockNative/WineGDK carries. It lets a Windows-side broker client
   reach the launcher without a native library.
2. **The core-DLL part of wine-uwp `11.22-uwp6`**: ntdll 0061; kernelbase 0001, 0037, 0038 (with the one-line
   `appmodel.h` include port), 0041, 0073, 0080, 0088; kernel32 0073; apisetschema 0041; combase 0001, 0037,
   0081, 0086, 0119; ws2_32 0114; widl 0013 and 0019; and the series' `include/` IDL headers. **Leave out 0107**
   (blocks Xbox Live hosts) and 0002 (dxgi, superseded by the shim). All of these apply cleanly to `wine.patch` /
   `wine-x86_64.patch` trees, and the DLLs build.
3. A release that ships them (7.0 or a 6.x), after build 84. Nothing here touches `release/0.7.0-b84`.

## Open questions

- Does Minecraft UWP call `IDXGISwapChain1::GetCoreWindow` or composition swapchains? This decides the shim's surface.
- Which `wintypes`/`windows.storage` does it need: Wine 11.22's, WineGDK's (already built by Blockintosh), or
  GE-Proton's, as wine-uwp ships?
- Is `XboxLiveDeviceAddress`'s local stand-in acceptable to Xbox multiplayer sessions, or does online play need a
  real one?
- Does the licensing service return content keys for historical UWP versions (the eappx path), and do release FE3
  downloads need the user token?
- Versions before 1.16 (1.0–1.14) are untested by both projects except 0.14 (BedrockNative, XAML host). They are
  out of scope until 1.16+ works.

## Reproducing

All work used scratch copies; nothing here changes a runtime, prefix or release.

- Patch series: clone both `artifacts/bw6/src` trees (`git clone --shared`), apply their uncommitted Blockintosh
  diffs, then `tools/uwp-probes/apply-patch-series.sh <tree> <wine-uwp>/patches/wine <out.tsv>`; port 0038 as
  described and continue from 0039.
- Build: configure as in section 1 into an empty build directory and make `dlls/<module>/<arch>-windows/<module>.dll`
  for the 33 modules the series touches.
- Graphics: build `tools/uwp-probes/corewindow_probe.c` with `x86_64-w64-mingw32-gcc ... -luuid`, then run
  `PROBE_WORK=<dir> tools/uwp-probes/run-corewindow-lanes.sh rosetta-gptk3 rosetta-gptk4 rosetta-mullion
  rosetta-wined3d fex-vkd3d fex-mullion fex-dxvk11`. A small window opens for about a second per run.
- AF_UNIX: build `afunix_probe.c` with `-lws2_32`, run `python3 tools/uwp-probes/broker_stub.py <socket>`, then
  the probe with `BROKER_SOCKET=<socket>` under each runtime's `bin/wine`.
