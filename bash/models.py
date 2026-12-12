from datetime import datetime, timezone

from sqlalchemy import Column
from sqlalchemy import Integer
from sqlalchemy import String
from sqlalchemy import Float
from sqlalchemy import Date
from sqlalchemy import DateTime
from sqlalchemy import Boolean
from sqlalchemy import ForeignKey
from sqlalchemy import true

from sqlalchemy.orm import relationship

from .database import Base


# Allowed values for User.role. Public registration ALWAYS creates ROLE_USER;
# the only way to get ROLE_ADMIN is the command-line tool bash/create_admin.py.
ROLE_USER = "user"
ROLE_ADMIN = "admin"


def utcnow():
    return datetime.now(timezone.utc).replace(tzinfo=None)


class User(Base):
    __tablename__ = "users"

    id = Column(Integer, primary_key=True, index=True)

    username = Column(
        String,
        unique=True,
        nullable=False
    )

    email = Column(
        String,
        unique=True,
        nullable=False
    )

    # bcrypt hash, never the real password. Never return this field from an API.
    password = Column(
        String,
        nullable=False
    )

    role = Column(
        String(20),
        nullable=False,
        default=ROLE_USER,
        server_default=ROLE_USER
    )

    # False = account disabled by an admin: cannot log in, existing sessions stop working.
    is_active = Column(
        Boolean,
        nullable=False,
        default=True,
        server_default=true()
    )

    created_at = Column(
        DateTime,
        nullable=True,
        default=utcnow
    )

    expenses = relationship(
        "Expense",
        back_populates="owner"
    )

    @property
    def is_admin(self) -> bool:
        return self.role == ROLE_ADMIN


class Expense(Base):
    __tablename__ = "expenses"

    id = Column(Integer, primary_key=True, index=True)

    amount = Column(Float)

    category = Column(String)

    description = Column(String)

    expense_date = Column(Date)

    owner_id = Column(
        Integer,
        ForeignKey("users.id")
    )

    owner = relationship(
        "User",
        back_populates="expenses"
    )
