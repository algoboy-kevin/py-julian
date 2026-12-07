# Changelog

All notable changes to `py-julian`. Versions are `MAJOR.MINOR.PATCH`; the `RESEARCH.toml`
schema version is separate and is named in every entry that touches it.

## Unreleased

**PRD v3 — the complete product design after the second consultation and the case matrix.**

- **Eleven objects**, adding **Probe** (apparatus checks that retract the runs they invalidate).
  `notes/consultation-2-antigravity-neon.md` records the thirteen holes it closed against `quantlab`.
- **Pins became real:** multi-file collections, named gaps, fidelity, format-equivalence digests,
  parent lineage, producer, and the **read slice** a run records — pinning a capture is not pinning
  the slice.
- **Runs gained a verification class** (bound to one confirmatory run), completion states, clean-tree
  enforcement and typed supersession (cosmetic vs bug).
- **Staged README contract** (owner): the front page's required sections change with the Thesis stage —
  exploring starts at abstract+method, concluded leads with data+results, and a Release snapshots the
  README digest so a later edit is detectable.
- **Two init modes** (owner): `--host github`, `--host hf`, `--host both`; the manifest is identical
  except `[host]`.
- **Transport is out of scope** (owner): no push, pull, LFS, credentials or remote creation; the `sync`
  verb is removed and julian reads remotes, never writes them.
- **Dependency pinning reversed:** a Dependency may target a Release, a verified remote pin, or an
  external engine — never a mutable ref.
- `notes/use-cases.md`: 60 "what happens if…" cases mapped to verbs, with the gaps they close and the
  two limits no verifier can cross.
- **Tech-lead plan** (`notes/techlead-plan-antigravity-neon.md`): 7 epics, 15 tasks, 9 waves, a
  conformance fixture and a module DAG. Board `py-julian` now carries one triage card per task with
  the dependency graph linked.
- Five questions remain open in DOC1 §16.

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
