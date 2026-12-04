# Glossary

*The words this project shares with the keeper, and the few it adds.*

Every term in the first list is the keeper's, copied rather than linked, because
the two projects ship separately and a shared word that drifted would be worse than
a word written twice. The keeper's own glossary is the longer one: it also holds
the vocabulary of bounded contexts, events and projections, none of which this
project has.

A term used here and not listed is plain English.

## The work

- **Operation.** A runnable routine this system holds a record of: the name the engine knows it by, and the JSON Schema a run of it must satisfy. Defined, not registered: nothing anywhere pairs that name with that schema until the record says so.
- **Procedure.** A routine the keeper composed, written down: an ordered list of steps, each naming what it touches. The contrast with an **operation** is who authored the routine. An operation names something an engine already has and a procedure names something nothing knows until the keeper says so.
- **Step.** One element of a procedure. Two kinds: a **set**, which sends one record to one value, and a **run**, which hands an operation to whatever performs it. What a step asked for is read from the procedure and never from the execution's rendering of it.
- **Execution.** One traversal of a procedure: the record the keeper opens when it dispatches one, and how far the thing driving it got. Every step of it is either reported by a driver or left unreported, and the record says which.
- **Execution status.** How far an execution has got: Dispatched, Claimed, Running, Parked, Ready or Ended. Derived by the keeper from which events the stream carries, never stored. Read here off the status the keeper gives and never counted from outcomes. Parked is a walk that stopped at a step whose work is still running elsewhere and will be taken back, so a parked execution is not over even when every step it reached has an outcome.
- **Step outcome.** What a driver reported of one step: Done, Refused, Broken or Skipped. Absent is a fifth answer and not one of the four. Skipped means the execution reached the decision and passed the step over; absent means nothing was ever said, which is what a driver that died leaves behind.
- **Setup.** The values a beamline's conductor applies when it runs one operation, under the name a run's `config` parameter carries, with the schema those values satisfy. One per beamline, per operation, per name. A run may write over some of them, for that run alone, with its `override`. Held in the record rather than in a file on a host, so the record says what a run was asked for down to the value.
- **Revision.** Of a setup: one numbered state of its settings and settings schema, 1 at definition and one more each time it is revised. A setup is revised and never edited, so every revision stays readable, and each carries the whole of both documents rather than a difference from the one before.
- **Pinned.** Of a step of an execution: fixed, at dispatch, to the setup its run names and the revision of it that was latest then, so a revision made afterwards changes nothing that step was asked to run with. A step that takes no setup is pinned to nothing.
- **Proposal.** A run an agent put forward, or several in order, before anything has run them: which operations, with what values, who advised it, and the run that took it if one has. Each proposed run cites an operation and does not contain one. A proposal refers to no act at all, which is the whole distinction between it and a step.
- **Taken.** Of a proposal: a run step exists that ran what it proposed. Not **accepted**, which says a party considered it and said yes, and nobody did: whoever composed the procedure may simply have gone ahead.
- **Routine.** The thing out in the engine that an operation's name points at. Not modelled here, and named with a plain word rather than a term, because this system holds a reference to it and never the thing itself.
- **Engine.** Whatever actually runs a routine, outside this system. Named by role rather than by product, because which one a deployment runs is a deployment's fact. Nothing here speaks to one.
- **Inquiry.** A question put to a thinker about one execution, and what came back: who asked, what they wanted to know, and which of four conclusions was reached. It records the asking and the answer and nothing about the thinking, which happened inside a thinker over a model the keeper never saw.
- **Principal.** The authenticated caller, as a UUID. What a thinker is when it reaches the keeper, and what the keeper writes down as having asked or advised.
- **Reported.** Of a step or of an engine's account of one: performed somewhere else, and made known to this system by someone or something telling it afterwards. The contrast pair is **composed**, of the work this system authored itself. It claims only what this system can back: that it was told. "Witnessed" would fail that, because to witness is to have been present and able to vouch, and this system was neither.

## The words this project adds

The ones a reader arriving from the keeper or the conductor will not recognise.
Most are declared in the module named beside them; an objective is an argument
rather than a class, so it has no module to name.

- **Reading.** The two halves of an execution as the keeper hands them over, keyed and not yet paired: what the procedure asked for, and what the record says became of each step, with the settings each step was pinned to and the datasets custody recorded against it keyed the same way. What the reading seam returns, and the last shape the keeper's own vocabulary reaches. Declared in `case.py`.
- **Outcome.** How one step ended, in every word the record holds about it: what the driver observed, what the engine said about the run that step opened, and the class of whatever was raised. Three facts rather than one because the keeper keeps the first two as separate claims and refuses to reconcile them, and they disagree exactly where it matters: a step reported done whose engine failed. Carries no judgement on whether the step went well, since that would mean deciding which of the keeper's words mean well. Declared in `case.py`.
- **Case.** What the thinking is about: one execution, with every step the procedure composed paired against whatever the record says became of it and against the settings it was pinned to, if any, and the objective if there was one. Assembled from a reading, in the core rather than in an adapter, because the pairing is a decision and there is one place to make it. Declared in `case.py`.
- **Objective.** What a thinking is toward, in free text. Not derivable from an execution: the keeper holds what one was asked to do and never what it was for, which is why the inquiry that asks records the objective beside the question, and why a thinker reads it back from there rather than working it out. A case assembled without one is a legitimate case, and one arm of a conclusion becomes dishonest to reach from it.
- **Plan.** What a proposal puts forward: one run or several, in the order they are meant to run, each an operation and the values to run it with. One run is a plan of one, sent the same way. Every run names its own paths, because the procedure a plan becomes is fixed before its first step and carries nothing from one step to the next. `Propose` carries one as its runs, each a `Run`. Declared in `conclusions.py`.
- **Produced.** Of a step: the datasets custody recorded against it, each with every address it is held at. Read for every step whether or not it has reported, and not a judgement on how it ended, which is the outcome's to say. Declared in `case.py`, as a `Dataset` carrying `Address` values.
- **Conclusion.** What a thinker decided: `Propose`, `Stop`, `Abstain` or `Refer`. Four classes rather than one verdict field, because a field can be set wrong and a class cannot. All four are written onto the inquiry that asked, and only the first writes anywhere else. Declared in `conclusions.py`.
- **Thinking.** One read, one conclusion, and one write or two: the answer always, and a proposal before it when that is what was concluded. One thinking is of one question and is over when the writes are; a process may perform many, one after another. The noun for the act; `Thought` is the record of it and carries the case beside the conclusion. Declared in `think.py`.
- **Taking.** Asking the record for a question nobody has taken up, and being handed one or nothing. The move that makes a thinker able to find its own work, and distinct from **claiming**, which says who is answering the question once it is found. A take that comes back empty is the ordinary state of a quiet facility. Declared in `seams.py` and driven in `intake.py`.

## Two words this project does not use

- **Decision.** It would claim the thinker settled something, and nothing here settles anything: a proposal is a suggestion somebody else takes up or does not. **Conclusion** claims only that the thinking finished.
- **Recommendation.** Nearer, and still too strong for three of the four arms. `Abstain` recommends nothing and `Refer` recommends only that somebody else look, so a word that fitted one arm would have to be stretched over the others.
