#!/usr/bin/env python3
"""Build the isolated Blockintosh auth vault and Store engine fork."""
import argparse
import hashlib
import json
import os
import platform
from pathlib import Path
import shutil
import shlex
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]
OUTPUT_ROOT = ROOT / 'artifacts/unified-auth'
OUTPUT = OUTPUT_ROOT
OVERLAY = ROOT / 'native/BlockintoshCore'
# Same floor as the launcher (release.json), so unified sign-in reaches every supported Mac.
MINIMUM_MACOS = json.loads((ROOT / 'release.json').read_text())['minimumMacOS']
PRODUCTS = ('BlockintoshAuth', 'blockintosh-engine', 'blockintosh-core')


def run(command, **kwargs):
    return subprocess.run(list(map(str, command)), check=True, **kwargs)


def replace_once(text, before, after):
    if text.count(before) != 1:
        raise RuntimeError('The pinned Store engine source changed; review the overlay before building.')
    return text.replace(before, after, 1)


def stage():
    lock = json.loads((ROOT / 'sources.lock.json').read_text())
    upstream = ROOT / 'upstream/xodus'
    source = OUTPUT / 'source'
    if source.exists():
        raise RuntimeError('Source staging already exists. Choose --build-staged or move artifacts/unified-auth/source aside.')
    source.mkdir(parents=True)
    try:
        archive = run(['git', '-C', upstream, 'archive', lock['xodus']['commit']], capture_output=True).stdout
        run(['tar', '-xf', '-', '-C', source], input=archive)
        env = dict(os.environ, GIT_CEILING_DIRECTORIES=str(OUTPUT.resolve()))
        env.pop('GIT_DIR', None); env.pop('GIT_WORK_TREE', None)
        patches = []
        for name, digest in lock['xodus_patches'].items():
            patches.append((ROOT / 'upstream/BedrockOnLinux/third_party/xodus/patches' / name, digest))
        for path in sorted((ROOT / 'patches/xodus').glob('*.patch')):
            patches.append((path, lock['local_xodus_patches'][path.name]))
        patches.extend((path, None) for path in sorted((OVERLAY / 'patches').glob('*.patch')))
        manifest = {'upstream': lock['xodus'], 'patches': {}, 'overlay': {}}
        for path, expected in patches:
            digest = hashlib.sha256(path.read_bytes()).hexdigest()
            if expected is not None and digest != expected:
                raise RuntimeError('Source patch checksum mismatch: ' + path.name)
            run(['git', '-C', source, 'apply', '--check', path], env=env, capture_output=True)
            run(['git', '-C', source, 'apply', path], env=env, capture_output=True)
            manifest['patches'][str(path.relative_to(ROOT))] = digest
        cli = source / 'crates/xodus-cli'
        shutil.copy2(OVERLAY / 'snapshot.rs', cli / 'src/snapshot.rs')
        shutil.copy2(OVERLAY / 'passkey.rs', cli / 'src/passkey.rs')
        shutil.copy2(OVERLAY / 'passkey.js', cli / 'src/passkey.js')
        # Windows-title Xbox tokens (Minecraft for Windows), minted from the Store sign-in.
        shutil.copy2(OVERLAY / 'xbox_title.rs', cli / 'src/commands/xbox_title.rs')
        # Store licence tokens for a running game (XStoreQueryLicenseTokenAsync, patches/gdk/0013).
        shutil.copy2(OVERLAY / 'license_token.rs', cli / 'src/commands/license_token.rs')
        commands = cli / 'src/commands.rs'
        commands.write_text(replace_once(commands.read_text(), 'pub mod xbox_identity;',
                                         'pub mod xbox_identity;\npub mod xbox_title;\npub mod license_token;'))
        # The passkey bridge adds dependencies; this lock pins all of them.
        shutil.copy2(OVERLAY / 'Cargo.lock', source / 'Cargo.lock')
        main = (cli / 'src/main.rs').read_text()
        main = replace_once(main, 'mod xbox_link;', 'mod xbox_link;\nmod snapshot;\nmod passkey;')
        main = replace_once(main, '    Login {', '    Capabilities,\n    Login {')
        main = replace_once(main, '    XboxIdentity,\n', '''    XboxIdentity,
    #[command(about = "Windows-title Xbox tokens for the Blockintosh broker (private output)")]
    XboxTitle {
        #[arg(long = "relying-party", required = true)]
        relying_parties: Vec<String>,
    },
    #[command(about = "A Microsoft Store licence token for a running game, for the Blockintosh broker (private output)")]
    LicenseToken {
        #[arg(long)]
        parent: String,
        #[arg(long = "product", required = true)]
        products: Vec<String>,
        #[arg(long, default_value = "")]
        custom: String,
    },
''')
        main = replace_once(main, '        SubCommand::XboxIdentity => commands::xbox_identity::run(&client, &tokens).await,',
                            '''        SubCommand::XboxIdentity => commands::xbox_identity::run(&client, &tokens).await,
        SubCommand::XboxTitle { relying_parties } => {
            commands::xbox_title::run(&client, &tokens, relying_parties).await
        }
        SubCommand::LicenseToken { parent, products, custom } => {
            commands::license_token::run(&client, &tokens, parent, products, custom).await
        }''')
        main = replace_once(main, '    let args = CliArgs::parse();', '''    let args = CliArgs::parse();
    if matches!(args.command, SubCommand::Capabilities) {
        println!("{}", serde_json::json!({"protocol": 1, "credentialTransport": "private-snapshot-v1", "sharedSession": true}));
        return ExitCode::SUCCESS;
    }''')
        main = replace_once(main, '''    xodus::secrets::init_secrets().expect("Unable to initialize credentials");
    let tokens = TokenManager::with_keychain_and_memory();''', '''    let backend = match snapshot::SnapshotBackend::inherited() {
        Ok(value) => std::sync::Arc::new(value),
        Err(_) => { eprintln!("Blockintosh private credential transport is unavailable"); return ExitCode::FAILURE; }
    };
    let tokens = TokenManager::new(backend.clone(), std::sync::Arc::new(xodus::tokens::backend::MemoryBackend::default()));''')
        main = replace_once(main, '        SubCommand::VerifyInstall { .. } => unreachable!(),',
                            '        SubCommand::Capabilities | SubCommand::VerifyInstall { .. } => unreachable!(),')
        main = replace_once(main, '    xodus::secrets::destroy_secrets();', '''    if backend.publish().is_err() {
        eprintln!("Blockintosh could not return the credential snapshot");
        return ExitCode::FAILURE;
    }''')
        (cli / 'src/main.rs').write_text(main)
        (cli / 'Cargo.toml').write_text(replace_once((cli / 'Cargo.toml').read_text(),
                                                   'default-run = "xodus-cli"', 'default-run = "blockintosh-engine"'))
        (cli / 'Cargo.toml').write_text(replace_once((cli / 'Cargo.toml').read_text(), 'nix = "0.31.3"\n', '''nix = "0.31.3"
serde = { version = "1", features = ["derive"] }
webauthn-authenticator-rs = { version = "=0.6.2", features = ["usb", "cable"] }
qrcode = { version = "0.14", default-features = false, features = ["svg"] }
sha2 = "0.10.9"
'''))
        with (cli / 'Cargo.toml').open('a') as stream:
            stream.write('\n[[bin]]\nname = "blockintosh-engine"\npath = "src/main.rs"\n')
        webview = cli / 'src/webview.rs'
        webview.write_text(webview.read_text().replace('Xodus login', 'Microsoft sign-in'))
        view = webview.read_text()
        view = replace_once(view, '    Redirect(SessionId, String),\n}', '    Redirect(SessionId, String),\n    Passkey(SessionId, String),\n}')
        view = replace_once(view, '            Event::UserEvent(CustomEvent::IpcCallback(session_id, data)) => {', """            Event::UserEvent(CustomEvent::Passkey(session_id, script)) => {
                // Results go only to the passkey page the request came from.
                if state.active_session == Some(session_id)
                    && let Some(webview) = state.active_webview.as_ref()
                    && webview.url().is_ok_and(|url| crate::passkey::trusted_origin(&url))
                {
                    let _ = webview.evaluate_script(&script);
                }
            }
            Event::UserEvent(CustomEvent::IpcCallback(session_id, data)) => {""")
        view = replace_once(view, '    let proxy_load = proxy.clone();\n', '    let proxy_load = proxy.clone();\n    let proxy_passkey = proxy.clone();\n')
        view = replace_once(view, '            .with_initialization_script("window.external = {notify: window.ipc.postMessage }")\n',
            '            .with_initialization_script("window.external = {notify: window.ipc.postMessage }")\n'
            '            .with_initialization_script(crate::passkey::SCRIPT)\n')
        view = replace_once(view, '            .with_ipc_handler(move |request| {\n                let body = request.body();\n', """            .with_ipc_handler(move |request| {
                let body = request.body();
                if crate::passkey::is_message(body) {
                    // wry reports the sending frame's URL from WebKit, not the page.
                    let proxy = std::sync::Mutex::new(proxy_passkey.clone());
                    crate::passkey::handle(&request.uri().to_string(), body, std::sync::Arc::new(move |script| {
                        proxy.lock().unwrap().send_event(CustomEvent::Passkey(session_id, script)).ok();
                    }));
                    return;
                }
""")
        view = replace_once(view, 'fn remove_session<T: SessionHandler>(state: &mut RuntimeState<T>, session_id: SessionId) {\n    if state.active_session == Some(session_id) {\n',
            'fn remove_session<T: SessionHandler>(state: &mut RuntimeState<T>, session_id: SessionId) {\n    if state.active_session == Some(session_id) {\n        crate::passkey::cancel_all();\n')
        webview.write_text(view)
        # Microsoft can finish a hosted sign-in without a DA token (for example a
        # rejected passkey). End the attempt cleanly instead of exchanging a
        # blank token and panicking, which hid the cause behind a generic error.
        login = cli / 'src/commands/login.rs'
        login.write_text(replace_once(login.read_text(), """    ) -> Result<webview::HandlerControl<Self::Output>, Box<dyn std::error::Error>> {
        let exchanged = self.exchange_user_token(data.clone())?;
""", """    ) -> Result<webview::HandlerControl<Self::Output>, Box<dyn std::error::Error>> {
        if data.da_token.is_empty() {
            eprintln!("Microsoft finished the sign-in without a device-auth token");
            runtime.close_session(session_id);
            return Ok(webview::HandlerControl::Complete(None));
        }
        let exchanged = self.exchange_user_token(data.clone())?;
"""))
        # A callback URL must not contain credentials, even with the right host.
        link = cli / 'src/xbox_link.rs'
        link.write_text(replace_once(link.read_text(), '    if parsed.scheme() != "https"',
                                    '    if !parsed.username().is_empty() || parsed.password().is_some()\n        || parsed.scheme() != "https"'))
        for path in [OVERLAY / 'snapshot.rs', OVERLAY / 'passkey.rs', OVERLAY / 'passkey.js', OVERLAY / 'xbox_title.rs',
                     OVERLAY / 'license_token.rs', OVERLAY / 'Cargo.lock', Path(__file__)]:
            manifest['overlay'][str(path.relative_to(ROOT))] = hashlib.sha256(path.read_bytes()).hexdigest()
        (source / 'blockintosh-source.json').write_text(json.dumps(manifest, indent=2) + '\n')
        return source
    except BaseException:
        shutil.rmtree(source)
        raise


def require_system_links(binary):
    """Players' Macs have only the system's libraries: OpenSSL (via eappx) must be linked in statically.

    A dynamic Homebrew or toolchain library would load on the build Mac and fail everywhere else."""
    output = subprocess.run(['otool', '-L', str(binary)], capture_output=True, text=True, check=True).stdout
    foreign = [line.split(' (')[0].strip() for line in output.splitlines()[1:]
               if line.strip() and not line.strip().startswith(('/System/Library/', '/usr/lib/'))]
    if foreign:
        raise SystemExit('blockintosh-engine links libraries players do not have: ' + ', '.join(foreign) +
                         '. Build with OPENSSL_STATIC=1 and OPENSSL_DIR set to an OpenSSL built for macOS ' + MINIMUM_MACOS + '.')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--architecture', choices=('arm64', 'x86_64'),
                        default='arm64' if platform.machine().lower() in ('arm64', 'aarch64') else 'x86_64')
    parser.add_argument('--stage-only', action='store_true')
    parser.add_argument('--build-staged', action='store_true')
    signing = parser.add_mutually_exclusive_group()
    signing.add_argument('--identity', default=os.environ.get('BOM_AUTH_SIGNING_IDENTITY'))
    signing.add_argument('--ad-hoc', action='store_true', help='Local testing only; does not establish update continuity')
    local_cargo = ROOT / 'artifacts/release-066/toolchain/cargo/bin/cargo'
    parser.add_argument('--cargo', default=shutil.which('cargo') or (str(local_cargo) if local_cargo.is_file() else None))
    parser.add_argument('--test', action='store_true')
    args = parser.parse_args()
    global OUTPUT
    OUTPUT = OUTPUT_ROOT if args.architecture == 'arm64' else OUTPUT_ROOT.with_name('unified-auth-x86_64')
    OUTPUT.mkdir(parents=True, exist_ok=True)
    source = OUTPUT / 'source' if args.build_staged else stage()
    if args.stage_only:
        print('Staged internal Store engine source: ' + str(source))
        return
    if not args.identity and not args.ad_hoc:
        parser.error('Provide --identity for the credential owner, or --ad-hoc for a local experiment.')
    if not args.cargo:
        parser.error('Rust/Cargo is required to build the internal Store engine.')
    target = args.architecture + '-apple-darwin'
    run(['xcrun', 'swiftc', '-module-cache-path', OUTPUT / 'module-cache',
         '-target', args.architecture + '-apple-macos' + MINIMUM_MACOS,
         ROOT / 'native/BlockintoshAuth/main.swift', '-o', OUTPUT / 'BlockintoshAuth'])
    run(['/usr/bin/codesign', '--force', '--sign', '-' if args.ad_hoc else args.identity,
         '--identifier', 'dev.blockintosh.auth', OUTPUT / 'BlockintoshAuth'])
    command = [args.cargo, 'test' if args.test else 'build', '--locked', '--manifest-path', source / 'Cargo.toml',
               '-p', 'xodus-cli', '--bin', 'blockintosh-engine', '--target', target]
    if not args.test: command.append('--release')
    env = dict(os.environ)
    env['MACOSX_DEPLOYMENT_TARGET'] = MINIMUM_MACOS
    target_dir = OUTPUT / 'target'
    env['CARGO_TARGET_DIR'] = str(target_dir)
    toolchain = ROOT / 'artifacts/release-066/toolchain'
    # Reuse this repository's isolated tools when present, without changing the
    # user's shell, Homebrew installation or signing identities.
    if Path(args.cargo) == local_cargo:
        env.setdefault('CARGO_HOME', str(toolchain / 'cargo'))
        env.setdefault('RUSTUP_HOME', str(toolchain / 'rustup'))
    # The release toolchain's protoc, else one kept beside the build (artifacts/unified-auth/toolchain).
    for protoc in (toolchain / 'protoc/bin/protoc', OUTPUT / 'toolchain/protoc/bin/protoc'):
        if protoc.is_file():
            env.setdefault('PROTOC', str(protoc))
            break
    # A static OpenSSL for minimumMacOS (scripts/build-static-openssl.py), else the release toolchain's.
    static = json.loads((ROOT / 'sources.lock.json').read_text()).get('openssl_static', {}).get('version')
    static_root = ROOT / 'artifacts/openssl-static' / static if static else None
    candidates = ([static_root] if args.architecture == 'arm64' else
                  [static_root / 'x86_64'] if static_root else [])
    if args.architecture == 'arm64':
        candidates.append(toolchain / 'openssl/openssl@3/3.6.2')
    selected_openssl = None
    for openssl in candidates:
        if openssl and (openssl / 'lib/libcrypto.a').is_file():
            archs = subprocess.run(['/usr/bin/lipo', '-archs', str(openssl / 'lib/libcrypto.a')],
                                  capture_output=True, text=True)
            if archs.returncode == 0 and args.architecture in archs.stdout.split():
                selected_openssl = openssl
                break
    if selected_openssl:
        env.setdefault('OPENSSL_DIR', str(selected_openssl))
        env.setdefault('OPENSSL_STATIC', '1')
    else:
        raise SystemExit('Build static OpenSSL for ' + args.architecture +
                         ' first with scripts/build-static-openssl.py --architecture ' + args.architecture + '.')
    cmake = toolchain / 'cmake/cmake-4.1.2-macos-universal/CMake.app/Contents/bin'
    env['PATH'] = os.pathsep.join([str(Path(args.cargo).parent), str(cmake), env.get('PATH', '')])
    run(command, env=env)
    if args.test: return
    engine_binary = target_dir / target / 'release/blockintosh-engine'
    shutil.copy2(engine_binary, OUTPUT / 'blockintosh-engine')
    require_system_links(OUTPUT / 'blockintosh-engine')
    run(['/usr/bin/codesign', '--force', '--sign', '-', OUTPUT / 'blockintosh-engine'])
    wrapper = OUTPUT / 'blockintosh-core'
    wrapper.write_text('#!/bin/sh\nset -eu\n' +
        'core_root="$(CDPATH= cd -- "$(dirname -- "$0")/../.." && pwd)"\n' +
        'core_python="$core_root/python/Python.framework/Versions/Current/bin/python3"\n' +
        'if [ ! -x "$core_python" ]; then core_python=' + shlex.quote(sys.executable) + '; fi\n' +
        'exec "$core_python" -B "$core_root/scripts/launcher_auth.py" "$@"\n')
    wrapper.chmod(0o755)
    # Production packaging (build-beta-app.py) accepts these binaries only when
    # this record matches them and the staged source still matches the overlay.
    record = {'minimumMacOS': MINIMUM_MACOS, 'architecture': args.architecture, 'adHoc': bool(args.ad_hoc),
              'sourceManifestSHA256': hashlib.sha256((source / 'blockintosh-source.json').read_bytes()).hexdigest(),
              'products': {name: hashlib.sha256((OUTPUT / name).read_bytes()).hexdigest() for name in PRODUCTS}}
    (OUTPUT / 'unified-auth-build.json').write_text(json.dumps(record, indent=2) + '\n')
    print('Experimental core built. Run with BOM_UNIFIED_AUTH=1; live account validation is still required.')


if __name__ == '__main__':
    main()
