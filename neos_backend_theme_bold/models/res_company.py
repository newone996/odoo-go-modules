# Part of Neos Bold Backend Theme. See LICENSE file for full copyright and licensing details.
from odoo import api, fields, models


class ResCompany(models.Model):
    _inherit = "res.company"

    # Odoo 17+ have res.company.uses_default_logo (the sign-in brand panel hides Odoo's "Your logo" placeholder);
    # Odoo 16 does not, so the 16.0 edition computes the same thing without storing it (no column is added).
    neos_uses_default_logo = fields.Boolean(compute="_compute_neos_uses_default_logo")

    @api.depends("partner_id.image_1920")
    def _compute_neos_uses_default_logo(self):
        default_logo = self._get_logo()
        for company in self:
            company.neos_uses_default_logo = not company.logo or company.logo == default_logo
