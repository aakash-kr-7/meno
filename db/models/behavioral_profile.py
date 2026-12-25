# One row per user. context_size controls retrieval expansion depth.
"""
One row per user. context_size controls retrieval expansion depth.
"""

from sqlalchemy import Column, String, Integer, DateTime, text
from sqlalchemy.dialects.postgresql import JSONB

from db.base import Base


class BehavioralProfile(Base):
    __tablename__ = "behavioral_profiles"

    user_id = Column(String, primary_key=True)
    preferred_language = Column(String, nullable=True)
    tone = Column(String, nullable=True)
    context_size = Column(Integer, nullable=False, default=10, server_default=text("10"))
    extra = Column(JSONB, nullable=False, server_default=text("'{}'"))
    updated_at = Column(DateTime(timezone=True), nullable=False, server_default=text("now()"))
