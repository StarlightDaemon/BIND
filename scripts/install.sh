#!/bin/bash
# BIND - One-Line Installer for Proxmox/Debian/Ubuntu
# Usage: bash <(curl -sL https://raw.githubusercontent.com/StarlightDaemon/BIND/main/scripts/install.sh)

set -e
umask 022

# Configuration
INSTALL_DIR="/opt/bind"
BRANCH="main"

# Colors
GREEN='\033[0;32m'
BLUE='\033[0;34m'
RED='\033[0;31m'
NC='\033[0m'

log() { echo -e "${BLUE}[BIND]${NC} $1"; }
success() { echo -e "${GREEN}[SUCCESS]${NC} $1"; }
error() { echo -e "${RED}[ERROR]${NC} $1"; exit 1; }

# Check for root
if [ "$EUID" -ne 0 ]; then
  error "Please run as root (sudo bash install.sh)"
fi

log "Starting BIND Installation..."

REPO_URL="https://github.com/StarlightDaemon/BIND.git"
if ! command -v npm >/dev/null || ! node -e '
    const [major, minor] = process.versions.node.split(".").map(Number);
    process.exit(((major === 22 && minor >= 12) || major === 24 || major === 26) ? 0 : 1);
' 2>/dev/null; then
    echo "Install Node.js 22.12+ (22.x), 24.x or 26.x and npm to build the BIND web UI." >&2
    exit 1
fi

# Standalone installer preflight. Do not invoke Git or source helpers from
# the existing checkout until the application and its metadata are trusted.
ancestor=$INSTALL_DIR
while [[ $ancestor != / ]]; do
    if [[ -L "$ancestor" ]] || { [[ -e "$ancestor" ]] && [[ $(stat -c '%u' "$ancestor") != 0 || $(find "$ancestor" -maxdepth 0 -perm /022 -print) ]]; }; then
        echo "Install under root-owned directories writable only by root." >&2
        exit 1
    fi
    ancestor=$(dirname -- "$ancestor")
done
if [[ -e "$INSTALL_DIR" ]]; then
    if [[ ! -d "$INSTALL_DIR/.git" || -L "$INSTALL_DIR/.git" || -L "$INSTALL_DIR/data" || -L "$INSTALL_DIR/logs" ]]; then
        echo "Expected a standalone BIND checkout with local data and log directories." >&2
        exit 1
    fi
    # The service owns only data and logs. Also inspect ignored executables
    # (including the virtualenv), Git hooks, and package build directories.
    unsafe=$(find "$INSTALL_DIR" \
        \( -path "$INSTALL_DIR/data" -o -path "$INSTALL_DIR/logs" \) -prune -o \
        \( ! -uid 0 -o \( ! -type l -perm /022 \) \) -print -quit)
    if [[ -n "$unsafe" ]]; then
        echo "Found a checkout path outside data/logs that is writable by others or not root-owned." >&2
        exit 1
    fi
    if [[ $(git -C "$INSTALL_DIR" rev-parse --show-toplevel) != "$INSTALL_DIR" ||
          $(git -C "$INSTALL_DIR" remote get-url origin) != "$REPO_URL" ||
          $(git -C "$INSTALL_DIR" branch --show-current) != main ]] ||
          ! git -C "$INSTALL_DIR" diff --quiet HEAD --; then
        echo "Expected a clean BIND main branch tracking the official HTTPS origin." >&2
        exit 1
    fi
fi

require_python() {
    "$1" -I -S -c 'import sys; sys.exit(sys.version_info[:3] < (3, 11, 5))' ||
        error "BIND requires Python 3.11.5 or newer. Check the interpreter at $1 before installing."
}
selected_python=python3
if [[ -d "$INSTALL_DIR/venv" ]]; then
    selected_python="$INSTALL_DIR/venv/bin/python"
    require_python "$selected_python"
elif command -v python3 >/dev/null; then
    require_python python3
fi

# 1. Install System Dependencies
log "Installing system dependencies..."
apt-get update -qq
apt-get install -y -qq python3 python3-venv python3-pip git curl
require_python "$selected_python"

# 2. Clone/Update Repository
if [ -d "$INSTALL_DIR" ]; then
    log "Updating existing installation in $INSTALL_DIR..."
    cd "$INSTALL_DIR"
    git fetch origin main
    git merge-base --is-ancestor HEAD FETCH_HEAD || error "Local main has commits outside upstream main"
    git merge --ff-only FETCH_HEAD
else
    log "Cloning repository to $INSTALL_DIR..."
    git clone -b "$BRANCH" "$REPO_URL" "$INSTALL_DIR"
    cd "$INSTALL_DIR"
fi

# 2b. Ensure required directories exist
mkdir -p "$INSTALL_DIR/data" "$INSTALL_DIR/logs"

# 3. Setup Python Virtual Environment
log "Setting up virtual environment..."
if [ ! -d "venv" ]; then
    python3 -m venv venv
fi

# 4. Install Python Dependencies
log "Installing Python requirements..."
./venv/bin/python -m pip install --upgrade pip -q
./venv/bin/python -m pip install -r requirements.txt -q
bash scripts/build-frontend.sh

# 5a. Create bind system user
if ! id -u bind &>/dev/null; then
    log "Creating bind system user..."
    useradd --system --no-create-home --shell /usr/sbin/nologin bind
fi
mkdir -p /opt/bind/data /opt/bind/logs
chown -R bind:bind /opt/bind/data /opt/bind/logs

# 5. Install Systemd Services
log "Configuring systemd services..."
cp -f deployment/bind.service /etc/systemd/system/
cp -f deployment/bind-rss.service /etc/systemd/system/

# Reload systemd
systemctl daemon-reload

# 6. Enable and Start Services
log "Starting services..."
systemctl enable bind bind-rss
systemctl restart bind bind-rss

# 7. Final Status Check
log "Verifying installation..."
sleep 2
if systemctl is-active --quiet bind && systemctl is-active --quiet bind-rss; then
    IP=$(hostname -I | cut -d' ' -f1)
    
    echo ""
    success "BIND installed and running successfully!"
    echo "-----------------------------------------------------"
    echo -e "RSS Feed:    http://$IP:5050/feed.xml"
    echo -e "Web UI:      http://$IP:5050/"
    echo -e "Logs:        journalctl -u bind -f"
    echo "-----------------------------------------------------"
else
    error "Services failed to start. Check logs with: journalctl -u bind -n 20"
fi
