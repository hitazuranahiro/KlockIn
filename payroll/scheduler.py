"""
scheduler.py

This module is used to register scheduled tasks
"""

import logging
from dataclasses import dataclass
from datetime import date, timedelta

from dateutil.relativedelta import relativedelta
from django.core.exceptions import ValidationError
from django.db import IntegrityError, transaction

from klockin.scheduling import register_job
from payroll.methods.methods import payslip_fields, save_payslip
from payroll.methods.payroll_run import payroll_calculation
from payroll.methods.tax_calc import TaxComputationError

from .methods.contract_periods import (
    PAYABLE_STATUSES,
    contracts_in_period,
    use_contract,
)
from .models.models import Contract, Payslip

logger = logging.getLogger(__name__)


def expire_contract():
    """
    Finds all active contracts whose end date is earlier than the current date
    and updates their status to "expired".
    """
    Contract.objects.filter(
        contract_status="active", contract_end_date__lt=date.today()
    ).update(contract_status="expired")
    return


def generate_payslip(date, companies, all):
    """Generate payslip for previous month"""

    from employee.models import Employee

    date = date
    employees = Employee.objects.none()
    # Get all employees with in the companies
    if all == True:
        employees = employees | Employee.objects.filter(
            employee_work_info__company_id__isnull=True
        )
    if companies:
        for company in companies:
            employees = employees | Employee.objects.filter(
                employee_work_info__company_id=company
            )

    period_start = date - relativedelta(months=1)
    period_end = date - timedelta(days=1)
    generate_payslips(employees, period_start, period_end)


@dataclass(frozen=True)
class PayslipGenerationResult:
    created: int
    blocked_employees: int


def generate_payslips(employees, period_start, period_end):
    """Generate missing draft payslips and return the number created."""
    return _generate_missing_payslips(employees, period_start, period_end).created


def _generate_missing_payslips(employees, period_start, period_end):
    """Create missing draft payslips and report employees blocked by tax errors."""
    created = 0
    blocked_employees = set()
    # Anyone with a contract that could have days in the period, ended ones included: an ended
    # contract still has its last days to be paid.
    candidates = employees.filter(
        contract_set__contract_status__in=PAYABLE_STATUSES,
        contract_set__contract_start_date__lte=period_end,
    ).distinct()
    for employee in candidates:
        # One payslip per contract in force, each for its own days. A contract that began or ended
        # mid-period shortens only its own slice.
        for contract, start_date, end_date in contracts_in_period(
            employee, period_start, period_end
        ):
            if Payslip.objects.filter(
                employee_id=employee, start_date__lte=end_date, end_date__gte=start_date
            ).exists():
                continue
            try:
                with use_contract(contract):
                    payslip_data = payroll_calculation(employee, start_date, end_date)
            except TaxComputationError as exc:
                blocked_employees.add(employee.pk)
                logger.error("Automatic payslip skipped: %s", exc)
                continue
            fields = payslip_fields(payslip_data, employee, status="draft")
            try:
                save_payslip(create_only=True, **fields)
            except (IntegrityError, ValidationError):
                # A concurrent manual or batch run can create this period after
                # the overlap check. It keeps its saved payslip and status.
                if not Payslip.objects.filter(
                    employee_id=employee,
                    start_date=fields["start_date"],
                    end_date=fields["end_date"],
                ).exists():
                    raise
                continue
            created += 1
    return PayslipGenerationResult(created, len(blocked_employees))


def is_last_day_of_month(date):
    next_day = date + timedelta(days=1)
    return next_day.month != date.month


def auto_payslip_generate():
    """
    Deprecated: replaced by ``generate_pay_period_payslips``. Kept as a no-op so old callers
    do not break.
    """


def employees_for(setting):
    """The employees a pay period setting covers: its company, or the companies with no row."""
    from employee.models import Employee

    from .models.models import PayPeriodSettings

    if setting.company_id_id:
        return Employee.objects.filter(
            employee_work_info__company_id=setting.company_id_id
        )
    own_companies = (
        PayPeriodSettings.objects.entire()
        .filter(company_id__isnull=False)
        .values_list("company_id", flat=True)
    )
    return Employee.objects.filter(
        employee_work_info__company_id__isnull=True
    ) | Employee.objects.exclude(employee_work_info__company_id__in=list(own_companies))


@transaction.atomic
def generate_for_setting(setting, today, force=False):
    """Run a pay period once it can be completed, or run it manually with force."""
    from .models.models import PayPeriodSettings

    current = (
        PayPeriodSettings.objects.entire()
        .select_for_update()
        .filter(pk=setting.pk)
        .first()
    )
    if current is None:
        return PayslipGenerationResult(0, 0)
    start, end = current.last_completed_period(today)
    already_generated = current.last_generated_end and current.last_generated_end >= end
    if not force and (
        not current.auto_generate
        or today != end + timedelta(days=1)
        or (already_generated and current.incomplete_period_end != end)
    ):
        return None

    result = _generate_missing_payslips(employees_for(current), start, end)
    if current.covers_generation_scope():
        updates = {}
        if result.blocked_employees:
            if current.incomplete_period_end is None or current.incomplete_period_end <= end:
                updates["incomplete_period_end"] = end
                updates["incomplete_blocked_employees"] = result.blocked_employees
        else:
            if not already_generated:
                updates["last_generated_end"] = end
            if current.incomplete_period_end == end:
                updates["incomplete_period_end"] = None
                updates["incomplete_blocked_employees"] = 0
        if updates:
            PayPeriodSettings.objects.entire().filter(pk=current.pk).update(**updates)
    return result


def generate_pay_period_payslips(today=None):
    """
    For each pay period setting with Generate Payslips Automatically on, create draft payslips
    on the day after its period ends. A setting for all companies covers the companies that
    have none of their own.
    """
    from .models.models import PayPeriodSettings

    today = today or date.today()
    for setting in PayPeriodSettings.objects.entire().filter(auto_generate=True):
        _start, end = setting.last_completed_period(today)
        if today != end + timedelta(days=1):
            continue
        try:
            result = generate_for_setting(setting, today)
            if result and result.blocked_employees:
                logger.warning(
                    "Scheduled payroll for %s through %s created %s payslips with %s employees blocked by tax configuration",
                    setting.get_company(),
                    end,
                    result.created,
                    result.blocked_employees,
                )
        except Exception:
            # Keep processing other companies. The next run on this day can
            # retry this period.
            logger.exception("Payslip generation failed for %s", setting.get_company())


register_job(expire_contract, "interval", hours=4)
register_job(generate_pay_period_payslips, "interval", hours=3)
