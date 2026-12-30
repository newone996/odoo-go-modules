# Part of Neos Backend Theme. See LICENSE file for full copyright and licensing details.
from odoo import _, api, fields, models
from odoo.exceptions import ValidationError

from .neos_backend_theme import HEX_RE, contrast_with_white


class ResConfigSettings(models.TransientModel):
    _inherit = "res.config.settings"

    neos_theme_preset = fields.Selection(
        [
            ("plum", "Plum (Odoo.sh style)"),
            ("neos", "Neos crimson"),
            ("teal", "Teal"),
            ("ocean", "Ocean blue"),
            ("forest", "Forest green"),
            ("slate", "Slate"),
            ("custom", "Custom colour"),
        ],
        string="Accent colour",
        default="plum",
        config_parameter="neos_backend_theme.preset",
    )
    neos_theme_custom_color = fields.Char(
        string="Custom accent",
        config_parameter="neos_backend_theme.custom_color",
        help="A colour in #RRGGBB form, dark enough for white text on buttons (contrast 4.5:1 or more).",
    )
    neos_theme_navbar = fields.Selection(
        [("light", "Light (clean, like Odoo.sh)"), ("accent", "Accent colour")],
        string="Top bar",
        default="light",
        config_parameter="neos_backend_theme.navbar",
    )
    neos_theme_compact = fields.Boolean(
        string="Compact density",
        config_parameter="neos_backend_theme.compact",
        help="Tighter list rows and form spacing, to fit more on screen.",
    )

    @api.constrains("neos_theme_preset", "neos_theme_custom_color")
    def _check_neos_theme_custom_color(self):
        for settings in self:
            if settings.neos_theme_preset != "custom":
                continue
            color = settings.neos_theme_custom_color or ""
            if not HEX_RE.match(color):
                raise ValidationError(_("Custom accent: enter a colour like #1D64D8."))
            if contrast_with_white(color) < 4.5:
                raise ValidationError(_(
                    "Custom accent %(color)s is too light: white text on it would be hard to read "
                    "(contrast %(ratio).1f:1, at least 4.5:1 needed). Choose a darker colour.",
                    color=color, ratio=contrast_with_white(color)))

    def set_values(self):
        super().set_values()
        self.env["neos.backend.theme"]._apply()
