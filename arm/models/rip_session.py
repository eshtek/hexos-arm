"""Ripping sessions: named profiles a drive can be set to."""
import json

from arm.database import db


class RipSession(db.Model):
    """A named ripping profile.

    A drive set to a session rips every disc that fits the session's kind
    with the session's settings. A drive with no session rips as ARM always
    has: by what it detects on the disc and the global settings.
    """
    __tablename__ = "rip_session"

    id = db.Column(db.Integer, primary_key=True, autoincrement=True)
    name = db.Column(db.String(100), nullable=False, unique=True)
    description = db.Column(db.String(255), nullable=False, default="", server_default="")
    kind = db.Column(db.String(20), nullable=False)
    # JSON object of Config keys this session sets on each job it applies to.
    overrides = db.Column(db.Text, nullable=False, default="{}")

    def __init__(self, name, kind, description="", overrides=None):
        self.name = name
        self.kind = kind
        self.description = description or ""
        self.set_overrides(overrides or {})

    def get_overrides(self) -> dict:
        try:
            value = json.loads(self.overrides or "{}")
        except (TypeError, ValueError):
            return {}
        return value if isinstance(value, dict) else {}

    def set_overrides(self, value: dict) -> None:
        self.overrides = json.dumps(value or {}, sort_keys=True)

    def as_dict(self) -> dict:
        return {
            "id": self.id,
            "name": self.name,
            "description": self.description or "",
            "kind": self.kind,
            "overrides": self.get_overrides(),
        }

    def __repr__(self):
        return f"<RipSession {self.id} {self.name!r} kind={self.kind}>"
