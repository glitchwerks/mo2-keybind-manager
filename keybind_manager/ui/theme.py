"""Skyrim look for the dialog: bundled fonts, one palette, a dialog-scoped QSS.

The stylesheet is applied to the dialog only, never to QApplication, so MO2's
own theme is untouched. Delegates paint with ``color()`` from the same
palette, so the QSS and the painted cells cannot drift apart.
"""
from __future__ import annotations

import os

from PyQt6.QtGui import QColor, QFont, QFontDatabase

from ..model import Severity

FONT_DIR = os.path.join(os.path.dirname(os.path.dirname(__file__)), "assets", "fonts")
HEADING = "Cinzel"
BODY = "Barlow Semi Condensed"
MONO = "Consolas"

PALETTE = {
    "ground": "#121110", "panel": "#1a1916", "raised": "#24221d", "well": "#0b0b0a",
    "head": "#1f1d19", "bone": "#e8e2d4", "soft": "#d6cfbf", "dim": "#b0a998",
    "mute": "#8f887a", "gold": "#c8a96e", "gold_hi": "#d9bd82", "ink": "#16140f",
    "line": "#34312a", "line_hi": "#4a4539", "rule": "#5c5546", "row_line": "#282620",
    "select": "#3a3220", "hover": "#2a2720", "badge_gold": "#332b1a",
    "ember": "#ffb454", "ember_bg": "#3d2a0e", "ember_row": "#2b2416",
    "ember_text": "#ffcf8f", "ember_border": "#a8732a",
    "magicka": "#7fa7f0", "magicka_bg": "#172540", "magicka_row": "#141d2e",
    "magicka_text": "#cfdcf8", "magicka_pill": "#a9c2f2",
    "stamina": "#8fc26a", "stamina_bg": "#1c2b16", "stamina_row": "#161f12",
    "stamina_text": "#cde6b8", "stamina_note": "#b2d69a",
    "chip_border": "#3f5f9e", "chip_bg": "#16213a", "chip_fg": "#c4d6fa",
}

# Severity -> (icon colour, header/callout background, header text, row tint)
SEVERITY = {
    Severity.CONFLICT: ("ember", "ember_bg", "ember_text", "ember_row"),
    Severity.OVERLAP: ("magicka", "magicka_bg", "magicka_text", "magicka_row"),
    Severity.MODIFIER_WARNING: ("stamina", "stamina_bg", "stamina_text", "stamina_row"),
    Severity.UNPAIRED: ("mute", "head", "soft", None),
    Severity.SAME_MOD: ("mute", "head", "soft", None),
}
ICONS = {
    Severity.CONFLICT: "conflict", Severity.OVERLAP: "overlap",
    Severity.MODIFIER_WARNING: "modifier", Severity.UNPAIRED: "unpaired",
    Severity.SAME_MOD: "same",
}


def color(name: str) -> QColor:
    return QColor(PALETTE[name])


def font(family: str = BODY, px: int = 13, weight: QFont.Weight = QFont.Weight.Normal,
         spacing: float = 0.0) -> QFont:
    f = QFont(family)
    f.setPixelSize(px)
    f.setWeight(weight)
    if spacing:
        f.setLetterSpacing(QFont.SpacingType.PercentageSpacing, 100 + spacing)
    return f


_loaded = False


def load_fonts() -> None:
    """Register the bundled TTFs once per process."""
    global _loaded
    if _loaded:
        return
    _loaded = True
    for name in sorted(os.listdir(FONT_DIR)):
        if name.lower().endswith(".ttf"):
            QFontDatabase.addApplicationFont(os.path.join(FONT_DIR, name))


QSS = """
QDialog#KeybindDialog, QDialog#detailsBox {{ background: {ground}; }}
QWidget {{ color: {bone}; }}
QLabel {{ background: transparent; }}
QLabel#title {{ font-family: "{heading}", serif; font-size: 24px; font-weight: 700; color: {gold_hi}; }}
QLabel#profile, QLabel#muted {{ color: {dim}; }}
QPushButton {{ background: {raised}; color: {bone}; border: 1px solid {line_hi};
  border-radius: 3px; padding: 0 14px; min-height: 32px; }}
QPushButton:hover {{ border-color: {gold}; }}
QPushButton:disabled {{ background: transparent; color: {mute}; border-color: {line_hi}; }}
QPushButton#primary {{ background: {gold}; color: {ink}; border: 0; min-height: 40px;
  font-size: 14px; font-weight: 600; }}
QPushButton#primary:hover {{ background: {gold_hi}; }}
QPushButton#primary:disabled {{ background: {raised}; color: {mute}; }}
QPushButton#small {{ min-height: 32px; font-size: 12px; padding: 0 8px; }}
QFrame#segments {{ border: 1px solid {line_hi}; border-radius: 3px; background: {panel}; }}
QPushButton#segment {{ background: {panel}; color: {soft}; border: 0; border-radius: 0;
  min-height: 32px; padding: 0 12px; }}
QPushButton#segment:checked {{ background: {gold}; color: {ink}; }}
QMenu#contextMenu {{ background: {panel}; border: 1px solid {line_hi}; padding: 4px 0; }}
QMenu#contextMenu::item {{ padding: 6px 14px; color: {soft}; }}
QMenu#contextMenu::item:selected {{ background: {raised}; color: {bone}; }}
QMenu#contextMenu::separator {{ height: 1px; background: {line}; margin: 4px 8px; }}
QCheckBox#contextBox {{ padding: 5px 14px; color: {soft}; }}
QCheckBox#contextBox:hover {{ background: {raised}; color: {bone}; }}
QCheckBox#contextBox::indicator:checked {{ background: {gold}; border-color: {gold}; }}
QPushButton#contexts::menu-indicator {{ subcontrol-position: right center; right: 8px; }}
QPushButton#contexts {{ padding-right: 24px; }}
QTabBar#contextTabs {{ background: {ground}; border-top: 1px solid {line}; }}
QTabBar#contextTabs::tab {{ background: transparent; color: {dim}; padding: 9px 16px 8px 16px;
    border: 0; border-bottom: 2px solid transparent; }}
QTabBar#contextTabs::tab:hover {{ color: {bone}; }}
QTabBar#contextTabs::tab:selected {{ color: {gold_hi}; border-bottom-color: {gold}; }}
QTabBar#contextTabs QToolButton {{ background: {panel}; border: 1px solid {line_hi}; }}
QPlainTextEdit {{ background: {well}; border: 1px solid {line_hi}; color: {soft}; padding: 8px; }}
QFrame#callout[tone="modifier"] {{ background: {stamina_bg}; border-radius: 3px; }}
QListWidget#filterList {{ background: {well}; border: 1px solid {line_hi}; color: {soft};
  outline: 0; }}
QListWidget#filterList::item {{ padding: 3px 4px; }}
QListWidget#filterList::item:hover {{ background: {raised}; color: {bone}; }}
QListWidget#filterList::indicator {{ width: 13px; height: 13px; border: 1px solid {line_hi};
  border-radius: 2px; background: {well}; }}
QListWidget#filterList::indicator:checked {{ background: {gold}; border-color: {gold}; }}
QLabel#jumpHead {{ color: {stamina_text}; font-weight: 700; }}
QLabel#jumpRow {{ color: {bone}; }}
QLabel#jumpRow:hover {{ color: {gold_hi}; text-decoration: underline; }}
QLabel#pill {{ padding: 5px 12px; border-radius: 3px; background: {raised}; color: {soft}; }}
QLabel#pill[tone="conflict"] {{ background: {ember_bg}; color: {ember}; }}
QLabel#pill[tone="overlap"] {{ background: {magicka_bg}; color: {magicka_pill}; }}
QLabel#pill[tone="modifier"] {{ background: {stamina_bg}; color: {stamina_text}; }}
QLabel#pill[tone="muted"] {{ background: #23211d; color: {dim}; }}
QLabel#pill[stale="true"] {{ background: {panel}; color: {mute}; }}
QLineEdit {{ background: {well}; border: 1px solid {line_hi}; border-radius: 3px;
  padding: 0 8px; min-height: 34px; selection-background-color: {select}; }}
QLineEdit:focus {{ border-color: {gold}; }}
QLineEdit#path {{ font-family: "{mono}", monospace; font-size: 12px; color: {soft};
  border-color: {line}; min-height: 30px; }}
QCheckBox {{ spacing: 8px; }}
QCheckBox::indicator {{ width: 14px; height: 14px; border: 1px solid {line_hi};
  border-radius: 2px; background: {well}; }}
QCheckBox::indicator:checked {{ background: {ember}; border-color: {ember}; }}
QTreeView {{ background: {ground}; border: 0; border-top: 1px solid {line}; outline: 0; }}
QTreeView::item {{ background: transparent; border: 0; }}
QHeaderView::section {{ background: {head}; color: {dim}; border: 0;
  border-bottom: 1px solid {line}; padding: 7px 8px; font-size: 12px; font-weight: 600; }}
QHeaderView::up-arrow, QHeaderView::down-arrow {{ width: 0; height: 0; }}  /* arrow is in the label */
QFrame#detail {{ background: {panel}; border-left: 1px solid {line}; }}
QLabel#detailHead {{ font-family: "{heading}", serif; font-size: 12px; font-weight: 700;
  color: {gold}; }}
QLabel#gridKey, QLabel#caption {{ color: {mute}; }}
QLabel#caption {{ font-size: 12px; }}
QLabel#callout {{ padding: 10px 12px; border-radius: 3px; }}
QLabel#callout[tone="conflict"] {{ background: {ember_bg}; color: {ember_text}; }}
QLabel#callout[tone="overlap"] {{ background: {magicka_bg}; color: {magicka_text}; }}
QLabel#callout[tone="modifier"] {{ background: {stamina_bg}; color: {stamina_text}; }}
QLabel#callout[tone="muted"] {{ background: {raised}; color: {soft}; }}
QLabel#notice {{ color: {ember}; }}
QFrame#reserved {{ border: 1px dashed {rule}; border-radius: 3px; }}
QFrame#footer {{ background: {panel}; border-top: 1px solid {line}; }}
QLabel#footerText {{ color: {dim}; font-size: 12.5px; }}
QLabel#empty {{ color: {mute}; font-size: 14px; }}
QSplitter::handle {{ background: {line}; }}
QScrollArea {{ border: 0; background: transparent; }}
QScrollArea > QWidget > QWidget {{ background: transparent; }}
QScrollBar:vertical {{ background: {ground}; width: 10px; margin: 0; }}
QScrollBar:horizontal {{ background: {ground}; height: 10px; margin: 0; }}
QScrollBar::handle {{ background: {line_hi}; border-radius: 4px; min-height: 24px; min-width: 24px; }}
QScrollBar::handle:hover {{ background: {rule}; }}
QScrollBar::add-line, QScrollBar::sub-line {{ width: 0; height: 0; }}
QScrollBar::add-page, QScrollBar::sub-page {{ background: none; }}
QToolTip {{ background: {panel}; color: {bone}; border: 1px solid {line_hi}; padding: 4px; }}
QMessageBox {{ background: {ground}; }}
QTextEdit {{ background: {well}; border: 1px solid {line}; }}
"""


def stylesheet() -> str:
    return QSS.format(heading=HEADING, body=BODY, mono=MONO, **PALETTE)
