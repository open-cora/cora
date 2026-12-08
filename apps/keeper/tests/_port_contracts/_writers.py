"""Append the events the two summary contracts read back.

Shared by every driver so both sides of each contract are fed the same
rows. Only the reading differs: one driver folds the store the
events went into, the other advances a projection over them first.

Not a check and not a driver, so it sits beside the contracts with a
leading underscore. `test_port_contracts_have_two_sides.py` counts every
module in this package as a contract and every file importing one as a
driver, and a helper counted as a contract would be one nothing drives.
"""

from datetime import datetime
from typing import Any, Final
from uuid import UUID, uuid4

from keeper.counsel.aggregates.inquiry import (
    INQUIRY_STREAM_TYPE,
    InquiryAnswered,
    InquiryClaimed,
    InquiryMade,
)
from keeper.counsel.aggregates.inquiry import to_payload as inquiry_payload
from keeper.counsel.aggregates.proposal import (
    PROPOSAL_STREAM_TYPE,
    PlanProposed,
    ProposalAdopted,
    ProposalMade,
    ProposalTaken,
    ProposedRun,
)
from keeper.counsel.aggregates.proposal import to_payload as proposal_payload
from keeper.custody.aggregates.dataset.events import DatasetRegistered
from keeper.custody.aggregates.dataset.events import to_payload as dataset_payload
from keeper.custody.aggregates.dataset.read import DATASET_STREAM_TYPE
from keeper.equipment.aggregates.device.events import (
    DeviceEvent,
    DeviceFaulted,
    DeviceRecovered,
    DeviceRegistered,
    DeviceRetired,
)
from keeper.equipment.aggregates.device.events import to_payload as device_payload
from keeper.equipment.aggregates.device.read import DEVICE_STREAM_TYPE
from keeper.execution.aggregates.execution.events import (
    ExecutionClaimed,
    ExecutionDispatched,
    ExecutionEnded,
    ExecutionEvent,
    ExecutionParked,
    ExecutionStepDone,
    ExecutionStepEngineAborted,
    ExecutionStepEngineCompleted,
    ExecutionStepEngineFailed,
    ExecutionStepEngineStarted,
    ExecutionStepHandedOff,
    ExecutionStepSkipped,
)
from keeper.execution.aggregates.execution.events import to_payload as walk_payload
from keeper.execution.aggregates.execution.read import EXECUTION_STREAM_TYPE
from keeper.execution.aggregates.execution.state import DispatchedStep
from keeper.execution.aggregates.operation.events import (
    OperationDefined,
    OperationDeviceUseDeclared,
    OperationEvent,
    OperationPlaceUseDeclared,
    OperationRetired,
)
from keeper.execution.aggregates.operation.events import to_payload as plan_payload
from keeper.execution.aggregates.operation.read import OPERATION_STREAM_TYPE
from keeper.execution.aggregates.operation.state import OperationName, PlaceUse
from keeper.execution.aggregates.procedure.events import ProcedureDefined, ProcedureRetired
from keeper.execution.aggregates.procedure.events import to_payload as procedure_payload
from keeper.execution.aggregates.procedure.read import PROCEDURE_STREAM_TYPE
from keeper.execution.aggregates.procedure.state import (
    ComposedStep,
    ProcedureBeamline,
    ProcedureName,
    RunStep,
    SetStep,
)
from keeper.execution.aggregates.setup.events import SetupDefined, SetupEvent, SetupRevised
from keeper.execution.aggregates.setup.events import to_payload as setup_payload
from keeper.execution.aggregates.setup.read import SETUP_STREAM_TYPE
from keeper.execution.aggregates.setup.state import SetupBeamline, SetupName
from keeper.infrastructure.ports.event_store import EventStore
from keeper.infrastructure.slices.envelope import to_new_event
from keeper.pursuit.aggregates.pursuit import (
    PURSUIT_STREAM_TYPE,
    PursuitEvent,
    PursuitResumed,
    PursuitRoundClosed,
    PursuitRoundOpened,
    PursuitStarted,
    PursuitWithdrawn,
    RoundOutcome,
)
from keeper.pursuit.aggregates.pursuit import to_payload as pursuit_payload
from keeper.shared.identifier import Identifier

_EMPTY_SCHEMA: Final[dict[str, Any]] = {
    "$schema": "https://json-schema.org/draft/2020-12/schema",
    "type": "object",
    "properties": {},
    "required": [],
}
"""The emptiest schema the stored subset will take.

This contract is about finding an operation, not about what one constrains, and
a schema large enough to be interesting would only make the rows harder
to read.
"""


class EventStoreOperationWriter:
    """Writes real operation events, the way the three handlers do.

    Four verbs, a definition, a declaration of device use, one of place
    use and a retirement. The last three append at whatever version the
    stream has reached, and refuse a stream that has none, so declaring or retiring
    an operation that was never defined fails here the way it would in
    the application rather than writing an orphan row.
    """

    def __init__(self, event_store: EventStore) -> None:
        self._event_store = event_store
        self._principal_id = uuid4()

    async def define(self, *, operation_id: UUID, name: OperationName, at: datetime) -> None:
        event = OperationDefined(
            operation_id=operation_id,
            operation_name=name.value,
            parameters_schema=dict(_EMPTY_SCHEMA),
            occurred_at=at,
        )
        await self._event_store.append(
            OPERATION_STREAM_TYPE,
            operation_id,
            0,
            [
                to_new_event(
                    event_type=type(event).__name__,
                    payload=plan_payload(event),
                    occurred_at=at,
                    event_id=uuid4(),
                    command_name="DefineOperation",
                    correlation_id=uuid4(),
                    principal_id=self._principal_id,
                )
            ],
        )

    async def declare(self, *, operation_id: UUID, drives_devices: bool, at: datetime) -> None:
        await self._after_definition(
            operation_id,
            OperationDeviceUseDeclared(
                operation_id=operation_id, drives_devices=drives_devices, occurred_at=at
            ),
            command_name="DeclareOperationDeviceUse",
        )

    async def declare_places(
        self, *, operation_id: UUID, place_use: PlaceUse, at: datetime
    ) -> None:
        await self._after_definition(
            operation_id,
            OperationPlaceUseDeclared(
                operation_id=operation_id,
                place_parameters=place_use.place_parameters,
                compute_place_parameters=place_use.compute_place_parameters,
                occurred_at=at,
            ),
            command_name="DeclareOperationPlaceUse",
        )

    async def retire(self, *, operation_id: UUID, at: datetime) -> None:
        await self._after_definition(
            operation_id,
            OperationRetired(operation_id=operation_id, occurred_at=at),
            command_name="RetireOperation",
        )

    async def _after_definition(
        self, operation_id: UUID, event: OperationEvent, *, command_name: str
    ) -> None:
        _rows, version = await self._event_store.load(OPERATION_STREAM_TYPE, operation_id)
        if version == 0:
            msg = f"operation {operation_id} was never defined, so nothing can follow it"
            raise LookupError(msg)
        await self._event_store.append(
            OPERATION_STREAM_TYPE,
            operation_id,
            version,
            [
                to_new_event(
                    event_type=type(event).__name__,
                    payload=plan_payload(event),
                    occurred_at=event.occurred_at,
                    event_id=uuid4(),
                    command_name=command_name,
                    correlation_id=uuid4(),
                    principal_id=self._principal_id,
                )
            ],
        )


class EventStoreDatasetWriter:
    """Writes real dataset events, the way the registering handler does.

    One verb, because the dataset contract's writer asks for one. It
    takes the execution and step ids rather than minting them, because the step is the
    thing the contract's filter selects on and a writer choosing it would
    leave every check unable to say which datasets it expected back.
    """

    def __init__(self, event_store: EventStore) -> None:
        self._event_store = event_store
        self._principal_id = uuid4()

    async def register(
        self,
        *,
        dataset_id: UUID,
        execution_id: UUID,
        step_id: UUID,
        external_ref: Identifier,
        at: datetime,
    ) -> None:
        event = DatasetRegistered(
            dataset_id=dataset_id,
            execution_id=execution_id,
            step_id=step_id,
            external_ref_scheme=external_ref.scheme,
            external_ref_value=external_ref.value,
            occurred_at=at,
        )
        await self._event_store.append(
            DATASET_STREAM_TYPE,
            dataset_id,
            0,
            [
                to_new_event(
                    event_type=type(event).__name__,
                    payload=dataset_payload(event),
                    occurred_at=at,
                    event_id=uuid4(),
                    command_name="RegisterDataset",
                    correlation_id=uuid4(),
                    principal_id=self._principal_id,
                )
            ],
        )


class EventStoreProposalWriter:
    """Writes real proposal events, the way the four handlers do.

    Four verbs: two open a proposal and two close one. Both closings
    append at version 1, which is what either genesis left behind, so
    either against a proposal that was never made fails here the way it
    would in the application rather than writing an orphan row.

    `make` takes the actor and the operation rather than minting them. The
    contract does not filter on either today, and a writer that chose
    them would leave a later check unable to say which proposals it
    expected back.
    """

    def __init__(self, event_store: EventStore) -> None:
        self._event_store = event_store
        self._principal_id = uuid4()

    async def make(
        self,
        *,
        proposal_id: UUID,
        actor_id: UUID,
        operation_id: UUID,
        at: datetime,
    ) -> None:
        event = ProposalMade(
            proposal_id=proposal_id,
            actor_id=actor_id,
            operation_id=operation_id,
            parameters={},
            occurred_at=at,
        )
        await self._append(proposal_id, 0, event, "MakeProposal", at)

    async def propose(
        self,
        *,
        proposal_id: UUID,
        actor_id: UUID,
        operation_ids: tuple[UUID, ...],
        at: datetime,
    ) -> None:
        event = PlanProposed(
            proposal_id=proposal_id,
            actor_id=actor_id,
            runs=tuple(
                ProposedRun(operation_id=operation_id, parameters={})
                for operation_id in operation_ids
            ),
            occurred_at=at,
        )
        await self._append(proposal_id, 0, event, "ProposePlan", at)

    async def take(
        self, *, proposal_id: UUID, execution_id: UUID, step_id: UUID, at: datetime
    ) -> None:
        event = ProposalTaken(
            proposal_id=proposal_id,
            execution_id=execution_id,
            step_id=step_id,
            occurred_at=at,
        )
        await self._append(proposal_id, 1, event, "TakeProposal", at)

    async def adopt(
        self, *, proposal_id: UUID, execution_id: UUID, step_id: UUID, at: datetime
    ) -> None:
        event = ProposalAdopted(
            proposal_id=proposal_id,
            execution_id=execution_id,
            step_id=step_id,
            occurred_at=at,
        )
        await self._append(proposal_id, 1, event, "AdoptProposal", at)

    async def _append(
        self,
        proposal_id: UUID,
        expected_version: int,
        event: ProposalMade | PlanProposed | ProposalTaken | ProposalAdopted,
        command_name: str,
        at: datetime,
    ) -> None:
        await self._event_store.append(
            PROPOSAL_STREAM_TYPE,
            proposal_id,
            expected_version,
            [
                to_new_event(
                    event_type=type(event).__name__,
                    payload=proposal_payload(event),
                    occurred_at=at,
                    event_id=uuid4(),
                    command_name=command_name,
                    correlation_id=uuid4(),
                    principal_id=self._principal_id,
                )
            ],
        )


class EventStoreInquiryWriter:
    """Writes real inquiry events, the way the three handlers do.

    Three verbs, and the versions they append at are the point. `claim`
    goes at 1 and `answer` at 1 or 2, because an inquiry may be answered
    without ever being claimed, so the writer counts what it has written
    rather than assuming a shape. A contract that could only build claimed
    inquiries would never exercise the state the read side most easily gets
    wrong.

    `make` takes the asker and the execution rather than minting them, for
    the reason the proposal writer gives: a writer that chose them would
    leave a later check unable to say which inquiries it expected back.
    """

    def __init__(self, event_store: EventStore) -> None:
        self._event_store = event_store
        self._principal_id = uuid4()
        self._versions: dict[UUID, int] = {}

    async def make(
        self,
        *,
        inquiry_id: UUID,
        actor_id: UUID,
        execution_id: UUID,
        objective: str,
        execution_step_count: int,
        at: datetime,
    ) -> None:
        event = InquiryMade(
            inquiry_id=inquiry_id,
            actor_id=actor_id,
            execution_id=execution_id,
            objective=objective,
            execution_step_count=execution_step_count,
            occurred_at=at,
        )
        await self._append(inquiry_id, event, "MakeInquiry", at)

    async def claim(self, *, inquiry_id: UUID, at: datetime) -> None:
        event = InquiryClaimed(inquiry_id=inquiry_id, occurred_at=at)
        await self._append(inquiry_id, event, "ClaimInquiry", at)

    async def answer(
        self,
        *,
        inquiry_id: UUID,
        conclusion: str,
        observed_step_count: int,
        execution_ended: bool,
        proposal_id: UUID | None,
        at: datetime,
    ) -> None:
        event = InquiryAnswered(
            inquiry_id=inquiry_id,
            conclusion=conclusion,
            observed_step_count=observed_step_count,
            execution_ended=execution_ended,
            proposal_id=proposal_id,
            occurred_at=at,
        )
        await self._append(inquiry_id, event, "AnswerInquiry", at)

    async def _append(
        self,
        inquiry_id: UUID,
        event: InquiryMade | InquiryClaimed | InquiryAnswered,
        command_name: str,
        at: datetime,
    ) -> None:
        expected_version = self._versions.get(inquiry_id, 0)
        await self._event_store.append(
            INQUIRY_STREAM_TYPE,
            inquiry_id,
            expected_version,
            [
                to_new_event(
                    event_type=type(event).__name__,
                    payload=inquiry_payload(event),
                    occurred_at=at,
                    event_id=uuid4(),
                    command_name=command_name,
                    correlation_id=uuid4(),
                    principal_id=self._principal_id,
                )
            ],
        )
        self._versions[inquiry_id] = expected_version + 1


class EventStoreDeviceWriter:
    """Writes real device events, the way the four handlers do.

    Four verbs, which is the most of any writer here, because this is
    the first aggregate a contract suite drives whose state machine has
    more than one edge. The three transitions all take the version they
    expect, so a recovery against a device that was never registered
    fails here the way it would in the application rather than writing
    an orphan row.

    Version is tracked per device rather than passed in, because a
    contract check moving one device through two transitions should read
    as a sequence of acts and not as arithmetic on a stream version.
    """

    def __init__(self, event_store: EventStore) -> None:
        self._event_store = event_store
        self._principal_id = uuid4()
        self._versions: dict[UUID, int] = {}

    async def register(
        self,
        *,
        device_id: UUID,
        external_ref: Identifier,
        device_name: str,
        at: datetime,
        beamline: str = "2-bm",
        group: str | None = None,
    ) -> None:
        await self._append(
            device_id,
            DeviceRegistered(
                device_id=device_id,
                external_ref_scheme=external_ref.scheme,
                external_ref_value=external_ref.value,
                device_name=device_name,
                beamline=beamline,
                group=group,
                occurred_at=at,
            ),
            "RegisterDevice",
            at,
        )

    async def fault(self, *, device_id: UUID, at: datetime) -> None:
        await self._append(
            device_id, DeviceFaulted(device_id=device_id, occurred_at=at), "FaultDevice", at
        )

    async def recover(self, *, device_id: UUID, at: datetime) -> None:
        await self._append(
            device_id, DeviceRecovered(device_id=device_id, occurred_at=at), "RecoverDevice", at
        )

    async def retire(self, *, device_id: UUID, at: datetime) -> None:
        await self._append(
            device_id, DeviceRetired(device_id=device_id, occurred_at=at), "RetireDevice", at
        )

    async def _append(
        self,
        device_id: UUID,
        event: DeviceEvent,
        command_name: str,
        at: datetime,
    ) -> None:
        version = self._versions.get(device_id, 0)
        await self._event_store.append(
            DEVICE_STREAM_TYPE,
            device_id,
            version,
            [
                to_new_event(
                    event_type=type(event).__name__,
                    payload=device_payload(event),
                    occurred_at=at,
                    event_id=uuid4(),
                    command_name=command_name,
                    correlation_id=uuid4(),
                    principal_id=self._principal_id,
                )
            ],
        )
        self._versions[device_id] = version + 1


class EventStoreProcedureWriter:
    """Writes real procedure events, the way the two handlers do.

    Two verbs, like the operation writer, and the retirement appends at
    version one for the same reason.

    The steps are moves and nothing else. A summary records how many
    there are and not what they do, so a run would add an operation
    stream this writer would then have to create for the parameters check
    it is not exercising.
    """

    def __init__(self, event_store: EventStore) -> None:
        self._event_store = event_store
        self._principal_id = uuid4()

    async def define(
        self,
        *,
        procedure_id: UUID,
        name: ProcedureName,
        steps: int,
        at: datetime,
        beamline: str = "2-bm",
    ) -> None:
        event = ProcedureDefined(
            procedure_id=procedure_id,
            procedure_name=name.value,
            beamline=ProcedureBeamline(beamline).value,
            steps=tuple(
                ComposedStep(id=uuid4(), step=SetStep(record=f"2bmb:m{i}", to=float(i)))
                for i in range(steps)
            ),
            occurred_at=at,
        )
        await self._event_store.append(
            PROCEDURE_STREAM_TYPE,
            procedure_id,
            0,
            [
                to_new_event(
                    event_type=type(event).__name__,
                    payload=procedure_payload(event),
                    occurred_at=at,
                    event_id=uuid4(),
                    command_name="DefineProcedure",
                    correlation_id=uuid4(),
                    principal_id=self._principal_id,
                )
            ],
        )

    async def retire(self, *, procedure_id: UUID, at: datetime) -> None:
        event = ProcedureRetired(procedure_id=procedure_id, occurred_at=at)
        await self._event_store.append(
            PROCEDURE_STREAM_TYPE,
            procedure_id,
            1,
            [
                to_new_event(
                    event_type=type(event).__name__,
                    payload=procedure_payload(event),
                    occurred_at=at,
                    event_id=uuid4(),
                    command_name="RetireProcedure",
                    correlation_id=uuid4(),
                    principal_id=self._principal_id,
                )
            ],
        )


class EventStoreSetupWriter:
    """Writes real setup events, the way the two handlers do.

    Two verbs, a definition and a revision. A revision appends at the
    version the setup is at and carries the next number, both counted
    here per setup, so a revision against a setup that was never defined
    fails here the way it would in the application rather than writing an
    orphan row.

    The documents are the smallest a setup may hold, one setting described
    by one property. A summary records neither, so a larger pair would only
    make the rows harder to read; each revision changes the value so that
    no two revisions of one setup say the same thing.
    """

    def __init__(self, event_store: EventStore) -> None:
        self._event_store = event_store
        self._principal_id = uuid4()
        self._revisions: dict[UUID, int] = {}

    async def define(
        self,
        *,
        setup_id: UUID,
        beamline: SetupBeamline,
        operation_id: UUID,
        name: SetupName,
        at: datetime,
    ) -> None:
        event = SetupDefined(
            setup_id=setup_id,
            beamline=beamline.value,
            operation_id=operation_id,
            setup_name=name.value,
            settings={"rotation-axis": 0.0},
            settings_schema=dict(_SETUP_SETTINGS_SCHEMA),
            occurred_at=at,
        )
        await self._append(setup_id, event, "DefineSetup", at)

    async def revise(self, *, setup_id: UUID, at: datetime) -> None:
        revision = self._revisions[setup_id] + 1
        event = SetupRevised(
            setup_id=setup_id,
            revision=revision,
            settings={"rotation-axis": float(revision)},
            settings_schema=dict(_SETUP_SETTINGS_SCHEMA),
            occurred_at=at,
        )
        await self._append(setup_id, event, "ReviseSetup", at)

    async def _append(
        self, setup_id: UUID, event: SetupEvent, command_name: str, at: datetime
    ) -> None:
        version = self._revisions.get(setup_id, 0)
        await self._event_store.append(
            SETUP_STREAM_TYPE,
            setup_id,
            version,
            [
                to_new_event(
                    event_type=type(event).__name__,
                    payload=setup_payload(event),
                    occurred_at=at,
                    event_id=uuid4(),
                    command_name=command_name,
                    correlation_id=uuid4(),
                    principal_id=self._principal_id,
                )
            ],
        )
        self._revisions[setup_id] = version + 1


_SETUP_SETTINGS_SCHEMA: Final[dict[str, Any]] = {
    "$schema": "https://json-schema.org/draft/2020-12/schema",
    "type": "object",
    "properties": {"rotation-axis": {"type": "number"}},
}
"""The smallest settings schema a setup may hold: one setting, typed."""


__all__ = [
    "EventStoreDatasetWriter",
    "EventStoreDeviceWriter",
    "EventStoreInquiryWriter",
    "EventStoreOperationWriter",
    "EventStoreProcedureWriter",
    "EventStoreProposalWriter",
    "EventStorePursuitWriter",
    "EventStoreSetupWriter",
]


class EventStoreExecutionWriter:
    """Writes real execution events, the way the four handlers do.

    Four verbs, because four are enough to reach every column: the
    genesis sets the procedure and the step count, a claim and a step
    each move the status, and an ending moves it to its terminal. Which
    of the four step events is used does not matter to a summary, which
    records that a step was reported and not how it ended, so the done
    one stands for all of them.

    The version is tracked here rather than passed in, because an execution
    takes any number of steps and a caller counting appends would be
    keeping the store's bookkeeping on its behalf.
    """

    def __init__(self, event_store: EventStore) -> None:
        self._event_store = event_store
        self._principal_id = uuid4()
        self._versions: dict[UUID, int] = {}

    async def dispatch(
        self,
        *,
        execution_id: UUID,
        procedure_id: UUID,
        steps: list[str],
        at: datetime,
        beamline: str = "2-bm",
        step_ids: list[UUID] | None = None,
        runs: list[bool] | None = None,
        routines: list[str] | None = None,
    ) -> None:
        """Dispatch an execution, optionally with step ids the caller knows.

        `step_ids` exists for the contracts that go on to name a step
        from outside, which a dataset does. Minted here when it is not
        given, because most callers only care that the steps exist.

        `runs` says which of the steps ask an engine to run, and they
        all do unless a caller says otherwise. It is here because what a
        step was composed to do is what decides whether missing data is
        a gap, and a contract that cannot compose a move cannot check
        that a move is never one.

        `routines` names the engine routines the execution needs, which
        is what the work intake filters on. Empty unless a caller says
        otherwise, and deliberately not derived from `runs`: the two
        answer different questions, and a contract about the filter has
        to be able to state the names rather than have them invented.
        """
        chosen = step_ids if step_ids is not None else [uuid4() for _ in steps]
        composed = await self._composed_steps(
            procedure_id,
            runs if runs is not None else [True] * len(steps),
            at,
            beamline,
        )
        await self._append(
            execution_id,
            event=ExecutionDispatched(
                execution_id=execution_id,
                procedure_id=procedure_id,
                procedure_name="align_then_scan",
                beamline=beamline,
                steps=[
                    DispatchedStep(id=step_id, describes=text, procedure_step_id=definition)
                    for step_id, text, definition in zip(chosen, steps, composed, strict=True)
                ],
                routines=list(routines if routines is not None else ()),
                occurred_at=at,
            ),
            command_name="DispatchExecution",
        )

    async def _composed_steps(
        self, procedure_id: UUID, runs: list[bool], at: datetime, beamline: str
    ) -> list[UUID]:
        """The composed steps of the cited procedure, defining it if nothing has.

        A dispatched step points at the step it was composed from, and
        that pointer is how a reader tells a run from a move. This used
        to mint one per step and define nothing, so the pointer led
        nowhere: anything following it saw a facility whose steps were
        all of no kind at all, and the gap listing read it as a facility
        with no runs in it to miss.

        Defined once per procedure and loaded afterwards, because
        several executions of one procedure is the ordinary case and a
        second append at version zero would be refused. A later dispatch
        of a different length is refused loudly here rather than padded,
        since a procedure does not change shape between its executions
        and a harness quietly inventing steps is how a contract comes to
        pass against something nothing dispatches.
        """
        stored, version = await self._event_store.load(PROCEDURE_STREAM_TYPE, procedure_id)
        if version > 0:
            existing = [UUID(str(raw["id"])) for raw in stored[0].payload["steps"]]
            if len(existing) != len(runs):
                msg = (
                    f"procedure {procedure_id} was composed with {len(existing)} steps "
                    f"and is being dispatched with {len(runs)}"
                )
                raise ValueError(msg)
            return existing

        composed = [uuid4() for _ in runs]
        event = ProcedureDefined(
            procedure_id=procedure_id,
            procedure_name=ProcedureName("align_then_scan").value,
            beamline=ProcedureBeamline(beamline).value,
            steps=tuple(
                ComposedStep(
                    id=step_id,
                    step=RunStep(operation_id=uuid4(), scopes=(f"2bmb:m{index}",))
                    if opens_a_run
                    else SetStep(record=f"2bmb:m{index}", to=float(index)),
                )
                for index, (step_id, opens_a_run) in enumerate(zip(composed, runs, strict=True))
            ),
            occurred_at=at,
        )
        await self._event_store.append(
            PROCEDURE_STREAM_TYPE,
            procedure_id,
            0,
            [
                to_new_event(
                    event_type=type(event).__name__,
                    payload=procedure_payload(event),
                    occurred_at=at,
                    event_id=uuid4(),
                    command_name="DefineProcedure",
                    correlation_id=uuid4(),
                    principal_id=self._principal_id,
                )
            ],
        )
        return composed

    async def claim(self, *, execution_id: UUID, at: datetime) -> None:
        await self._append(
            execution_id,
            event=ExecutionClaimed(execution_id=execution_id, occurred_at=at),
            command_name="ClaimExecution",
        )

    async def step(
        self,
        *,
        execution_id: UUID,
        index: int,
        at: datetime,
        engine_reference: str | None = None,
        step_id: UUID | None = None,
        skipped: bool = False,
    ) -> None:
        """Report one step, and the run it opened when it opened one.

        `engine_reference` defaults to nothing, which is a step that
        opened no run. The summary contract does not care either way;
        the step contract is entirely about which steps named one.

        `skipped` reports the step as passed over instead of done. It
        exists because a run step that was never reached should not be
        read as a run whose data went missing, and the only way to say
        that is to report the outcome that means it never ran.

        A reference arrives as a separate event from a separate client,
        and that is the point rather than an inconvenience. Driving a
        step says how it ended; only watching the engine says what it
        called the run. So a fixture that names a run writes the
        watcher's event too, which is the shape a beamline produces.
        """
        if engine_reference is not None:
            if step_id is None:
                raise ValueError(
                    "naming a run needs the step id, because a watcher reports "
                    "against the id and only a driver knows the index"
                )
            await self._append(
                execution_id,
                event=ExecutionStepEngineStarted(
                    execution_id=execution_id,
                    step_id=step_id,
                    engine_reference=engine_reference,
                    occurred_at=at,
                ),
                command_name="ReportStepRun",
            )
        ending = (
            ExecutionStepSkipped(execution_id=execution_id, index=index, occurred_at=at)
            if skipped
            else ExecutionStepDone(
                execution_id=execution_id,
                index=index,
                engine_reference=None,
                occurred_at=at,
            )
        )
        await self._append(execution_id, event=ending, command_name="ReportExecutionStep")

    async def run_opened(
        self,
        *,
        execution_id: UUID,
        step_id: UUID,
        at: datetime,
        engine_reference: str | None = None,
    ) -> None:
        """Say a watcher saw a run open on one step, named or not.

        `step` emits this for itself when it is given a reference, which
        is the common case and keeps those fixtures short. This exists
        for the case that has no reference to give: an engine that
        publishes no identifier still opens runs, and a listing that
        inferred the run from the name would never see them.
        """
        await self._append(
            execution_id,
            event=ExecutionStepEngineStarted(
                execution_id=execution_id,
                step_id=step_id,
                engine_reference=engine_reference,
                occurred_at=at,
            ),
            command_name="ReportStepRun",
        )

    async def hand_off(
        self, *, execution_id: UUID, index: int, at: datetime, engine_reference: str = "task-1"
    ) -> None:
        """Report one step handed off, naming the work that is still running."""
        await self._append(
            execution_id,
            event=ExecutionStepHandedOff(
                execution_id=execution_id,
                index=index,
                engine_reference=engine_reference,
                occurred_at=at,
            ),
            command_name="ReportExecutionStep",
        )

    async def park(self, *, execution_id: UUID, at: datetime) -> None:
        await self._append(
            execution_id,
            event=ExecutionParked(execution_id=execution_id, occurred_at=at),
            command_name="ParkExecution",
        )

    async def run_ended(
        self, *, execution_id: UUID, step_id: UUID, at: datetime, how: str = "Completed"
    ) -> None:
        """Say a watcher saw the run on one step end, the way `how` names.

        One of the three engine words for an ending. A word rather than
        three methods, because the contracts that use this differ only in
        which ending they write, and the event class chosen here is the
        whole of what they are comparing.
        """
        endings = {
            "Completed": ExecutionStepEngineCompleted,
            "Aborted": ExecutionStepEngineAborted,
            "Failed": ExecutionStepEngineFailed,
        }
        await self._append(
            execution_id,
            event=endings[how](execution_id=execution_id, step_id=step_id, occurred_at=at),
            command_name="ReportStepRun",
        )

    async def end(self, *, execution_id: UUID, at: datetime) -> None:
        await self._append(
            execution_id,
            event=ExecutionEnded(execution_id=execution_id, occurred_at=at),
            command_name="EndExecution",
        )

    async def _append(
        self,
        execution_id: UUID,
        *,
        event: ExecutionEvent,
        command_name: str,
    ) -> None:
        version = self._versions.get(execution_id, 0)
        await self._event_store.append(
            EXECUTION_STREAM_TYPE,
            execution_id,
            version,
            [
                to_new_event(
                    event_type=type(event).__name__,
                    payload=walk_payload(event),
                    occurred_at=event.occurred_at,
                    event_id=uuid4(),
                    command_name=command_name,
                    correlation_id=uuid4(),
                    principal_id=self._principal_id,
                )
            ],
        )
        self._versions[execution_id] = version + 1


class EventStorePursuitWriter:
    """Writes real pursuit events, the way the handlers do.

    Five verbs where the inquiry writer has three, and the reason is the
    same one that made this contract worth its own suite: a pursuit's
    status goes backwards, so a writer that could only build a forward
    sequence would never reach the state the read side most easily gets
    wrong.

    Versions are counted rather than assumed, for the reason they are next
    door. A pursuit may be held, resumed and held again any number of
    times before it is withdrawn, so there is no fixed version any verb
    lands at.

    `start` takes the author, the goal and the beamline rather than
    minting them, because a writer that chose them would leave a later
    check unable to say which pursuits it expected back.

    There is no verb for a charge. Nothing on the summary row moves when
    one lands, and a writer offering one would invite a check on a column
    that does not exist.
    """

    def __init__(self, event_store: EventStore) -> None:
        self._event_store = event_store
        self._principal_id = uuid4()
        self._versions: dict[UUID, int] = {}

    async def start(
        self,
        *,
        pursuit_id: UUID,
        actor_id: UUID,
        goal: str,
        beamline: str,
        at: datetime,
    ) -> None:
        event = PursuitStarted(
            pursuit_id=pursuit_id,
            actor_id=actor_id,
            goal=goal,
            beamline=beamline,
            scopes=("2bmb:det:",),
            budget={"Rounds": 8},
            occurred_at=at,
        )
        await self._append(pursuit_id, event, "StartPursuit", at)

    async def open_round(
        self,
        *,
        pursuit_id: UUID,
        round_index: int,
        at: datetime,
        inquiry_id: UUID | None = None,
    ) -> None:
        event = PursuitRoundOpened(
            pursuit_id=pursuit_id,
            round_index=round_index,
            execution_id=uuid4(),
            inquiry_id=inquiry_id or uuid4(),
            occurred_at=at,
        )
        await self._append(pursuit_id, event, "OpenPursuitRound", at)

    async def close_round(
        self, *, pursuit_id: UUID, round_index: int, outcome: RoundOutcome, at: datetime
    ) -> None:
        advancing = outcome is RoundOutcome.ADVANCED
        event = PursuitRoundClosed(
            pursuit_id=pursuit_id,
            round_index=round_index,
            outcome=outcome.value,
            proposal_id=uuid4() if advancing else None,
            dispatched_id=uuid4() if advancing else None,
            occurred_at=at,
        )
        await self._append(pursuit_id, event, "ClosePursuitRound", at)

    async def resume(self, *, pursuit_id: UUID, at: datetime) -> None:
        event = PursuitResumed(pursuit_id=pursuit_id, actor_id=uuid4(), occurred_at=at)
        await self._append(pursuit_id, event, "ResumePursuit", at)

    async def withdraw(self, *, pursuit_id: UUID, at: datetime) -> None:
        event = PursuitWithdrawn(pursuit_id=pursuit_id, actor_id=uuid4(), occurred_at=at)
        await self._append(pursuit_id, event, "WithdrawPursuit", at)

    async def _append(
        self,
        pursuit_id: UUID,
        event: PursuitEvent,
        command_name: str,
        at: datetime,
    ) -> None:
        expected_version = self._versions.get(pursuit_id, 0)
        await self._event_store.append(
            PURSUIT_STREAM_TYPE,
            pursuit_id,
            expected_version,
            [
                to_new_event(
                    event_type=type(event).__name__,
                    payload=pursuit_payload(event),
                    occurred_at=at,
                    event_id=uuid4(),
                    command_name=command_name,
                    correlation_id=uuid4(),
                    principal_id=self._principal_id,
                )
            ],
        )
        self._versions[pursuit_id] = expected_version + 1
