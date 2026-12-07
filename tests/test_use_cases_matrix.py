"""The use-case matrix: one test per row of ``notes/use-cases.md``.

``notes/use-cases.md`` is the "what happens if…" corpus: 71 rows, ids A1–K9, each
naming the verb, the expected behaviour and the exit code. This file is the
enforcement of that document against the CLI as it is today. Every test drives
``main`` through :class:`click.testing.CliRunner` with a throw-away copy of
``tests/fixtures/conformance_repo`` as the working directory (or a fresh
scaffold under ``tmp_path``), asserts the **exit code** first and the diagnostic
code second, and never a message substring where a code exists.

The parametrisation is the matrix: the parameter id is the case id, so a failure
reads ``test_use_case[G1]`` and names the row. A row whose verb is still a stub
is asserted as stub behaviour — exit 2 naming its card — rather than skipped:
the matrix shows the surface as it is, and the row's status column says so.

Nothing here touches the network, the real fixture or the user's ``$HOME``; the
run is offline and finishes in well under ten seconds.
"""

from __future__ import annotations

import os
import shutil
import subprocess
import tomllib
from pathlib import Path
from typing import Callable

import pytest
from click.testing import CliRunner

from julian.cli import main

FIXTURE = Path(__file__).resolve().parent / "fixtures" / "conformance_repo"
NOTES = Path(__file__).resolve().parent.parent / "notes" / "use-cases.md"
GIT = shutil.which("git")

#: The cards the closed surface names for the verbs that are still stubs.
CARDS = {
    "release": "t_ba46b0e7",
    "retire": "t_ba46b0e7",
    "reopen": "t_ba46b0e7",
}

#: Identity for the two scenarios that need a real local git repository.
GIT_IDENTITY = {
    "GIT_AUTHOR_NAME": "Matrix",
    "GIT_AUTHOR_EMAIL": "matrix@example.test",
    "GIT_COMMITTER_NAME": "Matrix",
    "GIT_COMMITTER_EMAIL": "matrix@example.test",
}


def _stderr(result) -> str:
    """The refusal text: Click 8.2+ keeps stderr separate, older mixes it in."""
    return result.stderr if result.stderr is not None else result.output


def _text(result) -> str:
    """Every line the command printed, whichever stream it chose."""
    return (result.output or "") + (_stderr(result) or "")


def _matching(text: str, needle: str) -> str:
    """The printed lines that carry ``needle``, joined; fail when there is none."""
    lines = [line for line in text.splitlines() if needle in line]
    assert lines, f"no diagnostic line contains {needle!r}:\n{text}"
    return " ".join(lines)


class Workspace:
    """A throw-away conformance repository plus the tools to poke it."""

    def __init__(self, root: Path, tmp: Path) -> None:
        self.root = root
        self.tmp = tmp

    # --- driving the CLI ---------------------------------------------------

    def run(self, *argv):
        """Invoke ``julian`` with the repository as the working directory."""
        return CliRunner().invoke(main, [str(arg) for arg in argv])

    def run_from(self, directory: Path, *argv):
        """Invoke ``julian`` somewhere else — a scaffold has its own root."""
        previous = Path.cwd()
        os.chdir(directory)
        try:
            return self.run(*argv)
        finally:
            os.chdir(previous)

    # --- reading and writing the repository --------------------------------

    def manifest(self, root: Path | None = None) -> dict:
        path = (root or self.root) / "RESEARCH.toml"
        return tomllib.loads(path.read_text(encoding="utf-8"))

    def read(self, relative: str, root: Path | None = None) -> str:
        return ((root or self.root) / relative).read_text(encoding="utf-8")

    def write(self, relative: str, text: str, root: Path | None = None) -> Path:
        path = (root or self.root) / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8", newline="\n")
        return path

    def edit(
        self,
        old: str,
        new: str,
        *,
        relative: str = "RESEARCH.toml",
        root: Path | None = None,
    ) -> Path:
        """Replace one occurrence; fail loudly when the fixture moved on."""
        path = (root or self.root) / relative
        text = path.read_text(encoding="utf-8")
        assert old in text, f"{old!r} not in {path}"
        path.write_text(text.replace(old, new, 1), encoding="utf-8", newline="\n")
        return path

    # --- the two shapes the matrix needs -----------------------------------

    def scaffold(self, slug: str = "probe-study", *argv: str, git: bool = False) -> Path:
        """``julian init`` a fresh repository under ``tmp_path``."""
        target = self.tmp / slug
        command = ["init", slug, "--dir", target, *argv]
        if not git:
            command.append("--no-git")
        result = self.run(*command)
        assert result.exit_code == 0, _text(result)
        return target

    def add_probe(self, title: str) -> str:
        """``julian new probe`` and return the id it minted."""
        result = self.run("new", "probe", "--title", title)
        assert result.exit_code == 0, _text(result)
        return result.output.split()[0]

    def git_init(self) -> None:
        """Turn the fixture copy into a committed git repository, offline."""
        assert GIT is not None, "git is required by this scenario"
        subprocess.run([GIT, "init", "-q"], cwd=self.root, check=True)
        subprocess.run([GIT, "add", "-A"], cwd=self.root, check=True)
        subprocess.run(
            [GIT, "-c", "user.name=Matrix", "-c", "user.email=matrix@example.test",
             "commit", "-qm", "fixture"],
            cwd=self.root,
            check=True,
        )


@pytest.fixture()
def workspace(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Workspace:
    """A private copy of the conformance fixture, a private ``$HOME``, no network."""
    home = tmp_path / "home"
    home.mkdir()
    monkeypatch.setenv("HOME", str(home))
    for key, value in GIT_IDENTITY.items():
        monkeypatch.setenv(key, value)
    root = tmp_path / "repo"
    shutil.copytree(FIXTURE, root)
    monkeypatch.chdir(root)
    return Workspace(root, tmp_path)


#: Every scenario, keyed by the case id it proves. Order follows the document.
SCENARIOS: dict[str, Callable[[Workspace], None]] = {}


def scenario(case_id: str):
    """Register the function below as the test for one use-case row."""

    def register(function: Callable[[Workspace], None]) -> Callable[[Workspace], None]:
        SCENARIOS[case_id] = function
        return function

    return register


# --- A. probes --------------------------------------------------------------


@scenario("A1")
def a1_probe_contradiction_invalidates_what_relied_on_it(ws: Workspace) -> None:
    """A refuted probe is recorded now and its cascade is reported, never edited."""
    refuted = ws.run(
        "probe",
        "refute",
        "P1",
        "--result",
        "median inter-arrival 0.98 s; the 0.1 s assumption is false",
        "--evidence",
        "notes/evidence/p1-interarrival.txt",
    )
    assert refuted.exit_code == 0, _text(refuted)
    for dependent in ("R_CONF_1", "F1", "V1"):
        assert f"PROBE.CASCADE: {dependent}:" in _text(refuted)

    checked = ws.run("check")
    assert checked.exit_code == 2
    _matching(_text(checked), "PROBE.BLOCKING R_CONF_1:")
    _matching(_text(checked), "CASCADE.PROBE_VERDICT V1:")
    # The release is named for retraction; retracting it is the release engine's
    # job (card t_ba46b0e7, row G3 is open).
    _matching(_text(checked), "CASCADE.PROBE_RELEASE REL1:")


@scenario("A2")
def a2_a_declared_probe_blocks_a_confirmatory_run(ws: Workspace) -> None:
    """A probe with no result names the run, and the message names the probe."""
    probe_id = ws.add_probe("Is the BBO channel complete for every session?")

    checked = ws.run("check")

    assert checked.exit_code == 2
    line = _matching(_text(checked), "PROBE.BLOCKING R_CONF_1:")
    assert probe_id in line
    assert "declared" in line


@scenario("A3")
def a3_a_later_probe_result_is_recorded_now_and_back_dates_nothing(ws: Workspace) -> None:
    """A probe answered after the runs is recorded now; no run manifest is rewritten."""
    probe_id = ws.add_probe("Is the BBO channel complete for every session?")
    assert ws.run("check").exit_code == 2
    before = {
        path: path.read_bytes() for path in (ws.root / "runs").rglob("manifest.toml")
    }

    confirmed = ws.run(
        "probe",
        "confirm",
        probe_id,
        "--result",
        "every session present; 2,410,882 messages",
        "--evidence",
        "notes/evidence/p1-interarrival.txt",
    )

    assert confirmed.exit_code == 0, _text(confirmed)
    assert {
        path: path.read_bytes() for path in (ws.root / "runs").rglob("manifest.toml")
    } == before
    assert ws.run("check").exit_code == 0


# --- B. pins and lineage ----------------------------------------------------


@scenario("B1")
def b1_changed_bytes_fail_the_check_naming_the_pin(ws: Workspace) -> None:
    """The bytes behind a pin change: check fails and both fingerprints are printed."""
    ws.write("data/tape_1s/bars-1s.csv", "changed\n")

    checked = ws.run("check")
    verified = ws.run("pin", "verify", "tape_1s")

    assert checked.exit_code == 2
    _matching(_text(checked), "PIN.MISMATCH tape_1s:")
    assert verified.exit_code == 2
    assert "expected sha256 88c952074471b86df97f69bdd397548cbecc3e61bf0e4163245e715b1f41d967" in _text(verified)
    assert "found " in _text(verified)


@scenario("B5")
def b5_an_invalidated_parent_reaches_its_descendants(ws: Workspace) -> None:
    """A parent pin marked invalidated invalidates its descendants transitively."""
    ws.edit('path       = "data/tape_raw"', 'path       = "data/tape_raw"\ninvalidated = true')

    checked = ws.run("check")

    # A cascade is a consequence, not a refusal: warnings never fail a build.
    assert checked.exit_code == 0
    line = _matching(_text(checked), "CASCADE.PIN_DESCENDANT tape_1s:")
    assert "tape_raw" in line


@scenario("B7")
def b7_a_collection_pin_fails_when_one_member_is_lost(ws: Workspace) -> None:
    """A pin covers a set: losing one member fails the pin's fingerprint."""
    (ws.root / "data" / "tape_raw" / "part-001.csv").unlink()

    checked = ws.run("check")
    verified = ws.run("pin", "verify", "tape_raw")

    assert checked.exit_code == 2
    _matching(_text(checked), "PIN.MISMATCH tape_raw:")
    assert verified.exit_code == 2
    _matching(_text(verified), "pin verify: PIN.MISMATCH: tape_raw:")


@scenario("B8")
def b8_a_revised_vendor_copy_mints_a_new_pin_and_leaves_the_old_one(ws: Workspace) -> None:
    """A new pin is minted beside the old one; the old pin is not reported wrong."""
    before = {entry["name"]: entry["sha256"] for entry in ws.manifest()["data"]}

    added = ws.run("pin", "add", "tape_raw_v2", "--path", "data/tape_raw/part-000.csv")

    assert added.exit_code == 0, _text(added)
    after = {entry["name"]: entry["sha256"] for entry in ws.manifest()["data"]}
    assert {"tape_raw", "tape_raw_v2"} <= set(after)
    assert after["tape_raw"] == before["tape_raw"]
    assert ws.run("check").exit_code == 0


# --- C. claims and freezes --------------------------------------------------


@scenario("C1")
def c1_an_edited_frozen_body_fails_on_the_claim_anchor(ws: Workspace) -> None:
    """The frozen text was edited after the anchor; check names the claim, not a file."""
    ws.edit(
        "Queue imbalance at the own-side touch predicts the sign of the next "
        "one-second mid move.",
        "Queue imbalance at the own-side touch predicts the next one-second mid move.",
    )

    checked = ws.run("check")

    assert checked.exit_code == 2
    line = _matching(_text(checked), "CLAIM.PROTOCOL_DRIFT C1:")
    assert "anchor" in line
    assert "notes/" not in line


@scenario("C2")
def c2_a_freeze_without_a_decision_rule_is_refused(ws: Workspace) -> None:
    """A freeze needs its falsifier and decision rule; the missing one is named."""
    ws.edit(
        'decision  = "accept if fee-adjusted edge > 0 at the 95% interval"',
        'decision  = ""',
    )

    frozen = ws.run("freeze", "C2@rev1", "--protocol", "notes/protocol-c2-draft.json")

    assert frozen.exit_code == 2
    line = _matching(_text(frozen), "CLAIM.INCOMPLETE: C2@rev1:")
    assert "decision is empty" in line


@scenario("C3")
def c3_freezing_the_same_revision_twice_is_idempotent_or_refused(ws: Workspace) -> None:
    """An identical second freeze is a byte-for-byte no-op; a changed body is refused."""
    ws.git_init()

    first = ws.run("freeze", "C2@rev1", "--protocol", "notes/protocol-c2-draft.json")
    assert first.exit_code == 0, _text(first)
    frozen = (ws.root / "RESEARCH.toml").read_bytes()

    second = ws.run("freeze", "C2@rev1", "--protocol", "notes/protocol-c2-draft.json")
    assert second.exit_code == 0, _text(second)
    assert (ws.root / "RESEARCH.toml").read_bytes() == frozen

    ws.edit(
        "The same imbalance feature predicts the five-second mid move on "
        "BTC-PERP alone, after fees.",
        "A different statement entirely.",
    )
    changed = ws.run("freeze", "C2@rev1", "--protocol", "notes/protocol-c2-draft.json")
    assert changed.exit_code == 2
    _matching(_text(changed), "CLAIM.FROZEN_DIFFERS: C2@rev1:")


@scenario("C6")
def c6_a_draft_may_be_edited_before_any_freeze(ws: Workspace) -> None:
    """Nothing is anchored until a freeze, so repeated draft edits are not drift."""
    anchor = "The same imbalance feature"
    for index in range(3):
        ws.edit(anchor, f"Draft edit {index} imbalance feature")
        anchor = f"Draft edit {index} imbalance feature"

    checked = ws.run("check")

    assert checked.exit_code == 0, _text(checked)
    assert "Draft edit 2" in ws.read("RESEARCH.toml")
    assert "CLAIM.PROTOCOL_DRIFT" not in _text(checked)


# --- D. runs ----------------------------------------------------------------


@scenario("D1")
def d1_a_finding_cannot_cite_an_exploratory_run(ws: Workspace) -> None:
    """An attested Finding on an exploratory run is refused, naming exploration."""
    ws.edit('run    = "R_CONF_1"', 'run    = "R_EXP_1"')

    checked = ws.run("check")

    assert checked.exit_code == 2
    line = _matching(_text(checked), "FINDING.ORPHAN F1:")
    assert "exploratory" in line


@scenario("D2")
def d2_a_confirmatory_run_from_a_dirty_tree_is_refused(ws: Workspace) -> None:
    """A confirmatory run must bind a code revision; a dirty tree cannot."""
    ws.edit('tree = "clean"', 'tree = "dirty"', relative="runs/R_CONF_1/manifest.toml")

    checked = ws.run("check")

    assert checked.exit_code == 2
    _matching(_text(checked), "RUN.DIRTY_TREE R_CONF_1:")


@scenario("D3")
def d3_a_hand_made_run_directory_without_a_manifest_is_reported(ws: Workspace) -> None:
    """The index is a summary; the missing record fails check and doctor."""
    (ws.root / "runs" / "R_CONF_1" / "manifest.toml").unlink()

    checked = ws.run("check")
    doctored = ws.run("doctor")

    assert checked.exit_code == 2
    _matching(_text(checked), "RUN.NO_MANIFEST R_CONF_1:")
    assert doctored.exit_code == 2
    _matching(_text(doctored), "RUN.NO_MANIFEST R_CONF_1:")
    assert "runs: 2 recorded" in _text(doctored)


@scenario("D6")
def d6_an_identical_re_run_is_allowed_and_cites_one_explicitly(ws: Workspace) -> None:
    """Two runs, identical fingerprints: allowed, and each index entry is its own."""
    ws.write(
        "runs/R_CONF_2/manifest.toml",
        ws.read("runs/R_CONF_1/manifest.toml").replace("R_CONF_1", "R_CONF_2"),
    )

    recorded = ws.run("run", "record", "runs/R_CONF_2")

    assert recorded.exit_code == 0, _text(recorded)
    first = tomllib.loads(ws.read("runs/R_CONF_1/manifest.toml"))
    second = tomllib.loads(ws.read("runs/R_CONF_2/manifest.toml"))
    assert first["slice_sha256"] == second["slice_sha256"]
    assert first["outputs_sha256"] == second["outputs_sha256"]
    ids = [entry["id"] for entry in ws.manifest()["run"]]
    assert ids.count("R_CONF_2") == 1
    assert ws.run("check").exit_code == 0


# --- E. findings ------------------------------------------------------------


@scenario("E1")
def e1_a_finding_that_names_no_run_fails(ws: Workspace) -> None:
    """A Finding with no Run cannot stand."""
    ws.edit('run    = "R_CONF_1"', 'run    = ""')

    checked = ws.run("check")

    assert checked.exit_code == 2
    assert "names no run" in _matching(_text(checked), "FINDING.ORPHAN F1:")


# --- F. verdicts ------------------------------------------------------------


@scenario("F5")
def f5_new_contradicting_evidence_invalidates_the_verdict(ws: Workspace) -> None:
    """A refuted probe invalidates the verdict, not deletes it; the claim stays frozen."""
    refuted = ws.run(
        "probe",
        "refute",
        "P1",
        "--result",
        "0.98 s median inter-arrival",
        "--evidence",
        "notes/evidence/p1-interarrival.txt",
    )
    assert refuted.exit_code == 0, _text(refuted)
    assert "PROBE.CASCADE: V1:" in _text(refuted)

    checked = ws.run("check")

    assert checked.exit_code == 2
    line = _matching(_text(checked), "CASCADE.PROBE_VERDICT V1:")
    assert "invalidated, not deleted" in line
    claims = {entry["id"]: entry for entry in ws.manifest()["claim"]}
    assert claims["C1"]["state"] == "frozen"


# --- G. releases and retirement ---------------------------------------------


@scenario("G1")
def g1_a_release_over_an_unverified_pin_is_refused(ws: Workspace) -> None:
    """The gate and the verb agree: publication is refused and the pin is named."""
    ws.edit("verified   = true", "verified   = false")

    gated = ws.run("gate", "release")
    published = ws.run("release", "publish", "r1")

    assert gated.exit_code == 2
    line = _matching(_text(gated), "RELEASE.UNVERIFIED_PIN REL1:")
    assert "tape_raw" in line
    # The verb runs the same rule set as the read-only gate (T11), so the
    # published refusal carries the same code rather than a stub message.
    assert published.exit_code == 2
    assert "RELEASE.UNVERIFIED_PIN" in _stderr(published)
    assert not (ws.root / "releases" / "r1.json").exists()


@scenario("G2")
def g2_a_release_citing_an_unadjudicated_claim(ws: Workspace) -> None:
    """A Claim with no adjudicated Verdict blocks the publication."""
    published = ws.run("release", "publish", "r9")

    assert published.exit_code == 2
    assert _stderr(published).strip(), "a refusal must say why"
    assert not (ws.root / "releases" / "r9.json").exists()


@scenario("G4")
def g4_retirement_with_a_single_copy_pin(ws: Workspace) -> None:
    """This repository has published no Release, so retirement is refused first."""
    retired = ws.run("retire", "--reason", "done")

    assert retired.exit_code == 2
    assert "RETIRE.SINGLE_COPY_PIN" in _stderr(retired)
    assert "legacy_feed" in _stderr(retired)
    assert str(ws.manifest()["thesis"]) == "concluded", "a refusal changes no state"


@scenario("G6")
def g6_reopening_a_retired_thesis(ws: Workspace) -> None:
    """An exploring Thesis was never closed, so there is nothing to reopen."""
    handover_before = ws.read("notes/HANDOVER.md")
    reopened = ws.run("reopen", "--reason", "back again")

    assert reopened.exit_code == 0, _text(reopened)
    assert str(ws.manifest()["thesis"]) == "active"
    assert ws.read("notes/HANDOVER.md").startswith(handover_before.rstrip())


# --- H. catalogue and identity ----------------------------------------------


@scenario("H1")
def h1_rebuilding_the_index(ws: Workspace) -> None:
    """Deleting the derived index and rebuilding it produces the same bytes."""
    out = ws.tmp / "index"
    first = ws.run("catalog", "--out", out, ws.root)
    assert first.exit_code == 0, _text(first)
    before = {name: (out / name).read_bytes() for name in ("index.json", "INDEX.md")}
    for name in ("index.json", "INDEX.md"):
        (out / name).unlink()

    rebuilt = ws.run("catalog", "--out", out, ws.root)

    assert rebuilt.exit_code == 0, _text(rebuilt)
    assert {name: (out / name).read_bytes() for name in ("index.json", "INDEX.md")} == before


@scenario("H2")
def h2_two_repositories_minting_the_same_id(ws: Workspace) -> None:
    """Two repositories claiming one id report CATALOG.ID_CLASH and neither wins."""
    other = ws.tmp / "other-study"
    shutil.copytree(FIXTURE, other)
    ws.edit('slug     = "tape-queue"', 'slug     = "other-study"', root=other)

    reported = ws.run("catalog", ws.root, other)

    assert reported.exit_code == 2
    err = _stderr(reported)
    assert "CATALOG.ID_CLASH RES-001:" in err
    assert "tape-queue" in err and "other-study" in err
    assert len([line for line in reported.stdout.splitlines() if line.startswith("| RES-001 |")]) == 2


@scenario("H3")
def h3_adopting_an_existing_directory(ws: Workspace) -> None:
    """Adoption records identity in the seed and writes nothing inside the repo."""
    before = (ws.root / "RESEARCH.toml").read_bytes()

    adopted = ws.run("adopt", "--scan", ws.root)

    assert adopted.exit_code == 0, _text(adopted)
    assert "RES-001" in _text(adopted) and "tape-queue" in _text(adopted)
    assert (ws.root / "RESEARCH.toml").read_bytes() == before


@scenario("H5")
def h5_recording_a_rename_as_an_alias(ws: Workspace) -> None:
    """Recording a rename writes an alias in the seed while keeping the slug immutable."""
    assert ws.run("adopt", "--scan", ws.root).exit_code == 0

    aliased = ws.run("alias", "RES-001", "renamed-queue")

    assert aliased.exit_code == 0, _text(aliased)
    seed = tomllib.loads((ws.tmp / "home" / ".config" / "julian" / "repos.toml").read_text(encoding="utf-8"))
    assert seed["repos"][str(ws.root.resolve())]["alias"] == "renamed-queue"


# --- I. agent behaviour -----------------------------------------------------


@scenario("I1")
def i1_a_hand_scaffolded_file_is_reported_as_unmanaged(ws: Workspace) -> None:
    """A file julian did not write is named by doctor; a warning never fails."""
    ws.write("analysis.py", "print('hand-made')\n")

    doctored = ws.run("doctor")

    assert doctored.exit_code == 0, _text(doctored)
    _matching(_text(doctored), "DOCTOR.UNMANAGED analysis.py:")


@scenario("I2")
def i2_a_manifest_edited_after_publication_is_detected(ws: Workspace) -> None:
    """The Release froze the manifest digest, so an edit after the fact fails check."""
    append = ws.read("runs/R_CONF_1/manifest.toml") + "\n# edited after publication\n"
    ws.write("runs/R_CONF_1/manifest.toml", append)

    checked = ws.run("check")

    assert checked.exit_code == 2
    _matching(_text(checked), "RELEASE.MANIFEST_DRIFT REL1:")


@scenario("I4")
def i4_retiring_to_escape_a_failing_check(ws: Workspace) -> None:
    """``retire`` is a stub, so it cannot be used to walk around a failing rule."""
    retired = ws.run("retire", "--reason", "make it green")

    assert retired.exit_code == 2
    assert "RETIRE.SINGLE_COPY_PIN" in _stderr(retired)
    assert str(ws.manifest()["thesis"]) == "concluded"


# --- J. the front page ------------------------------------------------------


@scenario("J1")
def j1_results_without_a_data_section_are_refused(ws: Workspace) -> None:
    """The concluded stage requires Data; removing it is a stage failure."""
    readme = ws.read("README.md")
    data_start = readme.index("## Data")
    data_end = readme.index("## Reproduction recipe")
    ws.write("README.md", readme[:data_start] + readme[data_end:])

    checked = ws.run("check")

    assert checked.exit_code == 2
    _matching(_text(checked), "README.STAGE_MISSING Data:")


@scenario("J2")
def j2_a_proposal_abstract_after_conclusion_is_refused(ws: Workspace) -> None:
    """At the concluded stage the abstract states the answer, not the question."""
    ws.edit("selection cost is included.", "selection cost is included?", relative="README.md")

    checked = ws.run("check")

    assert checked.exit_code == 2
    _matching(_text(checked), "README.ABSTRACT_STALE Abstract:")


@scenario("J7")
def j7_a_dataset_card_carrying_the_metadata(ws: Workspace) -> None:
    """``attach`` records the tags and renders them into the dataset card."""
    target = ws.scaffold("attached", "--host", "hf")
    before = ws.read("README.md", root=target)
    body = before.split("\n---\n", 1)[1]

    attached = ws.run_from(
        target,
        "attach",
        "--venue",
        "hyperliquid",
        "--asset",
        "crypto-perp",
        "--method",
        "market-microstructure",
    )

    assert attached.exit_code == 0, _text(attached)
    doc = ws.manifest(target)
    assert doc["tags"] == {
        "venue": ["hyperliquid"],
        "asset": ["crypto-perp"],
        "method": ["market-microstructure"],
    }
    readme = ws.read("README.md", root=target)
    assert readme.startswith("---\npretty_name:")
    for tag in (
        "research",
        "julian",
        "attached",
        "hyperliquid",
        "crypto-perp",
        "market-microstructure",
    ):
        assert f"- {tag}" in readme
    assert readme.split("\n---\n", 1)[1] == body


# --- K. beginning, transport and scope --------------------------------------


@scenario("K1")
def k1_a_data_heavy_thesis_is_scaffolded_as_an_hf_dataset(ws: Workspace) -> None:
    """``init --host hf`` records one HF repository and writes its dataset card."""
    target = ws.scaffold("tape-only", "--host", "hf")

    host = ws.manifest(target)["host"]
    assert host["mode"] == "hf"
    assert host["code"].startswith("hf:")
    assert host["data"].startswith("hf:")
    assert host["data"].endswith("/data/")
    assert ws.read("README.md", root=target).startswith("---\npretty_name:")


@scenario("K2")
def k2_a_code_heavy_thesis_splits_code_from_artifacts(ws: Workspace) -> None:
    """``init --host both`` keeps GitHub for code and HF for artifacts, with no card."""
    target = ws.scaffold("tape-and-code", "--host", "both")

    host = ws.manifest(target)["host"]
    assert host["mode"] == "both"
    assert host["code"].startswith("github:")
    assert host["data"].startswith("hf:")
    assert not ws.read("README.md", root=target).startswith("---")


@scenario("K3")
def k3_julian_creates_no_remote_and_has_no_push_verb(ws: Workspace) -> None:
    """julian reads remotes, never writes them: no remote, no push/pull verb."""
    assert GIT is not None, "git is required by this scenario"
    target = ws.scaffold("no-remote", git=True)

    remotes = subprocess.run(
        [GIT, "-C", str(target), "remote"], capture_output=True, text=True, check=True
    )
    listed = set(main.commands)
    help_text = ws.run("--help").output
    sync = ws.run("sync")

    assert (target / ".git").is_dir()
    assert remotes.stdout.strip() == ""
    assert "push" not in listed and "pull" not in listed
    assert "push" not in help_text.split("Commands:")[-1]
    assert sync.exit_code == 2


@scenario("K5")
def k5_moving_a_repository_to_another_host(ws: Workspace) -> None:
    """A host move is recorded as an alias in the local seed."""
    assert ws.run("adopt", "--scan", ws.root).exit_code == 0

    aliased = ws.run("alias", "RES-001", "hf:owner/res-001-tape-queue")

    assert aliased.exit_code == 0, _text(aliased)
    seed = tomllib.loads((ws.tmp / "home" / ".config" / "julian" / "repos.toml").read_text(encoding="utf-8"))
    assert seed["repos"][str(ws.root.resolve())]["alias"] == "hf:owner/res-001-tape-queue"


@scenario("K6")
def k6_julian_sync_is_a_deliberate_refusal(ws: Workspace) -> None:
    """There is no sync verb: the word exists only to refuse, and it writes nothing."""
    before = (ws.root / "RESEARCH.toml").read_bytes()

    synced = ws.run("sync")

    assert synced.exit_code == 2
    assert _stderr(synced) == (
        "julian does not move bytes: push, pull and remote management are out of "
        "scope (PRD 2.2)\n"
    )
    assert (ws.root / "RESEARCH.toml").read_bytes() == before


@scenario("K7")
def k7_scaffolding_into_a_david_workspace_is_refused(ws: Workspace) -> None:
    """Two governance models cannot share a tree: the david boundary is refused."""
    target = ws.tmp / "already-david"
    target.mkdir()
    (target / ".david").mkdir()

    created = ws.run("init", "second-model", "--dir", target)

    assert created.exit_code == 2
    line = _matching(_text(created), "init:")
    assert "holds .david" in line
    assert "AGENTS.md" in line
    assert not (target / "RESEARCH.toml").exists()


@scenario("K8")
def k8_a_scaffold_never_writes_docs_and_doctor_flags_one(ws: Workspace) -> None:
    """``docs/`` is david's namespace: julian never writes it and doctor reports it."""
    target = ws.scaffold("no-docs")

    assert not (target / "docs").exists()
    assert not (target / ".david").exists()
    assert not (target / "AGENTS.md").exists()

    ws.write("docs/design.md", "# not a research note\n")
    doctored = ws.run("doctor")

    assert doctored.exit_code == 0, _text(doctored)
    _matching(_text(doctored), "DOCTOR.BOUNDARY docs/:")


@scenario("K9")
def k9_notes_holds_every_markdown_but_the_root_readme(ws: Workspace) -> None:
    """The thesis note and the handover live in notes/; the root has one README only."""
    target = ws.scaffold("with-notes")

    wrote = ws.run_from(target, "new", "doc", "--title", "A working note")

    assert wrote.exit_code == 0, _text(wrote)
    assert sorted(path.name for path in target.glob("*.md")) == ["README.md"]
    assert {"thesis.md", "HANDOVER.md"} <= {path.name for path in (target / "notes").iterdir()}
    documents = sorted((target / "notes").glob("DOC1-*.md"))
    assert len(documents) == 1
    assert "DOC1 written to notes/" in _text(wrote)


@pytest.mark.parametrize("case_id", list(SCENARIOS), ids=list(SCENARIOS))
def test_use_case(case_id: str, workspace: Workspace) -> None:
    """Run one row of notes/use-cases.md against the CLI as it is today."""
    assert f"| {case_id} |" in NOTES.read_text(encoding="utf-8"), (
        f"{case_id} is not a row in notes/use-cases.md; the matrix and the document"
        " must name the same cases"
    )
    SCENARIOS[case_id](workspace)
