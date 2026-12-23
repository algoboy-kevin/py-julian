"""The single ``tomlkit`` seam: load, atomically rewrite, shape-check.

This is the only module in the package allowed to import ``tomlkit``; the
document type never leaves it (callers get an opaque handle back). Comments,
blank lines and key order survive a load/dump cycle because the *same*
``TOMLDocument`` is re-serialised — this module never rebuilds a document from a
dict.

Run manifests (``runs/<id>/manifest.toml``) are immutable and read-only, so
they are read with stdlib ``tomllib`` and never written here.

Hashing does **not** live here: :func:`digest_ready` returns the canonical text
form a later ``hashing.py`` hashes. Changing it changes every stored digest.
"""

from __future__ import annotations

import datetime as _dt
import json
import os
import re
import tempfile
import tomllib
from pathlib import Path
from typing import Any

import tomlkit
from tomlkit import items as _items

from julian.model import THESIS_STATES, Diagnostic

#: ``tomlkit`` named the array-of-tables class ``ArrayOfTables`` before 0.11 and
#: ``AoT`` after; accept whichever this install has.
_AOT_TYPES = tuple(
    cls
    for cls in (
        getattr(_items, "AoT", None),
        getattr(_items, "ArrayOfTables", None),
    )
    if cls is not None
)

__all__ = [
    "load",
    "dump",
    "create",
    "read_run_manifest",
    "table",
    "array_of_tables",
    "set_value",
    "remove_key",
    "digest_ready",
    "entry_identity",
    "validate_shape",
]

#: 64 lowercase hex characters, no prefix (PRD §8).
HEX64 = re.compile(r"^[0-9a-f]{64}$")

#: Top-level keys every schema-3 manifest carries.
REQUIRED_TOP_LEVEL = ("id", "slug", "title", "thesis", "template", "tool", "created")

#: Keys every entry of an array of tables must carry (PRD §8).
ENTRY_REQUIRED: dict[str, tuple[str, ...]] = {
    "claim": (
        "id",
        "rev",
        "state",
        "statement",
        "falsifier",
        "decision",
        "protocol",
        "anchor",
        "sha256",
    ),
    "probe": ("id", "subject", "question", "state", "result", "evidence_sha256"),
    "data": (
        "name",
        "sha256",
        "collection",
        "bytes",
        "complete",
        "fidelity",
        "replicated",
        "verified",
    ),
    "requires": ("kind", "repo", "release", "sha256"),
    "run": (
        "id",
        "class",
        "claim",
        "code_rev",
        "tree",
        "slice_sha256",
        "pins",
        "tier",
        "outputs_sha256",
        "state",
    ),
    "release": (
        "id",
        "at",
        "claims",
        "artifact",
        "manifests",
        "readme_sha256",
        "state",
    ),
    "dataset": ("id", "repo", "role", "revision", "visibility"),
}

#: The key that identifies one entry within its array, for duplicate checks.
ENTRY_ID_KEY = {
    "claim": "id",
    "probe": "id",
    "data": "name",
    "run": "id",
    "release": "id",
    "dataset": "id",
}


def _identity_keys(kind: str) -> tuple[str, ...]:
    """The keys that identify one entry: a Claim is (id, rev), one table per revision."""
    id_key = ENTRY_ID_KEY[kind]
    return (id_key, "rev") if kind == "claim" else (id_key,)


def entry_identity(kind: str, entry: Any) -> tuple[str, ...] | None:
    """The identity of one manifest entry as strings; ``None`` when its id key is empty."""
    if not _is_table(entry):
        return None
    keys = _identity_keys(kind)
    identifier = entry.get(keys[0])
    if not isinstance(identifier, str) or not identifier:
        return None
    return (identifier,) + tuple(
        "" if entry.get(key) is None else str(entry.get(key)) for key in keys[1:]
    )


def _identity_label(identity: tuple[str, ...]) -> str:
    return "@rev".join(identity)


# --- loading and writing ---------------------------------------------------


def load(path: str | os.PathLike[str]) -> tuple[Any | None, list[Diagnostic]]:
    """Parse ``path`` preserving comments and key order.

    Returns ``(document, [])`` on success and ``(None, [diagnostic])`` on any
    failure — a missing file is ``MANIFEST.MISSING``, unreadable or malformed
    content is ``MANIFEST.PARSE``. Never raises.
    """
    target = Path(path)
    try:
        text = target.read_text(encoding="utf-8")
    except FileNotFoundError as exc:
        return None, [
            Diagnostic(
                "MANIFEST.MISSING",
                "error",
                subject=str(target),
                hint=f"no manifest at this path ({exc.strerror or exc})",
            )
        ]
    except OSError as exc:
        return None, [
            Diagnostic(
                "MANIFEST.PARSE",
                "error",
                subject=str(target),
                hint=f"manifest could not be read: {exc}",
            )
        ]
    try:
        return tomlkit.parse(text), []
    except Exception as exc:  # tomlkit raises several parse-error classes
        return None, [
            Diagnostic(
                "MANIFEST.PARSE",
                "error",
                subject=str(target),
                hint=f"invalid TOML: {exc}",
            )
        ]


def dump(doc: Any, path: str | os.PathLike[str]) -> None:
    """Write ``doc`` to ``path`` atomically, preserving comments and order.

    The document is serialised first, written to a temporary file in the same
    directory, flushed and fsynced, then moved into place with ``os.replace``.
    On any failure the temporary file is removed and ``path`` keeps its previous
    bytes. The temp file never outlives the call.
    """
    target = Path(path)
    text = tomlkit.dumps(doc)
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


def create() -> Any:
    """Return a new empty ``tomlkit`` document for a machine-local file.

    The seam exists so a caller can build a fresh file (the adoption map) without
    importing ``tomlkit`` itself: :mod:`julian.manifest` stays the only module
    that knows the document type.
    """
    return tomlkit.document()


def read_run_manifest(
    path: str | os.PathLike[str],
) -> tuple[dict[str, Any], list[Diagnostic]]:
    """Read an immutable run manifest with stdlib ``tomllib``; never raises."""
    target = Path(path)
    try:
        with target.open("rb") as handle:
            return tomllib.load(handle), []
    except FileNotFoundError:
        return {}, [
            Diagnostic(
                "MANIFEST.MISSING",
                "error",
                subject=str(target),
                hint="no run manifest at this path",
            )
        ]
    except (OSError, tomllib.TOMLDecodeError) as exc:
        return {}, [
            Diagnostic(
                "MANIFEST.PARSE",
                "error",
                subject=str(target),
                hint=f"run manifest could not be read: {exc}",
            )
        ]


# --- small document helpers (used by later write verbs) ---------------------


def _is_table(value: Any) -> bool:
    if isinstance(value, (str, bytes, list, tuple)):
        return False
    return callable(getattr(value, "items", None)) and callable(
        getattr(value, "get", None)
    )


def table(doc: Any, name: str) -> Any:
    """Return the table ``name`` in ``doc``, creating it when absent."""
    existing = doc.get(name)
    if _is_table(existing):
        return existing
    created = tomlkit.table()
    doc[name] = created
    return created


def array_of_tables(doc: Any, name: str) -> Any:
    """Return the array of tables ``name``, creating it when absent.

    The result is a ``tomlkit`` array of tables, so entries are appended with
    :meth:`ArrayOfTables.append` and keep their comments.
    """
    existing = doc.get(name)
    if isinstance(existing, _AOT_TYPES):
        return existing
    created = tomlkit.aot()
    doc[name] = created
    return created


def set_value(doc: Any, dotted_key: str, value: Any) -> None:
    """Set ``a.b.c`` in ``doc``, creating intermediate tables as needed."""
    parts = dotted_key.split(".")
    node = doc
    for part in parts[:-1]:
        child = node.get(part)
        if not _is_table(child):
            child = tomlkit.table()
            node[part] = child
        node = child
    node[parts[-1]] = value


def remove_key(doc: Any, dotted_key: str) -> bool:
    """Remove ``a.b.c`` from ``doc``; return whether it existed."""
    parts = dotted_key.split(".")
    node = doc
    for part in parts[:-1]:
        child = node.get(part)
        if not _is_table(child):
            return False
        node = child
    if parts[-1] not in node:
        return False
    del node[parts[-1]]
    return True


# --- canonical form --------------------------------------------------------


def _canonical(value: Any) -> Any:
    if isinstance(value, dict):
        return {str(key): _canonical(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [_canonical(item) for item in value]
    unwrap = getattr(value, "unwrap", None)
    if callable(unwrap):
        unwrapped = unwrap()
        if unwrapped is not value:
            return _canonical(unwrapped)
    return value


def _json_default(value: Any) -> Any:
    if isinstance(value, (_dt.datetime, _dt.date, _dt.time)):
        return value.isoformat()
    raise TypeError(f"not JSON-serialisable: {type(value).__name__}")


def digest_ready(doc: Any) -> str:
    """Return the canonical text form of ``doc`` that a digest is taken over.

    Sorted keys, no comments, no insignificant whitespace, stable separators
    (``,`` and ``:``) and non-ASCII left literal, so the same content always
    yields the same string regardless of how the TOML was formatted. The hash
    itself is computed by ``hashing.py`` (a later task); this function only
    prepares the input.
    """
    return json.dumps(
        _canonical(doc),
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=False,
        default=_json_default,
    )


# --- shape validation ------------------------------------------------------


def _entry_shape_diagnostics(doc: Any) -> list[Diagnostic]:
    """Per-entry rules: table shape, required keys, sha256 validity."""
    diagnostics: list[Diagnostic] = []
    for kind, required in ENTRY_REQUIRED.items():
        entries = doc.get(kind, [])
        if not isinstance(entries, (list, tuple)):
            diagnostics.append(
                Diagnostic(
                    "MANIFEST.TYPE",
                    "error",
                    subject=kind,
                    hint=f"{kind} must be an array of tables",
                )
            )
            continue
        for index, entry in enumerate(entries):
            if not _is_table(entry):
                diagnostics.append(
                    Diagnostic(
                        "MANIFEST.TYPE",
                        "error",
                        subject=f"{kind}[{index}]",
                        hint=f"{kind} entry must be a table",
                    )
                )
                continue
            for key in required:
                value = entry.get(key)
                # Present-but-empty is legal where the field is genuinely
                # optional; a MISSING key is always an error. `fidelity` empty
                # means "not recorded" (doctor reports it), and an exploratory
                # run evaluates no claim by definition (PRD §6.3) — only a
                # confirmatory or verification run must name one.
                if isinstance(value, str):
                    if kind == "data" and key == "fidelity":
                        continue
                    # A declared dataset must record a revision key, but an
                    # empty one is the truthful record of "not recorded yet"
                    # for a captured dataset; S16 grades that as the warning
                    # DS.REVISION_UNRECORDED, not a shape error.
                    if kind == "dataset" and key == "revision":
                        continue
                    if (
                        kind == "run"
                        and key == "claim"
                        and str(entry.get("class") or "").strip() == "exploratory"
                    ):
                        continue
                    # A probe that has not run yet has nothing to report: until
                    # it is confirmed, refuted or expired, an empty result and
                    # an empty evidence digest are the truthful record, not a
                    # missing key. `julian new probe` must not fail its own
                    # `check` (found by the case matrix, T12).
                    if kind == "probe" and key in ("result", "evidence_sha256"):
                        state = str(entry.get("state") or "").strip()
                        if state in ("declared", "open"):
                            continue
                if value is None or value == "":
                    diagnostics.append(
                        Diagnostic(
                            "MANIFEST.MISSING",
                            "error",
                            subject=f"{kind}[{index}]",
                            hint=f"{kind} entry is missing required key {key!r}",
                        )
                    )
            for key, value in entry.items():
                if key != "sha256" and not key.endswith("_sha256"):
                    continue
                if value is None or value == "":
                    continue  # absent/empty is the required-key rule's business
                if not isinstance(value, str) or not HEX64.match(value):
                    diagnostics.append(
                        Diagnostic(
                            "MANIFEST.SHA256",
                            "error",
                            subject=f"{kind}[{index}].{key}",
                            hint="expected 64 lowercase hex characters",
                        )
                    )
    return diagnostics


def _duplicate_diagnostics(doc: Any) -> list[Diagnostic]:
    """Duplicate identities within each array: a Claim's is its id and revision.

    A declared dataset's duplicate is ``DS.DUP_ID`` (S16): it is the same
    duplicate check over the same registry, reported under the dataset
    contract's code rather than a parallel implementation.
    """
    diagnostics: list[Diagnostic] = []
    for kind in ENTRY_ID_KEY:
        code = "DS.DUP_ID" if kind == "dataset" else "MANIFEST.DUPLICATE"
        seen: dict[tuple[str, ...], int] = {}
        entries = doc.get(kind, [])
        if not isinstance(entries, (list, tuple)):
            continue
        for index, entry in enumerate(entries):
            identity = entry_identity(kind, entry)
            if identity is None:
                continue
            if identity in seen:
                diagnostics.append(
                    Diagnostic(
                        code,
                        "error",
                        subject=f"{kind}[{index}]",
                        hint=(
                            f"{kind} {_identity_label(identity)!r} repeats entry"
                            f" {seen[identity]}"
                        ),
                    )
                )
            else:
                seen[identity] = index
    return diagnostics


def validate_shape(doc: Any) -> list[Diagnostic]:
    """Check the schema-3 shape rules of PRD §8; return diagnostics, never raise.

    Rules: ``schema`` is 3; the mandatory top-level keys exist and are non-empty;
    ``thesis`` is one of :data:`THESIS_STATES`; every claim/probe/data/requires/
    run/release/dataset entry is a table carrying its required keys; every
    present, non-empty ``sha256``/``*_sha256`` value is 64 lowercase hex; ids are
    unique within probe, data, run, release and dataset, and a Claim is unique
    by its id and revision.
    """
    if not _is_table(doc):
        return [
            Diagnostic(
                "MANIFEST.TYPE",
                "error",
                subject="",
                hint="manifest must be a table",
            )
        ]

    diagnostics: list[Diagnostic] = []

    schema = doc.get("schema")
    if schema != 3 or isinstance(schema, bool):
        diagnostics.append(
            Diagnostic(
                "MANIFEST.SCHEMA",
                "error",
                subject="schema",
                hint=f"expected schema = 3, found {schema!r}",
            )
        )

    for key in REQUIRED_TOP_LEVEL:
        value = doc.get(key)
        if value is None or value == "":
            diagnostics.append(
                Diagnostic(
                    "MANIFEST.MISSING",
                    "error",
                    subject=key,
                    hint=f"manifest is missing required key {key!r}",
                )
            )

    thesis = doc.get("thesis")
    if thesis is not None and thesis != "" and thesis not in THESIS_STATES:
        diagnostics.append(
            Diagnostic(
                "MANIFEST.STATE",
                "error",
                subject="thesis",
                hint=f"thesis must be one of {', '.join(THESIS_STATES)}",
            )
        )

    diagnostics.extend(_study_shape_diagnostics(doc))
    diagnostics.extend(_entry_shape_diagnostics(doc))
    diagnostics.extend(_duplicate_diagnostics(doc))
    return diagnostics


def _is_relative_root(value: str) -> bool:
    root = value.replace("\\", "/").strip()
    if not root or root.startswith("/"):
        return False
    return ".." not in root.strip("/").split("/")


def _study_shape_diagnostics(doc: Any) -> list[Diagnostic]:
    """``[study]`` is optional; when present it is a table whose ``code`` is an array of roots."""
    study = doc.get("study")
    if study is None:
        return []
    if not _is_table(study):
        return [
            Diagnostic(
                "MANIFEST.TYPE",
                "error",
                subject="study",
                hint="study must be a table",
            )
        ]
    code = study.get("code")
    if code is None:
        return []
    if not isinstance(code, (list, tuple)) or not all(
        isinstance(root, str) and _is_relative_root(root) for root in code
    ):
        return [
            Diagnostic(
                "MANIFEST.TYPE",
                "error",
                subject="study.code",
                hint="study.code must be an array of repository-relative roots",
            )
        ]
    return []
