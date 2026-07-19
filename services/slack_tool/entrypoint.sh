#!/usr/bin/env bash
set -euo pipefail

alembic upgrade head
exec python -m slack_tool.server
