"""Loading a profile with the libraries it imports from outside this package stood in for.

A profile speaks to one facility's services, so it imports an SDK and a
token store this suite has no use for and must not reach. Each is put in
the module table as an empty module holding the names the profile takes,
and the profile is then loaded from its path, which is how a deployment's
entrypoint finds it as well.

A bare object stands in for a name the profile only calls at startup.
An error it catches has to be a class, because an except clause names a
class, so the SDK's base error is stood in for by `GlobusError` and the
HTTP library's by `HTTPError`, and a test raises one to play a service
that could not be asked.

A function a profile sends to run somewhere else is rebuilt by `rebuilt`
from its source alone, which is how the far side rebuilds it, so a name
it borrowed from its module fails here as it would there.
"""

from __future__ import annotations

import ast
import importlib.util
import sys
from pathlib import Path
from types import ModuleType
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from collections.abc import Callable, Mapping

    import pytest

INFRA = Path(__file__).resolve().parents[1] / "infra"

COMPUTE = INFRA / "computing" / "reconstructions.py"
COMPUTE_IMPORTS: Mapping[str, tuple[str, ...]] = {
    "alcf_tokens": (),
    "alcf_tokens.auth": ("ServiceName", "get_service_authorizer"),
    "globus_compute_sdk": ("Client", "Executor"),
    "globus_compute_sdk.serialize": ("AllCodeStrategies", "ComputeSerializer"),
    "globus_sdk": ("GlobusError",),
}
"""Each module the compute profile imports from outside this package, with the names it takes."""

BATCH = INFRA / "computing" / "batch_jobs.py"
BATCH_IMPORTS: Mapping[str, tuple[str, ...]] = {
    "alcf_tokens": (),
    "alcf_tokens.auth": ("ServiceName", "get_access_token"),
    "httpx": ("Client", "HTTPError"),
}
"""Each module the batch job profile imports from outside this package, with the names it takes."""

TRANSFER = INFRA / "transferring" / "transfers.py"
TRANSFER_IMPORTS: Mapping[str, tuple[str, ...]] = {
    "alcf_tokens": (),
    "alcf_tokens.auth": ("get_service_authorizer",),
    "globus_sdk": ("GlobusError", "TransferClient", "TransferData"),
}
"""Each module the transfer profile imports from outside this package, with the names it takes."""


class GlobusError(Exception):
    """The SDK's base error, stood in for by a class because a profile catches it."""


class HTTPError(Exception):
    """The HTTP library's base error, stood in for by a class because a profile catches it."""


CAUGHT: Mapping[str, type[Exception]] = {"GlobusError": GlobusError, "HTTPError": HTTPError}
"""The stood-in names that have to be classes, because a profile catches them."""


def load(
    path: Path, imports: Mapping[str, tuple[str, ...]], monkeypatch: pytest.MonkeyPatch
) -> Any:
    """The profile at this path, loaded with each module it imports from outside stood in for."""
    for name, attributes in imports.items():
        stand_in = ModuleType(name)
        for attribute in attributes:
            setattr(stand_in, attribute, CAUGHT.get(attribute, object()))
        monkeypatch.setitem(sys.modules, name, stand_in)
    spec = importlib.util.spec_from_file_location(f"{path.stem}_profile_under_test", path)
    assert spec is not None
    assert spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    monkeypatch.setitem(sys.modules, spec.name, module)
    spec.loader.exec_module(module)
    return module


def rebuilt(path: Path, name: str) -> Callable[..., Any]:
    """The function of this name in the profile at this path, rebuilt from its source alone.

    Its annotations are left as text: they name types the module imports,
    and the body is what is under test.
    """
    text = path.read_text(encoding="utf-8")
    found = [
        node
        for node in ast.parse(text).body
        if isinstance(node, ast.FunctionDef) and node.name == name
    ]
    assert len(found) == 1, f"{path.name} no longer defines one {name}"
    source = ast.get_source_segment(text, found[0])
    assert source is not None
    namespace: dict[str, Any] = {}
    exec(compile(f"from __future__ import annotations\n{source}", str(path), "exec"), namespace)
    return namespace[name]
