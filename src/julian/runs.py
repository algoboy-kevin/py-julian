"""The run index and the run rules ``check``/``doctor`` read (PRD §6.3, §6.4).

``runs/<id>/manifest.toml`` is an immutable record written once when a run is
recorded (PRD §8). This module is read-only: :func:`discover` lists the run ids,
:func:`index` parses each manifest through :func:`julian.manifest.read_run_manifest`,
and :func:`staleness` reports the conditions a run can be in that make it
useless as evidence — a recorded run nobody has touched for a day, a run that
died, a confirmatory run from a dirty tree or without a frozen claim, and a
verification run that does not name exactly one known source run.

Nothing here raises. A missing ``runs/`` directory is an empty index, an
unreadable manifest is a diagnostic from :mod:`julian.manifest`, and a broken
run is a diagnostic rather than an exception, because ``check`` collects every
problem in a pass instead of stopping at the first one.

Severities follow PRD §6.4, which lists what must fail closed:

* ``RUN.DIRTY_TREE`` and ``RUN.NO_CLAIM`` are errors — a confirmatory run from a
  dirty tree, or against no claim revision, is not evidence (§6.4 rules 3-4).
* ``RUN.BAD_VERIFIES`` is an error — verification binds to exactly one source
  run (§6.3), so a dangling ``verifies`` is a broken lineage edge.
* ``RUN.DEAD`` is a warning — a failed or incomplete run is a legitimate thing
  to keep on the record; it simply cannot support a Finding (§6.4 rule 2).
* ``RUN.STALE`` is a warning — a ``recorded`` run whose manifest has not changed
  for 24 h is a nudge to record the outcome, not a validation failure.
"""

from __future__ import annotations

import datetime as _dt
from pathlib import Path
from typing import Any

from julian.manifest import read_run_manifest
from julian.model import Diagnostic

__all__ = [
    "RUNS_DIR",
    "RUN_MANIFEST",
    "STALE_AFTER_HOURS",
    "DEAD_STATES",
    "discover",
    "index",
    "run_manifest_path",
    "staleness",
]

#: Where immutable run records live, one directory per run id (PRD §8).
RUNS_DIR = "runs"

#: The file name inside each run directory.
RUN_MANIFEST = "manifest.toml"

#: A ``recorded`` run older than this is reported stale.
STALE_AFTER_HOURS = 24

#: Run states that can never support a Finding (PRD §6.4 rule 2).
DEAD_STATES = ("failed", "incomplete")


def _runs_dir(root: str | Path) -> Path:
    """Return ``<root>/runs`` without touching the filesystem."""
    return Path(root) / RUNS_DIR


def run_manifest_path(root: str | Path, run_id: str) -> Path:
    """Return the manifest path of ``run_id`` under ``root``."""
    return _runs_dir(root) / run_id / RUN_MANIFEST


def discover(root: str | Path) -> list[str]:
    """Return the sorted run ids that have a ``runs/<id>/manifest.toml``.

    A missing or unreadable ``runs/`` directory yields an empty list: an
    exploratory thesis with no run yet is a legal state, not an error.
    """
    base = _runs_dir(root)
    try:
        entries = sorted(base.iterdir(), key=lambda path: path.name)
    except OSError:
        return []
    found: list[str] = []
    for entry in entries:
        try:
            if entry.is_dir() and (entry / RUN_MANIFEST).is_file():
                found.append(entry.name)
        except OSError:
            continue
    return found


def index(root: str | Path) -> tuple[dict[str, dict[str, Any]], list[Diagnostic]]:
    """Parse every run manifest under ``root``.

    Returns ``({run id: document}, diagnostics)`` in sorted id order. Each
    document is exactly what :func:`julian.manifest.read_run_manifest` returns —
    a plain ``tomllib`` mapping, so callers read ``doc["state"]`` and friends.
    An unreadable manifest is reported once, with the diagnostic
    ``julian.manifest`` already produced, and is left out of the index rather
    than presented as a run with no fields. Two directories declaring the same
    ``id`` keep the first and report ``MANIFEST.DUPLICATE``.
    """
    docs: dict[str, dict[str, Any]] = {}
    sources: dict[str, str] = {}
    diagnostics: list[Diagnostic] = []
    for directory in discover(root):
        path = run_manifest_path(root, directory)
        document, problems = read_run_manifest(path)
        if problems:
            diagnostics.extend(problems)
            continue
        run_id = str(document.get("id") or directory)
        if run_id in docs:
            diagnostics.append(
                Diagnostic(
                    "MANIFEST.DUPLICATE",
                    "error",
                    subject=run_id,
                    hint=f"run id is declared by both runs/{sources[run_id]} and runs/{directory}",
                )
            )
            continue
        docs[run_id] = document
        sources[run_id] = directory
    return docs, diagnostics


def _as_moment(value: Any) -> _dt.datetime | None:
    """Return ``value`` as a timezone-aware UTC datetime, or ``None``.

    Accepts a ``datetime`` (naive is read as UTC) and an ``int``/``float``
    POSIX timestamp, so a caller can inject a clock in a test.
    """
    if value is None:
        return None
    if isinstance(value, _dt.datetime):
        moment = value
    elif isinstance(value, (int, float)):
        return _dt.datetime.fromtimestamp(float(value), tz=_dt.timezone.utc)
    else:
        return None
    if moment.tzinfo is None:
        return moment.replace(tzinfo=_dt.timezone.utc)
    return moment.astimezone(_dt.timezone.utc)


def _modified(path: Path) -> _dt.datetime | None:
    """Return the manifest's mtime as an aware UTC datetime, or ``None``."""
    try:
        return _dt.datetime.fromtimestamp(path.stat().st_mtime, tz=_dt.timezone.utc)
    except OSError:
        return None


def _hours(delta: _dt.timedelta) -> str:
    """Format an age for a hint, e.g. ``27.4 h``."""
    return f"{delta.total_seconds() / 3600:.1f} h"


def staleness(
    root: str | Path, now: _dt.datetime | float | None = None
) -> list[Diagnostic]:
    """Report the run conditions that make a run unusable as evidence.

    ``now`` is the reference instant for the 24 h rule; it defaults to the
    current UTC time and may be a ``datetime`` or a POSIX timestamp, so a test
    can backdate a manifest instead of waiting.

    Per run, in the order the rules are stated in PRD §6.3/§6.4:

    * ``RUN.STALE`` (warning) — state ``recorded`` and the manifest's mtime is
      more than :data:`STALE_AFTER_HOURS` old.
    * ``RUN.DEAD`` (warning) — state ``failed`` or ``incomplete``.
    * ``RUN.DIRTY_TREE`` (error) — a confirmatory run whose ``tree`` is not
      ``clean``.
    * ``RUN.NO_CLAIM`` (error) — a confirmatory run with an empty ``claim``.
    * ``RUN.BAD_VERIFIES`` (error) — a verification run whose ``verifies`` is
      empty or names a run this repository does not have.

    A run whose manifest cannot be parsed is reported by :func:`index` and
    skipped here. The result is sorted with errors first, so a caller can print
    it as-is.
    """
    moment = _as_moment(now) or _dt.datetime.now(_dt.timezone.utc)
    docs, diagnostics = index(root)
    known = set(docs)
    for run_id, document in docs.items():
        state = str(document.get("state") or "")
        run_class = str(document.get("class") or "")
        tree = str(document.get("tree") or "")
        claim = str(document.get("claim") or "")
        verifies = str(document.get("verifies") or "")

        if state in DEAD_STATES:
            diagnostics.append(
                Diagnostic(
                    "RUN.DEAD",
                    "warn",
                    subject=run_id,
                    hint=f"run state is {state!r}: it cannot support a Finding (PRD §6.4)",
                )
            )

        if state == "recorded":
            modified = _modified(run_manifest_path(root, run_id))
            if modified is not None:
                age = moment - modified
                if age > _dt.timedelta(hours=STALE_AFTER_HOURS):
                    diagnostics.append(
                        Diagnostic(
                            "RUN.STALE",
                            "warn",
                            subject=run_id,
                            hint=(
                                f"still recorded {_hours(age)} after its manifest was written;"
                                " record the outcome or the verification"
                            ),
                        )
                    )

        if run_class == "confirmatory":
            if tree != "clean":
                diagnostics.append(
                    Diagnostic(
                        "RUN.DIRTY_TREE",
                        "error",
                        subject=run_id,
                        hint=f"confirmatory run recorded tree {tree!r}; only a clean tree is evidence (PRD §6.4)",
                    )
                )
            if not claim.strip():
                diagnostics.append(
                    Diagnostic(
                        "RUN.NO_CLAIM",
                        "error",
                        subject=run_id,
                        hint="confirmatory run names no claim revision (PRD §6.3)",
                    )
                )

        if run_class == "verification":
            if not verifies.strip():
                diagnostics.append(
                    Diagnostic(
                        "RUN.BAD_VERIFIES",
                        "error",
                        subject=run_id,
                        hint="verification run names no source run; it binds to exactly one confirmatory run",
                    )
                )
            elif verifies not in known:
                diagnostics.append(
                    Diagnostic(
                        "RUN.BAD_VERIFIES",
                        "error",
                        subject=run_id,
                        hint=f"verifies {verifies!r}, which is not a run in this repository",
                    )
                )

    return sorted(diagnostics, key=Diagnostic.sort_key)
