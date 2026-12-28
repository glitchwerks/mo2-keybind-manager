"""Shared MCM Helper reading: config folders, keymap controls, translations.

Format facts checked against MCM Helper's source (SettingStore.cpp,
ContentHandler.cpp, MCM_ConfigBase.cpp, KeybindManager.cpp) and three real
mods (True Directional Movement, One Click Power Attack, Tints of a Succubus):

- A ``"type": "keymap"`` control with ``valueOptions.sourceType`` starting
  with ``ModSetting`` stores its key in an INI. Its ``id`` is
  ``<setting>:<section>``; the value is read from ``MCM/Settings/<Mod>.ini``,
  else ``MCM/Config/<Mod>/settings.ini``.
- A keymap with no value source but an ``id`` registers the key in the shared
  ``MCM/Settings/keybinds.json`` under (folder name, id), like a hotkey.
- ``GlobalValue`` / ``PropertyValue`` keymaps keep the key in the save.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from math import isfinite

from ..model import ParseResult, SourceRef
from ..textlines import IniEntry, JsonError, ini_lookup, load_json, scan_ini
from ..vfs import Vfs, read_error, read_text, set_in_for

CONFIG_ROOT = "MCM/Config"
SETTINGS_ROOT = "MCM/Settings"

SRC_INI = "ini"  # ModSetting* source: key lives in an INI
SRC_HOTKEY = "hotkey"  # no source: key registered in keybinds.json
SRC_SAVE = "save"  # GlobalValue / PropertyValue: key lives in the save
SAVE_SOURCE_TYPES = {
    "GlobalValue",
    "PropertyValue",
    "PropertyValueInt",
    "PropertyValueBool",
    "PropertyValueFloat",
}


@dataclass(frozen=True)
class SavedValueSource:
    """An explicitly declared MCM Helper value locator; not a resolved binding."""

    source_type: str
    source_form: str | None
    script_name: str | None
    property_name: str | None
    reset_value: int | float | None
    declaration_path: tuple[str | int, ...]
    invalid_locator_fields: tuple[str, ...] = ()


@dataclass
class KeymapControl:
    id: str
    text: str
    source: str  # SRC_INI, SRC_HOTKEY or SRC_SAVE
    line: int | None  # line of the control's "id" in config.json
    saved_source: SavedValueSource | None = None


@dataclass
class McmMod:
    folder: str  # MCM/Config/<folder>
    owner: str  # mod that ships the config (lowest origin)
    config_vfs: str | None  # MCM/Config/<folder>/config.json, if present
    keymaps: list[KeymapControl] = field(default_factory=list)
    translations: dict[str, str] = field(default_factory=dict)

    def label(self, text: str) -> str:
        if text.startswith("$"):
            return self.translations.get(text.casefold(), text[1:])
        return text


def owner_of(vfs: Vfs, vfs_path: str) -> str | None:
    """The mod that first shipped a file: its lowest-priority origin."""
    copies = vfs.origins(vfs_path)
    return copies[-1].origin if copies else None


def _walk_controls(node, path=()):
    if isinstance(node, dict):
        if node.get("type") == "keymap":
            yield node, path
        for k, v in node.items():
            yield from _walk_controls(v, path + (k,))
    elif isinstance(node, list):
        for i, v in enumerate(node):
            yield from _walk_controls(v, path + (i,))


def _source_kind(control: dict) -> str | None:
    """SRC_INI, SRC_SAVE or SRC_HOTKEY; None for a malformed sourceType."""
    opts = control.get("valueOptions")
    source = opts.get("sourceType", "") if isinstance(opts, dict) else ""
    if not isinstance(source, str):
        return None
    if source.startswith("ModSetting"):
        return SRC_INI
    if source in SAVE_SOURCE_TYPES:
        return SRC_SAVE
    return SRC_HOTKEY


def _saved_source(control: dict, path: tuple[str | int, ...]) -> SavedValueSource:
    """Preserve explicit form/property references for typed offline resolution.

    A missing identifier remains missing: MCM Helper may resolve it using the
    actual attached config instance, which is not known from this file alone.
    The declared reset value is separate from the current value in a save.
    """
    opts = control["valueOptions"]

    def name(key: str) -> str | None:
        value = opts.get(key)
        return value if isinstance(value, str) and value.strip() else None

    default = opts.get("defaultValue")
    if type(default) is not int and not (type(default) is float and isfinite(default)):
        default = None
    invalid_fields = tuple(
        key
        for key in ("sourceForm", "scriptName", "propertyName")
        if key in opts and name(key) is None
    )
    return SavedValueSource(
        opts["sourceType"],
        name("sourceForm"),
        name("scriptName"),
        name("propertyName"),
        default,
        path,
        invalid_fields,
    )


def _translations(vfs: Vfs, names: list[str], result: ParseResult) -> dict[str, str]:
    """``$key -> text`` from Interface/Translations/<name>_english.txt."""
    for name in names:
        copies = vfs.origins(f"Interface/Translations/{name}_english.txt")
        if not copies:
            continue
        try:
            with open(copies[0].real_path, "rb") as f:
                data = f.read()
        except OSError:
            continue
        try:
            text = (
                data.decode("utf-16")
                if data[:2] in (b"\xff\xfe", b"\xfe\xff")
                else data.decode("utf-8", errors="replace").lstrip("\ufeff")
            )
        except UnicodeDecodeError as exc:
            result.warnings.append(
                f"{copies[0].origin}: Interface/Translations/{name}_english.txt: {read_error(exc)}"
            )
            return {}
        out = {}
        for line in text.splitlines():
            key, sep, value = line.partition("\t")
            if sep and key.startswith("$"):
                out[key.strip().casefold()] = value.strip()
        return out
    return {}


def load_mcm_mods(vfs: Vfs, result: ParseResult) -> list[McmMod]:
    """Every MCM Helper config folder with its keymap controls."""
    mods = []
    for folder in vfs.list_dirs(CONFIG_ROOT):
        base = f"{CONFIG_ROOT}/{folder}"
        config_vfs = f"{base}/config.json"
        copies = vfs.origins(config_vfs)
        owner = (
            owner_of(vfs, config_vfs)
            or owner_of(vfs, f"{base}/keybinds.json")
            or owner_of(vfs, f"{base}/settings.ini")
            or folder
        )
        mod = McmMod(folder, owner, config_vfs if copies else None)
        mod_name = folder
        if copies:
            try:
                doc = load_json(read_text(copies[0].real_path))
            except (OSError, JsonError) as exc:
                result.warnings.append(f"{owner}: {config_vfs}: {read_error(exc)}")
                doc = None
            if doc is not None and isinstance(doc.data, dict):
                mod_name = str(doc.data.get("modName") or folder)
                for control, path in _walk_controls(doc.data):
                    cid = control.get("id")
                    kind = _source_kind(control)
                    if kind is None:
                        result.warnings.append(
                            f"{owner}: keymap {cid!r} has an invalid sourceType; skipped"
                        )
                        continue
                    if not isinstance(cid, str) or not cid:
                        if kind == SRC_SAVE:
                            # The property/global is the source; an id is optional.
                            cid = ""
                        elif kind != SRC_HOTKEY:
                            result.warnings.append(f"{owner}: keymap control without an id")
                            continue
                        else:
                            continue
                    pos = doc.key_positions.get(path + ("id",))
                    if pos is None and kind == SRC_SAVE:
                        pos = doc.key_positions.get(path + ("valueOptions", "sourceType"))
                    mod.keymaps.append(
                        KeymapControl(
                            cid,
                            str(control.get("text") or cid),
                            kind,
                            pos.line if pos else None,
                            _saved_source(control, path) if kind == SRC_SAVE else None,
                        )
                    )
        mod.translations = _translations(vfs, list(dict.fromkeys([folder, mod_name])), result)
        mods.append(mod)
    return mods


# --- INI value lookup with layers ---------------------------------------------


@dataclass
class IniValue:
    entry: IniEntry
    ref: SourceRef


def ini_value(
    vfs: Vfs, vfs_path: str, section: str, key: str, kind: str, setting: str, result: ParseResult
) -> tuple[IniValue | None, list[IniValue]]:
    """``[section] key`` in the winning copy of an INI, plus losing copies.

    MO2 shadows whole files, so only the winning copy is what the game reads;
    a value in a losing copy is provenance (a layer), never the effective one.
    """
    winner, losers = None, []
    for i, copy in enumerate(vfs.origins(vfs_path)):
        try:
            entries = scan_ini(read_text(copy.real_path))
        except OSError as exc:
            result.warnings.append(f"{copy.origin}: {vfs_path}: {read_error(exc)}")
            continue
        entry = ini_lookup(entries).get((section.casefold(), key.casefold()))
        if entry is None:
            continue
        value = IniValue(
            entry,
            SourceRef(
                kind=kind,
                vfs_path=vfs_path,
                real_path=copy.real_path,
                origin=copy.origin,
                set_in=set_in_for(vfs, vfs_path, copy.real_path),
                line=entry.line,
                column=entry.column,
                raw_value=entry.value,
                setting=setting,
            ),
        )
        if i == 0:
            winner = value
        else:
            losers.append(value)
    return winner, losers


_TYPE_PREFIX = re.compile(r"^[iubfs](?=[A-Z])")


def bare_name(setting: str) -> str:
    """``iShowMenuKey`` -> ``ShowMenuKey`` (drop the INI type prefix)."""
    return _TYPE_PREFIX.sub("", setting)


def modifier_base(setting: str) -> str | None:
    """For ``<Key>Modifier`` / ``<Key>ModifierKey`` names, the ``<Key>`` part.

    Returns "" for a bare ``iModifierKey``, None when the name is not a
    modifier name.
    """
    name = bare_name(setting)
    low = name.casefold()
    for suffix in ("modifierkey", "modifier"):
        if low.endswith(suffix):
            return name[: len(name) - len(suffix)]
    return None
