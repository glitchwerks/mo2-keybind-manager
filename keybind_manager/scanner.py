"""Run every parser over a Vfs, drop library mods, and find conflicts.

Qt-free; the dialog runs ``scan`` on a worker thread over a VFS snapshot.
"""
from __future__ import annotations

import dataclasses
import json
import os
import re

from . import conflicts
from .model import ScanResult
from .parsers import PARSERS

FRAMEWORKS = os.path.join(os.path.dirname(__file__), "rules", "frameworks.json")


def _norm(name: str) -> str:
    return re.sub(r"[^a-z0-9]", "", name.casefold())


def load_frameworks(path: str = FRAMEWORKS) -> list[tuple[str, list[str]]]:
    """(display name, normalized match tokens) for each library mod."""
    with open(path, encoding="utf-8") as fp:
        data = json.load(fp)
    return [(m["name"], [_norm(t) for t in m.get("match", [m["name"]])])
            for m in data["mods"]]


def framework_of(mod: str, frameworks) -> str | None:
    key = _norm(mod)
    for name, tokens in frameworks:
        if any(t and key.startswith(t) for t in tokens):
            return name
    return None


def scan(vfs, parsers=None, frameworks=None) -> ScanResult:
    parsers = PARSERS if parsers is None else parsers
    frameworks = load_frameworks() if frameworks is None else frameworks
    binds, warnings, cant_read = [], [], []
    skipped: dict[str, int] = {}
    for parser in parsers:
        try:
            result = parser.parse(vfs)
        except Exception as exc:  # noqa: BLE001 - one bad parser must not sink the scan
            warnings.append(f"{parser.name}: failed ({exc!r})")
            continue
        warnings.extend(result.warnings)
        for b in result.binds:
            lib = framework_of(b.mod, frameworks)
            if lib:
                skipped[lib] = skipped.get(lib, 0) + 1
            else:
                binds.append(b)
        cant_read.extend(c for c in result.cant_read if not framework_of(c.mod, frameworks))
    binds = [dataclasses.replace(b, id=i) for i, b in enumerate(binds, start=1)]
    findings = conflicts.find(binds)
    return ScanResult(binds, findings, conflicts.by_bind(findings), warnings, cant_read,
                      skipped)
