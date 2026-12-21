# Xbox achievements: status and plan

Updated 2026-11-27. Follows the Blockintosh achievements handoff (Avery Felts, 2026-11-27).
Ground rules from it still apply: no forged unlocks, only events the game itself writes,
real Microsoft sign-in only, tokens never logged, and cheats/add-ons keep achievements off.

## Step 0 findings

- **Runtime:** the Windows GDK build (1.26.60.5) under Blockintosh Wine, with WineGDK's
  `xgameruntime.dll` built by `scripts/build-gdk.py`.
- **Achievements are event based.** Minecraft predates title-managed achievements, which the
  GDK docs say titles that shipped event-based can't switch to. BedrockOnLinux saw
  `achievements.xboxlive.com` refuse a client-side update (HTTP 400, code 49). So the only
  legitimate path is the game's own `XGameEventWrite` calls, graded by Xbox Live.
- **The call never arrived anywhere.** Launch logs from this Mac show the game asking
  `QueryApiImpl` for `{bbfbdcc7-bfe7-409b-a5ca-edf054960b4d}` (XGameEvent), and the shim
  answering "unsupported" (12 times across saved logs). XSAPI then drops every event.
- **Title binding.** `MicrosoftGame.Config`: TitleId `35760C07` (896928775), MSAAppId
  `0000000040159362`, SCID `4fc10100-5f7a-4470-899b-280835760c07`. Blockintosh signs in with
  `0000000048183522` (the Android client), so the game's Xbox tokens are Android-title tokens.
  BedrockOnLinux's patch 0003 (already in our build) uses a user-only token for the
  achievements *read* path so the in-game list loads. The initial hypothesis was that event
  uploads needed Windows-title tokens; the independent ticket path below handles that without
  changing the game's normal sign-in.

## Done

- `patches/gdk/0006-xgameevent-record-title-events.patch`: serves the XGameEvent class
  (slot 3 = `XGameEventWrite(user, scid, playSessionId, name, dimensionsJson, measurementsJson)`,
  layout per BedrockOnLinux patch 0017, MIT). When `BOM_GAME_EVENT_LOG` names a file, each
  call is appended as one JSON line with the title's property bags kept as its exact strings.
  It never uploads. Without the variable, writes are accepted and dropped.
- `scripts/launcher_game_events.py`: opt-in recording (`BOM_GAME_EVENTS=record`), online
  sessions only, one private file per session under `accounts/<id>/game-events/`
  (0700 folder, 0600 files, last 5 sessions kept). The launch log gets event names and counts,
  never their contents. Wired into `launcher_service.py` play launches.
- Tests: `tests/test_launcher_game_events.py`.

## First in-game capture (2026-11-27)

Main account, online, Rosetta/GPTK 4, 1.26.60.5, b83 app copy with only `xgameruntime.dll` and the
recorder swapped in. `XGameEventWrite` fires: 4 events (`PlayerTravelled` x3, `AwardAchievement` x1).

- Every event carries the **Windows title's** SCID (`…280835760c07`) and the player's real XUID.
- `AwardAchievement` names the achievement itself: `AchievementID` (40 here), with `Cheevos: 1`
  (achievements enabled for the world) and `AchievementCount` in measurements. Gameplay events
  (`PlayerTravelled`) carry ~25 context dimensions (build, platform, biome, difficulty, PlayFab id)
  and their own measurements.
- Events arrive in batches (the second session wrote at 22:08:52 and 22:10:00), not one by one;
  an uploader has to read the file during play and once more after the game exits.
- The player already had the basic achievements, so this does not show a new unlock; nothing was
  uploaded.

## Windows-title sign-in prototype (2026-11-27)

The game is the Windows title, so its tokens should say so. `native/BlockintoshCore/xbox_title.rs`
adds an engine command, `xbox-title`, which runs Xodus's `do_sisu` (until now only used by an ignored
test). It takes the Store device's ticket and a silent user ticket for MSA app `0000000040159362`
from the Live token broker, as Windows' WAM does, then SISU as a Win32 device, then one XSTS token
per relying party. It also exports the device proof key so the runtime signs with the key the
tokens are bound to. `launcher_auth.windows_title_preauth` swaps those into WineGDK's `device.json`
(device id/key, device, user, Xbox Live, PlayFab, multiplayer, Realms, licensing, achievements),
keeps the Microsoft account fields, and refuses on an XUID mismatch or any refused token.

**Default in 0.7.0** with unified sign-in (`BOM_XBOX_TITLE=android` keeps the old title):
- If Microsoft refuses Windows-title tokens at launch, that launch plays on the whole previous
  (Android-title) set, says so in the launch log, and is never marked Windows-title; nothing is
  mixed. Achievement tickets are minted separately for the selected Xbox account and do not
  depend on this game-token fallback.
- `patches/gdk/0007-windows-title-session.patch`: a Windows-title session never mints Android-title
  SISU tokens inside Wine. When a cached token runs out it rereads the pre-auth file; an unknown
  relying party gets the title-less user token, as before.
- `launcher_auth.WindowsTitleRenewal`: renews the session's tokens in the pre-auth file every
  30 minutes while the game runs (multiplayer tokens last about 4 hours).

Not yet covered: FEX, a session longer than one renewal, account switching mid-session.

Live results, main account:
- Microsoft issued a title token with `tid 896928775`, a Win32 device token, and XSTS for all seven
  relying parties asked for, including `http://events.xboxlive.com` and `http://vortex.microsoft.com`.
  Same XUID as the saved account. No Keychain prompt.
- In game (test app, Rosetta): signed in, friends, a featured server and Realms all worked.
- 13 events recorded (`PlayerTravelled` x6, `BlockBroken` x2, `ItemAcquired` x2, `PlayerTeleported`,
  `AwardAchievement` x2, both ID 40). Nothing uploaded.

## Uploader (2026-11-27)

`scripts/launcher_xbox_events.py`, behind **Settings → Experimental → Xbox achievements** (in
Accounts before 0.7.1), per profile, off by default. When opted in, the launch refreshes the selected Xbox account's event
tickets independently from Microsoft Store sign-in. Upload starts only for an online session with
a verified Xbox XUID, and the uploader refuses events for any other XUID. It sends only the game's
own events, exactly as recorded, in order; its position in the file advances only after the
collector answers 200, so nothing accepted is resent, and failures retry later as XSAPI does. It
uploads during play and once more after the game exits. `BOM_XBOX_EVENTS_DRY_RUN=1` builds requests
without sending.

For the separate Store/Xbox sign-in flow, opting in requests event tickets through SISU with the
selected Xbox account's Microsoft access token and the Windows-title AppId. Ticket XUIDs are
validated before caching, and the uploader checks each event batch against the selected account.
This keeps Store-based Windows-title token preparation independent. Live acceptance with different
Store and Xbox identities still needs confirmation.

Format by source:
- XSAPI (Microsoft, MIT; `events_service_xsapi`, `event.cpp`, `event_upload_payload.cpp`):
  `https://vortex.data.microsoft.com/collect/v1`, iKey `P-XBL-T896928775`, event name
  `Microsoft.XboxLive.T896928775.<name>`, `Microsoft.XboxLive.InGame` base data (name, SCID,
  title id, user id, properties, measurements), a device ticket for the vortex endpoint
  (`http://vortex.microsoft.com`) and a user ticket for the events endpoint
  (`http://events.xboxlive.com`). Both are minted from the Xbox account's Microsoft access token
  using SISU's Minecraft for Windows AppId (`0000000040159362`), then checked against the selected
  account's XUID; Store credentials are not used for these tickets.
- 1DS (Microsoft, Apache-2.0; `HttpRequestEncoder.cpp`): device ticket in an AuthXToken header;
  user tickets as `"<id>"="x:XBL3.0 x=<uhs>;<token>"`.
- BedrockOnLinux `bol/gameevents.py` (MIT, reverse-engineered): the CS 2.1 envelope, `X-` header
  prefix, `playerSessionId`, and ticket ids keyed by XUID. Unconfirmed by any Microsoft source;
  isolated in `envelope()`/`headers()` for correction from a Windows capture.

Dry run on a real 13-event session: one 18 KB request; `AwardAchievement` (ID 40) carried as
written.

## First credited achievement (2026-11-27)

Candidate r5, main account, FEX/Mullion, switch on. The session recorded 17 events
(`ItemCrafted` for a hoe among them); the game wrote them all at quit (23:26:07 UTC) and the
uploader sent them right after: 17 accepted, 0 refused. Xbox's achievements service then listed
**"Time to Farm!" (ID 42) as Achieved at 23:26:11 UTC**. The player's previous unlock was from
January 2024. Xbox's own rules granted it from `ItemCrafted`; the game's only `AwardAchievement`
was ID 40 ("Taking Inventory", earned 2020), which it reports every session.

No in-game toast: the game hands events over late (here, at quit), so the unlock lands after the
window closes. Checked read-only with the session's Windows-title `http://xboxlive.com` token.

Still to confirm before calling it done: a second achievement, a world with cheats on (must send
events the game marks `Cheevos: 0` and unlock nothing), a long session, and Rosetta.

## Next, in order

1. **Separate identities:** verify event acceptance and a new achievement with Store and Xbox
   signed into different Microsoft accounts.
2. **Cheats-on world:** confirm the game reports `Cheevos: 0` and Xbox grants nothing.
3. **Long session and Rosetta:** verify ticket expiry handling and the alternate runtime.

Reference only (not used): BedrockOnLinux's uploader posts XSAPI's CLL format to
`vortex.data.microsoft.com/collect/v1` with tickets for `http://vortex.microsoft.com` and
`http://events.xboxlive.com`. Their own issue thread reports the collector accepting events
without crediting achievements before they moved to Windows-title tokens.
