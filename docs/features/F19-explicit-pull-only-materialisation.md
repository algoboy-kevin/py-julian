---
id: F19
title: "Explicit, pull-only materialisation"
layer: "data"
state: planned
needs: ["F17", "F18"]
optional_needs: []
specs: ["S19"]
requirements: ["R14"]
paths: ["src/julian/data.py", "src/julian/pins.py", "src/julian/cli.py", "tests/"]
blocked: false
body: ""
---

## Outcome

`julian data status` says what is present, absent or mismatched; `julian data fetch` pulls the
pinned members into the data root after asking, verifies every digest, and writes nothing
outside the data home. The study's manifest and git state are untouched by a fetch.

## Boundary

Pulls only, and only into the data root. Never pushes, uploads, creates a remote, or writes the
study record — the flags belong to F18. No other verb ever fetches: a `run` on a machine
without bytes fails with the command to run. Requires the owner's ruling on the byte-moving
exception before dispatch.
