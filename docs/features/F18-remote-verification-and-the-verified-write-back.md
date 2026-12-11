---
id: F18
title: "Remote verification and the verified write-back"
layer: "data"
state: planned
needs: ["F16", "F17"]
optional_needs: []
specs: ["S18"]
requirements: ["R13"]
paths: ["src/julian/hashing.py", "src/julian/pins.py", "src/julian/cli.py", "tests/"]
blocked: false
body: ""
---

## Outcome

`pin verify --remote` reads the remote copy at the pin's recorded revision, proves a single
file or a whole collection, and writes `replicated` and `verified` on a match. An `hf:` remote
becomes a resolvable URL, an unfetched LFS pointer reports itself instead of a false mismatch,
and no token travels where it should not.

## Boundary

Reads and records. Does not download the bytes to use them (F19) and does not create, push or
mutate a remote. The remote read stays behind an injected seam so the suite is offline.
