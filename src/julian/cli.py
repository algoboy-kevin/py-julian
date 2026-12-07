"""The ``julian`` command surface.

This is the 0.1.0 scaffold: the entry point, the verbs and their contracts are
fixed, the bodies are not written. Every verb exits 2 and names the kanban card
that implements it, so nothing here can be mistaken for working software.

Rule the scaffold already obeys: importing this module must stay cheap. Do not
import tomlkit, httpx, pyarrow or anything else at module level — the CLI is run
from pre-commit hooks and CI, and ``tests/test_cli.py`` asserts the import set.
"""

from __future__ import annotations

import click

from julian import TEMPLATE_VERSION, __version__

EPILOG = (
    "julian owns identity, metadata, transport and lifecycle. The repository "
    "owns code, environment and execution."
)


def _scaffold(name: str, card: str) -> None:
    """Declared, not implemented: say so and fail closed."""
    click.echo(
        f"julian {name}: not implemented in the {__version__} scaffold "
        f"(kanban py-julian card {card})",
        err=True,
    )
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
    """Print the tool version and the template it scaffolds."""
    click.echo(f"julian {__version__} (schema 1, template {TEMPLATE_VERSION})")


@main.command()
@click.argument("slug")
@click.option("--title", default="", help="Human title; defaults to the slug.")
@click.option("--dir", "target", default=None, help="Where to create the repo (default: ./<slug>).")
@click.option("--host", type=click.Choice(["github", "hf", "both", "none"]), default="none",
              help="Where the repo lives; records the remotes in RESEARCH.toml.")
@click.option("--data-repo", default="", help="Artifact host, e.g. hf:owner/res-001-slug.")
@click.option("--id", "res_id", default=None, help="Force the RES-XXX id (default: next free).")
@click.option("--git/--no-git", default=True, help="Initialise a git repository.")
def init(slug, title, target, host, data_repo, res_id, git):
    """Create a research repository: RESEARCH.toml, thesis, plan, runner, Makefile.

    The scaffold is hermetic: it pins the template version, copies a small
    run.py instead of importing one, and writes no code the repository cannot
    read on its own.
    """
    _scaffold("init", "t_fdf8b320")


@main.command()
@click.argument("kind", type=click.Choice(["thesis", "claim", "dataset", "run"]))
@click.option("--tag", default="", help="Selector for a run (one word, e.g. baseline).")
def new(kind, tag):
    """Spawn one item from the current repository's template."""
    _scaffold("new", "t_fdf8b320")


@main.command()
@click.option("--venue", "venues", multiple=True, help="Venue tag, e.g. hyperliquid.")
@click.option("--asset", "assets", multiple=True, help="Asset-class tag, e.g. equity.")
@click.option("--method", "methods", multiple=True, help="Method tag, e.g. market-making.")
@click.option("--code-host", default="", help="e.g. github:owner/res-001-slug")
@click.option("--data-host", default="", help="e.g. hf:owner/res-001-slug")
@click.option("--push", is_flag=True, default=False,
              help="Also push the metadata to the remotes (topics, dataset card).")
def attach(venues, assets, methods, code_host, data_host, push):
    """Attach catalogue metadata to this repository, and optionally to its remotes."""
    _scaffold("attach", "t_c1f9a7f5")


@main.command()
@click.option("--json", "as_json", is_flag=True, default=False, help="Machine-readable output.")
def check(as_json):
    """Fail closed: the manifest, its pins and its runs are internally consistent.

    Exit 0 clean, 2 on any finding.
    """
    _scaffold("check", "t_42c282bf")


@main.command()
@click.option("--json", "as_json", is_flag=True, default=False, help="Machine-readable output.")
def doctor(as_json):
    """Report what check cannot: unmanaged files, template drift, single-copy evidence."""
    _scaffold("doctor", "t_42c282bf")


@main.command()
@click.option("--root", "roots", multiple=True, help="Directory to scan (repeatable).")
@click.option("--register", "register", multiple=True, help="Add a repo path to the registry.")
@click.option("--out", default=".", help="Where to write INDEX.md and index.json.")
@click.option("--json", "as_json", is_flag=True, default=False, help="Print the index as JSON.")
def catalog(roots, register, out, as_json):
    """Rebuild the cross-repo index from the repositories themselves.

    The index is derived, never authored: deleting it and rebuilding must
    produce the same bytes.
    """
    _scaffold("catalog", "t_e429eef2")
