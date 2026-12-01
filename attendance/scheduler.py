import datetime
from datetime import timedelta

from django.db.models import Exists, OuterRef
from django.utils import timezone

from base.backends import logger
from klockin.scheduling import register_job


def auto_punch_out():
    from attendance.models import Attendance, AttendanceActivity
    from attendance.views.clock_in_out import scheduled_clock_out
    from base.models import EmployeeShiftSchedule

    automatic_check_out_shifts = EmployeeShiftSchedule.objects.filter(
        is_auto_punch_out_enabled=True, auto_punch_out_time__isnull=False
    )
    now = timezone.now()
    today = timezone.localdate(now)

    for shift_schedule in automatic_check_out_shifts:
        open_activities = AttendanceActivity.objects.filter(
            employee_id=OuterRef("employee_id"),
            attendance_date=OuterRef("attendance_date"),
            shift_day=shift_schedule.day,
            clock_out_date__isnull=True,
            clock_out__isnull=True,
        )
        candidates = Attendance.objects.filter(
            Exists(open_activities),
            employee_id__isnull=False,
            attendance_clock_out__isnull=True,
            attendance_clock_out_date__isnull=True,
            shift_id=shift_schedule.shift_id_id,
            attendance_day=shift_schedule.day_id,
            attendance_date__lte=today,
        )
        overnight = (
            shift_schedule.start_time is not None
            and shift_schedule.end_time is not None
            and shift_schedule.start_time > shift_schedule.end_time
        )
        for attendance in candidates.iterator():
            checkout_date = attendance.attendance_date
            if overnight:
                checkout_date += timedelta(days=1)
            checkout_at = timezone.make_aware(
                datetime.datetime.combine(checkout_date, shift_schedule.auto_punch_out_time)
            )
            if checkout_at <= now:
                try:
                    scheduled_clock_out(attendance, checkout_at)
                except Exception:
                    logger.exception("Automatic checkout failed for attendance_id=%s", attendance.pk)


def create_work_record():
    from attendance.models import WorkRecords
    from employee.models import Employee

    date = datetime.date.today()
    work_records = WorkRecords.objects.filter(date=date).values_list(
        "employee_id", flat=True
    )
    employees = Employee.objects.exclude(id__in=work_records)
    records_to_create = []

    for employee in employees:
        try:
            shift_schedule = employee.get_shift_schedule()
            if shift_schedule is None:
                continue

            shift = employee.get_shift()
            record = WorkRecords(
                employee_id=employee,
                date=date,
                work_record_type="DFT",
                shift_id=shift,
                message="",
            )
            records_to_create.append(record)
        except Exception as e:
            # Employee.__str__ is "Name (BADGE)", so interpolating the
            # object writes a real name into the log. The id is enough to
            # find the row, and logger.exception keeps the traceback.
            logger.exception(
                "Error preparing work record for employee_id=%s",
                getattr(employee, "pk", employee),
            )

    if records_to_create:
        try:
            WorkRecords.objects.bulk_create(records_to_create, ignore_conflicts=True)
        except Exception as e:
            logger.error(f"Failed to bulk create work records: {e}")


register_job(create_work_record, "interval", minutes=30, misfire_grace_time=3600 * 3)
register_job(
    create_work_record,
    "cron",
    job_id="create_daily_work_record",
    hour=0,
    minute=30,
    misfire_grace_time=3600 * 9,
)
register_job(
    auto_punch_out,
    "interval",
    job_id="auto_punch_out",
    minutes=5,
    misfire_grace_time=600,
)
