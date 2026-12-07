"""Budget and surface guards: the CLI stays cheap and the verb set stays closed."""

from __future__ import annotations

import shutil
import subprocess
import sys
import time
from statistics import median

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
    adopt attach alias version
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
    # NF2: five cold `julian --help` runs, median under 120 ms.
    # If the interpreter itself cannot start in under 60 ms (`python -c pass`),
    # the machine is too loaded to measure a CLI budget: skip with that reason
    # rather than failing on noise. This is the only permitted skip.
    baseline = min(_elapsed_ms([sys.executable, "-c", "pass"]) for _ in range(3))
    if baseline >= 60:
        pytest.skip(
            f"interpreter startup is {baseline:.1f} ms (minimum of 3 `python -c pass`), "
            "above the 60 ms floor; CLI startup cannot be measured"
        )

    samples = [_elapsed_ms(_julian_command() + ["--help"]) for _ in range(5)]
    took = median(samples)
    assert took < 120, (
        f"`julian --help` median {took:.1f} ms over 5 runs "
        f"({', '.join(f'{s:.1f}' for s in samples)} ms) exceeds the 120 ms budget"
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