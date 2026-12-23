---
id: DOC1
title: "py-julian PRD"
kind: prd
summary: "Complete product requirements for julian, v3: eleven objects (Thesis, Claim, Probe, Pin, Dependency, Run, Finding, Verdict, Review, Document, Release), the relations that are enforced, a staged README contract, two init modes (GitHub or HuggingFace), and the evidence model that survives mutation of code, data and the claim."
state: current
links: []
body: ""
---

# PRD: py-julian (complete, v3)

Owner: Kevin. v2 came after the first consultation; v3 was revised against the incumbent platform
`quantlab` in a second. Both memos are in `notes/` (`consultation-antigravity-neon.md`,
`consultation-2-antigravity-neon.md`), and the case matrix this design must answer is
`notes/use-cases.md`. §15 records every proposal and its ruling; §16 lists what is still open.
Nothing is implemented: the repository is a scaffold and the cards in §18 gate the build.

## 1. Why this product exists {#why}

Three measured failures.

**A research asset died with its workspace.** A thesis lived inside a shared research monorepo. The
monorepo was retired; its findings and a 1.04 GB capture went with it. Nothing was migrated. The
numbers are still quoted from chat summaries and can no longer be derived.

**One study, three repositories, no lineage.** Six or more ad-hoc captures and analysis scripts across
three repos, no shared manifest, no record of which run produced which table.

**The shared platform is the weight.** Five studies share one runtime; its CLI takes 304 ms to print
help, and any platform change risks all five.

But that platform also worked, and the second consultation mined it for what practice taught: unique
per-execution identity, second-path verification, tiered evidence with non-claims, honest data
boundaries (fidelity, partial days, vendor gaps), governed handovers. Those survive here. Its failures
do not: a central dispatcher, provenance recorded from a config while scripts read arbitrary paths, one
sprawling mutable config, probes and handovers grown as ungoverned logs, deployment work inside a
study.

## 2. What this product is {#what}

A CLI (`julian`) that manages **one Thesis per repository**. Project-agnostic, no domain knowledge:
it never imports an analysis library, never reads a price, never runs a backtest.

| julian owns | the repository owns |
|---|---|
| identity and the Thesis record | code and its dependencies |
| Claims, revisions, protocol locks, freeze anchors | the environment |
| Probes and their results | data acquisition and transforms |
| pins, lineage, fingerprints, read slices | the run-manifest **schema** (validated, never produced) |
| the staged README contract, handover freshness | what the prose actually says |
| Releases, reviews, lifecycles | execution orchestration |
| the catalogue across repositories | analysis, statistics, methods |

### 2.1 Two ways to begin {#init-modes}

`init` creates the repository in one of two shapes, and the manifest is identical either way — only
`[host]`, the card conventions and which files are written differ.

| mode | repository lives on | artifacts live on | card |
|---|---|---|---|
| `--host github` | GitHub (code, docs, manifests) | HuggingFace dataset repo | GitHub topics |
| `--host hf` | HuggingFace dataset repo — the whole thesis, code included | the same repo under `data/`, or a sibling HF dataset repo | the dataset card (`README.md` front matter) |

`--host hf` exists because data-heavy theses are their whole repository: a capture plus converters plus
notebooks with no service code. Forcing those onto GitHub only splits the bytes from the method.
`--host both` records a GitHub repository whose artifact host is a separate HF repo — the default for
code-heavy theses.

### 2.2 What is out of scope {#transport}

**Transport is not julian's job.** No push, no upload, no remote creation, no credentials management,
no LFS client. `init` writes locally and records the intended hosts; creating the remote and *publishing*
bytes stays with the tools that already do it.

**One exception, ruled by the owner on 2026-12-11: `julian data fetch` pulls a pinned dataset into the
data root and nowhere else.** It is pull-only, it never pushes, uploads or creates a remote, and it
writes nothing inside the study repository — not a manifest key, not a note, not git state. Every other
verb still moves no bytes, and no other verb fetches: `check`, `run`, `release` and `gate` report what
is missing and stop. A pin is only *verified* once the bytes have arrived, and julian's job remains to
check what is there.

### 2.3 A research repository is not a david workspace {#david-boundary}

`david` governs **product** repositories: requirements, features, specs, reviews and the documents
that describe them, under `docs/requirements/`, `docs/supporting/` and `.david/`. A research
repository is governed by julian and holds a Thesis instead. The two never share a repository, and
they do not even share a directory convention:

| | david (product) | julian (research) |
|---|---|---|
| prose lives in | `docs/` | `notes/` |
| identity file | `.david/config.yaml` | `RESEARCH.toml` |
| evidence | `file:line` at a revision | run lineage, pins and digests |
| front page | the product doc | `README.md`, staged by Thesis state |

The boundary is enforced, not merely stated:

- `init` **refuses** a target that already contains `.david/` or `docs/requirements/` — that is a
  product repo, and scaffolding a Thesis into it would put two id spaces (`DOC1` exists in both),
  two front pages (`README.md`) and two notions of evidence in one tree.
- **julian writes no `docs/` directory at all** (owner ruling, 2026-12-07). Every markdown file a
  research repository carries lives under `notes/`: the thesis note, finding prose, reviews, dated
  notes and the handover. `docs/` is david's namespace, and a scaffold that creates one is a bug.
- julian **never writes** `.david/`, `docs/requirements/`, `docs/supporting/` or `AGENTS.md`.
- `doctor` reports a `.david/` directory, or a `docs/` directory it did not expect, as a boundary
  violation rather than a curiosity.

The one exception is `README.md` at the root: GitHub renders it there and a HuggingFace dataset card
must be the repository's root `README.md`, so the front page cannot move into `notes/`. Everything
else is under `notes/`.

The tool's own repository (`py-julian`) is a product repo with a david corpus — that is where the
tool's requirements live, and it is not a research repository (§19). The separation is what keeps
`david doctor`'s unmanaged-file report and julian's staged-README gate from ever describing the same
tree: measured on a scratch repo, a julian-shaped scaffold inside a david workspace is reported by
`david doctor` as an unmanaged document — two tools, one tree, two contradictory verdicts.

## 3. Who uses it {#who}

The owner, who starts the Thesis and rules on Verdicts — and a dispatched agent worker, who is the real
subject of enforcement: a fresh context otherwise scaffolds by hand, invents a run, or quotes a number
it did not compute.

## 4. Non-goals {#non-goals}

- **Not a run framework.** No dispatcher, no entrypoint registry, no artifact writer, no data ingestion,
  conversion or cache. The scaffold copies a small runner; the repo executes.
- **Not a findings generator.** julian verifies attribution; it never computes a number.
- **Not a transport.** No push/pull/LFS/credentials/remote creation (§2.2).
- **Not a data catalogue.** It records fingerprints, slices and lineage; the tools that move bytes stay
  separate.
- **Not an analysis library.** No polars, duckdb, arrow, scipy.
- **Not a second store.** No database of truth; the index is derived.
- **Not a monorepo.** Cross-repository links are pins.
- **Not an operations tool.** Live rollouts, service configs and deployment bundles stay outside a
  Thesis.

## 5. Principles {#principles}

1. **Validate conventions; never implement them.**
2. **Derived, never authored.** Rebuilding the catalogue reproduces it.
3. **Hermetic repositories.** A repo pins its template and tool and runs without julian.
4. **Fail closed, exit 2.** Warnings never fail a build.
5. **Append-only history.** Frozen Claims, published Releases and invalidated Findings are superseded,
   never rewritten.
6. **Comments survive** every manifest rewrite.
7. **Read-only at rest.** Read verbs work offline; remote reads are explicit.
8. **The CLI stays cheap** — nothing heavy at module level.
9. **Exploration is free; attestation is expensive.** Nothing blocks probing; everything blocks
   unverified evidence from reaching a Verdict.
10. **The front page tells the truth about the stage.** A README may not claim results it cannot cite.

## 6. The object model {#objects}

Eleven objects. §6.1 inventory, §6.2 relations, §6.3 lifecycles, §6.4 evidence, §6.5 probes, §6.6
pins and lineage, §6.7 granularity. §7 governs the front page that presents them.

### 6.1 Inventory {#inventory}

| Object | Definition | What breaks without it | david analogue |
|---|---|---|---|
| **Thesis** | An enduring investigation bound to one repository with permanent identity and scope; holds zero or more Claims. | Studies scatter and vanish on retirement. | none (repo identity promoted) |
| **Claim** | A versioned, falsifiable proposition with an **immutable evaluation protocol** (splits, eligibility, thresholds, snapping rules), a falsifier and a decision rule. | Questions and evaluation rules get reshaped after the numbers arrive. | closest to **R** |
| **Probe** | A falsifiable check of the *apparatus* — instrument, feed, venue rule, converter, dataset assumption — attached to a pin, a dependency or the Thesis; never requires a Claim. | Data defects stay folklore and cannot retract the runs they invalidate. | none |
| **Dataset pin** | A content-addressed reference to a file or multi-file collection: fingerprint, completeness and named gaps, fidelity, format-equivalence digests, producer and parent lineage. | Captures die with workspaces; a run cannot prove what it read. | none |
| **Dependency** | A pinned cross-repository link to a Release, a verified remote pin, or an external engine revision. | Shared captures and engines bypass governance; reuse decays into copy-paste. | none |
| **Run** | An immutable record of one execution: class (exploratory / confirmatory / verification), code revision and tree state, pins plus the **read slice**, parameters, environment, executor, outputs. | Numbers detach from what produced them. | none |
| **Finding** | A structured result attributed to exactly one Run, with evidence tier, ablations, evaluated sample counts and exclusions. | Decisions rest on prose; empty runs emit confident zeros. | none |
| **Verdict** | A hedged judgement on one Claim at a tier no higher than its weakest cited Finding, stating what is established and what is not. | Proxy results pass as conviction; negative results vanish. | none (graded belief) |
| **Review** | A methodological critique (including of probes) with severity and blocking authority; **not** a recount. | Self-graded work passes with lookahead, broken joins, wrong units. | **REV** |
| **Document** | Non-authoritative prose. One governed role: **Handover** (resume sections, fresh against the latest run and Release). | A new session acts on stale state. | **DOC** |
| **Release** | An immutable checkpoint freezing Claims, confirmatory+verification runs, attested Findings, accepted Verdicts, verified pins, **manifest digests**, per-Claim tiers and the README as published. | Downstream work pins moving states; retractions have no target; post-hoc edits go unnoticed. | closest to a release phase |

There is **no Thesis-level evidence tier**: tiers live on Findings and are enforced monotonic into
Verdicts. `david`'s F and S have no analogue; **Requirement** is absent from a research repository
(julian's own requirements live in this repository's david corpus, §19).

### 6.2 Relations {#relations}

| Source → target | Relation | Cardinality | Enforcement |
|---|---|---|---|
| Thesis → Claim | owns | 1 : 0..* | **enforced** |
| Claim → Claim | refines / supersedes / pivots from | acyclic | **enforced** |
| Thesis → Pin | owns | 1 : 0..* | **enforced** |
| Pin → Pin | derives from | acyclic | **enforced** |
| Thesis → Probe | owns | 1 : 0..* | **enforced** |
| Probe → Pin, Dependency, Claim | attaches to | 0..* : 1 | **enforced** |
| Thesis → Dependency | declares | 1 : 0..* | **enforced** |
| Thesis → Run | owns | 1 : 0..* | **enforced** |
| Run → Pin, Dependency | consumes, with a slice | 0..* : 0..* | **enforced** for confirmatory/verification |
| Run (verification) → Run (confirmatory) | verifies | 1 : 1 | **enforced** |
| Run → Run | supersedes (cosmetic or bug) | 0..1 : 1 | **enforced** |
| Finding → Run | derives from | 1..* : 1 | **enforced** |
| Finding → Claim | evaluates | 0..* : 1..* | **enforced** |
| Verdict → Claim | adjudicates | 1 : 1 active | **enforced** |
| Verdict → Finding | cites | 1..* : 0..* (zero only when inconclusive) | **enforced** |
| Review → any | inspects | 0..* : 1..* | **enforced** (high severity blocks) |
| Release → verified graph | snapshots | 0..* : 1 | **enforced** |
| README → Release | published state | 1 : 0..1 | **enforced at release** |
| Handover → Thesis | reports state | 1 : 1 | **enforced at gates** |
| Document (other) → anything | contextualises | recorded | — |

### 6.3 Lifecycle, per object {#lifecycle}

| Object | States | Promotion evidence |
|---|---|---|
| Thesis | exploring → active ⇄ pivoted; → concluded → retired (reopenable) | *active*: at least one Claim frozen, **or** zero Claims while exploring (§6.7 allows this); *concluded*: every **active** Claim adjudicated and a Release published; *retired*: final Release, verified off-host pins, remote archived read-only |
| Claim | draft → frozen → adjudicated; superseded / withdrawn | *frozen*: falsifier, decision rule, **protocol lock**, append-only anchor. *adjudicated*: an accepted Verdict |
| Probe | declared → confirmed / refuted / expired | *confirmed*: a recorded result with evidence and revision. *refuted*: append-only, linked to the proof |
| Pin | local → replicated → verified; partial; corrupted | *verified*: remote fingerprint matches. *partial*: completeness recorded with named gaps |
| Run | exploratory; confirmatory: recorded → verified; failed / incomplete / invalidated | *recorded*: frozen Claim revision, clean tree, pins + slice, parameters, outputs. *verified*: a clean verification run with zero unexplained discrepancies |
| Finding | provisional → attested; invalidated | *attested*: from a verified confirmatory run, tier and sample coverage recorded, no blocking Review |
| Verdict | proposed → accepted; superseded / invalidated | *accepted*: attested Findings, tier ≤ weakest cited, non-claims, no blocking Review |
| Review | open → resolved / waived | *resolved*: fixed and re-checked |
| Handover | current → stale → refreshed | *current*: complete resume sections, updated after the latest run and Release |
| Release | published → superseded / retracted | *published*: accepted Verdicts, verified pins, durable Finding outputs, manifest digests, README at the concluded stage, no blocking Review |

**Exploration is legal from the first minute.** A Thesis may hold zero Claims while `exploring`; only a
**confirmatory** run requires a frozen Claim. Gating that behind a plan and a frozen hypothesis is how
a tool loses its users.

**Verification is a run class, not a review.** It binds to exactly one completed confirmatory run, uses
a different code path, records its revision, coverage and discrepancies, and is the only thing that
moves a confirmatory run to `verified`.

**Typed supersession.** A superseded run names whether it was cosmetic or a correctness bug. Bug
supersession invalidates downstream Findings, Verdicts and Releases.

**Done** for a Thesis: every active Claim has an accepted Verdict (supported, falsified or
inconclusive), a Release is published, the README is at the concluded stage, and a fresh Handover
exists. **A negative result is a full outcome.**

**Invalidation is append-only**: refuted Probe → dependent confirmatory runs → Findings → Verdicts →
Release retracted or superseded → dependent Theses flagged stale.

### 6.4 The evidence model {#evidence}

`david` pins evidence to `file:line`, which breaks on every refactor. Research mutates along code, data
and the claim, so evidence binds to **immutable execution lineage**:

- **Findings bind to a Run and to output fingerprints**, not a path. The Run already locks code revision,
  tree state, pins, slice, parameters and environment.
- **Verdicts bind to a Claim revision and attested Findings**, never stronger than the weakest cited
  Finding or an unresolved ablation.
- **New data or a new transform mints a new pin**; old runs keep their own.
- **Freezes, protocols and manifests anchor append-only**: claim freezes as tags, every manifest digest
  recorded in a Release, so a later manifest edit is detectable at release level.

Must fail closed:

1. Any fingerprint mismatch on a pin or Dependency, local or remote.
2. A Finding whose Run is missing, incomplete, failed, exploratory or invalidated.
3. A confirmatory or verification Run from a dirty working tree.
4. A confirmatory Run against an unfrozen or altered Claim revision, or with an unrecorded protocol
   deviation.
5. A confirmatory or verification Run while a required Probe is unconfirmed or refuted — including
   probes attached to the pins and engines it consumes.
6. A Verdict above its weakest Finding's tier, or over an unresolved ablation ceiling.
7. A Release or retirement with an unverified pin, or with Finding-cited outputs that exist only
   locally.
8. Any promotion facing an open high-severity Review.

### 6.5 Probes {#probes}

A Probe tests the **apparatus**: is the book feed 0.1 s or 5 s sampled; does the order stream carry
millisecond timestamps; does the converter preserve the tape's row count; is this venue's fill record
biased against prints; does this archive have vendor gaps.

- **Attached** to a pin, a dependency, or the Thesis; never needs a Claim, so it is legal while
  exploring.
- **Gating**: never blocks exploratory runs. A confirmatory or verification run fails closed when a
  required probe is unconfirmed or refuted.
- **Refutation cascades append-only**, all the way to Releases.
- **Anti-folklore**: the result lives in the Thesis ledger, bound to a revision and outputs, so it can
  never again be a sentence in a chat nobody re-reads.

### 6.6 Pins and lineage {#pins}

A pin separates **what bytes exist**, **how they were produced**, and **which slice a run read**.

- **Content-addressed**: a single file, or a multi-file collection via a manifest, so a partitioned
  archive is one pin and partial loss fails the pin.
- **Completeness and fidelity**: complete or partial with named gaps; fidelity states cadence and
  sampling limits.
- **Format equivalence**: when archive and working formats both exist, both digests are recorded so a
  conversion cannot silently change the data.
- **Derived pins carry parents and a producer** plus transform parameters; invalidation cascades.
- **A run records the read slice** — window, universe, filters, seed, exclusions — with its own digest.
  Pinning a capture is not pinning the slice.
- **Reuse across Theses**: register a capture once as a verified remote pin; other Theses consume it
  through a Dependency on that remote revision and manifest digest, never by copying bytes.

### 6.7 Granularity {#granularity}

**One Thesis per repository; Thesis ≠ Claim.** A repository houses one enduring question across claim
revisions, sub-claims and pivots.

- **Follow-on questions:** a refinement is a child or superseding Claim; a pivot is a new Claim line
  with the pivot recorded, not a silent rewrite.
- **Different hypothesis, same data:** a new Thesis pinning the prior pin or Release as a Dependency.
- **Replications:** a fresh window is a new run and Release in the same Thesis; an independent
  replication is its own Thesis.
- **Negative results** carry equal weight and stop dead-end reruns.
- **Split** when the decision rule, the consumer or the retirement horizon diverges.

## 7. The front page: README by stage {#readme}

A research repository is not a library. Its front page is read by three different people at three
different moments — a collaborator deciding whether the question is worth anything, a successor
needing to reproduce it, and a reader who only wants the answer. So the README is **staged**: the
required section set changes with the Thesis state, and the order changes with it.

| stage | required sections, in order | may not contain |
|---|---|---|
| **exploring** | Title · Abstract (the question, in one paragraph) · Method (planned approach and why) · Status · Owner and dates · Links | results, numbers, conclusions |
| **active** | Title · Abstract · Claims and protocol (frozen revisions, falsifier, decision rule) · Data (pins, fingerprints, completeness) · How to reproduce · Current evidence (provisional, labelled) · Method · Status · Links | unlabelled conclusions; numbers without a Finding id |
| **concluded** | Title · Abstract (rewritten to state the answer) · Results (per-Claim verdict, tier, and what it does **not** establish) · Data (provenance, gaps, fidelity) · Reproduction recipe (exact revisions and pins) · Method · Limitations · Citation · Links | results without a cited Verdict; a "Data" section without pins |
| **retired** | as concluded, frozen, plus Final record (release artifact pointer) and Superseded-by | anything still moving |

Three rules make it enforceable:

1. **A section may not appear before its evidence exists.** Results require Verdicts; Data requires
   pins; Reproduction requires runs. `check` fails closed when a section is present without its object,
   and `doctor` warns when a required section for the current stage is missing or still a placeholder.
2. **Results cite Verdicts, one line each** — claim, verdict, tier, and the one-sentence
   does-not-establish. A results section whose bullets cite nothing is a finding, not prose.
3. **The abstract is rewritten at conclusion.** At `exploring` it states the question; at `concluded`
   it states the answer with its tier and its limits. A README whose abstract still asks the question
   after the Thesis is concluded is a stage failure, not a style issue.

At `release publish` the README is snapshotted into the Release, so the version a reader sees in three
years is the one that was validated — not whatever was edited afterwards.

All research prose lives under `notes/` — the thesis note, finding prose, reviews, dated notes and
`notes/HANDOVER.md` (the state document: resume sections, freshness against the latest run and
Release). Only `README.md` sits at the root, because it is the front page on both hosts, and `docs/`
never exists in a research repository (§2.3).

`notes/` is **non-authoritative**: a finding note may report numbers and discuss results, and nothing
in it is stage-checked — the contract below is enforced on the root `README.md` alone. The one thing
notes may not do is become a second front page: a `notes/README.md` is a `doctor` warning
(`README.DUPLICATE`), not a check failure.

## 8. The manifest {#manifest}

One file at the repository root. Schema 3.

```toml
schema   = 3
id       = "RES-012"
slug     = "marbles-towhee"
title    = "Marbles-Towhee quoting policy"
thesis   = "active"                 # exploring|active|pivoted|concluded|retired
template = "res-v3"
tool     = "julian 0.3.0"
created  = "2026-12-07"

[host]                              # set by init; transport is out of scope (§2.2)
mode = "github"                     # github|hf|both
code = "github:owner/res-012-marbles-towhee"
data = "hf:owner/res-012-marbles-towhee"

[study]                             # optional; doctor treats these paths as managed code
code = ["sweep_depth/", "pyproject.toml"]

[[claim]]
id        = "C1"
rev       = 2
state     = "frozen"                # draft|frozen|adjudicated|superseded|withdrawn
statement = "Requotes are gated on a per-rung relative band behind the own-side touch."
falsifier = "Any band width at which replace counts are indistinguishable from theta=0."
decision  = "accept if edge at theta>=0.2 exceeds fill-loss cost at the 95% CI"
protocol  = "<digest of the frozen evaluation protocol>"
anchor    = "tag:freeze/res-012/C1/rev2"
sha256    = "<64 hex of statement+falsifier+decision+protocol>"
supersedes = "C1@rev1"

[[probe]]
id      = "P1"
subject = "pin:cap2_20261016"       # pin:<name> | dependency:<id> | thesis
question = "Is the bbo channel sampled at 0.1 s and not 5 s?"
state   = "confirmed"               # declared|confirmed|refuted|expired
result  = "median inter-arrival 0.11 s over 2.6M messages"
evidence_sha256 = "<64 hex>"

[[data]]
name = "cap2_20261016"
collection = true
sha256 = "<64 hex of the collection manifest>"
bytes = 1043000000
complete = true; gaps = []
fidelity = "0.1 s bbo, venue 1 s sweep"
formats = { archive = "<digest>", working = "<digest>" }
parents = []; producer = ""
replicated = true; verified = true
remote = "hf:owner/res-012-marbles-towhee/data/cap2/"

[[data]]                            # derived artifact
name = "cap2_1s_rows"; parents = ["cap2_20261016"]; producer = "run:2026-12-08T10:12Z-ab12"
sha256 = "<64 hex>"; bytes = 220000000; replicated = true; verified = true

[[requires]]                        # release | pin | engine
kind = "release"; repo = "github:owner/res-004-mev"; release = "r3"
sha256 = "<64 hex>"

[[run]]
id = "2026-12-08T10:12Z-ab12"; class = "confirmatory"   # exploratory|confirmatory|verification
claim = "C1@rev2"; code_rev = "a1b2c3d"; tree = "clean"
slice_sha256 = "<64 hex of window/universe/filters/seed/exclusions>"
pins = ["cap2_20261016", "cap2_1s_rows"]
tier = "proxy"; ablations = []
outputs_sha256 = "<64 hex>"
state = "verified"; verifies = ""
supersedes = ""; why = ""           # why: cosmetic|bug

[[release]]
id = "r1"; at = "2026-12-09"; claims = ["C1@rev2"]
artifact = "hf:owner/res-012-marbles-towhee/releases/r1.json"
manifests = { "2026-12-08T10:12Z-ab12" = "<digest>" }
readme_sha256 = "<64 hex of the README as published>"
state = "published"                 # published|superseded|retracted

[handover]
document = "DOC2"; updated = "2026-12-09"; fresh_against = "r1"

[tags]
venue = ["hyperliquid"]; asset = ["equity"]; method = ["market-making"]
```

The validator enforces: shapes and enums; every fingerprint 64-hex; collection pins carry a manifest
fingerprint; a verified pin is replicated; a frozen Claim carries a protocol digest and an anchor; a
confirmatory run names a frozen claim revision, a clean tree, its pins and its slice; a verification run
names exactly one source run; a published Release cites only adjudicated Claims, verified pins, durable
Finding outputs, the manifest digests in force and the README digest; a Handover is fresh against the
latest Release; the README carries the section set its stage requires; no claim revision, run id or
release is edited after publication.

## 9. Command contracts {#commands}

| verb | purpose | exit | network |
|---|---|---|---|
| `init <slug> --host github\|hf\|both` | create locally, record hosts, first commit | 0 / 2 | none |
| `new claim\|probe\|pin\|run\|dependency\|finding\|verdict\|review\|release\|doc` | spawn one object, next free id (`new claim --rev <ID>@<rev> [--supersedes <ID>@<rev>]` mints the next claim revision; `new finding --run/--claim/--tier` and `new verdict --claim/--findings/--outcome/--tier` write their fields) | 0 / 2 | none |
| `freeze <claim>@<rev>` | require falsifier, decision rule and protocol; commit; write the anchor; idempotent if identical | 0 / 2 | none |
| `probe confirm\|refute <id>` | record an apparatus result; refutation cascades append-only | 0 / 2 | none |
| `pin add\|verify\|gaps` | record a pin (single or collection), verify parents, verify local and remote | 0 / 2 | verify only |
| `claim supersede <ID>@<rev> \| diff <a> <b>` | move a claim revision to superseded (anchor kept); show every field and the protocol leaf diff between two revisions | 0 / 2 | none |
| `verdict accept <ID> --outcome accept\|refute\|inconclusive` | accept a proposed Verdict and record its typed outcome; judged by the same rules `check` prints | 0 / 2 | none |
| `run record\|verify\|hash` | index a run from its manifest; attach a verification run; print code_rev/tree/slice_sha256/outputs_sha256 | 0 / 2 | none |
| `check` | the eight fail-closed rules, manifest integrity and the README stage contract | 0 clean / 2 finding | none |
| `doctor` | check plus unmanaged files, template drift, stale runs and handover, repo size, duplicate ids | 0 / 2 | none |
| `readme [--stage STAGE] [--write]` | render the README section skeleton for a thesis stage to stdout, or replace README.md with it | 0 / 2 | none |
| `release publish <id>` | gate on durability, digests, verdicts and README; write the immutable artifact locally | 0 / 2 | none |
| `retire --reason` | gate on final Release and verified pins; mark read-only | 0 / 2 | none |
| `handover touch` | record the state document's freshness: `updated` = now (UTC), `fresh_against` = the latest Release or `--against` | 0 / 2 | none |
| `reopen <id>` | return a concluded or retired Thesis to active, appending history | 0 / 2 | none |
| `catalog` | rebuild the derived index; report id collisions | 0 | none |
| `attach` | metadata into the manifest | 0 / 2 | none |
| `adopt --scan <root>` | bring an existing directory into the model without inventing content | 0 / 2 | none |
| `alias` | record a repository rename so old citations resolve | 0 / 2 | none |
| `data status` | what a dataset resolves to on this machine, per pin; offline | 0 | none |
| `data fetch` | pull the pinned members into the data root, on consent, and verify them | 0 / 2 | the only byte-moving verb |
| `data init` | write a dataset repository skeleton from the study's pins | 0 / 2 | none |
| `data adopt` | record a machine-local checkout so a dataset resolves without a fetch | 0 / 2 | none |

`gate` is read-only and always available: it prints the verdict for a transition without performing it.
There is deliberately **no `push`, `pull` or `sync` verb**: transport is out of scope (§2.2).
The single byte-moving verb is `data fetch`, which pulls into the data root and never publishes
(§2.2, amended 2026-12-11).

## 10. Hosting and durability {#hosting}

- GitHub holds code, documents and manifests in the megabytes; `--host hf` repositories keep the same
  discipline inside the dataset repo.
- The artifact host holds bytes; `pin verify` re-hashes remotely. julian reads, never writes.
- **Finding-cited outputs must be durable at Release**, not only at retirement.
- **Retirement** cannot succeed while a pin is single-copy, unverified, or a Finding-cited output is
  local-only. The remote is archived read-only (by whatever tool owns transport) and the final Release
  artifact — Thesis, Claims, Verdicts, tiers, pin fingerprints, manifest digests, README digest — is
  published to the artifact host. That artifact is the permanent record.
- Rejected: permanent tombstones inside a derived catalogue (§15 item 10, §16 Q1).

## 11. Catalogue {#catalog}

A local seed lists repositories; `adopt --scan` finds unlisted ones. `catalog` writes a machine index
and a human table: id, slug, host mode, Thesis state, README stage, Claims and states, per-Claim top
tier, pin counts, unverified and partial pins, latest Release, probe refutations, handover freshness,
tags. Deleting and rebuilding must reproduce it. **Ids are minted locally**, so the catalogue reports
duplicates and refuses to treat either as authoritative.

## 12. Non-functional requirements {#nfr}

| id | requirement | proof |
|---|---|---|
| NF1 | `julian --help` imports no analysis library | a test asserts the import set |
| NF2 | startup under 120 ms (fastest of five runs; the check skips only when the interpreter's own startup exceeds 70 ms, i.e. the machine is loaded) | `make smoke` |
| NF3 | dependency allowlist `click`, `tomlkit`; anything else import-on-demand | test |
| NF4 | Python ≥ 3.11, `uv tool install`, no daemon | CI |
| NF5 | an unimplemented verb exits 2 naming its card | parametrised test |
| NF6 | writes nothing outside the repo except the seed and `--out` | review + `doctor` |
| NF7 | every manifest and README a Release cites is digest-verified | release gate |
| NF8 | no verb alters the study repository's git state or writes to any remote; byte movement is
confined to a pull into the data root | sandbox diff + subprocess ledger over the surface |

## 13. Acceptance criteria for v1.0 {#acceptance}

1. `init --host github` and `init --host hf` both produce a repository where `check` exits 0 offline,
   with the same manifest except `[host]`.
2. A frozen Claim edited afterwards fails on the anchor, naming the anchor.
3. A confirmatory run from a dirty tree is refused.
4. A confirmatory run citing a pin whose bytes changed fails, naming the pin and both fingerprints.
5. A derived pin whose parent is invalidated invalidates the runs consuming it.
6. A refuted probe invalidates the confirmatory runs that depended on it, their Findings and the
   Verdicts citing them.
7. A Verdict above its weakest Finding's tier is refused.
8. A Finding citing an exploratory or incomplete run cannot be attested.
9. `release publish` with a local-only Finding output or an unverified pin is refused and names it.
10. `release publish` with the README at the wrong stage (no Results section with cited Verdicts) is
    refused and says which section is missing.
11. `retire` with one unreplicated pin is refused and names it.
12. A run manifest edited after its Release is detected by digest.
13. Deleting the catalogue index and rebuilding it reproduces it byte-for-byte.
14. Two repositories claiming one id are reported as a duplicate; neither is authoritative.
15. `reopen` restores an active Thesis with its history intact.
16. An agent given a card and the repository can complete a confirmatory run and a Findings table
    without inventing a path.
17. `init` into a directory holding `.david/` or `docs/requirements/` is refused and names the
    boundary; a fresh scaffold contains no `docs/` directory at all, no `.david/` and no `AGENTS.md`,
    and every markdown file it writes other than `README.md` lives under `notes/` (PRD §2.3).

## 14. What the tool refuses to do {#refusals}

Run launching or dispatching, entrypoint registries, data ingestion or conversion, cache management,
push/pull/LFS/remote creation, findings generation, domain-specific venue semantics, deployment
lifecycles, a central mutable database, hosted truth services, pre-registration gates on exploration,
and any in-place rewrite of a frozen Claim, a published Release or an invalidated Finding. It also
refuses to be a second governance tool in a product repository: no scaffolding into a david
workspace, no `docs/` directory at all, no `.david/` and no `AGENTS.md` (§2.3).

## 15. Decisions taken from the consultations {#decisions}

| # | Proposal | Ruling |
|---|---|---|
| 1 | Separate Thesis identity from versioned Claims | **adopted** (v2) |
| 2 | Delete `Requirement` from the research object model | **adopted**, with the §6.1/§19 distinction |
| 3 | Delete the authored catalogue entry | **adopted** |
| 4 | Exploratory vs confirmatory runs | **adopted**, extended in v3 with a **verification** class |
| 5 | Freezes anchored in append-only history | **adopted** |
| 6 | Dependencies pin Releases only | **reversed in v3** — a Dependency may pin a Release, a verified remote pin, or an external engine revision. What survives: never a mutable ref, a local path, or a dirty engine |
| 7 | Recount gates scaled by tier | **superseded** — the recount is a verification run class, required before any attestation |
| 8 | Verify Findings, never generate them | **adopted** |
| 9 | Per-object lifecycles | **adopted** |
| 10 | Catalogue-versus-tombstone | **adopted with a different resolution** — the permanent record is the published Release artifact (§10) |
| 11 | Add **Probe** as an object | **adopted** (v3) |
| 12 | Pins: collections, gaps, fidelity, format equivalence, parents, producer, read slice | **adopted** (v3, §6.6) |
| 13 | Clean tree for confirmatory and verification runs | **adopted** — no dirty-tree exception in v1 |
| 14 | Protocol lock inside the Claim revision | **adopted** |
| 15 | Probe gating covers declared probes and probes on consumed pins/engines | **adopted** |
| 16 | Finding-output durability at Release | **adopted** |
| 17 | Handover: warn mid-study, fail closed at Release/conclusion/retirement | **adopted** |
| 18 | Drop the single Thesis-level evidence tier | **adopted** |
| 19 | Run completion states and typed supersession | **adopted** |
| 20 | Cross-Thesis capture reuse via Dependency on a verified remote pin | **adopted** |
| 21 | Staged README with a section contract per Thesis stage | **adopted by the owner** (v3, §7) |
| 22 | Two init modes: GitHub repository or HuggingFace repository | **adopted by the owner** (v3, §2.1) |
| 23 | Push/pull and remote management out of scope | **adopted by the owner** (v3, §2.2); no `push`/`pull`/`sync` verb. **Amended 2026-12-11 (D1 = B):** `data fetch` is the one pull-only exception, into the data root only |
| 24 | A research repository is never a david workspace | **adopted by the owner** (v3, §2.3): `init` refuses `.david/` or `docs/requirements/`, julian writes no `docs/` at all, `doctor` reports the violation |
| 25 | Research prose lives under `notes/`, never `docs/` | **adopted by the owner** (v3, §2.3, §7): `docs/` is david's namespace; only `README.md` stays at the root, because GitHub renders it and HuggingFace requires the dataset card there |

## 16. Open questions {#questions}

1. **Deletion policy.** If a remote may ever be deleted, the published-Release record needs an
   append-only ledger. Is read-only archival guaranteed, or is a ledger required?
2. **Reviewer independence.** Does a Review require a different agent or person from the author, and
   what establishes independence in practice?
3. **Verdict ownership.** Verdicts are proposed by the worker and accepted by the owner. Does the tool
   enforce that separation, or only record who did which?
4. **Verification authorship.** Must a verification run come from a different worker as well as a
   different code path?
5. **ID minting.** Local ids can collide offline. Accept catalogue-reported duplicates, or add a global
   mint that the principles currently forbid?
6. **Probe expiry.** Does an expired probe block new confirmatory runs, or only warn?
7. **README length.** Should the staged README have a hard line cap, or is section contract enough?

## 17. What this PRD cannot enforce {#limits}

- **Prose numbers.** A verifying tool cannot stop a number being typed into prose; the release gate can
  require that every headline number has a Finding object, not that the prose matches.
- **What a script read.** A run declares its pins and slice; nothing proves the script read nothing
  else. Detection is review plus the digest at release.
- **Prose truthfulness.** The README contract checks sections and citations, not whether a sentence is
  honest. That is the Review's job.
- **Environment reproducibility.** The manifest records it; whether it resolves in a year is the
  repository's problem, reported as unverifiable rather than assumed.

## 18. Roadmap {#roadmap}

| cut | contents | card |
|---|---|---|
| 0.1.0 | scaffold: package, CLI surface, tests, david, CI | done |
| 0.2.0 | schema 3, `init` in both host modes, the template with the staged README, `check` on manifest integrity | `t_fdf8b320`, `t_42c282bf` |
| 0.3.0 | pins (collections, lineage, gaps), `freeze` with protocol, probes | `t_42c282bf` |
| 0.4.0 | `run record/verify`, verification class, tiers and ablations, README stage gate | `t_42c282bf` |
| 0.5.0 | `catalog`, `adopt`, duplicate detection, `alias` | `t_e429eef2` |
| 0.6.0 | `release publish`, `retire`, `reopen`, `attach` | `t_c1f9a7f5`, `t_a1a503f9` |
| 1.0.0 | pilot: one real study adopted end to end | `t_a36129df` |

## 19. Corpus note {#corpus}

This repository's david corpus carries the **tool's** requirements (`R#`), which are different objects
from a research's Claims and live only here. Research repositories carry Theses, Claims, Probes and the
rest of §6 — and no requirements.

That is the boundary of §2.3 in practice: this repository is a product repo (david, `docs/requirements`,
`docs/supporting`, `AGENTS.md`), and a research repository is not. Nothing is shared between the two
governance models — not a document id (`DOC1` is david's here and would be julian's there), not a front
page, not a directory. An agent that cannot find `RESEARCH.toml` is in a product repo; an agent that
finds `.david/` in a research repo has crossed a line the tool refuses to cross.
