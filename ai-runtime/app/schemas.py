from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator


def _check_visible(value: str, *, field: str) -> str:
    if not value or value != value.strip() or any(ord(ch) < 33 or ord(ch) > 126 for ch in value):
        raise ValueError(f"{field} must be non-empty printable ASCII without whitespace")
    return value


class ChatMessage(BaseModel):
    """One history message. Instructions belong in systemPrompt, not here."""

    model_config = ConfigDict(extra="forbid")

    role: Literal["user", "assistant"]
    content: str


class RunRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    runToken: str = Field(min_length=1, max_length=4096)
    runId: int = Field(gt=0)
    userId: int = Field(gt=0)
    traceId: str = Field(min_length=1, max_length=256)
    modelAlias: str = Field(default="self-runtime", min_length=1, max_length=256)
    systemPrompt: str | None = Field(default="", max_length=200_000)
    messages: list[ChatMessage] = Field(default_factory=list, max_length=1000)
    allowedTools: list[str] = Field(default_factory=list)
    maxModelRounds: int = Field(default=4, ge=1)
    maxToolCalls: int = Field(default=8, ge=0)
    timeoutSeconds: int = Field(default=300, ge=1)

    @field_validator("runToken")
    @classmethod
    def _run_token(cls, value: str) -> str:
        return _check_visible(value, field="runToken")

    @field_validator("traceId")
    @classmethod
    def _trace_id(cls, value: str) -> str:
        value = value.strip()
        if not value or len(value) > 256 or any(ord(ch) < 32 or ord(ch) == 127 for ch in value):
            raise ValueError("traceId must be non-empty without control characters")
        return value

    @field_validator("modelAlias")
    @classmethod
    def _model_alias(cls, value: str) -> str:
        return _check_visible(value, field="modelAlias")

    @field_validator("allowedTools")
    @classmethod
    def _allowed_tools(cls, value: list[str]) -> list[str]:
        result: list[str] = []
        for raw in value:
            name = _check_visible(raw, field="allowedTools")
            if len(name) > 128:
                raise ValueError("allowedTools entries must be at most 128 characters")
            if name.startswith("self_"):
                raise ValueError("allowedTools entries are unprefixed (omit the self_ MCP server prefix)")
            if name not in result:
                result.append(name)
        return result
