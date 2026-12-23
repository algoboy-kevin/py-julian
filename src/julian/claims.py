"""Claim freezes and Probe results: the protocol lock and the append-only anchor.

A **Claim** is only frozen when its own text is complete and its evaluation
protocol is locked (PRD §6.3): the statement, the falsifier and the decision rule
must be non-empty, and the protocol file — splits, eligibility, thresholds,
snapping rules — is hashed with :func:`julian.hashing.protocol_digest`. That
digest is recorded in the manifest and folded into
:func:`julian.hashing.claim_digest`, which is what makes *"the goalposts did not
move"* checkable later: edit one threshold and the protocol digest changes, so
the claim fingerprint changes with it and the frozen anchor no longer describes
the body on disk. A reviewer does not have to trust a date or a sentence; they
recompute two hashes.

The freeze is anchored by a git tag named
``freeze/<repository-id>/<claim-id>/rev<N>`` at the commit that existed when the
freeze happened — not at whatever HEAD is later. The tag is append-only: this
module never force-moves one, and a tag that already exists is reported rather
than rewritten. Freezing the same revision again with an identical fingerprint is
a no-op: no bytes change and no tag is touched. A **different** body for a
revision that is already frozen is refused with ``CLAIM.FROZEN_DIFFERS`` — a
freeze is not an edit; a changed body needs a new revision.

A **Probe** records the result of a check of the *apparatus* (PRD §6.5). A probe
is writable only while ``declared``; the result text and the SHA-256 of its
evidence are recorded together, and a recorded result is immutable — a probe
cannot be re-confirmed, nor flipped between confirmed and refuted, because the
runs that consumed it were gated on the state they saw. Refuting a probe walks
the dependents it invalidates and returns one ``PROBE.CASCADE`` diagnostic per
dependent: the confirmatory runs that consumed a pin the probe is attached to,
their Findings, and the Verdicts that cite those Findings. The walk is
depth-first with a visited set, so a diamond reports each dependent once and a
hand-edited loop terminates.

Every write goes through :mod:`julian.manifest` (the sole ``tomlkit`` seam), so
comments and key order survive a rewrite, and every check runs before the write:
a refusal leaves ``RESEARCH.toml`` byte-identical. Nothing here moves data bytes;
:mod:`julian.gitops` only creates one local tag, and only on a freeze.

Diagnostic codes this module emits: ``CLAIM.REF``, ``CLAIM.UNKNOWN``,
``CLAIM.INCOMPLETE``, ``CLAIM.NO_PROTOCOL``, ``CLAIM.PROTOCOL_INVALID``,
``CLAIM.FROZEN_DIFFERS``, ``CLAIM.STATE``, ``CLAIM.REV``,
``CLAIM.NO_SUCCESSOR``; ``PROBE.UNKNOWN``, ``PROBE.STATE``,
``PROBE.IMMUTABLE``, ``PROBE.RESULT``, ``PROBE.EVIDENCE``, ``PROBE.CASCADE``;
``VERDICT.UNKNOWN``, ``VERDICT.STATE``, ``VERDICT.OUTCOME``.
Manifest problems keep ``MANIFEST.*``, and a failed tag keeps ``GIT.*``.

A Claim is revised only by a new revision (R2): :func:`plan_revision` decides
the next one and :func:`supersede` moves the revision it replaces to
``superseded`` without touching its body or its anchor, so the earlier
revision stays resolvable. :func:`diff` puts two revisions side by side —
every recorded field and the protocol JSON — so "the goalposts did not move"
is read off one command rather than two hand-compared files.

A Verdict is accepted by :func:`verdict_accept` (R6): the proposed state, an
outcome out of accept / refute / inconclusive and the prospective acceptance
are judged before anything is written, and the rules themselves come from
:func:`julian.validate.verdict_gate` so the verb and ``julian check`` cannot
disagree.
"""

from __future__ import annotations

import json
import tomllib
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from julian import gitops, hashing, manifest, validate
from julian.model import (
    LIFECYCLE,
    VERDICT_OUTCOMES,
    Diagnostic,
    can_transition,
    verdict_outcome,
)

__all__ = [
    "MANIFEST_NAME",
    "CLAIM",
    "PROBE",
    "RUN",
    "FINDING",
    "VERDICT",
    "FROZEN_STATES",
    "SUPERSEDABLE",
    "anchor_tag",
    "freeze",
    "RevisionPlan",
    "plan_revision",
    "supersede",
    "ClaimDiff",
    "FieldChange",
    "ProtocolLeafChange",
    "diff",
    "probe_confirm",
    "probe_refute",
    "verdict_accept",
]

#: The one manifest a repository has (AGENTS.md: no sidecar of truth).
MANIFEST_NAME = "RESEARCH.toml"

#: The arrays of tables the objects live in (PRD §8).
CLAIM = "claim"
PROBE = "probe"
RUN = "run"
FINDING = "finding"
VERDICT = "verdict"

#: States that already carry a freeze fingerprint. Adjudicated and superseded
#: revisions keep the body they were frozen with, so a freeze against them obeys
#: the same "identical is a no-op, different is refused" rule.
FROZEN_STATES = ("frozen", "adjudicated", "superseded")

#: The only Probe state that accepts a result (PRD §6.3, card T7).
DECLARED = "declared"


# --- manifest access -------------------------------------------------------


def _manifest_path(root: Path) -> Path:
    return root / MANIFEST_NAME


def _load(root: Path) -> tuple[Any | None, list[Diagnostic]]:
    """Load the manifest through the seam; diagnostics rather than exceptions."""
    return manifest.load(_manifest_path(root))


def _entries(doc: Any, name: str) -> list[Any]:
    """The ``[[name]]`` entries of ``doc``, as a list (empty when absent)."""
    entries = doc.get(name, [])
    if isinstance(entries, (list, tuple)):
        return list(entries)
    return []


def _as_list(value: Any) -> list[str]:
    """A manifest list-ish value as a list of strings."""
    if value is None:
        return []
    if isinstance(value, str):
        return [value] if value else []
    return [str(item) for item in value]


def _text(entry: Any, key: str) -> str:
    value = entry.get(key) if hasattr(entry, "get") else None
    return "" if value is None else str(value)


# --- claim references ------------------------------------------------------


def _parse_ref(ref: str) -> tuple[str, int, Diagnostic | None]:
    """Split ``C1@rev2`` (or ``C1@2``) into ``("C1", 2)``; else ``CLAIM.REF``."""
    given = (ref or "").strip()
    claim_id, _, revision = given.partition("@")
    revision = revision.strip()
    if revision[:3].lower() == "rev":
        revision = revision[3:].strip()
    if not claim_id or not revision.isdigit() or int(revision) < 1:
        return "", 0, Diagnostic(
            "CLAIM.REF",
            "error",
            subject=given,
            hint="a claim reference is <ID>@<rev>, for example C1@rev2",
        )
    return claim_id, int(revision), None


def _claim_entry(doc: Any, claim_id: str, rev: int) -> Any | None:
    """The ``[[claim]]`` entry for one id and revision, in manifest order."""
    for entry in _entries(doc, CLAIM):
        if _text(entry, "id") != claim_id:
            continue
        try:
            recorded = int(entry.get("rev"))
        except (TypeError, ValueError):
            continue
        if recorded == rev:
            return entry
    return None


def anchor_tag(repository_id: str, claim_id: str, rev: int) -> str:
    """The append-only anchor tag for one frozen revision (PRD §8, §6.4).

    ``freeze/RES-001/C1/rev2`` in the PRD's prose is written lowercase because the
    tag must be stable across case-insensitive storage; the fixture and every
    anchor already use ``freeze/res-001/...``, and a tag is a path segment.
    """
    return f"freeze/{repository_id.lower()}/{claim_id}/rev{rev}"


# --- revisions -------------------------------------------------------------


def _revisions(doc: Any, claim_id: str) -> list[int]:
    """Every revision of one claim id on record, ascending."""
    revisions: list[int] = []
    for entry in _entries(doc, CLAIM):
        if _text(entry, "id") != claim_id:
            continue
        try:
            revisions.append(int(entry.get("rev")))
        except (TypeError, ValueError):
            continue
    return sorted(revisions)


@dataclass(frozen=True)
class RevisionPlan:
    """The next revision of one Claim: its id, its number and the revision it supersedes."""

    claim_id: str
    rev: int
    supersedes: str


def _revision_problem(subject: str, hint: str) -> Diagnostic:
    return Diagnostic("CLAIM.REV", "error", subject=subject, hint=hint)


def plan_revision(
    root: str | Path, ref: str = "", supersedes: str = ""
) -> tuple[RevisionPlan | None, list[Diagnostic]]:
    """Decide the next revision of an existing Claim, or why it cannot be minted (R2).

    ``ref`` names the revision to mint (``C1@rev2``); ``supersedes`` names the
    revision it replaces (``C1@rev1``) and derives both the id and the number.
    Either may be given alone, both must agree, and the number is always the
    latest revision on record plus one: a Claim is revised only by a new
    revision, so a gap or a revision already on record is ``CLAIM.REV``.
    """
    given_ref = (ref or "").strip()
    given_supersedes = (supersedes or "").strip()
    if not given_ref and not given_supersedes:
        return None, [
            Diagnostic(
                "CLAIM.REF",
                "error",
                subject="",
                hint="a revision needs --rev C1@rev2 or --supersedes C1@rev1",
            )
        ]
    claim_id, rev = "", 0
    if given_ref:
        claim_id, rev, problem = _parse_ref(given_ref)
        if problem is not None:
            return None, [problem]
    prior_id, prior_rev = "", 0
    if given_supersedes:
        prior_id, prior_rev, problem = _parse_ref(given_supersedes)
        if problem is not None:
            return None, [problem]
    if claim_id and prior_id and prior_id != claim_id:
        return None, [
            _revision_problem(
                given_supersedes,
                f"--supersedes names {prior_id} and --rev names {claim_id}; a"
                " revision supersedes a revision of the same claim",
            )
        ]
    claim_id = claim_id or prior_id

    base = Path(root)
    doc, problems = _load(base)
    if doc is None:
        return None, problems
    revisions = _revisions(doc, claim_id)
    if not revisions:
        return None, [
            Diagnostic(
                "CLAIM.UNKNOWN",
                "error",
                subject=claim_id,
                hint=(
                    f"no [[claim]] entry with id {claim_id!r} in {MANIFEST_NAME}; "
                    "`julian new claim` mints a new id, a revision extends an existing claim"
                ),
            )
        ]
    latest = revisions[-1]
    if given_supersedes and prior_rev != latest:
        return None, [
            _revision_problem(
                given_supersedes,
                f"--supersedes names {claim_id}@rev{prior_rev}, but the latest"
                f" {claim_id} revision on record is {claim_id}@rev{latest}",
            )
        ]
    expected = latest + 1
    if rev and rev != expected:
        return None, [
            _revision_problem(
                given_ref,
                f"{claim_id} is at rev{latest}; the next revision is"
                f" {claim_id}@rev{expected}, not {claim_id}@rev{rev}",
            )
        ]
    return RevisionPlan(claim_id, expected, f"{claim_id}@rev{latest}"), []


#: States a Claim revision may be superseded from, read from the lifecycle.
SUPERSEDABLE = tuple(
    state for state, following in LIFECYCLE["claim"].items() if "superseded" in following
)


def supersede(root: str | Path, ref: str) -> list[Diagnostic]:
    """Move one frozen or adjudicated Claim revision to ``superseded`` (R2.2).

    Only the state changes: the body, the protocol digest, the fingerprint and
    the anchor stay as the freeze wrote them, so the superseded revision and its
    anchor remain resolvable. A revision is superseded by a later one, so the
    verb refuses while no later revision of the claim is on record
    (``CLAIM.NO_SUCCESSOR``); the lifecycle decides which states may reach
    ``superseded`` (``CLAIM.STATE``).
    """
    base = Path(root)
    claim_id, rev, problem = _parse_ref(ref)
    if problem is not None:
        return [problem]
    doc, problems = _load(base)
    if doc is None:
        return problems
    entry = _claim_entry(doc, claim_id, rev)
    if entry is None:
        return [
            Diagnostic(
                "CLAIM.UNKNOWN",
                "error",
                subject=ref,
                hint=(
                    f"no [[claim]] entry with id {claim_id!r} at revision {rev}"
                    f" in {MANIFEST_NAME}"
                ),
            )
        ]
    state = _text(entry, "state")
    if not can_transition("claim", state, "superseded"):
        return [
            Diagnostic(
                "CLAIM.STATE",
                "error",
                subject=ref,
                hint=(
                    f"claim {ref} is {state or 'in no state'}; only a"
                    f" {' or '.join(SUPERSEDABLE)} revision is superseded"
                ),
            )
        ]
    if not any(later > rev for later in _revisions(doc, claim_id)):
        next_rev = rev + 1
        return [
            Diagnostic(
                "CLAIM.NO_SUCCESSOR",
                "error",
                subject=ref,
                hint=(
                    f"no revision of {claim_id} after rev{rev} is on record; mint"
                    f" {claim_id}@rev{next_rev} with `julian new claim --rev"
                    f" {claim_id}@rev{next_rev}` and freeze it before superseding {ref}"
                ),
            )
        ]
    entry["state"] = "superseded"
    manifest.dump(doc, _manifest_path(base))
    return []


# --- the protocol lock -----------------------------------------------------


def _load_protocol(
    root: Path, protocol_path: str | Path | None
) -> tuple[dict[str, Any] | None, Diagnostic | None]:
    """Read a JSON or TOML protocol mapping; return a diagnostic instead of raising.

    The protocol is the evaluation rule set, so the whole document must be a
    non-empty mapping: a list, a scalar, an empty file or ``{}`` locks nothing and
    would make the digest a constant any later protocol could match.
    """
    given = str(protocol_path or "").strip()
    target = Path(given)
    if not target.is_absolute():
        target = root / target

    def invalid(hint: str) -> tuple[None, Diagnostic]:
        return None, Diagnostic(
            "CLAIM.PROTOCOL_INVALID", "error", subject=given, hint=hint
        )

    suffix = target.suffix.lower()
    if suffix not in (".json", ".toml"):
        return invalid("a protocol is a .json or .toml file holding one mapping")
    try:
        if suffix == ".json":
            value: Any = json.loads(target.read_text(encoding="utf-8"))
        else:
            with target.open("rb") as handle:
                value = tomllib.load(handle)
    except FileNotFoundError:
        return invalid(f"no protocol file at {given}")
    except OSError as exc:
        return invalid(f"protocol file {given} could not be read: {exc}")
    except (ValueError, TypeError) as exc:
        return invalid(f"protocol file {given} is not valid {suffix[1:].upper()}: {exc}")
    if not isinstance(value, Mapping) or not value:
        return invalid(
            f"protocol file {given} must hold a non-empty mapping of evaluation "
            "rules, not an empty or scalar document"
        )
    return dict(value), None


# --- freeze ----------------------------------------------------------------


def freeze(
    root: str | Path, ref: str, protocol_path: str | Path | None = None
) -> list[Diagnostic]:
    """Freeze one Claim revision: require its text and its protocol, anchor it.

    The checks run in the order a reader would ask them. The reference must name
    a revision; the revision must exist; ``statement``, ``falsifier`` and
    ``decision`` must be non-empty (``CLAIM.INCOMPLETE`` names the missing field);
    ``--protocol`` is mandatory (``CLAIM.NO_PROTOCOL``) and its document must be a
    non-empty mapping (``CLAIM.PROTOCOL_INVALID``). Only then are the protocol
    digest, the claim fingerprint and the anchor computed.

    A revision that already carries the same fingerprint is idempotent: nothing is
    written and no tag is touched, so the manifest stays byte-identical. A
    different fingerprint for an already-frozen revision is
    ``CLAIM.FROZEN_DIFFERS`` — a freeze is not an edit. A draft revision gets a
    tag at HEAD first (``gitops.create_tag`` reports an existing tag rather than
    moving it) and then the four fields: ``state = "frozen"``, ``protocol``,
    ``sha256`` and ``anchor``. The manifest write is atomic through the seam.

    Returns diagnostics, never raises. An empty list means the revision is frozen
    and anchored — either by this call or by an earlier identical one.
    """
    base = Path(root)
    claim_id, rev, problem = _parse_ref(ref)
    if problem is not None:
        return [problem]

    doc, problems = _load(base)
    if doc is None:
        return problems
    entry = _claim_entry(doc, claim_id, rev)
    if entry is None:
        return [
            Diagnostic(
                "CLAIM.UNKNOWN",
                "error",
                subject=ref,
                hint=f"no [[claim]] entry with id {claim_id!r} at revision {rev} in {MANIFEST_NAME}",
            )
        ]

    statement = _text(entry, "statement")
    falsifier = _text(entry, "falsifier")
    decision = _text(entry, "decision")
    missing = [
        field
        for field, value in (
            ("statement", statement),
            ("falsifier", falsifier),
            ("decision", decision),
        )
        if not value.strip()
    ]
    if missing:
        return [
            Diagnostic(
                "CLAIM.INCOMPLETE",
                "error",
                subject=ref,
                hint=(
                    f"claim {ref} cannot be frozen: {', '.join(missing)} is empty; "
                    "a freeze needs a statement, a falsifier and a decision rule"
                ),
            )
        ]

    if not str(protocol_path or "").strip():
        return [
            Diagnostic(
                "CLAIM.NO_PROTOCOL",
                "error",
                subject=ref,
                hint=(
                    "a freeze needs --protocol: the evaluation protocol is locked by "
                    "its SHA-256, which is what makes 'the goalposts did not move' "
                    "checkable later"
                ),
            )
        ]

    protocol, problem = _load_protocol(base, protocol_path)
    if problem is not None:
        return [problem]
    protocol_hash = hashing.protocol_digest(protocol)
    fingerprint = hashing.claim_digest(statement, falsifier, decision, protocol_hash)

    state = _text(entry, "state")
    recorded = _text(entry, "sha256")
    if state in FROZEN_STATES:
        if recorded == fingerprint:
            return []
        return [
            Diagnostic(
                "CLAIM.FROZEN_DIFFERS",
                "error",
                subject=ref,
                hint=(
                    f"claim {ref} is already {state} with fingerprint {recorded or '(none)'}; "
                    f"this body and protocol produce {fingerprint}. A freeze is not an "
                    "edit: mint a new revision for a changed claim"
                ),
            )
        ]
    if state != "draft":
        return [
            Diagnostic(
                "CLAIM.STATE",
                "error",
                subject=ref,
                hint=f"claim {ref} is {state or 'in no state'}; only a draft can be frozen",
            )
        ]

    repository_id = _text(doc, "id")
    if not repository_id:
        return [
            Diagnostic(
                "CLAIM.REF",
                "error",
                subject=str(base / MANIFEST_NAME),
                hint="the manifest records no repository id, so no anchor tag can be named",
            )
        ]

    tag = anchor_tag(repository_id, claim_id, rev)
    # Refuse BEFORE writing: an existing anchor means this revision was frozen
    # elsewhere (another clone, another writer), and writing first would leave a
    # frozen claim pointing at an anchor that belongs to different bytes.
    if gitops.tag_exists(base, tag):
        return [
            Diagnostic(
                "GIT.TAG_EXISTS",
                "error",
                subject=tag,
                hint=(
                    f"anchor {tag} already exists; a freeze anchor is append-only "
                    "and is never moved, so this revision was frozen before"
                ),
            )
        ]

    entry["state"] = "frozen"
    entry["protocol"] = protocol_hash
    entry["sha256"] = fingerprint
    entry["anchor"] = f"tag:{tag}"
    manifest.dump(doc, _manifest_path(base))
    # Order matters (PRD §9: require the fields, commit, then write the anchor).
    # An anchor must point at a commit that CONTAINS the frozen body; tagging the
    # pre-freeze HEAD would anchor the tree from before the freeze and prove
    # nothing about the claim.
    problem = gitops.commit_paths(
        base, [MANIFEST_NAME], f"freeze: {ref} ({fingerprint[:12]})"
    )
    if problem is not None:
        return [problem]
    problem = gitops.create_tag(base, tag)
    return [] if problem is None else [problem]


# --- the revision diff -----------------------------------------------------

#: The manifest fields a revision diff compares, in the order ``RESEARCH.toml`` records them.
DIFF_FIELDS = (
    "state",
    "statement",
    "falsifier",
    "decision",
    "protocol",
    "anchor",
    "sha256",
    "supersedes",
)

#: Fields whose text is printed in full, line by line, when it changed.
DIFF_TEXT_FIELDS = ("statement", "falsifier", "decision")


@dataclass(frozen=True)
class FieldChange:
    """One manifest field of a Claim revision, before and after."""

    field: str
    before: str
    after: str

    @property
    def changed(self) -> bool:
        return self.before != self.after


@dataclass(frozen=True)
class ProtocolLeafChange:
    """One leaf of a protocol mapping that was added, removed or changed."""

    path: str
    before: str
    after: str


@dataclass(frozen=True)
class ClaimDiff:
    """What changed between two Claim revisions: every recorded field and the protocol JSON."""

    before: str
    after: str
    fields: tuple[FieldChange, ...]
    protocol_files: tuple[str, str]
    protocol_leaves: tuple[ProtocolLeafChange, ...]
    protocol_missing: tuple[str, ...]

    def lines(self) -> list[str]:
        """The diff as printable lines: every field, then the protocol leaves."""
        rendered = [f"{self.before} -> {self.after}"]
        for change in self.fields:
            rendered.extend(_field_lines(change))
        if self.protocol_missing:
            rendered.append(
                "protocol JSON: not compared (no protocol file on record for "
                + ", ".join(self.protocol_missing)
                + ")"
            )
            return rendered
        heading = (
            f"protocol JSON ({self.protocol_files[0]} -> {self.protocol_files[1]})"
        )
        if not self.protocol_leaves:
            rendered.append(f"{heading}: no leaf changed")
            return rendered
        rendered.append(f"{heading}:")
        for leaf in self.protocol_leaves:
            if leaf.before and leaf.after:
                rendered.append(f"  ~ {leaf.path}: {leaf.before} -> {leaf.after}")
            elif leaf.after:
                rendered.append(f"  + {leaf.path}: {leaf.after}")
            else:
                rendered.append(f"  - {leaf.path}: {leaf.before}")
        return rendered


def _field_lines(change: FieldChange) -> list[str]:
    if not change.changed:
        return [f"  {change.field}: unchanged"]
    if change.field in DIFF_TEXT_FIELDS:
        lines = [f"  {change.field}: changed"]
        lines.extend(
            f"    - {line}" for line in (change.before or "(none)").splitlines()
        )
        lines.extend(
            f"    + {line}" for line in (change.after or "(none)").splitlines()
        )
        return lines
    return [
        f"  {change.field}: {change.before or '(none)'} -> {change.after or '(none)'}"
    ]


def _protocol_leaves(protocol: Mapping[str, Any], prefix: str = "") -> dict[str, str]:
    """A protocol mapping flattened to dotted paths, each value rendered as JSON."""
    leaves: dict[str, str] = {}
    for key in sorted(protocol, key=str):
        value = protocol[key]
        path = f"{prefix}{key}"
        if isinstance(value, Mapping) and value:
            leaves.update(_protocol_leaves(value, prefix=f"{path}."))
        else:
            leaves[path] = json.dumps(value, sort_keys=True)
    return leaves


def diff(
    root: str | Path, before_ref: str, after_ref: str
) -> tuple[ClaimDiff | None, list[Diagnostic]]:
    """Compare two Claim revisions: every manifest field and the protocol JSON (R2).

    The fields are the ones the manifest records — state, statement, falsifier,
    decision, protocol digest, anchor, fingerprint and supersedes — so "the
    goalposts did not move" is read off the diff instead of two hand-compared
    files. The protocol bodies are the files
    :func:`julian.validate.protocol_path` names under ``notes/``; when one is
    absent the digests are still shown and the JSON comparison says so.
    """
    base = Path(root)
    refs: list[tuple[str, int]] = []
    for ref in (before_ref, after_ref):
        claim_id, rev, problem = _parse_ref(ref)
        if problem is not None:
            return None, [problem]
        refs.append((claim_id, rev))

    doc, problems = _load(base)
    if doc is None:
        return None, problems
    entries: list[Any] = []
    unknown: list[Diagnostic] = []
    for ref, (claim_id, rev) in zip((before_ref, after_ref), refs):
        entry = _claim_entry(doc, claim_id, rev)
        if entry is None:
            unknown.append(
                Diagnostic(
                    "CLAIM.UNKNOWN",
                    "error",
                    subject=ref,
                    hint=(
                        f"no [[claim]] entry with id {claim_id!r} at revision {rev}"
                        f" in {MANIFEST_NAME}"
                    ),
                )
            )
        entries.append(entry)
    if unknown:
        return None, unknown
    before, after = entries

    files: list[str] = []
    bodies: list[Mapping[str, Any] | None] = []
    absent: list[str] = []
    for claim_id, rev in refs:
        path = validate.protocol_path(base, claim_id, rev)
        body = validate.load_protocol(base, claim_id, rev)
        files.append(path.relative_to(base).as_posix() if path is not None else "")
        bodies.append(body)
        if body is None:
            absent.append(f"{claim_id}@rev{rev}")

    leaves: list[ProtocolLeafChange] = []
    if not absent:
        first = _protocol_leaves(bodies[0] or {})
        second = _protocol_leaves(bodies[1] or {})
        for path in sorted(set(first) | set(second)):
            if first.get(path) == second.get(path):
                continue
            leaves.append(
                ProtocolLeafChange(path, first.get(path, ""), second.get(path, ""))
            )
    return (
        ClaimDiff(
            before=before_ref.strip(),
            after=after_ref.strip(),
            fields=tuple(
                FieldChange(name, _text(before, name), _text(after, name))
                for name in DIFF_FIELDS
            ),
            protocol_files=(files[0], files[1]),
            protocol_leaves=tuple(leaves),
            protocol_missing=tuple(absent),
        ),
        [],
    )


# --- probes ----------------------------------------------------------------


def _probe_entry(doc: Any, probe_id: str) -> Any | None:
    for entry in _entries(doc, PROBE):
        if _text(entry, "id") == probe_id:
            return entry
    return None


def _evidence(
    root: Path, evidence_path: str | Path | None
) -> tuple[str, str, Diagnostic | None]:
    """Hash the evidence file and return ``(digest, recorded-path, problem)``."""
    given = str(evidence_path or "").strip()
    if not given:
        return "", "", Diagnostic(
            "PROBE.EVIDENCE",
            "error",
            subject="",
            hint="a probe result needs --evidence: the file whose digest binds it",
        )
    target = Path(given)
    if not target.is_absolute():
        target = root / target
    digest, problems = hashing.sha256_file(target)
    if problems:
        return "", "", Diagnostic(
            "PROBE.EVIDENCE",
            "error",
            subject=given,
            hint=f"probe evidence {given} cannot be hashed: {problems[0].hint}",
        )
    recorded = given
    if target.is_absolute():
        try:
            recorded = target.resolve().relative_to(root.resolve()).as_posix()
        except ValueError:
            recorded = target.as_posix()
    return digest, recorded, None


def _record(
    root: str | Path,
    probe_id: str,
    target_state: str,
    result: str,
    evidence_path: str | Path | None,
) -> tuple[list[Diagnostic], Any | None, Any | None]:
    """Write one probe result; return ``(diagnostics, document, entry)``.

    The state gate comes first: only ``declared`` accepts a result. A probe that
    already carries one (``confirmed`` or ``refuted``) is ``PROBE.IMMUTABLE`` —
    the runs gated on that state saw a fact, and a second write would rewrite it.
    A closed probe (``expired``) is ``PROBE.STATE``. Result text and evidence are
    both required, and the evidence digest is computed before any write, so a
    missing file leaves the manifest untouched.
    """
    base = Path(root)
    doc, problems = _load(base)
    if doc is None:
        return problems, None, None
    entry = _probe_entry(doc, probe_id)
    if entry is None:
        return (
            [
                Diagnostic(
                    "PROBE.UNKNOWN",
                    "error",
                    subject=probe_id,
                    hint=f"no [[probe]] entry with id {probe_id!r} in {MANIFEST_NAME}",
                )
            ],
            None,
            None,
        )

    state = _text(entry, "state")
    # A confirmed probe MAY later be refuted: that is how an apparatus assumption
    # found to be wrong retracts the runs it gated, which is what the cascade is
    # for. What may never happen is the reverse — a refuted probe returning to
    # confirmed — or a recorded result being silently replaced.
    allowed = (DECLARED,) if target_state == "confirmed" else (DECLARED, "confirmed")
    if state not in allowed:
        if state in ("confirmed", "refuted"):
            return (
                [
                    Diagnostic(
                        "PROBE.IMMUTABLE",
                        "error",
                        subject=probe_id,
                        hint=(
                            f"probe {probe_id} is already {state}; a refuted probe is "
                            "terminal and a confirmed one may only be refuted, never "
                            "re-confirmed or rewritten"
                        ),
                    )
                ],
                None,
                None,
            )
        return (
            [
                Diagnostic(
                    "PROBE.STATE",
                    "error",
                    subject=probe_id,
                    hint=f"probe {probe_id} is {state or 'in no state'}; only a declared probe accepts a result",
                )
            ],
            None,
            None,
        )

    text = str(result or "").strip()
    if not text:
        return (
            [
                Diagnostic(
                    "PROBE.RESULT",
                    "error",
                    subject=probe_id,
                    hint=f"probe {probe_id} needs a non-empty --result",
                )
            ],
            None,
            None,
        )

    digest, recorded, problem = _evidence(base, evidence_path)
    if problem is not None:
        return [problem], None, None

    entry["state"] = target_state
    entry["result"] = text
    entry["evidence_sha256"] = digest
    entry["evidence"] = recorded
    return [], doc, entry


def probe_confirm(
    root: str | Path,
    probe_id: str,
    result: str,
    evidence_path: str | Path | None = None,
) -> list[Diagnostic]:
    """Record a confirmation: the apparatus behaved as the question assumed.

    Only a ``declared`` probe is writable; a refuted probe can never return to
    confirmed (``PROBE.IMMUTABLE``). The result text and the evidence digest are
    written together, atomically, through the manifest seam.
    """
    diagnostics, doc, _entry = _record(root, probe_id, "confirmed", result, evidence_path)
    if diagnostics or doc is None:
        return diagnostics
    manifest.dump(doc, _manifest_path(Path(root)))
    return []


def probe_refute(
    root: str | Path,
    probe_id: str,
    result: str,
    evidence_path: str | Path | None = None,
) -> list[Diagnostic]:
    """Record a refutation and return the dependents it invalidates, append-only.

    The probe becomes ``refuted`` with its result and evidence digest; the
    returned diagnostics hold one ``PROBE.CASCADE`` (severity ``warn``) per
    dependent — the confirmatory runs consuming a pin the probe is attached to,
    their Findings, and the Verdicts citing those Findings, in a depth-first walk
    with a visited set. A cascade is a consequence, not a refusal: the refutation
    itself succeeded, so the caller exits 0 and prints the list.
    """
    diagnostics, doc, entry = _record(root, probe_id, "refuted", result, evidence_path)
    if diagnostics or doc is None or entry is None:
        return diagnostics
    dependents = _cascade(doc, _text(entry, "subject"), probe_id)
    manifest.dump(doc, _manifest_path(Path(root)))
    return dependents


# --- the refutation cascade ------------------------------------------------


def _cascade(doc: Any, subject: str, probe_id: str) -> list[Diagnostic]:
    """Depth-first invalidation: run -> Finding -> Verdict, each reported once.

    Only a probe attached to a pin cascades through runs (PRD §6.5): the runs
    that consumed that pin are the ones whose apparatus assumption is now known
    false. A probe attached to a dependency or the Thesis has no run edge in the
    manifest yet, and returns nothing. ``visited`` is keyed by object kind and id,
    so one Verdict cited by two Findings is reported once.
    """
    if not subject.startswith("pin:"):
        return []
    pin = subject[len("pin:") :].strip()
    if not pin:
        return []

    runs = [
        entry
        for entry in _entries(doc, RUN)
        if _text(entry, "class") == "confirmatory" and pin in _as_list(entry.get("pins"))
    ]
    findings_by_run: dict[str, list[Any]] = {}
    for finding in _entries(doc, FINDING):
        findings_by_run.setdefault(_text(finding, "run"), []).append(finding)
    verdicts_by_finding: dict[str, list[Any]] = {}
    for verdict in _entries(doc, VERDICT):
        for finding_id in _as_list(verdict.get("findings")):
            verdicts_by_finding.setdefault(finding_id, []).append(verdict)

    diagnostics: list[Diagnostic] = []
    visited: set[tuple[str, str]] = set()

    def visit(kind: str, ident: str, hint: str) -> None:
        key = (kind, ident)
        if not ident or key in visited:
            return
        visited.add(key)
        diagnostics.append(
            Diagnostic("PROBE.CASCADE", "warn", subject=ident, hint=hint)
        )

    def walk_verdicts(finding_id: str) -> None:
        for verdict in verdicts_by_finding.get(finding_id, []):
            verdict_id = _text(verdict, "id")
            visit(
                "verdict",
                verdict_id,
                f"verdict {verdict_id} cites finding {finding_id}, which is invalidated",
            )

    def walk_findings(run_id: str) -> None:
        for finding in findings_by_run.get(run_id, []):
            finding_id = _text(finding, "id")
            if ("finding", finding_id) in visited:
                continue
            visit(
                "finding",
                finding_id,
                f"finding {finding_id} derives from run {run_id}, which is invalidated",
            )
            walk_verdicts(finding_id)

    for run in runs:
        run_id = _text(run, "id")
        if ("run", run_id) in visited:
            continue
        visit(
            "run",
            run_id,
            f"confirmatory run {run_id} consumed pin {pin}, whose probe {probe_id} is refuted",
        )
        walk_findings(run_id)
    return diagnostics


# --- verdict acceptance -----------------------------------------------------


def _verdict_entry(doc: Any, verdict_id: str) -> Any | None:
    for entry in _entries(doc, VERDICT):
        if _text(entry, "id") == verdict_id:
            return entry
    return None


def _acceptance_outcome(
    verdict_id: str, recorded: str, given: str
) -> tuple[str, Diagnostic | None]:
    """The outcome an accepted Verdict records: ``--outcome``, else the one on record."""
    if given.strip():
        chosen = verdict_outcome(given)
        if chosen:
            return chosen, None
        return "", Diagnostic(
            "VERDICT.OUTCOME",
            "error",
            subject=verdict_id,
            hint=f"outcome {given!r} is not one of {', '.join(VERDICT_OUTCOMES)}",
        )
    chosen = verdict_outcome(recorded)
    if chosen:
        return chosen, None
    hint = (
        f"verdict {verdict_id} records outcome {recorded!r}, not one of"
        f" {', '.join(VERDICT_OUTCOMES)}"
        if recorded.strip()
        else (
            f"verdict {verdict_id} records no outcome; pass --outcome with the"
            f" decision it records: {', '.join(VERDICT_OUTCOMES)}"
        )
    )
    return "", Diagnostic("VERDICT.OUTCOME", "error", subject=verdict_id, hint=hint)


def verdict_accept(root: str | Path, verdict_id: str, outcome: str = "") -> list[Diagnostic]:
    """Accept one proposed Verdict, recording the outcome it decides (R6).

    The state gate comes first: only a ``proposed`` Verdict accepts a decision
    (``VERDICT.STATE``, read from the lifecycle). Acceptance records an outcome —
    ``--outcome`` when given, otherwise the one the Verdict already carries — and
    refuses when none is on record (``VERDICT.OUTCOME``). The Verdict, Finding and
    Review rules are then judged over the prospective manifest through
    :func:`julian.validate.verdict_gate`, so an acceptance that would leave
    ``julian check`` failing (no cited Finding, a tier above the weakest cited
    evidence, a TODO placeholder, a cited Finding whose run is invalidated, a
    blocking Review) is refused with that same diagnostic and the manifest keeps
    its bytes.
    """
    base = Path(root)
    doc, problems = _load(base)
    if doc is None:
        return problems
    entry = _verdict_entry(doc, verdict_id)
    if entry is None:
        return [
            Diagnostic(
                "VERDICT.UNKNOWN",
                "error",
                subject=verdict_id,
                hint=f"no [[verdict]] entry with id {verdict_id!r} in {MANIFEST_NAME}",
            )
        ]
    state = _text(entry, "state")
    if not can_transition("verdict", state, "accepted"):
        return [
            Diagnostic(
                "VERDICT.STATE",
                "error",
                subject=verdict_id,
                hint=(
                    f"verdict {verdict_id} is {state or 'in no state'}; only a proposed"
                    " Verdict is accepted"
                ),
            )
        ]
    chosen, problem = _acceptance_outcome(verdict_id, _text(entry, "outcome"), outcome)
    if problem is not None:
        return [problem]

    facts, problems = validate.load_facts(base)
    if facts is None:
        return problems
    prospective = {key: value for key, value in entry.items()}
    prospective["state"] = "accepted"
    prospective["outcome"] = chosen
    gate = validate.verdict_gate(facts, prospective)
    if gate:
        return gate

    entry["state"] = "accepted"
    entry["outcome"] = chosen
    manifest.dump(doc, _manifest_path(base))
    return []
