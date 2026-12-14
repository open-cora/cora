"""Reporting, Filing and Cataloguing, over the keeper's own HTTP API.

Three classes for three capabilities, against one service. They could
have been one object with three methods, and they are not, because they
are switched on separately: a deployment with nowhere to keep data has
a `Reporting` and neither of the others, and one object would have to
be passed as all three and then told to refuse most of itself.

    POST /executions/{id}/steps/{step}/run   an engine did something
    POST /datasets                           and it produced data
    POST /datasets/{id}/manifests            and this is what is in it

Three calls, and not three of the original five. The three that are gone
all served one job, bringing a run into existence here and finding it
again afterwards. The keeper composes and dispatches the work, so there
is nothing to create, nothing to resolve, and no configured routine to
check at startup. That left two, and the manifests route arrived later
than either of them.

Two more classes ask the record rather than tell it. `HttpTracking`
follows the keeper's log for which handed-off work is still owed an
ending and which collects, moves and processes finished, and
`HttpPlacing` asks custody which datasets sit under a path and what was
filed against a step, records where a scan landed and where each dataset
a move carried arrived, and records the dataset a process wrote:

    GET  /events?after=&limit=                       what the log says next
    GET  /datasets?address_scheme=&address_prefix=   which sit under a path
    GET  /datasets?step_id=                          what a step filed
    POST /datasets/{id}/addresses                     where one landed or arrived
    POST /datasets                                    and what a process wrote

`POST /operations` was already deliberately absent and stays absent for a
stronger reason than before. Whatever opens a run describes one
invocation and carries nothing a correct parameter schema could be
derived from, so an adapter that authored an operation would invent a
constraint. Now it would also be authoring the definition of work the
keeper itself had already composed.

## Where the status codes stop

Everything above takes `UnavailableError`, `RefusedError` or `DisagreedError` and knows
no numbers. `_refusal` below is the whole of the translation, and it is
the only place in this project that reads an HTTP status for meaning.

    403  not granted that command. configuration, and it will stay no.
    404  the execution or the step is not there, so the reference in the
         engine's metadata and the keeper disagree about what exists.
    409  the report does not follow the engine state the keeper holds.
    422  a key reused with a different body.
    429  and 5xx, which are the two that are worth asking again.

A request that never arrived is `UnavailableError` too, and that is a change
rather than a move. It used to travel as whatever the HTTP library
raised, and the worker retried `OSError` only, so a client whose
failures are not `OSError` had them escape into a thread with no handler
for them. Wrapping here means the worker catches one class and the
question of which library is in use stops being one it can get wrong.

## Redelivery, and why only one call carries a key

`Filing` sends an `Idempotency-Key` derived from the step and the
store's address together. The keeper keys its cache on
`(principal_id, key, surface_id)`, so a restarted reporter recomputes
the same key having persisted nothing, and the second registration of
one run's output returns the first one's dataset id rather than
recording a second dataset.

Both halves, for opposite reasons. Without the address, a run that
wrote two datasets would record one. Without the step, two runs that
wrote one address would record one, and the second would read forever
as a run whose data nobody filed. See `dataset_key_for`.

Naming the step in the key is not the same as deriving a dataset's
identity from it. The keeper deliberately did not do the second, so
that one-per-step would not be frozen into the schema, and it is not
frozen here: the address is in the key beside the step, so a run that
writes several still records several.

`Reporting` carries no key, deliberately. A repeated report is already
refused by the aggregate with a 409 naming the engine state it holds,
which is a better answer than a cached success: it distinguishes a
redelivery from a reporter that has lost track of a run.

## What it is given rather than what it builds

An HTTP client is passed in. That keeps the connection pool, timeouts,
retries and TLS where a deployment can set them, and it is what lets the
tests drive every path below through a transport that asserts on the
request instead of sending it.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any, Final, Protocol
from uuid import UUID

from reporter.placing import (
    AT,
    COLLECT,
    FROM,
    MOVE,
    OUTPUT,
    PATH,
    PLACE_SCHEME,
    PROCESS,
    TO,
    Collect,
    Finished,
    Move,
    Output,
)
from reporter.seams import DisagreedError, RefusedError, UnavailableError
from reporter.watching import Handover

if TYPE_CHECKING:
    from collections.abc import Mapping
    from datetime import datetime

    from reporter.intents import RegisterDataset, ReportStepRun
    from reporter.seams import Entry, Manifest

_OK: Final = 200
_NO_CONTENT: Final = 204
_CREATED: Final = 201
_CONFLICT: Final = 409
_TOO_MANY: Final = 429
_SERVER_ERROR: Final = 500


def dataset_key_for(step_id: UUID, external_ref_value: str) -> str:
    """The key that makes a redelivered registration harmless.

    Derived rather than remembered, which is the whole point. The keeper
    keys on `(principal_id, key, surface_id)`, so a reporter running as
    one actor recomputes this after any restart having persisted nothing.

    Both halves, and each is load-bearing in a different direction.

    The address, because one run may write more than one dataset. A key
    naming only the step would give both registrations one note, so the
    second would come back holding the first's id and would never be
    recorded at all.

    The step, because more than one run may write one address. It is
    the same failure read the other way and it is the quieter of the
    two: the registration returns a success and an id, appends no
    event, and leaves that run recorded as having produced data nobody
    filed. The keeper does not treat an external reference as unique
    and says so, and a key that did was quietly making it so.

    Prefixed because a bare path in that table says nothing about what
    it was for, and somebody will eventually read the table.
    """
    return f"register-dataset:{step_id}:{external_ref_value}"


class Response(Protocol):
    """The part of an HTTP response this module reads.

    Narrower than any real client's response so the tests can supply one,
    and narrow enough that swapping the HTTP library is a change to
    whatever constructs the client rather than to this file.
    """

    @property
    def status_code(self) -> int: ...

    @property
    def text(self) -> str: ...

    def json(self) -> Any: ...


class HttpClient(Protocol):
    """The one verb this reporter sends the keeper, shaped as clients shape it."""

    def post(
        self,
        url: str,
        *,
        json: Mapping[str, Any] | None = ...,
        headers: Mapping[str, str] | None = ...,
    ) -> Response: ...


class HttpQuerying(Protocol):
    """The one verb this reporter sends to read the record.

    Separate from `HttpClient` rather than a method on it. Everything
    else here writes, and widening the written shape would hand every
    writing adapter a verb it must never call, which is the split
    `seams` makes for the same reason one layer up.
    """

    def get(
        self,
        url: str,
        *,
        params: Mapping[str, str] | None = ...,
        headers: Mapping[str, str] | None = ...,
    ) -> Response: ...


LOG: Final = "/events"
LOG_PAGE: Final = 500
"""Where the keeper's log is read, and the most one read of it returns.

A catch-up always asks for the most, so following the log costs one
request a pass when little has happened and few when much has.
"""

EXECUTION: Final = "Execution"
DISPATCHED: Final = "ExecutionDispatched"
HANDED_OFF: Final = "ExecutionStepHandedOff"
DONE: Final = "ExecutionStepDone"
PARKED: Final = "ExecutionParked"
CLAIMED: Final = "ExecutionClaimed"
ENDED: Final = "ExecutionEnded"
"""The stream and the events a poller folds, by the names the keeper's log gives them.

The dispatch is the one event that names a beamline and the only one that
lists the steps, so it opens what is followed. A handoff and a step done
name a step by its index into that list; the engine endings below name it
by id.
"""

ENGINE_ENDINGS: Final = {
    "ExecutionStepEngineCompleted": "Completed",
    "ExecutionStepEngineAborted": "Aborted",
    "ExecutionStepEngineFailed": "Failed",
}
COMPLETED: Final = "Completed"
"""The three engine reports that give a step's run an ending, and the word for each.

Any of them accounts for a handoff, because a far side that refused the
work has said how it turned out as surely as one that finished it. Only
the first finishes it well, which is what the arrivals pass needs.
"""

FOLDED: Final = {
    DISPATCHED: ("procedure_id", "beamline", "steps"),
    HANDED_OFF: ("index", "engine_reference"),
    DONE: ("index",),
    PARKED: (),
    CLAIMED: (),
    ENDED: (),
    "ExecutionStepEngineCompleted": ("step_id",),
    "ExecutionStepEngineAborted": ("step_id",),
    "ExecutionStepEngineFailed": ("step_id",),
}
CUSTODY: Final = "Dataset"
CUSTODY_FOLDED: Final = {
    "DatasetRegistered": ("external_ref_scheme", "external_ref_value"),
    "DatasetAddressRegistered": ("external_ref_scheme", "external_ref_value"),
}
"""The stream and the events that say custody held data at an address, by the log's names.

Only the registrations, and never a withdrawal, because what is folded
from them is every address custody has held anything at, including those
it has since let go. Custody's own listing forgets a withdrawn address,
and the log is the one reader that does not.
"""

DISPATCHED_STEP_KEYS: Final = ("id", "procedure_step_id")
LOGGED_EVENT_KEYS: Final = ("position", "stream_type", "stream_id", "event_type", "payload")
LOG_PAGE_KEYS: Final = ("items", "next_cursor")
"""Every key the fold reads: of each payload, of each dispatched step, of an event, of a page.

Spelled here once because the keeper declares all of them and nothing in
this project may import its declarations. A test in the development tree
compares each against the keeper's own, which is the only thing that
would notice a rename on either side: a poller folding a name the keeper
no longer writes reads nothing, and says nothing.
"""

PLACING_WINDOW: Final = 50
"""How far back the arrivals pass looks: the newest this many ended executions, and parked.

A bound on repeated work rather than on what is seen. Every finished
collect, move and process in the window is offered to custody again on
every pass,
which costs a custody read each and is answered as already recorded, and
that repetition is what finds a move whose data was filed only after it
finished. Without a bound the cost would grow with the facility's whole
history. Fifty of each is the reach the listing this replaced had, kept
because the arrivals pass is the one reader that depended on it.
"""


@dataclass
class _Followed:
    """What the log has said about one execution, as far as a poller needs it."""

    execution_id: UUID
    procedure_id: str
    steps: tuple[tuple[UUID, str], ...]
    dispatched_at: int
    handed_off: dict[UUID, str] = field(default_factory=dict[UUID, str])
    done: set[UUID] = field(default_factory=set[UUID])
    endings: dict[UUID, str] = field(default_factory=dict[UUID, str])
    parked: bool = False
    ended: bool = False

    def step_at(self, index: Any) -> UUID:
        """The id of the step a handoff or a step done names by its index."""
        return self.steps[int(index)][0]


class HttpTracking:
    """Follows the keeper's log for what it is owed an account of, from the first event.

    It reads the log in the order the keeper committed it and keeps what a
    poller needs as it goes: which executions were dispatched, at which
    beamline, with which steps; which of those steps were handed off or
    done; which runs a far side has given an ending; and which executions
    are parked or over. A pass reads only what was committed since the last,
    so one that finds nothing costs one request.

    Nothing is kept on disk. A start reads the log from the beginning, which
    is a single request at the size the deployed log has, and folds it to
    the state a long-running poller holds. Replaying the log is how this
    system knows anything, so a restart costs a replay and loses nothing.

    ## What it answers that the listing it replaced could not

    Every handoff the log holds that has no ending yet, however old. The
    listing read the newest fifty ended and fifty parked executions and each
    of them in full on every pass, so handed-off work older than that was
    invisible to it. An ending is matched to its handoff whichever arrives
    first, because a scan can end in the moment between the walk handing it
    off and parking.

    ## What it still reads besides the log

    A finished step's operation and parameters live on its procedure's step
    rather than on the execution, so each procedure is read once and kept,
    as is each operation's name: neither changes once defined.
    """

    def __init__(
        self,
        http: HttpQuerying,
        base_url: str,
        token: str,
        beamline: str | None = None,
        page: int = LOG_PAGE,
    ) -> None:
        self._http = http
        self._base_url = base_url
        self._token = token
        self._beamline = beamline
        self._page = page
        self._cursor: str | None = None
        self._followed: dict[UUID, _Followed] = {}
        self._once_held: set[str] = set()
        self._runs: dict[str, dict[str, Mapping[str, Any]]] = {}
        self._operations: dict[str, str] = {}

    def catch_up(self) -> int:
        """Read the log onward from where this left off to its end, and say how many events.

        The first call reads from the beginning. The entrypoint makes that
        call before the first pass, so a keeper that refuses this principal
        its log stops the process as it starts rather than failing every
        pass after.
        """
        read = 0
        while True:
            params = {"limit": str(self._page)}
            if self._cursor is not None:
                params["after"] = self._cursor
            page = self._read(LOG, params)
            items: list[Mapping[str, Any]] = page["items"]
            for event in items:
                self._fold(event)
            read += len(items)
            if page["next_cursor"]:
                self._cursor = str(page["next_cursor"])
            if len(items) < self._page:
                return read

    def handovers(self) -> list[Handover]:
        """Every handed-off step whose run no engine report has given an ending."""
        self.catch_up()
        return [
            Handover(reference=reference, execution_id=followed.execution_id, step_id=step_id)
            for followed in self._followed.values()
            for step_id, reference in followed.handed_off.items()
            if reference and step_id not in followed.endings
        ]

    def finished(self) -> Finished:
        """Every collect, move and process that finished well in the newest ended and parked ones.

        Finished well by either account: done while the walk waited, or
        handed off and later completed. `PLACING_WINDOW` says why only the
        newest executions.
        """
        self.catch_up()
        moves: list[Move] = []
        outputs: list[Output] = []
        collects: list[Collect] = []
        for followed in self._recent():
            found = self._finished_in(followed)
            moves.extend(found.moves)
            outputs.extend(found.outputs)
            collects.extend(found.collects)
        return Finished(
            moves=tuple(moves),
            outputs=tuple(outputs),
            collects=tuple(collects),
            once_held=frozenset(self._once_held),
        )

    def _recent(self) -> list[_Followed]:
        """The newest ended executions, then the newest parked ones, each as far as the window.

        Parked means parked and not claimed back since, which a ready
        execution is too: no walk is driving either, and a finished step in
        one has arrived whether or not the walk has gone on.
        """
        newest_first = sorted(
            self._followed.values(), key=lambda followed: followed.dispatched_at, reverse=True
        )
        ended = [followed for followed in newest_first if followed.ended]
        parked = [followed for followed in newest_first if followed.parked and not followed.ended]
        return ended[:PLACING_WINDOW] + parked[:PLACING_WINDOW]

    def _fold(self, event: Mapping[str, Any]) -> None:
        """Keep what one event says about an execution followed here, or where custody held data."""
        if event["stream_type"] == CUSTODY:
            if event["event_type"] in CUSTODY_FOLDED:
                registered: Mapping[str, Any] = event["payload"]
                if registered["external_ref_scheme"] == PLACE_SCHEME:
                    self._once_held.add(str(registered["external_ref_value"]))
            return
        if event["stream_type"] != EXECUTION:
            return
        kind = event["event_type"]
        payload: Mapping[str, Any] = event["payload"]
        execution_id = UUID(str(event["stream_id"]))
        if kind == DISPATCHED:
            if self._beamline is None or payload["beamline"] == self._beamline:
                self._followed[execution_id] = _Followed(
                    execution_id=execution_id,
                    procedure_id=str(payload["procedure_id"]),
                    steps=tuple(
                        (UUID(str(step["id"])), str(step["procedure_step_id"]))
                        for step in payload["steps"]
                    ),
                    dispatched_at=int(event["position"]),
                )
            return
        followed = self._followed.get(execution_id)
        if followed is None:
            return
        if kind == HANDED_OFF:
            followed.handed_off[followed.step_at(payload["index"])] = str(
                payload["engine_reference"] or ""
            )
        elif kind == DONE:
            followed.done.add(followed.step_at(payload["index"]))
        elif kind in ENGINE_ENDINGS:
            followed.endings[UUID(str(payload["step_id"]))] = ENGINE_ENDINGS[kind]
        elif kind == PARKED:
            followed.parked = True
        elif kind == CLAIMED:
            followed.parked = False
        elif kind == ENDED:
            followed.parked, followed.ended = False, True

    def _finished_in(self, followed: _Followed) -> Finished:
        finished = [
            (step_id, procedure_step_id)
            for step_id, procedure_step_id in followed.steps
            if step_id in followed.done
            or (step_id in followed.handed_off and followed.endings.get(step_id) == COMPLETED)
        ]
        if not finished:
            return Finished(moves=(), outputs=())
        runs = self._runs_of(followed.procedure_id)
        moves: list[Move] = []
        outputs: list[Output] = []
        collects: list[Collect] = []
        for step_id, procedure_step_id in finished:
            run = runs.get(procedure_step_id)
            if run is None:
                continue
            operation = self._operation_named(str(run["operation_id"]))
            parameters: Mapping[str, Any] = run.get("parameters") or {}
            if operation == MOVE:
                path, origin, destination = (parameters.get(name) for name in (PATH, FROM, TO))
                if (
                    isinstance(path, str)
                    and isinstance(origin, str)
                    and isinstance(destination, str)
                ):
                    moves.append(Move(followed.execution_id, step_id, path, origin, destination))
            elif operation in (PROCESS, COLLECT):
                place, path = parameters.get(AT), parameters.get(OUTPUT)
                if isinstance(place, str) and isinstance(path, str):
                    if operation == PROCESS:
                        outputs.append(Output(followed.execution_id, step_id, place, path))
                    else:
                        collects.append(Collect(followed.execution_id, step_id, place, path))
        return Finished(moves=tuple(moves), outputs=tuple(outputs), collects=tuple(collects))

    def _runs_of(self, procedure_id: str) -> dict[str, Mapping[str, Any]]:
        """A procedure's run steps by id, read once because a procedure never changes."""
        if procedure_id not in self._runs:
            procedure = self._read(f"/procedures/{procedure_id}", None)
            self._runs[procedure_id] = {
                str(step["step_id"]): step
                for step in procedure["steps"]
                if step.get("kind") == "run"
            }
        return self._runs[procedure_id]

    def _operation_named(self, operation_id: str) -> str:
        """An operation's name, read once because an operation never changes."""
        if operation_id not in self._operations:
            operation = self._read(f"/operations/{operation_id}", None)
            self._operations[operation_id] = str(operation["name"])
        return self._operations[operation_id]

    def _read(self, path: str, params: Mapping[str, str] | None) -> Any:
        return _read_json(self._http, self._base_url, self._token, path, params)


def _read_json(
    http: HttpQuerying, base_url: str, token: str, path: str, params: Mapping[str, str] | None
) -> Any:
    """One read against the record, with its refusals translated like every write's."""
    url = f"{base_url}{path}"
    headers = {"Authorization": f"Bearer {token}"}
    try:
        response = http.get(url, params=params, headers=headers)
    except Exception as unreachable:
        raise UnavailableError(f"GET {path}: {unreachable}") from unreachable
    if response.status_code != _OK:
        raise _refusal(response.status_code, response.text, method="GET", path=path)
    return response.json()


def arrival_key_for(step_id: UUID, dataset_id: UUID, held_at: str) -> str:
    """The key that makes a repeated arrival harmless.

    All three, because one move may carry several datasets and one
    dataset may arrive at a place by more than one move. A conflict
    answers the second of those anyway; the key is for a redelivered
    first.
    """
    return f"register-dataset-address:{step_id}:{dataset_id}:{held_at}"


class HttpPlacing:
    """Asks custody what sits under a path or was filed against a step, and records where data is.

    It reads and writes, so it is handed both client shapes rather than
    one widened to carry both: the split between reading and writing this
    module keeps stays visible at the one adapter that needs the two.
    """

    def __init__(
        self,
        querying: HttpQuerying,
        http: HttpClient,
        base_url: str,
        token: str,
        page: int = 100,
    ) -> None:
        self._querying = querying
        self._http = http
        self._base_url = base_url
        self._token = token
        self._page = page

    def under(self, prefix: str) -> list[tuple[UUID, str]]:
        """Every dataset with a place address starting with the prefix, page by page."""
        found: list[tuple[UUID, str]] = []
        cursor: str | None = None
        while True:
            params = {
                "address_scheme": PLACE_SCHEME,
                "address_prefix": prefix,
                "limit": str(self._page),
            }
            if cursor is not None:
                params["cursor"] = cursor
            page = _read_json(self._querying, self._base_url, self._token, "/datasets", params)
            for item in page["items"]:
                refs: list[Mapping[str, Any]] = item.get("external_refs") or []
                for ref in refs:
                    held = str(ref.get("value", ""))
                    if ref.get("scheme") == PLACE_SCHEME and held.startswith(prefix):
                        found.append((UUID(str(item["dataset_id"])), held))
            cursor = page.get("next_cursor")
            if not cursor:
                return found

    def arrived(self, dataset_id: UUID, held_at: str, move: Move) -> bool:
        """Record one arrival, with the move as the work that made the copy.

        A conflict is the dataset already holding the address, which a
        pass meeting the same move again produces by design, and it is
        read as already recorded rather than as a fault.
        """
        path = f"/datasets/{dataset_id}/addresses"
        headers = {
            "Authorization": f"Bearer {self._token}",
            "Idempotency-Key": arrival_key_for(move.step_id, dataset_id, held_at),
        }
        body = {
            "external_ref": {"scheme": PLACE_SCHEME, "value": held_at},
            "copied_by": {"execution_id": str(move.execution_id), "step_id": str(move.step_id)},
        }
        try:
            response = self._http.post(f"{self._base_url}{path}", json=body, headers=headers)
        except Exception as unreachable:
            raise UnavailableError(f"POST {path}: {unreachable}") from unreachable
        if response.status_code == _NO_CONTENT:
            return True
        if response.status_code == _CONFLICT:
            return False
        raise _refusal(response.status_code, response.text, method="POST", path=path)

    def produced(self, output: Output, held_at: str) -> UUID:
        """Record the dataset a process wrote, against the step that ran it.

        The registration `HttpFiling` makes, keyed the same way, in the
        place scheme. No ending travels with it, because the record's own
        step already holds one, so the keeper stamps the moment it was told.
        """
        return _register_dataset(
            self._http,
            self._base_url,
            self._token,
            scheme=PLACE_SCHEME,
            execution_id=output.execution_id,
            step_id=output.step_id,
            value=held_at,
            occurred_at=None,
        )

    def entered(self, move: Move, held_at: str) -> UUID:
        """Record data custody did not hold, against the move that carried it.

        The registration `produced` makes, against the move's step and at
        the place address the move took the data from, so the arrival that
        follows is recorded like any other. Keyed on the step and that
        address, a redelivered registration comes back holding the same id.
        """
        return _register_dataset(
            self._http,
            self._base_url,
            self._token,
            scheme=PLACE_SCHEME,
            execution_id=move.execution_id,
            step_id=move.step_id,
            value=held_at,
            occurred_at=None,
        )

    def filed(self, step_id: UUID) -> list[tuple[UUID, tuple[tuple[str, str], ...]]]:
        """Every dataset filed against one step, with every address each holds, page by page."""
        found: list[tuple[UUID, tuple[tuple[str, str], ...]]] = []
        cursor: str | None = None
        while True:
            params = {"step_id": str(step_id), "limit": str(self._page)}
            if cursor is not None:
                params["cursor"] = cursor
            page = _read_json(self._querying, self._base_url, self._token, "/datasets", params)
            for item in page["items"]:
                refs: list[Mapping[str, Any]] = item.get("external_refs") or []
                addresses = tuple((str(ref["scheme"]), str(ref["value"])) for ref in refs)
                found.append((UUID(str(item["dataset_id"])), addresses))
            cursor = page.get("next_cursor")
            if not cursor:
                return found

    def placed(self, dataset_id: UUID, held_at: str) -> bool:
        """Record the place address a collect's scan landed at, with no copy behind it.

        The request a feed sends when its own places give a filed scan a
        place address, under the same `place_key_for`, so a scan placed by
        both is one address whichever of them asked first.
        """
        return _place(self._http, self._base_url, self._token, dataset_id, held_at)


class HttpReporting:
    """Tells the keeper what an engine did to one step's run."""

    def __init__(self, http: HttpClient, base_url: str, token: str) -> None:
        self._http = http
        self._base_url = base_url
        self._token = token

    def record(self, intent: ReportStepRun) -> None:
        """Relay what the engine did to one step's run.

        No ids are passed in beside the intent. It already names the
        execution and the step, because whatever dispatched the work put
        them where the engine would hand them back.

        `engine_reference` travels on every report. The keeper records it
        on a start and ignores it on the others, which is stated on that
        route as the one place it is laxer than its sibling: a reporter
        draining an engine's stream repeats the same reference on every
        delivery, and refusing that would make the common case an error.
        """
        path = f"/executions/{intent.execution_id}/steps/{intent.step_id}/run"
        body: dict[str, Any] = {
            "reported": intent.reported,
            "engine_reference": intent.engine_reference,
            "occurred_at": _instant(intent.occurred_at),
        }
        response = _posted(self._http, f"{self._base_url}{path}", body, self._headers({}), path)
        if response.status_code != _NO_CONTENT:
            raise _refusal(response.status_code, response.text, method="POST", path=path)

    def _headers(self, extra: Mapping[str, str]) -> dict[str, str]:
        return {"Authorization": f"Bearer {self._token}", **extra}


class HttpFiling:
    """Tells the keeper where the data a run produced is being kept.

    `scheme` is held here rather than asked for per call. It names the
    vocabulary a store's addresses belong to, so it describes the store
    this deployment keeps its data in, and a deployment that changes
    where its data lives changes both together. A caller holding an
    address should not also have to carry the fact of what kind of
    address it is.
    """

    def __init__(self, http: HttpClient, base_url: str, token: str, scheme: str) -> None:
        self._http = http
        self._base_url = base_url
        self._token = token
        self._scheme = scheme

    def record(self, intent: RegisterDataset) -> UUID:
        """Record where a run's output ended up, and return the keeper's id.

        `occurred_at` is the store's copy of the engine's own ending. It
        travels as `None` when the store holds no ending yet, and the
        keeper then stamps the moment it was told, which is honest and
        less precise.
        """
        return _register_dataset(
            self._http,
            self._base_url,
            self._token,
            scheme=self._scheme,
            execution_id=intent.execution_id,
            step_id=intent.step_id,
            value=intent.external_ref_value,
            occurred_at=intent.occurred_at,
        )

    def place(self, dataset_id: UUID, held_at: str) -> bool:
        """Record a filed dataset's place address, with no copy behind it.

        The arrival route the watcher uses, without `copied_by`, because no
        work made a copy: the file is where it was filed. A conflict is the
        dataset already holding the address, which a redelivery produces,
        and is read as already recorded rather than as a fault.
        """
        return _place(self._http, self._base_url, self._token, dataset_id, held_at)


def place_key_for(dataset_id: UUID, held_at: str) -> str:
    """The key that makes a repeated place address harmless: the dataset and the address."""
    return f"register-dataset-place:{dataset_id}:{held_at}"


def _place(http: HttpClient, base_url: str, token: str, dataset_id: UUID, held_at: str) -> bool:
    """One place address for a dataset already filed, and whether the dataset lacked it."""
    path = f"/datasets/{dataset_id}/addresses"
    headers = {
        "Authorization": f"Bearer {token}",
        "Idempotency-Key": place_key_for(dataset_id, held_at),
    }
    body = {"external_ref": {"scheme": PLACE_SCHEME, "value": held_at}}
    try:
        response = http.post(f"{base_url}{path}", json=body, headers=headers)
    except Exception as unreachable:
        raise UnavailableError(f"POST {path}: {unreachable}") from unreachable
    if response.status_code == _NO_CONTENT:
        return True
    if response.status_code == _CONFLICT:
        return False
    raise _refusal(response.status_code, response.text, method="POST", path=path)


def _register_dataset(
    http: HttpClient,
    base_url: str,
    token: str,
    *,
    scheme: str,
    execution_id: UUID,
    step_id: UUID,
    value: str,
    occurred_at: datetime | None,
) -> UUID:
    """One dataset registration, keyed on the step and the address together."""
    path = "/datasets"
    body: dict[str, Any] = {
        "execution_id": str(execution_id),
        "step_id": str(step_id),
        "external_ref": {"scheme": scheme, "value": value},
        "occurred_at": _instant(occurred_at),
    }
    headers = {
        "Authorization": f"Bearer {token}",
        "Idempotency-Key": dataset_key_for(step_id, value),
    }
    response = _posted(http, f"{base_url}{path}", body, headers, path)
    if response.status_code != _CREATED:
        raise _refusal(response.status_code, response.text, method="POST", path=path)
    return UUID(str(response.json()["dataset_id"]))


class HttpCataloguing:
    """Tells the keeper what is inside the data a run produced.

    Holds `scheme` for the same reason filing does, and holds the same
    one: this names the copy that was opened, and the copy that was
    opened is the copy that was filed.
    """

    def __init__(self, http: HttpClient, base_url: str, token: str, scheme: str) -> None:
        self._http = http
        self._base_url = base_url
        self._token = token
        self._scheme = scheme

    def record(self, dataset_id: UUID, address: str, manifest: Manifest) -> None:
        """Record what was found inside one copy of a run's output.

        No `occurred_at`. The other two calls carry one because they
        relay a moment that happened elsewhere, at a beamline this
        process was not watching. A description was taken here, a
        moment ago, so the keeper stamping its arrival is not an
        approximation of anything and sending a clock reading of our
        own would only be a second opinion about now.

        No idempotency key either. The far side refuses a description
        that repeats what it already holds, which is what a redelivery
        sends, and admits one that differs, which is what a second look
        sends. A key would have to be derived from the contents to tell
        those apart, which is the distinction the far side is already
        making from the contents themselves.
        """
        path = f"/datasets/{dataset_id}/manifests"
        body: dict[str, Any] = {
            "external_ref": {"scheme": self._scheme, "value": address},
            "convention": manifest.convention,
            "entries": [_entry(entry) for entry in manifest.entries],
        }
        response = _posted(self._http, f"{self._base_url}{path}", body, self._headers({}), path)
        if response.status_code != _NO_CONTENT:
            raise _refusal(response.status_code, response.text, method="POST", path=path)

    def _headers(self, extra: Mapping[str, str]) -> dict[str, str]:
        return {"Authorization": f"Bearer {self._token}", **extra}


def _entry(entry: Entry) -> dict[str, Any]:
    """One entry as the keeper takes it.

    An absent extent travels as null rather than as an object of
    nulls, because the far side reads the absence as nobody having
    measured and an object of nulls as somebody having measured
    nothing.
    """
    extent = entry.extent
    return {
        "path": entry.path,
        "role": entry.role,
        "extent": None
        if extent is None
        else {
            "shape": list(extent.shape),
            "capacity": None if extent.capacity is None else list(extent.capacity),
            "dtype": extent.dtype,
        },
    }


def _posted(
    http: HttpClient,
    url: str,
    body: Mapping[str, Any],
    headers: Mapping[str, str],
    path: str,
) -> Response:
    """One request, with any failure to get an answer named as one kind.

    The catch is wide and its scope is one call. Whatever the client
    raises when it cannot reach the keeper is a request that did not
    arrive, and the alternative to naming every library's spelling of
    that is to let the ones nobody listed escape into the worker.
    """
    try:
        return http.post(url, json=body, headers=headers)
    except Exception as failure:
        raise UnavailableError(f"POST {path} did not arrive: {failure}") from failure


def _refusal(status: int, detail: str, *, method: str, path: str) -> Exception:
    """One HTTP status, as the one kind of failure it means.

    The whole of this project's knowledge that statuses are numbers.
    """
    if status == _CONFLICT:
        return DisagreedError(detail)
    said = f"{method} {path}: {status} {detail}"
    if status == _TOO_MANY or status >= _SERVER_ERROR:
        return UnavailableError(said)
    return RefusedError(said)


def _instant(moment: datetime | None) -> str | None:
    """A timestamp as the keeper takes it, or nothing.

    `None` travels rather than being dropped, because the field is
    optional on both commands and sending it explicitly says the delivery
    carried no time. The keeper then stamps the moment it was told.
    """
    return None if moment is None else moment.isoformat()


__all__ = [
    "CLAIMED",
    "COMPLETED",
    "DISPATCHED",
    "DISPATCHED_STEP_KEYS",
    "DONE",
    "ENDED",
    "ENGINE_ENDINGS",
    "EXECUTION",
    "FOLDED",
    "HANDED_OFF",
    "LOG",
    "LOGGED_EVENT_KEYS",
    "LOG_PAGE",
    "LOG_PAGE_KEYS",
    "PARKED",
    "PLACING_WINDOW",
    "HttpCataloguing",
    "HttpClient",
    "HttpFiling",
    "HttpPlacing",
    "HttpQuerying",
    "HttpReporting",
    "HttpTracking",
    "Response",
    "arrival_key_for",
    "dataset_key_for",
    "place_key_for",
]
