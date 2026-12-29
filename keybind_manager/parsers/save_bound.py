"""Mods whose MCM keeps its keys in the save (plain SkyUI MCM, no MCM Helper).

Flag these under "Can't read" until a selected save supplies a verified
key. A script extends SkyUI's menu base when its compiled ``.pex`` names
``SKI_ConfigBase``. Mods that also
ship an ``MCM/Config`` folder use MCM Helper and are read normally.
"""

from __future__ import annotations

from ..model import CantRead, ParseResult
from ..vfs import Vfs
from .mcm_common import CONFIG_ROOT, owner_of

KIND = "Save-bound MCM"
NEEDLE = b"ski_configbase"
# The base scripts themselves, and MCM Helper's base, mention the name too.
BASE_SCRIPTS = {"ski_configbase.pex", "mcm_configbase.pex"}
REASON = "plain SkyUI MCM: keys are stored in the save, check them in-game"


def helper_owners(vfs: Vfs) -> set[str]:
    """Identify owners whose MCM Helper declarations take precedence."""
    owners = set()
    for folder in vfs.list_dirs(CONFIG_ROOT):
        for fn in ("config.json", "keybinds.json", "settings.ini"):
            owner = owner_of(vfs, f"{CONFIG_ROOT}/{folder}/{fn}")
            if owner:
                owners.add(owner)
    return owners


class SaveBoundParser:
    name = KIND

    def parse(self, vfs: Vfs) -> ParseResult:
        result = ParseResult()
        excluded = helper_owners(vfs)
        flagged = []
        for vfs_path in vfs.find("Scripts", "*.pex"):
            if vfs_path.rsplit("/", 1)[-1].casefold() in BASE_SCRIPTS:
                continue
            copies = vfs.origins(vfs_path)
            owner = copies[-1].origin if copies else None
            if not owner or owner in excluded or owner in flagged:
                continue
            try:
                with open(copies[0].real_path, "rb") as f:
                    data = f.read()
            except OSError:
                continue
            if NEEDLE in data.lower():
                flagged.append(owner)
        result.cant_read = [CantRead(m, REASON) for m in sorted(flagged, key=str.casefold)]
        return result


PARSER = SaveBoundParser()
