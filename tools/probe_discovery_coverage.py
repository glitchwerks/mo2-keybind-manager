"""Summarize private discovery reports without exposing names, hashes or binding rows."""

from __future__ import annotations

import argparse
import json
from pathlib import Path

from keybind_manager.discovery import (
    load_report,
    merge_observations,
    read_observation_report,
    summarize,
)


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("reports", type=Path, nargs="+")
    parser.add_argument("--inventory", type=Path, required=True)
    parser.add_argument("--output", type=Path)
    args = parser.parse_args(argv)
    try:
        inventory = load_report(args.inventory).get("plain_skyui_mcm_candidate_mods")
        if not isinstance(inventory, list) or any(
            not isinstance(name, str) or not name.strip() for name in inventory
        ):
            raise ValueError("Invalid candidate inventory")
        reports = [read_observation_report(path) for path in args.reports]
        combined = summarize(
            merge_observations(row for report in reports for row in report.observations), inventory
        )
        combined["complete_reports"] = sum(report.complete is True for report in reports)
        combined["incomplete_reports"] = sum(report.complete is False for report in reports)
        combined["unknown_completeness_reports"] = sum(
            report.complete is None for report in reports
        )
        combined["observations_in_incomplete_reports"] = sum(
            len(report.observations) for report in reports if report.complete is False
        )
        result = {
            "individual_reports": [
                {
                    **summarize(merge_observations(report.observations), inventory),
                    "report_kind": report.kind.value,
                    "report_complete": report.complete,
                }
                for report in reports
            ],
            "combined": combined,
        }
        output = json.dumps(result, indent=2) + "\n"
        if args.output:
            for path in [args.inventory, *args.reports]:
                if args.output.resolve() == path.resolve() or (
                    args.output.exists() and args.output.samefile(path)
                ):
                    raise ValueError("Output must be distinct from input reports")
            args.output.write_text(output, encoding="utf-8")
        print(output, end="")
    except (OSError, ValueError) as exc:
        # Input paths may include save names. Keep diagnostics suitable for console output.
        parser.error(str(exc) if isinstance(exc, ValueError) else "Unable to read or write report")


if __name__ == "__main__":
    main()
