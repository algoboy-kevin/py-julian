"""The wired verbs: ``run record|verify``, ``check``, ``doctor`` and ``gate``.

Every test copies ``tests/fixtures/conformance_repo`` under ``tmp_path``, changes
the one thing under test and drives the CLI through :class:`click.testing.CliRunner`
with the copy as the working directory. Nothing here touches the network, git or
the real fixture, and the exit codes asserted are the PRD §9 contract.
"""

from __future__ import annotations

import json
import shutil
import tomllib
from pathlib import Path

import pytest
from click.testing import CliRunner

from julian import pins
from julian.cli import main

FIXTURE = Path(__file__).resolve().parent / "fixtures" / "conformance_repo"


def _codes(diagnostics) -> list[str]:
    return [diagnostic.code for diagnostic in diagnostics]


@pytest.fixture()
def repo(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """A throw-away copy of the conformance fixture, as the working directory."""
    root = tmp_path / "repo"
    shutil.copytree(FIXTURE, root)
    monkeypatch.chdir(root)
    return root


def _run(*argv: str):
    return CliRunner().invoke(main, list(argv))


def _stderr(result) -> str:
    """Click 8.2+ keeps stderr separate; older releases mix it into ``output``."""
    return result.stderr if result.stderr is not None else result.output


def _replace(path: Path, old: str, new: str) -> None:
    """Replace one occurrence of ``old`` in ``path``; fail loudly when absent."""
    text = path.read_text(encoding="utf-8")
    assert old in text, f"{old!r} not in {path}"
    path.write_text(text.replace(old, new, 1), encoding="utf-8", newline="\n")


def _run_manifest(root: Path, run_id: str) -> Path:
    return root / "runs" / run_id / "manifest.toml"


def _digest(path: Path) -> bytes:
    return path.read_bytes()


# --- check -----------------------------------------------------------------


def test_check_is_clean_on_an_untouched_copy(repo: Path) -> None:
    result = _run("check")

    assert result.exit_code == 0, result.output
    assert result.output.strip() == ""
    assert _stderr(result).strip() == ""


def test_check_fails_on_a_confirmatory_run_from_a_dirty_tree(repo: Path) -> None:
    _replace(_run_manifest(repo, "R_CONF_1"), 'tree = "clean"', 'tree = "dirty"')

    result = _run("check")

    assert result.exit_code == 2
    assert "RUN.DIRTY_TREE R_CONF_1:" in result.output


def test_check_json_counts_match_the_printed_diagnostics(repo: Path) -> None:
    _replace(_run_manifest(repo, "R_CONF_1"), 'tree = "clean"', 'tree = "dirty"')
    (repo / "notes" / "README.md").write_text("# second front page\n", encoding="utf-8")

    plain = _run("check")
    machine = _run("check", "--json")

    assert plain.exit_code == machine.exit_code == 2
    payload = json.loads(machine.output)
    warning_lines = plain.stdout.splitlines()
    error_lines = _stderr(plain).splitlines()
    printed = [line for line in warning_lines + error_lines if line.strip()]

    assert payload["ok"] is False
    assert payload["errors"] == len(error_lines)
    assert payload["warnings"] == len(warning_lines)
    assert payload["errors"] >= 1
    assert payload["errors"] + payload["warnings"] == len(payload["diagnostics"])
    assert payload["errors"] == sum(
        1 for entry in payload["diagnostics"] if entry["severity"] == "error"
    )
    assert {"code", "severity", "subject", "hint"} == set(payload["diagnostics"][0])
    codes = {entry["code"] for entry in payload["diagnostics"]}
    assert "RUN.DIRTY_TREE" in codes
    assert len(printed) == len(payload["diagnostics"])
    for entry in payload["diagnostics"]:
        assert any(
            entry["code"] in line and entry["subject"] in line for line in printed
        ), entry


# --- check: a member manifest that contradicts the pin record --------------


def _day_capture(repo: Path, day_manifest: dict) -> Path:
    """Add a collection pin whose members include one source day manifest."""
    day = repo / "data" / "day_capture"
    day.mkdir()
    (day / "day-2026-10-08.csv").write_bytes(b"ts,px\n1,100\n")
    (day / "day-2026-10-08.json").write_text(json.dumps(day_manifest), encoding="utf-8")
    assert pins.add(repo, "day_capture", ["data/day_capture"]) == []
    return repo.parent / "gaps.json"


def test_check_warns_when_a_member_manifest_declares_gaps_while_the_pin_is_complete(
    repo: Path,
) -> None:
    gaps_file = _day_capture(
        repo,
        {
            "channel": "l2Book",
            "complete": False,
            "gaps": [
                {"channel": "l2Book", "start_ns": 1791457765142324520, "end_ns": 1791457765613306305}
            ],
        },
    )

    result = _run("check")

    assert result.exit_code == 0, result.output
    assert "PIN.SOURCE_INCOMPLETE day_capture:" in result.output
    assert "day-2026-10-08.json" in result.output
    assert "1 gap" in result.output

    gaps_file.write_text(
        json.dumps(
            [
                {
                    "channel": "l2Book",
                    "kind": "feed_disconnect",
                    "start_ns": 1791457765142324520,
                    "end_ns": 1791457765613306305,
                }
            ]
        ),
        encoding="utf-8",
    )
    assert _codes(pins.record_gaps(repo, "day_capture", gaps_file)) == ["PIN.GAPS_RECORDED"]

    after = _run("check")
    assert after.exit_code == 0, after.output
    assert "PIN.SOURCE_INCOMPLETE" not in after.output


def test_check_ignores_a_member_json_that_declares_no_gaps_and_is_complete(
    repo: Path,
) -> None:
    _day_capture(repo, {"channel": "l2Book", "complete": True, "gaps": []})

    result = _run("check")

    assert result.exit_code == 0, result.output
    assert "PIN.SOURCE_INCOMPLETE" not in result.output


def test_check_warns_when_a_member_manifest_says_incomplete_without_listing_gaps(
    repo: Path,
) -> None:
    _day_capture(repo, {"channel": "l2Book", "complete": False, "gaps": []})

    result = _run("check")

    assert result.exit_code == 0, result.output
    assert "PIN.SOURCE_INCOMPLETE day_capture:" in result.output
    assert "complete = false" in result.output


# --- doctor ----------------------------------------------------------------


def test_doctor_warns_but_passes_on_an_unverified_pin_and_a_second_readme(
    repo: Path,
) -> None:
    (repo / "notes" / "README.md").write_text("# second front page\n", encoding="utf-8")

    result = _run("doctor")

    assert result.exit_code == 0, result.output
    assert "DOCTOR.SINGLE_COPY legacy_feed:" in result.output
    assert "README.DUPLICATE notes/README.md:" in result.output
    assert "pins: 3 recorded; 1 unverified (legacy_feed)" in result.output
    assert "runs: 3 recorded; oldest R_EXP_1," in result.output
    assert "readme: stage concluded" in result.output
    assert "handover:" in result.output


def test_doctor_fails_when_a_confirmatory_run_has_no_manifest(repo: Path) -> None:
    _run_manifest(repo, "R_CONF_1").unlink()

    result = _run("doctor")

    assert result.exit_code == 2
    assert "RUN.NO_MANIFEST R_CONF_1:" in result.output


def test_doctor_json_reports_the_same_verdict(repo: Path) -> None:
    _run_manifest(repo, "R_CONF_1").unlink()

    result = _run("doctor", "--json")

    assert result.exit_code == 2
    payload = json.loads(result.output)
    assert payload["ok"] is False
    assert "RUN.NO_MANIFEST" in {entry["code"] for entry in payload["diagnostics"]}
    assert payload["facts"]["runs"]["count"] == 2
    assert payload["facts"]["readme"]["stage"] == "concluded"


# --- gate ----------------------------------------------------------------


def test_gate_release_names_the_unverified_pin_while_freeze_passes(repo: Path) -> None:
    _replace(repo / "RESEARCH.toml", 'verified   = true', "verified   = false")

    release = _run("gate", "release")
    freeze = _run("gate", "freeze")

    assert release.exit_code == 2
    assert "RELEASE.UNVERIFIED_PIN" in release.output
    assert "tape_raw" in release.output
    assert freeze.exit_code == 0, freeze.output
    assert freeze.output.strip() == "pass"


def test_gate_refuses_a_transition_it_does_not_know(repo: Path) -> None:
    result = _run("gate", "publish")

    assert result.exit_code == 2
    assert "publish" in result.output


# --- run record -----------------------------------------------------------


def _add_run(
    root: Path,
    run_id: str,
    source: str = "R_EXP_1",
    substitutions: tuple[tuple[str, str], ...] = (),
) -> Path:
    """Copy a run manifest under a new id, applying ``substitutions`` in order."""
    target = root / "runs" / run_id / "manifest.toml"
    target.parent.mkdir(parents=True)
    text = _run_manifest(root, source).read_text(encoding="utf-8").replace(source, run_id)
    for old, new in substitutions:
        assert old in text, f"{old!r} not in the copied {source} manifest"
        text = text.replace(old, new, 1)
    target.write_text(text, encoding="utf-8", newline="\n")
    return target


def test_run_record_indexes_a_new_run_dir_idempotently(repo: Path) -> None:
    _add_run(repo, "R_NEW")

    first = _run("run", "record", "runs/R_NEW")
    after_first = _digest(repo / "RESEARCH.toml")
    second = _run("run", "record", "runs/R_NEW")

    assert first.exit_code == 0, first.output
    assert "R_NEW indexed in RESEARCH.toml" in first.output
    assert 'id = "R_NEW"' in (repo / "RESEARCH.toml").read_text(encoding="utf-8")
    assert second.exit_code == 0, second.output
    assert "already indexed" in second.output
    assert _digest(repo / "RESEARCH.toml") == after_first


def test_run_record_defaults_to_the_newest_unindexed_run(repo: Path) -> None:
    _add_run(
        repo,
        "R_NEW",
        substitutions=(('recorded = "2026-11-06T09:30Z"', 'recorded = "2026-11-30T00:00Z"'),),
    )

    result = _run("run", "record")

    assert result.exit_code == 0, result.output
    assert "R_NEW indexed" in result.output
    assert _run("run", "record").exit_code == 2  # nothing left unindexed


def test_run_record_refuses_a_changed_record(repo: Path) -> None:
    manifest = _add_run(repo, "R_NEW")
    assert _run("run", "record", "runs/R_NEW").exit_code == 0
    before = _digest(repo / "RESEARCH.toml")

    _replace(manifest, 'state = "recorded"', 'state = "verified"')
    changed = _run("run", "record", "runs/R_NEW")

    assert changed.exit_code == 2
    assert "RUN.IMMUTABLE R_NEW:" in changed.output
    assert _digest(repo / "RESEARCH.toml") == before


def test_run_record_refuses_a_missing_manifest_and_a_bad_class(repo: Path) -> None:
    missing = _run("run", "record", "runs/R_ABSENT")
    _add_run(repo, "R_ODD", source="R_EXP_1")
    _replace(_run_manifest(repo, "R_ODD"), 'class = "exploratory"', 'class = "pilot"')
    bad_class = _run("run", "record", "runs/R_ODD")

    assert missing.exit_code == 2
    assert "RUN.UNKNOWN" in missing.output
    assert bad_class.exit_code == 2
    assert "RUN.BAD_CLASS R_ODD:" in bad_class.output


def test_run_record_keeps_the_fixture_clean(repo: Path) -> None:
    _add_run(repo, "R_NEW")

    assert _run("run", "record", "runs/R_NEW").exit_code == 0
    checked = _run("check")

    assert checked.exit_code == 0, checked.output


# --- run verify -----------------------------------------------------------


def _verification_run(root: Path, run_id: str) -> Path:
    target = root / "runs" / run_id / "manifest.toml"
    target.parent.mkdir(parents=True)
    text = _run_manifest(root, "R_VER_1").read_text(encoding="utf-8")
    text = text.replace("R_VER_1", run_id).replace(
        'verifies = "R_CONF_1"', 'verifies = ""'
    )
    target.write_text(text, encoding="utf-8", newline="\n")
    return target


def _indexed_verification_run(repo: Path, run_id: str) -> Path:
    """A verification run that is on disk AND indexed, which is the flow.

    ``run verify`` records a LINK in the index, so the run has to be in the index
    first: run.py writes runs/<id>/manifest.toml, ``run record`` mirrors it, and
    only then can a link be established.
    """
    target = _verification_run(repo, run_id)
    recorded = _run("run", "record", run_id)
    assert recorded.exit_code == 0, recorded.output
    return target


def test_run_verify_links_a_verification_run_to_its_confirmatory_source(repo: Path) -> None:
    path = _indexed_verification_run(repo, "R_VER_2")
    record_before = path.read_bytes()

    linked = _run("run", "verify", "R_VER_2", "--verifies", "R_CONF_1")

    assert linked.exit_code == 0, linked.output
    assert "R_VER_2 verifies R_CONF_1" in linked.output
    # A run manifest is the immutable record: linking must not rewrite it, or a
    # Release that recorded its digest would report MANIFEST_DRIFT for a link.
    assert path.read_bytes() == record_before
    research = tomllib.loads((repo / "RESEARCH.toml").read_text(encoding="utf-8"))
    runs = {entry["id"]: entry for entry in research.get("run", [])}
    assert runs["R_VER_2"]["verifies"] == "R_CONF_1"
    # A clean verification run promotes the confirmatory run it re-ran.
    assert runs["R_CONF_1"]["state"] == "verified"
    assert _run("check").exit_code == 0


def test_run_verify_refuses_a_self_reference(repo: Path) -> None:
    _indexed_verification_run(repo, "R_VER_2")

    result = _run("run", "verify", "R_VER_2", "--verifies", "R_VER_2")

    assert result.exit_code == 2
    assert "RUN.VERIFIES R_VER_2:" in result.output


def test_run_verify_refuses_a_second_link(repo: Path) -> None:
    path = _indexed_verification_run(repo, "R_VER_2")
    assert _run("run", "verify", "R_VER_2", "--verifies", "R_CONF_1").exit_code == 0
    record_after_first = path.read_bytes()
    _add_run(repo, "R_CONF_2", source="R_CONF_1")

    second = _run("run", "verify", "R_VER_2", "--verifies", "R_CONF_2")

    assert second.exit_code == 2
    assert "RUN.VERIFIES R_VER_2:" in second.output
    assert path.read_bytes() == record_after_first


def test_run_verify_requires_an_indexed_run(repo: Path) -> None:
    """Linking to a run that was never recorded is refused, naming the reason."""
    _verification_run(repo, "R_VER_2")

    result = _run("run", "verify", "R_VER_2", "--verifies", "R_CONF_1")

    assert result.exit_code == 2
    assert "RUN.UNKNOWN R_VER_2:" in result.output
    assert "julian run record" in result.output


def test_run_verify_requires_a_verification_run_and_a_confirmatory_source(
    repo: Path,
) -> None:
    _verification_run(repo, "R_VER_2")

    not_verification = _run("run", "verify", "R_EXP_1", "--verifies", "R_CONF_1")
    not_confirmatory = _run("run", "verify", "R_VER_2", "--verifies", "R_EXP_1")

    assert not_verification.exit_code == 2
    assert "RUN.BAD_CLASS R_EXP_1:" in not_verification.output
    assert not_confirmatory.exit_code == 2
    assert "RUN.VERIFIES R_VER_2:" in not_confirmatory.output


# --- the surface ----------------------------------------------------------


@pytest.mark.parametrize(
    "argv",
    [
        ("check",),
        ("doctor",),
        ("gate", "freeze"),
        ("run", "record", "runs/R_ABSENT"),
        ("run", "verify", "R_ABSENT", "--verifies", "R_CONF_1"),
    ],
)
def test_each_wired_verb_answers_with_its_documented_code(
    repo: Path, argv: tuple[str, ...]
) -> None:
    result = _run(*argv)

    assert result.exit_code in (0, 2), result.output
    assert "is not implemented yet" not in result.output


def test_the_closed_surface_never_prints_a_stub_message(repo: Path) -> None:
    """Every verb answers with its documented code; none claims to be unwired."""
    surface = (
        ("init", "--help"),
        ("new", "claim", "--help"),
        ("freeze", "--help"),
        ("probe", "--help"),
        ("probe", "confirm", "--help"),
        ("pin", "--help"),
        ("pin", "add", "--help"),
        ("run", "--help"),
        ("run", "record", "--help"),
        ("run", "hash", "--help"),
        ("check", "--help"),
        ("doctor", "--help"),
        ("gate", "freeze", "--help"),
        ("release", "--help"),
        ("retire", "--help"),
        ("reopen", "--help"),
        ("catalog", "--help"),
        ("attach", "--help"),
        ("alias", "--help"),
        ("version", "--help"),
        ("sync",),
    )
    for argv in surface:
        result = _run(*argv)
        assert result.exit_code in (0, 2), (argv, result.output)
        assert "is not implemented yet" not in result.output, argv


# --- run record: the run directory is named by the run id -----------------


def test_run_record_refuses_a_run_directory_not_named_by_its_id(repo: Path) -> None:
    manifest = _add_run(repo, "R_NEW")
    stray = repo / "runs" / "exploratory"
    stray.mkdir()
    manifest.rename(stray / "manifest.toml")

    result = _run("run", "record", "runs/exploratory")

    assert result.exit_code == 2
    assert "RUN.LAYOUT R_NEW:" in result.output
    assert "runs/R_NEW/manifest.toml" in result.output
    assert 'id = "R_NEW"' not in (repo / "RESEARCH.toml").read_text(encoding="utf-8")


def test_run_record_default_refuses_a_misplaced_run_directory(repo: Path) -> None:
    manifest = _add_run(repo, "R_NEW")
    stray = repo / "runs" / "exploratory"
    stray.mkdir()
    manifest.rename(stray / "manifest.toml")

    result = _run("run", "record")

    assert result.exit_code == 2
    assert "RUN.LAYOUT R_NEW:" in result.output
    assert 'id = "R_NEW"' not in (repo / "RESEARCH.toml").read_text(encoding="utf-8")


def test_run_record_refuses_a_manifest_outside_runs(repo: Path) -> None:
    manifest = _add_run(repo, "R_NEW")
    stray = repo / "notes" / "manifest.toml"
    manifest.rename(stray)

    result = _run("run", "record", "notes")

    assert result.exit_code == 2
    assert "RUN.LAYOUT R_NEW:" in result.output
    assert 'id = "R_NEW"' not in (repo / "RESEARCH.toml").read_text(encoding="utf-8")
