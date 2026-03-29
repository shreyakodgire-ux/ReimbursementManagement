from pydantic import BaseModel, EmailStr
from typing import Optional
from typing import Optional
from datetime import date
class SignupSchema(BaseModel):
    company_name: str
    country: str
    admin_name: str
    email: EmailStr
    password: str

class LoginSchema(BaseModel):
    email: EmailStr
    password: str

class UserCreateSchema(BaseModel):
    name: str
    email: EmailStr
    password: str
    role: str
    manager_id: Optional[int] = None

class ExpenseCreateSchema(BaseModel):
    amount: float
    currency: str
    category: str
    description: Optional[str] = None
    expense_date: str

class ExpenseCreate(BaseModel):
    employee_id: int
    amount: float
    currency: str
    category: str
    description: Optional[str] = None
    expense_date: date


class ApprovalAction(BaseModel):
    approver_id: int
    action: str   # approve / reject
    comment: Optional[str] = None