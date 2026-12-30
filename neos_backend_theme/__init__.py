# Part of Neos Backend Theme. See LICENSE file for full copyright and licensing details.
from . import models


def uninstall_hook(env):
    """Leave nothing behind: the Settings override (ir.asset + attachment) and the theme's settings values."""
    env["neos.backend.theme"]._remove_override()
    env["ir.config_parameter"].sudo().search([("key", "=like", "neos_backend_theme.%")]).unlink()
