from datetime import time, timedelta

from django.test import TestCase
from django.utils.timezone import localdate

from klockin.testkit import make_company, make_employee
from klockin.testkit.factories import make_candidate, make_recruitment
from recruitment.forms import ScheduleInterviewForm
from recruitment.models import InterviewSchedule


class InterviewScheduleValidationTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        company = make_company("Interview Schedule QA")
        cls.interviewer = make_employee(company=company, email="interviewer@example.test")
        opening = make_recruitment(company=company)
        cls.candidate = make_candidate(recruitment=opening, email="candidate@example.test")

    def data(self, day, at="13:30"):
        return {
            "candidate_id": self.candidate.pk,
            "employee_id": [self.interviewer.pk],
            "interview_date": day.isoformat(),
            "interview_time": at,
            "description": "QA interview",
        }

    def test_editing_a_future_interview_to_a_past_date_is_rejected(self):
        today = localdate()
        interview = InterviewSchedule.objects.create(
            candidate_id=self.candidate, interview_date=today + timedelta(days=1),
            interview_time=time(13, 30),
        )
        form = ScheduleInterviewForm(self.data(today - timedelta(days=1)), instance=interview)
        self.assertFalse(form.is_valid())
        self.assertIn("Interview date cannot be in the past.", form.errors["interview_date"])

    def test_historical_note_can_be_edited_without_rescheduling(self):
        past = localdate() - timedelta(days=1)
        interview = InterviewSchedule.objects.create(
            candidate_id=self.candidate, interview_date=past, interview_time=time(13, 30),
        )
        form = ScheduleInterviewForm(self.data(past, at=""), instance=interview)
        self.assertTrue(form.is_valid(), form.errors)
        self.assertEqual(form.save().interview_time, time(13, 30))
