---
id: F20
title: "Dataset repository scaffold"
layer: "data"
state: planned
needs: ["F16"]
optional_needs: []
specs: ["S20"]
requirements: ["R15"]
paths: ["src/julian/templates.py", "src/julian/cli.py", "tests/"]
blocked: false
body: ""
---

## Outcome

`julian data init` writes a dataset repository skeleton from the study's own pins: the dataset
card, the LFS attributes, one directory per pin, a manifest template pre-filled with the
recorded digests, and the column dictionary. Text only, byte-for-byte golden tested.

## Boundary

Writes text into a directory it was given, and refuses to overwrite or to write inside the
study tree. Does not create the remote, run `git lfs install`, upload anything, or accept a data
contract schema it would then have to understand.
