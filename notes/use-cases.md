# Use cases — "what happens if…" against the CLI

Purpose: before any implementation, every plausible situation must have a named answer and a verb
that produces it. A case with no verb is a hole in the command surface, not a missing test.

Status legend: **settled** = PRD §6–§9 answers it; **pending** = waits on a decision (memo 2 / PRD
§15); **gap** = the model has no object or the CLI has no verb that can express it.

Each case states the preconditions, the expected behaviour (which verb, which exit, what the message
must contain), and the invariant it protects.

## A. Probes (instrument validation)

| id | what happens if… | expected | verb | status |
|---|---|---|---|---|
| A1 | a probe later contradicts an assumption a confirmatory run relied on | runs that declared the probe are marked invalidated; their findings invalidated; verdicts citing them invalidated; the release is retracted, never edited | `check` reports it; `probe` records the contradiction | pending (H1) |
| A2 | a confirmatory run declares a probe that has no result yet | run cannot be verified; message names the probe, not the file | `check` | pending (H1) |
| A3 | a probe result arrives *after* the runs it affects | allowed, append-only: the probe is recorded now, the invalidation propagates now, nothing is back-dated | `check` | pending (H1) |
| A4 | the same probe is answered twice with different results | second answer supersedes the first; runs depending on the first are invalidated; both answers remain resolvable | `check` | pending (H1) |
| A5 | a probe is about a market or feed that no longer exists | probe carries an expiry; an expired probe can no longer gate new confirmatory runs, but does not invalidate past ones | `check` | pending (H1) |
| A6 | an agent writes "we verified the feed is 1 s" in a Document and cites it as a precondition | Document is recorded, not enforced: the run that leans on it cannot be confirmed until the probe exists | `check` | gap — prose can still be cited by a human |

## B. Data pins and lineage

| id | what happens if… | expected | verb | status |
|---|---|---|---|---|
| B1 | the bytes behind a pin change on disk | check fails, exit 2, naming the pin and both fingerprints | `check` | settled |
| B2 | the remote copy is missing or has a different fingerprint | `pin verify` fails; any release or retirement citing it is refused | `pin verify` | settled |
| B3 | a run reads a raw path directly and never records the pin | the run cannot be confirmatory; the manifest is refused at verify | `check` | settled in principle, **gap in detection**: nothing can prove what a script read |
| B4 | a run consumes a derived table that has no pin of its own | confirmatory run refused; the derived artifact must be pinned first, naming its parent | `check` | pending (H3) |
| B5 | a parent pin is corrupted or superseded | every derived pin descending from it is invalidated transitively; runs consuming them are invalidated | `check` | pending (H3) |
| B6 | two Theses want the same capture | second Thesis must not copy the bytes; it cites the first Thesis's pin or release | `check` | pending (memo 2 / §15 Q2) |
| B7 | a capture is a set of files and one is lost | a pin covers a set, not a single file: the fingerprint is over the set manifest, so partial loss fails the pin | `pin verify` | gap — a pin is modelled as one file |
| B8 | an upstream vendor revises the data | a new pin is minted; old runs keep the old pin; check must not report the old pin as wrong | `check` | settled |
| B9 | a pin is recorded but never consumed by any run | allowed (it is a declaration); `doctor` reports it as unused, not an error | `doctor` | settled |

## C. Claims and freezes

| id | what happens if… | expected | verb | status |
|---|---|---|---|---|
| C1 | a frozen claim's body is edited | check fails and names the **anchor**, not the file | `check` | settled |
| C2 | a freeze is attempted without a falsifier or decision rule | refused, exit 2, naming the missing element | `freeze` | settled |
| C3 | the same revision is frozen twice | second attempt is a no-op (idempotent) if the body is identical, refused if it differs | `freeze` | gap — idempotency unspecified |
| C4 | a claim is superseded after findings exist | findings stay valid for the old revision; the new revision needs its own confirmatory run before any verdict | `check` | settled |
| C5 | a claim is withdrawn after a verdict was accepted | the verdict becomes superseded, not deleted; the thesis may continue on other claims | `check` | gap — withdrawal after adjudication unspecified |
| C6 | a draft claim is edited repeatedly before freeze | allowed; nothing is anchored until freeze | — | settled |

## D. Runs

| id | what happens if… | expected | verb | status |
|---|---|---|---|---|
| D1 | a finding cites an exploratory run | attestation refused; message says the run is exploratory | `check` | settled |
| D2 | a confirmatory run is created from an uncommitted working tree | refused: a confirmatory run must bind a code revision, so a dirty tree cannot be confirmatory | `check` | pending — mirrors quantlab's `git_dirty` flag |
| D3 | a run directory is hand-made with no manifest | check errors; doctor lists it as unmanaged | `check`, `doctor` | settled |
| D4 | a run is killed and stays `running` forever | doctor reports it as stale after a threshold; it can never be verified | `doctor` | gap — no staleness rule |
| D5 | a confirmatory run's claim revision is superseded later | the run remains valid for its own revision; a verdict on the new revision needs a new run | `check` | settled |
| D6 | the same analysis is re-run with identical inputs | two runs, identical fingerprints; allowed; the release cites one explicitly | — | settled |
| D7 | a run's environment is not reproducible months later | the manifest records the environment; check reports the run as unverifiable rather than pretending | `check` | pending — what constitutes the environment record |

## E. Findings

| id | what happens if… | expected | verb | status |
|---|---|---|---|---|
| E1 | a finding names no run | check fails | `check` | settled |
| E2 | a finding names two runs | refused: exactly one run per finding | `check` | settled |
| E3 | an agent types a number into FINDINGS prose and does not attach a finding object | **not detectable** by a verifying tool; the release gate can only require that every headline number has a finding object, not that prose omits numbers | `check` | gap — accepted limitation, must be stated in the PRD |
| E4 | a finding's run is later invalidated | the finding is invalidated; every verdict citing it cannot stay accepted | `check` | settled |

## F. Verdicts

| id | what happens if… | expected | verb | status |
|---|---|---|---|---|
| F1 | a verdict has no does-not-establish section | refused | `check` | settled |
| F2 | a verdict cites a finding that is provisional, not attested | refused | `check` | settled |
| F3 | a second verdict is proposed for the same claim | exactly one active; the earlier becomes superseded, history intact | `check` | settled |
| F4 | the worker who produced the finding accepts the verdict | allowed unless independence is enforced — today only recorded | `check` | pending (§15 Q4) |
| F5 | a verdict is accepted and then new contradicting evidence arrives before release | verdict invalidated; claim returns to frozen; the thesis stays active | `check` | settled |

## G. Releases and retirement

| id | what happens if… | expected | verb | status |
|---|---|---|---|---|
| G1 | a release is published while a pin is unverified | refused, exit 2, naming the pin | `release publish` | settled |
| G2 | a release cites an unadjudicated claim | refused, naming the claim | `release publish` | settled |
| G3 | a published release's run is later invalidated | release becomes retracted (or is superseded by a corrective release); Theses that pinned it are flagged stale | `check` | settled |
| G4 | retirement is attempted with one single-copy pin | refused, naming the pin | `retire` | settled |
| G5 | a retired repository is later deleted from GitHub | the published release artifact on the artifact host still resolves; the catalogue may forget the repo but the artifact does not | — | pending (§15 Q1: ledger or not) |
| G6 | a retired thesis must be reopened | allowed: state returns to active; the retirement record stays as history | `check` | gap — reopen is not in the command surface |
| G7 | a release artifact is written but the tag/history is rewritten afterwards | detection requires the release artifact to be hashed and recorded outside the repository | `check` | gap — release hashing unspecified |

## H. Catalogue and identity

| id | what happens if… | expected | verb | status |
|---|---|---|---|---|
| H1 | the index is deleted and rebuilt | byte-identical result | `catalog` | settled |
| H2 | two repositories mint the same `RES-XXX` id | **collision is possible**: ids are minted locally with no global counter. The catalogue must report the duplicate and refuse to count either as authoritative | `catalog` | **gap — product decision needed** |
| H3 | an existing directory with research content is adopted | adopt records it and synthesises nothing: no claim is invented, existing prose becomes a Document, existing runs are adopted only if their manifests validate | `adopt` | pending |
| H4 | a repository moves hosts (GitHub → HF) | host change is recorded; pins still verify against the artifact host, which is unchanged | `sync` | settled |
| H5 | a repository is renamed | slug is immutable in identity; the rename is recorded as an alias so old citations resolve | `check` | gap — no alias rule |

## I. Agent behaviour (the real adversary)

| id | what happens if… | expected | verb | status |
|---|---|---|---|---|
| I1 | an agent scaffolds a repository by hand, bypassing julian | pre-commit hook or `doctor` reports it as unmanaged; CI fails on it | `doctor` | settled in intent, **gap in enforcement**: nothing stops it locally |
| I2 | an agent edits a run manifest after the fact | undetectable unless manifests are hashed into the release — then the release check fails | `check` | gap — manifest hashing unspecified |
| I3 | an agent freezes a claim, edits the body, and rewrites the metadata hash | the append-only anchor still disagrees; check fails on the anchor | `check` | settled |
| I4 | an agent runs `retire` to escape a failing check | refused: retirement requires a published release, which requires the checks that were failing | `retire` | settled |
| I5 | an agent copies a 1 GB capture into the repository | `doctor` warns on repository size; the release gate refuses an unpinned blob | `doctor` | settled in intent, **gap in the size threshold** |
| I6 | an agent runs every verb in a loop to "make it green" | state transitions are one-way and evidence-bound; there is nothing to loop that produces evidence | — | settled by design |

## Summary after PRD v3

Six of the gaps below are now closed by the design; four remain, and two are accepted limits.

**Closed by v3** — probes exist as an object with refutation cascading to runs (A1–A5); pins carry
collections, gaps, fidelity, parents and a producer, and a run records the slice it read (B3, B4, B5,
B7); duplicate ids are reported by the catalogue instead of being silently trusted (H2); the missing
verbs — reopen (G6), alias (H5), idempotent freeze (C3) — are in the command surface; dirty-tree
confirmatory runs are refused (D2); the recount is a verification run class (D5/F4); handover
freshness, typed supersession, protocol locks and tier monotonicity are all gates.

**Still open (owner decisions)** — deletion policy and therefore whether a ledger exists (G5); reviewer
and verification independence (F4); id minting if the catalogue-reported duplicate is not enough (H2).

**Accepted limits** — a verifying tool cannot stop numbers appearing in prose (E3), and cannot prove
what a script actually read (B3). Both are stated in the PRD §17 rather than papered over. Withdrawal
after adjudication (C5) is allowed but its propagation is unspecified until implementation.

## J. The front page (README by stage)

| id | what happens if… | expected | verb | status |
|---|---|---|---|---|
| J1 | a repository has results but no Data section | refused at release; the section is required by the concluded stage | `check`, `release publish` | settled (§7) |
| J2 | the README is still written as a proposal after the Thesis is concluded | stage failure: the abstract must state the answer, with tier and limits | `check` | settled (§7) |
| J3 | a Results bullet cites no Verdict | refused; each line names claim, verdict, tier and does-not-establish | `check` | settled (§7) |
| J4 | a Data section exists while no pin does | refused: a section may not precede its evidence | `check` | settled (§7) |
| J5 | the README is edited after the Release that published it | the Release carries the README digest; the difference is detectable | `check` | settled (§7, NF7) |
| J6 | a researcher wants to keep a long narrative in the README | narrative belongs in a Document; the front page keeps its section contract | `doctor` | settled |
| J7 | the repository is `--host hf` and has no GitHub topics | the dataset card carries the metadata instead; the same tags are required | `attach` | settled (§2.1) |

## K. Beginning, transport and scope

| id | what happens if… | expected | verb | status |
|---|---|---|---|---|
| K1 | a Thesis is created for a data-heavy study with no service code | `init --host hf`: the whole repository is the HF dataset repo, artifacts under `data/` | `init` | settled (§2.1) |
| K2 | a code-heavy Thesis wants its bytes on a separate store | `init --host both`: GitHub holds code, the HF repo holds artifacts | `init` | settled (§2.1) |
| K3 | the owner expects julian to create the remote or push | refused by design: no push, pull, LFS or credentials; julian reads remotes, never writes them | — | settled (§2.2) |
| K4 | the artifact host is unreachable when a pin is verified | verification cannot complete; the pin stays unverified and blocks release — it is never assumed | `pin verify` | settled |
| K5 | a repository is moved to another host after publication | recorded as an alias; pins still verify against the artifact host, which did not move | `alias` | settled |
| K6 | an agent tries `julian sync` from habit | no such verb; the surface is closed and the error names the out-of-scope rule | — | settled (§2.2) |
| K7 | someone scaffolds a Thesis into a repo that already has `.david/` | refused, exit 2: two governance models, two `DOC1`s and two front pages cannot share a tree | `init` | settled (§2.3) |
| K8 | a scaffold grows a `docs/` directory, a `.david/` or an `AGENTS.md` | never written by julian: `docs/` is david's namespace, and `doctor` treats its presence as a boundary violation | `doctor` | settled (§2.3) |
| K9 | a research repo needs somewhere to put the thesis note and the handover | `notes/`: every markdown file except the root `README.md` lives there, so the two tools never share a directory | `init`, `new doc` | settled (§2.3, §7) |

