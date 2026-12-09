#!/bin/sh
# Build pse-riman_<ver>_amd64.deb with PyInstaller (all Python deps inside).
# Not inside: the GGUF model, the Lean toolchains, the archive — the app offers each.
set -e
cd "$(dirname "$0")/.."
VER=$(./.venv/bin/python -c "from pse_riman import config; print(config.VERSION)")
B=build/deb; rm -rf build dist "$B"
./.venv/bin/python packaging/make_icon.py build-icon.png 2>/dev/null || true
# llama-cpp loads libllama/libggml*.so at runtime: PyInstaller finds the Python
# part on its own but not these, so collect the whole package when it is installed.
LLAMA=""
./.venv/bin/python -c "import llama_cpp" 2>/dev/null && LLAMA="--collect-all llama_cpp"
./.venv/bin/pyinstaller -y --noconfirm --clean --name pse-riman --onedir \
  --collect-submodules pse_riman --hidden-import PySide6.QtPrintSupport $LLAMA \
  main.py >/dev/null
touch dist/pse-riman/.packaged
mkdir -p "$B/DEBIAN" "$B/opt" "$B/usr/bin" "$B/usr/share/applications" "$B/usr/share/icons/hicolor/256x256/apps"
cp -a dist/pse-riman "$B/opt/pse-riman"
ln -sf /opt/pse-riman/pse-riman "$B/usr/bin/pse-riman"
cp pse-riman.desktop "$B/usr/share/applications/"
[ -f build-icon.png ] && cp build-icon.png "$B/usr/share/icons/hicolor/256x256/apps/pse-riman.png"
SIZE=$(du -sk "$B" | cut -f1)
cat > "$B/DEBIAN/control" <<CTL
Package: pse-riman
Version: $VER
Section: science
Priority: optional
Architecture: amd64
Depends: bubblewrap, git, curl, libegl1, libxkbcommon-x11-0, libxcb-cursor0
Recommends: ollama
Installed-Size: $SIZE
Maintainer: Zerava Technologies Inc. <info@zeravatech.ca>
Description: PSE RIMAN (reader edition) — reading the Lean formalization of RH
 Downloads the 14 archive parts from alpo.ge, checks their hashes, reads and
 measures the Lean files, maps the dependency tree from Main.lean, runs the
 level 1 Lean check in a sandbox and writes a report for a human (Writer +
 Skeptic, with a Gate on every number).
CTL
fakeroot dpkg-deb --build "$B" "pse-riman_${VER}_amd64.deb" >/dev/null
rm -f build-icon.png
ls -la "pse-riman_${VER}_amd64.deb"
