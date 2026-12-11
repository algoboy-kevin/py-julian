# Queue imbalance at the touch and the next one-second mid move
## Abstract

Queue imbalance predicts the next 1 s mid move: AUC 0.58 (95% CI 0.56-0.60), proxy.

## Results

- **C1** — verdict `V1` (accepted, proxy, `F1`): AUC 0.58, 95% CI 0.56-0.60; no net edge.

## Data

- `tape_raw` (collection) · `tape_1s` (`R_EXP_1`) · `legacy_feed` (partial, `P2`).

## Reproduction recipe

- `C1@rev2` at `tag:freeze/res-001/C1/rev2`; `R_CONF_1` verified by `R_VER_1`.

## Method

Own-side queue imbalance at 1 s bars, logistic model with an L2 penalty, 2000 draws.

## Limitations

- Proxy tier: no fills, no fees; two venues, one month.

## Citation

Kevin, "Queue imbalance at the touch…", RES-001, `REL1`, 2026-11-24.

## Final record

- `REL1` 2026-11-24, artifact `hf:owner/res-001-tape-queue/releases/REL1.json`.

## Superseded-by

None. A refinement would be a new Claim line in a new repository.

## Links

- Repository: `github:owner/res-001-tape-queue` · Data: `hf:owner/res-001-tape-queue`
