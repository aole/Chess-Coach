"""Shared Qt palette and widget styles for Chess Coach."""

from pathlib import Path

from PyQt5.QtGui import QColor, QPalette


def apply_dark_theme(app):
    app.setStyle("Fusion")
    font = app.font()
    font.setPointSize(10)
    app.setFont(font)
    palette = QPalette()
    for role, color in {
        QPalette.Window: "#10151e",
        QPalette.Base: "#191f2b",
        QPalette.AlternateBase: "#1e2634",
        QPalette.Button: "#293547",
        QPalette.WindowText: "#e6edf6",
        QPalette.Text: "#e6edf6",
        QPalette.ButtonText: "#e6edf6",
        QPalette.PlaceholderText: "#9dacc0",
        QPalette.Highlight: "#215953",
        QPalette.HighlightedText: "#f1fffc",
        QPalette.Link: "#61decb",
        QPalette.ToolTipBase: "#293547",
        QPalette.ToolTipText: "#e6edf6",
        QPalette.Mid: "#39465a",
        QPalette.Light: "#48566b",
        QPalette.Dark: "#111722",
    }.items():
        palette.setColor(role, QColor(color))
    for role in (QPalette.WindowText, QPalette.Text, QPalette.ButtonText):
        palette.setColor(QPalette.Disabled, role, QColor("#8593a8"))
    app.setPalette(palette)
    close_icon = Path(__file__).resolve().parent / "images" / "close.svg"
    app.setStyleSheet(STYLE.replace("@closeIcon", close_icon.as_posix()))


STYLE = """
QMenuBar, QMenu, QStatusBar { background: #191f2b; }
QMenuBar { padding: 3px 8px; }
QMenuBar::item { padding: 5px 12px; border-radius: 4px; }
QMenu { padding: 5px; border: 1px solid #39465a; }
QMenu::item { padding: 7px 28px 7px 14px; border-radius: 4px; }
QMenuBar::item:selected, QMenu::item:selected { background: #215953; }
QStatusBar { color: #afbdd1; padding: 2px 8px; }
QTabWidget::pane { border: none; top: 0; }
QTabBar::tab {
    color: #afbdd1; padding: 9px 16px; margin-right: 4px;
    border-bottom: 2px solid transparent;
    border-top-left-radius: 6px; border-top-right-radius: 6px;
}
QTabBar::tab:hover { background: #222c3b; color: #ffffff; }
QTabBar::tab:selected { background: #191f2b; color: #61decb; border-bottom-color: #61decb; }
QTabBar::close-button { image: url("@closeIcon"); width: 16px; height: 16px; }
QTabBar::close-button:hover { background: #49566b; border-radius: 4px; }
QListWidget, QTableWidget, QPlainTextEdit, QLineEdit {
    background: #191f2b; border: 1px solid #303b4d; border-radius: 8px;
    padding: 5px; selection-background-color: #215953; selection-color: #f1fffc;
}
QPlainTextEdit:focus, QLineEdit:focus, QTableWidget:focus, QListWidget:focus {
    border-color: #52bcaf;
}
QListWidget::item { padding: 7px 10px; border-radius: 4px; }
QListWidget#messages::item { padding: 4px 8px; }
QListWidget#checklist { padding: 5px 13px; }
QListWidget#checklist::item { padding: 4px 0; }
QListWidget#messages { color: #b6c4d8; }
QListWidget::item:hover, QTableWidget::item:hover { background: #293547; }
QListWidget::item:selected, QTableWidget::item:selected { background: #215953; color: #f1fffc; }
QHeaderView::section {
    background: #242e3f; color: #c6d3e5; padding: 6px; border: none;
}
QLabel[heading="true"] { font-weight: 600; color: #61decb; padding: 4px 2px; }
QLabel#moves { background: #191f2b; border-radius: 8px; padding: 10px; }
QPushButton {
    background: #293547; border: 1px solid #405069; border-radius: 6px;
    padding: 7px 13px; font-weight: 600;
}
QPushButton:hover { background: #37485f; }
QPushButton:pressed { background: #1e2939; }
QPushButton#primary:enabled { background: #61decb; color: #0d2324; border-color: #61decb; }
QPushButton#primary:hover { background: #8debdc; }
QPushButton#primary:pressed { background: #49bfad; }
QPushButton:focus, QPushButton#primary:focus { border-color: #ffffff; }
QScrollBar { background: transparent; border: none; }
QScrollBar:vertical { width: 10px; }
QScrollBar:horizontal { height: 10px; }
QScrollBar::handle { background: #46546a; border-radius: 4px; }
QScrollBar::handle:vertical { min-height: 28px; }
QScrollBar::handle:horizontal { min-width: 28px; }
QScrollBar::handle:hover { background: #72859e; }
QScrollBar::add-line, QScrollBar::sub-line { width: 0; height: 0; }
QScrollBar::add-page, QScrollBar::sub-page { background: transparent; }
"""
