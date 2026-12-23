"""Budget and surface guards: the CLI stays cheap and the verb set stays closed."""

from __future__ import annotations

import shutil
import subprocess
import sys
import time

import pytest

from julian.cli import main

#: Modules a cheap CLI import must never pull in. PRD §12 NF1/NF3.
HEAVY_MODULES = (
    "tomlkit",
    "numpy",
    "pandas",
    "polars",
    "duckdb",
    "pyarrow",
    "requests",
    "httpx",
    "rich",
    "scipy",
)

#: PRD §9 (the verb table plus the `gate` paragraph), exactly. Adding a verb
#: is a PRD change and an edit to this test.
PRD_VERBS = frozenset(
    """
    init new freeze probe pin run check doctor gate release retire reopen catalog
    adopt attach alias version data dataset handover claim verdict readme
    """.split()
)


def test_import_cleanliness() -> None:
    """Importing julian.cli must leave every heavy module un-imported."""
    code = (
        "import sys\n"
        "import julian.cli\n"
        f"heavy = {list(HEAVY_MODULES)!r}\n"
        "print('\\n'.join(name for name in heavy if name in sys.modules))\n"
    )
    out = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True)
    assert out.returncode == 0, out.stderr
    assert out.stdout.strip() == "", f"imported at module level: {out.stdout.splitlines()}"


def _elapsed_ms(cmd: list[str]) -> float:
    start = time.perf_counter()
    subprocess.run(cmd, check=True, capture_output=True)
    return (time.perf_counter() - start) * 1000


def _julian_command() -> list[str]:
    """The console script when it is on PATH, else the module entry point.

    Both run the same ``cli.main``; the fallback keeps the test working when
    pytest is launched from an interpreter without the script on PATH.
    """
    exe = shutil.which("julian")
    return [exe] if exe else [sys.executable, "-m", "julian"]


def test_startup_budget() -> None:
    # NF2: five cold `julian --help` runs, the fastest under 120 ms.
    # Two choices, both measured on this 8-core Mac:
    #   * the minimum, not the median — with two agent children building in
    #     parallel one sample was 436.5 ms against 69.2 ms for the fastest, so a
    #     median reports scheduler contention as a CLI regression;
    #   * skip when the interpreter itself is slow. `python -c pass` measures
    #     ~52 ms idle and ~89 ms under that same load, so a 70 ms floor tells
    #     "the machine is busy" apart from "julian got slower" without ever
    #     accepting a slow julian: when the floor is not breached the absolute
    #     budget below is enforced unchanged.
    baseline = min(_elapsed_ms([sys.executable, "-c", "pass"]) for _ in range(3))
    if baseline >= 70:
        pytest.skip(
            f"interpreter startup is {baseline:.1f} ms (minimum of 3 `python -c pass`), "
            "above the 70 ms floor: the machine is loaded, so a CLI budget cannot be measured"
        )

    samples = [_elapsed_ms(_julian_command() + ["--help"]) for _ in range(5)]
    took = min(samples)
    assert took < 120, (
        f"`julian --help` fastest of 5 runs is {took:.1f} ms "
        f"({', '.join(f'{s:.1f}' for s in samples)} ms; interpreter baseline "
        f"{baseline:.1f} ms) against a 120 ms budget"
    )


def test_surface_is_closed() -> None:
    # The PRD §9 verb list, exactly. `sync` is the one deliberate exception:
    # the T2 card mandates a refusal command so `julian sync` cannot look like
    # a missing verb. It is a refusal, not a verb. Adding any other command is
    # a PRD change and must edit this test.
    surface = set(main.commands) - {"sync"}
    assert surface == PRD_VERBS
    assert set(main.commands) <= PRD_VERBS | {"sync"}
    assert "sync" in main.commands


#: PRD §9's `data` verbs, exactly. `test_surface_is_closed` only sees the
#: top-level commands, so the group needs its own closed set: a subcommand the
#: PRD does not name is a PRD change too.
PRD_DATA_VERBS = frozenset("status fetch init adopt".split())


def test_data_subcommands_are_closed() -> None:
    # The group surface is closed too: `julian data <anything>` would slip past
    # `test_surface_is_closed`, which only sees top-level commands. Every PRD
    # data verb is wired (S16-S20); adding a subcommand the PRD does not name is
    # a PRD change and edits this test.
    commands = getattr(main.commands["data"], "commands", None)
    assert commands is not None, "`data` must be a group, not a plain command"
    wired = set(commands)
    assert wired == PRD_DATA_VERBS, (
        f"the data group wires {sorted(wired)}; PRD §9 names"
        f" {sorted(PRD_DATA_VERBS)}"
    )


#: The `handover` group's verbs, exactly: `test_surface_is_closed` sees
#: top-level names only, so the group needs its own closed set the way `data`
#: does.
PRD_HANDOVER_VERBS = frozenset("touch".split())


def test_handover_subcommands_are_closed() -> None:
    commands = getattr(main.commands["handover"], "commands", None)
    assert commands is not None, "`handover` must be a group, not a plain command"
    wired = set(commands)
    assert wired == PRD_HANDOVER_VERBS, (
        f"the handover group wires {sorted(wired)}; PRD §9 names"
        f" {sorted(PRD_HANDOVER_VERBS)}"
    )


#: PRD §9's `dataset` verbs, exactly. `test_surface_is_closed` only sees the
#: top-level commands, so this group needs its own closed set as well.
PRD_DATASET_VERBS = frozenset({"add"})


def test_dataset_subcommands_are_closed() -> None:
    commands = getattr(main.commands["dataset"], "commands", None)
    assert commands is not None, "`dataset` must be a group, not a plain command"
    wired = set(commands)
    assert wired == PRD_DATASET_VERBS, (
        f"the dataset group wires {sorted(wired)}; PRD §9 names"
        f" {sorted(PRD_DATASET_VERBS)}"
    )


#: The `claim` group's verbs, exactly: `test_surface_is_closed` sees top-level
#: names only, so the group needs its own closed set the way `data` does.
PRD_CLAIM_VERBS = frozenset({"diff", "supersede"})


def test_claim_subcommands_are_closed() -> None:
    commands = getattr(main.commands["claim"], "commands", None)
    assert commands is not None, "`claim` must be a group, not a plain command"
    wired = set(commands)
    assert wired == PRD_CLAIM_VERBS, (
        f"the claim group wires {sorted(wired)}; PRD §9 names"
        f" {sorted(PRD_CLAIM_VERBS)}"
    )


#: The `verdict` group's verbs, exactly: `test_surface_is_closed` sees top-level
#: names only, so the group needs its own closed set the way `claim` does.
PRD_VERDICT_VERBS = frozenset({"accept"})


def test_verdict_subcommands_are_closed() -> None:
    commands = getattr(main.commands["verdict"], "commands", None)
    assert commands is not None, "`verdict` must be a group, not a plain command"
    wired = set(commands)
    assert wired == PRD_VERDICT_VERBS, (
        f"the verdict group wires {sorted(wired)}; PRD §9 names"
        f" {sorted(PRD_VERDICT_VERBS)}"
    )
