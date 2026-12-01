"""
clock_in_out.py

This module is used register endpoints to the check-in check-out functionalities
"""

import logging

from django.shortcuts import render

from klockin.http.response import HorillaRedirect

logger = logging.getLogger(__name__)
from datetime import date, datetime, timedelta

from django.contrib import messages
from django.db import transaction
from django.http import JsonResponse
from django.utils import timezone
from django.utils.translation import gettext_lazy as _

from attendance.methods.utils import (
    activity_datetime,
    employee_exists,
    format_time,
    overtime_calculation,
    shift_schedule_today,
    strtime_seconds,
)
from attendance.models import (
    Attendance,
    AttendanceActivity,
    AttendanceLateComeEarlyOut,
    GraceTime,
)
from attendance.views.views import attendance_validate
from base.context_processors import (
    enable_late_come_early_out_tracking,
)
from base.models import EmployeeShiftDay
from employee.models import Employee
from klockin.decorators import hx_request_required, login_required
from klockin.klockin_middlewares import _thread_locals


def late_come_create(attendance):
    """
    used to create late come report
    args:
        attendance : attendance object
    """

    if AttendanceLateComeEarlyOut.objects.filter(
        type="late_come", attendance_id=attendance
    ).exists():
        late_come_obj = AttendanceLateComeEarlyOut.objects.filter(
            type="late_come", attendance_id=attendance
        ).first()
    else:
        late_come_obj = AttendanceLateComeEarlyOut()

    late_come_obj.type = "late_come"
    late_come_obj.attendance_id = attendance
    late_come_obj.employee_id = attendance.employee_id
    late_come_obj.save()
    return late_come_obj


def late_come(attendance, start_time, end_time, shift):
    """
    this method is used to mark the late check-in  attendance after the shift starts
    args:
        attendance : attendance obj
        start_time : attendance day shift start time
        end_time : attendance day shift end time

    """
    if not shift:
        return
    if not enable_late_come_early_out_tracking(None).get("tracking"):
        return
    request = getattr(_thread_locals, "request", None)
    now_sec = strtime_seconds(attendance.attendance_clock_in.strftime("%H:%M"))
    mid_day_sec = strtime_seconds("12:00")

    # Checking gracetime allowance before creating late come
    if shift and shift.grace_time_id:
        # checking grace time in shift, it has the higher priority
        if (
            shift.grace_time_id.is_active == True
            and shift.grace_time_id.allowed_clock_in == True
        ):
            # Setting allowance for the check in time
            now_sec -= shift.grace_time_id.allowed_time_in_secs
    # checking default grace time
    elif GraceTime.objects.filter(is_default=True, is_active=True).exists():
        grace_time = GraceTime.objects.filter(
            is_default=True,
            is_active=True,
        ).first()
        # Setting allowance for the check in time if grace allocate for clock in event
        if grace_time.allowed_clock_in:
            now_sec -= grace_time.allowed_time_in_secs
    else:
        pass
    if start_time > end_time and start_time != end_time:
        # night shift
        if now_sec < mid_day_sec:
            # Here  attendance or attendance activity for new day night shift
            late_come_create(attendance)
        elif now_sec > start_time:
            # Here  attendance or attendance activity for previous day night shift
            late_come_create(attendance)
    elif start_time < now_sec:
        late_come_create(attendance)
    return True


def clock_in_attendance_and_activity(
    employee,
    date_today,
    attendance_date,
    day,
    now,
    shift,
    minimum_hour,
    start_time,
    end_time,
    in_datetime,
):
    """
    This method is used to create attendance activity or attendance when an employee clocks-in
    args:
        employee        : employee instance
        date_today      : date
        attendance_date : the date that attendance for
        day             : shift day
        now             : current time
        shift           : shift object
        minimum_hour    : minimum hour in shift schedule
        start_time      : start time in shift schedule
        end_time        : end time in shift schedule
    """

    # attendance activity create
    activity = AttendanceActivity.objects.filter(
        employee_id=employee,
        attendance_date=attendance_date,
        clock_in_date=date_today,
        shift_day=day,
        clock_out=None,
    ).first()

    if activity and not activity.clock_out:
        activity.clock_out = in_datetime
        activity.clock_out_date = date_today
        activity.save()

    new_activity = AttendanceActivity.objects.create(
        employee_id=employee,
        attendance_date=attendance_date,
        clock_in_date=date_today,
        shift_day=day,
        clock_in=in_datetime,
        in_datetime=in_datetime,
    )
    # create attendance if not exist
    attendance = Attendance.objects.filter(
        employee_id=employee, attendance_date=attendance_date
    )
    if not attendance.exists():
        attendance = Attendance()
        attendance.employee_id = employee
        attendance.shift_id = shift
        attendance.work_type_id = attendance.employee_id.employee_work_info.work_type_id
        attendance.attendance_date = attendance_date
        attendance.attendance_day = day
        attendance.attendance_clock_in = now
        attendance.attendance_clock_in_date = date_today
        attendance.minimum_hour = minimum_hour
        attendance.save()
        # check here late come or not

        attendance = Attendance.find(attendance.id)
        late_come(
            attendance=attendance, start_time=start_time, end_time=end_time, shift=shift
        )
    else:
        attendance = attendance[0]
        attendance.attendance_clock_out = None
        attendance.attendance_clock_out_date = None
        attendance.save()
        # delete if the attendance marked the early out
        early_out_instance = attendance.late_come_early_out.filter(type="early_out")
        if early_out_instance.exists():
            early_out_instance[0].delete()
    return attendance


@login_required
@hx_request_required
@transaction.atomic
def clock_in(request):
    """Record an internal biometric or imported check-in."""
    if not request.__dict__.get("datetime"):
        return JsonResponse({"detail": "Use the browser attendance preview to clock in."}, status=410)

    employee, work_info = employee_exists(request)
    datetime_now = timezone.localtime()
    if request.__dict__.get("datetime"):
        datetime_now = request.datetime
    if employee and work_info is not None:
        Employee._base_manager.select_for_update(of=("self",)).get(pk=employee.pk)
        shift = work_info.shift_id
        date_today = date.today()
        if request.__dict__.get("date"):
            date_today = request.date
        attendance_date = date_today
        day = date_today.strftime("%A").lower()
        day = EmployeeShiftDay.objects.get(day=day)
        now = datetime.now().strftime("%H:%M")
        if request.__dict__.get("time"):
            now = request.time.strftime("%H:%M")
        now_sec = strtime_seconds(now)
        mid_day_sec = strtime_seconds("12:00")
        minimum_hour, start_time_sec, end_time_sec = shift_schedule_today(
            day=day, shift=shift
        )
        if start_time_sec > end_time_sec:
            # night shift
            # ------------------
            # Night shift in Horilla consider a 24 hours from noon to next day noon,
            # the shift day taken today if the attendance clocked in after 12 O clock.

            if mid_day_sec > now_sec:
                # Here you need to create attendance for yesterday

                date_yesterday = date_today - timedelta(days=1)
                day_yesterday = date_yesterday.strftime("%A").lower()
                day_yesterday = EmployeeShiftDay.objects.get(day=day_yesterday)
                minimum_hour, start_time_sec, end_time_sec = shift_schedule_today(
                    day=day_yesterday, shift=shift
                )
                attendance_date = date_yesterday
                day = day_yesterday
        attendance = clock_in_attendance_and_activity(
            employee=employee,
            date_today=date_today,
            attendance_date=attendance_date,
            day=day,
            now=now,
            shift=shift,
            minimum_hour=minimum_hour,
            start_time=start_time_sec,
            end_time=end_time_sec,
            in_datetime=datetime_now,
        )
        # Refresh employee from DB so template re-evaluates is_clocked_in correctly
        employee.refresh_from_db()
        return render(
            request, "attendance/components/in_out_component.html", {"run": 1}
        )
    messages.error(
        request,
        _(
            "Check-In Unavailable: Your employee profile or work information is incomplete."
        ),
    )
    return HorillaRedirect(request)

def clock_out_attendance_and_activity(
    employee, date_today, now, out_datetime=None, *, attendance_date=None,
    attendance_activity=None,
):
    """
    Clock out the attendance and activity
    args:
        employee    : employee instance
        date_today  : today date
        now         : now
    """

    attendance_activities = AttendanceActivity.objects.filter(
        employee_id=employee,
    ).order_by("attendance_date", "id")
    if attendance_date is not None:
        attendance_activities = attendance_activities.filter(attendance_date=attendance_date)
    if attendance_activity is None:
        attendance_activity = attendance_activities.filter(clock_out__isnull=True).last()

    if attendance_activity is not None:
        attendance = Attendance.objects.filter(
            employee_id=employee, attendance_date=attendance_activity.attendance_date
        ).order_by("-id").first()
        if attendance is None:
            return None
        attendance_activity.clock_out = out_datetime
        attendance_activity.clock_out_date = date_today
        attendance_activity.out_datetime = out_datetime
        attendance_activity.save()

        attendance_activities = attendance_activities.filter(
            attendance_date=attendance_activity.attendance_date
        )
        # Here calculate the total durations between the attendance activities

        from klockin_attendance.breaks import close_attendance_break, tracked_break_ranges
        from klockin_attendance.policies import duration_totals

        if out_datetime is not None:
            close_attendance_break(attendance, out_datetime)
        tracked_breaks = tracked_break_ranges(attendance)
        zone = timezone.get_default_timezone()
        ranges = []
        for activity in attendance_activities:
            if activity.clock_out is None:
                continue
            started, ended = activity_datetime(activity)
            ranges.append((
                activity.in_datetime or timezone.make_aware(started, zone),
                activity.out_datetime or timezone.make_aware(ended, zone),
            ) if tracked_breaks else (
                timezone.make_aware(started, zone), timezone.make_aware(ended, zone),
            ))
        duration, _ = duration_totals(
            ranges, getattr(attendance, "mobile_policy", None), excluded_ranges=tracked_breaks
        )
        attendance.attendance_clock_out = now + ":00"
        attendance.attendance_clock_out_date = date_today
        attendance.attendance_worked_hour = format_time(duration)
        # Overtime calculation
        attendance.attendance_overtime = overtime_calculation(attendance)

        # Validate the attendance as per the condition
        attendance.attendance_validated = attendance_validate(attendance)
        attendance.save()

        return attendance

    logger.error("No attendance clock in activity found that needs clocking out.")
    return


@transaction.atomic
def scheduled_clock_out(candidate, checkout_at):
    """Close a due workday under the employee lock used by incoming punches."""
    from klockin_attendance.policies import AUTOMATIC_CHECKOUT_REASON

    employee = Employee._base_manager.select_for_update(of=("self",)).get(
        pk=candidate.employee_id_id
    )
    attendance = Attendance.objects.select_for_update(of=("self",)).filter(
        pk=candidate.pk,
        employee_id=employee,
        attendance_date=candidate.attendance_date,
        attendance_day_id=candidate.attendance_day_id,
        shift_id_id=candidate.shift_id_id,
        attendance_clock_out__isnull=True,
        attendance_clock_out_date__isnull=True,
    ).first()
    if attendance is None:
        return None

    activity = AttendanceActivity.objects.select_for_update(of=("self",)).filter(
        employee_id=employee,
        attendance_date=attendance.attendance_date,
        shift_day_id=attendance.attendance_day_id,
        clock_out__isnull=True,
        clock_out_date__isnull=True,
    ).order_by("-pk").first()
    if activity is None:
        return None

    clock_in = activity.in_datetime or timezone.make_aware(
        datetime.combine(activity.clock_in_date or attendance.attendance_date, activity.clock_in)
    )
    if clock_in >= checkout_at:
        return None

    activity._change_reason = AUTOMATIC_CHECKOUT_REASON
    return clock_out_attendance_and_activity(
        employee, checkout_at.date(), checkout_at.strftime("%H:%M"), checkout_at,
        attendance_date=attendance.attendance_date, attendance_activity=activity,
    )


def early_out_create(attendance):
    """
    Used to create early out report
    args:
        attendance : attendance obj
    """
    if AttendanceLateComeEarlyOut.objects.filter(
        type="early_out", attendance_id=attendance
    ).exists():
        late_come_obj = AttendanceLateComeEarlyOut.objects.filter(
            type="early_out", attendance_id=attendance
        ).first()
    else:
        late_come_obj = AttendanceLateComeEarlyOut()
    late_come_obj.type = "early_out"
    late_come_obj.attendance_id = attendance
    late_come_obj.employee_id = attendance.employee_id
    late_come_obj.save()
    return late_come_obj


def early_out(attendance, start_time, end_time, shift):
    """
    This method is used to mark the early check-out attendance before the shift ends
    args:
        attendance : attendance obj
        start_time : attendance day shift start time
        start_end : attendance day shift end time
    """
    if not shift:
        return
    if not enable_late_come_early_out_tracking(None).get("tracking"):
        return

    clock_out_time = attendance.attendance_clock_out
    if isinstance(clock_out_time, str):
        clock_out_time = datetime.strptime(clock_out_time, "%H:%M:%S")

    now_sec = strtime_seconds(clock_out_time.strftime("%H:%M"))
    mid_day_sec = strtime_seconds("12:00")
    # Checking gracetime allowance before creating early out
    if shift and shift.grace_time_id:
        if (
            shift.grace_time_id.is_active == True
            and shift.grace_time_id.allowed_clock_out == True
        ):
            now_sec += shift.grace_time_id.allowed_time_in_secs
    elif GraceTime.objects.filter(is_default=True, is_active=True).exists():
        grace_time = GraceTime.objects.filter(
            is_default=True,
            is_active=True,
        ).first()
        # Setting allowance for the check out time if grace allocate for clock out event
        if grace_time.allowed_clock_out:
            now_sec += grace_time.allowed_time_in_secs
    else:
        pass
    if start_time > end_time:
        # Early out condition for night shift
        if now_sec < mid_day_sec:
            if now_sec < end_time:
                # Early out condition for general shift
                early_out_create(attendance)
        else:
            early_out_create(attendance)
        return
    if end_time > now_sec:
        early_out_create(attendance)
    return


@login_required
@hx_request_required
@transaction.atomic
def clock_out(request):
    """Record an internal biometric or scheduled check-out."""
    if not request.__dict__.get("datetime"):
        return JsonResponse({"detail": "Use the browser attendance preview to clock out."}, status=410)

    datetime_now = timezone.localtime()
    if request.__dict__.get("datetime"):
        datetime_now = request.datetime
    employee, work_info = employee_exists(request)
    if employee is None or work_info is None:
        return JsonResponse({"detail": "An employee work profile is required."}, status=403)
    Employee._base_manager.select_for_update(of=("self",)).get(pk=employee.pk)
    shift = work_info.shift_id
    date_today = date.today()
    if request.__dict__.get("date"):
        date_today = request.date
    day = date_today.strftime("%A").lower()
    day = EmployeeShiftDay.objects.get(day=day)
    attendance = (
        Attendance.objects.filter(employee_id=employee)
        .order_by("id", "attendance_date")
        .last()
    )
    if attendance is not None:
        if not attendance.attendance_day:
            day_name = attendance.attendance_date.strftime("%A").lower()
            attendance.attendance_day = EmployeeShiftDay.objects.get(day=day_name)
            attendance.save(update_fields=["attendance_day"])
        day = attendance.attendance_day
    now = datetime.now().strftime("%H:%M")
    if request.__dict__.get("time"):
        now = request.time.strftime("%H:%M")
    minimum_hour, start_time_sec, end_time_sec = shift_schedule_today(
        day=day, shift=shift
    )
    attendance = clock_out_attendance_and_activity(
        employee=employee, date_today=date_today, now=now, out_datetime=datetime_now
    )
    if attendance:
        early_out_instance = attendance.late_come_early_out.filter(type="early_out")
        is_night_shift = attendance.is_night_shift()
        next_date = attendance.attendance_date + timedelta(days=1)
        if not early_out_instance.exists():
            if is_night_shift:
                now_sec = strtime_seconds(now)
                mid_sec = strtime_seconds("12:00")

                if (attendance.attendance_date == date_today) or (
                    # check is next day mid
                    mid_sec >= now_sec
                    and date_today == next_date
                ):
                    early_out(
                        attendance=attendance,
                        start_time=start_time_sec,
                        end_time=end_time_sec,
                        shift=shift,
                    )
            elif attendance.attendance_date == date_today:
                early_out(
                    attendance=attendance,
                    start_time=start_time_sec,
                    end_time=end_time_sec,
                    shift=shift,
                )

    # Refresh employee from DB so template re-evaluates is_clocked_in correctly
    employee.refresh_from_db()
    return render(
        request, "attendance/components/in_out_component.html", {"run": 1}
    )
