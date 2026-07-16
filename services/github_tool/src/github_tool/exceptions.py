class ToolError(Exception):
    """Base class for errors that get mapped to a structured gRPC status by service.py."""

    code = "INTERNAL"

    def __init__(self, message: str):
        super().__init__(message)
        self.message = message


class ValidationError(ToolError):
    code = "INVALID_ARGUMENT"


class NotFoundError(ToolError):
    code = "NOT_FOUND"


class UpstreamTimeoutError(ToolError):
    code = "UPSTREAM_TIMEOUT"


class UpstreamError(ToolError):
    code = "UPSTREAM_ERROR"
