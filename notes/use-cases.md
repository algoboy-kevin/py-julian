# Use cases — "what happens if…" against the CLI

Purpose: before any implementation, every plausible situation must have a named answer and a verb
that produces it. A case with no verb is a hole in the command surface, not a missing test.

Status legend: **settled** = PRD §6–§9 answers it; **pending** = waits on a decision (memo 2 / PRD
§15); **gap** = the model has no object or the CLI has no verb that can express it.

Each case states the preconditions, the expected behaviour (which verb, which exit, what the message
must contain), and the invariant it protects.

Matrix status: **covered** = a test in `tests/test_use_cases_matrix.py` drives the CLI and
asserts the documented exit code and diagnostic code; the column carries its node id.
**covered (stub)** = the verb is still a declaration and the test asserts that it exits 2
naming its card — the row's rule is not implemented yet. **open** = no test, because the
behaviour is not implemented, needs the network or the owner; the reason is given.

## A. Probes (instrument validation)

| id | what happens if… | expected | verb | status | matrix |
|---|---|---|---|---|---|
| A1 | a probe later contradicts an assumption a confirmatory run relied on | runs that declared the probe are marked invalidated; their findings invalidated; verdicts citing them invalidated; the release is retracted, never edited | `check` reports it; `probe` records the contradiction | pending (H1) | covered — tests/test_use_cases_matrix.py::test_use_case[A1] (the retraction is reported as CASCADE.PROBE_RELEASE, not performed — G3) |
| A2 | a confirmatory run declares a probe that has no result yet | run cannot be verified; message names the probe, not the file | `check` | pending (H1) | covered — tests/test_use_cases_matrix.py::test_use_case[A2] (the blocking message names the probe, not a file) |
| A3 | a probe result arrives *after* the runs it affects | allowed, append-only: the probe is recorded now, the invalidation propagates now, nothing is back-dated | `check` | pending (H1) | covered — tests/test_use_cases_matrix.py::test_use_case[A3] (recorded now; no run manifest is rewritten) |
| A4 | the same probe is answered twice with different results | second answer supersedes the first; runs depending on the first are invalidated; both answers remain resolvable | `check` | pending (H1) | open — a second answer is refused (PROBE.IMMUTABLE), it does not supersede; claims.py:_record |
| A5 | a probe is about a market or feed that no longer exists | probe carries an expiry; an expired probe can no longer gate new confirmatory runs, but does not invalidate past ones | `check` | pending (H1) | open — schema 3 has no probe expiry, and no rule reads one |
| A6 | an agent writes "we verified the feed is 1 s" in a Document and cites it as a precondition | Document is recorded, not enforced: the run that leans on it cannot be confirmed until the probe exists | `check` | gap — prose can still be cited by a human | open — no verb reads a Document's prose; accepted limit (PRD §17) |

## B. Data pins and lineage

| id | what happens if… | expected | verb | status | matrix |
|---|---|---|---|---|---|
| B1 | the bytes behind a pin change on disk | check fails, exit 2, naming the pin and both fingerprints | `check` | settled | covered — tests/test_use_cases_matrix.py::test_use_case[B1] (check names the pin; pin verify prints both fingerprints) |
| B2 | the remote copy is missing or has a different fingerprint | `pin verify` fails; any release or retirement citing it is refused | `pin verify` | settled | open — a remote re-hash needs the artifact host; the matrix runs offline (the local half is B1) |
| B3 | a run reads a raw path directly and never records the pin | the run cannot be confirmatory; the manifest is refused at verify | `check` | settled in principle, **gap in detection**: nothing can prove what a script read | open — nothing can prove what a script read; accepted limit (PRD §17) |
| B4 | a run consumes a derived table that has no pin of its own | confirmatory run refused; the derived artifact must be pinned first, naming its parent | `check` | pending (H3) | open — no rule inspects a run's pins for an unrecorded derived pin; check only hashes [[data]] |
| B5 | a parent pin is corrupted or superseded | every derived pin descending from it is invalidated transitively; runs consuming them are invalidated | `check` | pending (H3) | covered — tests/test_use_cases_matrix.py::test_use_case[B5] (the descendant is a cascade warning; the consuming runs are not named) |
| B6 | two Theses want the same capture | second Thesis must not copy the bytes; it cites the first Thesis's pin or release | `check` | pending (memo 2 / §15 Q2) | open — waits on the owner decision (memo 2 / §15 Q2) |
| B7 | a capture is a set of files and one is lost | a pin covers a set, not a single file: the fingerprint is over the set manifest, so partial loss fails the pin | `pin verify` | gap — a pin is modelled as one file | covered — tests/test_use_cases_matrix.py::test_use_case[B7] (a lost member surfaces as PIN.MISMATCH over the set) |
| B8 | an upstream vendor revises the data | a new pin is minted; old runs keep the old pin; check must not report the old pin as wrong | `check` | settled | covered — tests/test_use_cases_matrix.py::test_use_case[B8] |
| B9 | a pin is recorded but never consumed by any run | allowed (it is a declaration); `doctor` reports it as unused, not an error | `doctor` | settled | open — doctor has no unused-pin rule (DOCTOR.SINGLE_COPY is about replication) |

## C. Claims and freezes

| id | what happens if… | expected | verb | status | matrix |
|---|---|---|---|---|---|
| C1 | a frozen claim's body is edited | check fails and names the **anchor**, not the file | `check` | settled | covered — tests/test_use_cases_matrix.py::test_use_case[C1] |
| C2 | a freeze is attempted without a falsifier or decision rule | refused, exit 2, naming the missing element | `freeze` | settled | covered — tests/test_use_cases_matrix.py::test_use_case[C2] |
| C3 | the same revision is frozen twice | second attempt is a no-op (idempotent) if the body is identical, refused if it differs | `freeze` | gap — idempotency unspecified | covered — tests/test_use_cases_matrix.py::test_use_case[C3] |
| C4 | a claim is superseded after findings exist | findings stay valid for the old revision; the new revision needs its own confirmatory run before any verdict | `check` | settled | open — a superseded revision turns the old confirmatory run into CLAIM.UNFROZEN; the old Findings are not kept valid |
| C5 | a claim is withdrawn after a verdict was accepted | the verdict becomes superseded, not deleted; the thesis may continue on other claims | `check` | gap — withdrawal after adjudication unspecified | open — withdrawal after adjudication is unspecified; no verb moves a Verdict to superseded |
| C6 | a draft claim is edited repeatedly before freeze | allowed; nothing is anchored until freeze | — | settled | covered — tests/test_use_cases_matrix.py::test_use_case[C6] |

## D. Runs

| id | what happens if… | expected | verb | status | matrix |
|---|---|---|---|---|---|
| D1 | a finding cites an exploratory run | attestation refused; message says the run is exploratory | `check` | settled | covered — tests/test_use_cases_matrix.py::test_use_case[D1] |
| D2 | a confirmatory run is created from an uncommitted working tree | refused: a confirmatory run must bind a code revision, so a dirty tree cannot be confirmatory | `check` | pending — mirrors quantlab's `git_dirty` flag | covered — tests/test_use_cases_matrix.py::test_use_case[D2] |
| D3 | a run directory is hand-made with no manifest | check errors; doctor lists it as unmanaged | `check`, `doctor` | settled | covered — tests/test_use_cases_matrix.py::test_use_case[D3] |
| D4 | a run is killed and stays `running` forever | doctor reports it as stale after a threshold; it can never be verified | `doctor` | gap — no staleness rule | open — RUN.STALE covers a recorded run, not a running one; nothing ages a running run |
| D5 | a confirmatory run's claim revision is superseded later | the run remains valid for its own revision; a verdict on the new revision needs a new run | `check` | settled | open — as C4: a superseded revision invalidates the run instead of keeping it valid for its own revision |
| D6 | the same analysis is re-run with identical inputs | two runs, identical fingerprints; allowed; the release cites one explicitly | — | settled | covered — tests/test_use_cases_matrix.py::test_use_case[D6] |
| D7 | a run's environment is not reproducible months later | the manifest records the environment; check reports the run as unverifiable rather than pretending | `check` | pending — what constitutes the environment record | open — no environment record is required or checked |

## E. Findings

| id | what happens if… | expected | verb | status | matrix |
|---|---|---|---|---|---|
| E1 | a finding names no run | check fails | `check` | settled | covered — tests/test_use_cases_matrix.py::test_use_case[E1] |
| E2 | a finding names two runs | refused: exactly one run per finding | `check` | settled | open — a finding entry has one run field; naming two is unrepresentable and unreported |
| E3 | an agent types a number into FINDINGS prose and does not attach a finding object | **not detectable** by a verifying tool; the release gate can only require that every headline number has a finding object, not that prose omits numbers | `check` | gap — accepted limitation, must be stated in the PRD | open — accepted limit: a verifying tool cannot detect numbers in prose |
| E4 | a finding's run is later invalidated | the finding is invalidated; every verdict citing it cannot stay accepted | `check` | settled | open — check orphans the Finding but has no rule that retires the Verdict citing it |

## F. Verdicts

| id | what happens if… | expected | verb | status | matrix |
|---|---|---|---|---|---|
| F1 | a verdict has no does-not-establish section | refused | `check` | settled | open — no rule requires does_not_establish |
| F2 | a verdict cites a finding that is provisional, not attested | refused | `check` | settled | open — a provisional Finding is not checked by any rule |
| F3 | a second verdict is proposed for the same claim | exactly one active; the earlier becomes superseded, history intact | `check` | settled | open — no one-active-verdict-per-claim rule |
| F4 | the worker who produced the finding accepts the verdict | allowed unless independence is enforced — today only recorded | `check` | pending (§15 Q4) | open — waits on the owner decision (§15 Q4); independence is only recorded |
| F5 | a verdict is accepted and then new contradicting evidence arrives before release | verdict invalidated; claim returns to frozen; the thesis stays active | `check` | settled | covered — tests/test_use_cases_matrix.py::test_use_case[F5] (the verdict is invalidated by cascade; the claim stays frozen) |

## G. Releases and retirement

| id | what happens if… | expected | verb | status | matrix |
|---|---|---|---|---|---|
| G1 | a release is published while a pin is unverified | refused, exit 2, naming the pin | `release publish` | settled | covered — tests/test_use_cases_matrix.py::test_use_case[G1] (gate release names the pin; release publish is a stub naming t_ba46b0e7) |
| G2 | a release cites an unadjudicated claim | refused, naming the claim | `release publish` | settled | covered (stub) — tests/test_use_cases_matrix.py::test_use_case[G2]; the citation rule is not implemented, so publish refuses with t_ba46b0e7 |
| G3 | a published release's run is later invalidated | release becomes retracted (or is superseded by a corrective release); Theses that pinned it are flagged stale | `check` | settled | open — the release engine is the other card's (t_ba46b0e7); retraction is not implemented on this branch |
| G4 | retirement is attempted with one single-copy pin | refused, naming the pin | `retire` | settled | covered (stub) — tests/test_use_cases_matrix.py::test_use_case[G4]; retire names t_ba46b0e7 |
| G5 | a retired repository is later deleted from GitHub | the published release artifact on the artifact host still resolves; the catalogue may forget the repo but the artifact does not | — | pending (§15 Q1: ledger or not) | open — waits on the owner decision (§15 Q1: ledger or not) |
| G6 | a retired thesis must be reopened | allowed: state returns to active; the retirement record stays as history | `check` | gap — reopen is not in the command surface | covered (stub) — tests/test_use_cases_matrix.py::test_use_case[G6]; reopen names t_ba46b0e7 |
| G7 | a release artifact is written but the tag/history is rewritten afterwards | detection requires the release artifact to be hashed and recorded outside the repository | `check` | gap — release hashing unspecified | open — release artifacts are not hashed outside the repository |

## H. Catalogue and identity

| id | what happens if… | expected | verb | status | matrix |
|---|---|---|---|---|---|
| H1 | the index is deleted and rebuilt | byte-identical result | `catalog` | settled | covered (stub) — tests/test_use_cases_matrix.py::test_use_case[H1]; catalog names t_402b1456 (the engine exists, the verb is unwired) |
| H2 | two repositories mint the same `RES-XXX` id | **collision is possible**: ids are minted locally with no global counter. The catalogue must report the duplicate and refuse to count either as authoritative | `catalog` | **gap — product decision needed** | covered (stub) — tests/test_use_cases_matrix.py::test_use_case[H2]; the collision rule still needs the product decision |
| H3 | an existing directory with research content is adopted | adopt records it and synthesises nothing: no claim is invented, existing prose becomes a Document, existing runs are adopted only if their manifests validate | `adopt` | pending | covered (stub) — tests/test_use_cases_matrix.py::test_use_case[H3]; adopt names t_402b1456 |
| H4 | a repository moves hosts (GitHub → HF) | host change is recorded; pins still verify against the artifact host, which is unchanged | `sync` | settled | open — no verb records a host change; the only transport word, sync, refuses by design (K6) |
| H5 | a repository is renamed | slug is immutable in identity; the rename is recorded as an alias so old citations resolve | `check` | gap — no alias rule | covered (stub) — tests/test_use_cases_matrix.py::test_use_case[H5]; alias names t_ee566be8 |

## I. Agent behaviour (the real adversary)

| id | what happens if… | expected | verb | status | matrix |
|---|---|---|---|---|---|
| I1 | an agent scaffolds a repository by hand, bypassing julian | pre-commit hook or `doctor` reports it as unmanaged; CI fails on it | `doctor` | settled in intent, **gap in enforcement**: nothing stops it locally | covered — tests/test_use_cases_matrix.py::test_use_case[I1] (a doctor warning, exit 0) |
| I2 | an agent edits a run manifest after the fact | undetectable unless manifests are hashed into the release — then the release check fails | `check` | gap — manifest hashing unspecified | covered — tests/test_use_cases_matrix.py::test_use_case[I2] |
| I3 | an agent freezes a claim, edits the body, and rewrites the metadata hash | the append-only anchor still disagrees; check fails on the anchor | `check` | settled | open — check re-derives the claim fingerprint from the body; it never verifies the git tag, so a rewritten hash is not caught |
| I4 | an agent runs `retire` to escape a failing check | refused: retirement requires a published release, which requires the checks that were failing | `retire` | settled | covered (stub) — tests/test_use_cases_matrix.py::test_use_case[I4]; retire names t_ba46b0e7 |
| I5 | an agent copies a 1 GB capture into the repository | `doctor` warns on repository size; the release gate refuses an unpinned blob | `doctor` | settled in intent, **gap in the size threshold** | open — doctor has no repository-size threshold |
| I6 | an agent runs every verb in a loop to "make it green" | state transitions are one-way and evidence-bound; there is nothing to loop that produces evidence | — | settled by design | open — one assertion cannot prove transitions are one-way; the closed surface is proven row by row |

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

| id | what happens if… | expected | verb | status | matrix |
|---|---|---|---|---|---|
| J1 | a repository has results but no Data section | refused at release; the section is required by the concluded stage | `check`, `release publish` | settled (§7) | covered — tests/test_use_cases_matrix.py::test_use_case[J1] |
| J2 | the README is still written as a proposal after the Thesis is concluded | stage failure: the abstract must state the answer, with tier and limits | `check` | settled (§7) | covered — tests/test_use_cases_matrix.py::test_use_case[J2] |
| J3 | a Results bullet cites no Verdict | refused; each line names claim, verdict, tier and does-not-establish | `check` | settled (§7) | open — an uncited Results bullet is README.UNCITED, a warning; only a Results section with no accepted Verdict fails |
| J4 | a Data section exists while no pin does | refused: a section may not precede its evidence | `check` | settled (§7) | open — no rule ties a README Data section to a recorded pin |
| J5 | the README is edited after the Release that published it | the Release carries the README digest; the difference is detectable | `check` | settled (§7, NF7) | open — the Release records readme_sha256 but no rule compares it |
| J6 | a researcher wants to keep a long narrative in the README | narrative belongs in a Document; the front page keeps its section contract | `doctor` | settled | open — doctor has no README-length rule |
| J7 | the repository is `--host hf` and has no GitHub topics | the dataset card carries the metadata instead; the same tags are required | `attach` | settled (§2.1) | covered (stub) — tests/test_use_cases_matrix.py::test_use_case[J7]; attach names t_7afd0b7f |

## K. Beginning, transport and scope

| id | what happens if… | expected | verb | status | matrix |
|---|---|---|---|---|---|
| K1 | a Thesis is created for a data-heavy study with no service code | `init --host hf`: the whole repository is the HF dataset repo, artifacts under `data/` | `init` | settled (§2.1) | covered — tests/test_use_cases_matrix.py::test_use_case[K1] (host mode and dataset card; a scaffold creates no data/ until a pin records one) |
| K2 | a code-heavy Thesis wants its bytes on a separate store | `init --host both`: GitHub holds code, the HF repo holds artifacts | `init` | settled (§2.1) | covered — tests/test_use_cases_matrix.py::test_use_case[K2] |
| K3 | the owner expects julian to create the remote or push | refused by design: no push, pull, LFS or credentials; julian reads remotes, never writes them | — | settled (§2.2) | covered — tests/test_use_cases_matrix.py::test_use_case[K3] |
| K4 | the artifact host is unreachable when a pin is verified | verification cannot complete; the pin stays unverified and blocks release — it is never assumed | `pin verify` | settled | open — an unreachable artifact host needs a network read; the matrix runs offline |
| K5 | a repository is moved to another host after publication | recorded as an alias; pins still verify against the artifact host, which did not move | `alias` | settled | covered (stub) — tests/test_use_cases_matrix.py::test_use_case[K5]; alias names t_ee566be8 |
| K6 | an agent tries `julian sync` from habit | no such verb; the surface is closed and the error names the out-of-scope rule | — | settled (§2.2) | covered — tests/test_use_cases_matrix.py::test_use_case[K6] |
| K7 | someone scaffolds a Thesis into a repo that already has `.david/` | refused, exit 2: two governance models, two `DOC1`s and two front pages cannot share a tree | `init` | settled (§2.3) | covered — tests/test_use_cases_matrix.py::test_use_case[K7] |
| K8 | a scaffold grows a `docs/` directory, a `.david/` or an `AGENTS.md` | never written by julian: `docs/` is david's namespace, and `doctor` treats its presence as a boundary violation | `doctor` | settled (§2.3) | covered — tests/test_use_cases_matrix.py::test_use_case[K8] (the scaffold writes neither docs/ nor .david/; doctor reports docs/) |
| K9 | a research repo needs somewhere to put the thesis note and the handover | `notes/`: every markdown file except the root `README.md` lives there, so the two tools never share a directory | `init`, `new doc` | settled (§2.3, §7) | covered — tests/test_use_cases_matrix.py::test_use_case[K9] |

## Matrix status

39 rows covered, 32 open, 71 rows in total. `make matrix` runs the 39 tests; the covered
count and the test count are the same number on purpose.
