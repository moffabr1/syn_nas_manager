"""
Credentials dialog — saves to ~/.config/nas_manager/credentials/<hostname>
chmod 600, user-owned. No root required.
"""
from __future__ import annotations
from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QDialog, QDialogButtonBox, QFormLayout, QLabel,
    QLineEdit, QMessageBox, QVBoxLayout,
)

from app.core.mounter import write_user_credentials, user_creds_path


_SS = """
    QDialog { background: #2c2c2e; }
    QLabel  { color: #c8c8c8; font-size: 13px; }
    QLineEdit {
        background: #1c1c1e; border: 1px solid #48484a;
        border-radius: 6px; color: #d4d4d4;
        padding: 7px 10px; font-size: 13px;
    }
    QLineEdit:focus { border-color: #2a4f7a; }
    QDialogButtonBox QPushButton {
        background: #3a3a3f; border: 1px solid #505056;
        border-radius: 6px; color: #d4d4d4;
        padding: 7px 18px; font-size: 13px;
    }
    QDialogButtonBox QPushButton:hover { background: #46464e; }
"""


class CredentialsDialog(QDialog):
    def __init__(self, hostname: str, ip: str, parent=None):
        super().__init__(parent)
        self._hostname         = hostname
        self._ip               = ip
        self._credentials_path = ""
        self.setWindowTitle(f"Credentials — {hostname}")
        self.setModal(True)
        self.setMinimumWidth(440)
        self.setStyleSheet(_SS)
        self._build_ui()

    def _build_ui(self):
        lay = QVBoxLayout(self)
        lay.setSpacing(16)
        lay.setContentsMargins(20, 20, 20, 20)

        creds_path = user_creds_path(self._hostname)
        info = QLabel(
            f"Enter credentials for <b>{self._hostname}</b> ({self._ip}).<br><br>"
            f"Saved to <code>{creds_path}</code><br>"
            f"with <code>chmod 600</code> — readable only by you."
        )
        info.setWordWrap(True)
        info.setTextFormat(Qt.RichText)
        info.setStyleSheet("color: #aaa; font-size: 12px;")
        lay.addWidget(info)

        form = QFormLayout()
        form.setSpacing(10)

        self._user_edit = QLineEdit()
        self._user_edit.setPlaceholderText("e.g. admin")
        form.addRow("Username:", self._user_edit)

        self._pass_edit = QLineEdit()
        self._pass_edit.setEchoMode(QLineEdit.Password)
        self._pass_edit.setPlaceholderText("NAS password")
        form.addRow("Password:", self._pass_edit)

        lay.addLayout(form)

        btns = QDialogButtonBox(QDialogButtonBox.Cancel)
        save_btn = btns.addButton("Save", QDialogButtonBox.AcceptRole)
        save_btn.setStyleSheet(
            "background: #1d3557; border-color: #2a4f7a; color: #5aadff;"
        )
        btns.rejected.connect(self.reject)
        btns.accepted.connect(self._save)
        lay.addWidget(btns)

    def _save(self):
        username = self._user_edit.text().strip()
        password = self._pass_edit.text()
        if not username:
            QMessageBox.warning(self, "Missing username",
                                "Please enter a username.")
            return

        ok, creds_path, err = write_user_credentials(
            self._hostname, username, password
        )
        if ok:
            self._credentials_path = creds_path
            self.accept()
        else:
            QMessageBox.critical(self, "Failed to save credentials",
                                 f"Could not write credentials file:\n\n{err}")

    @property
    def credentials_path(self) -> str:
        return self._credentials_path
