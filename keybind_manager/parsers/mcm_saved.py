"""Resolve declared MCM Helper keymaps from exact ESS global and property values."""

from __future__ import annotations

import re
import struct
from collections import defaultdict
from dataclasses import dataclass, replace
from enum import StrEnum
from math import isfinite

from ..keycodes import is_unbound, is_valid_code
from ..vfs import Vfs
from .ess import LIMIT, Reader, Save
from .mcm_common import KeymapControl, McmMod, SavedValueSource
from .pex import PexObject
from .pex_inventory import PexInventory
from .save_keys import MemberIssue, MemberQuery, _definitions, read_int_members

_PLUGIN = re.compile(r'[^<>:"/\\|?*\x00-\x1f]+\.es[mpl]', re.IGNORECASE)
_LOCAL_FORM = re.compile(r"(?:0[xX])?[0-9a-fA-F]{1,6}")
_MAX_ATTACHMENTS = 65_536


@dataclass(frozen=True)
class ProvenProperty:
    """Independent attachment and auto-property evidence supplied by the caller.

    The caller has established the attached script on the declaring plugin's
    exact form and verified the property's declared type and backing member in
    the script that declares it. This locator does not establish those facts
    by itself, particularly when the MCM declaration omits the attachment.
    """

    plugin: str
    local: int
    attached_script: str
    declaring_script: str
    property_name: str
    serialized_member: str
    value_type: str


class SavedPropertyIssue(StrEnum):
    """Why an MCM declaration and proven property could not yield a keycode."""

    UNSUPPORTED_SOURCE = "unsupported_source"
    INVALID_LOCATOR = "invalid_locator"
    MISSING_PROOF = "missing_proof"
    INVALID_PROOF = "invalid_proof"
    INVALID_FORM = "invalid_form"
    SOURCE_FORM_MISMATCH = "source_form_mismatch"
    SCRIPT_MISMATCH = "script_mismatch"
    PROPERTY_MISMATCH = "property_mismatch"
    INVALID_CODE = "invalid_code"


@dataclass(frozen=True)
class SavedPropertyResult:
    """Validated current code (possibly an explicit clear) and declared reset."""

    reset_value: int | float | None
    value: int | None = None
    query: MemberQuery | None = None
    reason: SavedPropertyIssue | MemberIssue | None = None
    detail: str = ""

    @property
    def unbound(self) -> bool:
        """A resolved MCM keymap with an explicitly unbound value."""
        return self.value is not None and is_unbound(self.value)


def _name(value: str) -> bool:
    return isinstance(value, str) and bool(value) and value == value.strip()


def _form_parts(locator: str) -> tuple[str, int]:
    """Parse only the explicit plugin and positive hexadecimal local FormID."""
    if not isinstance(locator, str):
        raise ValueError("invalid MCM form locator")
    plugin, separator, local = locator.partition("|")
    if not separator or not _name(plugin) or not _PLUGIN.fullmatch(plugin):
        raise ValueError("invalid MCM form locator plugin")
    if not _LOCAL_FORM.fullmatch(local) or int(local, 16) == 0:
        raise ValueError("invalid MCM local FormID")
    return plugin.casefold(), int(local, 16)


def read_saved_value(
    save: Save, source: SavedValueSource, proof: ProvenProperty | None
) -> SavedPropertyResult:
    """Read an exact Int-backed keymap without inferring missing source identity.

    Only ``PropertyValueInt`` (and an independently verified Int legacy
    ``PropertyValue``) are supported. The property proof must agree with each
    explicit source identifier. Implicit form/script locators use the proven
    attachment. Explicit ``scriptName`` must identify the attached script;
    an ancestor's declaration does not establish a separate attachment.
    """

    def unresolved(
        reason: SavedPropertyIssue | MemberIssue,
        detail: str = "",
        query: MemberQuery | None = None,
    ) -> SavedPropertyResult:
        return SavedPropertyResult(source.reset_value, query=query, reason=reason, detail=detail)

    if source.source_type not in {"PropertyValueInt", "PropertyValue"}:
        return unresolved(SavedPropertyIssue.UNSUPPORTED_SOURCE)
    if source.invalid_locator_fields:
        return unresolved(
            SavedPropertyIssue.INVALID_LOCATOR, ", ".join(source.invalid_locator_fields)
        )
    if proof is None:
        return unresolved(SavedPropertyIssue.MISSING_PROOF)
    if (
        not _name(proof.plugin)
        or not _PLUGIN.fullmatch(proof.plugin)
        or type(proof.local) is not int
        or not 0 < proof.local <= 0xFFFFFF
    ):
        return unresolved(SavedPropertyIssue.INVALID_FORM)
    if (
        not all(
            _name(name)
            for name in (
                proof.attached_script,
                proof.declaring_script,
                proof.property_name,
                proof.serialized_member,
                proof.value_type,
            )
        )
        or proof.value_type.casefold() != "int"
        or proof.serialized_member.casefold() != f"::{proof.property_name}_var".casefold()
    ):
        return unresolved(SavedPropertyIssue.INVALID_PROOF)
    if source.source_form is not None:
        try:
            parts = _form_parts(source.source_form)
        except ValueError as exc:
            return unresolved(SavedPropertyIssue.INVALID_FORM, str(exc))
        if parts != (proof.plugin.casefold(), proof.local):
            return unresolved(SavedPropertyIssue.SOURCE_FORM_MISMATCH)
    if source.script_name is not None and (
        not _name(source.script_name)
        or source.script_name.casefold() != proof.attached_script.casefold()
    ):
        return unresolved(SavedPropertyIssue.SCRIPT_MISMATCH)
    if (
        source.property_name is None
        or not _name(source.property_name)
        or source.property_name.casefold() != proof.property_name.casefold()
    ):
        return unresolved(SavedPropertyIssue.PROPERTY_MISMATCH)

    # Save.form_id checks the light-plugin 12-bit range. The proof range above
    # also prevents a full-plugin local ID from spilling into another slot.
    try:
        form = save.form_id(proof.plugin, proof.local)
    except ValueError as exc:
        return unresolved(SavedPropertyIssue.INVALID_FORM, str(exc))
    query = MemberQuery(
        form, proof.attached_script, proof.declaring_script, proof.serialized_member
    )
    result = read_int_members(save, [query])[query]
    if result.value is None:
        return unresolved(result.reason or MemberIssue.MISSING_DATA, result.detail, query)
    if not (is_valid_code(result.value) or is_unbound(result.value)):
        return unresolved(
            SavedPropertyIssue.INVALID_CODE, f"unsupported keycode {result.value}", query
        )
    return SavedPropertyResult(source.reset_value, result.value, query)


@dataclass(frozen=True)
class RecoveredMcmControl:
    """Resolution of one declared keymap, retaining its identity even if unresolved."""

    mod: McmMod
    control: KeymapControl
    value: int | None = None
    form: int | None = None
    query: MemberQuery | None = None
    locator: str = ""
    reason: str | None = None


def _mcm_classes(strings: list[bytes], definitions: dict) -> set[int]:
    """Identify saved descendants of the MCM Helper config base by exact hierarchy."""
    bases = [name for name in definitions if strings[name] == b"mcm_configbase"]
    if len(bases) != 1:
        return set()
    children = defaultdict(list)
    for name, (parent, _) in definitions.items():
        children[parent].append(name)
    descendants = set()
    pending = bases
    while pending:
        name = pending.pop()
        if name not in descendants:
            descendants.add(name)
            pending.extend(children[name])
    return descendants


def _plugin_base(form: int) -> int:
    return form & (0xFFFFF000 if form >= 0xFE000000 else 0xFF000000)


@dataclass
class _Attachments:
    scripts: dict[int, list[str]]
    menus: dict[str, list[tuple[int, str]]]


def _attachments(save: Save, forms: set[int], folders: set[str]) -> _Attachments:
    """Index relevant static ESS attachment headers without retaining unrelated instances."""
    if len(save.papyrus) > LIMIT:
        raise ValueError("Papyrus data exceeds the 128 MiB limit")
    reader = Reader(save.papyrus)
    originals = []
    strings, definitions = _definitions(reader, originals)
    descendants = _mcm_classes(strings, definitions)
    bases = {
        base: stem
        for plugin, base in save.plugins.items()
        if (stem := plugin.decode().rsplit(".", 1)[0].casefold()) in folders
    }
    records = reader.take(reader.uint() * 20)
    scripts = defaultdict(list)
    menus = defaultdict(list)
    count = 0
    for eid, script, ref in struct.iter_unpack("<QI4x3sx", records):
        form = save.resolve(int.from_bytes(ref, "big"))
        if form is None or not 0 < form < 0xFF000000:
            continue
        folder = bases.get(_plugin_base(form))
        if form not in forms and folder is None:
            continue
        if not eid or script not in definitions:
            raise ValueError("invalid attachment header for MCM source form")
        count += 1
        if count > _MAX_ATTACHMENTS:
            raise ValueError("MCM attachment inventory budget exceeded")
        name = originals[script].decode()
        scripts[form].append(name)
        if folder is not None and script in descendants:
            menus[folder].append((form, name))
    return _Attachments(scripts, menus)


class _ScriptProperties:
    """Reuse exact winning script metadata for all controls and their ancestors."""

    def __init__(self, inventory: PexInventory) -> None:
        self.inventory = inventory
        self.objects: dict[str, PexObject | None] = {}

    def hierarchy(self, script: str):
        seen = set()
        while script:
            folded = script.casefold()
            if folded in seen or len(seen) >= 128:
                break
            seen.add(folded)
            if folded not in self.objects:
                self.objects[folded] = self.inventory.find_object(script)
            obj = self.objects[folded]
            if obj is None:
                break
            yield obj
            script = obj.parent

    def is_config(self, script: str) -> bool:
        return any(obj.name.casefold() == "mcm_configbase" for obj in self.hierarchy(script))

    def query(self, form: int, script: str, property_name: str) -> MemberQuery | None:
        for obj in self.hierarchy(script):
            matches = [
                prop for prop in obj.properties if prop.name.casefold() == property_name.casefold()
            ]
            if not matches:
                continue
            if len(matches) != 1:
                return None
            prop = matches[0]
            if (
                prop.type.casefold() != "int"
                or not prop.flags & 1
                or not prop.auto_member
                or prop.auto_member.casefold() != f"::{prop.name}_var".casefold()
            ):
                return None
            fields = [
                field
                for field in obj.fields
                if field.name.casefold() == prop.auto_member.casefold()
            ]
            if len(fields) == 1 and fields[0].type.casefold() == "int":
                return MemberQuery(form, script, obj.name, fields[0].name)
            return None
        return None


def _resolve_form(save: Save, locator: str) -> int:
    plugin, local = _form_parts(locator)
    form = save.form_id(plugin, local)
    if not 0 < form < 0xFF000000:
        raise ValueError("MCM sourceForm is not static")
    return form


def _locator(save: Save, form: int) -> str:
    base = _plugin_base(form)
    plugins = [name.decode(errors="replace") for name, slot in save.plugins.items() if slot == base]
    return f"{plugins[0]}|{form - base:06X}" if len(plugins) == 1 else f"0x{form:08X}"


def _property_target(
    item: RecoveredMcmControl,
    source: SavedValueSource,
    attachments: _Attachments,
    properties: _ScriptProperties,
) -> tuple[int, str]:
    form = item.form
    script = source.script_name
    if form is None:
        # MCM Helper ConfigStore.cpp and FormUtil.cpp identify a config by the
        # original quest plugin's stem. ValueOptionsHandler.cpp substitutes
        # that quest and config script when the declaration omits them.
        menus = attachments.menus.get(item.mod.folder.casefold(), [])
        if len(menus) != 1:
            raise ValueError("no unique saved MCM config attachment for the exact plugin stem")
        form, config_script = menus[0]
        if not properties.is_config(config_script):
            raise ValueError(
                "saved config attachment lacks a verified winning MCM_ConfigBase hierarchy"
            )
        script = script or config_script
    attached = attachments.scripts.get(form, [])
    if script is not None:
        attached = [name for name in attached if name.casefold() == script.casefold()]
    # With an explicit source form and no scriptName, ScriptObject::FromForm
    # selects a script only when exactly one is attached to that form.
    if len(attached) != 1:
        raise ValueError("no unique saved script attachment for the MCM source form")
    return form, attached[0]


def _global_value(save: Save, item: RecoveredMcmControl) -> RecoveredMcmControl:
    raw = None if item.form is None or save.globals is None else save.globals.get(item.form)
    if raw is None:
        return replace(item, reason="sourceForm absent from the saved global value table")
    if not isfinite(raw) or raw != int(raw):
        return replace(item, reason="saved global value is not a finite integer keycode")
    value = int(raw)
    if not (is_valid_code(value) or is_unbound(value)):
        return replace(item, reason=f"unsupported saved global keycode {value}")
    return replace(item, value=value)


def recover_mcm_saved(
    _vfs: Vfs, inventory: PexInventory | None, mods: list[McmMod], save: Save
) -> list[RecoveredMcmControl]:
    """Resolve MCM Helper keymaps in one header inventory and one typed ESS read.

    Explicit globals require an exact saved FormID. Properties require a
    matching saved attachment and winning readable Int auto-property. An
    implicit config quest requires a unique matching original plugin stem and
    MCM_ConfigBase inheritance in the save and the winning script metadata.
    Custom getters, unresolved forms, merged-plugin aliases and other value
    source types remain unresolved.
    """
    results = []
    pending = []
    for mod in mods:
        for control in mod.keymaps:
            source = control.saved_source
            if source is None:
                continue
            item = RecoveredMcmControl(mod, control, locator=source.source_form or mod.folder)
            if source.invalid_locator_fields:
                item = replace(
                    item, reason=f"invalid locator: {', '.join(source.invalid_locator_fields)}"
                )
            elif source.source_form is not None:
                try:
                    item = replace(item, form=_resolve_form(save, source.source_form))
                except ValueError as exc:
                    item = replace(item, reason=str(exc))
            if item.reason is None:
                if source.source_type == "GlobalValue":
                    item = _global_value(save, item)
                elif source.source_type == "PropertyValueInt":
                    pending.append(len(results))
                else:
                    item = replace(item, reason=f"unsupported value source {source.source_type}")
            results.append(item)
    if not pending:
        return results
    if inventory is None:
        for index in pending:
            results[index] = replace(results[index], reason="winning script inventory unavailable")
        return results

    try:
        attachments = _attachments(
            save,
            {results[index].form for index in pending if results[index].form is not None},
            {
                results[index].mod.folder.casefold()
                for index in pending
                if results[index].form is None
            },
        )
    except (UnicodeError, ValueError, struct.error, IndexError) as exc:
        for index in pending:
            results[index] = replace(
                results[index], reason=f"invalid saved attachment inventory: {exc}"
            )
        return results

    properties = _ScriptProperties(inventory)
    queries = []
    for index in pending:
        item = results[index]
        source = item.control.saved_source
        assert source is not None
        try:
            if not source.property_name or not _name(source.property_name):
                raise ValueError("missing or invalid declared propertyName")
            form, script = _property_target(item, source, attachments, properties)
            query = properties.query(form, script, source.property_name)
            if query is None:
                raise ValueError(
                    "declared property lacks a verified winning readable Int auto-property"
                )
        except ValueError as exc:
            results[index] = replace(item, reason=str(exc))
            continue
        results[index] = replace(
            item,
            form=form,
            query=query,
            locator=f"{_locator(save, form)} {query.script}.{query.member}",
        )
        queries.append((index, query))

    values = read_int_members(save, (query for _, query in queries))
    for index, query in queries:
        result = values[query]
        value = result.value
        if type(value) is not int:
            reason = str(result.reason or MemberIssue.MISSING_DATA)
            if result.detail:
                reason += f": {result.detail}"
            results[index] = replace(results[index], reason=reason)
        elif not (is_valid_code(value) or is_unbound(value)):
            results[index] = replace(results[index], reason=f"unsupported saved keycode {value}")
        else:
            results[index] = replace(results[index], value=value)
    return results
