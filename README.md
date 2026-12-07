# py-julian

One thesis, one repository. `julian` creates a research repository's structure, verifies that
what it claims is still true, and keeps a catalogue across every research repo you own.

**Status: 0.1.0 is a scaffold.** The entry point, the verbs and their contracts are fixed and
tested; the bodies are not written. Every unimplemented verb exits `2` and names the kanban card
that implements it — nothing here pretends to work. The complete product design is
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
| object model | Thesis, Claim, dataset pin, Dependency, Run, Finding, Verdict, Review, Release | `docs/supporting/DOC1-py-julian-prd.md` §6 |
| command surface | `init`, `new`, `attach`, `check`, `doctor`, `catalog` (declared, not implemented) | `src/julian/cli.py` |
| manifest | `RESEARCH.toml` schema 2: identity, claims, pins, releases, tags | `docs/supporting/DOC1-py-julian-prd.md` §7 |
| template | hermetic research-repo scaffold, version `res-v1` | `src/julian/__init__.py` |
| product model | requirements, specs, PRD, reviews | `.david/` + `docs/` |
| CI | `pytest` + `david acceptance` | `.github/workflows/gates.yml` |
| **not implemented** | `check`, `doctor`, `catalog`, `attach`, `init`, `new` bodies | cards `t_42c282bf`, `t_e429eef2`, `t_c1f9a7f5`, `t_fdf8b320` |

## Install

```bash
uv tool install --from git+https://github.com/algoboy-kevin/py-julian julian
```

Or from a checkout, for development:

```bash
uv sync --all-groups
```

## Quick start

```bash
julian --version
julian --help
julian init marbles-towhee --host both      # exits 2: card t_fdf8b320
```

## Docs

| document | what it holds |
|---|---|
| [`docs/supporting/DOC1-py-julian-prd.md`](docs/supporting/DOC1-py-julian-prd.md) | why this exists, the `RESEARCH.toml` schema, the command contracts, the gates, the open questions for review |
| [`AGENTS.md`](AGENTS.md) | rules for an agent working in this repo, plus the david-managed block |
| [`CONTRIBUTING.md`](CONTRIBUTING.md) | branch model, gates, commit shape, release |
| [`CHANGELOG.md`](CHANGELOG.md) | what each cut contains and what it does not |
| `david status` | the living product model: requirements, specs, reviews |
