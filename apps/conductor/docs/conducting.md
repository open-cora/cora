# Conducting

*What a conductor does at a beamline, what it guarantees, and what it refuses
to guarantee.*

## The job

A conductor is a program that runs at one beamline. It asks the record what
work has been approved there, takes one job, drives it step by step through
whatever hardware and run software the site has installed, reports each step as
that step ends, and asks again.

```
                          the beamline
      +--------------------------------------------------+
      |                                                  |
      |     motors, shutters,           a run engine,    |
      |     detectors                   where there      |
      |            ^                    is one    ^      |
      |            |                              |      |
      |            +--------  conductor  ---------+      |
      |                           |                      |
      +---------------------------|----------------------+
                                  |
                                  |  every call goes out
                                  v
                              the record
```

It runs at the beamline rather than in a data centre, because the protocols
that reach motors work only on the local network. Nothing calls in. A conductor
opens every connection it uses, which is what lets one record serve beamlines
it cannot reach.

## One walk, end to end

A walk is one traversal of one job. Here is the whole of it.

```
   ask what is waiting for this beamline    nothing is reserved for whoever
                                            read it, and two conductors may
                                            see the same job

   say this conductor is driving it         whichever wins the race earns
                                            the means of reporting on it

   for each step, in order:
       take a hold on what it names         refused if something else is
                                            already holding it
       drive it                             a value sent to a device, or a
                                            routine handed to an engine
       let the hold go
       say how the step ended               reaches the record now, rather
                                            than at the end of the walk

   say nothing further is coming            closes the record, or parks it
                                            when the walk stopped at work
                                            still running elsewhere
```

The walk is in order and stops at the first step that does not finish, because
each step was written on the assumption that the one before it worked.

Four words for how a step ended:

```
   Done      the call returned without an error
   Refused   something else holds the hardware the step names
   Broken    the call raised
   Skipped   the walk had already stopped before reaching this step
```

Steps the walk never reached are reported as skipped rather than left out, so
the record shows the whole job and where it stopped:

```
   [ Done ][ Broken ][ Skipped ][ Skipped ]
               ^
               stopped here, and said so about the rest
```

A broken step also says what broke it. When the failure happened at a far
side that could say what sort it was, the kind is part of what the step says,
and there are three, chosen by what can be done next rather than by what any
service calls its faults:

```
   a place that could not take the work      another place might take it
   input that is not there or not usable     look at the step that made it
   access the deployment does not have       no plan grants a permission,
                                             so this one needs a person
```

A failure that is none of these, or one the far side did not explain, says
only that the work failed.

### One kind of step

A step hands a named routine to whatever runs that routine. What the routine
touches is inside it, so a step declares the devices it needs, and one
declaring none is refused where it is composed rather than at the beamline, unless the step says it drives nothing, which is how work that happens at another facility is written down rather than given a scope it does not have.

Sending a value to one device is a routine like any other, and it is the one
whose devices the step itself names, so its claim is derived from the record
rather than written out beside it. The derivation is what a `set` always had;
what it no longer has is a kind of its own. Nothing is gained by the
distinction and two things were lost to it: a walk had to ask which sort of
step it held, and an agent proposing work had no way to propose this one,
because a proposal cites an operation and a kind is not one.

A routine handed to an engine also produces a second account of itself, which
arrives by a different road.

### Work that outlives the walk

Some of what a step hands over finishes inside the time a walk can reasonably
hold a claim, and some does not. A file transfer between facilities runs for
hours; a job waits behind somebody else's scheduler. A seam given a bound
reports **handed off** when that bound runs out with the work still going, and
carries the far side's own name for it.

That stops the walk, for the reason a break does: every later step was written
on the assumption that this one finished. What it is not is a failure. Nothing
went wrong, and the work is still running.

A question about the work that gets no answer, a dropped connection or a
service returning an error, is not a failure either. The far side accepted the
work and nothing says it stopped, so the question is asked again, waiting
longer each time, and when the bound runs out the step is handed off as though
the work were still going. Breaking the step instead would lose the far side's
name for the work while the work went on, and whatever repaired the step would
start it a second time.

So the walk **parks** rather than ends. It reports the handed-off step, tells
the record it parked, and leaves the steps after it unreported, because nothing
has reached them and skipping them would say the job is over:

```
   the walk stops at work still running elsewhere
   [ Done ][ HandedOff ][         ][         ]    and the record is parked

   the work is reported finished, and a walk takes the job back
   [ Done ][ HandedOff ][ Done    ][ Done    ]    and the record is closed

   the work is reported failed, and a walk takes the job back
   [ Done ][ HandedOff ][ Skipped ][ Skipped ]    and the record is closed
```

How the work ends is still not this system's to wait for. Something watching
the far side resolves it, needing no claim and no walk, which is the same
division that keeps a conductor from recording where a run's data went. Its
report is what makes the job ready again. A conductor asks for ready jobs
before new ones, claims one the way it claims new work, and walks it from the
step after the handed-off one; if the work did not complete, it reports the
rest skipped and closes the job, which is the record a stop at a failure has
always left.

Nothing is held while a job is parked. A hold lasts as long as its step's call,
handoff included, so the conductor is free to walk other jobs while a transfer
runs, and each step after the handed-off one takes its own hold when it is
reached. A scan that outlives its bound is the case to know about: its stage
keeps turning after the hold is let go, exactly as it did before parking
existed.

Work a job is parked on can be stopped. Somebody asks the record, naming the
step, and the record keeps the request and nothing else. Between two asks for
work a conductor reads the requests at its beamline, and hands each one whose
routine it runs to the engine that handed the work off, which asks its far side
to cancel it. It asks once and remembers that only while it runs. From there
nothing is new: whatever watches the far side reports the work ended, the job
reads ready, and a walk takes it back and closes it with the rest skipped.

```
   somebody asks the record to stop the work the job waits on
   [ Done ][ HandedOff ][         ][         ]    still parked, request kept

   a conductor asks the far side to cancel it, and the watcher hears it end
   [ Done ][ HandedOff ][ Skipped ][ Skipped ]    and the record is closed
```

Not every far side can stop work it was given. A batch scheduler cancels a
queued or running job and a transfer service cancels a task, while a function
service that has started a task cannot be asked to stop it; a conductor whose
engine cannot stop the work says so once in its log, and the job waits for the
work to end on its own.

### Who records where the data went, and why it is not this

Not a conductor. A conductor did this once, for engines that answered with
a location rather than a name, on the reasoning that it was already holding
the address and nothing needed resolving.

What that reasoning missed is that nothing needed resolving for the watcher
either. Something standing beside such an engine reads the same value from
the same place, so the two were not splitting the work by which of them
could answer. Both could, both did, and a beamline running both recorded one
address twice against one step.

The line that replaced it is whether driving is required to know a thing:

```
   how a step ended under its own claim     needs the walk    the conductor
   what the engine said about the run       needs watching    whatever watches
   where the data was put                   needs watching    whatever watches
```

A conductor still cannot tell whether anything covers its beamline, and still
does not ask. The difference is that it no longer answers half the question on
the grounds of being nearby.

## What it promises

**The record of a walk outlives the walk.** Each step is reported as it ends
rather than batched at the finish, so a conductor killed outright leaves behind
every step that finished. This is checked by killing one with a signal the
process cannot catch. A test double that raised where a signal would land would
be checking that the code handles an exception, which is a different question
from whether anything is on disk when no code ran at all on the way out.

**A step's own outcome and the engine's account of it stay apart.** A conductor
reports a run the moment the engine returns. Whatever watches that engine
relays the engine's view on its own schedule, as a separate program. Nothing
orders the two, so a step can be done with no engine account at all, and the
two can disagree once both arrive. They stay two fields rather than one for
exactly that reason: the record keeps both rather than picking a winner between
two claims it cannot check.

**Two steps of one walk never collide.** A walk runs its steps in order and
each gives back what it held before the next one asks, so it is the ordering
that makes this true and not the hold. Worth saying plainly, because the hold
is what looks like it is doing the work.

**The hold is for whatever else shares the ledger.** Before a step runs it
takes a hold on the devices that step names, and a step whose devices are held
is refused rather than queued. A caller told which job holds the device can go
and do something else, where a queue would only make it wait. One conductor
walking one procedure at a time never reaches that refusal: it is there for a
process that embeds a walk beside something else holding the same ledger,
which is why the ledger is handed in rather than made.

The hold names the records a control system serves, and not the objects a
control library builds from them. Two objects built from one motor share no
keys at all, so two holds derived from them look unrelated while naming the
same hardware. [Architecture](architecture.md) carries the measurement that
settled this, and why sending a value and waiting on it is not enough.

**A step that claims one place is not run at another.** A hold is a lock in
the conductor's own ledger and not a fence on the hardware, so a step whose
claim names devices its engine does not drive would hold what nobody is using
and drive something else. That happened once: a deployment was moved from a
simulator to the real station, its procedure went on claiming the simulator,
and a scan ran on the station while the record said it held the simulator. So
before a step takes its hold, everything it claims is compared with the station
its engine drives, and a step reaching outside it is **declined**, with nothing
held and nothing driven. A station is several names rather than one, because
the motors a scan turns are seldom served under the name of the server that
turns them. The deployment writes them all down, its server's own among them,
so that moving the server to another place cannot leave the list behind.

## What it refuses to promise

**That a step worked.** Done means the call returned without raising. A scan
whose data was corrupted can still come back reporting success, so a word here
meaning it did what it meant to would be the overclaim that produces confident
wrong data.

**That an aborted scan is told from a finished one.** The scan server ends
every scan the same way, and says the same words whether the scan finished,
was aborted, lost its camera or would not overwrite a file. The one ending it
tells apart is a scan whose own ending failed, and that step breaks. The rest
read as done until the server says which, which is a change to the server and
not to this program.

**That the hardware stops when the walk stops.** A driver was killed mid-move
once and the motor travelled to its target with nothing alive that had asked
for it, and no record of a stop anywhere. A signal the process cannot catch
offers no hook, so no arrangement above the hardware can promise this. Anything
that must stop on abandonment needs a watchdog beside the hardware, which is
neither this program nor the record.

**That a walk survives its own restart.** What survives is what the walk did,
not the walk. Nothing is resumed and nothing is retried, because resuming would
mean starting the next step on a beamline nobody observed. A parked job is not
an exception: what takes it back is the record saying the work it waited on
stopped, not the conductor remembering where it was, and a conductor that
restarts while a job is parked holds nothing about it. Reading the hardware
back and comparing it against what the job expected is the stronger answer, and
it needs a reconcile step per device that nothing offers today.

**That the record closes itself when a conductor is killed.** This is the gap in
the promise above, and the two endings are worth drawing side by side because
they do not look alike:

```
   the walk stops at a failure
   [ Done ][ Broken ][ Skipped ][ Skipped ]    and the record is closed

   the conductor is killed
   [ Done ][ Done   ][    ?    ][    ?    ]    and the record is not
```

Everything confirmed before the kill stands. The step in flight was never
reported, nothing writes an outcome for the steps after it, and no ending is
recorded, so the job stays open on the record with nothing driving it. Finding
those is a question somebody puts to the record, asking which jobs have been
claimed for longer than anything at this beamline plausibly takes. It is not
something a conductor can answer about itself once it is gone.

**That two programs cannot drive one device.** The hold lives inside one
conductor and lasts as long as that conductor runs. It arbitrates the steps of
the walks that one program is driving, and it reaches nothing else: a second
conductor at the same beamline, or a scientist at their own session, is
invisible to it and to the record. Arbitrating across programs needs somewhere
durable to keep the holds, and nothing keeps them today.

**That a walk can be stopped partway through a step.** There is no interruption
point inside one. A device move waits for arrival in a loop of its own, and a
routine handed to an engine runs to the engine's own end, so a request to stop
lands between steps and a step already running finishes or times out on its own
terms.

## Where it stops

A conductor drives hardware and reports what it did. Four things on the other
side of that line belong to somebody else:

```
   what may be run, and by whom       the record
   what a routine does inside         the engine, or the site's own software
   whether the science worked         whatever reads the record afterwards
   stopping hardware on abandonment   a watchdog beside the hardware
```

It is a client of the record and not a part of it, and the arrow points one
way: a conductor dials out, and nothing ever dials in.

[Running one](running.md) covers what a deployment has to supply and what a
stop or a kill leaves behind. [Contract](client-contract.md) covers what a
client may rely on at these edges. [Glossary](glossary.md) pins each word
shared with the record.
