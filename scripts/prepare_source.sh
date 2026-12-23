#!/usr/bin/env bash
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
if [[ -f "$SCRIPT_DIR/sources.lock.json" ]]; then
  ROOT="$SCRIPT_DIR"
elif [[ -f "$SCRIPT_DIR/../sources.lock.json" ]]; then
  ROOT="$(cd "$SCRIPT_DIR/.." && pwd)"
else
  echo "Error: Could not find sources.lock.json relative to $SCRIPT_DIR"
  exit 1
fi
cd "$ROOT"
echo "==> Repo root: $ROOT"

BUILD_INTEL=0
if [[ "${1:-}" == "--intel" ]]; then
  BUILD_INTEL=1
fi

export SSL_CERT_FILE="/etc/ssl/cert.pem"
export ROOT
export ARM64_APP="$ROOT/artifacts/Blockintosh.app"
export INTEL_APP="$ROOT/artifacts/Blockintosh Intel.app"
export BUILD_INTEL

ENGINE="$ROOT/artifacts/runtime/engines/blockintosh-wine-9.0-x86_64"
WINE_TOOLS="$ROOT/.build/wine-tools"
WINE_SRC_LINK="$ROOT/.build/winegdk-src"

echo "==> 1. Verifying Homebrew & Rust build dependencies..."
for pkg in bison flex mingw-w64 sqlite openssl@3 xz mpdecimal; do
  if brew list "$pkg" >/dev/null 2>&1; then
    echo "    [OK] Homebrew package: $pkg"
  else
    echo "    [INSTALLING] Homebrew package: $pkg"
    brew install "$pkg"
  fi
done

if command -v cargo >/dev/null 2>&1; then
  echo "    [OK] Rust toolchain: $(rustc --version)"
else
  echo "    [ERROR] Rust (cargo) is required for xodus-cli & unified-auth."
  exit 1
fi

echo "==> 2. Downloading & SHA-256 verifying all pinned bottles & archives..."
mkdir -p "$ROOT/artifacts"
python3 - <<'EOF'
import hashlib, json, os, subprocess
from pathlib import Path

root = Path(os.environ["ROOT"])
lock = json.loads((root / "sources.lock.json").read_text())
build_intel = os.environ.get("BUILD_INTEL") == "1"

def download_and_verify(url, dest, expected_sha=None):
    if dest.is_file():
        actual = hashlib.sha256(dest.read_bytes()).hexdigest()
        if not expected_sha or actual == expected_sha:
            print(f"    [OK] Verified cached archive: {dest.name}")
            return
        print(f"    [RE-DOWNLOADING] Checksum mismatch on {dest.name}")
        dest.unlink()

    dest.parent.mkdir(parents=True, exist_ok=True)
    print(f"\n--> Downloading {dest.name}:")
    cmd = ["curl", "-fL"]
    if "ghcr.io" in url:
        cmd += ["-H", "Authorization: Bearer QQ=="]
    cmd += [url, "-o", str(dest)]
    subprocess.run(cmd, check=True)

    if expected_sha:
        actual = hashlib.sha256(dest.read_bytes()).hexdigest()
        assert actual == expected_sha, f"Checksum mismatch for {dest.name}: {actual} != {expected_sha}"
        print(f"    [VERIFIED] SHA-256 matches for {dest.name}")

for rec in lock["launcher_native_libraries"]:
    download_and_verify(rec["url"], root / "artifacts" / rec["archive"], rec["sha256"])

# Download x86_64 Python installer if --intel flag is passed
if build_intel:
    x86_python = lock.get("launcher_python_x86_64")
    if x86_python:
        download_and_verify(x86_python["url"], root / "artifacts" / x86_python["archive"], x86_python["sha256"])

def scan(obj):
    if isinstance(obj, dict):
        url = obj.get("url", "")
        archive = obj.get("archive")
        sha = obj.get("sha256") or obj.get("archiveSHA256")
        if url and archive and isinstance(archive, str) and archive.endswith((".tar.gz", ".tar.xz", ".tgz", ".zip")):
            download_and_verify(url, root / "artifacts" / archive, sha)
        for v in obj.values():
            scan(v)
    elif isinstance(obj, list):
        for item in obj:
            scan(item)

scan(lock)
EOF

echo "==> 3. Preparing upstream sources & verifying MetalSharp runtime..."
python3 "$ROOT/scripts/prepare-sources.py"
python3 "$ROOT/scripts/install-metalsharp.py"
test -d "$ENGINE" && echo "    [OK] Base Wine engine verified: $ENGINE"

echo "==> 4. Preparing launcher Python, rewriting dylib paths, & verifying imports..."
python3 "$ROOT/scripts/prepare-launcher-auth.py"
python3 - <<'EOF'
import os, subprocess
from pathlib import Path

base = Path(os.environ["ROOT"]) / "artifacts/launcher-python-base"
replacements = {
    "@@HOMEBREW_PREFIX@@/opt/sqlite/lib/libsqlite3.dylib": "/opt/homebrew/opt/sqlite/lib/libsqlite3.0.dylib",
    "@@HOMEBREW_PREFIX@@/opt/openssl@3/lib/libssl.3.dylib": "/opt/homebrew/opt/openssl@3/lib/libssl.3.dylib",
    "@@HOMEBREW_PREFIX@@/opt/openssl@3/lib/libcrypto.3.dylib": "/opt/homebrew/opt/openssl@3/lib/libcrypto.3.dylib",
    "@@HOMEBREW_PREFIX@@/opt/xz/lib/liblzma.5.dylib": "/opt/homebrew/opt/xz/lib/liblzma.5.dylib",
    "@@HOMEBREW_PREFIX@@/opt/mpdecimal/lib/libmpdec.4.dylib": "/opt/homebrew/opt/mpdecimal/lib/libmpdec.4.dylib",
}

for path in base.rglob("*"):
    if path.is_file() and not path.is_symlink() and (path.suffix in (".so", ".dylib") or "Python" in path.name):
        out = subprocess.run(["otool", "-L", str(path)], capture_output=True, text=True)
        if out.returncode != 0:
            continue
        changed = False
        for old, new in replacements.items():
            if old in out.stdout:
                subprocess.run(["install_name_tool", "-change", old, new, str(path)], check=True)
                changed = True
        if changed:
            subprocess.run(["codesign", "--force", "--sign", "-", str(path)], check=True)
            print(f"    [PATCHED] Rewrote dylib paths in {path.name}")
EOF

"$ROOT/artifacts/launcher-python/bin/python3" -B -c \
  'import ssl, ctypes, sqlite3, decimal, lzma, cryptography, cffi, websocket, olefile; print("    [OK] Launcher Python native modules verified")'

echo "==> 5. Building & verifying Wine developer tools (widl, winebuild) & Windows headers..."
python3 "$ROOT/scripts/prepare-sources.py" --gdk-only
git -C "$ROOT/upstream/WineGDK" sparse-checkout disable
mkdir -p "$(dirname "$WINE_TOOLS")" "$ROOT/.build"
ln -sfn "$ROOT/upstream/WineGDK" "$WINE_SRC_LINK"

if [ ! -x "$WINE_TOOLS/tools/widl/widl" ] || [ ! -x "$WINE_TOOLS/tools/winebuild/winebuild" ] || [ ! -f "$WINE_TOOLS/include/propidl.h" ]; then
  rm -rf "$WINE_TOOLS" && mkdir -p "$WINE_TOOLS"
  (
    cd "$WINE_TOOLS"
    PATH="$(brew --prefix bison)/bin:$(brew --prefix flex)/bin:$PATH" \
      "$WINE_SRC_LINK/configure" CC="clang -arch x86_64" --build=x86_64-apple-darwin --enable-win64 --without-x --without-freetype
    PATH="$(brew --prefix bison)/bin:$(brew --prefix flex)/bin:$PATH" \
      make -j"$(sysctl -n hw.ncpu)" \
      YACC="$(brew --prefix bison)/bin/bison" \
      FLEX="$(brew --prefix flex)/bin/flex" \
      tools/widl/all tools/winebuild/all include/all
  )
fi

test -x "$WINE_TOOLS/tools/widl/widl" && test -x "$WINE_TOOLS/tools/winebuild/winebuild" && test -f "$WINE_TOOLS/include/propidl.h"
echo "    [OK] Wine tools (widl, winebuild) & generated headers verified"

mkdir -p "$ENGINE/bin" "$ENGINE/include/wine/windows"
cp "$WINE_TOOLS/tools/widl/widl" "$ENGINE/bin/widl"
cp "$WINE_TOOLS/tools/winebuild/winebuild" "$ENGINE/bin/winebuild"
cp -R "$WINE_TOOLS/include/"* "$ENGINE/include/wine/windows/"
rsync -a --ignore-existing "$ROOT/upstream/WineGDK/include/" "$ENGINE/include/wine/windows/"

echo "==> 6. Compiling & verifying native macOS Rust/C++/Metal/Auth components..."

if [[ ! -x "$ROOT/upstream/xodus/target/release/xodus-cli" ]]; then
  python3 -B "$ROOT/scripts/build-xodus.py"
else
  echo "    [OK] xodus-cli already built (skipping)"
fi
test -x "$ROOT/upstream/xodus/target/release/xodus-cli" && echo "    [OK] xodus-cli verified"

python3 -B "$ROOT/scripts/build-static-openssl.py"

if [[ ! -x "$ROOT/artifacts/unified-auth/blockintosh-core" ]]; then
  python3 -B "$ROOT/scripts/build-unified-auth.py" --stage-only
  python3 -B "$ROOT/scripts/build-unified-auth.py" --build-staged --ad-hoc
else
  echo "    [OK] unified-auth already built (skipping)"
fi

test -x "$ROOT/artifacts/unified-auth/blockintosh-core" && echo "    [OK] blockintosh-core verified"

if [[ ! -f "$ROOT/artifacts/libBlockintoshMetal.dylib" ]]; then
  python3 -B "$ROOT/scripts/build-metal-frame-pacing.py"
  python3 -B "$ROOT/scripts/build-metal-compatibility.py"
else
  echo "    [OK] libBlockintoshMetal.dylib already built (skipping)"
fi
test -f "$ROOT/artifacts/libBlockintoshMetal.dylib" && echo "    [OK] libBlockintoshMetal.dylib verified"

echo "==> 7. Compiling & verifying Windows PE DLLs (GDK, WinRT, GameInput, Threading, DLL Injector)..."
if [[ ! -f "$ROOT/artifacts/gdk-build/xgameruntime.dll" ]]; then
  python3 "$ROOT/scripts/build-gdk.py"
else
  echo "    [OK] GDK runtime already built (skipping)"
fi
test -f "$ROOT/artifacts/gdk-build/xgameruntime.dll" && echo "    [OK] xgameruntime.dll verified"

if [[ ! -f "$ROOT/artifacts/winrt-build/twinapi.appcore.dll" ]]; then
  python3 "$ROOT/scripts/build-winrt.py"
else
  echo "    [OK] WinRT DLLs already built (skipping)"
fi
test -f "$ROOT/artifacts/winrt-build/twinapi.appcore.dll" && echo "    [OK] WinRT DLLs verified"

python3 "$ROOT/scripts/build-gameinput.py"

# Download the pinned GDK-Proton archive required by the threading runtime.
THREADING_ARCHIVE="$ROOT/artifacts/runtimes/downloads/GDK-Proton10-32.tar.gz"
THREADING_ARCHIVE_URL="https://github.com/Weather-OS/GDK-Proton/releases/download/release10-32/GDK-Proton10-32.tar.gz"
if [[ ! -f "$THREADING_ARCHIVE" ]]; then
  echo "    [DOWNLOADING] GDK-Proton10-32.tar.gz..."
  mkdir -p "$(dirname "$THREADING_ARCHIVE")"
  curl -fL --retry 3 --retry-delay 2 "$THREADING_ARCHIVE_URL" -o "$THREADING_ARCHIVE.tmp"
  mv "$THREADING_ARCHIVE.tmp" "$THREADING_ARCHIVE"
else
  echo "    [OK] Cached GDK-Proton archive found: $THREADING_ARCHIVE"
fi

# prepare-threading.py performs the project's pinned size/checksum validation.
if [[ ! -f "$ROOT/artifacts/gdk-runtime/xgameruntime.dll.threading" ]]; then
  python3 "$ROOT/scripts/prepare-threading.py" --archive "$THREADING_ARCHIVE"
else
  echo "    [OK] xgameruntime.dll.threading already prepared (skipping)"
fi
test -f "$ROOT/artifacts/gdk-runtime/xgameruntime.dll.threading" && echo "    [OK] xgameruntime.dll.threading verified"

if [[ ! -f "$ROOT/artifacts/dll-injector/blockintosh-injector.exe" ]]; then
  python3 "$ROOT/scripts/build-dll-injector.py"
else
  echo "    [OK] DLL injector already built (skipping)"
fi
test -f "$ROOT/artifacts/dll-injector/blockintosh-injector.exe" && echo "    [OK] blockintosh-injector.exe & helper DLLs verified"

echo "==> 8. Staging & verifying UWP overlay & Java Edition WineMetalGL glue..."
if [[ ! -d "$ROOT/artifacts/uwp-build" ]]; then
  python3 "$ROOT/scripts/uwp_cache.py" install
else
  echo "    [OK] UWP cache already installed (skipping)"
fi
test -d "$ROOT/artifacts/uwp-build" && echo "    [OK] artifacts/uwp-build verified"

if [[ ! -f "$ROOT/artifacts/winemetalgl-java/winemetalgl-java.json" ]]; then
  python3 "$ROOT/scripts/build-winemetalgl-java.py"
else
  echo "    [OK] winemetalgl-java already built (skipping)"
fi
test -f "$ROOT/artifacts/winemetalgl-java/winemetalgl-java.json" && echo "    [OK] winemetalgl-java verified"

echo "==> 9. Cleaning temporary Wine build tools from engine directory..."
rm -rf "$ENGINE/include" "$ENGINE/bin/widl" "$ENGINE/bin/winebuild"

echo "==> 10. Building & exporting Blockintosh.app to $ARM64_APP..."
if [[ ! -d "$ARM64_APP" ]]; then
  python3 "$ROOT/scripts/build-native-app.py" --output "$ARM64_APP" --development
else
  echo "    [OK] $ARM64_APP already exported (skipping)"
fi
test -d "$ARM64_APP" && echo "    [OK] Exported: $ARM64_APP"

if [[ "$BUILD_INTEL" -eq 1 ]]; then
  echo "==> 11. Building, patching (_pipe2), & exporting Blockintosh Intel.app to $INTEL_APP..."
  if command -v rustup >/dev/null 2>&1; then
    rustup target add x86_64-apple-darwin || true
    if [[ -d "$ROOT/artifacts/release-066/toolchain/rustup" ]]; then
      RUSTUP_HOME="$ROOT/artifacts/release-066/toolchain/rustup" CARGO_HOME="$ROOT/artifacts/release-066/toolchain/cargo" \
        rustup target add x86_64-apple-darwin || true
    fi
  fi
  if [[ ! -d "$INTEL_APP" ]]; then
    if python3 -c "import install_metalsharp as im; exit(0 if im.ready('intel') else 1)" 2>/dev/null; then
      echo "    [OK] Blockintosh Wine Intel already installed (skipping)"
    else
      python3 "$ROOT/scripts/install-metalsharp.py" --arch intel
    fi

    if [[ -d "$ROOT/artifacts/launcher-python-x86_64" ]]; then
      echo "    [OK] x86_64 launcher Python already prepared (skipping)"
    else
      python3 "$ROOT/scripts/prepare-launcher-auth.py" --architecture x86_64
    fi

    python3 "$ROOT/scripts/build-static-openssl.py" --architecture x86_64

    if [[ -x "$ROOT/artifacts/unified-auth-x86_64/blockintosh-core" ]]; then
      echo "    [OK] Unified sign-in for x86_64 already built (skipping)"
    else
      SYS_CARGO="$HOME/.cargo/bin/cargo"
      if [[ ! -x "$SYS_CARGO" ]]; then
        SYS_CARGO="$(which cargo)"
      fi
      if [[ -d "$ROOT/artifacts/unified-auth-x86_64/source" ]]; then
        python3 "$ROOT/scripts/build-unified-auth.py" --cargo "$SYS_CARGO" --ad-hoc --architecture x86_64 --build-staged
      else
        python3 "$ROOT/scripts/build-unified-auth.py" --cargo "$SYS_CARGO" --ad-hoc --architecture x86_64
      fi
    fi

    python3 "$ROOT/scripts/build-intel-app.py" --output "$INTEL_APP" --base-app "$ARM64_APP"
  else
    echo "    [OK] $INTEL_APP already exported (skipping)"
  fi

  python3 - <<'EOF'
import os, re, subprocess
from pathlib import Path

intel_app = Path(os.environ["INTEL_APP"])
candidates = list(intel_app.rglob("Blockintosh Wine Intel.app/Contents/lib/wine/x86_64-unix/ntdll.so"))
if not candidates:
    raise SystemExit("Warning: Intel ntdll.so not found inside Blockintosh Intel.app to patch _pipe2.")

for ntdll in candidates:
    dis = subprocess.check_output(["otool", "-tV", str(ntdll)], text=True)
    match = re.search(
        r"^_server_pipe:\n(?:.*\n){1,10}?([0-9a-f]+)\s+(jne|jmp)\s+0x([0-9a-f]+)\n"
        r"(?:.*\n){1,12}?[0-9a-f]+\s+callq\s+0x[0-9a-f]+\s+## symbol stub for: _pipe2",
        dis, re.M)
    if not match:
        raise SystemExit(f"Could not identify server_pipe _pipe2 branch in {ntdll}")
    branch = int(match.group(1), 16)
    if match.group(2) == "jmp":
        print("    [OK] _pipe2 already bypassed in:", ntdll)
        continue
    data = bytearray(ntdll.read_bytes())
    if data[branch] != 0x75:
        raise SystemExit(f"Unexpected branch opcode at {branch:#x}: {data[branch]:#x}")
    data[branch] = 0xeb
    ntdll.write_bytes(data)
    subprocess.run(["codesign", "--force", "--sign", "-", str(ntdll)], check=True)
    print("    [PATCHED] _pipe2 -> pipe() fallback in:", ntdll)
subprocess.run(["codesign", "--force", "--deep", "--sign", "-", str(intel_app)], check=True)
print("    [SIGNED] Exported & re-signed:", intel_app)
EOF
fi
echo "==> Done! App bundle(s) exported to:"
echo "    - $ARM64_APP"
if [[ "$BUILD_INTEL" -eq 1 ]]; then
echo "    - $INTEL_APP"
fi
