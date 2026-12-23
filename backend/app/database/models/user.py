from datetime import datetime
from uuid import UUID

from sqlalchemy import DateTime, text
from sqlalchemy.orm import Mapped, mapped_column

from app.database.models.base import Base


class User(Base):
    """One signed-in user."""

    __tablename__ = "users"

    # Same ID as Supabase's auth.users row. The migration adds that foreign key by hand,
    # because auth.users belongs to Supabase and is not one of our models.
    id: Mapped[UUID] = mapped_column(primary_key=True)
    email: Mapped[str]
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=text("now()")
    )
