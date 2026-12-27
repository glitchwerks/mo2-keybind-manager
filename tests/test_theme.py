"""Theme tokens: every QSS key resolves, text contrast, type-scale minimums, control heights."""

import os
import re
import string
import time
import unittest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
try:
    from PyQt6.QtWidgets import QApplication

    from keybind_manager.ui import theme
    from keybind_manager.ui.dialog import KeybindDialog
except ImportError:  # no PyQt6, or no Qt platform libraries
    if os.environ.get("REQUIRE_QT"):
        raise
    QApplication = None

from keybind_manager.vfs import DirVfs

from .helpers import FIXTURES

UI_DIR = os.path.join(os.path.dirname(FIXTURES), "..", "keybind_manager", "ui")
MIN_CONTRAST = 4.5  # WCAG AA for normal text

SURFACES = (
    "ground",
    "panel",
    "raised",
    "head",
    "well",
    "select",
    "hover",
    "ember_row",
    "magicka_row",
    "stamina_row",
)


def _channel(c: int) -> float:
    c = c / 255
    return c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4


def luminance(rgb) -> float:
    r, g, b = (_channel(c) for c in rgb)
    return 0.2126 * r + 0.7152 * g + 0.0722 * b


def rgb(name: str):
    h = theme.PALETTE[name]
    return tuple(int(h[i : i + 2], 16) for i in (1, 3, 5))


def contrast(fg, bg) -> float:
    """WCAG 2 contrast ratio of two RGB triples."""
    hi, lo = sorted((luminance(fg), luminance(bg)), reverse=True)
    return (hi + 0.05) / (lo + 0.05)


def blend(fg, bg, alpha: float):
    return tuple(alpha * f + (1 - alpha) * b for f, b in zip(fg, bg))


# (text colour, surfaces it is drawn on), as the QSS and delegates use them.
TEXT_ON = [(fg, SURFACES) for fg in ("bone", "soft", "dim", "mute")] + [
    ("gold", SURFACES),
    ("gold_hi", SURFACES),
    ("ink", ("gold", "gold_hi", "gold_lo")),
    ("ember", ("ground", "panel", "ember_bg", "ember_row", "select", "hover")),
    ("ember_text", ("ember_bg",)),
    ("magicka_text", ("magicka_bg",)),
    ("magicka_pill", ("magicka_bg",)),
    ("magicka_note", ("magicka_bg",)),
    ("stamina_text", ("stamina_bg",)),
    ("bone", ("stamina_bg", "magicka_bg", "ember_bg")),
    ("stamina_note", SURFACES),
    ("magicka", ("ground", "panel")),
    ("stamina", ("ground", "panel")),
    ("chip_fg", ("chip_bg",)),
    ("gold_hi", ("badge_gold",)),
    ("dim", ("pill_muted", "raised", "head")),
    ("mute", ("panel", "pill_muted")),
]


class TestPalette(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        if QApplication is None:
            raise unittest.SkipTest("PyQt6 not available")

    def test_every_qss_key_exists_and_the_sheet_formats(self):
        known = set(theme.PALETTE) | set(theme.METRICS)
        keys = {name for _, name, _, _ in string.Formatter().parse(theme.QSS) if name}
        self.assertEqual(keys - known, set())
        sheet = theme.stylesheet()  # a missing key would raise KeyError
        self.assertIsNone(re.search(r"\{[a-z_]+\}", sheet))

    def test_palette_values_are_hex_and_names_used_by_the_painters_exist(self):
        for name, value in theme.PALETTE.items():
            self.assertRegex(value, r"^#[0-9a-f]{6}$", name)
        for colours in theme.SEVERITY.values():
            for name in colours:
                self.assertTrue(name is None or name in theme.PALETTE, name)

    def test_no_stray_hex_outside_the_palette(self):
        for fn in sorted(os.listdir(UI_DIR)):
            if fn.endswith(".py") and fn != "theme.py":
                with open(os.path.join(UI_DIR, fn), encoding="utf-8") as f:
                    self.assertEqual(re.findall(r"#[0-9a-fA-F]{6}\b", f.read()), [], fn)

    def test_text_contrast(self):
        for fg, bgs in TEXT_ON:
            for bg in bgs:
                ratio = contrast(rgb(fg), rgb(bg))
                self.assertGreaterEqual(ratio, MIN_CONTRAST, f"{fg} on {bg}: {ratio:.2f}")

    def test_severity_text_contrast_including_the_faded_group_subtitle(self):
        for colours in theme.SEVERITY.values():
            _, bg, fg, _ = colours
            self.assertGreaterEqual(contrast(rgb(fg), rgb(bg)), MIN_CONTRAST, (fg, bg))
            sub = blend(rgb(fg), rgb(bg), theme.SUB_ALPHA)
            self.assertGreaterEqual(contrast(sub, rgb(bg)), MIN_CONTRAST, ("sub", fg, bg))

    def test_conflict_group_band_contrast(self):
        background = rgb("ember_head")
        self.assertGreaterEqual(contrast(rgb("ember_text"), background), MIN_CONTRAST)
        self.assertGreaterEqual(
            contrast(blend(rgb("ember_text"), background, theme.SUB_ALPHA), background),
            MIN_CONTRAST,
        )
        self.assertGreaterEqual(contrast(rgb("ember"), background), MIN_CONTRAST)
        self.assertGreater(luminance(background), luminance(rgb("ember_row")))

    def test_selected_row_is_clearly_stronger_than_hover(self):
        base = luminance(rgb("ground"))
        hover = luminance(rgb("hover")) - base
        select = luminance(rgb("select")) - base
        self.assertGreater(select, 1.5 * hover)


class TestTypeScale(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        if QApplication is None:
            raise unittest.SkipTest("PyQt6 not available")

    def test_scale_is_ordered_and_nothing_is_below_the_minimum(self):
        scale = [theme.FS_XS, theme.FS_SM, theme.FS_MD, theme.FS_LG, theme.FS_XL, theme.FS_TITLE]
        self.assertEqual(scale, sorted(set(scale)))
        self.assertGreaterEqual(theme.FS_XS, 12)

    def test_stylesheet_font_sizes_are_on_the_scale(self):
        sizes = {float(s) for s in re.findall(r"font-size:\s*([\d.]+)px", theme.stylesheet())}
        self.assertTrue(sizes)
        self.assertLessEqual(
            sizes, {theme.FS_XS, theme.FS_SM, theme.FS_MD, theme.FS_LG, theme.FS_XL, theme.FS_TITLE}
        )

    def test_python_font_calls_use_the_scale_not_literals(self):
        for fn in sorted(os.listdir(UI_DIR)):
            if fn.endswith(".py") and fn != "theme.py":
                with open(os.path.join(UI_DIR, fn), encoding="utf-8") as f:
                    text = f.read()
                self.assertEqual(re.findall(r"theme\.font\([^()]*,\s*\d+\s*[,)]", text), [], fn)
                self.assertEqual(re.findall(r"font-size:\s*\d", text), [], fn)

    def test_spacing_tokens_are_on_the_four_pixel_grid(self):
        for v in (
            theme.SP_XS,
            theme.SP_S,
            theme.SP_M,
            theme.SP_L,
            theme.SP_XL,
            theme.GUTTER,
            theme.CONTROL_H,
        ):
            self.assertEqual(v % 4, 0, v)


@unittest.skipIf(QApplication is None, "PyQt6 not available")
class TestToolbarHeights(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def test_toolbar_controls_share_one_height(self):
        app = self.app
        dialog = KeybindDialog(lambda: DirVfs(os.path.join(FIXTURES, "golden")), "Test profile")
        self.addCleanup(dialog.deleteLater)
        self.addCleanup(dialog.reject)
        dialog.show()
        deadline = time.monotonic() + 10
        while dialog.result is None and time.monotonic() < deadline:
            app.processEvents()
            if dialog._worker is not None:
                dialog._worker.wait(50)
        controls = (
            dialog.filter_box,
            dialog.device,
            dialog.grouping,
            dialog.conflicts_only,
            dialog.rescan_btn,
        )
        self.assertEqual({w.height() for w in controls}, {theme.CONTROL_H})


if __name__ == "__main__":
    unittest.main()
