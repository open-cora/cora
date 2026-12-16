"""Adopting a proposal under a pursuit against a real Postgres, where the all-or-nothing is real.

The slice writes four streams across three bounded contexts in one append:
the procedure and the execution, the proposal adopted, and the pursuit
that authorized it. The in-memory store implements the same port, and a
transaction there is a dictionary, so this is where the claim is checked.

What it protects is the budget. Two adoptions of two different proposals
under one pursuit share nothing but the pursuit, so the pursuit's version
is the only thing that stops both landing past the last execution the
budget allows. If the work and the pursuit were appended apart, the loser
would be refused at the pursuit after its procedure and execution were
already written: a beamline walking work no pursuit counted. The race below
holds both callers at the pursuit's load, for the reason
`tests/_racing.py` gives, so that it is the store and not the scheduler
that decides who wins.
"""

# pyright: reportUnknownMemberType=false, reportUnknownVariableType=false

import asyncio
from dataclasses import replace
from typing import TYPE_CHECKING, Any, cast
from uuid import UUID, uuid4

import asyncpg
import pytest

from keeper.counsel.aggregates.proposal import (
    ProposalCannotBeAdoptedError,
    ProposalStatus,
    load_proposal,
)
from keeper.counsel.features.adopt_proposal import AdoptProposal
from keeper.counsel.features.adopt_proposal import bind as bind_adopt
from keeper.counsel.features.make_proposal import MakeProposal
from keeper.counsel.features.make_proposal import bind as bind_make_proposal
from keeper.execution.aggregates.execution import EXECUTION_STREAM_TYPE, load_execution
from keeper.execution.aggregates.operation import PlaceUse
from keeper.execution.aggregates.procedure import PROCEDURE_STREAM_TYPE
from keeper.execution.features.declare_operation_place_use import DeclareOperationPlaceUse
from keeper.execution.features.declare_operation_place_use import bind as bind_declare_places
from keeper.execution.features.define_operation import DefineOperation
from keeper.execution.features.define_operation import bind as bind_define_operation
from keeper.infrastructure.deps import make_postgres_kernel
from keeper.infrastructure.kernel import Kernel
from keeper.infrastructure.ports import AllowAllAuthorize
from keeper.infrastructure.ports.clock import SystemClock
from keeper.infrastructure.ports.id_generator import UUIDv7Generator
from keeper.infrastructure.settings import Settings
from keeper.pursuit.aggregates.pursuit import (
    PURSUIT_STREAM_TYPE,
    Budget,
    BudgetDimension,
    PursuitBeamline,
    PursuitGoal,
    load_pursuit,
)
from keeper.pursuit.features.adopt_pursuit_proposal import AdoptPursuitProposal
from keeper.pursuit.features.adopt_pursuit_proposal import bind as bind_adopt_under
from keeper.pursuit.features.start_pursuit import StartPursuit
from keeper.pursuit.features.start_pursuit import bind as bind_start

if TYPE_CHECKING:
    from keeper.infrastructure.ports.event_store import EventStore

from tests._racing import HeldAtTheLoad

pytestmark = [pytest.mark.integration]

_SCHEMA: dict[str, Any] = {"$schema": "https://json-schema.org/draft/2020-12/schema"}


@pytest.fixture
def postgres_kernel(db_pool: asyncpg.Pool) -> Kernel:
    """A kernel over the real pool, built the way the application builds one."""
    return make_postgres_kernel(
        db_pool,
        settings=Settings(environment="test"),
        clock=SystemClock(),
        id_generator=UUIDv7Generator(),
        authz=AllowAllAuthorize(),
    )


async def _a_pursuit(deps: Kernel, *, executions: int = 8) -> UUID:
    return await bind_start(deps)(
        StartPursuit(
            goal=PursuitGoal("map the sandstone core"),
            beamline=PursuitBeamline("2-bm"),
            scopes=("2bmb:m1",),
            budget=Budget({BudgetDimension.EXECUTIONS: executions}),
        ),
        principal_id=uuid4(),
        correlation_id=uuid4(),
    )


async def _a_proposal(deps: Kernel) -> UUID:
    """A proposal for an operation declared to name no place, so the pursuit's places pass it."""
    operation_id = await bind_define_operation(deps)(
        DefineOperation(name="count", parameters_schema=_SCHEMA),
        principal_id=uuid4(),
        correlation_id=uuid4(),
    )
    await bind_declare_places(deps)(
        DeclareOperationPlaceUse(
            operation_id=operation_id,
            place_use=PlaceUse(place_parameters=(), compute_place_parameters=()),
        ),
        principal_id=uuid4(),
        correlation_id=uuid4(),
    )
    return await bind_make_proposal(deps)(
        MakeProposal(operation_id=operation_id, parameters={}),
        principal_id=uuid4(),
        correlation_id=uuid4(),
    )


async def _stream_count(pool: asyncpg.Pool, stream_type: str) -> int:
    async with pool.acquire() as conn:
        count: int = await conn.fetchval(
            "SELECT count(DISTINCT stream_id) FROM events WHERE stream_type = $1",
            stream_type,
        )
    return count


async def test_adopting_under_a_pursuit_commits_four_streams_across_three_contexts(
    postgres_kernel: Kernel,
) -> None:
    pursuit_id = await _a_pursuit(postgres_kernel)
    proposal_id = await _a_proposal(postgres_kernel)

    execution_id = await bind_adopt_under(postgres_kernel)(
        AdoptPursuitProposal(pursuit_id=pursuit_id, proposal_id=proposal_id),
        principal_id=uuid4(),
        correlation_id=uuid4(),
    )

    pursuit = await load_pursuit(postgres_kernel.event_store, pursuit_id)
    proposal = await load_proposal(postgres_kernel.event_store, proposal_id)
    dispatched = await load_execution(postgres_kernel.event_store, execution_id)
    assert pursuit is not None
    assert proposal is not None
    assert dispatched is not None
    assert [adoption.dispatched_id for adoption in pursuit.adoptions] == [execution_id]
    assert (proposal.status, proposal.execution_id) == (ProposalStatus.ADOPTED, execution_id)
    assert dispatched.beamline.value == "2-bm"


async def test_an_adoption_refused_after_composing_dispatches_nothing(
    postgres_kernel: Kernel, db_pool: asyncpg.Pool
) -> None:
    """The proposal was adopted once outside the pursuit, so Counsel refuses
    it after the procedure and the execution were composed, and neither
    may survive the refusal."""
    pursuit_id = await _a_pursuit(postgres_kernel)
    proposal_id = await _a_proposal(postgres_kernel)
    await bind_adopt(postgres_kernel)(
        AdoptProposal(
            proposal_id=proposal_id, beamline="7-bm", scopes=("7bma:det:",), drives_no_device=False
        ),
        principal_id=uuid4(),
        correlation_id=uuid4(),
    )
    procedures = await _stream_count(db_pool, PROCEDURE_STREAM_TYPE)
    executions = await _stream_count(db_pool, EXECUTION_STREAM_TYPE)

    with pytest.raises(ProposalCannotBeAdoptedError):
        await bind_adopt_under(postgres_kernel)(
            AdoptPursuitProposal(pursuit_id=pursuit_id, proposal_id=proposal_id),
            principal_id=uuid4(),
            correlation_id=uuid4(),
        )

    assert await _stream_count(db_pool, PROCEDURE_STREAM_TYPE) == procedures
    assert await _stream_count(db_pool, EXECUTION_STREAM_TYPE) == executions
    pursuit = await load_pursuit(postgres_kernel.event_store, pursuit_id)
    assert pursuit is not None
    assert pursuit.adoptions == ()


async def test_two_adoptions_racing_past_the_last_execution_dispatch_exactly_one(
    postgres_kernel: Kernel, db_pool: asyncpg.Pool
) -> None:
    """Two proposals, one execution left. Both callers fold a pursuit with
    room, compose their work and append at the same pursuit version, and the
    loser must have written nothing: its proposal stays open, and no
    procedure or execution of its exists."""
    pursuit_id = await _a_pursuit(postgres_kernel, executions=1)
    first, second = await _a_proposal(postgres_kernel), await _a_proposal(postgres_kernel)
    procedures = await _stream_count(db_pool, PROCEDURE_STREAM_TYPE)
    executions = await _stream_count(db_pool, EXECUTION_STREAM_TYPE)
    racing = replace(
        postgres_kernel,
        event_store=cast(
            "EventStore",
            HeldAtTheLoad(postgres_kernel.event_store, asyncio.Barrier(2), on=PURSUIT_STREAM_TYPE),
        ),
    )
    adopt = bind_adopt_under(racing)

    async def adopt_one(proposal_id: UUID) -> object:
        return await adopt(
            AdoptPursuitProposal(pursuit_id=pursuit_id, proposal_id=proposal_id),
            principal_id=uuid4(),
            correlation_id=uuid4(),
        )

    outcomes = await asyncio.gather(adopt_one(first), adopt_one(second), return_exceptions=True)

    won = [outcome for outcome in outcomes if not isinstance(outcome, BaseException)]
    assert len(won) == 1, f"exactly one adoption may spend the last execution, got {outcomes}"
    assert await _stream_count(db_pool, PROCEDURE_STREAM_TYPE) == procedures + 1, (
        "the loser composed a procedure and must not have written it"
    )
    assert await _stream_count(db_pool, EXECUTION_STREAM_TYPE) == executions + 1, (
        "the loser dispatched an execution and must not have written it"
    )
    statuses = set()
    for proposal_id in (first, second):
        proposal = await load_proposal(postgres_kernel.event_store, proposal_id)
        assert proposal is not None
        statuses.add(proposal.status)
    assert statuses == {ProposalStatus.ADOPTED, ProposalStatus.OPEN}
