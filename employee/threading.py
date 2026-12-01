"""Send employee invitations in the background and retain the delivery result."""

import logging
from contextvars import Context
from threading import Thread

from django.contrib.auth import get_user_model
from django.core.cache import cache
from django.db import close_old_connections
from django.http import HttpRequest

from klockin.klockin_middlewares import (
    _thread_locals,
    get_selected_company,
    set_selected_company,
)

logger = logging.getLogger(__name__)
INVITATION_RESULT_TIMEOUT = 3600


def invitation_result_key(user_id, batch_id):
    return f"employee-invitation:{user_id}:{batch_id}"


class InvitationMailSendThread(Thread):
    def __init__(self, request, employees, batch_id, unavailable):
        super().__init__()
        self.user_id = request.user.pk
        self.selected_company = get_selected_company()
        self.allowed_company_ids = getattr(request, "allowed_company_ids", None)
        self.all_my_company_ids = getattr(request, "all_my_company_ids", None)
        self.employees = [(employee.pk, employee.get_full_name()) for employee in employees]
        self.host = request.get_host()
        self.is_secure = request.is_secure()
        self.result_key = invitation_result_key(self.user_id, batch_id)
        self.unavailable = unavailable

    def run(self):
        # Preserve the initiating actor and company without sharing a mutable request.
        Context().run(self.send_invitations)

    def send_invitations(self):
        from employee.cbv.accessibility import can_manage_employee_login
        from employee.methods.methods import send_employee_invitation
        from employee.models import Employee

        set_selected_company(self.selected_company)
        actor = get_user_model().objects.filter(pk=self.user_id, is_active=True).first()
        request = HttpRequest()
        request.user = actor
        request.META["HTTP_HOST"] = self.host
        request.allowed_company_ids = self.allowed_company_ids
        request.all_my_company_ids = self.all_my_company_ids
        if actor:
            _thread_locals.request = request
        results = []
        try:
            for employee_id, name in self.employees:
                status = "skipped"
                try:
                    employee = Employee.objects.select_related(
                        "employee_user_id", "employee_work_info"
                    ).filter(pk=employee_id).first()
                    if actor and can_manage_employee_login(request, employee):
                        sent = send_employee_invitation(employee, self.host, self.is_secure)
                        status = "sent" if sent else "failed"
                except Exception:
                    logger.exception("Could not process employee invitation for %s", employee_id)
                    status = "failed"
                results.append({"name": name, "status": status})
            cache.set(
                self.result_key,
                {"complete": True, "results": results, "unavailable": self.unavailable},
                timeout=INVITATION_RESULT_TIMEOUT,
            )
        finally:
            close_old_connections()
