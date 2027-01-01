"""Run every parser over a Vfs, drop library mods, and find conflicts.

Qt-free; the dialog runs ``scan`` on a worker thread over a VFS snapshot.
"""

from __future__ import annotations

import dataclasses
import json
import os
import re

from . import conflicts, handlers
from .handlers import skyrimnet
from .keycodes import chord_label
from .model import BindStatus, Keybind, ScanResult, SetIn, Severity
from .parsers import PARSERS, save_bound
from .parsers.generic_saved import HELPER_KIND, scan_generic_saved
from .parsers.mcm_keymaps import SAVE_LIMIT_SUFFIX
from .parsers.save_keys import SaveKeysParser
from .vfs import read_error

FRAMEWORKS = os.path.join(os.path.dirname(__file__), "rules", "frameworks.json")
CONTEXTS = os.path.join(os.path.dirname(__file__), "rules", "contexts.json")


def _norm(name: str) -> str:
    return re.sub(r"[^a-z0-9]", "", name.casefold())


def load_frameworks(path: str = FRAMEWORKS) -> list[tuple[str, list[str]]]:
    """(display name, normalized match tokens) for each library mod."""
    with open(path, encoding="utf-8") as fp:
        data = json.load(fp)
    return [(m["name"], [_norm(t) for t in m.get("match", [m["name"]])]) for m in data["mods"]]


def framework_of(mod: str, frameworks) -> str | None:
    key = _norm(mod)
    for name, tokens in frameworks:
        if any(t and key.startswith(t) for t in tokens):
            return name
    return None


def load_contexts(path: str = CONTEXTS) -> list[tuple[list[str], str, set[str]]]:
    """(normalized match tokens, context, settings) for each context rule."""
    with open(path, encoding="utf-8") as fp:
        data = json.load(fp)
    return [
        ([_norm(t) for t in m.get("match", [m["mod"]])], m["context"], set(m["settings"]))
        for m in data["mods"]
    ]


def apply_contexts(b, rules):
    """The bind with the context a rule gives its setting, else unchanged."""
    key = _norm(b.mod)
    for tokens, context, settings in rules:
        if b.source.setting in settings and any(t and key.startswith(t) for t in tokens):
            return dataclasses.replace(b, context=context, context_known=True)
    return b


def scan(
    vfs, parsers=None, frameworks=None, contexts=None, *, save_path: str = "", profile: str = ""
) -> ScanResult:
    generic_sources = parsers is None
    parsers = PARSERS if generic_sources else parsers
    binds, warnings, cant_read = [], [], []
    enabled = handlers.active(vfs, warnings)
    skyrimnet_mode = skyrimnet.detect(vfs, save_path, warnings)
    if save_path:
        other_source = skyrimnet_mode is not None or any(
            handler.READS_SAVE for handler, _ in enabled
        )
        parsers = [*parsers, SaveKeysParser(save_path, profile, other_save_source=other_source)]
    frameworks = load_frameworks() if frameworks is None else frameworks
    contexts = load_contexts() if contexts is None else contexts
    skipped: dict[str, int] = {}
    for parser in parsers:
        try:
            result = parser.parse(vfs)
        except Exception as exc:  # noqa: BLE001 - one bad parser must not sink the scan
            warnings.append(f"{parser.name}: failed ({type(exc).__name__}: {read_error(exc)})")
            continue
        warnings.extend(result.warnings)
        binds.extend(result.binds)
        cant_read.extend(result.cant_read)
    if save_path:
        # Preserve established explicit save rules' existing precedence. The
        # generic path cannot claim all controls in a plain MCM are resolved.
        known = {b.mod for b in binds if b.source.set_in is SetIn.SAVE}
        cant_read = [c for c in cant_read if c.mod not in known or c.reason != save_bound.REASON]
        if generic_sources:
            candidates = {c.mod for c in cant_read if c.reason == save_bound.REASON}
            try:
                existing = skyrimnet_mode.generic_existing(binds) if skyrimnet_mode else binds
                generic = scan_generic_saved(vfs, save_path, profile, candidates, existing)
            except Exception as exc:  # noqa: BLE001 - an optional source must not sink the scan
                warnings.append(
                    f"Generic saved keymaps: failed ({type(exc).__name__}: {read_error(exc)})"
                )
            else:
                binds.extend(generic.result.binds)
                warnings.extend(generic.result.warnings)
                cant_read.extend(generic.result.cant_read)
                if generic.result.binds:
                    unavailable = (
                        f"{os.path.basename(save_path)}: no supported save-bound mods enabled"
                    )
                    warnings = [w for w in warnings if w != unavailable]
                cant_read = [
                    dataclasses.replace(
                        c,
                        reason=(
                            f"plain SkyUI MCM: {generic.recovered_plain[c.mod]} saved keymap(s) recovered; "
                            "other controls are not verified"
                        ),
                        partial=True,
                    )
                    if c.reason == save_bound.REASON and c.mod in generic.recovered_plain
                    else c
                    for c in cant_read
                ]
                helper_owners = {
                    b.mod for b in generic.result.binds if b.source.kind == HELPER_KIND
                }
                updated = []
                for c in cant_read:
                    if c.mod not in helper_owners or not c.reason.endswith(SAVE_LIMIT_SUFFIX):
                        updated.append(c)
                        continue
                    remaining = generic.helper_remaining.get(c.mod, 0)
                    if remaining:
                        partial = dataclasses.replace(
                            c,
                            reason=f"{remaining} MCM Helper save-bound keymap(s) remain unresolved",
                            partial=True,
                        )
                        if partial not in updated:
                            updated.append(partial)
                cant_read = updated
    if skyrimnet_mode:
        binds, cant_read = skyrimnet_mode.select(binds, cant_read)
    # Even an excluded handler owner can change another mod's control map.
    # Apply the same exclusions and context rules to all resulting rows.
    effective = handlers.apply(enabled, binds, warnings, cant_read, save_path, profile)
    binds = []
    for b in effective:
        lib = framework_of(b.mod, frameworks)
        if lib:
            skipped[lib] = skipped.get(lib, 0) + 1
        else:
            binds.append(apply_contexts(b, contexts))
    cant_read = [c for c in cant_read if not framework_of(c.mod, frameworks)]
    misses = sorted(getattr(vfs, "misses", ()))  # a SnapshotVfs gap: a bug, not a mod's fault
    if misses:
        warnings.append(f"Scanner: not in the VFS snapshot: {', '.join(misses)}")
    return reapply(
        ScanResult(_merge_defaults(binds), [], {}, warnings, cant_read, skipped),
        {"binds": {}, "mods": {}},
    )


def _merge_defaults(binds: list[Keybind]) -> list[Keybind]:
    """A saved key or explicit clear supersedes its matching default."""
    defaults = {b.stable_key: b.source for b in binds if b.status is BindStatus.PLUGIN_DEFAULT}
    if not defaults:
        return binds
    saved_states = (BindStatus.SET_IN_GAME, BindStatus.UNBOUND)
    saved = {b.stable_key for b in binds if b.status in saved_states}
    merged = []
    for b in binds:
        key = b.stable_key
        if b.status is BindStatus.PLUGIN_DEFAULT and key in saved:
            continue
        if b.status in saved_states and key in defaults:
            b = dataclasses.replace(b, layers=(*b.layers, defaults[key]))
        merged.append(b)
    return merged


Overrides = dict[str, dict[str, str]]  # {"binds": {stable_key: context}, "mods": {mod: context}}


def apply_overrides(b, overrides: Overrides):
    """The bind with the user's context, else its detected one; same object if unchanged."""
    if b.override:  # undo an earlier override first
        b = dataclasses.replace(
            b,
            context=b.detected_context,
            context_known=b.detected_known,
            override="",
            detected_context="",
            detected_known=False,
        )
    if b.stable_key in overrides["binds"]:
        context, kind = overrides["binds"][b.stable_key], "bind"
    elif b.mod in overrides["mods"]:
        context, kind = overrides["mods"][b.mod], "mod"
    else:
        return b
    return dataclasses.replace(
        b,
        context=context,
        context_known=True,
        override=kind,
        detected_context=b.context,
        detected_known=b.context_known,
    )


def load_overrides(raw: object) -> Overrides:
    """Parse the stored string; anything unusable is no overrides. Never raises."""
    out: Overrides = {"binds": {}, "mods": {}}
    try:
        data = json.loads(raw) if isinstance(raw, (str, bytes)) else None
    except ValueError:
        return out
    if not isinstance(data, dict):
        return out
    for scope in out:
        part = data.get(scope)
        if isinstance(part, dict):
            out[scope] = {
                k: v
                for k, v in part.items()
                if isinstance(k, str) and k and isinstance(v, str) and v
            }
    return out


def dump_overrides(overrides: Overrides) -> str:
    """The overrides as the JSON string kept in the Store."""
    return json.dumps(overrides, sort_keys=True)


def with_override(overrides: Overrides, scope: str, key: str, context: str | None) -> Overrides:
    """A copy with one entry set, or removed when context is None."""
    out = {s: dict(d) for s, d in overrides.items()}
    if context is None:
        out[scope].pop(key, None)
    else:
        out[scope][key] = context
    return out


def reapply(result: ScanResult, overrides: Overrides) -> ScanResult:
    """The result with overrides applied, binds renumbered from 1, and conflicts found again."""
    binds = [
        dataclasses.replace(apply_overrides(b, overrides), id=i)
        for i, b in enumerate(result.binds, start=1)
    ]
    findings = conflicts.find(binds)
    return dataclasses.replace(
        result, binds=binds, findings=findings, by_bind=conflicts.by_bind(findings)
    )


@dataclasses.dataclass(frozen=True)
class Summary:
    """The dialog's summary pills, counted over the whole scan."""

    binds: int
    conflicts: int  # Conflict groups (Same mod notes excluded)
    conflict_binds: int  # binds in any Conflict group
    overlaps: int  # combo binds that overlap a bare key and are not in a Conflict
    sources: int  # distinct owning mods
    modifier_warnings: int  # bare binds whose key another bind uses as a modifier
    unbound: int  # no key: unbound or never registered
    unpaired: int  # modifier settings with no key


def summary(result: ScanResult) -> Summary:
    return summary_with_rows(result)[0]


def summary_with_rows(result: ScanResult) -> tuple[Summary, dict[str, frozenset[int]]]:
    """Count groups and retain the exact rows behind each filterable total."""
    by_id = {b.id: b for b in result.binds}

    def ids(severity):
        return {i for f in result.findings if f.severity is severity for i in f.bind_ids}

    conflict_ids = ids(Severity.CONFLICT)
    rows = {
        "conflicts": frozenset(conflict_ids),
        "overlaps": frozenset(
            i for i in ids(Severity.OVERLAP) - conflict_ids if by_id[i].chord.modifiers
        ),
        "modifier": frozenset(
            i for i in ids(Severity.MODIFIER_WARNING) if not by_id[i].chord.modifiers
        ),
        "unbound": frozenset(
            b.id
            for b in result.binds
            if b.chord is None
            and b.unpaired_modifier is None
            and b.status is not BindStatus.SAME_AS_GAME
        ),
        "unpaired": frozenset(ids(Severity.UNPAIRED)),
    }
    return Summary(
        binds=len(result.binds),
        conflicts=sum(f.severity is Severity.CONFLICT for f in result.findings),
        conflict_binds=len(conflict_ids),
        overlaps=len(rows["overlaps"]),
        sources=len({b.mod for b in result.binds}),
        modifier_warnings=len(rows["modifier"]),
        unbound=len(rows["unbound"]),
        unpaired=len(rows["unpaired"]),
    ), rows


def to_json(result: ScanResult) -> dict:
    """A path-free, stable view of a scan for golden tests and bug reports."""

    def ref(r):
        return {
            "kind": r.kind,
            "file": r.vfs_path,
            "origin": r.origin,
            "set_in": r.set_in.value,
            "line": r.line,
            "setting": r.setting,
            "raw": r.raw_value,
        }

    return {
        "summary": dataclasses.asdict(summary(result)),
        "binds": [
            {
                "id": b.id,
                "mod": b.mod,
                "action": b.action,
                "context": b.context,
                "context_known": b.context_known,
                "key": chord_label(b.chord.code, b.chord.modifiers) if b.chord else None,
                "unpaired_modifier": b.unpaired_modifier,
                "status": b.status.value,
                "source": ref(b.source),
                "layers": [ref(r) for r in b.layers],
            }
            for b in result.binds
        ],
        "findings": [
            {"severity": f.severity.name, "binds": list(f.bind_ids), "summary": f.summary}
            for f in result.findings
        ],
        "warnings": result.warnings,
        "cant_read": [
            {"mod": c.mod, "reason": c.reason, **({"partial": True} if c.partial else {})}
            for c in result.cant_read
        ],
    }
