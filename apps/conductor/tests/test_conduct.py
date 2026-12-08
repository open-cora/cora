"""A walk holds each claim for one step, stops where one does not finish, and says so."""

from __future__ import annotations

import pytest

from conductor.claims import Claim, Ledger
from conductor.conduct import conduct
from conductor.outcomes import (
    EXECUTION_STEP_CAUSE_MAX_LENGTH,
    Broke,
    Declined,
    Done,
    HandedOff,
    Refused,
    Skipped,
)
from conductor.procedure import Procedure, Step
from conductor.seams import Citation, ReferenceNotCarriedError
from tests._fakes import (
    CollectingRecording,
    RecordingControl,
    RecordingRefusedError,
    RecordingRunning,
    repertoire_of,
)

EXECUTION = "an-execution"


def _cites() -> list[Citation]:
    """The keeper's ids for the three steps below, in their order.

    The middle one is the run, so it is the only one that ever
    reaches an engine. The other two are here because `conduct` takes one
    per step and refuses a list that does not line up.
    """
    return [
        Citation(execution_id=EXECUTION, step_id=step_id)
        for step_id in ("step-one", "step-two", "step-three")
    ]


def _procedure() -> Procedure:
    return Procedure(
        name="align_then_scan",
        steps=(
            Step.setting(record="2bmb:m1", value=0.0),
            Step(routine="tomo_scan", claim=Claim.over("2bmb:m1", "2bmb:cam1:")),
            Step.setting(record="2bmb:m2", value=5.0),
        ),
    )


def test_walk_over_free_hardware_finishes_every_step() -> None:
    control, engine = RecordingControl(), RecordingRunning()
    walk = conduct(_procedure(), running=repertoire_of(control, engine))
    assert walk.finished
    assert walk.tally() == {"Done": 3}
    assert control.moves == [("2bmb:m1", 0.0), ("2bmb:m2", 5.0)]


def test_walk_carries_keepers_own_ids_into_the_engine() -> None:
    """Both of them, and the step's own rather than the procedure's.

    This is what makes a run attributable. A reporter watching the same
    engine reads exactly this pair off the start document, and a run
    without it is one it files nowhere.
    """
    engine = RecordingRunning()

    conduct(
        _procedure(),
        running=repertoire_of(RecordingControl(), engine),
        cites=_cites(),
    )

    routine, _, cites = engine.asked[0]
    assert (routine, cites) == (
        "tomo_scan",
        Citation(execution_id=EXECUTION, step_id="step-two"),
    )


def test_a_walk_outside_any_dispatch_carries_no_ids_at_all() -> None:
    """A procedure run from a terminal belongs to no execution.

    Inventing ids to fill the keys would put a claim in somebody else's
    permanent record that nothing in the keeper answers to, and whatever
    watches that engine would go looking for a step that was never
    dispatched. Carrying none says what is true: somebody ran this by
    hand.
    """
    engine = RecordingRunning()

    conduct(_procedure(), running=repertoire_of(RecordingControl(), engine))

    assert [cites for _, _, cites in engine.asked] == [None]


def test_a_citation_list_of_the_wrong_length_is_refused_before_anything_runs() -> None:
    """Zipping to the shorter of the two would file runs against wrong steps.

    That reads as a plausible record, so nothing downstream could catch
    it. A procedure with three steps and two citations is a caller bug
    and is worth one length check to turn into a message.
    """
    control = RecordingControl()

    with pytest.raises(ValueError, match="citations"):
        conduct(
            _procedure(),
            running=repertoire_of(control, RecordingRunning()),
            cites=_cites()[:2],
        )

    assert control.moves == []


def test_walk_keeps_what_the_engine_said_without_reading_it() -> None:
    """Every step answers now, so the engine's word is picked out by its reference.

    A set answers too, with a word of the control adapter's own and no
    reference, because no engine was asked and there is nothing out
    there that named the run.
    """
    engine = RecordingRunning(says="success")
    walk = conduct(_procedure(), running=repertoire_of(RecordingControl(), engine))
    ran = [o.ran for o in walk.outcomes if isinstance(o, Done) and o.ran]
    engines = [r for r in ran if r.engine_reference is not None]
    assert [r.said for r in engines] == ["success"]
    assert engines[0].engine_reference == "engine-uid-for-tomo_scan"
    assert all(r.said == "arrived" for r in ran if r.engine_reference is None)


def test_walk_releases_a_claim_so_a_later_step_can_take_it() -> None:
    ledger = Ledger()
    walk = conduct(
        _procedure(), running=repertoire_of(RecordingControl(), RecordingRunning()), ledger=ledger
    )
    assert walk.finished
    assert ledger.holders() == frozenset()


def test_walk_is_refused_where_another_holder_has_the_hardware() -> None:
    ledger = Ledger()
    ledger.acquire("somebody_else", Claim.over("2bmb:m1.RBV"))
    walk = conduct(
        _procedure(), running=repertoire_of(RecordingControl(), RecordingRunning()), ledger=ledger
    )
    assert not walk.finished
    first = walk.outcomes[0]
    assert isinstance(first, Refused)
    assert first.holder == "somebody_else"


def test_walk_refused_at_its_first_step_skips_the_rest() -> None:
    ledger = Ledger()
    ledger.acquire("somebody_else", Claim.over("2bmb:m1"))
    walk = conduct(
        _procedure(), running=repertoire_of(RecordingControl(), RecordingRunning()), ledger=ledger
    )
    assert walk.tally() == {"Refused": 1, "Skipped": 2}


def test_walk_does_not_ask_the_engine_for_a_step_it_never_reached() -> None:
    ledger = Ledger()
    ledger.acquire("somebody_else", Claim.over("2bmb:m1"))
    engine = RecordingRunning()
    conduct(_procedure(), running=repertoire_of(RecordingControl(), engine), ledger=ledger)
    assert engine.asked == []


def test_walk_stops_where_a_seam_raises_and_keeps_the_cause() -> None:
    control = RecordingControl(breaks_on="2bmb:m1")
    walk = conduct(_procedure(), running=repertoire_of(control, RecordingRunning()))
    broke = walk.outcomes[0]
    assert isinstance(broke, Broke)
    assert (broke.cause, broke.message) == ("TimeoutError", "2bmb:m1 did not get there")
    assert walk.tally() == {"Broke": 1, "Skipped": 2}


@pytest.mark.parametrize(
    ("raised", "named"),
    [
        (type("\u00dcberFault", (RuntimeError,), {})("the engine refused"), "RuntimeError"),
        (type("F" * (EXECUTION_STEP_CAUSE_MAX_LENGTH + 1), (TimeoutError,), {})(), "TimeoutError"),
        (type("Fault Line", (OSError,), {})(), "OSError"),
    ],
    ids=["named outside ascii", "named past the bound", "named with a space"],
)
def test_a_break_whose_class_keeper_would_refuse_names_its_nearest_base(
    raised: BaseException, named: str
) -> None:
    """A cause the keeper refuses stops the walk at the report and strands the execution."""
    broke = Broke.of("set 2bmb:m1 to 1.0", raised)

    assert (broke.cause, broke.message) == (named, str(raised))


@pytest.mark.parametrize(
    ("raised", "named"),
    [
        (
            ReferenceNotCarriedError(routine="tomo_scan", asked=None, got=None),
            "ReferenceNotCarriedError",
        ),
        (
            type("F" * EXECUTION_STEP_CAUSE_MAX_LENGTH, (TimeoutError,), {})(),
            "F" * EXECUTION_STEP_CAUSE_MAX_LENGTH,
        ),
    ],
    ids=["a class of this package", "named at the bound"],
)
def test_a_break_whose_class_keeper_takes_names_the_class_itself(
    raised: BaseException, named: str
) -> None:
    assert Broke.of("run tomo_scan", raised).cause == named


def test_walk_releases_the_claim_of_a_step_that_broke() -> None:
    ledger = Ledger()
    conduct(
        _procedure(),
        running=repertoire_of(RecordingControl(breaks_on="2bmb:m1"), RecordingRunning()),
        ledger=ledger,
    )
    assert ledger.holders() == frozenset()


def test_walk_stops_where_the_engine_raises() -> None:
    walk = conduct(
        _procedure(),
        running=repertoire_of(RecordingControl(), RecordingRunning(breaks_on="tomo_scan")),
    )
    assert walk.tally() == {"Done": 1, "Broke": 1, "Skipped": 1}


def test_a_routine_the_engine_was_never_given_is_declined_rather_than_called_a_fault() -> None:
    """Which routines a deployment runs is configuration, not health.

    Reported as `Broke`, this reads downstream as a beamline that needs
    looking at, and the thinker refers a broken step to a person. The
    engine is fine. It was asked for something it does not do.
    """
    walk = conduct(
        _procedure(),
        running=repertoire_of(RecordingControl(), RecordingRunning(declines="tomo_scan")),
    )
    declined = walk.outcomes[1]
    assert isinstance(declined, Declined)
    assert declined.routine == "tomo_scan"
    assert walk.tally() == {"Done": 1, "Declined": 1, "Skipped": 1}


def test_a_declined_step_stops_the_walk_and_releases_what_it_held() -> None:
    ledger = Ledger()
    walk = conduct(
        _procedure(),
        running=repertoire_of(RecordingControl(), RecordingRunning(declines="tomo_scan")),
        ledger=ledger,
    )
    assert isinstance(walk.outcomes[1], Declined)
    assert isinstance(walk.outcomes[2], Skipped)
    assert ledger.holders() == frozenset()


def test_walk_stops_where_the_engine_did_not_carry_keepers_ids() -> None:
    """An engine that drops them records a run nothing can attribute.

    The walk would otherwise report `Done` for every step while each
    run it opened went into the engine's catalogue anonymous, and the
    only place that could have been noticed is here.
    """
    walk = conduct(
        _procedure(),
        running=repertoire_of(
            RecordingControl(),
            RecordingRunning(answers_with=Citation(execution_id="something", step_id="else")),
        ),
        cites=_cites(),
    )
    broke = walk.outcomes[1]
    assert isinstance(broke, Broke)
    assert broke.cause == "ReferenceNotCarriedError"
    assert walk.tally() == {"Done": 1, "Broke": 1, "Skipped": 1}


def test_a_walk_gives_its_ledger_back_so_the_next_one_over_the_same_motor_runs() -> None:
    """Why two walks in a row do not collide, and why the refusal needs a hand.

    It is the release that does this rather than the hold: every step
    gives its claim back on the way out, so a second walk over the same
    devices is not refused and no step of a single walk can meet a
    holder. One conductor cannot therefore produce a `Refused` at all,
    which is why the one below is set up by taking a hold first. What
    that stands in for is a process embedding a walk beside something
    else holding the same ledger.
    """
    ledger = Ledger()

    first = conduct(
        _procedure(), running=repertoire_of(RecordingControl(), RecordingRunning()), ledger=ledger
    )
    assert first.finished
    assert ledger.holders() == frozenset(), "a finished walk holds nothing"

    second = conduct(
        _procedure(), running=repertoire_of(RecordingControl(), RecordingRunning()), ledger=ledger
    )
    assert second.finished, "the same devices again, and nothing in the way"

    ledger.acquire("a_scan_still_running", Claim.over("2bmb:m1"))
    third = conduct(
        _procedure(), running=repertoire_of(RecordingControl(), RecordingRunning()), ledger=ledger
    )
    assert isinstance(third.outcomes[0], Refused)


def test_skipped_steps_are_reported_rather_than_left_out() -> None:
    ledger = Ledger()
    ledger.acquire("somebody_else", Claim.over("2bmb:m1"))
    walk = conduct(
        _procedure(), running=repertoire_of(RecordingControl(), RecordingRunning()), ledger=ledger
    )
    assert len(walk.outcomes) == 3
    assert [type(o).__name__ for o in walk.outcomes] == ["Refused", "Skipped", "Skipped"]
    assert isinstance(walk.outcomes[2], Skipped)


def test_a_walk_says_nothing_until_its_first_step_has_ended() -> None:
    """It announced its whole step list first, and no longer needs to.

    The reason was that a reader given only a prefix cannot tell a walk
    that finished early from one that stopped being heard from. The keeper
    holds the list now, written onto the execution at dispatch, so
    sending it back would tell the record what it wrote.
    """
    told = CollectingRecording()
    conduct(
        _procedure(),
        running=repertoire_of(RecordingControl(), RecordingRunning()),
        reporting=told,
    )
    assert told.order[0] == "step_ended"


def test_a_walk_reports_each_outcome_as_its_step_ends() -> None:
    told = CollectingRecording()
    conduct(
        _procedure(),
        running=repertoire_of(RecordingControl(), RecordingRunning()),
        reporting=told,
    )
    assert [index for index, _ in told.stepped] == [0, 1, 2]
    assert all(isinstance(outcome, Done) for _, outcome in told.stepped)
    assert told.order == ["step_ended", "step_ended", "step_ended", "walk_ended"]


def test_a_walk_reports_the_steps_it_skipped_as_well_as_the_ones_it_ran() -> None:
    """The record has to show the whole procedure, not the part that happened."""
    ledger = Ledger()
    ledger.acquire("somebody_else", Claim.over("2bmb:m1"))
    told = CollectingRecording()
    conduct(
        _procedure(),
        running=repertoire_of(RecordingControl(), RecordingRunning()),
        ledger=ledger,
        reporting=told,
    )
    assert [type(outcome).__name__ for _, outcome in told.stepped] == [
        "Refused",
        "Skipped",
        "Skipped",
    ]
    assert told.ended


def test_a_walk_reports_one_ending_and_only_one() -> None:
    """Nothing here names a record any more.

    A report used to carry the walk's own reference, because the walk
    was what opened the record. It is bound before `conduct` is called
    now, so a step report is an index and an ending is a fact with no
    arguments at all.
    """
    told = CollectingRecording()
    walk = conduct(
        _procedure(),
        running=repertoire_of(RecordingControl(), RecordingRunning()),
        reporting=told,
    )
    assert walk.tally() == {"Done": 3}
    assert told.ended == 1


def test_a_walk_stops_where_nothing_can_be_told_about_it() -> None:
    """An adapter that means to survive an outage swallows its own."""
    told = CollectingRecording(refuses_step=1)
    with pytest.raises(RecordingRefusedError):
        conduct(
            _procedure(),
            running=repertoire_of(RecordingControl(), RecordingRunning()),
            reporting=told,
        )
    assert told.ended == 0


def test_a_recording_failure_is_not_recorded_as_the_step_breaking() -> None:
    """The move arrived. Only the telling failed, and Broke would say otherwise."""
    control = RecordingControl()
    told = CollectingRecording(refuses_step=0)
    with pytest.raises(RecordingRefusedError):
        conduct(_procedure(), running=repertoire_of(control, RecordingRunning()), reporting=told)
    assert control.moves == [("2bmb:m1", 0.0)]
    assert told.stepped == []


def test_a_walk_told_of_no_recording_still_returns_everything_it_did() -> None:
    walk = conduct(_procedure(), running=repertoire_of(RecordingControl(), RecordingRunning()))
    assert walk.finished
    assert walk.tally() == {"Done": 3}


def test_a_step_whose_work_outlives_the_bound_is_handed_off_and_not_done() -> None:
    engine = RecordingRunning(hands_off="tomo_scan", hands_off_as="globus-task-9")
    walk = conduct(_procedure(), running=repertoire_of(RecordingControl(), engine))

    handed = walk.outcomes[1]
    assert isinstance(handed, HandedOff)
    assert handed.reference == "globus-task-9"


def test_a_walk_parks_at_handed_off_work_rather_than_skipping_the_steps_after_it() -> None:
    """The next step assumed the work finished, so the walk stops; the work may
    yet finish, so the steps after it are left to a later walk rather than
    reported skipped."""
    control, engine = RecordingControl(), RecordingRunning(hands_off="tomo_scan")
    walk = conduct(_procedure(), running=repertoire_of(control, engine))

    assert [type(outcome) for outcome in walk.outcomes] == [Done, HandedOff]
    assert walk.parked
    assert not walk.finished
    assert control.moves == [("2bmb:m1", 0.0)], "nothing after the handoff was driven"


def test_a_parked_walk_tells_the_record_it_parked_and_not_that_it_ended() -> None:
    told = CollectingRecording()
    engine = RecordingRunning(hands_off="tomo_scan")

    conduct(_procedure(), running=repertoire_of(RecordingControl(), engine), reporting=told)

    assert told.order == ["step_ended", "step_ended", "walk_parked"]
    assert [index for index, _ in told.stepped] == [0, 1]
    assert (told.parked, told.ended) == (1, 0)


def test_a_walk_that_hands_off_nothing_ends_rather_than_parks() -> None:
    told = CollectingRecording()

    walk = conduct(
        _procedure(),
        running=repertoire_of(RecordingControl(), RecordingRunning()),
        reporting=told,
    )

    assert not walk.parked
    assert (told.parked, told.ended) == (0, 1)


def test_a_walk_taken_back_starts_after_the_steps_already_reported() -> None:
    """The steps before `start` were reported by the walk that parked, and
    driving one again would move hardware the record says already moved."""
    told = CollectingRecording()
    control, engine = RecordingControl(), RecordingRunning()

    walk = conduct(
        _procedure(),
        running=repertoire_of(control, engine),
        reporting=told,
        cites=_cites(),
        start=2,
    )

    assert control.moves == [("2bmb:m2", 5.0)]
    assert engine.asked == []
    assert [index for index, _ in told.stepped] == [2]
    assert told.order[-1] == "walk_ended"
    assert walk.finished
    assert walk.tally() == {"Done": 1}


def test_a_walk_taken_back_carries_each_steps_own_citation() -> None:
    engine = RecordingRunning()

    conduct(
        _procedure(),
        running=repertoire_of(RecordingControl(), engine),
        cites=_cites(),
        start=1,
    )

    assert [cites for _, _, cites in engine.asked] == [
        Citation(execution_id=EXECUTION, step_id="step-two")
    ]


def test_a_walk_that_begins_stopped_skips_every_step_left_and_ends() -> None:
    """What a walk does when the work an earlier one handed off did not
    complete: the record it leaves is the one a stop at a failure leaves."""
    told = CollectingRecording()
    control, engine = RecordingControl(), RecordingRunning()

    walk = conduct(
        _procedure(),
        running=repertoire_of(control, engine),
        reporting=told,
        start=2,
        stopped=True,
    )

    assert control.moves == []
    assert engine.asked == []
    assert [(index, type(outcome)) for index, outcome in told.stepped] == [(2, Skipped)]
    assert (told.parked, told.ended) == (0, 1)
    assert not walk.finished


def test_a_walk_taken_back_after_its_last_step_ends_at_once() -> None:
    """A walk that handed off its last step parks too, and the walk that takes
    it back has nothing left to drive and only the ending to send."""
    told = CollectingRecording()

    walk = conduct(
        _procedure(),
        running=repertoire_of(RecordingControl(), RecordingRunning()),
        reporting=told,
        start=3,
    )

    assert walk.outcomes == ()
    assert told.order == ["walk_ended"]


@pytest.mark.parametrize("start", [-1, 4], ids=["before the first", "past the end"])
def test_a_start_outside_the_procedure_is_refused(start: int) -> None:
    told = CollectingRecording()
    with pytest.raises(ValueError, match="cannot start"):
        conduct(
            _procedure(),
            running=repertoire_of(RecordingControl(), RecordingRunning()),
            reporting=told,
            start=start,
        )
    assert told.order == []


def test_handed_off_work_is_told_to_the_record_as_it_happens() -> None:
    told = CollectingRecording()
    engine = RecordingRunning(hands_off="tomo_scan", hands_off_as="globus-task-9")

    conduct(_procedure(), running=repertoire_of(RecordingControl(), engine), reporting=told)

    reported = [outcome for _, outcome in told.stepped if isinstance(outcome, HandedOff)]
    assert [outcome.reference for outcome in reported] == ["globus-task-9"]


class _AtAStation(RecordingRunning):
    """An engine that can say where it drives, as a real one does."""

    def __init__(self, *station: str, **kwargs: object) -> None:
        super().__init__(**kwargs)  # type: ignore[arg-type]
        self._station = station

    @property
    def station(self) -> tuple[str, ...]:
        return self._station


def test_a_step_claiming_a_station_the_engine_does_not_drive_is_declined() -> None:
    """The drift the claim ledger cannot see and nothing else refused.

    Measured at this facility: a conductor was repointed from its
    simulator to the station, and the confirmed procedure, which could
    not then be retired, went on claiming the simulator. The step ran. It locked
    a namespace nobody was serving, scanned the station, and reported
    success.
    """
    walk = conduct(
        _procedure(),
        running=repertoire_of(RecordingControl(), _AtAStation("19bm:")),
    )

    declined = walk.outcomes[1]
    assert isinstance(declined, Declined)
    assert "2bmb:m1" in declined.cause
    assert "19bm:" in declined.cause


def test_a_step_claiming_the_station_its_engine_drives_runs() -> None:
    """The ordinary case, which must not be made harder by the check."""
    engine = _AtAStation("2bmb:")
    walk = conduct(_procedure(), running=repertoire_of(RecordingControl(), engine))

    assert walk.finished
    assert walk.tally() == {"Done": 3}


def test_a_step_claiming_a_namespace_its_station_names_beside_the_servers_own_runs() -> None:
    """The motors a scan turns are rarely served under the scan server's name.

    At 19-BM the server is under `19bm:` and every motor under
    `19bmSoft:` or `19bmHXP:`. A station read as its first namespace
    alone declines every honest claim on one of them.
    """
    engine = _AtAStation("19bm:", "2bmb:")
    walk = conduct(_procedure(), running=repertoire_of(RecordingControl(), engine))

    assert walk.finished
    assert walk.tally() == {"Done": 3}


def test_a_step_claiming_outside_every_namespace_of_its_station_is_declined() -> None:
    """A station of several names is still a fence, and the drift it exists for is still refused."""
    engine = _AtAStation("19bm:", "19bmSoft:", "19bmHXP:")
    walk = conduct(_procedure(), running=repertoire_of(RecordingControl(), engine))

    declined = walk.outcomes[1]
    assert isinstance(declined, Declined)
    assert "['2bmb:cam1:', '2bmb:m1']" in declined.cause
    assert "['19bm:', '19bmSoft:', '19bmHXP:']" in declined.cause
    assert engine.asked == [], "nothing reached the engine"


def test_a_step_claiming_partly_outside_its_station_is_declined_naming_only_the_stray_scope() -> (
    None
):
    """One scope outside is enough, and the cause points at it rather than at the whole claim."""
    engine = _AtAStation("2bmb:cam1:", "19bmSoft:")
    walk = conduct(_procedure(), running=repertoire_of(RecordingControl(), engine))

    declined = walk.outcomes[1]
    assert isinstance(declined, Declined)
    assert "claims ['2bmb:m1']" in declined.cause


def test_an_engine_that_names_no_station_is_not_measured_against_one() -> None:
    """A transfer engine drives nothing here and has nowhere to compare.

    Its steps declare that they drive no device, so there is no claim
    either, and a check that insisted on a station would refuse every
    step whose work happens at another facility.
    """
    walk = conduct(_procedure(), running=repertoire_of(RecordingControl(), RecordingRunning()))

    assert walk.finished
    assert walk.tally() == {"Done": 3}


def test_a_declined_station_releases_the_claim_it_never_took() -> None:
    ledger = Ledger()
    conduct(
        _procedure(),
        running=repertoire_of(RecordingControl(), _AtAStation("19bm:")),
        ledger=ledger,
    )

    assert ledger.holders() == frozenset()
