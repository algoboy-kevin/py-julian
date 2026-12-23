---
id: S17
title: "Local resolution and absence contract"
summary: "One resolver, four roots, and the severity each verb gives an absent dataset."
state: draft
requirements: ["R12"]
needs: ["S16"]
paths: ["src/julian/pins.py", "src/julian/validate.py", "src/julian/cli.py", "tests/"]
blocked: false
body: ""
---

## Resolution

For each dataset, in order, first match wins:

1. `--data-root <dir>` — explicit. If the dataset is not there, fail hard; never fall through.
2. `$JULIAN_DATA_HOME/datasets/<owner>/<name>/<commit>/` — the materialised cache, keyed by the
   resolved commit, never by a branch or tag label.
3. `../<name>/` — a sibling checkout next to the study.
4. Absent.

`JULIAN_DATA_HOME` defaults to `$XDG_DATA_HOME/julian`, else `~/.local/share/julian`. The
resolved commit is recorded, not the label: a cache keyed by `main` goes stale silently.

An adopted checkout is the dataset root: every pin's `path` is relative to it (S16), so
`data adopt` points at the directory those paths start from — for a dataset repository scaffolded
by `data init`, its root, since the scaffold keeps members under `data/<pin>/`. `data adopt`
checks the dataset's recorded member paths against the directory it is given: one holding none of
them is refused (`DS.ADOPT`, error, exit 2) and the mapping keeps its previous value, while one
holding only some of them is recorded with a `DS.ADOPT` warning naming a missing member. A dataset
whose pins record no path yet has nothing to check and adopts silently.

## Severity

| state | code | `check` `doctor` `data status` | `run` `gate` `release publish` `retire` | `pin verify` |
|---|---|---|---|---|
| no local copy of the dataset | `PIN.LOCAL_ABSENT` | warning | error | error |
| dataset present, member gone | `PIN.MISSING` | error | error | error |
| member digest differs | `PIN.MISMATCH` | error | error | error |
| remote recorded, never read | `PIN.REMOTE_UNVERIFIABLE` | error | error | — |
| two roots both match | `DS.MULTIPLE_ROOTS` | warning | warning | — |

`gate` is in the promotion path and is therefore an error verb, not a warning one.

## What a report must state

`check` reports the count of pins that were not re-hashed because their dataset is absent, so a
green run over zero bytes is visible. Every resolution names the root that won.

## Local verification is the primary path

`pin verify` with no `--remote` hashes the pinned members at the resolved root and touches
neither the network nor a credential. That is what makes a dataset repository usable as a local
checkout: a reviewer who cloned it, a sibling working copy and the materialised cache all prove
the same way, because the **digest is the authority and the directory name is not**.

`julian data adopt <id> <path>` (and `--forget <id>`) records a machine-local mapping so a
checkout outside the three standard roots is still resolvable. It moves no bytes, writes nothing
in the study manifest, and needs no downloader and no token: adoption is resolution, not
materialisation, and it therefore works on a machine that will never fetch.

## Composition

Resolution is one function returning `(root, kind, findings)`, where kind is `data-root`,
`cache`, `sibling` or `self`. `pins.verify`, `_members` and `_total_bytes` take the pin's
dataset root as a parameter instead of the repository root; `load_facts` passes it. No verb
created here touches the network or writes bytes.

## Verification

1. Absent dataset: `check` exit 0 with the warning; `run`, `gate`, `release` exit 2 naming the
   `data fetch` command.
2. Both roots present: `DS.MULTIPLE_ROOTS` warns and names the winner.
3. Grep the written manifest for the data-home path: absent.
4. The re-hash count appears in `check --json`.
5. `data adopt` on a directory holding none of the pins' paths exits 2 with `DS.ADOPT` and leaves
   the previous mapping in place; one holding only some of them exits 0 with the warning.
