"""The derived catalogue and non-synthesising adoption (PRD §11).

A **seed** lists the repositories a machine knows about; **adoption** adds one
that already exists as a julian repository; the **catalogue** is a rendering of
what those repositories say about themselves. Three invent nothing:

* the seed is a list, not a store of truth — every field a row carries is read
  from that repository's ``RESEARCH.toml``, its run manifests and its
  ``README.md``;
* :func:`adopt` reads the manifest and copies ``id`` and ``slug`` into the seed.
  It creates no Claim, no run and no pin, and it never writes inside the adopted
  repository (its ``RESEARCH.toml`` is byte-identical afterwards);
* scanning is a *report*. :func:`scan` finds repositories; only an explicit
  :func:`adopt` call adds one to the seed.

Because the index is derived (PRD §5 principle 2), two calls to :func:`build`
over the same roots produce the same value, and :func:`render_json` /
:func:`render_markdown` are pure functions of that value: rows are sorted by id
then slug, no timestamp is printed, and no absolute path appears in either
rendering. Deleting ``index.json`` and rebuilding reproduces it byte-for-byte
(PRD §13 #13).

Ids are minted locally (PRD §11), so two repositories may legitimately claim one
id. :func:`build` reports that as ``CATALOG.ID_CLASH`` with the id as subject and
both slugs in the hint, keeps both rows, and marks neither authoritative.

Diagnostic codes this module emits: ``CATALOG.ID_CLASH``, ``CATALOG.NOT_A_REPO``,
``CATALOG.MANIFEST``, ``CATALOG.DUPLICATE`` and ``CATALOG.DAVID_WORKSPACE``.
The last three are refusals raised as :class:`CatalogError`, so a caller decides
whether to print them or to keep going.
"""

from __future__ import annotations

import json
import os
import tempfile
import tomllib
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Iterable, Mapping, Sequence

from julian import readme, templates
from julian.model import TIER_RANK, Diagnostic

__all__ = [
    "MANIFEST_NAME",
    "MAX_SCAN_DEPTH",
    "SKIP_DIRECTORIES",
    "CatalogError",
    "ClaimRow",
    "Row",
    "Catalogue",
    "Found",
    "ScanReport",
    "seed",
    "register",
    "build",
    "render_json",
    "render_markdown",
    "write",
    "adopt",
    "scan",
]

MANIFEST_NAME = "RESEARCH.toml"

#: Directories :func:`scan` never descends into. ``.git`` holds objects, not
#: research; ``.venv`` holds an installed tool whose own repository may carry a
#: manifest of its own.
SKIP_DIRECTORIES = frozenset({".git", ".venv", "node_modules", "__pycache__"})

#: How many directory levels below the scan root a manifest may sit. Deep enough
#: for ``<root>/<slug>/<study>/RESEARCH.toml`` and bounded so a scan of a home
#: directory terminates.
MAX_SCAN_DEPTH = 4

#: The seed table: ``[repos."<path>"]`` with ``id`` and ``slug``, the shape
#: ``init`` already reads through :func:`julian.templates.catalogue_ids`.
SEED_TABLE = "repos"


class CatalogError(Exception):
    """A refusal that carries the diagnostic it would print.

    Raised by the write paths (:func:`register`, :func:`adopt`) so a caller can
    act on ``error.code`` without parsing a message. ``diagnostic.subject`` is
    an identity (an id, a slug, a directory name) — never an absolute path,
    because a path here would make a rendering machine-dependent.
    """

    def __init__(self, code: str, subject: str = "", hint: str = "") -> None:
        super().__init__(f"{code}: {hint}" if hint else code)
        self.diagnostic = Diagnostic(code, "error", subject=subject, hint=hint)

    @property
    def code(self) -> str:
        """The diagnostic code, e.g. ``CATALOG.DUPLICATE``."""
        return self.diagnostic.code


# --- the seed --------------------------------------------------------------


def _seed_entries(seed_path: str | os.PathLike[str]) -> dict[str, Any]:
    """The seed's ``[repos]`` table as a mapping, or ``{}``.

    A missing, unreadable or malformed seed means "nothing is listed yet" —
    the same tolerance :func:`julian.templates.catalogue_ids` applies, because
    the seed is an index and its absence is not an error.
    """
    try:
        with Path(seed_path).open("rb") as handle:
            document = tomllib.load(handle)
    except (OSError, tomllib.TOMLDecodeError):
        return {}
    entries = document.get(SEED_TABLE)
    if not isinstance(entries, Mapping):
        return {}
    return dict(entries)


def seed(seed_path: str | os.PathLike[str]) -> list[Path]:
    """The repository roots recorded in the seed file, in file order.

    Order is the order the seed was written in, so a caller that appends with
    :func:`register` sees its own additions last. Comparison of a root against
    this list is a path comparison; :func:`adopt` and :func:`register` compare
    resolved paths so a symlinked checkout is not adopted twice.
    """
    return [Path(str(root)) for root in _seed_entries(seed_path)]


def _same_path(left: str | os.PathLike[str], right: str | os.PathLike[str]) -> bool:
    """True when two paths name the same directory, symlinks resolved."""
    return Path(left).resolve() == Path(right).resolve()


def _toml_string(value: str) -> str:
    """A TOML basic string; JSON escaping is a strict subset for our values."""
    return json.dumps(value, ensure_ascii=False)


def _atomic_write(path: Path, text: str) -> None:
    """Write ``text`` to ``path`` atomically, or leave ``path`` untouched.

    Serialised first, written to a temporary file in the same directory, flushed
    and fsynced, then moved into place with ``os.replace``. On any failure the
    temporary file is removed and ``path`` keeps its previous bytes.
    """
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(
        dir=str(target.parent), prefix=f".{target.name}.", suffix=".tmp"
    )
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as handle:
            handle.write(text)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(tmp_name, target)
    except BaseException:
        try:
            os.unlink(tmp_name)
        except OSError:
            pass
        raise


def _default_seed(seed_path: str | os.PathLike[str] | None) -> Path:
    """``seed_path`` when given, else the local seed ``init`` mints ids from."""
    return Path(seed_path) if seed_path is not None else templates.catalogue_path()


# --- adoption --------------------------------------------------------------


def register(
    root: str | os.PathLike[str],
    entry: Mapping[str, Any],
    seed_path: str | os.PathLike[str] | None = None,
) -> Path:
    """Append ``root`` to the seed and return the seed path.

    ``entry`` carries the identity a repository already states about itself —
    ``id`` and ``slug``, read from its ``RESEARCH.toml`` by :func:`adopt`. The
    seed block is appended as text, so whatever the file already holds (comments,
    unrelated tables, a hand-written note) survives verbatim; the write itself is
    atomic (temp file plus ``os.replace``). A path already present, compared with
    symlinks resolved, is refused with ``CATALOG.DUPLICATE`` and the seed keeps
    its bytes.
    """
    target_seed = _default_seed(seed_path)
    root_path = Path(root)
    for existing in seed(target_seed):
        if _same_path(existing, root_path):
            known = _seed_entries(target_seed).get(str(existing))
            subject = ""
            if isinstance(known, Mapping):
                subject = str(known.get("id") or known.get("slug") or "")
            raise CatalogError(
                "CATALOG.DUPLICATE",
                subject=subject or root_path.name,
                hint=(
                    f"{root_path.name} is already listed in the seed at {existing};"
                    " a repository is adopted once — edits to its manifest are read"
                    " at every rebuild, so the seed needs no second entry"
                ),
            )

    lines = [f"[{SEED_TABLE}.{_toml_string(str(root_path.resolve()))}]"]
    for key in ("id", "slug"):
        value = str(entry.get(key) or "")
        if value:
            lines.append(f"{key} = {_toml_string(value)}")
    block = "\n".join(lines) + "\n"

    try:
        existing_text = target_seed.read_text(encoding="utf-8")
    except FileNotFoundError:
        existing_text = ""
    if existing_text and not existing_text.endswith("\n"):
        existing_text += "\n"
    if existing_text:
        existing_text += "\n"
    _atomic_write(target_seed, existing_text + block)
    return target_seed


def _manifest(root: Path) -> dict[str, Any]:
    """A repository's manifest as a plain mapping, or a :class:`CatalogError`.

    Read with stdlib ``tomllib``: the catalogue reads many repositories and has
    no comment-preserving work to do, so it stays out of the ``tomlkit`` seam.
    """
    path = root / MANIFEST_NAME
    try:
        with path.open("rb") as handle:
            document = tomllib.load(handle)
    except FileNotFoundError:
        raise CatalogError(
            "CATALOG.NOT_A_REPO",
            subject=root.name,
            hint=(
                f"{root.name} holds no {MANIFEST_NAME}, so there is no Thesis to"
                " catalogue; adopt a research repository, or create one with julian init"
            ),
        ) from None
    except (OSError, tomllib.TOMLDecodeError) as exc:
        raise CatalogError(
            "CATALOG.MANIFEST",
            subject=root.name,
            hint=f"{root.name}/{MANIFEST_NAME} could not be parsed as TOML: {exc}",
        ) from None
    if not isinstance(document, dict):
        raise CatalogError(
            "CATALOG.MANIFEST",
            subject=root.name,
            hint=f"{root.name}/{MANIFEST_NAME} is not a TOML table",
        )
    return document


def adopt(
    root: str | os.PathLike[str],
    seed_path: str | os.PathLike[str] | None = None,
) -> Path:
    """List an existing julian repository in the seed, inventing nothing.

    The repository must already be one: it needs a ``RESEARCH.toml``
    (``CATALOG.NOT_A_REPO`` when it has none), and it must not be a product
    workspace — a ``.david/`` or ``docs/requirements/`` directory makes it david's,
    and the catalogue refuses to present a product repository as a research one
    (``CATALOG.DAVID_WORKSPACE``, PRD §2.3). The boundary is checked first, so a
    product repository is reported as a boundary violation rather than as a
    missing manifest.

    Nothing is written inside ``root``: no Claim, Probe, run or pin is created
    and ``RESEARCH.toml`` is not opened for writing. The only write is the seed
    append that :func:`register` performs.
    """
    root_path = Path(root)
    boundary = templates.david_boundary(root_path)
    if boundary:
        raise CatalogError(
            "CATALOG.DAVID_WORKSPACE",
            subject=root_path.name,
            hint=(
                f"{root_path.name} holds {boundary}/, which marks a david product"
                " workspace; a research repository is governed by julian and holds a"
                " Thesis instead (PRD §2.3) — the catalogue will not represent a"
                " product repository as a research one"
            ),
        )
    document = _manifest(root_path)
    identity = {
        "id": str(document.get("id") or ""),
        "slug": str(document.get("slug") or ""),
    }
    if not identity["id"] or not identity["slug"]:
        raise CatalogError(
            "CATALOG.NOT_A_REPO",
            subject=root_path.name,
            hint=(
                f"{root_path.name}/{MANIFEST_NAME} records no id or slug, so the"
                " repository has no identity to list; a julian manifest always"
                " carries both"
            ),
        )
    return register(root_path, identity, seed_path)


def scan(
    directory: str | os.PathLike[str],
    seed_path: str | os.PathLike[str] | None = None,
) -> "ScanReport":
    """Find julian repositories under ``directory`` and report them.

    A repository is a directory holding ``RESEARCH.toml``. The walk is bounded to
    :data:`MAX_SCAN_DEPTH` levels and skips :data:`SKIP_DIRECTORIES`, so an
    installed ``.venv`` or a ``.git`` object store cannot be mistaken for one.
    Nothing is written — the seed is read only to say which findings are already
    listed, and adoption stays an explicit :func:`adopt` call (PRD §11).
    """
    base = Path(directory)
    resolved_seed = (
        {Path(root).resolve() for root in seed(seed_path)} if seed_path is not None else set()
    )
    found: list[Found] = []
    problems: list[Diagnostic] = []
    for current, names, files in os.walk(base):
        here = Path(current)
        depth = len(here.relative_to(base).parts)
        names[:] = sorted(name for name in names if name not in SKIP_DIRECTORIES)
        if MANIFEST_NAME not in files:
            if depth >= MAX_SCAN_DEPTH:
                names[:] = []
            continue
        boundary = templates.david_boundary(here)
        if boundary:
            problems.append(
                Diagnostic(
                    "CATALOG.DAVID_WORKSPACE",
                    "error",
                    subject=here.name,
                    hint=(
                        f"{here.name} holds both {MANIFEST_NAME} and {boundary}/; a"
                        " research repository is never a david workspace (PRD §2.3),"
                        " so scanning reports it and adoption refuses it"
                    ),
                )
            )
        try:
            document = _manifest(here)
        except CatalogError as error:
            problems.append(error.diagnostic)
            document = {}
        found.append(
            Found(
                root=here.resolve(),
                id=str(document.get("id") or ""),
                slug=str(document.get("slug") or here.name),
                registered=here.resolve() in resolved_seed,
                adoptable=not boundary,
            )
        )
        names[:] = []  # a repository holds a Thesis, not nested studies
    found.sort(key=lambda item: (item.slug, item.id, item.root.as_posix()))
    problems.sort(key=Diagnostic.sort_key)
    return ScanReport(found=tuple(found), problems=tuple(problems))


# --- the catalogue value ---------------------------------------------------


@dataclass(frozen=True)
class ClaimRow:
    """One Claim as the catalogue presents it: identity, state and top tier."""

    id: str
    rev: int
    state: str
    tier: str

    @property
    def label(self) -> str:
        """``C1@rev2`` — the anchor form a Release and a Verdict cite."""
        return f"{self.id}@rev{self.rev}"

    def to_json(self) -> dict[str, Any]:
        return {"id": self.id, "rev": self.rev, "state": self.state, "tier": self.tier}


@dataclass(frozen=True)
class Row:
    """One repository in the catalogue (PRD §11).

    Every field is read from the repository; none is authored. ``registered``
    says whether the seed lists this root, which is the only thing the seed
    contributes.
    """

    id: str
    slug: str
    host: str
    thesis: str
    stage: str
    claims: tuple[ClaimRow, ...]
    pins: int
    pins_unverified: int
    pins_partial: int
    release: str
    release_state: str
    refuted: tuple[str, ...]
    handover: str
    tags: tuple[tuple[str, tuple[str, ...]], ...]
    registered: bool
    aliases: tuple[str, ...] = ()

    def to_json(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "slug": self.slug,
            "host": self.host,
            "thesis": self.thesis,
            "readme_stage": self.stage,
            "claims": [claim.to_json() for claim in self.claims],
            "pins": {
                "count": self.pins,
                "unverified": self.pins_unverified,
                "partial": self.pins_partial,
            },
            "release": {"id": self.release, "state": self.release_state},
            "probe_refutations": list(self.refuted),
            "handover": self.handover,
            "tags": {key: list(values) for key, values in self.tags},
            "registered": self.registered,
            "aliases": list(self.aliases),
        }


@dataclass(frozen=True)
class Found:
    """One repository :func:`scan` found."""

    root: Path
    id: str
    slug: str
    registered: bool
    adoptable: bool


@dataclass(frozen=True)
class ScanReport:
    """What a scan found, and what it refused to treat as a research repository."""

    found: tuple[Found, ...]
    problems: tuple[Diagnostic, ...] = ()


@dataclass(frozen=True)
class Catalogue:
    """The derived index: rows sorted by id then slug, plus what is wrong."""

    rows: tuple[Row, ...]
    diagnostics: tuple[Diagnostic, ...] = ()

    @property
    def has_errors(self) -> bool:
        """True when any diagnostic is an error (an id clash, an unreadable repo)."""
        return any(diagnostic.is_error for diagnostic in self.diagnostics)


# --- building --------------------------------------------------------------


def _text(value: Any) -> str:
    """``value`` as a stripped string, ``""`` for ``None``."""
    return "" if value is None else str(value).strip()


def _table(value: Any) -> Mapping[str, Any]:
    """``value`` when it behaves like a mapping, else ``{}``."""
    if isinstance(value, Mapping):
        return value
    return {}


def _entries(document: Mapping[str, Any], name: str) -> list[Mapping[str, Any]]:
    """The array-of-tables ``name`` as a list of mappings, in manifest order."""
    value = document.get(name)
    if not isinstance(value, list):
        return []
    return [entry for entry in value if isinstance(entry, Mapping)]


def _claim_key(value: Any) -> str:
    """``C1@rev2`` and ``C1`` both name claim ``C1``."""
    return _text(value).split("@", 1)[0]


def _top_tier(
    claim_id: str,
    verdicts: Sequence[Mapping[str, Any]],
    findings: Sequence[Mapping[str, Any]],
) -> str:
    """The strongest tier reached on one Claim, or ``""``.

    A Claim's top tier is the strongest tier among the Verdicts that adjudicate
    it and the Findings attested for it — the best evidence the Claim has
    reached, which is what a reader scanning the table needs. The Verdict tier
    is already capped at its weakest cited Finding by the validator, so this
    never claims more than the evidence model allows.
    """
    tiers = [
        _text(entry.get("tier"))
        for entry in verdicts
        if _claim_key(entry.get("claim")) == claim_id and _text(entry.get("state")) == "accepted"
    ]
    tiers += [
        _text(entry.get("tier"))
        for entry in findings
        if _claim_key(entry.get("claim")) == claim_id and _text(entry.get("state")) == "attested"
    ]
    known = [tier for tier in tiers if tier in TIER_RANK]
    if not known:
        return ""
    return max(known, key=lambda tier: TIER_RANK[tier])


def _latest_release(releases: Sequence[Mapping[str, Any]]) -> tuple[str, str]:
    """``(id, state)`` of the Release with the newest ``at``, else ``("", "")``.

    Ties break on the id so the answer never depends on manifest order.
    """
    best: tuple[str, str, str] | None = None
    for entry in releases:
        release_id = _text(entry.get("id"))
        if not release_id:
            continue
        candidate = (_text(entry.get("at")), release_id, _text(entry.get("state")))
        if best is None or candidate[:2] > best[:2]:
            best = candidate
    if best is None:
        return "", ""
    return best[1], best[2]


def _handover(root: Path, document: Mapping[str, Any]) -> str:
    """``stale``, ``current`` or ``none`` for the state document (PRD §6.3).

    The freshness rule is :func:`julian.readme.handover_freshness`, the same one
    ``check`` applies, so the catalogue cannot disagree with the validator about
    a repository it lists.
    """
    if not isinstance(document.get("handover"), Mapping):
        return "none"
    return "stale" if readme.handover_freshness(root, document, "") else "current"


def _tags(document: Mapping[str, Any]) -> tuple[tuple[str, tuple[str, ...]], ...]:
    """The ``[tags]`` table as sorted ``(key, values)`` pairs."""
    tags: list[tuple[str, tuple[str, ...]]] = []
    for key in sorted(_table(document.get("tags"))):
        value = _table(document.get("tags"))[key]
        if isinstance(value, list):
            values = tuple(_text(item) for item in value)
        else:
            values = (_text(value),) if _text(value) else ()
        tags.append((str(key), values))
    return tuple(tags)


def _row(
    root: Path,
    document: Mapping[str, Any],
    registered: bool,
    aliases: tuple[str, ...] = (),
) -> Row:
    """One catalogue row, read from ``document`` (a ``RESEARCH.toml`` mapping)."""
    claims = _entries(document, "claim")
    verdicts = _entries(document, "verdict")
    findings = _entries(document, "finding")
    pins = _entries(document, "data")
    release, release_state = _latest_release(_entries(document, "release"))
    thesis = _text(document.get("thesis"))
    claim_rows = tuple(
        ClaimRow(
            id=_text(entry.get("id")),
            rev=int(entry.get("rev") or 0),
            state=_text(entry.get("state")),
            tier=_top_tier(_text(entry.get("id")), verdicts, findings),
        )
        for entry in claims
        if _text(entry.get("id"))
    )
    return Row(
        id=_text(document.get("id")),
        slug=_text(document.get("slug")),
        host=_text(_table(document.get("host")).get("mode")),
        thesis=thesis,
        stage=readme.STAGE_BY_THESIS.get(thesis, ""),
        claims=claim_rows,
        pins=len(pins),
        pins_unverified=sum(1 for entry in pins if entry.get("verified") is not True),
        pins_partial=sum(1 for entry in pins if entry.get("complete") is False),
        release=release,
        release_state=release_state,
        refuted=tuple(
            sorted(
                _text(entry.get("id"))
                for entry in _entries(document, "probe")
                if _text(entry.get("state")) == "refuted" and _text(entry.get("id"))
            )
        ),
        handover=_handover(root, document),
        tags=_tags(document),
        registered=registered,
        aliases=aliases,
    )


def _clashes(rows: Iterable[Row]) -> list[Diagnostic]:
    """One ``CATALOG.ID_CLASH`` per id two or more rows claim (PRD §11).

    The subject is the id and the hint names every slug that claims it. Both
    rows stay in the catalogue: ids are minted locally, so the tool has no
    authority to pick a winner.
    """
    by_id: dict[str, list[str]] = {}
    for row in rows:
        if row.id:
            by_id.setdefault(row.id, []).append(row.slug)
    diagnostics: list[Diagnostic] = []
    for identifier in sorted(by_id):
        slugs = by_id[identifier]
        if len(slugs) < 2:
            continue
        named = ", ".join(repr(slug) for slug in slugs)
        diagnostics.append(
            Diagnostic(
                "CATALOG.ID_CLASH",
                "error",
                subject=identifier,
                hint=(
                    f"{identifier} is claimed by {named}; ids are minted locally, so"
                    " neither repository is authoritative — renumber one of them"
                    " before a cross-repository Dependency cites this id"
                ),
            )
        )
    return diagnostics


def _seed_aliases(seed_path: str | os.PathLike[str] | None) -> dict[Path, tuple[str, ...]]:
    """Each registered root's aliases, by resolved path.

    ``alias`` may be one string or an array; the seed is the only place a name
    that is no longer current can live, because a repository cannot record its
    own former names without rewriting the history the alias protects.
    """
    if seed_path is None:
        return {}
    aliases: dict[Path, tuple[str, ...]] = {}
    for root, entry in _seed_entries(seed_path).items():
        value = entry.get("alias") if isinstance(entry, Mapping) else None
        if isinstance(value, str):
            names = (value,) if value else ()
        elif isinstance(value, (list, tuple)):
            names = tuple(str(item) for item in value if str(item))
        else:
            names = ()
        aliases[Path(root).resolve()] = names
    return aliases


def resolve(catalogue: Catalogue, name: str) -> tuple[Row | None, bool]:
    """The row a citation names, and whether it resolved through an alias.

    Current identity wins over a recorded name, so an old citation can never
    outrank a live one; failing an exact match both are tried case-insensitively,
    because a citation written before a rename kept whatever case it was typed in.
    """
    lowered = name.lower()
    for row in catalogue.rows:
        if name in (row.id, row.slug):
            return row, False
    for row in catalogue.rows:
        if lowered in (row.id.lower(), row.slug.lower()):
            return row, False
    for row in catalogue.rows:
        if lowered in {alias.lower() for alias in row.aliases}:
            return row, True
    return None, False


def build(
    roots: Iterable[str | os.PathLike[str]],
    seed_path: str | os.PathLike[str] | None = None,
) -> Catalogue:
    """The catalogue over ``roots`` (PRD §11).

    One row per repository, read from its manifest; a root that is not a julian
    repository contributes a ``CATALOG.NOT_A_REPO`` diagnostic and no row. Rows
    sort by id then slug and diagnostics by :meth:`Diagnostic.sort_key`, so the
    value — and therefore either rendering — depends only on the repositories.
    ``seed_path`` decides nothing but each row's ``registered`` flag; it is read,
    never written.
    """
    aliases_by_root = _seed_aliases(seed_path)
    resolved_seed = set(aliases_by_root)
    rows: list[Row] = []
    diagnostics: list[Diagnostic] = []
    for root in roots:
        path = Path(root)
        try:
            document = _manifest(path)
        except CatalogError as error:
            diagnostics.append(error.diagnostic)
            continue
        rows.append(
            _row(
                path,
                document,
                path.resolve() in resolved_seed,
                aliases_by_root.get(path.resolve(), ()),
            )
        )
    rows.sort(key=lambda row: (row.id, row.slug))
    diagnostics.extend(_clashes(rows))
    diagnostics.sort(key=Diagnostic.sort_key)
    return Catalogue(rows=tuple(rows), diagnostics=tuple(diagnostics))


# --- renderings ------------------------------------------------------------


def render_json(catalogue: Catalogue) -> str:
    """The machine index as UTF-8 JSON text, byte-identical for equal values."""
    payload = {
        "schema": 1,
        "repositories": [row.to_json() for row in catalogue.rows],
        "diagnostics": [
            {
                "code": diagnostic.code,
                "severity": diagnostic.severity,
                "subject": diagnostic.subject,
                "hint": diagnostic.hint,
            }
            for diagnostic in catalogue.diagnostics
        ],
    }
    return json.dumps(payload, indent=2, sort_keys=True, ensure_ascii=False) + "\n"


def _cell(value: str) -> str:
    """A markdown table cell: pipes escaped, a dash when empty."""
    text = value.replace("|", "\\|")
    return text if text else "—"


def _claims_cell(row: Row) -> str:
    """``C1@rev2 frozen (proxy); C2@rev1 draft (—)``."""
    if not row.claims:
        return "—"
    parts = [
        f"{claim.label} {claim.state} ({claim.tier or '—'})" for claim in row.claims
    ]
    return "; ".join(parts)


def _pins_cell(row: Row) -> str:
    """``3 (1 unverified, 1 partial)``."""
    if not row.pins:
        return "0"
    details = []
    if row.pins_unverified:
        details.append(f"{row.pins_unverified} unverified")
    if row.pins_partial:
        details.append(f"{row.pins_partial} partial")
    return f"{row.pins} ({', '.join(details)})" if details else str(row.pins)


def _tags_cell(row: Row) -> str:
    """``asset=crypto-perp; method=market-microstructure``."""
    return "; ".join(f"{key}={'/'.join(values)}" for key, values in row.tags) or "—"


def render_markdown(catalogue: Catalogue) -> str:
    """The human table (PRD §11), byte-identical for equal values.

    Every column the PRD names is here: id, slug, host mode, Thesis state, README
    stage, Claims with their states and per-Claim top tier, pin counts with the
    unverified and partial counts, the latest Release, the refuted probes, the
    handover's freshness and the tags. Nothing that varies with time or with
    where the repository is checked out appears — no date, no absolute path.
    """
    lines = [
        "# Catalogue",
        "",
        f"{len(catalogue.rows)} repository(ies), derived from their manifests — "
        "delete the index and rebuild it, and this file is reproduced byte-for-byte.",
        "",
        "| ID | Slug | Host | Thesis | README stage | Claims and top tier | Pins | "
        "Latest release | Refuted probes | Handover | Tags |",
        "|---|---|---|---|---|---|---|---|---|---|---|",
    ]
    for row in catalogue.rows:
        release = f"{row.release} {row.release_state}".strip()
        lines.append(
            "| "
            + " | ".join(
                _cell(value)
                for value in (
                    row.id,
                    row.slug,
                    row.host,
                    row.thesis,
                    row.stage,
                    _claims_cell(row),
                    _pins_cell(row),
                    release,
                    ", ".join(row.refuted),
                    row.handover,
                    _tags_cell(row),
                )
            )
            + " |"
        )
    lines += ["", "## Diagnostics", ""]
    if not catalogue.diagnostics:
        lines.append("None.")
    for diagnostic in catalogue.diagnostics:
        subject = f" `{diagnostic.subject}`" if diagnostic.subject else ""
        lines.append(
            f"- **{diagnostic.code}**{subject} ({diagnostic.severity}) — {diagnostic.hint}"
        )
    return "\n".join(lines) + "\n"


def write(catalogue: Catalogue, out_dir: str | os.PathLike[str]) -> tuple[Path, Path]:
    """Write ``index.json`` and ``INDEX.md`` into ``out_dir``, atomically.

    Both files are derived: writing them twice from one value writes the same
    bytes, and deleting them and calling :func:`build` again reproduces them
    exactly (PRD §13 #13). Returns ``(index_json, index_markdown)``.
    """
    directory = Path(out_dir)
    directory.mkdir(parents=True, exist_ok=True)
    index = directory / "index.json"
    page = directory / "INDEX.md"
    _atomic_write(index, render_json(catalogue))
    _atomic_write(page, render_markdown(catalogue))
    return index, page
