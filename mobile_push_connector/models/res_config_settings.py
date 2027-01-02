# Part of Mobile Push Connector. See LICENSE file for full copyright and licensing details.
import re

from odoo import _, api, fields, models
from odoo.exceptions import ValidationError

from .mobile_push_service import DEFAULT_RELAY_URL, PARAM_RELAY_ENABLED, PARAM_RELAY_URL
from ..compat import get_param, set_param

# Odoo Go partner programme (docs/DESIGN.md §10.3): the reference ("slug") of the Odoo partner who set up Odoo Go for
# this company. Only stored here; the app reads it from /mobile_push/info. Same rule as the website and the apps.
PARAM_PARTNER_REF = "odoo_go.partner_ref"
PARTNER_REF_RE = re.compile(r"^[a-z0-9][a-z0-9-]{1,47}$")


def normalize_partner_ref(value):
    """Trimmed, lower-case reference, or False when empty (not checked against the rule)."""
    if not value:
        return False
    return str(value).strip().lower() or False


def valid_partner_ref(value):
    """The normalised reference if it follows the rule, else False (also for empty)."""
    value = normalize_partner_ref(value)
    return value if value and PARTNER_REF_RE.fullmatch(value) else False


class ResConfigSettings(models.TransientModel):
    _inherit = "res.config.settings"

    # Opt-in: nothing leaves the database until an administrator ticks this (apps.odoo.com data rules).
    mobile_push_relay_enabled = fields.Boolean(
        "Send notifications to phones via the Odoo Go relay", config_parameter=PARAM_RELAY_ENABLED)
    mobile_push_relay_url = fields.Char(
        "Push relay URL", config_parameter=PARAM_RELAY_URL, default=DEFAULT_RELAY_URL)
    mobile_push_hide_content = fields.Boolean(
        "Hide message content in push notifications", config_parameter="mobile_push.hide_content")
    # Odoo Go partner programme (DESIGN §10.3): nothing is sent by this module; the app reads it via /mobile_push/info
    odoo_go_partner_ref = fields.Char("Odoo partner reference", config_parameter=PARAM_PARTNER_REF)
    # filled by get_values: a non-stored compute stays 0 in the settings form's onchange (new record)
    mobile_push_device_count = fields.Integer("Registered devices", readonly=True)

    @api.model
    def get_values(self):
        res = super().get_values()
        res["mobile_push_device_count"] = self.env["mobile.push.device"].sudo().search_count([("active", "=", True)])
        return res

    def set_values(self):
        icp = self.env["ir.config_parameter"].sudo()
        partner_ref = normalize_partner_ref(self.odoo_go_partner_ref)
        if partner_ref and not PARTNER_REF_RE.fullmatch(partner_ref):
            raise ValidationError(_(
                "The Odoo partner reference \"%s\" is not valid. Use the reference your Odoo partner gave you: "
                "2 to 48 characters, only letters, digits and hyphens, starting with a letter or digit (for example "
                "acme-erp). Leave it empty if no Odoo partner set up Odoo Go for you.", partner_ref))
        if (self.odoo_go_partner_ref or False) != partner_ref:
            self.odoo_go_partner_ref = partner_ref
        old_url = get_param(icp, PARAM_RELAY_URL)
        was_enabled = self.env["mobile.push.service"]._relay_enabled()
        super().set_values()
        if not partner_ref and get_param(icp, PARAM_PARTNER_REF):
            set_param(icp, PARAM_PARTNER_REF, False)   # empty clears it (17-19 delete the row, 20 leaves it unset)
        if get_param(icp, PARAM_RELAY_URL) != old_url:
            self.env["mobile.push.service"]._forget_relay_key()
        if was_enabled and not self.env["mobile.push.service"]._relay_enabled():
            # switched off: drop anything waiting for a retry so it is never sent later
            self.env["mobile.push.queue"].sudo().search([]).unlink()

    def action_mobile_push_test(self):
        self.ensure_one()
        result = self.env["mobile.push.service"]._send_test(self.env.user)
        if result.get("error") == "relay_disabled":
            message, kind = _("Push notifications are switched off. Tick \"Send notifications to phones via the "
                              "Odoo Go relay\" and save first."), "warning"
        elif result.get("error") == "no_devices":
            message, kind = _("You have no registered device. Sign in to the Odoo Go app on your phone first."), "warning"
        elif result.get("ok"):
            message, kind = _("Test notification sent to %s device(s).", result["sent"]), "success"
        else:
            errors = ", ".join(sorted({r.get("error") or r.get("status") for r in result["results"]}))
            message, kind = _("The push relay did not deliver the test notification: %s", errors), "danger"
        return {
            "type": "ir.actions.client",
            "tag": "display_notification",
            "params": {"title": _("Odoo Go Connector"), "message": message, "type": kind, "sticky": False},
        }
