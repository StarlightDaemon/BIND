#!/bin/bash
# BIND - Interactive Installer for Proxmox/Debian/Ubuntu
# Usage: bash <(curl -sL https://raw.githubusercontent.com/StarlightDaemon/BIND/main/scripts/install-interactive.sh)

set -e
umask 022

# Colors
GREEN='\033[0;32m'
BLUE='\033[0;34m'
YELLOW='\033[1;33m'
RED='\033[0;31m'
NC='\033[0m'

log() { echo -e "${BLUE}[BIND]${NC} $1"; }
success() { echo -e "${GREEN}[SUCCESS]${NC} $1"; }
error() { echo -e "${RED}[ERROR]${NC} $1"; exit 1; }
prompt() { echo -e "${YELLOW}[INPUT]${NC} $1"; }

# Check for root
if [ "$EUID" -ne 0 ]; then
  error "Please run as root (sudo bash install-interactive.sh)"
fi

clear
cat << "EOF"
╔══════════════════════════════════════════════╗
║   BIND - Book Indexing Network Daemon       ║
║   Interactive Installation                   ║
╚══════════════════════════════════════════════╝
EOF

echo ""
log "This installer will guide you through the setup process."
echo ""

# Configuration Prompts
prompt "Installation directory? [/opt/bind]"
read -r INSTALL_DIR
INSTALL_DIR=${INSTALL_DIR:-/opt/bind}

prompt "Scrape interval in minutes? [60]"
read -r INTERVAL
INTERVAL=${INTERVAL:-60}

prompt "RSS server port? [5050]"
read -r RSS_PORT
RSS_PORT=${RSS_PORT:-5050}

prompt "Enable proxy support? (y/N)"
read -r USE_PROXY
if [[ $USE_PROXY =~ ^[Yy]$ ]]; then
    prompt "Proxy URL (e.g., socks5://user:pass@host:1080):"
    read -rs PROXY_URL
    echo
fi

prompt "Custom AudioBookBay domain? (leave blank for default)"
read -r ABB_DOMAIN

[[ $INSTALL_DIR =~ ^/([a-zA-Z0-9_-]+/)*[a-zA-Z0-9_-]+$ ]] || error "Use an absolute installation path with simple directory names"
if [[ ! $INTERVAL =~ ^[1-9][0-9]{0,3}$ ]] || (( INTERVAL < 15 || INTERVAL > 1440 )); then
    error "Interval must be 15 to 1440 minutes"
fi
if [[ ! $RSS_PORT =~ ^[1-9][0-9]{0,4}$ ]] || (( RSS_PORT > 65535 )); then
    error "Invalid RSS port"
fi

echo ""
log "Configuration Summary:"
echo "  Install Dir:    $INSTALL_DIR"
echo "  Database:       $INSTALL_DIR/data/bind.db"
echo "  Interval:       ${INTERVAL}m"
echo "  RSS Port:       $RSS_PORT"
if [[ -n ${PROXY_URL:-} ]]; then echo "  Proxy:          configured"; fi
echo "  ABB Domain:     ${ABB_DOMAIN:-Default (audiobookbay.lu)}"
echo ""

prompt "Proceed with installation? (Y/n)"
read -r PROCEED
if [[ $PROCEED =~ ^[Nn]$ ]]; then
    log "Installation cancelled."
    exit 0
fi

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
    git clone -b main "$REPO_URL" "$INSTALL_DIR"
    cd "$INSTALL_DIR"
fi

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

# 4b. Create bind system user
if ! id -u bind &>/dev/null; then
    log "Creating bind system user..."
    useradd --system --no-create-home --shell /usr/sbin/nologin bind
fi
mkdir -p "$INSTALL_DIR/data" "$INSTALL_DIR/logs"
chown -R bind:bind "$INSTALL_DIR/data" "$INSTALL_DIR/logs"

# 5. Create custom service files
log "Creating systemd services with your configuration..."

# systemd reads this file as root. Keep optional proxy credentials out of the
# unit shown by systemctl and preserve literal punctuation in supplied URLs.
install -d -m 0700 /etc/bind-archiver
settings=$(mktemp /etc/bind-archiver/settings.XXXXXX)
trap 'rm -f -- "$settings"' EXIT
write_setting() {
    local value=$2
    value=${value//\\/\\\\}
    value=${value//\"/\\\"}
    printf '%s="%s"\n' "$1" "$value" >> "$settings"
}
[[ -z ${PROXY_URL:-} ]] || write_setting BIND_PROXY "$PROXY_URL"
[[ -z $ABB_DOMAIN ]] || write_setting ABB_URL "$ABB_DOMAIN"
mv -f -- "$settings" /etc/bind-archiver/settings

# Daemon service
cat > /etc/systemd/system/bind.service << EOFS
[Unit]
Description=BIND - Book Indexing Network Daemon
Documentation=https://github.com/StarlightDaemon/BIND
After=network.target

[Service]
Type=simple
User=bind
Group=bind
WorkingDirectory=$INSTALL_DIR
Environment="PYTHONPATH=$INSTALL_DIR"
EnvironmentFile=/etc/bind-archiver/settings
Environment="BIND_DB_PATH=$INSTALL_DIR/data/bind.db"
ExecStart=$INSTALL_DIR/venv/bin/python -m src.bind daemon --interval $INTERVAL
Restart=always
RestartSec=10
StandardOutput=journal
StandardError=journal
NoNewPrivileges=yes
PrivateTmp=yes
ProtectSystem=strict
ReadWritePaths=$INSTALL_DIR/data $INSTALL_DIR/logs
CapabilityBoundingSet=

[Install]
WantedBy=multi-user.target
EOFS

# RSS service
cat > /etc/systemd/system/bind-rss.service << EOFS
[Unit]
Description=BIND RSS Feed Server
Documentation=https://github.com/StarlightDaemon/BIND
After=network.target bind.service

[Service]
Type=simple
User=bind
Group=bind
WorkingDirectory=$INSTALL_DIR
Environment="PYTHONPATH=$INSTALL_DIR"
EnvironmentFile=/etc/bind-archiver/settings
Environment="BIND_DB_PATH=$INSTALL_DIR/data/bind.db"
Environment="PORT=$RSS_PORT"
ExecStart=$INSTALL_DIR/venv/bin/gunicorn --workers 2 --bind 0.0.0.0:$RSS_PORT --timeout 30 "src.rss_server:app"
Restart=always
RestartSec=10
StandardOutput=journal
StandardError=journal
NoNewPrivileges=yes
PrivateTmp=yes
ProtectSystem=strict
ReadWritePaths=$INSTALL_DIR/data $INSTALL_DIR/logs
CapabilityBoundingSet=

[Install]
WantedBy=multi-user.target
EOFS

# 6. Reload systemd
systemctl daemon-reload

# 7. Enable and Start Services
log "Starting services..."
systemctl enable bind bind-rss
systemctl restart bind bind-rss

# 8. Final Status Check
log "Verifying installation..."
sleep 2
if systemctl is-active --quiet bind && systemctl is-active --quiet bind-rss; then
    IP=$(hostname -I | cut -d' ' -f1)
    
    echo ""
    success "BIND installed and running successfully!"
    echo "━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━"
    echo ""
    echo "  📡 RSS Feed:    http://$IP:$RSS_PORT/feed.xml"
    echo "  🌐 Web UI:      http://$IP:$RSS_PORT/"
    echo "  🗄️  Database:    $INSTALL_DIR/data/bind.db"
    echo "  ⏱️  Interval:    ${INTERVAL}m"
    echo ""
    echo "  📊 Daemon Logs: journalctl -u bind -f"
    echo "  📊 RSS Logs:    journalctl -u bind-rss -f"
    echo ""
    echo "━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━"
else
    error "Services failed to start. Check logs: journalctl -u bind -n 20"
fi
