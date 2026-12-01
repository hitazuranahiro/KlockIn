"""The release boundary for employee access to payslips."""

from django.core.exceptions import PermissionDenied
from django.utils.translation import gettext_lazy as _


RELEASED_PAYSLIP_STATUSES = ("confirmed", "paid")


def payslip_is_released(payslip):
    return payslip.status in RELEASED_PAYSLIP_STATUSES


def visible_payslips(queryset, user):
    if user.has_perm("payroll.view_payslip"):
        return queryset
    return queryset.filter(
        employee_id__employee_user_id=user,
        status__in=RELEASED_PAYSLIP_STATUSES,
    )


def can_view_payslip(user, payslip):
    return user.has_perm("payroll.view_payslip") or (
        payslip_is_released(payslip)
        and payslip.employee_id.employee_user_id_id == user.pk
    )


def payslip_creation_status(user, requested_status):
    status = requested_status or "draft"
    if status in RELEASED_PAYSLIP_STATUSES and not user.has_perm("payroll.change_payslip"):
        raise PermissionDenied(_("You do not have permission to release a payslip."))
    return status
