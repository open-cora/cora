# Architecture

*How this package is put together, the one split everything else follows from,
and how any of it is checked without a beamline.*

[Reporting](reporting.md) says what a reporter does, in no code at all. This
page is the same thing with the names on it, for somebody about to change one.

## The rule

**The core knows no adapter, and an adapter knows one outside system.**

Eight modules import the standard library and each other: `seams`, `intents`,
`outcomes`, `session`, `relay`, `watching`, `placing` and `watcher`. Everything
that knows an engine's grammar, a store's API or the record's HTTP lives under
`reporter/adapters/`, and one module names both sides.

The last three are the newest and are core on the same terms as the rest.
`watching` finishes the record of work that outlived the walk which
started it: a transfer or a reconstruction the driver stopped waiting for,
whose far side still knows how it turned out. It names two capabilities
and no service: `Tracking` asks the record what it is still owed an
account of, and `Watching` asks whoever holds one piece of work how it
turned out. Both are answered by adapters, like everything else.

The driver parks an execution at such a step rather than ending it, and
the ending this reports is what the keeper reads a parked execution as
ready from. So `Tracking` has to find every handoff still owed an ending,
however old, or a parked walk waits for good. Its adapter follows the
keeper's own log from the first event rather than listing executions:
the log holds every handoff and every ending in the order they were
committed, a pass reads only what is new, and nothing has to be kept on
disk, because a start replays it.

`placing` records where finished work left data. A collect writes its
scan into a folder inside a place and a feed files the scan at the path
its engine reported, so the scan's place address is the step's folder and
the name of the file it was filed at, read from the plan rather than from
any setting here. A move carries whatever sits under a path in one place
to the same path in another, so every dataset custody holds under that
path gains the same path at the place the move reached. When custody
holds nothing under the path, the data enters custody at the move: a
dataset recorded against the move's own step at the place it was moved
from, which then arrives like any other, unless a finished collect's scan
in that folder is still unfiled, when the move waits for the feed to file
it. Holding nothing is read from custody's listing, which forgets an
address once it is withdrawn, so the log is read too: a move of a path
custody held data at once, at either end, enters nothing, because its
files are gone rather than unfiled. A process writes
into an output folder inside the place it ran at, so that folder becomes
a dataset of its own, recorded against the step, and a later move of it
is an arrival like any other. It names one capability, `Placing`, which
asks custody which datasets sit under a path or were filed against a
step, records where a scan landed or a dataset arrived, and registers
what a process wrote or a move brought in, and it holds the rules for where a scan landed and
what a move carried. The watcher runs it when told to, finding finished
collects, moves and processes through `Tracking`, scans and outputs
first, so a move in the same pass carries what the step before it wrote.

`watcher` is that loop: pass after pass until it is told to stop, asking
after every handover the record is still owed and, when asked, placing what
finished. It is core because it is handed everything it talks to. `__main__`
builds the record, the far sides and custody for it, as it builds the
session and the relay for a feed, so one program runs either kind of process
and the choosing happens in one module. They are two processes rather than
one because they fail differently: a feed that is down loses what its engine
said meanwhile, and a poller that is down catches up when it comes back.

`tests/test_the_core_names_no_seam.py` holds that, and pins the membership on
both sides: `EXPECTED_CORE_MODULES` is eight and `EXPECTED_ADAPTERS` is eleven, so
neither list can quietly stop being the list. It also refuses an engine
library, a transport library or a store library imported anywhere above the
adapters.

## The pieces

```
   the core: eight modules, the standard library, and each other
   ---------------------------------------------------------------------
   seams.py                      intents.py           outcomes.py
     Delivering   what arrives     ReportStepRun        Relayed   Kept
     Reporting    file a report    RegisterDataset      Unchanged
     Filing       file a dataset   Ignored              Skipped   Held
     Cataloguing  file a manifest  Unmappable
     Locating     ask a store
     Describing   ask a container

              \                      |                     /
               +-------> session.py <+--------------------+
               |           one intent at a time, and what
               |           to do with a no
               |
               +-------> relay.py
                           a queue and a worker thread

   watching.py                   placing.py
     Tracking     what is owed     Placing      where data went
     Watching     how work ended

              \                    /
               +-----> watcher.py
                         pass after pass, until it is stopped

   the adapters: one outside system each, eleven of them
   ---------------------------------------------------------------------
   knows one engine's grammar   knows the record, the store, or a format
   --------------------------   ----------------------------------------
   bluesky_documents.py         http_keeper.py    Reporting, Filing,
   tomoscan_records.py                            Cataloguing, Tracking,
   zmq_subscription.py                            Placing
   capture_replay.py            http_store.py     Locating
                                dxchange_hdf5.py  Describing

   knows a service holding work this system handed over
   ---------------------------------------------------------------------
   globus_transfer_tasks.py     how a move turned out        Watching
   globus_compute_tasks.py      how a reconstruction did     Watching
   tomoscan_scans.py            how a long scan turned out   Watching
   iri_jobs.py                  how a batch job turned out   Watching

   in between
   ---------------------------------------------------------------------
   config.py      the settings
   __main__.py    the only module that names both columns, for a feed
                  or for a poller
```

A second engine is a sibling file in the left column and nothing else. It
reuses `intents`, `session`, `outcomes` and the whole right column unchanged,
which is what makes supporting one a translation rather than a rewrite.

**The split was found, not designed.** It came out of driving a second engine
whose stream has no documents in it at all, and discovering that the only thing
coupling the right column to the left was a function signature.

## One delivery, in code

```
   a source hands over a Delivery          (name, payload)
     from_subscription(...)   a live engine over its socket
     from_tomoscan(prefix)    a scan server, polled over its records
     from_capture(path)       a recording, which is how this is tested

   Relay.submit(name, payload)
     queues and returns in microseconds, so the engine's own thread
     never waits on a network; a worker thread does the talking
         |
         v
   a Handle, built by the engine's own adapter
     documents_into(session)  one engine's grammar -> Intent
     records_into(session)    another engine's    -> Intent
         |
         |   ReportStepRun    -> Session reports it
         |   RegisterDataset  -> Session asks Locating, then files
         |   Ignored          -> nothing is sent
         |   Unmappable       -> nothing is sent, loudly
         v
   Session acts on one intent
     Reporting.record(intent)                        into Execution
     Locating.locate(ref) then Filing.record(intent) into Custody
     Describing.describe(address) then Cataloguing.record(...)
         |
         v
   an Outcome:  Relayed | Kept | Unchanged | Skipped | Held
```

**Translation lives in the adapter, not in the core.** A start, a descriptor,
an event and a stop are one engine's grammar, and the two-hop lookup between
them is that grammar's problem. What crosses into the core is an `Intent`,
which no engine's vocabulary reaches.

**An adapter can be pure, and one is.** `bluesky_documents` has no network, no
clock and no configuration: documents in, intents out. It is filed as an
adapter because of what it knows rather than what it touches, and that is the
rule for the directory. It is also what lets every result obtained by driving a
real engine be re-asserted against the captured file with no engine and no
keeper running.

## What each decision cost

**The store is neither half, and sits between them.** The direction is why: an
engine pushes, so its translator is called from above the session, and a store
is asked, so its lookup is called from inside the session, below it. What the
session names is a capability, so a different store is swapped in at the
entrypoint.

**The dataset leg switches off by an absence, not a flag.** A deployment with
no store has no `Filing` and no `Locating`, and `Session` reads the two
absences as this reporter not doing that. It used to read a configuration table
instead, and ask it again at each of the three places the answer mattered.
There is nothing left to disagree with itself: a session that cannot file was
not given the capability, and the pair is built together or not at all.

**Three kinds of failure and no status codes.** An adapter raises
`UnavailableError`, `RefusedError` or `DisagreedError`, and nothing else. Those
are the only distinctions anything above needs, and a status code reaching the
core would be the record's wire format leaking into a module that must not know
there is a wire.

**The queue takes a callable, not a session.** `Relay` is handed a `Handle`,
because a queue and a retry policy are the same whatever is behind them.

**One path, with the verb in the body.** Every report goes to one address, with
which kind of report it is in the body. That is the record's choice made for
this caller: a reporter turns each delivery into whichever kind it is, so an
address per kind would make it build a URL by lookup.

## How this is checked without a beamline

Two recordings, both captured from the real thing rather than imagined here.

```
   scripts/collect_documents.py  ---->  tests/documents.json
   scripts/collect_nodes.py      ---->  tests/nodes.json
```

The first is output from a real engine driven through seven scenarios: every
ending, both interruptions, a plan that raises, and one with real arguments.
The second is a real store, written by the writer a deployment would use, then
interrogated from outside the way this package has to.

Neither is written by hand, and the collectors live outside every lane because
they import an engine and a store this package does not depend on. Both are
re-recordable with `make refresh-captures`.

Re-running one overwrites it, which is deliberate and is the closest thing here
to a test of the real thing. Ids and times change every run, so the diff is
mostly noise. What to read is whether the suite still passes: the checks are
written against the structural claims, so an engine or a store that changed one
turns a test red with a message naming it, and that message is the finding.

## What is deliberately not here

**No engine library.** The wire is a prefix, a message name and a packed
payload separated by single spaces, which is the whole protocol. Reading it
through the engine's own package would drag the engine in as a dependency of
the thing whose claim is that it is not the engine.

**No interpretation.** Nothing opens a payload to see what it means.

**No durability.** Deliveries live in the queue and nowhere else. What that
costs is stated in the README's list of what is missing rather than hidden.

**No memory of a run.** `Session` used to hold a map from an engine's own
reference to the record the keeper held for it. The two ids now arrive in the
engine's own metadata on the opening message, so there is nothing to remember
and nothing to look up.
