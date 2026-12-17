#!/bin/bash
set -euo pipefail
cd "$(dirname "$0")/.."
[[ "$(uname -s)" == "Darwin" ]]
arch="$(uname -m)"
case "$arch" in
    x86_64) label=Intel ;;
    arm64) label=AppleSilicon ;;
    *) echo "Unsupported CPU $arch" >&2; exit 1 ;;
esac
[[ "$arch" == "$(python -c 'import platform; print(platform.machine())')" ]]
export MACOSX_DEPLOYMENT_TARGET=13.0
export PYTORCH_ENABLE_MPS_FALLBACK=0
version="${XYNC_VERSION:-1.0.4}"
python - "$version" <<'PY'
import re, sys
v = sys.argv[1]
if not re.fullmatch(r'(?:0|[1-9][0-9]{0,4})(?:\.(?:0|[1-9][0-9]{0,4})){2}', v) or max(map(int, v.split('.'))) > 65534:
    raise SystemExit("Expected XYNC_VERSION like 1.0.4")
PY
# Use the same deployment target for both native builds.
if [[ -d /Applications/Xcode_16.4.app ]]; then
    export DEVELOPER_DIR=/Applications/Xcode_16.4.app/Contents/Developer
fi
xcodebuild -version
python -m unittest discover -v -s mac -t .
mkdir -p .install
work="$(mktemp -d "$PWD/.install/mac-XXXXXXXX")"
app="$work/volume/Xync Upscale.app"
resources="$app/Contents/Resources"
mkdir -p "$resources" "$app/Contents/MacOS" dist/mac
cp mac/Info.plist "$app/Contents/"
plutil -replace CFBundleShortVersionString -string "$version" "$app/Contents/Info.plist"
plutil -replace CFBundleVersion -string "$version" "$app/Contents/Info.plist"
cp release/update-key.der "$resources/update-key.der"
plutil -insert XyncArchitecture -string "$arch" "$app/Contents/Info.plist"
plutil -lint "$app/Contents/Info.plist"
python mac/icon.py "$resources/Xync.icns"
echo "::group::Build the Mac host for $arch"
xcrun swiftc -parse-as-library -swift-version 5 -O -target "${arch}-apple-macos13.0" -framework Cocoa -framework WebKit -framework Security mac/Updater.swift mac/Host.swift -o "$app/Contents/MacOS/Xync"
cp mac/Kandinsky-LICENSE.txt "$resources/"
echo "::endgroup::"
echo "::group::Bundle Kandinsky runtime"
python -m PyInstaller --clean --noconfirm --onedir --name XyncEngine \
    --target-architecture "$arch" --paths . --workpath "$work/build" \
    --specpath "$work" --distpath "$work/python" \
    --add-data "$PWD/web:./web" --add-data "$PWD/mac/mac.css:./mac" \
    --add-data "$PWD/mac/mac.js:./mac" --hidden-import mac.ui \
    --add-data "$PWD/models.json:." --collect-submodules aiohttp --hidden-import deblur \
    --exclude-module tkinter --exclude-module pytest --exclude-module matplotlib -y mac/launch.py
engine="$resources/Engine"
mv "$work/python/XyncEngine" "$engine"
python mac/notices.py "$resources/Notices.txt"
codesign --force --sign - --timestamp=none "$engine/XyncEngine"
codesign --force --sign - --timestamp=none "$app"
codesign --verify --deep --strict --verbose=2 "$app"
for exe in "$app/Contents/MacOS/Xync" "$engine/XyncEngine"; do
    lipo "$exe" -verify_arch "$arch"
done
"$engine/XyncEngine" --check-runtime
echo "::endgroup::"

echo "::group::Build and test Mac update without model weights"
mkdir -p "$work/current"
ditto "$app" "$work/current/Xync Upscale.app"
zip="$PWD/dist/mac/Xync-Upscale-Mac-Kandinsky-$label-update.zip"
ditto -c -k --norsrc --keepParent "$app" "$zip"
python - "$zip" <<'PY'
import sys, zipfile
with zipfile.ZipFile(sys.argv[1]) as archive:
    assert not any(n.endswith((".safetensors", "DeMoE.pt", "general.bin")) for n in archive.namelist())
PY
xcrun swiftc -parse-as-library -swift-version 5 -O -target "${arch}-apple-macos13.0" -framework Security mac/Updater.swift mac/UpdateTests.swift -o "$work/check-update"
python - "$work/check-update" "$zip" "$work/current/Xync Upscale.app" "$version" <<'PY'
import subprocess, sys
try:
    subprocess.run(sys.argv[1:], check=True, timeout=270)
except subprocess.TimeoutExpired:
    raise SystemExit("The update test timed out after 270 seconds.")
PY
"$work/current/Xync Upscale.app/Contents/Resources/Engine/XyncEngine" --check-runtime
(cd dist/mac && shasum -a 256 "$(basename "$zip")" > "$(basename "$zip").sha256")
echo "::endgroup::"

ln -s /Applications "$work/volume/Applications"
sed "s/@VERSION@/$version/g;s/@ARCH@/$label/g" mac/Install.txt > "$work/volume/Read Me.txt"
dmg="$PWD/dist/mac/Xync-Upscale-Mac-$version-$label.dmg"
hdiutil create -quiet -ov -format UDZO -fs HFS+ -volname 'Xync Upscale Beta' -srcfolder "$work/volume" "$dmg"
hdiutil verify "$dmg"
mkdir -p "$work/mount"
hdiutil attach -nobrowse -readonly -mountpoint "$work/mount" "$dmg"
trap 'hdiutil detach "$work/mount" -quiet || true' EXIT
installed="$work/mount/Xync Upscale.app"
codesign --verify --deep --strict "$installed"
"$installed/Contents/Resources/Engine/XyncEngine" --check-runtime
python - "$installed" <<'PY'
from pathlib import Path
import subprocess, sys
exe = Path(sys.argv[1]) / "Contents/MacOS/Xync"
run = subprocess.run([exe, "--smoke-test"], text=True, stdout=subprocess.PIPE, timeout=100)
print(run.stdout)
if run.returncode != 0 or "PASS Xync WebKit" not in run.stdout:
    raise SystemExit("Failed to load the installed WebKit workspace")
PY
hdiutil detach "$work/mount"
trap - EXIT
(cd dist/mac && shasum -a 256 "$(basename "$dmg")" > "$(basename "$dmg").sha256")
ls -lh "$dmg"
if [[ -n "${GITHUB_OUTPUT:-}" ]]; then
    printf 'engine=%s\n' "$engine/XyncEngine" >> "$GITHUB_OUTPUT"
fi
