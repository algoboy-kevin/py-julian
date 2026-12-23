---
id: S18
title: "Remote verification contract"
summary: "How a single file and a collection are proved at a recorded revision, and what a match may write."
state: implemented
requirements: ["R13"]
needs: ["S16"]
paths: ["src/julian/hashing.py", "src/julian/pins.py", "src/julian/cli.py", "tests/"]
blocked: false
body: ""
---

## Invocation

`julian pin verify <name> [--remote] [--dataset <id>] [--revision <sha>] [--all]`

Exit `0` on a match, `2` on any finding, `2` on usage. `--remote` is the only mode that may
write, and only on a match.

`--revision <sha>` reads the remote at that revision for the call without recording it on the pin
(S16: the dataset's revision is the pin's revision); the default stays the declared dataset revision,
else the study HEAD. `--revision` without `--remote` is a usage error. A transient remote read (transport error, HTTP 408/429/5xx) is retried `--retries N` times (default 2) with doubling backoff; a definitive status is never retried, and an exhausted retry names the attempt count in the PIN.REMOTE_UNVERIFIABLE hint.

## The two shapes

A single-file pin is proved by one read whose digest must equal the pin's `sha256`.

A collection pin is **not** proved by one read: its `sha256` is the digest of canonical lines
over the sorted members (`relpath`, `size`, `sha256`), so verification needs a member listing.
Two injected seams, both faked in tests:

- `fetcher(url) -> bytes | stream | hex digest`
- `lister(remote, revision) -> [(relpath, size, sha256)]`

`hf:<owner>/<repo>/<path>` resolves to
`https://huggingface.co/datasets/<owner>/<repo>/resolve/<commit>/<path>`. The listing uses the
repository's tree endpoint at the same commit. A response that carries only a git blob id for a
small file is streamed and hashed; an LFS object's recorded digest is the sha256.

## What a match writes

`replicated = true` and `verified = true`, through the existing atomic manifest dump. A
mismatch writes nothing. `PIN.LFS_POINTER` is not a mismatch: it means the local or remote file
is a ~130-byte pointer, and the remedy is `git lfs pull` or `julian data fetch`.

## Credentials

The token comes from the environment or the downloader's own login store. It is never placed on
a process argument list, never written into a diagnostic hint, and never sent to a host that
does not own the repository — a cross-host redirect drops the header.

## Findings

| code | when |
|---|---|
| `PIN.MISMATCH` | a member's digest differs from the record |
| `PIN.LFS_POINTER` | a member is an unfetched pointer file |
| `PIN.REMOTE_AUTH` | 401/403, split into missing token and refused token |
| `PIN.REMOTE_NOT_FOUND` | 404 at the recorded commit |
| `PIN.REMOTE_UNVERIFIABLE` | a remote is recorded and could not be read |

## Verification

1. Offline suite: every remote case runs through the injected seams; a socket guard fails the
   test if anything else connects.
2. One live test, skipped unless explicitly enabled.
3. Idempotence: a second `--remote` run performs one read and writes nothing new.
4. A mismatch leaves the manifest byte-identical.
