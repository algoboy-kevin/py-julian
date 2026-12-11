"""``data init`` (S20): the dataset repository scaffold, proved byte for byte.

Every test copies the conformance fixture, declares one ``[[dataset]]`` with
two pins on it, and drives the real CLI:

* the bytes are the criterion: a two-pin scaffold is compared to the goldens
  under ``tests/fixtures/dataset_scaffold/``, so the order of a key and a blank
  line are part of the contract;
* a second run refuses and leaves the directory byte-identical, and one
  occupied target refuses the whole run — a partial write on refusal is the
  defect the criterion names;
* ``--dir`` inside the study exits 2 and the study tree is unchanged, on that
  path and on the success path;
* ``.gitattributes`` carries the LFS line for each member suffix actually
  present, derived from the pins rather than from a list julian guessed at;
* the socket guard proves the scaffold is offline.

The fixture's members are ``.parquet``, ``.jsonl.gz`` and ``.zst`` on purpose:
one suffix repeats, one is compound, and ``.csv`` is absent from the pins so a
pattern for it would be a guess.
"""

from __future__ import annotations

import hashlib
import json
import pathlib
import shutil
import socket
from pathlib import Path

import pytest
from click.testing import CliRunner

from julian import manifest, templates
from julian.cli import main

FIXTURE = pathlib.Path(__file__).parent / "fixtures" / "conformance_repo"
GOLDEN = pathlib.Path(__file__).parent / "fixtures" / "dataset_scaffold"

PARQUET = "a" * 64
WORKING = "b" * 64

#: One declared dataset and two pins on it: a single file, and a collection
#: whose members carry the three suffixes the LFS patterns must derive.
DECLARATION = f"""

[[dataset]]
id = "raw"
repo = "hf:gamagambogam/res-tape-queue-data"
role = "captured"
revision = "3f9c1ab"
visibility = "public"

[[data]]
name = "raw_5d"
collection = false
sha256 = "{PARQUET}"
bytes = 4096
complete = true
gaps = []
fidelity = "0.1 s bbo snapshots over five days"
formats = {{ working = "{WORKING}" }}
parents = []
producer = ""
replicated = true
verified = true
path = "data/raw_5d/tape.parquet"
dataset = "raw"

[[data]]
name = "marks_1m"
collection = true
sha256 = "{"c" * 64}"
bytes = 12288
complete = true
gaps = ["2026-09-14T00:00Z/2026-09-14T06:00Z vendor outage"]
fidelity = "1 minute marks aggregated from raw_5d"
formats = {{}}
parents = ["raw_5d"]
producer = "run:R_EXP_1"
replicated = false
verified = false
paths = [
    "data/marks_1m/marks.jsonl.gz",
    "data/marks_1m/trades.jsonl.gz",
    "data/marks_1m/marks.parquet",
    "data/marks_1m/marks.zst",
]
dataset = "raw"
"""

EMPTY_DATASET = """

[[dataset]]
id = "empty"
repo = "hf:gamagambogam/res-tape-queue-empty"
role = "derived"
revision = ""
visibility = "public"
"""


# --- helpers ---------------------------------------------------------------


@pytest.fixture()
def runner() -> CliRunner:
    return CliRunner()


def _sandbox(tmp_path: Path, extra: str = "") -> tuple[Path, Path]:
    """Copy the fixture, append the declaration, and make an empty target."""
    study = tmp_path / "study"
    shutil.copytree(FIXTURE, study)
    manifest_path = study / "RESEARCH.toml"
    manifest_path.write_text(
        manifest_path.read_text(encoding="utf-8").rstrip("\n") + DECLARATION + extra,
        encoding="utf-8",
        newline="\n",
    )
    out = tmp_path / "dataset-repo"
    out.mkdir()
    return study, out


def _snapshot(root: Path) -> dict[str, tuple[str, int, int]]:
    """``{relative path: (sha256, mode, mtime_ns)}`` for every file under ``root``."""
    snapshot: dict[str, tuple[str, int, int]] = {}
    for path in sorted(root.rglob("*")):
        if not path.is_file():
            continue
        stat = path.stat()
        snapshot[path.relative_to(root).as_posix()] = (
            hashlib.sha256(path.read_bytes()).hexdigest(),
            stat.st_mode,
            stat.st_mtime_ns,
        )
    return snapshot


def _files(root: Path) -> list[str]:
    """Every file under ``root``, relative and sorted."""
    return sorted(
        path.relative_to(root).as_posix() for path in root.rglob("*") if path.is_file()
    )


def _invoke(runner: CliRunner, monkeypatch, study: Path, out: Path, *extra: str):
    """Run ``data init --dataset raw --dir <out>`` from inside the study."""
    monkeypatch.chdir(study)
    return runner.invoke(
        main, ["data", "init", "--dataset", "raw", "--dir", str(out), *extra]
    )


def _stderr(result) -> str:
    return result.stderr if result.stderr is not None else result.output


# --- the goldens -----------------------------------------------------------


def test_the_two_pin_scaffold_is_byte_identical_to_its_goldens(
    tmp_path, monkeypatch, runner: CliRunner
) -> None:
    study, out = _sandbox(tmp_path)
    result = _invoke(runner, monkeypatch, study, out)
    assert result.exit_code == 0, _stderr(result)

    assert _files(out) == _files(GOLDEN)
    for relative in _files(GOLDEN):
        assert (out / relative).read_text(encoding="utf-8") == (
            GOLDEN / relative
        ).read_text(encoding="utf-8"), relative

    assert (out / "data" / "raw_5d" / "MANIFEST.json").is_file()
    assert (out / "data" / "marks_1m" / "MANIFEST.json").is_file()
    assert "git lfs install" in result.output


def test_the_renderer_is_pure_and_deterministic(tmp_path) -> None:
    study, _ = _sandbox(tmp_path)
    document, problems = manifest.load(study / "RESEARCH.toml")
    assert document is not None, problems
    first = templates.dataset_init_files(document, "raw")
    second = templates.dataset_init_files(document, "raw")
    assert first == second
    assert sorted(first) == [
        ".gitattributes",
        "COLUMNS.md",
        "README.md",
        "data/marks_1m/MANIFEST.json",
        "data/raw_5d/MANIFEST.json",
    ]


def test_the_template_names_the_study_as_the_source_of_truth(
    tmp_path, monkeypatch, runner: CliRunner
) -> None:
    study, out = _sandbox(tmp_path)
    before = _snapshot(study)
    assert _invoke(runner, monkeypatch, study, out).exit_code == 0

    # R15.5: the scaffold writes nothing in the study tree.
    assert _snapshot(study) == before

    payload = json.loads((out / "data" / "raw_5d" / "MANIFEST.json").read_text("utf-8"))
    assert next(iter(payload)) == "source_of_truth"
    assert "RESEARCH.toml" in payload["source_of_truth"]
    assert payload == {
        "source_of_truth": templates.DATASET_SOURCE_OF_TRUTH,
        "dataset": "raw",
        "repo": "hf:gamagambogam/res-tape-queue-data",
        "revision": "3f9c1ab",
        "role": "captured",
        "pin": "raw_5d",
        "path": "data/raw_5d/tape.parquet",
        "collection": False,
        "sha256": PARQUET,
        "bytes": 4096,
        "complete": True,
        "gaps": [],
        "fidelity": "0.1 s bbo snapshots over five days",
        "formats": {"working": WORKING},
        "members": ["data/raw_5d/tape.parquet"],
    }

    collection = json.loads(
        (out / "data" / "marks_1m" / "MANIFEST.json").read_text("utf-8")
    )
    assert collection["collection"] is True
    assert collection["members"] == [
        "data/marks_1m/marks.jsonl.gz",
        "data/marks_1m/trades.jsonl.gz",
        "data/marks_1m/marks.parquet",
        "data/marks_1m/marks.zst",
    ]
    assert collection["gaps"] == [
        "2026-09-14T00:00Z/2026-09-14T06:00Z vendor outage"
    ]


# --- refusals --------------------------------------------------------------


def test_a_second_run_refuses_and_leaves_the_directory_byte_identical(
    tmp_path, monkeypatch, runner: CliRunner
) -> None:
    study, out = _sandbox(tmp_path)
    assert _invoke(runner, monkeypatch, study, out).exit_code == 0
    before = _snapshot(out)

    result = _invoke(runner, monkeypatch, study, out)
    assert result.exit_code == 2
    assert "already exist" in _stderr(result)
    assert "nothing was written" in _stderr(result)
    assert _snapshot(out) == before


def test_one_occupied_target_refuses_the_whole_run(
    tmp_path, monkeypatch, runner: CliRunner
) -> None:
    """No partial write: the other four files must not appear either."""
    study, out = _sandbox(tmp_path)
    (out / "README.md").write_text("mine, not yours\n", encoding="utf-8")
    before = _snapshot(out)

    result = _invoke(runner, monkeypatch, study, out)
    assert result.exit_code == 2
    assert "README.md" in _stderr(result)
    assert _snapshot(out) == before
    assert not (out / "data").exists()


def test_a_target_inside_the_study_tree_exits_two_and_changes_nothing(
    tmp_path, monkeypatch, runner: CliRunner
) -> None:
    study, _ = _sandbox(tmp_path)
    inside = study / "scratch"
    inside.mkdir()
    before = _snapshot(study)

    monkeypatch.chdir(study)
    result = runner.invoke(
        main, ["data", "init", "--dataset", "raw", "--dir", str(inside)]
    )
    assert result.exit_code == 2
    assert "inside the study tree" in _stderr(result)
    assert _snapshot(study) == before
    assert list(inside.iterdir()) == []


def test_an_undeclared_dataset_is_refused_naming_the_declared_ids(
    tmp_path, monkeypatch, runner: CliRunner
) -> None:
    study, out = _sandbox(tmp_path)
    monkeypatch.chdir(study)
    result = runner.invoke(
        main, ["data", "init", "--dataset", "nope", "--dir", str(out)]
    )
    assert result.exit_code == 2
    assert "no [[dataset]] entry with id 'nope'" in _stderr(result)
    assert "declared: raw" in _stderr(result)
    assert _files(out) == []


def test_a_dataset_with_no_pins_is_refused(
    tmp_path, monkeypatch, runner: CliRunner
) -> None:
    study, out = _sandbox(tmp_path, EMPTY_DATASET)
    monkeypatch.chdir(study)
    result = runner.invoke(
        main, ["data", "init", "--dataset", "empty", "--dir", str(out)]
    )
    assert result.exit_code == 2
    assert "no [[data]] pins" in _stderr(result)
    assert _files(out) == []


def test_a_directory_that_does_not_exist_is_refused_and_created_nowhere(
    tmp_path, monkeypatch, runner: CliRunner
) -> None:
    study, _ = _sandbox(tmp_path)
    missing = tmp_path / "not-yet"
    monkeypatch.chdir(study)
    result = runner.invoke(
        main, ["data", "init", "--dataset", "raw", "--dir", str(missing)]
    )
    assert result.exit_code == 2
    assert "not an existing directory" in _stderr(result)
    assert not missing.exists()


# --- the attributes file ---------------------------------------------------


def test_gitattributes_carries_the_lfs_line_of_every_member_suffix_present(
    tmp_path, monkeypatch, runner: CliRunner
) -> None:
    study, out = _sandbox(tmp_path)
    assert _invoke(runner, monkeypatch, study, out).exit_code == 0

    lines = (out / ".gitattributes").read_text(encoding="utf-8").splitlines()
    filters = [line for line in lines if line.endswith("filter=lfs diff=lfs merge=lfs -text")]
    assert filters == [
        "*.jsonl.gz filter=lfs diff=lfs merge=lfs -text",
        "*.parquet filter=lfs diff=lfs merge=lfs -text",
        "*.zst filter=lfs diff=lfs merge=lfs -text",
    ]
    # R15.4 in one line: the parquet suffix the pins record has its filter.
    assert '*.parquet filter=lfs diff=lfs merge=lfs -text' in filters
    # A suffix no pin records must not be guessed at.
    assert not any("*.csv" in line for line in lines)


@pytest.mark.parametrize(
    "member, suffix",
    [
        ("data/a.parquet", ".parquet"),
        ("data/b.jsonl.gz", ".jsonl.gz"),
        ("data/c.zst", ".zst"),
        ("data/d.csv", ".csv"),
        ("data/no-extension", ""),
    ],
)
def test_member_suffix_is_derived_from_the_name(member: str, suffix: str) -> None:
    assert templates.member_suffix(member) == suffix


def test_a_pin_name_cannot_escape_the_data_directory() -> None:
    with pytest.raises(templates.ScaffoldError):
        templates.data_directory("../escape")
    assert templates.data_directory("raw_5d") == "data/raw_5d"


# --- dry run and the socket guard ------------------------------------------


def test_dry_run_prints_every_path_and_writes_nothing(
    tmp_path, monkeypatch, runner: CliRunner
) -> None:
    study, out = _sandbox(tmp_path)
    result = _invoke(runner, monkeypatch, study, out, "--dry-run")
    assert result.exit_code == 0, _stderr(result)
    assert _files(out) == []
    for relative in _files(GOLDEN):
        assert relative in result.output
    assert "git lfs install" in result.output
    assert "nothing written" in result.output


def test_the_scaffold_opens_no_socket(
    tmp_path, monkeypatch, runner: CliRunner
) -> None:
    """S20 is text only: nothing in the run may connect anywhere."""

    def boom(*args, **kwargs):
        raise AssertionError("a socket was opened: S20 writes files, nothing else")

    monkeypatch.setattr(socket.socket, "connect", boom)
    monkeypatch.setattr(socket.socket, "connect_ex", boom)
    monkeypatch.setattr(socket, "create_connection", boom)

    study, out = _sandbox(tmp_path)
    result = _invoke(runner, monkeypatch, study, out)
    assert result.exit_code == 0, _stderr(result)
    assert (out / "README.md").is_file()


# --- the dataset card's metadata block --------------------------------------


def test_the_rendered_card_closes_its_metadata_block(
    tmp_path, monkeypatch, runner: CliRunner
) -> None:
    """The Hub reads a card only when the front matter is closed (live: cardData null).

    Goldens cannot catch this: they are rendered by the same function, so a
    missing delimiter is byte-identical in both. The invariant is asserted here
    instead — exactly two ``---`` lines, a non-empty block between them, and a
    blank line before the prose.
    """
    study, out = _sandbox(tmp_path)
    result = _invoke(runner, monkeypatch, study, out)
    assert result.exit_code == 0, _stderr(result)

    lines = (out / "README.md").read_text(encoding="utf-8").splitlines()
    delimiters = [index for index, line in enumerate(lines) if line.strip() == "---"]
    assert len(delimiters) == 2, (
        f"a dataset card needs exactly two '---' lines so the Hub parses its"
        f" metadata; found {len(delimiters)}"
    )
    front = lines[delimiters[0] + 1 : delimiters[1]]
    assert front, "the metadata block is empty"
    assert any(line.startswith("pretty_name:") for line in front)
    assert any(line.startswith("configs:") for line in front)
    assert not any("size_categories" in line for line in front), (
        "no size_categories is emitted: the Hub's enum has no unknown value and a"
        " bogus one invalidates the whole block"
    )
    licence = next(line for line in front if line.startswith("license_name:"))
    slug = licence.split(":", 1)[1].strip().strip('"')
    assert slug and all(char in "abcdefghijklmnopqrstuvwxyz0123456789-." for char in slug), (
        "the Hub rejects a license_name that is not a lowercase slug (a live"
        " upload refused the placeholder sentence)"
    )
    assert lines[delimiters[1] + 1].strip() == "", (
        "the closing delimiter must be followed by a blank line before the prose"
    )
