"""Shared pytest setup for offline AI agent backend tests."""

import os
import sys
import types
from pathlib import Path

BACKEND_DIR = Path(__file__).resolve().parents[1]
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

# Never allow these unit tests to connect to a real database or a staging .env.
os.environ["DATABASE_URL"] = "sqlite://"
# Existing API tests exercise the direct send path; the new preview gate has its own tests.
os.environ.setdefault("SC_AI_CHAT_CONFIRM_DEFAULT", "0")

try:
    import jose  # noqa: F401
except Exception:
    jose = types.ModuleType("jose")

    class JWTError(Exception):
        pass

    jose.JWTError = JWTError
    jose.jwt = types.SimpleNamespace(
        encode=lambda *a, **k: "",
        decode=lambda *a, **k: {},
    )
    sys.modules["jose"] = jose

try:
    import passlib.context  # noqa: F401
except Exception:
    passlib = types.ModuleType("passlib")
    passlib_context = types.ModuleType("passlib.context")

    class CryptContext:
        def __init__(self, *args, **kwargs):
            pass

        def hash(self, secret):
            return "stub$" + str(secret)

        def verify(self, secret, hashed):
            return False

    passlib_context.CryptContext = CryptContext
    passlib.context = passlib_context
    sys.modules["passlib"] = passlib
    sys.modules["passlib.context"] = passlib_context
