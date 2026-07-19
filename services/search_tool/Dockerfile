# Build context is the repo root (see docker-compose.yml) so this image can
# see both proto/ (shared contracts) and this service's own source.
FROM python:3.12-slim

COPY --from=ghcr.io/astral-sh/uv:0.11 /uv /uvx /usr/local/bin/

WORKDIR /app
COPY proto proto
COPY services/search_tool services/search_tool

WORKDIR /app/services/search_tool
RUN uv sync --frozen

# Regenerate gRPC stubs at build time — same command as scripts/gen_proto.sh,
# so nothing generated is ever committed to the repo.
RUN mkdir -p src/search_tool/generated
RUN uv run python -m grpc_tools.protoc \
    -I ../../proto \
    --python_out=src/search_tool/generated \
    --grpc_python_out=src/search_tool/generated \
    --pyi_out=src/search_tool/generated \
    ../../proto/common/common.proto \
    ../../proto/tools/search_tool.proto

RUN chmod +x entrypoint.sh

ENV PATH="/app/services/search_tool/.venv/bin:$PATH"

EXPOSE 50053
ENTRYPOINT ["./entrypoint.sh"]
