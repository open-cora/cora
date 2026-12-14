# Running one

This page is for whoever installs a reporter beside an engine, or a poller
wherever handed-off work can be asked after.

## Two ways, and the same code either way

**Beside the engine, reading its published stream.** The engine publishes to a
proxy, this connects to the other side of it, and the two know nothing about
each other beyond an address.

```
   engine  ---->  proxy  ---->  python -m reporter --subscribe  ---->  record
                    |
                    +---->  whatever else wants the messages
```

Preferred wherever there is a proxy. It survives the engine restarting, it lets
more than one thing read the stream, and a bug in the reporter cannot take a
scan down.

**Inside the engine's process.** The relay's submit is already the callback a
subscription wants, so there is nothing to build:

```python
from pathlib import Path
import httpx
from reporter import Relay, Session, load
from reporter.adapters.bluesky_documents import documents_into
from reporter.adapters.http_keeper import HttpReporting

config = load(Path("reporter.toml"))
http = httpx.Client(timeout=10)
session = Session(HttpReporting(http, config.base_url, config.token))
relay = Relay(documents_into(session), print)
relay.start()

RE.subscribe(relay.submit)
```

That is the whole integration. Two lines name something outside: one picks the
engine whose documents these are, the other picks how the record is reached.
Everything between them is a session that knows neither. Submitting queues and
returns in microseconds and a worker thread does the talking, so a scan never
waits on the network even though this is running inside it.

The session above records runs and says nothing about data, because it was
given no `Filing` and no `Locating`. Adding the dataset leg means building
both from the `[store]` table and passing them, which is what `__main__` does:

```python
from reporter.adapters.http_keeper import HttpFiling
from reporter.adapters.http_store import HttpLocating

store = config.store
session = Session(
    HttpReporting(http, config.base_url, config.token),
    HttpFiling(http, config.base_url, config.token, config.external_ref_scheme),
    HttpLocating(http, store.base_url, store.root),
)
```

Saying what is inside the data as well as where it is takes two more, and
they go on together: a reader with nowhere to send what it found records
nothing, and a sender with nothing to send never sends. A `Session` given
one without the other refuses to be built, because half the pair is the
quietest way to be misconfigured: the reader is never called, no outcome
carries a reason, and the deployment reads as one that was never asked to
describe anything. The reader needs a format library, so it is an extra and
the key that turns it on is optional.

```python
from reporter.adapters.dxchange_hdf5 import DxchangeHdf5Describing
from reporter.adapters.http_keeper import HttpCataloguing

session = Session(
    HttpReporting(http, config.base_url, config.token),
    HttpFiling(http, config.base_url, config.token, config.external_ref_scheme),
    HttpLocating(http, store.base_url, store.root),
    DxchangeHdf5Describing(),
    HttpCataloguing(http, config.base_url, config.token, config.external_ref_scheme),
)
```

The description is asked for after the address is filed, and nothing it does
can cost that. A container nothing can open, a keeper that refuses the
description, a format library raising something nobody mapped: each leaves
the dataset recorded and puts the reason on the outcome, where the tally
prints it. A dataset nobody described is also visible in the record, so a
description missed is a thing to ask for again rather than a thing lost.

**Start the reporter before the engine, either way.** A publisher drops what it
sends while nothing is listening.

## A poller, for work that outlived its walk

Everything above is a feed: it is handed what an engine says, as the engine
says it. The same program runs a second kind of process, which asks instead.
A transfer or a reconstruction can outlast the walk that started it, so the
driver records the far side's name for the work and parks the execution. A
poller asks that far side how the work turned out and reports the ending,
and that ending is what the keeper reads a parked execution as ready from.

```sh
uv run python -m reporter --config reporter.toml --watch globus-transfer --watch globus-compute
uv run python -m reporter --config reporter.toml --watch tomoscan --beamline 19-bm
```

**`--watch`** names a service to ask, and repeats: `globus-transfer`,
`globus-compute`, `tomoscan` or `iri`. Each is asked only about the
references it recognises: a Globus task by its id, a scan or a batch job
by the word its reference begins with. A host can rarely reach them all,
because asking a scan server needs Channel Access to a beamline subnet and
asking Globus or a facility's IRI API needs egress to the internet, so a
deployment that hands off both kinds of work runs a poller for each.

`iri` follows a batch job submitted through a facility's IRI API. It reads
the API's base from `CORA_IRI_API`, version 2 included, and its token from
the facility's token store under the name `iri`. A job the facility calls
completed whose program exited non-zero is reported as failed. One that
stopped with work left, by exit 75 from its done marker or -29 from its
walltime, is failed with a reason beginning `unfinished`.

**`--beamline`** narrows a poller to one beamline's executions, and without
it a poller accounts for every one its token can read. **`--pause`** is the
seconds between passes, sixty by default. **`--arrivals`** also records, in
custody, where each finished collect's scan landed, the dataset each
finished process wrote and where each finished move's data arrived,
registering against the move any path it carried that custody has never
held anything at, which the keeper has to grant this principal first. All three are refused
without `--watch`.

A feed and a poller are never one process, and the two together are
refused. They write the same account to the same keeper as the same
principal, so they share a configuration file. They fail differently: a
feed that is down loses what its engine said meanwhile, a poller that is
down catches up when it comes back, and nothing a poller does should be able
to take a feed down with it.

A poller learns what it is owed from the keeper's own event log, which it
reads from the beginning as it starts and onward from there on every pass.
So the keeper's policy has to grant its principal `ReadEventLog`. Without
it the process stops as it starts, naming that grant, rather than running
a loop whose every pass would fail. The log cannot be narrowed to one
beamline, so `--beamline` is applied as it is read.

Each needs only its own libraries. Asking Globus needs `--extra watch` and
asking a scan server needs `--extra epics`, so a host asking only Globus
starts without a control-system library, and a feed starts without the
Globus SDKs. A missing one stops the process at startup, naming the extra
to sync.

## The stream must not be pickle

A publisher serializes with pickle unless told otherwise, and a subscriber that
went along with that would run whatever code reached the port. So build the
publisher to match:

```python
import msgpack
from bluesky.callbacks.zmq import Publisher

RE.subscribe(Publisher("127.0.0.1:5567", serializer=msgpack.dumps))
```

A frame the reporter cannot read stops the run rather than being skipped, with
one line naming the cause and a non-zero exit. Every frame on a stream is
encoded the same way, so one unreadable frame means all of them, and carrying on
would drop every run on that stream while looking like a reporter that was
working.

## Configuring one

```toml
[keeper]
base_url = "https://keeper.example"
token = "..."

[dataset]
external_ref_scheme = "tiled-node-path"

[store]
base_url = "https://store.example"
root = "raw"
```

Two settings and two optional sections, one per capability.

**`[dataset]` switches filing on.** Leave it out and the reporter records runs
and says nothing about data. **`[store]` switches locating on.** Leave that out
and the reporter files the address its engine already reported and asks nobody,
which is the whole configuration a TomoScan beamline needs:

```toml
[keeper]
base_url = "https://keeper.example"
token = "..."

[dataset]
external_ref_scheme = "posix-file"
```

A store with no dataset section is the one pairing refused at load, because
finding where a run went and having no vocabulary to file it in is a job the
reporter could only half finish.

**`[places]` gives a filed scan a place address as well.** Each entry names a
place and its folder on this host. A filed address strictly inside one is also
recorded at that place, as `place:path`, which is the form a move names data
in, so a later move of the scan's folder is recorded as an arrival:

```toml
[places]
"19-bm" = "/data/cora/"
```

The filed address stays as it was, so describing the file is unchanged. The
deepest folder wins where places nest, and a places section with no dataset
section is refused, because nothing would be filed to give a place to.

A scan whose collect step named a place needs none of this. A poller run
with `--arrivals` reads the step's place and folder from the record once it
finishes and gives the scan its place address from them and the name of the
file it was filed at, so `[places]` is for scans whose step names no place.
Where a feed keeps `[places]` as well, each folder in it has to be the one
the conductor writes into for that place, or a scan can gain a second place
address that no step names.

**`root` is where the writer points.** It is configuration because it cannot be
discovered: a search does not descend, so a reporter cannot find a run by id
without already knowing where to look. A wrong root finds nothing rather than
finding the wrong thing, which is the better failure.

**`external_ref_scheme`** names the vocabulary the addresses this reporter files
belong to. It sat on the store section while every address came from a store. An
engine that answers with a path supplies its own, so the vocabulary is the
reporter's to declare and the store is a separate question.

There is no token for the store. Nothing has needed one, and adding the field
before something asks would be inventing an authentication scheme on a store's
behalf.

**Everything is checked at startup.** A base URL that is not one, a blank token,
a store section that is present and wrong: all refuse to start rather than
failing on the first scan of the day. A configured store is also reached for once
before the first message moves, because a reporter that files every report and
quietly saves no data is worse than one that will not start.

A file with an old `[plans]` section still in it loads. Nothing reads it, and
refusing it would turn an upgrade into an outage over a setting that does
nothing.

## Watching it work

Stopping the process prints a tally of what it did, counted by outcome:
`Relayed`, `Kept`, `Unchanged`, `Skipped` and `Held`. Stopping drains
whatever the queue is still holding before the process goes, whether that is
a polite stop or an interrupt.

Replaying the captured recording needs no beamline at all:

```sh
uv run python -m reporter --config reporter.toml --replay tests/documents.json
```

```
  Skipped      29
```

Every document in that recording was a scan somebody ran by hand, so none of
them carries the ids a dispatch writes and there is no record to attach any
of it to. The keeper is not contacted at all, which is why the command above
exits 0 even with nothing listening at the configured address. A tally of
nothing but `Skipped` against a live stream means the same thing: whatever is
publishing was not dispatched by the keeper.

`Held` is the line worth watching. It is printed as it happens rather than at
the end, because a process that reports it on shutdown reports it to nobody,
and it is the only outcome that makes the exit status non-zero.

A poller prints no tally. It says what it is accounting for as it starts,
then a line for each pass that found something to ask about and each piece
of work it settled, and `pass failed` for a pass that could not finish. A
failed pass is not the end of it: the next pass, a minute later, asks again.

## Running the tests

```sh
uv sync
uv run pytest -q
uv run ruff check src tests typings && uv run ruff format --check src tests typings
uv run pyright src tests
```

No beamline, no engine and no store required: the suite runs against two
recordings captured from the real things. See
[Architecture](architecture.md#how-this-is-checked-without-a-beamline).
