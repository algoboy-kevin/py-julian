# Changelog

All notable changes to `py-julian`. Versions are `MAJOR.MINOR.PATCH`; the `RESEARCH.toml`
schema version is separate and is named in every entry that touches it.

## Unreleased

_Nothing yet._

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

- `init` (card `t_ad749abf`), `check` + `doctor` (`t_96dc98e6`), `catalog` + `adopt`
  (`t_7e41b486`), `attach` + `sync` (`t_2e1cc661`), `gate`/`pass`/`retire` (`t_6589277b`).
- The `RESEARCH.toml` validator: the schema is specified in the PRD, not enforced by code.

**Known limits at cut**

- No verb does any work; `make test` proves the surface, not the behaviour.
- The template is described in the PRD but not yet rendered — `julian init` writes nothing.
- No remote transport (`gh`, `hf`) is wired; the tool makes no network call by design.
