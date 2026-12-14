"""The compute engine that submits a batch job through a facility's IRI API.

`conductor.adapters.globus_process` declares what it needs of a compute
service and imports nothing, so something has to speak to one. This is
the second thing that does, beside `reconstructions.py`, and it lives
here for the same reason: it depends on one facility's service and most
beamlines will never submit a job through it.

`run.profile` names `batch_jobs:processor`. A conductor runs one engine
per routine, so on one conductor this and `reconstructions:processor` are
alternatives: a beamline that wants both runs them in two conductors.

## What it is for, and how it differs from the tomocupy profile

The tomocupy profile runs one command on one node over one data file.
This submits a whole batch job: a program the facility already runs,
given a folder of scans, on as many nodes as the deployment pays for,
for as long as the job takes. The job that shaped it stitches and
reconstructs a mosaic, reads every scan in an experiment's data folder
and writes under that experiment's analysis folder, on some fifty nodes.

So the input is whatever the step names, a file or a whole folder, and
nothing here counts what a folder holds. Which data a program needs is
the program's business, and only the compute host can see the folder.

## What the facility's API is, and what of it was confirmed

The facility serves the IRI Facility API, version 2, and publishes its
OpenAPI document and a page of examples. What this uses was read off
those two, not measured against a running service:

- a job is submitted with a POST to `compute/job/<resource>`, its body a
  PSI/J job specification, and answered with the job, whose `id` names it;
- a job is cancelled with a DELETE to `compute/cancel/<resource>/<job>`,
  answered with no content, which the facility's reference
  implementation serves and its document marks required;
- a job is asked after with a GET to `compute/status/<resource>/<job>`,
  `historical=true` so a finished job is still found, and answered with
  the job, whose `status` holds a `state`, a `message` and an `exit_code`;
- a resource's own state is a GET to `status/resources/<resource>`,
  answered with a `current_status` of `up`, `down`, `degraded` or
  `unknown`, and the facility's examples use one id for Polaris both
  there and in the compute paths;
- a submission may carry an `Idempotency-Key` header, and a retry with the
  same key and body returns the first answer rather than a second job,
  where the facility's deployment keeps the keys;
- a job's state is one of `new`, `queued`, `held`, `active`, `completed`,
  `failed` and `canceled`, PSI/J's words;
- the token is a bearer token the facility's token store hands out under
  the name `iri`, valid for two days and refreshed for seven, after which
  a person has to log in again.

Measured on the beamline's host by the agent that submits these jobs
today: the base, the submit and status paths, a body of exactly this
shape with the `#PBS` lines of a script ignored, a status carrying the
id, the state and an exit code, the six states above less `new`, a
walltime that ran out reported as exit `WALLTIME_EXIT`, and an expired
token answered with HTTP 401.

What was not confirmed, and is worth checking on the first real run:

- which other negative exit codes PBS passes through. Only
  `SCHEDULER_START_FAILURES`, PBS's codes for a job it could not start,
  are read as a place that could not run the work;
- what the facility does with a job name holding hyphens and digits. The
  name is the citation with its spaces made hyphens, because PBS refuses
  a name with a space in it;
- the facility's examples run their command as `/bin/bash -lc` with no
  launcher, so the command runs once in the job, on its first node, and
  starts whatever parallel work it does itself. The program here is
  expected to do exactly that, as a PBS script does.

## A setup names the program and its size, and the deployment its ceiling

A setup holds `script`, the absolute path of the program on the compute
host. It may hold `nodes` and `walltime`, in seconds, because two jobs
one beamline runs differ in both, and `done-marker` and `done-text`,
described below. Every other setting becomes one `--name value` argument
after the program, in the order the setup gives them; the job that shaped
this takes none, and sets everything in variables at its top. The step's
input and output reach the program as the variables `INPUT_VARIABLE` and
`OUTPUT_VARIABLE` name, each a full path on the compute host, and as the
working folder, which is the output folder.

The unit names a ceiling for each of the two, which is also what a setup
naming neither gets, and a setup asking for more is refused before
anything is submitted. The project, the queue and the file systems the
job mounts come from the unit alone. That keeps the rule
`conductor.adapters.globus_process` gives: a procedure able to name its
own node count could spend an allocation while reading like any other
step, so what a step can spend is bounded by what the deployment set,
and whose allocation it spends is not a step's to say.

## A setup pins what the job runs, and the job checks it where it runs

A program on a shared file system can be edited by whoever owns it, and
a setup naming it by path alone would run whatever the path holds that
day under a revision somebody approved for something else. So a setup
may hold `script-sha256`, the digest of the program, and `manifest` with
`manifest-sha256`, a file listing everything the program calls in the
form `sha256sum` writes, and the digest of that list. The job checks the
program, then the list, then every file the list names, before the
program starts, and exits `CHANGED_EXIT` at the first that differs or is
missing. A path in the list is read beside the list unless it is absolute.

The check runs in the job rather than here for the reason the done
marker does: the files are on the compute host, and a check made before
submitting would be stale by the time a queued job ran. A changed file
fails with no kind and a reason beginning `CHANGED`, because nothing an
agent may do on its own cures it. What cures it is a person reading the
change and writing a new revision of the setup with the new digests.

Which setups must pin, and that a step may not override a pin, is the
setup register's to hold, because a profile cannot tell a setup a person
wrote from an override an agent asked for.

## Settings named like shell variables reach the program as variables

A batch script takes what it is told through its environment, as `qsub
-v` hands it, rather than on a command line. A setting whose name is
spelled like a shell variable, in capitals, digits and underscores, is
set in the job's environment and not passed as an argument, and the two
variables the step's paths travel in may not be named that way.

## Why a job that completed is not always a job that finished

The job that shaped this is resumable. Every step of it skips work
already done, and it is submitted again until the last line of its own
log says it is done, so a job the scheduler calls completed with exit 0
may have stopped with work left. A setup naming `done-marker`, a file
the program writes, relative to the output folder or absolute, has the
job read that file's last line once the program exits 0, and exit
`UNFINISHED_EXIT` unless the line holds `done-text`, `done` when the
setup names none. So the check runs where the file is, and nothing here
needs the facility's file reading.

A job that exits `UNFINISHED_EXIT`, and one whose walltime ran out, fails
with a reason beginning `UNFINISHED`, which says the same job submitted
again would carry on from where it stopped. It is none of the failure
kinds, because those are shared with whatever reads a failure and adding
one is a change of its own; the reason is what tells it apart.

## Why the output folder is not refused when it holds something

The tomocupy profile refuses one, because tomocupy empties its output
folder before writing. A batch program decides for itself what to do
with what it finds, and the job that shaped this resumes from it: it is
submitted again until its log says it is done. So the folder is made if
it is missing and left alone if it is not, and the program's own output
and errors go to `STDOUT_NAME` and `STDERR_NAME` inside it.

## Why a submission is retried under one key

A request that times out may have reached the facility and started a
job. Raising then would let a plan try another place and run the work
twice, and submitting again with a fresh request could start a second
job here. The key closes both: every attempt carries the same one, so a
second attempt that reaches a facility which already took the first is
answered with the first job. After `SUBMIT_ATTEMPTS` the submission is
refused, saying the job may have been taken and under which key.

A facility may run the API without the store the keys need, and this one
does: it answers any request carrying a key with `KEY_NOT_KEPT` and starts
nothing. The submission is then sent once more without a key, and that
one is not repeated, because nothing would stop a second request starting
a second job. An unanswered keyless submission is refused, naming the job
as the facility's queue shows it, so a person or an agent can look for it
there before submitting again.

## What kind of failure a failed job was

A resource the facility reports `down` is refused before anything is
submitted, as a place that is unavailable, and so is one the facility
cannot say anything about or does not know. A token the store cannot
hand out, or one the facility refuses, is access refused, because the
cure is a person logging in. A job the scheduler could not start is a
place that could not run the work. A job left unfinished fails with no
kind and the reason above. A job that ran and exited non-zero otherwise,
and one somebody canceled, fail with no kind: nothing about the next
attempt is clearer for knowing it.

## What is not tested here

The service itself. The job this renders, the answers it reads and the
order it asks in are tested with the HTTP library stood in for, and the
first real submission is what checks the rest.
"""

from __future__ import annotations

import os
import re
import shlex
import time
import tomllib
import uuid
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING, Any, Final, cast

import httpx
from alcf_tokens.auth import ServiceName, get_access_token

from conductor.adapters.globus_process import (
    FAILED,
    SUCCEEDED,
    ComputeError,
    GlobusProcess,
    ProcessRefusedError,
    SettingsError,
    configurations_from,
    places_from,
)
from conductor.seams import (
    PLACE_UNAVAILABLE,
    AccessRefusedError,
    NoAnswerError,
    PlaceUnavailableError,
    Said,
)

if TYPE_CHECKING:
    from collections.abc import Callable, Mapping

API_VARIABLE: Final = "CORA_IRI_API"
RESOURCE_VARIABLE: Final = "CORA_IRI_RESOURCE"
ACCOUNT_VARIABLE: Final = "CORA_IRI_ACCOUNT"
QUEUE_VARIABLE: Final = "CORA_IRI_QUEUE"
PBS_PLACE_VARIABLE: Final = "CORA_IRI_PBS_PLACE"
NODES_VARIABLE: Final = "CORA_IRI_NODES"
WALLTIME_VARIABLE: Final = "CORA_IRI_WALLTIME_SECONDS"
FILESYSTEMS_VARIABLE: Final = "CORA_IRI_FILESYSTEMS"
PLACES_VARIABLE: Final = "CORA_IRI_PLACES"
CONFIGS_VARIABLE: Final = "CORA_IRI_CONFIGS"
PROCESS_ROUTINE_VARIABLE: Final = "CORA_IRI_PROCESS_ROUTINE"
SETTLE_VARIABLE: Final = "CORA_IRI_SETTLE_SECONDS"

DEFAULT_PROCESS_ROUTINE: Final = "process"
DEFAULT_QUEUE: Final = "demand"
DEFAULT_FILESYSTEMS: Final = "home:eagle"

SERVICE: Final = "iri"
"""Which of the facility's stored tokens this asks for."""

DEFAULT_SETTLE_SECONDS: Final = 900.0
"""How long a walk waits before handing a job off.

A batch job waits in a queue before it runs at all, so nearly every one
is handed off, which is a result rather than a failure.
"""

REQUEST_TIMEOUT_SECONDS: Final = 30.0
SUBMIT_ATTEMPTS: Final = 3
SUBMIT_BACKOFF_SECONDS: Final = 5.0
"""How a submission is asked: each request bounded, and an unanswered one asked again.

The wait doubles between attempts. Every attempt carries one key, which
is what makes asking again safe.
"""

RETRIED: Final = frozenset({409, 500, 502, 503, 504})
"""The answers after which a submission is asked again under its key.

A conflict is the facility still working on the same key, and the four
others leave it unknown whether a job was started.
"""

KEYLESS: Final = (
    ", answering the job sent again without an idempotency key after the first was refused for one"
)
"""What a refusal of the keyless second request adds, so it is not read as the first's."""

KEY_NOT_KEPT: Final = 501
"""The answer to a submission carrying a key from a facility that keeps none.

Measured at this facility, whose deployment of the API was configured
without the store the keys need and refuses any request carrying one. A
refused request started nothing, so it is sent again once without its key.
"""

REFUSED_ACCESS: Final = frozenset({401, 403})
UNKNOWN_RESOURCE: Final = 404

REFERENCE_SCHEME: Final = "iri"
REFERENCE_SEPARATOR: Final = "|"
"""How a submitted job is named in the record.

Three fields: this word, the resource the job was submitted to and the id
the facility gave it. A job id alone names nothing without its resource,
and a Globus task id is a bare identifier, so the word is also how a
watcher tells this reference from one of those. The separator appears in
neither a resource id nor a PBS job id.
"""

REFERENCE_FIELDS: Final = 3

JOB_COMPLETED: Final = "completed"
JOB_FAILED: Final = "failed"
JOB_CANCELED: Final = "canceled"
"""The facility's words for a job that has stopped, in its own spelling.

Every other word is a job still going, including `held`, which a job
leaves when its hold is released. A word nobody has seen is read the same
way, because refusing it would turn a new state into a failed run.
"""

RESOURCE_DOWN: Final = "down"
"""The facility's word for a resource that cannot take work."""

SCRIPT: Final = "script"
"""The setting naming the program a job runs, an absolute path on the compute host."""

NODES: Final = "nodes"
WALLTIME: Final = "walltime"
DONE_MARKER: Final = "done-marker"
DONE_TEXT: Final = "done-text"
"""Settings the job reads rather than the program: its size, and how it knows it finished."""

SCRIPT_DIGEST: Final = "script-sha256"
MANIFEST: Final = "manifest"
MANIFEST_DIGEST: Final = "manifest-sha256"
"""Settings pinning what a job runs: the program's digest, and a list of what it calls."""

RESERVED: Final = frozenset(
    {SCRIPT, NODES, WALLTIME, DONE_MARKER, DONE_TEXT, SCRIPT_DIGEST, MANIFEST, MANIFEST_DIGEST}
)
"""The settings never handed to the program as arguments."""

DIGEST: Final = re.compile(r"[a-f0-9]{64}")
"""A sha256 digest as `sha256sum` writes one."""

VARIABLE_NAME: Final = re.compile(r"[A-Z][A-Z0-9_]*")
"""A setting spelled like this is set in the job's environment rather than passed as an argument."""

CHANGED_EXIT: Final = 77
"""What a job exits with when a file its setup pins differs from its digest or is missing.

The conventional code for a permission refused, chosen so a program is
unlikely to use it for anything else.
"""

CHANGED: Final = "changed"
"""How the reason for a job whose pinned files changed begins."""

DEFAULT_DONE_TEXT: Final = "done"

UNFINISHED_EXIT: Final = 75
"""What a job exits with when its program exited 0 and its done marker does not say done.

The conventional code for a failure that is temporary, chosen so a
program is unlikely to use it for anything else.
"""

WALLTIME_EXIT: Final = -29
"""PBS's exit code for a job its walltime ran out on, measured at this facility."""

SCHEDULER_START_FAILURES: Final = frozenset({-1, -2})
"""PBS's exit codes for a job it could not start, before and after staging its files."""

UNFINISHED: Final = "unfinished"
"""How the reason for a job left unfinished begins."""

INPUT_VARIABLE: Final = "CORA_INPUT_PATH"
OUTPUT_VARIABLE: Final = "CORA_OUTPUT_PATH"
"""Where a job finds the step's input and output, each a full path on the compute host.

Set in the job for the program alone. They are not settings a unit
writes, which is why they do not share that prefix.
"""

STDOUT_NAME: Final = "job.out"
STDERR_NAME: Final = "job.err"
"""Where the program's own output and errors go, inside the output folder."""

SCHEDULER_STDOUT_NAME: Final = "pbs.out"
SCHEDULER_STDERR_NAME: Final = "pbs.err"
"""Where the scheduler puts the job's own output and errors, inside the output folder.

This facility refuses a job naming no stdout path, though its published
schema marks none required. They are kept apart from the program's two
files, because what lands here is the job's: the shell that runs the
program, the done marker's check and anything the scheduler adds. The
scheduler copies them out once the job ends, by when the job has made
the folder.
"""

UNNAMED_JOB: Final = "cora-process"
"""The job's name when the step carries no citation."""


def _required(name: str) -> str:
    value = os.environ.get(name, "").strip()
    if not value:
        raise RuntimeError(
            f"{name} is not set, so this compute engine does not know where or "
            "how to run a batch job. The unit file sets it."
        )
    return value


def _positive(name: str) -> int:
    text = _required(name)
    try:
        value = int(text)
    except ValueError as unreadable:
        raise SettingsError(f"{name} is {text!r}, which is not a whole number") from unreadable
    if value < 1:
        raise SettingsError(f"{name} is {value}, and it has to be at least one")
    return value


def reference_of(resource: str, job: str) -> str:
    """The name a job goes into the record under."""
    return REFERENCE_SEPARATOR.join((REFERENCE_SCHEME, resource, job))


def _taken_apart(reference: str) -> tuple[str, str]:
    """The resource and the job a reference names, refused if it names neither."""
    parts = reference.split(REFERENCE_SEPARATOR)
    if len(parts) != REFERENCE_FIELDS or parts[0] != REFERENCE_SCHEME or not all(parts[1:]):
        raise ComputeError(f"{reference!r} does not name a job this engine submitted")
    return parts[1], parts[2]


@dataclass(frozen=True, slots=True)
class IriJobs:
    """Submitting a batch job, asking after it and cancelling it, over the facility's IRI API.

    The two methods `Computing` declares, the one `Cancelling` does, and
    the rendering that turns a step's paths and a setup's settings into one
    job. `client` is anything with the `get`, `post` and `delete` of an
    HTTP client and `token` hands out a bearer token for each request, so
    the token store refreshes it and nothing here holds one for longer than
    a request.
    """

    client: Any
    token: Callable[[], str]
    api: str
    resource: str
    account: str
    queue: str
    nodes: int
    walltime: int
    filesystems: str
    pbs_place: str = ""
    pause: Callable[[float], None] = time.sleep

    def submit(
        self,
        *,
        source_path: str,
        settings: Mapping[str, object],
        label: str | None,
        output_path: str,
    ) -> str:
        spec = self.spec(source_path, settings, label, output_path)
        self._up()
        response = self._asked(spec, str(uuid.uuid4()))
        if int(response.status_code) != KEY_NOT_KEPT:
            return self._taken(response, "")
        response = self._asked(spec, None)
        return self._taken(response, KEYLESS)

    def _asked(self, spec: dict[str, Any], key: str | None) -> Any:
        """The facility's answer to a submission, asked again only under a key.

        Without a key a second request could start a second job, so an
        unanswered one is not repeated and the job's name is given instead,
        for whoever looks at the facility's queue to find it by.
        """
        attempts = SUBMIT_ATTEMPTS if key else 1
        unanswered = "nothing was asked"
        for attempt in range(attempts):
            if attempt:
                self.pause(SUBMIT_BACKOFF_SECONDS * 2 ** (attempt - 1))
            headers = self._authorized()
            if key:
                headers = {**headers, "Idempotency-Key": key}
            try:
                response = self.client.post(
                    f"{self.api}/compute/job/{self.resource}", json=spec, headers=headers
                )
            except httpx.HTTPError as lost:
                unanswered = type(lost).__name__
                continue
            if int(response.status_code) in RETRIED:
                unanswered = f"HTTP {response.status_code}"
                continue
            return response
        if key:
            raise ComputeError(
                f"the facility did not answer a job submission after {attempts} attempts "
                f"({unanswered}), so a job may have been taken without this knowing its id; "
                f"every attempt carried the idempotency key {key}"
            )
        raise ComputeError(
            f"the facility did not answer a job submission ({unanswered}), and it keeps no "
            "idempotency keys, so it was not asked again: a job may have been taken without "
            f"this knowing its id, named {spec['name']!r} in the facility's queue"
        )

    def _taken(self, response: Any, sent: str) -> str:
        """The job a submission's answer names, or the refusal it amounts to.

        `sent` is said after the answer, so a refusal names the request it
        answered when it was not the first.
        """
        status = int(response.status_code)
        if status in REFUSED_ACCESS:
            raise AccessRefusedError(
                f"the facility refused this account a job on {self.resource}: "
                f"HTTP {status} {_problem(response)}{sent}"
            )
        if status == UNKNOWN_RESOURCE:
            raise PlaceUnavailableError(
                f"the facility does not know the resource {self.resource}, so nothing was "
                f"submitted: {_problem(response)}{sent}"
            )
        if status >= 400:
            raise ComputeError(
                f"the facility refused the job: HTTP {status} {_problem(response)}{sent}"
            )
        return reference_of(self.resource, _job_id(response))

    def cancel(self, reference: str) -> None:
        """Ask the facility to cancel the job, which it answers before the job has stopped.

        Asked once and not repeated here: the intake asks again next turn
        if this raises, and a request that did land is harmless to repeat.
        """
        resource, job = _taken_apart(reference)
        headers = self._authorized()
        try:
            response = self.client.delete(
                f"{self.api}/compute/cancel/{resource}/{job}", headers=headers
            )
        except httpx.HTTPError as lost:
            raise NoAnswerError(
                f"the facility could not be asked to cancel {reference}: {type(lost).__name__}"
            ) from lost
        status = int(response.status_code)
        if status in REFUSED_ACCESS:
            raise AccessRefusedError(
                f"the facility refused this account the cancelling of {reference}: "
                f"HTTP {status} {_problem(response)}"
            )
        if status >= 400:
            raise ComputeError(
                f"the facility refused to cancel {reference}: HTTP {status} {_problem(response)}"
            )

    def state(self, reference: str) -> Said:
        """What the facility says about the job, with a non-zero exit read as a failure."""
        resource, job = _taken_apart(reference)
        try:
            headers = self._authorized()
        except AccessRefusedError as refused:
            raise NoAnswerError(str(refused)) from refused
        try:
            response = self.client.get(
                f"{self.api}/compute/status/{resource}/{job}",
                params={"historical": "true"},
                headers=headers,
            )
        except httpx.HTTPError as lost:
            raise NoAnswerError(
                f"the facility could not be asked about {reference}: {type(lost).__name__}"
            ) from lost
        if int(response.status_code) != 200:
            raise NoAnswerError(
                f"the facility answered HTTP {response.status_code} about {reference}: "
                f"{_problem(response)}"
            )
        return said_of(_document(response))

    def spec(
        self,
        source_path: str,
        settings: Mapping[str, object],
        label: str | None,
        output_path: str,
    ) -> dict[str, Any]:
        """The PSI/J job specification one step is submitted as.

        Refused before anything is asked when the setup names no program
        by an absolute path, since a job that cannot find its program
        spends its queue wait and its walltime on saying so.
        """
        script = settings.get(SCRIPT)
        if not isinstance(script, str) or not script.startswith("/"):
            raise ProcessRefusedError(
                f"a batch job's setup names its program in {SCRIPT!r} as an absolute path on the "
                f"compute host, and this one gives {script!r}"
            )
        nodes = self._within_ceiling(settings, NODES, self.nodes)
        walltime = self._within_ceiling(settings, WALLTIME, self.walltime)
        argv = [script]
        environment = {INPUT_VARIABLE: source_path, OUTPUT_VARIABLE: output_path}
        for flag, value in settings.items():
            if flag in RESERVED:
                continue
            if VARIABLE_NAME.fullmatch(str(flag)):
                if flag in (INPUT_VARIABLE, OUTPUT_VARIABLE):
                    raise ProcessRefusedError(
                        f"a batch job's setup may not set {flag!r}, which carries a path of "
                        f"the step's own"
                    )
                environment[str(flag)] = _as_token(value)
            else:
                argv += ["--" + str(flag).lstrip("-"), _as_token(value)]
        out = output_path.rstrip("/")
        checks = _pins(script, settings)
        command = " ".join(
            (
                "mkdir -p",
                shlex.quote(out),
                "&& cd",
                shlex.quote(out),
                "|| exit;" if checks else "&&",
                *checks,
                *(shlex.quote(token) for token in argv),
                f">{STDOUT_NAME} 2>{STDERR_NAME}",
            )
        )
        marker = settings.get(DONE_MARKER)
        if marker:
            text = str(settings.get(DONE_TEXT) or DEFAULT_DONE_TEXT)
            command = (
                f'{command}; code=$?; if [ "$code" -ne 0 ]; then exit "$code"; fi; '
                f"tail -n 1 {shlex.quote(str(marker))} 2>/dev/null | grep -qF "
                f"{shlex.quote(text)} || exit {UNFINISHED_EXIT}"
            )
        custom = {"filesystems": self.filesystems}
        if self.pbs_place:
            custom["place"] = self.pbs_place
        return {
            "name": label.replace(" ", "-") if label else UNNAMED_JOB,
            "executable": "/bin/bash",
            "arguments": ["-lc", command],
            "environment": environment,
            "stdout_path": f"{out}/{SCHEDULER_STDOUT_NAME}",
            "stderr_path": f"{out}/{SCHEDULER_STDERR_NAME}",
            "resources": {"node_count": nodes},
            "attributes": {
                "duration": walltime,
                "queue_name": self.queue,
                "account": self.account,
                "custom_attributes": custom,
            },
        }

    @staticmethod
    def _within_ceiling(settings: Mapping[str, object], name: str, ceiling: int) -> int:
        """What a setup asks for, or the ceiling when it asks for nothing; refused above it."""
        given = settings.get(name)
        if given is None:
            return ceiling
        if isinstance(given, bool) or not isinstance(given, int) or given < 1:
            raise ProcessRefusedError(
                f"a setup's {name!r} is a whole number above zero, not {given!r}"
            )
        if given > ceiling:
            raise ProcessRefusedError(
                f"the setup asks for {name} {given}, above the {ceiling} this deployment allows"
            )
        return given

    def _up(self) -> None:
        """Refuse this place if the facility says its resource is down or cannot say anything.

        Asked before every submission, so a resource that went down
        between two steps is caught at the second.
        """
        try:
            response = self.client.get(f"{self.api}/status/resources/{self.resource}")
        except httpx.HTTPError as lost:
            raise PlaceUnavailableError(
                "the facility could not say whether this place is up, so nothing was "
                f"submitted to it: {type(lost).__name__}"
            ) from lost
        if int(response.status_code) != 200:
            raise PlaceUnavailableError(
                f"the facility answered HTTP {response.status_code} about this place, so "
                "nothing was submitted to it"
            )
        status = str(_document(response).get("current_status") or "").strip().lower()
        if status == RESOURCE_DOWN:
            raise PlaceUnavailableError(
                f"the facility reports this place {RESOURCE_DOWN}, so nothing was submitted to it"
            )

    def _authorized(self) -> dict[str, str]:
        """The bearer header for one request, refused as access when no token can be had."""
        try:
            token = self.token()
        except Exception as missing:
            raise AccessRefusedError(
                f"the token store could not hand out an {SERVICE} token, and a person has to "
                f"log in again: {missing}"
            ) from missing
        return {"Authorization": f"Bearer {token}"}


def _pins(script: str, settings: Mapping[str, object]) -> list[str]:
    """The checks a job makes of what its setup pins, each ending the command it is.

    Refused before anything is asked when a pin is malformed, or names a
    list without the digest that holds it, or a digest without its list,
    since a half pin pins nothing and a malformed one fails every run.
    """
    checks: list[str] = []
    digest = settings.get(SCRIPT_DIGEST)
    if digest is not None:
        checks.append(_matches(str(digest), shlex.quote(script)))
    manifest = settings.get(MANIFEST)
    listed = settings.get(MANIFEST_DIGEST)
    if (manifest is None) != (listed is None):
        raise ProcessRefusedError(
            f"a batch job's setup pins a list of what its program calls with both {MANIFEST!r} "
            f"and {MANIFEST_DIGEST!r}, and this one gives only one of them"
        )
    if manifest is not None:
        if not isinstance(manifest, str) or not manifest.startswith("/"):
            raise ProcessRefusedError(
                f"a batch job's setup names its list in {MANIFEST!r} as an absolute path on the "
                f"compute host, and this one gives {manifest!r}"
            )
        where = shlex.quote(manifest)
        beside = shlex.quote(manifest.rsplit("/", 1)[0] or "/")
        checks.append(_matches(str(listed), where))
        checks.append(
            f"( cd {beside} && while read -r want name; do name=${{name#\\*}}; "
            f'[ "$(sha256sum < "$name" 2>/dev/null | cut -c1-64)" = "$want" ] || exit 1; '
            f"done < {where} ) || exit {CHANGED_EXIT};"
        )
    return checks


def _matches(digest: str, path: str) -> str:
    """One pinned file's check, exiting `CHANGED_EXIT` when it differs or is missing."""
    if not DIGEST.fullmatch(digest):
        raise ProcessRefusedError(
            f"a batch job's setup pins a file by its sha256 digest, 64 lowercase hex digits, "
            f"and this one gives {digest!r}"
        )
    return (
        f'[ "$(sha256sum < {path} 2>/dev/null | cut -c1-64)" = {digest} ] || exit {CHANGED_EXIT};'
    )


def said_of(job: Mapping[str, Any]) -> Said:
    """What a job document says, in the words a walk reads.

    A job the facility calls completed with a non-zero exit code is a
    failure, for the reason the engine seam gives: the scheduler ran the
    program, and the program did not succeed.
    """
    status: Any = job.get("status") or {}
    state = str(status.get("state") or "").strip().lower()
    code = _exit_code(status.get("exit_code"))
    if state == JOB_COMPLETED and code in (0, None):
        return Said(SUCCEEDED)
    if state in (JOB_COMPLETED, JOB_FAILED, JOB_CANCELED):
        why = _why(state, code, str(status.get("message") or ""))
        if code in (UNFINISHED_EXIT, WALLTIME_EXIT):
            return Said(FAILED, f"{UNFINISHED}, the same job submitted again carries on: {why}")
        if code == CHANGED_EXIT:
            return Said(
                FAILED,
                f"{CHANGED}, a file the setup pins differs from its digest, so the program "
                f"did not run and a person has to approve the change: {why}",
            )
        kind = PLACE_UNAVAILABLE if code in SCHEDULER_START_FAILURES else ""
        return Said(FAILED, why, kind)
    return Said(state or "new")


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


def _as_token(value: object) -> str:
    """One argument's value, spelled the way a command line wants it."""
    if isinstance(value, bool):
        return "True" if value else "False"
    return str(value)


def _document(response: Any) -> Mapping[str, Any]:
    try:
        document: Any = response.json()
    except ValueError as unreadable:
        raise NoAnswerError(
            f"the facility answered with something that is not JSON: {unreadable}"
        ) from unreadable
    if not isinstance(document, dict):
        raise NoAnswerError(f"the facility answered with {type(document).__name__}, not a document")
    return cast("Mapping[str, Any]", document)


def _job_id(response: Any) -> str:
    try:
        job = str(_document(response).get("id") or "").strip()
    except NoAnswerError as unreadable:
        raise ComputeError(
            f"a job was submitted and its id could not be read: {unreadable}"
        ) from unreadable
    if not job or REFERENCE_SEPARATOR in job:
        raise ComputeError(f"a job was submitted and the facility named it {job!r}")
    return job


def _problem(response: Any) -> str:
    """What a refusal said about itself, in the facility's problem document when it sent one."""
    try:
        document: Any = response.json()
    except ValueError:
        return str(getattr(response, "text", "") or "")[:200]
    if isinstance(document, dict):
        said = cast("Mapping[str, Any]", document)
        return str(said.get("detail") or said.get("title") or "")
    return ""


def _configurations() -> Mapping[str, Mapping[str, object]]:
    """The configurations this deployment holds for a step that arrives without a setup.

    Optional, as for the tomocupy profile. One that names no program by an
    absolute path is refused here, at startup, rather than at its first run.
    """
    where = os.environ.get(CONFIGS_VARIABLE, "").strip()
    if not where:
        return {}
    configs = configurations_from(
        tomllib.loads(Path(where).read_text(encoding="utf-8")), frozenset()
    )
    for name, settings in configs.items():
        script = settings.get(SCRIPT)
        if not isinstance(script, str) or not script.startswith("/"):
            raise SettingsError(
                f"the configuration {name!r} names no program in {SCRIPT!r} as an absolute path"
            )
    return configs


def _settle_seconds() -> float:
    settle = os.environ.get(SETTLE_VARIABLE, "").strip()
    return float(settle) if settle else DEFAULT_SETTLE_SECONDS


def _token() -> str:
    return get_access_token(ServiceName(SERVICE))


def _computes() -> IriJobs:
    return IriJobs(
        client=httpx.Client(timeout=REQUEST_TIMEOUT_SECONDS),
        token=_token,
        api=_required(API_VARIABLE).rstrip("/"),
        resource=_required(RESOURCE_VARIABLE),
        account=_required(ACCOUNT_VARIABLE),
        queue=os.environ.get(QUEUE_VARIABLE, "").strip() or DEFAULT_QUEUE,
        nodes=_positive(NODES_VARIABLE),
        walltime=_positive(WALLTIME_VARIABLE),
        filesystems=os.environ.get(FILESYSTEMS_VARIABLE, "").strip() or DEFAULT_FILESYSTEMS,
        pbs_place=os.environ.get(PBS_PLACE_VARIABLE, "").strip(),
    )


def processor() -> GlobusProcess:
    """Build the process engine this deployment runs.

    The places and configurations are read first, so a deployment that
    wrote either wrong is told which before the sizing is read.
    """
    places = places_from(_required(PLACES_VARIABLE))
    configs = _configurations()
    routine = os.environ.get(PROCESS_ROUTINE_VARIABLE, "").strip() or DEFAULT_PROCESS_ROUTINE
    return GlobusProcess(
        computes=_computes(),
        routines=frozenset({routine}),
        places=places,
        configs=configs,
        settle_timeout=_settle_seconds(),
    )
