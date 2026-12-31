"""Versioned, portable browse data derived from the authoritative Python scan."""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Iterable
from dataclasses import asdict
from typing import Any

from . import query, view, viewer
from .keycodes import label
from .model import Finding, Keybind, ScanResult, SetIn, Severity, SourceRef
from .scanner import summary_with_rows

SCHEMA = 3
EXPORT = "SKSE/Plugins/KeybindManager/projection.json"
MAX_GENERATION = 2**53 - 1  # JSON numbers must round-trip exactly through JavaScript.
JsonObject = dict[str, Any]
_FILE_DISK_FILTER = view.Filter(set_ins=frozenset({view.FILE_DISK}))


def _source(source: SourceRef) -> JsonObject:
    """Allowlist the winning source and layer labels for portable inspection."""
    return {"kind": source.kind, "origin": source.origin, "setIn": source.set_in.value}


def _finding(finding: Finding, index: int, by_id: dict[int, Keybind]) -> JsonObject:
    """Retain the engine's group identity while redacting unpaired settings."""
    summary = finding.summary
    if finding.severity is Severity.UNPAIRED:
        # The native summary embeds the source's raw setting identifier.
        modifier = by_id[finding.bind_ids[0]].unpaired_modifier
        summary = f"{label(modifier)}: modifier setting has no key to pair with"
    return {
        "id": index,
        "severity": finding.severity.name,
        "summary": summary,
        "ignored": finding.ignored,
        "rowIds": list(finding.bind_ids),
    }


def _severity(severity: Severity | None) -> str | None:
    """Use stable enum names for frontend finding indicators."""
    return severity.name if severity else None


def _row(bind: Keybind, shown: ScanResult, finding_ids: dict[Finding, list[int]]) -> JsonObject:
    """Project every visible row, including non-counting and unpaired bindings."""
    chord = bind.chord
    modifier_labels, key_label = view.key_parts(bind)
    fields = view.query_fields(bind)
    modifier_names = sorted(view.modifier_names(bind))
    set_ins = [bind.source.set_in.value]
    if _FILE_DISK_FILTER.accepts(bind, shown):
        set_ins.append(view.FILE_DISK)

    def ids(findings: Iterable[Finding]) -> list[int]:
        return list(dict.fromkeys(i for f in findings for i in finding_ids[f]))

    return {
        "id": bind.id,
        "mod": bind.mod,
        "action": bind.action,
        "context": bind.context,
        "contextKnown": bind.context_known,
        "contextText": view.context_text(bind),
        "status": bind.status.value,
        "counts": bind.counts,
        "device": view.device(bind),
        "code": chord.code if chord else None,
        "modifierCodes": sorted(chord.modifiers)
        if chord
        else ([bind.unpaired_modifier] if bind.unpaired_modifier is not None else []),
        "modifierLabels": modifier_labels,
        "keyLabel": key_label,
        "keyText": view.key_text(bind),
        "unpairedModifier": bind.unpaired_modifier,
        "keyGroup": view.key_group(bind),
        "modifierNames": modifier_names,
        "source": _source(bind.source),
        "setIns": set_ins,
        "setInText": view.set_in_text(bind),
        "layers": [_source(source) for source in bind.layers],
        "override": bind.override,
        "detectedContext": view.detected_text(bind),
        "canStoreModifier": bind.can_store_modifier,
        "query": {
            "key": query.normalize_key(fields.key),
            "modifiers": modifier_names,
            "mod": fields.mod.casefold(),
            "action": fields.action.casefold(),
            "text": fields.text,
            "source": fields.source.casefold(),
            "setIn": fields.set_in.casefold(),
        },
        "sort": {
            "key": list(view.sort_key(bind, "key")),
            "mod": view.sort_key(bind, "mod"),
            "action": view.sort_key(bind, "action"),
            "context": view.sort_key(bind, "context"),
            "source": view.sort_key(bind, "source"),
            "setIn": view.sort_key(bind, "set_in"),
        },
        "findingIds": ids(shown.by_bind.get(bind.id, ())),
        "markIds": ids(view.marks(bind, shown)),
        "severity": _severity(view.row_severity(bind, shown)),
    }


def _options(values: Iterable[tuple[str, int]]) -> list[JsonObject]:
    """Keep facet labels and unfiltered counts in the existing option order."""
    return [{"label": name, "count": count} for name, count in values]


def _facets(shown: ScanResult) -> JsonObject:
    """Publish option catalogs and preserve the numeric identities of grouped keys."""
    binds = shown.binds
    flt = view.Filter()
    codes: dict[tuple[str, str], set[int]] = defaultdict(set)
    for bind in binds:
        if bind.chord:
            codes[(view.key_group(bind), view.key_parts(bind)[1])].add(bind.chord.code)
    grouped = {
        name: (count, keys) for name, count, keys in view.grouped_key_counts(binds, flt, shown)
    }
    key_groups = []
    for name in view.KEY_GROUPS:
        count, keys = grouped.get(name, (0, []))
        key_groups.append(
            {
                "label": name,
                "count": count,
                "keys": [
                    {"label": key, "count": key_count, "codes": sorted(codes[(name, key)])}
                    for key, key_count in keys
                ],
            }
        )
    return {
        "devices": _options(view.device_counts(binds, flt, shown)),
        "sources": _options(view.source_counts(binds, flt, shown)),
        "setIns": _options(view.set_in_counts(binds, flt, shown)),
        "keys": _options(view.key_counts(binds, flt, shown)),
        "modifiers": _options(view.modifier_counts(binds, flt, shown)),
        "keyGroups": key_groups,
    }


def _scopes(shown: ScanResult) -> list[JsonObject]:
    """Keep direct sidebar counts and the rows selected including Global bindings."""
    scopes = []
    for entry in view.build_tree(shown, (), shown=shown):
        if entry.kind == "all":
            selection = view.EMPTY_SELECTION
            direct = shown.binds
        elif entry.kind == "context":
            selection = view.Selection(frozenset({entry.context}), frozenset())
            direct = [bind for bind in shown.binds if bind.context == entry.context]
        else:
            selection = view.Selection(frozenset(), frozenset({(entry.context, entry.mod)}))
            direct = [bind for bind in shown.binds if (bind.context, bind.mod) == entry.key]
        scopes.append(
            {
                "kind": entry.kind,
                "context": entry.context,
                "mod": entry.mod,
                "count": entry.binds,
                "conflictCount": entry.conflicts,
                "rowIds": [bind.id for bind in direct],
                "selectedRowIds": [
                    bind.id for bind in shown.binds if view.in_selection(bind, selection, ())
                ],
            }
        )
    return scopes


def _groups(shown: ScanResult, by: str) -> list[JsonObject]:
    """Preserve authoritative numeric group identity and initial membership/order."""
    return [
        {
            "identity": list(group.identity),
            "title": group.title,
            "sub": group.sub,
            "device": group.device,
            "severity": _severity(group.severity),
            "rowIds": [bind.id for bind in group.binds],
        }
        for group in view.group(shown.binds, shown, by)
    ]


def _summary(shown: ScanResult) -> JsonObject:
    """Reuse summary membership semantics rather than inferring them from row marks."""
    summary, members = summary_with_rows(shown)
    assumed_findings = [f for f in shown.findings if f.severity is Severity.ASSUMED]
    counts = asdict(summary)
    counts["assumed"] = len(assumed_findings)
    row_ids = {name: sorted(ids) for name, ids in members.items()}
    row_ids["assumed"] = sorted({i for f in assumed_findings for i in f.bind_ids})
    return {"counts": counts, "rowIds": row_ids}


def payload(
    result: ScanResult,
    profile: str,
    generation: int,
    *,
    hidden: Iterable[str] = (),
    hidden_mods: Iterable[str] = (),
    assume_defaults: bool = False,
    save: str = "",
    notice: str = "",
    generated_utc: str | None = None,
) -> JsonObject:
    """Build the schema 3 portable browse payload from a single scan generation.

    The same visibility and assumed-default analysis as the v1.8 dialog is
    applied before projecting. Source paths, raw values and setting identities
    stay on the native side. Row IDs only identify rows in this generation.
    """
    if type(generation) is not int or not 0 <= generation <= MAX_GENERATION:
        raise ValueError("Projection generation must be a nonnegative safe integer")
    shown = view.visible(result, set(hidden), set(hidden_mods), assume_defaults=assume_defaults)
    if not save and any(bind.source.set_in is SetIn.SAVE for bind in shown.binds):
        raise ValueError("Saved rows require a selected save caption")
    # Preserve the existing game's snapshot identity and coverage semantics,
    # independently of whether the optional assumed analysis is enabled.
    legacy = viewer.payload(shown, profile, save=save, notice=notice)
    snapshot = legacy["snapshot"]
    snapshot["coverage"]["hidden"] = len(result.binds) - len(shown.binds)
    finding_ids: dict[Finding, list[int]] = defaultdict(list)
    for index, finding in enumerate(shown.findings, 1):
        finding_ids[finding].append(index)
    by_id = {bind.id: bind for bind in shown.binds}
    return {
        "schema": SCHEMA,
        "generation": generation,
        "profile": profile,
        "generatedUtc": generated_utc if generated_utc is not None else legacy["generatedUtc"],
        "snapshot": snapshot,
        "assumeDefaults": assume_defaults,
        "rows": [_row(bind, shown, finding_ids) for bind in shown.binds],
        "findings": [_finding(finding, i, by_id) for i, finding in enumerate(shown.findings, 1)],
        "summary": _summary(shown),
        "facets": _facets(shown),
        "scopes": _scopes(shown),
        "groupings": {"key": _groups(shown, "Key"), "mod": _groups(shown, "Mod")},
    }
