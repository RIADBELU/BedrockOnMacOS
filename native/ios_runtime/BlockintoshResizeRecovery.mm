// Blockintosh Native: recover Minecraft's UI after the window is resized.
//
// Minecraft for iOS rebuilds its Ore UI (Coherent Gameface) render targets when its view changes size. On macOS,
// screens open during a resize or a full screen change come back with magenta (missing) images and solid glyph
// boxes, and stay that way. The game recovers when it loses and regains active status: it drops its graphics
// context and rebuilds it at the current size. After a resize settles, this posts the notifications macOS sends
// when the window leaves and comes back, once.
//
// Confirmed on Minecraft 1.26.62 (M6, macOS 27.2.1): the corruption is gone after resizes and full screen changes.
// On by default; BOM_RESIZE_RECOVERY=0 turns it off for comparison.
//
// The game decides whether to drop its context from UIApplication.applicationState, so the delegate's methods and
// the notifications alone do nothing while the state still reads active; the state is overridden for the cycle.
#import <Foundation/Foundation.h>
#import <UIKit/UIKit.h>
#import <objc/runtime.h>
#import "PearRuntime.h"

// While the cycle runs, UIApplication.applicationState reports what macOS would: the game only drops its graphics
// context when the app really is inactive or in the background (-1: no override).
static NSInteger gStateOverride = -1;

static void BOMInstallStateOverride(void) {
    static dispatch_once_t once;
    dispatch_once(&once, ^{
        Method method = class_getInstanceMethod(UIApplication.class, @selector(applicationState));
        IMP original = method_getImplementation(method);
        method_setImplementation(method, imp_implementationWithBlock(^UIApplicationState(id self) {
            if (gStateOverride >= 0) return (UIApplicationState)gStateOverride;
            return ((UIApplicationState (*)(id, SEL))original)(self, @selector(applicationState));
        }));
    });
}

static void BOMRecoverAfterResize(NSString *reason) {
    static NSUInteger generation = 0;
    NSUInteger mine = ++generation;
    // Let the resize settle (full screen animates, and live resizes end with a final layout pass).
    dispatch_after(dispatch_time(DISPATCH_TIME_NOW, 400 * NSEC_PER_MSEC), dispatch_get_main_queue(), ^{
        if (mine != generation) return;  // a later resize supersedes this one
        UIApplication *application = UIApplication.sharedApplication;
        if (application.applicationState != UIApplicationStateActive) return;
        // What macOS does when the window leaves and comes back: the app becomes inactive, then backgrounded, then
        // foreground and active again, with the delegate's methods and the notifications at each step. Minecraft drops
        // its graphics context on the way out and rebuilds it, at the current size, on the way back.
        NSNotificationCenter *center = NSNotificationCenter.defaultCenter;
        id<UIApplicationDelegate> delegate = application.delegate;
        NSArray<UIScene *> *scenes = application.connectedScenes.allObjects;
        PearLog(@"[Blockintosh][resize] rebuilding the game's graphics after %@", reason);
        gStateOverride = UIApplicationStateInactive;
        for (UIScene *scene in scenes) [center postNotificationName:UISceneWillDeactivateNotification object:scene];
        if ([delegate respondsToSelector:@selector(applicationWillResignActive:)]) [delegate applicationWillResignActive:application];
        [center postNotificationName:UIApplicationWillResignActiveNotification object:application];
        gStateOverride = UIApplicationStateBackground;
        for (UIScene *scene in scenes) [center postNotificationName:UISceneDidEnterBackgroundNotification object:scene];
        if ([delegate respondsToSelector:@selector(applicationDidEnterBackground:)]) [delegate applicationDidEnterBackground:application];
        [center postNotificationName:UIApplicationDidEnterBackgroundNotification object:application];
        dispatch_after(dispatch_time(DISPATCH_TIME_NOW, 400 * NSEC_PER_MSEC), dispatch_get_main_queue(), ^{
            gStateOverride = UIApplicationStateInactive;
            for (UIScene *scene in scenes) [center postNotificationName:UISceneWillEnterForegroundNotification object:scene];
            if ([delegate respondsToSelector:@selector(applicationWillEnterForeground:)]) [delegate applicationWillEnterForeground:application];
            [center postNotificationName:UIApplicationWillEnterForegroundNotification object:application];
            gStateOverride = -1;
            for (UIScene *scene in scenes) [center postNotificationName:UISceneDidActivateNotification object:scene];
            if ([delegate respondsToSelector:@selector(applicationDidBecomeActive:)]) [delegate applicationDidBecomeActive:application];
            [center postNotificationName:UIApplicationDidBecomeActiveNotification object:application];
        });
    });
}

__attribute__((constructor)) static void BOMResizeRecoveryInit(void) {
    const char *setting = getenv("BOM_RESIZE_RECOVERY");
    if (setting && strcmp(setting, "0") == 0) return;
    dispatch_async(dispatch_get_main_queue(), ^{
        BOMInstallStateOverride();
        NSDictionary<NSString *, NSString *> *events = @{
            @"NSWindowDidEndLiveResizeNotification": @"a resize",
            @"NSWindowDidEnterFullScreenNotification": @"entering full screen",
            @"NSWindowDidExitFullScreenNotification": @"leaving full screen",
        };
        for (NSString *name in events) {
            NSString *reason = events[name];
            [NSNotificationCenter.defaultCenter addObserverForName:name object:nil queue:NSOperationQueue.mainQueue
                usingBlock:^(__unused NSNotification *note) { BOMRecoverAfterResize(reason); }];
        }
        PearLog(@"[Blockintosh][resize] recovery after resize is on");
    });
}
