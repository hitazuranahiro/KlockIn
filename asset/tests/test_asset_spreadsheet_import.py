from io import BytesIO
from unittest.mock import patch

from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase
from django.urls import reverse
from openpyxl import Workbook, load_workbook

from asset.models import Asset, AssetCategory
from asset.views import ASSET_IMPORT_COLUMNS
from klockin.testkit import make_company, make_employee, make_user


class AssetSpreadsheetImportTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        admin = make_user("spreadsheet-asset-admin", is_superuser=True)
        cls.admin = admin
        company = make_company("Asset import QA")
        make_employee(company=company, email=admin.email, user=admin)
        cls.second_admin = make_user("spreadsheet-asset-admin-two", is_superuser=True)
        make_employee(company=company, email=cls.second_admin.email, user=cls.second_admin)

    def setUp(self):
        self.client.force_login(self.admin)

    def upload(self, filename, content):
        return self.client.post(
            reverse("asset-import"),
            {"asset_import": SimpleUploadedFile(filename, content)},
            headers={"HX-Request": "true"},
        )

    def test_csv_keeps_literal_values_and_reports_invalid_status_row(self):
        good = "QA laptop,N/A,000731,2026-11-20,20.15,QA electronics,0042,Available"
        invalid = "Invalid,Note,000732,2026-11-21,30.20,Invalid QA category,0043,Taken"
        content = "\n".join((",".join(ASSET_IMPORT_COLUMNS), good, invalid)).encode()
        response = self.upload("assets.csv", content)

        self.assertEqual(response.status_code, 200)
        self.assertEqual((response.context["created_count"], response.context["error_count"]), (1, 1))
        asset = Asset.objects.get(asset_tracking_id="000731")
        self.assertEqual(asset.asset_lot_number_id.lot_number, "0042")
        self.assertEqual(asset.asset_description, "N/A")
        self.assertEqual(asset.asset_items.get().tracking_id, "000731")
        self.assertFalse(Asset.objects.filter(asset_tracking_id="000732").exists())
        self.assertFalse(AssetCategory.objects.filter(asset_category_name="Invalid QA category").exists())

        error_url = "/" + response.context["path_info"]
        self.client.force_login(self.second_admin)
        self.assertEqual(self.client.get(error_url).status_code, 404)
        self.client.force_login(self.admin)
        error_sheet = self.client.get(error_url)
        self.assertEqual(error_sheet.status_code, 200)
        workbook = load_workbook(BytesIO(error_sheet.content), read_only=True)
        try:
            headers, row = list(workbook.active.values)
            error = dict(zip(headers, row))
            self.assertEqual(error["Serial No."], "000732")
            self.assertIn("Choose a valid status", error["Error"])
        finally:
            workbook.close()

    def test_import_rolls_back_if_the_error_sheet_cannot_be_saved(self):
        valid = "QA laptop,N/A,000741,2026-11-20,20.15,QA electronics,0042,Available"
        invalid = "Invalid,Note,000742,2026-11-21,30.20,Invalid QA category,0043,Taken"
        content = "\n".join((",".join(ASSET_IMPORT_COLUMNS), valid, invalid)).encode()
        with patch("asset.views.handle_asset_import_errors", side_effect=OSError("Could not save the import report")):
            response = self.upload("assets.csv", content)
        self.assertContains(response, "Could not save the import report")
        self.assertFalse(Asset.objects.filter(asset_tracking_id="000741").exists())

    def test_excel_preserves_cells_stored_as_text(self):
        workbook = Workbook()
        workbook.active.append(ASSET_IMPORT_COLUMNS)
        workbook.active.append(["QA mouse", "NULL", "000735", "2026-11-20", 20.15, "QA mice", "0002", "Available"])
        content = BytesIO()
        workbook.save(content)
        response = self.upload("assets.xlsx", content.getvalue())

        self.assertEqual(response.context["created_count"], 1)
        asset = Asset.objects.get(asset_tracking_id="000735")
        self.assertEqual(asset.asset_lot_number_id.lot_number, "0002")
        self.assertEqual(asset.asset_description, "NULL")
