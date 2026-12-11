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


# --- refresh: the scaffold follows a re-pointed revision (issue #50) --------

#: A third pin the study learns *after* the scaffold was rendered: its
#: `data/<pin>/` directory does not exist, so a refresh must refuse.
THIRD_PIN = f"""

[[data]]
name = "extra_pin"
collection = false
sha256 = "{"d" * 64}"
bytes = 512
complete = true
gaps = []
fidelity = "one extra file"
formats = {{}}
parents = []
producer = ""
replicated = false
verified = false
path = "data/extra_pin/extra.csv"
dataset = "raw"
"""

#: The files a refresh owns: the card, the LFS declarations, one manifest per pin.
GENERATED = (
    ".gitattributes",
    "README.md",
    "data/marks_1m/MANIFEST.json",
    "data/raw_5d/MANIFEST.json",
)

#: A second declared dataset, so a refresh can be aimed at the wrong repository.
SECOND_DATASET = f"""

[[dataset]]
id = "derived"
repo = "hf:gamagambogam/res-tape-queue-derived"
role = "derived"
revision = "main"
visibility = "public"

[[data]]
name = "derived_1d"
collection = false
sha256 = "{"e" * 64}"
bytes = 2048
complete = true
gaps = []
fidelity = "one day of marks"
formats = {{}}
parents = ["marks_1m"]
producer = "run:R_EXP_1"
replicated = false
verified = false
path = "data/derived_1d/marks.parquet"
dataset = "derived"
"""


def _repoint(study: Path, revision: str, old: str = "3f9c1ab") -> None:
    """Change the dataset's recorded revision, as a study does after an upload."""
    path = study / "RESEARCH.toml"
    text = path.read_text(encoding="utf-8")
    assert text.count(f'revision = "{old}"') == 1
    path.write_text(
        text.replace(f'revision = "{old}"', f'revision = "{revision}"'),
        encoding="utf-8",
        newline="\n",
    )


def _operator_files(out: Path) -> None:
    """The bytes a refresh must never touch: a filled COLUMNS.md and members."""
    columns = out / "COLUMNS.md"
    columns.write_text(
        columns.read_text(encoding="utf-8")
        + "| raw_5d | price | float64 | USD | trade price |\n",
        encoding="utf-8",
        newline="\n",
    )
    (out / "data" / "raw_5d" / "tape.parquet").write_bytes(b"PAR1 operator bytes")
    (out / "data" / "marks_1m" / "marks.jsonl.gz").write_bytes(b"\x1f\x8b operator")


def test_a_refresh_follows_the_re_pointed_revision_and_keeps_operator_bytes(
    tmp_path, monkeypatch, runner: CliRunner
) -> None:
    study, out = _sandbox(tmp_path)
    assert _invoke(runner, monkeypatch, study, out).exit_code == 0
    _operator_files(out)
    before = _snapshot(out)

    _repoint(study, "1460150c")
    result = _invoke(runner, monkeypatch, study, out, "--refresh")
    assert result.exit_code == 0, _stderr(result)
    after = _snapshot(out)

    # The card's prose and every manifest name the revision recorded *now*.
    card = (out / "README.md").read_text(encoding="utf-8")
    assert "at revision `1460150c`" in card
    assert "3f9c1ab" not in card
    for relative in ("data/raw_5d/MANIFEST.json", "data/marks_1m/MANIFEST.json"):
        payload = json.loads((out / relative).read_text(encoding="utf-8"))
        assert payload["revision"] == "1460150c", relative
        assert payload["source_of_truth"] == templates.DATASET_SOURCE_OF_TRUTH

    # Every generated file was rewritten ...
    for relative in GENERATED:
        assert after[relative][2] != before[relative][2], f"{relative} was not rewritten"
    # ... and one that carries no revision in its bytes was still re-rendered.
    assert after[".gitattributes"][0] == before[".gitattributes"][0]
    assert after["README.md"][0] != before["README.md"][0]

    # The operator's bytes are untouched — content, mode and mtime.
    for relative in (
        "COLUMNS.md",
        "data/raw_5d/tape.parquet",
        "data/marks_1m/marks.jsonl.gz",
    ):
        assert after[relative] == before[relative], relative

    # A plain run still refuses the now two-rendered directory.
    plain = _invoke(runner, monkeypatch, study, out)
    assert plain.exit_code == 2
    assert "already exist" in _stderr(plain)
    assert _snapshot(out) == after


def test_a_refresh_writes_exactly_what_a_fresh_init_would(
    tmp_path, monkeypatch, runner: CliRunner
) -> None:
    """The criterion: refresh output == fresh-init output for the same manifest."""
    study, out = _sandbox(tmp_path)
    assert _invoke(runner, monkeypatch, study, out).exit_code == 0

    _repoint(study, "1460150c")
    fresh = tmp_path / "fresh"
    fresh.mkdir()
    assert _invoke(runner, monkeypatch, study, fresh).exit_code == 0
    assert _invoke(runner, monkeypatch, study, out, "--refresh").exit_code == 0

    assert _files(out) == _files(fresh)
    for relative in _files(fresh):
        assert (out / relative).read_bytes() == (fresh / relative).read_bytes(), relative


def test_a_refresh_dry_run_prints_the_generated_files_and_touches_nothing(
    tmp_path, monkeypatch, runner: CliRunner
) -> None:
    study, out = _sandbox(tmp_path)
    assert _invoke(runner, monkeypatch, study, out).exit_code == 0
    _repoint(study, "1460150c")
    before = _snapshot(out)

    result = _invoke(runner, monkeypatch, study, out, "--refresh", "--dry-run")
    assert result.exit_code == 0, _stderr(result)
    for relative in GENERATED:
        assert relative in result.output
    assert "COLUMNS.md" not in result.output
    assert "nothing written" in result.output
    assert _snapshot(out) == before


@pytest.mark.parametrize(
    "shape",
    ["empty", "operator-readme", "operator-manifest"],
)
def test_a_refresh_refuses_a_directory_julian_did_not_render(
    tmp_path, monkeypatch, runner: CliRunner, shape: str
) -> None:
    study, out = _sandbox(tmp_path)
    if shape == "operator-readme":
        (out / "README.md").write_text("my own notes\n", encoding="utf-8")
    elif shape == "operator-manifest":
        pin = out / "data" / "raw_5d"
        pin.mkdir(parents=True)
        (pin / "MANIFEST.json").write_text('{"pin": "raw_5d"}\n', encoding="utf-8")
    before = _snapshot(out)

    result = _invoke(runner, monkeypatch, study, out, "--refresh")
    assert result.exit_code == 2
    assert "not an existing julian scaffold" in _stderr(result)
    assert _snapshot(out) == before


def test_a_refresh_of_another_datasets_scaffold_refuses(
    tmp_path, monkeypatch, runner: CliRunner
) -> None:
    """A dataset repository mirrors one dataset: another one's card is not ours."""
    study, out = _sandbox(tmp_path, SECOND_DATASET)
    assert _invoke(runner, monkeypatch, study, out).exit_code == 0
    before = _snapshot(out)

    monkeypatch.chdir(study)
    result = runner.invoke(
        main, ["data", "init", "--dataset", "derived", "--dir", str(out), "--refresh"]
    )
    assert result.exit_code == 2
    assert "not an existing julian scaffold for dataset 'derived'" in _stderr(result)
    assert _snapshot(out) == before


def test_a_refresh_that_would_need_a_new_pin_directory_refuses(
    tmp_path, monkeypatch, runner: CliRunner
) -> None:
    study, out = _sandbox(tmp_path)
    assert _invoke(runner, monkeypatch, study, out).exit_code == 0
    path = study / "RESEARCH.toml"
    path.write_text(
        path.read_text(encoding="utf-8").rstrip("\n") + THIRD_PIN + "\n",
        encoding="utf-8",
        newline="\n",
    )
    before = _snapshot(out)

    result = _invoke(runner, monkeypatch, study, out, "--refresh")
    assert result.exit_code == 2
    assert "data/extra_pin" in _stderr(result)
    assert "creates no pin directory" in _stderr(result)
    assert _snapshot(out) == before
    assert not (out / "data" / "extra_pin").exists()


def test_a_scaffold_rendered_before_the_card_marker_still_refreshes(
    tmp_path, monkeypatch, runner: CliRunner
) -> None:
    """The dogfood repository predates the marker: a MANIFEST.json recognises it."""
    study, out = _sandbox(tmp_path)
    assert _invoke(runner, monkeypatch, study, out).exit_code == 0
    card = out / "README.md"
    card.write_text(
        "".join(
            line
            for line in card.read_text(encoding="utf-8").splitlines(keepends=True)
            if templates.DATASET_CARD_MARKER not in line
        ),
        encoding="utf-8",
        newline="\n",
    )
    assert templates.DATASET_CARD_MARKER not in card.read_text(encoding="utf-8")

    _repoint(study, "1460150c")
    result = _invoke(runner, monkeypatch, study, out, "--refresh")
    assert result.exit_code == 0, _stderr(result)
    card_text = card.read_text(encoding="utf-8")
    assert templates.DATASET_CARD_MARKER in card_text
    assert "at revision `1460150c`" in card_text


def test_a_refresh_opens_no_socket(tmp_path, monkeypatch, runner: CliRunner) -> None:
    """S20 is text only on the refresh path too: nothing may connect anywhere."""

    def boom(*args, **kwargs):
        raise AssertionError("a socket was opened: S20 writes files, nothing else")

    study, out = _sandbox(tmp_path)
    assert _invoke(runner, monkeypatch, study, out).exit_code == 0
    _repoint(study, "1460150c")

    monkeypatch.setattr(socket.socket, "connect", boom)
    monkeypatch.setattr(socket.socket, "connect_ex", boom)
    monkeypatch.setattr(socket, "create_connection", boom)
    result = _invoke(runner, monkeypatch, study, out, "--refresh")
    assert result.exit_code == 0, _stderr(result)
    assert "1460150c" in (out / "README.md").read_text(encoding="utf-8")


# --- the write set a refresh may touch -------------------------------------


def test_a_refresh_writes_only_the_generated_files() -> None:
    allowed = {
        "README.md": "card",
        ".gitattributes": "patterns",
        "data/raw_5d/MANIFEST.json": "manifest",
    }
    assert templates.refresh_files(allowed) == allowed

    # COLUMNS.md is in the render but is the operator's: skipped, never rewritten.
    skipped = templates.refresh_files({**allowed, "COLUMNS.md": "operator's"})
    assert "COLUMNS.md" not in skipped
    assert skipped == allowed

    # Anything else the renderer might grow is a refusal, not an overwrite.
    for path in ("data/raw_5d/tape.parquet", "NOTES.md"):
        with pytest.raises(templates.ScaffoldError):
            templates.refresh_files({"README.md": "card", path: "operator bytes"})


def test_only_a_one_segment_pin_manifest_is_refreshable() -> None:
    assert templates.is_pin_manifest("data/raw_5d/MANIFEST.json")
    assert not templates.is_pin_manifest("data/a/b/MANIFEST.json")
    assert not templates.is_pin_manifest("data/raw_5d/tape.parquet")
    assert not templates.is_pin_manifest("MANIFEST.json")


