# Controllers

Controllers work in every Windows game Blockintosh runs: Minecraft Bedrock (GDK), Windows 10 Edition (UWP), Minecraft
Dungeons, Dungeons II and Legends, on Rosetta and FEX, in Store, Game Pass and Steam copies. Wine's controller service
(WineBus) reads pads through the SDL2 bundled in Blockintosh Wine and hands each one to the game as an Xbox controller
(XInput and GameInput). `scripts/launcher_controllers.py` sets this up on every launch, before the game's Wine session
starts, so existing profiles pick it up on their next launch. The iOS edition doesn't use Wine: it reads controllers
through Apple's GameController framework.

Connect or pair the controller before pressing Play. Plugging it in while the game runs works too, but Wine can drop
the first moment of input after a hot plug.

## Which controllers

SDL finds a pad in this order, and the first that takes it wins:

1. **SDL's own drivers (HIDAPI)**, which talk to the controller directly. The bundled SDL has them for Xbox
   controllers, DualShock 3, DualShock 4, DualSense and DualSense Edge, Switch Pro, Joy-Con, the Nintendo Switch
   Online and GameCube controllers, Wii remotes, the Steam Controller and Steam Deck, and Stadia, Amazon Luna and
   NVIDIA SHIELD controllers; a few connections (wired Xbox One and Series pads, for one) go through macOS's HID layer
   instead.
2. **macOS's HID layer (IOKit)** for every other gamepad and joystick. SDL turns such a pad into Xbox controls only
   when it has a mapping for it: SDL's built-in list, then the mappings below.

The bundled SDL 2.32 knows 163 macOS mappings on its own. Blockintosh adds the community
[SDL_GameControllerDB](https://github.com/mdqinc/SDL_GameControllerDB), pinned in `sources.lock.json` and bundled at
`assets/controllers/gamecontrollerdb.txt`, which brings it to 362: 8BitDo, GameSir, PowerA, Hori, Logitech, Razer,
retro USB adapters and many more. A pad with no mapping still reaches Windows, as a plain joystick, but the games only
read Xbox-style controllers.

### Your own mappings

Put SDL mapping lines in `~/Library/Application Support/BedrockOnMacOS/controllers/gamecontrollerdb.txt` (create the
`controllers` folder if it isn't there). They're added after the bundled ones, so a line for the same controller replaces the bundled one.
A line without a `platform:` field counts as a macOS line. Tools such as
[SDL2 Gamepad Tool](https://generalarcade.com/gamepadtool/) write these lines.

On each launch the launcher writes the macOS lines it uses, in order, to `controller-sdl/gamecontrollerdb.txt` in the
data folder, and points SDL at that file with `SDL_GAMECONTROLLERCONFIG_FILE`. A mapping in `SDL_GAMECONTROLLERCONFIG`
still wins over all of them, and a file you set in `SDL_GAMECONTROLLERCONFIG_FILE` yourself is used instead.

### OpenJoystickDriver

[OpenJoystickDriver](https://github.com/OpenJoystickDriver/OpenJoystickDriver) (OJD) makes controllers macOS ignores
show up as a virtual pad: an Xbox Wireless Controller (`SDLCompatible`, its usual choice), a DualShock 4, a DualSense
or a generic HID gamepad. The Xbox, DualShock 4 and DualSense pads go through SDL's own drivers above, as they do in
CrossOver. The generic pad needs a mapping: when OJD's command-line tool is installed (OJD's Settings > Advanced >
Install Command-Line Tool), the launcher adds the lines `ojd virtual export-mapping` prints. Pick the virtual pad in
OJD before pressing Play. OJD isn't bundled, and Blockintosh only reads what its tool prints.

## PlayStation controllers

SDL handles DualShock 4 (both revisions and Sony's wireless adapter), DualSense and DualSense Edge over USB and
Bluetooth, and maps the buttons, sticks, D-pad and analog triggers to Xbox controls. The games may show Xbox labels:
Cross → A, Circle → B, Square → X, Triangle → Y, L1/R1 → LB/RB, L2/R2 → LT/RT, Share/Create → Back, Options → Start.

To pair a DualShock 4, hold **Share + PS** until the light flashes, then connect **Wireless Controller** in macOS's
Bluetooth settings. For a DualSense, hold **Create + PS**. A USB data cable works too.

Wine prefers a Sony pad's raw HID reports over SDL's mapped pad, so the launcher turns raw HID off for the Sony product
IDs, and only when SDL can provide the mapped pad: if the engine has no SDL, or SDL's HIDAPI drivers are turned off
(`SDL_JOYSTICK_HIDAPI=0`), raw HID stays on so the pad still reaches the game. Other devices keep Wine's defaults.

Touchpad gestures, gyro, adaptive triggers, controller audio and PlayStation button artwork aren't supported. Rumble
comes from Wine's SDL support and hasn't been hardware-tested here.

## Nintendo controllers

SDL's Switch driver handles the Switch Pro Controller, Joy-Con (a left and right pair is played as one pad), the
charging grip and the Switch Online SNES, N64 and Genesis controllers, and maps them to Xbox controls **by position**:
the bottom face button is A, the right one B, the left one X and the top one Y, as on an Xbox pad. On a Switch pad
that means the button printed B presses A, and the button printed A presses B, so the button where the game's prompt
shows it is the one that works. ZL/ZR are the triggers, − is Back, + is Start and Home is Guide.

SDL 2 maps Nintendo pads by the printed letters unless told otherwise, which put every face button on the job of the
one beside it; the launcher sets `SDL_GAMECONTROLLER_USE_BUTTON_LABELS=0`. To keep the letters instead (A presses A),
start Blockintosh with `SDL_GAMECONTROLLER_USE_BUTTON_LABELS=1`. Setting `SDL_JOYSTICK_HIDAPI_COMBINE_JOY_CONS=0` plays
each Joy-Con as a pad of its own.

As with Sony pads, the launcher turns Wine's raw HID off for Nintendo's product IDs when SDL can provide the mapped
pad, so the game only sees the Xbox pad. Switch 2 controllers need SDL 3, which the runtime doesn't have yet. Gyro, HD
rumble, NFC and the IR camera aren't supported.

## Generic HID gamepads

The bundled SDL 2.32 has a bug that hides many pads on macOS. Its IOKit driver skips every pad Apple's GameController
framework says it supports, leaving it to SDL's GameController (MFi) driver, but GameController can say it supports a
pad and never hand it over. SDL then lists no controller at all. It was reported on macOS 15 as well as 27, with an
8BitDo Ultimate 2C and a DJI remote among others
([libsdl-org/SDL#16473](https://github.com/libsdl-org/SDL/issues/16473)), and SDL 2 won't get the fix.

In Wine the GameController path couldn't deliver input anyway: WineBus runs SDL in its own service process, which is
never the front app, and GameController sends background apps nothing unless they ask. So the launcher sets
`SDL_JOYSTICK_MFI=0`, and IOKit reads every HID pad, with SDL's own drivers still taking the pads they know first.

To keep the GameController path for a pad that only works through it, start Blockintosh with `SDL_JOYSTICK_MFI=1` in
its environment. The launcher also sets `SDL_JOYSTICK_ALLOW_BACKGROUND_EVENTS=1`, so that path receives input while
the game is in front. Remove the `SDL_JOYSTICK_MFI` default once the bundled SDL is version 3 or has the upstream fix.

Thanks to Kamidzu9, who tracked this down in
[multision/BedrockOnMacOS#21](https://github.com/multision/BedrockOnMacOS/issues/21) and verified it with an 8BitDo
Ultimate 2C over Bluetooth: SDL listed no joystick by default and one with `SDL_JOYSTICK_MFI=0`, on both engines'
SDL, with live input in Bedrock and Legends on Rosetta.

## Applying the settings

WineBus reads its settings (`Enable SDL`, `Map Controllers` and the Sony raw-HID policy) when its service starts. When
a launch changes them, the launcher restarts only that profile's Wine session. If the restart fails or times out, the
launch stops with an error and a marker (`.blockintosh-controllers-pending`) stays in the prefix, so the next launch
restarts the session even though the registry already matches by then.

## Blockintosh Wine 6.0

WineBus loads SDL by its bare name, `libSDL2-2.0.0.dylib`. Blockintosh Wine 6.0's x86_64 `winebus.so` looks only in
its own folder, not in `lib/` where the engine keeps SDL, so on Rosetta the SDL bus wouldn't start and, with raw Sony
HID turned off, no controller reached the game. The arm64 (FEX) engine finds SDL through its rpath.

`launcher_controllers.sdl_search_path` puts a launcher-owned folder holding only a link to the engine's SDL
(`controller-sdl/` in the data folder) first on `DYLD_FALLBACK_LIBRARY_PATH`, so no other library the engine loads
by bare name is found anywhere new. macOS strips `DYLD_*` variables on the way through system binaries, so
`wine-handoff.py` sets it again before anything there runs Wine: the first Wine process of the hosted session
(LeviLamina's PeEditor when it is installed, otherwise the game host) starts WineBus, and the game inherits that
service. The game hosts are signed to keep `DYLD_*` variables, and the `SDL_*` hints pass through unchanged. Verified
on November 10, 2026 with a Bluetooth DualSense in Minecraft on Rosetta and FEX.

## Source-tree input check

With the pinned runtime installed and MinGW available, run:

```sh
python3 scripts/probe-controllers.py --seconds 30
```

This creates a disposable Wine prefix without game or account data, checks that the controller settings persist
across a restart, and polls the Xbox-compatible interface. Move both sticks, use the D-pad, press the face and
shoulder buttons, and squeeze the triggers. The output should show changing axes, button bits and independent trigger
values. Disconnect and reconnect within the test interval to check hot plugging. Exit 0 means a controller was
detected and exit 2 means none was. Any detected pad passes, so disconnect the others when checking a specific one.
The probe doesn't establish in-game GameInput behaviour by itself.

## History

- October 22, 2026: the Sony setup. A Bluetooth DualShock 4 v2 (054c:09cc) was detected as an Xbox-compatible
  controller in the probe.
- November 10, 2026: the SDL search path for Blockintosh Wine's x86_64 engine, verified with a DualSense in
  Minecraft.
- December 2, 2026 (0.7.1): Dungeons, Dungeons II and Legends get the same setup as Bedrock.
- December 3, 2026 (0.7.1): Windows 10 Edition gets it too; generic HID pads through IOKit; the community mapping
  database, OpenJoystickDriver's mappings and the player's own; and the restart retry.

SDL documents its [PS4 HIDAPI driver](https://wiki.libsdl.org/SDL2/SDL_HINT_JOYSTICK_HIDAPI_PS4),
[PS5 HIDAPI driver](https://wiki.libsdl.org/SDL2/SDL_HINT_JOYSTICK_HIDAPI_PS5) and
[mapping format](https://wiki.libsdl.org/SDL2/SDL_GameControllerAddMapping).
