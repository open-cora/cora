# An agent that acts only through the keeper

*A proposal, not built. A beamline has two kinds of actor: an operator, who
may run whatever they like, and an agent, which should act only through the
keeper so that every act and decision it makes can be traced and permitted.
In a December experiment the agent did most of its work around the record
instead. This page sets out the model that closes that, where the agent's
identity has to come from, and the order the pieces have to land in.*

## What a December experiment left behind

A stained-brain experiment at 19-BM ran for two days with an agent in the
operators' chat. The agent proposed and adopted a handful of plans through
the keeper, and the record holds those scans correctly. Everything else it
did, it did itself:

| What the agent did directly | Size |
| --- | --- |
| Transfers to the compute facility, through its own loop | 332 files, 45 TB |
| Reconstruction jobs on Polaris, through the facility API | about 30 jobs |
| Moves of the detector stage, by writing the motor record | every distance change |
| A driver that waited for beam and stepped through a series | one per series |

CORA's own move carried under 1 TB, and the keeper holds eight of about three
hundred scan files.

None of this was misbehaviour. The agent was built before it met CORA, with
transfer, compute and motor tools of its own, and the operator's habits
predate CORA too. Each time CORA could not do what was needed, or could not
do it quickly, the agent held credentials that let it do the work anyway.

## Two actors

The **operator** is a person at the beamline. They align samples, run their own
scripts, recover a stuck shutter by hand. Nothing here constrains them, and
what they do by hand is attributed to the beamline rather than to a person,
because the console is shared.

The **agent** decides what to run and is held to the keeper for every act.
The split this tree is built on is that no one part both decides and
authorizes, and an agent holding its own credentials does both in one step.
Routing every act through the keeper is what makes its work traceable and
what gives a permission something to attach to.

## Three operations, and configs that carry the variation

The keeper records work as three operations: **collect** acquires data,
**move** carries it between named places, **process** computes on it. Each
step names a config, held whole and revised in the keeper, and a beamline's
configs are where everything specific to it lives: the scan engine's
settings, the routes between places, the batch scripts on a compute
facility. A new beamline arrives as configs rather than as code, which only
holds while the operation schemas stay free of beamline-specific values: an
enum in a schema freezes the operation.

A config is also the permission boundary, so it is treated like one:

- A person authors it, and it is revised in the keeper like any record.
- It pins what it runs, for example by the digest of each script, so a
  changed script is a new revision someone approved. The agent did this by
  hand during the experiment and refused a script that had changed since its
  review; the config should do it instead.
- The agent may propose a config and may not adopt one.

There is no fourth, general bucket. A process config that runs any command
would close every gap by emptying the record of meaning and leaving a
permission nothing to hold.

## Every act the agent took, sorted

| Act | Where it belongs | What is missing |
| --- | --- | --- |
| The scans it ran through plans | collect | nothing |
| Writing the detector distance and file numbering | collect, as config settings | the distance setting, and a decision on writing a real motor |
| Transfers | move | recording files no run produced, below |
| Batch reconstructions and previews | process | a config for the facility's mosaic pipeline |
| A quick slice reconstruction on a beamline GPU | process, at a local place | that host as a compute place |
| Deleting a failed partial output | move, as a custody change | a removal route with its own grant |
| Cancelling a hung job and resubmitting | control of running work | cancelling a step; retrying by failure kind |
| Choosing node counts, ready levels, a centre | a decision | proposals that carry their reasoning |
| Noting that a scan lost beam, or a distance offset | a judgement about data | findings on the dataset |
| A crash watch, alerts, chat posts | watching, not acting | nothing |
| Editing its own chat bridge and model settings | the agent's own environment | nothing |

Every act on the facility fits one of the three. What is missing is inside
them, and in four things they need around them.

## What the operations need around them

### The agent's own identity: a separate account

The deployment rule is one principal per OS account. That is why a beamline's
conductor and reporter act as one principal, and why the agent, running in
the same account during the experiment, acted as that principal too. The
record could not tell the agent's acts from the conductor's, and no
permission could be set for the agent alone.

The agent gets **an OS account of its own**, holding only:

- its own keeper token, so the record names it;
- read access to the data and log folders it judges from;
- its chat and model credentials.

It holds no transfer or compute credential and no key to another host. Those
stay with the conductor, which is the only part that starts work.

Its principal holds what an adviser needs and nothing a worker does. It
reads what every principal reads. It proposes runs and plans and records
findings on datasets, none of which runs anything. It adopts a proposal only
under a pursuit a person approved, at its own beamline, which is the one act
that starts work: the work runs at the pursuit's beamline over its devices,
inside its places, and against its budget. It starts, claims, reports and files
no work, defines no setup or procedure, and starts or funds no pursuit. So
it never holds more than the beamline it works beside, and the record names
it apart from the conductor.

Reading equipment is how the agent judges, so it keeps every record read,
through **a read-only Channel Access gateway**. Writes then happen only
through the conductor, under the writable list the soft-IOC rule already
requires. The gateway is needed even with a separate account: an IOC's access
rules trust the user name a client reports, so they are not the robust part.

Why an account and not a sandbox inside the shared one. An account is the
rule this tree already follows, it is a wall the operating system enforces
rather than a container file somebody can loosen, and the facility can see
it: process lists, file ownership and its own logs separate an agent from a
beamline account without knowing anything about CORA. A sandbox in the
shared account, holding the same three things, is an acceptable step while
the facility issues the account, and its contents move into the account
unchanged.

### Approvals written by something the agent does not control

During the experiment the operator's yes was a chat message, and the keeper
recorded the beamline principal adopting the plan. A grant has to land in the
keeper under the person who gave it, and the agent cannot be the one to
write it, or it could write one nobody gave. The chat bridge is the natural
writer: it runs outside the agent's account, sees which person typed each
message, and could hold a token of its own to record the grant on the
pursuit.

That is what the keeper now offers, and not to the chat bridge alone. Any
front end that authenticates people itself is a relay: it holds a principal
of its own, separate from the agent's, and starts a pursuit on a person's
word, naming them as an identity system and an id inside it. The keeper
records that the relay vouched for that person rather than claiming to have
checked who they are, and it refuses an approver shaped like a name or an
address, because the record cannot forget one. A relay may withdraw what it
may start, both only at its own beamline, and nothing else.

How far a relay may go is the deployment's to say, as a ceiling per budget
dimension. A pursuit has to bound every dimension the ceiling names, each at
or under it, and one beyond it is refused rather than trimmed. A deployment
that sets no ceiling refuses every relayed pursuit.

A grant given once also fixes speed. "These tiles, this mosaic, up to this
many nodes" lets the agent propose and adopt inside it without asking again,
and a person is asked again only past it. The agent adopts its own proposals
under that pursuit and the keeper refuses any that would leave it, so the
per-plan yes lives in its instructions and the pursuit-wide one in the record.

### Control of running work

The agent cancelled a hung job and resubmitted timed-out ones by hand. The
keeper can end and park an execution but cannot cancel a running step, so
cancelling a step joins the keeper, and retrying follows the failure kinds
the conductor already reports.

### Decisions and judgements in the record

The agent kept its reasoning in a state file of its own. Decisions become
proposals that carry their reasoning; judgements about data, such as a scan
collected without beam or a distance that needs an offset, become findings on
the dataset.

## Work done by hand

The operator's scans still have to reach the compute facility, and without a
path the next transfer loop gets written for exactly them. Every dataset
should still come from a run, and for these the run is the move that carries
them.

A move already takes a path, not a dataset, and a conductor carries whatever
sits there. What is missing is the record of it. The reporter records an
arrival only for a dataset that already holds an address under the moved
path, so a file no run produced moves and leaves no trace. It already
handles the same situation for a process, registering the output folder as a
dataset against the step that wrote it, in
`apps/reporter/src/reporter/placing.py`. A move of an unfiled path gets the
same treatment: a dataset registered against the move step at the address
it was moved from, which then arrives at the destination like any other. A
move of a scan whose feed has not filed it yet waits for the filing, so a
scan is never registered twice.

That registration says what the record actually saw: this file entered
custody at this step. It claims nothing about how the file was collected,
because nothing here saw that. It needs no change to the keeper's model, and
the agent's ingest cycle no longer needs two modes: it proposes a move for
every file, filed or not. A scan the operator ran and nobody moved leaves no
trace, which is the edge case and stayed at the beamline.

## What stays outside the keeper

Watching is not acting. A crash watch, a status post, a preview posted to the
chat start no work and need no step. The agent's own environment is its own.
Recovery and alignment stay with the operator: restarting an IOC, closing a
stuck shutter, re-zeroing a motor.

## Coverage, and the order it lands in

The agent's account starts with the direct tools CORA cannot yet replace,
each one listed, and loses each as its bucket covers it. The list is the
measure of what is left.

| Direct tool | What it is still for | Removed by |
| --- | --- | --- |
| The transfer service credential | deleting a failed partial output | a removal route, not yet in the order below |
| The batch compute credential | the mosaic pipeline; cancelling and resubmitting jobs | steps 3 and 6 |
| Equipment writes | the detector distance and file numbering | step 7 |
| A login on a beamline GPU host | a quick slice reconstruction | step 7 |

Transfers are not on it. A move of a path nothing filed brings the path into
custody against the move, so every transfer can be a move, and the
transfer credential stays only for the deletion no operation covers yet.

1. The agent's own account and principal, with the remaining direct tools
   listed. Tracing improves on the first day.
2. Moves of unfiled paths recorded against the move step, so every transfer
   goes through CORA.
3. A process config for the facility's mosaic pipeline, pinned by digest.
4. Lost beam as a failure kind, and the agent repeating the segment. This
   decides whether an operator hands a long mosaic to CORA, because repeating
   a bad tile is what the operator's own script does.
5. Grants on the pursuit, written by the chat bridge, and the agent's
   instructions rewritten to use them.
6. Cancelling a running step.
7. The single-scan setup, the distance setting, live bounds at proposal, and
   a local compute place.
8. The last direct tool removed from the agent's account.

Speed has to hold throughout. If proposing and adopting a step takes
noticeably longer than doing the act directly, the next agent configured at
a beamline goes around the keeper again, so each step stays in seconds.

## Decisions wanted

1. The facility issues the agent an account; until then, whether a sandbox in
   the shared account stands in.
2. Whether the conductor at 19-BM may write the detector distance.
3. How wide a standing grant may be before a person is asked. The keeper
   holds the answer as a per-deployment ceiling; the values for 19-BM are
   still to be chosen.

The chat bridge holding a token to record approvals is settled: it holds a
relay's, as any front end people approve through would.
