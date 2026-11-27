from pydantic import BaseModel, ConfigDict


class StrictIn(BaseModel):
    """Base for request bodies: unknown fields are rejected (422), so a client cannot
    smuggle fields such as organization_id or user_id that the server derives itself."""

    model_config = ConfigDict(extra="forbid")
