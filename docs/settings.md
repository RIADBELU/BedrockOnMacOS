# Settings guide

What every setting in Blockintosh does, what it needs, when it takes effect and
what to try when it doesn't work. Each game has a **Settings** tab at the end of
its tabs, and **General settings** in the sidebar is for the launcher itself. This
guide follows them from top to bottom, then covers the settings on other pages.

Each setting in the app has a short note under it. Many also have a **More
about this** link that opens a longer explanation, much of it from this guide.

## Before you start

A few words come up again and again:

- **Profile.** Blockintosh keeps worlds, add-ons and most settings per profile.
  A game's Settings tab shows the selected profile's name at the top. "For this profile"
  below means changing it doesn't affect your other profiles.
- **Runtime.** How Minecraft for Windows, which is made for Intel and AMD
  processors, runs on your Mac: **Rosetta** or **FEX**. See
  [Runtime](#runtime).
- **Renderer.** What turns Minecraft's DirectX graphics into Metal, the Mac's
  graphics system: GPTK 4, GPTK 3, Mullion or VKD3D-Proton.
- **Next launch.** Almost every setting is read when Minecraft starts. Change it
  with Minecraft closed, or close Minecraft completely and start it again.
  Most settings are greyed out while a game is running or the launcher is busy.
- **Experimental.** Works on some Macs, builds and worlds but not all, and can
  change from one Blockintosh build to the next. Ray tracing and DLSS are
  experimental on most renderers.

### What new players start with

New profiles start with the settings below. A setting you change always wins,
and profiles made by earlier Blockintosh versions keep the defaults they had.

| Your Mac | Runtime | Renderer | Ray tracing | DLSS | MetalFX upscaling |
|---|---|---|---|---|---|
| macOS 15 to 27 | Rosetta | Mullion | Off | Off | 1.5x |
| macOS 28 and later | FEX | Mullion | Off | Off | 1.5x |

Ray tracing and DLSS start off because each takes hundreds of megabytes of
memory, even at the main menu, which matters most on a Mac with 8 GB. Turn them
on in Settings if your Mac has the memory to spare. GPTK, if you switch to it,
starts the same way. When you turn DLSS on, it starts at Ultra Performance on M1
to M4 Macs and at Performance on M5 and later. The Metal performance HUD starts
off. Blockintosh Intel always starts on DXVK.

## Bedrock Edition

Bedrock Edition's **Settings** tab, from top to bottom.

### Display & performance

These control how Minecraft's frames are drawn and paced.

#### HiDPI resolution

Renders Minecraft at your display's full Retina resolution. The picture is
sharper but the GPU has about four times the pixels to draw, so frame rates
drop. Off renders at the display's point size and scales it up.

- **Default:** off.
- **Applies:** to this profile, from the next launch. Changing it restarts the
  profile's Wine session.
- **Greyed out** while MetalFX spatial upscaling is on: upscaling chooses the
  render size itself and still shows a full-resolution picture.
- Not shown for Minecraft for iOS, which always renders at the display's own
  scale, and not used by the Dungeons games.

#### VSync and Frame limit

**VSync** waits for your display's refresh before showing each frame, so the
picture doesn't tear. Turning it off can lower input delay, at the cost of more
power, more heat and possible tearing.

**Frame limit** is the most frames per second Minecraft draws: Unlimited, 30,
60, 90, 120, 144, 165 or 240. It's a ceiling, not a promise; the frame rate
still depends on the scene and your graphics settings. Blockintosh paces frames
itself and sets Minecraft's own frame-rate limits to Unlimited, so set the limit
here rather than in Minecraft's video settings.

- **Defaults:** VSync on, frame limit Unlimited.
- **Saved** only when you press **Apply frame pacing**, with Minecraft closed.
  Minecraft's options file is backed up first. The label beside the button says
  which edition you're changing: Release, Preview, Windows 10 (UWP) or iOS. Each
  keeps its own; select a build of the other edition to change it.
- **Applies** from the next launch.
- **Greyed out** until you've launched that edition once, because Minecraft
  creates its settings file on first launch.
- **Minecraft for iOS:** its own VSync option stays locked; these apply instead.
  With VSync off it runs as fast as your Mac allows, or at the frame limit.

### Runtime

#### Rosetta or FEX

Both runtimes are Blockintosh Wine; they differ in how they translate
Minecraft's Intel code for Apple silicon.

- **Rosetta** is Apple's translator, part of macOS. Blockintosh's Intel version
  of Wine runs on it, with GPTK 4, GPTK 3 or Mullion for graphics. Rosetta must
  be installed; if it isn't, Play tells you to run
  `softwareupdate --install-rosetta` in Terminal.
- **FEX** is an open-source translator that comes inside Blockintosh Wine. Wine
  runs natively on Apple silicon and FEX translates only the game, with Mullion,
  VKD3D-Proton or GPTK 4 for graphics. It needs macOS 27 or later and nothing else; on
  an older macOS its button is greyed out and Blockintosh uses Rosetta.

The runtime is for every profile and applies from the next launch. Each runtime
keeps its own renderer and graphics settings, and worlds and add-ons are shared
between them. New players start on FEX on macOS 28 and later and on Rosetta
before that. The **Wine** line under the buttons shows the exact Wine version.

**If Minecraft won't start,** try the other runtime and read the launch log
(**Launcher activity → OPEN LAUNCH LOGS**) for the reason.

Windows 10 Edition builds on FEX always use Mullion. If this Blockintosh has no
FEX components for them, the FEX button is greyed out while one is selected and
they start on GPTK 3.

#### Renderer

A renderer turns Minecraft's DirectX graphics into Metal. Each profile keeps
its own, applied from the next launch. A greyed-out button means your Mac
doesn't meet that renderer's macOS requirement or its files are missing. Before
macOS 27, GPTK 4 is greyed out and a profile that had it plays on GPTK 3.

On **Rosetta**:

| Renderer | Needs | Notes |
|---|---|---|
| GPTK 4 | macOS 27 | Apple's Game Porting Toolkit 4. Ray tracing is experimental on it. |
| GPTK 3 | macOS 15.4 | Apple's Game Porting Toolkit 3. If its button is greyed out, use **Install & use GPTK 3** below it. |
| Mullion | macOS 15 | Blockintosh's own DirectX 12 and 11 renderer on Metal. New profiles start on it. Experimental: if Minecraft won't start, try a GPTK. |

On **FEX**:

| Renderer | Needs | Notes |
|---|---|---|
| Mullion | macOS 27 | Blockintosh's own DirectX 12 renderer on Metal. New profiles start on it. Experimental: if Minecraft won't start, try VKD3D-Proton. |
| VKD3D-Proton | macOS 27 | Turns DirectX 12 into Vulkan, which MoltenVK runs on Metal. Profiles from earlier Blockintosh versions keep it until you change it. |
| GPTK 4 | macOS 27 | Apple's Game Porting Toolkit 4 for Apple silicon, with DirectX 12 and 11. It shares its ray tracing, DLSS, upscaling and Metal 3 fallback settings with GPTK 4 on Rosetta. Experimental: if Minecraft won't start, try Mullion. |

Mullion and VKD3D-Proton share FEX's ray tracing, DLSS and upscaling settings.

On **Blockintosh Intel**, DXVK (DirectX 11, any Intel Mac GPU) is the default.
VKD3D-Proton (DirectX 12) is experimental and needs an AMD Radeon GPU; go back
to DXVK if it doesn't start. MetalFX, ray tracing and DLSS are for Apple
silicon only.

If you use Arke, changing the renderer or any graphics setting below first
asks you to confirm, and then stops Arke's automatic settings for that profile.

#### Renderer settings

Open **<renderer> settings** under the renderer buttons. What you see depends on
the renderer: GPTK 4 and GPTK 3 share one set, Rosetta's Mullion has its own,
and Mullion and VKD3D-Proton on FEX share a third. Windows 10 Edition builds and the
Dungeons games only show MetalFX spatial upscaling, sharpening and the HUD.

##### Ray tracing (RTX)

Ray tracing draws real reflections, shadows and light. This switch lets the
renderer offer it to Minecraft; Minecraft still has to turn it on.

To see ray tracing:

1. Turn the switch on, with Minecraft closed.
2. Start Minecraft and activate an RTX resource pack, or open a world that comes
   with one. Vibrant Visuals is a different look and doesn't need this.
3. Turn on ray tracing in Minecraft's video settings.

| Renderer | What it does | Default |
|---|---|---|
| GPTK 4 | Experimental. GPTK 4 alone closes the game when a ray-traced world loads; Blockintosh moves its ray-tracing data to GPU-only memory so the world renders. | Off |
| GPTK 3 | DirectX Raytracing through GPTK 3. | Off for new players, on for earlier profiles |
| Mullion (Rosetta) | Experimental. Mullion's DirectX Raytracing; Blockintosh reports an NVIDIA RTX GPU so Minecraft offers it. | Off |
| FEX (Mullion and VKD3D-Proton) | Experimental. Mullion's DirectX Raytracing, or MoltenVK's ray tracing on VKD3D-Proton, with the same NVIDIA RTX identity. | Off |
| GPTK 4 on FEX | Experimental. The same switch as GPTK 4 on Rosetta. | Off |

GPTK 4 and GPTK 3 keep separate switches. DLL injection's DirectX 11 setting
turns ray tracing off while it's on.

**On FEX, with ray tracing on and spatial upscaling Off, Blockintosh uses DLSS
at launch even if the DLSS switch is off.** Ray tracing is heavy and DLSS keeps
it playable. Pick a spatial factor if you'd rather upscale that way.

**If ray tracing doesn't show up:**

- Check the switch is on for the renderer you're actually using (the
  **Graphics** line under the runtime buttons).
- Close Minecraft completely and start it again; the switch is read at launch.
- Check the RTX pack is active (in the world's or the global resource packs),
  then look for ray tracing in Minecraft's video settings.
- Read the launch log. FEX and Mullion print a line like `ray tracing: on
  (Mullion)`; if it says off, the switch didn't apply.
- On GPTK 4, if Minecraft closes as ray tracing turns on, try GPTK 3.
- If it's slow, use DLSS or a shorter render distance.

##### DLSS via MetalFX

DLSS is NVIDIA's upscaler: the game renders fewer pixels and DLSS fills in the
detail, for a higher frame rate. Macs have no NVIDIA GPU, so Blockintosh runs
DLSS on Apple's MetalFX. Minecraft offers DLSS with ray tracing, so keep ray
tracing on as well, then choose DLSS as the upscaler in Minecraft's video
settings.

- **GPTK:** Apple's DLSS-to-MetalFX bridge, with an NVIDIA GPU reported to
  Minecraft. It runs GPTK on Metal 3.
- **VKD3D-Proton:** DLSS on MetalFX's temporal scaler.
- **Mullion:** DLSS on MetalFX when the game version includes DLSS. Ray
  Reconstruction needs macOS 26 or later; Frame Generation needs macOS 27 and a
  game version that has it.
- **Default:** off.
- **Applies** from the next launch.

DLSS and MetalFX spatial upscaling don't stack: turning DLSS on sets spatial
upscaling to Off, and picking a spatial factor turns DLSS off.

**If DLSS isn't offered in Minecraft:** check ray tracing is on in Minecraft
with an RTX pack, close Minecraft completely and start it again, and read the
DLSS line in the launch log.

##### DLSS quality

The size DLSS renders at before upscaling to the window: **Ultra Performance**
at a third, **Performance** at half, **Balanced** at 58% and **Quality** at two
thirds. Lower is faster and softer. Minecraft always asks for Quality with ray
tracing, so Blockintosh uses this choice whatever mode the game asks for.

- **Defaults:** see [What new players start with](#what-new-players-start-with).
  Earlier profiles use Quality on GPTK and Performance on FEX and Rosetta's
  Mullion.
- On GPTK, any choice but Quality loads a small Blockintosh DLL into the game to
  set the mode, the same way DLL injection does.
- Only used with DLSS on; greyed out otherwise.

##### MetalFX spatial upscaling

Minecraft renders at the window's size divided by the factor, then Apple's
MetalFX scales the picture back up. **1.5× · Quality** is sharpest,
**2× · Performance** fastest. It works in any world, with or without ray
tracing, and needs no change in Minecraft.

- **Default:** 1.5× for new players on every renderer; earlier profiles keep Off.
- **Applies** from the next launch, and restarts the profile's Wine session.
- While it's on, HiDPI resolution is set for you and DLSS turns off.
- **On GPTK**, Blockintosh also turns off Minecraft's own upscaling option while
  it's on, so the picture isn't upscaled twice, and turns it back on when you set
  this to Off. Your own choice in Minecraft is left alone otherwise.
- Each renderer family (GPTK, Rosetta's Mullion and FEX) keeps its own factor,
  shared with Windows 10 Edition builds and the Dungeons games on it.
- **Fanless MacBook Air on FEX:** with ray tracing off, Blockintosh always uses
  1.5× with DLSS off on a MacBook Air without a fan, whatever is set here, to
  keep it cool. With ray tracing on, it uses your factor, or 1.5× if
  this is Off, unless you turn DLSS on.

##### MetalFX sharpening

Upscaled pictures look softer. Sharpening brings back detail after MetalFX,
more where the picture is soft and less at hard edges.

- **Automatic** (default) matches the factor: none at 1.5×, 10% at 1.75× and
  15% at 2×. Off, 10%, 15% and 25% are fixed amounts.
- Only with spatial upscaling on; from the next launch.

##### Use Metal 3 fallback (GPTK 4)

GPTK 4 can draw with Metal 4 or Metal 3. With Metal 4, macOS 27 (Golden Gate)
can show Minecraft's menus purple or see-through. This switch keeps GPTK 4 on
Metal 3, which doesn't have that problem.

- **Default:** on (GPTK 4 needs macOS 27).
- Turn it off only to try Metal 4. It doesn't lower GPTK 4's macOS requirement.
  DLSS on GPTK runs on Metal 3 either way.

##### Metal performance HUD

Apple's overlay with frame rate, frame time and GPU use, in the corner of the
game. Off for new players; for every profile, from the next launch. A Quick
launch shortcut keeps the setting it was made with.

#### Advanced compatibility

Settings for diagnosing problems. Leave them off unless you need them. Not shown
for the Dungeons games.

- **Gaming Services retry.** Some Minecraft builds stop at launch because they
  ask for a newer Gaming Services than Blockintosh provides. With this on,
  Blockintosh starts that build once more, telling it the newer version is
  there. For every profile; off by default. A build that really uses newer
  Gaming Services features still needs a Blockintosh update, and the launch log
  says so. Not for Windows 10 Edition builds.
- **Detailed launch logging.** Adds which Windows libraries load to the launch
  log, to find a component that's missing or rejected. Rosetta only; off by
  default.
- **Input latency tracing.** Records input age and frame timing in the launch
  log, for reporting input lag. No keys, text or click positions are saved. Off
  by default; from the next launch.
- **Use three frame buffers.** Lets one more frame queue up, as older builds
  did. It can raise the frame rate with no frame limit, but adds a frame of input
  delay. Off by default; from the next launch.

Every launch writes a log. Open them from **Launcher activity → OPEN LAUNCH
LOGS**, and include the matching `.log` and `.events.jsonl` when you report a
problem.

### Minecraft startup

#### Treatment cache workaround

Some Macs freeze on Minecraft's menu on every launch after the first one that
worked. Clearing Minecraft's `Flighting` and `treatments` folders (the
experiment settings it downloads) fixes it until Minecraft downloads them again.

- With the switch on, Blockintosh moves both folders into a dated backup before
  every launch of this profile and edition. Worlds, game options and sign-ins
  stay.
- **Back up & clear caches now** does it once, without turning the switch on.
  **Open cache backups** shows the backups in Finder.
- Release and Preview keep their own switch: select a build of the other edition
  to change it. The **Applies to** line shows which one you're changing.
- **Default:** off. Turn it on only if you see the freeze. It doesn't apply to
  the Dungeons games.

### Game files

- **Open content folder** shows the profile's worlds and packs in Finder.
- **Repair Windows environment** sets up the selected profile's Windows files
  again, for when Minecraft won't start, for example with "exit 53". Worlds,
  add-ons, skins, settings and sign-ins are kept. Close Minecraft first.

### Experimental

Features still being tried out. They can change, or stop working, from one
build to the next.

- **Windows 10 Edition (UWP) builds.** Shows the Minecraft for Windows releases
  from before the GDK version, 0.x included, under **Install a build (WIN 10)**.
  Your Store account must own Minecraft for Windows; they sign in with the
  profile's Xbox account. They run on Rosetta with GPTK 4, GPTK 3 or Mullion, and
  on FEX with Mullion when this Blockintosh has the components. They have no ray
  tracing or DLSS. Most builds run on both runtimes; some only start on Rosetta
  with GPTK. Builds 0.16 to 1.0.0.16 have no mouse support in the game itself.
  Turning this off moves Install back to Release.
- **iOS edition (Blockintosh Native).** Plays your own Minecraft for iOS
  natively with Metal, without Wine. To get it, Blockintosh installs `ipsw` from
  Homebrew, downloads the newest Minecraft for iOS your Apple Account owns,
  decrypts it on this Mac and adds it as a build. You need Homebrew and your own
  copy on your Apple Account. Its worlds are kept apart from your Windows builds,
  and LeviLamina, BetterRTX and DLL injection don't apply to it. Not on
  Blockintosh Intel.
  - **App Store country** (on the iOS install page): the App Store country your
    Apple Account uses. Minecraft is downloaded from that country's store.
- **Xbox achievements.** Sends the game's own Xbox Live events for the profile's
  Xbox account, as Minecraft for Windows does, so Xbox can grant achievements.
  Blockintosh never creates or changes events. Third-party clients are a gray
  area under Xbox's terms, so it's off by default. For this profile.

### Quick launch

**Create shortcut** makes an app for the selected build and profile that you
can open from Finder or add to Steam as a non-Steam game. It remembers the
runtime, renderer and Metal HUD setting at the time you make it; make a new one
after changing them.

## Java Edition

Java Edition's **Settings** tab. **Graphics**, at the top, is for the selected installation: it
switches between WineMetalGL (OpenGL 4.6 on Metal), Vulkan (Minecraft 26.2 and later) and Apple's
OpenGL, and each installation keeps its own. The rest are defaults for every installation; an
installation's own settings win.

- **Memory.** The most memory an installation may use. 1 GB up to three
  quarters of your Mac's memory (at most 32 GB); 4 GB by default. Blockintosh
  suggests a value for your Mac.
- **Java versions.** Each Minecraft version plays with the Java it asks for.
  Blockintosh downloads Azul Zulu when needed; choose your own Java for a version
  to use it instead.
- **Java arguments** are added for every installation, before its own.
  **Environment variables** are one `NAME=value` per line.
- **Full screen / Window size.** How the game window opens. Off, Minecraft
  chooses 854 × 480.
- **Launch hooks.** Shell commands run before Minecraft starts (if it fails,
  Minecraft doesn't start), wrapping it, or after it quits, with `INST_ID`,
  `INST_NAME`, `INST_DIR`, `INST_MC_DIR` and `INST_JAVA` set, as Prism Launcher
  and the Modrinth App do.
- **While playing.** Hide Blockintosh once Minecraft starts (off by default),
  and show it again when Minecraft quits (on by default).

An installation's own settings add:

- **Graphics.** **WineMetalGL** (default) runs OpenGL 4.6 on Metal, so shader
  packs get their full features. **Vulkan** is Minecraft's own newer renderer,
  from version 26.2 on, with the MoltenVK in Blockintosh Wine. Mojang still calls
  it experimental, and mods that draw with OpenGL can fail on it. **Apple OpenGL
  4.1** is the Mac's own; try it if a version or mod misbehaves. Versions that
  use LWJGL 2 always play with Apple's OpenGL. This choice wins over **Graphics
  API** in Minecraft's video settings.
- **Sodium** (a faster renderer) and **Iris** (shader packs, needs Sodium),
  which switch the loader to Fabric if it was vanilla.
- **Memory from Settings**, **Custom window size**, the account and Java
  arguments for that installation.

## Dungeons, Dungeons II and Legends

Each game's **Settings** tab has the [runtime and renderer](#runtime), with
MetalFX upscaling, sharpening and the Metal HUD. They're shared with Bedrock
Edition: changing one here changes it there too.

## General settings

**General settings** in the sidebar holds what belongs to the launcher, for every
game and profile.

### App & storage

- **One sign-in for Store + Xbox.** On, one Microsoft account is used both for
  Store licensing (owning and downloading Minecraft) and for Xbox online play.
  Off, you sign in to each separately and set Store licensing per profile.
  Applies to your next sign-in.
- **Classic launcher.** Blockintosh's earlier look: icon rails, rounded panels,
  light or dark appearance and your desktop wallpaper behind the window. Off, the
  launcher uses the Minecraft Launcher layout with themes and Liquid Glass.
- **Sign-in & runtime setup** opens first-run setup again.
- **Storage & caches.** Shows how much space Minecraft's shader caches,
  unfinished downloads, the news and version list, old launch logs and treatment
  cache backups take, each with a **Clear** button. Worlds, settings, sign-ins
  and installed builds are never cleared here. Close Minecraft first.
- **Restore from before an update.** When a different Blockintosh build first
  opens your data, it saves your launcher state (account selection, profiles,
  settings and Wine prefix registries). Restore puts one back, after saving the
  current state so you can undo it. Worlds and games are never touched. The five
  newest are kept.
- **Reset launcher → Reset settings & sign-out.** Restores every launcher
  setting to its default, erases saved Xbox accounts and the Microsoft Store
  sign-in, and clears the prepared Wine runtime so first-run setup starts again.
  Worlds, add-ons and world backups are kept. Close Minecraft first.

### Background & battery

#### Lower FPS in background and Background limit

While a game isn't the app you're using (you switched apps, hid it or changed
Spaces), Blockintosh draws it at the background limit, 15 to 60 frames per
second, to save battery and keep your Mac cooler. Full speed returns as soon as
you switch back. A lower frame limit still wins.

- **Defaults:** on, 30 FPS.
- **Applies** to every profile, from the next launch, in every game but Java
  Edition, which has limits of its own in its video settings.
- Turn it off if you watch a game in the background and want it smooth.

#### Battery saver, Lower FPS when hot and Start in full screen

- **Battery saver** caps games at 30 or 60 FPS on battery, or always. Off by
  default.
- **Lower FPS when hot** drops games to 30 to 45 FPS while your Mac is hot or in
  Low Power Mode, then restores them. On by default.
- **Start in full screen** opens Minecraft in macOS full screen. On by default;
  not on Blockintosh Intel.

### Launcher background

**Desktop wallpaper** shows your current wallpaper, including live wallpaper
apps, behind the launcher's blur. It needs Screen Recording access; only the
wallpaper is captured and snapshots stay in memory. In the Minecraft Launcher
look it shows in Liquid Glass mode and on setup screens.

After a Blockintosh update, macOS treats the new version as a different app for
Screen Recording: if the wallpaper is gone, use **Fix Screen Recording
permission**, turn Blockintosh on in System Settings and reopen it.

### Discord

Applies right away, to every profile. Discord's desktop app must be open with
activity sharing turned on.

- **Share activity** (default on): shows what you're playing on your Discord
  profile. Off clears all Blockintosh activity.
- **Show launcher** (default on): also shows the launcher page you're on before
  and after playing. Off shares only your games.
- **Share game activity** (default on): adds Singleplayer, LAN, or the server or
  Realm you're on, when Blockintosh can tell. Off shows just Minecraft and a
  timer.

No account names, file paths or world names are sent. Server names the game
advertises can appear with **Share game activity** on.

### Theme menu

The palette button beside the notifications bell (in the Minecraft Launcher
look) picks an accent colour and turns **Liquid Glass** on or off.

## Settings on other pages

### Profile → Profile account

**Xbox account** is the account this profile plays with. **Use global
selection** follows the account chosen in Accounts; **Offline** plays without
Xbox sign-in, so online features are off; or pick a saved account.

### Accounts → Show me online

Shares your Minecraft presence with Xbox friends, from the next launch. For this
profile; on by default. Offline play keeps presence off.

### Add-ons → Enhancements

- **DLL injection** loads your own 64-bit Windows DLLs into Minecraft once it's
  running, in list order. Only add DLLs you trust; some servers don't allow
  client changes. For this profile and build; off by default.
  - **Load after start:** how long to wait after Minecraft starts before loading
    the DLLs: immediately, or 5 to 60 seconds (10 by default). If a client
    crashes Minecraft as it starts, try a longer wait.
  - **DirectX 11:** starts Minecraft with DirectX 11 while DLLs load, for a
    client whose menu doesn't show on DirectX 12. Ray tracing, DLSS, MetalFX and
    shader packs stay off while it's on. GPTK 4 and GPTK 3 only: other renderers
    start Minecraft on DirectX 12 and the launch log says so.
  - Click a DLL's circle to skip it without removing it.
- **Vanilla RTX tuner:** sliders that multiply an RTX pack's own values (1×
  leaves them as they are, 0× to 4×). **Fog distance** higher pushes fog further
  away; **Emissivity** higher makes glowing blocks brighter; **Roughness** higher
  looks more matte, lower shinier. **Apply to pack** keeps a backup; removing
  the tuner restores the pack.
- **BetterRTX** presets show with ray tracing on (Settings → Runtime).

### Install a build → Download options

- **Connections** (default 8): how many files download at once. Fewer can help
  on an unstable connection.
- **Store product:** the Minecraft product you own. The Java & Bedrock bundle
  installs its Bedrock part; a valid Microsoft licence is required.

## When an experimental feature doesn't work

Ray tracing and DLSS depend on your Mac, macOS, the renderer, the Minecraft
build and the pack, so a switch being on doesn't guarantee they'll appear. In
order:

1. **Check what's actually selected.** Settings → Runtime shows the runtime and
   **Graphics** line. Ray tracing and DLSS switches are per renderer family.
2. **Close Minecraft completely** (Stop, or Cmd+Opt+Q) and start it again.
   Settings are read at launch.
3. **Use RTX content.** Ray tracing needs an RTX resource pack or world, active,
   and ray tracing turned on in Minecraft's video settings. DLSS shows up with
   ray tracing.
4. **Read the launch log** (Launcher activity → OPEN LAUNCH LOGS). It names the
   renderer and prints whether ray tracing and DLSS were turned on.
5. **Try another renderer.** On Rosetta, GPTK 3 has rendered ray tracing
   longest. On FEX, try another renderer.
6. **Ask for help** with your Blockintosh version, Mac model, macOS version,
   runtime, renderer, Minecraft build and the launch log.
