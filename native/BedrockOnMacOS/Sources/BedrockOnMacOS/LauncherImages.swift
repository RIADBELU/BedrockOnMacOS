import AppKit
import ImageIO
import SwiftUI

// Bounded file cache for local artwork and signed-in account pictures.
enum LauncherImages {
    private static let cache: NSCache<NSString, NSImage> = {
        let value = NSCache<NSString, NSImage>(); value.countLimit = 64
        value.totalCostLimit = 48 * 1024 * 1024; return value
    }()
    private static let artworkPaths = NSCache<NSString, NSString>()
    /// Folders found to have no artwork, and when: views ask on every redraw, and listing a game's asset folder each
    /// time was main-thread disk work. Checked again after a minute, in case the build's files changed.
    private static let missingArtwork = NSCache<NSString, NSDate>()
    private static func knownMissing(_ key: String) -> Bool {
        guard let checked = missingArtwork.object(forKey: key as NSString) else { return false }
        return Date().timeIntervalSince(checked as Date) < 60
    }
    private static let assets = NSCache<NSString, NSImage>()
    static func asset(_ asset: LauncherAsset) -> NSImage? {
        let key = asset.rawValue as NSString
        if let image = assets.object(forKey: key) { return image }
        guard let url = Bundle.main.resourceURL?.appendingPathComponent(asset.rawValue),
              let image = NSImage(contentsOf: url) else { return nil }
        assets.setObject(image, forKey: key)
        return image
    }
    static var defaultBackgroundPath: String? {
        guard let url = Bundle.main.resourceURL?.appendingPathComponent("launcher-default-background.png"),
              FileManager.default.fileExists(atPath: url.path) else { return nil }
        return url.path
    }
    /// A wide, full-resolution banner for the Play tab's hero: the game's own 3840×1200 Realms banner
    /// (Realms_Default_Thumbnail_3840, an in-game landscape) from this build, else from another installed build, since
    /// the menu art (background-main) is 960 pixels wide and blurs at that size. Nil when no build has one.
    static func heroArtworkPath(_ buildPath: String?, installed: [String]) -> String? {
        for candidate in ([buildPath].compactMap { $0 } + installed) where !candidate.isEmpty {
            let key = ("hero:" + candidate) as NSString
            if let cached = artworkPaths.object(forKey: key) { return cached as String }
            if knownMissing(key as String) { continue }
            let directory = URL(fileURLWithPath: candidate).appendingPathComponent("data/gui/dist/hbui/assets")
            if let files = try? FileManager.default.contentsOfDirectory(atPath: directory.path),
               let name = files.sorted().first(where: { $0.hasPrefix("Realms_Default_Thumbnail_3840-") && $0.hasSuffix(".jpg") }) {
                let path = directory.appendingPathComponent(name).path
                artworkPaths.setObject(path as NSString, forKey: key)
                return path
            }
            missingArtwork.setObject(NSDate(), forKey: key)
        }
        return nil
    }
    static func gameArtworkPath(_ buildPath: String) -> String? {
        if let cached = artworkPaths.object(forKey: buildPath as NSString) { return cached as String }
        if knownMissing(buildPath) { return nil }
        let build = URL(fileURLWithPath: buildPath)
        let directory = build.appendingPathComponent("data/gui/dist/hbui/assets")
        let path: String
        if let files = try? FileManager.default.contentsOfDirectory(atPath: directory.path),
           let name = files.sorted().first(where: { $0.hasPrefix("background-main-") && $0.hasSuffix(".png") }) {
            path = directory.appendingPathComponent(name).path
        } else if FileManager.default.fileExists(atPath: build.appendingPathComponent(".blockintosh-uwp.json").path),
                  let url = Bundle.main.resourceURL?.appendingPathComponent(LauncherAsset.windows10Art.rawValue),
                  FileManager.default.fileExists(atPath: url.path) {
            // Windows 10 Edition builds ship no menu art of their own.
            path = url.path
        } else if InstalledBuild.isIOSFolder(build),
                  let url = Bundle.main.resourceURL?.appendingPathComponent(LauncherAsset.iosArt.rawValue),
                  FileManager.default.fileExists(atPath: url.path) {
            // The iOS edition's kept copies are an IPA, not an unpacked game: Blockintosh's own art.
            path = url.path
        } else {
            missingArtwork.setObject(NSDate(), forKey: buildPath as NSString)
            return nil
        }
        artworkPaths.setObject(path as NSString, forKey: buildPath as NSString)
        return path
    }
    static func load(_ path: String, skin: Bool = false) -> NSImage? {
        let url = URL(fileURLWithPath: path)
        guard let attributes = try? FileManager.default.attributesOfItem(atPath: path),
              attributes[.type] as? FileAttributeType == .typeRegular,
              let bytes = attributes[.size] as? NSNumber, bytes.intValue > 0, bytes.intValue <= 8 * 1024 * 1024 else { return nil }
        let modified = (attributes[.modificationDate] as? Date)?.timeIntervalSinceReferenceDate ?? 0
        let key = "\(path):\(modified):\(bytes):\(skin)" as NSString
        if let image = cache.object(forKey: key) { return image }
        guard let source = CGImageSourceCreateWithURL(url as CFURL, nil),
              let info = CGImageSourceCopyPropertiesAtIndex(source, 0, nil) as? [CFString: Any],
              let width = info[kCGImagePropertyPixelWidth] as? Int,
              let height = info[kCGImagePropertyPixelHeight] as? Int,
              width > 0, height > 0, width <= 4096, height <= 4096,
              let cgImage = CGImageSourceCreateImageAtIndex(source, 0, nil) else { return nil }
        let display: CGImage
        if skin {
            guard [64, 128, 256].contains(width), height == width || height == width / 2 else { return nil }
            let unit = width / 8
            guard let face = cgImage.cropping(to: CGRect(x: unit, y: unit, width: unit, height: unit)),
                  let overlay = cgImage.cropping(to: CGRect(x: unit * 5, y: unit, width: unit, height: unit)),
                  let context = CGContext(data: nil, width: unit, height: unit, bitsPerComponent: 8, bytesPerRow: 0,
                                          space: CGColorSpaceCreateDeviceRGB(), bitmapInfo: CGImageAlphaInfo.premultipliedLast.rawValue) else { return nil }
            let rect = CGRect(x: 0, y: 0, width: unit, height: unit)
            context.draw(face, in: rect)
            context.draw(overlay, in: rect)
            guard let composed = context.makeImage() else { return nil }
            display = composed
        } else { display = cgImage }
        let image = NSImage(cgImage: display, size: NSSize(width: display.width, height: display.height))
        cache.setObject(image, forKey: key, cost: display.width * display.height * 4)
        return image
    }
}

enum LauncherAsset: String, CaseIterable {
    case navigationLogo = "bedrock-icon.svg"
    case minecraftLogo = "minecraft-logo.svg"
    case previewLogo = "minecraft-preview.webp"
    case minecraftBlock = "minecraft-block.png"
    case worldsBlock = "worlds-block.png"
    case modsCardBackground = "mods-card-background.png"
    case worldsCardBackground = "worlds-card-background.png"
    case windows10Art = "windows10-edition-art.png"
    /// The iOS edition's build artwork (Blockintosh Native)
    case iosArt = "ios-edition-art.webp"
    case bedrockSidebarBlock = "bedrock-sidebar-block.png"
    case dungeonsBlock = "dungeons-block.png"
    case dungeons2Block = "dungeons2-block.png"
    case dungeonsKeyArt = "dungeons-key-art.webp"
    case dungeons2KeyArt = "dungeons2-key-art.webp"
    case legendsBlock = "legends-block.png"
    case legendsKeyArt = "legends-key-art.webp"
    /// The Microsoft Store listing's hero art (without a title) for Minecraft: Java & Bedrock Edition for PC (9NXP44L49SHJ)
    case javaKeyArt = "java-key-art.webp"
    /// Java Edition's Discord news card: Discord's own key visual (logo and characters on blurple)
    case discordCard = "discord-card.webp"
    /// The new UI's Editor button: an 8×8 pixel pencil, drawn as a template
    case editorPencil = "editor-pencil.png"
    /// The new UI's notifications button: a 9×9 pixel bell, drawn as a template
    case notificationBell = "notification-bell.png"
    /// The new UI's theme button: Streamline's 20×20 pixel painting palette (CC BY 4.0, THIRD_PARTY_NOTICES.md), a template
    case themePalette = "theme-palette.png"
    /// The new UI's delete button on the Dungeons, Dungeons II and Legends pages: a 9×9 pixel trash can, a template
    case deleteTrash = "delete-trash.png"
    /// Our hosting partner Voltra.gg's logo (VoltraPartner.swift)
    case voltraMark = "voltra-mark.svg"
}

struct LauncherAssetImage: View {
    let asset: LauncherAsset
    var template = false
    init(_ asset: LauncherAsset, template: Bool = false) { self.asset = asset; self.template = template }
    var body: some View {
        Group {
            if let image = LauncherImages.asset(asset) {
                Image(nsImage: image).renderingMode(template ? .template : .original).resizable().scaledToFit()
            } else { Color.clear }
        }.accessibilityHidden(true)
    }
}

struct BuildWordmark: View {
    let edition: String
    var body: some View {
        LauncherAssetImage(edition == "preview" ? .previewLogo : .minecraftLogo)
    }
}

struct PlayerPortrait: View {
    let name: String
    var imagePath: String? = nil
    var skin = false
    var size: CGFloat = 40
    var online = false
    var body: some View {
        ZStack(alignment: .bottomTrailing) {
            ZStack {
                Circle().fill(LauncherTheme.surface)
                if let path = imagePath, let image = LauncherImages.load(path, skin: skin) {
                    Image(nsImage: image).resizable().interpolation(skin ? .none : .high).scaledToFill()
                } else {
                    Text(String(name.prefix(1)).uppercased()).font(.system(size: size * 0.34, weight: .heavy))
                        .foregroundStyle(LauncherTheme.mint.opacity(0.8))
                }
            }.frame(width: size * 0.77, height: size * 0.77).clipShape(Circle()).padding(size * 0.115)
                .background(LauncherTheme.frame, in: Circle())
            if online {
                Circle().fill(LauncherTheme.mint).frame(width: size * 0.14, height: size * 0.14)
                    .overlay(Circle().stroke(LauncherTheme.frame, lineWidth: 1.5)).offset(x: -size * 0.12, y: -size * 0.12)
            }
        }.frame(width: size, height: size).accessibilityHidden(true)
    }
}

struct FriendPortrait: View {
    let name: String
    let imageURL: String?
    var size: CGFloat = 30

    var body: some View {
        // Public Xbox CDN URL validated by the backend; no account tokens.
        AsyncImage(url: imageURL.flatMap { URL(string: $0) }) { phase in
            if let image = phase.image {
                image.resizable().scaledToFill()
            } else {
                ZStack {
                    LauncherTheme.surface
                    Text(String(name.prefix(1)).uppercased())
                        .font(.system(size: size * 0.4, weight: .bold))
                        .foregroundStyle(LauncherTheme.muted)
                }
            }
        }
        .frame(width: size, height: size)
        .clipShape(RoundedRectangle(cornerRadius: LauncherLook.radius(8, 4), style: .continuous))
        .accessibilityHidden(true)
    }
}

struct MinecraftArtwork: View {
    var buildPath: String? = nil
    var violet = false
    var body: some View {
        GeometryReader { geometry in
            ZStack {
                if let buildPath, let path = LauncherImages.gameArtworkPath(buildPath), let image = LauncherImages.load(path) {
                    // scaledToFill reaches past the clip for clicks: the shape keeps them to the frame
                    Image(nsImage: image).resizable().scaledToFill()
                        .frame(width: geometry.size.width, height: geometry.size.height).clipped().contentShape(Rectangle())
                    (violet ? LauncherTheme.blue : Color.black).opacity(violet ? 0.48 : 0.22)
                } else { BlockLandscape(violet: violet) }
            }
        }.accessibilityHidden(true)
    }
}
