"""``data fetch`` (S19): consent, staging and the write perimeter, proved.

Every test builds one tmp sandbox — the study, the data home and a sibling
directory — copies the conformance fixture into it, declares a ``[[dataset]]``
and records a pin on it. The fetch then runs through the real CLI:

* the preflight is offline: a socket guard fails the test if anything connects;
* the pull is one downloader argv, recorded by a ledger that wraps
  ``subprocess.run`` for the whole invocation, and the bytes it "downloads" are
  re-hashed by julian;
* the perimeter is a snapshot: digest, mode and ``mtime_ns`` for every path
  before and after, and only ``<data home>/datasets/**`` and
  ``<data home>/consent/**`` may differ;
* the same assertions hold on the failure path.

The properties held down here are the card's acceptance criteria: the sandbox
diff on success and on failure, one downloader argv with the ``download``
subcommand, the three consent paths, an idempotent second run that makes no
network call, and no verb other than ``data`` fetching anything.
"""

from __future__ import annotations

import hashlib
import os
import pathlib
import shutil
import socket
import subprocess
import types
from pathlib import Path

import pytest
from click.testing import CliRunner

from julian import data as materialise
from julian import pins
from julian.cli import main

FIXTURE = pathlib.Path(__file__).parent / "fixtures" / "conformance_repo"
GIT = shutil.which("git")

#: The declared dataset every fetch test uses. The revision is a commit-looking
#: id, because the materialised cache is keyed by commit and never by a label.
REPO = "hf:gamagambogam/res-marbles-towhee"
OWNER = "gamagambogam"
NAME = "res-marbles-towhee"
COMMIT = "3f9c1ab"

MEMBER = "tape/bars-1s.csv"
PAYLOAD = b"time,mid\n00:00:01,100.5\n00:00:02,100.75\n"
PIN = "bars_1s"

#: Every path a fetch is allowed to create or change, relative to the sandbox.
ALLOWED = ("datahome/datasets/", "datahome/consent/")


# --- the sandbox -----------------------------------------------------------


class Sandbox:
    """One tmp tree: the study, the data home and a sibling directory."""

    def __init__(self, root: Path, study: Path, home: Path, payloads: dict[str, bytes]) -> None:
        self.root = root
        self.study = study
        self.home = home
        self.payloads = payloads

    @property
    def cache(self) -> Path:
        """The materialised-cache root the fetch writes under."""
        return self.home / "datasets" / OWNER / NAME

    @property
    def destination(self) -> Path:
        """``<cache>/<commit>``: where the pinned members land."""
        return self.cache / COMMIT

    def consent(self, commit: str = COMMIT) -> Path:
        """The standing grant file for this identity and commit."""
        return self.home / "consent" / OWNER / f"{NAME}@{commit}"

    def staging(self) -> list[Path]:
        """Staging directories julian left behind."""
        return sorted(self.cache.glob(".partial-*")) if self.cache.is_dir() else []


def _declare(root: Path, *, repo: str, revision: str) -> None:
    """Append the ``[[dataset]]`` entry a fetch resolves through."""
    path = root / "RESEARCH.toml"
    current = path.read_text(encoding="utf-8")
    path.write_text(
        current.rstrip("\n")
        + "\n\n[[dataset]]\n"
        + f'id = "raw"\nrepo = "{repo}"\nrole = "captured"\n'
        + f'revision = "{revision}"\nvisibility = "public"\n',
        encoding="utf-8",
        newline="\n",
    )


def _git_init(root: Path) -> None:
    """A real local git repository, so the sandbox diff covers ``.git/``."""
    git = GIT
    assert git is not None, "git is required to build the sandbox"
    identity = {
        "GIT_AUTHOR_NAME": "Sandbox",
        "GIT_AUTHOR_EMAIL": "sandbox@example.test",
        "GIT_COMMITTER_NAME": "Sandbox",
        "GIT_COMMITTER_EMAIL": "sandbox@example.test",
    }
    environment = {**os.environ, **identity}
    for argv in (
        [git, "init", "-q"],
        [git, "add", "-A"],
        [git, "commit", "-q", "-m", "sandbox"],
    ):
        subprocess.run(
            argv, cwd=root, capture_output=True, check=True, env=environment
        )


def _sandbox(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    *,
    repo: str = REPO,
    revision: str = COMMIT,
    members: dict[str, bytes] | None = None,
    pin: str = PIN,
) -> Sandbox:
    """Build the sandbox, declare the dataset and record the pin on it."""
    root = tmp_path / "sandbox"
    study = root / "study"
    shutil.copytree(FIXTURE, study)
    home = root / "datahome"
    home.mkdir()
    sibling = root / "sibling"
    sibling.mkdir()
    (sibling / "notes.txt").write_text(
        "a sibling directory julian must not touch\n", encoding="utf-8"
    )
    monkeypatch.setenv("JULIAN_DATA_HOME", str(home))

    _declare(study, repo=repo, revision=revision)

    payloads = dict(members or {MEMBER: PAYLOAD})
    seed = tmp_path / "seed"
    for relative, payload in payloads.items():
        target = seed / relative
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(payload)
    diagnostics = pins.add(
        study,
        pin,
        list(payloads),
        dataset="raw",
        data_root=seed,
        fidelity="1 s bars",
    )
    assert diagnostics == [], diagnostics

    if GIT is not None:
        _git_init(study)
    monkeypatch.chdir(study)
    return Sandbox(root=root, study=study, home=home, payloads=payloads)


@pytest.fixture()
def sandbox(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Sandbox:
    return _sandbox(tmp_path, monkeypatch)


# --- the ledger ------------------------------------------------------------


class Ledger:
    """Every argv the invocation executes, with a fake downloader behind it."""

    def __init__(
        self, payloads: dict[str, bytes], *, code: int = 0
    ) -> None:
        self.payloads = payloads
        self.code = code
        self.calls: list[list[str]] = []

    def __call__(self, argv, *args, **kwargs) -> subprocess.CompletedProcess:
        call = [str(item) for item in argv]
        self.calls.append(call)
        if call[:2] == ["hf", "download"]:
            if self.code != 0:
                return subprocess.CompletedProcess(call, self.code, "", "downloader failed")
            local = Path(call[call.index("--local-dir") + 1])
            local.mkdir(parents=True, exist_ok=True)
            for relative, payload in self.payloads.items():
                target = local / relative
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_bytes(payload)
            # `hf` keeps its own metadata under the local dir; emulate it so a
            # stray hidden path can never enter a pin digest.
            metadata = local / ".cache" / "huggingface" / "download"
            metadata.parent.mkdir(parents=True, exist_ok=True)
            metadata.write_text("metadata\n", encoding="utf-8")
        return subprocess.CompletedProcess(call, 0, "", "")

    @property
    def downloader(self) -> list[list[str]]:
        return [call for call in self.calls if call[:1] == ["hf"]]

    @property
    def remote(self) -> list[list[str]]:
        """Every call that could move bytes off this machine."""
        return [
            call
            for call in self.calls
            if call[:1] == ["hf"]
            or any(word in call for word in ("clone", "upload", "push"))
        ]


def _install(
    monkeypatch: pytest.MonkeyPatch,
    payloads: dict[str, bytes],
    *,
    code: int = 0,
) -> Ledger:
    """Wrap ``subprocess.run`` for the whole invocation, as S19 requires."""
    fake = Ledger(payloads, code=code)
    monkeypatch.setattr(subprocess, "run", fake)
    return fake


@pytest.fixture()
def ledger(monkeypatch: pytest.MonkeyPatch, sandbox: Sandbox) -> Ledger:
    return _install(monkeypatch, sandbox.payloads)


@pytest.fixture()
def no_network(monkeypatch: pytest.MonkeyPatch):
    """Fail the test if any code path opens a socket."""

    def boom(*args, **kwargs):
        raise AssertionError("a socket was opened: S19 paths must stay offline")

    monkeypatch.setattr(socket.socket, "connect", boom)
    monkeypatch.setattr(socket.socket, "connect_ex", boom)
    monkeypatch.setattr(socket, "create_connection", boom)


# --- reading the run -------------------------------------------------------


def _run(*argv, input: str | None = None):
    """Drive the CLI from the sandbox study (the fixture chdir'd there)."""
    return CliRunner().invoke(main, [str(item) for item in argv], input=input)


def _stderr(result) -> str:
    return result.stderr if result.stderr is not None else result.output


def _text(result) -> str:
    return (result.output or "") + (_stderr(result) or "")


def _snapshot(root: Path) -> dict[str, tuple[str, int, int, bool]]:
    """Every path under ``root``: digest, mode, ``mtime_ns`` and dir-ness (S19)."""
    found: dict[str, tuple[str, int, int, bool]] = {}
    for path in [root, *sorted(root.rglob("*"))]:
        stat = path.lstat()
        directory = path.is_dir() and not path.is_symlink()
        digest = ""
        if path.is_file() and not path.is_symlink():
            digest = hashlib.sha256(path.read_bytes()).hexdigest()
        found[path.relative_to(root).as_posix()] = (
            digest,
            stat.st_mode,
            stat.st_mtime_ns,
            directory,
        )
    return found


def _changed(
    before: dict[str, tuple[str, int, int, bool]],
    after: dict[str, tuple[str, int, int, bool]],
) -> set[str]:
    keys = set(before) | set(after)
    return {key for key in keys if before.get(key) != after.get(key)}


def _outside(
    changed: set[str],
    before: dict[str, tuple[str, int, int, bool]],
    after: dict[str, tuple[str, int, int, bool]],
    allowed: tuple[str, ...] = ALLOWED,
) -> list[str]:
    """Changed paths that are not under an allowed prefix.

    A directory's ``mtime_ns`` moves whenever a child is created, and the child
    is its own snapshot entry — so an mtime-only change on a directory that
    exists in both snapshots with the same mode writes no byte and is not a
    perimeter breach. Every file's digest, mode and mtime must still match, and
    a directory that appears, vanishes or changes mode is still a change.
    """
    outside: list[str] = []
    for path in sorted(changed):
        if any(path == prefix.rstrip("/") or path.startswith(prefix) for prefix in allowed):
            continue
        old, new = before.get(path), after.get(path)
        if old and new and old[3] and new[3] and old[:2] == new[:2]:
            continue
        outside.append(path)
    return outside


def _real(
    before: dict[str, tuple[str, int, int, bool]],
    after: dict[str, tuple[str, int, int, bool]],
) -> list[str]:
    """Every path whose bytes, mode or file mtime really changed."""
    return _outside(_changed(before, after), before, after, allowed=())


# --- preflight -------------------------------------------------------------


def test_dry_run_opens_no_socket_and_prints_the_preflight(
    sandbox: Sandbox, ledger: Ledger, no_network
) -> None:
    before = _snapshot(sandbox.root)

    result = _run("data", "fetch", "raw", "--dry-run")

    assert result.exit_code == 0, _text(result)
    assert ledger.calls == []
    text = _text(result)
    for needle in ("members:", "bytes:", "free disk:", "destination:", "dry run"):
        assert needle in text, f"the preflight does not print {needle!r}:\n{text}"
    assert MEMBER in text
    assert COMMIT in text
    assert _changed(before, _snapshot(sandbox.root)) == set()


def test_the_disk_guard_refuses_before_any_consent(
    sandbox: Sandbox, ledger: Ledger, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(
        shutil, "disk_usage", lambda path: types.SimpleNamespace(total=1, used=0, free=1)
    )

    result = _run("data", "fetch", "raw", "--yes")

    assert result.exit_code == 2, _text(result)
    assert "DS.DISK" in _stderr(result)
    assert ledger.calls == []


# --- consent ---------------------------------------------------------------


def test_non_interactive_without_yes_exits_2_naming_yes_and_writes_nothing(
    sandbox: Sandbox, ledger: Ledger, no_network
) -> None:
    before = _snapshot(sandbox.root)

    result = _run("data", "fetch", "raw")

    assert result.exit_code == 2, _text(result)
    assert "DS.CONSENT_REQUIRED" in _stderr(result)
    assert "--yes" in _stderr(result)
    assert ledger.calls == []
    assert _changed(before, _snapshot(sandbox.root)) == set()


def test_the_prompt_consents_and_pulls_once(
    sandbox: Sandbox, ledger: Ledger, monkeypatch: pytest.MonkeyPatch, no_network
) -> None:
    monkeypatch.setattr(materialise, "_stdin_is_tty", lambda: True)

    result = _run("data", "fetch", "raw", input="y\n")

    assert result.exit_code == 0, _text(result)
    assert "Download " in result.output and "[y/N]" in result.output
    assert sandbox.consent().is_file(), "a grant must be recorded, create-exclusive"
    assert len(ledger.calls) == 1, ledger.calls
    argv = ledger.calls[0]
    assert argv[:2] == ["hf", "download"]
    assert argv[2] == f"{OWNER}/{NAME}"
    assert COMMIT in argv and "--repo-type" in argv and "dataset" in argv
    assert MEMBER in argv
    landed = sandbox.destination / MEMBER
    assert landed.read_bytes() == PAYLOAD
    assert landed.stat().st_mode & 0o777 == 0o444, "verified bytes stay read-only"


def test_the_prompt_refusal_fetches_nothing(
    sandbox: Sandbox, ledger: Ledger, monkeypatch: pytest.MonkeyPatch, no_network
) -> None:
    monkeypatch.setattr(materialise, "_stdin_is_tty", lambda: True)
    before = _snapshot(sandbox.root)

    result = _run("data", "fetch", "raw", input="n\n")

    assert result.exit_code == 2, _text(result)
    assert "DS.CONSENT_REQUIRED" in _stderr(result)
    assert ledger.calls == []
    assert not sandbox.consent().exists()
    assert _changed(before, _snapshot(sandbox.root)) == set()


def test_a_standing_grant_skips_the_prompt(
    sandbox: Sandbox, ledger: Ledger, no_network
) -> None:
    grant = sandbox.consent()
    grant.parent.mkdir(parents=True)
    grant.write_text("grant\n", encoding="utf-8")

    result = _run("data", "fetch", "raw")

    assert result.exit_code == 0, _text(result)
    assert "Download " not in result.output
    assert len(ledger.calls) == 1


# --- the perimeter ---------------------------------------------------------


def test_the_sandbox_diff_after_a_successful_fetch(
    sandbox: Sandbox, ledger: Ledger, no_network
) -> None:
    manifest = (sandbox.study / "RESEARCH.toml").read_bytes()
    before = _snapshot(sandbox.root)

    result = _run("data", "fetch", "raw", "--yes")

    after = _snapshot(sandbox.root)
    changed = _changed(before, after)

    assert result.exit_code == 0, _text(result)
    assert changed, "the fetch wrote nothing at all"
    assert _outside(changed, before, after) == [], "a fetch wrote outside the data home"
    assert [path for path in _real(before, after) if path.startswith("study/")] == []
    assert (sandbox.study / "RESEARCH.toml").read_bytes() == manifest
    assert (sandbox.destination / MEMBER).read_bytes() == PAYLOAD

    # The ledger: one downloader argv, `download` only, nothing that publishes.
    assert len(ledger.calls) == 1, ledger.calls
    assert ledger.calls[0][:2] == ["hf", "download"]
    assert all("upload" not in call and "create" not in call for call in ledger.calls)
    assert ledger.remote == ledger.calls


def test_the_sandbox_diff_on_the_failure_path(
    sandbox: Sandbox, monkeypatch: pytest.MonkeyPatch, no_network
) -> None:
    ledger = _install(monkeypatch, sandbox.payloads, code=1)
    before = _snapshot(sandbox.root)

    result = _run("data", "fetch", "raw", "--yes")

    after = _snapshot(sandbox.root)
    changed = _changed(before, after)

    assert result.exit_code == 2, _text(result)
    assert "DS.FETCH_FAILED" in _stderr(result)
    assert _outside(changed, before, after) == [], "a failed fetch wrote outside the data home"
    assert [path for path in _real(before, after) if path.startswith("study/")] == []
    assert not sandbox.destination.exists(), "nothing may land in the dataset root"
    staging = sandbox.staging()
    assert len(staging) == 1, "the staging directory is left in place"
    assert str(staging[0]) in _stderr(result), "the staging directory is named"
    assert len(ledger.calls) == 1


def test_a_digest_mismatch_leaves_the_staging_directory_and_names_it(
    sandbox: Sandbox, monkeypatch: pytest.MonkeyPatch, no_network
) -> None:
    ledger = _install(monkeypatch, {MEMBER: b"not the pinned bytes\n"})

    result = _run("data", "fetch", "raw", "--yes")

    assert result.exit_code == 2, _text(result)
    assert "PIN.MISMATCH" in _stderr(result)
    assert not sandbox.destination.exists(), "a mismatch must not land"
    staging = sandbox.staging()
    assert len(staging) == 1
    assert str(staging[0]) in _stderr(result)
    assert (staging[0] / MEMBER).read_bytes() == b"not the pinned bytes\n"
    assert len(ledger.calls) == 1


def test_the_second_run_is_idempotent_and_opens_no_socket(
    sandbox: Sandbox, ledger: Ledger, no_network
) -> None:
    first = _run("data", "fetch", "raw", "--yes")
    assert first.exit_code == 0, _text(first)
    ledger.calls.clear()
    before = _snapshot(sandbox.root)

    second = _run("data", "fetch", "raw")

    assert second.exit_code == 0, _text(second)
    assert ledger.calls == [], "a present, matching dataset must not be pulled again"
    assert "already present" in second.output
    assert _changed(before, _snapshot(sandbox.root)) == set()


# --- staging and the lost rename ------------------------------------------


def test_a_lost_rename_verifies_the_winner_and_keeps_its_bytes(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, no_network
) -> None:
    payloads = {
        "tape/bars-1s.csv": PAYLOAD,
        "tape/bars-5s.csv": b"time,mid\n00:00:05,100.5\n",
    }
    sandbox = _sandbox(tmp_path, monkeypatch, members=payloads)
    ledger = _install(monkeypatch, payloads)

    # Another process landed one member between our preflight and our rename.
    winner = sandbox.destination / "tape/bars-1s.csv"
    winner.parent.mkdir(parents=True)
    winner.write_bytes(PAYLOAD)

    result = _run("data", "fetch", "raw", "--yes")

    assert result.exit_code == 0, _text(result)
    assert "another process landed" in result.output
    assert winner.read_bytes() == PAYLOAD
    assert (sandbox.destination / "tape/bars-5s.csv").read_bytes() == payloads[
        "tape/bars-5s.csv"
    ]
    assert sandbox.staging() == []
    assert len(ledger.calls) == 1


def test_a_corrupt_winner_is_reported_and_never_overwritten(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, no_network
) -> None:
    payloads = {
        "tape/bars-1s.csv": PAYLOAD,
        "tape/bars-5s.csv": b"time,mid\n00:00:05,100.5\n",
    }
    sandbox = _sandbox(tmp_path, monkeypatch, members=payloads)
    ledger = _install(monkeypatch, payloads)

    corrupt = b"corrupt bytes from another process\n"
    winner = sandbox.destination / "tape/bars-1s.csv"
    winner.parent.mkdir(parents=True)
    winner.write_bytes(corrupt)

    result = _run("data", "fetch", "raw", "--yes")

    assert result.exit_code == 2, _text(result)
    assert "PIN.MISMATCH" in _stderr(result)
    assert winner.read_bytes() == corrupt, "a winner is verified, never replaced"
    assert sandbox.staging(), "the staging directory is left in place"
    assert len(ledger.calls) == 1


# --- refusals --------------------------------------------------------------


def test_a_github_identity_reports_fetch_not_supported(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, no_network
) -> None:
    sandbox = _sandbox(tmp_path, monkeypatch, repo="github:owner/res-marbles-towhee")
    ledger = _install(monkeypatch, sandbox.payloads)

    result = _run("data", "fetch", "raw", "--yes")

    assert result.exit_code == 2, _text(result)
    assert "DS.FETCH_UNSUPPORTED" in _stderr(result)
    assert "data adopt" in _stderr(result)
    assert ledger.calls == []


def test_a_label_revision_is_refused_because_the_cache_is_keyed_by_commit(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, no_network
) -> None:
    sandbox = _sandbox(tmp_path, monkeypatch, revision="main")
    ledger = _install(monkeypatch, sandbox.payloads)

    result = _run("data", "fetch", "raw", "--yes")

    assert result.exit_code == 2, _text(result)
    assert "DS.REVISION_UNRECORDED" in _stderr(result)
    assert ledger.calls == []


def test_naming_no_dataset_and_no_all_is_a_usage_error(
    sandbox: Sandbox, ledger: Ledger
) -> None:
    result = _run("data", "fetch")

    assert result.exit_code == 2, _text(result)
    assert "DS.FETCH" in _stderr(result)
    assert "usage" in _stderr(result)
    assert ledger.calls == []


def test_all_and_ids_together_is_refused(sandbox: Sandbox, ledger: Ledger) -> None:
    result = _run("data", "fetch", "raw", "--all")

    assert result.exit_code == 2, _text(result)
    assert "DS.FETCH" in _stderr(result)
    assert ledger.calls == []


def test_the_study_itself_is_not_a_dataset_to_fetch(
    sandbox: Sandbox, ledger: Ledger
) -> None:
    result = _run("data", "fetch", "self", "--yes")

    assert result.exit_code == 2, _text(result)
    assert "DS.FETCH_UNSUPPORTED" in _stderr(result)
    assert ledger.calls == []


# --- no other verb fetches (R14.6) ----------------------------------------


@pytest.mark.parametrize(
    "argv",
    [
        ("check",),
        ("doctor",),
        ("data", "status"),
        ("pin", "verify", PIN),
    ],
    ids=["check", "doctor", "status", "pin-verify"],
)
def test_no_verb_other_than_data_fetches(
    sandbox: Sandbox, ledger: Ledger, no_network, argv: tuple[str, ...]
) -> None:
    before = _snapshot(sandbox.root)

    result = _run(*argv)

    assert "PIN.LOCAL_ABSENT" in _text(result), _text(result)
    assert result.exit_code in (0, 2)
    assert ledger.remote == [], "no verb other than `data` may fetch or clone"
    assert [path for path in _changed(before, _snapshot(sandbox.root)) if path.startswith("study/")] == []


# --- the destination override ---------------------------------------------


def test_into_places_the_bytes_at_the_given_root(
    sandbox: Sandbox, ledger: Ledger, no_network
) -> None:
    other = sandbox.root / "other"

    result = _run("data", "fetch", "raw", "--yes", "--into", str(other))

    assert result.exit_code == 0, _text(result)
    assert (other / COMMIT / MEMBER).read_bytes() == PAYLOAD
    assert not sandbox.cache.exists(), "--into must not also write the cache"
    assert len(ledger.calls) == 1


def test_all_dry_run_covers_every_declared_dataset(
    sandbox: Sandbox, ledger: Ledger, no_network
) -> None:
    result = _run("data", "fetch", "--all", "--dry-run")

    assert result.exit_code == 0, _text(result)
    assert "raw" in result.output
    assert ledger.calls == []
