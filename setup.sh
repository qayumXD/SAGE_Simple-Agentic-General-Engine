#!/usr/bin/env bash
# SAGE — Setup Script
# Run: bash setup.sh

set -e

INSTALL_DIR="$HOME/.local/bin"
SAGE_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"

echo "=== SAGE Setup ==="

# 1. Install Python deps
echo "[1/3] Installing Python dependencies..."
python3 -m pip install -r "$SAGE_DIR/requirements.txt" --break-system-packages --quiet

# 2. Copy agent to a permanent location
echo "[2/3] Installing sage to $INSTALL_DIR..."
mkdir -p "$INSTALL_DIR"
cp "$SAGE_DIR/agent.py" "$INSTALL_DIR/sage"
chmod +x "$INSTALL_DIR/sage"

# Make it executable via python3 shebang
sed -i '1s|.*|#!/usr/bin/env python3|' "$INSTALL_DIR/sage"

# 3. Make sure ~/.local/bin is in PATH
if [[ ":$PATH:" != *":$HOME/.local/bin:"* ]]; then
    echo ""
    echo "[3/3] Adding ~/.local/bin to PATH..."
    echo 'export PATH="$HOME/.local/bin:$PATH"' >> "$HOME/.bashrc"
    echo '      → Added to ~/.bashrc — run: source ~/.bashrc'
else
    echo "[3/3] PATH already includes ~/.local/bin ✓"
fi

echo ""
echo "=== Done! ==="
echo ""
echo "Run:  sage"
echo "Or:   python3 agent.py"
echo ""
echo "Optional env vars:"
echo "  SAGE_MODEL=gemma4:e2b   (change the Ollama model)"
