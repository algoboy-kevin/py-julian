"""The staged front page and the Handover freshness rule (PRD §7, §6.3, §8).

A research repository's ``README.md`` is a *staged* document: the section set
and its order change with the Thesis state (PRD §7), and a section may not
appear before its evidence exists. This module is the parser and the rules; it
writes nothing and imports no CLI.

Four rules live here:

* :func:`stage_check` — the required headings of the stage, in the required
  order, with ``Results``/``Data`` forbidden while exploring. A missing heading
  is ``README.STAGE_MISSING``, a heading out of order is
  ``README.STAGE_ORDER`` and a premature one is ``README.FORBIDDEN``. Extra
  headings the stage does not list are tolerated: PRD §7 speaks of *required*
  sections, and ``retired`` is defined as ``concluded`` plus two, so a retired
  README also satisfies the concluded stage.
* :func:`results_citations` — every Results bullet must cite a Claim or Verdict
  id (``README.UNCITED``), and a Results section over no accepted Verdict is an
  error (``README.RESULTS_WITHOUT_VERDICT``) rather than prose.
* :func:`abstract_rewritten` — at ``concluded``/``retired`` the Abstract states
  the answer: it may not still ask the question and may not keep the template's
  placeholders (``README.ABSTRACT_STALE``).
* :func:`handover_freshness` — the ``[handover]`` table must name the latest
  Release and postdate the newest run (``DOC.HANDOVER_STALE``, a warning
  mid-study and an error when the caller is gating a release).

Two more helpers serve the callers around those rules: :func:`duplicate_front_pages`
enforces one front page (a ``notes/**/README.md`` is a warning, not a failure —
``notes/`` is non-authoritative prose) and :func:`digest` is the ``readme_sha256``
a Release records.

Parsing is deliberately literal: level-1 is the title, level-2 is a section,
front matter and fenced code blocks are skipped. Nothing here raises on odd
input; a document the parser cannot make sense of is a diagnostic.
"""

from __future__ import annotations

import datetime as _dt
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Iterable

from julian.hashing import sha256_text
from julian.model import Diagnostic

__all__ = [
    "Section",
    "Citation",
    "STAGE_SECTIONS",
    "STAGE_BY_THESIS",
    "PLACEHOLDERS",
    "parse",
    "title",
    "headings",
    "stage_check",
    "results_citations",
    "abstract_rewritten",
    "duplicate_front_pages",
    "handover_freshness",
    "latest_release_id",
    "handover_stale_hint",
    "digest",
]

#: Required level-2 sections per stage, in the required order (PRD §7). The
#: first entry, ``Title``, is the document's single level-1 heading.
STAGE_SECTIONS: dict[str, tuple[str, ...]] = {
    "exploring": ("Title", "Abstract", "Method", "Status", "Owner and dates", "Links"),
    "active": (
        "Title",
        "Abstract",
        "Claims and protocol",
        "Data",
        "How to reproduce",
        "Current evidence",
        "Method",
        "Status",
        "Links",
    ),
    "concluded": (
        "Title",
        "Abstract",
        "Results",
        "Data",
        "Reproduction",
        "Method",
        "Limitations",
        "Citation",
        "Links",
    ),
    "retired": (
        "Title",
        "Abstract",
        "Results",
        "Data",
        "Reproduction",
        "Method",
        "Limitations",
        "Citation",
        "Final record",
        "Superseded-by",
        "Links",
    ),
}

#: Thesis state to README stage. A pivot is still an active investigation, so it
#: keeps the ``active`` front page (PRD §6.3, §7).
STAGE_BY_THESIS: dict[str, str] = {
    "exploring": "exploring",
    "active": "active",
    "pivoted": "active",
    "concluded": "concluded",
    "retired": "retired",
}

#: Markers the ``res-v3`` template writes into an unwritten section. Any of them
#: left in a concluded Abstract means the answer was never written.
PLACEHOLDERS = ("TODO", "Replace this paragraph")

#: Headings that name the same section. PRD §7 says "Reproduction recipe" and
#: the concluded fixture uses it; both spellings satisfy the requirement.
_ALIASES: dict[str, tuple[str, ...]] = {
    "reproduction": ("reproduction", "reproduction recipe"),
}

#: A Results bullet must cite one of these ids (PRD §7 rule 2).
_CITATION = re.compile(r"(?<![A-Za-z0-9_@])([CV]\d+(?:@rev\d+)?)(?![A-Za-z0-9_])")

_TITLE = re.compile(r"^#[ \t]+(.*?)\s*$")
_SECTION = re.compile(r"^##[ \t]+(.*?)\s*$")
_FENCE = re.compile(r"^\s*(```|~~~)")


# --- parsing ---------------------------------------------------------------


@dataclass(frozen=True)
class Section:
    """One level-2 section: its heading, its body and where it starts.

    ``line`` is the 1-based line of the heading; ``body_line`` is the 1-based
    line where the body begins, so a diagnostic can point at a bullet.
    """

    heading: str
    body: str = ""
    line: int = 0
    body_line: int = 0


@dataclass(frozen=True)
class Citation:
    """One Results bullet and the Claim/Verdict ids it cites."""

    text: str
    ids: tuple[str, ...] = ()
    line: int = 0

    @property
    def cites_verdict(self) -> bool:
        """True when the bullet cites at least one Verdict id."""
        return any(identifier.startswith("V") for identifier in self.ids)


def _lines(text: str) -> list[str]:
    """Split ``text`` into lines, normalising CRLF and lone CR to LF."""
    return text.replace("\r\n", "\n").replace("\r", "\n").split("\n")


def _after_front_matter(lines: list[str]) -> int:
    """Return the index of the first line after a leading ``---`` block.

    A HuggingFace dataset card starts with YAML front matter (the ``res-v3``
    template writes one for ``--host hf``). It is metadata, not content: a
    ``# comment`` line inside it is not the page title. An unterminated block is
    not front matter and is returned as ``0``.
    """
    index = 0
    while index < len(lines) and not lines[index].strip():
        index += 1
    if index == len(lines) or lines[index].strip() != "---":
        return 0
    for closing in range(index + 1, len(lines)):
        if lines[closing].strip() in ("---", "..."):
            return closing + 1
    return 0


def _title_positions(lines: list[str]) -> list[tuple[int, str]]:
    """Return ``(1-based line, text)`` for every level-1 heading outside fences."""
    found: list[tuple[int, str]] = []
    in_fence = False
    for index in range(_after_front_matter(lines), len(lines)):
        line = lines[index]
        if _FENCE.match(line):
            in_fence = not in_fence
            continue
        if in_fence:
            continue
        match = _TITLE.match(line)
        if match:
            found.append((index + 1, match.group(1).strip()))
    return found


def parse(text: str) -> tuple[list[Section], list[Diagnostic]]:
    """Return the level-2 sections of ``text`` and any parse diagnostics.

    Sections keep file order. Front matter and fenced code blocks are skipped,
    so a ``## heading`` quoted inside a fenced example is not a section. An
    empty document is ``README.PARSE``; a document with no level-1 title, or
    more than one, is ``README.TITLE`` (a warning — the first title is the page
    title). Both are warnings or errors from ``doctor``'s point of view and
    neither stops the caller from reading the sections that are present.
    """
    lines = _lines(text)
    if not text.strip():
        return [], [
            Diagnostic(
                "README.PARSE",
                "error",
                subject="README.md",
                hint="the front page is empty; it must be at least a title",
            )
        ]

    sections: list[Section] = []
    heading: tuple[int, str] | None = None
    body: list[str] = []
    body_line = 0
    in_fence = False

    def flush() -> None:
        nonlocal heading, body
        if heading is not None:
            raw = "\n".join(body)
            text = raw.strip("\n")
            # ``body`` is normalised without its leading blank lines; keep the
            # line map honest by advancing ``body_line`` past them.
            offset = len(raw) - len(raw.lstrip("\n"))
            sections.append(
                Section(
                    heading=heading[1],
                    body=text,
                    line=heading[0],
                    body_line=body_line + offset,
                )
            )
        heading = None
        body = []

    for index in range(_after_front_matter(lines), len(lines)):
        line = lines[index]
        if _FENCE.match(line):
            in_fence = not in_fence
            if heading is not None:
                body.append(line)
            continue
        if not in_fence:
            section = _SECTION.match(line)
            if section:
                flush()
                heading = (index + 1, section.group(1).strip())
                body_line = index + 2
                continue
        if heading is not None:
            body.append(line)
    flush()

    diagnostics: list[Diagnostic] = []
    titles = _title_positions(lines)
    if not titles:
        diagnostics.append(
            Diagnostic(
                "README.TITLE",
                "warn",
                subject="Title",
                hint="no level-1 heading: the front page starts with '# <thesis title>'",
            )
        )
    elif len(titles) > 1:
        diagnostics.append(
            Diagnostic(
                "README.TITLE",
                "warn",
                subject="Title",
                hint=f"{len(titles)} level-1 headings; only the first is the page title",
            )
        )
    return sections, diagnostics


def title(text: str) -> str:
    """Return the first level-1 heading of ``text``, or ``""``."""
    titles = _title_positions(_lines(text))
    return titles[0][1] if titles else ""


def headings(sections: Iterable[Section]) -> list[str]:
    """Return the headings of ``sections`` in order."""
    return [section.heading for section in sections]


def _normalise(heading: str) -> str:
    """Fold a heading for comparison: case, spacing, backticks, trailing colon."""
    return " ".join(heading.replace("`", "").strip().rstrip(":").split()).lower()


def _matches(required: str, heading: str) -> bool:
    """True when ``heading`` satisfies the required section ``required``."""
    folded = _normalise(required)
    candidates = _ALIASES.get(folded, (folded,))
    return _normalise(heading) in candidates


# --- stage check (PRD §7) --------------------------------------------------


def _count(items: Iterable[Any]) -> int:
    """Count ``items``, accepting a generator once."""
    return len(items) if isinstance(items, (list, tuple)) else len(list(items))


def _accepted_verdicts(verdicts: Iterable[Any]) -> list[Any]:
    """Return the entries whose ``state`` is ``accepted`` (dicts or views)."""
    accepted: list[Any] = []
    for verdict in verdicts:
        state = verdict.get("state") if hasattr(verdict, "get") else getattr(verdict, "state", "")
        if str(state or "") == "accepted":
            accepted.append(verdict)
    return accepted


def _missing_hint(stage: str, name: str, claims: int, verdicts: int, findings: int) -> str:
    """Explain why the stage requires ``name``, using the objects on record."""
    if name == "Claims and protocol":
        return (
            f"{claims} claim(s) on record; this section carries each frozen revision,"
            " its falsifier and its decision rule"
        )
    if name == "Results":
        return (
            f"{verdicts} accepted verdict(s) on record; Results states each claim's"
            " verdict, tier and what it does not establish, one line each"
        )
    if name == "Data":
        return "Data names the pins, their fingerprints and their completeness (PRD §6.6)"
    if name == "Reproduction":
        return "Reproduction names the exact claim revision, code revision, pins and slice"
    if name == "Citation":
        return "Citation is the citable form of the result: release id and date"
    if name == "Limitations":
        return f"Limitations states what the {findings} attested finding(s) do not establish"
    return f"the {stage} stage requires a '{name}' section (PRD §7)"


def _forbidden_hint(stage: str, name: str, claims: int, verdicts: int, findings: int) -> str:
    """Explain why ``name`` may not appear at ``stage``."""
    return (
        f"'{name}' at the {stage} stage: {claims} claim(s), {verdicts} accepted verdict(s)"
        f" and {findings} attested finding(s) exist, so the section has no evidence to report"
    )


def stage_check(
    text: str,
    thesis_state: str,
    claims: Iterable[Any] = (),
    verdicts: Iterable[Any] = (),
    findings: Iterable[Any] = (),
) -> list[Diagnostic]:
    """Check ``text`` against the section contract of its stage (PRD §7).

    ``thesis_state`` is the manifest's ``thesis`` value; ``claims``, ``verdicts``
    and ``findings`` are the manifest's arrays (plain mappings or the typed
    views of :mod:`julian.model`) and are used to explain a diagnostic with
    what is actually on record.

    Diagnostics, all errors because PRD §7 is a contract a release blocks on:

    * ``README.STAGE_MISSING`` — a required heading of the stage is absent.
    * ``README.STAGE_ORDER`` — the required headings are present but not in the
      stage's order (including a title that sits after a section).
    * ``README.FORBIDDEN`` — ``Results`` or ``Data`` at ``exploring``: the
      section exists before its object does.

    Headings the stage does not list are tolerated (PRD §7 names required
    sections; ``retired`` is ``concluded`` plus two). An unknown thesis state
    yields a single ``README.STAGE`` warning rather than a guess.
    """
    stage = STAGE_BY_THESIS.get(str(thesis_state))
    if stage is None:
        return [
            Diagnostic(
                "README.STAGE",
                "warn",
                subject=str(thesis_state),
                hint=(
                    "no README stage is defined for this thesis state; expected one of "
                    + ", ".join(sorted(STAGE_BY_THESIS))
                ),
            )
        ]

    claim_list = list(claims)
    verdict_list = list(verdicts)
    finding_list = list(findings)
    counts = (_count(claim_list), _count(_accepted_verdicts(verdict_list)), _count(finding_list))

    sections, _ = parse(text)
    present = headings(sections)
    required = STAGE_SECTIONS[stage]
    diagnostics: list[Diagnostic] = []

    if stage == "exploring":
        for banned in ("Results", "Data"):
            for heading in present:
                if _normalise(heading) == _normalise(banned):
                    diagnostics.append(
                        Diagnostic(
                            "README.FORBIDDEN",
                            "error",
                            subject=heading,
                            hint=_forbidden_hint(stage, banned, *counts),
                        )
                    )
                    break

    # Position of each required section: the title is before every section, so
    # it sorts at -1; sections are ordered by appearance.
    positions: dict[str, int] = {}
    titles = _title_positions(_lines(text))
    if "Title" in required and titles:
        positions["Title"] = -1
        first_section = sections[0].line if sections else 0
        if first_section and titles[0][0] > first_section:
            diagnostics.append(
                Diagnostic(
                    "README.STAGE_ORDER",
                    "error",
                    subject="Title",
                    hint=f"the title belongs before the first section, not after it ({stage} stage)",
                )
            )
    for name in required:
        if name == "Title":
            continue
        for index, heading in enumerate(present):
            if _matches(name, heading):
                positions[name] = index
                break

    for name in required:
        if name not in positions:
            diagnostics.append(
                Diagnostic(
                    "README.STAGE_MISSING",
                    "error",
                    subject=name,
                    hint=_missing_hint(stage, name, *counts),
                )
            )

    ordered = [(positions[name], name) for name in required if name in positions]
    highest = -2
    previous = ""
    for position, name in ordered:
        if position < highest:
            diagnostics.append(
                Diagnostic(
                    "README.STAGE_ORDER",
                    "error",
                    subject=name,
                    hint=(
                        f"'{name}' is out of order: the {stage} stage places it after"
                        f" '{previous}', not before it"
                    ),
                )
            )
        else:
            previous = name
        highest = max(highest, position)

    return sorted(diagnostics, key=Diagnostic.sort_key)


# --- Results citations (PRD §7 rule 2) -------------------------------------


def _bullets(body: str, first_line: int) -> list[Citation]:
    """Split a section body into bullets, carrying each bullet's line number."""
    bullets: list[Citation] = []
    text = ""
    line = 0
    for offset, raw in enumerate(body.split("\n")):
        stripped = raw.strip()
        if stripped.startswith(("- ", "* ")):
            if text:
                bullets.append(Citation(text=text, ids=tuple(_ids(text)), line=line))
            text = stripped
            line = first_line + offset
        elif text and stripped:
            text = f"{text}\n{stripped}"
    if text:
        bullets.append(Citation(text=text, ids=tuple(_ids(text)), line=line))
    return bullets


def _ids(text: str) -> list[str]:
    """Return the distinct Claim/Verdict ids cited in ``text``, in order."""
    seen: dict[str, None] = {}
    for match in _CITATION.finditer(text):
        seen.setdefault(match.group(1), None)
    return list(seen)


def results_citations(
    text: str, verdicts: Iterable[Any] = ()
) -> tuple[list[Citation], list[Diagnostic]]:
    """Return the Results bullets of ``text`` with the ids each one cites.

    ``verdicts`` is the manifest's ``[[verdict]]`` array (or typed views); the
    rule is PRD §7 rule 2 — *Results cite Verdicts, one line each; a results
    section whose bullets cite nothing is a finding, not prose.*

    Diagnostics:

    * ``README.UNCITED`` (warning) — one per Results bullet citing no Claim or
      Verdict id.
    * ``README.RESULTS_WITHOUT_VERDICT`` (error) — the Results section exists
      while no Verdict is ``accepted``; the section has nothing to report yet.

    No Results section returns ``([], [])``: the section's presence is
    :func:`stage_check`'s business.
    """
    sections, _ = parse(text)
    results = next(
        (section for section in sections if _normalise(section.heading) == "results"), None
    )
    if results is None:
        return [], []

    diagnostics: list[Diagnostic] = []
    bullets = _bullets(results.body, results.body_line)
    for bullet in bullets:
        if not bullet.ids:
            diagnostics.append(
                Diagnostic(
                    "README.UNCITED",
                    "warn",
                    subject=bullet.text.split("\n", 1)[0][:80],
                    hint=(
                        f"Results bullet at line {bullet.line} cites no Claim or Verdict id;"
                        " cite the verdict it reports (PRD §7 rule 2)"
                    ),
                )
            )

    accepted = _accepted_verdicts(verdicts)
    if not accepted:
        diagnostics.append(
            Diagnostic(
                "README.RESULTS_WITHOUT_VERDICT",
                "error",
                subject="Results",
                hint=(
                    "the Results section exists but no Verdict is accepted;"
                    " a result is a Verdict, not prose (PRD §7 rule 1)"
                ),
            )
        )
    return bullets, sorted(diagnostics, key=Diagnostic.sort_key)


# --- the abstract at conclusion (PRD §7 rule 3) -----------------------------


def abstract_rewritten(text: str, thesis_state: str) -> list[Diagnostic]:
    """Check that the Abstract states the answer once the thesis is concluded.

    At ``concluded``/``retired`` the Abstract is rewritten to state the answer
    with its tier and limits (PRD §7 rule 3). It is stale
    (``README.ABSTRACT_STALE``, an error) when it still ends in a question mark
    or still carries one of the template's :data:`PLACEHOLDERS`. Before
    conclusion the question *is* the abstract, so nothing is reported; an
    absent Abstract is :func:`stage_check`'s diagnostic, not this one's.
    """
    stage = STAGE_BY_THESIS.get(str(thesis_state))
    if stage not in ("concluded", "retired"):
        return []
    sections, _ = parse(text)
    abstract = next(
        (section for section in sections if _normalise(section.heading) == "abstract"), None
    )
    if abstract is None:
        return []

    diagnostics: list[Diagnostic] = []
    body = abstract.body.strip()
    if body.endswith("?"):
        diagnostics.append(
            Diagnostic(
                "README.ABSTRACT_STALE",
                "error",
                subject="Abstract",
                hint=(
                    f"the thesis is {thesis_state} but the abstract still asks the question;"
                    " state the answer with its tier and its limits (PRD §7 rule 3)"
                ),
            )
        )
    for marker in PLACEHOLDERS:
        if marker.lower() in abstract.body.lower():
            diagnostics.append(
                Diagnostic(
                    "README.ABSTRACT_STALE",
                    "error",
                    subject="Abstract",
                    hint=f"placeholder marker {marker!r} survives at the {thesis_state} stage",
                )
            )
    return diagnostics


# --- one front page (notes/ is prose) --------------------------------------


def duplicate_front_pages(root: str | Path) -> list[Diagnostic]:
    """Warn when a second front page exists under ``notes/``.

    PRD §7 gives ``notes/`` to prose and the root ``README.md`` to the front
    page. A ``notes/**/README.md`` is a doctor-level warning
    (``README.DUPLICATE``), not a check failure: notes are non-authoritative and
    may discuss results, they just may not become a second front page. A
    missing ``notes/`` directory is not a finding.
    """
    base = Path(root) / "notes"
    if not base.is_dir():
        return []
    diagnostics: list[Diagnostic] = []
    found = sorted(
        (path for path in base.rglob("*") if path.is_file() and path.name.lower() == "readme.md"),
        key=lambda path: path.as_posix(),
    )
    for path in found:
        diagnostics.append(
            Diagnostic(
                "README.DUPLICATE",
                "warn",
                subject=path.relative_to(Path(root)).as_posix(),
                hint=(
                    "the root README.md is the only front page (PRD §7); notes/ holds prose,"
                    " and a second README would be read as a second front page"
                ),
            )
        )
    return diagnostics


# --- handover freshness (PRD §6.3, §8) -------------------------------------


def _as_text(value: Any) -> str:
    """Return ``value`` as a stripped string (``tomlkit`` items included)."""
    if value is None:
        return ""
    unwrap = getattr(value, "unwrap", None)
    if callable(unwrap):
        value = unwrap()
    return str(value).strip()


def _as_table(value: Any) -> Any:
    """Return ``value`` when it behaves like a mapping, else ``None``."""
    if value is None or isinstance(value, (str, bytes, list, tuple)):
        return None
    return value if hasattr(value, "get") else None


def _moment(value: Any) -> _dt.datetime | None:
    """Parse an ISO date or timestamp into an aware UTC datetime, or ``None``."""
    text = _as_text(value)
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


def latest_release_id(document: Any) -> str:
    """Return the id of the Release with the newest ``at`` date, or ``""``."""
    entries = document.get("release") if hasattr(document, "get") else None
    if not isinstance(entries, (list, tuple)):
        return ""
    epoch = _dt.datetime.min.replace(tzinfo=_dt.timezone.utc)
    best_moment = None
    best_id = ""
    for entry in entries:
        table = _as_table(entry)
        if table is None:
            continue
        release_id = _as_text(table.get("id"))
        if not release_id:
            continue
        moment = _moment(table.get("at")) or epoch
        if best_moment is None or moment >= best_moment:
            best_moment = moment
            best_id = release_id
    return best_id


def _newest_run(root: str | Path) -> tuple[_dt.datetime | None, str]:
    """Return ``(recorded datetime, run id)`` for the newest run, or ``(None, "")``."""
    from julian import runs as _runs

    documents, _ = _runs.index(root)
    best_moment: _dt.datetime | None = None
    best_id = ""
    for run_id, document in documents.items():
        moment = _moment(document.get("recorded"))
        if moment is None:
            continue
        if best_moment is None or moment > best_moment:
            best_moment = moment
            best_id = run_id
    return best_moment, best_id


def handover_stale_hint(
    reasons: Iterable[str],
    latest_release: str,
    newest_run: _dt.datetime | None,
    run_id: str,
) -> str:
    """The advice ``DOC.HANDOVER_STALE`` carries: what to refresh and what to record."""
    expected: list[str] = []
    if latest_release:
        expected.append(f'fresh_against = "{latest_release}"')
    if newest_run is not None:
        expected.append(f"updated after {run_id} (recorded {newest_run.isoformat()})")
    hint = "; ".join(reasons) + ". Refresh notes/HANDOVER.md and record it"
    if expected:
        hint += ": " + " and ".join(expected)
    return hint + "; `julian handover touch` writes the table (PRD §6.3)."


def handover_freshness(
    root: str | Path,
    manifest_doc: Any,
    readme_text: str,
    *,
    gate: bool = False,
) -> list[Diagnostic]:
    """Check the ``[handover]`` table against the latest run and Release.

    PRD §6.3 makes a Handover *current* when it was updated after the latest run
    and the latest Release; PRD §8 validates that it is fresh against the latest
    Release. The table is stale when ``fresh_against`` is not the latest
    release id, or when ``updated`` predates the newest run's ``recorded``
    moment. A missing table is stale too, once there is a run or a release to
    be fresh against.

    The diagnostic is ``DOC.HANDOVER_STALE``: a **warning** mid-study, because
    a working session legitimately runs ahead of its handover note, and an
    **error** when ``gate=True``, because a release may not ship with a stale
    state document. ``readme_text`` is accepted so a caller hands over one
    snapshot of the front page; this rule reads the manifest and the run index
    only, so the argument is not consulted.
    """
    del readme_text  # documented above: the freshness rule is manifest-only
    document = _as_table(manifest_doc)
    if document is None:
        return []

    handover = _as_table(document.get("handover"))
    newest_run, run_id = _newest_run(root)
    latest_release = latest_release_id(document)
    severity = "error" if gate else "warn"
    reasons: list[str] = []

    if handover is None:
        if newest_run is not None or latest_release:
            reasons.append("no [handover] table: the state document is not registered")
    else:
        fresh_against = _as_text(handover.get("fresh_against"))
        updated = _as_text(handover.get("updated"))
        if latest_release and fresh_against != latest_release:
            reasons.append(
                f"fresh_against is {fresh_against!r}, the latest Release is {latest_release!r}"
            )
        updated_at = _moment(updated)
        if updated_at is None:
            reasons.append(f"updated {updated!r} is not an ISO date")
        elif newest_run is not None and updated_at < newest_run:
            reasons.append(
                f"updated {updated} predates the newest run {run_id} ({newest_run.isoformat()})"
            )

    if not reasons:
        return []
    subject = _as_text(handover.get("document")) if handover is not None else "handover"
    return [
        Diagnostic(
            "DOC.HANDOVER_STALE",
            severity,
            subject=subject,
            hint=handover_stale_hint(reasons, latest_release, newest_run, run_id),
        )
    ]


# --- release digest --------------------------------------------------------


def digest(text: str) -> str:
    """Return the SHA-256 a Release records as ``readme_sha256`` (PRD §8).

    The digest is taken over the README as published, with line endings
    normalised by :func:`julian.hashing.sha256_text` — the same function the
    conformance fixture's ``REL1`` entry was built with, so the snapshot a
    reader sees in three years can be proved to be the one that was validated.
    """
    return sha256_text(text)
