#!/usr/bin/env bash
set -euo pipefail

# Regenerates Python gRPC stubs from proto/ into each service's
# src/<service>/generated/ directory. Uses each service's own uv-managed
# venv (via `uv run --project`) so this script needs nothing installed
# globally beyond uv itself — the same command Docker runs at build time.
#
# Usage: scripts/gen_proto.sh [service_name ...]   (defaults to all known services)

REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
PROTO_ROOT="$REPO_ROOT/proto"

ALL_SERVICES=(github_tool sql_tool search_tool slack_tool)
SERVICES=("${@:-${ALL_SERVICES[@]}}")

for service in "${SERVICES[@]}"; do
  SERVICE_DIR="$REPO_ROOT/services/$service"
  OUT_DIR="$SERVICE_DIR/src/$service/generated"
  mkdir -p "$OUT_DIR"

  uv run --project "$SERVICE_DIR" python -m grpc_tools.protoc \
    -I "$PROTO_ROOT" \
    --python_out="$OUT_DIR" \
    --grpc_python_out="$OUT_DIR" \
    --pyi_out="$OUT_DIR" \
    "$PROTO_ROOT/common/common.proto" \
    "$PROTO_ROOT/tools/$service.proto"

  echo "Generated gRPC stubs for $service -> $OUT_DIR"
done
