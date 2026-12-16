"""Relaying a pursuit: the approver, the ceiling, the fold, and the handler around them.

The decider is walked directly because the ceiling is a parameter to it,
which is what lets each edge of the ceiling be one call: a dimension at
its limit, one over, one left out, one the ceiling does not name, and no
ceiling at all. The handler is walked through the in-memory kernel for
the two things a decider never sees, which beamline the port was asked
about and that a refusal leaves no stream behind.
"""

from datetime import UTC, datetime
from types import MappingProxyType
from uuid import UUID, uuid4

import pytest
from pydantic import ValidationError

from keeper.infrastructure.adapters.in_memory_event_store import InMemoryEventStore
from keeper.infrastructure.deps import make_inmemory_kernel
from keeper.infrastructure.kernel import Kernel
from keeper.infrastructure.ports import Allow, AllowAllAuthorize
from keeper.infrastructure.ports.authorize import AuthzResult
from keeper.infrastructure.ports.event_store import StoredEvent
from keeper.infrastructure.settings import Settings
from keeper.pursuit.aggregates.pursuit import (
    PURSUIT_APPROVER_MAX_LENGTH,
    PURSUIT_STREAM_TYPE,
    Approver,
    Budget,
    BudgetDimension,
    InvalidPursuitApproverError,
    PursuitAlreadyExistsError,
    PursuitBeamline,
    PursuitEvent,
    PursuitExceedsCeilingError,
    PursuitGoal,
    PursuitPlacesAuthorized,
    PursuitRelayed,
    PursuitStarted,
    fold,
    from_stored,
    load_pursuit,
    to_payload,
)
from keeper.pursuit.features.relay_pursuit import RelayPursuit, decide
from keeper.pursuit.features.relay_pursuit import bind as bind_relay
from keeper.pursuit.features.start_pursuit import StartPursuit
from keeper.pursuit.features.start_pursuit import decide as decide_start
from keeper.pursuit.settings import PursuitSettings
from keeper.shared.reserved_ids import NIL_SENTINEL_ID

pytestmark = pytest.mark.unit

_NOW = datetime(2026, 12, 15, 10, 0, tzinfo=UTC)
_APPROVER = Approver(issuer="chat:T0123", subject="U0456")
_CEILING = MappingProxyType({BudgetDimension.ROUNDS: 8, BudgetDimension.COMPUTE_SECONDS: 7200})


def _relay(**overrides: object) -> RelayPursuit:
    fields: dict[str, object] = {
        "goal": PursuitGoal("find the edge of the useful exposure range"),
        "beamline": PursuitBeamline("2-bm"),
        "scopes": ("2bmb:m1",),
        "budget": Budget({BudgetDimension.ROUNDS: 4, BudgetDimension.COMPUTE_SECONDS: 3600}),
        "approver": _APPROVER,
    }
    fields.update(overrides)
    return RelayPursuit(**fields)  # pyright: ignore[reportArgumentType]


def _decide(command: RelayPursuit, ceiling: object = _CEILING) -> list[PursuitEvent]:
    return list(
        decide(
            None,
            command,
            actor_id=uuid4(),
            now=_NOW,
            new_id=uuid4(),
            ceiling=ceiling,  # pyright: ignore[reportArgumentType]
        )
    )


def _as_stored(event: PursuitEvent) -> StoredEvent:
    return StoredEvent(
        position=1,
        event_id=uuid4(),
        stream_type=PURSUIT_STREAM_TYPE,
        stream_id=event.pursuit_id,
        version=1,
        event_type=type(event).__name__,
        schema_version=1,
        payload=to_payload(event),
        correlation_id=uuid4(),
        causation_id=None,
        occurred_at=event.occurred_at,
        recorded_at=event.occurred_at,
    )


def test_relaying_inside_the_ceiling_writes_the_genesis_then_the_approver() -> None:
    events = _decide(_relay())

    assert [type(event) for event in events] == [PursuitStarted, PursuitRelayed]
    relayed = events[-1]
    assert isinstance(relayed, PursuitRelayed)
    assert (relayed.issuer, relayed.subject) == ("chat:T0123", "U0456")
    assert relayed.pursuit_id == events[0].pursuit_id


def test_relaying_with_places_writes_them_between_the_genesis_and_the_approver() -> None:
    events = _decide(_relay(places=("2-bm",), compute_places=("alcf",)))

    assert [type(event) for event in events] == [
        PursuitStarted,
        PursuitPlacesAuthorized,
        PursuitRelayed,
    ]


def test_relaying_writes_the_same_genesis_starting_the_same_pursuit_would() -> None:
    actor_id, pursuit_id = uuid4(), uuid4()
    relay = _relay(places=("2-bm",))
    start = StartPursuit(
        goal=relay.goal,
        beamline=relay.beamline,
        scopes=relay.scopes,
        budget=relay.budget,
        places=relay.places,
    )

    relayed = decide(None, relay, actor_id=actor_id, now=_NOW, new_id=pursuit_id, ceiling=_CEILING)
    started = decide_start(None, start, actor_id=actor_id, now=_NOW, new_id=pursuit_id)

    assert relayed[:-1] == list(started)


def test_a_budget_exactly_at_the_ceiling_is_inside_it() -> None:
    budget = Budget({BudgetDimension.ROUNDS: 8, BudgetDimension.COMPUTE_SECONDS: 7200})

    assert _decide(_relay(budget=budget))


def test_a_dimension_one_over_the_ceiling_is_refused_naming_it() -> None:
    budget = Budget({BudgetDimension.ROUNDS: 9, BudgetDimension.COMPUTE_SECONDS: 60})

    with pytest.raises(PursuitExceedsCeilingError, match="9 Rounds"):
        _decide(_relay(budget=budget))


def test_a_dimension_the_ceiling_names_and_the_budget_leaves_out_is_refused() -> None:
    with pytest.raises(PursuitExceedsCeilingError, match="leaves ComputeSeconds unbounded"):
        _decide(_relay(budget=Budget({BudgetDimension.ROUNDS: 2})))


def test_a_dimension_the_ceiling_does_not_name_is_left_to_the_budget() -> None:
    budget = Budget(
        {
            BudgetDimension.ROUNDS: 2,
            BudgetDimension.COMPUTE_SECONDS: 60,
            BudgetDimension.TOKENS: 10_000_000,
        }
    )

    assert _decide(_relay(budget=budget))


def test_a_deployment_with_no_ceiling_refuses_every_relayed_pursuit() -> None:
    with pytest.raises(PursuitExceedsCeilingError, match="no ceiling"):
        _decide(_relay(), ceiling=MappingProxyType[BudgetDimension, int]({}))


def test_relaying_against_an_id_that_already_has_history_is_refused() -> None:
    existing = fold([from_stored(_as_stored(event)) for event in _decide(_relay())])

    with pytest.raises(PursuitAlreadyExistsError):
        decide(existing, _relay(), actor_id=uuid4(), now=_NOW, new_id=uuid4(), ceiling=_CEILING)


def test_a_relayed_pursuit_folds_with_the_approver_it_was_relayed_for() -> None:
    pursuit = fold([from_stored(_as_stored(event)) for event in _decide(_relay())])

    assert pursuit is not None
    assert pursuit.approver == _APPROVER


def test_a_started_pursuit_folds_with_no_approver() -> None:
    start = StartPursuit(
        goal=PursuitGoal("a goal"),
        beamline=PursuitBeamline("2-bm"),
        scopes=("2bmb:m1",),
        budget=Budget({BudgetDimension.ROUNDS: 1}),
    )
    events = decide_start(None, start, actor_id=uuid4(), now=_NOW, new_id=uuid4())

    pursuit = fold([from_stored(_as_stored(event)) for event in events])

    assert pursuit is not None
    assert pursuit.approver is None


def test_the_approver_trims_each_half() -> None:
    assert Approver(issuer="  chat:T0123 ", subject=" U0456\n") == _APPROVER


@pytest.mark.parametrize(
    ("issuer", "subject", "reason"),
    [
        ("", "U0456", "issuer is empty"),
        ("chat:T0123", "   ", "subject is empty"),
        ("chat:T0123", "U" * (PURSUIT_APPROVER_MAX_LENGTH + 1), "subject is longer"),
        ("chat:T0123", "U04\x1b56", "subject holds a control character"),
        ("chat:T0123", "someone@example.org", "subject is not an opaque id"),
        ("chat:T0123", "Some One", "subject is not an opaque id"),
        ("chat workspace", "U0456", "issuer is not an opaque id"),
    ],
    ids=["no-issuer", "blank-subject", "too-long", "control", "address", "name", "spaced-issuer"],
)
def test_an_approver_that_is_not_one_opaque_id_in_one_named_system_is_refused(
    issuer: str, subject: str, reason: str
) -> None:
    with pytest.raises(InvalidPursuitApproverError, match=reason):
        Approver(issuer=issuer, subject=subject)


def test_an_approver_at_the_length_bound_is_accepted() -> None:
    subject = "U" * PURSUIT_APPROVER_MAX_LENGTH

    assert Approver(issuer="chat:T0123", subject=subject).subject == subject


class _RecordingAuthorize:
    def __init__(self) -> None:
        self.asked: list[tuple[str, str | None]] = []

    async def authorize(
        self,
        principal_id: UUID,
        command_name: str,
        surface_id: UUID = NIL_SENTINEL_ID,
        beamline: str | None = None,
    ) -> AuthzResult:
        _ = (principal_id, surface_id)
        self.asked.append((command_name, beamline))
        return Allow()


class _FixedClock:
    def now(self) -> datetime:
        return _NOW


class _Uuid4IdGenerator:
    def new_id(self) -> UUID:
        return uuid4()


def _kernel(authz: object | None = None) -> Kernel:
    return make_inmemory_kernel(
        settings=Settings(environment="test"),
        clock=_FixedClock(),  # pyright: ignore[reportArgumentType]
        id_generator=_Uuid4IdGenerator(),
        authz=authz or AllowAllAuthorize(),  # pyright: ignore[reportArgumentType]
        event_store=InMemoryEventStore(),
    )


async def test_relaying_is_authorized_at_the_beamline_it_names_with_the_relay_as_actor() -> None:
    authz = _RecordingAuthorize()
    deps = _kernel(authz)
    relay_principal = uuid4()

    pursuit_id = await bind_relay(deps, _CEILING)(
        _relay(), principal_id=relay_principal, correlation_id=uuid4()
    )

    assert authz.asked == [("RelayPursuit", "2-bm")]
    pursuit = await load_pursuit(deps.event_store, pursuit_id)
    assert pursuit is not None
    assert (pursuit.actor_id, pursuit.approver) == (relay_principal, _APPROVER)


async def test_a_relay_refused_by_the_ceiling_leaves_no_stream_behind() -> None:
    deps = _kernel()

    with pytest.raises(PursuitExceedsCeilingError):
        await bind_relay(deps, MappingProxyType[BudgetDimension, int]({}))(
            _relay(), principal_id=uuid4(), correlation_id=uuid4()
        )

    assert isinstance(deps.event_store, InMemoryEventStore)
    assert not deps.event_store.stream_ids(PURSUIT_STREAM_TYPE)


def test_the_settings_read_the_ceiling_from_json_in_the_environment(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("RELAYED_PURSUIT_CEILING", '{"Rounds": 5, "WallSeconds": 3600}')

    ceiling = PursuitSettings().ceiling

    assert dict(ceiling) == {BudgetDimension.ROUNDS: 5, BudgetDimension.WALL_SECONDS: 3600}


def test_the_settings_default_to_no_ceiling(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("RELAYED_PURSUIT_CEILING", raising=False)

    assert dict(PursuitSettings(_env_file=None).ceiling) == {}  # pyright: ignore[reportCallIssue]


@pytest.mark.parametrize(
    "ceiling",
    ['{"Rounds": 0}', '{"Rounds": -1}', '{"Roundz": 5}'],
    ids=["zero", "negative", "misspelt"],
)
def test_the_settings_refuse_a_ceiling_nothing_could_be_inside_at_boot(
    monkeypatch: pytest.MonkeyPatch, ceiling: str
) -> None:
    monkeypatch.setenv("RELAYED_PURSUIT_CEILING", ceiling)

    with pytest.raises(ValidationError):
        PursuitSettings()


def test_the_ceiling_cannot_be_widened_in_place() -> None:
    ceiling = PursuitSettings(relayed_pursuit_ceiling={BudgetDimension.ROUNDS: 5}).ceiling

    with pytest.raises(TypeError):
        ceiling[BudgetDimension.ROUNDS] = 500  # pyright: ignore[reportIndexIssue]
