---
id: S19
title: "Materialisation contract"
summary: "data status and data fetch: consent, staging, verification, and the write perimeter."
state: implemented
requirements: ["R14"]
needs: ["S17", "S18"]
paths: ["src/julian/data.py", "src/julian/cli.py", "tests/"]
blocked: false
body: ""
---

## Invocation

```
julian data status [--dataset <id>] [--json]
julian data fetch [<id>...] [--all] [--dry-run] [--yes] [--into <dir>]
```

`data adopt` is not here: adoption is resolution, and it lives in S17, so a machine that never
fetches can still point julian at a checkout.

`data status` is offline and read-only. `data fetch` is the only verb in the product that moves
bytes.

## Modes

1. `--dry-run`: print members, expected bytes, free disk and destination; no network, no write.
2. Interactive: ask `Download <repo>@<commit> (<bytes> bytes, <n> file[s]) into <destination>? [y/N]`.
3. Non-interactive without `--yes` and without a standing consent file: exit 2 naming `--yes`.
4. Present and matching: no network, exit 0.

Standing consent is one create-exclusive file per grant at
`<data home>/consent/<owner>/<name>@<commit>`. It never skips the prompt for any verb other
than `data fetch`.

## The pull

`hf download <repo> --repo-type dataset --revision <commit> --include <path>... --local-dir <staging>`.
Execute the downloader through the existing subprocess helper, check its exit code only, and
never parse its output: julian re-hashes everything it fetched, so the downloader is an
untrusted mover. `gh:` and other identities report "fetch not supported, use `data adopt`".

## Staging and atomicity

Stage in `<root>/.partial-<pid>-<rand>/` on the same filesystem, verify the pin digest there,
then rename into `<root>/<commit>/<pin path>`. A rename that fails because the target exists
means another process won: discard the staging copy and verify the winner by digest. Keep
verified files read-only. A mismatch leaves the staging directory in place and prints its path
— julian does not delete what it was not asked about.

## The write perimeter (what the test asserts)

One tmp sandbox holds the study, the data home and a sibling directory. Snapshot every path
with digest, mode and modification time before and after. After `data fetch` the only created
or changed paths are under `<data home>/datasets/**` and `<data home>/consent/**`; everything
else is bit-identical, including `.git/`. A ledger wraps subprocess execution for the whole
invocation and asserts the binary and argv of every call. The same assertions run on the
failure path.

## Findings

| code | when |
|---|---|
| `PIN.LOCAL_ABSENT` | the dataset is not on this machine (error in this verb) |
| `PIN.MISMATCH` | fetched bytes do not match the record |
| `PIN.MISSING` | the downloader exited 0 but a member is absent from staging |
| `DS.CONSENT_REQUIRED` | non-interactive without consent or `--yes` |
| `DS.FETCH_UNSUPPORTED` | the identity has no supported fetcher |
| `DS.FETCH` | usage: neither `<id>...` nor `--all`, both at once, or a dataset with no pins |
| `DS.FETCH_FAILED` | the downloader could not be executed or exited non-zero |
| `DS.UNKNOWN` | no `[[dataset]]` entry with that id |
| `DS.REVISION_UNRECORDED` | the recorded revision is not a commit, so the cache has no key |
| `DS.DISK` | free space is less than the expected bytes |

## Composition

No verb other than `data` may fetch or clone: `run`, `check`, `release` and `retire` report the
finding and stop. `data fetch` writes no manifest key; `pin verify` owns the flags.

## Verification

1. Sandbox diff on success and on failure.
2. Subprocess ledger: exactly one downloader argv, `download` subcommand only.
3. Consent: prompt path, refusal path, standing-consent path.
4. Idempotent second run: zero network.
5. `--dry-run` opens no socket.
