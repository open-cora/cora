"""The tree's lane names its directories, and a directory left off the list fails nothing.

`TREE_STYLED` in the root Makefile is what the tree's lint and typecheck
lanes hand to ruff and pyright. A tool asked about three directories
reports on three, so a fourth outside the list is neither linted nor
typechecked, and every run stays green. `tools/` sat outside it while its
tests ran in this tier: the fleet page held an import pyright could not
resolve, and the event tail had drifted from the formatter.

So the list is compared with what git holds rather than trusted. A
directory holding tracked Python outside the projects is either in the
lane or named below with the reason it stays out. Pyright's and ruff's own
lists of directories are held to the same list, because they decide what
an editor checks and what the import sorter counts as this tree's own.
"""

from __future__ import annotations

import re
import tomllib
from typing import Any

from tests._tracked import TREE_ROOT, tracked_files

OUTSIDE_THE_LANE = {
    "spikes": "dated evidence that no lane runs, as spikes/README.md says",
}
"""Directories holding tracked Python that the lane leaves out on purpose, with the reason."""


def _tree_styled() -> set[str]:
    """The lane's directories, read from the root Makefile."""
    makefile = (TREE_ROOT / "Makefile").read_text(encoding="utf-8")
    found = re.search(r"^TREE_STYLED\s*:=\s*(.*)$", makefile, re.MULTILINE)
    assert found is not None, "The root Makefile no longer defines TREE_STYLED."
    return set(found.group(1).split())


def _python_roots() -> set[str]:
    """The first path segment of every tracked `.py` file outside the projects."""
    return {
        path.relative_to(TREE_ROOT).parts[0] for path in tracked_files() if path.suffix == ".py"
    }


def _tool(name: str) -> dict[str, Any]:
    """One tool's table in the root pyproject."""
    with (TREE_ROOT / "pyproject.toml").open("rb") as handle:
        table: dict[str, Any] = tomllib.load(handle)["tool"][name]
    return table


def test_every_directory_holding_tree_python_is_in_the_tree_lane() -> None:
    unstyled = sorted(_python_roots() - _tree_styled() - set(OUTSIDE_THE_LANE))
    assert not unstyled, (
        f"These hold tracked Python and TREE_STYLED in the root Makefile does not name "
        f"them: {unstyled}. Nothing lints or typechecks them, and no lane says so. Add "
        "them to the list, or to OUTSIDE_THE_LANE here with the reason they stay out."
    )


def test_every_directory_kept_out_of_the_lane_still_holds_python() -> None:
    stale = sorted(set(OUTSIDE_THE_LANE) - _python_roots())
    assert not stale, (
        f"These are kept out of the lane and hold no tracked Python any longer: {stale}. "
        "An exemption with nothing left to exempt would pass a directory of that name "
        "added later, unread. Remove it from OUTSIDE_THE_LANE."
    )


def test_pyright_and_ruff_name_the_same_directories_as_the_lane() -> None:
    lane = _tree_styled()
    assert set(_tool("pyright")["include"]) == lane
    assert set(_tool("ruff")["src"]) == lane
