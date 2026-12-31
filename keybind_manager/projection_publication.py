"""Prepare paired v1.8 and v2 viewer publications during migration."""

from collections.abc import Callable, Collection
from pathlib import Path
from uuid import uuid4

from . import projection, viewer
from .model import ScanResult

EXPORT = projection.EXPORT


def publication_pair(
    result: ScanResult,
    profile: str,
    generation: int,
    *,
    hidden: Collection[str] = (),
    hidden_mods: Collection[str] = (),
    assume_defaults: bool = False,
    save: str = "",
    notice: str = "",
) -> tuple[dict, dict]:
    """Build two compatible snapshots from the same immutable analysis result.

    The legacy file remains schema 2 and carries one optional pairing marker,
    which the released viewer ignores. Neither publication grants host access.
    """
    legacy = viewer.payload(
        result, profile, hidden, hidden_mods=hidden_mods, save=save, notice=notice
    )
    current = projection.payload(
        result,
        profile,
        generation,
        hidden=hidden,
        hidden_mods=hidden_mods,
        assume_defaults=assume_defaults,
        save=save,
        notice=notice,
        generated_utc=legacy["generatedUtc"],
    )
    marker = uuid4().hex
    legacy["publicationId"] = current["publicationId"] = marker
    return legacy, current


def publish_pair(
    root: Path,
    result: ScanResult,
    profile: str,
    generation: int,
    *,
    hidden: Collection[str] = (),
    hidden_mods: Collection[str] = (),
    assume_defaults: bool = False,
    save: str = "",
    notice: str = "",
    validate: Callable[[], None] | None = None,
) -> None:
    """Publish the new file first, then replace the legacy compatibility file.

    The compatibility file is the commit marker. If interrupted between the
    replacements, a new consumer can still use the valid legacy snapshot.
    Native launch, save-choice and failure handling remain host integrations.
    """
    legacy, current = publication_pair(
        result,
        profile,
        generation,
        hidden=hidden,
        hidden_mods=hidden_mods,
        assume_defaults=assume_defaults,
        save=save,
        notice=notice,
    )
    viewer.publish(root / EXPORT, current, validate=validate)
    viewer.publish(root / viewer.EXPORT, legacy, validate=validate)
