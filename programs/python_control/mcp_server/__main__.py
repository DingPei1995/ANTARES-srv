"""``python -m mcp_server``: the MCP server on stdin/stdout (as ``python -m arpes_viewer.agent``)."""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from mcp_server.server import main  # noqa: E402

sys.exit(main())
