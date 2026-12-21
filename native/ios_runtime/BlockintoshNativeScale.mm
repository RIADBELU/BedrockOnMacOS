// Blockintosh Native: Minecraft for iOS renders at the Mac's real resolution.
//
// Mac Catalyst shows an iPad app at 77%: its scene view (UINSSceneView) maps 1.3 iPad points to each Mac point, so a
// 1676x739 window gave the game a 2177x960 screen, which it rendered and macOS then scaled down (composited). This
// sets the scene view's fixed scale factor to 1, so the game's screen is the window in Mac points, rendered at the
// display's backing scale: full resolution on the display, presented directly. Catalyst sets the factor again on
// full screen changes, so every later setting is kept at 1 too. Minecraft sizes its UI from the
// resolution, so the layout looks the same. At the menu in full screen on a 1920x1080 display: 2494x1403 became
// 1920x1080, Metal memory 652 MB became 488 MB, GPU time 7.5 ms became 4.8 ms a frame.
//
// On by default; BOM_NATIVE_SCALE=0 keeps Catalyst's 77%.
#import <Foundation/Foundation.h>
#import <objc/message.h>
#import <objc/runtime.h>
#import "PearRuntime.h"

static SEL gGetFactor, gSetFactor, gSetNeedsLayout;

/// Gives a scene view a 1:1 scale, and lays it out again so the scene takes its new size.
static void BOMNativeScale(id sceneView) {
    double factor = ((double (*)(id, SEL))objc_msgSend)(sceneView, gGetFactor);
    if (factor == 1.0) return;
    ((void (*)(id, SEL, double))objc_msgSend)(sceneView, gSetFactor, 1.0);
    ((void (*)(id, SEL, BOOL))objc_msgSend)(sceneView, gSetNeedsLayout, YES);
    PearLog(@"[Blockintosh][scale] the game renders at the display's resolution (was %.2f iPad points a point)",
            factor == 0 ? 1 / 0.77 : 1 / factor);
}

/// Scene views already in the app's windows.
static void BOMScaleExistingSceneViews(Class sceneClass) {
    Class appClass = NSClassFromString(@"NSApplication");
    id app = [appClass respondsToSelector:@selector(sharedApplication)] ? ((id (*)(id, SEL))objc_msgSend)(appClass, @selector(sharedApplication)) : nil;
    if (![app respondsToSelector:@selector(windows)]) return;
    for (id window in ((NSArray *(*)(id, SEL))objc_msgSend)(app, @selector(windows))) {
        id content = ((id (*)(id, SEL))objc_msgSend)(window, NSSelectorFromString(@"contentView"));
        for (id view in content ? ((NSArray *(*)(id, SEL))objc_msgSend)(content, NSSelectorFromString(@"subviews")) : @[]) {
            if ([view isKindOfClass:sceneClass]) BOMNativeScale(view);
        }
    }
}

__attribute__((constructor)) static void BOMNativeScaleInit(void) {
    const char *setting = getenv("BOM_NATIVE_SCALE");
    if (setting && strcmp(setting, "0") == 0) return;
    dispatch_async(dispatch_get_main_queue(), ^{
        Class sceneClass = objc_getClass("UINSSceneView");
        gGetFactor = NSSelectorFromString(@"fixedSceneToSceneViewScaleFactor");
        gSetFactor = NSSelectorFromString(@"setFixedSceneToSceneViewScaleFactor:");
        gSetNeedsLayout = NSSelectorFromString(@"setNeedsLayout:");
        SEL moved = NSSelectorFromString(@"viewDidMoveToWindow");
        Method method = sceneClass ? class_getInstanceMethod(sceneClass, moved) : NULL;
        if (!method || !class_getInstanceMethod(sceneClass, gGetFactor) || !class_getInstanceMethod(sceneClass, gSetFactor)) {
            PearLog(@"[Blockintosh][scale] the scene view's scale isn't available; keeping Catalyst's");
            return;
        }
        // Catalyst sets the factor back (on full screen changes, for one): whatever it sets, the scale stays 1:1.
        Method setter = class_getInstanceMethod(sceneClass, gSetFactor);
        IMP originalSetter = method_getImplementation(setter);
        method_setImplementation(setter, imp_implementationWithBlock(^(id self, double factor) {
            if (factor != 1.0 && getenv("BOM_DIAGNOSTICS")) PearLog(@"[Blockintosh][scale] kept 1:1 (asked for %.2f)", factor);
            ((void (*)(id, SEL, double))originalSetter)(self, gSetFactor, 1.0);
        }));
        // Every scene view as it joins a window (the game's, and any later one)...
        IMP original = method_getImplementation(method);
        method_setImplementation(method, imp_implementationWithBlock(^(id self) {
            ((void (*)(id, SEL))original)(self, moved);
            BOMNativeScale(self);
        }));
        // ...and those already there.
        BOMScaleExistingSceneViews(sceneClass);
    });
}
