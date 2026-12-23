"""Tests for ``julian run hash`` — the provenance fields a run record carries.

The git half runs against a throw-away git repository; the digest half is
checked against the conformance fixture's recorded ``slice_sha256`` and
``outputs_sha256``, so the CLI and the record must agree byte for byte.
"""

from __future__ import annotations

import hashlib
import json
import os
import shutil
import subprocess
import tomllib
from pathlib import Path

import pytest
from click.testing import CliRunner

from julian.cli import main

FIXTURE = Path(__file__).resolve().parent / "fixtures" / "conformance_repo"
GIT = shutil.which("git")
GIT_IDENTITY = {
    "GIT_AUTHOR_NAME": "Hash Test",
    "GIT_AUTHOR_EMAIL": "hash@example.test",
    "GIT_COMMITTER_NAME": "Hash Test",
    "GIT_COMMITTER_EMAIL": "hash@example.test",
}


@pytest.fixture(autouse=True)
def isolated_home(tmp_path_factory, monkeypatch: pytest.MonkeyPatch) -> Path:
    """A private ``$HOME``, so the real catalogue never enters the run."""
    home = tmp_path_factory.mktemp("home")
    monkeypatch.setenv("HOME", str(home))
    return home


def _run(*argv: str):
    return CliRunner().invoke(main, list(argv))


def _stderr(result) -> str:
    return result.stderr if result.stderr is not None else result.output


def _git(root: Path, *args: str) -> str:
    assert GIT is not None, "git is not installed"
    done = subprocess.run(
        [GIT, *args],
        cwd=root,
        capture_output=True,
        text=True,
        check=True,
        env={**os.environ, **GIT_IDENTITY},
    )
    return done.stdout.strip()


@pytest.fixture()
def fixture_repo(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """A copy of the conformance fixture as the working directory, with no git."""
    root = tmp_path / "repo"
    shutil.copytree(FIXTURE, root)
    monkeypatch.chdir(root)
    return root


@pytest.fixture()
def git_repo(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """A committed git repository holding the conformance fixture."""
    if GIT is None:
        pytest.skip("git is not installed")
    root = tmp_path / "repo"
    shutil.copytree(FIXTURE, root)
    _git(root, "init", "-q")
    _git(root, "add", "-A")
    _git(root, "commit", "-q", "-m", "fixture")
    monkeypatch.chdir(root)
    return root


def _manifest(root: Path, run_id: str) -> dict:
    return tomllib.loads(
        (root / "runs" / run_id / "manifest.toml").read_text(encoding="utf-8")
    )


def _lines(result) -> dict[str, str]:
    parsed: dict[str, str] = {}
    for line in result.stdout.splitlines():
        key, _, value = line.partition(" = ")
        parsed[key] = value.strip('"')
    return parsed


# --- git fields -------------------------------------------------------------


def test_run_hash_prints_the_commit_and_a_clean_tree(git_repo: Path) -> None:
    result = _run("run", "hash")

    assert result.exit_code == 0, result.output
    fields = _lines(result)
    assert fields == {"code_rev": _git(git_repo, "rev-parse", "HEAD"), "tree": "clean"}


def test_run_hash_reports_a_dirty_tree(git_repo: Path) -> None:
    (git_repo / "uncommitted.txt").write_text("scratch\n", encoding="utf-8")

    result = _run("run", "hash")

    assert result.exit_code == 0, result.output
    fields = _lines(result)
    assert fields["tree"] == "dirty"
    assert fields["code_rev"] == _git(git_repo, "rev-parse", "HEAD")


def test_run_hash_without_git_reports_unknown(fixture_repo: Path) -> None:
    result = _run("run", "hash")

    assert result.exit_code == 0, result.output
    assert _lines(result) == {"code_rev": "unknown", "tree": "unknown"}


# --- slice digest -----------------------------------------------------------


def test_run_hash_slice_matches_the_fixture_manifest(fixture_repo: Path) -> None:
    recorded = _manifest(fixture_repo, "R_CONF_1")
    slice_file = fixture_repo / "slice.json"
    slice_file.write_text(json.dumps(recorded["slice"]), encoding="utf-8")

    result = _run("run", "hash", "--slice", "slice.json")

    assert result.exit_code == 0, result.output
    assert _lines(result)["slice_sha256"] == recorded["slice_sha256"]


def test_run_hash_slice_ignores_key_order_and_empty_fields(fixture_repo: Path) -> None:
    recorded = _manifest(fixture_repo, "R_CONF_1")
    reordered = {
        "exclusions": recorded["slice"]["exclusions"],
        "seed": recorded["slice"]["seed"],
        "universe": recorded["slice"]["universe"],
        "window": recorded["slice"]["window"],
        "filters": recorded["slice"]["filters"],
    }
    (fixture_repo / "slice.json").write_text(json.dumps(reordered), encoding="utf-8")

    result = _run("run", "hash", "--slice", "slice.json")

    assert result.exit_code == 0, result.output
    assert _lines(result)["slice_sha256"] == recorded["slice_sha256"]


@pytest.mark.parametrize(
    "content,needle",
    [
        ("not json at all", "not valid JSON"),
        ("[1, 2]", "JSON object"),
        ('{"unknown": 1}', "unknown slice keys unknown"),
        ("{}", "names no value"),
        ('{"window": ""}', "names no value"),
    ],
)
def test_run_hash_refuses_a_bad_slice_file(
    fixture_repo: Path, content: str, needle: str
) -> None:
    (fixture_repo / "slice.json").write_text(content, encoding="utf-8")

    result = _run("run", "hash", "--slice", "slice.json")

    assert result.exit_code == 2
    assert result.stdout == ""
    assert "RUN.SLICE slice.json:" in _stderr(result)
    assert needle in _stderr(result)


def test_run_hash_refuses_a_missing_slice_file(fixture_repo: Path) -> None:
    result = _run("run", "hash", "--slice", "absent.json")

    assert result.exit_code == 2
    assert result.stdout == ""
    assert "RUN.SLICE absent.json:" in _stderr(result)


# --- outputs digest ---------------------------------------------------------


def test_run_hash_outputs_file_matches_the_fixture_manifest(fixture_repo: Path) -> None:
    recorded = _manifest(fixture_repo, "R_CONF_1")

    result = _run("run", "hash", "--outputs", "runs/R_CONF_1/outputs/summary.md")

    assert result.exit_code == 0, result.output
    assert _lines(result)["outputs_sha256"] == recorded["outputs_sha256"]


def test_run_hash_outputs_directory_hashes_the_collection_manifest(
    fixture_repo: Path,
) -> None:
    outputs = fixture_repo / "runs" / "R_CONF_1" / "outputs"
    member = outputs / "summary.md"
    member_digest = hashlib.sha256(member.read_bytes()).hexdigest()
    line = f"summary.md\x00{member.stat().st_size}\x00{member_digest}\n"
    expected = hashlib.sha256(line.encode("utf-8")).hexdigest()

    result = _run("run", "hash", "--outputs", "runs/R_CONF_1/outputs")

    assert result.exit_code == 0, result.output
    assert _lines(result)["outputs_sha256"] == expected
    assert expected != member_digest


def test_run_hash_refuses_missing_outputs(fixture_repo: Path) -> None:
    result = _run("run", "hash", "--outputs", "runs/R_CONF_1/outputs/absent.txt")

    assert result.exit_code == 2
    assert result.stdout == ""
    assert "PIN.MISSING" in _stderr(result)


def test_run_hash_writes_nothing(fixture_repo: Path) -> None:
    recorded = _manifest(fixture_repo, "R_CONF_1")
    (fixture_repo / "slice.json").write_text(
        json.dumps(recorded["slice"]), encoding="utf-8"
    )
    before = {
        path.relative_to(fixture_repo).as_posix(): path.read_bytes()
        for path in fixture_repo.rglob("*")
        if path.is_file()
    }

    result = _run(
        "run",
        "hash",
        "--slice",
        "slice.json",
        "--outputs",
        "runs/R_CONF_1/outputs",
    )

    assert result.exit_code == 0, result.output
    after = {
        path.relative_to(fixture_repo).as_posix(): path.read_bytes()
        for path in fixture_repo.rglob("*")
        if path.is_file()
    }
    assert after == before
