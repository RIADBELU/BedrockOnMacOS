/* Native app identity for the existing Wine runtime; no Windows image changes. */
#include <dlfcn.h>
#include <stdio.h>
#include <stdlib.h>
#include <stdint.h>
#include <sys/mman.h>
#include <sys/sysctl.h>
#include <unistd.h>
#include <CommonCrypto/CommonDigest.h>
#include <string.h>
#include <limits.h>
#include <mach-o/dyld.h>

static char runtime_path[PATH_MAX];

static int resolve_runtime(void)
{
    /* A launch may name another copy of the same ntdll (Windows 10 Edition on FEX runs a linked copy of the runtime
     * whose own lib/wine holds its DLLs; ntdll finds that folder from where it was loaded). It must be an absolute
     * path, and runtime_matches still requires the pinned digest, so only these exact bytes load. */
    const char *override = getenv("BOM_GAME_HOST_NTDLL");
    if (override && override[0]) {
        return override[0] == '/' && realpath(override, runtime_path) != NULL;
    }
    if (BOM_NTDLL_PATH[0] == '/') {
        return realpath(BOM_NTDLL_PATH, runtime_path) != NULL;
    }
    char executable[PATH_MAX], resolved[PATH_MAX], combined[PATH_MAX];
    uint32_t size = sizeof(executable);
    if (_NSGetExecutablePath(executable, &size) || !realpath(executable, resolved)) return 0;
    char *slash = strrchr(resolved, '/');
    if (!slash) return 0;
    *slash = '\0';
    if (snprintf(combined, sizeof(combined), "%s/%s", resolved, BOM_NTDLL_PATH) >= (int)sizeof(combined)) return 0;
    return realpath(combined, runtime_path) != NULL;
}

/* Match the installed x64 Wine loader's reserved address ranges before dyld
 * loads frameworks. ntdll reads this exported list during virtual_init.
 * build-game-host.py reads the loader's own WINE_* segments: Blockintosh Wine 9.0's has only WINE_RESERVE, while
 * the loader this host was first written for also had WINE_TOP_DOWN. Reserving (and offering ntdll) a range its own
 * loader doesn't lays the process out differently from the runtime Wine was built and tested with. */
#if defined(__x86_64__)
#ifndef BOM_TOP_DOWN_RESERVE
#error "Build with scripts/build-game-host.py, which sets BOM_TOP_DOWN_RESERVE from the Wine loader."
#endif
__asm__(".zerofill WINE_RESERVE,WINE_RESERVE,_bom_low_reserve,0x1fffff000");
#if BOM_TOP_DOWN_RESERVE
__asm__(".zerofill WINE_TOP_DOWN,WINE_TOP_DOWN,_bom_high_reserve,0x1ff0000");
#endif
struct reservation { void *address; size_t size; };
static const struct reservation ranges[] = {
    {(void *)0x1000, 0x1fffff000},
#if BOM_TOP_DOWN_RESERVE
    {(void *)0x7ff000000000, 0x1ff0000},
#endif
    {NULL, 0}
};
__attribute__((visibility("default"))) const struct reservation *wine_main_preload_info = ranges;
#define BOM_HOST_ARCH "x86_64"
#else
/* Native ARM64 Wine retains the Mach-O loader's default 4 GB PAGEZERO.
 * Its Windows x64 images run through FEX, not Rosetta's address layout. */
__attribute__((visibility("default"))) const void *wine_main_preload_info = NULL;
#define BOM_HOST_ARCH "arm64"
#endif

static int runtime_matches(void)
{
    FILE *file = fopen(runtime_path, "rb");
    if (!file) return 0;
    CC_SHA256_CTX context;
    unsigned char buffer[65536], digest[CC_SHA256_DIGEST_LENGTH];
    char hex[65];
    size_t count;
    CC_SHA256_Init(&context);
    while ((count = fread(buffer, 1, sizeof(buffer), file)))
        CC_SHA256_Update(&context, buffer, (CC_LONG)count);
    int failed = ferror(file);
    fclose(file);
    CC_SHA256_Final(digest, &context);
    for (unsigned i = 0; i < sizeof(digest); ++i) sprintf(hex + i * 2, "%02x", digest[i]);
    return !failed && !strcmp(hex, BOM_NTDLL_SHA256);
}

int main(int argc, char **argv)
{
    if (!resolve_runtime() || !runtime_matches()) {
        fputs("Minecraft Game Mode host: Wine runtime changed or is missing. Rebuild the game host.\n", stderr);
        return 1;
    }
    if (argc == 2 && !strcmp(argv[1], "--verify")) {
        printf("Minecraft game host verified; architecture=%s pid=%d\n", BOM_HOST_ARCH, getpid());
        return 0;
    }
    if (argc < 2 || !getenv("WINEPREFIX")) {
        fputs("Launch Minecraft through the BedrockOnMacOS launcher.\n", stderr);
        return 1;
    }
#if defined(__x86_64__)
    /* Rosetta reads ROSETTA_ADVERTISE_AVX only when a process starts. Without it, the x86_64 ntdll
     * (advertise_rosetta_avx) execs again through Wine's bare lib/wine/x86_64-unix/wine loader to set it,
     * and the game loses this app's identity: macOS lists it as "wine", without Game Mode, the overlay or
     * the quit shortcuts. Start again as this same host with it set, before Wine is loaded. */
    int translated = 0;
    size_t translated_size = sizeof(translated);
    const char *avx = getenv("ROSETTA_ADVERTISE_AVX");
    if (!sysctlbyname("sysctl.proc_translated", &translated, &translated_size, NULL, 0) && translated == 1 &&
        !(avx && !strcmp(avx, "1"))) {
        char self[PATH_MAX], resolved_self[PATH_MAX];
        uint32_t self_size = sizeof(self);
        if (_NSGetExecutablePath(self, &self_size) || !realpath(self, resolved_self)) {
            fputs("Minecraft Game Mode host: could not resolve its executable.\n", stderr);
            return 1;
        }
        setenv("ROSETTA_ADVERTISE_AVX", "1", 1);
        execv(resolved_self, argv);
        perror("Minecraft Game Mode host: could not start again with ROSETTA_ADVERTISE_AVX");
        return 1;
    }
    for (unsigned i = 0; ranges[i].size; ++i) {
        if (mmap(ranges[i].address, ranges[i].size, PROT_NONE,
                 MAP_FIXED | MAP_PRIVATE | MAP_ANON | MAP_NORESERVE, -1, 0) == MAP_FAILED) {
            fputs("Minecraft Game Mode host: could not reserve Wine address space.\n", stderr);
            return 1;
        }
    }
#endif
    /* This process is already the native loader, so Wine must not replace it with
     * the unbundled command-line loader during its command-line bootstrap. */
    setenv("WINELOADERNOEXEC", "1", 1);
    /* Children created by Wine must re-enter this same verified app host.
     * WINELOADERNOEXEC covers only the initial command-line bootstrap. */
    char host_path[PATH_MAX], resolved_host[PATH_MAX];
    uint32_t host_size = sizeof(host_path);
    if (_NSGetExecutablePath(host_path, &host_size) || !realpath(host_path, resolved_host)) {
        fputs("Minecraft Game Mode host: could not resolve its executable.\n", stderr);
        return 1;
    }
    setenv("BOM_GAME_HOST_EXEC", resolved_host, 1);
    setenv("BOM_GAME_HOST_CHAIN", "1", 1);
    char diagnostic_pid[32];
    snprintf(diagnostic_pid, sizeof(diagnostic_pid), "%d", getpid());
    setenv("BOM_GAME_HOST_PID", diagnostic_pid, 1);
    /* Older D3DMetal bridges resolve Nt* exports through RTLD_DEFAULT (not
     * through their Unix-call handle). Match Wine's global runtime scope so
     * those callbacks resolve when the native app is the initial loader. */
    void *runtime = dlopen(runtime_path, RTLD_NOW | RTLD_GLOBAL);
    void (*start)(int, char **) = runtime ? dlsym(runtime, "__wine_main") : NULL;
    if (!start) {
        fputs("Minecraft Game Mode host: Wine entry point could not be loaded.\n", stderr);
        return 1;
    }
    printf("BOM_GAME_HOST_STARTED pid=%d architecture=%s; macOS controls Game Mode activation\n", getpid(), BOM_HOST_ARCH);
    fflush(stdout);
    start(argc, argv);
    return 1;
}
