"""
Icon sidebar — thin vertical bar on the far left.
Each button represents a top-level section.
Matches the Photo Organizer's dark style.
"""
from __future__ import annotations
from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import QWidget, QVBoxLayout, QPushButton, QFrame


SECTIONS = [
    ("shares",  "🖧",  "Shares"),
    ("storage", "💾",  "Storage"),
    ("backup",  "📦",  "Backup"),
    None,  # divider
    ("docker",  "🐳",  "Docker"),
    ("pkgs",    "📋",  "Packages"),
    None,
    ("files",   "📂",  "Files"),
    ("users",   "👥",  "Users"),
]

ENABLED = {"shares"}   # only shares is built for v1

_BTN_SS = """
    QPushButton {{
        background: transparent;
        border: none;
        border-radius: 8px;
        color: {color};
        font-size: 18px;
        padding: 0;
    }}
    QPushButton:hover  {{ background: #2e2e32; }}
    QPushButton:checked {{ background: #1d3557; color: #5aadff; }}
"""


class IconSidebar(QWidget):
    section_changed = Signal(str)   # section key

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setFixedWidth(52)
        self.setStyleSheet("QWidget { background: #1e1e20; border-right: 1px solid #2e2e32; }")
        self._buttons: dict[str, QPushButton] = {}
        self._build()

    def _build(self):
        layout = QVBoxLayout(self)
        layout.setContentsMargins(8, 10, 8, 10)
        layout.setSpacing(2)

        for item in SECTIONS:
            if item is None:
                sep = QFrame()
                sep.setFrameShape(QFrame.HLine)
                sep.setStyleSheet("color: #38383e; margin: 4px 0;")
                layout.addWidget(sep)
                continue

            key, icon, tooltip = item
            enabled = key in ENABLED
            color = "#c8c8c8" if enabled else "#505056"
            btn = QPushButton(icon)
            btn.setFixedSize(36, 36)
            btn.setToolTip(tooltip)
            btn.setCheckable(True)
            btn.setEnabled(enabled)
            btn.setStyleSheet(_BTN_SS.format(color=color))
            if key == "shares":
                btn.setChecked(True)
            btn.clicked.connect(lambda checked, k=key: self._on_click(k))
            layout.addWidget(btn, alignment=Qt.AlignHCenter)
            self._buttons[key] = btn

        layout.addStretch()

        # Settings at bottom
        settings_btn = QPushButton("⚙")
        settings_btn.setFixedSize(36, 36)
        settings_btn.setToolTip("Settings")
        settings_btn.setStyleSheet(_BTN_SS.format(color="#888"))
        layout.addWidget(settings_btn, alignment=Qt.AlignHCenter)

    def _on_click(self, key: str):
        for k, btn in self._buttons.items():
            btn.setChecked(k == key)
        self.section_changed.emit(key)
