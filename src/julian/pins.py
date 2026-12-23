"""Dataset pins: content-addressed records, lineage, gaps and verification.

A pin separates **what bytes exist** from **how they were produced** (PRD §6.6).
One ``[[data]]`` entry of ``RESEARCH.toml`` records one pin: a single file or a
collection of two or more members, its digest and size, completeness and
declared gaps, fidelity, format digests, parents and producer, and where a copy
lives. A derived pin names the pins it consumes as ``parents`` and the run that
produced it as ``producer``; invalidation cascades along that lineage.

The manifest is the only record. Every write goes through :mod:`julian.manifest`
(the sole ``tomlkit`` seam), so existing comments and key order survive a rewrite,
and a refused write leaves the file's bytes untouched. This module moves no
bytes: :func:`verify` may *read* a remote through a caller-supplied ``fetcher``
and ``lister``, records the two flags a match proves, and nothing here can write
to a remote.

Digest contracts belong to :mod:`julian.hashing` and are unchanged. A single-file
pin is the SHA-256 of the file's bytes; a collection pin is
:func:`julian.hashing.collection_digest` over its members' canonical manifest
lines, sorted by relative path. Member paths are recorded POSIX-relative to the
pin's **dataset root** — the study repository for the implicit ``self`` dataset,
a resolved dataset checkout otherwise — exactly the strings that function hashes,
so a pin verifies from wherever the repository is checked out. ``bytes`` is the
summed size of the members, and ``formats`` records the archive/working digest
pair only when both were supplied (PRD §6.6: a conversion cannot silently change
the data).

A member that is an unfetched git-lfs pointer is reported as
``PIN.LFS_POINTER`` before it is hashed: a ~130-byte file that begins with the
pointer spec's ``version`` line is a placeholder for bytes that were never
pulled, not a corrupt copy of the pinned data, and the remedy is ``git lfs
pull`` or ``julian data fetch``.

``formats`` is written as a nested table rather than the fixture's inline table:
only :mod:`julian.manifest` may import ``tomlkit``, and it exposes no inline-table
constructor. Every reader looks the value up by key, so the two spellings are the
same document.

Invalidation (PRD §6.4 rule 5) is append-only: an entry carries
``invalidated = true`` — an extra key the schema ignores — and every pin whose
ancestry reaches it is invalidated too. :func:`invalidated_pins` walks parents
depth-first with a visited set, so a diamond is reported once, a grandparent is
reached, and a loop terminates instead of recursing.

A name is recorded once: :func:`add` refuses a second record with
``PIN.EXISTS``. ``add(..., replace=True)`` re-records that pin against the
current bytes — the entry keeps its position and comments, every field is
re-derived, and ``verified``/``replicated`` reset because the fingerprint
changed; the replace reports ``PIN.REPLACED`` and, when the fingerprint
changed, one ``PIN.RUN_CITED`` per run citing the pin so those runs are
re-checked. A pin a published Release snapshotted is refused (``PIN.RELEASED``):
a Release is an immutable checkpoint (PRD §6.4 rule 7).

A study that reads from more than one dataset declares them as ``[[dataset]]``
tables (S16): an id, a repository identity, a role, a revision and a
visibility. A pin names one with ``dataset = "<id>"``; a pin that names none is
on the implicit ``self`` dataset, whose root is the study repository. This
module resolves a dataset to the machine-local root its bytes live at (S17 —
explicit root, adopted checkout, materialised cache, sibling, absent) and never
moves or fetches a byte while doing it.

Gaps are named in the manifest's ``gaps`` list. :func:`add` and
:func:`record_gaps` both take a gap file — a JSON list of gap records
``{start_ns, end_ns, channel}`` (with the optional ``kind`` and ``open_ended`` a
source day manifest carries) or of gap strings — and render each record to one
line ``<start>/<end> <channel> [<kind>] [open-ended]``, both instants UTC
ISO-8601 nanoseconds. ``complete`` is false whenever a gap is named and follows
the list when :func:`record_gaps` rewrites it. :func:`source_declared_gaps` reads
the pin's own members for JSON manifests that declare gaps or
``complete = false``, which is what ``julian check`` warns about when the pin
record says complete.

Diagnostic codes this module emits: ``PIN.NAME``, ``PIN.PATH``, ``PIN.EXISTS``,
``PIN.PARENT``, ``PIN.CYCLE``, ``PIN.FORMAT``, ``PIN.MISSING``, ``PIN.MISMATCH``,
``PIN.LFS_POINTER``, ``PIN.UNVERIFIABLE``, ``PIN.REMOTE_UNVERIFIABLE``,
``PIN.REMOTE_AUTH``, ``PIN.REMOTE_NOT_FOUND``, ``PIN.UNKNOWN``, ``PIN.GAP``,
``PIN.GAPS_FILE``, ``PIN.GAPS_RECORDED``, ``PIN.INCOMPLETE``, ``PIN.UNVERIFIED``,
``PIN.RELEASED``, ``PIN.REPLACED``,
``PIN.RUN_CITED``, ``PIN.INVALIDATED``, ``PIN.LOCAL_ABSENT``, ``DS.UNKNOWN``, ``DS.ROLE``,
``DS.IDENTITY``, ``DS.REMOTE_DERIVED``, ``DS.REVISION_UNRECORDED``,
``DS.MULTIPLE_ROOTS``, ``DS.DATA_ROOT``, ``DS.DECLARE`` and ``DS.ADOPT``.
Manifest problems keep
``MANIFEST.*`` and diagnostics from :mod:`julian.hashing` pass through.
"""

from __future__ import annotations

import hashlib
from pathlib import Path, PurePosixPath
from typing import Any, Iterable

from julian import hashing, manifest, runs
from julian.model import Diagnostic

__all__ = [
    "INVALIDATED_KEY",
    "MANIFEST_NAME",
    "DATASET",
    "SELF",
    "ABSENT",
    "RemoteReadError",
    "add",
    "adopt",
    "adoptions",
    "declare",
    "dataset_of",
    "dataset_members",
    "declaration_findings",
    "declaration_index",
    "declared",
    "data_home",
    "declaration_hint",
    "forget",
    "hf_url",
    "local_absence",
    "remote_for",
    "resolve",
    "resolve_pin",
    "source_declared_gaps",
    "verify",
    "gaps",
    "record_gaps",
    "invalidated",
    "invalidated_pins",
]

#: The one manifest a repository has (AGENTS.md: no sidecar of truth).
MANIFEST_NAME = "RESEARCH.toml"

#: The array of tables that holds pins (PRD §8).
DATA = "data"

#: The array of tables that holds runs (PRD §8).
RUN = "run"

#: The array of tables that holds releases (PRD §8).
RELEASE = "release"

#: The state a Release is in once published; the pins it snapshotted are frozen.
PUBLISHED = "published"

#: The extra key that marks a pin invalidated. Append-only: a later write may
#: add it, nothing in this module removes it.
INVALIDATED_KEY = "invalidated"

#: Seconds before a default remote read gives up; a timeout is a finding, not a hang.
REMOTE_TIMEOUT = 30.0

#: Retries after a transient remote read failure; 0 reads once and reports it.
REMOTE_RETRIES = 2

#: Seconds before the first retry of a transient remote read; each further retry doubles it.
REMOTE_BACKOFF = 0.25

#: What ``fidelity`` records when the caller states none: an honest placeholder,
#: because the schema requires a non-empty fidelity and silence would be a lie.
FIDELITY_UNRECORDED = ""  # empty means "not recorded"; doctor reports it

#: The first line of a git-lfs pointer file (LFS pointer spec v1). A small file
#: that begins with it is a pointer to bytes that were never fetched, not a
#: corrupt copy of the pinned data.
LFS_POINTER_PREFIX = b"version https://git-lfs.github.com/spec/v1"

#: Upper bound on a pointer file's size. A real object is never this small, and
#: a larger file is hashed normally even if it happens to start with the marker.
LFS_POINTER_LIMIT = 1024

#: The array of tables that declares the datasets a study reads from (S16).
DATASET = "dataset"

#: The study repository's own dataset, never written to the file (S16).
SELF = "self"

#: The roles a declared dataset may take (S16).
DATASET_ROLES = ("captured", "derived", "reference")

#: The visibility a declared dataset may take (S16).
DATASET_VISIBILITIES = ("public", "private")

#: The characters a dataset id is made of: S16's ``[a-z0-9_-]+``.
DATASET_ID_CHARS = frozenset("abcdefghijklmnopqrstuvwxyz0123456789_-")

#: The machine-local file that records adopted checkouts, under the data home.
ADOPTED_FILE = "adopted.toml"

#: The array of tables that file holds.
ADOPTED = "adopted"

#: Returned by :func:`resolve` when no root answers for a dataset (S17).
ABSENT = "absent"


# --- datasets: the declaration (S16) ---------------------------------------


def _text(value: Any) -> str:
    """Return ``value`` as a stripped string (``tomlkit`` items included)."""
    unwrap = getattr(value, "unwrap", None)
    if callable(unwrap):
        value = unwrap()
    if value is None:
        return ""
    if isinstance(value, str):
        return value.strip()
    return str(value).strip()


def declared(doc: Any) -> list[Any]:
    """The ``[[dataset]]`` entries of ``doc``, in manifest order."""
    entries = doc.get(DATASET, []) if hasattr(doc, "get") else []
    if isinstance(entries, (list, tuple)):
        return list(entries)
    return []


def declaration_index(doc: Any) -> dict[str, Any]:
    """``{id: entry}`` in manifest order; a later duplicate never shadows one."""
    index: dict[str, Any] = {}
    for entry in declared(doc):
        if not hasattr(entry, "get"):
            continue
        ident = _text(entry.get("id"))
        if ident and ident not in index:
            index[ident] = entry
    return index


def dataset_of(entry: Any) -> str:
    """The dataset a pin names; no ``dataset`` key is the implicit ``self``."""
    value = _text(entry.get("dataset"))
    return value or SELF


def _absolute(value: str) -> bool:
    """True when ``value`` names a path on this machine, not an identity."""
    return Path(value).is_absolute()


def declaration_findings(doc: Any) -> list[Diagnostic]:
    """The ``DS.*`` findings a dataset declaration and its pins produce (S16).

    Declaration-level: ``DS.ROLE`` for an unknown role, ``DS.IDENTITY`` for an
    empty or absolute ``repo``, ``DS.REVISION_UNRECORDED`` (warning) for a
    captured dataset with no revision. Pin-level: ``DS.UNKNOWN`` when a pin
    names an id no declaration carries, ``DS.REMOTE_DERIVED`` when a pin names
    both a dataset and a remote (the remote derives from identity and path).
    A duplicate id is ``DS.DUP_ID`` and comes from :mod:`julian.manifest`,
    which already owns duplicate detection (S16 composition).
    """
    diagnostics: list[Diagnostic] = []
    index = declaration_index(doc)
    for ident, entry in index.items():
        role = _text(entry.get("role"))
        repo = _text(entry.get("repo"))
        if role and role not in DATASET_ROLES:
            diagnostics.append(
                Diagnostic(
                    "DS.ROLE",
                    "error",
                    subject=ident,
                    hint=(
                        f"dataset {ident!r} records role {role!r}; a role is one of"
                        f" {', '.join(DATASET_ROLES)}"
                    ),
                )
            )
        if not repo or _absolute(repo):
            why = "is empty" if not repo else f"is the path {repo!r}"
            diagnostics.append(
                Diagnostic(
                    "DS.IDENTITY",
                    "error",
                    subject=ident,
                    hint=(
                        f"dataset {ident!r}: repo {why}; a dataset is identified by a"
                        " repository identity (hf:owner/name), never a path"
                    ),
                )
            )
        if role == "captured" and not _text(entry.get("revision")):
            diagnostics.append(
                Diagnostic(
                    "DS.REVISION_UNRECORDED",
                    "warn",
                    subject=ident,
                    hint=(
                        f"dataset {ident!r} is captured but records no revision;"
                        " record the commit the bytes were captured at"
                    ),
                )
            )
    for entry in _entries(doc):
        name = _text(entry.get("name"))
        ident = _text(entry.get("dataset"))
        if not ident or ident == SELF:
            continue
        if ident not in index:
            diagnostics.append(
                Diagnostic(
                    "DS.UNKNOWN",
                    "error",
                    subject=name or ident,
                    hint=(
                        f"pin {name!r} names dataset {ident!r}, which no [[dataset]]"
                        f" entry in {MANIFEST_NAME} declares"
                    ),
                )
            )
        if _text(entry.get("remote")):
            diagnostics.append(
                Diagnostic(
                    "DS.REMOTE_DERIVED",
                    "error",
                    subject=name or ident,
                    hint=(
                        f"pin {name!r} records both dataset {ident!r} and a remote;"
                        " a dataset pin's remote derives from the dataset's identity"
                        " and the pin's path, so recording both is refused"
                    ),
                )
            )
    return diagnostics


def declare(
    root: str | Path,
    dataset_id: str,
    *,
    repo: str,
    role: str,
    revision: str = "",
    visibility: str = "",
) -> list[Diagnostic]:
    """Record one ``[[dataset]]`` declaration in ``RESEARCH.toml`` (S16).

    The entry is written through :func:`julian.manifest.array_of_tables` and
    the atomic dump, and the candidate document is put through the shape and
    declaration validators ``check`` runs before anything is written: a
    declaration that would fail ``check`` is refused with the same code, and
    the manifest keeps its bytes. An empty ``revision`` is written as given and
    reported as ``DS.REVISION_UNRECORDED``.
    """
    base = Path(root).resolve()
    ident = (dataset_id or "").strip()
    if not ident:
        return [
            Diagnostic(
                "DS.DECLARE",
                "error",
                subject=str(dataset_id),
                hint="a dataset needs a non-empty id",
            )
        ]
    if ident == SELF:
        return [
            Diagnostic(
                "DS.DECLARE",
                "error",
                subject=ident,
                hint=(
                    f"{SELF!r} is the study repository's own implicit dataset and is"
                    " never written to the file (S16)"
                ),
            )
        ]
    if any(character not in DATASET_ID_CHARS for character in ident):
        return [
            Diagnostic(
                "DS.DECLARE",
                "error",
                subject=ident,
                hint=f"a dataset id is [a-z0-9_-]+ (S16); {ident!r} is not one",
            )
        ]

    doc, problems = _load(base)
    if doc is None:
        return problems

    entries = manifest.array_of_tables(doc, DATASET)
    position = len(entries)
    entries.append(
        {
            "id": ident,
            "repo": (repo or "").strip(),
            "role": (role or "").strip(),
            "revision": (revision or "").strip(),
            "visibility": (visibility or "").strip(),
        }
    )
    findings = [
        diagnostic
        for diagnostic in (*manifest.validate_shape(doc), *declaration_findings(doc))
        if diagnostic.subject in (ident, f"{DATASET}[{position}]")
    ]
    if any(diagnostic.is_error for diagnostic in findings):
        return findings
    manifest.dump(doc, _manifest_path(base))
    return findings


# --- datasets: the machine-local root (S17) --------------------------------


def _split_identity(repo: str) -> tuple[str, str]:
    """``(owner, name)`` of a repository identity; the scheme is dropped.

    ``hf:owner/name`` and ``github:owner/name`` both yield ``(owner, name)``;
    an identity with no slash yields ``("", name)``.
    """
    _, _, rest = repo.partition(":")
    if not rest:
        rest = repo
    parts = [part for part in rest.strip("/").split("/") if part]
    if len(parts) >= 2:
        return parts[-2], parts[-1]
    return "", (parts[0] if parts else "")


_HEX_DIGITS = frozenset("0123456789abcdef")


def _commit_label(revision: str) -> str:
    """Return ``revision`` when it is a commit-looking hex id, else ``""``.

    The materialised cache is keyed by the resolved commit, never by a branch
    or tag label (S17). A label cannot be resolved offline, so a label-keyed
    cache is not consulted at all rather than guessed at.
    """
    value = revision.strip().lower()
    if 7 <= len(value) <= 40 and all(character in _HEX_DIGITS for character in value):
        return value
    return ""


def data_home() -> Path:
    """``$JULIAN_DATA_HOME``, else ``$XDG_DATA_HOME/julian``, else ``~/.local/share/julian``."""
    import os

    configured = os.environ.get("JULIAN_DATA_HOME")
    if configured:
        return Path(configured).expanduser()
    xdg = os.environ.get("XDG_DATA_HOME")
    if xdg:
        return Path(xdg).expanduser() / "julian"
    return Path("~/.local/share/julian").expanduser()


def adoption_file(home: str | Path | None = None) -> Path:
    """The machine-local adoption file under the data home."""
    directory = data_home() if home is None else Path(home).expanduser()
    return directory / ADOPTED_FILE


def cache_root(repo: str, *, home: str | Path | None = None) -> Path:
    """The materialised cache of one identity: ``<home>/datasets/<owner>/<name>``.

    ``data fetch`` stages and lands under this root and :func:`resolve` looks
    there, so the cache layout has exactly one statement in the codebase (S19).
    """
    directory = data_home() if home is None else Path(home).expanduser()
    owner, name = _split_identity(repo)
    return Path(directory, "datasets", *[part for part in (owner, name) if part])


def consent_file(repo: str, commit: str, *, home: str | Path | None = None) -> Path:
    """``<home>/consent/<owner>/<name>@<commit>``: one standing grant per commit.

    Standing consent is per identity *and* per commit, so a new capture needs a
    new grant; ``data fetch`` creates the file exclusively and never rewrites an
    existing one (S19).
    """
    directory = data_home() if home is None else Path(home).expanduser()
    owner, name = _split_identity(repo)
    return Path(
        directory, "consent", *[part for part in (owner,) if part], f"{name}@{commit}"
    )


def adoptions(home: str | Path | None = None) -> dict[str, Path]:
    """``{repo identity: checkout path}`` recorded by ``data adopt``.

    The mapping lives outside the study repository, so which checkout a
    machine uses never reaches the manifest (S17 verification 3). A missing
    file is simply "nothing adopted".
    """
    document, problems = manifest.load(adoption_file(home))
    if document is None:
        return {}
    found: dict[str, Path] = {}
    entries = document.get(ADOPTED, [])
    if not isinstance(entries, (list, tuple)):
        return found
    for entry in entries:
        if not hasattr(entry, "get"):
            continue
        repo = _text(entry.get("repo"))
        location = _text(entry.get("path"))
        if repo and location:
            found[repo] = Path(location).expanduser()
    return found


def _write_adoptions(home: str | Path | None, mapping: dict[str, Path]) -> None:
    """Rewrite the adoption file deterministically through the tomlkit seam."""
    target = adoption_file(home)
    target.parent.mkdir(parents=True, exist_ok=True)
    document = manifest.create()
    entries = manifest.array_of_tables(document, ADOPTED)
    for repo in sorted(mapping):
        entries.append({"repo": repo, "path": mapping[repo].as_posix()})
    manifest.dump(document, target)


def declaration_hint(dataset_id: str) -> str:
    """The remedy a missing declaration or root names, shared by every verb."""
    return (
        f"declare it with a [[dataset]] entry (id = \"{dataset_id}\"), then record a"
        f" checkout with `julian data adopt {dataset_id} <path>` or fetch it with"
        f" `julian data fetch {dataset_id}`"
    )


def adopt(
    root: str | Path,
    dataset_id: str,
    path: str | Path,
    *,
    home: str | Path | None = None,
) -> list[Diagnostic]:
    """Record a machine-local checkout so ``dataset_id`` resolves without a fetch.

    Adoption is resolution, not materialisation: no byte is read or written
    outside the data home, and the study manifest is never touched (S17). The
    mapping is keyed by the dataset's repository identity, so two studies that
    both call a dataset ``raw`` do not collide.
    """
    base = Path(root).resolve()
    document, problems = _load(base)
    if document is None:
        return problems
    ident = (dataset_id or "").strip()
    entry = declaration_index(document).get(ident)
    if entry is None:
        return [
            Diagnostic(
                "DS.UNKNOWN",
                "error",
                subject=ident,
                hint=f"no [[dataset]] entry with id {ident!r} in {MANIFEST_NAME}; "
                + declaration_hint(ident),
            )
        ]
    target = Path(path).expanduser()
    if not target.is_dir():
        return [
            Diagnostic(
                "DS.ADOPT",
                "error",
                subject=ident,
                hint=(
                    f"{target} is not a directory; `julian data adopt` points at an"
                    " existing checkout, it does not create one"
                ),
            )
        ]
    resolved = target.resolve()
    findings = _adoption_findings(document, ident, resolved)
    if any(finding.is_error for finding in findings):
        return findings
    repo = _text(entry.get("repo"))
    mapping = adoptions(home)
    mapping[repo] = resolved
    _write_adoptions(home, mapping)
    return findings


def _adoption_findings(doc: Any, dataset_id: str, target: Path) -> list[Diagnostic]:
    """``DS.ADOPT`` findings for the pins' recorded paths under ``target`` (S17).

    A pin's path is relative to its dataset root, so a directory holding none of
    the members the dataset's pins record cannot satisfy them: the adoption is
    refused and the mapping keeps its previous value. A directory holding only
    some of them is recorded with a warning naming what is missing, because the
    members that are absent stay visible as ``PIN.MISSING`` afterwards.
    """
    members = dataset_members(doc, dataset_id)
    if not members:
        return []
    missing = [member for member in members if not (target / member).exists()]
    if not missing:
        return []
    if len(missing) == len(members):
        return [
            Diagnostic(
                "DS.ADOPT",
                "error",
                subject=dataset_id,
                hint=(
                    f"{target} holds none of the {len(members)} member(s) the pins of"
                    f" dataset {dataset_id!r} record (e.g. {members[0]!r}); a pin's"
                    " path is relative to the dataset root, so adopt the directory"
                    " those paths start from (a scaffolded dataset repository's root,"
                    " not a directory inside it)"
                ),
            )
        ]
    return [
        Diagnostic(
            "DS.ADOPT",
            "warn",
            subject=dataset_id,
            hint=(
                f"{target} holds {len(members) - len(missing)} of the {len(members)}"
                f" member(s) the pins of dataset {dataset_id!r} record; missing e.g."
                f" {missing[0]!r}, which `check` and `data status` report as"
                " PIN.MISSING"
            ),
        )
    ]


def forget(
    root: str | Path,
    dataset_id: str,
    *,
    home: str | Path | None = None,
) -> list[Diagnostic]:
    """Remove the machine-local mapping for ``dataset_id``; idempotent."""
    base = Path(root).resolve()
    document, problems = _load(base)
    if document is None:
        return problems
    ident = (dataset_id or "").strip()
    entry = declaration_index(document).get(ident)
    if entry is None:
        return [
            Diagnostic(
                "DS.UNKNOWN",
                "error",
                subject=ident,
                hint=f"no [[dataset]] entry with id {ident!r} in {MANIFEST_NAME}",
            )
        ]
    repo = _text(entry.get("repo"))
    mapping = adoptions(home)
    if repo not in mapping:
        return []
    del mapping[repo]
    _write_adoptions(home, mapping)
    return []


def dataset_members(doc: Any, dataset_id: str) -> list[str]:
    """The member paths the pins of one dataset record, in manifest order."""
    wanted = (dataset_id or SELF).strip() or SELF
    found: list[str] = []
    for entry in _entries(doc):
        if dataset_of(entry) != wanted:
            continue
        for member in _recorded(entry):
            if member not in found:
                found.append(member)
    return found


def _recorded(entry: Any) -> list[str]:
    """The member paths a pin records, without expanding a directory."""
    explicit = entry.get("paths")
    if explicit:
        return [str(path) for path in explicit]
    recorded = _text(entry.get("path"))
    return [recorded] if recorded else []


def _has_member(root: Path, members: list[str]) -> bool:
    """True when ``root`` holds at least one of ``members``."""
    return any((root / member).exists() for member in members)


def resolve(
    root: str | Path,
    dataset_id: str,
    *,
    doc: Any | None = None,
    data_root: str | Path | None = None,
    home: str | Path | None = None,
) -> tuple[Path | None, str, list[Diagnostic]]:
    """Answer where one dataset's bytes are on this machine: ``(root, kind, findings)``.

    Order, first match wins (S17): an explicit ``data_root`` (which never falls
    through — a wrong explicit root is a failure, not a hint), then an adopted
    checkout, then ``$JULIAN_DATA_HOME/datasets/<owner>/<name>/<commit>/`` for
    a revision that is a commit, then a sibling ``../<name>/`` beside the
    study, then absent. ``kind`` is ``self``, ``data-root``, ``adopted``,
    ``cache``, ``sibling`` or :data:`ABSENT`; a second root that also matches is
    ``DS.MULTIPLE_ROOTS`` and names the winner.

    The function reads the filesystem only: no socket, no credential, no byte
    written (S17).
    """
    base = Path(root).resolve()
    ident = (dataset_id or "").strip()
    if ident in ("", SELF):
        return base, SELF, []
    if doc is None:
        doc, problems = _load(base)
        if doc is None:
            return None, ABSENT, problems
    entry = declaration_index(doc).get(ident)
    if entry is None:
        return None, ABSENT, [
            Diagnostic(
                "DS.UNKNOWN",
                "error",
                subject=ident,
                hint=f"no [[dataset]] entry with id {ident!r} in {MANIFEST_NAME}; "
                + declaration_hint(ident),
            )
        ]

    if data_root is not None:
        explicit = Path(data_root).expanduser()
        if not explicit.is_dir():
            return None, "data-root", [
                Diagnostic(
                    "DS.DATA_ROOT",
                    "error",
                    subject=ident,
                    hint=(
                        f"--data-root {explicit} is not a directory; an explicit root"
                        " never falls through to another one (S17)"
                    ),
                )
            ]
        return explicit.resolve(), "data-root", []

    repo = _text(entry.get("repo"))
    revision = _text(entry.get("revision"))
    members = dataset_members(doc, ident)
    _, name = _split_identity(repo)
    directory = data_home() if home is None else Path(home).expanduser()

    candidates: list[tuple[str, Path]] = []
    adopted = adoptions(directory).get(repo)
    if adopted is not None:
        candidates.append(("adopted", adopted))
    commit = _commit_label(revision)
    if commit:
        candidates.append(("cache", cache_root(repo, home=directory) / commit))
    if name:
        candidates.append(("sibling", base.parent / name))

    matched: list[tuple[str, Path]] = []
    for kind, path in candidates:
        if not path.is_dir():
            continue
        if kind != "adopted" and members and not _has_member(path, members):
            continue
        matched.append((kind, path))
    if not matched:
        return None, ABSENT, []
    winner_kind, winner_path = matched[0]
    findings: list[Diagnostic] = []
    if len(matched) > 1:
        others = ", ".join(
            f"{kind} {path}" for kind, path in matched[1:]
        )
        findings.append(
            Diagnostic(
                "DS.MULTIPLE_ROOTS",
                "warn",
                subject=ident,
                hint=(
                    f"dataset {ident!r} resolves to {winner_kind} {winner_path}, but"
                    f" {others} also match; the first match wins and the root that won"
                    " is the one whose bytes are hashed (S17)"
                ),
            )
        )
    return winner_path, winner_kind, findings


def resolve_pin(
    root: str | Path,
    name: str,
    *,
    data_root: str | Path | None = None,
    home: str | Path | None = None,
) -> tuple[Path | None, str, list[Diagnostic]]:
    """Resolve the dataset root a recorded pin's bytes live at (S17).

    A pin that names no dataset is on ``self`` and resolves to the study root;
    any other id goes through :func:`resolve`.
    """
    base = Path(root).resolve()
    document, problems = _load(base)
    if document is None:
        return None, "", problems
    entry = _known(document, name)
    if entry is None:
        return None, "", [_unknown(name)]
    ident = dataset_of(entry)
    if ident == SELF:
        return base, SELF, []
    return resolve(base, ident, doc=document, data_root=data_root, home=home)


def local_absence(
    root: str | Path,
    doc: Any,
    names: Iterable[str] | None = None,
) -> list[Diagnostic]:
    """One ``PIN.LOCAL_ABSENT`` error per dataset a run's input pins need (S17).

    ``names`` is the set of pins an operation consumes (a run's ``pins``); with
    no names every pin is considered. ``self`` is never absent.
    """
    base = Path(root).resolve()
    index = _index(doc)
    wanted = [str(name) for name in names] if names is not None else list(index)
    diagnostics: list[Diagnostic] = []
    seen: set[str] = set()
    for name in wanted:
        entry = index.get(name)
        if entry is None:
            continue
        ident = dataset_of(entry)
        if ident == SELF or ident in seen:
            continue
        seen.add(ident)
        root_, _, findings = resolve(base, ident, doc=doc)
        if root_ is None:
            declared_ident = any(
                finding.code == "DS.UNKNOWN" for finding in findings
            )
            diagnostics.append(
                Diagnostic(
                    "PIN.LOCAL_ABSENT",
                    "error",
                    subject=ident,
                    hint=(
                        f"dataset {ident!r} has no local checkout; fetch it with"
                        f" `julian data fetch {ident}` or point julian at an existing"
                        f" one with `julian data adopt {ident} <path>`"
                        + (
                            "; the manifest declares no such dataset"
                            if declared_ident
                            else ""
                        )
                    ),
                )
            )
    return diagnostics


# --- manifest access -------------------------------------------------------


def _manifest_path(root: Path) -> Path:
    return root / MANIFEST_NAME


def _load(root: Path) -> tuple[Any | None, list[Diagnostic]]:
    """Load the manifest through the seam; diagnostics rather than exceptions."""
    return manifest.load(_manifest_path(root))


def _entries(doc: Any) -> list[Any]:
    """The ``[[data]]`` entries of ``doc``, as a list (empty when absent)."""
    entries = doc.get(DATA, [])
    if isinstance(entries, (list, tuple)):
        return list(entries)
    return []


def _index(doc: Any) -> dict[str, Any]:
    """``{name: entry}`` in manifest order; a later duplicate never shadows one."""
    index: dict[str, Any] = {}
    for entry in _entries(doc):
        name = entry.get("name") if hasattr(entry, "get") else None
        if isinstance(name, str) and name and name not in index:
            index[name] = entry
    return index


def _parents(entry: Any) -> list[str]:
    """The pin names ``entry`` records as its parents."""
    value = entry.get("parents") or []
    if isinstance(value, str):
        return [value] if value else []
    return [str(item) for item in value]


def _flagged(entry: Any) -> bool:
    """True when ``entry`` itself carries the invalidation marker."""
    return bool(entry.get(INVALIDATED_KEY))


def _known(doc: Any, name: str) -> Any | None:
    return _index(doc).get(name)


def _unknown(name: str) -> Diagnostic:
    return Diagnostic(
        "PIN.UNKNOWN",
        "error",
        subject=name,
        hint=f"no [[data]] entry named {name!r} in {MANIFEST_NAME}",
    )


# --- member paths ----------------------------------------------------------


def _relative(root: Path, given: str) -> tuple[str, Diagnostic | None]:
    """Return ``given`` as a POSIX path relative to ``root``.

    An absolute path inside the repository is accepted and made relative; one
    outside it is ``PIN.PATH``. Everything else (``..``, an empty string) is left
    for :mod:`julian.hashing` to reject with the same code, so there is one
    statement of what a legal member path is.
    """
    path = Path(given)
    if path.is_absolute():
        try:
            path = path.relative_to(root)
        except ValueError:
            return "", Diagnostic(
                "PIN.PATH",
                "error",
                subject=given,
                hint="a pin member must live inside the dataset root",
            )
    return path.as_posix(), None


def _members(root: Path, entry: Any) -> list[str]:
    """The member paths a recorded pin points at, relative to ``root``.

    ``root`` is the pin's dataset root (the repository root for the implicit
    ``self`` dataset). A collection added by this module records its members
    explicitly in ``paths``. The conformance fixture instead records one
    directory in ``path``, so a collection without ``paths`` is read as every
    non-hidden file under that directory — the same member list
    :func:`julian.hashing.collection_digest` is given by the hashing tests.

    A hidden path component (``.cache``, ``.git``, ``.hidden``) is skipped at
    any depth, not only a hidden file name, so a fetch's ``.cache/`` metadata
    can never enter a digest.
    """
    explicit = entry.get("paths")
    if explicit:
        return [str(path) for path in explicit]
    recorded = str(entry.get("path") or "")
    if not recorded:
        return []
    if not bool(entry.get("collection")):
        return [recorded]
    base = root / recorded
    if not base.is_dir():
        return [recorded]
    found: list[str] = []
    for path in base.rglob("*"):
        if not path.is_file():
            continue
        relative = path.relative_to(root)
        if any(part.startswith(".") for part in relative.parts):
            continue
        found.append(relative.as_posix())
    return sorted(found)


def _digest(root: Path, members: list[str], collection: bool) -> tuple[str, list[Diagnostic]]:
    """The pin digest: a collection's manifest, or one file's bytes."""
    if collection:
        return hashing.collection_digest(root, members)
    return hashing.sha256_file(root / members[0])


def _total_bytes(root: Path, members: list[str]) -> tuple[int, list[Diagnostic]]:
    """Sum the member sizes at ``root`` (the pin's dataset root).

    A member that cannot be stat'd is a diagnostic.
    """
    total = 0
    problems: list[Diagnostic] = []
    for member in members:
        try:
            total += (root / member).stat().st_size
        except OSError as exc:
            problems.append(
                Diagnostic(
                    "PIN.MISSING",
                    "error",
                    subject=member,
                    hint=f"collection member is not readable: {exc}",
                )
            )
    return total, problems


# --- lineage ---------------------------------------------------------------


def _cycle_through(index: dict[str, Any], start: str, target: str) -> list[str] | None:
    """Depth-first from ``start``; return the path when it reaches ``target``.

    A parent that already appears on the current path is a loop, and a loop is
    returned as the path that closes it. ``visited`` is per traversal, so a
    diamond (one ancestor reached by two routes) is walked once and terminates.
    """
    visited: set[str] = set()
    stack: list[tuple[str, list[str]]] = [(start, [start])]
    while stack:
        node, path = stack.pop()
        if node == target:
            return path
        if node in visited:
            continue
        visited.add(node)
        entry = index.get(node)
        if entry is None:
            continue
        for parent in reversed(_parents(entry)):
            if parent in path:
                return path + [parent]
            stack.append((parent, path + [parent]))
    return None


def _check_lineage(
    index: dict[str, Any], name: str, parents: list[str]
) -> list[Diagnostic]:
    """Refuse a missing parent (``PIN.PARENT``) or a cycle (``PIN.CYCLE``).

    A pin may only name pins that already exist, so a lineage is a DAG by
    construction; the walk still checks for cycles because a manifest can be
    edited by another writer, and appending to a loop would make it permanent.
    """
    problems: list[Diagnostic] = []
    for parent in parents:
        if parent == name:
            problems.append(
                Diagnostic(
                    "PIN.CYCLE",
                    "error",
                    subject=name,
                    hint=f"pin {name!r} cannot be its own parent",
                )
            )
        elif parent not in index:
            problems.append(
                Diagnostic(
                    "PIN.PARENT",
                    "error",
                    subject=parent,
                    hint=(
                        f"parent pin {parent!r} is not recorded in {MANIFEST_NAME}; "
                        "add the captured pin before the pin derived from it"
                    ),
                )
            )
    if problems:
        return problems

    for parent in parents:
        cycle = _cycle_through(index, parent, target=name)
        if cycle is None:
            continue
        problems.append(
            Diagnostic(
                "PIN.CYCLE",
                "error",
                subject=name,
                hint=(
                    "adding this pin would close a lineage cycle: "
                    + " -> ".join([*cycle, name])
                ),
            )
        )
    return problems


# --- replace: the pins and runs that name this one -------------------------


def _tables(doc: Any, kind: str) -> list[Any]:
    """The mapping entries of ``doc[kind]``, in manifest order."""
    entries = doc.get(kind, []) if hasattr(doc, "get") else []
    if not isinstance(entries, (list, tuple)):
        return []
    return [entry for entry in entries if hasattr(entry, "get")]


def _names(value: Any) -> list[str]:
    """The non-empty names in a TOML string or array of strings."""
    if value is None:
        return []
    if isinstance(value, str):
        return [value.strip()] if value.strip() else []
    return [_text(item) for item in value if _text(item)]


def _run_pins(base: Path, doc: Any) -> dict[str, list[str]]:
    """``{run id: pins consumed}``; a run manifest outranks the ``[[run]]`` index."""
    records: dict[str, list[str]] = {}
    for entry in _tables(doc, RUN):
        run_id = _text(entry.get("id"))
        if run_id:
            records[run_id] = _names(entry.get("pins"))
    documents, _ = runs.index(base)
    for run_id, document in documents.items():
        records[run_id] = _names(document.get("pins"))
    return records


def _run_ids(value: Any) -> list[str]:
    """The run ids a Release's ``manifests`` names: table keys or a plain list."""
    if hasattr(value, "keys"):
        return [_text(key) for key in value if _text(key)]
    return _names(value)


def _published_release_citing(
    doc: Any, run_pins: dict[str, list[str]], name: str
) -> str:
    """The id of a published Release whose snapshotted runs cite ``name``, or ``""``."""
    for release in _tables(doc, RELEASE):
        if _text(release.get("state")) != PUBLISHED:
            continue
        for run_id in _run_ids(release.get("manifests")):
            if name in run_pins.get(run_id, []):
                return _text(release.get("id"))
    return ""


def _byte_count(entry: Any) -> int | None:
    try:
        return int(entry.get("bytes"))
    except (TypeError, ValueError):
        return None


def _rewrite_entry(entry: Any, values: dict[str, Any]) -> None:
    """Overwrite a recorded pin's fields in place, keeping its position and comments."""
    for key in list(entry.keys()):
        if key not in values:
            del entry[key]
    for key, value in values.items():
        entry[key] = value


def _replace_diagnostics(
    name: str,
    entry: dict[str, Any],
    previous: tuple[str, int | None],
    run_pins: dict[str, list[str]],
) -> list[Diagnostic]:
    """The warnings a replace reports: the new record, and the runs that cite it."""
    digest = str(entry["sha256"])
    changed = digest != previous[0] or entry["bytes"] != previous[1]
    was = f"(was {previous[0] or 'none'})" if changed else "(unchanged)"
    diagnostics = [
        Diagnostic(
            "PIN.REPLACED",
            "warn",
            subject=name,
            hint=(
                f"pin {name!r} re-recorded against the current bytes: sha256 {digest}"
                f" {was}, {entry['bytes']} bytes; the record is unverified until"
                f" `julian pin verify {name}` passes"
            ),
        )
    ]
    if not changed:
        return diagnostics
    citing = sorted(
        run_id for run_id, pins_read in run_pins.items() if name in pins_read
    )
    for run_id in citing:
        diagnostics.append(
            Diagnostic(
                "PIN.RUN_CITED",
                "warn",
                subject=run_id,
                hint=(
                    f"run {run_id} cites pin {name!r}, whose fingerprint changed from"
                    f" {previous[0] or 'none'} to {digest}; re-check the run before it"
                    " gates a promotion (PRD §6.4 rule 1)"
                ),
            )
        )
    return diagnostics


# --- gap files --------------------------------------------------------------


def _iso_ns(instant_ns: int) -> str:
    """``instant_ns`` as a UTC ISO-8601 instant with nanosecond precision."""
    import datetime

    seconds, nanos = divmod(instant_ns, 1_000_000_000)
    moment = datetime.datetime.fromtimestamp(seconds, tz=datetime.timezone.utc)
    return f"{moment:%Y-%m-%dT%H:%M:%S}.{nanos:09d}Z"


def _gap_problem(record: Any) -> str:
    """Why ``record`` is not a usable gap record, or ``""`` when it is one."""
    if isinstance(record, str):
        return "" if record.strip() else "a gap string is empty"
    if not isinstance(record, dict):
        return "a gap record must be an object or a string"
    for key in ("start_ns", "end_ns"):
        value = record.get(key)
        if not isinstance(value, int) or isinstance(value, bool):
            return f"{key} must be an integer"
        if value < 0:
            return f"{key} must not be negative"
    if record["end_ns"] < record["start_ns"]:
        return "end_ns is before start_ns"
    channel = record.get("channel")
    if not isinstance(channel, str) or not channel.strip():
        return "channel must be a non-empty string"
    kind = record.get("kind")
    if kind is not None and not isinstance(kind, str):
        return "kind must be a string"
    open_ended = record.get("open_ended")
    if open_ended is not None and not isinstance(open_ended, bool):
        return "open_ended must be a boolean"
    return ""


def _gap_line(record: dict[str, Any]) -> str:
    """One gap record as the manifest names it: ``<start>/<end> <channel> [<kind>] [open-ended]``."""
    parts = [f"{_iso_ns(record['start_ns'])}/{_iso_ns(record['end_ns'])}", record["channel"].strip()]
    kind = str(record.get("kind") or "").strip()
    if kind:
        parts.append(kind)
    if record.get("open_ended"):
        parts.append("open-ended")
    return " ".join(parts)


def _gaps_from_file(path: str | Path) -> tuple[list[str], list[Diagnostic]]:
    """Render the gap records in ``path``; a malformed file is ``PIN.GAPS_FILE``.

    The file is a JSON list. Each entry is a gap record — an object with
    integer ``start_ns`` and ``end_ns`` (``end_ns`` not before ``start_ns``), a
    non-empty ``channel``, and the optional string ``kind`` and boolean
    ``open_ended`` a source day manifest carries — or a gap string, taken
    verbatim. Any other entry, an unreadable file or a non-list is one error
    naming the file and the offending entry; nothing is rendered for it.
    """
    import json

    target = Path(path)
    shown = str(target)
    try:
        payload = json.loads(target.read_text(encoding="utf-8"))
    except OSError as exc:
        return [], [
            Diagnostic(
                "PIN.GAPS_FILE",
                "error",
                subject=shown,
                hint=f"gaps file cannot be read: {exc}",
            )
        ]
    except ValueError as exc:
        return [], [
            Diagnostic(
                "PIN.GAPS_FILE",
                "error",
                subject=shown,
                hint=f"gaps file is not JSON: {exc}",
            )
        ]
    if not isinstance(payload, list):
        return [], [
            Diagnostic(
                "PIN.GAPS_FILE",
                "error",
                subject=shown,
                hint="a gaps file must hold a JSON list of gap records",
            )
        ]
    lines: list[str] = []
    for position, record in enumerate(payload):
        problem = _gap_problem(record)
        if problem:
            return [], [
                Diagnostic(
                    "PIN.GAPS_FILE",
                    "error",
                    subject=shown,
                    hint=f"record {position}: {problem}",
                )
            ]
        lines.append(record.strip() if isinstance(record, str) else _gap_line(record))
    return lines, []


# --- add -------------------------------------------------------------------


def add(
    root: str | Path,
    name: str,
    paths: Iterable[str] = (),
    *,
    fidelity: str = "",
    parents: Iterable[str] = (),
    producer: str = "",
    remote: str = "",
    format_archive: str = "",
    format_working: str = "",
    gaps: Iterable[str] = (),
    gaps_file: str | Path = "",
    complete: bool | None = None,
    replicated: bool = False,
    verified: bool = False,
    dataset: str = "",
    data_root: str | Path | None = None,
    replace: bool = False,
) -> list[Diagnostic]:
    """Record one pin in ``RESEARCH.toml``; return diagnostics, never raise.

    ``paths`` are the pin's members, relative to the pin's **dataset root**
    (S16): the study repository for the implicit ``self`` dataset, a resolved
    dataset checkout otherwise. One path is a single-file pin, two or more make
    a collection whose digest is :func:`julian.hashing.collection_digest` over
    the sorted members and whose ``bytes`` is their summed size.
    ``format_archive`` and ``format_working`` are the two format members: both
    are hashed and recorded as ``formats``, or neither is (``PIN.FORMAT`` for
    one alone, so a supplied digest cannot be silently dropped).

    ``dataset`` names a declared ``[[dataset]]`` id; empty (or ``self``) means
    the implicit self dataset. A pin on a declared dataset records no ``remote``
    — the remote derives from the dataset's identity and the pin's path, so
    ``DS.REMOTE_DERIVED`` refuses the pair. An undeclared id is ``DS.UNKNOWN``
    and an id with no local checkout is ``PIN.LOCAL_ABSENT``; ``data_root``
    overrides resolution for this call and never falls through (S17).

    ``parents`` must name pins already in this manifest; a missing parent is
    ``PIN.PARENT`` and a cycle is ``PIN.CYCLE``. ``producer`` names the run that
    produced a derived pin and stays empty for a captured one. ``complete``
    defaults to "no declared gaps"; ``complete=False`` records a pin known to be
    partial without naming why. ``gaps`` are named gaps as the manifest spells
    them; ``gaps_file`` is a gap file whose rendered records join them (see
    :func:`_gaps_from_file`), and a malformed one is ``PIN.GAPS_FILE``. ``fidelity``
    defaults to :data:`FIDELITY_UNRECORDED` because the schema requires the field.

    ``replace=True`` re-records an existing pin in place: the entry keeps its
    position and comments, its fields are the ones this call derives,
    ``verified`` and ``replicated`` reset because the fingerprint is re-derived,
    and an ``invalidated`` marker is kept because invalidation is append-only.
    A pin a published Release snapshotted is refused (``PIN.RELEASED``), and a
    replace naming no recorded pin is ``PIN.UNKNOWN``. On success the returned
    diagnostics are warnings: ``PIN.REPLACED``, and one ``PIN.RUN_CITED`` per
    run citing the pin when its fingerprint changed.

    Nothing is written when any diagnostic is returned: the checks all run before
    the append, and :func:`julian.manifest.dump` is atomic, so a refusal leaves
    the manifest byte-identical. This function writes the manifest only — it
    never copies, fetches or uploads the pinned bytes.
    """
    base = Path(root).resolve()
    clean_name = (name or "").strip()
    if not clean_name:
        return [
            Diagnostic(
                "PIN.NAME",
                "error",
                subject=str(name),
                hint="a pin needs a non-empty name",
            )
        ]

    ident = (dataset or "").strip()
    if ident and ident != SELF and remote:
        return [
            Diagnostic(
                "DS.REMOTE_DERIVED",
                "error",
                subject=clean_name,
                hint=(
                    f"pin {clean_name!r} cannot record both --dataset {ident!r} and"
                    " --remote; a dataset pin's remote derives from the dataset's"
                    " identity and the pin's path"
                ),
            )
        ]

    doc, problems = _load(base)
    if doc is None:
        return problems

    if ident and ident != SELF:
        root_, _, findings = resolve(base, ident, doc=doc, data_root=data_root)
        member_root = root_
        if member_root is None:
            errors = [finding for finding in findings if finding.is_error]
            if errors:
                return errors
            return [
                Diagnostic(
                    "PIN.LOCAL_ABSENT",
                    "error",
                    subject=ident,
                    hint=(
                        f"dataset {ident!r} has no local checkout, so pin"
                        f" {clean_name!r} cannot be hashed; fetch it with"
                        f" `julian data fetch {ident}` or record an existing one with"
                        f" `julian data adopt {ident} <path>`"
                    ),
                )
            ]
    else:
        member_root = base

    given_paths = [str(given) for given in paths]
    if not given_paths and ident and ident != SELF:
        # A dataset's layout is one directory per pin (S20: data/<pin-name>/),
        # so a dataset pin may be added without repeating its own path (S16).
        given_paths = [f"data/{clean_name}"]

    members: list[str] = []
    for given in given_paths:
        relative, problem = _relative(member_root, str(given))
        if problem is not None:
            return [problem]
        target = member_root / relative
        if target.is_dir():
            # A dataset pin's member is usually a directory (S16's example,
            # S20's layout): pin every non-hidden file under it, exactly the
            # member list `_members` reads back.
            under = [
                item.relative_to(member_root).as_posix()
                for item in sorted(target.rglob("*"))
                if item.is_file()
                and not any(part.startswith(".") for part in item.relative_to(member_root).parts)
            ]
            if not under:
                return [
                    Diagnostic(
                        "PIN.PATH",
                        "error",
                        subject=clean_name,
                        hint=f"{relative} holds no files to pin",
                    )
                ]
            members.extend(under)
        else:
            members.append(relative)
    members = sorted(set(members))
    if not members:
        return [
            Diagnostic(
                "PIN.PATH",
                "error",
                subject=clean_name,
                hint="a pin is one file or a collection of two or more paths",
            )
        ]
    collection = len(members) > 1

    if bool(format_archive) != bool(format_working):
        return [
            Diagnostic(
                "PIN.FORMAT",
                "error",
                subject=clean_name,
                hint=(
                    "record an archive/working digest pair: pass both format "
                    "members, or neither"
                ),
            )
        ]
    formats: dict[str, str] = {}
    for label, given in (("archive", format_archive), ("working", format_working)):
        if not given:
            continue
        relative, problem = _relative(member_root, given)
        if problem is not None:
            return [problem]
        digest, problems = hashing.sha256_file(member_root / relative)
        if problems:
            return problems
        formats[label] = digest

    declared_gaps = [str(gap) for gap in gaps]
    if gaps_file:
        file_gaps, problems = _gaps_from_file(gaps_file)
        if problems:
            return problems
        declared_gaps.extend(file_gaps)
    parent_names = [str(parent) for parent in parents]

    index = _index(doc)
    existing = index.get(clean_name)
    if existing is not None and not replace:
        return [
            Diagnostic(
                "PIN.EXISTS",
                "error",
                subject=clean_name,
                hint=(
                    f"a pin named {clean_name!r} is already recorded; pass --replace"
                    " to re-record it against the current bytes"
                ),
            )
        ]
    if existing is None and replace:
        return [
            Diagnostic(
                "PIN.UNKNOWN",
                "error",
                subject=clean_name,
                hint=(
                    f"no pin named {clean_name!r} is recorded, so there is nothing to"
                    " replace; drop --replace to record it as a new pin"
                ),
            )
        ]
    run_pins = _run_pins(base, doc) if existing is not None else {}
    if existing is not None:
        released = _published_release_citing(doc, run_pins, clean_name)
        if released:
            return [
                Diagnostic(
                    "PIN.RELEASED",
                    "error",
                    subject=clean_name,
                    hint=(
                        f"pin {clean_name!r} is snapshotted by published release"
                        f" {released!r}; a Release is an immutable checkpoint, so the"
                        " pin record it froze cannot be replaced"
                    ),
                )
            ]
    lineage = _check_lineage(index, clean_name, parent_names)
    if lineage:
        return lineage

    digest, problems = _digest(member_root, members, collection)
    if problems:
        return [_named(clean_name, problem) for problem in problems]
    total, problems = _total_bytes(member_root, members)
    if problems:
        return [_named(clean_name, problem) for problem in problems]

    entry: dict[str, Any] = {
        "name": clean_name,
        "collection": collection,
        "sha256": digest,
        "bytes": total,
        "complete": (not declared_gaps) if complete is None else bool(complete),
        "gaps": declared_gaps,
        "fidelity": fidelity or FIDELITY_UNRECORDED,
        "formats": formats,
        "parents": parent_names,
        "producer": producer,
        "replicated": bool(replicated),
        "verified": bool(verified),
        "remote": remote,
    }
    if ident and ident != SELF:
        entry["dataset"] = ident
    if collection:
        entry["paths"] = members
    else:
        entry["path"] = members[0]
    if existing is not None and _flagged(existing):
        entry[INVALIDATED_KEY] = True

    previous: tuple[str, int | None] | None = None
    if existing is not None:
        previous = (_text(existing.get("sha256")), _byte_count(existing))
        _rewrite_entry(existing, entry)
    else:
        manifest.array_of_tables(doc, DATA).append(entry)
    manifest.dump(doc, _manifest_path(base))
    if previous is None:
        return []
    return _replace_diagnostics(clean_name, entry, previous, run_pins)


# --- verify ----------------------------------------------------------------


def _named(name: str, diagnostic: Diagnostic, member: str = "") -> Diagnostic:
    """Re-attribute a diagnostic to the pin, keeping the member path in the hint."""
    where = f"{member}: " if member else ""
    return Diagnostic(
        diagnostic.code,
        diagnostic.severity,
        subject=name,
        hint=f"pin {name}: {where}{diagnostic.hint}",
    )


def _pointer_members(
    root: Path, members: list[str], recorded_bytes: int | None
) -> list[str]:
    """Members that are unfetched git-lfs pointers rather than pinned bytes.

    A pointer is small (below :data:`LFS_POINTER_LIMIT`) and begins with
    :data:`LFS_POINTER_PREFIX`. ``recorded_bytes`` is the size the manifest
    records for the member when it records one (a single-file pin); a file
    whose size already matches the record is never called a pointer, so a
    genuinely small pinned file is hashed and reported normally. For a
    collection member no per-member size is recorded, so ``None`` is passed.
    """
    found: list[str] = []
    for member in members:
        target = root / member
        try:
            size = target.stat().st_size
        except OSError:
            continue
        if size >= LFS_POINTER_LIMIT or size == recorded_bytes:
            continue
        try:
            head = target.read_bytes()
        except OSError:
            continue
        if head.startswith(LFS_POINTER_PREFIX):
            found.append(member)
    return found


def _lfs_pointer(name: str, member: str) -> Diagnostic:
    """Report a member that is an unfetched pointer, never a digest mismatch."""
    return Diagnostic(
        "PIN.LFS_POINTER",
        "error",
        subject=name,
        hint=(
            f"pin {name}: member {member} is an unfetched git-lfs pointer, not the"
            " pinned bytes; run `git lfs pull` or `julian data fetch`"
        ),
    )


def _verify_local(root: Path, name: str, entry: Any) -> list[Diagnostic]:
    """Re-derive the pin's own digest and size at ``root`` (its dataset root)."""
    members = _members(root, entry)
    if not members:
        return [
            Diagnostic(
                "PIN.MISSING",
                "error",
                subject=name,
                hint=f"pin {name!r} records no local path, so there is nothing to re-hash",
            )
        ]

    collection = bool(entry.get("collection"))
    try:
        recorded_bytes = int(entry.get("bytes"))
    except (TypeError, ValueError):
        recorded_bytes = None

    # An unfetched pointer is not corrupt bytes: name it before hashing, when
    # its size differs from what the record expects, so the diagnosis carries
    # the remedy instead of a false PIN.MISMATCH.
    pointers = _pointer_members(root, members, None if collection else recorded_bytes)
    if pointers:
        return [_lfs_pointer(name, member) for member in pointers]

    if collection:
        digest, problems = hashing.collection_digest(root, members)
    else:
        digest, problems = hashing.sha256_file(root / members[0])
    if problems:
        return [_named(name, problem) for problem in problems]

    recorded = str(entry.get("sha256") or "")
    diagnostics: list[Diagnostic] = []
    mismatched_digest = False
    if not recorded:
        diagnostics.append(
            Diagnostic(
                "PIN.UNVERIFIABLE",
                "error",
                subject=name,
                hint=f"pin {name!r} records no sha256 to compare against",
            )
        )
    elif digest != recorded:
        mismatched_digest = True
        where = (
            f"member {members[0]}"
            if len(members) == 1
            else f"collection ({', '.join(members)})"
        )
        diagnostics.append(
            Diagnostic(
                "PIN.MISMATCH",
                "error",
                subject=name,
                hint=(
                    f"pin {name}: {where} at {root}: expected sha256 {recorded},"
                    f" found {digest}"
                ),
            )
        )

    if mismatched_digest:
        # The digest already named the pin, the member and the root; a byte
        # count on top of it repeats the same fact.
        return diagnostics

    total, problems = _total_bytes(root, members)
    if problems:
        diagnostics.extend(_named(name, problem) for problem in problems)
    elif recorded_bytes is not None and recorded_bytes != total:
        diagnostics.append(
            Diagnostic(
                "PIN.MISMATCH",
                "error",
                subject=name,
                hint=(
                    f"pin {name}: members at {root}: recorded bytes"
                    f" {recorded_bytes}, found {total}"
                ),
            )
        )
    return diagnostics


# --- verify: the remote (injected seams, one network entry point) ----------

#: Environment variables a HuggingFace token is read from, in order (S18).
TOKEN_ENV = ("HF_TOKEN", "HUGGING_FACE_HUB_TOKEN")

#: The host that owns an ``hf:`` repository; the token travels nowhere else.
HF_HOST = "huggingface.co"

#: Where a repository file is served at a revision (S18's one mapping).
HF_DATASETS = "https://huggingface.co/datasets"

#: The tree endpoint a collection's member listing comes from (S18).
HF_API = "https://huggingface.co/api/datasets"


class RemoteReadError(Exception):
    """A remote read failed: the diagnostic code it means, plus a safe hint.

    The default fetcher and lister raise this instead of leaking an HTTP or
    socket exception, so a 401, a 403 and a 404 stay three distinct findings
    (S18). ``hint`` never carries a credential: the token travels as a header,
    and a URL quoted in a message is redacted of userinfo and query string.
    ``transient`` marks a failure a later attempt may clear: a transport error,
    or an HTTP 408, 429 or 5xx (S18).
    """

    def __init__(self, code: str, hint: str, *, transient: bool = False) -> None:
        super().__init__(hint)
        self.code = code
        self.hint = hint
        self.transient = transient


def _host_of(url: str) -> str:
    """The lowercase host of ``url``, or ``""`` when it cannot be parsed."""
    import urllib.parse

    try:
        return (urllib.parse.urlsplit(url).hostname or "").lower()
    except ValueError:
        return ""


def _redact_url(url: str) -> str:
    """``url`` without userinfo, query or fragment: safe to put in a hint."""
    import urllib.parse

    try:
        parts = urllib.parse.urlsplit(url)
    except ValueError:
        return "<unreadable url>"
    netloc = parts.hostname or ""
    try:
        if parts.port:
            netloc = f"{netloc}:{parts.port}"
    except ValueError:
        netloc = parts.hostname or ""
    shown = urllib.parse.urlunsplit((parts.scheme or "https", netloc, parts.path, "", ""))
    return shown or "<unreadable url>"


def _hub_token() -> str:
    """The HuggingFace token from the environment, else the downloader's store.

    The environment wins (``HF_TOKEN``, then ``HUGGING_FACE_HUB_TOKEN``); the
    fallback is the same file ``huggingface-cli login`` writes, so a machine
    already logged in needs no second configuration. A missing token is ``""``,
    never an error: the read itself reports what it needs (S18).
    """
    import os

    for name in TOKEN_ENV:
        value = os.environ.get(name, "").strip()
        if value:
            return value
    candidates: list[Path] = []
    configured = os.environ.get("HF_TOKEN_PATH")
    if configured:
        candidates.append(Path(configured).expanduser())
    home = os.environ.get("HF_HOME")
    base = Path(home).expanduser() if home else Path("~/.cache/huggingface").expanduser()
    candidates.append(base / "token")
    for path in candidates:
        try:
            value = path.read_text(encoding="utf-8").strip()
        except OSError:
            continue
        if value:
            return value
    return ""


def _hf_identity(remote: str) -> tuple[str, str, str] | None:
    """``(owner, name, path)`` of an ``hf:`` remote, or ``None`` for anything else."""
    text = (remote or "").strip()
    if not text.lower().startswith("hf:"):
        return None
    parts = [part for part in text[3:].strip("/").split("/") if part]
    if len(parts) < 2:
        return None
    return parts[0], parts[1], "/".join(parts[2:])


def _remote_path(subpath: str, member: str) -> str:
    """The repository path of ``member`` when the remote names ``subpath``.

    The recorded remote names the pin's directory (the fixture's
    ``hf:o/r/data/tape_raw/``) or the repository root (a dataset pin derives the
    directory itself). A member that already sits under it is used unchanged —
    that is the string the collection digest hashes. A member elsewhere is
    joined by its file name, the only mapping a directory remote can state.
    """
    base = subpath.strip("/")
    relpath = member.strip("/")
    if not base or relpath == base or relpath.startswith(base + "/"):
        return relpath
    return f"{base}/{relpath.rsplit('/', 1)[-1]}"


def hf_url(remote: str, revision: str, member: str) -> str:
    """``hf:owner/name/<path>`` at ``revision`` -> the datasets resolve URL (S18).

    Returns ``""`` when ``remote`` is not an ``hf:`` identity or ``revision`` is
    empty, because a URL with no revision would silently read a moving branch.
    """
    identity = _hf_identity(remote)
    if identity is None or not (revision or "").strip():
        return ""
    import urllib.parse

    owner, name, subpath = identity
    path = _remote_path(subpath, member)
    return (
        f"{HF_DATASETS}/{owner}/{name}/resolve/"
        f"{urllib.parse.quote(revision.strip(), safe='')}/"
        f"{urllib.parse.quote(path, safe='/')}"
    )


def _http_failure(code: int, url: str, *, token: str) -> RemoteReadError:
    """Turn an HTTP status into the S18 finding it means (distinct messages)."""
    shown = _redact_url(url)
    if code == 401 and not token:
        return RemoteReadError(
            "PIN.REMOTE_AUTH",
            f"{shown}: the dataset needs a token and none was found (HTTP 401);"
            " set HF_TOKEN, or run `huggingface-cli login`",
        )
    if code == 401:
        return RemoteReadError(
            "PIN.REMOTE_AUTH",
            f"{shown}: the token was refused (HTTP 401); it may be expired, or may"
            " lack access to this repository",
        )
    if code == 403:
        return RemoteReadError(
            "PIN.REMOTE_AUTH",
            f"{shown}: access refused (HTTP 403); the token was accepted but this"
            " repository is not readable with it",
        )
    if code == 404:
        return RemoteReadError(
            "PIN.REMOTE_NOT_FOUND",
            f"{shown}: no such path in the repository at the recorded revision"
            " (HTTP 404)",
        )
    return RemoteReadError(
        "PIN.REMOTE_UNVERIFIABLE",
        f"{shown}: the remote answered HTTP {code}",
        transient=code in (408, 429) or code >= 500,
    )


_REDIRECT_HANDLER: Any = None


def _redirect_handler() -> Any:
    """The redirect handler that drops the token on a cross-host hop (S18).

    Built lazily so importing this module pulls in no network stack, and kept in
    one instance so every read shares the same policy.
    """
    global _REDIRECT_HANDLER
    if _REDIRECT_HANDLER is None:
        import urllib.request

        class _NoCrossHostToken(urllib.request.HTTPRedirectHandler):
            def redirect_request(self, req, fp, code, msg, headers, newurl):
                follow = super().redirect_request(req, fp, code, msg, headers, newurl)
                if follow is not None and _host_of(follow.full_url) != _host_of(
                    req.full_url
                ):
                    for key in [
                        name for name in follow.headers if name.lower() == "authorization"
                    ]:
                        del follow.headers[key]
                    follow.unredirected_hdrs.pop("Authorization", None)
                return follow

        _REDIRECT_HANDLER = _NoCrossHostToken()
    return _REDIRECT_HANDLER


def _http_open(url: str, token: str, timeout: float):
    """Open ``url`` for reading: the module's one network entry point (S18).

    A token is attached only for the host that owns the repository, and a
    redirect to another host drops it, so a credential never follows a redirect
    off ``huggingface.co``. Every HTTP status becomes a :class:`RemoteReadError`
    with the code it means; a transport failure is ``PIN.REMOTE_UNVERIFIABLE``.
    """
    import urllib.error
    import urllib.request

    request = urllib.request.Request(url)
    if token and _host_of(url) == HF_HOST:
        request.add_header("Authorization", f"Bearer {token}")
    opener = urllib.request.build_opener(_redirect_handler())
    try:
        return opener.open(request, timeout=timeout)
    except urllib.error.HTTPError as exc:
        raise _http_failure(exc.code, url, token=token) from None
    except (urllib.error.URLError, OSError) as exc:
        detail = getattr(exc, "reason", exc)
        raise RemoteReadError(
            "PIN.REMOTE_UNVERIFIABLE",
            f"{_redact_url(url)}: could not be read: {detail}",
            transient=True,
        ) from None


def _digest_response(response: Any) -> bytes | str:
    """Hash a response body; return bytes when it is small enough to inspect.

    A body of at most :data:`LFS_POINTER_LIMIT` bytes is returned as bytes so
    the caller can recognise a served git-lfs pointer; a larger one is streamed
    to its digest and never held in memory.
    """
    digest = hashlib.sha256()
    head = b""
    total = 0
    block: bytes = response.read(hashing.CHUNK_SIZE)
    while block:
        if total < LFS_POINTER_LIMIT:
            head += block[: LFS_POINTER_LIMIT - total]
        total += len(block)
        digest.update(block)
        block = response.read(hashing.CHUNK_SIZE)
    if total <= LFS_POINTER_LIMIT:
        return head
    return digest.hexdigest()


def _fetch_digest(fetch: Any, url: str) -> tuple[str, bool]:
    """One read through ``fetch``: ``(digest, served_a_pointer)``."""
    result = fetch(url)
    if isinstance(result, (bytes, bytearray, memoryview)):
        payload = bytes(result)
        if len(payload) < LFS_POINTER_LIMIT and payload.startswith(LFS_POINTER_PREFIX):
            return "", True
        return hashing.sha256_bytes(payload), False
    return _remote_digest(result), False


def _pin_directory(entry: Any) -> str:
    """The repository directory a pin's members live under, POSIX-relative."""
    recorded = str(entry.get("path") or "").strip("/")
    if recorded and bool(entry.get("collection")):
        return recorded
    if recorded:
        return str(PurePosixPath(recorded).parent) if "/" in recorded else ""
    members = [str(path).strip("/") for path in (entry.get("paths") or [])]
    if not members:
        return ""
    if len(members) == 1:
        member = members[0]
        return str(PurePosixPath(member).parent) if "/" in member else ""
    common: list[str] = []
    for parts in zip(*(member.split("/") for member in members)):
        if all(part == parts[0] for part in parts):
            common.append(parts[0])
        else:
            break
    return "/".join(common)


def remote_for(entry: Any, doc: Any) -> tuple[str, str]:
    """``(remote, recorded revision)`` a pin's bytes can be read at (S16/S18).

    A recorded ``remote`` is used as it stands (a pin written before the dataset
    contract). A pin on a declared dataset records none: its remote derives from
    the dataset's identity and the pin's directory, and its revision is the
    dataset's — there is no pin-level revision (S16).
    """
    recorded = _text(entry.get("remote"))
    if recorded:
        return recorded, ""
    ident = dataset_of(entry)
    if ident == SELF:
        return "", ""
    declaration = declaration_index(doc).get(ident)
    if declaration is None:
        return "", ""
    repo = _text(declaration.get("repo"))
    if not repo:
        return "", ""
    directory = _pin_directory(entry)
    remote = repo.rstrip("/") + (f"/{directory}" if directory else "")
    return remote, _text(declaration.get("revision"))


def _head_revision(root: Path) -> str:
    """The commit the study runs at: the implicit ``self`` dataset's revision."""
    from julian import gitops

    try:
        return gitops.head_rev(root)
    except Exception:  # git missing or unrunnable: unrecorded, never a crash
        return ""


def _listing_digest(listing: Any) -> str:
    """The collection digest a remote member listing proves (S18).

    ``listing`` is ``[(relpath, size, sha256)]``. Each triple becomes exactly the
    canonical line :func:`julian.hashing.collection_digest` hashes locally, so a
    remote and a local copy are compared by one format, not two.
    """
    lines: list[str] = []
    for item in listing:
        try:
            relpath, size, digest = item
        except (TypeError, ValueError):
            raise RemoteReadError(
                "PIN.REMOTE_UNVERIFIABLE",
                "the remote listing is not (relpath, size, sha256) triples",
            ) from None
        lines.append(hashing.collection_line(str(relpath), int(size), str(digest)))
    return hashing.collection_digest_from_lines(lines)


def _member_mismatches(root: Path, members: list[str], listing: Any) -> list[str]:
    """Members whose digest or size the remote listing contradicts (R13.3)."""
    remote: dict[str, tuple[int, str]] = {}
    for item in listing:
        try:
            relpath, size, digest = item
        except (TypeError, ValueError):
            continue
        remote[str(relpath)] = (int(size), str(digest))
    differing: list[str] = []
    for member in members:
        try:
            local_size = (root / member).stat().st_size
        except OSError:
            differing.append(member)
            continue
        digest, problems = hashing.sha256_file(root / member)
        if problems:
            differing.append(member)
            continue
        listed = remote.get(member)
        if listed is None or listed[0] != local_size or listed[1] != digest:
            differing.append(member)
    return differing


def _record_remote_match(doc: Any, path: Path, entry: Any) -> None:
    """Write ``replicated`` and ``verified`` on a proven match, atomically (S18).

    Idempotent by construction: a pin that already records both flags is not
    rewritten, so a second run leaves the manifest byte-identical.
    """
    if bool(entry.get("replicated")) and bool(entry.get("verified")):
        return
    entry["replicated"] = True
    entry["verified"] = True
    manifest.dump(doc, path)


def _urllib_lister(
    remote: str, revision: str, timeout: float = REMOTE_TIMEOUT
) -> list[tuple[str, int, str]]:
    """The member listing of an ``hf:`` remote at ``revision`` (S18).

    Uses the repository's tree endpoint at the same revision. An LFS object's
    recorded digest is its sha256; a file the API carries only a git blob id
    for is streamed and hashed, because a blob id is not the digest the
    collection format records.
    """
    identity = _hf_identity(remote)
    if identity is None:
        raise RemoteReadError(
            "PIN.REMOTE_UNVERIFIABLE",
            f"{_redact_url(remote)}: not an hf:owner/name remote, so it has no tree",
        )
    import json
    import urllib.parse

    owner, name, subpath = identity
    url = f"{HF_API}/{owner}/{name}/tree/{urllib.parse.quote(revision.strip(), safe='')}"
    if subpath:
        url += "/" + urllib.parse.quote(subpath, safe="/")
    url += "?recursive=true"
    token = _hub_token()
    with _http_open(url, token, timeout) as response:
        body = response.read()
    try:
        document = json.loads(body.decode("utf-8"))
    except (UnicodeDecodeError, ValueError):
        raise RemoteReadError(
            "PIN.REMOTE_UNVERIFIABLE",
            f"{_redact_url(url)}: the tree endpoint did not return a JSON listing",
        ) from None
    if not isinstance(document, list):
        raise RemoteReadError(
            "PIN.REMOTE_UNVERIFIABLE",
            f"{_redact_url(url)}: the tree endpoint did not return a listing",
        )
    listing: list[tuple[str, int, str]] = []
    for item in document:
        if not isinstance(item, dict) or item.get("type") != "file":
            continue
        path = str(item.get("path") or "").strip("/")
        if not path:
            continue
        size = item.get("size")
        lfs = item.get("lfs") if isinstance(item.get("lfs"), dict) else {}
        digest = str(lfs.get("oid") or "").lower()
        if len(digest) == 64 and all(char in "0123456789abcdef" for char in digest):
            listing.append((path, int(size or lfs.get("size") or 0), digest))
            continue
        file_url = hf_url(remote, revision, path)
        payload = _urllib_fetcher(file_url, timeout)
        if isinstance(payload, bytes):
            if len(payload) < LFS_POINTER_LIMIT and payload.startswith(
                LFS_POINTER_PREFIX
            ):
                raise RemoteReadError(
                    "PIN.LFS_POINTER",
                    f"{_redact_url(file_url)}: the repository serves a git-lfs"
                    f" pointer for {path}, not the pinned bytes; run `git lfs pull`"
                    " in the dataset checkout",
                )
            listing.append((path, len(payload), hashing.sha256_bytes(payload)))
        else:
            listing.append((path, int(size or 0), payload))
    return listing


def _remote_digest(result: Any) -> str:
    """Turn what a ``fetcher`` returned into a hex digest.

    A fetcher may hand back the bytes, an open stream, or the digest it computed
    while streaming — the default implementation does the last, so a large remote
    never lands in memory. Anything else is a caller bug and raises; the caller
    turns that into a diagnostic rather than a traceback.
    """
    if isinstance(result, (bytes, bytearray, memoryview)):
        return hashing.sha256_bytes(bytes(result))
    if isinstance(result, str):
        text = result.strip()
        if len(text) == 64 and all(char in "0123456789abcdef" for char in text):
            return text
        return hashing.sha256_bytes(text.encode("utf-8"))
    reader = getattr(result, "read", None)
    if callable(reader):
        digest = hashlib.sha256()
        for block in iter(lambda: reader(hashing.CHUNK_SIZE), b""):
            digest.update(block)
        return digest.hexdigest()
    raise TypeError(
        f"fetcher returned {type(result).__name__}: expected bytes, a digest or "
        "a readable stream"
    )


def _urllib_fetcher(url: str, timeout: float = REMOTE_TIMEOUT) -> bytes | str:
    """GET ``url`` once and hash it while streaming; no write.

    Imported inside the call so importing this module costs nothing and pulls in
    no network stack. The body is hashed as it streams (a large file never lands
    in memory); a body small enough to be a git-lfs pointer is returned as bytes
    so the caller can name it. The token, when there is one, travels as a header
    and only to the host that owns the repository — never in the URL, never on
    an argument list, never in a message. A failed read raises
    :class:`RemoteReadError`; julian has no code path that writes to a remote.
    """
    token = _hub_token() if _host_of(url) == HF_HOST else ""
    with _http_open(url, token, timeout) as response:
        return _digest_response(response)


def _is_transient_failure(exc: BaseException) -> bool:
    """Whether a failed remote read may succeed on a later attempt (S18).

    A transport error (timeout, refused or reset connection, no route to host)
    and a 5xx/408/429 status are transient; an auth refusal, an absent path, a
    malformed listing or an unusable seam result are definitive.
    """
    if isinstance(exc, RemoteReadError):
        return exc.transient
    if isinstance(exc, OSError):
        return True
    import http.client

    return isinstance(exc, http.client.HTTPException)


def _sleep_seconds(seconds: float) -> None:
    """Wait between remote read attempts; tests patch this to stay instant."""
    import time

    time.sleep(seconds)


def _attempts_note(attempt: int) -> str:
    """The hint suffix that says a failed read was retried (empty on one attempt)."""
    return "" if attempt <= 1 else f" (after {attempt} attempts)"


def _verify_remote(
    study: Path,
    local_root: Path,
    name: str,
    entry: Any,
    remote: str,
    revision: str,
    recorded: str,
    fetcher: Any | None,
    lister: Any | None,
    retries: int = REMOTE_RETRIES,
    sleep: Any | None = None,
) -> list[Diagnostic]:
    """Read the remote and compare it to the manifest (S18).

    A single-file pin is one read through ``fetcher``; a collection is one
    listing through ``lister``. ``remote`` is :func:`remote_for`'s, and
    ``revision`` is the caller's override or what :func:`remote_for` derived,
    falling back to the study HEAD for a pin on ``self``: the remote is read at
    the recorded revision, and a remote with no readable revision is
    ``PIN.REMOTE_UNVERIFIABLE`` — never a read of whatever the default branch
    happens to hold.

    A transient failure (:func:`_is_transient_failure`) is retried up to
    ``retries`` times with doubling backoff from :data:`REMOTE_BACKOFF`; a
    definitive failure is reported on the first attempt and never retried. When
    retries are exhausted the hint names the number of attempts.
    """
    if not recorded:
        return [
            Diagnostic(
                "PIN.UNVERIFIABLE",
                "error",
                subject=name,
                hint=f"pin {name}: no sha256 recorded, so a remote cannot be checked",
            )
        ]
    collection = bool(entry.get("collection"))
    members = _members(local_root, entry)
    identity = _hf_identity(remote)
    if identity is None:
        if collection:
            return [
                Diagnostic(
                    "PIN.REMOTE_UNVERIFIABLE",
                    "error",
                    subject=name,
                    hint=(
                        f"pin {name}: a collection cannot be proved from one URL,"
                        f" and remote {_redact_url(remote)} is not an hf:"
                        " dataset identity whose members could be listed"
                    ),
                )
            ]
        if not members:
            return [_missing_remote_members(name)]
    else:
        if not revision:
            revision = _head_revision(study)
        if not revision:
            return [
                Diagnostic(
                    "PIN.REMOTE_UNVERIFIABLE",
                    "error",
                    subject=name,
                    hint=(
                        f"pin {name}: remote {_redact_url(remote)} records no"
                        " revision to read; pass --revision <sha> to `julian pin"
                        " verify`, or declare the dataset with a [[dataset]]"
                        " revision, or run this inside a study checkout that has a"
                        " commit (S16)"
                    ),
                )
            ]
        if not collection and not members:
            return [_missing_remote_members(name)]

    def read_once() -> tuple[str, bool, Any]:
        if identity is None:
            digest, pointer = _fetch_digest(fetcher or _urllib_fetcher, remote)
            return digest, pointer, []
        if collection:
            listing = (lister or _urllib_lister)(remote, revision)
            return _listing_digest(listing), False, listing
        url = hf_url(remote, revision, members[0])
        digest, pointer = _fetch_digest(fetcher or _urllib_fetcher, url)
        return digest, pointer, []

    attempts = max(0, int(retries)) + 1
    wait = sleep or _sleep_seconds
    for attempt in range(1, attempts + 1):
        try:
            digest, pointer, listing = read_once()
        except Exception as exc:  # a failed read is a finding, never a traceback
            if _is_transient_failure(exc) and attempt < attempts:
                wait(REMOTE_BACKOFF * 2 ** (attempt - 1))
                continue
            if isinstance(exc, RemoteReadError):
                code, detail = exc.code, exc.hint
            else:
                code = "PIN.REMOTE_UNVERIFIABLE"
                detail = f"remote {_redact_url(remote)} could not be read: {exc}"
            return [
                Diagnostic(
                    code,
                    "error",
                    subject=name,
                    hint=f"pin {name}: {detail}{_attempts_note(attempt)}",
                )
            ]
        else:
            break
    if pointer:
        return [_lfs_pointer(name, members[0] if members else remote)]
    if digest != recorded:
        if collection:
            differing = _member_mismatches(local_root, members, listing)
            if differing:
                hint = (
                    f"pin {name}: remote members at {_redact_url(remote)} differ from"
                    " the record: " + ", ".join(differing[:3])
                )
                if len(differing) > 3:
                    hint += f" (and {len(differing) - 3} more)"
            else:
                hint = (
                    f"pin {name}: collection at {_redact_url(remote)} expected sha256"
                    f" {recorded}, found {digest}"
                )
        else:
            hint = (
                f"pin {name}: remote member {members[0]} expected sha256 {recorded},"
                f" found {digest}"
            )
        return [Diagnostic("PIN.MISMATCH", "error", subject=name, hint=hint)]
    return []


def _missing_remote_members(name: str) -> Diagnostic:
    """A pin with a remote but no member path has nothing to read (S18)."""
    return Diagnostic(
        "PIN.MISSING",
        "error",
        subject=name,
        hint=f"pin {name!r} records no local path, so no remote member can be addressed",
    )


def verify(
    root: str | Path,
    name: str,
    fetcher: Any | None = None,
    *,
    lister: Any | None = None,
    remote: bool | None = None,
    dataset_root: str | Path | None = None,
    revision: str = "",
    retries: int = REMOTE_RETRIES,
    sleep: Any | None = None,
) -> list[Diagnostic]:
    """Re-derive a pin's digests and compare them to the manifest.

    The manifest is always read at ``root``. The bytes are hashed at
    ``dataset_root`` — the pin's dataset root. It defaults to ``root``, which is
    exactly the implicit ``self`` dataset, so every pin that names no dataset
    verifies against the study repository; a declared dataset's resolved root
    is passed here instead.

    Local verification recomputes every digest it can: the file's bytes for a
    single-file pin, :func:`julian.hashing.collection_digest` for a collection,
    and the summed size — a mismatch is ``PIN.MISMATCH`` naming the pin and both
    digests, an absent member is ``PIN.MISSING``, and an unfetched git-lfs
    pointer is ``PIN.LFS_POINTER`` with its remedy, never a false mismatch.

    When remote verification is on, the remote is read at the pin's recorded
    revision (S18):

    * a single-file pin with one read through ``fetcher`` — a callable taking
      the URL and returning the bytes, a readable stream, or the hex digest it
      computed while streaming;
    * a collection pin through ``lister(remote, revision) -> [(relpath, size,
      sha256)]``, whose lines are hashed by
      :func:`julian.hashing.collection_digest_from_lines`, the same format the
      local digest uses.

    Both defaults (:func:`_urllib_fetcher`, :func:`_urllib_lister`) speak to
    huggingface.co and nothing else. A failed read is a diagnostic, never an
    exception: ``PIN.REMOTE_AUTH`` for a missing or refused token,
    ``PIN.REMOTE_NOT_FOUND`` for a path absent at that revision,
    ``PIN.REMOTE_UNVERIFIABLE`` for anything else, and ``PIN.LFS_POINTER`` for a
    served pointer instead of a false mismatch.

    A transient failure — a transport error or an HTTP 408, 429 or 5xx — is
    retried up to ``retries`` times (:data:`REMOTE_RETRIES` by default) with
    doubling backoff from :data:`REMOTE_BACKOFF`; ``sleep`` replaces the wait
    (a callable taking seconds), so tests need not sleep. A definitive failure
    is reported on the first attempt, and a read that still fails after the
    retries names the number of attempts in its hint.

    ``remote`` is tri-state: ``None`` (the default) verifies the remote only when
    a seam was injected, ``True`` always checks a recorded or derived remote
    (falling back to the defaults) and ``False`` verifies local bytes only.
    ``revision`` names the revision an ``hf:`` remote is read at for this call
    and is never recorded (S16: the dataset's revision is the pin's revision);
    empty reads at the pin's dataset revision, else the study HEAD for a pin on
    ``self``. **A match writes** ``replicated = true`` and ``verified = true``
    through the atomic manifest dump; a mismatch, a failed read, or absent local
    bytes write nothing, and a second match does not rewrite the file. This
    module still has no code path that writes to a remote.
    """
    base = Path(root).resolve()
    doc, problems = _load(base)
    if doc is None:
        return problems
    entry = _known(doc, name)
    if entry is None:
        return [_unknown(name)]

    local_root = base if dataset_root is None else Path(dataset_root).resolve()
    diagnostics = _verify_local(local_root, name, entry)
    injected = fetcher is not None or lister is not None
    check_remote = injected if remote is None else bool(remote)
    if check_remote:
        remote_id, declared_revision = remote_for(entry, doc)
        read_revision = (revision or "").strip() or declared_revision
        if remote_id:
            diagnostics.extend(
                _verify_remote(
                    base,
                    local_root,
                    name,
                    entry,
                    remote_id,
                    read_revision,
                    str(entry.get("sha256") or ""),
                    fetcher,
                    lister,
                    retries,
                    sleep,
                )
            )
            if not any(diagnostic.is_error for diagnostic in diagnostics):
                # Both the local bytes and the remote copy agreed: the flags a
                # match proves, written once (S18).
                _record_remote_match(doc, _manifest_path(base), entry)
    return diagnostics


# --- gaps ------------------------------------------------------------------


def source_declared_gaps(dataset_root: str | Path, entry: Any) -> list[tuple[str, int]]:
    """Members whose own JSON manifest declares gaps or ``complete = false``.

    Returns ``(member, gap count)`` for each member that is a ``.json`` file
    holding an object with a non-empty ``gaps`` list or ``complete = false`` —
    the day-manifest shape a capture ships beside its bytes. A member whose JSON
    declares neither, or that does not parse as an object, is not a source
    manifest and is skipped.
    """
    import json

    base = Path(dataset_root)
    declared: list[tuple[str, int]] = []
    for member in _members(base, entry):
        if not member.endswith(".json"):
            continue
        try:
            document = json.loads((base / member).read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        if not isinstance(document, dict):
            continue
        gaps_list = document.get("gaps")
        count = len(gaps_list) if isinstance(gaps_list, list) else 0
        if count or document.get("complete") is False:
            declared.append((member, count))
    return declared


def record_gaps(root: str | Path, name: str, gaps_file: str | Path) -> list[Diagnostic]:
    """Record the gaps a gap file names on a pin already recorded; never raises.

    The fingerprint, ``verified`` and ``replicated`` are left alone: the bytes
    did not change, only what the record says about them. ``gaps`` becomes the
    rendered file (see :func:`_gaps_from_file`) and ``complete`` follows it —
    false with any gap named, true when the file names none.

    An unrecorded name is ``PIN.UNKNOWN``, a malformed file is ``PIN.GAPS_FILE``,
    and a pin a published Release snapshotted is ``PIN.RELEASED`` (a Release is
    an immutable checkpoint, PRD §6.4 rule 7). Nothing is written when any
    diagnostic is an error; on success the returned warning is
    ``PIN.GAPS_RECORDED``.
    """
    base = Path(root).resolve()
    doc, problems = _load(base)
    if doc is None:
        return problems
    entry = _known(doc, name)
    if entry is None:
        return [_unknown(name)]
    released = _published_release_citing(doc, _run_pins(base, doc), name)
    if released:
        return [
            Diagnostic(
                "PIN.RELEASED",
                "error",
                subject=name,
                hint=(
                    f"pin {name!r} is snapshotted by published release {released!r}; a"
                    " Release is an immutable checkpoint, so the pin record it froze"
                    " cannot be changed"
                ),
            )
        ]
    declared, problems = _gaps_from_file(gaps_file)
    if problems:
        return problems
    entry["complete"] = not declared
    entry["gaps"] = declared
    manifest.dump(doc, _manifest_path(base))
    count = len(declared)
    return [
        Diagnostic(
            "PIN.GAPS_RECORDED",
            "warn",
            subject=name,
            hint=(
                f"pin {name!r} records {count} gap{'' if count == 1 else 's'};"
                f" complete = {str(not declared).lower()}"
            ),
        )
    ]


def gaps(root: str | Path, name: str) -> list[Diagnostic]:
    """List what makes a pin incomplete; read-only, never writes.

    Three kinds of finding, all attributed to the pin:

    * ``PIN.INCOMPLETE`` when the entry declares ``complete = false`` (with its
      declared gaps, or a note that none is recorded);
    * ``PIN.GAP`` for each gap the entry names — the vendor outage, the dropped
      session, the unconfirmed sampling rate;
    * ``PIN.MISSING`` for a member that is no longer on disk, and
      ``PIN.UNVERIFIED`` while the pin has not been verified.

    The declaration and the report are deliberately separate: a partial capture is
    a fact to state, not a failure, so those diagnostics are warnings and the CLI
    exits 0. A member that has gone missing is an error.
    """
    base = Path(root).resolve()
    doc, problems = _load(base)
    if doc is None:
        return problems
    entry = _known(doc, name)
    if entry is None:
        return [_unknown(name)]

    declared = entry.get("gaps") or []
    if isinstance(declared, str):
        declared = [declared] if declared else []
    declared = [str(gap) for gap in declared]

    diagnostics: list[Diagnostic] = []
    if not bool(entry.get("complete")):
        hint = (
            f"pin {name!r} is declared partial (complete = false)"
            if declared
            else f"pin {name!r} is declared partial but records no gap explaining why"
        )
        diagnostics.append(Diagnostic("PIN.INCOMPLETE", "warn", subject=name, hint=hint))
    for gap in declared:
        diagnostics.append(Diagnostic("PIN.GAP", "warn", subject=name, hint=gap))

    members = _members(base, entry)
    if not members:
        diagnostics.append(
            Diagnostic(
                "PIN.MISSING",
                "error",
                subject=name,
                hint=f"pin {name!r} records no local path",
            )
        )
    else:
        for member in members:
            if not (base / member).is_file():
                diagnostics.append(
                    Diagnostic(
                        "PIN.MISSING",
                        "error",
                        subject=member,
                        hint=f"pin {name}: member {member} is absent",
                    )
                )

    if not bool(entry.get("verified")):
        diagnostics.append(
            Diagnostic(
                "PIN.UNVERIFIED",
                "warn",
                subject=name,
                hint=f"pin {name!r} has not been verified",
            )
        )
    return diagnostics


# --- invalidation ----------------------------------------------------------


def _invalidation_source(index: dict[str, Any], name: str) -> str | None:
    """Return the pin that invalidates ``name``, or ``None``.

    Depth-first over parents, checking the pin itself first so an entry marked
    directly is reported as its own source. ``visited`` makes a diamond walk once
    and a loop terminate: ancestry is not assumed acyclic here, because the
    manifest is a file another writer can edit.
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
        if _flagged(entry):
            return current
        stack.extend(reversed(_parents(entry)))
    return None


def _invalidation_report(name: str, source: str) -> Diagnostic:
    if source == name:
        hint = f"pin {name!r} is marked invalidated"
    else:
        hint = f"pin {name!r} is invalidated by ancestor {source!r}"
    return Diagnostic("PIN.INVALIDATED", "warn", subject=name, hint=hint)


def invalidated(root: str | Path, name: str) -> list[Diagnostic]:
    """Report whether one pin is invalidated directly or through its ancestry."""
    base = Path(root).resolve()
    doc, problems = _load(base)
    if doc is None:
        return problems
    index = _index(doc)
    if name not in index:
        return [_unknown(name)]
    source = _invalidation_source(index, name)
    return [] if source is None else [_invalidation_report(name, source)]


def invalidated_pins(root: str | Path) -> list[Diagnostic]:
    """Every pin invalidated directly or by a parent, grandparent or further.

    Source 1 of PRD §6.4 rule 5 applies here: a pin whose ancestor is invalidated
    is itself invalidated, transitively. The list is in manifest order and holds
    one entry per pin, so a diamond reports each descendant once.
    """
    base = Path(root).resolve()
    doc, problems = _load(base)
    if doc is None:
        return problems
    index = _index(doc)
    diagnostics: list[Diagnostic] = []
    for name in index:
        source = _invalidation_source(index, name)
        if source is not None:
            diagnostics.append(_invalidation_report(name, source))
    return diagnostics
