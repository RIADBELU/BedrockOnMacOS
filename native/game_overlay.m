/* Blockintosh's in-game launch overlay and its quit shortcuts, in the game's own process.
 *
 * When the game's window first appears, a click-through panel slides in at the right edge of its screen, halfway down (over a
 * fullscreen game too) with the Blockintosh icon, the player's gamerpic and gamertag, and how to quit. The launcher
 * sets BOM_OVERLAY_* (scripts/launcher_overlay.py).
 *
 * Cmd+Opt+Q (from clipboard_shortcuts.m's event hook) and D-Pad Up + Y (Triangle on PlayStation pads), held for two
 * seconds, quit at once: a marker in the prefix tells the waiting handoff the exit was asked for
 * (scripts/launcher_quit.py), then the prefix's own wineserver -k stops the game and every Wine process of the
 * prefix, a hung or zombie game included. */
#import <AppKit/AppKit.h>
#import <GameController/GameController.h>
#import <QuartzCore/QuartzCore.h>
#include <fcntl.h>
#include <limits.h>
#include <mach-o/dyld.h>
#include <signal.h>
#include <spawn.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <unistd.h>

extern char **environ;

static BOOL quitting;

static BOOL is_game_process(void)
{
    const char *host = getenv("BOM_GAME_HOST_EXEC");
    char executable[PATH_MAX], mine[PATH_MAX], game[PATH_MAX];
    uint32_t size = sizeof(executable);
    if (!host || !*host || _NSGetExecutablePath(executable, &size)) return NO;
    return realpath(executable, mine) && realpath(host, game) && !strcmp(mine, game);
}

void bom_quit_game(const char *why)
{
    if (quitting) return;
    quitting = YES;
    fprintf(stderr, "Blockintosh: quitting Minecraft (%s)\n", why);
    const char *prefix = getenv("WINEPREFIX"), *wine = getenv("BOM_WINE_EXEC");
    if (prefix && *prefix) {
        NSString *marker = [[NSString stringWithUTF8String:prefix] stringByAppendingPathComponent:@".blockintosh-quit-requested"];
        [@"quit\n" writeToFile:marker atomically:YES encoding:NSUTF8StringEncoding error:nil];
    }
    if (wine && *wine) {
        NSString *server = [[[NSString stringWithUTF8String:wine] stringByDeletingLastPathComponent]
                               stringByAppendingPathComponent:@"wineserver"];
        /* this environment, without the injected helper */
        size_t count = 0;
        while (environ[count]) count++;
        char **envp = calloc(count + 1, sizeof(char *));
        size_t kept = 0;
        for (size_t i = 0; i < count; i++)
            if (strncmp(environ[i], "DYLD_INSERT_LIBRARIES=", 22)) envp[kept++] = environ[i];
        char *argv[] = {(char *)server.fileSystemRepresentation, "-k", NULL};
        pid_t pid;
        if (posix_spawn(&pid, argv[0], NULL, NULL, argv, envp))
            fprintf(stderr, "Blockintosh: could not run %s -k\n", argv[0]);
        free(envp);
    }
    /* wineserver -k ends this process with the rest of the prefix; leave anyway if it cannot */
    dispatch_after(dispatch_time(DISPATCH_TIME_NOW, 3 * NSEC_PER_SEC), dispatch_get_global_queue(QOS_CLASS_USER_INTERACTIVE, 0),
                   ^{ kill(getpid(), SIGKILL); });
}

/* Cmd+Opt+Q, from the WineApplication sendEvent: hook: YES when the event was the shortcut (and is swallowed). */
BOOL bom_quit_shortcut(NSEvent *event)
{
    if (event.type != NSEventTypeKeyDown && event.type != NSEventTypeKeyUp) return NO;
    NSEventModifierFlags held = event.modifierFlags & (NSEventModifierFlagCommand | NSEventModifierFlagOption |
                                                       NSEventModifierFlagControl);
    if (held != (NSEventModifierFlagCommand | NSEventModifierFlagOption)) return NO;
    if (event.keyCode != 12 /* kVK_ANSI_Q */ && ![event.charactersIgnoringModifiers.lowercaseString isEqualToString:@"q"])
        return NO;
    if (event.type == NSEventTypeKeyDown && !event.isARepeat) bom_quit_game("Cmd+Opt+Q");
    return YES;
}

/* D-Pad Up + Y (Triangle) held for two seconds, so a stray press during play does not quit */
static unsigned combo_generation;

static BOOL combo_held(GCExtendedGamepad *pad)
{
    return pad.dpad.up.isPressed && pad.buttonY.isPressed;
}

static void watch_controller(GCController *controller)
{
    GCExtendedGamepad *pad = controller.extendedGamepad;
    fprintf(stderr, "Blockintosh: controller %s (%s)\n", controller.vendorName.UTF8String ?: "unnamed",
            pad ? "watching D-Pad Up + Y to quit" : "no extended gamepad profile");
    if (!pad) return;
    __block BOOL holding = NO, reported = NO;
    pad.valueChangedHandler = ^(GCExtendedGamepad *gamepad, __unused GCControllerElement *element) {
        if (!reported) {
            reported = YES;
            fprintf(stderr, "Blockintosh: controller input reaches the game's process\n");
        }
        BOOL held = combo_held(gamepad);
        if (held == holding) return;
        holding = held;
        unsigned generation = ++combo_generation;
        if (!held) return;
        fprintf(stderr, "Blockintosh: D-Pad Up + Y held\n");
        dispatch_after(dispatch_time(DISPATCH_TIME_NOW, 2 * NSEC_PER_SEC), dispatch_get_main_queue(), ^{
            if (generation == combo_generation && combo_held(gamepad)) bom_quit_game("D-Pad Up + Y");
        });
    };
}

static void watch_controllers(void)
{
    if (@available(macOS 11.3, *)) GCController.shouldMonitorBackgroundEvents = YES;
    fprintf(stderr, "Blockintosh: %lu controller(s) connected at start\n", (unsigned long)GCController.controllers.count);
    for (GCController *controller in GCController.controllers) watch_controller(controller);
    [NSNotificationCenter.defaultCenter addObserverForName:GCControllerDidConnectNotification object:nil queue:nil
        usingBlock:^(NSNotification *note) { watch_controller(note.object); }];
}

/* the overlay */


/* A small controller: body and grips, a D-pad with its up arm lit, and a diamond of face buttons with the top one lit,
 * D-Pad Up + Y (Triangle) as the overlay's quit hint shows it. */
static NSImage *controller_glyph(NSColor *body, NSColor *dim, NSColor *lit)
{
    return [NSImage imageWithSize:NSMakeSize(30, 19) flipped:NO drawingHandler:^BOOL(__unused NSRect rect) {
        /* one solid outline, so the grips leave no seams */
        NSBezierPath *outline = [NSBezierPath bezierPathWithRoundedRect:NSMakeRect(1, 5, 28, 11) xRadius:5.5 yRadius:5.5];
        [outline appendBezierPath:[NSBezierPath bezierPathWithOvalInRect:NSMakeRect(2, 1, 9, 10)]];
        [outline appendBezierPath:[NSBezierPath bezierPathWithOvalInRect:NSMakeRect(19, 1, 9, 10)]];
        outline.windingRule = NSWindingRuleNonZero;
        [body setFill];
        [outline fill];
        /* the D-pad, centred on (8.5, 10.5), its up arm lit */
        [dim setFill];
        NSRectFill(NSMakeRect(5.5, 9.5, 6, 2));
        NSRectFill(NSMakeRect(7.5, 7.5, 2, 2));
        [lit setFill];
        NSRectFill(NSMakeRect(7.5, 11.5, 2, 2.2));
        /* the face buttons, centred on (21.5, 10.5); the top one lit */
        NSPoint centres[] = {{21.5, 13.1}, {18.9, 10.5}, {24.1, 10.5}, {21.5, 7.9}};
        for (int i = 0; i < 4; i++) {
            [(i ? dim : lit) setFill];
            [[NSBezierPath bezierPathWithOvalInRect:NSMakeRect(centres[i].x - 1.25, centres[i].y - 1.25, 2.5, 2.5)] fill];
        }
        return YES;
    }];
}

/* "Press Cmd + Opt + Q or Hold [D-pad] [buttons] To Quit Anytime" */
static NSAttributedString *quit_hint(NSFont *font, NSColor *color)
{
    NSDictionary *style = @{NSFontAttributeName: font, NSForegroundColorAttributeName: color};
    NSMutableAttributedString *text = [[NSMutableAttributedString alloc] initWithString:@"Press Cmd + Opt + Q or Hold " attributes:style];
    /* the launcher's D-pad and face buttons, D-Pad Up and the top button lit, side by side at the text's height */
    const char *dpad = getenv("BOM_OVERLAY_DPAD"), *faces = getenv("BOM_OVERLAY_BUTTONS");
    NSImage *left = dpad ? [[NSImage alloc] initWithContentsOfFile:@(dpad)] : nil;
    NSImage *right = faces ? [[NSImage alloc] initWithContentsOfFile:@(faces)] : nil;
    if (left.size.height > 0 && right.size.height > 0) {
        for (NSImage *image in @[left, right]) {
            NSTextAttachment *icon = [NSTextAttachment new];
            icon.image = image;
            icon.bounds = NSMakeRect(0, -6.5, round(22.8 * image.size.width / image.size.height), 22.8);
            [text appendAttributedString:[NSAttributedString attributedStringWithAttachment:icon]];
            if (image == left) [text appendAttributedString:[[NSAttributedString alloc] initWithString:@"  " attributes:style]];
        }
    } else {
        NSTextAttachment *icon = [NSTextAttachment new];
        icon.image = controller_glyph([NSColor colorWithWhite:0.93 alpha:1], [NSColor colorWithWhite:0.12 alpha:0.9],
                                      [NSColor colorWithRed:0.42 green:0.95 blue:0.68 alpha:1]);
        icon.bounds = NSMakeRect(0, -4.5, 30, 19);
        [text appendAttributedString:[NSAttributedString attributedStringWithAttachment:icon]];
    }
    [text appendAttributedString:[[NSAttributedString alloc] initWithString:@" To Quit Anytime" attributes:style]];
    return text;
}

static NSPanel *overlay;

static NSTextField *label(NSString *text, NSFont *font, NSColor *color, NSRect frame)
{
    NSTextField *field = [NSTextField labelWithString:text];
    field.font = font;
    field.textColor = color;
    field.frame = frame;
    field.lineBreakMode = NSLineBreakByTruncatingTail;
    return field;
}

static NSImageView *picture(NSImage *image, NSRect frame, CGFloat radius)
{
    NSImageView *view = [NSImageView imageViewWithImage:image];
    view.frame = frame;
    view.imageScaling = NSImageScaleProportionallyUpOrDown;
    view.wantsLayer = YES;
    view.layer.cornerRadius = radius;
    view.layer.masksToBounds = YES;
    return view;
}

static void show_overlay(NSWindow *game)
{
    const CGFloat width = 470, height = 92, margin = 24;
    NSScreen *screen = game.screen ?: NSScreen.mainScreen;
    NSRect area = screen.visibleFrame;
    /* at the right edge, halfway down the screen */
    NSRect shown = NSMakeRect(NSMaxX(area) - width - margin, round(NSMidY(area) - height / 2), width, height);
    /* The panel sits still from the card's left to the screen edge, and the card slides inside it. The slide in, the
     * pause and the slide out are one Core Animation sequence the render server plays by itself: on FEX the game's
     * main thread stops running delayed work once the game is up, which stranded an AppKit animation off screen. */
    const CGFloat pad = 18;
    NSRect frame = NSMakeRect(shown.origin.x - pad, shown.origin.y - pad, NSMaxX(area) - shown.origin.x + pad, height + 2 * pad);
    const CGFloat away = width + margin + pad + 12;   /* past the panel's right edge, off the screen */

    overlay = [[NSPanel alloc] initWithContentRect:frame
                                         styleMask:NSWindowStyleMaskBorderless | NSWindowStyleMaskNonactivatingPanel
                                           backing:NSBackingStoreBuffered defer:NO];
    overlay.releasedWhenClosed = NO;
    overlay.level = NSScreenSaverWindowLevel;
    overlay.opaque = NO;
    overlay.backgroundColor = NSColor.clearColor;
    overlay.hasShadow = NO;   /* a window shadow cannot follow the card; the container's layer casts one */
    overlay.ignoresMouseEvents = YES;
    overlay.hidesOnDeactivate = NO;
    overlay.collectionBehavior = NSWindowCollectionBehaviorCanJoinAllSpaces | NSWindowCollectionBehaviorFullScreenAuxiliary |
                                 NSWindowCollectionBehaviorStationary | NSWindowCollectionBehaviorIgnoresCycle;
    NSView *root = [[NSView alloc] initWithFrame:NSMakeRect(0, 0, frame.size.width, frame.size.height)];
    root.wantsLayer = YES;
    overlay.contentView = root;
    NSView *slider = [[NSView alloc] initWithFrame:NSMakeRect(pad, pad, width, height)];
    slider.wantsLayer = YES;
    slider.layer.shadowColor = NSColor.blackColor.CGColor;
    slider.layer.shadowOpacity = 0.35;
    slider.layer.shadowRadius = 12;
    slider.layer.shadowOffset = CGSizeMake(0, -4);
    [root addSubview:slider];

    NSVisualEffectView *card = [[NSVisualEffectView alloc] initWithFrame:NSMakeRect(0, 0, width, height)];
    card.material = NSVisualEffectMaterialHUDWindow;
    card.blendingMode = NSVisualEffectBlendingModeBehindWindow;
    card.state = NSVisualEffectStateActive;
    card.appearance = [NSAppearance appearanceNamed:NSAppearanceNameDarkAqua];
    card.wantsLayer = YES;
    card.layer.cornerRadius = 18;
    card.layer.masksToBounds = YES;
    [slider addSubview:card];

    const char *icon = getenv("BOM_OVERLAY_ICON"), *gamertag = getenv("BOM_OVERLAY_GAMERTAG");
    const char *gamerpic = getenv("BOM_OVERLAY_GAMERPIC");
    NSImage *logo = icon ? [[NSImage alloc] initWithContentsOfFile:@(icon)] : nil;
    if (logo) [card addSubview:picture(logo, NSMakeRect(16, 18, 56, 56), 12)];
    CGFloat left = logo ? 86 : 20;
    NSImage *avatar = gamerpic ? [[NSImage alloc] initWithContentsOfFile:@(gamerpic)] : nil;
    CGFloat name = left;
    if (avatar) {
        [card addSubview:picture(avatar, NSMakeRect(left, 47, 26, 26), 13)];
        name = left + 34;
    }
    NSString *title = gamertag && *gamertag ? @(gamertag) : @"Blockintosh";
    [card addSubview:label(title, [NSFont systemFontOfSize:16 weight:NSFontWeightSemibold], NSColor.whiteColor,
                           NSMakeRect(name, 48, width - name - 16, 22))];
    NSTextField *hint = label(@"", [NSFont systemFontOfSize:13], [NSColor colorWithWhite:1 alpha:0.78],
                              NSMakeRect(left, 12, width - left - 16, 30));
    hint.attributedStringValue = quit_hint(hint.font, hint.textColor);
    [card addSubview:hint];

    /* off to the right when nothing animates it, so it can never be left on screen */
    slider.layer.transform = CATransform3DMakeTranslation(away, 0, 0);
    [overlay displayIfNeeded];
    [overlay orderFrontRegardless];
    const double in = 0.45, hold = 5.5, out = 0.4, total = in + hold + out;
    CAKeyframeAnimation *slide = [CAKeyframeAnimation animationWithKeyPath:@"transform.translation.x"];
    slide.values = @[@(away), @0, @0, @(away)];
    slide.keyTimes = @[@0, @(in / total), @((in + hold) / total), @1];
    slide.timingFunctions = @[[CAMediaTimingFunction functionWithName:kCAMediaTimingFunctionEaseOut],
                              [CAMediaTimingFunction functionWithName:kCAMediaTimingFunctionLinear],
                              [CAMediaTimingFunction functionWithName:kCAMediaTimingFunctionEaseIn]];
    slide.duration = total;
    slide.fillMode = kCAFillModeForwards;
    slide.removedOnCompletion = NO;
    [CATransaction begin];
    [slider.layer addAnimation:slide forKey:@"blockintosh-slide"];
    [CATransaction commit];
    [CATransaction flush];
    fprintf(stderr, "Blockintosh: overlay for window %.0fx%.0f on screen %.0fx%.0f (%lu screen(s)); card at %.0f,%.0f, sliding in; "
            "icon %s, gamertag %s, gamerpic %s, D-pad and buttons %s\n",
            game.frame.size.width, game.frame.size.height, screen.frame.size.width, screen.frame.size.height,
            (unsigned long)NSScreen.screens.count, shown.origin.x, shown.origin.y, logo ? "yes" : "no",
            gamertag && *gamertag ? "yes" : "no", avatar ? "yes" : "no",
            getenv("BOM_OVERLAY_DPAD") && getenv("BOM_OVERLAY_BUTTONS") ? "yes" : "no (drawn controller instead)");
    /* tidy the empty panel away afterwards, where the main thread still runs delayed work (it is click-through anyway) */
    dispatch_after(dispatch_time(DISPATCH_TIME_NOW, (int64_t)((total + 0.5) * NSEC_PER_SEC)), dispatch_get_main_queue(), ^{
        [overlay orderOut:nil];
        overlay = nil;
    });
}

/* The game's window: a visible WineWindow big enough to be the game's own (not a helper or a hidden one). */
static NSWindow *game_window(void)
{
    Class wine = NSClassFromString(@"WineWindow");
    if (!wine) return nil;
    for (NSWindow *window in NSApp.windows)
        if ([window isKindOfClass:wine] && window.isVisible && window.frame.size.width >= 320 && window.frame.size.height >= 240 &&
            (window.occlusionState & NSWindowOcclusionStateVisible))
            return window;
    return nil;
}

static BOOL overlay_shown;
static NSMutableArray *overlay_observers;
static dispatch_source_t overlay_poll;

static void stop_watching_for_the_game(void)
{
    for (id observer in overlay_observers) [NSNotificationCenter.defaultCenter removeObserver:observer];
    overlay_observers = nil;
    if (overlay_poll) dispatch_source_cancel(overlay_poll);
    overlay_poll = nil;
}

/* Show the overlay once, a second after the game's window first appears, whichever sign of it comes first: on FEX
 * with Mullion its window can come up without ever being reported as key. */
static void look_for_the_game(const char *sign)
{
    if (overlay_shown) return;
    NSWindow *window = game_window();
    if (!window) return;
    overlay_shown = YES;
    stop_watching_for_the_game();
    fprintf(stderr, "Blockintosh: game window %.0fx%.0f found (%s)\n", window.frame.size.width, window.frame.size.height, sign);
    dispatch_after(dispatch_time(DISPATCH_TIME_NOW, NSEC_PER_SEC), dispatch_get_main_queue(), ^{ show_overlay(window); });
}

static void watch_for_the_game(void)
{
    overlay_observers = [NSMutableArray array];
    NSDictionary *signs = @{NSWindowDidBecomeKeyNotification: @"became key", NSWindowDidBecomeMainNotification: @"became main",
                            NSWindowDidChangeOcclusionStateNotification: @"became visible",
                            NSApplicationDidBecomeActiveNotification: @"app active"};
    for (NSNotificationName name in signs) {
        const char *sign = [signs[name] UTF8String];
        [overlay_observers addObject:[NSNotificationCenter.defaultCenter addObserverForName:name object:nil queue:nil
            usingBlock:^(__unused NSNotification *note) { look_for_the_game(sign); }]];
    }
    /* and a look twice a second for the first minute, in case none of those come */
    overlay_poll = dispatch_source_create(DISPATCH_SOURCE_TYPE_TIMER, 0, 0, dispatch_get_main_queue());
    __block int looks = 0;
    dispatch_source_set_timer(overlay_poll, dispatch_time(DISPATCH_TIME_NOW, NSEC_PER_SEC / 2), NSEC_PER_SEC / 2, NSEC_PER_SEC / 10);
    dispatch_source_set_event_handler(overlay_poll, ^{
        look_for_the_game("found while looking");
        if (++looks >= 120 && !overlay_shown) {
            fprintf(stderr, "Blockintosh: no game window appeared in a minute; no launch overlay\n");
            stop_watching_for_the_game();
        }
    });
    dispatch_resume(overlay_poll);
}

/* The host started Wine in this process (BOM_GAME_HOST_PID is its pid) but this process no longer runs the host:
 * Wine exec'd it into another loader (as Blockintosh Wine 9.0's Rosetta AVX re-exec did through its bare
 * lib/wine/x86_64-unix/wine). macOS then shows the game under that loader's name, with no Game Mode, overlay or quit
 * shortcuts, and nothing else fails, so say so in the launch log and its events (scripts/launcher_diagnostics.py). */
static void report_host_departure(void)
{
    const char *host = getenv("BOM_GAME_HOST_EXEC"), *host_pid = getenv("BOM_GAME_HOST_PID");
    char pid[32];
    snprintf(pid, sizeof(pid), "%d", getpid());
    if (!host || !*host || !host_pid || strcmp(host_pid, pid) || is_game_process()) return;
    char executable[PATH_MAX], resolved[PATH_MAX];
    uint32_t size = sizeof(executable);
    const char *current = _NSGetExecutablePath(executable, &size) ? "<unknown>"
                          : (realpath(executable, resolved) ? resolved : executable);
    fprintf(stderr, "BOM_GAME_HOST_LEFT pid=%d executable=%s host=%s\n"
            "Blockintosh: Wine replaced the game host with %s; macOS shows the game under that name, without the host "
            "app, Game Mode, the overlay or the quit shortcuts. Please report this with the launch log.\n",
            getpid(), current, host, current);
    const char *events = getenv("BOM_LAUNCH_EVENTS");
    if (!events || !*events) return;
    NSMutableDictionary *event = [@{@"type": @"game-host-left", @"pid": @(getpid()),
                                    @"executable": @(current), @"host": @(host)} mutableCopy];
    NSISO8601DateFormatter *time = [NSISO8601DateFormatter new];
    time.formatOptions |= NSISO8601DateFormatWithFractionalSeconds;
    event[@"time"] = [time stringFromDate:[NSDate date]];
    const char *attempt = getenv("BOM_LAUNCH_ATTEMPT");
    if (attempt && *attempt) event[@"attempt"] = @(attempt);
    NSData *json = [NSJSONSerialization dataWithJSONObject:event options:0 error:nil];
    int descriptor = json ? open(events, O_WRONLY | O_APPEND | O_NOFOLLOW | O_CLOEXEC) : -1;
    if (descriptor < 0) return;
    NSMutableData *line = [json mutableCopy];
    [line appendBytes:"\n" length:1];
    (void)!write(descriptor, line.bytes, line.length);
    close(descriptor);
}

@interface BOMGameOverlay : NSObject
@end
@implementation BOMGameOverlay
+ (void)load
{
    report_host_departure();
    if (!getenv("BOM_GAME_DIR") || !is_game_process()) return;
    BOOL wants_overlay = getenv("BOM_OVERLAY") && !strcmp(getenv("BOM_OVERLAY"), "1");
    fprintf(stderr, "Blockintosh: launch overlay %s\n", wants_overlay ? "waiting for the game's window" : "off for this launch");
    dispatch_async(dispatch_get_main_queue(), ^{
        watch_controllers();
        if (wants_overlay) watch_for_the_game();
    });
}
@end
