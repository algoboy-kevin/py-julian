"""Tests for the staged README rules of :mod:`julian.readme` (PRD §7).

The four checked-in stage files answer one question each: does the stage
contract accept a document written for its own stage, and reject one written for
another? The rest of the file proves each individual rule with a minimal
document built inline, one rule per test, so a rule can be disabled and watched
to fail on its own test rather than inside a fixture.

Two rules reach outside the document. ``README.DUPLICATE`` is the owner ruling
on ``notes/``: prose there may discuss results, but a ``notes/**/README.md``
would be a second front page, so it is a doctor-level warning and never a check
failure. ``DOC.HANDOVER_STALE`` compares the manifest's ``[handover]`` table
with the newest run and the latest Release, and is a warning mid-study and an
error when a release gates on it.

Everything runs offline. ``tmp_path`` is used for the two rules that need a
directory; the fixtures are only ever read.
"""

from __future__ import annotations

import pathlib
import tomllib

import pytest

from julian import readme, templates

FIXTURE = pathlib.Path(__file__).parent / "fixtures" / "conformance_repo"
STAGES = pathlib.Path(__file__).parent / "fixtures" / "readme_stages"

STAGE_OF_FILE = {
    "exploring": "exploring.md",
    "active": "active.md",
    "concluded": "concluded.md",
    "retired": "retired.md",
}


def _stage_text(name: str) -> str:
    """Return the checked-in README fixture for ``name``."""
    return (STAGES / STAGE_OF_FILE[name]).read_text(encoding="utf-8")


def _manifest() -> dict:
    """Parse the conformance fixture's manifest with the standard library."""
    with (FIXTURE / "RESEARCH.toml").open("rb") as handle:
        return tomllib.load(handle)


def _codes(diagnostics) -> list[str]:
    return [diagnostic.code for diagnostic in diagnostics]


def _stage(name: str, text: str):
    """Run a stage check against the conformance manifest's objects."""
    document = _manifest()
    return readme.stage_check(
        text, name, document["claim"], document["verdict"], document["finding"]
    )


# --- (a) the four stage fixtures vs the four stages ------------------------


@pytest.mark.parametrize("name", sorted(STAGE_OF_FILE))
def test_stage_fixture_passes_its_own_check(name: str) -> None:
    assert _stage(name, _stage_text(name)) == []


#: Each stage file, and the stages it must fail. ``retired`` is ``concluded``
#: plus two sections (PRD §7), so a retired document still satisfies the
#: concluded contract; that tolerance is asserted on its own below.
FAILS: dict[str, tuple[str, ...]] = {
    "exploring": ("active", "concluded", "retired"),
    "active": ("exploring", "concluded", "retired"),
    "concluded": ("exploring", "active", "retired"),
    "retired": ("exploring", "active"),
}
STAGE_FAILURES = [
    (own, other) for own, others in sorted(FAILS.items()) for other in others
]


@pytest.mark.parametrize("own,other", STAGE_FAILURES)
def test_stage_fixture_fails_another_stage(own: str, other: str) -> None:
    diagnostics = _stage(other, _stage_text(own))
    stage_codes = {
        "README.STAGE_MISSING",
        "README.STAGE_ORDER",
        "README.FORBIDDEN",
    }
    assert stage_codes & set(_codes(diagnostics))
    assert all(diagnostic.is_error for diagnostic in diagnostics)


def test_retired_satisfies_the_concluded_stage_as_a_superset() -> None:
    """``retired`` is ``concluded`` plus Final record and Superseded-by (PRD §7).

    The contract lists *required* sections, so a superset passes; this test
    pins that decision rather than leaving it unstated.
    """
    assert _stage("concluded", _stage_text("retired")) == []


def test_an_unknown_thesis_state_is_a_warning_not_a_guess() -> None:
    diagnostics = readme.stage_check(_stage_text("active"), "shelved")
    assert _codes(diagnostics) == ["README.STAGE"]
    assert diagnostics[0].severity == "warn"


# --- (b) one rule per minimal document -------------------------------------

EXPLORING_OK = """# A question about the tape

## Abstract

Does imbalance predict the next mid move?

## Method

One logistic model on one-second bars.

## Status

Exploring.

## Owner and dates

Kevin, opened 2026-12-07.

## Links

- none
"""


def test_exploring_with_a_results_section_is_forbidden() -> None:
    text = EXPLORING_OK + """
## Results

- Imbalance predicts the move.
"""
    diagnostics = _stage("exploring", text)
    assert _codes(diagnostics) == ["README.FORBIDDEN"]
    assert diagnostics[0].subject == "Results"
    assert diagnostics[0].is_error


def test_exploring_with_a_data_section_is_forbidden() -> None:
    text = EXPLORING_OK + """
## Data

- `tape_raw`
"""
    diagnostics = _stage("exploring", text)
    assert "README.FORBIDDEN" in _codes(diagnostics)
    assert diagnostics[0].subject == "Data"


CONCLUDED_WITHOUT_RESULTS = """# A question about the tape

## Abstract

Imbalance predicts the next mid move, at proxy tier.

## Data

- `tape_raw` — complete.

## Reproduction recipe

- `C1@rev2`, run `R_CONF_1`.

## Method

One logistic model on one-second bars.

## Limitations

- Proxy tier: no fees.

## Citation

Kevin, RES-001, release `REL1`.

## Links

- none
"""


def test_concluded_without_results_is_missing_a_section() -> None:
    diagnostics = _stage("concluded", CONCLUDED_WITHOUT_RESULTS)
    assert _codes(diagnostics) == ["README.STAGE_MISSING"]
    assert diagnostics[0].subject == "Results"
    assert diagnostics[0].is_error


def test_concluded_accepts_the_fixture_spelling_of_reproduction() -> None:
    """PRD §7 says "Reproduction recipe"; the stage list says "Reproduction"."""
    text = CONCLUDED_WITHOUT_RESULTS.replace(
        "## Reproduction recipe", "## Reproduction"
    ).replace(
        "## Data",
        "## Results\n\n- **C1** — verdict `V1` (accepted, proxy).\n\n## Data",
    )
    assert _stage("concluded", text) == []


OUT_OF_ORDER = """# A question about the tape

## Method

One logistic model on one-second bars.

## Abstract

Does imbalance predict the next mid move?

## Status

Exploring.

## Owner and dates

Kevin, opened 2026-12-07.

## Links

- none
"""


def test_a_section_out_of_order_is_reported() -> None:
    diagnostics = _stage("exploring", OUT_OF_ORDER)
    assert _codes(diagnostics) == ["README.STAGE_ORDER"]
    assert diagnostics[0].subject == "Method"
    assert diagnostics[0].is_error


def test_a_title_after_a_section_is_out_of_order() -> None:
    text = "## Abstract\n\nDoes imbalance predict the next mid move?\n" + EXPLORING_OK
    diagnostics = _stage("exploring", text)
    assert "README.STAGE_ORDER" in _codes(diagnostics)
    title = [d for d in diagnostics if d.subject == "Title"]
    assert title and title[0].code == "README.STAGE_ORDER"


def test_a_missing_title_is_a_missing_section() -> None:
    text = EXPLORING_OK.replace("# A question about the tape\n\n", "")
    diagnostics = _stage("exploring", text)
    assert [(d.code, d.subject) for d in diagnostics] == [
        ("README.STAGE_MISSING", "Title")
    ]


# --- (c) Results cite Verdicts --------------------------------------------

CITED = """# A question about the tape

## Abstract

Imbalance predicts the next mid move, at proxy tier.

## Results

- **C1** — verdict `V1` (accepted, tier proxy): AUC 0.58.
- A second bullet with no identifier at all.
"""


def test_a_results_bullet_without_an_id_is_uncited() -> None:
    citations, diagnostics = readme.results_citations(
        CITED, [{"id": "V1", "state": "accepted"}]
    )
    assert [citation.ids for citation in citations] == [("C1", "V1"), ()]
    assert _codes(diagnostics) == ["README.UNCITED"]
    assert diagnostics[0].severity == "warn"
    assert citations[1].line == 10


def test_results_over_no_accepted_verdict_is_an_error() -> None:
    _, diagnostics = readme.results_citations(CITED, [])
    assert "README.RESULTS_WITHOUT_VERDICT" in _codes(diagnostics)
    assert diagnostics[0].code == "README.RESULTS_WITHOUT_VERDICT"
    assert diagnostics[0].is_error


def test_a_proposed_verdict_is_not_an_accepted_verdict() -> None:
    _, diagnostics = readme.results_citations(
        CITED, [{"id": "V1", "state": "proposed"}]
    )
    assert "README.RESULTS_WITHOUT_VERDICT" in _codes(diagnostics)


def test_no_results_section_returns_nothing() -> None:
    citations, diagnostics = readme.results_citations(EXPLORING_OK, [])
    assert (citations, diagnostics) == ([], [])


def test_the_conformance_readme_cites_v1_and_is_clean() -> None:
    text = (FIXTURE / "README.md").read_text(encoding="utf-8")
    citations, diagnostics = readme.results_citations(text, _manifest()["verdict"])
    assert diagnostics == []
    assert citations
    assert all(citation.ids for citation in citations)
    assert all("V1" in citation.ids for citation in citations)
    assert all(citation.cites_verdict for citation in citations)


# --- (d) the abstract at conclusion ---------------------------------------


def test_the_conformance_abstract_is_rewritten() -> None:
    text = (FIXTURE / "README.md").read_text(encoding="utf-8")
    assert _stage("concluded", text) == []
    assert readme.abstract_rewritten(text, "concluded") == []


def test_the_template_exploring_abstract_is_stale_once_concluded() -> None:
    text = templates.readme_text(
        slug="tape-queue",
        title="A question about the tape",
        host="github",
        res_id="RES-001",
        created="2026-12-07",
    )
    diagnostics = readme.abstract_rewritten(text, "concluded")
    assert _codes(diagnostics) == ["README.ABSTRACT_STALE"]
    assert diagnostics[0].is_error


def test_the_abstract_may_ask_the_question_while_exploring() -> None:
    assert readme.abstract_rewritten(_stage_text("exploring"), "exploring") == []


def test_a_concluded_abstract_ending_in_a_question_is_stale() -> None:
    text = CONCLUDED_WITHOUT_RESULTS.replace(
        "Imbalance predicts the next mid move, at proxy tier.",
        "Does imbalance predict the next mid move?",
    )
    diagnostics = readme.abstract_rewritten(text, "concluded")
    assert _codes(diagnostics) == ["README.ABSTRACT_STALE"]
    assert "asks the question" in diagnostics[0].hint


def test_a_retired_abstract_with_the_placeholder_is_stale() -> None:
    text = _stage_text("retired").replace(
        "Queue imbalance predicts the next 1 s mid move: AUC 0.58 (95% CI 0.56-0.60), proxy.",
        "Replace this paragraph with the answer.",
    )
    diagnostics = readme.abstract_rewritten(text, "retired")
    assert _codes(diagnostics) == ["README.ABSTRACT_STALE"]


# --- (e) one front page ----------------------------------------------------


def test_a_notes_readme_is_a_duplicate_front_page(tmp_path: pathlib.Path) -> None:
    (tmp_path / "notes" / "sub").mkdir(parents=True)
    (tmp_path / "notes" / "README.md").write_text("# second front page\n")
    (tmp_path / "notes" / "sub" / "README.md").write_text("# nested second page\n")
    (tmp_path / "notes" / "finding-f1.md").write_text("# a finding\n")

    diagnostics = readme.duplicate_front_pages(tmp_path)
    assert [d.subject for d in diagnostics] == ["notes/README.md", "notes/sub/README.md"]
    assert all(d.code == "README.DUPLICATE" for d in diagnostics)
    assert all(d.severity == "warn" for d in diagnostics)


def test_ordinary_notes_are_not_duplicate_front_pages(tmp_path: pathlib.Path) -> None:
    (tmp_path / "notes").mkdir()
    (tmp_path / "notes" / "finding.md").write_text("# RESULT: AUC 0.58 over 2,410,882 quotes\n")
    (tmp_path / "README.md").write_text("# the one front page\n")
    assert readme.duplicate_front_pages(tmp_path) == []


def test_the_conformance_fixture_has_one_front_page() -> None:
    assert readme.duplicate_front_pages(FIXTURE) == []


# --- (g) handover freshness -----------------------------------------------


def test_the_fixture_handover_is_stale_as_a_warning() -> None:
    text = (FIXTURE / "README.md").read_text(encoding="utf-8")
    diagnostics = readme.handover_freshness(FIXTURE, _manifest(), text)
    assert _codes(diagnostics) == ["DOC.HANDOVER_STALE"]
    assert diagnostics[0].severity == "warn"
    assert diagnostics[0].subject == "DOC1"
    assert "R_VER_1" in diagnostics[0].hint


def test_the_same_handover_is_an_error_at_a_release_gate() -> None:
    text = (FIXTURE / "README.md").read_text(encoding="utf-8")
    diagnostics = readme.handover_freshness(FIXTURE, _manifest(), text, gate=True)
    assert _codes(diagnostics) == ["DOC.HANDOVER_STALE"]
    assert diagnostics[0].is_error


def test_a_refreshed_handover_is_current() -> None:
    document = _manifest()
    document["handover"]["updated"] = "2026-11-30"
    diagnostics = readme.handover_freshness(FIXTURE, document, "", gate=True)
    assert diagnostics == []


def test_a_handover_against_an_older_release_is_stale() -> None:
    document = _manifest()
    document["handover"]["fresh_against"] = "REL0"
    document["handover"]["updated"] = "2026-11-30"
    diagnostics = readme.handover_freshness(FIXTURE, document, "")
    assert _codes(diagnostics) == ["DOC.HANDOVER_STALE"]
    assert "latest Release is 'REL1'" in diagnostics[0].hint


# --- (h) the release digest ------------------------------------------------


def test_the_readme_digest_is_the_release_digest() -> None:
    text = (FIXTURE / "README.md").read_text(encoding="utf-8")
    recorded = _manifest()["release"][0]["readme_sha256"]
    assert readme.digest(text) == recorded


def test_the_digest_ignores_line_endings() -> None:
    text = (FIXTURE / "README.md").read_text(encoding="utf-8")
    assert readme.digest(text) == readme.digest(text.replace("\n", "\r\n"))


# --- the parser ------------------------------------------------------------


def test_parse_returns_sections_in_order_with_their_bodies() -> None:
    sections, diagnostics = readme.parse(_stage_text("concluded"))
    assert diagnostics == []
    assert readme.headings(sections) == [
        "Abstract",
        "Results",
        "Data",
        "Reproduction recipe",
        "Method",
        "Limitations",
        "Citation",
        "Links",
    ]
    results = next(section for section in sections if section.heading == "Results")
    assert results.body.startswith("- **C1 — imbalance predicts")
    assert results.body_line == results.line + 2


def test_parse_skips_front_matter_and_fenced_code() -> None:
    text = (
        "---\npretty_name: tape\n# a yaml comment\n---\n\n"
        "# Real title\n\n## Abstract\n\nThe question.\n\n"
        "```\n## Not a section\n```\n\n## Links\n\n- none\n"
    )
    sections, diagnostics = readme.parse(text)
    assert readme.headings(sections) == ["Abstract", "Links"]
    assert readme.title(text) == "Real title"
    assert diagnostics == []


def test_parse_reports_an_empty_document_and_a_missing_title() -> None:
    assert _codes(readme.parse("")[1]) == ["README.PARSE"]
    assert _codes(readme.parse("## Abstract\n\ntext\n")[1]) == ["README.TITLE"]
    assert _codes(readme.parse("# one\n\n# two\n")[1]) == ["README.TITLE"]
