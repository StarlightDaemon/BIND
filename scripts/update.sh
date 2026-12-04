#!/bin/bash
# Update the standard systemd installation in /opt/bind.
set -eu
umask 022
[[ $EUID == 0 ]] || { echo "Run as root to update the systemd installation." >&2; exit 1; }
INSTALL_DIR=/opt/bind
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
cd "$INSTALL_DIR"
if ! venv/bin/python -I -S -c 'import sys; sys.exit(sys.version_info[:3] < (3, 11, 5))'; then
    echo "BIND requires Python 3.11.5 or newer in $INSTALL_DIR/venv. Upgrade the virtual environment before updating." >&2
    exit 1
fi

git fetch origin main
target=$(git rev-parse FETCH_HEAD)
if [[ $(git rev-parse HEAD) == "$target" ]]; then
    echo "The checkout is already at the latest revision."
    exit 0
fi
git merge-base --is-ancestor HEAD "$target" || { echo "Update requires a fast-forward." >&2; exit 1; }
git log --oneline -10 "HEAD..$target"
read -rp "Update BIND? (y/N): " answer
[[ $answer =~ ^[Yy]$ ]] || exit 0

backup_tag="backup-$(date +%Y%m%d-%H%M%S)"
git tag "$backup_tag"
echo "Previous source revision tagged $backup_tag."
git merge --ff-only "$target"

install_and_restart() {
    venv/bin/python -m pip install -r requirements.txt &&
        (cd frontend && npm ci && npm run build) &&
        systemctl restart bind.service bind-rss.service &&
        sleep 2 &&
        systemctl is-active --quiet bind.service &&
        systemctl is-active --quiet bind-rss.service
}

if install_and_restart; then
    echo "Updated to $(git rev-parse --short HEAD). Both services are active."
else
    echo "Update failed. Restoring source from $backup_tag and rebuilding." >&2
    git checkout --detach "$backup_tag"
    if install_and_restart; then
        echo "Previous revision restored at $backup_tag (detached HEAD). Review the failure before returning to main." >&2
    else
        echo "Recovery requires attention. Inspect both systemd units and restore from your system backup if necessary." >&2
    fi
    exit 1
fi
