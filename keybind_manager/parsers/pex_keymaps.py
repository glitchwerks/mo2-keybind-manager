"""Conservative typed call-site analysis for Skyrim PEX diagnostics.

Declarations and subscriptions are evidence. Even a resolved member locator
does not establish a current saved value or a unique binding identity.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass

from .pex import (
    Instruction,
    Operand,
    PexError,
    PexField,
    PexFunction,
    PexObject,
    PexProperty,
    PexScript,
)

MAX_DEF_USE_STATES = 4096
MAX_CANDIDATES = 4096
MAX_ANALYSIS_STATES = 200_000
MAX_METADATA_WORK = 200_000

# Native form hierarchy needed when the loose scripts for the base classes
# are in the game archive. Other custom ancestors require parsed PEX evidence.
_NATIVE_PARENTS = {
    "actor": "ObjectReference",
    "objectreference": "Form",
    "quest": "Form",
    "referencealias": "Alias",
    "locationalias": "Alias",
}

_KEYMAP_METHODS = {
    "addkeymapoption": (2, 3),
    "addkeymapoptionst": (3, 4),
    "setkeymapoptionvalue": (2, 3),
    "setkeymapoptionvaluest": (1, 3),
}
_REGISTRATION_METHODS = {
    "registerforkey": (1, 1),
    "unregisterforkey": (1, 1),
    "unregisterforallkeys": (0, 0),
    "registerforcontrol": (1, 1),
    "unregisterforcontrol": (1, 1),
    "unregisterforallcontrols": (0, 0),
}
_INPUT_METHODS = {
    "iskeypressed": (1, 1),
    "getnthkeypressed": (1, 1),
    "getnumkeyspressed": (0, 0),
    "getmappedkey": (1, 2),
}


@dataclass(frozen=True, slots=True)
class KeyExpression:
    kind: str
    type: str | None = None
    value: int | str | None = None
    declaring_script: str | None = None
    member: str | None = None
    reason: str | None = None
    receiver_script: str | None = None
    receiver_declaring_script: str | None = None
    receiver_member: str | None = None
    array_index: int | None = None


@dataclass(frozen=True, slots=True)
class KeymapCandidate:
    script: str
    function: str
    state: str
    offset: int
    kind: str
    callee_class: str
    method: str
    label: str | None
    state_token: str | None
    key_expression: KeyExpression
    arguments: tuple[Operand, ...]


def _unknown(reason: str) -> KeyExpression:
    return KeyExpression("unknown", reason=reason)


def _identifier(operand: Operand) -> str | None:
    if operand.kind == "identifier" and isinstance(operand.value, str):
        return operand.value
    return None


class _Scripts:
    def __init__(self, script: PexScript, ancestors: Mapping[str, PexObject] | None) -> None:
        self.remaining = MAX_METADATA_WORK
        self.charge(len(ancestors or {}) + len(script.objects))
        self.objects = dict((name.casefold(), obj) for name, obj in (ancestors or {}).items())
        seen = set()
        for obj in script.objects:
            name = obj.name.casefold()
            if name in seen:
                raise PexError("ambiguous PEX object name")
            self.objects[name] = obj
            seen.add(name)
        self.fields: dict[str, dict[str, list[PexField]]] = {}
        self.properties: dict[str, dict[str, list[PexProperty]]] = {}
        self.methods: dict[str, set[str]] = {}
        self.field_results: dict[tuple[str, str], tuple[PexObject, PexField] | None] = {}
        self.property_results: dict[tuple[str, str], tuple[PexObject, PexField] | None] = {}
        self.method_results: dict[tuple[str, str, frozenset[str]], str | None] = {}
        for key, obj in self.objects.items():
            self.charge(1 + len(obj.fields) + len(obj.properties) + len(obj.functions))
            fields: dict[str, list[PexField]] = {}
            properties: dict[str, list[PexProperty]] = {}
            for field in obj.fields:
                fields.setdefault(field.name.casefold(), []).append(field)
            for prop in obj.properties:
                properties.setdefault(prop.name.casefold(), []).append(prop)
            self.fields[key] = fields
            self.properties[key] = properties
            self.methods[key] = {fn.name.casefold() for fn in obj.functions if fn.accessor is None}

    def charge(self, count: int = 1) -> None:
        self.remaining -= count
        if self.remaining < 0:
            raise PexError("PEX metadata budget exceeded")

    def hierarchy(self, name: str):
        visited = set()
        while name and name.casefold() not in visited:
            self.charge()
            key = name.casefold()
            visited.add(key)
            obj = self.objects.get(key)
            yield name, obj
            name = obj.parent if obj else _NATIVE_PARENTS.get(key, "")

    def field(self, obj: PexObject, name: str):
        self.charge()
        key = (obj.name.casefold(), name.casefold())
        if key not in self.field_results:
            result = None
            for _, candidate in self.hierarchy(obj.name):
                if candidate is None:
                    continue
                matches = self.fields[candidate.name.casefold()].get(key[1], [])
                if matches:
                    if len(matches) == 1:
                        result = (candidate, matches[0])
                    break
            self.field_results[key] = result
        return self.field_results[key]

    def property_member(self, obj: PexObject, name: str):
        self.charge()
        key = (obj.name.casefold(), name.casefold())
        if key not in self.property_results:
            result = None
            for _, candidate in self.hierarchy(obj.name):
                if candidate is None:
                    continue
                declaring = candidate.name.casefold()
                props = self.properties[declaring].get(key[1], [])
                if props:
                    if len(props) == 1 and props[0].flags & 1 and props[0].auto_member:
                        matches = self.fields[declaring].get(props[0].auto_member.casefold(), [])
                        if (
                            len(matches) == 1
                            and matches[0].type.casefold() == props[0].type.casefold()
                        ):
                            result = (candidate, matches[0])
                    break
            self.property_results[key] = result
        return self.property_results[key]

    def method_owner(self, receiver: str, method: str, targets: frozenset[str]) -> str | None:
        self.charge()
        key = (receiver.casefold(), method, targets)
        if key not in self.method_results:
            result = None
            for name, obj in self.hierarchy(receiver):
                if name.casefold() in targets:
                    result = _BASE_NAMES[name.casefold()]
                    break
                # An override, including a named state override, makes the base
                # semantics uncertain. A CALLPARENT starts at the parent instead.
                if obj and method in self.methods[obj.name.casefold()]:
                    break
            self.method_results[key] = result
        return self.method_results[key]


_BASE_NAMES = {
    "ski_configbase": "SKI_ConfigBase",
    "form": "Form",
    "alias": "Alias",
    "activemagiceffect": "ActiveMagicEffect",
}
_SKYUI_BASE = frozenset({"ski_configbase"})
_REGISTRATION_BASES = frozenset({"form", "alias", "activemagiceffect"})


def _receiver_type(
    scripts: _Scripts, obj: PexObject, local_types: dict[str, list[str]], operand: Operand
) -> str | None:
    name = _identifier(operand)
    if name is None:
        return None
    if name.casefold() == "self":
        return obj.name
    locals_ = local_types.get(name.casefold(), [])
    if locals_:
        return locals_[0] if len(locals_) == 1 else None
    field = scripts.field(obj, name)
    return field[1].type if field else None


def _target(
    scripts: _Scripts, obj: PexObject, local_types: dict[str, list[str]], instruction: Instruction
) -> tuple[str, str] | None:
    opcode = instruction.opcode
    args = instruction.operands
    if opcode == "CALLSTATIC":
        name = _identifier(args[1])
        target = _identifier(args[0])
        if name is not None and target and target.casefold() == "input":
            limit = _INPUT_METHODS.get(name.casefold())
            if limit is not None and limit[0] <= len(instruction.arguments) <= limit[1]:
                return "Input", name
        return None
    if opcode not in {"CALLMETHOD", "CALLPARENT"}:
        return None
    name = _identifier(args[0])
    if name is None:
        return None
    method = name.casefold()
    if method in _KEYMAP_METHODS:
        bases = _SKYUI_BASE
        limits = _KEYMAP_METHODS[method]
    elif method in _REGISTRATION_METHODS:
        bases = _REGISTRATION_BASES
        limits = _REGISTRATION_METHODS[method]
    else:
        return None
    if not limits[0] <= len(instruction.arguments) <= limits[1]:
        return None
    receiver = (
        obj.parent if opcode == "CALLPARENT" else _receiver_type(scripts, obj, local_types, args[1])
    )
    if receiver:
        owner = scripts.method_owner(receiver, method, bases)
        if owner:
            return owner, name
    return None


def _predecessors(func: PexFunction) -> tuple[list[list[int]], set[int]] | None:
    """Build reachable control flow using Skyrim's instruction-relative jumps."""
    count = len(func.instructions)
    predecessors = [[] for _ in range(count)]
    successors = [[] for _ in range(count)]
    for index, instruction in enumerate(func.instructions):
        if instruction.opcode in {"JMP", "JMPT", "JMPF"}:
            delta = instruction.operands[-1]
            if delta.kind != "int" or type(delta.value) is not int:
                return None
            target = index + delta.value
            if not 0 <= target <= count:
                return None
            if target < count:
                successors[index].append(target)
        if instruction.opcode not in {"JMP", "RETURN"} and index + 1 < count:
            successors[index].append(index + 1)
        for target in successors[index]:
            predecessors[target].append(index)
    reachable = set()
    pending = [0] if count else []
    while pending:
        index = pending.pop()
        if index not in reachable:
            reachable.add(index)
            pending.extend(successors[index])
    return predecessors, reachable


def _writes(instruction: Instruction, name: str) -> bool:
    """Conservative clobber check for local scalar definitions."""
    opcode = instruction.opcode
    if opcode in {"NOP", "JMP", "JMPT", "JMPF", "RETURN"}:
        return False
    if opcode in {"CALLMETHOD", "CALLSTATIC", "PROPGET"}:
        operands = instruction.operands[2:3]
    elif opcode == "CALLPARENT":
        operands = instruction.operands[1:2]
    elif opcode == "ASSIGN":
        operands = instruction.operands[:1]
    else:
        # Unknown expression/storage write semantics cannot establish a
        # preceding local value. Treat referenced locals as clobbered.
        operands = instruction.operands
    return any((_identifier(operand) or "").casefold() == name for operand in operands)


class _Flow:
    def __init__(
        self, scripts: _Scripts, obj: PexObject, function: PexFunction, budget: list[int]
    ) -> None:
        self.scripts = scripts
        self.obj = obj
        self.function = function
        self.graph = _predecessors(function)
        self.budget = budget
        self.local_types: dict[str, list[str]] = {}
        scripts.charge(1 + len(function.parameters) + len(function.locals))
        for item in (*function.parameters, *function.locals):
            self.local_types.setdefault(item.name.casefold(), []).append(item.type)
        self.resolved: dict[tuple[Operand | None, int, str], KeyExpression] = {}

    def _member(self, field, kind: str) -> KeyExpression:
        if field and field[1].type.casefold() == kind:
            obj, member = field
            return KeyExpression("member", kind, declaring_script=obj.name, member=member.name)
        return _unknown("missing or nonmatching typed member")

    def _property_value(
        self, instruction: Instruction, before: int, kind: str, allow_reference: bool
    ) -> KeyExpression:
        name = _identifier(instruction.operands[0])
        receiver = instruction.operands[1]
        if name is None:
            return _unknown("missing property identity")
        if (_identifier(receiver) or "").casefold() == "self":
            return self._member(self.scripts.property_member(self.obj, name), kind)
        if not allow_reference:
            return _unknown("nested reference property is unsupported")
        receiver_type = _receiver_type(self.scripts, self.obj, self.local_types, receiver)
        target = self.scripts.objects.get(receiver_type.casefold()) if receiver_type else None
        if target is None:
            return _unknown("unverified property receiver class")
        target_value = self._member(self.scripts.property_member(target, name), kind)
        if target_value.kind != "member":
            return target_value
        source = self._resolve(receiver, before, target.name.casefold(), allow_reference=False)
        if source.kind != "member":
            return _unknown("property receiver has no unique typed member locator")
        return KeyExpression(
            "reference_member",
            kind,
            declaring_script=target_value.declaring_script,
            member=target_value.member,
            receiver_script=target.name,
            receiver_declaring_script=source.declaring_script,
            receiver_member=source.member,
        )

    def _array_value(self, instruction: Instruction, before: int, kind: str) -> KeyExpression:
        source = self._resolve(instruction.operands[1], before, "int[]", allow_reference=False)
        index = self._resolve(instruction.operands[2], before, "int", allow_reference=False)
        if (
            kind == "int"
            and source.kind == "member"
            and index.kind == "literal"
            and type(index.value) is int
            and index.value >= 0
        ):
            return KeyExpression(
                "array_member",
                kind,
                declaring_script=source.declaring_script,
                member=source.member,
                array_index=index.value,
            )
        return _unknown("array has no unique typed member or literal element index")

    def resolve(self, operand: Operand | None, before: int, kind: str) -> KeyExpression:
        """Walk reaching local assignments with a strict aggregate and per-query budget."""
        key = (operand, before, kind)
        if key in self.resolved:
            return self.resolved[key]
        result = self._resolve(operand, before, kind)
        if len(self.resolved) < MAX_DEF_USE_STATES:
            self.resolved[key] = result
        return result

    def _resolve(
        self, operand: Operand | None, before: int, kind: str, *, allow_reference: bool = True
    ) -> KeyExpression:
        if operand is None:
            return _unknown("no corresponding source operand")
        if self.graph is None:
            return _unknown("unsupported control-flow targets")
        predecessors, reachable = self.graph
        if before not in reachable:
            return _unknown("unreachable call")
        pending = [(before, operand)]
        visited = set()
        results = set()
        while pending:
            point, value = pending.pop()
            state = (point, value)
            if state in visited:
                continue
            if len(visited) >= MAX_DEF_USE_STATES or self.budget[0] <= 0:
                return _unknown("def-use budget exceeded")
            visited.add(state)
            self.budget[0] -= 1
            if value.kind == kind and (
                (kind == "int" and type(value.value) is int)
                or (kind == "string" and isinstance(value.value, str))
            ):
                results.add(KeyExpression("literal", kind, value.value))
                continue
            identifier = _identifier(value)
            if identifier is None:
                return _unknown("operand type is not established")
            name = identifier.casefold()
            local_types = self.local_types.get(name, [])
            if not local_types:
                results.add(self._member(self.scripts.field(self.obj, name), kind))
                continue
            if len(local_types) != 1 or local_types[0].casefold() != kind:
                return _unknown("local operand type does not match the call")
            if point == 0:
                return _unknown("local has a parameter or unassigned entry path")
            for predecessor in predecessors[point]:
                self.budget[0] -= 1
                if self.budget[0] < 0 or len(pending) >= MAX_DEF_USE_STATES:
                    return _unknown("def-use budget exceeded")
                if predecessor not in reachable:
                    continue
                instruction = self.function.instructions[predecessor]
                if not _writes(instruction, name):
                    pending.append((predecessor, value))
                elif instruction.opcode == "ASSIGN":
                    pending.append((predecessor, instruction.operands[1]))
                elif instruction.opcode == "PROPGET":
                    results.add(
                        self._property_value(instruction, predecessor, kind, allow_reference)
                    )
                elif instruction.opcode == "ARRAY_GETELEMENT" and allow_reference:
                    results.add(self._array_value(instruction, predecessor, kind))
                else:
                    return _unknown("local value depends on an unsupported instruction")
        if len(results) == 1:
            return results.pop()
        return _unknown("ambiguous or missing reaching value")


def _literal_text(expression: KeyExpression) -> str | None:
    if expression.kind == "literal" and isinstance(expression.value, str):
        return expression.value
    return None


def _argument(arguments: tuple[Operand, ...], index: int) -> Operand | None:
    return arguments[index] if index < len(arguments) else None


def _candidate(
    obj: PexObject,
    function: PexFunction,
    flow: _Flow,
    index: int,
    instruction: Instruction,
    target: tuple[str, str],
) -> KeymapCandidate:
    callee_class, method = target
    name = method.casefold()
    args = instruction.arguments
    label = None
    token = None
    value = None
    value_type = "int"
    if name == "addkeymapoption":
        kind = "keymap"
        label = _literal_text(flow.resolve(_argument(args, 0), index, "string"))
        value = _argument(args, 1)
    elif name == "addkeymapoptionst":
        kind = "keymap"
        token = _literal_text(flow.resolve(_argument(args, 0), index, "string"))
        label = _literal_text(flow.resolve(_argument(args, 1), index, "string"))
        value = _argument(args, 2)
    elif name == "setkeymapoptionvalue":
        kind = "keymap_update"
        value = _argument(args, 1)
    elif name == "setkeymapoptionvaluest":
        kind = "keymap_update"
        value = _argument(args, 0)
        token = _literal_text(flow.resolve(_argument(args, 2), index, "string"))
    elif name in _REGISTRATION_METHODS:
        kind = "registration"
        if name not in {"unregisterforallkeys", "unregisterforallcontrols"}:
            value = _argument(args, 0)
        if name.endswith("control"):
            value_type = "string"
    else:
        kind = "poll"
        if name in {"iskeypressed", "getmappedkey"}:
            value = _argument(args, 0)
        if name == "getmappedkey":
            value_type = "string"
    return KeymapCandidate(
        obj.name,
        function.name,
        function.state,
        instruction.offset,
        kind,
        callee_class,
        method,
        label,
        token,
        flow.resolve(value, index, value_type),
        args,
    )


def find_keymap_calls(
    script: PexScript, *, ancestors: Mapping[str, PexObject] | None = None
) -> tuple[KeymapCandidate, ...]:
    """Find supported typed calls with known receivers and conservative value expressions.

    Custom base classes can be supplied from verified winning loose PEX files.
    An unverified or shadowed callee is not classified as a framework call.
    """
    scripts = _Scripts(script, ancestors)
    budget = [MAX_ANALYSIS_STATES]
    candidates = []
    for obj in script.objects:
        for function in obj.functions:
            flow = _Flow(scripts, obj, function, budget)
            if flow.graph is None:
                raise PexError("invalid PEX control-flow targets")
            for index, instruction in enumerate(function.instructions):
                if index not in flow.graph[1]:
                    continue
                target = _target(scripts, obj, flow.local_types, instruction)
                if target:
                    if len(candidates) == MAX_CANDIDATES:
                        raise PexError("PEX candidate budget exceeded")
                    candidates.append(_candidate(obj, function, flow, index, instruction, target))
    return tuple(candidates)
