---
id: DOC1
title: "py-julian PRD"
kind: prd
summary: "One thesis, one repository: julian enforces research repo identity, metadata, transport and lifecycle so a study's claim, evidence and data survive the workspace that produced them."
state: current
links: []
body: ""
---

# PRD: py-julian (v0.1)

Owner: Kevin. Reviewed: pins under 0.1.0 scaffold; open questions in §13 are the agenda for the
expert consultation round.

## 1. Why this product exists now {#why}

Three failures happened before this PRD was written, and each one is measurable.

**A research asset died with its workspace.** The `marbles-towhee` study (wallet quoting policy,
far-fill profitability, requote deadband) lived in `alpha-lab`. That workspace was retired; the
`FINDINGS.md` and a 1.04 GB WebSocket capture went with it. Nothing was migrated: `grep -r marbles
quantlab/` returns zero hits, while the skill that documents the method still cites
`alpha-lab hyperliquid/marbles-towhee (FINDINGS.md)` as its worked example. The numbers from that
study are still quoted in sessions today, hand-carried from chat summaries, and cannot be
re-derived.

**One study spread across three repositories with no identity.** The same investigation produced
six or more ad-hoc captures and analyses across `alpha-lab`, `quant-research` and `py-hftbt`, each
with its own `analyze.py`, no shared manifest, no registered data pin, and no record of which run
produced which table.

**The shared platform is the weight.** `quantlab` runs five studies on one moving runtime. Every
study pays for the platform's dependencies (`polars`, `duckdb`, `typer`, `huggingface-hub`) and any
platform change risks all five. Measured: `quantlab --help` takes **304 ms** on this machine,
against **13 ms** for `david` (Go) and **52 ms** for a bare Python interpreter — the CLI is paying
for imports it does not use.

`david` already solved the sibling problem for product documents: files in the repo, a config, a
frozen `AGENTS.md` block, verbs that validate instead of describing. `julian` is that same shape
applied to research, with a different object: not a feature, a **thesis with pinned evidence**.

## 2. What this product is {#what}

A CLI (`julian`) that manages **one research thesis per repository**. It is project-agnostic and
holds no domain knowledge: it never imports an analysis library, never reads a price, never runs a
backtest.

| julian owns | the repository owns |
|---|---|
| identity (`RES-XXX`, slug, title) | code and its dependencies |
| `RESEARCH.toml` — the only manifest | `pyproject.toml`, `uv.lock`, the environment |
| the run-manifest **schema** (validated, not produced) | the script that writes a run |
| thesis freeze, hashes, replication state | the data itself |
| templates and their version | the content built from them |
| the catalogue across repositories | analysis |
| lifecycle states and their gates | when the work is actually done |

**Hosting is split.** Code and documents live on GitHub (private or public). Artifacts above a
small threshold live on a HuggingFace dataset repository, pinned by sha256 in the manifest. A
thesis may live on HF alone when it is data-and-notebook only; HF is a git remote either way.

## 3. Who uses it {#who}

1. **The owner**, who starts a thesis and reads the catalogue.
2. **A dispatched agent worker**, who is the real subject of enforcement. Every rule below exists
   because an agent in a fresh context will otherwise scaffold by hand, invent a run directory, or
   quote a number it did not compute. The tool's teeth are for the agent, not for the owner.

## 4. Non-goals {#non-goals}

- **Not a run framework.** No dispatcher, no entrypoint registry, no artifact writer. The scaffold
  copies a ~40-line `run.py` into each repo; bugfixes stop propagating, and that is the price of
  hermeticity.
- **Not a data catalogue.** It records pins and hashes and where the bytes live. Acquisition,
  transforms and formats belong to the data tools that already exist.
- **Not an analysis library.** No polars, no duckdb, no arrow, no scipy.
- **Not a second store.** No database of truth. The catalogue is derived from repositories; delete
  it and rebuild it byte-identically.
- **Not a monorepo.** It never collects studies into one tree. Cross-repo links are pins, not
  directories.

## 5. Principles {#principles}

1. **Validate conventions; never implement them.** If julian starts computing, it becomes the
   heavy platform this PRD exists to escape.
2. **Derived, never authored.** The catalogue is rebuildable from the repositories alone.
3. **Hermetic repositories.** A repo pins `template` and `tool`, reads only its own code, and must
   still run when julian is uninstalled.
4. **Fail closed, exit 2.** A finding is an error the caller cannot ignore; a warning never fails a
   build.
5. **The author's comments survive.** Every write to `RESEARCH.toml` goes through `tomlkit`.
6. **No network at rest.** Read verbs work offline. Anything remote is an explicit flag (`--push`,
   `sync`) or its own verb.
7. **The CLI stays cheap.** Nothing heavy at module level; `tests/test_cli.py` asserts the import
   set, not just the wall clock.
8. **A claim is frozen once, then superseded.** Never rewritten in place.

## 6. The manifest — `RESEARCH.toml` schema 1 {#schema}

One file per repository, at its root. Annotated:

```toml
schema  = 1                     # julian reads exactly this version
id      = "RES-012"             # RES-<3+ digits>, assigned once, never reused
slug    = "marbles-towhee"      # kebab-case; the repo name is <id>-<slug>
title   = "Marbles-Towhee quoting policy"
status  = "running"             # draft|planned|running|reviewed|closed|retired
evidence = "live"               # description|proxy|simulation|live
template = "res-v1"             # the scaffold this repo was stamped with
tool     = "julian 0.1.0"       # the tool version that last wrote it
created  = "2026-12-07"

[host]                          # where the repo and its bytes live
code = "github:owner/res-012-marbles-towhee"
data = "hf:owner/res-012-marbles-towhee"

[thesis]                        # the frozen claim
frozen = true
sha256 = "<64 hex of thesis.md at freeze time>"

[[data]]                        # one entry per pinned input or artifact
name       = "cap2_20261016"
sha256     = "<64 hex>"
bytes      = 1043000000
rows       = 4470000000         # optional; parquet/table row count
replicated = true               # bytes exist on `remote`
remote     = "hf:owner/res-012-marbles-towhee/data/cap2.jsonl"

[[requires]]                    # cross-repo dependency, pinned
repo     = "github:owner/quant-research"
rev      = "a1b2c3d"
artifact = "src/quant_research/hl_forensics/ticks.py"
sha256   = "<64 hex>"

[tags]                          # catalogue facets, mirrored to remotes
venue  = ["hyperliquid", "hip3"]
asset  = ["equity", "semis"]
method = ["market-making"]
```

Rules the validator enforces: id and slug shapes; `status` and `evidence` in their enums; every
pin has a 64-hex sha256 and non-negative `bytes`; `replicated = true` requires `remote`; every
`requires` entry has repo, rev, artifact and hash; a frozen thesis must still match `thesis.md`;
every `runs/*/` directory must carry a schema-valid `manifest.json`.

## 7. Command contracts {#commands}

| verb | arguments | reads / writes | exit | network |
|---|---|---|---|---|
| `init <slug>` | `--title --id --host github\|hf\|both\|none --data-repo --dir --git` | creates the repo, writes `RESEARCH.toml`, commits the freeze | 0 / 2 | none (registers paths only) |
| `new <kind>` | `thesis\|claim\|dataset\|run`, `--tag` | spawns one template item in the current repo | 0 / 2 | none |
| `attach` | `--venue --asset --method --code-host --data-host --push` | rewrites `[tags]`/`[host]`; with `--push`, sets GitHub topics and the HF card front matter | 0 / 2 | only with `--push` |
| `check` | `--json` | manifest, pins, runs | 0 clean / **2 on any finding** | none |
| `doctor` | `--json` | check plus unmanaged dirs, template drift, single-copy evidence, stale repos | 0 / 2 | none |
| `catalog` | `--root … --register … --out --json` | scans registered roots, writes `INDEX.md` + `index.json` | 0 | none (local clones) |
| `sync` | `--push/--pull`, `--verify-hashes` | compares local pins with GitHub/HF state | 0 / 2 | yes |
| `retire` | `--reason` | refuses unless every pin is replicated and hash-matches; writes a tombstone | 0 / 2 | yes |

Deferred beyond 0.2: `gate`, `pass`, `set` (lifecycle). They are named here so the schema does not
have to change when they land.

## 8. Lifecycle and gates {#gates}

```
draft ──plan──► planned ──run──► running ──review──► reviewed ──close──► closed ──retire──► retired
```

| transition | requires |
|---|---|
| draft → planned | `PLAN.md` with at least one stage and a decision rule |
| planned → running | thesis frozen (hash recorded); every declared dataset pinned |
| running → reviewed | at least one complete run manifest; a second-path recount artifact |
| reviewed → closed | verdict + a "does not establish" section; `check` clean; handover written |
| any → retired | every pin replicated with a matching hash; tombstone written to the catalogue |

`gate` is read-only: it prints the verdict and never changes a state. A vocabulary of states that
nothing enforces is documentation; a state that blocks the next verb is enforcement.

## 9. Hosting, data and the retire protocol {#hosting}

- GitHub holds code, documents and manifests. Its size must stay in the megabytes — this is the
  rule that keeps a thesis repo cloneable a decade from now.
- The artifact host (HF dataset repo) holds the bytes. `sync --verify-hashes` re-hashes the remote
  copy and fails on mismatch.
- `retire` is the answer to §1's first failure. It cannot succeed while a pin is single-copy, and
  it leaves a tombstone — id, slug, title, verdict, artifact hosts and hashes — in the catalogue
  forever, so a dead thesis stays resolvable after its repository is archived.

## 10. Catalogue {#catalog}

- A local seed (`~/.config/julian/repos.toml`, override via `JULIAN_REGISTRY`) lists repo paths or
  remotes. `adopt --scan <root>` finds research repos that are not yet listed.
- `catalog` reads each `RESEARCH.toml` and writes `index.json` + a human `INDEX.md`: id, slug,
  status, evidence level, hosts, pin count, unreplicated count, last run, tags.
- Cross-repo discovery without a server is a hard requirement at N ≈ 10–50 repos; at N ≈ 500 it is
  a different product (see §13 Q9).

## 11. Non-functional requirements {#nfr}

| id | requirement | how it is proven |
|---|---|---|
| NF1 | `julian --help` imports no analysis library | `tests/test_cli.py` asserts `tomlkit` absent from `sys.modules` |
| NF2 | startup under 120 ms median on the owner's Mac | reported by `make smoke`; alert if it doubles |
| NF3 | dependency allowlist: `click`, `tomlkit`; `pyarrow` import-on-demand only | a test that imports the CLI under a restricted `sys.modules` |
| NF4 | Python ≥ 3.11, distributed via `uv tool install`, no daemon | CI install step |
| NF5 | every verb that is unimplemented exits 2 and names its card | `tests/test_cli.py` parametrised over the surface |
| NF6 | the tool never writes outside the repo it is run in, except the registry and `--out` | code review + `doctor` |

## 12. Acceptance criteria {#acceptance}

1. `julian init demo` in an empty directory produces a repo where `julian check` exits 0 and
   `pytest` passes, with no network access.
2. Deleting `index.json` and re-running `julian catalog` reproduces it byte-for-byte.
3. A repo whose pinned artifact hash is wrong fails `check` with exit 2 and names the pin.
4. `julian attach --venue hyperliquid --push` leaves the tag visible in GitHub topics and the HF
   card without julian installed.
5. `julian retire` on a repo with one unreplicated pin fails and says which pin blocks it.
6. An agent given only a card and the repo can complete a run and a findings table without
   inventing a path — proven by the pilot adoption (card `t_a36129df`).

## 13. Open questions for the review round {#questions}

1. **Granularity.** One thesis per repo, or one *program* per repo with several theses inside? Per
   repo is clean but multiplies repositories; per program risks the monorepo failure again.
2. **One manifest or two.** Is `RESEARCH.toml` the right single file, or should identity (stable)
   split from evidence (rewritten constantly)? Changing this after adoption is expensive.
3. **Generation vs verification.** Should julian *generate* the numbers in FINDINGS from run
   tables, or only *verify* that a number came from a run? Generation is stronger and pulls julian
   toward being an execution tool — the boundary this PRD draws.
4. **Where the freeze lives.** The thesis hash sits in a rewritable manifest; a manifest edit plus
   a recomputed hash defeats the freeze. Should the freeze instead be a git tag or note, which is
   append-only?
5. **Run manifests.** In the repo (git history, cloneable) or on the artifact host (never lost with
   a repo)? The current answer is: manifests tracked, artifacts remote.
6. **HF as a code host.** Data-only, or a legitimate home for a whole thesis repo? If the latter,
   `sync` needs one transport, not two.
7. **Follow-on studies.** Is a second study on the same data a new repo with a `requires` pin, or a
   topic inside the first? Where is the line between a new thesis and a new question about the
   same thesis?
8. **Enforced state vs advisory state.** Should a blocked transition stop the verb (fail closed) or
   warn? Fail-closed is the point, but an agent that cannot run will route around the tool.
9. **Catalogue scale.** Derived local index, or a small index service? At what N does the derived
   index stop being enough?
10. **Write surface.** Should julian create GitHub/HF repositories, or only record what exists? The
    current answer is record-only, with `gh`/`hf` doing the creating.

## 14. Roadmap {#roadmap}

| cut | contents | card |
|---|---|---|
| 0.1.0 | scaffold: package, CLI surface, tests, david, CI, this PRD | — |
| 0.2.0 | `init` + template rendering; `check` + `doctor` | `t_fdf8b320`, `t_42c282bf` |
| 0.3.0 | `catalog` + `adopt` | `t_e429eef2` |
| 0.4.0 | `attach` + `sync` (GitHub/HF) | `t_c1f9a7f5` |
| 0.5.0 | `gate`/`pass`/`retire` | `t_a1a503f9` |
| 1.0.0 | pilot: one real study adopted end to end | `t_a36129df` |

Corpus status at 0.1.0: this PRD is the only item. Requirements `R1..` land with the 0.2.0 spec;
until then `david status` showing zero requirements is the state, not a defect.
