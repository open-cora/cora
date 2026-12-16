"""The deployment's verifier passes against the matrix it ships beside.

`infra/deploy/verify_policy_matrix.py` replays every call production has
written, and every call a client's source can make, through the real
authorization adapter, and refuses a matrix that denies one it should
allow or allows one it declares denied. It is run by hand before a
policy is seeded, which is exactly when a change to the matrix has
already been merged. A fence added to a command once left a measured row
naming no beamline, and the verifier refused the merged matrix while
every lane stayed green, because no lane ran it.

So this runs it. The verifier is a script that imports the matrix from
its own directory, which is why the directory goes on the path first.
"""

import asyncio
import importlib.util
import sys
from pathlib import Path
from typing import Any

import pytest

pytestmark = pytest.mark.architecture

_DEPLOY = Path(__file__).resolve().parents[2] / "infra" / "deploy"


def _verifier() -> Any:
    """Load the verifier, which is a script and not a module."""
    sys.path.insert(0, str(_DEPLOY))
    try:
        spec = importlib.util.spec_from_file_location(
            "_verify_policy_matrix", _DEPLOY / "verify_policy_matrix.py"
        )
        assert spec is not None and spec.loader is not None
        module = importlib.util.module_from_spec(spec)
        sys.modules[spec.name] = module
        spec.loader.exec_module(module)
        return module
    finally:
        sys.path.remove(str(_DEPLOY))


def test_the_verifier_replays_some_calls_so_the_rule_below_ranges_over_them() -> None:
    assert len(_verifier()._calls()) >= 50


def test_with_no_actors_registered_the_matrix_permits_nothing() -> None:
    results = asyncio.run(_verifier()._run(register_actors=False))

    assert not [call for call, allowed in results if allowed]


def test_with_every_actor_registered_only_the_declared_calls_are_denied() -> None:
    verifier = _verifier()
    results = asyncio.run(verifier._run(register_actors=True))
    denied = {call for call, allowed in results if not allowed}

    assert denied == set(verifier.EXPECTED_DENIALS), (
        f"denied and not declared: {sorted(denied - set(verifier.EXPECTED_DENIALS))}; "
        f"declared and allowed: {sorted(set(verifier.EXPECTED_DENIALS) - denied)}"
    )
