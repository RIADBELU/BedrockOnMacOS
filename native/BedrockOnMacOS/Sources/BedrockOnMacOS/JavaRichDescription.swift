import AppKit
import SwiftUI
import WebKit

/// Renders sanitized CommonMark/GFM and CurseForge HTML in a read-only, self-sizing view.
/// The outer launcher scroll view continues to own vertical scrolling.
struct JavaRichDescription: View {
    let html: String
    @Environment(\.colorScheme) private var colorScheme
    @State private var height: CGFloat = 80

    var body: some View {
        JavaDescriptionWebView(html: html, dark: colorScheme == .dark,
                               accent: cssAccent, height: $height)
            .frame(height: height)
            .frame(maxWidth: .infinity, alignment: .leading)
    }

    private var cssAccent: String {
        guard let rgb = NSColor(LauncherTheme.mint).usingColorSpace(.sRGB) else {
            return colorScheme == .dark ? "#a8ddc4" : "#245c40"
        }
        return String(format: "#%02x%02x%02x",
                      Int(rgb.redComponent * 255), Int(rgb.greenComponent * 255), Int(rgb.blueComponent * 255))
    }
}

private final class DescriptionWebView: WKWebView {
    override func scrollWheel(with event: NSEvent) {
        // Keep horizontal gestures available for wide tables/code while vertical gestures scroll
        // the surrounding SwiftUI page, not an independently scrolling document.
        if abs(event.scrollingDeltaY) >= abs(event.scrollingDeltaX) {
            nextResponder?.scrollWheel(with: event)
        } else {
            super.scrollWheel(with: event)
        }
    }
}

private struct JavaDescriptionWebView: NSViewRepresentable {
    let html: String
    let dark: Bool
    let accent: String
    @Binding var height: CGFloat

    func makeCoordinator() -> Coordinator { Coordinator(height: $height) }

    func makeNSView(context: Context) -> WKWebView {
        let configuration = WKWebViewConfiguration()
        configuration.websiteDataStore = .nonPersistent()
        configuration.defaultWebpagePreferences.allowsContentJavaScript = false
        // Only the launcher's isolated script can report geometry. Author scripts are never run.
        let controller = configuration.userContentController
        let world = WKContentWorld.world(name: "BlockintoshDescriptionLayout")
        controller.add(context.coordinator, contentWorld: world, name: "descriptionHeight")
        controller.addUserScript(WKUserScript(source: """
            (() => {
                const content = document.getElementById('project-description');
                if (!content) return;
                let previous = -1;
                const report = () => {
                    const height = Math.ceil(content.getBoundingClientRect().height);
                    if (height !== previous) {
                        previous = height;
                        window.webkit.messageHandlers.descriptionHeight.postMessage(height);
                    }
                };
                new ResizeObserver(report).observe(content);
                window.addEventListener('load', report);
                report();
            })();
            """, injectionTime: .atDocumentEnd, forMainFrameOnly: true, in: world))
        let view = DescriptionWebView(frame: .zero, configuration: configuration)
        view.setValue(false, forKey: "drawsBackground")
        view.underPageBackgroundColor = .clear
        view.navigationDelegate = context.coordinator
        view.allowsBackForwardNavigationGestures = false
        view.allowsMagnification = false
        return view
    }

    func updateNSView(_ view: WKWebView, context: Context) {
        context.coordinator.height = $height
        let document = page
        guard context.coordinator.document != document else { return }
        context.coordinator.document = document
        context.coordinator.allowInitialNavigation = true
        view.loadHTMLString(document, baseURL: nil)
    }

    static func dismantleNSView(_ view: WKWebView, coordinator: Coordinator) {
        view.stopLoading()
        view.navigationDelegate = nil
        view.configuration.userContentController.removeScriptMessageHandler(
            forName: "descriptionHeight", contentWorld: WKContentWorld.world(name: "BlockintoshDescriptionLayout"))
    }

    private var page: String {
        """
        <!doctype html>
        <html><head><meta charset="utf-8">
        <meta name="viewport" content="width=device-width, initial-scale=1">
        <meta http-equiv="Content-Security-Policy" content="default-src 'none'; img-src https:; style-src 'unsafe-inline'; base-uri 'none'; form-action 'none'; frame-src 'none'; object-src 'none'">
        <meta name="referrer" content="no-referrer">
        <style>
        :root { color-scheme: \(dark ? "dark" : "light"); --accent: \(accent); --border: \(dark ? "#ffffff25" : "#00000025"); --fill: \(dark ? "#ffffff0c" : "#00000008"); }
        html, body { background: transparent; color: \(dark ? "#f4f4f4" : "#202020"); margin: 0; padding: 0; font: 13px/1.6 -apple-system, BlinkMacSystemFont, sans-serif; }
        body { overflow-x: hidden; }
        #project-description { display: flow-root; overflow-wrap: anywhere; }
        h1,h2,h3,h4,h5,h6 { line-height: 1.28; margin: 1.15em 0 .5em; font-weight: 650; }
        h1 { font-size: 23px; } h2 { font-size: 19px; } h3 { font-size: 16px; } h4,h5,h6 { font-size: 14px; }
        p, ul, ol, blockquote, pre, table, details, figure, dl { margin: 0 0 1em; }
        #project-description > :first-child { margin-top: 0; }
        #project-description > :last-child { margin-bottom: 0; }
        a { color: var(--accent); text-decoration: underline; text-underline-offset: 2px; }
        ul,ol { padding-left: 1.65em; } li > ul, li > ol { margin: .25em 0; } li + li { margin-top: .25em; }
        img { max-width: 100%; height: auto !important; vertical-align: middle; border-radius: 4px; }
        p > img:only-child { display: block; }
        pre, code, kbd { font-family: ui-monospace, Menlo, monospace; font-size: .92em; }
        code, kbd { padding: .15em .35em; background: var(--fill); border-radius: 4px; }
        pre { padding: 12px; background: var(--fill); border: 1px solid var(--border); border-radius: 6px; overflow-x: auto; white-space: pre; }
        pre code { padding: 0; background: none; }
        blockquote { padding: .25em 0 .25em 1em; border-left: 3px solid var(--accent); }
        blockquote > :last-child { margin-bottom: 0; }
        table { display: block; max-width: 100%; overflow-x: auto; border-collapse: collapse; }
        th,td { padding: 7px 12px; border: 1px solid var(--border); } th { background: var(--fill); font-weight: 650; }
        hr { border: 0; border-top: 1px solid var(--border); margin: 1.2em 0; }
        details { border: 1px solid var(--border); border-radius: 6px; padding: 8px 12px; }
        summary { cursor: pointer; font-weight: 600; } details[open] summary { margin-bottom: .6em; }
        input[type=checkbox] { accent-color: var(--accent); }
        figure { margin-left: 0; margin-right: 0; } figcaption { opacity: .75; }
        </style></head><body><div id="project-description">\(html)</div></body></html>
        """
    }

    final class Coordinator: NSObject, WKScriptMessageHandler, WKNavigationDelegate {
        var height: Binding<CGFloat>
        var document: String?
        var allowInitialNavigation = true
        init(height: Binding<CGFloat>) { self.height = height }

        func userContentController(_ userContentController: WKUserContentController, didReceive message: WKScriptMessage) {
            guard message.frameInfo.isMainFrame, let value = message.body as? NSNumber else { return }
            let measured = CGFloat(value.doubleValue)
            guard measured.isFinite, measured >= 0 else { return }
            let newHeight = max(1, ceil(measured))
            if abs(height.wrappedValue - newHeight) > 0.5 {
                DispatchQueue.main.async { [weak self] in self?.height.wrappedValue = newHeight }
            }
        }

        func webView(_ webView: WKWebView, decidePolicyFor navigationAction: WKNavigationAction,
                     decisionHandler: @escaping (WKNavigationActionPolicy) -> Void) {
            let url = navigationAction.request.url
            if allowInitialNavigation, navigationAction.navigationType == .other,
               url?.scheme == "about" {
                allowInitialNavigation = false
                decisionHandler(.allow)
            } else if navigationAction.navigationType == .linkActivated, let url {
                if url.scheme == "about", url.fragment != nil {
                    decisionHandler(.allow)
                } else {
                    decisionHandler(.cancel)
                    if url.scheme == "https" { NSWorkspace.shared.open(url) }
                }
            } else {
                decisionHandler(.cancel)
            }
        }
    }
}
