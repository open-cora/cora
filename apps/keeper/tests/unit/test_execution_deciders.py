"""The three decisions an execution's write side makes.

One file for three deciders rather than three, because two of them are
four lines and the third is the only one with anything to say. What it
has to say is the detail table: each outcome carries its own fields and
no others, which is the one rule here that a caller can get wrong in a
way the type system does not catch.

The refusal order in the step decider is pinned deliberately. An execution
that has ended is refused before its index is looked at, because a
caller told its index was out of range would go hunting an off-by-one
that is not there.
"""

from datetime import UTC, datetime
from uuid import UUID, uuid4

import pytest

from keeper.execution.aggregates.execution import (
    EXECUTION_STEP_CAUSE_MAX_LENGTH,
    DispatchedStep,
    Execution,
    ExecutionAlreadyEndedError,
    ExecutionAlreadyExistsError,
    ExecutionCannotBeClaimedError,
    ExecutionClaimed,
    ExecutionDispatched,
    ExecutionEnded,
    ExecutionEvent,
    ExecutionNotFoundError,
    ExecutionSetupsPinned,
    ExecutionStepAlreadyReportedError,
    ExecutionStepBroken,
    ExecutionStepDone,
    ExecutionStepHandedOff,
    ExecutionStepOutOfRangeError,
    ExecutionStepRefused,
    ExecutionStepSkipped,
    InvalidStepReportError,
    PinnedSetup,
    SetupPin,
    StepOutcome,
    evolve,
    fold,
)
from keeper.execution.aggregates.operation import (
    Operation,
    OperationCannotBeCitedError,
    OperationName,
    OperationStatus,
)
from keeper.execution.aggregates.procedure import (
    ComposedStep,
    Procedure,
    ProcedureBeamline,
    ProcedureCannotBeDispatchedError,
    ProcedureName,
    ProcedureStatus,
    ProcedureStep,
    RunStep,
    SetStep,
    runs_operation,
)
from keeper.execution.aggregates.setup import (
    Setup,
    SetupBeamline,
    SetupCannotBePinnedError,
    SetupName,
)
from keeper.execution.features.claim_execution import ClaimExecution
from keeper.execution.features.claim_execution import decide as decide_claim
from keeper.execution.features.dispatch_execution import DispatchExecution, DispatchExecutionContext
from keeper.execution.features.dispatch_execution import decide as decide_dispatch
from keeper.execution.features.end_execution import EndExecution
from keeper.execution.features.end_execution import decide as decide_end
from keeper.execution.features.report_step import ReportExecutionStep
from keeper.execution.features.report_step import decide as decide_step

pytestmark = pytest.mark.unit

_NOW = datetime(2026, 9, 23, 9, 30, tzinfo=UTC)
_ID = UUID(int=1)
_PROCEDURE_ID = UUID(int=7)
_STEP_ID = UUID(int=8)
_PLAN_ID = UUID(int=9)
_OTHER_PLAN_ID = UUID(int=10)
_PROCESS_ID = UUID(int=11)
_STEPS = ("set 2bmb:m1 to 0.0", "run tomo_scan", "set 2bmb:m2 to 5.0")
_ROUTINES = {_PLAN_ID: "tomo_scan", _OTHER_PLAN_ID: "flat_field", _PROCESS_ID: "process"}
_PROCESS_SCHEMA = {
    "$schema": "https://json-schema.org/draft/2020-12/schema",
    "type": "object",
    "properties": {"config": {"type": "string"}, "override": {"type": "object"}},
}
"""The one operation here that takes a setup, because it declares both parameters."""


def _live(*, ended: bool = False, reported: tuple[int, ...] = ()) -> Execution:
    events: list[object] = [
        ExecutionDispatched(
            execution_id=_ID,
            procedure_id=_PROCEDURE_ID,
            procedure_name="align_then_scan",
            beamline="2-bm",
            steps=[
                DispatchedStep(id=uuid4(), describes=text, procedure_step_id=uuid4())
                for text in _STEPS
            ],
            routines=["tomo_scan"],
            occurred_at=_NOW,
        )
    ]
    events.extend(
        ExecutionStepSkipped(execution_id=_ID, index=index, occurred_at=_NOW) for index in reported
    )
    if ended:
        events.append(ExecutionEnded(execution_id=_ID, occurred_at=_NOW))
    state = fold(events)  # pyright: ignore[reportArgumentType]
    assert state is not None
    return state


def _report(**overrides: object) -> ReportExecutionStep:
    fields: dict[str, object] = {
        "execution_id": _ID,
        "index": 0,
        "outcome": StepOutcome.DONE,
    }
    fields.update(overrides)
    return ReportExecutionStep(**fields)  # pyright: ignore[reportArgumentType]


def _procedure(
    *steps: ProcedureStep,
    beamline: str = "2-bm",
    status: ProcedureStatus = ProcedureStatus.ACTIVE,
    retired: frozenset[UUID] = frozenset(),
    setups: tuple[Setup, ...] = (),
) -> DispatchExecutionContext:
    composed = tuple(
        ComposedStep(id=uuid4(), step=step)
        for step in (steps if steps else (SetStep(record="2bmb:m1", to=0.0),))
    )
    cited = {
        operation_id
        for operation_id in (runs_operation(step.step) for step in composed)
        if operation_id is not None
    }
    return DispatchExecutionContext(
        procedure=Procedure(
            id=_PROCEDURE_ID,
            name=ProcedureName("align_then_scan"),
            beamline=ProcedureBeamline(beamline),
            steps=composed,
            status=status,
        ),
        operations={
            operation_id: Operation(
                id=operation_id,
                name=OperationName(_ROUTINES[operation_id]),
                parameters_schema=_PROCESS_SCHEMA if operation_id == _PROCESS_ID else {},
                status=(
                    OperationStatus.RETIRED if operation_id in retired else OperationStatus.ACTIVE
                ),
            )
            for operation_id in cited
        },
        setups={(setup.operation_id, setup.name): setup for setup in setups},
    )


def _genesis(events: list[ExecutionEvent]) -> ExecutionDispatched:
    """The first event a dispatch decides, which is always its genesis."""
    genesis = events[0]
    assert isinstance(genesis, ExecutionDispatched)
    return genesis


def test_dispatching_a_walk_on_an_empty_stream_emits_one_event() -> None:
    context = _procedure(SetStep(record="2bmb:m1", to=0.0))
    events = decide_dispatch(
        None,
        DispatchExecution(procedure_id=_PROCEDURE_ID),
        context=context,
        now=_NOW,
        new_id=_ID,
        step_ids=[_STEP_ID],
    )
    assert events == [
        ExecutionDispatched(
            execution_id=_ID,
            procedure_id=_PROCEDURE_ID,
            procedure_name="align_then_scan",
            beamline="2-bm",
            steps=[
                DispatchedStep(
                    id=_STEP_ID,
                    describes="set 2bmb:m1 to 0.0",
                    procedure_step_id=context.procedure.steps[0].id,
                )
            ],
            routines=[],
            occurred_at=_NOW,
        )
    ]


def test_dispatching_with_the_wrong_number_of_step_ids_is_a_caller_bug() -> None:
    """Not a domain refusal. The handler mints one id per step off the
    procedure it just read, so a mismatch means that handler is wrong
    rather than that a caller sent something bad."""
    with pytest.raises(ValueError, match="one id per step"):
        decide_dispatch(
            None,
            DispatchExecution(procedure_id=_PROCEDURE_ID),
            context=_procedure(
                SetStep(record="2bmb:m1", to=0.0),
                SetStep(record="2bmb:m2", to=5.0),
            ),
            now=_NOW,
            new_id=_ID,
            step_ids=[_STEP_ID],
        )


def test_the_dispatched_walk_copies_the_procedures_steps_in_order() -> None:
    """The execution's own record has to be readable after the thing driving
    it has gone, so the steps are copied rather than only cited."""
    events = decide_dispatch(
        None,
        DispatchExecution(procedure_id=_PROCEDURE_ID),
        context=_procedure(
            SetStep(record="2bmb:m1", to=0.0),
            SetStep(record="2bmb:m2", to=5.0),
        ),
        now=_NOW,
        new_id=_ID,
        step_ids=[uuid4(), uuid4()],
    )
    assert [step.describes for step in _genesis(events).steps] == [
        "set 2bmb:m1 to 0.0",
        "set 2bmb:m2 to 5.0",
    ]


def test_every_dispatched_step_cites_the_composed_step_it_came_from() -> None:
    """The one machine-readable thing a step carries, beside its id.

    Counsel joins a proposal to the step that took it and compares the
    operation that step runs; without this the comparison would have to index
    into the procedure's own list, which is a correspondence nothing
    checks. A set cites one too: what a step was asked to do is the
    definition's to say, whichever kind it is.
    """
    context = _procedure(
        SetStep(record="2bmb:m1", to=0.0),
        RunStep(operation_id=_PLAN_ID, parameters={}, scopes=("2bmb:det:",)),
    )
    events = decide_dispatch(
        None,
        DispatchExecution(procedure_id=_PROCEDURE_ID),
        context=context,
        now=_NOW,
        new_id=_ID,
        step_ids=[uuid4(), uuid4()],
    )
    assert [step.procedure_step_id for step in _genesis(events).steps] == [
        composed.id for composed in context.procedure.steps
    ]


def test_a_dispatch_copies_the_routine_each_run_step_cites() -> None:
    """Copied rather than cited, for the reason the beamline is.

    The work intake filters a page of executions on this to find the ones
    a conductor can actually run, and a reference followed per row cannot
    answer a filter.

    The steps are deliberately in the opposite order to the names, so the
    assertion fails if the sort is dropped rather than passing on the
    order the procedure happened to be composed in.
    """
    events = decide_dispatch(
        None,
        DispatchExecution(procedure_id=_PROCEDURE_ID),
        context=_procedure(
            RunStep(operation_id=_PLAN_ID, parameters={}, scopes=("2bmb:det:",)),
            SetStep(record="2bmb:m1", to=0.0),
            RunStep(operation_id=_OTHER_PLAN_ID, parameters={}, scopes=("2bmb:det:",)),
        ),
        now=_NOW,
        new_id=_ID,
        step_ids=[uuid4(), uuid4(), uuid4()],
    )
    assert _genesis(events).routines == ["flat_field", "tomo_scan"]


def test_a_dispatch_of_sets_alone_cites_no_routine_at_all() -> None:
    """Which is what makes such an execution claimable by a conductor with
    no engine, and by every other one as well."""
    events = decide_dispatch(
        None,
        DispatchExecution(procedure_id=_PROCEDURE_ID),
        context=_procedure(
            SetStep(record="2bmb:m1", to=0.0),
            SetStep(record="2bmb:m2", to=5.0),
        ),
        now=_NOW,
        new_id=_ID,
        step_ids=[uuid4(), uuid4()],
    )
    assert _genesis(events).routines == []


def test_a_dispatch_running_one_routine_twice_names_it_once() -> None:
    """A procedure running one operation at twenty sample positions is one
    routine to the intake, and the payload has to render the same on every
    replay."""
    events = decide_dispatch(
        None,
        DispatchExecution(procedure_id=_PROCEDURE_ID),
        context=_procedure(
            RunStep(operation_id=_PLAN_ID, parameters={"x": 1}, scopes=("2bmb:det:",)),
            RunStep(operation_id=_PLAN_ID, parameters={"x": 2}, scopes=("2bmb:det:",)),
        ),
        now=_NOW,
        new_id=_ID,
        step_ids=[uuid4(), uuid4()],
    )
    assert _genesis(events).routines == ["tomo_scan"]


def test_a_dispatch_copies_the_beamline_the_procedure_was_composed_for() -> None:
    """Copied rather than cited, because the work intake filters a page
    of executions on it and a reference cannot be followed per row."""
    events = decide_dispatch(
        None,
        DispatchExecution(procedure_id=_PROCEDURE_ID),
        context=_procedure(SetStep(record="7bmb:m1", to=0.0), beamline="7-bm"),
        now=_NOW,
        new_id=_ID,
        step_ids=[_STEP_ID],
    )
    assert _genesis(events).beamline == "7-bm"


def test_a_dispatched_step_is_named_apart_from_the_step_it_cites() -> None:
    """Two ids on one step, and they are not interchangeable: one names
    this traversal's step and the other the definition every traversal of
    the procedure shares."""
    context = _procedure(SetStep(record="2bmb:m1", to=0.0))
    events = decide_dispatch(
        None,
        DispatchExecution(procedure_id=_PROCEDURE_ID),
        context=context,
        now=_NOW,
        new_id=_ID,
        step_ids=[_STEP_ID],
    )
    (step,) = _genesis(events).steps
    assert step.id == _STEP_ID
    assert step.procedure_step_id != _STEP_ID


def test_dispatching_a_walk_onto_a_live_stream_is_refused() -> None:
    with pytest.raises(ExecutionAlreadyExistsError):
        decide_dispatch(
            _live(),
            DispatchExecution(procedure_id=_PROCEDURE_ID),
            context=_procedure(),
            now=_NOW,
            new_id=_ID,
            step_ids=[uuid4()],
        )


def test_dispatching_a_retired_procedure_is_refused_with_its_status() -> None:
    """An execution nobody will claim waits forever, and looks exactly like
    one that is merely waiting."""
    with pytest.raises(ProcedureCannotBeDispatchedError) as caught:
        decide_dispatch(
            None,
            DispatchExecution(procedure_id=_PROCEDURE_ID),
            context=_procedure(status=ProcedureStatus.RETIRED),
            now=_NOW,
            new_id=_ID,
            step_ids=[uuid4()],
        )
    assert caught.value.procedure_id == _PROCEDURE_ID
    assert caught.value.status is ProcedureStatus.RETIRED


def test_dispatching_an_active_procedure_that_runs_a_retired_operation_is_refused() -> None:
    """The case retiring the operation alone leaves behind. The refusal
    names the operation, because that is the fact the caller acts on.

    The retired operation is the second run, after an active one, so a
    check that looked only at the first cited operation would let this
    dispatch through."""
    with pytest.raises(OperationCannotBeCitedError) as caught:
        decide_dispatch(
            None,
            DispatchExecution(procedure_id=_PROCEDURE_ID),
            context=_procedure(
                RunStep(operation_id=_PLAN_ID, parameters={}, scopes=("2bmb:det:",)),
                RunStep(operation_id=_OTHER_PLAN_ID, parameters={}, scopes=("2bmb:det:",)),
                retired=frozenset({_OTHER_PLAN_ID}),
            ),
            now=_NOW,
            new_id=_ID,
            step_ids=[uuid4(), uuid4()],
        )
    assert caught.value.operation_id == _OTHER_PLAN_ID
    assert caught.value.status is OperationStatus.RETIRED


def test_a_retired_procedure_is_refused_before_its_operations_are_asked_about() -> None:
    """The procedure is the thing the dispatch named, so its own status is
    the answer the caller hears when both are retired."""
    with pytest.raises(ProcedureCannotBeDispatchedError):
        decide_dispatch(
            None,
            DispatchExecution(procedure_id=_PROCEDURE_ID),
            context=_procedure(
                RunStep(operation_id=_PLAN_ID, parameters={}, scopes=("2bmb:det:",)),
                status=ProcedureStatus.RETIRED,
                retired=frozenset({_PLAN_ID}),
            ),
            now=_NOW,
            new_id=_ID,
            step_ids=[uuid4()],
        )


def _a_setup(
    *, revision: int = 1, describes: tuple[str, ...] = ("rotation-axis", "binning")
) -> Setup:
    return Setup(
        id=UUID(int=12),
        beamline=SetupBeamline("2-bm"),
        operation_id=_PROCESS_ID,
        name=SetupName("tomo-default"),
        settings={name: 1 for name in describes},
        settings_schema={
            "$schema": "https://json-schema.org/draft/2020-12/schema",
            "type": "object",
            "properties": {name: {"type": "number"} for name in describes},
        },
        revision=revision,
    )


def _processing(**override: object) -> RunStep:
    parameters: dict[str, object] = {"config": "tomo-default"}
    if override:
        parameters["override"] = override
    return RunStep(operation_id=_PROCESS_ID, parameters=parameters, scopes=("2bmb:det:",))


def test_dispatching_a_run_that_names_a_setup_pins_the_revision_it_found() -> None:
    """A second event, after the genesis and in the same list, naming the
    dispatched step rather than the composed one."""
    events = decide_dispatch(
        None,
        DispatchExecution(procedure_id=_PROCEDURE_ID),
        context=_procedure(_processing(binning=2), setups=(_a_setup(revision=3),)),
        now=_NOW,
        new_id=_ID,
        step_ids=[_STEP_ID],
    )

    genesis, pinned = events
    assert isinstance(genesis, ExecutionDispatched)
    assert pinned == ExecutionSetupsPinned(
        execution_id=_ID,
        pins=(SetupPin(step_id=_STEP_ID, setup=PinnedSetup(setup_id=UUID(int=12), revision=3)),),
        occurred_at=_NOW,
    )


def test_a_dispatch_none_of_whose_runs_takes_a_setup_emits_the_genesis_alone() -> None:
    """No pinning event with nothing in it: an execution that pinned nothing
    reads exactly as one dispatched before setups existed."""
    events = decide_dispatch(
        None,
        DispatchExecution(procedure_id=_PROCEDURE_ID),
        context=_procedure(
            RunStep(operation_id=_PLAN_ID, parameters={"config": "x"}, scopes=("2bmb:det:",))
        ),
        now=_NOW,
        new_id=_ID,
        step_ids=[_STEP_ID],
    )

    assert [type(event) for event in events] == [ExecutionDispatched]


def test_only_the_steps_that_take_a_setup_are_pinned_each_by_its_own_id() -> None:
    step_ids = [uuid4(), uuid4(), uuid4(), uuid4()]
    events = decide_dispatch(
        None,
        DispatchExecution(procedure_id=_PROCEDURE_ID),
        context=_procedure(
            SetStep(record="2bmb:m1", to=0.0),
            _processing(),
            RunStep(operation_id=_PLAN_ID, parameters={}, scopes=("2bmb:det:",)),
            _processing(binning=4),
            setups=(_a_setup(),),
        ),
        now=_NOW,
        new_id=_ID,
        step_ids=step_ids,
    )

    pinned = events[1]
    assert isinstance(pinned, ExecutionSetupsPinned)
    assert [pin.step_id for pin in pinned.pins] == [step_ids[1], step_ids[3]]


def test_a_run_naming_a_setup_the_beamline_does_not_hold_cannot_be_pinned() -> None:
    """A conflict rather than a malformed request: the step was accepted
    when its procedure was defined, and the same dispatch goes through once
    a setup holds the name."""
    with pytest.raises(SetupCannotBePinnedError) as caught:
        decide_dispatch(
            None,
            DispatchExecution(procedure_id=_PROCEDURE_ID),
            context=_procedure(SetStep(record="2bmb:m1", to=0.0), _processing()),
            now=_NOW,
            new_id=_ID,
            step_ids=[uuid4(), uuid4()],
        )

    assert caught.value.index == 1
    assert "tomo-default" in caught.value.reason
    assert "2-bm" in caught.value.reason


def test_an_override_the_latest_revision_no_longer_describes_cannot_be_pinned() -> None:
    """Checked against the revision latest at dispatch, not the one the
    procedure was defined beside, which is the case a revision that drops a
    setting leaves behind."""
    with pytest.raises(SetupCannotBePinnedError) as caught:
        decide_dispatch(
            None,
            DispatchExecution(procedure_id=_PROCEDURE_ID),
            context=_procedure(
                _processing(binning=2),
                setups=(_a_setup(revision=2, describes=("rotation-axis",)),),
            ),
            now=_NOW,
            new_id=_ID,
            step_ids=[_STEP_ID],
        )

    assert "binning" in caught.value.reason
    assert "revision 2" in caught.value.reason


def test_a_retired_operation_is_refused_before_its_setup_is_looked_for() -> None:
    """A setup serves an operation, so a refusal about the operation is the
    one the caller has to act on first."""
    with pytest.raises(OperationCannotBeCitedError):
        decide_dispatch(
            None,
            DispatchExecution(procedure_id=_PROCEDURE_ID),
            context=_procedure(_processing(), retired=frozenset({_PROCESS_ID})),
            now=_NOW,
            new_id=_ID,
            step_ids=[_STEP_ID],
        )


def test_claiming_a_dispatched_walk_emits_one_event() -> None:
    events = decide_claim(_live(), ClaimExecution(execution_id=_ID), now=_NOW)
    assert events == [ExecutionClaimed(execution_id=_ID, occurred_at=_NOW)]


def test_claiming_a_walk_twice_is_refused() -> None:
    """Two drivers each believing they own one traversal. Nothing here
    can stop the second from moving a motor; refusing keeps the
    disagreement in the log rather than only at the beamline."""
    claimed = evolve(_live(), ExecutionClaimed(execution_id=_ID, occurred_at=_NOW))
    with pytest.raises(ExecutionCannotBeClaimedError):
        decide_claim(claimed, ClaimExecution(execution_id=_ID), now=_NOW)


def test_claiming_a_walk_that_was_never_dispatched_is_refused() -> None:
    with pytest.raises(ExecutionNotFoundError):
        decide_claim(None, ClaimExecution(execution_id=_ID), now=_NOW)


def test_claiming_a_walk_that_already_ended_is_refused() -> None:
    with pytest.raises(ExecutionCannotBeClaimedError):
        decide_claim(_live(ended=True), ClaimExecution(execution_id=_ID), now=_NOW)


@pytest.mark.parametrize(
    ("command", "expected"),
    [
        (
            _report(outcome=StepOutcome.DONE, engine_reference="uid-7"),
            ExecutionStepDone(
                execution_id=_ID, index=0, engine_reference="uid-7", occurred_at=_NOW
            ),
        ),
        (
            _report(outcome=StepOutcome.DONE),
            ExecutionStepDone(execution_id=_ID, index=0, engine_reference=None, occurred_at=_NOW),
        ),
        (
            _report(outcome=StepOutcome.REFUSED),
            ExecutionStepRefused(execution_id=_ID, index=0, occurred_at=_NOW),
        ),
        (
            _report(outcome=StepOutcome.BROKEN, cause="TimeoutError"),
            ExecutionStepBroken(execution_id=_ID, index=0, cause="TimeoutError", occurred_at=_NOW),
        ),
        (
            _report(outcome=StepOutcome.SKIPPED),
            ExecutionStepSkipped(execution_id=_ID, index=0, occurred_at=_NOW),
        ),
        (
            _report(outcome=StepOutcome.HANDED_OFF, engine_reference="globus-task-9"),
            ExecutionStepHandedOff(
                execution_id=_ID, index=0, engine_reference="globus-task-9", occurred_at=_NOW
            ),
        ),
    ],
    ids=[
        "done with a run",
        "done with no run",
        "refused",
        "broken",
        "skipped",
        "handed off",
    ],
)
def test_each_outcome_produces_its_own_event(
    command: ReportExecutionStep, expected: object
) -> None:
    assert decide_step(_live(), command, now=_NOW) == [expected]


@pytest.mark.parametrize(
    ("command", "stray"),
    [
        (_report(outcome=StepOutcome.DONE, cause="TimeoutError"), "cause"),
        (_report(outcome=StepOutcome.SKIPPED, engine_reference="uid-7"), "engine_reference"),
        (_report(outcome=StepOutcome.REFUSED, cause="TimeoutError"), "cause"),
        (_report(outcome=StepOutcome.REFUSED, engine_reference="uid-7"), "engine_reference"),
        (
            _report(
                outcome=StepOutcome.HANDED_OFF, engine_reference="globus-task-9", cause="Timeout"
            ),
            "cause",
        ),
    ],
    ids=[
        "done with a cause",
        "skipped with a run",
        "refused with a cause",
        "refused with a run",
        "handed off with a cause",
    ],
)
def test_a_detail_from_another_outcome_is_refused(command: ReportExecutionStep, stray: str) -> None:
    with pytest.raises(InvalidStepReportError, match=stray):
        decide_step(_live(), command, now=_NOW)


def test_a_break_that_does_not_name_what_was_raised_is_refused() -> None:
    with pytest.raises(InvalidStepReportError, match="raised"):
        decide_step(_live(), _report(outcome=StepOutcome.BROKEN), now=_NOW)


@pytest.mark.parametrize(
    "cause",
    [
        "TimeoutError: no reply from 2bmb:m1",
        "builtins.TimeoutError",
        "Timeout Error",
        "9Lives",
        "TimeoutError\n",
        " TimeoutError",
        "\u00dcberError",
        "",
        "E" * (EXECUTION_STEP_CAUSE_MAX_LENGTH + 1),
    ],
    ids=[
        "followed by its message",
        "qualified by its module",
        "holding a space",
        "starting with a digit",
        "ending in a newline",
        "starting with a space",
        "outside ascii",
        "empty",
        "one past the bound",
    ],
)
def test_a_break_whose_cause_is_more_than_a_class_name_is_refused(cause: str) -> None:
    with pytest.raises(InvalidStepReportError, match="class name"):
        decide_step(_live(), _report(outcome=StepOutcome.BROKEN, cause=cause), now=_NOW)


@pytest.mark.parametrize(
    "cause",
    ["TimeoutError", "_Fault2", "E" * EXECUTION_STEP_CAUSE_MAX_LENGTH],
    ids=["a class name", "an underscore and a digit", "at the bound"],
)
def test_a_break_whose_cause_is_a_class_name_records_it_whole(cause: str) -> None:
    assert decide_step(_live(), _report(outcome=StepOutcome.BROKEN, cause=cause), now=_NOW) == [
        ExecutionStepBroken(execution_id=_ID, index=0, cause=cause, occurred_at=_NOW)
    ]


def test_a_refused_cause_is_not_quoted_back_in_the_refusal() -> None:
    """The refusal travels to whatever logs it, and the text is what is being kept out."""
    cause = "OSError: [Errno 2] No such file: /home/someone/scan_0001.h5"
    with pytest.raises(InvalidStepReportError) as refused:
        decide_step(_live(), _report(outcome=StepOutcome.BROKEN, cause=cause), now=_NOW)

    assert "/home/someone" not in str(refused.value)


def test_a_handed_off_step_that_names_no_reference_is_refused() -> None:
    """Without one the record says work began somewhere and gives no way to ask where."""
    with pytest.raises(InvalidStepReportError, match="still running"):
        decide_step(_live(), _report(outcome=StepOutcome.HANDED_OFF), now=_NOW)


def test_reporting_a_step_of_a_walk_that_was_never_recorded_is_refused() -> None:
    with pytest.raises(ExecutionNotFoundError):
        decide_step(None, _report(), now=_NOW)


@pytest.mark.parametrize("index", [-1, 3, 99], ids=["before", "just past", "far past"])
def test_reporting_a_step_the_walk_does_not_have_is_refused(index: int) -> None:
    with pytest.raises(ExecutionStepOutOfRangeError):
        decide_step(_live(), _report(index=index), now=_NOW)


def test_reporting_a_step_twice_is_refused_rather_than_taken_as_a_correction() -> None:
    with pytest.raises(ExecutionStepAlreadyReportedError):
        decide_step(_live(reported=(1,)), _report(index=1), now=_NOW)


def test_steps_out_of_order_are_accepted() -> None:
    """A driver executions in order, so out-of-order arrival means retries raced."""
    events = decide_step(_live(), _report(index=2), now=_NOW)
    assert events == [
        ExecutionStepDone(execution_id=_ID, index=2, engine_reference=None, occurred_at=_NOW)
    ]


def test_an_ended_walk_refuses_a_step_before_looking_at_its_index() -> None:
    """The closed execution is the useful fact; an index complaint would mislead."""
    with pytest.raises(ExecutionAlreadyEndedError):
        decide_step(_live(ended=True), _report(index=99), now=_NOW)


def test_ending_a_walk_that_reported_every_step_emits_one_event() -> None:
    assert decide_end(_live(reported=(0, 1, 2)), EndExecution(execution_id=_ID), now=_NOW) == [
        ExecutionEnded(execution_id=_ID, occurred_at=_NOW)
    ]


def test_ending_a_walk_whose_steps_are_unreported_is_allowed() -> None:
    """Otherwise the only executions that could be closed are the ones not needing it."""
    assert decide_end(_live(), EndExecution(execution_id=_ID), now=_NOW) == [
        ExecutionEnded(execution_id=_ID, occurred_at=_NOW)
    ]


def test_ending_a_walk_that_was_never_recorded_is_refused() -> None:
    with pytest.raises(ExecutionNotFoundError):
        decide_end(None, EndExecution(execution_id=uuid4()), now=_NOW)


def test_ending_a_walk_twice_is_refused() -> None:
    with pytest.raises(ExecutionAlreadyEndedError):
        decide_end(_live(ended=True), EndExecution(execution_id=_ID), now=_NOW)
