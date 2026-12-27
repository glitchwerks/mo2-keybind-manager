"""The one place the plugin touches MO2's virtual file system.

Parsers take a ``Vfs`` and never import ``mobase``. ``OrganizerVfs`` wraps a
live ``IOrganizer``; ``DirVfs`` serves a plain folder tree for tests::

    root/
      mods/<Mod Name>/...        one folder per mod
      overwrite/...              MO2's Overwrite
      game/...                   optional: base game Data (origin "Game")
      gameroot/...               optional: the game folder itself (ENB, ReShade)
      custom/ControlMap_Custom.txt   optional in-game remaps

Files that live in the game folder, outside Data (enblocal.ini, ReShade.ini),
come from ``root_files``: a Root Builder ``Root/`` folder in Overwrite or an
active mod (highest priority first), then the game folder itself.

VFS paths are relative to Data, use forward slashes and are matched
case-insensitively, as on Windows.
"""

from __future__ import annotations

import fnmatch
import os
from dataclasses import dataclass
from typing import Protocol

from .model import SetIn

OVERWRITE = "Overwrite"
GAME = "Game"
GAME_ROOT = "Game root"
ROOT_BUILDER_DIR = "Root"  # Root Builder deploys <mod>/Root/* to the game folder
MOD_ACTIVE = 0x2  # mobase.ModState.ACTIVE


@dataclass(frozen=True)
class FileCopy:
    real_path: str
    origin: str  # mod display name, "Overwrite" or "Game"


PluginFiles = list[tuple[str, list[FileCopy]]]


class Vfs(Protocol):
    def plugin_files(self, declaring: str) -> PluginFiles:
        """Enabled declaration and possible overrides in game load order."""

    def list_dirs(self, vfs_dir: str) -> list[str]:
        """Names of the subfolders of ``vfs_dir`` across all origins."""

    def find(self, vfs_dir: str, pattern: str) -> list[str]:
        """VFS paths of files directly in ``vfs_dir`` matching a glob."""

    def origins(self, vfs_path: str) -> list[FileCopy]:
        """Every copy of a file, winner first; empty when absent."""

    def overwrite_root(self) -> str: ...

    def mods_root(self) -> str: ...

    def custom_controlmap(self) -> str:
        """Real path of ControlMap_Custom.txt, or "" when there is none."""

    def root_files(self, name: str) -> list[FileCopy]:
        """Every copy of a game-folder file, winner first; empty when absent."""


def norm(vfs_path: str) -> str:
    return vfs_path.replace("\\", "/").strip("/")


def resolve(vfs: Vfs, vfs_path: str) -> str:
    copies = vfs.origins(vfs_path)
    return copies[0].real_path if copies else ""


def read_error(exc: Exception) -> str:
    """Why a read failed, without the physical path (exports stay path-free)."""
    if isinstance(exc, OSError):
        return exc.strerror or type(exc).__name__
    return str(exc)


def read_text(real_path: str) -> str:
    """Read a mod file as text; tolerant of BOMs and stray non-UTF-8 bytes."""
    with open(real_path, "rb") as f:
        data = f.read()
    for enc in ("utf-8-sig", "cp1252"):
        try:
            return data.decode(enc)
        except UnicodeDecodeError:
            continue
    return data.decode("utf-8", errors="replace")


def _under(path: str, root: str) -> bool:
    if not root:
        return False
    path = os.path.normcase(os.path.abspath(path))
    root = os.path.normcase(os.path.abspath(root))
    return path == root or path.startswith(root.rstrip(os.sep) + os.sep)


def _find_ci(folder: str, name: str) -> str:
    """Real path of ``name`` directly in ``folder``, matched ignoring case."""
    try:
        entries = os.listdir(folder)
    except OSError:
        return ""
    for entry in entries:
        if entry.casefold() == name.casefold() and os.path.isfile(os.path.join(folder, entry)):
            return os.path.join(folder, entry)
    return ""


def set_in_for(vfs: Vfs, vfs_path: str, real_path: str) -> SetIn:
    """Overwrite, Mod default (MCM/Config) or Mod file, from the real path."""
    if _under(real_path, vfs.overwrite_root()):
        return SetIn.OVERWRITE
    if norm(vfs_path).casefold().startswith("mcm/config/"):
        return SetIn.MOD_DEFAULT
    return SetIn.MOD_FILE


class DirVfs:
    """A fake MO2 instance over a folder tree (see module docstring).

    ``priority`` lists mod folder names lowest priority first; mods not
    listed follow in name order. Overwrite always wins, the game loses.
    """

    def __init__(
        self, root: str, priority: list[str] | None = None, load_order: tuple[str, ...] = ()
    ):
        self.load_order = load_order
        self.root = os.path.abspath(root)
        mods_dir = os.path.join(self.root, "mods")
        names = sorted(os.listdir(mods_dir)) if os.path.isdir(mods_dir) else []
        order = [n for n in (priority or []) if n in names]
        order += [n for n in names if n not in order]
        # (origin, folder) highest priority first
        self._layers = [(OVERWRITE, os.path.join(self.root, "overwrite"))]
        self._layers += [(n, os.path.join(mods_dir, n)) for n in reversed(order)]
        self._layers.append((GAME, os.path.join(self.root, "game")))
        self._files: dict[str, list[FileCopy]] = {}
        self._dirs: dict[str, dict[str, str]] = {}
        for origin, base in self._layers:
            for dirpath, dirnames, filenames in os.walk(base):
                rel = norm(os.path.relpath(dirpath, base)) if dirpath != base else ""
                key = rel.casefold() if rel != "." else ""
                bucket = self._dirs.setdefault(key, {})
                for d in dirnames:
                    bucket.setdefault(d.casefold(), d)
                for fn in filenames:
                    vpath = f"{rel}/{fn}" if key else fn
                    self._files.setdefault(vpath.casefold(), []).append(
                        FileCopy(os.path.join(dirpath, fn), origin)
                    )

    def plugin_files(self, declaring: str) -> PluginFiles:
        """Fixtures supply active order explicitly. The parser checks MAST."""
        for i, name in enumerate(self.load_order):
            if name.casefold() == declaring.casefold():
                return [(p, self.origins(p)) for p in self.load_order[i:]]
        return []

    def list_dirs(self, vfs_dir: str) -> list[str]:
        return sorted(self._dirs.get(norm(vfs_dir).casefold(), {}).values(), key=str.casefold)

    def find(self, vfs_dir: str, pattern: str) -> list[str]:
        prefix = norm(vfs_dir).casefold()
        out = []
        for key, copies in self._files.items():
            head, _, name = key.rpartition("/")
            if head == prefix and fnmatch.fnmatch(name, pattern.casefold()):
                real_name = os.path.basename(copies[0].real_path)
                out.append(f"{norm(vfs_dir)}/{real_name}" if prefix else real_name)
        return sorted(out, key=str.casefold)

    def origins(self, vfs_path: str) -> list[FileCopy]:
        return list(self._files.get(norm(vfs_path).casefold(), []))

    def overwrite_root(self) -> str:
        return os.path.join(self.root, "overwrite")

    def mods_root(self) -> str:
        return os.path.join(self.root, "mods")

    def custom_controlmap(self) -> str:
        path = os.path.join(self.root, "custom", "ControlMap_Custom.txt")
        return path if os.path.isfile(path) else ""

    def root_files(self, name: str) -> list[FileCopy]:
        out = []
        for origin, base in self._layers[:-1]:  # Overwrite, then mods high to low
            path = _find_ci(os.path.join(base, ROOT_BUILDER_DIR), name)
            if path:
                out.append(FileCopy(path, origin))
        path = _find_ci(os.path.join(self.root, "gameroot"), name)
        if path:
            out.append(FileCopy(path, GAME_ROOT))
        return out


def profile_saves(organizer, profile: str) -> list[str]:
    """List this profile's ESS files on the MO2 thread, newest first."""
    active = organizer.profile()
    if active.name() != profile:
        raise ValueError("Profile changed. Reopen Keybind Manager.")
    if active.localSavesEnabled():
        folder = os.path.join(active.absolutePath(), "saves")
    else:
        folder = organizer.managedGame().savesDirectory().absolutePath()
    if not folder:
        return []
    try:
        entries = os.scandir(folder)
    except FileNotFoundError:
        return []
    with entries:
        saves = [
            (entry.stat().st_mtime_ns, entry.path)
            for entry in entries
            if entry.name.lower().endswith(".ess") and entry.is_file()
        ]
    return [path for _, path in sorted(saves, reverse=True)]


class OrganizerVfs:
    """``Vfs`` over a live ``mobase.IOrganizer`` (duck-typed; no import).

    Origins are ordered by mod priority rather than trusting the order
    ``getFileOrigins`` returns (plan risk: confirm in MO2 during M3).
    """

    def __init__(self, organizer):
        self._org = organizer

    def plugin_files(self, declaring: str) -> PluginFiles:
        """Only snapshot possible winners, even on large profiles."""
        plugins = self._org.pluginList()
        key = declaring.casefold()
        names = plugins.pluginNames()
        actual = next((n for n in names if n.casefold() == key), None)
        if actual is None:
            return []
        start = plugins.loadOrder(actual)
        if start < 0:
            return []
        candidates = []
        for name in names:
            if not name.casefold().endswith((".esp", ".esm", ".esl")):
                continue
            order = plugins.loadOrder(name)
            if order < start:
                continue
            if name.casefold() == key or any(m.casefold() == key for m in plugins.masters(name)):
                candidates.append((order, name))
        return [(n, self.origins(n)) for _, n in sorted(candidates)]

    def list_dirs(self, vfs_dir: str) -> list[str]:
        return sorted(self._org.listDirectories(norm(vfs_dir)), key=str.casefold)

    def find(self, vfs_dir: str, pattern: str) -> list[str]:
        base = norm(vfs_dir)
        names = {os.path.basename(p) for p in self._org.findFiles(base, pattern)}
        return sorted((f"{base}/{n}" for n in names), key=str.casefold)

    def _priority(self, origin: str) -> float:
        if origin.casefold() == "overwrite":
            return float("inf")
        if origin.casefold() == "data":
            return float("-inf")
        return self._org.modList().priority(origin)

    def _copy(self, origin: str, vfs_path: str) -> FileCopy:
        rel = vfs_path.replace("/", os.sep)
        if origin.casefold() == "overwrite":
            return FileCopy(os.path.join(self._org.overwritePath(), rel), OVERWRITE)
        if origin.casefold() == "data":
            game = self._org.managedGame().dataDirectory().absolutePath()
            return FileCopy(os.path.join(game, rel), GAME)
        mod_list = self._org.modList()
        mod = mod_list.getMod(origin)
        base = mod.absolutePath() if mod else os.path.join(self._org.modsPath(), origin)
        return FileCopy(os.path.join(base, rel), mod_list.displayName(origin))

    def origins(self, vfs_path: str) -> list[FileCopy]:
        path = norm(vfs_path)
        names = sorted(self._org.getFileOrigins(path), key=self._priority, reverse=True)
        return [self._copy(n, path) for n in names]

    def overwrite_root(self) -> str:
        return self._org.overwritePath()

    def mods_root(self) -> str:
        return self._org.modsPath()

    def custom_controlmap(self) -> str:
        # In-game remaps are written outside Data and the VFS. The folder is
        # unconfirmed: most likely Documents\My Games\Skyrim Special Edition,
        # else the game folder. The first one that has the file wins.
        game = self._org.managedGame()
        for folder in (game.documentsDirectory(), game.gameDirectory()):
            path = os.path.join(folder.absolutePath(), "ControlMap_Custom.txt")
            if os.path.isfile(path):
                return path
        return ""

    def root_files(self, name: str) -> list[FileCopy]:
        mod_list = self._org.modList()
        out = []
        path = _find_ci(os.path.join(self._org.overwritePath(), ROOT_BUILDER_DIR), name)
        if path:
            out.append(FileCopy(path, OVERWRITE))
        for mod in reversed(mod_list.allModsByProfilePriority()):  # highest first
            if not mod_list.state(mod) & MOD_ACTIVE:
                continue
            entry = mod_list.getMod(mod)
            base = entry.absolutePath() if entry else os.path.join(self._org.modsPath(), mod)
            path = _find_ci(os.path.join(base, ROOT_BUILDER_DIR), name)
            if path:
                out.append(FileCopy(path, mod_list.displayName(mod)))
        game = self._org.managedGame().gameDirectory().absolutePath()
        path = _find_ci(game, name)
        if path:
            out.append(FileCopy(path, GAME_ROOT))
        return out
