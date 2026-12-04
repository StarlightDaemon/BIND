# 🧹 BIND Cleanup & Reinstall Guide

## Problem
You accidentally installed BIND on your Proxmox **host** instead of in an LXC container.

## Solution (2 Steps)

### Step 1: Clean Up Host Installation
Run this on your Proxmox host:
```bash
bash <(curl -sL https://raw.githubusercontent.com/StarlightDaemon/BIND/main/scripts/cleanup-proxmox-host.sh)
```

The script verifies the host installation and its local service definitions. After you type `RETIRE`, it stops and disables those services and moves the complete installation and unit files under a private directory named `/opt/bind-retired.XXXXXXXX`. Keep the recovery path printed by the script. Back up external mounts and any database configured outside the installation separately. Container management is a separate operation.

### Step 2: Install in LXC Container (Proper Way)
Run this on your Proxmox host:
```bash
bash <(curl -sL https://raw.githubusercontent.com/StarlightDaemon/BIND/main/scripts/install-proxmox-lxc.sh)
```

This will:
- Create a new LXC container
- Prompt for configuration (ID, hostname, memory, disk, IP)
- Install BIND inside the container automatically
- Start everything and show you the access URL

---

## What the New Script Does

The `install-proxmox-lxc.sh` script:
1. ✅ Creates an LXC container (Ubuntu-based)
2. ✅ Configures networking (DHCP or static IP)
3. ✅ Installs BIND inside the container
4. ✅ Sets up systemd services
5. ✅ Shows you the Web UI URL

This is the proper way to deploy BIND on Proxmox!
