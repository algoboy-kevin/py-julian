"""Materialisation: ``data fetch``, the one verb in julian that moves bytes (S19).

The perimeter is the whole design. ``data fetch`` pulls a declared dataset's
pinned members into the data root and nowhere else: it writes no manifest key,
no note and no git state, so the study repository is bit-identical before and
after. Everything it creates lives under ``<data home>/datasets/**`` and
``<data home>/consent/**``.

The downloader is an untrusted mover. It is executed through the same
``subprocess.run``/``capture_output``/``check=False`` seam :mod:`julian.gitops`
uses, its **exit code** is the only thing read (its stdout is never parsed),
and every byte it produced is re-hashed here against the pin record before a
single file is renamed into place.

Order, per dataset (S19):

1. preflight, offline: the members, the bytes the pins record, free disk and
   the destination. ``--dry-run`` stops here and opens no socket;
2. consent: a standing grant file, ``--yes``, or the interactive ``[y/N]``;
   non-interactive without either exits 2 naming ``--yes``;
3. the pull, into ``<root>/.partial-<pid>-<rand>/`` on the same filesystem;
4. verify the pin digests *there*, then rename each member into
   ``<root>/<commit>/<member>`` — a rename that loses the race verifies the
   winner instead of overwriting it;
5. a mismatch leaves the staging directory in place and names its path: julian
   does not delete what it was not asked about.

``gh:`` and every other identity report "fetch not supported, use ``data
adopt``": adoption is resolution, and this module is the only materialisation.
"""

from __future__ import annotations

import os
import secrets
import shutil
import subprocess
import sys
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable, Iterable, Sequence

from julian.model import Diagnostic

__all__ = ["DownloadError", "Target", "fetch"]

#: The downloader binary. It reads its own token from the environment, so julian
#: never puts a credential on argv, in a URL or in a hint (S19).
DOWNLOADER = "hf"

#: The identity schemes a fetch can pull from. Anything else — ``github:``
#: included — has no supported fetcher and is pointed at ``data adopt``.
SUPPORTED = ("hf",)


class DownloadError(RuntimeError):
    """The downloader could not be executed at all (missing binary, no exec)."""


@dataclass
class Target:
    """One dataset resolved into everything a fetch needs before it moves bytes."""

    ident: str
    repo: str
    commit: str
    cache: Path
    destination: Path
    members: list[str] = field(default_factory=list)
    recorded: int = 0
    entries: list[Any] = field(default_factory=list)
    consent: Path | None = None

    @property
    def identity(self) -> str:
        """``<repo>@<commit>``: what the operator is asked to consent to."""
        return f"{self.repo}@{self.commit}"


# --- the downloader seam ---------------------------------------------------


def _download(argv: Sequence[str]) -> int:
    """Execute the downloader and return its exit code; never read its stdout."""
    try:
        done = subprocess.run(
            list(argv), capture_output=True, text=True, check=False
        )
    except OSError as exc:
        raise DownloadError(
            f"{DOWNLOADER} could not be executed: {exc.strerror or exc}"
        ) from exc
    return done.returncode


def downloader_argv(repo: str, commit: str, members: Sequence[str], staging: Path) -> list[str]:
    """The one command a fetch runs (S19): a pull, at a commit, into staging."""
    argv = [
        DOWNLOADER,
        "download",
        _repo_id(repo),
        "--repo-type",
        "dataset",
        "--revision",
        commit,
    ]
    for member in members:
        argv.extend(["--include", member])
    argv.extend(["--local-dir", str(staging)])
    return argv


def _repo_id(repo: str) -> str:
    """``hf:owner/name`` -> ``owner/name``: the downloader's own spelling."""
    _, _, rest = repo.partition(":")
    return (rest or repo).strip("/")


# --- consent ---------------------------------------------------------------


def _ask(question: str) -> bool:
    """Ask the consent question on stdout and read the answer from stdin."""
    print(question, end="", flush=True)
    answer = sys.stdin.readline().strip().lower()
    return answer in {"y", "yes"}


def _stdin_is_tty() -> bool:
    """Is there a terminal to ask? A pipe or a redirect is not consent."""
    try:
        return bool(sys.stdin.isatty())
    except (AttributeError, ValueError):
        return False


def _grant(path: Path) -> None:
    """Record one standing consent grant: a create-exclusive file per grant.

    ``O_EXCL`` is the point: two fetches of the same commit cannot both create
    the grant, and an existing grant is never rewritten (S19).
    """
    path.parent.mkdir(parents=True, exist_ok=True)
    try:
        handle = os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o644)
    except FileExistsError:
        return
    with os.fdopen(handle, "w", encoding="utf-8") as stream:
        stream.write(f"{path.parent.name}/{path.name}\n")


# --- preflight -------------------------------------------------------------


def _anchor(path: Path) -> Path:
    """The nearest existing ancestor of ``path``: where free space is measured."""
    current = path
    while not current.exists() and current != current.parent:
        current = current.parent
    return current


def _recorded_bytes(entries: Iterable[Any]) -> int:
    """The bytes the dataset's pins record, summed."""
    from julian import pins

    total = 0
    for entry in entries:
        try:
            total += int(pins._text(entry.get("bytes")) or 0)
        except (TypeError, ValueError):
            continue
    return total


def _with_staging(diagnostic: Diagnostic, staging: Path) -> Diagnostic:
    """Name the staging directory on a failure the operator has to clean up."""
    return Diagnostic(
        diagnostic.code,
        diagnostic.severity,
        subject=diagnostic.subject,
        hint=f"{diagnostic.hint}; the staged bytes are left at {staging}",
    )


# --- landing ---------------------------------------------------------------


def _land(source: Path, target: Path) -> bool:
    """Move one verified member into place; ``True`` when another process won.

    ``os.link`` is an atomic create-exclusive on the same filesystem, so a
    second process that already landed the member makes this fail instead of
    silently replacing it. A filesystem that refuses hard links falls back to
    a rename guarded by an existence check; either way the caller re-verifies
    the winner by digest, which is the assertion that matters (S19).
    """
    try:
        os.link(source, target)
    except FileExistsError:
        return True
    except OSError:
        if target.exists():
            return True
        os.rename(source, target)
        return False
    os.unlink(source)
    return False


def _read_only(path: Path) -> None:
    """Keep verified bytes read-only (S19)."""
    try:
        os.chmod(path, 0o444)
    except OSError:
        pass


# --- the verb --------------------------------------------------------------


def _plan(
    base: Path,
    document: Any,
    ident: str,
    *,
    home: str | Path | None,
    into: str | Path | None,
) -> tuple[Target | None, list[Diagnostic]]:
    """Everything one dataset's fetch needs, or the reason it cannot run."""
    from julian import pins

    declared = pins.declaration_index(document)
    entry = declared.get(ident)
    if entry is None:
        return None, [
            Diagnostic(
                "DS.UNKNOWN",
                "error",
                subject=ident,
                hint=(
                    f"no [[dataset]] entry with id {ident!r} in {pins.MANIFEST_NAME}; "
                    + pins.declaration_hint(ident)
                ),
            )
        ]

    repo = pins._text(entry.get("repo"))
    scheme = repo.partition(":")[0]
    if scheme not in SUPPORTED or not _repo_id(repo):
        return None, [
            Diagnostic(
                "DS.FETCH_UNSUPPORTED",
                "error",
                subject=ident,
                hint=(
                    f"fetch not supported for {repo or 'an unrecorded identity'};"
                    f" use `julian data adopt {ident} <path>`"
                ),
            )
        ]

    revision = pins._text(entry.get("revision"))
    commit = pins._commit_label(revision)
    if not commit:
        return None, [
            Diagnostic(
                "DS.REVISION_UNRECORDED",
                "error",
                subject=ident,
                hint=(
                    f"dataset {ident!r} records revision {revision or '(none)'!r}, which"
                    " is not a commit; a fetch is keyed by the commit the bytes were"
                    " captured at, so record one"
                ),
            )
        ]

    entries = [
        item for item in pins._entries(document) if pins.dataset_of(item) == ident
    ]
    members = pins.dataset_members(document, ident)
    if not members:
        return None, [
            Diagnostic(
                "DS.FETCH",
                "error",
                subject=ident,
                hint=(
                    f"dataset {ident!r} declares no pins, so there is nothing to fetch;"
                    " record one with `julian pin add`"
                ),
            )
        ]

    cache = (
        Path(into).expanduser().resolve()
        if into is not None
        else pins.cache_root(repo, home=home)
    )
    return (
        Target(
            ident=ident,
            repo=repo,
            commit=commit,
            cache=cache,
            destination=cache / commit,
            members=members,
            recorded=_recorded_bytes(entries),
            entries=entries,
            consent=pins.consent_file(repo, commit, home=home),
        ),
        [],
    )


def _preflight(target: Target) -> list[Diagnostic]:
    """Print the offline preflight and hold the disk guard (S19 mode 1)."""
    anchor = _anchor(target.destination)
    try:
        free = shutil.disk_usage(anchor).free
    except OSError:
        free = 0
    print(f"{target.ident}  {target.identity}")
    print(f"  members: {len(target.members)} ({', '.join(target.members)})")
    print(f"  bytes: {target.recorded} recorded")
    print(f"  free disk: {free} bytes at {anchor}")
    print(f"  destination: {target.destination}")
    if target.recorded and free < target.recorded:
        return [
            Diagnostic(
                "DS.DISK",
                "error",
                subject=target.ident,
                hint=(
                    f"{target.recorded} bytes are needed and {free} are free at"
                    f" {anchor}; nothing was fetched"
                ),
            )
        ]
    return []


def _present(base: Path, target: Target) -> bool:
    """Is the dataset already at its destination and matching its record?"""
    from julian import pins

    if not target.destination.is_dir():
        return False
    findings: list[Diagnostic] = []
    for entry in target.entries:
        findings.extend(
            pins.verify(
                base,
                pins._text(entry.get("name")),
                remote=False,
                dataset_root=target.destination,
            )
        )
    return not any(finding.is_error for finding in findings)


def _verify_at(base: Path, target: Target, where: Path) -> list[Diagnostic]:
    """Re-hash every pin of the dataset at ``where``; the manifest is at ``base``."""
    from julian import pins

    findings: list[Diagnostic] = []
    for entry in target.entries:
        findings.extend(
            pins.verify(
                base,
                pins._text(entry.get("name")),
                remote=False,
                dataset_root=where,
            )
        )
    return findings


def _one(
    base: Path,
    target: Target,
    *,
    dry_run: bool,
    yes: bool,
    runner: Callable[[Sequence[str]], int],
    ask: Callable[[str], bool],
    interactive: bool,
) -> list[Diagnostic]:
    """Preflight, consent, pull, verify and land one dataset."""
    if _present(base, target):
        print(f"{target.ident}: already present at {target.destination}")
        return []

    findings = _preflight(target)
    if findings:
        return findings
    if dry_run:
        print("  dry run: no network, no write")
        return []

    consent = target.consent
    if consent is not None and consent.exists():
        print(f"  consent: standing grant at {consent}")
    elif yes:
        if consent is not None:
            _grant(consent)
    elif interactive:
        question = (
            f"Download {target.identity} ({target.recorded} bytes,"
            f" {len(target.members)} file{'s' if len(target.members) != 1 else ''})"
            f" into {target.destination}? [y/N] "
        )
        if not ask(question):
            return [
                Diagnostic(
                    "DS.CONSENT_REQUIRED",
                    "error",
                    subject=target.ident,
                    hint=(
                        "you declined, so nothing was fetched; consent with --yes,"
                        " or answer y at the prompt"
                    ),
                )
            ]
        if consent is not None:
            _grant(consent)
    else:
        return [
            Diagnostic(
                "DS.CONSENT_REQUIRED",
                "error",
                subject=target.ident,
                hint=(
                    f"non-interactive and no standing consent for {target.identity};"
                    " pass --yes to consent, or run it in a terminal and answer the"
                    " prompt"
                ),
            )
        ]

    staging = target.cache / f".partial-{os.getpid()}-{secrets.token_hex(4)}"
    staging.mkdir(parents=True, exist_ok=False)
    argv = downloader_argv(target.repo, target.commit, target.members, staging)
    try:
        code = runner(argv)
    except DownloadError as exc:
        return [
            Diagnostic(
                "DS.FETCH_FAILED",
                "error",
                subject=target.ident,
                hint=f"{exc}; the staged bytes are left at {staging}",
            )
        ]
    if code != 0:
        return [
            Diagnostic(
                "DS.FETCH_FAILED",
                "error",
                subject=target.ident,
                hint=(
                    f"the downloader exited {code}; nothing landed in"
                    f" {target.destination}; the staged bytes are left at {staging}"
                ),
            )
        ]

    staged = _verify_at(base, target, staging)
    if any(finding.is_error for finding in staged):
        return [_with_staging(finding, staging) for finding in staged]

    lost = False
    landed: list[Path] = []
    for member in target.members:
        source = staging / member
        if not source.is_file():
            return [
                Diagnostic(
                    "PIN.MISSING",
                    "error",
                    subject=member,
                    hint=(
                        f"the downloader exited 0 but wrote no {member}; the staged"
                        f" bytes are left at {staging}"
                    ),
                )
            ]
        destination = target.destination / member
        destination.parent.mkdir(parents=True, exist_ok=True)
        if _land(source, destination):
            lost = True
        else:
            landed.append(destination)

    final = _verify_at(base, target, target.destination)
    if any(finding.is_error for finding in final):
        return [_with_staging(finding, staging) for finding in final]

    for path in landed:
        _read_only(path)
    shutil.rmtree(staging, ignore_errors=True)
    if lost:
        print(
            f"{target.ident}: another process landed {target.destination}; the winner"
            " verifies and its bytes were kept"
        )
    else:
        print(
            f"{target.ident}: fetched {len(target.members)}"
            f" member{'s' if len(target.members) != 1 else ''}"
            f" ({target.recorded} bytes) into {target.destination}"
        )
    return []


def fetch(
    root: str | Path,
    ids: Sequence[str],
    *,
    every: bool = False,
    dry_run: bool = False,
    yes: bool = False,
    into: str | Path | None = None,
    home: str | Path | None = None,
    runner: Callable[[Sequence[str]], int] | None = None,
    ask: Callable[[str], bool] | None = None,
    interactive: bool | None = None,
) -> list[Diagnostic]:
    """``data fetch``: pull pinned members into the data root, on consent (S19).

    ``ids`` names declared datasets, or ``every`` selects all of them. The study
    repository is read for its manifest and never written: no manifest key, no
    note, no git state. ``into`` overrides the cache root for this call, so the
    bytes land at ``<into>/<commit>/<member>``; ``home`` overrides the data home
    (tests use it, the CLI does not). ``runner``, ``ask`` and ``interactive`` are
    the injected seams: the default runner executes the downloader, the default
    ask reads stdin, and the default interactivity is ``sys.stdin.isatty()``.
    """
    from julian import manifest, pins

    base = Path(root).resolve()
    document, problems = manifest.load(base / pins.MANIFEST_NAME)
    if document is None:
        return problems

    if every and ids:
        return [
            Diagnostic(
                "DS.FETCH",
                "error",
                subject="data fetch",
                hint="takes either <id>... or --all, not both",
            )
        ]
    if not every and not ids:
        return [
            Diagnostic(
                "DS.FETCH",
                "error",
                subject="data fetch",
                hint="usage: julian data fetch <id>... | --all [--dry-run] [--yes] [--into <dir>]",
            )
        ]

    declared = pins.declaration_index(document)
    wanted = list(declared) if every else list(ids)
    if every and not wanted:
        return [
            Diagnostic(
                "DS.FETCH",
                "error",
                subject="data fetch",
                hint=(
                    f"no [[dataset]] entry is declared in {pins.MANIFEST_NAME}, so"
                    " there is nothing to fetch"
                ),
            )
        ]

    runner = runner or _download
    ask = ask or _ask
    tty = _stdin_is_tty() if interactive is None else bool(interactive)

    findings: list[Diagnostic] = []
    for ident in wanted:
        name = (ident or "").strip()
        if name in ("", pins.SELF):
            findings.append(
                Diagnostic(
                    "DS.FETCH_UNSUPPORTED",
                    "error",
                    subject=name or pins.SELF,
                    hint=(
                        "the study repository is not a dataset to fetch; a pin on"
                        " `self` reads the repository itself"
                    ),
                )
            )
            continue
        target, problems = _plan(base, document, name, home=home, into=into)
        if target is None:
            findings.extend(problems)
            continue
        findings.extend(
            _one(
                base,
                target,
                dry_run=dry_run,
                yes=yes,
                runner=runner,
                ask=ask,
                interactive=tty,
            )
        )
    return findings
