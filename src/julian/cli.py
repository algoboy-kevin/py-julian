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

#: The closed v3 verb surface (PRD §9) and the kanban card that owns each
#: remaining stub. ``init`` and ``new`` are implemented (W2-A) and are gone.
CARDS: dict[str, str] = {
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
@click.argument("slug")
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
def init(slug: str, title, target, host, data_repo, res_id, git) -> None:
    """Create a research repository: manifest, README, notes, runner, Makefile.

    The scaffold is hermetic: it pins the template version, copies a small
    run.py instead of importing one, and writes no code the repository cannot
    read on its own. It creates no remote and pushes nothing (PRD 2.2).
    """
    from pathlib import Path

    from julian import gitops, templates

    try:
        clean_slug = templates.check_slug(slug)
    except templates.ScaffoldError as exc:
        click.echo(f"init: {exc}", err=True)
        raise SystemExit(2)

    destination = Path(target) if target else Path.cwd() / clean_slug

    # The david boundary comes first: a product workspace is refused by name,
    # not as a generic "not empty" directory.
    boundary = templates.david_boundary(destination)
    if boundary:
        click.echo(
            f"init: {destination} holds {boundary}: a research repo is not a david "
            "workspace, and julian writes no .david/, docs/requirements/ or AGENTS.md",
            err=True,
        )
        raise SystemExit(2)

    if destination.exists() and (not destination.is_dir() or any(destination.iterdir())):
        click.echo(f"init: {destination} already exists and is not empty", err=True)
        raise SystemExit(2)

    if res_id is None:
        res_id = templates.next_res_id(
            templates.catalogue_ids(templates.catalogue_path())
        )
    else:
        try:
            templates.res_id_number(res_id)
        except templates.ScaffoldError as exc:
            click.echo(f"init: {exc}", err=True)
            raise SystemExit(2)

    created = templates.created_today()
    files = templates.scaffold(
        slug=clean_slug,
        title=title or clean_slug,
        host=host,
        res_id=res_id,
        created=created,
        data_repo=data_repo,
    )

    for relative, text in files.items():
        path = destination / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8", newline="\n")

    if git:
        try:
            sha = gitops.init_repo(destination, f"init: scaffold {res_id} ({res_id.lower()})")
        except gitops.GitError as exc:
            click.echo(f"init: {exc}", err=True)
            raise SystemExit(2)
        click.echo(f"first commit {sha[:12]}")

    click.echo(f"initialised {res_id} at {destination} (host: {host})")


def _repo_root():
    """The nearest enclosing repository, or a fail-closed exit 2."""
    from pathlib import Path

    here = Path.cwd()
    for candidate in (here, *here.parents):
        if (candidate / "RESEARCH.toml").is_file():
            return candidate
    click.echo("new: not a julian repository (no RESEARCH.toml here or above)", err=True)
    raise SystemExit(2)


def _existing_file_ids(root, kind: str) -> list[str]:
    """Ids already taken by run, release or doc artifacts."""
    if kind == "run":
        return [p.parent.name for p in (root / "runs").glob("*/manifest.toml")]
    if kind == "release":
        return [p.stem for p in (root / "releases").glob("r*.json")]
    if kind == "doc":
        return [p.name.split("-")[0] for p in (root / "notes").glob("DOC*.md")]
    return []


def _spawn(
    kind: str,
    *,
    title: str = "",
    name: str = "",
    run_class: str = "exploratory",
    dependency_kind: str = "release",
) -> None:
    """Spawn one object with the next free id (PRD §9)."""
    from julian import manifest, templates

    root = _repo_root()
    path = root / "RESEARCH.toml"
    doc, diagnostics = manifest.load(path)
    if doc is None:
        for diagnostic in diagnostics:
            click.echo(f"new: {diagnostic.code}: {diagnostic.hint}", err=True)
        raise SystemExit(2)

    created = templates.created_today()
    if kind in templates.MANIFEST_KINDS:
        array_name = templates.MANIFEST_KINDS[kind]
        used = templates.used_ids(manifest.array_of_tables(doc, array_name), kind)
        # A pin is named, not numbered: `new pin --name capture` is its id.
        ident = (
            name or "TODO_name"
            if kind == "pin"
            else templates.next_kind_id(kind, used)
        )
        fragment = templates.manifest_entry(
            kind,
            ident,
            title=title,
            created=created,
            name=name,
            dependency_kind=dependency_kind,
        )
        # Append the stub, re-parse the whole file and rewrite it through the
        # tomlkit seam, so the scaffold's comments and key order survive. A
        # fragment that does not parse leaves the manifest untouched.
        previous = path.read_text(encoding="utf-8")
        path.write_text(
            previous.rstrip("\n") + "\n" + fragment, encoding="utf-8", newline="\n"
        )
        updated, problems = manifest.load(path)
        if updated is None:
            path.write_text(previous, encoding="utf-8", newline="\n")
            for diagnostic in problems:
                click.echo(f"new: {diagnostic.code}: {diagnostic.hint}", err=True)
            raise SystemExit(2)
        manifest.dump(updated, path)
        click.echo(f"{ident} ({kind}) added to RESEARCH.toml")
        return

    ident = templates.next_kind_id(kind, _existing_file_ids(root, kind))

    relative, text = templates.file_artifact(
        kind, ident, created=created, title=title, run_class=run_class
    )
    target = root / relative
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(text, encoding="utf-8", newline="\n")
    click.echo(f"{ident} written to {relative}")


@main.group(invoke_without_command=True)
@click.pass_context
def new(ctx: click.Context) -> None:
    """Spawn one object from the current repository's template.

    The kind selects the object: claim, probe, pin, run, dependency, finding,
    verdict, review, release or doc.
    """
    if ctx.invoked_subcommand is None:
        from julian import templates

        click.echo("new: a kind is required: " + ", ".join(templates.KINDS), err=True)
        raise SystemExit(2)


@new.command(name="claim")
@click.option("--title", default="", help="One falsifiable sentence (the statement).")
def new_claim(title: str) -> None:
    """Spawn a Claim, next free id."""
    _spawn("claim", title=title)


@new.command(name="probe")
@click.option("--title", default="", help="The question the probe answers.")
def new_probe(title: str) -> None:
    """Spawn a Probe, next free id."""
    _spawn("probe", title=title)


@new.command(name="pin")
@click.option("--name", default="", help="Pin name (default: TODO_name).")
@click.option("--title", default="", help="Fidelity note.")
def new_pin(name: str, title: str) -> None:
    """Spawn a Pin, next free id."""
    _spawn("pin", name=name, title=title)


@new.command(name="run")
@click.option(
    "--class",
    "run_class",
    type=click.Choice(["exploratory", "confirmatory", "verification"]),
    default="exploratory",
    show_default=True,
    help="Run class.",
)
def new_run(run_class: str) -> None:
    """Spawn a Run record, next free id."""
    _spawn("run", run_class=run_class)


@new.command(name="dependency")
@click.option(
    "--kind",
    "dependency_kind",
    type=click.Choice(["release", "pin", "engine"]),
    default="release",
    show_default=True,
    help="What the dependency points at.",
)
def new_dependency(dependency_kind: str) -> None:
    """Spawn a Dependency, next free id."""
    _spawn("dependency", dependency_kind=dependency_kind)


@new.command(name="finding")
@click.option("--title", default="", help="One-sentence result.")
def new_finding(title: str) -> None:
    """Spawn a Finding, next free id."""
    _spawn("finding", title=title)


@new.command(name="verdict")
@click.option("--title", default="", help="What the verdict establishes.")
def new_verdict(title: str) -> None:
    """Spawn a Verdict, next free id."""
    _spawn("verdict", title=title)


@new.command(name="review")
@click.option("--title", default="", help="The critique, in one sentence.")
def new_review(title: str) -> None:
    """Spawn a Review, next free id."""
    _spawn("review", title=title)


@new.command(name="release")
def new_release() -> None:
    """Spawn a Release placeholder, next free id."""
    _spawn("release")


@new.command(name="doc")
@click.option("--title", default="", help="Document title.")
def new_doc(title: str) -> None:
    """Spawn a Document, next free id."""
    _spawn("doc", title=title)


def _claims_root(verb: str):
    """The nearest enclosing julian repository, or a fail-closed exit 2."""
    from pathlib import Path

    here = Path.cwd()
    for candidate in (here, *here.parents):
        if (candidate / "RESEARCH.toml").is_file():
            return candidate
    click.echo(
        f"{verb}: not a julian repository (no RESEARCH.toml here or above)", err=True
    )
    raise SystemExit(2)


def _claims_report(verb: str, diagnostics) -> None:
    """Print every diagnostic; errors go to stderr and exit 2, the rest to stdout.

    A refutation's cascade is a declared consequence (``PROBE.CASCADE``, warning
    severity), so it is printed and the command still succeeds; only an error —
    a refusal to record a claim or a probe — exits 2.
    """
    failed = False
    for diagnostic in diagnostics:
        if diagnostic.is_error:
            failed = True
            click.echo(
                f"{verb}: {diagnostic.code}: {diagnostic.subject}: {diagnostic.hint}",
                err=True,
            )
        else:
            click.echo(
                f"{verb}: {diagnostic.code}: {diagnostic.subject}: {diagnostic.hint}"
            )
    if failed:
        raise SystemExit(2)


@main.command()
@click.argument("claim", metavar="CLAIM@REV")
@click.option(
    "--protocol",
    "protocol_path",
    default="",
    help="The evaluation protocol file (.json or .toml) to lock; required.",
)
def freeze(claim: str, protocol_path: str) -> None:
    """Freeze a Claim revision: require falsifier, decision rule and protocol; commit and write the anchor.

    Idempotent when the identical Claim is already frozen.
    """
    from julian import claims

    root = _claims_root("freeze")
    diagnostics = claims.freeze(root, claim, protocol_path or None)
    _claims_report("freeze", diagnostics)
    click.echo(f"{claim} frozen")


@main.group(invoke_without_command=True)
@click.pass_context
def probe(ctx: click.Context) -> None:
    """Record an apparatus result for a Claim: confirm or refute it."""
    if ctx.invoked_subcommand is None:
        click.echo("probe: a subcommand is required: confirm, refute", err=True)
        raise SystemExit(2)


@probe.command()
@click.argument("id")
@click.option("--result", "result", required=True, help="The measured apparatus result.")
@click.option(
    "--evidence",
    "evidence",
    required=True,
    type=click.Path(),
    help="The file whose SHA-256 binds the result.",
)
def confirm(id: str, result: str, evidence: str) -> None:
    """Record a confirmation of <id>."""
    from julian import claims

    root = _claims_root("probe confirm")
    diagnostics = claims.probe_confirm(root, id, result, evidence)
    _claims_report("probe confirm", diagnostics)
    click.echo(f"{id} confirmed")


@probe.command()
@click.argument("id")
@click.option("--result", "result", required=True, help="The measured apparatus result.")
@click.option(
    "--evidence",
    "evidence",
    required=True,
    type=click.Path(),
    help="The file whose SHA-256 binds the result.",
)
def refute(id: str, result: str, evidence: str) -> None:
    """Record a refutation of <id>; dependent objects are invalidated append-only."""
    from julian import claims

    root = _claims_root("probe refute")
    diagnostics = claims.probe_refute(root, id, result, evidence)
    _claims_report("probe refute", diagnostics)
    click.echo(f"{id} refuted")


@main.group(invoke_without_command=True)
@click.pass_context
def pin(ctx: click.Context) -> None:
    """Record, verify or audit pins: single, collection or derived."""
    if ctx.invoked_subcommand is None:
        click.echo("pin: a subcommand is required: add, verify, gaps", err=True)
        raise SystemExit(2)


def _pin_root():
    """The nearest enclosing julian repository, or a fail-closed exit 2."""
    from pathlib import Path

    here = Path.cwd()
    for candidate in (here, *here.parents):
        if (candidate / "RESEARCH.toml").is_file():
            return candidate
    click.echo("pin: not a julian repository (no RESEARCH.toml here or above)", err=True)
    raise SystemExit(2)


def _pin_report(verb: str, diagnostics) -> None:
    """Print every diagnostic; errors go to stderr and exit 2, the rest to stdout.

    A pin verb succeeds when the manifest can be trusted: warnings describe a
    declared state (a partial capture, an unverified pin) and do not fail the
    command, while any error does. Every line carries the code and the subject.
    """
    failed = False
    for diagnostic in diagnostics:
        if diagnostic.is_error:
            failed = True
            click.echo(
                f"{verb}: {diagnostic.code}: {diagnostic.subject}: {diagnostic.hint}",
                err=True,
            )
        else:
            click.echo(f"{diagnostic.code}: {diagnostic.subject}: {diagnostic.hint}")
    if failed:
        raise SystemExit(2)


@pin.command()
@click.argument("name")
@click.option(
    "--path",
    "paths",
    multiple=True,
    required=True,
    help="A member file relative to the repo root; repeat for a collection.",
)
@click.option("--fidelity", default="", help="Cadence and sampling limits (PRD 6.6).")
@click.option(
    "--parent",
    "parents",
    multiple=True,
    help="Name of an existing pin this derived pin consumes; repeatable.",
)
@click.option("--producer", default="", help="Run id that produced a derived pin.")
@click.option("--remote", default="", help="Where a copy lives; recorded, never written.")
@click.option(
    "--format-archive",
    default="",
    help="Archive-format member; record the digest pair with --format-working.",
)
@click.option(
    "--format-working",
    default="",
    help="Working-format member; record the digest pair with --format-archive.",
)
def add(
    name: str,
    paths,
    fidelity: str,
    parents,
    producer: str,
    remote: str,
    format_archive: str,
    format_working: str,
) -> None:
    """Record a pin and its parents in RESEARCH.toml (metadata only, no bytes moved)."""
    from julian import pins

    root = _pin_root()
    diagnostics = pins.add(
        root,
        name,
        paths,
        fidelity=fidelity,
        parents=parents,
        producer=producer,
        remote=remote,
        format_archive=format_archive,
        format_working=format_working,
    )
    _pin_report("pin add", diagnostics)
    click.echo(f"{name} recorded in RESEARCH.toml")


@pin.command(name="verify")
@click.argument("name")
@click.option(
    "--remote/--no-remote",
    "check_remote",
    default=False,
    show_default=True,
    help="Also re-hash the recorded remote: one read, never a write.",
)
def pin_verify(name: str, check_remote: bool) -> None:
    """Verify parents and local and remote bytes (the only network read)."""
    from julian import pins

    root = _pin_root()
    diagnostics = pins.verify(root, name, remote=check_remote)
    _pin_report("pin verify", diagnostics)
    where = "local and remote digests match" if check_remote else "local digests match"
    click.echo(f"{name} verified: {where}")


@pin.command()
@click.argument("name")
def gaps(name: str) -> None:
    """List the gaps that keep a collection pin incomplete."""
    from julian import pins

    root = _pin_root()
    diagnostics = pins.gaps(root, name)
    _pin_report("pin gaps", diagnostics)
    if not diagnostics:
        click.echo(f"{name}: complete, present and verified")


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