# Part of Neos Backend Theme. See LICENSE file for full copyright and licensing details.
from odoo import SUPERUSER_ID, api

from . import models


def uninstall_hook(cr, registry):
    """Leave nothing behind: the Settings override (ir.asset + attachment) and the theme's settings values.
    (Odoo 16 calls uninstall hooks with (cr, registry); 17+ pass an env.)"""
    env = api.Environment(cr, SUPERUSER_ID, {})
    env["neos.backend.theme"]._remove_override()
    env["ir.config_parameter"].sudo().search([("key", "=like", "neos_backend_theme.%")]).unlink()
