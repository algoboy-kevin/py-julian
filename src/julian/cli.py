"""The ``julian`` command surface.

This is the v3 command surface. The entry point, the verbs and their contracts
are fixed; the bodies arrive with their cards. Every verb that is not
implemented exits 2 and names the kanban card that implements it, so nothing
here can be mistaken for working software.

The surface is closed: PRD §9 fixes the verbs — the original sixteen, the
``dataset`` group (``add``, S16), the ``data`` group (``status``, ``fetch``,
``adopt`` and ``init``, S16-S20), the ``handover`` group (``touch``, R7.4), the
``claim`` group (``supersede``, ``diff``, R2.4), the ``verdict`` group
(``accept``, R6) and the read-only ``gate`` — and adding another is a PRD
change, not a flag. ``sync`` is the one exception: it exists only to refuse, so
a typo cannot be mistaken for a missing command. ``push``, ``pull`` and remote
management have no verb at all.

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
#: remaining stub. ``init`` and ``new`` are implemented (W2-A) and are gone;
#: ``release``, ``retire`` and ``reopen`` are implemented (W6-A); ``catalog``,
#: ``adopt`` and ``alias`` are implemented (W8).
CARDS: dict[str, str] = {
    "freeze": "t_db099b43",
    "probe": "t_db099b43",
    "pin": "t_0a449cbc",
    "run": "t_1c12cb0a",
    "check": "t_1c12cb0a",
    "doctor": "t_1c12cb0a",
    "gate": "t_1c12cb0a",
    "attach": "t_7afd0b7f",
}

#: The one transport word julian refuses to implement. Printed verbatim, to
#: stderr, exit 2 — a refusal must look exactly like a refusal. Since D1 = B
#: (2026-12-11) the sentence cannot say julian moves no bytes: `data fetch`
#: does, into the data root, and this line has to say so (PRD §2.2, §9).
SYNC_REFUSAL = (
    "julian has no sync verb: remote management is out of scope; only "
    "`julian data fetch` moves bytes, and only into the data root (PRD 2.2)"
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
    """Refuse transport operations: only data fetch moves bytes (PRD 2.2)."""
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
        return [p.stem for p in (root / "releases").glob("*.json")]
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
    ident: str = "",
    revision: int = 1,
    supersedes: str = "",
    run_id: str = "",
    claim: str = "",
    tier: str = "",
    findings: tuple[str, ...] = (),
    outcome: str = "",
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
    if kind == "release":
        used = templates.used_ids(
            manifest.array_of_tables(doc, "release"), kind
        ) + _existing_file_ids(root, kind)
        ident = templates.next_kind_id(kind, used)
        click.echo(
            f"{ident} (release): next free id;"
            f" `julian release publish {ident}` writes the immutable artifact"
        )
        return
    if kind in templates.MANIFEST_KINDS:
        array_name = templates.MANIFEST_KINDS[kind]
        used = templates.used_ids(manifest.array_of_tables(doc, array_name), kind)
        # A pin is named, not numbered: `new pin --name capture` is its id.
        ident = ident or (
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
            revision=revision,
            supersedes=supersedes,
            run=run_id,
            claim=claim,
            tier=tier,
            findings=findings,
            outcome=outcome,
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
        label = f"{ident}@rev{revision}" if revision != 1 else ident
        click.echo(f"{label} ({kind}) added to RESEARCH.toml")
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
@click.option(
    "--rev",
    "revision_ref",
    default="",
    help="Mint the next revision of an existing claim, e.g. C1@rev2.",
)
@click.option(
    "--supersedes",
    "supersedes_ref",
    default="",
    help="The revision the new one replaces, e.g. C1@rev1; derives id and number.",
)
def new_claim(title: str, revision_ref: str, supersedes_ref: str) -> None:
    """Spawn a Claim, next free id, or the next revision of an existing one."""
    if not (revision_ref or supersedes_ref):
        _spawn("claim", title=title)
        return
    from julian import claims

    root = _repo_root()
    plan, diagnostics = claims.plan_revision(root, revision_ref, supersedes_ref)
    if diagnostics or plan is None:
        for diagnostic in diagnostics:
            click.echo(f"new: {diagnostic.code}: {diagnostic.hint}", err=True)
        raise SystemExit(2)
    _spawn(
        "claim",
        title=title,
        ident=plan.claim_id,
        revision=plan.rev,
        supersedes=plan.supersedes,
    )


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
@click.option("--run", "run_id", default="", help="The run the Finding is attributed to.")
@click.option("--claim", "claim", default="", help="The Claim revision it evaluates, e.g. C1@rev2.")
@click.option(
    "--tier",
    type=click.Choice(["proxy", "replicated", "direct"]),
    default="proxy",
    show_default=True,
    help="Evidence tier.",
)
def new_finding(title: str, run_id: str, claim: str, tier: str) -> None:
    """Spawn a Finding, next free id."""
    _spawn("finding", title=title, run_id=run_id, claim=claim, tier=tier)


@new.command(name="verdict")
@click.option("--title", default="", help="What the verdict establishes.")
@click.option("--claim", "claim", default="", help="The Claim revision it adjudicates, e.g. C1@rev2.")
@click.option(
    "--findings",
    "findings",
    multiple=True,
    help="A Finding id the Verdict cites; repeatable or comma-separated.",
)
@click.option(
    "--outcome",
    "outcome",
    default="",
    metavar="[accept|refute|inconclusive]",
    help="The decision the Verdict records: accept, refute or inconclusive.",
)
@click.option(
    "--tier",
    type=click.Choice(["proxy", "replicated", "direct"]),
    default="proxy",
    show_default=True,
    help="Evidence tier.",
)
def new_verdict(
    title: str, claim: str, findings: tuple[str, ...], outcome: str, tier: str
) -> None:
    """Spawn a Verdict, next free id."""
    from julian.model import VERDICT_OUTCOMES, verdict_outcome

    chosen = verdict_outcome(outcome)
    if outcome.strip() and not chosen:
        click.echo(
            f"new: outcome {outcome!r} is not one of {', '.join(VERDICT_OUTCOMES)}",
            err=True,
        )
        raise SystemExit(2)
    cited = tuple(
        item.strip()
        for value in findings
        for item in value.split(",")
        if item.strip()
    )
    _spawn(
        "verdict",
        title=title,
        claim=claim,
        tier=tier,
        findings=cited,
        outcome=chosen,
    )


@new.command(name="review")
@click.option("--title", default="", help="The critique, in one sentence.")
def new_review(title: str) -> None:
    """Spawn a Review, next free id."""
    _spawn("review", title=title)


@new.command(name="release")
def new_release() -> None:
    """Mint the next free Release id; `release publish` writes the artifact."""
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
def claim(ctx: click.Context) -> None:
    """Inspect a Claim's revisions, or move the one it replaces to superseded."""
    if ctx.invoked_subcommand is None:
        click.echo("claim: a subcommand is required: diff, supersede", err=True)
        raise SystemExit(2)


@claim.command()
@click.argument("claim", metavar="CLAIM@REV")
def supersede(claim: str) -> None:
    """Move a frozen or adjudicated revision to superseded; its anchor stays resolvable."""
    from julian import claims

    root = _claims_root("claim supersede")
    diagnostics = claims.supersede(root, claim)
    _claims_report("claim supersede", diagnostics)
    click.echo(f"{claim} superseded")


@claim.command()
@click.argument("before", metavar="CLAIM@REV")
@click.argument("after", metavar="CLAIM@REV")
def diff(before: str, after: str) -> None:
    """Show what changed between two revisions: every field and the protocol JSON."""
    from julian import claims

    root = _claims_root("claim diff")
    change, diagnostics = claims.diff(root, before, after)
    _claims_report("claim diff", diagnostics)
    if change is not None:
        for line in change.lines():
            click.echo(line)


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
def verdict(ctx: click.Context) -> None:
    """Accept a proposed Verdict: record its outcome and adjudicate the Claim."""
    if ctx.invoked_subcommand is None:
        click.echo("verdict: a subcommand is required: accept", err=True)
        raise SystemExit(2)


@verdict.command()
@click.argument("id")
@click.option(
    "--outcome",
    "outcome",
    default="",
    metavar="[accept|refute|inconclusive]",
    help="The decision the Verdict records: accept, refute or inconclusive.",
)
def accept(id: str, outcome: str) -> None:
    """Accept a proposed Verdict, recording its outcome."""
    from julian import claims

    root = _claims_root("verdict accept")
    diagnostics = claims.verdict_accept(root, id, outcome)
    _claims_report("verdict accept", diagnostics)
    click.echo(f"{id} accepted")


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
    required=False,
    help=(
        "A member file or directory relative to the pin's dataset root; repeat for a"
        " collection. A dataset pin defaults to data/<name>."
    ),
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
    "--dataset",
    "dataset",
    default="",
    help="Declared dataset id this pin reads from; default: the implicit self dataset.",
)
@click.option(
    "--data-root",
    "data_root",
    default=None,
    help="Explicit dataset root for this call; it never falls through to another root.",
)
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
@click.option(
    "--replace",
    "replace",
    is_flag=True,
    default=False,
    help="Re-record an existing pin against the current bytes instead of refusing it.",
)
@click.option(
    "--incomplete",
    "incomplete",
    is_flag=True,
    default=False,
    help="Record the pin as partial (complete = false) without naming a gap.",
)
@click.option(
    "--gaps",
    "gaps_file",
    default="",
    help=(
        "JSON file of gap records (a list of {start_ns, end_ns, channel} objects, or"
        " gap strings); each record is named in the manifest and the pin is partial."
    ),
)
def add(
    name: str,
    paths,
    fidelity: str,
    parents,
    producer: str,
    remote: str,
    dataset: str,
    data_root: str | None,
    format_archive: str,
    format_working: str,
    replace: bool,
    incomplete: bool,
    gaps_file: str,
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
        gaps_file=gaps_file,
        complete=False if incomplete else None,
        dataset=dataset,
        data_root=data_root,
        replace=replace,
    )
    _pin_report("pin add", diagnostics)
    done = "replaced" if replace else "recorded"
    click.echo(f"{name} {done} in RESEARCH.toml")


@pin.command(name="verify")
@click.argument("name")
@click.option(
    "--remote/--no-remote",
    "check_remote",
    default=False,
    show_default=True,
    help=(
        "Also read the recorded remote at its revision; a match records"
        " replicated and verified."
    ),
)
@click.option(
    "--revision",
    default="",
    help=(
        "Revision an hf: remote is read at for this call, never recorded; default:"
        " the pin's dataset revision, else the study HEAD."
    ),
)
@click.option(
    "--retries",
    type=click.IntRange(min=0),
    default=None,
    help=(
        "Retry a transient remote read (timeout, transport error, HTTP 5xx/429) up"
        " to N times with short backoff; default 2."
    ),
)
@click.option(
    "--data-root",
    "data_root",
    default=None,
    help="Explicit dataset root for this call; it never falls through to another root.",
)
def pin_verify(
    name: str,
    check_remote: bool,
    revision: str,
    retries: int | None,
    data_root: str | None,
) -> None:
    """Verify parents and local and remote bytes; a remote match records the flags."""
    from julian import pins
    from julian.model import Diagnostic

    if revision and not check_remote:
        raise click.UsageError("--revision needs --remote")
    if retries is not None and not check_remote:
        raise click.UsageError("--retries needs --remote")
    root = _pin_root()
    dataset_root, _, findings = pins.resolve_pin(root, name, data_root=data_root)
    if dataset_root is None:
        errors = [finding for finding in findings if finding.is_error]
        if not errors:
            errors = [
                Diagnostic(
                    "PIN.LOCAL_ABSENT",
                    "error",
                    subject=name,
                    hint=(
                        f"pin {name!r}: the dataset it reads is not on this machine, so"
                        " its bytes cannot be hashed; run `git lfs pull`, `julian data"
                        " fetch <dataset>` or `julian data adopt <dataset> <path>`"
                    ),
                )
            ]
        _pin_report("pin verify", errors)
        raise SystemExit(2)
    # A warnings-only resolution (two roots matched) is printed, never fatal.
    for finding in findings:
        if not finding.is_error:
            _pin_report("pin verify", [finding])
    diagnostics = pins.verify(
        root,
        name,
        remote=check_remote,
        dataset_root=dataset_root,
        revision=revision,
        retries=pins.REMOTE_RETRIES if retries is None else retries,
    )
    _pin_report("pin verify", diagnostics)
    where = "local and remote digests match" if check_remote else "local digests match"
    click.echo(f"{name} verified: {where} at {dataset_root}")


@pin.command()
@click.argument("name")
@click.option(
    "--record",
    "record",
    default="",
    help=(
        "JSON file of gap records (a list of {start_ns, end_ns, channel} objects, or"
        " gap strings) to record on the pin, then list its gaps."
    ),
)
def gaps(name: str, record: str) -> None:
    """List the gaps that keep a collection pin incomplete."""
    from julian import pins

    root = _pin_root()
    if record:
        _pin_report("pin gaps", pins.record_gaps(root, name, record))
        click.echo(f"{name}: gaps recorded")
    diagnostics = pins.gaps(root, name)
    _pin_report("pin gaps", diagnostics)
    if not diagnostics:
        click.echo(f"{name}: complete, present and verified")


#: The dataset roles and visibilities S16 names. Mirrors ``julian.pins``; kept
#: literal here so importing the CLI stays cheap.
DATASET_ROLES = ("captured", "derived", "reference")
DATASET_VISIBILITIES = ("public", "private")


@main.group(invoke_without_command=True)
@click.pass_context
def dataset(ctx: click.Context) -> None:
    """Declare the datasets a study reads from (S16)."""
    if ctx.invoked_subcommand is None:
        click.echo("dataset: a subcommand is required: add", err=True)
        raise SystemExit(2)


@dataset.command(name="add")
@click.argument("dataset_id")
@click.option(
    "--repo",
    required=True,
    help="Repository identity, e.g. hf:owner/name; never a path.",
)
@click.option(
    "--role",
    required=True,
    type=click.Choice(DATASET_ROLES),
    help="What the dataset is to this study.",
)
@click.option(
    "--revision",
    default="",
    help="Tag, branch or commit the bytes were captured at; empty records none yet.",
)
@click.option(
    "--visibility",
    required=True,
    type=click.Choice(DATASET_VISIBILITIES),
    help="Who may read the dataset repository.",
)
def dataset_add(
    dataset_id: str, repo: str, role: str, revision: str, visibility: str
) -> None:
    """Write one ``[[dataset]]`` entry into RESEARCH.toml (S16).

    The entry goes through the same shape and declaration validators ``check``
    runs, so a declaration that would fail ``check`` is refused with the same
    code and the manifest keeps its bytes. An empty ``--revision`` is written
    as given and reported as ``DS.REVISION_UNRECORDED``.
    """
    from julian import pins

    root = _claims_root("dataset add")
    diagnostics = pins.declare(
        root,
        dataset_id,
        repo=repo,
        role=role,
        revision=revision,
        visibility=visibility,
    )
    if _print_diagnostics(diagnostics):
        raise SystemExit(2)
    ident = dataset_id.strip()
    click.echo(f"dataset {ident} declared in RESEARCH.toml")
    click.echo(
        f"next: julian pin add <name> --dataset {ident} --path <member path"
        " relative to the dataset root>"
    )


# --- data: where a dataset lives on this machine (S17), and the one fetch --


@main.group(invoke_without_command=True)
@click.pass_context
def data(ctx: click.Context) -> None:
    """Report where each dataset resolves, adopt, fetch, or scaffold a data repository.

    status and adopt are offline and read-only: adoption is resolution, not
    materialisation, so a machine that will never fetch can still check a study
    against an existing checkout (S17). fetch is the single exception in the
    product — the one verb that moves bytes, and only into the data root (S19,
    PRD §2.2 as amended by D1 = B). init writes the text of a dataset repository
    into a directory the operator names and touches no remote at all (S20).
    """
    if ctx.invoked_subcommand is None:
        click.echo(
            "data: a subcommand is required: status, fetch, adopt, init", err=True
        )
        raise SystemExit(2)


def _pin_state(diagnostics) -> str:
    """One word for a pin's local bytes, from the diagnostics it produced."""
    codes = {diagnostic.code for diagnostic in diagnostics}
    if "PIN.LFS_POINTER" in codes:
        return "a git-lfs pointer (bytes not fetched)"
    if "PIN.MISMATCH" in codes:
        return "mismatch"
    if "PIN.MISSING" in codes or "PIN.UNREADABLE" in codes:
        return "missing"
    if "PIN.UNVERIFIABLE" in codes:
        return "unverifiable"
    return "present"


def _self_revision(base) -> str:
    """The commit the study runs at, for the implicit ``self`` dataset (S16).

    A local git read: no socket and no credential. A repository with no commit
    yet, or no git binary, reports no revision rather than inventing one.
    """
    from julian import gitops

    try:
        return gitops.head_rev(base)
    except Exception:  # git missing or unrunnable: unrecorded, never a crash
        return ""


def _dataset_report(root, dataset_id: str | None, data_root: str | None):
    """The per-dataset rows ``data status`` prints and serialises (S17/S19).

    Returns ``(rows, diagnostics)``; ``rows`` is one mapping per dataset with
    its identity, revision, the root that won (or absent), the bytes present
    against the bytes recorded, one state per pin, and the next command.
    """
    from pathlib import Path

    from julian import manifest, pins
    from julian.model import Diagnostic

    base = Path(root).resolve()
    document, problems = manifest.load(base / "RESEARCH.toml")
    if document is None:
        return None, problems
    declared = pins.declaration_index(document)
    if dataset_id and dataset_id != pins.SELF and dataset_id not in declared:
        return None, [
            Diagnostic(
                "DS.UNKNOWN",
                "error",
                subject=dataset_id,
                hint=(
                    f"no [[dataset]] entry with id {dataset_id!r} in RESEARCH.toml; "
                    + pins.declaration_hint(dataset_id)
                ),
            )
        ]
    wanted = [dataset_id] if dataset_id else [pins.SELF, *declared]
    entries = [
        entry for entry in (document.get("data", []) or []) if hasattr(entry, "get")
    ]

    rows: list[dict] = []
    diagnostics: list[Diagnostic] = []
    for ident in wanted:
        if not ident:
            continue
        if ident == pins.SELF:
            repo, revision, role, visibility = (
                "this repository",
                _self_revision(base),
                "captured",
                "",
            )
            dataset_root, kind, findings = base, pins.SELF, []
        else:
            entry = declared[ident]
            repo = str(entry.get("repo") or "")
            revision = str(entry.get("revision") or "")
            role = str(entry.get("role") or "")
            visibility = str(entry.get("visibility") or "")
            dataset_root, kind, findings = pins.resolve(
                base, ident, doc=document, data_root=data_root
            )
        diagnostics.extend(findings)

        recorded_total = 0
        present_total = 0
        pin_rows: list[dict] = []
        pin_diagnostics: list = []
        for pin_entry in entries:
            if pins.dataset_of(pin_entry) != ident:
                continue
            name = str(pin_entry.get("name") or "")
            try:
                recorded_total += int(pin_entry.get("bytes") or 0)
            except (TypeError, ValueError):
                pass
            if dataset_root is None:
                state = "not checked (dataset absent)"
                pin_diagnostics.append(
                    Diagnostic(
                        "PIN.LOCAL_ABSENT",
                        "warn",
                        subject=name,
                        hint=(
                            f"pin {name!r} reads dataset {ident!r}, which is not on this"
                            " machine, so it was not re-hashed"
                        ),
                    )
                )
            else:
                problems_here = pins.verify(
                    base, name, remote=False, dataset_root=dataset_root
                )
                pin_diagnostics.extend(problems_here)
                state = _pin_state(problems_here)
                for member in pins._members(dataset_root, pin_entry):
                    try:
                        present_total += (dataset_root / member).stat().st_size
                    except OSError:
                        pass
            pin_rows.append({"name": name, "dataset": ident, "state": state})
        diagnostics.extend(pin_diagnostics)

        failed = any(
            diagnostic.is_error for diagnostic in [*findings, *pin_diagnostics]
        )
        if dataset_root is None:
            next_command = f"julian data fetch {ident}"
        elif failed:
            next_command = (
                f"julian pin verify {pin_rows[0]['name']}"
                if pin_rows
                else f"julian data fetch {ident}"
            )
        else:
            next_command = ""
        rows.append(
            {
                "id": ident,
                "repo": repo,
                "revision": revision,
                "role": role,
                "visibility": visibility,
                "root": "" if dataset_root is None else dataset_root.as_posix(),
                "kind": kind,
                "bytes": {"present": present_total, "recorded": recorded_total},
                "pins": pin_rows,
                "next": next_command,
            }
        )
    return rows, diagnostics


@data.command(name="status")
@click.option(
    "--dataset",
    "dataset_id",
    default=None,
    help="Report one declared dataset instead of every dataset.",
)
@click.option(
    "--data-root",
    "data_root",
    default=None,
    help="Explicit dataset root for this call; it never falls through to another root.",
)
@click.option("--json", "as_json", is_flag=True, default=False, help="Machine-readable output.")
def data_status(dataset_id: str | None, data_root: str | None, as_json: bool) -> None:
    """Print where every dataset resolves on this machine; offline and read-only.

    An absent dataset is a warning and exits 0, naming the ``data fetch``
    command; a member missing from a present dataset, or a digest mismatch, is
    an error and exits 2 (S17).
    """
    import json

    root = _claims_root("data status")
    rows, diagnostics = _dataset_report(root, dataset_id, data_root)
    if rows is None:
        _print_diagnostics(diagnostics)
        raise SystemExit(2)
    if as_json:
        payload = _diagnostics_payload(diagnostics, datasets=rows)
        click.echo(json.dumps(payload, sort_keys=True))
        raise SystemExit(0 if payload["ok"] else 2)
    for row in rows:
        header = (
            f"{row['id']}  {row['repo'] or 'unrecorded identity'}  "
            f"revision {row['revision'] or 'unrecorded'}  role {row['role'] or 'unrecorded'}"
        )
        if row["visibility"]:
            header += f"  {row['visibility']}"
        click.echo(header)
        click.echo(
            "  root: absent"
            if not row["root"]
            else f"  root: {row['root']} ({row['kind']})"
        )
        click.echo(
            f"  bytes: {row['bytes']['present']} present of"
            f" {row['bytes']['recorded']} recorded"
        )
        for pin_row in row["pins"]:
            click.echo(f"  pin {pin_row['name']}: {pin_row['state']}")
        if row["next"]:
            click.echo(f"  next: {row['next']}")
    failed = _print_diagnostics(diagnostics)
    if failed:
        raise SystemExit(2)


@data.command(name="adopt")
@click.argument("dataset_id", required=False)
@click.argument("path", required=False)
@click.option(
    "--forget",
    "forget_id",
    default=None,
    metavar="ID",
    help="Remove the machine-local mapping for this dataset id.",
)
def data_adopt(dataset_id: str | None, path: str | None, forget_id: str | None) -> None:
    """Record an existing checkout so a dataset resolves without a fetch.

    It moves no bytes, writes nothing in the study manifest, and needs no
    downloader and no token: adoption is resolution, not materialisation (S17).
    """
    from pathlib import Path

    from julian import pins
    from julian.model import Diagnostic

    root = _claims_root("data adopt")

    def refuse(code: str, subject: str, hint: str) -> None:
        _print_diagnostics([Diagnostic(code, "error", subject=subject, hint=hint)])
        raise SystemExit(2)

    if forget_id:
        if dataset_id or path:
            refuse(
                "DS.ADOPT",
                forget_id,
                "`julian data adopt --forget <id>` takes no path",
            )
        diagnostics = pins.forget(root, forget_id)
        if _print_diagnostics(diagnostics):
            raise SystemExit(2)
        click.echo(f"{forget_id}: adoption forgotten")
        return

    if not dataset_id or not path:
        refuse(
            "DS.ADOPT",
            "data adopt",
            "usage: julian data adopt <id> <path> | --forget <id>",
        )
    diagnostics = pins.adopt(root, dataset_id or "", path or "")
    if _print_diagnostics(diagnostics):
        raise SystemExit(2)
    click.echo(f"{dataset_id} adopted at {(Path(path or '').expanduser().resolve())}")


@data.command(name="fetch")
@click.argument("dataset_ids", nargs=-1, metavar="[<id>...]")
@click.option(
    "--all",
    "every",
    is_flag=True,
    default=False,
    help="Fetch every declared dataset instead of naming ids.",
)
@click.option(
    "--dry-run",
    "dry_run",
    is_flag=True,
    default=False,
    help="Preflight only: members, bytes, free disk and destination; no network, no write.",
)
@click.option(
    "--yes",
    "yes",
    is_flag=True,
    default=False,
    help="Consent to the pull without prompting; records a standing grant.",
)
@click.option(
    "--into",
    "into",
    default=None,
    metavar="DIR",
    help="Destination root for this call (default: <data home>/datasets/<owner>/<name>).",
)
def data_fetch(dataset_ids, every: bool, dry_run: bool, yes: bool, into: str | None) -> None:
    """Pull a dataset's pinned members into the data root; the one byte-moving verb.

    Offline preflight first (members, bytes, free disk, destination), then
    consent — a standing grant, ``--yes``, or an interactive ``[y/N]`` — then
    one downloader call into a staging directory, a digest check there, and a
    rename into ``<root>/<commit>/<pin path>``. Nothing in the study repository
    changes: no manifest key, no note, no git state (S19).
    """
    from julian import data as materialise

    root = _claims_root("data fetch")
    diagnostics = materialise.fetch(
        root,
        list(dataset_ids),
        every=every,
        dry_run=dry_run,
        yes=yes,
        into=into,
    )
    if _print_diagnostics(diagnostics):
        raise SystemExit(2)


def _rendered_scaffold(resolved, dataset_id: str) -> bool:
    """Whether ``resolved`` already holds a scaffold julian rendered for this dataset.

    A refresh must not mistake an operator's own ``README.md`` for a scaffold,
    so it recognises only julian's marks: the card's generated-file comment, or
    a ``data/<pin>/MANIFEST.json`` whose ``source_of_truth`` header is the one
    this renderer writes. A file merely being present is not evidence, and the
    mark has to name this dataset — a scaffold rendered for another dataset is
    not one a refresh may re-render.
    """
    import json

    from julian import templates

    card = resolved / "README.md"
    try:
        if card.is_file():
            card_text = card.read_text(encoding="utf-8")
            if (
                templates.DATASET_CARD_MARKER in card_text
                and f"dataset `{dataset_id}`" in card_text
            ):
                return True
    except OSError:  # unreadable is not recognised: a refresh writes nothing blind
        pass
    for manifest_path in sorted(resolved.glob("data/*/MANIFEST.json")):
        try:
            payload = json.loads(manifest_path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        if not isinstance(payload, dict):
            continue
        if (
            payload.get("source_of_truth") == templates.DATASET_SOURCE_OF_TRUTH
            and payload.get("dataset") == dataset_id
        ):
            return True
    return False


@data.command(name="init")
@click.option(
    "--dataset",
    "dataset_id",
    required=True,
    help="Declared dataset id to scaffold from this study's pins.",
)
@click.option(
    "--dir",
    "target",
    required=True,
    metavar="DIR",
    help="Existing directory to render into; it must hold none of the target files.",
)
@click.option(
    "--dry-run",
    "dry_run",
    is_flag=True,
    default=False,
    help="Print the files that would be written; write nothing and run no git.",
)
@click.option(
    "--refresh",
    "refresh",
    is_flag=True,
    default=False,
    help="Re-render only julian's files in an existing scaffold, at the revision the study records now.",
)
def data_init(dataset_id: str, target: str, dry_run: bool, refresh: bool) -> None:
    """Render a dataset repository skeleton from the study's pins; text only (S20).

    Writes the dataset card, `.gitattributes`, one `data/<pin>/` directory per
    pin with a `MANIFEST.json` pre-filled from the study's record, and
    `COLUMNS.md`. It refuses the whole run when any target file exists, when
    `--dir` is inside the study tree, when the dataset is not declared, and when
    `--dir` does not exist. It creates no remote, runs no git and makes no
    network call: `git lfs install` is printed as a next step.

    `--refresh` re-renders only what julian generated in an existing scaffold —
    `README.md`, `.gitattributes` and each `data/<pin>/MANIFEST.json` — at the
    revision the study records now, so a card and its manifests follow a
    re-pointed dataset revision. `COLUMNS.md` and every member file are never
    written, and a pin the study records with no directory under `data/` is a
    refusal rather than a half-scaffold.
    """
    from pathlib import Path

    from julian import manifest, templates

    dataset_id = dataset_id.strip()
    root = _claims_root("data init")

    def refuse(hint: str) -> None:
        """One ``data init`` refusal: stderr, exit 2, never a traceback."""
        click.echo(f"data init: {hint}", err=True)
        raise SystemExit(2)

    document, problems = manifest.load(root / "RESEARCH.toml")
    if document is None:
        for problem in problems:
            click.echo(f"data init: {problem.code}: {problem.hint}", err=True)
        raise SystemExit(2)

    try:
        files = templates.dataset_init_files(document, dataset_id)
    except templates.ScaffoldError as exc:
        refuse(str(exc))

    destination = Path(target).expanduser()
    if not destination.is_dir():
        refuse(
            f"--dir {destination} is not an existing directory; julian creates no "
            "directory above the one given"
        )
    resolved = destination.resolve()
    study = Path(root).resolve()
    if resolved == study or study in resolved.parents:
        refuse(
            f"--dir {resolved} is inside the study tree {study}: a dataset "
            "repository is a separate repository, and the study tree is untouched"
        )

    if refresh:
        if not _rendered_scaffold(resolved, dataset_id):
            refuse(
                f"--dir {resolved} is not an existing julian scaffold for dataset"
                f" {dataset_id!r}: no rendered README.md and no"
                " data/<pin>/MANIFEST.json from a previous `julian data init` of"
                " this dataset is there; render into an empty directory first"
            )
        try:
            writes = templates.refresh_files(files)
        except templates.ScaffoldError as exc:
            refuse(str(exc))
        missing = sorted(
            {
                relative.rsplit("/", 1)[0]
                for relative in writes
                if "/" in relative
                and not (resolved / relative.rsplit("/", 1)[0]).is_dir()
            }
        )
        if missing:
            refuse(
                "refusing the refresh: the study records pins with no directory in"
                f" {resolved}: {', '.join(missing)}; a refresh creates no pin"
                " directory (a half-scaffold would mirror a pin it cannot fill)"
            )
        if dry_run:
            for relative in sorted(writes):
                click.echo(relative)
            click.echo(
                f"dry-run: nothing written; a refresh would rewrite {len(writes)} files"
            )
            return
        try:
            for relative in sorted(writes):
                with (resolved / relative).open(
                    "w", encoding="utf-8", newline="\n"
                ) as handle:
                    handle.write(writes[relative])
        except OSError as exc:
            refuse(
                f"writing {exc.filename or 'the refresh'} failed: {exc}; files "
                "written before the failure were kept"
            )
        entry = templates.dataset_entries(document).get(dataset_id) or {}
        revision = str(entry.get("revision") or "").strip()
        where = f"at revision {revision}" if revision else "with no revision recorded"
        click.echo(
            f"data init --refresh: rewrote {len(writes)} files for dataset"
            f" {dataset_id!r} into {resolved}, {where}"
        )
        click.echo("next: git lfs install")
        return

    occupied = sorted(relative for relative in files if (resolved / relative).exists())
    if occupied:
        verb = "exists" if len(occupied) == 1 else "exist"
        refuse(
            f"refusing the whole run: {', '.join(occupied)} already {verb} in "
            f"{resolved}; nothing was written"
        )

    if dry_run:
        for relative in sorted(files):
            click.echo(relative)
        click.echo("dry-run: nothing written; next: git lfs install")
        return

    try:
        for relative in sorted(files):
            path = resolved / relative
            path.parent.mkdir(parents=True, exist_ok=True)
            with path.open("w", encoding="utf-8", newline="\n") as handle:
                handle.write(files[relative])
    except OSError as exc:
        refuse(
            f"writing {exc.filename or 'the scaffold'} failed: {exc}; files "
            "written before the failure were kept"
        )

    click.echo(
        f"data init: wrote {len(files)} files for dataset {dataset_id!r} into {resolved}"
    )
    click.echo("next: git lfs install")


#: The run classes a manifest may declare (PRD §6.3). Mirrors ``julian.model``;
#: kept literal here so importing the CLI stays cheap.
RUN_CLASSES = ("exploratory", "confirmatory", "verification")

#: The ``[[run]]`` mirror fields ``run record`` copies, in the PRD §8 order.
RUN_MIRROR_KEYS = (
    "id",
    "class",
    "claim",
    "code_rev",
    "tree",
    "slice_sha256",
    "pins",
    "tier",
    "ablations",
    "outputs_sha256",
    "outputs",
    "state",
    "verifies",
    "supersedes",
    "why",
)

#: Run states a verification run may bind to: a *completed* confirmatory run.
RUN_COMPLETE_STATES = ("recorded", "verified")

#: The transitions ``gate`` prints a verdict for (PRD §9). Mirrors
#: ``julian.validate.TRANSITIONS``; literal so no engine import happens at load.
GATE_TRANSITIONS = ("freeze", "verify", "release", "retire")


def _diagnostic_line(diagnostic) -> str:
    """``CODE subject: hint`` — the one line shape ``check``/``doctor`` print."""
    if diagnostic.subject:
        return f"{diagnostic.code} {diagnostic.subject}: {diagnostic.hint}"
    return f"{diagnostic.code}: {diagnostic.hint}"


def _print_diagnostics(diagnostics) -> bool:
    """Print every diagnostic; return whether any of them is an error.

    Errors go to stderr, warnings and notes to stdout, so a caller can pipe
    either stream. Nothing is printed for a clean pass.
    """
    failed = False
    for diagnostic in diagnostics:
        if diagnostic.is_error:
            failed = True
            click.echo(_diagnostic_line(diagnostic), err=True)
        else:
            click.echo(_diagnostic_line(diagnostic))
    return failed


def _moment(value):
    """Return an ISO-8601 timestamp as an aware UTC datetime, or ``None``."""
    import datetime as _dt

    text = str(value or "").strip()
    if not text:
        return None
    try:
        moment = _dt.datetime.fromisoformat(text)
    except ValueError:
        return None
    if moment.tzinfo is None:
        return moment.replace(tzinfo=_dt.timezone.utc)
    return moment.astimezone(_dt.timezone.utc)


def _indexed_run_ids(document) -> list[str]:
    """The run ids already mirrored in ``[[run]]``, in file order."""
    entries = document.get("run")
    if not hasattr(entries, "__iter__"):
        return []
    return [str(entry.get("id") or "").strip() for entry in entries]


def _mirror_entry(document, run_id: str) -> dict:
    """The ``[[run]]`` mirror for one run manifest, copying only what it declares."""
    entry: dict = {"id": run_id}
    for key in RUN_MIRROR_KEYS:
        if key == "id":
            continue
        if key in document:
            entry[key] = document[key]
    return entry


def _run_manifest_target(root, run_dir: str | None):
    """Resolve ``RUN_DIR`` to a ``manifest.toml`` path; ``None`` when not given."""
    from pathlib import Path

    from julian import runs

    if not run_dir:
        return None
    candidate = Path(run_dir)
    if not candidate.is_absolute():
        candidate = Path(root) / candidate
    if candidate.is_dir():
        return candidate / runs.RUN_MANIFEST
    # A bare run id is accepted as well as a path: the verb reads
    # `julian run record R_CONF_1` far more often than a directory.
    if not candidate.exists():
        by_id = Path(root) / "runs" / run_dir / runs.RUN_MANIFEST
        if by_id.is_file():
            return by_id
    return candidate


def _newest_unindexed(root, indexed: set[str]):
    """The newest ``(run id, manifest path)`` whose id is not yet indexed."""
    from julian import manifest, runs

    best = None
    for directory in runs.discover(root):
        if directory in indexed:
            continue
        path = runs.run_manifest_path(root, directory)
        document, problems = manifest.read_run_manifest(path)
        if problems:
            continue
        run_id = str(document.get("id") or directory).strip()
        if not run_id or run_id in indexed:
            continue
        moment = _moment(document.get("recorded"))
        try:
            fallback = path.stat().st_mtime
        except OSError:
            continue
        key = moment.timestamp() if moment is not None else fallback
        if best is None or key > best[0]:
            best = (key, run_id, path)
    return None if best is None else (best[1], best[2])


@main.group(invoke_without_command=True)
@click.pass_context
def run(ctx: click.Context) -> None:
    """Index a run from its manifest, attach a verification run, or hash the record's fields."""
    if ctx.invoked_subcommand is None:
        click.echo("run: a subcommand is required: record, verify, hash", err=True)
        raise SystemExit(2)


@run.command()
@click.argument("run_dir", required=False, default=None, metavar="[RUN_DIR]")
def record(run_dir: str | None) -> None:
    """Index a run from its manifest into the manifest's [[run]] mirror.

    Recorded once, from runs/<id>/manifest.toml (default: the newest run
    directory no [[run]] entry names). Idempotent when the mirror already holds
    the same record; a changed record for an indexed id is refused
    (RUN.IMMUTABLE) because a run record is append-only (PRD 6.3, 8).
    """
    from julian import manifest, runs
    from julian.model import Diagnostic

    root = _claims_root("run record")
    document, problems = manifest.load(root / "RESEARCH.toml")
    if document is None:
        _print_diagnostics(problems)
        raise SystemExit(2)

    indexed = set(_indexed_run_ids(document))
    target = _run_manifest_target(root, run_dir)
    if target is None:
        found = _newest_unindexed(root, indexed)
        if found is None:
            _print_diagnostics(
                [
                    Diagnostic(
                        "RUN.UNKNOWN",
                        "error",
                        subject="runs/",
                        hint=(
                            "no unindexed run directory: every runs/<id>/manifest.toml"
                            " is already indexed in RESEARCH.toml"
                        ),
                    )
                ]
            )
            raise SystemExit(2)
        run_id, target = found
        run_document, run_problems = manifest.read_run_manifest(target)
    else:
        if not target.is_file():
            _print_diagnostics(
                [
                    Diagnostic(
                        "RUN.UNKNOWN",
                        "error",
                        subject=str(run_dir),
                        hint=f"no run manifest at {target}; a run is indexed from its manifest",
                    )
                ]
            )
            raise SystemExit(2)
        run_document, run_problems = manifest.read_run_manifest(target)
        if run_problems:
            _print_diagnostics(run_problems)
            raise SystemExit(2)
        run_id = str(
            run_document.get("id") or target.parent.name or ""
        ).strip()

    expected_dir = root / runs.RUNS_DIR / run_id
    if target.parent.resolve() != expected_dir.resolve():
        _print_diagnostics(
            [
                Diagnostic(
                    "RUN.LAYOUT",
                    "error",
                    subject=run_id,
                    hint=(
                        f"the run manifest is at {target} but its id is {run_id!r};"
                        f" a run lives at runs/{run_id}/manifest.toml, so the"
                        " directory name is the run id"
                    ),
                )
            ]
        )
        raise SystemExit(2)

    run_class = str(run_document.get("class") or "").strip()
    if run_class not in RUN_CLASSES:
        _print_diagnostics(
            [
                Diagnostic(
                    "RUN.BAD_CLASS",
                    "error",
                    subject=run_id,
                    hint=(
                        f"class is {run_class or 'unset'!r}; a run class is"
                        " exploratory, confirmatory or verification (PRD §6.3)"
                    ),
                )
            ]
        )
        raise SystemExit(2)

    # A run consumes pins; a pin whose dataset is not on this machine means the
    # run cannot be indexed as evidence here. ``run`` is an error verb for an
    # absent dataset (S17), unlike ``check`` which merely warns.
    from julian import pins as pin_module

    consumed = run_document.get("pins") or []
    if isinstance(consumed, str):
        consumed = [consumed]
    absent = pin_module.local_absence(
        root, document, [str(name) for name in consumed]
    )
    if absent:
        _print_diagnostics(absent)
        raise SystemExit(2)

    entry = _mirror_entry(run_document, run_id)
    entries = document.get("run")
    existing = None
    if hasattr(entries, "__iter__"):
        for candidate in entries:
            if str(candidate.get("id") or "").strip() == run_id:
                existing = candidate
                break

    if existing is not None:
        same = manifest.digest_ready({key: existing.get(key) for key in entry}) == (
            manifest.digest_ready(entry)
        )
        if same:
            click.echo(f"{run_id} already indexed in RESEARCH.toml")
            return
        _print_diagnostics(
            [
                Diagnostic(
                    "RUN.IMMUTABLE",
                    "error",
                    subject=run_id,
                    hint=(
                        f"RESEARCH.toml already indexes {run_id} with a different"
                        f" record; a run record is append-only, so runs/{run_id}/"
                        "manifest.toml is the record and the mirror cannot be rewritten"
                        " (PRD §8)"
                    ),
                )
            ]
        )
        raise SystemExit(2)

    manifest.array_of_tables(document, "run").append(entry)
    manifest.dump(document, root / "RESEARCH.toml")
    click.echo(f"{run_id} indexed in RESEARCH.toml")


#: The fields a run's read slice records (PRD §6.6); ``run hash --slice`` names them.
SLICE_KEYS = ("window", "universe", "filters", "seed", "exclusions")


def _slice_sha256(root, slice_path: str) -> str:
    """The ``slice_sha256`` of a JSON read-slice file, or fail closed (RUN.SLICE)."""
    import json
    from pathlib import Path

    from julian import hashing
    from julian.model import Diagnostic

    target = Path(slice_path)
    if not target.is_absolute():
        target = root / target
    problems: list[Diagnostic] = []
    mapping = None
    parsed = False
    try:
        text = target.read_text(encoding="utf-8")
    except OSError as exc:
        problems.append(
            Diagnostic(
                "RUN.SLICE",
                "error",
                subject=slice_path,
                hint=f"slice file is not readable: {exc}",
            )
        )
    else:
        try:
            mapping = json.loads(text)
            parsed = True
        except ValueError as exc:
            problems.append(
                Diagnostic(
                    "RUN.SLICE",
                    "error",
                    subject=slice_path,
                    hint=f"slice file is not valid JSON: {exc}",
                )
            )
    if parsed and not isinstance(mapping, dict):
        problems.append(
            Diagnostic(
                "RUN.SLICE",
                "error",
                subject=slice_path,
                hint=(
                    "a read slice is a JSON object of "
                    + ", ".join(SLICE_KEYS)
                ),
            )
        )
    if isinstance(mapping, dict):
        unknown = sorted(key for key in mapping if key not in SLICE_KEYS)
        if unknown:
            problems.append(
                Diagnostic(
                    "RUN.SLICE",
                    "error",
                    subject=slice_path,
                    hint=(
                        f"unknown slice keys {', '.join(unknown)}; a read slice is "
                        + ", ".join(SLICE_KEYS)
                    ),
                )
            )
        elif hashing.canonical_json(mapping) == "{}":
            problems.append(
                Diagnostic(
                    "RUN.SLICE",
                    "error",
                    subject=slice_path,
                    hint="the slice names no value for " + ", ".join(SLICE_KEYS),
                )
            )
    if problems or not isinstance(mapping, dict):
        _print_diagnostics(problems)
        raise SystemExit(2)
    return hashing.slice_digest(**mapping)


@run.command(name="hash")
@click.option(
    "--slice",
    "slice_path",
    default=None,
    metavar="FILE",
    help="JSON file holding the read slice: window, universe, filters, seed, exclusions.",
)
@click.option(
    "--outputs",
    "outputs_path",
    default=None,
    metavar="PATH",
    help="Outputs file or directory to digest, relative to the repository root.",
)
def run_hash(slice_path: str | None, outputs_path: str | None) -> None:
    """Print the provenance fields a run record carries, from local facts.

    ``code_rev`` and ``tree`` come from git at the repository root,
    ``slice_sha256`` from the ``--slice`` JSON file through
    ``hashing.slice_digest`` and ``outputs_sha256`` from ``--outputs``. Prints
    one ``key = "value"`` line per field it can compute and writes nothing.
    """
    from pathlib import Path

    from julian import gitops, hashing

    root = _claims_root("run hash")
    try:
        clean = gitops.is_clean(root)
    except gitops.GitError:
        code_rev, tree = "unknown", "unknown"
    else:
        code_rev = gitops.head_rev(root) or "unknown"
        tree = "clean" if clean else "dirty"
    slice_line = (
        f'slice_sha256 = "{_slice_sha256(root, slice_path)}"'
        if slice_path is not None
        else None
    )
    outputs_line = None
    if outputs_path is not None:
        target = Path(outputs_path)
        if not target.is_absolute():
            target = root / target
        digest, problems = hashing.outputs_digest(target)
        if problems:
            _print_diagnostics(problems)
            raise SystemExit(2)
        outputs_line = f'outputs_sha256 = "{digest}"'
    click.echo(f'code_rev = "{code_rev}"')
    click.echo(f'tree = "{tree}"')
    for line in (slice_line, outputs_line):
        if line is not None:
            click.echo(line)


@run.command(name="verify")
@click.argument("run_id")
@click.option(
    "--verifies",
    "source",
    required=True,
    help="Run id of the completed confirmatory run this verification re-runs.",
)
def run_verify(run_id: str, source: str) -> None:
    """Attach a verification run to exactly one completed confirmatory run.

    Refuses a run that is not a verification run (RUN.BAD_CLASS), a source that
    is not a completed confirmatory run, a self-reference and a second link
    (RUN.VERIFIES). Re-linking the same source is a no-op.
    """
    from julian import manifest, runs
    from julian.model import Diagnostic

    root = _claims_root("run verify")
    target = runs.run_manifest_path(root, run_id)
    if not target.is_file():
        _print_diagnostics(
            [
                Diagnostic(
                    "RUN.UNKNOWN",
                    "error",
                    subject=run_id,
                    hint=f"no run manifest at {target}",
                )
            ]
        )
        raise SystemExit(2)
    document, problems = manifest.read_run_manifest(target)
    if problems:
        _print_diagnostics(problems)
        raise SystemExit(2)

    failed: list = []
    run_class = str(document.get("class") or "").strip()
    if run_class != "verification":
        failed.append(
            Diagnostic(
                "RUN.BAD_CLASS",
                "error",
                subject=run_id,
                hint=(
                    f"class is {run_class or 'unset'!r}; only a verification run"
                    " binds to a source run (PRD §6.3)"
                ),
            )
        )
        _print_diagnostics(failed)
        raise SystemExit(2)

    wanted = str(source or "").strip()
    if wanted == run_id:
        failed.append(
            Diagnostic(
                "RUN.VERIFIES",
                "error",
                subject=run_id,
                hint="a verification run cannot verify itself; it binds to a confirmatory run",
            )
        )
    elif not wanted:
        failed.append(
            Diagnostic(
                "RUN.VERIFIES",
                "error",
                subject=run_id,
                hint="no source run named; a verification run binds to exactly one confirmatory run",
            )
        )

    existing = str(document.get("verifies") or "").strip()
    if failed:
        _print_diagnostics(failed)
        raise SystemExit(2)

    source_path = runs.run_manifest_path(root, wanted)
    if not source_path.is_file():
        _print_diagnostics(
            [
                Diagnostic(
                    "RUN.VERIFIES",
                    "error",
                    subject=run_id,
                    hint=f"verifies {wanted!r}, which is not a run in this repository",
                )
            ]
        )
        raise SystemExit(2)
    source_document, source_problems = manifest.read_run_manifest(source_path)
    if source_problems:
        _print_diagnostics(source_problems)
        raise SystemExit(2)

    source_class = str(source_document.get("class") or "").strip()
    source_state = str(source_document.get("state") or "").strip()
    if source_class != "confirmatory":
        failed.append(
            Diagnostic(
                "RUN.VERIFIES",
                "error",
                subject=run_id,
                hint=(
                    f"{wanted} is class {source_class or 'unset'!r}; a verification"
                    " run binds to a confirmatory one (PRD §6.3)"
                ),
            )
        )
    elif source_state not in RUN_COMPLETE_STATES:
        failed.append(
            Diagnostic(
                "RUN.VERIFIES",
                "error",
                subject=run_id,
                hint=(
                    f"{wanted} is {source_state or 'stateless'}; only a recorded or"
                    " verified confirmatory run can be re-run"
                ),
            )
        )
    if existing and existing != wanted:
        failed.append(
            Diagnostic(
                "RUN.VERIFIES",
                "error",
                subject=run_id,
                hint=(
                    f"runs/{run_id} already verifies {existing}; a verification run"
                    " binds to exactly one source run"
                ),
            )
        )
    if failed:
        _print_diagnostics(failed)
        raise SystemExit(2)

    if existing == wanted:
        click.echo(f"{run_id} already verifies {wanted}")
        return

    # A run manifest is the immutable record (PRD §6.2, §8): this verb must not
    # rewrite it, or a Release that recorded its digest would report drift the
    # moment somebody linked a re-run. The LINK lives in the index, and the
    # lifecycle step it performs is on the SOURCE run: a clean verification run
    # moves a confirmatory run from recorded to verified (PRD §6.3).
    research, problems = manifest.load(root / "RESEARCH.toml")
    if research is None:
        _print_diagnostics(problems)
        raise SystemExit(2)

    entries = research.get("run")
    linked = False
    promoted = ""
    indexed_link = ""
    if hasattr(entries, "__iter__"):
        for entry in entries:
            if str(entry.get("id") or "").strip() == run_id:
                indexed_link = str(entry.get("verifies") or "").strip()
    # The index can already carry the link (a previous call, or a hand edit); it
    # is as authoritative as the record for "this verification run is spoken for".
    if indexed_link and indexed_link != wanted:
        _print_diagnostics(
            [
                Diagnostic(
                    "RUN.VERIFIES",
                    "error",
                    subject=run_id,
                    hint=(
                        f"runs/{run_id} already verifies {indexed_link}; a "
                        "verification run binds to exactly one source run"
                    ),
                )
            ]
        )
        raise SystemExit(2)
    if hasattr(entries, "__iter__"):
        for entry in entries:
            entry_id = str(entry.get("id") or "").strip()
            if entry_id == run_id:
                entry["verifies"] = wanted
                linked = True
            elif entry_id == wanted:
                if str(entry.get("state") or "").strip() == "recorded":
                    entry["state"] = "verified"
                    promoted = wanted
    if not linked:
        _print_diagnostics(
            [
                Diagnostic(
                    "RUN.UNKNOWN",
                    "error",
                    subject=run_id,
                    hint=(
                        f"runs/{run_id} exists but has no [[run]] entry in "
                        "RESEARCH.toml; run `julian run record` first"
                    ),
                )
            ]
        )
        raise SystemExit(2)
    manifest.dump(research, root / "RESEARCH.toml")

    click.echo(f"{run_id} verifies {wanted}")
    if promoted:
        click.echo(f"{promoted} is now verified")


def _diagnostics_payload(diagnostics, **extra) -> dict:
    """The ``--json`` shape: counts, the boolean verdict and every diagnostic."""
    errors = sum(1 for diagnostic in diagnostics if diagnostic.is_error)
    payload = {
        "ok": errors == 0,
        "errors": errors,
        "warnings": len(diagnostics) - errors,
        "diagnostics": [
            {
                "code": diagnostic.code,
                "severity": diagnostic.severity,
                "subject": diagnostic.subject,
                "hint": diagnostic.hint,
            }
            for diagnostic in diagnostics
        ],
    }
    payload.update(extra)
    return payload


@main.command()
@click.option("--json", "as_json", is_flag=True, default=False, help="Machine-readable output.")
def check(as_json: bool) -> None:
    """Fail closed: the manifest, its pins and its runs are internally consistent.

    Exit 0 clean or warnings only, 2 on any error. Reports how many pins were
    not re-hashed because their dataset is absent, so a green run over zero
    bytes is visible (S17).
    """
    import json

    from julian import validate

    root = _claims_root("check")
    diagnostics, facts = validate.check_report(root)
    not_rehashed = list(facts.not_rehashed) if facts is not None else []
    if as_json:
        payload = _diagnostics_payload(
            diagnostics,
            not_rehashed={"count": len(not_rehashed), "pins": not_rehashed},
        )
        click.echo(json.dumps(payload, sort_keys=True))
        raise SystemExit(0 if payload["ok"] else 2)
    failed = _print_diagnostics(diagnostics)
    if not_rehashed:
        click.echo(
            f"check: {len(not_rehashed)} pin(s) not re-hashed because their dataset is"
            f" absent: {', '.join(not_rehashed)}"
        )
    if failed:
        raise SystemExit(2)


def _doctor_facts(root, facts) -> tuple[dict, list[str]]:
    """The repository facts ``doctor`` adds to the rule diagnostics.

    Run count and the age of the oldest recorded run, pin count and how many
    are unverified, the README stage the manifest's thesis implies plus its
    stage-check codes, and handover freshness (PRD §9, §7, §6.3).
    """
    import datetime as _dt

    from julian import readme

    now = _dt.datetime.now(_dt.timezone.utc)
    oldest_id = ""
    oldest_age: _dt.timedelta | None = None
    for run_id in sorted(facts.runs):
        moment = _moment(facts.runs[run_id].get("recorded"))
        if moment is None:
            continue
        age = now - moment
        if oldest_age is None or age > oldest_age:
            oldest_age = age
            oldest_id = run_id

    pins = facts.entries("data")
    unverified: list[str] = []
    for entry in pins:
        name = str(entry.get("name") or "").strip()
        if not name:
            continue
        if entry.get("verified") and facts.pin_checks.get(name) == "match":
            continue
        unverified.append(name)

    thesis = str(facts.manifest.get("thesis") or "").strip()
    stage = readme.STAGE_BY_THESIS.get(thesis, "")
    stage_diagnostics = readme.stage_check(
        facts.readme,
        thesis,
        facts.entries("claim"),
        facts.entries("verdict"),
        facts.entries("finding"),
    )
    handover = readme.handover_freshness(root, facts.manifest, facts.readme)

    age_hours = (
        None if oldest_age is None else round(oldest_age.total_seconds() / 3600, 1)
    )
    payload = {
        "runs": {"count": len(facts.runs), "oldest": oldest_id, "oldest_age_hours": age_hours},
        "pins": {
            "count": len(pins),
            "unverified": len(unverified),
            "unverified_names": unverified,
        },
        "readme": {
            "thesis": thesis,
            "stage": stage,
            "check": [diagnostic.code for diagnostic in stage_diagnostics],
        },
        "handover": {
            "fresh": not handover,
            "codes": [diagnostic.code for diagnostic in handover],
        },
    }

    lines = [
        (
            f"runs: {len(facts.runs)} recorded; oldest {oldest_id}, {age_hours:.1f} h old"
            if oldest_id
            else f"runs: {len(facts.runs)} recorded"
        ),
        (
            f"pins: {len(pins)} recorded; {len(unverified)} unverified"
            + (f" ({', '.join(unverified)})" if unverified else "")
        ),
        (
            f"readme: stage {stage} (thesis {thesis!r}); stage check: "
            + (
                ", ".join(sorted({d.code for d in stage_diagnostics}))
                if stage_diagnostics
                else "clean"
            )
        ),
        (
            "handover: fresh"
            if not handover
            else "handover: stale ("
            + ", ".join(sorted({d.code for d in handover}))
            + ")"
        ),
    ]
    return payload, lines


@main.command()
@click.option("--json", "as_json", is_flag=True, default=False, help="Machine-readable output.")
def doctor(as_json: bool) -> None:
    """Report what check cannot: unmanaged files, template drift, single-copy evidence.

    Prints the repository facts (runs, pins, README stage, handover) alongside
    the doctor rules. Warnings never fail: exit 2 only when doctor reports an
    error.
    """
    import json

    from julian import validate

    root = _claims_root("doctor")
    facts, problems = validate.load_facts(root)
    if facts is None:
        _print_diagnostics(problems)
        raise SystemExit(2)
    diagnostics = list(problems)
    diagnostics.extend(validate.doctor(facts))
    facts_payload, facts_lines = _doctor_facts(root, facts)
    if as_json:
        payload = _diagnostics_payload(diagnostics, facts=facts_payload)
        click.echo(json.dumps(payload, sort_keys=True))
        raise SystemExit(0 if payload["ok"] else 2)
    for line in facts_lines:
        click.echo(line)
    failed = _print_diagnostics(diagnostics)
    if failed:
        raise SystemExit(2)


@main.command(name="readme")
@click.option(
    "--stage",
    "stage_name",
    type=click.Choice(["exploring", "active", "pivoted", "concluded", "retired"]),
    default=None,
    help="Stage to render (default: the manifest's thesis state).",
)
@click.option(
    "--write",
    "write",
    is_flag=True,
    default=False,
    help="Replace README.md with the skeleton; without it the skeleton goes to stdout.",
)
def readme_stage(stage_name: str | None, write: bool) -> None:
    """Render the README section skeleton for a thesis stage (PRD §7).

    Prints the headings and order the stage requires — the set `julian check`
    demands — with a placeholder line per section. `--stage` defaults to the
    manifest's thesis state; `pivoted` renders the active section set. `--write`
    replaces README.md with the skeleton and keeps its existing front-matter
    block; without it nothing is written. Exit 0, or 2 on a refusal.
    """
    from julian import manifest, readme as readme_rules, templates

    root = _claims_root("readme")
    document, problems = manifest.load(root / "RESEARCH.toml")
    if document is None:
        for diagnostic in problems:
            click.echo(f"readme: {diagnostic.code}: {diagnostic.hint}", err=True)
        raise SystemExit(2)

    thesis = str(document.get("thesis") or "").strip()
    requested = stage_name or thesis
    stage = readme_rules.STAGE_BY_THESIS.get(requested)
    if stage is None:
        click.echo(
            f"readme: no README stage for {requested!r}; expected one of "
            + ", ".join(readme_rules.STAGE_BY_THESIS),
            err=True,
        )
        raise SystemExit(2)

    readme_path = root / "README.md"
    existing = readme_path.read_text(encoding="utf-8") if readme_path.is_file() else ""
    host_table = document.get("host")
    host = str(host_table.get("mode") or "").strip() if hasattr(host_table, "get") else ""
    text = templates.stage_readme_text(
        stage=stage,
        slug=str(document.get("slug") or "").strip(),
        title=str(document.get("title") or "").strip(),
        host=host,
        res_id=str(document.get("id") or "").strip(),
        created=str(document.get("created") or "").strip() or templates.created_today(),
        existing=existing,
    )
    if not write:
        click.echo(text, nl=False)
        return
    try:
        with readme_path.open("w", encoding="utf-8", newline="\n") as handle:
            handle.write(text)
    except OSError as exc:
        click.echo(f"readme: writing {readme_path} failed: {exc}", err=True)
        raise SystemExit(2)
    click.echo(f"README.md written: stage {stage}")


@main.command()
@click.argument("transition", type=click.Choice(list(GATE_TRANSITIONS)))
@click.argument("object", required=False, default=None)
def gate(transition: str, object: str | None) -> None:
    """Print the verdict for a transition without performing it (read-only).

    TRANSITION is freeze, verify, release or retire; OBJECT names the subject
    you are asking about. The gate reads the repository and prints "pass"
    (exit 0) or every blocking diagnostic (exit 2): it writes nothing, commits
    nothing and tags nothing. The verdict is repo-wide — an object cannot
    narrow it — because the engine's rule set is per transition, not per
    object.
    """
    from julian import validate

    root = _claims_root("gate")
    facts, problems = validate.load_facts(root)
    if facts is None:
        _print_diagnostics(problems)
        raise SystemExit(2)
    blocking = validate.gate(facts, transition)
    if not blocking:
        click.echo("pass" + (f": {transition} {object}" if object else ""))
        return
    _print_diagnostics(blocking)
    raise SystemExit(2)


@main.group(invoke_without_command=True)
@click.pass_context
def release(ctx: click.Context) -> None:
    """Publish a Release: gate on durability, then write the immutable record."""
    if ctx.invoked_subcommand is None:
        click.echo("release: a subcommand is required: publish, supersede", err=True)
        raise SystemExit(2)


@release.command()
@click.argument("release_id", metavar="ID")
@click.option(
    "--durable-output",
    "durable_outputs",
    multiple=True,
    metavar="SHA256",
    help=(
        "Digest of a Finding output already copied to the artifact host; "
        "repeatable. When given at all, every cited output not named here is "
        "reported as local-only."
    ),
)
def publish(release_id: str, durable_outputs: tuple[str, ...]) -> None:
    """Gate on durability, digests, verdicts and README; write the immutable artifact.

    Writes ``releases/<ID>.json`` and records ``[[release]]`` in the manifest —
    locally only. No push, no tag, no remote call (PRD §9). Exit 0 and print the
    artifact path, or exit 2 with every refusal.
    """
    from julian import release as releases

    root = _claims_root("release publish")
    artifact, diagnostics = releases.publish(
        root, release_id, durable_outputs=durable_outputs or None
    )
    if _print_diagnostics(diagnostics):
        raise SystemExit(2)
    click.echo(artifact)


@release.command()
@click.argument("release_id", metavar="ID")
@click.option(
    "--by",
    "by",
    required=True,
    metavar="ID",
    help="Published successor Release that supersedes ID.",
)
def supersede(release_id: str, by: str) -> None:
    """Mark a published Release superseded by a published successor.

    Moves only the manifest's ``[[release]]`` entry: state becomes superseded
    and ``superseded_by`` names the successor; both artifacts stay byte-identical.
    Exit 0, or 2 with every refusal.
    """
    from julian import release as releases

    root = _claims_root("release supersede")
    state, diagnostics = releases.supersede(root, release_id, by=by)
    if _print_diagnostics(diagnostics):
        raise SystemExit(2)
    click.echo(f"release {release_id} {state} by {by}")


@main.group(invoke_without_command=True)
@click.pass_context
def handover(ctx: click.Context) -> None:
    """Record a refreshed Handover: the state document the release gate reads."""
    if ctx.invoked_subcommand is None:
        click.echo("handover: a subcommand is required: touch", err=True)
        raise SystemExit(2)


@handover.command()
@click.option(
    "--against",
    "against",
    default="",
    metavar="ID",
    help="Release the Handover is fresh against (default: the latest Release).",
)
def touch(against: str) -> None:
    """Set [handover] updated = now (UTC) and fresh_against to the latest Release.

    Writes the manifest's freshness record only: notes/HANDOVER.md is yours to
    refresh. Prints the recorded pair and warns when this clock cannot postdate
    the newest run. Exit 0, or 2 on a refusal.
    """
    from julian import handover as handovers

    root = _claims_root("handover touch")
    record, diagnostics = handovers.touch(root, against=against)
    if not record:
        _print_diagnostics(diagnostics)
        raise SystemExit(2)
    click.echo(
        f"handover: updated {record['updated']}, "
        f"fresh_against {record['fresh_against'] or 'none'}"
    )
    _print_diagnostics(diagnostics)


@main.command()
@click.option("--reason", required=True, help="Why the Thesis is retired.")
def retire(reason: str) -> None:
    """Gate on a final Release and durable pins; mark the Thesis retired.

    Refuses without a published Release (RETIRE.NO_RELEASE) or while any pin is
    single-copy (RETIRE.SINGLE_COPY_PIN). Deletes nothing: the artifact, the
    runs and the data all stay where they are.
    """
    from julian import release as releases

    root = _claims_root("retire")
    state, diagnostics = releases.retire(root, reason)
    if _print_diagnostics(diagnostics):
        raise SystemExit(2)
    click.echo(f"thesis {state}")


@main.command()
@click.option("--reason", required=True, help="Why the Thesis is reopened.")
def reopen(reason: str) -> None:
    """Return a concluded or retired Thesis to active, appending history.

    Refuses anything that is not closed (REOPEN.NOT_CLOSED). The transition is
    appended to the Handover: the conclusion it reverses is never rewritten.
    """
    from julian import release as releases

    root = _claims_root("reopen")
    state, diagnostics = releases.reopen(root, reason)
    if _print_diagnostics(diagnostics):
        raise SystemExit(2)
    click.echo(f"thesis {state}")


@main.command()
@click.argument("paths", nargs=-1)
@click.option(
    "--out",
    "out_dir",
    default=None,
    help="Write index.json and INDEX.md into this directory.",
)
@click.option(
    "--json",
    "as_json",
    is_flag=True,
    default=False,
    help="Print machine-readable JSON instead of Markdown.",
)
@click.option(
    "--for",
    "for_name",
    default=None,
    metavar="NAME",
    help="Resolve one repository by id, slug or a recorded alias.",
)
def catalog(
    paths: tuple[str, ...],
    out_dir: str | None,
    as_json: bool,
    for_name: str | None,
) -> None:
    """Rebuild the derived index; report id collisions.

    The index is derived, never authored: deleting it and rebuilding must
    produce the same bytes.
    """
    from pathlib import Path

    from julian import catalog as _catalog
    from julian import templates

    seed_path = templates.catalogue_path()
    roots = [Path(item) for item in paths] if paths else _catalog.seed(seed_path)
    built = _catalog.build(roots, seed_path)
    if for_name is not None:
        row, via_alias = _catalog.resolve(built, for_name)
        if row is None:
            click.echo(
                f"CATALOG.UNKNOWN catalogue: no repository answers to {for_name!r};"
                " check `julian catalog` and the alias you recorded",
                err=True,
            )
            raise SystemExit(2)
        if via_alias:
            click.echo(
                f"{for_name!r} is an old name for {row.id} ({row.slug})", err=True
            )
        built = _catalog.Catalogue(
            rows=(row,),
            diagnostics=tuple(
                diagnostic
                for diagnostic in built.diagnostics
                if diagnostic.subject in (row.id, row.slug)
            ),
        )
    if out_dir is not None:
        _catalog.write(built, out_dir)
    click.echo(
        _catalog.render_json(built) if as_json else _catalog.render_markdown(built),
        nl=False,
    )
    if as_json:
        for diagnostic in built.diagnostics:
            if diagnostic.is_error:
                click.echo(_diagnostic_line(diagnostic), err=True)
        failed = built.has_errors
    else:
        failed = _print_diagnostics(built.diagnostics)
    if failed:
        raise SystemExit(2)


def _scan_david_boundaries(directory) -> list:
    """Find ``.david/`` or ``docs/requirements/`` directories without ``RESEARCH.toml``.

    ``catalog.scan`` checks ``templates.david_boundary`` only on directories that
    hold ``RESEARCH.toml``, while a sibling product repository under a scanned
    parent tree has no ``RESEARCH.toml``. Checking the tree before writing
    ensures ``adopt --scan`` refuses the tree before touching the seed.
    """
    import os
    from pathlib import Path

    from julian import catalog as _catalog
    from julian import templates
    from julian.model import Diagnostic

    base = Path(directory)
    problems: list[Diagnostic] = []
    for current, names, files in os.walk(base):
        here = Path(current)
        depth = len(here.relative_to(base).parts)
        names[:] = sorted(name for name in names if name not in _catalog.SKIP_DIRECTORIES)
        boundary = templates.david_boundary(here)
        if boundary:
            if _catalog.MANIFEST_NAME not in files:
                problems.append(
                    Diagnostic(
                        "CATALOG.DAVID_WORKSPACE",
                        "error",
                        subject=here.name,
                        hint=(
                            f"{here.name} holds {boundary}/, which marks a david product"
                            " workspace; a research repository is governed by julian and"
                            " holds a Thesis instead (PRD §2.3)"
                        ),
                    )
                )
            names[:] = []
            continue
        if _catalog.MANIFEST_NAME in files or depth >= _catalog.MAX_SCAN_DEPTH:
            names[:] = []
    return problems


@main.command()
@click.argument("target", required=False, default=None)
@click.option(
    "--scan",
    "scan_path",
    is_flag=False,
    flag_value="__FLAG__",
    default=None,
    help="Directory to scan for unlisted repositories.",
)
def adopt(target: str | None, scan_path: str | None) -> None:
    """Bring an existing directory into the model without inventing content."""
    from pathlib import Path

    from julian import catalog as _catalog
    from julian import templates
    from julian.model import Diagnostic

    seed_path = templates.catalogue_path()

    if scan_path is None:
        if target is None:
            _print_diagnostics(
                [
                    Diagnostic(
                        "CATALOG.NOT_A_REPO",
                        "error",
                        subject="adopt",
                        hint="provide a repository or directory path (e.g. `julian adopt --scan <root>`)",
                    )
                ]
            )
            raise SystemExit(2)
        chosen = Path(target)
        scan_mode = False
    elif scan_path == "__FLAG__":
        if target is None:
            _print_diagnostics(
                [
                    Diagnostic(
                        "CATALOG.NOT_A_REPO",
                        "error",
                        subject="adopt",
                        hint="pass a directory path with `--scan` (e.g. `julian adopt PATH --scan`)",
                    )
                ]
            )
            raise SystemExit(2)
        chosen = Path(target)
        scan_mode = True
    else:
        if target is not None:
            _print_diagnostics(
                [
                    Diagnostic(
                        "CATALOG.NOT_A_REPO",
                        "error",
                        subject="adopt",
                        hint="pass the path once, either as `julian adopt PATH --scan` or `julian adopt --scan PATH`",
                    )
                ]
            )
            raise SystemExit(2)
        chosen = Path(scan_path)
        scan_mode = True

    if not scan_mode:
        try:
            _catalog.adopt(chosen, seed_path)
        except _catalog.CatalogError as error:
            _print_diagnostics([error.diagnostic])
            raise SystemExit(2)
        report = _catalog.scan(chosen, seed_path)
        if report.found:
            entry = report.found[0]
            click.echo(f"adopted {entry.id} {entry.slug}")
        else:
            click.echo(f"adopted {chosen.name}")
        return

    if not chosen.exists() or not chosen.is_dir():
        _print_diagnostics(
            [
                Diagnostic(
                    "CATALOG.NOT_A_REPO",
                    "error",
                    subject=chosen.name or str(chosen),
                    hint=f"{chosen.name or chosen} is not an existing directory",
                )
            ]
        )
        raise SystemExit(2)

    report = _catalog.scan(chosen, seed_path)
    problems = list(report.problems) + _scan_david_boundaries(chosen)
    if problems:
        _print_diagnostics(sorted(problems, key=Diagnostic.sort_key))
        raise SystemExit(2)

    if not report.found:
        _print_diagnostics(
            [
                Diagnostic(
                    "CATALOG.NOT_A_REPO",
                    "error",
                    subject=chosen.name or str(chosen),
                    hint=f"{chosen.name or chosen} contains no {_catalog.MANIFEST_NAME}",
                )
            ]
        )
        raise SystemExit(2)

    missing_identity = [
        Diagnostic(
            "CATALOG.NOT_A_REPO",
            "error",
            subject=entry.root.name,
            hint=(
                f"{entry.root.name}/{_catalog.MANIFEST_NAME} records no id or slug,"
                " so the repository has no identity to list"
            ),
        )
        for entry in report.found
        if not entry.registered and not entry.id
    ]
    if missing_identity:
        _print_diagnostics(missing_identity)
        raise SystemExit(2)

    for entry in report.found:
        if entry.registered:
            click.echo(f"already adopted {entry.id} {entry.slug}")
            continue
        try:
            _catalog.adopt(entry.root, seed_path)
        except _catalog.CatalogError as error:
            _print_diagnostics([error.diagnostic])
            raise SystemExit(2)
        click.echo(f"adopted {entry.id} {entry.slug}")


@main.command()
@click.argument("target", required=False, default=None)
@click.argument("name", metavar="ALIAS", required=False, default=None)
def alias(target: str | None, name: str | None) -> None:
    """Record a repository rename so old citations resolve."""
    from pathlib import Path

    from julian import catalog as _catalog
    from julian import manifest, templates
    from julian.model import Diagnostic

    if not target or not name or not name.strip():
        _print_diagnostics(
            [
                Diagnostic(
                    "CATALOG.NOT_A_REPO",
                    "error",
                    subject="alias",
                    hint="usage: julian alias TARGET ALIAS — identify a listed repository and its short alias",
                )
            ]
        )
        raise SystemExit(2)

    clean_name = name.strip()
    seed_path = templates.catalogue_path()
    doc, diags = manifest.load(seed_path)
    if doc is None:
        code = "CATALOG.NOT_A_REPO"
        hint = f"no catalogue seed at {seed_path.name}; adopt a repository first"
        if diags and diags[0].code != "MANIFEST.MISSING":
            code = "CATALOG.MANIFEST"
            hint = diags[0].hint
        _print_diagnostics([Diagnostic(code, "error", subject=target, hint=hint)])
        raise SystemExit(2)

    entries = doc.get(_catalog.SEED_TABLE)
    if not hasattr(entries, "items"):
        _print_diagnostics(
            [
                Diagnostic(
                    "CATALOG.NOT_A_REPO",
                    "error",
                    subject=target,
                    hint="catalogue seed records no [repos] entries; adopt a repository first",
                )
            ]
        )
        raise SystemExit(2)

    try:
        target_resolved: Path | None = Path(target).resolve()
    except OSError:
        target_resolved = None

    matches: list[str] = []
    for key, entry in entries.items():
        if not hasattr(entry, "get"):
            continue
        key_str = str(key)
        entry_id = str(entry.get("id") or "")
        entry_slug = str(entry.get("slug") or "")
        entry_alias = str(entry.get("alias") or "")
        if target in (key_str, entry_id, entry_slug, entry_alias):
            matches.append(key_str)
            continue
        if target_resolved is not None:
            try:
                if Path(key_str).resolve() == target_resolved:
                    matches.append(key_str)
            except OSError:
                pass

    if not matches:
        _print_diagnostics(
            [
                Diagnostic(
                    "CATALOG.NOT_A_REPO",
                    "error",
                    subject=target,
                    hint=f"{target!r} is not listed in the catalogue seed; adopt it first",
                )
            ]
        )
        raise SystemExit(2)

    if len(matches) > 1:
        _print_diagnostics(
            [
                Diagnostic(
                    "CATALOG.ID_CLASH",
                    "error",
                    subject=target,
                    hint=f"{target!r} matches {len(matches)} catalogue entries; identify it by path or slug",
                )
            ]
        )
        raise SystemExit(2)

    chosen_key = matches[0]
    for key, entry in entries.items():
        key_str = str(key)
        if key_str == chosen_key or not hasattr(entry, "get"):
            continue
        if clean_name in (
            str(entry.get("alias") or ""),
            str(entry.get("id") or ""),
            str(entry.get("slug") or ""),
        ):
            other = str(entry.get("id") or entry.get("slug") or key_str)
            _print_diagnostics(
                [
                    Diagnostic(
                        "CATALOG.DUPLICATE",
                        "error",
                        subject=clean_name,
                        hint=f"alias {clean_name!r} is already claimed by {other}",
                    )
                ]
            )
            raise SystemExit(2)

    chosen_entry = entries[chosen_key]
    chosen_entry["alias"] = clean_name
    manifest.dump(doc, seed_path)
    entry_id = str(chosen_entry.get("id") or "")
    entry_slug = str(chosen_entry.get("slug") or "")
    label = f"{entry_id} ({entry_slug})".strip() if entry_id else entry_slug or chosen_key
    click.echo(f"aliased {label} -> {clean_name}")


#: The ``[tags]`` keys ``attach`` writes, in the order the manifest shows them.
_ATTACH_KEYS = ("venue", "asset", "method", "code", "data")


@main.command()
@click.option("--venue", "venues", multiple=True, help="Venue tag, e.g. hyperliquid.")
@click.option("--asset", "assets", multiple=True, help="Asset-class tag, e.g. equity.")
@click.option("--method", "methods", multiple=True, help="Method tag, e.g. market-making.")
@click.option("--code-host", default="", help="e.g. github:owner/res-001-slug")
@click.option("--data-host", default="", help="e.g. hf:owner/res-001-slug")
def attach(venues, assets, methods, code_host, data_host) -> None:
    """Record catalogue metadata for this repository (local only)."""
    from julian import manifest, templates
    from julian.model import Diagnostic

    root = _claims_root("attach")

    def refuse(code: str, hint: str) -> None:
        """One ``attach`` diagnostic, exit 2, never a traceback."""
        _print_diagnostics(
            [Diagnostic(code, "error", subject="RESEARCH.toml", hint=hint)]
        )
        raise SystemExit(2)

    def strings(value) -> list[str]:
        """The strings a ``[tags]`` value holds; a bare scalar counts as one."""
        if value is None:
            return []
        if isinstance(value, str):
            return [value] if value else []
        if isinstance(value, (list, tuple)):
            return [str(item) for item in value]
        try:
            return [str(item) for item in value]
        except TypeError:
            return [str(value)]

    supplied = {
        "venue": tuple(venues),
        "asset": tuple(assets),
        "method": tuple(methods),
        "code": (code_host,) if code_host else (),
        "data": (data_host,) if data_host else (),
    }
    supplied = {key: values for key, values in supplied.items() if values}
    if not supplied:
        refuse(
            "ATTACH.NOTHING_TO_ATTACH",
            "give at least one tag: --venue, --asset, --method, --code-host "
            "or --data-host",
        )

    fresh: dict[str, list[str]] = {}
    for key, values in supplied.items():
        cleaned: list[str] = []
        for value in values:
            text = value.strip()
            if not text:
                refuse("ATTACH.EMPTY_TAG", f"{key} must not be empty")
            if any(character.isspace() for character in text):
                refuse(
                    "ATTACH.INVALID_TAG",
                    f"{key} {text!r} must not contain whitespace",
                )
            cleaned.append(text)
        fresh[key] = cleaned

    doc, diagnostics = manifest.load(root / "RESEARCH.toml")
    if doc is None:
        hint = diagnostics[0].hint if diagnostics else "RESEARCH.toml is unreadable"
        refuse("ATTACH.MANIFEST", hint)

    host = doc.get("host")
    mode = str(host.get("mode") or "") if hasattr(host, "get") else ""

    # The ``[tags]`` table, creating it when the manifest has none.
    tags = manifest.table(doc, "tags")

    recorded = {key: strings(tags.get(key)) for key in _ATTACH_KEYS}
    merged = {
        key: sorted(set(recorded.get(key, ())) | set(fresh.get(key, ())))
        for key in _ATTACH_KEYS
    }
    written = {key: values for key, values in merged.items() if values}
    changed = any(written.get(key) != recorded.get(key, []) for key in written)
    if changed:
        for key, values in written.items():
            tags[key] = values
        manifest.dump(doc, root / "RESEARCH.toml")

    readme_changed = False
    if mode in ("hf", "both") and (root / "README.md").is_file():
        readme_path = root / "README.md"
        readme = readme_path.read_text(encoding="utf-8")
        values = [value for key in _ATTACH_KEYS for value in merged[key]]
        updated = templates.update_readme_tags(
            readme, slug=str(doc.get("slug") or ""), title=str(doc.get("title") or ""), tags=values
        )
        if updated != readme:
            readme_path.write_text(updated, encoding="utf-8", newline="\n")
            readme_changed = True

    if changed:
        click.echo(
            "attached "
            + ", ".join(
                f"{key}={'/'.join(merged[key])}"
                for key in _ATTACH_KEYS
                if merged[key]
            )
        )
    elif readme_changed:
        click.echo("attach: no new metadata; README.md updated")
    else:
        click.echo("attach: no new metadata")