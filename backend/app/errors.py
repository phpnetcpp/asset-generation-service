class AppError(Exception):
    """Base for errors the API translates into an HTTP response."""

    status_code = 500
    code = "internal_error"

    def __init__(self, message: str) -> None:
        super().__init__(message)
        self.message = message


class NotFound(AppError):
    status_code = 404
    code = "not_found"


class Conflict(AppError):
    status_code = 409
    code = "conflict"


class InvalidInput(AppError):
    status_code = 422
    code = "invalid_input"


class WorkflowFailure(Exception):
    """Raised by a workflow to signal a run failed for a domain reason.

    Anything else escaping a workflow is treated as an unexpected bug: both fail
    the attempt, but only this one is a message we are happy to show a user.
    """

    retryable = True

    def __init__(self, message: str, cost_micro_usd: int = 0) -> None:
        super().__init__(message)
        # A failed upstream call is often still billed, so a workflow can report
        # what the doomed attempt cost us.
        self.cost_micro_usd = cost_micro_usd


class UpstreamUnavailable(WorkflowFailure):
    pass


class WorkflowTimeout(WorkflowFailure):
    pass
