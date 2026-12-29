"""Named Papyrus MCM keymaps from the selected save and verified shared stores."""

from __future__ import annotations

import os
import struct
import zlib
from collections import Counter, defaultdict
from dataclasses import dataclass, field, replace

from ..keycodes import is_valid_code
from ..model import GAMEPLAY, BindStatus, CantRead, Keybind, KeyChord, ParseResult, SetIn, SourceRef
from ..vfs import Vfs, read_error, set_in_for
from . import save_bound
from .ess import Save, read_save
from .mcm_common import SRC_SAVE, load_mcm_mods
from .mcm_saved import RecoveredMcmControl, recover_mcm_saved
from .papyrus_values import NamedKeymap, recover_named_keymaps
from .pex_inventory import build_vfs_inventory
from .plugin_defaults import rules_for

KIND = "Papyrus keymap"
JSON_KIND = "Papyrus JSON keymap"
HELPER_KIND = "MCM saved keymap"
_MAX_TRANSLATION_BYTES = 2 * 1024 * 1024


@dataclass
class GenericSaveResult:
    result: ParseResult = field(default_factory=ParseResult)
    recovered_plain: dict[str, int] = field(default_factory=dict)
    helper_remaining: dict[str, int] = field(default_factory=dict)


def _declared_path(filename: str, archive: str | None) -> str:
    script = f"Scripts/{filename}"
    return f"{archive} / {script}" if archive else script


def _declaration_layers(row: NamedKeymap, path: str, profile: str) -> tuple[SourceRef, ...]:
    declaration = SourceRef(
        "MCM declaration",
        _declared_path(row.script_file, row.archive_file),
        "",
        row.winning_provider,
        SetIn.SCRIPT_DECLARATION,
        None,
        None,
        row.state_token or row.label,
        row.identity,
    )
    layers = [declaration]
    if row.declaring_archive_file:
        archive, provider = row.declaring_archive_file, row.declaring_provider
    else:
        archive, provider = row.receiver_archive_file, row.receiver_provider
    if archive and provider:
        layers.append(
            SourceRef(
                "Script metadata",
                archive,
                "",
                provider,
                SetIn.SCRIPT_DECLARATION,
                None,
                None,
                "",
                row.identity,
            )
        )
    layers.append(
        SourceRef(
            "Saved value locator",
            os.path.basename(path),
            path,
            profile,
            SetIn.SAVE,
            None,
            None,
            " / ".join(row.locator),
            row.identity,
        )
    )
    return tuple(layers)


def _labels(vfs: Vfs, rows: tuple[NamedKeymap, ...]) -> dict[tuple[str, str], str]:
    """Resolve uniquely attributable English translation tokens from winning files."""
    wanted = defaultdict(set)
    for row in rows:
        if row.label.startswith("$"):
            wanted[row.owner].add(row.label.casefold())
            wanted[row.winning_provider].add(row.label.casefold())
    if not wanted:
        return {}
    translations = defaultdict(set)
    for path in vfs.find("Interface/Translations", "*_english.txt"):
        copies = vfs.origins(path)
        if not copies:
            continue
        providers = {copy.origin for copy in copies} & wanted.keys()
        if not providers:
            continue
        try:
            with open(copies[0].real_path, "rb") as stream:
                raw = stream.read(_MAX_TRANSLATION_BYTES + 1)
            if len(raw) > _MAX_TRANSLATION_BYTES:
                continue
            text = raw.decode("utf-16" if raw[:2] in (b"\xff\xfe", b"\xfe\xff") else "utf-8-sig")
        except (OSError, UnicodeError):
            continue
        for line in text.splitlines():
            token, sep, value = line.partition("\t")
            key = token.strip().casefold()
            if sep and value.strip():
                for provider in providers:
                    if key in wanted[provider]:
                        translations[provider, key].add(value.strip())
    return {key: next(iter(values)) for key, values in translations.items() if len(values) == 1}


def _action(row: NamedKeymap, translations: dict) -> str:
    if not row.label.startswith("$"):
        return row.label
    key = row.label.casefold()
    names = {
        translations[provider, key]
        for provider in (row.owner, row.winning_provider)
        if (provider, key) in translations
    }
    return next(iter(names)) if len(names) == 1 else row.label[1:]


def _bind(vfs: Vfs, row: NamedKeymap, action: str, path: str, profile: str) -> Keybind:
    if row.data_file is not None and row.data_path is not None:
        source = SourceRef(
            JSON_KIND,
            row.data_path,
            row.data_file.real_path,
            row.data_file.origin,
            set_in_for(vfs, row.data_path, row.data_file.real_path),
            None,
            None,
            str(row.code),
            row.identity,
        )
    else:
        source = SourceRef(
            KIND,
            os.path.basename(path),
            path,
            profile,
            SetIn.SAVE,
            None,
            None,
            str(row.code),
            row.identity,
        )
    assigned = is_valid_code(row.code)
    return Keybind(
        id=0,
        mod=row.owner,
        action=action,
        context=GAMEPLAY,
        context_known=False,
        chord=KeyChord(row.code) if assigned else None,
        status=BindStatus.SET_IN_GAME if assigned else BindStatus.UNBOUND,
        source=source,
        layers=_declaration_layers(row, path, profile),
        can_store_modifier=True,
        behavior_note="Saved named MCM keymap; additional activation conditions or modifiers are unknown.",
    )


def _default_members(
    vfs: Vfs, save: Save, existing: list[Keybind]
) -> dict[tuple[str, ...], Keybind]:
    """Index explicit defaults by their exact saved scalar member identity."""
    rules, _ = rules_for(vfs)
    by_setting = {rule.setting: rule for rule in rules}
    matches = defaultdict(list)
    for binding in existing:
        rule = by_setting.get(binding.source.setting)
        if binding.status is not BindStatus.PLUGIN_DEFAULT or rule is None:
            continue
        try:
            form = f"{save.form_id(rule.plugin, rule.local):08X}"
        except ValueError:
            continue
        script = rule.script.casefold()
        member = f"::{rule.prop}_var".casefold()
        matches[binding.mod, form, script, script, member].append(binding)
    return {identity: values[0] for identity, values in matches.items() if len(values) == 1}


def _plain_default_member(row: NamedKeymap) -> tuple[str, ...] | None:
    # The source script is the attachment for a direct scalar member. A
    # reference receiver can involve another script instance on the same form.
    if (
        len(row.locator) != 6
        or row.receiver_provider is not None
        or row.receiver_archive_file is not None
    ):
        return None
    kind, source_form, form, declaring, member, array_index = row.locator
    if kind != "ess_member" or source_form != form or array_index not in ("", "None"):
        return None
    return row.owner, form, row.script.casefold(), declaring, member


def _helper_default_member(item: RecoveredMcmControl) -> tuple[str, ...] | None:
    query = item.query
    if (
        item.value is None
        or query is None
        or query.value_type != "Int"
        or query.array_index is not None
    ):
        return None
    return (
        item.mod.owner,
        f"{query.form:08X}",
        query.script.casefold(),
        query.declaring_script.casefold(),
        query.member.casefold(),
    )


def _with_default_identity(binding: Keybind, default: Keybind) -> Keybind:
    """Use the explicit rule's action and stable key for a verified matching member."""
    return replace(
        binding,
        action=default.action,
        context=default.context,
        context_known=default.context_known,
        source=replace(binding.source, setting=default.source.setting),
    )


def recover_plain_rows(
    vfs: Vfs,
    rows: tuple[NamedKeymap, ...],
    existing: list[Keybind],
    path: str,
    profile: str,
    save: Save,
) -> list[Keybind]:
    """Preserve explicit sources and distinguish same-label stateful declarations."""
    translations = _labels(vfs, rows)
    actions = [_action(row, translations) for row in rows]
    dupes = Counter((row.owner, action.casefold()) for row, action in zip(rows, actions))
    prior_actions = {
        (b.mod, b.action.strip().casefold())
        for b in existing
        if b.status is not BindStatus.PLUGIN_DEFAULT
    }
    default_actions = {
        (b.mod, b.action.strip().casefold())
        for b in existing
        if b.status is BindStatus.PLUGIN_DEFAULT
    }
    default_members = _default_members(vfs, save, existing)
    matches = [default_members.get(_plain_default_member(row)) for row in rows]
    match_counts = Counter(default.stable_key for default in matches if default is not None)
    prior_keys = {b.stable_key for b in existing if b.status is not BindStatus.PLUGIN_DEFAULT}
    binds = []
    for row, action, default in zip(rows, actions, matches):
        # Matching existing action ownership is not sufficient to replace its
        # source. Leave that action with the existing higher-authority parser.
        if (row.owner, action.strip().casefold()) in prior_actions:
            continue
        if default is not None and match_counts[default.stable_key] == 1:
            if (
                default.stable_key in prior_keys
                or (row.owner, default.action.strip().casefold()) in prior_actions
            ):
                continue
            binds.append(_with_default_identity(_bind(vfs, row, action, path, profile), default))
            continue
        if (
            dupes[row.owner, action.casefold()] > 1
            or (row.owner, action.strip().casefold()) in default_actions
        ):
            action = f"{action} ({row.state_token or row.script + ':' + str(row.offset)})"
        if (row.owner, action.strip().casefold()) in prior_actions:
            continue
        binds.append(_bind(vfs, row, action, path, profile))
    return binds


def _helper_bind(
    vfs: Vfs, item: RecoveredMcmControl, action: str, path: str, profile: str
) -> Keybind:
    mod, control = item.mod, item.control
    assert item.value is not None and control.saved_source is not None
    declared = control.saved_source
    setting = f"mcm-saved:{mod.folder.casefold()}:{'/'.join(map(str, declared.declaration_path))}"
    source = SourceRef(
        HELPER_KIND,
        os.path.basename(path),
        path,
        profile,
        SetIn.SAVE,
        None,
        None,
        str(item.value),
        setting,
    )
    config = mod.config_vfs or ""
    copies = vfs.origins(config) if config else []
    layers = (
        SourceRef(
            "MCM declaration",
            config,
            copies[0].real_path if copies else "",
            copies[0].origin if copies else mod.owner,
            SetIn.MOD_DEFAULT,
            control.line,
            None,
            str(declared.reset_value) if declared.reset_value is not None else "",
            setting,
        ),
        SourceRef(
            "Saved value locator",
            os.path.basename(path),
            path,
            profile,
            SetIn.SAVE,
            None,
            None,
            item.locator,
            setting,
        ),
    )
    assigned = is_valid_code(item.value)
    return Keybind(
        id=0,
        mod=mod.owner,
        action=action,
        context=GAMEPLAY,
        context_known=False,
        chord=KeyChord(item.value) if assigned else None,
        status=BindStatus.SET_IN_GAME if assigned else BindStatus.UNBOUND,
        source=source,
        layers=layers,
        can_store_modifier=True,
        behavior_note="Saved MCM Helper keymap; activation conditions or modifiers are unknown.",
    )


def scan_generic_saved(
    vfs: Vfs, path: str, profile: str, candidates: set[str], existing: list[Keybind]
) -> GenericSaveResult:
    """Run generic discovery on the worker for a selected save only."""
    out = GenericSaveResult()
    helper_mods = [
        mod
        for mod in load_mcm_mods(vfs, ParseResult())
        if any(c.source == SRC_SAVE for c in mod.keymaps)
    ]
    try:
        known_sources = bool(candidates or helper_mods)
        archives = bool(vfs.archive_names()) if not known_sources else False
        if not known_sources and not archives and not vfs.find("Scripts", "*.pex"):
            return out
        try:
            try:
                save = read_save(path, include_globals=True)
            except (ValueError, struct.error) as exc:
                save = read_save(path)
                out.result.warnings.append(f"Saved global values unavailable: {read_error(exc)}")
        except (OSError, ValueError, struct.error, zlib.error):
            if not known_sources and not archives:
                # No declared save-bound MCM to warn about; the ordinary
                # save parser or other handler reports its own read errors.
                return out
            raise
        explicit = {b.mod for b in existing if b.source.set_in is SetIn.SAVE}
        inventory = build_vfs_inventory(
            vfs,
            candidates | {mod.owner for mod in helper_mods},
            save=save,
            exclude_menu_owners=save_bound.helper_owners(vfs) | explicit,
        )
        candidates = candidates | inventory.discovered_menu_owners
        out.result.cant_read.extend(
            CantRead(owner, save_bound.REASON)
            for owner in sorted(inventory.discovered_menu_owners, key=str.casefold)
        )
        if candidates:
            report = inventory.scan()
            out.result.warnings.extend(report.get("warnings", ()))
            for site_type in ("sites", "jsonutil_sites"):
                report[site_type] = [
                    site for site in report[site_type] if site.get("owner") in candidates
                ]
            recovered = recover_named_keymaps(vfs, report, save)
            out.result.binds.extend(
                recover_plain_rows(vfs, recovered.binds, existing, path, profile, save)
            )
        else:
            out.result.warnings.extend(inventory.archive_warnings())
        out.recovered_plain = dict(Counter(b.mod for b in out.result.binds))
        helper = recover_mcm_saved(vfs, inventory, helper_mods, save)
        remaining = Counter(item.mod.owner for item in helper)
        prior_rows = [
            b for b in (*existing, *out.result.binds) if b.status is not BindStatus.PLUGIN_DEFAULT
        ]
        prior = {(b.mod, b.action.strip().casefold()) for b in prior_rows}
        prior_keys = {b.stable_key for b in prior_rows}
        default_actions = {
            (b.mod, b.action.strip().casefold())
            for b in existing
            if b.status is BindStatus.PLUGIN_DEFAULT
        }
        default_members = _default_members(vfs, save, existing)
        matches = [default_members.get(_helper_default_member(item)) for item in helper]
        match_counts = Counter(default.stable_key for default in matches if default is not None)
        labels = [item.mod.label(item.control.text) for item in helper]
        duplicates = Counter(
            (item.mod.owner, label.casefold()) for item, label in zip(helper, labels)
        )
        for item, label, default in zip(helper, labels, matches):
            if item.value is None or (item.mod.owner, label.strip().casefold()) in prior:
                continue
            if default is not None and match_counts[default.stable_key] == 1:
                if (
                    default.stable_key in prior_keys
                    or (item.mod.owner, default.action.strip().casefold()) in prior
                ):
                    continue
                binding = _with_default_identity(
                    _helper_bind(vfs, item, label, path, profile), default
                )
                out.result.binds.append(binding)
                remaining[item.mod.owner] -= 1
                continue
            if (
                duplicates[item.mod.owner, label.casefold()] > 1
                or (item.mod.owner, label.strip().casefold()) in default_actions
            ):
                label = f"{label} ({item.control.id or item.locator})"
            if (item.mod.owner, label.strip().casefold()) in prior:
                continue
            out.result.binds.append(_helper_bind(vfs, item, label, path, profile))
            remaining[item.mod.owner] -= 1
        out.helper_remaining = dict(remaining)
    except (OSError, ValueError, struct.error, zlib.error) as exc:
        out.result.warnings.append(f"Generic saved keymaps: {read_error(exc)}")
        return out
    return out
