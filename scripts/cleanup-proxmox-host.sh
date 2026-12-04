#!/bin/bash
# Retire a misplaced BIND host installation and preserve it for recovery.
set -eu

[[ $EUID == 0 ]] || { echo "Run as root on the Proxmox host." >&2; exit 1; }
command -v pct >/dev/null || { echo "Proxmox container tools are required." >&2; exit 1; }
[[ -f /opt/bind/src/bind.py && ! -L /opt/bind ]] || {
    echo "Cannot identify the BIND installation at /opt/bind." >&2
    exit 1
}
if mountpoint -q /opt/bind; then
    echo "/opt/bind is a mount point. Retire this installation manually." >&2
    exit 1
fi

units=()
for name in bind.service bind-rss.service; do
    unit="/etc/systemd/system/$name"
    if [[ -e "$unit" || -L "$unit" ]]; then
        if [[ -L "$unit" ]] || ! grep -Fxq 'WorkingDirectory=/opt/bind' "$unit" || ! grep -Fq 'ExecStart=/opt/bind/venv/bin/' "$unit"; then
            echo "Unexpected service definition at $unit. Inspect it before retiring BIND." >&2
            exit 1
        fi
        units+=("$name")
    fi
done

echo "This stops the identified BIND services and moves /opt/bind to a private backup under /opt."
read -rp "Type RETIRE to proceed: " answer
[[ $answer == RETIRE ]] || { echo "Cancelled."; exit 0; }
backup=$(mktemp -d /opt/bind-retired.XXXXXXXX)
echo "Recovery directory: $backup"
for name in "${units[@]}"; do
    systemctl disable --now "$name"
    mv -- "/etc/systemd/system/$name" "$backup/"
done
systemctl daemon-reload
mv -- /opt/bind "$backup/installation"
echo "Installation preserved at $backup/installation. Store this backup securely."
