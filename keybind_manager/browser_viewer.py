"""Build an offline browser document from the same snapshot as Magelight."""

import base64
import json
from pathlib import Path
from tempfile import NamedTemporaryFile

ASSETS = Path(__file__).parent / "assets/viewer"
FONTS = ASSETS.parent / "fonts"
FACES = ("Cinzel-Medium.ttf", "BarlowSemiCondensed-Medium.ttf")


def render_html(data: dict, *, preview: bool = False) -> str:
    """Embed a snapshot as inert JSON with every renderer resource inline."""
    encoded = json.dumps(data, ensure_ascii=True).replace("<", "\\u003c")
    css = (ASSETS / "viewer.css").read_text(encoding="utf-8")
    for name in FACES:
        font = base64.b64encode((FONTS / name).read_bytes()).decode("ascii")
        css = css.replace(f"fonts/{name}", "data:font/ttf;base64," + font)
    for name in ("OFL-Cinzel.txt", "OFL-BarlowSemiCondensed.txt"):
        css += "\n/*\n" + (FONTS / name).read_text(encoding="utf-8") + "\n*/"
    js = (ASSETS / "viewer.js").read_text(encoding="utf-8")
    html = (ASSETS / "index.html").read_text(encoding="utf-8")
    policy = (
        "default-src 'none'; script-src 'unsafe-inline'; style-src 'unsafe-inline'; "
        "font-src data:; img-src data:; connect-src 'none'; base-uri 'none'; form-action 'none'"
    )
    html = html.replace(
        '<link rel="stylesheet" href="viewer.css">',
        f'<meta http-equiv="Content-Security-Policy" content="{policy}"><style>{css}</style>',
    )
    html = html.replace("<body>", '<body class="preview">')
    caption = "Browser preview" if preview else "Offline browser viewer"
    html = html.replace('<div id="exit"><kbd>Esc</kbd> Close</div>', f"<div>{caption}</div>")
    html = html.replace(
        "</header>",
        '<button id="importButton" type="button" title="Read a local keybind JSON file">'
        'Import JSON…</button><input id="importSnapshot" type="file" '
        'accept=".json,application/json" hidden></header>',
    )
    return html.replace(
        '<script src="viewer.js"></script>',
        f'<script type="application/json" id="browserSnapshot">{encoded}</script>'
        f"<script>{js}</script>",
    )


def export_html(path: Path, data: dict, *, validate=None, preview: bool = False) -> None:
    """Stage the document and preserve any previous export if validation fails."""
    with NamedTemporaryFile(dir=path.parent, delete=False) as temp:
        staged = Path(temp.name)
    try:
        staged.write_text(render_html(data, preview=preview), encoding="utf-8")
        if validate is not None:
            validate()
        staged.replace(path)
    finally:
        staged.unlink(missing_ok=True)
