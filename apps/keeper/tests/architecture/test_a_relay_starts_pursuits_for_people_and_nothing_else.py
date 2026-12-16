"""A relay at a beamline starts and stops pursuits on a person's word, and does nothing else.

A relay is the program people approve a pursuit through, and it names who
approved. It holds one command no beamline account holds, because naming
an approver is a claim only a relay is trusted to make, and everything else
it holds is fenced to where it stands. It runs, reports and advises
nothing, and it is a different principal from the agent, because a
pursuit is a permission given to the agent and a principal that could give
it to itself would need nobody's yes.
"""

import importlib.util
import sys
from pathlib import Path
from typing import Any

import pytest

pytestmark = pytest.mark.architecture

_REPO_ROOT = Path(__file__).resolve().parents[2]
_POLICY_MATRIX = _REPO_ROOT / "infra" / "deploy" / "policy_matrix.py"


def _policy_matrix() -> Any:
    """Load the deployment's rulebook, which is a script and not a module."""
    spec = importlib.util.spec_from_file_location("_relay_policy_matrix", _POLICY_MATRIX)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


def _held(matrix: Any, subject: str) -> set[tuple[str, str | None]]:
    return {(command, beamline) for who, command, beamline in matrix.grants() if who == subject}


def test_a_relay_is_deployed_at_one_beamline_at_least_so_the_rules_below_range_over_one() -> None:
    matrix = _policy_matrix()

    assert matrix.RELAYS
    assert set(matrix.RELAY_BEAMLINES) <= set(matrix.BEAMLINES)


def test_a_relay_starts_and_withdraws_pursuits_only_where_it_stands_and_writes_nothing_else() -> (
    None
):
    matrix = _policy_matrix()
    reads = {*matrix.READS, *matrix.LOG_READS}
    for beamline in matrix.RELAY_BEAMLINES:
        writes = {
            (command, where)
            for command, where in _held(matrix, matrix.relay(beamline))
            if command not in reads
        }

        assert writes == {("RelayPursuit", beamline), ("WithdrawPursuit", beamline)}


def test_a_relay_is_never_the_agent_its_pursuits_authorize() -> None:
    matrix = _policy_matrix()

    assert not set(matrix.RELAYS) & set(matrix.AGENTS)
    for agent in matrix.AGENTS:
        commands = {command for command, _ in _held(matrix, agent)}
        assert not commands & {"RelayPursuit", "StartPursuit"}


def test_only_a_relay_may_start_a_pursuit_that_names_who_approved_it() -> None:
    matrix = _policy_matrix()
    holders = {who for who, command, _ in matrix.grants() if command == "RelayPursuit"}

    assert holders == set(matrix.RELAYS)


def test_no_principal_withdraws_a_pursuit_anywhere_but_at_one_named_beamline() -> None:
    unfenced = sorted(
        who
        for who, command, beamline in _policy_matrix().grants()
        if command == "WithdrawPursuit" and beamline is None
    )

    assert not unfenced, f"these withdraw pursuits at every beamline: {unfenced}"
