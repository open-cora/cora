# An agent that acts only through the keeper

*A proposal, not built. An agent at a beamline should propose through the
keeper and let a conductor act, every time, with a person going around the
record only for an edge case. In a December experiment the agent did most of
its work around the record instead. This page says what it would take to
close that, in the order it has to be built, and where recording work done by
hand still fits.*

## What a December experiment left behind

A stained-brain experiment at 19-BM ran for two days with an agent in the
operator's chat. The agent proposed and adopted a handful of plans through
the keeper, and the record holds those scans correctly. Everything else it
did, it did itself:

| What the agent did directly | Size |
| --- | --- |
| Transfers to the compute facility, through its own loop | 332 files, 45 TB |
| Reconstruction jobs on Polaris, through the facility API | about 30 jobs |
| Moves of the detector stage, by writing the motor record | every distance change |
| A driver that waited for beam and stepped through a series | one per series |

CORA's own move carried under 1 TB, and the keeper holds eight of about three
hundred scan files. The scientist's two whole-specimen mosaics ran from his
own script, and so did his alignment and distance scans.

None of this was misbehaviour. Each time, CORA could not do what was needed,
or could not do it quickly enough, and the agent held credentials that let it
do the work anyway. The record's coverage of the experiment was decided by
that, and not by anybody choosing it.

## The principle

The split this tree is built on is that no one part both decides and
authorizes. An agent that holds its own transfer and compute credentials
decides and acts in one step, and the record learns of it only if the agent
chooses to say so. Putting every act through the keeper is what makes the
agent's work something a facility can defend afterwards.

A person keeps the override. A scientist aligning a sample, or running a
script the agent cannot express, is not an agent going around the record; it
is the edge case, and the record should still hold a trace of it.

## Three things, in this order

### Coverage first

Every act the agent did directly needs a path through the keeper before the
agent is held to it. Otherwise the experiment stalls the first night, and the
scientist is right to go back to his script.

| Gap | What closes it |
| --- | --- |
| A scan run by hand cannot be moved through CORA | Record scans nobody dispatched, below, so CORA's move carries them |
| A facility pipeline is two batch scripts taking a level range | A processing configuration for them through the batch profile, as the single-file reconstruction setup already is |
| A tile collected without beam reads Done | The conductor reports lost beam as its own failure kind, and the agent repeats the segment |
| The detector distance is not a collect setting | Add it, which needs a decision: it is a real motor, so 19-BM's conductor has to list it as writable under the soft-IOC rule |
| The only collect setup forces mosaic file names | A setup for single scans |
| Setup bounds go stale when an operator re-zeroes a motor | Check positions against the motor's live limits at proposal |

The mosaics are the test. Of everything here, the failure kind for lost beam
is what decides whether a scientist hands a twelve-hour mosaic to CORA,
because repeating a bad tile is what his script does and CORA does not.

### Speed with it

The scientist's complaint during the experiment was slowness, and routing
more through the keeper makes it worse unless the asking moves. Replies of
three to eight minutes came from the agent checking everything inline and
asking a person before each plan, not from the keeper.

The keeper already lets the agent adopt its own proposals; the per-plan yes
lives in the agent's instructions. The change is to give that yes once, to
the pursuit: these tiles, this mosaic, up to this many nodes, and the agent
proposes and adopts inside it without asking again. A person is asked again
only past the grant. Alongside that, the agent answers first and checks in the
background, and an instruction naming the exact action and target counts as
the yes.

### Then take away the way around

As long as the agent holds the transfer and compute credentials and can
write motor records, its instructions are the only thing keeping it inside
the keeper, and one bad night undoes them. The structural version is that the
conductor holds those credentials and the agent does not.

The agent keeps every read. Reading a record, a job's log or a file listing
is how it judges, and confining it gains nothing, which is the same line the
soft-IOC rule draws for writes. What it loses is the ability to start work.

This step comes last on purpose. Done before coverage, it turns every gap in
the table above into a stalled experiment.

## Recording scans nobody dispatched

Once the agent acts only through the keeper, what is left outside is a person
working by hand. Those scans still have to reach the compute facility, and
without a path the next transfer loop gets written for exactly them. So the
record needs a way to hold a scan that no step produced, and this is the one
change in the coverage table that touches the keeper's model.

### What the record does today

Registering a dataset takes an execution and a step, both required. The
handler refuses a step its execution does not hold, and the dataset summary
projection keeps the step in a column that may not be null. A dataset has a
beamline only through the execution its step belongs to.

Everything after registration is already indifferent to the step. Adding an
address takes only the dataset, the transfer that made a copy is cited on the
address, and listing by place prefix, which is how the ingest cycle and the
offsite reporter find their work, never reads a step. Once a dataset exists,
CORA's move carries it.

The reporter already sees every scan TomoScan runs, with its run identifier
and the file it wrote. A scan carrying no keeper ids is answered with an
Ignored delivery in
`apps/reporter/src/reporter/adapters/tomoscan_records.py`, and nothing else.

### The options

**A. Make the step optional on the existing registration.** Least code. The
registration event says one run produced this data, and every reader would
have to inspect a null to learn whether that is true.

**B. A second way for a dataset to begin.** A new genesis event and command
for data found at a beamline with no run behind it, carrying the dataset id,
the beamline, the address and when the data was written. The existing event
keeps its meaning; the state and the projection gain a nullable step, and
the event log says which kind a dataset is by its type.

**C. A recording execution per manual scan.** Rejected. An execution is work
this system dispatched; one opened afterwards reads as capability the
software does not have and inflates every count of what was conducted.

**D. Let the agent's ingest cycle register the files itself.** Rejected. It
files the data under the move that copied it, it covers only data that
moves, and it would be the agent acting outside the keeper again.

**Recommendation: B.** One more slice than A, and the registration event
stays true.

### The reporter's half

When a scan ends having written a file and carries no keeper ids, the feed
files it as found on the beamline its configuration names, and places it the
way it places a collected scan. The run identifier is the idempotency key,
so a retried filing is one dataset, and it is not stored, because the file's
sidecar already holds it. Filing found data is switched on per feed, off by
default.

### Readers and deploy order

The dataset listing and the single-dataset read would return a null
execution and step for found data. Inside this tree that breaks nothing: the
reporter's place listing reads only the id and the addresses, the thinker
asks for datasets by step, and the conductor does not read datasets. The
agent's ingest cycle reads the same listing from outside this tree and has to
be checked first. The keeper deploys first, the outside readers are checked,
and the feed is switched on last, beamline by beamline.

## What stays outside the keeper

Watching is not acting. A crash watch reading the scan server's log, a status
post to the operators' chat, a preview image of a reconstruction: none of
these starts work, so none needs a step. The agent's own working notes stay
its own too. The line is whether something starts work or moves data, not
whether it touches a facility system.

## Build order

1. Record scans nobody dispatched, so CORA's move covers every file.
2. A processing configuration for the facility's mosaic pipeline.
3. Lost beam as a failure kind, and the agent repeating the segment.
4. Grants on the pursuit, and the agent's instructions rewritten to use them.
5. The single-scan setup, the distance setting, and live bounds.
6. Credentials moved from the agent to the conductor, beamline by beamline.

## Decisions wanted

1. Option B or A for found data, and the name of its event.
2. Whether the conductor at 19-BM may write the detector distance.
3. How wide a standing grant on a pursuit may be before a person is asked.
4. When the agent's direct credentials go, and who holds the override.
