---
id: F17
title: "Local resolution and the absence severity model"
layer: "data"
state: shipped
needs: ["F16"]
optional_needs: []
specs: ["S17"]
requirements: ["R12"]
paths: ["src/julian/pins.py", "src/julian/validate.py", "src/julian/cli.py", "tests/"]
blocked: false
body: ""
---

## Outcome

One resolver answers where a dataset's bytes are on this machine, in a fixed order, and grades
their absence by verb: a warning under `check`, `doctor` and `data status`, an error where the
bytes are actually needed (`run`, `gate`, `release`, `retire`). A study checked out without its
datasets can be checked, and no absolute path ever reaches the manifest.

## Boundary

Resolves and reports. Does not fetch, and does not verify a remote. `check` stays offline and
never materialises anything; its hint names the command the operator can run.
