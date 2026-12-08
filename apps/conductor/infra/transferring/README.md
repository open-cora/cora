# The mover this repository ships

`run.profile` names something importable that hands back an engine seam.
`conductor.adapters.globus_move` declares what it needs of a transfer
service and imports nothing, so a deployment that moves data has to point
that setting at something which does.

One, and it is not the only possible one: a facility that moves data
another way writes its own and points `PROFILE_PATH` and `run.profile` at
that instead.

| profile | reaches | what it is for |
| --- | --- | --- |
| `transfers:mover` | Globus Transfer | moving data between named places, along the routes a deployment installed |

## Places, routes and a path

A **place** is a name the facility gives somewhere data can be: a
beamline's published data, a computing facility's staging area. The move
operation's schema in the facility register lists the names, so a
procedure can only write one that exists. What a name leads to, a
collection and a root folder on it, is set here and nowhere a procedure
can reach.

A **route** is one move this conductor may make, from one place to
another. Nothing else moves, whatever a step asks for.

A step is `move` with three parameters:

```toml
parameters = { path = "2026-2/sample_0004.h5", from = "19-bm", to = "alcf" }
```

`path` is where the data sits inside the place it leaves, relative to that
place's root, and it lands at the same relative path inside the place it
reaches. So one path names the data at every stop of a chain, and a chain
of any length is the same operation at each hop with only `from` and `to`
changing. A path ending in a slash is a folder and everything under it. A
path that starts with a slash, or has an empty, "." or ".." segment, is
refused before anything is submitted, because a place's root is the bound
on what a step can reach.

```toml
[[run]]
profile = "transfers:mover"
routines = ["move"]
```

## A file the destination already holds

Every task goes out at Transfer's checksum sync level, so a file already
at the destination with the same contents is skipped and one whose
contents differ is replaced. Without a sync level Transfer rewrites every
file whatever is there, and a move re-dispatched for the same scan would
rewrite raw data something else is reading.

Checksum and not the other three. Exists keeps whatever is there, so a
partial copy is never repaired. Size calls two files of one length the
same. Mtime compares modification times this profile does not preserve,
so every copy is newer than its source and a changed source is never
sent. A checksum reads both ends of a file that is already there and
costs nothing for one that is not.

Every file that is sent is verified by checksum once it lands and sent
again if the ends differ. Transfer does that only when asked, and the
first move at a beamline went out unasked and unverified. It is a second
read of every file, real time for a raw scan of hundreds of gigabytes,
and paid because a corrupt copy in a raw data folder reads as data.

A step cannot change either, and neither can a place or a route. A replaced
file and a first arrival are both counted as transferred, and the task the
step's reference names is where to read which happened.

## Why one engine serves every direction

A step may name no collection, which is the whole of why a procedure
cannot move a beamline's data somewhere it was not sent. The engines this
replaced kept that rule by being built with one source and one
destination collection, so each moved files one way, a round trip was two
engines answering to two operations, and every further hop would have
been another.

The mover keeps the rule and drops the price. Its routes are the pairs,
installed by the deployment, and one engine holds every one of them, so a
round trip is two steps of one operation rather than two operations.

## Why it is here and not in the package

Three of the four beamlines this system serves will never move a byte
through Globus, and two libraries and a token store is a great deal to
install at all of them so that one can. The adapter stays dependency
free and this carries the dependency, which is the same split the
thinker draws between its seam and `infra/thinking`.

## What the unit has to set

| variable | holds |
| --- | --- |
| `CORA_MOVE_PLACES` | each place this conductor knows, as name=collection:root, separated by spaces |
| `CORA_MOVE_ROUTES` | each move it may make, as from>to, separated by spaces |
| `CORA_MOVE_ROUTINE` | the routine name, when it is not `move` |
| `CORA_MOVE_SETTLE_SECONDS` | how long a walk waits before handing off |

```sh
CORA_MOVE_PLACES=19-bm=<collection id>:/ alcf=<collection id>:/<staging folder>
CORA_MOVE_ROUTES=19-bm>alcf alcf>19-bm
```

The first two have no defaults. A place name is lowercase letters, digits
and hyphens, and a root is an absolute path on its collection. A missing
setting, a route naming a place that is not listed, or a route that
leaves and arrives at one place stops the engine being built, which
happens at startup, so a deployment that wrote one wrong finds out before
a procedure reaches a move rather than during one.

None of them is a credential. `alcf_tokens` reads the facility's token
store, and the account the conductor runs as is the account that store
belongs to, which is the part of this that is arranged outside any file
here.

## A fault that waiting will not cure

Transfer retries everything until a task's deadline, which is a day
after it was asked for, and it retries a missing file exactly as
patiently as a busy endpoint. Measured: a transfer whose source does
not exist sits in `ACTIVE` for the full day, accumulating faults, with
the reason only in `nice_status`.

An engine told only the status cannot tell that from a large file still
moving. Both run past the bound, both are handed off, and the record
never says which happened. So this profile reads `nice_status` too, and
reports a fault from the `HOPELESS` set as a failure with the reason
attached rather than waiting it out. Measured again afterwards: refused
in 34 seconds saying `FILE_NOT_FOUND after 1 attempts`, where before it
was handed off at 154 seconds saying nothing.

What is not in that set matters as much as what is. A failed
connection, a busy endpoint and a paused one are all states a transfer
recovers from, and calling them failures would turn a slow afternoon
into a procedure that refused.

Each fault in the set also names its kind, which is what the next round
of a plan acts on: a missing file is input that is not there, a refused
permission or a credential that does not work is access, and a
collection that does not exist, is full or answers with a certificate
for another name is a place that cannot take the data. A task the
service itself failed names the event it ended on in `fatal_error`, and
that code is read through the same set, so a code nobody has classified
fails with no kind.

A question the service does not answer, a dropped connection or an error
from the API, is not read as a failure at all. The adapter asks again,
waiting longer each time, and hands the task off by its id once its
bound runs out, so a network blip cannot lose a transfer that is still
moving.

**A task refused this way is still running at the service.** Nothing
here cancels it, for the reason the adapter gives: a walk's verdict is
a fact about this process rather than about the work. It stops at its
own deadline. A deployment that wants them reaped sooner does that from
outside, and should, because a task left retrying could still succeed
after the record said it failed.

## Placement follows the credential

This engine needs network egress to Globus and a token store, and nothing
else. It does not need Channel Access, so nothing pins it to a beamline,
and a deployment is free to run it wherever those two things are.

Where they are is a measured fact rather than a preference. The account
that has completed the consent flow is the one whose home holds the
tokens, and a host that reaches a beamline's detector is not necessarily
a host that reaches the internet.
