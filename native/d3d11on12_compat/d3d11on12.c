/*
 * D3D11On12 for GPTK: lets a client DLL draw with Direct3D 11 on a game that renders with Direct3D 12 on D3DMetal.
 *
 * Client DLLs (DLL injection's Vesper and the like) draw their menus with Direct3D 11. On a Direct3D 12 game they ask
 * D3D11On12CreateDevice for a Direct3D 11 device that draws into the game's back buffers. D3DMetal's d3d11.dll has
 * that export but it only returns DXGI_ERROR_UNSUPPORTED, so the client runs and nothing of it is drawn. Blockintosh
 * loads this DLL into the game ahead of the player's DLLs (launcher_dll_injection.py). It never touches Apple's DLL on
 * disk: it points the loaded export at the function below.
 *
 * D3DMetal has no way to share a texture between its two renderers, so nothing is shared. The device handed back is
 * D3DMetal's own Direct3D 11 device, and a wrapped back buffer is a Direct3D 11 texture of the same size:
 *   AcquireWrappedResources   clears it to transparent
 *   (the client draws)
 *   ReleaseWrappedResources   reads it back, uploads it to a Direct3D 12 texture and draws that over the real back
 *                             buffer with the game's own command queue, premultiplied alpha
 * What the client draws therefore lands over the game's picture as it would have. What it can't do is read the game's
 * picture from the wrapped buffer (a blur of the world behind a menu sees transparent black).
 *
 * With LeviLamina in the game, the drawing waits for Present itself. A LeviLamina mod can write the frame's final
 * picture to the back buffer from its own Present hook (arke's shader packs do), after the client's hook has run, and
 * that would cover what was drawn in ReleaseWrappedResources. So this DLL registers the last Present hook LeviLamina
 * calls (ll::memory::hook, below every mod's priority) and draws there, onto the back buffer about to be shown.
 *
 * The device answers QueryInterface for ID3D11On12Device because it carries a copy of its vtable with QueryInterface
 * and Release replaced; D3DMetal's own vtable is left as it is.
 *
 * A client that draws with Direct2D (Latite) reaches Wine's d2d1, which keeps its pipeline state in a device context
 * state and swaps it in around every draw. D3DMetal has neither CreateDeviceContextState nor SwapDeviceContextState,
 * so the device and its context get them here (see "device context states" below). Direct2D also takes its target
 * as an IDXGISurface, which D3DMetal's textures don't answer for; a wrapped texture does (see "the wrapped texture
 * as a DXGI surface").
 *
 * BOM_D3D11ON12_LOG: optional file to append what it did to, and how much of a few frames the client covered.
 *
 * Copyright 2026 Blockintosh contributors. AGPL-3.0-only, as the rest of Blockintosh's own code.
 */
#define INITGUID
#define COBJMACROS
#define WIDL_C_INLINE_WRAPPERS
#include <windows.h>
#include <stdarg.h>
#include <stdio.h>
#include <string.h>
#include <stddef.h>
#include <d3d11.h>
#include <d3d11_1.h>
#include <d3d12.h>
#include <d3d11on12.h>
#include <dxgi1_4.h>
#include <d3dcompiler.h>

#define MAX_DEVICES 4
#define MAX_WRAPPED 8      /* a swap chain's back buffers */
#define MAX_PIPELINES 4    /* one per back buffer format */
#define VTABLE_SLOTS 80    /* ID3D11Device5 has 69 */
#define CONTEXT_SLOTS 160  /* ID3D11DeviceContext4 has 149 */
#define TEXTURE_SLOTS 24   /* ID3D11Texture2D1 has 12 */
#define SLOT(type, method) (offsetof(type, method) / sizeof(void *))

struct wrapped {
    ID3D11Texture2D *texture;          /* what the client draws to; one reference is ours */
    ULONG held;                        /* its reference count while only this DLL holds it */
    ID3D11RenderTargetView *view;
    ID3D11Texture2D *staging;
    ID3D12Resource *target;            /* the game's back buffer; not referenced, as the client must drop it to resize */
    ID3D12Resource *upload, *overlay;
    BYTE *mapped;
    D3D12_PLACED_SUBRESOURCE_FOOTPRINT footprint;
    D3D12_RESOURCE_STATES in_state, out_state;
    DXGI_FORMAT format;
    UINT width, height;
    IDXGISurface surface;              /* what the texture answers a query for IDXGISurface with: Direct2D's target */
    BOOL acquired, pending;            /* pending: read back, to draw at Present */
};

struct device {
    ID3D11On12Device on12;
    ID3D11Device *device11;            /* not referenced: this state lives as long as the device does */
    ID3D11DeviceContext *context11;    /* its immediate context; not referenced */
    void **vtable, **original;
    ID3D12Device *device12;
    ID3D12CommandQueue *queue;
    ID3D12CommandAllocator *allocator;
    ID3D12GraphicsCommandList *list;
    ID3D12Fence *fence;
    UINT64 fence_value;
    HANDLE event;
    ID3D12RootSignature *root;
    ID3D12DescriptorHeap *srv_heap, *rtv_heap;
    UINT srv_size, rtv_size;
    struct { DXGI_FORMAT format; ID3D12PipelineState *state; } pipelines[MAX_PIPELINES];
    ID3DBlob *vertex, *pixel;
    struct wrapped wrapped[MAX_WRAPPED];
    BOOL reported, failed;
    UINT frames;
};

typedef HRESULT (WINAPI *CreateDevice11)(IDXGIAdapter *, D3D_DRIVER_TYPE, HMODULE, UINT, const D3D_FEATURE_LEVEL *,
                                         UINT, UINT, ID3D11Device **, D3D_FEATURE_LEVEL *, ID3D11DeviceContext **);
typedef HRESULT (WINAPI *SerializeRoot)(const D3D12_ROOT_SIGNATURE_DESC *, D3D_ROOT_SIGNATURE_VERSION, ID3DBlob **,
                                        ID3DBlob **);
typedef HRESULT (WINAPI *Compile)(const void *, SIZE_T, const char *, const D3D_SHADER_MACRO *, ID3DInclude *,
                                  const char *, const char *, UINT, UINT, ID3DBlob **, ID3DBlob **);
typedef HRESULT (WINAPI *CreateDeviceAndSwapChain11)(IDXGIAdapter *, D3D_DRIVER_TYPE, HMODULE, UINT,
        const D3D_FEATURE_LEVEL *, UINT, UINT, const DXGI_SWAP_CHAIN_DESC *, IDXGISwapChain **, ID3D11Device **,
        D3D_FEATURE_LEVEL *, ID3D11DeviceContext **);
typedef HRESULT (STDMETHODCALLTYPE *QueryInterfaceFn)(ID3D11Device *, REFIID, void **);
typedef ULONG (STDMETHODCALLTYPE *ReleaseFn)(ID3D11Device *);
typedef HRESULT (STDMETHODCALLTYPE *PresentFn)(IDXGISwapChain *, UINT, UINT);
typedef HRESULT (STDMETHODCALLTYPE *Present1Fn)(IDXGISwapChain1 *, UINT, UINT, const DXGI_PRESENT_PARAMETERS *);
/* int ll::memory::hook(void *target, void *detour, void **original, HookPriority priority, bool suspendThreads) */
typedef int (*LeviLaminaHook)(void *, void *, void **, int, int);
#define LEVILAMINA_HOOK "?hook@memory@ll@@YAHPEAX0PEAPEAXW4HookPriority@12@_N@Z"
#define AFTER_EVERY_MOD 1000 /* HookPriority's last is Lowest = 400; a higher number is called later */

static CRITICAL_SECTION lock;
static struct device *devices[MAX_DEVICES];
static PresentFn real_present;     /* set once this DLL's Present hooks are in: drawing waits for them */
static Present1Fn real_present1;
static BOOL present_tried;
static const ID3D11On12DeviceVtbl on12_vtable;
static void **context_original;    /* D3DMetal's vtable for its Direct3D 11 context, and the copy every context gets */
static void *context_vtable[CONTEXT_SLOTS];
static BOOL states_reported;
static void **texture_original;    /* the same for its 2D textures: the copy is what a wrapped texture gets */
static void *texture_vtable[TEXTURE_SLOTS];

static const char VERTEX_SHADER[] =
    "float4 main(uint id : SV_VertexID) : SV_Position {\n"
    "    float2 corner = float2(id == 1 ? 2.0 : 0.0, id == 2 ? 2.0 : 0.0);\n"
    "    return float4(corner.x * 2.0 - 1.0, 1.0 - corner.y * 2.0, 0.0, 1.0);\n"
    "}\n";
static const char PIXEL_SHADER[] =
    "Texture2D<float4> overlay : register(t0);\n"
    "float4 main(float4 position : SV_Position) : SV_Target {\n"
    "    return overlay.Load(int3(position.xy, 0));\n"
    "}\n";

static void log_line(const char *format, ...)
{
    char path[MAX_PATH], line[512];
    va_list args;
    va_start(args, format);
    vsnprintf(line, sizeof(line) - 2, format, args);
    va_end(args);
    strcat(line, "\n");
    OutputDebugStringA(line);
    if (!GetEnvironmentVariableA("BOM_D3D11ON12_LOG", path, sizeof(path))) return;
    FILE *file = fopen(path, "a");
    if (file) {
        fputs(line, file);
        fclose(file);
    }
}

static struct device *device_of(ID3D11Device *device11)
{
    struct device *found = NULL;
    EnterCriticalSection(&lock);
    for (int i = 0; i < MAX_DEVICES; i++)
        if (devices[i] && devices[i]->device11 == device11) found = devices[i];
    LeaveCriticalSection(&lock);
    return found;
}

static ULONG references(ID3D11Texture2D *texture)
{
    ID3D11Texture2D_AddRef(texture);
    return ID3D11Texture2D_Release(texture);
}

/* direct3d11: FALSE once the Direct3D 11 device itself is gone, and its objects with it */
static void release_wrapped(struct wrapped *slot, BOOL direct3d11)
{
    struct wrapped w = *slot;
    memset(slot, 0, sizeof(*slot)); /* first: releasing can come back through the device's Release */
    if (w.upload && w.mapped) ID3D12Resource_Unmap(w.upload, 0, NULL);
    if (w.upload) ID3D12Resource_Release(w.upload);
    if (w.overlay) ID3D12Resource_Release(w.overlay);
    if (!direct3d11) return;
    if (w.staging) ID3D11Texture2D_Release(w.staging);
    if (w.view) ID3D11RenderTargetView_Release(w.view);
    if (w.texture) ID3D11Texture2D_Release(w.texture);
}

/* The game's queue has finished with what the last frame gave it. */
static void wait_for_queue(struct device *d)
{
    if (!d->fence || ID3D12Fence_GetCompletedValue(d->fence) >= d->fence_value) return;
    if (SUCCEEDED(ID3D12Fence_SetEventOnCompletion(d->fence, d->fence_value, d->event)))
        WaitForSingleObject(d->event, 2000);
}

/* Wrapped textures the client has let go of (ours is the only reference left) are freed, so a resized swap chain's
 * old buffers don't pile up. */
static void prune(struct device *d)
{
    for (int i = 0; i < MAX_WRAPPED; i++) {
        struct wrapped *w = &d->wrapped[i];
        if (!w->texture || w->acquired || references(w->texture) > w->held) continue;
        wait_for_queue(d);
        release_wrapped(w, TRUE);
    }
}

/* direct3d11: as release_wrapped */
static void destroy(struct device *d, BOOL direct3d11)
{
    wait_for_queue(d);
    for (int i = 0; i < MAX_WRAPPED; i++) release_wrapped(&d->wrapped[i], direct3d11);
    for (int i = 0; i < MAX_PIPELINES; i++)
        if (d->pipelines[i].state) ID3D12PipelineState_Release(d->pipelines[i].state);
    if (d->vertex) ID3D10Blob_Release(d->vertex);
    if (d->pixel) ID3D10Blob_Release(d->pixel);
    if (d->srv_heap) ID3D12DescriptorHeap_Release(d->srv_heap);
    if (d->rtv_heap) ID3D12DescriptorHeap_Release(d->rtv_heap);
    if (d->root) ID3D12RootSignature_Release(d->root);
    if (d->list) ID3D12GraphicsCommandList_Release(d->list);
    if (d->allocator) ID3D12CommandAllocator_Release(d->allocator);
    if (d->fence) ID3D12Fence_Release(d->fence);
    if (d->event) CloseHandle(d->event);
    if (d->queue) ID3D12CommandQueue_Release(d->queue);
    if (d->device12) ID3D12Device_Release(d->device12);
    HeapFree(GetProcessHeap(), 0, d->vtable);
    HeapFree(GetProcessHeap(), 0, d);
}

/* --- the Direct3D 11 device's replaced IUnknown methods --- */

static HRESULT STDMETHODCALLTYPE device_query_interface(ID3D11Device *device11, REFIID iid, void **out)
{
    struct device *d = device_of(device11);
    if (!d) return E_NOINTERFACE;
    if (out && IsEqualGUID(iid, &IID_ID3D11On12Device)) {
        ((ReleaseFn)d->original[1])(device11); /* AddRef */
        *out = &d->on12;
        return S_OK;
    }
    return ((QueryInterfaceFn)d->original[0])(device11, iid, out);
}

static ULONG STDMETHODCALLTYPE device_release(ID3D11Device *device11)
{
    struct device *d = device_of(device11);
    ULONG left;
    if (!d) return 0;
    prune(d);
    left = ((ReleaseFn)d->original[2])(device11);
    if (left) return left;
    /* the device is gone, and this vtable with it */
    EnterCriticalSection(&lock);
    for (int i = 0; i < MAX_DEVICES; i++)
        if (devices[i] == d) devices[i] = NULL;
    LeaveCriticalSection(&lock);
    destroy(d, FALSE);
    return 0;
}

/* --- device context states ---
 * Wine's Direct2D makes one state for itself and, for each draw, swaps it in, sets everything the draw uses (input
 * layout, buffers, shaders, viewport, scissor, rasterizer, target, blend) and swaps the earlier state back. D3DMetal
 * answers "unsupported" to both calls and leaves the earlier state's pointer unset, which Direct2D then releases.
 * A state here holds nothing and swapping changes nothing on the context: Direct2D's settings and the client's own
 * Direct3D 11 settings share the one context, and each sets what it draws with. */

struct state {
    ID3DDeviceContextState state;
    LONG references;
    ID3D11Device *device11;            /* not referenced */
};

static HRESULT STDMETHODCALLTYPE state_query_interface(ID3DDeviceContextState *state, REFIID iid, void **out)
{
    if (!out) return E_POINTER;
    *out = NULL;
    if (!IsEqualGUID(iid, &IID_IUnknown) && !IsEqualGUID(iid, &IID_ID3D11DeviceChild) &&
        !IsEqualGUID(iid, &IID_ID3DDeviceContextState))
        return E_NOINTERFACE;
    InterlockedIncrement(&((struct state *)state)->references);
    *out = state;
    return S_OK;
}

static ULONG STDMETHODCALLTYPE state_add_ref(ID3DDeviceContextState *state)
{
    return InterlockedIncrement(&((struct state *)state)->references);
}

static ULONG STDMETHODCALLTYPE state_release(ID3DDeviceContextState *state)
{
    ULONG left = InterlockedDecrement(&((struct state *)state)->references);
    if (!left) HeapFree(GetProcessHeap(), 0, state);
    return left;
}

static void STDMETHODCALLTYPE state_get_device(ID3DDeviceContextState *state, ID3D11Device **device11)
{
    *device11 = ((struct state *)state)->device11;
    if (*device11) ID3D11Device_AddRef(*device11);
}

static HRESULT STDMETHODCALLTYPE state_get_private_data(ID3DDeviceContextState *state, REFGUID guid, UINT *size,
        void *data)
{
    (void)state; (void)guid; (void)data;
    if (size) *size = 0;
    return DXGI_ERROR_NOT_FOUND;
}

static HRESULT STDMETHODCALLTYPE state_set_private_data(ID3DDeviceContextState *state, REFGUID guid, UINT size,
        const void *data)
{
    (void)state; (void)guid; (void)size; (void)data;
    return E_NOTIMPL;
}

static HRESULT STDMETHODCALLTYPE state_set_private_data_interface(ID3DDeviceContextState *state, REFGUID guid,
        const IUnknown *data)
{
    (void)state; (void)guid; (void)data;
    return E_NOTIMPL;
}

static const ID3DDeviceContextStateVtbl state_vtable = {
    state_query_interface, state_add_ref, state_release, state_get_device, state_get_private_data,
    state_set_private_data, state_set_private_data_interface,
};

static ID3DDeviceContextState *new_state(ID3D11Device *device11)
{
    struct state *s = HeapAlloc(GetProcessHeap(), HEAP_ZERO_MEMORY, sizeof(*s));
    if (!s) return NULL;
    s->state.lpVtbl = (ID3DDeviceContextStateVtbl *)&state_vtable;
    s->references = 1;
    s->device11 = device11;
    return &s->state;
}

static HRESULT STDMETHODCALLTYPE device_create_context_state(ID3D11Device1 *device1, UINT flags,
        const D3D_FEATURE_LEVEL *levels, UINT level_count, UINT sdk, REFIID emulated, D3D_FEATURE_LEVEL *chosen,
        ID3DDeviceContextState **state)
{
    (void)flags; (void)sdk; (void)emulated;
    if (chosen) *chosen = levels && level_count ? levels[0] : ID3D11Device1_GetFeatureLevel(device1);
    if (!state) return S_FALSE;
    if (!states_reported) {
        states_reported = TRUE;
        log_line("d3d11on12: device context states for Direct2D");
    }
    return (*state = new_state((ID3D11Device *)device1)) ? S_OK : E_OUTOFMEMORY;
}

static void STDMETHODCALLTYPE context_swap_state(ID3D11DeviceContext1 *context1, ID3DDeviceContextState *state,
        ID3DDeviceContextState **previous)
{
    ID3D11Device *device11 = NULL;
    (void)state;
    if (!previous) return;
    /* the state the context had: also one that holds nothing. This runs twice a Direct2D draw, so the device is
     * looked up here and not asked of the context, whose answer would go through the device's Release. */
    EnterCriticalSection(&lock);
    for (int i = 0; i < MAX_DEVICES; i++)
        if (devices[i] && devices[i]->context11 == (ID3D11DeviceContext *)context1) device11 = devices[i]->device11;
    LeaveCriticalSection(&lock);
    *previous = new_state(device11);
}

/* Every D3DMetal context has the one vtable, so every context gets the one copy of it, which is never freed: a
 * context can outlive what its device kept here. */
static void hook_context(ID3D11DeviceContext *context)
{
    void ***object = (void ***)context;
    EnterCriticalSection(&lock);
    if (!context_original) {
        context_original = *object;
        for (int i = 0; i < CONTEXT_SLOTS && !IsBadReadPtr(&context_original[i], sizeof(void *)); i++)
            context_vtable[i] = context_original[i];
        context_vtable[SLOT(ID3D11DeviceContext1Vtbl, SwapDeviceContextState)] = context_swap_state;
    }
    if (*object == context_original) *object = context_vtable;
    LeaveCriticalSection(&lock);
}

/* --- the wrapped texture as a DXGI surface ---
 * Direct2D draws to an IDXGISurface (ID2D1DeviceContext::CreateBitmapFromDxgiSurface), and asks the surface for its
 * texture and its size. D3DMetal's Direct3D 11 textures have no IDXGISurface. A wrapped texture gets a copy of its
 * vtable with QueryInterface replaced, and answers with a surface that is one object with the texture: the same
 * reference count, and every other query goes back to the texture. */

typedef HRESULT (STDMETHODCALLTYPE *TextureQueryFn)(ID3D11Texture2D *, REFIID, void **);

static struct wrapped *from_surface(IDXGISurface *surface)
{
    return (struct wrapped *)((char *)surface - offsetof(struct wrapped, surface));
}

static HRESULT STDMETHODCALLTYPE surface_query_interface(IDXGISurface *surface, REFIID iid, void **out)
{
    return ID3D11Texture2D_QueryInterface(from_surface(surface)->texture, iid, out);
}

static ULONG STDMETHODCALLTYPE surface_add_ref(IDXGISurface *surface)
{
    return ID3D11Texture2D_AddRef(from_surface(surface)->texture);
}

static ULONG STDMETHODCALLTYPE surface_release(IDXGISurface *surface)
{
    return ID3D11Texture2D_Release(from_surface(surface)->texture);
}

static HRESULT STDMETHODCALLTYPE surface_set_private_data(IDXGISurface *surface, REFGUID guid, UINT size,
        const void *data)
{
    return ID3D11Texture2D_SetPrivateData(from_surface(surface)->texture, guid, size, data);
}

static HRESULT STDMETHODCALLTYPE surface_set_private_data_interface(IDXGISurface *surface, REFGUID guid,
        const IUnknown *data)
{
    return ID3D11Texture2D_SetPrivateDataInterface(from_surface(surface)->texture, guid, data);
}

static HRESULT STDMETHODCALLTYPE surface_get_private_data(IDXGISurface *surface, REFGUID guid, UINT *size, void *data)
{
    return ID3D11Texture2D_GetPrivateData(from_surface(surface)->texture, guid, size, data);
}

static HRESULT STDMETHODCALLTYPE surface_get_device(IDXGISurface *surface, REFIID iid, void **out)
{
    ID3D11Device *device11 = NULL;
    HRESULT hr;
    if (!out) return E_POINTER;
    *out = NULL;
    ID3D11Texture2D_GetDevice(from_surface(surface)->texture, &device11);
    if (!device11) return E_FAIL;
    hr = ID3D11Device_QueryInterface(device11, iid, out);
    ID3D11Device_Release(device11);
    return hr;
}

static HRESULT STDMETHODCALLTYPE surface_get_desc(IDXGISurface *surface, DXGI_SURFACE_DESC *desc)
{
    struct wrapped *w = from_surface(surface);
    if (!desc) return E_INVALIDARG;
    desc->Width = w->width;
    desc->Height = w->height;
    desc->Format = w->format;
    desc->SampleDesc.Count = 1;
    desc->SampleDesc.Quality = 0;
    return S_OK;
}

/* the picture is read through Direct3D 11, as ReleaseWrappedResources does */
static HRESULT STDMETHODCALLTYPE surface_map(IDXGISurface *surface, DXGI_MAPPED_RECT *rect, UINT flags)
{
    (void)surface; (void)rect; (void)flags;
    return DXGI_ERROR_INVALID_CALL;
}

static HRESULT STDMETHODCALLTYPE surface_unmap(IDXGISurface *surface)
{
    (void)surface;
    return DXGI_ERROR_INVALID_CALL;
}

static const IDXGISurfaceVtbl surface_vtable = {
    surface_query_interface, surface_add_ref, surface_release, surface_set_private_data,
    surface_set_private_data_interface, surface_get_private_data, surface_get_device /* GetParent */,
    surface_get_device, surface_get_desc, surface_map, surface_unmap,
};

static HRESULT STDMETHODCALLTYPE texture_query_interface(ID3D11Texture2D *texture, REFIID iid, void **out)
{
    struct wrapped *found = NULL;
    if (out && (IsEqualGUID(iid, &IID_IDXGISurface) || IsEqualGUID(iid, &IID_IDXGIDeviceSubObject) ||
                IsEqualGUID(iid, &IID_IDXGIObject))) {
        EnterCriticalSection(&lock);
        for (int i = 0; i < MAX_DEVICES; i++)
            for (int j = 0; devices[i] && j < MAX_WRAPPED; j++)
                if (devices[i]->wrapped[j].texture == texture) found = &devices[i]->wrapped[j];
        LeaveCriticalSection(&lock);
        if (found) {
            ID3D11Texture2D_AddRef(texture);
            *out = &found->surface;
            return S_OK;
        }
    }
    return ((TextureQueryFn)texture_original[0])(texture, iid, out);
}

/* As hook_context: D3DMetal's 2D textures have the one vtable, and the one copy of it is never freed. */
static void hook_texture(ID3D11Texture2D *texture)
{
    void ***object = (void ***)texture;
    EnterCriticalSection(&lock);
    if (!texture_original) {
        texture_original = *object;
        for (int i = 0; i < TEXTURE_SLOTS && !IsBadReadPtr(&texture_original[i], sizeof(void *)); i++)
            texture_vtable[i] = texture_original[i];
        texture_vtable[0] = texture_query_interface;
    }
    if (*object == texture_original) *object = texture_vtable;
    LeaveCriticalSection(&lock);
}

/* --- ID3D11On12Device --- */

static struct device *from_on12(ID3D11On12Device *on12)
{
    return CONTAINING_RECORD(on12, struct device, on12);
}

static HRESULT STDMETHODCALLTYPE on12_query_interface(ID3D11On12Device *on12, REFIID iid, void **out)
{
    return ID3D11Device_QueryInterface(from_on12(on12)->device11, iid, out);
}

static ULONG STDMETHODCALLTYPE on12_add_ref(ID3D11On12Device *on12)
{
    return ID3D11Device_AddRef(from_on12(on12)->device11);
}

static ULONG STDMETHODCALLTYPE on12_release(ID3D11On12Device *on12)
{
    return ID3D11Device_Release(from_on12(on12)->device11);
}

static HRESULT STDMETHODCALLTYPE on12_create_wrapped_resource(ID3D11On12Device *on12, IUnknown *resource12,
        const D3D11_RESOURCE_FLAGS *flags, D3D12_RESOURCE_STATES in_state, D3D12_RESOURCE_STATES out_state,
        REFIID iid, void **out)
{
    struct device *d = from_on12(on12);
    struct wrapped *w = NULL;
    ID3D12Resource *target = NULL;
    D3D12_RESOURCE_DESC desc, buffer = {0};
    D3D12_HEAP_PROPERTIES heap = {0};
    D3D11_TEXTURE2D_DESC desc11 = {0};
    D3D12_CPU_DESCRIPTOR_HANDLE handle;
    UINT64 bytes = 0;
    HRESULT hr;
    int slot;

    if (!out) return E_POINTER;
    *out = NULL;
    if (!resource12 || FAILED(IUnknown_QueryInterface(resource12, &IID_ID3D12Resource, (void **)&target)))
        return E_INVALIDARG;
    desc = ID3D12Resource_GetDesc(target);
    ID3D12Resource_Release(target); /* see struct wrapped: no reference is kept */
    if (desc.Dimension != D3D12_RESOURCE_DIMENSION_TEXTURE2D || desc.SampleDesc.Count > 1 || desc.DepthOrArraySize != 1) {
        log_line("d3d11on12: only a plain 2D texture can be wrapped (dimension %d, %u samples)", desc.Dimension,
                 desc.SampleDesc.Count);
        return E_NOTIMPL;
    }
    prune(d);
    for (slot = 0; slot < MAX_WRAPPED && d->wrapped[slot].texture; slot++);
    if (slot == MAX_WRAPPED) {
        log_line("d3d11on12: more than %d wrapped resources", MAX_WRAPPED);
        return E_OUTOFMEMORY;
    }
    w = &d->wrapped[slot];
    w->target = target;
    w->in_state = in_state;
    w->out_state = out_state;
    w->format = desc.Format;
    w->width = (UINT)desc.Width;
    w->height = desc.Height;

    desc11.Width = w->width;
    desc11.Height = w->height;
    desc11.MipLevels = desc11.ArraySize = 1;
    desc11.Format = desc.Format;
    desc11.SampleDesc.Count = 1;
    desc11.BindFlags = D3D11_BIND_RENDER_TARGET | (flags ? flags->BindFlags : D3D11_BIND_SHADER_RESOURCE);
    desc11.MiscFlags = flags ? flags->MiscFlags : 0;
    hr = ID3D11Device_CreateTexture2D(d->device11, &desc11, NULL, &w->texture);
    if (SUCCEEDED(hr))
        hr = ID3D11Device_CreateRenderTargetView(d->device11, (ID3D11Resource *)w->texture, NULL, &w->view);
    desc11.Usage = D3D11_USAGE_STAGING;
    desc11.BindFlags = desc11.MiscFlags = 0;
    desc11.CPUAccessFlags = D3D11_CPU_ACCESS_READ;
    if (SUCCEEDED(hr)) hr = ID3D11Device_CreateTexture2D(d->device11, &desc11, NULL, &w->staging);
    if (SUCCEEDED(hr)) {
        w->held = references(w->texture);
        w->surface.lpVtbl = (IDXGISurfaceVtbl *)&surface_vtable;
        hook_texture(w->texture);
    }

    /* the Direct3D 12 side: an upload buffer the picture is copied into, and the texture drawn from */
    desc.Flags = D3D12_RESOURCE_FLAG_NONE;
    desc.MipLevels = 1;
    desc.Alignment = 0;
    ID3D12Device_GetCopyableFootprints(d->device12, &desc, 0, 1, 0, &w->footprint, NULL, NULL, &bytes);
    heap.Type = D3D12_HEAP_TYPE_DEFAULT;
    if (SUCCEEDED(hr))
        hr = ID3D12Device_CreateCommittedResource(d->device12, &heap, D3D12_HEAP_FLAG_NONE, &desc,
                D3D12_RESOURCE_STATE_PIXEL_SHADER_RESOURCE, NULL, &IID_ID3D12Resource, (void **)&w->overlay);
    heap.Type = D3D12_HEAP_TYPE_UPLOAD;
    buffer.Dimension = D3D12_RESOURCE_DIMENSION_BUFFER;
    buffer.Width = bytes;
    buffer.Height = buffer.DepthOrArraySize = buffer.MipLevels = 1;
    buffer.SampleDesc.Count = 1;
    buffer.Layout = D3D12_TEXTURE_LAYOUT_ROW_MAJOR;
    if (SUCCEEDED(hr))
        hr = ID3D12Device_CreateCommittedResource(d->device12, &heap, D3D12_HEAP_FLAG_NONE, &buffer,
                D3D12_RESOURCE_STATE_GENERIC_READ, NULL, &IID_ID3D12Resource, (void **)&w->upload);
    if (SUCCEEDED(hr)) hr = ID3D12Resource_Map(w->upload, 0, NULL, (void **)&w->mapped);
    if (SUCCEEDED(hr)) {
        handle = ID3D12DescriptorHeap_GetCPUDescriptorHandleForHeapStart(d->srv_heap);
        handle.ptr += (SIZE_T)slot * d->srv_size;
        ID3D12Device_CreateShaderResourceView(d->device12, w->overlay, NULL, handle);
        hr = ID3D11Texture2D_QueryInterface(w->texture, iid, out);
    }
    if (FAILED(hr)) {
        log_line("d3d11on12: could not wrap a %ux%u back buffer (format %d): %08lx", w->width, w->height, w->format, hr);
        release_wrapped(w, TRUE);
        return hr;
    }
    if (!d->reported) {
        d->reported = TRUE;
        log_line("d3d11on12: drawing over the game's %ux%u back buffers (format %d)", w->width, w->height, w->format);
    }
    return S_OK;
}

static struct wrapped *find_wrapped(struct device *d, ID3D11Resource *resource)
{
    ID3D11Texture2D *texture = NULL;
    struct wrapped *found = NULL;
    if (!resource || FAILED(ID3D11Resource_QueryInterface(resource, &IID_ID3D11Texture2D, (void **)&texture)))
        return NULL;
    for (int i = 0; i < MAX_WRAPPED; i++)
        if (d->wrapped[i].texture == texture) found = &d->wrapped[i];
    ID3D11Texture2D_Release(texture);
    return found;
}

static void STDMETHODCALLTYPE on12_acquire_wrapped_resources(ID3D11On12Device *on12, ID3D11Resource *const *resources,
                                                             UINT count)
{
    static const FLOAT transparent[4];
    struct device *d = from_on12(on12);
    ID3D11DeviceContext *context = NULL;

    ID3D11Device_GetImmediateContext(d->device11, &context);
    for (UINT i = 0; context && i < count; i++) {
        struct wrapped *w = find_wrapped(d, resources[i]);
        if (!w) continue;
        ID3D11DeviceContext_ClearRenderTargetView(context, w->view, transparent);
        w->acquired = TRUE;
    }
    if (context) ID3D11DeviceContext_Release(context);
}

static ID3D12PipelineState *pipeline(struct device *d, DXGI_FORMAT format)
{
    D3D12_GRAPHICS_PIPELINE_STATE_DESC desc = {0};
    D3D12_RENDER_TARGET_BLEND_DESC *blend = &desc.BlendState.RenderTarget[0];
    int i;

    for (i = 0; i < MAX_PIPELINES && d->pipelines[i].state; i++)
        if (d->pipelines[i].format == format) return d->pipelines[i].state;
    if (i == MAX_PIPELINES) return NULL;
    desc.pRootSignature = d->root;
    desc.VS.pShaderBytecode = ID3D10Blob_GetBufferPointer(d->vertex);
    desc.VS.BytecodeLength = ID3D10Blob_GetBufferSize(d->vertex);
    desc.PS.pShaderBytecode = ID3D10Blob_GetBufferPointer(d->pixel);
    desc.PS.BytecodeLength = ID3D10Blob_GetBufferSize(d->pixel);
    /* premultiplied: what a client's own blending leaves in a target that started transparent */
    blend->BlendEnable = TRUE;
    blend->SrcBlend = blend->SrcBlendAlpha = D3D12_BLEND_ONE;
    blend->DestBlend = blend->DestBlendAlpha = D3D12_BLEND_INV_SRC_ALPHA;
    blend->BlendOp = blend->BlendOpAlpha = D3D12_BLEND_OP_ADD;
    blend->RenderTargetWriteMask = D3D12_COLOR_WRITE_ENABLE_ALL;
    desc.SampleMask = ~0u;
    desc.RasterizerState.FillMode = D3D12_FILL_MODE_SOLID;
    desc.RasterizerState.CullMode = D3D12_CULL_MODE_NONE;
    desc.PrimitiveTopologyType = D3D12_PRIMITIVE_TOPOLOGY_TYPE_TRIANGLE;
    desc.NumRenderTargets = 1;
    desc.RTVFormats[0] = format;
    desc.SampleDesc.Count = 1;
    if (FAILED(ID3D12Device_CreateGraphicsPipelineState(d->device12, &desc, &IID_ID3D12PipelineState,
                                                        (void **)&d->pipelines[i].state))) {
        log_line("d3d11on12: no pipeline for back buffer format %d", format);
        return NULL;
    }
    d->pipelines[i].format = format;
    return d->pipelines[i].state;
}

static void barrier(ID3D12GraphicsCommandList *list, ID3D12Resource *resource, D3D12_RESOURCE_STATES before,
                    D3D12_RESOURCE_STATES after)
{
    D3D12_RESOURCE_BARRIER b = {0};
    if (before == after) return;
    b.Type = D3D12_RESOURCE_BARRIER_TYPE_TRANSITION;
    b.Transition.pResource = resource;
    b.Transition.Subresource = D3D12_RESOURCE_BARRIER_ALL_SUBRESOURCES;
    b.Transition.StateBefore = before;
    b.Transition.StateAfter = after;
    ID3D12GraphicsCommandList_ResourceBarrier(list, 1, &b);
}

/* Said once: a frame's drawing fails the same way every frame. */
static void failed(struct device *d, const char *what, HRESULT hr)
{
    if (!d->failed) log_line("d3d11on12: %s failed (%08lx); the client's drawing is not shown", what, hr);
    d->failed = TRUE;
}

/* What the client drew into w's texture is read back into the upload buffer. */
static BOOL read_back(struct device *d, ID3D11DeviceContext *context, struct wrapped *w)
{
    D3D11_MAPPED_SUBRESOURCE map;
    HRESULT hr;
    UINT row;

    wait_for_queue(d); /* the upload buffer and the allocator are free again */
    ID3D11DeviceContext_CopyResource(context, (ID3D11Resource *)w->staging, (ID3D11Resource *)w->texture);
    if (FAILED(hr = ID3D11DeviceContext_Map(context, (ID3D11Resource *)w->staging, 0, D3D11_MAP_READ, 0, &map))) {
        failed(d, "reading the client's picture back", hr);
        return FALSE;
    }
    row = min(map.RowPitch, w->footprint.Footprint.RowPitch);
    for (UINT y = 0; y < w->height; y++)
        memcpy(w->mapped + w->footprint.Offset + (SIZE_T)y * w->footprint.Footprint.RowPitch,
               (const BYTE *)map.pData + (SIZE_T)y * map.RowPitch, row);
    ID3D11DeviceContext_Unmap(context, (ID3D11Resource *)w->staging, 0);
    d->frames++;
    if ((d->frames == 2 || d->frames == 300 || d->frames % 3600 == 0) && GetEnvironmentVariableA("BOM_D3D11ON12_LOG", NULL, 0)) {
        UINT covered = 0, total = 0; /* every 8th pixel of every 8th row: enough to tell a menu from nothing */
        for (UINT y = 0; y < w->height; y += 8)
            for (UINT x = 0; x < w->width; x += 8, total++)
                if (w->mapped[w->footprint.Offset + (SIZE_T)y * w->footprint.Footprint.RowPitch + x * 4 + 3]) covered++;
        log_line("d3d11on12: frame %u: the client covers %u%% of the picture%s", d->frames,
                 total ? covered * 100 / total : 0, real_present ? ", drawn at Present" : "");
    }
    return TRUE;
}

/* The picture read back from w goes over target, a back buffer of the game's in state before, left in state after. */
static void draw(struct device *d, struct wrapped *w, ID3D12Resource *target, D3D12_RESOURCE_STATES before,
                 D3D12_RESOURCE_STATES after)
{
    D3D12_TEXTURE_COPY_LOCATION from = {0}, to = {0};
    D3D12_CPU_DESCRIPTOR_HANDLE rtv;
    D3D12_GPU_DESCRIPTOR_HANDLE srv;
    D3D12_VIEWPORT viewport = {0, 0, (FLOAT)w->width, (FLOAT)w->height, 0, 1};
    D3D12_RECT scissor = {0, 0, (LONG)w->width, (LONG)w->height};
    ID3D12PipelineState *state = pipeline(d, w->format);
    ID3D12CommandList *lists[1];
    int slot = (int)(w - d->wrapped);
    HRESULT hr;

    if (!state) return;
    wait_for_queue(d);
    if (FAILED(hr = ID3D12CommandAllocator_Reset(d->allocator)) ||
        FAILED(hr = ID3D12GraphicsCommandList_Reset(d->list, d->allocator, state)))
        return failed(d, "starting the draw", hr);
    from.pResource = w->upload;
    from.Type = D3D12_TEXTURE_COPY_TYPE_PLACED_FOOTPRINT;
    from.PlacedFootprint = w->footprint;
    to.pResource = w->overlay;
    to.Type = D3D12_TEXTURE_COPY_TYPE_SUBRESOURCE_INDEX;
    barrier(d->list, w->overlay, D3D12_RESOURCE_STATE_PIXEL_SHADER_RESOURCE, D3D12_RESOURCE_STATE_COPY_DEST);
    ID3D12GraphicsCommandList_CopyTextureRegion(d->list, &to, 0, 0, 0, &from, NULL);
    barrier(d->list, w->overlay, D3D12_RESOURCE_STATE_COPY_DEST, D3D12_RESOURCE_STATE_PIXEL_SHADER_RESOURCE);
    barrier(d->list, target, before, D3D12_RESOURCE_STATE_RENDER_TARGET);

    rtv = ID3D12DescriptorHeap_GetCPUDescriptorHandleForHeapStart(d->rtv_heap);
    rtv.ptr += (SIZE_T)slot * d->rtv_size;
    ID3D12Device_CreateRenderTargetView(d->device12, target, NULL, rtv);
    srv = ID3D12DescriptorHeap_GetGPUDescriptorHandleForHeapStart(d->srv_heap);
    srv.ptr += (UINT64)slot * d->srv_size;
    ID3D12GraphicsCommandList_OMSetRenderTargets(d->list, 1, &rtv, FALSE, NULL);
    ID3D12GraphicsCommandList_RSSetViewports(d->list, 1, &viewport);
    ID3D12GraphicsCommandList_RSSetScissorRects(d->list, 1, &scissor);
    ID3D12GraphicsCommandList_SetGraphicsRootSignature(d->list, d->root);
    ID3D12GraphicsCommandList_SetDescriptorHeaps(d->list, 1, &d->srv_heap);
    ID3D12GraphicsCommandList_SetGraphicsRootDescriptorTable(d->list, 0, srv);
    ID3D12GraphicsCommandList_IASetPrimitiveTopology(d->list, D3D_PRIMITIVE_TOPOLOGY_TRIANGLELIST);
    ID3D12GraphicsCommandList_DrawInstanced(d->list, 3, 1, 0, 0);
    barrier(d->list, target, D3D12_RESOURCE_STATE_RENDER_TARGET, after);
    if (FAILED(hr = ID3D12GraphicsCommandList_Close(d->list))) return failed(d, "the draw", hr);
    lists[0] = (ID3D12CommandList *)d->list;
    ID3D12CommandQueue_ExecuteCommandLists(d->queue, 1, lists);
    ID3D12CommandQueue_Signal(d->queue, d->fence, ++d->fence_value);
}

static void STDMETHODCALLTYPE on12_release_wrapped_resources(ID3D11On12Device *on12, ID3D11Resource *const *resources,
                                                             UINT count)
{
    struct device *d = from_on12(on12);
    ID3D11DeviceContext *context = NULL;

    ID3D11Device_GetImmediateContext(d->device11, &context);
    for (UINT i = 0; context && i < count; i++) {
        struct wrapped *w = find_wrapped(d, resources[i]);
        if (!w || !w->acquired) continue;
        w->acquired = FALSE;
        if (!read_back(d, context, w)) continue;
        if (real_present) w->pending = TRUE;
        else draw(d, w, w->target, w->in_state, w->out_state);
    }
    if (context) ID3D11DeviceContext_Release(context);
}

/* --- Present, where LeviLamina's mods draw too --- */

/* The swap chain's Direct3D 12 back buffer about to be shown, or NULL (another renderer's swap chain). */
static ID3D12Resource *shown_next(IUnknown *chain)
{
    IDXGISwapChain3 *chain3 = NULL;
    ID3D12Resource *buffer = NULL;
    if (FAILED(IUnknown_QueryInterface(chain, &IID_IDXGISwapChain3, (void **)&chain3))) return NULL;
    IDXGISwapChain3_GetBuffer(chain3, IDXGISwapChain3_GetCurrentBackBufferIndex(chain3), &IID_ID3D12Resource,
                              (void **)&buffer);
    IDXGISwapChain3_Release(chain3);
    if (buffer) ID3D12Resource_Release(buffer); /* the swap chain keeps it */
    return buffer;
}

static void draw_pending(IUnknown *chain)
{
    ID3D12Resource *buffer = NULL;
    D3D12_RESOURCE_DESC desc;
    BOOL looked = FALSE;

    EnterCriticalSection(&lock);
    for (int i = 0; i < MAX_DEVICES; i++) {
        struct device *d = devices[i];
        for (int j = 0; d && j < MAX_WRAPPED; j++) {
            struct wrapped *w = &d->wrapped[j];
            if (!w->pending) continue;
            if (!looked) {
                looked = TRUE;
                if ((buffer = shown_next(chain))) desc = ID3D12Resource_GetDesc(buffer);
            }
            if (!buffer || desc.Width != w->width || desc.Height != w->height || desc.Format != w->format) continue;
            w->pending = FALSE;
            draw(d, w, buffer, D3D12_RESOURCE_STATE_PRESENT, D3D12_RESOURCE_STATE_PRESENT);
        }
    }
    LeaveCriticalSection(&lock);
}

static HRESULT STDMETHODCALLTYPE present(IDXGISwapChain *chain, UINT interval, UINT flags)
{
    if (!(flags & DXGI_PRESENT_TEST)) draw_pending((IUnknown *)chain);
    return real_present(chain, interval, flags);
}

static HRESULT STDMETHODCALLTYPE present1(IDXGISwapChain1 *chain, UINT interval, UINT flags,
                                          const DXGI_PRESENT_PARAMETERS *parameters)
{
    if (!(flags & DXGI_PRESENT_TEST)) draw_pending((IUnknown *)chain);
    return real_present1(chain, interval, flags, parameters);
}

/* Present's address comes from a swap chain of this DLL's own, on a window nobody sees: D3DMetal's swap chains share
 * their methods, as the clients that find Present the same way rely on. */
static void hook_present(void)
{
    HMODULE levilamina = GetModuleHandleA("LeviLamina.dll"), d3d11 = GetModuleHandleA("d3d11.dll");
    LeviLaminaHook hook = levilamina ? (LeviLaminaHook)(void *)GetProcAddress(levilamina, LEVILAMINA_HOOK) : NULL;
    CreateDeviceAndSwapChain11 create =
        d3d11 ? (CreateDeviceAndSwapChain11)(void *)GetProcAddress(d3d11, "D3D11CreateDeviceAndSwapChain") : NULL;
    DXGI_SWAP_CHAIN_DESC desc = {0};
    IDXGISwapChain *chain = NULL;
    IDXGISwapChain1 *chain1 = NULL;
    ID3D11Device *device = NULL;
    ID3D11DeviceContext *context = NULL;
    void *target = NULL, *target1 = NULL, *original = NULL, *original1 = NULL;
    HWND window;

    if (present_tried) return;
    present_tried = TRUE;
    if (!hook || !create) return; /* no LeviLamina: nothing draws after the client, so nothing waits */
    if (!(window = CreateWindowExW(0, L"STATIC", L"", WS_OVERLAPPED, 0, 0, 64, 64, NULL, NULL, NULL, NULL))) return;
    desc.BufferDesc.Width = desc.BufferDesc.Height = 64;
    desc.BufferDesc.Format = DXGI_FORMAT_R8G8B8A8_UNORM;
    desc.SampleDesc.Count = 1;
    desc.BufferUsage = DXGI_USAGE_RENDER_TARGET_OUTPUT;
    desc.BufferCount = 2;
    desc.OutputWindow = window;
    desc.Windowed = TRUE;
    if (SUCCEEDED(create(NULL, D3D_DRIVER_TYPE_HARDWARE, NULL, 0, NULL, 0, D3D11_SDK_VERSION, &desc, &chain, &device,
                         NULL, &context))) {
        target = (void *)chain->lpVtbl->Present;
        if (SUCCEEDED(IDXGISwapChain_QueryInterface(chain, &IID_IDXGISwapChain1, (void **)&chain1))) {
            target1 = (void *)chain1->lpVtbl->Present1;
            IDXGISwapChain1_Release(chain1);
        }
        IDXGISwapChain_Release(chain);
        ID3D11DeviceContext_Release(context);
        ID3D11Device_Release(device);
    }
    DestroyWindow(window);
    if (!target || !target1 || hook(target1, (void *)present1, &original1, AFTER_EVERY_MOD, 1) || !original1) {
        log_line("d3d11on12: no Present hook after LeviLamina's mods; a mod that draws the final picture can cover a client");
        return;
    }
    real_present1 = (Present1Fn)original1;
    if (hook(target, (void *)present, &original, AFTER_EVERY_MOD, 1) || !original) {
        /* Present1 alone would draw only some frames; with real_present unset nothing waits for either */
        log_line("d3d11on12: no hook on Present after LeviLamina's mods; a mod that draws the final picture can cover a client");
        return;
    }
    real_present = (PresentFn)original;
    log_line("d3d11on12: drawing at Present, after LeviLamina's mods");
}

static const ID3D11On12DeviceVtbl on12_vtable = {
    on12_query_interface, on12_add_ref, on12_release,
    on12_create_wrapped_resource, on12_release_wrapped_resources, on12_acquire_wrapped_resources,
};

/* --- D3D11On12CreateDevice --- */

static HRESULT compile(Compile compiler, const char *source, const char *target, ID3DBlob **code)
{
    ID3DBlob *errors = NULL;
    HRESULT hr = compiler(source, strlen(source), NULL, NULL, NULL, "main", target, 0, 0, code, &errors);
    if (FAILED(hr))
        log_line("d3d11on12: %s did not compile (%08lx): %.300s", target, hr,
                 errors ? (const char *)ID3D10Blob_GetBufferPointer(errors) : "");
    if (errors) ID3D10Blob_Release(errors);
    return hr;
}

static HRESULT prepare(struct device *d)
{
    D3D12_DESCRIPTOR_RANGE range = {D3D12_DESCRIPTOR_RANGE_TYPE_SRV, 1, 0, 0, 0};
    D3D12_ROOT_PARAMETER parameter = {0};
    D3D12_ROOT_SIGNATURE_DESC root = {0};
    D3D12_DESCRIPTOR_HEAP_DESC heap = {0};
    HMODULE d3d12 = GetModuleHandleA("d3d12.dll"), compiler = LoadLibraryA("d3dcompiler_47.dll");
    SerializeRoot serialize = d3d12 ? (SerializeRoot)(void *)GetProcAddress(d3d12, "D3D12SerializeRootSignature") : NULL;
    Compile d3d_compile = compiler ? (Compile)(void *)GetProcAddress(compiler, "D3DCompile") : NULL;
    ID3DBlob *blob = NULL;
    HRESULT hr;

    if (!serialize || !d3d_compile) {
        log_line("d3d11on12: %s is missing", serialize ? "d3dcompiler_47.dll" : "D3D12SerializeRootSignature");
        return E_FAIL;
    }
    parameter.ParameterType = D3D12_ROOT_PARAMETER_TYPE_DESCRIPTOR_TABLE;
    parameter.DescriptorTable.NumDescriptorRanges = 1;
    parameter.DescriptorTable.pDescriptorRanges = &range;
    parameter.ShaderVisibility = D3D12_SHADER_VISIBILITY_PIXEL;
    root.NumParameters = 1;
    root.pParameters = &parameter;
    hr = serialize(&root, D3D_ROOT_SIGNATURE_VERSION_1, &blob, NULL);
    if (SUCCEEDED(hr)) {
        hr = ID3D12Device_CreateRootSignature(d->device12, 0, ID3D10Blob_GetBufferPointer(blob),
                ID3D10Blob_GetBufferSize(blob), &IID_ID3D12RootSignature, (void **)&d->root);
        ID3D10Blob_Release(blob);
    }
    if (SUCCEEDED(hr)) hr = compile(d3d_compile, VERTEX_SHADER, "vs_5_0", &d->vertex);
    if (SUCCEEDED(hr)) hr = compile(d3d_compile, PIXEL_SHADER, "ps_5_0", &d->pixel);
    heap.NumDescriptors = MAX_WRAPPED;
    heap.Type = D3D12_DESCRIPTOR_HEAP_TYPE_RTV;
    if (SUCCEEDED(hr))
        hr = ID3D12Device_CreateDescriptorHeap(d->device12, &heap, &IID_ID3D12DescriptorHeap, (void **)&d->rtv_heap);
    heap.Type = D3D12_DESCRIPTOR_HEAP_TYPE_CBV_SRV_UAV;
    heap.Flags = D3D12_DESCRIPTOR_HEAP_FLAG_SHADER_VISIBLE;
    if (SUCCEEDED(hr))
        hr = ID3D12Device_CreateDescriptorHeap(d->device12, &heap, &IID_ID3D12DescriptorHeap, (void **)&d->srv_heap);
    if (SUCCEEDED(hr))
        hr = ID3D12Device_CreateCommandAllocator(d->device12, D3D12_COMMAND_LIST_TYPE_DIRECT,
                &IID_ID3D12CommandAllocator, (void **)&d->allocator);
    if (SUCCEEDED(hr))
        hr = ID3D12Device_CreateCommandList(d->device12, 0, D3D12_COMMAND_LIST_TYPE_DIRECT, d->allocator, NULL,
                &IID_ID3D12GraphicsCommandList, (void **)&d->list);
    if (SUCCEEDED(hr)) hr = ID3D12GraphicsCommandList_Close(d->list);
    if (SUCCEEDED(hr))
        hr = ID3D12Device_CreateFence(d->device12, 0, D3D12_FENCE_FLAG_NONE, &IID_ID3D12Fence, (void **)&d->fence);
    if (SUCCEEDED(hr) && !(d->event = CreateEventW(NULL, FALSE, FALSE, NULL))) hr = E_OUTOFMEMORY;
    if (SUCCEEDED(hr)) {
        d->rtv_size = ID3D12Device_GetDescriptorHandleIncrementSize(d->device12, D3D12_DESCRIPTOR_HEAP_TYPE_RTV);
        d->srv_size = ID3D12Device_GetDescriptorHandleIncrementSize(d->device12, D3D12_DESCRIPTOR_HEAP_TYPE_CBV_SRV_UAV);
    }
    return hr;
}

static HRESULT WINAPI create_device(IUnknown *device, UINT flags, const D3D_FEATURE_LEVEL *levels, UINT level_count,
        IUnknown *const *queues, UINT queue_count, UINT node_mask, ID3D11Device **device11_out,
        ID3D11DeviceContext **context_out, D3D_FEATURE_LEVEL *level_out)
{
    HMODULE d3d11 = GetModuleHandleA("d3d11.dll");
    CreateDevice11 create = d3d11 ? (CreateDevice11)(void *)GetProcAddress(d3d11, "D3D11CreateDevice") : NULL;
    struct device *d = HeapAlloc(GetProcessHeap(), HEAP_ZERO_MEMORY, sizeof(*d));
    ID3D11Device *device11 = NULL;
    ID3D11DeviceContext *context = NULL;
    HRESULT hr = E_INVALIDARG;
    void ***object;
    int slot = MAX_DEVICES;

    (void)node_mask;
    if (device11_out) *device11_out = NULL;
    if (context_out) *context_out = NULL;
    if (!d || !create) hr = E_OUTOFMEMORY;
    else if (device && queues && queue_count &&
             SUCCEEDED(IUnknown_QueryInterface(device, &IID_ID3D12Device, (void **)&d->device12)) &&
             SUCCEEDED(IUnknown_QueryInterface(queues[0], &IID_ID3D12CommandQueue, (void **)&d->queue)))
        hr = prepare(d);
    if (SUCCEEDED(hr))
        hr = create(NULL, D3D_DRIVER_TYPE_HARDWARE, NULL, flags & ~D3D11_CREATE_DEVICE_DEBUG, levels, level_count, D3D11_SDK_VERSION, &device11,
                    level_out, &context);
    if (SUCCEEDED(hr) && !(d->vtable = HeapAlloc(GetProcessHeap(), HEAP_ZERO_MEMORY, VTABLE_SLOTS * sizeof(void *))))
        hr = E_OUTOFMEMORY;
    if (SUCCEEDED(hr)) {
        EnterCriticalSection(&lock);
        for (slot = 0; slot < MAX_DEVICES && devices[slot]; slot++);
        if (slot < MAX_DEVICES) devices[slot] = d;
        LeaveCriticalSection(&lock);
        if (slot == MAX_DEVICES) hr = E_OUTOFMEMORY;
    }
    if (FAILED(hr)) {
        log_line("d3d11on12: no Direct3D 11 device over the game's Direct3D 12 (%08lx)", hr);
        if (context) ID3D11DeviceContext_Release(context);
        if (device11) ID3D11Device_Release(device11);
        if (d) destroy(d, TRUE);
        return hr;
    }
    /* the device answers for ID3D11On12Device from here on: its own vtable, with three methods of ours */
    object = (void ***)device11;
    d->original = *object;
    for (int i = 0; i < VTABLE_SLOTS && !IsBadReadPtr(&d->original[i], sizeof(void *)); i++)
        d->vtable[i] = d->original[i];
    d->vtable[0] = device_query_interface;
    d->vtable[2] = device_release;
    d->vtable[SLOT(ID3D11Device1Vtbl, CreateDeviceContextState)] = device_create_context_state;
    d->on12.lpVtbl = (ID3D11On12DeviceVtbl *)&on12_vtable;
    d->device11 = device11;
    d->context11 = context;
    *object = d->vtable;
    hook_context(context);
    log_line("d3d11on12: a Direct3D 11 device for the game's Direct3D 12 device %p", (void *)d->device12);
    hook_present();
    if (context_out) *context_out = context;
    else ID3D11DeviceContext_Release(context);
    if (device11_out) *device11_out = device11;
    else ID3D11Device_Release(device11);
    return S_OK;
}

/* D3DMetal's export answers DXGI_ERROR_UNSUPPORTED; it jumps here instead (mov rax, create_device; jmp rax). */
static void redirect(void)
{
    HMODULE d3d11 = GetModuleHandleA("d3d11.dll");
    BYTE *target, jump[12] = {0x48, 0xb8, 0, 0, 0, 0, 0, 0, 0, 0, 0xff, 0xe0};
    void *address = (void *)create_device;
    DWORD protection;

    if (!d3d11) d3d11 = LoadLibraryA("d3d11.dll");
    target = d3d11 ? (BYTE *)(void *)GetProcAddress(d3d11, "D3D11On12CreateDevice") : NULL;
    if (!target) {
        log_line("d3d11on12: d3d11.dll has no D3D11On12CreateDevice");
        return;
    }
    memcpy(jump + 2, &address, sizeof(address));
    if (!VirtualProtect(target, sizeof(jump), PAGE_EXECUTE_READWRITE, &protection)) {
        log_line("d3d11on12: d3d11.dll could not be changed (%lu)", GetLastError());
        return;
    }
    memcpy(target, jump, sizeof(jump));
    VirtualProtect(target, sizeof(jump), protection, &protection);
    FlushInstructionCache(GetCurrentProcess(), target, sizeof(jump));
    log_line("d3d11on12: ready");
}

BOOL WINAPI DllMain(HINSTANCE instance, DWORD reason, void *reserved)
{
    (void)reserved;
    if (reason == DLL_PROCESS_ATTACH) {
        DisableThreadLibraryCalls(instance);
        InitializeCriticalSection(&lock);
        redirect();
    }
    return TRUE;
}
