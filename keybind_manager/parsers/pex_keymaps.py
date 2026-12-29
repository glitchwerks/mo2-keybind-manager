"""Conservative typed call-site analysis for Skyrim PEX diagnostics.

Declarations and subscriptions are evidence. Even a resolved member locator
does not establish a current saved value or a unique binding identity.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, replace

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
MAX_GETTER_INSTRUCTIONS = 16
MAX_HELPER_DEPTH = 16

_SCALAR_RESULT_OPCODES = frozenset(
    {
        "IADD",
        "FADD",
        "ISUB",
        "FSUB",
        "IMUL",
        "FMUL",
        "IDIV",
        "FDIV",
        "IMOD",
        "NOT",
        "INEG",
        "FNEG",
        "ASSIGN",
        "CAST",
        "CMP_EQ",
        "CMP_LT",
        "CMP_LTE",
        "CMP_GT",
        "CMP_GTE",
        "STRCAT",
        "ARRAY_CREATE",
        "ARRAY_LENGTH",
        "ARRAY_GETELEMENT",
    }
)
_GETTER_OPCODES = frozenset({"NOP", "ASSIGN", "CAST", "PROPGET", "CALLMETHOD", "RETURN"})
_CALL_OPCODES = frozenset({"CALLMETHOD", "CALLSTATIC", "CALLPARENT"})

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
        self.getter_results: dict[tuple[str, str], tuple[PexObject, PexFunction] | None] = {}
        self.method_results: dict[tuple[str, str, frozenset[str]], str | None] = {}
        self.instance_results: dict[tuple[str, str], bool] = {}
        self.helper_results: dict[
            tuple[str, str, bool], tuple[tuple[PexObject, PexFunction], ...]
        ] = {}
        self.accessor_results: dict[
            tuple[str, str, str], tuple[tuple[PexObject, PexFunction], ...] | None
        ] = {}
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

    def may_share_instance(self, receiver: str, declaring: str) -> bool:
        """Possible shared script instance under Papyrus single inheritance."""
        self.charge()
        key = receiver.casefold(), declaring.casefold()
        if key not in self.instance_results:
            left = tuple(self.hierarchy(receiver))
            right = tuple(self.hierarchy(declaring))
            left_names = {name.casefold() for name, _ in left}
            right_names = {name.casefold() for name, _ in right}
            if key[0] in right_names or key[1] in left_names:
                result = True
            elif left_names & right_names:
                # Both classes descend from a common ancestor along distinct paths.
                result = False
            else:
                # Without a common ancestor, separation requires both known roots.
                roots = {"form", "alias", "activemagiceffect"}
                complete = [
                    (obj is not None and not obj.parent) or name.casefold() in roots
                    for name, obj in (left[-1], right[-1])
                ]
                result = not all(complete)
            self.instance_results[key] = result
        return self.instance_results[key]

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

    def property_getter(self, obj: PexObject, name: str):
        """Find the exact readable custom accessor in its declaring class."""
        self.charge()
        key = (obj.name.casefold(), name.casefold())
        if key not in self.getter_results:
            result = None
            for _, candidate in self.hierarchy(obj.name):
                if candidate is None:
                    continue
                props = self.properties[candidate.name.casefold()].get(key[1], [])
                if not props:
                    continue
                if len(props) == 1 and props[0].flags & 1 and not props[0].auto_member:
                    self.charge(len(candidate.functions))
                    getters = [
                        fn
                        for fn in candidate.functions
                        if fn.accessor == "get" and fn.name.casefold() == key[1]
                    ]
                    if (
                        len(getters) == 1
                        and getters[0].return_type.casefold() == props[0].type.casefold()
                    ):
                        result = (candidate, getters[0])
                break
            self.getter_results[key] = result
        return self.getter_results[key]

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

    def helper_bodies(self, receiver: str, method: str, static: bool):
        """Parsed script methods that may execute, without emulating framework/native APIs."""
        self.charge()
        key = receiver.casefold(), method, static
        if key not in self.helper_results:
            bodies = []
            states = set()
            for name, obj in self.hierarchy(receiver):
                if name.casefold() in _FRAMEWORK_BASES:
                    break
                if obj is None or method not in self.methods[obj.name.casefold()]:
                    continue
                self.charge(len(obj.functions))
                matches = [
                    fn
                    for fn in obj.functions
                    if fn.accessor is None
                    and fn.name.casefold() == method
                    and bool(fn.flags & 1) == static
                ]
                bodies.extend(
                    (obj, fn)
                    for fn in matches
                    if fn.state.casefold() not in states and not fn.flags & 2
                )
                # A derived default only shadows the parent default; a named
                # ancestor state can still supply the implementation.
                states.update(fn.state.casefold() for fn in matches)
                if static and matches:
                    break
            self.helper_results[key] = tuple(bodies)
        return self.helper_results[key]

    def accessor_bodies(
        self, receiver: str, name: str, accessor: str
    ) -> tuple[tuple[PexObject, PexFunction], ...] | None:
        """Known custom accessor bodies; None denotes an unresolved parsed declaration."""
        self.charge()
        key = receiver.casefold(), name, accessor
        if key not in self.accessor_results:
            result = ()
            for kind, obj in self.hierarchy(receiver):
                if kind.casefold() in _FRAMEWORK_BASES:
                    break
                if obj is None:
                    continue
                props = self.properties[obj.name.casefold()].get(name, [])
                if not props:
                    continue
                result = None
                flag = 1 if accessor == "get" else 2
                if len(props) == 1 and props[0].flags & flag:
                    prop = props[0]
                    if prop.auto_member:
                        if self.property_member(obj, name) is not None:
                            result = ()
                    else:
                        self.charge(len(obj.functions))
                        matches = [
                            fn
                            for fn in obj.functions
                            if fn.accessor == accessor and fn.name.casefold() == name
                        ]
                        if len(matches) == 1 and not matches[0].flags & 3:
                            result = ((obj, matches[0]),)
                break
            self.accessor_results[key] = result
        return self.accessor_results[key]


_BASE_NAMES = {
    "ski_configbase": "SKI_ConfigBase",
    "form": "Form",
    "alias": "Alias",
    "activemagiceffect": "ActiveMagicEffect",
}
_SKYUI_BASE = frozenset({"ski_configbase"})
_REGISTRATION_BASES = frozenset({"form", "alias", "activemagiceffect"})
_FRAMEWORK_BASES = (
    frozenset(_BASE_NAMES) | frozenset(_NATIVE_PARENTS) | {"ski_questbase", "globalvariable"}
)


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
    if opcode in {"NOP", "JMP", "JMPT", "JMPF", "RETURN", "PROPSET"}:
        return False
    if opcode in {"CALLMETHOD", "CALLSTATIC", "PROPGET"}:
        operands = instruction.operands[2:3]
    elif opcode in {"CALLPARENT", "ARRAY_FINDELEMENT", "ARRAY_RFINDELEMENT"}:
        operands = instruction.operands[1:2]
    elif opcode in _SCALAR_RESULT_OPCODES or opcode == "ARRAY_SETELEMENT":
        operands = instruction.operands[:1]
    else:
        # Unknown expression/storage write semantics cannot establish a
        # preceding local value. Treat referenced locals as clobbered.
        operands = instruction.operands
    return any((_identifier(operand) or "").casefold() == name for operand in operands)


class _Flow:
    def __init__(
        self,
        scripts: _Scripts,
        obj: PexObject,
        function: PexFunction,
        budget: list[int],
        *,
        allow_getters: bool = True,
        callee_effects: dict[tuple[int, str, tuple[str, str] | None], bool | None] | None = None,
        helper_depth: int = 0,
        dispatch_receiver: str | None = None,
    ) -> None:
        self.scripts = scripts
        self.obj = obj
        self.dispatch_receiver = dispatch_receiver or obj.name
        self.function = function
        self.graph = _predecessors(function)
        self.budget = budget
        self.allow_getters = allow_getters
        self.local_types: dict[str, list[str]] = {}
        scripts.charge(1 + len(function.parameters) + len(function.locals))
        for item in (*function.parameters, *function.locals):
            self.local_types.setdefault(item.name.casefold(), []).append(item.type)
        self.parameter_names = frozenset(item.name.casefold() for item in function.parameters)
        self.resolved: dict[tuple[Operand | None, int, str], KeyExpression] = {}
        self.member_writes: dict[tuple[str, str], bool] = {}
        self.global_mutation: bool | None = None
        self.callee_effects = {} if callee_effects is None else callee_effects
        self.helper_depth = helper_depth

    def _member(self, field, kind: str) -> KeyExpression:
        if field and field[1].type.casefold() == kind:
            obj, member = field
            return KeyExpression("member", kind, declaring_script=obj.name, member=member.name)
        return _unknown("missing or nonmatching typed member")

    def _may_alias_array_member(self, operand: Operand, before: int) -> bool:
        """Check whether a reachable operation can mutate this saved array.

        Follow explicit local reference copies on every reaching path. An
        element store mutates the array without rebinding its local alias.
        Fields, properties, incoming parameters and call-produced arrays can
        share the saved array despite having different names. Only a reaching
        local definition proving separate identity can rule out that alias.
        """
        predecessors, reachable = self.graph
        pending = [(before, operand)]
        visited = set()
        while pending:
            point, value = pending.pop()
            state = point, value
            if state in visited:
                continue
            if len(visited) >= MAX_DEF_USE_STATES or self.budget[0] <= 0:
                return True  # Incomplete analysis cannot establish a stable saved value.
            visited.add(state)
            self.budget[0] -= 1
            name = (_identifier(value) or "").casefold()
            if not name:
                continue
            local_types = self.local_types.get(name, [])
            if not local_types:
                field = self.scripts.field(self.obj, name)
                if field and field[1].type.casefold() == "int[]":
                    return True
                continue
            if len(local_types) != 1:
                if any(type_.casefold() == "int[]" for type_ in local_types):
                    return True
                continue
            if local_types[0].casefold() != "int[]":
                continue
            if point == 0 and name in self.parameter_names:
                return True
            for predecessor in predecessors[point]:
                self.budget[0] -= 1
                if self.budget[0] < 0 or len(pending) >= MAX_DEF_USE_STATES:
                    return True
                if predecessor not in reachable:
                    continue
                instruction = self.function.instructions[predecessor]
                if instruction.opcode == "ARRAY_SETELEMENT" or not _writes(instruction, name):
                    pending.append((predecessor, value))
                elif instruction.opcode in {"ASSIGN", "CAST"}:
                    source = instruction.operands[1]
                    if instruction.opcode == "CAST":
                        type_ = _receiver_type(self.scripts, self.obj, self.local_types, source)
                        if not type_ or type_.casefold() != "int[]":
                            continue
                    pending.append((predecessor, source))
                elif instruction.opcode in _CALL_OPCODES or instruction.opcode == "PROPGET":
                    # An Int[] returned by a call or property may reference
                    # the saved member, regardless of its declaring field.
                    return True
        return False

    def _helper_receiver(self, instruction: Instruction) -> str | None:
        """Receiver class for a parsed helper or property accessor."""
        if instruction.opcode == "CALLSTATIC":
            return _identifier(instruction.operands[0])
        if instruction.opcode == "CALLPARENT":
            return self.obj.parent
        if (_identifier(instruction.operands[1]) or "").casefold() == "self":
            return self.dispatch_receiver
        return _receiver_type(self.scripts, self.obj, self.local_types, instruction.operands[1])

    def _helper_targets(
        self, instruction: Instruction, declaring: str | None = None
    ) -> tuple[tuple[PexObject, PexFunction, str], ...] | None:
        """Parsed helper bodies with dispatch receivers; None means unresolved evidence."""
        opcode = instruction.opcode
        if opcode not in _CALL_OPCODES and opcode not in {"PROPGET", "PROPSET"}:
            return ()
        receiver = self._helper_receiver(instruction)
        method = _identifier(instruction.operands[1 if opcode == "CALLSTATIC" else 0])
        if not receiver or not method:
            return None
        receivers = [receiver]
        if (
            opcode in {"CALLMETHOD", "PROPGET", "PROPSET"}
            and (_identifier(instruction.operands[1]) or "").casefold() != "self"
        ):
            # A base-typed receiver may dispatch to a known derived override.
            for candidate in (self.dispatch_receiver, declaring or self.dispatch_receiver):
                if candidate.casefold() not in {item.casefold() for item in receivers} and any(
                    name.casefold() == receiver.casefold()
                    for name, _ in self.scripts.hierarchy(candidate)
                ):
                    receivers.append(candidate)
        targets = []
        for receiver_type in receivers:
            if opcode in {"PROPGET", "PROPSET"}:
                found = self.scripts.accessor_bodies(
                    receiver_type, method.casefold(), "get" if opcode == "PROPGET" else "set"
                )
            else:
                found = self.scripts.helper_bodies(
                    receiver_type, method.casefold(), opcode == "CALLSTATIC"
                )
            if found is None:
                return None
            dispatch = self.dispatch_receiver if opcode == "CALLPARENT" else receiver_type
            targets.extend((obj, fn, dispatch) for obj, fn in found)
        return tuple(targets)

    def _call_may_mutate(self, instruction: Instruction, key: tuple[str, str] | None) -> bool:
        """Follow parsed callable bodies that could affect the saved locator."""
        # A helper on a disjoint class can still write through its own stored
        # references. Check the parsed body for effects on the actual locator.
        targets = self._helper_targets(instruction, key[0] if key is not None else None)
        if targets is None:
            return True
        for obj, fn, dispatch_receiver in targets:
            cache_key = id(fn), dispatch_receiver.casefold(), key
            if cache_key in self.callee_effects:
                if self.callee_effects[cache_key] is not False:
                    return True  # Mutation or an in-progress recursive analysis.
                continue
            if (
                self.helper_depth >= MAX_HELPER_DEPTH
                or len(self.callee_effects) >= MAX_DEF_USE_STATES
                or not fn.instructions
                or self.budget[0] < len(fn.instructions)
            ):
                return True
            self.budget[0] -= len(fn.instructions)
            self.callee_effects[cache_key] = None
            flow = _Flow(
                self.scripts,
                obj,
                fn,
                self.budget,
                callee_effects=self.callee_effects,
                helper_depth=self.helper_depth + 1,
                dispatch_receiver=dispatch_receiver,
            )
            if flow.graph is None:
                result = True
            elif key is None:
                result = flow._may_mutate_global_value()
            else:
                result = flow._may_write_member(*key)
            self.callee_effects[cache_key] = result
            if result:
                return True
        return False

    def _may_write_member(self, declaring_script: str, member: str) -> bool:
        """Reject a saved locator if this function may modify its backing field.

        A write anywhere reachable can differ from the value copied for the
        call, including a write after the call but before the selected save.
        Check the whole reachable function, including property setters,
        rather than only the local copy's def-use chain.
        """
        key = declaring_script.casefold(), member.casefold()
        if key not in self.member_writes:
            _, reachable = self.graph
            self.budget[0] -= len(reachable)
            if self.budget[0] < 0:
                return True
            field = self.scripts.field(self.obj, member)
            direct = field and field[0].name.casefold() == key[0] and key[1] not in self.local_types
            declared = self.scripts.fields.get(key[0], {}).get(key[1], [])
            array = len(declared) == 1 and declared[0].type.casefold() == "int[]"
            written = False
            for index in reachable:
                instruction = self.function.instructions[index]
                if direct and _writes(instruction, key[1]):
                    written = True
                    break
                if array:
                    targets = ()
                    if instruction.opcode == "ARRAY_SETELEMENT":
                        targets = instruction.operands[:1]
                    elif instruction.opcode in _CALL_OPCODES:
                        targets = instruction.arguments
                    if any(self._may_alias_array_member(target, index) for target in targets):
                        written = True
                        break
                if instruction.opcode in _CALL_OPCODES | {
                    "PROPGET",
                    "PROPSET",
                } and self._call_may_mutate(instruction, key):
                    written = True
                    break
                if instruction.opcode != "PROPSET":
                    continue
                name, receiver, _ = instruction.operands
                receiver_type = self._helper_receiver(instruction)
                property_name = _identifier(name) or ""
                target = (
                    self.scripts.objects.get(receiver_type.casefold()) if receiver_type else None
                )
                if (
                    receiver_type
                    and receiver_type.casefold() == "globalvariable"
                    and property_name.casefold() == "value"
                ):
                    # The engine setter changes a GLOB value, checked separately.
                    continue
                backing = self.scripts.property_member(target, property_name) if target else None
                if backing is not None:
                    writes_member = (backing[0].name.casefold(), backing[1].name.casefold()) == key
                else:
                    # A custom or unresolved setter can write other fields on
                    # its receiver. Different instances need actual type proof.
                    writes_member = not receiver_type or self.scripts.may_share_instance(
                        receiver_type, declaring_script
                    )
                if writes_member:
                    written = True
                    break
            self.member_writes[key] = written
        return self.member_writes[key]

    def _global_value(self, receiver: Operand, name: str, before: int, kind: str) -> KeyExpression:
        """Locate a built-in GlobalVariable scalar getter's exact typed reference."""
        receiver_type = _receiver_type(self.scripts, self.obj, self.local_types, receiver)
        if not receiver_type or receiver_type.casefold() != "globalvariable":
            return _unknown("unverified GlobalVariable receiver class")
        if (name, kind) not in {("value", "float"), ("getvalue", "float"), ("getvalueint", "int")}:
            return _unknown("unsupported GlobalVariable getter")
        source = self._resolve(receiver, before, "globalvariable", allow_reference=False)
        if source.kind != "member":
            return _unknown("GlobalVariable receiver has no unique typed member locator")
        return replace(source, kind="global_member", type=kind)

    def _may_mutate_global_value(self) -> bool:
        """Check reachable, known GLOB setters independently of reference-field writes.

        Distinct GlobalVariable fields, parameters and typed local aliases may
        refer to the same GLOB. The PEX alone cannot prove they refer to
        different forms, so reject global locators when a setter may mutate one.
        """
        if self.global_mutation is not None:
            return self.global_mutation
        _, reachable = self.graph
        self.budget[0] -= len(reachable)
        if self.budget[0] < 0:
            return True
        for index in reachable:
            instruction = self.function.instructions[index]
            opcode = instruction.opcode
            if opcode in _CALL_OPCODES | {"PROPGET", "PROPSET"} and self._call_may_mutate(
                instruction, None
            ):
                self.global_mutation = True
                return True
            name = (
                (_identifier(instruction.operands[0]) or "").casefold()
                if instruction.operands
                else ""
            )
            if opcode in {"CALLMETHOD", "CALLPARENT"} and name in {
                "setvalue",
                "setvalueint",
                "mod",
            }:
                receiver_type = (
                    self.obj.parent
                    if opcode == "CALLPARENT"
                    else _receiver_type(
                        self.scripts, self.obj, self.local_types, instruction.operands[1]
                    )
                )
            elif opcode == "PROPSET" and name == "value":
                receiver_type = _receiver_type(
                    self.scripts, self.obj, self.local_types, instruction.operands[1]
                )
            else:
                continue
            if receiver_type and any(
                kind.casefold() == "globalvariable"
                for kind, _ in self.scripts.hierarchy(receiver_type)
            ):
                self.global_mutation = True
                return True
        self.global_mutation = False
        return False

    def _getter_value(self, obj: PexObject, name: str, kind: str) -> KeyExpression:
        """Prove a short, side-effect-free getter without executing Papyrus."""
        if not self.allow_getters:
            return _unknown("nested custom getter is unsupported")
        found = self.scripts.property_getter(obj, name)
        if found is None:
            return _unknown("missing or nonmatching typed member")
        declaring, getter = found
        instructions = getter.instructions
        if (
            getter.parameters
            or getter.flags & 3
            or getter.state
            or getter.return_type.casefold() != kind
            or not 0 < len(instructions) <= MAX_GETTER_INSTRUCTIONS
            or instructions[-1].opcode != "RETURN"
        ):
            return _unknown("unsupported custom getter contract")
        flow = _Flow(self.scripts, declaring, getter, self.budget, allow_getters=False)
        for instruction in instructions[:-1]:
            opcode = instruction.opcode
            if opcode == "NOP":
                continue
            if opcode not in _GETTER_OPCODES or opcode == "RETURN":
                return _unknown("custom getter has unsupported effects")
            destination = (
                instruction.operands[2]
                if opcode in {"PROPGET", "CALLMETHOD"}
                else instruction.operands[0]
            )
            if len(flow.local_types.get((_identifier(destination) or "").casefold(), [])) != 1:
                return _unknown("custom getter may write nonlocal state")
            if opcode == "PROPGET":
                property_name = _identifier(instruction.operands[0]) or ""
                receiver = instruction.operands[1]
                if (_identifier(receiver) or "").casefold() == "self":
                    if self.scripts.property_member(declaring, property_name) is None:
                        return _unknown("custom getter calls another custom accessor")
                elif not flow._is_global_receiver(receiver) or property_name.casefold() != "value":
                    return _unknown("custom getter may read an arbitrary accessor")
            elif opcode == "CALLMETHOD":
                method = (_identifier(instruction.operands[0]) or "").casefold()
                if (
                    instruction.arguments
                    or method not in {"getvalue", "getvalueint"}
                    or not flow._is_global_receiver(instruction.operands[1])
                ):
                    return _unknown("custom getter may call arbitrary code")
        return flow._resolve(instructions[-1].operands[0], len(instructions) - 1, kind)

    def _is_global_receiver(self, operand: Operand) -> bool:
        receiver_type = _receiver_type(self.scripts, self.obj, self.local_types, operand)
        return bool(receiver_type and receiver_type.casefold() == "globalvariable")

    def _unresolved_call(self, instruction: Instruction) -> KeyExpression:
        """Retain the declared unresolved API target for diagnostics only."""
        if instruction.opcode == "CALLSTATIC":
            target = _identifier(instruction.operands[0])
            method = _identifier(instruction.operands[1])
        else:
            target = (
                self.obj.parent
                if instruction.opcode == "CALLPARENT"
                else _receiver_type(
                    self.scripts, self.obj, self.local_types, instruction.operands[1]
                )
            )
            method = _identifier(instruction.operands[0])
        if target and method and len(target) <= 256 and len(method) <= 256:
            return _unknown(f"unresolved {instruction.opcode} {target}.{method}")
        return _unknown("local value depends on an unsupported call")

    def _property_value(
        self, instruction: Instruction, before: int, kind: str, allow_reference: bool
    ) -> KeyExpression:
        name = _identifier(instruction.operands[0])
        receiver = instruction.operands[1]
        if name is None:
            return _unknown("missing property identity")
        if (_identifier(receiver) or "").casefold() == "self":
            member = self.scripts.property_member(self.obj, name)
            return (
                self._member(member, kind) if member else self._getter_value(self.obj, name, kind)
            )
        if self._is_global_receiver(receiver):
            return self._global_value(receiver, name.casefold(), before, kind)
        if not allow_reference:
            return _unknown("nested reference property is unsupported")
        receiver_type = _receiver_type(self.scripts, self.obj, self.local_types, receiver)
        target = self.scripts.objects.get(receiver_type.casefold()) if receiver_type else None
        if target is None:
            return _unknown("unverified property receiver class")
        member = self.scripts.property_member(target, name)
        target_value = (
            self._member(member, kind) if member else self._getter_value(target, name, kind)
        )
        if target_value.kind not in {"member", "global_member"}:
            return target_value
        source = self._resolve(receiver, before, target.name.casefold(), allow_reference=False)
        if source.kind != "member":
            return _unknown("property receiver has no unique typed member locator")
        return KeyExpression(
            "reference_global_member"
            if target_value.kind == "global_member"
            else "reference_member",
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
        locators = (
            (result.declaring_script, result.member),
            (result.receiver_declaring_script, result.receiver_member),
        )
        if any(
            declaring is not None
            and member is not None
            and self._may_write_member(declaring, member)
            for declaring, member in locators
        ):
            result = _unknown("saved member may be modified in the calling function")
        if (
            result.kind in {"global_member", "reference_global_member"}
            and self._may_mutate_global_value()
        ):
            result = _unknown("GlobalVariable value may be modified in the calling function")
        if len(self.resolved) < MAX_DEF_USE_STATES:
            self.resolved[key] = result
        return result

    def _resolve(
        self,
        operand: Operand | None,
        before: int,
        kind: str,
        *,
        allow_reference: bool = True,
        allow_float_cast: bool = True,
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
                elif instruction.opcode == "CAST":
                    source = instruction.operands[1]
                    source_type = _receiver_type(self.scripts, self.obj, self.local_types, source)
                    source_type = source_type.casefold() if source_type else source.kind
                    if source_type == kind:
                        pending.append((predecessor, source))
                    elif kind == "int" and source_type == "float" and allow_float_cast:
                        # GlobalVariable.GetValue returns a Float. The Papyrus
                        # Int cast is meaningful for the engine global locator,
                        # which the save reader will validate and convert.
                        cast_source = self._resolve(
                            source,
                            predecessor,
                            "float",
                            allow_reference=False,
                            allow_float_cast=False,
                        )
                        if cast_source.kind != "global_member":
                            return _unknown("cast source is not an exact GlobalVariable getter")
                        results.add(replace(cast_source, type="int"))
                    else:
                        return _unknown("unsupported Papyrus cast")
                elif instruction.opcode == "PROPGET":
                    results.add(
                        self._property_value(instruction, predecessor, kind, allow_reference)
                    )
                elif instruction.opcode in {"CALLMETHOD", "CALLSTATIC", "CALLPARENT"}:
                    method = (_identifier(instruction.operands[0]) or "").casefold()
                    if (
                        instruction.opcode == "CALLMETHOD"
                        and not instruction.arguments
                        and method in {"getvalue", "getvalueint"}
                        and self._is_global_receiver(instruction.operands[1])
                    ):
                        results.add(
                            self._global_value(instruction.operands[1], method, predecessor, kind)
                        )
                    else:
                        return self._unresolved_call(instruction)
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
