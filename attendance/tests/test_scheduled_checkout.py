from datetime import date, datetime, time, timedelta
from unittest.mock import patch
from uuid import uuid4
from zoneinfo import ZoneInfo

from django.test import TestCase, override_settings

from attendance.models import Attendance, AttendanceActivity
from attendance.scheduler import auto_punch_out
from base.models import EmployeeShift, EmployeeShiftDay, EmployeeShiftSchedule
from klockin.testkit import make_company, make_employee
from klockin_attendance.models import AttendanceBreak, AttendancePunch
from klockin_attendance.projection import project_punch
from klockin_attendance.workday import WEEKDAYS


@override_settings(TIME_ZONE="Asia/Manila")
class ScheduledCheckoutTests(TestCase):
    zone = ZoneInfo("Asia/Manila")
    workday = date(2026, 11, 24)

    @classmethod
    def setUpTestData(cls):
        for weekday in WEEKDAYS:
            EmployeeShiftDay.objects.get_or_create(day=weekday)
        cls.day, _ = EmployeeShiftDay.objects.get_or_create(day="tuesday")
        cls.shift = EmployeeShift.objects.create(employee_shift="Scheduled checkout test")
        cls.schedule = EmployeeShiftSchedule.objects.create(
            shift_id=cls.shift,
            day=cls.day,
            start_time=time(9),
            end_time=time(17),
            minimum_working_hour="08:00",
            is_auto_punch_out_enabled=True,
            auto_punch_out_time=time(18),
        )
        cls.employee = make_employee(
            company=make_company("Scheduled checkout QA"),
            email="checkout-test@example.test",
            shift=cls.shift,
        )

    def add_open_day(self, workday, clock_in=time(9)):
        attendance = Attendance.objects.create(
            employee_id=self.employee,
            attendance_date=workday,
            attendance_day=self.day,
            attendance_clock_in_date=workday,
            attendance_clock_in=clock_in,
            shift_id=self.shift,
            minimum_hour="08:00",
        )
        activity = AttendanceActivity.objects.create(
            employee_id=self.employee,
            attendance_date=workday,
            shift_day=self.day,
            clock_in_date=workday,
            clock_in=clock_in,
            in_datetime=datetime.combine(workday, clock_in, self.zone),
        )
        return attendance, activity

    def tick(self, day, clock_time):
        with patch("attendance.scheduler.timezone.now", return_value=datetime.combine(day, clock_time, self.zone)):
            auto_punch_out()

    def assert_checkout(self, records, when, clock_out):
        attendance, activity = records
        attendance.refresh_from_db()
        activity.refresh_from_db()
        self.assertEqual((attendance.attendance_clock_out_date, activity.clock_out_date), (when, when))
        self.assertEqual((attendance.attendance_clock_out, activity.clock_out), (clock_out, clock_out))

    def test_overdue_day_closes_without_touching_current_shift(self):
        later = self.workday + timedelta(days=7)
        overdue = self.add_open_day(self.workday)
        current = self.add_open_day(later)
        self.tick(later, time(10))
        self.assert_checkout(overdue, self.workday, time(18))
        self.assert_checkout(current, None, None)

    def test_overnight_checkout_fires_on_the_following_day_at_the_due_time(self):
        self.schedule.start_time = time(22)
        self.schedule.end_time = time(6)
        self.schedule.auto_punch_out_time = time(7)
        self.schedule.save()
        records = self.add_open_day(self.workday, time(22))
        following_day = self.workday + timedelta(days=1)
        self.tick(following_day, time(6, 59))
        self.assert_checkout(records, None, None)
        self.tick(following_day, time(7))
        self.assert_checkout(records, following_day, time(7))

    def test_repeated_run_does_not_rewrite_checkout_and_closes_its_break(self):
        records = self.add_open_day(self.workday)
        tracked = AttendanceBreak.objects.create(
            attendance=records[0], started_at=datetime.combine(self.workday, time(17), self.zone)
        )
        self.tick(self.workday, time(18))
        self.assert_checkout(records, self.workday, time(18))
        first_history_count = records[0].history.count()
        self.tick(self.workday, time(19))
        self.assertEqual(records[0].history.count(), first_history_count)
        tracked.refresh_from_db()
        self.assertEqual(tracked.ended_at, datetime.combine(self.workday, time(18), self.zone))
        self.assertEqual(records[0].attendance_worked_hour, "08:00")

    def test_punch_in_after_configured_checkout_is_left_open(self):
        records = self.add_open_day(self.workday, time(19))
        self.tick(self.workday, time(20))
        self.assert_checkout(records, None, None)

    def add_mobile_punch(self, punch_type, punch_time):
        when = datetime.combine(self.workday, punch_time, self.zone)
        punch = AttendancePunch.objects.create(
            punch_uuid=uuid4(),
            employee=self.employee,
            punch_type=punch_type,
            punched_at=when,
            device_id="qa-mobile",
            gps_lat=14,
            gps_long=120,
            server_receive_timestamp=when,
            source=AttendancePunch.Source.OFFLINE,
        )
        return project_punch(punch)

    def test_mobile_can_start_another_session_after_automatic_checkout(self):
        day = self.add_mobile_punch(AttendancePunch.PunchType.CLOCK_IN, time(9))
        self.tick(self.workday, time(18))
        day.refresh_from_db()
        self.assertEqual(day.attendance_clock_out, time(18))

        resumed = self.add_mobile_punch(AttendancePunch.PunchType.CLOCK_IN, time(19))
        self.assertEqual(resumed.pk, day.pk)
        self.assertIsNone(resumed.attendance_clock_out)
        finished = self.add_mobile_punch(AttendancePunch.PunchType.CLOCK_OUT, time(20))
        self.assertEqual(finished.attendance_clock_out, time(20))
        self.assertEqual(finished.attendance_worked_hour, "10:00")
        self.assertEqual(self.employee.klockin_punches.count(), 3)

    def test_sync_uses_an_actual_checkout_recorded_before_the_automatic_one(self):
        day = self.add_mobile_punch(AttendancePunch.PunchType.CLOCK_IN, time(9))
        self.tick(self.workday, time(18))
        day.refresh_from_db()
        self.assertEqual(day.attendance_clock_out, time(18))

        corrected = self.add_mobile_punch(AttendancePunch.PunchType.CLOCK_OUT, time(17))
        self.assertEqual(corrected.pk, day.pk)
        self.assertEqual(corrected.attendance_clock_out, time(17))
        self.assertEqual(corrected.attendance_worked_hour, "08:00")
