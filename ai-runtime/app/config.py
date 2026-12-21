from __future__ import annotations

import importlib
import importlib.metadata
import os
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

SERVICE_NAME = "self-ai-runtime"
ENGINE_NAME = "octop-harness"
ENGINE_DISTRIBUTION = "octop-harness"
MODEL_BASE_PATH = "/api/v1/ai/internal/runtime/model/v1"
MODEL_CHAT_PATH = MODEL_BASE_PATH + "/chat/completions"
MCP_PATH = "/api/v1/ai/internal/runtime/mcp"
DEFAULT_SELF_API_BASE = "http://backend:8000"
DEFAULT_WORKSPACE_ROOT = "/data/workspaces"


@dataclass(frozen=True, slots=True)
class Settings:
    """Process-wide configuration. Secrets are only read from environment."""

    service_token: str
    self_api_base: str
    workspace_root: Path

    @classmethod
    def from_env(cls) -> "Settings":
        service_token = os.environ.get("SC_AI_RUNTIME_TOKEN", "").strip()
        if not service_token:
            raise RuntimeError("SC_AI_RUNTIME_TOKEN is required")
        base = os.environ.get("SELF_API_BASE", DEFAULT_SELF_API_BASE).strip().rstrip("/")
        if not base:
            base = DEFAULT_SELF_API_BASE
        if not base.startswith(("http://", "https://")):
            raise RuntimeError("SELF_API_BASE must be an http(s) URL")
        root = os.environ.get("SC_AI_RUNTIME_WORKSPACE_ROOT") or DEFAULT_WORKSPACE_ROOT
        return cls(
            service_token=service_token,
            self_api_base=base,
            workspace_root=Path(root).expanduser().resolve(),
        )


@lru_cache(maxsize=1)
def get_engine_version() -> str:
    """Return the version of the octop-harness package actually importable here."""
    # Import (not merely metadata lookup) so a missing/broken runtime cannot report 'ok'.
    importlib.import_module("octop_harness")
    return importlib.metadata.version(ENGINE_DISTRIBUTION)
