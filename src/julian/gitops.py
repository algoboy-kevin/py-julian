"""The local ``git`` adapter: init, revision, tree state, commits, tags.

julian never touches a remote (PRD §2.2). Every function here shells out to the
``git`` binary in a subprocess and returns plain data; nothing is imported.
"""

from __future__ import annotations

import subprocess
from pathlib import Path

from julian.model import Diagnostic

__all__ = [
    "GitError",
    "available",
    "is_clean",
    "head_rev",
    "init_repo",
    "commit",
    "tag_exists",
    "create_tag",
]


class GitError(RuntimeError):
    """A local git operation failed; the message is safe to show the user."""


def _run(root: Path, *args: str) -> subprocess.CompletedProcess[str]:
    try:
        return subprocess.run(
            ["git", *args], cwd=root, capture_output=True, text=True, check=False
        )
    except OSError as exc:
        raise GitError(f"git could not be executed: {exc.strerror or exc}") from exc


def available() -> bool:
    """Is a usable ``git`` binary on PATH?"""
    try:
        done = subprocess.run(
            ["git", "--version"], capture_output=True, text=True, check=False
        )
    except OSError:
        return False
    return done.returncode == 0


def _require_ok(done: subprocess.CompletedProcess[str], action: str) -> None:
    if done.returncode != 0:
        detail = (done.stderr or done.stdout or "").strip().splitlines()
        reason = detail[-1] if detail else f"exit {done.returncode}"
        raise GitError(f"git {action} failed: {reason}")


def head_rev(root: Path) -> str:
    """The current commit, or ``""`` when the repository has no commit yet."""
    done = _run(root, "rev-parse", "--verify", "HEAD")
    return done.stdout.strip() if done.returncode == 0 else ""


def is_clean(root: Path) -> bool:
    """True when ``git status --porcelain`` reports nothing."""
    done = _run(root, "status", "--porcelain")
    _require_ok(done, "status")
    return done.stdout.strip() == ""


def init_repo(root: Path, message: str) -> str:
    """``git init``, stage everything and make the first commit; return its sha.

    Raises :class:`GitError` when git is missing, identity is unset, or the
    commit is refused: ``init`` promises a first commit (PRD §9), so it fails
    closed instead of leaving a half-initialised repository looking finished.
    """
    if not available():
        raise GitError("git is not installed; rerun with --no-git to scaffold without a commit")
    _require_ok(_run(root, "init", "-q"), "init")
    _require_ok(_run(root, "add", "-A"), "add")
    done = _run(root, "commit", "-q", "-m", message)
    if done.returncode != 0:
        detail = (done.stderr or done.stdout or "").strip().splitlines()
        reason = detail[-1] if detail else "unknown error"
        raise GitError(
            "the first commit failed "
            f"({reason}); configure user.name and user.email, or rerun with --no-git"
        )
    return head_rev(root)


def commit(root: Path, message: str) -> str:
    """Stage everything and commit; return the new sha."""
    _require_ok(_run(root, "add", "-A"), "add")
    _require_ok(_run(root, "commit", "-q", "-m", message), "commit")
    return head_rev(root)


def tag_exists(root: Path, tag: str) -> bool:
    done = _run(root, "rev-parse", "--verify", f"refs/tags/{tag}")
    return done.returncode == 0


def create_tag(root: Path, tag: str, target: str = "HEAD") -> Diagnostic | None:
    """Create one lightweight tag at ``target``; ``None`` on success.

    Returns a :class:`julian.model.Diagnostic` instead of raising, because a tag
    that already exists is a *finding about the anchor*, not a crash: freeze
    anchors are append-only, so this function never passes ``-f`` and never moves
    an existing tag. The caller reports the finding and leaves the manifest
    untouched. ``GIT.TAG_EXISTS`` names the existing anchor; ``GIT.TAG_FAILED``
    covers a missing repository, an unknown target or a git binary that cannot
    create tags (for example a bare repo with no commit yet).
    """
    if tag_exists(root, tag):
        return Diagnostic(
            "GIT.TAG_EXISTS",
            "error",
            subject=tag,
            hint=f"anchor {tag} already exists; a freeze anchor is append-only and is never moved",
        )
    done = _run(root, "tag", tag, target)
    if done.returncode != 0:
        detail = (done.stderr or done.stdout or "").strip().splitlines()
        reason = detail[-1] if detail else f"exit {done.returncode}"
        return Diagnostic(
            "GIT.TAG_FAILED",
            "error",
            subject=tag,
            hint=f"git could not create anchor {tag} at {target}: {reason}",
        )
    return None
