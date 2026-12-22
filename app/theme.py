"""Единая тёмная тема AutoCut AI."""

from paths import resource_path

BG = "#080B12"
PANEL = "#111622"
PANEL_2 = "#151C2B"
PANEL_3 = "#1A2235"
BORDER = "#232D44"
TEXT = "#E9EDF7"
MUTED = "#8D99B8"
ACCENT = "#8B5CF6"
ACCENT_2 = "#22D3EE"
SUCCESS = "#34D399"
WARNING = "#FBBF24"
DANGER = "#FB7185"

STYLE = """
QWidget {
    background: transparent;
    color: #E9EDF7;
    font-family: "Segoe UI", "Inter", "Noto Sans";
    font-size: 13px;
}
QMainWindow, QDialog {
    background-color: #080B12;
}
QWidget#root {
    background: qradialgradient(
        cx: 0.12, cy: 0.05, radius: 1.15,
        fx: 0.12, fy: 0.05,
        stop: 0 rgba(76, 29, 149, 70),
        stop: 0.35 rgba(11, 15, 26, 0),
        stop: 1 rgba(8, 11, 18, 0)
    );
}
QFrame#headerCard {
    background: qlineargradient(
        x1: 0, y1: 0, x2: 1, y2: 0,
        stop: 0 #15112B, stop: 0.55 #121A30, stop: 1 #0E1C2B
    );
    border: 1px solid #2B2A4D;
    border-radius: 18px;
}
QFrame#panel, QFrame#mediaPanel, QFrame#sidePanel {
    background-color: #111622;
    border: 1px solid #232D44;
    border-radius: 16px;
}
QFrame#playerCard {
    background: qlineargradient(
        x1: 0, y1: 0, x2: 0.4, y2: 1,
        stop: 0 #101828, stop: 1 #0A0E18
    );
    border: 1px solid #24304C;
    border-radius: 18px;
}
QLabel {
    background: transparent;
}
QLabel#logo {
    color: #F6F3FF;
    font-size: 26px;
    font-weight: 800;
}
QLabel#logoMark {
    color: #C4B5FD;
    font-size: 28px;
    font-weight: 800;
}
QLabel#logoBadge {
    color: #E9E1FF;
    background-color: #2A1F55;
    border: 1px solid #51408F;
    border-radius: 14px;
    font-size: 24px;
    font-weight: 800;
}
QLabel#counterPill {
    color: #C4B5FD;
    background-color: #241C46;
    border: 1px solid #463A7D;
    border-radius: 9px;
    padding: 2px 8px;
    font-size: 11px;
    font-weight: 700;
}
QLabel#tagline {
    color: #8D99B8;
    font-size: 11px;
    font-weight: 600;
}
QLabel#versionPill {
    color: #DDD6FE;
    background-color: #241C46;
    border: 1px solid #463A7D;
    border-radius: 10px;
    padding: 4px 10px;
    font-size: 11px;
    font-weight: 700;
}
QLabel#title {
    color: #F1F3FA;
    font-size: 16px;
    font-weight: 700;
}
QLabel#eyebrow {
    color: #8B97B6;
    font-size: 11px;
    font-weight: 700;
}
QLabel#muted {
    color: #8D99B8;
}
QLabel#playerTitle {
    color: #F3F5FC;
    font-size: 15px;
    font-weight: 700;
}
QLabel#timeLabel {
    color: #C9D3EA;
    font-family: "Cascadia Mono", "Consolas", "JetBrains Mono", monospace;
    font-size: 12px;
}
QTextEdit#chatView {
    background-color: #0E1422;
    border: 1px solid #222E48;
    border-radius: 12px;
    padding: 12px;
    font-size: 13px;
    line-height: 1.4;
}
QTextEdit#promptEdit {
    background-color: #141C2E;
    border: 1px solid #2C3A5B;
    border-radius: 12px;
    padding: 10px;
}
QLabel#infoCard {
    background-color: #151D30;
    border: 1px solid #2A3654;
    border-radius: 12px;
    padding: 10px;
    color: #C7D2EE;
}
QLabel#statistics {
    background-color: #151D30;
    border: 1px solid #2A3654;
    border-radius: 10px;
    padding: 8px;
    color: #C7D2EE;
}
QLabel#videoPlaceholder {
    color: #6D7A9C;
    font-size: 15px;
    font-weight: 600;
}
QLabel#statusPill {
    color: #A7F3D0;
    background-color: #10291F;
    border: 1px solid #1F5D45;
    border-radius: 10px;
    padding: 3px 9px;
    font-size: 11px;
    font-weight: 700;
}
QPushButton {
    background-color: #1A2235;
    color: #E9EDF7;
    border: 1px solid #2B3754;
    border-radius: 10px;
    padding: 9px 14px;
    font-weight: 600;
}
QPushButton:hover {
    background-color: #222D45;
    border-color: #5B6FA8;
}
QPushButton:pressed {
    background-color: #2C3A59;
}
QPushButton:disabled {
    color: #59617A;
    background-color: #141A27;
    border-color: #1D2537;
}
QPushButton#primary {
    background: qlineargradient(
        x1: 0, y1: 0, x2: 1, y2: 1,
        stop: 0 #A78BFA, stop: 0.5 #8B5CF6, stop: 1 #6D28D9
    );
    color: white;
    border: 1px solid #B49CFF;
    font-weight: 700;
}
QPushButton#primary:hover {
    background: qlineargradient(
        x1: 0, y1: 0, x2: 1, y2: 1,
        stop: 0 #BCA5FF, stop: 0.5 #9E78FF, stop: 1 #7C3AED
    );
}
QPushButton#primary:pressed {
    background: #6D28D9;
}
QPushButton#ghost {
    background-color: transparent;
    border: 1px solid #2B3754;
    color: #C8D2EA;
}
QPushButton#danger {
    background-color: #3A1826;
    border: 1px solid #7F2942;
    color: #FFD5DE;
    font-weight: 700;
}
QPushButton#danger:hover {
    background-color: #512035;
    border-color: #B43A5B;
}
QPushButton#iconButton {
    background-color: #182135;
    border: 1px solid #2A3753;
    border-radius: 12px;
    padding: 0;
    color: #E5E9F5;
    font-size: 14px;
    font-weight: 700;
}
QPushButton#iconButton:hover {
    background-color: #243250;
    border-color: #6076B5;
}
QPushButton#playButton {
    background: qlineargradient(
        x1: 0, y1: 0, x2: 1, y2: 1,
        stop: 0 #B39BFF, stop: 1 #7C3AED
    );
    border: 1px solid #C4B5FD;
    border-radius: 24px;
    color: white;
    font-size: 18px;
    font-weight: 800;
    padding: 0;
}
QPushButton#playButton:hover {
    background: #A78BFA;
}
QLineEdit, QTextEdit, QPlainTextEdit, QListWidget, QComboBox, QSpinBox,
QDoubleSpinBox, QAbstractSpinBox {
    background-color: #151C2B;
    color: #E9EDF7;
    border: 1px solid #2A3652;
    border-radius: 10px;
    padding: 9px 10px;
    selection-background-color: #6D28D9;
    selection-color: white;
}
QLineEdit:focus, QTextEdit:focus, QPlainTextEdit:focus, QListWidget:focus,
QComboBox:focus, QSpinBox:focus, QDoubleSpinBox:focus {
    border: 1px solid #8B5CF6;
}
QComboBox::drop-down {
    border: none;
    width: 24px;
}
QComboBox QAbstractItemView {
    background-color: #151C2B;
    border: 1px solid #344265;
    selection-background-color: #4C3A91;
    outline: none;
    padding: 4px;
}
QListWidget::item {
    padding: 9px;
    border-radius: 8px;
    margin: 2px 0;
}
QListWidget::item:hover {
    background-color: #1B2539;
}
QListWidget::item:selected {
    background-color: #2C2458;
    color: #F3F0FF;
    border: 1px solid #5B47A8;
}
QTabWidget::pane {
    border: 0px;
    background: transparent;
}
QTabWidget::tab-bar {
    left: 0px;
}
QTabBar::tab {
    padding: 8px 9px;
    margin: 1px;
    background: transparent;
    color: #8D99B8;
    border-radius: 9px;
    font-weight: 600;
    font-size: 12px;
}
QTabBar::tab:hover {
    background: #182136;
    color: #DCE4F7;
}
QTabBar::tab:selected {
    background: qlineargradient(
        x1: 0, y1: 0, x2: 1, y2: 1,
        stop: 0 #8B5CF6, stop: 1 #5B21B6
    );
    color: white;
}
QSlider::groove:horizontal {
    height: 5px;
    background: #273149;
    border-radius: 2px;
}
QSlider::sub-page:horizontal {
    background: #8B5CF6;
    border-radius: 2px;
}
QSlider::handle:horizontal {
    background: #E9E1FF;
    border: 2px solid #8B5CF6;
    width: 13px;
    height: 13px;
    margin: -6px 0;
    border-radius: 7px;
}
QSlider::handle:horizontal:hover {
    background: white;
    border-color: #22D3EE;
}
QProgressBar {
    background-color: #182035;
    border: 1px solid #2B3857;
    border-radius: 7px;
    min-height: 12px;
    text-align: center;
    color: #EEF2FF;
}
QProgressBar::chunk {
    background: qlineargradient(
        x1: 0, y1: 0, x2: 1, y2: 0,
        stop: 0 #8B5CF6, stop: 1 #22D3EE
    );
    border-radius: 6px;
}
QCheckBox {
    spacing: 8px;
    color: #D7DFF2;
}
QCheckBox::indicator {
    width: 17px;
    height: 17px;
    border-radius: 5px;
    border: 1px solid #3B4870;
    background-color: #151C2B;
}
QCheckBox::indicator:checked {
    background-color: #8B5CF6;
    border: 1px solid #C4B5FD;
    image: url("__CHECK_ICON__");
}
QCheckBox::indicator:disabled {
    background-color: #121725;
    border-color: #242C3E;
}
QSplitter::handle {
    background-color: transparent;
}
QSplitter::handle:hover {
    background-color: #2C3752;
    border-radius: 3px;
}
QScrollBar:vertical {
    background: transparent;
    width: 10px;
    margin: 2px;
}
QScrollBar::handle:vertical {
    background: #2C3854;
    min-height: 28px;
    border-radius: 4px;
}
QScrollBar::handle:vertical:hover {
    background: #46567D;
}
QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical,
QScrollBar::add-page:vertical, QScrollBar::sub-page:vertical {
    background: none;
    height: 0px;
}
QScrollBar:horizontal {
    background: transparent;
    height: 10px;
    margin: 2px;
}
QScrollBar::handle:horizontal {
    background: #2C3854;
    min-width: 28px;
    border-radius: 4px;
}
QScrollBar::add-line:horizontal, QScrollBar::sub-line:horizontal,
QScrollBar::add-page:horizontal, QScrollBar::sub-page:horizontal {
    background: none;
    width: 0px;
}
QToolTip {
    background-color: #1A2235;
    color: #EEF2FF;
    border: 1px solid #46557D;
    padding: 6px;
    border-radius: 6px;
}
QFrame#videoFrame {
    background-color: #05070C;
    border: 1px solid #1E2940;
    border-radius: 14px;
}
QVideoWidget#videoView {
    background-color: #05070C;
    border-radius: 12px;
}
QStatusBar {
    background: transparent;
    color: #8D99B8;
}
QMenu {
    background-color: #151C2B;
    border: 1px solid #344265;
    padding: 5px;
}
QMenu::item {
    padding: 7px 18px;
    border-radius: 6px;
}
QMenu::item:selected {
    background-color: #2C2458;
}
"""

STYLE = STYLE.replace(
    "__CHECK_ICON__",
    resource_path("assets", "check.png").as_posix(),
)
