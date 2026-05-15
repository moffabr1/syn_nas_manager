# Synology NAS Manager

A Linux desktop application for managing Synology NAS devices on your local network. Built with Python and PySide6.

![Python](https://img.shields.io/badge/python-3.10+-blue) ![PySide6](https://img.shields.io/badge/PySide6-6.x-green) ![License](https://img.shields.io/badge/license-MIT-lightgrey)

## Features

- **Auto-discovery** — scans your LAN for Synology NAS devices via NetBIOS and port detection
- **Share browser** — lists all SMB shares on discovered NAS units
- **Mount / Unmount** — mount shares temporarily with a single click (pkexec auth prompt)
- **Persistent mounts** — writes `/etc/fstab` entries for boot-time mounting
- **Credentials management** — stores per-NAS credentials securely in `~/.config/syn_nas_manager/credentials/` (chmod 600, user-owned)
- **Multi-NAS support** — manages multiple Synology units simultaneously
- **DSM version aware** — detects DSM port and prepares for future DSM API integration (Storage, Backup, Docker, Packages)

## Architecture

```
app/
  core/
    db.py          — SQLite config store (hosts, mounts, credentials paths)
    scanner.py     — LAN discovery + share enumeration (runs in QThread)
    mounter.py     — mount/unmount/fstab operations via pkexec
    dsm_client.py  — DSM HTTP API client (version detection, auth, future sections)
  ui/
    main_window.py     — top-level window, wires all components
    icon_sidebar.py    — left icon bar (Shares active; Storage/Docker/etc. stubbed)
    tree_sidebar.py    — NAS host + share tree
    detail_panel.py    — share metadata, fstab preview, mount actions
    credentials_dialog.py — credentials entry dialog
main.py            — entry point
```

### Credentials security model

| Location | Owner | Permissions | Used for |
|---|---|---|---|
| `~/.config/syn_nas_manager/credentials/<host>` | user | 600 | smbclient enumeration, temporary mounts |
| `/etc/samba/credentials/<host>` | root | 600 | fstab persistent boot-time mounts only |

Credentials are written to user-space by default. The system copy (`/etc/samba/credentials/`) is only created via pkexec when the user clicks **Mount Persistent** — this is the only time root elevation is needed for credentials.

### Privilege model

| Operation | Privilege required |
|---|---|
| Scan network / list shares | None |
| Set credentials | None (writes to `~/.config/`) |
| Mount (temporary) | pkexec (for `mount` command) |
| Mount Persistent | pkexec (for `mount`, fstab write, system credentials copy) |
| Unmount | pkexec (for `umount` command) |

## Requirements

### System packages

```bash
sudo apt install smbclient samba-common-bin cifs-utils policykit-1 util-linux
```

| Package | Purpose |
|---|---|
| `smbclient` | Share enumeration |
| `samba-common-bin` | nmblookup for LAN discovery |
| `cifs-utils` | CIFS/SMB mount support |
| `policykit-1` | pkexec for privilege elevation |
| `util-linux` | findmnt for mount status |

### Python

- Python 3.10+
- PySide6 6.x

## Installation

```bash
git clone https://github.com/moffabr1/syn_nas_manager.git
cd syn_nas_manager
chmod +x setup.sh && ./setup.sh
```

## Running

```bash
source venv/bin/activate
python main.py
```

## Desktop integration (optional)

To add Synology NAS Manager to your applications menu with an icon:

```bash
# Install icons into hicolor theme
mkdir -p ~/.local/share/icons/hicolor/256x256/apps
mkdir -p ~/.local/share/icons/hicolor/scalable/apps

cp assets/icons/syn_nas_manager.png ~/.local/share/icons/hicolor/256x256/apps/
cp assets/icons/syn_nas_manager.svg ~/.local/share/icons/hicolor/scalable/apps/
gtk-update-icon-cache -f -t ~/.local/share/icons/hicolor/

# Install desktop entry — update the Exec path to match where you cloned the repo
sed "s|/Development/syn_nas_manager|$(pwd)|g" assets/syn_nas_manager.desktop \
    > ~/.local/share/applications/syn_nas_manager.desktop
update-desktop-database ~/.local/share/applications/
```

The app will appear as "Synology NAS Manager" in your applications menu.

> **Note:** The desktop entry uses the full path to the venv Python. If you clone to a different location the `sed` command above handles that automatically.

## Development setup

```bash
git clone https://github.com/moffabr1/syn_nas_manager.git
cd syn_nas_manager

# Create venv and install deps
python3 -m venv venv
source venv/bin/activate
pip install -r requirements.txt

# Run
python main.py
```

### Project conventions

- One change at a time — don't refactor and add features in the same commit
- All privileged operations go through `mounter.py` via pkexec — never call sudo directly
- New UI sections go in `app/ui/` with a matching icon stub added to `icon_sidebar.py`
- DB schema changes must include a safe `ALTER TABLE` migration in `db.py:_migrate()`
- Signal/slot communication only between threads — never call Qt UI methods from a non-Qt thread

### Adding a new section (Storage, Docker, etc.)

1. Enable the icon in `app/ui/icon_sidebar.py` — change `ENABLED = {"shares"}` to include your section key
2. Create `app/ui/<section>_panel.py` with the panel widget
3. Add the panel to `MainWindow._build_ui()` in `main_window.py`
4. Wire the `section_changed` signal in `icon_sidebar.py` to swap panels
5. Add any DSM API calls to `app/core/dsm_client.py`

## Planned sections

| Icon | Section | Status |
|---|---|---|
| 🖧 | Shares | ✅ Complete |
| 💾 | Storage | Planned — volume health, RAID, disk temps via DSM API |
| 📦 | Backup | Planned — Hyper Backup job status and triggers |
| 🐳 | Docker | Planned — Container Manager (DSM 7+) |
| 📋 | Packages | Planned — DSM package status |
| 📂 | Files | Planned — file browser over shares |
| 👥 | Users | Planned — DSM user management |

## License

MIT
