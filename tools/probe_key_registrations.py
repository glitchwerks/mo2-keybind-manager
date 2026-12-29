"""Measure SKSE registration coverage using a local profile and co-save."""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
from contextlib import ExitStack
from dataclasses import asdict
from pathlib import Path

from keybind_manager.keycodes import is_valid_code
from keybind_manager.parsers.skse_registration import Registration, read_registrations

MAX_RUNTIME_REPORT_BYTES = 16 * 1024 * 1024
MAX_PEX_BYTES = 16 * 1024 * 1024
HEX_HANDLE = re.compile(r"[0-9a-fA-F]{16}")
RUNTIME_VERSION = re.compile(r"[0-9]+\.[0-9]+\.[0-9]+(?:\.[0-9]+)?")
KEYMAP_MARKERS = {
    "AddKeyMapOption",
    "AddKeyMapOptionST",
    "OnOptionKeyMapChange",
    "OnKeyMapChangeST",
}
SOURCE_MARKERS = (
    "RegisterForKey",
    "RegisterForControl",
    "IsKeyPressed",
    "GetNthKeyPressed",
    "GetMappedKey",
    "OnKeyDown",
    "OnKeyUp",
    *sorted(KEYMAP_MARKERS),
)


def save_digest(path: Path) -> str:
    """Identify a co-save without embedding its contents in evidence files."""
    with path.open("rb") as file:
        return hashlib.file_digest(file, "sha256").hexdigest()


def _loose_directory(folder: Path, directory: str) -> Path | None:
    """Find a direct child directory using MO2's case-insensitive naming."""
    if not folder.is_dir():
        return None
    target = folder / directory
    if target.is_dir():
        return target
    return next(
        (
            child
            for child in folder.iterdir()
            if child.name.casefold() == directory.casefold() and child.is_dir()
        ),
        None,
    )


def mod_providers(
    modlist: Path, mods: Path, names: set[str], *, directory: str = ""
) -> dict[str, list[str]]:
    """Find exact loose file providers ordered by MO2 priority, highest first."""
    providers: dict[str, list[str]] = {}
    if not names:
        return providers
    for line in modlist.read_text(encoding="utf-8-sig").splitlines():
        if not line.startswith("+"):
            continue
        mod = line[1:]
        folder = _loose_directory(mods / mod, directory)
        if folder is None:
            continue
        for file in folder.iterdir():
            if file.is_file() and file.name.casefold() in names:
                providers.setdefault(file.name.casefold(), []).append(mod)
    return providers


def source_markers(modlist: Path, mods: Path, candidates: set[str], form_matches: set[str]) -> dict:
    """Measure PEX string markers in active candidate mods' loose scripts.

    This is a source-family heuristic. Markers may be unused or overridden,
    and the presence of a name provides no evidence of its actual invocation.
    """
    patterns = {
        marker: len(marker).to_bytes(2, "big") + marker.lower().encode("ascii")
        for marker in SOURCE_MARKERS
    }
    candidate_markers = {}
    skipped = 0
    active = {
        line[1:]
        for line in modlist.read_text(encoding="utf-8-sig").splitlines()
        if line.startswith("+")
    }
    for candidate in sorted(active & candidates, key=str.casefold):
        folder = _loose_directory(mods / candidate, "Scripts")
        if folder is None:
            continue
        found = set()
        for file in folder.iterdir():
            if not file.is_file() or file.suffix.casefold() != ".pex":
                continue
            try:
                with file.open("rb") as stream:
                    data = stream.read(MAX_PEX_BYTES + 1)
            except OSError:
                skipped += 1
                continue
            if len(data) > MAX_PEX_BYTES:
                skipped += 1
                continue
            data = data.lower()
            found.update(marker for marker, pattern in patterns.items() if pattern in data)
        candidate_markers[candidate] = sorted(found, key=str.casefold)
    keymap_candidates = {
        candidate
        for candidate, markers in candidate_markers.items()
        if KEYMAP_MARKERS.intersection(markers)
    }
    return {
        "scanned_candidates": len(candidate_markers),
        "skipped_pex_files": skipped,
        "marker_candidate_counts": {
            marker: sum(marker in markers for markers in candidate_markers.values())
            for marker in SOURCE_MARKERS
        },
        "keymap_candidates": len(keymap_candidates),
        "keymap_candidates_without_form_hint": len(keymap_candidates - form_matches),
        "candidate_markers": candidate_markers,
    }


def make_request(path: Path, digest: str, handles: set[int]) -> str:
    """Prepare a bounded request for the runtime companion on the next load."""
    if not handles or len(handles) > 4096 or "\n" in path.stem or "\r" in path.stem:
        raise ValueError("runtime request requires 1–4096 handles and a single-line save name")
    return "\n".join(["KBM1", digest, path.stem, *(f"{h:016x}" for h in sorted(handles)), ""])


def _hex_handle(value: object) -> bool:
    """Check the native report's fixed-width unsigned handle representation."""
    return isinstance(value, str) and HEX_HANDLE.fullmatch(value) is not None


def read_runtime(path: Path, cosave: Path, digest: str, handles: set[int]) -> dict[int, dict]:
    """Validate matching request metadata without attesting the loaded file."""
    with path.open("rb") as file:
        content = file.read(MAX_RUNTIME_REPORT_BYTES + 1)
    if len(content) > MAX_RUNTIME_REPORT_BYTES:
        raise ValueError("runtime report size limit exceeded")
    data = json.loads(content.decode("utf-8"))
    if (
        not isinstance(data, dict)
        or type(data.get("schema")) is not int
        or data.get("schema") != 1
        or not isinstance(data.get("runtime_version"), str)
        or not RUNTIME_VERSION.fullmatch(data["runtime_version"])
        or data.get("cosave_sha256") != digest
        or data.get("save_name") != cosave.stem
        or not isinstance(data.get("recipients"), list)
    ):
        raise ValueError("invalid runtime report or unmatched request metadata")
    result = {}
    for recipient in data["recipients"]:
        if not isinstance(recipient, dict) or not _hex_handle(recipient.get("saved_handle")):
            raise ValueError("invalid saved recipient handle")
        handle = int(recipient["saved_handle"], 16)
        if handle in result or handle not in handles:
            raise ValueError("unexpected runtime recipient")
        if "runtime_handle" not in recipient or (
            recipient["runtime_handle"] is not None and not _hex_handle(recipient["runtime_handle"])
        ):
            raise ValueError("invalid runtime recipient handle")
        scripts = recipient.get("scripts")
        if (
            not isinstance(scripts, list)
            or not all(isinstance(script, str) and script.strip() for script in scripts)
            or len({script.casefold() for script in scripts}) != len(scripts)
            or (recipient["runtime_handle"] is None and scripts)
        ):
            raise ValueError("invalid runtime script names")
        result[handle] = recipient
    if result.keys() != handles:
        raise ValueError("incomplete runtime recipient list")
    return result


def measure(
    rows: list[Registration],
    providers: dict[str, list[str]],
    candidates: set[str],
    runtime: dict[int, dict],
    script_providers: dict[str, list[str]] | None = None,
) -> dict:
    """Count candidate matches without treating subscriptions as complete binds."""
    matches: set[str] = set()
    all_providers: set[str] = set()
    script_matches: set[str] = set()
    all_script_providers: set[str] = set()
    script_providers = script_providers or {}
    valid_keys = 0
    controls = 0
    evidence = []
    for row in rows:
        origins = providers.get((row.form_plugin_hint or "").casefold(), [])
        candidate = origins[-1] if origins else None
        valid_key = isinstance(row.value, int) and is_valid_code(row.value)
        valid_keys += valid_key
        controls += row.event == "control"
        if valid_key and candidate:
            all_providers.add(candidate)
            if candidate in candidates:
                matches.add(candidate)
        observation = runtime.get(row.handle)
        script_origins = {
            script: script_providers.get(f"{script.casefold()}.pex", [])
            for script in (observation["scripts"] if observation else [])
        }
        original_script_providers = {origins[-1] for origins in script_origins.values() if origins}
        if valid_key:
            all_script_providers.update(original_script_providers)
            script_matches.update(original_script_providers & candidates)
        evidence.append(
            {
                **asdict(row),
                "handle": f"{row.handle:016x}",
                "valid_key": valid_key,
                "loose_plugin_providers": origins,
                "candidate_form_provider": candidate,
                "runtime": observation,
                "runtime_script_providers": script_origins,
                "candidate_script_providers": sorted(original_script_providers, key=str.casefold),
            }
        )
    return {
        "registration_count": len(rows),
        "valid_key_registrations": valid_keys,
        "control_registrations": controls,
        "distinct_recipients": len({row.handle for row in rows}),
        "valid_key_form_providers": len(all_providers),
        "valid_key_script_providers": len(all_script_providers),
        "candidate_count": len(candidates),
        "candidate_matches": sorted(matches, key=str.casefold),
        "runtime_script_candidate_matches": sorted(script_matches, key=str.casefold),
        "runtime_resolved_recipients": sum(bool(row["scripts"]) for row in runtime.values()),
        "registrations": evidence,
    }


def _new_destinations(output: Path, request: Path | None) -> list[Path]:
    """Require distinct new destinations before creating either artifact."""
    paths = [output] if request is None else [output, request]
    # Reject all existing destinations, including aliases of any source file.
    if any(path.exists() or path.is_symlink() for path in paths):
        raise ValueError("Diagnostic output and request must be new files")
    resolved = [path.resolve() for path in paths]
    if len(resolved) != len(set(resolved)):
        raise ValueError("Diagnostic output and request must be distinct files")
    return resolved


def _write_destinations(destinations: list[Path], payloads: list[str]) -> None:
    """Create all artifacts exclusively and remove only our files on failure."""
    created: list[tuple[Path, os.stat_result]] = []
    try:
        with ExitStack() as stack:
            streams = []
            for path in destinations:
                stream = stack.enter_context(path.open("x", encoding="utf-8"))
                created.append((path, os.fstat(stream.fileno())))
                streams.append(stream)
            for stream, payload in zip(streams, payloads):
                stream.write(payload)
    except OSError as error:
        # The streams have closed, which permits cleanup on Windows. Check
        # identity before unlinking in case another process replaced a file.
        for path, identity in created:
            try:
                if os.path.samestat(path.stat(follow_symlinks=False), identity):
                    path.unlink()
            except FileNotFoundError:
                pass
            except OSError as cleanup_error:
                error.add_note(f"Unable to clean up {path}: {cleanup_error}")
        raise


def main() -> None:
    """Produce a private JSON report and optionally a game-load request."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("cosave", type=Path)
    parser.add_argument("--modlist", type=Path, required=True)
    parser.add_argument("--mods", type=Path, required=True)
    parser.add_argument("--inventory", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--request", type=Path)
    parser.add_argument("--runtime-json", type=Path)
    parser.add_argument(
        "--source-markers", action="store_true", help="Count loose candidate PEX markers"
    )
    args = parser.parse_args()
    _new_destinations(args.output, args.request)
    digest = save_digest(args.cosave)
    rows = read_registrations(args.cosave)
    if digest != save_digest(args.cosave):
        raise ValueError("co-save changed during measurement")
    handles = {row.handle for row in rows}
    names = {row.form_plugin_hint.casefold() for row in rows if row.form_plugin_hint}
    providers = mod_providers(args.modlist, args.mods, names)
    inventory = json.loads(args.inventory.read_text(encoding="utf-8-sig"))
    candidates = set(inventory["plain_skyui_mcm_candidate_mods"])
    runtime = (
        read_runtime(args.runtime_json, args.cosave, digest, handles) if args.runtime_json else {}
    )
    script_names = {
        f"{script.casefold()}.pex" for row in runtime.values() for script in row["scripts"]
    }
    script_providers = mod_providers(args.modlist, args.mods, script_names, directory="Scripts")
    report = measure(rows, providers, candidates, runtime, script_providers)
    report["cosave_sha256"] = digest
    report["method"] = (
        "Provisional loose plugin and attached script attribution. "
        "Subscriptions do not establish action coverage."
    )
    if args.source_markers:
        report["source_markers"] = source_markers(
            args.modlist, args.mods, candidates, set(report["candidate_matches"])
        )
    payloads = [json.dumps(report, indent=2) + "\n"]
    if args.request:
        payloads.append(make_request(args.cosave, digest, handles))
    # Recheck both after analysis, then exclusively create both before writing.
    # Exclusive creation also protects files appearing after this last check.
    destinations = _new_destinations(args.output, args.request)
    _write_destinations(destinations, payloads)
    summary = {
        key: value
        for key, value in report.items()
        if key
        not in (
            "registrations",
            "candidate_matches",
            "runtime_script_candidate_matches",
            "source_markers",
        )
    }
    if args.source_markers:
        summary["source_markers"] = {
            key: value
            for key, value in report["source_markers"].items()
            if key != "candidate_markers"
        }
    print(json.dumps(summary, indent=2))
    print(f"Candidate matches: {len(report['candidate_matches'])}")
    print(f"Runtime script candidate matches: {len(report['runtime_script_candidate_matches'])}")


if __name__ == "__main__":
    main()
