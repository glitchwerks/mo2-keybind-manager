"""Read exact typed members from Skyrim SE Papyrus instances."""

from __future__ import annotations

import os
import struct
import zlib
from collections import defaultdict
from collections.abc import Iterable
from dataclasses import dataclass
from enum import StrEnum

from ..keycodes import is_valid_code
from ..model import GAMEPLAY, BindStatus, Keybind, KeyChord, ParseResult, SetIn, SourceRef
from ..vfs import Vfs, read_error
from .ess import LIMIT, Reader, Save, read_save
from .plugin_defaults import Rule, rules_for

_MAX_STATIC_FORMS = 65_536
_MAX_ARRAY_HEADERS = 65_536


@dataclass(frozen=True)
class MemberQuery:
    """Exact attached script, declaring class and serialized member name.

    ``form`` is a resolved, save-local full or light FormID. An auto-property
    uses its backing member (for example ``::PresetKey_var``). The caller
    establishes the binding semantics and the identity of the target form.
    An optional type selects an exact Bool, String or object reference. An Int[]
    query additionally requires a literal, zero-based ``array_index``.
    """

    form: int
    script: str
    declaring_script: str
    member: str
    value_type: str = "Int"
    array_index: int | None = None


class MemberIssue(StrEnum):
    """Why an exact query could not establish a saved member value."""

    MISSING_SCRIPT = "missing_script"
    AMBIGUOUS_SCRIPT = "ambiguous_script"
    INVALID_HIERARCHY = "invalid_hierarchy"
    MISSING_MEMBER = "missing_member"
    AMBIGUOUS_MEMBER = "ambiguous_member"
    NON_INTEGER = "non_integer"
    TYPE_MISMATCH = "type_mismatch"
    UNRESOLVED_REFERENCE = "unresolved_reference"
    UNRESOLVED_ARRAY = "unresolved_array"
    UNSUPPORTED_FORM = "unsupported_form"
    MISSING_INSTANCE = "missing_instance"
    AMBIGUOUS_INSTANCE = "ambiguous_instance"
    MISSING_DATA = "missing_data"
    INVALID_DATA = "invalid_data"
    MALFORMED_SAVE = "malformed_save"


@dataclass(frozen=True)
class ReferenceTarget:
    """Exact serialized Papyrus reference to one static script attachment."""

    script: str
    form: int
    instance_id: int


@dataclass(frozen=True)
class MemberResult:
    """Exact typed scalar or static instance reference, with unresolved diagnostics."""

    value: int | str | None = None
    reason: MemberIssue | None = None
    detail: str = ""
    reference: ReferenceTarget | None = None


@dataclass(frozen=True)
class _MemberSlot:
    script: int
    index: int
    total: int


@dataclass(frozen=True, slots=True)
class _ClassLayout:
    offset: int
    total: int
    enter: int
    leave: int


def _definitions(
    reader: Reader, originals: list[bytes] | None = None, *, validate_all: bool = False
) -> tuple[list[bytes], dict[int, tuple[int, memoryview]]]:
    """Index script definitions while retaining views of the member tables."""
    if reader.short() not in (2, 3, 4, 5, 6):
        raise ValueError("unsupported Papyrus version")
    count = reader.uint()
    if count > 1_000_000:
        raise ValueError("unsupported Papyrus string count")
    strings = []
    for _ in range(count):
        raw = reader.string()
        if originals is not None:
            originals.append(raw)
        strings.append(raw.lower())
    definitions = {}
    count = reader.uint()
    if count > len(strings):
        raise ValueError("invalid script definition count")
    for _ in range(count):
        name, parent = reader.uint(), reader.uint()
        if name >= len(strings) or parent >= len(strings):
            raise ValueError("invalid script definition name or parent index")
        if name in definitions:
            raise ValueError("duplicate script definition")
        members = reader.take(reader.uint() * 8)
        if validate_all and any(
            member >= len(strings) or kind >= len(strings)
            for member, kind in struct.iter_unpack("<II", members)
        ):
            raise ValueError("invalid script member name or type index")
        definitions[name] = parent, members
    return strings, definitions


def script_static_forms(save: Save, scripts: Iterable[str]) -> dict[str, tuple[int, ...]]:
    """List exact saved script attachments to resolvable static forms.

    This is a header inventory, not evidence of which instance executes a
    call. An ambiguous script definition, repeated instance ID/form, or any
    unresolved attachment for a requested script suppresses that script's
    candidates so dropping a dynamic reference cannot imply uniqueness.
    """
    requested = {}
    for index, script in enumerate(scripts):
        if index >= _MAX_STATIC_FORMS or not isinstance(script, str) or not 0 < len(script) <= 4096:
            raise ValueError("Invalid or excessive static script inventory queries")
        requested[script] = script.encode().lower()
    if not requested:
        return {}
    if len(save.papyrus) > LIMIT:
        raise ValueError("Papyrus data exceeds the 128 MiB limit")
    reader = Reader(save.papyrus)
    try:
        strings, definitions = _definitions(reader)
        names = set(requested.values())
        matches = defaultdict(list)
        for script in definitions:
            if strings[script] in names:
                matches[strings[script]].append(script)
        wanted = {ids[0] for ids in matches.values() if len(ids) == 1}
        records = reader.take(reader.uint() * 20)
    except (struct.error, IndexError) as exc:
        raise ValueError("Invalid Papyrus instance header") from exc

    forms = defaultdict(set)
    blocked = set()
    instances = {}
    for eid, script, ref in struct.iter_unpack("<QI4x3sx", records):
        if script not in wanted or script in blocked:
            continue
        form = save.resolve(int.from_bytes(ref, "big"))
        if not eid or form is None or not 0 < form < 0xFF000000 or form in forms[script]:
            blocked.add(script)
        elif eid in instances:
            blocked.update((script, instances[eid]))
        else:
            instances[eid] = script
            forms[script].add(form)
            if len(instances) > _MAX_STATIC_FORMS:
                raise ValueError("Static script attachment inventory budget exceeded")

    # Detect reuse of a selected ID even by an unrelated or blocked script.
    seen = set()
    for (eid,) in struct.iter_unpack("<Q12x", records):
        if eid in instances:
            if eid in seen:
                blocked.add(instances[eid])
            seen.add(eid)
    result = {}
    for name, encoded in requested.items():
        ids = matches[encoded]
        result[name] = (
            tuple(sorted(forms[ids[0]])) if len(ids) == 1 and ids[0] not in blocked else ()
        )
    return result


def _layouts(
    scripts: Iterable[int], strings: list[bytes], definitions: dict[int, tuple[int, memoryview]]
) -> dict[int, _ClassLayout]:
    """Index reachable ancestors once and label each valid rooted hierarchy.

    Every script contributes at most one parent edge. Iterative depth-first
    traversal assigns base-first member offsets and a half-open subtree
    interval per class. An ancestor check is then a constant-space interval
    comparison, even when many queries share a long inheritance chain. Missing
    parents and cycles have no valid root, so those classes receive no layout.
    """
    seen = set()
    children = defaultdict(list)
    roots = []
    for script in scripts:
        current = script
        while current not in seen and current in definitions and strings[current]:
            seen.add(current)
            parent = definitions[current][0]
            if strings[parent]:
                children[parent].append(current)
            else:
                roots.append(current)
            current = parent

    layouts = {}
    pending = [(root, 0, None) for root in roots]
    ordinal = 0
    while pending:
        script, offset, enter = pending.pop()
        total = offset + len(definitions[script][1]) // 8
        if enter is not None:
            layouts[script] = _ClassLayout(offset, total, enter, ordinal)
        else:
            pending.append((script, offset, ordinal))
            ordinal += 1
            pending.extend((child, total, None) for child in children.get(script, ()))
    return layouts


def _member_slots(
    reader: Reader,
    queries: tuple[MemberQuery, ...],
    results: dict[MemberQuery, MemberResult],
    originals: list[bytes] | None,
    *,
    validate_all: bool = False,
) -> tuple[dict[MemberQuery, _MemberSlot], list[bytes]]:
    """Index only requested declarations and resolve each exact inherited slot."""
    strings, definitions = _definitions(reader, originals, validate_all=validate_all)
    requested = {
        name.encode().lower()
        for query in queries
        for name in (query.script, query.declaring_script, query.value_type)
    }
    scripts = defaultdict(list)
    for script in definitions:
        name = strings[script]
        if name in requested:
            scripts[name].append(script)

    resolved = {}
    wanted = defaultdict(set)
    for query in queries:
        if not 0 < query.form < 0xFF000000:
            results[query] = MemberResult(reason=MemberIssue.UNSUPPORTED_FORM)
            continue
        attached = scripts.get(query.script.encode().lower(), [])
        declaring = scripts.get(query.declaring_script.encode().lower(), [])
        if not attached or not declaring:
            results[query] = MemberResult(reason=MemberIssue.MISSING_SCRIPT)
        elif len(attached) != 1 or len(declaring) != 1:
            results[query] = MemberResult(reason=MemberIssue.AMBIGUOUS_SCRIPT)
        else:
            member = query.member.encode().lower()
            resolved[query] = attached[0], declaring[0], member
            wanted[declaring[0]].add(member)

    # A declaring class can be shared by many attached instances and queries.
    # Inspect its table once, storing only the requested fields.
    members = {}
    for declaring, names in wanted.items():
        for index, (name, kind) in enumerate(struct.iter_unpack("<II", definitions[declaring][1])):
            member = strings[name]
            if member in names:
                key = declaring, member
                if key in members:
                    members[key] = MemberResult(reason=MemberIssue.AMBIGUOUS_MEMBER)
                else:
                    members[key] = index, strings[kind]

    layouts = _layouts((attached for attached, _, _ in resolved.values()), strings, definitions)
    slots = {}
    for query, (attached, declaring, member) in resolved.items():
        layout = layouts.get(attached)
        declaration = layouts.get(declaring)
        field = members.get((declaring, member))
        if (
            layout is None
            or declaration is None
            or not declaration.enter <= layout.enter < declaration.leave
        ):
            results[query] = MemberResult(reason=MemberIssue.INVALID_HIERARCHY)
        elif isinstance(field, MemberResult):
            results[query] = field
        elif field is None:
            results[query] = MemberResult(reason=MemberIssue.MISSING_MEMBER)
        else:
            index, field_type = field
            expected = query.value_type.encode().lower()
            valid_array = (
                expected == b"int[]"
                and type(query.array_index) is int
                and 0 <= query.array_index < LIMIT // 5
            )
            valid_scalar = query.array_index is None and (
                expected in (b"int", b"bool", b"string") or len(scripts.get(expected, [])) == 1
            )
            if field_type != expected or not (valid_array or valid_scalar):
                reason = (
                    MemberIssue.NON_INTEGER if expected == b"int" else MemberIssue.TYPE_MISMATCH
                )
                results[query] = MemberResult(reason=reason)
            else:
                slots[query] = _MemberSlot(attached, declaration.offset + index, layout.total)
    return slots, strings


def _skip_instance_sections(
    reader: Reader, capture_arrays: bool = False, *, validate_string_count: int | None = None
) -> tuple[int, dict[int, tuple[int, int]]]:
    """Advance to instance data; retain bounded array headers only when queried."""
    reference_count = reader.uint()
    references = reader.take(reference_count * 12)
    # Like instance headers, reference headers contain an EID and script name.
    if validate_string_count is not None and any(
        name >= validate_string_count for _, name in struct.iter_unpack("<QI", references)
    ):
        raise ValueError("invalid Papyrus reference script index")
    array_count = reader.uint()
    arrays = {}
    if capture_arrays and array_count > _MAX_ARRAY_HEADERS:
        raise ValueError("Papyrus array header budget exceeded")
    for _ in range(array_count):
        eid = int.from_bytes(reader.take(8), "little")
        kind = reader.byte()
        if validate_string_count is not None and kind > 7:
            raise ValueError("invalid Papyrus array header type")
        if kind in (1, 7):
            name = reader.uint()
            if validate_string_count is not None and name >= validate_string_count:
                raise ValueError("invalid Papyrus array type index")
        length = reader.uint()
        if capture_arrays:
            if not eid or eid in arrays or length > LIMIT // 5:
                raise ValueError("invalid or duplicate Papyrus array header")
            arrays[eid] = kind, length
    reader.take(4)  # runtime
    reader.take(reader.uint() * 5)  # active scripts
    return reference_count, arrays


def _instances(
    reader: Reader,
    save: Save,
    slots: dict[MemberQuery, _MemberSlot],
    results: dict[MemberQuery, MemberResult],
    *,
    validate_string_count: int | None = None,
) -> tuple[dict[int, list[MemberQuery]], int, memoryview, int, dict[int, tuple[int, int]]]:
    """Match exact form/script pairs and reject duplicate target instance IDs."""
    count = reader.uint()
    records = reader.take(count * 20)
    wanted = {(slot.script, query.form) for query, slot in slots.items()}
    scripts = {slot.script for slot in slots.values()}
    matches = {}
    for eid, name, ref in struct.iter_unpack("<QI4x3sx", records):
        if validate_string_count is not None and name >= validate_string_count:
            raise ValueError("invalid Papyrus instance script index")
        if name not in scripts:
            continue
        identity = name, save.resolve(int.from_bytes(ref, "big"))
        if identity in wanted:
            matches[identity] = None if identity in matches else eid

    # A repeated ID could belong to a different, unrequested form/script pair
    # as well. Validate selected IDs in the shared bounded header view without
    # retaining a potentially enormous index of unrelated instances.
    selected = {eid for eid in matches.values() if eid}
    seen = set()
    duplicates = set()
    for (eid,) in struct.iter_unpack("<Q12x", records):
        if eid in selected:
            if eid in seen:
                duplicates.add(eid)
            seen.add(eid)
    instances = defaultdict(list)
    for query, slot in slots.items():
        identity = slot.script, query.form
        eid = matches.get(identity)
        if identity in matches and (eid is None or eid in duplicates):
            results[query] = MemberResult(reason=MemberIssue.AMBIGUOUS_INSTANCE)
        elif not eid:
            results[query] = MemberResult(reason=MemberIssue.MISSING_INSTANCE)
        else:
            instances[eid].append(query)
    references, arrays = _skip_instance_sections(
        reader,
        validate_string_count is not None or any(query.array_index is not None for query in slots),
        validate_string_count=validate_string_count,
    )
    return instances, count, records, references, arrays


def _value(
    reader: Reader, selected: bool, *, validate_string_count: int | None = None
) -> tuple[int, int | tuple[int, int] | None]:
    """Advance by serialized type and decode only explicitly requested members."""
    kind = reader.byte()
    if (
        validate_string_count is not None
        and kind in (1, 2, 7, 11, 17)
        and struct.unpack_from("<I", reader.data, reader.pos)[0] >= validate_string_count
    ):
        raise ValueError("invalid Papyrus variable string index")
    if selected and kind == 3:
        return kind, int.from_bytes(reader.take(4), "little", signed=True)
    if selected and kind in (2, 5):
        return kind, reader.uint()
    if selected and kind == 1:
        return kind, (reader.uint(), int.from_bytes(reader.take(8), "little"))
    if selected and kind == 13:
        return kind, int.from_bytes(reader.take(8), "little")
    if kind in (0, 2, 3, 4, 5):
        reader.take(4)
    elif kind in (1, 7, 11, 17):
        reader.take(12)
    elif 12 <= kind <= 16:
        reader.take(8)
    else:
        raise ValueError(f"unsupported Papyrus variable type {kind}")
    return kind, None


def _typed_value(
    query: MemberQuery,
    kind: int,
    raw: int | tuple[int, int] | None,
    strings: list[bytes],
    originals: list[bytes] | None,
    links: dict[MemberQuery, int],
) -> MemberResult:
    expected = query.value_type.encode().lower()
    if expected == b"int":
        return (
            MemberResult(value=raw)
            if kind == 3 and type(raw) is int
            else MemberResult(reason=MemberIssue.NON_INTEGER)
        )
    if expected == b"bool":
        if kind != 5:
            return MemberResult(reason=MemberIssue.TYPE_MISMATCH)
        if type(raw) is not int or raw not in (0, 1):
            return MemberResult(reason=MemberIssue.INVALID_DATA)
        return MemberResult(value=raw)
    if expected == b"string":
        if kind == 2 and type(raw) is int and originals is not None and raw < len(originals):
            try:
                return MemberResult(value=originals[raw].decode("utf-8"))
            except UnicodeDecodeError:
                return MemberResult(reason=MemberIssue.INVALID_DATA)
        return MemberResult(reason=MemberIssue.TYPE_MISMATCH)
    if expected == b"int[]":
        if kind == 13 and type(raw) is int and raw:
            links[query] = raw
            return MemberResult()
        return MemberResult(reason=MemberIssue.UNRESOLVED_ARRAY)
    if kind == 1 and isinstance(raw, tuple):
        type_index, target = raw
        if target and type_index < len(strings) and strings[type_index] == expected:
            links[query] = target
            return MemberResult()
    return MemberResult(reason=MemberIssue.UNRESOLVED_REFERENCE)


def _read_instance_data(
    reader: Reader,
    instances: dict[int, list[MemberQuery]],
    count: int,
    slots: dict[MemberQuery, _MemberSlot],
    results: dict[MemberQuery, MemberResult],
    strings: list[bytes],
    originals: list[bytes] | None,
    *,
    validate_string_count: int | None = None,
) -> dict[MemberQuery, int]:
    """Scan serialized instance data once, reading only verified member slots."""
    seen = set()
    links = {}
    for _ in range(count):
        eid = int.from_bytes(reader.take(8), "little")
        flags = reader.byte()
        state = reader.take(12 if flags & 4 else 8)  # state and extra fields
        if (
            validate_string_count is not None
            and struct.unpack_from("<I", state)[0] >= validate_string_count
        ):
            raise ValueError("invalid Papyrus instance state index")
        size = reader.uint()
        queries = instances.get(eid, ())
        targets = defaultdict(list)
        if queries:
            if eid in seen or size != slots[queries[0]].total:
                for query in queries:
                    results[query] = MemberResult(reason=MemberIssue.INVALID_DATA)
                    links.pop(query, None)
            else:
                for query in queries:
                    targets[slots[query].index].append(query)
            seen.add(eid)
        for index in range(size):
            selected = targets.get(index, ())
            kind, raw = _value(reader, bool(selected), validate_string_count=validate_string_count)
            for query in selected:
                results[query] = _typed_value(query, kind, raw, strings, originals, links)
    for eid, queries in instances.items():
        if eid not in seen:
            for query in queries:
                results[query] = MemberResult(reason=MemberIssue.MISSING_DATA)
    return links


def _resolve_reference_targets(
    save: Save,
    records: memoryview,
    strings: list[bytes],
    links: dict[MemberQuery, int],
    results: dict[MemberQuery, MemberResult],
) -> None:
    """Resolve exact serialized IDs, never choosing by class name alone."""
    links = {query: eid for query, eid in links.items() if query.array_index is None}
    if not links:
        return
    wanted = set(links.values())
    matches = {}
    for eid, script, ref in struct.iter_unpack("<QI4x3sx", records):
        if eid in wanted:
            if eid in matches or script >= len(strings):
                matches[eid] = None
            else:
                matches[eid] = strings[script], save.resolve(int.from_bytes(ref, "big"))
    for query, eid in links.items():
        target = matches.get(eid)
        if (
            target is not None
            and target[0] == query.value_type.encode().lower()
            and target[1] is not None
            and 0 < target[1] < 0xFF000000
        ):
            results[query] = MemberResult(
                reference=ReferenceTarget(query.value_type, target[1], eid)
            )
        else:
            results[query] = MemberResult(reason=MemberIssue.UNRESOLVED_REFERENCE)


def _resolve_array_values(
    reader: Reader,
    reference_count: int,
    arrays: dict[int, tuple[int, int]],
    links: dict[MemberQuery, int],
    results: dict[MemberQuery, MemberResult],
    *,
    validate_string_count: int | None = None,
) -> None:
    """Resolve literal indices in serialized Int arrays by their exact IDs.

    Layout cross-checked against FallrimTools' Papyrus.java and ArrayInfo.java:
    reference data precedes array data; each array's header describes its data length.
    """
    selected = defaultdict(lambda: defaultdict(list))
    for query, eid in links.items():
        if query.array_index is None:
            continue
        header = arrays.get(eid)
        if header is None or header[0] != 3 or query.array_index >= header[1]:
            results[query] = MemberResult(reason=MemberIssue.UNRESOLVED_ARRAY)
        else:
            selected[eid][query.array_index].append(query)
    if not selected and validate_string_count is None:
        return
    for _ in range(reference_count):
        reader.take(8)
        flags = reader.byte()
        reference = reader.take(12 if flags & 4 else 8)
        if (
            validate_string_count is not None
            and struct.unpack_from("<I", reference)[0] >= validate_string_count
        ):
            raise ValueError("invalid Papyrus reference type index")
        for _ in range(reader.uint()):
            _value(reader, False, validate_string_count=validate_string_count)
    seen = set()
    for _ in arrays:
        eid = int.from_bytes(reader.take(8), "little")
        if eid in seen or eid not in arrays:
            raise ValueError("invalid or duplicate Papyrus array data ID")
        seen.add(eid)
        targets = selected.get(eid, {})
        for index in range(arrays[eid][1]):
            queries = targets.get(index, ())
            kind, raw = _value(reader, bool(queries), validate_string_count=validate_string_count)
            for query in queries:
                results[query] = (
                    MemberResult(value=raw)
                    if kind == 3 and type(raw) is int
                    else MemberResult(reason=MemberIssue.TYPE_MISMATCH)
                )


def _decode_members(
    save: Save,
    queries: tuple[MemberQuery, ...],
    results: dict[MemberQuery, MemberResult],
    *,
    validate_all: bool = False,
) -> None:
    """Read the supported Papyrus sections, raising on malformed serialized data."""
    if len(save.papyrus) > LIMIT:
        raise ValueError("Papyrus data exceeds the 128 MiB limit")
    reader = Reader(save.papyrus)
    originals = [] if any(query.value_type.casefold() == "string" for query in queries) else None
    slots, strings = _member_slots(reader, queries, results, originals, validate_all=validate_all)
    validation_count = len(strings) if validate_all else None
    instances, count, records, reference_count, arrays = _instances(
        reader, save, slots, results, validate_string_count=validation_count
    )
    links = _read_instance_data(
        reader,
        instances,
        count,
        slots,
        results,
        strings,
        originals,
        validate_string_count=validation_count,
    )
    _resolve_reference_targets(save, records, strings, links, results)
    _resolve_array_values(
        reader, reference_count, arrays, links, results, validate_string_count=validation_count
    )


def validate_papyrus(save: Save) -> None:
    """Validate the supported structural data without requiring a matching binding."""
    _decode_members(save, (), {}, validate_all=True)


def read_typed_members(
    save: Save, queries: Iterable[MemberQuery]
) -> dict[MemberQuery, MemberResult]:
    """Resolve exact Int/Bool/String members, Int array elements and static references.

    Only static forms are supported. Unknown member values remain unresolved;
    malformed serialized data invalidates the batch, including earlier reads.
    Object references require the declared and serialized script type to match
    the target header exactly. Bool values are canonical integers (0 or 1).
    Raw values have no inferred keybind semantics.
    """
    unique = tuple(dict.fromkeys(queries))
    if not unique:
        return {}
    results = {}
    try:
        _decode_members(save, unique, results)
    except (ValueError, IndexError, struct.error) as exc:
        return {
            query: MemberResult(reason=MemberIssue.MALFORMED_SAVE, detail=str(exc))
            for query in unique
        }
    return results


def read_int_members(save: Save, queries: Iterable[MemberQuery]) -> dict[MemberQuery, MemberResult]:
    """Resolve only Int queries through the shared typed Papyrus reader."""
    unique = tuple(dict.fromkeys(queries))
    if any(
        query.value_type.casefold() != "int" or query.array_index is not None for query in unique
    ):
        raise ValueError("read_int_members requires Int queries")
    return read_typed_members(save, unique)


def saved_code(save: Save, rule: Rule) -> int:
    """Read the verified rule's auto-property and validate it as a keycode."""
    query = MemberQuery(
        save.form_id(rule.plugin, rule.local), rule.script, rule.script, f"::{rule.prop}_var"
    )
    result = read_int_members(save, [query])[query]
    code = result.value
    if code is None:
        raise ValueError(result.detail or str(result.reason).replace("_", " "))
    if not is_valid_code(code) and code not in (-1, 0, 255):
        raise ValueError(f"invalid saved key code {code}")
    return code


@dataclass(frozen=True)
class SaveKeysParser:
    """Optional worker-side reader for the dialog's selected save."""

    path: str
    profile: str
    other_save_source: bool = False
    name = "Skyrim save"

    def parse(self, vfs: Vfs) -> ParseResult:
        """Emit a saved key or an explicit clear for each supported quest."""
        result = ParseResult()
        filename = os.path.basename(self.path)
        enabled = []
        rules, _ = rules_for(vfs)
        for rule in rules:
            try:
                files = vfs.plugin_files(rule.plugin)
            except (ValueError, OSError):
                continue  # The plugin defaults parser reports the lookup error.
            if files and files[0][1]:
                enabled.append((rule, files[0][1][-1].origin))
        if not enabled:
            if not self.other_save_source:
                result.warnings.append(f"{filename}: no supported save-bound mods enabled")
            return result
        try:
            save = read_save(self.path)
        except (OSError, ValueError, struct.error, zlib.error) as exc:
            result.warnings.append(f"{filename}: {read_error(exc)}")
            return result
        for rule, owner in enabled:
            try:
                code = saved_code(save, rule)
            except (ValueError, IndexError, struct.error) as exc:
                result.warnings.append(f"{filename} / {rule.setting}: {read_error(exc)}")
                continue
            bound = is_valid_code(code)
            source = SourceRef(
                self.name,
                filename,
                self.path,
                self.profile,
                SetIn.SAVE,
                None,
                None,
                str(code),
                rule.setting,
            )
            result.binds.append(
                Keybind(
                    0,
                    owner,
                    rule.action,
                    GAMEPLAY,
                    True,
                    KeyChord(code) if bound else None,
                    BindStatus.SET_IN_GAME if bound else BindStatus.UNBOUND,
                    source,
                )
            )
        return result
