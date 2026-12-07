---
id: DOC1
title: "py-julian PRD"
kind: prd
summary: "Complete product requirements for julian: the object model of a research (Thesis, Claim, Pin, Dependency, Run, Finding, Verdict, Review, Document, Release), how the objects connect, what the tool enforces and refuses, and the evidence model that survives mutation of code, data and the claim."
state: current
links: []
body: ""
---

# PRD: py-julian (complete)

Owner: Kevin. Version 2 — written after the product consultation with `gemini-4-neon`
(native `antigravity-oauth`); the memo is at `notes/consultation-antigravity-neon.md`. §14 records
every decision taken from it and every one refused. Open items are in §15. Nothing here is
implemented yet: the repository is a scaffold, and the cards in §16 gate the build.

## 1. Why this product exists {#why}

Three measured failures, in order of cost.

**A research asset died with its workspace.** A thesis (a trader's quoting policy, far-fill
profitability, requote deadband) lived inside a shared research monorepo. The monorepo was retired;
the findings and a 1.04 GB capture went with it. Nothing was migrated. The numbers are still quoted
from chat summaries today and can no longer be re-derived.

**One study, three repositories, no lineage.** The same investigation spread across three repos with
six or more ad-hoc captures, each with its own analysis script, no shared manifest, and no record of
which run produced which table.

**The shared platform is the weight.** Five studies share one runtime; its CLI takes 304 ms to print
help because every study pays for every dependency, and any platform change risks all five.

`david` solved the sibling problem for product documents: files in the repository, a config, a
managed `AGENTS.md` block, verbs that validate instead of describe. `julian` applies that shape to
research, with a different object — not a feature, a **thesis with pinned evidence**.

## 2. What this product is {#what}

A CLI (`julian`) that manages **one Thesis per repository**. It is project-agnostic and holds no
domain knowledge: it never imports an analysis library, never reads a price, never runs a backtest.

| julian owns | the repository owns |
|---|---|
| identity (`RES-XXX`, slug, title) and the Thesis record | code and its dependencies |
| Claims, their revisions and their freeze anchors | the environment |
| dataset pins, dependency pins, fingerprints | data acquisition and transforms |
| the run-manifest **schema** (validated, never produced) | the script that writes a run |
| Releases, reviews, lifecycle gates | execution orchestration |
| the catalogue across repositories | analysis, statistics, methods |

**Hosting is split.** Code, documents and manifests on GitHub; artifacts above a small threshold on
a HuggingFace dataset repository, pinned by fingerprint. A Thesis may live on HF alone when it is
data-and-notebook only; HF is a git remote either way.

## 3. Who uses it {#who}

1. **The owner**, who starts a Thesis, reads the catalogue, and rules on Verdicts.
2. **A dispatched agent worker**, who is the real subject of enforcement. Every rule below exists
   because an agent in a fresh context will otherwise scaffold by hand, invent a run directory, or
   quote a number it did not compute.

## 4. Non-goals {#non-goals}

- **Not a run framework.** No dispatcher, no entrypoint registry, no artifact writer. The scaffold
  copies a small runner into each repository; bugfixes stop propagating, and hermeticity is worth it.
- **Not a findings generator.** julian verifies that a Finding came from a Run; it never computes one.
- **Not a data catalogue.** It records fingerprints and where bytes live. Acquisition belongs to the
  tools that already exist.
- **Not an analysis library.** No polars, duckdb, arrow or scipy.
- **Not a second store.** No database of truth; the catalogue is derived from repositories.
- **Not a monorepo.** Cross-repository links are pins, never directories.

## 5. Principles {#principles}

1. **Validate conventions; never implement them.**
2. **Derived, never authored.** Rebuilding the catalogue must reproduce it.
3. **Hermetic repositories.** A repo pins its template and tool and still runs without julian.
4. **Fail closed, exit 2.** Warnings never fail a build.
5. **History is append-only.** A frozen Claim, a published Release and an invalidated Finding are
   never rewritten, only superseded.
6. **The author's comments survive** every rewrite of the manifest.
7. **No network at rest.** Read verbs work offline; remote access is an explicit flag.
8. **The CLI stays cheap** — nothing heavy at module level.

## 6. The object model {#objects}

This is the core of the product. A research is ten objects, and the relations between them are what
the tool maintains.

### 6.1 Inventory {#inventory}

| Object | Definition | What breaks without it | david analogue |
|---|---|---|---|
| **Thesis** | An enduring investigation bound to one repository, with permanent identity and scope. | Studies scatter across workspaces and vanish on retirement. | none (repo identity promoted) |
| **Claim** | A versioned, falsifiable proposition inside a Thesis, with a falsifier and a decision rule. | Questions get reshaped after the numbers arrive. | closest to **R** |
| **Dataset pin** | An immutable reference to input data: fingerprint, volume, provenance, replication state. | Captures die with workspaces; a run cannot prove its inputs. | none |
| **Dependency** | A pinned cross-repository link to an upstream Release, pin or code artifact. | Reuse decays into copy-paste or forces a monorepo. | none |
| **Run** | An immutable execution record binding code revision, inputs, dependencies, parameters, environment and output fingerprints. | Numbers detach from the code and data that produced them. | none |
| **Finding** | A structured empirical result attributed to exactly one Run and mapped to the Claims it evaluates. | Decisions rest on unverifiable prose. | none |
| **Verdict** | A hedged, tiered judgement on one Claim, stating what the Findings establish **and exclude**. | Proxy results pass as conviction; negative results vanish. | none (graded belief, not pass/fail) |
| **Review** | An independent methodological, replication or adversarial check, with severity and blocking authority. | Self-graded runs pass with lookahead, broken joins or wrong units. | **REV** |
| **Document** | Non-authoritative prose: framing, domain notes, handover, method rationale. | Readers lack framing, or prose gets cited as evidence. | **DOC** |
| **Release** | An immutable checkpoint freezing the Claims, confirmatory Runs, attested Findings, accepted Verdicts and verified pins at a decision boundary. | Downstream work pins moving states; retractions have no target. | closest to a release phase, made immutable |

`david`'s **F** (feature) and **S** (spec) have no analogue: engineering specifies capabilities to
build, research tests propositions. **Requirement** is also absent — a research repository does not
carry product requirements. julian's *own* requirements remain in this repository's david corpus
(`docs/requirements/`); that is the tool's product model, not the research's.

### 6.2 Relations {#relations}

| Source → target | Relation | Cardinality | Enforcement |
|---|---|---|---|
| Thesis → Claim | owns | 1 : 1..* | **enforced** |
| Claim → Claim | refines / supersedes | 0..1 : 1, acyclic | **enforced** |
| Thesis → Dataset pin | owns | 1 : 0..* | **enforced** |
| Thesis → Dependency | declares | 1 : 0..* | **enforced** (the pin), recorded (rationale) |
| Thesis → Run | owns | 1 : 0..* | **enforced** |
| Run → pin, Dependency | consumes | 0..* : 0..* | **enforced** for confirmatory, recorded for exploratory |
| Finding → Run | derives from | 1..* : 1 | **enforced** |
| Finding → Claim | evaluates | 0..* : 1..* | **enforced** |
| Verdict → Claim | adjudicates | 1..* : 1 active | **enforced** |
| Verdict → Finding | cites | 1..* : 0..* | **enforced** (zero only when inconclusive) |
| Review → Claim, Run, Finding, Verdict, Release | inspects | 0..* : 1..* | **enforced** (high severity blocks) |
| Release → verified graph | snapshots | 0..* : 1 | **enforced** |
| Document → anything | contextualises | 0..* : 0..* | recorded |

**Enforced** relations protect lineage and durability and fail closed. **Recorded** relations
preserve context without gating exploration.

### 6.3 Lifecycle, per object {#lifecycle}

A single linear Thesis lifecycle is too coarse: exploration precedes a meaningful falsifier, and
Claims progress independently.

| Object | States | Promotion evidence |
|---|---|---|
| Thesis | exploring → active → concluded → retired (reopenable) | *active*: a Claim frozen. *concluded*: every Claim adjudicated and a Release published. *retired*: final Release, verified off-host pins, remote archived read-only |
| Claim | draft → frozen → adjudicated; or superseded / withdrawn | *frozen*: falsifier, decision rule, append-only anchor. *adjudicated*: an accepted Verdict |
| Dataset pin | local → replicated → verified; corrupted | *replicated*: an off-host copy exists. *verified*: remote fingerprint matches local |
| Run | exploratory, or confirmatory: recorded → verified; invalidated | *recorded*: frozen Claim revision, code revision, pinned inputs, parameters, output fingerprints. *verified*: integrity clean, plus recount at simulation/live tier |
| Finding | provisional → attested; invalidated | *attested*: from a confirmatory verified Run, no blocking Review |
| Verdict | proposed → accepted; superseded / invalidated | *accepted*: attested Findings, evidence tier, non-claims, no blocking Review |
| Review | open → resolved / waived | *resolved*: fixed and re-checked. *waived*: owner attribution and rationale |
| Release | published → superseded / retracted | *published*: accepted Verdicts, verified off-host pins, no blocking Review |
| Document | current → superseded | — |

**Exploratory runs exist on purpose.** They carry a manifest and are recorded, but they cannot back
a Verdict. Gating exploration behind a frozen Claim is the fastest way to make an agent stop using
the tool.

**Done** for a Thesis: every active Claim holds an accepted Verdict (supported, falsified or
inconclusive), a Release is published with verified off-host data, and handover prose exists.
**A negative result is a full outcome**, not a missing one.

**A Release** is an immutable checkpoint at a decision boundary; one Thesis publishes sequential
Releases as evidence climbs through descriptive → proxy → simulation → live.

**Invalidation is append-only.** A later Review marks affected Runs and Findings *invalidated*;
citing Verdicts become *invalidated*; the Release becomes *retracted* or is *superseded* by a
corrective Release; Theses that pinned it are flagged stale. Nothing is edited in place.

### 6.4 The evidence model {#evidence}

`david` pins evidence to `file:line` at a revision, which breaks on every refactor. Research mutates
along three axes — code, data, and the claim — so evidence binds to **immutable execution lineage**:

- **Findings bind to Run identity and output fingerprints.** The Run already locks code revision,
  parameters, environment and pins, so a refactor cannot orphan it.
- **Verdicts bind to a Claim revision and attested Findings.** Revising a hypothesis spawns a
  superseding Claim; earlier Findings stay valid for the earlier revision only.
- **New data creates a new pin.** Old runs keep pointing at the old one.
- **Freezes anchor in append-only history** — a tag, not a field — never only inside metadata that
  an agent can edit and re-hash.

Must fail closed:

1. A fingerprint mismatch on any pin or Dependency, local or remote.
2. A Finding whose Run is missing, incomplete, exploratory-only or invalidated.
3. A confirmatory Run or a Verdict against an unfrozen or altered Claim revision.
4. A Release or a retirement with an unreplicated or unverified pin.
5. Any promotion facing an open high-severity Review or an invalidated Dependency.

### 6.5 Granularity {#granularity}

**One Thesis per repository, and one refinement: Thesis ≠ Claim.** A repository houses one enduring
question across Claim revisions and sub-claims; it is not one permanently frozen proposition.

- **Follow-on questions:** a mechanism refinement is a child or superseding Claim in the same
  Thesis, landing as a new Release. A genuinely different hypothesis — even on identical data — is
  a new Thesis that pins the prior Release as a Dependency.
- **Replications:** a fresh window inside one study is a new Run and Release in the original Thesis.
  An independent replication is its own Thesis pinning that Release.
- **Negative results** carry equal weight and stop dead-end reruns.
- **Second question:** split when the decision rule, the consumer or the retirement horizon diverges;
  conclude the parent, cite it from the child.

## 7. The manifest {#manifest}

One file at the repository root. Schema 2 (schema 1 never shipped beyond this scaffold).

```toml
schema   = 2
id       = "RES-012"                # RES-<3+ digits>, assigned once, never reused
slug     = "marbles-towhee"         # the repo name is <id>-<slug>
title    = "Marbles-Towhee quoting policy"
thesis   = "active"                 # exploring|active|concluded|retired
template = "res-v2"
tool     = "julian 0.2.0"
created  = "2026-12-07"

[host]
code = "github:owner/res-012-marbles-towhee"
data = "hf:owner/res-012-marbles-towhee"

[[claim]]                           # versioned propositions; never edited once frozen
id        = "C1"
rev       = 2
statement = "Requotes are gated on a per-rung relative band behind the own-side touch."
falsifier = "Any band width at which replace counts are indistinguishable from theta=0."
decision  = "accept if edge at theta>=0.2 exceeds fill-loss cost at the 95% CI"
state     = "frozen"                # draft|frozen|adjudicated|superseded|withdrawn
anchor    = "tag:freeze/res-012/C1/rev2"   # append-only; verified to exist
sha256    = "<64 hex of the frozen claim body>"
supersedes = "C1@rev1"

[[data]]
name = "cap2_20261016"; sha256 = "<64 hex>"; bytes = 1043000000
rows = 4470000000; replicated = true; verified = true
remote = "hf:owner/res-012-marbles-towhee/data/cap2.jsonl"

[[requires]]                        # cross-repo links point at immutable state
kind = "release"; repo = "github:owner/res-004-mev"; release = "r3"
sha256 = "<64 hex of the release manifest>"

[[release]]
id = "r1"; at = "2026-12-09"; claims = ["C1@rev2"]
artifact = "hf:owner/res-012-marbles-towhee/releases/r1.json"
state = "published"                 # published|superseded|retracted

[tags]
venue = ["hyperliquid"]; asset = ["equity"]; method = ["market-making"]
```

Rules the validator enforces: id and slug shapes; every enum value; every fingerprint 64-hex; a
`replicated` pin needs a `remote`; a `verified` pin needs `replicated`; a frozen Claim needs an
anchor and a body hash that matches; a confirmatory Run must name a frozen Claim revision; a
published Release must cite only adjudicated Claims and verified pins; every `runs/*/` directory
carries a schema-valid manifest; no Claim revision is edited after freeze.

## 8. Command contracts {#commands}

| verb | purpose | exit | network |
|---|---|---|---|
| `init <slug>` | create the repository, the Thesis and the scaffold; first commit | 0 / 2 | none |
| `new claim\|pin\|run\|dependency\|release\|review\|doc` | spawn one object with the next free id | 0 / 2 | none |
| `freeze <claim>@<rev>` | require a falsifier and decision rule, commit the body, write the append-only anchor | 0 / 2 | none |
| `pin add\|verify` | record a fingerprint; verify local and remote | 0 / 2 | verify only |
| `check` | the five fail-closed rules plus manifest integrity | 0 clean / 2 finding | none |
| `doctor` | check plus unmanaged files, template drift, exploratory-only evidence, stale Thesis | 0 / 2 | none |
| `release publish <id>` | refuse unless the gate is met; write the immutable release artifact | 0 / 2 | yes |
| `retire --reason` | refuse unless a published Release and verified off-host pins; archive read-only | 0 / 2 | yes |
| `catalog` | rebuild the derived index across known repositories | 0 | none |
| `sync` | compare local pins and releases with remote state | 0 / 2 | yes |
| `attach` | metadata into the manifest, and with `--push` to GitHub topics and the HF card | 0 / 2 | opt |
| `adopt --scan <root>` | bring an existing directory into the model | 0 / 2 | none |

`gate` is read-only and always available: it prints the verdict for a transition without performing
it.

## 9. Hosting and durability {#hosting}

- GitHub holds code, documents and manifests; it must stay in the megabytes so the repository is
  cloneable a decade from now.
- The artifact host holds bytes; `pin verify` and `sync` re-hash the remote copy.
- **Retirement** cannot succeed while a pin is single-copy or unverified. The remote is archived
  read-only, and the final Release artifact — Thesis id, Claims, Verdicts, pin fingerprints, hosts —
  is published to the artifact host. That published Release is the permanent record; it does not
  depend on julian, on the catalogue, or on the GitHub repository surviving.
- Rejected: permanent tombstones inside a derived catalogue, which would contradict derivation. See
  §14 item 10 and §15 Q1.

## 10. Catalogue {#catalog}

A local seed lists repository paths or remotes; `adopt --scan` finds research repositories not yet
listed. `catalog` reads each manifest and writes a machine index plus a human table: id, slug,
Thesis state, Claims and their states, evidence tier, pin counts, unreplicated and unverified counts,
latest Release, tags. Deleting the index and rebuilding must reproduce it.

## 11. Non-functional requirements {#nfr}

| id | requirement | proof |
|---|---|---|
| NF1 | `julian --help` imports no analysis library | a test asserts the import set, not the clock |
| NF2 | startup under 120 ms median on the owner's Mac | reported by `make smoke` |
| NF3 | dependency allowlist: `click`, `tomlkit`; anything else import-on-demand | test |
| NF4 | Python ≥ 3.11, `uv tool install`, no daemon | CI |
| NF5 | an unimplemented verb exits 2 and names its card | parametrised test |
| NF6 | the tool writes nothing outside the repo it runs in, except the seed and `--out` | review + `doctor` |

## 12. Acceptance criteria for v1.0 {#acceptance}

1. `julian init demo` produces a repository where `check` exits 0 offline and the suite passes.
2. A Claim frozen, then edited, then checked fails on the anchor mismatch, and the failure names the
   anchor rather than the file.
3. A Run whose input fingerprint differs from its recorded pin fails `check` with exit 2.
4. A Finding citing an exploratory Run cannot be attested; the message says why.
5. `release publish` on an unverified pin fails and names the pin.
6. `retire` on a repository with one unreplicated pin fails and names it.
7. Deleting the catalogue index and rebuilding reproduces it byte-for-byte.
8. An agent given a card and the repository can complete a confirmatory Run and a Findings table
   without inventing a path — proven by the pilot adoption.

## 13. What the tool refuses to do {#refusals}

Run launching, workflow orchestration, findings generation, a central mutable database, hosted truth
services, pre-registration gates on exploration, and any in-place rewrite of a frozen Claim, a
published Release or an invalidated Finding.

## 14. Decisions taken from the consultation {#decisions}

| # | Proposal | Ruling |
|---|---|---|
| 1 | Separate Thesis identity from versioned Claims | **adopted** — §6.1, §6.5, schema 2 |
| 2 | Delete `Requirement` from the research object model | **adopted**, with the distinction in §6.1: julian's own requirements stay in this repo's david corpus |
| 3 | Delete the authored catalogue entry | **adopted** — it was already a principle; the entry is a projection |
| 4 | Split Runs into exploratory and confirmatory | **adopted** — §6.3; exploratory runs record but cannot attest |
| 5 | Anchor freezes in append-only history, not metadata | **adopted** — `tag:freeze/...`, verified by `check` |
| 6 | Dependencies pin immutable Releases only | **adopted** — §6.2 and `[[requires]]` |
| 7 | Scale recount gates by evidence tier | **adopted** — fail-closed at simulation and live, advisory below |
| 8 | Verify Findings, never generate them | **adopted** — already a non-goal; now a refusal |
| 9 | Per-object lifecycles instead of one Thesis waterfall | **adopted** — §6.3 |
| 10 | Resolve catalogue-versus-tombstone | **adopted with a different resolution** — the tombstone is the published Release on the artifact host, not a row in a derived index (§9) |
| 11 | A ledger of record separate from the catalogue | **deferred** — only needed if physical deletion is ever permitted (§15 Q1) |

## 15. Open questions {#questions}

1. **Deletion policy.** If a remote may ever be deleted, the published-Release record needs an
   append-only ledger. Is read-only archival guaranteed, or is a ledger required?
2. **Dependency granularity.** May a Dependency point at a raw dataset pin (a shared capture), or
   must every reusable capture first be wrapped in a published Release?
3. **Tier boundary.** Exactly where does the recount gate flip from advisory to fail-closed —
   between proxy and simulation, or between simulation and live?
4. **Reviewer independence.** Does a Review require a different agent or person from the author, and
   what establishes independence in practice?
5. **Verdict ownership.** Verdicts are proposed by the worker and accepted by the owner. Does the
   tool enforce that separation, or only record who did which?

## 16. Roadmap {#roadmap}

| cut | contents | card |
|---|---|---|
| 0.1.0 | scaffold: package, CLI surface, tests, david, CI, PRD v1 | done |
| 0.2.0 | PRD v2 (this document); schema 2; `init` and the template; `check` on manifest integrity | `t_fdf8b320`, `t_42c282bf` |
| 0.3.0 | `pin add/verify`, `freeze`, exploratory vs confirmatory runs | `t_42c282bf` |
| 0.4.0 | `catalog`, `adopt` | `t_e429eef2` |
| 0.5.0 | `release publish`, `retire`, `attach`, `sync` | `t_c1f9a7f5`, `t_a1a503f9` |
| 1.0.0 | pilot: one real study adopted end to end | `t_a36129df` |

## 17. Corpus note {#corpus}

This repository's david corpus carries the **tool's** requirements (`R#`), which are different
objects from a research's Claims and live only here. Research repositories created by `julian` carry
Theses, Claims and the rest of §6 — and no requirements.
