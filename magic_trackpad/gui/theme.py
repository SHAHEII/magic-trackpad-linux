# SPDX-License-Identifier: GPL-3.0-or-later
"""Dark plum theme with one purple accent."""

STYLESHEET = """
QWidget {
    background: #141018;
    color: #f4eef8;
    font-size: 13px;
}
QMainWindow, QDialog {
    background: #141018;
}
QFrame#Sidebar {
    background: #1c1522;
    border-right: 1px solid #3a2a46;
}
QFrame#Card {
    background: #24182e;
    border: 1px solid #433052;
    border-radius: 12px;
}
QLabel#Title {
    font-size: 22px;
    font-weight: 600;
    background: transparent;
}
QLabel#Section {
    font-size: 15px;
    font-weight: 600;
    background: transparent;
}
QLabel#Muted, QLabel#Hint {
    color: #b7a8c4;
    background: transparent;
}
QLabel#BannerOk {
    background: #1c3326;
    color: #c9f0d6;
    border: 1px solid #3d7a52;
    border-radius: 8px;
    padding: 8px 10px;
}
QLabel#BannerBad {
    background: #3a1d24;
    color: #ffd0d0;
    border: 1px solid #8a4050;
    border-radius: 8px;
    padding: 8px 10px;
}
QPushButton {
    background: #3a2450;
    border: 1px solid #6a458c;
    border-radius: 8px;
    padding: 7px 14px;
}
QPushButton:hover { background: #4c2f68; }
QPushButton:disabled { color: #8d7c9c; background: #2a2033; }
QPushButton#Primary {
    background: #7c3aed;
    border: 1px solid #9a62f5;
    color: white;
    font-weight: 600;
}
QPushButton#Primary:hover { background: #8b4cf6; }
QPushButton#Nav {
    text-align: left;
    background: transparent;
    border: none;
    border-radius: 8px;
    padding: 8px 12px;
    color: #ddd0ea;
}
QPushButton#Nav:checked {
    background: #3a2454;
    color: #f6edff;
}
QLineEdit, QSpinBox, QDoubleSpinBox, QComboBox, QPlainTextEdit, QListWidget {
    background: #1a1220;
    border: 1px solid #4a3560;
    border-radius: 8px;
    padding: 4px 8px;
    selection-background-color: #7c3aed;
}
QSlider::groove:horizontal {
    height: 4px;
    background: #3a2a46;
    border-radius: 2px;
}
QSlider::handle:horizontal {
    background: #c084fc;
    width: 14px;
    margin: -6px 0;
    border-radius: 7px;
}
QCheckBox, QRadioButton { background: transparent; spacing: 8px; }
QMenu {
    background: #24182e;
    border: 1px solid #4a3560;
}
QMenu::item:selected { background: #3a2454; }
"""
