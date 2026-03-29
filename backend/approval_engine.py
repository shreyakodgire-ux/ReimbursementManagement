from sqlalchemy.orm import Session
from models import ApprovalRule, ApprovalStep, Expense, User


def get_company_rule(db: Session, company_id: int):
    rule = db.query(ApprovalRule).filter(ApprovalRule.company_id == company_id).first()

    if not rule:
        rule = ApprovalRule(
            company_id=company_id,
            is_manager_approver=True,
            finance_required=True,
            director_required=True,
            rule_type="normal",
            percentage_value=60,
            specific_approver_role="director"
        )
        db.add(rule)
        db.commit()
        db.refresh(rule)

    return rule


def create_approval_steps(db: Session, expense_id: int, employee_id: int, company_id: int):
    employee = db.query(User).filter(User.id == employee_id).first()
    rule = get_company_rule(db, company_id)

    steps_to_create = []
    step_order = 1

    if rule.is_manager_approver and employee and employee.manager_id:
        steps_to_create.append({
            "approver_id": employee.manager_id,
            "step_order": step_order,
            "step_name": "Manager"
        })
        step_order += 1

    if rule.finance_required:
        finance_user = db.query(User).filter(
            User.company_id == company_id,
            User.role == "finance"
        ).first()
        if finance_user:
            steps_to_create.append({
                "approver_id": finance_user.id,
                "step_order": step_order,
                "step_name": "Finance"
            })
            step_order += 1

    if rule.director_required:
        director_user = db.query(User).filter(
            User.company_id == company_id,
            User.role == "director"
        ).first()
        if director_user:
            steps_to_create.append({
                "approver_id": director_user.id,
                "step_order": step_order,
                "step_name": "Director"
            })
            step_order += 1

    if not steps_to_create:
        expense = db.query(Expense).filter(Expense.id == expense_id).first()
        if expense:
            expense.status = "Approved"
            db.commit()
        return

    for index, step in enumerate(steps_to_create):
        approval_step = ApprovalStep(
            expense_id=expense_id,
            approver_id=step["approver_id"],
            step_order=step["step_order"],
            step_name=step["step_name"],
            status="Pending",
            is_active=(index == 0)
        )
        db.add(approval_step)

    db.commit()


def activate_next_step(db: Session, expense_id: int):
    current_active_pending = db.query(ApprovalStep).filter(
        ApprovalStep.expense_id == expense_id,
        ApprovalStep.status == "Pending",
        ApprovalStep.is_active == True
    ).first()

    if current_active_pending:
        return

    next_step = db.query(ApprovalStep).filter(
        ApprovalStep.expense_id == expense_id,
        ApprovalStep.status == "Pending"
    ).order_by(ApprovalStep.step_order.asc()).first()

    if next_step:
        next_step.is_active = True
        db.commit()


def process_approval(db: Session, expense_id: int, company_id: int):
    expense = db.query(Expense).filter(Expense.id == expense_id).first()
    steps = db.query(ApprovalStep).filter(
        ApprovalStep.expense_id == expense_id
    ).order_by(ApprovalStep.step_order.asc()).all()
    rule = get_company_rule(db, company_id)

    if not expense or not steps:
        return

    if any(step.status == "Rejected" for step in steps):
        expense.status = "Rejected"
        db.commit()
        return

    approved_steps = [step for step in steps if step.status == "Approved"]
    approved_count = len(approved_steps)
    total_steps = len(steps)
    percent_approved = (approved_count / total_steps) * 100 if total_steps else 0

    specific_approved = False
    if rule.specific_approver_role:
        for step in approved_steps:
            if step.step_name.lower() == rule.specific_approver_role.lower():
                specific_approved = True
                break

    if rule.rule_type == "normal":
        if approved_count == total_steps:
            expense.status = "Approved"
        else:
            activate_next_step(db, expense_id)
            expense.status = "Pending"

    elif rule.rule_type == "percentage":
        if rule.percentage_value and percent_approved >= rule.percentage_value:
            expense.status = "Approved"
        else:
            activate_next_step(db, expense_id)
            expense.status = "Pending"

    elif rule.rule_type == "specific":
        if specific_approved:
            expense.status = "Approved"
        else:
            activate_next_step(db, expense_id)
            expense.status = "Pending"

    elif rule.rule_type == "hybrid":
        percentage_ok = rule.percentage_value and percent_approved >= rule.percentage_value
        if percentage_ok or specific_approved:
            expense.status = "Approved"
        else:
            activate_next_step(db, expense_id)
            expense.status = "Pending"

    else:
        activate_next_step(db, expense_id)
        expense.status = "Pending"

    db.commit()
from models import Expense, ApprovalStep, User


def create_approval_steps(db, expense_id, employee):
    approval_chain = []

    # Step 1 -> Manager
    if employee.manager_id:
        approval_chain.append(employee.manager_id)

    # Step 2 -> Finance
    finance = db.query(User).filter(User.role == "finance").first()
    if finance:
        approval_chain.append(finance.id)

    # Step 3 -> Director
    director = db.query(User).filter(User.role == "director").first()
    if director:
        approval_chain.append(director.id)

    if not approval_chain:
        return []

    for index, approver_id in enumerate(approval_chain, start=1):
        step = ApprovalStep(
            expense_id=expense_id,
            approver_id=approver_id,
            step_order=index,
            status="pending" if index == 1 else "waiting"
        )
        db.add(step)

    db.commit()
    return approval_chain


def take_approval_action(db, expense_id, approver_id, action, comment=""):
    expense = db.query(Expense).filter(Expense.id == expense_id).first()
    if not expense:
        return {"error": "Expense not found"}

    if expense.status in ["approved", "rejected"]:
        return {"error": f"Expense already {expense.status}"}

    current_step = db.query(ApprovalStep).filter(
        ApprovalStep.expense_id == expense_id,
        ApprovalStep.status == "pending"
    ).first()

    if not current_step:
        return {"error": "No pending approval step found"}

    if current_step.approver_id != approver_id:
        return {"error": "You are not authorized for this step"}

    if action not in ["approve", "reject"]:
        return {"error": "Action must be approve or reject"}

    current_step.comment = comment

    if action == "reject":
        current_step.status = "rejected"
        expense.status = "rejected"
        db.commit()
        return {
            "message": "Expense rejected",
            "expense_id": expense.id,
            "status": expense.status
        }

    current_step.status = "approved"

    next_step = db.query(ApprovalStep).filter(
        ApprovalStep.expense_id == expense_id,
        ApprovalStep.step_order == current_step.step_order + 1
    ).first()

    if next_step:
        next_step.status = "pending"
        expense.current_step_order = next_step.step_order
        db.commit()
        return {
            "message": "Approved and moved to next approver",
            "expense_id": expense.id,
            "status": expense.status,
            "next_approver_id": next_step.approver_id
        }

    expense.status = "approved"
    db.commit()
    return {
        "message": "Expense fully approved",
        "expense_id": expense.id,
        "status": expense.status
    }