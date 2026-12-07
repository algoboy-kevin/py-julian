# Queue imbalance at the touch and the next one-second mid move

## Abstract

Queue imbalance at the own-side touch carries information about the sign of the
next one-second mid move on Hyperliquid BTC-PERP and ETH-PERP: out-of-sample AUC
0.58 (95% CI 0.56-0.60) on a held-out month. The result is proxy-tier — it is a
measurement on a historical tape, not a trading result, and no fee or adverse
selection cost is included.

## Results

- **C1 — queue imbalance predicts the next 1 s mid move.** Verdict `V1`
  (accepted, tier proxy, finding `F1`): AUC 0.58, 95% CI 0.56-0.60, 2,410,882
  quotes. Does not establish a net edge: fees, queue priority and fill
  probability are not modelled.

## Data

- `tape_raw` — collection pin, 2 files, complete, 0.1 s bbo snapshots
  (collection digest recorded in `RESEARCH.toml`); no gaps.
- `tape_1s` — derived pin, parents `tape_raw`, produced by run `R_EXP_1`;
  1 s bars, complete.
- `legacy_feed` — partial pin, 29 of 30 September sessions; vendor outage
  2026-09-14 00:00-06:00Z. Probe `P2` refuted it, so no run consumes it.
- Gap in coverage: the replicate month (December) has not been acquired.

## Reproduction recipe

- Claim: `C1@rev2`, anchor `tag:freeze/res-001/C1/rev2`, protocol digest
  recorded in `RESEARCH.toml`.
- Confirmatory run: `R_CONF_1`, code revision `4b7d2c9`, clean tree, pins
  `tape_raw` and `tape_1s`, slice digest recorded in the run manifest.
- Verification run: `R_VER_1`, code revision `9e02f13`, verifies `R_CONF_1`.
- Output: `runs/R_CONF_1/outputs/summary.md`, digest recorded in the manifest.

## Method

Quote-level bbo from the venue channel, resampled to 1 s bars. The feature is
own-side queue imbalance at the touch; the label is the sign of the next 1 s
mid move. Logistic model with an L2 penalty, trained on the first 20 sessions of
the month and evaluated on the last 10. Bootstrap over sessions, 2000 draws.

## Limitations

- Proxy tier: no order simulation, no fill model, no fees.
- Two venues and one month; December was not acquired.
- Crossed quotes and the first 5 s of each session are excluded.
- The 1 s grid hides sub-second queue dynamics.

## Citation

Kevin, "Queue imbalance at the touch and the next one-second mid move",
RES-001, release `REL1`, 2026-11-24.

## Links

- Repository: `github:owner/res-001-tape-queue`
- Data: `hf:owner/res-001-tape-queue`
- Finding prose: `notes/finding-f1.md`
