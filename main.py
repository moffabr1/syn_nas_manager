"""
NAS Manager — main entry point
"""
import sys
import os
import traceback

# Ensure we always run from the project directory regardless of how we're launched
os.chdir(os.path.dirname(os.path.abspath(__file__)))
from PySide6.QtWidgets import QApplication
from PySide6.QtCore import Qt, qInstallMessageHandler, QtMsgType
from app.ui.main_window import MainWindow


def _qt_message_handler(mode, context, message):
    """Print all Qt warnings/errors to terminal."""
    prefix = {
        QtMsgType.QtDebugMsg:    "Qt DEBUG",
        QtMsgType.QtInfoMsg:     "Qt INFO",
        QtMsgType.QtWarningMsg:  "Qt WARNING",
        QtMsgType.QtCriticalMsg: "Qt CRITICAL",
        QtMsgType.QtFatalMsg:    "Qt FATAL",
    }.get(mode, "Qt")
    print(f"[{prefix}] {message}", file=sys.stderr)


def _exception_hook(exc_type, exc_value, exc_tb):
    """Print uncaught exceptions to terminal instead of silently dying."""
    print("\n=== UNCAUGHT EXCEPTION ===", file=sys.stderr)
    traceback.print_exception(exc_type, exc_value, exc_tb)
    print("==========================\n", file=sys.stderr)


def main():
    # Install handlers before anything else
    sys.excepthook = _exception_hook
    qInstallMessageHandler(_qt_message_handler)

    app = QApplication(sys.argv)
    app.setApplicationName("Synology NAS Manager")
    app.setStyle("Fusion")

    # Dark palette to match Photo Organizer
    from PySide6.QtGui import QPalette, QColor
    palette = QPalette()
    palette.setColor(QPalette.Window,          QColor("#1c1c1e"))
    palette.setColor(QPalette.WindowText,      QColor("#d4d4d4"))
    palette.setColor(QPalette.Base,            QColor("#242426"))
    palette.setColor(QPalette.AlternateBase,   QColor("#2a2a2e"))
    palette.setColor(QPalette.Text,            QColor("#d4d4d4"))
    palette.setColor(QPalette.Button,          QColor("#3a3a3f"))
    palette.setColor(QPalette.ButtonText,      QColor("#d4d4d4"))
    palette.setColor(QPalette.Highlight,       QColor("#0a84ff"))
    palette.setColor(QPalette.HighlightedText, QColor("#ffffff"))
    palette.setColor(QPalette.Link,            QColor("#0a84ff"))
    palette.setColor(QPalette.ToolTipBase,     QColor("#2c2c2e"))
    palette.setColor(QPalette.ToolTipText,     QColor("#d4d4d4"))
    app.setPalette(palette)

    window = MainWindow()
    window.show()
    sys.exit(app.exec())


if __name__ == "__main__":
    main()
