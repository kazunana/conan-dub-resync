"""
QSS stylesheet for the sushi-bee GUI.

Dark theme with cyberpunk cyan accents and monospace + CJK fallback fonts.
"""

from __future__ import annotations

from PyQt6.QtGui import QColor, QFont, QPalette
from PyQt6.QtWidgets import QApplication

# ── Color palette ──────────────────────────────────────────────────────────

BG_DARK = "#0a0e14"
BG_PANEL = "#0d1117"
BG_INPUT = "#161b22"
BG_HOVER = "#1c2333"
BG_BUTTON = "#1a2332"
BG_BUTTON_HOVER = "#243447"

CYAN = "#00f0ff"
CYAN_DIM = "#00a0b0"
CYAN_DARK = "#006874"

TEXT_PRIMARY = "#c9d1d9"
TEXT_SECONDARY = "#8b949e"
TEXT_DIM = "#484f58"

BORDER = "#30363d"
BORDER_FOCUS = "#00f0ff"

SUCCESS = "#39d353"
WARNING = "#d29922"
ERROR = "#f85149"
ERROR_BG = "#2c1618"

FONT_STACK = (
    '"JetBrains Mono", "Fira Code", "SF Mono", "Menlo", "Consolas", '
    '"PingFang SC", "Hiragino Sans GB", "Microsoft YaHei", "Noto Sans CJK SC", monospace'
)


# ── Main QSS ───────────────────────────────────────────────────────────────

QSS = f"""
/* ── Global ─────────────────────────────────────────────────────── */

QWidget {{
    background-color: {BG_DARK};
    color: {TEXT_PRIMARY};
    font-family: {FONT_STACK};
    font-size: 13px;
}}

QMainWindow {{
    background-color: {BG_DARK};
}}

/* ── Status bar ────────────────────────────────────────────────── */

QStatusBar {{
    background-color: {BG_PANEL};
    color: {CYAN};
    border-top: 1px solid {BORDER};
    font-size: 12px;
}}

/* ── Tabs ──────────────────────────────────────────────────────── */

QTabWidget::pane {{
    border: 1px solid {BORDER};
    border-radius: 4px;
    background-color: {BG_PANEL};
    top: -1px;
}}

QTabBar {{
    background-color: {BG_DARK};
}}

QTabBar::tab {{
    background-color: {BG_PANEL};
    color: {TEXT_SECONDARY};
    border: 1px solid {BORDER};
    border-bottom: none;
    border-top-left-radius: 4px;
    border-top-right-radius: 4px;
    padding: 8px 20px;
    margin-right: 2px;
    font-size: 12px;
    font-weight: bold;
}}

QTabBar::tab:selected {{
    background-color: {BG_DARK};
    color: {CYAN};
    border-color: {CYAN_DARK};
    border-bottom: 2px solid {CYAN};
}}

QTabBar::tab:hover:!selected {{
    background-color: {BG_HOVER};
    color: {TEXT_PRIMARY};
}}

/* ── Buttons ───────────────────────────────────────────────────── */

QPushButton {{
    background-color: {BG_BUTTON};
    color: {TEXT_PRIMARY};
    border: 1px solid {BORDER};
    border-radius: 4px;
    padding: 6px 16px;
    font-size: 12px;
    min-height: 20px;
}}

QPushButton:hover {{
    background-color: {BG_BUTTON_HOVER};
    border-color: {CYAN_DIM};
    color: {CYAN};
}}

QPushButton:pressed {{
    background-color: {CYAN_DARK};
    color: {BG_DARK};
}}

QPushButton:disabled {{
    background-color: {BG_PANEL};
    color: {TEXT_DIM};
    border-color: {BORDER};
}}

QPushButton#primaryButton {{
    background-color: {CYAN_DARK};
    color: {CYAN};
    border: 1px solid {CYAN};
    font-weight: bold;
}}

QPushButton#primaryButton:hover {{
    background-color: {CYAN_DIM};
    color: {BG_DARK};
}}

QPushButton#primaryButton:disabled {{
    background-color: {BG_PANEL};
    color: {TEXT_DIM};
    border-color: {BORDER};
}}

QPushButton#cancelButton {{
    background-color: {ERROR_BG};
    color: {ERROR};
    border: 1px solid {ERROR};
    font-weight: bold;
}}

QPushButton#cancelButton:hover {{
    background-color: {ERROR};
    color: {BG_DARK};
}}

QPushButton#cancelButton:disabled {{
    background-color: {BG_PANEL};
    color: {TEXT_DIM};
    border-color: {BORDER};
}}

/* ── Input fields ──────────────────────────────────────────────── */

QLineEdit {{
    background-color: {BG_INPUT};
    color: {TEXT_PRIMARY};
    border: 1px solid {BORDER};
    border-radius: 4px;
    padding: 5px 8px;
    selection-background-color: {CYAN_DARK};
}}

QLineEdit:focus {{
    border: 1px solid {BORDER_FOCUS};
}}

QLineEdit:disabled {{
    background-color: {BG_PANEL};
    color: {TEXT_DIM};
}}

QSpinBox, QDoubleSpinBox {{
    background-color: {BG_INPUT};
    color: {TEXT_PRIMARY};
    border: 1px solid {BORDER};
    border-radius: 4px;
    padding: 4px 6px;
}}

QSpinBox:focus, QDoubleSpinBox:focus {{
    border: 1px solid {BORDER_FOCUS};
}}

QComboBox {{
    background-color: {BG_INPUT};
    color: {TEXT_PRIMARY};
    border: 1px solid {BORDER};
    border-radius: 4px;
    padding: 4px 8px;
    min-width: 80px;
}}

QComboBox:hover {{
    border-color: {CYAN_DIM};
}}

QComboBox::drop-down {{
    border: none;
    width: 20px;
}}

QComboBox QAbstractItemView {{
    background-color: {BG_INPUT};
    color: {TEXT_PRIMARY};
    border: 1px solid {BORDER};
    selection-background-color: {CYAN_DARK};
    selection-color: {CYAN};
    outline: none;
}}

/* ── Text areas ────────────────────────────────────────────────── */

QTextEdit {{
    background-color: #080b10;
    color: {TEXT_PRIMARY};
    border: 1px solid {BORDER};
    border-radius: 4px;
    font-family: {FONT_STACK};
    font-size: 12px;
    padding: 4px;
}}

QTextEdit:read-only {{
    background-color: #050709;
}}

/* ── Labels ────────────────────────────────────────────────────── */

QLabel {{
    color: {TEXT_PRIMARY};
    background: transparent;
}}

QLabel#sectionTitle {{
    color: {CYAN};
    font-size: 14px;
    font-weight: bold;
    padding: 4px 0;
}}

QLabel#hintLabel {{
    color: {TEXT_SECONDARY};
    font-size: 11px;
}}

/* ── Progress bar ──────────────────────────────────────────────── */

QProgressBar {{
    background-color: {BG_INPUT};
    border: 1px solid {BORDER};
    border-radius: 4px;
    text-align: center;
    color: {TEXT_PRIMARY};
    font-size: 11px;
    min-height: 22px;
}}

QProgressBar::chunk {{
    background-color: {CYAN_DARK};
    border-radius: 3px;
}}

QProgressBar::chunk:hover {{
    background-color: {CYAN_DIM};
}}

/* ── Group box ─────────────────────────────────────────────────── */

QGroupBox {{
    border: 1px solid {BORDER};
    border-radius: 4px;
    margin-top: 12px;
    padding-top: 8px;
    font-weight: bold;
    color: {TEXT_SECONDARY};
}}

QGroupBox::title {{
    subcontrol-origin: margin;
    left: 10px;
    padding: 0 5px;
    color: {CYAN_DIM};
}}

/* ── Scroll bar ────────────────────────────────────────────────── */

QScrollBar:vertical {{
    background: {BG_DARK};
    width: 10px;
    border: none;
}}

QScrollBar::handle:vertical {{
    background: {BORDER};
    border-radius: 5px;
    min-height: 30px;
}}

QScrollBar::handle:vertical:hover {{
    background: {CYAN_DIM};
}}

QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {{
    height: 0;
}}

QScrollBar:horizontal {{
    background: {BG_DARK};
    height: 10px;
    border: none;
}}

QScrollBar::handle:horizontal {{
    background: {BORDER};
    border-radius: 5px;
    min-width: 30px;
}}

QScrollBar::handle:horizontal:hover {{
    background: {CYAN_DIM};
}}

QScrollBar::add-line:horizontal, QScrollBar::sub-line:horizontal {{
    width: 0;
}}

/* ── Check box ─────────────────────────────────────────────────── */

QCheckBox {{
    color: {TEXT_PRIMARY};
    spacing: 8px;
    background: transparent;
}}

QCheckBox::indicator {{
    width: 16px;
    height: 16px;
    border: 1px solid {BORDER};
    border-radius: 3px;
    background-color: {BG_INPUT};
}}

QCheckBox::indicator:checked {{
    background-color: {CYAN_DARK};
    border-color: {CYAN};
}}

QCheckBox::indicator:hover {{
    border-color: {CYAN_DIM};
}}

/* ── Tool tip ──────────────────────────────────────────────────── */

QToolTip {{
    background-color: {BG_PANEL};
    color: {TEXT_PRIMARY};
    border: 1px solid {CYAN_DARK};
    border-radius: 4px;
    padding: 4px 8px;
    font-size: 11px;
}}
"""


def apply_dark_theme(app: QApplication) -> None:
    """Apply the dark cyberpunk theme to the application."""
    # Set QPalette as a fallback for native widgets
    palette = QPalette()
    palette.setColor(QPalette.ColorRole.Window, QColor(BG_DARK))
    palette.setColor(QPalette.ColorRole.WindowText, QColor(TEXT_PRIMARY))
    palette.setColor(QPalette.ColorRole.Base, QColor(BG_INPUT))
    palette.setColor(QPalette.ColorRole.AlternateBase, QColor(BG_PANEL))
    palette.setColor(QPalette.ColorRole.Text, QColor(TEXT_PRIMARY))
    palette.setColor(QPalette.ColorRole.Button, QColor(BG_BUTTON))
    palette.setColor(QPalette.ColorRole.ButtonText, QColor(TEXT_PRIMARY))
    palette.setColor(QPalette.ColorRole.Highlight, QColor(CYAN_DARK))
    palette.setColor(QPalette.ColorRole.HighlightedText, QColor(CYAN))
    palette.setColor(QPalette.ColorRole.ToolTipBase, QColor(BG_PANEL))
    palette.setColor(QPalette.ColorRole.ToolTipText, QColor(TEXT_PRIMARY))
    palette.setColor(QPalette.ColorRole.PlaceholderText, QColor(TEXT_DIM))
    app.setPalette(palette)

    # Apply QSS stylesheet
    app.setStyleSheet(QSS)

    # Set default font with CJK-friendly fallbacks
    font = QFont("JetBrains Mono", 11)
    fallback_fonts = [
        "Fira Code",
        "SF Mono",
        "Menlo",
        "Consolas",
        "PingFang SC",
        "Hiragino Sans GB",
        "Microsoft YaHei",
        "Noto Sans CJK SC",
        "Courier New",
    ]
    QFont.insertSubstitutions("JetBrains Mono", fallback_fonts)
    app.setFont(font)
