"""MCM Helper hotkeys: ``keybinds.json`` definitions joined to the user file.

Each mod declares hotkeys in ``MCM/Config/<Mod>/keybinds.json`` (id, desc)
or as keymap controls with no value source. MCM Helper writes the chosen keys
for every mod into the single ``MCM/Settings/keybinds.json``::

    {"version": 1, "keybinds": [{"keycode": 42, "modName": "<Mod>", "id": "toggle"}]}

where ``modName`` is the MCM/Config folder name. A declared hotkey with no
user entry has no key yet. The format has no modifier field.
"""

from __future__ import annotations

from ..keycodes import is_unbound
from ..model import GAMEPLAY, BindStatus, Keybind, KeyChord, ParseResult, SetIn, SourceRef
from ..textlines import JsonError, load_json
from ..vfs import Vfs, read_error, read_text, resolve, set_in_for
from .mcm_common import CONFIG_ROOT, SETTINGS_ROOT, SRC_HOTKEY, SRC_INI, McmMod, load_mcm_mods

KIND = "MCM hotkey"
USER_FILE = f"{SETTINGS_ROOT}/keybinds.json"


def _definitions(vfs: Vfs, mod: McmMod, result: ParseResult):
    """(id, label, vfs_path, line) for every hotkey the mod declares."""
    ini_ids = {c.id for c in mod.keymaps if c.source == SRC_INI}
    out: dict[str, tuple[str, str, int | None]] = {}
    defs_vfs = f"{CONFIG_ROOT}/{mod.folder}/keybinds.json"
    copies = vfs.origins(defs_vfs)
    if copies:
        try:
            doc = load_json(read_text(copies[0].real_path))
        except (OSError, JsonError) as exc:
            result.warnings.append(f"{mod.owner}: {defs_vfs}: {read_error(exc)}")
            doc = None
        entries = doc.data.get("keybinds") if doc and isinstance(doc.data, dict) else None
        for i, entry in enumerate(entries if isinstance(entries, list) else []):
            if not isinstance(entry, dict) or not isinstance(entry.get("id"), str):
                continue
            hid = entry["id"]
            if hid in ini_ids:  # the INI-backed keymap is the real bind
                continue
            pos = doc.key_positions.get(("keybinds", i, "id"))
            out[hid] = (
                mod.label(str(entry.get("desc") or hid)),
                defs_vfs,
                pos.line if pos else None,
            )
    for c in mod.keymaps:
        if c.source == SRC_HOTKEY and c.id not in out:
            out[c.id] = (mod.label(c.text), mod.config_vfs, c.line)
    return out


def _user_entries(vfs: Vfs, result: ParseResult):
    """{(folder casefold, id): (keycode, SourceRef, modName)} from the winning user file."""
    copies = vfs.origins(USER_FILE)
    if not copies:
        return {}
    copy = copies[0]
    try:
        doc = load_json(read_text(copy.real_path))
    except (OSError, JsonError) as exc:
        result.warnings.append(f"{copy.origin}: {USER_FILE}: {read_error(exc)}")
        return {}
    entries = doc.data.get("keybinds") if isinstance(doc.data, dict) else None
    out = {}
    for i, e in enumerate(entries if isinstance(entries, list) else []):
        if not (
            isinstance(e, dict)
            and isinstance(e.get("modName"), str)
            and isinstance(e.get("id"), str)
            and isinstance(e.get("keycode"), int)
        ):
            continue
        pos = doc.positions.get(("keybinds", i, "keycode"))
        ref = SourceRef(
            KIND,
            USER_FILE,
            copy.real_path,
            copy.origin,
            set_in_for(vfs, USER_FILE, copy.real_path),
            pos.line if pos else None,
            pos.column if pos else None,
            str(e["keycode"]),
            f"keybinds[{e['id']}]",
        )
        out[(e["modName"].casefold(), e["id"])] = (e["keycode"], ref, e["modName"])
    return out


class McmHotkeysParser:
    name = KIND

    def parse(self, vfs: Vfs) -> ParseResult:
        result = ParseResult()
        user = _user_entries(vfs, result)
        seen = set()
        for mod in load_mcm_mods(vfs, result):
            for hid, (action, def_vfs, line) in _definitions(vfs, mod, result).items():
                key = (mod.folder.casefold(), hid)
                seen.add(key)
                if key in user:
                    code, ref, _name = user[key]
                    unbound = is_unbound(code)
                    result.binds.append(
                        Keybind(
                            id=0,
                            mod=mod.owner,
                            action=action,
                            context=GAMEPLAY,
                            context_known=False,
                            chord=None if unbound else KeyChord(code),
                            status=BindStatus.UNBOUND if unbound else BindStatus.SET_IN_GAME,
                            source=ref,
                        )
                    )
                else:
                    ref = SourceRef(
                        KIND,
                        def_vfs,
                        resolve(vfs, def_vfs),
                        mod.owner,
                        SetIn.MOD_DEFAULT,
                        line,
                        None,
                        "",
                        f"keybinds[{hid}]",
                    )
                    result.binds.append(
                        Keybind(
                            id=0,
                            mod=mod.owner,
                            action=action,
                            context=GAMEPLAY,
                            context_known=False,
                            chord=None,
                            status=BindStatus.NO_KEY,
                            source=ref,
                        )
                    )
        orphans = sorted({v[2] for k, v in user.items() if k not in seen}, key=str.casefold)
        for name in orphans:
            result.warnings.append(
                f"{USER_FILE} has keys for '{name}', which has no matching MCM/Config "
                "hotkey; skipped (mod removed or renamed?)"
            )
        return result


PARSER = McmHotkeysParser()
