"""The kinds of failure, spelled out in the project that raises them and the one that reads them.

`apps/conductor/src/conductor/seams.py` declares three kinds of failure
and the error class it raises for each, and the class name is all that
reaches the record about a broken step. `apps/thinker/infra/thinking/kinds.py`
reads a broken step's cause back into a kind, so it spells the same three
class names beside the same three words.

Neither can import the other, because they ship as separate repositories,
and each project's suite enumerates only its own directory. This is the
only check that reads both, which is why it lives here.

## Why drift here is quiet

Nothing raises. A class renamed on the conductor's side reaches the
record under its new name, the thinker finds no kind in it, and the chain
refers a pursuit to a person for a failure it was written to try an
alternative for. That reads as caution rather than as a fault.

## Why the words are read rather than imported

Importing would mean this tier installing both projects, and the tier
deliberately installs neither. What is compared is string literals and
names either way.
"""

from __future__ import annotations

import ast
from pathlib import Path

TREE = Path(__file__).resolve().parents[1]

RAISING = TREE / "apps" / "conductor" / "src" / "conductor" / "seams.py"
READING = TREE / "apps" / "thinker" / "infra" / "thinking" / "kinds.py"

EXPECTED = 3
"""How many kinds both sides declare.

Pinned so that two tables both read as empty pass loudly rather than
quietly, which is the one breakage the comparison below cannot see.
"""


def _module(path: Path) -> ast.Module:
    return ast.parse(path.read_text(encoding="utf-8"))


def _constants(tree: ast.Module) -> dict[str, str]:
    """Every module-level name assigned a string, and the string."""
    found: dict[str, str] = {}
    for node in tree.body:
        if isinstance(node, ast.AnnAssign) and isinstance(node.target, ast.Name):
            value, name = node.value, node.target.id
        elif isinstance(node, ast.Assign) and isinstance(node.targets[0], ast.Name):
            value, name = node.value, node.targets[0].id
        else:
            continue
        if isinstance(value, ast.Constant) and isinstance(value.value, str):
            found[name] = value.value
    return found


def _table(tree: ast.Module, name: str) -> ast.Dict:
    """The dict literal assigned to a name, wherever it is wrapped."""
    for node in tree.body:
        target = node.target if isinstance(node, ast.AnnAssign) else None
        if isinstance(node, ast.Assign):
            target = node.targets[0]
        if isinstance(target, ast.Name) and target.id == name:
            for part in ast.walk(node):
                if isinstance(part, ast.Dict):
                    return part
    raise AssertionError(f"no table named {name}")


def _raised() -> dict[str, str]:
    """Each class the conductor raises for a kind, and the kind's word."""
    tree = _module(RAISING)
    words = _constants(tree)
    table = _table(tree, "FAILURE_KINDS")
    return {
        value.id: words[key.id]
        for key, value in zip(table.keys, table.values, strict=True)
        if isinstance(key, ast.Name) and isinstance(value, ast.Name)
    }


def _read() -> dict[str, str]:
    """Each class name the thinker reads as a kind, and the kind's word."""
    tree = _module(READING)
    words = _constants(tree)
    table = _table(tree, "KINDS")
    return {
        key.value: words[value.id]
        for key, value in zip(table.keys, table.values, strict=True)
        if isinstance(key, ast.Constant)
        and isinstance(key.value, str)
        and isinstance(value, ast.Name)
    }


def test_both_projects_still_declare_the_kinds_this_rule_compares() -> None:
    assert (len(_raised()), len(_read())) == (EXPECTED, EXPECTED), (
        f"the conductor declares {sorted(_raised())} and the thinker reads {sorted(_read())}, "
        f"and this rule expects {EXPECTED} on each side. Confirm both changed together, then "
        "move the number in the same commit."
    )


def test_the_thinker_reads_each_kind_by_the_class_the_conductor_raises() -> None:
    assert _read() == _raised(), (
        "The conductor names a failure's kind by the class it raises and the thinker "
        "reads that class back into a kind, and the two tables disagree. "
        f"The conductor: {_raised()}. The thinker: {_read()}."
    )
