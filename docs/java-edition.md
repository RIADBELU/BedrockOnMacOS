# Minecraft: Java Edition

Java Edition runs natively on the Mac: on Java, without Wine, a Wine prefix or
a Bedrock profile. Its commands are the `java-*` commands of
`scripts/launcher_service.py`, handled by `scripts/launcher_java_service.py`.
They keep their own operation lock (`java/operation.lock` in the data
folder), so a Bedrock operation and a Java one can run side by side.

Everything below lives under `java/` in Blockintosh's data folder
(`~/Library/Application Support/BedrockOnMacOS`), except the Java runtimes,
which are in `runtimes/java-<major>`.

## Sign-in

Mojang's services accept tokens only from launchers Mojang registered. They
refuse the Minecraft for Windows and Android clients that Bedrock signs in
with, so the Bedrock sign-in cannot be reused. Java sign-in uses the official
Minecraft Launcher's Microsoft client, as the Modrinth App and other launchers
do, through Microsoft's device code: the player enters a code at
microsoft.com/link, as for Xbox sign-in
(`scripts/launcher_java_auth.py`).

| Step | Service |
|---|---|
| Microsoft refresh and access tokens | `login.live.com` device code |
| Xbox user token | `user.auth.xboxlive.com` |
| XSTS token for Minecraft services (and for the XUID) | `xsts.auth.xboxlive.com` |
| Minecraft token, ownership and profile | `api.minecraftservices.com` |

Only the Microsoft refresh token is kept, in the Keychain (service
"Blockintosh Java Edition"). Each launch makes the Minecraft token again, in
memory, and it is never written to a log. `java/accounts.json` holds only what
the launcher shows: the Java profile's name and UUID, the gamertag and XUID,
and the Bedrock account with the same XUID, if there is one.

## Versions, libraries and Java

- **Versions and mod loaders** come from Modrinth's launcher metadata
  (`launcher-meta.modrinth.com`). It is Mojang's metadata, mirrored with
  Prism Launcher's library patches applied, so versions before 1.19 get an
  arm64 LWJGL on Apple silicon. The library and argument rules follow the
  Modrinth App's (`scripts/launcher_java_meta.py`). Vanilla, Fabric, Quilt,
  Forge and NeoForge are offered. Forge's recommended build comes from Forge's
  own promotions; NeoForge's betas are marked.
- **Forge and NeoForge** (1.13 and later) don't ship a ready game: their
  installer runs "processors" that split, rename and patch Mojang's client
  jar into the libraries folder. Modrinth's metadata carries each version's
  processors, their data and the installer's binary patches, so Blockintosh
  runs them itself with the game's Java, as the Modrinth App does, and never
  downloads or runs the installer jar (`scripts/launcher_java_processors.py`).
  A processor's outputs are checked against Forge's SHA-1s where it lists
  them. Forge 1.12.2 and older use the universal jar and launchwrapper, with
  no processors.
- **Game files** are shared between installations (`java/meta/libraries`,
  `assets`, `versions`). Each file is checked against the SHA-1 in Mojang's
  metadata before it is used, and a repair downloads anything missing or
  changed again (`scripts/launcher_java_install.py`).
- **Java** is Azul Zulu, one JRE for each major version a game needs, found
  through Azul's metadata, checked against Azul's SHA-256 and size, and
  unpacked into `runtimes/java-<major>`
  (`scripts/launcher_java_runtime.py`). A player can choose their own Java
  for a major version in Settings.
- **Downloads** come from known hosts only. Each names its size or digest
  from metadata, is written beside its destination and is moved into place
  only once it matches (`scripts/launcher_java_http.py`).

## Rendering

Apple's OpenGL stops at 4.1. Java Edition draws with OpenGL 4.6 on Metal
through WineMetalGL (`scripts/launcher_java_glue.py`,
`scripts/build-winemetalgl-java.py`). Minecraft makes its window and OpenGL
context through LWJGL: GLFW up to 26.2, SDL3 from 26.3. WineMetalGL's glue
stands in for that library, gives each window a Metal layer and makes the
context on WineMetalGL's core. The game's own LWJGL library is used unchanged
beside it, and is not shipped with Blockintosh. Versions on LWJGL 2 (1.12.2
and older) have no glue and use Apple's OpenGL.

Iris tells every shader pack the system it runs on, and packs take macOS to
mean Apple's OpenGL 4.1: Complementary's colored lighting, for one, stops with
"not supported on Apple devices". While WineMetalGL renders, a small Java
agent (`native/java_shader_os`, built with the glue) has Iris tell packs
`MC_OS_WINDOWS` instead of `MC_OS_MAC`. It changes that one constant as
Iris's class loads; Java, Minecraft and its mods still see macOS. With Apple's
OpenGL the agent isn't loaded. Building it needs a JDK.

The same agent lets Distant Horizons render: its OpenGL renderer stops on
macOS otherwise, and Minecraft 26.3 ends when it makes a screenshot or a world
icon with that mod. An installation with Distant Horizons also starts with ZGC
(`-XX:+UseZGC`) on Java 21 and later, which the mod recommends over Java's
default garbage collector, unless the Java arguments choose another.

From 26.2 (26.2-snapshot-2) Minecraft can draw with Vulkan itself. An
installation set to **Vulkan** has LWJGL load the MoltenVK in Blockintosh Wine's
arm64 runtime (MetalVulkan's) instead of the one in the game's natives, with
`-Dorg.lwjgl.vulkan.libname`, and starts the game with Mojang's own
`--graphicsBackend vulkan`. The game's window library is used as it is, and the
shader agent is loaded here too. If the Vulkan device can't be made, Minecraft
falls back to OpenGL by itself. The other two renderers start those versions with
`--graphicsBackend opengl`, since the game may otherwise choose Vulkan; either
way the launcher's choice wins over the one in Minecraft's video settings, which
isn't changed. Earlier versions set to Vulkan play with WineMetalGL.

WineMetalGL's commit and the GLFW, SDL3 and LWJGL versions the glue is built
against are pinned in `sources.lock.json` (`winemetalgl_java`).

## Installations

An installation is a game version, a mod loader, its own Java settings and
its own game folder: `java/instances/<id>/instance.json` and
`java/instances/<id>/minecraft` (saves, mods, resource packs, shader packs,
config, logs, screenshots). Installations are apart from Bedrock profiles and
share the launcher's accounts (`scripts/launcher_java_instances.py`).

**Linked installations.** Blockintosh finds the instances of Prism Launcher
(and Freesm Launcher, PolyMC and MultiMC, which share its format), the
Modrinth App, the CurseForge app and the Minecraft Launcher, and a folder
chosen with Find Installation. It keeps only its own settings for each and
plays the game in the other launcher's folder, so the worlds, mods, packs and
options are the same ones. Removing a linked installation forgets it and never
touches that folder (`scripts/launcher_java_linked.py`).

## Modpacks

New installation is **Blank** (a version and a loader, with Sodium and Iris a
toggle away) or **Modpack**: Modrinth's or CurseForge's modpacks, searched in
the sheet for a game version and loader, or a `.mrpack` or CurseForge `.zip`
from disk (`scripts/launcher_java_modpacks.py`). A pack makes a new
installation with its game version and loader, downloads each file into the
game folder and unpacks its overrides there. Modrinth packs name each file's
SHA-512 and may download only from cdn.modrinth.com, github.com,
raw.githubusercontent.com and gitlab.com. CurseForge packs list project and
file IDs; each file's name, SHA-1 and address come through the CurseForge
proxy. A file whose author allows downloads only on CurseForge's site is left
out and listed, with its page, so the player can add it by hand. Every path a
pack names stays inside the game folder, and a pack that fails to install
leaves no installation behind.

## Mods, resource packs and shader packs

- **Sodium and Iris** can be turned on for a Fabric, Quilt or NeoForge
  installation (they aren't made for Forge).
  Blockintosh downloads the newest release for the game version and loader
  from Modrinth, with the mods each requires, and records the files it put in
  `mods/.blockintosh-addons.json`, so an update or turning one off never
  touches a mod the player added (`scripts/launcher_java_addons.py`).
- **Modrinth** search uses the installation's game version and, for mods, its
  loader. Files are checked against Modrinth's SHA-512
  (`scripts/launcher_java_content.py`).
- **CurseForge** goes through the Blockintosh CurseForge proxy, which adds the
  API key, so the launcher holds none. Files are checked against the SHA-1
  CurseForge lists. Where an author has turned off downloads outside
  CurseForge, the player is sent to the project's page instead
  (`scripts/launcher_java_curseforge.py`).
- Removing a file moves it to `java/removed-content`. Nothing is deleted
  outright.

## Launching

The command follows Mojang's version JSON as the Modrinth App does, with the
renderer's LWJGL properties and the installation's memory and Java arguments
(`scripts/launcher_java_launch.py`). The game's output goes to the launcher's
Activity and to `logs/blockintosh-launch.log` in the game folder. The running
game is recorded in `java/running.json`, which is how Stop ends it.

`java/settings.json` holds what every installation uses unless its own
settings say otherwise (`scripts/launcher_java_settings.py`): memory, a Java
for each major version, Java arguments, environment variables, the window's
size or full screen, and pre-launch, wrapper and post-exit commands. The
commands run as Prism Launcher and MultiMC run them, with `INST_ID`,
`INST_NAME`, `INST_DIR` and `INST_MC_DIR` set.

## Play page

Playtime by day and recent servers are read from what Minecraft itself writes
in the game folder (`logs/` and `servers.dat`), so they cover games played
from another launcher too (`scripts/launcher_java_activity.py`).

## Direct Connect

Jump in sits beside the news, under Play (in the classic look, it is the section of tiles under the news, beside the Blockintosh Discord): the servers and singleplayer worlds played most recently in any
installation, each with Play to start it and go straight in (worlds open directly on 1.20 and later).

Join any server by its address, as Modrinth's and Prism's launchers do: Direct Connect… in Jump in (or Direct
Connect under Jump in in the classic look, or Join Server… in an installation's menu). Type the address, pick an
installation and press Join: Blockintosh starts it and Minecraft joins the server once it's in. Create Shortcut… there
saves the same as a file to double-click.

## Quick launch

The easy way: choose **Create Shortcut…** in an installation's menu (Installations, or right-click it on Play), or
right-click a server on Play to make one that also joins that server. It saves a shortcut to your Desktop; double-click
it to start Minecraft straight away, whether or not Blockintosh is open. Drag it to the Dock to keep it handy.

From Terminal, start an installation without pressing Play, and optionally join a server once the game is in, from Terminal or a
shortcut (the installation is its ID or its name):

```sh
/Applications/Blockintosh.app/Contents/MacOS/BedrockOnMacOS -l "My Installation" -s play.example.net:25565
```

Launch arguments only reach a launcher that isn't open yet. To reach one that is, use the link:

```sh
open 'blockintosh://launch?instance=My%20Installation&server=play.example.net'
```

On 1.20 and later the server is joined with Mojang's quick play; older versions use `--server` and `--port`.
