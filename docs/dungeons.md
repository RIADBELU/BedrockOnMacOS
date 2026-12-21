# Minecraft Dungeons and Minecraft Dungeons II

Both games run from the player's own installation, chosen with **LOCATE** on the game's Play tab, on the same Blockintosh
Wine runtimes and renderers as Bedrock (`scripts/launcher_dungeons.py`). Blockintosh never changes that folder. Each
launch runs from a mirror of it in Blockintosh's data folder (`dungeons/mirror/<game>`), made of links to the game's
files. Only these are swapped in, beside the executable:

- WineGDK's `xgameruntime.dll`, for GDK builds. Windows' DLL search would otherwise load the copy in the game's folder first.
- VKD3D-Proton's `d3d12`, `d3d12core` and `dxgi` on FEX.

Unreal starts from `Dungeons.exe`, a small bootstrap. Blockintosh runs the game itself:
`Dungeons/Binaries/Win64/Dungeons-Win64-Shipping.exe`.

| | Minecraft Dungeons | Minecraft Dungeons II |
|---|---|---|
| Engine | Unreal Engine 4, D3D11 | Unreal Engine 5.6, D3D12 (Agility SDK) |
| Rosetta | GPTK 4, GPTK 3, Mullion | GPTK 4, GPTK 3, Mullion |
| FEX | Mullion (D3D11 left on) | VKD3D-Proton or Mullion |
| Steam build | Steamworks, packed executable (`.boot`), no GDK | GDK (`MicrosoftGame.config`, `Microsoft.MinecraftDungeons2`, title `6B9DE498`) plus Steamworks |

Prefixes live in `dungeons/prefixes/<lane>/<game>/<profile>`. Xbox sign-out scrubs them like the others.

## Status (0.7.0 b84, November 2026)

- **Dungeons II (Steam, GDK).** WineGDK lacked three runtime classes Unreal's GDK layer asks for at startup.
  `patches/gdk/0008` adds them:
  - XError `{8ca467f7}`, the one the game quit after;
  - XGameProtocol `{95fd18d2}`/`{026b010c}`;
  - XPersistentLocalStorage `{f4faf4d4}`/`{d29411df}`/`{41a4e10c}`, a real folder in the prefix.

  Their layouts follow Dungeons2_linux_fix (multision). With them, the game signs in with the profile's Xbox account
  (XUserAdd succeeds) and creates its window and renderer. `{0651aae2-4012-4077-bf84-8b9097090e2c}` is XGameInvite's
  class: the game asks for it after XGameRuntimeIsFeatureAvailable says invites are there, so `patches/gdk/0009`
  reports XGameInvite as unavailable, as Dungeons2_linux_fix does.

  **Launching.** Two runtime behaviours stopped it, fixed behind switches only the Dungeons II launch sets, so
  Minecraft's runtime behaves exactly as before:
  - `patches/gdk/0010` (`WINEGDK_TITLE_APARTMENT=keep`): WineGDK joined the calling thread (Unreal's main thread) to
    COM's multithreaded apartment. Unreal's text input (`CLSID_TF_InputProcessorProfiles`) then failed to marshal,
    and the game shut down. A runtime-owned thread now holds that apartment for the process instead.
  - `patches/gdk/0011` (`WINEGDK_QUEUE_EVENTS=1`):
    - the signed-in user is announced on the title's task queue after it registers for user changes;
    - the connectivity hint is delivered on that queue;
    - `XUserAddByIdWithUiAsync` returns the signed-in account when its Xbox ID matches the one the game's PlayFab link
      names, and refuses another (error 0020 while it was a stub).

  The game then requests Xbox tokens for its PlayFab title (`b980a380.minecraft.playfabapi.com`) and Xbox Live,
  signs in with the profile's account and reaches its menu (tested on Rosetta with GPTK 4, November 2026).
  mcd2-crossover (Wanzho, MIT) documents errors seen further on under CrossOver: PlayFab request bodies (0063/0064,
  fixed there in an `XCurl.dll` shim) and 0060.

  The launch folder leaves the game's own `xgameruntime.dll` out, so only the prefix's WineGDK copy loads. The Gaming
  Runtime library also loads it from system32 by full path, and a copy beside the game had made two runtimes. PlayFab
  signs in with the Steam session (Dungeons2_linux_fix notes it), so the Steam client runs for this edition. Steam
  connects in the prefix, but the game hasn't loaded its Steam API before it stops.
  WineGDK's XUser signs in with Minecraft for Windows' MSA client ID (`0000000048183522`); Dungeons II's own is
  `00000000497C1B94`.
- **Steam editions.** The launch runs the installation's own Steam client in the game's prefix first, waits for it to
  sign in, and gives the game its app ID (`SteamAppId`, as Steam and Proton set it). The game attaches to that client
  instead of relaunching through Steam, outside Blockintosh's runtime. Steam is found by going up from the game: its
  Steam library's folder, else the Steam in the Wine prefix (bottle) the library is in. If it isn't found, PLAY asks
  for the Steam folder (LOCATE STEAM). The app ID comes from the library's `appmanifest_*.acf`, else one of that Steam's
  libraries, else the game's own (Dungeons 1672970, Dungeons II 1912410). Steam keeps its sign-in in Blockintosh's
  prefix for the game; Blockintosh never handles it. Steam closes when the game does.
- **Blockintosh's own Steam.** Each game's **Manage installation** tab (`GameInstallation.swift`) shows where the
  game is installed, with Locate, Change folder, Download and Uninstall, and a Steam panel. When no Steam was found for
  the game, **Set Up Steam** installs one (`scripts/launcher_steam.py`):
  - It downloads Valve's `SteamSetup.exe` over HTTPS from `steamstatic.com` only, and runs it silently (`/S`) in one
    prefix, `steam/prefix` in Blockintosh's data folder.
  - **Start Steam** shows the client (the button is **Stop Steam** while it runs, also when Play started it). The player signs in and installs the game there; Blockintosh never handles that
    sign-in. A game Steam has finished installing (`StateFlags` 4 in its `appmanifest`) is taken up without Locate
    (`adopt_steam_games`). One the player then removes from Blockintosh isn't taken up again until they locate it.
  - A game from that library has `ownSteam` set and **runs in Steam's prefix**, not in a prefix of its own, so the
    launch uses the sign-in made there. Two such games can't run at once; the second launch says so.
  - **One prefix, both runtimes.** It is made on the runtime selected at setup. When the other is selected, the next
    start (Open Steam, or Play) updates it in place: every Wine session in it is stopped, `system.reg`, `user.reg` and
    `userdef.reg` are copied to `.blockintosh-steam-registry/<lane>`, and the selected runtime's `wineboot -u -r`
    rewrites Wine's files (`-r` keeps Steam's Run key from starting it). Steam, its sign-in and its games are untouched.
    Stamps: `.blockintosh-steam-runtime` (the runtime's record) and `.blockintosh-steam-lane`.
  - **Uninstall Steam** asks first, then deletes the prefix: Steam, its sign-in files and the games in its own
    library. Blockintosh forgets those games; an installation elsewhere is kept. It refuses a prefix it didn't make.
  - A game's Play page looks for Steam finishing its download every few seconds while Steam is set up and the game
    isn't installed, so DOWNLOAD turns into PLAY by itself. A located folder that is gone is replaced by Steam's copy.
  - Backend commands: `steam-status|setup|open|close|uninstall --game <game> --engine <engine>`.
  - Tested (December 2026, Blockintosh Wine 8.1): setup on Rosetta, Steam's self-update and interface on Rosetta and
    on FEX, and the update Rosetta → FEX → Rosetta. Minecraft Legends installed in it, taken up as PLAY and played on Rosetta. Not tested: Play from it on FEX, Dungeons and
    Dungeons II from it, and Uninstall Steam on a real installation (unit tests only).
- **Dungeons 1 (Steam).** Not GDK. Its executable is protected and checks ownership through the Steam client, which
  the launch starts as above. Its Microsoft sign-in (XAL, in Unreal's CEF browser) returned to Microsoft's
  `oauth20_desktop.srf` page forever: `CredEnumerateW` adds what Wine's macOS Keychain credential listing returns to the
  registry-backed credentials, and the game then started over. CodeWeavers' CrossOver fix makes that listing return 0
  by patching `advapi32.dll` on disk. Blockintosh does the same in memory, in the game only: the launch folder's
  `version.dll` (`native/dungeons_compat`) forwards to Wine's, and when loaded into `Dungeons-Win64-Shipping.exe`
  finds that internal function by CrossOver's pattern (once in Blockintosh Wine 6.0's `advapi32`) and makes it
  return 0. The runtime stays as signed, and Steam and other programs are unaffected. The Microsoft Store and Xbox PC
  (GDK) build goes through WineGDK like Dungeons II, and the same fix applies inside its `Dungeons.exe`.
- **Controllers.** Every launch (Dungeons, Dungeons II and Legends, any edition) sets up Wine's SDL controller bus as
  Bedrock's does (`scripts/launcher_controllers.py`): its environment before `wineboot` starts WineBus, then the
  prefix's WineBus settings (SDL on, controllers mapped, Sony pads through SDL). Without it a controller never became
  an XInput pad in these prefixes: `tests/controller_probe.c`, run in Dungeons II's prefix with the game's
  environment, found none until the bus was set up. Steam wasn't the cause. Wine's crash window is also off in these
  prefixes (`WineDbg\ShowCrashDialog`), so Steam's `steamwebhelper.exe`, which can crash and is restarted by Steam,
  doesn't interrupt the launch.
- **Game hosts.** `MinecraftDungeons{,2}{,FEX}GameHost.app` are built by `scripts/build-game-host.py --dungeons` from
  the compiled icons in `assets/compiled-icon-cache` (`dungeonscontainer`, `dungeons2container`, and `legendscontainer`
  for Legends' hosts). An icon changed in its `.icon` source must be recompiled with Xcode 27's actool
  (`scripts/build-icon-cache.py --icon <name>`, with `DEVELOPER_DIR` pointing at an Xcode 27 that needn't be the selected
  one); without a matching cache entry the build skips that game's hosts and it runs under Blockintosh Wine directly,
  without Game Mode or Cmd+Opt+Q.

## Mods

Each game's page has a **Mods** tab beside Play, laid out like Bedrock's Add-ons tab (`DungeonsModsPage.swift`):
- **Discover**: a catalog with search and sorting.
- **Project page**: Overview and Files, with install actions.
- **Installed**: the installed mods, each with details, its folder in Finder, and **Remove**.
- **Import File**: adds a `.pak`, or a `.zip`, `.7z` or `.rar` that holds one, downloaded by the player.

| | Minecraft Dungeons | Minecraft Dungeons II |
|---|---|---|
| Catalog | CurseForge, game `69271`, Mods class, through Blockintosh's CurseForge proxy | Nexus Mods, `minecraftdungeons2` (game `10391`), public GraphQL API |
| Mod format | UE 4.22 `.pak`, usually in a `.zip`/`.7z`, sometimes with assets (`~mods/skins`) | UE 5.6 IoStore `.pak` + `.utoc` + `.ucas`, in `~mods/<Mod>/` |
| Download | CurseForge's CDN (`forgecdn.net`), unless the author requires their website | Nexus' CDN, Premium in the launcher, everyone else through Mod Manager Download |

**Where mods go.** Blockintosh never changes the game folder:
- Each mod is kept in Blockintosh's data folder, at `dungeons/mods/<game>/<provider>-<project>-<file>`, with a
  `.bom-source.json` receipt. The receipt records the provider, project, file, name, version, the files and their SHA-256.
- At launch, `launcher_dungeons.mirror` makes `Dungeons/Content/Paks/~mods` a real folder in the launch mirror and links
  the mods into it (`launcher_dungeons_mods.link_into_mirror`).
- Folders on the way there that were links to the installation become real folders of links. Nothing is written
  through them.
- Mods the player put in the game's own `~mods` keep loading beside them. A name clash keeps the player's file.
- **Installed** lists those mods too, under "In your game folder" (`game_folder_mods`): one entry per folder, or per
  set of loose paks. They're read-only, with Finder but no Remove. Installing a mod whose pak is already there is
  refused, since the game folder's copy already loads.
- A mod's own folder (Dungeons II's `~mods/<Mod>/`) is linked whole, so files a player adds to it in the library also
  load (Custom Skin Loader's PNGs).

**What gets installed:**
- An archive with a `~mods` folder keeps that layout.
- Otherwise its paks, and files beside them such as `.neorune.json`, go into `~mods`. A Dungeons II mod gets a folder
  named after its own folder in the archive, or after the mod.
- Refused:
  - script loaders and program files: UE4SS, `dwmapi.dll`, Native Loader's `winmm.dll`, `.dll`/`.exe`/`.lua`, `LogicMods`;
  - an incomplete IoStore set;
  - two files with the same name;
  - links, special files and unsafe paths in archives.
- 7z and RAR are read with macOS's `bsdtar` after its listing is checked. The limits are 2 GB per download and 8 GB
  extracted.
- Downloads accept only the provider's HTTPS hosts, including after redirects. CurseForge files are checked against
  their SHA-1/MD5 and length. Images load only from `forgecdn.net` and `staticdelivery.nexusmods.com`, and project
  links open only CurseForge or Nexus Mods.

**Mods made for an earlier version of Dungeons II.** A Blueprint mod calls the game's functions through script imports,
hashes of paths such as `/Script/InventorySystem.InventoryHelperLibrary:GetTotalEffectValue`. When an update removes
one, a mod built before it still imports it, the import resolves to nothing, and Unreal's Blueprint VM calls a null
function (`EX_CallMath`): the game crashes. Game version 1.2.2 removed `MinimapHelpersLibrary` (with `GetDefaultFont`),
`InventoryHelperLibrary`'s `GetTotalEffectValue` and `GetTotalEffectDescription` (now `GetAllTotalEffectsEntries`) and
`SWWorldActor.GetReplicatedSoulStormData`. NeoRune mods built for 1.2.1 call them:
- Item Stats 1.5 and Dungeon Metrics 1.4.1 crashed at the main menu, through NeoRune's shared "mods loaded" mark
  (`GetDefaultFont`), the same way on Windows;
- their tooltips call `GetTotalEffectValue`.

Blueprint Loader 2.8, WASD Controls and the other Blueprint mods import nothing missing. Without mods, and with
Blueprint Loader alone, the game reaches its menu (Rosetta, GPTK 4, December 2026).

`scripts/launcher_iostore.py` reads the game's script objects (`Paks/global.utoc`) and each mod's imports (its
`.utoc`/`.ucas`), read only. Before each launch, `link_into_mirror` leaves out a mod that imports something the game
lacks, from the library or from the game folder's own `~mods` (taken out of the mirror only), and says why. The Installed
list marks it **NEEDS UPDATE** (`problem` in `dungeons-mods-installed`). A container it can't read (compressed, another
layout) counts as fine. Its author has to rebuild it for the current game; NeoRune regenerates its API from the game.

**Install and remove:**
- Both hold the launcher's operation lock and need the game closed. The Dungeons process is found by its mirror path.
- Removing moves the mod to `dungeons/mods/.removed/<uuid>`, with a `removal.json`, for recovery.

Backend commands (`launcher_service.py`):
- `dungeons-mods-search|detail|files|installed --game dungeons|dungeons2`
- `dungeons-mods-install|remove|import`, which hold the lock
- `dungeons-mods-nxm`, which takes the link in `BOM_NXM_URL`
- `nexus-account|validate|forget`

### Minecraft Dungeons: the CurseForge proxy

The proxy's `project/*` and download routes already pass any game's projects through, and Blockintosh checks
`gameId 69271` itself. Only `search` is pinned to Bedrock, so the Dungeons catalog needs a new route,
`GET /dungeons/search`. `tools/curseforge-proxy/cf-proxy.js` is the deployed worker with that route added:
- It looks up Dungeons' Mods class and searches it.
- It returns the same shape as `/search`, plus `gameId: 69271`.
- The CurseForge key stays in the worker.

Blockintosh refuses a catalog without that `gameId`, so before the route is deployed the tab says the update is
waiting, rather than showing Bedrock add-ons.

The worker (`cf-proxy`) was made in the Cloudflare dashboard for Prism, Bedrock add-ons. The new route reuses its
`proxy` and `proxyAndNormalizeSearch` helpers. `proxyAndNormalizeSearch` gains an optional `extra` argument for the
`gameId`, so `/search` answers Prism exactly as before. It finds the Mods class with the worker's own
`CURSEFORGE_API_KEY`, looking it up once per worker instance.

To deploy:
1. In Cloudflare, open Workers & Pages → `cf-proxy` → **Edit code**.
2. Replace the script with `tools/curseforge-proxy/cf-proxy.js`, then **Deploy**.
3. Check `https://cf-proxy.djkiid-mason.workers.dev/dungeons/search?pageSize=2`. It should show `"gameId":69271` and
   Dungeons mods. `/search?type=addons` should be unchanged.

The edited script was checked in JavaScriptCore with CurseForge mocked:
- the Dungeons query and its Mods class;
- the key binding;
- the 10,000-result limit;
- Bedrock's `/search` output unchanged.

### Minecraft Dungeons II: Nexus Mods

The catalog, mod pages (BBCode descriptions as text, requirements such as Blueprint Loader) and file lists come from
`api.nexusmods.com/v2/graphql` without a key. Adult-content mods are filtered out.

Downloads follow Nexus' [API Acceptable Use Policy](https://help.nexusmods.com/article/114-api-acceptable-use-policy):
- **The player's personal API key** is pasted into the Mods tab.
  - `BedrockCredentials` keeps it in Keychain: service `Blockintosh Nexus Mods`, never synchronised.
  - The backend reads it only for a download the player starts.
  - It is sent only in the `apikey` header and never logged or passed as an argument.
  - `nexus-validate` keeps only the account name and Premium status (`dungeons/mods/nexus-account.json`).
- **Premium members** install from the launcher (`download_link.json`).
- **Everyone else** uses **Mod Manager Download**:
  - It opens the file's page on nexusmods.com (`?tab=files&file_id=…&nmm=1`).
  - The site's Mod Manager Download button hands an `nxm://minecraftdungeons2/mods/<id>/files/<file>?key=…&expires=…`
    link to Blockintosh, which registers the `nxm` scheme (`CFBundleURLTypes`).
  - The link's key and expiry get that one file's download link, as Vortex does. There's no download without them.
- Links for other games are refused. Every request sends `Application-Name: Blockintosh` and its version.

**Before a public release:** Nexus requires public apps to be registered, and personal keys are for testing and
personal use. Email support@nexusmods.com with:
- a test build that works with a personal key;
- the app's name, a short description and a logo that shows on dark backgrounds;
- a link to the source.

Ask for an **SSO application slug** as well. Only Nexus staff issue it, and with it players can sign in through
`wss://sso.nexusmods.com` instead of pasting a key. Nexus' newer OAuth route needs a client ID from them too.

Validation (November 2026):
- 20 tests in `tests/test_launcher_dungeons_mods.py`, plus the Dungeons and add-on tests.
- Live checks through the backend:
  - The Nexus catalog, a mod page and its files.
  - After the proxy update was deployed (November 2026), the CurseForge catalog: 58 Dungeons mods, every sort,
    search and paging, The Warden's page and its installable `TheWarden.zip`.
  - Bedrock's add-ons are unchanged.
- `tests/dungeons_mods_probe.swift` renders the tab with a fixture backend into `artifacts/dungeons-mods-preview`.
- Installing from Nexus needs the player's key.

## Achievements and playtime (classic look)

The classic look's Play page for Dungeons, Dungeons II and Legends shows the game's hero over its key art, then
Xbox friends (those playing that game first), achievements and playtime, and the installation's folder at the bottom.
`launcher_service.py dungeons-stats --game <game>` (scripts/launcher_game_stats.py) gives the last two, read-only:

- **Xbox**: the game in the account's title history (titlehub, with its achievement totals); a GDK build's title is
  the one its MicrosoftGame.config names, a Steam build's is found by the game's name. Its three most recent unlocked
  achievements (achievements v2) and its MinutesPlayed statistic (userstats). The account is read as the friends card
  reads it; tokens never appear in the output. Achievement icons load only from Xbox's own hosts.
- **Steam**: the Playtime and LastPlayed Steam keeps for the game's app in `userdata/*/config/localconfig.vdf`
  beside the installation's Steam client (the most recently played local account). Steam's own achievements aren't
  read.

Xbox and Steam count separately, so the Playtime card shows each it has. Either part can be missing (no signed-in
account, never played, a service not answering) without hiding the other.
