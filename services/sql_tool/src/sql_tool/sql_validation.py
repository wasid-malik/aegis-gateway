import sqlparse

from sql_tool.exceptions import ValidationError

_MAX_QUERY_LENGTH = 4000


def validate_select_only(query: str) -> str:
    """Rejects anything that isn't exactly one SELECT statement.

    This is a best-effort app-level filter, not the real safety boundary —
    query_executor.py runs the validated query through a Postgres role that
    only has SELECT granted, so even a bug here can't cause damage.
    """
    query = query.strip()
    if not query:
        raise ValidationError("query must not be empty")
    if len(query) > _MAX_QUERY_LENGTH:
        raise ValidationError(f"query must not exceed {_MAX_QUERY_LENGTH} characters")

    statements = sqlparse.parse(query)
    if len(statements) != 1:
        raise ValidationError("exactly one SQL statement is allowed (no chained/multiple statements)")

    statement = statements[0]
    if statement.get_type() != "SELECT":
        raise ValidationError("only SELECT statements are allowed")

    return str(statement).strip().rstrip(";").strip()
