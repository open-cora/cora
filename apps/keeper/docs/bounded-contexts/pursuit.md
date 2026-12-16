# Pursuit

Pursuit is the bounded context that answers one question: what has an actor authorized a machine to go and do on its own, and how far may it get.

It holds one aggregate. A pursuit is a bounded, goal-oriented, autonomous loop: it observes an execution, asks what should run next, dispatches the answer and observes that in turn, toward one goal within one beamline, one set of scopes, the places it names and one budget, until the objective is met or a stopping condition is reached. Ten operations.

It is the newest context here, and the second whose subject is a permission rather than a thing. Authority holds the rulebook, which says which principals may call which commands and is general, standing and about the system. A pursuit is one actor's authorization of one goal, bounded and revocable and about a stretch of time. The rulebook says an agent may adopt under a pursuit at all; a pursuit is why one particular adoption at one particular beamline is allowed to happen with nobody watching.

## What a Pursuit is

One person's standing permission for a machine to chase one goal, with limits on how far it may get.

```
   Pursuit
     id          a UUID minted when the pursuit is started
     actor_id    who authorized it
     goal        what it is chasing, in words
     beamline    the one place its work may run
     scopes      the equipment it may drive
     places      where its runs may read, write and move data
     compute_places
                 where its runs may process data
     budget      the limits, in one or more dimensions
     status      Running, Held or Stopped
     rounds      what it has asked and what came back, in order
     charged     what it has spent so far
     stopped_by  who took it back, if anybody did
```

Two of those fields are the reason the whole context exists. The beamline and the scopes say where a machine may work and what it may touch, and both are stated once here rather than every time something acts. The places are the same kind of statement about data rather than devices, and [the section on them](#the-places-it-may-use) says why they came later. Everything else is the record of what that permission went on to cause.

## The two facts that may not be inferred

The whole context follows from one gap, and the gap is in [Counsel](counsel.md#what-a-proposal-does-not-say-and-why-the-caller-must).

A proposal names an operation and the values to run it with. Turning one into work needs two more facts that a proposal does not carry: the beamline it runs at, and the scopes it may drive. Both are safety-bearing, and neither can be worked out from anything on the record. So adopting a proposal makes the caller state them, every time.

That is the right answer while the caller is a person. It becomes the wrong answer the moment the caller is software, because software stating a scope is software deciding what it may touch.

A pursuit is where they are stated once.

Nothing in this context checks that whoever states them is a person, and the MCP surface carries every verb including `start_pursuit`. That is deliberate: a door an agent cannot reach is a door that gets worked around, and who may authorize a loop is [Authority](authority.md)'s question rather than this one's. What this context does instead is make the statement once and then unalterable: a budget cannot be raised, a scope cannot be widened, a place cannot be added, and every refusal is written down beside the pursuit that caused it.

```
   without a pursuit          with a pursuit

   agent proposes             agent proposes
   person states beamline     person stated beamline once, when
   person states scopes       the pursuit was started
   person adopts              the round applies what they stated
```

Nothing in the closing handler could work the two out and nothing tries. They are read off the pursuit, and no caller has any way to supply its own. The permission is checked against a record written when the pursuit was started, and every refusal is written down beside it.

## The places it may use

A plan moves data and processes it as well as collecting it: a collection here, the move of its data to a computing facility, a reconstruction there, the move of the result back. The scopes say which devices a pursuit may drive and say nothing about any of that, so before places a pursuit authorized the collection and nothing authorized the rest. A run of an operation declared to drive no device composed with no scopes and went wherever its parameters said.

So a pursuit also names places, in two lists:

```
   places           where its runs may read, write and move data
   compute_places   where its runs may process data
```

and closing a round refuses a plan whose runs name any other, before anything is composed. The refusal names the run by its place in the plan, the parameter and the place.

**Which values are places is the facility's to say.** A pursuit holds place names and a run holds parameter values, and nothing in either says that a move's `to` is a place. Each operation declares which of a run's parameters name a place and which name where it processes, its [place use](execution.md#place-use-which-the-facility-declares-too), and the close reads every run's places through that declaration and nowhere else. A run of an operation nobody has declared it for is refused rather than read as naming nothing, because a move nobody can read the ends of could go anywhere a conductor routes. A parameter a run leaves out names nothing, so a collection that does not say where it lands is checked for its devices alone.

**A pursuit naming no places authorizes none.** Its runs may drive devices and may not move or process anything. That is also how every pursuit started before places could be named reads, so those pursuits keep their device work and lose any move or process they might have proposed. The open reading, where naming no places left places unchecked, was refused for the reason the whole context exists: an agent can start a pursuit, and an agent that could skip the check by naming nothing would have been handed the decision the check takes away.

**The two lists answer two questions.** Processing at a place is not leave to carry a station's data there, so a plan that moves data to a computing facility needs it among the places as well as the compute places. A process's own input and output are inside the place it runs at, so a compute place covers them.

**Places, not routes.** Any move between two places the pursuit names is authorized, in either direction. Which pairs can move at all is the conductor's route list, which stays the outer limit whatever a pursuit says: a pursuit narrows the routes a facility installed and cannot add one.

**Stated with the pursuit, and never added to.** The places ride an event of their own, `PursuitPlacesAuthorized`, written in the append that writes the genesis and only when the pursuit names some. A field added to `PursuitStarted` would have split one event into two shapes told apart by what their payloads lack. Nothing writes places onto a pursuit afterwards, for the reason nothing widens its scopes or raises its budget, and an empty list is the one default the start route has, because it withholds rather than grants.

**A round refused for a place stays open, and is refused every time.** Neither the proposal nor the pursuit's places can change, so retrying the close meets the same refusal, and the round stays open until somebody withdraws the pursuit, which stops the pursuit rather than closing the round. A round refused because nobody declared an operation's place use goes through once somebody does.

## Why it is called Pursuit

The aggregate was deferred in Counsel under the name campaign, and the word did not survive contact with what it turned out to be. A campaign is something drawn up in advance, with a plan behind it, in a vocabulary borrowed from soldiering and from marketing. This carries no plan at all: it carries a goal and a limit, and everything between them is decided one round at a time by something that was not consulted when the goal was written.

Pursuit is the ordinary word for going after something without knowing in advance how. It also survives the failure cases, which is the test [Custody](custody.md#why-this-is-not-called-provenance) set: a pursuit that stalls is still a pursuit, and a pursuit somebody withdrew is one that was pursued for a while.

**Initiative** was rejected next door, as a name for Counsel, partly on the grounds that it also means a campaign and so collided with the sibling this became. That collision is now two real contexts rather than one and a deferral.

## The round, and why it is the unit

A pursuit does not turn in one call. Something has to happen at a beamline between the asking and the answering, and a thinker takes as long as it takes, so the asking and the answering are two calls and the round is what ties them together.

```
   open      observe one execution, put one question about it
             -> a round, numbered, and an inquiry to go with it

   ...       a thinker concludes, in its own time

   close     read the answer, act on it, end the round
             -> Advanced, Completed, Stalled or Referred
```

Rounds are numbered from zero in the order the pursuit opened them, the way an execution's steps are. The number is what the second call names, and it is what a round has instead of an id: a round is an element of one pursuit's list rather than a record anything else points at.

The execution a round observed does a second job. A pursuit refuses to open a second round about an execution it has already asked about, which makes opening one safe to retry and is most of the reason nothing has to claim a pursuit.

**Which execution a round observes is the caller's to name.** Of the execution a round names, the record checks only that it exists and that the pursuit has not asked about it already, and it holds no view on which it should be. The loop this context describes has each round observe the work the round before it dispatched, which is what a driver is there to notice. The first round has no such work to follow, so opening it is the act that sets a pursuit going, and naming its execution is for whoever started the pursuit, the way the goal and the scopes are. A resumed pursuit is in the same position, because the round that held it dispatched nothing. Until somebody opens that round with `open_pursuit_round`, a running pursuit does nothing.

## Four outcomes, and why two of them hold

A thinker reaches one of four conclusions, and the inquiry already holds which. So closing a round is not four requests. It is one request to read an answer and apply it, and a caller that could name the outcome would be able to make a pursuit act on an answer nobody gave.

```
   the thinker said     the round        the pursuit is then
   --------------------------------------------------------
   Propose              Advanced         Running
   Stop                 Completed        Stopped
   Abstain              Stalled          Held
   Refer                Referred         Held
```

The two vocabularies are kept apart on purpose. A conclusion is what a thinker reached about an execution; an outcome is what became of a round. They coincide today and are not the same kind of fact, so the round cites the inquiry rather than copying what it holds, and `ANSWERS_TO` is the one place the translation is written down.

Only the advancing outcome leaves the pursuit running, and that asymmetry is the whole control flow: a loop continues while there is something to run and stops or waits otherwise.

**Holding is the decision this context was asked for twice.** Abstain and Refer could both have stopped a pursuit, and the argument for stopping is that a loop nobody is driving is a loop that should end. The argument that won is that both are answerable. Nothing to go on may stop being true when more data lands, and a referral is answered by whoever was referred to. Neither is a reason to throw an authorization away, so neither does, and `resume_pursuit` is how one comes back. `withdraw_pursuit` is how one ends instead, straight from Held: making a person resume it first would hand the loop a turn before they could stop it, and the next turn of a loop is a dispatch.

The single read says why a held pursuit is waiting. `held_for` is how the round that holds it ended, and `held_because` is the one word that round's thinker named for its conclusion, if it named one, read off the inquiry the round put. The fold keeps which round that was, because rounds close in any order and the last one opened is not always the one whose close held it.

Completed is not reversible, and that is the only structural difference between the three that stop the loop turning. Resuming a completed pursuit would be restarting something somebody decided was finished, and doing it quietly is how an authorization outlives the intention behind it.

## A budget in seven dimensions

A budget bounds consumption across one or more dimensions, whichever runs out first. It is a mapping rather than a row of nullable columns, because the dimensions a facility cares about are not the same everywhere, and a pursuit bounded only in tokens is as legitimate as one bounded only in hours. At least one is required: a loop with no limit at all is the thing this aggregate exists to make impossible.

The seven split three ways, and the split decides what each costs to support rather than being a tidy grouping.

```
   counted     Rounds          off the pursuit's own events
               Executions      nothing reports these and nothing
                               can misreport them

   derived     WallSeconds     the clock against the moment it started,
                               so it needs no event at all

   reported    BeamSeconds     measured by whatever measures beam
               Tokens          counted by a thinker
               ComputeSeconds  how long a process ran, known to the
                               compute service that ran it
               TransferBytes   how much a move carried, known to the
                               transfer service that moved it
```

Rounds and executions are two numbers rather than one because a round that concluded without a proposal spent inference and no beamtime. An adoption under the pursuit is the other way round: one execution and no round, because no thinker was asked anything.

The reported four are the honest weak point. None is knowable here, so all four arrive from outside and are only as good as whoever sent them: a thinker that crashed before charging what it spent got it free, and nothing here can tell. **A pursuit is a governor, not an accounting system.** A charge against one of the other three is refused, at the decider and again at the fold, because a number this record computes for itself would otherwise be counted twice, which is the direction that quietly gives a loop more room than it was authorized.

The budget is checked in exactly two places: opening a round and [adopting a proposal under the pursuit](#adopting-a-proposal-under-a-pursuit) both refuse when any bounded dimension has run out. So what it limits is how many more times the loop may turn and how many more times work may start on its authority outside one. Nothing stops a round already open from closing, and nothing refuses a charge that carries a dimension past its limit, because both of those describe consumption that already happened.

The check runs before the round is counted, so a pursuit bounded at eight rounds opens eight and refuses the ninth.

## Why there is no exhaustion event

Exhaustion is derived at the moment of asking and never recorded, and the reason is one dimension rather than a preference for derivation.

Wall seconds run out at a moment nobody is present for. An event saying so would have to be written by whoever next called in, which would date the exhaustion to the discovery rather than to when it happened, and a pursuit nobody called about again would never get one at all.

So there is no exhaustion event and no status for it. What a reader sees is a pursuit still authorized and a dimension with nothing left, which are two true facts rather than one invented one. The enum's declaration order decides which dimension is named when two run out together, so the answer is the same on every machine.

The single read is where both facts show. It carries `spent`, all seven dimensions whether bounded or not, and `exhausted_by`, the first bounded one with nothing left, both worked out from the clock at the moment of the request.

## Nothing claims a pursuit

Worth stating because the nearest neighbour does. Two conductors walking one procedure would move one motor twice, so a conductor claims the work it takes up.

Two callers driving one pursuit need no such thing. Both load the pursuit, both append at the version they folded from, and the store lets exactly one through; the loser is refused by the round it finds already there. The record is what serializes them.

That is what makes the thing driving a pursuit safe to duplicate, safe to restart, and cheap to move. A driver that crashed between opening a round and hearing about it comes back, tries the same execution, and is refused rather than opening a second round and spending the budget twice.

## Why the driver is not here

Nothing in this system reacts to an event by issuing a command, and a pursuit does not change that. Something outside notices that an execution ended and calls in, the way the conductor's work intake notices that one was dispatched.

That caller holds no authority at all. It cannot widen a scope, spend past a budget or reopen a stopped pursuit, because this aggregate refuses all three. It is a thing that notices and calls, and everything it may do is written on a record it cannot edit.

Where it should live is an open question and a reversible one, which is the consequence of needing no claim. One repository with two entrypoints is cheaper than a fifth mirror in this tree, and the conductor is the obvious host because it already holds a loop that watches for work and already speaks to this system over the same surface. Nothing here depends on that answer.

## The widest write in this tree

Closing a round on the advancing outcome writes four streams across three bounded contexts, in one append.

```
   procedure     composed, and dispatched as an execution
   execution
   proposal      adopted
   pursuit       the round closed, citing both
```

Two of those are Execution's, one is Counsel's and one is this context's. What is in the window a second append would open is a beamline running work against a budget that has not been debited, and a round that can be closed again because the first close never landed.

This does not call Counsel's adopting handler, because a handler appends on its own and the four writes would stop being one. `keeper.pursuit.adopting` calls Counsel's decider for the fact Counsel owns, the proposal being adopted, and `keeper.execution.composing` for the run, and hands the appends back, and the close commits all of it with its own round beside them. The deciders are pure functions, so the decisions stay where they are modelled and only the append moves.

A run naming a setup is checked against the one the pursuit's beamline holds, and the execution pins its latest revision in the same append, exactly as an adoption does; [Counsel](counsel.md#the-setup-a-proposal-names-is-checked-where-it-is-adopted) says why the check waits until a beamline is known.

A proposal that is a [plan](counsel.md#a-plan-is-a-proposal-of-several-runs) is composed whole, as one procedure with a step per run and one execution, still in that one append. Any refusal one of its runs meets refuses the close, and the round stays open with nothing dispatched and nothing spent.

Before any of that is decided, every run's places are read through its operation's place use and checked against the pursuit's, as [the places it may use](#the-places-it-may-use) sets out. The check comes first because it needs nothing loaded beyond the operations, and a plan that names a place nobody authorized has nothing to compose. A retired operation is the one exception: the check passes over it and the composing seam refuses it, because its place use can no longer be declared and a refusal about that would send the caller after a fix that cannot be made.

### Which runs claim the pursuit's scopes

Not every run a pursuit composes drives the devices it was authorized over, and what decides is the facility rather than the pursuit. The pursuit's scopes are the bound handed to the composing seam, always, with no way for a pursuit to say a run drives nothing: a standing authorization over devices is refused empty, because a pursuit authorized over nothing could dispatch nothing.

What an operation's [device use](execution.md#device-use-which-the-facility-declares) says then decides each run. A run of an operation declared to drive no device claims none, however wide the pursuit's scopes are, so a loop that collects here and reconstructs at another facility holds the station's devices for the collection and not for the hours of transfer after it. A run of an operation declared to drive devices claims the pursuit's scopes. A proposal of one run of an operation nobody has declared claims them too, exactly as every run composed here did before anything could be declared, and a plan of several runs citing one is refused, naming the operation, which holds the round open until somebody declares it.

Letting a pursuit itself say that a run drives nothing would change what a standing authorization means, which is this context's question to answer, and nothing needs it now that an operation can say so.

Opening a round is the same shape and smaller: two streams, the inquiry and the pursuit, decided by Counsel's decider and appended here.

**Both compositions live here because the dependency cannot point the other way.** Pursuit may read Counsel and does; Counsel knows nothing of Pursuit and must not, so a slice over there that loaded a pursuit would be a cycle rather than an edge.

## Adopting a proposal under a pursuit

A round is not the only way work starts inside a pursuit. An agent that makes its own proposals, rather than answering a round's question, adopts one directly, and `adopt_pursuit_proposal` is how it does that on the pursuit's authority rather than by stating a beamline and devices of its own.

```
   adopt_proposal             adopt_pursuit_proposal

   caller states beamline     beamline read off the pursuit
   caller states scopes       scopes read off the pursuit
   places not asked about     every run's places checked
   no budget                  refused once any dimension is spent,
                              counted as one execution and no round
   no pursuit on the record   PursuitProposalAdopted on the pursuit
```

The write is the advancing close without the round: the procedure and the execution Execution composes, the proposal Counsel records as adopted, and `PursuitProposalAdopted` on the pursuit, four streams in one append. Everything but the pursuit's own event is `keeper.pursuit.adopting`, the same function the close goes through, and both the proposal and the pursuit are appended at the versions folded, so two adoptions racing past the last of a budget cannot both land.

**The pursuit must be running.** A held pursuit waits for a person and a stopped one is finished, the same reading that refuses closing a round, so neither authorizes work however it arrives.

**The budget refuses here because nothing else would.** Opening a round is where a budget stops a loop, and adopting opens no round, so without this check an exhausted pursuit would still start work. Any bounded dimension refuses it, not only executions, because a budget is whichever runs out first.

**The places are the close's rule, asked of the same function.** `keeper.pursuit.adopting` asks `keeper.pursuit.placing` for both slices, so a plan a round could not dispatch cannot be adopted here either. The two modules sit beside the slices rather than in either, because one slice may not import another, and each slice raises its own refusal with the reason handed back.

**It is authorized at the pursuit's beamline**, read off the pursuit before the authorization, the order withdrawing takes. A principal fenced to one beamline cannot adopt under a pursuit at another, and an agent granted this command and not the bare adoption cannot start work outside a pursuit at all.

What it does not check is who the pursuit was approved for. Any principal granted the command at a beamline may adopt under any running pursuit there; tying a pursuit to the one principal that may act on it would be a field on the pursuit, and nothing needs it while one agent stands at each beamline.

## Who may start one, and what keeps that safe

Whoever authenticated, through either surface. All nine operations are published on MCP, including the one that hands out a standing permission, and that is worth stating rather than leaving to be noticed: every context here publishes every slice it has, so the default carried a heavier consequence this time than anywhere it had been applied before.

An agent can therefore start a pursuit. The alternative was an HTTP-only genesis, and it was rejected: a surface a person can reach and an agent cannot is a surface that gets worked around, and the check that matters is [Authority's](../reference/glossary.md) rather than which door the call came through.

What keeps it safe is not the door. It is that a budget cannot be raised, a scope cannot be widened, a place cannot be added, a stopped pursuit cannot be reopened, and every refusal is written down beside the pursuit that caused it. A pursuit is also the only way for software to get work dispatched without a person naming a beamline, so an agent that starts one has not gained a permission it could not otherwise obtain: it has gained a record of one.

`actor_id` is written by the handler from the authenticated principal, never supplied by the caller, the way a proposal's proposer and an inquiry's asker are. A standing authorization whose author is not on the record is not an authorization.

## A pursuit a relay starts for a person

People do not hold tokens. They talk to an agent through a front end, a chat bridge or a web form behind a sign-on, and the front end is what authenticated them. When one of them approves a pursuit, the principal that calls this system is the front end, and starting the pursuit under that principal would record the front end as its author and nobody as the person who said yes.

So a pursuit has a second genesis, `relay_pursuit`, for a principal whose job is to carry a person's yes. It takes everything starting one takes, plus an approver, and it appends `PursuitRelayed` beside the genesis, in the same append. A pursuit started any other way has no approver, and nothing that reads one has to tell the two apart except to say who approved it.

**The approver is two halves, an issuer and a subject.** The issuer is the identity system the person belongs to and the subject is their id inside it: a chat workspace and a member id, a sign-on service and the subject it issues. Neither is interpreted, so a new kind of front end needs a name for its identity system and no change here. Each half is an opaque id and nothing else, because the record is append-only and [Conventions](../reference/conventions.md#personal-data) let an event carry a person's id and nothing else about them. A half holding an `@` or a space is refused, those being the shapes of an address and of a name.

**It is a claim, not a verified identity.** This system never sees the person, only the relay that heard them, and the record says that a relay vouched. Trust in the person is trust in the relay, which is why only a relay's principal holds this command: a beamline account starts pursuits on its own authority and has no use for naming somebody else as the author.

**A relay is not the agent.** The agent works inside a pursuit and the pursuit is the permission it is given. A principal that could start one for itself would need nobody's yes, so the program carrying the yes is a separate principal from the one the yes is for.

**A ceiling bounds what a relay may start.** A deployment sets one, as a limit per budget dimension, and a relayed pursuit has to bound every dimension the ceiling names, each at or under it. Every named dimension, not only those the budget mentions, because a dimension a budget leaves out is unbounded on that axis. A pursuit beyond the ceiling is refused rather than trimmed to fit, because a smaller budget would be one nobody approved. A deployment that sets no ceiling refuses every relayed pursuit, which is the direction a missing setting should fail.

**A relay may withdraw what it may start**, because a person who can say yes through it has to be able to say stop through it. Both are fenced to the relay's beamline, and withdrawing reads the beamline off the pursuit before it authorizes, so the principal that speaks for one beamline's people cannot stop another beamline's work. Resuming a held pursuit stays with the beamline account, because a resume is a decision to spend more and the record would not say whose.

## Which commands may carry a time

R8 in [Naming](../reference/naming.md#r8-ask-whether-the-record-makes-the-fact-or-describes-one) splits these seven to one.

```
   start_pursuit         no time    authorizing is an act performed here
   relay_pursuit         no time    so is authorizing on a person's word
   open_pursuit_round    no time    so is putting a question
   close_pursuit_round   no time    so is reading an answer and acting on it
   adopt_pursuit_proposal
                         no time    so is starting work on its authority
   resume_pursuit        no time    so is putting it back to work
   withdraw_pursuit      no time    so is revoking
   charge_pursuit        a time     it was consumed somewhere else
```

The seven are speech acts, and a speech act happens where it is spoken: there is no earlier moment out in the world to be late to. Closing is the one worth arguing about, because an answer came from a thinker at some earlier moment. What the command does is tell this system to read an answer already on the record and act on it, and the moment this system acts is the moment the round ended. When the thinker concluded is on the inquiry.

`charge_pursuit` describes rather than makes, so it takes the caller's moment and falls back to the clock, beside `report_step` and away from the seven around it.

## Idempotency, and the one transition that takes a key

Four of the eight writing slices take a retry key and four do not.

```
   start_pursuit         key     a retry without one is a second standing
                                 authorization nobody asked for
   relay_pursuit         key     for the same reason
   charge_pursuit        key     charges add rather than replace, so a
                                 redelivered one spends the budget twice
   withdraw_pursuit      key     the only transition in this tree with one
   open_pursuit_round    none    the pursuit refuses a second round about
                                 an execution it already asked about
   close_pursuit_round   none    a round that already closed refuses
   adopt_pursuit_proposal
                         none    a proposal already adopted refuses
   resume_pursuit        none    a running pursuit refuses
```

The four that go without are protected by something better than a cache: the domain refuses the duplicate. That matters most on closing and adopting, where the duplicate a retry would otherwise make is a second execution at a beamline.

**Withdrawing is the exception, and it is a deliberate one.** A 409 is the right answer to somebody stopping a pursuit that had already stopped, and the wrong answer to one person's own retry after a timeout. Those are different events and only a key tells them apart, so a replayed withdrawal carrying its key is a second 204 and a withdrawal arriving without one still meets the decider. The contract tier pins both halves, because a cache that answered every repeat would hide the fact worth being told.

Getting there meant fixing the chassis rather than this context. `with_idempotency` could not wrap a handler returning None: the store recorded a completed call by storing a non-null result, so a stored None read back as no row at all. Postgres refused the write after the handler had already appended its events, which is a 500 for a call that worked, and the in-memory adapter lost the row and ran the handler a second time.

The store names the state in a column now instead of inferring it from which column is null, which is the same move this context's read model made and for the same reason. `withdraw_pursuit` was the slice that found it, and is the first caller of the codec pair that had been sitting in the chassis unused and unusable.

## Why the read model stores a status

Every status in this system is derived in the fold and stored nowhere. On the read side that is not the question, because a projection has to write something into a row, and the question is whether the row carries a status at all.

Eight read models here, and five aggregates have a status at all: the operation, the procedure and the dataset have none, so their tables never faced the question. The five that did answer it two ways. The proposal and inquiry tables refuse a column, because their states only ever go forwards, so a nullable reference and a pair of nullable timestamps carry the whole of each and a status beside them would be one fact written twice. The execution, device and pursuit tables carry one.

The split is not stored against derived. It is whether the states go one way. A pursuit's do not: Held becomes Running when somebody resumes and may become Held again on the next round, so timestamps would have to record the last of an unbounded sequence rather than whether something happened. A device is the same shape, recovering much the way a pursuit resumes, which is why `proj_pursuit_pursuit_summary` is the third table here to carry a status and the second whose states revisit.

A written status can disagree with the fold, which is the cost all three pay. What makes the claim checkable here is that both sides answer one port contract suite and neither can see the other, and one of its checks walks a single pursuit forwards and back through all three states.

Every arm of the projection writes values the event carries, because delivery is at-least-once and an arm that read the row before writing it would count a redelivered event twice. The round count is where that took a decision rather than falling out: a counter is the natural shape and it is the wrong one, so the count is written as the round's own index plus one, and a round delivered twice writes the same number twice. The inquiries the rounds put are the one column appended to, and an inquiry already there is not added again, so a redelivered round lists its question once.

A charge moves no column on this row. What a pursuit has spent is not on it, so subscribing would make the worker wake for every token a thinker reports.

## What it reaches across for

Four doors, which is more than any other context has, and the count is the price of being the context where the loop closes.

```
   keeper.execution.aggregates    5 names   two existence checks, and the
                                            type a plan's operations are
                                            kept as
   keeper.execution               2 names   compose_runs, resolve_setups
   keeper.counsel.aggregates      9 names   write an inquiry, read one back,
                                            adopt a proposal
   keeper.counsel                 5 names   two commands, one context, two
                                            deciders
```

Every door is sized by what this context actually imports, which is the only honest way to size one, and `test_tach_edges_are_used.py` is what keeps that true. `Execution`, `Proposal` and `Inquiry` are all loaded here and none of them is on a door, because the handler tests fields off them and hands them to deciders that declare their own types. `Operation` was the fourth until plans: adopting a plan on a pursuit's authority loads each run's operation once and keeps the loaded ones by id, and that mapping writes the type down.

The Execution feature door is two names, and the first would have been six. The composing seam, `compose_runs` now and `compose_one_run` when it composed one run, was extracted from Counsel's adoption slice before this context's second caller was written, precisely so that two contexts would not hold two copies of one account of how Execution composes a run. That the door is narrower is the smaller half of the gain. The larger half is that neither caller any longer knows that a procedure is defined and then dispatched, or that the dispatch needs the procedure folded first. The second name, `resolve_setups`, finds the setup a proposal's run names, which reads a store and so cannot happen inside the composing seam.

**Nothing reaches into Pursuit.** There is no door pointing this way and no sibling imports this package, which is what being the top of the stack looks like. The context reads three others and is read by none.

## The operations

| What it does | HTTP | MCP tool | On success |
| --- | --- | --- | --- |
| Authorize a loop | `POST /pursuits` | `start_pursuit` | `201` with the new id |
| Authorize one on a person's word | `POST /pursuits/relayed` | `relay_pursuit` | `201` with the new id |
| Find them | `GET /pursuits` | `list_pursuits` | `200` with a page of pursuits |
| Read one back | `GET /pursuits/{pursuit_id}` | `get_pursuit` | `200` with the pursuit |
| Ask the next question | `POST /pursuits/{pursuit_id}/rounds` | `open_pursuit_round` | `201` with the question to answer |
| Act on the answer | `POST /pursuits/{pursuit_id}/rounds/{round_index}/close` | `close_pursuit_round` | `200` with what the round came to |
| Start work on its authority | `POST /pursuits/{pursuit_id}/proposals/{proposal_id}/adopt` | `adopt_pursuit_proposal` | `201` with the execution it dispatched |
| Record what it spent | `POST /pursuits/{pursuit_id}/charges` | `charge_pursuit` | `201` with the running total |
| Let a held one carry on | `POST /pursuits/{pursuit_id}/resume` | `resume_pursuit` | `204` |
| Take the authorization back | `POST /pursuits/{pursuit_id}/withdraw` | `withdraw_pursuit` | `204` |

Rounds are a subcollection rather than a verb, because opening one creates something that is then addressable, and closing is a verb on the round rather than on the pursuit. Charges are a collection for the same reason: each call adds one to a list rather than transitioning anything. Both answer 201, beside the two geneses, because all of them create something. Resuming and withdrawing are verbs on the pursuit and answer 204, because neither creates anything and handing the record back would make the common case pay for the rare one.

The single read carries the whole authorization: the goal, the beamline, the scopes, the budget, who authorized it and, when a relay started it, who the relay said approved it, whether it still stands and who stopped it. Every field is what somebody would be reading it to check. Beside it come where the budget stands and, while the pursuit is held, why, and beside the rounds the proposals adopted under it outside one, so a reader can find every execution `spent` counts.

The listing has three filters, which follows [Equipment's](equipment.md#the-listing-and-why-it-has-three-filters) rule rather than Counsel's, and for a comparable reason: each filter has a caller who cannot work without one. The extra against the sibling listings is the beamline, and a pursuit names one in a way a proposal or an inquiry does not, because it is the authorization to run work there. So `?beamline=2-bm&status=Running` is the question somebody standing at a beamline asks, and `?status=Held` is the other one, which loops have stopped asking and are waiting for a person. Each row says which of the two answerable conclusions put it there, because one needs attention and the other needs data.

The third is the inquiry, and it is the thinker's. A thinker answering a question a round put has to know what the loop allows and what its earlier rounds did, or it chooses the next step blind, and an inquiry cannot say which pursuit put it: Counsel knows nothing of Pursuit, and the round that pairs the two lives in the pursuit's stream. So `?inquiry_id=` narrows the page to the one pursuit whose round put that question, or to nothing. The row keeps every inquiry its rounds put to be found by, and hands none of them back, for the reason it carries no rounds.

## What the stream holds

There is no pursuits table. A pursuit is worked out by replaying its events every time it is read.

```
   PursuitStarted      pursuit_id, actor_id, goal, beamline, scopes,
                       budget, occurred_at
   PursuitPlacesAuthorized
                       pursuit_id, places, compute_places, occurred_at
   PursuitRelayed      pursuit_id, issuer, subject, occurred_at
   PursuitRoundOpened  pursuit_id, round_index, execution_id, inquiry_id,
                       occurred_at
   PursuitRoundClosed  pursuit_id, round_index, outcome, proposal_id,
                       dispatched_id, occurred_at
   PursuitProposalAdopted
                       pursuit_id, proposal_id, dispatched_id, occurred_at
   PursuitCharged      pursuit_id, dimension, amount, occurred_at
   PursuitResumed      pursuit_id, actor_id, occurred_at
   PursuitWithdrawn    pursuit_id, actor_id, occurred_at
```

Opening and closing a round are two events rather than one, because something has to happen at a beamline in between and that takes as long as it takes. The opening names the run it looked at and the question it asked; the closing names what came back and the work that came of it.

The places ride beside the genesis rather than inside it, in the same append and only when the pursuit names some, so a pursuit started without places is the genesis alone, which is also every pursuit from before places could be named. A relayed pursuit's approver rides the same way, last in the append, so the three events of the widest genesis land together or not at all.

A charge records what one round spent in one dimension, and charges add rather than replace. Only the four dimensions this system cannot measure for itself are written down; the other three are counted from the rounds, the adoptions and the clock, so writing one of those would count it twice and the attempt is refused.

The three events that stop or restart a pursuit each name the person who did it, because who took a permission back is the fact somebody will be looking for.

## What gets refused

| Refusal | Status | What happened |
| --- | --- | --- |
| `InvalidPursuitGoalError` | 400 | The goal is empty, too long, or not text. |
| `InvalidPursuitBeamlineError` | 400 | The beamline is not a usable name. |
| `InvalidPursuitScopesError` | 400 | The scopes are empty or malformed. |
| `InvalidPursuitPlacesError` | 400 | A place or a compute place is empty or too long, or there are too many of one kind. No places at all is not refused. |
| `InvalidPursuitBudgetError` | 400 | No limit was given, or one of them is not a positive number. |
| `InvalidPursuitApproverError` | 400 | Half of a relayed pursuit's approver is empty, too long, holds a control character, or holds an `@` or a space. |
| `InvalidPursuitChargeError` | 400 | The charge names a dimension this system counts for itself. |
| `UnauthorizedError` | 403 | We know who is asking and they may not. Different from 401, where we do not know. |
| `PursuitExceedsCeilingError` | 403 | A relayed pursuit leaves a dimension the ceiling names unbounded, or asks for more of one than the ceiling allows, or this deployment sets no ceiling. |
| `PursuitNotFoundError` | 404 | The id names no pursuit. |
| `PursuitAlreadyExistsError` | 409 | Starting or relaying was aimed at an id that already has a history. |
| `PursuitRoundCannotBeOpenedError` | 409 | The pursuit is held or has stopped, has spent one of its budget dimensions, or has already asked about this run. |
| `PursuitRoundCannotBeClosedError` | 409 | No such round, it is already closed, or its question has no answer yet. Or, on a proposal, a run names a place or a compute place the pursuit does not authorize, or is of an operation whose place use nobody has declared; the reason names the run, the parameter and the place. |
| `PursuitProposalCannotBeAdoptedError` | 409 | The pursuit is held or has stopped, or has spent one of its budget dimensions. Or a run of the proposal names a place or a compute place the pursuit does not authorize, or is of an operation whose place use nobody has declared; the reason names the run, the parameter and the place. A proposal no longer open is Counsel's refusal. |
| `PursuitCannotBeResumedError` | 409 | It is running, or it was stopped for good. |
| `PursuitCannotBeWithdrawnError` | 409 | It has already stopped. |
| `ConcurrencyError` | 409 | The pursuit changed between the read and the write. Read it again and decide again. |
| `IdempotencyConflictError` | 422 | The same retry key came back with a different body, so no saved answer can be right. |

A budget with no limit at all is refused at the door. A loop with nothing bounding it is the exact thing this context exists to make impossible, so there is no way to write one down.

Refusing a second round about a run it has already asked about is what makes opening one safe to retry, and it is most of the reason nothing has to hold a lock on a pursuit.

## Where the code is

```
   src/keeper/pursuit/
     aggregates/pursuit/        state, events, the fold, its two read paths, the
                                genesis both starting slices share, and the
                                summary a list shows with the port over it
     adapters/                  the two ways to read a summary: the projection
                                table, or a fold when there is no database
     projections/               what keeps the table in step with the log,
                                and the call that hands it to the worker
     features/
       start_pursuit/           command, decision, handler, route, tool
       relay_pursuit/           the same genesis, an approver and a ceiling
       open_pursuit_round/      two streams in one append, across two contexts
       close_pursuit_round/     four streams in one append, across three
       adopt_pursuit_proposal/  the same four, with no round
       charge_pursuit/          the one describing command here
       resume_pursuit/          refused from two of the three states
       withdraw_pursuit/        refused from one
       get_pursuit/             a query slice, so no decider
       list_pursuits/           the query a fold cannot serve
     adopting.py                what closing and adopting under a pursuit share:
                                load, check places, compose, adopt
     placing.py                 the places rule that sharing asks
     routes.py                  HTTP mounting and the error-to-status mapping
     tools.py                   MCP tool registration
     settings.py                the ceiling on what a relay may start
     wire.py                    which handler gets idempotency, which gets tracing
```

No context module, although this context crosses more boundaries than any other. A context module exists to carry another aggregate's state into a pure decision, and none of the eight deciders here takes one: what they decide is about the pursuit alone. Closing a round is the clearest case, because it looks like the exception. The outcome arrives already worked out, since working it out means reading an inquiry and a decision function never reads from a store, so the handler does the translation and the decider rules on whether the round may close at all.

Custody reaches across without one too, and for the opposite reason: there the sibling's state is checked for existence and nothing is read off it. The five that exist are in Counsel and Execution.

## What lands first

Four commits first, and a fifth that is not this context's; places came later.

**The first** was the aggregate, `start_pursuit`, `withdraw_pursuit` and `get_pursuit`. No projection and no migration, because events share one table. It moved `EXPECTED_BC_COUNT` to 7, `EXPECTED_AGGREGATE_COUNT` to 10 and `EXPECTED_SLICE_COUNT` to 43, and added one stream type, three OpenAPI paths and three MCP tools to their pinned sets.

**The second** was one turn of the loop: `open_pursuit_round`, `charge_pursuit` and `resume_pursuit`. It is where the budget started being enforced and where the first cross-context append in this package landed.

**Then the seam**, which belongs to Execution rather than here. `compose_one_run`, since grown into `compose_runs`, was extracted from Counsel's adoption slice, taking that context's door onto Execution's aggregates from eighteen names to twelve and its door onto the feature layer from six to one. It was done before the second caller was written rather than after, which is why this context's feature door was born at one name instead of being stood up at six and then cut down.

**The third** was `close_pursuit_round`, which is where the loop actually closes and advice becomes work without a person in the way. It is the widest write in the tree and the reason the seam was worth extracting.

**The fourth** was `list_pursuits`, with the projection, its table, its bookmark, both adapters, a migration and a port contract suite of twenty-two checks. It was never optional, only later: until it existed the only way to know a pursuit was running at your beamline was to have been told its id.

**Places came after plans**, once a plan could put a move and a process beside a collection, with compute seconds and transfer bytes beside them in the budget. `PursuitPlacesAuthorized` and the check at close are this context's; the place use the check reads is Execution's, with its own slice and migration. Nothing changed on this side's read model, because the listing carries neither the scopes nor the places.

**Relays came after places**, once people approved pursuits through a front end that holds the token rather than holding one themselves. `relay_pursuit`, `PursuitRelayed` and the ceiling are this context's; who holds the command is the deployment's policy. Starting moved its events into a genesis both slices call, because one slice may not import another, and nothing changed on the read model, because the listing carries no approver.

**Adoption under a pursuit came after relays**, once a person could approve a pursuit and the agent it was approved for still adopted its own proposals with nothing reading the pursuit. `adopt_pursuit_proposal`, `PursuitProposalAdopted` and the places rule moving out of the close into a module both slices ask are this context's; taking the bare adoption away from the agent is the deployment's policy. Nothing changed on the read model, because the listing counts rounds and an adoption opens none.

## What is not here yet

**What a pursuit has spent, on the listing.** The single read reports all seven dimensions and the one that ran out. The listing carries a round count, so finding every pursuit at a beamline that has nothing left means reading each one.

**The driver.** Discussed above, and the only reason its absence is comfortable is that hosting it is reversible.

**Anything that charges a reported dimension.** Compute seconds and transfer bytes are charged the way beam seconds and tokens are, through `charge_pursuit`, and nothing in this tree calls it for any of the four yet. The services that ran a process and moved a file know what each cost, and whatever watches them is where a charge would come from. Until something does, a pursuit bounded only in those dimensions never runs out.

**Anything that ends a round refused for a place.** The round stays open and the pursuit stays running with an answer it can never act on, and the refusal is in the reply to whoever tried to close it rather than on the record. Feeding that refusal back to the thinker as the input to another round is the shape the facility wants, and nothing does it yet.

**Places at an adoption outside a pursuit.** Adopting a plan directly asks a person for a beamline and devices and asks nothing about places, so a plan adopted that way moves data wherever its runs say, within the conductors' routes. Adopting under a pursuit is the bounded way, and an agent holds only that one.

**Any second pursuit at one beamline being noticed.** A pursuit names a beamline and does not reserve it. Two at the same one are two records that happen to agree, and what stops them colliding is whatever stops two operators colliding. An event-sourced aggregate has no consistency boundary spanning its siblings, which is the same gap [Equipment](equipment.md#why-the-address-is-the-identity) refuses to hide for device addresses.

**Anything that notices a round no close can act on.** A plan citing an operation nobody has declared refuses every close of the round that proposed it, so the round stays open and the pursuit stays running with an answer it cannot act on, until somebody declares the operation. Nothing here holds the pursuit or says why it stopped turning; the refusal is in the reply to whoever tried to close it.

**Any way to give a pursuit more room.** A budget cannot be raised, and the honest way to authorize more is to start another pursuit. That is deliberate, and it costs something real: a loop that stalls one round short of its objective is restarted rather than extended, and the new record does not know what the old one learned.

**A reason on a withdrawal.** Why somebody stopped a loop is free text and this context holds none. It is the same refusal a proposal's rationale got, and it is weaker here, because a person withdrawing at two in the morning is exactly the person with something to say.

**Any account of what the loop learned.** A pursuit records what it was authorized to do and what it did. What made round six different from round five is in the thinker, which does not record it either.

**A schedule.** Nothing says when a pursuit should next act. That is the caller's business, and a field here would be an instruction this system has no way to carry out.

**Anything that ends an exhausted pursuit.** Two acts reach Stopped, a withdrawal and a round completing, and running out of budget is neither. It is a fact about the clock and a counter rather than something anybody did, which is why it has no event, and the consequence is that an exhausted pursuit reads as Running on every surface here and stays that way until somebody withdraws it. What it cannot do is open another round. The single read names the dimension that ran out; the listing's status filter cannot tell the two apart.
