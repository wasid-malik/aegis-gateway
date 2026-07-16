import sys
from pathlib import Path

# Generated gRPC stubs (protoc output) live in generated/ and import each
# other as top-level modules (e.g. `from common import common_pb2`), so
# generated/ itself needs to be on sys.path — not the github_tool package
# root. This runs once, as soon as anything imports the github_tool package.
_GENERATED_DIR = Path(__file__).parent / "generated"
if str(_GENERATED_DIR) not in sys.path:
    sys.path.insert(0, str(_GENERATED_DIR))
