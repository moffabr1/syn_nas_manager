#!/bin/bash
# NAS Manager — one-time setup
set -e

echo "=== NAS Manager setup ==="
echo ""

# Check system deps
echo "Checking system dependencies..."
MISSING=()
command -v smbclient  >/dev/null 2>&1 || MISSING+=("smbclient")
command -v nmblookup  >/dev/null 2>&1 || MISSING+=("nmblookup (samba-common-bin)")
command -v findmnt    >/dev/null 2>&1 || MISSING+=("findmnt (util-linux)")
command -v pkexec     >/dev/null 2>&1 || MISSING+=("pkexec (policykit-1)")

if [ ${#MISSING[@]} -gt 0 ]; then
    echo ""
    echo "The following system packages are needed:"
    for pkg in "${MISSING[@]}"; do
        echo "  - $pkg"
    done
    echo ""
    echo "Install with:"
    echo "  sudo apt install smbclient samba-common-bin util-linux policykit-1 cifs-utils"
    echo ""
fi

# Python venv
echo "Setting up Python environment..."
python3 -m venv venv
source venv/bin/activate
pip install --upgrade pip -q
pip install -r requirements.txt -q

echo ""
echo "=== Setting up sudoers for NAS Manager ==="
SUDOERS_FILE="/etc/sudoers.d/nas_manager"
SUDOERS_LINE="$USER ALL=(root) NOPASSWD: /usr/bin/smbclient"
if [ ! -f "$SUDOERS_FILE" ]; then
    echo "$SUDOERS_LINE" | sudo tee "$SUDOERS_FILE" > /dev/null
    sudo chmod 440 "$SUDOERS_FILE"
    echo "Sudoers rule added — smbclient will not prompt for password."
else
    echo "Sudoers rule already exists."
fi
echo ""
echo "To run:"
echo "  source venv/bin/activate"
echo "  python main.py"
