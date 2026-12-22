"""
sushi-bee GUI package — PyQt6 tabbed interface for audio sync offset tools.

Launch with::

    python -m sushibee.gui
    sushibee-gui
"""

from __future__ import annotations

__all__ = ["main"]


def main() -> None:
    """Entry point for the GUI application."""
    import sys

    from PyQt6.QtWidgets import QApplication

    from sushibee.gui.main_window import MainWindow
    from sushibee.gui.styles import apply_dark_theme

    app = QApplication(sys.argv)
    app.setApplicationName("sushi-bee")
    app.setApplicationVersion("0.1.0")

    apply_dark_theme(app)

    window = MainWindow()
    window.show()

    sys.exit(app.exec())


if __name__ == "__main__":
    main()
