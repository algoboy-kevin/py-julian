"""Content-addressed SHA-256 digests: files, collections, locks and slices.

Standard library only (``hashlib``, ``json``, ``os``, ``pathlib``). Every
function that reads bytes returns ``(result, diagnostics)``; nothing here
raises on a missing file, because a missing pin or output is a diagnostic a
``check`` pass has to collect, not an exception that aborts the run.

The exact byte formats below are contracts. Changing one changes every digest
stored in every repository, so they are documented here and tested against
worked examples rather than left to the reader.

Collection pin (PRD §6.6)
-------------------------
A multi-file pin hashes a *manifest*, not the concatenated bytes, so the
result is independent of directory ordering and of where the collection lives.
For each member file one canonical line is built::

    <relpath> \\x00 <size in decimal bytes> \\x00 <sha256 of the file, lowercase hex>

``relpath`` is the POSIX-style path relative to the hash root (the repository
root in practice), with no leading ``./``. The lines are sorted by ``relpath``
(byte order), joined with a single ``\\n`` and terminated by one trailing
``\\n``; the collection digest is the SHA-256 of those UTF-8 bytes. An empty
collection therefore hashes the empty string, whose digest is
``e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855``.

Claim fingerprint (PRD §8, ``claim.sha256``)
--------------------------------------------
A frozen Claim's ``sha256`` is the SHA-256 of its four text fields in fixed
order — ``statement``, ``falsifier``, ``decision``, ``protocol`` — joined by a
single ``\\x1f`` (ASCII unit separator) with no leading or trailing separator,
normalised to LF first. Any reordering or a different separator is a different
digest, so an appender cannot silently rewrite a field's meaning.

Protocol lock and read slice
----------------------------
Both are JSON-shaped mappings. Their digest is :func:`sha256_text` of
``json.dumps(value, sort_keys=True, separators=(",", ":"))`` after empty values
(``None``, ``""``, empty list/mapping, recursively) are dropped — so adding a
key whose value is empty cannot change a lock, and key order never matters.

Run outputs
-----------
A run's ``outputs_sha256`` is :func:`outputs_digest` of its outputs path: a
single file hashes its own bytes, a directory hashes the collection manifest of
every file under it relative to the directory, so the digest does not depend on
where the run directory lives or on filesystem ordering.
"""

from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path, PurePosixPath
from typing import Any, Iterable, Mapping

from julian.model import Diagnostic

__all__ = [
    "CHUNK_SIZE",
    "CLAIM_SEPARATOR",
    "canonical_json",
    "sha256_bytes",
    "sha256_text",
    "sha256_file",
    "collection_line",
    "collection_digest_from_lines",
    "collection_text",
    "collection_digest",
    "outputs_digest",
    "verify_file",
    "slice_digest",
    "protocol_digest",
    "claim_digest",
]

#: Streaming block size for :func:`sha256_file` (1 MiB); large pins are hashed
#: without ever holding the file in memory.
CHUNK_SIZE = 1 << 20

#: Field separator inside the claim fingerprint. See the module docstring.
CLAIM_SEPARATOR = "\x1f"

#: Field separator inside a collection line.
COLLECTION_SEPARATOR = "\x00"

#: The digest of the empty byte string; the empty collection's digest.
EMPTY_SHA256 = hashlib.sha256(b"").hexdigest()


# --- primitives ------------------------------------------------------------


def sha256_bytes(data: bytes) -> str:
    """Return the lowercase hex SHA-256 of ``data``."""
    return hashlib.sha256(data).hexdigest()


def _normalise_newlines(text: str) -> str:
    """Return ``text`` with CRLF and lone CR rewritten to LF."""
    return text.replace("\r\n", "\n").replace("\r", "\n")


def sha256_text(text: str) -> str:
    """Return the SHA-256 of ``text`` encoded UTF-8 after LF normalisation.

    A file read in text mode on Windows and on macOS/Linux therefore hashes the
    same, and a hand-written manifest keeps its digest when its line endings
    are converted.
    """
    return sha256_bytes(_normalise_newlines(text).encode("utf-8"))


def sha256_file(path: str | os.PathLike[str]) -> tuple[str, list[Diagnostic]]:
    """Stream the file at ``path`` and return ``(digest, diagnostics)``.

    The file is read in :data:`CHUNK_SIZE` blocks, so memory use is constant in
    the file size. A missing file is ``PIN.MISSING`` and an unreadable one
    ``PIN.UNREADABLE``, both with ``subject`` set to the path; the digest is
    ``""`` in that case. This function never raises for an I/O failure.
    """
    target = Path(path)
    digest = hashlib.sha256()
    try:
        with target.open("rb") as handle:
            for block in iter(lambda: handle.read(CHUNK_SIZE), b""):
                digest.update(block)
    except FileNotFoundError:
        return "", [
            Diagnostic(
                "PIN.MISSING",
                "error",
                subject=str(target),
                hint="no file to digest at this path",
            )
        ]
    except OSError as exc:
        return "", [
            Diagnostic(
                "PIN.UNREADABLE",
                "error",
                subject=str(target),
                hint=f"file could not be read: {exc}",
            )
        ]
    return digest.hexdigest(), []


# --- collections -----------------------------------------------------------


def _relative_posix(relpath: str | os.PathLike[str]) -> str | None:
    """Return ``relpath`` as a clean POSIX string, or ``None`` if not relative."""
    text = str(relpath).replace(os.sep, "/")
    if not text or text.startswith("/") or os.path.isabs(text):
        return None
    normalised = str(PurePosixPath(text))
    if normalised in (".", "") or normalised.startswith("../") or normalised == "..":
        return None
    return normalised


def collection_line(relpath: str, size: int, digest: str) -> str:
    """Return one canonical collection line (no trailing newline).

    Format: ``relpath \\x00 size \\x00 sha256``, exactly as the module
    docstring specifies.
    """
    return COLLECTION_SEPARATOR.join((relpath, str(size), digest))


def collection_digest_from_lines(lines: Iterable[str]) -> str:
    """Return a collection digest from an already-built member listing.

    ``lines`` are exactly the strings :func:`collection_line` produces, so a
    digest can be taken over a member listing (a remote tree, a recorded
    index) without reading the files from disk. Identical lines collapse and
    the rest are sorted by relative path before hashing — the same canonical
    text :func:`collection_text` builds — so an empty listing hashes the
    empty string (:data:`EMPTY_SHA256`). This is the one format; do not build
    a second serialiser beside it.
    """
    text = "".join(line + "\n" for line in sorted(set(lines)))
    return sha256_text(text)


def collection_text(
    root: str | os.PathLike[str], relpaths: Iterable[str | os.PathLike[str]]
) -> tuple[str, list[Diagnostic]]:
    """Return the canonical manifest text for a collection under ``root``.

    Lines are sorted by relative path; duplicates collapse, so the caller's
    ordering is irrelevant. A path that is absolute, escapes ``root`` or cannot
    be hashed yields a diagnostic and an empty text.
    """
    base = Path(root)
    lines: list[str] = []
    diagnostics: list[Diagnostic] = []
    seen: set[str] = set()
    for given in relpaths:
        relative = _relative_posix(given)
        if relative is None:
            diagnostics.append(
                Diagnostic(
                    "PIN.PATH",
                    "error",
                    subject=str(given),
                    hint="collection members must be relative paths inside the repository",
                )
            )
            continue
        if relative in seen:
            continue
        seen.add(relative)
        target = base / relative
        try:
            size = target.stat().st_size
        except OSError as exc:
            diagnostics.append(
                Diagnostic(
                    "PIN.MISSING",
                    "error",
                    subject=relative,
                    hint=f"collection member is not readable: {exc}",
                )
            )
            continue
        digest, problems = sha256_file(target)
        if problems:
            diagnostics.extend(problems)
            continue
        lines.append(collection_line(relative, size, digest))
    if diagnostics:
        return "", diagnostics
    ordered = sorted(lines)
    return "".join(line + "\n" for line in ordered), []


def collection_digest(
    root: str | os.PathLike[str], relpaths: Iterable[str | os.PathLike[str]]
) -> tuple[str, list[Diagnostic]]:
    """Return ``(digest, diagnostics)`` for a multi-file pin's manifest.

    The digest is the SHA-256 of :func:`collection_text` — one canonical line
    per member file, sorted by relative path. An empty collection hashes the
    empty string (:data:`EMPTY_SHA256`).
    """
    text, diagnostics = collection_text(root, relpaths)
    if diagnostics:
        return "", diagnostics
    return sha256_text(text), []


def _directory_members(root: Path) -> tuple[list[str], list[Diagnostic]]:
    """Every regular file under ``root`` as a sorted POSIX relative path."""
    try:
        members = sorted(
            child.relative_to(root).as_posix()
            for child in root.rglob("*")
            if child.is_file()
        )
    except OSError as exc:
        return [], [
            Diagnostic(
                "PIN.UNREADABLE",
                "error",
                subject=str(root),
                hint=f"outputs directory could not be listed: {exc}",
            )
        ]
    return members, []


def outputs_digest(path: str | os.PathLike[str]) -> tuple[str, list[Diagnostic]]:
    """Return ``(digest, diagnostics)`` for a run's outputs file or directory.

    A single file hashes its own bytes (:func:`sha256_file`); a directory hashes
    the collection manifest of every file under it, relative to the directory
    (:func:`collection_digest`), so the digest is independent of where the run
    directory lives and of the order the filesystem lists entries. A missing
    path is ``PIN.MISSING`` and an unreadable directory ``PIN.UNREADABLE``,
    both with the digest ``""``.
    """
    target = Path(path)
    if target.is_dir():
        members, problems = _directory_members(target)
        if problems:
            return "", problems
        return collection_digest(target, members)
    return sha256_file(target)


# --- verification ----------------------------------------------------------


def verify_file(
    path: str | os.PathLike[str], expected: str
) -> list[Diagnostic]:
    """Compare the file at ``path`` against ``expected``; return diagnostics.

    An empty ``expected`` means "no fingerprint recorded" and passes without
    reading the file. A matching digest returns an empty list; a mismatch is
    ``PIN.MISMATCH`` with ``subject`` the path and a hint naming the expected
    and the found digest, so the message itself is the evidence. A missing
    file is ``PIN.MISSING``.
    """
    wanted = (expected or "").strip()
    if not wanted:
        return []
    digest, problems = sha256_file(path)
    if problems:
        return problems
    if digest == wanted:
        return []
    return [
        Diagnostic(
            "PIN.MISMATCH",
            "error",
            subject=str(path),
            hint=f"expected sha256 {wanted}, found {digest}",
        )
    ]


# --- canonical JSON locks --------------------------------------------------

_EMPTY_TYPES = (list, tuple, dict)


def _is_empty(value: Any) -> bool:
    """True for ``None``, ``""`` and empty containers; false for ``0``/``False``."""
    if value is None:
        return True
    if isinstance(value, str):
        return value == ""
    if isinstance(value, _EMPTY_TYPES):
        return len(value) == 0
    return False


def _prune(value: Any) -> Any:
    """Drop empty values recursively, keeping zero, ``False`` and empty strings
    inside lists (only mapping entries and the top level are pruned)."""
    if isinstance(value, Mapping):
        pruned: dict[str, Any] = {}
        for key, item in value.items():
            cleaned = _prune(item)
            if _is_empty(cleaned):
                continue
            pruned[str(key)] = cleaned
        return pruned
    if isinstance(value, (list, tuple)):
        return [_prune(item) for item in value]
    return value


def canonical_json(value: Any) -> str:
    """Return the canonical JSON text a lock digest is taken over.

    Sorted keys, compact separators (``,`` and ``:``), non-ASCII left literal
    and empty values dropped — so formatting, key order and an omitted
    empty field cannot change a stored digest.
    """
    return json.dumps(
        _prune(value),
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=False,
    )


def slice_digest(
    window: Any = None,
    universe: Any = None,
    filters: Any = None,
    seed: Any = None,
    exclusions: Any = None,
) -> str:
    """Return the digest a run's ``slice_sha256`` records (PRD §6.6).

    The read slice is what a run actually consumed: its window, universe,
    filters, seed and exclusions. Pinning a capture is not pinning the slice,
    so the five fields are hashed as one canonical JSON object. Fields that are
    empty are absent from the hash, which makes "not specified" and "empty"
    the same statement and keeps a lock stable when a caller passes ``None``.
    """
    return sha256_text(
        canonical_json(
            {
                "window": window,
                "universe": universe,
                "filters": filters,
                "seed": seed,
                "exclusions": exclusions,
            }
        )
    )


def protocol_digest(protocol_mapping: Any) -> str:
    """Return the digest a frozen Claim's ``protocol`` field records.

    The evaluation protocol is a mapping (splits, eligibility, thresholds,
    snapping rules); its digest is taken over :func:`canonical_json`. Freezing
    records the digest, so a later edit of any rule changes it.
    """
    return sha256_text(canonical_json(protocol_mapping))


def claim_digest(
    statement: str, falsifier: str, decision: str, protocol: str
) -> str:
    """Return the fingerprint a Claim carries over its own text (PRD §8).

    The four fields are hashed in the fixed order ``statement``, ``falsifier``,
    ``decision``, ``protocol``, joined by a single ``\\x1f`` with no leading or
    trailing separator and normalised to LF. ``protocol`` is the digest
    produced by :func:`protocol_digest`.
    """
    return sha256_text(
        CLAIM_SEPARATOR.join((statement, falsifier, decision, protocol))
    )
