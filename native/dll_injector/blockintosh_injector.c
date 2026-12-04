/* Blockintosh DLL injector: loads player-chosen DLLs into Minecraft.Windows.exe.
 *
 * Runs with the game's own Wine and WINEPREFIX, so it shares the game's
 * wineserver and sees the game as an ordinary Windows process. The DLL is
 * loaded with LoadLibraryW on a remote thread, the standard technique.
 *
 *   blockintosh-injector inject <timeout-seconds> <delay-ms> <dll> [<dll> ...]
 *
 * Waits up to <timeout-seconds> for Minecraft.Windows.exe, then <delay-ms> more,
 * then loads each DLL in order. One line per DLL on stdout:
 *   ok <dll>            loaded
 *   fail <dll>: <why>   not loaded
 * Exit status: 0 all loaded, 1 some failed, 2 usage, 3 no game found.
 */
#define WIN32_LEAN_AND_MEAN
#include <windows.h>
#include <tlhelp32.h>
#include <stdio.h>
#include <stdlib.h>
#include <wchar.h>

static const wchar_t GAME[] = L"Minecraft.Windows.exe";

static DWORD find_game(void)
{
    PROCESSENTRY32W entry = { .dwSize = sizeof(entry) };
    HANDLE snapshot = CreateToolhelp32Snapshot(TH32CS_SNAPPROCESS, 0);
    DWORD pid = 0;
    BOOL ok;

    if (snapshot == INVALID_HANDLE_VALUE) return 0;
    for (ok = Process32FirstW(snapshot, &entry); ok; ok = Process32NextW(snapshot, &entry))
        if (!_wcsicmp(entry.szExeFile, GAME)) { pid = entry.th32ProcessID; break; }
    CloseHandle(snapshot);
    return pid;
}

/* The base of a module named <name> in process <pid>, or 0. */
static ULONG_PTR module_base(DWORD pid, const wchar_t *name)
{
    MODULEENTRY32W entry = { .dwSize = sizeof(entry) };
    HANDLE snapshot;
    ULONG_PTR base = 0;
    BOOL ok;

    do snapshot = CreateToolhelp32Snapshot(TH32CS_SNAPMODULE, pid);
    while (snapshot == INVALID_HANDLE_VALUE && GetLastError() == ERROR_BAD_LENGTH);
    if (snapshot == INVALID_HANDLE_VALUE) return 0;
    for (ok = Module32FirstW(snapshot, &entry); ok; ok = Module32NextW(snapshot, &entry))
        if (!_wcsicmp(entry.szModule, name)) { base = (ULONG_PTR)entry.modBaseAddr; break; }
    CloseHandle(snapshot);
    return base;
}

/* LoadLibraryW's address in the game: the same offset into the same module
 * (kernel32 may forward it to kernelbase) as in this process. */
static ULONG_PTR remote_load_library(DWORD pid)
{
    FARPROC local = GetProcAddress(GetModuleHandleW(L"kernel32.dll"), "LoadLibraryW");
    HMODULE provider = NULL;
    wchar_t path[MAX_PATH];
    const wchar_t *name;
    ULONG_PTR remote;

    if (!local || !GetModuleHandleExW(GET_MODULE_HANDLE_EX_FLAG_FROM_ADDRESS |
                                      GET_MODULE_HANDLE_EX_FLAG_UNCHANGED_REFCOUNT,
                                      (LPCWSTR)local, &provider) ||
        !GetModuleFileNameW(provider, path, MAX_PATH))
        return 0;
    name = wcsrchr(path, L'\\');
    name = name ? name + 1 : path;
    if (!(remote = module_base(pid, name))) return 0;
    return remote + ((ULONG_PTR)local - (ULONG_PTR)provider);
}

static int inject(DWORD pid, ULONG_PTR loader, const wchar_t *dll)
{
    SIZE_T bytes = (wcslen(dll) + 1) * sizeof(wchar_t), written = 0;
    HANDLE process, thread;
    DWORD wait, loaded = 0;
    void *remote;

    if (GetFileAttributesW(dll) == INVALID_FILE_ATTRIBUTES)
    {
        wprintf(L"fail %ls: file not found\n", dll);
        return 0;
    }
    process = OpenProcess(PROCESS_CREATE_THREAD | PROCESS_QUERY_INFORMATION | PROCESS_VM_OPERATION |
                          PROCESS_VM_WRITE | PROCESS_VM_READ, FALSE, pid);
    if (!process)
    {
        wprintf(L"fail %ls: could not open Minecraft (error %lu)\n", dll, GetLastError());
        return 0;
    }
    remote = VirtualAllocEx(process, NULL, bytes, MEM_COMMIT | MEM_RESERVE, PAGE_READWRITE);
    if (!remote || !WriteProcessMemory(process, remote, dll, bytes, &written) || written != bytes)
    {
        wprintf(L"fail %ls: could not pass the DLL path to Minecraft (error %lu)\n", dll, GetLastError());
        if (remote) VirtualFreeEx(process, remote, 0, MEM_RELEASE);
        CloseHandle(process);
        return 0;
    }
    thread = CreateRemoteThread(process, NULL, 0, (LPTHREAD_START_ROUTINE)loader, remote, 0, NULL);
    if (!thread)
    {
        wprintf(L"fail %ls: could not start the loader thread (error %lu)\n", dll, GetLastError());
        VirtualFreeEx(process, remote, 0, MEM_RELEASE);
        CloseHandle(process);
        return 0;
    }
    wait = WaitForSingleObject(thread, 30000);
    if (wait == WAIT_OBJECT_0) GetExitCodeThread(thread, &loaded);
    CloseHandle(thread);
    /* a loader still running owns the path: leave it rather than free it under the thread */
    if (wait == WAIT_OBJECT_0) VirtualFreeEx(process, remote, 0, MEM_RELEASE);
    CloseHandle(process);
    if (wait != WAIT_OBJECT_0)
        wprintf(L"fail %ls: the DLL did not finish loading within 30 seconds\n", dll);
    else if (!loaded)
        wprintf(L"fail %ls: Windows could not load it (a missing dependency, or not a 64-bit DLL)\n", dll);
    else
        wprintf(L"ok %ls\n", dll);
    fflush(stdout);
    return wait == WAIT_OBJECT_0 && loaded;
}

int wmain(int argc, wchar_t **argv)
{
    DWORD pid = 0, start = GetTickCount(), timeout, delay;
    ULONG_PTR loader = 0;
    int i, failures = 0;

    if (argc < 5 || _wcsicmp(argv[1], L"inject"))
    {
        fputws(L"usage: blockintosh-injector inject <timeout-seconds> <delay-ms> <dll> [<dll> ...]\n", stderr);
        return 2;
    }
    timeout = wcstoul(argv[2], NULL, 10) * 1000;
    delay = wcstoul(argv[3], NULL, 10);
    /* the game's modules appear a moment after its process: wait for both */
    while (!(pid = find_game()) || !(loader = remote_load_library(pid)))
    {
        if (GetTickCount() - start >= timeout)
        {
            wprintf(L"fail Minecraft.Windows.exe was not found in this Wine session\n");
            return 3;
        }
        Sleep(250);
    }
    if (delay) Sleep(delay);
    if (!find_game())
    {
        wprintf(L"fail Minecraft closed before its DLLs were loaded\n");
        return 3;
    }
    for (i = 4; i < argc; ++i)
        if (!inject(pid, loader, argv[i])) failures++;
    return failures ? 1 : 0;
}
