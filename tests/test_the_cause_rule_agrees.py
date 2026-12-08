"""The shape the keeper holds a broken step's cause to, and the conductor's copy of it.

`apps/keeper/src/keeper/execution/aggregates/execution/state.py` declares a
pattern and a bound for the cause a broken step carries, and the keeper
refuses a report whose cause misses either. `apps/conductor/src/conductor/outcomes.py`
copies both, because the conductor decides from them which name it sends:
the class that was raised, or the nearest base of it that fits.

Nothing else compares the two. Each project's suite enumerates its own
directory on purpose, per the mirror rule, so the keeper's tests cannot see
the copy and the conductor's cannot see the keeper. This is the only check
that reads both, which is why it lives here rather than in either project.

Drift here is quiet until it costs an execution. A copy wider than the
keeper's sends a cause the keeper refuses: the report fails, the walk stops
there, and the execution stays claimed with a step nobody reported. A copy
narrower than the keeper's names a base where the class itself would have
landed, which loses detail and nothing else.

## Why the values are read rather than imported

Importing would mean this tier installing both projects, and the tier
deliberately installs neither. What is being compared is a literal either
way.
"""

from __future__ import annotations

import ast
from pathlib import Path

import pytest

TREE = Path(__file__).resolve().parents[1]

NAMES = ("EXECUTION_STEP_CAUSE_PATTERN", "EXECUTION_STEP_CAUSE_MAX_LENGTH")
"""The names both files hold the two values under.

The same spelling in both, so a rename in either makes this test range
over nothing. That is why each side is checked for presence before the
two are compared.
"""

DECLARED = TREE.joinpath(
    "apps", "keeper", "src", "keeper", "execution", "aggregates", "execution", "state.py"
)
COPIED = TREE / "apps" / "conductor" / "src" / "conductor" / "outcomes.py"


def _literal_in(module: Path, name: str) -> object:
    """The literal the module binds to `name` at its top level, or None if it binds none."""
    for node in ast.parse(module.read_text(encoding="utf-8")).body:
        match node:
            case ast.Assign(targets=[ast.Name(id=bound)], value=ast.Constant(value=value)):
                if bound == name:
                    return value
            case ast.AnnAssign(target=ast.Name(id=bound), value=ast.Constant(value=value)):
                if bound == name:
                    return value
            case _:
                continue
    return None


@pytest.mark.parametrize("module", (DECLARED, COPIED), ids=lambda path: path.name)
@pytest.mark.parametrize("name", NAMES)
def test_a_side_of_the_comparison_still_declares_the_value(module: Path, name: str) -> None:
    """Guard the lookup, so the comparison below cannot pass vacuously."""
    assert _literal_in(module, name) is not None, (
        f"{module.name} no longer binds {name} to a literal. Renaming it on "
        "either side makes the comparison below range over nothing, which is "
        "the failure this test exists to prevent rather than to cause."
    )


@pytest.mark.parametrize("name", NAMES)
def test_the_conductors_copy_matches_what_the_keeper_enforces(name: str) -> None:
    declared, copied = _literal_in(DECLARED, name), _literal_in(COPIED, name)
    assert copied == declared, (
        f"the keeper holds a broken step's cause to {name} = {declared!r} and the "
        f"conductor decides what to send by {copied!r}. A cause the conductor "
        "thinks will land can then be refused, which stops its walk at the report "
        "and leaves the execution claimed with that step unreported."
    )
