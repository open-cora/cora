# Deploying a reporter

One install per reporter process, supervised by `systemd --user`, with no root
and no system package. A process is a feed or a poller, and the installer puts
on the host whichever one it is given settings for.

```bash
BEAMLINE=7-bm PREFIX=corasim7bm:TomoScan: ./install.sh
BEAMLINE=19-bm INSTANCE=scans WATCH=tomoscan SCAN_PREFIX=19bm:TomoScan: ./install.sh
```

Re-running it deploys a new revision. It restarts the service it installs
rather than relying on `enable --now`, which is a no-op against something
already running and would leave a changed unit on disk that never reaches the
process. It restarts nothing else on the host.

## A feed and a poller

**A feed** reads one engine's records as they change and reports each scan
that ends. It has to run where those records answer, and what it misses while
it is down is gone for good. `PREFIX` installs one.

**A poller** asks the services holding handed-off work how that work turned
out: a transfer, a reconstruction, or a scan that outlasted its walk. It has
to run where those services answer, and when it is down it catches up on its
return. What it reports is also what lets a parked execution go on, so a
beamline whose plans hand off work needs one. `WATCH` installs one, naming
what it asks, space separated, from `globus-transfer`, `globus-compute`,
`tomoscan` and `iri`.

They are one program and never one process. Both write the same account to
the same keeper as the same principal, so they share a configuration file,
but they fail differently, and nothing a poller does should be able to take a
feed down with it. An install naming both is refused.

Asking a scan server needs Channel Access to a beamline subnet and asking
Globus needs egress to the internet, and at this facility no host has both.
So a beamline that hands off both kinds of work runs a poller beside its feed
for scans, and another wherever Globus is reachable and the token store is.

Three more settings shape a poller and are refused for a feed. `ARRIVALS=1`
also records, in custody, where each finished collect's scan landed, the
dataset each finished process wrote and where each finished move's data
arrived; it is off by default because it writes to custody, which the keeper
has to grant first. `PAUSE` is whole seconds between passes, sixty when
unset. `SCAN_PREFIX` names the scan server a
`tomoscan` poller must reach, which the installer checks and the service
never reads, because each reference carries its own prefix.

An `iri` poller reads the base of the facility's IRI API from `iri.env`
beside the configuration, a line `CORA_IRI_API=<base>` with the version
included, which the unit loads as an environment file. The address is a
host at the facility, so it lives there rather than in anything tracked,
and an install naming `iri` without that file, or without a stored `iri`
token, is refused before anything is written.

## Instances, and why two hosts cannot share a name

The unit is `cora-reporter.service`, and `INSTANCE=scans` names it
`cora-reporter-scans.service` instead. A host running two processes needs it,
and so does an account running processes on two hosts, because the unit
directory is one NFS directory every host of the account mounts. Two installs
under one name are not two services: the second overwrites the first and,
being pinned to its own host, stops the first from starting again. So the
installer refuses a name already pinned to another host rather than taking
it.

## What it needs first, and does not create

**A configuration file at `~/.config/cora/reporter-<beamline>.toml`, mode
600.** It carries the beamline's bearer token, and minting and distributing
those belongs to whoever runs the keeper. A script that could write this one
could write one for any beamline. The installer refuses to proceed if the
file is missing or readable by anyone else. A poller with no `BEAMLINE`,
accounting for every beamline, is pointed at its own with `CONFIG`.

A feed needs a `[dataset]` table as well as a `[keeper]` one, or it runs and
files nothing. That is the difference between a reporter watching a beamline
and a reporter that is installed at one.

`[dataset]` may also carry `describer`, which turns on saying what is inside
the data as well as where it is. It is off unless the key is there, because
there is one format adapter so far and most beamlines are not writing that
format yet.

**A CA bundle at `~/.config/cora/ca-bundle.crt`**, carrying the system
anchors plus the keeper's own CA. Pointing the client at the bare CA would
work and would also make the process distrust every other endpoint, which is
a surprise waiting for the first one.

**Lingering**, or the service stops the moment nobody is logged in. On these
hosts an account can enable it for itself with `loginctl enable-linger`,
needing no administrator, which is worth trying before filing a request.

**An `epics.env`**, only where a process cannot find its records by
broadcast. It is picked up automatically when present for a feed and a
`tomoscan` poller, and the preflight reads the records under it, so a wrong
address list fails the install rather than the experiment.

**A Globus token store**, for a poller asking Globus. The installer reads the
stored transfer credential before starting anything, and whoever owns the
store runs the login for the account.

**The event log, granted**, for any poller. It follows the keeper's own log
for the work it is owed an account of, so the keeper's policy has to grant
the beamline's principal `ReadEventLog`. A poller refused it stops as it
starts and says which grant to add, so the install fails on it rather than
running a poller that accounts for nothing.

## The virtualenv, and why the package looks empty without it

`reporter` declares no core dependencies on purpose: which engine a
deployment watches is a choice made at its entrypoint. So a plain `uv sync`
installs one package and the process will not start. Each process needs
`--extra service` for the HTTP client, a feed or a `tomoscan` poller needs
`--extra epics` for Channel Access, a poller asking Globus needs
`--extra watch`, and a configuration setting `dataset.describer` needs
`--extra describe-hdf5`.

`SYNC=1` works that out rather than being told. The virtualenv sits beside
the code in the shared home, so every reporter in the account runs from it,
and a sync is exact: syncing one process's extras would remove the others'.
So it reads every reporter unit in the account that runs from this
virtualenv, and the configuration each names, and installs what all of them
need. `EXTRAS` adds to that for anything it cannot see.

```bash
SYNC=1 BEAMLINE=7-bm PREFIX=corasim7bm:TomoScan: ./install.sh
```

That needs a package index. A beamline whose host cannot reach one builds
the virtualenv on a machine that can and shares it, which is what the shared
home is for. Each install still checks, on its own host, that its process
can import what it needs, so a virtualenv built on one host and unusable on
another is refused where it would fail.

## Which engine a feed watches

`--records` rather than `--subscribe`, because a TomoScan beamline publishes
no documents. The installer has no setting for a subscription, because no
deployment watches a RunEngine yet.

`PREFIX` is the record prefix of the scan server, not of the detector or the
motors. Ask a record which server answers for it with `cainfo` rather than
assuming the host you can see it from is the host that serves it.

## ConditionHost is not decoration

`systemd --user` reads units only from `$HOME`, and a beamline's `$HOME` is
NFS mounted by every machine at that beamline. Enabling a unit once from the
wrong shell starts a second copy on another machine.

A second copy is a milder fault than a second conductor, which is worth being
precise about rather than reassuring. Nothing is driven twice and no hardware
moves. Two feeds both see one scan end and both report it, two pollers both
resolve one handoff, and either way a second report of something already
reported is refused rather than believed. The damage is noise in the log
rather than a wrong record. The guard is there anyway, because noise nobody
can explain costs a morning.

## What the installer checks, and why active is not enough

A reporter that cannot see what it watches is not an error anybody notices.
A feed starts, polls a record that never answers, reports nothing, and looks
exactly like a beamline where nothing has run. A poller fails every pass
while looking like a facility with nothing outstanding. So what each will
read is asked first, through the virtualenv's own libraries and under the
EPICS environment the unit is about to be given, and silence stops the
install.

For a feed that is the scan records and the two keeper id records. The ids
are the pair that says which step a scan belonged to, and a feed without them
still runs and ignores every scan for looking hand-started, which is the same
silence by another route. A `tomoscan` poller reads whether the scan is over
and the same two ids, to tell its scan from the next one. A poller asking
Globus reads the stored credential.

Then the process is started and judged on what it does. A feed has to stay up
without restarting. A poller has to say, in its journal, what it is
accounting for, with no pass already failed.

## After a reboot

Enabled, pinned and lingering does not bring a unit back on its own where
the home is NFS. A lingering user manager starts at boot whether or not the
home is mounted, and one that starts first finds no unit, starts nothing and
never looks again. That left every service on the central host down for two
weeks once, until a reload and a start were typed by hand.

So the installer arms `after-boot.sh` as a line in the account's crontab on
this host, which lives on local disk and needs no administrator. Every five
minutes it starts each reporter pinned to this host that is enabled and has
not begun to start since the manager came up, telling the manager to reload
first when it never read the file. The line names every reporter pinned here
rather than the one just installed, because it is one line per host. A
reporter somebody stopped or disabled is left alone, and so is every other
line in that crontab, which on an account shared with the beamline may be
other people's. What the job did, if anything, is in the journal:

```bash
journalctl --user -t cora-reporter-after-boot
crontab -l | grep cora-reporter-after-boot
```

There is no guard here, unlike a conductor's. A reporter that comes back
reports from then on and moves nothing, so nothing about its return waits on
a decision, and every scan that ends while a feed is down is one the keeper
never hears about. The installer refuses before writing anything if the host
has no cron running, no `flock`, or does not let the account use cron. The
script is the same file in every app that arms one, and its own header has
the rest.

## The watcher a poller replaces

A poller used to be a program of its own, the watcher, with an installer
beside this one that wrote `cora-watcher.service` and
`cora-watcher-<instance>.service` and armed `cora-watcher-after-boot`. A
poller install retires those that are pinned to its own host, after its
poller is running and armed: it stops and disables each, removes the unit,
takes the old line off this host's crontab, and says what each ran. It never
removes a directory, so the copies those units ran from are removed by hand.

## Operating it

```bash
systemctl --user status cora-reporter.service
journalctl --user -u cora-reporter.service -f
journalctl --user -u cora-reporter-scans.service -f
```

`Restart=always`, after fifteen seconds for a feed and thirty for a poller,
long enough that a misconfiguration does not become a request flood at the
keeper. A feed that stops is a beamline whose scans still run and are never
reported: the executions stay open at the keeper and nothing says why. A
poller that stops leaves handed-off work unrecorded and a parked execution
waiting.

## Shipping a revision

```bash
BEAMLINE=7-bm HOST=<beamline-host> PREFIX=corasim7bm:TomoScan: ./push.sh v0.4.0
BEAMLINE=19-bm HOST=<beamline-host> INSTANCE=scans WATCH=tomoscan SCAN_PREFIX=19bm:TomoScan: ./push.sh v0.4.0
```

`push.sh` exports a named commit rather than the working tree, writes a
`REVISION` file beside the code, and runs this installer over SSH with the
settings it was given. It is byte-identical to the copy every other app
carries, and a test in the development tree proves they have not drifted.

Every process in an account runs from one copy, so shipping one ships the
code under all of them. Only the process installed restarts; the others run
the code they started with until their own install, or a restart, moves
them.
