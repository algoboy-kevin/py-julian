# Handover — RES-001 tape-queue

Updated 2026-11-20, after `R_CONF_1`. **State: stale** — `R_VER_1` and `REL1`
landed after this file was written.

## Where the study stands

Claim `C1@rev2` is frozen and adjudicated by `V1` (tier `proxy`). The
confirmatory run `R_CONF_1` is verified by `R_VER_1` with zero unexplained
discrepancies. Release `REL1` is published.

## Resume here

1. Read `notes/finding-f1.md` for the result and its limits.
2. Re-run the confirmatory slice with `runs/R_CONF_1/manifest.toml`; the output
   must reproduce `outputs/summary.md` byte for byte.
3. Claim `C2` is still a draft: no protocol lock, no freeze anchor.

## Non-claims

The number is proxy-tier. Nothing here establishes a tradable edge after fees.
