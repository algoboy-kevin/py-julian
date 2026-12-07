# Product Consultation Memo #2: Reality Check Against QuantLab

Testing the PRD against the retired quoting-policy study and QuantLab (`RES-001`, `RES-003`, `research_runs.py`, `COOKBOOK.md`, `DATA_HUB.md`, `PMDATA_HF_ARCHIVE.md`, `RESEARCH_STATUS.md`) exposes thirteen holes. Fixing them reverses PRD choices—including one I backed in Memo #1: restricting Dependencies to Releases breaks shared captures and external engines immediately. The PRD also models Pins as single files, tolerates dirty confirmatory trees, folds recounts into Reviews, flattens multi-claim studies to one Thesis tier, and forbids zero-Claim exploration.

## 1. Hole Table

| Hole | Where it bites | Severity | Recommended fix | Cheaper alternative | Must fail closed |
|---|---|---|---|---|---|
| **H1. Probes have no object** | Instrument checks (cadence, clocks, fill bias in `RES-003`, readiness in `RES-001`) precede Claims and later invalidate studies. | blocking | First-class **Probe** on Pins, Dependencies, or Thesis; refutation invalidates Runs. | Claim-less Probe subtype of Run with preconditions. | Confirmatory Run or Finding with unconfirmed or refuted Probe. |
| **H2. Pin-to-run binding and slice undefined** | Inputs are partitioned archives (`RES-001`, `RES-003`) read via windows and exclusions (`plan.json`), not `experiment.yaml` lists. | blocking | Multi-file collection Pins; bind Runs to Pin names, selection slices, and read fingerprints. | Record Pin names, read fingerprints, and slice digest per Run. | Confirmatory Run with unpinned, mismatched, or missing fingerprints or slice. |
| **H3. Derived artifacts unmodelled** | Raw tapes feed converters and feature tables (`RES-001`, `RES-003`); archive and working formats differ (`DATA_HUB.md`). | blocking | Acyclic parent Pin links, producer identity, and format-equivalence attestation on Pins. | Parent digest and producer metadata with manual retraction. | Release or Finding using a derived Pin with missing or invalidated parent. |
| **H4. Thesis state coupled to Claim freeze** | Requiring a Claim while gating active state on freeze blocks pre-claim probing and pivots (`RES-003`). | should-fix | Allow zero Claims while exploring; scope conclusion to active Claims; add pivot/reopen states. | Allow zero Claims while exploring; scope conclusion to active Claims. | Concluding or retiring with any active Claim unfrozen or unadjudicated. |
| **H5. Independent recount lacks execution lineage** | `RES-001` (`FINDINGS.md`) and `RES-003` (`independent-audit.json`) rely on second-path recomputations bound to one Run (`research_runs.py`). | blocking | Add **verification** Run class bound to one completed Run, recording revision, coverage, and discrepancies. | Recount proof in Review naming exact source Run and discrepancies. | Promoting a confirmatory Run to verified without a clean zero-discrepancy verification Run. |
| **H6. Run crashes and supersession unmodelled** | Studies accumulate dead runs (`RESEARCH_STATUS.md`) and superseded runs from chart fixes to sizing bugs (`handover.md`). | blocking | Completion states (incomplete, failed, complete) and typed supersession separating cosmetic fixes from bug invalidations. | Failed, superseded, and invalidated states without supersession links. | Attesting a Finding from an incomplete, failed, invalidated, or bug-superseded Run. |
| **H7. Dirty working trees break code pins** | Nearly every QuantLab manifest pairs a commit hash with a dirty tree, breaking reproducibility. | blocking | Require clean committed trees for confirmatory and verification Runs; warn on dirty exploratory Runs. | Allow dirty confirmatory Runs only with a hashed, stored patch. | Recording a confirmatory or verification Run on a dirty tree. |
| **H8. Release-only Dependency blocks data and engines** | `RES-003` runs in an external engine repo with pinned wheels and shares archives before any Release. | blocking | Let Dependencies pin Releases, verified remote Pins, or pinned external engines; let Runs name an executor. | Remote Pins inside Pin; keep Dependency for Releases and engines. | Dependency targeting a mutable branch, unverified local path, or dirty engine. |
| **H9. Evaluation protocol unbound from Claim freeze** | In `RES-001` (`t9-method.md`) and `RES-003` (`hypothesis.md`), p-hacking hides in splits, filters, and snapping rules. | should-fix | Freeze an immutable evaluation protocol lock (splits, eligibility, thresholds) inside each Claim revision. | Log protocol deviations on confirmatory Runs and auto-downgrade to exploratory. | Attesting a confirmatory Finding whose Run altered frozen splits, eligibility, or thresholds. |
| **H10. Evidence tier and ablations missing on Run/Finding** | `RES-001` spans four tiers; `RES-003` runs zero-fee ablations (`experiment.yaml`). One Thesis tier lets ablated runs over-claim. | should-fix | Record tier and ablations on Run and Finding; enforce monotonicity to Verdict; show per-Claim tiers. | Ablation tags on Findings with warnings above proxy tier. | Accepting a Verdict above its weakest Finding or unresolved ablation ceiling. |
| **H11. Finding-cited outputs lack durability gate** | Bulk run outputs stay local (`RES-003`) while Findings cite digests; pruning orphans published tables. | should-fix | Require Finding-cited outputs in a Release to be tracked curated artifacts or verified off-host. | Enforce off-host verification of Finding outputs only at retirement. | Publishing a Release or retiring when Finding-cited outputs exist only locally. |
| **H12. Handover unchecked for completeness or staleness** | Fresh sessions missed newer runs until QuantLab added handover validation and staleness flags (`RESEARCH_STATUS.md`). | should-fix | Governed Handover role in Document with required resume sections and staleness checks. | Check Handover presence and freshness only at conclusion and retirement. | Concluding or retiring without a complete Handover updated after final Release. |
| **H13. Data gaps and empty runs unmodelled** | Frozen feeds exit empty (`COOKBOOK.md`); archives have vendor gaps (`PMDATA_HF_ARCHIVE.md`); empty slices emit zeros. | should-fix | Record completeness and known gaps on Pins; require Findings to report evaluated sample counts and exclusions. | Flag partial Pins at Release and warn on missing sample counts. | Attesting a zero-observation Finding (unless testing absence) or masking partial Pins as complete. |

## 2. Object Model Delta

### Objects to add
- **Probe**: Falsifiable instrument, feed, venue, or dataset check outside Claims. Without it, data defects remain prose and cannot retract Runs.

### Objects to change
- **Thesis**: Allow zero Claims while exploring, decouple active state from single-Claim freeze, add pivot/reopen states. Without it, pre-claim probing is illegal and pivots break.
- **Claim**: Freeze an immutable evaluation protocol lock per revision. Without it, prose freezes while splits and thresholds drift.
- **Dataset Pin**: Support multi-file collections, parent lineage, producer identity, format-equivalence attestation, fidelity, and gaps. Without it, partitioned archives and derived tables break lineage.
- **Dependency**: Pin verified remote Pins and external engines alongside Releases. Without it, shared captures and engines bypass governance.
- **Run**: Add completion states, **verification** class bound to one source Run, clean-tree checks, selection slices, external executor, ablations/tier, and typed supersession. Without these, dead, dirty, broken, or self-certified runs corrupt evidence.
- **Finding**: Record tier, ablations, sample coverage, and output durability. Without these, empty runs, over-claims, and orphaned tables ship.
- **Verdict**: Enforce tier monotonicity against Findings and ablations. Without it, ablated evidence poses as conviction.
- **Review**: Scope to methodological critique (including Probes), separate from recounts. Without separation, prose sign-off replaces recomputation.
- **Document**: Governed Handover role checked for completeness and freshness. Without it, new sessions act on stale state.
- **Release**: Verify Finding-cited output durability and expose per-Claim tiers. Without it, checkpoints stay fragile and misstate mixed studies.

### Objects to delete
- **None.** Keep all ten objects; drop only the single Thesis-level evidence tier.

## 3. Pin and Lineage Model

Resolving H2 and H3 separates **what bytes exist**, **how they were produced**, and **which slice a Run read**.

- **Beyond a fingerprint**: A Pin anchors a file or multi-file collection via a content-addressed manifest, recording host revision, completeness (complete vs partial with known gaps), fidelity/readiness, and lossless format-equivalence digests when archive and working formats differ.
- **Run-to-Pin binding**: Runs never cite raw paths or unverified configs; each records Pin names, read-time verified fingerprints, and an immutable **selection slice** (window, universe, filter, seed, exclusions).
- **Derived lineage**: Derived Pins declare acyclic parent links, producer identity (Run or Dependency), and transform parameters; upstream invalidation cascades downstream.
- **Cross-Thesis reuse**: Register a capture once as an off-host-verified Pin (in its Thesis or a data repo); other Theses consume it via a Dependency pinning that remote revision and manifest digest—never local copies or premature Releases.

## 4. Probe Model

A **Probe** is a falsifiable check of an instrument, feed, venue rule, converter, or dataset assumption—testing apparatus rather than a hypothesis.

- **Attachment**: Attaches to a Dataset Pin, Dependency, or exploring Thesis; never requires a Claim.
- **Gating**: Never blocks exploratory Runs. Confirmatory Runs fail closed when any required Probe on the Claim, Run, Pin, or engine Dependency is unconfirmed or refuted.
- **Refutation cascade**: Append-only. Disproving a confirmed Probe (e.g., fill bias vs prints, commit vs event clocks) marks it **refuted** with linked evidence, invalidating dependent confirmatory Runs and cascading to Findings, Verdicts, and Releases.
- **Anti-folklore record**: Stored immutably in the Thesis ledger, bound to execution, revision, and outputs—never chat or unlinked notes.

## 5. What QuantLab Got Right vs Wrong

### Must survive
- **Reusable selectors, unique identities**: Fresh identity per execution; crashes never overwrite history.
- **Second-path verification**: Independent recounts pinned to one exact Run without importing primary code.
- **Evidence discipline with non-claims**: Tiered findings preserving null results and non-claims (`FINDINGS.md`, `COOKBOOK.md`).
- **Honest data boundaries**: Fidelity, partial days, format equivalence, and vendor gaps (`DATA_HUB.md`, `PMDATA_HF_ARCHIVE.md`).
- **Governed orientation**: Validated handovers with staleness and dead-run checks (`RESEARCH_STATUS.md`).

### Must NOT be reproduced
- **Monorepo runtime and dispatcher**: Centralizing execution in `research_runs.py` added lag and cross-study coupling.
- **Unverified snapshots on dirty trees**: Logging `experiment.yaml` datasets while scripts read arbitrary paths faked provenance.
- **Sprawling mutable configs**: Packing evolving topics and superseded blocks into one `experiment.yaml` obscured lineage.
- **Ungoverned probe and handover sprawl**: Mixing checks, recounts, and analyses—and growing `handover.md` as a log—buried truth.
- **Production rollout inside studies**: Deployment bundles inside `RES-001` blurred research with operations.

## 6. Decisions the Owner Must Make

1. **Clean trees for confirmatory Runs?** (a) Fail closed on dirty trees; (b) allow dirty runs with hashed patch. *Recommendation:* **(a)**.
2. **Cross-Thesis capture reuse (PRD §15 Q2)?** (a) Wrap captures in Releases; (b) pin verified remote Pins via Dependencies. *Recommendation:* **(b)**—reverse PRD §14 item 6.
3. **Probe gating scope?** (a) Explicit preconditions only; (b) also fail closed on refuted Probes on consumed Pins/engines. *Recommendation:* **(b)**.
4. **Protocol lock placement?** (a) Frozen inside each Claim revision; (b) separate Protocol object. *Recommendation:* **(a)**.
5. **Finding-output durability gate?** (a) At Release; (b) at retirement only. *Recommendation:* **(a)**.
6. **Handover staleness enforcement?** (a) Warn mid-study, fail closed at Release/conclusion/retirement; (b) fail closed always. *Recommendation:* **(a)**.

## 7. What We Still Refuse to Add

- **Entrypoint registries or runners**: Repos execute code; Julian validates records only.
- **Data ingestion, conversion, or caches**: Data tools move bytes; Julian tracks Pins and lineage.
- **Domain-specific financial semantics**: Venue rules stay repo conventions expressed via Probes and ablations.
- **Deployment lifecycles**: Live rollouts and service configs belong outside Theses.
- **Central mutable databases**: Repo manifests and remote artifacts remain truth; indices stay derived.
