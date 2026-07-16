# Build context is the repo root (see docker-compose.yml) so this image can
# see both proto/ (shared contracts) and this service's own source.
FROM python:3.12-slim

COPY --from=ghcr.io/astral-sh/uv:0.11 /uv /uvx /usr/local/bin/

WORKDIR /app
COPY proto proto
COPY services/github_tool services/github_tool

WORKDIR /app/services/github_tool
RUN uv sync --frozen

# Regenerate gRPC stubs at build time — same command as scripts/gen_proto.sh,
# so nothing generated is ever committed to the repo.
RUN mkdir -p src/github_tool/generated
RUN uv run python -m grpc_tools.protoc \
    -I ../../proto \
    --python_out=src/github_tool/generated \
    --grpc_python_out=src/github_tool/generated \
    --pyi_out=src/github_tool/generated \
    ../../proto/common/common.proto \
    ../../proto/tools/github_tool.proto

RUN chmod +x entrypoint.sh

ENV PATH="/app/services/github_tool/.venv/bin:$PATH"

EXPOSE 50051
ENTRYPOINT ["./entrypoint.sh"]
