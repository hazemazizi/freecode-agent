#!/usr/bin/env bash
# FreeCode installer for Linux / macOS / WSL
set -e
ROOT="$(cd "$(dirname "$0")" && pwd)"
PY="$(command -v python3 || command -v python || true)"
if [ -z "$PY" ]; then echo "Python 3.9+ is required"; exit 1; fi
"$PY" -c 'import sys; sys.exit(0 if sys.version_info >= (3, 9) else 1)' || { echo "Python 3.9+ is required"; exit 1; }
if [ ! -x "$ROOT/.venv/bin/python" ]; then
  "$PY" -m venv "$ROOT/.venv"
fi
"$ROOT/.venv/bin/python" -m pip install -q --upgrade pip
"$ROOT/.venv/bin/python" -m pip install -q -r "$ROOT/requirements.txt"
mkdir -p "$ROOT/bin"
cat > "$ROOT/bin/freecode" <<EOF
#!/usr/bin/env bash
exec "$ROOT/.venv/bin/python" "$ROOT/run_freecode.py" "\$@"
EOF
chmod +x "$ROOT/bin/freecode"
mkdir -p "$HOME/.local/bin"
ln -sf "$ROOT/bin/freecode" "$HOME/.local/bin/freecode"
echo "Installed: $HOME/.local/bin/freecode  (make sure ~/.local/bin is on your PATH)"
"$ROOT/.venv/bin/python" "$ROOT/run_freecode.py" setup
echo "Done. cd into a project and run: freecode"
