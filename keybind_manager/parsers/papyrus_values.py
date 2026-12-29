"""Recover named MCM declarations with exact saved or shared JSON key values."""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass
from pathlib import Path

from ..keycodes import is_valid_code
from ..vfs import FileCopy, Vfs
from .ess import Save
from .global_keymaps import analyze_global_values
from .jsonutil_keymaps import JsonUtilKeymap
from .jsonutil_values import observe_json_values
from .pex_saved_values import _report_sites, analyze_saved_values


@dataclass(frozen=True, slots=True)
class NamedKeymap:
    """One named declaration whose current stored value was recovered."""

    owner: str
    winning_provider: str
    script: str
    function: str
    state: str
    offset: int
    state_token: str | None
    label: str
    code: int
    script_file: str
    archive_file: str | None
    declaring_provider: str | None
    declaring_archive_file: str | None
    receiver_provider: str | None
    receiver_archive_file: str | None
    locator: tuple[str, ...]
    data_file: FileCopy | None
    data_path: str | None
    data_setting: str | None
    identity: str


@dataclass(frozen=True, slots=True)
class KeymapRecovery:
    binds: tuple[NamedKeymap, ...]
    unresolved: dict[str, tuple[str, ...]]


def _named(value: object) -> bool:
    return isinstance(value, str) and bool(value.strip()) and len(value) <= 4096


def _keymap(site: dict) -> bool:
    return (
        site.get("kind") == "keymap"
        and str(site.get("callee_class", "")).casefold() == "ski_configbase"
        and str(site.get("method", "")).casefold() in ("addkeymapoption", "addkeymapoptionst")
    )


def _valid_declaration(site: dict) -> bool:
    return (
        all(
            _named(site.get(field))
            for field in ("owner", "winning_provider", "script", "function", "label", "filename")
        )
        and isinstance(site.get("state"), str)
        and site["filename"].casefold() == f"{site['script'].casefold()}.pex"
        and type(site.get("instruction_offset")) is int
        and site["instruction_offset"] >= 0
        and (site["method"].casefold() != "addkeymapoptionst" or _named(site.get("state_token")))
    )


def _site_id(site: dict, *, json_site: bool = False) -> tuple:
    return tuple(
        site.get(field)
        for field in (
            "owner",
            "winning_provider",
            "script_filename" if json_site else "filename",
            "script",
            "function",
            "state",
            "offset" if json_site else "instruction_offset",
            "label",
            "state_token",
        )
    )


def _identity(site: dict) -> str:
    script = site["script"].casefold()
    token = site.get("state_token")
    if token:
        return f"papyrus:{script}:state:{token.casefold()}"
    return (
        f"papyrus:{script}:{site['function'].casefold()}:"
        f"{site['state'].casefold()}:{site['instruction_offset']:X}"
    )


def _locator(site: dict, row: dict, kind: str) -> tuple[str, ...] | None:
    expression = site["key_expression"]
    declaring = expression.get("declaring_script")
    member = expression.get("member")
    if kind == "ess_member":
        form = row.get("save_local_form")
        if not all(_named(x) for x in (declaring, member, form)):
            return None
        return (
            kind,
            row.get("source_save_local_form", form),
            form,
            declaring.casefold(),
            member.casefold(),
            str(expression.get("array_index", "")),
        )
    if kind == "ess_global":
        form = row.get("source_save_local_form")
        target = row.get("global_save_local_form")
        if not all(_named(x) for x in (declaring, member, form, target)):
            return None
        return (
            kind,
            row.get("receiver_source_save_local_form", form),
            form,
            target,
            declaring.casefold(),
            member.casefold(),
        )
    form = row.get("source_save_local_form")
    path = row.get("data_path")
    key = row.get("key")
    if not all(_named(x) for x in (form, path, key)):
        return None
    return kind, form, path.casefold(), key.lower()


def _recover_json(
    vfs: Vfs, sites: list[dict], report: dict, save: Save
) -> tuple[dict[int, dict], dict[str, FileCopy]]:
    """Join only exact analyzer-proven JSON declarations to the primary sites."""
    candidates = defaultdict(list)
    for row in report.get("jsonutil_sites", ()):
        candidates[_site_id(row, json_site=True)].append(row)
    jobs = []
    indexes = []
    for index, site in enumerate(sites):
        matches = candidates.get(_site_id(site), ())
        if len(matches) != 1:
            continue
        row = matches[0]
        key = row.get("key")
        default = row.get("default")
        filename, member = row.get("filename"), row.get("member")
        if (
            not _named(key)
            or type(default) is not int
            or not ((_named(filename) and member is None) or (_named(member) and filename is None))
        ):
            continue
        candidate = JsonUtilKeymap(
            site["script"],
            site["function"],
            site["state"],
            site["instruction_offset"],
            site["label"],
            site.get("state_token"),
            filename,
            member,
            key,
            default,
        )
        jobs.append((site["winning_provider"], "", candidate))
        indexes.append(index)
    files = {}

    def resolve(path: str):
        copies = vfs.data_file(path)
        if not copies:
            return None
        winner = copies[0]
        files[path] = winner
        return winner.origin, Path(winner.real_path)

    rows = observe_json_values(jobs, save, resolve, require_static_attachment=True) if jobs else []
    return dict(zip(indexes, rows, strict=True)), files


def recover_named_keymaps(vfs: Vfs, report: dict, save: Save) -> KeymapRecovery:
    """Resolve named typed declarations without treating key-use sites as assignments.

    A declaration must have an independently established owner and unique
    static script attachment. The value must come from that attachment, its
    exact referenced member, a saved global, or an independently proven
    JsonUtil path/key. Repeated state tokens are accepted only when they
    describe the same value and exact storage locator. Tokenless duplicate
    labels stay unresolved because they do not identify distinct controls.
    """
    unresolved = defaultdict(set)
    rejected_state_groups = set()
    sites = []
    for site in _report_sites(report):
        if not _keymap(site) or not _named(site.get("owner")):
            continue
        if not _valid_declaration(site):
            unresolved[site["owner"]].add("MCM declaration has no unique named identity")
            if _named(site.get("script")) and _named(site.get("state_token")):
                rejected_state_groups.add(
                    (
                        site["owner"].casefold(),
                        site["script"].casefold(),
                        "state",
                        site["state_token"].casefold(),
                    )
                )
            continue
        sites.append(site)
    # Use only named declarations, not the diagnostic's registration/poll/update
    # observation inventory or literal keymaps (which may be defaults).
    typed = {"schema": 1, "sites": sites}
    members = {
        row["site_index"]: row
        for row in analyze_saved_values(typed, save, include_calls=False)["observations"]
    }
    globals_ = {
        row["site_index"]: row for row in analyze_global_values(typed, save)["observations"]
    }
    json_rows, files = _recover_json(vfs, sites, report, save)
    groups = defaultdict(list)
    label_counts = defaultdict(int)
    for index, site in enumerate(sites):
        token = site.get("state_token")
        prefix = site["owner"].casefold(), site["script"].casefold()
        label_counts[(*prefix, site["label"].casefold())] += 1
        group = (
            (*prefix, "state", token.casefold())
            if token
            else (*prefix, "label", site["label"].casefold())
        )
        groups[group].append((index, site))

    binds = []
    for group, entries in groups.items():
        first = entries[0][1]
        owner, label = first["owner"], first["label"]
        if group in rejected_state_groups:
            unresolved[owner].add(f"{label}: ambiguous repeated MCM declaration")
            continue
        if not first.get("state_token") and label_counts[(*group[:2], label.casefold())] > 1:
            unresolved[owner].add(f"{label}: duplicate MCM label without a state token")
            continue
        resolved = []
        for index, site in entries:
            choices = [
                (kind, rows[index])
                for kind, rows in (
                    ("ess_member", members),
                    ("ess_global", globals_),
                    ("json", json_rows),
                )
                if index in rows
            ]
            if len(choices) != 1:
                reason = site["key_expression"].get("reason") or "no exact current stored value"
                unresolved[owner].add(f"{site['label']}: {reason}")
                continue
            kind, row = choices[0]
            code = row.get("value") if kind == "json" else row.get("raw_value")
            locator = _locator(site, row, kind)
            data_path = row.get("data_path") if kind == "json" else None
            if (
                row["status"] not in ("valid_key_value", "unbound_value")
                or type(code) is not int
                or not (is_valid_code(code) or code in (-1, 0))
                or locator is None
            ):
                reason = row.get("reason") or row.get("detail") or row["status"]
                unresolved[owner].add(f"{site['label']}: {reason}")
                continue
            resolved.append(
                NamedKeymap(
                    owner,
                    site["winning_provider"],
                    site["script"],
                    site["function"],
                    site["state"],
                    site["instruction_offset"],
                    site.get("state_token"),
                    site["label"],
                    code,
                    site["filename"],
                    site.get("archive_file"),
                    site.get("declaring_winning_provider"),
                    site.get("declaring_archive_file"),
                    site.get("receiver_winning_provider"),
                    site.get("receiver_archive_file"),
                    locator,
                    files.get(data_path),
                    data_path,
                    f"int/{row['key'].lower()}" if kind == "json" else None,
                    _identity(site),
                )
            )
        if len(resolved) != len(entries):
            if len(entries) > 1:
                unresolved[owner].add(f"{label}: ambiguous repeated MCM declaration")
            continue
        if len({(r.label, r.code, r.locator) for r in resolved}) != 1:
            unresolved[owner].add(f"{label}: conflicting repeated MCM declaration")
            continue
        binds.append(resolved[0])
    return KeymapRecovery(
        tuple(binds), {owner: tuple(sorted(reasons)) for owner, reasons in unresolved.items()}
    )
