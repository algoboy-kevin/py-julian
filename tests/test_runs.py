"""Tests for :mod:`julian.runs` — the run index and the run staleness rules.

The conformance fixture carries three concluded runs (``R_EXP_1`` exploratory,
``R_CONF_1`` confirmatory verified, ``R_VER_1`` verification naming
``R_CONF_1``), so the untouched copy is the clean baseline: it must produce no
diagnostic at all. Every negative rule is then proved by mutating exactly one
field of one copied manifest, because a rule that cannot be made to fire on a
one-field change is not a rule.

The fixture is copied into ``tmp_path`` (``shutil.copytree`` keeps mtimes, so
they are normalised to "now" before the baseline assertion): the staleness rule
reads the manifest's mtime, and a checkout older than a day would otherwise make
the baseline depend on when the repository was cloned.
"""

from __future__ import annotations

import os
import pathlib
import shutil
import time

import pytest

from julian import runs

FIXTURE = pathlib.Path(__file__).parent / "fixtures" / "conformance_repo"

RUN_IDS = ["R_CONF_1", "R_EXP_1", "R_VER_1"]


def _copy(tmp_path: pathlib.Path, stamp: float | None = None) -> pathlib.Path:
    """Copy the fixture and normalise every run manifest's mtime to ``stamp``."""
    target = tmp_path / "repo"
    shutil.copytree(FIXTURE, target)
    when = time.time() if stamp is None else stamp
    for run_id in runs.discover(target):
        path = runs.run_manifest_path(target, run_id)
        os.utime(path, (when, when))
    return target


def _set(path: pathlib.Path, field: str, literal: str) -> None:
    """Replace one top-level ``field = value`` line of a TOML file."""
    lines = path.read_text(encoding="utf-8").splitlines(keepends=True)
    replaced = False
    output = []
    for line in lines:
        if line.startswith(f"{field} =") or line.startswith(f"{field}="):
            output.append(f"{field} = {literal}\n")
            replaced = True
        else:
            output.append(line)
    assert replaced, f"{field} not found in {path}"
    path.write_text("".join(output), encoding="utf-8")


def _codes(diagnostics) -> list[str]:
    return [diagnostic.code for diagnostic in diagnostics]


# --- discover and index ----------------------------------------------------


def test_discover_returns_the_sorted_run_ids() -> None:
    assert runs.discover(FIXTURE) == RUN_IDS


def test_discover_without_a_runs_directory_is_empty(tmp_path: pathlib.Path) -> None:
    assert runs.discover(tmp_path) == []
    assert runs.discover(tmp_path / "does-not-exist") == []


def test_index_parses_every_manifest() -> None:
    documents, diagnostics = runs.index(FIXTURE)
    assert diagnostics == []
    assert list(documents) == RUN_IDS
    assert documents["R_CONF_1"]["class"] == "confirmatory"
    assert documents["R_CONF_1"]["tree"] == "clean"
    assert documents["R_VER_1"]["verifies"] == "R_CONF_1"


def test_an_unreadable_manifest_is_a_diagnostic_not_an_exception(
    tmp_path: pathlib.Path,
) -> None:
    root = _copy(tmp_path)
    broken = runs.run_manifest_path(root, "R_EXP_1")
    broken.write_text("id = \"R_EXP_1\"\nnot valid toml = = =\n", encoding="utf-8")

    documents, diagnostics = runs.index(root)
    assert "R_EXP_1" not in documents
    assert _codes(diagnostics) == ["MANIFEST.PARSE"]
    assert diagnostics[0].is_error


def test_a_duplicate_run_id_is_a_diagnostic(tmp_path: pathlib.Path) -> None:
    root = _copy(tmp_path)
    twin = root / "runs" / "R_CONF_COPY"
    twin.mkdir()
    (twin / "manifest.toml").write_text(
        (root / "runs" / "R_CONF_1" / "manifest.toml").read_text(encoding="utf-8"),
        encoding="utf-8",
    )
    documents, diagnostics = runs.index(root)
    assert "R_CONF_1" in documents
    assert _codes(diagnostics) == ["MANIFEST.DUPLICATE"]


# --- staleness -------------------------------------------------------------


def test_the_untouched_fixture_emits_no_run_diagnostic(tmp_path: pathlib.Path) -> None:
    root = _copy(tmp_path)
    assert runs.staleness(root) == []


def test_a_recorded_run_with_an_old_manifest_is_stale(tmp_path: pathlib.Path) -> None:
    root = _copy(tmp_path)
    earlier = time.time() - 48 * 3600
    path = runs.run_manifest_path(root, "R_EXP_1")
    os.utime(path, (earlier, earlier))

    diagnostics = runs.staleness(root)
    assert _codes(diagnostics) == ["RUN.STALE"]
    assert diagnostics[0].subject == "R_EXP_1"
    assert diagnostics[0].severity == "warn"


def test_a_recorded_run_inside_the_window_is_not_stale(tmp_path: pathlib.Path) -> None:
    root = _copy(tmp_path)
    earlier = time.time() - 23 * 3600
    path = runs.run_manifest_path(root, "R_VER_1")
    os.utime(path, (earlier, earlier))
    assert runs.staleness(root) == []


def test_the_reference_clock_can_be_injected(tmp_path: pathlib.Path) -> None:
    root = _copy(tmp_path)
    later = time.time() + 25 * 3600
    assert _codes(runs.staleness(root, later)) == ["RUN.STALE", "RUN.STALE"]


def test_a_confirmatory_run_from_a_dirty_tree_is_an_error(tmp_path: pathlib.Path) -> None:
    root = _copy(tmp_path)
    _set(runs.run_manifest_path(root, "R_CONF_1"), "tree", '"dirty"')

    diagnostics = runs.staleness(root)
    assert _codes(diagnostics) == ["RUN.DIRTY_TREE"]
    assert diagnostics[0].subject == "R_CONF_1"
    assert diagnostics[0].is_error


def test_a_confirmatory_run_with_no_claim_is_an_error(tmp_path: pathlib.Path) -> None:
    root = _copy(tmp_path)
    _set(runs.run_manifest_path(root, "R_CONF_1"), "claim", '""')

    diagnostics = runs.staleness(root)
    assert _codes(diagnostics) == ["RUN.NO_CLAIM"]
    assert diagnostics[0].subject == "R_CONF_1"
    assert diagnostics[0].is_error


def test_a_verification_naming_an_unknown_run_is_an_error(tmp_path: pathlib.Path) -> None:
    root = _copy(tmp_path)
    _set(runs.run_manifest_path(root, "R_VER_1"), "verifies", '"R_GHOST"')

    diagnostics = runs.staleness(root)
    assert _codes(diagnostics) == ["RUN.BAD_VERIFIES"]
    assert diagnostics[0].subject == "R_VER_1"
    assert "R_GHOST" in diagnostics[0].hint


def test_a_verification_naming_no_run_is_an_error(tmp_path: pathlib.Path) -> None:
    root = _copy(tmp_path)
    _set(runs.run_manifest_path(root, "R_VER_1"), "verifies", '""')

    diagnostics = runs.staleness(root)
    assert _codes(diagnostics) == ["RUN.BAD_VERIFIES"]
    assert diagnostics[0].is_error
    assert "names no source run" in diagnostics[0].hint


def test_a_failed_run_is_dead(tmp_path: pathlib.Path) -> None:
    root = _copy(tmp_path)
    _set(runs.run_manifest_path(root, "R_EXP_1"), "state", '"failed"')

    diagnostics = runs.staleness(root)
    assert _codes(diagnostics) == ["RUN.DEAD"]
    assert diagnostics[0].subject == "R_EXP_1"
    assert diagnostics[0].severity == "warn"


def test_an_incomplete_run_is_dead(tmp_path: pathlib.Path) -> None:
    root = _copy(tmp_path)
    _set(runs.run_manifest_path(root, "R_CONF_1"), "state", '"incomplete"')

    assert _codes(runs.staleness(root)) == ["RUN.DEAD"]


@pytest.mark.parametrize(
    "field,literal,code",
    [
        ("tree", '"dirty"', "RUN.DIRTY_TREE"),
        ("claim", '""', "RUN.NO_CLAIM"),
    ],
)
def test_an_exploratory_run_is_not_held_to_the_confirmatory_rules(
    tmp_path: pathlib.Path, field: str, literal: str, code: str
) -> None:
    root = _copy(tmp_path)
    _set(runs.run_manifest_path(root, "R_EXP_1"), field, literal)
    assert code not in _codes(runs.staleness(root))
