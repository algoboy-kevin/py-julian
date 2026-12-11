# F1 — queue imbalance predicts the next one-second mid move

Status: attested, tier `proxy`, from run `R_CONF_1` (confirmatory, clean tree,
claim `C1@rev2`).

## Result

Out-of-sample AUC of **0.58** (95% bootstrap CI 0.56-0.60) for the sign of the
next 1 s mid move, over 2,410,882 quotes in 30 sessions of the held-out month.

The no-imbalance control scores 0.51, so the signal is not an artefact of the
sampling grid. Fee and adverse-selection costs were **not** applied: a 0.58 AUC
does not establish a tradable edge, only that the queue state carries
information about the next print.

## Inputs

- window: 2026-11-01T00:00Z to 2026-11-30T23:59Z
- universe: BTC-PERP, ETH-PERP on hyperliquid
- seed: 1729
- exclusions: crossed quotes, first 5 s of each session

## Limits

The result is proxy-tier: measurement on a historical tape with no order
simulation. It does not establish fill probability, queue priority, or net PnL.
