"""CLI tests for `julian catalog`, `julian adopt` and `julian alias` (T14, PRD §9/§11).

All tests are offline and isolate ``$HOME`` under ``tmp_path`` so nothing touches
the user's real ``~/.config/julian/repos.toml``.
"""

from __future__ import annotations

import json
import shutil
import tomllib
from pathlib import Path

import pytest
from click.testing import CliRunner

from julian.cli import main

FIXTURE = Path(__file__).resolve().parent / "fixtures" / "conformance_repo"


def _copy(destination: Path) -> Path:
    """Copy the conformance fixture into ``destination`` without altering it."""
    shutil.copytree(FIXTURE, destination)
    return destination


def _restamp(repo: Path, *, slug: str, res_id: str = "RES-001") -> Path:
    """Rewrite ``id`` and ``slug`` in a copied fixture's ``RESEARCH.toml``."""
    path = repo / "RESEARCH.toml"
    text = path.read_text(encoding="utf-8")
    text = text.replace('id       = "RES-001"', f'id       = "{res_id}"', 1)
    text = text.replace('slug     = "tape-queue"', f'slug     = "{slug}"', 1)
    assert f'id       = "{res_id}"' in text and f'slug     = "{slug}"' in text
    path.write_text(text, encoding="utf-8")
    return repo


def _stderr(result) -> str:
    return result.stderr if result.stderr is not None else result.output


def _seed_path(home: Path) -> Path:
    return home / ".config" / "julian" / "repos.toml"


@pytest.fixture()
def runner() -> CliRunner:
    return CliRunner()


@pytest.fixture()
def isolated_home(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    home = tmp_path / "home"
    home.mkdir()
    monkeypatch.setenv("HOME", str(home))
    return home


# --- catalog -----------------------------------------------------------------


def test_catalog_over_two_fixture_copies_prints_two_rows(
    runner: CliRunner, tmp_path: Path, isolated_home: Path
) -> None:
    first = _copy(tmp_path / "first")
    second = _restamp(_copy(tmp_path / "second"), slug="other-study", res_id="RES-002")

    result = runner.invoke(main, ["catalog", str(second), str(first)])

    assert result.exit_code == 0, _stderr(result)
    lines = result.stdout.splitlines()
    data_rows = [line for line in lines if line.startswith("| RES-")]
    assert len(data_rows) == 2
    assert data_rows[0].startswith("| RES-001 | tape-queue |")
    assert data_rows[1].startswith("| RES-002 | other-study |")
    # No timestamps and no absolute paths in rendered catalogue output
    assert str(tmp_path) not in result.stdout
    assert "2026-11-24" not in result.stdout


def test_catalog_defaults_to_seed_config_written_by_adopt(
    runner: CliRunner, tmp_path: Path, isolated_home: Path
) -> None:
    first = _copy(tmp_path / "first")
    second = _restamp(_copy(tmp_path / "second"), slug="second-study", res_id="RES-002")

    assert runner.invoke(main, ["adopt", "--scan", str(first)]).exit_code == 0
    assert runner.invoke(main, ["adopt", str(second), "--scan"]).exit_code == 0

    result = runner.invoke(main, ["catalog"])

    assert result.exit_code == 0, _stderr(result)
    data_rows = [line for line in result.stdout.splitlines() if line.startswith("| RES-")]
    assert len(data_rows) == 2
    assert "RES-001" in data_rows[0] and "tape-queue" in data_rows[0]
    assert "RES-002" in data_rows[1] and "second-study" in data_rows[1]


def test_catalog_id_clash_exits_2_and_names_both_repositories(
    runner: CliRunner, tmp_path: Path, isolated_home: Path
) -> None:
    first = _copy(tmp_path / "first")
    second = _restamp(_copy(tmp_path / "second"), slug="other-study", res_id="RES-001")

    result = runner.invoke(main, ["catalog", str(first), str(second)])

    assert result.exit_code == 2
    err = _stderr(result)
    assert "CATALOG.ID_CLASH" in err
    assert "RES-001" in err
    assert "tape-queue" in err and "other-study" in err
    # Neither repository wins: both rows stay in the derived output
    data_rows = [line for line in result.stdout.splitlines() if line.startswith("| RES-")]
    assert len(data_rows) == 2


def test_catalog_out_and_json_are_deterministic(
    runner: CliRunner, tmp_path: Path, isolated_home: Path
) -> None:
    repo = _copy(tmp_path / "repo")
    out_dir = tmp_path / "out"

    first = runner.invoke(main, ["catalog", "--json", "--out", str(out_dir), str(repo)])
    assert first.exit_code == 0, _stderr(first)
    payload = json.loads(first.stdout)
    assert payload["schema"] == 1
    assert payload["repositories"][0]["id"] == "RES-001"

    before = (out_dir / "index.json").read_bytes(), (out_dir / "INDEX.md").read_bytes()
    (out_dir / "index.json").unlink()
    (out_dir / "INDEX.md").unlink()

    rebuilt = runner.invoke(main, ["catalog", "--out", str(out_dir), str(repo)])
    assert rebuilt.exit_code == 0, _stderr(rebuilt)
    after = (out_dir / "index.json").read_bytes(), (out_dir / "INDEX.md").read_bytes()
    assert after == before


def test_catalog_nonexistent_path_refuses_with_catalog_code(
    runner: CliRunner, tmp_path: Path, isolated_home: Path
) -> None:
    missing = tmp_path / "does-not-exist"
    result = runner.invoke(main, ["catalog", str(missing)])
    assert result.exit_code == 2
    assert "CATALOG.NOT_A_REPO" in _stderr(result)


# --- adopt -------------------------------------------------------------------


def test_adopt_scan_adds_repo_and_is_idempotent_preserving_comments(
    runner: CliRunner, tmp_path: Path, isolated_home: Path
) -> None:
    repo = _copy(tmp_path / "study")
    seed = _seed_path(isolated_home)
    seed.parent.mkdir(parents=True, exist_ok=True)
    seed.write_text("# keep this header comment\n", encoding="utf-8")
    before_manifest = (repo / "RESEARCH.toml").read_bytes()

    first = runner.invoke(main, ["adopt", "--scan", str(repo)])

    assert first.exit_code == 0, _stderr(first)
    assert "RES-001" in first.stdout and "tape-queue" in first.stdout
    assert (repo / "RESEARCH.toml").read_bytes() == before_manifest
    written = seed.read_text(encoding="utf-8")
    assert written.startswith("# keep this header comment\n")
    assert written.count("[repos.") == 1
    parsed = tomllib.loads(written)
    assert parsed["repos"][str(repo.resolve())]["id"] == "RES-001"

    second = runner.invoke(main, ["adopt", "--scan", str(repo)])

    assert second.exit_code == 0, _stderr(second)
    assert "RES-001" in second.stdout and "tape-queue" in second.stdout
    assert seed.read_text(encoding="utf-8") == written


def test_adopt_scan_tree_with_david_workspace_refuses_and_writes_nothing(
    runner: CliRunner, tmp_path: Path, isolated_home: Path
) -> None:
    tree = tmp_path / "tree"
    _copy(tree / "valid-study")
    product = tree / "product-repo"
    product.mkdir(parents=True)
    (product / ".david").mkdir()
    seed = _seed_path(isolated_home)

    result = runner.invoke(main, ["adopt", str(tree), "--scan"])

    assert result.exit_code == 2
    err = _stderr(result)
    assert "CATALOG.DAVID_WORKSPACE" in err
    assert ".david" in err
    assert not seed.exists()


def test_adopt_scan_does_not_invent_id_when_missing(
    runner: CliRunner, tmp_path: Path, isolated_home: Path
) -> None:
    repo = _copy(tmp_path / "missing-id")
    manifest = repo / "RESEARCH.toml"
    manifest.write_text(
        manifest.read_text(encoding="utf-8").replace('id       = "RES-001"\n', ""),
        encoding="utf-8",
    )
    seed = _seed_path(isolated_home)

    result = runner.invoke(main, ["adopt", "--scan", str(repo)])

    assert result.exit_code == 2
    assert "CATALOG.NOT_A_REPO" in _stderr(result)
    assert not seed.exists()


def test_adopt_scan_empty_directory_refuses_not_silent_success(
    runner: CliRunner, tmp_path: Path, isolated_home: Path
) -> None:
    empty = tmp_path / "empty"
    empty.mkdir()
    result = runner.invoke(main, ["adopt", "--scan", str(empty)])
    assert result.exit_code == 2
    assert "CATALOG.NOT_A_REPO" in _stderr(result)


# --- alias -------------------------------------------------------------------


def test_alias_sets_and_rewrites_alias_preserving_comments(
    runner: CliRunner, tmp_path: Path, isolated_home: Path
) -> None:
    repo = _copy(tmp_path / "study")
    seed = _seed_path(isolated_home)
    seed.parent.mkdir(parents=True, exist_ok=True)
    seed.write_text("# seed header comment\n", encoding="utf-8")
    assert runner.invoke(main, ["adopt", "--scan", str(repo)]).exit_code == 0

    # Add an inline comment inside the repos entry to prove comment preservation
    seed.write_text(
        seed.read_text(encoding="utf-8") + "# entry note\n",
        encoding="utf-8",
    )

    first = runner.invoke(main, ["alias", "RES-001", "old-tape"])
    assert first.exit_code == 0, _stderr(first)
    text_after_first = seed.read_text(encoding="utf-8")
    assert "# seed header comment" in text_after_first
    assert "# entry note" in text_after_first
    assert tomllib.loads(text_after_first)["repos"][str(repo.resolve())]["alias"] == "old-tape"

    second = runner.invoke(main, ["alias", "RES-001", "renamed-tape"])
    assert second.exit_code == 0, _stderr(second)
    text_after_second = seed.read_text(encoding="utf-8")
    assert "# seed header comment" in text_after_second
    assert "# entry note" in text_after_second
    assert tomllib.loads(text_after_second)["repos"][str(repo.resolve())]["alias"] == "renamed-tape"


def test_catalog_for_resolves_a_name_the_repository_no_longer_has(
    runner: CliRunner, tmp_path: Path, isolated_home: Path
) -> None:
    """F11's other half: a recorded alias answers for the repository.

    Recording a rename is only useful if a citation naming the old slug still
    lands somewhere. `catalog --for` resolves id, slug or alias, prints the one
    row, and says on stderr that the name is old rather than current.
    """
    repo = _copy(tmp_path / "study")
    assert runner.invoke(main, ["adopt", "--scan", str(repo)]).exit_code == 0
    assert runner.invoke(main, ["alias", "RES-001", "old-tape"]).exit_code == 0

    resolved = runner.invoke(main, ["catalog", "--for", "old-tape"])

    assert resolved.exit_code == 0, _stderr(resolved)
    rows = [line for line in resolved.output.splitlines() if line.startswith("| RES-")]
    assert len(rows) == 1
    assert "RES-001" in rows[0]
    assert "old name for RES-001" in _stderr(resolved)


def test_alias_refuses_a_name_a_live_slug_still_uses(
    runner: CliRunner, tmp_path: Path, isolated_home: Path
) -> None:
    """A rename may not shadow a live slug, so a citation cannot silently move."""
    first = _copy(tmp_path / "first")
    second = _restamp(_copy(tmp_path / "second"), slug="old-tape")
    assert runner.invoke(main, ["adopt", "--scan", str(first)]).exit_code == 0
    assert runner.invoke(main, ["adopt", "--scan", str(second)]).exit_code == 0

    shadowing = runner.invoke(main, ["alias", "RES-001", "old-tape"])

    assert shadowing.exit_code == 2
    assert "CATALOG." in _stderr(shadowing)


def test_catalog_for_an_unknown_name_exits_2(
    runner: CliRunner, tmp_path: Path, isolated_home: Path
) -> None:
    repo = _copy(tmp_path / "study")
    assert runner.invoke(main, ["adopt", "--scan", str(repo)]).exit_code == 0

    missing = runner.invoke(main, ["catalog", "--for", "nobody"])

    assert missing.exit_code == 2
    assert "CATALOG.UNKNOWN" in _stderr(missing)


def test_catalog_json_carries_the_recorded_aliases(
    runner: CliRunner, tmp_path: Path, isolated_home: Path
) -> None:
    repo = _copy(tmp_path / "study")
    assert runner.invoke(main, ["adopt", "--scan", str(repo)]).exit_code == 0
    assert runner.invoke(main, ["alias", "RES-001", "old-tape"]).exit_code == 0

    payload = json.loads(runner.invoke(main, ["catalog", "--json"]).output)

    assert payload["repositories"][0]["aliases"] == ["old-tape"]


def test_alias_refuses_unknown_target_and_duplicate_alias(
    runner: CliRunner, tmp_path: Path, isolated_home: Path
) -> None:
    missing_seed = runner.invoke(main, ["alias", "RES-001", "x"])
    assert missing_seed.exit_code == 2
    assert "CATALOG." in _stderr(missing_seed)

    first = _copy(tmp_path / "first")
    second = _restamp(_copy(tmp_path / "second"), slug="second-study", res_id="RES-002")
    assert runner.invoke(main, ["adopt", "--scan", str(first)]).exit_code == 0
    assert runner.invoke(main, ["adopt", "--scan", str(second)]).exit_code == 0

    unknown = runner.invoke(main, ["alias", "RES-999", "ghost"])
    assert unknown.exit_code == 2
    assert "CATALOG.NOT_A_REPO" in _stderr(unknown)

    assert runner.invoke(main, ["alias", "RES-001", "shared-name"]).exit_code == 0
    dup = runner.invoke(main, ["alias", "RES-002", "shared-name"])
    assert dup.exit_code == 2
    assert "CATALOG.DUPLICATE" in _stderr(dup)

    bad_args = runner.invoke(main, ["alias"])
    assert bad_args.exit_code == 2
    assert "CATALOG." in _stderr(bad_args)
