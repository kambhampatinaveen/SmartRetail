from datetime import datetime

from pydantic import BaseModel


class HealthResponse(BaseModel):
    """Response payload for GET /api/health."""

    status: str
    app_name: str
    environment: str
    database: str
    timestamp: datetime
