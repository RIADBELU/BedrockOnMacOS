/*
 * Development probe for gptk_dlss_quality.dll: asks GPTK's DLSS bridge for the render size of each DLSS mode, the way
 * the NGX SDK's NGX_DLSS_GET_OPTIMAL_SETTINGS does, without Minecraft. Run under GPTK's launch environment
 * (scripts/probe-gptk-dlss-quality.py). With a DLL path argument it loads that DLL first, as the injector would.
 */
#define COBJMACROS
#define INITGUID
#include <windows.h>
#include <d3d12.h>
#include <stdio.h>
#include <stdlib.h>

typedef struct Parameter { void **vtable; } Parameter;
typedef void (*SetInt)(Parameter *, const char *, int);
typedef void (*SetUInt)(Parameter *, const char *, unsigned int);
typedef unsigned int (*GetVoid)(Parameter *, const char *, void **);
typedef unsigned int (*GetUInt)(Parameter *, const char *, unsigned int *);
typedef unsigned int (*GetInt)(Parameter *, const char *, int *);
typedef unsigned int (*Callback)(Parameter *);
/* the driver core's Init, not the SDK's: the version is the fourth argument */
typedef unsigned int (*Init)(unsigned long long, const wchar_t *, ID3D12Device *, int);
typedef unsigned int (*GetParameters)(Parameter **);

#define FN(type, value) ((type)(void (*)(void))(value))

int main(int argc, char **argv)
{
    char wait[16];
    if (GetEnvironmentVariableA("NGX_PROBE_WAIT_MS", wait, sizeof(wait))) Sleep(atoi(wait)); /* for the injector */
    if (argc > 1) {
        if (!LoadLibraryA(argv[1])) {
            printf("hook: could not load %s (%lu)\n", argv[1], GetLastError());
            return 2;
        }
        printf("hook: loaded %s\n", argv[1]);
    }
    ID3D12Device *device = NULL;
    HRESULT hr = D3D12CreateDevice(NULL, D3D_FEATURE_LEVEL_12_0, &IID_ID3D12Device, (void **)&device);
    if (FAILED(hr)) {
        printf("D3D12CreateDevice failed %08lx\n", hr);
        return 3;
    }
    HMODULE ngx = LoadLibraryA("nvngx.dll");
    if (!ngx) {
        printf("nvngx.dll did not load (%lu)\n", GetLastError());
        return 4;
    }
    Init init = FN(Init, GetProcAddress(ngx, "NVSDK_NGX_D3D12_Init"));
    GetParameters capability = FN(GetParameters, GetProcAddress(ngx, "NVSDK_NGX_D3D12_GetCapabilityParameters"));
    unsigned int result = init(0x1234, L"C:\\windows\\temp", device, 0x15);
    printf("Init %08x\n", result);
    Parameter *parameters = NULL;
    result = capability(&parameters);
    printf("GetCapabilityParameters %08x %p\n", result, (void *)parameters);
    if (!parameters) return 5;
    int available = -1;
    FN(GetInt, parameters->vtable[11])(parameters, "SuperSampling.Available", &available);
    printf("SuperSampling.Available %d\n", available);
    void *callback = NULL;
    FN(GetVoid, parameters->vtable[8])(parameters, "DLSSOptimalSettingsCallback", &callback);
    if (!callback) {
        printf("no DLSSOptimalSettingsCallback\n");
        return 6;
    }
    if (!available) {
        int reason = 0;
        FN(GetInt, parameters->vtable[11])(parameters, "SuperSampling.FeatureInitResult", &reason);
        printf("DLSS is not available: %08x\n", (unsigned int)reason); /* bad00004: no nvngx_dlss.dll beside the program */
        return 7;
    }
    /* The callback takes the object it was read from, as NGX_DLSS_GET_OPTIMAL_SETTINGS passes it: GPTK 4's arm64 bridge
     * keeps the callback in that object, and crashes given another. */
    Parameter *settings = parameters;
    static const char *names[] = {"performance", "balanced", "quality", "ultra_performance", "ultra_quality", "dlaa"};
    for (int mode = 0; mode < 6; mode++) {
        FN(SetUInt, settings->vtable[4])(settings, "Width", 3840);
        FN(SetUInt, settings->vtable[4])(settings, "Height", 2160);
        FN(SetInt, settings->vtable[3])(settings, "PerfQualityValue", mode);
        FN(SetInt, settings->vtable[3])(settings, "RTXValue", 0);
        result = FN(Callback, callback)(settings);
        unsigned int width = 0, height = 0;
        FN(GetUInt, settings->vtable[12])(settings, "OutWidth", &width);
        FN(GetUInt, settings->vtable[12])(settings, "OutHeight", &height);
        printf("asked %-17s -> %08x render %ux%u (%.3f)\n", names[mode], result, width, height, width / 3840.0);
    }
    /* Create the DLSS feature with these (possibly wrapped) parameters, as NGX_D3D12_CREATE_DLSS_EXT does. */
    typedef unsigned int (*CreateFeature)(ID3D12GraphicsCommandList *, int, Parameter *, void **);
    typedef unsigned int (*ReleaseFeature)(void *);
    CreateFeature create = FN(CreateFeature, GetProcAddress(ngx, "NVSDK_NGX_D3D12_CreateFeature"));
    ReleaseFeature release = FN(ReleaseFeature, GetProcAddress(ngx, "NVSDK_NGX_D3D12_ReleaseFeature"));
    ID3D12CommandAllocator *allocator = NULL;
    ID3D12GraphicsCommandList *list = NULL;
    ID3D12Device_CreateCommandAllocator(device, D3D12_COMMAND_LIST_TYPE_DIRECT, &IID_ID3D12CommandAllocator,
                                        (void **)&allocator);
    ID3D12Device_CreateCommandList(device, 0, D3D12_COMMAND_LIST_TYPE_DIRECT, allocator, NULL,
                                   &IID_ID3D12GraphicsCommandList, (void **)&list);
    unsigned int width = 0, height = 0;
    FN(SetUInt, settings->vtable[4])(settings, "Width", 3840);
    FN(SetUInt, settings->vtable[4])(settings, "Height", 2160);
    FN(SetInt, settings->vtable[3])(settings, "PerfQualityValue", 2); /* the game's Quality */
    FN(Callback, callback)(settings);
    FN(GetUInt, settings->vtable[12])(settings, "OutWidth", &width);
    FN(GetUInt, settings->vtable[12])(settings, "OutHeight", &height);
    FN(SetUInt, settings->vtable[4])(settings, "CreationNodeMask", 1);
    FN(SetUInt, settings->vtable[4])(settings, "VisibilityNodeMask", 1);
    FN(SetUInt, settings->vtable[4])(settings, "Width", width);
    FN(SetUInt, settings->vtable[4])(settings, "Height", height);
    FN(SetUInt, settings->vtable[4])(settings, "OutWidth", 3840);
    FN(SetUInt, settings->vtable[4])(settings, "OutHeight", 2160);
    FN(SetInt, settings->vtable[3])(settings, "PerfQualityValue", 2);
    FN(SetInt, settings->vtable[3])(settings, "DLSS.Feature.Create.Flags", 0);
    FN(SetInt, settings->vtable[3])(settings, "DLSS.Enable.Output.Subrects", 0);
    void *feature = NULL;
    result = create ? create(list, 1 /* SuperSampling */, settings, &feature) : 0;
    printf("CreateFeature at %ux%u -> 3840x2160: %08x %p\n", width, height, result, feature);
    if (feature && release) printf("ReleaseFeature %08x\n", release(feature));
    return 0;
}
