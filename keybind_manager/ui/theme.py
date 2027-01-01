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

# Spacing is on a 4px grid; sizes below are the only pixel values the UI uses.
SP_XS, SP_S, SP_M, SP_L, SP_XL = 4, 8, 12, 16, 24
GUTTER = SP_XL  # the shared left/right edge: header, toolbar, table, footer
CONTROL_H = 32  # every toolbar control and secondary button, border included
RADIUS = 4  # the one corner radius
BORDER = 1  # the one border weight; dividers are BORDER px of "line"
FOCUS_W = 2  # focus ring width; the ring replaces the border inside the same box

# Type scale (px). Nothing is drawn smaller than FS_XS.
FS_XS, FS_SM, FS_MD, FS_LG, FS_XL, FS_TITLE = 12, 13, 14, 16, 18, 24

# Group-header sub text is the header text at this opacity (see tests/test_theme.py).
SUB_ALPHA = 0.85

PALETTE = {
    "ground": "#121110",
    "panel": "#1a1916",
    "raised": "#24221d",
    "well": "#0b0b0a",
    "head": "#1f1d19",
    "bone": "#e8e2d4",
    "soft": "#d6cfbf",
    "dim": "#c2bbaa",
    "mute": "#aca595",
    "gold": "#c8a96e",
    "gold_hi": "#d9bd82",
    "gold_lo": "#a88f58",
    "ink": "#16140f",
    "line": "#34312a",
    "line_hi": "#4a4539",
    "rule": "#5c5546",
    "row_line": "#282620",
    "select": "#46391b",
    "hover": "#2c2922",
    "badge_gold": "#332b1a",
    "pill_muted": "#23211d",
    "danger": "#e5534b",
    "ember": "#ffb454",
    "ember_bg": "#3d2a0e",
    "ember_text": "#ffcf8f",
    "ember_border": "#a8732a",
    "magicka": "#7fa7f0",
    "magicka_bg": "#172540",
    "magicka_text": "#cfdcf8",
    "magicka_pill": "#a9c2f2",
    "magicka_note": "#a9bbe0",
    "stamina": "#8fc26a",
    "stamina_bg": "#1c2b16",
    "stamina_text": "#cde6b8",
    "stamina_note": "#b2d69a",
    "chip_border": "#3f5f9e",
    "chip_bg": "#16213a",
    "chip_fg": "#c4d6fa",
}

# Severity -> (icon colour, callout background, callout text).
SEVERITY = {
    Severity.CONFLICT: ("ember", "ember_bg", "ember_text"),
    Severity.OVERLAP: ("magicka", "magicka_bg", "magicka_text"),
    Severity.MODIFIER_WARNING: ("stamina", "stamina_bg", "stamina_text"),
    Severity.UNPAIRED: ("mute", "head", "soft"),
    Severity.SAME_MOD: ("mute", "head", "soft"),
    Severity.ASSUMED: ("gold", "badge_gold", "gold_hi"),
}
ICONS = {
    Severity.CONFLICT: "conflict",
    Severity.OVERLAP: "overlap",
    Severity.MODIFIER_WARNING: "modifier",
    Severity.UNPAIRED: "unpaired",
    Severity.SAME_MOD: "same",
    Severity.ASSUMED: "overlap",
}


def color(name: str) -> QColor:
    return QColor(PALETTE[name])


def font(
    family: str = BODY,
    px: int = FS_SM,
    weight: QFont.Weight = QFont.Weight.Normal,
    spacing: float = 0.0,
) -> QFont:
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


# States, one scheme for every control: hover = gold border / lighter fill, pressed =
# darker fill, focus = a FOCUS_W gold ring (replaces the border; padding gives the
# difference back so nothing shifts), disabled = muted text on a plain fill.
QSS = """
QDialog#KeybindDialog, QDialog#detailsBox, QDialog#modContexts,
QDialog#filterPanel, QDialog#visibilityDialog {{ background: {ground}; }}
QLabel#modBadge {{ background: {badge_gold}; color: {gold_hi}; border-radius: {radius}px;
  padding: 0 {sp_s}px; font-size: {fs_xs}px; }}
QWidget {{ color: {bone}; }}
QLabel {{ background: transparent; }}
QLabel#title {{ font-family: "{heading}", serif; font-size: {fs_title}px; font-weight: 700;
  color: {gold_hi}; }}
QLabel#profile, QLabel#muted {{ color: {dim}; }}
QComboBox[tone="muted"] {{ color: {dim}; }}
QComboBox[tone="gold"] {{ color: {gold_hi}; }}
QPushButton {{ background: {raised}; color: {bone}; border: {border}px solid {line_hi};
  border-radius: {radius}px; padding: 0 {pad}px; min-height: {ctl_in}px; }}
QPushButton:hover {{ border-color: {gold}; background: {hover}; }}
QPushButton:focus {{ border: {focus_w}px solid {gold_hi}; padding: 0 {pad_f}px;
  min-height: {ctl_f}px; }}
QPushButton:pressed {{ background: {well}; border-color: {gold_hi}; }}
QPushButton:disabled {{ background: transparent; color: {mute}; border-color: {line}; }}
QPushButton#primary {{ background: {gold}; color: {ink}; border: 0; min-height: {primary_h}px;
  font-size: {fs_md}px; font-weight: 600; }}
QPushButton#primary:hover {{ background: {gold_hi}; }}
QPushButton#primary:focus {{ border: {focus_w}px solid {ink}; padding: 0 {pad_f}px;
  min-height: {primary_f}px; }}
QPushButton#primary:pressed {{ background: {gold_lo}; }}
QPushButton#primary:disabled {{ background: {raised}; color: {mute}; }}
QPushButton[active="true"] {{ border-color: {gold}; color: {gold_hi}; }}
QFrame#keysPopup {{ background: {panel}; border: {border}px solid {line_hi}; }}
QFrame#keysPopup[embedded="true"] {{ border: 0; }}
QPushButton#small {{ font-size: {fs_xs}px; padding: 0 {sp_s}px; }}
QPushButton#small:focus {{ padding: 0 {sp_s_f}px; }}
QFrame#segments {{ border: {border}px solid {line_hi}; border-radius: {radius}px;
  background: {panel}; }}
QPushButton#segment {{ background: {panel}; color: {soft}; border: 0; border-radius: 0;
  min-height: {seg_in}px; padding: 0 {sp_m}px; }}
QPushButton#segment:hover {{ background: {raised}; color: {bone}; }}
QPushButton#segment:focus {{ border: {focus_w}px solid {gold_hi}; padding: 0 {sp_m_f}px;
  min-height: {seg_f}px; }}
QPushButton#segment:pressed {{ background: {well}; }}
QPushButton#segment:checked {{ background: {gold}; color: {ink}; }}
QPushButton#segment:checked:hover {{ background: {gold_hi}; }}
QPushButton#segment:checked:focus {{ border-color: {ink}; }}
QPushButton#segment:checked:pressed {{ background: {gold_lo}; }}
  padding: {sp_xs}px 0; }}
QCheckBox {{ spacing: {sp_s}px; }}
QCheckBox:disabled {{ color: {mute}; }}
QCheckBox::indicator {{ width: {indicator}px; height: {indicator}px;
  border: {border}px solid {line_hi}; border-radius: {radius}px; background: {well}; }}
QCheckBox::indicator:hover {{ border-color: {gold}; }}
QCheckBox::indicator:pressed {{ background: {raised}; border-color: {gold_hi}; }}
QCheckBox::indicator:checked {{ background: {ember}; border-color: {ember}; }}
QCheckBox::indicator:disabled {{ background: {panel}; border-color: {line}; }}
QCheckBox::indicator:focus {{ border: {focus_w}px solid {gold_hi}; }}
QCheckBox::indicator:checked:focus {{ border-color: {bone}; }}
QPlainTextEdit {{ background: {well}; border: {border}px solid {line_hi}; color: {soft};
  padding: {sp_s}px; }}
QPlainTextEdit:focus {{ border-color: {gold}; }}
QFrame#callout[tone="modifier"] {{ background: {stamina_bg}; border-radius: {radius}px; }}
QTreeWidget#filterList {{ background: {well}; border: {border}px solid {line_hi};
  color: {soft}; outline: 0; }}
QTreeWidget#filterList:focus {{ border-color: {gold}; }}
QTreeWidget#filterList::item {{ padding: {sp_xs}px {sp_s}px; }}
QTreeWidget#filterList::item:hover {{ background: {hover}; color: {bone}; }}
QTreeWidget#filterList::item:selected {{ background: {select}; color: {bone}; }}
QTreeWidget#filterList::indicator {{ width: {indicator}px; height: {indicator}px;
  border: {border}px solid {line_hi}; border-radius: {radius}px; background: {well}; }}
QTreeWidget#filterList::indicator:hover {{ border-color: {gold}; }}
QTreeWidget#filterList::indicator:checked {{ background: {gold}; border-color: {gold}; }}
QTreeWidget#filterList::indicator:indeterminate {{ background: {line_hi}; border-color: {gold}; }}
QPushButton#modifierButton {{ padding: 0 {sp_xs}px; }}
QPushButton#modifierButton:focus {{ padding: 0 {sp_xs_f}px; }}
QPushButton#modifierButton:checked {{ background: {gold}; color: {ink}; border-color: {gold}; }}
QPushButton#modifierButton:checked:hover {{ background: {gold_hi}; }}
QPushButton#modifierButton:checked:focus {{ border-color: {ink}; }}
QPushButton#modifierButton:checked:pressed {{ background: {gold_lo}; }}
QLabel#jumpHead {{ color: {stamina_text}; font-weight: 700; }}
QLabel#jumpRow {{ color: {bone}; }}
QLabel#jumpRow:hover {{ color: {gold_hi}; text-decoration: underline; }}
QLabel#pill {{ padding: {sp_xs}px {sp_s}px; background: transparent;
  color: {soft}; }}
QPushButton#pill:!checked {{ background: transparent; }}
QPushButton#pill[tone="conflict"]:!checked {{ color: {ember}; }}
QPushButton#pill[tone="overlap"]:!checked {{ color: {magicka_pill}; }}
QPushButton#pill[tone="modifier"]:!checked {{ color: {stamina_text}; }}
QPushButton#pill[tone="muted"]:!checked {{ color: {dim}; }}
QPushButton#pill {{ margin: 0; padding: 0 {sp_s}px; border-color: {line_hi}; }}
QPushButton#pill:hover {{ border-color: {gold}; background: {hover}; }}
QPushButton#pill:focus {{ border: {focus_w}px solid {gold_hi}; padding: 0 {sp_s_f}px; }}
QPushButton#pill:checked {{ background: {gold}; color: {ink}; border-color: {gold_hi}; }}
QPushButton#pill:checked:hover {{ background: {gold_hi}; color: {ink}; }}
QPushButton#pill:checked:focus {{ border-color: {ink}; }}
QPushButton#pill:checked:pressed {{ background: {gold_lo}; color: {ink}; }}
QLabel#pill[stale="true"], QPushButton#pill[stale="true"] {{ background: {panel}; color: {mute}; }}
QPushButton#filterChip {{ background: {head}; color: {soft}; padding: 0 {sp_s}px;
  border-top-right-radius: 0; border-bottom-right-radius: 0; }}
QPushButton#filterChip:hover {{ background: {hover}; }}
QPushButton#filterChip:focus {{ padding: 0 {sp_s_f}px; }}
QToolButton#filterChipRemove, QToolButton#queryHelp {{ background: {head}; color: {soft};
  border: {border}px solid {line_hi}; border-radius: {radius}px; padding: 0;
  min-width: {ctl_in}px; min-height: {ctl_in}px; font-size: {fs_lg}px; }}
QToolButton#filterChipRemove {{ border-top-left-radius: 0; border-bottom-left-radius: 0;
  border-left: 0; }}
QToolButton#filterChipRemove:hover, QToolButton#queryHelp:hover {{ background: {hover};
  border-color: {gold}; color: {bone}; }}
QToolButton#filterChipRemove:focus, QToolButton#queryHelp:focus {{
  border: {focus_w}px solid {gold_hi}; min-height: {ctl_f}px; min-width: {ctl_f}px; }}
QToolButton#filterChipRemove:pressed, QToolButton#queryHelp:pressed {{ background: {well}; }}
QMenu {{ background: {panel}; color: {bone}; border: {border}px solid {line_hi}; }}
QMenu::item {{ padding: {sp_s}px {sp_xl}px; }}
QMenu::item:selected {{ background: {select}; color: {bone}; }}
QMenu::item:disabled {{ color: {mute}; }}
QLineEdit {{ background: {well}; border: {border}px solid {line_hi}; border-radius: {radius}px;
  padding: 0 {sp_s}px; min-height: {ctl_in}px; selection-background-color: {select};
  placeholder-text-color: {mute}; }}
QLineEdit:hover {{ border-color: {rule}; }}
QLineEdit:focus {{ border: {focus_w}px solid {gold}; padding: 0 {sp_s_f}px;
  min-height: {ctl_f}px; }}
QLineEdit[queryError="true"], QLineEdit[queryError="true"]:focus {{
  border: {focus_w}px solid {danger}; padding: 0 {sp_s_f}px; }}
QComboBox {{ background: {well}; border: {border}px solid {line_hi}; border-radius: {radius}px;
  padding: 0 {sp_s}px; min-height: {ctl_in}px; }}
QComboBox:hover {{ border-color: {rule}; }}
QComboBox:focus {{ border-color: {gold}; }}
QComboBox QAbstractItemView {{ background: {well}; border: {border}px solid {line_hi};
  selection-background-color: {select}; outline: 0; }}
QLineEdit#path {{ font-family: "{mono}", monospace; font-size: {fs_xs}px; color: {soft};
  border-color: {line}; }}
QLineEdit#path:focus {{ border-color: {gold}; }}
QLabel#actionName {{ font-size: {fs_lg}px; font-weight: 600; }}
QTextEdit#gridMono {{ font-family: "{mono}", monospace; font-size: {fs_xs}px;
  background: transparent; border: 0; padding: 0; selection-background-color: {select}; }}
QTreeView {{ background: {ground}; border: 0; border-top: {border}px solid {line}; outline: 0; }}
QTreeView::item {{ background: transparent; border: 0; }}
QTreeView#contextSidebar {{ background: {panel}; border-top: {border}px solid {line};
  border-right: {border}px solid {line}; }}
QTabWidget#sidebarTabs::pane {{ border: 0; }}
QTabWidget#sidebarTabs QTabBar::tab {{ background: {head}; color: {dim}; margin: 0;
  padding: {sp_s}px {sp_xs}px; border: 0; border-bottom: {focus_w}px solid {line}; }}
QDialog#filterPanel QTabWidget#sidebarTabs QTabBar::tab {{ padding: {sp_s}px; }}
QTabWidget#sidebarTabs QTabBar::tab:hover {{ background: {hover}; color: {bone}; }}
QTabWidget#sidebarTabs QTabBar::tab:selected {{ background: {panel}; color: {gold_hi};
  border-bottom-color: {gold}; }}
QListWidget#modVisibility, QListWidget#contextVisibility, QListWidget#findingCategories {{
  background: {panel}; color: {soft}; border: 0;
  border-right: {border}px solid {line}; outline: 0; }}
/* Qt 6.7 needs a styled item background to honor padding when painting the label. */
QListWidget#modVisibility::item, QListWidget#contextVisibility::item,
QListWidget#findingCategories::item {{ background: {panel}; padding: {sp_xs}px {sp_s}px; }}
QListWidget#modVisibility::item:hover, QListWidget#contextVisibility::item:hover,
QListWidget#findingCategories::item:hover {{ background: {hover}; }}
QListWidget#modVisibility::item:selected, QListWidget#contextVisibility::item:selected,
QListWidget#findingCategories::item:selected {{ background: {select}; color: {bone}; }}
QListWidget#modVisibility::indicator {{ left: 0; width: {indicator}px; height: {indicator}px;
  border: {border}px solid {line_hi}; border-radius: {radius}px; background: {well}; }}
QListWidget#modVisibility::indicator:checked {{ background: {gold}; border-color: {gold}; }}
QListWidget#modVisibility::indicator:hover {{ border-color: {gold_hi}; }}
QHeaderView::section {{ background: {head}; color: {dim}; border: 0;
  border-bottom: {border}px solid {line}; padding: {sp_s}px {sp_s}px; font-size: {fs_xs}px;
  font-weight: 600; }}
QHeaderView::section:hover {{ background: {raised}; color: {bone}; }}
QHeaderView::section:pressed {{ background: {well}; color: {gold_hi}; }}
QHeaderView::up-arrow, QHeaderView::down-arrow {{ width: 0; height: 0; }}
QFrame#detail {{ background: {panel}; border-left: {border}px solid {line}; }}
QFrame#detailSection, QFrame#detailActions {{ border-top: {border}px solid {line}; }}
QLabel#detailSectionHead {{ color: {gold}; font-family: "{heading}", serif;
  font-size: {fs_xs}px; font-weight: 700; }}
QLabel#detailHead {{ font-family: "{heading}", serif; font-size: {fs_xs}px; font-weight: 700;
  color: {gold}; }}
QLabel#gridKey, QLabel#caption {{ color: {mute}; }}
QLabel#caption {{ font-size: {fs_xs}px; }}
QLabel#callout {{ padding: {sp_s}px {sp_m}px; border-radius: {radius}px; }}
QLabel#callout[tone="conflict"] {{ background: {ember_bg}; color: {ember_text}; }}
QLabel#callout[tone="overlap"] {{ background: {magicka_bg}; color: {magicka_text}; }}
QLabel#callout[tone="modifier"] {{ background: {stamina_bg}; color: {stamina_text}; }}
QLabel#callout[tone="muted"] {{ background: {raised}; color: {soft}; }}
QLabel#notice {{ color: {ember}; }}
QFrame#footer {{ background: {panel}; border-top: {border}px solid {line}; }}
QLabel#selectionText {{ color: {soft}; font-size: {fs_sm}px; }}
QLabel#footerText {{ color: {dim}; font-size: {fs_sm}px; }}
QLabel#empty {{ color: {mute}; font-size: {fs_md}px; }}
QSplitter::handle {{ background: {line}; }}
QToolButton#sidebarToggle {{ background: {panel}; color: {soft};
  border: {border}px solid {line_hi}; border-radius: {radius}px; padding: 0;
  min-width: {sp_xl}px; min-height: {sp_xl}px; font-size: {fs_lg}px; }}
QToolButton#sidebarToggle:hover {{ background: {hover}; border-color: {gold}; }}
QToolButton#sidebarToggle:pressed {{ background: {well}; }}
QToolButton#sidebarToggle:focus {{ border: {focus_w}px solid {gold_hi}; }}
QScrollArea {{ border: 0; background: transparent; }}
QScrollArea > QWidget > QWidget {{ background: transparent; }}
QScrollBar:vertical {{ background: {ground}; width: {scrollbar}px; margin: 0; }}
QScrollBar:horizontal {{ background: {ground}; height: {scrollbar}px; margin: 0; }}
QScrollBar::handle {{ background: {line_hi}; border-radius: {radius}px; min-height: {sp_xl}px;
  min-width: {sp_xl}px; }}
QScrollBar::handle:hover {{ background: {rule}; }}
QScrollBar::handle:pressed {{ background: {gold_lo}; }}
QScrollBar::add-line, QScrollBar::sub-line {{ width: 0; height: 0; }}
QScrollBar::add-page, QScrollBar::sub-page {{ background: none; }}
QToolTip {{ background: {panel}; color: {bone}; border: {border}px solid {line_hi};
  padding: {sp_xs}px {sp_s}px; }}
QMessageBox {{ background: {ground}; }}
QTextEdit {{ background: {well}; border: {border}px solid {line}; }}
"""

# Everything QSS interpolates besides PALETTE.
METRICS = {
    "heading": HEADING,
    "body": BODY,
    "mono": MONO,
    "radius": RADIUS,
    "border": BORDER,
    "focus_w": FOCUS_W,
    "sp_xs": SP_XS,
    "sp_s": SP_S,
    "sp_m": SP_M,
    "sp_l": SP_L,
    "sp_xl": SP_XL,
    "fs_xs": FS_XS,
    "fs_sm": FS_SM,
    "fs_md": FS_MD,
    "fs_lg": FS_LG,
    "fs_title": FS_TITLE,
    "pad": SP_L,  # button side padding
    "pad_f": SP_L - (FOCUS_W - BORDER),  # ... with the focus ring in place of the border
    "sp_s_f": SP_S - (FOCUS_W - BORDER),
    "sp_xs_f": SP_XS - (FOCUS_W - BORDER),
    "sp_m_f": SP_M - FOCUS_W,  # segments have no border to give back
    "ctl_in": CONTROL_H - 2 * BORDER,  # min-height: the content box, border excluded
    "seg_in": CONTROL_H - 2 * BORDER - 2,  # a segment sits 1px inside the strip's border
    "ctl_f": CONTROL_H - 2 * FOCUS_W,  # min-height while the focus ring is drawn
    "seg_f": CONTROL_H - 4 - 2 * FOCUS_W,
    "primary_h": 40,
    "primary_f": 40 - 2 * FOCUS_W,
    "indicator": SP_L,
    "scrollbar": SP_M,
}


def stylesheet() -> str:
    return QSS.format(**METRICS, **PALETTE)
