class ToolError(Exception):
    """Base class for errors that get mapped to a structured gRPC status by service.py."""

    code = "INTERNAL"

    def __init__(self, message: str):
        super().__init__(message)
        self.message = message


class ValidationError(ToolError):
    code = "INVALID_ARGUMENT"


class RateLimitedError(ToolError):
    """The upstream provider returned 429 — distinct from a generic UpstreamError so callers
    can tell "we got throttled" apart from "the upstream is generally broken"."""

    code = "RATE_LIMITED"


class UpstreamTimeoutError(ToolError):
    code = "UPSTREAM_TIMEOUT"


class UpstreamError(ToolError):
    code = "UPSTREAM_ERROR"
