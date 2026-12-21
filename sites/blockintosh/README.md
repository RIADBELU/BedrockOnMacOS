# Blockintosh public website

Buildless static HTML, CSS, and JavaScript for cPanel hosting. No application server, analytics, public repository, or external fonts required.

## Pages

- `index.html`: landing page, white app icon, image cards linking to their own pages, and the supplied real launcher screenshot. The pixel apple SVG appears only in the navbar and footer.
- `features.html`: feature overview linking to ten dedicated feature pages.
- `feature-native.html`, `feature-worlds.html`, `feature-addons.html`, `feature-friends.html`: feature details.
- `feature-java.html`, `feature-ios.html`, `feature-games.html`: Java Edition, Minecraft for iOS, and Dungeons, Dungeons II and Legends.
- `feature-performance.html`: background FPS, battery saver, heat, MetalFX and caches.
- `feature-enhancements.html`, `feature-controllers.html`: optional client mods/shaders and controller setup/navigation.
- `forum.html`: community topics from the public releases repository's GitHub issues (`forum.js`, `forum.css`); new topics are reviewed and published on GitHub.
- `changelog.html`: live release history from `updates/appcast.xml`.
- `docs.html`: requirements, installation, accounts/builds, the settings guide's sections, profiles, backups, add-ons, updates, and troubleshooting.
- `settings.html`: the Settings guide, built from `docs/settings.md` by `build.py`'s small Markdown converter (sections, headings, lists, tables, bold, code and links; links to other `.md` files become plain text). Edit the Markdown, not the page.
- `faq.html`: common beta questions.

`build.py` owns the common HTML shell and page content. After changes, regenerate pages with `python3 sites/blockintosh/build.py` from the repository root. CSS and JavaScript are edited directly in `dist/`.

## Current refresh and screenshots

The local refresh reflects 0.7.1 beta build 85: Java Edition, Minecraft for iOS,
Blockintosh Intel, controllers in every game, the performance and heat settings,
Blockintosh Wine 9.0 and FEX's macOS 27 requirement, in the home page's What's New
card, the feature pages, the download panel, the guide, the Settings guide and the
FAQ. Upload it once build 85 is published, not before.

`feature-java.webp`, `feature-ios.webp`, `feature-games.webp` and
`feature-performance.png` are the launcher's own artwork (`java-key-art.webp`,
`ios-edition-art.webp`, `dungeons2-key-art.webp` and `windows10-edition-art.png` in
its `Resources`). The Play capture on the home page is still 0.7.0's.

The home hero plays `assets/hero-cherry-blossom.mp4` (poster
`hero-cherry-blossom-poster.jpg`; paused when the visitor prefers reduced motion).
`.hero-scrim` darkens it behind the copy and toward the page so the logo,
headline and button stay readable; keep it when changing the footage.

`screenshots.json` assigns supplied images to named slots across the site. Pending
slots use the documented existing artwork or omit the detail figure. Setting a
slot's `src` to a nonexistent image stops the build. The supplied Play, Add-ons, Enhancements and Friends images are integrated.
The controller demo is a trimmed, full-frame 1280 × 720 GIF that autoplays
in cards and on the controller page without a play button. Worlds and Runtime are optional future captures.

The screenshot pass and responsive checks are complete. A fresh cPanel ZIP is
prepared locally; the source MOV is preserved in assets but excluded from the ZIP.

The visual direction retains the supplied CheatBreaker reference's centered composition, dotted background, rounded inset cards, and mint Blockintosh palette. The footer links to the server hosting partner, Voltra.gg (`PARTNER` in `build.py`, the launcher's own link), and to the public source repository; other repository links are limited to the public releases repository. Attached artwork is copied unchanged.

## Preview and validation

From the repository root:

```sh
python3 sites/blockintosh/build.py
python3 sites/blockintosh/check.py
node --check sites/blockintosh/dist/app.js
node sites/blockintosh/test-release-urls.cjs
python3 -m http.server 4173 --directory sites/blockintosh/dist
```

Visit http://localhost:4173. Public archive and release-note links use HTTPS; GitHub permissions remain unchanged.

## Browser icons and link embeds

Every page uses the exact supplied `assets/blockintosh-icon.png` for compact
link-preview images. The head includes Open Graph image metadata, absolute
production URLs, page-specific canonical URLs and a compact `summary` card.
Preview layout is ultimately chosen by the receiving app.

`build-brand-assets.py` uses macOS `sips` to resize that same image into
16/32/48px PNG favicons, a root ICO and a 180px touch icon. Artwork, colors and
background are preserved. Run it before `build.py` after replacing the app icon.
Include the root `favicon.ico` and icon assets in the upload ZIP.

## Release data

Both changelog and download buttons use the public `blockintosh-releases/main/updates/appcast.xml` feed on raw.githubusercontent.com. There is no separate hand-maintained website changelog. The reader supports Sparkle version metadata on items or enclosures, sorts builds newest first, and excludes future-dated or non-macOS items. It does not silently offer an older download if the latest entry has an unusable archive URL.

For release notes it prefers the structured JSON sidecar emitted by `scripts/sparkle-appcast.py` beside the HTML notes. The public feed and sidecar host supports cross-origin reads. It falls back to sanitized linked HTML, plain Markdown, or inline RSS descriptions. Feed content is rendered as data; scripts, embeds, event handlers, unsafe links, and private-repository links are not inserted into the page. The web page does not verify Sparkle signatures; the launcher handles update verification.

When the feed is missing, malformed, empty, or unreachable, the website shows an honest empty/unavailable state. No fixture news or fake downloads are bundled.

The feed lists Sparkle's zip. From build 85 the download buttons offer the disk images published beside it instead (`diskImages` in `app.js`): Apple Silicon, and Blockintosh Intel in the download panel. The homepage feature highlights are a static overview; release history and download selection continue to come from the published feed.

## cPanel upload

See [CPANEL.md](CPANEL.md). Upload the **contents** of `dist/` to the subdomain's dedicated document root. Include `.htaccess` and all `.html` pages, not just the homepage. Preserve the server's `updates/` directory across page deployments. The upload ZIP contains only public static assets, not private repository sources or this generator.

## Responsive layout

Phone layouts use single-column cards, full-width primary actions, compact spacing, and larger touch targets. Tablet layouts pair cards and turn an odd last card into a horizontal feature. Documentation navigation scrolls within its own row. The menu collapses below 951px and resets when returning to desktop. Discord uses the direct `https://discord.gg/GhkEQ6zz9R` invite in navigation, footer, and homepage actions. Launcher and controller cards preserve the full, sharp foreground image over an enlarged, blurred copy with a dark overlay; gameplay cards retain their existing presentation.
