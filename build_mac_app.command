#!/bin/bash
# Builds "Live Recording Editor.app" (and a .dmg to distribute) on macOS.
# Usage: double-click this file, or from Terminal:  bash build_mac_app.command
# The app is built for the architecture of the Mac you run it on (Apple Silicon or Intel).

set -e
cd "$(dirname "$0")"

APP="Live Recording Editor"
BUNDLE_ID="lab.crossroad.liverecordingeditor"
VERSION=$(sed -n 's/^__version__ = "\(.*\)"/\1/p' lre/__init__.py)

echo "=== $APP $VERSION - building the macOS app ==="

# --- 1. Python 3.10 or newer --------------------------------------------------------------
PY=""
for c in python3.13 python3.12 python3.11 python3.10 python3; do
  if command -v "$c" >/dev/null 2>&1 && "$c" -c 'import sys; sys.exit(0 if sys.version_info >= (3, 10) else 1)' 2>/dev/null; then
    PY="$c"; break
  fi
done
if [ -z "$PY" ]; then
  echo
  echo "Python 3.10 or newer is required."
  echo "Install it from https://www.python.org/downloads/macos/  or with Homebrew:  brew install python@3.12"
  [ -z "$CI" ] && read -n 1 -s -r -p "Press any key to close..."; exit 1
fi
echo "Python: $($PY --version)  ($(uname -m))"

# --- 2. virtual environment and dependencies ----------------------------------------------------------
if [ ! -d .venv-mac ]; then
  "$PY" -m venv .venv-mac
  .venv-mac/bin/python -m pip install --upgrade pip
fi
.venv-mac/bin/pip install -r requirements.txt pyinstaller

# --- 3. .icns icon from the png icon -------------------------------------------------------------
if [ ! -f assets/icon.icns ] || [ assets/icon.png -nt assets/icon.icns ]; then
  rm -rf build/icon.iconset && mkdir -p build/icon.iconset
  for s in 16 32 128 256 512; do
    sips -z $s $s assets/icon.png --out build/icon.iconset/icon_${s}x${s}.png >/dev/null
    d=$((s * 2))
    sips -z $d $d assets/icon.png --out build/icon.iconset/icon_${s}x${s}@2x.png >/dev/null
  done
  iconutil -c icns build/icon.iconset -o assets/icon.icns
fi

# --- 4. app ------------------------------------------------------------------------------------
rm -rf "dist/$APP.app"
.venv-mac/bin/pyinstaller --noconfirm --windowed --name "$APP" \
  --icon assets/icon.icns \
  --osx-bundle-identifier "$BUNDLE_ID" \
  --add-data "assets:assets" --add-data "lre/locales:lre/locales" --add-data "LICENSE:." \
  --collect-data _sounddevice_data \
  main.py

# --- 5. Info.plist: microphone, .lrep files, version, dark mode -----------------------------
PL="dist/$APP.app/Contents/Info.plist"
pb() { /usr/libexec/PlistBuddy -c "$1" "$PL" 2>/dev/null || true; }
pb "Delete :NSMicrophoneUsageDescription"
pb "Add :NSMicrophoneUsageDescription string Live Recording Editor records the inputs of the connected audio interface or mixer."
pb "Delete :CFBundleShortVersionString"; pb "Add :CFBundleShortVersionString string $VERSION"
pb "Delete :CFBundleVersion";            pb "Add :CFBundleVersion string $VERSION"
pb "Delete :NSHighResolutionCapable";    pb "Add :NSHighResolutionCapable bool true"
pb "Delete :NSRequiresAquaSystemAppearance"; pb "Add :NSRequiresAquaSystemAppearance bool false"
pb "Delete :NSHumanReadableCopyright";   pb "Add :NSHumanReadableCopyright string CrossRoad LAB - MIT license"
# .lrep projects: double-click in the Finder opens the project
pb "Delete :CFBundleDocumentTypes"
pb "Add :CFBundleDocumentTypes array"
pb "Add :CFBundleDocumentTypes:0 dict"
pb "Add :CFBundleDocumentTypes:0:CFBundleTypeName string Live Recording Editor project"
pb "Add :CFBundleDocumentTypes:0:CFBundleTypeRole string Editor"
pb "Add :CFBundleDocumentTypes:0:LSHandlerRank string Owner"
pb "Add :CFBundleDocumentTypes:0:CFBundleTypeIconFile string icon.icns"
pb "Add :CFBundleDocumentTypes:0:LSItemContentTypes array"
pb "Add :CFBundleDocumentTypes:0:LSItemContentTypes:0 string $BUNDLE_ID.project"
pb "Delete :UTExportedTypeDeclarations"
pb "Add :UTExportedTypeDeclarations array"
pb "Add :UTExportedTypeDeclarations:0 dict"
pb "Add :UTExportedTypeDeclarations:0:UTTypeIdentifier string $BUNDLE_ID.project"
pb "Add :UTExportedTypeDeclarations:0:UTTypeDescription string Live Recording Editor project"
pb "Add :UTExportedTypeDeclarations:0:UTTypeConformsTo array"
pb "Add :UTExportedTypeDeclarations:0:UTTypeConformsTo:0 string public.data"
pb "Add :UTExportedTypeDeclarations:0:UTTypeTagSpecification dict"
pb "Add :UTExportedTypeDeclarations:0:UTTypeTagSpecification:public.filename-extension array"
pb "Add :UTExportedTypeDeclarations:0:UTTypeTagSpecification:public.filename-extension:0 string lrep"
# audio files can be opened with the app too (right-click > Open With)
pb "Add :CFBundleDocumentTypes:1 dict"
pb "Add :CFBundleDocumentTypes:1:CFBundleTypeName string Audio"
pb "Add :CFBundleDocumentTypes:1:CFBundleTypeRole string Editor"
pb "Add :CFBundleDocumentTypes:1:LSHandlerRank string Alternate"
pb "Add :CFBundleDocumentTypes:1:LSItemContentTypes array"
pb "Add :CFBundleDocumentTypes:1:LSItemContentTypes:0 string public.audio"

# --- 6. local (ad-hoc) signature: required on Apple Silicon after editing Info.plist ------
codesign --force --deep --sign - "dist/$APP.app"

# refresh the app registry so the Finder associates .lrep files right away
/System/Library/Frameworks/CoreServices.framework/Frameworks/LaunchServices.framework/Support/lsregister -f "dist/$APP.app" >/dev/null 2>&1 || true

# --- 7. .dmg disk image to distribute -----------------------------------------------------
DMG="dist/$APP $VERSION ($(uname -m)).dmg"
rm -rf build/dmg "$DMG" && mkdir -p build/dmg
cp -R "dist/$APP.app" build/dmg/
ln -s /Applications build/dmg/Applications
hdiutil create -volname "$APP" -srcfolder build/dmg -ov -format UDZO "$DMG" >/dev/null

# --- 8. .pkg installer: installs (or updates) the app in /Applications ----------------------
# Installing a newer .pkg over an older one replaces the app; settings (~/Library/Preferences)
# and recordings are not touched.
PKG="dist/$APP $VERSION ($(uname -m)).pkg"
rm -rf build/pkgroot "$PKG" && mkdir -p build/pkgroot
cp -R "dist/$APP.app" build/pkgroot/
pkgbuild --analyze --root build/pkgroot build/component.plist >/dev/null
# always to /Applications, even if a copy of the app is somewhere else
/usr/libexec/PlistBuddy -c "Set :0:BundleIsRelocatable false" build/component.plist
pkgbuild --root build/pkgroot --component-plist build/component.plist \
  --install-location /Applications --identifier "$BUNDLE_ID" --version "$VERSION" \
  build/component.pkg >/dev/null
cat > build/distribution.xml <<XML
<?xml version="1.0" encoding="utf-8"?>
<installer-gui-script minSpecVersion="2">
  <title>$APP $VERSION</title>
  <license file="LICENSE.txt"/>
  <options customize="never" require-scripts="false" hostArchitectures="$(uname -m)"/>
  <domains enable_localSystem="true"/>
  <choices-outline><line choice="app"/></choices-outline>
  <choice id="app" title="$APP"><pkg-ref id="$BUNDLE_ID"/></choice>
  <pkg-ref id="$BUNDLE_ID" version="$VERSION" onConclusion="none">component.pkg</pkg-ref>
</installer-gui-script>
XML
mkdir -p build/pkgres && cp LICENSE build/pkgres/LICENSE.txt
productbuild --distribution build/distribution.xml --package-path build --resources build/pkgres "$PKG" >/dev/null

echo
echo "Done:"
echo "  app:  dist/$APP.app   (drag it to Applications)"
echo "  dmg:  $DMG"
echo "  pkg:  $PKG   (installer: installs or updates the app in Applications)"
echo
echo "First launch on another Mac: right-click the app > Open (the app is not signed by Apple)."
if [ -z "$CI" ]; then read -n 1 -s -r -p "Press any key to close..."; echo; fi
