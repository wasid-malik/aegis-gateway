class ToolError(Exception):
    """Base class for errors that get mapped to a structured gRPC status by service.py."""

    code = "INTERNAL"

    def __init__(self, message: str):
        super().__init__(message)
        self.message = message


class ValidationError(ToolError):
    code = "INVALID_ARGUMENT"


class NotFoundError(ToolError):
    """Slack returned ok:false with error:"channel_not_found"."""

    code = "NOT_FOUND"


class RateLimitedError(ToolError):
    """Slack returned 429. Unlike search_tool's Tavily integration, Slack's 429 response
    includes a real Retry-After header, so this carries the actual value rather than a
    fixed policy default."""

    code = "RATE_LIMITED"

    def __init__(self, message: str, retry_after_seconds: int):
        super().__init__(message)
        self.retry_after_seconds = retry_after_seconds


class AlreadyInProgressError(ToolError):
    """A request with this idempotency_key is already being processed by another
    concurrent call — a transient conflict, not a permanent condition, so it maps to
    ABORTED rather than ALREADY_EXISTS."""

    code = "ALREADY_IN_PROGRESS"


class UpstreamTimeoutError(ToolError):
    code = "UPSTREAM_TIMEOUT"


class UpstreamError(ToolError):
    code = "UPSTREAM_ERROR"
