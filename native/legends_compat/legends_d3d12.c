/*
 * Minecraft Legends compatibility DLL for GPTK, loaded as d3d12.dll from Blockintosh's launch folder for the game
 * (scripts/launcher_dungeons.py). It forwards every d3d12.dll function to the runtime's own (GPTK's D3DMetal), unchanged,
 * except one answer.
 *
 * At startup Legends asks D3D12GetDebugInterface for the Device Removed Extended Data settings
 * (ID3D12DeviceRemovedExtendedDataSettings and its later versions), which Windows always has. D3DMetal fails the
 * request with E_FAIL, and Legends then calls through the interface pointer it never received: an access violation
 * as its window opens. Where the runtime fails that request, this answers with settings that accept every setting and
 * do nothing, as DRED does where nothing is ever removed. Every other request, and every other function, is the
 * runtime's. A failed D3D12GetDebugInterface is reported through OutputDebugString.
 *
 * Copyright 2026 Blockintosh contributors. AGPL-3.0-only, as the rest of Blockintosh's own code.
 */
#include <windows.h>
#include <stdio.h>

static HMODULE real_d3d12;

static FARPROC real( const char *name )
{
    if (!real_d3d12) real_d3d12 = LoadLibraryW( L"C:\\windows\\system32\\d3d12.dll" );
    return real_d3d12 ? GetProcAddress( real_d3d12, name ) : NULL;
}

/* d3d12.dll's functions take at most six integer or pointer arguments, which the x64 calling convention passes the
 * same way whatever their types, so one pass-through shape forwards them all. */
typedef ULONG_PTR (WINAPI *pass_through)( ULONG_PTR, ULONG_PTR, ULONG_PTR, ULONG_PTR, ULONG_PTR, ULONG_PTR );

#define FORWARD(name) \
    ULONG_PTR WINAPI proxy_##name( ULONG_PTR a, ULONG_PTR b, ULONG_PTR c, ULONG_PTR d, ULONG_PTR e, ULONG_PTR f ) \
    { \
        static pass_through target; \
        if (!target) target = (pass_through)(void (*)(void))real( #name ); \
        if (!target) return (ULONG_PTR)E_NOTIMPL; \
        return target( a, b, c, d, e, f ); \
    }

FORWARD(D3D12CreateDevice)
FORWARD(D3D12CreateRootSignatureDeserializer)
FORWARD(D3D12CreateVersionedRootSignatureDeserializer)
FORWARD(D3D12EnableExperimentalFeatures)
FORWARD(D3D12GetInterface)
FORWARD(D3D12SerializeRootSignature)
FORWARD(D3D12SerializeVersionedRootSignature)

/* ID3D12DeviceRemovedExtendedDataSettings, ...Settings1 and ...Settings2 */
static const GUID dred_settings[] = {
    {0x82bc481c, 0x6b9b, 0x4030, {0xae, 0xdb, 0x7e, 0xe3, 0xd1, 0xdf, 0x1e, 0x63}},
    {0xdbd5ae51, 0x3317, 0x4f0a, {0xad, 0xf9, 0x1d, 0x7c, 0xed, 0xca, 0xae, 0x0b}},
    {0x61552388, 0x01ab, 0x4008, {0xa4, 0x36, 0x83, 0xdb, 0x18, 0x95, 0x66, 0xea}},
};
static const GUID unknown_iid = {0x00000000, 0x0000, 0x0000, {0xc0, 0, 0, 0, 0, 0, 0, 0x46}};

/* One object serves every version: each adds methods after the last, all taking one integer and returning nothing
 * (SetAutoBreadcrumbsEnablement, SetPageFaultEnablement, SetWatsonDumpEnablement; SetBreadcrumbContextEnablement;
 * UseMarkersOnlyAutoBreadcrumbs). */
typedef struct { const void *const *vtbl; } settings_object;
static settings_object settings;

static HRESULT WINAPI settings_QueryInterface( settings_object *object, REFIID iid, void **out )
{
    unsigned int i;
    if (!out) return E_POINTER;
    if (IsEqualGUID( iid, &unknown_iid )) { *out = object; return S_OK; }
    for (i = 0; i < sizeof(dred_settings) / sizeof(*dred_settings); i++)
        if (IsEqualGUID( iid, &dred_settings[i] )) { *out = object; return S_OK; }
    *out = NULL;
    return E_NOINTERFACE;
}

static ULONG WINAPI settings_AddRef( settings_object *object ) { return 2; }
static ULONG WINAPI settings_Release( settings_object *object ) { return 1; }
static void WINAPI settings_Set( settings_object *object, ULONG_PTR value ) { }

static const void *const settings_vtbl[] = {
    settings_QueryInterface, settings_AddRef, settings_Release,
    settings_Set, settings_Set, settings_Set,   /* Settings */
    settings_Set,                               /* Settings1 */
    settings_Set,                               /* Settings2 */
};

typedef HRESULT (WINAPI *get_debug_interface)( REFIID, void ** );

HRESULT WINAPI proxy_D3D12GetDebugInterface( REFIID iid, void **out )
{
    static get_debug_interface target;
    char message[160];
    unsigned int i;
    HRESULT hr;

    if (!target) target = (get_debug_interface)(void (*)(void))real( "D3D12GetDebugInterface" );
    hr = target ? target( iid, out ) : E_NOTIMPL;
    if (SUCCEEDED( hr )) return hr;
    snprintf( message, sizeof(message), "Blockintosh d3d12: D3D12GetDebugInterface {%08lx-%04x-%04x-...} failed, %#lx\n",
              iid->Data1, iid->Data2, iid->Data3, hr );
    OutputDebugStringA( message );
    for (i = 0; out && i < sizeof(dred_settings) / sizeof(*dred_settings); i++)
    {
        if (!IsEqualGUID( iid, &dred_settings[i] )) continue;
        settings.vtbl = settings_vtbl;
        *out = &settings;
        OutputDebugStringA( "Blockintosh d3d12: answering with DRED settings that do nothing\n" );
        return S_OK;
    }
    if (out) *out = NULL;
    return hr;
}
