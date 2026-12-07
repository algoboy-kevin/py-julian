"""The scaffold contract: the surface exists, nothing pretends to work."""

from __future__ import annotations

import subprocess
import sys

import pytest
from click.testing import CliRunner

from julian import TEMPLATE_VERSION, __version__
from julian.cli import main

VERBS = ("init", "new", "attach", "check", "doctor", "catalog", "version")


@pytest.fixture()
def runner() -> CliRunner:
    return CliRunner()


def test_version_prints_tool_and_template(runner: CliRunner) -> None:
    result = runner.invoke(main, ["version"])
    assert result.exit_code == 0
    assert __version__ in result.output
    assert TEMPLATE_VERSION in result.output


def test_help_lists_every_planned_verb(runner: CliRunner) -> None:
    result = runner.invoke(main, ["--help"])
    assert result.exit_code == 0
    for verb in VERBS:
        assert verb in result.output


@pytest.mark.parametrize("argv", [
    ["init", "demo"],
    ["new", "thesis"],
    ["attach"],
    ["check"],
    ["doctor"],
    ["catalog"],
])
def test_unimplemented_verbs_fail_closed_with_their_card(runner: CliRunner, argv) -> None:
    result = runner.invoke(main, argv)
    assert result.exit_code == 2, result.output
    assert "not implemented" in result.output
    assert "t_" in result.output, "a scaffold verb must name the card that implements it"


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
