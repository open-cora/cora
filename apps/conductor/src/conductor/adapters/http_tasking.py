"""The keeper's HTTP API, which is the only way in, as the one seam it answers.

The keeper holds no registry of conductors and dials nothing. Everything this
conductor learns and everything it reports leaves through the surface any
other client uses, which is what `seams.Tasking` means by every call going
out and none coming in.

## One seam, where there were two

A second one registered a dataset, and it went with the capability
rather than with this module: a conductor records how its own steps
went and nothing about where the data they produced is kept. The
argument is in `seams`, and the short of it is that reading an address
needs no claim and no walk, so it belongs to whatever watches the
engine.

## Six verbs over five routes

    cancellations
             GET  /executions?beamline=&status=Parked
             GET  /executions/{execution_id}
             GET  /procedures/{procedure_id}
             GET  /operations/{operation_id}
    take     GET  /executions?beamline=&status=Ready
             GET  /executions?beamline=&status=Dispatched&wait=
             GET  /procedures/{procedure_id}
             GET  /operations/{operation_id}
             GET  /setups/{setup_id}?revision=
    claim    POST /executions/{execution_id}/claim
    report   POST /executions/{execution_id}/steps
    park     POST /executions/{execution_id}/park
    finish   POST /executions/{execution_id}/end

`take` asks twice, and the order is the policy. Ready work first, and
without holding: a walk that parked at a transfer is taken back before
anything new starts, so a plan in flight finishes rather than waiting
behind every dispatch made after it. Then dispatched work, held. Only the
second holds, because what wakes a held request is a dispatch landing,
and a parked execution becomes ready by changing rather than by landing:
a hold on ready work would sleep to its ceiling every time. So ready work
is found at the next ask, at once after a walk and at most one held wait
later when the beamline is idle.

`take` is more than one request because the listing is a summary. It says
an execution was dispatched and which routine it cites, and a walk needs
the routine. The steps are deliberately not on those rows: a page of them
carrying every step of every execution would be almost entirely steps.
`cancellations` is several for the same reason: the listing says which
executions at this beamline are parked, and only an execution's own steps
say whether somebody asked for the work one waits on to be stopped. A
beamline has few parked at once, so a turn costs a few quick reads.

## Why an operation is looked up by id, and why the answer is kept

A run step cites an `operation_id`. This package's `Step` holds a
`routine`, which is the name the engine knows it by. Those are one thing
under the two vocabularies that own it, the keeper's and the engine's, and
only the keeper can say which name goes with which id.

The answers are kept for the life of the adapter, because nothing renames
an operation: the stream carries one event for one and there is no second
that could change a name. A conductor walking a hundred procedures over one
operation asks once.

## The client is given, and the timeout is not

An HTTP client is passed in, the way `apps/reporter` passes one. The
connection pool, TLS and retries belong where a deployment sets them, and
a test can supply a transport that asserts on a request rather than
sending it.

`take` passes its own timeout, which is the exception and the reason the
shape below has one. A long poll asks the server to hold the request for
`wait` seconds, so a client built with a shorter timeout raises on every
idle poll, and a conductor would then only ever see work that landed
inside the first few. That failure is quiet in the worst way: the process
is alive, the route is correct, and dispatches are picked up late or not
at all.

## What the keeper is not told, and why

**A refusal's reason, and which of the two it was.** Two outcomes travel
as `Refused`, because the keeper has one word for a step that did not
start. `Refused` names the step holding the overlapping claim and the
scopes that collided; `Declined` names the routine the engine was not
given. The keeper's step report allows no detail on that outcome, so it
records that a step was refused and neither what it ran into nor which
kind of refusal it was. Both stay in this process's own tally and its
log, where they are separate classes. Widening that is a change to the
keeper's report command rather than something an adapter may decide by
putting the reason in a field meant for something else.

**A moment.** No outcome here carries a time, so the keeper stamps each report
as it arrives. That is accurate to within one request, because a report
goes out as its step ends.

## `Broke` travels as `Broken`

The one word that differs across the two vocabularies. This package names
an outcome for what happened to the step, and the keeper names it for the state
the step ended in.

## Why a step report carries no idempotency key

A repeated one is refused by the record with a 409 naming the state it
holds, which says more than a cached success would: it tells a
redelivery apart from a conductor that has lost track of where it is.

Nothing sent from here needs a key for the opposite reason either.
Every request this makes is about the walk, and a walk reports each
step once, so there is no write here that a second caller is expected
to make with the same meaning.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any, Final, Protocol, assert_never, runtime_checkable

from conductor.claims import Claim, InvalidScopeError
from conductor.outcomes import Broke, Declined, Done, HandedOff, Refused, Skipped
from conductor.procedure import InvalidProcedureError, Procedure, Step
from conductor.seams import APPLIED_SETUP, Assignment, Cancellation

if TYPE_CHECKING:
    from collections.abc import Sequence

    from conductor.outcomes import Outcome
    from conductor.seams import Reporting

DISPATCHED: Final = "Dispatched"
READY: Final = "Ready"
"""The two execution statuses a conductor asks for.

Work nothing has taken up, and work a walk parked whose handed-off step
has since been reported stopped. An execution in any other status either
has a driver, is waiting on work still running, or is over, and a
conductor that asked for those would be asking to drive hardware
somebody else is already driving or to walk past work that has not
finished.
"""

PARKED: Final = "Parked"
"""The status a walk leaves an execution in when it stops at handed-off work.

Never taken here: a parked execution is waiting on work still running,
and taking it would walk past that work. It is listed for one thing, the
requests to stop that work, and read without claiming. The boot guard
asks for it too, because a parked execution is taken back the moment its work is
reported stopped, and a conductor brought back after a boot would then
continue it with nobody having decided that it should.
"""

HANDED_OFF: Final = "HandedOff"
COMPLETED: Final = "Completed"
ABORTED: Final = "Aborted"
FAILED: Final = "Failed"
"""The step outcome a walk parks at, and the engine state that lets the next walk go on.

Anything else in the engine state of a handed-off step the record offers
again means the work stopped without completing, so the walk that takes
it back reports the rest skipped and ends.
"""

ENDED: Final = frozenset({COMPLETED, ABORTED, FAILED})
"""The engine states after which there is nothing left of a run to stop."""

PARKED_PAGE: Final = 100
"""How many parked executions one read for requests to stop looks at.

The keeper's ceiling on a page. A beamline with more parked at once than
this has a different problem, and the newest are the ones read.
"""

TIMEOUT_MARGIN_SECONDS: Final = 10.0
"""How much longer than its wait a long poll gives the socket.

Covers the round trip and the server's own work either side of the wait.
Generous rather than tight: a margin that is too small turns every idle
poll into a timeout, and one that is too large costs nothing, because the
server answers at its ceiling and the client never reaches this.
"""


@runtime_checkable
class Response(Protocol):
    """The part of an HTTP response this adapter reads.

    Narrower than any real client's, so a test can supply one and so that
    swapping the HTTP library is a change at the entrypoint rather than
    here.
    """

    @property
    def status_code(self) -> int: ...

    @property
    def text(self) -> str: ...

    def json(self) -> Any: ...


@runtime_checkable
class HttpClient(Protocol):
    """The two verbs this adapter uses, shaped the way clients shape them.

    Written out rather than imported, which is what keeps this module free
    of a dependency. `bluesky_engine` does the same with the engine
    it drives, and for the same reason: what is specific here is the shape
    of a call, not a package.
    """

    def get(
        self,
        url: str,
        *,
        params: Mapping[str, str | Sequence[str]] | None = ...,
        headers: Mapping[str, str] | None = ...,
        timeout: float | None = ...,
    ) -> Response: ...

    def post(
        self,
        url: str,
        *,
        json: Mapping[str, Any] | None = ...,
        headers: Mapping[str, str] | None = ...,
    ) -> Response: ...


class KeeperError(RuntimeError):
    """Something went wrong between this conductor and the keeper."""


class RequestRefusedError(KeeperError):
    """The keeper answered, and the answer was no.

    Carries the status, because the statuses mean different things to the
    loop around this and only it can decide:

        401  no credential was accepted. configuration, and no amount of
             asking again will fix it.
        403  this conductor is not granted that command. also
             configuration.
        404  the execution is not there, which means the keeper and this
             conductor disagree about what was dispatched.
        409  the move is not one the record allows now. on a claim that
             is another conductor winning and is handled rather than
             raised; on a report or an ending it means something else
             moved the record.

    A transport failure is not this. It comes out of the HTTP client
    unchanged, because a request that never arrived and a request that
    was turned down want opposite handling: the first is worth trying
    again and the second is not.
    """

    def __init__(self, status: int, detail: str, *, method: str, path: str) -> None:
        super().__init__(f"{method} {path}: {status} {detail}")
        self.status = status
        self.detail = detail
        self.method = method
        self.path = path


class UnwalkableAssignmentError(KeeperError):
    """The keeper dispatched something this package cannot build a procedure from.

    Both systems check what they store, and they check nearly the same
    things: both refuse an empty procedure, an empty record name and an
    run declaring no devices. What the keeper does not check is the
    scope grammar, which it stores as written and says so, because the
    grammar belongs to whatever drives the procedure. So a scope the keeper
    holds happily can be one `claims` will not parse.

    Raised rather than worked around. A procedure whose claims cannot be
    built is one whose steps would run holding less than they touch,
    which is the undeclared scan this package exists to refuse.
    """

    def __init__(self, execution_id: str, reason: str) -> None:
        super().__init__(
            f"the execution {execution_id} cites a procedure this conductor cannot walk: {reason}"
        )
        self.execution_id = execution_id
        self.reason = reason


@dataclass(frozen=True, slots=True)
class _BoundToOneExecution:
    """A keeper and the execution a walk is reporting against.

    What a successful claim hands back, and the only place an execution
    id is remembered. Everything above takes an index and nothing takes
    an id, which is what keeps a walk from reporting against a record it
    is not walking.

    It lives beside the client rather than in the core because binding
    one is the last thing a claim does, and a core that built these
    would need the claim to hand back something it could bind.
    """

    keeper: HttpTasking
    execution_id: str

    def step_ended(self, index: int, outcome: Outcome) -> None:
        self.keeper.report(self.execution_id, index, outcome)

    def walk_ended(self) -> None:
        self.keeper.finish(self.execution_id)

    def walk_parked(self) -> None:
        self.keeper.park(self.execution_id)


@dataclass(slots=True)
class HttpTasking:
    """Asks a running keeper for work, and tells it how the work went.

    `base_url` and `token` rather than a configuration object, so that
    this module stays reachable without one: it needs two strings, and a
    test building a whole configuration to supply them would be building
    it for nothing.

    `report`, `park` and `finish` are not on `Tasking`. They are what the
    object a claim hands back calls, and they are public here so that the
    binding above is the only thing between them and the seam.
    """

    http: HttpClient
    base_url: str
    token: str
    _routine_names: dict[str, str] = field(default_factory=dict[str, str])

    def take(self, beamline: str, runs: frozenset[str], wait: float) -> Assignment | None:
        """Ask for one execution this conductor could walk: ready here first, then dispatched.

        One row rather than a page. A conductor walks one procedure at a
        time, and asking for more would mean holding rows that a second
        conductor may claim while the first is still walking.

        The listing is answered before the routine is fetched, so a beamline
        with nothing waiting costs one quick ask and one held request.

        `runs` goes out as one repeated parameter per routine, sorted so
        two asks for the same set are the same request. An engineless
        conductor has none to send, and the parameter goes out once with
        no value rather than being left off: absent means do not narrow,
        which would offer it everything it cannot run.

        The module docstring holds why the ready ask comes first and is
        never held.
        """
        ready = self._first(beamline, runs, READY, wait=None)
        if ready is not None:
            return ready
        return self._first(beamline, runs, DISPATCHED, wait=wait)

    def _first(
        self, beamline: str, runs: frozenset[str], status: str, *, wait: float | None
    ) -> Assignment | None:
        """The newest execution at this beamline in that status, as an assignment.

        `wait` holds the request open for that long, with the socket given
        the margin over it; `None` asks once and answers at once.
        """
        params: dict[str, str | Sequence[str]] = {
            "beamline": beamline,
            "status": status,
            "runs": sorted(runs) if runs else [""],
            "limit": "1",
        }
        if wait is not None:
            params["wait"] = str(wait)
        page = self._get(
            "/executions",
            params=params,
            timeout=None if wait is None else wait + TIMEOUT_MARGIN_SECONDS,
        )
        rows: Sequence[Mapping[str, Any]] = page["items"]
        if not rows:
            return None

        row = rows[0]
        execution_id = str(row["execution_id"])
        procedure = self._get(f"/procedures/{row['procedure_id']}")

        # The execution as well as the procedure, because they number
        # their steps differently and only one of the two numbers is any
        # use to whoever watches the engine. See `_assignment`.
        execution = self._get(f"/executions/{execution_id}")
        return self._assignment(execution_id, procedure, execution)

    def cancellations(self, beamline: str) -> Sequence[Cancellation]:
        """Every request at this beamline to stop handed-off work an engine has not ended.

        A step carries the request, the reference its work was handed off
        under, and how far the engine has reported that work, so all of
        it is read off the execution. The routine is not on the step, so
        the procedure is read for an execution that holds a request, and
        not for one that holds none.
        """
        page = self._get(
            "/executions",
            params={"beamline": beamline, "status": PARKED, "limit": str(PARKED_PAGE)},
        )
        found: list[Cancellation] = []
        for row in page["items"]:
            execution_id = str(row["execution_id"])
            execution = self._get(f"/executions/{execution_id}")
            asked = [
                step
                for step in execution["steps"]
                if step.get("cancel_requested")
                and step.get("engine_reference")
                and step.get("engine_state") not in ENDED
            ]
            if not asked:
                continue
            procedure = self._get(f"/procedures/{row['procedure_id']}")
            operations = {
                str(step["step_id"]): str(step["operation_id"])
                for step in procedure["steps"]
                if step["kind"] == "run"
            }
            for step in asked:
                operation = operations.get(str(step["procedure_step_id"]))
                if operation is None:
                    continue
                found.append(
                    Cancellation(
                        execution_id=execution_id,
                        step_id=str(step["step_id"]),
                        routine=self._routine_name(operation),
                        reference=str(step["engine_reference"]),
                    )
                )
        return found

    def claim(self, execution_id: str) -> Reporting | None:
        """Take that execution, and hand back the way to report on it.

        A 409 is the ordinary outcome of a race that had to happen
        somewhere, so it comes back as `None` rather than as a refusal.
        Nothing reserves a row for whoever read it, and two conductors
        seeing one dispatch is expected.

        What a winning claim returns is bound to this execution and
        nothing else, so the id stops travelling the moment the race is
        settled. Losing returns nothing to report through, which is the
        same sentence read the other way.

        No body. The only field the route takes is when it happened, and
        the moment a claim happens is the moment this request is made, so
        letting the keeper stamp its arrival says the same thing without a
        second clock in the picture.
        """
        path = f"/executions/{execution_id}/claim"
        response = self.http.post(self._url(path), headers=self._headers())
        if response.status_code == 204:
            return _BoundToOneExecution(keeper=self, execution_id=execution_id)
        if response.status_code == 409:
            return None
        raise RequestRefusedError(response.status_code, response.text, method="POST", path=path)

    def report(self, execution_id: str, index: int, outcome: Outcome) -> None:
        """Say how the step at that index ended."""
        path = f"/executions/{execution_id}/steps"
        self._post(path, _step_report(index, outcome))

    def park(self, execution_id: str) -> None:
        """Say the walk of that execution stopped at work still running elsewhere.

        A 409 raises, for the reason it does on an ending: the record
        refuses a parking only when it holds something this walk does not
        know, such as an execution already ended or parked by something
        else, or a last step that was not the handed-off one.
        """
        self._post(f"/executions/{execution_id}/park", None)

    def finish(self, execution_id: str) -> None:
        """Say nothing further is coming for that execution.

        A 409 raises here where it does not on a claim. An execution
        already ended when its own driver goes to end it is not a race
        this conductor lost, it is something else having closed a record
        this conductor was still walking, and that is worth hearing about.
        """
        self._post(f"/executions/{execution_id}/end", None)

    def _assignment(
        self,
        execution_id: str,
        procedure: Mapping[str, Any],
        execution: Mapping[str, Any],
    ) -> Assignment:
        """Turn the keeper's procedure into one this package can walk.

        Operation names are resolved first, before anything is built. That
        keeps a lookup that was refused distinguishable from a step that
        could not be built: the first is a `KeeperError` about reaching
        the keeper and the second is about what the keeper sent.

        ## Two numberings, and only one of them travels

        A procedure's steps have ids of their own, and an execution's
        steps have different ids that point back at them. This conductor
        reports by index and so never needed either, which is how it came
        to carry the wrong one for a year of nobody noticing: the ids go
        into the engine's metadata for whatever watches the engine, and
        that reader hands them back to a keeper endpoint keyed on the
        execution's numbering. A procedure step id there is a 404 about a
        step the execution does not hold.

        So the pairing is read off the execution, and keyed on
        `procedure_step_id` rather than taken in order. Order would
        almost always be right, and the failure when it was not would be
        a run filed against the wrong step, which reads as a real record.

        ## Where an earlier walk got to

        The same pairing says how far the execution got, because the
        execution's steps carry their outcomes. A walk starts after the
        last step anything reported, which is nought for new work and the
        step after the handed-off one for a walk taken back, and it starts
        stopped when that handed-off step's work is not reported
        completed. After the last reported step rather than at the first
        unreported one, so a step the record already holds is never
        driven a second time, whatever a gap before it means.
        """
        raw: Sequence[Mapping[str, Any]] = procedure["steps"]
        named = {
            str(step["operation_id"]): self._routine_name(str(step["operation_id"]))
            for step in raw
            if step["kind"] == "run"
        }
        locked: Mapping[str, Mapping[str, Any]] = {
            str(step["procedure_step_id"]): step["setup"]
            for step in execution["steps"]
            if isinstance(step.get("setup"), Mapping)
        }
        applied = {
            str(step["step_id"]): self._applied_setup(
                execution_id, step, locked[str(step["step_id"])]
            )
            for step in raw
            if step["kind"] == "run" and str(step["step_id"]) in locked
        }

        try:
            walkable = Procedure(
                name=str(procedure["name"]),
                steps=tuple(_step(step, named, applied.get(str(step["step_id"]))) for step in raw),
            )
        except (InvalidProcedureError, InvalidScopeError) as problem:
            raise UnwalkableAssignmentError(execution_id, str(problem)) from problem

        walked: Mapping[str, Mapping[str, Any]] = {
            str(step["procedure_step_id"]): step for step in execution["steps"]
        }
        try:
            paired = tuple(walked[str(step["step_id"])] for step in raw)
        except KeyError as unpaired:
            raise UnwalkableAssignmentError(
                execution_id,
                f"the execution holds no step for procedure step {unpaired}, so a run "
                "of it could not be filed against anything",
            ) from unpaired

        reported = [index for index, step in enumerate(paired) if step.get("outcome") is not None]
        start = reported[-1] + 1 if reported else 0
        last = paired[start - 1] if start else None
        return Assignment(
            execution_id=execution_id,
            procedure=walkable,
            step_ids=tuple(str(step["step_id"]) for step in paired),
            start=start,
            stopped=last is not None
            and last.get("outcome") == HANDED_OFF
            and last.get("engine_state") != COMPLETED,
        )

    def _applied_setup(
        self, execution_id: str, step: Mapping[str, Any], locked: Mapping[str, Any]
    ) -> dict[str, Any]:
        """The setup a step's execution locked in, read back and with its override applied.

        The keeper decided which revision this run uses when it dispatched
        the execution, so that revision is read and no other: a setup
        revised since then still runs as it stood when the work was sent.

        The override was checked against that revision when it was locked
        in. It is checked again here only for what applying it needs, that
        every setting it names is one the revision holds, because writing a
        setting the setup does not describe would hand an engine a value
        nothing reviewed. A revision read back that is not the one asked
        for, or a setup under another name, is refused the same way: either
        means the record and what this would run disagree.
        """
        setup_id, revision = str(locked["setup_id"]), int(locked["revision"])
        read = self._get(f"/setups/{setup_id}", params={"revision": str(revision)})
        parameters: Mapping[str, Any] = step["parameters"]
        named = parameters.get("config")
        if int(read["revision"]) != revision or read["name"] != named:
            raise UnwalkableAssignmentError(
                execution_id,
                f"the execution locked in setup {setup_id} at revision {revision} for a step "
                f"naming {named!r}, and the keeper answered with {read['name']!r} at revision "
                f"{read['revision']}",
            )
        settings: dict[str, Any] = dict(read["settings"])
        override: Mapping[str, Any] = parameters.get("override") or {}
        unheld = sorted(set(override) - set(settings))
        if unheld:
            raise UnwalkableAssignmentError(
                execution_id,
                f"the step overrides {unheld}, which setup {named!r} at revision {revision} "
                "does not hold",
            )
        settings.update(override)
        return {"name": read["name"], "revision": revision, "settings": settings}

    def _routine_name(self, operation_id: str) -> str:
        """The name an engine knows an operation by, asked for once."""
        if operation_id not in self._routine_names:
            self._routine_names[operation_id] = str(
                self._get(f"/operations/{operation_id}")["name"]
            )
        return self._routine_names[operation_id]

    def _get(
        self,
        path: str,
        params: Mapping[str, str | Sequence[str]] | None = None,
        timeout: float | None = None,
    ) -> Any:
        """One GET, with a page or a document back.

        A parameter's value may be a list, which goes out repeated once
        per entry. That is how the intake says which routines it runs,
        and it is the one place a single name would not do.

        A `timeout` of None is not passed on at all. Handed to a client
        explicitly, None means no bound, which turned every read without
        a wait into one that could hang a conductor for good while the
        client's own bound sat unused. Left out, the client's bound
        applies, which is the one the entrypoint sets and the loop
        retries under.
        """
        bounded = {} if timeout is None else {"timeout": timeout}
        response = self.http.get(self._url(path), params=params, headers=self._headers(), **bounded)
        if response.status_code != 200:
            raise RequestRefusedError(response.status_code, response.text, method="GET", path=path)
        return response.json()

    def _post(self, path: str, body: Mapping[str, Any] | None) -> None:
        """Send a command and accept only the one answer that means it landed."""
        response = self.http.post(self._url(path), json=body, headers=self._headers())
        if response.status_code != 204:
            raise RequestRefusedError(response.status_code, response.text, method="POST", path=path)

    def _url(self, path: str) -> str:
        return f"{self.base_url}{path}"

    def _headers(self) -> dict[str, str]:
        return {"Authorization": f"Bearer {self.token}"}


def _step(
    raw: Mapping[str, Any], named: Mapping[str, str], applied: Mapping[str, Any] | None = None
) -> Step:
    """Build one step, with the routine names and any applied setup already in hand.

    A run whose execution locked in a setup carries it under
    `seams.APPLIED_SETUP`, beside the parameters the keeper holds, so an
    engine applies the settings the record says this run used.

    The kind discriminates, because it is what the keeper's own surface
    discriminates on, and a step whose kind this does not know is a step
    the keeper has grown and this has not. Guessing from the fields
    present would turn that into a procedure walked wrong rather than one
    refused.

    This package has one kind and the keeper still has two, so a set is
    translated here into the step that runs the routine of that name.
    The translation is this adapter's whole job: the record and the value
    become the parameters that routine takes, and the claim is derived
    from the record the way it always was, by `setting` rather than by
    anything here. When the keeper composes every step as an operation
    this arm goes, and nothing above this file changes.
    """
    match raw["kind"]:
        case "set":
            return Step.setting(record=str(raw["record"]), value=float(raw["to"]))
        case "run":
            routine = named[str(raw["operation_id"])]
            parameters = dict(raw["parameters"])
            if applied is not None:
                parameters[APPLIED_SETUP] = dict(applied)
            # Absent on a keeper older than the field, where every run
            # declared devices and nothing could say it drove none.
            if raw.get("drives_no_device", False):
                return Step.driving_nothing(routine, parameters)
            return Step(
                routine=routine,
                claim=Claim.over(*(str(scope) for scope in raw["scopes"])),
                parameters=parameters,
            )
        case unknown:
            raise InvalidProcedureError(
                f"the step kind {unknown!r} is one the keeper composes and this "
                "conductor cannot drive"
            )


def _step_report(index: int, outcome: Outcome) -> dict[str, Any]:
    """One step's ending, in the fields the keeper's report command takes.

    Each outcome carries exactly the detail its own allows, which the
    domain checks on arrival: a cause on anything but a break is refused
    over both of the keeper's surfaces rather than by a schema on one of
    them, and so is a cause that is more than a class name. A break sends
    its class name and never its message, which the intake has already
    written to the log by the time this is called.

    A done step sends no engine reference. The keeper still accepts one
    there, because its log holds events that carry it and a command
    cannot be narrowed behind them, but an engine's name for a run is
    read by watching rather than by driving and goes to the record from
    whatever watches.

    The last arm calls `assert_never`, so a new outcome class is a type
    error here rather than a silent omission. Without it a match that
    runs off the end returns None, and the request goes out with no
    body at all: the keeper is told nothing about a step that ended,
    and the walk carries on as though it had reported.
    """
    match outcome:
        case Done():
            return {"index": index, "outcome": "Done"}
        case Refused():
            return {"index": index, "outcome": "Refused"}
        case Declined():
            return {"index": index, "outcome": "Refused"}
        case Broke(cause=cause):
            return {"index": index, "outcome": "Broken", "cause": cause}
        case Skipped():
            return {"index": index, "outcome": "Skipped"}
        case HandedOff(reference=reference):
            return {"index": index, "outcome": "HandedOff", "engine_reference": reference}
        case _:
            assert_never(outcome)


__all__ = [
    "COMPLETED",
    "DISPATCHED",
    "HANDED_OFF",
    "PARKED",
    "READY",
    "TIMEOUT_MARGIN_SECONDS",
    "HttpClient",
    "HttpTasking",
    "KeeperError",
    "RequestRefusedError",
    "Response",
    "UnwalkableAssignmentError",
]
