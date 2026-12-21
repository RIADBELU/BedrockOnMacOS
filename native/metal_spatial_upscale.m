/* MetalFX spatial upscaling for renderers without a scaler of their own (D3DMetal, GPTK 3 and 4).
 *
 * With BOM_METALFX_SPATIAL_FACTOR set (1.5, 1.75 or 2), Blockintosh Wine shows the game the main display divided by
 * that factor (D3DMETAL_METALFX_CONFIG), so it renders at the smaller size and sizes its layer's drawables to it
 * (setDrawableSize:). Here the layer keeps the view's native size instead, and the renderer is handed a drawable
 * whose texture is an offscreen one of the size it asked for. When the renderer presents that drawable through a
 * command buffer, a MetalFX spatial scaler is encoded into the same command buffer, upscaling the frame into the
 * real, native-size drawable, which is then presented in its place. Same command buffer, same queue order: the
 * frame is finished before the scaler reads it, and the scaler before the drawable is shown.
 *
 * MetalFX's spatial scaler has no sharpness control. With BOM_METALFX_SHARPNESS (0 to 1) above 0, the upscaled frame
 * is then sharpened by contrast-adaptive sharpening: each pixel moves away from its four neighbours' average, by less
 * where they already differ strongly, so soft detail sharpens and hard edges do not ring.
 *
 * Renderers that upscale with MetalFX themselves (Mullion, VKD3D-Proton) get the sharpening alone: with
 * BOM_METALFX_SHARPEN_ONLY=1 and no factor, the renderer draws its native-size frame into an offscreen texture of the
 * drawable's size, which is sharpened into the drawable as it is presented.
 *
 * Only Wine's game layers (bom_is_wine_layer) at a size below the view's are scaled: anything else, or a frame the
 * renderer already draws at native size, passes through untouched. */
#import <QuartzCore/QuartzCore.h>
#import <Metal/Metal.h>
#import <MetalFX/MetalFX.h>
#import <objc/runtime.h>
#include <stdio.h>
#include <stdlib.h>
#include <math.h>
#include <string.h>

BOOL bom_is_wine_layer(CAMetalLayer *layer);

#define RING 3

static double spatial_factor(void)
{
    static double factor = -1;
    static dispatch_once_t once;
    dispatch_once(&once, ^{
        const char *value = getenv("BOM_METALFX_SPATIAL_FACTOR");
        char *end = NULL;
        double parsed = value ? strtod(value, &end) : 0;
        factor = value && end != value && !*end && parsed > 1.0 && parsed <= 4.0 ? parsed : 0;
        if (factor)
            fprintf(stderr, "BOM_METALFX_SPATIAL factor=%g\n", factor);
    });
    return factor;
}

static float spatial_sharpness(void)
{
    static float sharpness = -1;
    static dispatch_once_t once;
    dispatch_once(&once, ^{
        const char *value = getenv("BOM_METALFX_SHARPNESS");
        char *end = NULL;
        double parsed = value ? strtod(value, &end) : 0;
        sharpness = value && end != value && !*end && parsed > 0 ? (float)fmin(parsed, 1.0) : 0;
        const char *only = getenv("BOM_METALFX_SHARPEN_ONLY");
        if (sharpness > 0 && (spatial_factor() || (only && !strcmp(only, "1"))))
            fprintf(stderr, "BOM_METALFX_SPATIAL sharpness=%g\n", sharpness);
    });
    return sharpness;
}

static NSString *const sharpen_source = @
    "#include <metal_stdlib>\n"
    "using namespace metal;\n"
    "kernel void sharpen(texture2d<float, access::read> source [[texture(0)]],\n"
    "                    texture2d<float, access::write> destination [[texture(1)]],\n"
    "                    constant float &sharpness [[buffer(0)]], uint2 position [[thread_position_in_grid]]) {\n"
    "    uint2 size = uint2(destination.get_width(), destination.get_height());\n"
    "    if (position.x >= size.x || position.y >= size.y) return;\n"
    "    uint2 last = size - 1;\n"
    "    float4 centre = source.read(position);\n"
    "    float3 c = centre.rgb;\n"
    "    float3 n = source.read(uint2(position.x, position.y ? position.y - 1 : 0)).rgb;\n"
    "    float3 s = source.read(uint2(position.x, min(position.y + 1, last.y))).rgb;\n"
    "    float3 w = source.read(uint2(position.x ? position.x - 1 : 0, position.y)).rgb;\n"
    "    float3 e = source.read(uint2(min(position.x + 1, last.x), position.y)).rgb;\n"
    "    float3 low = min(c, min(min(n, s), min(w, e)));\n"
    "    float3 high = max(c, max(max(n, s), max(w, e)));\n"
    /* how far the neighbourhood is from clipping, relative to its brightest: little room, little sharpening */
    "    float3 amount = sqrt(saturate(min(low, 1.0 - high) / max(high, 1e-5)));\n"
    "    float3 weight = amount * (-1.0 / mix(8.0, 5.0, sharpness));\n"
    "    float3 result = (c + (n + s + w + e) * weight) / (1.0 + 4.0 * weight);\n"
    "    destination.write(float4(saturate(result), centre.a), position);\n"
    "}\n";

static id<MTLComputePipelineState> sharpen_pipeline(id<MTLDevice> device)
{
    static id<MTLComputePipelineState> pipeline;
    static dispatch_once_t once;
    dispatch_once(&once, ^{
        NSError *error = nil;
        id<MTLLibrary> library = [device newLibraryWithSource:sharpen_source options:nil error:&error];
        id<MTLFunction> function = [library newFunctionWithName:@"sharpen"];
        pipeline = function ? [device newComputePipelineStateWithFunction:function error:&error] : nil;
        if (!pipeline)
            fprintf(stderr, "BOM_METALFX_SPATIAL sharpening unavailable: %s\n",
                    error.localizedDescription.UTF8String ?: "no function");
    });
    return pipeline;
}

/* sharpening without scaling, for a renderer that upscales with MetalFX itself */
static BOOL sharpen_only(void)
{
    /* asked every frame: read the environment once */
    static BOOL only;
    static dispatch_once_t once;
    dispatch_once(&once, ^{
        const char *value = getenv("BOM_METALFX_SHARPEN_ONLY");
        only = !spatial_factor() && value && !strcmp(value, "1") && spatial_sharpness() > 0;
    });
    return only;
}

/* A layer's scaling state: the size the renderer asked for, its offscreen frames and the scaler. */
@interface BOMSpatialState : NSObject
@property CGSize appSize;
@property BOOL appSizeKnown;
@property(strong) id<MTLFXSpatialScaler> scaler;
@property(strong) id<MTLTexture> intermediate;
@property(strong) id<MTLTexture> sharpened;
@property(strong) NSMutableArray<id<MTLTexture>> *frames;
@property NSUInteger next;
@property MTLPixelFormat format;
@property CGSize outputSize;
@property(strong) id<MTLCommandQueue> queue;
@property BOOL reported;
@end
@implementation BOMSpatialState
@end

static char state_key;

static BOMSpatialState *state_for(CAMetalLayer *layer)
{
    @synchronized(layer) {
        BOMSpatialState *state = objc_getAssociatedObject(layer, &state_key);
        if (!state) {
            state = [BOMSpatialState new];
            objc_setAssociatedObject(layer, &state_key, state, OBJC_ASSOCIATION_RETAIN_NONATOMIC);
        }
        return state;
    }
}

static CGSize native_size(CAMetalLayer *layer)
{
    CGFloat scale = layer.contentsScale > 0 ? layer.contentsScale : 1;
    return CGSizeMake(floor(layer.bounds.size.width * scale + 0.5), floor(layer.bounds.size.height * scale + 0.5));
}

/* Scaling applies when the renderer asked for a size below the view's, in both directions. */
static BOOL scales(BOMSpatialState *state, CGSize native)
{
    return state.appSizeKnown && state.appSize.width >= 1 && state.appSize.height >= 1 &&
           native.width > state.appSize.width && native.height > state.appSize.height;
}

/* The scaled drawable the renderer sees: the real drawable, with the offscreen frame as its texture. */
@interface BOMScaledDrawable : NSProxy <CAMetalDrawable>
@property(strong) id<CAMetalDrawable> real;
@property(strong) id<MTLTexture> frame;
@property(weak) CAMetalLayer *owner;
@end

static void encode_upscale(id<MTLCommandBuffer> commandBuffer, BOMScaledDrawable *drawable);

@implementation BOMScaledDrawable
- (id<MTLTexture>)texture { return self.frame; }
- (CAMetalLayer *)layer { return self.real.layer; }
- (CFTimeInterval)presentedTime { return self.real.presentedTime; }
- (NSUInteger)drawableID { return self.real.drawableID; }
- (void)addPresentedHandler:(MTLDrawablePresentedHandler)block { [self.real addPresentedHandler:block]; }
/* A renderer that presents the drawable itself, not through its command buffer: upscale on a queue of our own. */
- (id<MTLCommandBuffer>)ownCommandBuffer
{
    BOMSpatialState *state = state_for(self.owner);
    @synchronized(state) {
        if (!state.queue) state.queue = [self.frame.device newCommandQueue];
    }
    id<MTLCommandBuffer> commandBuffer = [state.queue commandBuffer];
    encode_upscale(commandBuffer, self);
    return commandBuffer;
}
- (void)present
{
    id<MTLCommandBuffer> commandBuffer = [self ownCommandBuffer];
    [commandBuffer presentDrawable:self.real];
    [commandBuffer commit];
}
- (void)presentAtTime:(CFTimeInterval)presentationTime
{
    id<MTLCommandBuffer> commandBuffer = [self ownCommandBuffer];
    [commandBuffer presentDrawable:self.real atTime:presentationTime];
    [commandBuffer commit];
}
- (void)presentAfterMinimumDuration:(CFTimeInterval)duration
{
    id<MTLCommandBuffer> commandBuffer = [self ownCommandBuffer];
    [commandBuffer presentDrawable:self.real afterMinimumDuration:duration];
    [commandBuffer commit];
}
- (NSMethodSignature *)methodSignatureForSelector:(SEL)selector
{
    return [(NSObject *)self.real methodSignatureForSelector:selector];
}
- (void)forwardInvocation:(NSInvocation *)invocation
{
    [invocation invokeWithTarget:self.real];
}
@end

static void encode_upscale(id<MTLCommandBuffer> commandBuffer, BOMScaledDrawable *drawable)
{
    CAMetalLayer *layer = drawable.owner;
    if (!layer) return;
    BOMSpatialState *state = state_for(layer);
    id<MTLTexture> input = drawable.frame, output = drawable.real.texture;
    @synchronized(state) {
        id<MTLComputePipelineState> sharpen = spatial_sharpness() > 0 ? sharpen_pipeline(input.device) : nil;
        id<MTLTexture> target = input;
        /* a frame already at the drawable's size is only sharpened */
        if (input.width != output.width || input.height != output.height) {
        CGSize outputSize = CGSizeMake(output.width, output.height);
        if (!state.scaler || state.scaler.inputWidth != input.width || state.scaler.inputHeight != input.height ||
            !CGSizeEqualToSize(state.outputSize, outputSize) || state.scaler.colorTextureFormat != input.pixelFormat) {
            MTLFXSpatialScalerDescriptor *descriptor = [MTLFXSpatialScalerDescriptor new];
            descriptor.inputWidth = input.width;
            descriptor.inputHeight = input.height;
            descriptor.outputWidth = output.width;
            descriptor.outputHeight = output.height;
            descriptor.colorTextureFormat = input.pixelFormat;
            descriptor.outputTextureFormat = output.pixelFormat;
            descriptor.colorProcessingMode = MTLFXSpatialScalerColorProcessingModePerceptual;
            state.scaler = [descriptor newSpatialScalerWithDevice:input.device];
            state.outputSize = outputSize;
            state.intermediate = nil;
            state.sharpened = nil;
            fprintf(stderr, "BOM_METALFX_SPATIAL scaler %lux%lu -> %lux%lu format=%lu %s\n",
                    (unsigned long)input.width, (unsigned long)input.height, (unsigned long)output.width,
                    (unsigned long)output.height, (unsigned long)input.pixelFormat, state.scaler ? "ready" : "unavailable");
        }
        id<MTLFXSpatialScaler> scaler = state.scaler;
        if (!scaler) return;
        /* The scaler writes the drawable's texture when its usage allows and nothing follows it, else a native-size
         * texture: sharpened from there into the drawable (or a texture copied in), or copied in. */
        MTLTextureUsage needed = scaler.outputTextureUsage | (sharpen ? MTLTextureUsageShaderRead : 0);
        target = output;
        if (sharpen || (output.usage & needed) != needed) {
            if (!state.intermediate) {
                MTLTextureDescriptor *descriptor =
                    [MTLTextureDescriptor texture2DDescriptorWithPixelFormat:output.pixelFormat width:output.width
                                                                      height:output.height mipmapped:NO];
                descriptor.usage = needed;
                descriptor.storageMode = MTLStorageModePrivate;
                state.intermediate = [input.device newTextureWithDescriptor:descriptor];
            }
            target = state.intermediate;
        }
        scaler.colorTexture = input;
        scaler.inputContentWidth = input.width;
        scaler.inputContentHeight = input.height;
        scaler.outputTexture = target;
        [scaler encodeToCommandBuffer:commandBuffer];
        }
        if (sharpen) {
            id<MTLTexture> sharpened = output;
            if (!(output.usage & MTLTextureUsageShaderWrite)) {
                if (!state.sharpened) {
                    MTLTextureDescriptor *descriptor =
                        [MTLTextureDescriptor texture2DDescriptorWithPixelFormat:output.pixelFormat width:output.width
                                                                          height:output.height mipmapped:NO];
                    descriptor.usage = MTLTextureUsageShaderWrite;
                    descriptor.storageMode = MTLStorageModePrivate;
                    state.sharpened = [input.device newTextureWithDescriptor:descriptor];
                }
                sharpened = state.sharpened;
            }
            float amount = spatial_sharpness();
            id<MTLComputeCommandEncoder> compute = [commandBuffer computeCommandEncoder];
            [compute setComputePipelineState:sharpen];
            [compute setTexture:target atIndex:0];
            [compute setTexture:sharpened atIndex:1];
            [compute setBytes:&amount length:sizeof(amount) atIndex:0];
            [compute dispatchThreads:MTLSizeMake(output.width, output.height, 1)
               threadsPerThreadgroup:MTLSizeMake(16, 16, 1)];
            [compute endEncoding];
            target = sharpened;
        }
        if (target != output) {
            id<MTLBlitCommandEncoder> blit = [commandBuffer blitCommandEncoder];
            [blit copyFromTexture:target toTexture:output];
            [blit endEncoding];
        }
        if (!state.reported) {
            state.reported = YES;
            fprintf(stderr, "BOM_METALFX_SPATIAL first frame %lux%lu -> %lux%lu%s%s\n", (unsigned long)input.width,
                    (unsigned long)input.height, (unsigned long)output.width, (unsigned long)output.height,
                    sharpen ? " sharpened" : "", target != output ? " (through a copy)" : "");
        }
    }
}

/* The renderer's command buffers present a scaled drawable as its upscaled real one. Their class is the device's
 * (one command buffer of a queue of our own shows it); presentDrawable: and its variants are replaced on it. */
static void hook_command_buffers(id<MTLDevice> device)
{
    static dispatch_once_t once;
    dispatch_once(&once, ^{
        id<MTLCommandQueue> queue = [device newCommandQueue];
        Class class = [[queue commandBuffer] class];
        if (!class) return;
        struct { SEL selector; int kind; } hooks[] = {
            {@selector(presentDrawable:), 0},
            {@selector(presentDrawable:atTime:), 1},
            {@selector(presentDrawable:afterMinimumDuration:), 2},
        };
        for (size_t i = 0; i < sizeof(hooks) / sizeof(hooks[0]); i++) {
            SEL selector = hooks[i].selector;
            Method method = class_getInstanceMethod(class, selector);
            if (!method) continue;
            IMP original = method_getImplementation(method);
            const char *types = method_getTypeEncoding(method);
            IMP replacement;
            if (hooks[i].kind == 0) {
                replacement = imp_implementationWithBlock(^(id commandBuffer, id drawable) {
                    if ([drawable isProxy] && object_getClass(drawable) == [BOMScaledDrawable class]) {
                        encode_upscale(commandBuffer, drawable);
                        drawable = ((BOMScaledDrawable *)drawable).real;
                    }
                    ((void (*)(id, SEL, id))original)(commandBuffer, selector, drawable);
                });
            } else {
                replacement = imp_implementationWithBlock(^(id commandBuffer, id drawable, CFTimeInterval time) {
                    if ([drawable isProxy] && object_getClass(drawable) == [BOMScaledDrawable class]) {
                        encode_upscale(commandBuffer, drawable);
                        drawable = ((BOMScaledDrawable *)drawable).real;
                    }
                    ((void (*)(id, SEL, id, CFTimeInterval))original)(commandBuffer, selector, drawable, time);
                });
            }
            /* added to this class alone when it inherits the method, so other classes keep theirs */
            if (!class_addMethod(class, selector, replacement, types))
                method_setImplementation(method, replacement);
        }
        fprintf(stderr, "BOM_METALFX_SPATIAL presents through %s\n", class_getName(class));
    });
}

/* Before the layer hands out a drawable: keep it at the view's native size while the renderer renders smaller. */
void bom_spatial_prepare(CAMetalLayer *layer, BOOL wine)
{
    if (wine && sharpen_only() && layer.framebufferOnly) layer.framebufferOnly = NO;
    if (!wine || !spatial_factor()) return;
    BOMSpatialState *state = state_for(layer);
    CGSize native = native_size(layer);
    if (!scales(state, native)) return;
    if (layer.framebufferOnly) layer.framebufferOnly = NO;
    CGSize current = layer.drawableSize;
    if (current.width != native.width || current.height != native.height) {
        /* the original setter: the replaced one records what the renderer asks for */
        static void (*set)(id, SEL, CGSize);
        static dispatch_once_t once;
        dispatch_once(&once, ^{
            set = (void (*)(id, SEL, CGSize))class_getMethodImplementation([CAMetalLayer class],
                                                                             @selector(bom_spatial_setDrawableSize:));
        });
        set(layer, @selector(setDrawableSize:), native);
    }
}

/* The drawable the renderer gets: the real one, or a scaled one around it whose texture is the renderer's size. */
id<CAMetalDrawable> bom_spatial_drawable(CAMetalLayer *layer, id<CAMetalDrawable> drawable, BOOL wine)
{
    if (!drawable || !wine || !(spatial_factor() || sharpen_only())) return drawable;
    BOMSpatialState *state = state_for(layer);
    BOOL scaling = spatial_factor() && scales(state, CGSizeMake(drawable.texture.width, drawable.texture.height));
    if (!scaling && !sharpen_only()) return drawable;
    hook_command_buffers(layer.device ?: drawable.texture.device);
    id<MTLTexture> frame;
    @synchronized(state) {
        /* the renderer's size when scaling, the drawable's when only sharpening */
        NSUInteger width = scaling ? (NSUInteger)state.appSize.width : drawable.texture.width;
        NSUInteger height = scaling ? (NSUInteger)state.appSize.height : drawable.texture.height;
        MTLPixelFormat format = drawable.texture.pixelFormat;
        if (!state.frames || state.format != format || state.frames.firstObject.width != width ||
            state.frames.firstObject.height != height) {
            MTLTextureDescriptor *descriptor = [MTLTextureDescriptor texture2DDescriptorWithPixelFormat:format
                                                                                                  width:width
                                                                                                 height:height
                                                                                              mipmapped:NO];
            descriptor.usage = MTLTextureUsageRenderTarget | MTLTextureUsageShaderRead | MTLTextureUsageShaderWrite;
            descriptor.storageMode = MTLStorageModePrivate;
            state.frames = [NSMutableArray arrayWithCapacity:RING];
            for (int i = 0; i < RING; i++) {
                id<MTLTexture> texture = [drawable.texture.device newTextureWithDescriptor:descriptor];
                if (!texture) { state.frames = nil; return drawable; }
                texture.label = @"Blockintosh MetalFX input";
                [state.frames addObject:texture];
            }
            state.format = format;
            state.next = 0;
            fprintf(stderr, "BOM_METALFX_SPATIAL frames %lux%lu format=%lu\n", (unsigned long)width,
                    (unsigned long)height, (unsigned long)format);
        }
        frame = state.frames[state.next];
        state.next = (state.next + 1) % RING;
    }
    BOMScaledDrawable *scaled = [BOMScaledDrawable alloc];
    scaled.real = drawable;
    scaled.frame = frame;
    scaled.owner = layer;
    return scaled;
}

@interface CAMetalLayer (BlockintoshSpatialUpscale)
- (void)bom_spatial_setDrawableSize:(CGSize)size;
@end

@implementation CAMetalLayer (BlockintoshSpatialUpscale)
+ (void)load
{
    if (!spatial_factor()) return;
    method_exchangeImplementations(class_getInstanceMethod(self, @selector(setDrawableSize:)),
                                   class_getInstanceMethod(self, @selector(bom_spatial_setDrawableSize:)));
}
/* What the renderer asks for is the size it renders at; the layer itself stays at the view's size. */
- (void)bom_spatial_setDrawableSize:(CGSize)size
{
    if (bom_is_wine_layer(self)) {
        BOMSpatialState *state = state_for(self);
        state.appSize = size;
        state.appSizeKnown = YES;
        CGSize native = native_size(self);
        if (scales(state, native)) {
            [self bom_spatial_setDrawableSize:native];
            return;
        }
    }
    [self bom_spatial_setDrawableSize:size];
}
@end
