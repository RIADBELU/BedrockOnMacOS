// Blockintosh Native: Minecraft for iOS's frame rate on a Mac.
//
// The game runs each frame from its own CADisplayLink (its view controller's), at the display's pace, and draws
// through an MTKView whose timer it fixes at 60 frames a second; its Metal layer always waits for the display
// (displaySyncEnabled). Its VSync option is locked on in the iOS engine, and gfx_vsync:0 is ignored.
//
// Settings → Display & performance (the launcher's VSync and Frame limit, scripts/launcher_ios.py) arrive as
// BOM_VSYNC and BOM_FRAME_LIMIT (frames a second, 0 or absent for unlimited):
// - VSync on, no lower limit: the game's display link and view run at the display's real maximum (a 120 Hz Mac gets
//   120).
// - VSync off, or a frame limit below the display's: the game's display link is stopped, and Blockintosh calls the
//   game's own frame callback from its own timer instead, at the frame limit or as fast as the Mac runs it. The Mac
//   ignores a lower rate asked of the game's display link, which the game also sets itself. With VSync off the layer
//   also stops waiting for the display. Whenever the game pauses or stops its display link (in the background, or
//   while it rebuilds its graphics), Blockintosh's timer stops calling it too.
#import <Foundation/Foundation.h>
#import <UIKit/UIKit.h>
#import <QuartzCore/QuartzCore.h>
#import <objc/message.h>
#import <objc/runtime.h>
#import "PearRuntime.h"

static __weak CADisplayLink *gLink;   // the game's frame display link, once created
static __weak id gTarget;
static SEL gSelector;
static BOOL gGameWantsPause = NO;     // what the game last asked of its display link
static CFRunLoopTimerRef gDriver;
static IMP gOriginalLinkSetPaused;
static IMP gOriginalLinkInvalidate;
static BOOL gBackgrounded = NO;       // the game isn't the active app: frames capped at BackgroundFrameLimit()
static BOOL gDriving = NO;            // Blockintosh's timer runs the game's frames, its display link stopped

static BOOL VSyncOff(void) {
    const char *setting = getenv("BOM_VSYNC");
    return setting && strcmp(setting, "off") == 0;
}

/// The launcher's frame limit (BOM_FRAME_LIMIT), 0 for unlimited.
static NSInteger SavedFrameLimit(void) {
    const char *setting = getenv("BOM_FRAME_LIMIT");
    long value = setting ? strtol(setting, NULL, 10) : 0;
    return value > 0 && value <= 1000 ? value : 0;
}

/// The cap while the player is tabbed out (BOM_BACKGROUND_FPS, 30 when absent, 0 for none): saves power and heat.
static NSInteger BackgroundFrameLimit(void) {
    const char *setting = getenv("BOM_BACKGROUND_FPS");
    if (!setting) return 30;
    long value = strtol(setting, NULL, 10);
    return value >= 0 && value <= 1000 ? value : 30;
}

/// The frame limit in effect now: the saved one, lowered to the background cap while the game isn't active.
static NSInteger FrameLimit(void) {
    NSInteger saved = SavedFrameLimit(), background = gBackgrounded ? BackgroundFrameLimit() : 0;
    if (!background) return saved;
    return saved ? MIN(saved, background) : background;
}

static NSInteger DisplayMaximumFramesPerSecond(void);

/// Blockintosh's timer runs the game's frames: VSync off, or a frame limit the display link wouldn't keep.
static BOOL DrivesFrames(void) {
    return VSyncOff() || (FrameLimit() && FrameLimit() < DisplayMaximumFramesPerSecond());
}

/// The display's highest refresh rate (UIKit's, else AppKit's), at least 60.
static NSInteger DisplayMaximumFramesPerSecond(void) {
    NSInteger fps = UIScreen.mainScreen.maximumFramesPerSecond;
    Class screen = NSClassFromString(@"NSScreen");
    id main = [screen respondsToSelector:@selector(mainScreen)] ? ((id (*)(id, SEL))objc_msgSend)(screen, @selector(mainScreen)) : nil;
    SEL maximum = NSSelectorFromString(@"maximumFramesPerSecond");
    if ([main respondsToSelector:maximum]) fps = MAX(fps, ((NSInteger (*)(id, SEL))objc_msgSend)(main, maximum));
    return MAX(fps, 60);
}

/// The game's own display link, not one UIKit or a framework makes: its target is one of the game's classes.
static BOOL IsGameTarget(id target) {
    NSString *name = NSStringFromClass([target class]);
    return [name hasPrefix:@"minecraftpe"] || [name hasPrefix:@"MinecraftView"] || [name hasPrefix:@"MCPE"];
}

static void StopDriver(void) {
    if (!gDriver) return;
    CFRunLoopTimerInvalidate(gDriver);
    CFRelease(gDriver);
    gDriver = NULL;
}

static void StartDriver(void) {
    if (gDriver) return;
    // A run-loop timer, not a main-queue dispatch timer: an overdue run-loop timer still lets the run loop reach its
    // "before waiting" point between frames, where UIKit lays out views and commits Core Animation, so the game's
    // view follows window resizes. A dispatch timer that is always due keeps the main queue busy and starves that.
    // At the frame limit, else as often as every millisecond: each frame then takes as long as the game and GPU
    // need, which sets the pace.
    CFTimeInterval interval = FrameLimit() ? 1.0 / (double)FrameLimit() : 0.001;
    gDriver = CFRunLoopTimerCreateWithHandler(kCFAllocatorDefault, CFAbsoluteTimeGetCurrent(), interval, 0, 0,
                                              ^(__unused CFRunLoopTimerRef timer) {
        id target = gTarget;
        CADisplayLink *link = gLink;
        if (!target || !link || gGameWantsPause) return;
        if (UIApplication.sharedApplication.applicationState == UIApplicationStateBackground) return;
        ((void (*)(id, SEL, id))objc_msgSend)(target, gSelector, link);
    });
    CFRunLoopAddTimer(CFRunLoopGetMain(), gDriver, kCFRunLoopCommonModes);
}

/// Hands the game's frames to Blockintosh's timer or back to its display link, at the frame limit in effect now.
static void Reconfigure(void) {
    CADisplayLink *link = gLink;
    if (!link) return;
    StopDriver();   // its interval follows FrameLimit(), which has changed
    if (DrivesFrames()) {
        if (!gDriving) gGameWantsPause = link.paused;
        gDriving = YES;
        ((void (*)(id, SEL, BOOL))gOriginalLinkSetPaused)(link, @selector(setPaused:), YES);
        StartDriver();
    } else if (gDriving) {
        gDriving = NO;
        ((void (*)(id, SEL, BOOL))gOriginalLinkSetPaused)(link, @selector(setPaused:), gGameWantsPause);
    }
}

static void SetBackgrounded(BOOL backgrounded) {
    if (gBackgrounded == backgrounded || !BackgroundFrameLimit()) return;
    gBackgrounded = backgrounded;
    Reconfigure();
    PearLog(@"[Blockintosh][frames] %@", backgrounded
            ? [NSString stringWithFormat:@"tabbed out: at most %ld frames a second", (long)FrameLimit()]
            : @"active again: frame limit restored");
}

static void Adopt(CADisplayLink *link, id target, SEL selector) {
    gLink = link; gTarget = target; gSelector = selector;
    NSInteger fps = FrameLimit() ? MIN(FrameLimit(), DisplayMaximumFramesPerSecond()) : DisplayMaximumFramesPerSecond();
    link.preferredFrameRateRange = CAFrameRateRangeMake(MIN(fps, 30), fps, fps);
    // The Mac's display link can ignore the range; the older per-second setting is honoured.
#pragma clang diagnostic push
#pragma clang diagnostic ignored "-Wdeprecated-declarations"
    link.preferredFramesPerSecond = fps;
#pragma clang diagnostic pop
    if (!DrivesFrames()) {
        PearLog(@"[Blockintosh][frames] %@'s display link at %ld frames a second, VSync on",
                NSStringFromClass([target class]), (long)fps);
        return;
    }
    gGameWantsPause = link.paused;
    gDriving = YES;
    StopDriver();
    ((void (*)(id, SEL, BOOL))gOriginalLinkSetPaused)(link, @selector(setPaused:), YES);
    StartDriver();
    PearLog(@"[Blockintosh][frames] VSync %@: %@'s frames run by Blockintosh, %@ (display %ld Hz)",
            VSyncOff() ? @"off" : @"on", NSStringFromClass([target class]),
            FrameLimit() ? [NSString stringWithFormat:@"at most %ld a second", (long)FrameLimit()] : @"uncapped",
            (long)DisplayMaximumFramesPerSecond());
}

/// Turns off waiting for the display on every Metal layer in the game's windows (VSync off).
static void UnsyncMetalLayers(void) {
    SEL sync = NSSelectorFromString(@"setDisplaySyncEnabled:");
    NSMutableArray<CALayer *> *stack = [NSMutableArray array];
    for (UIScene *scene in UIApplication.sharedApplication.connectedScenes) {
        if (![scene isKindOfClass:UIWindowScene.class]) continue;
        for (UIWindow *window in ((UIWindowScene *)scene).windows) if (window.layer) [stack addObject:window.layer];
    }
    while (stack.count) {
        CALayer *layer = stack.lastObject; [stack removeLastObject];
        if ([layer isKindOfClass:NSClassFromString(@"CAMetalLayer")] && [layer respondsToSelector:sync])
            ((void (*)(id, SEL, BOOL))objc_msgSend)(layer, sync, NO);
        if (layer.sublayers.count) [stack addObjectsFromArray:layer.sublayers];
    }
}

static void InstallHooks(void) {
    Class linkClass = CADisplayLink.class;
    Class meta = object_getClass(linkClass);
    // Every display link the game makes: its target and callback are what Blockintosh calls with VSync off.
    SEL make = @selector(displayLinkWithTarget:selector:);
    Method method = class_getInstanceMethod(meta, make);
    IMP original = method_getImplementation(method);
    method_setImplementation(method, imp_implementationWithBlock(^id(id self, id target, SEL selector) {
        CADisplayLink *link = ((id (*)(id, SEL, id, SEL))original)(self, make, target, selector);
        if (getenv("BOM_DIAGNOSTICS"))
            PearLog(@"[Blockintosh][frames] display link for %@ -%@", NSStringFromClass([target class]), NSStringFromSelector(selector));
        if (link && IsGameTarget(target)) Adopt(link, target, selector);
        return link;
    }));
    // ... and through UIScreen, which the game uses (-[UIScreen displayLinkWithTarget:selector:]).
    Method screenMake = class_getInstanceMethod(UIScreen.class, make);
    if (screenMake) {
        IMP screenOriginal = method_getImplementation(screenMake);
        method_setImplementation(screenMake, imp_implementationWithBlock(^id(id self, id target, SEL selector) {
            CADisplayLink *link = ((id (*)(id, SEL, id, SEL))screenOriginal)(self, make, target, selector);
            if (getenv("BOM_DIAGNOSTICS"))
                PearLog(@"[Blockintosh][frames] screen display link for %@ -%@", NSStringFromClass([target class]),
                        NSStringFromSelector(selector));
            if (link && IsGameTarget(target)) Adopt(link, target, selector);
            return link;
        }));
    }
    Method paused = class_getInstanceMethod(linkClass, @selector(setPaused:));
    gOriginalLinkSetPaused = method_getImplementation(paused);
    method_setImplementation(paused, imp_implementationWithBlock(^(CADisplayLink *self, BOOL value) {
        if (self == gLink) gGameWantsPause = value;
        if (self == gLink && gDriving) {
            // The game's wish decides whether Blockintosh runs its frames; the link itself stays stopped.
            ((void (*)(id, SEL, BOOL))gOriginalLinkSetPaused)(self, @selector(setPaused:), YES);
            return;
        }
        ((void (*)(id, SEL, BOOL))gOriginalLinkSetPaused)(self, @selector(setPaused:), value);
    }));
    Method invalidate = class_getInstanceMethod(linkClass, @selector(invalidate));
    gOriginalLinkInvalidate = method_getImplementation(invalidate);
    method_setImplementation(invalidate, imp_implementationWithBlock(^(CADisplayLink *self) {
        if (self == gLink) { gLink = nil; gTarget = nil; gDriving = NO; StopDriver(); }   // the game stopped its frames
        ((void (*)(id, SEL))gOriginalLinkInvalidate)(self, @selector(invalidate));
    }));
    // The game's view: its fixed 60 becomes the display's real maximum.
    Class viewClass = NSClassFromString(@"MTKView");
    if (viewClass) {
        Method rate = class_getInstanceMethod(viewClass, @selector(setPreferredFramesPerSecond:));
        IMP originalRate = method_getImplementation(rate);
        method_setImplementation(rate, imp_implementationWithBlock(^(id self, NSInteger value) {
            NSInteger display = DisplayMaximumFramesPerSecond();
            NSInteger fps = value == 60 ? (FrameLimit() ? MIN(FrameLimit(), display) : display) : value;
            ((void (*)(id, SEL, NSInteger))originalRate)(self, @selector(setPreferredFramesPerSecond:), fps);
        }));
    }
}

__attribute__((constructor)) static void FramePacingInit(void) {
    const char *setting = getenv("BOM_FRAME_PACING");
    if (setting && strcmp(setting, "0") == 0) return;
    // Before the game makes its display link (its view controller starts after launch).
    InstallHooks();
    // Tabbing out caps the game's frames (BOM_BACKGROUND_FPS); coming back restores them.
    NSNotificationCenter *center = NSNotificationCenter.defaultCenter;
    [center addObserverForName:UIApplicationWillResignActiveNotification object:nil queue:NSOperationQueue.mainQueue
                    usingBlock:^(__unused NSNotification *note) { SetBackgrounded(YES); }];
    [center addObserverForName:UIApplicationDidBecomeActiveNotification object:nil queue:NSOperationQueue.mainQueue
                    usingBlock:^(__unused NSNotification *note) { SetBackgrounded(NO); }];
    if (!VSyncOff()) return;
    dispatch_async(dispatch_get_main_queue(), ^{
        // The game's Metal layer appears after launch, and again when it rebuilds its graphics: keep it unsynced.
        static dispatch_source_t scan;
        scan = dispatch_source_create(DISPATCH_SOURCE_TYPE_TIMER, 0, 0, dispatch_get_main_queue());
        dispatch_source_set_timer(scan, DISPATCH_TIME_NOW, NSEC_PER_SEC, NSEC_PER_SEC / 4);
        dispatch_source_set_event_handler(scan, ^{ UnsyncMetalLayers(); });
        dispatch_resume(scan);
    });
}
