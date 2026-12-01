from django.test import TestCase

from employee.models import BonusPoint
from klockin.testkit import make_company, make_employee
from pms.models import EmployeeBonusPoint


class BonusAwardBalanceTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        company = make_company("Bonus Award Fixture")
        cls.employee = make_employee(company=company, email="bonus-award@example.test")

    def award(self, points, reason):
        return EmployeeBonusPoint.objects.create(
            employee_id=self.employee, bonus_point=points, based_on=reason
        )

    def balance(self):
        return BonusPoint.objects.get(employee_id=self.employee).points

    def test_first_award_contributes_once_and_second_award_adds_to_balance(self):
        BonusPoint.objects.filter(employee_id=self.employee).delete()
        self.award(7, "First award")
        self.assertEqual(self.balance(), 7)
        self.award(3, "Next award")
        self.assertEqual(self.balance(), 10)

    def test_award_preserves_preexisting_points(self):
        BonusPoint.objects.update_or_create(
            employee_id=self.employee, defaults={"points": 9}
        )
        self.award(7, "Another award")
        self.assertEqual(self.balance(), 16)
