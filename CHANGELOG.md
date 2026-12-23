# Changelog

All notable changes to `py-julian`. Versions are `MAJOR.MINOR.PATCH`; the `RESEARCH.toml`
schema version is separate and is named in every entry that touches it.

## 0.3.0 — 2026-12-23

Authoring and lifecycle: every gap issue #55–#69 and the dataset-declaration gap are closed — 16 cards
(JUL-9 … JUL-23 and the GAP card), each with its RFAS criterion and evidence. `RESEARCH.toml` schema 3
is unchanged; one new optional manifest table (`[study] code`) and one new `[[release]]` key
(`superseded_by`).

### Features

**Release lifecycle**

- **R7.3 / S7 — `gate release` judges the prospective Release** (JUL-10, #65). `validate.prospective_release`
  plus one shared `validate.release_gate`; `gate release` and `release publish` refuse with the same
  blocker codes.
- **R7.2 / S14 — `new release` mints the id without a placeholder** (JUL-11, #63): no more
  `releases/<id>.json` draft blocking `release publish` with `RELEASE.IMMUTABLE`; the id is the next free
  from `[[release]]` ∪ `releases/*.json`.
- **R7.5 / S14 — `release supersede REL1 --by REL2`** and the **`RELEASE.README_DRIFT`** warning
  (JUL-19, #68): the manifest entry becomes `state = superseded`, `superseded_by = REL2`, both artifacts
  stay byte-identical, and a superseded id is never republished.
- **R7.1 / R11 — a dataset pin's derived remote satisfies the release gate** (JUL-9, #62):
  `pins.remote_for` is the one derivation the verify path and the gate both read.
- **R7.4 / S14 — `julian handover touch [--against ID]`** (JUL-13, #67): writes `[handover] updated` as a
  UTC instant and `fresh_against` = the latest Release, creating the table when absent;
  `HANDOVER.UNKNOWN_RELEASE` refuses an undeclared `--against`.

**Pins and datasets**

- **R3.3 / R3.4 / S4 — `pin add --replace`** (JUL-12, #64): re-records an existing pin in place (position
  and comments kept, fields re-derived, `verified`/`replicated` reset, `PIN.REPLACED`, citing runs named
  `PIN.RUN_CITED`); a pin a published Release snapshotted is `PIN.RELEASED`.
- **R3.5 / S4 — gaps and incomplete pins** (JUL-18, #58): `pin add --incomplete`, `pin add --gaps <file>`,
  `pin gaps NAME --record <file>` (no re-hash) and the `PIN.SOURCE_INCOMPLETE` warning when a
  `complete = true` pin has a member manifest declaring gaps.
- **R13.7 / S18 — `pin verify --remote --revision <sha>`** (JUL-17, #57): reads at the named revision for
  the call only; the `PIN.REMOTE_UNVERIFIABLE` hint names `--revision` and the dataset route.
- **R13.8 / S18 — `pin verify --remote` retries transient reads** (JUL-20, #69): transport errors and
  HTTP 408/429/5xx retried up to `--retries N` (default 2) with doubling backoff; definitive statuses
  never retried.
- **R11.5 / R12.7 / S16 / S17 — `julian dataset add`** (GAP card `t_b0300e81`): writes a `[[dataset]]`
  entry through the manifest validators; `data adopt` refuses a directory that cannot satisfy the pins
  with `DS.ADOPT`; S16/S17 state the pin-path convention.

**Claims, findings, verdicts**

- **R2.3 / S5 — a Claim's manifest identity is `(id, rev)`** (JUL-14, #55): rev 1 and rev 2 coexist;
  the same id at the same rev is `MANIFEST.DUPLICATE`; claim lookups resolve the revision a reference
  names.
- **R2.4 / S5 — claim revisions** (JUL-15, #56): `new claim --rev C1@rev2 [--supersedes C1@rev1]`,
  `claim supersede C1@rev1` (state only, anchor kept), `claim diff C1@rev1 C1@rev2`.
- **R5.3 / R6.3 — finding and verdict authoring** (JUL-16, #66): `new finding --run/--claim/--tier`,
  `new verdict --claim/--findings/--outcome/--tier`, `verdict accept V1 --outcome refute` with a typed
  outcome (`accept|refute|inconclusive`), and the `check` refusals `FINDING.TODO`, `VERDICT.TODO`,
  `VERDICT.NON_CLAIMS`, `VERDICT.OUTCOME`.

**Study hygiene**

- **R4.3 / PRD §9 — `julian run hash [--slice FILE] [--outputs PATH]`** (JUL-21, #59): prints
  `code_rev` / `tree` / `slice_sha256` / `outputs_sha256` and writes nothing; `run record` refuses a
  misplaced run directory (`RUN.LAYOUT`).
- **R10.3 / S7 — `doctor` honours `.gitignore` and `[study] code`** (JUL-22, #60): gitignored paths and
  the conventional `src/`, `tests/`, `fixtures/` roots are not `DOCTOR.UNMANAGED`; `docs/` and `.david/`
  stay boundary violations.
- **R4.4 / S6 — `julian readme [--stage STAGE] [--write]`** (JUL-23, #61): renders the README section
  skeleton for a thesis stage and keeps an existing front-matter block.

### Issues closed

#55, #56, #57, #58, #59, #60, #61, #62, #63, #64, #65, #66, #67, #68, #69, and the dataset-declaration
gap (`t_b0300e81`, no issue).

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

## 0.2.0 — 2026-12-11

Dataset separation: a study declares the repositories it reads from, verifies a recorded remote at
its commit, and only `data fetch` moves bytes. First tagged release.

### Features

- **F16 / R11 / S16 — datasets declared by identity.** `RESEARCH.toml` gains `[[dataset]]` (`id`,
  `repo`, `role`, `revision`, `visibility`) and every pin resolves against exactly one of them; the
  study itself is the implicit `self` dataset, so nothing has to be rewritten to upgrade. `DS.*`
  findings name the pin and the id.
- **F17 / R12 / S17 — local resolution and the absence severity model.** Bytes resolve by identity
  (adoption → data home → sibling), never by an absolute path in the manifest. `PIN.LOCAL_ABSENT` is
  a warning under `check`/`doctor`/`data status` and an error where a run needs the bytes;
  `DS.MULTIPLE_ROOTS` names the root that won.
- **F18 / R13 / S18 — remote verification and the verified write-back.** `pin verify --remote` reads
  the remote **at the recorded revision** — one read for a single file, a member listing for a
  collection — and writes `replicated` + `verified` through the atomic dump only on a match. A
  mismatch, `401`/`403`/`404`, a served LFS pointer or absent local bytes write nothing. The token is
  header-only, dropped on a cross-host redirect and never in a hint.
- **F19 / R14 / S19 — explicit, pull-only materialisation.** `data fetch` is the only verb in the
  product that moves bytes: offline preflight with a disk guard, consent (standing grant / `--yes` /
  interactive `[y/N]`), one downloader run into `.partial-<pid>-<rand>/`, digests verified there,
  atomic landing, read-only bytes, and a mismatch leaves the staging directory named rather than
  deleted. The study tree is byte-identical afterwards.
- **F20 / R15 / S20 — the dataset repository scaffold.** `data init` renders the dataset card with
  one config per pin, `.gitattributes` for the suffixes the pins actually record,
  `data/<pin>/MANIFEST.json` pre-filled from the study, and `COLUMNS.md` — text only, no remote, no
  git, no network. `--refresh` re-renders julian's files at a re-pointed revision and never touches
  `COLUMNS.md` or a member.
- **F21 / R16 / S21 (in progress) — derived datasets.** `role = "derived"` carries `derived_from` +
  `producer`, gated by `DS.PRODUCER` / `DS.PROVENANCE` / `DS.CYCLE`; invalidation rides the existing
  parent walk and names the consuming run (`CASCADE.PIN_RUN`).

### Fixes

- `f910d44` — the rendered dataset card never closed its metadata block, so the Hub read no card at
  all (`cardData: null`); the licence placeholder was also rejected by the Hub. Found by dogfooding
  on a real private dataset; the card is now closed, `license_name` is a valid slug, and
  `size_categories` is omitted rather than emitted with an invalid value.
- `72da34a` — `data init --refresh`, closing the stale-revision defect (#50).

### In scope, not yet landed

- **R16.5 — refuted-probe transitivity.** A refuted probe on a parent pin does not yet block a run
  that consumed a *derived* pin; making it transitive changes rule 5 for every study. Card
  `t_053b0f17`, issue-tracked separately.

### Known issues at cut

- **#48 — no verb writes a `[[dataset]]` declaration.** The declaration is hand-edited today. Filed,
  not in this release.
- **#49 — `data adopt` accepts any directory.** A wrong root surfaces as `PIN.LOCAL_ABSENT` on the
  next verification rather than at adoption. Filed, not in this release.
- **R16.5 deferred** (above): `F21` therefore stays `in_progress`, not `shipped`.
- **The 0.1.0 release was never tagged.** `v0.2.0` is the first tag in this repository; the 0.1.0
  entry below is the historical record, not a tag.

### Gates

`uv run pytest` 628 passed / 3 skipped · `david validate` 60 files, 0 problems · `david check`
0 errors, 0 warnings · `david gate --phase 0.2.0` reports one finding (R16.5, deferred above) ·
`pytest` + `david acceptance` green on the `development → main` release PR.

### The engine since 0.1.0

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
