"""
Tree sidebar showing NAS hosts and their shares.
Matches Photo Organizer sidebar style exactly.
"""
from __future__ import annotations
from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QColor, QFont, QIcon
from PySide6.QtWidgets import (
    QLabel, QMenu, QPushButton, QTreeWidget, QTreeWidgetItem,
    QVBoxLayout, QWidget, QHBoxLayout, QFrame,
)

# Role keys
_ROLE = Qt.UserRole
_KIND_HOST  = "host"
_KIND_SHARE = "share"

_SS = """
    QWidget { background: #242426; color: #c8c8c8; }
    QTreeWidget {
        background: #242426;
        border: none;
        font-size: 13px;
        color: #c8c8c8;
        outline: none;
    }
    QTreeWidget::item          { padding: 5px 6px; border-radius: 5px; }
    QTreeWidget::item:hover    { background: #2e2e32; }
    QTreeWidget::item:selected { background: #1d3557; color: #5aadff; }
    QTreeWidget::branch        { background: transparent; }
    QPushButton {
        background: #3a3a3f;
        border: 1px solid #505056;
        border-radius: 6px;
        color: #d4d4d4;
        padding: 6px 12px;
        font-size: 12px;
    }
    QPushButton:hover   { background: #46464e; }
    QPushButton:pressed { background: #2e2e36; }
    QPushButton#scan_btn {
        background: #1d3557;
        border-color: #2a4f7a;
        color: #5aadff;
    }
    QPushButton#scan_btn:hover { background: #254470; }
"""


class NasTreeSidebar(QWidget):
    share_selected = Signal(str, str, str)   # ip, share_name, host_hostname
    host_selected  = Signal(str, str)        # ip, hostname
    scan_requested = Signal()
    add_host_requested = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setFixedWidth(230)
        self.setStyleSheet(_SS)
        self._build_ui()
        # internal state: {ip: {share_name: is_mounted}}
        self._mount_state: dict[str, dict[str, bool]] = {}

    def _build_ui(self):
        layout = QVBoxLayout(self)
        layout.setContentsMargins(10, 10, 10, 10)
        layout.setSpacing(6)

        # Header
        header = QLabel("Synology NAS Manager")
        header.setStyleSheet(
            "font-size: 14px; font-weight: 600; "
            "padding: 2px 4px 8px 4px; color: #f0f0f0;"
        )
        layout.addWidget(header)

        # Scan button
        self._scan_btn = QPushButton("⟳  Scan Network")
        self._scan_btn.setObjectName("scan_btn")
        self._scan_btn.clicked.connect(self.scan_requested)
        layout.addWidget(self._scan_btn)

        # Tree
        self.tree = QTreeWidget()
        self.tree.setHeaderHidden(True)
        self.tree.setRootIsDecorated(True)
        self.tree.setIndentation(16)
        self.tree.itemClicked.connect(self._on_item_click)
        self.tree.setContextMenuPolicy(Qt.CustomContextMenu)
        self.tree.customContextMenuRequested.connect(self._on_context_menu)
        layout.addWidget(self.tree, 1)

        # Separator
        sep = QFrame()
        sep.setFrameShape(QFrame.HLine)
        sep.setStyleSheet("color: #38383e; margin: 2px 0;")
        layout.addWidget(sep)

        # Add host button
        add_btn = QPushButton("＋  Add Host Manually")
        add_btn.clicked.connect(self.add_host_requested)
        layout.addWidget(add_btn)

    # ── Public API ─────────────────────────────────────────────────────────

    def set_scanning(self, scanning: bool):
        self._scan_btn.setText("⏳  Scanning…" if scanning else "⟳  Scan Network")
        self._scan_btn.setEnabled(not scanning)

    def add_or_update_host(self, hostname: str, ip: str, reachable: bool = True, error: str = ""):
        """Add a host node if not present, or update its appearance."""
        item = self._find_host_item(ip)
        if item is None:
            item = QTreeWidgetItem()
            self.tree.addTopLevelItem(item)

        dot = "●" if reachable else "○"
        color = "#1D9E75" if reachable else "#888"
        item.setText(0, f"  {dot}  {hostname}")
        item.setForeground(0, QColor(color))
        item.setData(0, _ROLE, (_KIND_HOST, ip, hostname))
        item.setToolTip(0, ip if not error else f"{ip}  —  {error}")
        item.setExpanded(True)

    def update_shares(self, ip: str, shares: list[tuple[str, str, str]],
                      mount_state: dict[str, bool]):
        """
        Replace share children for a host.
        shares: [(name, share_type, comment), ...]
        mount_state: {share_name: is_mounted}
        """
        self._mount_state[ip] = mount_state
        item = self._find_host_item(ip)
        if item is None:
            return

        # Remove old children
        item.takeChildren()

        for name, stype, comment in shares:
            if stype.lower() == "ipc":
                continue
            child = QTreeWidgetItem(item)
            mounted = mount_state.get(name, False)
            icon = "📁" if not mounted else "📂"
            badge = "  ✓" if mounted else ""
            child.setText(0, f"  {icon}  {name}{badge}")
            child.setForeground(0, QColor("#5aadff") if mounted else QColor("#c8c8c8"))
            child.setToolTip(0, comment or name)
            child.setData(0, _ROLE, (_KIND_SHARE, ip, name))
            item.addChild(child)

        item.setExpanded(True)

    def refresh_mount_badge(self, ip: str, share_name: str, mounted: bool):
        """Update just the mount badge for one share without full redraw."""
        if ip in self._mount_state:
            self._mount_state[ip][share_name] = mounted
        item = self._find_host_item(ip)
        if not item:
            return
        for i in range(item.childCount()):
            child = item.child(i)
            data = child.data(0, _ROLE)
            if data and data[2] == share_name:
                icon = "📂" if mounted else "📁"
                badge = "  ✓" if mounted else ""
                child.setText(0, f"  {icon}  {share_name}{badge}")
                child.setForeground(0, QColor("#5aadff") if mounted else QColor("#c8c8c8"))
                break

    def clear(self):
        self.tree.clear()
        self._mount_state.clear()

    # ── Internal ───────────────────────────────────────────────────────────

    def _find_host_item(self, ip: str) -> QTreeWidgetItem | None:
        for i in range(self.tree.topLevelItemCount()):
            item = self.tree.topLevelItem(i)
            data = item.data(0, _ROLE)
            if data and data[1] == ip:
                return item
        return None

    def _on_item_click(self, item: QTreeWidgetItem, column: int):
        data = item.data(0, _ROLE)
        if not data:
            return
        kind = data[0]
        if kind == _KIND_HOST:
            _, ip, hostname = data
            self.host_selected.emit(ip, hostname)
        elif kind == _KIND_SHARE:
            _, ip, share_name = data
            # get hostname from parent
            parent = item.parent()
            hostname = parent.data(0, _ROLE)[2] if parent else ip
            self.share_selected.emit(ip, share_name, hostname)

    def _on_context_menu(self, pos):
        item = self.tree.itemAt(pos)
        if not item:
            return
        data = item.data(0, _ROLE)
        if not data:
            return

        menu = QMenu(self)
        menu.setStyleSheet("""
            QMenu {
                background: #2c2c2e;
                color: #d4d4d4;
                border: 1px solid #48484a;
                border-radius: 6px;
                padding: 4px 0;
            }
            QMenu::item          { padding: 7px 22px; }
            QMenu::item:selected { background: #1d355755; color: #fff; }
            QMenu::separator     { height: 1px; background: #3a3a3e; margin: 4px 10px; }
        """)

        kind = data[0]
        if kind == _KIND_HOST:
            _, ip, hostname = data
            menu.addAction("Refresh shares", lambda: self.scan_requested.emit())
            menu.addSeparator()
            menu.addAction("Remove host", lambda: None)  # wired in MainWindow
        elif kind == _KIND_SHARE:
            _, ip, share_name = data
            mounted = self._mount_state.get(ip, {}).get(share_name, False)
            if not mounted:
                menu.addAction("Mount", lambda: self.share_selected.emit(ip, share_name, ""))
                menu.addAction("Mount persistent", lambda: self.share_selected.emit(ip, share_name, ""))
            else:
                menu.addAction("Unmount", lambda: self.share_selected.emit(ip, share_name, ""))

        menu.exec(self.tree.viewport().mapToGlobal(pos))
