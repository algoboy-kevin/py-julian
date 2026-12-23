"""The README stage scaffold verb: ``julian readme [--stage S] [--write]`` (PRD §7).

The skeleton renders the section set of :data:`julian.readme.STAGE_SECTIONS`, so
each stage's skeleton is checked against the stage contract it mirrors. The
verb prints it and writes nothing; ``--write`` is the only path to README.md.
"""

from __future__ import annotations

import tomllib
from pathlib import Path

import pytest
from click.testing import CliRunner

from julian import readme, templates
from julian.cli import main

STAGES = ("exploring", "active", "concluded", "retired")

IDENTITY = {
    "slug": "marbles-towhee",
    "title": "Marbles-Towhee quoting policy",
    "id": "RES-007",
    "created": "2026-12-07",
}


@pytest.fixture()
def runner() -> CliRunner:
    return CliRunner()


@pytest.fixture(autouse=True)
def isolated_home(tmp_path_factory, monkeypatch: pytest.MonkeyPatch) -> Path:
    home = tmp_path_factory.mktemp("home")
    monkeypatch.setenv("HOME", str(home))
    return home


def _stderr(result) -> str:
    return result.stderr if result.stderr is not None else result.output


def _skeleton(
    stage: str,
    host: str = "github",
    existing: str = "",
    identity: dict[str, str] = IDENTITY,
) -> str:
    return templates.stage_readme_text(
        stage=stage,
        host=host,
        existing=existing,
        slug=identity["slug"],
        title=identity["title"],
        res_id=identity["id"],
        created=identity["created"],
    )


def _identity_of(target: Path) -> dict[str, str]:
    with (target / "RESEARCH.toml").open("rb") as handle:
        document = tomllib.load(handle)
    return {
        "slug": document["slug"],
        "title": document["title"],
        "id": document["id"],
        "created": document["created"],
    }


def _repo(
    runner: CliRunner,
    tmp_path: Path,
    *,
    host: str = "github",
    thesis: str = "exploring",
) -> Path:
    target = tmp_path / "study"
    result = runner.invoke(
        main,
        [
            "init",
            IDENTITY["slug"],
            "--dir",
            str(target),
            "--no-git",
            "--host",
            host,
            "--title",
            IDENTITY["title"],
        ],
    )
    assert result.exit_code == 0, result.output
    if thesis != "exploring":
        manifest_path = target / "RESEARCH.toml"
        text = manifest_path.read_text(encoding="utf-8")
        manifest_path.write_text(
            text.replace('thesis   = "exploring"', f'thesis   = "{thesis}"'),
            encoding="utf-8",
        )
    return target


# --- the skeleton ----------------------------------------------------------


@pytest.mark.parametrize("stage", STAGES)
def test_each_stage_skeleton_satisfies_its_own_stage_check(stage: str) -> None:
    text = _skeleton(stage)
    assert readme.stage_check(text, stage) == []
    assert readme.title(text) == IDENTITY["title"]
    sections, diagnostics = readme.parse(text)
    assert diagnostics == []
    assert readme.headings(sections) == list(readme.STAGE_SECTIONS[stage][1:])


def test_pivoted_renders_the_active_skeleton() -> None:
    assert _skeleton("pivoted") == _skeleton("active")
    assert "<!-- julian:readme-stage active -->" in _skeleton("pivoted")


def test_the_exploring_skeleton_is_the_init_template() -> None:
    assert _skeleton("exploring") == templates.readme_text(
        slug=IDENTITY["slug"],
        title=IDENTITY["title"],
        host="github",
        res_id=IDENTITY["id"],
        created=IDENTITY["created"],
    )


@pytest.mark.parametrize("stage", ("concluded", "retired"))
def test_the_concluded_abstract_placeholder_is_refused_until_rewritten(stage: str) -> None:
    diagnostics = readme.abstract_rewritten(_skeleton(stage), stage)
    assert [diagnostic.code for diagnostic in diagnostics] == ["README.ABSTRACT_STALE"]
    assert diagnostics[0].is_error


def test_the_results_placeholder_is_not_a_bullet_but_the_section_still_needs_a_verdict() -> None:
    text = _skeleton("concluded")
    _, clean = readme.results_citations(text, [{"id": "V1", "state": "accepted"}])
    assert clean == []
    _, refused = readme.results_citations(text, [])
    assert [diagnostic.code for diagnostic in refused] == ["README.RESULTS_WITHOUT_VERDICT"]


def test_the_hf_skeleton_carries_the_dataset_card() -> None:
    text = _skeleton("active", host="hf")
    assert text.startswith(
        "---\npretty_name: \"Marbles-Towhee quoting policy\"\ntags:\n"
    )
    assert "  - research\n" in text
    assert "  - marbles-towhee\n" in text


def test_the_github_skeleton_has_no_front_matter() -> None:
    assert not _skeleton("active").startswith("---")


def test_an_existing_front_matter_block_is_kept_verbatim() -> None:
    existing = (
        "---\npretty_name: Old name\ntags:\n  - research\n  - custom\n---\n\n"
        "# Old title\n"
    )
    text = _skeleton("active", host="hf", existing=existing)
    assert text.startswith(
        "---\npretty_name: Old name\ntags:\n  - research\n  - custom\n---\n\n# "
    )
    assert "Old name" in text and "  - custom\n" in text


def test_an_unknown_stage_is_refused() -> None:
    with pytest.raises(templates.ScaffoldError, match="shelved"):
        _skeleton("shelved")


# --- the verb --------------------------------------------------------------


def test_readme_prints_the_stage_skeleton_and_writes_nothing(
    runner: CliRunner, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    target = _repo(runner, tmp_path)
    before = (target / "README.md").read_text(encoding="utf-8")
    monkeypatch.chdir(target)

    result = runner.invoke(main, ["readme", "--stage", "active"])

    assert result.exit_code == 0, result.output
    assert result.stdout == _skeleton("active", identity=_identity_of(target))
    assert (target / "README.md").read_text(encoding="utf-8") == before


def test_readme_defaults_to_the_manifest_thesis(
    runner: CliRunner, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    target = _repo(runner, tmp_path, thesis="active")
    monkeypatch.chdir(target)

    result = runner.invoke(main, ["readme"])

    assert result.exit_code == 0, result.output
    assert result.stdout == _skeleton("active", identity=_identity_of(target))


def test_a_pivoted_thesis_renders_the_active_stage(
    runner: CliRunner, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    target = _repo(runner, tmp_path, thesis="pivoted")
    monkeypatch.chdir(target)

    result = runner.invoke(main, ["readme"])

    assert result.exit_code == 0, result.output
    assert result.stdout == _skeleton("active", identity=_identity_of(target))


def test_write_replaces_the_readme_with_the_stage_skeleton(
    runner: CliRunner, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    target = _repo(runner, tmp_path, thesis="active")
    monkeypatch.chdir(target)

    result = runner.invoke(main, ["readme", "--write"])

    assert result.exit_code == 0, result.output
    assert result.stdout.strip() == "README.md written: stage active"
    assert (target / "README.md").read_text(encoding="utf-8") == _skeleton(
        "active", identity=_identity_of(target)
    )


def test_the_written_skeleton_checks_clean_against_the_stage(
    runner: CliRunner, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    target = _repo(runner, tmp_path, thesis="active")
    monkeypatch.chdir(target)
    written = runner.invoke(main, ["readme", "--write"])
    assert written.exit_code == 0, written.output

    checked = runner.invoke(main, ["check"])

    assert checked.exit_code == 0, checked.output


def test_write_keeps_the_hf_dataset_card(
    runner: CliRunner, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    target = _repo(runner, tmp_path, host="hf", thesis="active")
    before = (target / "README.md").read_text(encoding="utf-8")
    monkeypatch.chdir(target)

    result = runner.invoke(main, ["readme", "--stage", "active", "--write"])

    assert result.exit_code == 0, result.output
    after = (target / "README.md").read_text(encoding="utf-8")
    front = before[: before.index("\n---\n") + len("\n---\n")]
    assert after.startswith(front + "\n# ")
    assert "<!-- julian:readme-stage active -->" in after


def test_readme_outside_a_repository_refuses(
    runner: CliRunner, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.chdir(tmp_path)

    result = runner.invoke(main, ["readme"])

    assert result.exit_code == 2
    assert _stderr(result) == (
        "readme: not a julian repository (no RESEARCH.toml here or above)\n"
    )
    assert result.stdout == ""


def test_an_unknown_stage_option_is_a_usage_error(
    runner: CliRunner, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    target = _repo(runner, tmp_path)
    monkeypatch.chdir(target)

    result = runner.invoke(main, ["readme", "--stage", "shelved"])

    assert result.exit_code == 2
    assert "shelved" in _stderr(result)


def test_an_unknown_manifest_thesis_refuses(
    runner: CliRunner, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    target = _repo(runner, tmp_path)
    manifest_path = target / "RESEARCH.toml"
    manifest_path.write_text(
        manifest_path.read_text(encoding="utf-8").replace(
            'thesis   = "exploring"', 'thesis   = "shelved"'
        ),
        encoding="utf-8",
    )
    monkeypatch.chdir(target)

    result = runner.invoke(main, ["readme"])

    assert result.exit_code == 2
    assert _stderr(result) == (
        "readme: no README stage for 'shelved'; expected one of "
        "exploring, active, pivoted, concluded, retired\n"
    )
    assert result.stdout == ""
