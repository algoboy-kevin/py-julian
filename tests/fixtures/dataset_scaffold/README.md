---
pretty_name: "Queue imbalance at the touch and the next one-second mid move"
license: other
license_name: "other"
tags:
  - research
  - julian
  - tape-queue
  - crypto-perp
  - hyperliquid
  - market-microstructure
configs:
  - config_name: raw_5d
    data_files:
      - "data/raw_5d/*.parquet"
  - config_name: marks_1m
    data_files:
      - "data/marks_1m/*.jsonl.gz"
      - "data/marks_1m/*.parquet"
      - "data/marks_1m/*.zst"
---

<!-- julian data init: generated file; it is re-rendered with `julian data init --refresh`, so change the study, never this prose -->

# Queue imbalance at the touch and the next one-second mid move — dataset `raw`

This repository holds the bytes the study `tape-queue` pins for dataset `raw` (`hf:gamagambogam/res-tape-queue-data`
at revision `3f9c1ab`). The study's `RESEARCH.toml` is the source of truth: this repository mirrors its pins
and defines none of them.

## Pins

| pin | members | bytes | sha256 |
|---|---|---|---|
| raw_5d | 1 | 4096 | aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa |
| marks_1m | 4 | 12288 | cccccccccccccccccccccccccccccccccccccccccccccccccccccccccccccccc |

## Layout

julian writes one directory under `data/` per pin, each with a `MANIFEST.json` template
pre-filled from the study's record. `.gitattributes` in this repository already declares the LFS
filter for every member suffix the pins record, and `COLUMNS.md` is the column dictionary to fill
in.

The study's pin paths are relative to this repository's root, so a pin on this dataset spells the
whole path from here — `data/<pin>/<member>`, e.g. `data/raw_5d/<member>` — and `julian data adopt raw
<path>` points at this directory, never at a subdirectory of it.

The card deliberately carries no `size_categories`: julian does not know the dataset's size class,
and the Hub accepts only its own values. Add one yourself once it is known — `n<1K`, `1K<n<10K`,
`10K<n<100K`, `100K<n<1M`, `1M<n<10M` or `n>10M`.

The licence is declared as `license: other` / `license_name: other` because a study does not record
one; the Hub requires a lowercase slug there, so replace `other` with your licence's slug
(`mit`, `apache-2.0`, …) before publishing.

## Next steps

1. `git lfs install` — install the LFS filters once on this machine. julian never runs git.
2. Move the pinned members into their `data/<pin>/` directories and fill `COLUMNS.md`.
3. Commit. The study records the revision it reads, so a change here is a new revision there.
