#!/bin/bash
set -euo pipefail
cd "$(dirname "$0")/.."
[[ "$(uname -sm)" == "Darwin x86_64" ]]
export MACOSX_DEPLOYMENT_TARGET=13.0
version="${XYNC_VERSION:-1.0.2}"
python - "$version" <<'PY'
import re, sys
v = sys.argv[1]
if not re.fullmatch(r'(?:0|[1-9][0-9]{0,4})(?:\.(?:0|[1-9][0-9]{0,4})){2}', v) or max(map(int, v.split('.'))) > 65534:
    raise SystemExit("Expected XYNC_VERSION like 1.0.2")
PY
# Xcode 16 includes an offline Metal compiler on the Intel runner.
if [[ -d /Applications/Xcode_16.4.app ]]; then
    export DEVELOPER_DIR=/Applications/Xcode_16.4.app/Contents/Developer
fi
xcodebuild -version
python -m unittest discover -v -s mac -t .
mkdir -p .install
work="$(mktemp -d "$PWD/.install/mac-XXXXXXXX")"
app="$work/volume/Xync Upscale.app"
resources="$app/Contents/Resources"
mkdir -p "$resources" "$app/Contents/MacOS" "$work/apple" dist/mac
cp mac/Info.plist "$app/Contents/"
plutil -replace CFBundleShortVersionString -string "$version" "$app/Contents/Info.plist"
plutil -replace CFBundleVersion -string "$version" "$app/Contents/Info.plist"
cp release/update-key.der "$resources/update-key.der"
plutil -lint "$app/Contents/Info.plist"
python mac/icon.py "$resources/Xync.icns"
echo "::group::Build the Intel host and native Metal engine"
xcrun swiftc -parse-as-library -swift-version 5 -O -target x86_64-apple-macos13.0 -framework Cocoa -framework WebKit -framework Security mac/Updater.swift mac/Host.swift -o "$app/Contents/MacOS/Xync"
xcrun clang++ -O3 -std=c++17 -fobjc-arc -arch x86_64 -mmacosx-version-min=13.0 -framework Foundation -framework Metal mac/MetalEngine.mm -o "$work/apple/XyncMetal"
xcrun -sdk macosx metal -std=macos-metal2.4 -mmacosx-version-min=13.0 -c mac/Convolve.metal -o "$work/conv.air"
xcrun -sdk macosx metallib "$work/conv.air" -o "$work/apple/Xync.metallib"
echo "::endgroup::"
echo "::group::Verify and pack model"
curl --fail --show-error --location --retry 3 --proto '=https' --max-time 180 -o "$work/general.pth" 'https://github.com/xinntao/Real-ESRGAN/releases/download/v0.2.5.0/realesr-general-x4v3.pth'
python mac/pack_model.py "$work/general.pth" "$work/apple/general.bin"
python -m mac.check_native "$work/apple"
gpu="$(xcrun swift -e 'import Metal; print(MTLCopyAllDevices().map { $0.name }.joined(separator: ", "))')"
if [[ -n "$gpu" ]]; then
    echo "Metal device: $gpu"
    python -m mac.check_native "$work/apple" --metal
else
    echo "No Metal hardware on this build host. GPU startup check will run on the target Mac."
fi
curl --fail --show-error --location --retry 3 --proto '=https' -o "$resources/Real-ESRGAN-LICENSE.txt" https://raw.githubusercontent.com/xinntao/Real-ESRGAN/master/LICENSE
echo "4a699ec4863d96a91fc265948a0c90033f7e8735d515524dcf3444736406e0c2  $resources/Real-ESRGAN-LICENSE.txt" | shasum -a 256 -c -
echo "::endgroup::"
echo "::group::Bundle offline runtime"
python -m PyInstaller --clean --noconfirm --onedir --name XyncEngine \
    --target-architecture x86_64 --paths . --workpath "$work/build" \
    --specpath "$work" --distpath "$work/python" \
    --add-data "$PWD/web:./web" --add-data "$PWD/mac/mac.css:./mac" \
    --add-data "$PWD/mac/mac.js:./mac" --hidden-import mac.ui \
    --collect-submodules aiohttp -y mac/launch.py
engine="$resources/Engine"
mv "$work/python/XyncEngine" "$engine"
cp "$work/apple/"* "$engine/"
shasum -a 256 "$engine/general.bin" | cut -d' ' -f1 > "$engine/general.bin.sha256"
python mac/notices.py "$resources/Notices.txt"
codesign --force --sign - --timestamp=none "$engine/XyncMetal"
codesign --force --sign - --timestamp=none "$engine/XyncEngine"
codesign --force --sign - --timestamp=none "$app"
codesign --verify --deep --strict --verbose=2 "$app"
for exe in "$app/Contents/MacOS/Xync" "$engine/XyncEngine" "$engine/XyncMetal"; do
    lipo "$exe" -verify_arch x86_64
done
"$engine/XyncEngine" --check-reference
echo "::endgroup::"

echo "::group::Build and test Mac update without model weights"
mkdir -p "$work/update" "$work/current"
ditto "$app" "$work/current/Xync Upscale.app"
ditto "$app" "$work/update/Xync Upscale.app"
unlink "$work/update/Xync Upscale.app/Contents/Resources/Engine/general.bin"
zip="$PWD/dist/mac/Xync-Upscale-Mac-Intel-update.zip"
ditto -c -k --norsrc --keepParent "$work/update/Xync Upscale.app" "$zip"
xcrun swiftc -parse-as-library -swift-version 5 -O -target x86_64-apple-macos13.0 -framework Security mac/Updater.swift mac/UpdateTests.swift -o "$work/check-update"
python - "$work/check-update" "$zip" "$work/current/Xync Upscale.app" "$version" <<'PY'
import subprocess, sys
try:
    subprocess.run(sys.argv[1:], check=True, timeout=150)
except subprocess.TimeoutExpired:
    raise SystemExit("The update test timed out after 150 seconds.")
PY
"$work/current/Xync Upscale.app/Contents/Resources/Engine/XyncEngine" --check-reference
(cd dist/mac && shasum -a 256 "$(basename "$zip")" > "$(basename "$zip").sha256")
echo "::endgroup::"

ln -s /Applications "$work/volume/Applications"
sed "s/@VERSION@/$version/g" mac/Install.txt > "$work/volume/Read Me.txt"
dmg="$PWD/dist/mac/Xync-Upscale-Mac-$version-Intel.dmg"
hdiutil create -quiet -ov -format UDZO -fs HFS+ -volname 'Xync Upscale Beta' -srcfolder "$work/volume" "$dmg"
hdiutil verify "$dmg"
mkdir -p "$work/mount"
hdiutil attach -nobrowse -readonly -mountpoint "$work/mount" "$dmg"
trap 'hdiutil detach "$work/mount" -quiet || true' EXIT
installed="$work/mount/Xync Upscale.app"
codesign --verify --deep --strict "$installed"
"$installed/Contents/Resources/Engine/XyncEngine" --check-reference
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
