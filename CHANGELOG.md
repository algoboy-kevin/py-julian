# Changelog

All notable changes to `py-julian`. Versions are `MAJOR.MINOR.PATCH`; the `RESEARCH.toml`
schema version is separate and is named in every entry that touches it.

## 0.1.0 — 2026-12-07

The documented surface is implemented end to end. All 19 of 20 requirement criteria pass; PRD §13's
acceptance list is verified item by item in `notes/acceptance-0.1.0.md`, every row naming the test that
would fail if the behaviour regressed.

**Verbs.** `init` (github, hf or both), `new` for every object kind, `freeze`, `probe`, `run` (record,
verify), `claim`, `finding`, `verdict`, `pin` (add, verify, gaps), `attach`, `catalog` (with `--for`
resolving an old name), `adopt --scan`, `alias`, `check`, `doctor`, `gate`, `release publish`, `retire`,
`reopen`. No verb moves bytes, and the one that would — `sync` — refuses with an explanation.

**What the engine enforces.** A frozen Claim's anchor is a git tag taken after the commit that contains
it, and editing the body afterwards fails on that anchor. Pins record collections, gaps, fidelity,
lineage and the read slice, and a parent's invalidation walks to its descendants with a visited set.
A confirmatory run needs a clean tree, a frozen claim and confirmed probes; a verification run is bound to
exactly one confirmatory run. A Finding cites one run; a Verdict may not claim above its weakest Finding,
and a refuted probe cascades to the runs, Findings and Verdicts that depended on it. `release publish`
refuses an unverified pin, a local-only output, an unadjudicated claim, a drifted manifest and a README at
the wrong stage; `retire` refuses a single-copy pin and deletes nothing.

**The catalogue is derived.** One row per repository read from its own manifest, byte-identical when
deleted and rebuilt, `CATALOG.ID_CLASH` when two repositories claim one id with neither authoritative, and
an alias that resolves a citation naming a repository's former name.

**Research governance, not product governance.** A julian repository holds only `README.md` at the root;
all other markdown lives under `notes/`, and `init` refuses a tree holding `.david/` or
`docs/requirements/`.

**Known gaps at 0.1.0**, stated rather than hidden:

- R8.2 is `not_run`: a published Release outliving its repository on an artifact host needs a host, and
  nothing here proves that offline.
- The pilot study (card `t_9108b2c3`, PRD §13 item 16) has not run. It needs a real thesis, not a fixture.
- `attach` records tags but cannot remove one, and a later `attach` with a different set for a key has no
  stated meaning (S12).
- `notes/` is non-authoritative by design: findings there may report numbers, and nothing there is
  stage-checked. Only the root `README.md` is bound.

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

**Implemented since the design was frozen**

- **Schema-3 model and the single `tomlkit` seam.** `model.py` carries the eleven objects, their states
  and lifecycles; `manifest.py` is the only module importing `tomlkit`, writes atomically, preserves
  comments, reads run manifests with stdlib `tomllib`, and returns diagnostics instead of raising. An
  AST test keeps `tomlkit` out of every other module.
- **`res-v3` scaffold.** `init` in `--host github|hf|both`, `new` for every object kind, a hermetic
  `run.py` that runs on the interpreter a user already has (3.9 verified) and refuses a confirmatory
  run from a dirty tree. The scaffold writes `README.md` at the root and every other markdown under
  `notes/`, creates no `docs/`, and refuses a david workspace.
- **Hashing and the conformance fixture.** Streaming file and collection digests, canonical protocol
  and slice locks, the four-field claim fingerprint, and a checked-in concluded repository whose every
  digest the tests recompute from the bytes.
- **Pins.** `pin add|verify|gaps` with collections, named gaps, fidelity, format digests, parent
  lineage and a producer; a mismatch names the pin with both digests and both byte counts; invalidation
  walks the lineage transitively; remote reads go through an injected fetcher and never write.
- **Runs and the front page.** A run index that reports stale, dead, dirty-tree, claim-less and
  bad-verification runs; the staged README contract enforced on the root README alone (`notes/` is
  non-authoritative; a second `notes/README.md` is a doctor warning); handover freshness.
- **Claims and probes.** `freeze` requires statement, falsifier, decision and a protocol lock, commits
  the frozen body and anchors that commit; identical re-freeze is a no-op. A confirmed probe may be
  refuted later and the refutation cascades to the runs, Findings and Verdicts it gated.
- **Validation engine.** `evaluate(facts)` is pure and deterministic: the eight fail-closed rules of
  PRD §6.4, the cascades, and `RUN.NO_MANIFEST` for a run the index lists whose record is gone.
  `doctor` adds repository facts; `gate` answers a transition read-only.
- **CLI.** `init`, `new`, `freeze`, `probe`, `pin`, `run record|verify`, `check`, `doctor` and `gate`
  are wired. `run verify` records the link in the index and promotes the source run to `verified` — a
  run manifest is never rewritten.
- **Catalogue.** A deterministic index (`index.json`, `INDEX.md`) that reproduces byte-for-byte,
  duplicate ids reported without picking a winner, and adoption that refuses a product workspace.
- **RFAS corpus.** Nine features and nine specs behind the cards, requirements linked both ways, and
  ten of twenty criteria passed with a quoted test line and `file:line` as evidence.
- **Gates.** `david acceptance` runs only on PRs into `development`; the startup budget measures the
  fastest of five runs and skips when the interpreter itself is slow; the manifest shape allows a
  present-but-empty `fidelity` and an exploratory run with no claim.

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
