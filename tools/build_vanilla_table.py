"""Build keybind_manager/assets/controlmap_vanilla.json from a controlmap.txt.

The plugin falls back to this table when no mod ships a loose controlmap.txt,
so it never has to read the game's BSA. Only (context, event, keyboard,
mouse, gamepad) facts are kept, not Bethesda's file.

    python tools/build_vanilla_table.py path/to/vanilla/controlmap.txt
"""
import argparse
import json
import os
import sys

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, REPO_ROOT)

from keybind_manager.parsers.controlmap import BUNDLED, scan_controlmap  # noqa: E402
from keybind_manager.vfs import read_text  # noqa: E402


def build_rows(text: str) -> list[list[str]]:
    fields, _warnings = scan_controlmap(text)
    rows: dict[tuple, dict[str, str]] = {}
    for f in fields:
        rows.setdefault((f.line, f.context, f.event), {})[f.device] = f.text
    return [[ctx, event, cols["keyboard"], cols["mouse"], cols["gamepad"]]
            for (_line, ctx, event), cols in sorted(rows.items())]


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("controlmap", help="vanilla controlmap.txt (extracted from the game BSA)")
    ap.add_argument("-o", "--output", default=BUNDLED)
    args = ap.parse_args(argv)
    rows = build_rows(read_text(args.controlmap))
    with open(args.output, "w", encoding="utf-8", newline="\n") as f:
        json.dump({"source": "Skyrim SE controlmap.txt (generated)", "rows": rows}, f, indent=1)
        f.write("\n")
    print(f"Wrote {len(rows)} events to {args.output}")


if __name__ == "__main__":
    main()
