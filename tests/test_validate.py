"""Tests for the pure validation engine (PRD §6.4, §6.3, §7).

Every rule is proved by constructing :class:`julian.validate.Facts` directly and
mutating exactly one fact; the fixture-backed tests use a copy of
``tests/fixtures/conformance_repo`` under ``tmp_path`` when they need a second
directory. Nothing here touches the network.
"""

from __future__ import annotations

import copy
import hashlib
import io
import json
import shutil
import tomllib
from pathlib import Path

import pytest

from julian import validate

FIXTURE = Path(__file__).resolve().parent / "fixtures" / "conformance_repo"
RUN_IDS = ("R_CONF_1", "R_EXP_1", "R_VER_1")
DEPENDENCY = "github:owner/res-004-mev@r3"


# --- fact builders ---------------------------------------------------------


def _manifest() -> dict:
    return tomllib.loads((FIXTURE / "RESEARCH.toml").read_text(encoding="utf-8"))


def _runs() -> dict:
    return {
        run_id: tomllib.loads(
            (FIXTURE / "runs" / run_id / "manifest.toml").read_text(encoding="utf-8")
        )
        for run_id in RUN_IDS
    }


def _digest(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _pin_checks() -> dict[str, str]:
    return {entry["name"]: validate.PIN_MATCH for entry in _manifest()["data"]}


def _dependency_checks() -> dict[str, str]:
    return {DEPENDENCY: validate.PIN_MATCH}


def _manifest_digests() -> dict[str, str]:
    return {
        run_id: _digest(FIXTURE / "runs" / run_id / "manifest.toml")
        for run_id in RUN_IDS
    }


def _files() -> tuple[str, ...]:
    return tuple(
        sorted(
            path.relative_to(FIXTURE).as_posix()
            for path in FIXTURE.rglob("*")
            if path.is_file()
        )
    )


def _facts(**overrides) -> validate.Facts:
    """Return fixture-derived facts; each call gets its own deep copies."""
    manifest = _manifest()
    defaults = {
        "manifest": manifest,
        "runs": _runs(),
        "probe_states": {probe["id"]: probe["state"] for probe in manifest["probe"]},
        "pin_checks": _pin_checks(),
        "dependency_checks": _dependency_checks(),
        "protocols": {
            "C1@rev2": json.loads(
                (FIXTURE / "notes" / "protocol-c1-rev2.json").read_text(encoding="utf-8")
            )
        },
        "readme": (FIXTURE / "README.md").read_text(encoding="utf-8"),
        "handover": copy.deepcopy(manifest.get("handover")),
        "manifest_digests": _manifest_digests(),
        "output_durability": {},
        "files": _files(),
        "now": None,
    }
    defaults.update(overrides)
    return validate.Facts(**defaults)


def _entry(manifest: dict, kind: str, ident: str, key: str = "id") -> dict:
    for entry in manifest[kind]:
        if entry.get(key) == ident:
            return entry
    raise AssertionError(f"no {kind} entry {ident!r}")


def _codes(diagnostics) -> list[str]:
    return [diagnostic.code for diagnostic in diagnostics]


def _errors(diagnostics) -> list:
    return [diagnostic for diagnostic in diagnostics if diagnostic.is_error]


def _subjects(diagnostics, code: str) -> list[str]:
    return sorted(
        diagnostic.subject for diagnostic in diagnostics if diagnostic.code == code
    )


def _has(diagnostics, code: str, subject: str) -> bool:
    return any(
        diagnostic.code == code and diagnostic.subject == subject
        for diagnostic in diagnostics
    )


# --- (a) the untouched fixture is clean ------------------------------------


def test_fixture_evaluate_has_no_errors() -> None:
    diagnostics = validate.evaluate(_facts())
    assert _errors(diagnostics) == []
    assert diagnostics == []


def test_fixture_check_has_no_errors() -> None:
    diagnostics = validate.check(FIXTURE)
    assert _errors(diagnostics) == []
    assert diagnostics == []


def test_load_facts_reports_no_problems_on_the_fixture() -> None:
    facts, problems = validate.load_facts(FIXTURE)
    assert problems == []
    assert facts is not None
    assert facts.pin_checks == _pin_checks()
    assert facts.dependency_checks == _dependency_checks()
    assert facts.manifest_digests == _manifest_digests()


# --- (b) one test per rule -------------------------------------------------


def test_pin_mismatch_is_an_error_naming_the_pin() -> None:
    facts = _facts(pin_checks={**_pin_checks(), "tape_raw": validate.PIN_MISMATCH})
    diagnostics = _errors(validate.evaluate(facts))
    assert _subjects(diagnostics, "PIN.MISMATCH") == ["tape_raw"]
    assert "re-hash" in next(
        diagnostic.hint for diagnostic in diagnostics if diagnostic.code == "PIN.MISMATCH"
    )


def test_dependency_mismatch_is_a_pin_mismatch_naming_the_dependency() -> None:
    facts = _facts(
        dependency_checks={DEPENDENCY: validate.PIN_MISMATCH}
    )
    diagnostics = _errors(validate.evaluate(facts))
    assert _has(diagnostics, "PIN.MISMATCH", DEPENDENCY)


def test_missing_pin_member_is_an_error() -> None:
    facts = _facts(pin_checks={**_pin_checks(), "tape_1s": validate.PIN_MISSING})
    diagnostics = _errors(validate.evaluate(facts))
    assert _subjects(diagnostics, "PIN.MISSING") == ["tape_1s"]


def test_remote_pin_that_was_never_verified_is_an_error() -> None:
    manifest = _manifest()
    _entry(manifest, "data", "tape_1s", key="name")["verified"] = False
    diagnostics = _errors(validate.evaluate(_facts(manifest=manifest)))
    assert _subjects(diagnostics, "PIN.REMOTE_UNVERIFIABLE") == ["tape_1s"]


def test_finding_over_a_failed_run_is_an_orphan() -> None:
    runs = _runs()
    runs["R_CONF_1"]["state"] = "failed"
    diagnostics = _errors(validate.evaluate(_facts(runs=runs)))
    assert _subjects(diagnostics, "FINDING.ORPHAN") == ["F1"]


def test_a_confirmatory_run_over_a_changed_pin_cannot_be_verified() -> None:
    """R4.2: the run's inputs are its pins, so a moved fingerprint refuses it.

    The run names the pins it consumed; when one no longer matches the bytes on
    disk the build fails on that pin, and a run that cannot pass the gate is not
    verifiable, whatever its own manifest says.
    """
    runs = _runs()
    assert "tape_1s" in runs["R_CONF_1"]["pins"]
    checks = _pin_checks()
    checks["tape_1s"] = validate.PIN_MISMATCH

    diagnostics = _errors(validate.evaluate(_facts(pin_checks=checks)))

    assert _subjects(diagnostics, "PIN.MISMATCH") == ["tape_1s"]


def test_a_verdict_over_a_finding_whose_run_was_invalidated_cannot_stand() -> None:
    """R5.2: invalidating the run orphans the Finding, and the Verdict with it.

    V1 is accepted and cites F1. Once F1's run is invalidated the Finding is an
    orphan, so the gate refuses the corpus and the accepted Verdict cannot be
    honoured — the error is what stops it, not a rewrite of the Verdict.
    """
    runs = _runs()
    runs["R_CONF_1"]["state"] = "invalidated"
    manifest = _manifest()
    verdict = _entry(manifest, "verdict", "V1")
    assert verdict["findings"] == ["F1"]
    assert verdict["state"] == "accepted"

    diagnostics = _errors(validate.evaluate(_facts(runs=runs)))

    assert _subjects(diagnostics, "FINDING.ORPHAN") == ["F1"]


def test_finding_over_an_exploratory_run_cannot_be_attested() -> None:
    runs = _runs()
    runs["R_CONF_1"]["class"] = "exploratory"
    diagnostics = _errors(validate.evaluate(_facts(runs=runs)))
    assert _subjects(diagnostics, "FINDING.ORPHAN") == ["F1"]


def test_verification_run_from_a_dirty_tree_is_an_error() -> None:
    runs = _runs()
    runs["R_VER_1"]["tree"] = "dirty"
    diagnostics = _errors(validate.evaluate(_facts(runs=runs)))
    assert _subjects(diagnostics, "RUN.DIRTY_TREE") == ["R_VER_1"]


def test_confirmatory_run_against_an_unfrozen_claim_is_an_error() -> None:
    manifest = _manifest()
    _entry(manifest, "claim", "C1")["state"] = "draft"
    diagnostics = _errors(validate.evaluate(_facts(manifest=manifest)))
    assert _subjects(diagnostics, "CLAIM.UNFROZEN") == ["C1"]


def test_claim_body_edited_after_the_anchor_is_protocol_drift() -> None:
    facts = _facts(protocols={"C1@rev2": {"splits": "different from the frozen protocol"}})
    diagnostics = _errors(validate.evaluate(facts))
    assert _subjects(diagnostics, "CLAIM.PROTOCOL_DRIFT") == ["C1"]


def test_refuted_probe_blocks_the_runs_that_consumed_its_pin() -> None:
    facts = _facts(probe_states={"P1": "declared", "P2": "refuted"})
    diagnostics = _errors(validate.evaluate(facts))
    assert _subjects(diagnostics, "PROBE.BLOCKING") == ["R_CONF_1", "R_VER_1"]


def test_verdict_above_its_weakest_finding_is_an_error() -> None:
    manifest = _manifest()
    _entry(manifest, "verdict", "V1")["tier"] = "direct"
    diagnostics = _errors(validate.evaluate(_facts(manifest=manifest)))
    assert _subjects(diagnostics, "VERDICT.TIER") == ["V1"]


def test_verdict_over_an_unresolved_ablation_ceiling_is_an_error() -> None:
    manifest = _manifest()
    _entry(manifest, "finding", "F1")["tier"] = "direct"
    _entry(manifest, "finding", "F1")["ablations"] = [
        {"name": "no fee model", "ceiling": "proxy", "resolved": False}
    ]
    _entry(manifest, "verdict", "V1")["tier"] = "direct"
    diagnostics = _errors(validate.evaluate(_facts(manifest=manifest)))
    assert _subjects(diagnostics, "VERDICT.TIER") == ["V1"]


def test_verdict_citing_no_finding_may_only_be_inconclusive() -> None:
    manifest = _manifest()
    _entry(manifest, "verdict", "V1")["findings"] = []
    diagnostics = _errors(validate.evaluate(_facts(manifest=manifest)))
    assert _subjects(diagnostics, "VERDICT.NO_FINDING") == ["V1"]


def test_release_over_an_unverified_pin_is_an_error() -> None:
    manifest = _manifest()
    _entry(manifest, "data", "tape_1s", key="name")["verified"] = False
    diagnostics = _errors(validate.evaluate(_facts(manifest=manifest)))
    assert _subjects(diagnostics, "RELEASE.UNVERIFIED_PIN") == ["REL1"]


def test_release_over_a_local_only_output_is_an_error() -> None:
    manifest = _manifest()
    digest = _entry(manifest, "finding", "F1")["outputs"]["summary"]
    facts = _facts(manifest=manifest, output_durability={digest: False})
    diagnostics = _errors(validate.evaluate(facts))
    assert _subjects(diagnostics, "RELEASE.LOCAL_ONLY_OUTPUT") == ["REL1"]


def test_release_over_an_edited_run_manifest_is_drift() -> None:
    digests = _manifest_digests()
    digests["R_CONF_1"] = "0" * 64
    diagnostics = _errors(validate.evaluate(_facts(manifest_digests=digests)))
    assert _subjects(diagnostics, "RELEASE.MANIFEST_DRIFT") == ["REL1"]


def test_open_high_review_blocks_the_promotion_it_inspects() -> None:
    manifest = _manifest()
    review = _entry(manifest, "review", "RV1")
    review["state"] = "open"
    review["severity"] = "high"
    diagnostics = _errors(validate.evaluate(_facts(manifest=manifest)))
    assert _subjects(diagnostics, "REVIEW.BLOCKING") == ["F1"]


# --- (c) cascades ----------------------------------------------------------


def test_refuted_probe_cascades_in_chain_order() -> None:
    manifest = _manifest()
    _entry(manifest, "probe", "P2")["subject"] = "pin:tape_raw"
    diagnostics = validate.evaluate(_facts(manifest=manifest))
    chain = [
        (diagnostic.code, diagnostic.subject)
        for diagnostic in diagnostics
        if diagnostic.code.startswith("CASCADE.PROBE")
    ]
    assert chain == [
        ("CASCADE.PROBE_RUN", "R_CONF_1"),
        ("CASCADE.PROBE_FINDING", "F1"),
        ("CASCADE.PROBE_VERDICT", "V1"),
        ("CASCADE.PROBE_RELEASE", "REL1"),
    ]
    assert all(
        diagnostic.severity == "warn"
        for diagnostic in diagnostics
        if diagnostic.code.startswith("CASCADE.")
    )


def test_pin_diamond_reports_each_descendant_once() -> None:
    manifest = _manifest()
    manifest["data"].append(
        {"name": "pin_root", "invalidated": True, "parents": []}
    )
    manifest["data"].append({"name": "pin_a", "parents": ["pin_root"]})
    manifest["data"].append({"name": "pin_b", "parents": ["pin_root"]})
    manifest["data"].append({"name": "pin_d", "parents": ["pin_a", "pin_b"]})
    diagnostics = validate.evaluate(_facts(manifest=manifest))
    assert _subjects(diagnostics, "CASCADE.PIN_DESCENDANT") == [
        "pin_a",
        "pin_b",
        "pin_d",
    ]


# --- (c2) a derived dataset's provenance (S21) -----------------------------

DERIVED_DATASET = {
    "id": "panel",
    "repo": "hf:owner/res-001-tape-queue-panel",
    "role": "derived",
    "revision": "r1",
    "visibility": "public",
}


def _derived(manifest: dict, **keys) -> dict:
    """Append one ``[[dataset]]`` entry carrying S21's provenance keys."""
    entry = {**DERIVED_DATASET, **keys}
    manifest.setdefault("dataset", []).append(entry)
    return entry


def _pin(manifest: dict, name: str, **keys) -> dict:
    """Append one ``[[data]]`` pin."""
    entry = {"name": name, **keys}
    manifest["data"].append(entry)
    return entry


def _hint(diagnostics, code: str) -> str:
    return next(diagnostic.hint for diagnostic in diagnostics if diagnostic.code == code)


def test_a_derived_dataset_with_no_producer_is_refused() -> None:
    """S21 rule 1: a derived dataset names the run that produced it."""
    manifest = _manifest()
    _derived(manifest, derived_from=["tape_raw"])
    diagnostics = _errors(validate.evaluate(_facts(manifest=manifest)))
    assert _subjects(diagnostics, "DS.PRODUCER") == ["panel"]
    assert "no producer" in _hint(diagnostics, "DS.PRODUCER")


def test_a_draft_producer_is_refused_naming_the_run() -> None:
    """S21 rule 1: only a verified run can produce a dataset."""
    manifest = _manifest()
    _derived(manifest, derived_from=["tape_raw"], producer="R_EXP_1")
    runs = _runs()
    runs["R_EXP_1"]["state"] = "draft"

    diagnostics = _errors(validate.evaluate(_facts(manifest=manifest, runs=runs)))

    assert _subjects(diagnostics, "DS.PRODUCER") == ["panel"]
    hint = _hint(diagnostics, "DS.PRODUCER")
    assert "R_EXP_1" in hint and "draft" in hint


def test_a_producer_this_manifest_does_not_record_is_refused() -> None:
    manifest = _manifest()
    _derived(manifest, derived_from=["tape_raw"], producer="run:R_GHOST")
    diagnostics = _errors(validate.evaluate(_facts(manifest=manifest)))
    assert _subjects(diagnostics, "DS.PRODUCER") == ["panel"]
    assert "R_GHOST" in _hint(diagnostics, "DS.PRODUCER")


def test_a_verified_producer_and_known_sources_are_clean() -> None:
    """S21's shape: a derived dataset over pins this manifest holds."""
    manifest = _manifest()
    _derived(manifest, derived_from=["tape_raw"], producer="R_CONF_1")
    assert validate.evaluate(_facts(manifest=manifest)) == []


def test_an_unknown_derived_from_names_the_edge() -> None:
    """S21 rule 2: every derived_from name must be a pin of this manifest."""
    manifest = _manifest()
    _derived(manifest, derived_from=["tape_raw", "ghost"], producer="R_CONF_1")

    diagnostics = _errors(validate.evaluate(_facts(manifest=manifest)))

    assert _subjects(diagnostics, "DS.PROVENANCE") == ["panel"]
    assert "panel -> ghost" in _hint(diagnostics, "DS.PROVENANCE")


def test_a_derived_from_that_closes_a_cycle_is_ds_cycle() -> None:
    """A derived dataset built from its own pin has no first input."""
    manifest = _manifest()
    _derived(manifest, derived_from=["panel_out"], producer="R_CONF_1")
    _pin(manifest, "panel_out", dataset="panel", parents=["tape_raw"])

    diagnostics = _errors(validate.evaluate(_facts(manifest=manifest)))

    assert _subjects(diagnostics, "DS.CYCLE") == ["panel"]
    assert "panel_out" in _hint(diagnostics, "DS.CYCLE")
    assert "dataset:panel -> panel_out -> dataset:panel" in _hint(diagnostics, "DS.CYCLE")


def test_a_mutual_provenance_cycle_between_two_datasets_is_ds_cycle() -> None:
    manifest = _manifest()
    _derived(manifest, derived_from=["panel_b_out"], producer="R_CONF_1")
    manifest["dataset"].append(
        {
            "id": "panel_b",
            "repo": "hf:owner/res-001-tape-queue-panel-b",
            "role": "derived",
            "revision": "r1",
            "visibility": "public",
            "derived_from": ["panel_out"],
            "producer": "R_CONF_1",
        }
    )
    _pin(manifest, "panel_out", dataset="panel", parents=["tape_raw"])
    _pin(manifest, "panel_b_out", dataset="panel_b", parents=["tape_raw"])

    diagnostics = _errors(validate.evaluate(_facts(manifest=manifest)))

    assert _subjects(diagnostics, "DS.CYCLE") == ["panel", "panel_b"]


def test_provenance_on_a_captured_dataset_is_refused() -> None:
    """S21 rule 3: the other roles may not carry either key."""
    manifest = _manifest()
    _derived(
        manifest,
        role="captured",
        derived_from=["tape_raw"],
        producer="R_CONF_1",
    )

    diagnostics = _errors(validate.evaluate(_facts(manifest=manifest)))

    assert _subjects(diagnostics, "DS.PROVENANCE") == ["panel"]
    hint = _hint(diagnostics, "DS.PROVENANCE")
    assert "derived_from" in hint and "captured" in hint


def test_a_producer_alone_on_a_reference_dataset_is_refused() -> None:
    manifest = _manifest()
    _derived(manifest, role="reference", producer="R_CONF_1")
    diagnostics = _errors(validate.evaluate(_facts(manifest=manifest)))
    assert _subjects(diagnostics, "DS.PROVENANCE") == ["panel"]
    assert "producer" in _hint(diagnostics, "DS.PROVENANCE")


def test_invalidating_a_parent_pin_reports_the_derived_pin_and_the_consuming_run() -> None:
    """R16.3: the derived pin and the run that read it are invalidated together.

    The walk is the existing ``parents`` one — the derived dataset adds no
    second mechanism; this test only adds the run the walk has to name.
    """
    manifest = _manifest()
    _derived(manifest, derived_from=["tape_raw"], producer="R_CONF_1")
    _pin(manifest, "panel_out", dataset="panel", parents=["tape_raw"])
    _entry(manifest, "data", "tape_raw", key="name")["invalidated"] = True
    runs = _runs()
    runs["R_PANEL"] = {
        "id": "R_PANEL",
        "class": "exploratory",
        "state": "recorded",
        "pins": ["panel_out"],
    }

    diagnostics = validate.evaluate(_facts(manifest=manifest, runs=runs))

    assert _subjects(diagnostics, "CASCADE.PIN_DESCENDANT") == [
        "panel_out",
        "tape_1s",
    ]
    assert _subjects(diagnostics, "CASCADE.PIN_RUN") == [
        "R_CONF_1",
        "R_EXP_1",
        "R_PANEL",
        "R_VER_1",
    ]
    hints = {d.subject: d.hint for d in diagnostics if d.code == "CASCADE.PIN_RUN"}
    assert "panel_out" in hints["R_PANEL"] and "tape_raw" in hints["R_PANEL"]
    assert all(not d.is_error for d in diagnostics if d.code == "CASCADE.PIN_RUN")


PROVENANCE_BLOCK = """
[[dataset]]
id           = "panel"
repo         = "hf:owner/res-001-tape-queue-panel"
role         = "derived"
revision     = "r1"
visibility   = "public"
derived_from = ["tape_raw"]
producer     = "{producer}"

[[data]]
name       = "panel_out"
dataset    = "panel"
collection = false
sha256     = "{digest}"
bytes      = 128
complete   = true
gaps       = []
fidelity   = "derived panel output"
replicated = false
verified   = false
path       = "data/panel_out/panel.csv"
"""


def _append(root: Path, text: str) -> None:
    """Append a TOML fragment to the study manifest."""
    path = root / "RESEARCH.toml"
    current = path.read_text(encoding="utf-8")
    path.write_text(current.rstrip("\n") + "\n" + text, encoding="utf-8", newline="\n")


def _absent_derived_study(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, producer: str
) -> Path:
    """A fixture copy declaring a derived dataset that is not on this machine."""
    monkeypatch.setenv("JULIAN_DATA_HOME", str(tmp_path / "datahome"))
    root = tmp_path / "repo"
    shutil.copytree(FIXTURE, root)
    _append(root, PROVENANCE_BLOCK.format(producer=producer, digest="b" * 64))
    return root


def test_an_absent_derived_dataset_still_reports_its_provenance(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """R16.4: no local bytes is PIN.LOCAL_ABSENT, and the provenance is judged.

    The bytes are not needed to record or to gate the chain, so a dataset that
    is absent on this machine still fails on a producer that is not verified.
    """
    root = _absent_derived_study(tmp_path, monkeypatch, producer="R_EXP_1")

    diagnostics = validate.check(root)

    absent = [d for d in diagnostics if d.code == "PIN.LOCAL_ABSENT"]
    assert [d.subject for d in absent] == ["panel_out"]
    assert all(not d.is_error for d in absent)
    assert _subjects(diagnostics, "DS.PRODUCER") == ["panel"]
    assert "R_EXP_1" in _hint(diagnostics, "DS.PRODUCER")


def test_a_clean_derived_dataset_that_is_absent_checks_green(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """R16.4's other half: absence is a warning, and valid provenance adds none."""
    root = _absent_derived_study(tmp_path, monkeypatch, producer="R_CONF_1")

    diagnostics = validate.check(root)

    assert _errors(diagnostics) == []
    assert [d.subject for d in diagnostics if d.code == "PIN.LOCAL_ABSENT"] == [
        "panel_out"
    ]
    assert not [d for d in diagnostics if d.code.startswith("DS.")]


# --- (d) deterministic ordering -------------------------------------------


def test_evaluate_is_deterministic_and_errors_come_first() -> None:
    manifest = _manifest()
    _entry(manifest, "probe", "P2")["subject"] = "pin:tape_raw"
    facts = _facts(manifest=manifest, probe_states={"P1": "declared", "P2": "refuted"})
    first = validate.evaluate(facts)
    second = validate.evaluate(facts)
    assert first == second
    severities = [diagnostic.severity for diagnostic in first]
    assert "warn" in severities and "error" in severities
    assert severities.index("warn") > max(
        index for index, severity in enumerate(severities) if severity == "error"
    )
    assert first == sorted(
        first,
        key=lambda diagnostic: (
            0 if diagnostic.is_error else 1,
            validate.CASCADE_ORDER.index(diagnostic.code)
            if diagnostic.code in validate.CASCADE_ORDER
            else 0,
            diagnostic.code,
            diagnostic.subject,
            diagnostic.hint,
        ),
    )


# --- (e) purity -----------------------------------------------------------


def test_evaluate_never_touches_the_filesystem(monkeypatch) -> None:
    facts, problems = validate.load_facts(FIXTURE)
    assert problems == [] and facts is not None

    def forbidden(*args, **kwargs):
        raise AssertionError("evaluate touched the filesystem")

    monkeypatch.setattr("builtins.open", forbidden)
    monkeypatch.setattr(io, "open", forbidden)
    assert validate.evaluate(facts) == []


# --- (f) gate -------------------------------------------------------------


def test_gate_release_blocks_an_unverified_pin_but_freeze_does_not() -> None:
    manifest = _manifest()
    _entry(manifest, "data", "tape_1s", key="name")["verified"] = False
    facts = _facts(manifest=manifest)
    release = validate.gate(facts, "release")
    assert "RELEASE.UNVERIFIED_PIN" in _codes(release)
    assert all(diagnostic.is_error for diagnostic in release)
    freeze = validate.gate(facts, "freeze")
    assert "RELEASE.UNVERIFIED_PIN" not in _codes(freeze)


def test_gate_rejects_an_unknown_transition() -> None:
    with pytest.raises(ValueError):
        validate.gate(_facts(), "publish")


# --- (g) doctor -----------------------------------------------------------


def test_doctor_reports_the_boundary_and_a_duplicate_readme_as_warnings(
    tmp_path: Path,
) -> None:
    repo = tmp_path / "repo"
    shutil.copytree(FIXTURE, repo)
    (repo / "docs").mkdir()
    (repo / "docs" / "notes.md").write_text("# not julian's namespace\n", encoding="utf-8")
    (repo / "notes" / "README.md").write_text("# second front page\n", encoding="utf-8")

    facts, problems = validate.load_facts(repo)
    assert problems == [] and facts is not None
    diagnostics = validate.doctor(facts)
    boundary = [d for d in diagnostics if d.code == "DOCTOR.BOUNDARY"]
    duplicate = [d for d in diagnostics if d.code == "README.DUPLICATE"]
    assert [d.subject for d in boundary] == ["docs/"]
    assert [d.subject for d in duplicate] == ["notes/README.md"]
    assert all(not diagnostic.is_error for diagnostic in diagnostics)
    assert _errors(validate.check(repo)) == []


def test_doctor_warns_on_stale_runs_template_drift_and_single_copy_pins(
    tmp_path: Path,
) -> None:
    manifest = _manifest()
    manifest["template"] = "res-v2"
    facts = _facts(manifest=manifest, files=_files() + (".gitignore", "stray.csv"))
    diagnostics = validate.doctor(facts)
    assert all(not diagnostic.is_error for diagnostic in diagnostics)
    assert _subjects(diagnostics, "DOCTOR.TEMPLATE") == ["res-v2"]
    assert _subjects(diagnostics, "DOCTOR.UNMANAGED") == ["stray.csv"]
    assert _subjects(diagnostics, "DOCTOR.SINGLE_COPY") == ["legacy_feed"]
    assert "R_VER_1" in _subjects(diagnostics, "RUN.STALE")
    assert _has(diagnostics, "DOC.HANDOVER_STALE", "DOC1")


def test_a_run_listed_without_its_manifest_is_an_error(tmp_path: pathlib.Path) -> None:
    """The index is a summary; the manifest is the record.

    Deleting runs/<id>/manifest.toml while [[run]] still claims a verified
    confirmatory run must fail closed: nothing is left to re-derive the numbers
    from, and a summary line is not evidence.
    """
    root = tmp_path / "repo"
    shutil.copytree(FIXTURE, root)
    (root / "runs" / "R_CONF_1" / "manifest.toml").unlink()

    diagnostics = validate.check(root)
    missing = [d for d in diagnostics if d.code == "RUN.NO_MANIFEST"]

    assert [d.subject for d in missing] == ["R_CONF_1"]
    assert missing[0].severity == "error"


def test_an_exploratory_run_without_its_manifest_is_only_a_warning(
    tmp_path: pathlib.Path,
) -> None:
    root = tmp_path / "repo"
    shutil.copytree(FIXTURE, root)
    (root / "runs" / "R_EXP_1" / "manifest.toml").unlink()

    diagnostics = validate.check(root)
    missing = [d for d in diagnostics if d.code == "RUN.NO_MANIFEST"]

    assert [d.subject for d in missing] == ["R_EXP_1"]
    assert missing[0].severity == "warn"


# --- git-lfs pointers surface through load_facts and check -----------------


def test_a_pointer_pin_is_never_silently_a_match(tmp_path: Path) -> None:
    """An unfetched pointer is PIN.LFS_POINTER, not a clean re-hash."""
    root = tmp_path / "repo"
    shutil.copytree(FIXTURE, root)
    member = root / "data" / "tape_1s" / "bars-1s.csv"
    member.write_bytes(
        b"version https://git-lfs.github.com/spec/v1\n"
        b"oid sha256:" + b"0" * 64 + b"\n"
        b"size 4096\n"
    )

    facts, problems = validate.load_facts(root)
    assert problems == [] and facts is not None
    assert facts.pin_checks["tape_1s"] == validate.PIN_LFS_POINTER

    diagnostics = validate.check(root)
    pointer = [d for d in diagnostics if d.code == "PIN.LFS_POINTER"]
    assert [d.subject for d in pointer] == ["tape_1s"]
    assert pointer[0].is_error
    assert not any(
        d.code == "PIN.MISMATCH" and d.subject == "tape_1s" for d in diagnostics
    )


def test_release_gate_reads_a_dataset_pins_derived_remote() -> None:
    """S16: a dataset pin records no remote; the gate derives it from the dataset."""
    manifest = _manifest()
    manifest["dataset"] = [
        {
            "id": "raw",
            "repo": "hf:owner/data-repo",
            "role": "captured",
            "revision": "3f9c1ab",
            "visibility": "public",
        }
    ]
    pin = _entry(manifest, "data", "tape_1s", key="name")
    pin["dataset"] = "raw"
    pin["remote"] = ""

    diagnostics = _errors(validate.evaluate(_facts(manifest=manifest)))
    assert _subjects(diagnostics, "RELEASE.UNVERIFIED_PIN") == []

    pin["verified"] = False
    diagnostics = _errors(validate.evaluate(_facts(manifest=manifest)))
    assert _subjects(diagnostics, "RELEASE.UNVERIFIED_PIN") == ["REL1"]


def test_release_gate_refuses_a_self_pin_with_no_remote_even_when_flagged_verified() -> None:
    """R3.2: no remote copy refuses the gate, whatever the verified flag says."""
    manifest = _manifest()
    pin = _entry(manifest, "data", "tape_1s", key="name")
    pin["remote"] = ""

    diagnostics = _errors(validate.evaluate(_facts(manifest=manifest)))
    assert _subjects(diagnostics, "RELEASE.UNVERIFIED_PIN") == ["REL1"]


def test_release_gate_refuses_a_pin_on_the_self_dataset_with_no_recorded_remote() -> None:
    """R11.1: the implicit self dataset derives no remote."""
    manifest = _manifest()
    pin = _entry(manifest, "data", "tape_1s", key="name")
    pin["dataset"] = "self"
    pin["remote"] = ""

    diagnostics = _errors(validate.evaluate(_facts(manifest=manifest)))
    assert _subjects(diagnostics, "RELEASE.UNVERIFIED_PIN") == ["REL1"]


def test_two_revisions_of_one_claim_resolve_by_the_revision_a_run_names() -> None:
    """A Claim's identity is (id, rev): rev1 and rev2 coexist and a run names its own."""
    manifest = _manifest()
    frozen = _entry(manifest, "claim", "C1")
    manifest["claim"].insert(0, {**copy.deepcopy(frozen), "rev": 1, "state": "superseded"})

    diagnostics = _errors(validate.evaluate(_facts(manifest=manifest)))

    assert _subjects(diagnostics, "CLAIM.UNFROZEN") == []
    assert _subjects(diagnostics, "CLAIM.PROTOCOL_DRIFT") == []


def test_a_confirmatory_run_naming_a_superseded_revision_is_still_refused() -> None:
    manifest = _manifest()
    frozen = _entry(manifest, "claim", "C1")
    manifest["claim"].insert(0, {**copy.deepcopy(frozen), "rev": 1, "state": "superseded"})
    runs = _runs()
    runs["R_CONF_1"]["claim"] = "C1@rev1"

    diagnostics = _errors(validate.evaluate(_facts(manifest=manifest, runs=runs)))

    assert _subjects(diagnostics, "CLAIM.UNFROZEN") == ["C1"]


def test_doctor_does_not_call_two_claim_revisions_a_duplicate() -> None:
    manifest = _manifest()
    frozen = _entry(manifest, "claim", "C1")
    manifest["claim"].insert(0, {**copy.deepcopy(frozen), "rev": 1, "state": "superseded"})

    diagnostics = validate.doctor(_facts(manifest=manifest))

    assert "DOCTOR.DUPLICATE" not in _codes(diagnostics)


def test_doctor_still_calls_one_claim_revision_declared_twice_a_duplicate() -> None:
    manifest = _manifest()
    manifest["claim"].append(copy.deepcopy(_entry(manifest, "claim", "C1")))

    diagnostics = validate.doctor(_facts(manifest=manifest))

    assert _subjects(diagnostics, "DOCTOR.DUPLICATE") == ["C1@rev2"]


def test_unverified_remote_hint_names_the_revision_flag_and_the_dataset_fix() -> None:
    """The hint names the fix that works, not only `pin verify --remote`."""
    manifest = _manifest()
    _entry(manifest, "data", "tape_1s", key="name")["verified"] = False
    diagnostics = _errors(validate.evaluate(_facts(manifest=manifest)))
    hint = next(
        diagnostic.hint
        for diagnostic in diagnostics
        if diagnostic.code == "PIN.REMOTE_UNVERIFIABLE"
    )
    assert "julian pin verify tape_1s --remote" in hint
    assert "--revision" in hint
    assert "julian dataset add" in hint
    assert "julian data adopt" in hint
    assert "--dataset" in hint


# --- doctor: gitignored data and declared study code are managed -----------


def test_doctor_does_not_report_a_gitignored_file_as_unmanaged() -> None:
    facts = _facts(
        files=_files() + (".gitignore", "npz/BTC/2026-10-08.npz", "stray.csv"),
        gitignore="__pycache__/\n*.py[cod]\nnpz/\n",
    )

    diagnostics = validate.doctor(facts)

    assert _subjects(diagnostics, "DOCTOR.UNMANAGED") == ["stray.csv"]


def test_doctor_honours_gitignore_negation_and_root_anchoring() -> None:
    facts = _facts(
        files=_files() + ("keep.tmp", "drop.tmp", "build/out.bin", "pkg/build/out.bin"),
        gitignore="*.tmp\n!keep.tmp\n/build/\n",
    )

    diagnostics = validate.doctor(facts)

    assert _subjects(diagnostics, "DOCTOR.UNMANAGED") == ["keep.tmp", "pkg/build/out.bin"]


def test_doctor_keeps_the_boundary_violation_when_docs_is_gitignored() -> None:
    facts = _facts(files=_files() + ("docs/notes.md",), gitignore="docs/\n")

    diagnostics = validate.doctor(facts)

    assert _subjects(diagnostics, "DOCTOR.BOUNDARY") == ["docs/"]
    assert "docs/notes.md" not in _subjects(diagnostics, "DOCTOR.UNMANAGED")


def test_doctor_treats_conventional_code_roots_as_managed() -> None:
    facts = _facts(
        files=_files()
        + ("src/etl/load.py", "tests/test_etl.py", "fixtures/tape.json")
    )

    diagnostics = validate.doctor(facts)

    assert _subjects(diagnostics, "DOCTOR.UNMANAGED") == []


def test_doctor_treats_declared_study_code_roots_as_managed() -> None:
    manifest = _manifest()
    manifest["study"] = {"code": ["sweep_depth/", "pyproject.toml"]}
    facts = _facts(
        manifest=manifest,
        files=_files() + ("sweep_depth/sweep.py", "pyproject.toml", "other/loose.py"),
    )

    diagnostics = validate.doctor(facts)

    assert _subjects(diagnostics, "DOCTOR.UNMANAGED") == ["other/loose.py"]


def test_doctor_reads_gitignore_and_study_code_roots_from_disk(tmp_path: Path) -> None:
    repo = tmp_path / "repo"
    shutil.copytree(FIXTURE, repo)
    (repo / ".gitignore").write_text("npz/\n", encoding="utf-8")
    (repo / "npz").mkdir()
    (repo / "npz" / "2026-10-08.npz").write_bytes(b"x")
    (repo / "sweep_depth").mkdir()
    (repo / "sweep_depth" / "sweep.py").write_text("x = 1\n", encoding="utf-8")
    with (repo / "RESEARCH.toml").open("a", encoding="utf-8") as handle:
        handle.write('\n[study]\ncode = ["sweep_depth/"]\n')

    facts, problems = validate.load_facts(repo)
    assert problems == [] and facts is not None
    diagnostics = validate.doctor(facts)

    assert _subjects(diagnostics, "DOCTOR.UNMANAGED") == []


def test_unmanaged_hint_names_the_declared_code_roots() -> None:
    diagnostics = validate.doctor(_facts(files=_files() + ("loose.py",)))

    hint = next(
        diagnostic.hint
        for diagnostic in diagnostics
        if diagnostic.code == "DOCTOR.UNMANAGED"
    )
    assert "[study] code" in hint
