"""Bounded typed Papyrus inventory shared by the production scanner and diagnostics."""

from __future__ import annotations

import struct
from collections import Counter, defaultdict, deque
from collections.abc import Iterable
from dataclasses import asdict, dataclass, field, replace
from pathlib import Path
from stat import S_ISDIR, S_ISREG
from typing import TYPE_CHECKING

from ..vfs import GAME, MAX_ARCHIVE_COPIES, OVERWRITE, FileCopy, Vfs
from .ess import LIMIT, Reader, Save
from .jsonutil_keymaps import find_jsonutil_keymaps
from .pex import MAX_PEX_BYTES, Operand, PexError, PexFunction, PexObject, parse_pex
from .pex_keymaps import (
    _CALL_OPCODES,
    _FRAMEWORK_BASES,
    _INPUT_METHODS,
    _KEYMAP_METHODS,
    _REGISTRATION_METHODS,
    MAX_ANALYSIS_STATES,
    MAX_DEF_USE_STATES,
    MAX_HELPER_DEPTH,
    _Flow,
    _identifier,
    _Scripts,
    find_keymap_calls,
)
from .save_bound import BASE_SCRIPTS, NEEDLE
from .save_keys import _definitions

if TYPE_CHECKING:
    from .bsa_scripts import BsaScriptIndex

MAX_SCRIPT_NAMES = 100_000
MAX_CANDIDATE_FILES = 10_000
MAX_ANCESTORS = 128
MAX_ANCESTOR_CACHE_ITEMS = 50_000
MAX_ANCESTOR_CACHE_BYTES = 16 * 1024 * 1024
MAX_SITES = 65_536
MAX_ARCHIVES = 1024
_MAX_DISCOVERY_ASSOCIATIONS = 4 * MAX_SCRIPT_NAMES
_MAX_DISCOVERY_BYTES = 64 * 1024 * 1024
_NON_MENU_ROOTS = frozenset(
    {
        "form",
        "quest",
        "alias",
        "referencealias",
        "locationalias",
        "activemagiceffect",
        "objectreference",
        "actor",
    }
)
_GETTER_OPCODES = {"NOP", "ASSIGN", "CAST", "PROPGET", "CALLMETHOD", "RETURN"}
_INPUT_NAMES = set(_INPUT_METHODS) | set(_KEYMAP_METHODS) | set(_REGISTRATION_METHODS)
_INPUT_HANDLERS = {
    "onkeymapchange",
    "onkeymapchangest",
    "onkeydown",
    "onkeyup",
    "oncontroldown",
    "oncontrolup",
}


@dataclass(frozen=True)
class _ArchivedScript:
    index: BsaScriptIndex
    member: str
    declaring_provider: str | None


@dataclass
class _ProviderIndex:
    """Bounded physical script associations for owners discovered after indexing."""

    names: dict[str, set[str]] = field(default_factory=lambda: defaultdict(set))
    loose_origins: dict[str, str] = field(default_factory=dict)
    remaining: int = _MAX_DISCOVERY_ASSOCIATIONS
    complete: bool = True

    def add(self, provider: str, name: str, *, loose: bool = False) -> None:
        if loose:
            # The physical layers are visited highest-priority first. Match
            # the loose detector's lowest declaring origin, not the winner.
            self.loose_origins[name] = provider
        if not self.complete or name in self.names[provider]:
            return
        if self.remaining == 0:
            self.complete = False
            self.names.clear()
            return
        self.names[provider].add(name)
        self.remaining -= 1


def _read_script_data(path: Path | _ArchivedScript) -> bytes:
    if isinstance(path, _ArchivedScript):
        from .bsa_scripts import BsaScriptError, read_bsa_script

        try:
            return read_bsa_script(path.index, path.member)
        except BsaScriptError as exc:
            raise PexError(str(exc)) from exc
    with path.open("rb") as file:
        return file.read(MAX_PEX_BYTES + 1)


def _read_script(path: Path | _ArchivedScript):
    return parse_pex(_read_script_data(path))


def _scripts_directory(base: Path) -> Path | None:
    """Resolve the physical direct Scripts directory, including case-sensitive fixtures."""
    candidate = base / "Scripts"
    try:
        return candidate if S_ISDIR(candidate.stat().st_mode) else None
    except FileNotFoundError:
        matches = [entry for entry in base.iterdir() if entry.name.casefold() == "scripts"]
        if len(matches) > 1:
            raise ValueError("Ambiguous case-insensitive Scripts directory")
        if matches and S_ISDIR(matches[0].stat().st_mode):
            return matches[0]
        return None


def _index_loose_layers(
    layers: Iterable[FileCopy], candidates: set[str], *, strict=False, sources=None
):
    """Enumerate physical loose scripts in the supplied highest-first Data layers.

    A listed PEX that cannot be read remains the winner. A directory-level
    failure cannot establish the winning script names below it.
    """
    winners = {}
    candidate_files = defaultdict(set)
    failed_dirs = 0
    for layer in layers:
        base = Path(layer.real_path)
        provider = layer.origin
        try:
            if not S_ISDIR(base.stat().st_mode):
                raise ValueError("Invalid active Data layer")
            folder = _scripts_directory(base)
            if folder is None:
                continue
            names = set()
            for path in folder.iterdir():
                if path.suffix.casefold() != ".pex":
                    continue
                name = path.name.casefold()
                try:
                    if not S_ISREG(path.stat().st_mode):
                        continue
                except OSError:
                    # The file name was enumerated. Retain its priority even
                    # if opening that exact file later fails.
                    pass
                if name in names:
                    raise ValueError("Ambiguous case-insensitive PEX filename")
                names.add(name)
                winners.setdefault(name, (provider, path))
                if provider in candidates:
                    candidate_files[name].add(provider)
                if sources is not None:
                    sources.add(provider, name, loose=True)
                if len(winners) > MAX_SCRIPT_NAMES or len(candidate_files) > MAX_CANDIDATE_FILES:
                    raise OverflowError("Loose PEX inventory budget exceeded")
        except FileNotFoundError:
            # Empty optional Data layers are normal in direct fixtures.
            if strict and provider not in {OVERWRITE, GAME, "Game Data"}:
                failed_dirs += 1
        except (OSError, ValueError):
            failed_dirs += 1
        except OverflowError as exc:
            raise ValueError(str(exc)) from exc
    return winners, candidate_files, failed_dirs


def _index_archive_files(
    archives,
    candidates,
    winners,
    candidate_files,
    *,
    loose_complete=True,
    sources=None,
    archive_copies=None,
    unresolved_origins=None,
    mixed_origins=None,
):
    """Index unique archived PEX winners from a complete active archive inventory.

    Loose files always win. Multiple distinct active archives containing the
    same script name are unresolved because the manifest does not prove
    per-file priority. Replaced copies of an active archive contribute only
    origin associations for members also in its winning copy or an active
    loose winner. A verified distinct archive origin and lowest loose provider
    cannot establish a common declaring owner.
    """
    from .bsa_scripts import BsaScriptError, index_bsa_scripts

    names = [Path(copy.real_path).name.casefold() for copy in archives]
    if len(names) > MAX_ARCHIVES or len(names) != len(set(names)):
        raise ValueError("Duplicate or excessive active archive list")
    groups = [[copy] for copy in archives] if archive_copies is None else archive_copies
    if (
        len(groups) != len(archives)
        or sum(len(group) for group in groups) > MAX_ARCHIVE_COPIES
        or any(
            not group
            or group[0] != archive
            or any(Path(copy.real_path).name.casefold() != name for copy in group)
            for group, archive, name in zip(groups, archives, names)
        )
    ):
        raise ValueError("Invalid active BSA copy groups")
    archive_scripts = {}
    originals = defaultdict(set)
    ambiguous = set()
    errors = Counter()
    origin_errors = Counter()
    scanned = 0
    for group in groups:
        archive = group[0]
        provider = archive.origin
        try:
            index = index_bsa_scripts(Path(archive.real_path))
        except (BsaScriptError, OSError) as exc:
            errors[str(exc) if isinstance(exc, BsaScriptError) else "archive read failed"] += 1
            continue
        scanned += 1
        declaring = dict.fromkeys(index.members, provider)
        origins_complete = True
        for lower in group[1:]:
            try:
                lower_index = index_bsa_scripts(Path(lower.real_path))
            except (BsaScriptError, OSError) as exc:
                origin_errors[
                    str(exc) if isinstance(exc, BsaScriptError) else "archive read failed"
                ] += 1
                origins_complete = False
                continue
            for member in lower_index.members:
                if member not in index.members and member not in winners:
                    continue
                declaring[member] = lower.origin
                if sources is not None:
                    sources.add(lower.origin, member)
                if lower.origin in candidates:
                    originals[member].add(lower.origin)
        if not origins_complete and unresolved_origins is not None:
            unresolved_origins.update(declaring)
        if sources is not None and mixed_origins is not None:
            mixed_origins.update(
                member
                for member, archive_owner in declaring.items()
                if member in sources.loose_origins
                and sources.loose_origins[member] != archive_owner
            )
        for member in index.members:
            if sources is not None:
                sources.add(provider, member)
            if provider in candidates:
                originals[member].add(provider)
            if member not in winners and member not in ambiguous:
                if member in archive_scripts:
                    del archive_scripts[member]
                    ambiguous.add(member)
                else:
                    archive_scripts[member] = (
                        provider,
                        _ArchivedScript(
                            index, member, declaring[member] if origins_complete else None
                        ),
                    )
            if len(archive_scripts) + len(ambiguous) + len(winners) > MAX_SCRIPT_NAMES:
                raise ValueError("Archived PEX inventory budget exceeded")
    complete = loose_complete and scanned == len(names)
    if complete:
        if (
            len(set(candidate_files) | (set(originals) & (set(winners) | set(archive_scripts))))
            > MAX_CANDIDATE_FILES
        ):
            raise ValueError("Candidate PEX inventory budget exceeded")
        winners.update(archive_scripts)
    # An unrelated unreadable archive cannot erase a known association for a
    # loose winner and make its original owner appear uniquely established.
    for member, owners in originals.items():
        if member in winners:
            candidate_files[member].update(owners)
            if len(candidate_files) > MAX_CANDIDATE_FILES:
                raise ValueError("Candidate PEX inventory budget exceeded")
    return {
        "declared_archives": len(names),
        "indexed_archives": scanned,
        "loose_inventory_complete": loose_complete,
        "complete": complete,
        "unique_archive_script_winners": len(archive_scripts) if complete else 0,
        "ambiguous_archive_script_names": len(ambiguous),
        "archive_candidate_script_names": len(originals),
        "unresolved_archive_candidate_script_names": sum(name not in winners for name in originals),
        "errors": dict(errors),
        "origin_errors": dict(origin_errors),
    }


def _saved_menu_scope(save: Save) -> tuple[set[bytes], set[bytes]]:
    """Use saved class ancestry and incomplete static attachments as discovery hints."""
    if len(save.papyrus) > LIMIT:
        raise ValueError("Papyrus data exceeds the 128 MiB limit")
    reader = Reader(save.papyrus)
    strings, definitions = _definitions(reader)
    children = defaultdict(list)
    for name, (parent, _) in definitions.items():
        children[parent].append(name)

    def descendants(roots: Iterable[int]) -> set[int]:
        seen = set()
        pending = list(roots)
        while pending:
            name = pending.pop()
            if name not in seen:
                seen.add(name)
                pending.extend(children[name])
        return seen

    menus = descendants(i for i, name in enumerate(strings) if name == b"ski_configbase")
    known_roots = {name.encode() for name in _NON_MENU_ROOTS}
    incomplete = descendants(
        name
        for name, (parent, _) in definitions.items()
        if (parent not in definitions or not strings[parent])
        and strings[name] not in known_roots
        and strings[parent] not in known_roots
    )
    # Old/synthetic ESS metadata can omit the ancestor class declarations.
    # Probe such classes only when the save contains a static attachment.
    records = reader.take(reader.uint() * 20)
    for eid, name, ref in struct.iter_unpack("<QI4x3sx", records):
        if eid and name in incomplete and name not in menus:
            form = save.resolve(int.from_bytes(ref, "big"))
            if form is not None and 0 < form < 0xFF000000:
                menus.add(name)
    return {strings[name] for name in definitions}, {
        strings[name] for name in menus if name in definitions
    }


def _archive_menu_owners(
    saved_names: set[bytes], winners, candidates: set[str], excluded: set[str]
) -> tuple[set[str], int]:
    """Check only archived winners whose class appears in the selected ESS definitions.

    The same marker as the loose MCM detector is sufficient to flag an owner;
    typed PEX analysis and saved instance proof still determine recovered rows.
    Archive-only menus absent from the selected ESS definitions remain outside
    discovery rather than requiring a scan of unrelated archive payloads.
    """
    from .bsa_scripts import BsaScriptError, read_bsa_script

    owners = set()
    failures = 0
    remaining = _MAX_DISCOVERY_BYTES
    checked = 0
    for name, (provider, path) in winners.items():
        if (
            not isinstance(path, _ArchivedScript)
            or path.declaring_provider is None
            or path.declaring_provider in candidates
            or path.declaring_provider in excluded
            or path.declaring_provider in owners
            or name in BASE_SCRIPTS
            or name[:-4].encode("utf-8") not in saved_names
        ):
            continue
        checked += 1
        if checked > MAX_CANDIDATE_FILES:
            raise ValueError("Archive MCM discovery script budget exceeded")
        try:
            payload = read_bsa_script(path.index, path.member)
        except (OSError, BsaScriptError):
            failures += 1
            continue
        remaining -= len(payload)
        if remaining < 0:
            raise ValueError("Archive MCM discovery byte budget exceeded")
        if NEEDLE in payload.lower():
            owners.add(path.declaring_provider)
    return owners, failures


def _indirect_menu_owners(
    hints: set[bytes],
    winners,
    sources: _ProviderIndex,
    candidates: set[str],
    excluded: set[str],
    unresolved_origins: set[str],
) -> tuple[set[str], int]:
    """Prove winning parent chains for relevant loose or archived saved classes."""
    parents: dict[str, str | None] = {}
    remaining = _MAX_DISCOVERY_BYTES
    checked = 0
    failures = 0

    def parent_of(name: str) -> str | None:
        nonlocal remaining, checked, failures
        if name not in parents:
            entry = winners.get(name + ".pex")
            parents[name] = None
            if entry is None:
                failures += 1
                return None
            checked += 1
            if checked > MAX_CANDIDATE_FILES:
                raise ValueError("Indirect MCM discovery script budget exceeded")
            try:
                payload = _read_script_data(entry[1])
            except (OSError, PexError):
                failures += 1
                return None
            remaining -= len(payload)
            if remaining < 0:
                raise ValueError("Indirect MCM discovery byte budget exceeded")
            try:
                objects = parse_pex(payload).objects
            except PexError:
                failures += 1
                return None
            matches = [obj for obj in objects if obj.name.casefold() == name]
            if len(matches) == 1:
                parents[name] = matches[0].parent.casefold()
            else:
                failures += 1
        return parents[name]

    def inherits(name: str) -> bool:
        nonlocal failures
        seen = set()
        while name:
            if name == "ski_configbase":
                return True
            if name in _NON_MENU_ROOTS:
                return False
            if name in seen or len(seen) >= MAX_ANCESTORS:
                failures += 1
                return False
            seen.add(name)
            name = parent_of(name)
        return False

    owners = set()
    for name, (provider, path) in winners.items():
        owner = (
            path.declaring_provider
            if isinstance(path, _ArchivedScript)
            else sources.loose_origins[name]
        )
        script = name[:-4]
        if (
            owner is not None
            and name not in unresolved_origins
            and owner not in candidates
            and owner not in excluded
            and owner not in owners
            and name not in BASE_SCRIPTS
            and script.encode("utf-8") in hints
            and inherits(script)
        ):
            owners.add(owner)
    return owners, failures


def _archive_warnings(archive_scope: dict | None) -> list[str]:
    warnings = []
    if archive_scope is not None and not archive_scope["complete"]:
        warnings.append(
            "Papyrus archive inventory incomplete; archive-only scripts remain unresolved"
        )
    if archive_scope is not None and archive_scope.get("menu_discovery_incomplete"):
        warnings.append("Papyrus: selected-save MCM discovery incomplete")
    if archive_scope is not None and archive_scope.get("origin_errors"):
        warnings.append(
            "Papyrus archive origin inventory incomplete; affected declarations remain unresolved"
        )
    if archive_scope is not None and archive_scope.get("mixed_origin_conflicts"):
        warnings.append("Papyrus: mixed loose/archive declaring ownership unresolved")
    return warnings


def _ancestors(script, winners, cache: dict[str, PexObject | None], errors: Counter):
    """Collect winning classes and reachable helper bodies needed by input sites."""
    originals = {obj.name.casefold(): obj for obj in script.objects}
    seen = set()
    result = {}
    result_items = 0
    result_bytes = 0

    def fail(reason: str):
        errors[reason] += 1
        raise PexError(reason)

    def remember(name: str, obj: PexObject | None) -> None:
        items, bytes_ = _metadata_items(obj), _metadata_bytes(obj)
        if (
            len(cache) >= MAX_ANCESTORS * 4
            or sum(_metadata_items(item) for item in cache.values()) + items
            > MAX_ANCESTOR_CACHE_ITEMS
            or sum(_metadata_bytes(item) for item in cache.values()) + bytes_
            > MAX_ANCESTOR_CACHE_BYTES
        ):
            cache.clear()
        cache[name] = obj

    def read_dependency(name: str) -> PexObject | None:
        if name in originals:
            return originals[name]
        provider = winners.get(name + ".pex")
        if provider is None:
            return None
        if name not in cache:
            try:
                parsed = _read_script(provider[1])
                matches = [obj for obj in parsed.objects if obj.name.casefold() == name]
                if len(matches) != 1:
                    raise PexError("ambiguous dependency declaration")
                metadata = matches[0]
                # Preserve parsed helper bodies within the existing cache caps.
                # Framework methods have their own known contracts.
                obj = replace(
                    metadata,
                    fields=tuple(
                        replace(field, default=Operand("none", None)) for field in metadata.fields
                    ),
                    states=(),
                    auto_state="",
                    functions=(
                        tuple(_compact_function(fn) for fn in metadata.functions)
                        if name in _FRAMEWORK_BASES
                        else metadata.functions
                    ),
                )
            except OSError:
                remember(name, None)
                fail("ancestor read failed")
            except PexError as exc:
                remember(name, None)
                fail(str(exc))
            items, bytes_ = _metadata_items(obj), _metadata_bytes(obj)
            if items > MAX_ANCESTOR_CACHE_ITEMS or bytes_ > MAX_ANCESTOR_CACHE_BYTES:
                remember(name, None)
                fail("ancestor metadata budget exceeded")
            remember(name, obj)
        if cache[name] is None:
            fail("unreadable or unsupported dependency")
        return cache[name]

    def load_chain(name: str) -> None:
        nonlocal result_items, result_bytes
        name = name.casefold()
        while name and name not in seen:
            if len(seen) >= MAX_ANCESTORS:
                fail("ancestor lookup budget exceeded")
            seen.add(name)
            obj = read_dependency(name)
            if obj is None:
                break
            if name not in originals:
                result_items += _metadata_items(obj)
                result_bytes += _metadata_bytes(obj)
                if (
                    result_items > MAX_ANCESTOR_CACHE_ITEMS
                    or result_bytes > MAX_ANCESTOR_CACHE_BYTES
                ):
                    fail("ancestor metadata budget exceeded")
                result[name] = obj
            name = obj.parent.casefold()

    for obj in script.objects:
        load_chain(obj.parent)

    # Only functions containing a potential input call seed dependency discovery.
    # Follow their reachable helper/accessor bodies, not every method in a class.
    pending = deque(
        (obj, fn, obj.name, 0)
        for obj in script.objects
        for fn in obj.functions
        if any(
            ins.opcode in _CALL_OPCODES
            and (_identifier(ins.operands[1 if ins.opcode == "CALLSTATIC" else 0]) or "").casefold()
            in _INPUT_NAMES
            for ins in fn.instructions
        )
    )
    if not pending:
        return result
    scheduled = {(id(fn), receiver.casefold()) for _, fn, receiver, _ in pending}
    budget = [MAX_ANALYSIS_STATES]
    scripts = _Scripts(script, result)
    while pending:
        obj, fn, dispatch_receiver, depth = pending.popleft()
        if len(scheduled) > MAX_DEF_USE_STATES or budget[0] < len(fn.instructions):
            fail("callable dependency budget exceeded")
        budget[0] -= len(fn.instructions)
        flow = _Flow(scripts, obj, fn, budget, dispatch_receiver=dispatch_receiver)
        if flow.graph is None:
            continue
        calls = [
            fn.instructions[index]
            for index in sorted(flow.graph[1])
            if fn.instructions[index].opcode in _CALL_OPCODES | {"PROPGET", "PROPSET"}
        ]
        before = len(result)
        for instruction in calls:
            receiver = flow._helper_receiver(instruction)
            if receiver and receiver.casefold() not in {"input", "jsonutil"}:
                load_chain(receiver)
        if len(result) != before:
            scripts = _Scripts(script, result)
            flow = _Flow(scripts, obj, fn, budget, dispatch_receiver=dispatch_receiver)
        if depth >= MAX_HELPER_DEPTH:
            # Calls beyond the shared depth cap fail their effect proof.
            continue
        for instruction in calls:
            helpers = flow._helper_targets(instruction)
            for owner, helper, receiver in helpers or ():
                identity = id(helper), receiver.casefold()
                if identity not in scheduled:
                    if len(scheduled) >= MAX_DEF_USE_STATES:
                        fail("callable dependency budget exceeded")
                    scheduled.add(identity)
                    pending.append((owner, helper, receiver, depth + 1))
    return result


def _compact_function(fn: PexFunction) -> PexFunction:
    if (
        fn.accessor == "get"
        and not fn.parameters
        and not fn.flags & 3
        and 0 < len(fn.instructions) <= 16
        and len(fn.locals) <= 32
        and all(ins.opcode in _GETTER_OPCODES for ins in fn.instructions)
        and fn.instructions[-1].opcode == "RETURN"
    ):
        return fn
    return replace(fn, state="", return_type="", parameters=(), locals=(), instructions=())


def _metadata_items(obj: PexObject | None) -> int:
    if obj is None:
        return 1
    return (
        1
        + len(obj.fields)
        + len(obj.properties)
        + len(obj.functions)
        + len(obj.states)
        + sum(
            len(fn.parameters)
            + len(fn.locals)
            + len(fn.instructions)
            + sum(len(ins.operands) + len(ins.arguments) for ins in fn.instructions)
            for fn in obj.functions
        )
    )


def _metadata_bytes(obj: PexObject | None) -> int:
    """Conservatively charge names and object overhead, including repeated strings."""
    if obj is None:
        return 256
    chars = len(obj.name) + len(obj.parent)
    chars += sum(len(field.name) + len(field.type) for field in obj.fields)
    chars += sum(
        len(prop.name) + len(prop.type) + len(prop.auto_member or "") for prop in obj.properties
    )
    for fn in obj.functions:
        chars += len(fn.name) + len(fn.accessor or "") + len(fn.return_type) + len(fn.state)
        chars += sum(len(local.name) + len(local.type) for local in (*fn.parameters, *fn.locals))
        for ins in fn.instructions:
            chars += len(ins.opcode) + sum(
                len(op.kind) + (len(op.value) if isinstance(op.value, str) else 0)
                for op in (*ins.operands, *ins.arguments)
            )
    return 256 * _metadata_items(obj) + 4 * chars


def _raw_input_markers(script) -> tuple[Counter, Counter]:
    """Inventory exact opcode and function names before typed receiver validation."""
    calls, handlers = Counter(), Counter()
    for obj in script.objects:
        for fn in obj.functions:
            name = fn.name.casefold()
            if name in _INPUT_HANDLERS:
                handlers[name] += 1
            for ins in fn.instructions:
                if ins.opcode not in {"CALLMETHOD", "CALLPARENT", "CALLSTATIC"}:
                    continue
                method = ins.operands[1 if ins.opcode == "CALLSTATIC" else 0]
                if method.kind == "identifier" and isinstance(method.value, str):
                    name = method.value.casefold()
                    if name in _INPUT_NAMES:
                        calls[name] += 1
    return calls, handlers


def _analyze_inventory(
    winners,
    candidate_files,
    failed_dirs,
    candidates: set[str],
    form_matches: set[str] | None = None,
    *,
    archive_scope: dict | None = None,
    production: bool = False,
    unresolved_origins: frozenset[str] = frozenset(),
) -> dict:
    """Analyze exact winning sources; the associations are kept separate from ownership."""
    errors: Counter = Counter()
    ancestor_errors: Counter = Counter()
    parsed = 0
    parse_failures = 0
    analysis_failures = 0
    scripts_with_calls = 0
    overridden = 0
    ancestor_cache = {}
    sites = []
    jsonutil_sites = []
    jsonutil_errors: Counter = Counter()
    jsonutil = None
    if production and (api := winners.get("jsonutil.pex")) is not None:
        try:
            declaration = _read_script(api[1])
            matches = [obj for obj in declaration.objects if obj.name.casefold() == "jsonutil"]
            if len(matches) == 1:
                jsonutil = matches[0]
            else:
                jsonutil_errors["ambiguous JsonUtil declaration"] += 1
        except (OSError, PexError):
            jsonutil_errors["unreadable JsonUtil declaration"] += 1
    counts: Counter = Counter()
    expressions: dict[str, Counter] = defaultdict(Counter)
    original_associations: dict[str, set[str]] = defaultdict(set)
    winning_candidates: dict[str, set[str]] = defaultdict(set)
    winning_members: set[str] = set()
    winning_reference_members: set[str] = set()
    winning_array_members: set[str] = set()
    candidate_details = {
        name: {
            "associated_scripts": 0,
            "own_winning_scripts": 0,
            "overridden_scripts": 0,
            "archive_winning_scripts": 0,
            "parsed_associated_scripts": 0,
            "parse_errors": Counter(),
            "analysis_errors": Counter(),
            "associated_raw_input_calls": Counter(),
            "associated_input_handler_names": Counter(),
            "winning_calls_by_kind": Counter(),
            "associated_calls_by_kind": Counter(),
            "winning_unresolved_expressions": Counter(),
        }
        for name in sorted(candidates, key=str.casefold)
    }
    for name, owners in sorted(candidate_files.items()):
        provider, path = winners[name]
        # Do not pick a candidate owner from overlapping associations or an
        # incomplete loose inventory. Keep the winning provider separately.
        source_owner = next(iter(owners)) if len(owners) == 1 and not failed_dirs else None
        if name in unresolved_origins or (
            isinstance(path, _ArchivedScript) and source_owner != path.declaring_provider
        ):
            source_owner = None
        overridden += provider not in owners
        for owner in owners:
            detail = candidate_details[owner]
            detail["associated_scripts"] += 1
            detail["own_winning_scripts" if owner == provider else "overridden_scripts"] += 1
            if isinstance(path, _ArchivedScript):
                detail["archive_winning_scripts"] += 1
        try:
            script = _read_script(path)
        except (OSError, PexError) as exc:
            parse_failures += 1
            reason = str(exc) if isinstance(exc, PexError) else "script read failed"
            errors[reason] += 1
            for owner in owners:
                candidate_details[owner]["parse_errors"][reason] += 1
            continue
        parsed += 1
        raw_calls, handler_names = _raw_input_markers(script)
        for owner in owners:
            detail = candidate_details[owner]
            detail["parsed_associated_scripts"] += 1
            detail["associated_raw_input_calls"].update(raw_calls)
            detail["associated_input_handler_names"].update(handler_names)
        try:
            ancestors = _ancestors(script, winners, ancestor_cache, ancestor_errors)
            found = find_keymap_calls(script, ancestors=ancestors)
        except PexError as exc:
            analysis_failures += 1
            errors[str(exc)] += 1
            for owner in owners:
                candidate_details[owner]["analysis_errors"][str(exc)] += 1
            continue
        scripts_with_calls += bool(found)
        if jsonutil is not None and found:
            try:
                json_sites = find_jsonutil_keymaps(
                    script, jsonutil, ancestors=ancestors, keymaps=found
                )
                if len(jsonutil_sites) + len(json_sites) > MAX_SITES:
                    raise ValueError("JsonUtil site inventory budget exceeded")
                jsonutil_sites.extend(
                    {
                        **asdict(item),
                        "script_filename": name,
                        "winning_provider": provider,
                        "owner": source_owner,
                        "archive_file": path.index.path.name
                        if isinstance(path, _ArchivedScript)
                        else None,
                        "jsonutil_provider": api[0],
                        "jsonutil_archive_file": api[1].index.path.name
                        if isinstance(api[1], _ArchivedScript)
                        else None,
                    }
                    for item in json_sites
                )
            except PexError as exc:
                jsonutil_errors[str(exc)] += 1
        for item in found:
            if len(sites) >= MAX_SITES:
                raise ValueError("Typed PEX site inventory budget exceeded")
            counts[item.kind] += 1
            expressions[item.kind][item.key_expression.kind] += 1
            original_associations[item.kind].update(owners)
            for owner in owners:
                candidate_details[owner]["associated_calls_by_kind"][item.kind] += 1
            if provider in candidates:
                winning_candidates[item.kind].add(provider)
                detail = candidate_details[provider]
                detail["winning_calls_by_kind"][item.kind] += 1
                if item.key_expression.kind == "unknown":
                    reason = item.key_expression.reason or "unknown expression"
                    detail["winning_unresolved_expressions"][reason] += 1
                if item.kind == "keymap" and item.key_expression.kind in {
                    "member",
                    "reference_member",
                    "array_member",
                }:
                    winning_members.add(provider)
                if item.kind == "keymap" and item.key_expression.kind == "reference_member":
                    winning_reference_members.add(provider)
                if item.kind == "keymap" and item.key_expression.kind == "array_member":
                    winning_array_members.add(provider)
            receiver_script = item.key_expression.receiver_script
            receiver_provider = (
                winners.get(receiver_script.casefold() + ".pex") if receiver_script else None
            )
            declaring_script = item.key_expression.declaring_script
            declaring_provider = (
                winners.get(declaring_script.casefold() + ".pex") if declaring_script else None
            )
            sites.append(
                {
                    "filename": name,
                    "winning_provider": provider,
                    "archive_file": path.index.path.name
                    if isinstance(path, _ArchivedScript)
                    else None,
                    "original_candidates": sorted(owners, key=str.casefold),
                    "owner": source_owner,
                    "script": item.script,
                    "function": item.function,
                    "state": item.state,
                    "instruction_offset": item.offset,
                    "kind": item.kind,
                    "callee_class": item.callee_class,
                    "method": item.method,
                    "label": item.label,
                    "state_token": item.state_token,
                    "key_expression": asdict(item.key_expression),
                    "receiver_winning_provider": receiver_provider[0]
                    if receiver_provider
                    else None,
                    "receiver_archive_file": (
                        receiver_provider[1].index.path.name
                        if receiver_provider and isinstance(receiver_provider[1], _ArchivedScript)
                        else None
                    ),
                    "declaring_winning_provider": declaring_provider[0]
                    if declaring_provider
                    else None,
                    "declaring_archive_file": (
                        declaring_provider[1].index.path.name
                        if declaring_provider and isinstance(declaring_provider[1], _ArchivedScript)
                        else None
                    ),
                }
            )
    summary = {
        "candidate_count": len(candidates),
        "candidate_scripts": len(candidate_files),
        "winning_provider_outside_candidate_origins": overridden,
        "loose_directory_read_failures": failed_dirs,
        "parsed_scripts": parsed,
        "parse_failures": parse_failures,
        "analysis_failures": analysis_failures,
        "scripts_with_calls": scripts_with_calls,
        "calls_by_kind": dict(counts),
        "call_expressions_by_kind": dict(expressions),
        "original_candidate_associations_by_kind": {
            kind: len(mods) for kind, mods in original_associations.items()
        },
        "winning_candidate_mods_by_kind": {
            kind: len(mods) for kind, mods in winning_candidates.items()
        },
        "winning_candidate_mods_with_keymap_member_locator": len(winning_members),
        "winning_candidate_mods_with_reference_member_locator": len(winning_reference_members),
        "winning_candidate_mods_with_array_member_locator": len(winning_array_members),
        "errors": dict(errors),
        "ancestor_errors": dict(ancestor_errors),
    }
    if form_matches is not None:
        summary["winning_keymap_candidate_mods_without_form_hint"] = len(
            winning_candidates.get("keymap", set()) - form_matches
        )
        summary["winning_member_locator_mods_without_form_hint"] = len(
            winning_members - form_matches
        )
    if archive_scope is not None:
        summary["archive_scope"] = archive_scope
    warnings = []
    if failed_dirs:
        warnings.append(
            "Papyrus loose script inventory incomplete; action ownership remains unresolved"
        )
    warnings.extend(_archive_warnings(archive_scope))
    if parse_failures or analysis_failures:
        warnings.append(
            f"Papyrus: {parse_failures + analysis_failures} candidate scripts unreadable or unsupported"
        )
    if ancestor_errors:
        warnings.append("Papyrus: some dependency scripts could not be analyzed")
    if jsonutil_errors:
        warnings.append("Papyrus: JsonUtil declaration or call site could not be analyzed")
    if production:
        summary["jsonutil_errors"] = dict(jsonutil_errors)
    return {
        "schema": 1,
        "method": (
            (
                "Provisional typed PEX call-site evidence from captured active Data layers. "
                if production
                else "Provisional typed PEX call-site evidence; enabled mod directories in modlist order "
                "approximate loose-file precedence. "
            )
            + (
                "Overwrite and game Data are included; archive-only names require a complete "
                "declared archive inventory and a unique occurrence. "
                if archive_scope is not None
                else "Overwrite, unmanaged/game files and archives are excluded. "
            )
            + "Action identity and actual save values remain unverified."
        ),
        "summary": summary,
        "sites": sites,
        "candidate_details": candidate_details,
        "jsonutil_sites": jsonutil_sites,
        "warnings": warnings,
    }


@dataclass(frozen=True, slots=True)
class PexInventory:
    """Captured winning scripts and associations shared by selected-save parsers."""

    _winners: dict
    _candidate_files: dict
    _failed_dirs: int
    _candidates: set[str]
    _archive_scope: dict
    discovered_menu_owners: frozenset[str] = frozenset()
    _unresolved_origins: frozenset[str] = frozenset()

    def archive_warnings(self) -> list[str]:
        """Report catalog/discovery issues even with no candidate scripts."""
        return _archive_warnings(self._archive_scope)

    def scan(self) -> dict:
        """Analyze the candidate scripts against the captured metadata universe."""
        return _analyze_inventory(
            self._winners,
            self._candidate_files,
            self._failed_dirs,
            self._candidates,
            archive_scope=self._archive_scope,
            production=True,
            unresolved_origins=self._unresolved_origins,
        )

    def find_object(self, script: str) -> PexObject | None:
        """Return one exact winning PEX declaration, with no fallback to lower copies."""
        if self._failed_dirs or not script:
            return None
        entry = self._winners.get(script.casefold() + ".pex")
        if entry is None:
            return None
        try:
            parsed = _read_script(entry[1])
        except (OSError, PexError):
            return None
        matches = [obj for obj in parsed.objects if obj.name.casefold() == script.casefold()]
        return matches[0] if len(matches) == 1 else None


def build_vfs_inventory(
    vfs: Vfs,
    candidates: set[str],
    *,
    save: Save | None = None,
    exclude_menu_owners: Iterable[str] = (),
) -> PexInventory:
    """Index a captured VFS without organizer access or runtime data.

    Archive lookup errors leave valid loose script evidence available. An
    incomplete loose inventory cannot attest unique ownership.
    """
    candidates = set(candidates)
    sources = _ProviderIndex() if save is not None else None
    winners, candidate_files, failed_dirs = _index_loose_layers(
        vfs.data_layers(), candidates, strict=True, sources=sources
    )
    unresolved_origins = set()
    mixed_origins = set()
    try:
        groups = vfs.archive_copies()
        if any(not group for group in groups):
            raise ValueError("Invalid active BSA copy groups")
        archive_scope = _index_archive_files(
            [group[0] for group in groups],
            candidates,
            winners,
            candidate_files,
            loose_complete=not failed_dirs,
            sources=sources,
            archive_copies=groups,
            unresolved_origins=unresolved_origins,
            mixed_origins=mixed_origins,
        )
    except (OSError, ValueError):
        archive_scope = {"complete": False, "errors": {"active archive inventory unavailable": 1}}
    unresolved_origins.update(mixed_origins)
    discovered = set()
    if save is not None and not failed_dirs:
        try:
            if not sources.complete:
                raise ValueError("MCM discovery association budget exceeded")
            saved_names, hints = _saved_menu_scope(save)
            excluded = set(exclude_menu_owners)
            owners = set()
            failures = 0
            if archive_scope["complete"] and archive_scope["unique_archive_script_winners"]:
                try:
                    owners, failures = _archive_menu_owners(
                        saved_names, winners, candidates, excluded
                    )
                except ValueError:
                    # A separate inheritance budget can still establish exact
                    # parent chains when direct archive probing was incomplete.
                    failures += 1
            try:
                linked, linked_failures = _indirect_menu_owners(
                    hints, winners, sources, candidates | owners, excluded, unresolved_origins
                )
                owners.update(linked)
                failures += linked_failures
            except ValueError:
                failures += 1
            # Add all known associations for newly flagged owners against the
            # original winner catalog. An overlapping loose candidate must
            # not remain uniquely owned simply because its other provider
            # became a candidate during archive discovery.
            additions = defaultdict(set)
            for owner in owners:
                for name in sources.names[owner]:
                    if name in winners:
                        additions[name].add(owner)
            if len(set(candidate_files) | set(additions)) > MAX_CANDIDATE_FILES:
                raise ValueError("Candidate PEX inventory budget exceeded")
            for name, associations in additions.items():
                candidate_files[name].update(associations)
            candidates.update(owners)
            discovered = owners
            if failures:
                archive_scope["menu_discovery_incomplete"] = True
        except (ValueError, struct.error, IndexError):
            archive_scope["menu_discovery_incomplete"] = True
    archive_scope["mixed_origin_conflicts"] = len(mixed_origins.intersection(candidate_files))
    return PexInventory(
        winners,
        candidate_files,
        failed_dirs,
        candidates,
        archive_scope,
        frozenset(discovered),
        frozenset(unresolved_origins),
    )


def scan_vfs_candidates(vfs: Vfs, candidates: set[str]) -> dict:
    """Index and analyze the candidate scripts in one captured VFS."""
    return build_vfs_inventory(vfs, candidates).scan()
