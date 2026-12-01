"""Queue and deliver approved payslip PDFs."""

import logging
from collections import defaultdict
from threading import Thread

from django.core.mail import EmailMessage
from django.db import transaction
from django.template.loader import render_to_string

from base.backends import ConfiguredEmailBackend
from klockin.klockin_middlewares import get_selected_company, set_selected_company
from payroll.models.models import Payslip
from payroll.payslip_visibility import RELEASED_PAYSLIP_STATUSES
from payroll.views.views import payslip_attachment_pdf as payslip_pdf

logger = logging.getLogger(__name__)


def released_payslip_ids(ids):
    """Validate the entire selection before starting any employee delivery."""
    if not isinstance(ids, (list, tuple)) or not ids:
        return []
    try:
        if not all(str(value).isdecimal() for value in ids):
            return []
        requested = {int(value) for value in ids}
    except ValueError:
        return []
    released = set(
        Payslip.objects.filter(
            pk__in=requested, status__in=RELEASED_PAYSLIP_STATUSES
        ).values_list("pk", flat=True)
    )
    return sorted(released) if released == requested else []


class MailSendThread(Thread):
    def __init__(self, request, ids):
        super().__init__()
        self.ids = ids
        self.request = request
        self.host = request.get_host()
        self.protocol = "https" if request.is_secure() else "http"
        # The sending thread starts without the request's selected company.
        self.company_id = get_selected_company()

    def run(self) -> None:
        set_selected_company(self.company_id)
        recipients = defaultdict(list)
        rows = Payslip.objects.filter(
            id__in=self.ids, status__in=RELEASED_PAYSLIP_STATUSES
        ).values_list("employee_id_id", "id")
        for employee_id, payslip_id in rows:
            recipients[employee_id].append(payslip_id)

        for recipient_ids in recipients.values():
            delivered = []
            attachments = []
            # A draft reversion may happen while the worker waits. Lock the
            # eligible rows during rendering so each PDF is an approved snapshot.
            with transaction.atomic():
                payslips = (
                    Payslip.objects.filter(
                        id__in=recipient_ids, status__in=RELEASED_PAYSLIP_STATUSES
                    )
                    .select_related("employee_id")
                    .select_for_update(of=("self",))
                    .order_by("pk")
                )
                for instance in payslips:
                    response = payslip_pdf(self.request, instance.id)
                    if (
                        response.status_code != 200
                        or response.headers.get("Content-Type") != "application/pdf"
                    ):
                        logger.warning("Could not render released payslip %s", instance.id)
                        continue
                    delivered.append(instance)
                    attachments.append(
                        (f"{instance.get_payslip_title()}.pdf", response.content, "application/pdf")
                    )

            if not delivered:
                continue

            employee = delivered[0].employee_id
            display_name = ConfiguredEmailBackend().dynamic_from_email_with_display_name
            sender = getattr(self.request.user, "employee_get", None)
            if sender and sender.email:
                display_name = f"{sender.get_full_name()} <{sender.email}>"

            message = render_to_string(
                "payroll/mail_templates/default.html",
                {
                    "record": {"instances": delivered, "count": len(delivered)},
                    "host": self.host,
                    "protocol": self.protocol,
                },
                request=self.request,
            )
            email = EmailMessage(
                f"Hello, {delivered[0].get_name()} Your Payslips is Ready!",
                message,
                display_name,
                [employee.get_mail()],
                reply_to=[display_name],
                attachments=attachments,
            )
            email.content_subtype = "html"
            try:
                if email.send():
                    Payslip.objects.filter(
                        pk__in=[instance.pk for instance in delivered]
                    ).update(sent_to_employee=True)
            except Exception:
                logger.exception("Could not send payslips to employee %s", employee.pk)
