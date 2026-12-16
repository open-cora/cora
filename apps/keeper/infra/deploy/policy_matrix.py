"""Who may issue which command, and where, when this deployment stops allowing everything.

This module is the rulebook, written as data so it can be read, argued with
and replayed before it is enabled. A keeper with no `AUTHZ_POLICY_ID` hands
back `AllowAllAuthorize` instead, and every authenticated caller may then
issue every command.

**Which of those a deployment is doing is not written here, and must not
be.** Only `AUTHZ_POLICY_ID` in that host's environment file answers it,
and a sentence here claiming otherwise is a second copy that nothing
compares. This page said the keeper ran permissively for long enough that
the claim outlived the cutover it described, and it was read back as fact
by somebody planning the next change.

## The shape of it

One principal per caller, the same subjects `issue_tokens.py` mints for,
plus an administrator that runs nothing. Three bands:

    reads        every principal, no beamline
    open writes  per role, no beamline
    fenced       per role, AT one named beamline

Only eleven commands are fenced, because only eleven handlers pass a beamline
to `authorize`. Six carry it on the command; cancelling a step, retiring a
procedure, revising a setup, withdrawing a pursuit and adopting a proposal
under one read it off the record first, because the beamline each belongs to
is written there and nowhere else.
The other write slices resolve a beamline by reading a sibling aggregate and
authorize before that read, so a permission for them cannot say where yet.
`tests/architecture/test_beamline_commands_are_scoped.py` names both kinds.
Treating the fence as complete would be the dangerous misreading: it confines
who may define a procedure, retire one, define or revise a setup, register a
device, start, relay or withdraw a pursuit, adopt a proposal, adopt one
under a pursuit and cancel a step, and it does not confine who may dispatch
an execution.

## Why retiring an operation is the administrator's

An operation is one value for the whole facility. Retiring one stops every
procedure that runs it from being dispatched, at every beamline, and there is
no unretire, so a beamline account holding it could stop another beamline's
work with one call. Nothing at a beamline needs to issue it in the course of a
run: it is register maintenance a person does after a conductor stops
answering to a routine. So it goes to the subject that runs nothing, beside
the commands that govern who may do what, and defining one stays where it was.

Declaring an operation's device use sits beside it for the same reason. The
declaration decides whether every run of the routine composed for a proposal
claims a station's devices, at every beamline that runs it, and it is made
once with no way back: a beamline account holding it could free its own
transfers of any claim at another station's expense, or bind every station's
transfers to their devices for good.

Declaring an operation's place use goes there too, and the stake is a
pursuit's places rather than a station's devices. The declaration says which
values in every run of the routine are places, and a pursuit refuses a round
naming a place it does not authorize only by reading it: a beamline account
that could declare a move's two ends as naming nothing could carry its own
pursuits' data anywhere the conductors route, at every beamline that moves.

## Why reads are granted to everyone

Because a permissive keeper allows them anyway, so granting them here
narrows nothing and refusing them would be the change. Read scoping is a
separate decision: this matrix narrows writes, and narrowing reads in the
same restart would be two behaviour changes with one of them untested,
on the path every client is on constantly.

`GetActor` and `GetPolicy` are the exception and are held by the
administrator alone. No deployed client calls either, measured against both
the clients' own sources and three days of the access log, so withholding
them costs nothing a caller is doing.

## Why the administrator exists

`DefinePolicy` refuses a policy nobody can change, and the check is
`GOVERNING_COMMAND_NAMES`, today `GrantPolicyPermission`. So somebody must
hold it. Putting it on a beamline principal would let that beamline grant
itself anything, which would make the fence decorative for the one principal
most able to misuse it. A separate subject that no machine runs keeps the
power off the floor.
"""

from collections.abc import Iterator

BEAMLINES: tuple[str, ...] = ("2-bm", "7-bm", "19-bm", "32-id")

ADMIN = "admin"

TURNER = "turner"
"""The principal that notices an execution ended and moves a pursuit on.

Central, like the thinker, and for the same reason: a pursuit is turned
by something that watches the record rather than by anything standing at
a beamline. So it is not fenced and could not usefully be, because the
loops it turns are at every beamline there is.

Separate from the thinker because the two are the halves of one round and
the record should be able to say which did which. One puts the question
and the other answers it. That is attribution rather than confinement:
what actually keeps a turned pursuit safe is the aggregate, which refuses
a widened scope, a raised budget and a reopened stop whoever is asking.

Separate from the beamline principals because those already hold these
two commands and running this under one of them would file every round at
every beamline as that one station's doing, permanently, in a log with no
retire.
"""

VIEWER = "viewer"
"""The principal that tails the event log, and does nothing else.

Separate from the beamlines and from the thinker because what it holds is
facility-wide and they hold nothing that is. The log cannot be fenced to
one beamline: a beamline is named by the three events that open a stream
and by nothing that follows one, so a beamline-scoped grant would deliver
the opening of each thread and drop every claim, step and engine report
after it. Whoever reads the log reads the facility, which is a property
of the data rather than a choice this file makes, and the honest response
is one subject that is meant to.
"""

AGENT_BEAMLINES: tuple[str, ...] = ("19-bm",)
"""The beamlines where an agent works beside the operator, under a principal of its own.

An agent at a beamline is a program a person talks to, which reads what
the beamline has done and decides what to do next. Under the beamline's
principal its acts and the conductor's were one name in the record, and no
permission could be set for it alone, so it gets its own. Only where one
is deployed: a token minted for an agent nobody runs is a credential with
nobody watching it.
"""


def agent(beamline: str) -> str:
    """The subject an agent at this beamline authenticates as, `<role>-<beamline>`."""
    return f"agent-{beamline}"


AGENTS: tuple[str, ...] = tuple(agent(beamline) for beamline in AGENT_BEAMLINES)

RELAY_BEAMLINES: tuple[str, ...] = ("19-bm",)
"""The beamlines where a front end people talk through may start pursuits for them.

A relay is a program that authenticates people itself, a chat bridge or a
web form behind a sign-on, and passes on what they approved. It is not the
agent: the agent decides what to do inside a pursuit, and a pursuit is the
standing permission a person gives it, so the program that carries the
person's yes has to be a different principal from the one the yes is for.
An agent that could start its own pursuit would authorize its own work.

Only where one is deployed, for the agent's reason.
"""


def relay(beamline: str) -> str:
    """The subject a relay at this beamline authenticates as, `<role>-<beamline>`."""
    return f"relay-{beamline}"


RELAYS: tuple[str, ...] = tuple(relay(beamline) for beamline in RELAY_BEAMLINES)

SUBJECTS: tuple[str, ...] = (
    *BEAMLINES,
    "thinker",
    TURNER,
    VIEWER,
    *AGENTS,
    *RELAYS,
    ADMIN,
)

READS: tuple[str, ...] = (
    "GetDataset",
    "GetDevice",
    "GetExecution",
    "GetInquiry",
    "GetOperation",
    "GetProcedure",
    "GetProposal",
    "GetPursuit",
    "GetSetup",
    "ListDatasets",
    "ListDevices",
    "ListExecutions",
    "ListInquiries",
    "ListOperations",
    "ListProcedures",
    "ListProposals",
    "ListPursuits",
    "ListSetups",
    "ListStepsWithoutDatasets",
)

ADMIN_ONLY_READS: tuple[str, ...] = ("GetActor", "GetPolicy")

LOG_READS: tuple[str, ...] = ("ReadEventLog",)
"""The log read held by whoever follows the facility as it changes.

The viewer, the administrator and every beamline account. A beamline
holds it for its reporter's poller, which follows the log for the work it
is owed an account of rather than re-listing executions and reading each
one on every pass. A beamline's conductor shares that subject and has no
use for it: it asks what is dispatched to it, and the answer is current
state.

Not in `READS`, because `READS` is granted to every subject, and the
thinker and the turner follow nothing.

It widens nobody's extent. Every stream it returns is already readable
through the per-context reads in `READS`, which every beamline holds for
every beamline, so what changes is the shape of the answer and the thread
through it, not what a holder may learn.
"""

ADMIN_ONLY_LOG_READS: tuple[str, ...] = ("ReadFullEventLog",)
"""The log read that also returns the Actor and Policy streams.

The administrator's alone, and for the same reason `GetActor` and
`GetPolicy` are: the Policy stream is the rulebook, so a reader of it
learns which principal may issue which command where. Keeping the two
lists in step is what
`tests/architecture/test_the_log_read_mirrors_the_admin_only_reads.py`
checks, because nothing else compares a grant here against the stream
filter in `keeper.api.event_log`.
"""

FENCED: tuple[str, ...] = (
    "AdoptProposal",
    "AdoptPursuitProposal",
    "RequestExecutionCancellation",
    "DefineProcedure",
    "DefineSetup",
    "RegisterDevice",
    "RetireProcedure",
    "ReviseSetup",
    "StartPursuit",
    "WithdrawPursuit",
)
"""Ten of the commands whose handler passes a beamline to `authorize`.

`AdoptPursuitProposal`, `RequestExecutionCancellation`, `RetireProcedure`,
`ReviseSetup` and `WithdrawPursuit` are the five whose command carries no
beamline: each handler reads the record and asks about the beamline written
on it. A grant here is the same either way, one per beamline at that
beamline, so a beamline account may write its own setups and nobody else's.

A beamline account holds adopting under a pursuit beside the bare adoption
it already had, which adds nothing it could not do: it lets an operator
start work on a pursuit's authority and against its budget, and it is what
lets the agent beside that account hold the same command without holding
more than the account does.

The eleventh, `RelayPursuit`, is not here, because no beamline account holds
it. Naming the person who approved a pursuit is a relay's alone.
"""

BEAMLINE_WRITES: tuple[str, ...] = (
    "ClaimExecution",
    "DispatchExecution",
    "EndExecution",
    "ParkExecution",
    "ReportExecutionStep",
    "ReportStepRun",
    "RegisterDataset",
    "RegisterDatasetAddress",
    "RegisterDatasetManifest",
    "RecordDatasetFinding",
    "WithdrawDatasetAddress",
    "DefineOperation",
    "MakeInquiry",
    "ClaimInquiry",
    "AnswerInquiry",
    "MakeProposal",
    "ProposePlan",
    "TakeProposal",
    "OpenPursuitRound",
    "ClosePursuitRound",
    "ChargePursuit",
    "ResumePursuit",
    "FaultDevice",
    "RecoverDevice",
    "RetireDevice",
)
"""What a beamline account issues that carries no beamline to match on.

Wider than what each beamline has been measured doing, on purpose. A
beamline runs a conductor, a reporter and whatever an operator drives by
hand, and the cost of a command missing from this list is a refusal in the
middle of somebody's beamtime. The cost of one being present and unused is a
row. The fence that matters is still there: every one of these is a command
whose beamline the keeper cannot check yet, so withholding it here would buy
no confinement.
"""

THINKER_WRITES: tuple[str, ...] = (
    "MakeInquiry",
    "ClaimInquiry",
    "AnswerInquiry",
    "MakeProposal",
    "ProposePlan",
)
"""What the deployed thinker calls, read from its own source, with the plan beside the proposal.

Narrow where the beamline lists are wide, and the asymmetry is the point.
The thinker is one central process whose whole job is to answer inquiries
and propose; it is also the one principal that is not tied to a place, so a
command it holds reaches every beamline. It gets nothing that writes to a
beamline's work.

`ProposePlan` stands beside `MakeProposal` whether or not the thinker's
source calls it. A plan is a proposal put forward in several runs, granted
wherever a proposal is, because a thinker that may advise one run and is
refused the same advice in order would be confined by the shape of its
answer rather than by anything the answer could do. Like a proposal, a plan
runs nothing until somebody adopts it.
"""

TURNER_WRITES: tuple[str, ...] = (
    "OpenPursuitRound",
    "ClosePursuitRound",
)
"""Exactly what a turner calls, and narrow for the thinker's reason.

Two commands. It opens a round about an execution that ended and closes
one whose answer has landed, and everything else it needs is a read every
principal already holds.

It is granted nothing that starts a pursuit, charges one, resumes one or
withdraws one. A driver that could start one could authorize its own work,
which is the whole point of a standing permission being somebody's
deliberate act; the other three are a person's business rather than a
loop's.
"""

AGENT_WRITES: tuple[str, ...] = (
    "MakeProposal",
    "ProposePlan",
    "RecordDatasetFinding",
)
"""What an agent writes that carries no beamline: what it advises, and what it judged.

A decision becomes a proposal carrying its reasoning, and a judgement about
data, a scan taken without beam or a distance that needs an offset, becomes
a finding on the dataset. Neither runs anything.

It holds nothing a conductor or a reporter issues. Starting, claiming,
reporting and filing work stay with the beamline's own principal, because
the conductor is the part that starts work and the reporter the part that
says what the work produced; an agent that could write either could
describe work that never ran. It defines no setup and no procedure,
because a setup is the permission boundary for what may run and a person
authors it. It starts, charges, resumes and withdraws no pursuit, for the
turner's reason.
"""

AGENT_FENCED: tuple[str, ...] = ("AdoptPursuitProposal", "RequestExecutionCancellation")
"""What an agent issues only at its own beamline: starting work, and asking for it to stop.

Adopting is the one act here that runs anything, so it is fenced, and it is
adopting under a pursuit rather than the bare adoption a beamline account
holds. The pursuit is the one a person approved through a relay, and the
keeper reads it: the work runs at its beamline over its devices, every run
must stay inside its places and compute places, the pursuit must be running
rather than held or stopped, and an adoption is refused once any budget
dimension is spent and counts as one execution against it when it is not.
The agent names neither a beamline nor a device, so it cannot widen either,
and the fence refuses a pursuit at any beamline but the one it stands at.

Cancelling is fenced beside it because it acts on work rather than
advising about it, and it is granted without a person in the loop because
all it can do is stop spending: the agent cancelled a hung job by hand
when it had no other way, and through the keeper the same act is
recorded with who asked.

Whether it should adopt a particular plan inside the pursuit without asking
a person again is not a permission, and nothing here enforces it. That is
the agent's own instruction; what the keeper enforces is the pursuit.
"""

RELAY_FENCED: tuple[str, ...] = ("RelayPursuit", "WithdrawPursuit")
"""What a relay issues, only at its own beamline: starting a pursuit for a person, and stopping one.

Starting is the reason a relay exists. It names who approved the pursuit,
and the keeper refuses a budget wider than the deployment's ceiling, so a
relay can authorize no more than whoever set that ceiling allowed.
Withdrawing is beside it because a person who can say yes through the
relay has to be able to say stop through it, and stopping spends nothing.

It holds nothing that runs, reports or advises. Resuming a held pursuit
stays with the beamline account for now: a resume is a person's decision
to spend more, and the record would not say whose.
"""

ADMIN_WRITES: tuple[str, ...] = (
    "DefinePolicy",
    "GrantPolicyPermission",
    "RevokePolicyPermission",
    "RegisterActor",
    "DeactivateActor",
    "ReactivateActor",
    "RetireOperation",
    "DeclareOperationDeviceUse",
    "DeclareOperationPlaceUse",
)


def grants() -> Iterator[tuple[str, str, str | None]]:
    """Yield every permission as (subject, command_name, beamline)."""
    for subject in SUBJECTS:
        for command in READS:
            yield subject, command, None

    for command in LOG_READS:
        for subject in (*BEAMLINES, VIEWER, ADMIN):
            yield subject, command, None

    for beamline in BEAMLINES:
        for command in BEAMLINE_WRITES:
            yield beamline, command, None
        for command in FENCED:
            yield beamline, command, beamline

    for command in THINKER_WRITES:
        yield "thinker", command, None

    for command in TURNER_WRITES:
        yield TURNER, command, None

    for beamline in AGENT_BEAMLINES:
        for command in AGENT_WRITES:
            yield agent(beamline), command, None
        for command in AGENT_FENCED:
            yield agent(beamline), command, beamline

    for beamline in RELAY_BEAMLINES:
        for command in RELAY_FENCED:
            yield relay(beamline), command, beamline

    for command in (*ADMIN_ONLY_READS, *ADMIN_ONLY_LOG_READS, *ADMIN_WRITES):
        yield ADMIN, command, None


__all__ = [
    "ADMIN",
    "ADMIN_ONLY_LOG_READS",
    "ADMIN_ONLY_READS",
    "ADMIN_WRITES",
    "AGENTS",
    "AGENT_BEAMLINES",
    "AGENT_FENCED",
    "AGENT_WRITES",
    "BEAMLINES",
    "BEAMLINE_WRITES",
    "FENCED",
    "LOG_READS",
    "READS",
    "RELAYS",
    "RELAY_BEAMLINES",
    "RELAY_FENCED",
    "SUBJECTS",
    "THINKER_WRITES",
    "TURNER",
    "TURNER_WRITES",
    "VIEWER",
    "agent",
    "grants",
    "relay",
]
