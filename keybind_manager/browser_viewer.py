"""Build a self-contained developer preview of the shared viewer."""

import base64
import json
from pathlib import Path

ASSETS = Path(__file__).parent / "assets/viewer"
FONTS = ASSETS.parent / "fonts"
FACES = ("Cinzel-Medium.ttf", "BarlowSemiCondensed-Medium.ttf")
SHARED_SCRIPTS = ("projection-contract.js", "browse-model.js", "unified.js")
SHARED_ASSETS = ("unified.css", *SHARED_SCRIPTS)


def render_html(data: dict) -> str:
    """Inline the shared application and a synthetic developer fixture."""
    encoded = json.dumps(data, ensure_ascii=True).replace("<", "\\u003c")
    css = (ASSETS / "unified.css").read_text(encoding="utf-8")
    for name in FACES:
        font = base64.b64encode((FONTS / name).read_bytes()).decode("ascii")
        css = css.replace(f"fonts/{name}", "data:font/ttf;base64," + font)
    for name in ("OFL-Cinzel.txt", "OFL-BarlowSemiCondensed.txt"):
        css += "\n/*\n" + (FONTS / name).read_text(encoding="utf-8") + "\n*/"
    html = (ASSETS / "unified.html").read_text(encoding="utf-8")
    policy = (
        "default-src 'none'; script-src 'unsafe-inline'; style-src 'unsafe-inline'; "
        "font-src data:; img-src data:; connect-src 'none'; base-uri 'none'; form-action 'none'"
    )
    html = html.replace(
        '<link rel="stylesheet" href="unified.css">',
        f'<meta http-equiv="Content-Security-Policy" content="{policy}"><style>{css}</style>',
    )
    html = html.replace(
        "<title>Keybind Manager</title>", "<title>Keybind Manager · Browser preview</title>"
    )
    for name in SHARED_SCRIPTS:
        script = (ASSETS / name).read_text(encoding="utf-8")
        html = html.replace(f'<script src="{name}"></script>', f"<script>{script}</script>")
    bootstrap = (
        f'<script type="application/json" id="browserSnapshot">{encoded}</script>\n'
        '<script>const previewSnapshot = JSON.parse(document.getElementById("browserSnapshot").textContent);'
        'unifiedViewer.start({mode: "offline", snapshot: previewSnapshot, refresh: () => previewSnapshot});'
        "</script>\n"
    )
    return html.replace("</body>", bootstrap + "</body>")
