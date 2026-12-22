#!/usr/bin/env bash
# Builds build/DevFiles.app: the Swift shell plus the file manager and its own Python, signed with the Developer ID.
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
IDENTITY="${SIGNING_IDENTITY:-Developer ID Application: Joshua Glazer (PWGXN26URQ)}"
VERSION="$(sed -n 's/^__version__ = "\(.*\)"$/\1/p' "$ROOT/manager/src/devfiles/__init__.py")"
BUILD="$ROOT/build"
APP="$BUILD/DevFiles.app"
mkdir -p "$BUILD"

echo "==> Building DevFiles $VERSION"
# The two halves are independent, so they build at the same time.
(
    cd "$ROOT/manager"
    uv run --quiet --python 3.14 pyinstaller --noconfirm --log-level WARN --onedir --name devfiles \
        --collect-submodules textual.widgets --collect-data devfiles --hidden-import AppKit --hidden-import Foundation \
        --distpath "$BUILD/manager-dist" --workpath "$BUILD/manager-work" --specpath "$BUILD" \
        src/devfiles/__main__.py
) >"$BUILD/manager.log" 2>&1 &
MANAGER_JOB=$!
swift build --package-path "$ROOT" -c release --product DevFiles >"$BUILD/swift.log" 2>&1 || { cat "$BUILD/swift.log"; exit 1; }
wait "$MANAGER_JOB" || { cat "$BUILD/manager.log"; exit 1; }

rm -rf "$APP"
mkdir -p "$APP/Contents/MacOS" "$APP/Contents/Resources"
cp "$(swift build --package-path "$ROOT" -c release --show-bin-path)/DevFiles" "$APP/Contents/MacOS/"
cp "$ROOT/Resources/Info.plist" "$APP/Contents/"
cp "$ROOT/Resources/AppIcon.icns" "$APP/Contents/Resources/"
ditto "$BUILD/manager-dist/devfiles" "$APP/Contents/Resources/manager"
plutil -replace CFBundleShortVersionString -string "$VERSION" "$APP/Contents/Info.plist"
plutil -replace CFBundleVersion -string "$VERSION" "$APP/Contents/Info.plist"

echo "==> Signing"
find "$APP/Contents/Resources/manager" -type f \( -name '*.so' -o -name '*.dylib' -o -name Python -o -name devfiles \) -print0 |
    xargs -0 -n 12 -P 4 codesign --force --options runtime --timestamp --sign "$IDENTITY" 2>>"$BUILD/sign.log"
find "$APP/Contents/Resources/manager" -type d -name '*.framework' -print0 |
    xargs -0 -r codesign --force --options runtime --timestamp --sign "$IDENTITY" 2>>"$BUILD/sign.log"
codesign --force --options runtime --timestamp --entitlements "$ROOT/Resources/DevFiles.entitlements" --sign "$IDENTITY" "$APP" 2>>"$BUILD/sign.log"
codesign --verify --deep --strict "$APP"
echo "Built $APP"
