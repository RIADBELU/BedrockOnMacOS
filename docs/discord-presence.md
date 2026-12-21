# Discord Rich Presence

Blockintosh's native launcher owns Discord activity updates. A small bundled
Python worker connects to Discord desktop's local Unix socket using the
[Discord IPC protocol](https://discord.com/developers/docs/topics/rpc#rpc-over-ipc).
It requires no Discord token, browser login, extra Python packages or changes
to Minecraft/Wine. The fixed public Application ID is `1558843816000360539`;
previously saved custom IDs are ignored.

Settings → Discord Rich Presence applies immediately across all profiles:

- **Share activity on Discord** enables or clears all Blockintosh activity.
- **Show launcher activity** shows the current launcher page and installation
  state before and after play. Turn it off to share gameplay only.
- **Share detected game activity** includes verified Singleplayer/LAN labels
  or fresh Xbox game activity such as servers and Realms for Bedrock, and the
  Java Edition installation's name (or its modpack's). Turn it off to show the
  title, version and mod loader with the game session timer instead.

Every title Blockintosh plays has its own activity. The title's artwork is the
large image and the Blockintosh icon is the small one; in the launcher with no
game running, the Blockintosh icon is the large image and the state names the
sidebar's game and page (for example `Java Edition · Installations`).

| Title | Details | State |
| --- | --- | --- |
| Bedrock Edition (Wine/GDK) | `Bedrock Edition 1.21.100` | `Playing`, `Singleplayer`, `Realm`, a server, `Using The Editor` |
| Bedrock Preview | `Bedrock Preview 1.21.110.22` | as Bedrock Edition |
| Windows 10 Edition (UWP) | `Bedrock Edition 1.x · Windows 10 Edition` | as Bedrock Edition |
| Native iOS-app install | `Bedrock Edition 1.21.100 · iOS app` | as Bedrock Edition |
| Java Edition | `Java Edition 1.21.4` | mod loader and installation: `Fabric 0.16.9 · My pack`, `Forge 47.3.0 · All the Mods 9`, `Vanilla` |
| Minecraft Dungeons, Dungeons II | `Minecraft Dungeons` | `Playing`, or `Playing with 3 mods` |
| Minecraft Legends | `Minecraft Legends` | `Playing` |

Starting a title shows `Starting the game` (`Starting · <loader>` for Java
Edition), and installing one shows `Installing <title>` while the launcher
activity is shown. When several titles run at once, the one started last is
shown. The elapsed time counts from the game's start (a detected Bedrock
world's own start when game activity is shared).
When no world or remote activity can be verified, Bedrock shows `Playing`;
an executable alone does not establish that the player is in menus or a world.
Offline profiles work too. Xbox presence remains a separate per-profile option.
No account names, credentials, local file paths, local world names/images,
Java server addresses, fabricated party counts or join/spectate secrets are
sent. Remote server names advertised by Bedrock can appear when detected
activity sharing is enabled. Joining remains available through Minecraft's own
Friends tab. Each activity carries a Get Blockintosh button.

The worker coalesces updates to one every 15 seconds, handles fragmented IPC
frames and Discord ping/pong, checks command acknowledgements, and reconnects
after Discord closes or restarts. Turning off sharing clears immediately.
Closing the launcher closes the input pipe, clears activity and exits the
worker. If launcher snapshots stop arriving for 30 seconds, activity is hidden
until updates resume. Discord failures never block gameplay or show game-error
alerts. Settings shows the current connection state.

## Application setup

In the [Discord Developer Portal](https://discord.com/developers/applications),
open application `1558843816000360539` and use **Blockintosh** as its name; Discord
controls the displayed application name. Upload these Rich Presence art assets:

| Asset key | Artwork | Use |
| --- | --- | --- |
| `blockintosh` | Blockintosh app icon | Small image while a title runs; large image in the launcher |
| `minecraft` | Minecraft grass block | Bedrock Edition (Wine, UWP, iOS app) and Java Edition |
| `minecraft_preview` | Minecraft Preview block | Bedrock Preview |
| `dungeons` | Minecraft Dungeons icon | Minecraft Dungeons |
| `dungeons2` | Minecraft Dungeons II icon | Minecraft Dungeons II |
| `legends` | Minecraft Legends icon | Minecraft Legends |

These assets must be uploaded by the application owner. The integration refers
to these keys; packaging the macOS app does not upload assets to Discord.
The client secret is never needed and must never be included in the launcher.

For a live check, run Discord desktop with activity sharing enabled, then open
Blockintosh. Settings should report Connected to Discord. Inspect your profile
from another account to verify the button and artwork. Launch Release/Preview,
enter and leave a local world, and confirm the label and timer transition.
Then play a Java Edition installation with a mod loader, and Dungeons, Dungeons
II or Legends, and confirm each shows its own artwork.
Toggle each privacy control while playing, restart Discord, and finally quit
Blockintosh to confirm activity clears. Mock IPC coverage lives in
`tests/test_launcher_discord.py`; a live account check is still required for
Discord-side application/artwork configuration.
