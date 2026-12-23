"""Publication, retirement and reopen (PRD §6.3, §6.4 rule 7, §9, §10; S9).

Three transitions live here, and all three are *gates first, write second*:

* :func:`publish` freezes the verified graph into ``releases/<id>.json`` — the
  Thesis, the per-Claim Verdicts and tiers, the pin fingerprints, the run
  manifest digests and the README digest (PRD §10: "that artifact is the
  permanent record") — and records the same facts as a ``[[release]]`` entry in
  the one manifest. It refuses when a consumed pin is unverified, a
  Finding-cited output exists only locally, a Claim in the Release has no
  accepted Verdict, a frozen run manifest no longer hashes to what an earlier
  Release recorded, the README is not at the concluded stage or cites no
  Verdict, a blocking Review is open, or the Handover is stale at the gate.
  A Release is a checkpoint: publishing the same id twice with the same bytes
  is a no-op, and different bytes are ``RELEASE.IMMUTABLE``.
* :func:`retire` refuses unless a published Release exists and every pin is
  replicated, then sets the Thesis to ``retired``. It deletes nothing.
* :func:`reopen` returns a concluded or retired Thesis to ``active`` and
  **appends** the transition to the Handover; it never rewrites the history
  above it.

Nothing here pushes, tags or moves bytes: the artifact is written locally and
no git state is touched (PRD §9, NF8). The rules themselves are not
re-implemented — :func:`julian.validate.gate` is reused over a *prospective*
Facts so the verb and the read-only ``gate`` verb can never disagree.

The one module-level ``tomlkit`` rule still holds: this module never imports
it, it goes through :mod:`julian.manifest` for every read and write.
"""

from __future__ import annotations

import copy
import datetime as _dt
import json
import os
from dataclasses import replace
from pathlib import Path
from typing import Any, Iterable, Mapping

from julian import hashing, manifest, pins, readme, validate
from julian.model import Diagnostic, can_transition

__all__ = [
    "MANIFEST_NAME",
    "RELEASES_DIR",
    "PUBLISHED",
    "CONCLUDED_STAGES",
    "artifact_path",
    "publish",
    "retire",
    "reopen",
]

#: The one manifest a repository has (AGENTS.md: no sidecar of truth).
MANIFEST_NAME = "RESEARCH.toml"

#: Where a Release artifact lives, relative to the repository root.
RELEASES_DIR = "releases"

#: The one Release state a new artifact is recorded in (PRD §6.3).
PUBLISHED = "published"

#: README stages a Release may be published from. ``retired`` is ``concluded``
#: plus two sections (PRD §7), so it satisfies the concluded contract.
CONCLUDED_STAGES = ("concluded", "retired")

#: Thesis states that can be reopened (PRD §6.3: "concluded → retired (reopenable)").
REOPENABLE = ("concluded", "retired")

#: Run states that can never be frozen into a new checkpoint (PRD §6.3, R7.2).
DEAD_RUN_STATES = ("invalidated",)

#: The shape of ``releases/<id>.json``; bump it if the record changes.
ARTIFACT_SCHEMA = 1

#: Handover file used when the manifest names no governed document.
FALLBACK_HANDOVER = "notes/HANDOVER.md"

#: The heading under which lifecycle transitions are appended to the Handover.
LIFECYCLE_HEADING = "## Lifecycle"


# --- small readers ----------------------------------------------------------


def _text(value: Any) -> str:
    """Return ``value`` as a stripped string (``tomlkit`` items included)."""
    if value is None:
        return ""
    unwrap = getattr(value, "unwrap", None)
    if callable(unwrap):
        value = unwrap()
    return str(value).strip()


def _flag(value: Any) -> bool:
    """Truthiness that treats a missing key as false."""
    return bool(value)


def _as_list(value: Any) -> list[str]:
    """A manifest list-ish value as a list of non-empty strings, in order."""
    if value is None:
        return []
    if isinstance(value, str):
        return [value] if value else []
    if isinstance(value, Mapping):
        return [str(key) for key in value if str(key)]
    found: list[str] = []
    for item in value:
        text = _text(item)
        if text:
            found.append(text)
    return found


def _claim_id(ref: str) -> str:
    """``C1@rev2`` → ``C1``; an unqualified id is already its own identity."""
    return ref.split("@", 1)[0].strip()


def _output_digests(finding: Mapping[str, Any]) -> list[str]:
    """Every output fingerprint a Finding cites, whatever shape it was written in."""
    value: Any = finding.get("outputs")
    unwrap = getattr(value, "unwrap", None)
    plain: Any = unwrap() if callable(unwrap) else value
    if isinstance(plain, Mapping):
        digests = [_text(item) for item in plain.values()]
    elif isinstance(plain, (list, tuple)):
        digests = [_text(item) for item in plain]
    else:
        digests = [_text(plain)]
    found: list[str] = []
    for digest in digests:
        if digest and digest not in found:
            found.append(digest)
    return found


def _sorted(diagnostics: Iterable[Diagnostic]) -> list[Diagnostic]:
    """Return diagnostics in the deterministic errors-first order."""
    return sorted(diagnostics, key=Diagnostic.sort_key)


def artifact_path(root: str | Path, release_id: str) -> Path:
    """The local path of ``<release_id>``'s artifact (written or not)."""
    return Path(root) / RELEASES_DIR / f"{release_id}.json"


# --- what a Release freezes ------------------------------------------------


def _run_records(facts: validate.Facts) -> dict[str, dict[str, Any]]:
    """Merge the ``[[run]]`` index with ``runs/<id>/manifest.toml``.

    The run manifest is authoritative when both exist — the index is a summary
    (rule 3b of :mod:`julian.validate` says exactly this).
    """
    records: dict[str, dict[str, Any]] = {}
    for entry in facts.entries("run"):
        run_id = _text(entry.get("id"))
        if run_id:
            records[run_id] = dict(entry)
    for run_id, document in facts.runs.items():
        if not run_id:
            continue
        merged = records.get(run_id, {})
        merged.update(dict(document))
        records[run_id] = merged
    return records


def _snapshot(facts: validate.Facts) -> tuple[list[str], list[str], list[str]]:
    """Return ``(claim refs, run ids, pin names)`` a new Release freezes.

    The scope is derived, never authored: every recorded run that is not
    invalidated is in the checkpoint, and the Claims and pins it touches follow
    from the runs. An invalidated run is history, not evidence — R7.2 says a
    released run that is later invalidated is retracted or superseded, never
    re-frozen.
    """
    records = _run_records(facts)
    run_ids = sorted(
        run_id
        for run_id, record in records.items()
        if _text(record.get("state")) not in DEAD_RUN_STATES
    )
    claims: dict[str, None] = {}
    pins: dict[str, None] = {}
    for run_id in run_ids:
        record = records[run_id]
        claim = _text(record.get("claim"))
        if claim:
            claims.setdefault(claim, None)
        for pin in _as_list(record.get("pins")):
            pins.setdefault(pin, None)
    return sorted(claims), run_ids, sorted(pins)


def _claim_snapshot(facts: validate.Facts, ref: str) -> dict[str, Any]:
    """One Claim's frozen body with the Verdicts and Findings that judge it."""
    claim_id = _claim_id(ref)
    entry: Mapping[str, Any] = {}
    for candidate in facts.entries("claim"):
        if _text(candidate.get("id")) == claim_id:
            entry = candidate
            break
    verdicts: list[dict[str, Any]] = []
    finding_ids: list[str] = []
    for verdict in facts.entries("verdict"):
        if _claim_id(_text(verdict.get("claim"))) != claim_id:
            continue
        if _text(verdict.get("state")) != "accepted":
            continue
        verdicts.append(
            {
                "id": _text(verdict.get("id")),
                "state": _text(verdict.get("state")),
                "tier": _text(verdict.get("tier")),
                "establishes": _text(verdict.get("establishes")),
                "does_not_establish": _text(verdict.get("does_not_establish")),
                "findings": _as_list(verdict.get("findings")),
            }
        )
        for finding_id in _as_list(verdict.get("findings")):
            if finding_id not in finding_ids:
                finding_ids.append(finding_id)
    findings = [
        {
            "id": _text(finding.get("id")),
            "state": _text(finding.get("state")),
            "tier": _text(finding.get("tier")),
            "statement": _text(finding.get("statement")),
        }
        for finding in facts.entries("finding")
        if _text(finding.get("id")) in finding_ids
    ]
    return {
        "id": claim_id,
        "rev": entry.get("rev", 0),
        "state": _text(entry.get("state")),
        "statement": _text(entry.get("statement")),
        "anchor": _text(entry.get("anchor")),
        "sha256": _text(entry.get("sha256")),
        "verdicts": sorted(verdicts, key=lambda item: item["id"]),
        "findings": sorted(findings, key=lambda item: item["id"]),
    }


def _pin_snapshot(facts: validate.Facts, name: str) -> dict[str, Any]:
    """One pin's fingerprint and durability state as the Release recorded it."""
    for entry in facts.entries("data"):
        if _text(entry.get("name")) != name:
            continue
        return {
            "name": name,
            "sha256": _text(entry.get("sha256")),
            "bytes": entry.get("bytes", 0),
            "collection": _flag(entry.get("collection")),
            "complete": _flag(entry.get("complete")),
            "gaps": _as_list(entry.get("gaps")),
            "replicated": _flag(entry.get("replicated")),
            "verified": _flag(entry.get("verified")),
            "remote": pins.remote_for(entry, facts.manifest)[0],
        }
    return {"name": name, "sha256": "", "missing": True}


def _record(facts: validate.Facts, release_id: str, at: str) -> dict[str, Any]:
    """Build the permanent record of a Release (PRD §10)."""
    claims, run_ids, pins = _snapshot(facts)
    document = facts.manifest
    return {
        "schema": ARTIFACT_SCHEMA,
        "id": release_id,
        "at": at,
        "state": PUBLISHED,
        "thesis": {
            "id": _text(document.get("id")),
            "slug": _text(document.get("slug")),
            "title": _text(document.get("title")),
            "state": _text(document.get("thesis")),
        },
        "claims": [_claim_snapshot(facts, ref) for ref in claims],
        "pins": [_pin_snapshot(facts, name) for name in pins],
        "manifests": {run_id: facts.manifest_digests.get(run_id, "") for run_id in run_ids},
        "readme_sha256": readme.digest(facts.readme),
    }


def _entry(payload: Mapping[str, Any]) -> dict[str, Any]:
    """The ``[[release]]`` entry that mirrors the artifact in the index."""
    return {
        "id": payload["id"],
        "at": payload["at"],
        "claims": [f"{claim['id']}@rev{claim['rev']}" for claim in payload["claims"]],
        "artifact": f"{RELEASES_DIR}/{payload['id']}.json",
        "manifests": dict(payload["manifests"]),
        "readme_sha256": payload["readme_sha256"],
        "state": payload["state"],
    }


def _serialise(payload: Mapping[str, Any]) -> str:
    """The artifact's exact bytes as text: sorted keys, fixed indent, one newline."""
    return json.dumps(payload, indent=2, sort_keys=True, ensure_ascii=False) + "\n"


# --- the gate ---------------------------------------------------------------


def _durability(
    facts: validate.Facts,
    payload: Mapping[str, Any],
    durable_outputs: Iterable[str] | Mapping[str, bool] | None,
) -> dict[str, bool]:
    """Map every Finding-cited output of the Release to whether it is durable.

    ``None`` means the caller recorded nothing: absent from
    :attr:`julian.validate.Facts.output_durability`, which is never an error
    (the caller cannot be assumed to know). A collection is an **allow-list**:
    every cited digest is then recorded explicitly, and anything not listed is
    local-only — which is what ``RELEASE.LOCAL_ONLY_OUTPUT`` reports.
    """
    if durable_outputs is None:
        return {}
    if isinstance(durable_outputs, Mapping):
        allowed = {_text(key): bool(value) for key, value in durable_outputs.items()}
    else:
        allowed = {_text(item): True for item in durable_outputs if _text(item)}
    declared: dict[str, bool] = {}
    released = set(payload["manifests"])
    for finding in facts.entries("finding"):
        if _text(finding.get("run")) not in released:
            continue
        for digest in _output_digests(finding):
            declared[digest] = allowed.get(digest, False)
    return declared


def _claim_diagnostics(facts: validate.Facts, payload: Mapping[str, Any]) -> list[Diagnostic]:
    """``RELEASE.UNADJUDICATED_CLAIM`` — a Claim in the Release is not adjudicated.

    PRD §6.3: a Claim is *adjudicated* by an accepted Verdict, and an accepted
    Verdict states what the findings establish **and what they do not** (R6.1).
    So a Verdict counts here only when it is accepted *and* carries a non-claims
    section; a Verdict that establishes something and never says what it fails
    to establish has not adjudicated the Claim — it has made a claim of its own.

    The Claim's own ``state`` is not trusted on its own: a Claim can carry
    ``frozen`` while its Verdict is accepted (the conformance fixture does), and
    a Claim marked ``adjudicated`` with no Verdict is still an unjudged question.
    A falsified outcome is an accepted Verdict like any other: a negative result
    is a completed outcome (R6.2), not a blocker.
    """
    verdicts: dict[str, list[Mapping[str, Any]]] = {}
    for verdict in facts.entries("verdict"):
        if _text(verdict.get("state")) != "accepted":
            continue
        verdicts.setdefault(_claim_id(_text(verdict.get("claim"))), []).append(verdict)

    diagnostics: list[Diagnostic] = []
    for claim in payload["claims"]:
        ref = f"{claim['id']}@rev{claim['rev']}"
        judged = [
            verdict
            for verdict in verdicts.get(claim["id"], [])
            if _text(verdict.get("does_not_establish"))
        ]
        if judged:
            continue
        if claim["id"] in verdicts:
            hint = (
                f"the accepted Verdict for {ref} states nothing it does not establish;"
                " a Verdict without its non-claims is refused, because a proxy result"
                " read as conviction is exactly what this field exists to stop"
                " (PRD §6.3, R6.1)"
            )
        else:
            hint = (
                f"claim {ref} has no accepted Verdict, so the Release would freeze an"
                " open question; adjudicate it first — a falsified Claim is a completed"
                " outcome, an unjudged one is not (PRD §6.3, R6.2)"
            )
        diagnostics.append(
            Diagnostic("RELEASE.UNADJUDICATED_CLAIM", "error", subject=ref, hint=hint)
        )
    return diagnostics


def _readme_diagnostics(facts: validate.Facts) -> list[Diagnostic]:
    """The README contract a Release gates on (PRD §7, reused from julian.readme)."""
    text = facts.readme
    thesis_state = _text(facts.manifest.get("thesis"))
    stage = readme.STAGE_BY_THESIS.get(thesis_state, "")
    claims = facts.entries("claim")
    verdicts = facts.entries("verdict")
    findings = facts.entries("finding")

    diagnostics: list[Diagnostic] = []
    if stage not in CONCLUDED_STAGES:
        diagnostics.append(
            Diagnostic(
                "README.STAGE_WRONG",
                "error",
                subject=stage or thesis_state or "README.md",
                hint=(
                    f"the front page is at the {stage or 'unknown'} stage (thesis"
                    f" {thesis_state or 'in no state'}); a Release is published from the"
                    " concluded stage, where Results states each Verdict and its limits"
                    " (PRD §7)"
                ),
            )
        )
    diagnostics.extend(readme.stage_check(text, thesis_state, claims, verdicts, findings))
    diagnostics.extend(
        diagnostic
        for diagnostic in readme.results_citations(text, verdicts)[1]
        if diagnostic.is_error
    )
    diagnostics.extend(readme.abstract_rewritten(text, thesis_state))
    return diagnostics


def _gate(
    facts: validate.Facts,
    payload: Mapping[str, Any],
    durable_outputs: Iterable[str] | Mapping[str, bool] | None,
    root: str | Path,
) -> list[Diagnostic]:
    """Every reason ``payload`` may not be published, errors first.

    The eight rules plus the cascades are evaluated over a **prospective**
    repository — the same one with this Release appended — so
    ``RELEASE.UNVERIFIED_PIN``, ``RELEASE.LOCAL_ONLY_OUTPUT``,
    ``RELEASE.MANIFEST_DRIFT`` and ``REVIEW.BLOCKING`` come from the engine the
    read-only ``gate`` verb prints, not from a second copy of the rules that
    could drift away from it.

    The Handover is the one rule judged against the repository *before* this
    Release: the prospective entry would always be the newest Release, so a
    Handover could never satisfy it and publishing would be impossible. The bar
    is the one PRD §6.3 states — current against the latest run and Release when
    the gate runs; refreshing it after the publication is the next step.
    """
    document = copy.deepcopy(dict(facts.manifest))
    entries = [
        entry
        for entry in document.get("release", []) or []
        if _text(entry.get("id")) != payload["id"]
    ]
    entries.append(_entry(payload))
    document["release"] = entries
    candidate = replace(
        facts,
        manifest=document,
        output_durability=_durability(facts, payload, durable_outputs),
    )

    diagnostics = [
        diagnostic
        for diagnostic in validate.gate(candidate, "release")
        if diagnostic.code != "DOC.HANDOVER_STALE"
    ]
    diagnostics.extend(
        readme.handover_freshness(root, facts.manifest, facts.readme, gate=True)
    )
    diagnostics.extend(_claim_diagnostics(facts, payload))
    diagnostics.extend(_readme_diagnostics(facts))
    if not payload["manifests"]:
        diagnostics.append(
            Diagnostic(
                "RELEASE.NO_EVIDENCE",
                "error",
                subject=payload["id"],
                hint=(
                    "the repository records no run that is still evidence, so a Release"
                    " would freeze nothing; record a confirmatory run first (PRD §6.3)"
                ),
            )
        )
    return _sorted(diagnostics)


# --- writing ----------------------------------------------------------------


def _relative(target: Path, base: Path) -> str:
    """``target`` as a POSIX path relative to ``base`` when it is inside it."""
    try:
        return target.relative_to(base).as_posix()
    except ValueError:
        return target.as_posix()


def _write_text(target: Path, text: str) -> None:
    """Write ``text`` atomically: same-directory temp file, fsync, rename."""
    target.parent.mkdir(parents=True, exist_ok=True)
    tmp = target.with_name(f".{target.name}.tmp")
    try:
        with tmp.open("w", encoding="utf-8", newline="\n") as handle:
            handle.write(text)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(tmp, target)
    except BaseException:
        try:
            tmp.unlink()
        except OSError:
            pass
        raise


def _same_record(entry: Mapping[str, Any], payload: Mapping[str, Any]) -> bool:
    """True when an index entry already records exactly what ``payload`` holds."""
    expected = _entry(payload)
    recorded = {
        str(key): _text(value)
        for key, value in dict(entry.get("manifests") or {}).items()
    }
    return (
        _as_list(entry.get("claims")) == expected["claims"]
        and recorded == expected["manifests"]
        and _text(entry.get("readme_sha256")) == expected["readme_sha256"]
        and _text(entry.get("artifact")) == expected["artifact"]
    )


def _index_entry(document: Any, release_id: str) -> Any | None:
    """The ``[[release]]`` table for ``release_id`` in a tomlkit document."""
    for entry in document.get("release", []) or []:
        if _text(entry.get("id")) == release_id:
            return entry
    return None


def _write_index(base: Path, entry: Mapping[str, Any]) -> list[Diagnostic]:
    """Append ``entry`` to the manifest's ``[[release]]`` array, atomically."""
    document, problems = manifest.load(base / MANIFEST_NAME)
    if document is None:
        return problems
    manifest.array_of_tables(document, "release").append(dict(entry))
    manifest.dump(document, base / MANIFEST_NAME)
    return []


# --- publish ----------------------------------------------------------------


def publish(
    root: str | Path,
    release_id: str,
    *,
    durable_outputs: Iterable[str] | Mapping[str, bool] | None = None,
) -> tuple[str, list[Diagnostic]]:
    """Gate, then publish ``release_id`` as an immutable local checkpoint.

    Returns ``(artifact path, diagnostics)``. The path is repository-relative
    (``releases/r1.json``) and is empty when the publication was refused;
    diagnostics are the blocking errors, errors-first and never a warning.

    ``durable_outputs`` is what the caller knows that this repository cannot:
    which Finding-cited output digests are already on the artifact host.
    ``None`` records nothing (never an error); a collection is an allow-list
    where anything not named is ``RELEASE.LOCAL_ONLY_OUTPUT``.

    Publishing an id twice with the same bytes is a no-op — no write, no second
    index entry — and different bytes are ``RELEASE.IMMUTABLE``: a Release is a
    checkpoint, not a document (R7.2).
    """
    base = Path(root)
    release_id = _text(release_id)
    if not release_id:
        return "", [
            Diagnostic(
                "RELEASE.ID",
                "error",
                subject="",
                hint="a Release needs an id; the artifact is releases/<id>.json",
            )
        ]

    facts, problems = validate.load_facts(base)
    if facts is None:
        return "", _sorted(problems)
    # A manifest the validator cannot shape-check is not a repository a Release
    # may be published from: refuse before anything is written.
    shape_errors = [diagnostic for diagnostic in problems if diagnostic.is_error]
    if shape_errors:
        return "", _sorted(shape_errors)

    document, load_problems = manifest.load(base / MANIFEST_NAME)
    if document is None:
        return "", _sorted(load_problems)

    existing = _index_entry(document, release_id)
    # A republish must reproduce the recorded date, not today's: otherwise an
    # untouched repository would answer RELEASE.IMMUTABLE to a publish that
    # changed nothing.
    at = (
        _text(existing.get("at"))
        if existing is not None
        else _dt.date.today().isoformat()
    )
    payload = _record(facts, release_id, at)
    text = _serialise(payload)
    target = artifact_path(base, release_id)
    relative = _relative(target, base)

    if target.exists() or existing is not None:
        stored = target.read_text(encoding="utf-8") if target.exists() else ""
        if stored and stored != text:
            return "", [
                Diagnostic(
                    "RELEASE.IMMUTABLE",
                    "error",
                    subject=release_id,
                    hint=(
                        f"{relative} already exists with different bytes: a Release is an"
                        " immutable checkpoint and is never edited in place. If the"
                        " evidence changed, publish a new id and leave this one as the"
                        " record of what was true then (PRD §6.3, R7.2)"
                    ),
                )
            ]
        if existing is not None and not _same_record(existing, payload):
            return "", [
                Diagnostic(
                    "RELEASE.IMMUTABLE",
                    "error",
                    subject=release_id,
                    hint=(
                        f"the [[release]] entry for {release_id} records different"
                        " claims, manifest digests or README digest than the repository"
                        " now holds; an id is never reused for different evidence —"
                        " publish a new id (R7.2)"
                    ),
                )
            ]
        if not stored:
            _write_text(target, text)
        if existing is None:
            problems = _write_index(base, _entry(payload))
            if problems:
                return "", _sorted(problems)
        return relative, []

    diagnostics = _gate(facts, payload, durable_outputs, base)
    if diagnostics:
        return "", diagnostics

    _write_text(target, text)
    problems = _write_index(base, _entry(payload))
    if problems:
        return "", _sorted(problems)
    return relative, []


# --- retire -----------------------------------------------------------------


def _published(facts: validate.Facts) -> list[Mapping[str, Any]]:
    """The manifest's published Releases, in recorded order."""
    return [
        entry
        for entry in facts.entries("release")
        if _text(entry.get("state")) == PUBLISHED and _text(entry.get("id"))
    ]


def _retire_diagnostics(facts: validate.Facts) -> list[Diagnostic]:
    """``RETIRE.*`` — a final Release, and no pin left in a single copy."""
    diagnostics: list[Diagnostic] = []
    thesis_state = _text(facts.manifest.get("thesis"))
    thesis_id = _text(facts.manifest.get("id")) or "thesis"

    if not _published(facts):
        diagnostics.append(
            Diagnostic(
                "RETIRE.NO_RELEASE",
                "error",
                subject=thesis_id,
                hint=(
                    "no Release is published, so there is no permanent record to retire"
                    " against; publish the final Release first — retirement is what makes"
                    " the findings outlive the repository (PRD §10, R8)"
                ),
            )
        )

    if not can_transition("thesis", thesis_state, "retired"):
        diagnostics.append(
            Diagnostic(
                "RETIRE.NOT_CONCLUDED",
                "error",
                subject=thesis_state or thesis_id,
                hint=(
                    f"a Thesis retires from concluded, not from {thesis_state or 'no state'}"
                    "; every active Claim is adjudicated and the final Release published"
                    " before retirement (PRD §6.3)"
                ),
            )
        )

    for entry in facts.entries("data"):
        name = _text(entry.get("name"))
        if not name or _flag(entry.get("replicated")):
            continue
        diagnostics.append(
            Diagnostic(
                "RETIRE.SINGLE_COPY_PIN",
                "error",
                subject=name,
                hint=(
                    f"pin {name!r} exists in one copy only; retirement is the moment the"
                    " repository stops being the archive, so every pin it cites must"
                    " already be replicated off-host (PRD §10, R8.1)"
                ),
            )
        )
    return diagnostics


def _handover_path(base: Path, facts: validate.Facts) -> Path:
    """The governed Handover document, or ``notes/HANDOVER.md``."""
    table = facts.manifest.get("handover")
    document_id = ""
    if table is not None and hasattr(table, "get"):
        document_id = _text(table.get("document"))
    for entry in facts.entries("document"):
        if _text(entry.get("role")) != "handover" and _text(entry.get("id")) != document_id:
            continue
        path = _text(entry.get("path"))
        if path:
            return base / path
    return base / FALLBACK_HANDOVER


def _append_transition(
    base: Path, facts: validate.Facts, line: str
) -> tuple[Path, str]:
    """Append ``line`` to the Handover, returning ``(path, new digest)``.

    Append-only by construction: the previous bytes are read, kept verbatim and
    the new line is added after them (under one ``## Lifecycle`` heading, added
    once). History above the line is never rewritten — a reopen is a fact about
    the Thesis, not an erasure of its conclusion.
    """
    path = _handover_path(base, facts)
    existing = path.read_text(encoding="utf-8") if path.is_file() else ""
    if existing and not existing.endswith("\n"):
        existing += "\n"
    if not existing:
        title = _text(facts.manifest.get("title")) or _text(facts.manifest.get("id"))
        existing = f"# Handover — {title}\n"
    block = "" if LIFECYCLE_HEADING in existing else f"\n{LIFECYCLE_HEADING}\n"
    text = f"{existing}{block}\n{line}\n"
    _write_text(path, text)
    return path, hashing.sha256_text(text)


def _stamp(document: Any, base: Path, handover: Path, digest: str) -> None:
    """Record a refreshed Handover in the manifest's governed-document fields."""
    table = document.get("handover")
    if hasattr(table, "get"):
        manifest.set_value(document, "handover.updated", _dt.date.today().isoformat())
        manifest.set_value(document, "handover.state", "current")
    for entry in document.get("document", []) or []:
        if _text(entry.get("role")) != "handover" and _text(entry.get("path")) != _relative(
            handover, base
        ):
            continue
        entry["state"] = "current"
        entry["sha256"] = digest
        break


def retire(root: str | Path, reason: str = "") -> tuple[str, list[Diagnostic]]:
    """Gate on a final Release and durable pins, then mark the Thesis retired.

    Returns ``(state, diagnostics)``: ``"retired"`` when the transition
    happened, ``""`` when it was refused. Nothing is deleted — not a run, not a
    pin, not an artifact: retirement is the state that says the repository is
    finished, not the state that empties it (PRD §10, R8).
    """
    base = Path(root)
    facts, problems = validate.load_facts(base)
    if facts is None:
        return "", _sorted(problems)
    # A manifest the validator cannot shape-check is not a repository a Release
    # may be published from: refuse before anything is written.
    shape_errors = [diagnostic for diagnostic in problems if diagnostic.is_error]
    if shape_errors:
        return "", _sorted(shape_errors)
    document, load_problems = manifest.load(base / MANIFEST_NAME)
    if document is None:
        return "", _sorted(load_problems)

    diagnostics = _retire_diagnostics(facts)
    diagnostics.extend(validate.gate(facts, "retire"))
    blocking = _sorted(diagnostic for diagnostic in diagnostics if diagnostic.is_error)
    if blocking:
        return "", blocking

    today = _dt.date.today().isoformat()
    note = f"- {today} — retired by `julian retire`"
    note += f" (reason: {reason.strip()})" if reason.strip() else ""
    note += ". Thesis state: retired."
    handover, digest = _append_transition(base, facts, note)

    document["thesis"] = "retired"
    _stamp(document, base, handover, digest)
    manifest.dump(document, base / MANIFEST_NAME)
    return "retired", []


# --- reopen -----------------------------------------------------------------


def reopen(root: str | Path, reason: str = "") -> tuple[str, list[Diagnostic]]:
    """Return a concluded or retired Thesis to ``active``, appending history.

    Returns ``(state, diagnostics)``: ``"active"`` when the Thesis was reopened,
    ``""`` when it was refused (``REOPEN.NOT_CLOSED`` — only a closed Thesis
    reopens). The transition is *appended* to the Handover and recorded in the
    manifest; the conclusion it reverses stays in the text, which is the whole
    point of a reopen (PRD §6.3).
    """
    base = Path(root)
    facts, problems = validate.load_facts(base)
    if facts is None:
        return "", _sorted(problems)
    # A manifest the validator cannot shape-check is not a repository a Release
    # may be published from: refuse before anything is written.
    shape_errors = [diagnostic for diagnostic in problems if diagnostic.is_error]
    if shape_errors:
        return "", _sorted(shape_errors)
    document, load_problems = manifest.load(base / MANIFEST_NAME)
    if document is None:
        return "", _sorted(load_problems)

    thesis_state = _text(facts.manifest.get("thesis"))
    if thesis_state not in REOPENABLE:
        # ``model.LIFECYCLE`` only carries retired -> active; PRD §6.3 marks both
        # closed states reopenable and T11 requires both, so the narrower edge is
        # not consulted here.
        return "", [
            Diagnostic(
                "REOPEN.NOT_CLOSED",
                "error",
                subject=thesis_state or _text(facts.manifest.get("id")) or "thesis",
                hint=(
                    f"the Thesis is {thesis_state or 'in no state'}; only a concluded or"
                    " retired Thesis reopens. An open Thesis keeps working — there is"
                    " nothing to reopen (PRD §6.3)"
                ),
            )
        ]

    today = _dt.date.today().isoformat()
    note = f"- {today} — reopened by `julian reopen`"
    note += f" (reason: {reason.strip()})" if reason.strip() else ""
    note += f". Thesis state: active (was {thesis_state})."
    handover, digest = _append_transition(base, facts, note)

    document["thesis"] = "active"
    _stamp(document, base, handover, digest)
    manifest.dump(document, base / MANIFEST_NAME)
    return "active", []
