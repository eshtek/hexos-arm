"""Ripping session shapes: the named profiles a drive can be set to."""

from __future__ import annotations

from typing import Any

from pydantic import BaseModel, ConfigDict


class SessionSchema(BaseModel):
    model_config = ConfigDict(extra="ignore")

    id: int
    name: str
    description: str = ""
    kind: str
    kind_label: str | None = None
    overrides: dict[str, Any] = {}
    drive_count: int = 0


class SessionCreateRequest(BaseModel):
    name: str
    kind: str
    description: str = ""
    overrides: dict[str, Any] = {}


class SessionUpdateRequest(BaseModel):
    name: str | None = None
    kind: str | None = None
    description: str | None = None
    overrides: dict[str, Any] | None = None


class SessionKind(BaseModel):
    model_config = ConfigDict(extra="ignore")

    kind: str
    label: str
    description: str = ""
    disc_types: list[str] = []


class SessionField(BaseModel):
    """One setting a session may change, with what the form needs to draw it."""
    model_config = ConfigDict(extra="ignore")

    key: str
    label: str
    type: str
    kinds: list[str]
    choices: list[str] | None = None
    min: int | None = None
    max: int | None = None


class SessionOptions(BaseModel):
    kinds: list[SessionKind]
    fields: list[SessionField]


class SessionDeleteResult(BaseModel):
    model_config = ConfigDict(extra="ignore")

    success: bool
    session_id: int | None = None
    drives_reset: int = 0
