"""Adopting a proposal under a pursuit, from the authorization to the four streams.

The handler, through the in-memory kernel, because what this slice adds is
a pursuit reading what another context composes: the beamline and devices
come off the pursuit, its places and budget refuse what it does not
authorize, and the adoption lands on the pursuit as one execution and no
round. Each refusal below is one condition taken away from an adoption that
otherwise goes through, and each checks that nothing was written.
"""

from datetime import UTC, datetime
from uuid import UUID, uuid4

import pytest

from keeper.counsel.aggregates.inquiry import InquiryConclusion
from keeper.counsel.aggregates.proposal import (
    ProposalCannotBeAdoptedError,
    ProposalStatus,
    ProposedRun,
    load_proposal,
)
from keeper.counsel.features.answer_inquiry import AnswerInquiry
from keeper.counsel.features.answer_inquiry import bind as bind_answer
from keeper.counsel.features.propose_plan import ProposePlan
from keeper.counsel.features.propose_plan import bind as bind_propose
from keeper.execution.aggregates.execution import EXECUTION_STREAM_TYPE, load_execution
from keeper.execution.aggregates.operation import PlaceUse
from keeper.execution.aggregates.procedure import RunStep, SetStep, load_procedure
from keeper.execution.features.declare_operation_device_use import DeclareOperationDeviceUse
from keeper.execution.features.declare_operation_device_use import bind as bind_declare_devices
from keeper.execution.features.declare_operation_place_use import DeclareOperationPlaceUse
from keeper.execution.features.declare_operation_place_use import bind as bind_declare_places
from keeper.execution.features.define_operation import DefineOperation
from keeper.execution.features.define_operation import bind as bind_define_operation
from keeper.execution.features.define_procedure import DefineProcedure
from keeper.execution.features.define_procedure import bind as bind_define_procedure
from keeper.execution.features.dispatch_execution import DispatchExecution
from keeper.execution.features.dispatch_execution import bind as bind_dispatch
from keeper.infrastructure.adapters.in_memory_event_store import InMemoryEventStore
from keeper.infrastructure.deps import make_inmemory_kernel
from keeper.infrastructure.kernel import Kernel
from keeper.infrastructure.ports import Allow, AllowAllAuthorize, Deny
from keeper.infrastructure.ports.authorize import AuthzResult
from keeper.infrastructure.settings import Settings
from keeper.pursuit.aggregates.pursuit import (
    PURSUIT_STREAM_TYPE,
    Budget,
    BudgetDimension,
    PursuitAdoption,
    PursuitBeamline,
    PursuitGoal,
    PursuitProposalCannotBeAdoptedError,
    PursuitStatus,
    load_pursuit,
)
from keeper.pursuit.features.adopt_pursuit_proposal import AdoptPursuitProposal
from keeper.pursuit.features.adopt_pursuit_proposal import bind as bind_adopt
from keeper.pursuit.features.close_pursuit_round import ClosePursuitRound
from keeper.pursuit.features.close_pursuit_round import bind as bind_close
from keeper.pursuit.features.open_pursuit_round import OpenPursuitRound
from keeper.pursuit.features.open_pursuit_round import bind as bind_open_round
from keeper.pursuit.features.resume_pursuit import ResumePursuit
from keeper.pursuit.features.resume_pursuit import bind as bind_resume
from keeper.pursuit.features.start_pursuit import StartPursuit
from keeper.pursuit.features.start_pursuit import bind as bind_start
from keeper.pursuit.features.withdraw_pursuit import WithdrawPursuit
from keeper.pursuit.features.withdraw_pursuit import bind as bind_withdraw
from keeper.shared.reserved_ids import NIL_SENTINEL_ID
from keeper.shared.unauthorized import UnauthorizedError

pytestmark = pytest.mark.unit

_NOW = datetime(2026, 12, 16, 9, 0, tzinfo=UTC)
_DRAFT = "https://json-schema.org/draft/2020-12/schema"
_SCOPES = ("19bm:det:", "19bm:rot:")


class _FixedClock:
    def now(self) -> datetime:
        return _NOW


class _Uuid4IdGenerator:
    def new_id(self) -> UUID:
        return uuid4()


class _FencedAuthorize:
    """Admits the adopting command only at one beamline, and records every beamline asked about."""

    def __init__(self, beamline: str) -> None:
        self.beamline = beamline
        self.asked: list[str | None] = []

    async def authorize(
        self,
        principal_id: UUID,
        command_name: str,
        surface_id: UUID = NIL_SENTINEL_ID,
        beamline: str | None = None,
    ) -> AuthzResult:
        _ = (principal_id, surface_id)
        if command_name != "AdoptPursuitProposal":
            return Allow()
        self.asked.append(beamline)
        return Allow() if beamline == self.beamline else Deny(reason="not at this beamline")


def _kernel(authz: object | None = None) -> Kernel:
    return make_inmemory_kernel(
        settings=Settings(environment="test"),
        clock=_FixedClock(),
        id_generator=_Uuid4IdGenerator(),
        authz=authz or AllowAllAuthorize(),  # pyright: ignore[reportArgumentType]
        event_store=InMemoryEventStore(),
    )


async def _an_operation(
    deps: Kernel, name: str, parameters: tuple[str, ...], *, place_use: PlaceUse | None
) -> UUID:
    """An operation declared to drive devices and, unless None, its place use."""
    operation_id = await bind_define_operation(deps)(
        DefineOperation(
            name=name,
            parameters_schema={
                "$schema": _DRAFT,
                "type": "object",
                "properties": {parameter: {"type": "string"} for parameter in parameters},
            },
        ),
        principal_id=uuid4(),
        correlation_id=uuid4(),
    )
    await bind_declare_devices(deps)(
        DeclareOperationDeviceUse(operation_id=operation_id, drives_devices=True),
        principal_id=uuid4(),
        correlation_id=uuid4(),
    )
    if place_use is not None:
        await bind_declare_places(deps)(
            DeclareOperationPlaceUse(operation_id=operation_id, place_use=place_use),
            principal_id=uuid4(),
            correlation_id=uuid4(),
        )
    return operation_id


async def _a_collection(deps: Kernel, *, declared: bool = True) -> UUID:
    return await _an_operation(
        deps,
        "collect",
        ("at", "output"),
        place_use=(
            PlaceUse(place_parameters=("at",), compute_place_parameters=()) if declared else None
        ),
    )


async def _a_proposal(deps: Kernel, operation_id: UUID, *, at: str = "19-bm") -> UUID:
    return await bind_propose(deps)(
        ProposePlan(
            runs=(ProposedRun(operation_id=operation_id, parameters={"at": at, "output": "s/"}),)
        ),
        principal_id=uuid4(),
        correlation_id=uuid4(),
    )


async def _a_pursuit(
    deps: Kernel,
    *,
    beamline: str = "19-bm",
    limits: dict[BudgetDimension, int] | None = None,
    places: tuple[str, ...] = ("19-bm",),
) -> UUID:
    return await bind_start(deps)(
        StartPursuit(
            goal=PursuitGoal("map the sandstone core"),
            beamline=PursuitBeamline(beamline),
            scopes=_SCOPES,
            budget=Budget(limits or {BudgetDimension.EXECUTIONS: 4}),
            places=places,
        ),
        principal_id=uuid4(),
        correlation_id=uuid4(),
    )


async def _adopt(deps: Kernel, pursuit_id: UUID, proposal_id: UUID) -> UUID:
    return await bind_adopt(deps)(
        AdoptPursuitProposal(pursuit_id=pursuit_id, proposal_id=proposal_id),
        principal_id=uuid4(),
        correlation_id=uuid4(),
    )


def _executions(deps: Kernel) -> int:
    store = deps.event_store
    assert isinstance(store, InMemoryEventStore)
    return len(store.stream_ids(EXECUTION_STREAM_TYPE))


async def _refused_and_untouched(
    deps: Kernel, pursuit_id: UUID, proposal_id: UUID, error: type[Exception]
) -> str:
    """Adopt, expect the refusal, and check the attempt wrote nothing anywhere."""
    executions_before = _executions(deps)
    _stored, pursuit_version = await deps.event_store.load(PURSUIT_STREAM_TYPE, pursuit_id)

    with pytest.raises(error) as refused:
        await _adopt(deps, pursuit_id, proposal_id)

    proposal = await load_proposal(deps.event_store, proposal_id)
    assert proposal is not None
    assert proposal.status is ProposalStatus.OPEN
    assert _executions(deps) == executions_before
    _stored, version_after = await deps.event_store.load(PURSUIT_STREAM_TYPE, pursuit_id)
    assert version_after == pursuit_version
    return str(refused.value)


async def _hold(deps: Kernel, pursuit_id: UUID) -> None:
    """Open a round on a real execution, answer it Abstain and close it, which holds the pursuit."""
    procedure_id = await bind_define_procedure(deps)(
        DefineProcedure(
            name="align", beamline="19-bm", steps=(SetStep(record="19bm:rot:m1", to=0.0),)
        ),
        principal_id=uuid4(),
        correlation_id=uuid4(),
    )
    execution_id = await bind_dispatch(deps)(
        DispatchExecution(procedure_id=procedure_id), principal_id=uuid4(), correlation_id=uuid4()
    )
    inquiry_id = await bind_open_round(deps)(
        OpenPursuitRound(pursuit_id=pursuit_id, execution_id=execution_id),
        principal_id=uuid4(),
        correlation_id=uuid4(),
    )
    await bind_answer(deps)(
        AnswerInquiry(
            inquiry_id=inquiry_id,
            conclusion=InquiryConclusion.ABSTAIN,
            observed_step_count=1,
            execution_ended=True,
        ),
        principal_id=uuid4(),
        correlation_id=uuid4(),
    )
    await bind_close(deps)(
        ClosePursuitRound(pursuit_id=pursuit_id, round_index=0),
        principal_id=uuid4(),
        correlation_id=uuid4(),
    )


async def test_adopting_under_a_running_pursuit_composes_at_its_beamline_over_its_scopes() -> None:
    deps = _kernel()
    pursuit_id = await _a_pursuit(deps, beamline="19-bm")
    proposal_id = await _a_proposal(deps, await _a_collection(deps))

    execution_id = await _adopt(deps, pursuit_id, proposal_id)

    execution = await load_execution(deps.event_store, execution_id)
    assert execution is not None
    procedure = await load_procedure(deps.event_store, execution.procedure_id)
    assert procedure is not None
    assert procedure.beamline.value == "19-bm"
    composed = procedure.steps[0].step
    assert isinstance(composed, RunStep)
    assert composed.scopes == _SCOPES
    proposal = await load_proposal(deps.event_store, proposal_id)
    assert proposal is not None
    assert (proposal.status, proposal.execution_id) == (ProposalStatus.ADOPTED, execution_id)


async def test_an_adoption_lands_on_the_pursuit_as_one_execution_and_no_round() -> None:
    deps = _kernel()
    pursuit_id = await _a_pursuit(deps)
    proposal_id = await _a_proposal(deps, await _a_collection(deps))

    execution_id = await _adopt(deps, pursuit_id, proposal_id)

    stored, _version = await deps.event_store.load(PURSUIT_STREAM_TYPE, pursuit_id)
    assert stored[-1].event_type == "PursuitProposalAdopted"
    pursuit = await load_pursuit(deps.event_store, pursuit_id)
    assert pursuit is not None
    assert pursuit.adoptions == (
        PursuitAdoption(proposal_id=proposal_id, dispatched_id=execution_id),
    )
    assert pursuit.rounds == ()
    spent = pursuit.spent(now=_NOW)
    assert (spent[BudgetDimension.EXECUTIONS], spent[BudgetDimension.ROUNDS]) == (1, 0)
    assert pursuit.status is PursuitStatus.RUNNING


async def test_adopting_is_authorized_at_the_beamline_the_pursuit_names() -> None:
    authz = _FencedAuthorize("19-bm")
    deps = _kernel(authz)
    pursuit_id = await _a_pursuit(deps, beamline="19-bm")
    proposal_id = await _a_proposal(deps, await _a_collection(deps))

    await _adopt(deps, pursuit_id, proposal_id)

    assert authz.asked == ["19-bm"]


async def test_adopting_under_a_pursuit_at_another_beamline_is_refused_and_writes_nothing() -> None:
    authz = _FencedAuthorize("19-bm")
    deps = _kernel(authz)
    pursuit_id = await _a_pursuit(deps, beamline="2-bm", places=("2-bm",))
    proposal_id = await _a_proposal(deps, await _a_collection(deps), at="2-bm")

    await _refused_and_untouched(deps, pursuit_id, proposal_id, UnauthorizedError)

    assert authz.asked == ["2-bm"]


async def test_adopting_under_a_held_pursuit_is_refused_and_writes_nothing() -> None:
    deps = _kernel()
    pursuit_id = await _a_pursuit(deps)
    await _hold(deps, pursuit_id)
    proposal_id = await _a_proposal(deps, await _a_collection(deps))

    said = await _refused_and_untouched(
        deps, pursuit_id, proposal_id, PursuitProposalCannotBeAdoptedError
    )

    assert "the pursuit is Held" in said


async def test_adopting_under_a_withdrawn_pursuit_is_refused_and_writes_nothing() -> None:
    deps = _kernel()
    pursuit_id = await _a_pursuit(deps)
    await bind_withdraw(deps)(
        WithdrawPursuit(pursuit_id=pursuit_id), principal_id=uuid4(), correlation_id=uuid4()
    )
    proposal_id = await _a_proposal(deps, await _a_collection(deps))

    said = await _refused_and_untouched(
        deps, pursuit_id, proposal_id, PursuitProposalCannotBeAdoptedError
    )

    assert "the pursuit is Stopped" in said


async def test_adopting_past_the_executions_budget_is_refused_and_writes_nothing() -> None:
    deps = _kernel()
    pursuit_id = await _a_pursuit(deps, limits={BudgetDimension.EXECUTIONS: 1})
    operation_id = await _a_collection(deps)
    await _adopt(deps, pursuit_id, await _a_proposal(deps, operation_id))
    second = await _a_proposal(deps, operation_id)

    said = await _refused_and_untouched(
        deps, pursuit_id, second, PursuitProposalCannotBeAdoptedError
    )

    assert "spent its budget of Executions" in said


async def test_adopting_is_refused_once_any_bounded_dimension_is_spent_not_only_executions() -> (
    None
):
    deps = _kernel()
    pursuit_id = await _a_pursuit(
        deps, limits={BudgetDimension.EXECUTIONS: 4, BudgetDimension.ROUNDS: 1}
    )
    await _hold(deps, pursuit_id)
    await bind_resume(deps)(
        ResumePursuit(pursuit_id=pursuit_id), principal_id=uuid4(), correlation_id=uuid4()
    )
    proposal_id = await _a_proposal(deps, await _a_collection(deps))

    said = await _refused_and_untouched(
        deps, pursuit_id, proposal_id, PursuitProposalCannotBeAdoptedError
    )

    assert "spent its budget of Rounds" in said


async def test_adopting_a_run_naming_a_place_the_pursuit_does_not_authorize_is_refused() -> None:
    deps = _kernel()
    pursuit_id = await _a_pursuit(deps, places=("19-bm",))
    proposal_id = await _a_proposal(deps, await _a_collection(deps), at="nersc")

    said = await _refused_and_untouched(
        deps, pursuit_id, proposal_id, PursuitProposalCannotBeAdoptedError
    )

    assert "run 0 names 'nersc' in 'at'" in said


async def test_adopting_a_run_of_an_operation_whose_place_use_is_undeclared_is_refused() -> None:
    deps = _kernel()
    pursuit_id = await _a_pursuit(deps)
    proposal_id = await _a_proposal(deps, await _a_collection(deps, declared=False))

    said = await _refused_and_untouched(
        deps, pursuit_id, proposal_id, PursuitProposalCannotBeAdoptedError
    )

    assert "nothing has declared which of its parameters name places" in said


async def test_adopting_the_same_proposal_twice_is_refused_by_counsel_and_writes_nothing() -> None:
    deps = _kernel()
    pursuit_id = await _a_pursuit(deps)
    proposal_id = await _a_proposal(deps, await _a_collection(deps))
    await _adopt(deps, pursuit_id, proposal_id)
    executions_before = _executions(deps)

    with pytest.raises(ProposalCannotBeAdoptedError):
        await _adopt(deps, pursuit_id, proposal_id)

    pursuit = await load_pursuit(deps.event_store, pursuit_id)
    assert pursuit is not None
    assert len(pursuit.adoptions) == 1
    assert _executions(deps) == executions_before
