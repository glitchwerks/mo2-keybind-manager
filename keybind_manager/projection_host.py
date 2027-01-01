"""Local desktop request validation for a single authoritative visible scan.

The host owns this mapping and its lifecycle. Handles are sent only to the
connected desktop renderer; the portable projection never contains them.
The caller checks a resolved request against its active host before using
asynchronous results. This module neither dispatches nor performs native actions.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from secrets import token_urlsafe
from typing import Literal, TypedDict

from .model import Keybind, ScanResult, SourceRef

Operation = Literal["inspect", "openSource", "copyPath", "showFolder", "setContext"]
_OPERATIONS: tuple[Operation, ...] = (
    "inspect",
    "openSource",
    "copyPath",
    "showFolder",
    "setContext",
)
_SOURCE_OPERATIONS = ("openSource", "copyPath", "showFolder")
_REQUEST_FIELDS = {
    "session",
    "profile",
    "saveRevision",
    "generation",
    "requestId",
    "operation",
    "rowHandle",
}


class HostRequestError(ValueError):
    """The desktop request cannot be resolved against this host projection."""


@dataclass(frozen=True)
class HostStamp:
    """Identity of one desktop scan, including an empty revision for profile mode."""

    session: str
    profile: str
    save_revision: str
    generation: int

    def __post_init__(self) -> None:
        if (
            not isinstance(self.session, str)
            or not self.session.strip()
            or not isinstance(self.profile, str)
            or not self.profile.strip()
            or not isinstance(self.save_revision, str)
            or type(self.generation) is not int
            or not 0 <= self.generation <= 2**53 - 1  # JavaScript safe integer
        ):
            raise ValueError("Invalid desktop projection identity")

    def wire(self) -> dict[str, str | int]:
        """Return the exact stamp fields which a desktop request must echo."""
        return {
            "session": self.session,
            "profile": self.profile,
            "saveRevision": self.save_revision,
            "generation": self.generation,
        }


class SourceHandle(TypedDict):
    sourceHandle: str
    canOpen: bool
    canLocate: bool


class RowHandles(TypedDict):
    rowHandle: str
    sourceHandles: list[SourceHandle]


@dataclass(frozen=True)
class ResolvedRequest:
    """Validated desktop request with trusted objects, for host-local use only."""

    stamp: HostStamp
    request_id: str
    operation: Operation
    row: Keybind = field(repr=False)
    source: SourceRef | None = field(repr=False)
    _owner: object = field(repr=False)


@dataclass(frozen=True)
class _Row:
    bind: Keybind
    sources: dict[str, SourceRef]


class HostProjection:
    """Resolve opaque desktop handles scoped to one visible scan generation."""

    def __init__(self, stamp: HostStamp, visible_result: ScanResult) -> None:
        self._stamp = stamp
        self._owner = object()
        self._closed = False
        self._rows: dict[str, _Row] = {}
        ids: set[int] = set()
        for bind in visible_result.binds:
            if bind.id in ids:
                raise ValueError("Duplicate visible row identity")
            ids.add(bind.id)
            self._rows[token_urlsafe(24)] = _Row(
                bind,
                {token_urlsafe(24): source for source in (bind.source, *bind.layers)},
            )

    @property
    def capabilities(self) -> tuple[Operation, ...]:
        """Advertise only operations supported by the current desktop instance."""
        return () if self._closed else _OPERATIONS

    def handles(self) -> dict[int, RowHandles]:
        """Return a fresh desktop-only catalog keyed by visible generation row IDs.

        Source handles match the order of the winning source followed by its layers.
        The catalog contains no source paths or values.
        """
        return {
            row.bind.id: {
                "rowHandle": token,
                "sourceHandles": [
                    {
                        "sourceHandle": source_token,
                        "canOpen": source.can_open,
                        "canLocate": bool(source.real_path),
                    }
                    for source_token, source in row.sources.items()
                ],
            }
            for token, row in self._rows.items()
        }

    def resolve(self, request: object) -> ResolvedRequest:
        """Validate the wire envelope and resolve only current trusted objects."""
        if self._closed:
            raise HostRequestError("Desktop projection closed")
        if not isinstance(request, dict):
            raise HostRequestError("Invalid desktop request")

        operation = request.get("operation")
        if operation not in _OPERATIONS:
            raise HostRequestError("Unsupported desktop operation")
        fields = (
            _REQUEST_FIELDS | {"sourceHandle"}
            if operation in _SOURCE_OPERATIONS
            else _REQUEST_FIELDS
        )
        if request.keys() != fields:
            raise HostRequestError("Invalid desktop request fields")
        for key, value in self._stamp.wire().items():
            if type(request[key]) is not type(value) or request[key] != value:
                raise HostRequestError("Desktop projection identity changed")

        request_id = request["requestId"]
        row_token = request["rowHandle"]
        if not isinstance(request_id, str) or not request_id.strip():
            raise HostRequestError("Invalid desktop request ID")
        if not isinstance(row_token, str) or row_token not in self._rows:
            raise HostRequestError("Unknown desktop row handle")

        row = self._rows[row_token]
        source = None
        if operation in _SOURCE_OPERATIONS:
            source_token = request["sourceHandle"]
            if not isinstance(source_token, str) or source_token not in row.sources:
                raise HostRequestError("Unknown desktop source handle")
            source = row.sources[source_token]
            if not source.real_path or (operation == "openSource" and not source.can_open):
                raise HostRequestError("Source cannot be accessed")
        return ResolvedRequest(self._stamp, request_id, operation, row.bind, source, self._owner)

    def accepts(self, request: ResolvedRequest) -> bool:
        """Check a resolved request against the active host before using its result."""
        return not self._closed and request._owner is self._owner and request.stamp == self._stamp

    def close(self) -> None:
        """Invalidate all handles and in-flight requests when leaving this scan."""
        self._closed = True
        self._rows.clear()
