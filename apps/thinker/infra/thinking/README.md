# The thinking this repository ships

`inference.profile` names something importable that hands back whatever
concludes. Until this directory existed there was nothing here to name, so
an installed thinker had no way to start: the entrypoint imports the
profile before it reads anything, and a path naming nothing stops it there.

A deployment picks one by its dotted path. None is the only possible one:
a deployment with a model behind the seam writes its own and points
`PROFILE_PATH` and `inference.profile` at that instead.

| profile | reaches | what it is for |
| --- | --- | --- |
| `baseline:inference` | Stop, Abstain, Refer | reading a record and reporting, creating no work |
| `ladder:inference` | those three and Propose | turning a loop deterministically, by raising one value |
| `chain:inference` | those four | proposing a whole plan, a scan, its move and its processing, and reading it back |
| `argo:inference` | those four | asking a model through the gateway this facility runs |

Every proposal is a plan. The ladder and the gateway profile put forward a
plan of one run; the chain puts forward four.

`outcomes.py` holds the record's words for how a step ended and the one
judgement on them, because every profile has to answer the same first
question before it answers anything of its own.

`setups.py` holds the words a run names its settings by and the one
reading of them: what a run that names a setup was given, which is the
revision it was pinned to with its override written over it. The ladder
climbs from that reading and the gateway profile shows it to a model, so
it is written once rather than once in each.

Going back to the record for what a case does not carry is the `Gathering`
seam, handed to every profile by the entrypoint. It used to be a module
here that loaded the configuration a second time and built its own
client, which is a second credential path for a capability the service
already had.

## What the advisory one concludes

Three of the four, and never the fourth.

```
    any step broken, or an engine that aborted or failed  ->  Refer
    the execution ended with steps it never reached       ->  Refer
    steps not reached and the execution still open        ->  Abstain
    every step done, engines clean, an objective given    ->  Stop
    anything else                                         ->  Abstain
```

It never proposes, so nothing it decides can become work at a beamline.
That is a property of this file rather than a limit of the seam, and
`ladder.py` beside it is the demonstration.

## What the proposing one concludes

The same first three rules, then a ladder: a clean run below a ceiling is
answered by proposing the same operation with one parameter doubled, and a
run at the ceiling is the objective met.

```
    the rung is already at the ceiling  ->  Stop
    otherwise, after a clean run        ->  Propose, rung doubled
```

The rung is read off what the run was given. A run that carries it among
its own parameters is answered with the same parameters and the rung
raised. A run that names a setup was given the settings of the revision
it was pinned to, with its override written over them, so its rung is
read there, and it is answered by naming the same setup with the raised
rung in the override. One pinned to no revision has no rung to read and
is not guessed at.

A proposal is a record and nothing more. Turning one into work takes a
second act by somebody else, who states the beamline and the devices it
may drive, and those are refused unless a standing authorization already
covers them. So this cannot run anything by itself.

## What the plan-proposing one concludes

The same first three rules, then a chain written for one beamline: a clean
execution there is answered with a scan, the move of what it wrote to the
computing facility, the processing of it there, and the move of the result
back, put forward together.

```
    the execution ran at another beamline                 ->  Abstain
    a step that did not finish                            ->  Refer
    it ended on a process or its move back, an objective  ->  Stop
    it ended on a process or its move back, no objective  ->  Abstain
    not exactly one active operation under each name      ->  Refer
    a pursuit asked and grants no compute place to use    ->  Refer
    otherwise                                             ->  Propose the plan
```

```
    collect  config smoke-19bm               at 19-bm    output data/runs/<id>/
    move     path data/runs/<id>/            from 19-bm  to alcf
    process  config tomocupy-19bm            at alcf     input data/runs/<id>/
                                                         output analysis/runs/<id>_rec/
    move     path analysis/runs/<id>_rec/    from alcf   to 19-bm
```

That plan is for a question no pursuit put. When a pursuit asked, the plan
processes at the first compute place the pursuit grants that it may also
move data to, or at the beamline's own place with no move at all, and a
pursuit granting no such place is referred. Where a deployment can process
is a fact of its host, carried by the pursuit, and never written here.

The beamline's place is rooted at the experiment's folder, where the scans
and the reconstructions sit in two folders beside each other, so the scan is
written under one and the processing under the other. A move keeps a path
the same at both ends, which is why the processing writes at the computing
place under the name its result is to have at home.

The id is that of the execution the question was about, and every path is
placed before the first step runs, because the procedure a plan becomes has
nowhere to carry a value from one step to the next. A step finished when it
is done, or when its run was left going elsewhere and the engine has since
said it completed, which is the reading a conductor makes before walking on.

It reads its own plan back when the question about that plan's execution
comes. Which operation a step ran is read off the record by name, retired
ones included, so a process cited by an id since redefined still ends the
chain. Outcomes decide the stop and datasets are only reported: custody
records what a process wrote by looking about once a minute, and the
question is asked within moments of an execution closing, so the answer
says whether the output is listed yet and stops either way.

The processing is handed the scan's folder, because the file in it is the
detector's to name and is not known before the scan. A processing that
takes only a file breaks there, and the first rule refers that.

### After a failure

A broken step is not always referred. When a pursuit asked the question
and the conductor named what kind of failure broke the step, the chain
tries what the pursuit grants first:

```
    no pursuit asked, or the cause names no kind    ->  Refer, as before
    access refused                                  ->  Refer, access-refused
    a third failure of one kind in this pursuit     ->  Refer, out-of-tries
    no granted compute place left untried           ->  Refer, place-unavailable
    beam lost                                       ->  Propose the plan again, beam-lost
    input unusable                                  ->  Propose the plan again
    a place unavailable, no scan taken yet          ->  Refer, place-unavailable
    the move back found its destination unavailable ->  Propose that move again
    a place unavailable                             ->  Propose the scan onward
```

The word after each is the grounds the answer carries. A scan that lost
beam, and unusable input, are both scanned again into a fresh folder: the
first because its frames hold nothing worth processing, the second
because what made the input has to run again. An unavailable place is replaced by the
next compute place the pursuit grants that it has not already found
unavailable, and the scan already taken is moved there, processed and the
result moved back, or processed where it is when that place is the
beamline's own. A move back that failed is tried alone, because what it
carries is already processed, and does not rule the beamline out as a
place to process. The kinds are
read from the conductor's class names, spelled in the kinds module beside this one, which a check
in the development tree compares with the conductor's own table.

The beamline, places, operations, setups and parameter names are literals,
and a check in the development tree that holds the facility's descriptors
compares each with the descriptor it copies. That check cannot live here,
for the reason `outcomes.py` gives for its own.

## Why it is here and not in the package

The package has three places a module can sit and this fits none of them.
`thinker.adapters` is one module per thing being spoken to, and a table of
rules speaks to nothing. The core is what a case is and what a conclusion
is, and is deliberately the part that holds no opinion about which
conclusion to reach. Putting a decider in either would be claiming it
belongs there.

So it ships beside the code rather than inside it, which is also what it
is: a deployment artifact, the simplest possible instance of the thing a
site writes.

## Why it is here and not in the tree that holds the other projects

Because this repository has to run on its own. A thinker whose only
runnable thinking lived in a sibling directory would ship something that
cannot be started from its own checkout, and the first person to find out
would be whoever installed it.

## What it is for, beyond starting

It is the baseline anything else is measured against. A profile with a
model behind it is better or worse than something, and without this there
is nothing to be better than.

## What the gateway profile does differently

It is handed the record and asked what to do next, where the ladder knows
one parameter and one ceiling. It is the thing the ladder exists to be
measured against.

**It does not ask the model whether the run went wrong.** The record holds
two claims about how each step ended and `outcomes` already reads them, so
that is a lookup, not a judgement.

**Nor whether a failure is worth trying again after.** It decides that the
way the chain does, from the same kinds module and the same number of
tries, so the two cannot treat one pursuit differently. A failure with no
pursuit behind it, a cause that names no kind, refused access and a third
failure of one kind are all referred before a prompt is built, so a
gateway that is down or misconfigured cannot turn any of them into a
request for more. Any other named kind inside a pursuit is asked about,
and whatever comes back carries that kind as its grounds, chosen in code
rather than taken from the model.

**It shows the model the pursuit.** Its goal, the places and compute places
it grants, its budget and what it has spent, and every earlier round with
the steps that round observed. Each broken step is shown with the kind its
cause names. The schema of every operation an execution here ran is shown,
and an answer may propose a plan of several runs naming any of them; one
naming an operation nothing here ran is not an answer. Whether a plan's
places are ones the pursuit grants is the keeper's to check, and it checks
when the round closes.

**It shows the model what a run was given, not only what it asked for.** A
run that names a setup asks for a name and perhaps an override, and went
out with the revision it was pinned to with that override written over it.
Each such step reaches the prompt with both, so a model weighing what to
change can see the value it would be changing. A step pinned to no revision
is shown as that, in words, and never as its override alone.

**It believes only a parse, and that is a safety mechanism rather than
tidiness.** The gateway reports failures the way it reports answers. Both
of these came back as HTTP 200 with a body in the ordinary shape:

```
    an unauthorized username   role assistant, with usage and a stop
                               reason, content reading ACCESS DENIED
    a wrongly built request    the complaint sitting in the field an
                               answer would have been in
```

Neither is distinguishable from an answer by status, and the first is not
distinguishable by shape. Believing either writes a conclusion onto an
inquiry that nothing concluded. So the answer has to be exactly one JSON
object carrying one of four known words, and everything else raises, which
stops the thinking without writing anything. Both bodies above are
fixtures in the suite.

**Its settings come from a file the unit points at**, not from the
thinker's configuration, which holds what a thinker is rather than what a
model is. Write `~/.config/cora/thinking.env` and the installer picks it
up, the way a beamline's EPICS addressing is picked up next door:

```sh
CORA_ARGO_URL=<argo-gateway-url>
CORA_ARGO_USER=<argo-service-account>
CORA_ARGO_MODEL=gpt4o
```

The keeper token is not among them. The unit is world readable in a shared
home; the token is at mode 600 in the configuration, and what the unit
passes is the path to it.
