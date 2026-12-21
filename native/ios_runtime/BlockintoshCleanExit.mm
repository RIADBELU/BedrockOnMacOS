// Blockintosh Native: let Minecraft for iOS quit.
//
// When the game exits on macOS (Cmd+Q, a quit request from the launcher, SIGTERM), exit() runs its static
// destructors; one locks a mutex that is already destroyed ("mutex lock failed: Invalid argument"), the uncaught
// exception reaches the game's crash handler, and that handler loops through std::terminate and abort forever, so
// the process never ends. By the time exit() is called the game has already done its own quitting (the app
// delegate's termination, its saves), so this replaces exit() with flushing standard I/O and _exit(): the process
// ends with the same status and skips only those destructors.
//
// On by default; BOM_CLEAN_EXIT=0 keeps the system exit() for comparison.
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <unistd.h>

__attribute__((noreturn)) static void BOMCleanExit(int status) {
    const char *setting = getenv("BOM_CLEAN_EXIT");
    // exit() called from inside this library is the system's own: interposing does not apply to the interposer.
    if (setting && strcmp(setting, "0") == 0) exit(status);
    fflush(NULL);
    _exit(status);
}

__attribute__((used)) static struct {
    const void *replacement;
    const void *replacee;
} kBOMInterposeExit __attribute__((section("__DATA,__interpose"))) = {
    (const void *)(uintptr_t)&BOMCleanExit,
    (const void *)(uintptr_t)&exit,
};
