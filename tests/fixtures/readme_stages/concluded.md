# Queue imbalance at the touch and the next one-second mid move
## Abstract

Queue imbalance at the own-side touch carries information about the sign of the next one-
second mid move: out-of-sample AUC 0.58 (95% CI 0.56-0.60) on a held-out month. Proxy tier
— a measurement, not a trading result, with no fees.

## Results

- **C1 — imbalance predicts the next 1 s mid move.** Verdict `V1` (accepted, tier proxy,
  finding `F1`): AUC 0.58, 95% CI 0.56-0.60. Does not establish a net edge: fees, queue
  priority and fill probability are not modelled.

## Data

- `tape_raw` — collection pin, two files, complete, 0.1 s bbo snapshots.
- `tape_1s` — derived pin, parents `tape_raw`, produced by `R_EXP_1`.
- `legacy_feed` — partial: 29 of 30 September sessions; `P2` refuted it.

## Reproduction recipe

- `C1@rev2` at `tag:freeze/res-001/C1/rev2`; `R_CONF_1` at `4b7d2c9`, pins `tape_raw` and
  `tape_1s`; verified by `R_VER_1`.

## Method

Own-side queue imbalance at 1 s bars, logistic model with an L2 penalty, 2000 draws.

## Limitations

- Proxy tier: no order simulation, fill model or fees; two venues, one month.

## Citation

Kevin, "Queue imbalance at the touch…", RES-001, release `REL1`, 2026-11-24.

## Links

- Repository: `github:owner/res-001-tape-queue` · Data: `hf:owner/res-001-tape-queue`
