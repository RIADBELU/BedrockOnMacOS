# Add-ons page

The catalog uses the launcher's existing panorama, artwork, dark frames, mint
controls and shared page shell. Project cards navigate to a full detail page;
Overview contains the creator description, setup links, screenshots and project
metadata, and Files contains version history and explicit install actions. Back
and Escape return to the mounted catalog with its search, filters, page and
scroll position intact.

Catalog and file pagination keep Previous available after a failed later-page
request, disable navigation while loading and reset the page shell to the top
when changing pages, filters or tabs. Catalog Next uses the proxy's page size
and total, with a 10,000-result ceiling; empty pages cannot advance indefinitely.

Decorative artwork ignores pointer input. SwiftUI's clipped `scaledToFill`
images can otherwise intercept clicks outside their visible frames, including
the All Add-ons back button above the project hero. Parent cards retain their
own explicit click regions.

Installed packs have a dedicated manifest detail page with their icon,
description, version, content type, minimum Minecraft version and Finder action.
CurseForge receipts link them to their project and identify files already
installed in the selected profile and edition. Installed packs are filtered to
the selected Release/Preview edition. Existing import, duplicate detection,
operation locking and author distribution restrictions remain enforced by the
backend. Required file dependencies are identified but installed separately.

Installed-pack details now include **Remove Pack**, with a profile/edition
confirmation. The backend requires Minecraft to be closed and holds the
launcher operation lock. Only an enumerated pack from the exact profile and
edition can be removed; linked paths/content are rejected. Files move to the
prefix’s `.removed-packs` recovery folder with the original location recorded.
Worlds and other pack components are preserved, and successful removal returns
to the refreshed Installed list. A multi-pack add-on is removed per component.

`mods-detail --project ID` uses Prism's existing project and description proxy
endpoints. Author HTML becomes native text with HTTP(S) setup links; scripts,
styles and embedded frames are omitted. Description failures preserve metadata
and screenshots and offer a retry. Image URLs are restricted to the Forge CDN;
external project/download links are restricted to CurseForge.

Validation (2026-10-09):

- Release build, local app packaging and strict ad-hoc signature verification.
- 25 focused Python checks: 8 add-on detail tests, 12 content tests and 5 launcher
  service tests. On macOS, use `TMPDIR=/private/tmp` for the content tests to avoid
  the system `/var` versus `/private/var` temporary-directory alias.
- Live proxy detail/file decoding and native catalog, project overview/files,
  installed-pack details, and Escape/back navigation checks. Existing player
  packs were inspected without importing, updating or removing them.
- Catalog, overview, files and installed detail renders at 1280×760 and 960×660
  in `artifacts/addons-preview`. Remote images use placeholders in synchronous
  renders; live native checks verified actual project artwork.
- A broader 89-test launcher run has 10 failures/errors in Friends and DXMT
  tests; those same cases fail in the unchanged Git baseline. No fixes to those
  unrelated components are included here.

## English pack metadata and folder access (0.6.3)

Installed names and descriptions use the manifest header as an exact key into
the pack’s own `texts/en_US.lang`. Both normal and development packs, skin
packs and world templates use this lookup across Release and Preview. Literal
header text is preserved when no nonempty translation exists; a missing name
still falls back to the folder name. Language-file edits appear on the next
content refresh, and manifests remain unchanged.

The parser accepts UTF-8 (including a BOM), LF/CRLF lines, the first `=` as the
key/value separator, and translator comments after tab + `#` or `##`. Matching
is exact and case-sensitive. Additional `=` and single `#` characters in values
are preserved. Missing, unreadable, invalid or oversized language files leave
the pack visible with its manifest text. Reads are bounded to 8 MiB and remain
within the pack folder. Minecraft’s [localization format](https://learn.microsoft.com/en-us/minecraft/creator/documents/preparingrawtextforlocalization)
and [world-template naming guide](https://learn.microsoft.com/en-us/minecraft/creator/documents/createaworldtemplate)
describe the language strings and manifest keys.

Every Installed row has a separate folder button with a Finder tooltip and an
accessible name identifying the pack. The main row opens pack details; the
folder button opens the actual pack directory using the existing native Finder
action. Details now label that action **Open Pack Folder**.

Symlinked installed pack folders and pack-type directories are listed with a
Linked label. Names, descriptions and icons are read through the installed link
while record IDs and Finder actions retain the link’s profile/edition location.
Broken links are skipped. Linked entries are managed in Finder; Remove Pack is
disabled and the backend continues to reject removal through any symbolic link.

## Global skin packs

Custom geometry skin packs load only from Minecraft’s `premium_cache`, which the
game prunes on its own. **Installed > Global skin packs** keeps them in
`global-skin-packs/<pack UUID>/` in the launcher’s data folder (`pack/` holds the
files, `.source.json` the name, signature, geometry flag, on/off and editions).
Imports take a `.mcpack`, `.mcaddon`, `.zip` or folder with at least one skin
pack; other pack types are refused, and a UUID already in the library is replaced
only after the player confirms. Launcher Reset keeps the library.

Before each GDK Release or Preview launch, `launch-experiment.py` copies every
enabled pack for that edition into each Wine user’s
`AppData/Roaming/Minecraft Bedrock[ Preview]/premium_cache/skin_packs/<pack UUID>`
(the profile’s shared library for managed profiles). Copies are APFS clones or
plain copies, never links, and are replaced when missing or changed.
`.blockintosh-global-skins.json` beside them lists the folders the launcher
placed; only those are ever replaced or removed, so a pack turned off or removed
from the library leaves at the next launch and the player’s own folders, and any
pack UUID the player already has there, are left alone. Writing the game’s
`.lru.json` is off by default (`global-skins-setting --touch-lru on`), because its
format is inferred. The `premium_cache` location is the one players use on
Windows; UWP builds launch separately and are not covered.
