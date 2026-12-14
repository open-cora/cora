"""The reporter's poller folds the keeper's log by names only the keeper declares.

The poller follows `GET /events` and keeps what it needs of the Execution
events in it, reading each by its event type and its payload keys. Those
names are the keeper's: its event classes serialize their fields under
them, and the route's response models name the event and the page around
them. The reporter may not import the keeper, so
`apps/reporter/src/reporter/adapters/http_keeper.py` spells every one of
them again, in declarations made for this comparison.

A rename on either side is quiet. A poller folding an event type the keeper
no longer writes reads nothing, so every handoff stays owed forever and
every parked execution waits, and nothing it prints says why. So each
declaration is compared here against the keeper's own source, read rather
than imported, because the tree's environment holds neither project.
"""

from __future__ import annotations

import ast
from typing import TYPE_CHECKING, Any

from tests._tracked import TREE_ROOT

if TYPE_CHECKING:
    from pathlib import Path

REPORTER = TREE_ROOT / "apps/reporter/src/reporter/adapters/http_keeper.py"
ENTRYPOINT = TREE_ROOT / "apps/reporter/src/reporter/__main__.py"
EVENTS = TREE_ROOT / "apps/keeper/src/keeper/execution/aggregates/execution/events.py"
STATE = TREE_ROOT / "apps/keeper/src/keeper/execution/aggregates/execution/state.py"
CUSTODY_EVENTS = TREE_ROOT / "apps/keeper/src/keeper/custody/aggregates/dataset/events.py"
CUSTODY_READ = TREE_ROOT / "apps/keeper/src/keeper/custody/aggregates/dataset/read.py"
EVENT_LOG = TREE_ROOT / "apps/keeper/src/keeper/api/event_log.py"

MINIMUM_EXECUTION_EVENTS = 10
"""How few Execution event classes the keeper's source may show before the parse is suspect."""


def _module(path: Path) -> ast.Module:
    return ast.parse(path.read_text(encoding="utf-8"))


def _constants(path: Path) -> dict[str, Any]:
    """Every module-level constant in a file, with names inside a dict's keys resolved."""
    found: dict[str, Any] = {}
    for node in _module(path).body:
        target, value = None, None
        if isinstance(node, ast.AnnAssign) and isinstance(node.target, ast.Name):
            target, value = node.target.id, node.value
        elif isinstance(node, ast.Assign) and isinstance(node.targets[0], ast.Name):
            target, value = node.targets[0].id, node.value
        if target is None or value is None:
            continue
        if isinstance(value, ast.Dict):
            keys = [
                found[key.id] if isinstance(key, ast.Name) else ast.literal_eval(key)
                for key in value.keys
                if key is not None
            ]
            found[target] = dict(zip(keys, map(ast.literal_eval, value.values), strict=True))
            continue
        if isinstance(value, ast.Call) and getattr(value.func, "id", "") == "frozenset":
            found[target] = frozenset(ast.literal_eval(value.args[0]))
            continue
        try:
            found[target] = ast.literal_eval(value)
        except ValueError:
            continue
    return found


def _fields(path: Path) -> dict[str, frozenset[str]]:
    """Every class in a file, with the names its body annotates, which are its fields."""
    return {
        node.name: frozenset(
            item.target.id
            for item in node.body
            if isinstance(item, ast.AnnAssign) and isinstance(item.target, ast.Name)
        )
        for node in _module(path).body
        if isinstance(node, ast.ClassDef)
    }


def test_the_sources_compared_still_declare_what_this_reads() -> None:
    """The guard, so a moved file or a renamed declaration fails rather than comparing nothing."""
    events = {name for name in _fields(EVENTS) if name.startswith("Execution")}
    folded = _constants(REPORTER)["FOLDED"]

    assert len(events) >= MINIMUM_EXECUTION_EVENTS, sorted(events)
    assert folded, "the reporter declares no event it folds"
    assert "DispatchedStep" in _fields(STATE)
    assert {"LoggedEventResponse", "EventLogResponse"} <= set(_fields(EVENT_LOG))


def test_every_event_the_poller_folds_is_one_the_keeper_writes_with_those_payload_keys() -> None:
    events = _fields(EVENTS)
    unknown: list[str] = []
    for kind, keys in _constants(REPORTER)["FOLDED"].items():
        if kind not in events:
            unknown.append(f"{kind}: no such event class")
            continue
        missing = set(keys) - events[kind]
        if missing:
            unknown.append(f"{kind}: reads {sorted(missing)}, which it does not carry")

    assert not unknown, (
        "The poller folds names the keeper does not write, so those events are "
        "never folded and nothing says so:\n    " + "\n    ".join(unknown)
    )


def test_every_custody_event_the_poller_folds_is_one_the_keeper_writes_with_those_keys() -> None:
    """Read for where custody once held data, which a misspelling would leave empty."""
    events = _fields(CUSTODY_EVENTS)
    folded = _constants(REPORTER)["CUSTODY_FOLDED"]

    assert folded, "the reporter declares no custody event it folds"
    for kind, keys in folded.items():
        assert kind in events, f"{kind}: no such event class"
        assert set(keys) <= events[kind], f"{kind}: reads {keys}, which it does not carry"


def test_the_custody_stream_the_poller_folds_is_the_keepers_and_a_beamline_may_read_it() -> None:
    keeper = _constants(EVENT_LOG)
    declared = _constants(REPORTER)["CUSTODY"]

    assert declared == _constants(CUSTODY_READ)["DATASET_STREAM_TYPE"]
    assert declared in keeper["ALL_STREAM_TYPES"] - keeper["ADMIN_ONLY_STREAM_TYPES"]


def test_the_poller_reads_a_dispatched_step_by_the_fields_the_keeper_gives_one() -> None:
    declared = set(_constants(REPORTER)["DISPATCHED_STEP_KEYS"])

    assert declared <= _fields(STATE)["DispatchedStep"]


def test_the_poller_reads_an_event_and_a_page_by_the_fields_the_log_route_answers_with() -> None:
    constants, models = _constants(REPORTER), _fields(EVENT_LOG)

    assert set(constants["LOGGED_EVENT_KEYS"]) <= models["LoggedEventResponse"]
    assert set(constants["LOG_PAGE_KEYS"]) <= models["EventLogResponse"]


def test_the_stream_the_poller_folds_is_one_a_beamlines_log_read_returns() -> None:
    """The general read, which is the one a beamline holds, and not the administrator's."""
    keeper = _constants(EVENT_LOG)
    general = keeper["ALL_STREAM_TYPES"] - keeper["ADMIN_ONLY_STREAM_TYPES"]

    assert _constants(REPORTER)["EXECUTION"] in general


def test_the_grant_a_refused_poller_asks_for_is_the_keepers_name_for_the_log_read() -> None:
    """Said to whoever installs it, who then writes it into the keeper's policy."""
    grant = _constants(EVENT_LOG)["READ_EVENT_LOG"]

    assert grant in ENTRYPOINT.read_text(encoding="utf-8")
