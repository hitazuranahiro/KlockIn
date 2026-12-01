from tempfile import TemporaryDirectory

from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from asset.models import Asset, AssetAssignment, AssetCategory, AssetServiceRequest
from klockin.testkit import make_company, make_employee, make_user


class AssetReturnTests(TestCase):
    def setUp(self):
        self.company = make_company("Asset Returns")
        self.admin = make_user("asset-return-admin", is_superuser=True)
        self.manager = make_employee(
            company=self.company, user=self.admin, email="asset-admin@example.test"
        )
        self.employee = make_employee(
            company=self.company,
            user=make_user("asset-return-employee"),
            email="asset-employee@example.test",
        )
        self.category = AssetCategory.objects.create(
            asset_category_name="Loan Equipment",
            asset_category_description="Physical work equipment",
        )
        self.category.company_id.add(self.company)
        self.client.force_login(self.admin)
        self.uploads = TemporaryDirectory()
        self.addCleanup(self.uploads.cleanup)
        settings_override = self.settings(MEDIA_ROOT=self.uploads.name)
        settings_override.enable()
        self.addCleanup(settings_override.disable)
        self.now = timezone.localdate()

    def create_assignment(self, serial, *, quantity=1, linked=True):
        asset = Asset.objects.create(
            asset_name="Keyboard",
            asset_purchase_date=self.now,
            asset_purchase_cost=50,
            asset_tracking_id=serial,
            asset_category_id=self.category,
            quantity=quantity,
        )
        item = asset.asset_items.first()
        item.status = "In use"
        item.save()
        assignment = AssetAssignment.objects.create(
            asset_id=asset,
            asset_item_id=item if linked else None,
            assigned_to_employee_id=self.employee,
            assigned_by_employee_id=self.manager,
            return_request=True,
        )
        service = AssetServiceRequest.objects.create(
            assignment_id=assignment,
            requested_employee_id=self.employee,
            issue_description="Service note",
            status="In Progress",
        )
        return asset, assignment, item, service

    def confirm_return(self, assignment, status, *, photo=True, with_date=True):
        data = {"return_status": status, "return_condition": "Inspected"}
        if with_date:
            data["return_date"] = self.now
        if photo:
            data["return_images"] = SimpleUploadedFile(
                "snapshot.png", b"fixture picture", content_type="image/png"
            )
        return self.client.post(
            reverse("asset-allocate-return", args=[assignment.pk]),
            data,
            HTTP_HX_REQUEST="true",
        )

    def test_each_disposition_resolves_the_request_and_tracks_physical_item(self):
        statuses = [
            ("Healthy", "Available"),
            ("Minor damage", "Damaged"),
            ("Major damage", "Damaged"),
            ("Lost", "Lost"),
        ]
        for disposition, inventory in statuses:
            with self.subTest(disposition=disposition):
                asset, assignment, item, service = self.create_assignment(disposition)
                self.assertEqual(
                    self.confirm_return(
                        assignment, disposition, photo=disposition != "Lost"
                    ).status_code,
                    200,
                )
                for record in (asset, assignment, item, service):
                    record.refresh_from_db()
                self.assertFalse(assignment.return_request)
                self.assertEqual(assignment.return_date, self.now)
                self.assertEqual(assignment.return_status, disposition)
                self.assertEqual(item.status, inventory)
                self.assertEqual(service.status, "Returned")
                self.assertEqual(assignment.return_images.count(), int(disposition != "Lost"))
                self.assertEqual(
                    asset.asset_status,
                    "Available" if inventory == "Available" else "Not-Available",
                )

    def test_damage_keeps_physical_inventory_and_cannot_be_confirmed_twice(self):
        asset, assignment, item, service = self.create_assignment("multi", quantity=2)
        self.confirm_return(assignment, "Major damage")
        self.confirm_return(assignment, "Lost", photo=False)
        for record in (asset, assignment, item, service):
            record.refresh_from_db()
        self.assertEqual(asset.quantity, 2)
        self.assertEqual(asset.available_count, 1)
        self.assertEqual(asset.asset_status, "Available")
        self.assertEqual(assignment.return_status, "Major damage")
        self.assertEqual(assignment.return_images.count(), 1)
        self.assertEqual(item.status, "Damaged")

    def test_legacy_assignment_can_return_its_unlinked_in_use_item(self):
        asset, assignment, item, service = self.create_assignment("legacy", linked=False)
        self.confirm_return(assignment, "Minor damage")
        assignment.refresh_from_db()
        item.refresh_from_db()
        self.assertFalse(assignment.return_request)
        self.assertEqual(assignment.asset_item_id, item)
        self.assertEqual(item.status, "Damaged")

    def test_missing_photo_status_or_date_leave_the_assignment_open(self):
        asset, assignment, item, service = self.create_assignment("invalid")
        for response in (
            self.confirm_return(assignment, "Healthy", photo=False),
            self.confirm_return(assignment, ""),
            self.confirm_return(assignment, "Healthy", with_date=False),
        ):
            self.assertContains(response, "This field is required.")
        for record in (assignment, item, service):
            record.refresh_from_db()
        self.assertIsNone(assignment.return_date)
        self.assertTrue(assignment.return_request)
        self.assertEqual(item.status, "In use")
        self.assertEqual(service.status, "In Progress")
