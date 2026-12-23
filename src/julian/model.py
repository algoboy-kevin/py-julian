"""The schema-3 object model: states, lifecycles, diagnostics and typed views.

Pure data and constants — standard library only, no I/O, no ``tomlkit``. Every
state tuple is ordered and spelled exactly as the PRD (DOC1) §6.3 and §8 require;
:data:`LIFECYCLE` encodes §6.3 as ``{kind: {state: allowed next states}}``.

The typed views are thin: ``from_table`` accepts a mapping with the
``RESEARCH.toml`` keys of PRD §8 and ``to_table`` returns one. Keys a view does
not model are kept in ``extra`` rather than dropped, so a round-trip through a
view cannot silently delete a field a later schema adds. A view that omits an
optional key on input emits that key's default on output; the manifest itself
never uses the views to decide what to write.
"""

from __future__ import annotations

from dataclasses import dataclass, field, fields
from typing import Any, ClassVar

__all__ = [
    "THESIS_STATES",
    "CLAIM_STATES",
    "PROBE_STATES",
    "PIN_STATES",
    "RUN_CLASSES",
    "RUN_STATES",
    "FINDING_STATES",
    "VERDICT_STATES",
    "VERDICT_OUTCOMES",
    "REVIEW_STATES",
    "RELEASE_STATES",
    "HANDOVER_STATES",
    "DEPENDENCY_KINDS",
    "EVIDENCE_TIERS",
    "TIER_RANK",
    "SEVERITIES",
    "LIFECYCLE",
    "Diagnostic",
    "Thesis",
    "Claim",
    "Probe",
    "DatasetPin",
    "Dependency",
    "Run",
    "Finding",
    "Verdict",
    "Review",
    "Document",
    "Release",
    "can_transition",
    "next_states",
    "weaker_tier",
    "verdict_outcome",
]

# --- states (PRD §6.3, §8) -------------------------------------------------

THESIS_STATES = ("exploring", "active", "pivoted", "concluded", "retired")
CLAIM_STATES = ("draft", "frozen", "adjudicated", "superseded", "withdrawn")
PROBE_STATES = ("declared", "confirmed", "refuted", "expired")
PIN_STATES = ("local", "replicated", "verified")
RUN_CLASSES = ("exploratory", "confirmatory", "verification")
RUN_STATES = ("recorded", "verified", "failed", "incomplete", "invalidated")
FINDING_STATES = ("provisional", "attested", "invalidated")
VERDICT_STATES = ("proposed", "accepted", "superseded", "invalidated")
VERDICT_OUTCOMES = ("accept", "refute", "inconclusive")
VERDICT_OUTCOME_ALIASES = {"accepted": "accept", "refuted": "refute"}
REVIEW_STATES = ("open", "resolved", "waived")
RELEASE_STATES = ("published", "superseded", "retracted")
HANDOVER_STATES = ("current", "stale")
DEPENDENCY_KINDS = ("release", "pin", "engine")

#: Evidence tiers, weakest to strongest (PRD §6.4).
EVIDENCE_TIERS = ("proxy", "replicated", "direct")
TIER_RANK = {tier: rank for rank, tier in enumerate(EVIDENCE_TIERS)}

#: Allowed diagnostic severities, most severe first.
SEVERITIES = ("error", "warn", "info")


def weaker_tier(a: str, b: str) -> str:
    """Return the weaker of two evidence tiers; idempotent when they match."""
    for tier in (a, b):
        if tier not in TIER_RANK:
            raise ValueError(f"unknown evidence tier: {tier!r}")
    return a if TIER_RANK[a] <= TIER_RANK[b] else b


def verdict_outcome(value: Any) -> str:
    """The canonical Verdict outcome for a recorded value, or ``""`` when it is not one."""
    text = str(value or "").strip().lower()
    text = VERDICT_OUTCOME_ALIASES.get(text, text)
    return text if text in VERDICT_OUTCOMES else ""


# --- lifecycles (PRD §6.3) -------------------------------------------------

#: ``{kind: {state: allowed next states}}``. Terminal states map to ``()``.
#: ``run`` also carries ``exploratory``: the run class is terminal in that class,
#: so an exploratory run has no state after ``recorded``.
#: ``handover`` maps "refreshed" back onto ``current``; ``document`` has no
#: lifecycle of its own beyond the governed Handover role.
LIFECYCLE: dict[str, dict[str, tuple[str, ...]]] = {
    "thesis": {
        "exploring": ("active",),
        "active": ("pivoted", "concluded"),
        "pivoted": ("active", "concluded"),
        "concluded": ("retired",),
        "retired": ("active",),  # reopenable
    },
    "claim": {
        "draft": ("frozen", "withdrawn"),
        "frozen": ("adjudicated", "superseded", "withdrawn"),
        "adjudicated": ("superseded", "withdrawn"),
        "superseded": (),
        "withdrawn": (),
    },
    "probe": {
        "declared": ("confirmed", "refuted", "expired"),
        "confirmed": ("refuted",),
        "refuted": (),
        "expired": (),
    },
    "pin": {
        "local": ("replicated",),
        "replicated": ("verified",),
        "verified": (),
    },
    "run": {
        "exploratory": (),
        "recorded": ("verified", "failed", "incomplete", "invalidated"),
        "verified": ("invalidated",),
        "failed": (),
        "incomplete": (),
        "invalidated": (),
    },
    "finding": {
        "provisional": ("attested", "invalidated"),
        "attested": ("invalidated",),
        "invalidated": (),
    },
    "verdict": {
        "proposed": ("accepted", "superseded", "invalidated"),
        "accepted": ("superseded", "invalidated"),
        "superseded": (),
        "invalidated": (),
    },
    "review": {
        "open": ("resolved", "waived"),
        "resolved": (),
        "waived": (),
    },
    "release": {
        "published": ("superseded", "retracted"),
        "superseded": (),
        "retracted": (),
    },
    "handover": {
        "current": ("stale",),
        "stale": ("current",),  # refreshed
    },
}


def next_states(kind: str, src: str) -> tuple[str, ...]:
    """Allowed states after ``src`` for ``kind``; empty for anything unknown."""
    return LIFECYCLE.get(kind, {}).get(src, ())


def can_transition(kind: str, src: str, dst: str) -> bool:
    """True when ``src -> dst`` is a legal edge for ``kind``."""
    return dst in next_states(kind, src)


# --- diagnostics -----------------------------------------------------------


@dataclass(frozen=True)
class Diagnostic:
    """One validation message; immutable, deterministic to sort.

    ``code`` is a dotted uppercase namespace (``MANIFEST.PARSE``,
    ``MANIFEST.TYPE``, ``CLAIM.ANCHOR_DRIFT``). ``subject`` names the object,
    field or anchor the message is about; ``hint`` is advice for a human.
    """

    code: str
    severity: str
    subject: str = ""
    hint: str = ""

    def __post_init__(self) -> None:
        if self.severity not in SEVERITIES:
            raise ValueError(f"unknown severity: {self.severity!r}")

    @property
    def is_error(self) -> bool:
        return self.severity == "error"

    def sort_key(self) -> tuple[int, str, str]:
        """Order errors first, then by code and subject."""
        return (0 if self.is_error else 1, self.code, self.subject)


# --- typed views of the eleven objects -------------------------------------


def _plain(value: Any) -> Any:
    """Return a plain Python value, unwrapping ``tomlkit`` items and tuples."""
    if isinstance(value, dict):
        return {key: _plain(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [_plain(item) for item in value]
    unwrap = getattr(value, "unwrap", None)
    if callable(unwrap):
        unwrapped = unwrap()
        if unwrapped is not value:
            return _plain(unwrapped)
    return value


class _Table:
    """``from_table`` / ``to_table`` for a frozen dataclass view.

    Subclasses declare ``extra: dict`` as their last field; unmodelled keys land
    there. ``_ALIASES`` maps a lowercase TOML key to the Python field that
    carries it when the TOML key is a reserved word (``run.class``).
    """

    _ALIASES: ClassVar[dict[str, str]] = {}

    #: declared by every concrete view; present only for the type checker
    extra: dict[str, Any]

    @classmethod
    def from_table(cls, table: Any) -> Any:
        known = {f.name for f in fields(cls)}  # type: ignore[arg-type]
        known.discard("extra")
        kwargs: dict[str, Any] = {}
        extra: dict[str, Any] = {}
        for key, value in dict(table).items():
            name = cls._ALIASES.get(key, key)
            if name in known:
                kwargs[name] = _plain(value)
            else:
                extra[key] = _plain(value)
        return cls(extra=extra, **kwargs)

    def to_table(self) -> dict[str, Any]:
        aliases = {field_name: key for key, field_name in self._ALIASES.items()}
        out: dict[str, Any] = {}
        for f in fields(self):
            if f.name == "extra":
                continue
            out[aliases.get(f.name, f.name)] = _plain(getattr(self, f.name))
        for key, value in self.extra.items():
            if key not in out:
                out[key] = _plain(value)
        return out


@dataclass(frozen=True)
class Thesis(_Table):
    """The repository's enduring investigation; the top-level manifest keys."""

    id: str = ""
    slug: str = ""
    title: str = ""
    thesis: str = ""
    template: str = ""
    tool: str = ""
    created: str = ""
    extra: dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class Claim(_Table):
    """A versioned, falsifiable proposition with a locked protocol."""

    id: str = ""
    rev: int = 0
    state: str = ""
    statement: str = ""
    falsifier: str = ""
    decision: str = ""
    protocol: str = ""
    anchor: str = ""
    sha256: str = ""
    supersedes: str = ""
    extra: dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class Probe(_Table):
    """A falsifiable check of the apparatus."""

    id: str = ""
    subject: str = ""
    question: str = ""
    state: str = ""
    result: str = ""
    evidence_sha256: str = ""
    extra: dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class DatasetPin(_Table):
    """A content-addressed pin: fingerprint, completeness, lineage."""

    name: str = ""
    collection: bool = False
    sha256: str = ""
    bytes: int = 0
    complete: bool = False
    gaps: Any = ()
    fidelity: str = ""
    formats: Any = ()
    parents: Any = ()
    producer: str = ""
    replicated: bool = False
    verified: bool = False
    remote: str = ""
    extra: dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class Dependency(_Table):
    """A pinned cross-repository link: release, remote pin or engine."""

    kind: str = ""
    repo: str = ""
    release: str = ""
    sha256: str = ""
    extra: dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class Run(_Table):
    """One immutable execution record. TOML key ``class`` is ``run_class``."""

    id: str = ""
    run_class: str = ""
    claim: str = ""
    code_rev: str = ""
    tree: str = ""
    slice_sha256: str = ""
    pins: Any = ()
    tier: str = ""
    ablations: Any = ()
    outputs_sha256: str = ""
    state: str = ""
    verifies: str = ""
    supersedes: str = ""
    why: str = ""
    extra: dict[str, Any] = field(default_factory=dict)

    _ALIASES: ClassVar[dict[str, str]] = {"class": "run_class"}


@dataclass(frozen=True)
class Finding(_Table):
    """A result attributed to exactly one run."""

    id: str = ""
    run: str = ""
    claim: str = ""
    state: str = ""
    tier: str = ""
    statement: str = ""
    ablations: Any = ()
    sample: Any = ()
    exclusions: Any = ()
    outputs: Any = ()
    extra: dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class Verdict(_Table):
    """A hedged judgement on one claim at no higher than its weakest finding."""

    id: str = ""
    claim: str = ""
    state: str = ""
    outcome: str = ""
    tier: str = ""
    establishes: str = ""
    does_not_establish: str = ""
    findings: Any = ()
    extra: dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class Review(_Table):
    """A methodological critique with severity and blocking authority."""

    id: str = ""
    subject: str = ""
    severity: str = ""
    state: str = ""
    note: str = ""
    extra: dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class Document(_Table):
    """Non-authoritative prose; ``handover`` is its one governed role."""

    id: str = ""
    path: str = ""
    role: str = ""
    state: str = ""
    sha256: str = ""
    extra: dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class Release(_Table):
    """An immutable checkpoint freezing the verified graph."""

    id: str = ""
    at: str = ""
    claims: Any = ()
    artifact: str = ""
    manifests: Any = ()
    readme_sha256: str = ""
    state: str = ""
    extra: dict[str, Any] = field(default_factory=dict)
