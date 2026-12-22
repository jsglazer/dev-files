#!/usr/bin/env bash
# Builds dist/DevFiles-<version>.dmg: build and sign the app, notarize and staple it, then do the same for the DMG.
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
export SIGNING_IDENTITY="${SIGNING_IDENTITY:-Developer ID Application: Joshua Glazer (PWGXN26URQ)}"
PROFILE="${NOTARY_PROFILE:-notarytool}"
APP="$ROOT/build/DevFiles.app"
WORK="$(mktemp -d)"
trap 'rm -rf "$WORK"' EXIT

notarize() {
    xcrun notarytool submit "$1" --keychain-profile "$PROFILE" --wait | tee "$WORK/notary.log"
    grep -q "status: Accepted" "$WORK/notary.log"
}

"$ROOT/scripts/build-app.sh"
VERSION="$(plutil -extract CFBundleShortVersionString raw "$APP/Contents/Info.plist")"
DMG="$ROOT/dist/DevFiles-$VERSION.dmg"

echo "==> Notarizing the app"
ditto -c -k --keepParent "$APP" "$WORK/DevFiles.zip"
notarize "$WORK/DevFiles.zip"
xcrun stapler staple "$APP"

echo "==> Creating and notarizing the DMG"
mkdir -p "$ROOT/dist" "$WORK/stage"
ditto "$APP" "$WORK/stage/DevFiles.app"
ln -s /Applications "$WORK/stage/Applications"
hdiutil create -quiet -volname DevFiles -srcfolder "$WORK/stage" -ov -format UDZO "$DMG"
codesign --sign "$SIGNING_IDENTITY" --timestamp "$DMG"
notarize "$DMG"
xcrun stapler staple "$DMG"

echo "==> Gatekeeper"
spctl -a -t exec -vv "$APP"
spctl -a -t open --context context:primary-signature -vv "$DMG"
echo "Done: $DMG"
