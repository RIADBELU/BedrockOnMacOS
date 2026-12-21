#!/usr/bin/env python3
"""Exercise profile restore, setup and repair with real Wine in isolated storage.

No game launch or sign-in. All generated profiles and fixture worlds live in a
temporary directory under artifacts, and their Wine servers stop before cleanup.
"""
import argparse
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import zipfile

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / 'scripts'))
from launcher_paths import ENGINE
from offline_registry import reg_dword, update_prefix_registry
import launcher_profiles
from launcher_content import content_roots


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--game-dir', type=Path, default=ROOT / 'artifacts/Minecraft')
    parser.add_argument('--runtime', choices=(ENGINE, 'metalsharp-fex', 'gamehub-fex', 'gamehub-10'), default=ENGINE)
    args = parser.parse_args()
    (ROOT / 'artifacts').mkdir(exist_ok=True)
    with tempfile.TemporaryDirectory(prefix='profile-lifecycle-check-', dir=ROOT / 'artifacts') as temporary:
        root = Path(temporary).resolve()
        # content_roots follows a profile's links into its shared library only inside the launcher's data folder
        launcher_profiles.DATA = root / 'data'
        env = dict(os.environ, BOM_DATA_DIR=str(root / 'data'))
        selected = 'default'
        def run(*arguments, parse=False):
            if not parse: print('Checking: ' + arguments[0], flush=True)
            result = subprocess.run([sys.executable, '-u', '-B', str(ROOT / 'scripts/launcher_service.py'),
                '--profile', selected, '--runtime', args.runtime, *map(str, arguments)],
                env=env, text=True, capture_output=True, timeout=300)
            if result.returncode:
                raise RuntimeError(result.stdout + result.stderr)
            if parse:
                return json.loads(result.stdout)
            print(result.stdout, end='', flush=True)
        def snapshots(prefix):
            return {p.relative_to(prefix).as_posix(): hashlib.sha256(p.read_bytes()).hexdigest()
                for root in content_roots(prefix) for p in root.rglob('*') if p.is_file()}
        def worlds(prefix):
            # Each edition's worlds, whole. Setup moves them into the shared library, where the legacy UWP ones join
            # their edition's and may take a .recovered- name: their folders change, their number and contents don't.
            return {edition: sorted(sorted((p.relative_to(world).as_posix(), hashlib.sha256(p.read_bytes()).hexdigest())
                                           for p in world.rglob('*') if p.is_file())
                                    for content in content_roots(prefix, edition)
                                    for world in content.glob('minecraftWorlds/*'))
                    for edition in ('release', 'preview')}
        def stop(prefix):
            # A separate host process sees only scratch BOM_DATA_DIR.
            subprocess.run([sys.executable, '-B', '-c',
                'import sys; sys.path.insert(0, sys.argv[1]); import launcher_xbox as x; x.clear_registry(__import__("pathlib").Path(sys.argv[2]), sys.argv[3])',
                str(ROOT / 'scripts'), str(prefix), args.runtime], env=env, check=True)
        original = run('profile-create', '--name', 'Lifecycle integration fixture', parse=True)
        selected = original['id']
        prefix = Path(original['prefixes'][args.runtime])
        restored_prefix = None
        try:
            run('setup', '--game-dir', args.game_dir)
            world = prefix / 'drive_c/users/steamuser/AppData/Roaming/Minecraft Bedrock/Users/Shared/games/com.mojang/minecraftWorlds/LifecycleFixture'
            (world / 'db').mkdir(parents=True)
            (world / 'db/data.ldb').write_bytes(b'isolated integration fixture database')
            (world / 'level.dat').write_bytes(b'isolated integration fixture metadata')
            (world / 'levelname.txt').write_text('Lifecycle fixture')
            for relative in (
                'Roaming/Minecraft Bedrock Preview/Users/Shared/games/com.mojang',
                'Local/Packages/Microsoft.MinecraftUWP_fixture/LocalState/games/com.mojang',
                'Local/Packages/Microsoft.MinecraftWindowsBeta_fixture/LocalState/games/com.mojang',
            ):
                extra = prefix / 'drive_c/users/steamuser/AppData' / relative / 'minecraftWorlds/LifecycleFixture/db'
                extra.mkdir(parents=True)
                (extra / 'data.ldb').write_bytes(relative.encode())
            expected, expected_worlds = snapshots(prefix), worlds(prefix)
            archive_path = root / 'fixture.bomprofile'
            run('profile-archive', '--destination', archive_path)
            restored = run('profile-restore', '--source', archive_path, parse=True)
            selected = restored['id']; restored_prefix = Path(restored['prefixes'][args.runtime])
            if snapshots(restored_prefix) != expected:
                raise RuntimeError('Restored Minecraft data differs from the original.')
            run('setup', '--game-dir', args.game_dir)
            if worlds(restored_prefix) != expected_worlds:
                raise RuntimeError('Setup changed Minecraft data.')
            settled = snapshots(restored_prefix)
            stop(restored_prefix)
            redist = restored_prefix / 'drive_c/Program Files/Microsoft GameInput/x64/GameInputRedist.dll'
            redist_digest = hashlib.sha256(redist.read_bytes()).hexdigest()
            redist.write_bytes(b'isolated corrupted GameInput fixture')
            gdk = restored_prefix / 'drive_c/windows/system32/xgameruntime.dll'
            gdk.write_bytes(b'isolated corrupted GDK fixture')
            update_prefix_registry(restored_prefix, machine=[reg_dword(
                r'Software\Microsoft\Windows NT\CurrentVersion\OEM', 'ConsoleMode', 7)], offline_confirmed=True)
            run('repair', '--game-dir', args.game_dir)
            if hashlib.sha256(redist.read_bytes()).hexdigest() != redist_digest:
                raise RuntimeError('Repair did not restore the damaged GameInput redist.')
            if hashlib.sha256(gdk.read_bytes()).hexdigest() != hashlib.sha256((ROOT / 'artifacts/gdk-build/xgameruntime.dll').read_bytes()).hexdigest():
                raise RuntimeError('Repair did not restore the damaged GDK DLL.')
            stop(restored_prefix)
            from prefix_setup import registry_matches
            if not registry_matches(restored_prefix / 'system.reg', {
                r'Software\Microsoft\Windows NT\CurrentVersion\OEM': {'ConsoleMode': 8}}):
                raise RuntimeError('Repair did not restore the runtime registration.')
            if snapshots(restored_prefix) != settled:
                raise RuntimeError('Repair changed Minecraft data.')
            backup = next((root / 'data/backups' / selected).glob('*.bomprofile'))
            with zipfile.ZipFile(backup) as archive:
                if archive.testzip() is not None: raise RuntimeError('Repair backup CRC failed.')
            removed = run('profile-remove', parse=True)
            selected = 'default'
            recovered = run('profile-recover', '--id', removed['id'], parse=True)
            if recovered['id'] != restored['id'] or snapshots(restored_prefix) != settled:
                raise RuntimeError('Recovered profile differs from the original.')
            state = json.loads((root / 'data/account-selection.json').read_text())
            if state['profiles'][recovered['id']] != 'offline':
                raise RuntimeError('Restored profile was not kept Offline.')
            # Destructive actions below only target this script's own fixture
            # identities. Keep unrelated fixtures and shared builds beside them.
            keeper = run('profile-create', '--name', 'Preserved fixture', parse=True)
            shared = root / 'data/games/shared-build.fixture'
            shared.parent.mkdir(parents=True, exist_ok=True)
            shared.write_bytes(b'shared build must survive profile deletion')
            selected = recovered['id']
            run('profile-delete', parse=True)
            if (root / 'data/profiles' / selected).exists() or (root / 'data/backups' / selected).exists():
                raise RuntimeError('Permanent deletion retained profile data or backups.')
            if not archive_path.is_file() or not shared.is_file() or not (root / 'data/profiles' / keeper['id']).is_dir():
                raise RuntimeError('Permanent deletion touched an unrelated fixture or exported archive.')
            selected = original['id']
            run('profile-remove', parse=True)
            run('profile-delete', '--removed', parse=True)
            if (root / 'data/removed-profiles' / selected).exists():
                raise RuntimeError('Permanent deletion retained an archived profile.')
            print(json.dumps({'runtime': args.runtime, 'minecraftDataFiles': len(expected),
                'archiveRestore': 'passed', 'setupAfterRestore': 'passed', 'repairDataPreservation': 'passed',
                'repairBackupCRC': 'passed', 'corruptRuntimeRepair': 'passed', 'removeRecover': 'passed',
                'permanentDelete': 'passed', 'archivedDelete': 'passed', 'sharedDataPreservation': 'passed',
                'restoredAccount': 'offline'}), flush=True)
        finally:
            stop(prefix)
            if restored_prefix is not None: stop(restored_prefix)


if __name__ == '__main__': main()
