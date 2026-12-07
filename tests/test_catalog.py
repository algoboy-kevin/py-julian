"""Tests for the derived catalogue and non-synthesising adoption (PRD §11).

Every test is offline and writes only under ``tmp_path``. The seed path is always
injected: nothing here reads or writes ``~/.config/julian/repos.toml``, so a test
run cannot renumber a real repository's id.

The conformance fixture (``tests/fixtures/conformance_repo``) is the first
repository; a copy with one field edited is the second. Copies are used whenever
a test needs a mutating repository, so the checked-in fixture keeps its bytes.
"""

from __future__ import annotations

import hashlib
import json
import shutil
import tomllib
from pathlib import Path

import pytest

from julian import catalog

FIXTURE = Path(__file__).resolve().parent / "fixtures" / "conformance_repo"


def _copy(destination: Path) -> Path:
    """A private copy of the conformance fixture at ``destination``."""
    shutil.copytree(FIXTURE, destination)
    return destination


def _restamp(repo: Path, *, slug: str, res_id: str = "RES-001") -> Path:
    """Rewrite the identity lines of a copied manifest (tests only)."""
    path = repo / "RESEARCH.toml"
    text = path.read_text(encoding="utf-8")
    text = text.replace('id       = "RES-001"', f'id       = "{res_id}"', 1)
    text = text.replace('slug     = "tape-queue"', f'slug     = "{slug}"', 1)
    assert f'id       = "{res_id}"' in text and f'slug     = "{slug}"' in text
    path.write_text(text, encoding="utf-8")
    return repo


def _seed_text(path: Path) -> str:
    return path.read_text(encoding="utf-8") if path.exists() else ""


def _tree(root: Path) -> list[str]:
    """Every file under ``root``, relative and sorted — proof a call wrote nothing."""
    return sorted(
        entry.relative_to(root).as_posix() for entry in root.rglob("*") if entry.is_file()
    )


def _digest(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _codes(diagnostics) -> list[str]:
    return [diagnostic.code for diagnostic in diagnostics]


# --- (a) the documented row, and both renderings ---------------------------


def test_build_documents_the_conformance_row(tmp_path: Path) -> None:
    seed_path = tmp_path / "repos.toml"
    catalogue = catalog.build([FIXTURE], seed_path)

    assert catalogue.diagnostics == ()
    assert len(catalogue.rows) == 1
    row = catalogue.rows[0]
    assert (row.id, row.slug) == ("RES-001", "tape-queue")
    assert row.host == "both"
    assert row.thesis == "concluded"
    assert row.stage == "concluded"

    # C1 is frozen and has reached proxy tier through V1/F1; C2 is still a draft
    # with no Verdict, so it has no top tier.
    assert [(claim.label, claim.state, claim.tier) for claim in row.claims] == [
        ("C1@rev2", "frozen", "proxy"),
        ("C2@rev1", "draft", ""),
    ]

    # three pins; legacy_feed is both incomplete and unverified
    assert (row.pins, row.pins_unverified, row.pins_partial) == (3, 1, 1)
    assert (row.release, row.release_state) == ("REL1", "published")
    assert row.refuted == ("P2",)
    assert row.handover == "stale"
    assert dict(row.tags)["venue"] == ("hyperliquid",)
    assert row.registered is False  # the seed does not list it


def test_both_renderings_describe_the_row(tmp_path: Path) -> None:
    catalogue = catalog.build([FIXTURE], tmp_path / "repos.toml")

    markdown = catalog.render_markdown(catalogue)
    assert "| RES-001 | tape-queue | both | concluded | concluded |" in markdown
    assert "C1@rev2 frozen (proxy)" in markdown
    assert "3 (1 unverified, 1 partial)" in markdown
    assert "REL1 published" in markdown
    assert "None." in markdown  # no diagnostics

    payload = json.loads(catalog.render_json(catalogue))
    assert payload["schema"] == 1
    assert len(payload["repositories"]) == 1
    entry = payload["repositories"][0]
    assert entry["id"] == "RES-001"
    assert entry["readme_stage"] == "concluded"
    assert entry["pins"] == {"count": 3, "unverified": 1, "partial": 1}
    assert entry["release"] == {"id": "REL1", "state": "published"}
    assert entry["probe_refutations"] == ["P2"]
    assert entry["handover"] == "stale"
    assert entry["tags"]["venue"] == ["hyperliquid"]
    assert payload["diagnostics"] == []


# --- (b) determinism, including delete and rebuild -------------------------


def test_renderings_are_deterministic_and_sorted(tmp_path: Path) -> None:
    second = _restamp(_copy(tmp_path / "aaa-second"), slug="aaa-second", res_id="RES-002")
    seed_path = tmp_path / "repos.toml"
    roots = [FIXTURE, second]

    first = catalog.build(roots, seed_path)
    again = catalog.build(roots, seed_path)
    assert catalog.render_json(first) == catalog.render_json(again)
    assert catalog.render_markdown(first) == catalog.render_markdown(again)

    # rows are ordered by id, not by the order the roots were handed over
    reversed_order = catalog.build(list(reversed(roots)), seed_path)
    assert [row.id for row in reversed_order.rows] == ["RES-001", "RES-002"]
    assert [row.id for row in first.rows] == ["RES-001", "RES-002"]

    # nothing machine-specific or time-dependent reaches either rendering
    for text in (catalog.render_json(first), catalog.render_markdown(first)):
        assert str(tmp_path) not in text
        assert "2026-11-24" not in text  # REL1's `at` is not printed


def test_delete_and_rebuild_reproduces_the_index_byte_for_byte(tmp_path: Path) -> None:
    out = tmp_path / "index"
    seed_path = tmp_path / "repos.toml"
    roots = [FIXTURE]

    catalog.write(catalog.build(roots, seed_path), out)
    before = {name: (out / name).read_bytes() for name in ("index.json", "INDEX.md")}

    for name in ("index.json", "INDEX.md"):
        (out / name).unlink()
    assert not (out / "index.json").exists()

    catalog.write(catalog.build(roots, seed_path), out)
    after = {name: (out / name).read_bytes() for name in ("index.json", "INDEX.md")}
    assert after == before


# --- (c) duplicate ids are reported, not resolved --------------------------


def test_duplicate_id_is_reported_and_both_rows_render(tmp_path: Path) -> None:
    second = _restamp(_copy(tmp_path / "other-study"), slug="other-study")
    catalogue = catalog.build([FIXTURE, second], tmp_path / "repos.toml")

    assert len(catalogue.rows) == 2  # neither row is dropped or preferred
    assert {row.id for row in catalogue.rows} == {"RES-001"}
    assert {row.slug for row in catalogue.rows} == {"other-study", "tape-queue"}

    clashes = [d for d in catalogue.diagnostics if d.code == "CATALOG.ID_CLASH"]
    assert len(clashes) == 1
    clash = clashes[0]
    assert clash.subject == "RES-001"
    assert "'tape-queue'" in clash.hint and "'other-study'" in clash.hint
    assert clash.is_error

    # the clash reaches both renderings, next to the rows it is about
    markdown = catalog.render_markdown(catalogue)
    assert "CATALOG.ID_CLASH" in markdown and "RES-001" in markdown
    assert len(json.loads(catalog.render_json(catalogue))["repositories"]) == 2


# --- (d) adopt copies identity and invents nothing -------------------------


def test_adopt_lists_a_repository_and_leaves_it_untouched(tmp_path: Path) -> None:
    repo = _copy(tmp_path / "study")
    seed_path = tmp_path / "state" / "repos.toml"
    manifest = repo / "RESEARCH.toml"
    before_digest = _digest(manifest)
    before_tree = _tree(repo)

    returned = catalog.adopt(repo, seed_path)
    assert returned == seed_path
    assert catalog.seed(seed_path) == [repo.resolve()]

    document = tomllib.loads(seed_path.read_text(encoding="utf-8"))
    entry = document["repos"][str(repo.resolve())]
    assert entry == {"id": "RES-001", "slug": "tape-queue"}

    # the repository is not a write target: same manifest bytes, same file set
    assert _digest(manifest) == before_digest
    assert _tree(repo) == before_tree

    # and the row now says it is listed
    assert catalog.build([repo], seed_path).rows[0].registered is True


def test_adopt_refuses_a_directory_without_a_manifest(tmp_path: Path) -> None:
    plain = tmp_path / "notes-only"
    plain.mkdir()
    (plain / "notes").mkdir()
    (plain / "notes" / "thesis.md").write_text("# a note\n", encoding="utf-8")
    seed_path = tmp_path / "repos.toml"

    with pytest.raises(catalog.CatalogError) as raised:
        catalog.adopt(plain, seed_path)
    assert raised.value.code == "CATALOG.NOT_A_REPO"
    assert _seed_text(seed_path) == ""  # nothing was created for it


def test_build_reports_a_root_that_is_not_a_repository(tmp_path: Path) -> None:
    plain = tmp_path / "plain"
    plain.mkdir()
    catalogue = catalog.build([plain, FIXTURE], tmp_path / "repos.toml")

    assert [row.slug for row in catalogue.rows] == ["tape-queue"]
    assert _codes(catalogue.diagnostics) == ["CATALOG.NOT_A_REPO"]
    assert catalogue.diagnostics[0].subject == "plain"


def test_a_malformed_manifest_is_reported_not_crashed(tmp_path: Path) -> None:
    broken = tmp_path / "broken"
    broken.mkdir()
    (broken / "RESEARCH.toml").write_text("schema = [[[\n", encoding="utf-8")

    with pytest.raises(catalog.CatalogError) as raised:
        catalog.adopt(broken, tmp_path / "repos.toml")
    assert raised.value.code == "CATALOG.MANIFEST"


# --- (e) the david boundary ------------------------------------------------


def test_adopt_refuses_a_david_workspace(tmp_path: Path) -> None:
    repo = _copy(tmp_path / "product")
    (repo / ".david").mkdir()
    seed_path = tmp_path / "repos.toml"

    with pytest.raises(catalog.CatalogError) as raised:
        catalog.adopt(repo, seed_path)
    assert raised.value.code == "CATALOG.DAVID_WORKSPACE"
    assert not seed_path.exists()  # not adopted: no seed was written

    # the boundary is checked before the manifest, so a product repo is named as
    # a boundary violation rather than as a research repo with a missing file
    requirements = tmp_path / "req"
    requirements.mkdir()
    (requirements / "docs" / "requirements").mkdir(parents=True)
    with pytest.raises(catalog.CatalogError) as raised:
        catalog.adopt(requirements, seed_path)
    assert raised.value.code == "CATALOG.DAVID_WORKSPACE"


# --- (f) scan reports, and writes nothing ----------------------------------


def test_scan_finds_every_julian_repository_and_nothing_else(tmp_path: Path) -> None:
    tree = tmp_path / "tree"
    first = _copy(tree / "first")
    second = _restamp(_copy(tree / "group" / "second"), slug="second-study")

    unrelated = tree / "unrelated"
    unrelated.mkdir(parents=True)
    (unrelated / "README.md").write_text("# not a thesis\n", encoding="utf-8")

    # decoys: an installed tool's own repository, a git object store, and a
    # manifest deeper than the walk is allowed to go
    for decoy in (tree / ".venv" / "julian", tree / ".git" / "modules" / "x"):
        decoy.mkdir(parents=True)
        (decoy / "RESEARCH.toml").write_text('schema = 3\nid = "RES-900"\n', encoding="utf-8")
    deep = tree / "a" / "b" / "c" / "d" / "e"
    deep.mkdir(parents=True)
    (deep / "RESEARCH.toml").write_text('schema = 3\nid = "RES-901"\n', encoding="utf-8")

    seed_path = tmp_path / "repos.toml"
    catalog.adopt(first, seed_path)  # list one, so `registered` has both values
    before_tree = _tree(tree)
    before_seed = _seed_text(seed_path)

    report = catalog.scan(tree, seed_path)

    assert {found.root for found in report.found} == {first.resolve(), second.resolve()}
    assert {found.slug for found in report.found} == {"tape-queue", "second-study"}
    assert sorted(found.registered for found in report.found) == [False, True]
    assert all(found.adoptable for found in report.found)
    assert report.problems == ()
    assert [found.root for found in report.found] == [second.resolve(), first.resolve()]

    # scanning is a report: the tree and the seed are byte-identical afterwards
    assert _tree(tree) == before_tree
    assert _seed_text(seed_path) == before_seed


def test_scan_reports_a_repository_that_crossed_the_boundary(tmp_path: Path) -> None:
    tree = tmp_path / "tree"
    product = _copy(tree / "product")
    (product / ".david").mkdir()

    report = catalog.scan(tree, tmp_path / "repos.toml")

    assert [found.adoptable for found in report.found] == [False]
    assert _codes(report.problems) == ["CATALOG.DAVID_WORKSPACE"]


# --- (g) register refuses a duplicate path ---------------------------------


def test_register_refuses_a_duplicate_path(tmp_path: Path) -> None:
    seed_path = tmp_path / "repos.toml"
    repo = _copy(tmp_path / "study")
    entry = {"id": "RES-001", "slug": "tape-queue"}

    catalog.register(repo, entry, seed_path)
    written = _seed_text(seed_path)
    assert written.count("[repos.") == 1

    with pytest.raises(catalog.CatalogError) as raised:
        catalog.register(repo, entry, seed_path)
    assert raised.value.code == "CATALOG.DUPLICATE"
    assert _seed_text(seed_path) == written  # the seed keeps its bytes

    # a trailing slash is the same repository, not a second one
    with pytest.raises(catalog.CatalogError) as raised:
        catalog.register(Path(str(repo) + "/"), entry, seed_path)
    assert raised.value.code == "CATALOG.DUPLICATE"


def test_register_preserves_the_existing_seed(tmp_path: Path) -> None:
    seed_path = tmp_path / "repos.toml"
    seed_path.write_text(
        '# hand-written note: keep me\n[repos."/x/one"]\nid = "RES-003"\nslug = "one"\n',
        encoding="utf-8",
    )
    second = _restamp(_copy(tmp_path / "two"), slug="two", res_id="RES-004")

    catalog.register(second, {"id": "RES-004", "slug": "two"}, seed_path)

    text = seed_path.read_text(encoding="utf-8")
    assert text.startswith("# hand-written note: keep me\n")
    assert catalog.seed(seed_path) == [Path("/x/one"), second.resolve()]
