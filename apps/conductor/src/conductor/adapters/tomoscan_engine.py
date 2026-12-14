"""An engine seam over TomoScan, driven entirely over Channel Access.

TomoScan is not bluesky and the difference is the whole of this module. A
RunEngine is an object in the conductor's own process that publishes
documents; TomoScan is a service on the control network with a state
machine exposed as records. So where `bluesky_engine` imports nothing and
calls a callable, this one connects to an address and writes to it.

    written in         the two keeper ids, and the scan's parameters
    read back          the same two ids, out of the records
    engine reference   the file TomoScan says it wrote

## The citation has to be cleared, not merely left unwritten

`Running.run` says an adapter given no citation must write no keys rather
than invent values. Obeying that literally here would be a bug. A record
holds its last value, so a scan run with no citation after one that had
ids would read those ids back and claim to belong to a step it had
nothing to do with. Metadata on a plan call cannot do that, because it is
built fresh for every call and a record is not.

So no citation means the two records are emptied, which is the same
statement in a medium that remembers. The rule is about what the engine
ends up recording, and only the bluesky version of it is satisfied by
doing nothing.

## What the routine name is for

Nothing is dispatched by it. TomoScan performs one kind of scan and what
varies between runs is the parameters, so a routine name selects nothing
and is instead checked against the set this engine was told it may run.
That turns a mistyped or unexpected operation into a refusal before
anything is written, rather than into a scan with somebody else's
settings.

Which is why the set may hold exactly one name, checked when this
engine is built. A second name does not add a capability here, it
removes the refusal that was protecting the first: whatever it named
would be accepted and would start a scan. A deployment naming several
scan types wants a mapping from name to routine, which is a change to
this adapter and not to the seam, and until that exists a widened list
is a deployment that is already wrong.

## Why it waits for the scan twice

Starting is asynchronous: writing the start record returns before the
server has picked it up, so a single wait for completion would see a scan
that has not begun, find the state still idle, and call it finished. The
wait is therefore for the state to leave idle first and to return second.
An engine that never leaves idle is a refusal rather than a success.

## What it refuses

A server that is not running, before anything is written. Writing scan
parameters into a stopped IOC leaves settings behind that the next person
to press start would inherit, and this package should not be the reason a
beamline runs somebody else's exposure time.

A server that cannot say where it will write, at the same moment and for a
reason the first check cannot reach. `ServerRunning` is driven by a one
second watchdog in TomoScan's own template, so it reports that the Python
server is alive and nothing else. It does not even report that reliably:
the same server blocks its own watchdog thread while it writes angles
into a finished file, so the record reads stopped at the end of a scan
with nothing wrong. That is why the check below reads it until a clock
runs out rather than once. Where a station composes TomoScan with a
second server holding its optics configuration, TomoScan pulls the camera
and file plugin prefixes from it at startup and carries on without them if
it is down. The watchdog keeps ticking, this adapter is waved through, and
the scan it starts writes no file. What that costs is not the scan: `Ran`
carries `engine_reference=None`, so the execution is filed with no location
and reads as a scan that simply recorded nothing. Both prefixes are
therefore read before anything is written, because an empty one is the only
warning a client gets.

## A setup is written whole, and the server is asked about it first

A step whose operation takes a setup carries the settings the keeper locked
in for it under `seams.APPLIED_SETUP`, with the step's override already
written over them. Those settings are what this writes, every one of them,
and the step's own parameters are not: `config` names the setup and
`override` has been applied, so neither is a record. Writing the whole
setup rather than what changed is the point of holding one. A record left
from the run before cannot stay behind if the setup names it.

The keeper checked the values against the setup's own description, which
says what the beamline meant to allow. Only the server can say what it will
take, so each setting is checked against it before anything is written:
that a record answers to the name, that a choice is one the record offers,
that a number is inside the limits the record publishes and whole where the
record is, and that text goes to a record holding text. A record publishing
no limits, both zero, takes any number, which is EPICS's convention rather
than this module's. Every misfit is named at once, because a setup is
repaired in one place and a refusal that named one problem at a time would
make that a loop.

The order of the writes is the order the settings arrive in, and nothing
promises that order survives the record, which may hold them as an
unordered document. A server whose records constrain one another is a
reason to give this an order, and none has been measured here.

## A step may say where its data lands

`collect` declares `at` and `output`: a place this engine writes into, and
a folder inside it. `places` says where each place sits on the host that
writes the scan's file, so the folder handed to the server is that place's
folder joined with the output. The output is relative and a folder, by the
rule the mover and the processor keep, and a place this engine was not
given is refused. The file inside the folder is still named by the server,
which numbers its own files, so a plan knows the folder before the scan and
the file after it.

Whether the folder exists is the file plugin's to say, because the file is
opened on its host and not on this one. The server copies the path to its
plugin from a callback, so the plugin's own readback is waited on until it
shows the folder, and then the plugin's answer is read: the two records
TomoScan reads as it begins a scan. The path is written first and the
answer read before anything else is written, so a folder that does not
exist has the old path put back and is refused, rather than leaving a scan
to fail when it opens its file. A setup
holding the file path is refused beside a placement, because the two would
say different things about where the file goes.

## Whether there was beam, which the server does not say

A scan taken while the beam was lost ends like any other. TomoScan writes
"Scan complete", names its file, and the file holds frames of nothing, so
nothing the server says tells it apart. At one station an operator's own
script caught it by the frames' counts, and one loss went past that check
with counts some forty times lower than its neighbours'. What did say it
was the ring's current, which a deployment names as `beam_record` beside
the least it counts as beam, `beam_floor`.

A scan is not started below the floor, and nothing is written: the same
step can run as it is once the beam returns. While the scan runs, the
record is watched by subscription rather than read, because the write
that starts a scan is held open by the server until the scan ends, so
there is no moment in between at which this module could look. The
lowest value heard is kept, and a scan during which it fell below the
floor raises `BeamLostError` once it ends, whether or not the beam came
back before the end. A refill that restores the current partway through
leaves the frames taken before it just as empty.

The watch ends with the wait. A scan still running at the bound is
handed over, and a loss after that is not seen here.

## The one failure the server's status tells apart

TomoScan ends every scan through one method, and that method writes "Scan
complete" whether the scan finished, was aborted, lost its camera or
would not overwrite a file. Only when the ending itself raises does the
status say anything else, `CLEANUP_FAILED`, and a run ending on that
raises rather than filing a file whose ending did not run. Telling an
aborted scan from a finished one would need the server to say which, and
that is a change to TomoScan rather than to this module.
"""

from __future__ import annotations

import time
from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import Final, cast

import epics

from conductor.claims import NAMESPACE_SEPARATOR
from conductor.seams import (
    APPLIED_SETUP,
    BeamLostError,
    Citation,
    Ran,
    ReferenceNotCarriedError,
    RoutineNotRunHereError,
    WorkHandedOffError,
)

SERVER_RUNNING: Final = "ServerRunning"
START_SCAN: Final = "StartScan"
SCAN_STATUS: Final = "ScanStatus"
FULL_FILE_NAME: Final = "FullFileName"
FILE_PATH: Final = "FilePath"
PLUGIN_FILE_PATH: Final = "FilePath_RBV"
PLUGIN_PATH_EXISTS: Final = "FilePathExists_RBV"
PATH_EXISTS_VALUE: Final = "Yes"
"""The file plugin's two readbacks, read under the prefix the server says it has.

The plugin's rather than the server's own `FilePathExists`, which is a
copy the server makes from a callback and can still describe the folder
before. These are the two TomoScan itself reads as it begins a scan.
"""
REFERENCE_SCHEME: Final = "tomoscan"
REFERENCE_SEPARATOR: Final = "|"
"""How a handed-off scan is named, so that something can ask after it.

A transfer handed off has a task id the service minted. A scan has no
such thing: TomoScan is a state machine in records, not a queue, and
there is no handle to quote back at it. So the reference is built here
out of what does identify the scan, and the separator is a character
that appears in neither an EPICS name nor a UUID.

The two keeper ids are in it rather than only the prefix, and that is
the whole reason this is not simply the prefix. The records hold the
scan running now. Once the next scan starts they hold that one instead,
and a watcher reading them would answer about a stranger's scan in
perfect good faith. Carrying the ids lets it compare, and say nothing
when what it found is not what it was asked about.

Whatever watches the scan afterwards takes these apart again. It is
not this repository and cannot be imported from here, so it spells the
format out a second time, and the development tree the two are written
in holds the only rule that compares them.
"""

EXECUTION_ID: Final = "KeeperExecutionId"
STEP_ID: Final = "KeeperStepId"
CAMERA_PREFIX: Final = "CameraPVPrefix"
FILE_PLUGIN_PREFIX: Final = "FilePluginPVPrefix"
"""The records this adapter knows by name.

`KeeperExecutionId` and `KeeperStepId` are not TomoScan's own. They are
added by a deployment so the keeper's ids reach the data file, which is
what lets a reporter watching the same server say which step a scan
belonged to, and what lets a person holding the file find the work that
made it.

The last two are TomoScan's own and are read rather than written. They
hold the prefixes of the camera and of the file plugin it saves through,
and this adapter reads them only to find out whether they were filled in.
"""

RUNNING_VALUE: Final = "Running"
IDLE_VALUE: Final = "Done"

CLEANUP_FAILED: Final = "Scan cleanup failed"
"""What the status reads after a scan whose own ending raised.

TomoScan writes it in one place: when ending the scan raised and its
last-resort teardown ran instead. A station's ending is where the file it
just closed gets what it was missing, the rotation angles at one of these
beamlines, so the file the server names may lack them.
"""

SETUP_NAME: Final = "config"
"""The step parameter naming the setup whose settings this writes."""

PLACEMENT: Final = ("at", "output")
"""The step parameters saying where the data lands: a place, and a folder inside it."""

WHOLE_NUMBER_TYPES: Final = frozenset({"long", "short", "char"})
"""The native record types that hold whole numbers.

`char` among them only for a record with room for one element. A character
waveform is how TomoScan serves its strings, so a `char` record with room for
more holds text, and is read as text before this is consulted.
"""

CLEARED: Final = " "
"""What is written to a citation record when there is no citation.

A single space rather than the empty string, and this is the difference
between clearing a record and believing you did. These are character
waveforms, so an empty string is a write of zero elements, which the
server accepts and ignores: the record keeps the last scan's ids and a
reporter reads them off the next scan as though they were its own.

Measured against caproto, where put("") leaves a uuid in place and
put(" ") clears it. A space reads back as the empty string, so nothing
downstream has to know this happened.
"""


class EngineError(RuntimeError):
    """An engine that could not be asked to run anything."""


class UnreachableEngineError(EngineError):
    """Nothing answered at the prefix this engine was pointed at.

    `started` separates two situations that read alike in a log and want
    opposite responses. A server that never answered means nothing was
    asked of the station and nobody need go and look. A server that
    stopped answering after the start was written means a scan was begun
    and is now out of sight, so whatever it was driving may still be
    moving. Saying the first when the second happened is the error worth
    engineering against, because it tells somebody to do nothing.
    """

    def __init__(self, record: str, *, started: bool = False) -> None:
        self.record = record
        self.started = started
        if started:
            super().__init__(
                f"nothing answered at {record!r} after the scan had been started, "
                "so whether it is still running is unknown"
            )
        else:
            super().__init__(f"nothing answered at {record!r}, so no scan was started")


class EngineNotRunningError(EngineError):
    """The server is reachable and is not accepting scans."""

    def __init__(self, record: str, said: str, waited: float) -> None:
        self.record = record
        self.said = said
        self.waited = waited
        super().__init__(
            f"{record} says {said!r} rather than {RUNNING_VALUE!r} "
            f"and still did after {waited}s, "
            "so nothing was written and no scan was started"
        )


class ScanDidNotStartError(EngineError):
    """The start was written and the server stayed idle."""

    def __init__(self, routine: str, waited: float) -> None:
        self.routine = routine
        self.waited = waited
        super().__init__(
            f"{routine!r} was started and the engine was still idle "
            f"after {waited}s, so nothing can be said about how it went"
        )


class ScanDidNotFinishError(EngineError):
    """The scan began and was still going when the wait ran out."""

    def __init__(self, routine: str, waited: float) -> None:
        self.routine = routine
        self.waited = waited
        super().__init__(
            f"{routine!r} was still running after {waited}s; it has not been "
            "stopped, and whether it finishes is now a question for the beamline"
        )


class ScanCleanupFailedError(EngineError):
    """The scan ran and the server reported that ending it failed.

    Not a scan that did not finish: the server let go of it. What it did
    not do is end it the way it ends every other scan, so the file it
    names is not filed as though it were whole.
    """

    def __init__(self, routine: str) -> None:
        self.routine = routine
        super().__init__(
            f"{routine!r} ran and the server ended it reporting {CLEANUP_FAILED!r}, so the "
            "file it names may lack what the end of a scan writes into it"
        )


class EngineNotConfiguredError(EngineError):
    """The server is running and came up without somewhere to write.

    Separate from `EngineNotRunningError` because the two want different
    people. A stopped server is started from the same screen that
    dispatched the work. This one means the server started in the wrong
    order, before whatever holds its optics configuration, and the repair
    is to start that and restart this.
    """

    def __init__(self, records: tuple[str, ...]) -> None:
        self.records = records
        listed = " and ".join(records)
        verb = "is" if len(records) == 1 else "are"
        super().__init__(
            f"{listed} {verb} empty, so this server does not know where to write. "
            "A scan would run and record no file. Nothing was written and no scan "
            "was started."
        )


class ManyRoutinesError(EngineError):
    """Several routines were named for an engine that performs one.

    Not a `RoutineNotRunHereError`, which is the walk's word for work
    that landed at a beamline that does not do it. This is a
    deployment that cannot be driven correctly at all, so it is raised
    where the engine is built and never reaches a walk.
    """

    def __init__(self, routines: frozenset[str]) -> None:
        self.routines = routines
        listed = ", ".join(sorted(routines))
        super().__init__(
            f"this engine performs one routine and was given {len(routines)}: {listed}. "
            "A name here selects nothing, so every one of them would start the same "
            "scan."
        )


class UnknownRoutineError(EngineError, RoutineNotRunHereError):
    """A routine this engine was not told it may run.

    Both bases carry weight. The first puts it with this adapter's other
    failures, and the second is what a walk catches, so a beamline whose
    engine does not do something refuses the step instead of reporting
    the engine broken.
    """

    def __init__(self, routine: str, known: frozenset[str]) -> None:
        self.known = known
        listed = ", ".join(sorted(known)) or "nothing"
        super().__init__(routine, f"this engine runs {listed}, and was asked for {routine!r}")


class SetupNotCarriedError(EngineError):
    """A step names a setup and arrived without the settings it names.

    The work intake reads them from the keeper before a walk begins, so a
    step reaching this without them was handed over by something that did
    not. Writing the step's own parameters instead would write a record
    called `config`, which a server answers by not existing.
    """

    def __init__(self, named: str) -> None:
        self.named = named
        super().__init__(
            f"this step names setup {named!r} and carries none of its settings, "
            "so nothing was written and no scan was started"
        )


class PlacementRefusedError(EngineError):
    """Where a step says its data should land is somewhere this engine will not write.

    `restored` says the server's file path had already been written and
    was put back, which is the one refusal here that wrote anything.
    """

    def __init__(self, reason: str, *, restored: bool = False) -> None:
        self.reason = reason
        self.restored = restored
        done = (
            "The file path was put back, nothing else was written"
            if restored
            else "Nothing was written"
        )
        super().__init__(f"{reason}. {done} and no scan was started")


class SettingsRefusedError(EngineError):
    """Settings the server would not take as given, found before any was written."""

    def __init__(self, misfits: tuple[str, ...]) -> None:
        self.misfits = misfits
        super().__init__(
            "the server would not take "
            + "; ".join(misfits)
            + ". Nothing was written and no scan was started"
        )


@dataclass
class TomoscanEngine:
    """Runs one scan on one TomoScan server, and reads the join back out."""

    prefix: str
    routines: frozenset[str]
    places: Mapping[str, str] = field(default_factory=dict[str, str])
    """Where each place this engine writes into sits, on the host that writes the file.

    A folder on that host rather than on this one, because the scan's file
    is opened there. Empty means this engine places nothing, and a step
    naming a place is refused.
    """
    namespaces: tuple[str, ...] = ()
    """The station's namespaces as the deployment named them, or empty to read them off the prefix.

    Taken as given. The configuration is where a list is held to the one
    rule it has to keep, that one entry holds the prefix, because a list
    that broke it is a file somebody has to fix rather than an engine
    anything could build.
    """

    def __post_init__(self) -> None:
        """Refuse a widened allowlist before anything can ask for a run.

        At construction rather than at the run, because a deployment
        that has named a second routine is wrong before any work
        arrives, and the useful moment to say so is the one where
        somebody is watching the unit start.
        """
        if len(self.routines) > 1:
            raise ManyRoutinesError(self.routines)

    connect_timeout: float = 5.0
    start_timeout: float = 30.0
    scan_timeout: float = 14400.0
    """How long one scan is waited for before the walk stops waiting.

    Four hours, and the number it replaced was one. That was not a
    margin, it was a coin toss: 19-BM wrote a 603GB scan and then a
    1205GB scan on 20261104, finishing 59 minutes and 42 seconds apart,
    against a bound of 60 minutes. Eighteen seconds, and the next scan
    up was already twice the size of the one before it.

    The file timestamps are an upper bound on the second scan rather
    than a measurement of it, since the gap holds whatever idle sat
    between the two. The conclusion does not need the difference.

    Four hours is a guess informed by one station, which is why this is
    settable per deployment now. A beamline that knows its longest scan
    says so in its run table and stops inheriting somebody else's
    arithmetic.
    """
    poll_interval: float = 0.5
    path_timeout: float = 5.0
    """How long the server is given to say whether a folder it was handed exists.

    It does not know at once: the path is copied to the file plugin, which
    looks, and the answer comes back through a record of the server's own.
    """
    running_timeout: float = 30.0
    """How long a stopped-looking server is given to say otherwise.

    Not a courtesy. A real station publishes `ServerRunning` as stopped
    for seconds at a time while nothing is wrong, because the server
    writes rotation angles into the finished file with h5py, and h5py
    holds the interpreter lock for the length of every call it makes. The
    watchdog thread that feeds the record is not late, it is not run at
    all. Sixteen seconds of that was measured at a station writing a file
    of about a terabyte, which is the published value this default is
    sized against rather than a guess.

    So a single read cannot tell a server that has died from one that is
    closing the scan before this one. Reading until the clock runs out
    tells them apart, and the cost of being wrong is asymmetric: waiting
    on a dead server delays a refusal, where refusing a live one aborts a
    walk that would have worked.
    """

    beam_record: str | None = None
    """The record saying how much beam there is, or None to start scans without asking.

    A full record name rather than a suffix of the prefix, because the beam
    is the facility's and is served by none of a beamline's servers.
    """
    beam_floor: float = 0.0
    """The least the beam record may read for a scan to count as taken with beam.

    In whatever unit the record publishes. Only compared, never converted.
    """

    _pvs: dict[str, epics.PV] = field(default_factory=dict[str, epics.PV], init=False)
    _started: bool = field(default=False, init=False)
    """Whether the start has been written for the run in progress.

    Set between connecting to the start record and writing it, because
    a connection that fails leaves nothing asked for while a write that
    does not come back may have begun a scan.
    """

    @property
    def station(self) -> tuple[str, ...]:
        """The namespaces a claim at this server's station may name.

        The deployment's own list when it named one. Otherwise the prefix up
        to its first separator: `19bm:TomoScan:` is served by the station
        that serves `19bm:det:`, so what a claim can be compared against is
        `19bm:` rather than the whole prefix. Comparing the whole would
        refuse every honest claim at the beamline, because no procedure
        claims the scan server itself.

        That segment is a reading of a naming habit and not the station.
        The motors at 19-BM are served under `19bmSoft:` and `19bmHXP:`,
        neither of which begins `19bm:`, and a sample stage served under
        two names can share at most one of them with its scan server.
        Which is why a deployment can name the station whole.
        """
        if self.namespaces:
            return self.namespaces
        head, separator, _ = self.prefix.partition(NAMESPACE_SEPARATOR)
        return (head + separator if separator else self.prefix,)

    def run(self, routine: str, parameters: Mapping[str, object], cites: Citation | None) -> Ran:
        """Set a scan up, start it, wait for it, and say what it recorded."""
        if routine not in self.routines:
            raise UnknownRoutineError(routine, self.routines)

        records = _records(parameters)
        folder = placed_folder(parameters, self.places)
        if folder is not None and FILE_PATH in records:
            raise PlacementRefusedError(
                f"the setup holds {FILE_PATH} and this step names a folder of its own, "
                "and the two would put the file in different places"
            )
        self._started = False
        self._refuse_if_not_running()
        self._refuse_if_it_cannot_write()
        self._refuse_what_it_would_not_take(records)
        heard = self._watch_beam()
        try:
            if folder is not None:
                self._place(folder)

            # The citation before the settings, and both before the start, so
            # that a scan is never running with ids from the run before it.
            self._write_citation(cites)
            for name, value in records.items():
                self._required(name).put(value, wait=True)

            # What the engine had produced before being asked, so that whether
            # it ran can be decided from evidence afterwards rather than from
            # catching it in the act. See the module docstring.
            before = (self._text(SCAN_STATUS), self._text(FULL_FILE_NAME))

            # The scan's budget, not pyepics' thirty second default. A busy
            # record holds this write open until the scan ends, so the default
            # would abandon the wait on any scan longer than half a minute.
            start = self._required(START_SCAN)
            self._started = True
            start.put(1, wait=True, timeout=self.scan_timeout)
            self._await_started(before, limit=self.start_timeout, routine=routine)
            self._await_state(leaving=False, limit=self.scan_timeout, routine=routine, cites=cites)
        finally:
            lowest = self._unwatch_beam(heard)

        recorded = self._read_citation()
        # Blanked once the scan is over, because a scan somebody runs by
        # hand next writes no ids, and a watcher would file it under these.
        # Not on a handoff, whose scan is still running and still needs them.
        self._write_citation(None)
        if recorded != cites:
            raise ReferenceNotCarriedError(routine=routine, asked=cites, got=recorded)
        if self._text(SCAN_STATUS) == CLEANUP_FAILED:
            raise ScanCleanupFailedError(routine)
        if lowest is not None and lowest < self.beam_floor:
            raise BeamLostError(
                f"{self.beam_record} fell to {lowest} while {routine!r} ran, below the "
                f"floor of {self.beam_floor}, so {self._text(FULL_FILE_NAME) or 'its file'} "
                "was taken without beam"
            )

        return Ran(
            cites=recorded,
            engine_reference=self._text(FULL_FILE_NAME) or None,
            said=self._text(SCAN_STATUS),
        )

    def _watch_beam(self) -> tuple[list[float], int] | None:
        """Refuse to start without beam, then keep every value the beam record reports.

        None when this engine was given no beam record. The first value is
        the one read here, so a scan too short for the record to change
        is still judged by what the beam was when it began.
        """
        if self.beam_record is None:
            return None
        channel = self._channel(self.beam_record)
        now = channel.get(use_monitor=False)
        if now is None:
            raise UnreachableEngineError(self.beam_record)
        if float(now) < self.beam_floor:
            raise BeamLostError(
                f"{self.beam_record} reads {float(now)}, below the floor of "
                f"{self.beam_floor}, so nothing was written and no scan was started"
            )
        heard = [float(now)]

        def keep(value: object = None, **_: object) -> None:
            if isinstance(value, int | float):
                heard.append(float(value))

        return heard, channel.add_callback(keep)

    def _unwatch_beam(self, watching: tuple[list[float], int] | None) -> float | None:
        """Stop listening to the beam record, and say the lowest it reported."""
        if watching is None or self.beam_record is None:
            return None
        heard, index = watching
        channel = self._pvs.get(self.beam_record)
        if channel is not None:
            channel.remove_callback(index)
        return min(heard)

    def _refuse_if_not_running(self) -> None:
        """Refuse a server that stays stopped. See `running_timeout`."""
        said = self._text(SERVER_RUNNING)
        if said == RUNNING_VALUE:
            return
        deadline = time.monotonic() + self.running_timeout
        while time.monotonic() < deadline:
            time.sleep(self.poll_interval)
            said = self._text(SERVER_RUNNING)
            if said == RUNNING_VALUE:
                return
        raise EngineNotRunningError(self._name(SERVER_RUNNING), said, self.running_timeout)

    def _refuse_if_it_cannot_write(self) -> None:
        """Both prefixes, read before anything is written. See the module docstring.

        Stripped rather than tested for emptiness, because a server that
        was handed a blank by whatever configures it holds a space and
        not an empty string, and the two mean the same thing here.
        """
        empty = tuple(
            self._name(suffix)
            for suffix in (CAMERA_PREFIX, FILE_PLUGIN_PREFIX)
            if not self._text(suffix).strip()
        )
        if empty:
            raise EngineNotConfiguredError(empty)

    def _refuse_what_it_would_not_take(self, records: Mapping[str, object]) -> None:
        """Every setting checked against the record it names. See the module docstring."""
        misfits: list[str] = []
        for name, value in records.items():
            try:
                record = self._required(name)
            except UnreachableEngineError:
                misfits.append(f"{name!r}, which no record here answers to")
                continue
            ctrl = record.get_ctrlvars(timeout=self.connect_timeout) or {}
            misfit = _misfit(value, record, ctrl)
            if misfit is not None:
                misfits.append(f"{name} = {value!r}, {misfit}")
        if misfits:
            raise SettingsRefusedError(tuple(misfits))

    def _place(self, folder: str) -> None:
        """Hand the server the folder, and put its old one back if it says there is none.

        First of the writes, so that a folder that does not exist costs one
        record put back rather than a set of settings left behind.
        """
        plugin = self._text(FILE_PLUGIN_PREFIX).strip()
        previous = self._text(FILE_PATH).strip()
        self._required(FILE_PATH).put(folder, wait=True)
        refusal = self._plugin_refusal(plugin, folder)
        if refusal is None:
            return
        self._required(FILE_PATH).put(previous or CLEARED, wait=True)
        raise PlacementRefusedError(refusal, restored=True)

    def _plugin_refusal(self, plugin: str, folder: str) -> str | None:
        """Why the file plugin will not write into this folder, or None if it will.

        Its readback is waited on until it shows the folder, because the
        server hands the path over from a callback; only then does its
        answer about whether the folder exists describe this folder.
        """
        wanted = folder.rstrip("/")
        deadline = time.monotonic() + self.path_timeout
        while self._read(plugin + PLUGIN_FILE_PATH).strip().rstrip("/") != wanted:
            if time.monotonic() >= deadline:
                return (
                    f"the server did not hand {folder!r} to its file plugin within "
                    f"{self.path_timeout}s"
                )
            time.sleep(self.poll_interval)
        if self._read(plugin + PLUGIN_PATH_EXISTS) != PATH_EXISTS_VALUE:
            return f"its file plugin says {folder!r} does not exist and did not create it"
        return None

    def _write_citation(self, cites: Citation | None) -> None:
        """Both ids, or two empty records. See the module docstring."""
        execution = cites.execution_id if cites else CLEARED
        step = cites.step_id if cites else CLEARED
        self._required(EXECUTION_ID).put(execution, wait=True)
        self._required(STEP_ID).put(step, wait=True)

    def _read_citation(self) -> Citation | None:
        execution, step = self._text(EXECUTION_ID), self._text(STEP_ID)
        if not execution and not step:
            return None
        return Citation(execution_id=execution, step_id=step)

    def _await_started(self, before: tuple[str, str], *, limit: float, routine: str) -> None:
        """Wait for the engine's own output to move, which is what starting looks like.

        Not for the busy record to leave idle, because against a real
        TomoScan there is no moment at which a client can see that. Its
        StartScan is a busy record, so the write is held open until the
        scan ends and the state has already come back by the time the
        caller regains control. Waiting for that edge passed here only
        because pyepics answers a get from a monitor cache that was
        measured running fifty milliseconds behind, which is luck rather
        than a design and would have failed on a loaded host.

        What both kinds of server have in common is that a scan which
        happened leaves different output behind than the scan before it.
        So this waits for that, and a server holding the write open
        satisfies it on the first look.

        The assumption is that a scan changes its status or its file
        name. TomoScan numbers its files, so ordinarily both move. A
        station configured to overwrite one file could produce a scan
        this cannot see, and would be reported as never having started.
        """
        deadline = time.monotonic() + limit
        while time.monotonic() < deadline:
            if (self._text(SCAN_STATUS), self._text(FULL_FILE_NAME)) != before:
                return
            time.sleep(self.poll_interval)
        raise ScanDidNotStartError(routine, limit)

    def _await_state(
        self, *, leaving: bool, limit: float, routine: str, cites: Citation | None = None
    ) -> None:
        """Wait for the engine to come back to idle, or hand the scan over.

        `leaving` is kept so a caller has to say which edge it means, and
        the start edge is refused rather than silently waited for. There
        is no start edge to wait for: a busy record holds the write open
        until the scan ends, so by the time a client can look, the scan
        it started is already over.

        Running out of time is a handoff rather than a failure, which it
        was not until a station was measured finishing a scan eighteen
        seconds inside the bound. Nothing here stops the scan, so a
        refusal said the step broke while the beamline went on taking
        the data and got it, and the record kept that for good because a
        procedure's history is append-only.

        What the walk does with its claim does not change. The claim was
        released on the old exception too, the moment it left the block
        that granted it, so the stage was already turning unprotected.
        The difference is only whether the record can later be made
        true.

        Without a citation it is still a failure, and that is not a
        fallback. The ids are what a watcher compares against the
        records to know the scan it finds is the one it was asked about.
        A handoff nobody can resolve is a step left open for good, which
        is worse than one wrongly closed.
        """
        if leaving:
            raise ScanDidNotStartError(routine, limit)
        deadline = time.monotonic() + limit
        while time.monotonic() < deadline:
            if self._text(START_SCAN) == IDLE_VALUE:
                return
            time.sleep(self.poll_interval)
        if cites is None:
            raise ScanDidNotFinishError(routine, limit)
        raise WorkHandedOffError(routine=routine, reference=scan_reference(self.prefix, cites))

    def _name(self, suffix: str) -> str:
        return f"{self.prefix}{suffix}"

    def _text(self, suffix: str) -> str:
        """One record as a string, read from the server rather than a cache.

        `as_string` matters rather than being tidy: several of these are
        character waveforms, and reading one without it gives an array of
        integers that compares equal to nothing.

        `use_monitor=False` matters more. pyepics answers a get from the
        last value a monitor delivered, and that value was measured
        running fifty milliseconds behind the server immediately after a
        put returns. Every decision in this module is about what the
        engine is doing now, and fifty milliseconds is long enough to
        decide it wrongly.

        The count matters for the same reason, and skipping the cache does
        not reach it. pyepics asks a fresh read for as many elements as the
        last monitor update carried, so a record read after it grew and
        before the update saying so has landed comes back at its old
        length: "Scanning" is eight characters, and "Scan complete" read
        that way is "Scan com". Asking for every element the record has
        room for returns all it holds, whether the server sends only that
        or pads the rest with nulls, because the string ends at the first
        null.
        """
        return self._read(self._name(suffix))

    def _read(self, name: str) -> str:
        """A record by its full name, read as `_text` reads one of the server's."""
        record = self._channel(name)
        value = record.get(count=record.nelm, as_string=True, use_monitor=False)
        return "" if value is None else str(value)

    def _required(self, suffix: str) -> epics.PV:
        return self._channel(self._name(suffix))

    def _channel(self, name: str) -> epics.PV:
        """A connected channel to a record by its full name, from the cache or afresh."""
        cached = self._pvs.get(name)
        if cached is not None:
            if cached.wait_for_connection(timeout=self.connect_timeout):
                return cached
            self._discard(name)
        fresh = epics.PV(name, connection_timeout=self.connect_timeout)
        self._pvs[name] = fresh
        if not fresh.wait_for_connection(timeout=self.connect_timeout):
            raise UnreachableEngineError(name, started=self._started)
        return fresh

    def _discard(self, name: str) -> None:
        """Throw a channel away so that the next one searches afresh.

        A channel that cannot be resolved is searched for again on a
        widening interval, so a server that returns after a long
        absence goes unnoticed for as long as that interval has grown.
        Measured at a beamline, a three minute outage left the held
        channel blind for over a minute after the server was back,
        while a channel built in the same process reached the same
        record in the same instant. Waiting on the held one again
        inherits the schedule that grew while nobody was asking.

        Clearing is what begins a new search. Disconnecting alone
        leaves the library's entry for the name behind, and the next
        channel built for that name is handed the unresolved one back.
        """
        pv = self._pvs.pop(name, None)
        if pv is None:
            return
        chid = pv.chid
        pv.disconnect()
        epics.ca.clear_channel(chid)

    def close(self) -> None:
        """Drop every connection this engine opened."""
        for name in list(self._pvs):
            self._discard(name)


def _records(parameters: Mapping[str, object]) -> Mapping[str, object]:
    """What a run writes to the server, by record. See the module docstring."""
    if SETUP_NAME not in parameters:
        return {name: value for name, value in parameters.items() if name not in PLACEMENT}
    applied = parameters.get(APPLIED_SETUP)
    if not isinstance(applied, Mapping):
        raise SetupNotCarriedError(str(parameters[SETUP_NAME]))
    settings = cast("Mapping[str, object]", applied).get("settings")
    if not isinstance(settings, Mapping):
        raise SetupNotCarriedError(str(parameters[SETUP_NAME]))
    return cast("Mapping[str, object]", settings)


def placed_folder(parameters: Mapping[str, object], places: Mapping[str, str]) -> str | None:
    """The folder a step's data lands in, on the host that writes it, or None if it names none.

    A place and an output together or not at all: a place alone would put
    every scan in its root, and an output alone has nothing to sit inside.
    The output is a folder, because the server names the file itself.
    """
    at, output = parameters.get("at"), parameters.get("output")
    if at is None and output is None:
        return None
    if at is None or output is None:
        given, missing = ("at", "output") if output is None else ("output", "at")
        raise PlacementRefusedError(f"this step names {given!r} and not {missing!r}")
    root = places.get(str(at))
    if root is None:
        held = ", ".join(sorted(places)) or "none"
        raise PlacementRefusedError(
            f"{at!r} is not a place this engine writes into; it holds {held}"
        )
    text, folder = _within(output, "output")
    if not folder:
        raise PlacementRefusedError(
            f"{text!r} names a file; a collect output is a folder, because the server "
            "names the file it writes"
        )
    return f"{root.rstrip('/')}/{text}"


def _within(path: object, parameter: str) -> tuple[str, bool]:
    """A path inside a place and whether it is a folder, refused if it could leave the place.

    The rule the mover and the processor keep, written out again because
    adapters do not import each other; a test feeds all three the same paths
    so the copies cannot drift apart unnoticed.
    """
    text = str(path or "").strip()
    if not text:
        raise PlacementRefusedError(f"a collect step was given no {parameter!r}")
    if text.startswith("/"):
        raise PlacementRefusedError(
            f"{text!r} starts at a root; a collect {parameter!r} is relative to its place"
        )
    if any(ord(character) < 32 for character in text):
        raise PlacementRefusedError(f"{text!r} holds a control character")
    folder = text.endswith("/")
    segments = (text[:-1] if folder else text).split("/")
    if any(segment in ("", ".", "..") for segment in segments):
        raise PlacementRefusedError(
            f"{text!r} has an empty, '.' or '..' segment, so it could name somewhere outside "
            "its place"
        )
    return text, folder


def _misfit(value: object, record: epics.PV, ctrl: Mapping[str, object]) -> str | None:
    """Why a record would not take this value as given, or None when it would.

    The record's type is read as the part after the DBR form, so a double
    served in its time form is still read as a double.

    Whether a character record holds text is read from how many elements
    it has room for, not from how many its last monitor update carried.
    The second is only how long the value happens to be: a blank is one
    character, and judging by it called a text record a number.
    """
    offered = cast("tuple[object, ...]", ctrl.get("enum_strs") or ())
    choices = tuple(str(choice) for choice in offered)
    if choices:
        if isinstance(value, str) and value in choices:
            return None
        if isinstance(value, int) and not isinstance(value, bool) and 0 <= value < len(choices):
            return None
        return f"which is not one of {list(choices)}"
    native = record.type.rpartition("_")[2]
    if native == "string" or (native == "char" and record.nelm > 1):
        return None if isinstance(value, str) else "which is not text, and this record holds text"
    if isinstance(value, str):
        return "which is text, and this record holds a number"
    if isinstance(value, bool) or not isinstance(value, int | float):
        return f"which is a {type(value).__name__}, and this record holds a number"
    if native in WHOLE_NUMBER_TYPES and not float(value).is_integer():
        return "which is not whole, and this record holds whole numbers"
    lower, upper = ctrl.get("lower_ctrl_limit"), ctrl.get("upper_ctrl_limit")
    if (
        isinstance(lower, int | float)
        and isinstance(upper, int | float)
        and lower < upper
        and not lower <= value <= upper
    ):
        return f"which is outside this record's limits, {lower} to {upper}"
    return None


__all__ = [
    "EngineError",
    "EngineNotConfiguredError",
    "EngineNotRunningError",
    "ManyRoutinesError",
    "PlacementRefusedError",
    "ScanCleanupFailedError",
    "ScanDidNotFinishError",
    "ScanDidNotStartError",
    "SettingsRefusedError",
    "SetupNotCarriedError",
    "TomoscanEngine",
    "UnknownRoutineError",
    "UnreachableEngineError",
    "placed_folder",
    "scan_reference",
]


def scan_reference(prefix: str, cites: Citation) -> str:
    """Name a scan that outlived its walk, so something can ask after it.

    See `REFERENCE_SCHEME` for why the keeper's two ids travel in it
    rather than the prefix alone.
    """
    return REFERENCE_SEPARATOR.join((REFERENCE_SCHEME, prefix, cites.execution_id, cites.step_id))
