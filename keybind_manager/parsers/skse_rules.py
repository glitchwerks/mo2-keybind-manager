"""SKSE plugin keys, read from config files named in rules/skse_keybinds.json.

SKSE plugins share no schema, so every key comes from an explicit rule (file,
setting, code scheme, modifier), never from guessing at setting names. INI
and TOML are read with the line-tracking INI scanner; JSON and flat integer
YAML mappings keep their value positions too. The file's owner is the mod that
first shipped it, or the winning plugin DLL's owner when specified by a rule.
A patch or Overwrite copy that wins is the source, the others are layers.

Rule format: see the ``_comment`` in the rules file.
"""

from __future__ import annotations

import json
import os
import re
from dataclasses import dataclass

from ..keycodes import is_unbound, is_valid_code, name_to_code, parse_chord, parse_int, vk_to_dik
from ..model import GAMEPLAY, BindStatus, Keybind, KeyChord, ParseResult, SourceRef
from ..textlines import JsonError, ini_lookup, load_json, scan_ini, strip_bom
from ..vfs import Vfs, read_error, read_text, set_in_for
from .mcm_common import owner_of

KIND = "SKSE plugin"
RULES = os.path.join(os.path.dirname(os.path.dirname(__file__)), "rules", "skse_keybinds.json")


@dataclass(frozen=True)
class Value:
    text: str  # the value as written, quotes and brackets kept
    ref: SourceRef


class _File:
    """Every copy of one config file, parsed once: setting -> value per copy."""

    def __init__(self, vfs: Vfs, vfs_path: str, result: ParseResult):
        self.vfs_path = vfs_path
        self.yaml = vfs_path.casefold().endswith((".yaml", ".yml"))
        self.copies: list[dict[str, Value]] = []  # winner first
        for copy in vfs.origins(vfs_path):
            try:
                text = read_text(copy.real_path)
            except OSError as exc:
                result.warnings.append(f"{copy.origin}: {vfs_path}: {read_error(exc)}")
                self.copies.append({})  # keep its place: it still shadows lower copies
                continue
            set_in = set_in_for(vfs, vfs_path, copy.real_path)

            def ref(setting, line, column, raw, _c=copy, _s=set_in):
                return SourceRef(
                    KIND, vfs_path, _c.real_path, _c.origin, _s, line, column, raw, setting
                )

            if vfs_path.casefold().endswith(".json"):
                values = _json_values(text, ref)
                if values is None:  # keep its place: it still shadows lower copies
                    result.warnings.append(f"{copy.origin}: {vfs_path} is not valid JSON")
                    values = {}
            elif self.yaml:
                try:
                    values = _yaml_values(text, ref)
                except ValueError as exc:
                    result.warnings.append(f"{copy.origin}: {vfs_path}: {exc}")
                    values = {}  # failed winner still shadows lower copies
            else:
                values = {
                    f"{section}:{key}": Value(
                        e.value, ref(f"{e.section}:{e.key}", e.line, e.column, e.value)
                    )
                    for (section, key), e in ini_lookup(scan_ini(text)).items()
                }
            self.copies.append(values)

    def get(self, setting: str) -> tuple[Value | None, list[Value]]:
        """The winning copy's value and the values of losing copies."""
        key = setting if self.yaml else setting.casefold()
        found = [c[key] for c in self.copies if key in c]
        if not self.copies or key not in self.copies[0]:
            return None, found
        return found[0], found[1:]


def _json_values(text: str, ref) -> dict[str, Value] | None:
    try:
        doc = load_json(text)
    except JsonError:
        return None
    out = {}
    for path, pos in doc.positions.items():
        if not path or not all(isinstance(p, str) for p in path):
            continue
        node = doc.data
        try:
            for p in path:
                node = node[p]
        except (KeyError, TypeError):  # a duplicate key replaced this branch
            continue
        if isinstance(node, dict):
            continue
        raw = json.dumps(node)
        setting = ".".join(path)
        out[setting.casefold()] = Value(raw, ref(setting, pos.line, pos.column, raw))
    return out


_YAML_INTEGER_ENTRY = re.compile(
    r"(?P<key>[A-Za-z_][A-Za-z0-9_]*):[ \t]+(?P<value>-?[0-9]+)(?:[ \t]+#.*)?[ \t]*"
)


def _yaml_values(text: str, ref) -> dict[str, Value]:
    """Read the flat decimal integer YAML mapping used by native hotkey configs.

    Nested data, quoted values, aliases and duplicate keys are outside this
    format. Reject them so a malformed winning config cannot imply bindings.
    """
    values = {}
    for line, raw in enumerate(strip_bom(text).splitlines(), start=1):
        if not raw.strip() or raw.lstrip().startswith("#"):
            continue
        match = _YAML_INTEGER_ENTRY.fullmatch(raw)
        if match is None:
            raise ValueError(f"unsupported flat integer YAML at line {line}")
        key, value = match.group("key", "value")
        if key in values:
            raise ValueError(f"duplicate YAML key at line {line}")
        if value.startswith("-") and value != "-1":
            raise ValueError(f"unsupported YAML negative value at line {line}")
        values[key] = Value(value, ref(key, line, match.start("value") + 1, value))
    return values


def _unquote(text: str) -> str:
    """Drop one pair of matching quotes: TOML allows "F10" and 'F10'."""
    text = text.strip()
    if len(text) >= 2 and text[0] == text[-1] and text[0] in "\"'":
        return text[1:-1].strip()
    return text


def _code(text: str, codes: str, device: str = "") -> int | None:
    """One key in the rule's code scheme; 0 = no key; None = not readable."""
    text = _unquote(text)
    if codes in ("vk", "vk_or_name"):
        value = parse_int(text)
        if value is not None:
            return 0 if is_unbound(value) else vk_to_dik(value)
        return name_to_code(text, device) if codes == "vk_or_name" else None
    if codes == "name":
        return name_to_code(text, device)
    value = parse_int(text)
    return value if value is not None else (0 if text in ("", "[]") else None)


def _name_chord(text: str, device: str, limit) -> tuple[int, frozenset[int]] | None | str:
    """A chord written as key names, the last one the key; "bad" if a name is unknown."""
    codes = [name_to_code(part, device) for part in text.split("+")]
    if None in codes or 0 in codes[:-1]:  # unknown name, or "None" used as a modifier
        return "bad"
    key, mods = codes[-1], frozenset(codes[:-1])
    if is_unbound(key):
        return "bad" if mods else None  # "CTRL+" has a modifier and no key
    if limit is not None and key >= limit:
        return None
    return (key, mods) if all(map(is_valid_code, {key, *mods})) else "bad"


def _chord(text: str, rule: dict) -> tuple[int, frozenset[int]] | None | str:
    """(key, modifiers); None = no key; "bad" = unreadable value."""
    limit = rule.get("unbound_at_or_above")
    codes = rule.get("codes", "dik")
    if rule.get("combo"):
        stripped = _unquote(text)
        if stripped in ("", "[]"):
            return None
        if codes == "name":  # key names joined by +: CTRL+F12, ALT+Numpad0
            return _name_chord(stripped, rule.get("device", ""), limit)
        chord = parse_chord(stripped)
        if chord is None:
            return (
                None
                if all(
                    parse_int(p) is not None
                    for p in stripped.strip("[]").replace("+", ",").split(",")
                )
                else "bad"
            )
        key, mods = chord
        if codes == "vk":
            key, mods = vk_to_dik(key), frozenset(vk_to_dik(m) for m in mods)
            if key is None or None in mods:
                return "bad"
        if limit is not None and key >= limit:
            return None
        return (key, mods) if all(map(is_valid_code, {key, *mods})) else "bad"
    code = _code(text, codes, rule.get("device", ""))
    if code is None:
        return "bad"
    if is_unbound(code) or (limit is not None and code >= limit):
        return None
    return (code, frozenset()) if is_valid_code(code) else "bad"


class SkseRulesParser:
    name = KIND

    def __init__(self, rules_path: str = RULES):
        self.rules_path = rules_path

    def parse(self, vfs: Vfs) -> ParseResult:
        result = ParseResult()
        with open(self.rules_path, encoding="utf-8") as fp:
            plugins = json.load(fp)["plugins"]
        for plugin in plugins:
            dll = plugin.get("dll")
            dll_copies = vfs.origins(dll) if dll else []
            if dll and not dll_copies:
                continue  # a stale user config alone does not establish the installed plugin
            files = [_File(vfs, p, result) for p in plugin["files"]]
            if not any(f.copies for f in files):
                continue
            owner = (
                dll_copies[0].origin
                if dll_copies
                else owner_of(vfs, next(f.vfs_path for f in files if f.copies))
            )
            for rule in plugin["binds"]:
                self._bind(files, owner, rule, result)
        return result

    def _lookup(self, files: list[_File], setting: str):
        """Value from the last file that sets it; everything else is a layer."""
        winner, layers = None, []
        for f in files:
            value, losers = f.get(setting)
            layers += losers
            if value is not None:
                if winner is not None:
                    layers.insert(0, winner)
                winner = value
        return winner, [v.ref for v in layers]

    def _bind(self, files, owner: str, rule: dict, result: ParseResult):
        if "enabled_by" in rule:  # the plugin registers the key only when this is on
            switch, _ = self._lookup(files, rule["enabled_by"])
            if switch is None or _unquote(switch.text).casefold() not in ("1", "true"):
                return
        if "disabled_by" in rule:  # the plugin ignores this key when that is on
            switch_off, _ = self._lookup(files, rule["disabled_by"])
            if switch_off is not None and _unquote(switch_off.text).casefold() in ("1", "true"):
                return
        value, layers = self._lookup(files, rule["key"])
        if value is None and "default_key" in rule and "enabled_by" in rule:
            value = Value("", switch.ref)  # the plugin is on and uses its default key
        if value is None:
            return  # setting absent: an older or newer plugin version
        context = rule.get("context", GAMEPLAY)
        common = dict(
            id=0,
            mod=owner,
            action=rule["action"],
            context=context,
            context_known="context" in rule,
            source=value.ref,
            layers=tuple(layers),
            can_store_modifier=bool(
                rule.get("combo") or "modifier" in rule or "modifier_flags" in rule
            ),
        )
        same_as = rule.get("same_as", {}).get(_unquote(value.text))
        if same_as:  # the plugin reuses a game control's key: not a key of its own
            common["action"] = f"{rule['action']} (uses {same_as})"
            result.binds.append(Keybind(chord=None, status=BindStatus.SAME_AS_GAME, **common))
            return
        chord = _chord(value.text, rule)
        if chord in (None, "bad") and "default_key" in rule:  # the plugin resets these
            chord = rule["default_key"], frozenset()
        if chord == "bad":
            result.warnings.append(
                f"{owner}: {value.ref.vfs_path} line {value.ref.line}: "
                f"{rule['key']} value {value.text!r} is not a key"
            )
            return
        modifiers = set(chord[1]) if chord else set()
        modifier_ref = value.ref
        modifier_rule = {k: rule[k] for k in ("codes", "unbound_at_or_above") if k in rule}
        if "modifier" in rule:
            mod_value, _ = self._lookup(files, rule["modifier"])
            text = _unquote(mod_value.text) if mod_value else rule.get("modifier_default")
            if text is not None:
                if "modifier_values" in rule:
                    code = rule["modifier_values"].get(text)
                    mod = (code, frozenset()) if code else None
                else:
                    mod = _chord(text, modifier_rule)
                if mod == "bad":  # the plugin's real chord is unknown: list nothing
                    result.warnings.append(
                        f"{owner}: {mod_value.ref.vfs_path} line {mod_value.ref.line}: "
                        f"{rule['modifier']} value {mod_value.text!r} is not a key"
                    )
                    return
                if mod:
                    modifiers.add(mod[0])
                    modifier_ref = mod_value.ref if mod_value else modifier_ref
        for setting, code in rule.get("modifier_flags", {}).items():
            flag, _ = self._lookup(files, setting)
            if flag is not None and _unquote(flag.text).casefold() in ("1", "true"):
                modifiers.add(code)
        if chord is None:
            if modifiers:  # a modifier with no key to pair with
                common["source"] = modifier_ref
                result.binds.append(
                    Keybind(
                        chord=None,
                        status=BindStatus.SET_IN_GAME,
                        unpaired_modifier=min(modifiers),
                        **common,
                    )
                )
            else:
                result.binds.append(Keybind(chord=None, status=BindStatus.UNBOUND, **common))
            return
        result.binds.append(
            Keybind(
                chord=KeyChord(chord[0], frozenset(modifiers)),
                status=BindStatus.UNCONFIRMED
                if rule.get("activation_note")
                else BindStatus.SET_IN_GAME,
                behavior_note=rule.get("activation_note", ""),
                **common,
            )
        )


PARSER = SkseRulesParser()
