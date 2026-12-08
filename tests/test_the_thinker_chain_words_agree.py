"""The plan the thinker's chain profile proposes, against the descriptors it copies.

`apps/thinker/infra/thinking/chain.py` puts forward a scan, its move and its
processing as one plan, and spells everything a run of that plan names: the
operations, the parameters each run carries, the setups, the places, the
beamline it is written for. Every one of those is declared somewhere else.
`beamlines/operations.toml` declares the operations and what a run of each
may carry, the beamline's own descriptors hold the setups and its name,
`apps/reporter/src/reporter/placing.py` names the scheme custody files a
place address under, and the keeper's operation aggregate names the status
a run may still cite. The profile's words for how a step ended are compared
beside this, in `test_the_thinker_outcome_words_agree.py`, and its word for a
setup in `test_the_thinker_setup_words_agree.py`.

Nothing else compares them. Each project's suite enumerates its own
directory, so the thinker's tests cannot see the descriptors, and the
descriptors' tests cannot see the profile.

## Why drift here is quiet

Some of it is not. A parameter the register does not declare, or a place the
move operation's list does not hold, is refused by the keeper when the plan
is proposed, and that refusal travels as an error. The rest raises nothing.

A setup renamed in the beamline's descriptor is a plan the keeper records
and refuses only when somebody adopts it. A status word that stops matching
leaves the profile seeing no active operation under any name, and it refers
every clean execution at the beamline while staying up. A scheme that stops
matching makes every process output read as one custody has not listed yet,
which the profile reports and stops on anyway, so the record says a chain
ended with its output missing when it is there.

## Why the words are read rather than imported

This tier installs neither project, so what is compared is a set of literals,
the choice every check on a sibling's vocabulary here makes for the same
reason.
"""

from __future__ import annotations

import ast
import re
import tomllib
from pathlib import Path
from typing import Any

TREE = Path(__file__).resolve().parents[1]
THINKING = TREE / "apps" / "thinker" / "infra" / "thinking"
CHAIN = THINKING / "chain.py"
SETUPS = THINKING / "setups.py"
REGISTER = TREE / "beamlines" / "operations.toml"
WATCHER = TREE / "apps" / "reporter" / "src" / "reporter" / "placing.py"
KEEPER = TREE / "apps" / "keeper" / "src" / "keeper"
OPERATION_STATE = KEEPER / "execution" / "aggregates" / "operation" / "state.py"

SENT: dict[str, tuple[str, ...]] = {
    "COLLECT": ("CONFIG", "AT", "OUTPUT"),
    "MOVE": ("PATH", "FROM", "TO"),
    "PROCESS": ("CONFIG", "AT", "INPUT", "OUTPUT"),
}
"""Each operation the profile names, and the names of the parameters its run carries.

Keyed by the profile's spelling, because the profile is the copy. `CONFIG`
is the setup word, bound beside the profile in `setups.py` and read from
there.
"""

AN_EXECUTION = "01a0f82d-21ef-7050-b28f-5251a1e83f5b"
"""An id in the shape the record writes them, which the profile names its folders after."""


def _bound(module: Path) -> dict[str, str]:
    """Every module-level `NAME = "word"` a module binds, annotated or not."""
    found: dict[str, str] = {}
    for node in ast.parse(module.read_text(encoding="utf-8")).body:
        match node:
            case ast.AnnAssign(target=ast.Name(id=name), value=ast.Constant(value=str() as word)):
                found[name] = word
            case ast.Assign(targets=[ast.Name(id=name)], value=ast.Constant(value=str() as word)):
                found[name] = word
            case _:
                continue
    return found


def _word(name: str) -> str:
    """One of the profile's words, from the profile or from the setup words beside it."""
    words = {**_bound(SETUPS), **_bound(CHAIN)}
    assert name in words, f"{CHAIN.relative_to(TREE)} no longer binds {name} to a string"
    return words[name]


def _operations() -> dict[str, dict[str, Any]]:
    register = tomllib.loads(REGISTER.read_text(encoding="utf-8"))
    return {operation["name"]: operation for operation in register.get("operation", [])}


def _declared(name: str) -> dict[str, Any]:
    operations = _operations()
    assert name in operations, (
        f"{REGISTER.relative_to(TREE)} declares no operation {name!r}, which the chain "
        "profile proposes a run of. A record seeded from it holds none under that name, "
        "and the profile refers every clean execution at its beamline."
    )
    return operations[name]


def _descriptor(document: str) -> dict[str, Any]:
    path = TREE / "beamlines" / _word("BEAMLINE") / document
    assert path.is_file(), f"{path.relative_to(TREE)} is gone, so the chain names nothing real"
    return tomllib.loads(path.read_text(encoding="utf-8"))


def _member(module: Path, enumeration: str, member: str) -> str:
    """One member of a string enumeration, read off the class that declares it."""
    for node in ast.walk(ast.parse(module.read_text(encoding="utf-8"))):
        if not isinstance(node, ast.ClassDef) or node.name != enumeration:
            continue
        for statement in node.body:
            match statement:
                case ast.Assign(
                    targets=[ast.Name(id=found)], value=ast.Constant(value=str() as word)
                ) if found == member:
                    return word
                case _:
                    continue
    raise AssertionError(f"{module.relative_to(TREE)} no longer declares {enumeration}.{member}")


def _folders() -> tuple[str, str]:
    """The two folders the profile names for one execution, spelled as it spells them."""
    scans, results, processed = _word("SCANS"), _word("RESULTS"), _word("PROCESSED")
    return f"{scans}/{AN_EXECUTION}/", f"{results}/{AN_EXECUTION}{processed}/"


def test_every_side_still_declares_what_this_rule_compares() -> None:
    """The guard on the comparisons below, so none of them can range over nothing."""
    assert all(_word(name) for name in SENT)
    assert all(_word(parameter) for names in SENT.values() for parameter in names)
    assert _operations()
    assert _descriptor("procedures.toml")
    assert _bound(WATCHER).get("PLACE_SCHEME")


def test_each_operation_the_chain_proposes_is_one_the_register_declares() -> None:
    for name in SENT:
        assert _declared(_word(name))


def test_every_parameter_a_run_of_the_plan_carries_is_one_its_operation_declares() -> None:
    for name, parameters in SENT.items():
        schema = _declared(_word(name))["parameters_schema"]
        sent = {_word(parameter) for parameter in parameters}
        undeclared = sent - set(schema["properties"])
        unsent = set(schema.get("required", [])) - sent
        assert not undeclared, f"{_word(name)} declares no {sorted(undeclared)}"
        assert not unsent, f"{_word(name)} requires {sorted(unsent)}, which the plan never sends"


def test_the_places_the_plan_moves_between_are_ones_the_move_operation_accepts() -> None:
    properties = _declared(_word("MOVE"))["parameters_schema"]["properties"]

    for place in (_word("HOME"), _word("COMPUTE")):
        assert re.fullmatch(properties[_word("FROM")]["pattern"], place)
        assert re.fullmatch(properties[_word("TO")]["pattern"], place)


def test_the_plan_names_where_each_run_works_by_the_parameters_the_register_says_name_one() -> None:
    """The keeper checks a plan's places by these, so a run naming its place elsewhere passes."""
    assert _word("AT") in _declared(_word("COLLECT"))["place_parameters"]
    assert {_word("FROM"), _word("TO")} <= set(_declared(_word("MOVE"))["place_parameters"])
    assert _word("AT") in _declared(_word("PROCESS"))["compute_place_parameters"]


def test_every_value_the_plan_sends_is_spelled_the_way_its_parameter_allows() -> None:
    scanned, processed = _folders()
    sent = [
        ("COLLECT", {"CONFIG": _word("COLLECTION"), "AT": _word("HOME"), "OUTPUT": scanned}),
        ("MOVE", {"PATH": scanned}),
        (
            "PROCESS",
            {
                "CONFIG": _word("PROCESSING"),
                "AT": _word("COMPUTE"),
                "INPUT": scanned,
                "OUTPUT": processed,
            },
        ),
        ("MOVE", {"PATH": processed}),
    ]

    for name, values in sent:
        properties = _declared(_word(name))["parameters_schema"]["properties"]
        for parameter, value in values.items():
            pattern = properties[_word(parameter)].get("pattern")
            assert pattern is not None, f"{_word(name)} no longer spells {_word(parameter)!r}"
            assert re.search(pattern, value), (
                f"{_word(name)} spells {_word(parameter)!r} as {pattern!r}, and the chain "
                f"profile sends {value!r}"
            )


def test_the_setups_the_plan_names_are_ones_its_beamline_holds() -> None:
    assert _word("COLLECTION") in _descriptor("collection.toml").get("config", {})
    assert _word("PROCESSING") in _descriptor("processing.toml").get("config", {})


def test_the_beamline_the_chain_is_written_for_is_the_one_its_descriptors_name() -> None:
    assert _descriptor("procedures.toml")["beamline"] == _word("BEAMLINE")


def test_the_chain_reads_a_place_address_in_the_scheme_the_reporter_writes_it_under() -> None:
    assert _word("PLACE") == _bound(WATCHER)["PLACE_SCHEME"]


def test_the_chain_reads_which_operations_are_citable_in_the_keepers_own_word() -> None:
    assert _word("ACTIVE") == _member(OPERATION_STATE, "OperationStatus", "ACTIVE")
