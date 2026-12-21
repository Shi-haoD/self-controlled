from __future__ import annotations

import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

# app.main creates a module-level ASGI app on import; tests pass explicit
# Settings to create_app() and never serve the module-level app.
os.environ.setdefault("SC_AI_RUNTIME_TOKEN", "test-import-only-service-token")
os.environ.setdefault("SELF_API_BASE", "http://127.0.0.1:9")
os.environ.setdefault("SC_AI_RUNTIME_WORKSPACE_ROOT", str(ROOT / ".pytest-workspaces"))
