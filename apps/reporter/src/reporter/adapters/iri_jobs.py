"""Asking a facility's IRI API how a batch job it was given turned out.

The fourth far side. A batch job waits in a scheduler's queue before it
runs at all, then runs for hours on many nodes, so the walk that
submitted it nearly always handed it off, and the record of how it went
is owed by whatever asks later, which is this.

## How a job is named, and why the name carries a word

The driving side names a job `iri|<resource>|<job>`: this word, the
compute resource it was submitted to, and the id the facility gave it.
A job id names nothing without its resource, which is why the resource
is there. The word is there because a reference reaches every far side a
poller asks, and a Globus task id is a bare identifier: anything not
beginning with it is somebody else's, and is `UnknownWorkError` here
without a question being sent.

Where the reference is built is not this repository and cannot be
imported from here, so the format is spelled out a second time there,
and the development tree the two are written in holds the only rule that
compares them.

## Why a completed job is not always a completed run

The scheduler reports whether it ran the program, and the program's exit
code is beside that. A job the facility calls completed with a non-zero
exit code is a failure, for the reason the Globus Compute watcher gives:
filing it as completed would record a run that produced nothing as one
that produced something. A completed job with no exit code at all is
read as completed, and whether the facility always fills the code in was
not measured.

A job can also stop with work left. The batch programs these jobs run
resume from what they find, and the driving side has a job exit
`UNFINISHED_EXIT` when its program exited 0 and its own log does not yet
say done. That, and a walltime that ran out, is reported as failed with a
reason beginning `UNFINISHED`, so whoever reads the reason can tell a job
worth submitting again from one that broke.

The same judgement exists on the driving side, in the engine that
submits these, and the development tree compares the words both read.

## Why a cancelled job is aborted rather than failed

Somebody stopped it. The driving side cancels a job when the record holds
a request to stop it, and a scheduler cancels one when a person asks it
to, and in neither case did the program break. So a cancelled job is
reported aborted, the word an engine uses for a run stopped on request,
with what the facility said as its detail. An execution waiting on it
reads ready either way and the walk taken back closes the same way, so
the word changes what a reader of the record learns and nothing else.

## What it takes

A callable from a resource and a job to the facility's job document,
rather than a client. The same arrangement the other far sides use, so
this is testable without a network or a credential. A question that gets
no answer raises, and the poller logs it and asks again on its next
pass, which is also what a job the facility no longer knows comes to:
reporting it as failed would turn a passing hiccup into a run that never
ran.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, Any, Final, cast

from reporter.watching import Ending, UnknownWorkError

if TYPE_CHECKING:
    from collections.abc import Callable, Mapping

REFERENCE_SCHEME: Final = "iri"
REFERENCE_SEPARATOR: Final = "|"
"""How the driving side names a job it handed over.

Three fields: this word, the resource and the job id. The separator
appears in neither a resource id nor a PBS job id.
"""

REFERENCE_FIELDS: Final = 3

JOB_COMPLETED: Final = "completed"
JOB_FAILED: Final = "failed"
JOB_CANCELED: Final = "canceled"
"""The facility's words for a job that has stopped. Every other word is a job still going."""

UNFINISHED_EXIT: Final = 75
WALLTIME_EXIT: Final = -29
"""The exit codes of a job that stopped with work left: by its own marker, or by its walltime."""

UNFINISHED: Final = "unfinished"
"""How the reason for a job left unfinished begins."""


@dataclass(frozen=True, slots=True)
class IriJobs:
    """How one batch job turned out, over a facility's IRI API."""

    get_job: Callable[[str, str], Any]

    def ending(self, reference: str) -> Ending | None:
        resource, job = _taken_apart(reference)
        document: Any = self.get_job(resource, job)
        if not isinstance(document, dict):
            raise TypeError(f"the facility answered {type(document).__name__} about {reference}")
        status: Any = cast("Mapping[str, Any]", document).get("status") or {}
        state = str(status.get("state") or "").strip().lower()
        code = _exit_code(status.get("exit_code"))
        if state == JOB_COMPLETED and code in (0, None):
            return Ending("Completed")
        if state == JOB_CANCELED:
            return Ending("Aborted", _why(state, code, str(status.get("message") or "")))
        if state in (JOB_COMPLETED, JOB_FAILED):
            why = _why(state, code, str(status.get("message") or ""))
            if code in (UNFINISHED_EXIT, WALLTIME_EXIT):
                return Ending(
                    "Failed", f"{UNFINISHED}, the same job submitted again carries on: {why}"
                )
            return Ending("Failed", why)
        return None


def _taken_apart(reference: str) -> tuple[str, str]:
    """The resource and the job, or the news that this is not one of ours."""
    parts = reference.split(REFERENCE_SEPARATOR)
    if len(parts) != REFERENCE_FIELDS or parts[0] != REFERENCE_SCHEME or not all(parts[1:]):
        raise UnknownWorkError(reference)
    return parts[1], parts[2]


def _exit_code(given: object) -> int | None:
    if isinstance(given, bool) or given is None:
        return None
    try:
        return int(cast("Any", given))
    except (TypeError, ValueError):
        return None


def _why(state: str, code: int | None, message: str) -> str:
    """The shortest honest account of a job that did not succeed."""
    how = state if code is None else f"{state}, exit {code}"
    said = message.strip()
    return f"{how}: {said}" if said else how


__all__ = ["JOB_CANCELED", "JOB_COMPLETED", "JOB_FAILED", "IriJobs"]
