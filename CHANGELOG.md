# Changelog

All notable changes to `py-julian`. Versions are `MAJOR.MINOR.PATCH`; the `RESEARCH.toml`
schema version is separate and is named in every entry that touches it.

## Unreleased

**PRD v2 — the complete product design, after consultation.**

- The object model is settled: Thesis, Claim, dataset pin, Dependency, Run, Finding, Verdict, Review,
  Document, Release. Relations, per-object lifecycles and the five fail-closed rules are in DOC1 §6.
- Thesis and Claim are separated: a repository houses one enduring question across claim revisions.
- Runs split into exploratory (recorded, cannot attest) and confirmatory (pre-registered, can back a
  Verdict). Freezes anchor in append-only history, not in rewritable metadata.
- The catalogue-versus-tombstone contradiction is resolved: the permanent record is the published
  Release on the artifact host, not a row in a derived index.
- `docs/requirements/` now carries R1–R10 for the tool (`david validate` 12 files, 0 problems).
- Consultation memo: `notes/consultation-antigravity-neon.md` (gemini-4-neon, antigravity-oauth).
  Every proposal and its ruling is recorded in DOC1 §14; five questions remain open in §15.

Nothing in this section is implemented.

## 0.1.0 — 2026-12-07

The scaffold: the shape is fixed and reviewable, the behaviour is not written.

**In scope, landed**

- Package `py-julian` with the `julian` console script and `python -m julian`.
- Command surface declared: `init`, `new`, `attach`, `check`, `doctor`, `catalog`, `version`.
  Every unimplemented verb exits `2` and names its kanban card.
- `tests/test_cli.py`: version, help surface, fail-closed stubs, and an import-set assertion that
  keeps `tomlkit` out of the CLI's import path.
- david workspace (`.david/`, `docs/`) with the PRD as `DOC1`.
- CI: `pytest` job and a non-required `david acceptance` job.
- Kanban board `py-julian` with the build cards in triage.

**In scope, not yet landed**

- `init` (card `t_fdf8b320`), `check` + `doctor` (`t_42c282bf`), `catalog` + `adopt`
  (`t_e429eef2`), `attach` + `sync` (`t_c1f9a7f5`), `gate`/`pass`/`retire` (`t_a1a503f9`).
- The `RESEARCH.toml` validator: the schema is specified in the PRD, not enforced by code.

**Known limits at cut**

- No verb does any work; `make test` proves the surface, not the behaviour.
- The template is described in the PRD but not yet rendered — `julian init` writes nothing.
- No remote transport (`gh`, `hf`) is wired; the tool makes no network call by design.
