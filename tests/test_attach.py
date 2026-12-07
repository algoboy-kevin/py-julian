"""``julian attach``: metadata into the manifest and into the dataset card.

Offline and hermetic: every test copies ``tests/fixtures/conformance_repo`` to
``tmp_path``, changes the one thing under test and drives the CLI through
:class:`click.testing.CliRunner`. Nothing touches the network, git or the real
fixture, and the exit codes are the PRD §9 contract (0 / 2).
"""

from __future__ import annotations

import os
import shutil
import tomllib
from pathlib import Path

import pytest
from click.testing import CliRunner

from julian.cli import main

FIXTURE = Path(__file__).resolve().parent / "fixtures" / "conformance_repo"

#: The PRD §9 example, plus one repeat of each value and a second venue/asset.
ATTACH_ARGS = (
    "--venue",
    "hyperliquid",
    "--venue",
    "kraken",
    "--asset",
    "crypto-perp",
    "--asset",
    "equities",
    "--asset",
    "crypto-perp",
    "--method",
    "market-microstructure",
    "--method",
    "market-making",
    "--code-host",
    "github:owner/res-001-tape-queue",
    "--data-host",
    "hf:owner/res-001-tape-queue",
)


def _copy(tmp_path: Path, *, mode: str | None = None, readme: str | None = None) -> Path:
    """A throw-away copy of the fixture, with ``mode`` and ``readme`` replaced."""
    root = tmp_path / "repo"
    shutil.copytree(FIXTURE, root)
    if mode is not None:
        path = root / "RESEARCH.toml"
        text = path.read_text(encoding="utf-8")
        assert 'mode = "both"' in text, "the fixture host mode moved"
        path.write_text(
            text.replace('mode = "both"', f'mode = "{mode}"', 1),
            encoding="utf-8",
            newline="\n",
        )
    if readme is not None:
        (root / "README.md").write_text(readme, encoding="utf-8", newline="\n")
    return root


def _run(root: Path, *argv: str):
    """Run the CLI with ``root`` as the working directory."""
    previous = os.getcwd()
    os.chdir(root)
    try:
        return CliRunner().invoke(main, list(argv))
    finally:
        os.chdir(previous)


def _tags(root: Path) -> dict[str, list[str]]:
    doc = tomllib.loads((root / "RESEARCH.toml").read_text(encoding="utf-8"))
    return {key: list(values) for key, values in doc["tags"].items()}


def _split_card(text: str) -> tuple[str, str]:
    """Split a dataset card into (front matter, body after the closing ``---``)."""
    assert text.startswith("---\n"), text[:40]
    end = text.index("\n---\n", 4)
    return text[4:end], text[end + 5 :]


def _card(slug: str, title: str) -> str:
    """The dataset card ``julian init --host hf`` writes, before any attach."""
    return (
        "---\n"
        f'pretty_name: "{title}"\n'
        "tags:\n"
        "  - research\n"
        "  - julian\n"
        f"  - {slug}\n"
        "---\n"
        "\n"
        "## Abstract\n\n"
        "A body that must survive the attach.\n"
    )


def test_attach_writes_five_sorted_deduplicated_keys_and_keeps_comments(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    root = _copy(tmp_path)
    monkeypatch.chdir(root)
    before = (root / "RESEARCH.toml").read_text(encoding="utf-8")

    result = _run(root, "attach", *ATTACH_ARGS)

    assert result.exit_code == 0, result.output
    tags = _tags(root)
    assert tags["venue"] == ["hyperliquid", "kraken"]
    assert tags["asset"] == ["crypto-perp", "equities"]
    assert tags["method"] == ["market-making", "market-microstructure"]
    assert tags["code"] == ["github:owner/res-001-tape-queue"]
    assert tags["data"] == ["hf:owner/res-001-tape-queue"]

    after = (root / "RESEARCH.toml").read_text(encoding="utf-8")
    assert after != before
    # Comments and the rest of the manifest survive the write.
    assert "# Partial and unverified on purpose" in after
    assert 'remote     = "hf:owner/res-001-tape-queue/data/tape_raw/"' in after
    assert tomllib.loads(after)["id"] == "RES-001"


def test_attach_leaves_keys_that_were_not_given_alone(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    root = _copy(tmp_path)
    monkeypatch.chdir(root)
    before = _tags(root)

    result = _run(root, "attach", "--code-host", "github:owner/res-001-tape-queue")

    assert result.exit_code == 0, result.output
    tags = _tags(root)
    assert tags["code"] == ["github:owner/res-001-tape-queue"]
    assert tags["venue"] == before["venue"]
    assert tags["asset"] == before["asset"]
    assert tags["method"] == before["method"]


def test_a_second_identical_attach_leaves_the_manifest_byte_identical(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    root = _copy(tmp_path)
    monkeypatch.chdir(root)
    assert _run(root, "attach", *ATTACH_ARGS).exit_code == 0
    path = root / "RESEARCH.toml"
    before = path.read_bytes()
    before_stat = path.stat()

    result = _run(root, "attach", *ATTACH_ARGS)

    assert result.exit_code == 0, result.output
    assert path.read_bytes() == before
    # A rewrite would produce the same bytes but a new inode: the skip, not
    # only the content, is what makes the second run a no-op.
    assert path.stat().st_ino == before_stat.st_ino
    assert "no new metadata" in result.output


def test_attach_writes_the_tags_into_the_hf_dataset_card(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    root = _copy(tmp_path, mode="hf")
    manifest = tomllib.loads((root / "RESEARCH.toml").read_text(encoding="utf-8"))
    (root / "README.md").write_text(_card(manifest["slug"], manifest["title"]), encoding="utf-8", newline="\n")
    monkeypatch.chdir(root)

    result = _run(
        root,
        "attach",
        "--venue",
        "kraken",
        "--asset",
        "equities",
        "--method",
        "market-making",
    )

    assert result.exit_code == 0, result.output
    front, body = _split_card((root / "README.md").read_text(encoding="utf-8"))
    for tag in ("research", "julian", manifest["slug"], "kraken", "equities", "market-making"):
        assert f"- {tag}" in front
    assert front.index("- kraken") < front.index("- market-making")
    assert 'pretty_name: "Queue imbalance at the touch' in front
    assert body == "\n## Abstract\n\nA body that must survive the attach.\n"


def test_attach_adds_the_card_to_a_both_repository(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """``both`` follows the same rule: the root README gains the dataset card."""
    root = _copy(tmp_path, mode="both")
    body = (root / "README.md").read_text(encoding="utf-8")
    monkeypatch.chdir(root)

    result = _run(root, "attach", "--venue", "kraken")

    assert result.exit_code == 0, result.output
    readme = (root / "README.md").read_text(encoding="utf-8")
    front, _ = _split_card(readme)
    assert "- kraken" in front
    assert readme.endswith("---\n\n" + body)


def test_attach_leaves_a_github_readme_alone(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    root = _copy(tmp_path, mode="github")
    monkeypatch.chdir(root)
    before = (root / "README.md").read_bytes()

    result = _run(root, "attach", "--venue", "kraken", "--asset", "equities")

    assert result.exit_code == 0, result.output
    assert (root / "README.md").read_bytes() == before


def test_attach_refuses_with_nothing_to_attach(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    root = _copy(tmp_path)
    monkeypatch.chdir(root)
    before = (root / "RESEARCH.toml").read_bytes()

    result = _run(root, "attach")

    assert result.exit_code == 2
    assert "ATTACH.NOTHING_TO_ATTACH" in (result.stderr or result.output)
    assert "--venue" in (result.stderr or result.output)
    assert "--data-host" in (result.stderr or result.output)
    assert (root / "RESEARCH.toml").read_bytes() == before


def test_attach_refuses_an_empty_value(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    root = _copy(tmp_path)
    monkeypatch.chdir(root)

    result = _run(root, "attach", "--venue", "")

    assert result.exit_code == 2
    assert "ATTACH.EMPTY_TAG" in (result.stderr or result.output)
    assert "Traceback" not in (result.output or result.stderr or "")


def test_attach_refuses_a_value_with_whitespace(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    root = _copy(tmp_path)
    monkeypatch.chdir(root)

    result = _run(root, "attach", "--venue", "hyper liquid")

    assert result.exit_code == 2
    assert "ATTACH.INVALID_TAG" in (result.stderr or result.output)
    assert "Traceback" not in (result.output or result.stderr or "")


def test_attach_outside_a_repository_is_refused(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.chdir(tmp_path)

    result = _run(tmp_path, "attach", "--venue", "hyperliquid")

    assert result.exit_code == 2
    assert "not a julian repository" in (result.stderr or result.output)
    assert "Traceback" not in (result.output or result.stderr or "")