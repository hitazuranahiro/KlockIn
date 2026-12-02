from datetime import date
from tempfile import TemporaryDirectory

from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase
from rest_framework.test import APIClient

from asset.models import Asset, AssetAssignment, AssetCategory, AssetRequest
from klockin.testkit import make_company, make_employee, make_user


class AssetInventoryApiTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        company = make_company("Asset Inventory API")
        cls.admin = make_user("asset-api-admin", is_superuser=True)
        cls.staff = make_employee(
            company=company, email="inventory-admin@example.test", user=cls.admin
        )
        cls.employee = make_employee(
            company=company, email="inventory-employee@example.test"
        )
        cls.category = AssetCategory.objects.create(asset_category_name="Headsets")
        cls.category.company_id.add(company)

    def setUp(self):
        self.client = APIClient()
        self.client.force_authenticate(user=self.admin)
        uploads = TemporaryDirectory()
        self.addCleanup(uploads.cleanup)
        self.enterContext(self.settings(MEDIA_ROOT=uploads.name))

    def make_asset(self, quantity=1):
        return Asset.objects.create(
            asset_name="Test headset",
            asset_tracking_id="TEST-HEADSET",
            asset_category_id=self.category,
            asset_purchase_date=date.today(),
            asset_purchase_cost=120,
            quantity=quantity,
        )

    def make_request(self):
        return AssetRequest.objects.create(
            requested_employee_id=self.employee, asset_category_id=self.category
        )

    def approve(self, request, asset):
        return self.client.put(
            f"/api/v1/asset/asset-approve/{request.pk}",
            {"asset_id": asset.pk},
            format="json",
        )

    def finalize_return(self, assignment, disposition):
        return self.client.put(
            f"/api/v1/asset/asset-return/{assignment.pk}",
            {
                "return_status": disposition,
                "return_condition": "Inspected",
                "image": SimpleUploadedFile(
                    "inspection.png", b"fixture photo", content_type="image/png"
                ),
            },
            format="multipart",
        )

    def assert_inventory(self, asset, status, available):
        asset.refresh_from_db()
        self.assertEqual(asset.asset_status, status)
        self.assertEqual(asset.available_count, available)

    def test_approval_reserves_the_unit_and_healthy_return_releases_it(self):
        asset = self.make_asset()
        request = self.make_request()
        self.assertEqual(self.approve(request, asset).status_code, 200)
        request.refresh_from_db()
        self.assertEqual(request.asset_request_status, "Approved")

        assignment = AssetAssignment.objects.get(asset_id=asset)
        self.assertEqual(assignment.assigned_to_employee_id, self.employee)
        self.assertEqual(assignment.assigned_by_employee_id, self.staff)
        self.assertEqual(assignment.asset_item_id.status, "In use")
        self.assert_inventory(asset, "In use", 0)

        self.assertEqual(self.approve(request, asset).status_code, 400)
        self.assertEqual(AssetAssignment.objects.filter(asset_id=asset).count(), 1)

        self.assertEqual(self.finalize_return(assignment, "Healthy").status_code, 200)
        assignment.refresh_from_db()
        self.assertEqual(assignment.return_date, date.today())
        self.assertEqual(assignment.return_status, "Healthy")
        self.assertEqual(assignment.asset_item_id.status, "Available")
        self.assert_inventory(asset, "Available", 1)
        self.assertEqual(self.finalize_return(assignment, "Lost").status_code, 400)
        self.assert_inventory(asset, "Available", 1)

    def test_two_units_can_be_allocated_and_shortage_leaves_request_open(self):
        asset = self.make_asset(quantity=2)
        self.assertEqual(self.approve(self.make_request(), asset).status_code, 200)
        self.assert_inventory(asset, "Available", 1)
        self.assertEqual(self.approve(self.make_request(), asset).status_code, 200)
        self.assert_inventory(asset, "In use", 0)

        request = self.make_request()
        self.assertEqual(self.approve(request, asset).status_code, 409)
        request.refresh_from_db()
        self.assertEqual(request.asset_request_status, "Requested")
        assignments = AssetAssignment.objects.filter(asset_id=asset)
        self.assertEqual(assignments.count(), 2)
        self.assertEqual(
            len(set(assignments.values_list("asset_item_id", flat=True))), 2
        )

        assignment = assignments.first()
        self.assertEqual(
            self.finalize_return(assignment, "Major damage").status_code, 200
        )
        assignment.refresh_from_db()
        self.assertEqual(assignment.asset_item_id.status, "Damaged")
        self.assert_inventory(asset, "In use", 0)

    def test_rejection_creates_no_assignment_and_cannot_be_approved_again(self):
        asset = self.make_asset()
        request = self.make_request()
        response = self.client.put(f"/api/v1/asset/asset-reject/{request.pk}")
        self.assertEqual(response.status_code, 204)
        request.refresh_from_db()
        self.assertEqual(request.asset_request_status, "Rejected")
        self.assertEqual(self.approve(request, asset).status_code, 400)
        self.assertFalse(AssetAssignment.objects.filter(asset_id=asset).exists())
        self.assert_inventory(asset, "Available", 1)

    def test_legacy_unlinked_assignment_consumes_the_available_unit(self):
        asset = self.make_asset()
        AssetAssignment.objects.create(
            asset_id=asset,
            assigned_to_employee_id=self.employee,
            assigned_by_employee_id=self.staff,
        )
        request = self.make_request()
        self.assertEqual(self.approve(request, asset).status_code, 409)
        request.refresh_from_db()
        self.assertEqual(request.asset_request_status, "Requested")
        self.assertEqual(AssetAssignment.objects.filter(asset_id=asset).count(), 1)
