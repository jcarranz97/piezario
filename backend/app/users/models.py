"""Accounts. Created by an admin; there is no self-registration (FR-282)."""

import enum

from sqlalchemy import Enum, Index, String, func
from sqlalchemy.orm import Mapped, mapped_column

from app.models import BaseModel


class UserRole(enum.StrEnum):
    """Platform roles (FR-013). Neither grants access to a catalog's content."""

    USER = "user"
    ADMIN = "admin"


class User(BaseModel):
    """One person with a login."""

    __tablename__ = "users"
    __table_args__ = (
        Index("users_username_lower", func.lower("username"), unique=True),
        Index("users_email_lower", func.lower("email"), unique=True),
    )

    username: Mapped[str] = mapped_column(String(64), nullable=False)
    email: Mapped[str] = mapped_column(String(255), nullable=False)
    password_hash: Mapped[str] = mapped_column(String(255), nullable=False)
    display_name: Mapped[str | None] = mapped_column(String(120))
    role: Mapped[UserRole] = mapped_column(
        Enum(
            UserRole,
            name="user_role",
            values_callable=lambda e: [m.value for m in e],
        ),
        nullable=False,
        default=UserRole.USER,
    )
    preferred_locale: Mapped[str] = mapped_column(
        String(8), nullable=False, default="es"
    )
