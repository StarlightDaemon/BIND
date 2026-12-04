# Troubleshooting Guide

## Installer Issues

### Script fails with "pct command not found"
- You're not on a Proxmox host
- Run this only on Proxmox VE servers

### Script fails with "must be run as root"
```bash
sudo bash install.sh
```

### Container creation fails
- Check storage is available: `pvesm status`
- Check network: `ping 8.8.8.8`

### Template download fails
```bash
pveam update  # Update template list
# Then retry installation
```

### Installation fails inside container
Inspect the container by its ID using `pct status <container-id>`. The installer leaves partially provisioned containers available for diagnosis.

---

## Runtime Issues

### RSS feed not accessible
```bash
pct enter <container-id>
systemctl status bind-rss.service
ss -tulpn | grep 5050
curl http://localhost:5050/feed.xml
```

### No magnets collected
```bash
pct enter <container-id>
journalctl -u bind.service -n 50
# Or inspect the log file directly:
tail -f /opt/bind/logs/bind.log
ls -lh /opt/bind/data/bind.db
```

### Services won't start
```bash
systemctl status bind.service
systemctl status bind-rss.service
journalctl -xe
```

### Update failed / rollback needed
Inspect the updater output and the two service logs. The updater attempts to restore the previous source revision and rebuild its dependencies and UI. For database or system recovery, use the backup taken before the update.

### Port 5050 already in use
```bash
# Find what's using it
ss -tulpn | grep 5050

# Change BIND's port (edit bind-rss.service)
# Or stop the conflicting service
```

### BiglyBT XML parsing error
Fixed in latest version (ampersands properly escaped - update to latest)
