# Queue imbalance at the touch and the next one-second mid move
## Abstract

Claim `C1@rev2` is frozen with a locked protocol; the confirmatory run is in progress.

## Claims and protocol

- `C1@rev2` (frozen, `tag:freeze/res-001/C1/rev2`). Falsifier: any grid cell where out-of-
  sample AUC is at or below 0.50 and the interval contains 0.50; accept at AUC >= 0.55
  with the 95% interval excluding 0.50.
- `C2` (draft): the same feature on the five-second move, after fees.

## Data

- `tape_raw` — collection pin, two files, complete, 0.1 s bbo snapshots.
- `tape_1s` — derived pin, parents `tape_raw`, produced by `R_EXP_1`.
- `legacy_feed` — partial; probe `P2` refuted it, so no run consumes it.

## How to reproduce

`R_EXP_1` (exploratory, code revision `8c1f0aa`) built the 1 s bars.

## Current evidence

Provisional only: no run has been attested, so no number here is a result.

## Method

Quote-level bbo at 1 s bars; own-side queue imbalance against the sign of the next 1 s mid
move; logistic model with an L2 penalty, bootstrapped.

## Status

Active. One claim frozen, one draft, one exploratory run recorded.

## Links

- Repository: `github:owner/res-001-tape-queue` · Data: `hf:owner/res-001-tape-queue`
