"""The publication gate, the durability bar and the reopen path (F9, S9).

Every test works on a ``tmp_path`` copy of ``tests/fixtures/conformance_repo``;
the fixture itself is never written. The gate is proved by *changing the input*
so the refusal is the only thing that can produce the diagnostic: an unverified
pin, a local-only output, an unadjudicated Claim, a drifted run manifest, a
README at the active stage, a blocking Review and a stale Handover each get a
copy of their own and each names its own code.

RFAS coverage (R6.1, R6.2, R7.1, R7.2, R8.1, R8.2) is marked on the tests that
make it provable; the PR body quotes the assertion lines.
"""

from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path

import pytest
from click.testing import CliRunner

from julian import manifest, readme, release, validate
from julian.cli import main

#: The concluded conformance repository (valid, and deliberately stale in places).
FIXTURE = Path(__file__).resolve().parent / "fixtures" / "conformance_repo"

#: F1's output digest as the fixture records it — the one a Release must see
#: declared durable when the caller speaks about durability at all.
F1_OUTPUT = "8da7af05b42f26dde12bdcf211b987f18d7bb1013a2993bb8375f3b46f9c95d4"


# --- fixtures and helpers ---------------------------------------------------


def _copy(tmp_path: Path) -> Path:
    """A fresh copy of the conformance fixture; the original is read-only."""
    repo = tmp_path / "repo"
    shutil.copytree(FIXTURE, repo)
    return repo


def _doc(repo: Path):
    """The manifest as a writable ``tomlkit`` document, through the seam."""
    document, problems = manifest.load(repo / "RESEARCH.toml")
    assert document is not None, problems
    return document


def _save(repo: Path, document) -> None:
    manifest.dump(document, repo / "RESEARCH.toml")


def _row(document, kind: str, key: str, value: str):
    """The ``[[kind]]`` entry whose ``key`` is ``value``."""
    for entry in document.get(kind, []) or []:
        if str(entry.get(key)).strip() == value:
            return entry
    raise AssertionError(f"no [[{kind}]] with {key} = {value!r}")


def _refresh_handover(repo: Path, against: str = "REL1", updated: str = "2026-11-25") -> None:
    """Make the Handover current against ``against`` (PRD §6.3, §8).

    The fixture is stale on purpose — ``updated = 2026-11-20`` predates
    ``R_VER_1`` — so every publishable copy starts by refreshing it, which is
    exactly what the release gate demands.
    """
    document = _doc(repo)
    manifest.set_value(document, "handover.updated", updated)
    manifest.set_value(document, "handover.fresh_against", against)
    manifest.set_value(document, "handover.state", "current")
    _save(repo, document)


def _publishable(tmp_path: Path) -> Path:
    """A fixture copy a Release may be published from (pins verified, handover current)."""
    repo = _copy(tmp_path)
    _refresh_handover(repo)
    return repo


def _codes(diagnostics) -> list[str]:
    return [diagnostic.code for diagnostic in diagnostics]


def _hints(diagnostics, code: str) -> str:
    return " ".join(
        f"{diagnostic.subject} {diagnostic.hint}"
        for diagnostic in diagnostics
        if diagnostic.code == code
    )


def _make_durable(repo: Path, name: str) -> None:
    """Record a pin as replicated and verified off-host (PRD §10)."""
    document = _doc(repo)
    entry = _row(document, "data", "name", name)
    entry["replicated"] = True
    entry["verified"] = True
    entry["remote"] = f"hf:owner/res-001-tape-queue/data/{name}/"
    _save(repo, document)


def _git(repo: Path, *args: str) -> str:
    """Run one git command in ``repo`` and return its stdout."""
    result = subprocess.run(
        ["git", *args], cwd=repo, capture_output=True, text=True, check=True
    )
    return result.stdout


def _git_commit(repo: Path, message: str) -> None:
    _git(repo, "-c", "user.name=julian test", "-c", "user.email=test@example.invalid",
         "commit", "-q", "-m", message)


# --- (a) the unverified pin -------------------------------------------------


def test_publish_refuses_an_unverified_pin_and_writes_no_artifact(tmp_path: Path) -> None:
    """R7.1: an unverified pin refuses the Release and names the pin."""
    repo = _publishable(tmp_path)
    document = _doc(repo)
    pin = _row(document, "data", "name", "tape_1s")
    pin["verified"] = False  # the bytes are local and match; the remote is not checked
    pin["remote"] = ""
    _save(repo, document)

    artifact, diagnostics = release.publish(repo, "r1")

    assert artifact == ""
    assert "RELEASE.UNVERIFIED_PIN" in _codes(diagnostics)
    assert "tape_1s" in _hints(diagnostics, "RELEASE.UNVERIFIED_PIN")
    assert not (repo / "releases" / "r1.json").exists()
    assert "r1" not in [
        str(entry.get("id")) for entry in _doc(repo).get("release", []) or []
    ]


# --- (b) the publish that succeeds -----------------------------------------


def test_publish_writes_the_artifact_and_records_the_readme_digest(tmp_path: Path) -> None:
    """R6.1: an accepted Verdict with its non-claims is what makes a Release possible."""
    repo = _publishable(tmp_path)

    artifact, diagnostics = release.publish(repo, "r1", durable_outputs=[F1_OUTPUT])

    assert diagnostics == []
    assert artifact == "releases/r1.json"
    target = repo / "releases" / "r1.json"
    assert target.is_file()

    payload = json.loads(target.read_text(encoding="utf-8"))
    expected = readme.digest((repo / "README.md").read_text(encoding="utf-8"))
    assert payload["readme_sha256"] == expected
    assert payload["state"] == "published"
    assert [claim["id"] for claim in payload["claims"]] == ["C1"]
    assert [verdict["id"] for verdict in payload["claims"][0]["verdicts"]] == ["V1"]
    assert payload["claims"][0]["verdicts"][0]["does_not_establish"]
    assert set(payload["manifests"]) == {"R_CONF_1", "R_EXP_1", "R_VER_1"}
    assert {pin["name"] for pin in payload["pins"]} == {"tape_raw", "tape_1s"}

    entry = _row(_doc(repo), "release", "id", "r1")
    assert str(entry["artifact"]) == "releases/r1.json"
    assert str(entry["state"]) == "published"
    assert str(entry["readme_sha256"]) == expected
    assert set(entry["manifests"]) == {"R_CONF_1", "R_EXP_1", "R_VER_1"}


def test_publish_twice_with_identical_bytes_is_a_no_op(tmp_path: Path) -> None:
    """Publishing an id twice with the same bytes writes nothing the second time."""
    repo = _publishable(tmp_path)
    assert release.publish(repo, "r1")[0] == "releases/r1.json"
    before = (repo / "releases" / "r1.json").read_bytes()

    artifact, diagnostics = release.publish(repo, "r1")

    assert (artifact, diagnostics) == ("releases/r1.json", [])
    assert (repo / "releases" / "r1.json").read_bytes() == before
    assert _codes([]) == []
    published = [
        entry for entry in _doc(repo).get("release", []) if str(entry.get("id")) == "r1"
    ]
    assert len(published) == 1, "a republish must not append a second [[release]]"


# --- (c) immutability -------------------------------------------------------


def test_republishing_an_id_with_changed_evidence_is_immutable(tmp_path: Path) -> None:
    """R7.2: a Release is never edited in place; different bytes are RELEASE.IMMUTABLE."""
    repo = _publishable(tmp_path)
    assert release.publish(repo, "r1")[0] == "releases/r1.json"
    before = (repo / "releases" / "r1.json").read_bytes()

    document = _doc(repo)
    claim = _row(document, "claim", "id", "C1")
    claim["statement"] = str(claim["statement"]) + " (rewritten after the fact)"
    _save(repo, document)

    artifact, diagnostics = release.publish(repo, "r1")

    assert artifact == ""
    assert "RELEASE.IMMUTABLE" in _codes(diagnostics)
    assert (repo / "releases" / "r1.json").read_bytes() == before


# --- (d) adjudication and the README stage ---------------------------------


def test_publish_refuses_a_claim_with_no_accepted_verdict(tmp_path: Path) -> None:
    """A Claim whose Verdict is not accepted is refused: the Verdict is the outcome."""
    repo = _publishable(tmp_path)
    document = _doc(repo)
    verdict = _row(document, "verdict", "id", "V1")
    verdict["state"] = "proposed"  # judged? no: proposed is not adjudicated
    _save(repo, document)

    artifact, diagnostics = release.publish(repo, "r1")

    assert artifact == ""
    assert "RELEASE.UNADJUDICATED_CLAIM" in _codes(diagnostics)
    assert "C1@rev2" in _hints(diagnostics, "RELEASE.UNADJUDICATED_CLAIM")
    assert not (repo / "releases" / "r1.json").exists()


def test_publish_refuses_a_verdict_without_its_non_claims(tmp_path: Path) -> None:
    """R6.1: an accepted Verdict that never says what it does not establish is refused."""
    repo = _publishable(tmp_path)
    document = _doc(repo)
    verdict = _row(document, "verdict", "id", "V1")
    verdict["does_not_establish"] = ""
    _save(repo, document)

    artifact, diagnostics = release.publish(repo, "r1")

    assert artifact == ""
    assert "RELEASE.UNADJUDICATED_CLAIM" in _codes(diagnostics)
    assert "C1@rev2" in _hints(diagnostics, "RELEASE.UNADJUDICATED_CLAIM")
    assert "non-claims" in _hints(diagnostics, "RELEASE.UNADJUDICATED_CLAIM")
    assert not (repo / "releases" / "r1.json").exists()


def test_a_falsified_claim_publishes_as_a_completed_outcome(tmp_path: Path) -> None:
    """R6.2: a Claim adjudicated as falsified is an outcome, not a blocker."""
    repo = _publishable(tmp_path)
    document = _doc(repo)
    verdict = _row(document, "verdict", "id", "V1")
    verdict["state"] = "accepted"
    verdict["establishes"] = (
        "claim C1 is falsified: out-of-sample AUC 0.49 with a 95% interval containing"
        " 0.50 on the held-out month"
    )
    _save(repo, document)

    artifact, diagnostics = release.publish(repo, "r1", durable_outputs=[F1_OUTPUT])

    assert (artifact, diagnostics) == ("releases/r1.json", [])
    payload = json.loads((repo / "releases" / "r1.json").read_text(encoding="utf-8"))
    recorded = payload["claims"][0]["verdicts"][0]
    assert "falsified" in recorded["establishes"]
    assert recorded["does_not_establish"], "the non-claims survive the negative result too"


def test_publish_refuses_a_readme_at_the_wrong_stage_naming_the_stage(tmp_path: Path) -> None:
    """PRD §7: a Release is published from the concluded stage, and the message says so."""
    repo = _publishable(tmp_path)
    document = _doc(repo)
    document["thesis"] = "active"  # the front page is still the concluded one
    _save(repo, document)

    artifact, diagnostics = release.publish(repo, "r1")

    assert artifact == ""
    readme_codes = [code for code in _codes(diagnostics) if code.startswith("README.")]
    assert "README.STAGE_WRONG" in readme_codes
    stage_text = " ".join(
        f"{diagnostic.subject} {diagnostic.hint}"
        for diagnostic in diagnostics
        if diagnostic.code.startswith("README.")
    )
    assert "active" in stage_text, "the refusal must name the stage the README is at"


# --- (e) retirement ---------------------------------------------------------


def test_retire_refuses_a_single_copy_pin_then_retires_once_it_is_durable(
    tmp_path: Path,
) -> None:
    """R8.1: one unreplicated pin refuses retirement and is named; then it retires."""
    repo = _publishable(tmp_path)
    assert release.publish(repo, "r1")[0] == "releases/r1.json"
    _refresh_handover(repo, against="r1")
    artifact = (repo / "releases" / "r1.json").read_bytes()

    state, diagnostics = release.retire(repo, "the study is finished")

    assert state == ""
    assert "RETIRE.SINGLE_COPY_PIN" in _codes(diagnostics)
    pinned = [
        diagnostic.subject
        for diagnostic in diagnostics
        if diagnostic.code == "RETIRE.SINGLE_COPY_PIN"
    ]
    assert pinned == ["legacy_feed"], "the refusal names the pin, not just the repository"
    assert str(_doc(repo)["thesis"]) == "concluded", "a refusal changes no state"

    _make_durable(repo, "legacy_feed")
    state, diagnostics = release.retire(repo, "the study is finished")

    assert (state, diagnostics) == ("retired", [])
    assert str(_doc(repo)["thesis"]) == "retired"
    # Nothing is deleted: the record, the data and the prose all survive.
    assert (repo / "releases" / "r1.json").read_bytes() == artifact
    assert (repo / "data" / "legacy_feed" / "feed-2026-09.csv").is_file()
    assert (repo / "notes" / "HANDOVER.md").is_file()


# --- (f) reopen -------------------------------------------------------------


def test_reopen_returns_a_retired_thesis_to_active_and_keeps_the_history(
    tmp_path: Path,
) -> None:
    """R8.2: the retired Thesis keeps its published artifact and reopens by appending."""
    repo = _publishable(tmp_path)
    assert release.publish(repo, "r1")[0] == "releases/r1.json"
    _refresh_handover(repo, against="r1")
    _make_durable(repo, "legacy_feed")
    assert release.retire(repo, "finished")[0] == "retired"
    before = (repo / "notes" / "HANDOVER.md").read_text(encoding="utf-8")

    state, diagnostics = release.reopen(repo, "a replication came in")

    assert (state, diagnostics) == ("active", [])
    assert str(_doc(repo)["thesis"]) == "active"
    after = (repo / "notes" / "HANDOVER.md").read_text(encoding="utf-8")
    assert after.startswith(before.rstrip("\n")), "the earlier text is untouched"
    assert "## Non-claims" in after, "the conclusion it reverses is still on the page"
    assert "a replication came in" in after, "the reason is appended"
    assert "retired" in after.lower()
    # The permanent record is not rewritten by a reopen.
    assert (repo / "releases" / "r1.json").is_file()


def test_reopen_refuses_a_thesis_that_is_not_closed(tmp_path: Path) -> None:
    """Only a concluded or retired Thesis reopens."""
    repo = _copy(tmp_path)
    document = _doc(repo)
    document["thesis"] = "exploring"
    _save(repo, document)

    state, diagnostics = release.reopen(repo, "no reason at all")

    assert state == ""
    assert _codes(diagnostics) == ["REOPEN.NOT_CLOSED"]
    assert str(_doc(repo)["thesis"]) == "exploring"


# --- (g) retirement without a Release --------------------------------------


def test_retire_without_a_published_release_is_refused(tmp_path: Path) -> None:
    """R8: no published Release means no permanent record to retire against."""
    repo = _copy(tmp_path)
    document = _doc(repo)
    del document["release"]
    _save(repo, document)

    state, diagnostics = release.retire(repo, "done")

    assert state == ""
    assert "RETIRE.NO_RELEASE" in _codes(diagnostics)
    assert str(_doc(repo)["thesis"]) == "concluded"


# --- the gates the fixture cannot exercise on its own ----------------------


def test_publish_refuses_a_local_only_finding_output(tmp_path: Path) -> None:
    """PRD §10: Finding-cited outputs must be durable at Release, not only at retirement."""
    repo = _publishable(tmp_path)
    other = "0" * 64

    artifact, diagnostics = release.publish(repo, "r1", durable_outputs=[other])

    assert artifact == ""
    assert "RELEASE.LOCAL_ONLY_OUTPUT" in _codes(diagnostics)
    assert F1_OUTPUT in _hints(diagnostics, "RELEASE.LOCAL_ONLY_OUTPUT")

    artifact, diagnostics = release.publish(repo, "r1", durable_outputs=[F1_OUTPUT])
    assert (artifact, diagnostics) == ("releases/r1.json", [])


def test_publish_refuses_a_blocking_review(tmp_path: Path) -> None:
    """PRD §6.4 rule 8: no promotion ships past an open high-severity Review."""
    repo = _publishable(tmp_path)
    document = _doc(repo)
    manifest.array_of_tables(document, "review").append(
        {
            "id": "RV2",
            "subject": "r1",
            "severity": "high",
            "state": "open",
            "note": "the bootstrap does not resample the put/call split",
        }
    )
    _save(repo, document)

    artifact, diagnostics = release.publish(repo, "r1")

    assert artifact == ""
    assert "REVIEW.BLOCKING" in _codes(diagnostics)
    assert not (repo / "releases" / "r1.json").exists()


def test_publish_refuses_a_drifted_run_manifest(tmp_path: Path) -> None:
    """PRD §6.4 rule 7, NF7: a frozen run manifest that was edited after a Release."""
    repo = _publishable(tmp_path)
    assert release.publish(repo, "r1")[0] == "releases/r1.json"
    _refresh_handover(repo, against="r1")
    record = repo / "runs" / "R_CONF_1" / "manifest.toml"
    original = record.read_text(encoding="utf-8")

    record.write_text(original + "\n# edited after publication\n", encoding="utf-8")
    artifact, diagnostics = release.publish(repo, "r2")
    assert artifact == ""
    assert "RELEASE.MANIFEST_DRIFT" in _codes(diagnostics)

    record.write_text(original, encoding="utf-8")
    artifact, diagnostics = release.publish(repo, "r2")
    assert (artifact, diagnostics) == ("releases/r2.json", [])


def test_publish_refuses_a_stale_handover_on_the_pristine_fixture(tmp_path: Path) -> None:
    """PRD §6.3: a Release may not ship with a state document older than its last run.

    The fixture's ``[handover]`` is stale on purpose (``updated = 2026-11-20``,
    ``R_VER_1`` recorded 2026-11-21), so this is the one refusal a plain copy
    answers with — and the reason every other test refreshes the table first.
    """
    repo = _copy(tmp_path)

    artifact, diagnostics = release.publish(repo, "r1")

    assert artifact == ""
    assert _codes(diagnostics) == ["DOC.HANDOVER_STALE"]
    assert not (repo / "releases" / "r1.json").exists()


def test_every_refusal_is_reported_together(tmp_path: Path) -> None:
    """The gate is a checklist, not a first-failure: all blockers print at once."""
    repo = _publishable(tmp_path)
    document = _doc(repo)
    _row(document, "data", "name", "tape_1s")["verified"] = False
    _row(document, "data", "name", "tape_1s")["remote"] = ""
    _row(document, "verdict", "id", "V1")["state"] = "proposed"
    manifest.array_of_tables(document, "review").append(
        {"id": "RV2", "subject": "r1", "severity": "high", "state": "open", "note": ""}
    )
    _save(repo, document)

    artifact, diagnostics = release.publish(repo, "r1", durable_outputs=["0" * 64])

    assert artifact == ""
    codes = set(_codes(diagnostics))
    assert {
        "RELEASE.UNVERIFIED_PIN",
        "RELEASE.LOCAL_ONLY_OUTPUT",
        "RELEASE.UNADJUDICATED_CLAIM",
        "REVIEW.BLOCKING",
    } <= codes


# --- NF8: no verb pushes, tags or moves bytes ------------------------------


def test_publish_and_retire_touch_no_git_state(tmp_path: Path) -> None:
    """PRD §9, NF8: the artifact is written locally; nothing is committed or tagged."""
    repo = _publishable(tmp_path)
    _git(repo, "init", "-q")
    _git(repo, "add", "-A")
    _git_commit(repo, "fixture")
    head = _git(repo, "rev-parse", "HEAD").strip()
    tags = _git(repo, "tag").strip()

    assert release.publish(repo, "r1")[0] == "releases/r1.json"
    _refresh_handover(repo, against="r1")
    _make_durable(repo, "legacy_feed")
    assert release.retire(repo, "done")[0] == "retired"

    assert _git(repo, "rev-parse", "HEAD").strip() == head, "no verb commits"
    assert _git(repo, "tag").strip() == tags, "no verb tags"
    changed = {
        line[3:].strip()
        for line in _git(repo, "status", "--porcelain").splitlines()
        if line.strip()
    }
    assert changed == {"releases/", "RESEARCH.toml", "notes/HANDOVER.md"}, (
        f"the verbs write the artifact, the index and the handover; saw {changed}"
    )


# --- (h) the CLI ------------------------------------------------------------


def _stderr(result) -> str:
    """The refusal text (Click 8.2+ keeps stderr separate; older mixes it in)."""
    return result.stderr if result.stderr is not None else result.output


def test_cli_publish_refuses_with_its_code_on_stderr(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """PRD §9, NF5: exit 2, and the code/subject/hint line goes to stderr."""
    repo = _publishable(tmp_path)
    document = _doc(repo)
    pin = _row(document, "data", "name", "tape_1s")
    pin["verified"] = False
    pin["remote"] = ""
    _save(repo, document)
    monkeypatch.chdir(repo)

    result = CliRunner().invoke(main, ["release", "publish", "r1"])

    assert result.exit_code == 2
    assert "RELEASE.UNVERIFIED_PIN" in _stderr(result)
    assert result.stdout == ""
    assert not (repo / "releases" / "r1.json").exists()


def test_cli_publish_retire_and_reopen_round_trip(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Exit 0 on the happy path, and each verb prints what it did."""
    repo = _publishable(tmp_path)
    monkeypatch.chdir(repo)
    runner = CliRunner()

    published = runner.invoke(main, ["release", "publish", "r1"])
    assert published.exit_code == 0, _stderr(published)
    assert published.stdout.strip() == "releases/r1.json"

    _refresh_handover(repo, against="r1")
    refused = runner.invoke(main, ["retire", "--reason", "done"])
    assert refused.exit_code == 2
    assert "RETIRE.SINGLE_COPY_PIN" in _stderr(refused)

    _make_durable(repo, "legacy_feed")
    retired = runner.invoke(main, ["retire", "--reason", "done"])
    assert retired.exit_code == 0, _stderr(retired)
    assert retired.stdout.strip() == "thesis retired"

    reopened = runner.invoke(main, ["reopen", "--reason", "a replication came in"])
    assert reopened.exit_code == 0, _stderr(reopened)
    assert reopened.stdout.strip() == "thesis active"
    assert str(_doc(repo)["thesis"]) == "active"


def test_cli_reports_the_stale_handover_of_a_pristine_fixture(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The refusal a plain fixture copy gives: exit 2 naming DOC.HANDOVER_STALE."""
    repo = _copy(tmp_path)
    monkeypatch.chdir(repo)

    result = CliRunner().invoke(main, ["release", "publish", "r1"])

    assert result.exit_code == 2
    assert "DOC.HANDOVER_STALE" in _stderr(result)


def test_cli_reopen_refuses_a_thesis_that_is_not_closed(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    repo = _copy(tmp_path)
    document = _doc(repo)
    document["thesis"] = "active"
    _save(repo, document)
    monkeypatch.chdir(repo)

    result = CliRunner().invoke(main, ["reopen", "--reason", "why not"])

    assert result.exit_code == 2
    assert "REOPEN.NOT_CLOSED" in _stderr(result)


def _as_dataset_pin(
    repo: Path,
    name: str,
    *,
    dataset: str = "raw",
    verified: bool = True,
    declare: bool = True,
) -> None:
    """Re-point one fixture pin at a declared dataset: no recorded remote (S16)."""
    document = _doc(repo)
    if declare:
        manifest.array_of_tables(document, "dataset").append(
            {
                "id": dataset,
                "repo": "hf:owner/res-001-tape-queue",
                "role": "captured",
                "revision": "3f9c1ab",
                "visibility": "public",
            }
        )
    pin = _row(document, "data", "name", name)
    pin["dataset"] = dataset
    pin["remote"] = ""
    pin["verified"] = verified
    _save(repo, document)
    if declare:
        member = str(pin["path"])
        checkout = repo.parent / "res-001-tape-queue"
        target = checkout / member
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(repo / member, target)


def test_publish_accepts_a_verified_dataset_pin_whose_remote_is_derived(
    tmp_path: Path,
) -> None:
    """R7.1, R11: a dataset pin records no remote; the gate reads the derived one."""
    repo = _publishable(tmp_path)
    _as_dataset_pin(repo, "tape_1s")

    artifact, diagnostics = release.publish(repo, "r1")

    assert (artifact, diagnostics) == ("releases/r1.json", [])
    payload = json.loads((repo / "releases" / "r1.json").read_text(encoding="utf-8"))
    snapshot = next(pin for pin in payload["pins"] if pin["name"] == "tape_1s")
    assert snapshot["verified"] is True
    assert snapshot["remote"] == "hf:owner/res-001-tape-queue/data/tape_1s"


def test_publish_refuses_a_dataset_pin_that_was_never_verified(tmp_path: Path) -> None:
    """R7.1: the derived remote is not a substitute for verified = true."""
    repo = _publishable(tmp_path)
    _as_dataset_pin(repo, "tape_1s", verified=False)

    artifact, diagnostics = release.publish(repo, "r1")

    assert artifact == ""
    assert "RELEASE.UNVERIFIED_PIN" in _codes(diagnostics)
    assert "tape_1s" in _hints(diagnostics, "RELEASE.UNVERIFIED_PIN")
    assert not (repo / "releases" / "r1.json").exists()


def test_publish_refuses_a_verified_flag_with_no_remote_copy(tmp_path: Path) -> None:
    """R3.2: verified alone never satisfies the gate when no remote exists."""
    repo = _publishable(tmp_path)
    document = _doc(repo)
    _row(document, "data", "name", "tape_1s")["remote"] = ""
    _save(repo, document)

    artifact, diagnostics = release.publish(repo, "r1")

    assert artifact == ""
    assert "RELEASE.UNVERIFIED_PIN" in _codes(diagnostics)
    assert "tape_1s" in _hints(diagnostics, "RELEASE.UNVERIFIED_PIN")


def test_publish_refuses_a_pin_on_the_self_dataset_with_no_recorded_remote(
    tmp_path: Path,
) -> None:
    """R11.1: the implicit self dataset derives no remote, so the gate refuses."""
    repo = _publishable(tmp_path)
    _as_dataset_pin(repo, "tape_1s", dataset="self", declare=False)

    artifact, diagnostics = release.publish(repo, "r1")

    assert artifact == ""
    assert "RELEASE.UNVERIFIED_PIN" in _codes(diagnostics)
    assert "tape_1s" in _hints(diagnostics, "RELEASE.UNVERIFIED_PIN")


def test_retire_accepts_a_verified_dataset_pin(tmp_path: Path) -> None:
    """R3.2, R8.1: retirement reads the dataset pin's derived remote too."""
    repo = _publishable(tmp_path)
    _as_dataset_pin(repo, "tape_1s")
    assert release.publish(repo, "r1")[0] == "releases/r1.json"
    _refresh_handover(repo, against="r1")
    _make_durable(repo, "legacy_feed")

    state, diagnostics = release.retire(repo, "finished")

    assert (state, diagnostics) == ("retired", [])


# --- (i) the read-only gate predicts the publish ----------------------------


def _unpublished(tmp_path: Path) -> Path:
    """A publishable fixture copy with no Release recorded yet."""
    repo = _publishable(tmp_path)
    document = _doc(repo)
    document["release"] = []
    _save(repo, document)
    return repo


def _facts_of(repo: Path) -> validate.Facts:
    facts, problems = validate.load_facts(repo)
    assert facts is not None, problems
    return facts


def test_gate_release_passes_on_an_unpublished_publishable_repo(tmp_path: Path) -> None:
    """The gate names no blocker where the publish it predicts will succeed."""
    repo = _unpublished(tmp_path)

    blocking = validate.gate(_facts_of(repo), "release")
    artifact, diagnostics = release.publish(repo, "REL1")

    assert blocking == []
    assert (artifact, diagnostics) == ("releases/REL1.json", [])


def test_gate_release_refuses_an_unverified_pin_before_any_release_exists(
    tmp_path: Path,
) -> None:
    """R7.1: with no [[release]] yet the gate still names the pin publish refuses."""
    repo = _unpublished(tmp_path)
    document = _doc(repo)
    pin = _row(document, "data", "name", "tape_1s")
    pin["verified"] = False
    pin["remote"] = ""
    _save(repo, document)

    blocking = validate.gate(_facts_of(repo), "release")
    artifact, diagnostics = release.publish(repo, "REL1")

    assert _codes(blocking) == ["RELEASE.UNVERIFIED_PIN"]
    assert [d.subject for d in blocking] == ["REL1"]
    assert "tape_1s" in _hints(blocking, "RELEASE.UNVERIFIED_PIN")
    assert artifact == ""
    assert "RELEASE.UNVERIFIED_PIN" in _codes(diagnostics)


def test_gate_release_and_publish_agree_on_an_unadjudicated_claim(
    tmp_path: Path,
) -> None:
    """The verdict-per-claim rule blocks the read-only gate as it blocks publish."""
    repo = _unpublished(tmp_path)
    document = _doc(repo)
    _row(document, "verdict", "id", "V1")["state"] = "proposed"
    _save(repo, document)

    blocking = validate.gate(_facts_of(repo), "release")
    artifact, diagnostics = release.publish(repo, "REL1")

    assert "RELEASE.UNADJUDICATED_CLAIM" in _codes(blocking)
    assert "C1@rev2" in _hints(blocking, "RELEASE.UNADJUDICATED_CLAIM")
    assert artifact == ""
    assert "RELEASE.UNADJUDICATED_CLAIM" in _codes(diagnostics)


def test_gate_release_and_publish_agree_on_a_readme_at_the_wrong_stage(
    tmp_path: Path,
) -> None:
    """The README contract blocks the read-only gate as it blocks publish."""
    repo = _unpublished(tmp_path)
    document = _doc(repo)
    document["thesis"] = "active"
    _save(repo, document)

    blocking = validate.gate(_facts_of(repo), "release")
    artifact, diagnostics = release.publish(repo, "REL1")

    assert "README.STAGE_WRONG" in _codes(blocking)
    assert artifact == ""
    assert "README.STAGE_WRONG" in _codes(diagnostics)


def test_cli_gate_release_refuses_what_publish_refuses_with_no_release_yet(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Issue #65: gate release exits 2 with the code publish refuses with."""
    repo = _unpublished(tmp_path)
    document = _doc(repo)
    pin = _row(document, "data", "name", "tape_1s")
    pin["verified"] = False
    pin["remote"] = ""
    _save(repo, document)
    monkeypatch.chdir(repo)
    runner = CliRunner()

    gated = runner.invoke(main, ["gate", "release"])
    published = runner.invoke(main, ["release", "publish", "REL1"])

    assert gated.exit_code == 2
    assert "RELEASE.UNVERIFIED_PIN REL1:" in _stderr(gated)
    assert "tape_1s" in _stderr(gated)
    assert published.exit_code == 2
    assert "RELEASE.UNVERIFIED_PIN" in _stderr(published)
    assert not (repo / "releases" / "REL1.json").exists()


def test_publish_snapshots_the_claim_revision_the_release_names(tmp_path: Path) -> None:
    """A Release naming C1@rev2 records rev2's body, not the earlier revision's."""
    repo = _publishable(tmp_path)
    document = _doc(repo)
    manifest.array_of_tables(document, "claim").insert(
        0,
        {
            "id": "C1",
            "rev": 1,
            "state": "superseded",
            "statement": "the superseded statement",
            "falsifier": "the superseded falsifier",
            "decision": "the superseded decision rule",
            "protocol": "1" * 64,
            "anchor": "tag:freeze/res-001/C1/rev1",
            "sha256": "2" * 64,
            "supersedes": "",
        },
    )
    _save(repo, document)

    artifact, diagnostics = release.publish(repo, "r1", durable_outputs=[F1_OUTPUT])

    assert diagnostics == []
    record = json.loads((repo / artifact).read_text(encoding="utf-8"))
    assert [(claim["id"], claim["rev"], claim["anchor"]) for claim in record["claims"]] == [
        ("C1", 2, "tag:freeze/res-001/C1/rev2")
    ]


# --- (h) README drift and release supersede ---------------------------------


def _two_releases(tmp_path: Path) -> Path:
    repo = _publishable(tmp_path)
    assert release.publish(repo, "r1", durable_outputs=[F1_OUTPUT])[0] == "releases/r1.json"
    _refresh_handover(repo, against="r1")
    assert release.publish(repo, "r2", durable_outputs=[F1_OUTPUT])[0] == "releases/r2.json"
    return repo


def _edit_readme(repo: Path) -> None:
    path = repo / "README.md"
    path.write_text(
        path.read_text(encoding="utf-8") + "\n\nEdited after the Release.\n",
        encoding="utf-8",
    )


def test_check_warns_when_the_readme_changed_after_the_published_release(
    tmp_path: Path,
) -> None:
    """Issue #68, R7: a rewritten README drifts from the Release's recorded digest."""
    repo = _publishable(tmp_path)
    assert release.publish(repo, "r1")[0] == "releases/r1.json"
    recorded = readme.digest((repo / "README.md").read_text(encoding="utf-8"))
    _edit_readme(repo)
    current = readme.digest((repo / "README.md").read_text(encoding="utf-8"))

    drift = [
        diagnostic
        for diagnostic in validate.check(repo)
        if diagnostic.code == "RELEASE.README_DRIFT"
    ]

    assert len(drift) == 1
    assert drift[0].severity == "warn"
    assert drift[0].subject == "r1"
    assert recorded in drift[0].hint
    assert current in drift[0].hint


def test_check_stays_silent_when_the_readme_matches_the_published_release(
    tmp_path: Path,
) -> None:
    repo = _publishable(tmp_path)
    assert release.publish(repo, "r1")[0] == "releases/r1.json"

    codes = _codes(validate.check(repo))

    assert "RELEASE.README_DRIFT" not in codes


def test_cli_check_warns_about_readme_drift_without_failing(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    repo = _publishable(tmp_path)
    assert release.publish(repo, "r1")[0] == "releases/r1.json"
    _edit_readme(repo)
    monkeypatch.chdir(repo)

    result = CliRunner().invoke(main, ["check"])

    assert result.exit_code == 0, result.output
    assert "RELEASE.README_DRIFT r1:" in result.output


def test_readme_drift_names_the_latest_published_release(tmp_path: Path) -> None:
    repo = _two_releases(tmp_path)
    assert release.supersede(repo, "r1", by="r2")[0] == "superseded"
    _edit_readme(repo)

    drift = [
        diagnostic
        for diagnostic in validate.check(repo)
        if diagnostic.code == "RELEASE.README_DRIFT"
    ]

    assert [diagnostic.subject for diagnostic in drift] == ["r2"]


def test_supersede_marks_the_prior_release_without_editing_its_artifact(
    tmp_path: Path,
) -> None:
    """R7.2: a published Release is superseded by a successor, never edited in place."""
    repo = _two_releases(tmp_path)
    r1_artifact = (repo / "releases" / "r1.json").read_bytes()
    r2_artifact = (repo / "releases" / "r2.json").read_bytes()
    before_entry = dict(_row(_doc(repo), "release", "id", "r1"))

    state, diagnostics = release.supersede(repo, "r1", by="r2")

    assert (state, diagnostics) == ("superseded", [])
    entry = _row(_doc(repo), "release", "id", "r1")
    assert str(entry["state"]) == "superseded"
    assert str(entry["superseded_by"]) == "r2"
    assert str(entry["readme_sha256"]) == str(before_entry["readme_sha256"])
    assert str(entry["artifact"]) == str(before_entry["artifact"])
    assert (repo / "releases" / "r1.json").read_bytes() == r1_artifact
    assert (repo / "releases" / "r2.json").read_bytes() == r2_artifact
    assert str(_row(_doc(repo), "release", "id", "r2")["state"]) == "published"


def test_supersede_refuses_unknown_releases_and_self_supersession(
    tmp_path: Path,
) -> None:
    repo = _two_releases(tmp_path)

    state, diagnostics = release.supersede(repo, "REL9", by="r2")
    assert state == ""
    assert "RELEASE.UNKNOWN" in _codes(diagnostics)
    assert "REL9" in _hints(diagnostics, "RELEASE.UNKNOWN")

    state, diagnostics = release.supersede(repo, "r1", by="REL9")
    assert state == ""
    assert "RELEASE.UNKNOWN" in _codes(diagnostics)
    assert "REL9" in _hints(diagnostics, "RELEASE.UNKNOWN")

    state, diagnostics = release.supersede(repo, "r1", by="r1")
    assert state == ""
    assert "RELEASE.SUPERSEDE_SELF" in _codes(diagnostics)
    assert str(_row(_doc(repo), "release", "id", "r1")["state"]) == "published"

    state, diagnostics = release.supersede(repo, "r1")
    assert state == ""
    assert "RELEASE.SUPERSEDE_BY" in _codes(diagnostics)


def test_supersede_refuses_a_release_or_successor_that_is_not_published(
    tmp_path: Path,
) -> None:
    repo = _two_releases(tmp_path)
    assert release.supersede(repo, "r1", by="r2")[0] == "superseded"

    state, diagnostics = release.supersede(repo, "r1", by="r2")
    assert state == ""
    assert "RELEASE.NOT_PUBLISHED" in _codes(diagnostics)

    state, diagnostics = release.supersede(repo, "r2", by="r1")
    assert state == ""
    assert "RELEASE.NOT_PUBLISHED" in _codes(diagnostics)
    assert "r1" in _hints(diagnostics, "RELEASE.NOT_PUBLISHED")


def test_publish_refuses_to_republish_a_superseded_release(tmp_path: Path) -> None:
    repo = _two_releases(tmp_path)
    assert release.supersede(repo, "r1", by="r2")[0] == "superseded"

    artifact, diagnostics = release.publish(repo, "r1", durable_outputs=[F1_OUTPUT])

    assert artifact == ""
    assert "RELEASE.IMMUTABLE" in _codes(diagnostics)


def test_cli_release_supersede_records_the_successor(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    repo = _two_releases(tmp_path)
    monkeypatch.chdir(repo)
    runner = CliRunner()

    result = runner.invoke(main, ["release", "supersede", "r1", "--by", "r2"])

    assert result.exit_code == 0, result.output
    assert result.output.strip() == "release r1 superseded by r2"
    assert str(_row(_doc(repo), "release", "id", "r1")["state"]) == "superseded"

    refused = runner.invoke(main, ["release", "supersede", "r1", "--by", "r2"])
    assert refused.exit_code == 2
    assert "RELEASE.NOT_PUBLISHED" in _stderr(refused)
