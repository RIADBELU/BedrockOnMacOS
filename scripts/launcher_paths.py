"""Keep shipped code/runtime read-only and player data outside the app bundle."""
from pathlib import Path
import os
import json

ROOT = Path(__file__).resolve().parents[1]
PACKAGED = (ROOT / 'bundle.json').is_file() or (ROOT.name == 'backend' and ROOT.parent.name == 'Resources')
if PACKAGED and not (ROOT / 'bundle.json').is_file():
    raise RuntimeError('The bundled runtime manifest is missing. Reinstall Blockintosh.')
_MANIFEST = json.loads((ROOT / 'bundle.json').read_text()) if PACKAGED else {}
BUNDLE_ARCHITECTURE = _MANIFEST.get('architecture')
PACKAGED_UNIFIED_AUTH = _MANIFEST.get('unifiedAuth') is True
# Production apps (0.7.0+) use unified sign-in with the player's normal data
# folder. Only the isolated test candidate and source checkouts that opt in
# with BOM_UNIFIED_AUTH=1 keep their accounts and games apart, unless the
# Development app asks for the normal folder as production uses it
# (BOM_UNIFIED_AUTH_DATA=shared). A packaged app's folder comes from its
# manifest alone: the launcher exports BOM_UNIFIED_AUTH to its backend, which
# must not move a production install's data.
_ISOLATED = (_MANIFEST.get('unifiedAuthTest') is True if PACKAGED
             else os.environ.get('BOM_UNIFIED_AUTH') == '1' and os.environ.get('BOM_UNIFIED_AUTH_DATA') != 'shared')
_data_name = 'Blockintosh-UnifiedAuth-Test' if _ISOLATED else 'BedrockOnMacOS'
DATA = Path(os.environ.get('BOM_DATA_DIR', Path.home() / 'Library/Application Support' / _data_name)).expanduser().resolve()
# An explicit data location isolates development launches too. Keep their
# compiled runtime in the checkout, but put downloads and prefixes together.
USER_STORAGE = PACKAGED or 'BOM_DATA_DIR' in os.environ
ARTIFACTS = DATA if USER_STORAGE else ROOT / 'artifacts'
RUNTIME_ROOT = ROOT / 'runtime' if PACKAGED else ROOT / 'artifacts/runtime'
DIAGNOSTIC = (json.loads((ROOT / 'bundle.json').read_text()).get('diagnosticBuild', False)
              if PACKAGED else os.environ.get('BOM_BUILD_FLAVOR') == 'diagnostic')
ENGINE_VERSION = 'mcsoda-2e65fdd4d801-freeze3' if DIAGNOSTIC else 'blockintosh-wine-6.0-x86_64'
ENGINE_LOCK = 'mcsoda_diagnostic' if DIAGNOSTIC else 'mcsoda_community'

# Storage/CLI IDs. LEGACY_ENGINE is the former name of ENGINE; it is still
# accepted so existing shortcuts, archives and prefixes keep working, and
# launcher_profiles renames the prefix folder on first use.
ENGINE = 'mcsoda-x64'
LEGACY_ENGINE = 'gamehub-x64'
ENGINE_IDS = {'gamehub-fex': '10000074', 'gamehub-10': '10000033'}


def canonical_engine(engine):
    return ENGINE if engine == LEGACY_ENGINE else engine


def engine_root(engine):
    if engine == 'metalsharp-fex':
        from launcher_metalsharp import installed_root
        return installed_root()
    if canonical_engine(engine) == ENGINE:
        import launcher_intel
        if launcher_intel.active():
            return launcher_intel.wine().parent.parent  # Intel Wine + DXVK replaces the Rosetta engine
        return RUNTIME_ROOT / 'wine' if PACKAGED else RUNTIME_ROOT / 'engines' / ENGINE_VERSION
    return RUNTIME_ROOT / 'containers/wine_installations' / ENGINE_IDS[engine]


def default_prefix(engine):
    if USER_STORAGE:
        return DATA / 'default/prefixes' / engine
    # Development keeps one probe prefix per engine; the renamed x64 engine
    # reuses the existing folder, so only packaged data needs migrating.
    names = {ENGINE: 'minecraft-probe-prefix', LEGACY_ENGINE: 'minecraft-probe-prefix',
             'metalsharp-fex': 'minecraft-metalsharp-probe-prefix',
             'gamehub-fex': 'minecraft-fex-probe-prefix', 'gamehub-10': 'minecraft-10-probe-prefix'}
    return ARTIFACTS / names[engine]
