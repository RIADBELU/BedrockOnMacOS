// Renders the disk image window's background (assets/dmg/background.tiff): a light backdrop, a line asking the player
// to drag the app to Applications, and an arrow between the two icon slots scripts/build-dmg.py places.
//
//   swift scripts/render-dmg-background.swift assets/dmg
//
// It writes background.png (660×400) and background@2x.png, then joins them into background.tiff with tiffutil, so
// Finder picks the sharp one on Retina displays. The layout constants match WINDOW and ICONS in scripts/build-dmg.py.
import AppKit

let width = 660.0, height = 400.0
let appCenter = CGPoint(x: 170, y: 200), applicationsCenter = CGPoint(x: 490, y: 200)   // top-left origin, as Finder's
let directory = URL(fileURLWithPath: CommandLine.arguments.count > 1 ? CommandLine.arguments[1] : ".")

func render(scale: Double) -> Data {
    let rep = NSBitmapImageRep(bitmapDataPlanes: nil, pixelsWide: Int(width * scale), pixelsHigh: Int(height * scale),
                               bitsPerSample: 8, samplesPerPixel: 4, hasAlpha: true, isPlanar: false,
                               colorSpaceName: .deviceRGB, bytesPerRow: 0, bitsPerPixel: 0)!
    rep.size = NSSize(width: width, height: height)
    NSGraphicsContext.saveGraphicsState()
    NSGraphicsContext.current = NSGraphicsContext(bitmapImageRep: rep)
    let g = NSGraphicsContext.current!.cgContext
    g.translateBy(x: 0, y: height); g.scaleBy(x: 1, y: -1)   // top-left origin

    // backdrop: a soft light gradient, light enough for Finder's dark icon labels in Light Mode
    let backdrop = CGGradient(colorsSpace: CGColorSpaceCreateDeviceRGB(), colors: [
        NSColor(srgbRed: 0.97, green: 0.98, blue: 0.97, alpha: 1).cgColor,
        NSColor(srgbRed: 0.90, green: 0.93, blue: 0.91, alpha: 1).cgColor] as CFArray, locations: [0, 1])!
    g.drawLinearGradient(backdrop, start: .zero, end: CGPoint(x: 0, y: height), options: [])

    // the instruction
    let paragraph = NSMutableParagraphStyle(); paragraph.alignment = .center
    let title = NSAttributedString(string: "Drag the app to Applications to install it", attributes: [
        .font: NSFont.systemFont(ofSize: 20, weight: .semibold),
        .foregroundColor: NSColor(srgbRed: 0.16, green: 0.19, blue: 0.17, alpha: 1), .paragraphStyle: paragraph])
    // NSString drawing expects a flipped context to be marked as one
    NSGraphicsContext.current = NSGraphicsContext(cgContext: g, flipped: true)
    title.draw(in: NSRect(x: 0, y: 52, width: width, height: 30))

    // the arrow between the two icons, in the launcher's green
    let green = NSColor(srgbRed: 0.24, green: 0.62, blue: 0.30, alpha: 1).cgColor
    let start = CGPoint(x: appCenter.x + 92, y: appCenter.y - 8), end = CGPoint(x: applicationsCenter.x - 92, y: applicationsCenter.y - 8)
    g.setStrokeColor(green); g.setFillColor(green)
    g.setLineWidth(7); g.setLineCap(.round)
    g.move(to: start); g.addLine(to: CGPoint(x: end.x - 16, y: end.y)); g.strokePath()
    g.move(to: CGPoint(x: end.x + 4, y: end.y)); g.addLine(to: CGPoint(x: end.x - 22, y: end.y - 17))
    g.addLine(to: CGPoint(x: end.x - 22, y: end.y + 17)); g.closePath(); g.fillPath()

    NSGraphicsContext.restoreGraphicsState()
    return rep.representation(using: .png, properties: [:])!
}

let one = directory.appendingPathComponent("background.png"), two = directory.appendingPathComponent("background@2x.png")
try render(scale: 1).write(to: one)
try render(scale: 2).write(to: two)
let tiffutil = Process()
tiffutil.executableURL = URL(fileURLWithPath: "/usr/bin/tiffutil")
tiffutil.arguments = ["-cathidpicheck", one.path, two.path, "-out", directory.appendingPathComponent("background.tiff").path]
try tiffutil.run(); tiffutil.waitUntilExit()
try FileManager.default.removeItem(at: one); try FileManager.default.removeItem(at: two)
exit(tiffutil.terminationStatus)
