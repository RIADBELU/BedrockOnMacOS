# Treatment cache workaround — build 49

Luki reports that renaming both `Flighting` and `treatments` before each launch
restores the main menu on his M4 / macOS 27.0.1 system. A fresh profile works
once, the game recreates both directories, and a later launch freezes until
they are moved again. This is a useful workaround. The responsible file,
underlying blocking dependency and any geographic correlation remain unproven.

In **Settings → Minecraft startup**, enable **Treatment cache workaround**.
It is off by default and saved separately for the selected profile's Release
and Preview editions. Select the corresponding installed build to change its
edition's setting. **Back up & clear caches now** performs the same operation
once without enabling automatic clearing. Close Minecraft first.

On Play (including direct-launch shortcuts and a compatibility retry), the
automatic operation runs after prefix initialization and player-data recovery,
and before spawning Minecraft. Setup-only and input/WinRT probes do not clear
caches. The service's operation lock and running-game gate protect both settings
changes and the manual action. A failure stops the launch and surfaces in
Launcher activity.

The only moved directories are the exact direct children `Flighting` and
`treatments` under `drive_c/users/<Wine user>/AppData/Roaming/Minecraft Bedrock`
or `Minecraft Bedrock Preview` inside the selected prefix. Wine user names are
discovered; `crossover` is not assumed. All targets are checked before the first
move. Linked paths and unexpected file types are rejected. No global profile
sweep, sign-out or registry clearing is performed by this operation.

Original files are renamed into unique dated backups under
`Application Support/BedrockOnMacOS/backups/treatment-cache/<profile>/<edition>/`.
The manifest records original relative paths and prefix for recovery. Open them
with **Open cache backups**. Backups are retained, including across Reset
Launcher. Each new backup keeps the newest three finished backups of that
profile and edition and removes older ones; a backup whose manifest still says
`moving` is never removed. **Settings → App & storage → Storage & caches** can
clear the finished backups at once. A failed move
rolls back earlier moves; if rollback itself fails, the error identifies the
recovery manifest. Cross-volume renames fail without deleting the originals.
Worlds, game options, other profiles/editions and sign-in credentials are not
part of the moved directories. Minecraft recreates the caches as needed.

Focused regression coverage exercises retained bytes and generations, profile
and edition isolation, nonstandard Wine users, missing/single caches, opt-in
persistence, symlink rejection, rollback, running-game refusal and concurrent
operation refusal. Luki's report supplies the gameplay evidence; a new local
Minecraft reproduction is not claimed.
