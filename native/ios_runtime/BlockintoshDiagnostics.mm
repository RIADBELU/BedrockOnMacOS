// Blockintosh Native diagnostics, built into Blockintosh's PearRuntime and idle unless asked for.
//
// BOM_DIAGNOSTICS=1 logs app and scene lifecycle notifications, memory warnings, full screen changes and the
// UIScreen metrics the game sees at each, to PearRuntime's log.
//
// BOM_SCRIPT drives the game in-process for reproducing problems without anyone clicking: semicolon-separated
// "<seconds>:<action>" steps, timed from launch. Actions:
//   tap:<x>,<y>     a touch at that point, as fractions of the window (0.5,0.5 is the centre)
//   hide / unhide   NSApplication hide: and unhide: (the app resigns and regains active, as when clicking away)
//   resize:<w>,<h>  resizes the game's window to that many points, as a live resize
//   fullscreen      toggles the main window's full screen
//   cycle           the app delegate's resign-active then become-active
//   layers          logs the game's Metal layers and whether they wait for VSync
//   mark:<text>     writes a marker line to the log
#import <Foundation/Foundation.h>
#import <UIKit/UIKit.h>
#import <objc/message.h>
#import <os/proc.h>
#import "PearRuntime.h"

void PearSynthesizeTouch(BOOL down, CGFloat nx, CGFloat ny);

static id BOMApplication(void) {
    Class cls = NSClassFromString(@"NSApplication");
    return [cls respondsToSelector:@selector(sharedApplication)]
        ? ((id (*)(id, SEL))objc_msgSend)(cls, @selector(sharedApplication)) : nil;
}

static void BOMLogState(NSString *event) {
    UIScreen *screen = UIScreen.mainScreen;
    UIApplication *app = UIApplication.sharedApplication;
    PearLog(@"[Blockintosh][diag] %@ state=%ld screen=%@ scale=%.2f native=%@ available=%.0fMB",
            event, (long)app.applicationState, NSStringFromCGSize(screen.bounds.size), screen.scale,
            NSStringFromCGSize(screen.nativeBounds.size), os_proc_available_memory() / 1048576.0);
}

static void BOMRun(NSString *action) {
    NSArray<NSString *> *parts = [action componentsSeparatedByString:@":"];
    NSString *verb = parts.firstObject;
    NSString *argument = parts.count > 1 ? [[parts subarrayWithRange:NSMakeRange(1, parts.count - 1)]
                                            componentsJoinedByString:@":"] : @"";
    BOMLogState([@"script " stringByAppendingString:action]);
    if ([verb isEqualToString:@"tap"]) {
        NSArray<NSString *> *xy = [argument componentsSeparatedByString:@","];
        if (xy.count != 2) return;
        CGFloat x = xy[0].doubleValue, y = xy[1].doubleValue;
        PearSynthesizeTouch(YES, x, y);
        dispatch_after(dispatch_time(DISPATCH_TIME_NOW, 80 * NSEC_PER_MSEC), dispatch_get_main_queue(), ^{
            PearSynthesizeTouch(NO, x, y);
        });
    } else if ([verb isEqualToString:@"click"]) {
        // A left click posted to the app's own key window, as AppKit events (the game uses the mouse, not touches).
        NSArray<NSString *> *xy = [argument componentsSeparatedByString:@","];
        id app = BOMApplication();
        id window = [app respondsToSelector:NSSelectorFromString(@"keyWindow")]
            ? ((id (*)(id, SEL))objc_msgSend)(app, NSSelectorFromString(@"keyWindow")) : nil;
        id content = window ? ((id (*)(id, SEL))objc_msgSend)(window, NSSelectorFromString(@"contentView")) : nil;
        if (xy.count != 2 || !content) { PearLog(@"[Blockintosh][diag] click: no key window"); return; }
        CGRect frame = ((CGRect (*)(id, SEL))objc_msgSend)(content, NSSelectorFromString(@"frame"));
        // Fractions from the top-left; AppKit's window coordinates start at the bottom-left.
        CGPoint point = CGPointMake(frame.size.width * xy[0].doubleValue, frame.size.height * (1 - xy[1].doubleValue));
        NSInteger number = ((NSInteger (*)(id, SEL))objc_msgSend)(window, NSSelectorFromString(@"windowNumber"));
        Class event = NSClassFromString(@"NSEvent");
        SEL make = NSSelectorFromString(@"mouseEventWithType:location:modifierFlags:timestamp:windowNumber:context:eventNumber:clickCount:pressure:");
        SEL post = NSSelectorFromString(@"postEvent:atStart:");
        // Move first (the game tracks hover from mouse movement), then press and release with real gaps.
        const NSUInteger types[] = {5, 1, 2};  // NSEventTypeMouseMoved, LeftMouseDown, LeftMouseUp
        for (int index = 0; index < 3; index++) {
            NSUInteger type = types[index];
            dispatch_after(dispatch_time(DISPATCH_TIME_NOW, (int64_t)index * 150 * NSEC_PER_MSEC), dispatch_get_main_queue(), ^{
                id mouse = ((id (*)(id, SEL, NSUInteger, CGPoint, NSUInteger, NSTimeInterval, NSInteger, id, NSInteger, NSInteger, float))
                            objc_msgSend)(event, make, type, point, 0, NSProcessInfo.processInfo.systemUptime, number, nil, 0,
                                          type == 5 ? 0 : 1, type == 1 ? 1.0f : 0.0f);
                ((void (*)(id, SEL, id, BOOL))objc_msgSend)(app, post, mouse, NO);
            });
        }
    } else if ([verb isEqualToString:@"resize"]) {
        // Resize the key window to <width>,<height> points, keeping its top-left corner.
        NSArray<NSString *> *size = [argument componentsSeparatedByString:@","];
        id app = BOMApplication();
        // The key window, else the app's first visible one (the game may not be frontmost).
        id window = ((id (*)(id, SEL))objc_msgSend)(app, NSSelectorFromString(@"keyWindow"));
        if (!window) {
            for (id candidate in ((NSArray *(*)(id, SEL))objc_msgSend)(app, NSSelectorFromString(@"windows"))) {
                if (((BOOL (*)(id, SEL))objc_msgSend)(candidate, NSSelectorFromString(@"isVisible"))) { window = candidate; break; }
            }
        }
        if (size.count != 2 || !window) { PearLog(@"[Blockintosh][diag] resize: no window"); return; }
        CGRect frame = ((CGRect (*)(id, SEL))objc_msgSend)(window, NSSelectorFromString(@"frame"));
        CGFloat height = size[1].doubleValue;
        CGRect resized = CGRectMake(frame.origin.x, frame.origin.y + frame.size.height - height, size[0].doubleValue, height);
        // As a drag by the window's edge does: live resize start, the new frame, live resize end.
        [NSNotificationCenter.defaultCenter postNotificationName:@"NSWindowWillStartLiveResizeNotification" object:window];
        ((void (*)(id, SEL, CGRect, BOOL))objc_msgSend)(window, NSSelectorFromString(@"setFrame:display:"), resized, YES);
        [NSNotificationCenter.defaultCenter postNotificationName:@"NSWindowDidEndLiveResizeNotification" object:window];
        PearLog(@"[Blockintosh][diag] resized the window to %@", NSStringFromCGRect(resized));
    } else if ([verb isEqualToString:@"cycle"]) {
        // The app delegate's resign/become-active pair, as when the player clicks away and back: the game drops and
        // rebuilds its graphics context.
        UIApplication *application = UIApplication.sharedApplication;
        id<UIApplicationDelegate> delegate = application.delegate;
        if ([delegate respondsToSelector:@selector(applicationWillResignActive:)]) [delegate applicationWillResignActive:application];
        dispatch_after(dispatch_time(DISPATCH_TIME_NOW, 250 * NSEC_PER_MSEC), dispatch_get_main_queue(), ^{
            if ([delegate respondsToSelector:@selector(applicationDidBecomeActive:)]) [delegate applicationDidBecomeActive:application];
        });
    } else if ([verb isEqualToString:@"layers"]) {
        // The game's Metal layers and how they present: VSync is CAMetalLayer.displaySyncEnabled on macOS.
        NSMutableArray<CALayer *> *stack = [NSMutableArray array];
        for (UIScene *scene in UIApplication.sharedApplication.connectedScenes) {
            if (![scene isKindOfClass:UIWindowScene.class]) continue;
            for (UIWindow *window in ((UIWindowScene *)scene).windows) if (window.layer) [stack addObject:window.layer];
        }
        while (stack.count) {
            CALayer *layer = stack.lastObject; [stack removeLastObject];
            if ([layer isKindOfClass:NSClassFromString(@"CAMetalLayer")]) {
                id metal = layer;
                BOOL sync = [metal respondsToSelector:NSSelectorFromString(@"displaySyncEnabled")]
                    ? ((BOOL (*)(id, SEL))objc_msgSend)(metal, NSSelectorFromString(@"displaySyncEnabled")) : YES;
                NSUInteger drawables = ((NSUInteger (*)(id, SEL))objc_msgSend)(metal, NSSelectorFromString(@"maximumDrawableCount"));
                CGSize size = ((CGSize (*)(id, SEL))objc_msgSend)(metal, NSSelectorFromString(@"drawableSize"));
                PearLog(@"[Blockintosh][diag] CAMetalLayer displaySyncEnabled=%d maximumDrawableCount=%lu drawable=%@ bounds=%@ delegate=%@",
                        sync, (unsigned long)drawables, NSStringFromCGSize(size), NSStringFromCGSize(layer.bounds.size), NSStringFromClass([layer.delegate class]));
                id view = layer.delegate;
                if ([view isKindOfClass:NSClassFromString(@"MTKView")]) {
                    // How the game's MTKView is driven: its own timer (not paused) or the game's draw calls.
                    PearLog(@"[Blockintosh][diag] MTKView paused=%d enableSetNeedsDisplay=%d preferredFramesPerSecond=%ld",
                            ((BOOL (*)(id, SEL))objc_msgSend)(view, NSSelectorFromString(@"isPaused")),
                            ((BOOL (*)(id, SEL))objc_msgSend)(view, NSSelectorFromString(@"enableSetNeedsDisplay")),
                            (long)((NSInteger (*)(id, SEL))objc_msgSend)(view, NSSelectorFromString(@"preferredFramesPerSecond")));
                }
            }
            if (layer.sublayers.count) [stack addObjectsFromArray:layer.sublayers];
        }
    } else if ([verb isEqualToString:@"fullscreen"]) {
        id app = BOMApplication();
        NSArray *windows = [app respondsToSelector:@selector(windows)]
            ? ((NSArray *(*)(id, SEL))objc_msgSend)(app, @selector(windows)) : @[];
        for (id window in windows) {
            SEL visible = NSSelectorFromString(@"isVisible");
            if ([window respondsToSelector:visible] && ((BOOL (*)(id, SEL))objc_msgSend)(window, visible)) {
                ((void (*)(id, SEL, id))objc_msgSend)(window, NSSelectorFromString(@"toggleFullScreen:"), nil);
                break;
            }
        }
    }
}

__attribute__((constructor)) static void BOMDiagnosticsInit(void) {
    if (getenv("BOM_DIAGNOSTICS")) {
        dispatch_async(dispatch_get_main_queue(), ^{
            for (NSString *name in @[ UIApplicationWillResignActiveNotification, UIApplicationDidBecomeActiveNotification,
                                      UIApplicationDidEnterBackgroundNotification, UIApplicationWillEnterForegroundNotification,
                                      UIApplicationDidReceiveMemoryWarningNotification, UISceneWillDeactivateNotification,
                                      UISceneDidActivateNotification, UISceneDidEnterBackgroundNotification,
                                      UISceneWillEnterForegroundNotification, @"NSWindowDidEnterFullScreenNotification",
                                      @"NSWindowDidExitFullScreenNotification", @"NSApplicationDidHideNotification",
                                      @"NSApplicationDidUnhideNotification" ]) {
                [NSNotificationCenter.defaultCenter addObserverForName:name object:nil queue:NSOperationQueue.mainQueue
                    usingBlock:^(NSNotification *note) { BOMLogState(note.name); }];
            }
            PearLog(@"[Blockintosh][diag] lifecycle logging on");
        });
    }
    const char *script = getenv("BOM_SCRIPT");
    if (!script) return;
    for (NSString *step in [@(script) componentsSeparatedByString:@";"]) {
        NSRange colon = [step rangeOfString:@":"];
        if (colon.location == NSNotFound) continue;
        double seconds = [step substringToIndex:colon.location].doubleValue;
        NSString *action = [step substringFromIndex:colon.location + 1];
        dispatch_after(dispatch_time(DISPATCH_TIME_NOW, (int64_t)(seconds * NSEC_PER_SEC)), dispatch_get_main_queue(), ^{
            BOMRun(action);
        });
    }
}
