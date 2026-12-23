"""Recording a pin's gaps and incomplete status: ``pin add --gaps|--incomplete``, ``pin gaps --record``.

The conformance fixture (``tests/fixtures/conformance_repo``) is copied into
``tmp_path`` and changed under test. Every refusal compares the manifest's bytes
before and after, because a refused write must leave the file untouched.
"""

from __future__ import annotations

import json
import pathlib
import shutil
import tomllib

import pytest
from click.testing import CliRunner

from julian import manifest, pins
from julian.cli import main

FIXTURE = pathlib.Path(__file__).parent / "fixtures" / "conformance_repo"

#: A line of prose under a ``[[data]]`` entry in the fixture: a rewrite that
#: rebuilds the document from a dict would drop it.
FIXTURE_COMMENT = "# Partial and unverified on purpose: probe P2 refuted it, so no run consumes it."

#: One gap record as a source day manifest carries it, and the line it renders to.
GAP_RECORD = {
    "channel": "l2Book",
    "kind": "feed_disconnect",
    "open_ended": False,
    "start_ns": 1791457765142324520,
    "end_ns": 1791457765613306305,
}
GAP_LINE = "2026-10-08T11:09:25.142324520Z/2026-10-08T11:09:25.613306305Z l2Book feed_disconnect"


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


def _codes(diagnostics) -> list[str]:
    return [diagnostic.code for diagnostic in diagnostics]


def _stderr(result) -> str:
    """Click 8.2+ keeps stderr apart; older releases mix it into ``output``."""
    return result.stderr if result.stderr is not None else result.output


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


def _gaps_file(tmp_path: pathlib.Path, payload, name: str = "gaps.json") -> pathlib.Path:
    target = tmp_path / name
    target.write_text(json.dumps(payload), encoding="utf-8")
    return target


# --- pin add: --incomplete and --gaps --------------------------------------


def test_pin_add_incomplete_records_complete_false_with_no_gaps(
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
            "--incomplete",
        ],
    )
    assert result.exit_code == 0, _stderr(result)

    entry = _entries(root)["bars_1m"]
    assert entry["complete"] is False
    assert entry["gaps"] == []
    assert _shape_problems(root) == []


def test_pin_add_gaps_file_renders_each_record_and_marks_the_pin_partial(
    tmp_path: pathlib.Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    root = _copy(tmp_path)
    monkeypatch.chdir(root)
    open_ended = {
        "channel": "trades",
        "kind": "feed_disconnect",
        "open_ended": True,
        "start_ns": 1791467984461570403,
        "end_ns": 1791467984814098594,
    }
    gaps_file = _gaps_file(tmp_path, [GAP_RECORD, open_ended])

    result = CliRunner().invoke(
        main,
        [
            "pin",
            "add",
            "bars_1m",
            "--path",
            "data/tape_1s/bars-1s.csv",
            "--gaps",
            str(gaps_file),
        ],
    )
    assert result.exit_code == 0, _stderr(result)

    entry = _entries(root)["bars_1m"]
    assert entry["complete"] is False
    assert entry["gaps"] == [
        GAP_LINE,
        "2026-10-08T13:59:44.461570403Z/2026-10-08T13:59:44.814098594Z trades"
        " feed_disconnect open-ended",
    ]
    assert _shape_problems(root) == []


def test_pin_add_gaps_file_accepts_gap_strings_and_an_empty_list_stays_complete(
    tmp_path: pathlib.Path,
) -> None:
    root = _copy(tmp_path)
    named = _gaps_file(tmp_path, ["2026-09-14T00:00Z/2026-09-14T06:00Z vendor outage"])

    assert pins.add(root, "bars_1m", ["data/tape_1s/bars-1s.csv"], gaps_file=named) == []
    entry = _entries(root)["bars_1m"]
    assert entry["gaps"] == ["2026-09-14T00:00Z/2026-09-14T06:00Z vendor outage"]
    assert entry["complete"] is False

    empty = _gaps_file(tmp_path, [], "empty.json")
    assert pins.add(root, "bars_1m_b", ["data/tape_1s/bars-1s.csv"], gaps_file=empty) == []
    assert _entries(root)["bars_1m_b"]["complete"] is True


@pytest.mark.parametrize(
    "payload",
    [
        {"gaps": []},
        [{"start_ns": 1, "end_ns": 2}],
        [{"start_ns": 2, "end_ns": 1, "channel": "l2Book"}],
        [{"start_ns": "1", "end_ns": 2, "channel": "l2Book"}],
        [{"start_ns": 1, "end_ns": 2, "channel": ""}],
        [{"start_ns": 1, "end_ns": 2, "channel": "l2Book", "kind": 7}],
        [7],
    ],
)
def test_pin_add_gaps_file_refuses_a_malformed_record_and_writes_nothing(
    tmp_path: pathlib.Path, payload
) -> None:
    root = _copy(tmp_path)
    before = _manifest_bytes(root)
    gaps_file = _gaps_file(tmp_path, payload)

    problems = pins.add(root, "bars_1m", ["data/tape_1s/bars-1s.csv"], gaps_file=gaps_file)

    assert _codes(problems) == ["PIN.GAPS_FILE"]
    assert problems[0].is_error
    assert problems[0].subject == str(gaps_file)
    assert _manifest_bytes(root) == before


def test_pin_add_gaps_file_refuses_a_file_that_is_not_there(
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
            "bars_1m",
            "--path",
            "data/tape_1s/bars-1s.csv",
            "--gaps",
            str(tmp_path / "absent.json"),
        ],
    )

    assert result.exit_code == 2
    assert "PIN.GAPS_FILE" in _stderr(result)
    assert _manifest_bytes(root) == before


def test_pin_add_replace_records_the_gaps_file_against_the_current_bytes(
    tmp_path: pathlib.Path,
) -> None:
    root = _copy(tmp_path)
    _drop_release(root)
    gaps_file = _gaps_file(tmp_path, [GAP_RECORD])

    diagnostics = pins.add(
        root,
        "tape_raw",
        ["data/tape_raw"],
        gaps_file=gaps_file,
        replace=True,
    )

    assert _codes(diagnostics) == ["PIN.REPLACED"]
    entry = _entries(root)["tape_raw"]
    assert entry["complete"] is False
    assert entry["gaps"] == [GAP_LINE]
    assert entry["verified"] is False
    assert _shape_problems(root) == []


# --- pin gaps --record ------------------------------------------------------


def test_record_gaps_marks_the_pin_partial_and_keeps_the_fingerprint(
    tmp_path: pathlib.Path,
) -> None:
    root = _copy(tmp_path)
    _drop_release(root)
    before = _entries(root)["tape_raw"]
    gaps_file = _gaps_file(tmp_path, [GAP_RECORD])

    diagnostics = pins.record_gaps(root, "tape_raw", gaps_file)

    assert _codes(diagnostics) == ["PIN.GAPS_RECORDED"]
    assert not any(diagnostic.is_error for diagnostic in diagnostics)
    entry = _entries(root)["tape_raw"]
    assert entry["complete"] is False
    assert entry["gaps"] == [GAP_LINE]
    assert entry["sha256"] == before["sha256"]
    assert entry["bytes"] == before["bytes"]
    assert entry["verified"] is True
    assert entry["replicated"] is True
    assert _shape_problems(root) == []
    assert FIXTURE_COMMENT in (root / "RESEARCH.toml").read_text(encoding="utf-8")


def test_record_gaps_replaces_the_declared_list_and_an_empty_file_clears_it(
    tmp_path: pathlib.Path,
) -> None:
    root = _copy(tmp_path)
    gaps_file = _gaps_file(tmp_path, [GAP_RECORD])

    assert _codes(pins.record_gaps(root, "legacy_feed", gaps_file)) == ["PIN.GAPS_RECORDED"]
    assert _entries(root)["legacy_feed"]["gaps"] == [GAP_LINE]

    empty = _gaps_file(tmp_path, [], "empty.json")
    assert _codes(pins.record_gaps(root, "legacy_feed", empty)) == ["PIN.GAPS_RECORDED"]
    entry = _entries(root)["legacy_feed"]
    assert entry["gaps"] == []
    assert entry["complete"] is True


def test_record_gaps_refuses_an_unrecorded_name_and_writes_nothing(
    tmp_path: pathlib.Path,
) -> None:
    root = _copy(tmp_path)
    before = _manifest_bytes(root)

    problems = pins.record_gaps(root, "ghost", _gaps_file(tmp_path, [GAP_RECORD]))

    assert _codes(problems) == ["PIN.UNKNOWN"]
    assert _manifest_bytes(root) == before


def test_record_gaps_refuses_a_pin_a_published_release_snapshotted(
    tmp_path: pathlib.Path,
) -> None:
    root = _copy(tmp_path)
    before = _manifest_bytes(root)

    problems = pins.record_gaps(root, "tape_raw", _gaps_file(tmp_path, [GAP_RECORD]))

    assert _codes(problems) == ["PIN.RELEASED"]
    assert "REL1" in problems[0].hint
    assert _manifest_bytes(root) == before


def test_record_gaps_refuses_a_malformed_file_and_writes_nothing(
    tmp_path: pathlib.Path,
) -> None:
    root = _copy(tmp_path)
    _drop_release(root)
    before = _manifest_bytes(root)
    gaps_file = _gaps_file(tmp_path, [{"start_ns": 1, "end_ns": 2, "channel": "l2Book", "kind": 7}])

    problems = pins.record_gaps(root, "tape_raw", gaps_file)

    assert _codes(problems) == ["PIN.GAPS_FILE"]
    assert _manifest_bytes(root) == before


def test_cli_pin_gaps_record_records_then_lists(
    tmp_path: pathlib.Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    root = _copy(tmp_path)
    monkeypatch.chdir(root)
    _drop_release(root)
    gaps_file = _gaps_file(tmp_path, [GAP_RECORD])

    result = CliRunner().invoke(
        main, ["pin", "gaps", "tape_raw", "--record", str(gaps_file)]
    )

    assert result.exit_code == 0, _stderr(result)
    assert "PIN.GAPS_RECORDED" in result.output
    assert "PIN.INCOMPLETE" in result.output
    assert GAP_LINE in result.output
    assert _entries(root)["tape_raw"]["complete"] is False
    assert _shape_problems(root) == []


def test_cli_pin_gaps_record_refuses_an_unrecorded_name(
    tmp_path: pathlib.Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    root = _copy(tmp_path)
    monkeypatch.chdir(root)
    gaps_file = _gaps_file(tmp_path, [GAP_RECORD])

    result = CliRunner().invoke(
        main, ["pin", "gaps", "ghost", "--record", str(gaps_file)]
    )

    assert result.exit_code == 2
    assert "PIN.UNKNOWN" in _stderr(result)
