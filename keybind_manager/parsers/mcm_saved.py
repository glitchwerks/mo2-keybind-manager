"""Diagnostic resolution of MCM Helper keymaps with proven ESS property identity."""

from __future__ import annotations

import re
from dataclasses import dataclass
from enum import StrEnum

from ..keycodes import is_unbound, is_valid_code
from .ess import Save
from .mcm_common import SavedValueSource
from .save_keys import MemberIssue, MemberQuery, read_int_members

_PLUGIN = re.compile(r'[^<>:"/\\|?*\x00-\x1f]+\.es[mpl]', re.IGNORECASE)
_LOCAL_FORM = re.compile(r"(?:0[xX])?[0-9a-fA-F]{1,6}")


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
