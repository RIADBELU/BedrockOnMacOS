/*
 * GameInput.dll: every export forwards to GameInputRedist.dll.
 *
 * Windows has one GameInput in a process under two names. GameInput.dll in System32 is a thin loader, and the
 * implementation it hands on to is the redistributable, GameInputRedist.dll, the same module the game's own loader
 * finds through the GameInput registry key.
 *
 * Blockintosh used to install the licensed GameInputRedist.dll under both names (launch-experiment.py), as two
 * files. That is two GameInputs once anything asks for GameInput.dll by name beside the game's GameInputRedist.dll:
 * SDL does (its GameInput joystick driver), and a client DLL that carries SDL (DLL injection's Latite) crashed
 * Minecraft at startup, an access violation inside the second copy and then its fail-fast.
 *
 * This is the System32 GameInput.dll instead: no code of its own, each export a forwarder (gameinput_forward.def), so
 * GameInput.dll and GameInputRedist.dll are the one module again.
 *
 * Copyright 2026 Blockintosh contributors. AGPL-3.0-only, as the rest of Blockintosh's own code.
 */

#include <windows.h>

BOOL WINAPI DllMain(HINSTANCE instance, DWORD reason, void *reserved)
{
    (void)reserved;
    if (reason == DLL_PROCESS_ATTACH) DisableThreadLibraryCalls(instance);
    return TRUE;
}
