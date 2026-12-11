---
id: F21
title: "Derived datasets and their provenance"
layer: "data"
state: in_progress
needs: ["F16"]
optional_needs: []
specs: ["S21"]
requirements: ["R16"]
paths: ["src/julian/manifest.py", "src/julian/validate.py", "tests/"]
blocked: false
body: ""
---

## Outcome

A study can own a derived or synthetic dataset: its provenance names the pins it was built from
and the run that produced it, and when an input is invalidated the derived pin and the runs
consuming it are invalidated with it.

## Boundary

Records provenance and gates it. Does not run the derivation, does not publish the result and
adds no second invalidation mechanism: the existing parent walk carries it.
