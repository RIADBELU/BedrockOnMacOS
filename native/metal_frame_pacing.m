/* Launcher-owned pacing for Wine's Metal-backed views. */
#import <QuartzCore/QuartzCore.h>
#import <Metal/Metal.h>
#import <AppKit/AppKit.h>
#import <objc/runtime.h>
#import <objc/message.h>
#include <stdlib.h>
#include <string.h>
#include <stdio.h>
#include <mach/mach.h>
#include <mach/mach_host.h>
#include <mach/mach_time.h>
#include <unistd.h>
#include <stdatomic.h>
#include <os/lock.h>
#include <IOKit/ps/IOPowerSources.h>
#include <IOKit/ps/IOPSKeys.h>

extern BOOL bom_hang_enabled(void);
extern void bom_hang_device(id<MTLDevice> device);
extern void bom_hang_window(NSWindow *window);
extern void bom_hang_tick(void);
extern void bom_hang_drawable(id<MTLDrawable> drawable);

/* The launcher's switches, read once: they are set before the game starts, and getenv walks the whole environment,
 * which the render thread used to do a dozen times a frame. The caps that change while the game runs come from the
 * game's focus, power source and temperature below, not from the environment. */
struct bom_config {
    unsigned long max_fps, background_fps, power_fps, thermal_fps, drawables;
    int vsync, present_trace;
    BOOL power_on_battery, opaque, surface_trace, performance_trace, latency_trace, geometry_trace, layer_trace,
         fullscreen;
};

static BOOL env_is(const char *name, const char *expected)
{
    const char *value = getenv(name);
    return value && !strcmp(value, expected);
}

static unsigned long env_fps(const char *name, unsigned long fallback)
{
    const char *value = getenv(name);
    char *end = NULL;
    unsigned long fps = value ? strtoul(value, &end, 10) : 0;
    return value && end != value && !*end && fps <= 1000 ? fps : fallback;
}

static const struct bom_config *config(void)
{
    static struct bom_config c;
    static dispatch_once_t once;
    dispatch_once(&once, ^{
        c.max_fps = env_fps("BOM_METAL_MAX_FPS", 0);
        c.background_fps = env_fps("BOM_METAL_BACKGROUND_FPS", 30);
        /* Battery saver: BOM_METAL_POWER_FPS while on battery, or always with BOM_METAL_POWER_MODE=always */
        c.power_fps = env_fps("BOM_METAL_POWER_FPS", 0);
        c.power_on_battery = !env_is("BOM_METAL_POWER_MODE", "always");
        /* The step-down when the Mac is hot or in Low Power Mode; 0 turns it off */
        c.thermal_fps = env_fps("BOM_METAL_THERMAL_FPS", 45);
        /* 2 or 3 fixes the pool; otherwise two, and three once VSync keeps halving the frame rate */
        c.drawables = env_is("BOM_METAL_DRAWABLE_COUNT", "3") ? 3 : env_is("BOM_METAL_DRAWABLE_COUNT", "2") ? 2 : 0;
        c.vsync = env_is("BOM_METAL_VSYNC", "0") ? 0 : env_is("BOM_METAL_VSYNC", "1") ? 1 : -1;
        c.present_trace = env_is("BOM_METAL_PRESENT_TRACE", "2") ? 2 : env_is("BOM_METAL_PRESENT_TRACE", "1") ? 1 : 0;
        c.opaque = getenv("BOM_METAL_OPAQUE") != NULL;
        c.surface_trace = getenv("BOM_METAL_SURFACE_TRACE") != NULL;
        c.performance_trace = bom_hang_enabled() || env_is("BOM_METAL_PERFORMANCE_TRACE", "1");
        c.latency_trace = env_is("BOM_INPUT_LATENCY_TRACE", "1");
        c.geometry_trace = getenv("BOM_METAL_GEOMETRY_TRACE") != NULL;
        c.layer_trace = getenv("BOM_METAL_LAYER_TRACE") != NULL;
        c.fullscreen = env_is("BOM_METAL_FULLSCREEN", "1");
    });
    return &c;
}

@interface BOMLatencySample : NSObject {
@public
    double start, previous, intervalTotal, intervalMax, limiterTotal, drawableTotal, drawableMax;
    unsigned frames, intervals;
}
@end
@implementation BOMLatencySample
@end

static BOOL latency_trace_enabled(void)
{
    return config()->latency_trace;
}

static void trace_frame_latency(CAMetalLayer *layer, double entry, double acquire, double finished)
{
    static char sampleKey;
    @synchronized(layer) {
        BOMLatencySample *sample = objc_getAssociatedObject(layer, &sampleKey);
        if (!sample) {
            sample = [BOMLatencySample new];
            sample->start = entry;
            objc_setAssociatedObject(layer, &sampleKey, sample, OBJC_ASSOCIATION_RETAIN_NONATOMIC);
        }
        if (sample->previous) {
            double interval = finished - sample->previous;
            sample->intervalTotal += interval;
            sample->intervalMax = fmax(sample->intervalMax, interval);
            sample->intervals++;
        }
        sample->previous = finished;
        sample->frames++;
        sample->limiterTotal += acquire - entry;
        sample->drawableTotal += finished - acquire;
        sample->drawableMax = fmax(sample->drawableMax, finished - acquire);
        if (finished - sample->start < 1) return;
        fprintf(stderr, "BOM_INPUT_FRAMES layer=%p spanSeconds=%.3f frames=%u intervalMeanMs=%.3f intervalMaxMs=%.3f helperMeanMs=%.3f drawableMeanMs=%.3f drawableMaxMs=%.3f vsync=%d drawableCount=%lu\n",
            (__bridge void *)layer, finished - sample->start, sample->frames,
            sample->intervals ? 1000 * sample->intervalTotal / sample->intervals : 0,
            1000 * sample->intervalMax, 1000 * sample->limiterTotal / sample->frames,
            1000 * sample->drawableTotal / sample->frames, 1000 * sample->drawableMax,
            layer.displaySyncEnabled, (unsigned long)layer.maximumDrawableCount);
        sample->start = finished;
        sample->frames = sample->intervals = 0;
        sample->intervalTotal = sample->intervalMax = sample->limiterTotal = 0;
        sample->drawableTotal = sample->drawableMax = 0;
    }
}

/* One summary line per second instead of one line per presented frame. */
static void trace_present(double age)
{
    static os_unfair_lock lock = OS_UNFAIR_LOCK_INIT;
    static double start, total, maximum;
    static unsigned count;
    double now = CACurrentMediaTime();
    os_unfair_lock_lock(&lock);
    if (!start) start = now;
    total += age;
    maximum = fmax(maximum, age);
    count++;
    if (now - start >= 1) {
        fprintf(stderr, "BOM_INPUT_PRESENT spanSeconds=%.3f frames=%u acquireToPresentMeanMs=%.3f acquireToPresentMaxMs=%.3f\n",
                now - start, count, 1000 * total / count, 1000 * maximum);
        start = now;
        total = maximum = 0;
        count = 0;
    }
    os_unfair_lock_unlock(&lock);
}

static BOOL performance_trace_enabled(void)
{
    return config()->performance_trace;
}

/* The Metal device behind the game's layer, so the memory line can separate
 * Metal's own allocations from the rest of the footprint. phys_footprint
 * counts GPU and IOKit memory next to the ordinary heap, which is why the
 * footprint alone cannot say which of the two grew. Retained once and never
 * released: the device outlives every frame, and this is a debug build. */
static void * _Atomic traced_device;

static void remember_device(id<MTLDevice> device)
{
    bom_hang_device(device);
    if (!device || atomic_load(&traced_device)) return;
    void *expected = NULL;
    /* Held as a void * so the atomic stays outside ARC's ownership rules. */
    if (atomic_compare_exchange_strong(&traced_device, &expected, (__bridge void *)device))
        CFRetain((CFTypeRef)device);
}

/* Frames the game's layer delivered, and the longest gap between two, since the last memory sample
 * (BOM_METAL_PERFORMANCE_TRACE): the frame rate and worst hitch beside each memory reading. */
static _Atomic unsigned long long traced_frames;
static _Atomic double traced_worst_gap;

static void report_memory(const char *reason, double seconds)
{
    unsigned long long frames = 0;
    double worst = 0;
    if (!strcmp(reason, "sample")) {
        frames = atomic_exchange(&traced_frames, 0);
        worst = atomic_exchange(&traced_worst_gap, 0.0);
    }
    task_vm_info_data_t memory = {0};
    mach_msg_type_number_t count = TASK_VM_INFO_COUNT;
    if (task_info(mach_task_self(), TASK_VM_INFO, (task_info_t)&memory, &count) != KERN_SUCCESS)
        return;
    /* -1 distinguishes "no device seen yet" from a genuine zero. */
    long long allocated = -1;
    id<MTLDevice> device = (__bridge id<MTLDevice>)atomic_load(&traced_device);
    if (device) allocated = (long long)device.currentAllocatedSize;
    /* internal is the process's own anonymous memory, compressed is what the
     * compressor already holds for it, external is file-backed. A burst that
     * lands in metalAllocatedBytes is renderer-side; one that lands in
     * internalBytes is the game's own heap. */
    fprintf(stderr, "BOM_METAL_MEMORY pid=%d monotonic=%.3f reason=%s seconds=%.3f "
            "footprintBytes=%llu residentBytes=%llu metalAllocatedBytes=%lld "
            "internalBytes=%llu compressedBytes=%llu externalBytes=%llu framesSinceSample=%llu worstFrameMs=%.1f\n",
            getpid(), CACurrentMediaTime(), reason, seconds,
            (unsigned long long)memory.phys_footprint, (unsigned long long)memory.resident_size,
            allocated, (unsigned long long)memory.internal,
            (unsigned long long)memory.compressed, (unsigned long long)memory.external, frames, 1000 * worst);
}

/* Freeze watchdog. The frame-gap report above only fires once rendering
 * resumes, so it says a stall happened but never where the process was stuck.
 * This notices the stall while it is still in progress.
 *
 * These counters do not unwind stacks. The opt-in Python supervisor also
 * captures a bounded sample, preserving raw Wine syscall registers separately.
 * Earlier sample results require care: the game is x86-64 under
 * Rosetta, and an unreliable unwind can show every thread
 * came back as 500 frames of __wine_syscall_dispatcher over one wait. These
 * readings are kernel accounting instead, which Rosetta does not affect:
 * system-wide paging and compressor counters, the task's own CPU time, and
 * each thread's run state. Together they separate the two candidate causes.
 * Memory pressure: decompressions and pageins jump while CPU time barely
 * moves and no thread is running. A lock or a compute hitch: CPU time climbs,
 * or a thread sits in TH_STATE_RUNNING. */
static _Atomic double last_drawable_time;
static _Atomic int freeze_in_progress;
static _Atomic int freeze_reports;
static dispatch_source_t freeze_timer;

#define FREEZE_SECONDS 2.0
#define FREEZE_REPORT_LIMIT 5

/* Counters read at the last completed frame, so the deltas below cover the
 * stall itself rather than an arbitrary window inside it. */
struct freeze_baseline {
    double captured;
    uint64_t compressions, decompressions, pageins, pageouts, faults;
    uint64_t cpu_nanoseconds;
    unsigned compressor_pages, free_pages;
};

static struct freeze_baseline freeze_before;
static os_unfair_lock freeze_lock = OS_UNFAIR_LOCK_INIT;

static uint64_t task_cpu_nanoseconds(void)
{
    task_absolutetime_info_data_t info = {0};
    mach_msg_type_number_t count = TASK_ABSOLUTETIME_INFO_COUNT;
    if (task_info(mach_task_self(), TASK_ABSOLUTETIME_INFO, (task_info_t)&info, &count) != KERN_SUCCESS)
        return 0;
    /* Includes threads that have already exited, so a stall cannot hide work
     * by finishing and tearing its thread down before the watchdog looks. */
    static mach_timebase_info_data_t timebase;
    static dispatch_once_t once;
    dispatch_once(&once, ^{ mach_timebase_info(&timebase); });
    if (!timebase.denom) return 0;
    __uint128_t ticks = (__uint128_t)info.total_user + info.total_system;
    return (uint64_t)(ticks * timebase.numer / timebase.denom);
}

static BOOL read_baseline(struct freeze_baseline *out)
{
    vm_statistics64_data_t vm = {0};
    mach_msg_type_number_t count = HOST_VM_INFO64_COUNT;
    if (host_statistics64(mach_host_self(), HOST_VM_INFO64, (host_info64_t)&vm, &count) != KERN_SUCCESS)
        return NO;
    out->captured = CACurrentMediaTime();
    out->compressions = vm.compressions;
    out->decompressions = vm.decompressions;
    out->pageins = vm.pageins;
    out->pageouts = vm.pageouts;
    out->faults = vm.faults;
    out->compressor_pages = vm.compressor_page_count;
    out->free_pages = vm.free_count;
    out->cpu_nanoseconds = task_cpu_nanoseconds();
    return YES;
}

/* Called from the frame heartbeat, so this snapshot predates any stall. */
static void record_freeze_baseline(void)
{
    struct freeze_baseline now;
    if (!read_baseline(&now)) return;
    os_unfair_lock_lock(&freeze_lock);
    freeze_before = now;
    os_unfair_lock_unlock(&freeze_lock);
}

/* Per-thread run states. Nothing here unwinds a stack, so Rosetta's
 * translated frames do not matter: the counts come from the kernel. */
static void report_thread_states(void)
{
    thread_act_array_t threads = NULL;
    mach_msg_type_number_t total = 0;
    if (task_threads(mach_task_self(), &threads, &total) != KERN_SUCCESS) return;
    unsigned running = 0, stopped = 0, waiting = 0, uninterruptible = 0, halted = 0, other = 0;
    char busiest[512] = "";
    size_t used = 0;
    for (mach_msg_type_number_t i = 0; i < total; i++) {
        thread_basic_info_data_t info = {0};
        mach_msg_type_number_t count = THREAD_BASIC_INFO_COUNT;
        if (thread_info(threads[i], THREAD_BASIC_INFO, (thread_info_t)&info, &count) != KERN_SUCCESS)
            continue;
        switch (info.run_state) {
            case TH_STATE_RUNNING: running++; break;
            case TH_STATE_STOPPED: stopped++; break;
            case TH_STATE_WAITING: waiting++; break;
            case TH_STATE_UNINTERRUPTIBLE: uninterruptible++; break;
            case TH_STATE_HALTED: halted++; break;
            default: other++; break;
        }
        /* Name the threads that are actually on a core: with memory pressure
         * this list is empty, with a spin or a compute hitch it is not. */
        if (info.run_state == TH_STATE_RUNNING && used < sizeof(busiest) - 64)
            used += (size_t)snprintf(busiest + used, sizeof(busiest) - used, "%s%u/cpu=%d/sec=%u",
                                     used ? "," : "", (unsigned)threads[i],
                                     info.cpu_usage, (unsigned)info.user_time.seconds);
        mach_port_deallocate(mach_task_self(), threads[i]);
    }
    vm_deallocate(mach_task_self(), (vm_address_t)threads, total * sizeof(thread_act_t));
    fprintf(stderr, "BOM_METAL_FREEZE_THREADS pid=%d total=%u running=%u waiting=%u uninterruptible=%u stopped=%u halted=%u other=%u onCpu=[%s]\n",
            getpid(), (unsigned)total, running, waiting, uninterruptible, stopped, halted, other, busiest);
}

static void capture_freeze(double elapsed)
{
    if (atomic_fetch_add(&freeze_reports, 1) >= FREEZE_REPORT_LIMIT) return;
    report_memory("freeze-detected", elapsed);

    struct freeze_baseline before, now;
    os_unfair_lock_lock(&freeze_lock);
    before = freeze_before;
    os_unfair_lock_unlock(&freeze_lock);
    if (before.captured <= 0 || !read_baseline(&now)) {
        fprintf(stderr, "BOM_METAL_FREEZE_BEGIN pid=%d seconds=%.3f counters=unavailable\n", getpid(), elapsed);
        report_thread_states();
        return;
    }

    double span = now.captured - before.captured;
    uint64_t cpu = now.cpu_nanoseconds > before.cpu_nanoseconds
                 ? now.cpu_nanoseconds - before.cpu_nanoseconds : 0;
    /* cpuBusyCores is CPU-seconds burned per wall second across the whole
     * process: near zero means the stall is not our own work. */
    fprintf(stderr, "BOM_METAL_FREEZE_BEGIN pid=%d seconds=%.3f spanSeconds=%.3f "
            "cpuNanoseconds=%llu cpuBusyCores=%.2f decompressions=%llu compressions=%llu "
            "pageins=%llu pageouts=%llu faults=%llu compressorPages=%u freePages=%u\n",
            getpid(), elapsed, span,
            (unsigned long long)cpu, span > 0 ? (double)cpu / (span * 1e9) : 0.0,
            (unsigned long long)(now.decompressions - before.decompressions),
            (unsigned long long)(now.compressions - before.compressions),
            (unsigned long long)(now.pageins - before.pageins),
            (unsigned long long)(now.pageouts - before.pageouts),
            (unsigned long long)(now.faults - before.faults),
            now.compressor_pages, now.free_pages);
    report_thread_states();
}

static void start_freeze_watchdog(void)
{
    static dispatch_once_t once;
    dispatch_once(&once, ^{
        dispatch_queue_t queue = dispatch_queue_create("dev.bedrockonmacos.freeze-watchdog", DISPATCH_QUEUE_SERIAL);
        freeze_timer = dispatch_source_create(DISPATCH_SOURCE_TYPE_TIMER, 0, 0, queue);
        dispatch_source_set_timer(freeze_timer, dispatch_time(DISPATCH_TIME_NOW, 0),
                                  500ull * NSEC_PER_MSEC, 100ull * NSEC_PER_MSEC);
        dispatch_source_set_event_handler(freeze_timer, ^{
            bom_hang_tick();
            double last = atomic_load(&last_drawable_time);
            if (last <= 0) return;
            double elapsed = CACurrentMediaTime() - last;
            if (elapsed >= FREEZE_SECONDS && !atomic_exchange(&freeze_in_progress, 1))
                capture_freeze(elapsed);
        });
        dispatch_resume(freeze_timer);
        fprintf(stderr, "BOM_METAL_FREEZE_WATCHDOG armed threshold=%.1fs limit=%d\n",
                FREEZE_SECONDS, FREEZE_REPORT_LIMIT);
    });
}

/* Mullion attaches its own layer without setting a CALayer delegate. Track
 * that explicit attachment without changing the renderer's delegate/lifetime. */
static char wine_view_key;
@interface BOMMetalLayerOwner : NSObject
@property(weak) NSView *view;
@end
@implementation BOMMetalLayerOwner
@end

@interface NSView (BlockintoshMetalOwner)
- (void)bom_setLayer:(CALayer *)layer;
@end
@implementation NSView (BlockintoshMetalOwner)
+ (void)load
{
    method_exchangeImplementations(class_getInstanceMethod(self, @selector(setLayer:)),
                                   class_getInstanceMethod(self, @selector(bom_setLayer:)));
}
- (void)bom_setLayer:(CALayer *)layer
{
    [self bom_setLayer:layer];
    if (layer && [layer isKindOfClass:[CAMetalLayer class]] &&
        !strcmp(class_getName([self class]), "MullionMetalView")) {
        BOMMetalLayerOwner *owner = [BOMMetalLayerOwner new];
        owner.view = self;
        objc_setAssociatedObject(layer, &wine_view_key, owner, OBJC_ASSOCIATION_RETAIN_NONATOMIC);
    }
}
@end

static BOOL is_wine_layer(CAMetalLayer *layer)
{
    if (objc_getAssociatedObject(layer, &wine_view_key)) return YES;
    /* -class, not object_getClass: KVO swaps in NSKVONotifying_* subclasses
     * after the first frames (seen on FEX), but -class keeps the original. */
    if (!strcmp(class_getName([layer class]), "WineMetalLayer")) return YES;
    // The renderers also use plain layers backed by their own Metal views.
    id delegate = layer.delegate;
    const char *name = delegate ? class_getName([delegate class]) : "";
    if (config()->layer_trace) {
        static char reportedKey;
        if (!objc_getAssociatedObject(layer, &reportedKey)) {
            objc_setAssociatedObject(layer, &reportedKey, @YES, OBJC_ASSOCIATION_RETAIN_NONATOMIC);
            fprintf(stderr, "BOM_METAL_LAYER class=%s delegate=%s\n", class_getName(object_getClass(layer)), name);
        }
    }
    return !strcmp(name, "WineMetalView") || !strcmp(name, "MullionMetalView");
}

BOOL bom_is_wine_layer(CAMetalLayer *layer) { return is_wine_layer(layer); }

/* MetalFX spatial upscaling for renderers without a scaler (metal_spatial_upscale.m) */
void bom_spatial_prepare(CAMetalLayer *layer, BOOL wine);
id<CAMetalDrawable> bom_spatial_drawable(CAMetalLayer *layer, id<CAMetalDrawable> drawable, BOOL wine);

/* A display with a camera housing: macOS's own full screen keeps windows below it and draws the strip beside it
 * black, whatever the app asks for. */
static BOOL screen_has_camera_housing(NSScreen *screen)
{
    /* Diagnostics: act as if this display had one, to check the game's full screen on a Mac without one. */
    const char *forced = getenv("BOM_METAL_FULLSCREEN_CAMERA_HOUSING");
    if (forced && !strcmp(forced, "1")) return YES;
    if (@available(macOS 12.0, *)) return screen.safeAreaInsets.top > 0;
    return NO;
}

/* The game's own full screen: its window covers the whole display, the strip beside the camera housing included,
 * and Wine hides the menu bar and Dock while it does. */
static BOOL covers_whole_screen(NSWindow *window)
{
    NSRect content = [window contentRectForFrameRect:window.frame], screen = window.screen.frame;
    return fabs(NSMinX(content) - NSMinX(screen)) < 1 && fabs(NSMinY(content) - NSMinY(screen)) < 1 &&
           fabs(NSWidth(content) - NSWidth(screen)) < 1 && fabs(NSHeight(content) - NSHeight(screen)) < 1;
}

/* F11, as a player presses it: Minecraft's own full screen toggle. Handed to Wine's window (-postKeyEvent:, which
 * its -keyDown: uses), so Windows gets VK_F11 and no system shortcut sees it; without that, posted to the app. */
static void press_f11(NSWindow *window)
{
    unichar f11 = NSF11FunctionKey;
    NSString *characters = [NSString stringWithCharacters:&f11 length:1];
    SEL post = NSSelectorFromString(@"postKeyEvent:");
    for (int i = 0; i < 2; i++) {
        NSEvent *event = [NSEvent keyEventWithType:i ? NSEventTypeKeyUp : NSEventTypeKeyDown location:NSZeroPoint
                                     modifierFlags:0 timestamp:NSProcessInfo.processInfo.systemUptime
                                      windowNumber:window.windowNumber context:nil characters:characters
                       charactersIgnoringModifiers:characters isARepeat:NO keyCode:0x67 /* kVK_F11 */];
        if ([window respondsToSelector:post])
            ((void (*)(id, SEL, NSEvent *))objc_msgSend)(window, post, event);
        else
            [NSApp postEvent:event atStart:NO];
    }
}

/* BOM_METAL_FULLSCREEN=1: the game starts in macOS's own full screen (the green button's, which Game Mode needs).
 * On a display with a camera housing it starts in Minecraft's own full screen instead, which fills the display
 * (see screen_has_camera_housing); if the game doesn't take it within a few seconds, macOS's is used after all.
 * Once per process, for the first game window that can go there: a player who leaves full screen stays windowed.
 * Wine refuses while its window is maximized or disabled, so the result is checked on the next tick, and a
 * window that never takes it is left alone after a few tries. Main thread only. */
static _Atomic int fullscreen_finished;

/* Whether the window observer still has full screen to do (it stops once that is done, unless tracing) */
static BOOL fullscreen_pending(void)
{
    return config()->fullscreen && !atomic_load(&fullscreen_finished);
}

static void enter_fullscreen_once(NSWindow *window)
{
    static int state; /* 0 not asked yet, 1 asked, 2 finished, 3 asked the game (F11) */
    static int tries, game_ticks;
    if (state == 2) return;
    if (!config()->fullscreen) { state = 2; atomic_store(&fullscreen_finished, 1); return; }
    if (state == 3) {
        if (covers_whole_screen(window)) {
            fprintf(stderr, "BOM_METAL_FULLSCREEN game full screen over the whole display\n");
            state = 2;
            atomic_store(&fullscreen_finished, 1);
        } else if (++game_ticks >= 5) {
            fprintf(stderr, "BOM_METAL_FULLSCREEN the game did not go to its own full screen; using macOS's\n");
            state = 0;
            tries = 0;
        }
        if (state == 3 || state == 2) return;
    }
    if (state == 0 && !game_ticks && !(window.styleMask & NSWindowStyleMaskFullScreen) &&
        window.visible && !window.miniaturized && screen_has_camera_housing(window.screen)) {
        if (covers_whole_screen(window)) {
            fprintf(stderr, "BOM_METAL_FULLSCREEN already in the game's full screen\n");
            state = 2;
            atomic_store(&fullscreen_finished, 1);
            return;
        }
        /* Windows gives the key to the window with focus: wait until the game's window has it. */
        if (!window.keyWindow && !getenv("BOM_METAL_FULLSCREEN_CAMERA_HOUSING")) {
            if (++tries > 30) {
                fprintf(stderr, "BOM_METAL_FULLSCREEN the game's window never had focus; using macOS's full screen\n");
                game_ticks = 1;
                tries = 0;
            }
            return;
        }
        fprintf(stderr, "BOM_METAL_FULLSCREEN display has a camera housing: asking the game for its full screen\n");
        press_f11(window);
        state = 3;
        return;
    }
    if (window.styleMask & NSWindowStyleMaskFullScreen) {
        fprintf(stderr, "BOM_METAL_FULLSCREEN %s\n", state ? "entered" : "already");
        /* Windows must have the window where full screen put it: below the camera housing on a Mac with one.
         * Wine sends a frame from its resize handler; one more, after AppKit has settled, keeps clicks under the
         * pointer. */
        if (state && [window respondsToSelector:@selector(windowDidResize:)])
            [(id<NSWindowDelegate>)window windowDidResize:[NSNotification notificationWithName:NSWindowDidResizeNotification object:window]];
        state = 2;
        atomic_store(&fullscreen_finished, 1);
        return;
    }
    if (++tries > 15) {
        fprintf(stderr, "BOM_METAL_FULLSCREEN skipped: the window did not go to full screen\n");
        state = 2;
        atomic_store(&fullscreen_finished, 1);
        return;
    }
    if (!window.visible || window.miniaturized) return;
    if (!(window.collectionBehavior & NSWindowCollectionBehaviorFullScreenPrimary)) {
        /* A maximized Wine window can't go to full screen, and with MetalFX spatial upscaling the game's window
         * fills the smaller display it is shown, so it starts maximized. Wine's zoom button restores it, as a
         * player would click it before the green button; full screen follows on a later tick. */
        static BOOL restored;
        NSButton *zoom = [window standardWindowButton:NSWindowZoomButton];
        if (!restored && zoom.enabled) {
            restored = YES;
            fprintf(stderr, "BOM_METAL_FULLSCREEN restoring the maximized window first\n");
            [zoom performClick:nil];
        }
        return;
    }
    state = 1;
    [window toggleFullScreen:nil];
}

/* Report AppKit state on its main thread, without taking a screen capture.
 * Neither fullscreen geometry nor these flags prove actual Direct scanout.
 * Without BOM_METAL_SURFACE_TRACE or performance tracing it only puts the window in full screen, then stops: the
 * timer runs on the game's main thread. */
static void observe_window(CAMetalLayer *layer)
{
    static char observerKey, stateKey;
    @synchronized(layer) {
        if (objc_getAssociatedObject(layer, &observerKey)) return;
        objc_setAssociatedObject(layer, &observerKey, @YES, OBJC_ASSOCIATION_RETAIN_NONATOMIC);
    }
    __weak CAMetalLayer *weakLayer = layer;
    BOOL tracing = config()->surface_trace || performance_trace_enabled();
    dispatch_async(dispatch_get_main_queue(), ^{
        __block double lastMemory = 0;
        [NSTimer scheduledTimerWithTimeInterval:1 repeats:YES block:^(NSTimer *timer) {
            CAMetalLayer *current = weakLayer;
            if (!current || (!tracing && !fullscreen_pending())) { [timer invalidate]; return; }
            id delegate = current.delegate;
            if (![delegate isKindOfClass:[NSView class]])
                delegate = ((BOMMetalLayerOwner *)objc_getAssociatedObject(current, &wine_view_key)).view;
            if (![delegate isKindOfClass:[NSView class]]) return;
            NSView *view = delegate;
            NSWindow *window = view.window;
            if (!window || !window.screen) return;
            static dispatch_once_t identityOnce;
            dispatch_once(&identityOnce, ^{
                NSBundle *bundle = NSBundle.mainBundle;
                fprintf(stderr, "BOM_GAME_WINDOW_IDENTITY pid=%d bundle=%s executable=%s\n", getpid(),
                        (bundle.bundleIdentifier ?: @"<none>").UTF8String,
                        (bundle.executablePath ?: @"<none>").UTF8String);
            });
            bom_hang_window(window);
            enter_fullscreen_once(window);
            if (!tracing) return;
            NSRect frame = [window convertRectToScreen:[view convertRect:view.bounds toView:nil]];
            NSRect screen = window.screen.frame;
            BOOL coversScreen = fabs(NSMinX(frame) - NSMinX(screen)) < 1 &&
                                fabs(NSMinY(frame) - NSMinY(screen)) < 1 &&
                                fabs(NSWidth(frame) - NSWidth(screen)) < 1 &&
                                fabs(NSHeight(frame) - NSHeight(screen)) < 1;
            NSString *state = [NSString stringWithFormat:@"nativeFullscreen=%d coversScreen=%d windowOpaque=%d layerOpaque=%d drawable=%.0f,%.0f screen=%@ viewOnScreen=%@ viewBounds=%@ contentsScale=%.1f screenScale=%.1f",
                !!(window.styleMask & NSWindowStyleMaskFullScreen), coversScreen,
                window.opaque, current.opaque, current.drawableSize.width, current.drawableSize.height,
                NSStringFromRect(screen), NSStringFromRect(frame), NSStringFromRect(view.bounds),
                current.contentsScale, window.screen.backingScaleFactor];
            if (![objc_getAssociatedObject(current, &stateKey) isEqual:state]) {
                fprintf(stderr, "BOM_METAL_WINDOW %s\n", state.UTF8String);
                objc_setAssociatedObject(current, &stateKey, state, OBJC_ASSOCIATION_COPY_NONATOMIC);
            }
            double now = CACurrentMediaTime();
            if (performance_trace_enabled() && now - lastMemory >= 5) {
                report_memory("sample", 0);
                lastMemory = now;
            }
        }];
    });
}

/* Background frame cap: while the game is not the active app (the player
 * tabbed out, hid it, or switched Spaces), pace its Metal layer to at most
 * BOM_METAL_BACKGROUND_FPS (default 30, the launcher sets 15 to 60; 0 turns it off) to save power and
 * heat. A lower saved cap still wins. Full speed returns on activation. */
static _Atomic int bom_in_background = 0;

static unsigned long background_fps(void)
{
    return config()->background_fps;
}

static void observe_activation(void)
{
    if (!background_fps()) return;
    NSNotificationCenter *center = NSNotificationCenter.defaultCenter;
    [center addObserverForName:NSApplicationDidResignActiveNotification object:nil queue:nil
                    usingBlock:^(__unused NSNotification *note) {
        if (!atomic_exchange(&bom_in_background, 1))
            fprintf(stderr, "BOM_METAL_BACKGROUND capped=%lu\n", background_fps());
    }];
    [center addObserverForName:NSApplicationDidBecomeActiveNotification object:nil queue:nil
                    usingBlock:^(__unused NSNotification *note) {
        if (atomic_exchange(&bom_in_background, 0))
            fprintf(stderr, "BOM_METAL_BACKGROUND restored\n");
    }];
}

/* Power caps, in the foreground too. Battery saver caps the game at BOM_METAL_POWER_FPS on battery power (or always).
 * When the Mac reports a serious thermal state or Low Power Mode is on, it steps down to BOM_METAL_THERMAL_FPS (45),
 * and to 30 when critical; it returns to full speed once the Mac is back to nominal or fair. Checked every few
 * seconds on the main thread, which also notes the display's refresh rate for the pacing below. */
static _Atomic unsigned long power_cap, thermal_cap;
static _Atomic unsigned long display_hz; /* 0 while unknown */

static BOOL on_battery(void)
{
    CFTypeRef info = IOPSCopyPowerSourcesInfo();
    if (!info) return NO;
    CFStringRef source = IOPSGetProvidingPowerSourceType(info);
    BOOL battery = source && CFStringCompare(source, CFSTR(kIOPMBatteryPowerKey), 0) == kCFCompareEqualTo;
    CFRelease(info);
    return battery;
}

static void update_power_state(void)
{
    const struct bom_config *c = config();
    NSProcessInfoThermalState thermal = NSProcessInfo.processInfo.thermalState;
    BOOL lowPower = NSProcessInfo.processInfo.lowPowerModeEnabled;
    unsigned long hot = 0;
    if (c->thermal_fps && thermal >= NSProcessInfoThermalStateCritical) hot = c->thermal_fps < 30 ? c->thermal_fps : 30;
    else if (c->thermal_fps && (thermal >= NSProcessInfoThermalStateSerious || lowPower)) hot = c->thermal_fps;
    if (atomic_exchange(&thermal_cap, hot) != hot) {
        if (hot)
            fprintf(stderr, "BOM_METAL_THERMAL capped=%lu thermalState=%s lowPowerMode=%d\n", hot,
                    thermal >= NSProcessInfoThermalStateCritical ? "critical" :
                    thermal >= NSProcessInfoThermalStateSerious ? "serious" : "fair-or-nominal", lowPower);
        else
            fprintf(stderr, "BOM_METAL_THERMAL restored\n");
    }
    unsigned long saver = c->power_fps && (!c->power_on_battery || on_battery()) ? c->power_fps : 0;
    if (atomic_exchange(&power_cap, saver) != saver) {
        if (saver) fprintf(stderr, "BOM_METAL_POWER capped=%lu mode=%s\n", saver, c->power_on_battery ? "battery" : "always");
        else fprintf(stderr, "BOM_METAL_POWER restored\n");
    }
    NSWindow *window = NSApp.keyWindow ?: NSApp.mainWindow;
    NSScreen *screen = window.screen ?: NSScreen.mainScreen;
    if (screen.maximumFramesPerSecond > 0) atomic_store(&display_hz, (unsigned long)screen.maximumFramesPerSecond);
}

static void start_power_watch(void)
{
    static dispatch_once_t once;
    dispatch_once(&once, ^{
        static dispatch_source_t timer;
        timer = dispatch_source_create(DISPATCH_SOURCE_TYPE_TIMER, 0, 0, dispatch_get_main_queue());
        dispatch_source_set_timer(timer, dispatch_time(DISPATCH_TIME_NOW, 0), 5 * NSEC_PER_SEC, NSEC_PER_SEC);
        dispatch_source_set_event_handler(timer, ^{ update_power_state(); });
        dispatch_resume(timer);
    });
}

/* With VSync on, a cap that isn't a whole fraction of the refresh rate alternates short and long frames, which looks
 * like stutter. The automatic step-down rounds down to one that is: 45 is 30 at 60 Hz and 40 at 120 Hz. */
static unsigned long even_cap(unsigned long fps, BOOL vsync)
{
    unsigned long hz = atomic_load(&display_hz);
    if (!fps || !vsync || !hz || fps >= hz) return fps;
    return hz / ((hz + fps - 1) / fps);
}

/* The lowest cap that applies now: the saved limit, the background cap, Battery saver and the step-down. */
static unsigned long frame_cap(BOOL vsync)
{
    const struct bom_config *c = config();
    unsigned long caps[] = { c->max_fps, atomic_load(&bom_in_background) ? c->background_fps : 0,
                             atomic_load(&power_cap), even_cap(atomic_load(&thermal_cap), vsync) };
    unsigned long fps = 0;
    for (size_t i = 0; i < sizeof(caps) / sizeof(caps[0]); i++)
        if (caps[i] && (!fps || caps[i] < fps)) fps = caps[i];
    return fps;
}

/* Two drawables keep input latency low. But with VSync, a frame that misses its refresh holds the next one back too,
 * and the game drops to half the refresh rate (60 to 30) until it catches up, which players see as choppiness that
 * grows as the Mac warms up. When most frames for a few seconds in a row land a refresh late, the layer gets a third
 * drawable for the rest of the session so the next frame can start meanwhile. */
@interface BOMBufferingState : NSObject {
@public
    double last, windowStart;
    unsigned frames, late, windows;
    BOOL third;
}
@end
@implementation BOMBufferingState
@end

static NSUInteger drawable_count(CAMetalLayer *layer, BOOL vsync, unsigned long fps)
{
    const struct bom_config *c = config();
    if (c->drawables) return c->drawables;
    static char bufferingKey;
    BOMBufferingState *state;
    @synchronized(layer) {
        state = objc_getAssociatedObject(layer, &bufferingKey);
        if (!state) {
            state = [BOMBufferingState new];
            objc_setAssociatedObject(layer, &bufferingKey, state, OBJC_ASSOCIATION_RETAIN_NONATOMIC);
        }
    }
    if (state->third) return 3;
    double now = CACurrentMediaTime(), interval = state->last ? now - state->last : 0;
    unsigned long hz = atomic_load(&display_hz);
    state->last = now;
    /* Only uncapped VSync halves this way: a cap below the refresh rate, or the background cap, sets its own pace. */
    if (!vsync || !hz || fps || atomic_load(&bom_in_background)) {
        state->windowStart = 0;
        state->windows = 0;
        return 2;
    }
    if (!state->windowStart) {
        state->windowStart = now;
        state->frames = state->late = 0;
        return 2;
    }
    double period = 1.0 / hz;
    state->frames++;
    if (interval > 1.5 * period && interval < 2.5 * period) state->late++;
    if (now - state->windowStart >= 1) {
        /* At least half of a second's frames each a refresh late: the halving pattern, not a one-off hitch */
        BOOL halved = state->frames >= hz / 4 && state->late * 2 >= state->frames;
        state->windows = halved ? state->windows + 1 : 0;
        state->windowStart = now;
        state->frames = state->late = 0;
        if (state->windows >= 3) {
            state->third = YES;
            fprintf(stderr, "BOM_METAL_BUFFERING switching to three drawables: VSync kept missing refreshes at %lu Hz\n", hz);
            return 3;
        }
    }
    return 2;
}

@interface CAMetalLayer (BlockintoshPacing)
- (id<CAMetalDrawable>) bom_nextDrawable;
- (void) bom_setDisplaySyncEnabled:(BOOL)enabled;
@end

@implementation CAMetalLayer (BlockintoshPacing)
+ (void)load
{
    if (config()->surface_trace)
        fprintf(stderr, "BOM_METAL_HELPER_LOADED pid=%d architecture=%s\n", getpid(),
#if defined(__aarch64__)
                "arm64"
#else
                "x86_64"
#endif
        );
    method_exchangeImplementations(class_getInstanceMethod(self, @selector(nextDrawable)),
                                   class_getInstanceMethod(self, @selector(bom_nextDrawable)));
    method_exchangeImplementations(class_getInstanceMethod(self, @selector(setDisplaySyncEnabled:)),
                                   class_getInstanceMethod(self, @selector(bom_setDisplaySyncEnabled:)));
    observe_activation();
}

- (void)bom_setDisplaySyncEnabled:(BOOL)enabled
{
    if (config()->vsync >= 0 && is_wine_layer(self)) enabled = config()->vsync;
    [self bom_setDisplaySyncEnabled:enabled];
}

- (id<CAMetalDrawable>)bom_nextDrawable
{
    // Wine rendering threads need not drain Cocoa's temporary objects each
    // frame. Keep our per-frame NSNumber/NSString objects within a local pool.
    @autoreleasepool {
        const struct bom_config *c = config();
        BOOL wine = is_wine_layer(self);
        BOOL latencyTrace = latency_trace_enabled() && wine;
        double latencyEntry = latencyTrace ? CACurrentMediaTime() : 0;
        if (wine) {
            start_power_watch();
            /* Layer properties are set only when they differ: each set from the render thread opens a Core Animation
             * transaction. Also apply after construction: Wine need not call the setter itself. */
            if (c->vsync >= 0 && self.displaySyncEnabled != (BOOL)c->vsync)
                [self setDisplaySyncEnabled:c->vsync];
            BOOL vsync = self.displaySyncEnabled;
            unsigned long fps = frame_cap(vsync), hz = atomic_load(&display_hz);
            /* At or above the refresh rate VSync already paces the frames; a sleep on top drifts against it and
             * drops some. */
            if (fps && vsync && hz && fps >= hz) fps = 0;
            /* Bound the native presentation pool rather than allowing a third
             * drawable to hold another stale input frame, unless VSync keeps
             * halving the frame rate (drawable_count). Apply before the
             * first acquisition and after renderer reconfiguration. Keep a
             * diagnostic override for throughput-sensitive workloads. This
             * does not bound queues inside DXGI, the game, or the GPU. */
            NSUInteger drawableCount = drawable_count(self, vsync, fps);
            if (self.maximumDrawableCount != drawableCount) {
                self.maximumDrawableCount = drawableCount;
                fprintf(stderr, "BOM_METAL_BUFFERING drawableCount=%lu\n", (unsigned long)drawableCount);
            }
            if (c->opaque && (!self.opaque || self.presentsWithTransaction)) {
                // WineMetalView declares itself opaque but its plain CAMetalLayer
                // keeps Core Animation's non-opaque default. Fullscreen scanout
                // needs the layer's own opacity declaration, too.
                self.opaque = YES;
                self.presentsWithTransaction = NO;
            }
            if (c->surface_trace || c->performance_trace || fullscreen_pending()) observe_window(self);
            if (c->surface_trace || c->performance_trace) {
                static char surfaceKey;
                unsigned long long state = ((unsigned long long)self.pixelFormat << 2) |
                                           (self.opaque ? 1 : 0) | (self.presentsWithTransaction ? 2 : 0);
                NSNumber *previous = objc_getAssociatedObject(self, &surfaceKey);
                if (!previous || previous.unsignedLongLongValue != state) {
                    fprintf(stderr, "BOM_METAL_SURFACE opaque=%d transaction=%d pixelFormat=%lu\n",
                            self.opaque, self.presentsWithTransaction, (unsigned long)self.pixelFormat);
                    objc_setAssociatedObject(self, &surfaceKey, @(state), OBJC_ASSOCIATION_RETAIN_NONATOMIC);
                }
            }
            if (fps) {
                static char deadlineKey;
                @synchronized(self) {
                    double deadline = [objc_getAssociatedObject(self, &deadlineKey) doubleValue];
                    double now = CACurrentMediaTime(), interval = 1.0 / fps;
                    while (deadline > now) {
                        [NSThread sleepForTimeInterval:deadline - now];
                        now = CACurrentMediaTime();
                    }
                    deadline = !deadline || now - deadline >= interval ? now + interval : deadline + interval;
                    objc_setAssociatedObject(self, &deadlineKey, @(deadline), OBJC_ASSOCIATION_RETAIN_NONATOMIC);
                }
            }
        }
        /* Never hold the timing lock while waiting for the GPU. */
        BOOL trace = performance_trace_enabled() && wine;
        double started = trace ? CACurrentMediaTime() : 0;
        if (trace) {
            static char lastAcquireKey;
            double previous;
            @synchronized(self) {
                previous = [objc_getAssociatedObject(self, &lastAcquireKey) doubleValue];
                objc_setAssociatedObject(self, &lastAcquireKey, @(started), OBJC_ASSOCIATION_RETAIN_NONATOMIC);
            }
            if (previous && started - previous >= 0.5)
                report_memory("frame-gap", started - previous);
        }
        if (trace) { remember_device(self.device); start_freeze_watchdog(); }
        double latencyAcquire = latencyTrace ? CACurrentMediaTime() : 0;
        bom_spatial_prepare(self, wine);
        id<CAMetalDrawable> drawable = [self bom_nextDrawable];
        /* BOM_METAL_PRESENT_TRACE 1: one summary per second. 2: raw per-frame lines for probe-input-latency.py. */
        BOOL rawPresent = c->present_trace == 2;
        if (drawable && latencyTrace && c->present_trace) {
            double acquired = CACurrentMediaTime();
            [drawable addPresentedHandler:^(id<MTLDrawable> presented) {
                /* presentedTime is the system's presentation timestamp, not
                 * callback dispatch time. Zero means no valid measurement. */
                double shown = presented.presentedTime;
                if (shown < acquired || shown <= 0) return;
                if (rawPresent) fprintf(stderr, "BOM_INPUT_PRESENT acquireToPresentMs=%.6f\n", 1000 * (shown - acquired));
                else trace_present(shown - acquired);
            }];
        }
        if (latencyTrace) trace_frame_latency(self, latencyEntry, latencyAcquire, CACurrentMediaTime());
        if (trace) bom_hang_drawable(drawable);
        if (trace) {
            double finished = CACurrentMediaTime();
            double elapsed = finished - started;
            if (elapsed >= 0.5) report_memory("nextDrawable-wait", elapsed);
            /* Heartbeat for the watchdog, plus the end of any stall it caught.
             * The stall is measured from the previous drawable, not from this
             * call's start: a freeze inside game code sits between the calls. */
            start_freeze_watchdog();
            double preceding = atomic_exchange(&last_drawable_time, finished);
            if (drawable) {
                atomic_fetch_add(&traced_frames, 1);
                double gap = preceding > 0 ? finished - preceding : 0, worst = atomic_load(&traced_worst_gap);
                while (gap > worst && !atomic_compare_exchange_weak(&traced_worst_gap, &worst, gap)) {}
            }
            if (atomic_exchange(&freeze_in_progress, 0))
                fprintf(stderr, "BOM_METAL_FREEZE_END pid=%d monotonic=%.3f stalledSeconds=%.3f insideNextDrawable=%.3f\n",
                        getpid(), finished, preceding > 0 ? finished - preceding : 0.0, elapsed);
            /* Re-baseline the counters now the frame is done, so a stall that
             * starts after this point is measured from a clean starting point. */
            static _Atomic double lastBaseline;
            double baselineTime = atomic_load(&lastBaseline);
            if (finished - baselineTime >= 1 && atomic_compare_exchange_strong(&lastBaseline, &baselineTime, finished))
                record_freeze_baseline();
        }
        if (c->geometry_trace && wine) {
            static char sizeKey;
            CGSize size = CGSizeMake(self.bounds.size.width * self.contentsScale,
                                     self.bounds.size.height * self.contentsScale);
            NSString *description = [NSString stringWithFormat:@"%.0f,%.0f", size.width, size.height];
            if (![objc_getAssociatedObject(self, &sizeKey) isEqual:description]) {
                fprintf(stderr, "BOM_METAL_VIEW size=%s\n", description.UTF8String);
                objc_setAssociatedObject(self, &sizeKey, description, OBJC_ASSOCIATION_RETAIN_NONATOMIC);
            }
        }
        return bom_spatial_drawable(self, drawable, wine);
    }
}
@end
