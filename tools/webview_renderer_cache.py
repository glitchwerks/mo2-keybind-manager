"""Prepare a verified, co-located WebEngine renderer from an installed runtime."""

import hashlib
import json
import ntpath
import os
import re
import shutil
import stat
import tempfile
from pathlib import Path, PureWindowsPath


class RendererCacheError(RuntimeError):
    """The renderer layout or cache failed identity validation."""


def _reserved_windows_name(part: str) -> bool:
    """Support the Windows name check across the Python 3.11+ baseline."""
    if hasattr(ntpath, "isreserved"):
        return ntpath.isreserved(part)
    return PureWindowsPath(part).is_reserved()


def _check_path_parts(sources: dict[str, Path]) -> None:
    """Reject unsafe and ambiguous names in the Windows renderer layout."""
    if not sources:
        raise RendererCacheError("Renderer cache requires source files")
    names: dict[str, tuple[str, bool]] = {}
    for name in sources:
        parts = name.split("/")
        for part in parts:
            if (
                not re.fullmatch(r"[A-Za-z0-9_-][A-Za-z0-9_.-]*", part)
                or part.endswith(".")
                or _reserved_windows_name(part)
            ):
                raise RendererCacheError(f"Unsafe renderer relative path: {name}")
        for index in range(1, len(parts) + 1):
            prefix = "/".join(parts[:index])
            entry = (prefix, index == len(parts))
            existing = names.setdefault(prefix.casefold(), entry)
            if existing != entry:
                raise RendererCacheError(f"Conflicting renderer relative path: {name}")


def _plain_stat(path: Path, *, directory: bool) -> os.stat_result:
    """Check an entry without following symbolic links or Windows reparse points."""
    info = path.lstat()
    reparse = getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT
    expected_kind = stat.S_ISDIR if directory else stat.S_ISREG
    if reparse or not expected_kind(info.st_mode) or (not directory and info.st_nlink != 1):
        raise RendererCacheError(f"Unexpected renderer cache entry: {path.name}")
    return info


def _check_directory(path: Path, *, create: bool = False) -> None:
    """Validate the full directory chain, creating missing directories only when requested."""
    if ".." in path.parts:
        raise RendererCacheError("Renderer directory path contains traversal")
    for directory in (*reversed(path.parents), path):
        try:
            _plain_stat(directory, directory=True)
        except FileNotFoundError:
            if not create:
                raise RendererCacheError(f"Missing renderer directory: {directory.name}") from None
            directory.mkdir(exist_ok=True)
            _plain_stat(directory, directory=True)


def _sha256(path: Path) -> str:
    """Hash one ordinary file and reject changes during the read."""
    _check_directory(path.parent)
    try:
        initial = _plain_stat(path, directory=False)
        with path.open("rb") as stream:
            opened = os.fstat(stream.fileno())
            digest = hashlib.file_digest(stream, "sha256").hexdigest()
            read_state = os.fstat(stream.fileno())
        final = _plain_stat(path, directory=False)
    except FileNotFoundError:
        raise RendererCacheError(f"Missing renderer file: {path.name}") from None
    if any(
        not os.path.samestat(initial, info)
        or initial.st_size != info.st_size
        or initial.st_mtime_ns != info.st_mtime_ns
        for info in (opened, read_state, final)
    ):
        raise RendererCacheError(f"Renderer file changed while hashing: {path.name}")
    return digest


def _verify_layout(folder: Path, manifest: dict[str, str]) -> None:
    """Require exactly the manifest's ordinary files and their parent directories."""
    _check_directory(folder)
    directories = {
        parent.as_posix()
        for name in manifest
        for parent in Path(name).parents
        if parent != Path(".")
    }
    pending = [folder]
    found = set()
    while pending:
        for path in pending.pop().iterdir():
            relative = path.relative_to(folder).as_posix()
            if relative in directories:
                _plain_stat(path, directory=True)
                pending.append(path)
            elif relative in manifest and _sha256(path) == manifest[relative]:
                found.add(relative)
            else:
                raise RendererCacheError(f"Unexpected or changed renderer entry: {relative}")
    if found != set(manifest):
        raise RendererCacheError("Renderer cache files are missing")


def _exists(path: Path) -> bool:
    """Detect an existing layout, including a broken symbolic link."""
    try:
        path.lstat()
    except FileNotFoundError:
        return False
    return True


def _verify_sources(sources: dict[str, Path], manifest: dict[str, str]) -> None:
    """Reject a source runtime that changed while the cache was checked or staged."""
    if {name: _sha256(path) for name, path in sources.items()} != manifest:
        raise RendererCacheError("Installed renderer files changed during cache preparation")


def prepare_renderer_cache(
    cache_root: Path, sources: dict[str, Path]
) -> tuple[Path, dict[str, str], bool]:
    """Stage or reuse an exact native renderer layout identified by its file manifest.

    The cache is local to the caller and the source runtime files are read-only.
    A corrupted entry is rejected instead of repaired or replaced. Publication is
    an atomic directory rename from an owned temporary sibling. A concurrent
    publisher of the identical layout may be reused after validation.
    """
    _check_path_parts(sources)
    sources = {name: path.absolute() for name, path in sources.items()}
    manifest = {name: _sha256(path) for name, path in sources.items()}
    fingerprint = hashlib.sha256(
        json.dumps(manifest, sort_keys=True, separators=(",", ":")).encode("utf-8")
    ).hexdigest()
    cache_root = cache_root.absolute()
    _check_directory(cache_root, create=True)
    target = cache_root / f"renderer-{fingerprint}"

    if _exists(target):
        _verify_layout(target, manifest)
        _verify_sources(sources, manifest)
        return target, manifest, True

    with tempfile.TemporaryDirectory(prefix=".renderer-stage-", dir=cache_root) as temporary:
        stage = Path(temporary)
        for name, source in sources.items():
            destination = stage / name
            destination.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(source, destination)
        _verify_layout(stage, manifest)
        _verify_sources(sources, manifest)
        if _exists(target):
            _verify_layout(target, manifest)
            _verify_sources(sources, manifest)
            return target, manifest, True
        try:
            stage.rename(target)
        except OSError:
            if not _exists(target):
                raise
            _verify_layout(target, manifest)
            _verify_sources(sources, manifest)
            return target, manifest, True
        _verify_layout(target, manifest)
    return target, manifest, False
