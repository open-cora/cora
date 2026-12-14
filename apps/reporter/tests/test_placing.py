"""Where a finished scan landed, what a move carried, what a process wrote, and what a pass records.

`inside` is the rule for carried: the moved path itself, or anything under
it when the path names a folder, and never part of a folder. `landed` is
the rule for where a scan went: the step's folder and the name of the file
it was filed at, whatever root that folder sat under. The pass is checked
against a custody that is a double, because what matters is which datasets
it asks to record where, and that a refusal for one step does not stop the
next.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import TYPE_CHECKING
from uuid import UUID, uuid4

import pytest

from reporter.placing import (
    Collect,
    Finished,
    Move,
    Output,
    inside,
    landed,
    place_address,
    record_arrivals,
    record_outputs,
    record_placements,
)
from reporter.watcher import place_once

if TYPE_CHECKING:
    from reporter.watching import Handover


def _move(
    path: str = "results/scan_0006.h5/", origin: str = "alcf", destination: str = "19-bm"
) -> Move:
    return Move(
        execution_id=uuid4(), step_id=uuid4(), path=path, origin=origin, destination=destination
    )


@dataclass
class _Custody:
    """Custody as dictionaries: what each dataset holds, what each step filed, what was recorded.

    `held` is each dataset's place addresses and `engine` the addresses an
    engine reported it at, which a scan is filed under. `placings` is every
    place address asked for, whether or not the dataset already held it.
    """

    held: dict[UUID, list[str]] = field(default_factory=dict[UUID, list[str]])
    recorded: list[tuple[UUID, str, UUID]] = field(default_factory=list[tuple[UUID, str, UUID]])
    made: list[tuple[UUID, str]] = field(default_factory=list[tuple[UUID, str]])
    refusing: set[str] = field(default_factory=set[str])
    engine: dict[UUID, list[str]] = field(default_factory=dict[UUID, list[str]])
    filings: dict[UUID, list[UUID]] = field(default_factory=dict[UUID, list[UUID]])
    placings: list[tuple[UUID, str]] = field(default_factory=list[tuple[UUID, str]])
    entries: list[tuple[UUID, str]] = field(default_factory=list[tuple[UUID, str]])

    def under(self, prefix: str) -> list[tuple[UUID, str]]:
        if prefix in self.refusing:
            raise RuntimeError("not granted that command")
        return [
            (dataset_id, held)
            for dataset_id, addresses in self.held.items()
            for held in addresses
            if held.startswith(prefix)
        ]

    def arrived(self, dataset_id: UUID, held_at: str, move: Move) -> bool:
        if held_at in self.held.setdefault(dataset_id, []):
            return False
        self.held[dataset_id].append(held_at)
        self.recorded.append((dataset_id, held_at, move.step_id))
        return True

    def produced(self, output: Output, held_at: str) -> UUID:
        dataset_id = uuid4()
        self.held[dataset_id] = [held_at]
        self.made.append((output.step_id, held_at))
        return dataset_id

    def entered(self, move: Move, held_at: str) -> UUID:
        dataset_id = uuid4()
        self.held[dataset_id] = [held_at]
        self.entries.append((move.step_id, held_at))
        return dataset_id

    def filed(self, step_id: UUID) -> list[tuple[UUID, list[tuple[str, str]]]]:
        if str(step_id) in self.refusing:
            raise RuntimeError("not granted that command")
        return [
            (
                dataset_id,
                [("posix-file", value) for value in self.engine.get(dataset_id, [])]
                + [("place", held) for held in self.held.get(dataset_id, [])],
            )
            for dataset_id in self.filings.get(step_id, [])
        ]

    def placed(self, dataset_id: UUID, held_at: str) -> bool:
        self.placings.append((dataset_id, held_at))
        if held_at in self.held.setdefault(dataset_id, []):
            return False
        self.held[dataset_id].append(held_at)
        return True

    def file(self, collect: Collect, *engine: str) -> UUID:
        """A scan a feed filed against the collect's step, at the addresses its engine reported."""
        dataset_id = uuid4()
        self.engine[dataset_id] = list(engine)
        self.filings.setdefault(collect.step_id, []).append(dataset_id)
        return dataset_id


def _output(path: str = "analysis/scan_0006_rec/", place: str = "alcf") -> Output:
    return Output(execution_id=uuid4(), step_id=uuid4(), place=place, path=path)


def _collect(path: str = "runs/p7/", place: str = "19-bm") -> Collect:
    return Collect(execution_id=uuid4(), step_id=uuid4(), place=place, path=path)


@dataclass
class _Tracking:
    """The record as one pass's worth of finished work."""

    found: Finished

    def handovers(self) -> list[Handover]:
        return []

    def finished(self) -> Finished:
        return self.found


@pytest.mark.parametrize(
    ("held", "path", "expected"),
    [
        ("alcf:results/scan_0006.h5/", "results/scan_0006.h5/", "results/scan_0006.h5/"),
        (
            "alcf:results/scan_0006.h5/recon_00001.tiff",
            "results/scan_0006.h5/",
            "results/scan_0006.h5/recon_00001.tiff",
        ),
        ("alcf:raw/scan_0006.h5", "raw/scan_0006.h5", "raw/scan_0006.h5"),
        ("alcf:raw/scan_0006.h5.bak", "raw/scan_0006.h5", None),
        ("alcf:results/scan_0006.h5x/", "results/scan_0006.h5/", None),
        ("alcf:results/scan_0006.h5/", "results/scan_0006.h5/recon_00001.tiff", None),
        ("19-bm:results/scan_0006.h5/", "results/scan_0006.h5/", None),
    ],
    ids=[
        "the-folder-itself",
        "under-the-folder",
        "the-file-itself",
        "a-longer-name-is-not-the-file",
        "a-sibling-sharing-a-prefix",
        "part-of-a-folder",
        "another-place",
    ],
)
def test_an_address_counts_as_carried_only_when_it_lay_inside_what_moved(
    held: str, path: str, expected: str | None
) -> None:
    assert inside(held, _move(path=path)) == expected


def test_a_finished_folder_move_records_every_dataset_under_it_at_the_same_path() -> None:
    first, second, elsewhere = uuid4(), uuid4(), uuid4()
    custody = _Custody(
        held={
            first: ["alcf:results/a.h5/"],
            second: ["alcf:results/b.h5/"],
            elsewhere: ["alcf:raw/c.h5"],
        }
    )

    arrivals = record_arrivals([_move(path="results/")], custody)

    assert sorted(held_at for _, held_at, _ in custody.recorded) == [
        "19-bm:results/a.h5/",
        "19-bm:results/b.h5/",
    ]
    assert (arrivals.moves, arrivals.recorded, arrivals.already) == (1, 2, 0)


def test_the_arrival_names_the_move_as_the_work_that_made_the_copy() -> None:
    dataset_id = uuid4()
    custody = _Custody(held={dataset_id: ["alcf:results/scan_0006.h5/"]})
    move = _move()

    record_arrivals([move], custody)

    assert custody.recorded == [(dataset_id, "19-bm:results/scan_0006.h5/", move.step_id)]


def test_a_move_met_again_records_nothing_new_and_counts_what_was_already_there() -> None:
    custody = _Custody(held={uuid4(): ["alcf:results/scan_0006.h5/"]})
    move = _move()

    record_arrivals([move], custody)
    again = record_arrivals([move], custody)

    assert (again.recorded, again.already) == (0, 1)
    assert len(custody.recorded) == 1


def test_a_move_custody_holds_nothing_under_enters_custody_against_its_own_step() -> None:
    custody, move = _Custody(), _move(path="logs/run_0006/")

    arrivals = record_arrivals([move], custody)

    assert arrivals.entered == (move,)
    assert custody.entries == [(move.step_id, "alcf:logs/run_0006/")]
    assert [(held, step) for _, held, step in custody.recorded] == [
        ("19-bm:logs/run_0006/", move.step_id)
    ]
    assert arrivals.recorded == 1


def test_a_pass_meeting_an_entered_move_again_registers_nothing_more() -> None:
    custody, move = _Custody(), _move(path="data/hand_0001.h5")

    record_arrivals([move], custody)
    again = record_arrivals([move], custody)

    assert len(custody.entries) == 1
    assert (again.entered, again.recorded, again.already) == ((), 0, 1)


def test_a_move_into_the_folder_of_an_unfiled_collect_waits_rather_than_entering() -> None:
    custody, collect = _Custody(), _collect(path="runs/p7/", place="19-bm")
    move = _move(path="runs/p7/scan_047.h5", origin="19-bm", destination="alcf")

    arrivals = record_arrivals([move], custody, [collect])

    assert arrivals.waiting == (move,)
    assert (arrivals.entered, custody.entries, custody.recorded) == ((), [], [])


def test_a_move_holding_the_whole_folder_of_an_unfiled_collect_waits_too() -> None:
    custody, collect = _Custody(), _collect(path="runs/p7/", place="19-bm")
    move = _move(path="runs/", origin="19-bm", destination="alcf")

    arrivals = record_arrivals([move], custody, [collect])

    assert arrivals.waiting == (move,)
    assert custody.entries == []


@pytest.mark.parametrize(
    ("path", "origin"),
    [("runs/p8/scan_001.h5", "19-bm"), ("runs/p7/scan_047.h5", "alcf"), ("runs/p", "19-bm")],
)
def test_a_move_outside_an_unfiled_collects_folder_still_enters(path: str, origin: str) -> None:
    custody, collect = _Custody(), _collect(path="runs/p7/", place="19-bm")
    move = _move(path=path, origin=origin, destination="elsewhere")

    arrivals = record_arrivals([move], custody, [collect])

    assert arrivals.entered == (move,)
    assert custody.entries == [(move.step_id, f"{origin}:{path}")]


@pytest.mark.parametrize(
    ("path", "once"),
    [
        ("cora_test/probe.txt", "alcf:cora_test/probe.txt"),
        ("cora_test/probe.txt", "19-bm:cora_test/probe.txt"),
        ("cora_test/", "alcf:cora_test/handoff.bin"),
        ("cora_test/", "19-bm:cora_test/handoff.bin"),
    ],
    ids=[
        "the-file-where-it-left",
        "the-file-where-it-arrived",
        "inside-where-it-left",
        "inside-where-it-arrived",
    ],
)
def test_a_move_whose_data_custody_held_once_and_let_go_enters_nothing(
    path: str, once: str
) -> None:
    custody, move = _Custody(), _move(path=path, origin="alcf", destination="19-bm")

    arrivals = record_arrivals([move], custody, once_held=[once])

    assert arrivals.let_go == (move,)
    assert (arrivals.entered, custody.entries, custody.recorded) == ((), [], [])


@pytest.mark.parametrize(
    "once",
    ["elsewhere:cora_test/probe.txt", "alcf:cora_test/probe.txt.bak", "alcf:cora_test/"],
    ids=["another-place", "a-longer-name", "the-folder-around-it"],
)
def test_data_custody_held_beside_a_move_does_not_keep_it_out(once: str) -> None:
    custody, move = (
        _Custody(),
        _move(path="cora_test/probe.txt", origin="alcf", destination="19-bm"),
    )

    arrivals = record_arrivals([move], custody, once_held=[once])

    assert arrivals.entered == (move,)
    assert arrivals.let_go == ()


def test_a_pass_reads_what_custody_once_held_from_the_record_it_was_given() -> None:
    custody, move = _Custody(), _move(path="cora_test/probe.txt", origin="alcf")

    _, _, arrivals = place_once(
        _Tracking(
            Finished(moves=(move,), outputs=(), once_held=frozenset({"alcf:cora_test/probe.txt"}))
        ),
        custody,
    )

    assert arrivals.let_go == (move,)
    assert custody.entries == []


def test_a_pass_holds_back_a_move_of_a_scan_its_feed_has_not_filed_yet() -> None:
    custody, collect = _Custody(), _collect(path="runs/p7/", place="19-bm")
    move = _move(path="runs/p7/scan_047.h5", origin="19-bm", destination="alcf")

    placements, _, arrivals = place_once(
        _Tracking(Finished(moves=(move,), outputs=(), collects=(collect,))), custody
    )

    assert placements.unfiled == (collect,)
    assert arrivals.waiting == (move,)
    assert custody.entries == []


def test_a_refusal_for_one_move_is_reported_and_the_next_move_is_still_recorded() -> None:
    dataset_id = uuid4()
    custody = _Custody(held={dataset_id: ["alcf:results/b.h5/"]}, refusing={"alcf:results/a.h5/"})
    refused, recorded = _move(path="results/a.h5/"), _move(path="results/b.h5/")

    arrivals = record_arrivals([refused, recorded], custody)

    assert [move for move, _ in arrivals.failed] == [refused]
    assert "not granted" in arrivals.failed[0][1]
    assert custody.recorded == [(dataset_id, "19-bm:results/b.h5/", recorded.step_id)]


def test_a_finished_process_is_recorded_at_its_output_folder_in_its_place() -> None:
    custody, output = _Custody(), _output()

    outputs = record_outputs([output], custody)

    assert custody.made == [(output.step_id, "alcf:analysis/scan_0006_rec/")]
    assert (outputs.processes, outputs.recorded, outputs.already) == (1, 1, 0)


def test_a_process_met_again_is_counted_as_already_recorded_and_not_registered_twice() -> None:
    custody, output = _Custody(), _output()

    record_outputs([output], custody)
    again = record_outputs([output], custody)

    assert len(custody.made) == 1
    assert (again.recorded, again.already) == (0, 1)


def test_an_output_folder_with_only_a_file_under_it_held_is_still_recorded() -> None:
    custody = _Custody(held={uuid4(): ["alcf:analysis/scan_0006_rec/recon_00000.tiff"]})

    outputs = record_outputs([_output()], custody)

    assert outputs.recorded == 1


def test_a_refusal_for_one_process_is_reported_and_the_next_process_is_still_recorded() -> None:
    refused, recorded = _output("analysis/a_rec/"), _output("analysis/b_rec/")
    custody = _Custody(refusing={"alcf:analysis/a_rec/"})

    outputs = record_outputs([refused, recorded], custody)

    assert [output for output, _ in outputs.failed] == [refused]
    assert custody.made == [(recorded.step_id, "alcf:analysis/b_rec/")]


def test_a_move_finishing_in_the_pass_its_process_did_carries_what_the_process_wrote() -> None:
    output = _output("analysis/scan_0006_rec/")
    move = _move(path="analysis/scan_0006_rec/", origin="alcf", destination="19-bm")
    custody = _Custody()

    _, outputs, arrivals = place_once(
        _Tracking(Finished(moves=(move,), outputs=(output,))), custody
    )

    assert (outputs.recorded, arrivals.recorded) == (1, 1)
    assert [held for _, held, _ in custody.recorded] == ["19-bm:analysis/scan_0006_rec/"]


@pytest.mark.parametrize("folder", ["/data/cora/", "/data/cora"])
def test_a_path_inside_a_place_answers_to_that_place_at_what_follows(folder: str) -> None:
    assert place_address("/data/cora/runs/p7/scan_047.h5", {"19-bm": folder}) == (
        "19-bm:runs/p7/scan_047.h5"
    )


@pytest.mark.parametrize(
    "path",
    [
        "/elsewhere/scan_047.h5",
        "/data/cora/",
        "/data/cora",
        "/data/cora-other/scan_047.h5",
        "/data/cora/../etc/passwd",
        "/data/cora//scan_047.h5",
        "/data/cora/./scan_047.h5",
        "scan_047.h5",
    ],
)
def test_a_path_not_strictly_inside_a_place_answers_to_none(path: str) -> None:
    assert place_address(path, {"19-bm": "/data/cora/"}) is None


def test_the_deepest_of_two_nested_places_is_the_one_a_path_answers_to() -> None:
    places = {"19-bm": "/data/cora/", "runs": "/data/cora/runs/"}

    assert place_address("/data/cora/runs/p7/scan_047.h5", places) == "runs:p7/scan_047.h5"
    assert place_address("/data/cora/other/scan_047.h5", places) == "19-bm:other/scan_047.h5"


def test_no_places_means_no_path_answers_to_one() -> None:
    assert place_address("/data/cora/runs/scan_047.h5", {}) is None


@pytest.mark.parametrize(
    ("addresses", "expected"),
    [
        ([("posix-file", "/data/cora/runs/p7/scan_047.h5")], "19-bm:runs/p7/scan_047.h5"),
        ([("posix-file", "/runs/p7/scan_047.h5")], "19-bm:runs/p7/scan_047.h5"),
        (
            [
                ("posix-file", "/data/cora/runs/p7/scan_047.h5"),
                ("posix-file", "/archive/2026/runs/p7/scan_047.h5"),
            ],
            "19-bm:runs/p7/scan_047.h5",
        ),
        ([("posix-file", "/data/cora/runs/p7/sub/scan_047.h5")], None),
        ([("posix-file", "/data/cora/xruns/p7/scan_047.h5")], None),
        ([("posix-file", "/data/cora/runs/p8/scan_047.h5")], None),
        ([("posix-file", "/data/cora/runs/p7/")], None),
        ([("posix-file", "data/cora/runs/p7/scan_047.h5")], None),
        ([("place", "alcf:mirror/runs/p7/scan_047.h5")], None),
        (
            [
                ("posix-file", "/data/cora/runs/p7/scan_047.h5"),
                ("posix-file", "/data/cora/runs/p7/scan_048.h5"),
            ],
            None,
        ),
    ],
    ids=[
        "a-file-in-the-folder-under-any-root",
        "a-file-in-the-folder-under-the-root-itself",
        "two-addresses-naming-one-file",
        "a-file-in-a-subfolder",
        "a-folder-sharing-a-suffix",
        "another-folder",
        "the-folder-itself",
        "a-relative-path",
        "only-a-copy-at-another-place",
        "two-addresses-naming-two-files",
    ],
)
def test_a_scan_answers_to_its_step_folder_and_file_name_only_when_filed_directly_inside_it(
    addresses: list[tuple[str, str]], expected: str | None
) -> None:
    assert landed(_collect(), addresses) == expected


@pytest.mark.parametrize(
    ("path", "filed"),
    [
        ("runs/p7", "/data/cora/runs/p7/scan_047.h5"),
        ("runs/../p7/", "/data/cora/runs/../p7/scan_047.h5"),
        ("runs//p7/", "/data/cora/runs//p7/scan_047.h5"),
        ("/", "/data/cora//scan_047.h5"),
    ],
    ids=["no-trailing-slash", "a-parent-segment", "an-empty-segment", "the-root"],
)
def test_a_step_output_that_is_not_a_folder_inside_its_place_places_nothing(
    path: str, filed: str
) -> None:
    assert landed(_collect(path=path), [("posix-file", filed)]) is None


def test_a_finished_collect_records_its_scan_at_the_step_folder_and_the_filed_file_name() -> None:
    custody, collect = _Custody(), _collect()
    dataset_id = custody.file(collect, "/data/cora/runs/p7/scan_047.h5")

    placements = record_placements([collect], custody)

    assert custody.placings == [(dataset_id, "19-bm:runs/p7/scan_047.h5")]
    assert (placements.collects, placements.recorded, placements.already) == (1, 1, 0)


def test_a_scan_already_holding_its_place_address_is_counted_and_not_sent_again() -> None:
    custody, collect = _Custody(), _collect()
    dataset_id = custody.file(collect, "/data/cora/runs/p7/scan_047.h5")
    custody.held[dataset_id] = ["19-bm:runs/p7/scan_047.h5"]

    placements = record_placements([collect], custody)

    assert custody.placings == []
    assert (placements.recorded, placements.already) == (0, 1)


def test_a_collect_custody_holds_nothing_filed_against_is_reported_as_unfiled() -> None:
    collect = _collect()

    placements = record_placements([collect], _Custody())

    assert placements.unfiled == (collect,)
    assert placements.recorded == 0


def test_a_scan_filed_outside_its_step_folder_is_reported_with_where_it_was_filed() -> None:
    custody, collect = _Custody(), _collect()
    custody.file(collect, "/data/cora/runs/p8/scan_047.h5")

    placements = record_placements([collect], custody)

    assert placements.misplaced == ((collect, "posix-file:/data/cora/runs/p8/scan_047.h5"),)
    assert custody.placings == []


def test_a_refusal_for_one_collect_is_reported_and_the_next_collect_is_still_placed() -> None:
    refused, placed = _collect("runs/p7/"), _collect("runs/p8/")
    custody = _Custody(refusing={str(refused.step_id)})
    custody.file(refused, "/data/cora/runs/p7/scan_047.h5")
    dataset_id = custody.file(placed, "/data/cora/runs/p8/scan_048.h5")

    placements = record_placements([refused, placed], custody)

    assert [collect for collect, _ in placements.failed] == [refused]
    assert "not granted" in placements.failed[0][1]
    assert custody.placings == [(dataset_id, "19-bm:runs/p8/scan_048.h5")]


def test_a_move_finishing_in_the_pass_its_collect_did_carries_the_scan_the_collect_filed() -> None:
    custody, collect = _Custody(), _collect("runs/p7/")
    dataset_id = custody.file(collect, "/data/cora/runs/p7/scan_047.h5")
    move = _move(path="runs/p7/", origin="19-bm", destination="alcf")

    placements, _, arrivals = place_once(
        _Tracking(Finished(moves=(move,), outputs=(), collects=(collect,))), custody
    )

    assert (placements.recorded, arrivals.recorded) == (1, 1)
    assert custody.recorded == [(dataset_id, "alcf:runs/p7/scan_047.h5", move.step_id)]
