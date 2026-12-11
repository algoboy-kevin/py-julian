---
id: S21
title: "Derived dataset provenance contract"
summary: "What a derived dataset must name, and how its invalidation travels."
state: implemented
requirements: ["R16"]
needs: ["S16"]
paths: ["src/julian/manifest.py", "src/julian/validate.py", "tests/"]
blocked: false
body: ""
---

## The shape

A dataset with `role = "derived"` adds two members; the other roles may not carry them.

```toml
[[dataset]]
id           = "panel"
repo         = "hf:gamagambogam/res-marbles-towhee-panel"
role         = "derived"
revision     = "r1"
derived_from = ["raw_5d"]     # pin names in this manifest
producer     = "R7"           # the run that produced it
```

## Rules

1. `producer` must name a run in the manifest whose state is `verified`; anything else is
   `DS.PRODUCER`.
2. `derived_from` must name existing pins; an unknown name is `DS.PROVENANCE`, a cycle is
   `DS.CYCLE`. A pin of the derived dataset that names a parent outside it is allowed and is
   the normal case: it is how the provenance is expressed for consumers.
3. `derived_from` or `producer` on a dataset whose role is not `derived` is `DS.PROVENANCE`.
4. Invalidation is the existing transitive walk: an invalidated parent pin invalidates the derived
   pin and every run consuming it, reported as `CASCADE.PIN_DESCENDANT` and `CASCADE.PIN_RUN`. No
   second mechanism. A refuted probe on a parent pin reaches a consuming run through rule 5's run
   block, not through a pin cascade; making that transitive is R16.5 and is not implemented.
5. A derived dataset may be absent locally like any other: `PIN.LOCAL_ABSENT`, and its
   provenance is still reported.

## Boundary

julian does not run the derivation and does not publish the result. The study's own script
produces the bytes; the pin records the digest; the dataset records the chain.

## Verification

1. A derived dataset with no producer, or a `draft` producer, fails with `DS.PRODUCER`.
2. An unknown or cyclic `derived_from` fails with the edge named.
3. Invalidating a parent pin reports the derived pin and the consuming run as invalid.
4. `derived_from` on a captured dataset fails.
