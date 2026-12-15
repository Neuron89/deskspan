#!/bin/sh
# Builds dist/DeskSpan.app and a zip of it for downloading.
# Run from the project folder after:  python3 -m venv .venv && .venv/bin/pip install -r requirements-dev.txt
set -e
cd "$(dirname "$0")"
PY=.venv/bin/python
[ -x "$PY" ] || { echo "No virtualenv found at .venv - create it first (see README)."; exit 1; }
ARCH=$(uname -m)
[ "$ARCH" = "x86_64" ] && LABEL=intel || LABEL=apple-silicon
"$PY" -m PyInstaller --noconfirm --clean --windowed --onedir --name DeskSpan \
  --osx-bundle-identifier app.deskspan \
  --distpath dist --workpath build --specpath build \
  --exclude-module tkinter --exclude-module numpy --exclude-module pytest \
  --exclude-module PySide6.QtQml --exclude-module PySide6.QtQuick --exclude-module PySide6.QtSql \
  --exclude-module PySide6.QtOpenGL --exclude-module PySide6.QtPdf --exclude-module PySide6.QtSvg \
  --exclude-module PySide6.QtTest --exclude-module PySide6.QtDBus \
  DeskSpan.pyw
# Retina support and a readable name in the menu bar
/usr/libexec/PlistBuddy -c "Add :NSHighResolutionCapable bool true" dist/DeskSpan.app/Contents/Info.plist 2>/dev/null || true
codesign --force --deep --sign - dist/DeskSpan.app
ZIP="dist/DeskSpan-macOS-$LABEL.zip"
rm -f "$ZIP"
ditto -c -k --keepParent dist/DeskSpan.app "$ZIP"
echo "Built dist/DeskSpan.app and $ZIP"
