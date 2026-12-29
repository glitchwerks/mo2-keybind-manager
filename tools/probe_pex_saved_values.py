"""Correlate typed PEX keymap and key-use candidates with integer observations."""

from __future__ import annotations

import argparse
import json
import struct
from collections import Counter
from pathlib import Path

from keybind_manager.discovery import MAX_REPORT_BYTES, load_report
from keybind_manager.parsers.ess import LIMIT, read_save
from keybind_manager.parsers.pex_saved_values import (
    _MAX_SITES,
    _call_sites,
    _member_sites,
    analyze_saved_values,
)
from keybind_manager.parsers.pex_saved_values import _digest as _digest
from keybind_manager.parsers.pex_saved_values import _report_sites as _report_sites
from keybind_manager.parsers.pex_saved_values import _valid_locator as _valid_locator

_MAX_SAVES = 64


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--pex-report", required=True, type=Path)
    parser.add_argument("saves", nargs="+", type=Path)
    parser.add_argument("--output", type=Path, help="Optional private site-index report")
    args = parser.parse_args(argv)
    try:
        if len(args.saves) > _MAX_SAVES:
            raise ValueError("Too many save inputs")
        if args.output is not None and (args.output.exists() or args.output.is_symlink()):
            raise ValueError("Output must be a new file")
        report_digest = _digest(args.pex_report, MAX_REPORT_BYTES)
        report = load_report(args.pex_report)
        if _digest(args.pex_report, MAX_REPORT_BYTES) != report_digest:
            raise ValueError("PEX report changed while reading")
        selected = _member_sites(report)
        calls = _call_sites(report)
        if (len(selected) + len(calls)) * len(args.saves) > _MAX_SITES:
            raise ValueError("Combined typed PEX member observation budget exceeded")
        summaries = []
        statuses = Counter()
        unknown = Counter()
        call_summaries = []
        call_statuses = Counter()
        call_unknown = Counter()
        private = []
        digests = set()
        for index, path in enumerate(args.saves):
            save_digest = _digest(path, LIMIT)
            if save_digest in digests:
                raise ValueError("Duplicate selected ESS save")
            digests.add(save_digest)
            result = analyze_saved_values(report, read_save(str(path)))
            if _digest(path, LIMIT) != save_digest:
                raise ValueError("ESS input changed while reading")
            summary = result["summary"]
            summaries.append(summary)
            statuses.update(summary["status_counts"])
            unknown.update(summary["unknown_raw_value_counts"])
            call_summary = result["call_summary"]
            call_summaries.append(call_summary)
            call_statuses.update(call_summary["status_counts"])
            call_unknown.update(call_summary["unknown_raw_value_counts"])
            if args.output is not None:
                private.append({"save_index": index, "ess_sha256": save_digest, **result})
        aggregate = {
            "save_count": len(summaries),
            "selected_sites": len(selected),
            "status_counts": dict(statuses),
            "unknown_raw_value_counts": dict(unknown),
            "per_save": summaries,
            "call_evidence": {
                "selected_sites": len(calls),
                "status_counts": dict(call_statuses),
                "unknown_raw_value_counts": dict(call_unknown),
                "per_save": call_summaries,
            },
        }
        if args.output is not None:
            payload = {
                "schema": 1,
                "method": "Provisional PEX member values from unique static ESS attachments and "
                "separate literal or saved call arguments; site_index refers to the fingerprinted "
                "input PEX report. Execution and actions remain unverified.",
                "scope_status": "unverified",
                "pex_report_sha256": report_digest,
                "summary": aggregate,
                "saves": private,
            }
            try:
                with args.output.open("x", encoding="utf-8") as stream:
                    stream.write(json.dumps(payload, indent=2) + "\n")
            except FileExistsError as exc:
                raise ValueError("Output must be a new file") from exc
        print(json.dumps(aggregate, indent=2))
    except (ValueError, OSError, struct.error) as exc:
        parser.error(str(exc) if isinstance(exc, ValueError) else "Unable to read diagnostic data")


if __name__ == "__main__":
    main()
