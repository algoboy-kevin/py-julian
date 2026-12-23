"""Tests for :mod:`julian.hashing` — the content-addressed digest contracts.

Three kinds of test live here. The first pins the byte formats the module
docstring calls contracts (canonical collection lines, the claim separator,
canonical JSON) against known answers, so a refactor cannot silently invalidate
every digest stored in every repository. The second re-derives, from the real
bytes of ``tests/fixtures/conformance_repo``, every digest that fixture's
``RESEARCH.toml`` declares — if a fixture file is edited, these tests fail
instead of the published digests quietly going stale. The third holds the
staged-README fixtures to the section contract of PRD §7.

Everything here runs offline and writes only inside ``tmp_path``.
"""

from __future__ import annotations

import ast
import hashlib
import json
import pathlib
import tomllib

import pytest

from julian import hashing, manifest
from julian.hashing import (
    CHUNK_SIZE,
    CLAIM_SEPARATOR,
    EMPTY_SHA256,
    canonical_json,
    claim_digest,
    collection_digest,
    collection_digest_from_lines,
    collection_line,
    collection_text,
    protocol_digest,
    sha256_bytes,
    sha256_file,
    sha256_text,
    slice_digest,
    verify_file,
)

FIXTURE = pathlib.Path(__file__).parent / "fixtures" / "conformance_repo"
STAGES = pathlib.Path(__file__).parent / "fixtures" / "readme_stages"

#: Independent statement of the empty-input digest; not imported from the module.
EMPTY_HEX = "e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855"

# Known answers for the fixture's bytes. The manifest-driven tests below
# recompute the same values from RESEARCH.toml; these constants additionally
# catch a fixture edit that changed a file *and* its recorded digest.
TAPE_RAW = "08147e9280691c13038af2f45cf5500eb7895759a0277650425c680cab9fbbab"
C1_PROTOCOL = "4f9fb74176eec9bb2915b0530850adba7d5116c7bba6ef34a5af48c3f82fe7e5"
C1_CLAIM = "67626ed11f28aa361f766155ee1b4e956a4d9e1dedce9262a812fd3c9c6ed76e"
README_SHA = "f4b561f642c63b2b5eaf96967b2c0f25f43b1fe25b2c57eb03b136e200e6b119"
HANDOVER_SHA = "74161c61b1a54d2eca91a0a300ce10b92ecb708ecc81c83fdd9d9095113864b5"

#: Which checked-in file holds each claim's frozen evaluation protocol.
PROTOCOL_FILES = {
    "C1": "notes/protocol-c1-rev2.json",
    "C2": "notes/protocol-c2-draft.json",
}

#: The README section contract of PRD §7, by stage.
STAGE_SECTIONS: dict[str, tuple[str, ...]] = {
    "exploring.md": ("Abstract", "Method", "Status", "Owner and dates", "Links"),
    "active.md": (
        "Abstract",
        "Claims and protocol",
        "Data",
        "How to reproduce",
        "Current evidence",
        "Method",
        "Status",
        "Links",
    ),
    "concluded.md": (
        "Abstract",
        "Results",
        "Data",
        "Reproduction recipe",
        "Method",
        "Limitations",
        "Citation",
        "Links",
    ),
    "retired.md": (
        "Abstract",
        "Results",
        "Data",
        "Reproduction recipe",
        "Method",
        "Limitations",
        "Citation",
        "Final record",
        "Superseded-by",
        "Links",
    ),
}


def _manifest() -> dict:
    """Parse the fixture's ``RESEARCH.toml`` with the standard library."""
    with (FIXTURE / "RESEARCH.toml").open("rb") as handle:
        return tomllib.load(handle)


def _section_headings(path: pathlib.Path) -> list[str]:
    """Return the ``##`` section titles of ``path``, in file order."""
    return [
        line[3:].strip()
        for line in path.read_text(encoding="utf-8").splitlines()
        if line.startswith("## ")
    ]


# --- primitives ------------------------------------------------------------


def test_empty_digest_constant() -> None:
    assert EMPTY_SHA256 == EMPTY_HEX
    assert sha256_bytes(b"") == EMPTY_HEX
    assert sha256_text("") == EMPTY_HEX


@pytest.mark.parametrize(
    ("payload", "expected"),
    [
        (b"abc", "ba7816bf8f01cfea414140de5dae2223b00361a396177a9cb410ff61f20015ad"),
        (
            b"abcdbcdecdefdefgefghfghighijhijkijkljklmklmnlmnomnopnopq",
            "248d6a61d20638b8e5c026930c3e6039a33ce45964ff2167f6ecedd419db06c1",
        ),
    ],
)
def test_sha256_bytes_matches_known_vectors(payload: bytes, expected: str) -> None:
    assert sha256_bytes(payload) == expected


def test_sha256_bytes_is_lowercase_hex() -> None:
    digest = sha256_bytes(b"julian")
    assert digest == digest.lower()
    assert len(digest) == 64
    assert set(digest) <= set("0123456789abcdef")


def test_sha256_text_normalises_line_endings() -> None:
    lf = sha256_text("alpha\nbeta\ngamma\n")
    assert sha256_text("alpha\r\nbeta\r\ngamma\r\n") == lf
    assert sha256_text("alpha\rbeta\rgamma\r") == lf


@pytest.mark.parametrize(
    ("left", "right"),
    [
        ("one\n", "one\r\n"),
        ("a\rb", "a\nb"),
        ("a\r\n\r\nb", "a\n\nb"),
    ],
)
def test_line_ending_variants_agree(left: str, right: str) -> None:
    assert sha256_text(left) == sha256_text(right)


def test_sha256_text_hashes_utf8_not_json_escapes() -> None:
    text = "AUC 0.58 — proxy tier \u00b5"
    assert sha256_text(text) == hashlib.sha256(text.encode("utf-8")).hexdigest()
    # ``ensure_ascii`` escaping of the same text is different bytes, so a
    # digest taken over the escapes cannot be mistaken for this one.
    escaped = json.dumps(text)[1:-1]
    assert escaped != text
    assert sha256_text(escaped) != sha256_text(text)


# --- files -----------------------------------------------------------------


def test_sha256_file_matches_direct_hash(tmp_path: pathlib.Path) -> None:
    target = tmp_path / "blob.bin"
    target.write_bytes(b"line one\nline two\n")
    digest, diagnostics = sha256_file(target)
    assert diagnostics == []
    assert digest == hashlib.sha256(b"line one\nline two\n").hexdigest()


def test_sha256_file_streams_in_blocks(
    tmp_path: pathlib.Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    payload = bytes(range(256)) * 40
    target = tmp_path / "large.bin"
    target.write_bytes(payload)
    monkeypatch.setattr(hashing, "CHUNK_SIZE", 7)
    digest, diagnostics = sha256_file(target)
    assert diagnostics == []
    assert digest == hashlib.sha256(payload).hexdigest()
    assert CHUNK_SIZE >= 1 << 16


def test_sha256_file_is_byte_sensitive(tmp_path: pathlib.Path) -> None:
    target = tmp_path / "flip.bin"
    target.write_bytes(b"\x00" * 8)
    before, _ = sha256_file(target)
    target.write_bytes(b"\x00" * 7 + b"\x01")
    after, _ = sha256_file(target)
    assert before != after
    assert target.stat().st_size == 8


def test_sha256_file_missing_is_a_diagnostic(tmp_path: pathlib.Path) -> None:
    digest, diagnostics = sha256_file(tmp_path / "absent.bin")
    assert digest == ""
    assert [d.code for d in diagnostics] == ["PIN.MISSING"]
    assert diagnostics[0].subject.endswith("absent.bin")
    assert diagnostics[0].is_error


def test_sha256_file_unreadable_is_a_diagnostic(tmp_path: pathlib.Path) -> None:
    directory = tmp_path / "a_directory"
    directory.mkdir()
    digest, diagnostics = sha256_file(directory)
    assert digest == ""
    assert [d.code for d in diagnostics] == ["PIN.UNREADABLE"]


# --- collections -----------------------------------------------------------


def test_collection_line_is_nul_joined() -> None:
    line = collection_line("data/tape/part-000.csv", 12, EMPTY_HEX)
    assert line == f"data/tape/part-000.csv\x0012\x00{EMPTY_HEX}"
    assert line.count("\x00") == 2
    assert "\n" not in line


def test_empty_collection_hashes_the_empty_string(tmp_path: pathlib.Path) -> None:
    text, diagnostics = collection_text(tmp_path, [])
    assert (text, diagnostics) == ("", [])
    digest, diagnostics = collection_digest(tmp_path, [])
    assert diagnostics == []
    assert digest == EMPTY_HEX


def test_collection_text_is_one_sorted_line_per_member(tmp_path: pathlib.Path) -> None:
    (tmp_path / "b.txt").write_bytes(b"bbb\n")
    (tmp_path / "a.txt").write_bytes(b"a\n")
    text, diagnostics = collection_text(tmp_path, ["b.txt", "a.txt"])
    assert diagnostics == []
    lines = text.split("\n")
    assert lines[-1] == ""  # exactly one trailing newline
    assert len(lines) == 3
    assert lines[0].startswith("a.txt\x002\x00")
    assert lines[1].startswith("b.txt\x004\x00")
    assert lines[0].split("\x00")[2] == hashlib.sha256(b"a\n").hexdigest()


def test_collection_digest_ignores_order_and_duplicates(tmp_path: pathlib.Path) -> None:
    for name in ("x", "y", "z"):
        (tmp_path / name).write_text(name)
    one, _ = collection_digest(tmp_path, ["x", "y", "z"])
    two, _ = collection_digest(tmp_path, ["z", "x", "y", "x"])
    assert one == two
    assert one == sha256_text(collection_text(tmp_path, ["x", "y", "z"])[0])


def test_collection_digest_changes_when_a_member_changes(tmp_path: pathlib.Path) -> None:
    (tmp_path / "x").write_bytes(b"one")
    (tmp_path / "y").write_bytes(b"two")
    before, _ = collection_digest(tmp_path, ["x", "y"])
    # Same length, one byte different: the digest must still move.
    (tmp_path / "x").write_bytes(b"eno")
    assert (tmp_path / "x").stat().st_size == 3
    after, _ = collection_digest(tmp_path, ["x", "y"])
    assert before != after


def test_collection_digest_changes_when_a_member_is_added(
    tmp_path: pathlib.Path,
) -> None:
    (tmp_path / "x").write_text("one")
    (tmp_path / "y").write_text("two")
    one, _ = collection_digest(tmp_path, ["x"])
    two, _ = collection_digest(tmp_path, ["x", "y"])
    assert one != two
    # A collection of one member is not that member's file digest either: the
    # manifest line adds the path and the size.
    assert one != sha256_file(tmp_path / "x")[0]
    assert one != EMPTY_HEX


def test_collection_digest_records_the_size_of_each_member(
    tmp_path: pathlib.Path,
) -> None:
    (tmp_path / "x").write_bytes(b"abc")
    text, _ = collection_text(tmp_path, ["x"])
    assert text == f"x\x003\x00{hashlib.sha256(b'abc').hexdigest()}\n"


def test_collection_accepts_dot_slash_paths(tmp_path: pathlib.Path) -> None:
    (tmp_path / "x").write_text("x")
    plain, _ = collection_digest(tmp_path, ["x"])
    dotted, diagnostics = collection_digest(tmp_path, ["./x"])
    assert diagnostics == []
    assert dotted == plain


@pytest.mark.parametrize("bad", ["/etc/passwd", "../outside.txt", "..", ""])
def test_collection_rejects_paths_outside_the_root(
    tmp_path: pathlib.Path, bad: str
) -> None:
    text, diagnostics = collection_text(tmp_path, [bad])
    assert text == ""
    assert [d.code for d in diagnostics] == ["PIN.PATH"]


def test_collection_missing_member_yields_no_digest(tmp_path: pathlib.Path) -> None:
    (tmp_path / "present").write_text("x")
    digest, diagnostics = collection_digest(tmp_path, ["present", "absent"])
    assert digest == ""
    assert [d.code for d in diagnostics] == ["PIN.MISSING"]
    assert diagnostics[0].subject == "absent"


# --- collection digests from a listing (no files on disk) ------------------


def _lines_for(root: pathlib.Path, members: list[str]) -> list[str]:
    """Build the canonical lines :func:`collection_line` would produce."""
    lines: list[str] = []
    for member in members:
        target = root / member
        digest, problems = sha256_file(target)
        assert problems == []
        lines.append(collection_line(member, target.stat().st_size, digest))
    return lines


def test_collection_digest_from_lines_matches_the_disk(tmp_path: pathlib.Path) -> None:
    (tmp_path / "data").mkdir()
    (tmp_path / "data" / "a.bin").write_bytes(b"first member\n")
    (tmp_path / "data" / "b.bin").write_bytes(b"second member, different length\n")
    members = ["data/b.bin", "data/a.bin"]

    from_disk, diagnostics = collection_digest(tmp_path, members)
    assert diagnostics == []
    assert collection_digest_from_lines(_lines_for(tmp_path, members)) == from_disk
    # The same lines in any order — or repeated — are the same collection.
    assert collection_digest_from_lines(list(reversed(_lines_for(tmp_path, members)))) == from_disk
    assert collection_digest_from_lines(_lines_for(tmp_path, members) * 2) == from_disk


def test_collection_digest_from_lines_uses_the_one_line_format() -> None:
    lines = [
        collection_line("data/x", 3, EMPTY_HEX),
        collection_line("data/y", 4, "a" * 64),
    ]
    text = "".join(line + "\n" for line in sorted(lines))
    assert collection_digest_from_lines(lines) == sha256_text(text)
    assert collection_digest_from_lines([]) == EMPTY_HEX


def test_collection_digest_from_lines_reproduces_the_fixture_digest() -> None:
    """The exact hex recorded for the conformance fixture's collection."""
    pins = {pin["name"]: pin for pin in _manifest()["data"]}
    pin = pins["tape_raw"]
    members = sorted(
        str(path.relative_to(FIXTURE)) for path in (FIXTURE / "data" / "tape_raw").glob("*.csv")
    )
    assert collection_digest_from_lines(_lines_for(FIXTURE, members)) == TAPE_RAW
    assert pin["sha256"] == TAPE_RAW


# --- verification ----------------------------------------------------------


def test_verify_file_without_a_recorded_digest_passes(tmp_path: pathlib.Path) -> None:
    # An absent file must not even be read: "no fingerprint" is a pass.
    assert verify_file(tmp_path / "absent.bin", "") == []
    assert verify_file(tmp_path / "absent.bin", "   ") == []


def test_verify_file_matching_digest_passes(tmp_path: pathlib.Path) -> None:
    target = tmp_path / "x"
    target.write_text("payload")
    assert verify_file(target, sha256_file(target)[0]) == []


def test_verify_file_strips_the_expected_value(tmp_path: pathlib.Path) -> None:
    target = tmp_path / "x"
    target.write_text("payload")
    digest, _ = sha256_file(target)
    assert verify_file(target, f"  {digest}\n") == []


def test_verify_file_mismatch_names_both_digests(tmp_path: pathlib.Path) -> None:
    target = tmp_path / "x"
    target.write_text("payload")
    found, _ = sha256_file(target)
    problems = verify_file(target, "f" * 64)
    assert [d.code for d in problems] == ["PIN.MISMATCH"]
    assert problems[0].subject == str(target)
    assert problems[0].is_error
    assert "f" * 64 in problems[0].hint
    assert found in problems[0].hint


def test_verify_file_missing_is_pin_missing(tmp_path: pathlib.Path) -> None:
    problems = verify_file(tmp_path / "absent", "a" * 64)
    assert [d.code for d in problems] == ["PIN.MISSING"]
    assert problems[0].subject.endswith("absent")


# --- canonical JSON --------------------------------------------------------


def test_canonical_json_is_sorted_and_compact() -> None:
    assert canonical_json({"b": 1, "a": 2}) == '{"a":2,"b":1}'
    assert canonical_json({"nested": {"z": 1, "y": 2}}) == '{"nested":{"y":2,"z":1}}'


@pytest.mark.parametrize(
    "value",
    [
        {"a": None},
        {"a": ""},
        {"a": []},
        {"a": {}},
        {"a": {"b": None}},
    ],
)
def test_canonical_json_drops_empty_values(value: dict) -> None:
    assert canonical_json(value) == "{}"


def test_canonical_json_keeps_zero_and_false() -> None:
    assert canonical_json({"seed": 0, "flag": False}) == '{"flag":false,"seed":0}'


def test_canonical_json_keeps_list_slots_positional() -> None:
    # Only mapping entries are pruned; list slots are positional and stay.
    assert canonical_json({"exclusions": ["", "x"]}) == '{"exclusions":["","x"]}'
    # The now-empty inner mapping keeps its (empty) slot too.
    assert canonical_json({"a": [{"b": ""}]}) == '{"a":[{}]}'


def test_canonical_json_leaves_non_ascii_literal() -> None:
    text = canonical_json({"note": "naïve — ok"})
    assert "naïve" in text
    assert "\\u" not in text


def test_canonical_json_is_idempotent() -> None:
    value = {"b": [1, {"d": None, "c": 2}], "a": ""}
    once = canonical_json(value)
    assert canonical_json(json.loads(once)) == once


# --- slice digests ---------------------------------------------------------

ALL_EMPTY_SLICE = "44136fa355b3678a1146ad16f7e8649e94fb4fc21fe77e8310c060f61caaff8a"


def test_slice_digest_of_an_empty_slice_is_the_empty_object() -> None:
    assert canonical_json({}) == "{}"
    assert sha256_text("{}") == ALL_EMPTY_SLICE
    assert slice_digest() == ALL_EMPTY_SLICE
    assert slice_digest(None, None, None, None, None) == ALL_EMPTY_SLICE


def test_slice_digest_treats_none_and_empty_alike() -> None:
    assert slice_digest(window="w") == slice_digest(window="w", universe=[], filters={})
    assert slice_digest(seed="") == slice_digest()


def test_slice_digest_keeps_zero_seed_distinct() -> None:
    assert slice_digest(seed=0) != slice_digest()
    assert slice_digest(seed=0) != slice_digest(seed=False)


def test_slice_digest_is_invariant_to_key_order() -> None:
    left = slice_digest(
        window={"start": "2026-11-01", "end": "2026-11-30"},
        filters={"min_quotes_per_session": 1000, "spread_ticks_max": 3},
    )
    right = slice_digest(
        window={"end": "2026-11-30", "start": "2026-11-01"},
        filters={"spread_ticks_max": 3, "min_quotes_per_session": 1000},
    )
    assert left == right
    # ... but a different value under a key is a different slice.
    assert left != slice_digest(
        window={"end": "2026-11-30", "start": "2026-11-02"},
        filters={"spread_ticks_max": 3, "min_quotes_per_session": 1000},
    )


def test_slice_digest_changes_with_each_field() -> None:
    base = slice_digest(
        window="2026-11-01/2026-11-30",
        universe=["BTC-PERP"],
        exclusions=["crossed quotes"],
        seed=1729,
    )
    variants = [
        slice_digest(
            window="2026-12-01/2026-12-31",
            universe=["BTC-PERP"],
            exclusions=["crossed quotes"],
            seed=1729,
        ),
        slice_digest(
            window="2026-11-01/2026-11-30",
            universe=["BTC-PERP", "ETH-PERP"],
            exclusions=["crossed quotes"],
            seed=1729,
        ),
        slice_digest(
            window="2026-11-01/2026-11-30",
            universe=["BTC-PERP"],
            exclusions=["first 5 s"],
            seed=1729,
        ),
        slice_digest(
            window="2026-11-01/2026-11-30",
            universe=["BTC-PERP"],
            exclusions=["crossed quotes"],
            seed=1730,
        ),
        slice_digest(
            window="2026-11-01/2026-11-30",
            universe=["BTC-PERP"],
            exclusions=["crossed quotes"],
            seed=1729,
            filters={"spread_ticks_max": 3},
        ),
    ]
    assert base not in variants
    assert len(set(variants)) == len(variants)


def test_slice_digest_is_deterministic() -> None:
    args = dict(window={"a": 1, "b": 2}, universe=("BTC-PERP",), filters=None, seed=7)
    first = slice_digest(**args)
    second = slice_digest(**args)
    assert first == second
    assert len(first) == 64


# --- protocol and claim fingerprints ---------------------------------------


def test_protocol_digest_matches_the_fixture_lock() -> None:
    frozen = json.loads((FIXTURE / PROTOCOL_FILES["C1"]).read_text(encoding="utf-8"))
    assert protocol_digest(frozen) == C1_PROTOCOL
    # Stable across repeated calls on equal mappings.
    assert protocol_digest(dict(frozen)) == C1_PROTOCOL


def test_protocol_digest_tracks_an_edit() -> None:
    protocol = json.loads((FIXTURE / PROTOCOL_FILES["C1"]).read_text(encoding="utf-8"))
    protocol["thresholds"]["bootstrap"] = 2001
    assert protocol_digest(protocol) != C1_PROTOCOL


def test_protocol_digest_ignores_key_order_and_empty_fields() -> None:
    left = {"thresholds": {"accept_auc": 0.55, "bootstrap": 2000}, "splits": [1, 2]}
    right = {
        "splits": [1, 2],
        "thresholds": {"bootstrap": 2000, "accept_auc": 0.55},
        "notes": "",
        "extra": None,
    }
    assert protocol_digest(left) == protocol_digest(right)


def test_claim_digest_matches_the_fixture_claim() -> None:
    claim = next(c for c in _manifest()["claim"] if c["id"] == "C1")
    assert (
        claim_digest(
            claim["statement"], claim["falsifier"], claim["decision"], claim["protocol"]
        )
        == C1_CLAIM
        == claim["sha256"]
    )


def test_claim_digest_is_the_four_fields_in_fixed_order() -> None:
    fields = ("a statement", "a falsifier", "a decision", "a protocol")
    assert claim_digest(*fields) == sha256_text(CLAIM_SEPARATOR.join(fields))
    assert CLAIM_SEPARATOR == "\x1f"


def test_claim_digest_changes_with_each_of_its_four_inputs() -> None:
    base_fields = ["statement", "falsifier", "decision", "protocol"]
    base = claim_digest(*base_fields)
    for index, name in enumerate(base_fields):
        altered = list(base_fields)
        altered[index] = f"{altered[index]} (edited)"
        assert claim_digest(*altered) != base, name
    # And reordering two fields is a different digest, not the same one.
    assert claim_digest("b", "a", "c", "d") != claim_digest("a", "b", "c", "d")


def test_claim_digest_distinguishes_a_different_separator() -> None:
    fields = ("a", "b", "c", "d")
    assert claim_digest(*fields) != sha256_text("|".join(fields))
    assert claim_digest(*fields) != sha256_text("\x00".join(fields))


def test_claim_digest_normalises_line_endings() -> None:
    assert claim_digest("a\r\nb", "c", "d", "e") == claim_digest("a\nb", "c", "d", "e")


def test_claim_digest_does_not_trim_whitespace() -> None:
    assert claim_digest("a", "b", "c", "d") != claim_digest("a ", "b", "c", "d")


# --- the conformance fixture: shape, prose home, relations -----------------


def test_fixture_loads_and_validates_with_zero_diagnostics() -> None:
    document, problems = manifest.load(FIXTURE / "RESEARCH.toml")
    assert problems == []
    assert document is not None
    assert manifest.validate_shape(document) == []


def test_fixture_thesis_and_schema() -> None:
    data = _manifest()
    assert data["schema"] == 3
    assert data["thesis"] == "concluded"
    assert data["template"] == "res-v3"
    assert data["id"] == "RES-001"


def test_fixture_research_prose_lives_under_notes_and_there_is_no_docs() -> None:
    assert not (FIXTURE / "docs").exists()
    assert not [p for p in FIXTURE.rglob("docs") if p.is_dir()]
    finding = FIXTURE / "notes" / "finding-f1.md"
    assert finding.is_file()
    assert "F1" in finding.read_text(encoding="utf-8")
    assert (FIXTURE / "README.md").is_file()
    # Every path the manifest records points at a file that exists.
    data = _manifest()
    for probe in data["probe"]:
        assert (FIXTURE / probe["evidence"]).is_file(), probe["id"]
    for pin in data["data"]:
        assert (FIXTURE / pin["path"]).exists(), pin["name"]
    for document in data["document"]:
        assert (FIXTURE / document["path"]).is_file(), document["id"]


def test_fixture_claims_are_versioned_with_protocols_and_anchors() -> None:
    claims = {c["id"]: c for c in _manifest()["claim"]}
    frozen = claims["C1"]
    assert frozen["rev"] == 2
    assert frozen["state"] == "frozen"
    assert frozen["anchor"] == "tag:freeze/res-001/C1/rev2"
    assert frozen["supersedes"] == "C1@rev1"
    draft = claims["C2"]
    assert draft["state"] == "draft"
    assert draft["anchor"] == "unfrozen"


def test_fixture_pins_are_pinned_derived_and_release_linked() -> None:
    data = _manifest()
    pins = {pin["name"]: pin for pin in data["data"]}
    assert set(pins) == {"tape_raw", "tape_1s", "legacy_feed"}
    assert pins["tape_raw"]["collection"] is True
    assert pins["tape_raw"]["formats"]["archive"] == pins["tape_raw"]["sha256"]
    assert pins["tape_1s"]["collection"] is False
    assert pins["tape_1s"]["parents"] == ["tape_raw"]
    assert pins["tape_1s"]["producer"].startswith("run:")
    assert pins["tape_1s"]["formats"]["working"] == pins["tape_1s"]["sha256"]
    assert [d["kind"] for d in data["requires"]] == ["release"]


def test_fixture_probes_attach_to_pins() -> None:
    probes = {p["id"]: p for p in _manifest()["probe"]}
    assert probes["P1"]["state"] == "confirmed"
    assert probes["P1"]["subject"] == "pin:tape_raw"
    assert probes["P2"]["state"] == "refuted"
    assert probes["P2"]["subject"] == "pin:legacy_feed"


def test_fixture_runs_are_classed_and_verification_names_confirmatory() -> None:
    runs = {run["id"]: run for run in _manifest()["run"]}
    assert {run["class"] for run in runs.values()} == {
        "exploratory",
        "confirmatory",
        "verification",
    }
    verification = [r for r in runs.values() if r["class"] == "verification"]
    assert len(verification) == 1
    assert verification[0]["verifies"] in runs
    assert runs[verification[0]["verifies"]]["class"] == "confirmatory"


def test_fixture_finding_verdict_and_review_line_up() -> None:
    data = _manifest()
    finding = data["finding"][0]
    verdict = data["verdict"][0]
    review = data["review"][0]
    runs = {run["id"]: run for run in data["run"]}
    assert finding["state"] == "attested"
    assert runs[finding["run"]]["class"] == "confirmatory"
    assert verdict["state"] == "accepted"
    assert verdict["findings"] == [finding["id"]]
    assert verdict["tier"] == finding["tier"]
    assert review["state"] == "resolved"
    assert review["subject"] == finding["id"]


def test_fixture_release_and_stale_handover() -> None:
    data = _manifest()
    release = data["release"][0]
    runs = {run["id"] for run in data["run"]}
    assert release["state"] == "published"
    assert release["claims"] == ["C1@rev2"]
    assert set(release["manifests"]) == runs
    document = data["document"][0]
    assert document["role"] == "handover"
    assert document["state"] == "stale"
    handover = data["handover"]
    assert handover["document"] == document["id"]
    assert handover["state"] == "stale"
    assert handover["fresh_against"] == release["id"]


# --- the conformance fixture: every declared digest recomputes -------------


def test_fixture_known_answers_for_the_anchoring_files() -> None:
    assert sha256_file(FIXTURE / "README.md")[0] == README_SHA
    assert sha256_file(FIXTURE / "notes" / "HANDOVER.md")[0] == HANDOVER_SHA
    assert sha256_file(FIXTURE / "notes" / "finding-f1.md")[0] != ""


def test_fixture_pin_digests_recompute() -> None:
    data = _manifest()
    pins = {pin["name"]: pin for pin in data["data"]}
    collection = pins["tape_raw"]
    members = sorted(
        str(path.relative_to(FIXTURE))
        for path in (FIXTURE / "data" / "tape_raw").glob("*.csv")
    )
    assert members == ["data/tape_raw/part-000.csv", "data/tape_raw/part-001.csv"]
    digest, diagnostics = collection_digest(FIXTURE, members)
    assert diagnostics == []
    assert digest == collection["sha256"] == TAPE_RAW
    assert sum((FIXTURE / member).stat().st_size for member in members) == collection[
        "bytes"
    ]
    # Reordering the members cannot change a manifest digest.
    reversed_digest, _ = collection_digest(FIXTURE, list(reversed(members)))
    assert reversed_digest == collection["sha256"]
    # Single-file pins hash their own bytes.
    for name in ("tape_1s", "legacy_feed"):
        pin = pins[name]
        digest, diagnostics = sha256_file(FIXTURE / pin["path"])
        assert diagnostics == []
        assert digest == pin["sha256"], name
        assert (FIXTURE / pin["path"]).stat().st_size == pin["bytes"], name


def test_fixture_claim_and_protocol_digests_recompute() -> None:
    for claim in _manifest()["claim"]:
        protocol = json.loads(
            (FIXTURE / PROTOCOL_FILES[claim["id"]]).read_text(encoding="utf-8")
        )
        assert protocol_digest(protocol) == claim["protocol"], claim["id"]
        assert (
            claim_digest(
                claim["statement"],
                claim["falsifier"],
                claim["decision"],
                claim["protocol"],
            )
            == claim["sha256"]
        ), claim["id"]


def test_fixture_run_outputs_and_slices_recompute() -> None:
    data = _manifest()
    for run in data["run"]:
        run_dir = FIXTURE / "runs" / run["id"]
        output = run_dir / run["outputs"]
        digest, diagnostics = sha256_file(output)
        assert diagnostics == []
        assert digest == run["outputs_sha256"], run["id"]
        # The immutable run manifest agrees with the index entry.
        recorded = manifest.read_run_manifest(run_dir / "manifest.toml")[0]
        assert recorded["id"] == run["id"]
        assert recorded["class"] == run["class"]
        assert recorded["outputs_sha256"] == run["outputs_sha256"]
        # The slice digest is taken over the slice the manifest records.
        window = recorded["slice"]
        assert (
            slice_digest(
                window=window["window"],
                universe=window["universe"],
                filters=window.get("filters"),
                seed=window["seed"],
                exclusions=window["exclusions"],
            )
            == run["slice_sha256"]
        ), run["id"]


def test_fixture_probe_and_dependency_digests_recompute() -> None:
    data = _manifest()
    for probe in data["probe"]:
        digest, diagnostics = sha256_file(FIXTURE / probe["evidence"])
        assert diagnostics == []
        assert digest == probe["evidence_sha256"], probe["id"]
    for dependency in data["requires"]:
        digest, diagnostics = sha256_file(FIXTURE / dependency["snapshot"])
        assert diagnostics == []
        assert digest == dependency["sha256"], dependency["repo"]


def test_fixture_release_manifest_and_readme_digests_recompute() -> None:
    data = _manifest()
    for release in data["release"]:
        readme, diagnostics = sha256_file(FIXTURE / "README.md")
        assert diagnostics == []
        assert readme == release["readme_sha256"], release["id"]
        for run_id, recorded in release["manifests"].items():
            digest, diagnostics = sha256_file(
                FIXTURE / "runs" / run_id / "manifest.toml"
            )
            assert diagnostics == []
            assert digest == recorded, run_id


def test_fixture_document_and_finding_digests_recompute() -> None:
    data = _manifest()
    for document in data["document"]:
        digest, diagnostics = sha256_file(FIXTURE / document["path"])
        assert diagnostics == []
        assert digest == document["sha256"], document["id"]
    for finding in data["finding"]:
        run_dir = FIXTURE / "runs" / finding["run"]
        for name, recorded in finding["outputs"].items():
            digest, diagnostics = sha256_file(run_dir / "outputs" / f"{name}.md")
            assert diagnostics == []
            assert digest == recorded, f"{finding['id']}.{name}"


def test_fixture_verify_file_accepts_and_rejects_the_recorded_readme() -> None:
    assert verify_file(FIXTURE / "README.md", README_SHA) == []
    problems = verify_file(FIXTURE / "README.md", "0" * 64)
    assert [d.code for d in problems] == ["PIN.MISMATCH"]
    assert README_SHA in problems[0].hint
    assert "0" * 64 in problems[0].hint


# --- the staged README fixtures --------------------------------------------


def test_readme_stages_are_exactly_the_four_stages() -> None:
    present = {path.name for path in STAGES.glob("*.md")}
    assert present == set(STAGE_SECTIONS)


@pytest.mark.parametrize("name", sorted(STAGE_SECTIONS))
def test_readme_stage_has_one_title_and_its_sections_in_order(name: str) -> None:
    text = (STAGES / name).read_text(encoding="utf-8")
    titles = [line for line in text.splitlines() if line.startswith("# ")]
    assert len(titles) == 1
    assert _section_headings(STAGES / name) == list(STAGE_SECTIONS[name])


@pytest.mark.parametrize("name", sorted(STAGE_SECTIONS))
def test_readme_stage_fits_the_forty_line_budget(name: str) -> None:
    lines = (STAGES / name).read_text(encoding="utf-8").splitlines()
    assert len(lines) <= 40, f"{name} is {len(lines)} lines"


def test_exploring_stage_carries_no_results() -> None:
    headings = _section_headings(STAGES / "exploring.md")
    assert "Results" not in headings
    assert "## Results" not in (STAGES / "exploring.md").read_text(encoding="utf-8")


def test_concluded_stage_cites_a_verdict() -> None:
    results = (STAGES / "concluded.md").read_text(encoding="utf-8")
    section = results.split("## Results", 1)[1].split("## ", 1)[0]
    assert "V1" in section
    assert "F1" in section


def test_fixture_readme_is_the_concluded_stage() -> None:
    assert _section_headings(FIXTURE / "README.md") == list(
        STAGE_SECTIONS["concluded.md"]
    )


# --- module shape ----------------------------------------------------------


def test_module_is_standard_library_only() -> None:
    tree = ast.parse(pathlib.Path(hashing.__file__).read_text(encoding="utf-8"))
    imported: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            imported.update(alias.name.split(".")[0] for alias in node.names)
        elif isinstance(node, ast.ImportFrom) and node.level == 0 and node.module:
            imported.add(node.module.split(".")[0])
    third_party = imported - {
        "__future__",
        "hashlib",
        "json",
        "os",
        "pathlib",
        "typing",
        "julian",
    }
    assert third_party == set()


def test_hash_readers_never_raise() -> None:
    tree = ast.parse(pathlib.Path(hashing.__file__).read_text(encoding="utf-8"))
    raisers = [node.lineno for node in ast.walk(tree) if isinstance(node, ast.Raise)]
    assert raisers == []


# --- outputs digest ---------------------------------------------------------


def test_outputs_digest_of_a_file_is_its_own_bytes(tmp_path: pathlib.Path) -> None:
    target = tmp_path / "summary.md"
    target.write_bytes(b"one line\n")

    digest, diagnostics = hashing.outputs_digest(target)

    assert diagnostics == []
    assert digest == hashlib.sha256(b"one line\n").hexdigest()


def test_outputs_digest_of_a_directory_is_the_collection_manifest(
    tmp_path: pathlib.Path,
) -> None:
    root = tmp_path / "outputs"
    (root / "nested").mkdir(parents=True)
    (root / "a.txt").write_bytes(b"alpha")
    (root / "nested" / "b.txt").write_bytes(b"beta")
    lines = [
        f"a.txt\x005\x00{hashlib.sha256(b'alpha').hexdigest()}",
        f"nested/b.txt\x004\x00{hashlib.sha256(b'beta').hexdigest()}",
    ]
    expected = hashlib.sha256(
        "".join(line + "\n" for line in lines).encode("utf-8")
    ).hexdigest()

    digest, diagnostics = hashing.outputs_digest(root)

    assert diagnostics == []
    assert digest == expected
    assert digest == collection_digest(root, ["nested/b.txt", "a.txt"])[0]


def test_outputs_digest_ignores_where_the_directory_lives(
    tmp_path: pathlib.Path,
) -> None:
    first = tmp_path / "one" / "outputs"
    second = tmp_path / "two" / "deeper" / "outputs"
    for root in (first, second):
        root.mkdir(parents=True)
        (root / "x.csv").write_bytes(b"1,2\n")
    assert hashing.outputs_digest(first)[0] == hashing.outputs_digest(second)[0]

    (second / "x.csv").write_bytes(b"1,3\n")

    assert hashing.outputs_digest(first)[0] != hashing.outputs_digest(second)[0]


def test_outputs_digest_of_an_empty_directory_is_the_empty_digest(
    tmp_path: pathlib.Path,
) -> None:
    (tmp_path / "outputs").mkdir()

    digest, diagnostics = hashing.outputs_digest(tmp_path / "outputs")

    assert diagnostics == []
    assert digest == EMPTY_SHA256 == hashlib.sha256(b"").hexdigest()


def test_outputs_digest_of_a_missing_path_is_a_diagnostic(
    tmp_path: pathlib.Path,
) -> None:
    digest, diagnostics = hashing.outputs_digest(tmp_path / "absent")

    assert digest == ""
    assert [diagnostic.code for diagnostic in diagnostics] == ["PIN.MISSING"]
