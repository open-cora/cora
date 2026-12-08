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
- a job is asked after with a GET to `compute/status/<resource>/<job>`,
  `historical=true` so a finished job is still found, and answered with
  the job, whose `status` holds a `state`, a `message` and an `exit_code`;
- a resource's own state is a GET to `status/resources/<resource>`,
  answered with a `current_status` of `up`, `down`, `degraded` or
  `unknown`, and the facility's examples use one id for Polaris both
  there and in the compute paths;
- a submission may carry an `Idempotency-Key` header, and a retry with the
  same key and body returns the first answer rather than a second job;
- a job's state is one of `new`, `queued`, `held`, `active`, `completed`,
  `failed` and `canceled`, PSI/J's words;
- the token is a bearer token the facility's token store hands out under
  the name `iri`, valid for two days and refreshed for seven, after which
  a person has to log in again.

What was not confirmed, and is worth checking on the first real run:

- whether `exit_code` is filled in for a finished job. A job `completed`
  with no exit code is read as succeeded, and one with a non-zero code as
  failed;
- whether PBS's negative exit codes, which mean the scheduler could not
  start the job at all, reach `exit_code` as they are. They are read here
  as a place that could not run the work;
- what the facility does with a job name holding hyphens and digits. The
  name is the citation with its spaces made hyphens, because PBS refuses
  a name with a space in it;
- the facility's examples run their command as `/bin/bash -lc` with no
  launcher, so the command runs once in the job, on its first node, and
  starts whatever parallel work it does itself. The program here is
  expected to do exactly that, as a PBS script does.

## A setup names the program, and the deployment names the allocation

A setup holds `script`, the absolute path of the program on the compute
host, and every other setting it holds becomes one `--name value`
argument after it, in the order the setup gives them. The step's input
and output reach the program twice: as the variables `INPUT_VARIABLE` and
`OUTPUT_VARIABLE` name, each a full path on the compute host, and as the
working folder, which is the output folder. How the job that shaped this
takes its folders was not in this tree, so a program that reads neither
the variables nor its working folder needs a small wrapper that does.

The project, the queue, the node count, the walltime and the file systems
the job mounts come from the unit and never from a step, for the reason
`conductor.adapters.globus_process` gives: a procedure able to name its
own node count could spend an allocation while reading like any other
step. A setup that holds one of them holds a setting the program is
handed as an argument, not one the scheduler reads.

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

## What kind of failure a failed job was

A resource the facility reports `down` is refused before anything is
submitted, as a place that is unavailable, and so is one the facility
cannot say anything about or does not know. A token the store cannot
hand out, or one the facility refuses, is access refused, because the
cure is a person logging in. A job the scheduler could not start is a
place that could not run the work. A job that ran and exited non-zero,
and one somebody canceled, fail with no kind: nothing about the next
attempt is clearer for knowing it.

## What is not tested here

The service itself. The job this renders, the answers it reads and the
order it asks in are tested with the HTTP library stood in for, and the
first real submission is what checks the rest.
"""

from __future__ import annotations

import os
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

INPUT_VARIABLE: Final = "CORA_INPUT_PATH"
OUTPUT_VARIABLE: Final = "CORA_OUTPUT_PATH"
"""Where a job finds the step's input and output, each a full path on the compute host.

Set in the job for the program alone. They are not settings a unit
writes, which is why they do not share that prefix.
"""

STDOUT_NAME: Final = "job.out"
STDERR_NAME: Final = "job.err"
"""Where the program's own output and errors go, inside the output folder."""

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
    """Submitting a batch job and asking after it, over the facility's IRI API.

    The two methods `Computing` declares, and the rendering that turns a
    step's paths and a setup's settings into one job. `client` is anything
    with the `get` and `post` of an HTTP client and `token` hands out a
    bearer token for each request, so the token store refreshes it and
    nothing here holds one for longer than a request.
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
        key = str(uuid.uuid4())
        unanswered = "nothing was asked"
        for attempt in range(SUBMIT_ATTEMPTS):
            if attempt:
                self.pause(SUBMIT_BACKOFF_SECONDS * 2 ** (attempt - 1))
            headers = {**self._authorized(), "Idempotency-Key": key}
            try:
                response = self.client.post(
                    f"{self.api}/compute/job/{self.resource}", json=spec, headers=headers
                )
            except httpx.HTTPError as lost:
                unanswered = type(lost).__name__
                continue
            status = int(response.status_code)
            if status in RETRIED:
                unanswered = f"HTTP {status}"
                continue
            if status in REFUSED_ACCESS:
                raise AccessRefusedError(
                    f"the facility refused this account a job on {self.resource}: "
                    f"HTTP {status} {_problem(response)}"
                )
            if status == UNKNOWN_RESOURCE:
                raise PlaceUnavailableError(
                    f"the facility does not know the resource {self.resource}, so nothing was "
                    f"submitted: {_problem(response)}"
                )
            if status >= 400:
                raise ComputeError(
                    f"the facility refused the job: HTTP {status} {_problem(response)}"
                )
            return reference_of(self.resource, _job_id(response))
        raise ComputeError(
            f"the facility did not answer a job submission after {SUBMIT_ATTEMPTS} attempts "
            f"({unanswered}), so a job may have been taken without this knowing its id; "
            f"every attempt carried the idempotency key {key}"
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
        argv = [script]
        for flag, value in settings.items():
            if flag != SCRIPT:
                argv += ["--" + str(flag).lstrip("-"), _as_token(value)]
        out = output_path.rstrip("/")
        command = " ".join(
            (
                "mkdir -p",
                shlex.quote(out),
                "&& cd",
                shlex.quote(out),
                "&& exec",
                *(shlex.quote(token) for token in argv),
                f">{STDOUT_NAME} 2>{STDERR_NAME}",
            )
        )
        return {
            "name": label.replace(" ", "-") if label else UNNAMED_JOB,
            "executable": "/bin/bash",
            "arguments": ["-lc", command],
            "environment": {INPUT_VARIABLE: source_path, OUTPUT_VARIABLE: output_path},
            "resources": {"node_count": self.nodes},
            "attributes": {
                "duration": self.walltime,
                "queue_name": self.queue,
                "account": self.account,
                "custom_attributes": {"filesystems": self.filesystems},
            },
        }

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
        kind = PLACE_UNAVAILABLE if code is not None and code < 0 else ""
        return Said(FAILED, _why(state, code, str(status.get("message") or "")), kind)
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
