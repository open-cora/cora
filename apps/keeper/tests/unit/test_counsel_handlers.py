"""The Counsel handlers, against in-process stores.

One file for both aggregates, because what is worth testing about them is
shared: each reads across into Execution, and the cases that matter are
the ones about that read and about who the record says asked or advised.

The inquiry handlers add one read that goes sideways rather than across.
Answering with a Propose conclusion loads the proposal it names, which is
this context reaching for its own neighbour, and it is the only citation
here that costs a load and no cross-context door.

The split between this file and the decider files is the usual one. A
decider is handed its inputs; a handler is what fetches them, refuses a
sibling that is not there, and picks which moment to stamp.
"""

from datetime import UTC, datetime
from typing import Any
from uuid import UUID, uuid4

import pytest

from keeper.counsel.aggregates.inquiry import (
    INQUIRY_STREAM_TYPE,
    InquiryConclusion,
    InquiryNotFoundError,
    load_inquiry,
)
from keeper.counsel.aggregates.proposal import (
    PROPOSAL_STREAM_TYPE,
    ProposalCannotBeAdoptedError,
    ProposalCannotBeTakenError,
    ProposalNotFoundError,
    ProposalStatus,
    ProposedRun,
    load_proposal,
)
from keeper.counsel.features.adopt_proposal import AdoptProposal
from keeper.counsel.features.adopt_proposal import bind as bind_adopt
from keeper.counsel.features.answer_inquiry import AnswerInquiry
from keeper.counsel.features.answer_inquiry import bind as bind_answer_inquiry
from keeper.counsel.features.claim_inquiry import ClaimInquiry
from keeper.counsel.features.claim_inquiry import bind as bind_claim_inquiry
from keeper.counsel.features.get_inquiry import GetInquiry
from keeper.counsel.features.get_inquiry import bind as bind_get_inquiry
from keeper.counsel.features.get_proposal import GetProposal
from keeper.counsel.features.get_proposal import bind as bind_get
from keeper.counsel.features.make_inquiry import MakeInquiry
from keeper.counsel.features.make_inquiry import bind as bind_make_inquiry
from keeper.counsel.features.make_proposal import MakeProposal
from keeper.counsel.features.make_proposal import bind as bind_make
from keeper.counsel.features.take_proposal import TakeProposal
from keeper.counsel.features.take_proposal import bind as bind_take
from keeper.execution.aggregates.execution import (
    EXECUTION_STREAM_TYPE,
    ExecutionNotFoundError,
    ExecutionStatus,
    ExecutionStepNotFoundError,
    PinnedSetup,
    load_execution,
)
from keeper.execution.aggregates.operation import OperationNotFoundError
from keeper.execution.aggregates.procedure import (
    InvalidProcedureParametersError,
    InvalidProcedureStepsError,
    RunStep,
    SetStep,
    load_procedure,
)
from keeper.execution.features.define_operation import DefineOperation
from keeper.execution.features.define_operation import bind as bind_define_operation
from keeper.execution.features.define_procedure import DefineProcedure
from keeper.execution.features.define_procedure import bind as bind_define_procedure
from keeper.execution.features.define_setup import DefineSetup
from keeper.execution.features.define_setup import bind as bind_define_setup
from keeper.execution.features.dispatch_execution import DispatchExecution
from keeper.execution.features.dispatch_execution import bind as bind_dispatch_execution
from keeper.execution.resolving import setup_summary_lookup
from keeper.infrastructure.adapters.in_memory_event_store import InMemoryEventStore
from keeper.infrastructure.deps import make_inmemory_kernel
from keeper.infrastructure.kernel import Kernel
from keeper.infrastructure.ports import AllowAllAuthorize, Deny
from keeper.infrastructure.ports.authorize import AuthzResult
from keeper.infrastructure.settings import Settings
from keeper.shared.reserved_ids import NIL_SENTINEL_ID
from keeper.shared.unauthorized import UnauthorizedError

pytestmark = pytest.mark.unit

_CLOCK_NOW = datetime(2026, 9, 19, 9, 0, tzinfo=UTC)
"""What the clock says, deliberately not the time any caller reports."""
_REPORTED = datetime(2026, 9, 18, 6, 0, tzinfo=UTC)
_SCHEMA: dict[str, Any] = {"$schema": "https://json-schema.org/draft/2020-12/schema"}
_PARAMETERS: dict[str, Any] = {"exposure_time_s": 0.1}


class _FixedClock:
    def now(self) -> datetime:
        return _CLOCK_NOW


class _Uuid4IdGenerator:
    def new_id(self) -> UUID:
        return uuid4()


class _DenyAllAuthorize:
    async def authorize(
        self,
        principal_id: UUID,
        command_name: str,
        surface_id: UUID = NIL_SENTINEL_ID,
        beamline: str | None = None,
    ) -> AuthzResult:
        _ = (principal_id, command_name, surface_id)
        return Deny(reason="not granted in this test")


def _kernel(*, authz: object | None = None) -> Kernel:
    return make_inmemory_kernel(
        settings=Settings(environment="test"),
        clock=_FixedClock(),
        id_generator=_Uuid4IdGenerator(),
        authz=authz or AllowAllAuthorize(),  # pyright: ignore[reportArgumentType]
        event_store=InMemoryEventStore(),
    )


async def _an_operation(deps: Kernel) -> UUID:
    return await bind_define_operation(deps)(
        DefineOperation(name="count", parameters_schema=_SCHEMA),
        principal_id=uuid4(),
        correlation_id=uuid4(),
    )


async def _an_acquisition_of(deps: Kernel, operation_id: UUID) -> tuple[UUID, UUID]:
    """Compose a procedure that runs this operation, dispatch it, hand back both ids.

    The whole chain has to be real, because the taking handler checks
    that the execution holds the step: a step is an entity inside that
    aggregate rather than a stream of its own, so there is nothing to
    fake short of dispatching something.

    A set goes in front of the run so the step this returns is
    never the first one. A procedure of one run would let an
    off-by-one in the search pass.
    """
    procedure_id = await bind_define_procedure(deps)(
        DefineProcedure(
            name="align_then_scan",
            beamline="2-bm",
            steps=(
                SetStep(record="2bmb:m1", to=0.0),
                RunStep(
                    operation_id=operation_id, parameters=dict(_PARAMETERS), scopes=("2bmb:det:",)
                ),
            ),
        ),
        principal_id=uuid4(),
        correlation_id=uuid4(),
    )
    execution_id = await bind_dispatch_execution(deps)(
        DispatchExecution(procedure_id=procedure_id),
        principal_id=uuid4(),
        correlation_id=uuid4(),
    )
    execution = await load_execution(deps.event_store, execution_id)
    assert execution is not None
    return execution_id, execution.steps[1].id


async def _a_set_in(deps: Kernel) -> tuple[UUID, UUID]:
    """A dispatched step that runs no operation, for the refusal that needs one."""
    procedure_id = await bind_define_procedure(deps)(
        DefineProcedure(name="park", beamline="2-bm", steps=(SetStep(record="2bmb:m1", to=0.0),)),
        principal_id=uuid4(),
        correlation_id=uuid4(),
    )
    execution_id = await bind_dispatch_execution(deps)(
        DispatchExecution(procedure_id=procedure_id),
        principal_id=uuid4(),
        correlation_id=uuid4(),
    )
    execution = await load_execution(deps.event_store, execution_id)
    assert execution is not None
    return execution_id, execution.steps[0].id


async def _an_inquiry(deps: Kernel) -> UUID:
    """A question about a real two-step execution, ready to be answered.

    The execution has to be real for the same reason the run above
    does: the handler reads the step count off it, so there is nothing to
    fake short of dispatching something.
    """
    operation_id = await _an_operation(deps)
    execution_id, _step_id = await _an_acquisition_of(deps, operation_id)
    return await bind_make_inquiry(deps)(
        MakeInquiry(execution_id=execution_id, objective="find the edge"),
        principal_id=uuid4(),
        correlation_id=uuid4(),
    )


async def test_making_a_proposal_writes_one_event_and_returns_its_id() -> None:
    deps = _kernel()
    operation_id = await _an_operation(deps)

    proposal_id = await bind_make(deps)(
        MakeProposal(operation_id=operation_id, parameters=dict(_PARAMETERS)),
        principal_id=uuid4(),
        correlation_id=uuid4(),
    )

    stored, _version = await deps.event_store.load(PROPOSAL_STREAM_TYPE, proposal_id)
    assert [row.event_type for row in stored] == ["ProposalMade"]


async def test_the_principal_becomes_the_proposer_on_the_record() -> None:
    """The one place this handler does more than plumb."""
    deps = _kernel()
    operation_id = await _an_operation(deps)
    principal_id = uuid4()

    proposal_id = await bind_make(deps)(
        MakeProposal(operation_id=operation_id, parameters={}),
        principal_id=principal_id,
        correlation_id=uuid4(),
    )

    proposal = await load_proposal(deps.event_store, proposal_id)
    assert proposal is not None
    assert proposal.actor_id == principal_id


async def test_a_proposal_is_stamped_with_the_clock_and_nothing_else() -> None:
    """R8 in the wiring: there is no reported time for a caller to send."""
    deps = _kernel()
    operation_id = await _an_operation(deps)

    proposal_id = await bind_make(deps)(
        MakeProposal(operation_id=operation_id, parameters={}),
        principal_id=uuid4(),
        correlation_id=uuid4(),
    )

    stored, _version = await deps.event_store.load(PROPOSAL_STREAM_TYPE, proposal_id)
    assert stored[0].occurred_at == _CLOCK_NOW


async def test_proposing_against_a_plan_that_is_not_there_is_refused() -> None:
    deps = _kernel()

    with pytest.raises(OperationNotFoundError):
        await bind_make(deps)(
            MakeProposal(operation_id=uuid4(), parameters={}),
            principal_id=uuid4(),
            correlation_id=uuid4(),
        )


async def test_a_denied_caller_makes_no_proposal() -> None:
    deps = _kernel(authz=_DenyAllAuthorize())
    operation_id = await _an_operation(_kernel())

    with pytest.raises(UnauthorizedError):
        await bind_make(deps)(
            MakeProposal(operation_id=operation_id, parameters={}),
            principal_id=uuid4(),
            correlation_id=uuid4(),
        )


async def test_taking_a_proposal_appends_to_the_stream_the_genesis_opened() -> None:
    deps = _kernel()
    operation_id = await _an_operation(deps)
    execution_id, step_id = await _an_acquisition_of(deps, operation_id)
    proposal_id = await bind_make(deps)(
        MakeProposal(operation_id=operation_id, parameters=dict(_PARAMETERS)),
        principal_id=uuid4(),
        correlation_id=uuid4(),
    )

    await bind_take(deps)(
        TakeProposal(proposal_id=proposal_id, execution_id=execution_id, step_id=step_id),
        principal_id=uuid4(),
        correlation_id=uuid4(),
    )

    stored, _version = await deps.event_store.load(PROPOSAL_STREAM_TYPE, proposal_id)
    assert [row.event_type for row in stored] == ["ProposalMade", "ProposalTaken"]


async def test_a_taken_proposal_reads_back_with_its_acquisition_recorded() -> None:
    deps = _kernel()
    operation_id = await _an_operation(deps)
    execution_id, step_id = await _an_acquisition_of(deps, operation_id)
    proposal_id = await bind_make(deps)(
        MakeProposal(operation_id=operation_id, parameters={}),
        principal_id=uuid4(),
        correlation_id=uuid4(),
    )

    await bind_take(deps)(
        TakeProposal(proposal_id=proposal_id, execution_id=execution_id, step_id=step_id),
        principal_id=uuid4(),
        correlation_id=uuid4(),
    )

    proposal = await load_proposal(deps.event_store, proposal_id)
    assert proposal is not None
    assert (proposal.execution_id, proposal.step_id) == (execution_id, step_id)


async def test_a_reported_time_beats_the_clock_when_a_take_carries_one() -> None:
    deps = _kernel()
    operation_id = await _an_operation(deps)
    execution_id, step_id = await _an_acquisition_of(deps, operation_id)
    proposal_id = await bind_make(deps)(
        MakeProposal(operation_id=operation_id, parameters={}),
        principal_id=uuid4(),
        correlation_id=uuid4(),
    )

    await bind_take(deps)(
        TakeProposal(
            proposal_id=proposal_id,
            execution_id=execution_id,
            step_id=step_id,
            occurred_at=_REPORTED,
        ),
        principal_id=uuid4(),
        correlation_id=uuid4(),
    )

    stored, _version = await deps.event_store.load(PROPOSAL_STREAM_TYPE, proposal_id)
    assert (stored[0].occurred_at, stored[1].occurred_at) == (_CLOCK_NOW, _REPORTED)


async def test_taking_with_an_execution_that_is_not_there_is_the_handlers_refusal() -> None:
    deps = _kernel()
    operation_id = await _an_operation(deps)
    proposal_id = await bind_make(deps)(
        MakeProposal(operation_id=operation_id, parameters={}),
        principal_id=uuid4(),
        correlation_id=uuid4(),
    )

    with pytest.raises(ExecutionNotFoundError):
        await bind_take(deps)(
            TakeProposal(proposal_id=proposal_id, execution_id=uuid4(), step_id=uuid4()),
            principal_id=uuid4(),
            correlation_id=uuid4(),
        )

    stored, _version = await deps.event_store.load(PROPOSAL_STREAM_TYPE, proposal_id)
    assert len(stored) == 1


async def test_taking_with_a_step_that_execution_does_not_hold_is_refused() -> None:
    """The second of the two checks a step reference costs.

    The execution is there and the step is not, which is the case a
    single existence check would let through: the caller has resolved a
    real traversal and named something inside it that is not there.
    """
    deps = _kernel()
    operation_id = await _an_operation(deps)
    execution_id, _step_id = await _an_acquisition_of(deps, operation_id)
    proposal_id = await bind_make(deps)(
        MakeProposal(operation_id=operation_id, parameters={}),
        principal_id=uuid4(),
        correlation_id=uuid4(),
    )

    with pytest.raises(ExecutionStepNotFoundError):
        await bind_take(deps)(
            TakeProposal(proposal_id=proposal_id, execution_id=execution_id, step_id=uuid4()),
            principal_id=uuid4(),
            correlation_id=uuid4(),
        )

    stored, _version = await deps.event_store.load(PROPOSAL_STREAM_TYPE, proposal_id)
    assert len(stored) == 1


async def test_taking_with_an_acquisition_of_another_plan_writes_nothing() -> None:
    deps = _kernel()
    proposed_operation = await _an_operation(deps)
    other_operation = await _an_operation(deps)
    other_execution, other_step = await _an_acquisition_of(deps, other_operation)
    proposal_id = await bind_make(deps)(
        MakeProposal(operation_id=proposed_operation, parameters={}),
        principal_id=uuid4(),
        correlation_id=uuid4(),
    )

    with pytest.raises(ProposalCannotBeTakenError):
        await bind_take(deps)(
            TakeProposal(proposal_id=proposal_id, execution_id=other_execution, step_id=other_step),
            principal_id=uuid4(),
            correlation_id=uuid4(),
        )

    stored, _version = await deps.event_store.load(PROPOSAL_STREAM_TYPE, proposal_id)
    assert len(stored) == 1


async def test_a_set_cannot_take_a_proposal_even_though_the_step_is_real() -> None:
    """The refusal that only exists because a step can be something else.

    A run was always a run. A step is a set or a run, so the
    handler can resolve a step that exists, belongs to a real execution,
    and still cannot have run what was proposed.
    """
    deps = _kernel()
    operation_id = await _an_operation(deps)
    execution_id, step_id = await _a_set_in(deps)
    proposal_id = await bind_make(deps)(
        MakeProposal(operation_id=operation_id, parameters={}),
        principal_id=uuid4(),
        correlation_id=uuid4(),
    )

    with pytest.raises(ProposalCannotBeTakenError, match="runs no operation"):
        await bind_take(deps)(
            TakeProposal(proposal_id=proposal_id, execution_id=execution_id, step_id=step_id),
            principal_id=uuid4(),
            correlation_id=uuid4(),
        )

    stored, _version = await deps.event_store.load(PROPOSAL_STREAM_TYPE, proposal_id)
    assert len(stored) == 1


async def test_reading_a_proposal_that_was_never_made_is_refused() -> None:
    deps = _kernel()

    with pytest.raises(ProposalNotFoundError):
        await bind_get(deps)(
            GetProposal(proposal_id=uuid4()),
            principal_id=uuid4(),
            correlation_id=uuid4(),
        )


async def test_reading_one_back_gives_what_was_proposed() -> None:
    deps = _kernel()
    operation_id = await _an_operation(deps)
    principal_id = uuid4()
    proposal_id = await bind_make(deps)(
        MakeProposal(operation_id=operation_id, parameters=dict(_PARAMETERS)),
        principal_id=principal_id,
        correlation_id=uuid4(),
    )

    proposal = await bind_get(deps)(
        GetProposal(proposal_id=proposal_id),
        principal_id=uuid4(),
        correlation_id=uuid4(),
    )

    assert (proposal.id, proposal.actor_id) == (proposal_id, principal_id)
    assert proposal.runs == (ProposedRun(operation_id=operation_id, parameters=_PARAMETERS),), (
        "a proposal made with one run reads back as a plan of that one run"
    )
    assert (proposal.execution_id, proposal.step_id) == (None, None)


async def test_a_denied_caller_cannot_read_a_proposal() -> None:
    deps = _kernel(authz=_DenyAllAuthorize())

    with pytest.raises(UnauthorizedError):
        await bind_get(deps)(
            GetProposal(proposal_id=uuid4()),
            principal_id=uuid4(),
            correlation_id=uuid4(),
        )


async def test_making_an_inquiry_writes_one_event_and_returns_its_id() -> None:
    deps = _kernel()
    operation_id = await _an_operation(deps)
    execution_id, _step_id = await _an_acquisition_of(deps, operation_id)

    inquiry_id = await bind_make_inquiry(deps)(
        MakeInquiry(execution_id=execution_id, objective="find the edge"),
        principal_id=uuid4(),
        correlation_id=uuid4(),
    )

    stored, _version = await deps.event_store.load(INQUIRY_STREAM_TYPE, inquiry_id)
    assert [row.event_type for row in stored] == ["InquiryMade"]


async def test_the_principal_becomes_the_asker_on_the_record() -> None:
    """The one place this handler does more than plumb, and the same place
    its sibling above does: nothing in the request names who asked."""
    deps = _kernel()
    operation_id = await _an_operation(deps)
    execution_id, _step_id = await _an_acquisition_of(deps, operation_id)
    principal_id = uuid4()

    inquiry_id = await bind_make_inquiry(deps)(
        MakeInquiry(execution_id=execution_id, objective="find the edge"),
        principal_id=principal_id,
        correlation_id=uuid4(),
    )

    inquiry = await load_inquiry(deps.event_store, inquiry_id)
    assert inquiry is not None
    assert inquiry.actor_id == principal_id


async def test_the_handler_reads_the_step_count_off_the_execution() -> None:
    """The denominator is established here rather than believed from the
    caller, which is why the handler loads an aggregate it otherwise only
    needs for its existence."""
    deps = _kernel()
    operation_id = await _an_operation(deps)
    execution_id, _step_id = await _an_acquisition_of(deps, operation_id)

    inquiry_id = await bind_make_inquiry(deps)(
        MakeInquiry(execution_id=execution_id, objective="find the edge"),
        principal_id=uuid4(),
        correlation_id=uuid4(),
    )

    inquiry = await load_inquiry(deps.event_store, inquiry_id)
    assert inquiry is not None
    assert inquiry.execution_step_count == 2


async def test_an_inquiry_about_an_execution_that_does_not_exist_is_refused() -> None:
    deps = _kernel()

    with pytest.raises(ExecutionNotFoundError):
        await bind_make_inquiry(deps)(
            MakeInquiry(execution_id=uuid4(), objective="find the edge"),
            principal_id=uuid4(),
            correlation_id=uuid4(),
        )


async def test_a_denied_caller_cannot_make_an_inquiry() -> None:
    deps = _kernel(authz=_DenyAllAuthorize())

    with pytest.raises(UnauthorizedError):
        await bind_make_inquiry(deps)(
            MakeInquiry(execution_id=uuid4(), objective="find the edge"),
            principal_id=uuid4(),
            correlation_id=uuid4(),
        )


async def test_claiming_an_inquiry_stamps_the_moment_the_caller_reported() -> None:
    """A thinker picks work up on its own clock, so the reported instant
    wins over the clock's reading."""
    deps = _kernel()
    inquiry_id = await _an_inquiry(deps)

    await bind_claim_inquiry(deps)(
        ClaimInquiry(inquiry_id=inquiry_id, occurred_at=_REPORTED),
        principal_id=uuid4(),
        correlation_id=uuid4(),
    )

    stored, _version = await deps.event_store.load(INQUIRY_STREAM_TYPE, inquiry_id)
    assert stored[1].occurred_at == _REPORTED


async def test_claiming_an_inquiry_without_a_time_stamps_the_clock() -> None:
    deps = _kernel()
    inquiry_id = await _an_inquiry(deps)

    await bind_claim_inquiry(deps)(
        ClaimInquiry(inquiry_id=inquiry_id),
        principal_id=uuid4(),
        correlation_id=uuid4(),
    )

    stored, _version = await deps.event_store.load(INQUIRY_STREAM_TYPE, inquiry_id)
    assert stored[1].occurred_at == _CLOCK_NOW


async def test_claiming_an_inquiry_that_does_not_exist_is_refused() -> None:
    deps = _kernel()

    with pytest.raises(InquiryNotFoundError):
        await bind_claim_inquiry(deps)(
            ClaimInquiry(inquiry_id=uuid4()),
            principal_id=uuid4(),
            correlation_id=uuid4(),
        )


async def test_answering_an_inquiry_appends_after_the_genesis() -> None:
    deps = _kernel()
    inquiry_id = await _an_inquiry(deps)

    await bind_answer_inquiry(deps)(
        AnswerInquiry(
            inquiry_id=inquiry_id,
            conclusion=InquiryConclusion.ABSTAIN,
            observed_step_count=1,
            execution_ended=False,
        ),
        principal_id=uuid4(),
        correlation_id=uuid4(),
    )

    stored, _version = await deps.event_store.load(INQUIRY_STREAM_TYPE, inquiry_id)
    assert [row.event_type for row in stored] == ["InquiryMade", "InquiryAnswered"]


async def test_an_answer_with_grounds_writes_them_behind_it_and_reads_them_back() -> None:
    deps = _kernel()
    inquiry_id = await _an_inquiry(deps)

    await bind_answer_inquiry(deps)(
        AnswerInquiry(
            inquiry_id=inquiry_id,
            conclusion=InquiryConclusion.ABSTAIN,
            observed_step_count=1,
            execution_ended=False,
            grounds="no-new-data",
        ),
        principal_id=uuid4(),
        correlation_id=uuid4(),
    )

    stored, _version = await deps.event_store.load(INQUIRY_STREAM_TYPE, inquiry_id)
    inquiry = await load_inquiry(deps.event_store, inquiry_id)
    assert [row.event_type for row in stored] == [
        "InquiryMade",
        "InquiryAnswered",
        "InquiryGroundsGiven",
    ]
    assert inquiry is not None
    assert inquiry.grounds is not None
    assert inquiry.grounds.value == "no-new-data"


async def test_a_propose_answer_naming_a_proposal_that_exists_is_recorded() -> None:
    """The join this aggregate adds, and the handler's one sideways read."""
    deps = _kernel()
    operation_id = await _an_operation(deps)
    inquiry_id = await _an_inquiry(deps)
    proposal_id = await bind_make(deps)(
        MakeProposal(operation_id=operation_id, parameters=dict(_PARAMETERS)),
        principal_id=uuid4(),
        correlation_id=uuid4(),
    )

    await bind_answer_inquiry(deps)(
        AnswerInquiry(
            inquiry_id=inquiry_id,
            conclusion=InquiryConclusion.PROPOSE,
            observed_step_count=2,
            execution_ended=True,
            proposal_id=proposal_id,
        ),
        principal_id=uuid4(),
        correlation_id=uuid4(),
    )

    inquiry = await load_inquiry(deps.event_store, inquiry_id)
    assert inquiry is not None
    assert inquiry.proposal_id == proposal_id


async def test_a_propose_answer_naming_a_proposal_nobody_made_is_refused() -> None:
    """Without this the join points at nothing, and the record claims an
    arm it cannot show."""
    deps = _kernel()
    inquiry_id = await _an_inquiry(deps)

    with pytest.raises(ProposalNotFoundError):
        await bind_answer_inquiry(deps)(
            AnswerInquiry(
                inquiry_id=inquiry_id,
                conclusion=InquiryConclusion.PROPOSE,
                observed_step_count=2,
                execution_ended=True,
                proposal_id=uuid4(),
            ),
            principal_id=uuid4(),
            correlation_id=uuid4(),
        )


async def test_an_answer_that_names_no_proposal_reads_no_proposal_stream() -> None:
    """The load is skipped rather than made against None, which is what
    keeps three of the four conclusions free of a cross-aggregate read."""
    deps = _kernel()
    inquiry_id = await _an_inquiry(deps)

    await bind_answer_inquiry(deps)(
        AnswerInquiry(
            inquiry_id=inquiry_id,
            conclusion=InquiryConclusion.STOP,
            observed_step_count=2,
            execution_ended=True,
        ),
        principal_id=uuid4(),
        correlation_id=uuid4(),
    )

    inquiry = await load_inquiry(deps.event_store, inquiry_id)
    assert inquiry is not None
    assert inquiry.conclusion is InquiryConclusion.STOP


async def test_reading_an_inquiry_back_gives_the_question_and_the_answer() -> None:
    deps = _kernel()
    inquiry_id = await _an_inquiry(deps)
    await bind_answer_inquiry(deps)(
        AnswerInquiry(
            inquiry_id=inquiry_id,
            conclusion=InquiryConclusion.REFER,
            observed_step_count=1,
            execution_ended=False,
        ),
        principal_id=uuid4(),
        correlation_id=uuid4(),
    )

    inquiry = await bind_get_inquiry(deps)(
        GetInquiry(inquiry_id=inquiry_id),
        principal_id=uuid4(),
        correlation_id=uuid4(),
    )

    assert inquiry.objective.value == "find the edge"
    assert inquiry.conclusion is InquiryConclusion.REFER
    assert (inquiry.observed_step_count, inquiry.execution_step_count) == (1, 2)


async def test_reading_an_inquiry_that_does_not_exist_is_refused() -> None:
    deps = _kernel()

    with pytest.raises(InquiryNotFoundError):
        await bind_get_inquiry(deps)(
            GetInquiry(inquiry_id=uuid4()),
            principal_id=uuid4(),
            correlation_id=uuid4(),
        )


def _streams(deps: Kernel, stream_type: str) -> list[UUID]:
    """How many streams of a type the in-memory store holds.

    Narrowed here rather than at each call site, because enumerating
    streams is not something the `EventStore` port offers and should not
    become something it offers: it exists so a fold-everything adapter
    can work in a process with no database, and a test counting what an
    append did is the same kind of caller.
    """
    store = deps.event_store
    assert isinstance(store, InMemoryEventStore)
    return list(store.stream_ids(stream_type))


async def test_adopting_a_proposal_dispatches_an_execution_that_runs_it() -> None:
    deps = _kernel()
    operation_id = await _an_operation(deps)
    proposal_id = await bind_make(deps)(
        MakeProposal(operation_id=operation_id, parameters=dict(_PARAMETERS)),
        principal_id=uuid4(),
        correlation_id=uuid4(),
    )

    execution_id = await bind_adopt(deps)(
        AdoptProposal(
            proposal_id=proposal_id, beamline="2-bm", scopes=("2bmb:det:",), drives_no_device=False
        ),
        principal_id=uuid4(),
        correlation_id=uuid4(),
    )

    execution = await load_execution(deps.event_store, execution_id)
    assert execution is not None
    assert execution.status is ExecutionStatus.DISPATCHED
    assert len(execution.steps) == 1


async def test_adopting_composes_a_procedure_named_after_the_plan() -> None:
    """One proposal is one run of one operation, so the routine composed for
    it is named after the operation it runs and nobody has to name it."""
    deps = _kernel()
    operation_id = await _an_operation(deps)
    proposal_id = await bind_make(deps)(
        MakeProposal(operation_id=operation_id, parameters={}),
        principal_id=uuid4(),
        correlation_id=uuid4(),
    )

    execution_id = await bind_adopt(deps)(
        AdoptProposal(
            proposal_id=proposal_id, beamline="2-bm", scopes=("2bmb:det:",), drives_no_device=False
        ),
        principal_id=uuid4(),
        correlation_id=uuid4(),
    )

    execution = await load_execution(deps.event_store, execution_id)
    assert execution is not None
    procedure = await load_procedure(deps.event_store, execution.procedure_id)
    assert procedure is not None
    assert procedure.name.value == "count"
    assert procedure.beamline.value == "2-bm"


async def test_adopting_puts_the_declared_devices_on_the_composed_step() -> None:
    """The bound the caller stated, which is the reason the command takes
    one: nothing here can derive what an operation touches."""
    deps = _kernel()
    operation_id = await _an_operation(deps)
    proposal_id = await bind_make(deps)(
        MakeProposal(operation_id=operation_id, parameters={}),
        principal_id=uuid4(),
        correlation_id=uuid4(),
    )

    execution_id = await bind_adopt(deps)(
        AdoptProposal(
            proposal_id=proposal_id,
            beamline="2-bm",
            scopes=("2bmb:det:", "2bmb:m1"),
            drives_no_device=False,
        ),
        principal_id=uuid4(),
        correlation_id=uuid4(),
    )

    execution = await load_execution(deps.event_store, execution_id)
    assert execution is not None
    procedure = await load_procedure(deps.event_store, execution.procedure_id)
    assert procedure is not None
    composed = procedure.steps[0].step
    assert isinstance(composed, RunStep)
    assert composed.scopes == ("2bmb:det:", "2bmb:m1")


async def test_adopting_points_the_proposal_at_the_step_it_composed() -> None:
    """The join, written in the same transaction that created the step,
    which is what a caller reads to see that its advice became work."""
    deps = _kernel()
    operation_id = await _an_operation(deps)
    proposal_id = await bind_make(deps)(
        MakeProposal(operation_id=operation_id, parameters={}),
        principal_id=uuid4(),
        correlation_id=uuid4(),
    )

    execution_id = await bind_adopt(deps)(
        AdoptProposal(
            proposal_id=proposal_id, beamline="2-bm", scopes=("2bmb:det:",), drives_no_device=False
        ),
        principal_id=uuid4(),
        correlation_id=uuid4(),
    )

    proposal = await load_proposal(deps.event_store, proposal_id)
    execution = await load_execution(deps.event_store, execution_id)
    assert proposal is not None
    assert execution is not None
    assert proposal.status is ProposalStatus.ADOPTED
    assert (proposal.execution_id, proposal.step_id) == (execution_id, execution.steps[0].id)


async def test_a_refused_adoption_dispatches_nothing_at_all() -> None:
    """The property the whole slice exists for, at the in-memory tier.

    The second adoption is refused by the decider, which runs after the
    procedure and the execution have been decided but before anything is
    appended. If those two were appended separately this would leave a
    beamline committed to work no proposal knows about.
    """
    deps = _kernel()
    operation_id = await _an_operation(deps)
    proposal_id = await bind_make(deps)(
        MakeProposal(operation_id=operation_id, parameters={}),
        principal_id=uuid4(),
        correlation_id=uuid4(),
    )
    await bind_adopt(deps)(
        AdoptProposal(
            proposal_id=proposal_id, beamline="2-bm", scopes=("2bmb:det:",), drives_no_device=False
        ),
        principal_id=uuid4(),
        correlation_id=uuid4(),
    )
    before = len(_streams(deps, EXECUTION_STREAM_TYPE))

    with pytest.raises(ProposalCannotBeAdoptedError):
        await bind_adopt(deps)(
            AdoptProposal(
                proposal_id=proposal_id,
                beamline="2-bm",
                scopes=("2bmb:det:",),
                drives_no_device=False,
            ),
            principal_id=uuid4(),
            correlation_id=uuid4(),
        )

    assert len(_streams(deps, EXECUTION_STREAM_TYPE)) == before


async def test_an_adoption_with_no_devices_writes_nothing_anywhere() -> None:
    """The refusal comes from Execution, deep inside composing, and it
    still has to leave the proposal untouched. Nothing is appended until
    all three decisions have been made."""
    deps = _kernel()
    operation_id = await _an_operation(deps)
    proposal_id = await bind_make(deps)(
        MakeProposal(operation_id=operation_id, parameters={}),
        principal_id=uuid4(),
        correlation_id=uuid4(),
    )

    with pytest.raises(InvalidProcedureStepsError):
        await bind_adopt(deps)(
            AdoptProposal(
                proposal_id=proposal_id, beamline="2-bm", scopes=(), drives_no_device=False
            ),
            principal_id=uuid4(),
            correlation_id=uuid4(),
        )

    proposal = await load_proposal(deps.event_store, proposal_id)
    assert proposal is not None
    assert proposal.status is ProposalStatus.OPEN
    assert _streams(deps, EXECUTION_STREAM_TYPE) == []


async def test_adopting_a_proposal_that_does_not_exist_is_refused() -> None:
    deps = _kernel()

    with pytest.raises(ProposalNotFoundError):
        await bind_adopt(deps)(
            AdoptProposal(
                proposal_id=uuid4(), beamline="2-bm", scopes=("2bmb:det:",), drives_no_device=False
            ),
            principal_id=uuid4(),
            correlation_id=uuid4(),
        )


async def test_a_denied_caller_cannot_adopt_a_proposal() -> None:
    deps = _kernel(authz=_DenyAllAuthorize())

    with pytest.raises(UnauthorizedError):
        await bind_adopt(deps)(
            AdoptProposal(
                proposal_id=uuid4(), beamline="2-bm", scopes=("2bmb:det:",), drives_no_device=False
            ),
            principal_id=uuid4(),
            correlation_id=uuid4(),
        )


_PROCESS_SCHEMA: dict[str, Any] = {
    "$schema": "https://json-schema.org/draft/2020-12/schema",
    "type": "object",
    "properties": {"config": {"type": "string"}, "override": {"type": "object"}},
}


async def _a_proposal_naming_a_setup(deps: Kernel) -> tuple[UUID, UUID]:
    """An operation that takes a setup, and a proposal whose values name one.

    Made with no setup defined anywhere, because a proposal has no beamline
    and so nothing could have checked the name when it was made.
    """
    operation_id = await bind_define_operation(deps)(
        DefineOperation(name="process", parameters_schema=_PROCESS_SCHEMA),
        principal_id=uuid4(),
        correlation_id=uuid4(),
    )
    proposal_id = await bind_make(deps)(
        MakeProposal(
            operation_id=operation_id,
            parameters={"config": "tomo-default", "override": {"binning": 4}},
        ),
        principal_id=uuid4(),
        correlation_id=uuid4(),
    )
    return operation_id, proposal_id


async def _a_setup_at(deps: Kernel, operation_id: UUID, beamline: str) -> UUID:
    return await bind_define_setup(deps, setup_summary_lookup(deps))(
        DefineSetup(
            beamline=beamline,
            operation_id=operation_id,
            name="tomo-default",
            settings={"binning": 2},
            settings_schema={
                "$schema": "https://json-schema.org/draft/2020-12/schema",
                "type": "object",
                "properties": {"binning": {"type": "integer"}},
            },
        ),
        principal_id=uuid4(),
        correlation_id=uuid4(),
    )


def _adopting_at(proposal_id: UUID, beamline: str) -> AdoptProposal:
    return AdoptProposal(
        proposal_id=proposal_id, beamline=beamline, scopes=(), drives_no_device=True
    )


async def test_adopting_pins_the_setup_the_proposal_names_at_the_adopted_beamline() -> None:
    """Two beamlines hold a setup of the same name, so the pin is right only
    if the adopted beamline is where the name was resolved."""
    deps = _kernel()
    operation_id, proposal_id = await _a_proposal_naming_a_setup(deps)
    await _a_setup_at(deps, operation_id, "2-bm")
    here = await _a_setup_at(deps, operation_id, "32-id")

    execution_id = await bind_adopt(deps)(
        _adopting_at(proposal_id, "32-id"), principal_id=uuid4(), correlation_id=uuid4()
    )

    execution = await load_execution(deps.event_store, execution_id)
    assert execution is not None
    assert execution.steps[0].setup == PinnedSetup(setup_id=here, revision=1)


async def test_adopting_where_no_setup_holds_the_name_is_refused_and_writes_nothing() -> None:
    """Refused as the composed procedure's parameters would be, and the
    proposal stays open to be adopted where the setup is held."""
    deps = _kernel()
    operation_id, proposal_id = await _a_proposal_naming_a_setup(deps)
    await _a_setup_at(deps, operation_id, "32-id")

    with pytest.raises(InvalidProcedureParametersError, match="2-bm"):
        await bind_adopt(deps)(
            _adopting_at(proposal_id, "2-bm"), principal_id=uuid4(), correlation_id=uuid4()
        )

    proposal = await load_proposal(deps.event_store, proposal_id)
    assert proposal is not None
    assert proposal.status is ProposalStatus.OPEN
    assert _streams(deps, EXECUTION_STREAM_TYPE) == []
