"""Hand-drawn icons and key caps, shared by the table delegate and the widgets.

Icons are the mockup's 24-unit line icons drawn with QPainter, so the plugin
needs no SVG image plugin.
"""

from __future__ import annotations

from PyQt6.QtCore import QPointF, QRectF, Qt
from PyQt6.QtGui import QColor, QFont, QFontMetrics, QIcon, QPainter, QPainterPath, QPen, QPixmap

from . import theme


def paint_icon(p: QPainter, rect: QRectF, name: str, color: QColor) -> None:
    """Draw a 24-unit icon scaled into ``rect``."""
    p.save()
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    p.translate(rect.topLeft())
    s = min(rect.width(), rect.height()) / 24.0
    p.scale(s, s)
    pen = QPen(color, 2.0)
    pen.setCapStyle(Qt.PenCapStyle.RoundCap)
    pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
    p.setPen(pen)
    p.setBrush(Qt.BrushStyle.NoBrush)

    def line(*pts):
        path = QPainterPath(QPointF(*pts[0]))
        for pt in pts[1:]:
            path.lineTo(QPointF(*pt))
        p.drawPath(path)

    def dot(x, y):
        line((x, y), (x + 0.01, y))

    if name == "conflict":
        line((12, 3), (2, 21), (22, 21), (12, 3))
        line((12, 10), (12, 15))
        dot(12, 18)
    elif name == "overlap":
        line((12, 3), (21, 8), (12, 13), (3, 8), (12, 3))
        line((3, 13), (12, 18), (21, 13))
    elif name in ("modifier", "info", "same"):
        p.drawEllipse(QPointF(12, 12), 9, 9)
        if name == "info":
            line((12, 11), (12, 16))
            dot(12, 8)
        elif name == "modifier":
            line((12, 7), (12, 13))
            dot(12, 16.5)
        else:
            line((8, 12), (16, 12))
    elif name == "unpaired":
        dashed = QPen(pen)
        dashed.setDashPattern([1.5, 1.5])
        p.setPen(dashed)
        p.drawEllipse(QPointF(12, 12), 9, 9)
        p.setPen(pen)
        path = QPainterPath(QPointF(9.5, 9.5))
        path.arcTo(QRectF(9.5, 7, 5, 5), 180, -250)
        path.lineTo(QPointF(12, 13.5))
        p.drawPath(path)
        dot(12, 17)
    elif name == "open":
        line((14, 3), (21, 3), (21, 10))
        line((10, 14), (21, 3))
        line((19, 14), (19, 21), (3, 21), (3, 5), (10, 5))
    elif name == "rescan":
        path = QPainterPath()
        path.arcMoveTo(QRectF(3, 3, 18, 18), 30)
        path.arcTo(QRectF(3, 3, 18, 18), 30, 300)
        p.drawPath(path)
        line((21, 3), (21, 8), (16, 8))
    elif name == "search":
        p.drawEllipse(QPointF(11, 11), 7, 7)
        line((20, 20), (16.5, 16.5))
    elif name == "keyboard":
        p.drawRoundedRect(QRectF(2, 5, 20, 14), 2, 2)
        for y in (9, 13):
            for x in (6, 10, 14, 18):
                dot(x, y)
        line((8, 16), (16, 16))
    elif name == "mouse":
        p.drawRoundedRect(QRectF(5, 2, 14, 20), 7, 7)
        line((5, 10), (19, 10))
        line((12, 2), (12, 10))
    elif name == "gamepad":
        outline = QPainterPath(QPointF(8, 5))
        outline.lineTo(QPointF(16, 5))
        outline.cubicTo(QPointF(21, 5), QPointF(23, 18), QPointF(20, 19))
        outline.cubicTo(QPointF(18, 20), QPointF(15, 15), QPointF(14, 15))
        outline.lineTo(QPointF(10, 15))
        outline.cubicTo(QPointF(8, 15), QPointF(6, 20), QPointF(4, 19))
        outline.cubicTo(QPointF(1, 18), QPointF(3, 5), QPointF(8, 5))
        p.drawPath(outline)
        line((5, 10), (11, 10))
        line((8, 7), (8, 13))
        dot(16, 9)
        dot(19, 12)
    elif name in ("eye", "eye_off"):
        outline = QPainterPath(QPointF(21, 12))
        outline.cubicTo(QPointF(18.6, 16), QPointF(15.6, 18), QPointF(12, 18))
        outline.cubicTo(QPointF(8.4, 18), QPointF(5.4, 16), QPointF(3, 12))
        outline.cubicTo(QPointF(5.4, 8), QPointF(8.4, 6), QPointF(12, 6))
        outline.cubicTo(QPointF(15.6, 6), QPointF(18.6, 8), QPointF(21, 12))
        p.drawPath(outline)
        p.drawEllipse(QPointF(12, 12), 2.5, 2.5)
        if name == "eye_off":
            line((4, 4), (20, 20))
    elif name == "chevron_down":
        line((6, 9), (12, 15), (18, 9))
    elif name == "chevron_left":
        line((15, 6), (9, 12), (15, 18))
    elif name == "chevron_right":
        line((9, 6), (15, 12), (9, 18))
    p.restore()


def make_icon(name: str, color: QColor, size: int = 16) -> QIcon:
    pm = QPixmap(size * 2, size * 2)
    pm.setDevicePixelRatio(2.0)
    pm.fill(Qt.GlobalColor.transparent)
    p = QPainter(pm)
    paint_icon(p, QRectF(0, 0, size, size), name, color)
    p.end()
    return QIcon(pm)


def _cap(
    p: QPainter | None,
    x: float,
    y: float,
    h: float,
    text: str,
    f: QFont,
    border: QColor,
    fill: QColor,
    fg: QColor,
    pad: float,
    min_w: float = 0,
) -> float:
    w = max(QFontMetrics(f).horizontalAdvance(text) + 2 * pad, min_w)
    if p is None:
        return w
    r = QRectF(x, y, w, h)
    p.setPen(QPen(border, 1))
    p.setBrush(fill)
    p.drawRoundedRect(r.adjusted(0.5, 0.5, -0.5, -0.5), theme.RADIUS, theme.RADIUS)
    p.setPen(fg)
    p.setFont(f)
    p.drawText(r, Qt.AlignmentFlag.AlignCenter, text)
    return w


def paint_chord(
    p: QPainter | None,
    x: float,
    y: float,
    mods: list[str],
    key: str | None,
    *,
    big: bool,
    key_fg: QColor,
    key_border: QColor,
) -> float:
    """Modifier chips, '+' and the key cap from (x, y); returns the end x.

    With ``p`` None nothing is drawn: the call only measures. With ``key`` None,
    only the modifiers and the separators between them are shown.
    """
    px = theme.FS_LG if big else theme.FS_XS
    key_px = theme.FS_XL if big else theme.FS_XS
    h = 30 if big else 20
    f = theme.font(theme.MONO, px)
    kf = theme.font(theme.MONO, key_px)
    plus = theme.font(theme.BODY, px - 1)
    if p is not None:
        p.save()
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
    for i, m in enumerate(mods):
        x += _cap(
            p,
            x,
            y,
            h,
            m,
            f,
            theme.color("chip_border"),
            theme.color("chip_bg"),
            theme.color("chip_fg"),
            8,
        )
        if i + 1 < len(mods) or key is not None:
            x += 4
            if p is not None:
                p.setPen(theme.color("mute"))
                p.setFont(plus)
                p.drawText(QRectF(x, y, 10, h), Qt.AlignmentFlag.AlignCenter, "+")
            x += 14
    if key is not None:
        x += _cap(
            p, x, y, h, key, kf, key_border, theme.color("well"), key_fg, 12 if big else 8, 22
        )
    if p is not None:
        p.restore()
    return x
