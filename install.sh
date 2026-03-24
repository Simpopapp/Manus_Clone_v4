#!/bin/bash
# Manus Clone v4 — One-shot installer
set -e

echo "=== Manus Clone v4 Installer ==="

# Python deps
echo "[1/4] Installing Python dependencies..."
pip3 install fastapi uvicorn pydantic pydantic-settings python-multipart \
             anthropic httpx requests cryptography PyJWT python-dotenv \
             pyyaml psutil --break-system-packages -q

# Playwright browser
echo "[2/4] Installing Playwright browser..."
python3 -m playwright install chromium --with-deps 2>/dev/null || \
    playwright install chromium --with-deps 2>/dev/null || \
    echo "  (Playwright chromium install skipped — run manually if needed)"

# Screen dependencies (optional — for live screen feature)
echo "[3/4] Installing screen dependencies (optional)..."
apt-get install -y xvfb x11vnc novnc websockify 2>/dev/null || \
    echo "  (Screen deps skipped — apt not available or no sudo)"

# Cloudflared (optional — for expose_port)
if ! command -v cloudflared &>/dev/null; then
    echo "[4/4] Installing cloudflared (optional)..."
    curl -fsSL https://github.com/cloudflare/cloudflared/releases/latest/download/cloudflared-linux-amd64 \
         -o /usr/local/bin/cloudflared 2>/dev/null && \
    chmod +x /usr/local/bin/cloudflared || \
    echo "  (cloudflared install skipped)"
else
    echo "[4/4] cloudflared already installed"
fi

# Create .env if not exists
if [ ! -f .env ]; then
    echo "[+] Creating .env template..."
    cat > .env << 'ENVEOF'
export ANTHROPIC_API_KEY=sk-ant-YOUR_KEY_HERE
export APP_ENV=DEV
export LAST_COMMIT_HASH=4.0.0
ENVEOF
    echo "  → Edit .env and set ANTHROPIC_API_KEY"
fi

echo ""
echo "=== Done ==="
echo "Start: python3 main.py"
echo "API:   http://localhost:8330"
