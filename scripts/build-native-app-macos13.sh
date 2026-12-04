#!/bin/bash
# Build the Blockintosh launcher (BedrockOnMacOS native/) for macOS 13 on an Intel Mac with only Command Line
# Tools (Swift 5.8, macOS 13 SDK). Mirrors scripts/build-native-app.py --development: the app runs the Python
# backend from the source checkout named in Resources/Workspace.plist. No Xcode, so no compiled .icon artwork.
set -euo pipefail
REPO="$(cd "$(dirname "$0")/.." && pwd)"
WB="${WB:-$HOME/wine-build}"
SPARKLE="${SPARKLE:-$WB/sparkle}"         # holds Sparkle.framework; downloaded below if missing
APP="${APP:-$REPO/artifacts/BedrockOnMacOS.app}"   # the backend finds BedrockCredentials here
SRC="$REPO/native/BedrockOnMacOS/Sources"
TARGET=x86_64-apple-macos13.0
OBJ="$WB/launcher-build"; mkdir -p "$OBJ"

if [ ! -d "$SPARKLE/Sparkle.framework" ]; then  # the version Package.swift pins
  mkdir -p "$SPARKLE"
  curl -fL https://github.com/sparkle-project/Sparkle/releases/download/2.9.6/Sparkle-2.9.6.tar.xz | tar xJ -C "$SPARKLE"
fi

swiftc_app() { # name, sources...
  local name=$1; shift
  /usr/bin/swiftc -O -target $TARGET -swift-version 5 -module-name "$name" -F "$SPARKLE" "$@" -o "$OBJ/$name"
}
swiftc_app BedrockOnMacOS $(find "$SRC/BedrockOnMacOS" -name '*.swift') \
  -framework Sparkle -Xlinker -rpath -Xlinker @executable_path/../Frameworks
swiftc_app BedrockCredentials $(find "$SRC/BedrockCredentials" -name '*.swift')
/usr/bin/swiftc -O -target x86_64-apple-macos11.0 -swift-version 5 \
  "$SRC/BlockintoshFilePicker/main.swift" -o "$OBJ/BlockintoshFilePicker"

rm -rf "$APP"; C="$APP/Contents"
mkdir -p "$C/MacOS" "$C/Resources" "$C/Frameworks"
cp "$OBJ/BedrockOnMacOS" "$OBJ/BedrockCredentials" "$C/MacOS/"
cp -R "$SPARKLE/Sparkle.framework" "$C/Frameworks/"
for f in "$SRC/BedrockOnMacOS/Resources/"*; do [ -f "$f" ] && cp "$f" "$C/Resources/"; done
cp "$REPO/news/launcher.json" "$C/Resources/launcher-news.json"

# App icon from the launcher's PNG artwork (Xcode's actool is needed for the .icon format)
ICONSET="$OBJ/BedrockOnMacOS.iconset"; rm -rf "$ICONSET"; mkdir -p "$ICONSET"
for s in 16 32 128 256 512; do
  sips -z $s $s "$SRC/BedrockOnMacOS/Resources/app-logo.png" --out "$ICONSET/icon_${s}x${s}.png" >/dev/null
  sips -z $((s*2)) $((s*2)) "$SRC/BedrockOnMacOS/Resources/app-logo.png" --out "$ICONSET/icon_${s}x${s}@2x.png" >/dev/null
done
iconutil -c icns "$ICONSET" -o "$C/Resources/BedrockOnMacOS.icns"

/usr/bin/python3 - "$REPO" "$C" <<'EOF'
import json, plistlib, sys
from pathlib import Path
repo, contents = Path(sys.argv[1]), Path(sys.argv[2])
release = json.loads((repo / 'release.json').read_text())
info = {'CFBundleIdentifier': 'dev.bedrockonmacos.launcher.intel', 'CFBundleName': 'Blockintosh Intel',
        'CFBundleDisplayName': 'Blockintosh Intel', 'CFBundleExecutable': 'BedrockOnMacOS',
        'CFBundlePackageType': 'APPL', 'CFBundleIconFile': 'BedrockOnMacOS.icns',
        'CFBundleShortVersionString': release['version'], 'CFBundleVersion': release['build'],
        'BlockintoshReleaseChannel': 'development', 'LSMinimumSystemVersion': '13.0',
        'NSHighResolutionCapable': True}
(contents / 'Info.plist').write_bytes(plistlib.dumps(info))
(contents / 'Resources/Workspace.plist').write_bytes(plistlib.dumps({'Path': str(repo)}))
EOF

# File picker helper where the backend looks for it
P="$REPO/artifacts/BlockintoshFilePicker.app/Contents"; mkdir -p "$P/MacOS"
cp "$OBJ/BlockintoshFilePicker" "$P/MacOS/"
/usr/bin/codesign --force --sign - "$REPO/artifacts/BlockintoshFilePicker.app"
/usr/bin/codesign --force --sign - "$C/MacOS/BedrockCredentials"
/usr/bin/codesign --force --deep --sign - "$APP"
echo "Built: $APP"
