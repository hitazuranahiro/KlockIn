"""
This page is handled the cbv of my leave request page
"""

import contextlib
from typing import Any

from django.contrib import messages
from django.db import transaction
from django.http import HttpResponse
from django.urls import reverse, reverse_lazy
from django.utils.decorators import method_decorator
from django.utils.translation import gettext_lazy as _
from django.utils.translation import gettext_noop

from klockin.http.response import HorillaRedirect
from klockin_views.cbv_methods import login_required
from klockin_views.generic.cbv.views import (
    HorillaDetailedView,
    HorillaFormView,
    HorillaListView,
    HorillaNavView,
    TemplateView,
)
from leave.filters import UserLeaveRequestFilter
from leave.forms import UserLeaveRequestCreationForm
from leave.models import AvailableLeave, LeaveRequest, LeaveType
from leave.threading import LeaveMailSendThread
from notifications.signals import notify


@method_decorator(login_required, name="dispatch")
class MyLeaveRequestView(TemplateView):
    """
    for my leave request page view
    """

    template_name = "cbv/my_leave_request/my_leave_request_home.html"

    def get_context_data(self, **kwargs: Any):
        """
        context data
        """
        context = super().get_context_data(**kwargs)
        user_leave = AvailableLeave.objects.filter(
            employee_id=self.request.user.employee_get
        )
        context["user_leaves"] = user_leave
        return context


@method_decorator(login_required, name="dispatch")
class MainParentListView(HorillaListView):
    """
    main parent class for list view
    """

    def __init__(self, **kwargs: Any) -> None:
        super().__init__(**kwargs)
        self.search_url = reverse("user-request-filter")

    filter_class = UserLeaveRequestFilter
    model = LeaveRequest
    view_id = "deleteleavedata"
    columns = [
        (_("Leave Type"), "leave_type_custom"),
        (_("Start Date"), "start_date"),
        (_("End Date"), "end_date"),
        (_("Requested Days"), "requested_days"),
        (_("Status"), "custom_status_col"),
        (_("Comment"), "comment_action"),
    ]

    default_columns = [
        (_("Leave Type"), "leave_type_custom"),
        (_("Start Date"), "start_date"),
        (_("End Date"), "end_date"),
        (_("Requested Days"), "requested_days"),
        (_("Status"), "custom_status_col"),
    ]

    option_method = None
    action_method = "leave_actions"
    sortby_mapping = [
        (_("Leave Type"), "leave_type_id__name", "leave_type_id__get_avatar"),
        (_("Start Date"), "start_date"),
        (_("End Date"), "end_date"),
        (_("Requested Days"), "requested_days"),
        (_("Status"), "status"),
    ]
    row_status_indications = [
        (
            "rejected--dot",
            _("Rejected"),
            """
            onclick="
            $('#applyFilter').closest('form').find('[name=status]').val('rejected');
            $('[name=canceled]').val('unknown').change();
            $('[name=approved]').val('unknown').change();
            $('[name=requested]').val('unknown').change();
            $('#applyFilter').click();
            "

            """,
        ),
        (
            "cancel_requested--dot",
            _("Cancel Requested"),
            """
            onclick="
            $('#applyFilter').closest('form').find('[name=status]').val('cancel_requested');
            $('[name=rejected]').val('unknown').change();
            $('[name=approved]').val('unknown').change();
            $('[name=requested]').val('unknown').change();
            $('#applyFilter').click();
            "

            """,
        ),
        (
            "cancelled--dot",
            _("Cancelled"),
            """
            onclick="
            $('#applyFilter').closest('form').find('[name=status]').val('cancelled');
            $('[name=rejected]').val('unknown').change();
            $('[name=approved]').val('unknown').change();
            $('[name=requested]').val('unknown').change();
            $('#applyFilter').click();
            "

            """,
        ),
        (
            "approved--dot",
            _("Approved"),
            """
            onclick="
            $('#applyFilter').closest('form').find('[name=status]').val('approved');
            $('[name=rejected]').val('unknown').change();
            $('[name=canceled]').val('unknown').change();
            $('[name=requested]').val('unknown').change();
            $('#applyFilter').click();
            "

            """,
        ),
        (
            "requested--dot",
            _("Requested"),
            """
            onclick="
            $('#applyFilter').closest('form').find('[name=status]').val('requested');
            $('[name=rejected]').val('unknown').change();
            $('[name=canceled]').val('unknown').change();
            $('[name=approved]').val('unknown').change();
            $('#applyFilter').click();
            "

            """,
        ),
    ]
    row_status_class = "status-{status}"
    row_attrs = """
                {is_rejected},
                hx-get='{my_leave_request_detail_view}?instance_ids={ordered_ids}'
                hx-target="#genericModalBody"
                data-target="#genericModal"
                data-toggle="oh-modal-toggle"
                """


@method_decorator(login_required, name="dispatch")
class MyLeaveRequestListView(MainParentListView):
    """
    List view of the page
    """

    # Mirrors MyLeaveRequestNavView.nested_group_by_fields below -- List
    # and Nav are separate classes/templates (see employee/cbv/employees.py's
    # EmployeesList/EmployeeNav for the same split), so the inline
    # "add/change field" dropdowns in the "Grouped by" breadcrumb
    # (nested_group_by_table.html, rendered by the List view) need this
    # here too. Same three fields as the existing group_by_fields --
    # self-scoped page, no employee/org-structure fields to add.
    nested_group_by_fields = [
        ("leave_type_id", _("Leave Type")),
        ("status", _("Status")),
        ("requested_days", _("Requested Days")),
    ]

    def get_queryset(self):
        """
        to filter data
        """
        queryset = super().get_queryset()
        employee = self.request.user.employee_get
        queryset = queryset.filter(employee_id=employee)
        return queryset


@method_decorator(login_required, name="dispatch")
class MyLeaveRequestNavView(HorillaNavView):
    """
    nav bar
    """

    def __init__(self, **kwargs: Any) -> None:
        super().__init__(**kwargs)
        self.search_url = reverse("user-request-filter")

        self.actions = [
            {
                "action": _("Delete"),
                "attrs": """
                    class="delete"
                    onclick="
                    myLeaveRequestBulkDelete();
                    "
                    data-action ="delete"
                    style="cursor: pointer; color:red !important"
                """,
            }
        ]

        self.create_attrs = f"""
            hx-get="{reverse_lazy("leave-request-create")}"
            hx-target="#genericModalBody"
            data-target="#genericModal"
            data-toggle="oh-modal-toggle"
        """

    nav_title = _("My Leave requests")
    filter_body_template = "cbv/my_leave_request/filter.html"

    filter_form_context_name = "form"
    search_swap_target = "#listContainer"
    # Modern slide-over filter panel (klockin_nav.html's .oh-filter-modern
    # styles) -- same treatment as Attendance/Late Arrival/Check-in Log/
    # Monthly Summary this session. Safe alongside UserLeaveRequestFilter
    # staying a plain FilterSet (not HorillaFilterSet): modern_filter only
    # toggles the panel's own markup/CSS, and every custom_filter_fields/
    # ajax_fields lookup elsewhere already defaults to [] / {} via getattr
    # for a FilterSet that doesn't declare them -- no AJAX combobox is
    # needed here anyway, every field's option list is already small
    # (Leave Type is scoped to leave types the current user has ever
    # requested).
    modern_filter = True

    group_by_fields = [
        ("leave_type_id", _("Leave Type")),
        ("status", _("Status")),
        ("requested_days", _("Requested Days")),
    ]
    # Takes precedence over group_by_fields above in the filter panel's own
    # "Group By" section (klockin_nav.html: `{% if nested_group_by_fields %}`
    # renders the new multi-level picker and suppresses the old single-select
    # one) -- group_by_fields is left in place regardless, same as every
    # other page in this session/codebase that has both.
    nested_group_by_fields = [
        ("leave_type_id", _("Leave Type")),
        ("status", _("Status")),
        ("requested_days", _("Requested Days")),
    ]

    def get_context_data(self, **kwargs):
        self.filter_instance = UserLeaveRequestFilter()
        context = super().get_context_data(**kwargs)

        return context


@method_decorator(login_required, name="dispatch")
class MyLeaveRequestDetailView(HorillaDetailedView):
    """
    detail view of page
    """

    model = LeaveRequest
    title = _("Details")
    header = {
        "title": "employee_id__get_full_name",
        "subtitle": "my_leave_request_detail_subtitle",
        "avatar": "employee_id__get_avatar",
    }
    cols = {"rejected_action": 12, "description": 12}
    body = [
        (_("Leave Type"), "leave_type_id"),
        (_("Days"), "requested_days"),
        (_("Start Date"), "start_date"),
        (_("End Date"), "end_date"),
        (_("Status"), "get_status_display"),
        (_("Description"), "description"),
        (_("Reason for Rejection"), "rejected_action", True),
        (_("View attachment"), "attachment_action", True),
    ]
    action_method = "detail_leave_actions"

    def get_queryset(self):
        return super().get_queryset().filter(employee_id=self.request.user.employee_get)

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        if not self.instance:
            return context
        body = list(self.body)
        if self.instance.multiple_approvals:
            insert_index = 6
            body.insert(
                insert_index,
                (_("Multiple Approvals"), "multiple_approval_action", True),
            )
            self.cols["multiple_approval_action"] = 12
        context["body"] = body
        return context


@method_decorator(login_required, name="dispatch")
class MyLeaveRequestForm(HorillaFormView):
    """Create or update this employee's own leave request."""

    form_class = UserLeaveRequestCreationForm
    model = LeaveRequest
    template_name = "cbv/my_leave_request/form/inherit.html"
    new_display_title = _("Create Request")
    view_id = "myleaverequest"

    def get_queryset(self):
        return LeaveRequest.objects.filter(
            pk=self.kwargs.get("pk"),
            employee_id=self.request.user.employee_get,
            status="requested",
        ).first()

    def init_form(self, *args, data=None, files=None, instance=None, **kwargs):
        employee = self.request.user.employee_get
        initial = self.get_initial()
        selected_leave = self.kwargs.get("leave")
        if selected_leave is not None:
            initial["leave_type_id"] = selected_leave
        if data is not None:
            data = data.copy()
            data["employee_id"] = employee.pk
            if selected_leave is not None:
                data["leave_type_id"] = selected_leave
        form = self.form_class(
            data, files, instance=instance, initial=initial, employee=employee
        )
        if selected_leave is not None:
            field = form.fields["leave_type_id"]
            field.queryset = field.queryset.filter(pk=selected_leave)
        if instance:
            form.verbose_name = _("Leave Request Update")
        return form

    def form_valid(self, form: UserLeaveRequestCreationForm) -> HttpResponse:
        leave_request = form.save(commit=False)
        created = leave_request.pk is None
        employee = self.request.user.employee_get
        with transaction.atomic():
            if created:
                leave_request.created_by = employee
                if leave_request.leave_type_id.require_approval == "no":
                    balances = AvailableLeave.objects.select_for_update(of=("self",))
                    balance = balances.get(
                        employee_id=employee,
                        leave_type_id=leave_request.leave_type_id,
                    )
                    leave_request.calculate_effective_days()
                    if leave_request.requested_days > balance.total_leave_days:
                        form.add_error(
                            None,
                            _("Does not have sufficient leave balance for the requested dates."),
                        )
                        return self.form_invalid(form)
                    leave_request.no_approval(balance)
            leave_request.save()

        if created:
            messages.success(self.request, _("Leave request created successfully"))
            manager = employee.employee_work_info.reporting_manager_id
            if manager and manager.employee_user_id:
                with contextlib.suppress(Exception):
                    notify.send(
                        employee,
                        recipient=manager.employee_user_id,
                        verb=gettext_noop(
                            "New leave request created for %(employee)s."
                        ),
                        verb_params={"employee": str(employee)},
                        icon="people-circle",
                        redirect=reverse("request-view") + f"?id={leave_request.pk}",
                    )
            if self.kwargs.get("leave") is None:
                LeaveMailSendThread(self.request, leave_request, type="request").start()
        else:
            messages.success(self.request, _("Leave request updated successfully"))

        if self.request.headers.get("HX-Request"):
            return self.HttpResponse(targets_to_reload=["#userRequestReload"])
        return HorillaRedirect(self.request)


class MyLeaveRequestSingleForm(MyLeaveRequestForm):
    """Start a request for the leave type selected from a balance card."""

    new_display_title = _("Leave Request")
