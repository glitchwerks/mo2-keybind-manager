"""Correlate typed Papyrus GlobalVariable key lookups with selected ESS values."""

from __future__ import annotations

import argparse
import json
from collections import Counter
from pathlib import Path

from keybind_manager.discovery import MAX_REPORT_BYTES, load_report
from keybind_manager.parsers.ess import LIMIT, read_save
from keybind_manager.parsers.global_keymaps import _global_sites, analyze_global_values
from tools.probe_pex_saved_values import _MAX_SAVES, _digest


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--pex-report", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("saves", nargs="+", type=Path)
    args = parser.parse_args(argv)
    if len(args.saves) > _MAX_SAVES or any(path.suffix.casefold() != ".ess" for path in args.saves):
        raise ValueError("Expected a bounded list of ESS saves")
    if len({path.resolve() for path in args.saves}) != len(args.saves):
        raise ValueError("Duplicate selected ESS save")
    destination = args.output.resolve()
    if (
        args.output.exists()
        or args.output.is_symlink()
        or any(destination.is_relative_to(path.parent.resolve()) for path in args.saves)
    ):
        raise ValueError("Diagnostic output must be a new file outside the save directories")

    pex_digest = _digest(args.pex_report, MAX_REPORT_BYTES)
    pex_report = load_report(args.pex_report)
    selected = _global_sites(pex_report)
    if len(selected) * len(args.saves) > 65_536:
        raise ValueError("Combined global observation budget exceeded")
    saves = []
    digests = set()
    budget = MAX_REPORT_BYTES
    for path in args.saves:
        before = _digest(path, LIMIT)
        if before in digests:
            raise ValueError("Duplicate selected ESS save")
        digests.add(before)
        result = analyze_global_values(pex_report, read_save(str(path), include_globals=True))
        if _digest(path, LIMIT) != before:
            raise ValueError("Save changed during global analysis")
        budget -= len(json.dumps(result, allow_nan=False))
        if budget < 0:
            raise ValueError("Global observation byte budget exceeded")
        saves.append({"ess_sha256": before, **result})
    if _digest(args.pex_report, MAX_REPORT_BYTES) != pex_digest:
        raise ValueError("PEX report changed during global analysis")

    result = {
        "schema": 1,
        "method": "Typed GlobalVariable key argument, exact saved static instance reference and saved GlobalData type 3 value; executed action and context remain provisional.",
        "pex_report_sha256": pex_digest,
        "selected_sites": len(selected),
        "saves": saves,
    }
    encoded = json.dumps(result, indent=2, allow_nan=False).encode("utf-8")
    if len(encoded) > MAX_REPORT_BYTES:
        raise ValueError("Global observation byte budget exceeded")
    with args.output.open("xb") as stream:
        stream.write(encoded)
    print(
        json.dumps(
            {
                "sites": len(selected),
                "saves": len(saves),
                "statuses": Counter(
                    row["status"] for save in saves for row in save["observations"]
                ),
            },
            indent=2,
        )
    )


if __name__ == "__main__":
    main()
