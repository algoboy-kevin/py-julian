"""Finding and Verdict authoring: the flags, ``verdict accept`` and the TODO rules.

``new finding`` and ``new verdict`` fill the fields their flags name instead of
leaving the template's TODO behind; ``verdict accept`` records the outcome and
judges the prospective acceptance through the same engine ``julian check``
prints; ``check`` refuses an attested Finding, or an accepted Verdict and the
Findings it cites, still holding a placeholder, and an outcome outside
accept / refute / inconclusive (R5, R6).
"""

from __future__ import annotations

import json
import shutil
import tomllib
from pathlib import Path

import pytest
from click.testing import CliRunner

from julian import claims, hashing, manifest, validate
from julian.cli import main
from julian.model import VERDICT_OUTCOMES, Verdict

FIXTURE = Path(__file__).resolve().parent / "fixtures" / "conformance_repo"
RUN_IDS = ("R_CONF_1", "R_EXP_1", "R_VER_1")
DEPENDENCY = "github:owner/res-004-mev@r3"


@pytest.fixture()
def runner() -> CliRunner:
    return CliRunner()


@pytest.fixture(autouse=True)
def isolated_home(tmp_path_factory, monkeypatch: pytest.MonkeyPatch) -> Path:
    """A private ``$HOME``, so no real catalogue decides the minted id."""
    home = tmp_path_factory.mktemp("home")
    monkeypatch.setenv("HOME", str(home))
    return home


def _stderr(result) -> str:
    return result.stderr if result.stderr is not None else result.output


def _init(runner: CliRunner, target: Path, slug: str = "marbles-towhee"):
    return runner.invoke(
        main, ["init", slug, "--dir", str(target), "--host", "github", "--no-git"]
    )


def _copy(tmp_path: Path) -> Path:
    """A fresh copy of the conformance fixture; the original is read-only."""
    repo = tmp_path / "repo"
    shutil.copytree(FIXTURE, repo)
    return repo


def _doc(repo: Path):
    document, problems = manifest.load(repo / "RESEARCH.toml")
    assert document is not None, problems
    return document


def _save(repo: Path, document) -> None:
    manifest.dump(document, repo / "RESEARCH.toml")


def _row(document, kind: str, key: str, value: str):
    for entry in document.get(kind, []) or []:
        if str(entry.get(key)).strip() == value:
            return entry
    raise AssertionError(f"no [[{kind}]] with {key} = {value!r}")


def _codes(diagnostics) -> list[str]:
    return [diagnostic.code for diagnostic in diagnostics]


def _subjects(diagnostics, code: str) -> list[str]:
    return sorted(
        diagnostic.subject for diagnostic in diagnostics if diagnostic.code == code
    )


def _hints(diagnostics, code: str) -> str:
    return " ".join(
        f"{diagnostic.subject} {diagnostic.hint}"
        for diagnostic in diagnostics
        if diagnostic.code == code
    )


def _entry(repo: Path, kind: str, ident: str) -> dict:
    parsed = tomllib.loads((repo / "RESEARCH.toml").read_text(encoding="utf-8"))
    for entry in parsed.get(kind, []):
        if entry.get("id") == ident:
            return entry
    raise AssertionError(f"no [[{kind}]] entry {ident!r}")


def _proposed(repo: Path, **changes) -> None:
    """Turn the fixture's accepted V1 back into a proposed Verdict to accept again."""
    document = _doc(repo)
    verdict = _row(document, "verdict", "id", "V1")
    verdict["state"] = "proposed"
    for key, value in changes.items():
        verdict[key] = value
    _save(repo, document)


# --- fact builders for the pure rules --------------------------------------


def _manifest() -> dict:
    return tomllib.loads((FIXTURE / "RESEARCH.toml").read_text(encoding="utf-8"))


def _runs() -> dict:
    return {
        run_id: tomllib.loads(
            (FIXTURE / "runs" / run_id / "manifest.toml").read_text(encoding="utf-8")
        )
        for run_id in RUN_IDS
    }


def _facts(**overrides) -> validate.Facts:
    document = _manifest()
    defaults = {
        "manifest": document,
        "runs": _runs(),
        "probe_states": {probe["id"]: probe["state"] for probe in document["probe"]},
        "pin_checks": {entry["name"]: validate.PIN_MATCH for entry in document["data"]},
        "dependency_checks": {DEPENDENCY: validate.PIN_MATCH},
        "protocols": {
            "C1@rev2": json.loads(
                (FIXTURE / "notes" / "protocol-c1-rev2.json").read_text(encoding="utf-8")
            )
        },
        "readme": (FIXTURE / "README.md").read_text(encoding="utf-8"),
        "handover": dict(document.get("handover") or {}),
        "manifest_digests": {
            run_id: hashing.sha256_file(FIXTURE / "runs" / run_id / "manifest.toml")[0]
            for run_id in RUN_IDS
        },
        "output_durability": {},
        "files": tuple(
            sorted(
                path.relative_to(FIXTURE).as_posix()
                for path in FIXTURE.rglob("*")
                if path.is_file()
            )
        ),
        "now": None,
    }
    defaults.update(overrides)
    return validate.Facts(**defaults)


def _errors(diagnostics) -> list:
    return [diagnostic for diagnostic in diagnostics if diagnostic.is_error]


# --- (a) `new finding` and `new verdict` take their fields from flags -------


def test_new_finding_writes_the_run_claim_and_tier_it_is_given(
    runner: CliRunner, tmp_path: Path, monkeypatch
) -> None:
    target = tmp_path / "authoring"
    assert _init(runner, target).exit_code == 0
    monkeypatch.chdir(target)

    result = runner.invoke(
        main,
        [
            "new",
            "finding",
            "--title",
            "NetEdge is positive at delta 15 on xyz_PURRDAT",
            "--run",
            "R2",
            "--claim",
            "C1@rev2",
            "--tier",
            "direct",
        ],
    )

    assert result.exit_code == 0, _stderr(result)
    entry = _entry(target, "finding", "F1")
    assert entry["run"] == "R2"
    assert entry["claim"] == "C1@rev2"
    assert entry["tier"] == "direct"
    assert entry["statement"] == "NetEdge is positive at delta 15 on xyz_PURRDAT"
    assert entry["state"] == "provisional"
    assert "TODO" not in json.dumps(entry)


def test_new_finding_without_flags_still_marks_the_placeholders(
    runner: CliRunner, tmp_path: Path, monkeypatch
) -> None:
    target = tmp_path / "authoring"
    assert _init(runner, target).exit_code == 0
    monkeypatch.chdir(target)

    result = runner.invoke(main, ["new", "finding", "--title", "a result"])

    assert result.exit_code == 0, _stderr(result)
    entry = _entry(target, "finding", "F1")
    assert entry["run"] == "TODO: run id"
    assert entry["claim"] == "TODO: C1@rev1"
    assert entry["tier"] == "proxy"


def test_new_verdict_writes_the_claim_findings_outcome_and_tier(
    runner: CliRunner, tmp_path: Path, monkeypatch
) -> None:
    target = tmp_path / "authoring"
    assert _init(runner, target).exit_code == 0
    monkeypatch.chdir(target)

    result = runner.invoke(
        main,
        [
            "new",
            "verdict",
            "--title",
            "C1@rev2 is refuted",
            "--claim",
            "C1@rev2",
            "--findings",
            "F1,F2",
            "--findings",
            "F3",
            "--outcome",
            "refute",
            "--tier",
            "direct",
        ],
    )

    assert result.exit_code == 0, _stderr(result)
    entry = _entry(target, "verdict", "V1")
    assert entry["claim"] == "C1@rev2"
    assert entry["findings"] == ["F1", "F2", "F3"]
    assert entry["outcome"] == "refute"
    assert entry["tier"] == "direct"
    assert entry["state"] == "proposed"
    assert entry["establishes"] == "C1@rev2 is refuted"


def test_new_verdict_without_flags_writes_an_empty_outcome_and_no_findings(
    runner: CliRunner, tmp_path: Path, monkeypatch
) -> None:
    target = tmp_path / "authoring"
    assert _init(runner, target).exit_code == 0
    monkeypatch.chdir(target)

    result = runner.invoke(main, ["new", "verdict"])

    assert result.exit_code == 0, _stderr(result)
    entry = _entry(target, "verdict", "V1")
    assert entry["outcome"] == ""
    assert entry["findings"] == []
    assert entry["claim"] == "TODO: C1@rev1"
    assert entry["does_not_establish"].startswith("TODO:")


def test_the_outcome_flag_offers_exactly_the_three_outcomes(runner: CliRunner) -> None:
    result = runner.invoke(main, ["verdict", "accept", "--help"])

    assert result.exit_code == 0
    assert "[accept|refute|inconclusive]" in result.output
    assert list(VERDICT_OUTCOMES) == ["accept", "refute", "inconclusive"]


def test_new_verdict_records_a_past_tense_outcome_in_its_canonical_form(
    runner: CliRunner, tmp_path: Path, monkeypatch
) -> None:
    target = tmp_path / "authoring"
    assert _init(runner, target).exit_code == 0
    monkeypatch.chdir(target)

    result = runner.invoke(
        main, ["new", "verdict", "--claim", "C1@rev2", "--outcome", "refuted"]
    )

    assert result.exit_code == 0, _stderr(result)
    assert _entry(target, "verdict", "V1")["outcome"] == "refute"


def test_new_verdict_refuses_an_outcome_outside_the_enum(
    runner: CliRunner, tmp_path: Path, monkeypatch
) -> None:
    target = tmp_path / "authoring"
    assert _init(runner, target).exit_code == 0
    monkeypatch.chdir(target)

    result = runner.invoke(
        main, ["new", "verdict", "--claim", "C1@rev2", "--outcome", "falsified"]
    )

    assert result.exit_code == 2
    assert "not one of accept, refute, inconclusive" in _stderr(result)
    assert tomllib.loads((target / "RESEARCH.toml").read_text()).get("verdict", []) == []


# --- (b) `verdict accept` records the decision ------------------------------


def test_accept_moves_a_proposed_verdict_to_accepted_with_its_outcome(
    tmp_path: Path,
) -> None:
    repo = _copy(tmp_path)
    _proposed(repo)

    diagnostics = claims.verdict_accept(repo, "V1", "refute")

    assert diagnostics == []
    entry = _entry(repo, "verdict", "V1")
    assert entry["state"] == "accepted"
    assert entry["outcome"] == "refute"
    assert _errors(validate.check(repo)) == []


def test_accept_keeps_the_outcome_the_verdict_already_records(tmp_path: Path) -> None:
    repo = _copy(tmp_path)
    _proposed(repo, outcome="inconclusive")

    diagnostics = claims.verdict_accept(repo, "V1")

    assert diagnostics == []
    assert _entry(repo, "verdict", "V1")["outcome"] == "inconclusive"


def test_accept_cli_reports_the_verdict_it_accepted(
    tmp_path: Path, monkeypatch
) -> None:
    repo = _copy(tmp_path)
    _proposed(repo)
    monkeypatch.chdir(repo)

    result = CliRunner().invoke(main, ["verdict", "accept", "V1", "--outcome", "refute"])

    assert result.exit_code == 0, _stderr(result)
    assert result.stdout.strip() == "V1 accepted"


def test_accept_refuses_an_unknown_verdict_and_keeps_the_manifest(
    tmp_path: Path,
) -> None:
    repo = _copy(tmp_path)
    before = (repo / "RESEARCH.toml").read_bytes()

    diagnostics = claims.verdict_accept(repo, "V9", "refute")

    assert _codes(diagnostics) == ["VERDICT.UNKNOWN"]
    assert _subjects(diagnostics, "VERDICT.UNKNOWN") == ["V9"]
    assert (repo / "RESEARCH.toml").read_bytes() == before


def test_accept_refuses_a_verdict_that_is_already_accepted(tmp_path: Path) -> None:
    repo = _copy(tmp_path)
    before = (repo / "RESEARCH.toml").read_bytes()

    diagnostics = claims.verdict_accept(repo, "V1", "refute")

    assert _codes(diagnostics) == ["VERDICT.STATE"]
    assert "accepted" in _hints(diagnostics, "VERDICT.STATE")
    assert (repo / "RESEARCH.toml").read_bytes() == before


def test_accept_refuses_a_superseded_verdict(tmp_path: Path) -> None:
    repo = _copy(tmp_path)
    _proposed(repo, state="superseded")

    diagnostics = claims.verdict_accept(repo, "V1", "refute")

    assert _codes(diagnostics) == ["VERDICT.STATE"]


def test_accept_refuses_when_no_outcome_is_on_record(tmp_path: Path) -> None:
    repo = _copy(tmp_path)
    _proposed(repo)
    before = (repo / "RESEARCH.toml").read_bytes()

    diagnostics = claims.verdict_accept(repo, "V1")

    assert _codes(diagnostics) == ["VERDICT.OUTCOME"]
    assert "--outcome" in _hints(diagnostics, "VERDICT.OUTCOME")
    assert (repo / "RESEARCH.toml").read_bytes() == before


def test_accept_refuses_an_outcome_outside_the_enum(tmp_path: Path) -> None:
    repo = _copy(tmp_path)
    _proposed(repo)

    diagnostics = claims.verdict_accept(repo, "V1", "falsified")

    assert _codes(diagnostics) == ["VERDICT.OUTCOME"]
    assert "accept, refute, inconclusive" in _hints(diagnostics, "VERDICT.OUTCOME")


def test_accept_records_a_past_tense_outcome_in_its_canonical_form(
    tmp_path: Path,
) -> None:
    """The study's hand-edited ``outcome = "refuted"`` is the ``refute`` decision."""
    repo = _copy(tmp_path)
    _proposed(repo)

    diagnostics = claims.verdict_accept(repo, "V1", "refuted")

    assert diagnostics == []
    assert _entry(repo, "verdict", "V1")["outcome"] == "refute"


# --- (c) `verdict accept` refuses what `check` would refuse -----------------


def test_accept_refuses_a_verdict_with_no_non_claims(tmp_path: Path) -> None:
    """R6.1: an accepted Verdict must state what it does not establish."""
    repo = _copy(tmp_path)
    _proposed(repo, does_not_establish="")
    before = (repo / "RESEARCH.toml").read_bytes()

    diagnostics = claims.verdict_accept(repo, "V1", "refute")

    assert _codes(diagnostics) == ["VERDICT.NON_CLAIMS"]
    assert "non-claims" in _hints(diagnostics, "VERDICT.NON_CLAIMS")
    assert (repo / "RESEARCH.toml").read_bytes() == before


def test_accept_refuses_a_placeholder_in_the_verdict_itself(tmp_path: Path) -> None:
    repo = _copy(tmp_path)
    _proposed(repo, does_not_establish="TODO: what the evidence cannot support.")

    diagnostics = claims.verdict_accept(repo, "V1", "refute")

    assert _codes(diagnostics) == ["VERDICT.TODO"]
    assert "does_not_establish" in _hints(diagnostics, "VERDICT.TODO")


def test_accept_refuses_a_cited_finding_that_still_holds_a_placeholder(
    tmp_path: Path,
) -> None:
    repo = _copy(tmp_path)
    _proposed(repo)
    document = _doc(repo)
    _row(document, "finding", "id", "F1")["claim"] = "TODO: C1@rev1"
    _save(repo, document)

    diagnostics = claims.verdict_accept(repo, "V1", "refute")

    assert _codes(diagnostics) == ["FINDING.TODO", "VERDICT.TODO"]
    assert "F1" in _hints(diagnostics, "VERDICT.TODO")
    assert "claim" in _hints(diagnostics, "VERDICT.TODO")


def test_accept_refuses_a_cited_finding_whose_run_is_invalidated(
    tmp_path: Path,
) -> None:
    """R5.2: a Verdict cannot be accepted over a Finding its run no longer supports."""
    repo = _copy(tmp_path)
    _proposed(repo)
    record = repo / "runs" / "R_CONF_1" / "manifest.toml"
    record.write_text(
        record.read_text(encoding="utf-8").replace(
            'state = "verified"', 'state = "invalidated"'
        ),
        encoding="utf-8",
    )

    diagnostics = claims.verdict_accept(repo, "V1", "refute")

    assert _codes(diagnostics) == ["FINDING.ORPHAN"]
    assert _subjects(diagnostics, "FINDING.ORPHAN") == ["F1"]
    assert _entry(repo, "verdict", "V1")["state"] == "proposed"


def test_accept_refuses_a_verdict_above_its_weakest_cited_finding(
    tmp_path: Path,
) -> None:
    repo = _copy(tmp_path)
    _proposed(repo, tier="direct")

    diagnostics = claims.verdict_accept(repo, "V1", "refute")

    assert _codes(diagnostics) == ["VERDICT.TIER"]
    assert "proxy" in _hints(diagnostics, "VERDICT.TIER")


def test_accept_refuses_a_cited_finding_that_is_not_recorded(tmp_path: Path) -> None:
    repo = _copy(tmp_path)
    _proposed(repo, findings=["F9"])

    diagnostics = claims.verdict_accept(repo, "V1", "refute")

    assert _codes(diagnostics) == ["VERDICT.TIER"]
    assert "F9" in _hints(diagnostics, "VERDICT.TIER")


def test_accept_refuses_a_verdict_citing_nothing_unless_inconclusive(
    tmp_path: Path,
) -> None:
    repo = _copy(tmp_path)
    _proposed(repo, findings=[])

    diagnostics = claims.verdict_accept(repo, "V1", "refute")

    assert _codes(diagnostics) == ["VERDICT.NO_FINDING"]
    assert _subjects(diagnostics, "VERDICT.NO_FINDING") == ["V1"]


def test_accept_allows_an_inconclusive_verdict_with_no_finding_at_proxy(
    tmp_path: Path,
) -> None:
    repo = _copy(tmp_path)
    _proposed(repo, findings=[])

    diagnostics = claims.verdict_accept(repo, "V1", "inconclusive")

    assert diagnostics == []
    assert _entry(repo, "verdict", "V1")["outcome"] == "inconclusive"
    assert _errors(validate.check(repo)) == []


def test_accept_refuses_a_verdict_facing_an_open_blocking_review(
    tmp_path: Path,
) -> None:
    repo = _copy(tmp_path)
    _proposed(repo)
    document = _doc(repo)
    _row(document, "review", "id", "RV1")["severity"] = "high"
    _row(document, "review", "id", "RV1")["state"] = "open"
    _row(document, "review", "id", "RV1")["subject"] = "V1"
    _save(repo, document)

    diagnostics = claims.verdict_accept(repo, "V1", "refute")

    assert _codes(diagnostics) == ["REVIEW.BLOCKING"]
    assert _subjects(diagnostics, "REVIEW.BLOCKING") == ["V1"]
    assert _entry(repo, "verdict", "V1")["state"] == "proposed"


def test_accept_ignores_an_unrelated_object_failing_check(tmp_path: Path) -> None:
    repo = _copy(tmp_path)
    _proposed(repo)
    document = _doc(repo)
    _row(document, "data", "name", "tape_1s")["verified"] = False
    _save(repo, document)

    diagnostics = claims.verdict_accept(repo, "V1", "refute")

    assert diagnostics == []
    assert "PIN.REMOTE_UNVERIFIABLE" in _codes(validate.check(repo))


# --- (d) `check` refuses placeholders and a bad outcome ---------------------


def test_check_refuses_an_attested_finding_holding_a_placeholder() -> None:
    document = _manifest()
    finding = document["finding"][0]
    finding["state"] = "attested"
    finding["claim"] = "TODO: C1@rev1"

    diagnostics = _errors(validate.evaluate(_facts(manifest=document)))

    assert _subjects(diagnostics, "FINDING.TODO") == ["F1"]
    assert "claim" in _hints(diagnostics, "FINDING.TODO")


def test_check_does_not_refuse_a_provisional_finding_holding_a_placeholder() -> None:
    document = _manifest()
    finding = document["finding"][0]
    finding["state"] = "provisional"
    finding["run"] = "R_CONF_1"

    diagnostics = _errors(validate.evaluate(_facts(manifest=document)))

    assert _subjects(diagnostics, "FINDING.TODO") == []


def test_check_refuses_an_accepted_verdict_holding_a_placeholder() -> None:
    document = _manifest()
    document["verdict"][0]["does_not_establish"] = (
        "TODO: what the evidence cannot support."
    )

    diagnostics = _errors(validate.evaluate(_facts(manifest=document)))

    assert _subjects(diagnostics, "VERDICT.TODO") == ["V1"]
    assert "does_not_establish" in _hints(diagnostics, "VERDICT.TODO")


def test_check_refuses_an_accepted_verdict_citing_a_placeholder_finding() -> None:
    document = _manifest()
    document["finding"][0]["statement"] = "TODO"

    diagnostics = _errors(validate.evaluate(_facts(manifest=document)))

    assert _subjects(diagnostics, "VERDICT.TODO") == ["V1"]
    assert "F1" in _hints(diagnostics, "VERDICT.TODO")
    assert "statement" in _hints(diagnostics, "VERDICT.TODO")


def test_check_does_not_refuse_a_proposed_verdict_holding_a_placeholder() -> None:
    document = _manifest()
    verdict = document["verdict"][0]
    verdict["state"] = "proposed"
    verdict["establishes"] = "TODO"

    diagnostics = _errors(validate.evaluate(_facts(manifest=document)))

    assert _subjects(diagnostics, "VERDICT.TODO") == []


def test_check_refuses_an_outcome_outside_the_enum() -> None:
    document = _manifest()
    document["verdict"][0]["outcome"] = "falsified"

    diagnostics = _errors(validate.evaluate(_facts(manifest=document)))

    assert _subjects(diagnostics, "VERDICT.OUTCOME") == ["V1"]
    assert "accept, refute, inconclusive" in _hints(diagnostics, "VERDICT.OUTCOME")


def test_check_reads_a_past_tense_outcome_as_its_canonical_decision() -> None:
    document = _manifest()
    document["verdict"][0]["outcome"] = "refuted"

    diagnostics = _errors(validate.evaluate(_facts(manifest=document)))

    assert diagnostics == []


def test_check_accepts_a_recorded_outcome() -> None:
    document = _manifest()
    document["verdict"][0]["outcome"] = "refute"

    diagnostics = _errors(validate.evaluate(_facts(manifest=document)))

    assert diagnostics == []


def test_an_untyped_conclusion_key_no_longer_stands_in_for_the_outcome() -> None:
    document = _manifest()
    verdict = document["verdict"][0]
    verdict["findings"] = []
    verdict["tier"] = "proxy"
    verdict["conclusion"] = "inconclusive"

    diagnostics = _errors(validate.evaluate(_facts(manifest=document)))

    assert _subjects(diagnostics, "VERDICT.NO_FINDING") == ["V1"]


def test_a_check_clean_repository_records_its_outcome_first_class() -> None:
    document = _manifest()
    document["verdict"][0]["outcome"] = "accept"

    diagnostics = _errors(validate.evaluate(_facts(manifest=document)))

    assert diagnostics == []


# --- (e) the Verdict view carries the outcome -------------------------------


def test_the_verdict_view_carries_the_outcome() -> None:
    view = Verdict.from_table(
        {
            "id": "V1",
            "claim": "C1@rev2",
            "state": "accepted",
            "outcome": "refute",
            "tier": "proxy",
            "establishes": "edge is not there",
            "does_not_establish": "net of fees",
            "findings": ["F1"],
        }
    )

    assert view.outcome == "refute"
    assert view.to_table()["outcome"] == "refute"
