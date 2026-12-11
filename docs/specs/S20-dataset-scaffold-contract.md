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

`julian data init --dataset <id> --dir <path> [--dry-run] [--refresh]`

Writes text files only. No network, no git, no upload, no bytes.

## What it renders

| path | content |
|---|---|
| `README.md` | dataset card: a closed metadata block with `pretty_name`, `license`, `license_name`, `tags` (from the study's attach tags), `configs[]` with `data_files` globs, followed by a generated-file marker |
| `.gitattributes` | LFS filter lines derived from the suffixes of the dataset's pinned members |
| `data/<pin-name>/` | one directory per pin of that dataset |
| `data/<pin-name>/MANIFEST.json` | template pre-filled with the pin's recorded members, digests and bytes; states in a header key that the study manifest is the source of truth |
| `COLUMNS.md` | column-dictionary template |

`configs[]` is one config per pin. There is no `--contract` option: julian does not assume a
data-contract schema it does not own.

## Refresh (`--refresh`)

A scaffold mirrors the study, so a re-pointed `[[dataset]] revision` must reach the repository
without deleting it. `--refresh` re-renders **only the files julian generates**, at the revision the
study records when it runs:

- rewrites `README.md`, `.gitattributes`, and each `data/<pin-name>/MANIFEST.json` for the pins the
  dataset records now;
- never writes `COLUMNS.md` (the operator's column dictionary) or any member under `data/`;
- recognises its own render by the card's generated-file marker, or — for a scaffold rendered before
  the marker existed — by `MANIFEST.json`'s `source_of_truth` header, and requires the mark to name
  **this** dataset;
- `--dry-run --refresh` prints the write set and touches nothing.

## Refusals

- Any target file already exists → refuse the whole run (no partial write). A `--refresh` is the
  explicit exception: it rewrites the generated files listed above and refuses any path outside them.
- `--dir` inside the study tree → exit 2.
- A dataset id the manifest does not declare → exit 2 naming the declared ids.
- `--dir` that does not exist is an error; julian creates no directory above the one given.
- `--refresh` into a directory holding no render of *this* dataset → exit 2, nothing written.
- `--refresh` when a pin the dataset records has no directory under `data/` → exit 2, nothing
  written: a refresh creates no pin directory, because a half-scaffold would mirror a pin it cannot
  fill.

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
6. A `--refresh` after the study re-points `[[dataset]] revision` renders bytes identical to a fresh
   init on the same manifest, writes the new revision into the card and every `MANIFEST.json`, and
   leaves `COLUMNS.md` and the members byte-identical.
7. A `--refresh` into a directory julian did not render for this dataset, and a `--refresh` when a
   recorded pin has no directory under `data/`, both exit 2 with nothing written.
