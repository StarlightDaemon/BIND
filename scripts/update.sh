#!/bin/bash
# Update the standard systemd installation in /opt/bind.
set -eu
cd /opt/bind
if [[ $(git rev-parse --show-toplevel) != "$PWD" || $(git branch --show-current) != main || ! -f src/bind.py ]]; then
    echo "Expected a BIND checkout on the main branch in /opt/bind." >&2
    exit 1
fi
if ! git diff --quiet HEAD --; then
    echo "The checkout has local changes. Preserve them before updating." >&2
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
    venv/bin/pip install -r requirements.txt &&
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
