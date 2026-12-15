"""What the batch job profile sends the facility's IRI API, and what it makes of the answers.

`infra/computing/batch_jobs.py` imports an HTTP library and the facility's
token store, so it is loaded with both stood in for and handed a client
that records every request and answers from a script. Nothing here
reaches a network. What is under test is the job a step becomes, the
order the facility is asked in, and how its words map onto a walk's.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

import pytest

from conductor.adapters.globus_process import (
    APPLIED_SETUP,
    FAILED,
    SUCCEEDED,
    ComputeError,
    GlobusProcess,
    ProcessRefusedError,
)
from conductor.seams import (
    PLACE_UNAVAILABLE,
    AccessRefusedError,
    NoAnswerError,
    PlaceUnavailableError,
    WorkHandedOffError,
)
from tests import _profiles

API = "https://iri.example.org/api/v2"
RESOURCE = "a-resource"
JOB = "1234.pbs"
SCRIPT = "/project/code/run_levels.pbs"
PLACE = "/project/imaging/19BM"


@dataclass
class _Answer:
    status_code: int
    body: Any = None

    def json(self) -> Any:
        if self.body is None:
            raise ValueError("no body")
        return self.body


@dataclass
class _Client:
    """An HTTP client answering from a script, keeping every request it was sent."""

    posts: list[Any] = field(default_factory=list[Any])
    gets: list[Any] = field(default_factory=list[Any])
    deletes: list[Any] = field(default_factory=list[Any])
    sent: list[tuple[str, str, dict[str, Any]]] = field(
        default_factory=list[tuple[str, str, dict[str, Any]]]
    )

    def post(self, url: str, **given: Any) -> Any:
        self.sent.append(("POST", url, given))
        return self._next(self.posts)

    def get(self, url: str, **given: Any) -> Any:
        self.sent.append(("GET", url, given))
        return self._next(self.gets)

    def delete(self, url: str, **given: Any) -> Any:
        self.sent.append(("DELETE", url, given))
        return self._next(self.deletes)

    @staticmethod
    def _next(script: list[Any]) -> Any:
        answer = script.pop(0)
        if isinstance(answer, Exception):
            raise answer
        return answer


UP = _Answer(200, {"current_status": "up"})


@pytest.fixture
def profile(monkeypatch: pytest.MonkeyPatch) -> Any:
    """The batch job profile, loaded with the libraries it imports stood in for."""
    return _profiles.load(_profiles.BATCH, _profiles.BATCH_IMPORTS, monkeypatch)


def _no_pause(_: float) -> None:
    return None


def _built_client(**_: object) -> _Client:
    return _Client()


def _jobs(profile: Any, client: _Client, token: Any = lambda: "a-token") -> Any:
    return profile.IriJobs(
        client=client,
        token=token,
        api=API,
        resource=RESOURCE,
        account="a-project",
        queue="demand",
        nodes=54,
        walltime=7200,
        filesystems="home:eagle",
        pause=_no_pause,
    )


def _submitted(profile: Any, client: _Client, settings: dict[str, object] | None = None) -> str:
    return _jobs(profile, client).submit(
        source_path=f"{PLACE}/2026-12/exp/data/",
        settings=settings if settings is not None else {"script": SCRIPT, "levels": 3},
        label="cora e1 s1",
        output_path=f"{PLACE}/2026-12/exp/analysis/levels/",
    )


def test_a_submitted_job_is_named_by_its_resource_and_the_id_the_facility_gave_it(
    profile: Any,
) -> None:
    client = _Client(posts=[_Answer(200, {"id": JOB})], gets=[UP])

    assert _submitted(profile, client) == f"iri|{RESOURCE}|{JOB}"
    assert [(method, url) for method, url, _ in client.sent] == [
        ("GET", f"{API}/status/resources/{RESOURCE}"),
        ("POST", f"{API}/compute/job/{RESOURCE}"),
    ]


def test_a_job_carries_the_deployments_allocation_and_the_setups_program(profile: Any) -> None:
    client = _Client(posts=[_Answer(200, {"id": JOB})], gets=[UP])
    _submitted(profile, client)

    _, _, given = client.sent[1]
    spec = given["json"]
    assert given["headers"]["Authorization"] == "Bearer a-token"
    assert spec["name"] == "cora-e1-s1"
    assert spec["resources"] == {"node_count": 54}
    assert spec["attributes"] == {
        "duration": 7200,
        "queue_name": "demand",
        "account": "a-project",
        "custom_attributes": {"filesystems": "home:eagle"},
    }
    assert spec["environment"] == {
        "CORA_INPUT_PATH": f"{PLACE}/2026-12/exp/data/",
        "CORA_OUTPUT_PATH": f"{PLACE}/2026-12/exp/analysis/levels/",
    }
    assert spec["stdout_path"] == f"{PLACE}/2026-12/exp/analysis/levels/pbs.out"
    assert spec["stderr_path"] == f"{PLACE}/2026-12/exp/analysis/levels/pbs.err"
    assert spec["executable"] == "/bin/bash"
    flag, command = spec["arguments"]
    assert flag == "-lc"
    assert command == (
        f"mkdir -p {PLACE}/2026-12/exp/analysis/levels && cd {PLACE}/2026-12/exp/analysis/levels "
        f"&& {SCRIPT} --levels 3 >job.out 2>job.err"
    )


@pytest.mark.parametrize("script", [None, "run_levels.pbs", 7])
def test_a_setup_naming_no_absolute_program_is_refused_before_anything_is_asked(
    profile: Any, script: object
) -> None:
    client = _Client()
    settings: dict[str, object] = {"levels": 3} if script is None else {"script": script}

    with pytest.raises(ProcessRefusedError, match="absolute path"):
        _submitted(profile, client, settings)
    assert client.sent == []


@pytest.mark.parametrize("answer", [_Answer(200, {"current_status": "down"}), _Answer(503)])
def test_a_resource_down_or_unreadable_is_refused_as_unavailable_before_submitting(
    profile: Any, answer: _Answer
) -> None:
    client = _Client(gets=[answer])

    with pytest.raises(PlaceUnavailableError):
        _submitted(profile, client)
    assert [method for method, _, _ in client.sent] == ["GET"]


@pytest.mark.parametrize("status", [401, 403])
def test_a_submission_the_facility_refuses_this_account_fails_as_access_refused(
    profile: Any, status: int
) -> None:
    client = _Client(posts=[_Answer(status, {"detail": "no allocation"})], gets=[UP])

    with pytest.raises(AccessRefusedError, match="no allocation"):
        _submitted(profile, client)


def test_a_token_the_store_cannot_hand_out_fails_as_access_refused(profile: Any) -> None:
    def expired() -> str:
        raise RuntimeError("log in again")

    client = _Client(gets=[UP])
    with pytest.raises(AccessRefusedError, match="log in again"):
        _jobs(profile, client, token=expired).submit(
            source_path=f"{PLACE}/in/",
            settings={"script": SCRIPT},
            label=None,
            output_path=f"{PLACE}/out/",
        )


def test_an_unanswered_submission_is_asked_again_under_the_same_idempotency_key(
    profile: Any,
) -> None:
    client = _Client(
        posts=[_profiles.HTTPError("timed out"), _Answer(504), _Answer(200, {"id": JOB})],
        gets=[UP],
    )

    assert _submitted(profile, client) == f"iri|{RESOURCE}|{JOB}"
    keys = [
        given["headers"]["Idempotency-Key"] for method, _, given in client.sent if method == "POST"
    ]
    assert len(keys) == 3
    assert len(set(keys)) == 1


def test_two_submissions_carry_two_idempotency_keys(profile: Any) -> None:
    """One key for both would answer the second step with the first step's job."""
    client = _Client(
        posts=[_Answer(200, {"id": JOB}), _Answer(200, {"id": "5678.pbs"})], gets=[UP, UP]
    )
    _submitted(profile, client)
    _submitted(profile, client)

    keys = {
        given["headers"]["Idempotency-Key"] for method, _, given in client.sent if method == "POST"
    }
    assert len(keys) == 2


def test_a_submission_never_answered_says_a_job_may_have_been_taken(profile: Any) -> None:
    client = _Client(posts=[_Answer(503), _Answer(503), _Answer(503)], gets=[UP])

    with pytest.raises(ComputeError, match="may have been taken"):
        _submitted(profile, client)


NO_KEY_STORE = _Answer(
    501, {"detail": "Idempotency-Key provided but no idempotency store is configured"}
)


def _keys(client: _Client) -> list[str | None]:
    return [
        given["headers"].get("Idempotency-Key")
        for method, _, given in client.sent
        if method == "POST"
    ]


def test_a_facility_keeping_no_keys_is_sent_the_job_again_without_one(profile: Any) -> None:
    client = _Client(posts=[NO_KEY_STORE, _Answer(200, {"id": JOB})], gets=[UP])

    assert _submitted(profile, client) == f"iri|{RESOURCE}|{JOB}"
    first, second = _keys(client)
    assert first is not None
    assert second is None


@pytest.mark.parametrize("answer", [_profiles.HTTPError("timed out"), _Answer(504)])
def test_a_keyless_submission_left_unanswered_is_not_asked_again_and_names_the_job(
    profile: Any, answer: Any
) -> None:
    client = _Client(posts=[NO_KEY_STORE, answer], gets=[UP])

    with pytest.raises(ComputeError, match="named 'cora-e1-s1'"):
        _submitted(profile, client)
    assert _keys(client)[1:] == [None]


def test_a_keyless_submission_the_facility_refuses_fails_as_refused(profile: Any) -> None:
    client = _Client(posts=[NO_KEY_STORE, _Answer(422, {"detail": "bad spec"})], gets=[UP])

    with pytest.raises(ComputeError, match=r"HTTP 422 .*sent again without an idempotency key"):
        _submitted(profile, client)
    assert len(_keys(client)) == 2


def test_a_keyed_submission_the_facility_refuses_does_not_claim_to_be_keyless(
    profile: Any,
) -> None:
    client = _Client(posts=[_Answer(400, {"detail": "'stdout_path' is mandatory."})], gets=[UP])

    with pytest.raises(ComputeError, match="HTTP 400") as refused:
        _submitted(profile, client)
    assert "without an idempotency key" not in str(refused.value)
    assert len(_keys(client)) == 1


@pytest.mark.parametrize(
    ("status", "state", "kind"),
    [
        ({"state": "completed", "exit_code": 0}, SUCCEEDED, ""),
        ({"state": "completed"}, SUCCEEDED, ""),
        ({"state": "completed", "exit_code": 2}, FAILED, ""),
        ({"state": "failed", "exit_code": 1, "message": "walltime"}, FAILED, ""),
        ({"state": "failed", "exit_code": -1}, FAILED, PLACE_UNAVAILABLE),
        ({"state": "failed", "exit_code": -5}, FAILED, ""),
        ({"state": "canceled"}, FAILED, ""),
    ],
)
def test_a_stopped_job_is_read_into_the_walks_words(
    profile: Any, status: dict[str, Any], state: str, kind: str
) -> None:
    client = _Client(gets=[_Answer(200, {"id": JOB, "status": status})])

    said = _jobs(profile, client).state(f"iri|{RESOURCE}|{JOB}")

    assert (said.state, said.kind) == (state, kind)
    assert said.is_settled
    _, url, given = client.sent[0]
    assert url == f"{API}/compute/status/{RESOURCE}/{JOB}"
    assert given["params"] == {"historical": "true"}


@pytest.mark.parametrize("state", ["new", "queued", "held", "active", "a-word-nobody-has-seen"])
def test_a_job_in_any_other_state_is_still_going(profile: Any, state: str) -> None:
    client = _Client(gets=[_Answer(200, {"id": JOB, "status": {"state": state}})])

    assert not _jobs(profile, client).state(f"iri|{RESOURCE}|{JOB}").is_settled


@pytest.mark.parametrize(
    "answer",
    [_profiles.HTTPError("reset"), _Answer(404, {"detail": "no such job"}), _Answer(502)],
)
def test_a_status_question_without_an_answer_raises_no_answer(profile: Any, answer: Any) -> None:
    with pytest.raises(NoAnswerError):
        _jobs(profile, _Client(gets=[answer])).state(f"iri|{RESOURCE}|{JOB}")


def test_a_job_is_cancelled_by_a_delete_naming_its_resource_and_id_under_a_token(
    profile: Any,
) -> None:
    client = _Client(deletes=[_Answer(204)])

    _jobs(profile, client).cancel(f"iri|{RESOURCE}|{JOB}")

    assert [(method, url) for method, url, _ in client.sent] == [
        ("DELETE", f"{API}/compute/cancel/{RESOURCE}/{JOB}")
    ]
    assert client.sent[0][2]["headers"] == {"Authorization": "Bearer a-token"}


@pytest.mark.parametrize(
    ("answer", "raised"),
    [
        (_profiles.HTTPError("reset"), NoAnswerError),
        (_Answer(401, {"detail": "expired"}), AccessRefusedError),
        (_Answer(404, {"detail": "no such job"}), ComputeError),
        (_Answer(502), ComputeError),
    ],
)
def test_a_cancel_the_facility_did_not_take_raises_rather_than_passing_for_done(
    profile: Any, answer: Any, raised: type[Exception]
) -> None:
    with pytest.raises(raised):
        _jobs(profile, _Client(deletes=[answer])).cancel(f"iri|{RESOURCE}|{JOB}")


def test_a_cancel_naming_no_iri_job_is_refused_before_anything_is_asked(profile: Any) -> None:
    client = _Client()

    with pytest.raises(ComputeError):
        _jobs(profile, client).cancel(JOB)
    assert client.sent == []


def test_the_batch_job_engine_offers_a_stop_through_its_cancel(profile: Any) -> None:
    client = _Client(deletes=[_Answer(204)])
    engine = GlobusProcess(
        computes=_jobs(profile, client), routines=frozenset({"process"}), places={"alcf": PLACE}
    )

    engine.stop("process", f"iri|{RESOURCE}|{JOB}")

    assert [method for method, _, _ in client.sent] == ["DELETE"]


@pytest.mark.parametrize("reference", [JOB, f"tomoscan|{RESOURCE}|{JOB}", "iri||"])
def test_a_reference_naming_no_iri_job_is_refused(profile: Any, reference: str) -> None:
    with pytest.raises(ComputeError):
        _jobs(profile, _Client()).state(reference)


def test_a_step_reading_a_whole_folder_is_submitted_and_handed_off_while_queued(
    profile: Any,
) -> None:
    client = _Client(
        posts=[_Answer(200, {"id": JOB})],
        gets=[UP, _Answer(200, {"id": JOB, "status": {"state": "queued"}})],
    )
    engine = GlobusProcess(
        computes=_jobs(profile, client),
        routines=frozenset({"process"}),
        places={"alcf-iri": PLACE},
        settle_timeout=0.0,
    )

    with pytest.raises(WorkHandedOffError) as handed:
        engine.run(
            "process",
            {
                "config": "marmoset-levels",
                "at": "alcf-iri",
                "input": "2026-12/exp/data/",
                "output": "2026-12/exp/analysis/levels/",
                APPLIED_SETUP: {"settings": {"script": SCRIPT}},
            },
            None,
        )

    assert handed.value.reference == f"iri|{RESOURCE}|{JOB}"
    spec = client.sent[1][2]["json"]
    assert spec["environment"]["CORA_INPUT_PATH"] == f"{PLACE}/2026-12/exp/data/"


SIZING = {
    "CORA_IRI_API": API,
    "CORA_IRI_RESOURCE": RESOURCE,
    "CORA_IRI_ACCOUNT": "a-project",
    "CORA_IRI_NODES": "54",
    "CORA_IRI_WALLTIME_SECONDS": "7200",
    "CORA_IRI_PLACES": f"alcf-iri={PLACE}",
}


def _environment(profile: Any, monkeypatch: pytest.MonkeyPatch, **changed: str) -> None:
    """The unit's settings, with the stood-in HTTP library able to build a client."""
    monkeypatch.setattr(profile.httpx, "Client", _built_client)
    for name, value in {**SIZING, **changed}.items():
        if value:
            monkeypatch.setenv(name, value)
        else:
            monkeypatch.delenv(name, raising=False)


def test_the_built_engine_takes_its_allocation_from_the_unit(
    profile: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    _environment(profile, monkeypatch)

    engine = profile.processor()

    assert engine.routines == frozenset({"process"})
    assert dict(engine.places) == {"alcf-iri": PLACE}
    computes = engine.computes
    assert (computes.account, computes.queue, computes.nodes, computes.walltime) == (
        "a-project",
        "demand",
        54,
        7200,
    )


@pytest.mark.parametrize(
    "changed",
    [{"CORA_IRI_NODES": ""}, {"CORA_IRI_NODES": "fifty"}, {"CORA_IRI_WALLTIME_SECONDS": "0"}],
)
def test_an_engine_missing_or_misreading_its_allocation_is_not_built(
    profile: Any, monkeypatch: pytest.MonkeyPatch, changed: dict[str, str]
) -> None:
    _environment(profile, monkeypatch, **changed)

    with pytest.raises((RuntimeError, ValueError)):
        profile.processor()


def test_a_held_configuration_naming_no_program_is_refused_at_startup(
    profile: Any, monkeypatch: pytest.MonkeyPatch, tmp_path: Any
) -> None:
    configs = tmp_path / "configs.toml"
    configs.write_text("[config.levels]\nlevels = 3\n", encoding="utf-8")
    _environment(profile, monkeypatch, CORA_IRI_CONFIGS=str(configs))

    with pytest.raises(profile.SettingsError, match="names no program"):
        profile.processor()


@pytest.mark.parametrize("code", [75, -29])
def test_a_job_left_unfinished_or_out_of_walltime_fails_saying_it_can_carry_on(
    profile: Any, code: int
) -> None:
    client = _Client(
        gets=[_Answer(200, {"id": JOB, "status": {"state": "completed", "exit_code": code}})]
    )

    said = _jobs(profile, client).state(f"iri|{RESOURCE}|{JOB}")

    assert (said.state, said.kind) == (FAILED, "")
    assert said.detail.startswith("unfinished")


def _spec(profile: Any, settings: dict[str, object], output: str = f"{PLACE}/out/") -> Any:
    return _jobs(profile, _Client()).spec(f"{PLACE}/in/", settings, None, output)


def test_a_setup_sizes_its_job_within_the_deployments_ceiling(profile: Any) -> None:
    spec = _spec(profile, {"script": SCRIPT, "nodes": 32, "walltime": 3600, "done-marker": "x"})

    assert spec["resources"] == {"node_count": 32}
    assert spec["attributes"]["duration"] == 3600
    assert "--nodes" not in spec["arguments"][1]
    assert "--done-marker" not in spec["arguments"][1]


@pytest.mark.parametrize(
    "settings", [{"nodes": 55}, {"walltime": 7201}, {"nodes": "thirty"}, {"nodes": 0}]
)
def test_a_setup_asking_beyond_or_beside_the_ceiling_is_refused_before_anything_is_asked(
    profile: Any, settings: dict[str, object]
) -> None:
    with pytest.raises(ProcessRefusedError):
        _spec(profile, {"script": SCRIPT, **settings})


def test_a_deployment_naming_a_pbs_place_has_every_job_carry_it(profile: Any) -> None:
    jobs = profile.IriJobs(
        client=_Client(),
        token=lambda: "a-token",
        api=API,
        resource=RESOURCE,
        account="a-project",
        queue="demand",
        nodes=54,
        walltime=7200,
        filesystems="home:eagle",
        pbs_place="scatter",
    )
    spec = jobs.spec(f"{PLACE}/in/", {"script": SCRIPT}, None, f"{PLACE}/out/")

    assert spec["attributes"]["custom_attributes"] == {
        "filesystems": "home:eagle",
        "place": "scatter",
    }


@pytest.mark.parametrize(
    ("program", "expected"),
    [
        ("echo working > logs/job.out", 75),
        ("echo done > logs/job.out", 0),
        ("echo done > logs/job.out; exit 3", 3),
    ],
)
def test_the_rendered_job_exits_unfinished_unless_its_marker_says_done(
    profile: Any, tmp_path: Any, program: str, expected: int
) -> None:
    """The command the job runs, run here under bash with a program standing in."""
    import subprocess

    script = tmp_path / "run_levels.sh"
    script.write_text(f"#!/bin/bash\nmkdir -p logs\n{program}\n", encoding="utf-8")
    script.chmod(0o755)
    output = tmp_path / "analysis" / "levels"
    spec = _spec(profile, {"script": str(script), "done-marker": "logs/job.out"}, f"{output}/")

    ran = subprocess.run(["/bin/bash", "-c", spec["arguments"][1]], check=False)

    assert ran.returncode == expected


def _digest(path: Any) -> str:
    import hashlib

    return hashlib.sha256(path.read_bytes()).hexdigest()


def _ran(spec: Any) -> int:
    """The command a job runs, run here under bash in the environment the job is given."""
    import os
    import subprocess

    given = {**os.environ, **spec["environment"]}
    command = spec["arguments"][1]
    return subprocess.run(["/bin/bash", "-c", command], check=False, env=given).returncode


@pytest.fixture
def pinned(tmp_path: Any) -> dict[str, Any]:
    """A program that leaves a mark when it runs, the code it calls, and a list pinning it."""
    code = tmp_path / "code"
    code.mkdir()
    (code / "steps.sh").write_text("echo steps\n", encoding="utf-8")
    (code / "driver.py").write_text("print('driver')\n", encoding="utf-8")
    script = tmp_path / "run_levels.pbs"
    script.write_text("#!/bin/bash\necho ran > ran.mark\n", encoding="utf-8")
    script.chmod(0o755)
    manifest = code / "pins.sha256"
    manifest.write_text(
        f"{_digest(code / 'steps.sh')}  steps.sh\n"
        f"{_digest(code / 'driver.py')} *{code}/driver.py\n",
        encoding="utf-8",
    )
    output = tmp_path / "analysis"
    return {
        "code": code,
        "script": script,
        "manifest": manifest,
        "output": output,
        "settings": {
            "script": str(script),
            "script-sha256": _digest(script),
            "manifest": str(manifest),
            "manifest-sha256": _digest(manifest),
        },
    }


def test_a_job_whose_pinned_files_are_unchanged_runs_its_program(
    profile: Any, pinned: dict[str, Any]
) -> None:
    spec = _spec(profile, pinned["settings"], f"{pinned['output']}/")

    assert _ran(spec) == 0
    assert (pinned["output"] / "ran.mark").is_file()


@pytest.mark.parametrize(
    "change",
    [
        "the program edited",
        "a listed file edited",
        "a listed file gone",
        "a pin dropped from the list",
    ],
)
def test_a_job_whose_pinned_files_changed_exits_changed_without_running_its_program(
    profile: Any, pinned: dict[str, Any], change: str
) -> None:
    spec = _spec(profile, pinned["settings"], f"{pinned['output']}/")
    if change == "the program edited":
        pinned["script"].write_text("#!/bin/bash\necho edited > ran.mark\n", encoding="utf-8")
    elif change == "a listed file edited":
        (pinned["code"] / "steps.sh").write_text("echo other steps\n", encoding="utf-8")
    elif change == "a listed file gone":
        (pinned["code"] / "driver.py").unlink()
    else:
        first = pinned["manifest"].read_text(encoding="utf-8").splitlines()[0]
        pinned["manifest"].write_text(first + "\n", encoding="utf-8")
        (pinned["code"] / "driver.py").write_text("print('unpinned')\n", encoding="utf-8")

    assert _ran(spec) == 77
    assert not (pinned["output"] / "ran.mark").exists()


@pytest.mark.parametrize(
    "settings",
    [
        {"script-sha256": "ABC"},
        {"script-sha256": "0" * 63},
        {"manifest": "/project/code/pins.sha256"},
        {"manifest-sha256": "0" * 64},
        {"manifest": "pins.sha256", "manifest-sha256": "0" * 64},
    ],
)
def test_a_malformed_or_half_pin_is_refused_before_anything_is_asked(
    profile: Any, settings: dict[str, object]
) -> None:
    with pytest.raises(ProcessRefusedError):
        _spec(profile, {"script": SCRIPT, **settings})


def test_a_job_whose_pinned_files_changed_fails_saying_a_person_has_to_approve(
    profile: Any,
) -> None:
    client = _Client(
        gets=[_Answer(200, {"id": JOB, "status": {"state": "completed", "exit_code": 77}})]
    )

    said = _jobs(profile, client).state(f"iri|{RESOURCE}|{JOB}")

    assert (said.state, said.kind) == (FAILED, "")
    assert said.detail.startswith("changed")


def test_a_setting_named_like_a_shell_variable_reaches_the_program_in_its_environment(
    profile: Any, tmp_path: Any
) -> None:
    script = tmp_path / "run_levels.pbs"
    script.write_text('#!/bin/bash\necho "$RUN_LEVELS $NLV $#" > seen\n', encoding="utf-8")
    script.chmod(0o755)
    output = tmp_path / "analysis"
    spec = _spec(profile, {"script": str(script), "RUN_LEVELS": "1-5", "NLV": 5}, f"{output}/")

    assert _ran(spec) == 0
    assert (output / "seen").read_text(encoding="utf-8") == "1-5 5 0\n"
    assert spec["environment"]["RUN_LEVELS"] == "1-5"
    assert "RUN_LEVELS" not in spec["arguments"][1]


@pytest.mark.parametrize("name", ["CORA_INPUT_PATH", "CORA_OUTPUT_PATH"])
def test_a_setting_naming_a_variable_the_steps_paths_travel_in_is_refused(
    profile: Any, name: str
) -> None:
    with pytest.raises(ProcessRefusedError, match=name):
        _spec(profile, {"script": SCRIPT, name: "/elsewhere"})
