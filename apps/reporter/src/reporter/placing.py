"""Where a scan landed, where a move's data arrived, and where a process wrote, in custody.

A move takes whatever sits at one location, a place and a path inside it,
and makes it exist at the same path in another place. The record holds
the step that asked for it and whether it finished, and custody holds
every address each dataset answers to. Neither says, until something
writes it, that the datasets under the moved path now answer to a second
address. This is the part that writes it.

## Why it lives beside the watcher and not in the driver

The driver that ran the move had the answer in hand when the step
returned, and is deliberately not the one to write it: its seams say
why, after a beamline running both recorded one address twice against
one step. Where data went can be read by anything watching the work,
and the record already says it in place names: a finished move put its
path under the place it names as its destination. So this reads the
record, the way the watcher does for handovers, and needs no map from a
transfer service's own addresses back to places.

## What counts as having arrived

A dataset arrives when one of its addresses in the place scheme lay
inside what moved: the moved path itself, or anything under it when the
path names a folder by ending in a slash. A dataset whose address is a
folder does not arrive when only a file inside that folder moved,
because only part of it did.

## Where a process wrote

A process reads an input inside a place and writes into an output folder
in the same place, and the step names both. So a finished process left a
dataset at that folder's place address, which nothing has recorded until
this does: one registration per process, against the step that ran it.
Once recorded, a move of that folder is an ordinary move of a dataset,
so the trip home is recorded as an arrival like any other.

A process is checked against custody before it is recorded, because
registering a dataset is not refused the way recording a second address
is, and every pass meets the same finished processes again. An output
whose address custody already holds is counted as already recorded.

## A move of data custody does not hold yet

A move carries whatever sits at its path, whether or not anything filed
it, so a file somebody wrote by hand travels the same way a collected
scan does. When custody holds nothing under the moved path, the data
enters custody at the move: a dataset registered against the move's step
at the place address it was moved from, which then arrives at the
destination like any other. That says what the record saw, that this
data entered custody at this step, and nothing about how it was written.
After it, a pass meeting the same move again finds the dataset and
counts the arrival as already recorded.

Holding nothing now is not the same as never having held anything, and
only the second lets data enter. Custody withdraws an address once the
copy there is gone, and its listing forgets the address with it, so a
move whose files were later deleted at both ends looks, to the listing,
exactly like a move of files nobody filed. Every pass meets old moves
again, and a restart replays the whole log, so reading the listing alone
would register the deleted files afresh as present at the place they
left. The log does not forget, and `once_held` is read from it: a move
whose path custody held data at, at either end, at any time, enters
nothing.

A move out of a folder a finished collect wrote into, while that
collect's scan is not filed yet, waits instead. A feed files a scan a
little after it ends, and a move proposed in that gap would otherwise
register the scan a second time under the move. Once the feed has filed
it, the move is an ordinary arrival. A folder move under which custody
already holds some datasets carries those and registers nothing for the
rest.

## Where a collect's scan landed

A collect names a place and a folder inside it with the same two
parameters a process does. The scan engine writes into that folder under
the place's root on its own host, and the server names the file. So the
address a feed filed the scan at ends in the step's folder and a file
name, whatever that root is, and the scan's place address is that folder
and that name. Read this way, a scan's place comes from the plan that
asked for it, and nothing on this host has to repeat where each place
sits on the scan server's side.

The engine's address stays beside the place address, because describing
opens the file by it. A scan filed at an address that does not end in its
step's folder is reported rather than placed: the engine wrote somewhere
other than where its step asked, and guessing a place would hide that.

## Why recording twice is safe

Every pass reads the same recent executions, so it meets the same
finished moves again. Recording an address a dataset already holds is
refused by the keeper as a conflict, and that refusal is read here as
already recorded, the way `resolve` reads a start the record already
holds.
"""

from __future__ import annotations

from dataclasses import dataclass, replace
from typing import TYPE_CHECKING, Final, Protocol, runtime_checkable

if TYPE_CHECKING:
    from collections.abc import Iterable, Mapping, Sequence
    from uuid import UUID

PLACE_SCHEME: Final = "place"
"""The custody scheme for an address inside a named place, written place:path.

One scheme for every place rather than a scheme per place, so the
keeper's open vocabulary gains one word and the place travels in the
value, where a prefix lookup can find everything under a path.
"""

MOVE: Final = "move"
PATH: Final = "path"
FROM: Final = "from"
TO: Final = "to"
"""The operation a move step names, and the three parameters it carries.

Read off the step's procedure, so they have to match the facility
register's spelling, which a check in the tree's own tier compares.
"""

PROCESS: Final = "process"
AT: Final = "at"
OUTPUT: Final = "output"
"""The operation a process step names, and the two parameters saying where it wrote.

A process step carries more than these, and the rest is what it was
asked to do rather than where its result is.
"""

COLLECT: Final = "collect"
"""The operation a collect step names, which says where its scan lands with `AT` and `OUTPUT`.

The folder `OUTPUT` names is where the scan engine writes. The file in it
is named by the server, so the step alone never says the scan's full
place address.
"""


@dataclass(frozen=True, slots=True)
class Move:
    """A move the record says finished: which step, what path, from where to where."""

    execution_id: UUID
    step_id: UUID
    path: str
    origin: str
    destination: str


@dataclass(frozen=True, slots=True)
class Output:
    """A process the record says finished: which step, and the place and folder it wrote."""

    execution_id: UUID
    step_id: UUID
    place: str
    path: str


@dataclass(frozen=True, slots=True)
class Collect:
    """A collect the record says finished: which step, and the place and folder it wrote."""

    execution_id: UUID
    step_id: UUID
    place: str
    path: str


@dataclass(frozen=True, slots=True)
class Finished:
    """What the record says finished and left data somewhere, read in one pass.

    `once_held` is every place address custody has held data at, those it
    has since let go included, which its listing alone cannot say.
    """

    moves: tuple[Move, ...]
    outputs: tuple[Output, ...]
    collects: tuple[Collect, ...] = ()
    once_held: frozenset[str] = frozenset()


@dataclass(frozen=True, slots=True)
class Placements:
    """What one pass over finished collects did.

    `unfiled` are collects custody holds nothing filed against, which is
    what a scan looks like before its feed has filed it, and at a beamline
    whose feed files nothing. `misplaced` carries the collect and what its
    scan was filed at, when none of that lies in the folder its step named.
    `failed` carries the collect and what refused it, so one refusal does
    not hide the rest of the pass.
    """

    collects: int
    recorded: int
    already: int
    unfiled: tuple[Collect, ...]
    misplaced: tuple[tuple[Collect, str], ...]
    failed: tuple[tuple[Collect, str], ...]


@dataclass(frozen=True, slots=True)
class Outputs:
    """What one pass over finished processes did.

    `failed` carries the process and what refused it, so one refusal does
    not hide the rest of the pass.
    """

    processes: int
    recorded: int
    already: int
    failed: tuple[tuple[Output, str], ...]


@dataclass(frozen=True, slots=True)
class Arrivals:
    """What one pass over finished moves did.

    `entered` are moves custody held nothing under, whose data entered
    custody against the move's own step. `waiting` are moves out of a
    folder whose collect's scan is not filed yet, held back until it is.
    `let_go` are moves whose data custody held once, at either end, and
    no longer holds, so nothing entered.
    `failed` carries the move and what refused it, so one refusal does not
    hide the rest of the pass.
    """

    moves: int
    recorded: int
    already: int
    entered: tuple[Move, ...]
    waiting: tuple[Move, ...]
    failed: tuple[tuple[Move, str], ...]
    let_go: tuple[Move, ...] = ()


@runtime_checkable
class Placing(Protocol):
    """Asking custody which datasets sit under a path, and recording where data now is."""

    def under(self, prefix: str) -> Sequence[tuple[UUID, str]]:
        """Every dataset holding a place address that starts with the prefix, with that address."""
        ...

    def arrived(self, dataset_id: UUID, held_at: str, move: Move) -> bool:
        """Record one dataset at a new place address, and say whether that was news.

        False when the dataset was already recorded there, which a pass
        meeting the same move twice does by design.
        """
        ...

    def produced(self, output: Output, held_at: str) -> UUID:
        """Record the dataset a process wrote at a place address, and return its id."""
        ...

    def entered(self, move: Move, held_at: str) -> UUID:
        """Record data custody did not hold, at the address it was moved from, against the move."""
        ...

    def filed(self, step_id: UUID) -> Sequence[tuple[UUID, Sequence[tuple[str, str]]]]:
        """Every dataset filed against one step, with every address it holds as scheme and value."""
        ...

    def placed(self, dataset_id: UUID, held_at: str) -> bool:
        """Record a filed dataset at a place address, and say whether that was news.

        No copy is behind it: the file is where it was filed. False when the
        dataset was already recorded there, which a pass meeting the same
        collect twice does by design.
        """
        ...


def address(place: str, path: str) -> str:
    """A place address as custody holds it."""
    return f"{place}:{path}"


def place_address(path: str, places: Mapping[str, str]) -> str | None:
    """The place address of a local path, if it sits inside one of these places.

    `places` maps each place to its folder on this host. A path strictly
    inside a folder answers to that place, at what follows the folder, and
    the deepest folder wins where places nest. What follows has to be a
    path with no empty, '.' or '..' segment, so the folder itself, which
    leaves nothing to follow, answers to none, and so does a path that
    could name somewhere outside its place.
    """
    best: tuple[int, str] | None = None
    for place, folder in places.items():
        root = f"{folder.rstrip('/')}/"
        if not path.startswith(root):
            continue
        inner = path[len(root) :]
        segments = (inner[:-1] if inner.endswith("/") else inner).split("/")
        if any(segment in ("", ".", "..") for segment in segments):
            continue
        if best is None or len(root) > best[0]:
            best = (len(root), address(place, inner))
    return best[1] if best else None


def inside(held: str, move: Move) -> str | None:
    """The path of a held address within its place, if it lay inside what moved."""
    origin = address(move.origin, "")
    if not held.startswith(origin):
        return None
    path = held[len(origin) :]
    if move.path.endswith("/"):
        return path if path.startswith(move.path) else None
    return path if path == move.path else None


def awaits(move: Move, collect: Collect) -> bool:
    """Whether a move reaches into the folder a collect wrote, or holds that folder whole."""
    if move.origin != collect.place:
        return False
    if move.path.startswith(collect.path):
        return True
    return move.path.endswith("/") and collect.path.startswith(move.path)


def held_once(move: Move, once_held: Iterable[str]) -> bool:
    """Whether custody ever held data at what a move took, at the place it left or reached."""
    reached = replace(move, origin=move.destination)
    return any(
        inside(held, move) is not None or inside(held, reached) is not None for held in once_held
    )


def record_arrivals(
    moves: Iterable[Move],
    placing: Placing,
    unfiled: Iterable[Collect] = (),
    once_held: Iterable[str] = (),
) -> Arrivals:
    """Record every dataset each finished move carried at the place it reached.

    A move custody held nothing under brings its data into custody first,
    unless it reaches into the folder of one of the `unfiled` collects, in
    which case it waits for that scan to be filed, or custody held data
    there once and let it go, which `once_held` says. Each move is handled on
    its own. One that raises is reported and the pass goes on, because a
    refusal for one dataset says nothing about the next move's.
    """
    pending = tuple(unfiled)
    held = frozenset(once_held)
    counted = recorded = already = 0
    entered: list[Move] = []
    waiting: list[Move] = []
    let_go: list[Move] = []
    failed: list[tuple[Move, str]] = []
    for move in moves:
        counted += 1
        try:
            carried = [
                (dataset_id, path)
                for dataset_id, held in placing.under(address(move.origin, move.path))
                if (path := inside(held, move)) is not None
            ]
            if not carried:
                if any(awaits(move, collect) for collect in pending):
                    waiting.append(move)
                    continue
                if held_once(move, held):
                    let_go.append(move)
                    continue
                carried = [(placing.entered(move, address(move.origin, move.path)), move.path)]
                entered.append(move)
            for dataset_id, path in carried:
                if placing.arrived(dataset_id, address(move.destination, path), move):
                    recorded += 1
                else:
                    already += 1
        except Exception as refused:
            failed.append((move, f"{type(refused).__name__}: {refused}"))
    return Arrivals(
        moves=counted,
        recorded=recorded,
        already=already,
        entered=tuple(entered),
        waiting=tuple(waiting),
        failed=tuple(failed),
        let_go=tuple(let_go),
    )


def record_outputs(outputs: Iterable[Output], placing: Placing) -> Outputs:
    """Record the dataset each finished process wrote, unless custody already holds it there.

    Each process is handled on its own, for the reason `record_arrivals`
    gives. Run before arrivals in a pass, so a move finishing in the same
    pass as the process before it finds what that process wrote.
    """
    counted = recorded = already = 0
    failed: list[tuple[Output, str]] = []
    for output in outputs:
        counted += 1
        held_at = address(output.place, output.path)
        try:
            if any(held == held_at for _, held in placing.under(held_at)):
                already += 1
                continue
            placing.produced(output, held_at)
            recorded += 1
        except Exception as refused:
            failed.append((output, f"{type(refused).__name__}: {refused}"))
    return Outputs(processes=counted, recorded=recorded, already=already, failed=tuple(failed))


def landed(collect: Collect, addresses: Iterable[tuple[str, str]]) -> str | None:
    """The place address a collect's scan answers to, read from where it was filed.

    Only absolute paths are read: an engine reports one, and a place
    address never is one. A path answers when it names a file directly
    inside a folder ending in the step's folder, and the place address is
    the step's folder and that file's name. None answers
    when no address does, when several name different files, since nothing
    says which one the step wrote, and when the step's output is not a
    folder or could name somewhere outside its place.
    """
    folder = collect.path
    if not folder.endswith("/") or any(
        segment in ("", ".", "..") for segment in folder[:-1].split("/")
    ):
        return None
    names: set[str] = set()
    for _, value in addresses:
        if not value.startswith("/"):
            continue
        parent, _, name = value.rpartition("/")
        if name not in ("", ".", "..") and f"{parent}/".endswith(f"/{folder}"):
            names.add(name)
    if len(names) != 1:
        return None
    return address(collect.place, f"{folder}{names.pop()}")


def record_placements(collects: Iterable[Collect], placing: Placing) -> Placements:
    """Record the place address of each scan a finished collect filed, unless custody holds it.

    Each collect is handled on its own, for the reason `record_arrivals`
    gives. Run first in a pass, so a move finishing in the same pass as
    the collect before it finds the scan that collect filed. A scan already
    holding its place address is counted without being sent again, because
    every pass meets the same finished collects.
    """
    counted = recorded = already = 0
    unfiled: list[Collect] = []
    misplaced: list[tuple[Collect, str]] = []
    failed: list[tuple[Collect, str]] = []
    for collect in collects:
        counted += 1
        try:
            filed = placing.filed(collect.step_id)
            if not filed:
                unfiled.append(collect)
                continue
            for dataset_id, addresses in filed:
                held_at = landed(collect, addresses)
                if held_at is None:
                    where = ", ".join(f"{scheme}:{value}" for scheme, value in addresses)
                    misplaced.append((collect, where))
                elif (PLACE_SCHEME, held_at) in addresses or not placing.placed(
                    dataset_id, held_at
                ):
                    already += 1
                else:
                    recorded += 1
        except Exception as refused:
            failed.append((collect, f"{type(refused).__name__}: {refused}"))
    return Placements(
        collects=counted,
        recorded=recorded,
        already=already,
        unfiled=tuple(unfiled),
        misplaced=tuple(misplaced),
        failed=tuple(failed),
    )


__all__ = [
    "AT",
    "COLLECT",
    "FROM",
    "MOVE",
    "OUTPUT",
    "PATH",
    "PLACE_SCHEME",
    "PROCESS",
    "TO",
    "Arrivals",
    "Collect",
    "Finished",
    "Move",
    "Output",
    "Outputs",
    "Placements",
    "Placing",
    "address",
    "awaits",
    "held_once",
    "inside",
    "landed",
    "place_address",
    "record_arrivals",
    "record_outputs",
    "record_placements",
]
