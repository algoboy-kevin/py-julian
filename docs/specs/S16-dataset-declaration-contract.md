---
id: S16
title: "Dataset declaration contract"
summary: "The [[dataset]] shape, the implicit self dataset, and the findings a bad declaration produces."
state: draft
requirements: ["R11"]
needs: []
paths: ["src/julian/manifest.py", "src/julian/pins.py", "tests/"]
blocked: false
body: ""
---

## The shape

`RESEARCH.toml` gains one array of tables. Every member is required for a declared dataset
because a declaration with no identity is not a declaration:

```toml
[[dataset]]
id           = "raw"                                   # unique in this manifest, [a-z0-9_-]+
repo         = "hf:gamagambogam/res-marbles-towhee"    # identity, never a path
role         = "captured"                              # captured | derived | reference
revision     = "3f9c1ab"                               # tag, branch or commit; recorded, resolved to a commit
visibility   = "public"                                # public | private
```

A `[[data]]` pin gains one optional key:

```toml
[[data]]
name    = "raw_5d"
path    = "data/raw_5d"     # relative to the pin's DATASET root
dataset = "raw"             # absent -> the implicit self dataset
```

Deliberate omissions, each for one reason:

- **No pin-level `revision`.** The dataset's revision is the revision. A pin that could carry
  its own would be a second source of truth for one fact.
- **No pin-level `remote` when `dataset` is set.** The remote is derived from the dataset's
  identity and the pin's `path`; passing both is refused (`DS.REMOTE_DERIVED`).
- **No `derived_from` / `producer` here.** They are S21's, on the dataset, not on the pin.

## The implicit self dataset

The study repository is dataset `self`: `repo` is the repository itself, `role` is `captured`,
`revision` is the commit the check runs at. It is never written to the file. A pin with no
`dataset` key is a pin on `self`, so `path` keeps exactly one meaning — relative to the pin's
dataset root — and a manifest written before this contract needs no migration.

## Findings

| code | severity | when |
|---|---|---|
| `DS.UNKNOWN` | error | a pin names a dataset id no `[[dataset]]` declares |
| `DS.DUP_ID` | error | two `[[dataset]]` entries share an id |
| `DS.ROLE` | error | `role` is not one of the three values |
| `DS.IDENTITY` | error | `repo` is empty, or is an absolute path |
| `DS.REMOTE_DERIVED` | error | a pin sets both `dataset` and `remote` |
| `DS.REVISION_UNRECORDED` | warning | a captured dataset has an empty `revision` |

## Composition

Validate through the existing `ENTRY_REQUIRED` / `ENTRY_ID_KEY` registries so duplicate-id and
required-key checks are the ones already tested, not a parallel implementation. Read and write
the manifest through `manifest.array_of_tables` and the existing atomic dump; never a second
serialiser.

## Verification

1. The conformance fixture validates and checks clean, and every recorded digest is unchanged.
2. A manifest with `[[dataset]]` and one pin in each of two datasets validates, and `david run
   --json` style reads show both.
3. Each finding above is produced by one fixture, asserted by code, not by message text.
4. `init` still writes `[host].data` in this release; removing it is a later contract change.
