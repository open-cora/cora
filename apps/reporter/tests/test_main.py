"""The entrypoint's own decisions, which are the ones a run turns on.

Whether it refuses to start, what it counts, and what it exits with. The
path in between is covered by the session and relay suites; what is left
here is the wiring and the two ways a run can be over before it begins.
"""

import argparse
from collections.abc import Iterator
from gc import collect
from pathlib import Path
from signal import SIGTERM, getsignal, signal
from typing import Any, cast
from uuid import UUID
from weakref import ref

import httpx
import pytest

import reporter.__main__ as main_module
from reporter.__main__ import (
    Tally,
    dataset_leg,
    deliveries,
    drive,
    handle_for,
    main,
    poll,
    stop_on_termination,
    store_that_does_not_answer,
)
from reporter.adapters.bluesky_documents import documents_into
from reporter.adapters.http_keeper import HttpReporting
from reporter.adapters.http_store import HttpLocating
from reporter.adapters.tomoscan_records import from_tomoscan
from reporter.adapters.zmq_subscription import DecodeError
from reporter.config import ReporterConfig, from_mapping
from reporter.intents import Ignored, ReportStepRun
from reporter.outcomes import Held, Outcome, Relayed, Skipped, Unchanged
from reporter.relay import Relay
from reporter.seams import Delivery, RefusedError, UnavailableError
from reporter.session import Session
from reporter.watcher import DEFAULT_PAUSE_SECONDS
from tests._fakes import Answer, Recorder, Routed

AN_EXECUTION = UUID("01a0ba64-8f95-7ad1-a7a7-44124ff3afd5")
A_STEP = UUID("01a0ba65-df83-7501-aa5d-3e2318ef956c")
CAPTURED = Path(__file__).parent / "documents.json"


def a_config() -> ReporterConfig:
    return from_mapping({"keeper": {"base_url": "https://keeper.example", "token": "a-token"}})


def tallied(*outcomes: Outcome) -> int:
    tally = Tally()
    for outcome in outcomes:
        tally.record(outcome)
    return tally.report()


def test_a_run_with_nothing_held_succeeds() -> None:
    """The other four outcomes are the reporter working, including
    Unchanged, which is what replaying documents the keeper has seen looks like."""
    assert (
        tallied(
            Relayed(AN_EXECUTION, A_STEP, "Started"),
            Relayed(AN_EXECUTION, A_STEP, "Completed"),
            Unchanged(AN_EXECUTION, A_STEP, "Completed", "has Completed from its engine"),
            Skipped("a descriptor"),
        )
        == 0
    )


def test_a_run_holding_anything_fails() -> None:
    assert (
        tallied(
            Relayed(AN_EXECUTION, A_STEP, "Started"),
            Held("the store holds nothing for run r1", "stop"),
        )
        == 1
    )


def test_an_empty_run_succeeds() -> None:
    """Nothing to run is not a failure, and a non-zero here would make an
    empty capture look like a broken reporter."""
    assert tallied() == 0


def test_a_held_outcome_is_reported_when_it_happens(capsys: pytest.CaptureFixture[str]) -> None:
    """A subscription runs for as long as the engine does, so an alert it
    keeps until shutdown is an alert nobody reads."""
    tally = Tally()
    tally.record(Held("the store holds nothing for run r1", "stop"))

    assert "the store holds nothing for run r1" in capsys.readouterr().err


def test_a_tally_lets_go_of_every_outcome_it_counts() -> None:
    """The reason this is a counter and not a list. A subscription runs for
    as long as the engine does, and a tally that held what it counted would
    be a week of documents in memory with a summary attached."""
    tally = Tally()
    outcome = Skipped("a descriptor")
    afterwards = ref(outcome)

    tally.record(outcome)
    del outcome
    collect()

    assert tally.report() == 0
    assert afterwards() is None, "The tally is still holding an outcome it counted."


def test_a_missing_configuration_file_stops_before_any_call(tmp_path: Path) -> None:
    """Exit 2 rather than 1: nothing was attempted, so this is a usage
    problem and not a run that went wrong."""
    code = main(["--config", str(tmp_path / "absent.toml"), "--replay", str(CAPTURED)])

    assert code == 2


def test_a_malformed_configuration_stops_before_any_call(tmp_path: Path) -> None:
    path = tmp_path / "reporter.toml"
    path.write_text('[keeper]\nbase_url = "not-a-url"\n', encoding="utf-8")

    assert main(["--config", str(path), "--replay", str(CAPTURED)]) == 2


def test_a_run_needs_a_configuration_and_a_source() -> None:
    """Argparse exits rather than returning, and that is the right shape for
    a usage error. Pinned so a refactor to optional arguments is deliberate."""
    with pytest.raises(SystemExit):
        main([])


def test_a_source_is_one_or_the_other_and_never_both(tmp_path: Path) -> None:
    """Two sources would mean two streams into one session, which is not a
    thing this can do and not a thing anybody means."""
    with pytest.raises(SystemExit):
        main(
            [
                "--config",
                str(tmp_path / "absent.toml"),
                "--replay",
                str(CAPTURED),
                "--subscribe",
                "tcp://127.0.0.1:5568",
            ]
        )


def test_a_feed_and_polling_are_never_one_process(tmp_path: Path) -> None:
    """One process runs one profile: a feed loses what it misses while down
    and polling catches up, so nothing in one should be able to stop the other."""
    with pytest.raises(SystemExit):
        main(
            [
                "--config",
                str(tmp_path / "absent.toml"),
                "--records",
                "2bmb:TomoScan:",
                "--watch",
                "tomoscan",
            ]
        )


@pytest.mark.parametrize(
    "option",
    [["--arrivals"], ["--beamline", "19-bm"], ["--pause", "5"]],
    ids=["arrivals", "beamline", "pause"],
)
def test_a_polling_option_without_polling_is_refused(tmp_path: Path, option: list[str]) -> None:
    """Accepted and ignored, it would read as a feed that also polls."""
    with pytest.raises(SystemExit):
        main(["--config", str(tmp_path / "absent.toml"), "--replay", str(CAPTURED), *option])


def test_a_service_nothing_here_can_ask_is_refused(tmp_path: Path) -> None:
    with pytest.raises(SystemExit):
        main(["--config", str(tmp_path / "absent.toml"), "--watch", "a-service"])


def _no_signals(stopping: list[bool]) -> None:
    """Stands in for the handler a real process installs, which a test must not."""
    _ = stopping


def _a_log(read: int = 0, *, raising: Exception | None = None) -> type:
    """Stands in for following the keeper's log, answering the startup read or refusing it."""

    class _Log:
        def __init__(self, *arguments: Any, **settings: Any) -> None:
            _ = arguments, settings

        def catch_up(self) -> int:
            if raising is not None:
                raise raising
            return read

    return _Log


def test_polling_hands_the_loop_what_it_was_asked_for(monkeypatch: pytest.MonkeyPatch) -> None:
    """Each named far side built once, in order, a pause by default, custody
    only when asked, and the loop given the flag a signal sets."""
    built: list[str] = []
    handed: dict[str, Any] = {}

    class _Asked:
        def ending(self, reference: str) -> None:
            _ = reference

    def _far_side(named: str) -> _Asked:
        built.append(named)
        return _Asked()

    def _serve(*positional: Any, **named: Any) -> int:
        handed.update(named, placing=positional[3])
        return 0

    monkeypatch.setattr(main_module, "far_side", _far_side)
    monkeypatch.setattr(main_module, "HttpTracking", _a_log())
    monkeypatch.setattr(main_module.watcher, "serve", _serve)
    monkeypatch.setattr(main_module.watcher, "stop_on_termination", _no_signals)
    arguments = main_module._parse(  # pyright: ignore[reportPrivateUsage]
        [
            "--config",
            "reporter.toml",
            "--watch",
            "globus-transfer",
            "--watch",
            "globus-compute",
            "--watch",
            "globus-transfer",
            "--beamline",
            "19-bm",
        ]
    )

    status = poll(arguments, a_config())

    assert status == 0
    assert built == ["globus-transfer", "globus-compute"]
    assert handed["asking"] == ("globus-transfer", "globus-compute")
    assert handed["pause"] == DEFAULT_PAUSE_SECONDS
    assert handed["where"] == "19-bm"
    assert handed["placing"] is None
    assert handed["stopping"] == [False]


def test_polling_records_arrivals_only_when_asked(monkeypatch: pytest.MonkeyPatch) -> None:
    handed: dict[str, Any] = {}

    def _serve(*positional: Any, **named: Any) -> int:
        _ = named
        handed["placing"] = positional[3]
        return 0

    def _far_side(named: str) -> object:
        _ = named
        return object()

    monkeypatch.setattr(main_module, "far_side", _far_side)
    monkeypatch.setattr(main_module, "HttpTracking", _a_log())
    monkeypatch.setattr(main_module.watcher, "serve", _serve)
    monkeypatch.setattr(main_module.watcher, "stop_on_termination", _no_signals)
    arguments = main_module._parse(  # pyright: ignore[reportPrivateUsage]
        ["--config", "reporter.toml", "--watch", "tomoscan", "--arrivals"]
    )

    poll(arguments, a_config())

    assert handed["placing"] is not None


def _poll_with_log(monkeypatch: pytest.MonkeyPatch, log: type, served: list[bool]) -> int:
    def _serve(*positional: Any, **named: Any) -> int:
        _ = positional, named
        served.append(True)
        return 0

    def _far_side(named: str) -> object:
        _ = named
        return object()

    monkeypatch.setattr(main_module, "far_side", _far_side)
    monkeypatch.setattr(main_module, "HttpTracking", log)
    monkeypatch.setattr(main_module.watcher, "serve", _serve)
    monkeypatch.setattr(main_module.watcher, "stop_on_termination", _no_signals)
    arguments = main_module._parse(  # pyright: ignore[reportPrivateUsage]
        ["--config", "reporter.toml", "--watch", "tomoscan"]
    )
    return poll(arguments, a_config())


def test_a_poller_refused_the_keepers_log_stops_at_startup_naming_the_grant(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """A refusal stays a refusal, so a loop whose every pass fails would only hide it."""
    served: list[bool] = []
    refused = RefusedError("GET /events: 403 not granted")

    status = _poll_with_log(monkeypatch, _a_log(raising=refused), served)

    assert status == 2
    assert served == []
    assert "ReadEventLog" in capsys.readouterr().err


def test_a_poller_whose_keeper_does_not_answer_at_startup_starts_and_says_so(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """An unreachable keeper is not configuration: the first pass reads the log instead."""
    served: list[bool] = []
    unreachable = UnavailableError("GET /events: connection refused")

    status = _poll_with_log(monkeypatch, _a_log(raising=unreachable), served)

    assert status == 0
    assert served == [True]
    assert "could not be read yet" in capsys.readouterr().err


def test_a_poller_says_how_much_of_the_log_it_read_before_its_first_pass(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    served: list[bool] = []

    _poll_with_log(monkeypatch, _a_log(283), served)

    assert "read 283 events from the keeper's log" in capsys.readouterr().out


ENDED_SCAN = (
    "ended",
    {
        "execution_id": "01a0f013-ce25-7670-8ffb-217d13a9318b",
        "step_id": "01a0f013-ce25-7670-8ffb-218fa11f5741",
        "status": "Scan complete",
        "file": "/local1/scan_007.h5",
        "origin": "corasim2bmb:TomoScan:StartScan",
    },
)
"""One delivery in the shape a TomoScan server's records produce."""


class _Recording:
    """A session that keeps what it was asked to do instead of doing it."""

    def __init__(self) -> None:
        self.intents: list[Any] = []

    def act(self, intent: Any) -> Any:
        self.intents.append(intent)
        return intent


def _source_arguments(**chosen: Any) -> argparse.Namespace:
    settings: dict[str, Any] = {"replay": None, "records": None, "subscribe": None, "prefix": ""}
    settings.update(chosen)
    return argparse.Namespace(**settings)


def test_a_record_prefix_is_a_third_source_and_excludes_the_others(tmp_path: Path) -> None:
    """A TomoScan beamline publishes no documents, so records are a source.

    In the same exclusive group as the other two, because two streams
    into one session is not a thing this can do.
    """
    with pytest.raises(SystemExit):
        main(
            [
                "--config",
                str(tmp_path / "absent.toml"),
                "--records",
                "2bmb:TomoScan:",
                "--subscribe",
                "tcp://127.0.0.1:5568",
            ]
        )


def test_a_record_prefix_reads_from_the_engine_rather_than_a_socket() -> None:
    """Which of the three sources the argument chose.

    Checked by which generator comes back rather than by running it,
    because opening it would dial Channel Access and the question here
    is about the choice.
    """
    chosen = cast("Any", deliveries(_source_arguments(records="corasim2bmb:TomoScan:")))

    assert chosen.gi_code is from_tomoscan.__code__


def test_a_record_delivery_read_through_the_document_grammar_reports_nothing() -> None:
    """The pairing that would look like a working reporter if it were wrong.

    The two handles are shown disagreeing about the same delivery. The
    record one produces something to report. The document one does not
    even call it unreadable: there is no rule for a document named
    `ended`, so it is `Ignored`, which is the outcome meaning nothing
    was owed. A reporter wired to the second would run, hold nothing,
    report nothing and exit zero, and the tally would look like a quiet
    shift. That is why the choice is somewhere a test can reach rather
    than inline in `main`.
    """
    records, documents = _Recording(), _Recording()

    handle_for(_source_arguments(records="p:"), cast("Session", records))(*ENDED_SCAN)
    handle_for(_source_arguments(subscribe="tcp://x"), cast("Session", documents))(*ENDED_SCAN)

    assert isinstance(records.intents[0], ReportStepRun)
    assert isinstance(documents.intents[0], Ignored)


def test_a_prefix_without_a_subscription_is_refused(tmp_path: Path) -> None:
    """It selects among publishers, so on a replay it would silently do
    nothing, which is the failure mode worth refusing."""
    with pytest.raises(SystemExit):
        main(
            [
                "--config",
                str(tmp_path / "absent.toml"),
                "--replay",
                str(CAPTURED),
                "--prefix",
                "beam",
            ]
        )


def test_a_service_managers_stop_signal_becomes_an_interrupt() -> None:
    """SIGTERM is how a daemon is stopped, and the default for it skips the
    one shutdown where the relay drains what it is still holding."""
    was = getsignal(SIGTERM)
    try:
        stop_on_termination()
        installed = getsignal(SIGTERM)
        assert callable(installed)
        with pytest.raises(KeyboardInterrupt):
            installed(SIGTERM, None)
    finally:
        signal(SIGTERM, was)


def an_idle_relay() -> Relay:
    """A relay that is never started, so `submit` only queues.

    Enough for the loop below, which is about how a stream ends rather
    than about what happens to the documents in it.
    """
    config = a_config()
    handle = documents_into(Session(HttpReporting(Routed(), config.base_url, config.token)))
    return Relay(handle, lambda _: None)


def unreadable() -> Iterator[Delivery]:
    yield ("start", {"uid": "r1"})
    raise DecodeError("the payload of a 'stop' frame is not msgpack")


def test_a_stream_this_cannot_read_ends_the_run_and_says_why() -> None:
    """One frame it cannot decode means every frame, because a publisher
    encodes them all the same way. Carrying on would drop every run on the
    stream while looking like a reporter that was working."""
    assert drive(unreadable(), an_idle_relay()) == "the payload of a 'stop' frame is not msgpack"


def test_a_stream_that_simply_ends_is_not_a_problem() -> None:
    assert drive(iter([]), an_idle_relay()) is None


# The store's own startup check, which is the second thing that can be over
# before a run begins.


def a_store_config(**overrides: str) -> ReporterConfig:
    return from_mapping(
        {
            "keeper": {"base_url": "https://keeper.example", "token": "a-token"},
            "dataset": {"external_ref_scheme": "tiled-node-path"},
            "store": {
                "base_url": "https://store.example",
                "root": "raw",
                **overrides,
            },
        }
    )


def test_neither_table_means_neither_capability_and_nothing_to_check() -> None:
    """Record runs, say nothing about data, and do not look anything up."""
    config = a_config()

    assert dataset_leg(Recorder([]), config) == (None, None)
    assert store_that_does_not_answer(None, config) is None


def test_a_scheme_without_a_store_files_and_never_locates() -> None:
    """The TomoScan shape, which the single table could not express.

    Its engine answers with the path it wrote, so there is an address to
    file and nothing to ask anyone. Nothing is probed at startup either,
    because the probe is the store's and there is no store.
    """
    config = from_mapping(
        {
            "keeper": {"base_url": "https://keeper.example", "token": "a-token"},
            "dataset": {"external_ref_scheme": "posix-file"},
        }
    )

    filing, locating = dataset_leg(Recorder([]), config)

    assert filing is not None
    assert locating is None
    assert store_that_does_not_answer(locating, config) is None


def test_a_configured_store_produces_both_capabilities_over_one_client() -> None:
    filing, locating = dataset_leg(Recorder([]), a_store_config())

    assert isinstance(locating, HttpLocating)
    assert filing is not None


def test_a_store_that_answers_leaves_nothing_to_report() -> None:
    """It is asked for a run that cannot exist, so an empty store passes."""
    config = a_store_config()
    _, lookup = dataset_leg(Recorder([Answer(404, text="not found")]), config)

    assert store_that_does_not_answer(lookup, config) is None


def test_a_store_that_refuses_stops_the_run_and_names_the_store() -> None:
    config = a_store_config()
    _, lookup = dataset_leg(Recorder([Answer(403, text="not permitted")]), config)

    unreachable = store_that_does_not_answer(lookup, config)

    assert unreachable is not None
    assert "https://store.example" in unreachable
    assert "403" in unreachable


def test_a_store_that_cannot_be_reached_at_all_stops_the_run() -> None:
    """Worth refusing to start over, because the alternative is a reporter
    that relays every report and quietly files no data."""

    class Unreachable:
        def get(self, url: str) -> Answer:
            raise httpx.ConnectError(f"nothing is listening on {url}")

        def post(self, url: str, **_: Any) -> Answer:
            raise AssertionError("the probe reads, it does not write")

    config = a_store_config()
    _, lookup = dataset_leg(Unreachable(), config)

    unreachable = store_that_does_not_answer(lookup, config)

    assert unreachable is not None
    assert "did not answer" in unreachable
