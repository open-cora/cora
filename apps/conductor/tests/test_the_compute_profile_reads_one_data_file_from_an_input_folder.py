"""What the compute profile hands tomocupy for a folder input, and what it refuses.

A plan names every path before its first step runs, and a scan server names
a scan's file only while it runs, so a process step may name the folder a
scan landed in. Only the compute node can read that folder, so the remote
function finds the one data file there and the command names it through a
variable. The cases below are the ways that could go wrong without anything
noticing: a sidecar or a log counted as a second data file, a folder
holding none or several reaching tomocupy, the file found and then not
handed over, and a file input rendered some new way.

`infra/computing/reconstructions.py` imports a compute library and a token
store this suite does not need, so it is loaded with both stood in for, and
nothing below reaches either. `_reconstruct` is rebuilt from its source
alone, which is how the compute service rebuilds it on the node, so a name
it borrowed from the module would fail here as it would there. An
apptainer that writes down its arguments stands in for the container, which
makes what tomocupy would have been handed something read, not inferred.
"""

from __future__ import annotations

import ast
import importlib.util
import os
import shlex
import sys
from dataclasses import dataclass
from pathlib import Path
from types import ModuleType
from typing import TYPE_CHECKING, Any

import pytest

from conductor.adapters.globus_process import FAILED

if TYPE_CHECKING:
    from collections.abc import Callable

PROFILE = Path(__file__).resolve().parents[1] / "infra" / "computing" / "reconstructions.py"

STOOD_IN: dict[str, tuple[str, ...]] = {
    "alcf_tokens": (),
    "alcf_tokens.auth": ("ServiceName", "get_service_authorizer"),
    "globus_compute_sdk": ("Client", "Executor"),
    "globus_compute_sdk.serialize": ("AllCodeStrategies", "ComputeSerializer"),
}
"""Each module the profile imports from outside this package, with the names it takes."""

INSIDE = "/data"
"""Where the folder bound into the container appears inside it."""


@pytest.fixture
def profile(monkeypatch: pytest.MonkeyPatch) -> Any:
    """The compute profile, loaded with the libraries it imports stood in for."""
    for name, attributes in STOOD_IN.items():
        stand_in = ModuleType(name)
        for attribute in attributes:
            setattr(stand_in, attribute, object())
        monkeypatch.setitem(sys.modules, name, stand_in)
    spec = importlib.util.spec_from_file_location("compute_profile_under_test", PROFILE)
    assert spec is not None
    assert spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    monkeypatch.setitem(sys.modules, spec.name, module)
    spec.loader.exec_module(module)
    return module


@pytest.fixture
def remote() -> Callable[..., dict[str, Any]]:
    """`_reconstruct` rebuilt from its source alone, as the compute service rebuilds it.

    Its annotations are left as text: they name a type the module imports,
    and the body is what is under test.
    """
    text = PROFILE.read_text(encoding="utf-8")
    found = [
        node
        for node in ast.parse(text).body
        if isinstance(node, ast.FunctionDef) and node.name == "_reconstruct"
    ]
    assert len(found) == 1, "the compute profile no longer defines one _reconstruct"
    source = ast.get_source_segment(text, found[0])
    assert source is not None
    namespace: dict[str, Any] = {}
    exec(compile(f"from __future__ import annotations\n{source}", str(PROFILE), "exec"), namespace)
    return namespace["_reconstruct"]


@pytest.fixture
def handed(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """Where an apptainer that runs nothing writes the arguments it was started with."""
    tools = tmp_path / "tools"
    tools.mkdir()
    written = tmp_path / "handed"
    apptainer = tools / "apptainer"
    apptainer.write_text(
        f"#!/bin/sh\nprintf '%s\\n' \"$@\" > {shlex.quote(str(written))}\n", encoding="utf-8"
    )
    apptainer.chmod(0o755)
    monkeypatch.setenv("PATH", f"{tools}{os.pathsep}{os.environ.get('PATH', '')}")
    return written


@dataclass
class _Client:
    """The compute service's client, for a task that ran and returned this."""

    result: dict[str, Any]

    def get_task(self, reference: str) -> dict[str, object]:
        return {"status": "success"}

    def get_result(self, reference: str) -> dict[str, Any]:
        return self.result


def _computes(profile: Any, tmp_path: Path, client: object = None) -> Any:
    image = tmp_path / "tomocupy.sif"
    image.write_text("", encoding="utf-8")
    return profile.GlobusComputes(
        client=client,
        endpoint="endpoint",
        user_endpoint_config={},
        image=str(image),
        setup_env="",
        bind_source=str(tmp_path / "bound"),
        bind_target=INSIDE,
    )


def _place(tmp_path: Path) -> Path:
    return tmp_path / "bound" / "cora"


def _folder(tmp_path: Path, *names: str) -> Path:
    """The input folder, holding these. A name ending in a slash is a folder of its own."""
    folder = _place(tmp_path) / "runs" / "e1"
    folder.mkdir(parents=True)
    for name in names:
        entry = folder / name
        entry.parent.mkdir(parents=True, exist_ok=True)
        if name.endswith("/"):
            entry.mkdir()
        else:
            entry.write_text("", encoding="utf-8")
    return folder


def _job(profile: Any, tmp_path: Path, source: str) -> dict[str, Any]:
    place = _place(tmp_path)
    return _computes(profile, tmp_path)._job(
        f"{place}/{source}", {"rotation-axis": 1628.5}, None, f"{place}/runs/e1_rec/"
    )


def _file_name(handed: Path) -> str:
    """The file tomocupy would have been handed, read off the arguments apptainer was given."""
    arguments = handed.read_text(encoding="utf-8").splitlines()
    return arguments[arguments.index("--file-name") + 1]


PASSED_OVER = ("scan_001.config", "notes.txt", ".scan_000.h5", "previous.h5/", "logs/old.h5")
"""A sidecar, a log, a dot file, a folder named like a data file, and one inside a subfolder."""


def test_a_folder_holding_one_data_file_has_tomocupy_handed_that_file(
    profile: Any, remote: Callable[..., dict[str, Any]], handed: Path, tmp_path: Path
) -> None:
    _folder(tmp_path, "scan_001.h5", *PASSED_OVER)

    ran = remote(_job(profile, tmp_path, "runs/e1/"))

    assert ran["returncode"] == 0, ran
    assert _file_name(handed) == f"{INSIDE}/cora/runs/e1/scan_001.h5"


@pytest.mark.parametrize("names", [(), PASSED_OVER], ids=["empty", "nothing-counted"])
def test_a_folder_holding_no_data_file_is_refused_before_tomocupy_starts(
    names: tuple[str, ...],
    profile: Any,
    remote: Callable[..., dict[str, Any]],
    handed: Path,
    tmp_path: Path,
) -> None:
    folder = _folder(tmp_path, *names)

    ran = remote(_job(profile, tmp_path, "runs/e1/"))

    assert ran["returncode"] is None
    assert "holds no .h5 file" in ran["error"]
    assert str(folder) in ran["error"]
    assert not handed.exists()
    assert not (_place(tmp_path) / "runs" / "e1_rec").exists()


@pytest.mark.parametrize(
    ("names", "named"),
    [
        (("scan_001.h5", "scan_002.h5"), "scan_001.h5, scan_002.h5"),
        (tuple(f"scan_00{n}.h5" for n in range(1, 8)), "scan_005.h5 and 2 more"),
    ],
    ids=["two", "seven"],
)
def test_a_folder_holding_several_data_files_is_refused_naming_them_before_tomocupy_starts(
    names: tuple[str, ...],
    named: str,
    profile: Any,
    remote: Callable[..., dict[str, Any]],
    handed: Path,
    tmp_path: Path,
) -> None:
    _folder(tmp_path, *names, *PASSED_OVER)

    ran = remote(_job(profile, tmp_path, "runs/e1/"))

    assert ran["returncode"] is None
    assert f"holds {len(names)} .h5 files" in ran["error"]
    assert ran["error"].endswith(named)
    assert not handed.exists()
    assert not (_place(tmp_path) / "runs" / "e1_rec").exists()


def test_an_input_folder_the_compute_node_cannot_find_is_refused_before_tomocupy_starts(
    profile: Any, remote: Callable[..., dict[str, Any]], handed: Path, tmp_path: Path
) -> None:
    ran = remote(_job(profile, tmp_path, "runs/e1/"))

    assert ran["returncode"] is None
    assert "cannot be read on the compute node" in ran["error"]
    assert not handed.exists()


def test_a_file_input_has_tomocupy_handed_the_path_the_step_named_and_no_variable(
    profile: Any, remote: Callable[..., dict[str, Any]], handed: Path, tmp_path: Path
) -> None:
    job = _job(profile, tmp_path, "runs/e1/scan_001.h5")

    ran = remote(job)

    assert ran["returncode"] == 0, ran
    assert "input" not in job
    assert profile.INPUT_FILE_VARIABLE not in job["command"]
    assert _file_name(handed) == f"{INSIDE}/cora/runs/e1/scan_001.h5"


def test_a_folder_refused_on_the_compute_node_reads_back_as_a_failure_saying_why(
    profile: Any, remote: Callable[..., dict[str, Any]], handed: Path, tmp_path: Path
) -> None:
    _folder(tmp_path)
    refused = remote(_job(profile, tmp_path, "runs/e1/"))

    said = _computes(profile, tmp_path, client=_Client(refused)).state("task-1")

    assert said.state == FAILED
    assert said.detail.startswith("not run: the input folder holds no .h5 file")
