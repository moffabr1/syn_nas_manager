#!/bin/bash
# Synology NAS Manager — setup script
# Run once after cloning: chmod +x setup.sh && ./setup.sh
set -e

GREEN='\033[0;32m'
YELLOW='\033[1;33m'
RED='\033[0;31m'
NC='\033[0m'

echo ""
echo "=== Synology NAS Manager Setup ==="
echo ""

# Check system dependencies
echo "Checking system dependencies..."
MISSING=()
command -v smbclient  >/dev/null 2>&1 || MISSING+=("smbclient")
command -v nmblookup  >/dev/null 2>&1 || MISSING+=("nmblookup")
command -v findmnt    >/dev/null 2>&1 || MISSING+=("findmnt")
command -v pkexec     >/dev/null 2>&1 || MISSING+=("pkexec")
command -v mount.cifs >/dev/null 2>&1 || MISSING+=("mount.cifs")

if [ ${#MISSING[@]} -gt 0 ]; then
    echo -e "${YELLOW}Missing system packages: ${MISSING[*]}${NC}"
    echo ""
    echo "Please install them with:"
    echo "  sudo apt install smbclient samba-common-bin cifs-utils policykit-1 util-linux"
    echo ""
    read -p "Install now? [y/N] " -n 1 -r
    echo ""
    if [[ $REPLY =~ ^[Yy]$ ]]; then
        sudo apt install -y smbclient samba-common-bin cifs-utils policykit-1 util-linux
    else
        echo -e "${YELLOW}Skipping — some features may not work without these packages.${NC}"
    fi
else
    echo -e "${GREEN}All system dependencies found.${NC}"
fi

echo ""

# Python version check
PYTHON=$(command -v python3 || true)
if [ -z "$PYTHON" ]; then
    echo -e "${RED}python3 not found. Please install Python 3.10+${NC}"
    exit 1
fi

PY_VERSION=$($PYTHON -c "import sys; print(f'{sys.version_info.major}.{sys.version_info.minor}')")
PY_MAJOR=$($PYTHON -c "import sys; print(sys.version_info.major)")
PY_MINOR=$($PYTHON -c "import sys; print(sys.version_info.minor)")

if [ "$PY_MAJOR" -lt 3 ] || { [ "$PY_MAJOR" -eq 3 ] && [ "$PY_MINOR" -lt 10 ]; }; then
    echo -e "${RED}Python 3.10+ required. Found: $PY_VERSION${NC}"
    exit 1
fi
echo "Python $PY_VERSION found."

echo ""

# Virtual environment
if [ -d "venv" ]; then
    echo "Virtual environment already exists — skipping creation."
else
    echo "Creating virtual environment..."
    $PYTHON -m venv venv
fi

source venv/bin/activate

echo "Installing Python dependencies..."
pip install --upgrade pip -q
pip install -r requirements.txt -q

echo ""
echo -e "${GREEN}=== Setup complete ===${NC}"
echo ""
echo "To run:"
echo "  source venv/bin/activate"
echo "  python main.py"
echo ""
echo "For development:"
echo ""

# ── Optional desktop integration ──────────────────────────────────────────

echo ""
read -p "Install desktop icon and app menu entry? [y/N] " -n 1 -r
echo ""
if [[ $REPLY =~ ^[Yy]$ ]]; then
    mkdir -p ~/.local/share/icons/hicolor/256x256/apps
    mkdir -p ~/.local/share/icons/hicolor/scalable/apps

    cp assets/icons/syn_nas_manager.png ~/.local/share/icons/hicolor/256x256/apps/
    cp assets/icons/syn_nas_manager.svg ~/.local/share/icons/hicolor/scalable/apps/
    gtk-update-icon-cache -f -t ~/.local/share/icons/hicolor/ 2>/dev/null || true

    sed "s|/Development/syn_nas_manager|$(pwd)|g" assets/syn_nas_manager.desktop \
        > ~/.local/share/applications/syn_nas_manager.desktop
    update-desktop-database ~/.local/share/applications/ 2>/dev/null || true

    echo -e "${GREEN}Desktop entry installed — look for 'Synology NAS Manager' in your apps menu.${NC}"
fi
