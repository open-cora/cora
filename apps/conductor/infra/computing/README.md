# The compute engine this repository ships

`run.profile` names something importable that hands back an engine seam.
`conductor.adapters.globus_process` declares what it needs of a compute
service and imports nothing, so a deployment that processes data has to
point that setting at something which does.

Two builders, and not the only possible ones: a facility that processes
data another way writes its own and points `PROFILE_PATH` and
`run.profile` at that instead.

| profile | reaches | what it is for |
| --- | --- | --- |
| `reconstructions:processor` | Globus Compute | tomocupy on one node, over one data file, by a named configuration |
| `batch_jobs:processor` | the facility's IRI API | a batch job the facility already runs, over a whole folder, on the nodes the unit pays for |

The first runs tomocupy, so a configuration for it is a set of tomocupy
settings. The second runs a program a setup names, and is described in
its own section below. A conductor runs one engine per routine, so the
two are alternatives on one conductor.

## Why it is here and not in the package

Most beamlines this system serves will never submit a job, and an SDK
and a credential is a great deal to install at all of them so that one
can. The adapter stays dependency free and this carries the dependency,
which is the same split `../transferring/README.md` describes and the
same one the thinker draws between its seam and `infra/thinking`.

## What the unit has to set, for the tomocupy profile

| variable | holds |
| --- | --- |
| `CORA_COMPUTE_ENDPOINT` | the Globus Compute endpoint to submit to |
| `CORA_COMPUTE_PROJECT` | the project the allocation is charged to |
| `CORA_COMPUTE_QUEUE` | the scheduler queue, when it is not `demand` |
| `CORA_COMPUTE_IMAGE` | the absolute path to the container, on the compute node |
| `CORA_COMPUTE_SETUP_ENV` | a script to source first, when there is one |
| `CORA_COMPUTE_BIND_SOURCE` | the host directory bound into the container |
| `CORA_COMPUTE_BIND_TARGET` | where that directory appears inside it |
| `CORA_COMPUTE_PLACES` | the places a process step may name, each `name=folder` on the compute host |
| `CORA_COMPUTE_CONFIGS` | a file of named configurations, for a step that arrives without a setup; optional |
| `CORA_COMPUTE_PROCESS_ROUTINE` | the routine name, when it is not `process` |
| `CORA_COMPUTE_NODES` | nodes per block |
| `CORA_COMPUTE_WORKERS_PER_NODE` | workers per node |
| `CORA_COMPUTE_ACCELERATORS` | accelerators per node |
| `CORA_COMPUTE_WALLTIME` | the job's walltime, when it is not the endpoint's default |
| `CORA_COMPUTE_SETTLE_SECONDS` | how long a walk waits before handing off |

`ENDPOINT`, `PROJECT`, `IMAGE`, `BIND_SOURCE`, `BIND_TARGET` and `PLACES`
have no defaults. A missing one stops the engine being built, which
happens at startup. A deployment that got one wrong finds
out before a procedure reaches a process step rather than during one.

None of them is a credential. Globus Compute reads the same token store
the mover does, and the account the conductor runs as is the
account that store belongs to.

**The four sizing variables decide what the project is charged**, and
they are deliberately here rather than in a step. A procedure able to
name its own node count could spend an allocation while reading like any
other step.

## Where a step's settings come from

A process step names a setup rather than carrying settings, so a hundred
runs with one setup repeat nothing and the record says which setup each
one used. The keeper holds the setups, seeded from the beamline's
register, and locks in the revision a run uses when it dispatches the
execution. The conductor reads that revision with the work and hands the
engine its settings with the step's override already written over them,
so no host holds a copy of a setup.

An execution dispatched before the keeper locked setups in carries none,
and so does one sent by a keeper that predates them. Those steps are
processed by a configuration this deployment holds, named by the same
`config`, which is what `CORA_COMPUTE_CONFIGS` is for. A deployment
whose steps all arrive with a setup sets no file. Each configuration is a
table:

```toml
[config.tomocupy-19bm]
reconstruction-type = "full"
reconstruction-algorithm = "fourierrec"
rotation-axis = 1628.5
energy = 92.0
pixel-size = 3.44
```

A step may override a setting its configuration holds, and only those:
an override of anything else is refused before it is submitted, which
is what catches a misspelt setting and what keeps every setting a run
used written down in some configuration. A setting a run needs belongs
in its configuration first.

`file-name`, `out-path-name` and `logs-home` are refused here, because a
run works them out: the input inside its place, or the one data file in an
input folder, the output folder inside the same place, and a `logs` folder
inside the output.

## Places on the compute host

A place is the folder a move lands data in, seen from the compute host.
`CORA_COMPUTE_PLACES` lists them, `alcf=/folder/on/the/host`, and a step
names one with `at`. Every place has to sit inside `BIND_SOURCE`, because
the container sees nothing else; one outside it stops the engine being
built rather than producing jobs that cannot find their input.

## A folder as the input

A step's input is a file, or a folder ending in a slash. A plan names
every path before its first step runs, and a scan server names a scan's
file only while it runs, so a plan can name the folder a scan lands in
and not the file. A folder is how it says so.

The folder has to hold exactly one data file: a regular file directly
inside it whose name ends in `.h5`. Subfolders, dot files and every other
name are passed over, so a sidecar a scan server saves beside its file is
not counted. Only the compute node can read the folder, so that is where
it is read, before tomocupy starts. A folder holding none or several is
refused with the names found, and the step reports that reason. The one
file reaches tomocupy through `CORA_INPUT_FILE`, which the remote function
sets for the command alone and which no unit sets.

An output folder may not be the input folder, sit inside it or hold it.
The engine refuses that from the paths alone, before anything is
submitted, so what a move landed stays what was moved and a second run
never finds the first one's output among its input.

## Container paths and host paths are not the same path

The reconstruction runs inside a container with `BIND_SOURCE` bound to
`BIND_TARGET`, so everything tomocupy is handed is a container path
while the directories that must exist first are host paths. Places are
host paths, and the profile converts in both directions, which is why a
place outside `BIND_SOURCE` is refused at startup: there is no container
path to convert it to.

## What a handoff means here

A run can outlast the bound a walk waits for, and then the step ends
with a task id rather than with a result. That is a record of where the
work went, not a failure, and resolving it later is the watcher's job.

A question the service does not answer is treated the same way. The
adapter asks again, waiting longer each time, and hands the run off by
its task id once the bound runs out.

## A place that is down

Work submitted to an endpoint that is not running is held by the service
and gets no result while the endpoint is down, so a step sent to one
would wait out its bound and be handed off as if it were reconstructing.
So every submission first asks the service for the endpoint's status. An
endpoint reported `offline`, or one the service cannot say anything
about, fails the step as a place that is unavailable, before anything is
submitted, which is what lets a plan try another place without running
the same reconstruction twice. Any other word lets the submission go
ahead. The service's schema documents only `online`, so `offline` is the
word it is expected to use for a stopped endpoint rather than one read
off a stopped endpoint here.

## What kind of failure a refused run was

The compute node refuses some runs before tomocupy starts, and says what
kind of refusal it was. A container image or setup script missing on
the node is a place that cannot run the work. An input folder that
cannot be read, or holds no data file or several, is input that is not
usable. An output folder that already holds files is neither, and
neither is a command that ran and exited non-zero, so both fail with no
kind.

## What is not tested here

The submission path. Everything in `conductor.adapters.globus_process`
is covered against a double, because the adapter imports nothing and
needs no network. Submitting from this file does need one, plus a
credential and an allocation, so that part is checked by running it
rather than by the suite. What lies on either side of it is tested: the
job this file renders, with its compute library stood in for, and the
remote function, rebuilt from its source the way the service rebuilds it
and run against a folder on local disk. Keep the logic here thin all the
same: anything worth a test that can sit on the other side of the seam
belongs there.

## The batch job profile

`batch_jobs:processor` submits one PBS job per process step through the
facility's IRI API, version 2, and returns the job as the reference. The
job that shaped it stitches and reconstructs a mosaic: it reads every scan
in an experiment's data folder, writes under that experiment's analysis
folder, and runs on some fifty nodes in the `demand` queue. So its input
is a file or a whole folder, and nothing counts what a folder holds.

### What the unit has to set

| variable | holds |
| --- | --- |
| `CORA_IRI_API` | the base of the facility's IRI API, version 2 included |
| `CORA_IRI_RESOURCE` | the id the facility gives the compute resource, the same one its status endpoint takes |
| `CORA_IRI_ACCOUNT` | the project the allocation is charged to |
| `CORA_IRI_QUEUE` | the scheduler queue, when it is not `demand` |
| `CORA_IRI_NODES` | the most nodes a setup may ask for, and what one asking for none gets |
| `CORA_IRI_WALLTIME_SECONDS` | the longest walltime a setup may ask for, in seconds, and the default |
| `CORA_IRI_FILESYSTEMS` | the file systems the job mounts, when they are not `home:eagle` |
| `CORA_IRI_PBS_PLACE` | PBS's placement for every job, such as `scatter`; optional |
| `CORA_IRI_PLACES` | the places a process step may name, each `name=folder` on the compute host |
| `CORA_IRI_CONFIGS` | a file of named configurations, for a step that arrives without a setup; optional |
| `CORA_IRI_PROCESS_ROUTINE` | the routine name, when it is not `process` |
| `CORA_IRI_SETTLE_SECONDS` | how long a walk waits before handing off |

It needs no extra of its own: it imports `httpx`, which the `service`
extra brings to every conductor, and the token store, which the
`transfer` extra brings and which the installer syncs whenever a profile
is named.

The API's base is a setting rather than a constant because a host name at
the facility is a coordinate, which this repository does not publish.
None of them is a credential: the token comes from the facility's token
store under the name `iri`, read for each request so the store refreshes
it. The store refreshes a token for seven days and then needs a person to
log in again, and until then every submission fails as access refused.

The project and queue are the unit's alone, for the reason given above
for the tomocupy profile's sizing. Two jobs one beamline runs differ in
size, so a setup may name `nodes` and `walltime`, and the unit's two are
ceilings: a setup asking for more is refused before anything is submitted.

### What a setup holds

A setup names the program in `script`, an absolute path on the compute
host. `nodes`, `walltime`, `done-marker` and `done-text` are read by the
job, and every other setting becomes one `--name value` argument after
the program. The job runs `/bin/bash -lc` once, on its first node, as the
facility's examples do, so the program starts its own parallel work the
way a PBS script does. It finds the step's input and output in
`CORA_INPUT_PATH` and `CORA_OUTPUT_PATH`, full paths on the compute host,
and starts in the output folder, which is made if it is missing. Its own
output and errors go to `job.out` and `job.err` there, and the job's, the
scheduler's copy of everything the shell around the program said, to
`pbs.out` and `pbs.err` beside them. The facility refuses a job naming no
stdout path, though its published schema marks none required.

A setting whose name is spelled like a shell variable, in capitals, digits
and underscores, is set in the job's environment instead, which is how a
batch script takes what `qsub -v` would hand it: `RUN_LEVELS = "1-5"` in a
setup is `RUN_LEVELS=1-5` to the program. The two variables the step's
paths travel in may not be set that way.

### A setup pins what the job runs

A program on a shared file system can be edited by whoever owns it, so a
setup naming one by path alone runs whatever the path holds on the day.
A setup may hold `script-sha256`, the program's digest, and `manifest`
with `manifest-sha256`: a file listing everything the program calls, in
the form `sha256sum` writes, and that list's digest. The job checks the
program, the list and every file it names before the program starts, on
the compute host where the files are, and exits 77 at the first that
differs or is missing, with nothing run. That fails with no kind and a
reason beginning `changed`, because the cure is a person reading the change
and writing a new revision of the setup with the new digests. A path in
the list is read beside the list unless it is absolute, so one written as

```sh
cd /eagle/<project>/<code> && sha256sum levels_steps.sh tiles_driver.py combine_tile.py > pins.sha256
```

is a list as it stands. A pin a step could override would pin nothing, so
the setup register refuses a pinning setup whose bounds let a step change
its program or any of its pins.

### The mosaic job's folders

The mosaic job takes no arguments and sets its folders in variables at
its top, so for it the setup names only the program, its size and its
done marker, and the step's input and output are what the record says it
read and wrote rather than what the program was told. The output folder
is not refused when it holds something, because a batch program decides
what to do with what it finds, and the mosaic job resumes from it.

### A job that completed with work left

The mosaic job is resumable: every step skips finished work, and it is
submitted again until the last line of its own log says `done`. So a job
the scheduler calls completed with exit 0 may not have finished. A setup
naming `done-marker`, a file the program writes, relative to the output
folder or absolute, has the job read that file's last line after the
program exits 0, and exit 75 unless it holds `done-text` (`done` by
default). A job that exits 75, and one whose walltime ran out, which PBS
reports as exit -29, fails with a reason beginning `unfinished`, so a
person or an agent reading it knows the same job submitted again carries
on. It carries none of the failure kinds, because those are shared with
everything that reads a failure, and adding one is a change of its own.

A place and a setup for the mosaic job would look like this, the place in
the unit and the setup held in the keeper:

```sh
CORA_IRI_PLACES=alcf-iri=/eagle/APS_IRI/imaging/19BM
```

```toml
[config.marmoset-levels]
script = "/eagle/<project>/<code>/run_levels.pbs"
nodes = 32
walltime = 3600
done-marker = "/eagle/<project>/<experiment>/analysis/<out>/logs/job.out"
```

A step then names `config = "marmoset-levels"`, `at = "alcf-iri"`, an
input such as `2026-12/<experiment>/data/` and an output such as
`2026-12/<experiment>/analysis/levels/`.

### What kind of failure a failed job was

| the facility says | the step ends |
| --- | --- |
| the resource is `down`, cannot be asked, or is unknown | place unavailable, before anything is submitted |
| the token store has no token, or the facility answers 401 or 403 | access refused |
| the job stopped with exit -1 or -2 | place unavailable: PBS could not start it |
| the job stopped with exit 75 or -29 | failed, with no kind, its reason beginning `unfinished` |
| the job stopped with exit 77 | failed, with no kind, its reason beginning `changed`: a pinned file differs |
| the job ran and exited non-zero otherwise, `failed`, or was `canceled` | failed, with no kind |
| the job `completed` with exit code 0, or with none | succeeded |
| anything else, `held` included | still going, and handed off once the bound runs out |

A submission that gets no answer, or a 5xx, is asked again up to three
times under one idempotency key, so a request that did reach the facility
is answered with its job rather than starting a second. After the third it
fails, naming the key.

That needs the facility to keep the keys, and its deployment of the API
can be configured without the store they need. This facility's is: the
first submission through it was answered 501, "no idempotency store is
configured", and started nothing. A 501 to a submission carrying a key is
therefore sent once more without one, and a keyless submission is never
repeated, because a second request could start a second job. One that
gets no answer fails, naming the job as the facility's queue shows it, so
whoever reads the failure looks there before submitting again. A refusal of
that keyless request says it answered the second request, so it is not
read as the first's.

### What was read and what was measured

The endpoints, the job specification, the job states and the idempotency
key were read off the facility's published OpenAPI document and its page
of examples. The agent that submits these jobs by hand today measured,
on the beamline's host, the paths, a body of this shape with a script's
`#PBS` lines ignored, a status carrying an exit code, -29 for a walltime
that ran out, and 401 for an expired token. Still worth checking on the
first real run: which other negative exit codes PBS passes through, and
whether the job name the profile derives from the citation, its spaces
made hyphens, is one the scheduler accepts.
