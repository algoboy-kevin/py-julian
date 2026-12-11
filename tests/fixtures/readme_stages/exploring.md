# Queue imbalance at the touch and the next one-second mid move
## Abstract

Does queue imbalance at the own-side touch predict the sign of the next one-second mid
move on a perpetual futures venue? This repository measures the relation on a historical
quote tape and reports it, or its absence, under a frozen protocol and a pre-registered
decision rule.

## Method

Quote-level bbo resampled to one-second bars; the feature is own-side queue imbalance at
the touch, the label the sign of the next one-second mid move. A logistic model with an L2
penalty, trained on the first two thirds of a month and evaluated on the last third,
bootstrapped over sessions.

## Status

Exploring. No claim is frozen, no run recorded, and nothing here is evidence.

## Owner and dates

Kevin. Opened 2026-11-02.

## Links

- Repository: `github:owner/res-001-tape-queue` · Data: `hf:owner/res-001-tape-queue`
