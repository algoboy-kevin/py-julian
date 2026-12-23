"""The pure validation engine: the eight fail-closed rules, cascades, doctor, gate.

PRD §6.4 lists what must fail closed. This module states each rule once, as a
function over a :class:`Facts` value — the parsed manifest, the parsed run
manifests, probe states, pin and dependency verification results, the README
text, the handover table and (for ``doctor``) a directory listing. Nothing here
reads a file, runs git or touches the network except :func:`load_facts`, the
single I/O boundary; :func:`check` is that loader plus :func:`evaluate`, so every
rule can be tested by constructing facts directly.

The rules and their codes (``subject`` is always an object id, never a path):

1. ``PIN.MISMATCH`` / ``PIN.MISSING`` / ``PIN.REMOTE_UNVERIFIABLE`` — a pin or
   dependency whose fingerprint no longer matches, or whose remote copy has not
   been verified.
2. ``FINDING.ORPHAN`` — a Finding whose Run is missing, failed, incomplete,
   invalidated, or exploratory (when the Finding is attested).
   ``FINDING.TODO`` — an attested Finding still holding a template placeholder.
3. ``RUN.DIRTY_TREE`` — a confirmatory **or verification** run from a dirty
   tree (PRD §6.4 rule 3 names both; ``runs.py`` covers confirmatory only).
4. ``CLAIM.UNFROZEN`` / ``CLAIM.PROTOCOL_DRIFT`` — a confirmatory run against an
   unfrozen, superseded or wrong-revision Claim, or a Claim whose recorded
   fingerprint or protocol digest no longer matches its body.
5. ``PROBE.BLOCKING`` — a confirmatory or verification run while a required
   Probe (attached to the Thesis, to a consumed pin, or to a consumed engine)
   is not confirmed.
6. ``VERDICT.TIER`` / ``VERDICT.NO_FINDING`` — a Verdict above its weakest cited
   Finding or an unresolved ablation ceiling, or one that cites nothing while
   claiming more than inconclusive. ``VERDICT.OUTCOME`` — an outcome outside
   accept / refute / inconclusive. ``VERDICT.NON_CLAIMS`` — an accepted Verdict
   with no does-not-establish section. ``VERDICT.TODO`` — an accepted Verdict,
   or a Finding it cites, still holding a template placeholder.
7. ``RELEASE.UNVERIFIED_PIN`` / ``RELEASE.LOCAL_ONLY_OUTPUT`` /
   ``RELEASE.MANIFEST_DRIFT`` — a Release (or a retirement) over an unverified
   pin, a local-only Finding output, or a run manifest that no longer matches
   its recorded digest.
8. ``REVIEW.BLOCKING`` — a promotion facing an open high-severity Review.
9. ``DS.PRODUCER`` / ``DS.PROVENANCE`` / ``DS.CYCLE`` — a derived dataset's
   provenance (S21): a producer run that is not ``verified``, a ``derived_from``
   edge with no source pin or one that closes a cycle, and either key on a
   dataset whose role is not ``derived``.

Cascades are reported, never enforced: ``CASCADE.PROBE_RUN``,
``CASCADE.PROBE_FINDING``, ``CASCADE.PROBE_VERDICT``, ``CASCADE.PROBE_RELEASE``,
``CASCADE.PIN_DESCENDANT`` and ``CASCADE.PIN_RUN`` are warnings that name each
object a refuted Probe or an invalidated parent pin reaches. The build fails on
the error diagnostics; the cascade trace tells a reader what the append-only
invalidation already implies.

:func:`doctor` adds the doctor-only checks (unmanaged files, template drift,
stale runs, stale handover, duplicate ids, the ``docs/`` boundary and single-copy
pins); all are warnings, and warnings never fail a build (PRD §5.4). A
:class:`Diagnostic` carries no message body, so the fix lives in ``hint``.

Ordering is deterministic: errors first, then the cascade chain in invalidation
order, then by code, subject and hint. The same facts always produce the same
list.
"""

from __future__ import annotations

import datetime as _dt
import json
import re
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import Any, Iterable, Mapping, Sequence

from julian import hashing, manifest, pins, readme, runs, templates
from julian.model import TIER_RANK, VERDICT_OUTCOMES, Diagnostic, verdict_outcome

__all__ = [
    "Facts",
    "TRANSITIONS",
    "MANIFEST_NAME",
    "PIN_MATCH",
    "PIN_MISMATCH",
    "PIN_MISSING",
    "PIN_UNVERIFIABLE",
    "PIN_LFS_POINTER",
    "PIN_LOCAL_ABSENT",
    "load_facts",
    "protocol_path",
    "load_protocol",
    "evaluate",
    "check",
    "check_report",
    "doctor",
    "gate",
    "release_gate",
    "verdict_gate",
    "prospective_release",
    "release_scope",
    "CONCLUDED_STAGES",
]

#: The one manifest a repository has (AGENTS.md: no sidecar of truth).
MANIFEST_NAME = "RESEARCH.toml"

#: Pin/dependency verification outcomes a caller injects into :class:`Facts`.
PIN_MATCH = "match"
PIN_MISMATCH = "mismatch"
PIN_MISSING = "missing"
PIN_UNVERIFIABLE = "unverifiable"
PIN_LFS_POINTER = "lfs_pointer"
PIN_LOCAL_ABSENT = "local_absent"

#: Run classes that carry evidence and must satisfy the run rules.
EVIDENCE_CLASSES = ("confirmatory", "verification")

#: Claim states that a confirmatory run may bind to (PRD §6.3).
USABLE_CLAIM_STATES = ("frozen", "adjudicated")

#: Claim states that forbid new evidence.
DEAD_CLAIM_STATES = ("draft", "superseded", "withdrawn")

#: Run states that can never support a Finding (PRD §6.4 rule 2).
ORPHANING_RUN_STATES = ("failed", "incomplete", "invalidated")

#: Run states a new Release never freezes (PRD §6.3, R7.2).
DEAD_RUN_STATES = ("invalidated",)

#: README stages a Release may be published from (PRD §7).
CONCLUDED_STAGES = ("concluded", "retired")

#: Transitions :func:`gate` understands (PRD §9).
TRANSITIONS = ("freeze", "verify", "release", "retire")

#: Review severities that block a promotion (PRD §6.4 rule 8).
BLOCKING_SEVERITIES = ("high", "critical", "blocker")

#: Kinds a doctor pass requires a template from (PRD §8, template res-v3).
TEMPLATE_VERSION = "res-v3"

#: The 24 h staleness threshold for a ``recorded`` run (doctor, PRD §6.3 D4).
STALE_AFTER_HOURS = 24

#: Root files a res-v3 scaffold writes; anything else at the root is unmanaged.
MANAGED_ROOT_FILES = frozenset(
    {"RESEARCH.toml", "README.md", "run.py", "Makefile", ".gitignore"}
)

#: Directories a research repository owns (PRD §2.3, §7, §8); the repository
#: owns code too (PRD §2), so the conventional code roots are managed.
MANAGED_PREFIXES = (
    "notes/",
    "data/",
    "runs/",
    "releases/",
    "deps/",
    "experiments/",
    "src/",
    "tests/",
    "fixtures/",
)

#: A directory that is always a boundary violation, never "unmanaged" (PRD §2.3).
BOUNDARY_PREFIXES = ("docs/", ".david/")

#: Cascade order: the append-only invalidation chain, run to release.
CASCADE_ORDER = (
    "CASCADE.PROBE_RUN",
    "CASCADE.PROBE_FINDING",
    "CASCADE.PROBE_VERDICT",
    "CASCADE.PROBE_RELEASE",
    "CASCADE.PIN_DESCENDANT",
    "CASCADE.PIN_RUN",
)

#: Prefixes a dataset-level ``producer`` may carry. The pin-level record writes
#: ``run:<id>`` and S21's example writes the bare id; both name the same run.
PRODUCER_PREFIXES = ("run:",)

#: Diagnostic-code prefixes each transition filters on.
_TRANSITION_CODES: dict[str, tuple[str, ...]] = {
    "freeze": ("CLAIM.", "REVIEW."),
    "verify": ("RUN.", "CLAIM.", "PROBE.", "FINDING.", "REVIEW."),
    "release": (
        "PIN.",
        "FINDING.",
        "VERDICT.",
        "PROBE.",
        "RELEASE.",
        "REVIEW.",
        "RUN.",
        "CLAIM.",
    ),
    "retire": (
        "PIN.",
        "FINDING.",
        "VERDICT.",
        "PROBE.",
        "RELEASE.",
        "REVIEW.",
        "RUN.",
        "CLAIM.",
    ),
}

_CLAIM_REF = re.compile(r"^(?P<id>[^@\s]+)(?:@rev(?P<rev>\d+))?$")


# --- facts -----------------------------------------------------------------


@dataclass(frozen=True)
class Facts:
    """Everything the rules may look at, and nothing else.

    ``manifest`` is the plain (``tomlkit`` unwrapped) ``RESEARCH.toml``;
    ``runs`` maps a run id to its parsed ``runs/<id>/manifest.toml``.
    ``probe_states`` overrides a manifest probe's state (a caller may have
    recorded a later answer). ``pin_checks`` and ``dependency_checks`` map a pin
    name / dependency subject to one of :data:`PIN_MATCH`, :data:`PIN_MISMATCH`,
    :data:`PIN_MISSING`, :data:`PIN_UNVERIFIABLE`, :data:`PIN_LFS_POINTER` or
    :data:`PIN_LOCAL_ABSENT`. ``pin_datasets`` maps a pin name to the dataset it
    names (``self`` included), ``not_rehashed`` lists the pins whose dataset is
    absent — so a green run over zero bytes is visible (S17) — and
    ``absent_severity`` grades ``PIN.LOCAL_ABSENT`` for the verb in force:
    ``warn`` under ``check``/``doctor``/``data status``, ``error`` where the
    bytes are needed. ``pin_source_gaps`` maps a pin name to the
    ``(member, gap count)`` pairs of its members whose own JSON manifest declares
    gaps or ``complete = false`` (see :func:`julian.pins.source_declared_gaps`).
    ``protocols`` maps a Claim reference (``C1@rev2``) to the
    evaluation-protocol mapping whose digest the Claim records.

    ``manifest_digests`` maps a run id to the digest of its run manifest as it
    exists now (the Release records the digest it froze). ``output_durability``
    maps a Finding output digest to whether a durable copy exists; an absent
    entry means "not recorded", which is never an error. ``files`` is a
    repository-relative directory listing for :func:`doctor`, ``gitignore`` the
    root ``.gitignore`` body whose ignored paths are not repository content, and
    ``now`` is the clock reference for the 24 h staleness rule (``None`` reads
    the clock — :func:`evaluate` never consults it).
    """

    manifest: Mapping[str, Any] = field(default_factory=dict)
    runs: Mapping[str, Mapping[str, Any]] = field(default_factory=dict)
    probe_states: Mapping[str, str] = field(default_factory=dict)
    pin_checks: Mapping[str, str] = field(default_factory=dict)
    dependency_checks: Mapping[str, str] = field(default_factory=dict)
    protocols: Mapping[str, Mapping[str, Any]] = field(default_factory=dict)
    readme: str = ""
    handover: Mapping[str, Any] | None = None
    manifest_digests: Mapping[str, str] = field(default_factory=dict)
    output_durability: Mapping[str, bool] = field(default_factory=dict)
    files: Sequence[str] = ()
    gitignore: str = ""
    now: _dt.datetime | None = None
    pin_datasets: Mapping[str, str] = field(default_factory=dict)
    pin_source_gaps: Mapping[str, tuple[tuple[str, int], ...]] = field(default_factory=dict)
    not_rehashed: Sequence[str] = ()
    absent_severity: str = "warn"

    def entries(self, kind: str) -> list[Mapping[str, Any]]:
        """The ``[[<kind>]]`` entries of the manifest, as plain mappings."""
        return _entries(self.manifest, kind)


# --- small readers ----------------------------------------------------------


def _plain(value: Any) -> Any:
    """Return a plain Python value, unwrapping ``tomlkit`` items."""
    if isinstance(value, Mapping):
        return {str(key): _plain(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [_plain(item) for item in value]
    unwrap = getattr(value, "unwrap", None)
    if callable(unwrap):
        unwrapped = unwrap()
        if unwrapped is not value:
            return _plain(unwrapped)
    return value


def _entries(document: Any, kind: str) -> list[Mapping[str, Any]]:
    """Return the mapping entries of ``document[kind]``; tolerate anything."""
    if not hasattr(document, "get"):
        return []
    value = document.get(kind)
    if not isinstance(value, (list, tuple)):
        return []
    return [item for item in value if hasattr(item, "get")]


def _text(value: Any) -> str:
    """Return ``value`` as a stripped string (``tomlkit`` items included)."""
    plain = _plain(value)
    if plain is None:
        return ""
    if isinstance(plain, str):
        return plain.strip()
    return str(plain).strip()


def _ids(value: Any) -> list[str]:
    """Return the distinct non-empty id strings in ``value``, in order.

    A mapping's keys are its ids: a Release's ``manifests`` table maps run id to
    digest, and the ids are what its rules need.
    """
    plain = _plain(value)
    if isinstance(plain, str):
        return [plain.strip()] if plain.strip() else []
    if isinstance(plain, Mapping):
        return [str(key).strip() for key in plain if str(key).strip()]
    if not isinstance(plain, (list, tuple)):
        return []
    found: dict[str, None] = {}
    for item in plain:
        text = _text(item)
        if text:
            found.setdefault(text, None)
    return list(found)


def _flag(value: Any) -> bool:
    """Truthiness that treats a missing key as false."""
    return bool(_plain(value))


#: The marker `new <kind>` writes into a field the template cannot fill (R5, R6).
TODO_PLACEHOLDER = "TODO"


def _is_placeholder(value: Any) -> bool:
    """True when ``value`` is the ``TODO`` text a template leaves behind."""
    text = _text(value)
    return text == TODO_PLACEHOLDER or text.startswith(TODO_PLACEHOLDER + ":")


def _placeholder_fields(obj: Any, prefix: str = "") -> list[str]:
    """Dotted paths of the fields in ``obj`` that still hold a TODO placeholder."""
    plain = _plain(obj)
    if isinstance(plain, Mapping):
        return [
            path
            for key, value in plain.items()
            for path in _placeholder_fields(value, f"{prefix}{key}.")
        ]
    if isinstance(plain, (list, tuple)):
        return [
            path
            for index, item in enumerate(plain)
            for path in _placeholder_fields(item, f"{prefix}{index}.")
        ]
    return [prefix.rstrip(".")] if _is_placeholder(plain) else []


def _claim_ref(value: Any) -> tuple[str, int | None]:
    """Split ``C1@rev2`` into ``("C1", 2)``; ``("@rev")`` is not required."""
    text = _text(value)
    match = _CLAIM_REF.match(text)
    if match is None:
        return text, None
    revision = match.group("rev")
    return match.group("id"), (int(revision) if revision is not None else None)


def _tier_rank(value: Any) -> int | None:
    """Return the rank of an evidence tier, or ``None`` when it is unknown."""
    return TIER_RANK.get(_text(value))


def _claim_revision(entry: Mapping[str, Any]) -> int | None:
    value = entry.get("rev")
    if value is None:
        return None
    try:
        return int(value)
    except (TypeError, ValueError):
        return None


def claim_ref_key(claim_id: str, revision: Any) -> str:
    """The reference one Claim revision is filed under: ``C1@rev2``."""
    return f"{claim_id}@rev{revision}"


def claim_entry(manifest_doc: Mapping[str, Any], ref: str) -> Mapping[str, Any] | None:
    """The Claim entry ``ref`` names: that revision, else the highest revision on record."""
    claim_id, revision = _claim_ref(ref)
    entries = [
        entry
        for entry in _entries(manifest_doc, "claim")
        if _text(entry.get("id")) == claim_id
    ]
    if not entries:
        return None
    if revision is not None:
        for entry in entries:
            if _claim_revision(entry) == revision:
                return entry
    return max(entries, key=lambda entry: _claim_revision(entry) or 0)


def _run_index(facts: Facts) -> dict[str, Mapping[str, Any]]:
    """Return every known run, the run manifests winning over the mirror.

    ``RESEARCH.toml`` carries a ``[[run]]`` summary for each recorded run and
    ``runs/<id>/manifest.toml`` is the immutable record. The latter is
    authoritative, but a hand-made manifest entry with no file still has to be
    judged — a Finding citing it is exactly the missing-run case of rule 2.
    """
    merged: dict[str, Mapping[str, Any]] = {}
    for entry in facts.entries("run"):
        run_id = _text(entry.get("id"))
        if run_id:
            merged[run_id] = entry
    for run_id, document in facts.runs.items():
        key = _text(run_id)
        if key and hasattr(document, "get"):
            merged[key] = document
    return merged


def _probes(facts: Facts) -> list[Mapping[str, Any]]:
    """Return probes as mappings with ``state`` replaced by a recorded answer."""
    probes: list[Mapping[str, Any]] = []
    for entry in facts.entries("probe"):
        probe = dict(entry)
        probe_id = _text(entry.get("id"))
        if probe_id and probe_id in facts.probe_states:
            probe["state"] = facts.probe_states[probe_id]
        probes.append(probe)
    return probes


def _probe_target(subject: Any) -> tuple[str, str]:
    """Return ``(kind, target)`` for a probe ``subject`` (``pin:``, ``engine:``)."""
    text = _text(subject)
    for prefix, kind in (
        ("pin:", "pin"),
        ("dependency:", "dependency"),
        ("engine:", "dependency"),
    ):
        if text.startswith(prefix):
            return kind, text[len(prefix) :].strip()
    return "thesis", ""


def _run_pins(run: Mapping[str, Any]) -> set[str]:
    """Return the pin names a run records it consumed."""
    return set(_ids(run.get("pins")))


def _run_engines(run: Mapping[str, Any]) -> set[str]:
    """Return the dependency/engine subjects a run records it consumed."""
    for key in ("requires", "dependencies", "engines"):
        found = _ids(run.get(key))
        if found:
            return set(found)
    return set()


def _probe_gates(probe: Mapping[str, Any], run: Mapping[str, Any]) -> bool:
    """True when ``probe`` is attached to something ``run`` consumed.

    A probe on the Thesis gates every evidence run. A probe on a pin gates the
    runs that record that pin. A probe on a dependency or engine gates the runs
    that record it; a run that records no dependency at all is treated as
    consuming the declared engines, because the alternative is to let an
    unrecorded engine pass silently (PRD §6.4 rule 5, decision 15).
    """
    kind, target = _probe_target(probe.get("subject"))
    if kind == "thesis":
        return True
    if kind == "pin":
        return target in _run_pins(run)
    engines = _run_engines(run)
    if not engines:
        # A run that records no engine is treated as consuming the declared
        # engines: the alternative is to let an unrecorded engine pass silently.
        return True
    return target in engines


def _dependency_subject(entry: Mapping[str, Any]) -> str:
    """Return the id-shaped subject of a ``[[requires]]`` entry."""
    repo = _text(entry.get("repo"))
    release = _text(entry.get("release"))
    return f"{repo}@{release}" if release else repo


def _sorted(diagnostics: Iterable[Diagnostic]) -> list[Diagnostic]:
    """Return diagnostics in the documented deterministic order."""

    def key(diagnostic: Diagnostic) -> tuple[int, int, str, str, str]:
        if diagnostic.is_error:
            return (0, 0, diagnostic.code, diagnostic.subject, diagnostic.hint)
        if diagnostic.code in CASCADE_ORDER:
            return (
                1,
                1 + CASCADE_ORDER.index(diagnostic.code),
                diagnostic.code,
                diagnostic.subject,
                diagnostic.hint,
            )
        return (1, 0, diagnostic.code, diagnostic.subject, diagnostic.hint)

    return sorted(diagnostics, key=key)


# --- rule 1: pins and dependencies -----------------------------------------


def _rule_pins(facts: Facts) -> list[Diagnostic]:
    """Rule 1 — any fingerprint mismatch on a pin or Dependency, local or remote.

    A mismatch names the pin and both fingerprints. A pin that records a remote
    copy but not its verification is ``PIN.REMOTE_UNVERIFIABLE``: the bytes on
    the artifact host are the only durable copy, and an unread remote is never
    assumed (PRD §6.4 rule 1, §10, use case K4). A pin recorded ``complete``
    whose own member manifest declares gaps or ``complete = false`` is
    ``PIN.SOURCE_INCOMPLETE`` — a warning, because a partial capture is a fact to
    state, but the pin record must not overstate the data it pins.
    """
    diagnostics: list[Diagnostic] = []
    for entry in facts.entries("data"):
        name = _text(entry.get("name"))
        if not name:
            continue
        state = facts.pin_checks.get(name)
        if state == PIN_LFS_POINTER:
            diagnostics.append(
                Diagnostic(
                    "PIN.LFS_POINTER",
                    "error",
                    subject=name,
                    hint=(
                        f"pin {name!r}: a member is an unfetched git-lfs pointer, so"
                        " the pinned bytes are not present; run `git lfs pull` or"
                        " `julian data fetch`"
                    ),
                )
            )
        elif state == PIN_MISMATCH:
            diagnostics.append(
                Diagnostic(
                    "PIN.MISMATCH",
                    "error",
                    subject=name,
                    hint=(
                        f"pin {name!r}: the bytes no longer match the recorded sha256;"
                        " re-hash them, and if they changed mint a new pin"
                        " (PRD §6.4 rule 1)"
                    ),
                )
            )
        elif state == PIN_MISSING:
            diagnostics.append(
                Diagnostic(
                    "PIN.MISSING",
                    "error",
                    subject=name,
                    hint=(
                        f"pin {name!r}: a member is absent, so the fingerprint cannot be"
                        " re-derived; restore the bytes or record the pin as invalidated"
                    ),
                )
            )
        elif state == PIN_LOCAL_ABSENT:
            dataset = facts.pin_datasets.get(name) or pins.SELF
            diagnostics.append(
                Diagnostic(
                    "PIN.LOCAL_ABSENT",
                    facts.absent_severity,
                    subject=name,
                    hint=(
                        f"pin {name!r} reads dataset {dataset!r}, which is not on this"
                        f" machine, so it was not re-hashed; run `julian data fetch"
                        f" {dataset}` or point julian at an existing checkout with"
                        f" `julian data adopt {dataset} <path>` (S17)"
                    ),
                )
            )
        remote = _text(entry.get("remote"))
        verified = _flag(entry.get("verified"))
        if (
            remote
            and not verified
            and state not in (PIN_MISMATCH, PIN_LFS_POINTER)
        ):
            diagnostics.append(
                Diagnostic(
                    "PIN.REMOTE_UNVERIFIABLE",
                    "error",
                    subject=name,
                    hint=(
                        f"pin {name!r} records remote {remote} but its remote fingerprint"
                        f" has not been verified; run `julian pin verify {name} --remote`"
                        " (pass `--revision <sha>` when the remote is not the study's"
                        " own repository), or declare the dataset with `julian dataset"
                        " add <id> --repo <identity> --role <role> --revision <sha>"
                        " --visibility <visibility>`, adopt its checkout with"
                        " `julian data adopt <id> <path>` and re-pin with"
                        f" `julian pin add {name} --replace --dataset <id>`"
                        " (S16, PRD §6.4 rule 1)"
                    ),
                )
            )
        source_gaps = facts.pin_source_gaps.get(name, ())
        if source_gaps and _flag(entry.get("complete")):
            total = sum(count for _, count in source_gaps)
            detail = f"{total} gap{'' if total == 1 else 's'}" if total else "complete = false"
            diagnostics.append(
                Diagnostic(
                    "PIN.SOURCE_INCOMPLETE",
                    "warn",
                    subject=name,
                    hint=(
                        f"pin {name!r} records complete = true, but {len(source_gaps)} of"
                        f" its members declare {detail} in their own manifest (e.g."
                        f" {source_gaps[0][0]}); record them with `julian pin gaps"
                        f" {name} --record <file>`"
                    ),
                )
            )

    for entry in facts.entries("requires"):
        subject = _dependency_subject(entry)
        state = (
            facts.dependency_checks.get(subject)
            or facts.dependency_checks.get(_text(entry.get("repo")))
            or PIN_MATCH
        )
        if state == PIN_MISMATCH:
            diagnostics.append(
                Diagnostic(
                    "PIN.MISMATCH",
                    "error",
                    subject=subject,
                    hint=(
                        f"dependency {subject} no longer matches the recorded sha256;"
                        " pin the verified revision, never a moving ref (PRD §6.4 rule 1)"
                    ),
                )
            )
        elif state == PIN_MISSING:
            diagnostics.append(
                Diagnostic(
                    "PIN.MISSING",
                    "error",
                    subject=subject,
                    hint=f"dependency {subject}: the pinned snapshot is absent",
                )
            )
    return diagnostics


# --- rule 2: orphan findings -----------------------------------------------


def _rule_findings(facts: Facts) -> list[Diagnostic]:
    """Rule 2 — a Finding whose Run cannot support it.

    Missing, failed, incomplete and invalidated runs orphan every Finding;
    an exploratory run orphans an *attested* Finding, because exploration is
    free and attestation is not (PRD §5.9). A Finding already marked invalidated
    is the append-only record of that history, not a new failure.
    """
    diagnostics: list[Diagnostic] = []
    run_index = _run_index(facts)
    for finding in facts.entries("finding"):
        finding_id = _text(finding.get("id"))
        if not finding_id:
            continue
        state = _text(finding.get("state"))
        if state == "invalidated":
            continue
        if state == "attested":
            placeholders = _placeholder_fields(finding)
            if placeholders:
                diagnostics.append(
                    Diagnostic(
                        "FINDING.TODO",
                        "error",
                        subject=finding_id,
                        hint=(
                            f"finding {finding_id} is attested but still holds the"
                            f" template's TODO in {', '.join(placeholders)}; a Finding"
                            " records what its run measured (R5)"
                        ),
                    )
                )
        run_id = _text(finding.get("run"))
        run = run_index.get(run_id)
        reason = ""
        if not run_id:
            reason = "it names no run"
        elif run is None:
            reason = f"run {run_id!r} is not recorded in this repository"
        else:
            run_state = _text(run.get("state"))
            run_class = _text(run.get("class") or run.get("run_class"))
            if run_state in ORPHANING_RUN_STATES:
                reason = f"run {run_id!r} is {run_state}"
            elif run_class == "exploratory" and state == "attested":
                reason = (
                    f"run {run_id!r} is exploratory; an exploratory run cannot"
                    " attest a Finding"
                )
        if reason:
            diagnostics.append(
                Diagnostic(
                    "FINDING.ORPHAN",
                    "error",
                    subject=finding_id,
                    hint=(
                        f"finding {finding_id} cannot stand: {reason}."
                        " Record a Finding against a verified confirmatory run"
                        " (PRD §6.4 rule 2)"
                    ),
                )
            )
    return diagnostics


# --- rule 3: dirty tree ----------------------------------------------------


def _rule_runs(facts: Facts) -> list[Diagnostic]:
    """Rule 3 — a confirmatory **or verification** run from a dirty tree.

    ``runs.py`` reports the confirmatory half; PRD §6.4 rule 3 names both, and a
    verification run from an uncommitted tree proves the re-run, not the code.
    """
    diagnostics: list[Diagnostic] = []
    for run_id, run in sorted(_run_index(facts).items()):
        run_class = _text(run.get("class") or run.get("run_class"))
        if run_class not in EVIDENCE_CLASSES:
            continue
        tree = _text(run.get("tree"))
        if tree == "clean":
            continue
        diagnostics.append(
            Diagnostic(
                "RUN.DIRTY_TREE",
                "error",
                subject=run_id,
                hint=(
                    f"{run_class} run {run_id} recorded tree {tree or 'unrecorded'!r};"
                    " only a run from a clean tree is evidence — commit, then re-run"
                    " (PRD §6.4 rule 3)"
                ),
            )
        )
    return diagnostics


# --- rule 3b: the run record itself ----------------------------------------


def _rule_run_records(facts: Facts) -> list[Diagnostic]:
    """A ``[[run]]`` in the index whose ``runs/<id>/manifest.toml`` is missing.

    The index says the run happened; the manifest is the immutable record of what
    it did. When the record is gone the index is a claim with nothing behind it,
    which is precisely the state a study must not ship in. An exploratory run is
    a warning (it never attested anything), a confirmatory or verification run is
    an error: its evidence cannot be reconstructed from a summary line.
    """
    diagnostics: list[Diagnostic] = []
    for entry in facts.entries("run"):
        run_id = _text(entry.get("id"))
        if not run_id or run_id in facts.runs:
            continue
        run_class = _text(entry.get("class"))
        severity = "error" if run_class in EVIDENCE_CLASSES else "warn"
        diagnostics.append(
            Diagnostic(
                "RUN.NO_MANIFEST",
                severity,
                subject=run_id,
                hint=(
                    f"{run_class or 'unclassified'} run {run_id} is listed in the "
                    f"manifest but runs/{run_id}/manifest.toml does not exist; the "
                    "index is a summary, the manifest is the record"
                ),
            )
        )
    return diagnostics


# --- rule 4: claim freeze and protocol -------------------------------------


def _rule_claims(facts: Facts) -> list[Diagnostic]:
    """Rule 4 — a confirmatory run against an unfrozen or altered Claim revision.

    The run names ``C1@rev2``; the manifest must hold that Claim, at that
    revision, in a frozen (or adjudicated) state. The Claim's own fingerprint is
    recomputed from its body, and when the evaluation-protocol mapping is
    available its digest must equal the recorded ``protocol`` — otherwise the
    protocol was edited after the lock (PRD §6.3, §6.4 rule 4).
    """
    diagnostics: list[Diagnostic] = []
    reported: dict[tuple[str, str], str] = {}
    for run_id, run in sorted(_run_index(facts).items()):
        if _text(run.get("class") or run.get("run_class")) != "confirmatory":
            continue
        claim_id, revision = _claim_ref(run.get("claim"))
        if not claim_id:
            continue
        claim = claim_entry(facts.manifest, _text(run.get("claim")))
        reason = ""
        code = "CLAIM.UNFROZEN"
        if claim is None:
            reason = f"run {run_id!r} names claim {claim_id!r}, which is not recorded"
        else:
            state = _text(claim.get("state"))
            if state in DEAD_CLAIM_STATES or state not in USABLE_CLAIM_STATES:
                reason = (
                    f"claim {claim_id} is {state or 'unstated'}; a confirmatory run"
                    " binds a frozen revision"
                )
            else:
                current_rev = claim.get("rev")
                if revision is not None and current_rev not in (None, ""):
                    try:
                        stored_rev: int | None = int(current_rev)
                    except (TypeError, ValueError):
                        stored_rev = None
                    if stored_rev is not None and stored_rev != revision:
                        reason = (
                            f"run {run_id!r} reads rev{revision}, the current revision"
                            f" is rev{current_rev}; freeze a new revision and run again"
                        )
                if not reason:
                    digest = hashing.claim_digest(
                        _text(claim.get("statement")),
                        _text(claim.get("falsifier")),
                        _text(claim.get("decision")),
                        _text(claim.get("protocol")),
                    )
                    recorded = _text(claim.get("sha256"))
                    protocol = facts.protocols.get(claim_ref_key(claim_id, claim.get("rev")))
                    protocol_now = (
                        hashing.protocol_digest(protocol) if protocol is not None else ""
                    )
                    if recorded and digest != recorded:
                        code = "CLAIM.PROTOCOL_DRIFT"
                        reason = (
                            f"claim {claim_id}'s recorded fingerprint {recorded} no longer"
                            f" matches its body ({digest}); the frozen text was edited"
                            " after the anchor"
                        )
                    elif protocol is not None and protocol_now != _text(claim.get("protocol")):
                        code = "CLAIM.PROTOCOL_DRIFT"
                        reason = (
                            f"claim {claim_id}'s protocol digest {_text(claim.get('protocol'))}"
                            f" no longer matches the protocol file ({protocol_now})"
                        )
        if not reason:
            continue
        key = (code, claim_id)
        if key in reported:
            continue
        reported[key] = reason
        diagnostics.append(
            Diagnostic(
                code,
                "error",
                subject=claim_id,
                hint=(
                    f"{reason}. Freeze the revision with its falsifier, decision rule and"
                    " protocol before recording confirmatory evidence (PRD §6.4 rule 4)"
                ),
            )
        )
    return diagnostics


# --- rule 5: probe gating --------------------------------------------------


def _rule_probes(facts: Facts) -> list[Diagnostic]:
    """Rule 5 — an evidence run while a required Probe is not confirmed.

    Required means attached to the Thesis, to a pin the run consumed, or to an
    engine/dependency it consumed (PRD §6.4 rule 5, decision 15). A declared
    probe is unconfirmed; a refuted or expired one is not a pass either.
    """
    diagnostics: list[Diagnostic] = []
    blockers = [probe for probe in _probes(facts) if _text(probe.get("state")) != "confirmed"]
    if not blockers:
        return diagnostics
    for run_id, run in sorted(_run_index(facts).items()):
        run_class = _text(run.get("class") or run.get("run_class"))
        if run_class not in EVIDENCE_CLASSES:
            continue
        for probe in blockers:
            if not _probe_gates(probe, run):
                continue
            probe_id = _text(probe.get("id"))
            state = _text(probe.get("state"))
            diagnostics.append(
                Diagnostic(
                    "PROBE.BLOCKING",
                    "error",
                    subject=run_id,
                    hint=(
                        f"{run_class} run {run_id} consumes {_text(probe.get('subject')) or 'the thesis'}"
                        f" and probe {probe_id} is {state or 'unstated'}; confirm the probe"
                        " or record the run as exploratory (PRD §6.4 rule 5)"
                    ),
                )
            )
    return diagnostics


# --- rule 6: verdict tier --------------------------------------------------


def _ablation_ceiling(obj: Mapping[str, Any]) -> int | None:
    """Return the weakest unresolved ablation ceiling of ``obj``, if any.

    An ablation is a label (a string) or a mapping. Only a mapping that declares
    a ``ceiling`` (or ``tier``) and is not marked ``resolved: true`` caps the
    claim; a descriptive label is a record, not a limit (PRD §6.4 rule 6).
    """
    ceilings: list[int] = []
    ablations = _plain(obj.get("ablations"))
    if isinstance(ablations, (list, tuple)):
        for entry in ablations:
            if not isinstance(entry, Mapping):
                continue
            if entry.get("resolved") is True:
                continue
            rank = _tier_rank(entry.get("ceiling") or entry.get("tier"))
            if rank is not None:
                ceilings.append(rank)
    if _plain(obj.get("ceiling_resolved")) is not True:
        rank = _tier_rank(obj.get("ceiling"))
        if rank is not None:
            ceilings.append(rank)
    return min(ceilings) if ceilings else None


def _accepted_placeholders(
    verdict: Mapping[str, Any],
    verdict_id: str,
    findings: Mapping[str, Mapping[str, Any]],
) -> list[Diagnostic]:
    """``VERDICT.TODO`` — an accepted Verdict, or a Finding it cites, still saying TODO.

    Acceptance is what turns a proposed template into a judgement, so an accepted
    Verdict that still holds the template's placeholder — or rests on a Finding
    that does — has not adjudicated anything (R5, R6).
    """
    diagnostics: list[Diagnostic] = []
    held = _placeholder_fields(verdict)
    if held:
        diagnostics.append(
            Diagnostic(
                "VERDICT.TODO",
                "error",
                subject=verdict_id,
                hint=(
                    f"verdict {verdict_id} is accepted but still holds the template's"
                    f" TODO in {', '.join(held)}; an accepted Verdict states what the"
                    " findings establish and what they do not (R6)"
                ),
            )
        )
    for finding_id in _ids(verdict.get("findings")):
        finding = findings.get(finding_id)
        if finding is None:
            continue
        held = _placeholder_fields(finding)
        if held:
            diagnostics.append(
                Diagnostic(
                    "VERDICT.TODO",
                    "error",
                    subject=verdict_id,
                    hint=(
                        f"verdict {verdict_id} is accepted but cites finding"
                        f" {finding_id}, which still holds the template's TODO in"
                        f" {', '.join(held)}; an accepted Verdict rests on recorded"
                        " Findings (R5, R6)"
                    ),
                )
            )
    return diagnostics


def _rule_verdicts(facts: Facts) -> list[Diagnostic]:
    """Rule 6 — tier monotonicity and the nothing-cited Verdict.

    A Verdict is no stronger than the weakest Finding it cites and no stronger
    than an unresolved ablation ceiling. A Verdict that cites nothing may only be
    inconclusive; anything else is a claim without evidence (PRD §6.4 rule 6).
    An outcome is one of accept / refute / inconclusive; an accepted Verdict
    carries its non-claims and no template placeholder (R6).
    """
    diagnostics: list[Diagnostic] = []
    findings = {
        _text(entry.get("id")): entry
        for entry in facts.entries("finding")
        if _text(entry.get("id"))
    }
    for verdict in facts.entries("verdict"):
        verdict_id = _text(verdict.get("id"))
        if not verdict_id:
            continue
        recorded = _text(verdict.get("outcome"))
        outcome = verdict_outcome(recorded)
        if recorded and not outcome:
            diagnostics.append(
                Diagnostic(
                    "VERDICT.OUTCOME",
                    "error",
                    subject=verdict_id,
                    hint=(
                        f"verdict {verdict_id} records outcome {recorded!r}; an outcome"
                        f" is one of {', '.join(VERDICT_OUTCOMES)}"
                    ),
                )
            )
        if _text(verdict.get("state")) == "accepted":
            if not _text(verdict.get("does_not_establish")):
                diagnostics.append(
                    Diagnostic(
                        "VERDICT.NON_CLAIMS",
                        "error",
                        subject=verdict_id,
                        hint=(
                            f"verdict {verdict_id} is accepted but states nothing it"
                            " does not establish; an accepted Verdict carries its"
                            " non-claims (PRD §6.3, R6.1)"
                        ),
                    )
                )
            diagnostics.extend(_accepted_placeholders(verdict, verdict_id, findings))
        verdict_rank = _tier_rank(verdict.get("tier"))
        cited = _ids(verdict.get("findings"))
        if not cited:
            if outcome == "inconclusive" and (verdict_rank or 0) == 0:
                continue
            diagnostics.append(
                Diagnostic(
                    "VERDICT.NO_FINDING",
                    "error",
                    subject=verdict_id,
                    hint=(
                        f"verdict {verdict_id} cites no Finding; an evidence-free verdict"
                        " may only be inconclusive — cite the Findings it adjudicates"
                        " (PRD §6.4 rule 6)"
                    ),
                )
            )
            continue

        tiers: list[int] = []
        broken = ""
        for finding_id in cited:
            finding = findings.get(finding_id)
            if finding is None:
                broken = f"it cites finding {finding_id!r}, which is not recorded"
                break
            rank = _tier_rank(finding.get("tier"))
            if rank is not None:
                tiers.append(rank)
        if broken:
            diagnostics.append(
                Diagnostic(
                    "VERDICT.TIER",
                    "error",
                    subject=verdict_id,
                    hint=f"verdict {verdict_id}: {broken}; a tier cannot be verified",
                )
            )
            continue

        ceiling = _ablation_ceiling(verdict)
        for finding_id in cited:
            finding_ceiling = _ablation_ceiling(findings[finding_id])
            if finding_ceiling is not None:
                ceiling = (
                    finding_ceiling
                    if ceiling is None
                    else min(ceiling, finding_ceiling)
                )
        weakest = min(tiers) if tiers else None
        limit = weakest if ceiling is None else (
            ceiling if weakest is None else min(ceiling, weakest)
        )
        if verdict_rank is not None and limit is not None and verdict_rank > limit:
            diagnostics.append(
                Diagnostic(
                    "VERDICT.TIER",
                    "error",
                    subject=verdict_id,
                    hint=(
                        f"verdict {verdict_id} is {_text(verdict.get('tier'))} but its"
                        f" weakest cited evidence is {_tier_name(limit)}; lower the tier"
                        " or cite stronger evidence (PRD §6.4 rule 6)"
                    ),
                )
            )
    return diagnostics


def _tier_name(rank: int) -> str:
    """Return the evidence-tier name at ``rank`` (helper for hints)."""
    for tier, value in TIER_RANK.items():
        if value == rank:
            return tier
    return f"rank {rank}"


# --- rule 7: release and retirement ----------------------------------------


def _pin_remote(entry: Mapping[str, Any], facts: Facts) -> str:
    """The remote a pin's bytes can be read at: recorded, or derived from its dataset."""
    return pins.remote_for(entry, facts.manifest)[0]


def _pin_verified(entry: Mapping[str, Any], facts: Facts) -> bool:
    """True when a pin's remote copy is verified and its bytes still match."""
    name = _text(entry.get("name"))
    if facts.pin_checks.get(name) in (PIN_MISMATCH, PIN_MISSING, PIN_LFS_POINTER):
        return False
    return _flag(entry.get("verified")) and bool(_pin_remote(entry, facts))


def _release_pins(
    facts: Facts, run_index: Mapping[str, Mapping[str, Any]]
) -> dict[str, set[str]]:
    """Map a Release id to the pins its snapshotted runs consumed."""
    scope: dict[str, set[str]] = {}
    for release in facts.entries("release"):
        release_id = _text(release.get("id"))
        if not release_id:
            continue
        consumed: set[str] = set()
        for run_id in _ids(release.get("manifests")):
            run = run_index.get(run_id)
            if run is not None:
                consumed |= _run_pins(run)
        claimed = set(_ids(release.get("claims")))
        if not consumed and claimed:
            for run in run_index.values():
                if _text(run.get("class") or run.get("run_class")) in EVIDENCE_CLASSES:
                    if _ids(run.get("claim")) and _claim_ref(run.get("claim"))[0] in {
                        _claim_ref(claim_id)[0] for claim_id in claimed
                    }:
                        consumed |= _run_pins(run)
        scope[release_id] = consumed
    return scope


def _latest_published_release(facts: Facts) -> Mapping[str, Any] | None:
    """The newest published Release by ``at``, or ``None`` when none is published."""
    epoch = _dt.datetime.min.replace(tzinfo=_dt.timezone.utc)
    best: Mapping[str, Any] | None = None
    best_key: tuple[_dt.datetime, int] | None = None
    for index, release in enumerate(facts.entries("release")):
        if _text(release.get("state")) != "published" or not _text(release.get("id")):
            continue
        key = (_parse_moment(release.get("at")) or epoch, index)
        if best_key is None or key >= best_key:
            best_key = key
            best = release
    return best


def _readme_drift_diagnostics(facts: Facts) -> list[Diagnostic]:
    """``RELEASE.README_DRIFT`` — the working README differs from the latest Release."""
    release = _latest_published_release(facts)
    if release is None:
        return []
    release_id = _text(release.get("id"))
    recorded = _text(release.get("readme_sha256"))
    current = readme.digest(facts.readme)
    if not recorded or recorded == current:
        return []
    return [
        Diagnostic(
            "RELEASE.README_DRIFT",
            "warn",
            subject=release_id,
            hint=(
                f"release {release_id} recorded readme_sha256 {recorded}, but README.md"
                f" now hashes to {current}; publish a new Release to record the current"
                " front page, or restore the README as published (PRD §7, §8)"
            ),
        )
    ]


def _rule_releases(facts: Facts) -> list[Diagnostic]:
    """Rule 7 — durable, digest-verified promotion.

    A published Release (and a retirement) may not ride an unverified pin, a
    Finding-cited output that exists only locally, or a run manifest whose
    digest changed after it was frozen. Each diagnostic names the Release; the
    hint names the pin, output or run to fix.
    """
    diagnostics: list[Diagnostic] = []
    run_index = _run_index(facts)
    findings = facts.entries("finding")
    pins_by_name = {
        _text(entry.get("name")): entry
        for entry in facts.entries("data")
        if _text(entry.get("name"))
    }
    scope = _release_pins(facts, run_index)

    for release in facts.entries("release"):
        release_id = _text(release.get("id"))
        if not release_id or _text(release.get("state")) != "published":
            continue
        for pin_name in sorted(scope.get(release_id, ())):
            entry = pins_by_name.get(pin_name)
            if entry is None:
                diagnostics.append(
                    Diagnostic(
                        "RELEASE.UNVERIFIED_PIN",
                        "error",
                        subject=release_id,
                        hint=(
                            f"release {release_id} snapshots a run that consumed pin"
                            f" {pin_name!r}, which is not recorded"
                        ),
                    )
                )
                continue
            if not _pin_verified(entry, facts):
                diagnostics.append(
                    Diagnostic(
                        "RELEASE.UNVERIFIED_PIN",
                        "error",
                        subject=release_id,
                        hint=(
                            f"release {release_id} cites pin {pin_name!r}, whose remote"
                            " fingerprint is not verified; verify it or drop the run"
                            " from the release (PRD §6.4 rule 7, §10)"
                        ),
                    )
                )

        released_runs = set(_ids(release.get("manifests")))
        for finding in findings:
            if _text(finding.get("run")) not in released_runs:
                continue
            digest_values = _plain(finding.get("outputs"))
            if isinstance(digest_values, Mapping):
                digests = [_text(value) for value in digest_values.values()]
            elif isinstance(digest_values, (list, tuple)):
                digests = [_text(value) for value in digest_values]
            else:
                digests = [_text(digest_values)]
            for digest in digests:
                if digest and facts.output_durability.get(digest) is False:
                    diagnostics.append(
                        Diagnostic(
                            "RELEASE.LOCAL_ONLY_OUTPUT",
                            "error",
                            subject=release_id,
                            hint=(
                                f"release {release_id} cites finding"
                                f" {_text(finding.get('id'))} whose output {digest} exists"
                                " only locally; copy it to the artifact host before the"
                                " release is durable (PRD §6.4 rule 7, §10)"
                            ),
                        )
                    )

        for run_id, recorded in sorted(
            (_text(key), _text(value))
            for key, value in _plain(release.get("manifests") or {}).items()
        ):
            current = facts.manifest_digests.get(run_id, "")
            if recorded and current and current != recorded:
                diagnostics.append(
                    Diagnostic(
                        "RELEASE.MANIFEST_DRIFT",
                        "error",
                        subject=release_id,
                        hint=(
                            f"release {release_id} froze run {run_id} manifest digest"
                            f" {recorded}, but the manifest now hashes to {current}; an"
                            " immutable run manifest was edited after publication"
                            " (PRD §6.4 rule 7, NF7)"
                        ),
                    )
                )

    diagnostics.extend(_readme_drift_diagnostics(facts))

    if _text(facts.manifest.get("thesis")) == "retired":
        thesis_id = _text(facts.manifest.get("id")) or "thesis"
        for name, entry in sorted(pins_by_name.items()):
            if not _pin_verified(entry, facts) or not _flag(entry.get("replicated")):
                diagnostics.append(
                    Diagnostic(
                        "RELEASE.UNVERIFIED_PIN",
                        "error",
                        subject=thesis_id,
                        hint=(
                            f"retirement requires every pin verified off-host; pin"
                            f" {name!r} is single-copy or unverified. Retire only when"
                            " the final Release's bytes are durable (PRD §6.4 rule 7, §10)"
                        ),
                    )
                )
    return diagnostics


# --- release promotion: the prospective checkpoint -------------------------


def release_scope(facts: Facts) -> tuple[list[str], list[str], list[str]]:
    """Return ``(claim refs, run ids, pin names)`` a Release freezes.

    Every recorded run that is not invalidated is in the checkpoint; the Claims
    and pins it touches follow from the runs. An invalidated run is history, not
    evidence — R7.2 says a released run that is later invalidated is retracted or
    superseded, never re-frozen.
    """
    records = _run_index(facts)
    run_ids = sorted(
        run_id
        for run_id, record in records.items()
        if _text(record.get("state")) not in DEAD_RUN_STATES
    )
    claims: dict[str, None] = {}
    pins_consumed: dict[str, None] = {}
    for run_id in run_ids:
        record = records[run_id]
        claim = _text(record.get("claim"))
        if claim:
            claims.setdefault(claim, None)
        for pin in _run_pins(record):
            pins_consumed.setdefault(pin, None)
    return sorted(claims), run_ids, sorted(pins_consumed)


def _claim_refs(facts: Facts, claims: Iterable[str]) -> list[str]:
    """Qualify each claim with the revision its manifest entry now records."""
    refs: list[str] = []
    for claim in claims:
        claim_id, _ = _claim_ref(claim)
        entry = claim_entry(facts.manifest, claim)
        rev = entry.get("rev", 0) if entry is not None else 0
        refs.append(f"{claim_id}@rev{rev}")
    return refs


def _next_release_id(facts: Facts) -> str:
    """The next free Release id in the manifest, as ``new release`` mints it."""
    used = [
        _text(entry.get("id"))
        for entry in facts.entries("release")
        if _text(entry.get("id"))
    ]
    return templates.next_kind_id("release", used)


def prospective_release(facts: Facts) -> dict[str, Any]:
    """The ``[[release]]`` entry a publish would append from the live runs.

    No ``at``: a Release that does not exist yet cannot be the one the Handover
    must already be fresh against (PRD §6.3).
    """
    claims, run_ids, _ = release_scope(facts)
    return {
        "id": _next_release_id(facts),
        "state": "published",
        "claims": _claim_refs(facts, claims),
        "manifests": {
            run_id: facts.manifest_digests.get(run_id, "") for run_id in run_ids
        },
    }


def _release_claim_diagnostics(
    facts: Facts, entry: Mapping[str, Any]
) -> list[Diagnostic]:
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
        claim_id, _ = _claim_ref(_text(verdict.get("claim")))
        verdicts.setdefault(claim_id, []).append(verdict)

    diagnostics: list[Diagnostic] = []
    for ref in _ids(entry.get("claims")):
        claim_id, _ = _claim_ref(ref)
        judged = [
            verdict
            for verdict in verdicts.get(claim_id, [])
            if _text(verdict.get("does_not_establish"))
        ]
        if judged:
            continue
        if claim_id in verdicts:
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


def _release_readme_diagnostics(facts: Facts) -> list[Diagnostic]:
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


def _release_evidence_diagnostic(entry: Mapping[str, Any]) -> list[Diagnostic]:
    """``RELEASE.NO_EVIDENCE`` — a Release over no run that is still evidence."""
    if _ids(entry.get("manifests")):
        return []
    return [
        Diagnostic(
            "RELEASE.NO_EVIDENCE",
            "error",
            subject=_text(entry.get("id")),
            hint=(
                "the repository records no run that is still evidence, so a Release"
                " would freeze nothing; record a confirmatory run first (PRD §6.3)"
            ),
        )
    ]


def _with_release(facts: Facts, entry: Mapping[str, Any]) -> Facts:
    """Return ``facts`` with ``entry`` recorded as its Release in the manifest."""
    document = dict(facts.manifest)
    release_id = _text(entry.get("id"))
    entries = [
        existing
        for existing in document.get("release", []) or []
        if _text(existing.get("id")) != release_id
    ]
    entries.append(dict(entry))
    document["release"] = entries
    return replace(facts, manifest=document)


def release_gate(facts: Facts, entry: Mapping[str, Any]) -> list[Diagnostic]:
    """Every reason ``entry`` may not be published as a Release; errors first.

    The eight rules plus the cascades are evaluated over a **prospective**
    repository — the same one with this Release appended — so
    ``RELEASE.UNVERIFIED_PIN``, ``RELEASE.LOCAL_ONLY_OUTPUT``,
    ``RELEASE.MANIFEST_DRIFT`` and ``REVIEW.BLOCKING`` come from the engine the
    read-only ``gate`` verb prints, not from a second copy of the rules that
    could drift away from it. The Handover is judged against the repository
    *before* this Release: the prospective entry would always be the newest
    Release, so a Handover could never satisfy it and publishing would be
    impossible (PRD §6.3).
    """
    graded = replace(facts, absent_severity="error")
    candidate = _with_release(graded, entry)
    prefixes = _TRANSITION_CODES["release"]
    diagnostics = [
        diagnostic
        for diagnostic in evaluate(candidate)
        if diagnostic.is_error and diagnostic.code.startswith(prefixes)
    ]
    diagnostics.extend(_release_claim_diagnostics(graded, entry))
    diagnostics.extend(
        diagnostic
        for diagnostic in _release_readme_diagnostics(graded)
        if diagnostic.is_error
    )
    diagnostics.extend(_release_evidence_diagnostic(entry))
    diagnostics.extend(_handover_diagnostics(graded, "error"))
    return _sorted(diagnostics)


# --- verdict acceptance: the prospective acceptance -------------------------


def _with_verdict(facts: Facts, entry: Mapping[str, Any]) -> Facts:
    """Return ``facts`` with ``entry`` recorded as its Verdict in the manifest."""
    document = dict(facts.manifest)
    verdict_id = _text(entry.get("id"))
    entries = [
        existing
        for existing in document.get("verdict", []) or []
        if _text(existing.get("id")) != verdict_id
    ]
    entries.append(_plain(entry))
    document["verdict"] = entries
    return replace(facts, manifest=document)


def verdict_gate(facts: Facts, entry: Mapping[str, Any]) -> list[Diagnostic]:
    """Every reason ``entry`` may not be recorded as an accepted Verdict (R5.2, R6.1).

    The Verdict, Finding and Review rules are evaluated over a **prospective**
    manifest — the same one with this Verdict accepted — so ``VERDICT.NO_FINDING``,
    ``VERDICT.TIER``, ``VERDICT.OUTCOME``, ``VERDICT.NON_CLAIMS``, ``VERDICT.TODO``,
    ``FINDING.ORPHAN``, ``FINDING.TODO`` and ``REVIEW.BLOCKING`` come from the
    engine ``julian check`` prints, not from a second copy of the rules that could
    drift away from it. Only the diagnostics about this Verdict and the Findings
    it cites are returned: an unrelated object's problem is ``check``'s to report,
    not a refusal to accept.
    """
    verdict_id = _text(entry.get("id"))
    cited = set(_ids(entry.get("findings")))
    diagnostics: list[Diagnostic] = []
    for diagnostic in evaluate(_with_verdict(facts, entry)):
        if not diagnostic.is_error:
            continue
        if diagnostic.code.startswith(("VERDICT.", "REVIEW.")):
            if diagnostic.subject == verdict_id:
                diagnostics.append(diagnostic)
        elif diagnostic.code.startswith("FINDING.") and diagnostic.subject in cited:
            diagnostics.append(diagnostic)
    return _sorted(diagnostics)


# --- rule 8: blocking reviews ----------------------------------------------


def _rule_reviews(facts: Facts) -> list[Diagnostic]:
    """Rule 8 — any promotion facing an open high-severity Review.

    A promotion is a Claim adjudicated, a Finding attested, a Verdict accepted,
    a Release published, or a Thesis concluded/retired. An open high-severity
    Review whose subject is one of those blocks it; a Review of a draft blocks
    nothing yet (PRD §6.4 rule 8).
    """
    diagnostics: list[Diagnostic] = []
    thesis = _text(facts.manifest.get("thesis"))
    promoted: dict[str, str] = {}
    for claim in facts.entries("claim"):
        if _text(claim.get("state")) == "adjudicated":
            promoted[_text(claim.get("id"))] = "adjudication"
    for finding in facts.entries("finding"):
        if _text(finding.get("state")) == "attested":
            promoted[_text(finding.get("id"))] = "attestation"
    for verdict in facts.entries("verdict"):
        if _text(verdict.get("state")) == "accepted":
            promoted[_text(verdict.get("id"))] = "acceptance"
    for release in facts.entries("release"):
        if _text(release.get("state")) == "published":
            promoted[_text(release.get("id"))] = "publication"
    if thesis in ("concluded", "retired"):
        promoted[_text(facts.manifest.get("id")) or "thesis"] = "conclusion"
        promoted["thesis"] = "conclusion"

    for review in facts.entries("review"):
        if _text(review.get("state")) != "open":
            continue
        if _text(review.get("severity")).lower() not in BLOCKING_SEVERITIES:
            continue
        subject = _text(review.get("subject"))
        if subject not in promoted:
            continue
        if subject == "thesis":
            subject = _text(facts.manifest.get("id")) or "thesis"
        review_id = _text(review.get("id"))
        diagnostics.append(
            Diagnostic(
                "REVIEW.BLOCKING",
                "error",
                subject=subject,
                hint=(
                    f"review {review_id} is open at severity"
                    f" {_text(review.get('severity'))} and inspects {subject}; resolve or"
                    f" waive it before {promoted.get(subject, 'promotion')}"
                    " (PRD §6.4 rule 8)"
                ),
            )
        )
    return diagnostics


# --- rule 9: a derived dataset's provenance (S21) ---------------------------


def _producer_findings(
    ident: str, producer: str, run_index: Mapping[str, Mapping[str, Any]]
) -> list[Diagnostic]:
    """``DS.PRODUCER`` when a derived dataset's producer is missing or not verified.

    S21 rule 1: ``producer`` must name a run whose state is ``verified``;
    anything else — no producer, an unknown run, a run in another state — is
    ``DS.PRODUCER``, and the hint names the run it judged.
    """
    if not producer:
        return [
            Diagnostic(
                "DS.PRODUCER",
                "error",
                subject=ident,
                hint=(
                    f"dataset {ident!r} is derived but names no producer run; record"
                    ' the run that produced it (producer = "<run id>")'
                ),
            )
        ]
    run_id = producer
    for prefix in PRODUCER_PREFIXES:
        if run_id.startswith(prefix):
            run_id = run_id[len(prefix) :].strip()
            break
    run = run_index.get(run_id)
    if run is None:
        return [
            Diagnostic(
                "DS.PRODUCER",
                "error",
                subject=ident,
                hint=(
                    f"dataset {ident!r} names producer run {run_id!r}, which this"
                    " manifest does not record; a derived dataset's producer must be a"
                    " run on the record (S21)"
                ),
            )
        ]
    state = _text(run.get("state"))
    if state != "verified":
        return [
            Diagnostic(
                "DS.PRODUCER",
                "error",
                subject=ident,
                hint=(
                    f"dataset {ident!r} names producer run {run_id!r}, whose state is"
                    f" {state or 'unrecorded'!r}; only a verified run can produce a"
                    " dataset (S21)"
                ),
            )
        ]
    return []


def _provenance_label(node: tuple[str, str]) -> str:
    """Render a provenance-graph node for a hint: pins by name, datasets prefixed."""
    kind, name = node
    return name if kind == "pin" else f"dataset:{name}"


def _provenance_graph(
    derived: Mapping[str, Sequence[str]],
    pin_index: Mapping[str, Mapping[str, Any]],
) -> dict[tuple[str, str], list[tuple[str, str]]]:
    """The provenance edges over pins and datasets.

    ``derived_from`` is a dataset -> source-pin edge; a pin of a derived dataset
    carries a pin -> dataset edge (it was built by that dataset's derivation);
    ``parents`` stays the pin -> pin edge the existing invalidation walk reads.
    A pure ``parents`` cycle is ``PIN.CYCLE``'s business, so it is reported only
    when the cycle runs through a ``derived_from`` edge.
    """
    adjacency: dict[tuple[str, str], list[tuple[str, str]]] = {}
    for ident, sources in derived.items():
        adjacency.setdefault(("dataset", ident), []).extend(
            ("pin", source) for source in sources if source in pin_index
        )
    for name, entry in pin_index.items():
        node = ("pin", name)
        dataset = _text(entry.get("dataset")) or pins.SELF
        if dataset in derived:
            adjacency.setdefault(node, []).append(("dataset", dataset))
        for parent in _ids(entry.get("parents")):
            if parent in pin_index:
                adjacency.setdefault(node, []).append(("pin", parent))
    return adjacency


def _provenance_reach(
    start: tuple[str, str],
    target: tuple[str, str],
    adjacency: Mapping[tuple[str, str], Sequence[tuple[str, str]]],
) -> list[tuple[str, str]] | None:
    """Return the shortest path from ``start`` to ``target``, or ``None``.

    Breadth-first with a visited set: a loop terminates instead of recursing,
    and the chain a hint reports is the shortest one that closes the cycle.
    """
    seen = {start}
    queue: list[list[tuple[str, str]]] = [[start]]
    while queue:
        path = queue.pop(0)
        node = path[-1]
        if node == target:
            return path
        for following in adjacency.get(node, ()):
            if following in seen:
                continue
            seen.add(following)
            queue.append([*path, following])
    return None


def _rule_dataset_provenance(facts: Facts) -> list[Diagnostic]:
    """Rule 9 — a derived dataset's provenance, gated (S21).

    A dataset with ``role = "derived"`` adds two members: ``derived_from`` (pin
    names in this manifest) and ``producer`` (the run that produced it).

    * ``producer`` must name a run whose state is ``verified``; no producer, an
      unknown run and a run in any other state are ``DS.PRODUCER``.
    * every ``derived_from`` name must be a pin of this manifest
      (``DS.PROVENANCE``), and the provenance edges must not close on
      themselves (``DS.CYCLE``); both name the offending edge.
    * either key on a dataset whose role is not ``derived`` is ``DS.PROVENANCE``.

    A pin of a derived dataset that names a parent outside it is allowed and is
    the normal case: that pin's ``parents`` is how the existing walk carries
    invalidation. Nothing here runs a derivation, reads a byte or writes the
    manifest — the chain is the record, and the pin walk is the only cascade.
    """
    diagnostics: list[Diagnostic] = []
    pin_index = {
        _text(entry.get("name")): entry
        for entry in facts.entries("data")
        if _text(entry.get("name"))
    }
    run_index = _run_index(facts)
    derived: dict[str, list[str]] = {}

    for entry in facts.entries("dataset"):
        ident = _text(entry.get("id"))
        if not ident:
            continue
        role = _text(entry.get("role"))
        sources = _ids(entry.get("derived_from"))
        producer = _text(entry.get("producer"))

        if role != "derived":
            keys = [
                key
                for key, present in (
                    ("derived_from", bool(sources)),
                    ("producer", bool(producer)),
                )
                if present
            ]
            if keys:
                diagnostics.append(
                    Diagnostic(
                        "DS.PROVENANCE",
                        "error",
                        subject=ident,
                        hint=(
                            f"dataset {ident!r} records {' and '.join(keys)} but its"
                            f" role is {role or 'unrecorded'!r}; provenance belongs to a"
                            " derived dataset (S21)"
                        ),
                    )
                )
            continue

        derived[ident] = sources
        diagnostics.extend(_producer_findings(ident, producer, run_index))
        for source in sources:
            if source in pin_index:
                continue
            diagnostics.append(
                Diagnostic(
                    "DS.PROVENANCE",
                    "error",
                    subject=ident,
                    hint=(
                        f"dataset {ident!r}: derived_from names {source!r}, which is"
                        f" not a pin in {MANIFEST_NAME}; the edge {ident} -> {source}"
                        " has no source pin (S21)"
                    ),
                )
            )

    adjacency = _provenance_graph(derived, pin_index)
    for ident, sources in derived.items():
        for source in sources:
            if source not in pin_index:
                continue
            path = _provenance_reach(("pin", source), ("dataset", ident), adjacency)
            if path is None:
                continue
            chain = " -> ".join(
                _provenance_label(node) for node in [("dataset", ident), *path]
            )
            diagnostics.append(
                Diagnostic(
                    "DS.CYCLE",
                    "error",
                    subject=ident,
                    hint=(
                        f"dataset {ident!r}: derived_from names {source!r}, which"
                        f" closes a provenance cycle: {chain}"
                    ),
                )
            )
            break
    return diagnostics


# --- cascades --------------------------------------------------------------


def _invalidating_ancestor(
    index: Mapping[str, Mapping[str, Any]], name: str
) -> str | None:
    """Return the flagged ancestor that invalidates ``name``, or ``None``.

    Depth-first over ``parents`` with a visited set: a diamond is walked once
    and a loop terminates, because the manifest is a file another writer can
    edit.
    """
    visited: set[str] = set()
    stack = [name]
    while stack:
        current = stack.pop()
        if current in visited:
            continue
        visited.add(current)
        entry = index.get(current)
        if entry is None:
            continue
        if current != name and _flag(entry.get("invalidated")):
            return current
        stack.extend(reversed(_ids(entry.get("parents"))))
    return None


def _rule_cascades(facts: Facts) -> list[Diagnostic]:
    """Report the append-only invalidation chain, one diagnostic per object.

    A refuted Probe reaches the confirmatory runs it gated, their Findings, the
    Verdicts citing those Findings and the Releases carrying those Verdicts. An
    invalidated parent pin reaches every derived descendant once — a diamond of
    parents reports each pin once, not once per path (PRD §6.3, §6.4).
    """
    diagnostics: list[Diagnostic] = []
    run_index = _run_index(facts)
    refuted = [probe for probe in _probes(facts) if _text(probe.get("state")) == "refuted"]

    dependent_runs: dict[str, str] = {}
    for run_id, run in sorted(run_index.items()):
        if _text(run.get("class") or run.get("run_class")) != "confirmatory":
            continue
        for probe in refuted:
            if _probe_gates(probe, run):
                dependent_runs.setdefault(run_id, _text(probe.get("id")))
    for run_id, probe_id in dependent_runs.items():
        diagnostics.append(
            Diagnostic(
                "CASCADE.PROBE_RUN",
                "warn",
                subject=run_id,
                hint=(
                    f"confirmatory run {run_id} consumed {_probe_target_phrase(run_index[run_id])}"
                    f" and probe {probe_id} is refuted; the run is invalidated, append-only"
                ),
            )
        )

    dependent_findings: dict[str, str] = {}
    for finding in facts.entries("finding"):
        finding_id = _text(finding.get("id"))
        run_id = _text(finding.get("run"))
        if finding_id and run_id in dependent_runs:
            dependent_findings[finding_id] = run_id
    for finding_id, run_id in dependent_findings.items():
        diagnostics.append(
            Diagnostic(
                "CASCADE.PROBE_FINDING",
                "warn",
                subject=finding_id,
                hint=(
                    f"finding {finding_id} derives from run {run_id}, which a refuted"
                    " probe invalidated; the finding is invalidated with it"
                ),
            )
        )

    dependent_verdicts: dict[str, set[str]] = {}
    for verdict in facts.entries("verdict"):
        verdict_id = _text(verdict.get("id"))
        if not verdict_id:
            continue
        hits = [finding_id for finding_id in _ids(verdict.get("findings")) if finding_id in dependent_findings]
        if hits:
            dependent_verdicts[verdict_id] = set(hits)
    for verdict_id, hits in dependent_verdicts.items():
        diagnostics.append(
            Diagnostic(
                "CASCADE.PROBE_VERDICT",
                "warn",
                subject=verdict_id,
                hint=(
                    f"verdict {verdict_id} cites {', '.join(sorted(hits))}, invalidated by"
                    " a refuted probe; the verdict is invalidated, not deleted"
                ),
            )
        )
    invalidated_claims = {
        _claim_ref(_verdict_claim(facts, verdict_id))[0]
        for verdict_id in dependent_verdicts
    }
    invalidated_claims.discard("")

    for release in facts.entries("release"):
        release_id = _text(release.get("id"))
        if not release_id:
            continue
        snapshotted = set(_ids(release.get("manifests"))) & set(dependent_runs)
        release_claims = {_claim_ref(claim)[0] for claim in _ids(release.get("claims"))}
        carried = release_claims & invalidated_claims
        if not snapshotted and not carried:
            continue
        diagnostics.append(
            Diagnostic(
                "CASCADE.PROBE_RELEASE",
                "warn",
                subject=release_id,
                hint=(
                    f"release {release_id} carries evidence a refuted probe invalidated"
                    f" ({', '.join(sorted(snapshotted | carried))}); retract or supersede"
                    " it — a published Release is never edited"
                ),
            )
        )

    pin_index = {
        _text(entry.get("name")): entry
        for entry in facts.entries("data")
        if _text(entry.get("name"))
    }
    invalidated_pins: dict[str, str] = {}
    for name in pin_index:
        if _flag(pin_index[name].get("invalidated")):
            invalidated_pins[name] = name
            continue
        source = _invalidating_ancestor(pin_index, name)
        if source is None:
            continue
        invalidated_pins[name] = source
        diagnostics.append(
            Diagnostic(
                "CASCADE.PIN_DESCENDANT",
                "warn",
                subject=name,
                hint=(
                    f"pin {name!r} descends from invalidated ancestor {source!r}; it is"
                    " invalidated transitively, and the runs consuming it with it"
                    " (PRD §6.6)"
                ),
            )
        )
    for run_id, run in sorted(run_index.items()):
        consumed = [name for name in sorted(_run_pins(run)) if name in invalidated_pins]
        if not consumed:
            continue
        phrases = [
            name
            if invalidated_pins[name] == name
            else f"{name} (descends from invalidated {invalidated_pins[name]!r})"
            for name in consumed
        ]
        diagnostics.append(
            Diagnostic(
                "CASCADE.PIN_RUN",
                "warn",
                subject=run_id,
                hint=(
                    f"run {run_id} consumes {', '.join(phrases)}; the run is invalidated"
                    " with the pins it read, append-only (PRD §6.6)"
                ),
            )
        )
    return diagnostics


def _verdict_claim(facts: Facts, verdict_id: str) -> str:
    """Return the claim reference a Verdict adjudicates."""
    for verdict in facts.entries("verdict"):
        if _text(verdict.get("id")) == verdict_id:
            return _text(verdict.get("claim"))
    return ""


def _probe_target_phrase(run: Mapping[str, Any]) -> str:
    """Return a short phrase naming what a run consumed, for hints."""
    parts: list[str] = []
    pins_consumed = sorted(_run_pins(run))
    if pins_consumed:
        parts.append("pin " + ", ".join(pins_consumed))
    engines = sorted(_run_engines(run))
    if engines:
        parts.append("engine " + ", ".join(engines))
    return "; ".join(parts) if parts else "an unrecorded input"


# --- evaluate --------------------------------------------------------------


def evaluate(facts: Facts) -> list[Diagnostic]:
    """Run the eight fail-closed rules and the cascades over ``facts``.

    Pure: no file, no git, no network, no clock. The result is deterministic and
    sorted errors-first.
    """
    diagnostics: list[Diagnostic] = []
    diagnostics.extend(_rule_pins(facts))
    diagnostics.extend(_rule_findings(facts))
    diagnostics.extend(_rule_runs(facts))
    diagnostics.extend(_rule_run_records(facts))
    diagnostics.extend(_rule_claims(facts))
    diagnostics.extend(_rule_probes(facts))
    diagnostics.extend(_rule_verdicts(facts))
    diagnostics.extend(_rule_releases(facts))
    diagnostics.extend(_rule_reviews(facts))
    diagnostics.extend(_rule_dataset_provenance(facts))
    diagnostics.extend(_rule_cascades(facts))
    return _sorted(diagnostics)


# --- doctor ----------------------------------------------------------------


def _gitignore_glob(pattern: str) -> str:
    """Translate one ``.gitignore`` glob to a regular expression."""
    parts: list[str] = []
    index = 0
    while index < len(pattern):
        char = pattern[index]
        if char == "*":
            if pattern.startswith("**/", index):
                parts.append("(?:.*/)?")
                index += 3
            elif pattern.startswith("**", index):
                parts.append(".*")
                index += 2
            else:
                parts.append("[^/]*")
                index += 1
        elif char == "?":
            parts.append("[^/]")
            index += 1
        elif char == "[":
            close = pattern.find("]", index + 1)
            if close == -1:
                parts.append(re.escape(char))
                index += 1
            else:
                body = pattern[index + 1 : close]
                if body.startswith("!"):
                    body = "^" + body[1:]
                parts.append(f"[{body}]")
                index = close + 1
        else:
            parts.append(re.escape(char))
            index += 1
    return "".join(parts)


_GitignoreRule = tuple[bool, bool, bool, re.Pattern[str]]


def _gitignore_rules(text: str) -> tuple[_GitignoreRule, ...]:
    """Parse a root ``.gitignore`` body into ``(negated, dir_only, anchored, regex)`` rules."""
    rules: list[_GitignoreRule] = []
    for raw in text.splitlines():
        line = raw.rstrip()
        if not line or line.startswith("#"):
            continue
        negated = line.startswith("!")
        if negated:
            line = line[1:]
        directory_only = line.endswith("/")
        anchored = line.startswith("/") or "/" in line.rstrip("/")
        line = line.lstrip("/").rstrip("/")
        if not line:
            continue
        rules.append((negated, directory_only, anchored, re.compile(_gitignore_glob(line))))
    return tuple(rules)


def _matches_gitignore(path: str, is_directory: bool, rules: tuple[_GitignoreRule, ...]) -> bool:
    ignored = False
    name = path.rsplit("/", 1)[-1]
    for negated, directory_only, anchored, pattern in rules:
        if directory_only and not is_directory:
            continue
        if pattern.fullmatch(path if anchored else name):
            ignored = not negated
    return ignored


def _is_gitignored(path: str, rules: tuple[_GitignoreRule, ...]) -> bool:
    parts = path.split("/")
    for depth in range(1, len(parts)):
        if _matches_gitignore("/".join(parts[:depth]), True, rules):
            return True
    return _matches_gitignore(path, False, rules)


def _study_code_roots(manifest_doc: Mapping[str, Any]) -> tuple[str, ...]:
    """The ``[study] code`` roots of a manifest, normalised without leading or trailing slashes."""
    study = manifest_doc.get("study")
    if not isinstance(study, Mapping):
        return ()
    roots = study.get("code")
    if not isinstance(roots, (list, tuple)):
        return ()
    normalised: list[str] = []
    for raw in roots:
        if not isinstance(raw, str):
            continue
        root = raw.replace("\\", "/").strip().strip("/")
        while root.startswith("./"):
            root = root[2:]
        if not root or ".." in root.split("/"):
            continue
        normalised.append(root)
    return tuple(normalised)


def _doctor_files(facts: Facts) -> list[Diagnostic]:
    """Doctor — unmanaged files, the ``docs/`` boundary and a second README."""
    diagnostics: list[Diagnostic] = []
    gitignore_rules = _gitignore_rules(facts.gitignore)
    code_roots = _study_code_roots(facts.manifest)
    seen_boundary = False
    seen_duplicate = False
    for raw in facts.files:
        path = _text(raw).replace("\\", "/")
        if path.startswith("./"):
            path = path[2:]
        if not path:
            continue
        if path.startswith(BOUNDARY_PREFIXES):
            if not seen_boundary:
                diagnostics.append(
                    Diagnostic(
                        "DOCTOR.BOUNDARY",
                        "warn",
                        subject=path.split("/", 1)[0] + "/",
                        hint=(
                            "a research repository is not a david workspace: PRD §2.3"
                            " forbids a docs/ or .david/ directory; prose belongs in notes/"
                        ),
                    )
                )
                seen_boundary = True
            continue
        if path.lower().endswith("readme.md") and path.lower().startswith("notes/"):
            if not seen_duplicate:
                diagnostics.append(
                    Diagnostic(
                        "README.DUPLICATE",
                        "warn",
                        subject=path,
                        hint=(
                            "the root README.md is the only front page (PRD §7); notes/"
                            " holds prose, and a second README reads as a second front page"
                        ),
                    )
                )
                seen_duplicate = True
        if path in MANAGED_ROOT_FILES or path.startswith(MANAGED_PREFIXES):
            continue
        if _is_gitignored(path, gitignore_rules):
            continue
        if any(path == root or path.startswith(root + "/") for root in code_roots):
            continue
        diagnostics.append(
            Diagnostic(
                "DOCTOR.UNMANAGED",
                "warn",
                subject=path,
                hint=(
                    "this file is not part of a julian repository (PRD §8): manifest,"
                    " README.md, notes/, data/, runs/, releases/, deps/, src/, tests/"
                    " and fixtures/ are managed; move it under notes/, declare its root"
                    " under [study] code in RESEARCH.toml, or remove it"
                ),
            )
        )
    return diagnostics


def _doctor_template(facts: Facts) -> list[Diagnostic]:
    """Doctor — the manifest template is not the hermetic res-v3 one."""
    template = _text(facts.manifest.get("template"))
    if template == TEMPLATE_VERSION:
        return []
    return [
        Diagnostic(
            "DOCTOR.TEMPLATE",
            "warn",
            subject=template or "template",
            hint=(
                f"manifest template is {template or 'unset'!r}, expected"
                f" {TEMPLATE_VERSION!r}; a scaffold pins its template (AGENTS.md)"
            ),
        )
    ]


def _doctor_stale_runs(facts: Facts) -> list[Diagnostic]:
    """Doctor — a run still ``recorded`` more than 24 h after it was written."""
    now = facts.now or _dt.datetime.now(_dt.timezone.utc)
    if now.tzinfo is None:
        now = now.replace(tzinfo=_dt.timezone.utc)
    diagnostics: list[Diagnostic] = []
    for run_id, run in sorted(_run_index(facts).items()):
        if _text(run.get("state")) != "recorded":
            continue
        moment = _parse_moment(run.get("recorded"))
        if moment is None:
            continue
        age = now - moment
        if age > _dt.timedelta(hours=STALE_AFTER_HOURS):
            diagnostics.append(
                Diagnostic(
                    "RUN.STALE",
                    "warn",
                    subject=run_id,
                    hint=(
                        f"run {run_id} is still recorded {age.total_seconds() / 3600:.1f} h"
                        " after it was written; record the outcome or attach the"
                        " verification run"
                    ),
                )
            )
    return diagnostics


def _handover_diagnostics(facts: Facts, severity: str) -> list[Diagnostic]:
    """Return the Handover freshness diagnostic at ``severity``, if any.

    A Handover is current when it was updated after the newest run and its
    ``fresh_against`` names the latest Release (PRD §6.3, §8). Mid-study this is
    a warning; a Release or retirement gate makes it an error (decision 17).
    """
    handover = facts.handover
    if handover is None:
        value = facts.manifest.get("handover")
        handover = value if hasattr(value, "get") else None
    table = handover if handover is not None else {}

    releases = [
        (_parse_moment(release.get("at")), _text(release.get("id")))
        for release in facts.entries("release")
        if _text(release.get("id"))
    ]
    latest_release = ""
    latest_moment: _dt.datetime | None = None
    for moment, release_id in releases:
        if moment is not None and (latest_moment is None or moment >= latest_moment):
            latest_moment = moment
            latest_release = release_id

    newest_run: _dt.datetime | None = None
    newest_id = ""
    for run_id, run in _run_index(facts).items():
        moment = _parse_moment(run.get("recorded"))
        if moment is not None and (newest_run is None or moment > newest_run):
            newest_run = moment
            newest_id = run_id

    reasons: list[str] = []
    if handover is None:
        if newest_run is not None or latest_release:
            reasons.append("no [handover] table: the state document is not registered")
    else:
        fresh_against = _text(table.get("fresh_against"))
        if latest_release and fresh_against != latest_release:
            reasons.append(
                f"fresh_against is {fresh_against or 'unset'!r}, the latest Release"
                f" is {latest_release!r}"
            )
        updated = _parse_moment(table.get("updated"))
        if updated is None:
            reasons.append(f"updated {_text(table.get('updated')) or 'unset'!r} is not an ISO date")
        elif newest_run is not None and updated < newest_run:
            reasons.append(
                f"updated {_text(table.get('updated'))} predates the newest run"
                f" {newest_id} ({newest_run.isoformat()})"
            )
    if not reasons:
        return []
    subject = _text(table.get("document")) if handover is not None else "handover"
    return [
        Diagnostic(
            "DOC.HANDOVER_STALE",
            severity,
            subject=subject,
            hint=readme.handover_stale_hint(
                reasons, latest_release, newest_run, newest_id
            ),
        )
    ]


def _doctor_handover(facts: Facts) -> list[Diagnostic]:
    """Doctor — the state document is stale."""
    return _handover_diagnostics(facts, "warn")


def _doctor_duplicates(facts: Facts) -> list[Diagnostic]:
    """Doctor — an id declared twice (a run mirror is not a duplicate)."""
    diagnostics: list[Diagnostic] = []
    for kind, key in (
        ("claim", "id"),
        ("probe", "id"),
        ("data", "name"),
        ("finding", "id"),
        ("verdict", "id"),
        ("review", "id"),
        ("document", "id"),
        ("release", "id"),
    ):
        seen: dict[str, None] = {}
        for entry in facts.entries(kind):
            identifier = _text(entry.get(key))
            if not identifier:
                continue
            identity = (
                claim_ref_key(identifier, _text(entry.get("rev")))
                if kind == "claim"
                else identifier
            )
            if identity in seen:
                diagnostics.append(
                    Diagnostic(
                        "DOCTOR.DUPLICATE",
                        "warn",
                        subject=identity,
                        hint=(
                            f"{kind} {identity!r} is declared more than once; ids are"
                            " the repository's identity and cannot be shared"
                        ),
                    )
                )
            seen.setdefault(identity, None)
    run_ids = [_text(entry.get("id")) for entry in facts.entries("run")]
    declared = [run_id for run_id in run_ids if run_id]
    if len(declared) != len(set(declared)):
        for run_id in sorted(set(declared)):
            if declared.count(run_id) > 1:
                diagnostics.append(
                    Diagnostic(
                        "DOCTOR.DUPLICATE",
                        "warn",
                        subject=run_id,
                        hint=(
                            f"run id {run_id!r} is declared more than once in [[run]];"
                            " the mirror and runs/<id>/ name the same run, a second"
                            " [[run]] entry does not"
                        ),
                    )
                )
    return diagnostics


def _doctor_single_copy(facts: Facts) -> list[Diagnostic]:
    """Doctor — a pin with no replicated copy is one disk failure from gone."""
    diagnostics: list[Diagnostic] = []
    for entry in facts.entries("data"):
        name = _text(entry.get("name"))
        if not name:
            continue
        if _flag(entry.get("replicated")) and _text(entry.get("remote")):
            continue
        diagnostics.append(
            Diagnostic(
                "DOCTOR.SINGLE_COPY",
                "warn",
                subject=name,
                hint=(
                    f"pin {name!r} is single-copy (replicated/remote unset); retirement"
                    " cannot rely on it and a lost disk loses the capture (PRD §10)"
                ),
            )
        )
    return diagnostics


def doctor(facts: Facts) -> list[Diagnostic]:
    """Everything :func:`evaluate` reports plus the doctor-only checks.

    All doctor-only checks are warnings (PRD §5.4: warnings never fail a build).
    ``facts.files`` must be a repository-relative listing for the file checks; an
    empty listing skips them rather than inventing a verdict.
    """
    diagnostics = list(evaluate(facts))
    diagnostics.extend(_doctor_files(facts))
    diagnostics.extend(_doctor_template(facts))
    diagnostics.extend(_doctor_stale_runs(facts))
    diagnostics.extend(_doctor_handover(facts))
    diagnostics.extend(_doctor_duplicates(facts))
    diagnostics.extend(_doctor_single_copy(facts))
    return _sorted(diagnostics)


# --- the one I/O boundary --------------------------------------------------


def _read_text(path: Path) -> str:
    """Read ``path`` as UTF-8, or return ``""`` when it is absent/unreadable."""
    try:
        return path.read_text(encoding="utf-8")
    except OSError:
        return ""


def _parse_moment(value: Any) -> _dt.datetime | None:
    """Parse an ISO date/timestamp into an aware UTC datetime, or ``None``."""
    text = _text(value)
    if not text:
        return None
    candidate = text[:-1] + "+00:00" if text.endswith("Z") else text
    try:
        moment = _dt.datetime.fromisoformat(candidate)
    except ValueError:
        return None
    if moment.tzinfo is None:
        return moment.replace(tzinfo=_dt.timezone.utc)
    return moment.astimezone(_dt.timezone.utc)


def protocol_path(base: Path, claim_id: str, revision: Any) -> Path | None:
    """The protocol file a Claim revision's digest is re-derived from, or ``None``.

    The schema records the protocol *digest*, not its body, so the body lives in
    ``notes/``. The convention is ``protocol-<claim>-rev<rev>.json``; a draft
    has no revision and may use ``protocol-<claim>-<label>.json`` when exactly
    one such file exists. No file means the digest cannot be re-derived, and no
    drift is claimed.
    """
    notes = base / "notes"
    slug = claim_id.lower()
    candidates: list[Path] = []
    if revision not in (None, ""):
        exact = notes / f"protocol-{slug}-rev{revision}.json"
        if exact.is_file():
            candidates = [exact]
    if not candidates:
        try:
            candidates = sorted(notes.glob(f"protocol-{slug}-*.json"))
        except OSError:
            candidates = []
    return candidates[0] if len(candidates) == 1 else None


def load_protocol(base: Path, claim_id: str, revision: Any) -> Mapping[str, Any] | None:
    """Parse the protocol file :func:`protocol_path` names; ``None`` when absent or not a mapping."""
    path = protocol_path(base, claim_id, revision)
    if path is None:
        return None
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return value if isinstance(value, Mapping) else None


def _list_files(base: Path) -> tuple[str, ...]:
    """Return the repository-relative file listing ``doctor`` reads."""
    found: list[str] = []
    try:
        for path in base.rglob("*"):
            relative = path.relative_to(base)
            if any(part in (".git", "__pycache__", ".pytest_cache") for part in relative.parts):
                continue
            if path.is_file():
                found.append(relative.as_posix())
    except OSError:
        return ()
    return tuple(sorted(found))


def load_facts(root: str | Path) -> tuple[Facts | None, list[Diagnostic]]:
    """Load a repository into :class:`Facts`; the module's only I/O.

    The manifest is parsed with :mod:`julian.manifest` and shape-checked; run
    manifests are indexed by :mod:`julian.runs`; pins are re-hashed locally at
    their dataset root (the repository root for every implicit ``self`` pin) and
    dependencies compared to their recorded snapshots; the protocol bodies are
    read from ``notes/``. A missing manifest returns ``(None, diagnostics)``.
    Nothing here decides a rule: :func:`evaluate` does.
    """
    base = Path(root).resolve()
    document, diagnostics = manifest.load(base / MANIFEST_NAME)
    if document is None:
        return None, diagnostics
    diagnostics.extend(manifest.validate_shape(document))
    plain = _plain(document)

    run_documents, run_problems = runs.index(base)
    diagnostics.extend(run_problems)

    probe_states: dict[str, str] = {}
    for entry in _entries(plain, "probe"):
        probe_id = _text(entry.get("id"))
        if probe_id:
            probe_states[probe_id] = _text(entry.get("state"))

    pin_checks: dict[str, str] = {}
    pin_datasets: dict[str, str] = {}
    not_rehashed: list[str] = []
    diagnostics.extend(pins.declaration_findings(plain))

    # Resolve every declared dataset once: the root its bytes live at (S17),
    # and that resolution's own findings. A pin with no ``dataset`` key is on
    # the implicit ``self`` dataset and resolves to the repository root.
    resolved: dict[str, Path | None] = {}
    resolution_findings: dict[str, list[Diagnostic]] = {}
    pin_source_gaps: dict[str, tuple[tuple[str, int], ...]] = {}
    for entry in _entries(plain, "data"):
        name = _text(entry.get("name"))
        if not name:
            continue
        ident = pins.dataset_of(entry)
        pin_datasets[name] = ident
        if not (entry.get("path") or entry.get("paths")):
            pin_checks[name] = PIN_UNVERIFIABLE
            continue
        if ident not in resolved:
            dataset_root, _, findings = pins.resolve(base, ident, doc=plain)
            resolved[ident] = dataset_root
            # DS.UNKNOWN is the declaration check's finding, reported above for
            # the pin that names it; the resolver's copy is the same fact.
            resolution_findings[ident] = [
                finding for finding in findings if finding.code != "DS.UNKNOWN"
            ]
        dataset_root = resolved[ident]
        if dataset_root is None:
            # No local copy of the dataset (S17): grade by verb, and record
            # that this pin was not re-hashed so a green run over zero bytes is
            # visible.
            pin_checks[name] = PIN_LOCAL_ABSENT
            not_rehashed.append(name)
            continue
        problems = pins.verify(base, name, remote=False, dataset_root=dataset_root)
        if any(problem.code == "PIN.LFS_POINTER" for problem in problems):
            pin_checks[name] = PIN_LFS_POINTER
        elif any(problem.code == "PIN.MISMATCH" for problem in problems):
            pin_checks[name] = PIN_MISMATCH
        elif any(problem.code in ("PIN.MISSING", "PIN.UNREADABLE") for problem in problems):
            pin_checks[name] = PIN_MISSING
        elif any(problem.code == "PIN.UNVERIFIABLE" for problem in problems):
            pin_checks[name] = PIN_UNVERIFIABLE
        else:
            pin_checks[name] = PIN_MATCH
        declared_gaps = pins.source_declared_gaps(dataset_root, entry)
        if declared_gaps:
            pin_source_gaps[name] = tuple(declared_gaps)

    for ident in resolved:
        diagnostics.extend(resolution_findings[ident])

    dependency_checks: dict[str, str] = {}
    for entry in _entries(plain, "requires"):
        subject = _dependency_subject(entry)
        snapshot = _text(entry.get("snapshot"))
        if not snapshot:
            continue
        problems = hashing.verify_file(base / snapshot, _text(entry.get("sha256")))
        if any(problem.code == "PIN.MISMATCH" for problem in problems):
            dependency_checks[subject] = PIN_MISMATCH
        elif any(problem.code == "PIN.MISSING" for problem in problems):
            dependency_checks[subject] = PIN_MISSING
        else:
            dependency_checks[subject] = PIN_MATCH

    protocols: dict[str, Mapping[str, Any]] = {}
    for entry in _entries(plain, "claim"):
        claim_id = _text(entry.get("id"))
        if not claim_id:
            continue
        protocol = load_protocol(base, claim_id, entry.get("rev"))
        if protocol is not None:
            protocols[claim_ref_key(claim_id, entry.get("rev"))] = protocol

    manifest_digests: dict[str, str] = {}
    run_ids = set(run_documents)
    run_ids |= {_text(entry.get("id")) for entry in _entries(plain, "run")}
    for run_id in sorted(run_id for run_id in run_ids if run_id):
        digest, _ = hashing.sha256_file(base / runs.RUNS_DIR / run_id / runs.RUN_MANIFEST)
        if digest:
            manifest_digests[run_id] = digest

    facts = Facts(
        manifest=plain,
        runs={key: _plain(value) for key, value in run_documents.items()},
        probe_states=probe_states,
        pin_checks=pin_checks,
        dependency_checks=dependency_checks,
        protocols=protocols,
        readme=_read_text(base / "README.md"),
        handover=plain.get("handover"),
        manifest_digests=manifest_digests,
        output_durability={},
        files=_list_files(base),
        gitignore=_read_text(base / ".gitignore"),
        now=None,
        pin_datasets=pin_datasets,
        pin_source_gaps=pin_source_gaps,
        not_rehashed=tuple(not_rehashed),
    )
    return facts, diagnostics


def check_report(
    root: str | Path,
) -> tuple[list[Diagnostic], Facts | None]:
    """``check`` plus the facts its report needs; read-only and offline.

    :func:`check` returns only the diagnostics; the CLI also reports how many
    pins were not re-hashed because their dataset is absent (S17), which needs
    the facts back.
    """
    facts, diagnostics = load_facts(root)
    if facts is None:
        return _sorted(diagnostics), None
    diagnostics = list(diagnostics)
    diagnostics.extend(evaluate(facts))
    thesis = _text(facts.manifest.get("thesis"))
    claims = facts.entries("claim")
    verdicts = facts.entries("verdict")
    findings = facts.entries("finding")
    diagnostics.extend(readme.stage_check(facts.readme, thesis, claims, verdicts, findings))
    diagnostics.extend(readme.results_citations(facts.readme, verdicts)[1])
    diagnostics.extend(readme.abstract_rewritten(facts.readme, thesis))
    return _sorted(diagnostics), facts


def check(root: str | Path) -> list[Diagnostic]:
    """Check a repository: manifest integrity, the eight rules and the README.

    Read-only and offline (PRD §9). The README contract is :mod:`julian.readme`;
    the evidence rules are :func:`evaluate`. Exit-2-worthy diagnostics are the
    errors; warnings never fail.
    """
    diagnostics, _ = check_report(root)
    return diagnostics


def gate(facts: Facts, transition: str) -> list[Diagnostic]:
    """Return the diagnostics that block ``transition``; read-only.

    ``transition`` is one of :data:`TRANSITIONS`. The gate reuses
    :func:`evaluate`, so it can print a verdict for a transition without
    performing it: ``freeze`` is blocked by a Claim rule or a blocking Review,
    ``verify`` by a run, claim, probe or finding rule, and ``retire`` by those
    plus pins, verdicts, release durability and a stale Handover. ``release``
    judges the prospective Release a publish would append (see
    :func:`release_gate`), so the read-only gate and ``release publish`` answer
    with the same blockers. Only errors block; warnings are advice (PRD §5.4,
    §9). ``gate`` is in the promotion path, so it grades an absent dataset as an
    error (S17).
    """
    if transition not in TRANSITIONS:
        raise ValueError(
            f"unknown transition {transition!r}; expected one of {', '.join(TRANSITIONS)}"
        )
    if transition == "release":
        return release_gate(facts, prospective_release(facts))
    prefixes = _TRANSITION_CODES[transition]
    graded = replace(facts, absent_severity="error")
    blocking = [
        diagnostic
        for diagnostic in evaluate(graded)
        if diagnostic.is_error and diagnostic.code.startswith(prefixes)
    ]
    if transition == "retire":
        blocking.extend(_handover_diagnostics(graded, "error"))
    return _sorted(blocking)
