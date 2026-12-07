# py-julian — rules for an agent working here

`py-julian` is the `julian` CLI: one research thesis per repository, with the identity, metadata,
transport and lifecycle enforced by a tool that holds no domain knowledge. The design under
review is `docs/supporting/DOC1-py-julian-prd.md` (DOC1). Read it before changing behaviour.

## Non-negotiables

- **The scaffold stays a scaffold until its card lands.** A declared verb that is not implemented
  exits `2` and names its card. Never let a verb return success without doing what the PRD
  promises, and never implement a verb outside a card.
- **The CLI stays cheap.** `src/julian/cli.py` imports `click` and the standard library only.
  `tomlkit`, `httpx`, `pyarrow` are imported inside the command that needs them.
  `tests/test_cli.py` asserts the import set — fix the code, never the assertion.
- **`RESEARCH.toml` is the only manifest.** No sidecar JSON, no database of truth, no second
  metadata file. A field that does not fit is a schema change with a PRD update in the same PR.
- **Comments survive.** Every rewrite of `RESEARCH.toml` goes through `tomlkit`.
- **Hermetic templates.** A scaffolded repo pins `template` and `tool` and copies its runner; it
  never imports a moving platform. Bumping the template is a new version plus a `doctor` rule.
- **No network at rest.** `check`, `doctor` and local `catalog` work offline. No verb moves bytes —
  transport is out of scope, `sync` exists only to refuse, `attach` has no `--push` — and the only
  remote read is an explicit verify flag (`pin verify --remote`).
- **Derived, never authored.** The catalogue must be reproducible from the repositories alone.

## Where things live

| path | holds |
|---|---|
| `src/julian/cli.py` | the command surface; argument parsing only |
| `tests/` | the surface contract; behaviour tests arrive with each card |
| `docs/supporting/DOC1-*.md` | the PRD (DOC1) |
| `.david/` | the product model: config, schemas, guides |
| `docs/{requirements,features,specs,reviews}/` | david items |
| `notes/` | a research repository's markdown: every note and the handover; the root `README.md` is the only front page |

## Gates

```bash
uv sync --all-groups && uv run pytest     # must be green
david validate && david check && david doctor
```

## Working rules

- Branch `<pfx>/<CARD>-<slug>` off `development`; PR into `development`; never push `main` or
  `development`. Release is `development → main`.
- Commit messages: `feat(<area>): <what> (<CARD>)`. **No trailers** — no `Co-authored-by`, no
  `Signed-off-by`. A squash commit inherits them and credits strangers on a public repository.
- Report instead of improvising. If a card's acceptance cannot be met as written, stop and say
  which line failed and why.
- A verb that needs a decision the PRD leaves open (§13) asks before implementing it.

<!-- david:begin template=1 sha256=b3ff0dd027ae0dde -->
# Working in this repository with david

This text is managed by `david`: `init` refreshes everything between its
markers. Your task card is the authority for which files you may change.

## What is where

Product files live under the docs root named in `.david/config.yaml` — read
that file first (`docs_root` defaults to `docs`). One item is one file whose
name starts with its ID: `R` requirements, `F` features, `S` specs, `REV`
reviews, `DOC` supporting documents. IDs are a kind letter and a number, such
as `R12`; a child is `R12.1`. The config also names active card statuses,
approval gates and phases. Schemas are in `.david/schema/`.

## Read the files, not your memory

`ls`, `grep` and `cat` are enough: `grep -R '^id: R12' docs`, then `cat` the
file. Read the requirement's statements and criteria; read a feature's needs
and criteria. Evidence is quoted text plus `file:line` at a named revision —
the word `passed` alone is never evidence. Shortcuts such as `david show R12`,
`list`, `graph`, `trace` and `check` are optional; the files are the truth.

## The loop: validate, check, decide

1. `david validate` — fix the field and fix named in each error, then re-run.
2. `david check` — resolve broken references, duplicate IDs, cycles and
   state gates. A pending high-severity review blocks the items it names.
3. Decide what is unblocked from `david next` and the rules in the docs.
   Work one card. By default edit no product file unless the card names it.
4. Re-run `validate` and `check`. Never write a state such as `verified`
   without its evidence, and never rewrite a state silently.

## When to stop

If docs and code disagree, a card is ambiguous, a choice is irreversible or
outside your write roots, or a review item is pending: stop and raise a
review item instead of choosing. Do not invent evidence, loosen an assertion
or skip a gate to get green. Do not create plan, progress or report files;
report in the card or your final message.

For depth, read `.david/guides/items.md`, `reviews.md` and `workflow.md`.
<!-- david:end -->
