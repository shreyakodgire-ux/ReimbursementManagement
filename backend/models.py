from sqlalchemy import Column, Integer, String, Float, ForeignKey, Boolean, Text, Date, DateTime
from sqlalchemy.orm import relationship
from datetime import datetime
from database import Base


class Company(Base):
    __tablename__ = "companies"

    id = Column(Integer, primary_key=True, index=True)
    name = Column(String, nullable=False)
    country = Column(String, nullable=False)
    currency = Column(String, nullable=False)

    users = relationship("User", back_populates="company")
    rules = relationship("ApprovalRule", back_populates="company", uselist=False)


class User(Base):
    __tablename__ = "users"

    id = Column(Integer, primary_key=True, index=True)
    name = Column(String, nullable=False)
    email = Column(String, unique=True, nullable=False)
    password = Column(String, nullable=False)
    role = Column(String, nullable=False)   # admin / manager / finance / director / employee
    company_id = Column(Integer, ForeignKey("companies.id"), nullable=False)
    manager_id = Column(Integer, ForeignKey("users.id"), nullable=True)

    company = relationship("Company", back_populates="users")
    manager = relationship("User", remote_side=[id])
    expenses = relationship("Expense", back_populates="employee")


class Expense(Base):
    __tablename__ = "expenses"

    id = Column(Integer, primary_key=True, index=True)
    employee_id = Column(Integer, ForeignKey("users.id"), nullable=False)
    amount = Column(Float, nullable=False)
    currency = Column(String, default="INR")
    converted_amount = Column(Float, nullable=True)
    category = Column(String, nullable=False)
    description = Column(Text, nullable=True)
    expense_date = Column(Date, nullable=False)
    receipt_path = Column(String, nullable=True)
    ocr_text = Column(Text, nullable=True)

    status = Column(String, default="pending")  
    # pending / approved / rejected

    current_step_order = Column(Integer, default=1)
    created_at = Column(DateTime, default=datetime.utcnow)

    employee = relationship("User", back_populates="expenses")
    approval_steps = relationship("ApprovalStep", back_populates="expense")


class ApprovalStep(Base):
    __tablename__ = "approval_steps"

    id = Column(Integer, primary_key=True, index=True)
    expense_id = Column(Integer, ForeignKey("expenses.id"), nullable=False)
    approver_id = Column(Integer, ForeignKey("users.id"), nullable=False)
    step_order = Column(Integer, nullable=False)
    step_name = Column(String, nullable=False)   # Manager / Finance / Director

    status = Column(String, default="waiting")
    # waiting / pending / approved / rejected

    comment = Column(Text, nullable=True)
    is_active = Column(Boolean, default=False)

    expense = relationship("Expense", back_populates="approval_steps")
    approver = relationship("User")


class ApprovalRule(Base):
    __tablename__ = "approval_rules"

    id = Column(Integer, primary_key=True, index=True)
    company_id = Column(Integer, ForeignKey("companies.id"), nullable=False, unique=True)

    is_manager_approver = Column(Boolean, default=True)
    finance_required = Column(Boolean, default=True)
    director_required = Column(Boolean, default=True)

    rule_type = Column(String, default="normal")  # normal, percentage, specific, hybrid
    percentage_value = Column(Float, nullable=True)
    specific_approver_role = Column(String, nullable=True)  # manager / finance / director

    company = relationship("Company", back_populates="rules")