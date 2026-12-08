"""The name a handed-off batch job is given, and the words for how it stopped, in two projects.

`apps/conductor/infra/computing/batch_jobs.py` submits a batch job
through a facility's IRI API and names it in the record as a word, the
resource and the job id. It also decides, while the walk still waits,
which of the facility's words mean the job has stopped.

`apps/reporter/src/reporter/adapters/iri_jobs.py` takes the name apart
when the poller comes round to ask how the job went, and decides the same
thing from the same words.

Neither can import the other, because they ship as separate repositories,
so each spells the format and the words out. This is the only thing that
reads both.

## Why drift here is quiet

Nothing raises. A reader that does not recognise the writer's word treats
the reference as a stranger's, logs it and leaves it, and the step stays
handed off for good, which displays as a job still in the queue. An exit code
meaning a job stopped with work left, read so by one side only, is a job
one side says to submit again and the other calls broken. A word
for a stopped job that only one side knows is a job the walk reports as
finished and the poller reports as still going, or the other way round.
"""

from __future__ import annotations

import ast
from pathlib import Path

TREE = Path(__file__).resolve().parents[1]

WRITING = TREE / "apps" / "conductor" / "infra" / "computing" / "batch_jobs.py"
READING = TREE / "apps" / "reporter" / "src" / "reporter" / "adapters" / "iri_jobs.py"

SHARED = (
    "REFERENCE_SCHEME",
    "REFERENCE_SEPARATOR",
    "JOB_COMPLETED",
    "JOB_FAILED",
    "JOB_CANCELED",
    "UNFINISHED_EXIT",
    "WALLTIME_EXIT",
    "UNFINISHED",
)
"""Every literal the two have to say the same way.

The format, then the stopped words, then the two exit codes of a job that
stopped with work left and the word its reason begins with.
"""

FIELDS = "REFERENCE_FIELDS"


def _literals(module: Path) -> dict[str, object]:
    """Every module-level `NAME: Final = <constant>` in one file, a negative number included."""
    tree = ast.parse(module.read_text(encoding="utf-8"))
    found: dict[str, object] = {}
    for node in tree.body:
        if isinstance(node, ast.AnnAssign) and isinstance(node.target, ast.Name):
            if isinstance(node.value, ast.Constant):
                found[node.target.id] = node.value.value
            elif (
                isinstance(node.value, ast.UnaryOp)
                and isinstance(node.value.op, ast.USub)
                and isinstance(node.value.operand, ast.Constant)
                and isinstance(node.value.operand.value, int)
            ):
                found[node.target.id] = -node.value.operand.value
        elif isinstance(node, ast.Assign) and isinstance(node.value, ast.Constant):
            for target in node.targets:
                if isinstance(target, ast.Name):
                    found[target.id] = node.value.value
    return found


def test_both_projects_still_declare_what_this_rule_compares() -> None:
    """The guard, so that comparing two empty sets cannot pass quietly."""
    for module in (WRITING, READING):
        declared = _literals(module)
        missing = [name for name in (*SHARED, FIELDS) if name not in declared]
        assert not missing, (
            f"{module.relative_to(TREE)} no longer declares {missing}, so the "
            "comparison below would pass over the part that went."
        )


def test_the_submitter_and_the_watcher_agree_on_how_a_job_is_named_and_when_it_stopped() -> None:
    writing, reading = _literals(WRITING), _literals(READING)
    differing = {
        name: (writing.get(name), reading.get(name))
        for name in (*SHARED, FIELDS)
        if writing.get(name) != reading.get(name)
    }

    assert not differing, (
        "The engine that submits a batch job and the watcher that finishes its "
        f"record disagree about {sorted(differing)}: {differing}. Neither can "
        "import the other, so both spell it out and this is the only thing "
        "that reads both. A reader that does not recognise the writer's "
        "reference leaves the step handed off for good."
    )
