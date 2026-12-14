# Architecture

*How this package is put together, what the core is not allowed to know, and
which decisions came from driving real hardware rather than from reasoning.*

[Conducting](conducting.md) says what a walk promises, in no code at all. This
page is the same walk with the names on it, for somebody about to change one.

## The rule

**The part that decides knows about nothing outside itself.**

Six modules import the standard library and each other, and nothing else:
`claims`, `repertoire`, `procedure`, `seams`, `conduct` and `outcomes`. So
composing a procedure and working out what it may touch needs no beamline
software installed, and both are testable without any. Everything that speaks
to an outside system lives under `conductor/adapters/` and is named in exactly
one place, the entrypoint that picks it.

`tests/test_the_core_names_no_seam.py` holds that rule, and it pins the
membership as well: `EXPECTED_CORE_MODULES` fails when a module joins or leaves
the core without the test being told, so the list above cannot quietly stop
being the list.

## The pieces

```
   the core: six modules, the standard library, and each other
   ---------------------------------------------------------------------
   procedure.py              claims.py            seams.py
     Step   a routine, what      Scope               Running   run
            it is given, and     Claim               Tasking   take
            what it holds        Ledger                        claim
       setting derives the         acquire           Reporting step_ended
       claim of a record           release                     walk_ended
                                                               walk_parked
     Procedure
       an ordered list

   repertoire.py                                  outcomes.py
     which routines this deployment                 Done     Refused
     runs, and what runs each                       Broke    Skipped
                                                    Declined HandedOff

              \                    |                     /
               +-----------> conduct.py <---------------+
                               one step at a time,
                               holding its claim

   the adapters: one outside system each
   ---------------------------------------------------------------------
   adapters/epics_control.py      drives records over Channel Access
   adapters/bluesky_engine.py     hands a plan to an engine in process
   adapters/tomoscan_engine.py    drives a scan server over its records
   adapters/http_tasking.py       takes work and reports, over HTTP

   in between, knowing neither a procedure nor an outside system
   ---------------------------------------------------------------------
   config.py     the settings, and what each engine is built from
   intake.py     take, claim, walk, ask again

   Nothing above imports anything below, the two in the middle included.
```

There is one kind of step, and it hands a routine to whatever runs that
routine. Writing a record is one of those routines, so the thing that writes
records satisfies the same Protocol the thing that runs a scan does, and
`Repertoire` is what picks between them by name.

A step declares what it touches, because which devices a routine moves is
inside the routine and what an engine reports afterwards describes one run
rather than the routine. A step that declares nothing is refused where it is
built, because the alternative is a procedure whose most dangerous step claims
the least. `Step.setting` is the exception that proves it: a set names the
record it writes, so its claim is derived there and an author never gets the
chance to write one that disagrees.

Three adapters behind one seam is the point rather than an accident.
`epics_control` runs `set` over Channel Access; `bluesky_engine` calls a
callable in this process; `tomoscan_engine` connects to a service on the
control network and writes to its records. Nothing above them can tell which
are installed, and a procedure may reach all three in one walk.

## One walk, in code

```
   intake
     Tasking.take(beamline, runs, wait) ......... Assignment, or None
                                                  ready work first, then new
     Tasking.claim(execution_id) ................ Reporting, or None
     conduct(procedure, running=, reporting=, cites=, start=, stopped=)
         |
         |  for index from start, in procedure.steps:
         |
         |      stopped already?   Skipped(step=...)
         |
         |      otherwise          Repertoire.station_for(routine)
         |                             a scope outside every namespace
         |                             of it: Declined, nothing held
         |                         Ledger.acquire, held for the block
         |                             holder is f"{procedure.name}[{index}]"
         |                         Running.run(routine, params, cites)
         |                             Repertoire picks by routine name
         |                         Ledger.release
         |                         -> Done | Refused | Declined
         |                            | Broke | HandedOff
         |                         stopped = not isinstance(outcome, Done)
         |
         |      Reporting.step_ended(index, outcome)
         |
         |      handed off?        Reporting.walk_parked()
         |                         -> Walk(..., parked=True), and stop
         |
         |  Reporting.walk_ended()
         v
     Walk(procedure, outcomes)
```

A walk taken back is the same loop with a later `start`: the steps before it
were reported by the walk that parked and are neither driven nor reported
again. `stopped` begins it stopped, for a job whose handed-off work did not
complete, so every step from `start` is reported skipped and the walk ends.

Each outcome goes out as it happens rather than as a batch at the end. Whether
a run of them is worth one call each depends on how a deployment records
things, and deciding that inside the loop would put one deployment's costs in
everybody's path.

**Nothing here records where a run's data went.** A walk reports how its own
steps ended and stops there. An engine's name for a run and its own word for
how the run finished both come back on `Ran` and go no further, because
reading either needs no claim and no walk: whatever watches that engine reads
them from the same place and sends them. There was a seam here that filed a
dataset, and `seams.py` holds the argument for its removal.

A failure to record is not caught here. An adapter that means to carry on while
nothing can be told handles its own outage, which keeps the degraded case a
deployment's question rather than this loop's. It also sits outside the part
that produces a broken outcome, because a set that arrived and could not be
reported did not break.

## What each decision cost

Three of these came from driving real hardware, and the measurements are the
reason they are not arguable.

### The hold names records, not device objects

A real scan was driven over a real motor while a second process wrote to the
same motor. Four collisions, and all four runs finished reporting success. One
recorded four of its six points at a single position in two seconds. One
silently moved a point and left a record that agrees with itself. One left a
field latched so the next run would break too. The same write aimed at a motor
the scan did not own changed nothing at all.

So the hazard is two writers on one device, neither can see what the other
holds, and nothing downstream catches it afterwards.

The hold names records and not the objects a control library builds. Two
objects built from one motor share no read keys at all, so two holds derived
from them look unrelated while naming the same hardware, and a blocking move
through the second one returns before the motion starts. The record name is
what the control system serves and the only vocabulary two clients that have
never met can agree on. The description field does not qualify: served empty,
writable by anyone, unique by nothing.

Covering is not a string prefix either. `2bmb:m1` and `2bmb:m10` are two
motors. A record covers itself and nothing else; a namespace is written with
its trailing separator and covers what is beneath it.

**What the hold does not do** is police one walk against itself. A walk runs in
order and each hold is released as its step ends, so no two steps of one
procedure are ever held at once. The refusal bites between holders: two walks
handed one `Ledger`, or a walk started while something else has already taken a
motor. That is why `conduct` is handed a ledger rather than making one. It is
also single-threaded, checking and then writing without a lock, which is sound
while one thread walks at a time and is the first thing to change if steps ever
run in parallel.

### Arrival is two conditions, not one

Sending a value and waiting would be the obvious control adapter, and it is not
enough, because two of the three corruptions above are reachable through one.

```
   a rival write to the value       redirects the motor, and the completion
                                    that comes back belongs to the rival

   the stop field set to Stop       holds the motor, and every later move
                                    returns at once having done nothing
```

So the adapter refuses a record whose stop field is not set to go, it waits on
the readback rather than on the write, it waits for the motion-done field to
say the motion finished, and it reports which of those it managed. A record
serving no readback is confirmed against itself, which proves the write landed
and nothing more, and says so rather than implying otherwise.

Position alone was measured and was not enough. A motor redirected past its
target crosses the tolerance window on the way, so a check looking only at
position can catch it in transit and call that arrival. Against a simulated
control system, a move to 3.0 with a rival redirecting to 9.0 mid-flight came
back as arrived at three of four tolerances, every time with the motion-done
field still reading not done. The walk would then have released the hold and
started the next step against a motor still travelling.

The suite has a paired test that makes the point: the same move succeeds
undisturbed and fails when a rival redirects it mid-flight, with the same
settle time on both, so the failure cannot be a timeout dressed up as a
finding.

### Nothing is writable by default

An empty `writable` refuses every set. That is the useful default rather
than the comfortable one: a configuration that forgot to say what may be
written looks exactly like one at a beamline with nothing to write, and reading
both as everything turns an omission into a conductor that can drive hardware.
A deployment says what it may touch, or it touches nothing.

It is a setting on the adapter rather than a wrapper around a seam. That is
where an acquisition engine always kept the same guarantee: it is configured
with a prefix, and pointing a deployment at a station's real acquisition
server is a deliberate edit of one setting. A wrapper existed only because
writing a record went through a seam of its own that had no settings to put
it in, and with one seam there is nothing left to wrap.

### A claim is compared with the station before it is held

The prefix being one edit is also what let a deployment drift from its
procedures. A conductor was repointed from its simulator to the station, and
the confirmed procedure went on claiming the simulator. The step ran: it held
a namespace nobody served, scanned the station, and reported success. A claim
is a ledger lock, so nothing in the hold could have seen it.

So `conduct` asks `Repertoire.station_for` where the step's routine would be
driven and declines a step any of whose scopes falls outside it, before the
ledger is touched. `Stationed` is the engine's answer and is optional: a
transfer engine has no station, its steps declare that they drive no device,
and there is nothing to compare.

The answer is several namespaces, and it was one. Read off the prefix,
`19bm:TomoScan:` gives `19bm:`, and every motor at that beamline is served
under `19bmSoft:` or `19bmHXP:`, so every honest hardware claim there was
declined as if it were the drift. A run table now names the station whole,
and the configuration refuses a list none of which holds the prefix: a list
free to leave the prefix out would be a second setting to repoint, and
forgetting it would let the drift through again, in either direction.

### A failure's kind is a class, not a field

What the record is sure to keep about a broken step is the class of the error
that broke it, so a kind carried in a field of the error would be lost on the
way. Each kind is therefore a
class in `conductor.seams`, and `FAILURE_KINDS` maps the word a profile answers
with to the class an adapter raises: `PlaceUnavailableError`,
`InputUnusableError`, `AccessRefusedError` and `BeamLostError`. A move and a
process raise the same class for the same kind, so whatever decides the next
step reads four names rather than one set per service. Beam lost is the one
kind no service reports: the engine adapter watches the ring current while a
scan runs, because the scan server calls a scan complete whether or not it
had beam.

The words were chosen by what can be done next rather than by what any service
calls its faults, and that is the cost: each profile maps its own service's
answers onto four words, a mapping that is service knowledge and lives with
the profile. A fault no profile has mapped carries no kind and reads as the
work itself having failed, which is the honest reading of an answer nobody has
classified.

Asking again is decided beside it. A profile that could not get an answer
about accepted work raises `NoAnswerError`, and the adapter asks again,
doubling its wait up to a limit, until its bound runs out and the work is
handed off by its reference. It repeats a question and never the work.

### A move sends no identical file again

A move makes the destination hold what the source holds at one path. A file
already there with the same contents is skipped, and one whose contents differ
is replaced. A move re-dispatched for the same scan therefore writes nothing,
which matters where the destination is a raw data folder that a pipeline is
reading, and a partial copy left by a transfer that died is repaired rather
than reported as arrived.

The rule belongs to the engine and not to a step, a route or a place. A step
able to ask for every file to be rewritten could rewrite raw data while reading
like any other move, and no place wants an identical file sent twice. Because
the path is the same at both ends, the source is the record of what belongs
there, so a destination that differs is the copy that is wrong. The transfer
seam states the rule as a promise its implementer keeps, and the Globus profile
keeps it by submitting every task at the checksum sync level, and verifies
each file it does send by checksum once it lands, which Transfer does only when
asked.

The cost is what the record can tell apart. A replaced file and a file sent for
the first time are both counted as transferred by the task, so which it was is
read from the task the step's reference names, not from the step.

## What is deliberately not an object

**A queue.** A step whose hardware something else holds is refused, and the
refusal names the holder. A caller told that can go and do something else,
which is the better answer for the kind of caller this has.

**A retry.** Nothing here decides that a failed step is worth another go. What
failed, why and of what kind goes on the record, and whatever reads the record
decides. Asking a far side again about work it accepted submits nothing, so it
is not a retry in this sense.

**A durable ledger.** `Ledger` argues its own non-durability and the argument
holds: one that survived a restart would claim to know something it does not,
because the hardware kept moving after the process died.

**A judgement about the science.** A finished step means the call returned
without an error. Nothing here opens a result.
