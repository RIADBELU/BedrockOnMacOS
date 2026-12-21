# Blockintosh 0.7.1 Beta · Build 85

0.7.1-beta build 85: Minecraft: Java Edition and Minecraft for iOS (experimental) run natively on your Mac, Blockintosh Intel brings Bedrock to Intel Macs, many more controllers work, games run cooler and start sooner, and a launch that fails says why and offers the fix. FEX now needs macOS 27.

## What's new since build 84?

Two new games, an app for Intel Macs, and a lot of work on heat, memory and launches that fail. If you play on FEX, read the requirements below first: FEX now needs macOS 27.

- Minecraft: Java Edition, natively on your Mac. It runs on Java (Azul Zulu, downloaded for you) without Wine, with OpenGL 4.6 on Metal through WineMetalGL. Make installations of any release, snapshot or old version, sign in with the Microsoft account that owns Java Edition, and keep playing your Prism Launcher, MultiMC, Modrinth App, CurseForge and Minecraft Launcher instances in their own folders.

- Minecraft for iOS, running natively on Apple silicon with Metal, as an experiment. Blockintosh walks you through getting your own copy with your Apple Account. It isn't included.

- Blockintosh Intel, a separate app for Intel Macs on macOS 15 or later (experimental). It plays Bedrock with DXVK on any Intel Mac GPU, or VKD3D-Proton on an AMD Radeon GPU, and Java Edition with Apple's OpenGL. FEX, GPTK, Mullion, MetalFX, ray tracing, DLSS, Windows 10 Edition and the iOS edition need Apple silicon.

- Controllers work in Dungeons, Dungeons II, Legends and Windows 10 Edition as well as Bedrock, with many more pads.

- Games start sooner, can be canceled while they start, and have a Stop button while they're open.

- Blockintosh Wine 9.0 on both FEX and Rosetta, with Apple's GPTK 4 beta 4. GPTK 4 is also a renderer on FEX now (experimental).

## Java Edition

- Vanilla, Fabric, Quilt, Forge and NeoForge. Blockintosh runs the Forge and NeoForge install steps itself and never runs their installers.

- Modpacks. New installation can start from a Modrinth or CurseForge modpack, searched in the launcher or opened from a .mrpack or CurseForge .zip. A file whose author only allows downloads on CurseForge's site is listed with its page, so you can add it by hand.

- Mods, resource packs and shader packs install from Modrinth or CurseForge, and Sodium and Iris are a switch away on Fabric, Quilt and NeoForge.

- Shader packs get their full features with WineMetalGL. Packs that turn features off on a Mac, such as Complementary's colored lighting, now keep them on.

- A choice of renderer for each installation, in Java Edition's Settings tab: WineMetalGL, Minecraft's own Vulkan (26.2 and later; Mojang still calls it experimental) or Apple's OpenGL.

- The Play page has the newest release's patch notes. In the classic look it also shows your playtime, installations with their own Play buttons, and recent servers: click one to start the game and join it.

- Settings for memory, your own Java for each version, Java arguments, environment variables, the game window and commands to run before, around and after the game. An installation's own settings win.

## Minecraft for iOS (experimental)

- Turn on "iOS edition (Blockintosh Native)" under Experimental in Bedrock Edition's Settings tab, then choose iOS under Install a build. The launcher installs ipsw (blacktop's tool, from Homebrew), downloads the newest Minecraft for iOS your account owns, decrypts it on this Mac and adds it to your library. Your administrator password goes only to macOS, and your Apple Account sign-in only to ipsw. Already have a decrypted copy? Add it instead.

- If Minecraft was bought by someone else in your Family Sharing group, the launcher says how they can sign in for the download.

- It runs without Wine, through PearRuntime, at your Mac's real resolution, and follows window resizes and full screen. Keyboard and mouse work like a Mac game, and VSync and the frame limit in Settings apply to it. It's the mobile edition, so its worlds are kept apart from your Windows builds, and LeviLamina, BetterRTX and DLL injection don't apply.

## Performance and heat

- New players start on Mullion, with MetalFX upscaling at 1.5x and ray tracing and DLSS off, because those two can take hundreds of megabytes of memory even at the main menu. If you're updating, your profiles keep the graphics settings and defaults they had.

- Games drop to 30 FPS while you use another app, then return to full speed when you switch back. Set the limit from 15 to 60 FPS in General settings, or turn it off.

- Battery saver caps games at 30 or 60 FPS on battery, or always. Lower FPS when hot, on by default, eases games to 30 to 45 FPS while your Mac is hot or in Low Power Mode.

- Minecraft starts in full screen, and fills a display with a camera housing. Turn off Start in full screen in General settings to start in a window.

- On our test Mac, from the second launch on, Minecraft's Windows builds reach their window in about 8 seconds instead of 14, Dungeons in 13.5 instead of 19, Dungeons II in 11 and Legends in 10.

- On FEX with ray tracing on, DLSS Performance no longer caps the game at 60 FPS, and a MetalFX upscaling factor you picked is kept instead of being replaced by DLSS.

- The launcher uses less CPU and power: it no longer redraws on every frame, and it checks on things less often while a game runs.

- Storage & caches in General settings shows what Minecraft's shader caches, unfinished downloads, old logs and other caches take up, and clears each one. Worlds, settings, sign-ins and builds are never touched.

## When something goes wrong

- A failed launch says why in plain words and offers the fix, such as Repair Windows Environment, Sign In Again or Install Rosetta, instead of "exit 53".

- A profile whose Windows setup stopped partway, or whose Windows files are damaged, repairs itself on the next launch. Worlds, add-ons, skins, settings and sign-ins are kept. You can also repair it yourself, under Game files in Bedrock Edition's Settings tab.

- When Microsoft refuses a download because your account has too many devices, Blockintosh says so and opens the page where you can remove one.

- Locked buttons and settings say why they're locked, and buttons respond to the first click.

## Launcher and settings

- Every game has its own Settings tab, and General settings keeps only what belongs to the launcher. Every option says what it does and what it needs, and many have a longer explanation under More about this.

- While a game starts, Play is a red Cancel that stops the launch wherever it is. While it's open, it's a red Stop.

- Notifications are a bell, which rings for a new version and has an Update button for it in its panel.

- The launcher opens on the game and page you left it on. The new look has a matching theme button, a pointing-hand cursor and tabs that slide and no longer wrap.

- Discord shows every game you play from Blockintosh, not only Bedrock.

- One Microsoft sign-in for the Store and Xbox is still the default. If you use different accounts for them, you can turn that off and sign in to each separately, in General settings.

- Blockintosh now comes on a disk image: open it and drag the app to Applications.

- A link to Voltra.gg, our server hosting partner, for anyone who needs a Minecraft server.

## Bedrock Edition

- Installing a newer build offers to switch your profile to it, so Realms stop refusing the old one.

- World and structure exports open a save window again in current Minecraft builds (#39).

- Global skin packs. Import a custom skin pack once, under Add-ons → Installed, and Blockintosh puts it back into every profile at each launch, so the game no longer loses it.

- DLL injection can get Latite and Flarial from their own release pages, checked against the hash each client publishes, and tells you when there's an update.

- Client DLLs such as Vesper no longer hang Minecraft as it starts (#37), and their menus draw on GPTK with DirectX 12. Latite works on the Minecraft versions it supports, without its plugin market and scripting. If a client still doesn't show, try the new DirectX 11 setting; ray tracing, DLSS, MetalFX and shader packs are off while it's on.

- Windows 10 Edition: typing reaches the world name, seed and chat fields, and the HUD stays inside the window.

- The camera is steadier when you play on a trackpad.

- Bedrock changelogs show the day Mojang posted them.

- Minecraft starts again on a Mac whose home folder name ends in a period or a space.

## Dungeons, Dungeons II and Legends

- A Manage installation tab shows where the game is and lets you locate it, change its folder, download or uninstall it.

- No Steam yet? Set Up Steam installs Steam for Windows for you. Sign in and install your game there, and it shows up as Play in Blockintosh by itself.

- Uninstall mods from their page. The files are kept in Blockintosh's removed-mods folder in case you want them back, and your game folder isn't touched.

- Dungeons II mods made for an earlier version of the game no longer crash it. Blockintosh checks each mod before you play, leaves out any that would, and marks them NEEDS UPDATE on the Installed tab with the reason.

## Controllers

- Minecraft Dungeons, Dungeons II, Legends (Steam copies included) and Windows 10 Edition builds get the same controller setup as Bedrock.

- Pads macOS sees but games never did, such as some 8BitDo models, now show up. The community controller database adds about 200 more, OpenJoystickDriver's virtual pads are picked up, and you can add your own mappings.

- Nintendo Switch controllers work as an Xbox pad by button position, so the bottom face button is A, as the games' prompts show it.

## Requirements

FEX now needs macOS 27 or later, like GPTK 4. Before macOS 27, Blockintosh plays on Rosetta instead, a profile set to GPTK 4 plays on GPTK 3, and your worlds and add-ons are the same on both. Rosetta gameplay needs Rosetta installed.

The launcher needs macOS 15 or later on Apple silicon, or on an Intel Mac with Blockintosh Intel. On Rosetta, Mullion needs macOS 15 and GPTK 3 needs macOS 15.4.

You need your own Minecraft: for Windows from the Microsoft Store for Bedrock, a Microsoft account that owns Java Edition, and your own copy of Dungeons, Dungeons II or Legends from the Microsoft Store, Xbox Game Pass or Steam. The iOS edition needs Homebrew and your own Minecraft for iOS on your Apple Account. Minecraft isn't included.

## How it plays

Minecraft Bedrock plays stably across supported Macs on both Rosetta and FEX: singleplayer, Vibrant Visuals, Xbox sign-in, servers, Realms and joining friends all work. The iOS edition is new. It has been played with Minecraft 1.26.62, in worlds and menus, windowed and in full screen, in Fancy and Vibrant Visuals.

## Known issues

- Marketplace only lets you get free content. Purchases aren't available.

- Xbox achievements are still a work in progress.

- Some Windows 10 Edition builds only start on Rosetta with GPTK. If one won't launch, switch to Rosetta and pick GPTK 4 or GPTK 3 in Bedrock Edition's Settings tab.

- Windows 10 Edition 0.16 through 1.0.0.16 have no mouse support. That's in the game itself, and there's no fix yet; use a controller or the keyboard.

- Java Edition 1.12.2 and older always play with Apple's OpenGL, and mods that draw with OpenGL can fail on Vulkan.

- After a resize or a full screen change, the iOS edition rebuilds its graphics, so the picture can pause for a moment. With VSync off it runs at your display's rate for a few seconds after leaving full screen.

## Beta notes

Still a beta. Java Edition, the iOS edition and Blockintosh Intel are new here, so expect rough edges and send us the launch log in Discord. Back up important worlds before changing builds, runtimes or client mods.
