# Part of Neos Backend Theme. See LICENSE file for full copyright and licensing details.
"""Applies the theme Settings by overriding one tiny SCSS file of variables.

The theme's colours, navbar style and density are SCSS variables in
``static/src/scss/user_values.scss``. Saving Settings stores a replacement for that file as an attachment and adds an
``ir.asset`` "replace" record (the same mechanism Odoo's website editor and Discuss use for customised assets), so
Odoo recompiles its own bundles with the chosen accent: every derived shade (hover, focus, selected, tints) stays
consistent. Back to the defaults, both records are deleted and the shipped file is used again.
"""
import re

from odoo import api, models

TARGET = "neos_backend_theme/static/src/scss/user_values.scss"
BUNDLE = "web._assets_primary_variables"
CUSTOM_URL = "/_custom/%s/%s" % (BUNDLE, TARGET)

PRESETS = {
    "plum": "#714B67",
    "neos": "#C31432",
    "teal": "#017E84",
    "ocean": "#1D64D8",
    "forest": "#1F7A4D",
    "slate": "#3F4B5B",
}
DEFAULTS = {"preset": "plum", "custom_color": "", "navbar": "light", "compact": False}
HEX_RE = re.compile(r"^#[0-9a-fA-F]{6}$")


def _luminance(hex_color):
    def channel(c):
        c = c / 255.0
        return c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4

    r, g, b = (int(hex_color[i:i + 2], 16) for i in (1, 3, 5))
    return 0.2126 * channel(r) + 0.7152 * channel(g) + 0.0722 * channel(b)


def contrast_with_white(hex_color):
    return 1.05 / (_luminance(hex_color) + 0.05)


class NeosBackendTheme(models.AbstractModel):
    _name = "neos.backend.theme"
    _description = "Neos Backend Theme helper"

    @api.model
    def _get_settings(self):
        ICP = self.env["ir.config_parameter"].sudo()
        # Odoo 20 replaced get_param() with typed getters
        return {
            "preset": ICP.get_str("neos_backend_theme.preset") or DEFAULTS["preset"],
            "custom_color": ICP.get_str("neos_backend_theme.custom_color") or "",
            "navbar": ICP.get_str("neos_backend_theme.navbar") or DEFAULTS["navbar"],
            "compact": ICP.get_bool("neos_backend_theme.compact"),
        }

    @api.model
    def _accent(self, values):
        if values["preset"] == "custom" and HEX_RE.match(values["custom_color"] or ""):
            return values["custom_color"].upper()
        return PRESETS.get(values["preset"], PRESETS[DEFAULTS["preset"]])

    @api.model
    def _scss(self, values):
        navbar = "accent" if values["navbar"] == "accent" else "light"
        density = "compact" if values["compact"] else "comfortable"
        # Only validated literals are written: a 6-digit hex and two fixed keywords.
        return (
            "// Written by Neos Backend Theme from Settings. Do not edit: change Settings > General Settings instead.\n"
            "$neos-accent: %s;\n$neos-navbar: '%s';\n$neos-density: '%s';\n" % (self._accent(values), navbar, density)
        )

    @api.model
    def _assets(self):
        return self.env["ir.asset"].sudo().with_context(active_test=False, website_id=False).search(
            [("path", "=", CUSTOM_URL)])

    @api.model
    def _attachments(self):
        return self.env["ir.attachment"].sudo().with_context(website_id=False).search([("url", "=", CUSTOM_URL)])

    @api.model
    def _clear_assets_cache(self):
        # Odoo 20 moved ormcache invalidation to the transaction
        self.env.transaction.invalidate_ormcache("assets")

    @api.model
    def _remove_override(self):
        assets, attachments = self._assets(), self._attachments()
        if assets or attachments:
            assets.unlink()
            attachments.unlink()
            self._clear_assets_cache()

    @api.model
    def _apply(self):
        values = self._get_settings()
        if self._scss(values) == self._scss(DEFAULTS):
            self._remove_override()
            return
        raw = self._scss(values).encode()
        attachments = self._attachments()
        if attachments:
            if attachments[0].raw != raw:
                attachments[0].write({"raw": raw})
            (attachments - attachments[0]).unlink()
        else:
            self.env["ir.attachment"].sudo().with_context(website_id=False).create({
                "name": "user_values.scss",
                "type": "binary",
                "mimetype": "text/scss",
                "raw": raw,
                "url": CUSTOM_URL,
                "public": True,
            })
        if not self._assets():
            self.env["ir.asset"].sudo().with_context(website_id=False).create({
                "name": "Neos Backend Theme: Settings (accent, navbar, density)",
                "bundle": BUNDLE,
                "directive": "replace",
                "target": TARGET,
                "path": CUSTOM_URL,
            })
        self._clear_assets_cache()
