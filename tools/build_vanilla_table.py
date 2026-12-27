"""Build keybind_manager/assets/controlmap_vanilla.json from controlmap.txt files.

The plugin falls back to this table when no mod ships a loose controlmap.txt,
so it never has to read the game's BSA. Only (context, event, keyboard,
mouse, gamepad) facts are kept, not Bethesda's file.

    python tools/build_vanilla_table.py path/to/vanilla/controlmap.txt
    python tools/build_vanilla_table.py modA/controlmap.txt modB/controlmap.txt ...

With one file, its values are taken as they are. With several (copies shipped
by different mods, each changing a few keys), every column takes the value
most files agree on, and an event is kept when at least half of the files
that have its context list it, so one mod's remaps or added events do not
leak in. Ties go to the earlier file.
"""

import argparse
import json
import os
import sys
from collections import Counter

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, REPO_ROOT)

from keybind_manager.parsers.controlmap import BUNDLED, DEVICES, scan_controlmap  # noqa: E402
from keybind_manager.vfs import read_text  # noqa: E402


def _events(text: str) -> dict[tuple[str, str], dict[str, str]]:
    """(context, event) -> {device: column text}, in file order."""
    fields, _warnings = scan_controlmap(text)
    out: dict[tuple[str, str], dict[str, str]] = {}
    for f in fields:
        out.setdefault((f.context, f.event), {})[f.device] = f.text
    return out


def build_rows(*texts: str) -> list[list[str]]:
    files = [_events(t) for t in texts]
    order: list[tuple[str, str]] = []
    for events in sorted(files, key=len, reverse=True):  # fullest file sets the order
        order += [k for k in events if k not in order]
    rows = []
    for ctx, event in order:
        having_ctx = [e for e in files if any(c == ctx for c, _ in e)]
        votes = [e[(ctx, event)] for e in files if (ctx, event) in e]
        if 2 * len(votes) < len(having_ctx):
            continue
        cols = [Counter(v[d] for v in votes).most_common(1)[0][0] for d in DEVICES]
        rows.append([ctx, event, *cols])
    return rows


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("controlmap", nargs="+", help="controlmap.txt file(s)")
    ap.add_argument("-o", "--output", default=BUNDLED)
    ap.add_argument(
        "--source",
        default="Skyrim SE controlmap.txt (generated)",
        help="provenance note stored in the table",
    )
    args = ap.parse_args(argv)
    rows = build_rows(*(read_text(p) for p in args.controlmap))
    with open(args.output, "w", encoding="utf-8", newline="\n") as f:
        f.write(f'{{"source": {json.dumps(args.source)},\n "rows": [\n')
        f.write(",\n".join(f"  {json.dumps(r)}" for r in rows))
        f.write("\n ]}\n")
    print(f"Wrote {len(rows)} events to {args.output}")


if __name__ == "__main__":
    main()
