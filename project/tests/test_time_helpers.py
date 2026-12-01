"""Project time helper smoke tests."""

from django.test import SimpleTestCase
from django.core.exceptions import ValidationError

from project.methods import strtime_seconds
from project.models import TimeSheet, validate_time_format


class StrtimeSecondsTests(SimpleTestCase):
    def test_hours_and_minutes(self):
        self.assertEqual(strtime_seconds("1:30"), 5400)

    def test_with_seconds(self):
        self.assertEqual(strtime_seconds("0:0:5"), 5)


class TimesheetDurationValidationTests(SimpleTestCase):
    def test_valid_durations_include_more_than_one_day(self):
        for duration in ("00:00", "01:30", "25:45", "99:59"):
            with self.subTest(duration=duration):
                validate_time_format(duration)

    def test_rejects_invalid_hours_and_minutes(self):
        for duration in ("ab:30", "-1:30", "00:-1", "00:60", "1:30", "100:00"):
            with self.subTest(duration=duration):
                with self.assertRaises(ValidationError):
                    validate_time_format(duration)

    def test_model_validates_hours_when_bound_to_a_form(self):
        with self.assertRaises(ValidationError) as error:
            TimeSheet(time_spent="ab:30").clean()
        self.assertIn("time_spent", error.exception.error_dict)
