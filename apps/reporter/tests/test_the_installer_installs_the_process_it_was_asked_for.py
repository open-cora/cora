"""One installer puts either kind of reporter process on a host, and only that one.

`infra/deploy/install.sh` installs a feed when it is given a record prefix
and a poller when it is given services to ask. It is run here whole, under
bash, in a home made for the purpose: the app copied in beside a virtualenv
whose interpreter answers every check it is put, and each command the script
reaches for that a host provides replaced by a stand-in that records what it
was asked. systemctl and journalctl answer as a healthy user manager would,
crontab keeps its table in a file, and the hostname is fixed. What is read
afterwards is what a host would be left with: the unit written, the crontab,
the units retired and the extras synced.

## Why the whole script rather than its parts

Most of what can go wrong here is between parts. The arguments a unit runs
the process with are built in one place and parsed in another, in another
language, and the parser is the real one below. The extras a sync installs
depend on units another install wrote. The units a crontab line names depend
on which other units are pinned to the host. A block run on its own answers
for itself; a whole run answers for what the host gets.

## Why most cases put two units in one directory

A unit directory here is one NFS directory every host of the account reads,
so a name is the account's rather than the host's. The cases that matter are
therefore units sharing that directory: a feed and a poller on one host, a
name already pinned to another host, a sibling whose libraries a sync must
keep, and a watcher left by the installer this one replaced.
"""

from __future__ import annotations

import json
import os
import re
import shlex
import shutil
import subprocess
import sys
from pathlib import Path
from typing import TYPE_CHECKING

import pytest

import reporter.__main__ as entrypoint
from reporter.__main__ import FAR_SIDES

if TYPE_CHECKING:
    import argparse

APP = Path(__file__).resolve().parents[1]
DEPLOY = APP / "infra" / "deploy"
SHIPPED = ("install.sh", "after-boot.sh", "cora-reporter.service.in")

HOST = "this-host"
ELSEWHERE = "another-host"
ACCOUNTING = "accounting for work handed off at 19-bm, asking tomoscan\n"

_SYSTEMCTL = """
import json, os, sys

with open(os.path.join(os.environ["STUB_STATE"], "systemctl.log"), "a") as log:
    log.write(json.dumps([a for a in sys.argv[1:] if a != "--user"]) + "\\n")
if "--property=NRestarts" in sys.argv:
    print(0)
"""

_JOURNALCTL = """
import os, sys

if "--show-cursor" in sys.argv:
    print("-- cursor: s=1")
else:
    sys.stdout.write(open(os.path.join(os.environ["STUB_STATE"], "journal")).read())
"""

_CRONTAB = """
import os, sys

table = os.path.join(os.environ["STUB_STATE"], "crontab")
if sys.argv[1:] == ["-l"]:
    if not os.path.exists(table):
        print("no crontab for someone", file=sys.stderr)
        sys.exit(1)
    sys.stdout.write(open(table).read())
elif sys.argv[1:] == ["-"]:
    open(table, "w").write(sys.stdin.read())
"""

_RECORDER = """
import json, os, sys

with open(os.path.join(os.environ["STUB_STATE"], "{name}.log"), "a") as log:
    log.write(json.dumps(sys.argv[1:]) + "\\n")
"""

_INTERPRETER = """#!/bin/sh
printf '%s\\n' "$*" >> "${STUB_STATE}/python.log"
if [ "$1" = "-" ]; then
    cat > /dev/null
fi
exit 0
"""
"""The virtualenv's interpreter, which every import and every probe finds answering."""


class Host:
    """A home with the app copied in, and stand-ins for what a host provides."""

    def __init__(self, root: Path) -> None:
        self.home = root / "home"
        self.app = self.home / "cora-reporter"
        self.etc = self.home / ".config" / "cora"
        self.units = self.home / ".config" / "systemd" / "user"
        self.state = root / "state"
        self.bin = root / "bin"
        self.runtime = root / "runtime"
        for directory in (self.app / "infra" / "deploy", self.etc, self.units, self.state):
            directory.mkdir(parents=True)
        self.bin.mkdir()
        self.runtime.mkdir()

        for name in SHIPPED:
            shutil.copy2(DEPLOY / name, self.app / "infra" / "deploy" / name)
        interpreter = self.app / ".venv" / "bin" / "python3"
        interpreter.parent.mkdir(parents=True)
        interpreter.write_text(_INTERPRETER, encoding="utf-8")
        interpreter.chmod(0o755)

        self.config = self.configuration("reporter-19-bm.toml")
        (self.etc / "ca-bundle.crt").write_text("a bundle\n", encoding="utf-8")
        (self.state / "journal").write_text(ACCOUNTING, encoding="utf-8")

        stubs = {
            "systemctl": _SYSTEMCTL,
            "journalctl": _JOURNALCTL,
            "crontab": _CRONTAB,
            "uv": _RECORDER.format(name="uv"),
        }
        for name, body in stubs.items():
            (self.bin / name).write_text(f"#!{sys.executable}\n{body}", encoding="utf-8")
        shells = {
            "loginctl": "echo yes",
            "hostname": f"echo {HOST}",
            "flock": "exit 0",
            "logger": "cat > /dev/null",
            "sleep": "exit 0",
        }
        for name, body in shells.items():
            (self.bin / name).write_text(f"#!/bin/sh\n{body}\n", encoding="utf-8")
        for stub in self.bin.iterdir():
            stub.chmod(0o755)

    @property
    def python(self) -> str:
        return str(self.app / ".venv" / "bin" / "python3")

    def configuration(self, name: str, body: str = "") -> Path:
        path = self.etc / name
        path.write_text(body or '[keeper]\nbase_url = "https://keeper"\n', encoding="utf-8")
        path.chmod(0o600)
        return path

    def unit(self, name: str, *, pinned: str, runs: str) -> Path:
        """A unit some earlier install left in the account's shared directory."""
        path = self.units / name
        path.write_text(
            f"[Unit]\nConditionHost={pinned}\n[Service]\nExecStart={runs}\n"
            "[Install]\nWantedBy=default.target\n",
            encoding="utf-8",
        )
        return path

    def run(self, **settings: str) -> subprocess.CompletedProcess[str]:
        env = {
            "HOME": str(self.home),
            "PATH": f"{self.bin}:{os.environ['PATH']}",
            "STUB_STATE": str(self.state),
            "XDG_RUNTIME_DIR": str(self.runtime),
            **settings,
        }
        return subprocess.run(
            ["bash", str(self.app / "infra" / "deploy" / "install.sh")],
            env=env,
            stdin=subprocess.DEVNULL,
            capture_output=True,
            text=True,
            check=False,
        )

    def installed(self, unit: str) -> dict[str, str]:
        """The settings a written unit carries, by key, ignoring comments."""
        text = (self.units / unit).read_text(encoding="utf-8")
        found: dict[str, str] = {}
        for line in text.splitlines():
            key, assigned, value = line.partition("=")
            if assigned and not key.startswith("#"):
                found[key] = value
        return found

    def arguments(self, unit: str) -> list[str]:
        """What the unit runs the process with, after `-m reporter`."""
        command = self.installed(unit)["ExecStart"]
        program = f"{self.python} -m reporter "
        assert command.startswith(program), command
        return shlex.split(command.removeprefix(program))

    def calls(self, command: str) -> list[list[str]]:
        log = self.state / f"{command}.log"
        if not log.exists():
            return []
        return [json.loads(line) for line in log.read_text(encoding="utf-8").splitlines()]

    def crontab(self) -> str:
        table = self.state / "crontab"
        return table.read_text(encoding="utf-8") if table.exists() else ""


@pytest.fixture
def host(tmp_path: Path) -> Host:
    return Host(tmp_path)


FEED = {"BEAMLINE": "19-bm", "PREFIX": "19bm:TomoScan:"}
SCANS = {
    "BEAMLINE": "19-bm",
    "INSTANCE": "scans",
    "WATCH": "tomoscan",
    "SCAN_PREFIX": "19bm:TomoScan:",
}
OFFSITE = {
    "BEAMLINE": "19-bm",
    "INSTANCE": "offsite",
    "WATCH": "globus-transfer globus-compute",
    "ARRIVALS": "1",
}


def _installed_cleanly(done: subprocess.CompletedProcess[str]) -> None:
    assert done.returncode == 0, done.stdout + done.stderr


def _parse(arguments: list[str]) -> argparse.Namespace:
    """The entrypoint's own reading of what a unit runs the process with."""
    return entrypoint._parse(arguments)  # pyright: ignore[reportPrivateUsage]


def test_a_feed_install_runs_the_reporter_on_the_records_it_was_given(host: Host) -> None:
    done = host.run(**FEED)

    _installed_cleanly(done)
    arguments = _parse(host.arguments("cora-reporter.service"))
    assert arguments.records == "19bm:TomoScan:"
    assert arguments.watch is None
    assert arguments.config == host.config
    settings = host.installed("cora-reporter.service")
    assert settings["ConditionHost"] == HOST
    assert settings["RestartSec"] == "15"


def test_a_poller_install_runs_the_reporter_on_the_services_it_was_given(host: Host) -> None:
    (host.etc / "epics.env").write_text("EPICS_CA_ADDR_LIST=nowhere\n", encoding="utf-8")

    done = host.run(**OFFSITE, PAUSE="90")

    _installed_cleanly(done)
    arguments = _parse(host.arguments("cora-reporter-offsite.service"))
    assert arguments.watch == ["globus-transfer", "globus-compute"]
    assert arguments.records is None
    assert arguments.arrivals is True
    assert arguments.beamline == "19-bm"
    assert arguments.pause == 90
    settings = host.installed("cora-reporter-offsite.service")
    assert settings["RestartSec"] == "30"
    assert "EnvironmentFile" not in settings, "a poller asking Globus reads no records"


def test_a_scan_poller_probes_its_scan_server_under_the_epics_environment(host: Host) -> None:
    epics = host.etc / "epics.env"
    epics.write_text("EPICS_CA_ADDR_LIST=nowhere\n", encoding="utf-8")

    done = host.run(**SCANS)

    _installed_cleanly(done)
    assert host.installed("cora-reporter-scans.service")["EnvironmentFile"] == str(epics)
    probe = f"- 19bm:TomoScan: {epics} StartScan KeeperExecutionId KeeperStepId"
    assert probe in (host.state / "python.log").read_text(encoding="utf-8")


IRI = {"BEAMLINE": "19-bm", "INSTANCE": "batch", "WATCH": "iri"}


def test_an_iri_poller_reads_the_apis_base_from_its_environment_file(host: Host) -> None:
    iri = host.etc / "iri.env"
    iri.write_text("CORA_IRI_API=https://iri.example.org/api/v2\n", encoding="utf-8")

    done = host.run(**IRI)

    _installed_cleanly(done)
    assert _parse(host.arguments("cora-reporter-batch.service")).watch == ["iri"]
    assert host.installed("cora-reporter-batch.service")["EnvironmentFile"] == str(iri)
    assert "the stored iri token reads" in done.stdout


def test_an_iri_poller_with_no_api_to_ask_is_refused_before_anything_is_written(
    host: Host,
) -> None:
    done = host.run(**IRI)

    assert done.returncode != 0
    assert "CORA_IRI_API" in done.stderr
    assert list(host.units.iterdir()) == []


def test_an_install_naming_a_feed_and_a_poller_is_refused_before_anything_is_written(
    host: Host,
) -> None:
    done = host.run(**FEED, WATCH="tomoscan")

    assert done.returncode != 0
    assert "one install is" in done.stderr
    assert list(host.units.iterdir()) == []
    assert host.calls("systemctl") == []


def test_an_install_naming_neither_kind_of_process_is_refused(host: Host) -> None:
    done = host.run(BEAMLINE="19-bm")

    assert done.returncode != 0
    assert "PREFIX or WATCH is required" in done.stderr


@pytest.mark.parametrize(
    "setting", [{"ARRIVALS": "1"}, {"PAUSE": "60"}, {"SCAN_PREFIX": "19bm:TomoScan:"}]
)
def test_a_poller_setting_given_to_a_feed_is_refused(host: Host, setting: dict[str, str]) -> None:
    done = host.run(**FEED, **setting)

    assert done.returncode != 0
    assert "shapes a poller" in done.stderr
    assert host.calls("systemctl") == []


def test_a_poller_that_names_a_service_nothing_here_asks_is_refused(host: Host) -> None:
    done = host.run(**{**SCANS, "WATCH": "tomoscan globus-search"})

    assert done.returncode != 0
    assert "globus-search is not a service this asks" in done.stderr


def test_a_second_process_on_a_host_restarts_only_itself_and_leaves_the_first_alone(
    host: Host,
) -> None:
    _installed_cleanly(host.run(**FEED))
    feed = (host.units / "cora-reporter.service").read_text(encoding="utf-8")
    (host.state / "systemctl.log").unlink()

    _installed_cleanly(host.run(**SCANS))

    assert (host.units / "cora-reporter.service").read_text(encoding="utf-8") == feed
    restarted = [call[1:] for call in host.calls("systemctl") if call[0] == "restart"]
    assert restarted == [["cora-reporter-scans.service"]]


def test_a_unit_of_that_name_pinned_to_another_host_is_refused_and_left_as_it_was(
    host: Host,
) -> None:
    theirs = host.unit(
        "cora-reporter.service", pinned=ELSEWHERE, runs=f"{host.python} -m reporter --records x"
    )
    before = theirs.read_text(encoding="utf-8")

    done = host.run(BEAMLINE="19-bm", WATCH="globus-transfer")

    assert done.returncode != 0
    assert f"already pinned to {ELSEWHERE}" in done.stderr
    assert theirs.read_text(encoding="utf-8") == before


def test_a_sync_installs_what_every_reporter_in_the_account_imports(host: Host) -> None:
    described = host.configuration(
        "reporter-feed.toml", '[dataset]\nscheme = "path"\ndescriber = "dxchange-hdf5"\n'
    )
    host.unit(
        "cora-reporter.service",
        pinned=ELSEWHERE,
        runs=f"{host.python} -m reporter --config {described} --records 19bm:TomoScan:",
    )
    host.unit(
        "cora-reporter-old.service",
        pinned=ELSEWHERE,
        runs=f"/another/copy/.venv/bin/python3 -m reporter --config {described} --subscribe x",
    )

    done = host.run(**OFFSITE, SYNC="1")

    _installed_cleanly(done)
    (synced,) = host.calls("uv")
    extras = {synced[i + 1] for i, word in enumerate(synced) if word == "--extra"}
    assert extras == {"service", "watch", "epics", "describe-hdf5"}, (
        f"synced {sorted(extras)}. The feed sharing this virtualenv needs epics and "
        "describe-hdf5, and the unit running from another copy shares nothing"
    )


def test_a_sync_keeps_a_siblings_libraries_when_its_unit_names_the_copy_another_way(
    tmp_path: Path, host: Host
) -> None:
    """One home reached through a link names one copy two ways, and it is still one copy."""
    linked = tmp_path / "linked-home"
    linked.symlink_to(host.home)
    described = host.configuration(
        "reporter-feed.toml", '[dataset]\nscheme = "path"\ndescriber = "dxchange-hdf5"\n'
    )
    another = tmp_path / "another-copy" / ".venv" / "bin"
    another.mkdir(parents=True)
    through_the_link = linked / "cora-reporter" / ".venv" / "bin" / "python3"
    host.unit(
        "cora-reporter.service",
        pinned=ELSEWHERE,
        runs=f"{through_the_link} -m reporter --config {described} --records 19bm:TomoScan:",
    )
    host.unit(
        "cora-reporter-old.service",
        pinned=ELSEWHERE,
        runs=f"{another / 'python3'} -m reporter --config {described} --subscribe x",
    )

    done = host.run(**OFFSITE, SYNC="1")

    _installed_cleanly(done)
    (synced,) = host.calls("uv")
    extras = {synced[i + 1] for i, word in enumerate(synced) if word == "--extra"}
    assert extras == {"service", "watch", "epics", "describe-hdf5"}, (
        f"synced {sorted(extras)}. The feed reaches this copy through a link and needs "
        "epics and describe-hdf5; the unit running from another copy shares nothing"
    )


def test_a_sync_that_cannot_read_a_siblings_configuration_is_refused(host: Host) -> None:
    host.unit(
        "cora-reporter.service",
        pinned=ELSEWHERE,
        runs=f"{host.python} -m reporter --config /nowhere/reporter.toml --records x",
    )

    done = host.run(**OFFSITE, SYNC="1")

    assert done.returncode != 0
    assert "/nowhere/reporter.toml" in done.stderr
    assert host.calls("uv") == []


def test_the_installer_arms_every_reporter_pinned_here_and_nothing_else(host: Host) -> None:
    runs = f"{host.python} -m reporter --records x"
    host.unit("cora-reporter.service", pinned=HOST, runs=runs)
    host.unit("cora-reporter-moves.service", pinned=ELSEWHERE, runs=runs)
    host.unit("other.service", pinned=HOST, runs=runs)

    _installed_cleanly(host.run(**SCANS))

    lines = [line for line in host.crontab().splitlines() if line]
    assert len(lines) == 1
    assert lines[0].endswith(" # cora-reporter-after-boot")
    named = re.findall(r"\b[\w.=/-]+\.service\S*", lines[0])
    assert sorted(named) == ["cora-reporter-scans.service", "cora-reporter.service"], (
        f"armed {named}. Every reporter pinned to this host belongs on the line, with "
        "no guard, and nothing pinned elsewhere or belonging to another service does"
    )


def test_a_poller_install_retires_the_watchers_pinned_here_and_only_those(host: Host) -> None:
    host.unit("cora-watcher.service", pinned=HOST, runs="old -m reporter.watcher --watch a")
    elsewhere = host.unit(
        "cora-watcher-scans.service", pinned=ELSEWHERE, runs="old -m reporter.watcher"
    )
    theirs = "MAILTO=staff\n0 3 * * * /usr/bin/true nightly\n"
    old_line = "*/5 * * * * /bin/bash old run cora-watcher-after-boot x.service"
    (host.state / "crontab").write_text(
        f"{theirs}{old_line} # cora-watcher-after-boot\n", encoding="utf-8"
    )

    done = host.run(**OFFSITE)

    _installed_cleanly(done)
    assert not (host.units / "cora-watcher.service").exists()
    assert elsewhere.exists(), "a watcher pinned to another host is that host's to retire"
    assert "retired     cora-watcher.service, which ran old -m reporter.watcher" in done.stdout
    disabled = [call for call in host.calls("systemctl") if call[:1] == ["disable"]]
    assert disabled == [["disable", "--now", "cora-watcher.service"]]
    assert "# cora-watcher-after-boot" not in host.crontab()
    assert host.crontab().startswith(theirs)


def test_a_feed_install_retires_no_watcher(host: Host) -> None:
    watcher = host.unit("cora-watcher.service", pinned=HOST, runs="old -m reporter.watcher")
    (host.state / "crontab").write_text("* * * * * x # cora-watcher-after-boot\n", encoding="utf-8")

    _installed_cleanly(host.run(**FEED))

    assert watcher.exists()
    assert "# cora-watcher-after-boot" in host.crontab()


def test_a_poller_whose_passes_already_fail_is_refused(host: Host) -> None:
    (host.state / "journal").write_text(
        ACCOUNTING + "pass failed: the keeper did not answer\n", encoding="utf-8"
    )

    done = host.run(**SCANS)

    assert done.returncode != 0
    assert "1 passes have already failed" in done.stderr


def test_the_installer_accepts_exactly_the_services_the_entrypoint_can_ask() -> None:
    """Spelled in two languages, so nothing else would notice one moving.

    A service the installer knows and the entrypoint does not installs a unit
    that will not start; one the entrypoint knows and the installer does not
    is refused at the install, with the parser ready to take it.
    """
    script = (DEPLOY / "install.sh").read_text(encoding="utf-8")
    (spelled,) = re.findall(r'^KNOWN_FAR_SIDES="([^"]+)"$', script, re.M)

    assert sorted(spelled.split()) == sorted(FAR_SIDES)


DECIDING = ("BEAMLINE", "PREFIX", "INSTANCE", "WATCH", "ARRIVALS", "PAUSE", "SCAN_PREFIX")
"""The settings that decide which process an install puts on a host and under what name."""


def test_push_forwards_every_setting_that_decides_which_process_is_installed() -> None:
    """The shipping script builds the installer's environment, and drops what it does not know.

    An installer that documents a setting the shipping script never forwards
    installs whatever its default is, and says it succeeded. So the block that
    builds the forwarded settings is run here as written, and what it hands
    the installer is read back the way the remote shell will read it, which
    is also what proves a value with a space in it arrives as one value.
    """
    push = (DEPLOY / "push.sh").read_text(encoding="utf-8")
    block = push[push.index('SETTINGS=""') : push.index('echo "Install"')]
    given = {
        "BEAMLINE": "19-bm",
        "INSTANCE": "offsite",
        "WATCH": "globus-transfer globus-compute",
        "ARRIVALS": "1",
        "PAUSE": "90",
        "SCAN_PREFIX": "19bm:TomoScan:",
        "PREFIX": "19bm:TomoScan:",
    }
    script = f'set -euo pipefail\n{block}\nprintf "%s" "${{SETTINGS}}"\n'

    done = subprocess.run(
        ["bash", "-c", script],
        env={"PATH": os.environ["PATH"], **given},
        capture_output=True,
        text=True,
        check=False,
    )

    assert done.returncode == 0, done.stderr
    forwarded = dict(word.split("=", 1) for word in shlex.split(done.stdout))
    assert forwarded == given
    installer = (DEPLOY / "install.sh").read_text(encoding="utf-8")
    unread = [name for name in DECIDING if f'{name}="${{{name}:-' not in installer]
    assert not unread, f"the installer no longer reads {unread}"
    assert set(given) == set(DECIDING)


def _records_check() -> str:
    """The installer's check that the records answer, as the installer runs it."""
    script = (DEPLOY / "install.sh").read_text(encoding="utf-8")
    blocks = re.findall(r"<<'PREFLIGHT'\n(.*?)\nPREFLIGHT\n", script, re.S)
    (check,) = [block for block in blocks if "import epics" in block]
    return check


_CHANNEL_ACCESS = """
import json, os

with open(os.environ["STUB_SEEN"], "w", encoding="utf-8") as seen:
    json.dump({k: v for k, v in os.environ.items() if "EPICS" in k}, seen)


class PV:
    def __init__(self, name, connection_timeout=None):
        self.name = name

    def wait_for_connection(self, timeout=None):
        return True
"""
"""A stand-in for the Channel Access library that records the addressing it loads with."""


@pytest.mark.parametrize(
    "written", ['"{}"', "'{}'", "{}"], ids=["double quotes", "single quotes", "bare"]
)
def test_the_records_check_searches_the_address_list_the_service_will(
    tmp_path: Path, written: str
) -> None:
    """The service is handed a quoted value without its quotes, so the check must be too.

    Kept quoted, the first and last entries of a list are not addresses, and
    the check searches a shorter list than the service: it refused an install
    whose service would have reached every record.
    """
    addresses = "first-server:5065 middle-server last-server"
    environment = tmp_path / "epics.env"
    environment.write_text(
        "EPICS_CA_AUTO_ADDR_LIST=NO\n"
        f"EPICS_CA_ADDR_LIST={written.format(addresses)}\n"
        "# EPICS_CA_SERVER_PORT=5070\n"
        "; EPICS_CA_REPEATER_PORT=5071\n",
        encoding="utf-8",
    )
    library = tmp_path / "library" / "epics"
    library.mkdir(parents=True)
    (library / "__init__.py").write_text(_CHANNEL_ACCESS, encoding="utf-8")
    seen = tmp_path / "seen.json"

    done = subprocess.run(
        [sys.executable, "-", "19bm:TomoScan:", str(environment), "StartScan", "KeeperStepId"],
        input=_records_check(),
        env={"PATH": os.environ["PATH"], "PYTHONPATH": str(library.parent), "STUB_SEEN": str(seen)},
        cwd=tmp_path,
        capture_output=True,
        text=True,
        check=False,
    )

    assert done.returncode == 0, done.stderr
    assert done.stdout.strip() == "", "every record answers the stand-in, so none is absent"
    loaded = json.loads(seen.read_text(encoding="utf-8"))
    assert loaded == {"EPICS_CA_AUTO_ADDR_LIST": "NO", "EPICS_CA_ADDR_LIST": addresses}
