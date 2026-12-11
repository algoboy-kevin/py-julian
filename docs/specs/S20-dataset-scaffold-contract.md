---
id: S20
title: "Dataset scaffold contract"
summary: "What data init renders, where it refuses to write, and what it must never claim."
state: implemented
requirements: ["R15"]
needs: ["S16"]
paths: ["src/julian/templates.py", "src/julian/cli.py", "tests/"]
blocked: false
body: ""
---

## Invocation

`julian data init --dataset <id> --dir <path> [--dry-run]`

Writes text files only. No network, no git, no upload, no bytes.

## What it renders

| path | content |
|---|---|
| `README.md` | dataset card: `pretty_name`, `license`, `tags` (from the study's attach tags), `size_categories`, `configs[]` with `data_files` globs |
| `.gitattributes` | LFS filter lines derived from the suffixes of the dataset's pinned members |
| `data/<pin-name>/` | one directory per pin of that dataset |
| `data/<pin-name>/MANIFEST.json` | template pre-filled with the pin's recorded members, digests and bytes; states in a header key that the study manifest is the source of truth |
| `COLUMNS.md` | column-dictionary template |

`configs[]` is one config per pin. There is no `--contract` option: julian does not assume a
data-contract schema it does not own.

## Refusals

- Any target file already exists → refuse the whole run (no partial write).
- `--dir` inside the study tree → exit 2.
- A dataset id the manifest does not declare → exit 2 naming the declared ids.
- `--dir` that does not exist is an error; julian creates no directory above the one given.

## Determinism

Pure renderer `dict[path, text]`, no clock and no machine facts. Byte-for-byte goldens, the
same way the study renderer is tested. `git lfs install` is printed as a next step and never
run.

## Verification

1. Golden comparison for a two-pin fixture.
2. Second run into the same directory refuses and leaves it byte-identical.
3. `--dir` inside the study: exit 2, study tree unchanged.
4. Socket guard: no network.
5. The dataset card's metadata block is closed by a second `---`, `license_name` is a lowercase
   slug and no `size_categories` is emitted — a live `hf upload` parses `cardData` (S20 rule: the
   card is the Hub's, and a block the Hub cannot read is no card at all).
