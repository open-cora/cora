"""The two agreements no database holds, checked without needing a host.

`verify_hosts.py` reads files on four machines, so its real control is a
run against hosts whose state is known by other means. That cannot run
in a suite. What can is the comparison itself, with the host's answer
supplied, and that is where every branch below lives.

The ones worth having are the ones that have already cost something. A
routine the operation register does not declare refuses every dispatch
at that beamline, which is what four Refused scans turned out to be.

The sharper one is a confirmed run step whose scopes name one station
while the conductor drives another. It was reported as a refusal before
anything refused it, which is worse than reporting nothing:
`control.writable` reaches `EpicsControl` and fences set steps only, so
a conductor without the station fence takes a claim that protects
nothing and runs on the prefix, and one with it declines the step. The
station is read the conductor's way, from the run table's own list where
it names one and from the prefix where it does not.

Two reports are ones the conductor cannot make. A station list naming the
simulator's namespace passes the conductor's own comparison, and only this
reads the simulator's unit. A confirmed procedure citing an operation no
run table runs was skipped as a step with no station, when the keeper
never offers it to that conductor at all.

Two of these checks had no honest coverage before. The writable fence
was exercised only through run steps, which it does not govern, and no
confirmed procedure in any register has a set step at all, so the branch
that does the governing had never run. It is driven from a register
written here for the purpose.
"""

import subprocess
from collections.abc import Callable
from pathlib import Path

import pytest

import verify_hosts
from verify_hosts import Engine, Unit, arming, check, engines, environ, listed, section, units

BEAMLINES = Path(__file__).parents[1]


ARMED = (
    "cora-conductor.service|enabled|active|a-host\n"
    "cora-motor-sim.service|enabled|inactive|another-host\n"
)
"""An account whose units are armed once and pinned to one host each.

The hostnames are placeholders. A real one would be a facility
coordinate, which `tests/` refuses in a tracked file.
"""


def _answer(
    routines: str = '["tomography_scan"]',
    writable: str = '["corasim7bm:"]',
    prefix: str = "corasim7bm:TomoScan:",
    revision: str = "be682985f8a7acf86eb029f9130e984333410b07",
    token: str = "",
    unit_lines: str = ARMED,
    later_tables: str = "",
    station: str = "",
    simulated: str = "",
) -> str:
    prefix_line = f'prefix = "{prefix}"\n' if prefix else ""
    station_line = f"station = {station}\n" if station else ""
    simulator = f"== sim.prefix\n{simulated}\n" if simulated else ""
    return (
        f"== conductor.revision\n{revision}\n"
        f"== reporter.revision\n{revision}\n"
        f"== conductor.config\n"
        f'beamline = "7-bm"\n{token}routines = {routines}\n'
        f"{prefix_line}{station_line}writable = {writable}\n"
        f"{later_tables}"
        f"== units\n{unit_lines}"
        f"{simulator}"
    )


HARDWARE_ROW = (
    '[[procedure]]\nname = "Scan the stage"\nconfirmed = true\n\n'
    '  [[procedure.step]]\n  kind = "run"\n  operation = "tomography_scan"\n'
    '  scopes = ["7bmb1:aero:m3", "7bmbHXP:m2"]\n'
)
"""A confirmed scan over a sample stage served under two names, as 7-BM's is.

Written here rather than read from the register, where the hardware row
is unconfirmed and should stay so until somebody owning the beamline
time says otherwise.
"""

STAGE_STATION = '["7bmb1:", "7bmbHXP:"]'
"""A station naming the scan server's namespace and the hexapod's beside it."""

SIMULATED = "corasim7bm:TomoScan:"
"""The prefix 7-BM's simulator serves, as the probe reads it off the simulator's unit."""

SCAN_AND_SEND = (
    '[[procedure]]\nname = "Scan and send"\nconfirmed = true\n\n'
    '  [[procedure.step]]\n  kind = "run"\n  operation = "tomography_scan"\n'
    '  scopes = ["corasim7bm:"]\n\n'
    '  [[procedure.step]]\n  kind = "run"\n  operation = "move"\n  drives_no_device = true\n\n'
    '  [[procedure.step]]\n  kind = "run"\n  operation = "move"\n  drives_no_device = true\n'
)
"""A confirmed scan followed by two moves, written for a host that runs only the scan."""


def _a_register(root: Path, beamline: str, procedures: str) -> Path:
    """A tree of two files, for a shape no real register carries.

    The registers hold what this facility actually runs, and two of the
    branches here are about what it does not: a confirmed set step, and
    a confirmed step that drives no device. Reaching those by editing a
    real register would mean a test that passes because of a row
    somebody could remove for unrelated reasons.
    """
    (root / "operations.toml").write_text(
        '[[operation]]\nname = "tomography_scan"\ndrives_devices = true\n'
        "place_parameters = []\ncompute_place_parameters = []\n\n"
        "[operation.parameters_schema]\n"
        '"$schema" = "https://json-schema.org/draft/2020-12/schema"\n'
        'type = "object"\n',
        encoding="utf-8",
    )
    station = root / beamline
    station.mkdir()
    (station / "procedures.toml").write_text(
        f'beamline = "{beamline}"\n\n{procedures}', encoding="utf-8"
    )
    return root


HostSays = Callable[..., None]


@pytest.fixture
def host_says(monkeypatch: pytest.MonkeyPatch) -> HostSays:
    """Answer for a host, so every branch runs without one."""

    def install(output: str, code: int = 0) -> None:
        def answer(target: str, script: str, ssh_opts: list[str]) -> tuple[int, str]:
            return code, output

        monkeypatch.setattr(verify_hosts, "ask", answer)

    return install


def test_a_host_matching_the_registers_reports_no_disagreement(host_says: HostSays) -> None:
    host_says(_answer())
    report = check("7-bm", "host", BEAMLINES, [], None)
    assert report.problems == []
    assert report.total == 0


def test_a_routine_the_operation_register_does_not_declare_is_reported(host_says: HostSays) -> None:
    """The failure that produced four Refused scans.

    The conductor refuses a routine it was not told about, so a rename
    landing in the register and not on the hosts refuses every dispatch.
    """
    host_says(_answer(routines='["tomo_scan"]'))
    report = check("7-bm", "host", BEAMLINES, [], None)
    assert any("tomo_scan" in p and "does not declare" in p for p in report.problems)


def test_a_routine_in_a_later_run_table_is_checked_against_the_register(
    host_says: HostSays,
) -> None:
    """A conductor that moves data holds one run table per engine.

    The first table was the only one read, so a misnamed routine in the
    transfer engine's table refused every transfer and was reported by
    nothing.
    """
    host_says(
        _answer(
            later_tables='[[run]]\nprofile = "transfers:engine"\nroutines = ["tomo_transfer"]\n'
        )
    )
    report = check("7-bm", "host", BEAMLINES, [], None)
    assert any("tomo_transfer" in p and "does not declare" in p for p in report.problems)


def test_every_run_table_is_read_as_an_engine_of_its_own() -> None:
    config = (
        "[keeper]\n[[run]]\n"
        'prefix = "corasim7bm:TomoScan:"\nroutines = ["tomography_scan"]\n'
        '[[run]]\nroutines = ["move"]\nprofile = "transfers:mover"\n'
        '[control]\nwritable = ["corasim7bm:"]\n'
    )
    assert engines(config) == [
        Engine(profile="", prefix="corasim7bm:TomoScan:", routines=("tomography_scan",)),
        Engine(profile="transfers:mover", prefix="", routines=("move",)),
    ]


def test_the_conductor_environment_keeps_only_the_names_it_asked_for() -> None:
    out = (
        "== conductor.environ\n"
        "EPICS_CA_ADDR_LIST=a b\nCORA_COMPUTE_QUEUE=debug\nCORA_TOKEN=secret\nPATH=/bin\n"
    )
    assert environ(out) == {"EPICS_CA_ADDR_LIST": "a b", "CORA_COMPUTE_QUEUE": "debug"}


def test_a_confirmed_set_step_outside_the_writable_fence_is_reported(
    host_says: HostSays, tmp_path: Path
) -> None:
    """The fence that is really a fence, driven for the first time.

    `control.writable` is handed to `EpicsControl`, which refuses a
    write outside it, so for a set step the word refused is accurate.
    """
    tree = _a_register(
        tmp_path,
        "7-bm",
        '[[procedure]]\nname = "Rotate"\nconfirmed = true\n\n'
        '  [[procedure.step]]\n  kind = "set"\n  record = "7bmb:m1"\n  to = 0.0\n',
    )
    host_says(_answer(writable='["corasim7bm:"]'))
    report = check("7-bm", "host", tree, [], None)

    assert any("7bmb:m1" in p and "does not cover" in p for p in report.problems)


def test_a_confirmed_run_step_claiming_another_station_is_reported(host_says: HostSays) -> None:
    """The near miss this check was rewritten for.

    A deployment repointed off its simulator and the procedure was not,
    so a row reading as a simulation drove a station. Nothing refused
    it and nothing could: a run step's scopes are compared to nothing.
    """
    host_says(_answer(prefix="7bm:TomoScan:"))
    report = check("7-bm", "host", BEAMLINES, [], None)

    assert any("corasim7bm:" in p and "7bm:TomoScan:" in p for p in report.problems)


def test_a_run_step_claiming_another_station_names_both_things_it_can_cost(
    host_says: HostSays,
) -> None:
    """Wrong in both directions once each, so it now states neither alone.

    It said the step was refused before anything refused it, which told
    a reader the system was stopping what it was running. Then the
    conductor gained the station fence and began declining it, and the
    corrected message went stale the other way.

    What does not go stale is the disagreement and how to tell the fix,
    so the message carries both outcomes and both sides, each with the
    fact that decides it: a station that does not serve the names wants
    the register corrected, and one that does wants its run table told.
    """
    host_says(_answer(prefix="7bm:TomoScan:"))
    report = check("7-bm", "host", BEAMLINES, [], None)

    claim = next(p for p in report.problems if "corasim7bm:" in p)
    assert "declines that step" in claim
    assert "cannot dispatch" in claim
    assert "reports success" in claim
    assert "Correct the register if the station does not serve" in claim
    assert "add their namespace to the run table's station if it does" in claim


def test_a_confirmed_run_step_claiming_the_station_it_drives_is_not_reported(
    host_says: HostSays,
) -> None:
    """A claim is compared to the station, not to the whole prefix.

    No procedure claims the scan server itself, so comparing against
    `corasim7bm:TomoScan:` whole would report every honest row here.
    """
    host_says(_answer(prefix="corasim7bm:TomoScan:"))
    report = check("7-bm", "host", BEAMLINES, [], None)

    assert not any("corasim7bm:" in p for p in report.problems)


def test_a_conductor_naming_no_prefix_is_reported_rather_than_passed(
    host_says: HostSays,
) -> None:
    """Silence here is not agreement, for the reason it never is.

    Reading a missing prefix as nothing to check would pass exactly the
    deployment whose configuration this cannot see.
    """
    host_says(_answer(prefix=""))
    report = check("7-bm", "host", BEAMLINES, [], None)

    assert any("names no run.prefix" in p for p in report.problems)


def test_a_confirmed_step_that_drives_no_device_is_not_measured_against_a_prefix(
    host_says: HostSays, tmp_path: Path
) -> None:
    """Work that happens at another facility has no station to agree with."""
    tree = _a_register(
        tmp_path,
        "7-bm",
        '[[procedure]]\nname = "Move a dataset"\nconfirmed = true\n\n'
        '  [[procedure.step]]\n  kind = "run"\n  operation = "tomography_scan"\n'
        "  drives_no_device = true\n",
    )
    host_says(_answer(prefix="7bm:TomoScan:"))
    report = check("7-bm", "host", tree, [], None)

    assert not any("Move a dataset" in p for p in report.problems)


def test_a_station_list_is_read_with_the_run_table_that_names_it() -> None:
    config = (
        "[[run]]\n"
        'prefix = "7bmb1:TomoScan:"\nroutines = ["tomography_scan"]\n'
        f"station = {STAGE_STATION}\n"
        '[[run]]\nroutines = ["move"]\nprofile = "transfers:mover"\n'
    )
    assert engines(config) == [
        Engine(
            profile="",
            prefix="7bmb1:TomoScan:",
            routines=("tomography_scan",),
            station=("7bmb1:", "7bmbHXP:"),
        ),
        Engine(profile="transfers:mover", prefix="", routines=("move",)),
    ]


def test_the_probe_carries_a_station_list_off_the_host(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """The probe sends only the lines it asks for, so a key it skips never arrives.

    Parsed here and dropped by the probe, a station would read as a table
    naming none, and every claim on a motor under another name would be
    reported against a conductor that allows it. The probe is run for
    real, in a home of its own and with no keeper named, so it reaches
    nothing beyond the files written here.
    """
    home = tmp_path / "home"
    (home / ".config" / "cora").mkdir(parents=True)
    (home / ".config" / "cora" / "conductor-7-bm.toml").write_text(
        'beamline = "7-bm"\n\n[[run]]\nprefix = "7bmb1:TomoScan:"\n'
        f'routines = ["tomography_scan"]\nstation = {STAGE_STATION}\n',
        encoding="utf-8",
    )

    def locally(target: str, script: str, ssh_opts: list[str]) -> tuple[int, str]:
        done = subprocess.run(
            ["bash", "-s"],
            input=script,
            capture_output=True,
            text=True,
            env={"HOME": str(home), "PATH": "/usr/bin:/bin"},
            timeout=60,
            check=False,
        )
        return done.returncode, done.stdout

    monkeypatch.setattr(verify_hosts, "ask", locally)
    report = check("7-bm", "host", BEAMLINES, [], None)

    assert [engine.station for engine in report.engines] == [("7bmb1:", "7bmbHXP:")]


def test_a_confirmed_run_step_inside_a_station_the_run_table_names_is_not_reported(
    host_says: HostSays, tmp_path: Path
) -> None:
    """The reason the list exists: a stage served under a name the scan server does not share.

    Read off the prefix alone, the station is `7bmb1:` and the hexapod's
    `7bmbHXP:m2` falls outside it, so a row that is right about its
    hardware would be reported, and declined, for being right.
    """
    tree = _a_register(tmp_path, "7-bm", HARDWARE_ROW)
    host_says(_answer(prefix="7bmb1:TomoScan:", station=STAGE_STATION))
    report = check("7-bm", "host", tree, [], None)

    assert not any("Scan the stage" in p for p in report.problems)


def test_a_confirmed_run_step_outside_a_station_the_run_table_names_is_reported(
    host_says: HostSays,
) -> None:
    """A station of several names still catches the row this check was written for."""
    host_says(_answer(prefix="7bmb1:TomoScan:", station=STAGE_STATION))
    report = check("7-bm", "host", BEAMLINES, [], None)

    claim = next(p for p in report.problems if "corasim7bm:" in p)
    assert "['7bmb1:', '7bmbHXP:']" in claim


def test_a_station_that_does_not_hold_the_prefix_is_reported_as_refusing_to_start(
    host_says: HostSays,
) -> None:
    """The repoint the list must not survive, read from the host before anything is dispatched.

    The conductor refuses to start on a station none of which holds its
    prefix, so a host carrying one runs nothing at all, and comparing its
    rows with the list would describe a conductor that is not there.
    """
    host_says(_answer(prefix="corasim7bm:TomoScan:", station=STAGE_STATION))
    report = check("7-bm", "host", BEAMLINES, [], None)

    assert any(
        "['7bmb1:', '7bmbHXP:']" in p and "'corasim7bm:TomoScan:'" in p and "refuses to start" in p
        for p in report.problems
    )


def test_a_run_step_is_measured_against_the_run_table_that_runs_it(
    host_says: HostSays, tmp_path: Path
) -> None:
    """Stations are per table now, so the first table with a prefix is not every step's.

    The conductor hands a step to the engine bound to its operation and
    compares the claim with that engine's station. Reading the first
    prefix in the file instead would judge this row against a simulator
    it never reaches.
    """
    tree = _a_register(tmp_path, "7-bm", HARDWARE_ROW)
    host_says(
        _answer(
            routines='["collect"]',
            prefix="corasim7bm:TomoScan:",
            later_tables=(
                '[[run]]\nprefix = "7bmb1:TomoScan:"\nroutines = ["tomography_scan"]\n'
                f"station = {STAGE_STATION}\n"
            ),
        )
    )
    report = check("7-bm", "host", tree, [], None)

    assert not any("Scan the stage" in p for p in report.problems)


def test_a_run_step_an_engine_built_by_a_profile_runs_is_not_measured_against_a_station(
    host_says: HostSays, tmp_path: Path
) -> None:
    """The conductor compares nothing there, so a report here would be one nothing acts on."""
    tree = _a_register(tmp_path, "7-bm", HARDWARE_ROW)
    host_says(
        _answer(
            routines='["collect"]',
            prefix="corasim7bm:TomoScan:",
            later_tables=(
                '[[run]]\nprofile = "beamline.startup:run"\nroutines = ["tomography_scan"]\n'
            ),
        )
    )
    report = check("7-bm", "host", tree, [], None)

    assert not any("Scan the stage" in p for p in report.problems)


def test_a_station_naming_the_simulators_namespace_is_the_one_report_the_host_gets(
    host_says: HostSays,
) -> None:
    """The hole the station rule leaves, which the conductor's own comparison passes.

    The register's confirmed row claims the simulator's namespace, and a
    station naming it beside the stage's lets the claim through, so the
    station check stays quiet while the simulator's scan would drive the
    stage's server. Nothing else here says so.
    """
    host_says(
        _answer(prefix="7bmb1:TomoScan:", station='["7bmb1:", "corasim7bm:"]', simulated=SIMULATED)
    )
    report = check("7-bm", "host", BEAMLINES, [], None)

    [problem] = report.problems
    assert "'7bmb1:TomoScan:'" in problem
    assert "simulator serves 'corasim7bm:TomoScan:'" in problem
    assert "one place" in problem
    assert "Take ['corasim7bm:'] out of the station" in problem


def test_a_station_entry_under_the_simulators_namespace_is_reported_though_narrower(
    host_says: HostSays,
) -> None:
    """The simulator is its namespace and not only its prefix, as a station is read off one."""
    host_says(
        _answer(
            prefix="7bmb1:TomoScan:",
            station='["7bmb1:", "corasim7bm:aero:"]',
            simulated=SIMULATED,
        )
    )
    report = check("7-bm", "host", BEAMLINES, [], None)

    assert any("Take ['corasim7bm:aero:'] out of the station" in p for p in report.problems)


def test_a_run_table_pointed_at_its_simulator_is_not_reported_for_naming_it(
    host_says: HostSays,
) -> None:
    host_says(_answer(prefix=SIMULATED, station='["corasim7bm:"]', simulated=SIMULATED))
    report = check("7-bm", "host", BEAMLINES, [], None)

    assert report.problems == []


def test_a_station_clear_of_the_simulators_namespace_is_not_reported(
    host_says: HostSays, tmp_path: Path
) -> None:
    tree = _a_register(tmp_path, "7-bm", HARDWARE_ROW)
    host_says(_answer(prefix="7bmb1:TomoScan:", station=STAGE_STATION, simulated=SIMULATED))
    report = check("7-bm", "host", tree, [], None)

    assert report.problems == []


def test_a_confirmed_procedure_whose_operation_no_run_table_runs_is_reported(
    host_says: HostSays,
) -> None:
    """Skipped before, as a step with no station to measure, when it is a procedure that cannot run.

    A conductor asks for work by the routines it runs, so the keeper never
    offers it this row, and a dispatch would wait at Dispatched while
    every service here reads healthy.
    """
    host_says(_answer(routines='["collect"]'))
    report = check("7-bm", "host", BEAMLINES, [], None)

    claim = next(p for p in report.problems if "'Tomography scan'" in p)
    assert "runs ['tomography_scan'], which no run table here names" in claim
    assert "never offered a dispatch of it, which waits at Dispatched" in claim
    assert "takes it and declines the step" in claim


def test_a_procedure_missing_one_operation_is_reported_once_naming_only_that_operation(
    host_says: HostSays, tmp_path: Path
) -> None:
    """The keeper offers or withholds an execution whole, so the procedure is what is reported.

    Its scan runs here and its two moves do not. The moves drive no
    device, so the station has nothing to say about them, and they still
    need an engine.
    """
    tree = _a_register(tmp_path, "7-bm", SCAN_AND_SEND)
    host_says(_answer())
    report = check("7-bm", "host", tree, [], None)

    [claim] = [p for p in report.problems if "'Scan and send'" in p]
    assert "runs ['move'], which no run table here names" in claim


def test_an_inline_token_in_a_host_configuration_is_reported(host_says: HostSays) -> None:
    host_says(_answer(token='token = "a-jwt"\n'))
    report = check("7-bm", "host", BEAMLINES, [], None)
    assert any("itself a credential" in p for p in report.problems)


def test_a_host_at_another_revision_is_reported(host_says: HostSays) -> None:
    host_says(_answer(revision="0123456789abcdef0123456789abcdef01234567"))
    report = check("7-bm", "host", BEAMLINES, [], "be682985f8a7acf86eb029f9130e984333410b07")
    assert len([p for p in report.problems if "the tree is at" in p]) == 2


def test_a_host_carrying_no_revision_is_reported_rather_than_passed(host_says: HostSays) -> None:
    host_says(_answer(revision=""))
    report = check("7-bm", "host", BEAMLINES, [], None)
    assert len([p for p in report.problems if "carries no REVISION" in p]) == 2


def test_a_host_that_cannot_be_asked_is_a_disagreement_and_not_a_pass(host_says: HostSays) -> None:
    """An unreachable host is the one answer that must not read as agreement.

    Every other check here is a comparison against something the host
    said. A host that said nothing has nothing to compare, and counting
    that as agreement is how a fleet check reports clean while a machine
    is down.
    """
    host_says("", code=255)
    report = check("7-bm", "host", BEAMLINES, [], None)
    assert report.unreachable is not None
    assert report.total == 1


def test_a_configuration_naming_no_routines_is_reported(host_says: HostSays) -> None:
    host_says(
        "== conductor.revision\nbe68298\n== reporter.revision\nbe68298\n"
        '== conductor.config\nbeamline = "7-bm"\nwritable = ["corasim7bm:"]\n'
    )
    report = check("7-bm", "host", BEAMLINES, [], None)
    assert any("names no routines" in p for p in report.problems)


def test_an_inline_array_yields_its_names() -> None:
    assert listed('["a", "b"]') == ["a", "b"]
    assert listed("[]") == []


def test_a_named_block_is_read_and_a_missing_one_is_empty() -> None:
    out = "== one\nalpha\n== two\nbeta\ngamma\n"
    assert section(out, "one").strip() == "alpha"
    assert section(out, "two").split() == ["beta", "gamma"]
    assert section(out, "three") == ""


def test_a_unit_running_without_being_enabled_is_reported(host_says: HostSays) -> None:
    """The state that reads as healthy and does not survive a reboot.

    Removing an enable symlink neither stops the unit nor writes to the
    journal, so a simulator unarmed this way keeps answering until its
    host next reboots and then is simply gone. Three beamlines sat in
    this state and `is-active` reported every one of them as fine.
    """
    host_says(_answer(unit_lines="cora-motor-sim.service|disabled|active|a-host\n"))
    report = check("7-bm", "host", BEAMLINES, [], None)
    assert any("does not bring it back, and it is running now" in p for p in report.problems)


def test_a_unit_with_no_condition_host_is_reported(host_says: HostSays) -> None:
    """The hazard enabling would create without the pin.

    One unit directory is mounted by every host in the account, so an
    enabled unit with nothing to narrow it starts a copy on each host
    that lingers. For a simulator that is several IOCs serving one
    prefix, and for a client several conductors claiming one beamline.
    """
    host_says(_answer(unit_lines="cora-conductor.service|enabled|active|\n"))
    report = check("7-bm", "host", BEAMLINES, [], None)
    assert any("carries no ConditionHost" in p for p in report.problems)


def test_an_account_holding_no_cora_units_is_reported(host_says: HostSays) -> None:
    host_says(_answer(unit_lines=""))
    report = check("7-bm", "host", BEAMLINES, [], None)
    assert any("restores nothing" in p for p in report.problems)


def test_an_armed_and_pinned_account_reports_no_disagreement() -> None:
    assert arming(units(f"== units\n{ARMED}")) == []


def test_a_unit_line_the_probe_could_not_fill_is_skipped_rather_than_guessed() -> None:
    assert units("== units\ncora-motor-sim.service|enabled\n") == []


def test_every_field_of_a_unit_line_is_read() -> None:
    assert units("== units\ncora-reporter.service|enabled|active|a-host\n") == [
        Unit(name="cora-reporter.service", enabled="enabled", active="active", condition="a-host")
    ]


REFUSED = "https://keeper.example:8443|7|curl: (7) Failed to connect: Connection refused000\n"
"""What the probe prints when the keeper's port has nothing behind it."""


def test_a_keeper_refusing_the_conductor_host_is_reported(host_says: HostSays) -> None:
    """A conductor that cannot reach its keeper reads active and takes no work.

    systemd cannot see it, the conductor's own log repeats it every five
    seconds, and until this was asked nothing in the fleet said so.
    """
    host_says(_answer() + f"== keeper.reach\n{REFUSED}")
    report = check("7-bm", "host", BEAMLINES, [], None)
    assert report.keeper is not None
    assert not report.keeper.answers
    assert any("refuses the connection" in p for p in report.problems)


def test_a_keeper_answering_the_conductor_host_adds_no_disagreement(host_says: HostSays) -> None:
    host_says(_answer() + "== keeper.reach\nhttps://keeper.example:8443|0|200\n")
    report = check("7-bm", "host", BEAMLINES, [], None)
    assert report.keeper is not None
    assert report.keeper.answers
    assert report.problems == []


def test_an_unreadable_journal_is_not_read_as_a_quiet_one() -> None:
    assert verify_hosts.recent_errors("== conductor.errors\nunreadable\n") == (None, "")
    assert verify_hosts.recent_errors("== conductor.errors\n0\n\n") == (0, "")
    assert verify_hosts.recent_errors("== conductor.errors\n3\nConnectError: refused\n") == (
        3,
        "ConnectError: refused",
    )


def test_a_failed_login_carries_the_reason_ssh_gave(monkeypatch: pytest.MonkeyPatch) -> None:
    """A key the agent lacks and a host that is gone both exit 255 and print nothing.

    Only ssh's own last line tells them apart, and the page sends a person
    to a different fix for each.
    """

    def refused(command: list[str], **_: object) -> subprocess.CompletedProcess[str]:
        said = (
            "** WARNING: not a post-quantum exchange\nacct@host: Permission denied (publickey).\n"
        )
        return subprocess.CompletedProcess(command, 255, stdout="", stderr=said)

    monkeypatch.setattr(verify_hosts.subprocess, "run", refused)
    report = check("7-bm", "acct@host", BEAMLINES, [], None)
    assert report.unreachable is not None
    assert "Permission denied" in report.unreachable


def test_the_probe_reads_host_uptime_and_the_simulators_prefix(host_says: HostSays) -> None:
    """A host that is up reads apart from its services, and a simulator by what it serves."""
    host_says(_answer() + "== sim.prefix\ncorasim7bm:TomoScan:\n== host.uptime\n1317000.42\n")
    report = check("7-bm", "host", BEAMLINES, [], None)
    assert report.uptime == 1317000
    assert report.simulated == "corasim7bm:TomoScan:"


def test_a_host_whose_uptime_was_not_read_says_nothing_rather_than_zero() -> None:
    assert verify_hosts.host_uptime("== host.uptime\n\n") is None
