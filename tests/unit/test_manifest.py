"""Unit tests for the schema-3 model and the single ``tomlkit`` seam."""

from __future__ import annotations

import ast
import pathlib

import pytest
import tomlkit

from julian import SCHEMA, TEMPLATE_VERSION, manifest
from julian.model import (
    EVIDENCE_TIERS,
    THESIS_STATES,
    Claim,
    DatasetPin,
    Dependency,
    Diagnostic,
    Document,
    Finding,
    Probe,
    Release,
    Review,
    Run,
    Thesis,
    Verdict,
    can_transition,
    next_states,
    weaker_tier,
)

HEX = "a" * 64

MINIMAL = """\
schema = 3
id = "RES-012"
slug = "marbles-towhee"
title = "Marbles-Towhee quoting policy"
thesis = "active"
template = "res-v3"
tool = "julian 0.3.0"
created = "2026-12-07"
"""

CLAIM = f"""\
[[claim]]
id = "C1"
rev = 2
state = "frozen"
statement = "Requotes are gated on a relative band."
falsifier = "Any band at which replaces are indistinguishable from theta=0."
decision = "accept if edge at theta>=0.2 exceeds fill-loss cost"
protocol = "{HEX}"
anchor = "tag:freeze/res-012/C1/rev2"
sha256 = "{HEX}"
"""


def codes(text: str) -> list[str]:
    return [d.code for d in manifest.validate_shape(tomlkit.parse(text))]


def write(path: pathlib.Path, text: str) -> pathlib.Path:
    path.write_text(text, encoding="utf-8")
    return path


# --- (a) comment and order preservation ------------------------------------


COMMENTED = f"""\
# julian RESEARCH.toml — written by julian init
schema = 3
id = "RES-012"
slug = "marbles-towhee"
title = "Marbles-Towhee quoting policy"
thesis = "active"  # lifecycle state
template = "res-v3"
tool = "julian 0.3.0"
created = "2026-12-07"

# transport: set by init, do not hand-edit
[host]
mode = "github"  # github|hf|both
code = "github:owner/res-012-marbles-towhee"

[[claim]]
# the frozen proposition, never rewritten in place
id = "C1"
rev = 2
state = "frozen"
statement = "Requotes are gated on a relative band."
falsifier = "Any band at which replaces are indistinguishable from theta=0."
decision = "accept if edge at theta>=0.2 exceeds fill-loss cost"
protocol = "{HEX}"
anchor = "tag:freeze/res-012/C1/rev2"
sha256 = "{HEX}"
"""


def test_commented_manifest_round_trips_with_comments_and_order(tmp_path):
    source = write(tmp_path / "RESEARCH.toml", COMMENTED)
    doc, diagnostics = manifest.load(source)
    assert diagnostics == []
    assert doc is not None

    target = tmp_path / "out" / "RESEARCH.toml"
    target.parent.mkdir()
    manifest.dump(doc, target)
    text = target.read_text(encoding="utf-8")

    for comment in (
        "# julian RESEARCH.toml — written by julian init",
        "# transport: set by init, do not hand-edit",
        "# github|hf|both",
        "# the frozen proposition, never rewritten in place",
        "# lifecycle state",
    ):
        assert comment in text, comment

    # key order survives: host before claim, and the top-level block in order
    assert text.index("[host]") < text.index("[[claim]]")
    top = [line.split(" = ")[0] for line in text.splitlines() if " = " in line]
    for earlier, later in (("schema", "id"), ("slug", "title"), ("template", "tool")):
        assert top.index(earlier) < top.index(later)

    # no temp file is left behind by a successful atomic write
    assert sorted(p.name for p in tmp_path.iterdir() if p.is_file()) == ["RESEARCH.toml"]


# --- (b) atomic dump -------------------------------------------------------


def test_dump_failure_leaves_original_and_no_temp_file(tmp_path, monkeypatch):
    path = write(tmp_path / "RESEARCH.toml", MINIMAL)
    doc, _ = manifest.load(path)
    assert doc is not None

    def boom(*args, **kwargs):
        raise OSError("injected replace failure")

    monkeypatch.setattr(manifest.os, "replace", boom)
    with pytest.raises(OSError, match="injected replace failure"):
        manifest.dump(doc, path)

    assert path.read_text(encoding="utf-8") == MINIMAL
    assert sorted(p.name for p in tmp_path.iterdir()) == ["RESEARCH.toml"]


# --- (c) parse failures become diagnostics ---------------------------------


def test_malformed_toml_returns_parse_diagnostic(tmp_path):
    path = write(tmp_path / "RESEARCH.toml", "schema = = 3\n")
    doc, diagnostics = manifest.load(path)
    assert doc is None
    assert [d.code for d in diagnostics] == ["MANIFEST.PARSE"]
    assert diagnostics[0].is_error
    assert str(path) == diagnostics[0].subject


def test_missing_manifest_returns_missing_diagnostic(tmp_path):
    doc, diagnostics = manifest.load(tmp_path / "absent.toml")
    assert doc is None
    assert [d.code for d in diagnostics] == ["MANIFEST.MISSING"]


def test_read_run_manifest_uses_tomllib(tmp_path):
    path = write(tmp_path / "manifest.toml", 'id = "R1"\nclass = "confirmatory"\n')
    data, diagnostics = manifest.read_run_manifest(path)
    assert diagnostics == []
    assert data == {"id": "R1", "class": "confirmatory"}

    data, diagnostics = manifest.read_run_manifest(tmp_path / "absent.toml")
    assert data == {}
    assert [d.code for d in diagnostics] == ["MANIFEST.MISSING"]


# --- (d) validate_shape, one rule per test ---------------------------------


def test_valid_minimal_manifest_has_no_diagnostics():
    assert codes(MINIMAL) == []


def test_schema_must_be_three():
    assert codes(MINIMAL.replace("schema = 3", "schema = 2")) == ["MANIFEST.SCHEMA"]


def test_missing_top_level_key():
    assert codes(MINIMAL.replace('slug = "marbles-towhee"\n', "")) == ["MANIFEST.MISSING"]


def test_thesis_must_be_a_known_state():
    assert codes(MINIMAL.replace('thesis = "active"', 'thesis = "shipped"')) == [
        "MANIFEST.STATE"
    ]


def test_entry_must_be_a_table():
    assert codes(MINIMAL + 'claim = ["C1"]\n') == ["MANIFEST.TYPE"]


def test_entry_missing_required_key():
    broken = CLAIM.replace(f'sha256 = "{HEX}"\n', "")
    assert codes(MINIMAL + "\n" + broken) == ["MANIFEST.MISSING"]


def test_exploratory_run_may_record_an_empty_claim():
    """An exploratory run evaluates no claim (PRD §6.3), so it names none.

    Found by end-to-end use: `julian run record` indexed a legitimate
    exploratory run, and `julian check` then failed the whole repository with
    MANIFEST.MISSING because the shape rule demanded a claim on every run.
    """
    pin = (
        '\n[[run]]\nid = "20261207T101500Z-ab12"\nclass = "exploratory"\nclaim = ""\n'
        'code_rev = "a1b2c3d"\ntree = "clean"\n'
        f'slice_sha256 = "{HEX}"\noutputs_sha256 = "{HEX}"\nstate = "recorded"\n'
        'pins = []\ntier = "proxy"\nablations = []\n'
    )
    assert codes(MINIMAL + pin) == []


def test_confirmatory_run_still_requires_a_claim():
    pin = (
        '\n[[run]]\nid = "20261207T101500Z-ab12"\nclass = "confirmatory"\nclaim = ""\n'
        'code_rev = "a1b2c3d"\ntree = "clean"\n'
        f'slice_sha256 = "{HEX}"\noutputs_sha256 = "{HEX}"\nstate = "recorded"\n'
        'pins = []\ntier = "proxy"\nablations = []\n'
    )
    assert codes(MINIMAL + pin) == ["MANIFEST.MISSING"]


def test_a_declared_probe_may_record_no_result():
    """A probe that has not run has nothing to report (PRD §6.3).

    Found by the case matrix (T12): `julian new probe` wrote a legal declared
    probe, and `julian check` then failed the repository with MANIFEST.MISSING
    because the shape rule treated the empty result as a missing key.
    """
    probe = (
        '\n[[probe]]\nid = "P1"\nsubject = "thesis"\nquestion = "is the tape monotonic"\n'
        'state = "declared"\nresult = ""\nevidence_sha256 = ""\n'
    )
    assert codes(MINIMAL + probe) == []


def test_a_confirmed_probe_must_record_what_it_found():
    probe = (
        '\n[[probe]]\nid = "P1"\nsubject = "thesis"\nquestion = "is the tape monotonic"\n'
        'state = "confirmed"\nresult = ""\nevidence_sha256 = ""\n'
    )
    assert codes(MINIMAL + probe) == ["MANIFEST.MISSING", "MANIFEST.MISSING"]


def test_data_pin_may_record_an_empty_fidelity():
    """Empty fidelity means "not recorded" and is legal; a magic string is not.

    doctor warns on the empty one. The alternative — pin add writing
    "not recorded" — puts a value in a provenance field that is
    indistinguishable from a real one, which is the failure this tool exists to
    prevent.
    """
    pin = (
        '\n[[data]]\nname = "capture"\ncollection = false\nbytes = 10\n'
        'complete = false\nfidelity = ""\nreplicated = false\nverified = false\n'
        f'sha256 = "{HEX}"\n'
    )
    assert codes(MINIMAL + pin) == []


def test_data_pin_still_requires_the_fidelity_key():
    pin = (
        '\n[[data]]\nname = "capture"\ncollection = false\nbytes = 10\n'
        'complete = false\nreplicated = false\nverified = false\n'
        f'sha256 = "{HEX}"\n'
    )
    assert codes(MINIMAL + pin) == ["MANIFEST.MISSING"]


def test_sha256_must_be_sixty_four_lowercase_hex():
    broken = CLAIM.replace(f'sha256 = "{HEX}"', 'sha256 = "nothex"')
    assert codes(MINIMAL + "\n" + broken) == ["MANIFEST.SHA256"]


def test_duplicate_ids_within_an_array():
    doubled = CLAIM + CLAIM
    assert codes(MINIMAL + "\n" + doubled) == ["MANIFEST.DUPLICATE"]


def test_duplicate_data_pin_names_are_duplicates():
    pin = f"""\
[[data]]
name = "cap2"
sha256 = "{HEX}"
collection = false
bytes = 1
complete = true
fidelity = "0.1 s"
replicated = true
verified = true
"""
    assert codes(MINIMAL + "\n" + pin + pin) == ["MANIFEST.DUPLICATE"]


def test_a_derived_dataset_may_carry_its_provenance_keys():
    """S21's two keys are optional members of the entry, not a shape change."""
    dataset = """\
[[dataset]]
id = "panel"
repo = "hf:owner/res-012-panel"
role = "derived"
revision = "r1"
visibility = "public"
derived_from = ["cap2"]
producer = "R1"
"""
    assert codes(MINIMAL + "\n" + dataset) == []


def test_a_captured_dataset_needs_no_provenance_keys():
    dataset = """\
[[dataset]]
id = "raw"
repo = "hf:owner/res-012-raw"
role = "captured"
revision = "3f9c1ab"
visibility = "public"
"""
    assert codes(MINIMAL + "\n" + dataset) == []


# --- (e) the eleven typed views round-trip ---------------------------------

VIEW_TABLES = [
    (
        Thesis,
        {
            "id": "RES-012",
            "slug": "marbles-towhee",
            "title": "Marbles-Towhee quoting policy",
            "thesis": "active",
            "template": "res-v3",
            "tool": "julian 0.3.0",
            "created": "2026-12-07",
            "host": {"mode": "both", "code": "github:o/r", "data": "hf:o/r"},
        },
    ),
    (
        Claim,
        {
            "id": "C1",
            "rev": 2,
            "state": "frozen",
            "statement": "s",
            "falsifier": "f",
            "decision": "d",
            "protocol": HEX,
            "anchor": "tag:freeze/res-012/C1/rev2",
            "sha256": HEX,
            "supersedes": "C1@rev1",
        },
    ),
    (
        Probe,
        {
            "id": "P1",
            "subject": "pin:cap2",
            "question": "0.1 s or 5 s?",
            "state": "confirmed",
            "result": "median 0.11 s",
            "evidence_sha256": HEX,
        },
    ),
    (
        DatasetPin,
        {
            "name": "cap2",
            "collection": True,
            "sha256": HEX,
            "bytes": 1043000000,
            "complete": False,
            "gaps": ["2026-10-16T09:00Z"],
            "fidelity": "0.1 s bbo",
            "formats": {"archive": HEX, "working": HEX},
            "parents": [],
            "producer": "",
            "replicated": True,
            "verified": True,
            "remote": "hf:o/r/data/cap2/",
        },
    ),
    (
        Dependency,
        {"kind": "release", "repo": "github:o/r", "release": "r3", "sha256": HEX},
    ),
    (
        Run,
        {
            "id": "2026-12-08T10:12Z-ab12",
            "class": "confirmatory",
            "claim": "C1@rev2",
            "code_rev": "a1b2c3d",
            "tree": "clean",
            "slice_sha256": HEX,
            "pins": ["cap2", "cap2_1s"],
            "tier": "proxy",
            "ablations": [],
            "outputs_sha256": HEX,
            "state": "verified",
            "verifies": "",
            "supersedes": "",
            "why": "",
        },
    ),
    (
        Finding,
        {
            "id": "F1",
            "run": "2026-12-08T10:12Z-ab12",
            "claim": "C1@rev2",
            "state": "attested",
            "tier": "proxy",
            "statement": "edge at theta=0.3",
            "ablations": [],
            "sample": {"rows": 2600000},
            "exclusions": ["crossed quotes"],
            "outputs": {"summary": HEX},
        },
    ),
    (
        Verdict,
        {
            "id": "V1",
            "claim": "C1@rev2",
            "state": "accepted",
            "outcome": "accept",
            "tier": "proxy",
            "establishes": "edge is positive",
            "does_not_establish": "net of adverse selection",
            "findings": ["F1"],
        },
    ),
    (
        Review,
        {
            "id": "RV1",
            "subject": "F1",
            "severity": "high",
            "state": "resolved",
            "note": "join fixed",
        },
    ),
    (
        Document,
        {
            "id": "DOC2",
            "path": "HANDOVER.md",
            "role": "handover",
            "state": "current",
            "sha256": HEX,
        },
    ),
    (
        Release,
        {
            "id": "r1",
            "at": "2026-12-09",
            "claims": ["C1@rev2"],
            "artifact": "hf:o/r/releases/r1.json",
            "manifests": {"2026-12-08T10:12Z-ab12": HEX},
            "readme_sha256": HEX,
            "state": "published",
        },
    ),
]


@pytest.mark.parametrize("cls, table", VIEW_TABLES, ids=lambda value: getattr(value, "__name__", ""))
def test_view_round_trips_losslessly_including_extra(cls, table):
    with_extra = dict(table, future_field={"nested": [1, 2]})
    view = cls.from_table(with_extra)
    assert view.extra["future_field"] == {"nested": [1, 2]}
    assert view.to_table() == with_extra


def test_run_view_maps_reserved_class_key():
    view = Run.from_table({"id": "R", "class": "verification", "claim": "C1@rev2"})
    assert view.run_class == "verification"
    assert view.to_table()["class"] == "verification"
    assert "run_class" not in view.to_table()


# --- (f) lifecycles --------------------------------------------------------


def test_lifecycle_rejects_known_illegal_edges():
    assert not can_transition("claim", "adjudicated", "frozen")
    assert not can_transition("release", "retracted", "published")


def test_lifecycle_accepts_known_legal_edges():
    assert can_transition("claim", "draft", "frozen")
    assert can_transition("thesis", "retired", "active")
    assert can_transition("run", "recorded", "verified")
    assert next_states("finding", "provisional") == ("attested", "invalidated")


def test_lifecycle_terminal_exploratory_run():
    assert next_states("run", "exploratory") == ()
    assert not can_transition("run", "exploratory", "verified")


# --- (g) evidence tiers ----------------------------------------------------


def test_weaker_tier_picks_the_weaker_and_is_idempotent():
    assert weaker_tier("direct", "proxy") == "proxy"
    assert weaker_tier("replicated", "direct") == "replicated"
    assert weaker_tier("proxy", "proxy") == "proxy"
    assert weaker_tier(EVIDENCE_TIERS[-1], EVIDENCE_TIERS[0]) == "proxy"


# --- diagnostics -----------------------------------------------------------


def test_diagnostic_orders_errors_first_and_rejects_unknown_severity():
    info = Diagnostic("Z.INFO", "info", subject="b")
    error = Diagnostic("A.ERROR", "error", subject="a")
    assert [d.code for d in sorted([info, error], key=Diagnostic.sort_key)] == [
        "A.ERROR",
        "Z.INFO",
    ]
    with pytest.raises(ValueError):
        Diagnostic("X.Y", "fatal")


# --- helpers and canonical form -------------------------------------------


def test_document_helpers_create_and_remove():
    doc = tomlkit.parse(MINIMAL)
    host = manifest.table(doc, "host")
    host["mode"] = "github"
    assert doc["host"]["mode"] == "github"

    claims = manifest.array_of_tables(doc, "claim")
    claims.append(tomlkit.parse(CLAIM)["claim"][0])
    assert len(doc["claim"]) == 1

    manifest.set_value(doc, "tags.venue", ["hyperliquid"])
    assert doc["tags"]["venue"] == ["hyperliquid"]
    assert manifest.remove_key(doc, "tags.venue") is True
    assert manifest.remove_key(doc, "tags.venue") is False


def test_digest_ready_is_formatting_independent():
    one = tomlkit.parse('schema = 3\ntitle = "T"\n[host]\nmode = "github"\n')
    two = tomlkit.parse('title = "T"\n\nschema = 3   # same content\n[host]\nmode = "github"\n')
    assert manifest.digest_ready(one) == manifest.digest_ready(two)


# --- (h) the tomlkit import guard -----------------------------------------


def test_tomlkit_is_imported_by_exactly_one_module():
    root = pathlib.Path(manifest.__file__).resolve().parents[2]
    importers = set()
    for path in sorted((root / "src" / "julian").glob("*.py")):
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                if any(alias.name.split(".")[0] == "tomlkit" for alias in node.names):
                    importers.add(path.name)
            elif isinstance(node, ast.ImportFrom):
                if (node.module or "").split(".")[0] == "tomlkit":
                    importers.add(path.name)
    assert importers == {"manifest.py"}


def test_schema_and_template_are_v3():
    assert SCHEMA == 3
    assert TEMPLATE_VERSION == "res-v3"
    assert "active" in THESIS_STATES


def test_two_revisions_of_one_claim_are_not_duplicates():
    """A Claim's identity is its id and revision: one table per revision (PRD §8)."""
    revised = CLAIM.replace("rev = 2", "rev = 1")
    assert codes(MINIMAL + "\n" + revised + "\n" + CLAIM) == []


def test_the_same_claim_id_and_revision_is_a_duplicate():
    assert codes(MINIMAL + "\n" + CLAIM + "\n" + CLAIM) == ["MANIFEST.DUPLICATE"]


def test_study_code_roots_must_be_an_array_of_strings():
    assert codes(MINIMAL + '\n[study]\ncode = "src/"\n') == ["MANIFEST.TYPE"]
    assert codes(MINIMAL + "\n[study]\ncode = [1]\n") == ["MANIFEST.TYPE"]
    assert codes(MINIMAL + '\n[study]\ncode = ["/abs/"]\n') == ["MANIFEST.TYPE"]
    assert codes(MINIMAL + '\n[study]\ncode = ["../up"]\n') == ["MANIFEST.TYPE"]
    assert codes(MINIMAL + '\n[study]\ncode = ["src/"]\n') == []


def test_study_must_be_a_table():
    assert codes(MINIMAL + '\nstudy = "src/"\n') == ["MANIFEST.TYPE"]
