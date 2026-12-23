"""``julian handover touch`` and the ``DOC.HANDOVER_STALE`` hint (PRD §6.3, §8, §9).

The conformance fixture's ``[handover]`` is stale on purpose, so every test here
starts from a ``tmp_path`` copy: either the pristine one (stale, unpublishable)
or one whose table was deleted to stand in for a repository that never
registered its state document. The freshness rule is the one
:func:`julian.readme.handover_freshness` states, so the verb is proved against
the same call the release gate makes.
"""

from __future__ import annotations

import datetime as _dt
import re
import shutil
from pathlib import Path

import pytest
from click.testing import CliRunner

from julian import handover, manifest, readme, release
from julian.cli import main

FIXTURE = Path(__file__).resolve().parent / "fixtures" / "conformance_repo"

STAMP = re.compile(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z$")

NEWEST_RUN_MOMENT = "2026-11-21T08:15:00+00:00"


def _copy(tmp_path: Path) -> Path:
    repo = tmp_path / "repo"
    shutil.copytree(FIXTURE, repo)
    return repo


def _doc(repo: Path):
    document, problems = manifest.load(repo / "RESEARCH.toml")
    assert document is not None, problems
    return document


def _drop_handover_table(repo: Path) -> None:
    """Remove the whole ``[handover]`` table from the manifest's text."""
    path = repo / "RESEARCH.toml"
    text = path.read_text(encoding="utf-8")
    start = text.index("[handover]")
    end = text.index("[tags]")
    path.write_text(text[:start] + text[end:], encoding="utf-8", newline="\n")


def _add_release(repo: Path, release_id: str, at: str) -> None:
    """Declare one older, superseded Release so ``at`` ordering has a second entry."""
    document = _doc(repo)
    manifest.array_of_tables(document, "release").append(
        {
            "id": release_id,
            "at": at,
            "claims": ["C1@rev2"],
            "artifact": f"hf:owner/res-001-tape-queue/releases/{release_id}.json",
            "manifests": {},
            "readme_sha256": "0" * 64,
            "state": "superseded",
        }
    )
    manifest.dump(document, repo / "RESEARCH.toml")


def _codes(diagnostics) -> list[str]:
    return [diagnostic.code for diagnostic in diagnostics]


def _stderr(result) -> str:
    return result.stderr if result.stderr is not None else result.output


def test_touch_records_now_and_the_latest_release(tmp_path: Path) -> None:
    """The fixture becomes fresh: ``updated`` is a UTC instant, ``fresh_against`` the latest Release."""
    repo = _copy(tmp_path)
    before = _dt.datetime.now(_dt.timezone.utc) - _dt.timedelta(seconds=1)

    record, diagnostics = handover.touch(repo)

    assert diagnostics == []
    assert record["fresh_against"] == "REL1"
    assert STAMP.match(record["updated"]), record["updated"]
    written = _dt.datetime.strptime(record["updated"], handover.STAMP_FORMAT).replace(
        tzinfo=_dt.timezone.utc
    )
    assert written >= before
    table = _doc(repo)["handover"]
    assert str(table["updated"]) == record["updated"]
    assert str(table["fresh_against"]) == "REL1"
    assert str(table["state"]) == "current"
    assert str(table["document"]) == "DOC1"
    assert _doc(repo)["document"][0]["state"] == "current"


def test_touch_makes_the_pristine_fixture_publishable(tmp_path: Path) -> None:
    """The issue's own workflow: the stale handover is the only refusal, so touch clears the gate."""
    repo = _copy(tmp_path)
    assert _codes(release.publish(repo, "r1")[1]) == ["DOC.HANDOVER_STALE"]

    record, diagnostics = handover.touch(repo)

    assert record and diagnostics == []
    artifact, publish_diagnostics = release.publish(repo, "r1")
    assert (artifact, publish_diagnostics) == ("releases/r1.json", [])


def test_touch_defaults_to_the_newest_release_by_date(tmp_path: Path) -> None:
    """``fresh_against`` is the Release with the newest ``at``, not the last one listed."""
    repo = _copy(tmp_path)
    _add_release(repo, "REL0", "2026-11-01")

    record, diagnostics = handover.touch(repo)

    assert diagnostics == []
    assert record["fresh_against"] == "REL1"


def test_touch_honours_an_explicit_against(tmp_path: Path) -> None:
    repo = _copy(tmp_path)

    record, diagnostics = handover.touch(repo, against="REL1")

    assert diagnostics == []
    assert record["fresh_against"] == "REL1"
    assert str(_doc(repo)["handover"]["fresh_against"]) == "REL1"


def test_touch_warns_when_against_is_not_the_latest_release(tmp_path: Path) -> None:
    """The verb records what it was asked and says the gate will still refuse."""
    repo = _copy(tmp_path)
    _add_release(repo, "REL0", "2026-11-01")

    record, diagnostics = handover.touch(repo, against="REL0")

    assert record["fresh_against"] == "REL0"
    assert _codes(diagnostics) == ["DOC.HANDOVER_STALE"]
    assert all(not diagnostic.is_error for diagnostic in diagnostics)
    assert "REL1" in diagnostics[0].hint


def test_touch_refuses_an_against_the_manifest_does_not_declare(tmp_path: Path) -> None:
    repo = _copy(tmp_path)
    before = (repo / "RESEARCH.toml").read_bytes()

    record, diagnostics = handover.touch(repo, against="REL9")

    assert record == {}
    assert _codes(diagnostics) == ["HANDOVER.UNKNOWN_RELEASE"]
    assert diagnostics[0].is_error
    assert "REL1" in diagnostics[0].hint
    assert (repo / "RESEARCH.toml").read_bytes() == before


def test_touch_creates_the_table_when_it_is_absent(tmp_path: Path) -> None:
    """A repository that never registered its state document gets the table, not a refusal."""
    repo = _copy(tmp_path)
    _drop_handover_table(repo)
    assert _codes(readme.handover_freshness(repo, _doc(repo), "")) == ["DOC.HANDOVER_STALE"]

    record, diagnostics = handover.touch(repo)

    assert record and diagnostics == []
    table = _doc(repo)["handover"]
    assert str(table["document"]) == "DOC1"
    assert str(table["fresh_against"]) == "REL1"
    assert str(table["state"]) == "current"
    assert readme.handover_freshness(repo, _doc(repo), "") == []


def test_touch_leaves_the_note_and_every_other_file_alone(tmp_path: Path) -> None:
    repo = _copy(tmp_path)
    before = {
        path.relative_to(repo): path.read_bytes()
        for path in repo.rglob("*")
        if path.is_file()
    }

    handover.touch(repo)

    after = {
        path.relative_to(repo): path.read_bytes()
        for path in repo.rglob("*")
        if path.is_file()
    }
    assert {key for key in before if before[key] != after[key]} == {
        Path("RESEARCH.toml")
    }
    assert (repo / "notes" / "HANDOVER.md").read_bytes() == before[
        Path("notes/HANDOVER.md")
    ]


def test_touch_refuses_a_manifest_the_shape_rules_reject(tmp_path: Path) -> None:
    repo = _copy(tmp_path)
    path = repo / "RESEARCH.toml"
    path.write_text(
        path.read_text(encoding="utf-8").replace("schema   = 3", "schema   = 2", 1),
        encoding="utf-8",
        newline="\n",
    )
    before = path.read_bytes()

    record, diagnostics = handover.touch(repo)

    assert record == {}
    assert "MANIFEST.SCHEMA" in _codes(diagnostics)
    assert path.read_bytes() == before


def test_touch_warns_when_a_run_is_recorded_after_its_own_clock(tmp_path: Path) -> None:
    """A run dated in the future cannot be postdated by this clock: the verb says so."""
    repo = _copy(tmp_path)
    run_manifest = repo / "runs" / "R_VER_1" / "manifest.toml"
    run_manifest.write_text(
        run_manifest.read_text(encoding="utf-8").replace(
            'recorded = "2026-11-21T08:15Z"', 'recorded = "2099-01-01T00:00:00Z"'
        ),
        encoding="utf-8",
        newline="\n",
    )

    record, diagnostics = handover.touch(repo)

    assert record["fresh_against"] == "REL1"
    assert _codes(diagnostics) == ["DOC.HANDOVER_STALE"]
    assert all(not diagnostic.is_error for diagnostic in diagnostics)
    assert "R_VER_1" in diagnostics[0].hint


def test_the_stale_hint_names_the_newest_run_moment_and_the_expected_release(
    tmp_path: Path,
) -> None:
    repo = _copy(tmp_path)

    diagnostics = readme.handover_freshness(repo, _doc(repo), "")

    assert _codes(diagnostics) == ["DOC.HANDOVER_STALE"]
    hint = diagnostics[0].hint
    assert f'fresh_against = "REL1"' in hint
    assert f"updated after R_VER_1 (recorded {NEWEST_RUN_MOMENT})" in hint
    assert "julian handover touch" in hint


def test_the_missing_table_hint_names_what_to_record(tmp_path: Path) -> None:
    repo = _copy(tmp_path)
    _drop_handover_table(repo)

    diagnostics = readme.handover_freshness(repo, _doc(repo), "")

    assert _codes(diagnostics) == ["DOC.HANDOVER_STALE"]
    hint = diagnostics[0].hint
    assert "no [handover] table" in hint
    assert 'fresh_against = "REL1"' in hint
    assert f"updated after R_VER_1 (recorded {NEWEST_RUN_MOMENT})" in hint


def test_doctor_reports_the_same_hint_as_the_readme_rule(tmp_path: Path) -> None:
    """``doctor`` and the release gate compose the advice from one helper."""
    from julian import validate

    repo = _copy(tmp_path)
    facts, problems = validate.load_facts(repo)
    assert problems == [] and facts is not None
    doctor_hint = next(
        diagnostic.hint
        for diagnostic in validate.doctor(facts)
        if diagnostic.code == "DOC.HANDOVER_STALE"
    )

    assert doctor_hint == readme.handover_freshness(repo, _doc(repo), "")[0].hint


def test_cli_handover_touch_prints_the_record_and_exits_zero(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    repo = _copy(tmp_path)
    monkeypatch.chdir(repo)

    result = CliRunner().invoke(main, ["handover", "touch"])

    assert result.exit_code == 0, _stderr(result)
    updated = str(_doc(repo)["handover"]["updated"])
    assert STAMP.match(updated), updated
    assert result.stdout.strip() == f"handover: updated {updated}, fresh_against REL1"


def test_cli_handover_touch_refuses_an_unknown_release_on_stderr(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    repo = _copy(tmp_path)
    monkeypatch.chdir(repo)

    result = CliRunner().invoke(main, ["handover", "touch", "--against", "REL9"])

    assert result.exit_code == 2
    assert "HANDOVER.UNKNOWN_RELEASE" in _stderr(result)
    assert result.stdout == ""


def test_cli_handover_requires_a_subcommand(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    repo = _copy(tmp_path)
    monkeypatch.chdir(repo)

    result = CliRunner().invoke(main, ["handover"])

    assert result.exit_code == 2
    assert "handover: a subcommand is required: touch" in _stderr(result)


def test_cli_handover_touch_warns_but_exits_zero_when_the_moment_cannot_be_fresh(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    repo = _copy(tmp_path)
    run_manifest = repo / "runs" / "R_VER_1" / "manifest.toml"
    run_manifest.write_text(
        run_manifest.read_text(encoding="utf-8").replace(
            'recorded = "2026-11-21T08:15Z"', 'recorded = "2099-01-01T00:00:00Z"'
        ),
        encoding="utf-8",
        newline="\n",
    )
    monkeypatch.chdir(repo)

    result = CliRunner().invoke(main, ["handover", "touch"])

    assert result.exit_code == 0, _stderr(result)
    assert "DOC.HANDOVER_STALE" in result.stdout
