/*
 * Windows.Web.Http for client DLLs: the WinRT classes a client makes before it sends a web request, on a Wine that
 * has none of them.
 *
 * A client DLL (DLL injection's Latite) fetches its plugin list and its script engine with
 * Windows.Web.Http.HttpClient. It catches a request that fails, but it constructs the client, the request and the
 * method outside its try block, and Blockintosh Wine has no Windows.Web.Http: the constructor throws "class not
 * registered" on the game's render thread and Minecraft closes on the first frame the client draws.
 *
 * This DLL is those three classes with nothing behind them: HttpClient, HttpRequestMessage and HttpMethod can be
 * made, and every request answers E_NOTIMPL, which the client reports as it would a failed download. Nothing is
 * sent. Windows.Foundation.Uri is Wine's own (iertutil).
 *
 * It needs no registration. C++/WinRT, when RoGetActivationFactory has no class, loads "Windows.Web.Http.dll" by
 * name and asks its DllGetActivationFactory; Blockintosh's injector loads this file under that name ahead of the
 * player's DLLs (launcher_dll_injection.py), so the name resolves to it. On a Wine that has the classes this DLL is
 * never asked.
 *
 * Interface IDs and method order: Windows.Web.Http in the Windows SDK's metadata.
 *
 * Copyright 2026 Blockintosh contributors. AGPL-3.0-only, as the rest of Blockintosh's own code.
 */

#define COBJMACROS
#include <windows.h>
#include <inspectable.h>
#include <winstring.h>

#define REQUEST_FAILED E_NOTIMPL

static const GUID iid_unknown = {0x00000000, 0x0000, 0x0000, {0xc0, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x46}};
static const GUID iid_inspectable = {0xaf86e2e0, 0xb12d, 0x4c6a, {0x9c, 0x5a, 0xd7, 0xaa, 0x65, 0x10, 0x1e, 0x90}};
static const GUID iid_agile_object = {0x94ea2b94, 0xe9cc, 0x49e0, {0xc0, 0xff, 0xee, 0x64, 0xca, 0x8f, 0x5b, 0x90}};
static const GUID iid_activation_factory = {0x00000035, 0x0000, 0x0000, {0xc0, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x46}};
static const GUID iid_http_client = {0x7fda1151, 0x3574, 0x4880, {0xa8, 0xba, 0xe6, 0xb1, 0xe0, 0x06, 0x1f, 0x3d}};
static const GUID iid_http_method = {0x728d4022, 0x700d, 0x4fe0, {0xaf, 0xa5, 0x40, 0x29, 0x9c, 0x58, 0xdb, 0xfd}};
static const GUID iid_http_method_statics = {0x64d171f0, 0xd99a, 0x4153, {0x8d, 0xc6, 0xd6, 0x8c, 0xc4, 0xcc, 0xe3, 0x17}};
static const GUID iid_http_request_message = {0xf5762b3c, 0x74d4, 0x4811, {0xb5, 0xdc, 0x9f, 0x8b, 0x4e, 0x2f, 0x9a, 0xbf}};
static const GUID iid_http_request_message_factory = {0x5bac994e, 0x3886, 0x412e, {0xae, 0xc3, 0x52, 0xec, 0x7f, 0x25, 0x61, 0x6f}};

/* One interface of an object. An instance has the one; a class's factory has two (IActivationFactory and its own),
 * which name each other, and the first is the object's identity. Factories are static and never freed. */
struct object {
    const void *vtable;
    const GUID *iid;
    const WCHAR *class_name;
    struct object *identity, *other;
    LONG references;                   /* an instance's; 0 on a factory */
    const WCHAR *verb;                 /* HttpMethod */
    IInspectable *method, *uri;        /* HttpRequestMessage */
};

static struct object *identity(struct object *o)
{
    return o->identity ? o->identity : o;
}

static HRESULT STDMETHODCALLTYPE query_interface(struct object *o, REFIID iid, void **out)
{
    struct object *found = NULL, *first = identity(o);
    if (!out) return E_POINTER;
    if (IsEqualGUID(iid, &iid_unknown) || IsEqualGUID(iid, &iid_inspectable) || IsEqualGUID(iid, &iid_agile_object) ||
        IsEqualGUID(iid, first->iid))
        found = first;
    else if (first->other && IsEqualGUID(iid, first->other->iid))
        found = first->other;
    *out = found;
    if (!found) return E_NOINTERFACE;
    if (first->references) InterlockedIncrement(&first->references);
    return S_OK;
}

static ULONG STDMETHODCALLTYPE add_ref(struct object *o)
{
    o = identity(o);
    return o->references ? (ULONG)InterlockedIncrement(&o->references) : 1;
}

static ULONG STDMETHODCALLTYPE release(struct object *o)
{
    ULONG left;
    o = identity(o);
    if (!o->references) return 1;
    left = (ULONG)InterlockedDecrement(&o->references);
    if (left) return left;
    if (o->method) IInspectable_Release(o->method);
    if (o->uri) IInspectable_Release(o->uri);
    HeapFree(GetProcessHeap(), 0, o);
    return 0;
}

static HRESULT STDMETHODCALLTYPE get_iids(struct object *o, ULONG *count, IID **iids)
{
    (void)o;
    if (count) *count = 0;
    if (iids) *iids = NULL;
    return S_OK;
}

static HRESULT STDMETHODCALLTYPE get_runtime_class_name(struct object *o, HSTRING *name)
{
    const WCHAR *text = identity(o)->class_name;
    return WindowsCreateString(text, (UINT32)lstrlenW(text), name);
}

static HRESULT STDMETHODCALLTYPE get_trust_level(struct object *o, TrustLevel *level)
{
    (void)o;
    if (level) *level = BaseTrust;
    return S_OK;
}

#define INSPECTABLE query_interface, add_ref, release, get_iids, get_runtime_class_name, get_trust_level

static struct object *instance(const void *vtable, const GUID *iid, const WCHAR *class_name)
{
    struct object *o = HeapAlloc(GetProcessHeap(), HEAP_ZERO_MEMORY, sizeof(*o));
    if (!o) return NULL;
    o->vtable = vtable;
    o->iid = iid;
    o->class_name = class_name;
    o->references = 1;
    return o;
}

/* --- what every class answers for a method it has nothing behind --- */

static HRESULT STDMETHODCALLTYPE no_object(struct object *o, void **out)
{
    (void)o;
    if (out) *out = NULL;
    return E_NOTIMPL;
}

static HRESULT STDMETHODCALLTYPE ignore_object(struct object *o, void *value)
{
    (void)o; (void)value;
    return S_OK;
}

/* --- Windows.Web.Http.HttpClient: every request fails --- */

static HRESULT STDMETHODCALLTYPE request(struct object *o, void *subject, void **operation)
{
    (void)o; (void)subject;
    if (operation) *operation = NULL;
    return REQUEST_FAILED;
}

static HRESULT STDMETHODCALLTYPE request_with_option(struct object *o, void *subject, int option, void **operation)
{
    (void)o; (void)subject; (void)option;
    if (operation) *operation = NULL;
    return REQUEST_FAILED;
}

static HRESULT STDMETHODCALLTYPE request_with_content(struct object *o, void *uri, void *content, void **operation)
{
    (void)o; (void)uri; (void)content;
    if (operation) *operation = NULL;
    return REQUEST_FAILED;
}

static const void *const client_vtable[] = {
    INSPECTABLE,
    request,                /* DeleteAsync */
    request,                /* GetAsync */
    request_with_option,    /* GetAsync with a completion option */
    request,                /* GetBufferAsync */
    request,                /* GetInputStreamAsync */
    request,                /* GetStringAsync */
    request_with_content,   /* PostAsync */
    request_with_content,   /* PutAsync */
    request,                /* SendRequestAsync */
    request_with_option,    /* SendRequestAsync with a completion option */
    no_object,              /* DefaultRequestHeaders */
};

static HRESULT STDMETHODCALLTYPE activate_client(struct object *factory, IInspectable **out)
{
    (void)factory;
    if (!out) return E_POINTER;
    *out = (IInspectable *)instance(client_vtable, &iid_http_client, L"Windows.Web.Http.HttpClient");
    return *out ? S_OK : E_OUTOFMEMORY;
}

/* --- Windows.Web.Http.HttpMethod --- */

static HRESULT STDMETHODCALLTYPE method_verb(struct object *o, HSTRING *verb)
{
    return WindowsCreateString(o->verb, (UINT32)lstrlenW(o->verb), verb);
}

static const void *const method_vtable[] = { INSPECTABLE, method_verb };

static HRESULT method(const WCHAR *verb, void **out)
{
    struct object *o;
    if (!out) return E_POINTER;
    *out = o = instance(method_vtable, &iid_http_method, L"Windows.Web.Http.HttpMethod");
    if (!o) return E_OUTOFMEMORY;
    o->verb = verb;
    return S_OK;
}

#define VERB(function, text) \
    static HRESULT STDMETHODCALLTYPE function(struct object *o, void **out) { (void)o; return method(text, out); }
VERB(method_delete, L"DELETE")
VERB(method_get, L"GET")
VERB(method_head, L"HEAD")
VERB(method_options, L"OPTIONS")
VERB(method_patch, L"PATCH")
VERB(method_post, L"POST")
VERB(method_put, L"PUT")

static const void *const method_statics_vtable[] = {
    INSPECTABLE, method_delete, method_get, method_head, method_options, method_patch, method_post, method_put,
};

/* --- Windows.Web.Http.HttpRequestMessage: keeps the method and the address it was made with --- */

static HRESULT keep(IInspectable **slot, IInspectable *value)
{
    if (value) IInspectable_AddRef(value);
    if (*slot) IInspectable_Release(*slot);
    *slot = value;
    return S_OK;
}

static HRESULT give(IInspectable *value, IInspectable **out)
{
    if (!out) return E_POINTER;
    if (value) IInspectable_AddRef(value);
    *out = value;
    return S_OK;
}

static HRESULT STDMETHODCALLTYPE message_method(struct object *o, IInspectable **out) { return give(o->method, out); }
static HRESULT STDMETHODCALLTYPE message_set_method(struct object *o, IInspectable *value) { return keep(&o->method, value); }
static HRESULT STDMETHODCALLTYPE message_uri(struct object *o, IInspectable **out) { return give(o->uri, out); }
static HRESULT STDMETHODCALLTYPE message_set_uri(struct object *o, IInspectable *value) { return keep(&o->uri, value); }

static const void *const message_vtable[] = {
    INSPECTABLE,
    no_object,              /* Content */
    ignore_object,          /* Content, set */
    no_object,              /* Headers */
    message_method, message_set_method,
    no_object,              /* Properties */
    message_uri, message_set_uri,
    no_object,              /* TransportInformation */
};

static HRESULT STDMETHODCALLTYPE message_create(struct object *factory, IInspectable *method_object, IInspectable *uri,
        void **out)
{
    struct object *o;
    (void)factory;
    if (!out) return E_POINTER;
    *out = o = instance(message_vtable, &iid_http_request_message, L"Windows.Web.Http.HttpRequestMessage");
    if (!o) return E_OUTOFMEMORY;
    keep(&o->method, method_object);
    keep(&o->uri, uri);
    return S_OK;
}

static const void *const message_factory_vtable[] = { INSPECTABLE, message_create };

/* --- the classes' factories --- */

static const void *const client_activation_vtable[] = { INSPECTABLE, activate_client };
static const void *const no_activation_vtable[] = { INSPECTABLE, no_object };

static struct object method_statics, message_factory;
static struct object client_class = {client_activation_vtable, &iid_activation_factory, L"Windows.Web.Http.HttpClient",
                                     NULL, NULL, 0, NULL, NULL, NULL};
static struct object method_class = {no_activation_vtable, &iid_activation_factory, L"Windows.Web.Http.HttpMethod",
                                     NULL, &method_statics, 0, NULL, NULL, NULL};
static struct object method_statics = {method_statics_vtable, &iid_http_method_statics, NULL, &method_class, NULL, 0,
                                       NULL, NULL, NULL};
static struct object message_class = {no_activation_vtable, &iid_activation_factory,
                                      L"Windows.Web.Http.HttpRequestMessage", NULL, &message_factory, 0, NULL, NULL, NULL};
static struct object message_factory = {message_factory_vtable, &iid_http_request_message_factory, NULL,
                                        &message_class, NULL, 0, NULL, NULL, NULL};

HRESULT WINAPI DllGetActivationFactory(HSTRING class_id, void **factory)
{
    static struct object *const classes[] = {&client_class, &method_class, &message_class};
    const WCHAR *name = WindowsGetStringRawBuffer(class_id, NULL);
    if (!factory) return E_POINTER;
    *factory = NULL;
    for (unsigned i = 0; name && i < sizeof(classes) / sizeof(classes[0]); i++)
        if (!lstrcmpW(name, classes[i]->class_name)) *factory = classes[i];
    return *factory ? S_OK : CLASS_E_CLASSNOTAVAILABLE;
}

HRESULT WINAPI DllCanUnloadNow(void)
{
    return S_FALSE;
}

BOOL WINAPI DllMain(HINSTANCE instance_handle, DWORD reason, void *reserved)
{
    (void)reserved;
    if (reason == DLL_PROCESS_ATTACH) {
        DisableThreadLibraryCalls(instance_handle);
        OutputDebugStringA("windows.web.http: ready\n");
    }
    return TRUE;
}
