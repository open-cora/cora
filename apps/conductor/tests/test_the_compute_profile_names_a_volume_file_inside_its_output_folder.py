"""Where the compute profile tells tomocupy to write, by the format a setup asks for.

tomocupy reads its output setting as a folder when it writes slices and
as a file stem when it writes one volume file. A step names a folder, so
`infra/computing/reconstructions.py` hands the folder through for slices
and a stem inside it for a volume file. Handed the folder for a volume,
tomocupy would write a file named only `.h5` inside it.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

import pytest

from tests import _profiles

if TYPE_CHECKING:
    from pathlib import Path

PROFILE = _profiles.COMPUTE

INSIDE = "/data"
"""Where the folder bound into the container appears inside it."""


@pytest.fixture
def profile(monkeypatch: pytest.MonkeyPatch) -> Any:
    """The compute profile, loaded with the libraries it imports stood in for."""
    return _profiles.load(PROFILE, _profiles.COMPUTE_IMPORTS, monkeypatch)


def _output_setting(profile: Any, tmp_path: Path, settings: dict[str, object]) -> str:
    """The output setting tomocupy is started with, read off the command the job carries."""
    image = tmp_path / "tomocupy.sif"
    image.write_text("", encoding="utf-8")
    computes = profile.GlobusComputes(
        client=None,
        endpoint="endpoint",
        user_endpoint_config={},
        image=str(image),
        setup_env="",
        bind_source=str(tmp_path / "bound"),
        bind_target=INSIDE,
    )
    place = tmp_path / "bound" / "cora"
    job = computes._job(
        f"{place}/data/runs/e1/scan_001.h5", settings, None, f"{place}/analysis/runs/e1_rec/"
    )
    tokens = job["command"].split()
    return tokens[tokens.index("--out-path-name") + 1].strip("'")


@pytest.mark.parametrize("save_format", ["h5", "h5links", "h5sino"])
def test_a_volume_file_format_has_tomocupy_write_a_named_file_inside_the_output_folder(
    profile: Any, tmp_path: Path, save_format: str
) -> None:
    written = _output_setting(profile, tmp_path, {"save-format": save_format})

    assert written == f"{INSIDE}/cora/analysis/runs/e1_rec/recon"


@pytest.mark.parametrize("settings", [{"save-format": "tiff"}, {}])
def test_slices_or_no_format_named_have_tomocupy_handed_the_output_folder_itself(
    profile: Any, tmp_path: Path, settings: dict[str, object]
) -> None:
    written = _output_setting(profile, tmp_path, settings)

    assert written == f"{INSIDE}/cora/analysis/runs/e1_rec/"
