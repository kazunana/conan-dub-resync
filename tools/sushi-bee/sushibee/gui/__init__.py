"""
sushi-bee GUI package — PyQt6 tabbed interface for audio sync offset tools.

PyQt6 is an optional dependency; importing ``sushibee`` or ``sushibee.gui``
works in headless environments (e.g. batch servers without Qt installed).

Launch with::

    python -m sushibee.gui
    sushibee-gui
"""

from __future__ import annotations

import importlib.metadata
import importlib.util
import sys
from typing import Optional, Sequence

__all__ = ["main", "is_pyqt6_available", "MISSING_PYQT6_MESSAGE"]

MISSING_PYQT6_MESSAGE = (
    "Error: PyQt6 is required to launch the sushi-bee GUI, but it is not installed.\n"
    "Install the optional GUI dependency with:\n"
    "  pip install 'sushi-bee[gui]'   # or: uv pip install PyQt6\n"
    "On headless servers, use the CLI entrypoint `sushibee` instead."
)


def is_pyqt6_available() -> bool:
    """Return True if PyQt6 is importable in the current Python environment."""
    return importlib.util.find_spec("PyQt6") is not None


def _get_app_version() -> str:
    """Return installed sushi-bee package version with a safe fallback."""
    try:
        return importlib.metadata.version("sushi-bee")
    except importlib.metadata.PackageNotFoundError:
        return "0.2.0"


def main(argv: Optional[Sequence[str]] = None) -> None:
    """Entry point for the GUI application."""
    try:
        from PyQt6.QtWidgets import QApplication
        from sushibee.gui.main_window import MainWindow
        from sushibee.gui.styles import apply_dark_theme
    except ImportError as exc:
        missing_name = getattr(exc, "name", "") or ""
        if missing_name == "PyQt6" or missing_name.startswith("PyQt6.") or "PyQt6" in str(exc):
            print(MISSING_PYQT6_MESSAGE, file=sys.stderr)
            raise SystemExit(1) from None
        raise

    app = QApplication(list(argv) if argv is not None else sys.argv)
    app.setApplicationName("sushi-bee")
    app.setApplicationVersion(_get_app_version())

    apply_dark_theme(app)

    window = MainWindow()
    window.show()

    sys.exit(app.exec())


if __name__ == "__main__":
    main()
