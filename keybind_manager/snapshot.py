"""A frozen copy of the VFS lookups the parsers make, for the worker thread.

MO2's organizer is only called on the UI thread: ``capture`` asks it for
every file in the folders the parsers read (with all copies, winner first)
and returns a ``SnapshotVfs``. Parsing and the conflict engine then run on a
worker thread against that plain object; file contents are read there from
the real paths, which needs no MO2 call.

A parser that asks for a folder the snapshot did not capture gets an empty
answer and the path is recorded in ``misses``; the scanner reports misses as
a warning and the tests require none, so adding a parser that reads a new
folder means adding it here.
"""

from __future__ import annotations

import fnmatch

from .parsers import enb, plugin_defaults, reshade
from .parsers.mcm_common import CONFIG_ROOT
from .vfs import (
    FileCopy,
    PluginFiles,
    Vfs,
    lookup_archive_copies,
    lookup_archive_files,
    lookup_data_file,
    norm,
    read_error,
)

# (folder, pattern): files directly in the folder whose every copy is kept.
FOLDERS = (
    ("MCM/Settings", "*"),
    ("Interface/Translations", "*.txt"),
    ("Interface/Controls/PC", "*"),
    ("SKSE/Plugins", "*"),
    ("SKSE/Plugins/SkyrimNet/config", "Hotkey.yaml"),
    ("Scripts", "*.pex"),
)
# Folders whose subfolder names are kept; each subfolder's files are kept too.
TREES = (CONFIG_ROOT,)
ROOT_FILES = (enb.FILE, reshade.FILE)


class SnapshotVfs:
    """``Vfs`` over captured lookups; never calls MO2."""

    def __init__(
        self,
        files: dict[str, list[FileCopy]],
        names: dict[str, str],
        dirs: dict[str, list[str]],
        covered: set[str],
        roots: dict[str, list[FileCopy]],
        overwrite: str,
        mods: str,
        custom: str,
    ):
        self._files = files  # casefolded VFS path -> copies, winner first
        self._names = names  # casefolded VFS path -> path as MO2 spells it
        self._dirs = dirs  # casefolded folder -> subfolder names
        self._covered = covered  # casefolded folders whose files were captured
        self._roots = roots  # casefolded game-folder file name -> copies
        self._overwrite = overwrite
        self._mods = mods
        self._custom = custom
        self.misses: set[str] = set()
        self.plugins: dict[str, PluginFiles] = {}
        self.plugin_rules = plugin_defaults.load_rules()
        self.plugin_errors: dict[str, str] = {}
        self._data_layers: list[FileCopy] | None = None
        self._archive_names: tuple[str, ...] | None = None
        self._save_source_errors: dict[str, str] = {}

    def plugin_files(self, declaring: str) -> PluginFiles:
        """Return the captured load order without calling the organizer."""
        if declaring in self.plugin_errors:
            raise ValueError(self.plugin_errors[declaring])
        return self.plugins[declaring]

    def _check(self, folder: str, what: str):
        if folder not in self._covered:
            self.misses.add(what)

    def list_dirs(self, vfs_dir: str) -> list[str]:
        key = norm(vfs_dir).casefold()
        if key not in self._dirs:
            self.misses.add(f"list_dirs({vfs_dir})")
        return list(self._dirs.get(key, []))

    def find(self, vfs_dir: str, pattern: str) -> list[str]:
        folder = norm(vfs_dir).casefold()
        self._check(folder, f"find({vfs_dir}, {pattern})")
        out = []
        for key, name in self._names.items():
            head, _, base = key.rpartition("/")
            if head == folder and fnmatch.fnmatch(base, pattern.casefold()):
                out.append(name)
        return sorted(out, key=str.casefold)

    def origins(self, vfs_path: str) -> list[FileCopy]:
        key = norm(vfs_path).casefold()
        self._check(key.rpartition("/")[0], f"origins({vfs_path})")
        return list(self._files.get(key, []))

    def overwrite_root(self) -> str:
        return self._overwrite

    def mods_root(self) -> str:
        return self._mods

    def custom_controlmap(self) -> str:
        return self._custom

    def root_files(self, name: str) -> list[FileCopy]:
        key = name.casefold()
        if key not in self._roots:
            self.misses.add(f"root_files({name})")
        return list(self._roots.get(key, []))

    def data_layers(self) -> list[FileCopy]:
        """Return only the physical Data roots captured on the organizer thread."""
        if "data_layers" in self._save_source_errors:
            raise ValueError(self._save_source_errors["data_layers"])
        if self._data_layers is None:
            self.misses.add("data_layers()")
            raise ValueError("Data layers not captured")
        return list(self._data_layers)

    def data_file(self, vfs_path: str) -> list[FileCopy]:
        return lookup_data_file(self.data_layers(), vfs_path)

    def archive_names(self) -> tuple[str, ...]:
        if "archive_names" in self._save_source_errors:
            raise ValueError(self._save_source_errors["archive_names"])
        if self._archive_names is None:
            self.misses.add("archive_names()")
            raise ValueError("Active BSA manifest not captured")
        return self._archive_names

    def archive_files(self) -> list[FileCopy]:
        return lookup_archive_files(self.data_layers(), self.archive_names())

    def archive_copies(self) -> list[list[FileCopy]]:
        return lookup_archive_copies(self.data_layers(), self.archive_names())


def capture(vfs: Vfs, *, include_save_sources: bool = False) -> SnapshotVfs:
    """Ask ``vfs`` (on its own thread) for everything the parsers read."""
    files: dict[str, list[FileCopy]] = {}
    names: dict[str, str] = {}
    dirs: dict[str, list[str]] = {}
    covered: set[str] = set()

    def grab(folder: str, pattern: str):
        covered.add(folder.casefold())
        for path in vfs.find(folder, pattern):
            key = norm(path).casefold()
            names[key] = norm(path)
            files[key] = vfs.origins(path)

    for tree in TREES:
        subs = vfs.list_dirs(tree)
        dirs[tree.casefold()] = subs
        for sub in subs:
            grab(f"{tree}/{sub}", "*")
    for folder, pattern in FOLDERS:
        grab(folder, pattern)
    roots = {name.casefold(): vfs.root_files(name) for name in ROOT_FILES}
    snap = SnapshotVfs(
        files,
        names,
        dirs,
        covered,
        roots,
        vfs.overwrite_root(),
        vfs.mods_root(),
        vfs.custom_controlmap(),
    )
    rules, _ = snap.plugin_rules
    for name in {rule.plugin for rule in rules}:
        try:
            snap.plugins[name] = vfs.plugin_files(name)
        except Exception as exc:  # Keep unrelated sources available.
            snap.plugin_errors[name] = read_error(exc)
    if include_save_sources:
        # Only copy active layer roots and the declared archive names. The worker
        # resolves physical BSA winners and exact JSON paths from these records.
        try:
            snap._data_layers = list(vfs.data_layers())
        except Exception as exc:  # Keep unrelated sources available.
            snap._save_source_errors["data_layers"] = read_error(exc)
        try:
            snap._archive_names = tuple(vfs.archive_names())
        except Exception as exc:  # Keep loose Data evidence available.
            snap._save_source_errors["archive_names"] = read_error(exc)
    return snap
