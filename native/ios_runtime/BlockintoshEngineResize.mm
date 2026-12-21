// Blockintosh Native: Minecraft for iOS follows its window's size.
//
// On iOS the game's screen only changes size when the device rotates, so the engine is told its size once: the view
// controller's -initView passes -width and -height to two of its IMinecraftGame's virtual methods (the rendering size
// and the UI size). Vibrant Visuals draws through MetalKit and follows a window resize anyway, but every other
// graphics mode (Fancy) keeps rendering, and laying out its UI, at the size from launch, boxed or stretched in the
// window. After the game's view lays out at a new size, this calls those two methods with the new size, as -initView
// did; the engine then resets its renderer and lays its UI out again.
//
// The two methods are found in -initView itself, not hard-coded: its last two virtual calls (load from the vtable,
// then branch to it). They are adjacent slots (0x300 and 0x310 in 1.26.62); anything else turns this off.
//
// On by default; BOM_ENGINE_RESIZE=0 turns it off for comparison.
#import <Foundation/Foundation.h>
#import <UIKit/UIKit.h>
#import <objc/message.h>
#import <objc/runtime.h>
#import "PearRuntime.h"

static ptrdiff_t gGameOffset;    // the view controller's _minecraftGame (unique_ptr<IMinecraftGame>)
static size_t gSetters[2];       // vtable byte offsets of the rendering and UI size setters
static int gWidth, gHeight;      // the size the engine was last told
static BOOL gPending;

/// The last two "ldr xN, [xM, #imm]; blr xN" pairs in -initView: its calls to the size setters.
static BOOL BOMFindSizeSetters(IMP initView) {
    const uint32_t *code = (const uint32_t *)(void *)initView;
    size_t found[16];
    int count = 0;
    for (int i = 0; i < 2048; i++) {
        uint32_t instruction = code[i];
        if (instruction == 0xd65f03c0) break;                      // ret
        if ((instruction & 0xffc00000) != 0xf9400000) continue;     // ldr x, [x, #imm] (64-bit, unsigned offset)
        uint32_t next = code[i + 1];
        if ((next & 0xfffffc1f) != 0xd63f0000 || ((next >> 5) & 31) != (instruction & 31)) continue;   // blr that x
        if (count < 16) found[count++] = ((instruction >> 10) & 0xfff) * 8;
    }
    if (count < 2) return NO;
    gSetters[0] = found[count - 2];
    gSetters[1] = found[count - 1];
    return gSetters[1] == gSetters[0] + 0x10;
}

static int BOMIntMessage(id target, SEL selector) {
    return ((int (*)(id, SEL))objc_msgSend)(target, selector);
}

/// Tells the engine the view controller's current size, if it changed.
static void BOMApplySize(UIViewController *controller) {
    void *game = *(void **)((char *)(__bridge void *)controller + gGameOffset);
    if (!game) return;   // the game isn't created yet: -initView tells it
    int width = BOMIntMessage(controller, @selector(width)), height = BOMIntMessage(controller, @selector(height));
    if (width <= 0 || height <= 0) return;
    if (!gWidth) {   // the first look after launch: -initView already told it this size
        gWidth = width; gHeight = height;
        return;
    }
    if (width == gWidth && height == gHeight) return;
    void **table = *(void ***)game;
    ((void (*)(void *, int, int))table[gSetters[0] / sizeof(void *)])(game, width, height);
    ((void (*)(void *, int, int))table[gSetters[1] / sizeof(void *)])(game, width, height);
    if (getenv("BOM_DIAGNOSTICS"))
        PearLog(@"[Blockintosh][resize] told the game its size: %dx%d (was %dx%d)", width, height, gWidth, gHeight);
    gWidth = width; gHeight = height;
}

__attribute__((constructor)) static void BOMEngineResizeInit(void) {
    const char *setting = getenv("BOM_ENGINE_RESIZE");
    if (setting && strcmp(setting, "0") == 0) return;
    Class controller = NSClassFromString(@"minecraftpeViewControllerBase");
    Ivar game = controller ? class_getInstanceVariable(controller, "_minecraftGame") : NULL;
    Method initView = controller ? class_getInstanceMethod(controller, NSSelectorFromString(@"initView")) : NULL;
    Method layout = controller ? class_getInstanceMethod(controller, @selector(viewDidLayoutSubviews)) : NULL;
    if (!game || !initView || !layout || !class_getInstanceMethod(controller, @selector(width)) ||
        !class_getInstanceMethod(controller, @selector(height))) return;
    if (!BOMFindSizeSetters(method_getImplementation(initView))) {
        PearLog(@"[Blockintosh][resize] this game's size setters weren't found; it won't follow window resizes");
        return;
    }
    gGameOffset = ivar_getOffset(game);
    IMP original = method_getImplementation(layout);
    method_setImplementation(layout, imp_implementationWithBlock(^(UIViewController *self) {
        ((void (*)(id, SEL))original)(self, @selector(viewDidLayoutSubviews));
        // Once per run-loop pass: a drag lays the view out many times.
        if (gPending) return;
        gPending = YES;
        __weak UIViewController *weakSelf = self;
        dispatch_async(dispatch_get_main_queue(), ^{
            gPending = NO;
            UIViewController *strongSelf = weakSelf;
            if (strongSelf) BOMApplySize(strongSelf);
        });
    }));
    PearLog(@"[Blockintosh][resize] the game follows window resizes (size setters at vtable +%#zx, +%#zx)",
            gSetters[0], gSetters[1]);
}
