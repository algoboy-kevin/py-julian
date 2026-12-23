# py-julian

One thesis, one repository. `julian` creates a research repository's structure, verifies that
what it claims is still true, and keeps a catalogue across every research repo you own.

**Status: `0.3.0` — authoring and lifecycle.** Every gap issue #55–#69 is closed: `dataset add` declares a
dataset; `pin add --replace` / `--gaps` / `pin gaps --record` / `pin verify --remote --revision` /
`--retries` cover the pin lifecycle; `new claim --rev` / `claim supersede` / `claim diff` author claim
revisions; `new finding` / `new verdict` / `verdict accept` author and adjudicate verdicts; `handover
touch`, `run hash`, `readme` and a `doctor` that honours `.gitignore` and `[study] code` fill the
remaining verb gaps; and `gate release` judges the prospective Release. R16.5 (refuted-probe
transitivity over derived datasets) stays deferred — see [`CHANGELOG.md`](CHANGELOG.md). The complete product design is
[`docs/supporting/DOC1-py-julian-prd.md`](docs/supporting/DOC1-py-julian-prd.md) (PRD v2), written
after the product consultation in
[`notes/consultation-antigravity-neon.md`](notes/consultation-antigravity-neon.md).

## What it is for

Research that lives in one shared workspace dies with that workspace: a study's findings, its
captured data and the code that produced it drift apart, and a retired monorepo takes all three
with it. `julian` is the counter-pressure — a repository per thesis, with the identity, metadata,
transport and lifecycle enforced by a CLI that knows nothing about the research inside.

| component | capability | where |
|---|---|---|
| object model | Thesis, Claim, dataset pin, Dependency, Run, Finding, Verdict, Review, Release | [PRD §6](docs/supporting/DOC1-py-julian-prd.md) |
| manifest | `RESEARCH.toml` schema **3**: identity, `[[dataset]]`, pins, claims, runs, releases, tags | [PRD §7](docs/supporting/DOC1-py-julian-prd.md), [`docs/specs/S16`](docs/specs/S16-dataset-declaration-contract.md) |
| template | hermetic research-repo scaffold, version `res-v3` | `src/julian/__init__.py` |
| product model | requirements, features, specs, reviews (R#, F#, S#) | `.david/` + `docs/` |
| CI | `pytest` + `david acceptance` on every PR | `.github/workflows/gates.yml` |

## Command surface

Every verb below is implemented; an unimplemented one would exit `2` naming its card, and none do.

| group | verbs | what they do |
|---|---|---|
| repository | `init`, `adopt`, `attach`, `catalog`, `alias` | create a study (github / hf / both), bring an existing checkout into the model, register it in the catalogue, record a rename |
| research | `new`, `freeze`, `probe`, `run`, `release`, `retire`, `reopen` | spawn objects, freeze a Claim (falsifier + decision rule), record apparatus results, index runs, publish, retire, reopen |
| pins | `pin add [--incomplete] [--gaps <file>]`, `pin verify [--remote] [--revision] [--retries N]`, `pin gaps [--record <file>]` | record members, digests and declared gaps (a partial capture says so); verify local bytes, or a recorded remote **at its revision** (a match writes `replicated` + `verified`); `--revision` reads an `hf:` remote at a named revision without recording it; `--retries` retries a transient remote read (timeout, transport, HTTP 5xx) with short backoff, default 2 |
| datasets | `data status`, `data adopt`, `data fetch`, `data init` | where each dataset resolves on this machine; adopt a checkout; **the one verb that moves bytes** (preflight, consent, staging, digest-verified landing); render the dataset repository scaffold, `--refresh` to follow a re-pointed revision |
| verification | `check`, `doctor`, `gate` | fail closed on the manifest, pins and runs; report what `check` cannot; print a transition verdict without performing it |
| by design | `sync` | refuses — there is no transport verb. Only `data fetch` moves bytes, and only into the data root |

`julian --help` is the authoritative list; `julian <group> --help` documents each subcommand.

## Install

```bash
uv tool install --from "git+https://github.com/algoboy-kevin/py-julian@v0.2.0" py-julian
julian --version        # julian, version 0.2.0   (the executable is `julian`; the package is `py-julian`)
```

Update to a newer release by naming its tag (or `@main` for the tip of `main`); `--force` replaces
the installed build:

```bash
uv tool install --force --from "git+https://github.com/algoboy-kevin/py-julian@v0.2.0" py-julian
```

The install lands in `~/.local/bin`, which `uv` adds to your shell profile on first use — open a new
shell (or `source` the profile) if `julian` is not found.

Or from a checkout, for development:

```bash
uv sync --all-groups
```

## Quick start

```bash
julian init marbles-towhee --host both --data-repo hf:you/res-marbles-towhee
cd marbles-towhee

# declare the dataset the study reads (the shape is S16's; no verb writes it yet — issue #48)
# then record a pin against it
julian pin add tape_raw --dataset raw --path data/tape_raw/bars.parquet
julian check                       # exit 0: the manifest, the pin and the run are consistent

# the dataset repository, from the study's own pins
julian data init --dataset raw --dir ../res-marbles-towhee-data --dry-run
julian data init --dataset raw --dir ../res-marbles-towhee-data

# after the study's [[dataset]] revision is re-pointed at a commit
julian data init --dataset raw --dir ../res-marbles-towhee-data --refresh

# prove the remote copy, then fetch it on consent
julian pin verify tape_raw --remote      # reads at the recorded revision; writes the flags on a match
julian data fetch raw --dry-run          # members, bytes, free disk, destination — no socket
julian data fetch raw --yes              # into the data root; a second run is a no-op
julian data status                       # revision, role, visibility, root, bytes present
```

## Docs

| document | what it holds |
|---|---|
| [`docs/supporting/DOC1-py-julian-prd.md`](docs/supporting/DOC1-py-julian-prd.md) | why this exists, the `RESEARCH.toml` schema, the command contracts, the gates, the open questions for review |
| [`docs/specs/`](docs/specs/) | the frozen contracts (S#) each behaviour is built against — S16 datasets, S17 local resolution, S18 remote verification, S19 fetch, S20 scaffold, S21 derived provenance |
| [`AGENTS.md`](AGENTS.md) | rules for an agent working in this repo, plus the david-managed block |
| [`CONTRIBUTING.md`](CONTRIBUTING.md) | branch model, gates, commit shape, release |
| [`CHANGELOG.md`](CHANGELOG.md) | what each cut contains and what it does not |
| `david status` | the living product model: requirements, specs, reviews |
