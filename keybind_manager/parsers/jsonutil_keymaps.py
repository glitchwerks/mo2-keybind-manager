"""Typed JsonUtil integer paths used by SkyUI keymaps (diagnostic only)."""

from __future__ import annotations

import json
from collections.abc import Iterable, Mapping
from dataclasses import dataclass

from .pex import Operand, PexObject, PexScript
from .pex_keymaps import (
    MAX_ANALYSIS_STATES,
    MAX_DEF_USE_STATES,
    MAX_HELPER_DEPTH,
    KeymapCandidate,
    _Flow,
    _predecessors,
    _Scripts,
    find_keymap_calls,
)

MAX_JSON_BYTES = 16 * 1024 * 1024
_INTEGER_WRITES = frozenset({"setintvalue", "adjustintvalue", "unsetintvalue"})
_STORE_INVALIDATIONS = frozenset({"clearall", "load", "unload"})
_PATH_WRITES = frozenset(
    {
        "setpathintvalue",
        "setpathfloatvalue",
        "setpathstringvalue",
        "setpathformvalue",
        "setrawpathvalue",
        "setpathintarray",
        "setpathfloatarray",
        "setpathstringarray",
        "setpathformarray",
        "clearpath",
    }
)
_JSON_MUTATORS = _INTEGER_WRITES | _STORE_INVALIDATIONS | _PATH_WRITES


@dataclass(frozen=True, slots=True)
class JsonUtilKeymap:
    script: str
    function: str
    state: str
    offset: int
    label: str | None
    state_token: str | None
    filename: str | None
    member: str | None
    key: str
    default: int


def _native_contract(obj: PexObject | None) -> bool:
    if obj is None or obj.name.casefold() != "jsonutil":
        return False
    matches = [f for f in obj.functions if f.name.casefold() == "getintvalue"]
    if len(matches) != 1:
        return False
    func = matches[0]
    return (
        not func.state
        and func.accessor is None
        and func.flags & 3 == 3
        and func.return_type.casefold() == "int"
        and [p.type.casefold() for p in func.parameters] == ["string", "string", "int"]
        and not func.instructions
    )


def _ident(operand: Operand) -> str | None:
    return (
        operand.value.casefold()
        if operand.kind == "identifier" and isinstance(operand.value, str)
        else None
    )


def _literal(operand: Operand) -> str | None:
    return operand.value if operand.kind == "string" and isinstance(operand.value, str) else None


def _normalized_filename(filename: str | None) -> str | None:
    if filename is None:
        return None
    try:
        return jsonutil_data_path(filename).casefold()
    except ValueError:
        return None


def _reachable_mutations(flow: _Flow) -> list[tuple[str, tuple[Operand, ...]]] | None:
    """Collect known JsonUtil mutations through reachable parsed helper bodies.

    Helper arguments and members remain dynamic targets. Recursion, missing
    parsed accessor/receiver evidence or budget exhaustion leave the proof
    unresolved. Inherited method bodies retain the dynamic receiver class.
    """
    mutations = []
    active = set()
    visited = set()

    def visit(current: _Flow, depth: int) -> bool:
        identity = id(current.function), current.dispatch_receiver.casefold()
        if identity in active:
            return False
        if identity in visited:
            return True
        if (
            depth > MAX_HELPER_DEPTH
            or len(active) + len(visited) >= MAX_DEF_USE_STATES
            or current.graph is None
            or not current.function.instructions
        ):
            return False
        current.budget[0] -= len(current.function.instructions)
        if current.budget[0] < 0:
            return False
        active.add(identity)
        for index in current.graph[1]:
            instruction = current.function.instructions[index]
            if instruction.opcode == "CALLSTATIC" and _ident(instruction.operands[0]) == "jsonutil":
                method = _ident(instruction.operands[1])
                if method in _JSON_MUTATORS:
                    mutations.append((method, instruction.arguments))
                    continue
            if instruction.opcode not in {
                "CALLSTATIC",
                "CALLMETHOD",
                "CALLPARENT",
                "PROPGET",
                "PROPSET",
            }:
                continue
            helpers = current._helper_targets(instruction)
            if helpers is None:
                return False
            for obj, fn, dispatch_receiver in helpers:
                if (id(fn), dispatch_receiver.casefold()) in visited:
                    continue
                if len(fn.instructions) > current.budget[0] or not visit(
                    _Flow(
                        current.scripts,
                        obj,
                        fn,
                        current.budget,
                        dispatch_receiver=dispatch_receiver,
                    ),
                    depth + 1,
                ):
                    return False
        active.remove(identity)
        visited.add(identity)
        return True

    return mutations if visit(flow, 0) else None


def _may_change_value(
    mutations: list[tuple[str, tuple[Operand, ...]]],
    filename: str | None,
    key: str,
    budget: list[int],
) -> bool:
    """Refuse a saved store value if a reachable known mutator may affect it.

    Dynamic file arguments can refer to the same store, even if their member
    names differ. A literal distinct file or typed integer key is sufficient
    to separate a mutation. Path writers also invalidate known parent nodes.
    """
    budget[0] -= len(mutations)
    if budget[0] < 0:
        return True
    path = _normalized_filename(filename)
    lower_key = key.lower()
    for method, args in mutations:
        target = _normalized_filename(_literal(args[0])) if args else None
        if path is not None and target is not None and path != target:
            continue
        if method in _STORE_INVALIDATIONS:
            return True
        member = _literal(args[1]) if len(args) > 1 else None
        if member is None or not member.isascii():
            return True
        if method in _INTEGER_WRITES and member.lower() == lower_key:
            return True
        if method in _PATH_WRITES and member.casefold() in (
            "",
            ".",
            ".int",
            f".int.{lower_key}",
        ):
            return True
    return False


def find_jsonutil_keymaps(
    script: PexScript,
    jsonutil: PexObject | None,
    *,
    ancestors: Mapping[str, PexObject] | None = None,
    keymaps: Iterable[KeymapCandidate] | None = None,
) -> tuple[JsonUtilKeymap, ...]:
    """Prove direct native GetIntValue results consumed by typed MCM calls.

    The preceding call must be the only reachable predecessor. A file operand
    is accepted only as a literal or a direct, unmodified String member;
    the caller must recover that member from the selected save independently.
    A reachable known mutation, including one in a parsed helper, must be
    disjoint from the candidate store/key.
    """
    if not _native_contract(jsonutil):
        return ()
    if keymaps is None:
        keymaps = find_keymap_calls(script, ancestors=ancestors)
    candidates = {
        (c.script, c.function, c.state, c.offset): c for c in keymaps if c.kind == "keymap"
    }
    results = []
    scripts = None
    budget = [MAX_ANALYSIS_STATES]
    for obj in script.objects:
        for func in obj.functions:
            graph = _predecessors(func)
            if graph is None:
                continue
            predecessors, reachable = graph
            names = [item.name.casefold() for item in (*func.parameters, *func.locals)]
            flow = None
            mutations = None
            for index, instruction in enumerate(func.instructions):
                site = candidates.get((obj.name, func.name, func.state, instruction.offset))
                if (
                    site is None
                    or index == 0
                    or [p for p in predecessors[index] if p in reachable] != [index - 1]
                ):
                    continue
                call = func.instructions[index - 1]
                key_index = 2 if site.method.casefold() == "addkeymapoptionst" else 1
                result = _ident(call.operands[2]) if call.opcode == "CALLSTATIC" else None
                if (
                    result is None
                    or _ident(call.operands[0]) != "jsonutil"
                    or _ident(call.operands[1]) != "getintvalue"
                    or len(call.arguments) != 3
                    or result != _ident(site.arguments[key_index])
                    or names.count(result) != 1
                    or not any(
                        n.name.casefold() == result and n.type.casefold() == "int"
                        for n in func.locals
                    )
                ):
                    continue
                file_arg, key, default = call.arguments
                if (
                    key.kind != "string"
                    or not isinstance(key.value, str)
                    or not key.value
                    or not key.value.isascii()
                ):
                    continue
                if default.kind != "int" or type(default.value) is not int:
                    continue
                filename = _literal(file_arg)
                if flow is None:
                    if scripts is None:
                        scripts = _Scripts(script, ancestors)
                    flow = _Flow(scripts, obj, func, budget)
                    mutations = _reachable_mutations(flow)
                if mutations is None or _may_change_value(mutations, filename, key.value, budget):
                    continue
                member = None
                if filename is None:
                    identifier = _ident(file_arg)
                    fields = [f for f in obj.fields if f.name.casefold() == identifier]
                    if (
                        identifier in names
                        or len(fields) != 1
                        or fields[0].type.casefold() != "string"
                    ):
                        continue
                    # Reuse the typed saved-member stability check, including
                    # exact reachable auto-property setters. Keep the current
                    # JSON locator contract restricted to fields declared by
                    # this script; inherited fields require a richer locator.
                    value = flow.resolve(file_arg, index - 1, "string")
                    if (
                        value.kind != "member"
                        or value.declaring_script != obj.name
                        or value.member != fields[0].name
                    ):
                        continue
                    member = fields[0].name
                results.append(
                    JsonUtilKeymap(
                        obj.name,
                        func.name,
                        func.state,
                        site.offset,
                        site.label,
                        site.state_token,
                        filename,
                        member,
                        key.value,
                        default.value,
                    )
                )
    return tuple(results)


def jsonutil_data_path(filename: str) -> str:
    """Resolve the documented StorageUtilData prefix, confined to virtual Data."""
    if not filename or len(filename) > 512 or any(ord(c) < 32 or c in ':*?"<>|' for c in filename):
        raise ValueError("Invalid JsonUtil filename")
    name = filename.replace("\\", "/")
    if name.startswith("/"):
        raise ValueError("Absolute JsonUtil filename")
    if ".json" not in name:
        name += ".json"
    if not name.endswith(".json"):
        raise ValueError("Unsupported JsonUtil filename suffix")
    path = ["SKSE", "Plugins", "StorageUtilData"]
    for part in name.split("/"):
        if part == "..":
            if not path:
                raise ValueError("JsonUtil filename leaves Data")
            path.pop()
        elif part == ".":
            continue
        elif not part or part.endswith((".", " ")):
            raise ValueError("Invalid JsonUtil path component")
        else:
            path.append(part)
    if not path or not path[-1].endswith(".json"):
        raise ValueError("Invalid JsonUtil path")
    return "/".join(path)


def _unique(pairs: list[tuple[str, object]]) -> dict:
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("Duplicate JsonUtil JSON key")
        result[key] = value
    return result


def read_jsonutil_integers(data: bytes, keys: Iterable[str]) -> dict[str, int | None]:
    """Return explicit signed integers at requested lowercased JsonUtil keys.

    Missing entries, coerced values and defaults stay unresolved evidence.
    """
    requested = set(keys)
    if len(data) > MAX_JSON_BYTES or any(not key or not key.isascii() for key in requested):
        raise ValueError("Invalid JsonUtil input")
    root = json.loads(data.decode("utf-8-sig"), object_pairs_hook=_unique)
    values = root.get("int") if isinstance(root, dict) else None
    results = {}
    for key in requested:
        value = values.get(key.lower()) if isinstance(values, dict) else None
        results[key] = value if type(value) is int and -(2**31) <= value < 2**31 else None
    return results


def read_jsonutil_integer(data: bytes, key: str) -> int | None:
    """Return one explicit signed integer from the JsonUtil document."""
    return read_jsonutil_integers(data, (key,))[key]
