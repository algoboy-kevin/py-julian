# py-julian Tech-Lead Plan (PRD v3)

## Decisions on PRD Ambiguities

- **Remote deletion (§16 Q1/G5):** Rely on read-only remote archival plus `releases/<id>.json`; defer any ledger post-1.0.
- **Authorship independence (§16 Q2–Q4/F4):** Record author, reviewer, verifier, and acceptor IDs without blocking same-identity actors in v1.0.
- **ID collisions (§16 Q5/H2):** Mint `RES-XXX` locally; `catalog` errors on duplicates and marks neither authoritative.
- **Probe expiry (§16 Q6/A5):** Expired probes block new confirmatory/verification runs (exit 2) while leaving past runs valid.
- **README length (§16 Q7/J6):** `check` enforces staged sections with no line cap; `doctor` warns above 250 lines.
- **Claim withdrawal (C5):** Withdrawing an adjudicated Claim marks its Verdict `superseded` and excludes it from conclusion gates.
- **Staleness & size (D4/I5):** `doctor` warns on `running` runs >24 h and unpinned trees >50 MB (flag-overridable).
- **Remote pin reads (NF3/B2/K4):** Stream SHA-256 via stdlib `urllib.request` behind a pluggable fetcher; deps stay `click` and `tomlkit`.
- **Storage boundary:** Structured state for all 11 objects lives in `RESEARCH.toml`; immutable `runs/<id>/manifest.toml` and prose (`README.md`, `HANDOVER.md`, `docs/`) are referenced by path+digest.
- **Scaffold alignment (§8–§9):** Bump `SCHEMA = 3`/`res-v3`, drop `sync`, `attach --push`, and transport copy, and declare closed v3 stubs exiting 2 with card IDs.

## 1. Architecture

### Package Layout (`src/julian/`)

- `__init__.py` — `__version__`, `SCHEMA = 3`, `TEMPLATE_VERSION = "res-v3"`; stdlib only.
- `__main__.py` — `python -m julian` shim to `cli.main`.
- `model.py` — Stdlib dataclasses, enums, 11-object lifecycles, and `Diagnostic`/`Severity`/`ExitCode`.
- `manifest.py` — Sole `tomlkit` seam: loads `RESEARCH.toml` and writes atomic comment-preserving updates.
- `hashing.py` — Stdlib SHA-256 digests for files, sorted collection manifests, locks, and slices.
- `gitops.py` — Local `git` adapter (init, HEAD, clean tree, freeze tags); never touches remotes.
- `readme.py` — Staged `README.md` parser (sections, Verdict citations, abstract) and `HANDOVER.md` freshness check.
- `templates.py` — Hermetic `res-v3` scaffold (`github|hf|both`), standalone `run.py`, `init`, `new`, `attach`, `alias`.
- `pins.py` — `pin add|verify|gaps`, collection/parent lineage traversal, and read-only remote verification.
- `claims.py` — Idempotent `freeze` (protocol lock + tag anchor) and append-only `probe confirm|refute`.
- `runs.py` — Run discovery, `tomllib` manifest indexing, `run record|verify`, and stale-run checks.
- `validate.py` — Pure engine for all 8 fail-closed rules, invalidation cascades, `check`, `doctor`, `gate`.
- `release.py` — `release publish`, `retire`, `reopen`, and immutable local release artifact writer.
- `catalog.py` — Seed registry I/O, non-synthesising `adopt --scan`, deterministic `INDEX.md`/`index.json`, collision check.
- `cli.py` — Click surface and adapters; top-level `click` + stdlib only; lazy handler imports.

### Seams, Flow & Diagnostic Model

Seven seams isolate rules from I/O: **manifest** (`manifest.py`), **hashing/pins** (`hashing.py`, `pins.py`), **run index** (`runs.py`), **validation** (`validate.py`, `readme.py`), **templates** (`templates.py`), **registry+catalogue** (`catalog.py`), and **CLI/git adapters** (`cli.py`, `gitops.py`, `claims.py`, `release.py`).

Flow: `cli.py` parses flags and lazy-imports the handler → loads `RESEARCH.toml` via `manifest.py` plus read-only facts (`hashing`, `runs`, `readme`, `gitops`) → read verbs emit text/`--json`; write verbs run pre-flight validation, aborting with exit 2 before touching disk on any `ERROR`, else commit atomically (`os.replace`) and exit 0.

Validation returns immutable `Diagnostic(code, severity, subject, message, hint)` values (distinct from research `Finding`). Codes are namespaced (`PIN.MISMATCH`, `CLAIM.ANCHOR_DRIFT`, `PROBE.REFUTED`, `README.STAGE_MISSING`); `subject` names the anchor/object ID, never a bare path. Exits: `0` clean (warnings never fail), `2` any `ERROR`, gate refusal, corrupt manifest, or stub, `1` crash. Returning values lets `check`/`doctor`/`gate` collect all findings and cascades in one deterministic pass and share logic with write-verb gates.

### `tomlkit` Boundary, 120 ms Budget & Anti-Cycle DAG

Only `manifest.py` imports `tomlkit`; `TOMLDocument` never escapes it, and read-only run manifests use stdlib `tomllib`. Keeping `cli.py` and `__init__.py` to `click` + stdlib with lazy command imports holds `julian --help` `<120 ms` median with zero heavy imports.

**Dependency DAG (downward only):** `T0` (`__init__`, `model`) ← `T1` (`hashing`, `gitops`, `readme`) ← `T2` (`manifest`) ← `T3` (`templates`, `pins`, `claims`, `runs`) ← `T4` (`validate`) ← `T5` (`release`, `catalog`) ← `T6` (`cli`, `__main__`). A CI AST test rejects cycles and stray `tomlkit` imports.

## 2. Test Strategy

1. **Unit (`tests/unit/`):** Pure tests on `model`, `hashing`, `manifest` comment round-trips, `readme` stages, `runs` indexing, and `validate` cascades (Probe refutation, parent Pin corruption, bug vs cosmetic Run supersession, tier monotonicity, ablations).
2. **Golden conformance fixture (`tests/fixtures/conformance_repo/` + `readme_stages/`):** Checked-in readable repo doubling as documentation. Tests copy it to `tmp_path`, attach git freeze tags, and mutate one field per negative rule:
   - **Thesis:** `RES-001` (`conformance-study`), `schema = 3`, `res-v3`, `host.mode = "both"`, concluded.
   - **Probes:** `P1` (`confirmed` on `raw_ticks`); `P2` (`refuted` on `legacy_feed`, with dependent `R_INV_1`/`F_INV_1` already `invalidated` so base `check` passes while showing append-only refutation).
   - **Pins & Dependency:** `raw_ticks` (collection under `data/raw_ticks/`, `complete = false` with named gap, archive+working `formats`, `verified = true`), `derived_bars` (`parents = ["raw_ticks"]`, `producer = "run:R_CONF_1"`, `verified = true`), and engine `[[requires]]` `D1`.
   - **Runs:** `R_EXP_1` (`exploratory`), `R_CONF_1` (`confirmatory`, clean tree, slice digest, `verified`), `R_VER_1` (`verification`, 1:1 to `R_CONF_1`, zero discrepancies).
   - **Claim, Finding, Verdict, Release:** `C1@rev1` (`adjudicated`, falsifier, decision, `protocol` digest, tag `freeze/res-001/C1/rev1`); `F1` (`attested`, `R_CONF_1`, tier `proxy`, non-zero count, exclusions, durable output digest); `V1` (`accepted`, `F1`, tier `proxy`, `does_not_establish`); `r1` (`published`, `C1@rev1`, `R_CONF_1` manifest digest, verified pins, durable outputs, `README.md` digest).
   - **Handover & READMEs:** Fresh `HANDOVER.md` (`fresh_against = "r1"`), `overlays/stale_handover.toml` (stale after newer run), and `readme_stages/{exploring,active,concluded,retired}.md`.
3. **CLI contract (`tests/contract/`):** Click `CliRunner` + subprocess matrix covering all `A1`–`K6` cases, asserting exit codes, `--json` codes, and anchor/ID subjects.
4. **CI budget (`tests/test_cli.py`, `tests/test_budget.py`):** Import guard, dep allowlist (`click`, `tomlkit`), `<120 ms` cold start, AST DAG check, closed-surface check.

**Non-fixture rules:** Dirty trees, tag tamper, and manifest edits (`C1`, `D2`, `I2`, `I3`) use ephemeral `tmp_path` git repos; remote verify/outages (`B2`, `K4`) use local `127.0.0.1` HTTP or fake fetchers; staleness/size (`D4`, `I5`) inject clocks/sizes; catalogue rebuilds and collisions (`H1`–`H3`, `H5`) use multi-repo temp workspaces.

## 3. Feature Slices (Epics)

- **E1: Foundation & CLI Surface** (`R10`, §5/§8/§9/§12) — *Done:* Schema 3 model, `Diagnostic`, `tomlkit` seam, closed v3 stubs, startup/DAG guards. *Excludes:* Verb bodies beyond `version`, templates, network.
- **E2: Scaffolding & Local Metadata** (`R1`, `R10`, §2.1/§7/§9) — *Done:* Hermetic `res-v3`, `init --host github|hf|both`, `new <kind>` (10 kinds), local `attach`. *Excludes:* Remote creation, push/pull/LFS.
- **E3: Claims, Freezes & Probes** (`R2`, §6.3/§6.5/§9) — *Done:* Idempotent `freeze` (protocol lock + tag anchor); `probe confirm|refute` with expiry and append-only refutation. *Excludes:* Run execution.
- **E4: Pins, Lineage & Dependencies** (`R3`, §6.6/§9/§10) — *Done:* Single/collection `pin add|verify|gaps`, format digests, acyclic parents, read-only remote verify, Dependencies. *Excludes:* Byte transport.
- **E5: Runs, README & Validation** (`R4`–`R6`, `R10`, §6.3–§6.4/§7/§9) — *Done:* `run record|verify`, staged `README.md` + `HANDOVER.md`, `check`, `doctor`, `gate`. *Excludes:* Launching runs, generating Findings.
- **E6: Releases, Retirement & Reopen** (`R7`, `R8`, §6.3/§7/§9/§10) — *Done:* `release publish`, `retire --reason`, `reopen`, retraction cascade. *Excludes:* Remote APIs, ledger.
- **E7: Catalogue, Adoption & Pilot** (`R1`, `R9`, §11/§13) — *Done:* Byte-identical `catalog` with collision errors, non-synthesising `adopt --scan`, `alias`, pilot adoption. *Excludes:* Authored index, central DB.

## 4. Task Graph

|ID|Title|Epic|Dep|Cases|Owned Files|Acceptance (CLI/Test)|Sz|Risk|Par|
|---|---|---|---|---|---|---|---|---|---|
|T1|Model & `tomlkit` seam|E1|—|I6|`__init__.py`,`model.py`,`manifest.py`,`test_manifest.py`|Schema 3 manifest preserves comments on round-trip; bad shapes emit `Diagnostic`s.|M|med|yes|
|T2|Closed v3 CLI & budgets|E1|—|K3,K6|`cli.py`,`test_cli.py`,`test_budget.py`|`--help` <120 ms (`click`+stdlib); `sync` exits 2; stubs name cards.|S|low|yes|
|T3|Hermetic `res-v3`, `init`, `new`|E2|T1,T2|C6,K1–K2|`templates.py`,`gitops.py`,`cli.py`,`test_init_new.py`|`init --host github|hf|both` differs only in `[host]`/card; `new` spawns 10 kinds.|M|med|yes|
|T4|Hashing & golden fixture|E4|T1|B1,B7–B8|`hashing.py`,`fixtures/conformance_repo/`,`fixtures/readme_stages/`,`test_hashing.py`|File/collection/protocol/slice SHA-256 tests pass; fixture loads via `manifest.py`.|M|low|yes|
|T5|`pin add|verify|gaps` & lineage|E4|T3,T4|B1–B2,B4–B8,K4|`pins.py`,`cli.py`,`test_pins.py`|Single/collection/derived pins verify locally+mock HTTP; mismatch/outage exits 2.|M|med|yes|
|T6|Run index & README/Handover|E5|T1,T4|D3–D4,D6–D7,J1–J6|`runs.py`,`readme.py`,`test_runs.py`,`test_readme.py`|All 4 stage fixtures pass; premature sections, uncited results, stale handovers/runs fail.|M|med|yes|
|T7|Claims `freeze` & `probe`|E3|T3,T5|A1–A6,C1–C5|`claims.py`,`cli.py`,`test_claims_probes.py`|`freeze` requires falsifier+decision+protocol with idempotent tag; `probe refute` appends.|M|high|yes|
|T8|8-rule `validate.py` engine|E5|T1,T4,T6|A1–A6,B3–B5,B9,C1,C4–C5,D1–D5,D7,E1–F5,I2–I3|`validate.py`,`test_validate.py`|Golden fixture emits 0 errors; mutations trigger exact `Diagnostic` codes across cascades.|M|high|yes|
|T9|Wire `run`,`check`,`doctor`,`gate`|E5|T7,T8|A1–F5,I1,I3,I5,J1–J6|`runs.py`,`cli.py`,`test_check_doctor.py`|`init` exits 0 on `check`; dirty confirmatory exits 2; `--json` matches cases.|M|med|yes|
|T10|Catalogue & `adopt` engine|E7|T1,T3,T8|H1–H3,H5|`catalog.py`,`test_catalog.py`|Delete+rebuild byte-identical; duplicate IDs error; `adopt` invents 0 Claims.|M|low|yes|
|T11|`release publish`,`retire`,`reopen`|E6|T9|G1–G7,I2,I4,J1,J5|`release.py`,`cli.py`,`test_release_retire.py`|Blocks unverified pins, local outputs, bad README stage, single-copy retire; `reopen` works.|M|high|yes|
|T12|A–F/I–K matrix & docs sync|E5|T9|A1–F5,I1–K6|`test_use_cases_matrix.py`,`Makefile`,`AGENTS.md`|CLI matrix passes A1–F5 & I1–K6; `make check` enforces <120 ms; `AGENTS.md` drops `sync`.|S|low|yes|
|T13|Local `attach` & HF card|E2|T3,T11|J7,K3|`templates.py`,`cli.py`,`test_attach.py`|`attach` writes manifest tags and HF YAML front matter offline; no `--push`.|S|low|no|
|T14|Wire `catalog`,`adopt`,`alias`|E7|T10,T13|G5,H1–H5,K5|`cli.py`,`test_catalog_adopt.py`|H1–H5 and K5 pass via CLI; zero `_scaffold` stubs remain in `cli.py`.|S|low|no|
|T15|Pilot adoption & §13 suite|E7|T12,T14|PRD §13 #1–#16|`test_pilot_acceptance.py`,`docs/requirements/`|Real-study E2E passes all 16 PRD §13 criteria; `pytest` and `david check` exit 0.|M|med|no|

## 5. Waves

Max 2 concurrent workers (8-core Mac), strictly disjoint files per wave (at most one edits `cli.py`), green CI (`pytest` + `david check`), no fake stubs.

- **Wave 1 (`T1`||`T2`):** Lock Schema 3 model, `tomlkit` seam, closed v3 stubs, and startup/DAG guards.
- **Wave 2 (`T3`||`T4`):** Ship hermetic `init`/`new` in both host modes plus hashing and golden fixture.
- **Wave 3 (`T5`||`T6`):** Ship `pin add|verify|gaps` alongside pure `runs` and staged `readme` parsers.
- **Wave 4 (`T7`||`T8`):** Ship `freeze` and `probe` alongside the pure 8-rule `validate.py` engine.
- **Wave 5 (`T9`||`T10`):** Ship `run`, `check`, `doctor`, and `gate` alongside `catalog.py`.
- **Wave 6 (`T11`||`T12`):** Ship `release publish`, `retire`, and `reopen` alongside the A–F/I–K matrix and docs sync.
- **Wave 7 (`T13`):** Ship local-only `attach` (manifest tags + HF dataset card).
- **Wave 8 (`T14`):** Wire `catalog`, `adopt`, and `alias`, removing all remaining stubs.
- **Wave 9 (`T15`):** Run pilot adoption and verify all 16 PRD §13 criteria and `david` checks.

## 6. Kanban Cards

- **W1 `[W1-A] Schema 3 model & tomlkit manifest`** (`T1`, replaces `t_c0f6d653` pt 1): *Scope:* `SCHEMA=3`/`res-v3`, `model.py`, `manifest.py`. *Accept:* Comment round-trip & `Diagnostic` unit tests pass. *Out:* CLI, hashing, validation.
- **W1 `[W1-B] Closed v3 CLI & budget guards`** (`T2`, replaces `t_c0f6d653` pt 2): *Scope:* PRD §9 stubs in `cli.py`, drop `sync`/`--push`, `<120 ms`/import/DAG tests. *Accept:* Budget/DAG tests pass; `sync` exits 2. *Out:* Verb bodies.
- **W2 `[W2-A] Hermetic res-v3 templates, init & new`** (`T3`, continues `t_fdf8b320`): *Scope:* `templates.py`, `gitops.py`, `init --host github|hf|both`, `new <kind>`. *Accept:* Host modes differ only in `[host]`/card; `run.py` runs standalone. *Out:* Remotes, `attach`.
- **W2 `[W2-B] Hashing & golden fixture`** (`T4`, split `t_42c282bf`): *Scope:* `hashing.py`, `conformance_repo/`, `readme_stages/`. *Accept:* SHA-256 tests pass; fixture parses via `manifest.py`. *Out:* Network, validation.
- **W3 `[W3-A] Dataset pins & lineage`** (`T5`, split `t_42c282bf`): *Scope:* `pins.py`, `pin add|verify|gaps`, stdlib HTTP verify. *Accept:* Mismatch/outage exits 2 naming pin; parent drift flags children. *Out:* Byte transport.
- **W3 `[W3-B] Run indexer & README/Handover`** (`T6`, split `t_42c282bf`): *Scope:* `runs.py` (`tomllib`, staleness), `readme.py` (4 stages, Handover). *Accept:* 4 stage fixtures pass; premature sections/stale handovers fail. *Out:* CLI wiring.
- **W4 `[W4-A] Claim freeze & probe`** (`T7`, split `t_42c282bf`): *Scope:* `claims.py`, idempotent `freeze` (protocol+tag), `probe confirm|refute`. *Accept:* Missing protocol exits 2; re-freeze idempotent; refutation appends. *Out:* `check`.
- **W4 `[W4-B] Pure 8-rule validation engine`** (`T8`, split `t_42c282bf`): *Scope:* `validate.py` (8 rules, cascades, `doctor`, `gate`). *Accept:* Fixture clean; mutations emit exact codes. *Out:* CLI, writes. *Long-run:* Highest rule density; one mutation per test.
- **W5 `[W5-A] Wire run, check, doctor & gate`** (`T9`, completes `t_42c282bf`): *Scope:* `runs.py` writes + `run`, `check`, `doctor`, `gate` (`--json`). *Accept:* `init` exits 0 on `check`; dirty confirmatory exits 2; A–F/I–J pass. *Out:* Release, catalog.
- **W5 `[W5-B] Derived catalogue & adopt engine`** (`T10`, split `t_e429eef2` pt 1): *Scope:* `catalog.py` (seed, deterministic index, collisions, `adopt`). *Accept:* Rebuild byte-identical; duplicates error; 0 synthetic Claims. *Out:* CLI.
- **W6 `[W6-A] Release publish, retire & reopen`** (`T11`, re-scopes `t_a1a503f9`): *Scope:* `release.py` + `release publish`, `retire`, `reopen` (`gate` in W5-A). *Accept:* Blocks unverified pins, local outputs, bad README stage, single-copy retire; `reopen` works. *Out:* Remote APIs. *Long-run:* Couples tags, digests, README snapshots.
- **W6 `[W6-B] A–F/I–K matrix & docs sync`** (`T12`, QA card): *Scope:* A1–F5/I1–K6 CLI matrix, `<120 ms` smoke, drop `sync`/`--push` in `AGENTS.md`. *Accept:* `make check` and matrix pass. *Out:* `src/julian/`.
- **W7 `[W7] Local attach metadata & HF card`** (`T13`, re-scopes `t_c1f9a7f5` — `sync` dropped): *Scope:* Local `attach` in `templates.py` + `cli.py`. *Accept:* Writes manifest tags and HF front matter offline; no `--push`/`sync`. *Out:* Network writes.
- **W8 `[W8] Wire catalog, adopt & alias CLI`** (`T14`, completes `t_e429eef2`): *Scope:* Wire `catalog`, `adopt --scan`, `alias` + H1–H5/K5 tests. *Accept:* H1–H5/K5 pass; zero `_scaffold` stubs left. *Out:* Hosted index.
- **W9 `[W9] Pilot adoption & PRD §13`** (`T15`, completes `t_a36129df`): *Scope:* Real-study E2E suite and `david` evidence (`R1`–`R10`). *Accept:* All 16 PRD §13 criteria, `pytest`, and `david check` exit 0. *Out:* Post-1.0 ledger/identity.

## 7. Sequencing Risks

1. **`validate.py` cascades (`T8`):** Transitive invalidation (Probe→Run→Finding→Verdict→Release, parent→child Pins) can become order-dependent. *Early signal:* Multi-pass hacks or order-sensitive `A1`/`B5`/`E4`/`G3` tests.
2. **`tomlkit` round-trips (`T1`→`T3`/`T5`):** Appending `[[data]]`/`[[run]]` or inline tables can drop comments. *Early signal:* Regex patching instead of `tomlkit` AST ops.
3. **Startup creep (`T2`→`T5`/`T9`):** Transitive top-level imports of `tomlkit` or `urllib.request` push `--help` past 120 ms. *Early signal:* `test_budget.py` median >80 ms or import-guard failure.

## 8. First Wave, Concretely

Launch two parallel branches off `development`:

- **Worker 1 (`T1`):** Bump `__init__.py` (`SCHEMA = 3`, `res-v3`); implement `model.py` (11 objects + `Diagnostic`), `manifest.py` (sole `tomlkit` seam, atomic writes), and `tests/unit/test_manifest.py`.
- **Worker 2 (`T2`):** Declare closed PRD §9 verbs in `cli.py` exiting 2 with Wave 2–8 cards, drop `attach --push` and transport copy, and add `tests/test_budget.py` (imports, `<120 ms`, AST DAG).

**Measurable Wave 1 Done:**
- `uv run pytest` and `david validate && david check && david doctor` exit `0`.
- `julian --help` lists all v3 verbs, excludes `tomlkit`, and runs `<120 ms` median (5 runs).
- Non-`version` verbs exit `2` naming their card; `julian sync` exits `2` citing out-of-scope transport.
- Commented Schema 3 `RESEARCH.toml` round-trips via `manifest.py` preserving comments and key order.

---

## Owner amendments (2026-12-07, after T4 review round)

1. The tech-lead plan's T3 gains a rule the PRD did not have when this plan was written:

**The david boundary (PRD §2.3, decision 24).** A research repository is never a david workspace.
`init` refuses a target containing `.david/` or `docs/requirements/` (exit 2, naming the boundary), and
julian never writes `.david/`, `docs/requirements/`, `docs/supporting/` or `AGENTS.md`. T3 therefore
carries one extra acceptance line and T8's `doctor` reports a `.david/` directory as a boundary
violation. Why: `.david/` and julian's `DOC1` share an id space, both claim `README.md` as a front page,
and `david doctor` reports a julian-shaped scaffold as an unmanaged document (measured on a scratch
repo) — two tools, one tree, two contradictory verdicts.

2. **Research prose lives under `notes/`, never `docs/`** (owner ruling, 2026-12-07; PRD §2.3, §7,
   decision 25). The T3 template writes `notes/thesis.md` and `notes/HANDOVER.md`, not
   `docs/thesis.md` and a root `HANDOVER.md`; the T4 fixture carries `notes/finding-f1.md`; the
   scaffold creates no `docs/` directory at all. `README.md` is the sole root markdown, because
   GitHub renders it and a HuggingFace dataset card must be the root README. Why: `docs/` is david's
   namespace, so the two tools differ in directory convention as well as in object model.
