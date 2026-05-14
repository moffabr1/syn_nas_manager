"""
Detail panel — right side of the shares view.
"""
from __future__ import annotations
from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QFrame, QHBoxLayout, QLabel, QLineEdit, QPushButton,
    QScrollArea, QVBoxLayout, QWidget,
)

from app.core import mounter


_CARD_SS = """
    QFrame#card {
        background: #2a2a2e;
        border: 1px solid #38383e;
        border-radius: 10px;
    }
"""

_ACTION_SS = """
    QPushButton {
        border-radius: 7px;
        font-size: 13px;
        padding: 8px 18px;
        font-weight: 500;
    }
    QPushButton#mount_btn {
        background: #1d3557;
        border: 1px solid #2a4f7a;
        color: #5aadff;
    }
    QPushButton#mount_btn:hover    { background: #254470; }
    QPushButton#mount_btn:disabled { background: #2a2a2e; color: #505056; border-color: #38383e; }
    QPushButton#persist_btn {
        background: #3a3a3f;
        border: 1px solid #505056;
        color: #d4d4d4;
    }
    QPushButton#persist_btn:hover    { background: #46464e; }
    QPushButton#persist_btn:disabled { background: #2a2a2e; color: #505056; border-color: #38383e; }
    QPushButton#unmount_btn {
        background: #3d1f1f;
        border: 1px solid #6b2a2a;
        color: #ff6b6b;
    }
    QPushButton#unmount_btn:hover    { background: #4e2828; }
    QPushButton#unmount_btn:disabled { background: #2a2a2e; color: #505056; border-color: #38383e; }
"""

_CREDS_BTN_SS = """
    QPushButton {
        background: #3a3a3f; border: 1px solid #505056;
        border-radius: 6px; color: #d4d4d4;
        padding: 7px 14px; font-size: 12px;
    }
    QPushButton:hover { background: #46464e; }
"""


def _label(text: str) -> QLabel:
    lbl = QLabel(text)
    lbl.setStyleSheet("color: #888; font-size: 12px;")
    return lbl


def _value(text: str, mono: bool = False, color: str = "#d4d4d4") -> QLabel:
    lbl = QLabel(text)
    style = f"color: {color}; font-size: 12px;"
    if mono:
        style += " font-family: monospace;"
    lbl.setStyleSheet(style)
    lbl.setWordWrap(True)
    lbl.setTextInteractionFlags(Qt.TextSelectableByMouse)
    return lbl


def _section_label(text: str) -> QLabel:
    lbl = QLabel(text.upper())
    lbl.setStyleSheet("color: #666; font-size: 10px; font-weight: 600; letter-spacing: 1px;")
    return lbl


def _card(parent=None) -> QFrame:
    f = QFrame(parent)
    f.setObjectName("card")
    f.setStyleSheet(_CARD_SS)
    return f


def _creds_button(label: str, ip: str, hostname: str, signal) -> QPushButton:
    btn = QPushButton(f"🔑  {label}")
    btn.setStyleSheet(_CREDS_BTN_SS)
    btn.clicked.connect(lambda: signal.emit(ip, hostname))
    return btn


class DetailPanel(QWidget):
    mount_requested            = Signal(str, str, str)
    mount_persistent_requested = Signal(str, str, str)
    unmount_requested          = Signal(str, str)
    credentials_requested      = Signal(str, str)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setStyleSheet("QWidget { background: #1c1c1e; color: #d4d4d4; }")
        self._ip         = ""
        self._share_name = ""
        self._hostname   = ""
        self._is_mounted = False
        self._build_ui()
        self._show_empty()

    def _build_ui(self):
        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)

        # Toolbar
        toolbar = QWidget()
        toolbar.setStyleSheet("QWidget { background: #242426; border-bottom: 1px solid #38383e; }")
        tb_lay = QHBoxLayout(toolbar)
        tb_lay.setContentsMargins(14, 8, 14, 8)
        tb_lay.setSpacing(8)
        toolbar.setFixedHeight(46)

        self._title_lbl = QLabel("Select a share")
        self._title_lbl.setStyleSheet(
            "font-size: 14px; font-weight: 600; color: #f0f0f0; background: transparent;"
        )
        tb_lay.addWidget(self._title_lbl)
        tb_lay.addStretch()

        self._mount_btn   = QPushButton("↳  Mount")
        self._persist_btn = QPushButton("📌  Mount Persistent")
        self._unmount_btn = QPushButton("✕  Unmount")
        for btn, obj in [
            (self._mount_btn,   "mount_btn"),
            (self._persist_btn, "persist_btn"),
            (self._unmount_btn, "unmount_btn"),
        ]:
            btn.setObjectName(obj)
            btn.setStyleSheet(_ACTION_SS)
            btn.setEnabled(False)
            tb_lay.addWidget(btn)

        self._mount_btn.clicked.connect(self._on_mount)
        self._persist_btn.clicked.connect(self._on_mount_persistent)
        self._unmount_btn.clicked.connect(self._on_unmount)

        root.addWidget(toolbar)

        # Scroll area
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.NoFrame)
        scroll.setStyleSheet("QScrollArea { background: #1c1c1e; border: none; }")

        self._content = QWidget()
        self._content.setStyleSheet("QWidget { background: #1c1c1e; }")
        self._content_layout = QVBoxLayout(self._content)
        self._content_layout.setContentsMargins(16, 16, 16, 16)
        self._content_layout.setSpacing(12)

        scroll.setWidget(self._content)
        root.addWidget(scroll, 1)

        # Status bar
        self._status_bar = QLabel("")
        self._status_bar.setStyleSheet(
            "QLabel { background: #1e1e22; color: #66666e; font-size: 12px; "
            "padding: 4px 16px; border-top: 1px solid #2e2e34; }"
        )
        root.addWidget(self._status_bar)

    # ── Public API ─────────────────────────────────────────────────────────

    def show_share(self, ip: str, share_name: str, hostname: str,
                   credentials_path: str, options: str,
                   is_mounted: bool, is_persistent: bool):
        self._ip         = ip
        self._share_name = share_name
        self._hostname   = hostname
        self._is_mounted = is_mounted

        mount_point = mounter.default_mount_point(share_name)
        fstab_entry = mounter.build_fstab_entry(
            ip, share_name, mount_point, credentials_path, options
        )

        self._title_lbl.setText(f"{share_name}  —  {hostname}")
        self._clear_content()

        # Info card
        info_card = _card()
        info_lay = QVBoxLayout(info_card)
        info_lay.setContentsMargins(14, 12, 14, 12)
        info_lay.setSpacing(6)

        rows = [
            ("Share path",  f"//{ip}/{share_name}", True,  "#d4d4d4"),
            ("Mount point", mount_point,             True,  "#d4d4d4"),
            ("Filesystem",  "cifs",                  False, "#d4d4d4"),
            ("Credentials", credentials_path or "⚠  not set — click below to set",
                            True, "#d4d4d4" if credentials_path else "#e5a050"),
            ("Status",      "● mounted" if is_mounted else "○ not mounted",
                            False, "#1D9E75" if is_mounted else "#888"),
            ("In fstab",    "yes — persistent" if is_persistent else "no",
                            False, "#1D9E75" if is_persistent else "#888"),
            ("Options",     options, True, "#d4d4d4"),
        ]
        for lbl_text, val_text, mono, color in rows:
            row = QHBoxLayout()
            row.addWidget(_label(lbl_text), 1)
            row.addWidget(_value(val_text, mono, color), 2)
            info_lay.addLayout(row)

        self._content_layout.addWidget(info_card)

        # Credentials button — always visible on share view
        self._content_layout.addWidget(
            _creds_button(
                "Set Credentials…" if not credentials_path else "Change Credentials…",
                ip, hostname, self.credentials_requested
            )
        )

        # Mount point override
        mp_card = _card()
        mp_lay = QVBoxLayout(mp_card)
        mp_lay.setContentsMargins(14, 12, 14, 12)
        mp_lay.setSpacing(6)
        mp_lay.addWidget(_section_label("Mount point"))
        self._mp_edit = QLineEdit(mount_point)
        self._mp_edit.setStyleSheet("""
            QLineEdit {
                background: #1c1c1e; border: 1px solid #38383e;
                border-radius: 6px; color: #d4d4d4;
                padding: 6px 10px; font-size: 12px; font-family: monospace;
            }
            QLineEdit:focus { border-color: #2a4f7a; }
        """)
        mp_lay.addWidget(self._mp_edit)
        self._content_layout.addWidget(mp_card)

        # Options override
        opt_card = _card()
        opt_lay = QVBoxLayout(opt_card)
        opt_lay.setContentsMargins(14, 12, 14, 12)
        opt_lay.setSpacing(6)
        opt_lay.addWidget(_section_label("Mount options"))
        self._opt_edit = QLineEdit(options)
        self._opt_edit.setStyleSheet(self._mp_edit.styleSheet())
        opt_lay.addWidget(self._opt_edit)
        self._content_layout.addWidget(opt_card)

        # fstab preview
        fstab_card = _card()
        fstab_lay = QVBoxLayout(fstab_card)
        fstab_lay.setContentsMargins(14, 12, 14, 12)
        fstab_lay.setSpacing(6)
        fstab_lay.addWidget(_section_label("fstab entry preview"))
        self._fstab_lbl = QLabel(fstab_entry)
        self._fstab_lbl.setStyleSheet(
            "background: #1c1c1e; border: 1px solid #38383e; border-radius: 6px;"
            "color: #888; font-size: 11px; font-family: monospace; padding: 10px 12px;"
        )
        self._fstab_lbl.setWordWrap(True)
        self._fstab_lbl.setTextInteractionFlags(Qt.TextSelectableByMouse)
        fstab_lay.addWidget(self._fstab_lbl)
        self._content_layout.addWidget(fstab_card)
        self._content_layout.addStretch()

        self._update_buttons(is_mounted)

    def show_host(self, ip: str, hostname: str,
                  dsm_version: str = "—", dsm_port: int = 5000,
                  has_creds: bool = False):
        self._ip         = ip
        self._share_name = ""
        self._hostname   = hostname
        self._title_lbl.setText(f"{hostname}  ({ip})")
        self._clear_content()

        card = _card()
        lay = QVBoxLayout(card)
        lay.setContentsMargins(14, 12, 14, 12)
        lay.setSpacing(8)

        rows = [
            ("Hostname",    hostname,     False, "#d4d4d4"),
            ("IP address",  ip,           True,  "#d4d4d4"),
            ("DSM version", dsm_version or "—", False,
             "#1D9E75" if dsm_version and dsm_version != "—" else "#555"),
            ("DSM port",    str(dsm_port), False, "#d4d4d4"),
            ("Credentials", "✓ set" if has_creds else "not set",
             False, "#1D9E75" if has_creds else "#e5a050"),
        ]
        for lbl_text, val_text, mono, color in rows:
            row = QHBoxLayout()
            row.addWidget(_label(lbl_text), 1)
            row.addWidget(_value(val_text, mono, color), 2)
            lay.addLayout(row)

        self._content_layout.addWidget(card)

        # Credentials button
        self._content_layout.addWidget(
            _creds_button(
                "Change Credentials…" if has_creds else "Set Credentials…",
                ip, hostname, self.credentials_requested
            )
        )

        tip = QLabel("Select a share in the sidebar to mount it.")
        tip.setStyleSheet("color: #555; font-size: 12px; padding: 4px 0;")
        self._content_layout.addWidget(tip)
        self._content_layout.addStretch()

        self._update_buttons(False, host_mode=True)

    def set_status(self, msg: str):
        self._status_bar.setText(msg)

    def update_mount_state(self, mounted: bool):
        self._is_mounted = mounted
        self._update_buttons(mounted)

    # ── Internal ───────────────────────────────────────────────────────────

    def _clear_content(self):
        while self._content_layout.count():
            item = self._content_layout.takeAt(0)
            if item.widget():
                item.widget().deleteLater()

    def _show_empty(self):
        self._clear_content()
        lbl = QLabel("Select a NAS or share from the sidebar")
        lbl.setStyleSheet("color: #555; font-size: 13px;")
        lbl.setAlignment(Qt.AlignCenter)
        self._content_layout.addStretch()
        self._content_layout.addWidget(lbl, alignment=Qt.AlignCenter)
        self._content_layout.addStretch()

    def _update_buttons(self, mounted: bool, host_mode: bool = False):
        if host_mode or not self._share_name:
            self._mount_btn.setEnabled(False)
            self._persist_btn.setEnabled(False)
            self._unmount_btn.setEnabled(False)
            return
        self._mount_btn.setEnabled(not mounted)
        self._persist_btn.setEnabled(not mounted)
        self._unmount_btn.setEnabled(mounted)

    def _current_mount_point(self) -> str:
        if hasattr(self, "_mp_edit"):
            return self._mp_edit.text().strip()
        return mounter.default_mount_point(self._share_name)

    def _on_mount(self):
        self.mount_requested.emit(self._ip, self._share_name, self._current_mount_point())

    def _on_mount_persistent(self):
        self.mount_persistent_requested.emit(
            self._ip, self._share_name, self._current_mount_point()
        )

    def _on_unmount(self):
        self.unmount_requested.emit(self._ip, self._share_name)
