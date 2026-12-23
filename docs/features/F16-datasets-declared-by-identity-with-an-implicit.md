---
id: F16
title: "Datasets declared by identity, with an implicit self dataset"
layer: "data"
state: shipped
needs: ["F4"]
optional_needs: []
specs: ["S16"]
requirements: ["R11"]
paths: ["src/julian/manifest.py", "src/julian/pins.py", "src/julian/templates.py", "tests/"]
blocked: false
body: ""
---

## Outcome

A study can read from more than one dataset. Each one is declared with an id, a repository
identity, a role and a revision, and each pin says which dataset its bytes belong to. A study
that declares nothing new keeps working: the study repository is the implicit `self` dataset,
so the conformance fixture and every existing manifest validate unchanged.

The declaration is written by `julian dataset add` (R11.5); `julian data adopt` diagnoses a
directory that cannot satisfy the dataset's pins (R12.7).

## Boundary

Declares the model and validates it. Does not resolve bytes (F17), read a remote (F18), fetch
(F19), scaffold (F20) or gate derived provenance (F21). Removes no existing key: `[host].data`
keeps being written by `init` in this release.
