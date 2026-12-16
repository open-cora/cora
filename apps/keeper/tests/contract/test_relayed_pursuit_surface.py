"""Starting a pursuit on a person's word over HTTP, through the real app.

The ceiling is read from the environment when the pursuit context is
wired, so each app here is built after the environment names one, and
the absence of one is walked as its own case: a deployment that sets no
ceiling refuses every relayed pursuit, and that refusal is a 403 rather
than a 500 only if somebody registered it.

Two refusals sit on two different codes on purpose. An approver shaped
like a name or an address is a malformed request, 400. A budget beyond
the ceiling is a well-formed request the caller may not make, 403, the
same answer a principal with no grant gets, because in both cases the
caller is known and is asking for more than it may stand in for.
"""

from typing import Any

import pytest
from fastapi.testclient import TestClient

from keeper.api.main import create_app
from keeper.infrastructure.settings import Settings

pytestmark = pytest.mark.contract

_BODY: dict[str, Any] = {
    "goal": "find the edge of the useful exposure range",
    "beamline": "2-bm",
    "scopes": ["2bmb:m1", "2bmb:det"],
    "budget": {"Rounds": 4, "ComputeSeconds": 3600},
    "approver": {"issuer": "chat:T0123", "subject": "U0456"},
}


def _client(monkeypatch: pytest.MonkeyPatch, ceiling: str | None) -> TestClient:
    if ceiling is None:
        monkeypatch.delenv("RELAYED_PURSUIT_CEILING", raising=False)
    else:
        monkeypatch.setenv("RELAYED_PURSUIT_CEILING", ceiling)
    return TestClient(create_app(settings=Settings(environment="test")))


@pytest.fixture
def client(monkeypatch: pytest.MonkeyPatch) -> TestClient:
    return _client(monkeypatch, '{"Rounds": 8, "ComputeSeconds": 7200}')


def test_relaying_inside_the_ceiling_starts_a_pursuit_that_names_its_approver(
    client: TestClient,
) -> None:
    with client:
        created = client.post("/pursuits/relayed", json=_BODY)
        assert created.status_code == 201, created.text

        body = client.get(f"/pursuits/{created.json()['pursuit_id']}").json()

    assert body["approver"] == {"issuer": "chat:T0123", "subject": "U0456"}
    assert body["actor_id"]
    assert body["status"] == "Running"
    assert body["budget"] == {"Rounds": 4, "ComputeSeconds": 3600}


def test_a_pursuit_started_on_its_own_authority_reads_back_with_no_approver(
    client: TestClient,
) -> None:
    plain = {key: value for key, value in _BODY.items() if key != "approver"}
    with client:
        created = client.post("/pursuits", json=plain)
        assert created.status_code == 201, created.text

        body = client.get(f"/pursuits/{created.json()['pursuit_id']}").json()

    assert body["approver"] is None


def test_relaying_with_places_reads_them_back_beside_the_approver(client: TestClient) -> None:
    with client:
        created = client.post(
            "/pursuits/relayed", json={**_BODY, "places": ["2-bm"], "compute_places": ["alcf"]}
        )
        assert created.status_code == 201, created.text

        body = client.get(f"/pursuits/{created.json()['pursuit_id']}").json()

    assert (body["places"], body["compute_places"]) == (["2-bm"], ["alcf"])
    assert body["approver"] == {"issuer": "chat:T0123", "subject": "U0456"}


def test_a_budget_over_the_ceiling_is_a_403_naming_the_dimension(client: TestClient) -> None:
    with client:
        refused = client.post(
            "/pursuits/relayed", json={**_BODY, "budget": {"Rounds": 9, "ComputeSeconds": 60}}
        )

    assert refused.status_code == 403, refused.text
    assert "Rounds" in refused.json()["detail"]


def test_a_budget_leaving_a_ceiling_dimension_unbounded_is_a_403_naming_it(
    client: TestClient,
) -> None:
    with client:
        refused = client.post("/pursuits/relayed", json={**_BODY, "budget": {"Rounds": 2}})

    assert refused.status_code == 403, refused.text
    assert "ComputeSeconds" in refused.json()["detail"]


def test_a_deployment_with_no_ceiling_refuses_every_relayed_pursuit_with_a_403(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    with _client(monkeypatch, None) as client:
        refused = client.post("/pursuits/relayed", json=_BODY)

    assert refused.status_code == 403, refused.text
    assert "no ceiling" in refused.json()["detail"]


@pytest.mark.parametrize(
    "approver",
    [
        {"issuer": "chat:T0123", "subject": "someone@example.org"},
        {"issuer": "chat:T0123", "subject": "Some One"},
        {"issuer": "   ", "subject": "U0456"},
    ],
    ids=["an-address", "a-name", "a-blank-issuer"],
)
def test_an_approver_that_is_not_an_opaque_id_is_a_400_naming_the_approver(
    client: TestClient, approver: dict[str, str]
) -> None:
    with client:
        refused = client.post("/pursuits/relayed", json={**_BODY, "approver": approver})

    assert refused.status_code == 400, refused.text
    assert "approver" in refused.json()["detail"].lower()


def test_replaying_a_relay_with_its_idempotency_key_returns_the_same_pursuit(
    client: TestClient,
) -> None:
    headers = {"Idempotency-Key": "relay-once"}
    with client:
        first = client.post("/pursuits/relayed", json=_BODY, headers=headers)
        second = client.post("/pursuits/relayed", json=_BODY, headers=headers)

    assert first.status_code == second.status_code == 201
    assert first.json()["pursuit_id"] == second.json()["pursuit_id"]


def test_a_relayed_pursuit_can_be_withdrawn_and_names_who_stopped_it(client: TestClient) -> None:
    with client:
        pursuit_id = client.post("/pursuits/relayed", json=_BODY).json()["pursuit_id"]

        withdrawn = client.post(f"/pursuits/{pursuit_id}/withdraw")
        body = client.get(f"/pursuits/{pursuit_id}").json()

    assert withdrawn.status_code == 204
    assert (body["status"], bool(body["stopped_by"])) == ("Stopped", True)
