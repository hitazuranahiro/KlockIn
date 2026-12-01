"""Breadcrumb menu-section resolution."""

from unittest.mock import patch

from django.test import RequestFactory, SimpleTestCase

from klockin_crumbs.context_processors import (
    _resolve_menu_section,
    build_breadcrumbs,
    is_asset_request,
)


class ResolveMenuSectionTests(SimpleTestCase):
    def test_longest_submenu_match(self):
        menus = [
            {
                "menu": "People",
                "submenu": [
                    {"redirect": "/employee/"},
                    {"redirect": "/employee/list/"},
                ],
            }
        ]
        result = _resolve_menu_section("/employee/list/detail/", menus)
        self.assertEqual(result, ("People", "/employee/list/"))

    @patch(
        "klockin_crumbs.context_processors.white_labelling_company",
        return_value={"white_label_company_name": "Test workspace"},
    )
    def test_dtr_configuration_has_page_breadcrumbs_but_preview_is_a_file(self, _company):
        factory = RequestFactory()
        path = "/timekeeping/employee/1/dtr.pdf"
        request = factory.get(path, {"configure": "1", "month": "2026-12"})
        self.assertFalse(is_asset_request(request))
        crumbs = build_breadcrumbs(request)
        self.assertEqual([crumb["name"] for crumb in crumbs], [
            "Test workspace", "Timekeeping", "Daily time record",
        ])
        self.assertIn("month=2026-12", crumbs[-1]["url"])
        self.assertTrue(is_asset_request(factory.get(path, {"preview": "1"})))
