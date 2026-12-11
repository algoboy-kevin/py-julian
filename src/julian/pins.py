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
bytes: :func:`verify` may *read* a remote through a caller-supplied ``fetcher``,
and nothing here can write to one.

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

Diagnostic codes this module emits: ``PIN.NAME``, ``PIN.PATH``, ``PIN.EXISTS``,
``PIN.PARENT``, ``PIN.CYCLE``, ``PIN.FORMAT``, ``PIN.MISSING``, ``PIN.MISMATCH``,
``PIN.LFS_POINTER``, ``PIN.UNVERIFIABLE``, ``PIN.REMOTE_UNREACHABLE``,
``PIN.UNKNOWN``, ``PIN.GAP``, ``PIN.INCOMPLETE``, ``PIN.UNVERIFIED`` and
``PIN.INVALIDATED``. Manifest problems keep ``MANIFEST.*`` and diagnostics from
:mod:`julian.hashing` pass through.
"""

from __future__ import annotations

import hashlib
from pathlib import Path
from typing import Any, Iterable

from julian import hashing, manifest
from julian.model import Diagnostic

__all__ = [
    "INVALIDATED_KEY",
    "MANIFEST_NAME",
    "add",
    "verify",
    "gaps",
    "invalidated",
    "invalidated_pins",
]

#: The one manifest a repository has (AGENTS.md: no sidecar of truth).
MANIFEST_NAME = "RESEARCH.toml"

#: The array of tables that holds pins (PRD §8).
DATA = "data"

#: The extra key that marks a pin invalidated. Append-only: a later write may
#: add it, nothing in this module removes it.
INVALIDATED_KEY = "invalidated"

#: Seconds before a default remote read gives up; a timeout is a finding, not a hang.
REMOTE_TIMEOUT = 30.0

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
                hint="a pin member must live inside the repository root",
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
    complete: bool | None = None,
    replicated: bool = False,
    verified: bool = False,
) -> list[Diagnostic]:
    """Record one pin in ``RESEARCH.toml``; return diagnostics, never raise.

    ``paths`` are the pin's members, relative to ``root``: one path is a
    single-file pin, two or more make a collection whose digest is
    :func:`julian.hashing.collection_digest` over the sorted members and whose
    ``bytes`` is their summed size. ``format_archive`` and ``format_working`` are
    the two format members: both are hashed and recorded as ``formats``, or
    neither is (``PIN.FORMAT`` for one alone, so a supplied digest cannot be
    silently dropped).

    ``parents`` must name pins already in this manifest; a missing parent is
    ``PIN.PARENT`` and a cycle is ``PIN.CYCLE``. ``producer`` names the run that
    produced a derived pin and stays empty for a captured one. ``complete``
    defaults to "no declared gaps". ``fidelity`` defaults to
    :data:`FIDELITY_UNRECORDED` because the schema requires the field.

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

    members: list[str] = []
    for given in paths:
        relative, problem = _relative(base, str(given))
        if problem is not None:
            return [problem]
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
        relative, problem = _relative(base, given)
        if problem is not None:
            return [problem]
        digest, problems = hashing.sha256_file(base / relative)
        if problems:
            return problems
        formats[label] = digest

    declared_gaps = [str(gap) for gap in gaps]
    parent_names = [str(parent) for parent in parents]

    doc, problems = _load(base)
    if doc is None:
        return problems
    index = _index(doc)
    if clean_name in index:
        return [
            Diagnostic(
                "PIN.EXISTS",
                "error",
                subject=clean_name,
                hint=f"a pin named {clean_name!r} is already recorded",
            )
        ]
    lineage = _check_lineage(index, clean_name, parent_names)
    if lineage:
        return lineage

    digest, problems = _digest(base, members, collection)
    if problems:
        return [_named(clean_name, problem) for problem in problems]
    total, problems = _total_bytes(base, members)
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
    if collection:
        entry["paths"] = members
    else:
        entry["path"] = members[0]

    manifest.array_of_tables(doc, DATA).append(entry)
    manifest.dump(doc, _manifest_path(base))
    return []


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
        diagnostics.append(
            Diagnostic(
                "PIN.MISMATCH",
                "error",
                subject=name,
                hint=f"pin {name}: expected sha256 {recorded}, found {digest}",
            )
        )

    total, problems = _total_bytes(root, members)
    if problems:
        diagnostics.extend(_named(name, problem) for problem in problems)
    elif recorded_bytes is not None and recorded_bytes != total:
        diagnostics.append(
            Diagnostic(
                "PIN.MISMATCH",
                "error",
                subject=name,
                hint=f"pin {name}: recorded bytes {recorded_bytes}, found {total}",
            )
        )
    return diagnostics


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


def _urllib_fetcher(url: str, timeout: float = REMOTE_TIMEOUT) -> str:
    """GET ``url`` once with the standard library and stream it to a digest.

    Imported inside the call so importing this module costs nothing and pulls in
    no network stack. There is no credential handling and no retry: a failed read
    is reported, and julian never writes to a remote.
    """
    import urllib.request

    digest = hashlib.sha256()
    with urllib.request.urlopen(url, timeout=timeout) as response:  # noqa: S310
        block: bytes = response.read(hashing.CHUNK_SIZE)
        while block:
            digest.update(block)
            block = response.read(hashing.CHUNK_SIZE)
    return digest.hexdigest()


def _verify_remote(
    name: str, recorded: str, url: str, fetcher: Any | None
) -> list[Diagnostic]:
    """Read the remote exactly once and compare its digest to the manifest."""
    fetch = fetcher or _urllib_fetcher
    try:
        found = _remote_digest(fetch(url))
    except Exception as exc:  # a failed read is a finding, never a traceback
        return [
            Diagnostic(
                "PIN.REMOTE_UNREACHABLE",
                "error",
                subject=name,
                hint=f"pin {name}: remote {url} could not be read: {exc}",
            )
        ]
    if not recorded:
        return [
            Diagnostic(
                "PIN.UNVERIFIABLE",
                "error",
                subject=name,
                hint=f"pin {name}: no sha256 recorded, so a remote cannot be checked",
            )
        ]
    if found != recorded:
        return [
            Diagnostic(
                "PIN.MISMATCH",
                "error",
                subject=name,
                hint=(f"pin {name}: remote {url} expected sha256 {recorded}, found {found}"),
            )
        ]
    return []


def verify(
    root: str | Path,
    name: str,
    fetcher: Any | None = None,
    *,
    remote: bool | None = None,
    dataset_root: str | Path | None = None,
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

    When the pin records a ``remote`` and remote verification is on, the remote is
    read **once** through ``fetcher``: a callable taking the recorded URL and
    returning the bytes, a readable stream, or the hex digest it computed while
    streaming (the default, :func:`_urllib_fetcher`, streams with the stdlib).
    Any failure — DNS, TLS, timeout, a 404, an unusable return value — is
    ``PIN.REMOTE_UNREACHABLE``. It is a diagnostic, never an exception and never a
    silent pass, and this module has no code path that writes to a remote.

    ``remote`` is tri-state: ``None`` (the default) verifies the remote only when
    a ``fetcher`` was injected, ``True`` always checks a recorded remote (falling
    back to the stdlib fetcher) and ``False`` verifies local bytes only. The CLI
    passes ``False`` unless ``--remote`` is given, because a recorded remote such
    as ``hf:owner/repo/data/tape/`` is not a URL the stdlib can GET.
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
    check_remote = (fetcher is not None) if remote is None else bool(remote)
    recorded_remote = str(entry.get("remote") or "")
    if check_remote and recorded_remote:
        diagnostics.extend(
            _verify_remote(
                name, str(entry.get("sha256") or ""), recorded_remote, fetcher
            )
        )
    return diagnostics


# --- gaps ------------------------------------------------------------------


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
