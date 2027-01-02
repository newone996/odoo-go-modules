# Part of Mobile Push Connector. See LICENSE file for full copyright and licensing details.
"""Settings › Odoo Go Connector › Odoo partner reference (docs/DESIGN.md §10.3): stored in ir.config_parameter
odoo_go.partner_ref, trimmed and lower-cased on save, refused unless it follows the slug rule, removed when emptied."""
from odoo.exceptions import ValidationError
from odoo.tests import TransactionCase, tagged

from ..compat import get_param, set_param

PARAM = "odoo_go.partner_ref"


@tagged("post_install", "-at_install", "mobile_push")
class TestPartnerRefSetting(TransactionCase):

    def setUp(self):
        super().setUp()
        self.icp = self.env["ir.config_parameter"].sudo()
        set_param(self.icp, PARAM, False)

    def save(self, value):
        self.env["res.config.settings"].create({"odoo_go_partner_ref": value}).execute()

    def stored(self):
        return get_param(self.icp, PARAM)

    def test_unset_by_default(self):
        self.assertFalse(self.stored())
        self.assertFalse(self.env["res.config.settings"].create({}).odoo_go_partner_ref)

    def test_valid_save_is_normalised(self):
        self.save("  Acme-ERP ")
        self.assertEqual(self.stored(), "acme-erp")
        self.assertEqual(self.env["res.config.settings"].create({}).odoo_go_partner_ref, "acme-erp")
        self.save("ab")   # shortest allowed
        self.assertEqual(self.stored(), "ab")
        self.save("a" * 48)   # longest allowed
        self.assertEqual(self.stored(), "a" * 48)

    def test_invalid_refused(self):
        self.save("acme-erp")
        for bad in ("a", "-acme", "acme erp", "acme_erp", "acmé", "acme/erp", "a" * 49):
            with self.subTest(bad=bad):
                with self.assertRaises(ValidationError):
                    with self.env.cr.savepoint():
                        self.save(bad)
                self.assertEqual(self.stored(), "acme-erp")

    def test_empty_clears(self):
        self.save("acme-erp")
        self.save("")
        self.assertFalse(self.stored())
        self.save("acme-erp")
        self.save("   ")
        self.assertFalse(self.stored())
        self.save("acme-erp")
        self.save(False)
        self.assertFalse(self.stored())
        # removed (16-19), or left without a value as 20 does for an undefined parameter: never an empty string
        self.assertFalse(self.icp.search([("key", "=", PARAM), ("value", "not in", (False, ""))]))
        self.env.flush_all()
        self.env.cr.execute("SELECT count(*) FROM ir_config_parameter WHERE key = %s AND value IS NOT NULL", [PARAM])
        self.assertEqual(self.env.cr.fetchone()[0], 0)

    def test_other_settings_keep_the_reference(self):
        self.save("acme-erp")
        self.env["res.config.settings"].create({}).execute()   # the form loads the stored value first
        self.assertEqual(self.stored(), "acme-erp")

    def test_setting_in_form(self):
        arch = self.env["res.config.settings"].get_views([(False, "form")])["views"]["form"]["arch"]
        self.assertIn('name="odoo_go_partner_ref"', arch)
        self.assertIn("nothing because of this setting", arch)
