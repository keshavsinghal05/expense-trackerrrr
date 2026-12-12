from datetime import date, datetime
from typing import Optional

from pydantic import BaseModel, ConfigDict, Field


class UserCreate(BaseModel):
    username: str
    email: str
    password: str


class UserLogin(BaseModel):
    username: str
    password: str


class Token(BaseModel):
    access_token: str
    refresh_token: str
    token_type: str = "bearer"


class ExpenseCreate(BaseModel):
    amount: float = Field(gt=0, le=10_000_000)
    category: str = Field(min_length=1, max_length=50)
    description: str = Field(max_length=255)
    expense_date: date


# Note: no response schema contains the password field, so hashes can never leak.
class UserResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    username: str
    email: str


class UserAdminResponse(UserResponse):
    role: str
    is_active: bool
    created_at: Optional[datetime] = None
    expense_count: int = 0
    total_spent: float = 0.0


class ExpenseResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    amount: float
    category: str
    description: str
    expense_date: date


class ExpenseAdminResponse(ExpenseResponse):
    owner_id: Optional[int] = None
    owner_username: Optional[str] = None


class AdminStats(BaseModel):
    total_users: int
    active_users: int
    disabled_users: int
    admin_users: int
    total_expenses: int
    total_spending: float
    this_month_spending: float
