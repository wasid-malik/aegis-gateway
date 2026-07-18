class ToolError(Exception):
    """Base class for errors that get mapped to a structured gRPC status by service.py."""

    code = "INTERNAL"

    def __init__(self, message: str):
        super().__init__(message)
        self.message = message


class ValidationError(ToolError):
    """The query was rejected by our own app-level check before ever reaching the database."""

    code = "INVALID_ARGUMENT"


class QueryExecutionError(ToolError):
    """The database itself rejected the query (bad column/table, type mismatch, ...)."""

    code = "INVALID_ARGUMENT"


class UpstreamTimeoutError(ToolError):
    code = "UPSTREAM_TIMEOUT"


class UpstreamError(ToolError):
    code = "UPSTREAM_ERROR"
