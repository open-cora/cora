"""The compute engine that reconstructs with Globus Compute, for the facility that runs it.

`conductor.adapters.globus_process` declares what it needs of a compute
service and imports nothing, so something has to be the thing that
actually speaks to one. This is that, and it lives here rather than in
the package for the reason every profile does: it depends on a service
one facility happens to use, and most beamlines will never submit a job
through it.

`run.profile` names `reconstructions:processor`, and the entrypoint
imports it before it reads anything else, so a deployment that cannot
import this stops at startup rather than at the first reconstruction.

## One builder, one service

`processor` builds `GlobusProcess`, handed a place, a path inside it and
an output folder in the same place, with its settings taken from a named
configuration, and `GlobusComputes` is what it submits through.

The command is tomocupy's, so a configuration here is a set of tomocupy
settings. Processing with another program is another profile, written
against the same `Computing` seam.

## What the command looks like, and why it is rendered here

One line, which the facility's own wrapper settled on:

    source <setup_env> && apptainer exec --nv --fakeroot --bind <b> \
        <image> tomocupy recon --flag value ...

The shape is code and the flags are data. That split is the whole of why
this file reimplements the rendering rather than importing the facility's
wrapper: its project declares `package = false` and says its scripts are
run rather than imported, so importing one by path would build on
something its author has said is not an interface, and his next refactor
would be this beamline's outage. What is actually worth sharing is the
flags, and those arrive as configuration rather than as code.

## Why a container path and a host path are both needed

The reconstruction runs inside a container with one directory bound into
it, so every path tomocupy is given is a container path while the
directories that have to exist beforehand are host paths. `_inside` and
`_outside` are the two directions of that bind. Getting them the wrong
way round produces a job that starts, cannot find its input, and exits
non-zero, which is exactly the failure the engine seam reports as a
refusal rather than as a success.

## Why the task id is resolved through the client and not through a future

A reconstruction outlives the walk that started it, so the usual outcome
is a handoff: the step ends with a task id and something else asks after
it later, possibly in another process after a restart. A future would be
gone by then. `Client.get_task` takes the id alone, which is what makes
the id worth recording.

## Why a process run wants a folder of its own

tomocupy empties its output folder before writing when `clear-folder` is
set, and the facility's settings set it. A process step names its
folder, so a step naming a parent folder would empty everything under
it. The remote function refuses an output folder that already holds
anything, before creating it, which makes the setting harmless and a
retry a new folder.

## Why an input folder is read on the compute node

A plan names every path before its first step runs, and a scan server
names a scan's file only while it runs, so a plan knows the folder a scan
lands in and not the file. A process step may therefore name a folder as
its input, ending in a slash, and the folder has to hold exactly one data
file: a regular file directly inside it whose name ends in
`DATA_FILE_SUFFIX`. Subfolders, dot files and every other name are passed
over, so a sidecar a scan server saves beside its file is not counted.

Only the compute node can read the folder, and the command is rendered
here. So a folder input's command names `INPUT_FILE_VARIABLE` where a
file input's command names its path, and the remote function sets it
once the folder has shown that it holds one data file. A folder holding
none or several is refused before tomocupy starts, naming what it found,
rather than left for tomocupy to fail on. A file input renders exactly the
command it always did.

## Why the place is asked whether it is up before anything is sent

A run submitted to an endpoint that is not running is held by the service
and gets no result while the endpoint is down, so it would wait out the
whole bound and be handed off as if it were reconstructing. So `submit`
asks the service first, and an endpoint it calls `OFFLINE`, or one it
cannot say anything about, is refused as a place that is unavailable.
Nothing has been submitted at that point, so trying another place loses
nothing and cannot run the same reconstruction twice.

## What kind of failure a refused run was

The compute node refuses some runs before the command starts, and says
what sort of refusal it was in words `conductor.seams.FAILURE_KINDS`
knows. A container image or setup script missing on the node is a place
that cannot run the work. An input folder that cannot be read, or holds
no data file or several, is input that is not usable. An output folder
that already holds files is neither, and neither is a command that ran
and failed, so both fail with no kind.

## What this does not do

It does not retry, and it does not cancel. A reconstruction the service
refuses is reported as refused and one still running when the bound
expires is handed off, and both are decisions the engine seam already
makes. It also does not batch: one step is one dataset is one task, so
one step has one reference.

A question the service could not answer is raised as `NoAnswerError` and
not as the SDK's own error, and asking again is the adapter's policy.
"""

from __future__ import annotations

import os
import shlex
import time
import tomllib
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING, Any, Final

from alcf_tokens.auth import ServiceName, get_service_authorizer
from globus_compute_sdk import Client, Executor
from globus_compute_sdk.serialize import AllCodeStrategies, ComputeSerializer
from globus_sdk import GlobusError

from conductor.adapters.globus_process import (
    FAILED,
    SUCCEEDED,
    GlobusProcess,
    Said,
    SettingsError,
    configurations_from,
    places_from,
)
from conductor.seams import (
    INPUT_UNUSABLE,
    PLACE_UNAVAILABLE,
    NoAnswerError,
    PlaceUnavailableError,
)

if TYPE_CHECKING:
    from collections.abc import Mapping

ENDPOINT_VARIABLE: Final = "CORA_COMPUTE_ENDPOINT"
PROJECT_VARIABLE: Final = "CORA_COMPUTE_PROJECT"
QUEUE_VARIABLE: Final = "CORA_COMPUTE_QUEUE"
IMAGE_VARIABLE: Final = "CORA_COMPUTE_IMAGE"
SETUP_ENV_VARIABLE: Final = "CORA_COMPUTE_SETUP_ENV"
BIND_SOURCE_VARIABLE: Final = "CORA_COMPUTE_BIND_SOURCE"
BIND_TARGET_VARIABLE: Final = "CORA_COMPUTE_BIND_TARGET"
NODES_VARIABLE: Final = "CORA_COMPUTE_NODES"
WORKERS_VARIABLE: Final = "CORA_COMPUTE_WORKERS_PER_NODE"
ACCELERATORS_VARIABLE: Final = "CORA_COMPUTE_ACCELERATORS"
WALLTIME_VARIABLE: Final = "CORA_COMPUTE_WALLTIME"
SETTLE_VARIABLE: Final = "CORA_COMPUTE_SETTLE_SECONDS"
PLACES_VARIABLE: Final = "CORA_COMPUTE_PLACES"
CONFIGS_VARIABLE: Final = "CORA_COMPUTE_CONFIGS"
PROCESS_ROUTINE_VARIABLE: Final = "CORA_COMPUTE_PROCESS_ROUTINE"

DEFAULT_PROCESS_ROUTINE: Final = "process"
DEFAULT_QUEUE: Final = "demand"
DEFAULT_SUBCOMMAND: Final = "recon"

SERVICE: Final = "globus-compute"
"""Which of the facility's stored tokens this asks for.

Named rather than left to the client. A `Client` built with no
authorizer runs its own login, which on a terminal prompts and in a
service blocks forever: the process never finishes starting, systemd
restarts it, and it blocks again. Measured by hanging a probe on it.
"""

DEFAULT_SETTLE_SECONDS: Final = 900.0
"""How long a walk waits before handing a reconstruction off.

Fifteen minutes, longer than the mover's bound because a reconstruction
is slower. A run that outlasts it is handed off, and nothing is lost by
guessing low: a handoff is a result rather than a failure.
"""

TASK_ID_TIMEOUT_SECONDS: Final = 120.0
"""How long to wait for the service to name the work.

`Executor.submit` returns before the id exists; a background thread
fills it in once the service acknowledges the batch. A submission that
never gets one is a submission nothing can ask after later, which is
worse than a refusal, so it is bounded and raises.
"""

CAPTURE_BYTES: Final = 20000
"""How much of the command's output to bring back, from each stream."""

TERMINAL: Final = {"success", "failed"}
"""The service's own words for work that has stopped."""

OFFLINE: Final = "offline"
"""The service's word for an endpoint that is not running.

Its schema leaves an endpoint's status a free string and gives one
example, "online", so this is the word it is expected to use for the
other case rather than one read off a down endpoint here. Any word but
this one is taken as a place worth trying, because refusing every word
nobody has seen would turn a new status into an outage.
"""

NODE_KINDS: Final = frozenset({PLACE_UNAVAILABLE, INPUT_UNUSABLE})
"""The kinds of refusal the compute node can name, which leave out access refused.

The node cannot tell an identity that may not act from anything else,
because by the time it runs the service has already let the work in.
"""

DERIVED: Final = frozenset({"file-name", "out-path-name", "logs-home"})
"""The settings a run works out from its input and output, so no file or setup may hold them.

A configuration naming one would point every run at the same file or
folder whatever the step asked for.
"""

SAVE_FORMAT: Final = "save-format"
VOLUME_FILE_FORMATS: Final = frozenset({"h5", "h5links", "h5sino"})
VOLUME_STEM: Final = "recon"
"""How a reconstruction written as one file is named inside its output folder.

tomocupy takes its output setting as a folder for slices and as a file
stem for the formats here, writing the stem with `.h5` added. Handed the
output folder for one of these it would write a file named only `.h5`
inside it, which every reader of a folder passes over as a dot file. So
for these the stem is a name inside the folder, the one tomocupy already
gives its slices, and the folder still holds the logs beside it.
"""

DATA_FILE_SUFFIX: Final = ".h5"
"""What the name of the one data file in an input folder ends in.

The file a scan at these beamlines writes, and the only kind tomocupy is
handed here. A folder is read for it on the compute node, one level deep.
"""

INPUT_FILE_VARIABLE: Final = "CORA_INPUT_FILE"
"""Where the remote function puts the data file it found in an input folder.

Set on the compute node for the command alone. It is not a setting a unit
writes, which is why it does not share their prefix.
"""

_FOUND: Final = object()
"""The input file of a folder input, in the settings, until the node names it.

`_command` renders it as `INPUT_FILE_VARIABLE` in double quotes, which
the shell expands to one word whatever the file is called.
"""


def _required(name: str) -> str:
    value = os.environ.get(name, "").strip()
    if not value:
        raise RuntimeError(
            f"{name} is not set, so this compute engine does not know where or "
            "how to run a reconstruction. The unit file sets it."
        )
    return value


def _optional_int(name: str) -> int | None:
    value = os.environ.get(name, "").strip()
    return int(value) if value else None


def _reconstruct(job: dict[str, Any], timeout: int | None = None) -> dict[str, Any]:
    """Run one rendered command on the compute node.

    Everything is imported inside, because this function is serialized
    and executed somewhere that has none of this module's context.

    The container and the setup script are checked first. Sourcing a
    missing script aborts the shell chain with a bare "No such file",
    and apptainer's own complaint about a missing image is much noisier
    than saying which path was wrong.

    An input folder is read next, here because nowhere else can read it.
    The command runs only once the folder holds one data file, and finds
    it in the variable the job names. A refusal before the command runs
    answers with no exit code, which is how this says nothing was run.

    A refusal also says what kind it was when it is one, in the words
    `conductor.seams` spells the kinds in. They are written out rather
    than imported because the package is not installed where this runs.
    """
    import os
    import socket
    import subprocess
    import time

    started = time.time()
    command = job["command"]

    def not_run(error: str, kind: str = "") -> dict[str, Any]:
        return {
            "returncode": None,
            "error": error,
            "kind": kind,
            "hostname": socket.getfqdn(),
            "stdout": "",
            "stderr": "",
            "elapsed_seconds": round(time.time() - started, 1),
        }

    for key, what in (("image", "container image"), ("setup_env", "env setup script")):
        where = job.get(key)
        if where and os.path.isabs(where) and not os.path.exists(where):
            return not_run(f"{what} not found on the compute node: {where}", "place-unavailable")

    environment = None
    given = job.get("input")
    if given:
        folder = os.path.expandvars(given["folder"])
        suffix = given["suffix"]
        try:
            with os.scandir(folder) as entries:
                found = sorted(
                    entry.name
                    for entry in entries
                    if entry.name.endswith(suffix)
                    and not entry.name.startswith(".")
                    and entry.is_file()
                )
        except OSError as unreadable:
            return not_run(
                f"the input folder cannot be read on the compute node: {unreadable}",
                "input-unusable",
            )
        if not found:
            return not_run(
                f"the input folder holds no {suffix} file directly inside it, and a run "
                f"reads one: {folder}",
                "input-unusable",
            )
        if len(found) > 1:
            named = ", ".join(found[:5]) + (f" and {len(found) - 5} more" if found[5:] else "")
            return not_run(
                f"the input folder holds {len(found)} {suffix} files directly inside it, and "
                f"a run reads one: {folder} holds {named}",
                "input-unusable",
            )
        environment = {**os.environ, given["variable"]: given["inside"] + found[0]}

    fresh = os.path.expandvars(job.get("fresh") or "")
    if fresh and os.path.isdir(fresh) and os.listdir(fresh):
        return not_run(f"the output folder already holds files and a run needs its own: {fresh}")

    for directory in job.get("makedirs") or []:
        os.makedirs(os.path.expandvars(directory), exist_ok=True)

    try:
        completed = subprocess.run(
            command,
            shell=True,
            # 'source' and the module commands a setup script uses are bash
            # builtins, and /bin/sh is dash on some systems.
            executable="/bin/bash",
            env=environment,
            capture_output=True,
            timeout=timeout,
            check=False,
        )
    except subprocess.TimeoutExpired:
        return {
            "returncode": -1,
            "error": f"the command did not finish inside {timeout} seconds",
            "hostname": socket.getfqdn(),
            "stdout": "",
            "stderr": "",
            "elapsed_seconds": round(time.time() - started, 1),
        }

    keep = job.get("capture_bytes") or 20000
    return {
        "returncode": completed.returncode,
        "error": "",
        "hostname": socket.getfqdn(),
        "stdout": completed.stdout.decode("utf-8", "replace")[-keep:],
        "stderr": completed.stderr.decode("utf-8", "replace")[-keep:],
        "elapsed_seconds": round(time.time() - started, 1),
    }


@dataclass(frozen=True, slots=True)
class GlobusComputes:
    """Submitting a reconstruction and asking after it, over Globus Compute.

    The two methods `Computing` declares, and the rendering that turns a
    dataset and a pile of settings into the one command that performs it.
    """

    client: Client
    endpoint: str
    user_endpoint_config: Mapping[str, Any]
    image: str
    setup_env: str
    bind_source: str
    bind_target: str
    task_timeout: int | None = None

    def submit(
        self,
        *,
        source_path: str,
        settings: Mapping[str, object],
        label: str | None,
        output_path: str,
    ) -> str:
        self._up()
        executor = Executor(
            endpoint_id=self.endpoint,
            client=self.client,
            serializer=ComputeSerializer(strategy_code=AllCodeStrategies()),
            user_endpoint_config=dict(self.user_endpoint_config),
        )
        try:
            future = executor.submit(
                _reconstruct, self._job(source_path, settings, label, output_path)
            )
            deadline = time.monotonic() + TASK_ID_TIMEOUT_SECONDS
            while future.task_id is None:
                if time.monotonic() >= deadline:
                    raise RuntimeError(
                        "the compute service did not name this work inside "
                        f"{TASK_ID_TIMEOUT_SECONDS:.0f} seconds, so nothing could ask "
                        "after it later"
                    )
                time.sleep(1.0)
            return str(future.task_id)
        finally:
            # Not waiting on it. The reconstruction outlives this call by
            # hours and the point of the id is that it can be asked after
            # from anywhere, including another process.
            executor.shutdown(wait=False, cancel_futures=False)

    def state(self, reference: str) -> Said:
        """What the service says, with a failing command read as a failure.

        The service answers whether it managed to run the command. A
        command that ran and exited non-zero is a task it calls
        successful, so the returned mapping is what decides, not the
        status.
        """
        try:
            task: Any = self.client.get_task(reference)
            status = str(task.get("status") or "").lower()
            if status not in TERMINAL:
                return Said(status or "pending")
            if status == "failed":
                return Said(FAILED, str(task.get("exception") or "the service reported no reason"))
            result: Any = self.client.get_result(reference)
        except GlobusError as unanswered:
            raise NoAnswerError(
                f"the compute service could not be asked about {reference}: "
                f"{type(unanswered).__name__}"
            ) from unanswered

        if not isinstance(result, dict):
            return Said(
                FAILED,
                f"the reconstruction returned {type(result).__name__} and not a result",
            )

        returncode = result.get("returncode")
        if returncode == 0:
            return Said(SUCCEEDED)
        return Said(FAILED, _why(result), _kind(result))

    def _up(self) -> None:
        """Refuse this place if the service says its endpoint is down or cannot say anything.

        Asked before every submission, so a place that went down between
        two steps is caught at the second.
        """
        try:
            reported: Any = self.client.get_endpoint_status(self.endpoint)
        except GlobusError as unanswered:
            raise PlaceUnavailableError(
                "the compute service could not say whether this place is up, so nothing was "
                f"submitted to it: {type(unanswered).__name__}"
            ) from unanswered
        status = str(reported.get("status") or "").strip().lower()
        if status == OFFLINE:
            raise PlaceUnavailableError(
                f"the compute service reports this place {OFFLINE}, so nothing was submitted to it"
            )

    def _job(
        self,
        source_path: str,
        settings: Mapping[str, object],
        label: str | None,
        output_path: str,
    ) -> dict[str, Any]:
        """Everything the remote function needs for one reconstruction.

        The output folder is a host path and becomes a container path here,
        and the logs go in a folder inside it, so one run's files stay
        together. A reconstruction written as one file is named inside it
        too, as `VOLUME_STEM` says.

        A source ending in a slash is a folder, and the file it holds is
        named on the compute node. The job carries the folder as the host
        sees it, to be read, and as the container sees it, to name the file
        inside it.
        """
        name = source_path.rstrip("/").rsplit("/", 1)[-1]
        source = _inside(source_path, self.bind_source, self.bind_target)
        folder = source_path.endswith("/")
        out = _inside(output_path, self.bind_source, self.bind_target).rstrip("/") + "/"
        logs = f"{out}logs/"

        args: dict[str, object] = dict(settings)
        args["file-name"] = _FOUND if folder else source
        volume = str(settings.get(SAVE_FORMAT, "")).strip() in VOLUME_FILE_FORMATS
        args["out-path-name"] = f"{out}{VOLUME_STEM}" if volume else out
        args["logs-home"] = logs

        job: dict[str, Any] = {
            "name": label or name,
            "command": self._command(args),
            "image": self.image,
            "setup_env": self.setup_env,
            "capture_bytes": CAPTURE_BYTES,
            "fresh": output_path,
            "makedirs": [
                _outside(out, self.bind_source, self.bind_target),
                _outside(logs, self.bind_source, self.bind_target),
            ],
        }
        if folder:
            job["input"] = {
                "folder": source_path,
                "inside": source.rstrip("/") + "/",
                "suffix": DATA_FILE_SUFFIX,
                "variable": INPUT_FILE_VARIABLE,
            }
        return job

    def _command(self, args: Mapping[str, object]) -> str:
        argv = [
            "apptainer",
            "exec",
            "--nv",
            # Required on Polaris compute nodes; without it apptainer fails
            # with a starter-suid error.
            "--fakeroot",
            "--bind",
            f"{self.bind_source}:{self.bind_target}",
            self.image,
            "tomocupy",
            DEFAULT_SUBCOMMAND,
        ]
        tokens = [shlex.quote(token) for token in argv]
        for flag, value in args.items():
            tokens.append(shlex.quote("--" + str(flag).lstrip("-").replace("_", "-")))
            if value is _FOUND:
                tokens.append(f'"${INPUT_FILE_VARIABLE}"')
            else:
                tokens.append(shlex.quote(_as_token(value)))

        command = " ".join(tokens)
        if self.setup_env:
            return f"source {shlex.quote(self.setup_env)} && {command}"
        return command


def _as_token(value: object) -> str:
    """One flag's value, spelled the way the command line wants it."""
    if isinstance(value, bool):
        return "True" if value else "False"
    return str(value)


def _inside(host_path: str, bind_source: str, bind_target: str) -> str:
    """A host path as the container sees it. Unchanged when it is not bound."""
    source, target = bind_source.rstrip("/"), bind_target.rstrip("/")
    if not source or not target:
        return host_path
    stripped = host_path.rstrip("/")
    if stripped == source:
        return target
    if stripped.startswith(source + "/"):
        return target + stripped[len(source) :]
    return host_path


def _outside(container_path: str, bind_source: str, bind_target: str) -> str:
    """A container path as the host sees it. Unchanged when it is not bound."""
    source, target = bind_source.rstrip("/"), bind_target.rstrip("/")
    if not source or not target:
        return container_path
    stripped = container_path.rstrip("/")
    if stripped == target:
        return source
    if stripped.startswith(target + "/"):
        return source + stripped[len(target) :]
    return container_path


def _why(result: Mapping[str, Any]) -> str:
    """The shortest honest account of a reconstruction that did not succeed.

    A result with no exit code is a command the compute node refused to
    start, and saying it exited would send a reader to a log nothing wrote.
    """
    said = result.get("error") or ""
    tail = (result.get("stderr") or "").strip().splitlines()
    if tail:
        said = f"{said} {tail[-1]}" if said else tail[-1]
    code = result.get("returncode")
    how = "not run" if code is None else f"exited {code}"
    return f"{how}: {said}".strip() if said else how


def _kind(result: Mapping[str, Any]) -> str:
    """The kind of refusal the compute node named, when it is one the node can name."""
    kind = str(result.get("kind") or "")
    return kind if kind in NODE_KINDS else ""


def _configurations() -> Mapping[str, Mapping[str, object]]:
    """The configurations this deployment holds for a step that arrives without a setup.

    Optional, because a step's settings come from the keeper's setup when
    its execution locked one in. A deployment that sets no file holds none,
    and a step with no setup is then refused for naming a configuration
    nothing holds.
    """
    where = os.environ.get(CONFIGS_VARIABLE, "").strip()
    if not where:
        return {}
    return configurations_from(tomllib.loads(Path(where).read_text(encoding="utf-8")), DERIVED)


def _places(bind_source: str) -> Mapping[str, str]:
    """The places a process step may name, each inside the folder the container sees.

    A place outside it is one a run could never read, and finding that
    out at startup is cheaper than finding it from a job that exits
    non-zero on the compute node.
    """
    places = places_from(_required(PLACES_VARIABLE))
    source = bind_source.rstrip("/")
    for name, root in places.items():
        stripped = root.rstrip("/")
        if stripped != source and not stripped.startswith(source + "/"):
            raise SettingsError(
                f"{name!r} is at {root}, outside {BIND_SOURCE_VARIABLE} ({bind_source}), "
                "so the container a run starts in could not see it"
            )
    return places


def _sizing() -> dict[str, Any]:
    """What the scheduler is asked for, which decides what the project is charged."""
    config: dict[str, Any] = {
        "account": _required(PROJECT_VARIABLE),
        "queue": os.environ.get(QUEUE_VARIABLE, "").strip() or DEFAULT_QUEUE,
        "launcher_type": "MpiExecLauncher",
        "scheduler_options": "\n".join(
            (
                "#PBS -l filesystems=home:eagle:grand",
                "#PBS -l place=scatter",
                "#PBS -l singularity_fakeroot=true",
            )
        ),
    }
    for variable, key in (
        (NODES_VARIABLE, "nodes_per_block"),
        (WORKERS_VARIABLE, "max_workers_per_node"),
        (ACCELERATORS_VARIABLE, "available_accelerators"),
    ):
        value = _optional_int(variable)
        if value is not None:
            config[key] = value
    walltime = os.environ.get(WALLTIME_VARIABLE, "").strip()
    if walltime:
        config["walltime"] = walltime
    return config


def _settle_seconds() -> float:
    settle = os.environ.get(SETTLE_VARIABLE, "").strip()
    return float(settle) if settle else DEFAULT_SETTLE_SECONDS


def _computes() -> GlobusComputes:
    return GlobusComputes(
        client=Client(authorizer=get_service_authorizer(ServiceName(SERVICE))),
        endpoint=_required(ENDPOINT_VARIABLE),
        user_endpoint_config=_sizing(),
        image=_required(IMAGE_VARIABLE),
        setup_env=os.environ.get(SETUP_ENV_VARIABLE, "").strip(),
        bind_source=_required(BIND_SOURCE_VARIABLE),
        bind_target=_required(BIND_TARGET_VARIABLE),
    )


def processor() -> GlobusProcess:
    """Build the process engine this deployment runs.

    The places and configurations are read before the service is reached,
    so a deployment that wrote either wrong is told which before anything
    asks the token store.
    """
    places = _places(_required(BIND_SOURCE_VARIABLE))
    configs = _configurations()
    routine = os.environ.get(PROCESS_ROUTINE_VARIABLE, "").strip() or DEFAULT_PROCESS_ROUTINE
    return GlobusProcess(
        computes=_computes(),
        routines=frozenset({routine}),
        places=places,
        configs=configs,
        derived=DERIVED,
        settle_timeout=_settle_seconds(),
    )
