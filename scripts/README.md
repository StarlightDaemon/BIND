# BIND Installation Scripts

> **Retired (December 2026).** BIND is now a Docker-first project (decision D-006). The native installers described here are unmaintained and will be removed; `build-frontend.sh` stays. Install with Docker: see the main [README](../README.md) and the [roadmap](../docs/ROADMAP.md).

The native installers require Python 3.11.5 or newer. Existing installs reuse the interpreter in `venv/bin/python`; check its version before an upgrade. The Proxmox installer provisions Ubuntu 24.04.

## 🚀 Primary Installer (Recommended)

### `install-proxmox-lxc.sh`
**One-line Proxmox LXC installer** - Creates container and installs BIND automatically.

**Usage:**
```bash
bash <(curl -sL https://raw.githubusercontent.com/StarlightDaemon/BIND/main/scripts/install-proxmox-lxc.sh)
```

**Features:**
- ✅ Auto-creates LXC container
- ✅ Auto-downloads Ubuntu template if missing
- ✅ Two modes: Default (zero prompts) or Advanced (full customization)
- ✅ Professional tteck-style UI
- ✅ ~3 minute installation

**Default Settings:**
- Container ID: Next available
- Hostname: `bind`
- Memory: 512MB
- Disk: 4GB
- Network: DHCP on vmbr0

---

## 📦 Alternative Installers

### `install.sh`
**Simple installer** for existing containers/VMs or bare-metal systems.

**Usage:**
```bash
bash <(curl -sL https://raw.githubusercontent.com/StarlightDaemon/BIND/main/scripts/install.sh)
```

Requires Node.js 24 and npm to build the web UI. Uses default settings (60m interval, port 5050, `/opt/bind`).

### `install-interactive.sh`
**Interactive installer** with full customization prompts.

**Usage:**
```bash
bash <(curl -sL https://raw.githubusercontent.com/StarlightDaemon/BIND/main/scripts/install-interactive.sh)
```

Requires Node.js 24 and npm. Prompts for: install directory, scrape interval, RSS port, proxy settings, custom domain.

---

## 🧹 Utilities

### `cleanup-proxmox-host.sh`
**Comprehensive cleanup script** for removing BIND from Proxmox host.

**Usage:**
```bash
bash <(curl -sL https://raw.githubusercontent.com/StarlightDaemon/BIND/main/scripts/cleanup-proxmox-host.sh)
```

**What it does:**
- Verifies the host installation and asks for explicit confirmation
- Stops and disables its systemd services
- Moves the installation, database and local units under a private recovery directory in `/opt`

---

## 📝 Which Script Should I Use?

| Scenario | Script | Command |
|----------|--------|---------|
| **Proxmox VE** (fresh install) | `install-proxmox-lxc.sh` | `bash <(curl -sL ...)` |
| **Existing Container/VM** | `install.sh` | `bash <(curl -sL ...)` |
| **Need Customization** | `install-interactive.sh` | `bash <(curl -sL ...)` |
| **Cleanup/Remove** | `cleanup-proxmox-host.sh` | `bash <(curl -sL ...)` |

---

**For more details, see the main [README.md](../README.md)**
