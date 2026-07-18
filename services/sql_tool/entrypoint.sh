#!/usr/bin/env bash
set -euo pipefail

alembic upgrade head
exec python -m sql_tool.server
