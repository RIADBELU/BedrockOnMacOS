/* Exercise the Windows App SDK's save picker (Microsoft.Windows.Storage.Pickers.FileSavePicker), which current
 * Minecraft builds export structures and worlds through, down to NSSavePanel. */
#define COBJMACROS
#define INITGUID
#include <stdio.h>
#include "windef.h"
#include "winbase.h"
#include "roapi.h"
#include "winstring.h"
#define WIDL_using_Windows_Foundation
#define WIDL_using_Windows_Foundation_Collections
#include "windows.foundation.h"
#define WIDL_using_Microsoft_UI
#define WIDL_using_Microsoft_Windows_Storage_Pickers
#include "microsoft.ui.h"
#include "microsoft.windows.storage.pickers.h"

/* The game inserts its extension vector into FileTypeChoices. */
static HSTRING file_extension;
static ULONG WINAPI vector_add(IVector_HSTRING *iface) { return 2; }
static ULONG WINAPI vector_release(IVector_HSTRING *iface) { return 1; }
static HRESULT WINAPI vector_size(IVector_HSTRING *iface, UINT32 *size) { *size = 1; return S_OK; }
static HRESULT WINAPI vector_at(IVector_HSTRING *iface, UINT32 index, HSTRING *value)
{ return index ? E_BOUNDS : WindowsDuplicateString(file_extension, value); }
static IVector_HSTRINGVtbl vector_vtbl = {
    .AddRef = vector_add, .Release = vector_release, .get_Size = vector_size, .GetAt = vector_at
};
static IVector_HSTRING vector = { &vector_vtbl };

static HANDLE completed;
static unsigned callbacks;
static AsyncStatus completion_status;
static LONG refs = 1;
static HRESULT WINAPI handler_qi(IAsyncOperationCompletedHandler_PickFileResult *iface, REFIID iid, void **out)
{
    if (!out) return E_POINTER;
    *out = NULL;
    if (!IsEqualIID(iid, &IID_IUnknown) && !IsEqualIID(iid, &IID_IAgileObject) &&
        !IsEqualIID(iid, &IID_IAsyncOperationCompletedHandler_PickFileResult)) return E_NOINTERFACE;
    *out = iface; InterlockedIncrement(&refs); return S_OK;
}
static ULONG WINAPI handler_add(IAsyncOperationCompletedHandler_PickFileResult *iface) { return InterlockedIncrement(&refs); }
static ULONG WINAPI handler_release(IAsyncOperationCompletedHandler_PickFileResult *iface) { return InterlockedDecrement(&refs); }
static HRESULT WINAPI handler_invoke(IAsyncOperationCompletedHandler_PickFileResult *iface,
                                    IAsyncOperation_PickFileResult *operation, AsyncStatus status)
{ completion_status = status; ++callbacks; SetEvent(completed); return S_OK; }
static IAsyncOperationCompletedHandler_PickFileResultVtbl handler_vtbl =
{ handler_qi, handler_add, handler_release, handler_invoke };

#define CHECK(expression) do { if (!(expression)) { printf("FAIL %u: %s\n", __LINE__, #expression); return 1; } } while (0)
int wmain(int argc, WCHAR **argv)
{
    static const WCHAR class_name[] = L"Microsoft.Windows.Storage.Pickers.FileSavePicker";
    /* The IDs the game asks with, from Windows App SDK 1.8. */
    static const IID factory_iid = {0x2e256696,0x30b6,0x5a05,{0xa8,0xf5,0xc7,0x52,0xdb,0x6d,0xd2,0x68}};
    static const IID picker_iid = {0x79f1f4df,0x741b,0x59b2,{0xaa,0x06,0xfe,0x9a,0xc8,0x17,0xb7,0xdd}};
    IFileSavePickerFactory *factory;
    IFileSavePicker *picker, *same;
    IMap_HSTRING_IVector_HSTRING *choices;
    IAsyncOperation_PickFileResult *operation;
    IAsyncInfo *info;
    IPickFileResult *result;
    IAsyncOperationCompletedHandler_PickFileResult handler = { &handler_vtbl };
    PickerLocationId location;
    WindowId window = {0};
    HSTRING name, text, path;
    HRESULT hr;
    BOOLEAN replaced;
    HANDLE file;
    BYTE bytes[16];
    DWORD read;
    INT32 order;
    setvbuf(stdout, NULL, _IONBF, 0);
    CHECK(argc == 2);
    CHECK(IsEqualIID(&factory_iid, &IID_IFileSavePickerFactory) && IsEqualIID(&picker_iid, &IID_IFileSavePicker));
    CHECK(SUCCEEDED(RoInitialize(RO_INIT_MULTITHREADED)));
    CHECK(WindowsCreateString(class_name, wcslen(class_name), &name) == S_OK);
    hr = RoGetActivationFactory(name, &factory_iid, (void **)&factory);
    printf("APP_SAVE_PICKER_ACTIVATION=%08lx\n", hr);
    CHECK(hr == S_OK);
    WindowsDeleteString(name);
    CHECK(IFileSavePickerFactory_CreateInstance(factory, window, &picker) == S_OK);
    IFileSavePickerFactory_Release(factory);
    CHECK(IFileSavePicker_QueryInterface(picker, &picker_iid, (void **)&same) == S_OK && same == picker);
    IFileSavePicker_Release(same);
    CHECK(IFileSavePicker_GetRuntimeClassName(picker, &name) == S_OK);
    CHECK(!wcscmp(WindowsGetStringRawBuffer(name, NULL), class_name));
    WindowsDeleteString(name);

    CHECK(IFileSavePicker_get_SuggestedStartLocation(picker, &location) == S_OK && location == PickerLocationId_Unspecified);
    CHECK(IFileSavePicker_put_SuggestedStartLocation(picker, (PickerLocationId)4) == E_INVALIDARG);
    CHECK(IFileSavePicker_put_SuggestedStartLocation(picker, PickerLocationId_DocumentsLibrary) == S_OK);
    CHECK(WindowsCreateString(L"My world 日本語", wcslen(L"My world 日本語"), &text) == S_OK);
    CHECK(IFileSavePicker_put_SuggestedFileName(picker, text) == S_OK);
    CHECK(IFileSavePicker_get_SuggestedFileName(picker, &name) == S_OK);
    CHECK(WindowsCompareStringOrdinal(text, name, &order) == S_OK && !order);
    WindowsDeleteString(name);
    WindowsDeleteString(text);
    CHECK(WindowsCreateString(L"Export", 6, &text) == S_OK);
    CHECK(IFileSavePicker_put_CommitButtonText(picker, text) == S_OK);
    WindowsDeleteString(text);
    CHECK(WindowsCreateString(L"a\0b", 3, &text) == S_OK);
    CHECK(IFileSavePicker_put_CommitButtonText(picker, text) == E_INVALIDARG);
    WindowsDeleteString(text);
    /* Each string property reads back its own value: the order of the interface's methods. */
    CHECK(WindowsCreateString(L".mcworld", 8, &text) == S_OK);
    CHECK(IFileSavePicker_put_DefaultFileExtension(picker, text) == S_OK);
    WindowsDeleteString(text);
    CHECK(WindowsCreateString(L"C:\\users", 8, &text) == S_OK);
    CHECK(IFileSavePicker_put_SuggestedFolder(picker, text) == S_OK);
    WindowsDeleteString(text);
    CHECK(IFileSavePicker_get_DefaultFileExtension(picker, &name) == S_OK);
    CHECK(!wcscmp(WindowsGetStringRawBuffer(name, NULL), L".mcworld"));
    WindowsDeleteString(name);
    CHECK(IFileSavePicker_get_SuggestedFolder(picker, &name) == S_OK);
    CHECK(!wcscmp(WindowsGetStringRawBuffer(name, NULL), L"C:\\users"));
    WindowsDeleteString(name);
    CHECK(IFileSavePicker_get_CommitButtonText(picker, &name) == S_OK);
    CHECK(!wcscmp(WindowsGetStringRawBuffer(name, NULL), L"Export"));
    WindowsDeleteString(name);

    CHECK(IFileSavePicker_get_FileTypeChoices(picker, &choices) == S_OK);
    CHECK(WindowsCreateString(L".mcworld", 8, &file_extension) == S_OK);
    CHECK(WindowsCreateString(L"Minecraft World", 15, &text) == S_OK);
    CHECK(IMap_HSTRING_IVector_HSTRING_Insert(choices, text, &vector, &replaced) == S_OK);
    WindowsDeleteString(text);
    IMap_HSTRING_IVector_HSTRING_Release(choices);

    completed = CreateEventW(NULL, TRUE, FALSE, NULL);
    CHECK(completed != NULL);
    CHECK(IFileSavePicker_PickSaveFileAsync(picker, &operation) == S_OK);
    CHECK(IAsyncOperation_PickFileResult_QueryInterface(operation, &IID_IAsyncInfo, (void **)&info) == S_OK);
    CHECK(IAsyncOperation_PickFileResult_put_Completed(operation, &handler) == S_OK);
    CHECK(WaitForSingleObject(completed, 180000) == WAIT_OBJECT_0);
    CHECK(IAsyncInfo_get_ErrorCode(info, &hr) == S_OK);
    printf("APP_SAVE_PICKER_STATUS=%u ERROR=%08lx\n", completion_status, hr);
    CHECK(callbacks == 1 && completion_status == Completed);
    CHECK(IAsyncOperation_PickFileResult_GetResults(operation, &result) == S_OK);
    if (!wcscmp(argv[1], L"--cancel"))
    {
        CHECK(result == NULL);
        printf("APP_SAVE_PICKER_CANCEL_OK\n");
    }
    else
    {
        CHECK(result != NULL);
        CHECK(IPickFileResult_get_Path(result, &path) == S_OK);
        CHECK(!wcscmp(WindowsGetStringRawBuffer(path, NULL), argv[1]));
        /* The picker left a file there: empty, or the one that was. */
        file = CreateFileW(WindowsGetStringRawBuffer(path, NULL), GENERIC_READ | GENERIC_WRITE,
                          FILE_SHARE_READ, NULL, OPEN_EXISTING, 0, NULL);
        CHECK(file != INVALID_HANDLE_VALUE);
        CHECK(ReadFile(file, bytes, sizeof(bytes), &read, NULL));
        CHECK(read == 0 || (read == 8 && !memcmp(bytes, "original", 8)));
        printf("APP_SAVE_PICKER_FILE=%s\n", read ? "kept" : "created");
        CHECK(SetFilePointer(file, 0, NULL, FILE_BEGIN) != INVALID_SET_FILE_POINTER);
        CHECK(WriteFile(file, "exported", 8, &read, NULL) && read == 8);
        CloseHandle(file);
        WindowsDeleteString(path);
        IPickFileResult_Release(result);
        printf("APP_SAVE_PICKER_HOST_WRITE_OK\n");
    }
    CHECK(IAsyncInfo_Close(info) == S_OK);
    IAsyncInfo_Release(info);
    IAsyncOperation_PickFileResult_Release(operation);
    IFileSavePicker_Release(picker);
    WindowsDeleteString(file_extension);
    CloseHandle(completed);
    RoUninitialize();
    return 0;
}
