"""An agent at a beamline holds a principal of its own, and less than that beamline does.

The agent works beside the operator and decides what to do next. Under the
beamline's principal the record could not tell its acts from the
conductor's, which is why it has its own, and the point of its own is what
it is refused: anything that starts, reports or files work, adopting
anywhere but where it stands, and adopting outside a pursuit a person
approved.

The first rule is the trap underneath any new subject. The installer mints
a token and writes a binding for each subject on its own list, and the
policy grants each subject on the matrix's, and nothing else compares the
two. A subject granted and not minted has no way in; one minted and not
granted is refused everything. Both fail only at a deploy.
"""

import importlib.util
import re
import sys
from pathlib import Path
from typing import Any

import pytest

pytestmark = pytest.mark.architecture

_REPO_ROOT = Path(__file__).resolve().parents[2]
_POLICY_MATRIX = _REPO_ROOT / "infra" / "deploy" / "policy_matrix.py"
_INSTALLER = _REPO_ROOT / "infra" / "deploy" / "install.sh"


def _policy_matrix() -> Any:
    """Load the deployment's rulebook, which is a script and not a module."""
    spec = importlib.util.spec_from_file_location("_agent_policy_matrix", _POLICY_MATRIX)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


def _held(matrix: Any, subject: str) -> set[tuple[str, str | None]]:
    return {(command, beamline) for who, command, beamline in matrix.grants() if who == subject}


def test_every_subject_the_policy_grants_is_one_the_installer_mints_a_token_for() -> None:
    default = re.search(r'^SUBJECTS="\$\{SUBJECTS:-([^}]*)\}"$', _INSTALLER.read_text(), re.M)
    assert default is not None, "the installer no longer declares its subjects on one line"

    assert sorted(default.group(1).split()) == sorted(_policy_matrix().SUBJECTS)


def test_an_agent_is_deployed_at_one_beamline_at_least_so_the_rules_below_range_over_one() -> None:
    matrix = _policy_matrix()

    assert matrix.AGENTS
    assert set(matrix.AGENT_BEAMLINES) <= set(matrix.BEAMLINES)


def test_an_agent_holds_nothing_the_beamline_it_stands_at_does_not() -> None:
    matrix = _policy_matrix()
    for beamline in matrix.AGENT_BEAMLINES:
        beyond = _held(matrix, matrix.agent(beamline)) - _held(matrix, beamline)

        assert not beyond, f"the agent at {beamline} holds more than {beamline}: {sorted(beyond)}"


def test_an_agent_adopts_and_cancels_only_where_it_stands_and_otherwise_only_advises() -> None:
    matrix = _policy_matrix()
    reads = {*matrix.READS, *matrix.LOG_READS}
    for beamline in matrix.AGENT_BEAMLINES:
        writes = {
            (command, where)
            for command, where in _held(matrix, matrix.agent(beamline))
            if command not in reads
        }

        assert writes == {
            ("MakeProposal", None),
            ("ProposePlan", None),
            ("RecordDatasetFinding", None),
            ("AdoptPursuitProposal", beamline),
            ("RequestExecutionCancellation", beamline),
        }
