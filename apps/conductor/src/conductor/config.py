"""Everything a conductor has to be told, and nothing it can work out.

Three settings and any number of optional tables: which beamline this
conductor drives, where the keeper is, who this conductor is when it gets
there, and which engines, if any, it can ask to run a routine.

## Why engines and not an engine

`conductor.repertoire` is an engine seam made of several, picking by the
routine a step names, and every conductor already holds two: Channel
Access bound to `set`, and whatever the file names. This held one beyond
that until the work stopped fitting in one. A procedure that sets a
record at a beamline, hands a scan to an acquisition server and then asks
somewhere else to move the file it wrote reaches three, and the core
could already do it while this file could not say it.

`[run]` and `[[run]]` both parse, so nothing a beamline has written needs
changing: a station running one engine writes the table it always wrote,
and a station whose procedures cross a boundary writes a second one.

## Why an engine is sometimes a dotted path and sometimes two settings

`BlueskyEngine` takes a live RunEngine and a map from plan names to
the callables that build them. Neither is a value a file can hold: the
engine is an object with subscriptions and state, and the plans are
Python. So what is configured is where to find something that builds
them, and the deployment writes that something.

`TomoscanEngine` takes a record prefix and a set of routine names, and
both are strings. Sending a beamline off to author a Python file for two
strings would put untested code at every station running TomoScan, which
is four of them here, to say what a file says perfectly well. So the run
table has a second shape and the deployment writes no code at all.

The rule behind the two, for whatever engine comes next: a profile is for
an engine whose settings are not values. Anything a file can hold belongs
in the file.

Leaving the tables out is a supported arrangement rather than a
half-configured one, which is the same call `apps/reporter` makes about
its store. A beamline whose procedures only set records has no engine to
name, and `docs/conducting.md` gives that case as the reason conducted
work does not run through an engine at all. A conductor without one
drives every set and refuses every run, saying so.

A table that is present and names neither shape is refused rather than
read as none, because writing one is asking for an engine.

## Why the beamline is configured and not derived

It is the one fact that cannot come from anywhere else. A conductor could
in principle read it off the records its procedures name, but it has to
know the beamline before it asks for a procedure, which is what makes the
question circular.

Deriving it from the token was the other candidate and is worse. A filter
is a question anybody may ask and a credential is who you are, so binding
the two would mean an operator could not ask what another beamline is
waiting on without holding that beamline's identity. It would also make
one wrong grant into a conductor driving hardware at the wrong end of the
building, which is the failure `seams.Tasking.take` says a claim cannot be
taken back from.

## Why the beamline is not checked against a pattern

`2-bm` is the form the descriptor directory uses, and nothing here
enforces it. The keeper stores a beamline as written and compares it as
written, so a conductor that insisted on a shape the keeper does not would
refuse configurations the keeper accepts. A name that matches no dispatch is
already visible as a conductor that never finds work.

## What is deliberately absent

**How long a long poll may block.** A bound on the socket rather than a
fact about the beamline, so it lives beside the loop that chooses it. A
deployment behind a proxy that closes idle connections earlier finds out
loudly, because the request fails rather than returning empty.

**The control adapter's clocks.** `EpicsControl` carries defaults for its
timeout, its settle and its tolerance. They are worth configuring the day
a beamline needs different ones, and a table for them today would be
three settings with one possible value each.
"""

from __future__ import annotations

import re
import tomllib
from collections.abc import Mapping
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Final, cast

from conductor.claims import NAMESPACE_SEPARATOR, InvalidScopeError, Scope

DEFAULT_PAUSE_SECONDS: Final = 30.0
"""How long a turner waits between passes when nothing says otherwise.

Slow on purpose. A pass is several requests per pursuit and the thing it
waits for is a thinker concluding, which is not quick. Every pass that
finds nothing is work the keeper did for no one.
"""


class ConfigError(ValueError):
    """The configuration cannot be used, with the reason a person can fix.

    Raised at load rather than at first use, which is the same choice
    `apps/reporter` makes and for the same reason: a conductor that
    starts on a malformed file and discovers it on the first dispatch of
    the day has turned a typo into an outage, where one that refuses to
    start has turned it into a message.
    """


@dataclass(frozen=True)
class EngineProfile:
    """An engine a deployment builds, named by where to find the builder.

    `routines` is in the file although the engine is not, and that is
    this module's own rule rather than an exception to it: a profile is
    for settings that are not values, and a routine name is a string.

    It is also the one thing here that can disagree with what the built
    engine actually holds. Nothing can check it, because the builder is
    the deployment's and runs after this is parsed. A disagreement shows
    up as the adapter refusing a routine it was asked for, naming what
    it does hold, which is loud and at the first such run rather than
    silent.
    """

    profile: str
    routines: frozenset[str]


@dataclass(frozen=True)
class Beam:
    """The record saying how much beam there is, and the least that counts as beam.

    Written as a `beam` table under a TomoScan run table, with `record` the
    record's full name and `floor` a number in the record's own unit. A
    scan is not started below the floor, and one during which the record
    fell below it fails as beam lost.
    """

    record: str
    floor: float


@dataclass(frozen=True)
class TomoscanServer:
    """A TomoScan server at an address, which a deployment need not build.

    Everything this engine takes is a string, so it is written in the
    file rather than in a Python file a beamline would otherwise have to
    author and nothing would test. Naming the kind here is not the core
    knowing an adapter: no module above `adapters/` imports one, and
    `__main__` is still where the object is made.
    """

    prefix: str
    routines: frozenset[str]
    scan_timeout: float | None = None
    """How long to wait for one scan, or None for the adapter's own bound.

    Here because the adapter's default is a guess informed by one
    station and a beamline that outgrows it had no way to say so. A scan
    that runs past the bound is not stopped, so the number decides what
    the record says about a scan the beamline is still taking, rather
    than deciding anything about the scan.
    """
    places: Mapping[str, str] = field(default_factory=dict[str, str])
    """Each place a collect step may name, and its folder on the host writing the file.

    Written as a `places` table under the run table, a name to a folder.
    Here rather than in a profile's environment because, like the prefix,
    it is a deployment's fact about one server and every value is a string.
    """
    beam: Beam | None = None
    """Whether there was beam, and how to tell, or None to start scans without asking."""
    station: tuple[str, ...] = ()
    """The namespaces a step run on this server may claim, or empty for the engine's own reading.

    Written as a `station` list under the run table. Empty leaves the
    station to the engine, which takes the prefix up to its first
    separator. A list replaces that reading rather than adding to it,
    because the station is a fact about where this server's devices are
    served and the prefix's first segment was only ever a guess at it.
    `_station` says why one entry has to hold the prefix.
    """


EngineChoice = EngineProfile | TomoscanServer
"""What a run table can name. Which one is decided by the key present."""


@dataclass(frozen=True)
class ConductorConfig:
    """Which beamline this drives, where the keeper is, who this is, and what runs each routine."""

    beamline: str
    base_url: str
    token: str
    engines: tuple[EngineChoice, ...] = ()
    """Every engine this deployment installs, in the order the file names them.

    A tuple and not one, because `conductor.repertoire` is an engine seam
    made of several and the work this system exists to walk crosses a
    boundary: a procedure that sets a record at a beamline, hands a scan
    to an acquisition server and then asks somewhere else to move the
    file it wrote needs three things behind one seam. This field held one
    engine until it did, which made the configuration the only part of
    the package that could not express what the core already did.

    Empty is the engineless arrangement and is not a half-configured one.
    A conductor without any drives every set and refuses every run,
    saying so.
    """
    writable: frozenset[Scope] = frozenset()
    """What this deployment may set. Empty refuses every set, on purpose.

    Parsed here rather than at the seam so a malformed scope is a message
    at startup instead of a step that breaks the first time a procedure
    reaches it. `confinement` says why the default is nothing.
    """


def load(path: Path) -> ConductorConfig:
    """Read a configuration file, or say exactly what is wrong with it.

    TOML, because `apps/reporter` reads one and a beamline running both
    should not keep two formats. `tomllib` is in the standard library, so
    reading one costs this package no dependency, which matters more here
    than next door: every module above `adapters/` imports nothing else.

    The token is named by this file and may be held beside it. See
    `_token` for which of the two keys does that and why there are two.
    """
    try:
        settings: dict[str, Any] = tomllib.loads(path.read_text(encoding="utf-8"))
    except OSError as exc:
        raise ConfigError(f"Cannot read {path}: {exc}") from exc
    except tomllib.TOMLDecodeError as exc:
        raise ConfigError(f"{path} is not valid TOML: {exc}") from exc

    return from_mapping(settings, source=str(path))


def from_mapping(settings: Mapping[str, Any], *, source: str = "configuration") -> ConductorConfig:
    """Build a configuration from an already-parsed mapping.

    Separate from `load` so the shape can be checked without a file, and
    so a deployment holding its settings somewhere else has one function
    to call rather than a format to imitate.
    """
    keeper: Mapping[str, Any] = settings.get("keeper") or {}
    base_url = _required_string(keeper, "base_url", source, table_name="keeper")

    if not base_url.startswith(("http://", "https://")):
        raise ConfigError(
            f"{source}: keeper.base_url must be an http or https URL, got {base_url!r}"
        )

    return ConductorConfig(
        beamline=_required_string(settings, "beamline", source, table_name=""),
        base_url=base_url.rstrip("/"),
        token=_token(keeper, source),
        engines=_engines(settings.get("run"), source),
        writable=_writable(settings.get("control"), source),
    )


@dataclass(frozen=True)
class TurnerConfig:
    """Where the keeper is, who this is, and how often to look.

    No beamline and nothing writable, and both absences are the shape
    rather than an omission. A turner watches every pursuit the record
    will show it, and the pursuits it turns name their own beamlines; a
    beamline here would narrow it to one for no reason it could state.
    Writable scopes it has none of because it drives no hardware at all:
    what it asks for is a question to be put and an answer to be acted
    on, and the acting is the keeper's.
    """

    base_url: str
    token: str
    pause: float = DEFAULT_PAUSE_SECONDS


def load_turner(path: Path) -> TurnerConfig:
    """Read a turner's configuration file, or say what is wrong with it."""
    try:
        settings: dict[str, Any] = tomllib.loads(path.read_text(encoding="utf-8"))
    except OSError as exc:
        raise ConfigError(f"Cannot read {path}: {exc}") from exc
    except tomllib.TOMLDecodeError as exc:
        raise ConfigError(f"{path} is not valid TOML: {exc}") from exc

    return turner_from_mapping(settings, source=str(path))


def turner_from_mapping(
    settings: Mapping[str, Any], *, source: str = "configuration"
) -> TurnerConfig:
    """Build a turner's configuration from an already-parsed mapping."""
    keeper: Mapping[str, Any] = settings.get("keeper") or {}
    base_url = _required_string(keeper, "base_url", source, table_name="keeper")

    if not base_url.startswith(("http://", "https://")):
        raise ConfigError(
            f"{source}: keeper.base_url must be an http or https URL, got {base_url!r}"
        )

    return TurnerConfig(
        base_url=base_url.rstrip("/"),
        token=_token(keeper, source),
        pause=_pause(settings.get("turn"), source),
    )


def _pause(table: Any, source: str) -> float:
    """How long to wait between passes over every pursuit.

    A pause and not a long poll, which the work intake uses and this
    deliberately does not. A long poll asks about one beamline and holds
    the connection until something happens there, which is right for a
    conductor that serves one. A turner serves every pursuit there is, so
    holding a request open for the first would be refusing to look at the
    rest for as long as that beamline stayed quiet.
    """
    if table is None:
        return DEFAULT_PAUSE_SECONDS
    if not isinstance(table, Mapping):
        raise ConfigError(f"{source}: turn must be a table, or left out entirely")
    known: Mapping[str, Any] = cast("Mapping[str, Any]", table)
    value = known.get("pause", DEFAULT_PAUSE_SECONDS)
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ConfigError(f"{source}: turn.pause must be a number of seconds, got {value!r}")
    if value <= 0:
        raise ConfigError(f"{source}: turn.pause must be above zero, got {value!r}")
    return float(value)


def _token(keeper: Mapping[str, Any], source: str) -> str:
    """The bearer token, from `token` or from the file `token_file` names.

    ## Why there are two keys and exactly one may be used

    Holding the token inline makes the configuration itself a credential.
    Everything follows from that: the file is mode 600 forever, every
    copy of it taken before an edit is a copy of a credential, and
    rotating a token means editing a configuration file on every host.

    The deciding cost is that such a file cannot be generated. A
    configuration written from a register has to come from something
    that reads tokens, must not log its own output, and produces
    something no one can diff or review. Naming a path instead leaves the
    token where the deployment already puts it, one file per caller,
    and lets the configuration be ordinary text.

    This is not a second source of truth. Exactly one of the two keys may
    be present: both is an error rather than a precedence rule, because a
    precedence rule is how a deployment ends up authenticating as
    something other than the file appears to say.

    ## Why the mode is checked

    The whole gain is that the configuration stops being a secret, and
    that gain is only real if the file it points at is one. A token
    readable by group or other has moved the credential without
    protecting it, so it is refused rather than warned about.
    """
    inline = keeper.get("token")
    named = keeper.get("token_file")
    if inline is not None and named is not None:
        raise ConfigError(
            f"{source}: keeper.token and keeper.token_file are both set, and exactly "
            "one may be. Remove the inline token once the file holds it"
        )
    if named is None:
        return _required_string(keeper, "token", source, table_name="keeper")

    if not isinstance(named, str) or not named.strip():
        raise ConfigError(f"{source}: keeper.token_file must be a non-empty string")
    path = Path(named.strip()).expanduser()
    if not path.is_absolute():
        raise ConfigError(
            f"{source}: keeper.token_file is {named!r}, which is relative. A unit "
            "runs from a working directory the file does not know, so the path "
            "has to be absolute or start with ~"
        )
    try:
        mode = path.stat().st_mode
        token = path.read_text(encoding="utf-8").strip()
    except OSError as exc:
        raise ConfigError(f"{source}: cannot read keeper.token_file {path}: {exc}") from exc

    if mode & 0o077:
        raise ConfigError(
            f"{source}: {path} is mode {mode & 0o777:o} and must not be readable by "
            "group or other. Moving the token out of the configuration only helps "
            "if the file holding it is protected"
        )
    if not token:
        raise ConfigError(f"{source}: keeper.token_file {path} is empty")
    return token


def _engines(declared: Any, source: str) -> tuple[EngineChoice, ...]:
    """Parse however many run tables there are, or say there are none.

    `[run]` and `[[run]]` are both accepted and TOML is what tells them
    apart: the first parses to a table and the second to a list of them.
    So a beamline running one engine writes what it always wrote, and one
    whose procedures cross a boundary adds a second table rather than
    learning a new spelling.

    A list that is empty is refused rather than read as none. Writing
    `run = []` is asking for engines, and a conductor that silently
    refused every run because of it would be a beamline whose procedures
    all decline for a reason nothing states.

    Which engine a routine belongs to is settled afterwards, by
    `conductor.repertoire`, which refuses two engines offering one
    routine at startup. Nothing here can see that: these tables are
    parsed one at a time and the conflict is between them.
    """
    if declared is None:
        return ()
    if isinstance(declared, list):
        tables = cast("list[Any]", declared)
        if not tables:
            raise ConfigError(
                f"{source}: run is an empty list, and writing one is asking for "
                "an engine. Leave the table out entirely for a conductor that "
                "only sets records."
            )
        return tuple(_one_engine(table, source) for table in tables)
    return (_one_engine(declared, source),)


def _one_engine(table: Any, source: str) -> EngineChoice:
    """Parse one run table.

    A table that is present and wrong is an error, because the
    alternative is a conductor that starts, walks every set, and refuses
    the first run of the day over a typo nobody was told about at
    startup.

    Which of the two shapes is meant is decided by the key present rather
    than by a tag naming it. A table carrying both names two engines and
    is refused, and one carrying neither is refused with both spelled
    out, so neither mistake reaches a beamline as a guess.
    """
    if not isinstance(table, Mapping):
        raise ConfigError(
            f"{source}: run must be a table or a list of tables, or left out entirely"
        )

    known: Mapping[str, Any] = cast("Mapping[str, Any]", table)
    names_profile = "profile" in known
    names_prefix = "prefix" in known

    if names_profile and names_prefix:
        raise ConfigError(
            f"{source}: run names both profile and prefix, and it is one or the "
            "other. profile is for an engine the deployment builds; prefix is for "
            "a TomoScan server this can talk to without any."
        )
    if names_profile:
        profile = _required_string(known, "profile", source, table_name="run")
        if ":" not in profile:
            raise ConfigError(
                f"{source}: run.profile names a module and something in it, written "
                f"module.path:name, got {profile!r}"
            )
        if "station" in known:
            raise ConfigError(
                f"{source}: run.station is compared with a TomoScan server's prefix, and "
                "this table names a profile. An engine a profile builds answers for its "
                "own station or has none, so leave station out of this table"
            )
        return EngineProfile(profile=profile, routines=_routines(known.get("routines"), source))
    if names_prefix:
        prefix = _required_string(known, "prefix", source, table_name="run")
        return TomoscanServer(
            prefix=prefix,
            routines=_routines(known.get("routines"), source),
            scan_timeout=_scan_timeout(known.get("scan_timeout"), source),
            places=_places(known.get("places"), source),
            station=_station(known.get("station"), prefix, source),
            beam=_beam(known.get("beam"), source),
        )
    raise ConfigError(
        f"{source}: run must name either profile, for an engine the deployment "
        "builds, or prefix, for a TomoScan server. Leave the table out entirely "
        "for a conductor that only sets records."
    )


PLACE_NAME: Final = re.compile(r"^[a-z0-9][a-z0-9-]*$")
"""The spelling a place's name takes, the one a step's `at` is held to."""


def _places(value: Any, source: str) -> Mapping[str, str]:
    """The places a scan run table says its server writes into, if it names any.

    Each folder is absolute, because it is a folder on another host and
    nothing here could say what a relative one is relative to.
    """
    if value is None:
        return {}
    if not isinstance(value, Mapping):
        raise ConfigError(f"{source}: run.places must be a table of place = folder")
    places: dict[str, str] = {}
    for name, folder in cast("Mapping[Any, Any]", value).items():
        if not isinstance(name, str) or not PLACE_NAME.match(name):
            raise ConfigError(
                f"{source}: run.places names {name!r}; a place is lower case, digits and hyphens"
            )
        if not isinstance(folder, str) or not folder.startswith("/"):
            raise ConfigError(
                f"{source}: run.places.{name} must be an absolute folder on the host that "
                f"writes the scan's file, got {folder!r}"
            )
        places[name] = folder
    return places


def _station(value: Any, prefix: str, source: str) -> tuple[str, ...]:
    """The namespaces a scan run table says its station serves, if it names any.

    Each entry is a namespace, written with its trailing separator. A
    station is where records are served rather than one record, and a bare
    word would cover by spelling alone: `19bm` would hold `19bmSoft:` and
    every other name that happens to begin the same way.

    One entry has to hold the prefix, and that is what keeps the list
    honest. The comparison it feeds exists because a procedure and a
    deployment were written apart and drifted: the prefix was repointed
    and nothing else was. A list free to leave the prefix out would be a
    second setting to repoint, and the first repoint that forgot it would
    let the same drift through, in either direction. One that must hold
    the prefix cannot be left behind, because a conductor whose prefix
    has moved out from under its list refuses to start.
    """
    if value is None:
        return ()
    if not isinstance(value, list):
        raise ConfigError(
            f"{source}: run.station must be a list of namespaces, got {value!r}. Leave it "
            "out for the station the prefix gives"
        )
    named: list[Any] = cast("list[Any]", value)
    if not named or any(
        not isinstance(entry, str)
        or not entry.strip().endswith(NAMESPACE_SEPARATOR)
        or not entry.strip().rstrip(NAMESPACE_SEPARATOR)
        for entry in named
    ):
        raise ConfigError(
            f"{source}: run.station must be a non-empty list of namespaces, each ending "
            f"in {NAMESPACE_SEPARATOR!r}, got {named!r}. Leave it out for the station the "
            "prefix gives"
        )
    station = tuple(cast("str", entry).strip() for entry in named)
    if not any(prefix.startswith(namespace) for namespace in station):
        raise ConfigError(
            f"{source}: run.station names {list(station)}, and none of them holds "
            f"run.prefix {prefix!r}. The list replaces the station the prefix gives, so "
            "it has to name the namespace the server itself is under, or a repointed "
            "prefix would leave it behind"
        )
    return station


def _beam(value: Any, source: str) -> Beam | None:
    """The beam a scan run table says to watch, if it names one.

    The floor has to be above zero, because nothing a beam record reads is
    below zero and a floor there would be a watch that never refuses
    anything while looking as though it does.
    """
    if value is None:
        return None
    if not isinstance(value, Mapping):
        raise ConfigError(f"{source}: run.beam must be a table holding record and floor")
    known: Mapping[str, Any] = cast("Mapping[str, Any]", value)
    unknown = sorted(set(known) - {"record", "floor"})
    if unknown:
        raise ConfigError(f"{source}: run.beam holds {unknown}, and takes only record and floor")
    record = known.get("record")
    if not isinstance(record, str) or not record.strip():
        raise ConfigError(f"{source}: run.beam.record must name a record, got {record!r}")
    floor = known.get("floor")
    if isinstance(floor, bool) or not isinstance(floor, int | float):
        raise ConfigError(f"{source}: run.beam.floor must be a number, got {floor!r}")
    if floor <= 0:
        raise ConfigError(
            f"{source}: run.beam.floor must be greater than zero, got {floor!r}, or the "
            "watch would refuse nothing"
        )
    return Beam(record=record.strip(), floor=float(floor))


def _scan_timeout(value: Any, source: str) -> float | None:
    """How long a run table says to wait for one scan, if it says.

    Absent is None rather than a number, so the adapter keeps one
    default and this does not carry a second copy of it that could
    drift. Present and unusable is an error at startup, for the reason
    every other field in this file is: a bound nobody can parse becomes
    a scan that ends differently from the way the beamline intended, an
    hour into the scan, with nothing having said so at load.
    """
    if value is None:
        return None
    if isinstance(value, bool) or not isinstance(value, int | float):
        raise ConfigError(f"{source}: run.scan_timeout must be a number of seconds, got {value!r}")
    if value <= 0:
        raise ConfigError(
            f"{source}: run.scan_timeout must be greater than zero, got {value!r}. "
            "Leave it out for the adapter's own bound."
        )
    return float(value)


def _writable(table: Any, source: str) -> frozenset[Scope]:
    """What a control table says this conductor may set.

    A missing table is nothing writable rather than everything. The two
    are indistinguishable in a file that simply does not mention the
    subject, and reading silence as permission is how a deployment that
    was never meant to drive hardware ends up able to.

    A table that is present and wrong is an error for the reason the run
    table gives: a typo nobody was told about at startup becomes a step
    that breaks in the middle of a procedure.
    """
    if table is None:
        return frozenset()
    if not isinstance(table, Mapping):
        raise ConfigError(f"{source}: control must be a table, or left out entirely")

    known: Mapping[str, Any] = cast("Mapping[str, Any]", table)
    value = known.get("writable")
    if not isinstance(value, list):
        raise ConfigError(
            f"{source}: control.writable is required in a control table and must "
            "be a list of record names, or prefixes ending in a separator"
        )

    named: list[Any] = cast("list[Any]", value)
    if not named or any(not isinstance(entry, str) for entry in named):
        raise ConfigError(
            f"{source}: control.writable must be a non-empty list of names, got {named!r}. "
            "Leave the table out entirely for a conductor that sets nothing."
        )

    try:
        return frozenset(Scope.parse(cast("str", entry)) for entry in named)
    except InvalidScopeError as bad:
        raise ConfigError(
            f"{source}: control.writable holds a name that is not one: {bad}"
        ) from bad


def _routines(value: Any, source: str) -> frozenset[str]:
    """The routine names a TomoScan server will answer to.

    Required and non-empty, because the engine refuses a routine it was
    not told about and a server configured to answer to nothing would
    refuse every run while looking configured.
    """
    if not isinstance(value, list):
        raise ConfigError(f"{source}: run.routines is required and must be a list of names")
    named: list[Any] = cast("list[Any]", value)
    routines = {entry.strip() for entry in named if isinstance(entry, str) and entry.strip()}
    if len(routines) != len(named) or not routines:
        raise ConfigError(
            f"{source}: run.routines must be a non-empty list of non-empty names, got {named!r}"
        )
    return frozenset(routines)


def _required_string(table: Mapping[str, Any], key: str, source: str, *, table_name: str) -> str:
    named = f"{table_name}.{key}" if table_name else key
    value = table.get(key)
    if not isinstance(value, str) or not value.strip():
        raise ConfigError(f"{source}: {named} is required and must be a non-empty string")
    return value.strip()


__all__ = [
    "DEFAULT_PAUSE_SECONDS",
    "Beam",
    "ConductorConfig",
    "ConfigError",
    "EngineChoice",
    "EngineProfile",
    "TomoscanServer",
    "TurnerConfig",
    "from_mapping",
    "load",
    "load_turner",
    "turner_from_mapping",
]
