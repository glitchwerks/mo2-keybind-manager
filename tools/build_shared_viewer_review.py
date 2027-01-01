"""Build a self-contained synthetic review for the shared frontend in real hosts."""

import argparse
import base64
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
ASSETS = ROOT / "keybind_manager/assets/viewer"
FONTS = ASSETS.parent / "fonts"
FIXTURE = ROOT / "tests/fixtures/shared_projection.json"
SCENARIOS = ROOT / "tests/shared-browse-dom.cjs"


def _inline_script(source: str) -> str:
    if "</script" in source.lower():
        raise ValueError("Script cannot safely be embedded in a review document")
    return f"<script>\n{source}\n</script>"


def render_review(mode: str, *, checks: bool = False) -> str:
    """Use the exact frontend, common DOM scenarios and committed synthetic data."""
    if mode not in {"mo2", "game", "offline"}:
        raise ValueError("Unsupported review mode")
    html = (ASSETS / "unified.html").read_text(encoding="utf-8")
    css = (ASSETS / "unified.css").read_text(encoding="utf-8")
    for face in ("Cinzel-Medium.ttf", "BarlowSemiCondensed-Medium.ttf"):
        font = base64.b64encode((FONTS / face).read_bytes()).decode("ascii")
        css = css.replace(f"fonts/{face}", f"data:font/ttf;base64,{font}")
    for license_name in ("OFL-Cinzel.txt", "OFL-BarlowSemiCondensed.txt"):
        css += "\n/*\n" + (FONTS / license_name).read_text(encoding="utf-8") + "\n*/"
    if "</style" in css.lower():
        raise ValueError("Stylesheet cannot safely be embedded in a review document")
    html = html.replace('<link rel="stylesheet" href="unified.css">', f"<style>{css}</style>")
    for name in ("projection-contract.js", "browse-model.js", "unified.js"):
        tag = f'<script src="{name}"></script>'
        if tag not in html:
            raise ValueError(f"Review entry point is missing {name}")
        html = html.replace(tag, _inline_script((ASSETS / name).read_text(encoding="utf-8")))

    snapshot = json.loads(FIXTURE.read_text(encoding="utf-8"))["projection"]
    payload = json.dumps(snapshot, ensure_ascii=True).replace("<", "\\u003c")
    scripts = f'<script id="reviewSnapshot" type="application/json">{payload}</script>'
    setup = f"""
const reviewSnapshot = JSON.parse(document.getElementById('reviewSnapshot').textContent);
const reviewMode = {json.dumps(mode)};
"""
    if checks:
        scripts += _inline_script(SCENARIOS.read_text(encoding="utf-8"))
        setup += """
sharedBrowseDom.run({snapshot: reviewSnapshot, mode: reviewMode}).then(report => {
  window.sharedBrowseResult = report;
  sharedBrowseDom.showReport(report);
}).catch(error => {
  const message = document.createElement('pre');
  message.textContent = 'DOM TEST FAILED: ' + String(error);
  message.style.cssText = 'position:fixed;inset:1rem;z-index:9999;background:#211;color:#fff';
  document.body.appendChild(message);
});
"""
    else:
        setup += """
window.review = unifiedViewer.start({
  mode: reviewMode,
  snapshot: reviewSnapshot,
  refresh: () => Promise.resolve(reviewSnapshot),
});
"""
    return html.replace("</body>", scripts + _inline_script(setup) + "</body>")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--mode", choices=("mo2", "game", "offline"), required=True)
    parser.add_argument("--checks", action="store_true", help="Run the common DOM scenarios")
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(render_review(args.mode, checks=args.checks), encoding="utf-8")
    print(args.output)


if __name__ == "__main__":
    main()
