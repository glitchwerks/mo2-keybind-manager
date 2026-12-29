"""Resolve proven JsonUtil keymap sites through exact Data-relative JSON values."""

from __future__ import annotations

import json
from collections import defaultdict
from collections.abc import Callable, Sequence
from dataclasses import asdict
from hashlib import sha256
from pathlib import Path

from ..discovery import MAX_REPORT_BYTES
from ..keycodes import is_valid_code
from .ess import Save
from .jsonutil_keymaps import (
    MAX_JSON_BYTES,
    JsonUtilKeymap,
    jsonutil_data_path,
    read_jsonutil_integers,
)
from .pex_saved_values import _digest
from .save_keys import MemberQuery, read_typed_members, script_static_forms


def observe_json_values(
    sites: Sequence[tuple[str, str, JsonUtilKeymap]],
    save: Save,
    resolve: Callable[[str], tuple[str, Path] | None],
    report_budget: int = MAX_REPORT_BYTES,
    *,
    require_static_attachment: bool = False,
) -> list[dict[str, object]]:
    """Observe exact JSON integer values using a Data-relative resolver.

    Production requires the named declaring script to be uniquely attached to
    the selected save even when the filename itself is literal. The diagnostic
    wrapper can still inventory literal paths independently of that proof.
    """
    forms = script_static_forms(
        save, {s.script for _, _, s in sites if s.member or require_static_attachment}
    )
    queries = {}
    for index, (_, _, site) in enumerate(sites):
        if site.member is not None and len(forms[site.script]) == 1:
            queries[index] = MemberQuery(
                forms[site.script][0], site.script, site.script, site.member, "String"
            )
    values = read_typed_members(save, queries.values())
    requested = defaultdict(set)
    resolved_paths = {}
    invalid_paths = set()
    for index, (_, _, site) in enumerate(sites):
        if require_static_attachment and len(forms.get(site.script, ())) != 1:
            continue
        filename = values[queries[index]].value if index in queries else site.filename
        if not isinstance(filename, str):
            continue
        try:
            vpath = jsonutil_data_path(filename)
        except ValueError:
            invalid_paths.add(index)
            continue
        resolved_paths[index] = vpath
        requested[vpath].add(site.key)
    files = {}
    bad_files = set()
    observations = []
    for index, (provider, digest, site) in enumerate(sites):
        row = {"provider": provider, "pex_sha256": digest, **asdict(site), "value": None}
        if index in invalid_paths:
            row["status"] = "unreadable_or_invalid_json"
        elif require_static_attachment and len(forms.get(site.script, ())) != 1:
            row["status"] = "no_unambiguous_static_form"
        elif index not in resolved_paths:
            row["status"] = "unresolved_saved_path"
        else:
            try:
                vpath = resolved_paths[index]
                if vpath in bad_files:
                    raise ValueError("JsonUtil source already rejected")
                if vpath not in files:
                    selected = resolve(vpath)
                    if selected is None:
                        files[vpath] = None
                    else:
                        origin, path = selected
                        before = _digest(path, MAX_JSON_BYTES)
                        with path.open("rb") as stream:
                            data = stream.read(MAX_JSON_BYTES + 1)
                        if (
                            sha256(data).hexdigest() != before
                            or _digest(path, MAX_JSON_BYTES) != before
                        ):
                            raise ValueError("JsonUtil source changed during analysis")
                        files[vpath] = (
                            origin,
                            before,
                            read_jsonutil_integers(data, requested[vpath]),
                        )
                source = files[vpath]
                row["data_path"] = vpath
                if source is None:
                    row["status"] = "missing_json_file"
                else:
                    row["json_provider"], row["json_sha256"], integers = source
                    value = integers[site.key]
                    row["value"] = value
                    row["status"] = (
                        "missing_or_untyped_int"
                        if value is None
                        else "valid_key_value"
                        if is_valid_code(value)
                        else "unbound_value"
                        if value in (-1, 0)
                        else "unknown_value"
                    )
            except (OSError, ValueError, RecursionError):
                bad_files.add(resolved_paths[index])
                row["status"] = "unreadable_or_invalid_json"
        if require_static_attachment and len(forms.get(site.script, ())) == 1:
            row["source_save_local_form"] = f"{forms[site.script][0]:08X}"
        report_budget -= len(json.dumps(row)) + 32
        if report_budget < 0:
            raise ValueError("JsonUtil report byte budget exceeded")
        observations.append(row)
    return observations
