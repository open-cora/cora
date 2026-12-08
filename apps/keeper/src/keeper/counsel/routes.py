"""Mount the Counsel HTTP routes, and map its errors onto status codes.

The handler raises typed errors and knows nothing about HTTP. The
translation lives here, in one place, so the same handler can serve the
MCP surface where those numbers mean nothing.

Four shapes across two aggregates, and which ones are absent matters as
much as which are here:

    400  InvalidProposalParametersError
             the values do not satisfy the operation's schema
         InvalidProposalRunsError
             a plan put forward no runs, or more than a proposal holds
         InvalidInquiryObjectiveError
             the question is empty after trimming, or too long
         InvalidInquiryObservationError
             the answer claims to have seen more steps than there are
         InvalidInquiryConclusionError
             the conclusion and the proposal beside it disagree
         InvalidInquiryGroundsError
             the grounds are not lower-case words joined by hyphens

    403  UnauthorizedError
             the caller is known and refused, which is a different fact
             from 401, where we do not know who is asking. Registered in
             `keeper.api.exception_handlers` rather than here: the class
             is shared by every context, so one mapping serves them all

    404  ProposalNotFoundError
             the id names no proposal this system has a record of
         InquiryNotFoundError
             the id names no inquiry this system has a record of

    409  ProposalAlreadyExistsError
         InquiryAlreadyExistsError
             a genesis event was asked for on a live stream
         ProposalCannotBeTakenError
             it already has a run, the run ran a different operation, or
             it is a plan of several runs, which one step cannot take
         ProposalCannotBeAdoptedError
             it is no longer open, either way it closed
         InquiryCannotBeClaimedError
             it is not open
         InquiryCannotBeAnsweredError
             it already has an answer

One 404 is registered here and raised from two aggregates.
`ProposalNotFoundError` is Counsel's own, and `answer_inquiry` raises it
when a Propose answer names a proposal nobody made, so the mapping that
already existed for the read path covers the write path too.

Six are absent and all six belong to somebody else.
`OperationNotFoundError`, `ExecutionNotFoundError` and
`ExecutionStepNotFoundError` are Execution's, raised by this context's
handlers and mapped by Execution's registration. So is
`OperationCannotBeCitedError`, which proposing either shape raises for a
retired operation, and `OperationCannotBeComposedError`, which adopting a
plan raises through the composing seam when an operation's device use
refuses a run.
`InvalidOccurredAtError` is the shared timestamp helper's, and is also
mapped by Execution, which is the context that first needed it.

FastAPI's exception handlers are app-scoped, so the context that owns
each one maps it for the whole application and a second registration
here would be the duplicate docs/reference/patterns.md warns against.
That this context relies on three registrations it does not make is not
something the source can state, so the contract tier executions them over a
Counsel route.
"""

from fastapi import FastAPI, Request, status
from fastapi.responses import JSONResponse

from keeper.counsel.aggregates.inquiry import (
    InquiryAlreadyExistsError,
    InquiryCannotBeAnsweredError,
    InquiryCannotBeClaimedError,
    InquiryNotFoundError,
    InvalidInquiryConclusionError,
    InvalidInquiryGroundsError,
    InvalidInquiryObjectiveError,
    InvalidInquiryObservationError,
)
from keeper.counsel.aggregates.proposal import (
    InvalidProposalParametersError,
    InvalidProposalRunsError,
    ProposalAlreadyExistsError,
    ProposalCannotBeAdoptedError,
    ProposalCannotBeTakenError,
    ProposalNotFoundError,
)
from keeper.counsel.features import (
    adopt_proposal,
    answer_inquiry,
    claim_inquiry,
    get_inquiry,
    get_proposal,
    list_inquiries,
    list_proposals,
    make_inquiry,
    make_proposal,
    propose_plan,
    take_proposal,
)


async def _handle_bad_request(request: Request, exc: Exception) -> JSONResponse:
    """The caller sent something this context can see is wrong."""
    _ = request
    return JSONResponse(status_code=status.HTTP_400_BAD_REQUEST, content={"detail": str(exc)})


async def _handle_not_found(request: Request, exc: Exception) -> JSONResponse:
    """The id names nothing this system has a record of."""
    _ = request
    return JSONResponse(status_code=status.HTTP_404_NOT_FOUND, content={"detail": str(exc)})


async def _handle_conflict(request: Request, exc: Exception) -> JSONResponse:
    """The request disagrees with state that is already there."""
    _ = request
    return JSONResponse(status_code=status.HTTP_409_CONFLICT, content={"detail": str(exc)})


def register_counsel_routes(app: FastAPI) -> None:
    """Include every Counsel router and register its exception handlers."""
    app.include_router(make_proposal.router)
    app.include_router(propose_plan.router)
    app.include_router(get_proposal.router)
    app.include_router(take_proposal.router)
    app.include_router(adopt_proposal.router)
    app.include_router(list_proposals.router)
    app.include_router(make_inquiry.router)
    app.include_router(claim_inquiry.router)
    app.include_router(answer_inquiry.router)
    app.include_router(get_inquiry.router)
    app.include_router(list_inquiries.router)

    for bad_request_cls in (
        InvalidProposalParametersError,
        InvalidProposalRunsError,
        InvalidInquiryObjectiveError,
        InvalidInquiryObservationError,
        InvalidInquiryConclusionError,
        InvalidInquiryGroundsError,
    ):
        app.add_exception_handler(bad_request_cls, _handle_bad_request)
    app.add_exception_handler(ProposalNotFoundError, _handle_not_found)
    app.add_exception_handler(InquiryNotFoundError, _handle_not_found)
    for conflict_cls in (
        ProposalAlreadyExistsError,
        ProposalCannotBeTakenError,
        ProposalCannotBeAdoptedError,
        InquiryAlreadyExistsError,
        InquiryCannotBeClaimedError,
        InquiryCannotBeAnsweredError,
    ):
        app.add_exception_handler(conflict_cls, _handle_conflict)


__all__ = ["register_counsel_routes"]
