/*
 * The d3d12.dll of a DirectX 11 launch (DLL injection's DirectX 11 setting; scripts/launcher_graphics.py), staged
 * beside Minecraft for that launch only.
 *
 * It loads, as d3d12.dll does on every Windows PC, and has every function a program links to, but it never makes a
 * DirectX 12 device: D3D12CreateDevice answers as Windows does on a GPU without DirectX 12. Minecraft then draws
 * with DirectX 11. Disabling d3d12.dll altogether does that too, but a client DLL that links to d3d12.dll (Vesper,
 * Latite and the like hook either renderer) then fails to load at all.
 *
 * Copyright 2026 Blockintosh contributors. AGPL-3.0-only, as the rest of Blockintosh's own code.
 */
#include <windows.h>

static HRESULT none( void **out, HRESULT hr )
{
    if (out) *out = NULL;
    return hr;
}

HRESULT WINAPI D3D12CreateDevice( IUnknown *adapter, int level, REFIID iid, void **device )
{
    return none( device, DXGI_ERROR_UNSUPPORTED );
}

HRESULT WINAPI D3D12GetDebugInterface( REFIID iid, void **out )
{
    return none( out, E_NOINTERFACE );
}

HRESULT WINAPI D3D12GetInterface( REFCLSID clsid, REFIID iid, void **out )
{
    return none( out, E_NOINTERFACE );
}

HRESULT WINAPI D3D12EnableExperimentalFeatures( UINT count, const IID *iids, void *settings, UINT *sizes )
{
    return E_NOINTERFACE;
}

HRESULT WINAPI D3D12SerializeRootSignature( const void *desc, int version, void **blob, void **errors )
{
    none( errors, 0 );
    return none( blob, E_NOTIMPL );
}

HRESULT WINAPI D3D12SerializeVersionedRootSignature( const void *desc, void **blob, void **errors )
{
    none( errors, 0 );
    return none( blob, E_NOTIMPL );
}

HRESULT WINAPI D3D12CreateRootSignatureDeserializer( const void *data, SIZE_T size, REFIID iid, void **out )
{
    return none( out, E_NOTIMPL );
}

HRESULT WINAPI D3D12CreateVersionedRootSignatureDeserializer( const void *data, SIZE_T size, REFIID iid, void **out )
{
    return none( out, E_NOTIMPL );
}
