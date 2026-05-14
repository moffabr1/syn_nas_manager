"""
MainWindow — wires everything together.
"""
from __future__ import annotations
from PySide6.QtCore import Qt, QThread, Signal
from PySide6.QtWidgets import (
    QHBoxLayout, QInputDialog, QMainWindow,
    QMessageBox, QSplitter, QWidget,
)

from app.core.db import NasDB
from app.core.scanner import ScanWorker, NasHost, list_shares, resolve_hostname
from app.core import mounter
from app.ui.icon_sidebar import IconSidebar
from app.ui.tree_sidebar import NasTreeSidebar
from app.ui.detail_panel import DetailPanel
from app.ui.credentials_dialog import CredentialsDialog


class MainWindow(QMainWindow):
    _startup_host_ready = Signal(object)
    _startup_done       = Signal()

    def __init__(self):
        super().__init__()
        self._db          = NasDB()
        self._scan_thread: QThread | None     = None
        self._scan_worker: ScanWorker | None  = None
        self._shares_cache: dict[str, list]   = {}
        self._startup_host_ready.connect(self._on_startup_host_ready)
        self._startup_done.connect(self._on_startup_done)
        self._build_ui()
        self._load_known_hosts()  # {ip: [ShareInfo, ...]}
        self._build_ui()
        self._load_known_hosts()

    # ── UI ─────────────────────────────────────────────────────────────────

    def _build_ui(self):
        self.setWindowTitle("Synology NAS Manager")
        self.resize(1200, 780)
        self.setStyleSheet("""
            QMainWindow       { background: #1c1c1e; }
            QSplitter::handle { background: #38383e; }
            QStatusBar {
                background: #1e1e22; color: #66666e;
                font-size: 12px; border-top: 1px solid #2e2e34;
            }
        """)

        central = QWidget()
        self.setCentralWidget(central)
        lay = QHBoxLayout(central)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(0)

        self._icon_bar = IconSidebar()
        lay.addWidget(self._icon_bar)

        self._splitter = QSplitter(Qt.Horizontal)
        self._splitter.setHandleWidth(1)
        lay.addWidget(self._splitter, 1)

        self._tree = NasTreeSidebar()
        self._splitter.addWidget(self._tree)

        self._detail = DetailPanel()
        self._splitter.addWidget(self._detail)

        self._splitter.setStretchFactor(0, 0)
        self._splitter.setStretchFactor(1, 1)
        self._splitter.setSizes([230, 970])

        self.statusBar().showMessage("Ready")

        self._tree.scan_requested.connect(self._start_scan)
        self._tree.share_selected.connect(self._on_share_selected)
        self._tree.host_selected.connect(self._on_host_selected)
        self._tree.add_host_requested.connect(self._add_host_manually)

        self._detail.mount_requested.connect(self._do_mount)
        self._detail.mount_persistent_requested.connect(self._do_mount_persistent)
        self._detail.unmount_requested.connect(self._do_unmount)
        self._detail.credentials_requested.connect(self._open_credentials)

    # ── Startup ────────────────────────────────────────────────────────────

    def _load_known_hosts(self):
        hosts = self._db.get_hosts()
        for h in hosts:
            self._tree.add_or_update_host(h["hostname"], h["ip"], reachable=True)
        n = len(hosts)
        if n:
            self.statusBar().showMessage(f"Loading {n} known host(s)…")
            # Enumerate shares in background thread so UI doesn't block
            from PySide6.QtCore import QThread
            import threading
            def _load():
                for h in hosts:
                    if not h["credentials"]:
                        continue
                    shares, error = list_shares(
                        h["ip"], credentials_file=h["credentials"]
                    )
                    # Marshal back to main thread via a queued signal
                    from app.core.scanner import NasHost, ShareInfo
                    host_obj = NasHost(
                        hostname=h["hostname"], ip=h["ip"],
                        shares=shares,
                        reachable=not bool(error),
                        error=error,
                    )
                    self._startup_host_ready.emit(host_obj)
                self._startup_done.emit()

            threading.Thread(target=_load, daemon=True).start()

    def _on_startup_host_ready(self, host: NasHost):
        self._shares_cache[host.ip] = host.shares
        host_row = next((h for h in self._db.get_hosts() if h["ip"] == host.ip), None)
        if not host_row:
            return
        mounted = mounter.get_mounted_shares()
        db_mts  = {m["share_name"]: dict(m)
                   for m in self._db.get_mounts_for_host(host_row["id"])}
        mount_state = {
            s.name: db_mts.get(s.name, {}).get(
                "mount_point", mounter.default_mount_point(s.name)
            ) in mounted
            for s in host.shares
        }
        self._tree.add_or_update_host(host.hostname, host.ip,
                                      host.reachable, host.error)
        self._tree.update_shares(
            host.ip,
            [(s.name, s.share_type, s.comment) for s in host.shares],
            mount_state,
        )

    def _on_startup_done(self):
        total = sum(len(v) for v in self._shares_cache.values())
        self.statusBar().showMessage(
            f"Ready — {total} share(s) across {len(self._shares_cache)} host(s)"
        )

    # ── Scan ───────────────────────────────────────────────────────────────

    def _start_scan(self):
        if self._scan_thread and self._scan_thread.isRunning():
            return

        db_hosts = self._db.get_hosts()
        known = [{"hostname": h["hostname"], "ip": h["ip"]} for h in db_hosts]
        creds = {h["ip"]: (h["credentials"] or "") for h in db_hosts}

        self._tree.set_scanning(True)
        self._scan_worker = ScanWorker(known, creds)
        self._scan_thread = QThread()
        self._scan_worker.moveToThread(self._scan_thread)
        self._scan_thread.started.connect(self._scan_worker.run)
        self._scan_worker.host_found.connect(self._on_host_found)
        self._scan_worker.host_updated.connect(self._on_host_updated)
        self._scan_worker.status.connect(self.statusBar().showMessage)
        self._scan_worker.finished.connect(self._on_scan_done)
        self._scan_thread.start()

    def _on_host_found(self, host: NasHost):
        """Host discovered — show in tree immediately, save to DB."""
        self._tree.add_or_update_host(host.hostname, host.ip)
        self._db.upsert_host(host.hostname, host.ip)

    def _on_host_updated(self, host: NasHost):
        """Shares enumerated for host — update tree."""
        self._shares_cache[host.ip] = host.shares
        self._tree.add_or_update_host(host.hostname, host.ip,
                                      host.reachable, host.error)

        host_row = self._db.get_hosts()
        host_row = next((h for h in host_row if h["ip"] == host.ip), None)
        if not host_row:
            return
        host_id = host_row["id"]

        mounted  = mounter.get_mounted_shares()
        db_mts   = {m["share_name"]: dict(m) for m in self._db.get_mounts_for_host(host_id)}
        mount_state = {
            s.name: db_mts.get(s.name, {}).get(
                "mount_point", mounter.default_mount_point(s.name)
            ) in mounted
            for s in host.shares
        }
        self._tree.update_shares(
            host.ip,
            [(s.name, s.share_type, s.comment) for s in host.shares],
            mount_state,
        )

        # If this host/share is currently visible, refresh detail panel
        if self._detail._ip == host.ip:
            if self._detail._share_name:
                self._on_share_selected(host.ip, self._detail._share_name, host.hostname)
            else:
                self._on_host_selected(host.ip, host.hostname)

    def _on_scan_done(self):
        self._tree.set_scanning(False)
        total = sum(len(v) for v in self._shares_cache.values())
        self.statusBar().showMessage(
            f"Scan complete — {len(self._shares_cache)} host(s), {total} share(s)"
        )
        self._scan_thread.quit()
        self._scan_thread.wait()

    # ── Selection ──────────────────────────────────────────────────────────

    def _on_share_selected(self, ip: str, share_name: str, hostname: str):
        host_row = self._get_host(ip)
        if not host_row:
            return
        host_id    = host_row["id"]
        hostname   = host_row["hostname"]
        creds      = host_row["credentials"] or ""
        db_mount   = self._db.get_mount(host_id, share_name)
        options    = db_mount["options"] if db_mount else mounter.build_mount_options(creds)
        mount_pt   = db_mount["mount_point"] if db_mount else mounter.default_mount_point(share_name)
        persistent = bool(db_mount["persistent"]) if db_mount else False
        is_mounted = mount_pt in mounter.get_mounted_shares()

        self._detail.show_share(ip, share_name, hostname, creds,
                                options, is_mounted, persistent)
        self.statusBar().showMessage(
            f"{hostname} / {share_name} — "
            f"{'mounted at ' + mount_pt if is_mounted else 'not mounted'}"
        )

    def _on_host_selected(self, ip: str, hostname: str):
        host_row = self._get_host(ip)
        if not host_row:
            return
        self._detail.show_host(
            ip, hostname,
            dsm_version=host_row["dsm_version"] or "",
            dsm_port=host_row["dsm_port"] or 5000,
            has_creds=bool(host_row["credentials"]),
        )
        self.statusBar().showMessage(f"{hostname}  ({ip})")

    # ── Enumerate shares (used after credentials set or manual add) ────────

    def _enumerate_shares(self, ip: str, hostname: str,
                          creds: str) -> tuple[list, str]:
        """Enumerate shares and update tree. Returns (shares, error)."""
        self.statusBar().showMessage(f"Reading shares on {hostname}…")
        shares, error = list_shares(ip, credentials_file=creds)
        self._shares_cache[ip] = shares

        host_row = self._get_host(ip)
        host_id  = host_row["id"] if host_row else None
        mounted  = mounter.get_mounted_shares()
        db_mts   = {m["share_name"]: dict(m) for m in self._db.get_mounts_for_host(host_id)} \
                   if host_id else {}
        mount_state = {
            s.name: db_mts.get(s.name, {}).get(
                "mount_point", mounter.default_mount_point(s.name)
            ) in mounted
            for s in shares
        }
        self._tree.add_or_update_host(hostname, ip, not bool(error), error)
        self._tree.update_shares(
            ip,
            [(s.name, s.share_type, s.comment) for s in shares],
            mount_state,
        )
        return shares, error

    # ── Mount actions ──────────────────────────────────────────────────────

    def _get_host(self, ip: str):
        return next((h for h in self._db.get_hosts() if h["ip"] == ip), None)

    def _do_mount(self, ip: str, share_name: str, mount_point: str):
        host = self._get_host(ip)
        if not host:
            return
        creds = host["credentials"] or ""
        if not creds:
            QMessageBox.warning(self, "No credentials",
                                "Set credentials for this host first.")
            return
        options = mounter.build_mount_options(creds)
        self.statusBar().showMessage(f"Mounting {share_name}…")
        ok, err = mounter.mount_share(ip, share_name, mount_point, creds, options)
        if ok:
            self._db.upsert_mount(host["id"], share_name, mount_point, False, options)
            self._tree.refresh_mount_badge(ip, share_name, True)
            self._detail.update_mount_state(True)
            self.statusBar().showMessage(f"✓ Mounted {share_name} at {mount_point}")
        else:
            QMessageBox.critical(self, "Mount failed",
                                 f"//{ip}/{share_name}:\n\n{err}")
            self.statusBar().showMessage(f"Mount failed: {err}")

    def _do_mount_persistent(self, ip: str, share_name: str, mount_point: str):
        host = self._get_host(ip)
        if not host:
            return
        user_creds = host["credentials"] or ""
        if not user_creds:
            QMessageBox.warning(self, "No credentials",
                                "Set credentials for this host first.")
            return

        # Read username/password from user credentials file
        from app.core.mounter import (
            read_credentials, write_system_credentials,
            system_creds_path, build_mount_options, add_fstab_entry,
            mount_share as _mount_share, default_mount_point,
        )
        username, password = read_credentials(user_creds)
        if not username:
            QMessageBox.critical(self, "Credentials unreadable",
                                 f"Could not read {user_creds}")
            return

        hostname = host["hostname"]

        # Copy credentials to /etc/samba/credentials/ via pkexec for boot-time use
        self.statusBar().showMessage("Writing system credentials file…")
        ok, sys_creds, err = write_system_credentials(hostname, username, password)
        if not ok:
            QMessageBox.critical(self, "System credentials failed",
                                 f"Could not write /etc/samba/credentials/:\n\n{err}")
            return

        # fstab entry uses the system credentials path so it works at boot
        options = build_mount_options(sys_creds)
        ok, err = add_fstab_entry(ip, share_name, mount_point, sys_creds, options)
        if not ok:
            QMessageBox.critical(self, "fstab failed",
                                 f"Could not write fstab:\n\n{err}")
            return

        # Mount now using user credentials (no need for root to read it)
        user_options = build_mount_options(user_creds)
        ok, err = _mount_share(ip, share_name, mount_point, user_creds, user_options)
        if ok:
            self._db.upsert_mount(host["id"], share_name, mount_point, True, options)
            self._tree.refresh_mount_badge(ip, share_name, True)
            self._detail.update_mount_state(True)
            self.statusBar().showMessage(
                f"✓ Mounted {share_name} persistently at {mount_point}"
            )
        else:
            QMessageBox.warning(self, "fstab written, mount failed",
                                f"fstab entry written but mount failed:\n\n{err}")
            self.statusBar().showMessage(f"fstab written — mount failed: {err}")

    def _do_unmount(self, ip: str, share_name: str):
        host = self._get_host(ip)
        if not host:
            return
        db_mount = self._db.get_mount(host["id"], share_name)
        mp = db_mount["mount_point"] if db_mount \
             else mounter.default_mount_point(share_name)
        ok, err = mounter.unmount_share(mp)
        if ok:
            self._tree.refresh_mount_badge(ip, share_name, False)
            self._detail.update_mount_state(False)
            self.statusBar().showMessage(f"✓ Unmounted {share_name}")
        else:
            QMessageBox.critical(self, "Unmount failed", err)

    # ── Credentials ────────────────────────────────────────────────────────

    def _open_credentials(self, ip: str, hostname: str):
        host = self._get_host(ip)
        if not host:
            return
        dlg = CredentialsDialog(hostname, ip, self)
        if not dlg.exec():
            return

        self._db.set_credentials(host["id"], dlg.credentials_path)
        shares, error = self._enumerate_shares(ip, hostname, dlg.credentials_path)

        if error:
            self.statusBar().showMessage(
                f"Credentials saved but share listing failed: {error}"
            )
        elif not shares:
            self.statusBar().showMessage(
                f"Credentials saved — no shares found on {hostname}"
            )
        else:
            self.statusBar().showMessage(
                f"✓ {len(shares)} share(s) found on {hostname} — select one to mount"
            )
            # Auto-select first share so mount buttons are immediately usable
            self._on_share_selected(ip, shares[0].name, hostname)

    # ── Add host manually ──────────────────────────────────────────────────

    def _add_host_manually(self):
        ip, ok = QInputDialog.getText(
            self, "Add Host", "Enter NAS IP address:", text="192.168.1."
        )
        if not ok or not ip.strip():
            return
        ip       = ip.strip()
        hostname = resolve_hostname(ip)
        host_id  = self._db.upsert_host(hostname, ip)
        self._tree.add_or_update_host(hostname, ip)

        host    = self._db.get_host(host_id)
        creds   = host["credentials"] or "" if host else ""
        shares, error = self._enumerate_shares(ip, hostname, creds)
        self.statusBar().showMessage(
            f"{hostname}: {len(shares)} share(s)" if shares
            else f"{hostname}: {error or 'no shares found'}"
        )

    # ── Cleanup ────────────────────────────────────────────────────────────

    def closeEvent(self, event):
        if self._scan_worker:
            self._scan_worker.stop()
        if self._scan_thread and self._scan_thread.isRunning():
            self._scan_thread.quit()
            self._scan_thread.wait(3000)
        super().closeEvent(event)
