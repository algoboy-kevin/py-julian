"""Tests for :mod:`julian.pins` — pins, lineage, gaps and verification.

The conformance fixture (``tests/fixtures/conformance_repo``) is the second
source of truth here: it holds a collection pin (``tape_raw``), a derived pin
that names it (``tape_1s``) and a partial, unverified one (``legacy_feed``), with
every digest computed from bytes in the repository. Tests that need to write copy
it into ``tmp_path`` first; nothing here edits the fixture, and nothing here
touches the network: a remote read is proved with an injected fetcher.

Three properties the tests deliberately hold down, because they are contracts:

* a refusal never writes — the manifest's bytes are compared before and after;
* a collection digest is :func:`julian.hashing.collection_digest` over the same
  members, so the pin module cannot drift from the hashing contract;
* invalidation walks ancestry depth-first with a visited set, so a diamond is
  reported once and a loop in a hand-edited manifest terminates.
"""

from __future__ import annotations

import ast
import hashlib
import pathlib
import shutil
import tomllib

import pytest
from click.testing import CliRunner

from julian import hashing, manifest, pins
from julian.cli import main

FIXTURE = pathlib.Path(__file__).parent / "fixtures" / "conformance_repo"

#: The fixture's collection pin and its members, in the order hashing sorts them.
TAPE_RAW_MEMBERS = (
    "data/tape_raw/part-000.csv",
    "data/tape_raw/part-001.csv",
)

#: A line of prose under a ``[[data]]`` entry in the fixture: a rewrite that
#: rebuilds the document from a dict would drop it.
FIXTURE_COMMENT = "# Partial and unverified on purpose: probe P2 refuted it, so no run consumes it."


# --- helpers ---------------------------------------------------------------


def _copy(tmp_path: pathlib.Path) -> pathlib.Path:
    """A writable copy of the conformance fixture."""
    target = tmp_path / "repo"
    shutil.copytree(FIXTURE, target)
    return target


def _manifest_bytes(root: pathlib.Path) -> bytes:
    return (root / "RESEARCH.toml").read_bytes()


def _entries(root: pathlib.Path) -> dict[str, dict]:
    """The ``[[data]]`` entries as plain dicts, keyed by name."""
    parsed = tomllib.loads((root / "RESEARCH.toml").read_text(encoding="utf-8"))
    return {entry["name"]: entry for entry in parsed["data"]}


def _shape_problems(root: pathlib.Path) -> list:
    document, load_problems = manifest.load(root / "RESEARCH.toml")
    assert load_problems == [], load_problems
    return manifest.validate_shape(document)


def _mark_invalidated(root: pathlib.Path, name: str) -> None:
    """Flag one pin append-only, the way another writer would (PRD §6.4 rule 5)."""
    document, problems = manifest.load(root / "RESEARCH.toml")
    assert problems == [], problems
    assert document is not None
    for entry in document["data"]:
        if entry["name"] == name:
            entry["invalidated"] = True
    manifest.dump(document, root / "RESEARCH.toml")


def _codes(diagnostics) -> list[str]:
    return [diagnostic.code for diagnostic in diagnostics]


def _snapshot(root: pathlib.Path) -> dict[str, bytes]:
    return {
        path.relative_to(root).as_posix(): path.read_bytes()
        for path in sorted(root.rglob("*"))
        if path.is_file()
    }


def _stderr(result) -> str:
    """Click 8.2+ keeps stderr apart; older releases mix it into ``output``."""
    return result.stderr if result.stderr is not None else result.output


# --- add: single file and collection ---------------------------------------


def test_add_single_file_pin_round_trips(tmp_path: pathlib.Path) -> None:
    root = _copy(tmp_path)
    target = root / "data" / "tape_1s" / "bars-1m.csv"
    target.write_bytes(b"minute,mid\n00:01,100.5\n")

    assert pins.add(root, "bars_1m", ["data/tape_1s/bars-1m.csv"], fidelity="1 m bars") == []
    assert _shape_problems(root) == []

    entry = _entries(root)["bars_1m"]
    digest, problems = hashing.sha256_file(target)
    assert problems == []
    assert entry["collection"] is False
    assert entry["sha256"] == digest
    assert entry["bytes"] == target.stat().st_size
    assert entry["complete"] is True
    assert entry["gaps"] == []
    assert entry["formats"] == {}
    assert entry["parents"] == []
    assert entry["producer"] == ""
    assert entry["replicated"] is False
    assert entry["verified"] is False
    assert entry["remote"] == ""
    assert entry["fidelity"] == "1 m bars"
    assert entry["path"] == "data/tape_1s/bars-1m.csv"
    assert "paths" not in entry
    # The legacy entries are untouched and the new pin is last.
    parsed = tomllib.loads((root / "RESEARCH.toml").read_text(encoding="utf-8"))
    assert [item["name"] for item in parsed["data"]][:3] == [
        "tape_raw",
        "tape_1s",
        "legacy_feed",
    ]


def test_add_collection_pin_round_trips(tmp_path: pathlib.Path) -> None:
    root = _copy(tmp_path)
    third = root / "data" / "tape_raw" / "part-002.csv"
    third.write_bytes(b"ts,px\n1,100\n")
    members = [*TAPE_RAW_MEMBERS, "data/tape_raw/part-002.csv"]

    assert pins.add(root, "tape_raw_v2", members, fidelity="0.1 s bbo") == []
    assert _shape_problems(root) == []

    entry = _entries(root)["tape_raw_v2"]
    digest, problems = hashing.collection_digest(root, members)
    assert problems == []
    assert entry["collection"] is True
    assert entry["sha256"] == digest
    assert entry["bytes"] == sum((root / member).stat().st_size for member in members)
    assert entry["paths"] == list(members)
    assert "path" not in entry
    # Member order on the command line is irrelevant: the manifest records them sorted.
    assert pins.add(root, "tape_raw_v3", list(reversed(members))) == []
    assert _entries(root)["tape_raw_v3"]["sha256"] == digest


def test_add_records_a_format_pair_only_when_both_members_are_supplied(
    tmp_path: pathlib.Path,
) -> None:
    root = _copy(tmp_path)
    archive = root / "data" / "tape_1s" / "bars-1s.csv"
    working = root / "data" / "tape_1s" / "bars-1s.parquet"
    working.write_bytes(b"PAR1 not really\n")

    assert (
        pins.add(
            root,
            "bars_pair",
            ["data/tape_1s/bars-1s.csv"],
            format_archive="data/tape_1s/bars-1s.csv",
            format_working="data/tape_1s/bars-1s.parquet",
        )
        == []
    )
    formats = _entries(root)["bars_pair"]["formats"]
    assert formats == {
        "archive": hashing.sha256_file(archive)[0],
        "working": hashing.sha256_file(working)[0],
    }

    # One member alone would have to be dropped silently, so the write is refused.
    before = _manifest_bytes(root)
    problems = pins.add(
        root,
        "bars_archive_only",
        ["data/tape_1s/bars-1s.csv"],
        format_archive="data/tape_1s/bars-1s.csv",
    )
    assert _codes(problems) == ["PIN.FORMAT"]
    assert problems[0].is_error
    assert _manifest_bytes(root) == before


def test_add_accepts_an_absolute_member_inside_the_repository(
    tmp_path: pathlib.Path,
) -> None:
    root = _copy(tmp_path)
    absolute = root / "data" / "tape_1s" / "bars-1s.csv"

    assert pins.add(root, "absolute", [str(absolute)]) == []
    assert _entries(root)["absolute"]["path"] == "data/tape_1s/bars-1s.csv"

    outside = tmp_path / "outside.csv"
    outside.write_bytes(b"not in the repo\n")
    assert _codes(pins.add(root, "outside", [str(outside)])) == ["PIN.PATH"]


def test_add_refuses_a_duplicate_name(tmp_path: pathlib.Path) -> None:
    root = _copy(tmp_path)
    before = _manifest_bytes(root)
    problems = pins.add(root, "tape_raw", ["data/tape_raw/part-000.csv"])
    assert _codes(problems) == ["PIN.EXISTS"]
    assert _manifest_bytes(root) == before


# --- verify: local digests -------------------------------------------------


def test_collection_digest_matches_hashing_and_a_changed_member_is_a_mismatch(
    tmp_path: pathlib.Path,
) -> None:
    root = _copy(tmp_path)
    assert pins.add(root, "raw_copy", list(TAPE_RAW_MEMBERS)) == []
    recorded = _entries(root)["raw_copy"]["sha256"]
    expected, problems = hashing.collection_digest(root, TAPE_RAW_MEMBERS)
    assert problems == []
    assert recorded == expected
    assert pins.verify(root, "raw_copy") == []

    # One added byte in one member: a different collection manifest, same members.
    with (root / TAPE_RAW_MEMBERS[0]).open("ab") as handle:
        handle.write(b"X")
    found, problems = hashing.collection_digest(root, TAPE_RAW_MEMBERS)
    assert problems == []

    diagnostics = pins.verify(root, "raw_copy")
    assert {diagnostic.code for diagnostic in diagnostics} == {"PIN.MISMATCH"}
    assert all(diagnostic.subject == "raw_copy" for diagnostic in diagnostics)
    assert all(diagnostic.is_error for diagnostic in diagnostics)
    assert any(
        recorded in diagnostic.hint and found in diagnostic.hint
        for diagnostic in diagnostics
    )


def test_verify_reports_a_missing_member_as_pin_missing(tmp_path: pathlib.Path) -> None:
    root = _copy(tmp_path)
    assert pins.add(root, "raw_copy", list(TAPE_RAW_MEMBERS)) == []
    (root / TAPE_RAW_MEMBERS[1]).unlink()

    diagnostics = pins.verify(root, "raw_copy")
    assert _codes(diagnostics) == ["PIN.MISSING"]
    assert diagnostics[0].is_error
    assert diagnostics[0].subject == "raw_copy"
    assert TAPE_RAW_MEMBERS[1] in diagnostics[0].hint


def test_a_directory_derived_collection_fails_the_pin_when_a_member_is_lost(
    tmp_path: pathlib.Path,
) -> None:
    """The fixture's collection records a directory, so loss still fails closed.

    ``tape_raw`` names ``path = "data/tape_raw"`` rather than its members, so a
    deleted member cannot be reported as ``PIN.MISSING``: the member list is
    re-read from the directory and the collection digest no longer matches. The
    pin still fails — PRD §6.6: partial loss fails the pin — and a pin added by
    this module, which records its members, reports ``PIN.MISSING`` instead.
    """
    root = _copy(tmp_path)
    (root / TAPE_RAW_MEMBERS[1]).unlink()

    diagnostics = pins.verify(root, "tape_raw")
    assert {diagnostic.code for diagnostic in diagnostics} == {"PIN.MISMATCH"}
    assert all(diagnostic.is_error for diagnostic in diagnostics)
    assert all(diagnostic.subject == "tape_raw" for diagnostic in diagnostics)


def test_verify_unknown_pin_is_an_error_not_a_pass(tmp_path: pathlib.Path) -> None:
    root = _copy(tmp_path)
    diagnostics = pins.verify(root, "does_not_exist")
    assert _codes(diagnostics) == ["PIN.UNKNOWN"]
    assert diagnostics[0].is_error
    assert diagnostics[0].subject == "does_not_exist"


# --- add: lineage ----------------------------------------------------------


def test_add_refuses_an_unknown_parent_without_writing(tmp_path: pathlib.Path) -> None:
    root = _copy(tmp_path)
    before = _manifest_bytes(root)

    problems = pins.add(
        root,
        "derived",
        ["data/tape_1s/bars-1s.csv"],
        parents=["ghost_capture"],
    )
    assert _codes(problems) == ["PIN.PARENT"]
    assert problems[0].is_error
    assert problems[0].subject == "ghost_capture"
    assert "ghost_capture" in problems[0].hint
    assert _manifest_bytes(root) == before
    assert "derived" not in _entries(root)


def test_add_refuses_a_self_parent(tmp_path: pathlib.Path) -> None:
    root = _copy(tmp_path)
    before = _manifest_bytes(root)
    problems = pins.add(root, "loop", ["data/tape_1s/bars-1s.csv"], parents=["loop"])
    assert _codes(problems) == ["PIN.CYCLE"]
    assert _manifest_bytes(root) == before


def test_add_refuses_a_two_pin_cycle(tmp_path: pathlib.Path) -> None:
    """A loop another writer left in the manifest cannot be built on.

    ``add`` only names existing pins, so it cannot close a fresh two-pin loop by
    itself; it can inherit one. The fixture is given ``a -> b -> a`` and the next
    derived pin is refused rather than appended on top of it.
    """
    root = _copy(tmp_path)
    assert pins.add(root, "a", ["data/tape_1s/bars-1s.csv"]) == []
    assert (
        pins.add(root, "b", ["data/tape_1s/bars-1s.csv"], parents=["a"]) == []
    )
    document, problems = manifest.load(root / "RESEARCH.toml")
    assert problems == []
    assert document is not None
    for entry in document["data"]:
        if entry["name"] == "a":
            entry["parents"] = ["b"]
    manifest.dump(document, root / "RESEARCH.toml")
    before = _manifest_bytes(root)

    refused = pins.add(root, "c", ["data/tape_1s/bars-1s.csv"], parents=["a"])
    assert _codes(refused) == ["PIN.CYCLE"]
    assert refused[0].is_error
    assert refused[0].subject == "c"
    assert "->" in refused[0].hint
    assert _manifest_bytes(root) == before
    assert "c" not in _entries(root)

    # The same loop, entered from the other side, is caught as well.
    assert _codes(
        pins.add(root, "d", ["data/tape_1s/bars-1s.csv"], parents=["b"])
    ) == ["PIN.CYCLE"]


def test_add_accepts_a_diamond(tmp_path: pathlib.Path) -> None:
    """Two parents that share an ancestor are a DAG, not a cycle."""
    root = _copy(tmp_path)
    member = ["data/tape_1s/bars-1s.csv"]
    assert pins.add(root, "left", member, parents=["tape_raw"]) == []
    assert pins.add(root, "right", member, parents=["tape_raw"]) == []
    assert (
        pins.add(root, "joined", member, parents=["left", "right"], producer="run:R_EXP_1")
        == []
    )
    entry = _entries(root)["joined"]
    assert entry["parents"] == ["left", "right"]
    assert entry["producer"] == "run:R_EXP_1"
    assert _shape_problems(root) == []


# --- verify: the remote (injected fetcher, never a socket) -----------------


def _pin_with_remote(root: pathlib.Path, name: str = "remote_pin") -> str:
    """Add one single-file pin that records a remote, and return its digest."""
    assert (
        pins.add(
            root,
            name,
            ["data/tape_1s/bars-1s.csv"],
            remote="https://example.invalid/data/bars-1s.csv",
        )
        == []
    )
    return _entries(root)[name]["sha256"]


def test_verify_reads_the_remote_once_and_reports_a_mismatch(
    tmp_path: pathlib.Path,
) -> None:
    root = _copy(tmp_path)
    recorded = _pin_with_remote(root)
    calls: list[str] = []

    def fetcher(url: str) -> bytes:
        calls.append(url)
        return b"some other bytes entirely\n"

    diagnostics = pins.verify(root, "remote_pin", fetcher)

    assert calls == ["https://example.invalid/data/bars-1s.csv"], "read exactly once"
    assert _codes(diagnostics) == ["PIN.MISMATCH"]
    found = hashing.sha256_bytes(b"some other bytes entirely\n")
    assert diagnostics[0].subject == "remote_pin"
    assert recorded in diagnostics[0].hint
    assert found in diagnostics[0].hint


def test_verify_accepts_the_remote_when_bytes_stream_and_digests_agree(
    tmp_path: pathlib.Path,
) -> None:
    root = _copy(tmp_path)
    recorded = _pin_with_remote(root)
    payload = (root / "data" / "tape_1s" / "bars-1s.csv").read_bytes()

    assert pins.verify(root, "remote_pin", lambda url: payload) == []
    # A fetcher that streamed its own digest, and one that hands back an open
    # stream, are the other two shapes the contract allows.
    assert pins.verify(root, "remote_pin", lambda url: recorded) == []
    assert pins.verify(root, "remote_pin", lambda url: _Reader(payload)) == []


class _Reader:
    """A minimal readable stream: one read per block, then empty."""

    def __init__(self, payload: bytes) -> None:
        self._payload = payload

    def read(self, size: int = -1) -> bytes:
        payload, self._payload = self._payload, b""
        return payload


def test_verify_reports_an_unreachable_remote_as_a_diagnostic(
    tmp_path: pathlib.Path,
) -> None:
    root = _copy(tmp_path)
    _pin_with_remote(root)

    def broken(url: str) -> bytes:
        raise OSError("connection refused")

    diagnostics = pins.verify(root, "remote_pin", broken)

    assert _codes(diagnostics) == ["PIN.REMOTE_UNVERIFIABLE"]
    assert diagnostics[0].is_error
    assert diagnostics[0].subject == "remote_pin"
    assert "connection refused" in diagnostics[0].hint
    assert "https://example.invalid" in diagnostics[0].hint


def test_verify_is_local_only_without_a_fetcher_or_the_flag(
    tmp_path: pathlib.Path,
) -> None:
    """The default never dials: a recorded ``hf:``-style remote is not a URL.

    This is what makes ``julian pin verify tape_raw`` exit 0 in a copy of the
    fixture, whose remotes are artifact-host paths the stdlib cannot GET.
    """
    root = _copy(tmp_path)
    _pin_with_remote(root)

    assert pins.verify(root, "remote_pin") == []
    assert pins.verify(root, "remote_pin", remote=False) == []
    # ... and an explicit request does dial, so the flag is not a no-op.
    def offline(url: str) -> bytes:
        raise OSError("no network in this test")

    assert _codes(pins.verify(root, "remote_pin", remote=True, fetcher=offline)) == [
        "PIN.REMOTE_UNVERIFIABLE"
    ]


def test_verify_does_not_pass_when_the_fetcher_returns_something_unusable(
    tmp_path: pathlib.Path,
) -> None:
    root = _copy(tmp_path)
    _pin_with_remote(root)
    diagnostics = pins.verify(root, "remote_pin", lambda url: 42)
    assert _codes(diagnostics) == ["PIN.REMOTE_UNVERIFIABLE"]
    assert "int" in diagnostics[0].hint


# --- invalidation ----------------------------------------------------------


def test_invalidation_cascades_to_child_and_grandchild(tmp_path: pathlib.Path) -> None:
    root = _copy(tmp_path)
    member = ["data/tape_1s/bars-1s.csv"]
    assert pins.add(root, "tape_5s", member, parents=["tape_1s"]) == []

    assert pins.invalidated_pins(root) == []
    _mark_invalidated(root, "tape_raw")

    reported = {diagnostic.subject: diagnostic for diagnostic in pins.invalidated_pins(root)}
    assert set(reported) == {"tape_raw", "tape_1s", "tape_5s"}
    assert all(diagnostic.code == "PIN.INVALIDATED" for diagnostic in reported.values())
    # The grandchild names the root that did it, not just its own parent.
    assert "tape_raw" in reported["tape_5s"].hint
    assert "tape_raw" in reported["tape_1s"].hint
    # A pin on another branch is unaffected.
    assert pins.invalidated(root, "legacy_feed") == []


def test_invalidation_walks_a_diamond_once_and_survives_a_loop(
    tmp_path: pathlib.Path,
) -> None:
    root = _copy(tmp_path)
    member = ["data/tape_1s/bars-1s.csv"]
    assert pins.add(root, "base", member) == []
    assert pins.add(root, "left", member, parents=["base"]) == []
    assert pins.add(root, "right", member, parents=["base"]) == []
    assert pins.add(root, "top", member, parents=["left", "right"]) == []

    _mark_invalidated(root, "base")
    subjects = [diagnostic.subject for diagnostic in pins.invalidated_pins(root)]
    assert subjects.count("top") == 1, "a diamond is reported once"
    assert set(subjects) == {"base", "left", "right", "top"}

    # Break the lineage into a loop: the walk must terminate, not recurse.
    document, problems = manifest.load(root / "RESEARCH.toml")
    assert problems == []
    assert document is not None
    for entry in document["data"]:
        if entry["name"] == "left":
            entry["parents"] = ["right"]
    manifest.dump(document, root / "RESEARCH.toml")
    _mark_invalidated(root, "base")

    # `top` is now reached through a looping ancestry; nothing is flagged and
    # nothing hangs.
    assert [d.subject for d in pins.invalidated_pins(root) if d.subject == "top"] == [
        "top"
    ], "still reached through a looping branch"
    assert pins.invalidated(root, "top") != []


# --- gaps ------------------------------------------------------------------


def test_gaps_lists_declared_gaps_missing_members_and_unverified(
    tmp_path: pathlib.Path,
) -> None:
    root = _copy(tmp_path)
    described = pins.gaps(root, "legacy_feed")
    assert _codes(described) == ["PIN.INCOMPLETE", "PIN.GAP", "PIN.UNVERIFIED"]
    assert all(diagnostic.subject == "legacy_feed" for diagnostic in described)
    assert all(not diagnostic.is_error for diagnostic in described), "a gap is a fact"
    assert any("vendor outage" in diagnostic.hint for diagnostic in described)

    (root / "data" / "legacy_feed" / "feed-2026-09.csv").unlink()
    after = pins.gaps(root, "legacy_feed")
    assert "PIN.MISSING" in _codes(after)
    missing = next(d for d in after if d.code == "PIN.MISSING")
    assert missing.is_error
    assert missing.subject == "data/legacy_feed/feed-2026-09.csv"

    # A complete, present, verified pin has nothing to report.
    assert pins.gaps(root, "tape_raw") == []
    assert _codes(pins.gaps(root, "nope")) == ["PIN.UNKNOWN"]


def test_gaps_is_read_only(tmp_path: pathlib.Path) -> None:
    root = _copy(tmp_path)
    before = _snapshot(root)
    pins.gaps(root, "legacy_feed")
    pins.gaps(root, "tape_raw")
    assert _snapshot(root) == before


# --- the conformance fixture ----------------------------------------------


def test_fixture_pins_verify_clean_and_read_only(tmp_path: pathlib.Path) -> None:
    root = _copy(tmp_path)
    before = _snapshot(root)

    for name in ("tape_raw", "tape_1s", "legacy_feed"):
        assert pins.verify(root, name) == [], name

    assert _snapshot(root) == before, "verify wrote nothing"
    assert not list(root.glob(".*.tmp")), "no temporary file outlived the call"


def test_fixture_collection_members_are_read_from_its_recorded_directory() -> None:
    """The fixture records ``path = "data/tape_raw"``; members come from the dir."""
    document, problems = manifest.load(FIXTURE / "RESEARCH.toml")
    assert problems == []
    assert document is not None
    entry = next(item for item in document["data"] if item["name"] == "tape_raw")
    members = pins._members(FIXTURE.resolve(), entry)
    assert members == list(TAPE_RAW_MEMBERS)
    digest, problems = hashing.collection_digest(FIXTURE.resolve(), members)
    assert problems == []
    assert digest == entry["sha256"]


# --- the per-pin dataset root and git-lfs pointers -------------------------

#: The pointer a bare clone leaves behind in place of a git-lfs object's bytes.
LFS_POINTER = (
    b"version https://git-lfs.github.com/spec/v1\n"
    b"oid sha256:" + b"0" * 64 + b"\n"
    b"size 4096\n"
)


def test_members_skips_hidden_path_components(tmp_path: pathlib.Path) -> None:
    """A fetch's ``.cache/`` metadata must never enter a digest."""
    root = _copy(tmp_path)
    cache = root / "data" / "tape_raw" / ".cache" / "huggingface"
    cache.mkdir(parents=True)
    (cache / "blob").write_bytes(b"metadata, not a member")
    (root / "data" / "tape_raw" / ".hidden.csv").write_bytes(b"ignored too")

    entry = _entries(root)["tape_raw"]
    members = pins._members(root.resolve(), entry)

    assert members == list(TAPE_RAW_MEMBERS)
    digest, problems = hashing.collection_digest(root, members)
    assert problems == []
    assert digest == entry["sha256"]


def test_verify_hashes_members_at_the_pin_dataset_root(tmp_path: pathlib.Path) -> None:
    """The seam card 2 fills: bytes are hashed at ``dataset_root``, not the study."""
    study = _copy(tmp_path)
    dataset = tmp_path / "dataset"
    for member in TAPE_RAW_MEMBERS:
        target = dataset / member
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(FIXTURE / member, target)
    shutil.rmtree(study / "data" / "tape_raw")

    # The recorded members are gone from the study root...
    assert "PIN.MISSING" in _codes(pins.verify(study, "tape_raw"))
    # ...but the same pin verifies unchanged at its dataset root.
    assert pins.verify(study, "tape_raw", dataset_root=dataset) == []


def test_verify_reports_a_git_lfs_pointer_instead_of_a_mismatch(
    tmp_path: pathlib.Path,
) -> None:
    root = _copy(tmp_path)
    target = root / "data" / "tape_1s" / "bars-1m.csv"
    target.write_bytes(b"minute,mid\n00:01,100.5\n")
    assert pins.add(root, "bars_1m", ["data/tape_1s/bars-1m.csv"], fidelity="1 m bars") == []
    assert _entries(root)["bars_1m"]["bytes"] != len(LFS_POINTER)

    target.write_bytes(LFS_POINTER)  # a bare clone leaves the pointer behind
    diagnostics = pins.verify(root, "bars_1m")

    assert _codes(diagnostics) == ["PIN.LFS_POINTER"]
    assert diagnostics[0].is_error
    assert "git lfs pull" in diagnostics[0].hint
    assert "julian data fetch" in diagnostics[0].hint


def test_verify_reports_a_pointer_member_of_a_collection(tmp_path: pathlib.Path) -> None:
    root = _copy(tmp_path)
    (root / TAPE_RAW_MEMBERS[0]).write_bytes(LFS_POINTER)

    assert _codes(pins.verify(root, "tape_raw")) == ["PIN.LFS_POINTER"]


def test_verify_reports_a_short_real_file_as_a_mismatch(tmp_path: pathlib.Path) -> None:
    root = _copy(tmp_path)
    target = root / "data" / "tape_1s" / "bars-1m.csv"
    target.write_bytes(b"a real pinned file\n")
    assert pins.add(root, "bars_1m", ["data/tape_1s/bars-1m.csv"], fidelity="1 m bars") == []

    target.write_bytes(b"x")  # short, but not a pointer
    codes = _codes(pins.verify(root, "bars_1m"))

    assert "PIN.MISMATCH" in codes
    assert "PIN.LFS_POINTER" not in codes


def test_a_file_that_starts_with_the_pointer_marker_but_matches_its_size_hashes(
    tmp_path: pathlib.Path,
) -> None:
    """A pointer is only a pointer when its size differs from the record."""
    root = _copy(tmp_path)
    target = root / "data" / "tape_1s" / "bars-1m.csv"
    payload = LFS_POINTER + b"real bytes that follow the marker\n"
    target.write_bytes(payload)
    assert pins.add(root, "bars_1m", ["data/tape_1s/bars-1m.csv"], fidelity="1 m bars") == []

    assert pins.verify(root, "bars_1m") == []


# --- the CLI ---------------------------------------------------------------


def test_cli_pin_add_appends_and_preserves_comments(
    tmp_path: pathlib.Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    root = _copy(tmp_path)
    monkeypatch.chdir(root)

    result = CliRunner().invoke(
        main,
        [
            "pin",
            "add",
            "bars_1m",
            "--path",
            "data/tape_1s/bars-1s.csv",
            "--fidelity",
            "1 m bars",
            "--parent",
            "tape_raw",
            "--producer",
            "run:R_EXP_1",
        ],
    )
    assert result.exit_code == 0, _stderr(result)
    assert "bars_1m" in result.output

    text = (root / "RESEARCH.toml").read_text(encoding="utf-8")
    assert FIXTURE_COMMENT in text, "an existing comment survived the rewrite"
    assert "# RESEARCH.toml — RES-001" in text
    entry = _entries(root)["bars_1m"]
    assert entry["parents"] == ["tape_raw"]
    assert entry["producer"] == "run:R_EXP_1"
    assert _shape_problems(root) == []


def test_cli_pin_add_with_an_unknown_parent_exits_two(
    tmp_path: pathlib.Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    root = _copy(tmp_path)
    monkeypatch.chdir(root)
    before = _manifest_bytes(root)

    result = CliRunner().invoke(
        main,
        [
            "pin",
            "add",
            "orphan",
            "--path",
            "data/tape_1s/bars-1s.csv",
            "--parent",
            "ghost",
        ],
    )
    assert result.exit_code == 2
    stderr = _stderr(result)
    assert "PIN.PARENT" in stderr
    assert "ghost" in stderr
    assert result.stdout == ""
    assert _manifest_bytes(root) == before


def test_cli_pin_verify_exits_zero_then_two_on_one_corrupted_byte(
    tmp_path: pathlib.Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    root = _copy(tmp_path)
    monkeypatch.chdir(root)
    runner = CliRunner()

    clean = runner.invoke(main, ["pin", "verify", "tape_raw"])
    assert clean.exit_code == 0, _stderr(clean)
    assert "tape_raw" in clean.output

    with (root / TAPE_RAW_MEMBERS[0]).open("ab") as handle:
        handle.write(b"X")

    corrupted = runner.invoke(main, ["pin", "verify", "tape_raw"])
    assert corrupted.exit_code == 2
    stderr = _stderr(corrupted)
    assert "PIN.MISMATCH" in stderr
    assert "tape_raw" in stderr


def test_cli_pin_gaps_lists_and_exits_zero(
    tmp_path: pathlib.Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    root = _copy(tmp_path)
    monkeypatch.chdir(root)
    runner = CliRunner()

    result = runner.invoke(main, ["pin", "gaps", "legacy_feed"])
    assert result.exit_code == 0, _stderr(result)
    assert "PIN.GAP" in result.output
    assert "vendor outage" in result.output

    clean = runner.invoke(main, ["pin", "gaps", "tape_raw"])
    assert clean.exit_code == 0
    assert "complete, present and verified" in clean.output


def test_cli_pin_errors_are_named_on_stderr(
    tmp_path: pathlib.Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    root = _copy(tmp_path)
    monkeypatch.chdir(root)
    result = CliRunner().invoke(main, ["pin", "verify", "absent_pin"])
    assert result.exit_code == 2
    assert "PIN.UNKNOWN" in _stderr(result)
    assert "absent_pin" in _stderr(result)

    missing_repo = tmp_path / "elsewhere"
    missing_repo.mkdir()
    monkeypatch.chdir(missing_repo)
    outside = CliRunner().invoke(main, ["pin", "gaps", "tape_raw"])
    assert outside.exit_code == 2
    assert "not a julian repository" in _stderr(outside)


# --- module shape ----------------------------------------------------------


def _module_level_imports(tree: ast.Module) -> set[str]:
    names: set[str] = set()
    for node in tree.body:
        if isinstance(node, ast.Import):
            names.update(alias.name.split(".")[0] for alias in node.names)
        elif isinstance(node, ast.ImportFrom) and node.level == 0 and node.module:
            names.add(node.module.split(".")[0])
    return names


def _imports_inside_functions(tree: ast.Module) -> dict[str, list[int]]:
    found: dict[str, list[int]] = {}
    for node in ast.walk(tree):
        if not isinstance(node, ast.FunctionDef):
            continue
        for inner in ast.walk(node):
            if isinstance(inner, ast.Import):
                for alias in inner.names:
                    found.setdefault(alias.name.split(".")[0], []).append(inner.lineno)
            elif isinstance(inner, ast.ImportFrom) and inner.module:
                found.setdefault(inner.module.split(".")[0], []).append(inner.lineno)
    return found


def test_pins_module_keeps_the_network_and_the_toml_seam_lazy() -> None:
    """Importing :mod:`julian.pins` must not pull ``tomlkit`` or ``urllib`` in.

    ``julian.manifest`` is the only module allowed to import ``tomlkit``, and the
    HTTP client is imported inside the default fetcher, so a pin command that
    never touches a remote pays for neither.
    """
    source = pathlib.Path(pins.__file__).read_text(encoding="utf-8")
    tree = ast.parse(source)
    top = _module_level_imports(tree)
    assert top == {"hashlib", "pathlib", "typing", "julian", "__future__"}, top
    inside = _imports_inside_functions(tree)
    assert "urllib" in inside
    assert "tomlkit" not in top
    assert "tomlkit" not in inside
    # Nothing in the module opens a socket outside the one HTTP entry point.
    assert source.count("opener.open(") == 1


# --- verify --remote: the lister seam and the write-back (S18) --------------


@pytest.fixture()
def no_network(monkeypatch: pytest.MonkeyPatch):
    """Fail the test if anything opens a socket: only the injected seam may run."""

    import socket

    def boom(*args, **kwargs):
        raise AssertionError(
            "a socket was opened: a remote read must go through the injected seam"
        )

    monkeypatch.setattr(socket.socket, "connect", boom)
    monkeypatch.setattr(socket.socket, "connect_ex", boom)
    monkeypatch.setattr(socket, "create_connection", boom)


def test_the_socket_guard_fails_anything_that_dials(no_network) -> None:
    """The guard itself bites: a real connect attempt raises instead of passing."""
    import socket

    with pytest.raises(AssertionError, match="a socket was opened"):
        socket.create_connection(("127.0.0.1", 9), timeout=0.01)


def _dataset_repo(
    tmp_path: pathlib.Path,
    *,
    collection: bool = True,
    revision: str = "3f9c1ab",
    repo: str = "hf:owner/data-repo",
) -> tuple[pathlib.Path, str, list[str]]:
    """A valid study whose one added pin lives on a declared dataset.

    The conformance fixture supplies the valid top-level manifest (schema, id,
    slug, thesis); the test adds one ``[[dataset]]`` and one ``[[data]]`` entry,
    so this repo is a repo ``check`` would accept, not a hand-rolled document.
    """
    root = _copy(tmp_path)
    payloads = {
        "data/raw/a.csv": b"a,b\n1,2\n",
        "data/raw/b.csv": b"3,4\n",
    }
    if not collection:
        first = next(iter(payloads))
        payloads = {first: payloads[first]}
    for relpath, payload in payloads.items():
        target = root / relpath
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(payload)
    members = sorted(payloads)
    if collection:
        digest, problems = hashing.collection_digest(root, members)
    else:
        digest, problems = hashing.sha256_file(root / members[0])
    assert problems == [], problems

    document, load_problems = manifest.load(root / "RESEARCH.toml")
    assert load_problems == [] and document is not None
    manifest.array_of_tables(document, "dataset").append(
        {
            "id": "raw",
            "repo": repo,
            "role": "captured",
            "revision": revision,
            "visibility": "private",
        }
    )
    entry: dict = {
        "name": "raw_pin",
        "collection": collection,
        "sha256": digest,
        "bytes": sum(len(payload) for payload in payloads.values()),
        "complete": True,
        "gaps": [],
        "fidelity": "test",
        "formats": {},
        "parents": [],
        "producer": "",
        "replicated": False,
        "verified": False,
        "remote": "",
        "dataset": "raw",
    }
    if collection:
        entry["paths"] = members
    else:
        entry["path"] = members[0]
    manifest.array_of_tables(document, "data").append(entry)
    manifest.dump(document, root / "RESEARCH.toml")
    assert _shape_problems(root) == []
    return root, digest, members


def _member_listing(root: pathlib.Path, members: list[str]) -> list[tuple[str, int, str]]:
    """The listing a correct remote serves for ``members`` at ``root``."""
    listing: list[tuple[str, int, str]] = []
    for member in members:
        digest, problems = hashing.sha256_file(root / member)
        assert problems == [], problems
        listing.append((member, (root / member).stat().st_size, digest))
    return listing


def test_hf_remote_maps_to_the_datasets_resolve_url_at_the_commit() -> None:
    """S18's one mapping: hf:owner/name/<path> -> datasets/<owner>/<name>/resolve/<rev>/<path>."""
    assert pins.hf_url("hf:owner/data-repo/data/raw/", "3f9c1ab", "data/raw/a.csv") == (
        "https://huggingface.co/datasets/owner/data-repo/resolve/3f9c1ab/data/raw/a.csv"
    )
    # A remote naming the repository root keeps the member path as recorded.
    assert pins.hf_url("hf:owner/data-repo", "main", "data/raw/a.csv").endswith(
        "/resolve/main/data/raw/a.csv"
    )
    # No revision, no URL: reading whatever the default branch holds is not the contract.
    assert pins.hf_url("hf:owner/data-repo", "", "data/raw/a.csv") == ""
    assert pins.hf_url("https://example.invalid/x", "3f9c1ab", "a.csv") == ""


def test_remote_collection_is_proved_by_a_listing_and_writes_both_flags(
    tmp_path: pathlib.Path, no_network
) -> None:
    """R13.2: the digest comes from the listing, and a match writes the flags."""
    root, digest, members = _dataset_repo(tmp_path)
    calls: list[tuple[str, str]] = []
    listing = _member_listing(root, members)

    def lister(remote: str, revision: str):
        calls.append((remote, revision))
        return listing

    on_disk, problems = hashing.collection_digest(root, members)
    assert problems == []
    assert on_disk == digest, "the record is the on-disk digest of the same files"
    assert pins._listing_digest(listing) == on_disk, "one format, remote and local"

    assert pins.verify(root, "raw_pin", lister=lister) == []
    # The remote was read once, at the pin's dataset identity and recorded revision.
    assert calls == [("hf:owner/data-repo/data/raw", "3f9c1ab")]

    entry = _entries(root)["raw_pin"]
    assert entry["sha256"] == on_disk
    assert entry["replicated"] is True
    assert entry["verified"] is True


def test_remote_collection_mismatch_names_the_member_and_writes_nothing(
    tmp_path: pathlib.Path, no_network
) -> None:
    """R13.3: a differing member is named, and the manifest keeps its bytes."""
    root, _, members = _dataset_repo(tmp_path)
    before = _manifest_bytes(root)

    def lister(remote: str, revision: str):
        listing = _member_listing(root, members)
        other = members[-1]
        return [
            (relpath, size, "0" * 64 if relpath == other else digest)
            for relpath, size, digest in listing
        ]

    diagnostics = pins.verify(root, "raw_pin", lister=lister)

    assert _codes(diagnostics) == ["PIN.MISMATCH"]
    assert diagnostics[0].is_error
    assert members[-1] in diagnostics[0].hint
    assert _manifest_bytes(root) == before
    entry = _entries(root)["raw_pin"]
    assert entry["replicated"] is False
    assert entry["verified"] is False


def test_remote_verify_second_run_reads_once_and_writes_nothing_new(
    tmp_path: pathlib.Path, no_network
) -> None:
    """S18 idempotence: one read per run, and no rewrite after the first match."""
    root, _, members = _dataset_repo(tmp_path)
    calls: list[str] = []

    def lister(remote: str, revision: str):
        calls.append(remote)
        return _member_listing(root, members)

    assert pins.verify(root, "raw_pin", lister=lister) == []
    after_first = _manifest_bytes(root)
    assert _entries(root)["raw_pin"]["verified"] is True

    assert pins.verify(root, "raw_pin", lister=lister) == []
    assert len(calls) == 2, "one read per run"
    assert _manifest_bytes(root) == after_first


def test_remote_single_file_is_one_read_at_the_dataset_revision(
    tmp_path: pathlib.Path, no_network
) -> None:
    """R13.1: a single-file pin is proved by one read and writes both flags."""
    root, _, members = _dataset_repo(tmp_path, collection=False)
    urls: list[str] = []

    def fetcher(url: str) -> bytes:
        urls.append(url)
        return (root / members[0]).read_bytes()

    assert pins.verify(root, "raw_pin", fetcher=fetcher) == []

    assert urls == [
        "https://huggingface.co/datasets/owner/data-repo/resolve/3f9c1ab/data/raw/a.csv"
    ]
    entry = _entries(root)["raw_pin"]
    assert entry["replicated"] is True
    assert entry["verified"] is True


def test_remote_self_pin_reads_at_the_study_head(
    tmp_path: pathlib.Path, monkeypatch: pytest.MonkeyPatch, no_network
) -> None:
    """A pin with no dataset reads its recorded hf: remote at the study's HEAD."""
    root = _copy(tmp_path)
    document, problems = manifest.load(root / "RESEARCH.toml")
    assert problems == [] and document is not None
    for entry in document["data"]:
        if entry["name"] == "tape_raw":
            entry["replicated"] = False
            entry["verified"] = False
    manifest.dump(document, root / "RESEARCH.toml")
    monkeypatch.setattr("julian.gitops.head_rev", lambda base: "abcdef1")
    calls: list[tuple[str, str]] = []

    def lister(remote: str, revision: str):
        calls.append((remote, revision))
        return _member_listing(root, list(TAPE_RAW_MEMBERS))

    assert pins.verify(root, "tape_raw", lister=lister) == []
    assert calls == [("hf:owner/res-001-tape-queue/data/tape_raw/", "abcdef1")]
    assert _entries(root)["tape_raw"]["verified"] is True


def test_remote_without_a_readable_revision_writes_nothing(
    tmp_path: pathlib.Path, monkeypatch: pytest.MonkeyPatch, no_network
) -> None:
    """A recorded hf: remote with no revision is never read on a moving branch."""
    root = _copy(tmp_path)
    monkeypatch.setattr("julian.gitops.head_rev", lambda base: "")
    before = _manifest_bytes(root)
    read: list[str] = []

    def lister(remote: str, revision: str):
        read.append(remote)
        return []

    diagnostics = pins.verify(root, "tape_raw", lister=lister, remote=True)

    assert _codes(diagnostics) == ["PIN.REMOTE_UNVERIFIABLE"]
    assert read == [], "no read without a revision"
    assert _manifest_bytes(root) == before


def test_remote_served_pointer_is_named_not_a_mismatch(
    tmp_path: pathlib.Path, no_network
) -> None:
    """R13.4: a served git-lfs pointer reports its remedy, never a mismatch."""
    root, _, _ = _dataset_repo(tmp_path, collection=False)
    pointer = (
        b"version https://git-lfs.github.com/spec/v1\n"
        b"oid sha256:" + b"a" * 64 + b"\nsize 1234\n"
    )

    diagnostics = pins.verify(root, "raw_pin", fetcher=lambda url: pointer)

    assert _codes(diagnostics) == ["PIN.LFS_POINTER"]
    assert "git lfs pull" in diagnostics[0].hint
    assert _entries(root)["raw_pin"]["verified"] is False


def test_401_403_and_404_are_distinct_messages_and_never_carry_the_token() -> None:
    """R13.6: missing token, refused token and unknown path read differently."""
    url = (
        "https://huggingface.co/api/datasets/o/r/tree/main/data"
        "?recursive=true&token=SECRET"
    )
    missing = pins._http_failure(401, url, token="")
    refused = pins._http_failure(401, url, token="hf_secret")
    forbidden = pins._http_failure(403, url, token="hf_secret")
    absent = pins._http_failure(404, url, token="hf_secret")

    assert missing.code == refused.code == forbidden.code == "PIN.REMOTE_AUTH"
    assert absent.code == "PIN.REMOTE_NOT_FOUND"
    assert len({missing.hint, refused.hint, forbidden.hint, absent.hint}) == 4
    assert "none was found" in missing.hint
    assert "refused" in refused.hint
    assert "refused" in forbidden.hint
    assert "no such path" in absent.hint
    for failure in (missing, refused, forbidden, absent):
        assert "hf_secret" not in failure.hint
        assert "token=SECRET" not in failure.hint
        assert "recursive=true" not in failure.hint, "a query string is never quoted"


def test_a_failed_read_from_the_seam_keeps_its_code_and_writes_nothing(
    tmp_path: pathlib.Path, no_network
) -> None:
    """The seam's 401 stays PIN.REMOTE_AUTH end to end, and no flag is written."""
    root, _, _ = _dataset_repo(tmp_path, collection=False)

    def fetcher(url: str) -> bytes:
        raise pins.RemoteReadError(
            "PIN.REMOTE_AUTH", "the token was refused (HTTP 401)"
        )

    diagnostics = pins.verify(root, "raw_pin", fetcher=fetcher)

    assert _codes(diagnostics) == ["PIN.REMOTE_AUTH"]
    assert _entries(root)["raw_pin"]["verified"] is False


def test_a_cross_host_redirect_drops_the_authorization_header() -> None:
    """R13.5: a token never follows a redirect off the repository's host."""
    import urllib.request

    handler = pins._redirect_handler()
    request = urllib.request.Request(
        "https://huggingface.co/datasets/o/r/resolve/main/a.csv"
    )
    request.add_header("Authorization", "Bearer hf_secret")

    same_host = handler.redirect_request(
        request,
        None,
        302,
        "Found",
        {},
        "https://huggingface.co/datasets/o/r/resolve/main/b.csv",
    )
    assert "Authorization" in same_host.headers

    moved = handler.redirect_request(
        request, None, 302, "Found", {}, "https://cdn.example/a.csv"
    )
    assert "Authorization" not in moved.headers
    assert "Authorization" not in moved.unredirected_hdrs


def test_cli_pin_verify_remote_writes_the_flags(
    tmp_path: pathlib.Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The CLI path: `pin verify --remote` writes through the atomic dump."""
    root, _, members = _dataset_repo(tmp_path)
    listing = _member_listing(root, members)
    monkeypatch.setattr(pins, "_urllib_lister", lambda remote, revision: listing)
    monkeypatch.setenv("JULIAN_DATA_HOME", str(tmp_path / "datahome"))
    monkeypatch.chdir(root)

    result = CliRunner().invoke(
        main, ["pin", "verify", "raw_pin", "--remote", "--data-root", str(root)]
    )

    assert result.exit_code == 0, _stderr(result)
    entry = _entries(root)["raw_pin"]
    assert entry["replicated"] is True
    assert entry["verified"] is True


def test_remote_match_does_not_write_when_local_bytes_are_absent(
    tmp_path: pathlib.Path, no_network
) -> None:
    """A remote match never papers over a pin whose local bytes are gone."""
    root, _, members = _dataset_repo(tmp_path)
    listing = _member_listing(root, members)
    (root / members[0]).unlink()
    before = _manifest_bytes(root)

    diagnostics = pins.verify(root, "raw_pin", lister=lambda remote, revision: listing)

    assert "PIN.MISSING" in _codes(diagnostics)
    assert _manifest_bytes(root) == before
    entry = _entries(root)["raw_pin"]
    assert entry["replicated"] is False
    assert entry["verified"] is False


def test_remote_is_not_read_and_not_written_without_the_flag(
    tmp_path: pathlib.Path, no_network
) -> None:
    """`--no-remote` (remote=False) stays read-only even with a seam injected."""
    root, _, members = _dataset_repo(tmp_path)
    before = _manifest_bytes(root)
    read: list[str] = []

    def lister(remote: str, revision: str):
        read.append(remote)
        return _member_listing(root, members)

    assert pins.verify(root, "raw_pin", lister=lister, remote=False) == []
    assert read == [], "the local-only mode never dials"
    assert _manifest_bytes(root) == before


def _live_config() -> tuple[str, str, str]:
    """The opt-in live test's target: a real dataset repo, revision and member."""
    import os

    return (
        os.environ.get("JULIAN_LIVE_DATASET", ""),
        os.environ.get("JULIAN_LIVE_REVISION", ""),
        os.environ.get("JULIAN_LIVE_MEMBER", ""),
    )


_LIVE = _live_config()


@pytest.mark.skipif(
    not all(_LIVE),
    reason=(
        "set JULIAN_LIVE_DATASET=hf:owner/name, JULIAN_LIVE_REVISION and"
        " JULIAN_LIVE_MEMBER to run the one live remote test"
    ),
)
def test_live_remote_verification_against_a_real_dataset(
    tmp_path: pathlib.Path,
) -> None:
    """S18 verification 2: one live read against a real (private) dataset repo."""
    dataset, revision, member = _LIVE
    root = tmp_path / "study"
    (root / member).parent.mkdir(parents=True, exist_ok=True)

    listing = pins._urllib_lister(dataset, revision)
    sizes = {relpath: (size, digest) for relpath, size, digest in listing}
    assert member in sizes, f"{member} is not in the repository's listing at {revision}"

    url = pins.hf_url(dataset, revision, member)
    with pins._http_open(url, pins._hub_token(), pins.REMOTE_TIMEOUT) as response:
        payload = response.read()
    assert hashing.sha256_bytes(payload) == sizes[member][1]

    (root / member).write_bytes(payload)
    document = manifest.create()
    manifest.array_of_tables(document, "dataset").append(
        {
            "id": "live",
            "repo": dataset,
            "role": "captured",
            "revision": revision,
            "visibility": "private",
        }
    )
    manifest.dump(document, root / "RESEARCH.toml")
    assert pins.add(root, "live_pin", [member], dataset="live", data_root=root) == []

    assert pins.verify(root, "live_pin", remote=True) == []
    entry = _entries(root)["live_pin"]
    assert entry["replicated"] is True
    assert entry["verified"] is True


# --- replace: re-record an existing pin against the current bytes ----------


def _drop_release(root: pathlib.Path, release_id: str = "REL1") -> None:
    """Remove one ``[[release]]`` entry, so the pins it froze are no longer locked."""
    document, problems = manifest.load(root / "RESEARCH.toml")
    assert problems == [], problems
    assert document is not None
    releases = document["release"]
    for index, entry in enumerate(list(releases)):
        if entry["id"] == release_id:
            del releases[index]
    manifest.dump(document, root / "RESEARCH.toml")


def _data_entries(root: pathlib.Path) -> list[dict]:
    """The ``[[data]]`` entries as plain dicts, in manifest order."""
    parsed = tomllib.loads((root / "RESEARCH.toml").read_text(encoding="utf-8"))
    return list(parsed["data"])


def test_replace_rehashes_a_collection_in_place(tmp_path: pathlib.Path) -> None:
    root = _copy(tmp_path)
    members = list(TAPE_RAW_MEMBERS)
    assert pins.add(root, "raw_copy", members) == []
    order = [entry["name"] for entry in _data_entries(root)]
    before_digest = _entries(root)["raw_copy"]["sha256"]

    third = "data/tape_raw/part-002.csv"
    (root / third).write_bytes(b"ts,px\n1,100\n")
    fuller = sorted([*members, third])

    diagnostics = pins.add(root, "raw_copy", fuller, replace=True)
    assert _codes(diagnostics) == ["PIN.REPLACED"]
    assert not any(diagnostic.is_error for diagnostic in diagnostics)

    entry = _entries(root)["raw_copy"]
    digest, problems = hashing.collection_digest(root, fuller)
    assert problems == []
    assert entry["sha256"] == digest != before_digest
    assert entry["bytes"] == sum((root / member).stat().st_size for member in fuller)
    assert entry["paths"] == fuller
    assert entry["verified"] is False
    assert entry["replicated"] is False
    assert [item["name"] for item in _data_entries(root)] == order
    assert FIXTURE_COMMENT in (root / "RESEARCH.toml").read_text(encoding="utf-8")
    assert _shape_problems(root) == []
    assert pins.verify(root, "raw_copy") == []


def test_replace_refuses_a_name_that_is_not_recorded(tmp_path: pathlib.Path) -> None:
    root = _copy(tmp_path)
    before = _manifest_bytes(root)
    problems = pins.add(root, "ghost", ["data/tape_raw/part-000.csv"], replace=True)
    assert _codes(problems) == ["PIN.UNKNOWN"]
    assert problems[0].is_error
    assert _manifest_bytes(root) == before


def test_add_without_replace_names_the_replace_flag_in_its_hint(
    tmp_path: pathlib.Path,
) -> None:
    root = _copy(tmp_path)
    before = _manifest_bytes(root)
    problems = pins.add(root, "tape_raw", ["data/tape_raw/part-000.csv"])
    assert _codes(problems) == ["PIN.EXISTS"]
    assert "--replace" in problems[0].hint
    assert _manifest_bytes(root) == before


def test_replace_refuses_a_pin_a_published_release_snapshotted(
    tmp_path: pathlib.Path,
) -> None:
    root = _copy(tmp_path)
    before = _manifest_bytes(root)
    problems = pins.add(root, "tape_raw", ["data/tape_raw/part-000.csv"], replace=True)
    assert _codes(problems) == ["PIN.RELEASED"]
    assert problems[0].is_error
    assert "REL1" in problems[0].hint
    assert _manifest_bytes(root) == before


def test_replace_warns_about_citing_runs_and_resets_the_verified_flags(
    tmp_path: pathlib.Path,
) -> None:
    root = _copy(tmp_path)
    _drop_release(root)
    assert _entries(root)["tape_raw"]["verified"] is True

    unchanged = pins.add(root, "tape_raw", ["data/tape_raw"], replace=True)
    assert _codes(unchanged) == ["PIN.REPLACED"], "an unchanged fingerprint leaves runs alone"

    third = "data/tape_raw/part-002.csv"
    (root / third).write_bytes(b"ts,px\n1,100\n")
    changed = pins.add(root, "tape_raw", ["data/tape_raw"], replace=True)
    assert _codes(changed) == [
        "PIN.REPLACED",
        "PIN.RUN_CITED",
        "PIN.RUN_CITED",
        "PIN.RUN_CITED",
    ]
    assert {diagnostic.subject for diagnostic in changed if diagnostic.code == "PIN.RUN_CITED"} == {
        "R_CONF_1",
        "R_EXP_1",
        "R_VER_1",
    }
    entry = _entries(root)["tape_raw"]
    assert entry["verified"] is False
    assert entry["replicated"] is False
    assert pins.verify(root, "tape_raw") == []
    assert _shape_problems(root) == []


def test_replace_keeps_an_invalidated_marker(tmp_path: pathlib.Path) -> None:
    root = _copy(tmp_path)
    _drop_release(root)
    _mark_invalidated(root, "tape_raw")
    diagnostics = pins.add(root, "tape_raw", ["data/tape_raw"], replace=True)
    assert _codes(diagnostics) == ["PIN.REPLACED"]
    assert _entries(root)["tape_raw"]["invalidated"] is True


def test_replace_refuses_a_lineage_cycle_without_writing(tmp_path: pathlib.Path) -> None:
    root = _copy(tmp_path)
    _drop_release(root)
    before = _manifest_bytes(root)
    problems = pins.add(
        root, "tape_raw", ["data/tape_raw"], parents=["tape_1s"], replace=True
    )
    assert _codes(problems) == ["PIN.CYCLE"]
    assert _manifest_bytes(root) == before


def test_cli_pin_add_replace_re_records_and_reports(
    tmp_path: pathlib.Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    root = _copy(tmp_path)
    monkeypatch.chdir(root)
    runner = CliRunner()
    argv = ["pin", "add", "legacy_feed", "--path", "data/legacy_feed/feed-2026-09.csv"]

    refused = runner.invoke(main, argv)
    assert refused.exit_code == 2
    assert "PIN.EXISTS" in _stderr(refused)
    assert "--replace" in _stderr(refused)

    replaced = runner.invoke(main, [*argv, "--replace"])
    assert replaced.exit_code == 0, _stderr(replaced)
    assert "PIN.REPLACED" in replaced.output
    assert "replaced" in replaced.output
    entry = _entries(root)["legacy_feed"]
    assert entry["verified"] is False
    assert entry["complete"] is True
    assert entry["gaps"] == []
    assert FIXTURE_COMMENT in (root / "RESEARCH.toml").read_text(encoding="utf-8")
    assert _shape_problems(root) == []

    unknown = runner.invoke(
        main, ["pin", "add", "ghost", "--path", "data/legacy_feed/feed-2026-09.csv", "--replace"]
    )
    assert unknown.exit_code == 2
    assert "PIN.UNKNOWN" in _stderr(unknown)



def test_remote_without_a_revision_hint_names_the_revision_flag(
    tmp_path: pathlib.Path, monkeypatch: pytest.MonkeyPatch, no_network
) -> None:
    """A recorded hf: remote with no revision to read says how to name one."""
    root = _copy(tmp_path)
    monkeypatch.setattr("julian.gitops.head_rev", lambda base: "")
    before = _manifest_bytes(root)

    diagnostics = pins.verify(root, "tape_raw", lister=lambda remote, rev: [], remote=True)

    assert _codes(diagnostics) == ["PIN.REMOTE_UNVERIFIABLE"]
    assert "--revision" in diagnostics[0].hint
    assert _manifest_bytes(root) == before


def test_explicit_revision_reads_a_recorded_remote_there_not_at_study_head(
    tmp_path: pathlib.Path, monkeypatch: pytest.MonkeyPatch, no_network
) -> None:
    """A recorded remote outside the study reads at the revision given, not HEAD."""
    root = _copy(tmp_path)
    document, problems = manifest.load(root / "RESEARCH.toml")
    assert problems == [] and document is not None
    for entry in document["data"]:
        if entry["name"] == "tape_raw":
            entry["replicated"] = False
            entry["verified"] = False
    manifest.dump(document, root / "RESEARCH.toml")
    monkeypatch.setattr("julian.gitops.head_rev", lambda base: "abcdef1")
    calls: list[tuple[str, str]] = []

    def lister(remote: str, revision: str):
        calls.append((remote, revision))
        return _member_listing(root, list(TAPE_RAW_MEMBERS))

    assert pins.verify(root, "tape_raw", lister=lister, revision="3f9c1ab") == []
    assert calls == [("hf:owner/res-001-tape-queue/data/tape_raw/", "3f9c1ab")]
    assert _entries(root)["tape_raw"]["verified"] is True


def test_explicit_revision_overrides_the_dataset_revision(
    tmp_path: pathlib.Path, no_network
) -> None:
    """A pin on a declared dataset reads at --revision when the caller names one."""
    root, _, members = _dataset_repo(tmp_path)
    calls: list[tuple[str, str]] = []

    def lister(remote: str, revision: str):
        calls.append((remote, revision))
        return _member_listing(root, members)

    assert pins.verify(root, "raw_pin", lister=lister, revision="9abcdef") == []
    assert calls == [("hf:owner/data-repo/data/raw", "9abcdef")]


def test_cli_pin_verify_remote_reads_at_the_revision_flag(
    tmp_path: pathlib.Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """`pin verify --remote --revision <sha>` reads the remote at that revision."""
    root, _, members = _dataset_repo(tmp_path)
    listing = _member_listing(root, members)
    seen: list[str] = []

    def lister(remote: str, revision: str):
        seen.append(revision)
        return listing

    monkeypatch.setattr(pins, "_urllib_lister", lister)
    monkeypatch.setenv("JULIAN_DATA_HOME", str(tmp_path / "datahome"))
    monkeypatch.chdir(root)

    result = CliRunner().invoke(
        main,
        [
            "pin",
            "verify",
            "raw_pin",
            "--remote",
            "--revision",
            "9abcdef",
            "--data-root",
            str(root),
        ],
    )

    assert result.exit_code == 0, _stderr(result)
    assert seen == ["9abcdef"]
    assert _entries(root)["raw_pin"]["verified"] is True


def test_cli_pin_verify_refuses_revision_without_remote(
    tmp_path: pathlib.Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    root, _, _ = _dataset_repo(tmp_path)
    monkeypatch.setenv("JULIAN_DATA_HOME", str(tmp_path / "datahome"))
    monkeypatch.chdir(root)

    result = CliRunner().invoke(
        main, ["pin", "verify", "raw_pin", "--revision", "9abcdef", "--data-root", str(root)]
    )

    assert result.exit_code == 2
    assert "--remote" in _stderr(result)


# --- verify --remote: retry on transient failures ---------------------------


def test_a_transient_remote_failure_is_retried_until_the_read_matches(
    tmp_path: pathlib.Path, no_network
) -> None:
    """A timed-out read is retried with backoff; the later match writes the flags."""
    root, _, members = _dataset_repo(tmp_path, collection=False)
    payload = (root / members[0]).read_bytes()
    calls: list[str] = []
    waits: list[float] = []

    def flaky(url: str) -> bytes:
        calls.append(url)
        if len(calls) < 3:
            raise TimeoutError("The read operation timed out")
        return payload

    assert pins.verify(root, "raw_pin", fetcher=flaky, sleep=waits.append) == []
    assert len(calls) == 3
    assert waits == [pins.REMOTE_BACKOFF, pins.REMOTE_BACKOFF * 2]
    entry = _entries(root)["raw_pin"]
    assert entry["replicated"] is True
    assert entry["verified"] is True


def test_a_transient_failure_that_persists_reports_unverifiable_after_the_attempts(
    tmp_path: pathlib.Path, no_network
) -> None:
    root, _, _ = _dataset_repo(tmp_path, collection=False)
    before = _manifest_bytes(root)
    calls: list[str] = []

    def unreachable(url: str) -> bytes:
        calls.append(url)
        raise OSError(65, "No route to host")

    diagnostics = pins.verify(root, "raw_pin", fetcher=unreachable, sleep=lambda _: None)

    assert _codes(diagnostics) == ["PIN.REMOTE_UNVERIFIABLE"]
    assert len(calls) == pins.REMOTE_RETRIES + 1
    assert f"after {pins.REMOTE_RETRIES + 1} attempts" in diagnostics[0].hint
    assert "No route to host" in diagnostics[0].hint
    assert _manifest_bytes(root) == before


def test_zero_retries_reads_once_and_reports_the_failure(
    tmp_path: pathlib.Path, no_network
) -> None:
    root, _, _ = _dataset_repo(tmp_path, collection=False)
    calls: list[str] = []
    waits: list[float] = []

    def unreachable(url: str) -> bytes:
        calls.append(url)
        raise TimeoutError("The read operation timed out")

    diagnostics = pins.verify(
        root, "raw_pin", fetcher=unreachable, retries=0, sleep=waits.append
    )

    assert _codes(diagnostics) == ["PIN.REMOTE_UNVERIFIABLE"]
    assert len(calls) == 1
    assert waits == []
    assert "attempts" not in diagnostics[0].hint


def test_a_transient_listing_failure_is_retried_and_the_collection_matches(
    tmp_path: pathlib.Path, no_network
) -> None:
    root, _, members = _dataset_repo(tmp_path)
    listing = _member_listing(root, members)
    calls: list[str] = []
    waits: list[float] = []

    def flaky(remote: str, revision: str):
        calls.append(revision)
        if len(calls) == 1:
            raise OSError(65, "No route to host")
        return listing

    assert pins.verify(root, "raw_pin", lister=flaky, sleep=waits.append) == []
    assert len(calls) == 2
    assert waits == [pins.REMOTE_BACKOFF]
    assert _entries(root)["raw_pin"]["verified"] is True


def test_a_definitive_seam_failure_is_read_once_and_never_sleeps(
    tmp_path: pathlib.Path, no_network
) -> None:
    root, _, _ = _dataset_repo(tmp_path, collection=False)
    calls: list[str] = []
    waits: list[float] = []

    def refused(url: str) -> bytes:
        calls.append(url)
        raise pins.RemoteReadError("PIN.REMOTE_AUTH", "the token was refused (HTTP 401)")

    diagnostics = pins.verify(root, "raw_pin", fetcher=refused, sleep=waits.append)

    assert _codes(diagnostics) == ["PIN.REMOTE_AUTH"]
    assert len(calls) == 1
    assert waits == []


@pytest.mark.parametrize("code", [400, 401, 403, 404, 410])
def test_a_definitive_http_status_is_not_marked_retryable(code: int) -> None:
    url = "https://huggingface.co/datasets/o/r/resolve/main/a.csv"
    failure = pins._http_failure(code, url, token="hf_secret")
    assert failure.transient is False


@pytest.mark.parametrize("code", [408, 429, 500, 502, 503, 504])
def test_a_transient_http_status_is_marked_retryable(code: int) -> None:
    url = "https://huggingface.co/datasets/o/r/resolve/main/a.csv"
    failure = pins._http_failure(code, url, token="hf_secret")
    assert failure.code == "PIN.REMOTE_UNVERIFIABLE"
    assert failure.transient is True


def test_the_http_entry_point_marks_a_transport_failure_retryable(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import urllib.error
    import urllib.request

    def boom(self, request, data=None, timeout=None):
        raise urllib.error.URLError(TimeoutError("The read operation timed out"))

    monkeypatch.setattr(urllib.request.OpenerDirector, "open", boom)
    with pytest.raises(pins.RemoteReadError) as raised:
        pins._http_open(
            "https://huggingface.co/datasets/o/r/resolve/main/a.csv", "", 1.0
        )
    assert raised.value.code == "PIN.REMOTE_UNVERIFIABLE"
    assert raised.value.transient is True


def test_cli_pin_verify_remote_retries_a_transient_failure(
    tmp_path: pathlib.Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The CLI default retries a transient read and records the match."""
    root, _, members = _dataset_repo(tmp_path)
    listing = _member_listing(root, members)
    calls: list[str] = []
    waits: list[float] = []

    def flaky(remote: str, revision: str):
        calls.append(revision)
        if len(calls) < 3:
            raise TimeoutError("The read operation timed out")
        return listing

    monkeypatch.setattr(pins, "_urllib_lister", flaky)
    monkeypatch.setattr(pins, "_sleep_seconds", waits.append)
    monkeypatch.setenv("JULIAN_DATA_HOME", str(tmp_path / "datahome"))
    monkeypatch.chdir(root)

    result = CliRunner().invoke(
        main, ["pin", "verify", "raw_pin", "--remote", "--data-root", str(root)]
    )

    assert result.exit_code == 0, _stderr(result)
    assert len(calls) == 3
    assert waits == [pins.REMOTE_BACKOFF, pins.REMOTE_BACKOFF * 2]
    assert _entries(root)["raw_pin"]["verified"] is True


def test_cli_pin_verify_retries_n_bounds_the_attempts(
    tmp_path: pathlib.Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    root, _, members = _dataset_repo(tmp_path)
    listing = _member_listing(root, members)
    calls: list[str] = []
    waits: list[float] = []

    def flaky(remote: str, revision: str):
        calls.append(revision)
        if len(calls) == 1:
            raise TimeoutError("The read operation timed out")
        return listing

    monkeypatch.setattr(pins, "_urllib_lister", flaky)
    monkeypatch.setattr(pins, "_sleep_seconds", waits.append)
    monkeypatch.setenv("JULIAN_DATA_HOME", str(tmp_path / "datahome"))
    monkeypatch.chdir(root)

    result = CliRunner().invoke(
        main,
        [
            "pin",
            "verify",
            "raw_pin",
            "--remote",
            "--retries",
            "1",
            "--data-root",
            str(root),
        ],
    )

    assert result.exit_code == 0, _stderr(result)
    assert len(calls) == 2
    assert waits == [pins.REMOTE_BACKOFF]
    assert _entries(root)["raw_pin"]["verified"] is True


def test_cli_pin_verify_retries_zero_fails_on_the_first_transient_error(
    tmp_path: pathlib.Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    root, _, _ = _dataset_repo(tmp_path)
    calls: list[str] = []
    waits: list[float] = []

    def unreachable(remote: str, revision: str):
        calls.append(revision)
        raise OSError(65, "No route to host")

    monkeypatch.setattr(pins, "_urllib_lister", unreachable)
    monkeypatch.setattr(pins, "_sleep_seconds", waits.append)
    monkeypatch.setenv("JULIAN_DATA_HOME", str(tmp_path / "datahome"))
    monkeypatch.chdir(root)

    result = CliRunner().invoke(
        main,
        [
            "pin",
            "verify",
            "raw_pin",
            "--remote",
            "--retries",
            "0",
            "--data-root",
            str(root),
        ],
    )

    assert result.exit_code == 2
    assert "PIN.REMOTE_UNVERIFIABLE" in _stderr(result)
    assert len(calls) == 1
    assert waits == []
    assert _entries(root)["raw_pin"]["verified"] is False


def test_cli_pin_verify_refuses_retries_without_remote(
    tmp_path: pathlib.Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    root, _, _ = _dataset_repo(tmp_path)
    monkeypatch.setenv("JULIAN_DATA_HOME", str(tmp_path / "datahome"))
    monkeypatch.chdir(root)

    result = CliRunner().invoke(
        main, ["pin", "verify", "raw_pin", "--retries", "2", "--data-root", str(root)]
    )

    assert result.exit_code == 2
    assert "--retries needs --remote" in _stderr(result)


def test_cli_pin_verify_refuses_a_negative_retry_count(
    tmp_path: pathlib.Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    root, _, _ = _dataset_repo(tmp_path)
    monkeypatch.setenv("JULIAN_DATA_HOME", str(tmp_path / "datahome"))
    monkeypatch.chdir(root)

    result = CliRunner().invoke(
        main,
        [
            "pin",
            "verify",
            "raw_pin",
            "--remote",
            "--retries=-1",
            "--data-root",
            str(root),
        ],
    )

    assert result.exit_code == 2
    assert "--retries" in _stderr(result)
