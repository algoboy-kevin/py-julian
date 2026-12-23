"""Hermetic ``res-v3`` scaffold, the host modes, and ``new`` (PRD §2.1/§7/§8/§9).

Two owner rulings shape what ``init`` may write:

* a research repository is never a david workspace: a target holding ``.david/``
  or ``docs/requirements/`` is refused, and the scaffold writes neither;
* julian writes no ``docs/`` directory at all — every markdown file it scaffolds
  lives under ``notes/`` and ``README.md`` is the only root markdown.
"""

from __future__ import annotations

import re
import shutil
import subprocess
import sys
import tomllib
from pathlib import Path

import pytest
from click.testing import CliRunner

from julian import SCHEMA, TEMPLATE_VERSION, __version__, manifest, templates
from julian.cli import main

GIT = shutil.which("git")

#: Exactly what a scaffold is. Nothing else may appear.
SCAFFOLD_FILES = {
    "RESEARCH.toml",
    "README.md",
    "notes/thesis.md",
    "notes/HANDOVER.md",
    "run.py",
    "Makefile",
    ".gitignore",
}

#: Paths a research scaffold must never create: they belong to a product repo
#: (david workspace), not to a julian thesis.
FORBIDDEN_SCAFFOLD_PATHS = (".david", "docs", "AGENTS.md")

#: The six *exploring* headings of PRD §7, in order (the first is the title).
EXPLORING_HEADINGS = ("Abstract", "Method", "Status", "Owner and dates", "Links")

GIT_IDENTITY = {
    "GIT_AUTHOR_NAME": "Test Author",
    "GIT_AUTHOR_EMAIL": "author@example.test",
    "GIT_COMMITTER_NAME": "Test Author",
    "GIT_COMMITTER_EMAIL": "author@example.test",
}


@pytest.fixture()
def runner() -> CliRunner:
    return CliRunner()


@pytest.fixture(autouse=True)
def isolated_home(tmp_path_factory, monkeypatch: pytest.MonkeyPatch) -> Path:
    """A private ``$HOME``, so no real catalogue decides the minted id."""
    home = tmp_path_factory.mktemp("home")
    monkeypatch.setenv("HOME", str(home))
    return home


def _stderr(result) -> str:
    return result.stderr if result.stderr is not None else result.output


def _init(
    runner: CliRunner,
    target: Path,
    *args: str,
    slug: str = "marbles-towhee",
    git: bool = False,
):
    argv = ["init", slug, "--dir", str(target), *args]
    if not git:
        argv.append("--no-git")
    return runner.invoke(main, argv)


def _files(target: Path) -> set[str]:
    return {
        path.relative_to(target).as_posix()
        for path in target.rglob("*")
        if path.is_file() and ".git" not in path.relative_to(target).parts
    }


def _readme_body(text: str) -> str:
    """README without its HuggingFace dataset card (the only card difference)."""
    if not text.startswith("---\n"):
        return text
    end = text.find("\n---\n", 3)
    assert end != -1, "unterminated front matter"
    return text[end + len("\n---\n") :].lstrip("\n")


def _manifest_without_host(text: str) -> str:
    """The manifest with the ``[host]`` block removed (the only host difference)."""
    lines = text.splitlines(keepends=True)
    kept: list[str] = []
    in_host = False
    for line in lines:
        if line.startswith("[") and not line.startswith("[["):
            in_host = line.strip() == "[host]"
        if not in_host:
            kept.append(line)
    return "".join(kept)


def _headings(text: str) -> list[str]:
    """Every markdown heading in order, without its ``#`` markers."""
    return [match.group(2).strip() for match in re.finditer(r"^(#{1,6})\s+(.+)$", text, re.M)]


def _catalogue(home: Path, body: str) -> Path:
    path = home / ".config" / "julian" / "repos.toml"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(body, encoding="utf-8")
    return path


# --- init ------------------------------------------------------------------


def test_init_writes_the_expected_scaffold(runner: CliRunner, tmp_path: Path) -> None:
    target = tmp_path / "marbles-towhee"
    result = _init(runner, target)
    assert result.exit_code == 0, _stderr(result)
    assert _files(target) == SCAFFOLD_FILES

    doc, diagnostics = manifest.load(target / "RESEARCH.toml")
    assert doc is not None
    assert diagnostics == []
    assert manifest.validate_shape(doc) == []
    assert doc["schema"] == SCHEMA
    assert doc["id"] == "RES-001"
    assert doc["slug"] == "marbles-towhee"
    assert doc["thesis"] == "exploring"
    assert doc["template"] == TEMPLATE_VERSION
    assert doc["tool"] == f"julian {__version__}"
    assert doc["host"]["mode"] == "both"

    # the id, the path and the host are printed: the caller needs all three
    assert "RES-001" in result.stdout
    assert str(target) in result.stdout
    assert "both" in result.stdout


def test_init_writes_no_product_paths(runner: CliRunner, tmp_path: Path) -> None:
    target = tmp_path / "clean"
    result = _init(runner, target, slug="clean")
    assert result.exit_code == 0, _stderr(result)

    written = {path.relative_to(target).as_posix() for path in target.rglob("*")}
    for forbidden in FORBIDDEN_SCAFFOLD_PATHS:
        assert not any(
            entry == forbidden or entry.startswith(forbidden + "/")
            for entry in written
        ), forbidden
    assert not (target / "docs").exists()
    assert not (target / ".david").exists()
    assert not (target / "AGENTS.md").exists()


def test_scaffold_markdown_lives_under_notes(runner: CliRunner, tmp_path: Path) -> None:
    target = tmp_path / "noted"
    result = _init(runner, target, slug="noted")
    assert result.exit_code == 0, _stderr(result)

    assert (target / "notes" / "thesis.md").is_file()
    assert (target / "notes" / "HANDOVER.md").is_file()
    root_markdown = {p.name for p in target.iterdir() if p.is_file() and p.suffix == ".md"}
    assert root_markdown == {"README.md"}


def test_scaffold_has_no_trailing_whitespace(runner: CliRunner, tmp_path: Path) -> None:
    target = tmp_path / "tidy"
    result = _init(runner, target, slug="tidy")
    assert result.exit_code == 0, _stderr(result)

    for relative in sorted(SCAFFOLD_FILES):
        text = (target / relative).read_text(encoding="utf-8")
        assert text == text.rstrip("\n") + "\n", relative
        for number, line in enumerate(text.splitlines(), start=1):
            assert line == line.rstrip(), f"{relative}:{number} has trailing whitespace"


def test_readme_has_the_six_exploring_headings(runner: CliRunner, tmp_path: Path) -> None:
    target = tmp_path / "front-page"
    result = _init(runner, target, "--host", "hf", slug="front-page")
    assert result.exit_code == 0, _stderr(result)

    body = _readme_body((target / "README.md").read_text())
    headings = _headings(body)
    assert headings[0] == "front-page"  # the title, defaulted from the slug
    assert headings[1:] == list(EXPLORING_HEADINGS)
    assert len(headings) == 6

    # an exploring README may not carry evidence it does not have
    assert "Results" not in headings
    assert "Data" not in headings


def test_handover_carries_the_resume_sections(runner: CliRunner, tmp_path: Path) -> None:
    target = tmp_path / "handover"
    result = _init(runner, target, slug="handover")
    assert result.exit_code == 0, _stderr(result)

    text = (target / "notes" / "HANDOVER.md").read_text()
    headings = _headings(text)
    for required in ("Where we are", "Next step", "Open questions", "Verified", "Handles"):
        assert required in headings, required
    assert "fresh_against" in text


def test_thesis_notes_hold_the_question_and_decision_rule(
    runner: CliRunner, tmp_path: Path
) -> None:
    target = tmp_path / "thesis-notes"
    result = _init(runner, target, slug="thesis-notes")
    assert result.exit_code == 0, _stderr(result)

    headings = _headings((target / "notes" / "thesis.md").read_text())
    assert "The question" in headings
    assert "Decision rule" in headings


def test_init_records_hosts_for_each_mode(runner: CliRunner, tmp_path: Path) -> None:
    expected = {
        "github": ("github:res-001-demo", "hf:res-001-demo"),
        "hf": ("hf:res-001-demo", "hf:res-001-demo/data/"),
        "both": ("github:res-001-demo", "hf:res-001-demo"),
    }
    for mode, (code, data) in expected.items():
        target = tmp_path / f"repo-{mode}"
        result = _init(runner, target, "--host", mode, slug="demo")
        assert result.exit_code == 0, _stderr(result)
        doc, _ = manifest.load(target / "RESEARCH.toml")
        assert doc is not None
        assert doc["host"]["mode"] == mode
        assert doc["host"]["code"] == code
        assert doc["host"]["data"] == data


def test_host_modes_differ_only_in_host_and_card(runner: CliRunner, tmp_path: Path) -> None:
    trees = {}
    for mode in templates.HOST_MODES:
        target = tmp_path / f"repo-{mode}"
        result = _init(runner, target, "--host", mode, slug="demo")
        assert result.exit_code == 0, _stderr(result)
        trees[mode] = target

    file_sets = {mode: _files(target) for mode, target in trees.items()}
    assert file_sets["github"] == file_sets["hf"] == file_sets["both"]

    manifests = {}
    for mode, target in trees.items():
        doc, diagnostics = manifest.load(target / "RESEARCH.toml")
        assert doc is not None and diagnostics == []
        assert manifest.validate_shape(doc) == [], mode
        manifests[mode] = _manifest_without_host((target / "RESEARCH.toml").read_text())
    readmes = {
        mode: _readme_body((target / "README.md").read_text())
        for mode, target in trees.items()
    }
    assert manifests["github"] == manifests["hf"] == manifests["both"]
    assert readmes["github"] == readmes["hf"] == readmes["both"]

    # The card is the only other difference: only `--host hf` writes one.
    assert not (trees["github"] / "README.md").read_text().startswith("---")
    assert not (trees["both"] / "README.md").read_text().startswith("---")
    card = (trees["hf"] / "README.md").read_text()
    assert card.startswith("---\n")
    assert "pretty_name:" in card


def test_init_honours_a_forced_id(runner: CliRunner, tmp_path: Path) -> None:
    target = tmp_path / "forced"
    result = _init(runner, target, "--id", "RES-042", slug="forced")
    assert result.exit_code == 0, _stderr(result)
    doc, _ = manifest.load(target / "RESEARCH.toml")
    assert doc is not None and doc["id"] == "RES-042"


def test_init_rejects_a_malformed_id(runner: CliRunner, tmp_path: Path) -> None:
    target = tmp_path / "bad-id"
    result = _init(runner, target, "--id", "RES-1", slug="bad-id")
    assert result.exit_code == 2
    assert "RES-001" in _stderr(result)
    assert not target.exists()


def test_init_mints_the_next_free_id_from_the_catalogue(
    runner: CliRunner, tmp_path: Path, isolated_home: Path
) -> None:
    _catalogue(
        isolated_home,
        '[repos."/x/one"]\nid = "RES-003"\nslug = "one"\n\n'
        '[repos."/x/two"]\nid = "RES-007"\nslug = "two"\n',
    )
    target = tmp_path / "next"
    result = _init(runner, target, slug="next")
    assert result.exit_code == 0, _stderr(result)
    doc, _ = manifest.load(target / "RESEARCH.toml")
    assert doc is not None and doc["id"] == "RES-008"


def test_init_falls_back_to_res_001_without_a_usable_catalogue(
    runner: CliRunner, tmp_path: Path, isolated_home: Path
) -> None:
    _catalogue(isolated_home, "this is not toml [[[")
    target = tmp_path / "fallback"
    result = _init(runner, target, slug="fallback")
    assert result.exit_code == 0, _stderr(result)
    doc, _ = manifest.load(target / "RESEARCH.toml")
    assert doc is not None and doc["id"] == "RES-001"


def test_init_refuses_a_non_empty_target(runner: CliRunner, tmp_path: Path) -> None:
    target = tmp_path / "occupied"
    target.mkdir()
    (target / "keep.txt").write_text("do not touch\n")
    result = _init(runner, target, slug="occupied")
    assert result.exit_code == 2
    assert "not empty" in _stderr(result)
    assert (target / "keep.txt").read_text() == "do not touch\n"


def test_init_accepts_an_empty_existing_directory(runner: CliRunner, tmp_path: Path) -> None:
    target = tmp_path / "empty"
    target.mkdir()
    result = _init(runner, target, slug="empty")
    assert result.exit_code == 0, _stderr(result)
    assert _files(target) == SCAFFOLD_FILES


def test_init_requires_a_slug(runner: CliRunner, tmp_path: Path) -> None:
    result = runner.invoke(main, ["init", "--dir", str(tmp_path / "x")])
    assert result.exit_code == 2  # click usage error: the PRD signature is `init <slug>`


@pytest.mark.parametrize(
    "bad", ["Bad Slug", "-leading", "trailing-", "double--hyphen", "under_score", "Été"]
)
def test_init_refuses_a_slug_that_breaks_the_pattern(
    runner: CliRunner, tmp_path: Path, bad: str
) -> None:
    target = tmp_path / "nope"
    argv = ["init", "--dir", str(target), "--no-git"]
    if bad.startswith("-"):
        argv.append("--")  # else click parses the value as an option
    argv.append(bad)
    result = runner.invoke(main, argv)
    assert result.exit_code == 2
    assert "slug" in _stderr(result)
    assert not target.exists()


# --- the david boundary: a research repo is not a product workspace ---------


def test_init_refuses_a_david_workspace(runner: CliRunner, tmp_path: Path) -> None:
    # NOTE: assert the boundary SENTENCE, never the substring "david". pytest's
    # tmp_path embeds this test's own name (``..._refuses_a_david_workspace0``),
    # and the refusal prints the destination path, so a substring test passed even
    # with the boundary check disabled — the generic "already exists" refusal
    # carries the word in the path. Verified by mutating BOUNDARY_PATHS to ().
    target = tmp_path / "target"
    (target / ".david").mkdir(parents=True)
    (target / ".david" / "config.yaml").write_text("product: demo\n")

    result = _init(runner, target, slug="target")

    assert result.exit_code == 2
    stderr = _stderr(result)
    assert "a research repo is not a david workspace" in stderr
    assert "holds .david" in stderr
    assert "already exists and is not empty" not in stderr
    assert not (target / "RESEARCH.toml").exists()


def test_init_refuses_a_requirements_tree(runner: CliRunner, tmp_path: Path) -> None:
    target = tmp_path / "target"
    (target / "docs" / "requirements").mkdir(parents=True)
    (target / "docs" / "requirements" / "R1.md").write_text("# R1\n")

    result = _init(runner, target, slug="target")

    assert result.exit_code == 2
    stderr = _stderr(result)
    assert "a research repo is not a david workspace" in stderr
    assert "holds docs/requirements" in stderr
    assert "already exists and is not empty" not in stderr
    assert not (target / "RESEARCH.toml").exists()


@pytest.mark.parametrize("marker", [".david", "docs/requirements"])
def test_david_boundary_detects_each_marker(marker: str, tmp_path: Path) -> None:
    """The CLI test above can be satisfied by the served message; this one is the
    detector itself, so it fails the moment BOUNDARY_PATHS stops covering a path."""
    target = tmp_path / "ws"
    (target / marker).mkdir(parents=True)

    assert templates.david_boundary(target) == marker
    assert templates.david_boundary(tmp_path / "clean") == ""


def test_scaffold_writes_no_product_paths(runner: CliRunner, tmp_path: Path) -> None:
    target = tmp_path / "clean"
    assert _init(runner, target, slug="clean").exit_code == 0
    for forbidden in (".david", "docs", "AGENTS.md", "docs/requirements"):
        assert not (target / forbidden).exists(), f"scaffold wrote {forbidden}"


# --- git -------------------------------------------------------------------


def test_init_without_git_leaves_no_repository(runner: CliRunner, tmp_path: Path) -> None:
    target = tmp_path / "nogit"
    result = _init(runner, target, slug="nogit")
    assert result.exit_code == 0, _stderr(result)
    assert not (target / ".git").exists()


@pytest.mark.skipif(GIT is None, reason="git is not installed")
def test_init_makes_the_first_commit(
    runner: CliRunner, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    for name, value in GIT_IDENTITY.items():
        monkeypatch.setenv(name, value)

    target = tmp_path / "committed"
    result = _init(runner, target, slug="committed", git=True)
    assert result.exit_code == 0, _stderr(result)
    assert (target / ".git").exists()

    log = subprocess.run(
        [GIT, "log", "-1", "--pretty=%s"], cwd=target, capture_output=True, text=True
    )
    assert log.returncode == 0
    assert "RES-001" in log.stdout

    status = subprocess.run(
        [GIT, "status", "--porcelain"], cwd=target, capture_output=True, text=True
    )
    assert status.stdout.strip() == "", "the scaffold must be committed, not left dirty"


# --- the copied runner is hermetic -----------------------------------------


def test_run_py_imports_nothing_from_julian(runner: CliRunner, tmp_path: Path) -> None:
    target = tmp_path / "hermetic"
    result = _init(runner, target, slug="hermetic")
    assert result.exit_code == 0, _stderr(result)

    source = (target / "run.py").read_text()
    assert "import julian" not in source
    imports = {
        name
        for name in re.findall(r"^\s*(?:import|from)\s+([A-Za-z_][\w.]*)", source, re.MULTILINE)
    }
    assert "julian" not in imports
    assert imports <= {
        "argparse",
        "hashlib",
        "json",
        "secrets",
        "subprocess",
        "sys",
        "datetime",
        "pathlib",
        "__future__",
    }


def test_run_py_runs_standalone_and_writes_a_manifest(
    runner: CliRunner, tmp_path: Path
) -> None:
    target = tmp_path / "standalone"
    result = _init(runner, target, slug="standalone")
    assert result.exit_code == 0, _stderr(result)

    # -I: isolated mode, so the package under test is not importable at all.
    done = subprocess.run(
        [
            sys.executable,
            "-I",
            "run.py",
            "--class",
            "exploratory",
            "--",
            sys.executable,
            "-I",
            "-c",
            "print('ok')",
        ],
        cwd=target,
        capture_output=True,
        text=True,
    )
    assert done.returncode == 0, done.stderr

    records = sorted((target / "runs").glob("*/manifest.toml"))
    assert len(records) == 1
    run_id = records[0].parent.name
    assert re.fullmatch(r"\d{8}T\d{6}Z-[0-9a-f]{4}", run_id), run_id
    with records[0].open("rb") as handle:
        record = tomllib.load(handle)
    assert record["id"] == run_id
    assert record["class"] == "exploratory"
    assert record["state"] == "recorded"
    assert record["tree"] in {"clean", "dirty", "unknown"}
    assert re.fullmatch(r"[0-9a-f]{64}", record["slice_sha256"])
    assert re.fullmatch(r"[0-9a-f]{64}", record["outputs_sha256"])


@pytest.mark.skipif(GIT is None, reason="git is not installed")
def test_confirmatory_run_refuses_a_dirty_tree(
    runner: CliRunner, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    for name, value in GIT_IDENTITY.items():
        monkeypatch.setenv(name, value)

    target = tmp_path / "dirty"
    result = _init(runner, target, slug="dirty", git=True)
    assert result.exit_code == 0, _stderr(result)

    def run(*extra: str):
        return subprocess.run(
            [sys.executable, "-I", "run.py", "--class", "confirmatory", *extra,
             "--", sys.executable, "-I", "-c", "print('ok')"],
            cwd=target,
            capture_output=True,
            text=True,
        )

    missing_claim = run()
    assert missing_claim.returncode == 2
    assert "--claim" in missing_claim.stderr

    (target / "uncommitted.txt").write_text("scratch\n")
    dirty = run("--claim", "C1@rev1")
    assert dirty.returncode == 2
    assert "clean tree" in dirty.stderr

    (target / "uncommitted.txt").unlink()
    clean = run("--claim", "C1@rev1")
    assert clean.returncode == 0, clean.stderr
    with sorted((target / "runs").glob("*/manifest.toml"))[0].open("rb") as handle:
        record = tomllib.load(handle)
    assert record["tree"] == "clean"
    assert record["claim"] == "C1@rev1"


def test_verification_run_requires_a_source_run(runner: CliRunner, tmp_path: Path) -> None:
    target = tmp_path / "verify"
    result = _init(runner, target, slug="verify")
    assert result.exit_code == 0, _stderr(result)
    done = subprocess.run(
        [sys.executable, "-I", "run.py", "--class", "verification", "--",
         sys.executable, "-I", "-c", "pass"],
        cwd=target,
        capture_output=True,
        text=True,
    )
    assert done.returncode == 2
    assert "--verifies" in done.stderr


# --- new -------------------------------------------------------------------


def test_bare_new_names_the_kinds(runner: CliRunner, tmp_path: Path, monkeypatch) -> None:
    monkeypatch.chdir(tmp_path)
    result = runner.invoke(main, ["new"])
    assert result.exit_code == 2
    assert "claim" in _stderr(result) and "doc" in _stderr(result)


def test_new_outside_a_repository_fails_closed(
    runner: CliRunner, tmp_path: Path, monkeypatch
) -> None:
    monkeypatch.chdir(tmp_path)
    result = runner.invoke(main, ["new", "claim"])
    assert result.exit_code == 2
    assert "RESEARCH.toml" in _stderr(result)


def test_new_claim_takes_the_next_free_id(
    runner: CliRunner, tmp_path: Path, monkeypatch
) -> None:
    target = tmp_path / "claims"
    assert _init(runner, target, slug="claims").exit_code == 0
    monkeypatch.chdir(target)

    # A comment an operator wrote by hand must survive the rewrite.
    manifest_path = target / "RESEARCH.toml"
    original = manifest_path.read_text()
    manifest_path.write_text(
        original.replace(
            "# julian manifest", "# operator note: keep me\n# julian manifest", 1
        )
    )

    first = runner.invoke(
        main, ["new", "claim", "--title", "Requotes are gated on a band."]
    )
    assert first.exit_code == 0, _stderr(first)
    assert "C1 (claim)" in first.stdout

    second = runner.invoke(main, ["new", "claim"])
    assert second.exit_code == 0, _stderr(second)
    assert "C2 (claim)" in second.stdout

    doc, _ = manifest.load(manifest_path)
    assert doc is not None
    claims = manifest.array_of_tables(doc, "claim")
    assert [entry["id"] for entry in claims] == ["C1", "C2"]
    assert claims[0]["state"] == "draft"
    assert claims[0]["rev"] == 1
    assert claims[0]["statement"] == "Requotes are gated on a band."
    assert claims[1]["statement"] == "TODO"

    text = manifest_path.read_text()
    assert "# operator note: keep me" in text
    assert "# julian manifest" in text
    assert "[host]" in text


def test_new_ids_are_per_kind(runner: CliRunner, tmp_path: Path, monkeypatch) -> None:
    target = tmp_path / "kinds"
    assert _init(runner, target, slug="kinds").exit_code == 0
    monkeypatch.chdir(target)

    expected = {
        "probe": "P1",
        "dependency": "D1",
        "finding": "F1",
        "verdict": "V1",
        "review": "RV1",
        "run": "R1",
        "release": "REL1",
        "doc": "DOC1",
    }
    for kind, ident in expected.items():
        result = runner.invoke(main, ["new", kind])
        assert result.exit_code == 0, (kind, _stderr(result))
        assert ident in result.stdout, (kind, result.stdout)

    # the second dependency is D2, not a repeat of D1
    again = runner.invoke(main, ["new", "dependency"])
    assert again.exit_code == 0, _stderr(again)
    assert "D2" in again.stdout

    assert (target / "runs" / "R1" / "manifest.toml").is_file()
    assert not (target / "releases").exists()
    assert (target / "notes" / "DOC1-untitled.md").is_file()
    assert not (target / "docs").exists()

    doc, _ = manifest.load(target / "RESEARCH.toml")
    assert doc is not None
    assert [entry["id"] for entry in manifest.array_of_tables(doc, "probe")] == ["P1"]
    assert [entry["id"] for entry in manifest.array_of_tables(doc, "finding")] == ["F1"]
    assert [entry["id"] for entry in manifest.array_of_tables(doc, "verdict")] == ["V1"]
    assert [entry["id"] for entry in manifest.array_of_tables(doc, "review")] == ["RV1"]
    assert len(manifest.array_of_tables(doc, "requires")) == 2


def test_new_pin_takes_a_name(runner: CliRunner, tmp_path: Path, monkeypatch) -> None:
    target = tmp_path / "pins"
    assert _init(runner, target, slug="pins").exit_code == 0
    monkeypatch.chdir(target)

    result = runner.invoke(main, ["new", "pin", "--name", "capture"])
    assert result.exit_code == 0, _stderr(result)
    assert "capture" in result.stdout

    doc, _ = manifest.load(target / "RESEARCH.toml")
    assert doc is not None
    pins = manifest.array_of_tables(doc, "data")
    assert [entry["name"] for entry in pins] == ["capture"]
    assert pins[0]["complete"] is False
    assert pins[0]["verified"] is False


def test_scaffolded_runner_works_on_the_system_python3(
    runner: CliRunner, tmp_path: Path
) -> None:
    """The runner ships into a repo that may not use julian's interpreter.

    Every other runner test uses ``sys.executable`` (3.11+ in this venv), which is
    why the first version of this template passed CI while a real scaffold failed
    on the machine's own ``python3``: ``Path.write_text(newline=...)`` is 3.10+.
    A research repo runs whatever interpreter it already has, so the generated
    file is held to 3.8 syntax and the system interpreter is exercised directly.
    """
    # The system interpreter, not whatever `uv run` puts first on PATH (which is
    # this very venv): /usr/bin/python3 is 3.9 on macOS 15 and is what a research
    # repo actually gets when its author types `python3 run.py`.
    system = "/usr/bin/python3" if Path("/usr/bin/python3").exists() else shutil.which("python3")
    if system is None:
        pytest.skip("no python3 on PATH to cross-check")
    if Path(system).resolve() == Path(sys.executable).resolve():
        pytest.skip("the system python3 is the interpreter running the tests")

    probe = subprocess.run(
        [system, "-c", "import sys; print(sys.version_info[:2])"],
        capture_output=True,
        text=True,
    )
    if probe.returncode != 0:
        pytest.skip(f"system python3 cannot run: {probe.stderr.strip()}")

    target = tmp_path / "portable"
    result = _init(runner, target, slug="portable")
    assert result.exit_code == 0, _stderr(result)

    done = subprocess.run(
        [
            system,
            "-I",
            "run.py",
            "--class",
            "exploratory",
            "--",
            system,
            "-I",
            "-c",
            "print('ok')",
        ],
        cwd=target,
        capture_output=True,
        text=True,
    )
    assert done.returncode == 0, done.stderr
    assert list((target / "runs").glob("*/manifest.toml")), "no run manifest written"


def test_new_release_mints_an_id_without_a_placeholder_that_blocks_publish(
    runner: CliRunner, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """R7.2, S14: `new release` leaves no bytes for `release publish` to refuse."""
    repo = tmp_path / "repo"
    shutil.copytree(
        Path(__file__).resolve().parent / "fixtures" / "conformance_repo", repo
    )
    monkeypatch.chdir(repo)
    document, _ = manifest.load(repo / "RESEARCH.toml")
    assert document is not None
    manifest.set_value(document, "handover.updated", "2026-11-25")
    manifest.set_value(document, "handover.fresh_against", "REL1")
    manifest.set_value(document, "handover.state", "current")
    manifest.dump(document, repo / "RESEARCH.toml")

    minted = runner.invoke(main, ["new", "release"])
    assert minted.exit_code == 0, _stderr(minted)
    assert "REL2" in minted.stdout, "the manifest's REL1 is taken, so REL2 is next"
    assert not (repo / "releases" / "REL2.json").exists()

    published = runner.invoke(main, ["release", "publish", "REL2"])
    assert published.exit_code == 0, _stderr(published)
    assert published.stdout.strip() == "releases/REL2.json"
    assert (repo / "releases" / "REL2.json").is_file()

    again = runner.invoke(main, ["new", "release"])
    assert again.exit_code == 0, _stderr(again)
    assert "REL3" in again.stdout, "a published id is never minted again"
