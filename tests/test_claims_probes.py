"""Tests for :mod:`julian.claims` — claim freezes, the protocol lock and probes.

The conformance fixture is the starting point for every scenario that is about a
*state*, because its digests are real: ``C1@rev2`` is already frozen with the
protocol digest of ``notes/protocol-c1-rev2.json``, ``C2@rev1`` is a draft carrying
the same fields, and ``P2`` is a refuted probe. Tests copy it into ``tmp_path``
first; nothing here edits the fixture.

Properties the tests hold down, because they are the contracts of the card:

* a refusal never writes — the manifest's bytes are compared before and after;
* an identical freeze is a no-op down to the byte, and a different body for an
  already-frozen revision is refused (a freeze is not an edit);
* an anchor tag is created once at the freeze commit and is never moved by a
  later freeze after HEAD moves;
* a recorded probe result is append-only, and a refutation cascades depth-first
  to the confirmatory run, its Finding and the Verdict that cites it.
"""

from __future__ import annotations

import json
import tomllib
import pathlib
import shutil
import subprocess

import pytest
from click.testing import CliRunner

from julian import claims, hashing, manifest, validate
from julian.cli import main

FIXTURE = pathlib.Path(__file__).parent / "fixtures" / "conformance_repo"

#: The evidence file every probe test hashes; any real file would do.
EVIDENCE = "notes/evidence/p1-interarrival.txt"


# --- helpers ---------------------------------------------------------------


def _copy(tmp_path: pathlib.Path) -> pathlib.Path:
    """A writable copy of the conformance fixture."""
    target = tmp_path / "repo"
    shutil.copytree(FIXTURE, target)
    return target


def _manifest_bytes(root: pathlib.Path) -> bytes:
    return (root / "RESEARCH.toml").read_bytes()


def _parsed(root: pathlib.Path) -> dict:
    import tomllib

    return tomllib.loads((root / "RESEARCH.toml").read_text(encoding="utf-8"))


def _claim(root: pathlib.Path, claim_id: str, rev: int) -> dict:
    parsed = _parsed(root)
    for entry in parsed["claim"]:
        if entry["id"] == claim_id and entry["rev"] == rev:
            return entry
    raise AssertionError(f"{claim_id}@rev{rev} not in manifest")


def _probe(root: pathlib.Path, probe_id: str) -> dict:
    for entry in _parsed(root)["probe"]:
        if entry["id"] == probe_id:
            return entry
    raise AssertionError(f"probe {probe_id} not in manifest")


def _codes(diagnostics) -> list[str]:
    return [diagnostic.code for diagnostic in diagnostics]


def _edit_claim(root: pathlib.Path, claim_id: str, rev: int, **fields) -> None:
    """Rewrite one claim entry's fields through the tomlkit seam."""
    document, problems = manifest.load(root / "RESEARCH.toml")
    assert problems == [], problems
    assert document is not None
    for entry in document["claim"]:
        if entry["id"] == claim_id and int(entry["rev"]) == rev:
            for key, value in fields.items():
                entry[key] = value
            break
    else:  # pragma: no cover - a fixture bug, not a behaviour
        raise AssertionError(f"{claim_id}@rev{rev} not found")
    manifest.dump(document, root / "RESEARCH.toml")


def _add_probe(root: pathlib.Path, probe_id: str, subject: str) -> None:
    """Append a declared probe, the way ``new probe`` would."""
    document, problems = manifest.load(root / "RESEARCH.toml")
    assert problems == [], problems
    assert document is not None
    manifest.array_of_tables(document, "probe").append(
        {
            "id": probe_id,
            "subject": subject,
            "question": "Is the apparatus what the thesis assumes?",
            "state": "declared",
            "result": "",
            "evidence_sha256": "",
        }
    )
    manifest.dump(document, root / "RESEARCH.toml")


def _git(root: pathlib.Path, *args: str) -> str:
    done = subprocess.run(
        ["git", *args], cwd=root, capture_output=True, text=True, check=False
    )
    assert done.returncode == 0, done.stderr or done.stdout
    return done.stdout.strip()


def _init_repo(root: pathlib.Path) -> None:
    _git(root, "init", "-q")
    _git(root, "add", "-A")
    _git(
        root,
        "-c",
        "user.name=Julian Test",
        "-c",
        "user.email=julian-test@example.invalid",
        "commit",
        "-q",
        "-m",
        "fixture",
    )


def _commit(root: pathlib.Path, message: str) -> str:
    (root / "notes" / "progress.md").write_text(f"{message}\n", encoding="utf-8")
    _git(root, "add", "-A")
    _git(
        root,
        "-c",
        "user.name=Julian Test",
        "-c",
        "user.email=julian-test@example.invalid",
        "commit",
        "-q",
        "-m",
        message,
    )
    return _git(root, "rev-parse", "HEAD")


def _tag_commit(root: pathlib.Path, tag: str) -> str:
    return _git(root, "rev-parse", f"{tag}^{{commit}}")


def _stderr(result) -> str:
    """Click 8.2+ keeps stderr apart; older releases mix it into ``output``."""
    return result.stderr if result.stderr is not None else result.output


# --- freeze: idempotence and refusal ---------------------------------------


def test_identical_freeze_is_a_byte_identical_noop(tmp_path: pathlib.Path) -> None:
    """The fixture's C1@rev2 is already frozen with this exact protocol."""
    root = _copy(tmp_path)
    before = _manifest_bytes(root)

    assert claims.freeze(root, "C1@rev2", "notes/protocol-c1-rev2.json") == []

    assert _manifest_bytes(root) == before
    # No git repository exists in this copy: an identical freeze must not need one.
    assert not (root / ".git").exists()


def test_changed_body_for_a_frozen_revision_is_refused(tmp_path: pathlib.Path) -> None:
    root = _copy(tmp_path)
    _edit_claim(
        root,
        "C1",
        2,
        statement="A different statement that would quietly move the goalposts.",
    )
    before = _manifest_bytes(root)

    diagnostics = claims.freeze(root, "C1@rev2", "notes/protocol-c1-rev2.json")

    assert _codes(diagnostics) == ["CLAIM.FROZEN_DIFFERS"]
    assert diagnostics[0].subject == "C1@rev2"
    assert _manifest_bytes(root) == before


def test_missing_falsifier_is_incomplete_and_names_the_field(
    tmp_path: pathlib.Path,
) -> None:
    root = _copy(tmp_path)
    _edit_claim(root, "C2", 1, falsifier="")
    before = _manifest_bytes(root)

    diagnostics = claims.freeze(root, "C2@rev1", "notes/protocol-c2-draft.json")

    assert _codes(diagnostics) == ["CLAIM.INCOMPLETE"]
    assert "falsifier" in diagnostics[0].hint
    assert diagnostics[0].subject == "C2@rev1"
    assert _manifest_bytes(root) == before


def test_freeze_without_protocol_is_refused(tmp_path: pathlib.Path) -> None:
    root = _copy(tmp_path)
    before = _manifest_bytes(root)

    diagnostics = claims.freeze(root, "C2@rev1", None)

    assert _codes(diagnostics) == ["CLAIM.NO_PROTOCOL"]
    assert "protocol" in diagnostics[0].hint.lower()
    assert _manifest_bytes(root) == before


def test_empty_protocol_is_invalid(tmp_path: pathlib.Path) -> None:
    root = _copy(tmp_path)
    (root / "notes" / "empty-protocol.json").write_text("{}\n", encoding="utf-8")
    before = _manifest_bytes(root)

    diagnostics = claims.freeze(root, "C2@rev1", "notes/empty-protocol.json")

    assert _codes(diagnostics) == ["CLAIM.PROTOCOL_INVALID"]
    assert diagnostics[0].subject == "notes/empty-protocol.json"
    assert _manifest_bytes(root) == before


def test_scalar_protocol_is_invalid(tmp_path: pathlib.Path) -> None:
    root = _copy(tmp_path)
    (root / "notes" / "list-protocol.json").write_text("[1, 2, 3]\n", encoding="utf-8")

    diagnostics = claims.freeze(root, "C2@rev1", "notes/list-protocol.json")

    assert _codes(diagnostics) == ["CLAIM.PROTOCOL_INVALID"]


def test_malformed_ref_is_refused(tmp_path: pathlib.Path) -> None:
    root = _copy(tmp_path)

    diagnostics = claims.freeze(root, "C1", "notes/protocol-c1-rev2.json")

    assert _codes(diagnostics) == ["CLAIM.REF"]


# --- freeze: the draft and the anchor --------------------------------------


def test_freezing_a_draft_writes_the_lock_and_creates_the_tag(
    tmp_path: pathlib.Path,
) -> None:
    root = _copy(tmp_path)
    _init_repo(root)
    protocol = json.loads(
        (root / "notes" / "protocol-c2-draft.json").read_text(encoding="utf-8")
    )
    protocol_digest = hashing.protocol_digest(protocol)

    assert claims.freeze(root, "C2@rev1", "notes/protocol-c2-draft.json") == []

    entry = _claim(root, "C2", 1)
    assert entry["state"] == "frozen"
    assert entry["protocol"] == protocol_digest
    assert entry["anchor"] == "tag:freeze/res-001/C2/rev1"
    assert entry["sha256"] == hashing.claim_digest(
        entry["statement"], entry["falsifier"], entry["decision"], protocol_digest
    )
    assert _git(root, "tag", "--list").splitlines() == ["freeze/res-001/C2/rev1"]
    # The anchor must point at a commit that CONTAINS the frozen body: a tag on
    # the pre-freeze HEAD would anchor a tree where the claim is still a draft.
    anchored = _git(root, "show", "freeze/res-001/C2/rev1:RESEARCH.toml")
    committed = tomllib.loads(anchored)
    entry_at_tag = [c for c in committed["claim"] if c["id"] == "C2"][0]
    assert entry_at_tag["state"] == "frozen"
    assert entry_at_tag["anchor"] == "tag:freeze/res-001/C2/rev1"
    # The comment above the draft survives the rewrite.
    text = (root / "RESEARCH.toml").read_text(encoding="utf-8")
    assert "# A draft has no freeze anchor yet" in text


def test_a_superseded_revision_keeps_its_anchor_resolvable(
    tmp_path: pathlib.Path,
) -> None:
    """R2.2: a later revision freezes on top, and the earlier one still resolves.

    The manifest holds only the current revision, so "stays resolvable" means the
    superseded revision is still reachable through the anchor its freeze created:
    the tag exists, it resolves to its own commit, and the body at that commit is
    the frozen revision, not the draft that replaced it.
    """
    root = _copy(tmp_path)
    _init_repo(root)
    assert claims.freeze(root, "C2@rev1", "notes/protocol-c2-draft.json") == []
    first_tag = claims.anchor_tag("RES-001", "C2", 1)
    first_commit = _git(root, "rev-list", "-n1", first_tag)

    document, problems = manifest.load(root / "RESEARCH.toml")
    assert problems == []
    assert document is not None
    first = [
        entry
        for entry in document["claim"]
        if entry["id"] == "C2" and int(entry["rev"]) == 1
    ][0]
    manifest.array_of_tables(document, "claim").append(
        {
            "id": "C2",
            "rev": 2,
            "state": "draft",
            "statement": first["statement"],
            "falsifier": first["falsifier"],
            "decision": first["decision"],
            "protocol": "",
            "anchor": "unfrozen",
            "sha256": "",
            "supersedes": "C2@rev1",
        }
    )
    manifest.dump(document, root / "RESEARCH.toml")

    assert claims.freeze(root, "C2@rev2", "notes/protocol-c2-draft.json") == []

    assert _claim(root, "C2", 1)["state"] == "frozen"
    assert _claim(root, "C2", 2)["supersedes"] == "C2@rev1"
    assert _git(root, "tag", "--list", first_tag) == first_tag
    assert _git(root, "rev-list", "-n1", first_tag) == first_commit
    anchored = tomllib.loads(_git(root, "show", f"{first_tag}:RESEARCH.toml"))
    entry_at_tag = [entry for entry in anchored["claim"] if entry["id"] == "C2"][0]
    assert entry_at_tag["rev"] == 1
    assert entry_at_tag["state"] == "frozen"


def test_toml_protocol_is_supported(tmp_path: pathlib.Path) -> None:
    root = _copy(tmp_path)
    _init_repo(root)
    (root / "notes" / "protocol.toml").write_text(
        '[thresholds]\naccept_auc = 0.55\n', encoding="utf-8"
    )

    assert claims.freeze(root, "C2@rev1", "notes/protocol.toml") == []

    expected = hashing.protocol_digest({"thresholds": {"accept_auc": 0.55}})
    assert _claim(root, "C2", 1)["protocol"] == expected


def test_anchor_does_not_move_when_head_moves(tmp_path: pathlib.Path) -> None:
    """An anchor points at the freeze, not at whatever HEAD is later."""
    root = _copy(tmp_path)
    _init_repo(root)
    assert claims.freeze(root, "C2@rev1", "notes/protocol-c2-draft.json") == []
    tag = "freeze/res-001/C2/rev1"
    anchored = _tag_commit(root, tag)
    assert anchored == _git(root, "rev-parse", "HEAD")

    later = _commit(root, "a commit after the freeze")
    assert later != anchored
    before = _manifest_bytes(root)

    assert claims.freeze(root, "C2@rev1", "notes/protocol-c2-draft.json") == []

    assert _tag_commit(root, tag) == anchored
    assert _manifest_bytes(root) == before


def test_existing_tag_is_reported_and_never_moved(tmp_path: pathlib.Path) -> None:
    """A draft whose anchor already exists is a finding, not a silent overwrite."""
    root = _copy(tmp_path)
    _init_repo(root)
    tag = "freeze/res-001/C2/rev1"
    assert claims.gitops.create_tag(root, tag) is None
    anchored = _tag_commit(root, tag)
    before = _manifest_bytes(root)

    diagnostics = claims.freeze(root, "C2@rev1", "notes/protocol-c2-draft.json")

    assert _codes(diagnostics) == ["GIT.TAG_EXISTS"]
    assert _tag_commit(root, tag) == anchored
    assert _manifest_bytes(root) == before
    assert _claim(root, "C2", 1)["state"] == "draft"


# --- probes: append-only ---------------------------------------------------


def test_refuting_a_declared_probe_records_result_and_evidence(
    tmp_path: pathlib.Path,
) -> None:
    root = _copy(tmp_path)
    _add_probe(root, "P9", "thesis")

    diagnostics = claims.probe_refute(
        root, "P9", "the converter drops every 10th row", EVIDENCE
    )

    assert diagnostics == []
    entry = _probe(root, "P9")
    assert entry["state"] == "refuted"
    assert entry["result"] == "the converter drops every 10th row"
    assert entry["evidence"] == EVIDENCE
    digest, problems = hashing.sha256_file(root / EVIDENCE)
    assert problems == []
    assert entry["evidence_sha256"] == digest


def test_confirming_a_declared_probe_records_it(tmp_path: pathlib.Path) -> None:
    root = _copy(tmp_path)
    _add_probe(root, "P9", "thesis")

    assert claims.probe_confirm(root, "P9", "row counts match", EVIDENCE) == []

    assert _probe(root, "P9")["state"] == "confirmed"


def test_a_confirmed_probe_can_be_refuted_later(tmp_path: pathlib.Path) -> None:
    """Superseding a confirmation is the whole point of the cascade.

    A probe confirmed today can be refuted by a better measurement tomorrow; the
    runs that trusted it are then invalidated append-only. Blocking this would
    make a wrong apparatus assumption permanent — the exact failure the Probe
    object exists to prevent. What stays immutable is a REFUTED probe, and a
    recorded result is never silently rewritten.
    """
    root = _copy(tmp_path)
    _add_probe(root, "P9", "thesis")
    assert claims.probe_confirm(root, "P9", "row counts match", EVIDENCE) == []

    diagnostics = claims.probe_refute(root, "P9", "a later recount disagrees", EVIDENCE)

    assert _codes(diagnostics) == []
    assert _probe(root, "P9")["state"] == "refuted"
    assert _probe(root, "P9")["result"] == "a later recount disagrees"


def test_confirming_twice_is_immutable(tmp_path: pathlib.Path) -> None:
    root = _copy(tmp_path)
    _add_probe(root, "P9", "thesis")
    assert claims.probe_confirm(root, "P9", "row counts match", EVIDENCE) == []
    before = _manifest_bytes(root)

    diagnostics = claims.probe_confirm(root, "P9", "row counts match again", EVIDENCE)

    assert _codes(diagnostics) == ["PROBE.IMMUTABLE"]
    assert _manifest_bytes(root) == before


def test_refuted_probe_cannot_return_to_confirmed(tmp_path: pathlib.Path) -> None:
    root = _copy(tmp_path)
    _add_probe(root, "P9", "thesis")
    assert claims.probe_refute(root, "P9", "gap found", EVIDENCE) == []
    before = _manifest_bytes(root)

    diagnostics = claims.probe_confirm(root, "P9", "actually fine", EVIDENCE)

    assert _codes(diagnostics) == ["PROBE.IMMUTABLE"]
    assert _manifest_bytes(root) == before
    assert _probe(root, "P9")["state"] == "refuted"


def test_unknown_probe_and_missing_evidence_are_refused(
    tmp_path: pathlib.Path,
) -> None:
    root = _copy(tmp_path)
    _add_probe(root, "P9", "thesis")
    before = _manifest_bytes(root)

    assert _codes(claims.probe_confirm(root, "PX", "x", EVIDENCE)) == ["PROBE.UNKNOWN"]
    assert _codes(claims.probe_confirm(root, "P9", "x", "notes/absent.txt")) == [
        "PROBE.EVIDENCE"
    ]
    assert _codes(claims.probe_confirm(root, "P9", "   ", EVIDENCE)) == ["PROBE.RESULT"]
    assert _manifest_bytes(root) == before


# --- probes: the cascade ---------------------------------------------------


def test_refuting_a_pin_probe_cascades_to_run_finding_and_verdict(
    tmp_path: pathlib.Path,
) -> None:
    """R_CONF_1 consumed tape_raw; F1 derives from it; V1 cites F1."""
    root = _copy(tmp_path)
    _add_probe(root, "P3", "pin:tape_raw")

    diagnostics = claims.probe_refute(
        root, "P3", "the bbo channel is a 5 s sweep, not 0.1 s", EVIDENCE
    )

    assert [diagnostic.code for diagnostic in diagnostics] == ["PROBE.CASCADE"] * 3
    assert [diagnostic.subject for diagnostic in diagnostics] == [
        "R_CONF_1",
        "F1",
        "V1",
    ]
    assert all(diagnostic.severity == "warn" for diagnostic in diagnostics)
    assert _probe(root, "P3")["state"] == "refuted"


def test_cascade_ignores_exploratory_and_verification_runs(
    tmp_path: pathlib.Path,
) -> None:
    """R_EXP_1 is exploratory and R_VER_1 is a verification run: neither cascades."""
    root = _copy(tmp_path)
    _add_probe(root, "P3", "pin:tape_raw")

    subjects = {
        diagnostic.subject
        for diagnostic in claims.probe_refute(root, "P3", "sampling is unconfirmed", EVIDENCE)
    }

    assert subjects == {"R_CONF_1", "F1", "V1"}


def test_cascade_walks_depth_first_once(tmp_path: pathlib.Path) -> None:
    """A second finding and a shared verdict do not duplicate the cascade."""
    root = _copy(tmp_path)
    _add_probe(root, "P3", "pin:tape_raw")
    document, problems = manifest.load(root / "RESEARCH.toml")
    assert problems == [], problems
    assert document is not None
    manifest.array_of_tables(document, "finding").append(
        {
            "id": "F2",
            "run": "R_CONF_1",
            "claim": "C1@rev2",
            "state": "provisional",
            "tier": "proxy",
            "statement": "a second result from the same run",
            "ablations": [],
            "sample": {},
            "exclusions": [],
            "outputs": {},
        }
    )
    manifest.dump(document, root / "RESEARCH.toml")

    diagnostics = claims.probe_refute(root, "P3", "sampling is unconfirmed", EVIDENCE)

    assert [diagnostic.subject for diagnostic in diagnostics] == [
        "R_CONF_1",
        "F1",
        "V1",
        "F2",
    ]
    assert len({diagnostic.subject for diagnostic in diagnostics}) == 4


# --- the CLI ---------------------------------------------------------------


def test_cli_freeze_succeeds_on_an_identical_revision(
    tmp_path: pathlib.Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    root = _copy(tmp_path)
    before = _manifest_bytes(root)
    monkeypatch.chdir(root)

    result = CliRunner().invoke(
        main, ["freeze", "C1@rev2", "--protocol", "notes/protocol-c1-rev2.json"]
    )

    assert result.exit_code == 0, _stderr(result)
    assert _stderr(result) == ""
    assert "C1@rev2" in result.output
    assert _manifest_bytes(root) == before


@pytest.mark.parametrize(
    "argv, prepare, code",
    [
        (
            ["freeze", "C1@rev2", "--protocol", "notes/protocol-c1-rev2.json"],
            lambda root: _edit_claim(root, "C1", 2, decision="a different decision"),
            "CLAIM.FROZEN_DIFFERS",
        ),
        (
            ["freeze", "C2@rev1", "--protocol", "notes/protocol-c2-draft.json"],
            lambda root: _edit_claim(root, "C2", 1, falsifier=""),
            "CLAIM.INCOMPLETE",
        ),
        (
            ["freeze", "C2@rev1"],
            lambda root: None,
            "CLAIM.NO_PROTOCOL",
        ),
        (
            ["freeze", "C2@rev1", "--protocol", "notes/empty-protocol.json"],
            lambda root: (root / "notes" / "empty-protocol.json").write_text(
                "{}\n", encoding="utf-8"
            ),
            "CLAIM.PROTOCOL_INVALID",
        ),
        (
            ["probe", "confirm", "P2", "--result", "actually fine", "--evidence", EVIDENCE],
            lambda root: None,
            "PROBE.IMMUTABLE",
        ),
    ],
)
def test_cli_refusals_exit_2_with_the_code(
    tmp_path: pathlib.Path,
    monkeypatch: pytest.MonkeyPatch,
    argv: list[str],
    prepare,
    code: str,
) -> None:
    root = _copy(tmp_path)
    prepare(root)
    before = _manifest_bytes(root)
    monkeypatch.chdir(root)

    result = CliRunner().invoke(main, argv)

    assert result.exit_code == 2, _stderr(result)
    assert code in _stderr(result)
    assert result.stdout == ""
    assert _manifest_bytes(root) == before


def test_cli_probe_refute_prints_the_cascade_and_exits_0(
    tmp_path: pathlib.Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    root = _copy(tmp_path)
    _add_probe(root, "P3", "pin:tape_raw")
    monkeypatch.chdir(root)

    result = CliRunner().invoke(
        main,
        [
            "probe",
            "refute",
            "P3",
            "--result",
            "the feed is a 5 s sweep",
            "--evidence",
            EVIDENCE,
        ],
    )

    assert result.exit_code == 0, _stderr(result)
    for subject in ("R_CONF_1", "F1", "V1"):
        assert f"PROBE.CASCADE: {subject}" in result.output
    assert _probe(root, "P3")["state"] == "refuted"


def test_probe_group_without_a_subcommand_exits_2(
    tmp_path: pathlib.Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    root = _copy(tmp_path)
    monkeypatch.chdir(root)

    result = CliRunner().invoke(main, ["probe"])

    assert result.exit_code == 2
    assert "confirm, refute" in _stderr(result)


def test_a_second_revision_coexists_with_the_first_and_checks_clean(
    tmp_path: pathlib.Path,
) -> None:
    """R2.2: rev 1 and rev 2 are separate tables; `check` accepts both."""
    root = _copy(tmp_path)
    _init_repo(root)
    assert claims.freeze(root, "C2@rev1", "notes/protocol-c2-draft.json") == []
    document, problems = manifest.load(root / "RESEARCH.toml")
    assert problems == [] and document is not None
    first = [entry for entry in document["claim"] if entry["id"] == "C2"][0]
    manifest.array_of_tables(document, "claim").append(
        {
            "id": "C2",
            "rev": 2,
            "state": "draft",
            "statement": first["statement"],
            "falsifier": first["falsifier"],
            "decision": first["decision"],
            "protocol": "",
            "anchor": "unfrozen",
            "sha256": "",
            "supersedes": "C2@rev1",
        }
    )
    manifest.dump(document, root / "RESEARCH.toml")
    assert claims.freeze(root, "C2@rev2", "notes/protocol-c2-draft.json") == []

    diagnostics = validate.check(root)

    assert [diagnostic.code for diagnostic in diagnostics] == []


# --- revisions: `new claim --rev`, `claim supersede`, `claim diff` ----------


def _cli(monkeypatch: pytest.MonkeyPatch, root: pathlib.Path, *argv: str):
    monkeypatch.chdir(root)
    return CliRunner().invoke(main, list(argv))


def _write_protocol(root: pathlib.Path, name: str, mapping: dict) -> str:
    (root / "notes" / name).write_text(
        json.dumps(mapping, indent=2) + "\n", encoding="utf-8"
    )
    return hashing.protocol_digest(mapping)


def _frozen_successor(
    root: pathlib.Path, monkeypatch: pytest.MonkeyPatch, protocol: str
) -> None:
    """C2@rev1 frozen, C2@rev2 minted through the CLI and frozen on the same protocol."""
    assert claims.freeze(root, "C2@rev1", protocol) == []
    minted = _cli(
        monkeypatch, root, "new", "claim", "--rev", "C2@rev2", "--title", "Revised."
    )
    assert minted.exit_code == 0, _stderr(minted)
    assert claims.freeze(root, "C2@rev2", protocol) == []


def test_plan_revision_names_the_next_revision_and_what_it_supersedes(
    tmp_path: pathlib.Path,
) -> None:
    root = _copy(tmp_path)

    plan, problems = claims.plan_revision(root, "C2@rev2")

    assert problems == []
    assert plan == claims.RevisionPlan("C2", 2, "C2@rev1")
    assert claims.plan_revision(root, supersedes="C2@rev1") == (plan, [])
    assert claims.plan_revision(root, "C2@rev2", "C2@rev1") == (plan, [])


def test_new_claim_rev_mints_the_next_revision_as_a_draft(
    tmp_path: pathlib.Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    root = _copy(tmp_path)
    manifest_path = root / "RESEARCH.toml"
    manifest_path.write_text(
        manifest_path.read_text(encoding="utf-8").replace(
            "# A draft has no freeze anchor yet",
            "# operator note: keep me\n# A draft has no freeze anchor yet",
            1,
        ),
        encoding="utf-8",
    )
    first = _claim(root, "C2", 1)

    result = _cli(
        monkeypatch,
        root,
        "new",
        "claim",
        "--rev",
        "C2@rev2",
        "--title",
        "The fee-adjusted version.",
    )

    assert result.exit_code == 0, _stderr(result)
    assert "C2@rev2 (claim) added to RESEARCH.toml" in result.stdout
    second = _claim(root, "C2", 2)
    assert second["state"] == "draft"
    assert second["statement"] == "The fee-adjusted version."
    assert second["supersedes"] == "C2@rev1"
    assert second["protocol"] == "" and second["anchor"] == "" and second["sha256"] == ""
    assert _claim(root, "C2", 1) == first
    assert "operator note: keep me" in manifest_path.read_text(encoding="utf-8")


def test_new_claim_supersedes_derives_the_id_and_the_revision(
    tmp_path: pathlib.Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    root = _copy(tmp_path)

    result = _cli(
        monkeypatch,
        root,
        "new",
        "claim",
        "--supersedes",
        "C2@rev1",
        "--title",
        "The fee-adjusted version.",
    )

    assert result.exit_code == 0, _stderr(result)
    assert "C2@rev2 (claim) added to RESEARCH.toml" in result.stdout
    assert _claim(root, "C2", 2)["supersedes"] == "C2@rev1"
    assert [entry["rev"] for entry in _parsed(root)["claim"] if entry["id"] == "C2"] == [
        1,
        2,
    ]


@pytest.mark.parametrize(
    "argv",
    [
        ("new", "claim", "--rev", "C2@rev3"),
        ("new", "claim", "--rev", "C2@rev1"),
        ("new", "claim", "--supersedes", "C2@rev2"),
        ("new", "claim", "--rev", "C1@rev4"),
    ],
)
def test_new_claim_rev_refuses_a_revision_that_is_not_the_next(
    tmp_path: pathlib.Path, monkeypatch: pytest.MonkeyPatch, argv: tuple[str, ...]
) -> None:
    root = _copy(tmp_path)
    before = _manifest_bytes(root)

    result = _cli(monkeypatch, root, *argv)

    assert result.exit_code == 2, _stderr(result)
    assert "CLAIM.REV" in _stderr(result)
    assert result.stdout == ""
    assert _manifest_bytes(root) == before


@pytest.mark.parametrize(
    "argv",
    [
        ("new", "claim", "--rev", "C9@rev2"),
        ("new", "claim", "--supersedes", "C9@rev1"),
    ],
)
def test_new_claim_rev_refuses_an_id_with_no_claim_table(
    tmp_path: pathlib.Path, monkeypatch: pytest.MonkeyPatch, argv: tuple[str, ...]
) -> None:
    root = _copy(tmp_path)
    before = _manifest_bytes(root)

    result = _cli(monkeypatch, root, *argv)

    assert result.exit_code == 2, _stderr(result)
    assert "CLAIM.UNKNOWN" in _stderr(result)
    assert _manifest_bytes(root) == before


@pytest.mark.parametrize(
    "argv, code",
    [
        (("new", "claim", "--rev", "C1@rev3", "--supersedes", "C2@rev1"), "CLAIM.REV"),
        (("new", "claim", "--rev", "C2"), "CLAIM.REF"),
        (("new", "claim", "--supersedes", "C2"), "CLAIM.REF"),
    ],
)
def test_new_claim_rev_refuses_disagreeing_ids_and_malformed_refs(
    tmp_path: pathlib.Path,
    monkeypatch: pytest.MonkeyPatch,
    argv: tuple[str, ...],
    code: str,
) -> None:
    root = _copy(tmp_path)
    before = _manifest_bytes(root)

    result = _cli(monkeypatch, root, *argv)

    assert result.exit_code == 2, _stderr(result)
    assert code in _stderr(result)
    assert _manifest_bytes(root) == before


def test_supersede_keeps_the_earlier_revision_and_its_anchor(
    tmp_path: pathlib.Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """R2.2: superseding moves only the state; rev 1 and its anchor still resolve."""
    root = _copy(tmp_path)
    _init_repo(root)
    assert claims.freeze(root, "C2@rev1", "notes/protocol-c2-draft.json") == []
    first_tag = claims.anchor_tag("RES-001", "C2", 1)
    first_commit = _tag_commit(root, first_tag)
    frozen_first = _claim(root, "C2", 1)
    minted = _cli(
        monkeypatch, root, "new", "claim", "--rev", "C2@rev2", "--title", "Revised."
    )
    assert minted.exit_code == 0, _stderr(minted)
    assert claims.freeze(root, "C2@rev2", "notes/protocol-c2-draft.json") == []

    result = _cli(monkeypatch, root, "claim", "supersede", "C2@rev1")

    assert result.exit_code == 0, _stderr(result)
    assert "C2@rev1 superseded" in result.stdout
    assert _claim(root, "C2", 1) == {**frozen_first, "state": "superseded"}
    assert _claim(root, "C2", 2)["state"] == "frozen"
    assert _git(root, "tag", "--list", first_tag) == first_tag
    assert _tag_commit(root, first_tag) == first_commit
    anchored = tomllib.loads(_git(root, "show", f"{first_tag}:RESEARCH.toml"))
    at_tag = [
        entry
        for entry in anchored["claim"]
        if entry["id"] == "C2" and entry["rev"] == 1
    ][0]
    assert at_tag["state"] == "frozen"
    assert at_tag["anchor"] == f"tag:{first_tag}"
    assert validate.check(root) == []


def test_supersede_moves_an_adjudicated_revision(
    tmp_path: pathlib.Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    root = _copy(tmp_path)
    _init_repo(root)
    _frozen_successor(root, monkeypatch, "notes/protocol-c2-draft.json")
    _edit_claim(root, "C2", 1, state="adjudicated")

    diagnostics = claims.supersede(root, "C2@rev1")

    assert diagnostics == []
    assert _claim(root, "C2", 1)["state"] == "superseded"


def test_supersede_refuses_while_no_later_revision_is_on_record(
    tmp_path: pathlib.Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    root = _copy(tmp_path)
    _init_repo(root)
    assert claims.freeze(root, "C2@rev1", "notes/protocol-c2-draft.json") == []
    before = _manifest_bytes(root)

    diagnostics = claims.supersede(root, "C2@rev1")

    assert _codes(diagnostics) == ["CLAIM.NO_SUCCESSOR"]
    assert "C2@rev2" in diagnostics[0].hint
    assert _manifest_bytes(root) == before
    result = _cli(monkeypatch, root, "claim", "supersede", "C2@rev1")
    assert result.exit_code == 2
    assert "CLAIM.NO_SUCCESSOR" in _stderr(result)
    assert result.stdout == ""


@pytest.mark.parametrize("state", ["draft", "superseded", "withdrawn"])
def test_supersede_refuses_a_state_the_lifecycle_does_not_allow(
    tmp_path: pathlib.Path, monkeypatch: pytest.MonkeyPatch, state: str
) -> None:
    root = _copy(tmp_path)
    _init_repo(root)
    _frozen_successor(root, monkeypatch, "notes/protocol-c2-draft.json")
    _edit_claim(root, "C2", 1, state=state)
    before = _manifest_bytes(root)

    diagnostics = claims.supersede(root, "C2@rev1")

    assert _codes(diagnostics) == ["CLAIM.STATE"]
    assert state in diagnostics[0].hint
    assert _manifest_bytes(root) == before


@pytest.mark.parametrize(
    "ref, code",
    [("C1", "CLAIM.REF"), ("C9@rev1", "CLAIM.UNKNOWN"), ("C1@rev9", "CLAIM.UNKNOWN")],
)
def test_supersede_refuses_a_malformed_or_unknown_ref(
    tmp_path: pathlib.Path, ref: str, code: str
) -> None:
    root = _copy(tmp_path)
    before = _manifest_bytes(root)

    diagnostics = claims.supersede(root, ref)

    assert _codes(diagnostics) == [code]
    assert _manifest_bytes(root) == before


def test_claim_diff_shows_every_field_and_the_protocol_leaves(
    tmp_path: pathlib.Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    root = _copy(tmp_path)
    _init_repo(root)
    first_protocol = _write_protocol(
        root,
        "protocol-c2-rev1.json",
        {"thresholds": {"accept_auc": 0.55, "min_ticks": 500}, "exclusions": ["auction"]},
    )
    second_protocol = _write_protocol(
        root,
        "protocol-c2-rev2.json",
        {
            "thresholds": {"accept_auc": 0.6, "min_ticks": 500},
            "fee_model": {"taker_bps": 4.5},
        },
    )
    assert claims.freeze(root, "C2@rev1", "notes/protocol-c2-rev1.json") == []
    first = _claim(root, "C2", 1)
    minted = _cli(
        monkeypatch,
        root,
        "new",
        "claim",
        "--rev",
        "C2@rev2",
        "--title",
        "The fee-adjusted statement.",
    )
    assert minted.exit_code == 0, _stderr(minted)
    _edit_claim(
        root, "C2", 2, falsifier=first["falsifier"], decision=first["decision"]
    )
    assert claims.freeze(root, "C2@rev2", "notes/protocol-c2-rev2.json") == []
    second = _claim(root, "C2", 2)

    result = _cli(monkeypatch, root, "claim", "diff", "C2@rev1", "C2@rev2")

    assert result.exit_code == 0, _stderr(result)
    assert result.stdout.splitlines() == [
        "C2@rev1 -> C2@rev2",
        "  state: unchanged",
        "  statement: changed",
        f"    - {first['statement']}",
        "    + The fee-adjusted statement.",
        "  falsifier: unchanged",
        "  decision: unchanged",
        f"  protocol: {first_protocol} -> {second_protocol}",
        "  anchor: tag:freeze/res-001/C2/rev1 -> tag:freeze/res-001/C2/rev2",
        f"  sha256: {first['sha256']} -> {second['sha256']}",
        "  supersedes: (none) -> C2@rev1",
        "protocol JSON (notes/protocol-c2-rev1.json -> notes/protocol-c2-rev2.json):",
        '  - exclusions: ["auction"]',
        "  + fee_model.taker_bps: 4.5",
        "  ~ thresholds.accept_auc: 0.55 -> 0.6",
    ]


def test_claim_diff_of_one_revision_against_itself_is_all_unchanged(
    tmp_path: pathlib.Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    root = _copy(tmp_path)

    result = _cli(monkeypatch, root, "claim", "diff", "C1@rev2", "C1@rev2")

    assert result.exit_code == 0, _stderr(result)
    lines = result.stdout.splitlines()
    assert lines[0] == "C1@rev2 -> C1@rev2"
    assert [line for line in lines[1:9] if line.endswith(": unchanged")] == lines[1:9]
    assert lines[9] == (
        "protocol JSON (notes/protocol-c1-rev2.json -> notes/protocol-c1-rev2.json):"
        " no leaf changed"
    )
    assert len(lines) == 10


def test_claim_diff_reports_a_protocol_file_that_is_not_on_record(
    tmp_path: pathlib.Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    root = _copy(tmp_path)
    (root / "notes" / "protocol-c2-draft.json").unlink()

    result = _cli(monkeypatch, root, "claim", "diff", "C1@rev2", "C2@rev1")

    assert result.exit_code == 0, _stderr(result)
    assert "  protocol: " in result.stdout
    assert (
        "protocol JSON: not compared (no protocol file on record for C2@rev1)"
        in result.stdout
    )


@pytest.mark.parametrize(
    "argv, code",
    [
        (("claim", "diff", "C1@rev1", "C1@rev2"), "CLAIM.UNKNOWN"),
        (("claim", "diff", "C1", "C1@rev2"), "CLAIM.REF"),
        (("claim", "diff", "C9@rev1", "C1@rev2"), "CLAIM.UNKNOWN"),
    ],
)
def test_claim_diff_refuses_unknown_and_malformed_refs(
    tmp_path: pathlib.Path,
    monkeypatch: pytest.MonkeyPatch,
    argv: tuple[str, ...],
    code: str,
) -> None:
    root = _copy(tmp_path)

    result = _cli(monkeypatch, root, *argv)

    assert result.exit_code == 2, _stderr(result)
    assert code in _stderr(result)
    assert result.stdout == ""


def test_claim_group_without_a_subcommand_exits_2(
    tmp_path: pathlib.Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    root = _copy(tmp_path)

    result = _cli(monkeypatch, root, "claim")

    assert result.exit_code == 2
    assert "diff, supersede" in _stderr(result)
