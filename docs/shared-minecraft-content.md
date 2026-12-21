# Shared Minecraft content

FEX and Rosetta share Minecraft data within one launcher profile. Release and
Preview, and each Minecraft account folder, remain separate. This includes
legacy runtime names and Windows user folders; registry and Wine runtime state
remain per runtime.

The first launch stages a union in the profile's `shared-content` folder. Each
source tree is copied and its contents verified before publication. Worlds are
copied as complete directories: different versions of the same world get a
`.recovered-<content hash>` folder, never a combined LevelDB database. Identical
worlds are kept once. Distinct pack UUIDs that use the same folder name are kept
under different folder names. For conflicting versions of one pack UUID, the
existing shared library wins, then the selected runtime's retained Windows user.
Other versions remain in the backups with a `pack-conflicts.json` report.

The original trees and verified snapshots are retained in
`content-backups/<transaction UUID>` within that launcher profile. The launch
log reports this location. These backups are never deleted by migration or a
launcher reset. Player-created `.bomprofile` exports contain active Minecraft
content once, without credentials or Wine runtime files; local recovery backups
are retained separately and are not included in those portable exports.

After publication, exact, relative directory links redirect recognized edition
folders and legacy UWP content roots into the shared library. The launcher
validates their target and profile identity before following them. New Windows
user folders are checked on every launch. Moving a managed profile to Removed
Profiles and recovering it preserves these links.

Minecraft must be closed before migration; failure to check stops the launch.
A per-profile lock prevents concurrent migrations. A durable journal records
the verified stage and source backups before renames. An interrupted launch
resumes the transaction; a failed library swap restores the previous library.
Changed sources or invalid backups stop the launch while retaining all copies.
Reset refuses an unfinished transaction until launching completes recovery.
Explicit unregistered development prefixes never join a managed library.

## Home folders Wine cannot name

Wine drops a trailing period or space from every folder name in a path, so a
profile under a home folder such as `/Users/name.` cannot be given to Wine as
it is. For those profiles `WINEPREFIX` is a link in a private directory
(`/private/tmp/blockintosh-wine-<uid>/<hash of the real path>`, mode 0700,
checked on every launch) that points at the real prefix; nothing is moved or
copied. The library, data recovery and backups compare paths with the
profile's own folder, so the launch gives them that folder
(`launcher_wine_paths.profile_prefix`) and leaves `WINEPREFIX` as Wine needs
it. Only a link made for exactly that prefix is followed; a prefix linked any
other way is still refused. Before 0.7.1 build 85 these profiles stopped at
"Minecraft data recovery must stay inside the selected profile", and their two
runtimes did not share a library.
