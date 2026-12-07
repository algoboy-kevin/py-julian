# Product Consultation Memo: Research Object Model for Julian

Julian owns research identity, lineage, durability, and lifecycle gates; each repository owns code, environment, and computation.

## 1. Object Inventory

| Object | One-Sentence Definition | What Breaks Without It | david Analogue |
|---|---|---|---|
| **Thesis** | An enduring investigation anchored to one repository with permanent identity and scope. | Studies scatter across workspaces and vanish on retirement. | No analogue (promotes project boundary to identity) |
| **Claim** | A versioned, falsifiable proposition inside a Thesis with a falsifier and decision criterion. | Agents reshape questions to fit observed numbers post hoc. | Closest to **R** (requirement becomes hypothesis) |
| **Dataset Pin** | An immutable reference to input data binding fingerprint, volume, provenance, and replication state. | Captures die with workspaces; runs cannot prove identical inputs. | No analogue |
| **Dependency** | A pinned cross-repository link to an upstream Release, Dataset Pin, or code artifact. | Reuse degrades into copy-paste or forces a monorepo. | No analogue |
| **Run** | An immutable execution record binding code revision, inputs, Dependencies, parameters, environment, and outputs. | Numbers detach from code and data and cannot be re-derived. | No analogue |
| **Finding** | A structured empirical result attributed to one Run and mapped to evaluated Claims. | Decisions rely on unverifiable chat summaries. | No analogue (elevates evidence to a reusable object) |
| **Verdict** | A hedged, evidence-tiered judgment on a Claim stating what Findings establish and exclude. | Proxy results pose as live conviction; negative results vanish. | No analogue (graded belief replaces binary pass) |
| **Review** | An independent methodological, replication, or adversarial check with severity and blocking authority. | Self-graded runs pass with lookahead bias or broken joins. | **REV** |
| **Document** | Non-authoritative prose capturing framing, domain notes, or handover context. | Readers lack framing, or prose poses as verified evidence. | **DOC** |
| **Release** | An immutable checkpoint freezing Claims, confirmatory Runs, attested Findings, accepted Verdicts, and verified Pins. | Downstream studies pin moving states; retractions lack targets. | Closest to release phase, elevated to immutable snapshot |

david's **F** and **S** have no analogue: engineering specifies capabilities to build, whereas research tests falsifiable propositions.

## 2. Relation Map

All relations are directed from Source to Target.

| Source -> Target | Relation | Cardinality | Enforcement |
|---|---|---|---|
| Thesis -> Claim | owns | 1:1..* | **Enforced** (confirmatory) |
| Claim -> Claim | refines/supersedes | 0..1:1 (acyclic) | **Enforced** |
| Thesis -> Dataset Pin | owns | 1:0..* | **Enforced** (confirmatory) |
| Thesis -> Dependency | declares | 1:0..* | **Enforced** (pin); **Recorded** (rationale) |
| Thesis -> Run | owns | 1:0..* | **Enforced** |
| Run -> Dataset Pin, Dependency | consumes | 0..*:0..* | **Enforced** (confirmatory); **Recorded** (exploratory) |
| Finding -> Run | derives from | 1..*:1 | **Enforced** |
| Finding -> Claim | evaluates | 0..*:1..* | **Enforced** |
| Verdict -> Claim | adjudicates | 1..*:1 | **Enforced** (one active) |
| Verdict -> Finding | cites | 1..*:0..* | **Enforced** (zero only if inconclusive) |
| Review -> Claim, Run, Finding, Verdict, Release | inspects | 0..*:1..* | **Enforced** (high severity blocks) |
| Release -> Thesis verified graph | snapshots | 0..*:1 | **Enforced** |
| Document -> Thesis, Claim, Finding, Verdict | contextualizes | 0..*:1..* | **Recorded** |

**Enforced** relations protect lineage and durability and fail closed; **Recorded** relations preserve context without gating exploration.

## 3. Lifecycle

One linear Thesis lifecycle is too coarse: exploration precedes locking a falsifier, and Claims progress independently. State belongs per object.

| Object | States | Promotion Evidence |
|---|---|---|
| **Thesis** | exploring, active, concluded, retired (reopenable) | *active*: frozen Claim. *concluded*: Claims adjudicated plus Release. *retired*: final Release, verified off-host Pins, read-only archive. |
| **Claim** | draft, frozen, adjudicated, superseded, withdrawn | *frozen*: falsifier, decision rule, append-only anchor. *adjudicated*: accepted Verdict. |
| **Dataset Pin** | local, replicated, verified, corrupted | *replicated*: off-host copy. *verified*: remote fingerprint matches local. |
| **Run** | exploratory; confirmatory: recorded, verified, invalidated | *recorded*: frozen Claim, code revision, pinned inputs, parameters, output fingerprints. *verified*: integrity clean plus recount at higher tiers. |
| **Finding** | provisional, attested, invalidated | *attested*: confirmatory verified Run, no blocking Reviews. |
| **Verdict** | proposed, accepted, superseded, invalidated | *accepted*: attested Findings, evidence tier, non-claims, no blocking Reviews. |
| **Review** | open, resolved, waived | *resolved*: fixed and re-checked. *waived*: owner attribution and rationale. |
| **Release** | published, superseded, retracted | *published*: accepted Verdicts, verified off-host Pins, no blocking Reviews. |

**Done:** Every active Claim holds an accepted Verdict (supported, falsified, or inconclusive), a Release is published with verified off-host data, and handover prose exists. Negative results are full outcomes.

**Research Release:** An immutable checkpoint at a decision boundary. One Thesis publishes sequential Releases as evidence climbs from descriptive to proxy, simulation, and live.

**Post-close invalidation:** History never overwrites. A post-hoc Review marks affected Runs and Findings *invalidated*, flipping citing Verdicts to *invalidated* and Releases to *retracted* (or *superseded* by a corrective Release). Downstream Theses pinning that Release flag stale.

## 4. Evidence Attachment and Invalidation

david pins evidence to file locations at a revision, breaking on refactors. Research mutates along code, data, and claim, making location pointers brittle.

Evidence binds to **immutable execution lineage**:
- **Findings bind to Run identity and output fingerprints**; the Run locks code revision, parameters, environment, and Dataset Pins, surviving refactors.
- **Verdicts bind to Claim revisions and attested Findings.** Revising a hypothesis spawns a superseding Claim; prior Findings stay valid for the old Claim only.
- **Data updates create new Dataset Pins**, preserving older Runs.
- **Freezes anchor in append-only history**, never solely inside rewritable metadata an agent can edit and re-hash.

**Must fail closed:**
1. Fingerprint mismatch on any Dataset Pin or Dependency, locally or remotely.
2. Finding with a missing, incomplete, exploratory-only, or invalidated Run.
3. Confirmatory Run or Verdict referencing an unfrozen or altered Claim.
4. Release or retirement with an unreplicated or unverified Dataset Pin.
5. Promotion facing an open high-severity Review or invalidated Dependency.

## 5. Granularity

**Defend one Thesis per repository, with one refinement.** One repository per enduring question ensures hermetic environments, independent retirement, and cloneability. Equating one Thesis with one permanently frozen Claim is too rigid: one repository houses one enduring question across Claim revisions and sub-claims.

- **Follow-on questions:** Mechanism refinements belong as child or superseding Claims in the same Thesis, yielding a new Release. A distinct hypothesis or strategy—even on identical data—needs a new Thesis citing the prior Pin or Release via Dependency.
- **Replications:** Fresh windows within one study are new Runs and Releases in the original Thesis. Independent replications are separate Theses pinning that Release as a Dependency.
- **Negative results:** Equal weight to positive results; falsified Releases stop dead-end reruns.
- **Second question:** Split once decision rule, consumer, or retirement horizon diverges; narrow or conclude the parent and spawn a new Thesis citing it.

## 6. Enforcement Boundary

| Layer | Scope |
|---|---|
| **Tool Enforces (Fail Closed)** | Unique Thesis identity; append-only Claim freeze before confirmatory work; fingerprint integrity; Run-to-Finding lineage; off-host replication before Release or retirement; blocking Reviews; mandatory non-claims on Verdicts. |
| **Process Advises (Warn Only)** | Exploratory hygiene; study plan structure; template drift; single-copy warnings during exploration; handover completeness; splitting a growing Thesis. |
| **Researcher Owns** | Languages, libraries, exploratory scripts, execution orchestration, statistical methods, and deciding when exploration is ready to freeze. |

The draft harms velocity in two places. First, **gating initial runs behind a formal plan and frozen thesis** ignores empirical discovery: inspecting noisy data precedes writing a meaningful falsifier, and early gates drive agents off-tool. Second, **mandating recounts on every study** penalizes descriptive work; recounts belong on simulation and live tiers.

## 7. Critique of the Draft Object List

- **Delete Requirement:** Category error. Requirements belong to david for software; research tests Claims against falsifiers.
- **Delete Catalogue Entry as an authored object:** The catalogue is derived from repositories; elevating a projection invites dual-store drift.
- **Reframe Tombstone:** Demanding both a derived catalogue and permanent Tombstones inside it is contradictory—rebuilding the catalogue erases Tombstones. Retirement must be a terminal Thesis state backed by its final Release on an archived read-only remote; only if physical deletion is allowed should an append-only Archive Ledger exist.
- **Separate Thesis from Claim:** Equating Thesis with one frozen claim deadlocks refinement. Thesis owns repo identity; Claim owns versioned propositions.
- **Add Dependency and Release:** Dependency is implied by cross-repo pins yet missing; Release enables immutable citation, evidence upgrades, and retraction.
- **Fix lifecycle flaws:** Freezes in rewritable metadata let agents defeat pre-registration in one edit; waterfall planning and universal recounts conflate exploration with confirmation.

## 8. Recommendations

1. **Separate Thesis identity from versioned Claims.** *Trade-off:* One extra layer. *Cost if wrong:* Repo sprawl or silent mutation.
2. **Split Runs into exploratory and confirmatory classes.** *Trade-off:* Exploratory runs cannot back Verdicts directly. *Cost if wrong:* Early gates drive agents off-tool; lax gates admit unattributed numbers.
3. **Anchor Claim freezes and Releases in append-only history.** *Trade-off:* Higher friction than mutable metadata. *Cost if wrong:* Agents rewrite hypotheses and fingerprints together.
4. **Restrict cross-repo Dependencies to immutable Releases.** *Trade-off:* Upstream studies must publish checkpoints first. *Cost if wrong:* Downstream work silently drifts.
5. **Resolve the Catalogue-versus-Tombstone contradiction.** Archive retired repos read-only so the catalogue stays derived, or add an append-only Archive Ledger. *Trade-off:* Keeping archived remotes. *Cost if wrong:* Rebuilds erase tombstones.
6. **Verify Finding attribution; never generate Findings.** *Trade-off:* Researchers emit outputs themselves. *Cost if wrong:* Computation creeps into julian, recreating the slow platform.
7. **Scale Review and recount gates by evidence tier.** Require recounts for simulation and live tiers, not descriptive work. *Trade-off:* Lighter early proof. *Cost if wrong:* Over-gating stalls discovery; under-gating exposes live capital.
8. **Require Verdicts per Claim with non-claims, honoring negative results equally.** *Trade-off:* Closure discipline. *Cost if wrong:* Proxy findings over-extrapolate, and dead ends get re-run.
9. **Propagate invalidation append-only and split static Thesis identity from append-only evidence records.** *Trade-off:* Retracted history stays visible; metadata splits by churn. *Cost if wrong:* Silent edits ruin auditability; run logs contend with identity.

## 9. What You Would Refuse to Build

- **Run launcher, workflow engine, or analysis runtime:** Recreates the heavy platform julian replaces.
- **Automated Findings generation:** Couples julian to domain formats and breaks hermeticity.
- **Central mutable database or hosted truth service:** Breaks offline-first operation and revives dual-store drift.
- **Pre-registration gates on exploration:** Destroys velocity and teaches agents to bypass julian.
- **In-place rewriting of frozen Claims, Releases, or invalidated Findings:** Erasing history destroys the ledger's purpose.
