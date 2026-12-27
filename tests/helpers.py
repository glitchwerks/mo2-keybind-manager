"""Shared test helpers: temp fixture trees and hand-built binds."""

import os
import tempfile

from keybind_manager.model import GAMEPLAY, BindStatus, Keybind, KeyChord, SetIn, SourceRef

FIXTURES = os.path.join(os.path.dirname(os.path.abspath(__file__)), "fixtures")
MODLIST = os.path.join(FIXTURES, "modlist")


class TempTree:
    """``with TempTree({"mods/A/x.ini": "..."}) as root:`` writes a tree."""

    def __init__(self, files: dict):
        self.files = files

    def __enter__(self) -> str:
        self._tmp = tempfile.TemporaryDirectory()
        for rel, content in self.files.items():
            full = os.path.join(self._tmp.name, rel)
            os.makedirs(os.path.dirname(full), exist_ok=True)
            mode = "wb" if isinstance(content, bytes) else "w"
            with open(full, mode, **({} if mode == "wb" else {"encoding": "utf-8"})) as f:
                f.write(content)
        return self._tmp.name

    def __exit__(self, *exc):
        self._tmp.cleanup()


def bind(
    id,
    code=None,
    mods=(),
    mod="Mod A",
    context=GAMEPLAY,
    status=BindStatus.SET_IN_GAME,
    unpaired=None,
    action="Action",
):
    """A Keybind for engine tests; code None makes it unbound."""
    return Keybind(
        id=id,
        mod=mod,
        action=action,
        context=context,
        context_known=False,
        chord=KeyChord(code, frozenset(mods)) if code is not None else None,
        status=status,
        unpaired_modifier=unpaired,
        source=SourceRef(
            "test", "x.ini", "/x.ini", mod, SetIn.MOD_FILE, 1, 1, str(code), f"setting{id}"
        ),
    )
