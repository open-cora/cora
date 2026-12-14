# Running one

This page is for whoever installs a conductor at a beamline and keeps it
running.

## What it needs

Network access to the record, and whatever talks to the hardware. Nothing else:
no database, no broker, no inbound port. It dials out and nothing ever dials in.

It runs at the beamline rather than in a data centre. The protocols that talk to
motors work on the local network only, so the process has to be where the
hardware is.

An engine is optional. Without one, every set still runs and each
run step is refused as it is reached, which is a real deployment rather
than a broken one: a beamline that only moves things needs no engine at all.

## Starting one

```sh
python -m conductor --config conductor.toml
```

It asks the record what work is waiting for its beamline, takes one job, walks
it, and asks again, for as long as it is left running. It is not a server and
listens on nothing.

## Configuring one

```toml
beamline = "2-bm"

[keeper]
base_url = "https://keeper.example"
token = "a-conductor-token"

[run]
profile = "beamline_2bm.startup:run"
routines = ["tomography_scan"]

[control]
writable = ["corasim2bmb:"]
```

Four settings. The run table is optional; the control table is optional only
in the sense that leaving it out is a decision, and the decision it makes is
that this conductor sets nothing.

**What this can run** is named in the run table whichever shape it takes, and
it leaves with every request for work, so the keeper withholds the executions
this conductor would only have to refuse. A deployment with no run table at
all says it runs nothing, and is offered the procedures that ask for nothing:
that is the same decision the empty control table makes, read from the other
seam.

**A scan server runs one routine**, `tomography_scan` or `collect`, because
it performs one kind of scan and the name only says which steps it takes. A
`tomography_scan` step carries its settings and the engine writes those. A
`collect` step names a setup instead, and the engine writes every setting of
the revision the record pinned it to, after asking the server whether it
would take each one. Switching a beamline from one to the other is that one
word, and from then on the record withholds work naming the other, so the
procedures that name it are retired in the same change rather than left to
wait.

**Where a scan lands** can be named by the step. A `collect` step carrying
`at` and `output` has its scan written into that place's folder, joined with
the output, and the run table says where each place sits on the host that
writes the scan's file:

```toml
[[run]]
prefix = "19bm:TomoScan:"
routines = ["collect"]
places = { "19-bm" = "/data/cora/" }
```

The folder is handed to the server before anything else is written, and the
server's own file plugin says whether it exists. A folder it says is missing
has the old path put back and the step refused, so a scan never starts
without somewhere to write. A server with no `places` refuses every step
that names one.

**What a process step reads** is a file or a folder in the place it names.
A folder is how a plan names a scan's data before the scan has named its
file, so it ends in a slash. What the folder has to hold is the compute
profile's to say, because only the compute host can see inside it. The
tomocupy profile reads one data file, so its folder has to hold exactly
one: a name ending in `.h5` directly inside it, with subfolders, dot files
and every other name passed over. It is counted there before anything
runs, and a step whose folder holds none or several ends broken, its
record naming what was found. The batch job profile hands the whole folder
to a program that reads every scan in it. Either way the output folder goes
beside the input folder: one that is the input folder, holds it or sits
inside it is turned down before anything is submitted.

**What a scan step may claim** is bounded by the station its server
belongs to. Before a step takes its claim, every name it claims is compared
with that station, and a step reaching outside it is declined with nothing
held and nothing driven. A claim is a lock in this conductor's own ledger
and not a fence on the server, so without the comparison a step claiming a
simulator, sent to a conductor pointed at the real station, would lock names
nobody serves and scan the station. That happened once, after a deployment
was repointed and its procedure was not.

The station is the prefix up to its first separator unless the run table
names it. That reading is rarely enough, because the motors a scan turns are
seldom served under the name its server is, so a station is usually written
out:

```toml
[[run]]
prefix = "19bm:TomoScan:"
routines = ["collect"]
station = ["19bm:", "19bmSoft:", "19bmHXP:"]
```

Each entry is a namespace and ends in its separator, since a bare word would
cover every name that happens to begin the same way. One entry has to hold the
prefix, or the conductor refuses to start. That is what keeps the list from
being left behind: repointing the prefix at a simulator without rewriting the
list stops the conductor at startup, rather than letting a procedure written
for the station run on the simulator, and the same holds in the other
direction. Writing a simulator's namespace into a station's list undoes it,
because the comparison is then told that the two are one place.

**Whether there was beam** is something a scan server does not say. A scan
taken while the ring had lost its beam ends like any other, names its file, and
holds frames of nothing. A run table can name the record that says how much
beam there is and the least it counts as beam:

```toml
[[run]]
prefix = "19bm:TomoScan:"
routines = ["collect"]
beam = { record = "<the ring current record>", floor = 10 }
```

The floor is in the record's own unit and has to be above zero. A scan is not
started below it, and nothing is written. While a scan runs, the record is
watched, and a scan during which it fell below the floor fails as beam lost
once it ends, even if the beam came back before the end. The step's cause then
names the kind, so whatever decides the next step takes the same scan again
rather than processing an empty one. A scan still running when the conductor
stops waiting is handed over, and a loss after that is not seen. Leaving the
table out starts every scan without asking.

**The beamline** is set here rather than worked out from the token. Asking what
is waiting at a beamline is a question anybody may ask, and a token is who you
are. Tying them together would mean an operator could not ask what 7-BM is
waiting on without holding 7-BM's identity, and one wrong grant would become a
conductor driving hardware at the far end of the building.

**What may be written** is named here and nowhere else. A step arrives from
the keeper carrying a record name, and without this table there is nothing
between that name and the control system. An entry is either a record, which
permits that record alone, or a prefix ending in a separator, which permits
everything beneath it. `corasim2bmb:m1` and `corasim2bmb:m10` are two motors,
so the first does not permit the second.

**Something has to serve what is in the list.** At a beamline being wired up
rather than driven, that is `infra/sim/install-motors.sh`, which serves three
motors under a prefix of this system's own and is a separate service from the
scan simulator beside it. A conductor permitted to write to a prefix nothing
answers to breaks every set on a connection timeout, which reads as a
configuration problem and is an absent IOC.

**Leaving the table out permits nothing, rather than everything.** A
conductor with no control table walks its sets and breaks on the first one.
That is deliberate: a file that forgot to say what may be written looks
exactly like one at a beamline with nothing to write, and reading both as
permission is how a deployment meant for a simulator ends up able to move a
motor somebody is using. A walk stops at the step it refused, so the record
shows which record was named and how far the procedure got.

This is not access control. It binds this process and nothing else; anything
else that can reach the control system can still write, and the thing that
would refuse a write at the far end is that system's own access security.
What it prevents is this conductor carrying out an instruction to move
something it was never deployed to move.

**The run profile** names something importable that hands back a ready
engine. It is a dotted path rather than a block of settings because an engine
of that kind is an object with state and subscriptions, which a text file
cannot hold. Its routine names are not: they are strings, they sit in the
file beside the profile, and they are what leaves with every request for
work. Nothing can check them against what the built engine holds, because
the builder is the deployment's and runs later, so a disagreement shows up
as that engine refusing a routine and naming what it does have. Leave the
whole section out at a beamline with no engine.

The conductor never builds an engine of its own. Where one exists, the
deployment hands it over. That is what lets the same program run at a beamline
with no engine, a beamline with a bare one, and a beamline with a managed queue,
changing only what sits behind one seam.

**A conductor registers no datasets, and there is nothing to configure.** It
reports how each step of its own walk ended and nothing about where the data
those steps produced is kept. Recording that is the job of whatever watches
the engine, at every beamline rather than at some of them, because reading an
address needs no claim and no walk.

A conductor used to do it where its engine answered with a location. The
argument for taking it out is in [Conducting](conducting.md): at the one kind
of engine that made it easy, the watcher reads the same value from the same
place, so a beamline running both registered the address twice.

## Stopping one

A stop lands between jobs rather than inside one, so a polite shutdown can take
as long as the scan in progress. That is the right trade: the alternative is
abandoning a step halfway.

Killing it harder leaves the hardware wherever the last step put it. That is
measured rather than feared. A driver was killed mid-move and the motor
travelled to its target with nothing alive that had asked for it, and no stop
message was ever sent. A hard kill offers nothing to hang cleanup on.

So if something must stop when its driver is abandoned, that needs a watchdog
next to the hardware. It is not this, and it is not the record either. What a
killed walk does leave behind is its record: every step that finished before the
process died is already filed, because outcomes go out as they happen.

## What it leaves behind when things go wrong

```
   a step is refused        something else holds the hardware it names.
                            the record says which job holds it.

   a step breaks            the seam raised. one line of text goes on the
                            record, and the walk stops there.

   later steps              reported as skipped, so the record shows the
                            whole job and where it stopped.

   a step's work outlives   the step is reported handed off and the job is
   its bound                parked, with the later steps unreported. it is
                            taken back from the step after once the work is
                            reported finished, and closed with the rest
                            skipped if the work failed.

   the process dies         the steps that finished are on the record. the
                            job stays open, because nothing closed it.
```

## Running the tests

```sh
uv sync --all-extras
uv run pytest -q
uv run ruff check src tests typings && uv run ruff format --check src tests typings
uv run pyright src tests
```

The suite starts a simulated control system and talks to it over a real socket,
so it takes about ninety seconds and needs no beamline. Tests that need it carry
the `channel_access` marker, and each is handed both motors unlatched, at zero
and at rest first. `make test-core` skips the ones that drive motion.

Homing between tests goes through the adapter rather than through a bare write,
and that is not tidiness. A bare write returns while the motor is still
travelling, so every test used to inherit a motor still drifting back from the
one before it. One test passed for months on that residual motion and failed
eight times out of eight when run alone.
