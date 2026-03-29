from fastapi import FastAPI, Depends, HTTPException, Request, Form, File, UploadFile
from fastapi.responses import HTMLResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from sqlalchemy.orm import Session
from sqlalchemy.exc import IntegrityError
from datetime import datetime

import os
import shutil

from database import Base, engine, get_db
from models import User, Expense, ApprovalStep, Company, ApprovalRule
from schemas import ExpenseCreate, ApprovalAction
from approval_engine import create_approval_steps, take_approval_action
from auth import hash_password, verify_password

app = FastAPI()

Base.metadata.create_all(bind=engine)

app.mount("/static", StaticFiles(directory="../frontend/static"), name="static")
templates = Jinja2Templates(directory="../frontend/templates")


# -----------------------------
# Helper functions
# -----------------------------
def get_company_rule(db: Session, company_id: int):
    rule = db.query(ApprovalRule).filter(ApprovalRule.company_id == company_id).first()
    return rule


def redirect_by_role(user: User):
   if user.role == "admin":
     return RedirectResponse(url=f"/admin/dashboard/{user.id}", status_code=303)
   elif user.role == "manager":
        return RedirectResponse(url=f"/manager/dashboard/{user.id}", status_code=303)
   elif user.role == "employee":
        return RedirectResponse(url=f"/employee/dashboard/{user.id}", status_code=303)
   elif user.role == "finance":
        return RedirectResponse(url=f"/finance/dashboard/{user.id}", status_code=303)
   elif user.role == "director":
        return RedirectResponse(url=f"/director/dashboard/{user.id}", status_code=303)

   return RedirectResponse(url="/login", status_code=303)


def convert_currency(from_currency: str, to_currency: str, amount: float) -> float:
    # temporary simple conversion
    # same currency -> same amount
    if from_currency == to_currency:
        return amount
    return amount


def extract_text_from_receipt(receipt_path: str) -> str:
    # temporary placeholder
    return ""


def process_approval(db: Session, expense_id: int, company_id: int):
    steps = db.query(ApprovalStep).filter(
        ApprovalStep.expense_id == expense_id
    ).order_by(ApprovalStep.step_order).all()

    expense = db.query(Expense).filter(Expense.id == expense_id).first()
    if not expense:
        return

    # if any rejected
    for step in steps:
        if step.status.lower() == "rejected":
            expense.status = "Rejected"
            db.commit()
            return

    # activate next waiting step
    for step in steps:
        if step.status.lower() in ["waiting", "pending"] and not step.is_active:
            step.is_active = True
            step.status = "Pending"
            expense.status = "Pending"
            db.commit()
            return

    # if all approved
    all_approved = all(step.status.lower() == "approved" for step in steps)
    if all_approved and steps:
        expense.status = "Approved"
        db.commit()


# -----------------------------
# Auth pages
# -----------------------------
@app.get("/", response_class=HTMLResponse)
def home(request: Request):
    return templates.TemplateResponse("login.html", {"request": request, "error": None})


@app.get("/signup", response_class=HTMLResponse)
def signup_page(request: Request):
    return templates.TemplateResponse("signup.html", {"request": request, "error": None})


@app.post("/signup")
def signup(
    request: Request,
    company_name: str = Form(...),
    country: str = Form(...),
    currency: str = Form(...),
    admin_name: str = Form(...),
    email: str = Form(...),
    password: str = Form(...),
    db: Session = Depends(get_db)
):
    existing_user = db.query(User).filter(User.email == email).first()
    if existing_user:
        return templates.TemplateResponse("signup.html", {
            "request": request,
            "error": "Email already exists. Please use another email."
        })

    try:
        company = Company(
            name=company_name,
            country=country,
            currency=currency.upper()
        )
        db.add(company)
        db.commit()
        db.refresh(company)

        admin = User(
            name=admin_name,
            email=email,
            password=hash_password(password),
            role="admin",
            company_id=company.id,
            manager_id=None
        )
        db.add(admin)
        db.commit()
        db.refresh(admin)

        default_rule = ApprovalRule(
            company_id=company.id,
            is_manager_approver=True,
            finance_required=True,
            director_required=True,
            rule_type="normal",
            percentage_value=60,
            specific_approver_role="director"
        )
        db.add(default_rule)
        db.commit()

        return RedirectResponse(url="/login", status_code=303)

    except IntegrityError:
        db.rollback()
        return templates.TemplateResponse("signup.html", {
            "request": request,
            "error": "Signup failed. Try another email."
        })


@app.get("/login", response_class=HTMLResponse)
def login_page(request: Request):
    return templates.TemplateResponse("login.html", {"request": request, "error": None})


@app.post("/login")
def login(
    request: Request,
    email: str = Form(...),
    password: str = Form(...),
    db: Session = Depends(get_db)
):
    user = db.query(User).filter(User.email == email).first()

    if not user or not verify_password(password, user.password):
        return templates.TemplateResponse(
            "login.html",
            {"request": request, "error": "Invalid email or password"}
        )

    return redirect_by_role(user)


# -----------------------------
# Static dashboard routes
# -----------------------------
@app.get("/admin/dashboard/{user_id}", response_class=HTMLResponse)
def admin_dashboard(user_id: int, request: Request, db: Session = Depends(get_db)):
    user = db.query(User).filter(User.id == user_id, User.role == "admin").first()
    if not user:
        return RedirectResponse(url="/login", status_code=303)

    users = db.query(User).filter(User.company_id == user.company_id).all()
    expenses = db.query(Expense).join(User, Expense.employee_id == User.id).filter(
        User.company_id == user.company_id
    ).all()

    rule = get_company_rule(db, user.company_id)
    employee_map = {u.id: u.name for u in users}

    return templates.TemplateResponse("dashboard_admin.html", {
        "request": request,
        "user": user,
        "users": users,
        "expenses": expenses,
        "employee_map": employee_map,
        "rule": rule
    })


@app.get("/manager/dashboard/{user_id}", response_class=HTMLResponse)
def manager_dashboard(user_id: int, request: Request, db: Session = Depends(get_db)):
    user = db.query(User).filter(User.id == user_id, User.role == "manager").first()
    if not user:
        return RedirectResponse(url="/login", status_code=303)

    steps = db.query(ApprovalStep).filter(
        ApprovalStep.approver_id == user_id,
        ApprovalStep.is_active == True,
        ApprovalStep.status == "Pending"
    ).all()

    approval_rows = []
    for step in steps:
        expense = db.query(Expense).filter(Expense.id == step.expense_id).first()
        employee = db.query(User).filter(User.id == expense.employee_id).first() if expense else None
        if expense and employee:
            approval_rows.append({
                "approval_id": step.id,
                "expense_id": expense.id,
                "employee_name": employee.name,
                "amount": expense.amount,
                "currency": expense.currency,
                "converted_amount": expense.converted_amount,
                "category": expense.category,
                "description": expense.description,
                "expense_date": expense.expense_date,
                "status": step.status,
                "step_name": step.step_name
            })

    return templates.TemplateResponse("dashboard_manager.html", {
        "request": request,
        "user": user,
        "approvals": approval_rows
    })


@app.get("/finance/dashboard/{user_id}", response_class=HTMLResponse)
def finance_dashboard(user_id: int, request: Request, db: Session = Depends(get_db)):
    user = db.query(User).filter(User.id == user_id, User.role == "finance").first()
    if not user:
        return RedirectResponse(url="/login", status_code=303)

    steps = db.query(ApprovalStep).filter(
        ApprovalStep.approver_id == user_id,
        ApprovalStep.is_active == True,
        ApprovalStep.status == "Pending"
    ).all()

    approval_rows = []
    for step in steps:
        expense = db.query(Expense).filter(Expense.id == step.expense_id).first()
        employee = db.query(User).filter(User.id == expense.employee_id).first() if expense else None
        if expense and employee:
            approval_rows.append({
                "approval_id": step.id,
                "expense_id": expense.id,
                "employee_name": employee.name,
                "amount": expense.amount,
                "currency": expense.currency,
                "converted_amount": expense.converted_amount,
                "category": expense.category,
                "description": expense.description,
                "expense_date": expense.expense_date,
                "status": step.status,
                "step_name": step.step_name
            })

    return templates.TemplateResponse("dashboard_manager.html", {
        "request": request,
        "user": user,
        "approvals": approval_rows
    })


@app.get("/director/dashboard/{user_id}", response_class=HTMLResponse)
def director_dashboard(user_id: int, request: Request, db: Session = Depends(get_db)):
    user = db.query(User).filter(User.id == user_id, User.role == "director").first()
    if not user:
        return RedirectResponse(url="/login", status_code=303)

    steps = db.query(ApprovalStep).filter(
        ApprovalStep.approver_id == user_id,
        ApprovalStep.is_active == True,
        ApprovalStep.status == "Pending"
    ).all()

    approval_rows = []
    for step in steps:
        expense = db.query(Expense).filter(Expense.id == step.expense_id).first()
        employee = db.query(User).filter(User.id == expense.employee_id).first() if expense else None
        if expense and employee:
            approval_rows.append({
                "approval_id": step.id,
                "expense_id": expense.id,
                "employee_name": employee.name,
                "amount": expense.amount,
                "currency": expense.currency,
                "converted_amount": expense.converted_amount,
                "category": expense.category,
                "description": expense.description,
                "expense_date": expense.expense_date,
                "status": step.status,
                "step_name": step.step_name
            })

    return templates.TemplateResponse("dashboard_manager.html", {
        "request": request,
        "user": user,
        "approvals": approval_rows
    })


@app.get("/employee/dashboard/{user_id}", response_class=HTMLResponse)
def employee_dashboard(user_id: int, request: Request, db: Session = Depends(get_db)):
    user = db.query(User).filter(User.id == user_id, User.role == "employee").first()
    if not user:
        return RedirectResponse(url="/login", status_code=303)

    expenses = db.query(Expense).filter(Expense.employee_id == user_id).all()
    return templates.TemplateResponse("dashboard_employee.html", {
        "request": request,
        "user": user,
        "expenses": expenses
    })


# -----------------------------
# Admin features
# -----------------------------
@app.get("/approval-rules/{admin_id}", response_class=HTMLResponse)
def approval_rules_page(admin_id: int, request: Request, db: Session = Depends(get_db)):
    admin = db.query(User).filter(User.id == admin_id, User.role == "admin").first()
    if not admin:
        return RedirectResponse(url="/login", status_code=303)

    rule = get_company_rule(db, admin.company_id)

    return templates.TemplateResponse("approval_rules.html", {
        "request": request,
        "admin": admin,
        "rule": rule
    })


@app.post("/approval-rules/{admin_id}")
def save_approval_rules(
    admin_id: int,
    is_manager_approver: str = Form(None),
    finance_required: str = Form(None),
    director_required: str = Form(None),
    rule_type: str = Form(...),
    percentage_value: float = Form(60),
    specific_approver_role: str = Form("director"),
    db: Session = Depends(get_db)
):
    admin = db.query(User).filter(User.id == admin_id, User.role == "admin").first()
    if not admin:
        return RedirectResponse(url="/login", status_code=303)

    rule = get_company_rule(db, admin.company_id)
    if not rule:
        return RedirectResponse(url=f"/admin/dashboard/{admin_id}", status_code=303)

    rule.is_manager_approver = bool(is_manager_approver)
    rule.finance_required = bool(finance_required)
    rule.director_required = bool(director_required)
    rule.rule_type = rule_type
    rule.percentage_value = percentage_value
    rule.specific_approver_role = specific_approver_role

    db.commit()

    return RedirectResponse(url=f"/admin/dashboard/{admin_id}", status_code=303)


@app.get("/create-user/{admin_id}", response_class=HTMLResponse)
def create_user_page(admin_id: int, request: Request, db: Session = Depends(get_db)):
    admin = db.query(User).filter(User.id == admin_id, User.role == "admin").first()
    if not admin:
        return RedirectResponse(url="/login", status_code=303)

    managers = db.query(User).filter(
        User.company_id == admin.company_id,
        User.role == "manager"
    ).all()

    return templates.TemplateResponse("create_user.html", {
        "request": request,
        "admin": admin,
        "managers": managers,
        "error": None
    })


@app.post("/create-user/{admin_id}")
def create_user(
    admin_id: int,
    request: Request,
    name: str = Form(...),
    email: str = Form(...),
    password: str = Form(...),
    role: str = Form(...),
    manager_id: str = Form(""),
    db: Session = Depends(get_db)
):
    admin = db.query(User).filter(User.id == admin_id, User.role == "admin").first()
    if not admin:
        return RedirectResponse(url="/login", status_code=303)

    existing_user = db.query(User).filter(User.email == email).first()
    if existing_user:
        managers = db.query(User).filter(
            User.company_id == admin.company_id,
            User.role == "manager"
        ).all()
        return templates.TemplateResponse("create_user.html", {
            "request": request,
            "admin": admin,
            "managers": managers,
            "error": "Email already exists"
        })

    new_user = User(
        name=name,
        email=email,
        password=hash_password(password),
        role=role,
        company_id=admin.company_id,
        manager_id=int(manager_id) if manager_id else None
    )
    db.add(new_user)
    db.commit()

    return RedirectResponse(url=f"/admin/dashboard/{admin_id}", status_code=303)


# -----------------------------
# Employee expense routes
# -----------------------------
@app.get("/submit-expense/{user_id}", response_class=HTMLResponse)
def submit_expense_page(user_id: int, request: Request, db: Session = Depends(get_db)):
    user = db.query(User).filter(User.id == user_id, User.role == "employee").first()
    if not user:
        return RedirectResponse(url="/login", status_code=303)

    company = db.query(Company).filter(Company.id == user.company_id).first()

    return templates.TemplateResponse("submit_expense.html", {
        "request": request,
        "user": user,
        "company": company
    })


@app.post("/submit-expense/{user_id}")
def submit_expense_form(
    user_id: int,
    amount: float = Form(...),
    currency: str = Form(...),
    category: str = Form(...),
    description: str = Form(""),
    expense_date: str = Form(...),
    receipt: UploadFile = File(None),
    db: Session = Depends(get_db)
):
    user = db.query(User).filter(User.id == user_id, User.role == "employee").first()
    if not user:
        return RedirectResponse(url="/login", status_code=303)

    company = db.query(Company).filter(Company.id == user.company_id).first()
    if not company:
        return RedirectResponse(url=f"/employee/dashboard/{user_id}", status_code=303)

    receipt_path = None
    ocr_text = ""

    if receipt and receipt.filename:
        upload_dir = "../frontend/static/uploads"
        os.makedirs(upload_dir, exist_ok=True)
        filename = receipt.filename.replace(" ", "_")
        receipt_path = f"{upload_dir}/{filename}"

        with open(receipt_path, "wb") as buffer:
            shutil.copyfileobj(receipt.file, buffer)

        ocr_text = extract_text_from_receipt(receipt_path)

    converted_amount = convert_currency(currency.upper(), company.currency.upper(), amount)

    parsed_date = datetime.strptime(expense_date, "%Y-%m-%d").date()

    expense = Expense(
        employee_id=user_id,
        amount=amount,
        currency=currency.upper(),
        converted_amount=converted_amount,
        category=category,
        description=description,
        expense_date=parsed_date,
        receipt_path=receipt_path,
        ocr_text=ocr_text,
        status="Pending"
    )
    db.add(expense)
    db.commit()
    db.refresh(expense)

    create_approval_steps(db, expense.id, user.id, user.company_id)

    return RedirectResponse(url=f"/employee/dashboard/{user_id}", status_code=303)


# -----------------------------
# Approval action via HTML form
# -----------------------------
@app.post("/approval-action/{approval_id}")
def approval_action_form(
    approval_id: int,
    action: str = Form(...),
    comment: str = Form(""),
    db: Session = Depends(get_db)
):
    step = db.query(ApprovalStep).filter(ApprovalStep.id == approval_id).first()
    if not step:
        return RedirectResponse(url="/login", status_code=303)

    expense = db.query(Expense).filter(Expense.id == step.expense_id).first()
    employee = db.query(User).filter(User.id == expense.employee_id).first() if expense else None

    if not expense or not employee:
        return RedirectResponse(url="/login", status_code=303)

    if action.lower() == "approve":
        step.status = "Approved"
    else:
        step.status = "Rejected"

    step.comment = comment
    step.is_active = False
    db.commit()

    process_approval(db, step.expense_id, employee.company_id)

    return RedirectResponse(url=redirect_by_role(step.approver).headers["location"], status_code=303)


# -----------------------------
# API routes
# -----------------------------
@app.post("/expenses/submit")
def submit_expense_api(payload: ExpenseCreate, db: Session = Depends(get_db)):
    employee = db.query(User).filter(User.id == payload.employee_id).first()
    if not employee:
        raise HTTPException(status_code=404, detail="Employee not found")

    if employee.role != "employee":
        raise HTTPException(status_code=400, detail="Only employee can submit expense")

    expense = Expense(
        employee_id=payload.employee_id,
        amount=payload.amount,
        currency=payload.currency,
        category=payload.category,
        description=payload.description,
        expense_date=payload.expense_date,
        status="pending",
        current_step_order=1
    )

    db.add(expense)
    db.commit()
    db.refresh(expense)

    chain = create_approval_steps(db, expense.id, employee)

    if not chain:
        expense.status = "approved"
        db.commit()
        return {
            "message": "Expense submitted and auto-approved",
            "expense_id": expense.id,
            "status": expense.status
        }

    return {
        "message": "Expense submitted successfully",
        "expense_id": expense.id,
        "status": expense.status,
        "first_approver_id": chain[0]
    }


@app.post("/approvals/{expense_id}/action")
def approval_action_api(expense_id: int, payload: ApprovalAction, db: Session = Depends(get_db)):
    result = take_approval_action(
        db=db,
        expense_id=expense_id,
        approver_id=payload.approver_id,
        action=payload.action,
        comment=payload.comment or ""
    )

    if "error" in result:
        raise HTTPException(status_code=400, detail=result["error"])

    return result


@app.get("/approvals/pending/{approver_id}")
def pending_approvals(approver_id: int, db: Session = Depends(get_db)):
    steps = db.query(ApprovalStep).filter(
        ApprovalStep.approver_id == approver_id,
        ApprovalStep.status == "pending"
    ).all()

    data = []
    for step in steps:
        expense = db.query(Expense).filter(Expense.id == step.expense_id).first()
        employee = db.query(User).filter(User.id == expense.employee_id).first() if expense else None

        data.append({
            "expense_id": expense.id,
            "employee_name": employee.name if employee else "Unknown",
            "amount": expense.amount,
            "currency": expense.currency,
            "category": expense.category,
            "description": expense.description,
            "expense_date": str(expense.expense_date),
            "step_order": step.step_order
        })

    return {"pending_expenses": data}


@app.get("/expenses/history/{employee_id}")
def expense_history(employee_id: int, db: Session = Depends(get_db)):
    expenses = db.query(Expense).filter(Expense.employee_id == employee_id).all()

    result = []
    for exp in expenses:
        result.append({
            "expense_id": exp.id,
            "amount": exp.amount,
            "currency": exp.currency,
            "category": exp.category,
            "description": exp.description,
            "expense_date": str(exp.expense_date),
            "status": exp.status
        })

    return {"expenses": result}