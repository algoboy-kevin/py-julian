"""The ``julian`` command surface.

This is the 0.1.0 scaffold: the entry point, the verbs and their contracts are
fixed, the bodies are not written. Every verb exits 2 and names the kanban card
that implements it, so nothing here can be mistaken for working software.

The surface is closed: PRD §9 fixes the verbs — sixteen, plus the read-only
``gate`` — and adding another is a PRD change, not a flag. ``sync`` is the one
exception: it exists only to refuse, so a typo cannot be mistaken for a missing
command. ``push``, ``pull`` and remote management have no verb at all.

Rule the scaffold already obeys: importing this module must stay cheap. Do not
import tomlkit, httpx, pyarrow or anything else at module level — the CLI is run
from pre-commit hooks and CI, and ``tests/test_cli.py`` asserts the import set.
"""

from __future__ import annotations

import click

from julian import SCHEMA, TEMPLATE_VERSION, __version__

EPILOG = (
    "julian owns identity, metadata and lifecycle while the repository owns "
    "code, environment and execution."
)

#: The closed v3 verb surface (PRD §9) and the kanban card that owns each stub.
CARDS: dict[str, str] = {
    "init": "t_59e59396",
    "new": "t_59e59396",
    "freeze": "t_db099b43",
    "probe": "t_db099b43",
    "pin": "t_0a449cbc",
    "run": "t_1c12cb0a",
    "check": "t_1c12cb0a",
    "doctor": "t_1c12cb0a",
    "gate": "t_1c12cb0a",
    "release": "t_ba46b0e7",
    "retire": "t_ba46b0e7",
    "reopen": "t_ba46b0e7",
    "catalog": "t_402b1456",
    "adopt": "t_402b1456",
    "alias": "t_ee566be8",
    "attach": "t_7afd0b7f",
}

#: The one transport word julian refuses to implement. Printed verbatim, to
#: stderr, exit 2 — a refusal must look exactly like a refusal.
SYNC_REFUSAL = (
    "julian does not move bytes: push, pull and remote management are out of "
    "scope (PRD 2.2)"
)

# Stub commands do not enforce PRD arity: a stub refuses before it looks at its
# arguments, so a missing argument never becomes a click usage error instead of
# the card message. The implementing worker restores the PRD arity.

def _refuse(verb: str) -> None:
    """A declared verb with no body yet: name its card and fail closed (exit 2)."""
    click.echo(f"{verb} is not implemented yet: see card {CARDS[verb]}", err=True)
    raise SystemExit(2)


@click.group(
    context_settings={"help_option_names": ["-h", "--help"]},
    epilog=EPILOG,
)
@click.version_option(__version__, "--version", "-V", prog_name="julian")
def main() -> None:
    """Per-repository research theses: scaffold, check, catalogue.

    One thesis, one repository. ``julian`` creates the repository's structure,
    verifies that what it claims is still true, and keeps a catalogue across
    every research repo you own.
    """


@main.command()
def version() -> None:
    """Print the package version and the schema/template it scaffolds."""
    click.echo(f"julian {__version__} (schema {SCHEMA}, template {TEMPLATE_VERSION})")


@main.command()
def sync() -> None:
    """Refuse transport operations: julian never moves bytes (PRD 2.2)."""
    click.echo(SYNC_REFUSAL, err=True)
    raise SystemExit(2)


@main.command()
@click.argument("slug", required=False, default=None)
@click.option("--title", default="", help="Human title; defaults to the slug.")
@click.option("--dir", "target", default=None, help="Where to create the repo (default: ./<slug>).")
@click.option(
    "--host",
    type=click.Choice(["github", "hf", "both"]),
    default="both",
    show_default=True,
    help="Where the repository lives; records the intended hosts in RESEARCH.toml.",
)
@click.option("--data-repo", default="", help="Artifact host, e.g. hf:owner/res-001-slug.")
@click.option("--id", "res_id", default=None, help="Force the RES-XXX id (default: next free).")
@click.option("--git/--no-git", default=True, help="Initialise a git repository.")
def init(slug: str | None, title, target, host, data_repo, res_id, git) -> None:
    """Create a research repository: RESEARCH.toml, thesis, plan, runner, Makefile.

    The scaffold is hermetic: it pins the template version, copies a small
    run.py instead of importing one, and writes no code the repository cannot
    read on its own.
    """
    _refuse("init")


@main.group(invoke_without_command=True)
@click.pass_context
def new(ctx: click.Context) -> None:
    """Spawn one object from the current repository's template.

    The kind selects the object: claim, probe, pin, run, dependency, finding,
    verdict, review, release or doc.
    """
    if ctx.invoked_subcommand is None:
        _refuse("new")


@new.command(name="claim")
def new_claim() -> None:
    """Spawn a Claim, next free id."""
    _refuse("new")


@new.command(name="probe")
def new_probe() -> None:
    """Spawn a Probe, next free id."""
    _refuse("new")


@new.command(name="pin")
def new_pin() -> None:
    """Spawn a Pin, next free id."""
    _refuse("new")


@new.command(name="run")
def new_run() -> None:
    """Spawn a Run record, next free id."""
    _refuse("new")


@new.command(name="dependency")
def new_dependency() -> None:
    """Spawn a Dependency, next free id."""
    _refuse("new")


@new.command(name="finding")
def new_finding() -> None:
    """Spawn a Finding, next free id."""
    _refuse("new")


@new.command(name="verdict")
def new_verdict() -> None:
    """Spawn a Verdict, next free id."""
    _refuse("new")


@new.command(name="review")
def new_review() -> None:
    """Spawn a Review, next free id."""
    _refuse("new")


@new.command(name="release")
def new_release() -> None:
    """Spawn a Release placeholder, next free id."""
    _refuse("new")


@new.command(name="doc")
def new_doc() -> None:
    """Spawn a Document, next free id."""
    _refuse("new")


@main.command()
@click.argument("claim", metavar="CLAIM@REV", required=False, default=None)
def freeze(claim: str | None) -> None:
    """Freeze a Claim revision: require falsifier, decision rule and protocol; commit and write the anchor.

    Idempotent when the identical Claim is already frozen.
    """
    _refuse("freeze")


@main.group(invoke_without_command=True)
@click.pass_context
def probe(ctx: click.Context) -> None:
    """Record an apparatus result for a Claim: confirm or refute it."""
    if ctx.invoked_subcommand is None:
        _refuse("probe")


@probe.command()
@click.argument("id", required=False, default=None)
def confirm(id: str | None) -> None:
    """Record a confirmation of <id>."""
    _refuse("probe")


@probe.command()
@click.argument("id", required=False, default=None)
def refute(id: str | None) -> None:
    """Record a refutation of <id>; dependent objects are invalidated append-only."""
    _refuse("probe")


@main.group(invoke_without_command=True)
@click.pass_context
def pin(ctx: click.Context) -> None:
    """Record, verify or audit pins: single, collection or derived."""
    if ctx.invoked_subcommand is None:
        _refuse("pin")


@pin.command()
def add() -> None:
    """Record a pin and its parents."""
    _refuse("pin")


@pin.command(name="verify")
def pin_verify() -> None:
    """Verify parents and local and remote bytes (the only network read)."""
    _refuse("pin")


@pin.command()
def gaps() -> None:
    """List the gaps that keep a collection pin incomplete."""
    _refuse("pin")


@main.group(invoke_without_command=True)
@click.pass_context
def run(ctx: click.Context) -> None:
    """Index a run from its manifest, or attach a verification run to it."""
    if ctx.invoked_subcommand is None:
        _refuse("run")


@run.command()
def record() -> None:
    """Index a run from its manifest."""
    _refuse("run")


@run.command(name="verify")
def run_verify() -> None:
    """Attach a verification run to exactly one source run."""
    _refuse("run")


@main.command()
@click.option("--json", "as_json", is_flag=True, default=False, help="Machine-readable output.")
def check(as_json: bool) -> None:
    """Fail closed: the manifest, its pins and its runs are internally consistent.

    Exit 0 clean, 2 on any finding.
    """
    _refuse("check")


@main.command()
@click.option("--json", "as_json", is_flag=True, default=False, help="Machine-readable output.")
def doctor(as_json: bool) -> None:
    """Report what check cannot: unmanaged files, template drift, single-copy evidence."""
    _refuse("doctor")


@main.command()
def gate() -> None:
    """Print the verdict for a transition without performing it (read-only)."""
    _refuse("gate")


@main.group(invoke_without_command=True)
@click.pass_context
def release(ctx: click.Context) -> None:
    """Publish a Release; the gate is read-only until then."""
    if ctx.invoked_subcommand is None:
        _refuse("release")


@release.command()
@click.argument("id", required=False, default=None)
def publish(id: str | None) -> None:
    """Gate on durability, digests, verdicts and README; write the immutable artifact."""
    _refuse("release")


@main.command()
@click.option("--reason", default="", help="Why the Thesis is retired.")
def retire(reason: str) -> None:
    """Gate on final Release and verified pins; mark the Thesis read-only."""
    _refuse("retire")


@main.command()
@click.argument("id", required=False, default=None)
def reopen(id: str | None) -> None:
    """Return a concluded or retired Thesis to active, appending history."""
    _refuse("reopen")


@main.command()
def catalog() -> None:
    """Rebuild the derived index; report id collisions.

    The index is derived, never authored: deleting it and rebuilding must
    produce the same bytes.
    """
    _refuse("catalog")


@main.command()
@click.option("--scan", "scan", default=None, help="Directory to scan for unlisted repositories.")
def adopt(scan: str | None) -> None:
    """Bring an existing directory into the model without inventing content."""
    _refuse("adopt")


@main.command()
def alias() -> None:
    """Record a repository rename so old citations resolve."""
    _refuse("alias")


@main.command()
@click.option("--venue", "venues", multiple=True, help="Venue tag, e.g. hyperliquid.")
@click.option("--asset", "assets", multiple=True, help="Asset-class tag, e.g. equity.")
@click.option("--method", "methods", multiple=True, help="Method tag, e.g. market-making.")
@click.option("--code-host", default="", help="e.g. github:owner/res-001-slug")
@click.option("--data-host", default="", help="e.g. hf:owner/res-001-slug")
def attach(venues, assets, methods, code_host, data_host) -> None:
    """Attach catalogue metadata to this repository (local only)."""
    _refuse("attach")