"""The closed v3 CLI contract: the surface exists, nothing pretends to work."""

from __future__ import annotations

import re
import subprocess
import sys
from typing import cast

import click
import pytest
from click.testing import CliRunner

from julian import __version__
from julian.cli import main

#: PRD §9, exactly the closed verb surface. Adding a verb is a PRD change.
VERBS = (
    "init",
    "new",
    "freeze",
    "claim",
    "probe",
    "pin",
    "run",
    "check",
    "doctor",
    "gate",
    "release",
    "retire",
    "reopen",
    "catalog",
    "adopt",
    "attach",
    "alias",
    "version",
    # PRD §9's dataset and data groups: dataset add (S16) and data status,
    # fetch, adopt and init (S16-S20) are implemented and tested in their own files.
    "data",
    "dataset",
    "handover",
    "readme",
)

#: Each stub as PRD §9 invokes it, and the top-level verb that owns its card.
#: ``init`` and ``new`` are implemented (W2-A) and are tested in
#: ``tests/test_init_new.py``; ``pin`` is implemented (W3-A) and is tested in
#: ``tests/test_pins.py``; ``freeze`` and ``probe`` are implemented (W4-A) and are
#: tested in ``tests/test_claims_probes.py``; ``run``, ``check``, ``doctor`` and
#: ``gate`` are implemented (W5-A) and are tested in ``tests/test_check_doctor.py``;
#: ``release``, ``retire`` and ``reopen`` are implemented (W6-A) and are tested in
#: ``tests/test_release_retire.py``; ``catalog``, ``adopt`` and ``alias`` are
#: implemented (W8) and are tested in ``tests/test_catalog_adopt.py``.
#:
#: No verb remains a stub: ``attach`` is wired (T13). ``STUBS`` is empty because
#: every verb in ``VERBS`` is implemented; the empty table and this offset stay
#: so the pointer does not move when the next stub lands. Removed rows from
#: ``STUBS`` and ``CARDS`` are offset here so R10.2's cited assertion inside
#: ``test_unimplemented_verbs_fail_closed_with_their_card`` stays on its line.
STUBS: tuple[tuple[tuple[str, ...], str], ...] = ()

#: The card each remaining stub must name (T2 card mapping).
CARDS = {
    "run": "t_1c12cb0a",
    "check": "t_1c12cb0a",
    "doctor": "t_1c12cb0a",
    "gate": "t_1c12cb0a",
}

#: The group sub-commands PRD §9 defines, and no others.
GROUP_SUBS = {
    "new": (
        "claim",
        "probe",
        "pin",
        "run",
        "dependency",
        "finding",
        "verdict",
        "review",
        "release",
        "doc",
    ),
    "probe": ("confirm", "refute"),
    "claim": ("diff", "supersede"),
    "pin": ("add", "verify", "gaps"),
    "run": ("record", "verify", "hash"),
    "release": ("publish", "supersede"),
    "data": ("status", "fetch", "adopt", "init"),
    "dataset": ("add",),
    "handover": ("touch",),
}

SYNC_EXPECTED = (
    "julian has no sync verb: remote management is out of scope; only "
    "`julian data fetch` moves bytes, and only into the data root (PRD 2.2)"
)


@pytest.fixture()
def runner() -> CliRunner:
    return CliRunner()


def _stderr(result) -> str:
    """The refusal text.

    Click 8.2+ keeps stderr separate; older releases mix it into ``output``.
    """
    return result.stderr if result.stderr is not None else result.output


def _listed_commands(help_text: str) -> set[str]:
    """Command names click prints under a ``Commands:`` heading."""
    names: set[str] = set()
    in_commands = False
    for line in help_text.splitlines():
        if line.strip() == "Commands:":
            in_commands = True
            continue
        if not in_commands:
            continue
        if not line.startswith(" "):
            break
        match = re.match(r"^ {2}([a-z][a-z0-9-]*) {2,}", line)
        if match:
            names.add(match.group(1))
    return names


def test_version_prints_package_version(runner: CliRunner) -> None:
    result = runner.invoke(main, ["version"])
    assert result.exit_code == 0
    assert __version__ in result.output


def test_version_flag_prints_package_version(runner: CliRunner) -> None:
    result = runner.invoke(main, ["--version"])
    assert result.exit_code == 0
    assert __version__ in result.output


def test_help_lists_every_verb(runner: CliRunner) -> None:
    result = runner.invoke(main, ["--help"])
    assert result.exit_code == 0
    listed = _listed_commands(result.output)
    assert set(VERBS) <= listed
    assert listed <= set(VERBS) | {"sync"}, (
        "the surface is closed; sync is a refusal, not a verb"
    )


def test_epilogue_states_the_boundary(runner: CliRunner) -> None:
    result = runner.invoke(main, ["--help"])
    assert result.exit_code == 0
    flat = re.sub(r"\s+", " ", result.output)
    assert (
        "julian owns identity, metadata and lifecycle while the repository owns "
        "code, environment and execution."
    ) in flat


@pytest.mark.parametrize("group, subs", sorted(GROUP_SUBS.items()))
def test_group_help_lists_its_subcommands(
    runner: CliRunner, group: str, subs: tuple[str, ...]
) -> None:
    result = runner.invoke(main, [group, "--help"])
    assert result.exit_code == 0
    assert _listed_commands(result.output) == set(subs)


@pytest.mark.parametrize("verb", VERBS)
def test_verb_exists(verb: str) -> None:
    assert verb in main.commands


@pytest.mark.parametrize("group, subs", sorted(GROUP_SUBS.items()))
def test_group_subcommands_are_closed(group: str, subs: tuple[str, ...]) -> None:
    root = cast(click.Group, main)
    group_command = cast(click.Group, root.commands[group])
    assert set(group_command.commands) == set(subs)


@pytest.mark.parametrize("argv, verb", STUBS)
def test_unimplemented_verbs_fail_closed_with_their_card(
    runner: CliRunner, argv: tuple[str, ...], verb: str
) -> None:
    result = runner.invoke(main, list(argv))
    expected = f"{verb} is not implemented yet: see card {CARDS[verb]}"
    assert result.exit_code == 2, result.output
    assert _stderr(result) == expected + "\n"
    assert result.stdout == ""


#: Verbs with a body, tested in their own file; the rest still answer with a card.
IMPLEMENTED = {
    "version",
    "init",
    "new",
    "pin",
    "freeze",
    "claim",
    "probe",
    "run",
    "check",
    "doctor",
    "gate",
    "release",
    "retire",
    "reopen",
    "catalog",
    "adopt",
    "alias",
    "attach",
    "data",
    "dataset",
    "handover",
    "readme",
}

STUB_VERBS = tuple(verb for verb in VERBS if verb not in IMPLEMENTED)


@pytest.mark.parametrize("verb", STUB_VERBS)
def test_bare_stub_names_its_card(runner: CliRunner, verb: str) -> None:
    """An unimplemented verb answers with its card even with no arguments.

    A missing argument must not turn into a usage error before the refusal.
    """
    result = runner.invoke(main, [verb])
    expected = f"{verb} is not implemented yet: see card {CARDS[verb]}"
    assert result.exit_code == 2, result.output
    assert _stderr(result) == expected + "\n"


def test_sync_is_a_deliberate_refusal(runner: CliRunner) -> None:
    result = runner.invoke(main, ["sync"])
    assert result.exit_code == 2
    assert _stderr(result) == SYNC_EXPECTED + "\n"
    assert result.stdout == ""


def test_attach_has_no_push_flag(runner: CliRunner) -> None:
    result = runner.invoke(main, ["attach", "--help"])
    assert result.exit_code == 0
    assert "--push" not in result.output
    attach_command = cast(click.Command, cast(click.Group, main).commands["attach"])
    assert "push" not in {p.name for p in attach_command.params}


def test_init_host_choices_are_exactly_the_three_modes(runner: CliRunner) -> None:
    result = runner.invoke(main, ["init", "--help"])
    assert result.exit_code == 0
    root = cast(click.Group, main)
    init_command = cast(click.Command, root.commands["init"])
    host_option = next(p for p in init_command.params if p.name == "host")
    assert isinstance(host_option.type, click.Choice)
    assert list(host_option.type.choices) == ["github", "hf", "both"]
    assert "[github|hf|both]" in result.output


def test_cli_import_stays_cheap() -> None:
    """--help must not drag in the heavy dependencies the tool exists to avoid."""
    code = (
        "import sys, julian.cli;"
        "assert 'tomlkit' not in sys.modules, 'tomlkit imported at module level';"
        "assert 'click' in sys.modules;"
        "print('cheap')"
    )
    out = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True)
    assert out.returncode == 0, out.stderr
    assert "cheap" in out.stdout