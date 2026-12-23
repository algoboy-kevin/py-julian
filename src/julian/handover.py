"""Recording a refreshed Handover in the manifest (PRD §6.3, §8).

The ``[handover]`` table is the one governed role of a Document: *current* when
it was updated after the newest run and names the latest Release as
``fresh_against``. :func:`julian.readme.handover_freshness` is the rule that
reads it; :func:`touch` is the write path, and it resolves the latest Release
through the same :func:`julian.readme.latest_release_id`, so the verb records
exactly what the check demands.

The note itself is the author's to refresh: this module rewrites the manifest's
freshness record and nothing else — no prose, no digest, no git state.
"""

from __future__ import annotations

import datetime as _dt
from pathlib import Path
from typing import Any

from julian import manifest, readme
from julian.model import Diagnostic

__all__ = ["MANIFEST_NAME", "STAMP_FORMAT", "touch"]

MANIFEST_NAME = "RESEARCH.toml"

#: ``[handover] updated`` is written as a UTC instant, so it can postdate a run
#: recorded on the same day (PRD §6.3: *current* is after the latest run).
STAMP_FORMAT = "%Y-%m-%dT%H:%M:%SZ"


def _text(value: Any) -> str:
    """Return ``value`` as a stripped string (``tomlkit`` items included)."""
    if value is None:
        return ""
    unwrap = getattr(value, "unwrap", None)
    if callable(unwrap):
        value = unwrap()
    return str(value).strip()


def _declared_releases(document: Any) -> list[str]:
    entries = document.get("release")
    if not isinstance(entries, (list, tuple)):
        return []
    return [
        _text(entry.get("id"))
        for entry in entries
        if hasattr(entry, "get") and _text(entry.get("id"))
    ]


def _handover_document_id(document: Any) -> str:
    for entry in document.get("document", []) or []:
        if hasattr(entry, "get") and _text(entry.get("role")) == "handover":
            return _text(entry.get("id"))
    return ""


def _mark_document_current(document: Any, document_id: str) -> None:
    for entry in document.get("document", []) or []:
        if not hasattr(entry, "get"):
            continue
        if _text(entry.get("role")) != "handover" and _text(entry.get("id")) != document_id:
            continue
        entry["state"] = "current"
        return


def _unknown_release(against: str, declared: list[str]) -> Diagnostic:
    known = ", ".join(declared) if declared else "none declared"
    return Diagnostic(
        "HANDOVER.UNKNOWN_RELEASE",
        "error",
        subject=against,
        hint=(
            f"--against names {against!r}, which the manifest does not declare as a"
            f" Release ({known}); record the Handover against a Release that exists"
            " (PRD §8)"
        ),
    )


def touch(
    root: str | Path, *, against: str = ""
) -> tuple[dict[str, str], list[Diagnostic]]:
    """Record the Handover as refreshed now (UTC), fresh against a Release.

    Returns ``({"updated": …, "fresh_against": …}, diagnostics)``; the record is
    empty and the manifest untouched when refused. A refusal is a manifest the
    shape rules reject, or ``against`` naming a Release the manifest does not
    declare (``HANDOVER.UNKNOWN_RELEASE``). Without ``against`` the Handover is
    recorded against the latest Release, the one the gate requires; with no
    Release declared at all ``fresh_against`` is empty and ``updated`` still
    moves. Diagnostics after a write are warnings: the recorded moment can only
    be stale against a run whose ``recorded`` is later than this clock.
    """
    base = Path(root)
    document, problems = manifest.load(base / MANIFEST_NAME)
    if document is None:
        return {}, problems
    shape_errors = [
        diagnostic
        for diagnostic in manifest.validate_shape(document)
        if diagnostic.is_error
    ]
    if shape_errors:
        return {}, shape_errors

    declared = _declared_releases(document)
    chosen = _text(against)
    if chosen and chosen not in declared:
        return {}, [_unknown_release(chosen, declared)]
    if not chosen:
        chosen = readme.latest_release_id(document)

    updated = _dt.datetime.now(_dt.timezone.utc).strftime(STAMP_FORMAT)
    table = document.get("handover")
    document_id = _text(table.get("document")) if hasattr(table, "get") else ""
    if not document_id:
        document_id = _handover_document_id(document)
    if document_id:
        manifest.set_value(document, "handover.document", document_id)
    manifest.set_value(document, "handover.updated", updated)
    manifest.set_value(document, "handover.fresh_against", chosen)
    manifest.set_value(document, "handover.state", "current")
    if document_id:
        _mark_document_current(document, document_id)
    manifest.dump(document, base / MANIFEST_NAME)

    record = {"updated": updated, "fresh_against": chosen}
    return record, readme.handover_freshness(base, document, "")
