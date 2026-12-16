"""The tools a real client sees, asked of the mounted application.

Its sibling `test_access_mcp_tools.py` checks the registrar: it builds a
server of its own, calls the registration function, and reads the tools
back. That is the right subject for it, and its docstring says plainly
that the mount is "a single line in `create_app` and a separate
concern". The separate concern had no owner. Deleting
`register_access_tools(...)` from `create_app` survived the whole
contract and architecture suite, and the application would have served
an empty tool list to every MCP client while 575 tests passed.

So this file asks the mounted app, over the wire, the way a client
would: initialize, notify, then `tools/list`. The expected names are
spelled out here rather than imported. Pulling them from
`register_access_tools` would build both sides of the comparison from
the registrar and agree with it however wrong the mount was.

That rule is about the EXPECTED side of a comparison, not about imports
in general. The Authority execution imports `GOVERNING_COMMAND_NAMES` to
build a policy the domain will accept, which is an input rather than an
answer, and spelling that out would make this file fail confusingly the
day the set grows.

Slow by this tier's standards, because a full application boots for it,
so each test here earns its place separately.

The two executions call tools rather than listing them. Listing proves the
mount; it says nothing about the bodies, and a tool body is a second
copy of what a route does: build the input from the arguments, call the
handler, shape the answer. Nothing else in this repository executes one,
so a tool that dropped a field, read the wrong argument or returned an
unordered set would be invisible on the surface this project pairs with
HTTP as an equal.

One execution per bounded context, rather than one per tool, because the app
boots for each test here and an execution amortises that. Between them every
published tool runs at least once, which is the bar: the first thing
that ever executed one of these bodies found a bug in it.

What an execution cannot see is what a tool passes INWARD. The calling
principal comes from the MCP context and the surface from a constant,
and neither is echoed in any response, so nothing here would notice a
tool handing the handler the wrong one.
"""

import ast
import json
from pathlib import Path
from typing import Any
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient

from keeper.api.main import create_app
from keeper.authority.aggregates.policy import GOVERNING_COMMAND_NAMES
from keeper.infrastructure.settings import Settings

pytestmark = pytest.mark.contract

TOOLS_A_CLIENT_SHOULD_SEE = frozenset(
    {
        "register_actor",
        "deactivate_actor",
        "reactivate_actor",
        "get_actor",
        "define_policy",
        "grant_permission",
        "revoke_permission",
        "get_policy",
        "define_operation",
        "define_procedure",
        "get_operation",
        "get_procedure",
        "list_operations",
        "list_procedures",
        "retire_operation",
        "declare_operation_device_use",
        "declare_operation_place_use",
        "retire_procedure",
        "define_setup",
        "revise_setup",
        "get_setup",
        "list_setups",
        "claim_execution",
        "dispatch_execution",
        "report_step",
        "report_step_run",
        "park_execution",
        "request_execution_cancellation",
        "end_execution",
        "get_execution",
        "list_executions",
        "list_steps_without_datasets",
        "register_dataset",
        "get_dataset",
        "list_datasets",
        "register_dataset_address",
        "record_dataset_finding",
        "register_dataset_manifest",
        "withdraw_dataset_address",
        "make_proposal",
        "propose_plan",
        "get_proposal",
        "take_proposal",
        "adopt_proposal",
        "list_proposals",
        "make_inquiry",
        "claim_inquiry",
        "answer_inquiry",
        "get_inquiry",
        "list_inquiries",
        "register_device",
        "fault_device",
        "recover_device",
        "retire_device",
        "get_device",
        "list_devices",
        "start_pursuit",
        "relay_pursuit",
        "open_pursuit_round",
        "close_pursuit_round",
        "adopt_pursuit_proposal",
        "charge_pursuit",
        "resume_pursuit",
        "withdraw_pursuit",
        "get_pursuit",
        "list_pursuits",
    }
)
"""Spelled out rather than imported, so this side is independent.

A bounded context publishing tools adds them here, in the commit that
mounts it.
"""

_HEADERS = {"Accept": "application/json, text/event-stream", "Content-Type": "application/json"}


def _result(response_text: str) -> dict[str, Any]:
    """The JSON-RPC result carried in a server-sent-events response body."""
    for line in response_text.splitlines():
        if line.startswith("data: "):
            payload: dict[str, Any] = json.loads(line.removeprefix("data: "))
            return payload.get("result", {})
    pytest.fail(f"no SSE data frame in the response:\n{response_text[:400]}")


def test_the_mounted_mcp_endpoint_publishes_every_tool_a_client_needs() -> None:
    with TestClient(create_app(settings=Settings(environment="test"))) as client:
        opened = client.post(
            "/mcp/",
            headers=_HEADERS,
            json={
                "jsonrpc": "2.0",
                "id": 1,
                "method": "initialize",
                "params": {
                    "protocolVersion": "2025-06-18",
                    "capabilities": {},
                    "clientInfo": {"name": "contract-test", "version": "0"},
                },
            },
        )
        assert opened.status_code == 200, f"the MCP endpoint refused to open: {opened.text[:200]}"
        session = opened.headers.get("mcp-session-id")
        assert session, "the server opened no session, so the mount is not a live MCP endpoint"

        live = {**_HEADERS, "mcp-session-id": session}
        client.post(
            "/mcp/", headers=live, json={"jsonrpc": "2.0", "method": "notifications/initialized"}
        )
        listed = client.post(
            "/mcp/", headers=live, json={"jsonrpc": "2.0", "id": 2, "method": "tools/list"}
        )
        assert listed.status_code == 200

    published = frozenset(tool["name"] for tool in _result(listed.text)["tools"])
    assert published == TOOLS_A_CLIENT_SHOULD_SEE, (
        "The mounted MCP surface is not what a client should see.\n"
        f"  Missing:   {sorted(TOOLS_A_CLIENT_SHOULD_SEE - published)}\n"
        f"  Unexpected: {sorted(published - TOOLS_A_CLIENT_SHOULD_SEE)}\n"
        "A tool registered on a server that is never mounted, or mounted on a "
        "server the app does not serve, looks correct everywhere except here."
    )


def _open_session(client: TestClient) -> dict[str, str]:
    """Initialize an MCP session and return the headers that keep it."""
    opened = client.post(
        "/mcp/",
        headers=_HEADERS,
        json={
            "jsonrpc": "2.0",
            "id": 1,
            "method": "initialize",
            "params": {
                "protocolVersion": "2025-06-18",
                "capabilities": {},
                "clientInfo": {"name": "contract-test", "version": "0"},
            },
        },
    )
    assert opened.status_code == 200, f"the MCP endpoint refused to open: {opened.text[:200]}"
    session = opened.headers.get("mcp-session-id")
    assert session, "the server opened no session, so the mount is not a live MCP endpoint"
    live = {**_HEADERS, "mcp-session-id": session}
    client.post(
        "/mcp/", headers=live, json={"jsonrpc": "2.0", "method": "notifications/initialized"}
    )
    return live


def _call(client: TestClient, live: dict[str, str], tool: str, **arguments: Any) -> dict[str, Any]:
    """Invoke one tool and return its structured result.

    The third parameter is `tool` and not `name` because a tool argument
    called `name` is ordinary, and one that collides with this helper's
    own parameter cannot be passed at all. `define_operation` takes one. The
    name this helper is given is the tool's; the names after it are the
    tool's arguments, and nothing should have to spell one differently
    to get it through.
    """
    response = client.post(
        "/mcp/",
        headers=live,
        json={
            "jsonrpc": "2.0",
            "id": 99,
            "method": "tools/call",
            "params": {"name": tool, "arguments": arguments},
        },
    )
    assert response.status_code == 200, response.text[:300]
    result = _result(response.text)
    assert not result.get("isError"), f"{tool} failed: {result}"
    structured: dict[str, Any] = result["structuredContent"]
    return structured


def test_a_client_can_write_and_read_a_policy_over_the_mcp_surface() -> None:
    """Every Authority tool body executed, not just published.

    The read is what the ordering assertion is for. A set has no order,
    so the tool imposes one, and it imposes it in its own code rather
    than sharing the route's. Eight pairs, because a handful can come
    out of a set in sorted order by luck.

    The revoke at the end takes back a pair this walk granted, named
    rather than picked out of the response. The first version revoked
    whichever permission sorted last, which is the administrator's
    governing one about one time in eight, and the governance guard
    refuses that: a flake, not a failure, and the sort of test that gets
    re-run until it passes.

    A revoke tool wired to the grant handler, or one naming a pair the
    policy does not hold, fails on the count or on `isError` rather than
    passing quietly.
    """
    administrator = str(uuid4())
    governing = [
        {"principal_id": administrator, "command_name": name}
        for name in sorted(GOVERNING_COMMAND_NAMES)
    ]

    with TestClient(create_app(settings=Settings(environment="test"))) as client:
        live = _open_session(client)
        defined = _call(client, live, "define_policy", permissions=governing)
        policy_id = defined["policy_id"]
        granted = [str(uuid4()) for _ in range(8)]
        for principal_id in granted:
            _call(
                client,
                live,
                "grant_permission",
                policy_id=policy_id,
                principal_id=principal_id,
                command_name="RegisterActor",
            )
        read = _call(client, live, "get_policy", policy_id=policy_id)

        taken_back = {"principal_id": granted[0], "command_name": "RegisterActor"}
        _call(client, live, "revoke_permission", policy_id=policy_id, **taken_back)
        after = _call(client, live, "get_policy", policy_id=policy_id)

        _call(
            client,
            live,
            "grant_permission",
            policy_id=policy_id,
            principal_id=granted[0],
            command_name="RegisterDevice",
            beamline="19-bm",
        )
        scoped = _call(client, live, "get_policy", policy_id=policy_id)

    assert read["policy_id"] == policy_id
    keys = [(p["principal_id"], p["command_name"]) for p in read["permissions"]]
    assert keys == sorted(keys), "a set has no order, so the tool must impose one"
    assert len(keys) == len(governing) + 8
    held_back = {**taken_back, "beamline": None}
    assert held_back in read["permissions"]
    assert held_back not in after["permissions"]
    assert len(after["permissions"]) == len(keys) - 1
    assert {
        "principal_id": granted[0],
        "command_name": "RegisterDevice",
        "beamline": "19-bm",
    } in scoped["permissions"], "the tool dropped the place a grant covers"


def test_a_client_can_switch_an_actor_on_and_off_over_the_mcp_surface() -> None:
    """Every Access tool body executed, not just published.

    The switch is walked in both directions on purpose. Deactivate and
    reactivate take the same argument and hand back the same shape, so a
    bundle field wired to the wrong handler, or one registrar closure
    reused for both, serves them from one slice. That shows up here as
    the second call failing on `isError`, because the domain refuses
    deactivating an actor twice, and as `active` never coming back.

    `register_actor` takes no arguments and mints the id, so the id
    every later call uses had to come out of the first response. A tool
    that echoed an input instead of returning what the handler produced
    has nothing to echo.
    """
    with TestClient(create_app(settings=Settings(environment="test"))) as client:
        live = _open_session(client)
        actor_id = _call(client, live, "register_actor")["actor_id"]
        fresh = _call(client, live, "get_actor", actor_id=actor_id)
        _call(client, live, "deactivate_actor", actor_id=actor_id)
        switched_off = _call(client, live, "get_actor", actor_id=actor_id)
        _call(client, live, "reactivate_actor", actor_id=actor_id)
        switched_on = _call(client, live, "get_actor", actor_id=actor_id)

    assert fresh == {"actor_id": actor_id, "active": True}
    assert switched_off == {"actor_id": actor_id, "active": False}
    assert switched_on == {"actor_id": actor_id, "active": True}


def test_a_relay_starts_a_pursuit_over_mcp_and_the_read_names_who_approved_it(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The relay tool body executed, and its approver read back through the get tool.

    The ceiling is set in the environment because the pursuit context
    reads it there when the app is wired, and with none set every relayed
    pursuit is refused. The approver goes in as two flat arguments and
    comes back as one object, so a tool that crossed the two halves, or
    dropped the object on the read, fails on the comparison.
    """
    monkeypatch.setenv("RELAYED_PURSUIT_CEILING", '{"Rounds": 8}')
    with TestClient(create_app(settings=Settings(environment="test"))) as client:
        live = _open_session(client)
        relayed = _call(
            client,
            live,
            "relay_pursuit",
            goal="find the edge of the useful exposure range",
            beamline="2-bm",
            scopes=["2bmb:m1"],
            budget={"Rounds": 3},
            approver_issuer="chat:T0123",
            approver_subject="U0456",
        )
        read = _call(client, live, "get_pursuit", pursuit_id=relayed["pursuit_id"])

    assert read["approver"] == {"issuer": "chat:T0123", "subject": "U0456"}
    assert read["budget"] == {"Rounds": 3}


def test_a_client_can_write_and_read_an_operation_over_the_mcp_surface() -> None:
    """Every Execution tool body executed, not just published.

    The schema is what the read is checked on, and it is checked whole.
    A caller validating a request locally has to be validating against
    the same document this system will validate against, so a tool that
    rebuilt the schema from a parsed form, or dropped a keyword it did
    not recognise, would be handing out a contract nothing enforces.
    That shows up here as an inequality, not as a missing field.

    `define_operation` mints the id, so the id the read uses had to come out
    of the first response. A tool that echoed an input instead of
    returning what the handler produced has nothing to echo.
    """
    schema = {
        "$schema": "https://json-schema.org/draft/2020-12/schema",
        "type": "object",
        "properties": {"exposure_seconds": {"type": "number", "minimum": 0}},
        "required": ["exposure_seconds"],
    }

    with TestClient(create_app(settings=Settings(environment="test"))) as client:
        live = _open_session(client)
        defined = _call(client, live, "define_operation", name="count", parameters_schema=schema)
        operation_id = defined["operation_id"]
        read = _call(client, live, "get_operation", operation_id=operation_id)

        # A second operation under the same name, because that is allowed and
        # because a lookup returning one of two is the failure a caller
        # cannot see. Its schema differs, which is the whole reason the
        # two are separate operations rather than one.
        narrower = {**schema, "properties": {"exposure_seconds": {"type": "number", "minimum": 1}}}
        second = _call(client, live, "define_operation", name="count", parameters_schema=narrower)

        # The facility's word on the second one only, so the listing has to
        # carry each row's own answer rather than one for the name.
        declared = _call(
            client,
            live,
            "declare_operation_device_use",
            operation_id=second["operation_id"],
            drives_devices=False,
        )
        found = _call(client, live, "list_operations", name="count")

    assert read == {
        "operation_id": operation_id,
        "name": "count",
        "parameters_schema": schema,
        "status": "Active",
        "drives_devices": None,
        "place_parameters": None,
        "compute_place_parameters": None,
    }
    assert declared == {"operation_id": second["operation_id"], "drives_devices": False}
    assert {item["operation_id"]: item["drives_devices"] for item in found["items"]} == {
        operation_id: None,
        second["operation_id"]: False,
    }, "a declaration lands on its own operation, and an undeclared one reads as null"
    assert {item["operation_id"] for item in found["items"]} == {
        operation_id,
        second["operation_id"],
    }, (
        "a name lookup must return every operation written down under it; returning "
        "one of two would choose for the caller on an ordering nobody asked about"
    )
    assert found["next_cursor"] is None


def test_a_place_use_declared_over_mcp_reads_back_on_both_operation_reads() -> None:
    """The two lists differ on purpose, so a tool that swapped them, or wrote
    one for both, would read back wrong on one of the two reads."""
    schema = {
        "$schema": "https://json-schema.org/draft/2020-12/schema",
        "type": "object",
        "properties": {
            "path": {"type": "string"},
            "from": {"type": "string"},
            "to": {"type": "string"},
            "at": {"type": "string"},
        },
    }

    with TestClient(create_app(settings=Settings(environment="test"))) as client:
        live = _open_session(client)
        operation_id = _call(
            client, live, "define_operation", name="relay", parameters_schema=schema
        )["operation_id"]
        declared = _call(
            client,
            live,
            "declare_operation_place_use",
            operation_id=operation_id,
            place_parameters=["from", "to"],
            compute_place_parameters=["at"],
        )
        read = _call(client, live, "get_operation", operation_id=operation_id)
        (row,) = _call(client, live, "list_operations", name="relay")["items"]

    assert declared == {
        "operation_id": operation_id,
        "place_parameters": ["from", "to"],
        "compute_place_parameters": ["at"],
    }
    assert (read["place_parameters"], read["compute_place_parameters"]) == (["from", "to"], ["at"])
    assert (row["place_parameters"], row["compute_place_parameters"]) == (["from", "to"], ["at"])


def test_a_procedure_composed_over_mcp_reads_back_with_every_step_it_was_given() -> None:
    """Compose, read, list, over the tool surface only.

    The steps go out as a discriminated union and have to come back as
    one. A surface that flattened the two kinds to a common shape, or
    dropped the parameters of a run because a move has none,
    would hand a caller a routine that is not the one it composed. That
    shows up here as an inequality on the whole list.

    The run cites an operation defined in the same session, because a
    procedure citing an operation that does not exist is refused, which is the
    check that makes a procedure more than a list of strings.
    """
    schema = {
        "$schema": "https://json-schema.org/draft/2020-12/schema",
        "type": "object",
        "properties": {"exposure_seconds": {"type": "number", "minimum": 0}},
        "required": ["exposure_seconds"],
    }
    with TestClient(create_app(settings=Settings(environment="test"))) as client:
        live = _open_session(client)
        operation_id = _call(
            client, live, "define_operation", name="count", parameters_schema=schema
        )["operation_id"]
        steps = [
            {"kind": "set", "record": "2bmb:m1", "to": 12.5},
            {
                "kind": "run",
                "operation_id": operation_id,
                "parameters": {"exposure_seconds": 0.2},
                "scopes": ["2bmb:m1", "2bmb:det:"],
                "drives_no_device": False,
            },
        ]
        composed = _call(
            client, live, "define_procedure", name="tomography", beamline="2-bm", steps=steps
        )
        procedure_id = composed["procedure_id"]
        read = _call(client, live, "get_procedure", procedure_id=procedure_id)
        found = _call(client, live, "list_procedures", name="tomography")

        # Retiring rides along on this walk rather than booting the
        # application again: the procedure first, then the operation it runs.
        retired_procedure = _call(client, live, "retire_procedure", procedure_id=procedure_id)
        procedure_after = _call(client, live, "get_procedure", procedure_id=procedure_id)
        procedures_by_default = _call(client, live, "list_procedures", name="tomography")
        procedures_with_retired = _call(
            client, live, "list_procedures", name="tomography", include_retired=True
        )
        retired_operation = _call(client, live, "retire_operation", operation_id=operation_id)
        operation_after = _call(client, live, "get_operation", operation_id=operation_id)
        operations_by_default = _call(client, live, "list_operations", name="count")

    assert read["procedure_id"] == procedure_id
    assert read["name"] == "tomography"
    step_ids = [step.pop("step_id") for step in read["steps"]]
    assert read["steps"] == steps
    assert len(set(step_ids)) == 2, (
        "each step is named when it is composed, and an execution of this "
        "procedure cites one of these rather than a position in the list"
    )
    (listed,) = found["items"]
    assert listed["procedure_id"] == procedure_id
    assert listed["step_count"] == 2, (
        "a listing carries how long the routine is, because it drops the steps themselves"
    )
    assert listed["status"] == "Active"
    assert retired_procedure == {"procedure_id": procedure_id}
    assert retired_operation == {"operation_id": operation_id}
    assert (procedure_after["status"], operation_after["status"]) == ("Retired", "Retired"), (
        "each retirement tool must reach its own aggregate; a read still saying "
        "Active means a bundle field is wired to the wrong handler"
    )
    assert [step.pop("step_id") for step in procedure_after["steps"]] == step_ids, (
        "retiring is not editing, so an execution citing a step still reaches it"
    )
    assert procedure_after["steps"] == steps
    assert procedures_by_default["items"] == []
    assert [item["status"] for item in procedures_with_retired["items"]] == ["Retired"]
    assert operations_by_default["items"] == [], (
        "a listing answers what can still be cited, so a retired operation is left "
        "out unless it is asked for"
    )


def test_a_setup_defined_over_mcp_is_revised_read_and_listed_through_the_tools() -> None:
    """Every setup tool body executed, not just published.

    The revision is the part worth walking. Its tool hands back a number,
    the next revision names it, and the read tool takes one, so a tool that
    dropped the revision or read the wrong argument would hand back the
    latest values when an earlier revision was asked for, or refuse a
    revision made against the latest. Two revisions in turn show the
    second, and the first read carrying the latest axis shows the first.

    `define_setup` mints the id, so the id every later call uses had to
    come out of the first response. A tool that echoed an input instead of
    returning what the handler produced has nothing to echo.
    """
    process = {
        "$schema": "https://json-schema.org/draft/2020-12/schema",
        "type": "object",
        "properties": {"config": {"type": "string"}, "override": {"type": "object"}},
    }
    settings_schema = {
        "$schema": "https://json-schema.org/draft/2020-12/schema",
        "type": "object",
        "properties": {"rotation-axis": {"type": "number"}},
    }
    with TestClient(create_app(settings=Settings(environment="test"))) as client:
        live = _open_session(client)
        operation_id = _call(
            client, live, "define_operation", name="process", parameters_schema=process
        )["operation_id"]
        setup_id = _call(
            client,
            live,
            "define_setup",
            beamline="2-bm",
            operation_id=operation_id,
            name="tomo-default",
            settings={"rotation-axis": 1630.0},
            settings_schema=settings_schema,
        )["setup_id"]
        revised = _call(
            client,
            live,
            "revise_setup",
            setup_id=setup_id,
            expected_revision=1,
            settings={"rotation-axis": 1631.5},
            settings_schema=settings_schema,
        )
        again = _call(
            client,
            live,
            "revise_setup",
            setup_id=setup_id,
            expected_revision=revised["revision"],
            settings={"rotation-axis": 1632.0},
            settings_schema=settings_schema,
        )
        latest = _call(client, live, "get_setup", setup_id=setup_id)
        first = _call(client, live, "get_setup", setup_id=setup_id, revision=1)
        found = _call(
            client,
            live,
            "list_setups",
            beamline="2-bm",
            operation_id=operation_id,
            name="tomo-default",
        )

    assert revised == {"setup_id": setup_id, "revision": 2}
    assert again == {"setup_id": setup_id, "revision": 3}
    assert latest == {
        "setup_id": setup_id,
        "beamline": "2-bm",
        "operation_id": operation_id,
        "name": "tomo-default",
        "revision": 3,
        "settings": {"rotation-axis": 1632.0},
        "settings_schema": settings_schema,
    }
    assert (first["revision"], first["settings"]) == (1, {"rotation-axis": 1630.0}), (
        "an earlier revision reads back as it was written, not as the latest"
    )
    (row,) = found["items"]
    assert (row["setup_id"], row["revision"]) == (setup_id, 3)
    assert found["next_cursor"] is None


def _refused(client: TestClient, live: dict[str, str], tool: str, **arguments: Any) -> str:
    """Invoke one tool the domain is expected to refuse, and return what it said."""
    response = client.post(
        "/mcp/",
        headers=live,
        json={
            "jsonrpc": "2.0",
            "id": 98,
            "method": "tools/call",
            "params": {"name": tool, "arguments": arguments},
        },
    )
    assert response.status_code == 200, response.text[:300]
    result = _result(response.text)
    assert result.get("isError"), f"{tool} was expected to refuse and answered: {result}"
    return " ".join(part.get("text", "") for part in result.get("content", []))


def test_an_execution_read_over_mcp_names_the_setup_each_step_was_pinned_to() -> None:
    """The read tool builds its own output model rather than sharing the
    route's, so a field the route carries can still be missing here.

    The procedure is defined once without its setup, which the tool
    refuses naming it, and again once the setup exists. The set takes no
    setup and reads null; the run reads the setup and the revision
    dispatch pinned.
    """
    process = {
        "$schema": "https://json-schema.org/draft/2020-12/schema",
        "type": "object",
        "properties": {"config": {"type": "string"}, "override": {"type": "object"}},
    }
    steps: list[dict[str, Any]] = [
        {"kind": "set", "record": "2bmb:m1", "to": 0.0},
        {
            "kind": "run",
            "parameters": {"config": "tomo-default"},
            "scopes": [],
            "drives_no_device": True,
        },
    ]
    with TestClient(create_app(settings=Settings(environment="test"))) as client:
        live = _open_session(client)
        operation_id = _call(
            client, live, "define_operation", name="process", parameters_schema=process
        )["operation_id"]
        steps[1]["operation_id"] = operation_id
        refusal = _refused(
            client, live, "define_procedure", name="reconstruct", beamline="2-bm", steps=steps
        )
        setup_id = _call(
            client,
            live,
            "define_setup",
            beamline="2-bm",
            operation_id=operation_id,
            name="tomo-default",
            settings={"binning": 2},
            settings_schema={
                "$schema": "https://json-schema.org/draft/2020-12/schema",
                "type": "object",
                "properties": {"binning": {"type": "integer"}},
            },
        )["setup_id"]
        procedure_id = _call(
            client, live, "define_procedure", name="reconstruct", beamline="2-bm", steps=steps
        )["procedure_id"]
        execution_id = _call(client, live, "dispatch_execution", procedure_id=procedure_id)[
            "execution_id"
        ]
        read = _call(client, live, "get_execution", execution_id=execution_id)

    assert "tomo-default" in refusal
    assert [step["setup"] for step in read["steps"]] == [
        None,
        {"setup_id": setup_id, "revision": 1},
    ]


def test_a_client_can_dispatch_and_follow_an_execution_over_the_mcp_surface() -> None:
    """The remaining Execution tool bodies executed, not just published.

    The walk goes operation, procedure, execution, because each needs the one
    before it and none of them can be faked: those are the cross-aggregate
    reads exercised here through two surfaces rather than through a
    handler call.

    The step list goes in as a list of dictionaries with a discriminator
    and comes back as rendered sentences. The route parses that union
    from a request model and the tool does not, so a tool wired to the
    route's shape would fail to accept the argument at all.
    """
    schema = {
        "$schema": "https://json-schema.org/draft/2020-12/schema",
        "type": "object",
        "properties": {"exposure_seconds": {"type": "number", "minimum": 0}},
        "required": ["exposure_seconds"],
    }

    with TestClient(create_app(settings=Settings(environment="test"))) as client:
        live = _open_session(client)
        operation_id = _call(
            client, live, "define_operation", name="count", parameters_schema=schema
        )["operation_id"]

        # Custody rides along on this walk rather than booting the
        # application again. A dataset names the step that produced it, so
        # it needs a dispatched execution rather than a run, and the
        # cheapest real one is a procedure of a single run. The
        # cross-context read is exercised here through two surfaces rather
        # than through a handler call, the same way the operation read above is.
        # Custody rides along on this walk rather than booting the
        # application again. A dataset names the step that produced it, so
        # it needs a dispatched execution rather than a run, and the
        # cheapest real one is a procedure of a single run. The
        # cross-context read is exercised here through two surfaces rather
        # than through a handler call, the same way the operation read above is.
        held_procedure = _call(
            client,
            live,
            "define_procedure",
            name="one_scan",
            beamline="2-bm",
            steps=[
                {
                    "kind": "run",
                    "operation_id": operation_id,
                    "parameters": {"exposure_seconds": 0.1},
                    "scopes": ["2bmb:det:"],
                }
            ],
        )["procedure_id"]
        held_execution = _call(client, live, "dispatch_execution", procedure_id=held_procedure)[
            "execution_id"
        ]
        produced_by = _call(client, live, "get_execution", execution_id=held_execution)["steps"][0][
            "step_id"
        ]
        registered = _call(
            client,
            live,
            "register_dataset",
            execution_id=held_execution,
            step_id=produced_by,
            external_ref_scheme="tiled-node-path",
            external_ref_value="raw/uid-completing",
        )
        dataset_id = registered["dataset_id"]

        # A second address on the same data, then its removal, so the
        # read below sees the genesis address alone and the two writing
        # tools have each run their body rather than only been listed.
        _call(
            client,
            live,
            "register_dataset_address",
            dataset_id=dataset_id,
            external_ref_scheme="gpfs-file",
            external_ref_value="/central/raw/uid-completing.h5",
        )
        _call(
            client,
            live,
            "withdraw_dataset_address",
            dataset_id=dataset_id,
            external_ref_scheme="gpfs-file",
            external_ref_value="/central/raw/uid-completing.h5",
        )

        # What is inside the copy that is left, described against the
        # genesis address because the one above has just been withdrawn.
        # Two entries and only one of them measured, which is the shape
        # a reader gets from a store that serves structure for some of
        # what it holds and not all of it.
        _call(
            client,
            live,
            "register_dataset_manifest",
            dataset_id=dataset_id,
            external_ref_scheme="tiled-node-path",
            external_ref_value="raw/uid-completing",
            convention="dxchange",
            entries=[
                {
                    "path": "/exchange/data",
                    "shape": [1800, 2048, 2048],
                    "dtype": "uint16",
                    "role": "projections",
                },
                {"path": "/measurement/sample"},
            ],
        )

        # And what somebody made of those shapes, which is the one layer
        # of this that no store anywhere answers for. The counts are the
        # evidence and not a measurement: 1800 projections were expected
        # and 1800 arrived, which the manifest above is where it read.
        _call(
            client,
            live,
            "record_dataset_finding",
            dataset_id=dataset_id,
            judgement="projections-complete",
            expected=1800,
            arrived=1800,
        )

        held = _call(client, live, "get_dataset", dataset_id=dataset_id)
        produced = _call(client, live, "list_datasets", step_id=produced_by)

        # The other direction, on the same step: what this execution
        # produced and nothing recorded. Nothing, because the step above
        # was never reported and so named no run, which is the answer
        # that proves the tool reads the two halves together rather than
        # listing every step it can see.
        gaps = _call(client, live, "list_steps_without_datasets", beamline="2-bm")

        # Counsel rides along for the same reason Custody does, and it
        # closes the loop the other two halves of this walk opened: a
        # proposal of the same operation, and the run that took it.
        # The step is the one Custody just registered data against, which
        # is the shape the model asserts: one run ran the operation,
        # produced the data, and answered the advice. The proposer is
        # what only this surface can show, because no request field
        # carries one.
        proposed = _call(client, live, "make_proposal", operation_id=operation_id, parameters={})
        proposal_id = proposed["proposal_id"]
        open_proposal = _call(client, live, "get_proposal", proposal_id=proposal_id)
        _call(
            client,
            live,
            "take_proposal",
            proposal_id=proposal_id,
            execution_id=held_execution,
            step_id=produced_by,
        )
        advised = _call(client, live, "get_proposal", proposal_id=proposal_id)

        # The read that needs no id, and the one the context exists for.
        # Asked after the take, so the answer has to come from a row that
        # moved rather than from one that was only ever inserted.
        still_open = _call(client, live, "list_proposals", is_open=True)
        acted_on = _call(client, live, "list_proposals", is_open=False)

        # The inquiry leg closes the loop the other way round. Counsel's
        # other aggregate records somebody asking a thinker about an
        # execution, and the Propose arm of the answer names the proposal
        # that came out of it, so this leg reuses the execution the
        # Custody leg dispatched and the proposal the leg above made.
        #
        # Two inquiries, because one cannot show the filter moving. The
        # first walks the whole lifecycle; the second is answered without
        # ever being claimed, which is the state the read side derives
        # differently from the write side and the one a single walk would
        # miss.
        asked = _call(
            client,
            live,
            "make_inquiry",
            execution_id=held_execution,
            objective="is one scan enough to see the edge",
        )
        inquiry_id = asked["inquiry_id"]
        while_unanswered = _call(client, live, "get_inquiry", inquiry_id=inquiry_id)
        waiting = _call(client, live, "list_inquiries", status="Open")
        _call(client, live, "claim_inquiry", inquiry_id=inquiry_id)
        being_thought_about = _call(client, live, "list_inquiries", status="Claimed")
        _call(
            client,
            live,
            "answer_inquiry",
            inquiry_id=inquiry_id,
            conclusion="Propose",
            observed_step_count=1,
            execution_ended=False,
            proposal_id=proposal_id,
        )
        concluded = _call(client, live, "get_inquiry", inquiry_id=inquiry_id)

        # Adoption is the loop closing. The Propose answer above put a run
        # forward; this takes it, composes a one-step procedure for it and
        # dispatches an execution that something will walk. It is the only
        # tool in this file that commits a beamline to anything, and the
        # only one whose three writes span two contexts in one transaction.
        # Its own proposal, because the one above is already taken. That
        # is the pair worth seeing side by side: one proposal closed by a
        # report of something that ran elsewhere, one closed by this
        # system deciding to run it.
        to_adopt = _call(client, live, "make_proposal", operation_id=operation_id, parameters={})[
            "proposal_id"
        ]
        adopted = _call(
            client,
            live,
            "adopt_proposal",
            proposal_id=to_adopt,
            beamline="2-bm",
            scopes=["2bmb:det:"],
        )
        adopted_execution = _call(
            client, live, "get_execution", execution_id=adopted["execution_id"]
        )
        after_adoption = _call(client, live, "get_proposal", proposal_id=to_adopt)

        # A plan is the same loop with several runs, and each operation it
        # cites says whether its runs drive devices, because a plan citing
        # one nobody declared is refused when it is adopted. A collection
        # here and a transfer somewhere else, adopted with one bound.
        collect = _call(client, live, "define_operation", name="collect", parameters_schema=schema)[
            "operation_id"
        ]
        transfer = _call(
            client,
            live,
            "define_operation",
            name="transfer",
            parameters_schema={"$schema": "https://json-schema.org/draft/2020-12/schema"},
        )["operation_id"]
        _call(
            client, live, "declare_operation_device_use", operation_id=collect, drives_devices=True
        )
        _call(
            client,
            live,
            "declare_operation_device_use",
            operation_id=transfer,
            drives_devices=False,
        )
        planned = _call(
            client,
            live,
            "propose_plan",
            runs=[
                {"operation_id": collect, "parameters": {"exposure_seconds": 0.1}},
                {"operation_id": transfer, "parameters": {}},
            ],
        )
        plan_while_open = _call(client, live, "get_proposal", proposal_id=planned["proposal_id"])
        plan_adopted = _call(
            client,
            live,
            "adopt_proposal",
            proposal_id=planned["proposal_id"],
            beamline="2-bm",
            scopes=["2bmb:det:"],
        )
        plan_procedure = _call(
            client,
            live,
            "get_procedure",
            procedure_id=_call(
                client, live, "get_execution", execution_id=plan_adopted["execution_id"]
            )["procedure_id"],
        )

        straight_to_an_answer = _call(
            client,
            live,
            "make_inquiry",
            execution_id=held_execution,
            objective="should anything run at all",
        )["inquiry_id"]
        _call(
            client,
            live,
            "answer_inquiry",
            inquiry_id=straight_to_an_answer,
            conclusion="Abstain",
            observed_step_count=0,
            execution_ended=False,
        )
        unclaimed_answer = _call(client, live, "get_inquiry", inquiry_id=straight_to_an_answer)

        # Equipment rides along too, and unlike the three legs above it
        # borrows nothing from them: a device is not tied to a run, so
        # this is the one context here whose execution could stand alone. It
        # is on this walk anyway, because each test in this file boots
        # the application and an execution of its own would double that for no
        # coverage.
        #
        # The order is the order an adapter works in. It holds an address
        # and no id, so it resolves first and reports afterwards, and the
        # resolution is the step that makes every later call possible.
        enrolled = _call(
            client,
            live,
            "register_device",
            external_ref_scheme="epics-prefix",
            external_ref_value="2bmb:m1",
            name="sample x translation",
            beamline="2-bm",
            group="sample-stack",
        )
        device_id = enrolled["device_id"]
        resolved = _call(
            client,
            live,
            "list_devices",
            external_ref_scheme="epics-prefix",
            external_ref_value="2bmb:m1",
        )
        _call(client, live, "fault_device", device_id=device_id)
        while_faulted = _call(client, live, "get_device", device_id=device_id)["status"]
        _call(client, live, "recover_device", device_id=device_id)
        after_recovery = _call(client, live, "get_device", device_id=device_id)["status"]
        _call(client, live, "retire_device", device_id=device_id)
        after_retirement = _call(client, live, "get_device", device_id=device_id)["status"]

        # The execution leg. An execution now cites a procedure, so this borrows the
        # one composed earlier on this same execution of the surface rather
        # than standing alone.
        #
        # Three steps and only two reported, then an ending. That is the
        # shape a driver killed mid-procedure leaves behind, and it is
        # the one case the write side has to accept rather than refuse.
        walk_procedure = _call(
            client,
            live,
            "define_procedure",
            name="align_then_scan",
            beamline="2-bm",
            steps=[
                {"kind": "set", "record": "2bmb:m1", "to": 0.0},
                {"kind": "set", "record": "2bmb:m2", "to": 5.0},
                {"kind": "set", "record": "2bmb:m3", "to": 1.0},
            ],
        )["procedure_id"]
        dispatched = _call(client, live, "dispatch_execution", procedure_id=walk_procedure)
        execution_id = dispatched["execution_id"]
        claimed = _call(client, live, "claim_execution", execution_id=execution_id)
        stepped = [
            _call(client, live, "report_step", execution_id=execution_id, index=0, outcome="Done"),
            _call(
                client,
                live,
                "report_step",
                execution_id=execution_id,
                index=1,
                outcome="Done",
                engine_reference="uid-from-the-engine",
            ),
        ]
        # The engine's own account of the step that opened a run, which
        # reaches this system from a different client than the driver.
        running = _call(client, live, "get_execution", execution_id=execution_id)["steps"][1][
            "step_id"
        ]
        _call(
            client,
            live,
            "report_step_run",
            execution_id=execution_id,
            step_id=running,
            reported="Started",
            engine_reference="uid-from-the-engine",
        )
        _call(
            client,
            live,
            "report_step_run",
            execution_id=execution_id,
            step_id=running,
            reported="Failed",
        )
        midway = _call(client, live, "get_execution", execution_id=execution_id)
        closed = _call(client, live, "end_execution", execution_id=execution_id)
        after_closing = _call(client, live, "get_execution", execution_id=execution_id)

        # The read that needs no execution id: someone asking how a routine
        # went, every time it was run.
        recovered = _call(client, live, "list_executions", procedure_id=walk_procedure)

        # A second traversal of the same routine, whose first step hands its
        # work off. It parks rather than ends, a watcher's ending for that
        # step makes it ready, and a claim takes it back. After the listing
        # above, which counts the traversals of this procedure.
        second = _call(client, live, "dispatch_execution", procedure_id=walk_procedure)[
            "execution_id"
        ]
        _call(client, live, "claim_execution", execution_id=second)
        _call(
            client,
            live,
            "report_step",
            execution_id=second,
            index=0,
            outcome="HandedOff",
            engine_reference="task-still-moving",
        )
        parked = _call(client, live, "park_execution", execution_id=second)
        while_parked = _call(client, live, "get_execution", execution_id=second)
        handed_off = while_parked["steps"][0]["step_id"]
        cancelling = _call(
            client,
            live,
            "request_execution_cancellation",
            execution_id=second,
            step_id=handed_off,
        )
        once_asked = _call(client, live, "get_execution", execution_id=second)
        for reported in ("Started", "Completed"):
            _call(
                client,
                live,
                "report_step_run",
                execution_id=second,
                step_id=handed_off,
                reported=reported,
                engine_reference="task-still-moving",
            )
        once_ready = _call(client, live, "get_execution", execution_id=second)
        _call(client, live, "claim_execution", execution_id=second)
        taken_back = _call(client, live, "get_execution", execution_id=second)

        # The pursuit leg, last because it is the only one that borrows from
        # every leg before it. A pursuit authorizes work toward a goal and
        # then asks what should run next given an execution, so it needs one
        # that has already been through the walk above.
        #
        # The budget names two dimensions on purpose. One would run whatever
        # the mapping does with a single key, and the whole reason a budget
        # is a mapping is that a deployment picks more than one.
        authorized = _call(
            client,
            live,
            "start_pursuit",
            goal="find the edge of the useful exposure range",
            beamline="2-bm",
            scopes=["2bmb:m1", "2bmb:det"],
            budget={"Rounds": 8, "Tokens": 400000},
            places=["2-bm"],
            compute_places=["alcf"],
        )
        pursuit_id = authorized["pursuit_id"]
        while_running = _call(client, live, "get_pursuit", pursuit_id=pursuit_id)

        # One turn of the loop. The question is the pursuit's own goal, so
        # nothing is phrased here, and what comes back is an inquiry a
        # thinker would claim.
        turned = _call(
            client,
            live,
            "open_pursuit_round",
            pursuit_id=pursuit_id,
            execution_id=execution_id,
        )
        asked_about = _call(client, live, "get_inquiry", inquiry_id=turned["inquiry_id"])

        # A thinker answers, and the round is closed on what it said. This
        # arm is the four-stream one: the proposal is adopted at the
        # pursuit's own beamline and scopes, a procedure is composed, an
        # execution is dispatched, and the round advances, all in one
        # append. Nothing in the closing call names a beamline, which is
        # the whole point of the pursuit having been authorized.
        # A round closes only on runs whose places the pursuit can read, so
        # the operation says its runs name none before anything proposes it.
        _call(
            client,
            live,
            "declare_operation_place_use",
            operation_id=operation_id,
            place_parameters=[],
            compute_place_parameters=[],
        )
        _call(client, live, "claim_inquiry", inquiry_id=turned["inquiry_id"])
        next_run = _call(client, live, "make_proposal", operation_id=operation_id, parameters={})
        _call(
            client,
            live,
            "answer_inquiry",
            inquiry_id=turned["inquiry_id"],
            conclusion="Propose",
            observed_step_count=2,
            execution_ended=True,
            proposal_id=next_run["proposal_id"],
        )
        advanced = _call(client, live, "close_pursuit_round", pursuit_id=pursuit_id, round_index=0)

        # A second turn, about the execution the first one dispatched,
        # which is the loop actually closing. This thinker has nothing to
        # go on, so the round stalls and the pursuit holds until somebody
        # puts it back to work.
        again = _call(
            client,
            live,
            "open_pursuit_round",
            pursuit_id=pursuit_id,
            execution_id=advanced["dispatched_id"],
        )
        _call(client, live, "claim_inquiry", inquiry_id=again["inquiry_id"])
        _call(
            client,
            live,
            "answer_inquiry",
            inquiry_id=again["inquiry_id"],
            conclusion="Abstain",
            observed_step_count=0,
            execution_ended=False,
            grounds="no-new-data",
        )
        answered_again = _call(client, live, "get_inquiry", inquiry_id=again["inquiry_id"])
        stalled = _call(client, live, "close_pursuit_round", pursuit_id=pursuit_id, round_index=1)
        while_held = _call(client, live, "get_pursuit", pursuit_id=pursuit_id)
        _call(client, live, "resume_pursuit", pursuit_id=pursuit_id)
        after_resuming = _call(client, live, "get_pursuit", pursuit_id=pursuit_id)

        # Work started on the pursuit's authority without a round, the way an
        # agent adopts a proposal it made itself. The call names no beamline
        # and no devices: both are the pursuit's.
        own_run = _call(client, live, "make_proposal", operation_id=operation_id, parameters={})
        adopted_under = _call(
            client,
            live,
            "adopt_pursuit_proposal",
            pursuit_id=pursuit_id,
            proposal_id=own_run["proposal_id"],
        )
        after_adopting = _call(client, live, "get_pursuit", pursuit_id=pursuit_id)

        # The question somebody standing at a beamline asks: what is
        # authorized to dispatch work here.
        authorized_here = _call(client, live, "list_pursuits", beamline="2-bm", status="Running")

        # The thinker's question: which loop put the question it is answering.
        asked_by = _call(client, live, "list_pursuits", inquiry_id=again["inquiry_id"])
        asked_by_nobody = _call(client, live, "list_pursuits", inquiry_id=str(uuid4()))

        # The half of the budget nothing here can measure. A thinker charges
        # what it spent, and the answer is where the budget now stands.
        charged = _call(
            client,
            live,
            "charge_pursuit",
            pursuit_id=pursuit_id,
            dimension="Tokens",
            amount=12500,
        )
        charged_again = _call(
            client,
            live,
            "charge_pursuit",
            pursuit_id=pursuit_id,
            dimension="Tokens",
            amount=500,
        )

        # Spending what is left of the token budget. The pursuit still reads
        # Running, and the read names the dimension that ran out.
        _call(
            client,
            live,
            "charge_pursuit",
            pursuit_id=pursuit_id,
            dimension="Tokens",
            amount=387000,
        )
        run_out = _call(client, live, "get_pursuit", pursuit_id=pursuit_id)

        _call(client, live, "withdraw_pursuit", pursuit_id=pursuit_id)
        after_withdrawal = _call(client, live, "get_pursuit", pursuit_id=pursuit_id)

    assert stepped == [
        {"execution_id": execution_id, "index": 0},
        {"execution_id": execution_id, "index": 1},
    ], (
        "each step tool echoes the execution and the index it reported, because an "
        "index alone names nothing"
    )
    assert [step["outcome"] for step in midway["steps"]] == ["Done", "Done", None], (
        "a step nothing has reported reads as null rather than as skipped; "
        "skipped means the execution passed it over, null means nothing was said"
    )
    assert midway["steps"][1]["engine_reference"] == "uid-from-the-engine", (
        "the engine's name for the run a step opened is the only join between "
        "an execution and what an engine recorded"
    )
    assert (midway["steps"][1]["outcome"], midway["steps"][1]["engine_state"]) == (
        "Done",
        "Failed",
    ), (
        "two observers of one step, kept apart. The driver's call returned and "
        "the engine says the run broke, and collapsing those would make this "
        "system pick a winner between two claims it cannot check"
    )
    assert midway["steps"][0]["engine_state"] is None, (
        "a move opens no run, so there is nothing for an engine to report"
    )
    assert (midway["status"], after_closing["status"]) == ("Running", "Ended"), (
        "an execution with a step reported is running whatever else is true of it, "
        "and ending is the only terminal"
    )
    assert claimed == {"execution_id": execution_id}, (
        "claiming a dispatch is what says something took the work up, and a "
        "dispatch nothing ever claimed is the failure the status exists for"
    )
    assert [item["execution_id"] for item in recovered["items"]] == [execution_id], (
        "listing by procedure must find every execution dispatched for it, which "
        "is how anyone asks how a routine has been going"
    )
    assert (
        recovered["items"][0]["reported_count"],
        recovered["items"][0]["step_count"],
    ) == (2, 3), (
        "a summary has to show the gap a closed execution left rather than close "
        "it, because that gap is what an abandoned execution looks like"
    )
    assert closed == {"execution_id": execution_id}, (
        "an execution with a step still unreported must still close; refusing that "
        "would leave the executions that most need closing as the ones that cannot"
    )
    assert parked == {"execution_id": second}, (
        "parking echoes the execution it parked, as every transition tool does"
    )
    assert (while_parked["status"], once_ready["status"], taken_back["status"]) == (
        "Parked",
        "Ready",
        "Claimed",
    ), (
        "a walk that stops at handed-off work waits rather than ends, becomes ready "
        "on the watcher's ending for that step, and is taken back by a claim"
    )
    assert cancelling == {"execution_id": second, "step_id": handed_off}
    assert (once_asked["status"], once_asked["steps"][0]["cancel_requested"]) == (
        "Parked",
        True,
    ), (
        "a request to cancel marks the step it names and leaves the execution parked, "
        "because asking is not stopping and the work's engine has not reported yet"
    )
    assert [step["outcome"] for step in while_parked["steps"]] == ["HandedOff", None, None], (
        "the steps after a parked step carry no outcome, because nothing has reached "
        "them yet, where an ending would have had them reported skipped"
    )
    assert [item["proposal_id"] for item in acted_on["items"]] == [proposal_id], (
        "a proposal a run took has to leave the open side and appear on the "
        "other, which is the one thing a single-event summary cannot show"
    )
    assert proposal_id not in {item["proposal_id"] for item in still_open["items"]}
    assert (open_proposal["execution_id"], open_proposal["step_id"]) == (None, None)
    assert open_proposal["actor_id"], (
        "a proposal records who advised, and nothing in the request says who "
        "that is, so a dropped principal is only visible on a read"
    )
    assert (advised["execution_id"], advised["step_id"]) == (held_execution, produced_by), (
        "taking a proposal is the join this context exists for, and the read "
        "is where a caller sees that anything came of its advice"
    )
    assert (
        while_unanswered["status"],
        while_unanswered["conclusion"],
        while_unanswered["observed_step_count"],
    ) == ("Open", None, None), (
        "a question nothing has answered carries no conclusion and no observation "
        "boundary, and the three nulls are what say so"
    )
    assert while_unanswered["execution_step_count"] == 1, (
        "how much there was to see is known when the question is put, because the "
        "handler reads it off the execution rather than believing the caller"
    )
    assert while_unanswered["actor_id"], (
        "an inquiry records who asked, and nothing in the request says who "
        "that is, so a dropped principal is only visible on a read"
    )
    assert inquiry_id in {item["inquiry_id"] for item in waiting["items"]}
    assert [item["inquiry_id"] for item in being_thought_about["items"]] == [inquiry_id], (
        "a claimed inquiry has to leave the open side and appear on the middle one, "
        "which is the state a two-valued filter could not show at all"
    )
    assert (
        concluded["status"],
        concluded["conclusion"],
        concluded["proposal_id"],
    ) == ("Answered", "Propose", proposal_id), (
        "the Propose arm is the one that names a proposal, and the join from a "
        "question to the advice it produced is what this aggregate adds"
    )
    assert (concluded["observed_step_count"], concluded["execution_ended"]) == (1, False), (
        "the observation boundary survives the round trip, because a conclusion "
        "nobody can weigh is the thing recording it was meant to prevent"
    )
    assert unclaimed_answer["status"] == "Answered", (
        "claiming is not a gate on answering, so an inquiry answered straight from "
        "open is answered rather than stuck"
    )
    assert adopted["proposal_id"] == to_adopt, (
        "the tool echoes the proposal it was given beside the execution it made, "
        "because one bare id reads as ambiguous to a caller holding both"
    )
    assert adopted_execution["status"] == "Dispatched", (
        "an adopted proposal becomes an execution waiting to be taken up, which "
        "is how it reaches a conductor without the conductor knowing what a "
        "proposal is"
    )
    assert [step["describes"] for step in adopted_execution["steps"]] == [
        f"run {operation_id} over 2bmb:det:"
    ], (
        "one proposal is one run of one operation, so the procedure composed for it "
        "has exactly one step, running that operation over the devices the adoption "
        "declared"
    )
    assert (after_adoption["execution_id"], after_adoption["step_id"]) == (
        adopted_execution["execution_id"],
        adopted_execution["steps"][0]["step_id"],
    ), (
        "the proposal points at the run that was composed for it, which "
        "is the join this context exists to hold, written in the same "
        "transaction that created the step"
    )
    assert (plan_while_open["operation_id"], plan_while_open["parameters"]) == (None, None), (
        "a plan of several runs proposes no one operation, so the fields a proposal of "
        "one run fills come back null rather than naming the first run"
    )
    assert plan_while_open["runs"] == [
        {"operation_id": collect, "parameters": {"exposure_seconds": 0.1}},
        {"operation_id": transfer, "parameters": {}},
    ]
    assert plan_procedure["name"] == "collect, transfer"
    assert [
        (step["operation_id"], step["scopes"], step["drives_no_device"])
        for step in plan_procedure["steps"]
    ] == [(collect, ["2bmb:det:"], False), (transfer, [], True)], (
        "one procedure, one run step per run in order, and the transfer claims no "
        "devices because its operation is declared to drive none"
    )
    assert unclaimed_answer["proposal_id"] is None, (
        "only Propose names a proposal, and the other three arms have to come back "
        "with the field empty rather than with somebody else's"
    )
    assert [item["device_id"] for item in resolved["items"]] == [device_id], (
        "resolving an address to an id is the first call any adapter makes, "
        "because ids are minted here and a reporter holds only the address"
    )
    assert (while_faulted, after_recovery, after_retirement) == (
        "Faulted",
        "Available",
        "Retired",
    ), (
        "each transition tool must reach its own status; two matching means "
        "two bundle fields are wired to one handler, and recovery returning "
        "to Available is the one edge on this machine that points backwards"
    )
    assert asked_about["objective"] == "find the edge of the useful exposure range", (
        "the question a round puts is the pursuit's own goal, so a caller cannot "
        "ask something the person who authorized the pursuit did not"
    )
    assert asked_about["execution_id"] == execution_id
    assert (asked_about["grounds"], answered_again["grounds"]) == (None, "no-new-data"), (
        "an inquiry reads back the word its thinker named, and none before it is answered"
    )
    assert (charged["total"], charged_again["total"]) == (12500, 13000), (
        "charges add to what a pursuit has spent rather than replacing it, so a "
        "reporter can send what one turn cost without reading the record first"
    )
    assert advanced["outcome"] == "Advanced"
    assert advanced["dispatched_id"], (
        "the advancing arm dispatches a run, and the id is what a driver watches next"
    )
    assert (stalled["outcome"], while_held["status"]) == ("Stalled", "Held"), (
        "a thinker with nothing to go on holds the loop rather than ending it, "
        "because more data may land and the authorization is still good"
    )
    assert (while_held["held_for"], while_held["held_because"]) == ("Stalled", "no-new-data"), (
        "a held pursuit says why it is waiting, the outcome from its own round and "
        "the word from the inquiry that round put"
    )
    assert after_resuming["status"] == "Running"
    assert after_resuming["held_because"] is None
    assert after_adopting["adoptions"] == [
        {"proposal_id": own_run["proposal_id"], "dispatched_id": adopted_under["execution_id"]}
    ], "an adoption under a pursuit is on the pursuit's record, citing the work it became"
    assert (after_adopting["spent"]["Executions"], after_adopting["spent"]["Rounds"]) == (2, 2), (
        "the adoption counts as an execution beside the advancing round's and opens no round"
    )
    assert [item["pursuit_id"] for item in authorized_here["items"]] == [pursuit_id], (
        "narrowing by beamline and status is the question an operator asks, and "
        "the answer has to be the loops that may run there rather than all of them"
    )
    assert [item["pursuit_id"] for item in asked_by["items"]] == [pursuit_id], (
        "a question a round put finds the pursuit that put it, since an inquiry "
        "cannot name its pursuit itself"
    )
    assert asked_by_nobody["items"] == [], (
        "a question no round put finds no pursuit, rather than the newest one"
    )
    assert while_running["status"] == "Running"
    assert while_running["budget"] == {"Rounds": 8, "Tokens": 400000}, (
        "a budget comes back keyed by dimension and spelled as it went in, because "
        "the caller that set it is the one who has to check it was understood"
    )
    assert while_running["scopes"] == ["2bmb:m1", "2bmb:det"]
    assert (while_running["places"], while_running["compute_places"]) == (["2-bm"], ["alcf"])
    assert (after_withdrawal["status"], after_withdrawal["stopped_by"] is not None) == (
        "Stopped",
        True,
    ), (
        "withdrawing names who did it, because an authorization ended by nobody "
        "is the one thing this record must never read as"
    )
    assert (after_withdrawal["spent"]["Rounds"], after_withdrawal["spent"]["Tokens"]) == (
        2,
        400000,
    ), (
        "the read says what the loop has spent, counted rounds and charged tokens "
        "alike, because an agent deciding whether to go on has no other way to see it"
    )
    assert while_running["exhausted_by"] is None
    assert (run_out["status"], run_out["exhausted_by"]) == ("Running", "Tokens"), (
        "running out is worked out rather than recorded, so the pursuit still reads "
        "Running and the read is what names the dimension that ran out"
    )
    assert [item["dataset_id"] for item in produced["items"]] == [dataset_id]
    assert gaps["items"] == [], (
        "the step this walk registered data against was never reported, so it "
        "named no run, and a gap listing that showed it would be counting every "
        "step a facility ever dispatched rather than the runs that produced data"
    )
    described = held.pop("description")
    assert held == {
        "dataset_id": dataset_id,
        "execution_id": held_execution,
        "step_id": produced_by,
        "external_refs": [{"scheme": "tiled-node-path", "value": "raw/uid-completing"}],
    }
    assert described["described_at"], "a description is as of a moment, so it carries one"
    del described["described_at"]
    assert described == {
        "external_ref": {"scheme": "tiled-node-path", "value": "raw/uid-completing"},
        "convention": "dxchange",
        "entries": [
            {
                "path": "/exchange/data",
                "extent": {"shape": [1800, 2048, 2048], "capacity": None, "dtype": "uint16"},
                "role": "projections",
            },
            {"path": "/measurement/sample", "extent": None, "role": None},
        ],
    }, (
        "an entry nobody measured comes back with no extent and an entry nobody "
        "named comes back with no role, and both absences have to survive the "
        "round trip or a reader cannot tell them from a zero"
    )


def _tools_a_walk_calls() -> frozenset[str]:
    """Tool names passed to `_call` inside a test in this file.

    Parsed rather than grepped. The first version searched the source
    text after the marker `def _call`, which this function also
    contains, so it split on its own body and found nothing. A file that
    reads itself has to be read as code, or the reader keeps matching
    the reader.
    """
    tree = ast.parse(Path(__file__).read_text(encoding="utf-8"))
    names: set[str] = set()
    for test in tree.body:
        if not isinstance(test, ast.FunctionDef) or not test.name.startswith("test_"):
            continue
        for node in ast.walk(test):
            if (
                isinstance(node, ast.Call)
                and isinstance(node.func, ast.Name)
                and node.func.id == "_call"
            ):
                names |= {
                    argument.value
                    for argument in node.args
                    if isinstance(argument, ast.Constant) and isinstance(argument.value, str)
                }
    return frozenset(names)


def test_the_call_scan_finds_the_walks_it_ranges_over() -> None:
    """Guard the parse: finding nothing would report every tool as missing.

    That is the louder of the two failures, so it would be noticed. This
    exists for the quieter one, where a change to `_call` leaves the
    scan finding some calls and silently skipping others.
    """
    found = _tools_a_walk_calls()
    assert len(found) >= 4, f"only {len(found)} tool calls found across every execution: {found}"


def test_every_published_tool_is_executed_by_a_walk_in_this_file() -> None:
    """The bar this file sets, checked rather than trusted.

    A tool added to `TOOLS_A_CLIENT_SHOULD_SEE` without a call added to
    an execution leaves a body nothing runs, and the listing test above goes
    green on it. The two sides are the pinned set and the calls actually
    written, which are different acts in different parts of the file.
    """
    missing = TOOLS_A_CLIENT_SHOULD_SEE - _tools_a_walk_calls()
    assert not missing, (
        f"Published tools no execution in this file calls: {sorted(missing)}. Listing a "
        "tool proves the mount; only calling it runs the body, which is a second "
        "copy of what the route does. Add it to an existing execution rather than a "
        "test of its own, because each test here boots the application."
    )
