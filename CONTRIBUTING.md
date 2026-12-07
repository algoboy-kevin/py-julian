# Contributing

## Branch model

| branch | holds |
|---|---|
| `main` | released state; protected; only a release PR lands here |
| `development` | the next release; integration branch; protected |
| `<pfx>/<CARD>-<slug>` | one task, e.g. `kj/t_ad749abf-init-command` |
| `pm-<slug>` | owner-instructed product-model work |

Never push to `main` or `development` directly. Open a PR against `development`; a release PR
goes `development → main`.

## The task loop

1. `git switch development && git pull --ff-only`
2. `git switch -c <pfx>/<CARD>-<slug>`
3. Make the smallest change that satisfies the card's acceptance lines.
4. `make check` — must be green.
5. `git commit -m "feat(<area>): <what changed> (<CARD>)"` — **no trailers of any kind** (no
   `Co-authored-by`, no `Signed-off-by`); a squash commit inherits them and credits strangers on
   a public repository.
6. PR into `development`, body carries the gate output and a *what this does not prove* section.

## Gates

```bash
make test     # pytest
make smoke    # julian --version and --help from the venv
make check    # both
david validate && david check && david doctor
```

CI runs `pytest` (required) and `david acceptance` (reported, not required — it is skipped for
PRs that do not target `development`).

## Rules that are not negotiable

- **The scaffold must stay a scaffold.** A verb may be declared and unimplemented (it exits `2`
  and names its card). A verb must never return success without doing the work the PRD promises.
- **The CLI stays cheap.** Nothing heavy at module level in `src/julian/cli.py`; `tomlkit` and
  friends are imported inside the command that needs them. `tests/test_cli.py` enforces the
  import set — do not weaken it to make an import convenient.
- **Templates are versioned and hermetic.** A scaffolded repository copies its runner and pins
  `template = "res-v1"`; it never imports a moving platform. Bumping the template means a new
  version string and a `doctor` rule that reports drift — never a silent in-place change.
- **`RESEARCH.toml` is the only manifest.** Do not add a second metadata file, a sidecar JSON or
  a database. Metadata that does not fit the schema is a schema change with a PRD update.
- **Comments survive.** Anything that rewrites `RESEARCH.toml` uses `tomlkit` so the author's
  comments and formatting are preserved.
- **No network at rest.** Read-only verbs (`check`, `doctor`, `catalog` on local clones) must work
  offline. Verbs that touch a remote say so in their name or in an explicit `--push` flag.

## Release

1. CHANGELOG: move `Unreleased` into the new version; state measured facts (suite duration, gate
   results) and the *known limits at cut*.
2. PR `development → main`; the body names every card closed by the cut.
3. After merge: `gh release create vX.Y.Z --notes-file` from the CHANGELOG section, tag `main`.
4. Bump `__version__` and, only with a schema change, `SCHEMA` in `src/julian/__init__.py`.
