#!/bin/sh
# PSE RIMAN — first setup of a checkout (once, needs internet). Nothing system-wide:
# venv in app/.venv, Lean in ../tools/elan. Says the size before each download.
set -e
cd "$(dirname "$0")"
HOME_DIR="$(cd .. && pwd)"
command -v bwrap >/dev/null || { echo "bubblewrap is missing: sudo apt install bubblewrap"; exit 1; }
if [ ! -x .venv/bin/python ]; then
  echo "== Python environment (~300 MB: PySide6, pypdf, python-docx, pytest, pyinstaller)"
  python3 -m venv .venv
  .venv/bin/pip install -q -r requirements.txt
fi
if grep -q " avx2" /proc/cpuinfo; then
  echo "== llama-cpp (CPU, ~50 MB) — the processor has AVX2"
  .venv/bin/pip install -q --only-binary :all: --extra-index-url https://abetlen.github.io/llama-cpp-python/whl/cpu llama-cpp-python || true
else
  echo "== The processor has no AVX2: llama-cpp is skipped; a local model goes through Ollama (AI tab)."
fi
export ELAN_HOME="$HOME_DIR/tools/elan"
if [ ! -x "$ELAN_HOME/bin/elan" ]; then
  echo "== elan (Lean installer) in $ELAN_HOME"
  curl -sSf https://raw.githubusercontent.com/leanprover/elan/master/elan-init.sh | sh -s -- -y --default-toolchain none --no-modify-path
fi
for v in v4.33.1 v4.36.0; do
  [ -x "$ELAN_HOME/toolchains/leanprover--lean4---$v/bin/lean" ] || { echo "== Lean $v (~0.5–1 GB)"; "$ELAN_HOME/bin/elan" toolchain install leanprover/lean4:$v; }
done
./run.sh --selftest
echo "Done. To start: ./run.sh"
